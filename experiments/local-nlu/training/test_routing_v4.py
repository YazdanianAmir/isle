# SPDX-License-Identifier: GPL-3.0-or-later
"""Routing and selection tests using the real V4 policy and fixture workers."""
import unittest
from routing_v4 import decide_v4, ChoiceSessionV4, runner_v4, RECOVERY
from test_verify_candidate import native, prediction, grammar_result
from test_interactive_choice import CAT, response, forbidden
from verify_candidate_v2 import decide


def span(t, value):
    start = t.index(value)
    return {'text': value, 'start':len(t[:start].encode()), 'end':len(t[:start+len(value)].encode())}


def fixture(t, *, family='volume', kind='unsupported', scope='command', neg='none', op='unknown', reason='unsupported_operation', slot=None, grammar=None, word='volume', stage='resolution', conflicts=None):
    n=native(t,family=family,kind=kind,scope=scope,negation=neg,operation=op,reason=reason,parameter=slot,conflicts=conflicts)
    n['diagnostics'].update(compositional=True,stage=stage,grammar_outcome=grammar or {'outcome':'unsupported'})
    a=n['diagnostics']['analysis']; a['family_evidence']=[{'value':family,'span':span(t,word)}]; a['operation_evidence']=[]
    if kind=='rejected': n['reason']=reason
    return n


def app_fixture(t='Start the Firefox browser.', *, target='Firefox browser', **kw):
    return fixture(t, family='application', kind='rejected', op='open', reason='unknown_application',
                   slot={'parameter':'application','relation':'object','specified':True,'span':span(t,target)},
                   grammar={'outcome':'rejected','reason':'unknown_application'},word=target,stage='validation',**kw)


