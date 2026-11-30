# SPDX-License-Identifier: GPL-3.0-or-later
"""Fixture tests; no frozen checkpoint required."""
import copy
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from common import LABELS, digest
from native_fp32_reference import (anchor_differences, boundary_cases, capture_prediction,
                                   output_path, require_hashes, tokenizer_metadata)


def prediction():
    return dict(input='Open Firefox.', predicted_label='open_app', abstained=True,
                abstention_reason='below_validation_threshold', tokens=7, limitations='fixture',
                score=.85, top_candidates=[{'label': 'open_app', 'score': .85},
                                          {'label': 'close_app', 'score': .1},
                                          {'label': 'lock', 'score': .02}])


class ReferenceTests(unittest.TestCase):
    def test_numeric_tolerance_does_not_allow_gate_or_ranking_changes(self):
        old = prediction()
        new = copy.deepcopy(old)
        new['score'] += 1e-6
        new['top_candidates'][0]['score'] += 1e-6
        self.assertEqual(anchor_differences(old, new), [])
        new['abstained'] = False
        self.assertIn('abstained', anchor_differences(old, new))
        new['top_candidates'][1:] = reversed(new['top_candidates'][1:])
        self.assertIn('top_candidates.labels', anchor_differences(old, new))

    def test_numeric_anchor_rejects_large_or_nonfinite_delta(self):
        old = prediction()
        new = copy.deepcopy(old)
        new['score'] += 1e-3
        new['top_candidates'][0]['score'] = float('nan')
        self.assertEqual(anchor_differences(old, new), ['top_candidates.scores', 'score'])

    def test_fingerprints_and_output_scope(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            local = root / 'local'
            local.mkdir()
            saved = local / 'reference.json'
            saved.write_text('frozen')
            require_hashes({'saved': saved}, {'saved': digest(saved)})
            with self.assertRaises(ValueError):
                require_hashes({'saved': saved}, {'saved': 'bad'})
            with patch('native_fp32_reference.ROOT', root):
                self.assertEqual(output_path(local / 'new.json'), local / 'new.json')
                for invalid in (saved, root / 'new.json'):
                    with self.assertRaises(ValueError):
                        output_path(invalid)

    def test_boundary_inputs_and_metadata(self):
        probes = {c['id']: c['text'] for c in boundary_cases()}
        self.assertEqual(len(probes), 15)
        self.assertFalse(probes['boundary-python_space'].strip())
        self.assertTrue(probes['boundary-zero_width'].strip())
        for n in (63, 64, 65):
            self.assertEqual(len(probes[f'boundary-tokens_{n}'].split()), n - 2)
        source = {'model': {'type': 'WordPiece', 'vocab': {'a': 1}}, 'normalizer': {'type': 'BertNormalizer'}}
        self.assertEqual(tokenizer_metadata(source), {'model': {'type': 'WordPiece'}, 'normalizer': source['normalizer']})
        self.assertIn('vocab', source['model'])

    def test_capture_forward_and_blank_overlength(self):
        import torch

        class Classifier(torch.nn.Module):
            def forward(self, input_ids, token_type_ids, attention_mask):
                return SimpleNamespace(logits=torch.arange(len(LABELS), dtype=torch.float32).unsqueeze(0))

        class PredictorFixture:
            def __init__(self):
                self.model = Classifier()

            def tokenizer(self, text, **kwargs):
                size = int(text)
                return dict(input_ids=torch.arange(size).unsqueeze(0),
                            token_type_ids=torch.zeros((1, size), dtype=torch.long),
                            attention_mask=torch.ones((1, size), dtype=torch.long))

            def predict(self, text):
                n = int(text) if text.strip() else 0
                top = []
                if 1 <= n <= 64:
                    logits = self.model(**self.tokenizer(text)).logits[0]
                    values, indices = logits.softmax(-1).topk(3)
                    top = [{'label': LABELS[i], 'score': s} for s, i in zip(values.tolist(), indices.tolist())]
                return dict(tokens=n, top_candidates=top, inference_ms=0)

        predictor = PredictorFixture()
        result = capture_prediction(predictor, '64', torch)
        self.assertEqual(len(result['logits']), 18)
        self.assertEqual(len(result['encoding']['input_ids']), 64)
        self.assertNotIn('inference_ms', result['prediction'])
        result = capture_prediction(predictor, '65', torch)
        self.assertEqual(len(result['encoding']['attention_mask']), 65)
        self.assertIsNone(result['logits'])
        self.assertIsNone(capture_prediction(predictor, '', torch)['encoding'])
        self.assertFalse(predictor.model._forward_hooks)


if __name__ == '__main__':
    unittest.main()
