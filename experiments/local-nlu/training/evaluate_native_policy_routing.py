#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""M13.2: Rust decides and validates; Python only transports inputs and evaluates."""
import argparse
from contextlib import ExitStack
import itertools
import json
from pathlib import Path
import sys
from time import perf_counter
import tomllib

from common import ROOT, digest, read_json
from native_fp32_reference import M11_SHA256, output_path, require_hashes
from evaluate_native_fp32 import REFERENCE_SHA256, row_compare, wire
from evaluate_native_quantization import NATIVE_SHA, reference_anchor
from evaluate_native_policy_choice import compare
from quantization_m11 import input_paths
from evaluate_pipeline import PipelineRunner
from evaluate_interactions import load_cases, summarize
from local_pipeline import JsonProcess, load_catalog, worker

M13_1_SHA = '22a44da048e203f9e0802c1dcdc32b348515268b695e03068d47d033da09dd3d'


def forbidden(*_args, **_kwargs):
    raise ValueError('Python policy or grammar validation invoked in Rust routing evaluation')


class NativeRoutingSession:
    """One lazy model handshake, one native turn, and separately counted validations."""
    def __init__(self, process, count_validation):
        self.process, self.count_validation = process, count_validation
        self.pending = None
        self.turn = self.validations = self.routing_validations = self.choice_validations = 0

    def _accept(self, result, beginning):
        if set(result) != {'row', 'pending', 'turn', 'validation_calls'}:
            raise ValueError('Unexpected policy worker response')
        if (type(result['pending']) is not bool or type(result['turn']) is not int
                or type(result['validation_calls']) is not int or not isinstance(result['row'], dict)):
            raise ValueError('Malformed policy worker response')
        row = result['row']
        if result['turn'] != self.turn + int(beginning):
            raise ValueError('Policy turn mismatch')
        calls = result['validation_calls'] - self.validations
        if calls not in (0, 1):
            raise ValueError('Unexpected grammar validation count')
        if result['pending'] != (beginning and row.get('decision') == 'explicit_choice_required'):
            raise ValueError('Unexpected pending state')
        if result['pending'] and row.get('turn') != result['turn']:
            raise ValueError('Menu turn mismatch')
        if row.get('decision') == 'requires_confirmation':
            expected_calls = int(not beginning or row.get('reason') == 'canonical_native_validation')
            if calls != expected_calls or (beginning and row.get('reason') not in ('native_fast_path', 'canonical_native_validation')):
                raise ValueError('Proposal without required native evidence or validation')
        self.turn = result['turn']
        self.validations = result['validation_calls']
        self.pending = True if result['pending'] else None
        if beginning:
            self.routing_validations += calls
        else:
            self.choice_validations += calls
        self.count_validation(calls)
        return row

    def route(self, native, get_model):
        self.pending = None
        result = self.process.request({'command': 'route', 'native': native})
        consulted = False
        if result.get('need_model') is True:
            expected = {'need_model': True, 'turn': self.turn + 1, 'input': native['input'],
                        'pending': False, 'validation_calls': self.validations}
            if result != expected or type(result['turn']) is not int or type(result['validation_calls']) is not int:
                raise ValueError('Malformed or stale model request')
            consulted = True
            model = get_model()
            result = self.process.request({'command': 'resume', 'turn': expected['turn'], 'model': model})
        row = self._accept(result, True)
        if row.get('input') != native['input'] or row.get('model_consulted') is not consulted:
            raise ValueError('Routing response does not match model invocation or input')
        return row

    def select(self, turn, operation, *, level=None, desktop_id=None):
        return self._accept(self.process.request({'command': 'select', 'turn': turn, 'operation': operation,
                                                 'level': level, 'desktop_id': desktop_id}), False)


