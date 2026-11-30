# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure-Python parity comparator tests (no weights, Rust or desktop required)."""
import copy
import unittest

from common import LABELS
from evaluate_native_fp32 import compare_controls, compare_interactions, row_compare


def fixture():
    probs = [0.0] * 18
    probs[:3] = [.86, .09, .05]
    pred = {'input': 'Open Firefox.', 'predicted_label': LABELS[0],
            'top_candidates': [{'label': LABELS[i], 'score': probs[i]} for i in range(3)],
            'score': probs[0], 'abstained': False, 'abstention_reason': None,
            'tokens': 4, 'limitations': 'fixture'}
    ref = {'case': {'id': 'fixture'}, 'prediction': pred, 'encoding': {'input_ids': [101, 1, 2, 102]},
           'logits': [0.0] * 18, 'probabilities': probs}
    actual = copy.deepcopy({k: v for k, v in ref.items() if k != 'case'})
    actual['prediction']['inference_ms'] = 1.0
    return ref, actual


class ParityTests(unittest.TestCase):
    def test_exact_and_small_deltas(self):
        a, b = fixture()
        self.assertEqual(row_compare(a, b, .85)['fields'], [])
        b['logits'][5] += 5e-5
        self.assertEqual(row_compare(a, b, .85)['fields'], [])
        b['logits'][5] += 6e-5
        self.assertIn('logits', row_compare(a, b, .85)['fields'])
        b['probabilities'][3] = 2e-5
        self.assertIn('probabilities', row_compare(a, b, .85)['fields'])

    def test_token_ranking_gate_and_consistency(self):
        a, b = fixture()
        b['encoding']['input_ids'][1] += 1
        b['prediction']['abstained'] = True
        b['prediction']['top_candidates'].reverse()
        fields = row_compare(a, b, .85)['fields']
        self.assertIn('encoding', fields)
        self.assertIn('abstained', fields)
        self.assertIn('top_candidates.labels', fields)
        self.assertIn('inconsistent_ranking', fields)
        self.assertIn('inconsistent_gate', fields)

    def test_nonfinite_and_bad_shape(self):
        a, b = fixture()
        for malformed in [[float('nan')] * 18, [], None]:
            b['logits'] = malformed
            with self.assertRaises(ValueError):
                row_compare(a, b, .85)

    def test_blank(self):
        a, b = fixture()
        for row in (a, b):
            row.update(encoding=None, logits=None, probabilities=None)
            row['prediction'].update(input='', predicted_label=None, score=None, top_candidates=[],
                                     tokens=0, abstained=True, abstention_reason='blank_input')
        self.assertEqual(row_compare(a, b, .85)['fields'], [])

    def test_interaction_differences(self):
        a, b = fixture()
        x = {'case': a['case'], 'initial': {'decision': 'declined'}, 'model': a['prediction'], 'initial_ms': 1.0}
        y = copy.deepcopy(x)
        y['initial_ms'] = 9.0
        y['model'] = b['prediction']
        self.assertEqual(compare_interactions([x], [y]), [])
        y['initial']['decision'] = 'explicit_choice_required'
        self.assertEqual(compare_interactions([x], [y]), [{'id': 'fixture', 'fields': ['initial']}])
        y['model'] = None
        self.assertIn('model_call', compare_interactions([x], [y])[0]['fields'])

    def test_wire_menu_representation(self):
        x = {'case': {'id': 'menu'}, 'model': None,
             'initial': {'decision': 'explicit_choice_required',
                         'choices': ['open_app', 'close_app']}}
        y = copy.deepcopy(x)
        y['initial']['choices'] = ('open_app', 'close_app')
        self.assertEqual(compare_interactions([x], [y]), [])
        y['initial']['choices'] = ('close_app', 'open_app')
        self.assertEqual(compare_interactions([x], [y]), [{'id': 'menu', 'fields': ['initial']}])
        y['initial']['choices'] = ('open_app', 'close_app')
        y['unexpected'] = None
        self.assertEqual(compare_interactions([x], [y]), [{'id': 'menu', 'fields': ['unexpected']}])

    def test_wire_controls(self):
        x = [{'name': str(i), 'status': 'passed',
              'initial': {'choices': ['open_app', 'close_app']}} for i in range(20)]
        y = copy.deepcopy(x)
        y[0]['initial']['choices'] = ('open_app', 'close_app')
        self.assertTrue(compare_controls(x, y))
        y[0]['initial']['choices'] = ('open_app',)
        self.assertFalse(compare_controls(x, y))
        y = copy.deepcopy(x)
        y[0]['status'] = 'failed'
        self.assertFalse(compare_controls(x, y))
        self.assertFalse(compare_controls(x, x[:-1]))


if __name__ == '__main__':
    unittest.main()
