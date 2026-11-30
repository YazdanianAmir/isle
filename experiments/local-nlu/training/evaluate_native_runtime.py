#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""M13.3: single-process live FP32 then frozen Q8_0 runtime parity."""
import argparse
import json
from pathlib import Path
import sys
from time import perf_counter

from common import ROOT, digest, read_json
from native_fp32_reference import M11_SHA256, output_path, require_hashes
from evaluate_native_fp32 import REFERENCE_SHA256
from evaluate_native_quantization import NATIVE_SHA, reference_anchor, inspect_row, compare_variant
from evaluate_native_policy_choice import compare
from evaluate_native_policy_routing import NativeRoutingSession, dependency_audit, forbidden
from evaluate_pipeline import PipelineRunner
from evaluate_interactions import load_cases, summarize
from local_pipeline import JsonProcess, load_catalog
from quantization_m11 import input_paths, latency

M13_2_SHA = '8c6f2bee31b5d8070c3b31310995a7ca6df21350bde7d6257dcd427bcfb53714'
SIMD_SHA = '6e88e45862396a9bb669e79f39e88fec8fea455254d242d282df87bae0c173d9'
Q8_SHA = 'dcc483af4926928be1bd1f4e5e90a57d22cafb8ded98a2e713441fa289b103a1'

# Audited API-only edits and the integrated runtime source.
BRIDGE_SHA256 = {'native-fp32/src/main.rs': '7e5c57f9fb00b431907fc8ee69ed9a230a6c2229f39478a90b1a0a53c1e8ea8a',
 'native-fp32/src/bin/isle-nlu-quant.rs': '6544b6d4250bba23651c243cdbaeacb7b1afd7bb7e278d52955fa94215f6e49e',
 'native-fp32/src/lib.rs': 'dea8ab6fc18e1c6f23c2a03f34b749a426cbe6de3c691321381a1965fbbc6d3d',
 'native-policy/src/main.rs': 'f99549075b95eef18f60dcd7d34341a42acfb19fbad4d0601da8643dfa4d33a0',
 'native-policy/src/lib.rs': '798710e1902f7e67c12f32bd986a2f242b6c2a79e18963d38c8ff7b3837b88c3',
 'native-runtime/Cargo.toml': '3d21419370cc1197aabf12ed6398048a9949aba55f3d1b1be82bf60a5455e837',
 'native-runtime/src/main.rs': '5ffdf2ec229126cd9ed5fd152eba7cf52408ab734b5523b51868b33fb4f95efe'}

class RuntimeSession(NativeRoutingSession):
    """The only live transport: text and explicit selection, never model or native evidence."""
    def __init__(self, process, count_validation):
        super().__init__(process, count_validation)
        self.model_calls = 0

    def route(self, *_args):
        raise ValueError('External routing handshake forbidden in integrated runtime')

    def begin_text(self, text):
        result = self.process.request({'command': 'begin', 'text': text})
        if set(result) != {'row', 'pending', 'turn', 'validation_calls', 'native', 'model'}:
            raise ValueError('Unexpected integrated response')
        native, model = result['native'], result['model']
        if not isinstance(native, dict) or native.get('input') != text or native.get('engine') != 'compositional':
            raise ValueError('Native input/engine mismatch')
        row = self._accept({k: v for k, v in result.items() if k not in ('native', 'model')}, True)
        consulted = model is not None
        if (row.get('input') != text or row.get('model_consulted') is not consulted
                or (consulted and (not isinstance(model, dict) or model.get('input') != text))):
            raise ValueError('Model invocation or input mismatch')
        self.model_calls += int(consulted)
        return row, native, model

    def assert_counters(self, stats):
        expected = {'turn': self.turn, 'pending': self.pending is not None,
                    'model_calls': self.model_calls, 'validation_calls': self.validations}
        if stats['policy'] != expected:
            raise ValueError('Integrated policy counters mismatch')


class RuntimeRunner(PipelineRunner):
    """Inherit only scoring/control fixtures. Never instantiate Python runtime policy."""
    def __init__(self, process, catalog):
        self.catalog = catalog
        self.validation_calls = 0
        self.native = self.predict = self.validate = self.policy = forbidden
        self.session = RuntimeSession(process, self._count_validation)

    def _count_validation(self, count):
        self.validation_calls += count

    def begin(self, text):
        start = perf_counter()
        row, native, model = self.session.begin_text(text)
        return row, native, model, (perf_counter() - start) * 1000


