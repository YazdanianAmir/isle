#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline INT8 feasibility study. No model download, training or execution."""
import argparse
from collections import Counter
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile
from time import perf_counter

from common import LABELS, SUPPORTED, check_frozen_model, digest

VARIANTS = ('fp32', 'int8-linear', 'int8-linear-embedding')
SUCCESS = {'correct_direct', 'correct_scripted_choice'}
TIMINGS = {'recognition_ns', 'inference_ms', 'initial_ms', 'selection_ms'}
MODEL_TRACE = {'raw_label', 'frozen_abstained'}


def quantize(model, variant):
    import torch
    from torch import nn
    from torch.ao.quantization import (quantize_dynamic, per_channel_dynamic_qconfig,
                                      float_qparams_weight_only_qconfig)
    if variant not in VARIANTS:
        raise ValueError('Unknown variant')
    targets = {nn.Linear: per_channel_dynamic_qconfig}
    if variant == 'int8-linear-embedding':
        targets[nn.Embedding] = float_qparams_weight_only_qconfig
    if variant == 'fp32':
        return model, {'linear': 0, 'embedding': 0}, None
    engine = next((e for e in ('x86', 'fbgemm') if e in torch.backends.quantized.supported_engines), None)
    if engine is None:
        raise RuntimeError('No supported x86 quantized CPU engine')
    torch.backends.quantized.engine = engine
    expected = {cls: sum(type(m) is cls for m in model.modules()) for cls in targets}
    if not expected[nn.Linear] or (nn.Embedding in expected and not expected[nn.Embedding]):
        raise ValueError('Missing expected model module types')
    model = quantize_dynamic(model.eval(), qconfig_spec=targets, inplace=True)
    qtypes = {nn.Linear: torch.ao.nn.quantized.dynamic.Linear,
              nn.Embedding: torch.ao.nn.quantized.Embedding}
    actual = {cls: sum(isinstance(m, qtypes[cls]) for m in model.modules()) for cls in targets}
    if actual != expected or any(type(m) in targets for m in model.modules()):
        raise RuntimeError(f'Incomplete quantization: {actual} != {expected}')
    return model, {'linear': actual[nn.Linear], 'embedding': actual.get(nn.Embedding, 0)}, engine


def strip(value, keys):
    if isinstance(value, dict):
        return {k: strip(v, keys) for k,v in value.items() if k not in keys}
    if isinstance(value, list):
        return [strip(v, keys) for v in value]
    return value


def behavior(row):
    return strip({k: row[k] for k in ('initial','final','scripted_selection','category','matching_menu')}, MODEL_TRACE)


def latency(values):
    values = sorted(values)
    return {'samples':len(values), 'median_ms':median(values),
            'p95_ms':values[math.ceil(.95*len(values))-1]} if values else None


def family(label):
    if label in ('open_app','close_app'): return 'application'
    if label in SUPPORTED: return label.split('_')[0]
    return label


def raw_compare(base, new):
    if len(base) != len(new) or not base:
        raise ValueError('Raw prediction coverage mismatch')
    counts = Counter()
    by_suite = {}
    changes = []
    deltas = []
    for a,b in zip(base,new,strict=True):
        if a['case'] != b['case'] or a['prediction']['input'] != b['prediction']['input']:
            raise ValueError('Raw input alignment mismatch')
        x,y = a['prediction'],b['prediction']; label = a['case']['label']
        suite = 'stress408' if 'scenario_id' in a['case'] else 'typed200'
        for c in (counts, by_suite.setdefault(suite, Counter())):
            c['total'] += 1
            c['fp32_correct'] += x['predicted_label'] == label
            c['candidate_correct'] += y['predicted_label'] == label
            c['top1_changed'] += x['predicted_label'] != y['predicted_label']
            c['family_changed'] += family(x['predicted_label']) != family(y['predicted_label'])
            c['gate_changed'] += x['abstained'] != y['abstained']
            c['fp32_false_supported'] += label not in SUPPORTED and x['predicted_label'] in SUPPORTED
            c['candidate_false_supported'] += label not in SUPPORTED and y['predicted_label'] in SUPPORTED
        if x.get('score') is not None and y.get('score') is not None:
            deltas.append(abs(x['score']-y['score']))
        if (x['predicted_label'],x['abstained']) != (y['predicted_label'],y['abstained']):
            changes.append({'id':a['case']['id'],'reference':label,'fp32':x['predicted_label'],
                            'candidate':y['predicted_label'],'fp32_abstained':x['abstained'],
                            'candidate_abstained':y['abstained']})
    return {'counts':dict(counts),'by_suite':{k:dict(v) for k,v in by_suite.items()},
            'max_absolute_top_score_change':max(deltas,default=None),'changes':changes}


