# SPDX-License-Identifier: GPL-3.0-or-later
"""Consolidation parity tests. Native/model fixtures do not execute actions."""
import ast
import copy
import itertools
from pathlib import Path
import unittest

import local_pipeline as p
from evaluate_pipeline import compare, PipelineRunner
from routing_v4 import decide_v4, ChoiceSessionV4
from test_verify_candidate import native, prediction, grammar_result
from test_interactive_choice import CAT, response, forbidden, fixture as menu_fixture
from test_routing_v4 import app_fixture, fixture, span
from evaluate_interactions import expected_intent


class ConsolidationTests(unittest.TestCase):
    def test_runtime_does_not_import_versioned_policies(self):
        tree = ast.parse(Path(p.__file__).read_text())
        imports = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        imports |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        self.assertFalse(imports & {'verify_candidate','verify_candidate_v2','interactive_choice','routing_v4','evaluate_interactions','evaluate_pipeline'})

    def test_registry_exact(self):
        from verify_candidate import FAMILY
        from interactive_choice import OPTIONS, TITLES, CANONICAL
        self.assertEqual(p.FAMILY,FAMILY)
        self.assertEqual((p.OPTIONS,p.TITLES,p.CANONICAL),(OPTIONS,TITLES,CANONICAL))

    def test_native_wire_boundary(self):
        n=app_fixture(); ctx=p.NativeContext.from_wire(n)
        self.assertEqual(ctx.family,'application')
        self.assertEqual(ctx.native_reason,'unknown_application')
        self.assertEqual(ctx.grammar,{'outcome':'rejected','reason':'unknown_application'})
        with self.assertRaises(ValueError):
            p.NativeContext.from_wire(dict(n,engine='grammar'))

    def test_scope_and_routing_matrix_matches_v4(self):
        t='Set the output volume to 27%.'
        for scope,neg,kind in itertools.product(
            ('command','polite_request','indirect_request','preference','ambiguous','informational_question','quoted_or_reported','hypothetical','compound_request','alternatives',None),
            ('none','unresolved_or_prohibition','setting_name',None),
            ('unsupported','rejected','ambiguous','missing_parameters')):
            with self.subTest(scope=scope,neg=neg,kind=kind):
                n=native(t,scope=scope,negation=neg,kind=kind)
                for name in ('volume_set','brightness_set','unsupported'):
                    calls=[]
                    for policy in (decide_v4,p.decide):
                        trace=[]
                        def get_model(): trace.append('predict'); return prediction(t,name)
                        def validate(q): trace.append(q); return grammar_result(q)
                        row=policy(n,get_model,CAT,validate)
                        calls.append((row,trace))
                    self.assertEqual(*calls)

    def test_recovery_and_malformed_span_parity(self):
        for n in (app_fixture(),app_fixture('Start Unknown App.',target='Unknown App'),
                  app_fixture(neg='unresolved_or_prohibition'),app_fixture(scope='compound_request')):
            for broken in (False,True):
                x=copy.deepcopy(n)
                if broken: x['diagnostics']['analysis']['family_evidence'][0]['span']['end']+=1
                self.assertEqual(p.decide(x,forbidden,CAT,forbidden),decide_v4(x,forbidden,CAT,forbidden))

    def test_native_fast_path_never_consults_model(self):
        t='Set volume to 27%.'
        n=dict(native(t,kind='recognized'),intention=grammar_result(t)['intention'],decision={'status':'automatic_eligible'})
        row=p.decide(n,forbidden,CAT,forbidden)
        self.assertEqual(row,decide_v4(n,forbidden,CAT,forbidden))
        self.assertEqual(row['reason'],'native_fast_path')
        self.assertFalse(row['model_consulted'])

    def test_every_explicit_operation_validates_and_consumes(self):
        for family, options in p.OPTIONS.items():
            for label in options:
                case={'label':label}
                if label.endswith('_set'): case['level']='42.5'
                if label.endswith('_app'): case['desktop_id']='firefox.desktop'
                expected=expected_intent(case,CAT)
                kwargs={k:v for k,v in case.items() if k!='label'}
                results=[]
                for cls in (ChoiceSessionV4,p.ChoiceSession):
                    calls=[]
                    def validate(q): calls.append(q); return response(q,expected)
                    session=cls(CAT,validate)
                    row=session.begin(menu_fixture(options[0]))
                    result=session.select(row['turn'],label,**kwargs)
                    self.assertEqual(result['intention'],expected)
                    self.assertEqual(result['decision'],'requires_confirmation')
                    self.assertIsNone(session.pending)
                    stale=session.select(row['turn'],label,**kwargs)
                    self.assertEqual(stale['reason'],'invalid_or_stale_choice')
                    self.assertEqual(len(calls),1)
                    results.append((row,result,stale,calls))
                self.assertEqual(*results)

    def test_state_is_typed_and_invalidated(self):
        s=p.ChoiceSession(CAT,forbidden)
        a=s.begin(menu_fixture('dnd_on'))
        self.assertIsInstance(s.pending,p.PendingChoice)
        self.assertEqual(s.pending.operations,('dnd_off','dnd_on'))
        b=s.begin(menu_fixture('volume_set'))
        self.assertEqual(s.select(a['turn'],'dnd_off')['reason'],'invalid_or_stale_choice')
        self.assertEqual(s.select(b['turn'],'volume_set',level='50')['reason'],'invalid_or_stale_choice')
        for operation,kwargs in [('volume_set',{'level':'101'}),('volume_set',{'level':'10 then lock'}),('yes',{}),('cancel',{})]:
            row=s.begin(menu_fixture('volume_set'))
            self.assertEqual(s.select(row['turn'],operation,**kwargs)['decision'],'declined')
            self.assertIsNone(s.pending)

    def test_canonical_mismatch_is_not_proposal(self):
        t='Set the output volume to 27%.'
        for level in (28, True):
            row=p.decide(native(t),lambda:prediction(t),CAT,lambda q:grammar_result(q,level=level))
            self.assertEqual(row['decision'],'declined')
            self.assertNotIn('intention',row)
        with self.assertRaises(ValueError):
            p.decide(native(t),lambda:prediction(t),CAT,lambda q:grammar_result('other'))

    def test_no_validation_no_proposal(self):
        t='Set the output volume to 27%.'
        row=p.decide(native(t),lambda:prediction(t),CAT)
        self.assertEqual(row['decision'],'pending_native_validation')
        self.assertNotIn('intention',row)

    def test_evaluator_uses_consolidated_session(self):
        r=PipelineRunner(lambda _:app_fixture(),lambda q:response(q,{'intent':'open_app','application':{'desktop_id':'firefox.desktop','display_name':'Firefox'}}),forbidden,CAT)
        self.assertIsInstance(r.session,p.ChoiceSession)
        self.assertIs(r.policy,p.decide)
        row=r.evaluate({'id':'x','text':'Start the Firefox browser.','label':'open_app','desktop_id':'firefox.desktop'})
        self.assertEqual(row['category'],'correct_scripted_choice')

    def test_parity_report_ignores_timings_but_not_behavior(self):
        row={'case':{'id':'x'},'expected_intention':None,'initial':{'decision':'declined'},'scripted_selection':None,'final':{'decision':'declined'},'category':'declined_non_action','matching_menu':False,'model':None,'native':{'recognition_ns':1}}
        old={'schema':'isle-m9-automated-interactions-v4','sha256':{'binary':'x'},'rows':[row],'counts':{'incorrect_proposal':0},'by_label':{},'controls':[{'name':'control','status':'passed'}]}
        new=copy.deepcopy(old); new.update(schema='isle-m9-automated-interactions-m10'); new['sha256'].update({'source/local_pipeline.py':'y','source/evaluate_pipeline.py':'z'}); new['rows'][0]['native']['recognition_ns']=2
        self.assertTrue(compare(old,new)['passed'])
        new['rows'][0]['final']['decision']='requires_confirmation'
        self.assertFalse(compare(old,new)['passed'])
        new['rows'][0]['final']['decision']='declined'; new['sha256']['binary']='different'
        self.assertFalse(compare(old,new)['passed'])


if __name__ == '__main__':
    unittest.main()
