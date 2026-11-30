# SPDX-License-Identifier: GPL-3.0-or-later
"""Consolidated offline dry-run runtime. V1–V4 are frozen comparison baselines.

No new language patterns, model changes, authorization, or executor. Native
wire diagnostics are translated at one boundary; choice state is one-shot.
"""
import argparse
from contextlib import ExitStack
from dataclasses import dataclass
from enum import Enum
import json
import math
import os
from pathlib import Path
import re
import sys

from common import ROOT, LABELS, SUPPORTED, MAX_LENGTH, check_frozen_model
sys.path.insert(0, str(ROOT / 'scripts'))
from human_common import JsonProcess, label as typed_label

REQUESTS = {'command', 'polite_request', 'indirect_request', 'preference'}
QUESTIONS = {
    'volume': 'Do you want to increase, decrease, or set the output volume, or do something else?',
    'brightness': 'Do you want to increase, decrease, or set screen brightness, or do something else?',
    'dnd': 'Do you want to allow desktop notifications or silence them, or do something else?',
    'dark_mode': 'Do you want the light appearance or dark appearance, or something else?',
    'application': 'Which application and what do you want to do with it?',
}
GENERIC = 'Could you clarify what desktop action you want, if any?'

OBJECT = {
    'volume': r'(?:(?:the|my|our) )?(?:(?:system|computer|output|playback|speaker) )?(?:volume|sound|audio(?: level)?|sound level)',
    'brightness': r'(?:(?:the|my|our) )?(?:(?:screen|display|monitor|computer)(?:\'s)? )?(?:brightness|backlight)',
}
UNITS = r'(?:one|two|three|four|five|six|seven|eight|nine)'
SMALL = r'(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen)'
TENS = r'(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)'
# Accept a single explicit 0–100 number phrase, not arbitrary additive word sequences.
AMOUNT = rf'(?:[0-9]{{1,3}}(?:\.[0-9]+)?\s*(?:%|percent)|(?:{SMALL}|{TENS}(?:[ -]{UNITS})?|one hundred) percent|half)'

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

OPTIONS = {
    'application': ('open_app', 'close_app'),
    'volume': ('volume_up', 'volume_down', 'volume_set'),
    'brightness': ('brightness_up', 'brightness_down', 'brightness_set'),
    'dark_mode': ('dark_off', 'dark_on'),
    'dnd': ('dnd_off', 'dnd_on'),
    'screenshot': ('screenshot',),
    'screen_lock': ('lock',),
}
FAMILY = {operation: family for family, operations in OPTIONS.items() for operation in operations}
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

RECOVERY = 'v4_explicit_recovery'
# Capability exclusion, not an intent grammar. Never translate input gain into
# speaker/output volume. Keyboard illumination is not display brightness.
EXCLUDED = {
    'volume': re.compile(r'\b(?:microphone|mic|input gain|input level)\b', re.I),
    'brightness': re.compile(r'\bkeyboard\b', re.I),
}
# Recovery from a rejected parse is stricter than normal V3 menu routing.
# Conjunctions and clause separators may be legitimate but need a fresh request.
MULTI = re.compile(r'\b(?:and|or|then)\b|[;\n\r]', re.I)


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
                label = f'{family}_{op}'
                return Proof(label, CANONICAL[label])
    if family == 'dnd':
        for op, verb, position, behavior in [('on', 'enable', 'into', 'silence|suppress'),
                                             ('off', 'disable', 'out of', 'allow|restore')]:
            patterns = [rf'(?:turn|switch) {op} (?:the )?{STATE_NAME}',
                        rf'(?:turn|switch) (?:the )?{STATE_NAME} {op}',
                        rf'{verb} (?:the )?{STATE_NAME}',
                        rf'{"(?:put|switch)" if op == "on" else "(?:take|switch)"} (?:the |my )?desktop {position} {STATE_NAME}',
                        rf'(?:{behavior}) (?:my |the )?(?:desktop|system) (?:notifications|notification banners)']
            if any(match(p, t) for p in patterns):
                label = f'dnd_{op}'
                return Proof(label, CANONICAL[label])
    if family == 'dark_mode':
        for state, op in [('dark', 'on'), ('light', 'off')]:
            patterns = [rf'(?:switch to|use|enable) (?:the )?{state} (?:mode|theme|appearance)',
                        rf'(?:set|change) (?:the |my )?(?:system |desktop )?(?:theme|appearance) to {state}',
                        rf'make (?:the |my )?(?:system |desktop )?theme {state}']
            if any(match(p, t) for p in patterns):
                label = f'dark_{op}'
                return Proof(label, CANONICAL[label])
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
        return Proof('screenshot', CANONICAL['screenshot'])
    if family == 'screen_lock' and match(r'lock (?:the |my )?(?:screen|desktop|computer)', t):
        return Proof('lock', CANONICAL['lock'])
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


