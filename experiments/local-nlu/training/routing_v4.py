# SPDX-License-Identifier: GPL-3.0-or-later
"""M9-V4: bounded recovery to explicit choices, not inferred actions.

The original native result is never rewritten. Hard safety vetoes stay in V2.
New menus are fresh explicit requests; no original parameter is silently reused.
"""
import re
import sys

from evaluate_interactions import Runner, matches, main as evaluate
from interactive_choice import ChoiceSession, OPTIONS, menu_for
from verify_candidate import REQUESTS
from verify_candidate_v2 import decide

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


def evidence(text, a, key, value):
    items = a.get(key)
    return isinstance(items, list) and any(
        isinstance(e, dict) and e.get('value') == value and span_text(text, e.get('span'))
        for e in items)


def safe_recovery(n):
    d = n.get('diagnostics') or {}
    a = d.get('analysis') or {}
    t = n['input']
    return (n.get('engine') == 'compositional' and d.get('compositional') is True
            and isinstance(t, str) and 0 < len(t) <= 512 and all(c.isprintable() for c in t)
            and a.get('speech_act') in REQUESTS and a.get('negation') == 'none'
            and a.get('conflicts') == [] and not MULTI.search(t)
            and a.get('operation') not in {'relative_increase', 'relative_decrease', 'conflicting'}
            and (a.get('parameter') is None or isinstance(a['parameter'], dict)
                 and a['parameter'].get('relation') in {'object', 'absolute_target'}))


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


def recover(n, catalog):
    if not safe_recovery(n):
        return None
    text = n['input']; d = n['diagnostics']; a = d['analysis']
    family, operation, slot = a.get('family'), a.get('operation'), a.get('parameter')
    reason, kind = d.get('reason'), n.get('outcome')
    grammar = d.get('grammar_outcome') or {}
    if family not in OPTIONS or excluded(text, family) or not evidence(text, a, 'family_evidence', family):
        return None
    if kind == 'rejected' and n.get('reason') != reason:
        return None
    # An explicit missing slot is not an invitation to choose a different action.
    if kind == 'missing_parameters' and reason == 'missing_parameter' and isinstance(slot, dict) and slot.get('specified') is False:
        if family in ('volume', 'brightness') and operation == 'set_level' and slot.get('parameter') == 'level' and n.get('parameter') == 'level':
            return menu(text, family, [family+'_set'], 'missing_level', 'Choose to enter the desired percentage, or cancel.')
        if family == 'application' and operation in ('open', 'close') and slot.get('parameter') == 'application' and n.get('parameter') == 'application':
            return menu(text, family, [operation+'_app'], 'missing_application', 'Choose to select the application, or cancel.')
    # The catalog failed to resolve the original span. Only a source-mentioned
    # installed identity (or a known capture UI family) permits a neutral menu.
    if kind == 'rejected' and reason == 'unknown_application' and d.get('stage') == 'validation' and grammar == {'outcome':'rejected','reason':'unknown_application'}:
        if family == 'application' and operation in ('open','close') and known_app_in_span(text, slot, catalog, operation):
            return menu(text, family, OPTIONS[family], 'application_resolution', 'I could not resolve the application. Explicitly choose an operation and an installed application, or cancel.')
        if family == 'screenshot' and operation in ('open','unknown') and slot is None:
            # Native family alone is not enough: distinguish capture UI from a file.
            if any(re.search(r'\b(?:interface|tool|controls|overlay)\b', span_text(text,e.get('span')) or '', re.I)
                   for e in a['family_evidence'] if isinstance(e,dict) and e.get('value')=='screenshot'):
                return menu(text, family, OPTIONS[family], 'capture_ui_resolution', 'If you want the screen capture interface, explicitly select it, or cancel.')
    if family not in ('volume','brightness'):
        return None
    # Invalid absolute levels are never reused; ask for a new explicit number.
    # Range errors, relative amounts, and rejected speech acts remain blocked.
    if kind == 'rejected' and reason == 'invalid_level' and d.get('stage') == 'validation' and operation == 'set_level' and isinstance(slot, dict) and slot.get('parameter') == 'level' and slot.get('relation') == 'absolute_target' and span_text(text, slot.get('span')) and (grammar.get('outcome') == 'unsupported' or grammar == {'outcome':'rejected','reason':'invalid_level'}):
        return menu(text, family, [family+'_set'], 'unparsed_level', 'I could not read the percentage. Choose to enter a new explicit percentage, or cancel.')
    if kind == 'unsupported' and d.get('stage') == 'resolution' and grammar.get('outcome') == 'unsupported' and slot is None:
        if reason == 'unbound_operation' and operation == 'set_level' and evidence(text, a, 'operation_evidence', 'set_level'):
            return menu(text, family, [family+'_set'], 'unbound_level', 'Choose to enter the desired percentage, or cancel.')
        if reason == 'unsupported_operation' and operation == 'unknown':
            return menu(text, family, OPTIONS[family], 'unresolved_scalar_operation', 'I could not resolve the operation. Explicitly choose the desired adjustment, or cancel.')
    return None


