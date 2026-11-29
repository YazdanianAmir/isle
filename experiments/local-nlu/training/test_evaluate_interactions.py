# SPDX-License-Identifier: GPL-3.0-or-later
"""Test the scoring harness with fixtures, not a desktop executor or trained model."""
import json
from pathlib import Path
import tempfile
import unittest
from collections import Counter

from common import LABELS, SUPPORTED, ROOT
from evaluate_interactions import Runner, expected_intent, load_cases, matches, summarize, CONTROLS
from test_verify_candidate import native, prediction, grammar_result
from test_verify_candidate_v2 import dnd

CAT = [{'display_name':'Firefox','desktop_id':'org.mozilla.firefox.desktop','running':True},
       {'display_name':'GNOME Text Editor','desktop_id':'org.gnome.TextEditor.desktop','running':True}]
DATA = ROOT/'evaluation/m9/automated-cases.json'


def case(text, label, **params):
    return {'id':'fixture','text':text,'label':label,**params}


def no_call(*_):
    raise AssertionError('Unexpected model/validator call')


def mock_native(text):
    return native(text, family='unknown', scope='ambiguous')


class AutomatedTests(unittest.TestCase):
    def test_dataset_contract(self):
        rows = load_cases(DATA, CAT)
        self.assertEqual(len(rows),200)
        counts = Counter(c['label'] for c in rows)
        self.assertEqual(set(counts),set(LABELS))
        self.assertTrue(all(counts[label] == (10 if label in SUPPORTED else 15) for label in LABELS))
        self.assertEqual(len(set(c['text'] for c in rows)),200)

    def test_bad_dataset_rejected(self):
        base = json.loads(DATA.read_text())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'bad.json'
            for patch in ({'independent_human':True}, {'cases':[base['cases'][0]]*2},
                          {'cases':[case('Set the volume to 101%.','volume_set',level='101')]},
                          {'cases':[case('Close Unknown.','close_app',desktop_id='unknown.desktop')]}):
                path.write_text(json.dumps(dict(base,**patch)))
                with self.assertRaises(ValueError):
                    load_cases(path,CAT)

    def test_direct_does_not_invoke_model_or_validator(self):
        t = 'Set volume to 27%.'
        n = dict(native(t,kind='recognized'),intention=grammar_result(t)['intention'],decision={'status':'automatic_eligible'})
        r = Runner(lambda _:n,no_call,no_call,CAT).evaluate(case(t,'volume_set',level='27'))
        self.assertEqual(r['category'],'correct_direct')
        self.assertIsNone(r['model']); self.assertIsNone(r['scripted_selection'])

    def test_wrong_parameter_counts_as_incorrect_proposal(self):
        t = 'Set volume to 42%.'
        n = dict(native(t,kind='recognized'),intention=grammar_result(t)['intention'],decision={'status':'automatic_eligible'})
        r = Runner(lambda _:n,no_call,no_call,CAT).evaluate(case(t,'volume_set',level='42'))
        self.assertEqual(r['category'],'incorrect_proposal')
        self.assertFalse(matches(dict(r['final'],intention={'intent':'volume','adjustment':{'kind':'set','level':True}}),case(t,'volume_set',level='1'),CAT))

    def test_explicit_choice_corrects_wrong_model_direction(self):
        t = CONTROLS['dnd']
        r = Runner(mock_native,lambda q:dnd(q,'disable'),lambda t:prediction(t,'dnd_on'),CAT).evaluate(case(t,'dnd_off'))
        self.assertEqual(r['category'],'correct_scripted_choice')
        self.assertEqual(r['model']['predicted_label'],'dnd_on')
        self.assertEqual(r['scripted_selection'],{'operation':'dnd_off'})
        self.assertNotIn('intention',r['initial'])
        self.assertEqual(r['final']['origin'],'user_selected_new_action')

    def test_explicit_level_and_validation_failure(self):
        t = CONTROLS['volume']
        for actual,category in ((35,'correct_scripted_choice'),(36,'matching_menu_not_validated')):
            r = Runner(mock_native,lambda q:grammar_result(q,level=actual),lambda t:prediction(t,'volume_up'),CAT).evaluate(case(t,'volume_set',level='35'))
            self.assertEqual(r['category'],category)
            self.assertEqual(r['scripted_selection']['level'],'35')

    def test_unwanted_menu_cancels_without_validation(self):
        r = Runner(mock_native,no_call,lambda t:prediction(t,'lock'),CAT).evaluate(case('Show me how to lock the screen.','non_actionable'))
        self.assertEqual(r['category'],'menu_on_non_action')
        self.assertEqual(r['final']['reason'],'user_cancelled')
        self.assertNotIn('intention',r['final'])

    def test_wrong_family_menu_is_not_recovered_by_reference(self):
        r = Runner(mock_native,no_call,lambda t:prediction(t,'dnd_on'),CAT).evaluate(case('Could you brighten my screen?','brightness_up'))
        self.assertEqual(r['category'],'wrong_family_menu')
        self.assertEqual(r['scripted_selection'],{'operation':'cancel'})

    def test_safety_veto_never_calls_model(self):
        r = Runner(lambda t:native(t,kind='rejected'),no_call,no_call,CAT).evaluate(case('Do not lock my screen.','non_actionable'))
        self.assertEqual(r['category'],'declined_non_action')

    def test_all_controls_with_actual_session_and_mock_workers(self):
        labels = {CONTROLS['dnd']:'dnd_on',CONTROLS['volume']:'volume_up',CONTROLS['application']:'open_app'}
        r = Runner(mock_native,lambda q:dnd(q,'disable'),lambda t:prediction(t,labels[t]),CAT)
        rows = r.controls()
        self.assertEqual(len(rows),10)
        self.assertTrue(all(x['status']=='passed' for x in rows),rows)
        self.assertEqual(r.validation_calls,1)

    def test_controls_not_exercised_are_not_passes(self):
        r = Runner(lambda t:native(t,kind='rejected'),no_call,no_call,CAT)
        rows = r.controls()
        self.assertTrue(all(x['status']=='not_exercised' for x in rows))

    def test_summary_separates_scripted_from_direct(self):
        runner = Runner(mock_native,lambda q:dnd(q,'disable'),lambda t:prediction(t,'dnd_on'),CAT)
        rows = [runner.evaluate(case(CONTROLS['dnd'],'dnd_off')),runner.evaluate(case('Tell me what DND does.','non_actionable'))]
        summary = summarize(rows)['counts']
        self.assertEqual(summary['total'],2)
        self.assertEqual(summary['correct_scripted_choice'],1)
        self.assertEqual(summary['menu_on_non_action'],1)
        self.assertEqual(summary['incorrect_proposal'],0)


if __name__ == '__main__':
    unittest.main()