def comparison_pass(c):
    return not c['typed_differences'] and not c['stress_differences'] and all(
        c[k] for k in ('controls_exact', 'counts_exact', 'by_label_exact'))


def raw_differences(expected, actual, threshold):
    if len(expected) != 623 or len(actual) != 623:
        raise ValueError('Frozen raw coverage mismatch')
    out = []
    for a, b in zip(expected, actual, strict=True):
        if a['case'] != b['case']:
            raise ValueError('Frozen raw case mismatch')
        out.append(inspect_row(a, {k: v for k, v in b.items() if k != 'case'}, threshold))
    return out


def evaluate(args, variant, cases, stress, catalog, reference, native, policy, q8, hashes):
    threshold = reference['gate']['threshold']
    command = [str(args.runtime.resolve()), '--diagnostics', variant, str(args.catalog.resolve()), str(args.model.resolve())]
    if variant == 'q8-0':
        command.append(str(args.gguf.resolve()))
    start = perf_counter()
    with JsonProcess(command, 120) as process:
        ready = process.read()
        cold = (perf_counter() - start) * 1000
        expected_size = args.gguf.stat().st_size if variant == 'q8-0' else (args.model / 'model.safetensors').stat().st_size
        if (ready.get('ready') is not True or ready['variant'] != variant or ready['diagnostics'] is not True
                or ready['threads'] != 1 or ready['threshold'] != threshold or ready['model_bytes'] != expected_size
                or ready['gguf_sha256'] != (Q8_SHA if variant == 'q8-0' else None)
                or (variant == 'q8-0' and ready['simd_build'] is not True)):
            raise ValueError('Integrated runtime startup mismatch')
        # Raw diagnostic requests are deliberately separate from policy routing.
        first = process.request({'command': 'classify', 'text': cases[0]['text']})
        cold_first = (perf_counter() - start) * 1000
        expected = reference['rows'] + reference['boundaries']
        raw = [{'case': r['case'], **process.request({'command': 'classify', 'text': r['case']['text']})} for r in expected]
        runner = RuntimeRunner(process, catalog)
        after_raw = process.request({'command': 'stats'})
        runner.session.assert_counters(after_raw)
        anchor = policy if variant == 'fp32' else q8
        diagnostics = raw_differences(anchor['raw'], raw, threshold)
        fp32_diagnostics = raw_differences(native['raw'], raw, threshold)
        if any(d['contract_fields'] for d in diagnostics + fp32_diagnostics):
            raise ValueError('Raw output contract differs; refusing policy replay')
        rows = [runner.evaluate(c) for c in cases]
        controls = runner.controls()
        stress_rows = []
        for c in stress:
            initial, n, p, elapsed = runner.begin(c['text'])
            stress_rows.append({'case': c, 'initial': initial, 'native': n, 'model': p, 'initial_ms': elapsed})
        after_replay = process.request({'command': 'stats'})
        runner.session.assert_counters(after_replay)
    resources = {'threads': ready['threads'], 'simd_build': ready['simd_build'],
                 'model_bytes': ready['model_bytes'], 'load_including_hashes_ms': ready['load_ms'],
                 'cold_process_ready_ms': cold, 'cold_first_classifier_response_ms': cold_first,
                 'first_inference_ms': first['prediction']['inference_ms'], 'memory_before_model': ready['before'],
                 'memory_after_load': ready['after_load'], 'memory_after_raw': after_raw['memory'],
                 'memory_after_replay': after_replay['memory'],
                 'rss_delta_after_raw_kib': after_raw['memory']['rss_kib'] - ready['before']['rss_kib'],
                 'rss_delta_after_replay_kib': after_replay['memory']['rss_kib'] - ready['before']['rss_kib'],
                 'raw_warm_latency': latency([r['prediction']['inference_ms'] for r in raw[:608]])}
    if variant == 'q8-0':
        resources['gguf_bytes'] = ready['model_bytes']
    current = {'variant': variant, 'sha256': hashes, 'resources': resources, **summarize(rows),
               'rows': rows, 'stress': stress_rows, 'controls': controls, 'raw': raw,
               'rust_routing_validations': runner.session.routing_validations,
               'rust_choice_validations': runner.session.choice_validations,
               'total_validations': runner.validation_calls, 'runtime_counters': after_replay['policy']}
    c = compare(anchor, current)
    checks = {'same_backend_numerical_parity': not any(d['fields'] for d in diagnostics),
              'same_backend_behavior_trace': comparison_pass(c),
              'rust_routing_validations': runner.session.routing_validations == 36,
              'rust_choice_validations': runner.session.choice_validations == 108,
              'total_validations': runner.validation_calls == runner.session.validations == 144,
              'model_assisted_median_under_20ms': current['timings']['warm_model_path_ms'] < 20,
              'raw_median_under_20ms': resources['raw_warm_latency']['median_ms'] < 20}
    comparisons = {'same_backend': c}
    if variant == 'fp32':
        python_diagnostics = raw_differences(expected, raw, threshold)
        checks['strict_python_numerical'] = not any(d['fields'] for d in python_diagnostics)
        comparisons['m12_1_native'] = compare(native, current)
        checks['m12_1_native'] = comparison_pass(comparisons['m12_1_native'])
    else:
        # Reapply ALL M12.2 acceptance checks, using the whole integrated process
        # for the RSS measurements instead of the earlier classifier alone.
        # The frozen input set was checked before launch. The historic comparator
        # compares common artifact fingerprints, not the new binary/source identities.
        comparisons['m12_2_criteria'] = compare_variant(
            native, {**current, 'sha256': native['sha256']}, fp32_diagnostics, variant, reference)
        checks.update({f'm12_2/{k}': v for k, v in comparisons['m12_2_criteria']['checks'].items()})
        checks['full_runtime_rss_below_native_fp32'] = after_replay['memory']['rss_kib'] < native['resources']['memory_after_raw']['rss_kib']
        checks['full_runtime_additional_rss_under_100mib'] = resources['rss_delta_after_replay_kib'] < 102400
    current.update(checks=checks, passed=all(checks.values()), comparisons=comparisons,
                   same_backend_numerical=diagnostics, native_fp32_numerical=fp32_diagnostics)
    return current


