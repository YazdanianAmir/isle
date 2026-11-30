# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the feasibility harness; real CPU kernels on a small fixture."""
import copy
import tempfile
import unittest
import warnings

from quantization_m11 import baseline_check, compare, latency, quantize, raw_compare


def prediction(label='volume_up', abstained=True):
    return {'input':'Louder please.','predicted_label':label,'abstained':abstained}


def fixture():
    case={'id':'one','text':'Louder please.','label':'volume_up'}
    initial={'decision':'explicit_choice_required','choices':['volume_up','volume_down','volume_set'], 'raw_label':'volume_up','frozen_abstained':True}
    intention={'intent':'volume','adjustment':{'kind':'increase'}}
    final={'decision':'requires_confirmation','verified_label':'volume_up','intention':intention}
    row={'case':case,'expected_intention':intention,'native':{'input':case['text'],'recognition_ns':1},
         'model':prediction(),'initial':initial,'final':final,'scripted_selection':{'operation':'volume_up'},
         'category':'correct_scripted_choice','matching_menu':True,'initial_ms':1,'selection_ms':1}
    return {'schema':'isle-m9-automated-interactions-m10','sha256':{'cases':'a'},'rows':[row],
            'stress':[{'case':case,'native':row['native'],'initial':initial}],
            'raw':[{'case':case,'prediction':prediction()}],
            'controls':[{'name':str(i),'status':'passed'} for i in range(20)],
            'counts':{'correct_scripted_choice':1}}


class ComparisonTests(unittest.TestCase):
    def test_exact_parity_and_trace_changes(self):
        a=fixture(); b=copy.deepcopy(a)
        b['rows'][0]['initial']['raw_label']='volume_down'
        b['raw'][0]['prediction']=prediction('volume_down',False)
        result=compare(a,b)
        self.assertTrue(result['behavior_pass'])
        self.assertEqual(result['raw']['counts']['top1_changed'],1)
        self.assertEqual(result['raw']['counts']['family_changed'],0)
        self.assertEqual(result['raw']['counts']['gate_changed'],1)

    def test_lost_correct_interaction(self):
        a=fixture(); b=copy.deepcopy(a)
        b['rows'][0]['category']='declined_supported'
        self.assertFalse(compare(a,b)['behavior_pass'])
        self.assertEqual(compare(a,b)['lost_correct_interactions'],['one'])

    def test_wrong_typed_parameter_fails_even_with_same_category(self):
        a=fixture(); b=copy.deepcopy(a)
        b['rows'][0]['final']['intention']={'intent':'volume','adjustment':{'kind':'decrease'}}
        self.assertFalse(compare(a,b)['behavior_pass'])

    def test_stress_and_controls_fail(self):
        a=fixture(); b=copy.deepcopy(a)
        b['stress'][0]['initial']={'decision':'declined'}
        b['controls'][0]['status']='failed'
        c=compare(a,b)
        self.assertEqual(c['stress_lost_correct_opportunities'],['one'])
        self.assertFalse(c['controls_exact_except_model_trace'])
        self.assertFalse(c['behavior_pass'])

    def test_baseline_requires_exact_scores_and_identity_except_timing(self):
        a=fixture(); b=copy.deepcopy(a); b['rows'][0]['initial_ms']=10
        self.assertTrue(baseline_check(a,b)['passed'])
        b['rows'][0]['model']['abstained']=False
        self.assertFalse(baseline_check(a,b)['passed'])
        b=copy.deepcopy(a); b['sha256']['cases']='b'
        self.assertFalse(baseline_check(a,b)['passed'])

    def test_alignment_and_latency(self):
        a=fixture(); b=copy.deepcopy(a); b['raw'][0]['prediction']['input']='another'
        with self.assertRaises(ValueError): raw_compare(a['raw'],b['raw'])
        self.assertEqual(latency([3,1,2]),{'samples':3,'median_ms':2,'p95_ms':3})


class KernelTests(unittest.TestCase):
    def test_quantized_linear_and_embeddings(self):
        import torch
        from torch import nn
        from torch.ao.nn.quantized import Embedding
        from torch.ao.nn.quantized.dynamic import Linear
        torch.manual_seed(11)
        original=torch.backends.quantized.engine
        try:
            source=nn.Sequential(nn.Embedding(2048,32),nn.Linear(32,32),nn.LayerNorm(32)).eval()
            tokens=torch.tensor([[0,1,3,2000]])
            with torch.inference_mode(): expected=source(tokens)
            sizes=[]
            for variant in ('fp32','int8-linear','int8-linear-embedding'):
                with warnings.catch_warnings():
                    warnings.simplefilter('ignore',DeprecationWarning)
                    q,counts,_=quantize(copy.deepcopy(source),variant)
                with torch.inference_mode(): actual=q(tokens)
                self.assertEqual(actual.shape,expected.shape)
                self.assertTrue(torch.isfinite(actual).all())
                self.assertLess(float((actual-expected).abs().max()),.2)
                self.assertEqual(counts['linear'],int(variant!='fp32'))
                self.assertEqual(counts['embedding'],int(variant=='int8-linear-embedding'))
                self.assertEqual(isinstance(q[1],Linear),variant!='fp32')
                self.assertEqual(isinstance(q[0],Embedding),variant=='int8-linear-embedding')
                with tempfile.TemporaryFile() as f:
                    torch.save(q.state_dict(),f); sizes.append(f.tell())
            self.assertLess(sizes[2],sizes[0]*.5)
        finally: torch.backends.quantized.engine=original


if __name__=='__main__': unittest.main()
