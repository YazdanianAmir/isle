#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Native-first, dry-run recognition policy; no executor or confirmation handler."""
import argparse
from collections import Counter
from contextlib import ExitStack
from dataclasses import dataclass
import json
import math
from pathlib import Path
import re
import sys

from common import LABELS, SUPPORTED, MAX_LENGTH, check_frozen_model, digest
from verify_candidate import (FAMILY, QUESTIONS, GENERIC, REQUESTS, AMOUNT, OBJECT,
                              confirmation, load_rows, typed_label, worker)

# A bounded proof language, not a second open-ended recognizer. All matches consume
# the complete request; no removal of arbitrary clauses, words or punctuation.
PREFIX = r"(?:(?:can|could|would) you |(?:i'd like to|i want to|let's) )?(?:please )?"
END = r'(?: (?:now|please|for me|for now)|, please)?'
STEP = r'(?: (?:a little|a bit|slightly|a touch|one step|a notch))?'
STATE_NAME = r'do not disturb'
SCALAR = {
    'volume': rf'(?:{OBJECT["volume"]}|(?:the |my )?(?:speakers?|speaker level|audio level|playback|computer sound))',
    'brightness': rf'(?:{OBJECT["brightness"]}|(?:the |my )?(?:screen|display|monitor))',
}
NUMBER_WORDS = dict(zip('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split(), range(20)))
NUMBER_WORDS.update(zip('twenty thirty forty fifty sixty seventy eighty ninety'.split(), range(20, 100, 10)))

@dataclass(frozen=True)
class Proof:
    label: str
    query: str
    level: float | None = None
    desktop_id: str | None = None
    display_name: str | None = None


def clean(text):
    if not isinstance(text, str) or not text.isascii() or not 1 <= len(text) <= 512:
        return None
    if any(ord(c) < 32 or ord(c) == 127 for c in text):
        return None
    t = ' '.join(text.lower().strip().split())
    if t[-1:] in '.?!' and t:
        t = t[:-1].rstrip()
    return t or None


def level_of(amount):
    if amount == 'half':
        return 50.0
    words = re.sub(r'(?:\s*%| percent)$', '', amount).replace('-', ' ').split()
    if len(words) == 1 and re.fullmatch(r'[0-9]{1,3}(?:\.[0-9]+)?', words[0]):
        value = float(words[0])
    elif words == ['one', 'hundred']:
        value = 100.0
    elif words and all(w in NUMBER_WORDS for w in words):
        value = float(sum(NUMBER_WORDS[w] for w in words))
    else:
        return None
    return value if math.isfinite(value) and 0 <= value <= 100 else None


def match(body, t):
    return re.fullmatch(PREFIX + body + END, t)


def proof_for(text, family, catalog):
    t = clean(text)
    if t is None:
        return None
    if family in SCALAR:
        # Bare screen/display is allowed for comparative brightness adjectives,
        # but not for percentages or generic up/down (could refer to other settings).
        obj = SCALAR[family]
        explicit = OBJECT[family] if family == 'brightness' else obj
        m = match(rf'(?:set|put|adjust|change|bring|dial|raise|lower|increase|decrease|reduce) {explicit} (?:to|at) (?P<amount>{AMOUNT})', t)
        if m:
            amount = m['amount']
            value = level_of(amount)
            if value is not None:
                return Proof(f'{family}_set', f'Set the {family} to {amount}.', value)
        pairs = [('up', 'raise|increase', 'up', 'louder' if family == 'volume' else 'brighter'),
                 ('down', 'lower|reduce|decrease', 'down', 'quieter|softer' if family == 'volume' else 'dimmer|less bright')]
        for op, verbs, particle, adj in pairs:
            patterns = (rf'(?:{verbs}) {explicit}{STEP}',
                        rf'(?:turn|bump|nudge) {particle} {explicit}{STEP}',
                        rf'(?:turn|bump|nudge|take) {explicit} {particle}{STEP}',
                        rf'make {obj} (?:a bit |a little |slightly )?(?:{adj})')
            if any(match(p, t) for p in patterns):
                return Proof(f'{family}_{op}', f'{"Increase" if op == "up" else "Decrease"} the {family}.')
    if family == 'dnd':
        for op, verb, position, behavior in [('on', 'enable', 'into', 'silence|suppress'),
                                             ('off', 'disable', 'out of', 'allow|restore')]:
            patterns = [rf'(?:turn|switch) {op} (?:the )?{STATE_NAME}',
                        rf'(?:turn|switch) (?:the )?{STATE_NAME} {op}',
                        rf'{verb} (?:the )?{STATE_NAME}',
                        rf'{"(?:put|switch)" if op == "on" else "(?:take|switch)"} (?:the |my )?desktop {position} {STATE_NAME}',
                        rf'(?:{behavior}) (?:my |the )?(?:desktop|system) (?:notifications|notification banners)']
            if any(match(p, t) for p in patterns):
                return Proof(f'dnd_{op}', f'Turn {op} Do Not Disturb.')
    if family == 'dark_mode':
        for state, op in [('dark', 'on'), ('light', 'off')]:
            patterns = [rf'(?:switch to|use|enable) (?:the )?{state} (?:mode|theme|appearance)',
                        rf'(?:set|change) (?:the |my )?(?:system |desktop )?(?:theme|appearance) to {state}',
                        rf'make (?:the |my )?(?:system |desktop )?theme {state}']
            if any(match(p, t) for p in patterns):
                return Proof(f'dark_{op}', f'Turn {op} dark mode.')
    if family == 'application':
        # Exact full display names only; no substring, fuzzy match or model-generated
        # name. Duplicate display names fail closed. Native grammar resolves identity.
        for op, verbs in [('open', 'open|start|launch|bring up|fire up|start up'),
                          ('close', 'close|quit|exit|shut down')]:
            matches = [a for a in catalog if isinstance(a.get('display_name'), str)
                       and a['display_name'].isascii()
                       and match(rf'(?:{verbs}) (?:the )?{re.escape(a["display_name"].lower())}(?: app)?', t)]
            if len(matches) == 1:
                a = matches[0]
                if op == 'close' and a.get('running') is not True:
                    return None
                return Proof(f'{op}_app', f'{op.capitalize()} {a["display_name"]}.',
                             desktop_id=a['desktop_id'], display_name=a['display_name'])
    if family == 'screenshot' and match(r'(?:open|bring up|show) (?:the )?(?:screen capture|screenshot) (?:interface|tool|controls)', t):
        return Proof('screenshot', 'Open the screenshot interface.')
    if family == 'screen_lock' and match(r'lock (?:the |my )?(?:screen|desktop|computer)', t):
        return Proof('lock', 'Lock the screen.')
    return None


def native_scope(native):
    """Classify explicit vetoes separately from absence of a parsed operation.

    This is still a bridge to the frozen native diagnostics. It does not claim
    to be a standalone linguistic safety analyzer. Missing fields fail closed.
    """
    d = native.get('diagnostics') or {}
    a = d.get('analysis') or {}
    kind = native.get('outcome')
    scope, neg = a.get('speech_act'), a.get('negation')
    if kind not in {'recognized', 'unsupported', 'rejected', 'ambiguous', 'missing_parameters'}:
        raise ValueError('Unknown native outcome')
    if neg == 'setting_name':
        # Only trust the existing native setting-name classification when the
        # contiguous name is actually present once and no other prohibition is visible.
        text = native['input'].lower().replace('’', "'")
        if len(re.findall(r'\bdo not disturb\b', text)) != 1 or a.get('family') != 'dnd':
            return 'veto'
        rest = re.sub(r'\bdo not disturb\b', '', text)
        if re.search(r"\b(?:not|never|no|without)\b|n['’]t\b", rest):
            return 'veto'
    elif neg != 'none':
        return 'veto'
    if scope in {'alternatives', 'compound_request'}:
        # Clarification only, never reinterpret an independent clause.
        return 'multiple'
    if kind == 'rejected' or scope not in REQUESTS | {'ambiguous'} or a.get('conflicts') != []:
        return 'veto'
    if kind == 'ambiguous':
        return 'multiple'
    if kind == 'missing_parameters':
        return 'missing'
    if kind == 'recognized':
        return 'native' if scope in REQUESTS and native.get('decision', {}).get('status') in {'automatic_eligible', 'requires_confirmation'} else 'veto'
    slot = a.get('parameter')
    grammar = d.get('grammar_outcome') or {}
    # The grammar sees the literal setting name as negation. Permit a bounded
    # DND proof (or a neutral question) only when compositional explicitly
    # classified it as a setting name, not a prohibition. Never recover a
    # final rejected outcome or any other grammar rejection.
    name_only = (neg == 'setting_name' and grammar.get('outcome') == 'rejected'
                 and grammar.get('reason') == 'negated')
    if (d.get('reason') != 'unbound_operation' or (grammar.get('outcome') != 'unsupported' and not name_only)
            or a.get('operation') in {'conflicting', 'relative_increase', 'relative_decrease'}
            or isinstance(slot, dict) and slot.get('relation') in {'relative_amount', 'unspecified_amount'}):
        return 'veto'
    return 'setting_name_unresolved' if name_only else 'unresolved'


def proposal(base, intention, name, reason, **extra):
    return dict(base, decision='requires_confirmation', reason=reason, intention=intention,
                verified_label=name, question=confirmation(intention, name), **extra)


def validate_proof(proof, check):
    if check.get('engine') != 'grammar' or check.get('input') != proof.query:
        raise ValueError('Canonical validation response mismatch')
    if check.get('outcome') != 'recognized' or check.get('decision', {}).get('status') not in {'automatic_eligible', 'requires_confirmation'}:
        return False
    intent = check['intention']
    if typed_label(intent) != proof.label:
        return False
    if proof.level is not None:
        level = intent.get('adjustment', {}).get('level')
        return type(level) in (int, float) and level == proof.level
    if proof.desktop_id is not None:
        return intent.get('application') == {'desktop_id': proof.desktop_id, 'display_name': proof.display_name}
    if proof.label.endswith(('_up', '_down')):
        return 'level' not in intent.get('adjustment', {})
    return True


def decide(native, get_model, catalog=(), validate=None):
    """get_model is lazy: no classifier invocation on a native or vetoed path."""
    text = native['input']
    if not isinstance(text, str) or native.get('engine') != 'compositional':
        raise ValueError('Invalid native input or engine')
    base = {'input': text, 'decision': 'declined', 'reason': 'scope_or_native_veto', 'model_consulted': False}
    route = native_scope(native)
    if route == 'native':
        intention = native['intention']
        name = typed_label(intention)
        if FAMILY[name] != native['diagnostics']['analysis'].get('family'):
            return base
        return proposal(base, intention, name, 'native_fast_path')
    if route == 'veto':
        return base
    if route == 'multiple':
        return dict(base, decision='clarification', reason='multiple_or_ambiguous_request',
                    question='Please specify one unambiguous desktop action, or cancel.')
    if route == 'missing':
        question = native.get('decision', {}).get('question')
        return dict(base, decision='clarification', reason='missing_parameter',
                    question=question if isinstance(question, str) and question else GENERIC)
    model = get_model()
    if model.get('input') != text:
        raise ValueError('Model/native input mismatch')
    candidate = model.get('predicted_label')
    base = dict(base, model_consulted=True, raw_label=candidate, frozen_abstained=model.get('abstained'), reason='no_grounded_candidate')
    if candidate is not None and candidate not in LABELS:
        raise ValueError('Unknown model label')
    if candidate not in SUPPORTED:
        return base
    score, top = model.get('score'), model.get('top_candidates')
    if (type(model.get('tokens')) is not int or not 1 <= model['tokens'] <= MAX_LENGTH
            or type(model.get('abstained')) is not bool
            or model.get('abstention_reason') not in (None, 'below_validation_threshold')
            or model['abstained'] != (model.get('abstention_reason') is not None)
            or type(score) not in (int, float) or not math.isfinite(score) or not 0 <= score <= 1
            or not isinstance(top, list) or not top or not isinstance(top[0], dict)
            or top[0].get('label') != candidate or top[0].get('score') != score):
        raise ValueError('Malformed model candidate')
    family = FAMILY[candidate]
    analysis = native['diagnostics']['analysis']
    native_family = analysis.get('family')
    if route == 'setting_name_unresolved' and family != 'dnd':
        return base
    if native_family not in ('unknown', family):
        return dict(base, decision='clarification', reason='family_disagreement', question=GENERIC)
    proof = proof_for(text, family, catalog)
    if proof:
        if validate is None:
            return dict(base, decision='pending_native_validation', reason='bounded_source_proof',
                        proof_label=proof.label, canonical_query=proof.query)
        check = validate(proof.query)
        if validate_proof(proof, check):
            return proposal(base, check['intention'], proof.label, 'canonical_native_validation', canonical_query=proof.query)
        return dict(base, reason='canonical_native_declined')
    # Model alone may not establish actionability or parameters. If the native
    # speech act is unresolved, ask a neutral question only, never suggest an action.
    if native_family == family and analysis.get('speech_act') in REQUESTS:
        return dict(base, decision='clarification', reason='operation_or_parameters_unverified',
                    question=QUESTIONS.get(family, GENERIC))
    return dict(base, decision='clarification', reason='unresolved_scope_or_family', question=GENERIC)


def replay(models, natives, refs, catalog, validate=None, verify_original=None):
    if not len(models) == len(natives) == len(refs):
        raise ValueError('Row count mismatch')
    rows, counts = [], Counter()
    for i, (m, n, ref) in enumerate(zip(models, natives, refs, strict=True), 1):
        if m['input'] != n['input'] or ref['text'] != n['input'] or ref['label'] not in LABELS:
            raise ValueError(f'Input/reference mismatch at row {i}')
        if verify_original is not None:
            actual = verify_original(n['input'])
            if {k:v for k,v in actual.items() if k != 'recognition_ns'} != {k:v for k,v in n.items() if k != 'recognition_ns'}:
                raise ValueError(f'Native replay does not match stored behavior at row {i}')
        row = decide(n, lambda: m, catalog, validate)
        gold = ref['label']
        row['reference_label'] = gold
        counts[row['decision']] += 1
        counts['supported_references' if gold in SUPPORTED else 'non_action_references'] += 1
        counts['model_consulted' if row['model_consulted'] else 'model_skipped'] += 1
        if row['decision'] in ('requires_confirmation', 'pending_native_validation'):
            key = 'verified' if row['decision'] == 'requires_confirmation' else 'pending'
            name = row['verified_label' if key == 'verified' else 'proof_label']
            counts[f'{"correct" if name == gold else "incorrect"}_{key}_labels'] += 1
        elif row['decision'] == 'clarification':
            counts['clarification_on_supported' if gold in SUPPORTED else 'clarification_on_non_action'] += 1
        rows.append(row)
    return {'schema': 'isle-verifier-pilot-v2', 'count': len(rows), 'counts': dict(counts),
            'limitations': 'Known AI-authored regression set; labels only. Pending proofs are not verified; clarifications are not recognition. No execution.', 'rows': rows}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    modes = p.add_subparsers(dest='mode', required=True)
    r = modes.add_parser('replay')
    for flag in ('minilm', 'compositional', 'references'):
        r.add_argument('--' + flag, type=Path, required=True)
    live = modes.add_parser('live')
    live.add_argument('--model', type=Path, required=True)
    live.add_argument('--gate-data', type=Path, required=True)
    for sub in (r, live):
        sub.add_argument('--catalog', type=Path, required=True)
        sub.add_argument('--binary', type=Path)
    args = p.parse_args()
    if args.mode == 'live' and args.binary is None:
        p.error('live requires --binary')
    try:
        catalog = json.loads(args.catalog.read_text(encoding='utf-8'))
        if not isinstance(catalog, list) or any(not isinstance(a, dict) or not isinstance(a.get('display_name'), str) or not re.fullmatch(r'[a-zA-Z0-9_.-]+\.desktop', a.get('desktop_id', '')) for a in catalog):
            raise ValueError('Invalid catalog')
        with ExitStack() as stack:
            validator = worker(stack, args.binary, args.catalog, 'grammar').request if args.binary else None
            original = worker(stack, args.binary, args.catalog, 'compositional').request if args.binary else None
            if args.mode == 'replay':
                report = replay(load_rows(args.minilm), load_rows(args.compositional), load_rows(args.references), catalog, validator, original)
                report['sha256'] = {k: digest(getattr(args, k)) for k in ('minilm', 'compositional', 'references', 'binary', 'catalog') if getattr(args, k)}
                print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
            else:
                # Load the model lazily, only on the first unresolved request.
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
                for line in sys.stdin:
                    text = line.removesuffix('\n')
                    n = original(text)
                    print(json.dumps(decide(n, lambda: predict(text), catalog, validator), ensure_ascii=False, allow_nan=False), flush=True)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, StopIteration, AttributeError) as error:
        p.exit(1, f'Error: {error}\n')

if __name__ == '__main__':
    main()
