# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise guided collection without microphone or model access."""
from collections import Counter
from contextlib import redirect_stdout
from copy import deepcopy
import io
from pathlib import Path
import runpy
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from human_common import ROOT, catalog_ref, read_json, save_json

module = runpy.run_path(str(Path(__file__).with_name('guided-voice.py')))
g = module['run'].__globals__


class GuidedTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.args = SimpleNamespace(dataset=Path(tmp.name)/'assisted.json',
                                    catalog=ROOT/'datasets/grammar-applications.json', seconds=5)
        self.cases = module['suite'](read_json(self.args.catalog))
        # The Rust validator is unavailable in this test environment. Keep the
        # real Python metadata validator and replace only its native call.
        native = module['checked_dataset'].__globals__
        p = patch.dict(native, {'validate_native': lambda args, path: None})
        p.start()
        self.addCleanup(p.stop)

    def seed(self, case, complete=True):
        case = deepcopy(case)
        case['metadata']['labeled_utc'] = '2026-11-29T00:00:00+00:00'
        if complete:
            case['text'] = 'Can you open firefox for me?'
            case['metadata']['speech'].update(pending=False, recording_ns=5, whisper_ns=2)
        save_json(self.args.dataset, {'version': 1, 'provenance': {'kind': 'independent_human',
                  'catalog': catalog_ref(self.args.catalog)}, 'examples': [case]})

    def simulate(self, answers, hearing=None):
        def hear(*_):
            if hearing:
                return hearing()
            return 'misheard words', {'recording_ns': 5, 'whisper_ns': 2}, 0
        with patch.dict(g, {'Recorder': lambda _: object(),
                            'Whisper': lambda *_: SimpleNamespace(device='cpu', config={'device':'cpu'}),
                            'hear': hear}), patch('builtins.input', side_effect=answers), redirect_stdout(io.StringIO()):
            module['run'](self.args)

    def test_all_50_labels_and_unique_sentences(self):
        self.assertEqual(len(self.cases), 50)
        self.assertEqual(len({module['words'](c) for c in self.cases}), 50)
        self.assertEqual(Counter(c['expected']['outcome'] for c in self.cases),
                         {'recognized':28,'rejected':8,'ambiguous':3,'missing_parameters':3,'unsupported':8})
        self.assertEqual(len({str(c['expected']['intention']) for c in self.cases[:28]}), 18)
        self.assertEqual(self.cases[38]['expected']['ambiguity']['candidates'][0]['desktop_id'], 'example-code.desktop')

    def test_preserve_completed_and_resume_next(self):
        self.seed(self.cases[0])
        before = read_json(self.args.dataset)['examples'][0]
        self.simulate(['', '', 'q'])
        result = read_json(self.args.dataset)
        self.assertEqual(result['provenance']['kind'], module['KIND'])
        self.assertEqual(result['examples'][0]['text'], before['text'])
        self.assertEqual(result['examples'][0]['expected'], before['expected'])
        row = result['examples'][1]
        self.assertEqual(row['text'], 'misheard words')
        self.assertEqual(row['metadata']['speech']['corrected'], module['words'](self.cases[1]))
        self.assertTrue(module['complete'](row))
        self.simulate(['q'])
        self.assertEqual(len(read_json(self.args.dataset)['examples']), 2)

    def test_skip_not_saved_and_quit(self):
        self.simulate(['s', 'q'])
        self.assertEqual(read_json(self.args.dataset)['examples'], [])

    def test_pending_label_survives_recording_interrupt(self):
        def interrupt():
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.simulate([''], interrupt)
        row = read_json(self.args.dataset)['examples'][0]
        self.assertTrue(row['metadata']['speech']['pending'])
        self.assertEqual(row['expected'], self.cases[0]['expected'])
        self.simulate(['', '3', 'q'])
        self.assertTrue(module['complete'](read_json(self.args.dataset)['examples'][0]))

    def test_raw_transcript_survives_correction_interrupt(self):
        with self.assertRaises(KeyboardInterrupt):
            self.simulate(['', KeyboardInterrupt()])
        row = read_json(self.args.dataset)['examples'][0]
        self.assertEqual(row['text'], 'misheard words')
        self.assertTrue(row['metadata']['speech']['correction_pending'])
        def no_record():
            self.fail('Should resume correction without recording again')
        self.simulate(['1', 'q'], no_record)
        row = read_json(self.args.dataset)['examples'][0]
        self.assertEqual(row['text'], 'misheard words')
        self.assertEqual(row['metadata']['speech']['corrected'], module['words'](self.cases[0]))
        self.assertTrue(module['complete'](row))

    def test_unrelated_or_mislabeled_rows_refused_without_write(self):
        case = deepcopy(self.cases[0])
        case['category'] = 'independent'
        self.seed(case)
        before = self.args.dataset.read_bytes()
        with self.assertRaises(ValueError):
            self.simulate([])
        self.assertEqual(self.args.dataset.read_bytes(), before)
        case = deepcopy(self.cases[0])
        case['expected'] = {'outcome':'unsupported'}
        self.seed(case)
        before = self.args.dataset.read_bytes()
        with self.assertRaises(ValueError):
            self.simulate([])
        self.assertEqual(self.args.dataset.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
