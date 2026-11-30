#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Export non-weight FP32 parity fixtures from the frozen M11 reference, offline."""
import argparse
from importlib.metadata import version
import json
import math
from pathlib import Path
import sys

from common import LABELS, MAX_LENGTH, ROOT, check_frozen_model, digest, read_json

M11_SHA256 = '1ad36438bc22a36ed69065cc59ee627a25e5c813f8b70d266c9fa13deb0686fb'
ANCHOR_ATOL = 1e-5
TOKEN_FIELDS = ('input_ids', 'token_type_ids', 'attention_mask')
MODEL_FILES = ('config.json', 'model.safetensors', 'tokenizer.json', 'vocab.txt',
               'tokenizer_config.json', 'special_tokens_map.json', 'gate.json')


def require_hashes(paths, expected):
    for key, path in paths.items():
        if digest(path) != expected[key]:
            raise ValueError(f'Frozen artifact differs: {key}')


def frozen_inputs(args):
    require_hashes({'report': args.m11_report}, {'report': M11_SHA256})
    report = read_json(args.m11_report)
    if (report['schema'] != 'isle-m11-quantization-feasibility-v1'
            or report['baseline_parity'] != {'passed': True, 'differences': []}
            or report['worker_failures']):
        raise ValueError('M11 reference did not pass its baseline anchor')
    fp32 = next(v for v in report['variants'] if v['variant'] == 'fp32')
    paths = {f'model/{name}': args.model / name for name in MODEL_FILES}
    paths.update({'cases': args.cases, 'stress': args.stress,
                  'gate_data_manifest': args.gate_data / 'manifest.json',
                  'source/model.py': ROOT / 'training/model.py',
                  'source/common.py': ROOT / 'training/common.py'})
    require_hashes(paths, fp32['sha256'])
    gate = check_frozen_model(args.model, args.gate_data)
    if gate['smoke'] or not 0 <= gate['threshold'] <= 1:
        raise ValueError('Invalid frozen gate')
    typed = read_json(args.cases)['cases']
    stress = [json.loads(line) for line in args.stress.read_text(encoding='utf-8').splitlines()
              if line.strip()]
    cases = typed + stress
    if (len(typed) != 200 or len(stress) != 408 or len({c['id'] for c in cases}) != 608
            or cases != [r['case'] for r in fp32['raw']]):
        raise ValueError('Frozen request identity/order differs')
    return paths, fp32, gate


def boundary_cases():
    # Separate tokenizer/contract probes, NOT additions to either evaluation set.
    texts = {
        'empty': '', 'ascii_space': ' \t\r\n', 'unicode_space': '\u00a0\u2003\u202f',
        'python_space': '\u001c\u001d\u001e\u001f', 'zero_width': '\u200b',
        'control': '\x00', 'case_accents': '  OPEN Firéfox!  ',
        'combining': 'Open Fire\u0301fox.', 'punctuation': 'Don’t lock—please.',
        'emoji_cjk': 'Open 火狐 🦊.', 'literal_special': '[CLS] open [MASK] [SEP]',
        'unknown_word': 'x' * 101, 'tokens_63': ' '.join(['a'] * 61),
        'tokens_64': ' '.join(['a'] * 62), 'tokens_65': ' '.join(['a'] * 63),
    }
    return [{'id': f'boundary-{name}', 'text': text} for name, text in texts.items()]