def validated_proposal(base, proof, validate, reason, **extra):
    check = validate(proof.query)
    if not validate_proof(proof, check):
        return dict(base, reason='canonical_native_declined')
    return proposal(base, check['intention'], proof.label, reason,
                    canonical_query=proof.query, **extra)


class Route(str, Enum):
    NATIVE = 'native'
    VETO = 'veto'
    MULTIPLE = 'multiple'
    MISSING = 'missing'
    UNRESOLVED = 'unresolved'
    SETTING_NAME = 'setting_name_unresolved'


@dataclass(frozen=True)
class NativeContext:
    """Only adapter to the original compositional diagnostic wire format.

    Keep optional evidence/slot payloads opaque until checked by their consumer.
    No inferred facts are added when native evidence is absent.
    """
    text: str
    outcome: str
    family: str | None
    speech_act: str | None
    negation: str | None
    conflicts: list | None
    operation: str | None
    slot: dict | None
    family_evidence: list | None
    operation_evidence: list | None
    reason: str | None
    native_reason: str | None
    stage: str | None
    grammar: dict
    compositional: bool
    parameter: str | None
    status: str | None
    question: str | None
    intention: dict | None

    @classmethod
    def from_wire(cls, native):
        text = native['input']
        if not isinstance(text, str) or native.get('engine') != 'compositional':
            raise ValueError('Invalid native input or engine')
        d = native.get('diagnostics') or {}
        a = d.get('analysis') or {}
        policy = native.get('decision', {})
        return cls(text=text, outcome=native.get('outcome'), family=a.get('family'),
                   speech_act=a.get('speech_act'), negation=a.get('negation'),
                   conflicts=a.get('conflicts'), operation=a.get('operation'),
                   slot=a.get('parameter'), family_evidence=a.get('family_evidence'),
                   operation_evidence=a.get('operation_evidence'), reason=d.get('reason'),
                   native_reason=native.get('reason'), stage=d.get('stage'),
                   grammar=d.get('grammar_outcome') or {}, compositional=d.get('compositional') is True,
                   parameter=native.get('parameter'), status=policy.get('status'),
                   question=policy.get('question'), intention=native.get('intention'))


def native_scope(ctx: NativeContext) -> Route:
    """Classify explicit vetoes separately from absence of a parsed operation.

    This is still a bridge to the frozen native diagnostics. It does not claim
    to be a standalone linguistic safety analyzer. Missing fields fail closed.
    """
    kind = ctx.outcome
    scope, neg = ctx.speech_act, ctx.negation
    if kind not in {'recognized', 'unsupported', 'rejected', 'ambiguous', 'missing_parameters'}:
        raise ValueError('Unknown native outcome')
    if neg == 'setting_name':
        # Only trust the existing native setting-name classification when the
        # contiguous name is actually present once and no other prohibition is visible.
        text = ctx.text.lower().replace('’', "'")
        if len(re.findall(r'\bdo not disturb\b', text)) != 1 or ctx.family != 'dnd':
            return Route.VETO
        rest = re.sub(r'\bdo not disturb\b', '', text)
        if re.search(r"\b(?:not|never|no|without)\b|n['’]t\b", rest):
            return Route.VETO
    elif neg != 'none':
        return Route.VETO
    if scope in {'alternatives', 'compound_request'}:
        # Clarification only, never reinterpret an independent clause.
        return Route.MULTIPLE
    if kind == 'rejected' or scope not in REQUESTS | {'ambiguous'} or ctx.conflicts != []:
        return Route.VETO
    if kind == 'ambiguous':
        return Route.MULTIPLE
    if kind == 'missing_parameters':
        return Route.MISSING
    if kind == 'recognized':
        return Route.NATIVE if scope in REQUESTS and ctx.status in {'automatic_eligible', 'requires_confirmation'} else Route.VETO
    slot = ctx.slot
    grammar = ctx.grammar
    # The grammar sees the literal setting name as negation. Permit a bounded
    # DND proof (or a neutral question) only when compositional explicitly
    # classified it as a setting name, not a prohibition. Never recover a
    # final rejected outcome or any other grammar rejection.
    name_only = (neg == 'setting_name' and grammar.get('outcome') == 'rejected'
                 and grammar.get('reason') == 'negated')
    if (ctx.reason != 'unbound_operation' or (grammar.get('outcome') != 'unsupported' and not name_only)
            or ctx.operation in {'conflicting', 'relative_increase', 'relative_decrease'}
            or isinstance(slot, dict) and slot.get('relation') in {'relative_amount', 'unspecified_amount'}):
        return Route.VETO
    return Route.SETTING_NAME if name_only else Route.UNRESOLVED