def decide_v4(native, get_model, catalog=(), validate=None):
    recovered = recover(native, catalog)
    if recovered is not None and recovered['recovery_detail'] != 'unbound_level':
        return recovered
    row = decide(native, get_model, catalog, validate)
    # A bounded V2 proof may already resolve an unbound level. Keep it.
    if recovered is not None and row['decision'] not in ('requires_confirmation', 'pending_native_validation'):
        # Do not override a failed proof, conflicting family, or malformed model.
        if row['reason'] in ('operation_or_parameters_unverified', 'unresolved_scope_or_family', 'no_grounded_candidate'):
            return dict(recovered, **{k: row[k] for k in ('model_consulted', 'raw_label', 'frozen_abstained') if k in row})
    offered = menu_for(row)
    # Filter unsupported capabilities only when a menu would misrepresent them.
    # Existing direct recognition is unchanged in this pilot.
    if offered and excluded(native['input'], offered['family']):
        return {k:v for k,v in dict(row, decision='declined', reason='v4_unsupported_target').items() if k != 'question'}
    return row


class ChoiceSessionV4(ChoiceSession):
    def begin(self, row):
        if row.get('reason') != RECOVERY:
            return super().begin(row)
        self.pending = None
        self.turn += 1
        family, choices = row.get('family'), row.get('choices')
        allowed = OPTIONS.get(family, ())
        if (row.get('decision') != 'clarification' or type(row.get('model_consulted')) is not bool
                or 'intention' in row or not isinstance(choices, tuple) or not choices
                or tuple(c for c in allowed if c in choices) != choices):
            raise ValueError('Malformed V4 recovery menu')
        self.pending = (self.turn, choices)
        return dict(row, decision='explicit_choice_required', turn=self.turn)


class RunnerV4(Runner):
    def __init__(self, native, validate, predict, catalog):
        super().__init__(native, validate, predict, catalog, policy=decide_v4, session_factory=ChoiceSessionV4)

    def controls(self):
        rows = super().controls()
        # These anchors come from the frozen development suite. They are
        # interface regression checks, not new independent accuracy samples.
        recovery_cases = (
            ('recover_application', 'Start the Firefox browser, please.', 'application_resolution',
             ('open_app','close_app'), {'operation':'open_app','desktop_id':'org.mozilla.firefox.desktop'}),
            ('recover_capture_ui', 'Please launch the desktop screen capture interface.', 'capture_ui_resolution',
             ('screenshot',), {'operation':'screenshot'}),
            ('complete_missing_level', 'Set the screen brightness to a certain percentage.', 'missing_level',
             ('brightness_set',), {'operation':'brightness_set','level':'42.5'}),
            ('complete_missing_application', 'Open an application for me, please.', 'missing_application',
             ('open_app',), {'operation':'open_app','desktop_id':'org.mozilla.firefox.desktop'}),
            ('replace_invalid_level', 'Set the output volume to a particular level.', 'unparsed_level',
             ('volume_set',), {'operation':'volume_set','level':'37'}),
        )
        for name, text, detail, choices, selection in recovery_cases:
            initial, _, _, _ = self.begin(text)
            if (initial.get('decision') != 'explicit_choice_required' or initial.get('recovery_detail') != detail
                    or tuple(initial.get('choices', ())) != choices or 'intention' in initial):
                rows.append({'name':name, 'status':'not_exercised', 'initial':initial})
                continue
            before = self.validation_calls
            result = self.session.select(initial['turn'], **selection)
            replay = self.session.select(initial['turn'], **selection)
            gold = {'id':name, 'text':text, 'label':selection['operation'],
                    **{k:v for k,v in selection.items() if k != 'operation'}}
            passed = (matches(result, gold, self.catalog) and result.get('origin') == 'user_selected_new_action'
                      and replay.get('reason') == 'invalid_or_stale_choice'
                      and 'intention' not in replay and self.validation_calls == before + 1)
            rows.append({'name':name, 'status':'passed' if passed else 'failed', 'passed':passed,
                         'initial':initial, 'result':result, 'repeated_selection':replay})
        for name, text in (
            ('microphone_not_output', 'Set the microphone input level to 40 percent.'),
            ('negation_not_recovered', "Don't close GNOME Text Editor."),
            ('compound_not_recovered', 'Turn the volume up and lower the brightness.'),
            ('range_not_recovered', 'Set the volume to 135 percent.'),
            ('file_not_capture_ui', 'Open the screenshots folder in the file manager.'),
        ):
            before = self.validation_calls
            row, _, _, _ = self.begin(text)
            passed = (row['decision'] in ('declined','clarification') and 'intention' not in row
                      and self.session.pending is None and self.validation_calls == before)
            rows.append({'name':name, 'status':'passed' if passed else 'failed', 'passed':passed, 'result':row})
        return rows


def runner_v4(native, validate, predict, catalog):
    return RunnerV4(native, validate, predict, catalog)


if __name__ == '__main__':
    try:
        raise SystemExit(evaluate(runner_factory=runner_v4, variant='v4', extra_sources=('routing_v4.py',)))
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        print(f'Evaluation error: {exc}', file=sys.stderr)
        raise SystemExit(2)
