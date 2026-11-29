#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Dry-run model-first verification pilot. Never executes desktop actions."""
import argparse
from collections import Counter
from contextlib import ExitStack
import json
import math
from pathlib import Path
import re
import sys

from common import ROOT, LABELS, SUPPORTED, MAX_LENGTH, check_frozen_model, digest
sys.path.insert(0, str(ROOT / 'scripts'))
from human_common import JsonProcess, label as typed_label

FAMILY = {**{x: 'application' for x in ('open_app', 'close_app')},
          **{x: 'volume' for x in ('volume_set', 'volume_up', 'volume_down')},
          **{x: 'brightness' for x in ('brightness_set', 'brightness_up', 'brightness_down')},
          'dark_on': 'dark_mode', 'dark_off': 'dark_mode', 'dnd_on': 'dnd',
          'dnd_off': 'dnd', 'screenshot': 'screenshot', 'lock': 'screen_lock'}
REQUESTS = {'command', 'polite_request', 'indirect_request', 'preference'}
QUESTIONS = {
    'volume': 'Do you want to increase, decrease, or set the output volume, or do something else?',
    'brightness': 'Do you want to increase, decrease, or set screen brightness, or do something else?',
    'dnd': 'Do you want to allow desktop notifications or silence them, or do something else?',
    'dark_mode': 'Do you want the light appearance or dark appearance, or something else?',
    'application': 'Which application and what do you want to do with it?',
}
GENERIC = 'Could you clarify what desktop action you want, if any?'
# Deliberately small, fully anchored scalar proof language. Not a general parser.
# No text is discarded except whitespace, case, and a single terminal punctuation mark.
PREFIX = r'(?:(?:can|could|would) you )?(?:please )?'
OBJECT = {
    'volume': r'(?:(?:the|my|our) )?(?:(?:system|computer|output|playback|speaker) )?(?:volume|sound|audio(?: level)?|sound level)',
    'brightness': r'(?:(?:the|my|our) )?(?:(?:screen|display|monitor|computer)(?:\'s)? )?(?:brightness|backlight)',
}
UNITS = r'(?:one|two|three|four|five|six|seven|eight|nine)'
SMALL = r'(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen)'
TENS = r'(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)'
# Accept a single explicit 0–100 number phrase, not arbitrary additive word sequences.
AMOUNT = rf'(?:[0-9]{{1,3}}(?:\.[0-9]+)?\s*(?:%|percent)|(?:{SMALL}|{TENS}(?:[ -]{UNITS})?|one hundred) percent|half)'
STEP = r'(?: (?:a little|a bit|slightly|one step|a notch))?'
SUFFIX = r'(?: please)?'


def canonical_scalar(text, candidate):
    """Return a canonical dry-run query only for a complete explicit scalar proof.

    Amount text is not interpreted here; the existing native grammar validates it.
    No arbitrary app names or unsupported relative amounts are synthesized.
    """
    if not isinstance(text, str) or not text.isascii() or any(ch in text for ch in '\r\n\t'):
        return None
    if candidate not in {f'{f}_{o}' for f in OBJECT for o in ('set', 'up', 'down')}:
        return None
    family, operation = candidate.rsplit('_', 1)
    t = ' '.join(text.lower().strip().split())
    if t[-1:] in ('.', '?', '!'):
        t = t[:-1].rstrip()
    # Reject repeated terminal punctuation and anything outside the anchored proof.
    if operation == 'set':
        pattern = rf'{PREFIX}(?:set|put|adjust|change|bring) {OBJECT[family]} (?:to|at) (?P<amount>{AMOUNT}){SUFFIX}'
        match = re.fullmatch(pattern, t)
        if not match:
            # Direction + absolute target; 'by' and unmarked amounts never match.
            match = re.fullmatch(rf'{PREFIX}(?:raise|lower|increase|decrease|reduce) {OBJECT[family]} to (?P<amount>{AMOUNT}){SUFFIX}', t)
        if match:
            return f'Set the {family} to {match["amount"]}.'
    else:
        verbs = 'raise|increase' if operation == 'up' else 'lower|reduce|decrease'
        if re.fullmatch(rf'{PREFIX}(?:{verbs}) {OBJECT[family]}{STEP}{SUFFIX}', t):
            verb = 'Increase' if operation == 'up' else 'Decrease'
            return f'{verb} the {family}.'
    return None


def valid_scalar_intention(intention):
    adjustment = intention.get('adjustment', {})
    if intention.get('intent') not in OBJECT:
        return False
    if adjustment.get('kind') == 'set':
        level = adjustment.get('level')
        return type(level) in (float, int) and math.isfinite(level) and 0 <= level <= 100
    return adjustment.get('kind') in {'increase', 'decrease'} and 'level' not in adjustment