class RoutingRunner(PipelineRunner):
    """Reuse test fixtures/scoring, but no Python runtime routing or validation."""
    def __init__(self, native, predict, catalog, process):
        super().__init__(native, forbidden, predict, catalog)
        self.policy = forbidden
        self.session = NativeRoutingSession(process, self._count_validation)

    def _count_validation(self, count):
        self.validation_calls += count

    def begin(self, text):
        start = perf_counter()
        native = self.native(text)
        if native.get('input') != text or native.get('engine') != 'compositional':
            raise ValueError('Native input/engine mismatch')
        predictions = []
        def get_model():
            value = self.predict(text)
            predictions.append(value)
            return value
        row = self.session.route(native, get_model)
        if len(predictions) != int(row['model_consulted']):
            raise ValueError('Unexpected model invocation count')
        return row, native, predictions[0] if predictions else None, (perf_counter() - start) * 1000


def locked_packages(path):
    return tomllib.loads(path.read_text(encoding='utf-8'))['package']


def package_identity(package):
    return (package['name'], package['version'], package.get('source'), package.get('checksum'))


def dependency_audit(policy, original, fp32):
    allowed = {package_identity(p) for path in (original, fp32) for p in locked_packages(path) if p.get('source')}
    resolved = [package_identity(p) for p in locked_packages(policy) if p.get('source')]
    new = sorted(set(resolved) - allowed)
    if new:
        raise ValueError(f'Unexpected external dependency versions/checksums: {new}')
    return {'external_packages': len(resolved), 'unapproved_packages': new}


def fixture_matrix(process, validate, catalog):
    """Differential test only. Python oracle is never used in live replay."""
    from local_pipeline import ChoiceSession, decide
    from test_verify_candidate import native, prediction
    from test_routing_v4 import app_fixture
    s = NativeRoutingSession(process, lambda _n: None)
    old_count = 0
    def counted(query):
        nonlocal old_count
        old_count += 1
        return validate(query)
    old = ChoiceSession(catalog, counted)
    cases = []
    for scope, neg, kind, candidate in itertools.product(
            ('command', 'polite_request', 'indirect_request', 'preference', 'ambiguous',
             'informational_question', 'quoted_or_reported', 'hypothetical', 'compound_request', 'alternatives', None),
            ('none', 'unresolved_or_prohibition', 'setting_name', None),
            ('unsupported', 'rejected', 'ambiguous', 'missing_parameters'),
            ('volume_set', 'brightness_set', 'unsupported')):
        text = 'Set the output volume to 27%.'
        cases.append((native(text, scope=scope, negation=neg, kind=kind), prediction(text, candidate)))
    # Reuse original proof and recovery families; these are synthetic protocol
    # fixtures, not a new independent language evaluation dataset.
    for text, family, candidate in (
        ('Would you adjust my audio level at twenty-seven percent?', 'volume', 'volume_down'),
        ('Decrease the system volume a little.', 'volume', 'volume_up'),
        ('Set screen to 50%.', 'brightness', 'brightness_set'),
        ('Make my screen slightly brighter.', 'brightness', 'brightness_down'),
        ('Set volume to 101%.', 'volume', 'volume_set'),
        ('Set volume to twenty twenty percent.', 'volume', 'volume_set'),
        ('Set microphone volume to 50%.', 'unknown', 'volume_set'),
        ('Set mıc input level to 50%.', 'unknown', 'volume_set'),
        ('Set mic\u0301 input level to 50%.', 'unknown', 'volume_set'),
        ('Use light appearance.', 'dark_mode', 'dark_on'),
        ('Switch my desktop out of Do Not Disturb.', 'dnd', 'dnd_on'),
        ('Open the screenshot tool.', 'screenshot', 'screenshot'),
        ('Open screenshots folder.', 'screenshot', 'screenshot'),
        ('Lock my computer.', 'screen_lock', 'lock'),
        ('Start Firefox app.', 'application', 'close_app'),
        ('Open Firefox and lock.', 'application', 'open_app'),
        ('Set volume to 27%.?!', 'volume', 'volume_set'),
        ('Set volume to 27%\nLock screen', 'volume', 'volume_set'),
        ('Set volume to 0.000001%.', 'volume', 'volume_set'),
    ):
        cases.append((native(text, family=family), prediction(text, candidate)))
    for text, neg in (('Enable Do Not Disturb.', 'setting_name'), ('Never enable Do Not Disturb.', 'setting_name'),
                      ('Enable Do Not Disturb and Do Not Disturb.', 'setting_name')):
        n = native(text, family='dnd', negation=neg, grammar='rejected')
        n['diagnostics']['grammar_outcome']['reason'] = 'negated'
        cases.append((n, prediction(text, 'dnd_on')))
    for n in (app_fixture(), app_fixture('Start Unknown App.', target='Unknown App'), app_fixture(neg='unresolved_or_prohibition')):
        cases.append((n, prediction(n['input'], 'open_app')))
    malformed = app_fixture()
    malformed['diagnostics']['analysis']['parameter']['span']['end'] += 1
    cases.append((malformed, prediction(malformed['input'], 'open_app')))
    failures = []
    for i, (n, model) in enumerate(cases):
        model_calls = [0, 0]
        def get(index):
            model_calls[index] += 1
            return model
        expected = old.begin(decide(n, lambda: get(0), catalog, counted))
        actual = s.route(n, lambda: get(1))
        if wire(expected) != wire(actual) or model_calls[0] != model_calls[1] or old_count != s.validations:
            failures.append({'index': i, 'input': n, 'model': model, 'expected': expected, 'actual': actual,
                             'model_calls': model_calls, 'validation_counts': [old_count, s.validations]})
    return {'cases': len(cases), 'differences': failures, 'passed': not failures}


