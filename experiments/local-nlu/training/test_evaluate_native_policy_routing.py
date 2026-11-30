# SPDX-License-Identifier: GPL-3.0-or-later
import json
from pathlib import Path
import tempfile
import unittest
from evaluate_native_policy_routing import NativeRoutingSession, dependency_audit, fixture_matrix
from test_evaluate_native_policy_choice import MockProcess, response


def native(text='fixture'):
    return {'engine': 'compositional', 'input': text}


def row(consulted=False, **fields):
    return {'input': 'fixture', 'decision': 'declined', 'reason': 'scope_or_native_veto',
            'model_consulted': consulted, **fields}


def need_model(turn=1, **fields):
    return {'need_model': True, 'turn': turn, 'input': 'fixture', 'pending': False,
            'validation_calls': 0, **fields}


class RoutingAdapterTests(unittest.TestCase):
    def test_native_veto_never_calls_classifier(self):
        p = MockProcess([response(row())])
        counts = []
        s = NativeRoutingSession(p, counts.append)
        self.assertEqual(s.route(native(), lambda: self.fail('model invoked')), row())
        self.assertEqual(p.requests, [{'command': 'route', 'native': native()}])
        self.assertEqual(counts, [0])

    def test_lazy_model_and_two_validation_counters(self):
        proposed = row(True)
        proposed.update(decision='requires_confirmation', reason='canonical_native_validation')
        p = MockProcess([need_model(), response(proposed, validation_calls=1),
                         response(row() | {'decision': 'explicit_choice_required', 'turn': 2}, turn=2, pending=True, validation_calls=1),
                         response({'decision': 'requires_confirmation'}, turn=2, validation_calls=2)])
        calls = []
        s = NativeRoutingSession(p, calls.append)
        self.assertEqual(s.route(native(), lambda: {'fixture': True}), proposed)
        self.assertEqual(p.requests[1], {'command': 'resume', 'turn': 1, 'model': {'fixture': True}})
        self.assertEqual(s.routing_validations, 1)
        s.route(native(), lambda: self.fail('model invoked'))
        self.assertTrue(s.pending)
        s.select(2, 'volume_set', level='50')
        self.assertIsNone(s.pending)
        self.assertEqual((s.routing_validations, s.choice_validations, s.validations), (1, 1, 2))
        self.assertEqual(calls, [1, 0, 1])

    def test_reject_stale_handshake(self):
        for bad in (need_model(2), need_model(input='wrong'), need_model(validation_calls=1), need_model(pending=True)):
            with self.subTest(bad=bad):
                s = NativeRoutingSession(MockProcess([bad]), lambda _: None)
                with self.assertRaises(ValueError):
                    s.route(native(), lambda: self.fail('model invoked'))

    def test_reject_model_trace_and_unvalidated_proposal(self):
        proposed = row(True)
        proposed.update(decision='requires_confirmation', reason='canonical_native_validation')
        for outputs in ([response(row(True))], [need_model(), response(row(False))],
                        [need_model(), response(proposed)]):
            s = NativeRoutingSession(MockProcess(outputs), lambda _: None)
            with self.assertRaises(ValueError):
                s.route(native(), lambda: {})

    def test_dependency_identities(self):
        with tempfile.TemporaryDirectory() as d:
            p, a, b = [Path(d)/n for n in ('p.lock','a.lock','b.lock')]
            pkg = '[[package]]\nname="regex"\nversion="1.13.2"\nsource="registry"\nchecksum="abc"\n'
            p.write_text(pkg); a.write_text(pkg); b.write_text(pkg)
            self.assertEqual(dependency_audit(p,a,b), {'external_packages': 1, 'unapproved_packages': []})
            p.write_text(pkg.replace('abc', 'def'))
            with self.assertRaises(ValueError):
                dependency_audit(p,a,b)


if __name__ == '__main__':
    unittest.main()
