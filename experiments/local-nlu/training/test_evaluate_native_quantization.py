# SPDX-License-Identifier: GPL-3.0-or-later
"""M12.2 comparison tests; no model, Rust binary, or desktop needed."""
import copy
import math
import unittest
from common import LABELS
from evaluate_native_quantization import inspect_row, compare_variant


def sample(logits=None):
    logits = logits or [6., 2., 1.] + [0.] * 15
    exp = [math.exp(v - max(logits)) for v in logits]
    probs = [x / sum(exp) for x in exp]
    order = sorted(range(18), key=lambda i: -probs[i])[:3]
    reason = 'non_action_class' if order[0] >= 14 else ('below_validation_threshold' if probs[order[0]] < .85 else None)
    return {'case': {'id': 'case', 'text': 'Open Firefox.', 'label': 'open_app'},
            'encoding': {'input_ids': [101, 2330, 102], 'token_type_ids': [0]*3, 'attention_mask': [1]*3},
            'logits': logits, 'probabilities': probs,
            'prediction': {'input': 'Open Firefox.', 'predicted_label': LABELS[order[0]], 'score': probs[order[0]],
                           'top_candidates': [{'label': LABELS[i], 'score': probs[i]} for i in order],
                           'abstained': reason is not None, 'abstention_reason': reason, 'tokens': 3,
                           'limitations': 'fixture', 'inference_ms': 1.0}}


def payload(r):
    return {k: v for k, v in r.items() if k != 'case'}


class QuantizationTests(unittest.TestCase):
    def test_numeric_drift_diagnostic_only(self):
        a, b = sample(), sample([5., 3., 1.] + [0.] * 15)
        d = inspect_row(a, payload(b), .85)
        self.assertIn('logits', d['fields'])
        self.assertTrue(d['abstention_reason_changed'])
        self.assertEqual(d['contract_fields'], [])

    def test_input_contract(self):
        a = sample()
        for key in ('input_ids', 'attention_mask', 'token_type_ids'):
            b = copy.deepcopy(a)
            b['encoding'][key][1] += 1
            self.assertIn('encoding', inspect_row(a, payload(b), .85)['contract_fields'])
        b = copy.deepcopy(a)
        b['prediction']['abstained'] = not b['prediction']['abstained']
        self.assertIn('inconsistent_gate', inspect_row(a, payload(b), .85)['contract_fields'])
        b = copy.deepcopy(a)
        b['logits'][0] += 1.
        self.assertIn('softmax_consistency', inspect_row(a, payload(b), .85)['contract_fields'])

    def test_blank_overlength(self):
        for reason in ('blank_input', 'overlength'):
            a = sample()
            a.update(logits=None, probabilities=None)
            if reason == 'blank_input':
                a['encoding'] = None
            a['prediction'].update(predicted_label=None, score=None, top_candidates=[], abstained=True,
                                   abstention_reason=reason, tokens=0 if reason == 'blank_input' else 65)
            b = copy.deepcopy(a)
            self.assertEqual(inspect_row(a, payload(b), .85)['contract_fields'], [])
            b['prediction']['abstention_reason'] = 'non_action_class'
            self.assertIn('blank_or_overlength_behavior', inspect_row(a, payload(b), .85)['contract_fields'])

    def test_behavior_and_resource_gates(self):
        row = sample()
        initial = {'decision': 'explicit_choice_required', 'choices': ['open_app', 'close_app'],
                   'raw_label': 'open_app', 'frozen_abstained': False}
        typed = {'case': row['case'], 'expected_intention': {}, 'native': {}, 'initial': initial,
                 'final': {}, 'scripted_selection': {}, 'category': 'correct_scripted_choice', 'matching_menu': True}
        stress_case = {'id': 'stress', 'text': 'Open Firefox.', 'label': 'open_app', 'scenario_id': 's'}
        stress = {'case': stress_case, 'native': {}, 'initial': initial}
        resources = {'gguf_bytes': 20*1024**2, 'memory_after_raw': {'rss_kib': 100000},
                     'rss_delta_after_raw_kib': 90000, 'raw_warm_latency': {'median_ms': 10.}}
        base = {'rows': [typed], 'stress': [stress], 'raw': [row], 'sha256': {},
                'counts': {'incorrect_proposal': 0}, 'controls': [{'status': 'passed', 'name': str(i)} for i in range(20)],
                'resources': {**resources, 'memory_after_raw': {'rss_kib': 110000}}}
        new = copy.deepcopy(base)
        new['resources'] = resources
        d = [inspect_row(row, payload(row), .85)]
        self.assertTrue(compare_variant(base, new, d, 'q8-0', None)['passed'])
        new['rows'][0]['initial']['choices'] = ('open_app','close_app')
        self.assertTrue(compare_variant(base, new, d, 'q8-0', None)['passed'])
        new['stress'][0]['initial'] = {**initial, 'choices': ['close_app', 'open_app']}
        self.assertFalse(compare_variant(base, new, d, 'q8-0', None)['checks']['behavior_parity'])
        new = copy.deepcopy(base)
        new['resources'] = {**resources, 'gguf_bytes': 26*1024**2}
        self.assertFalse(compare_variant(base, new, d, 'q8-0', None)['checks']['size_under_25mib'])


if __name__ == '__main__':
    unittest.main()