def capture_prediction(predictor, text, torch):
    """Use the unmodified Predictor; observe its actual forward inputs/output."""
    calls = []

    def capture(_module, args, kwargs, output):
        if args or set(kwargs) != set(TOKEN_FIELDS):
            raise ValueError('Unexpected Python model inputs')
        logits = output.logits[0]
        if logits.shape != (len(LABELS),) or logits.dtype != torch.float32:
            raise ValueError('Unexpected classifier output')
        calls.append({'encoding': {k: kwargs[k][0].tolist() for k in TOKEN_FIELDS},
                      'logits': logits.tolist(),
                      'probabilities': torch.softmax(logits, dim=-1).tolist()})

    handle = predictor.model.register_forward_hook(capture, with_kwargs=True)
    try:
        prediction = predictor.predict(text)
    finally:
        handle.remove()
    prediction.pop('inference_ms')  # Deliberately exclude timings from reference fixtures.
    length = prediction['tokens']
    if 1 <= length <= MAX_LENGTH:
        if len(calls) != 1:
            raise ValueError('Expected exactly one classifier forward')
        result = calls[0]
        if any(len(result['encoding'][k]) != length for k in TOKEN_FIELDS):
            raise ValueError('Unexpected tokenizer length')
        if not all(math.isfinite(x) for k in ('logits', 'probabilities') for x in result[k]):
            raise ValueError('Non-finite classifier output')
        # Verify that the observed forward really produced the returned scores.
        for c in prediction['top_candidates']:
            if c['score'] != result['probabilities'][LABELS.index(c['label'])]:
                raise ValueError('Captured probabilities differ from Predictor')
    else:
        if calls:
            raise ValueError('Blank or overlength input reached classifier')
        if length:
            tokens = predictor.tokenizer(text, truncation=False, verbose=False, return_tensors='pt')
            encoding = {k: tokens[k][0].tolist() for k in TOKEN_FIELDS}
            if any(len(v) != length for v in encoding.values()):
                raise ValueError('Overlength tokenization differs')
        else:
            encoding = None
        result = {'encoding': encoding, 'logits': None, 'probabilities': None}
    return {'prediction': prediction, **result}


def anchor_differences(expected, actual):
    """Tolerance only for stored probabilities; never for categorical behavior."""
    diffs = [k for k in ('input', 'predicted_label', 'abstained', 'abstention_reason',
                         'tokens', 'limitations') if expected[k] != actual[k]]
    old, new = expected['top_candidates'], actual['top_candidates']
    if [c['label'] for c in old] != [c['label'] for c in new]:
        diffs.append('top_candidates.labels')
    elif any(not math.isclose(a['score'], b['score'], rel_tol=0, abs_tol=ANCHOR_ATOL)
             for a, b in zip(old, new, strict=True)):
        diffs.append('top_candidates.scores')
    a, b = expected['score'], actual['score']
    if (a is None or b is None):
        if a != b:
            diffs.append('score')
    elif not math.isclose(a, b, rel_tol=0, abs_tol=ANCHOR_ATOL):
        diffs.append('score')
    return diffs


def tensor_manifest(path, model, torch):
    from safetensors import safe_open
    parameters = dict(model.named_parameters())
    with safe_open(path, framework='pt', device='cpu') as weights:
        if set(weights.keys()) != set(parameters):
            raise ValueError('Saved tensor names differ from loaded trainable parameters')
        result = []
        for name in sorted(parameters):
            saved = weights.get_tensor(name)
            if saved.dtype != torch.float32 or not torch.equal(saved, parameters[name].detach()):
                raise ValueError(f'Not an identical FP32 tensor: {name}')
            result.append({'name': name, 'shape': list(saved.shape), 'dtype': 'F32'})
    if len(result) != 105 or sum(math.prod(t['shape']) for t in result) != 22_720_146:
        raise ValueError('Unexpected frozen classifier tensor count/size')
    return result


def tokenizer_metadata(data):
    # Preserve normalization/postprocessing and special-token definitions, not the vocabulary.
    return {**data, 'model': {k: v for k, v in data['model'].items() if k != 'vocab'}}