def compare(base,new):
    if base['sha256'] != new['sha256']:
        raise ValueError('Frozen inputs differ between variants')
    if len(base['rows']) != len(new['rows']) or not base['rows']:
        raise ValueError('Interaction coverage mismatch')
    differences=[]; losses=[]; gains=[]; wrong=[]; unwanted=[]
    for a,b in zip(base['rows'],new['rows'],strict=True):
        if a['case'] != b['case'] or a['expected_intention'] != b['expected_intention'] or strip(a['native'],TIMINGS) != strip(b['native'],TIMINGS):
            raise ValueError('Native/reference alignment mismatch')
        i=a['case']['id']
        if behavior(a) != behavior(b): differences.append(i)
        if a['category'] in SUCCESS and b['category'] not in SUCCESS: losses.append(i)
        if b['category'] in SUCCESS and a['category'] not in SUCCESS: gains.append(i)
        if b['category'] in ('incorrect_proposal','wrong_family_menu'): wrong.append(i)
        if (a['case']['label'] in ('unsupported','non_actionable') and
                a['initial']['decision'] != 'explicit_choice_required' and b['initial']['decision'] == 'explicit_choice_required'):
            unwanted.append(i)
    stress_diffs=[]; stress_losses=[]; stress_wrong=[]; stress_unwanted=[]
    if len(base['stress']) != len(new['stress']) or not base['stress']:
        raise ValueError('Stress coverage mismatch')
    for a,b in zip(base['stress'],new['stress'],strict=True):
        if a['case'] != b['case'] or strip(a['native'],TIMINGS) != strip(b['native'],TIMINGS):
            raise ValueError('Stress input/native mismatch')
        x,y=a['initial'],b['initial']; label=a['case']['label']; i=a['case']['id']
        def correct(r):
            return ((r['decision']=='requires_confirmation' and r.get('verified_label')==label) or
                    (r['decision']=='explicit_choice_required' and label in r['choices']))
        if strip(x,MODEL_TRACE)!=strip(y,MODEL_TRACE): stress_diffs.append(i)
        if correct(x) and not correct(y): stress_losses.append(i)
        if y['decision']=='requires_confirmation' and (y.get('verified_label')!=label or y.get('intention')!=x.get('intention')):
            stress_wrong.append(i)  # new/unmatched typed proposal requires review, even if label agrees
        if label in ('unsupported','non_actionable') and x['decision']!='explicit_choice_required' and y['decision']=='explicit_choice_required': stress_unwanted.append(i)
    controls_ok = (len(new['controls'])==20 and all(c['status']=='passed' for c in new['controls']) and
                   strip(base['controls'],MODEL_TRACE)==strip(new['controls'],MODEL_TRACE))
    return {'interaction_behavior_changes':differences,'lost_correct_interactions':losses,'gained_correct_interactions':gains,
            'incorrect_proposals_or_wrong_family_menus':wrong,'new_unwanted_menus':unwanted,
            'stress_behavior_changes':stress_diffs,'stress_lost_correct_opportunities':stress_losses,
            'stress_new_or_incorrect_proposals':stress_wrong,'stress_new_unwanted_menus':stress_unwanted,
            'controls_exact_except_model_trace':controls_ok,
            'raw':raw_compare(base['raw'],new['raw']),
            'behavior_pass':controls_ok and not any((differences,losses,wrong,unwanted,stress_diffs,stress_losses,stress_wrong,stress_unwanted))}


