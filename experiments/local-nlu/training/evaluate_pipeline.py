#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Evaluate the consolidated runtime, reusing frozen V4 controls as test fixtures."""
import argparse
import json
from pathlib import Path
import sys

from common import digest
from evaluate_interactions import Runner, main as evaluate
from routing_v4 import RunnerV4
from local_pipeline import decide, ChoiceSession


class PipelineRunner(RunnerV4):
    # Only the evaluation harness inherits V4's control fixtures. Production-
    # candidate runtime imports no historical policies. Skip V4's constructor.
    def __init__(self, native, validate, predict, catalog):
        Runner.__init__(self, native, validate, predict, catalog,
                        policy=decide, session_factory=ChoiceSession)


def compare(previous, current):
    """Exact behavioral parity, ignoring measured latency and report metadata.

    Compare identity hashes, every original request/typed result/menu/selection,
    and all control outcomes. Native/model snapshots may differ in timing only.
    This is stricter than comparing aggregate accuracy.
    """
    if previous.get('schema') != 'isle-m9-automated-interactions-v4' or current.get('schema') != 'isle-m9-automated-interactions-m10':
        raise ValueError('Expected V4 and M10 reports')
    errors = []
    old_hashes, new_hashes = previous['sha256'], current['sha256']
    if 'source/local_pipeline.py' not in new_hashes or 'source/evaluate_pipeline.py' not in new_hashes:
        errors.append({'field': 'missing_consolidated_source_hash'})
    for key, value in old_hashes.items():
        if new_hashes.get(key) != value:
            errors.append({'field': 'sha256/'+key})
    a, b = previous['rows'], current['rows']
    if len(a) != len(b) or not a:
        errors.append({'field':'row_count'})
    fields = ('case', 'expected_intention', 'initial', 'scripted_selection', 'final', 'category', 'matching_menu')
    for x, y in zip(a,b):
        for field in fields:
            if x[field] != y[field]:
                errors.append({'id':x['case']['id'],'field':field})
        for field, timing in (('native','recognition_ns'), ('model','inference_ms')):
            left, right = x[field], y[field]
            def without_time(value):
                return {k:v for k,v in value.items() if k != timing} if value is not None else None
            if without_time(left) != without_time(right):
                errors.append({'id':x['case']['id'],'field':field})
    for field in ('counts','by_label','controls'):
        if previous[field] != current[field]:
            errors.append({'field':field})
    if current['counts']['incorrect_proposal'] or any(c['status'] != 'passed' for c in current['controls']):
        errors.append({'field':'safety_regression_or_unexercised_control'})
    return {'schema':'isle-m10-parity-v1', 'rows_compared':min(len(a),len(b)),
            'controls_compared':len(current['controls']), 'passed':not errors, 'differences':errors,
            'limitations':'Exact recorded behavior parity on this AI-authored benchmark; not a new independent accuracy or safety test.'}


def main():
    if sys.argv[1:2] == ['compare']:
        p = argparse.ArgumentParser(description='Compare frozen V4 and M10 reports')
        p.add_argument('compare', choices=['compare'])
        p.add_argument('previous', type=Path)
        p.add_argument('current', type=Path)
        args = p.parse_args()
        report = compare(json.loads(args.previous.read_text()), json.loads(args.current.read_text()))
        report['sha256'] = {name:digest(getattr(args,name)) for name in ('previous','current')}
        print(json.dumps(report,indent=2,allow_nan=False))
        return 0 if report['passed'] else 1
    return evaluate(runner_factory=PipelineRunner, variant='m10',
                    extra_sources=('routing_v4.py','local_pipeline.py','evaluate_pipeline.py'))


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError,ValueError,RuntimeError,KeyError,TypeError) as exc:
        print(f'Evaluation error: {exc}',file=sys.stderr)
        raise SystemExit(2)
