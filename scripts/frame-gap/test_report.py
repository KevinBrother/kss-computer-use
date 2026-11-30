"""Run: python3 -B -m unittest discover -s scripts/frame-gap"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import report


def frame(ident, at):
    return {"kind": "frame", "id": ident, "at_ms": at}


def action(basis, at):
    return {"kind": "action", "basis": basis, "at_ms": at}


def trace(*events):
    return {"version": 1, "events": list(events)}


def cycles(end, *spans):
    return {"start_ms": 0, "end_ms": end, "spans": [
        {"kind": "assistant_cycle", "start_ms": a, "end_ms": b} for a, b in spans]}


class PairTests(unittest.TestCase):
    def test_only_valid_next_actions_enter_median(self):
        t = trace(frame(1, 1), frame(2, 2), action(1, 5), action(2, 6),
                  action(None, 8), action(99, 9), frame(3, 10), action(3, 10),
                  action(3, 11), frame(4, 12.25), action(4, 13.75), frame(5, 14))
        r = report.summarize(t)
        self.assertEqual([(g['basis'], g['gap_ms']) for g in r['gaps']], [(3, 0), (4, 1.5)])
        self.assertEqual(r['gap_count'], 2)
        self.assertEqual(r['median_gap_ms'], 0.75)
        self.assertEqual([x['event'] for x in r['retries']], [9])
        self.assertEqual({x['event']: x['reason'] for x in r['unmatched']}, {
            1: 'superseded_frame', 2: 'unmatched_next_action', 3: 'stale_basis',
            4: 'intervening_action', 5: 'missing_basis', 6: 'unknown_basis',
            12: 'no_next_action'})
        self.assertEqual(r['ambiguities'], [])
        self.assertIsNone(r['gaps'][1]['assistant_cycle_overlap_ms'])
        self.assertEqual(r['gaps'][1]['unattributed_ms'], 1.5)

    def test_duplicate_frame_identity_is_ambiguous_not_a_new_sample(self):
        r = report.summarize(trace(frame(7, 0), action(7, 2), frame(7, 10), action(7, 18),
                                   frame(8, 20), action(8, 25)))
        self.assertEqual([g['basis'] for g in r['gaps']], [8])
        self.assertEqual([x['event'] for x in r['ambiguities']], [1, 2, 3, 4])

    def test_measures_dispatch_even_when_runtime_may_reject_old_observation(self):
        r = report.summarize(trace(frame(1, 0), action(1, 120_001)))
        self.assertEqual(r['median_gap_ms'], 120_001)
        self.assertNotIn('accepted', r['gaps'][0])

    def test_no_match_has_no_median(self):
        for t in (trace(), trace(action(None, 0)), trace(action(7, 0), frame(7, 1))):
            self.assertIsNone(report.summarize(t)['median_gap_ms'])

    def test_null_basis_consumes_opportunity_but_not_a_sample(self):
        r = report.summarize(trace(frame(1, 0), action(None, 1), action(1, 2)))
        self.assertFalse(r['gaps'])
        self.assertIn('intervening_action', [x['reason'] for x in r['unmatched']])


class CycleTests(unittest.TestCase):
    t = trace(frame(1, 2), action(1, 5), action(1, 7), frame(2, 10), action(2, 16))

    def test_clip_to_each_accepted_gap_never_cover_retries(self):
        r = report.summarize(self.t, cycles(16, (0, 3), (4, 12), (15, 16)))
        self.assertEqual([(g['assistant_cycle_overlap_ms'], g['unattributed_ms'])
                          for g in r['gaps']], [(2, 1), (3, 3)])

    def test_absent_and_empty_are_unknown_not_zero(self):
        for c in (None, cycles(16)):
            g = report.summarize(self.t, c)['gaps'][0]
            self.assertIsNone(g['assistant_cycle_overlap_ms'])
            self.assertEqual(g['unattributed_ms'], g['gap_ms'])
        g = report.summarize(self.t, cycles(16, (5, 9)))['gaps'][0]
        self.assertEqual(g['assistant_cycle_overlap_ms'], 0)
        self.assertEqual(g['unattributed_ms'], g['gap_ms'])

    def test_reject_bad_windows_endpoints_kinds_and_overlaps(self):
        bad = [cycles(17), cycles(15), dict(cycles(16), start_ms=1), cycles(16, (4, 3)),
               cycles(16, (12, 17)), cycles(16, (-1, 0)), cycles(16, (3, 5), (4, 6)),
               dict(cycles(16), spans=[{'kind': 'ocr', 'start_ms': 1, 'end_ms': 2}]),
               dict(cycles(16), extra=1), dict(cycles(16), end_ms=True)]
        for c in bad:
            with self.subTest(c=c), self.assertRaises(ValueError):
                report.summarize(self.t, c)


class ValidationTests(unittest.TestCase):
    def test_allowlisted_objects_strict_types_finite_ordered_time(self):
        bad = [[], {'version': 1}, {'version': True, 'events': []}, {'version': 1, 'events': {}},
               dict(trace(), url='secret'), trace({'kind': 'other', 'at_ms': 1}),
               trace({'kind': 'frame', 'at_ms': 0}), trace(dict(frame(1, 1), image='secret')),
               trace({'kind': 'action', 'at_ms': 0}), trace(dict(action(1, 1), id=1)),
               trace(frame(1, 1), action(1, 0))]
        bad += [trace(frame(v, 0)) for v in (0, -1, 1.0, True, 'id', [], None)]
        bad += [trace(action(v, 0)) for v in (0, -1, 1.0, False, 'id', {})]
        bad += [trace(frame(1, v)) for v in (-0.1, True, 'x', None, float('inf'), float('nan'))]
        for t in bad:
            with self.subTest(t=t), self.assertRaises(ValueError):
                report.summarize(t)

    def cli(self, *args, stdin=None):
        return subprocess.run([sys.executable, '-B', str(Path(__file__).with_name('report.py')), *args],
                              input=stdin, text=True, capture_output=True, check=False)

    def test_cli_accepts_stdin_and_explicit_cycle_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, 'cycles.json')
            p.write_text(json.dumps(cycles(20, (5, 10))), encoding='utf-8')
            r = self.cli('-', '--cycles', str(p), stdin=json.dumps(trace(frame(1, 0), action(1, 20))))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout)['gaps'][0]['assistant_cycle_overlap_ms'], 5)

    def test_bad_json_never_echoes_content_or_partial_report(self):
        for s in ('{"version":1,"events":[],"events":[]}', '{secret',
                  '{"version":1,"events":[{"kind":"frame","id":1,"at_ms":NaN}]}',
                  json.dumps(dict(trace(), secret='secret'))):
            r = self.cli('-', stdin=s)
            self.assertNotEqual(r.returncode, 0)
            self.assertEqual(r.stdout, '')
            self.assertNotIn('secret', r.stderr)
            self.assertNotIn('Traceback', r.stderr)


if __name__ == '__main__':
    unittest.main()