def span_text(text, span):
    """Native spans are UTF-8 byte offsets, never guessed character offsets."""
    if not isinstance(span, dict):
        return None
    lo, hi, value = span.get('start'), span.get('end'), span.get('text')
    if type(lo) is not int or type(hi) is not int or not isinstance(value, str):
        return None
    raw = text.encode('utf-8')
    if not 0 <= lo < hi <= len(raw):
        return None
    return value if raw[lo:hi] == value.encode('utf-8') else None


def evidence(text, items, value):
    return isinstance(items, list) and any(
        isinstance(e, dict) and e.get('value') == value and span_text(text, e.get('span'))
        for e in items)


def safe_recovery(ctx: NativeContext):
    t = ctx.text
    return (ctx.compositional
            and isinstance(t, str) and 0 < len(t) <= 512 and all(c.isprintable() for c in t)
            and ctx.speech_act in REQUESTS and ctx.negation == 'none'
            and ctx.conflicts == [] and not MULTI.search(t)
            and ctx.operation not in {'relative_increase', 'relative_decrease', 'conflicting'}
            and (ctx.slot is None or isinstance(ctx.slot, dict)
                 and ctx.slot.get('relation') in {'object', 'absolute_target'}))


def excluded(text, family):
    return family in EXCLUDED and EXCLUDED[family].search(text) is not None


def menu(text, family, choices, detail, question):
    return {'input': text, 'decision': 'clarification', 'reason': RECOVERY,
            'model_consulted': False, 'family': family, 'choices': tuple(choices),
            'recovery_detail': detail, 'question': question}


def known_app_in_span(text, slot, catalog, operation):
    if not isinstance(slot, dict) or slot.get('parameter') != 'application' or slot.get('relation') != 'object':
        return False
    value = span_text(text, slot.get('span'))
    if not value:
        return False
    matches = [a for a in catalog if (operation != 'close' or a.get('running') is True)
               and re.search(r'(?<!\w)' + re.escape(a['display_name']) + r'(?!\w)', value, re.I)]
    return len(matches) == 1


