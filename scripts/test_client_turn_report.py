import json
from pathlib import Path
import unittest

from client_turn_report import summarize


def trace(*entries, window=(1000, 1100)):
    return {'start_ms': window[0], 'end_ms': window[1], 'spans': [
        {'kind': k, 'start_ms': a, 'end_ms': b} for k, a, b in entries]}


class ReportTests(unittest.TestCase):
    def test_partitions_wall_and_does_not_double_count(self):
        out = summarize([trace(('mcp', 1010, 1030), ('ocr', 1020, 1040)),
                         trace(('model_request', 1035, 1060))])
        self.assertEqual(out['exclusive_ms'], {'mcp': 10, 'ocr': 5, 'model_request': 20})
        self.assertEqual((out['overlap_ms'], out['unobserved_ms']), (15, 50))
        self.assertEqual(100, sum(out['exclusive_ms'].values()) + out['overlap_ms'] + out['unobserved_ms'])

    def test_transition_gaps_skip_nonadjacent_or_overlapping_calls(self):
        out = summarize([trace(('mcp', 1002, 1005), ('ocr', 1005, 1010),
                               ('model_request', 1015, 1031), ('mcp', 1040, 1050),
                               ('mcp', 1052, 1056), ('model_request', 1054, 1058),
                               ('model_request', 1059, 1060))])
        self.assertEqual(out['adjacent_gap_ms']['mcp_end_to_request_start'], [10])
        self.assertEqual(out['adjacent_gap_ms']['request_end_to_mcp_start'], [9])

    def test_assistant_cycle_is_not_relabelled_as_model_request(self):
        out = summarize([trace(('assistant_cycle', 1015, 1031), ('mcp', 1040, 1050))])
        self.assertEqual(out['exclusive_ms']['assistant_cycle'], 16)
        self.assertNotIn('model_request', out['exclusive_ms'])
        self.assertEqual(out['adjacent_gap_ms']['cycle_end_to_mcp_start'], [9])
        with self.assertRaises(ValueError):
            summarize([trace(('model_request', 1020, 1029), ('assistant_cycle', 1015, 1031))])

    def test_no_model_evidence_is_not_an_estimate(self):
        out = summarize([trace(('mcp', 1000, 1010))]); self.assertEqual(out['counts']['model_request'], 0)
        self.assertEqual(out['adjacent_gap_ms']['request_end_to_mcp_start'], [])
        self.assertEqual(out['unobserved_ms'], 90)

    def test_archived_execution_and_first_decision_windows_agree(self):
        folder = Path(__file__).resolve().parents[1] / 'docs/benchmarks/client-turn'
        for name, wall, calls, cycles in [('A2', 93500, 5, 5), ('B2', 26200, 9, 1)]:
            with self.subTest(run=name):
                data = [json.loads((folder / (name + s + '.json')).read_bytes())
                        for s in ['', '-inclusive']]
                short, full = [summarize([v]) for v in data]
                self.assertEqual((full['wall_ms'], full['counts']['mcp'], full['counts']['assistant_cycle']),
                                 (wall, calls, cycles))
                offset = wall - short['wall_ms']
                shifted = [(r['kind'], r['start_ms'] + offset, r['end_ms'] + offset) for r in data[0]['spans']]
                repeated = [(r['kind'], r['start_ms'], r['end_ms']) for r in data[1]['spans'][1:]]
                self.assertEqual(shifted, repeated)
                self.assertEqual(data[1]['spans'][0]['kind'], 'assistant_cycle')

    def test_empty_window_is_unobserved_not_zero_cost(self):
        out = summarize([trace()])
        self.assertEqual(out['exclusive_ms'], dict(mcp=None, ocr=None, model_request=None))
        self.assertEqual(out['unobserved_ms'], 100)

    def test_touching_endpoints_are_a_zero_gap(self):
        out = summarize([trace(('mcp', 1000, 1010), ('assistant_cycle', 1010, 1020))])
        self.assertEqual(out['adjacent_gap_ms']['mcp_end_to_cycle_start'], [0])

    def test_invalid_and_private_fields_rejected(self):
        for item in [trace(('mcp', True, 1020)), trace(('ocr', 999, 1050)),
                     trace(('url', 1000, 1001)), trace(('ocr', 1010, 1000)),
                     dict(trace(), text='private'), {'start_ms': 1, 'end_ms': 2, 'spans': 'no'}]:
            with self.subTest(item_type=type(item)), self.assertRaises(ValueError): summarize([item])
        item = trace(('ocr', 1000, 1010)); item['spans'][0]['text'] = 'secret'
        with self.assertRaises(ValueError): summarize([item])

    def test_reject_different_windows_and_duplicate_streams(self):
        with self.assertRaises(ValueError): summarize([trace(), trace(window=(1000, 1101))])
        with self.assertRaises(ValueError): summarize([trace(('mcp', 1001, 1030)), trace(('mcp', 1001, 1030))])

    def test_same_kind_concurrency_counts_once_and_never_pairs_ambiguously(self):
        out = summarize([trace(('model_request', 1001, 1040), ('model_request', 1010, 1030),
                               ('mcp', 1031, 1039))]); self.assertEqual(out['exclusive_ms']['model_request'], 31)
        self.assertEqual(out['overlap_ms'], 8); self.assertEqual(out['adjacent_gap_ms']['request_end_to_mcp_start'], [])
