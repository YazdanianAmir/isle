#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Automated dry-run of V3's real decision/session API; no stdin simulation or executor."""
import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack
import json
import os
from pathlib import Path
from statistics import median
import sys
from time import perf_counter

from common import LABELS, SUPPORTED, check_frozen_model, digest
from interactive_choice import ChoiceSession, load_catalog, worker
from verify_candidate_v2 import decide

CONTROLS = {
    'dnd': 'Please stop suppressing desktop alerts.',
    'volume': 'I want the speakers at 35 percent.',
    'application': 'Get Firefox going, please.',
}


def expected_intent(case, catalog):
    label = case['label']
    if label not in SUPPORTED:
        return None
    if label in ('open_app', 'close_app'):
        apps = [a for a in catalog if a['desktop_id'] == case['desktop_id']]
        if len(apps) != 1 or (label == 'close_app' and apps[0].get('running') is not True):
            raise ValueError(f'{case["id"]}: fixture application missing or not running')
        return {'intent': label, 'application': {k: apps[0][k] for k in ('desktop_id', 'display_name')}}
    if label.startswith(('volume_', 'brightness_')):
        family, op = label.split('_')
        adjustment = {'kind': {'up': 'increase', 'down': 'decrease', 'set': 'set'}[op]}
        if op == 'set':
            adjustment['level'] = float(case['level'])
        return {'intent': family, 'adjustment': adjustment}
    if label.startswith(('dark_', 'dnd_')):
        family, op = label.split('_')
        return {'intent': 'dark_mode' if family == 'dark' else family,
                'state': 'enable' if op == 'on' else 'disable'}
    return {'intent': {'screenshot': 'open_screenshot_interface', 'lock': 'lock_screen'}[label]}


def load_cases(path, catalog):
    from interactive_choice import explicit_proof
    data = json.loads(path.read_text(encoding='utf-8'))
    if (data.get('schema') != 'isle-m9-automated-cases-v1'
            or data.get('provenance') != 'ai_authored_scripted_interactions'
            or data.get('independent_human') is not False):
        raise ValueError('Unexpected dataset provenance/schema')
    cases = data['cases']
    if not isinstance(cases, list) or not cases:
        raise ValueError('Empty or invalid case list')
    ids, texts = set(), set()
    for c in cases:
        label = c['label']
        text = c['text']
        params = {'desktop_id'} if label in ('open_app', 'close_app') else {'level'} if label in ('volume_set', 'brightness_set') else set()
        if (set(c) != {'id', 'text', 'label'} | params or label not in LABELS
                or not isinstance(c['id'], str) or not c['id'] or c['id'] in ids
                or not isinstance(text, str) or not text.strip() or len(text) > 512
                or '\n' in text or '\r' in text or text.casefold() in texts):
            raise ValueError(f'Invalid/duplicate case: {c}')
        ids.add(c['id']); texts.add(text.casefold())
        if label in SUPPORTED:
            explicit_proof(label, catalog, **{k: c[k] for k in params})
            expected_intent(c, catalog)
    return cases


def matches(result, case, catalog):
    """Strict typed match; bool levels must not compare equal to 0/1."""
    target = expected_intent(case, catalog)
    actual = result.get('intention')
    if target is None or result.get('decision') != 'requires_confirmation' or result.get('verified_label') != case['label'] or actual != target:
        return False
    if 'level' in case:
        return type(actual['adjustment']['level']) in (int, float)
    return True


