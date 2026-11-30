#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""M13.1: live FP32/M10 routing, Rust one-shot choice and canonical grammar."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import sys

from common import ROOT, digest, read_json
from native_fp32_reference import M11_SHA256, output_path, require_hashes
from evaluate_native_fp32 import (REFERENCE_SHA256, compare_interactions,
                                  compare_controls, row_compare)
from evaluate_native_quantization import NATIVE_SHA, reference_anchor
from quantization_m11 import input_paths
from evaluate_pipeline import PipelineRunner
from evaluate_interactions import load_cases, summarize
from local_pipeline import JsonProcess, load_catalog, worker


class NativeChoiceSession:
    """Test adapter only; Rust owns pending state and invokes grammar in-process."""
    def __init__(self, process, count_validation):
        self.process, self.count_validation = process, count_validation
        self.pending = None
        self.turn = self.validations = 0

    def _request(self, payload):
        result = self.process.request(payload)
        if set(result) != {'row', 'pending', 'turn', 'validation_calls'}:
            raise ValueError('Unexpected policy worker response')
        if (type(result['pending']) is not bool or type(result['turn']) is not int
                or type(result['validation_calls']) is not int
                or not isinstance(result['row'], dict)):
            raise ValueError('Malformed policy worker response')
        beginning = payload['command'] == 'begin'
        if result['turn'] != self.turn + int(beginning):
            raise ValueError('Policy turn mismatch')
        calls = result['validation_calls'] - self.validations
        if calls not in ((0,) if beginning else (0, 1)):
            raise ValueError('Unexpected grammar validation count')
        row = result['row']
        if result['pending'] != (beginning and row.get('decision') == 'explicit_choice_required'):
            raise ValueError('Unexpected pending state')
        if beginning and result['pending'] and row.get('turn') != result['turn']:
            raise ValueError('Menu turn mismatch')
        if not beginning and row.get('decision') == 'requires_confirmation' and calls != 1:
            raise ValueError('Proposal without canonical validation')
        self.turn = result['turn']
        self.validations = result['validation_calls']
        self.pending = True if result['pending'] else None
        self.count_validation(calls)
        return row

    def begin(self, row):
        return self._request({'command': 'begin', 'row': row})

    def select(self, turn, operation, *, level=None, desktop_id=None):
        return self._request({'command': 'select', 'turn': turn, 'operation': operation,
                              'level': level, 'desktop_id': desktop_id})


def compare(base, current):
    return {'typed_differences': compare_interactions(base['rows'], current['rows']),
            'stress_differences': compare_interactions(base['stress'], current['stress']),
            'controls_exact': compare_controls(base['controls'], current['controls']),
            'counts_exact': base['counts'] == current['counts'] and current['counts']['incorrect_proposal'] == 0,
            'by_label_exact': base['by_label'] == current['by_label']}


