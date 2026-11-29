# SPDX-License-Identifier: GPL-3.0-or-later
"""V2 policy regression tests; native and model responses are explicit fixtures."""
import unittest
from verify_candidate_v2 import decide, proof_for, replay, validate_proof
from test_verify_candidate import prediction, native, grammar_result

CATALOG = [{'display_name': 'Firefox', 'desktop_id': 'org.mozilla.firefox.desktop', 'running': True},
           {'display_name': 'Text Editor', 'desktop_id': 'editor.desktop', 'running': False}]


def forbidden(*_):
    raise AssertionError('This path must not consult the model or canonical validator')


def dnd(text, state):
    return {'engine': 'grammar', 'input': text, 'outcome': 'recognized',
            'intention': {'intent': 'dnd', 'state': state}, 'decision': {'status': 'automatic_eligible'}}


def setting_name(text, **overrides):
    row = native(text, family='dnd', negation='setting_name', grammar='rejected', **overrides)
    row['diagnostics']['grammar_outcome']['reason'] = 'negated'
    return row


class V2Tests(unittest.TestCase):
    def test_native_first_never_loads_model(self):
        text = 'Turn off Do Not Disturb.'
        row = dict(setting_name(text, kind='recognized'), intention=dnd(text, 'disable')['intention'],
                   decision={'status': 'automatic_eligible'})
        result = decide(row, forbidden, validate=forbidden)
        self.assertEqual(result['decision'], 'requires_confirmation')
        self.assertEqual(result['verified_label'], 'dnd_off')
        self.assertFalse(result['model_consulted'])

    def test_native_policy_veto(self):
        text = 'Set volume to 27%.'
        row = dict(native(text, kind='recognized'), intention=grammar_result(text)['intention'], decision={'status': 'rejected'})
        self.assertEqual(decide(row, forbidden, validate=forbidden)['decision'], 'declined')

    def test_hard_vetoes_before_classifier(self):
        text = 'Set the output volume to 27%.'
        for overrides in ({'kind': 'rejected'}, {'scope': 'hypothetical'}, {'scope': 'informational_question'},
                          {'scope': 'quoted_or_reported'}, {'negation': 'unresolved_or_prohibition'},
                          {'grammar': 'rejected'}, {'reason': 'custom_relative_amount_unsupported'},
                          {'operation': 'relative_increase'}, {'parameter': {'relation': 'unspecified_amount'}},
                          {'conflicts': ['contradiction']}):
            with self.subTest(overrides=overrides):
                self.assertEqual(decide(native(text, **overrides), forbidden, validate=forbidden)['decision'], 'declined')

    def test_compound_and_alternatives_have_no_intention(self):
        for scope in ('compound_request', 'alternatives'):
            result = decide(native('Turn up volume or brightness.', scope=scope), forbidden, validate=forbidden)
            self.assertEqual(result['decision'], 'clarification')
            self.assertNotIn('intention', result)

    def test_missing_parameter_uses_native_question(self):
        row = dict(native('Open an app.', family='application', kind='missing_parameters'),
                   decision={'status': 'requires_clarification', 'question': 'Which application did you mean?'})
        result = decide(row, forbidden)
        self.assertEqual(result['question'], 'Which application did you mean?')
        self.assertNotIn('intention', result)

    def test_unresolved_speech_act_full_proof(self):
        text = 'Fire up the Firefox app.'
        row = native(text, family='unknown', scope='ambiguous')
        result = decide(row, lambda: prediction(text, 'open_app'), CATALOG)
        self.assertEqual(result['decision'], 'pending_native_validation')
        self.assertEqual(result['canonical_query'], 'Open Firefox.')
        self.assertNotIn('intention', result)

    def test_setting_name_exception_bounded(self):
        text = 'Could you take the desktop out of Do Not Disturb?'
        row = setting_name(text, scope='polite_request')
        result = decide(row, lambda: prediction(text, 'dnd_on'), validate=lambda q: dnd(q, 'disable'))
        self.assertEqual(result['verified_label'], 'dnd_off')
        self.assertEqual(result['decision'], 'requires_confirmation')
        self.assertIn('Allow desktop notifications', result['question'])
        for bad in ("Don't turn off Do Not Disturb.", 'Never turn off Do Not Disturb.',
                    'Turn off Do Not Disturb, not now.', 'Do Not Disturb or Do Not Disturb.'):
            with self.subTest(bad=bad):
                self.assertEqual(decide(setting_name(bad), forbidden, validate=forbidden)['decision'], 'declined')
        # Never recover a final native rejection even if its analysis says setting_name.
        self.assertEqual(decide(setting_name(text, kind='rejected'), forbidden)['decision'], 'declined')

    def test_unresolved_setting_name_clarification_only(self):
        text = 'Turn on Do Not Disturb while I work.'
        result = decide(setting_name(text), lambda: prediction(text, 'dnd_on'), validate=forbidden)
        self.assertEqual(result['decision'], 'clarification')
        self.assertNotIn('intention', result)

    def test_scalar_exact_amount_and_wrong_direction(self):
        for text, value in [('Set the volume to 27.5%.', 27.5), ('Bring the system volume to thirty-seven percent.', 37),
                            ('Put the volume at half.', 50), ('Set volume to one hundred percent.', 100)]:
            with self.subTest(text=text):
                proof = proof_for(text, 'volume', CATALOG)
                self.assertEqual(proof.level, value)
                self.assertTrue(validate_proof(proof, grammar_result(proof.query, level=value)))
                self.assertFalse(validate_proof(proof, grammar_result(proof.query, level=value + 1)))
                self.assertFalse(validate_proof(proof, grammar_result(proof.query, level=True)))
        text = 'Could you bump up the volume?'
        result = decide(native(text), lambda: prediction(text, 'volume_down'),
                        validate=lambda q: grammar_result(q, kind='increase'))
        self.assertEqual(result['verified_label'], 'volume_up')

    def test_no_partial_or_unsupported_proofs(self):
        for text, family in [('Raise volume by 7%.', 'volume'), ('Raise volume 7%.', 'volume'),
                             ('Set volume to 101%.', 'volume'), ('Set brightness to 25% or 30%.', 'brightness'),
                             ('Make sound darker.', 'volume'), ('Set microphone volume to 30%.', 'volume'),
                             ('Set screen to 30%.', 'brightness'), ('Make the screen louder.', 'brightness'),
                             ('Set the volume to 30% then lock the screen.', 'volume'), ('How do I lock my screen?', 'screen_lock'),
                             ('Show my saved screenshots.', 'screenshot'), ('Open the screenshot.', 'screenshot'),
                             ('Lock the screen if I leave.', 'screen_lock'), ('Tell me how to lock the screen.', 'screen_lock'),
                             ('Turn on dark mode off.', 'dark_mode'), ('Turn off Do Not Disturb and open Firefox.', 'dnd'),
                             ('Don’t turn off Do Not Disturb.', 'dnd'), ('Set volume to 20%.?!', 'volume'),
                             ('Set volume to 20%\nLock screen', 'volume')]:
            with self.subTest(text=text):
                self.assertIsNone(proof_for(text, family, CATALOG))

    def test_exact_application_identity(self):
        proof = proof_for('Fire up the Firefox app.', 'application', CATALOG)
        self.assertEqual(proof.desktop_id, 'org.mozilla.firefox.desktop')
        self.assertIsNone(proof_for('Fire up Firefoxx.', 'application', CATALOG))
        self.assertIsNone(proof_for('Quit Text Editor.', 'application', CATALOG))
        self.assertIsNone(proof_for('Open Firefox and Text Editor.', 'application', CATALOG))
        self.assertIsNone(proof_for('Open Firefox.', 'application', [*CATALOG, dict(CATALOG[0], desktop_id='other.desktop')]))
        result = {'engine': 'grammar', 'input': proof.query, 'outcome': 'recognized',
                  'decision': {'status': 'automatic_eligible'},
                  'intention': {'intent': 'open_app', 'application': {'display_name': 'Firefox', 'desktop_id': 'other.desktop'}}}
        self.assertFalse(validate_proof(proof, result))
        result['intention']['application']['desktop_id'] = proof.desktop_id
        self.assertTrue(validate_proof(proof, result))

    def test_native_family_conflict_never_proposes(self):
        text = 'Set the volume to 27%.'
        result = decide(native(text, family='brightness'), lambda: prediction(text), validate=forbidden)
        self.assertEqual(result['decision'], 'clarification')
        self.assertNotIn('intention', result)

    def test_no_native_proof_no_proposal(self):
        text = 'Show me the screenshot collection.'
        result = decide(native(text, family='screenshot'), lambda: prediction(text, 'screenshot', accepted=True), validate=forbidden)
        self.assertEqual(result['decision'], 'clarification')
        self.assertNotIn('intention', result)

    def test_malformed_model_and_validator_fail_closed(self):
        text = 'Set the output volume to 27%.'
        for overrides in ({'input': 'other'}, {'tokens': 65}, {'score': float('nan')}, {'abstained': 'yes'}):
            with self.subTest(overrides=overrides):
                with self.assertRaises(ValueError):
                    decide(native(text), lambda: dict(prediction(text), **overrides))
        with self.assertRaises(ValueError):
            decide(native(text), lambda: prediction(text), validate=lambda _: grammar_result('other'))
        self.assertEqual(decide(native(text), lambda: prediction(text), validate=lambda q: grammar_result(q, level=72))['decision'], 'declined')

    def test_replay_alignment_and_pending_not_verified(self):
        text = 'Set the output volume to 27%.'
        m, n = prediction(text), native(text)
        refs = [{'text': text, 'label': 'volume_set'}]
        report = replay([m], [n], refs, CATALOG)
        self.assertEqual(report['counts']['correct_pending_labels'], 1)
        self.assertNotIn('correct_verified_labels', report['counts'])
        with self.assertRaises(ValueError):
            replay([m], [n], [{'text': 'other', 'label': 'volume_set'}], CATALOG)
        with self.assertRaises(ValueError):
            replay([m], [n], refs, CATALOG, verify_original=lambda _: native(text, family='brightness'))

if __name__ == '__main__':
    unittest.main()