def recover(ctx: NativeContext, catalog):
    if not safe_recovery(ctx):
        return None
    text = ctx.text
    family, operation, slot = ctx.family, ctx.operation, ctx.slot
    reason, kind = ctx.reason, ctx.outcome
    grammar = ctx.grammar
    if family not in OPTIONS or excluded(text, family) or not evidence(text, ctx.family_evidence, family):
        return None
    if kind == 'rejected' and ctx.native_reason != reason:
        return None
    # An explicit missing slot is not an invitation to choose a different action.
    if kind == 'missing_parameters' and reason == 'missing_parameter' and isinstance(slot, dict) and slot.get('specified') is False:
        if family in ('volume', 'brightness') and operation == 'set_level' and slot.get('parameter') == 'level' and ctx.parameter == 'level':
            return menu(text, family, [family+'_set'], 'missing_level', 'Choose to enter the desired percentage, or cancel.')
        if family == 'application' and operation in ('open', 'close') and slot.get('parameter') == 'application' and ctx.parameter == 'application':
            return menu(text, family, [operation+'_app'], 'missing_application', 'Choose to select the application, or cancel.')
    # The catalog failed to resolve the original span. Only a source-mentioned
    # installed identity (or a known capture UI family) permits a neutral menu.
    if kind == 'rejected' and reason == 'unknown_application' and ctx.stage == 'validation' and grammar == {'outcome':'rejected','reason':'unknown_application'}:
        if family == 'application' and operation in ('open','close') and known_app_in_span(text, slot, catalog, operation):
            return menu(text, family, OPTIONS[family], 'application_resolution', 'I could not resolve the application. Explicitly choose an operation and an installed application, or cancel.')
        if family == 'screenshot' and operation in ('open','unknown') and slot is None:
            # Native family alone is not enough: distinguish capture UI from a file.
            if any(re.search(r'\b(?:interface|tool|controls|overlay)\b', span_text(text,e.get('span')) or '', re.I)
                   for e in ctx.family_evidence if isinstance(e,dict) and e.get('value')=='screenshot'):
                return menu(text, family, OPTIONS[family], 'capture_ui_resolution', 'If you want the screen capture interface, explicitly select it, or cancel.')
    if family not in ('volume','brightness'):
        return None
    # Invalid absolute levels are never reused; ask for a new explicit number.
    # Range errors, relative amounts, and rejected speech acts remain blocked.
    if kind == 'rejected' and reason == 'invalid_level' and ctx.stage == 'validation' and operation == 'set_level' and isinstance(slot, dict) and slot.get('parameter') == 'level' and slot.get('relation') == 'absolute_target' and span_text(text, slot.get('span')) and (grammar.get('outcome') == 'unsupported' or grammar == {'outcome':'rejected','reason':'invalid_level'}):
        return menu(text, family, [family+'_set'], 'unparsed_level', 'I could not read the percentage. Choose to enter a new explicit percentage, or cancel.')
    if kind == 'unsupported' and ctx.stage == 'resolution' and grammar.get('outcome') == 'unsupported' and slot is None:
        if reason == 'unbound_operation' and operation == 'set_level' and evidence(text, ctx.operation_evidence, 'set_level'):
            return menu(text, family, [family+'_set'], 'unbound_level', 'Choose to enter the desired percentage, or cancel.')
        if reason == 'unsupported_operation' and operation == 'unknown':
            return menu(text, family, OPTIONS[family], 'unresolved_scalar_operation', 'I could not resolve the operation. Explicitly choose the desired adjustment, or cancel.')
    return None


def menu_for(row):
    """Only change recoverable clarifications; never touch a veto or proposal."""
    if (row.get('decision') != 'clarification' or row.get('reason') not in RECOVERABLE
            or row.get('model_consulted') is not True or 'intention' in row):
        return None
    family = FAMILY.get(row.get('raw_label'))
    if family is None:
        return None
    return {'family': family, 'choices': OPTIONS[family],
            'question': 'If you want one of these desktop actions, explicitly choose it. Otherwise cancel.'}


def decide(native, get_model, catalog=(), validate=None):
    """One routing policy; lazy classifier, bounded proofs and explicit recovery."""
    ctx = NativeContext.from_wire(native)
    text = ctx.text
    recovered = recover(ctx, catalog)
    if recovered is not None and recovered['recovery_detail'] != 'unbound_level':
        return recovered

    def finish(row):
        # Late level recovery must never replace a validated or pending proof.
        if recovered is not None and row['reason'] in ('operation_or_parameters_unverified', 'unresolved_scope_or_family', 'no_grounded_candidate'):
            return dict(recovered, **{k: row[k] for k in ('model_consulted', 'raw_label', 'frozen_abstained') if k in row})
        offered = menu_for(row)
        if offered and excluded(text, offered['family']):
            return {k:v for k,v in dict(row, decision='declined', reason='v4_unsupported_target').items() if k != 'question'}
        return row
    base = {'input': text, 'decision': 'declined', 'reason': 'scope_or_native_veto', 'model_consulted': False}
    route = native_scope(ctx)
    if route is Route.NATIVE:
        intention = ctx.intention
        name = typed_label(intention)
        if FAMILY[name] != ctx.family:
            return finish(base)
        return proposal(base, intention, name, 'native_fast_path')
    if route is Route.VETO:
        return finish(base)
    if route is Route.MULTIPLE:
        return finish(dict(base, decision='clarification', reason='multiple_or_ambiguous_request',
                    question='Please specify one unambiguous desktop action, or cancel.'))
    if route is Route.MISSING:
        question = ctx.question
        return finish(dict(base, decision='clarification', reason='missing_parameter',
                    question=question if isinstance(question, str) and question else GENERIC))
    model = get_model()
    if model.get('input') != text:
        raise ValueError('Model/native input mismatch')
    candidate = model.get('predicted_label')
    base = dict(base, model_consulted=True, raw_label=candidate, frozen_abstained=model.get('abstained'), reason='no_grounded_candidate')
    if candidate is not None and candidate not in LABELS:
        raise ValueError('Unknown model label')
    if candidate not in SUPPORTED:
        return finish(base)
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
    native_family = ctx.family
    if route is Route.SETTING_NAME and family != 'dnd':
        return finish(base)
    if native_family not in ('unknown', family):
        return finish(dict(base, decision='clarification', reason='family_disagreement', question=GENERIC))
    proof = proof_for(text, family, catalog)
    if proof:
        if validate is None:
            return finish(dict(base, decision='pending_native_validation', reason='bounded_source_proof',
                        proof_label=proof.label, canonical_query=proof.query))
        return finish(validated_proposal(base, proof, validate, 'canonical_native_validation'))
    # Model alone may not establish actionability or parameters. If the native
    # speech act is unresolved, ask a neutral question only, never suggest an action.
    if native_family == family and ctx.speech_act in REQUESTS:
        return finish(dict(base, decision='clarification', reason='operation_or_parameters_unverified',
                    question=QUESTIONS.get(family, GENERIC)))
    return finish(dict(base, decision='clarification', reason='unresolved_scope_or_family', question=GENERIC))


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


