#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""M12.2: prequantized native GGUF feasibility, using unchanged M10 policy."""
import argparse
from contextlib import ExitStack
import json
import math
from pathlib import Path
import subprocess
import sys
from time import perf_counter

from common import ROOT, digest, read_json
from native_fp32_reference import M11_SHA256, output_path, require_hashes
from evaluate_native_fp32 import (REFERENCE_SHA256, row_compare, compare_interactions,
                                  compare_controls, wire)
from quantization_m11 import input_paths, latency, compare
from evaluate_pipeline import PipelineRunner
from evaluate_interactions import load_cases, summarize
from local_pipeline import JsonProcess, load_catalog, worker

NATIVE_SHA = '735ced0c51a2ffcb2d243966497cd0186b211dfbb5b8309fe38dbdca610128a8'
VARIANTS = ('f32-control', 'q8-0', 'q4-0')


def inspect_row(expected, actual, threshold):
    """Quantization may change numeric output, never the input/output contract."""
    diagnostic = row_compare(expected, actual, threshold)
    observed = actual['prediction']
    previous = expected['prediction']
    contract = [k for k in ('encoding', 'input', 'tokens', 'limitations',
                            'invalid_probability_distribution', 'inconsistent_ranking',
                            'inconsistent_top1', 'inconsistent_gate') if k in diagnostic['fields']]
    if expected['logits'] is None:
        if any(k in diagnostic['fields'] for k in ('predicted_label', 'abstained', 'abstention_reason',
                                                    'top_candidates.labels', 'top_candidates.scores', 'score')):
            contract.append('blank_or_overlength_behavior')
    else:
        logits, probs = actual['logits'], actual['probabilities']
        largest = max(logits)
        exp = [math.exp(v - largest) for v in logits]
        total = sum(exp)
        if max(abs(x / total - p) for x, p in zip(exp, probs, strict=True)) > 1e-6:
            contract.append('softmax_consistency')
        if observed['abstention_reason'] in ('blank_input', 'overlength'):
            contract.append('unexpected_input_rejection')
    diagnostic['contract_fields'] = contract
    diagnostic['top1_changed'] = previous['predicted_label'] != observed['predicted_label']
    diagnostic['top3_changed'] = [x['label'] for x in previous['top_candidates']] != [x['label'] for x in observed['top_candidates']]
    diagnostic['abstention_reason_changed'] = previous['abstention_reason'] != observed['abstention_reason']
    return diagnostic


def reference_anchor(reference, native, m11):
    """Re-derive the saved M12.1 acceptance, not its known stale boolean flags."""
    expected = reference['rows'] + reference['boundaries']
    if len(expected) != 623 or len(native['raw']) != len(expected):
        raise ValueError('Frozen raw coverage mismatch')
    for a, b in zip(expected, native['raw'], strict=True):
        if a['case'] != b['case'] or row_compare(a, {k: v for k, v in b.items() if k != 'case'}, reference['gate']['threshold'])['fields']:
            raise ValueError('Native FP32 numerical anchor differs')
    if (compare_interactions(m11['rows'], native['rows']) or compare_interactions(m11['stress'], native['stress'])
            or not compare_controls(m11['controls'], native['controls']) or m11['counts'] != native['counts']):
        raise ValueError('Native FP32 behavior anchor differs')


def compare_variant(base, new, diagnostics, variant, reference):
    # M11 comparator intentionally ignores only raw model trace in behavioral decisions.
    # Canonicalize first: live tuples must not compare unequal to frozen JSON arrays.
    # The common frozen input fingerprints have already been independently verified.
    b = wire({**base, 'raw': base['raw'][:608]})
    n = wire({**new, 'raw': new['raw'][:608]})
    result = compare(b, n)
    resources = new['resources']
    checks = {
        'exact_input_and_output_contract': not any(d['contract_fields'] for d in diagnostics),
        'behavior_parity': result['behavior_pass'],
        'correctness_counts': new['counts'] == base['counts'] and new['counts']['incorrect_proposal'] == 0,
        'raw_accuracy_per_suite': all((v['fp32_correct'] - v['candidate_correct']) * 100 <= v['total'] for v in result['raw']['by_suite'].values()),
        'median_under_20ms': resources['raw_warm_latency']['median_ms'] < 20,
        'rss_under_100mib': resources['rss_delta_after_raw_kib'] < 102400,
    }
    if variant == 'f32-control':
        checks['strict_fp32_numerical'] = not any(d['fields'] for d in diagnostics)
        # Also compare directly against Python to avoid an extra tolerance allowance.
        checks['strict_python_numerical'] = all(not row_compare(a, {k: v for k, v in b.items() if k != 'case'}, reference['gate']['threshold'])['fields']
                                                 for a, b in zip(reference['rows'] + reference['boundaries'], new['raw'], strict=True))
        checks['strict_fp32_behavior_trace'] = (not compare_interactions(base['rows'], new['rows'])
                                               and not compare_interactions(base['stress'], new['stress'])
                                               and compare_controls(base['controls'], new['controls']))
        # This control uses an intentionally uncompressed file; resource metrics are diagnostic.
        checks.pop('rss_under_100mib')
        checks.pop('median_under_20ms')
    else:
        checks['size_under_25mib'] = resources['gguf_bytes'] <= 25 * 1024**2
        checks['rss_below_native_fp32'] = resources['memory_after_raw']['rss_kib'] < base['resources']['memory_after_raw']['rss_kib']
    return {'checks': checks, 'passed': all(checks.values()), 'behavior_and_raw': result,
            'numerical': {'max_logit_error': max(d['max_logit_error'] for d in diagnostics),
                          'max_probability_error': max(d['max_probability_error'] for d in diagnostics),
                          'top1_changes': sum(d['top1_changed'] for d in diagnostics),
                          'top3_changes': sum(d['top3_changed'] for d in diagnostics),
                          'abstention_reason_changes': sum(d['abstention_reason_changed'] for d in diagnostics),
                          'rows': diagnostics}}