def run(args):
    target = output_path(args.output)
    require_hashes({'reference': args.reference, 'm11': args.m11_report, 'native': args.native_report},
                   {'reference': REFERENCE_SHA256, 'm11': M11_SHA256, 'native': NATIVE_SHA})
    reference, historical, native_report = map(read_json, (args.reference, args.m11_report, args.native_report))
    fp32 = next(v for v in historical['variants'] if v['variant'] == 'fp32')
    reference_anchor(reference, native_report, fp32)
    paths = input_paths(args)
    if set(paths) != set(fp32['sha256']):
        raise ValueError('Frozen artifact set differs from M11')
    require_hashes(paths, fp32['sha256'])
    require_hashes({'classifier': args.classifier}, native_report['sha256'])
    paths.update({'reference': args.reference, 'm11': args.m11_report, 'native': args.native_report,
                  'classifier': args.classifier, 'policy': args.policy,
                  'source/evaluate_native_policy_choice.py': Path(__file__).resolve(),
                  'source/evaluate_native_fp32.py': ROOT / 'training/evaluate_native_fp32.py',
                  'source/evaluate_native_quantization.py': ROOT / 'training/evaluate_native_quantization.py',
                  'native-policy/Cargo.toml': ROOT / 'native-policy/Cargo.toml',
                  'native-policy/Cargo.lock': ROOT / 'native-policy/Cargo.lock',
                  'native-policy/src/main.rs': ROOT / 'native-policy/src/main.rs',
                  'Cargo.toml': ROOT / 'Cargo.toml', 'Cargo.lock': ROOT / 'Cargo.lock'})
    for path in sorted((ROOT / 'src').rglob('*.rs')):
        paths[str(path.relative_to(ROOT))] = path
    hashes = {k: digest(v) for k, v in paths.items()}
    catalog = load_catalog(args.catalog)
    cases = load_cases(args.cases, catalog)
    stress = [json.loads(line) for line in args.stress.read_text(encoding='utf-8').splitlines() if line.strip()]
    if len(cases) != 200 or len(stress) != 408 or [r['case'] for r in reference['rows']] != cases + stress:
        raise ValueError('Frozen case alignment mismatch')
    with ExitStack() as stack:
        classifier = stack.enter_context(JsonProcess([str(args.classifier.resolve()), str(args.model.resolve())], 120))
        ready = classifier.read()
        if ready.get('ready') is not True or ready['threads'] != 1 or ready['threshold'] != reference['gate']['threshold']:
            raise ValueError('Native classifier startup mismatch')
        # Separate numerical control: live FP32 must still match all reference rows.
        expected = reference['rows'] + reference['boundaries']
        raw = [{'case': r['case'], **classifier.request(r['case']['text'])} for r in expected]
        numerical = [row_compare(a, {k: v for k, v in b.items() if k != 'case'}, reference['gate']['threshold'])
                     for a, b in zip(expected, raw, strict=True)]
        if any(c['fields'] for c in numerical):
            raise ValueError('Live FP32 differs from frozen numerical reference; policy test not attempted')
        native = worker(stack, args.binary, args.catalog, 'compositional').request
        validate = worker(stack, args.binary, args.catalog, 'grammar').request
        policy = stack.enter_context(JsonProcess([str(args.policy.resolve()), str(args.catalog.resolve())], 30))
        runner = PipelineRunner(native, validate, lambda text: classifier.request(text)['prediction'], catalog)
        def count_validation(n):
            runner.validation_calls += n
        runner.session = NativeChoiceSession(policy, count_validation)
        rows = [runner.evaluate(c) for c in cases]
        controls = runner.controls()
        stress_rows = []
        for c in stress:
            initial, n, p, elapsed = runner.begin(c['text'])
            stress_rows.append({'case': c, 'initial': initial, 'native': n, 'model': p, 'initial_ms': elapsed})
        rust_validations = runner.session.validations
        total_validations = runner.validation_calls
    if hashes != {k: digest(v) for k, v in paths.items()}:
        raise ValueError('Input artifacts changed during evaluation')
    current = {**summarize(rows), 'rows': rows, 'stress': stress_rows, 'controls': controls}
    comparisons = {name: compare(base, current) for name, base in [('m11_fp32', fp32), ('m12_1_native', native_report)]}
    checks = {'fp32_numerical': True, 'rust_canonical_validation_count': rust_validations == 108}
    for name, c in comparisons.items():
        checks[name] = (not c['typed_differences'] and not c['stress_differences']
                        and c['controls_exact'] and c['counts_exact'] and c['by_label_exact'])
    report = {'schema': 'isle-m13.1-native-choice-v1', 'sha256': hashes,
              'passed': all(checks.values()), 'checks': checks, 'comparisons': comparisons,
              'numerical': numerical, 'raw': raw, **current,
              'rust_choice_validations': rust_validations, 'total_validations': total_validations,
              'limitations': 'Hybrid parity seam: Python M10 routing and evaluator retained. Rust owns one-shot menu state and selected-action grammar validation. No execution, authorization, independent human evaluation or full native pipeline. IPC timing is diagnostic only.'}
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write('\n')
    print(json.dumps({'report': str(target), 'sha256': digest(target), 'checks': checks,
                      'comparisons': {k: {**v, 'typed_differences': len(v['typed_differences']),
                                          'stress_differences': len(v['stress_differences'])} for k, v in comparisons.items()},
                      'rust_choice_validations': rust_validations, 'total_validations': total_validations,
                      'counts': current['counts']}, indent=2))
    return 0 if report['passed'] else 1


def main():
    p = argparse.ArgumentParser(description=__doc__)
    defaults = {'model': 'local/training/milestone8.1c/checkpoint',
                'gate-data': 'local/training/milestone8.1b/data-v1',
                'cases': 'evaluation/m9/automated-cases.json', 'stress': 'local/m9/synthetic/responses.jsonl',
                'binary': 'target/release/isle-local-nlu', 'catalog': 'datasets/grammar-applications.json',
                'm11-report': 'local/m11/quantization-report.json', 'reference': 'local/m12.1/python-reference.json',
                'native-report': 'local/m12.1/native-report.json', 'classifier': 'local/m12.1/target/release/isle-nlu-fp32',
                'policy': 'local/m13.1/target/release/isle-nlu-policy', 'output': 'local/m13.1/report.json'}
    for name, value in defaults.items():
        p.add_argument('--' + name, type=Path, default=ROOT / value)
    return run(p.parse_args())


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        print(f'M13.1 evaluation error: {exc}', file=sys.stderr)
        raise SystemExit(2)