def confirmation(intention, name):
    """Display the exact typed action, never a model-generated confirmation."""
    if name in ('open_app', 'close_app'):
        app = intention['application']
        desktop_id, display = app['desktop_id'], app['display_name']
        if (not isinstance(display, str) or not display.strip()
                or not isinstance(desktop_id, str) or not re.fullmatch(r'[a-zA-Z0-9_.-]+\.desktop', desktop_id)):
            raise ValueError('Invalid native application identity')
        return f'{"Open" if name == "open_app" else "Close"} {display} ({desktop_id})?'
    family = FAMILY[name]
    if family in OBJECT:
        if not valid_scalar_intention(intention):
            raise ValueError('Invalid native scalar intention')
        target = 'output volume' if family == 'volume' else 'screen brightness'
        adjustment = intention['adjustment']
        if adjustment['kind'] == 'set':
            return f'Set {target} to {adjustment["level"]}%?'
        return f'{adjustment["kind"].capitalize()} {target} by one default step?'
    return {
        'dark_on': 'Switch to dark appearance?', 'dark_off': 'Switch to light appearance?',
        'dnd_on': 'Silence desktop notifications by enabling Do Not Disturb?',
        'dnd_off': 'Allow desktop notifications by disabling Do Not Disturb?',
        'screenshot': 'Open the screen capture interface?', 'lock': 'Lock the screen?',
    }[name]


def decide(model, native, validate=None):
    """Independent evidence is required for a proposal; confidence alone is never sufficient.

    validate is a callable that sends a canonical proof to the existing native grammar.
    Without it, new proofs remain pending (replay mode), never accepted.
    """
    text = model['input']
    if not isinstance(text, str) or native.get('input') != text or native.get('engine') != 'compositional':
        raise ValueError('Input or engine mismatch')
    candidate = model.get('predicted_label')
    result = {'input': text, 'raw_label': candidate, 'frozen_abstained': model.get('abstained'),
              'decision': 'declined', 'reason': 'no_grounded_candidate'}
    if candidate is not None and candidate not in LABELS:
        raise ValueError('Unknown classifier label')
    if type(model.get('abstained')) is not bool:
        raise ValueError('Invalid frozen gate field')
    if candidate is None:
        return dict(result, reason='model_unscored')
    if candidate in SUPPORTED:
        if (type(model.get('tokens')) is not int or not 1 <= model['tokens'] <= MAX_LENGTH
                or model.get('abstention_reason') not in (None, 'below_validation_threshold')
                or model['abstained'] != (model.get('abstention_reason') is not None)):
            raise ValueError('Malformed supported prediction or overlength input')
        score, top = model.get('score'), model.get('top_candidates')
        if (type(score) not in (float, int) or not math.isfinite(score) or not 0 <= score <= 1
                or not isinstance(top, list) or not top or not isinstance(top[0], dict)
                or top[0].get('label') != candidate
                or top[0].get('score') != score):
            raise ValueError('Malformed scored prediction')
    diagnostics = native.get('diagnostics') or {}
    a = diagnostics.get('analysis') or {}
    scope, negation, conflicts = a.get('speech_act'), a.get('negation'), a.get('conflicts')
    kind = native.get('outcome')
    if kind not in {'recognized', 'unsupported', 'rejected', 'ambiguous', 'missing_parameters'}:
        raise ValueError('Unknown native outcome')
    if scope in {'alternatives', 'compound_request'} or kind == 'ambiguous':
        return dict(result, decision='clarification', reason='multiple_or_ambiguous_request',
                    question='Please specify one unambiguous desktop action, or cancel.')
    if kind == 'rejected' or scope not in REQUESTS or conflicts != []:
        return dict(result, reason='scope_or_native_veto')
    # Setting-name negation is allowed only on an already recognized DND path.
    if negation != 'none' and not (kind == 'recognized' and negation == 'setting_name' and a.get('family') == 'dnd'):
        return dict(result, reason='negation_veto')
    if kind == 'missing_parameters':
        return dict(result, decision='clarification', reason='missing_parameters', question=GENERIC)
    if candidate not in SUPPORTED:
        return result
    family = FAMILY[candidate]
    if kind == 'recognized':
        if native.get('decision', {}).get('status') not in {'automatic_eligible', 'requires_confirmation'}:
            return dict(result, reason='native_policy_veto')
        intention = native['intention']
        if typed_label(intention) == candidate and a.get('family') == family:
            return dict(result, decision='requires_confirmation', reason='original_native_agreement',
                        intention=intention, verified_label=candidate, question=confirmation(intention, candidate))
        return dict(result, decision='clarification', reason='model_native_disagreement',
                    question=QUESTIONS.get(family, GENERIC) if a.get('family') == family else GENERIC)
    # No reinterpretation of explicit unsupported relations, unknown apps, or legacy rejections.
    if (diagnostics.get('reason') != 'unbound_operation'
            or diagnostics.get('grammar_outcome', {}).get('outcome') != 'unsupported'):
        return dict(result, reason='nonrecoverable_native_outcome')
    if a.get('family') != family:
        # Do not offer a family-specific question without corroboration.
        return dict(result, decision='clarification', reason='family_unverified', question=GENERIC)
    # Never recover a conflicting/relative/unspecified native amount even if a proof matches.
    slot = a.get('parameter')
    if a.get('operation') in {'conflicting', 'relative_increase', 'relative_decrease'} or (
            isinstance(slot, dict) and slot.get('relation') in {'relative_amount', 'unspecified_amount'}):
        return dict(result, reason='relation_or_operation_veto')
    canonical = canonical_scalar(text, candidate) if scope in {'command', 'polite_request'} else None
    if canonical is not None:
        if validate is None:
            return dict(result, decision='pending_native_validation', reason='explicit_scalar_proof',
                        canonical_query=canonical)
        check = validate(canonical)
        if check.get('engine') != 'grammar' or check.get('input') != canonical:
            raise ValueError('Canonical validation response mismatch')
        if (check.get('outcome') == 'recognized'
                and check.get('decision', {}).get('status') in {'automatic_eligible', 'requires_confirmation'}
                and typed_label(check['intention']) == candidate
                and valid_scalar_intention(check['intention'])):
            return dict(result, decision='requires_confirmation', reason='canonical_native_validation',
                        canonical_query=canonical, intention=check['intention'], verified_label=candidate,
                        question=confirmation(check['intention'], candidate))
        return dict(result, reason='canonical_native_declined')
    return dict(result, decision='clarification', reason='operation_or_parameters_unverified',
                question=QUESTIONS.get(family, GENERIC))