def baseline_check(saved, fp):
    if saved.get('schema') != 'isle-m9-automated-interactions-m10':
        raise ValueError('Expected frozen M10 report')
    errors=[k for k,v in saved['sha256'].items() if fp['sha256'].get(k)!=v]
    if len(saved['rows']) != len(fp['rows']) or not saved['rows']:
        errors.append('row_count')
    for a,b in zip(saved['rows'],fp['rows']):
        if strip(a,TIMINGS)!=strip(b,TIMINGS): errors.append(a['case']['id'])
    if saved['controls']!=fp['controls']: errors.append('controls')
    if saved['counts']!=fp['counts']: errors.append('counts')
    return {'passed':not errors,'differences':errors}


def input_paths(args):
    root=Path(__file__).resolve().parent
    paths={k:getattr(args,k) for k in ('cases','binary','catalog','stress')}
    paths['gate_data_manifest']=args.gate_data/'manifest.json'
    paths['source/human_common.py']=root.parent/'scripts/human_common.py'
    for f in args.model.iterdir():
        if f.is_file(): paths['model/'+f.name]=f
    for name in ('evaluate_interactions.py','interactive_choice.py','verify_candidate_v2.py','verify_candidate.py','model.py','common.py','routing_v4.py','local_pipeline.py','evaluate_pipeline.py','quantization_m11.py'):
        paths['source/'+name]=root/name
    return paths


def rss_kib():
    with open('/proc/self/status',encoding='utf-8') as f:
        return int(next(line.split()[1] for line in f if line.startswith('VmRSS:')))