def evaluate(args, variant, target, cases, stress, catalog, reference, native, common_hashes):
    gguf = target.parent / (variant + '.gguf')
    start = perf_counter()
    subprocess.run([str(args.classifier.resolve()), 'convert', str(args.model.resolve()), variant, str(gguf.resolve())],
                   check=True, timeout=180, stdout=subprocess.DEVNULL)
    conversion_ms = (perf_counter() - start) * 1000
    model_hash = digest(gguf)
    threshold = reference['gate']['threshold']
    with ExitStack() as stack:
        start = perf_counter()
        process = stack.enter_context(JsonProcess([str(args.classifier.resolve()), 'serve', str(args.model.resolve()),
                                                   variant, str(gguf.resolve()), model_hash], 120))
        ready = process.read()
        cold = (perf_counter() - start) * 1000
        if (ready.get('ready') is not True or ready['variant'] != variant or ready['gguf_sha256'] != model_hash
                or ready['threads'] != 1 or ready['threshold'] != threshold):
            raise ValueError('Native quantized startup mismatch')
        first = process.request(cases[0]['text'])
        cold_first = (perf_counter() - start) * 1000
        raw = [{'case': row['case'], **process.request(row['case']['text'])} for row in native['raw']]
        diagnostics = [inspect_row(a, {k: v for k, v in b.items() if k != 'case'}, threshold)
                       for a, b in zip(native['raw'], raw, strict=True)]
        after_raw = process.request({'stats': True})
        if any(d['contract_fields'] for d in diagnostics):
            raise ValueError('Classifier output contract failed; refusing interaction replay: ' + str([d for d in diagnostics if d['contract_fields']][:3]))
        recognize = worker(stack, args.binary, args.catalog, 'compositional').request
        validate = worker(stack, args.binary, args.catalog, 'grammar').request
        def predict(text):
            # Replay executes live inference, not reference predictions.
            return process.request(text)['prediction']
        runner = PipelineRunner(recognize, validate, predict, catalog)
        rows = [runner.evaluate(case) for case in cases]
        controls = runner.controls()
        stress_rows = []
        for c in stress:
            initial, n, p, elapsed = runner.begin(c['text'])
            stress_rows.append({'case': c, 'initial': initial, 'native': n, 'model': p, 'initial_ms': elapsed})
        after_replay = process.request({'stats': True})
    if digest(gguf) != model_hash:
        raise ValueError('GGUF changed during evaluation')
    resources = {'gguf_bytes': gguf.stat().st_size, 'conversion_ms_separate_process': conversion_ms,
                 'threads': ready['threads'], 'load_including_hashes_ms': ready['load_ms'], 'cold_process_ready_ms': cold,
                 'cold_process_first_response_ms': cold_first, 'first_inference_ms': first['prediction']['inference_ms'],
                 'memory_before_model': ready['before'], 'memory_after_load': ready['after_load'], 'memory_after_raw': after_raw,
                 'memory_after_replay': after_replay, 'rss_delta_after_raw_kib': after_raw['rss_kib'] - ready['before']['rss_kib'],
                 'raw_warm_latency': latency([r['prediction']['inference_ms'] for r in raw[:608]])}
    new = {'variant': variant, 'sha256': common_hashes, 'gguf_sha256': model_hash, 'resources': resources,
           **summarize(rows), 'rows': rows, 'stress': stress_rows, 'controls': controls, 'raw': raw}
    new['comparison'] = compare_variant(native, new, diagnostics, variant, reference)
    return new


