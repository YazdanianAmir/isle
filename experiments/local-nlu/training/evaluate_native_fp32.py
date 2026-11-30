#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare native FP32 to the frozen Python/M11 reference; dry-run M10 only."""
import argparse
from contextlib import ExitStack
import json
import math
from pathlib import Path
import sys
from time import perf_counter

from common import LABELS, ROOT, digest, read_json
from native_fp32_reference import M11_SHA256, anchor_differences, output_path, require_hashes
from quantization_m11 import input_paths, latency, strip, TIMINGS
from evaluate_pipeline import PipelineRunner
from evaluate_interactions import load_cases, summarize
from local_pipeline import JsonProcess, load_catalog, worker

REFERENCE_SHA256 = 'f1f56ac01f2d05ca67e7308ffed551d024e0d212ced4171605d85fd31cffdb75'
LOGIT_ATOL = 1e-4
PROB_ATOL = 1e-5


def number(x):
    return type(x) in (float, int) and math.isfinite(x)


def delta(expected, actual):
    if expected is None and actual is None:
        return 0.0
    if (not isinstance(expected, list) or not isinstance(actual, list)
            or len(expected) != 18 or len(actual) != 18
            or not all(number(x) for x in expected + actual)):
        raise ValueError('Missing, malformed or nonfinite vector')
    return max(abs(a - b) for a, b in zip(expected, actual, strict=True))


def row_compare(expected, actual, threshold):
    """Independent checks of all outputs and categorical behavior."""
    diffs = []
    if set(actual) != {'prediction', 'encoding', 'logits', 'probabilities'}:
        raise ValueError('Unexpected native output contract')
    if expected['encoding'] != actual['encoding']:
        diffs.append('encoding')
    logits = delta(expected['logits'], actual['logits'])
    probabilities = delta(expected['probabilities'], actual['probabilities'])
    if logits > LOGIT_ATOL:
        diffs.append('logits')
    if probabilities > PROB_ATOL:
        diffs.append('probabilities')
    pred = actual['prediction']
    if not number(pred['inference_ms']) or pred['inference_ms'] < 0:
        raise ValueError('Invalid inference timing')
    if set(pred) != set(expected['prediction']) | {'inference_ms'}:
        raise ValueError('Unexpected prediction fields')
    diffs.extend(anchor_differences(expected['prediction'], pred))
    # Ensure prediction is actually derived from the returned vector, not stale.
    if actual['probabilities'] is not None:
        probs = actual['probabilities']
        if any(not 0 <= v <= 1 for v in probs) or abs(sum(probs) - 1) > 1e-6:
            diffs.append('invalid_probability_distribution')
        order = sorted(range(18), key=lambda i: -probs[i])[:3]
        if pred['top_candidates'] != [{'label': LABELS[i], 'score': probs[i]} for i in order]:
            diffs.append('inconsistent_ranking')
        best = order[0]
        if pred['predicted_label'] != LABELS[best] or pred['score'] != probs[best]:
            diffs.append('inconsistent_top1')
        reason = ('non_action_class' if best >= 14 else
                  'below_validation_threshold' if probs[best] < threshold else None)
        if pred['abstention_reason'] != reason or pred['abstained'] != (reason is not None):
            diffs.append('inconsistent_gate')
    return {'id': expected['case']['id'], 'fields': diffs,
            'max_logit_error': logits, 'max_probability_error': probabilities}


def wire(value):
    """Use the same JSON representation as the frozen reports (tuples -> arrays)."""
    return json.loads(json.dumps(value, allow_nan=False))