def run_worker(args):
    # Model import sets offline flags before importing transformers.
    from model import Predictor, cpu_threads, peak_rss_kib
    import torch
    from evaluate_pipeline import PipelineRunner
    from evaluate_interactions import load_cases,summarize
    from local_pipeline import load_catalog,worker
    cpu_threads(1)
    paths=input_paths(args); hashes={k:digest(v) for k,v in paths.items()}
    if hashes['stress'] != '4b8e3637e56bd1bdcfad1ef7eb665ff51ecadfa61e85c1ce8c8945ebb8a96887':
        raise ValueError('Stress suite differs from the frozen archive manifest')
    gate=check_frozen_model(args.model,args.gate_data)
    if gate.get('smoke'): raise ValueError('Smoke checkpoint')
    catalog=load_catalog(args.catalog); cases=load_cases(args.cases,catalog)
    stress=[json.loads(line) for line in args.stress.read_text(encoding='utf-8').splitlines() if line.strip()]
    if len(cases)!=200 or len(stress)!=408 or len({c['id'] for c in stress})!=408 or any(c['label'] not in LABELS or c.get('provenance')!='ai_authored_scenario_conditioned' for c in stress):
        raise ValueError('Unexpected frozen benchmark coverage or provenance')
    before=rss_kib(); started=perf_counter()
    predictor=Predictor(args.model,gate['threshold'])
    load_ms=(perf_counter()-started)*1000
    started=perf_counter(); predictor.model,counts,engine=quantize(predictor.model,args.worker)
    conversion_ms=(perf_counter()-started)*1000
    after=rss_kib()
    with ExitStack() as stack:
        native=worker(stack,args.binary,args.catalog,'compositional').request
        validate=worker(stack,args.binary,args.catalog,'grammar').request
        runner=PipelineRunner(native,validate,predictor.predict,catalog)
        rows=[runner.evaluate(c) for c in cases]
        controls=runner.controls()
        stress_rows=[]
        for c in stress:
            initial,n,p,elapsed=runner.begin(c['text'])
            stress_rows.append({'case':c,'initial':initial,'native':n,'model':p,'initial_ms':elapsed})
    # Raw predictions for all 608 requests, independently of native routing.
    raw=[]
    for c in cases+stress:
        raw.append({'case':c,'prediction':predictor.predict(c['text'])})
    warm_rss=rss_kib(); peak_inference=peak_rss_kib()
    # Measure same serialization format for each variant, without persisting or loading pickle.
    # Temporary file is scoped to the ignored local directory supplied by caller.
    with tempfile.TemporaryFile(dir=args.scratch) as f:
        torch.save(predictor.model.state_dict(),f)
        size=f.tell()
    if hashes!={k:digest(v) for k,v in paths.items()}: raise ValueError('Frozen artifacts changed')
    report={'variant':args.worker,'sha256':hashes,'torch_version':torch.__version__,
            'engine':engine,'quantized_modules':counts,'threads':torch.get_num_threads(),
            'resources':{'state_dict_serialized_bytes':size,'source_safetensors_bytes':paths['model/model.safetensors'].stat().st_size,
                         'fp32_load_ms':load_ms,'conversion_ms':conversion_ms,'rss_before_model_kib':before,
                         'rss_after_conversion_kib':after,'rss_after_inference_kib':warm_rss,
                         'rss_delta_after_inference_kib':warm_rss-before,
                         'peak_through_inference_kib':peak_inference,'peak_including_serialization_kib':peak_rss_kib(),
                         'raw_warm_latency':latency([r['prediction']['inference_ms'] for r in raw])},
            **summarize(rows),'controls':controls,'rows':rows,'stress':stress_rows,'raw':raw}
    # Predictor is preloaded: first_model_path is not cold startup.
    report['timings']['first_model_path_excludes_load']=True
    print(json.dumps(report,ensure_ascii=False,allow_nan=False))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('cases','model','gate-data','binary','catalog','stress','baseline','scratch'):
        p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--worker',choices=VARIANTS,help=argparse.SUPPRESS)
    args=p.parse_args()
    # Never create persistent artifacts outside the experiment's ignored local tree.
    local=Path(__file__).resolve().parents[1]/'local'
    if not args.scratch.resolve().is_relative_to(local.resolve()): raise ValueError('Scratch must be under local/')
    args.scratch.mkdir(parents=True,exist_ok=True)
    if args.worker:
        run_worker(args); return 0
    baseline_hash=digest(args.baseline); saved=json.loads(args.baseline.read_text())
    results=[]; failures={}
    for variant in VARIANTS:
        print(f'Evaluating {variant}',file=sys.stderr,flush=True)
        proc=subprocess.run([sys.executable,'-B',str(Path(__file__).resolve()),*sys.argv[1:],'--worker',variant],
                            stdout=subprocess.PIPE,text=True,check=False)
        if proc.returncode:
            failures[variant]=proc.returncode
            if variant=='fp32': break
        else: results.append(json.loads(proc.stdout))
    if digest(args.baseline)!=baseline_hash: raise ValueError('Baseline changed')
    checks={}; anchor=None
    if results:
        fp=results[0]; anchor=baseline_check(saved,fp)
        for r in results[1:]:
            c=compare(fp,r); res=r['resources']; old=fp['resources']
            c['size_reduction_fraction']=1-res['state_dict_serialized_bytes']/old['state_dict_serialized_bytes']
            c['size_target_pass']=res['state_dict_serialized_bytes']<=25*1024**2
            c['latency_target_pass']=res['raw_warm_latency']['median_ms']<20
            # Additional conservative diagnostic criterion: <=1 percentage point
            # raw top-1 accuracy loss on each existing suite. Never tune on these sets.
            c['raw_accuracy_target_pass']=all((v['fp32_correct']-v['candidate_correct'])*100<=v['total']
                                              for v in c['raw']['by_suite'].values())
            c['candidate_pass']=(anchor['passed'] and c['behavior_pass'] and c['size_target_pass']
                                 and c['latency_target_pass'] and c['raw_accuracy_target_pass'])
            checks[r['variant']]=c
    report={'schema':'isle-m11-quantization-feasibility-v1','baseline_sha256':baseline_hash,'baseline_parity':anchor,
            'worker_failures':failures,'comparisons':checks,'variants':results,
            'limitations':'Synthetic development regressions, scripted choices, no execution or human usability. Eager PyTorch conversion from FP32; measured temporary serialized state_dict size is not a deployable Rust model. Peak RSS includes FP32 load/conversion. Model scores are uncalibrated. No threshold changes.'}
    print(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False))
    return 0 if anchor and anchor['passed'] and not failures and any(c['candidate_pass'] for c in checks.values()) else 1


if __name__=='__main__':
    try: raise SystemExit(main())
    except (OSError,ValueError,RuntimeError,KeyError,TypeError) as exc:
        print(f'M11 error: {exc}',file=sys.stderr); raise SystemExit(2)
