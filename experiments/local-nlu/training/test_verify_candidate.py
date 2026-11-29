# SPDX-License-Identifier: GPL-3.0-or-later
"""Policy and scalar-proof tests. All model/native rows here are fixtures."""
import unittest
from verify_candidate import canonical_scalar, decide, replay


def prediction(text, name='volume_set', accepted=False):
    return {'input': text, 'predicted_label': name, 'score': .74,
            'tokens': 12, 'top_candidates': [{'label': name, 'score': .74}],
            'abstained': not accepted,
            'abstention_reason': None if accepted else 'below_validation_threshold'}


def native(text, family='volume', kind='unsupported', scope='command', negation='none',
           grammar='unsupported', reason='unbound_operation', conflicts=None, operation='unknown', parameter=None):
    return {'engine': 'compositional', 'input': text, 'outcome': kind,
            'diagnostics': {'reason': reason, 'grammar_outcome': {'outcome': grammar},
                            'analysis': {'family': family, 'speech_act': scope, 'negation': negation,
                                         'conflicts': [] if conflicts is None else conflicts,
                                         'operation': operation, 'parameter': parameter}}}


def grammar_result(text, family='volume', kind='set', level=27):
    return {'engine': 'grammar', 'input': text, 'outcome': 'recognized',
            'intention': {'intent': family, 'adjustment': {'kind': kind, **({'level': level} if kind == 'set' else {})}},
            'decision': {'status': 'automatic_eligible'}}


