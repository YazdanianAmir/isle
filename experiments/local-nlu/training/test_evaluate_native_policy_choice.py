# SPDX-License-Identifier: GPL-3.0-or-later
import copy
import unittest
from evaluate_native_policy_choice import NativeChoiceSession, compare


class MockProcess:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.requests = []

    def request(self, payload):
        self.requests.append(payload)
        return next(self.responses)


def response(row, turn=1, pending=False, validation_calls=0):
    return dict(row=row, turn=turn, pending=pending, validation_calls=validation_calls)


class AdapterTests(unittest.TestCase):
    def test_choice_state_and_call_count(self):
        menu = {'decision': 'explicit_choice_required', 'turn': 1, 'choices': ['volume_set']}
        proposed = {'decision': 'requires_confirmation'}
        p = MockProcess([response(menu, pending=True), response(proposed, validation_calls=1),
                         response({'decision': 'declined'}, validation_calls=1)])
        calls = []
        s = NativeChoiceSession(p, calls.append)
        self.assertEqual(s.begin({'decision': 'clarification'}), menu)
        self.assertTrue(s.pending)
        self.assertEqual(s.select(1, 'volume_set', level='50'), proposed)
        self.assertIsNone(s.pending)
        s.select(1, 'volume_set', level='50')
        self.assertEqual(calls, [0, 1, 0])
        self.assertEqual(p.requests[1]['level'], '50')

    def test_unvalidated_proposal_rejected(self):
        s = NativeChoiceSession(MockProcess([response({'decision': 'requires_confirmation'}, turn=0)]), lambda n: None)
        with self.assertRaises(ValueError):
            s.select(0, 'lock')

    def test_bad_turn_count_and_pending(self):
        for r in (response({'decision': 'declined'}, turn=2),
                  response({'decision': 'declined'}, validation_calls=1),
                  response({'decision': 'declined'}, pending=True)):
            s = NativeChoiceSession(MockProcess([r]), lambda n: None)
            with self.assertRaises(ValueError):
                s.begin({'decision': 'declined'})

    def test_comparison_rejects_behavior_and_controls(self):
        row = {'case': {'id': 'x'}, 'model': None, 'initial': {'decision': 'declined'}}
        base = {'rows': [row], 'stress': [row], 'controls': [{'name': str(i), 'status': 'passed'} for i in range(20)],
                'counts': {'incorrect_proposal': 0}, 'by_label': {}}
        new = copy.deepcopy(base)
        c = compare(base, new)
        self.assertEqual(c['typed_differences'], [])
        self.assertTrue(c['controls_exact'])
        new['rows'][0]['initial']['decision'] = 'requires_confirmation'
        new['controls'][0]['status'] = 'failed'
        c = compare(base, new)
        self.assertEqual(c['typed_differences'][0]['id'], 'x')
        self.assertFalse(c['controls_exact'])


if __name__ == '__main__':
    unittest.main()