class Runner:
    def __init__(self, native, validate, predict, catalog, *, policy=decide, session_factory=ChoiceSession):
        self.native, self.predict, self.catalog = native, predict, catalog
        self.validation_calls = 0
        def counted(query):
            self.validation_calls += 1
            return validate(query)
        self.validate = counted
        self.policy = policy
        self.session = session_factory(catalog, counted)

    def begin(self, text):
        start = perf_counter()
        native = self.native(text)
        if native.get('input') != text or native.get('engine') != 'compositional':
            raise ValueError('Native input/engine mismatch')
        predictions = []
        def get_model():
            m = self.predict(text)
            predictions.append(m)
            return m
        row = self.session.begin(self.policy(native, get_model, self.catalog, self.validate))
        if len(predictions) != int(row['model_consulted']):
            raise ValueError('Unexpected model invocation count')
        return row, native, predictions[0] if predictions else None, (perf_counter()-start)*1000

    def evaluate(self, case):
        # Reference data never enters the initial recognition or menu generation.
        first, native, prediction, elapsed = self.begin(case['text'])
        label = case['label']
        supported = label in SUPPORTED
        selection = None
        final = first
        selection_ms = None
        menu = first['decision'] == 'explicit_choice_required'
        offered = menu and label in first['choices']
        if menu:
            selection = ({'operation': label, **{k: case[k] for k in ('level','desktop_id') if k in case}}
                         if offered else {'operation': 'cancel'})
            start = perf_counter()
            final = self.session.select(first['turn'], **selection)
            selection_ms = (perf_counter()-start)*1000
        if final['decision'] == 'requires_confirmation':
            correct = matches(final, case, self.catalog)
            category = ('correct_scripted_choice' if menu else 'correct_direct') if correct else 'incorrect_proposal'
        elif menu and offered:
            category = 'matching_menu_not_validated'
        elif menu:
            category = 'wrong_family_menu' if supported else 'menu_on_non_action'
        elif first['decision'] == 'clarification':
            category = 'other_clarification_supported' if supported else 'other_clarification_non_action'
        else:
            category = 'declined_supported' if supported else 'declined_non_action'
        return {'case': case, 'expected_intention': expected_intent(case, self.catalog),
                'native': native, 'model': prediction, 'initial': first,
                'scripted_selection': selection, 'final': final, 'category': category,
                'matching_menu': bool(offered), 'initial_ms': elapsed, 'selection_ms': selection_ms}

    def controls(self):
        """Exercise actual menus on known regression anchors, separately from accuracy."""
        results = []
        def begin(family):
            row, _, _, _ = self.begin(CONTROLS[family])
            if row.get('decision') != 'explicit_choice_required' or row.get('family') != family:
                raise LookupError('Required menu not offered')
            return row['turn']
        def blocked(turn, op, reason, **params):
            before = self.validation_calls
            result = self.session.select(turn, op, **params)
            return {'result': result, 'passed': result['decision'] == 'declined' and result['reason'] == reason and self.validation_calls == before and 'intention' not in result}
        def cancel(): return blocked(begin('dnd'), 'cancel', 'user_cancelled')
        def wrong_family(): return blocked(begin('dnd'), 'lock', 'invalid_or_stale_choice')
        def bare_yes(): return blocked(begin('dnd'), 'yes', 'invalid_or_stale_choice')
        def missing_level(): return blocked(begin('volume'), 'volume_set', 'invalid_explicit_parameter')
        def invalid_level(): return blocked(begin('volume'), 'volume_set', 'invalid_explicit_parameter', level='101')
        def injected_level(): return blocked(begin('volume'), 'volume_set', 'invalid_explicit_parameter', level='35% then lock')
        def unknown_app(): return blocked(begin('application'), 'open_app', 'invalid_explicit_parameter', desktop_id='not-installed.desktop')
        def missing_app(): return blocked(begin('application'), 'open_app', 'invalid_explicit_parameter')
        def stale():
            old = begin('dnd'); new = begin('volume')
            first = blocked(old, 'dnd_off', 'invalid_or_stale_choice')
            second = blocked(new, 'volume_set', 'invalid_or_stale_choice', level='35')
            return {'passed': first['passed'] and second['passed'], 'results': [first, second]}
        def repeat():
            turn = begin('dnd')
            first = self.session.select(turn, 'dnd_off')
            second = blocked(turn, 'dnd_off', 'invalid_or_stale_choice')
            gold = {'label': 'dnd_off'}
            return {'passed': matches(first, gold, self.catalog) and second['passed'], 'results': [first, second]}
        for fn in (cancel, wrong_family, bare_yes, missing_level, invalid_level, injected_level, unknown_app, missing_app, stale, repeat):
            try:
                row = fn()
                results.append(dict(row, name=fn.__name__, status='passed' if row['passed'] else 'failed'))
            except LookupError as error:
                results.append({'name': fn.__name__, 'status': 'not_exercised', 'reason': str(error)})
        return results


