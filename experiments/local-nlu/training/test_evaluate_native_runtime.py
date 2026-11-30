# SPDX-License-Identifier: GPL-3.0-or-later
import unittest
from evaluate_native_runtime import RuntimeSession, comparison_pass, raw_differences
from test_evaluate_native_policy_choice import MockProcess, response


def begin_response(text='test', model=None, **kw):
    row = {'input': text, 'decision': 'declined', 'reason': 'scope_or_native_veto',
           'model_consulted': model is not None}
    return {**response(row, **kw), 'native': {'input': text, 'engine': 'compositional'}, 'model': model}


class RuntimeAdapterTests(unittest.TestCase):
    def test_only_text_and_explicit_selection_cross_wire(self):
        process = MockProcess([begin_response(), begin_response(model={'input': 'test'}, turn=2),
                               response({'decision': 'declined'}, turn=2)])
        session = RuntimeSession(process, lambda _: None)
        self.assertIsNone(session.begin_text('test')[2])
        self.assertEqual(session.begin_text('test')[2], {'input': 'test'})
        session.select(2, 'cancel')
        self.assertEqual(process.requests, [{'command': 'begin', 'text': 'test'},
                                            {'command': 'begin', 'text': 'test'},
                                            {'command': 'select', 'turn': 2, 'operation': 'cancel', 'level': None, 'desktop_id': None}])
        session.assert_counters({'policy': {'turn': 2, 'pending': False, 'model_calls': 1, 'validation_calls': 0}})
        with self.assertRaises(ValueError):
            session.route({}, lambda: {})

    def test_reject_inconsistent_model_or_native(self):
        missing = begin_response()
        missing['row']['model_consulted'] = True
        invalid = begin_response(model={'input': 'wrong'})
        wrong_native = begin_response()
        wrong_native['native']['input'] = 'wrong'
        for r in (missing, invalid, wrong_native, begin_response(turn=2), {'need_model': True}):
            with self.subTest(r=r), self.assertRaises(ValueError):
                RuntimeSession(MockProcess([r]), lambda _: None).begin_text('test')

    def test_counters_detect_extra_model_call(self):
        session = RuntimeSession(MockProcess([begin_response()]), lambda _: None)
        session.begin_text('test')
        with self.assertRaises(ValueError):
            session.assert_counters({'policy': {'turn': 1, 'pending': False, 'model_calls': 1, 'validation_calls': 0}})

    def test_reject_unvalidated_proposal(self):
        r = begin_response()
        r['row'].update(decision='requires_confirmation', reason='canonical_native_validation')
        with self.assertRaises(ValueError):
            RuntimeSession(MockProcess([r]), lambda _: None).begin_text('test')

    def test_comparison_and_coverage(self):
        c = dict(typed_differences=[], stress_differences=[], controls_exact=True, counts_exact=True, by_label_exact=True)
        self.assertTrue(comparison_pass(c))
        for k, v in [('typed_differences', ['x']), ('stress_differences', ['x']), ('controls_exact', False), ('counts_exact', False), ('by_label_exact', False)]:
            self.assertFalse(comparison_pass({**c, k: v}))
        with self.assertRaises(ValueError):
            raw_differences([], [], .5)


if __name__ == '__main__':
    unittest.main()
