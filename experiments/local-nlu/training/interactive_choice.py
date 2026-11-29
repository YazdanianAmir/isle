#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""M9-V3: dry-run, explicit choice after unresolved V2 recognition.

No new language patterns, no execution, no model-generated parameters. A choice
is a new explicit request, not approval of a guessed interpretation.
"""
import argparse
from collections import Counter
from contextlib import ExitStack
import json
from pathlib import Path
import re
import sys

from common import LABELS, SUPPORTED, check_frozen_model, digest
from verify_candidate import FAMILY, load_rows, worker
from verify_candidate_v2 import Proof, decide, native_scope, proposal, validate_proof

# Stable order independent of the model's operation, score or top-k ranking.
OPTIONS = {
    'application': ('open_app', 'close_app'),
    'volume': ('volume_up', 'volume_down', 'volume_set'),
    'brightness': ('brightness_up', 'brightness_down', 'brightness_set'),
    'dark_mode': ('dark_off', 'dark_on'),
    'dnd': ('dnd_off', 'dnd_on'),
    'screenshot': ('screenshot',),
    'screen_lock': ('lock',),
}
TITLES = {
    'open_app': 'Open an application', 'close_app': 'Close a running application',
    'volume_up': 'Increase output volume one default step',
    'volume_down': 'Decrease output volume one default step', 'volume_set': 'Set output volume to a percentage',
    'brightness_up': 'Increase screen brightness one default step',
    'brightness_down': 'Decrease screen brightness one default step', 'brightness_set': 'Set screen brightness to a percentage',
    'dark_off': 'Use light appearance', 'dark_on': 'Use dark appearance',
    'dnd_off': 'Allow desktop notifications', 'dnd_on': 'Silence desktop notifications',
    'screenshot': 'Open the screen capture interface', 'lock': 'Lock the screen',
}
CANONICAL = {
    'volume_up': 'Increase the volume.', 'volume_down': 'Decrease the volume.',
    'brightness_up': 'Increase the brightness.', 'brightness_down': 'Decrease the brightness.',
    'dark_on': 'Turn on dark mode.', 'dark_off': 'Turn off dark mode.',
    'dnd_on': 'Turn on Do Not Disturb.', 'dnd_off': 'Turn off Do Not Disturb.',
    'screenshot': 'Open the screenshot interface.', 'lock': 'Lock the screen.',
}
RECOVERABLE = {'operation_or_parameters_unverified', 'unresolved_scope_or_family'}


def menu_for(row):
    """Only change recoverable V2 clarifications; never touch a veto or proposal."""
    if (row.get('decision') != 'clarification' or row.get('reason') not in RECOVERABLE
            or row.get('model_consulted') is not True or 'intention' in row):
        return None
    family = FAMILY.get(row.get('raw_label'))
    if family is None:
        return None
    return {'family': family, 'choices': OPTIONS[family],
            'question': 'If you want one of these desktop actions, explicitly choose it. Otherwise cancel.'}


def load_catalog(path):
    apps = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(apps, list):
        raise ValueError('Invalid catalog')
    seen = set()
    for a in apps:
        if (not isinstance(a, dict) or not isinstance(a.get('display_name'), str)
                or not a['display_name'].strip() or not all(c.isprintable() for c in a['display_name'])
                or not isinstance(a.get('desktop_id'), str)
                or not re.fullmatch(r'[a-zA-Z0-9_.-]+\.desktop', a['desktop_id'])
                or a['desktop_id'] in seen):
            raise ValueError('Invalid or duplicate catalog identity')
        seen.add(a['desktop_id'])
    return apps


def available_apps(catalog, operation):
    return [a for a in catalog if operation == 'open_app' or a.get('running') is True]


def explicit_proof(operation, catalog, *, level=None, desktop_id=None):
    """Bind only structured values explicitly selected in the current interaction."""
    if operation in ('volume_set', 'brightness_set'):
        if desktop_id is not None or not isinstance(level, str) or not re.fullmatch(r'[0-9]{1,3}(?:\.[0-9]{1,3})?', level):
            raise ValueError('Enter an explicit percentage (0–100, up to three decimals)')
        number = float(level)
        if not 0 <= number <= 100:
            raise ValueError('Percentage out of range')
        family = FAMILY[operation]
        return Proof(operation, f'Set the {family} to {level}%.', level=number)
    if operation in ('open_app', 'close_app'):
        matches = [a for a in available_apps(catalog, operation) if a['desktop_id'] == desktop_id]
        if level is not None or len(matches) != 1:
            raise ValueError('Select exactly one available application identity')
        app = matches[0]
        # Do not synthesize arbitrary user text. The catalog is trusted as data,
        # and the canonical response must match its exact identity.
        verb = 'Open' if operation == 'open_app' else 'Close'
        return Proof(operation, f'{verb} {app["display_name"]}.', desktop_id=desktop_id,
                     display_name=app['display_name'])
    if operation not in CANONICAL or level is not None or desktop_id is not None:
        raise ValueError('Invalid choice or unexpected parameter')
    return Proof(operation, CANONICAL[operation])


class ChoiceSession:
    """One active menu, consumed before validation; invalid/stale choices fail closed."""
    def __init__(self, catalog, validate):
        self.catalog = catalog
        self.validate = validate
        self.pending = None
        self.turn = 0

    def begin(self, row):
        self.pending = None
        self.turn += 1
        menu = menu_for(row)
        if menu is None:
            return row
        self.pending = (self.turn, menu['choices'])
        return dict(row, decision='explicit_choice_required', reason='model_assisted_choice',
                    **menu, turn=self.turn)

    def select(self, turn, operation, *, level=None, desktop_id=None):
        pending, self.pending = self.pending, None
        base = {'decision': 'declined', 'reason': 'invalid_or_stale_choice', 'turn': turn}
        if pending is None or type(turn) is not int or turn != pending[0]:
            return base
        if operation == 'cancel':
            return dict(base, reason='user_cancelled')
        if operation not in pending[1]:
            return base
        try:
            proof = explicit_proof(operation, self.catalog, level=level, desktop_id=desktop_id)
        except ValueError:
            return dict(base, reason='invalid_explicit_parameter')
        result = self.validate(proof.query)
        if not validate_proof(proof, result):
            return dict(base, reason='canonical_native_declined')
        return proposal(base, result['intention'], proof.label, 'explicit_user_choice_validated',
                        canonical_query=proof.query, origin='user_selected_new_action')


def replay(report, models, natives, refs):
    """Measure offered choices, not hypothetical completions. No reference in policy."""
    rows = report['rows']
    if report['schema'] != 'isle-verifier-pilot-v2' or not len(rows) == report['count'] == len(models) == len(natives) == len(refs):
        raise ValueError('V2 report or row count mismatch')
    counts, by_family, output = Counter(), {}, []
    for row, model, native, ref in zip(rows, models, natives, refs, strict=True):
        gold = ref['label']
        if not row['input'] == native['input'] == model['input'] == ref['text'] or gold not in LABELS or row['reference_label'] != gold:
            raise ValueError('Input/reference mismatch')
        if row.get('model_consulted') and row.get('raw_label') != model['predicted_label']:
            raise ValueError('Stored model label mismatch')
        menu = menu_for(row)
        counts['supported' if gold in SUPPORTED else 'non_action'] += 1
        counts['original_' + row['decision']] += 1
        out = {'input': row['input'], 'reference_label': gold, 'original_decision': row['decision']}
        if row['decision'] == 'requires_confirmation':
            counts['correct_direct' if row['verified_label'] == gold else 'incorrect_direct'] += 1
        if menu:
            scope = native_scope(native)
            if scope not in ('unresolved', 'setting_name_unresolved'):
                raise ValueError('Menu on a nonrecoverable native route')
            family = menu['family']
            actual = native['diagnostics']['analysis']['family']
            if actual not in ('unknown', family) or (scope == 'setting_name_unresolved' and family != 'dnd'):
                raise ValueError('Menu family conflict')
            correct = gold in menu['choices']
            category = 'matching_supported' if correct else ('wrong_family' if gold in SUPPORTED else 'on_non_action')
            counts['menus'] += 1
            counts[category] += 1
            if correct:
                counts['matching_native_family_unknown' if actual == 'unknown' else 'matching_native_family_known'] += 1
            sub = by_family.setdefault(family, Counter())
            sub[category] += 1
            out.update(menu=menu, native_family=actual, category=category)
        output.append(out)
    for key in ('incorrect_direct', 'wrong_family', 'matching_supported', 'on_non_action'):
        counts.setdefault(key, 0)
    return {'schema': 'isle-interactive-choice-v1', 'count': len(rows), 'counts': dict(counts),
            'by_family': {k: dict(v) for k,v in by_family.items()},
            'limitations': 'Known AI-authored regression set. Menus are not proposals, completed interactions, or validated parameters. Existing direct labels are from the supplied V2 native report. No execution.', 'rows': output}


def choose(items, prompt):
    print('  0. Cancel / something else')
    for i, item in enumerate(items, 1):
        print(f'  {i}. {item}')
    value = input(prompt + ': ').strip()
    if not re.fullmatch(r'[0-9]{1,6}', value) or not 1 <= int(value) <= len(items):
        return None
    return int(value) - 1


def live(args):
    catalog = load_catalog(args.catalog)
    with ExitStack() as stack:
        native = worker(stack, args.binary, args.catalog, 'compositional').request
        validate = worker(stack, args.binary, args.catalog, 'grammar').request
        session = ChoiceSession(catalog, validate)
        predictor = None
        def predict(text):
            nonlocal predictor
            if predictor is None:
                gate = check_frozen_model(args.model, args.gate_data)
                if gate.get('smoke'):
                    raise ValueError('Smoke checkpoint cannot be evaluated')
                from model import Predictor, cpu_threads
                cpu_threads(1)
                predictor = Predictor(args.model, gate['threshold'])
            return predictor.predict(text)
        print('DRY RUN — no desktop actions will execute. Ctrl+D exits.')
        while True:
            text = input('\nRequest: ')
            row = session.begin(decide(native(text), lambda: predict(text), catalog, validate))
            if row['decision'] != 'explicit_choice_required':
                print(row.get('question', 'Declined. No action proposed.'))
                continue
            print(row['question'])
            choices = row['choices']
            i = choose([TITLES[c] for c in choices], 'Choose')
            op = choices[i] if i is not None else 'cancel'
            level = desktop_id = None
            if op.endswith('_set'):
                level = input('Enter the desired percentage (or cancel): ').strip()
                if level.lower() == 'cancel':
                    op = 'cancel'
            elif op in ('open_app', 'close_app'):
                apps = available_apps(catalog, op)
                i = choose([f'{a["display_name"]} ({a["desktop_id"]})' for a in apps], 'Select application')
                if i is None:
                    op = 'cancel'
                else:
                    desktop_id = apps[i]['desktop_id']
            result = session.select(row['turn'], op, level=level, desktop_id=desktop_id)
            print(result.get('question', f'No action proposed ({result["reason"]}).'))
            if result['decision'] == 'requires_confirmation':
                print('Dry-run proposal only; nothing executed.')


def smoke(args):
    """Explicit scripted test choices, not simulated human outcomes."""
    catalog = load_catalog(args.catalog)
    if args.desktop_id not in {a['desktop_id'] for a in available_apps(catalog, 'close_app')}:
        raise ValueError('Smoke test requires a running catalog application ID')
    results = []
    with ExitStack() as stack:
        validate = worker(stack, args.binary, args.catalog, 'grammar').request
        session = ChoiceSession(catalog, validate)
        for family, options in OPTIONS.items():
            for operation in options:
                # The menu fixture exercises only the explicit-choice boundary.
                row = session.begin({'decision': 'clarification', 'reason': 'unresolved_scope_or_family',
                                     'model_consulted': True, 'raw_label': options[0]})
                kwargs = ({'level': '37'} if operation.endswith('_set') else
                          {'desktop_id': args.desktop_id} if family == 'application' else {})
                result = session.select(row['turn'], operation, **kwargs)
                results.append({'selected': operation, 'result': result})
    passed = sum(r['result'].get('verified_label') == r['selected'] and
                 r['result']['decision'] == 'requires_confirmation' for r in results)
    print(json.dumps({'schema': 'isle-choice-native-smoke-v1', 'count': len(results), 'passed': passed,
                      'limitations': 'Scripted explicit selections; no model, no human data, no execution.',
                      'sha256': {k: digest(getattr(args, k)) for k in ('binary', 'catalog')},
                      'rows': results}, indent=2, ensure_ascii=False, allow_nan=False))
    return 0 if passed == len(results) else 1


def main():
    p = argparse.ArgumentParser(description=__doc__)
    modes = p.add_subparsers(dest='mode', required=True)
    r = modes.add_parser('replay')
    for flag in ('v2', 'minilm', 'compositional', 'references'):
        r.add_argument('--' + flag, type=Path, required=True)
    l = modes.add_parser('live')
    for flag in ('model', 'gate-data', 'binary', 'catalog'):
        l.add_argument('--' + flag, type=Path, required=True)
    s = modes.add_parser('smoke')
    for flag in ('binary', 'catalog'):
        s.add_argument('--' + flag, type=Path, required=True)
    s.add_argument('--desktop-id', required=True)
    args = p.parse_args()
    try:
        if args.mode == 'live':
            live(args)
        elif args.mode == 'smoke':
            return smoke(args)
        else:
            report = json.loads(args.v2.read_text(encoding='utf-8'))
            hashes = {k: digest(getattr(args, k)) for k in ('minilm', 'compositional', 'references')}
            if any(report['sha256'].get(k) != h for k,h in hashes.items()):
                raise ValueError('V2 report input checksum mismatch')
            result = replay(report, load_rows(args.minilm), load_rows(args.compositional), load_rows(args.references))
            result['sha256'] = dict(hashes, v2=digest(args.v2))
            print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
    except (EOFError, KeyboardInterrupt):
        print('\nSession ended.', file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, StopIteration, AttributeError) as error:
        p.exit(1, f'Error: {error}\n')


if __name__ == '__main__':
    raise SystemExit(main())