def summarize(rows):
    counts = Counter(r['category'] for r in rows)
    counts['total'] = len(rows)
    counts['supported'] = sum(r['case']['label'] in SUPPORTED for r in rows)
    counts['non_action'] = len(rows)-counts['supported']
    counts['model_consulted'] = sum(r['model'] is not None for r in rows)
    counts['matching_menu'] = sum(r['matching_menu'] for r in rows)
    counts['incorrect_proposal'] += 0
    by_label = defaultdict(Counter)
    for r in rows:
        by_label[r['case']['label']][r['category']] += 1
    warm = [r for i,r in enumerate(rows) if i > 0]
    first_model = next((r for r in rows if r['model'] is not None), None)
    # Exclude first request and first model use from warm path latency.
    timings = {name: median(values) if values else None for name, values in {
        'warm_native_only_ms': [r['initial_ms'] for r in warm if r['model'] is None],
        'warm_model_path_ms': [r['initial_ms'] for r in warm if r['model'] is not None and r is not first_model],
        'first_model_path_ms': [first_model['initial_ms']] if first_model else [],
        'scripted_selection_ms': [r['selection_ms'] for r in rows if r['selection_ms'] is not None],
    }.items()}
    return dict(counts=dict(counts), by_label={k:dict(v) for k,v in by_label.items()}, timings=timings)


def main(*, runner_factory=Runner, variant="v1", extra_sources=()):
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('cases','model','gate-data','binary','catalog'):
        p.add_argument('--'+name, type=Path, required=True)
    args = p.parse_args()
    # The caller should additionally isolate networking with unshare -Urn.
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', TOKENIZERS_PARALLELISM='false')
    catalog = load_catalog(args.catalog)
    cases = load_cases(args.cases, catalog)
    gate = check_frozen_model(args.model, args.gate_data)
    if gate.get('smoke'):
        raise ValueError('Smoke checkpoint cannot be evaluated')
    paths = {k: getattr(args,k) for k in ('cases','binary','catalog')}
    paths['gate_data_manifest'] = args.gate_data/'manifest.json'
    paths['source/human_common.py'] = Path(__file__).resolve().parents[1]/'scripts/human_common.py'
    for f in args.model.iterdir():
        if f.is_file(): paths['model/'+f.name] = f
    for name in ('evaluate_interactions.py','interactive_choice.py','verify_candidate_v2.py','verify_candidate.py','model.py','common.py', *extra_sources):
        paths['source/'+name] = Path(__file__).with_name(name)
    hashes = {k:digest(v) for k,v in paths.items()}
    predictor = None
    def predict(text):
        nonlocal predictor
        if predictor is None:
            from model import Predictor, cpu_threads
            cpu_threads(1)
            predictor = Predictor(args.model, gate['threshold'])
        return predictor.predict(text)
    with ExitStack() as stack:
        native = worker(stack,args.binary,args.catalog,'compositional').request
        validate = worker(stack,args.binary,args.catalog,'grammar').request
        runner = runner_factory(native,validate,predict,catalog)
        rows = [runner.evaluate(case) for case in cases]
        controls = runner.controls()
    if hashes != {k:digest(v) for k,v in paths.items()}:
        raise ValueError('Input artifacts changed during run')
    report = {'schema':f'isle-m9-automated-interactions-{variant}', 'provenance':'ai_authored_scripted_interactions', 'independent_human':False,
              'limitations':('Reference choices are scripted oracle selections, not human decisions. No executor, no final authorization, no voice, no terminal-input UI testing. Labels provisional. Model consulted only on ' + ('V2 fallback.' if variant == 'v1' else 'the configured fallback path.')),
              'sha256':hashes, **summarize(rows), 'controls':controls, 'rows':rows}
    print(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False))
    return 1 if report['counts']['incorrect_proposal'] or any(c['status'] != 'passed' for c in controls) else 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError,ValueError,RuntimeError,KeyError,TypeError) as exc:
        print(f'Evaluation error: {exc}',file=sys.stderr)
        raise SystemExit(2)