def run(args):
    target = output_path(args.output)
    if any((target.parent / (v + '.gguf')).exists() for v in VARIANTS):
        raise ValueError('Existing GGUF evidence; choose a fresh --output directory under local/')
    require_hashes({'reference': args.reference, 'm11': args.m11_report, 'native': args.native_report},
                   {'reference': REFERENCE_SHA256, 'm11': M11_SHA256, 'native': NATIVE_SHA})
    reference, native, m11 = map(read_json, (args.reference, args.native_report, args.m11_report))
    fp = next(v for v in m11['variants'] if v['variant'] == 'fp32')
    reference_anchor(reference, native, fp)
    paths = input_paths(args)
    if set(paths) != set(fp['sha256']):
        raise ValueError('Frozen artifact set differs from M11')
    require_hashes(paths, fp['sha256'])
    for name in ('Cargo.toml', 'Cargo.lock', 'main.rs', 'frozen.rs'):
        path = ROOT / 'native-fp32' / ('src' if name.endswith('.rs') else '') / name
        paths['native/' + name] = path
        require_hashes({'native/' + name: path}, native['sha256'])
    paths.update({'reference': args.reference, 'm11': args.m11_report, 'native': args.native_report,
                  'classifier': args.classifier, 'native/quantized_bert.rs': ROOT / 'native-fp32/src/quantized_bert.rs',
                  'native/isle-nlu-quant.rs': ROOT / 'native-fp32/src/bin/isle-nlu-quant.rs',
                  'source/evaluate_native_quantization.py': Path(__file__).resolve(),
                  'source/evaluate_native_fp32.py': ROOT / 'training/evaluate_native_fp32.py'})
    hashes = {k: digest(v) for k, v in paths.items()}
    # Reuse M11 comparison's fingerprint contract for common inputs only; candidate provenance is separate.
    common_hashes = fp['sha256']
    native = {**native, 'sha256': common_hashes}
    catalog = load_catalog(args.catalog)
    cases = load_cases(args.cases, catalog)
    stress = [json.loads(l) for l in args.stress.read_text(encoding='utf-8').splitlines() if l.strip()]
    if len(cases) != 200 or len(stress) != 408 or [r['case'] for r in reference['rows']] != cases + stress:
        raise ValueError('Frozen evaluation input alignment mismatch')
    target.parent.mkdir(parents=True, exist_ok=True)
    variants, failures = [], {}
    for variant in VARIANTS:
        print(f'Evaluating {variant}', file=sys.stderr, flush=True)
        try:
            item = evaluate(args, variant, target, cases, stress, catalog, reference, native, common_hashes)
            variants.append(item)
            if variant == 'f32-control' and not item['comparison']['passed']:
                break  # Do not interpret quantization until alternate architecture is proven.
        except (OSError, RuntimeError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            failures[variant] = str(exc)
            if variant == 'f32-control':
                break
    if hashes != {k: digest(v) for k, v in paths.items()}:
        raise ValueError('Frozen inputs changed during evaluation')
    passed = [v['variant'] for v in variants if v['variant'] != 'f32-control' and v['comparison']['passed']]
    report = {'schema': 'isle-m12.2-native-quantization-v1', 'sha256': hashes,
              'native_fp32_resources': native['resources'], 'variants': variants, 'failures': failures,
              'eligible_candidates': passed, 'passed': bool(passed) and not failures,
              'limitations': 'AI-authored dry-run; scripted choices, no real execution. Block-quantized stored weights; Candle quantizes activation blocks internally for quantized matmul. FP32 norms, biases, pooler, classifier and non-word embeddings. Resource snapshots are classifier process only. No exhaustive tuning.'}
    with target.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write('\n')
    print(json.dumps({'report': str(target), 'sha256': digest(target), 'failures': failures,
                      'eligible_candidates': passed,
                      'variants': {v['variant']: {'checks': v['comparison']['checks'], 'resources': v['resources'],
                          'behavior_and_raw': {k: x for k,x in v['comparison']['behavior_and_raw'].items() if k != 'raw'}} for v in variants}}, indent=2))
    return 0 if report['passed'] else 1


def main():
    p = argparse.ArgumentParser(description=__doc__)
    defaults = {'model': 'local/training/milestone8.1c/checkpoint', 'gate-data': 'local/training/milestone8.1b/data-v1',
                'cases': 'evaluation/m9/automated-cases.json', 'stress': 'local/m9/synthetic/responses.jsonl',
                'binary': 'target/release/isle-local-nlu', 'catalog': 'datasets/grammar-applications.json',
                'm11-report': 'local/m11/quantization-report.json', 'reference': 'local/m12.1/python-reference.json',
                'native-report': 'local/m12.1/native-report.json', 'classifier': 'local/m12.1/target/release/isle-nlu-quant',
                'output': 'local/m12.2/report.json'}
    for name, value in defaults.items():
        p.add_argument('--' + name, type=Path, default=ROOT / value)
    return run(p.parse_args())


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        print(f'M12.2 error: {exc}', file=sys.stderr)
        raise SystemExit(2)