class VerifyTests(unittest.TestCase):
    def test_explicit_target(self):
        for text, expected in [('Set the system volume to 27%.', 'Set the volume to 27%.'),
                               ('Would you adjust my audio level at twenty-seven percent?', 'Set the volume to twenty-seven percent.'),
                               ('Raise my volume to 27 percent.', 'Set the volume to 27 percent.')]:
            with self.subTest(text=text):
                self.assertEqual(canonical_scalar(text, 'volume_set'), expected)

    def test_reject_relative_and_missing_relation(self):
        for t in ('Raise volume by 7%.', 'Raise volume 7%.', 'Increase the volume by one step.',
                  'Lower volume to 27% by 4%.', 'Set volume somewhere near 27%.', 'Set volume to twenty and seven percent.'):
            with self.subTest(t=t):
                self.assertIsNone(canonical_scalar(t, 'volume_set'))
                self.assertIsNone(canonical_scalar(t, 'volume_up'))

    def test_default_step_and_wrong_direction(self):
        self.assertEqual(canonical_scalar('Decrease the system volume a little.', 'volume_down'), 'Decrease the volume.')
        self.assertIsNone(canonical_scalar('Decrease the system volume a little.', 'volume_up'))

    def test_no_partial_or_cross_property_match(self):
        for t in ('Make the sound darker.', 'Set microphone volume to 27%.', 'Set volume of my microphone to 27%.',
                  'Set volume to 27% and lock my screen.', 'Set volume to 27% or 30%.', 'Don\'t set volume to 27%.',
                  'How do I set volume to 27%?', 'Tell me how to set volume to 27%.',
                  'Set volume to 27%.?!', 'Set volume to 27%\nLock screen', 'Set screen brightness to 27%.'):
            with self.subTest(t=t):
                self.assertIsNone(canonical_scalar(t, 'volume_set'))

    def test_new_proof_pending_without_validator(self):
        text = 'Adjust my output volume to 27%.'
        row = decide(prediction(text), native(text))
        self.assertEqual(row['decision'], 'pending_native_validation')
        self.assertNotIn('intention', row)

    def test_native_validation_enables_confirmation_only(self):
        text = 'Adjust my output volume to 27%.'
        row = decide(prediction(text), native(text), grammar_result)
        self.assertEqual(row['decision'], 'requires_confirmation')
        self.assertEqual(row['intention']['adjustment']['level'], 27)
        self.assertEqual(row['verified_label'], 'volume_set')
        self.assertEqual(row['question'], 'Set output volume to 27%?')

    def test_validator_must_match_label_and_bounds(self):
        text = 'Adjust my output volume to 27%.'
        for bad in (lambda s: grammar_result(s, 'brightness'), lambda s: grammar_result(s, level=127),
                    lambda s: grammar_result(s, level=True), lambda s: {'engine': 'grammar', 'input': s, 'outcome': 'rejected'}):
            with self.subTest(bad=bad):
                self.assertEqual(decide(prediction(text), native(text), bad)['decision'], 'declined')

    def test_scope_and_grammar_veto_before_proof(self):
        text = 'Adjust my output volume to 27%.'
        def forbidden(_):
            self.fail('Should not invoke canonical validation')
        for overrides in ({'scope': 'informational_question'}, {'scope': 'hypothetical'}, {'scope': 'quoted_or_reported'},
                          {'negation': 'unresolved_or_prohibition'}, {'kind': 'rejected'}, {'grammar': 'rejected'},
                          {'conflicts': ['contradiction']}, {'operation': 'relative_increase'},
                          {'parameter': {'relation': 'unspecified_amount'}}):
            with self.subTest(overrides=overrides):
                self.assertEqual(decide(prediction(text, accepted=True), native(text, **overrides), forbidden)['decision'], 'declined')

    def test_dnd_disagreement_neutral_question(self):
        text = 'Let system notifications through.'
        row = decide(prediction(text, 'dnd_on', accepted=True), native(text, family='dnd'))
        self.assertEqual(row['decision'], 'clarification')
        self.assertIn('allow desktop notifications or silence them', row['question'])
        self.assertNotIn('intention', row)

    def test_no_screenshot_or_lock_guess_from_raw_confidence(self):
        for name, text, family in [('screenshot', 'Show my saved screenshots.', 'screenshot'),
                                   ('lock', 'Explain locking the workstation.', 'screen_lock')]:
            row = decide(prediction(text, name, accepted=True), native(text, family=family))
            self.assertEqual(row['decision'], 'clarification')
            self.assertNotIn('intention', row)

    def test_recognized_agreement_and_disagreement(self):
        text = 'Set the volume to 27%.'
        n = dict(native(text, kind='recognized'), intention=grammar_result(text)['intention'], decision={'status': 'automatic_eligible'})
        self.assertEqual(decide(prediction(text), n)['decision'], 'requires_confirmation')
        self.assertEqual(decide(prediction(text, 'volume_up'), n)['decision'], 'clarification')

    def test_compound_and_alternatives_never_propose(self):
        for scope in ('compound_request', 'alternatives'):
            text = 'Set volume or brightness.'
            row = decide(prediction(text, accepted=True), native(text, scope=scope))
            self.assertEqual(row['decision'], 'clarification')
            self.assertNotIn('intention', row)

    def test_model_overlength_or_inconsistent_fails_closed(self):
        text = 'Set the volume to 27%.'
        p = prediction(text)
        p['tokens'] = 65
        with self.assertRaises(ValueError):
            decide(p, native(text))
        self.assertEqual(decide(dict(prediction(text), predicted_label=None, abstention_reason='overlength'), native(text))['decision'], 'declined')

    def test_replay_alignment_and_no_false_success(self):
        text = 'Set the output volume to 27%.'
        p, n = prediction(text), native(text)
        with self.assertRaises(ValueError):
            replay([p], [native('different input')])
        with self.assertRaises(ValueError):
            replay([p], [n], [{'text': 'different input', 'label': 'volume_set'}])
        with self.assertRaises(ValueError):
            replay([p], [n], verify_original=lambda _: native(text, family='brightness'))
        report = replay([p], [n], [{'text': text, 'label': 'volume_set'}])
        self.assertEqual(report['counts']['correct_pending_labels'], 1)
        self.assertNotIn('correct_verified_labels', report['counts'])


if __name__ == '__main__':
    unittest.main()