def run(args):
    output = output_path(args.output)
    refs = {'reference': args.reference, 'm11': args.m11_report, 'native': args.native_report,
            'routing': args.routing_report, 'simd': args.simd_report, 'gguf': args.gguf}
    require_hashes(refs, {'reference': REFERENCE_SHA256, 'm11': M11_SHA256, 'native': NATIVE_SHA,
                         'routing': M13_2_SHA, 'simd': SIMD_SHA, 'gguf': Q8_SHA})
    reference, historical, native, policy, simd = [read_json(refs[k]) for k in ('reference', 'm11', 'native', 'routing', 'simd')]
    m11 = next(v for v in historical['variants'] if v['variant'] == 'fp32')
    q8 = next(v for v in simd['variants'] if v['variant'] == 'q8-0')
    reference_anchor(reference, native, m11)
    if (not policy['passed'] or not all(policy['checks'].values()) or not comparison_pass(compare(native, policy))
            or policy['total_validations'] != 144 or policy['differential_fixtures']['cases'] != 554
            or not policy['differential_fixtures']['passed'] or not q8['comparison']['passed']
            or 'q8-0' not in simd['eligible_candidates'] or q8['gguf_sha256'] != Q8_SHA):
        raise ValueError('Accepted prior evidence mismatch')
    paths = input_paths(args)
    if set(paths) != set(m11['sha256']):
        raise ValueError('Frozen artifact set differs from M11')
    require_hashes(paths, m11['sha256'])
    # Recognizer, routing expressions, lockfiles, fixtures and historical evaluators stay frozen.
    old_paths = {k: ROOT / k for k in policy['sha256'] if k.startswith('src/') or k in (
        'Cargo.toml', 'Cargo.lock', 'native-policy/Cargo.toml', 'native-policy/Cargo.lock',
        'native-policy/src/routing.rs', 'native-fp32/Cargo.lock')}
    require_hashes(old_paths, policy['sha256'])
    paths.update(old_paths)
    classifier_paths = {'native/Cargo.toml': ROOT / 'native-fp32/Cargo.toml',
                        'native/frozen.rs': ROOT / 'native-fp32/src/frozen.rs',
                        'native/quantized_bert.rs': ROOT / 'native-fp32/src/quantized_bert.rs'}
    require_hashes(classifier_paths, simd['sha256'])
    paths.update(classifier_paths)
    paths.update({f'source/{name}': ROOT / 'training' / name for name in (
        'evaluate_native_fp32.py', 'evaluate_native_quantization.py', 'evaluate_native_policy_choice.py',
        'evaluate_native_policy_routing.py')})
    require_hashes({k: paths[k] for k in paths if k.startswith('source/') and k in policy['sha256']}, policy['sha256'])
    bridges = {key: ROOT / key for key in BRIDGE_SHA256}
    require_hashes(bridges, BRIDGE_SHA256)
    paths.update(bridges)
    paths.update(refs)
    paths.update({'runtime': args.runtime, 'native-runtime/Cargo.lock': ROOT / 'native-runtime/Cargo.lock',
                  'source/evaluate_native_runtime.py': Path(__file__).resolve()})
    dependencies = dependency_audit(ROOT / 'native-runtime/Cargo.lock', ROOT / 'Cargo.lock', ROOT / 'native-fp32/Cargo.lock')
    hashes = {k: digest(v) for k, v in paths.items()}
    catalog = load_catalog(args.catalog)
    cases = load_cases(args.cases, catalog)
    stress = [json.loads(line) for line in args.stress.read_text(encoding='utf-8').splitlines() if line.strip()]
    if len(cases) != 200 or len(stress) != 408 or [r['case'] for r in reference['rows']] != cases + stress:
        raise ValueError('Frozen case alignment mismatch')
    variants, failures = [], {}
    for variant in ('fp32', 'q8-0'):
        print(f'Evaluating integrated {variant}', file=sys.stderr, flush=True)
        try:
            result = evaluate(args, variant, cases, stress, catalog, reference, native, policy, q8, hashes)
        except (OSError, ValueError, RuntimeError, KeyError, TypeError, TimeoutError) as exc:
            failures[variant] = str(exc)
            break
        variants.append(result)
        if not result['passed']:
            break  # FP32 is mandatory before Q8_0. Never switch precision inside a runtime process.
    if hashes != {k: digest(v) for k, v in paths.items()}:
        raise ValueError('Input artifacts changed during evaluation')
    report = {'schema': 'isle-m13.3-native-runtime-v1', 'sha256': hashes, 'dependencies': dependencies,
              'variants': variants, 'failures': failures,
              'passed': not failures and len(variants) == 2 and all(v['passed'] for v in variants),
              'limitations': 'One native runtime process per variant; Python sends test text and scripted choices only. Raw diagnostic requests are evaluation-only. Model loaded eagerly, inference lazy. CPU-specific optimized Q8_0 build, no fallback, no authorization or executor, no independent human evaluation.'}
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write('\n')
    print(json.dumps({'report': str(output), 'sha256': digest(output), 'passed': report['passed'], 'failures': failures,
                      'dependencies': dependencies, 'variants': {v['variant']: {k: v[k] for k in ('checks', 'counts', 'resources', 'timings', 'runtime_counters')} for v in variants}}, indent=2))
    return 0 if report['passed'] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    defaults = {'model': 'local/training/milestone8.1c/checkpoint', 'gate-data': 'local/training/milestone8.1b/data-v1',
                'cases': 'evaluation/m9/automated-cases.json', 'stress': 'local/m9/synthetic/responses.jsonl',
                'binary': 'target/release/isle-local-nlu', 'catalog': 'datasets/grammar-applications.json',
                'm11-report': 'local/m11/quantization-report.json', 'reference': 'local/m12.1/python-reference.json',
                'native-report': 'local/m12.1/native-report.json', 'routing-report': 'local/m13.2/report.json',
                'simd-report': 'local/m12.2-simd/report.json', 'gguf': 'local/m12.2-simd/q8-0.gguf',
                'runtime': 'local/m13.3/target/release/isle-nlu-runtime', 'output': 'local/m13.3/report.json'}
    for name, value in defaults.items():
        parser.add_argument('--' + name, type=Path, default=ROOT / value)
    return run(parser.parse_args())


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        print(f'M13.3 evaluation error: {exc}', file=sys.stderr)
        raise SystemExit(2)