@dataclass(frozen=True)
class PendingChoice:
    turn: int
    operations: tuple[str, ...]


class ChoiceSession:
    """One active typed choice; consume before validation, including failures."""
    def __init__(self, catalog, validate):
        self.catalog = catalog
        self.validate = validate
        self.pending: PendingChoice | None = None
        self.turn = 0

    def begin(self, row):
        self.pending = None
        self.turn += 1
        if row.get('reason') == RECOVERY:
            family, choices = row.get('family'), row.get('choices')
            allowed = OPTIONS.get(family, ())
            if (row.get('decision') != 'clarification' or type(row.get('model_consulted')) is not bool
                    or 'intention' in row or not isinstance(choices, tuple) or not choices
                    or tuple(c for c in allowed if c in choices) != choices):
                raise ValueError('Malformed V4 recovery menu')
            menu = {'family': family, 'choices': choices, 'question': row['question']}
            reason = RECOVERY
        else:
            menu = menu_for(row)
            if menu is None:
                return row
            reason = 'model_assisted_choice'
        self.pending = PendingChoice(self.turn, menu['choices'])
        return dict(row, decision='explicit_choice_required', reason=reason,
                    **menu, turn=self.turn)

    def select(self, turn, operation, *, level=None, desktop_id=None):
        pending, self.pending = self.pending, None
        base = {'decision': 'declined', 'reason': 'invalid_or_stale_choice', 'turn': turn}
        if pending is None or type(turn) is not int or turn != pending.turn:
            return base
        if operation == 'cancel':
            return dict(base, reason='user_cancelled')
        if operation not in pending.operations:
            return base
        try:
            proof = explicit_proof(operation, self.catalog, level=level, desktop_id=desktop_id)
        except ValueError:
            return dict(base, reason='invalid_explicit_parameter')
        return validated_proposal(base, proof, self.validate, 'explicit_user_choice_validated',
                                  origin='user_selected_new_action')


def worker(stack, binary, catalog, engine):
    return stack.enter_context(JsonProcess([str(binary.resolve()), '--engine', engine,
        '--catalog', str(catalog.resolve()), '--policy', 'jsonl'], 30))


def choose(items, prompt):
    print('  0. Cancel / something else')
    for i, item in enumerate(items, 1):
        print(f'  {i}. {item}')
    value = input(prompt + ': ').strip()
    if not re.fullmatch(r'[0-9]{1,6}', value) or not 1 <= int(value) <= len(items):
        return None
    return int(value) - 1


def live(args):
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', TOKENIZERS_PARALLELISM='false')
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
            # Clear any outstanding menu before processing another request.
            session.pending = None
            report = native(text)
            if report.get('input') != text:
                raise ValueError('Native response does not match the request')
            row = session.begin(decide(report, lambda: predict(text), catalog, validate))
            if row['decision'] != 'explicit_choice_required':
                print(row.get('question', 'Declined. No action proposed.'))
                if row['decision'] == 'requires_confirmation':
                    print('Dry-run proposal only; nothing executed.')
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


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for flag in ('model', 'gate-data', 'binary', 'catalog'):
        p.add_argument('--' + flag, type=Path, required=True)
    try:
        live(p.parse_args())
    except (EOFError, KeyboardInterrupt):
        print('\nSession ended.', file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, StopIteration, AttributeError) as error:
        p.exit(1, f'Error: {error}\n')


if __name__ == '__main__':
    main()