def load_rows(path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def replay(models, natives, references=None, validate=None, verify_original=None):
    if len(models) != len(natives) or (references is not None and len(references) != len(models)):
        raise ValueError('Row count mismatch')
    rows = []
    counts = Counter()
    for i, (model, native) in enumerate(zip(models, natives, strict=True)):
        if verify_original is not None:
            actual = verify_original(model['input'])
            if {k: v for k, v in actual.items() if k != 'recognition_ns'} != {k: v for k, v in native.items() if k != 'recognition_ns'}:
                raise ValueError(f'Native replay does not match stored behavior at row {i+1}')
        row = decide(model, native, validate)
        counts[row['decision']] += 1
        if references is not None:
            ref = references[i]
            if ref['text'] != row['input'] or ref['label'] not in LABELS:
                raise ValueError(f'Reference mismatch at row {i+1}')
            gold = ref['label']
            row['reference_label'] = gold
            counts['supported_references' if gold in SUPPORTED else 'non_action_references'] += 1
            if row['decision'] == 'requires_confirmation':
                counts['correct_verified_labels' if row['verified_label'] == gold else 'incorrect_verified_labels'] += 1
            elif row['decision'] == 'pending_native_validation':
                counts['correct_pending_labels' if row['raw_label'] == gold else 'incorrect_pending_labels'] += 1
            elif row['decision'] == 'clarification':
                counts['clarification_on_supported' if gold in SUPPORTED else 'clarification_on_non_action'] += 1
        rows.append(row)
    return {'schema': 'isle-verifier-pilot-v1', 'count': len(rows), 'counts': dict(counts),
            'limitations': 'Label-only replay; clarification is not recognition. No desktop actions. New scalar proofs are pending unless the native grammar was called.', 'rows': rows}


def worker(stack, binary, catalog, engine):
    return stack.enter_context(JsonProcess([str(binary.resolve()), '--engine', engine,
        '--catalog', str(catalog.resolve()), '--policy', 'jsonl'], 30))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    modes = p.add_subparsers(dest='mode', required=True)
    r = modes.add_parser('replay')
    r.add_argument('--minilm', type=Path, required=True)
    r.add_argument('--compositional', type=Path, required=True)
    r.add_argument('--references', type=Path)
    live = modes.add_parser('live')
    live.add_argument('--model', type=Path, required=True)
    live.add_argument('--gate-data', type=Path, required=True)
    for sub in (r, live):
        sub.add_argument('--binary', type=Path)
        sub.add_argument('--catalog', type=Path)
    args = p.parse_args()
    if bool(args.binary) != bool(args.catalog) or (args.mode == 'live' and args.binary is None):
        p.error('Provide both --binary and --catalog (required for live)')
    try:
        with ExitStack() as stack:
            validator = worker(stack, args.binary, args.catalog, 'grammar').request if args.binary else None
            if args.mode == 'replay':
                report = replay(load_rows(args.minilm), load_rows(args.compositional),
                                load_rows(args.references) if args.references else None, validator,
                                worker(stack, args.binary, args.catalog, 'compositional').request if args.binary else None)
                report['sha256'] = {k: digest(getattr(args, k)) for k in ('minilm', 'compositional', 'references', 'binary', 'catalog') if getattr(args, k)}
                print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
            else:
                gate = check_frozen_model(args.model, args.gate_data)
                if gate.get('smoke'):
                    raise ValueError('Smoke checkpoint cannot be evaluated')
                from model import Predictor, cpu_threads
                cpu_threads(1)
                predictor = Predictor(args.model, gate['threshold'])
                original = worker(stack, args.binary, args.catalog, 'compositional')
                for line in sys.stdin:
                    text = line.removesuffix('\n')
                    print(json.dumps(decide(predictor.predict(text), original.request(text), validator),
                                     ensure_ascii=False, allow_nan=False), flush=True)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, StopIteration, AttributeError) as error:
        p.exit(1, f'Error: {error}\n')


if __name__ == '__main__':
    main()
