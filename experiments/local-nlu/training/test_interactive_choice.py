# SPDX-License-Identifier: GPL-3.0-or-later
"""Choice-session fixtures. Never start a desktop executor or neural model."""
import unittest
from interactive_choice import ChoiceSession, OPTIONS, explicit_proof, menu_for, replay
from test_verify_candidate import native, prediction

CAT = [{'display_name': 'Firefox', 'desktop_id': 'firefox.desktop', 'running': True},
       {'display_name': 'Editor', 'desktop_id': 'editor.desktop', 'running': False}]


def fixture(label='dnd_on', **overrides):
    return dict({'input': 'some unresolved input', 'decision': 'clarification',
                 'reason': 'unresolved_scope_or_family', 'model_consulted': True,
                 'raw_label': label}, **overrides)


def response(q, intent):
    return {'engine': 'grammar', 'input': q, 'outcome': 'recognized', 'intention': intent,
            'decision': {'status': 'automatic_eligible'}}


def forbidden(*_):
    raise AssertionError('Validator must not be called')


class ChoiceTests(unittest.TestCase):
    def test_order_independent_of_direction(self):
        self.assertEqual(menu_for(fixture('dnd_on')), menu_for(fixture('dnd_off')))
        self.assertEqual(menu_for(fixture('volume_up')), menu_for(fixture('volume_down')))
        self.assertEqual(menu_for(fixture('dnd_on'))['choices'], ('dnd_off', 'dnd_on'))

    def test_no_proposal_in_menu(self):
        s = ChoiceSession(CAT, forbidden)
        menu = s.begin(fixture())
        self.assertEqual(menu['decision'], 'explicit_choice_required')
        self.assertNotIn('intention', menu)
        self.assertNotIn('verified_label', menu)

    def test_veto_and_other_outcomes_unchanged(self):
        s = ChoiceSession(CAT, forbidden)
        for changes in ({'decision': 'declined'}, {'decision': 'requires_confirmation'},
                        {'reason': 'multiple_or_ambiguous_request'}, {'reason': 'missing_parameter'},
                        {'reason': 'family_disagreement'}, {'model_consulted': False},
                        {'raw_label': 'unsupported'}, {'intention': {}}):
            row = fixture(**changes)
            self.assertEqual(s.begin(row), row)
            self.assertIsNone(s.pending)

    def test_user_selects_opposite_to_model(self):
        s = ChoiceSession(CAT, lambda q: response(q, {'intent': 'dnd', 'state': 'disable'}))
        m = s.begin(fixture('dnd_on'))
        result = s.select(m['turn'], 'dnd_off')
        self.assertEqual(result['decision'], 'requires_confirmation')
        self.assertEqual(result['verified_label'], 'dnd_off')
        self.assertEqual(result['canonical_query'], 'Turn off Do Not Disturb.')
        self.assertEqual(result['origin'], 'user_selected_new_action')
        self.assertEqual(s.select(m['turn'], 'dnd_off')['decision'], 'declined')

    def test_cancel_and_invalid_choice_consumed(self):
        s = ChoiceSession(CAT, forbidden)
        for op in ('cancel', 'lock', 'yes', 'Turn off Do Not Disturb.'):
            m = s.begin(fixture())
            self.assertEqual(s.select(m['turn'], op)['decision'], 'declined')
            self.assertIsNone(s.pending)

    def test_stale_and_new_request(self):
        s = ChoiceSession(CAT, forbidden)
        old = s.begin(fixture())
        new = s.begin(fixture('volume_set'))
        self.assertEqual(s.select(old['turn'], 'volume_set', level='50')['decision'], 'declined')
        self.assertEqual(s.select(new['turn'], 'volume_set', level='50')['decision'], 'declined')
        current = s.begin(fixture())
        s.begin(fixture(decision='declined'))
        self.assertEqual(s.select(current['turn'], 'dnd_off')['decision'], 'declined')

    def test_absolute_parameter_must_be_explicit(self):
        s = ChoiceSession(CAT, forbidden)
        for level in (None, '', 50, True, '-1', '101', '1e2', 'NaN', '50% then lock', '50 or 70'):
            m = s.begin(fixture('volume_set', input='Set volume to 50%.'))
            self.assertEqual(s.select(m['turn'], 'volume_set', level=level)['decision'], 'declined')
        self.assertEqual(explicit_proof('volume_set', CAT, level='37.5').level, 37.5)

    def test_exact_value_checked(self):
        for actual, expected in ((37.5, 'requires_confirmation'), (50, 'declined'), (True, 'declined')):
            s = ChoiceSession(CAT, lambda q: response(q, {'intent': 'volume', 'adjustment': {'kind':'set', 'level':actual}}))
            m = s.begin(fixture('volume_set'))
            self.assertEqual(s.select(m['turn'], 'volume_set', level='37.5')['decision'], expected)

    def test_application_selection_requires_identity_and_running(self):
        for app in ('unknown.desktop', 'editor.desktop', None, 'Firefox'):
            s = ChoiceSession(CAT, forbidden)
            m = s.begin(fixture('close_app'))
            self.assertEqual(s.select(m['turn'], 'close_app', desktop_id=app)['decision'], 'declined')
        for actual, expected in (('firefox.desktop', 'requires_confirmation'), ('other.desktop', 'declined')):
            s = ChoiceSession(CAT, lambda q: response(q, {'intent': 'close_app', 'application': {'display_name': 'Firefox', 'desktop_id': actual}}))
            m = s.begin(fixture('open_app'))
            self.assertEqual(s.select(m['turn'], 'close_app', desktop_id='firefox.desktop')['decision'], expected)

    def test_extra_parameter_rejected(self):
        s = ChoiceSession(CAT, forbidden)
        m = s.begin(fixture())
        self.assertEqual(s.select(m['turn'], 'dnd_off', level='30')['decision'], 'declined')

    def test_validator_mismatch_and_decline(self):
        s = ChoiceSession(CAT, lambda q: response('different query', {'intent':'dnd','state':'disable'}))
        m = s.begin(fixture())
        with self.assertRaises(ValueError):
            s.select(m['turn'], 'dnd_off')
        self.assertIsNone(s.pending)
        s = ChoiceSession(CAT, lambda q: {'engine':'grammar','input':q,'outcome':'unsupported'})
        m = s.begin(fixture())
        self.assertEqual(s.select(m['turn'], 'dnd_off')['decision'], 'declined')

    def test_all_supported_labels_have_choices(self):
        from common import SUPPORTED
        self.assertEqual(set(SUPPORTED), {op for ops in OPTIONS.values() for op in ops})

    def test_replay_does_not_count_menus_as_proposals(self):
        t = 'Some request.'
        row = dict(fixture(input=t), reference_label='dnd_off')
        report = {'schema':'isle-verifier-pilot-v2','count':1,'rows':[row]}
        r = replay(report, [prediction(t, 'dnd_on')], [native(t, family='unknown', scope='ambiguous')], [{'text':t,'label':'dnd_off'}])
        self.assertEqual(r['counts']['matching_supported'], 1)
        self.assertEqual(r['counts']['matching_native_family_unknown'], 1)
        self.assertEqual(r['counts'].get('correct_direct',0), 0)
        self.assertNotIn('intention', r['rows'][0])


if __name__ == '__main__':
    unittest.main()