def compare_interactions(base, actual):
    """Preserve every recorded decision, including model trace, not just accuracy."""
    if len(base) != len(actual):
        raise ValueError('Interaction coverage mismatch')
    changes = []
    for a, b in zip(wire(base), wire(actual), strict=True):
        if a['case'] != b['case']:
            raise ValueError('Interaction alignment mismatch')
        x, y = strip(a, TIMINGS), strip(b, TIMINGS)
        old, new = x.pop('model'), y.pop('model')
        fields = [k for k in sorted(x.keys() | y.keys())
                  if k not in x or k not in y or x[k] != y[k]]
        if old is None or new is None:
            if old != new:
                fields.append('model_call')
        else:
            fields += ['model.' + k for k in anchor_differences(old, new)]
        if fields:
            changes.append({'id': a['case']['id'], 'fields': fields})
    return changes


def compare_controls(base, actual):
    """Require every control to pass and match exactly at the JSON boundary."""
    return (len(base) == len(actual) == 20
            and all(c['status'] == 'passed' for c in actual)
            and wire(base) == wire(actual))


def run(args):
    target = output_path(args.output)
    require_hashes({'reference': args.reference, 'm11': args.m11_report},
                   {'reference': REFERENCE_SHA256, 'm11': M11_SHA256})
    reference, report = read_json(args.reference), read_json(args.m11_report)
    base = next(v for v in report['variants'] if v['variant'] == 'fp32')
    # Verify all original model, binary, catalog, corpus and runtime source hashes.
    paths = input_paths(args)
    if set(paths) != set(base['sha256']):
        raise ValueError('Frozen artifact set differs from M11')
    require_hashes(paths, base['sha256'])
    paths.update({'reference': args.reference, 'm11': args.m11_report,
                  'classifier': args.classifier,
                  'native/Cargo.toml': ROOT / 'native-fp32/Cargo.toml',
                  'native/Cargo.lock': ROOT / 'native-fp32/Cargo.lock',
                  'native/main.rs': ROOT / 'native-fp32/src/main.rs',
                  'native/frozen.rs': ROOT / 'native-fp32/src/frozen.rs',
                  'source/evaluate_native_fp32.py': Path(__file__).resolve(),
                  'source/native_fp32_reference.py': ROOT / 'training/native_fp32_reference.py'})
    require_hashes({'source/native_fp32_reference.py': paths['source/native_fp32_reference.py']}, reference['sha256'])
    hashes = {k: digest(v) for k, v in paths.items()}
    catalog = load_catalog(args.catalog)
    cases = load_cases(args.cases, catalog)
    stress = [json.loads(line) for line in args.stress.read_text(encoding='utf-8').splitlines() if line.strip()]
    if [r['case'] for r in reference['rows']] != cases + stress or len(cases) != 200 or len(stress) != 408:
        raise ValueError('Reference input alignment mismatch')
    with ExitStack() as stack:
        started = perf_counter()
        process = stack.enter_context(JsonProcess([str(args.classifier.resolve()), str(args.model.resolve())], 120))
        ready = process.read()
        cold_ms = (perf_counter() - started) * 1000
        if ready.get('ready') is not True or ready['threads'] != 1 or ready['threshold'] != reference['gate']['threshold']:
            raise ValueError('Native startup configuration mismatch')
        first = process.request(cases[0]['text'])
        cold_first_ms = (perf_counter() - started) * 1000
        # All rows are subsequently timed warm; the initial inference is separately recorded.
        expected = reference['rows'] + reference['boundaries']
        raw = [{'case': r['case'], **process.request(r['case']['text'])} for r in expected]
        comparisons = [row_compare(a, {k: v for k, v in b.items() if k != 'case'}, reference['gate']['threshold'])
                       for a, b in zip(expected, raw, strict=True)]
        after_raw = process.request({'stats': True})
        native = worker(stack, args.binary, args.catalog, 'compositional').request
        validate = worker(stack, args.binary, args.catalog, 'grammar').request
        # Real live classifier calls, not cached reference responses.
        runner = PipelineRunner(native, validate, lambda text: process.request(text)['prediction'], catalog)
        rows = [runner.evaluate(c) for c in cases]
        controls = runner.controls()
        stress_rows = []
        for c in stress:
            initial, n, p, elapsed = runner.begin(c['text'])
            stress_rows.append({'case': c, 'initial': initial, 'native': n, 'model': p, 'initial_ms': elapsed})
        after_replay = process.request({'stats': True})
    if hashes != {k: digest(v) for k, v in paths.items()}:
        raise ValueError('Input artifacts changed during evaluation')
    typed_diffs = compare_interactions(base['rows'], rows)
    stress_diffs = compare_interactions(base['stress'], stress_rows)
    control_ok = compare_controls(base['controls'], controls)
    summary = summarize(rows)
    correctness_ok = summary['counts'] == base['counts'] and summary['counts']['incorrect_proposal'] == 0
    warm = latency([r['prediction']['inference_ms'] for r in raw[:608]])
    rss_delta = after_raw['rss_kib'] - ready['before']['rss_kib']
    checks = {'reference_and_artifacts': True,
              'all_logits_probabilities_tokenizer_and_prediction_parity': not any(c['fields'] for c in comparisons),
              'typed_behavior': not typed_diffs, 'stress_behavior': not stress_diffs,
              'controls': control_ok, 'correctness_counts': correctness_ok,
              'median_under_20ms': warm['median_ms'] < 20}
    return {'schema': 'isle-m12.1-native-fp32-v1', 'sha256': hashes,
            'checks': checks, 'passed': all(checks.values()),
            'numerical': {'logit_atol': LOGIT_ATOL, 'probability_atol': PROB_ATOL,
                          'max_logit_error': max(c['max_logit_error'] for c in comparisons),
                          'max_probability_error': max(c['max_probability_error'] for c in comparisons),
                          'rows': comparisons},
            'typed_differences': typed_diffs, 'stress_differences': stress_diffs,
            'resources': {'threads': ready['threads'], 'load_including_hashes_ms': ready['load_ms'],
                          'cold_process_ready_ms': cold_ms, 'cold_process_first_response_ms': cold_first_ms,
                          'first_inference_ms': first['prediction']['inference_ms'],
                          'memory_before_model': ready['before'], 'memory_after_load': ready['after_load'],
                          'memory_after_raw': after_raw, 'memory_after_replay': after_replay,
                          'rss_delta_after_raw_kib': rss_delta, 'rss_under_100mib_target': rss_delta < 102400,
                          'safetensors_bytes': (args.model / 'model.safetensors').stat().st_size,
                          'raw_warm_latency': warm, 'python_m11_resources': base['resources']},
            **summary, 'rows': rows, 'stress': stress_rows, 'controls': controls, 'raw': raw,
            'limitations': 'AI-authored dry-run only. No desktop execution. RSS is classifier process only; load includes hash checks; warm timings exclude IPC but include tokenization and diagnostic conversion. No production acceptance.'}, target


def main():
    p = argparse.ArgumentParser(description=__doc__)
    defaults = {'model': 'local/training/milestone8.1c/checkpoint',
                'gate-data': 'local/training/milestone8.1b/data-v1',
                'cases': 'evaluation/m9/automated-cases.json', 'stress': 'local/m9/synthetic/responses.jsonl',
                'binary': 'target/release/isle-local-nlu', 'catalog': 'datasets/grammar-applications.json',
                'm11-report': 'local/m11/quantization-report.json', 'reference': 'local/m12.1/python-reference.json',
                'classifier': 'local/m12.1/target/release/isle-nlu-fp32', 'output': 'local/m12.1/native-report.json'}
    for name, value in defaults.items():
        p.add_argument('--' + name, type=Path, default=ROOT / value)
    report, target = run(p.parse_args())
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write('\n')
    print(json.dumps({'report': str(target), 'sha256': digest(target), 'checks': report['checks'],
                      'numerical': {k: v for k, v in report['numerical'].items() if k != 'rows'},
                      'resources': report['resources']}, indent=2, allow_nan=False))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        print(f'M12.1 evaluation error: {exc}', file=sys.stderr)
        raise SystemExit(2)