def run(args):
    target = output_path(args.output)
    require_hashes({'reference': args.reference, 'm11': args.m11_report, 'native': args.native_report, 'm13_1': args.choice_report},
                   {'reference': REFERENCE_SHA256, 'm11': M11_SHA256, 'native': NATIVE_SHA, 'm13_1': M13_1_SHA})
    reference, historical, native_report = map(read_json, (args.reference, args.m11_report, args.native_report))
    fp32 = next(v for v in historical['variants'] if v['variant'] == 'fp32')
    reference_anchor(reference, native_report, fp32)
    choice_report = read_json(args.choice_report)
    anchor = compare(native_report, choice_report)
    if (not choice_report['passed'] or choice_report['rust_choice_validations'] != 108
            or choice_report['total_validations'] != 144 or anchor['typed_differences'] or anchor['stress_differences']
            or not all(anchor[k] for k in ('controls_exact', 'counts_exact', 'by_label_exact'))):
        raise ValueError('M13.1 choice evidence mismatch')
    require_hashes({'native/Cargo.lock': ROOT / 'native-fp32/Cargo.lock'}, native_report['sha256'])
    paths = input_paths(args)
    if set(paths) != set(fp32['sha256']):
        raise ValueError('Frozen artifact set differs from M11')
    require_hashes(paths, fp32['sha256'])
    require_hashes({'classifier': args.classifier}, native_report['sha256'])
    paths.update({'reference': args.reference, 'm11': args.m11_report, 'native': args.native_report,
                  'classifier': args.classifier, 'policy': args.policy, 'm13_1': args.choice_report,
                  'source/evaluate_native_policy_routing.py': Path(__file__).resolve(),
                  'source/evaluate_native_policy_choice.py': ROOT / 'training/evaluate_native_policy_choice.py',
                  'source/test_verify_candidate.py': ROOT / 'training/test_verify_candidate.py',
                  'source/test_routing_v4.py': ROOT / 'training/test_routing_v4.py',
                  'native-policy/src/routing.rs': ROOT / 'native-policy/src/routing.rs',
                  'native-fp32/Cargo.lock': ROOT / 'native-fp32/Cargo.lock',
                  'source/evaluate_native_fp32.py': ROOT / 'training/evaluate_native_fp32.py',
                  'source/evaluate_native_quantization.py': ROOT / 'training/evaluate_native_quantization.py',
                  'native-policy/Cargo.toml': ROOT / 'native-policy/Cargo.toml',
                  'native-policy/Cargo.lock': ROOT / 'native-policy/Cargo.lock',
                  'native-policy/src/main.rs': ROOT / 'native-policy/src/main.rs',
                  'Cargo.toml': ROOT / 'Cargo.toml', 'Cargo.lock': ROOT / 'Cargo.lock'})
    for path in sorted((ROOT / 'src').rglob('*.rs')):
        paths[str(path.relative_to(ROOT))] = path
    unchanged = {k: v for k, v in paths.items() if k in choice_report['sha256'] and k not in ('policy', 'native-policy/Cargo.toml', 'native-policy/Cargo.lock', 'native-policy/src/main.rs')}
    require_hashes(unchanged, choice_report['sha256'])
    dependencies = dependency_audit(ROOT / 'native-policy/Cargo.lock', ROOT / 'Cargo.lock', ROOT / 'native-fp32/Cargo.lock')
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
        policy_command = [str(args.policy.resolve()), str(args.catalog.resolve()), '--routing']
        # Independent test fixture workers: no oracle decisions enter the live runner.
        with ExitStack() as fixtures:
            oracle_validate = worker(fixtures, args.binary, args.catalog, 'grammar').request
            fixture_process = fixtures.enter_context(JsonProcess(policy_command, 30))
            matrix = fixture_matrix(fixture_process, oracle_validate, catalog)
        policy = stack.enter_context(JsonProcess(policy_command, 30))
        runner = RoutingRunner(native, lambda text: classifier.request(text)['prediction'], catalog, policy)
        rows = [runner.evaluate(c) for c in cases]
        controls = runner.controls()
        stress_rows = []
        for c in stress:
            initial, n, p, elapsed = runner.begin(c['text'])
            stress_rows.append({'case': c, 'initial': initial, 'native': n, 'model': p, 'initial_ms': elapsed})
        routing_validations = runner.session.routing_validations
        choice_validations = runner.session.choice_validations
        rust_validations = runner.session.validations
        total_validations = runner.validation_calls
    if hashes != {k: digest(v) for k, v in paths.items()}:
        raise ValueError('Input artifacts changed during evaluation')
    current = {**summarize(rows), 'rows': rows, 'stress': stress_rows, 'controls': controls}
    comparisons = {name: compare(base, current) for name, base in [('m11_fp32', fp32), ('m12_1_native', native_report), ('m13_1_choice', choice_report)]}
    checks = {'fp32_numerical': True, 'differential_fixtures': matrix['passed'],
              'rust_routing_validation_count': routing_validations == 36,
              'rust_choice_validation_count': choice_validations == 108,
              'rust_total_validation_count': rust_validations == total_validations == 144,
              'no_new_external_packages': not dependencies['unapproved_packages']}
    for name, c in comparisons.items():
        checks[name] = (not c['typed_differences'] and not c['stress_differences']
                        and c['controls_exact'] and c['counts_exact'] and c['by_label_exact'])
    report = {'schema': 'isle-m13.2-native-routing-v1', 'sha256': hashes,
              'passed': all(checks.values()), 'checks': checks, 'comparisons': comparisons,
              'numerical': numerical, 'raw': raw, **current,
              'rust_choice_validations': choice_validations, 'rust_routing_validations': routing_validations,
              'total_validations': total_validations, 'differential_fixtures': matrix, 'dependencies': dependencies,
              'limitations': 'Staged routing seam: Rust owns routing, menu state and canonical validation. Python transports native diagnostics and lazily requested FP32 predictions only; Python oracle is used for separate differential fixtures. No execution, authorization, independent human evaluation or consolidated in-process runtime. IPC timing is diagnostic only.'}
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write('\n')
    print(json.dumps({'report': str(target), 'sha256': digest(target), 'checks': checks,
                      'comparisons': {k: {**v, 'typed_differences': len(v['typed_differences']),
                                          'stress_differences': len(v['stress_differences'])} for k, v in comparisons.items()},
                      'rust_choice_validations': choice_validations, 'rust_routing_validations': routing_validations,
              'total_validations': total_validations, 'differential_fixtures': {'cases': matrix['cases'], 'differences': len(matrix['differences'])}, 'dependencies': dependencies,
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
                'choice-report': 'local/m13.1/report.json',
                'policy': 'local/m13.2/target/release/isle-nlu-policy', 'output': 'local/m13.2/report.json'}
    for name, value in defaults.items():
        p.add_argument('--' + name, type=Path, default=ROOT / value)
    return run(p.parse_args())


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError) as exc:
        print(f'M13.2 evaluation error: {exc}', file=sys.stderr)
        raise SystemExit(2)