def output_path(path):
    local = (ROOT / 'local').resolve()
    if not path.resolve().is_relative_to(local) or path.exists():
        raise ValueError('Output must be a new file under local/')
    return path


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--model', type=Path, default=ROOT / 'local/training/milestone8.1c/checkpoint')
    p.add_argument('--gate-data', type=Path, default=ROOT / 'local/training/milestone8.1b/data-v1')
    p.add_argument('--cases', type=Path, default=ROOT / 'evaluation/m9/automated-cases.json')
    p.add_argument('--stress', type=Path, default=ROOT / 'local/m9/synthetic/responses.jsonl')
    p.add_argument('--m11-report', type=Path, default=ROOT / 'local/m11/quantization-report.json')
    p.add_argument('--output', type=Path, default=ROOT / 'local/m12.1/python-reference.json')
    args = p.parse_args()
    output = output_path(args.output)
    paths, fp32, gate = frozen_inputs(args)
    # model.py sets offline flags before importing PyTorch/Transformers.
    from model import Predictor, cpu_threads, torch
    cpu_threads(1)
    predictor = Predictor(args.model, gate['threshold'])
    tensors = tensor_manifest(args.model / 'model.safetensors', predictor.model, torch)
    rows, differences = [], []
    for stored in fp32['raw']:
        case = stored['case']
        result = capture_prediction(predictor, case['text'], torch)
        diffs = anchor_differences(stored['prediction'], result['prediction'])
        if diffs:
            differences.append({'id': case['id'], 'fields': diffs})
        rows.append({'case': case, **result})
    if differences:
        raise ValueError(f'M11 FP32 anchor differs: {json.dumps(differences)}')
    boundaries = [{'case': case, **capture_prediction(predictor, case['text'], torch)}
                  for case in boundary_cases()]
    by_id = {r['case']['id']: r['prediction'] for r in boundaries}
    for n in (63, 64, 65):
        pred = by_id[f'boundary-tokens_{n}']
        if pred['tokens'] != n or (pred['abstention_reason'] == 'overlength') != (n > MAX_LENGTH):
            raise ValueError(f'Token boundary probe did not exercise {n} tokens')
    for name in ('empty', 'ascii_space', 'unicode_space', 'python_space'):
        if by_id[f'boundary-{name}']['abstention_reason'] != 'blank_input':
            raise ValueError(f'Blank boundary probe differs: {name}')
    reference = {'schema': 'isle-m12.1-python-reference-v1',
                 'sha256': {**{k: fp32['sha256'][k] for k in paths}, 'm11_report': M11_SHA256,
                            'source/native_fp32_reference.py': digest(Path(__file__))},
                 'versions': {p: version(p) for p in ('torch', 'transformers', 'tokenizers', 'safetensors')},
                 'python_version': sys.version, 'threads': torch.get_num_threads(),
                 'attention_implementation': predictor.model.config._attn_implementation,
                 'labels': LABELS, 'max_length': MAX_LENGTH, 'gate': gate,
                 'config': read_json(args.model / 'config.json'), 'tensors': tensors,
                 'tokenizer_config': read_json(args.model / 'tokenizer_config.json'),
                 'special_tokens_map': read_json(args.model / 'special_tokens_map.json'),
                 'saved_tokenizer': tokenizer_metadata(read_json(args.model / 'tokenizer.json')),
                 'effective_tokenizer': tokenizer_metadata(json.loads(predictor.tokenizer.backend_tokenizer.to_str())),
                 'anchor': {'passed': True, 'rows': len(rows), 'score_atol': ANCHOR_ATOL},
                 'rows': rows, 'boundaries': boundaries,
                 'limitations': 'AI-authored frozen inputs plus separate tokenizer probes. No weights, execution or new safety evidence.'}
    require_hashes(paths, fp32['sha256'])
    require_hashes({'report': args.m11_report}, {'report': M11_SHA256})
    encoded = json.dumps(reference, ensure_ascii=True, indent=2, allow_nan=False) + '\n'
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('x', encoding='utf-8') as stream:
        stream.write(encoded)
    print(f'{len(rows)} frozen rows + {len(boundaries)} probes; sha256={digest(output)}; {output}')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        print(f'M12.1 reference error: {exc}', file=sys.stderr)
        raise SystemExit(2)