class RoutingTests(unittest.TestCase):
    def run_route(self,n):
        return ChoiceSessionV4(CAT,forbidden).begin(decide_v4(n,forbidden,CAT,forbidden))

    def test_application_resolution_is_explicit_only(self):
        n=app_fixture(); row=self.run_route(n)
        self.assertEqual(row['decision'],'explicit_choice_required')
        self.assertEqual(row['choices'],('open_app','close_app')); self.assertNotIn('intention',row)
        self.assertFalse(row['model_consulted'])
        s=ChoiceSessionV4(CAT,lambda q:response(q,{'intent':'open_app','application':{'desktop_id':'firefox.desktop','display_name':'Firefox'}}))
        m=s.begin(decide_v4(n,forbidden,CAT,forbidden))
        self.assertEqual(s.select(m['turn'],'open_app',desktop_id='firefox.desktop')['verified_label'],'open_app')

    def test_unknown_and_duplicate_identity_not_recovered(self):
        n=app_fixture('Start Unknown App.',target='Unknown App')
        self.assertEqual(self.run_route(n)['decision'],'declined')
        n=app_fixture()
        self.assertEqual(decide_v4(n,forbidden,CAT+[dict(CAT[0],desktop_id='duplicate.desktop')],forbidden)['decision'],'declined')

    def test_hard_vetoes_and_clauses_stay_blocked(self):
        for kw in ({'neg':'unresolved_or_prohibition'},{'scope':'informational_question'},{'scope':'hypothetical'}, {'scope':'quoted_or_reported'}, {'scope':'compound_request'},{'conflicts':['family']}):
            with self.subTest(kw=kw):
                self.assertNotIn(self.run_route(app_fixture(**kw))['decision'],('requires_confirmation','explicit_choice_required'))
        for text in ('Start the Firefox browser and lock the screen.','Start the Firefox browser; lock the screen.','Start the Firefox browser or lock the screen.'):
            self.assertEqual(self.run_route(app_fixture(text))['decision'],'declined')

    def test_malformed_span_fails_closed(self):
        n=app_fixture(); n['diagnostics']['analysis']['parameter']['span']['end']+=1
        self.assertEqual(self.run_route(n)['decision'],'declined')

    def test_screenshot_ui_not_file(self):
        for name,expected in [('screenshot interface','explicit_choice_required'),('screenshot','declined')]:
            t='Launch the '+name+'.'
            n=fixture(t,family='screenshot',kind='rejected',op='open',reason='unknown_application',word=name,stage='validation',grammar={'outcome':'rejected','reason':'unknown_application'})
            self.assertEqual(self.run_route(n)['decision'],expected)

    def test_unsupported_operation_requires_new_choice(self):
        row=self.run_route(fixture('Bring the volume to 63%.'))
        self.assertEqual(row['choices'],('volume_up','volume_down','volume_set'))
        self.assertNotIn('intention',row)

    def test_relative_and_range_errors_never_recovered(self):
        for reason,kind,slot in [('custom_relative_amount_unsupported','unsupported',{'relation':'relative_amount'}),('unspecified_amount_relation','unsupported',{'relation':'unspecified_amount'}),('level_out_of_range','rejected',{'relation':'absolute_target'})]:
            n=fixture('Increase volume by 110%.',reason=reason,kind=kind,slot=slot)
            self.assertEqual(self.run_route(n)['decision'],'declined')

    def test_missing_parameter_menu_is_narrow(self):
        t='Set volume to some percentage.'
        n=fixture(t,kind='missing_parameters',reason='missing_parameter',op='set_level',slot={'parameter':'level','relation':'absolute_target','specified':False,'span':span(t,'some percentage')})
        n['parameter']='level'
        m=self.run_route(n)
        self.assertEqual(m['choices'],('volume_set',))
        s=ChoiceSessionV4(CAT,forbidden)
        m=s.begin(decide_v4(n,forbidden,CAT,forbidden))
        self.assertEqual(s.select(m['turn'],'volume_up')['reason'],'invalid_or_stale_choice')

    def test_invalid_absolute_level_is_replaced_explicitly(self):
        t='Set volume to a particular level.'
        n=fixture(t,kind='rejected',reason='invalid_level',op='set_level',stage='validation',slot={'parameter':'level','relation':'absolute_target','specified':True,'span':span(t,'a particular level')})
        s=ChoiceSessionV4(CAT,lambda q:grammar_result(q,level=35))
        m=s.begin(decide_v4(n,forbidden,CAT,forbidden))
        self.assertEqual(m['choices'],('volume_set',))
        self.assertEqual(s.select(m['turn'],'volume_set',level='35')['intention']['adjustment']['level'],35)

    def test_preserve_v2_direct_proof(self):
        t='Set the system volume to 27%.'
        n=fixture(t,reason='unbound_operation',op='set_level')
        n['diagnostics']['analysis']['operation_evidence']=[{'value':'set_level','span':span(t,'Set')}]
        row=decide_v4(n,lambda:prediction(t),CAT,grammar_result)
        self.assertEqual(row,decide(n,lambda:prediction(t),CAT,grammar_result))
        self.assertEqual(row['decision'],'requires_confirmation')

    def test_unbound_level_narrow_after_model_no_candidate(self):
        t='Set volume to my preferred level.'
        n=fixture(t,reason='unbound_operation',op='set_level')
        n['diagnostics']['analysis']['operation_evidence']=[{'value':'set_level','span':span(t,'Set')}]
        row=decide_v4(n,lambda:prediction(t,'missing_parameters'),CAT,forbidden)
        m=ChoiceSessionV4(CAT,forbidden).begin(row)
        self.assertEqual(m['choices'],('volume_set',)); self.assertTrue(m['model_consulted'])

    def test_unsupported_target_not_recast_as_output_volume(self):
        t='Set microphone input level to 40 percent.'
        n=native(t,family='unknown',operation='set_level')
        row=decide_v4(n,lambda:prediction(t,'volume_set'),CAT,forbidden)
        self.assertEqual(row['reason'],'v4_unsupported_target')
        self.assertEqual(row['decision'],'declined')

    def test_session_rejects_malformed_menu_and_stale(self):
        s=ChoiceSessionV4(CAT,forbidden)
        n=app_fixture(); m=s.begin(decide_v4(n,forbidden,CAT,forbidden))
        with self.assertRaises(ValueError):
            s.begin(dict(m,decision='clarification',choices=('lock',)))
        self.assertEqual(s.select(m['turn'],'open_app',desktop_id='firefox.desktop')['reason'],'invalid_or_stale_choice')

    def test_automated_runner_policy_does_not_read_reference(self):
        t='Start the Firefox browser.'
        r=runner_v4(lambda _:app_fixture(),lambda q:response(q,{'intent':'open_app','application':{'desktop_id':'firefox.desktop','display_name':'Firefox'}}),forbidden,CAT)
        x=r.evaluate({'id':'x','text':t,'label':'open_app','desktop_id':'firefox.desktop'})
        self.assertEqual(x['category'],'correct_scripted_choice'); self.assertIsNone(x['model'])

if __name__=='__main__': unittest.main()
