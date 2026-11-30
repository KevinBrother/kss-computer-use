"""Four-arm CLI tests. Every input here is synthetic, not a benchmark result."""
import json
from pathlib import Path
import subprocess
import sys
import unittest


CLI = Path(__file__).with_name('report.py')
HASHES = {arm: digest * 64 for arm, digest in zip('ABCD', 'abcc')}
COUNTS = ('decisions', 'steps', 'observes', 'frames', 'recoveries', 'batches')


def trial(label, **changes):
    row = dict(arm=label, binary_sha256=HASHES[label], start_key='S1', matched_start=True,
               outcome='success', expected=[True] * 3, wall_ms=20, **dict.fromkeys(COUNTS, 1))
    row['batches'] = int(label == 'D')
    row.update(changes)
    return row


def dataset(*runs):
    return dict(binary_sha256=HASHES, start_key='S1', runs=list(runs))


def cli(payload, *args):
    return subprocess.run([sys.executable, '-B', str(CLI), *(args or ('-',))],
                          input=payload, capture_output=True)


class ScoreTests(unittest.TestCase):
    def score(self, data, status=0):
        result = cli(json.dumps(data).encode())
        self.assertEqual(result.returncode, status, result.stderr)
        self.assertEqual(result.stderr, b'')
        report = json.loads(result.stdout)
        self.assertNotIn('speedup', result.stdout.decode().lower())
        self.assertNotIn('winner', report)
        return report

    def invalid(self, data):
        result = cli(json.dumps(data).encode())
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b'')
        self.assertIn(b'invalid', result.stderr)
        self.assertNotIn(b'PRIVATE', result.stderr)
        self.assertNotIn(b'Traceback', result.stderr)

    def test_balanced_design_reports_medians_and_every_started_run(self):
        data = dataset(*(trial(arm, wall_ms=wall, **dict(dict.fromkeys(COUNTS, count),
                                                          batches=count if arm == 'D' else 0))
                         for order, wall, count in [('ABCD', 100, 4), ('DCBA', 23, 1)]
                         for arm in order))
        report = self.score(data)
        self.assertTrue(report['complete'])
        self.assertTrue(report['two_successes_per_arm'])
        self.assertEqual(list(report['arms']), list('ABCD'))
        self.assertEqual([r['ordinal'] for r in report['runs']], list(range(1, 9)))
        self.assertEqual([r['arm'] for r in report['runs']], list('ABCDDCBA'))
        self.assertEqual([r['wall_ms'] for r in report['runs']], [100]*4 + [23]*4)
        for name, arm in report['arms'].items():
            self.assertEqual((arm['successes'], arm['started']), (2, 2))
            medians = dict(wall_ms=61.5, **dict.fromkeys(COUNTS, 2.5))
            totals = dict(wall_ms=123, **dict.fromkeys(COUNTS, 5))
            if name != 'D':
                medians['batches'] = totals['batches'] = 0
            self.assertEqual(arm['success_medians'], medians)
            self.assertEqual(arm['all_totals'], totals)

    def test_login_failure_and_invalid_start_never_reduce_denominator(self):
        runs = [trial('A', outcome=o, expected=[True, False, False], wall_ms=1,
                      matched_start=o != 'invalid_start') for o in ('login', 'failure', 'invalid_start')]
        report = self.score(dataset(trial('A', wall_ms=130), *runs), status=1)
        a = report['arms']['A']
        self.assertEqual((a['successes'], a['started']), (1, 4))
        self.assertEqual(a['success_medians']['wall_ms'], 130)
        self.assertEqual(a['all_totals']['wall_ms'], 133)
        self.assertEqual(a['outcomes'], dict(success=1, failure=1, login=1, invalid_start=1))
        self.assertFalse(report['complete'])
        self.assertFalse(report['two_successes_per_arm'])
        self.assertEqual(report['arms']['D']['started'], 0)
        self.assertIsNone(report['arms']['D']['success_medians'])

    def test_protocol_mismatch_keeps_claim_but_excludes_it_from_success(self):
        for change in [dict(binary_sha256='b'*64), dict(start_key='S2'), dict(matched_start=False)]:
            with self.subTest(change=change):
                runs = [trial(a) for a in 'ABCDDCBA']
                runs[0].update(wall_ms=1, **change)
                report = self.score(dataset(*runs), status=1)
                self.assertFalse(report['complete'])
                self.assertEqual(report['arms']['A']['outcomes']['success'], 2)
                self.assertEqual(report['arms']['A']['successes'], 1)
                self.assertEqual(report['arms']['A']['started'], 2)
                self.assertEqual(report['arms']['A']['success_medians']['wall_ms'], 20)

    def test_insufficient_or_empty_design_still_produces_report(self):
        for arms in ['', 'AABBCC', 'AABBCCD']:
            with self.subTest(arms=arms):
                report = self.score(dataset(*(trial(a) for a in arms)), status=1)
                self.assertFalse(report['complete'])
                self.assertFalse(report['two_successes_per_arm'])
                self.assertEqual(sum(a['started'] for a in report['arms'].values()), len(arms))

    def test_failed_run_does_not_complete_timing_sample(self):
        runs = [trial(a) for a in 'ABCDDCBA']
        runs[3].update(outcome='failure')
        report = self.score(dataset(*runs))
        self.assertTrue(report['complete'])  # trial coverage, not a workflow pass
        self.assertFalse(report['two_successes_per_arm'])
        self.assertEqual(report['arms']['D']['successes'], 1)

    def test_wrong_order_and_partial_next_block_never_complete_the_design(self):
        for order in ('BACDDCBA', 'ABCDDCBAA', 'ABCDDCBAABCD'):
            with self.subTest(order=order):
                report = self.score(dataset(*(trial(a) for a in order)), status=1)
                self.assertFalse(report['complete'])
                self.assertEqual(len(report['runs']), len(order))
                for i, row in enumerate(report['runs']):
                    wrong = row['arm'] != 'ABCDDCBA'[i % 8]
                    self.assertEqual('launch_order' in row['mismatches'], wrong)
                    self.assertEqual(row['scored_success'], not wrong)
        repeated = self.score(dataset(*(trial(a) for a in 'ABCDDCBA' * 2)))
        self.assertEqual([a['started'] for a in repeated['arms'].values()], [4]*4)

    def test_conflicting_registered_builds_disqualify_both_c_and_d(self):
        rows = [trial(a) for a in 'ABCDDCBA']
        for row in rows:
            if row['arm'] == 'D':
                row['binary_sha256'] = 'd'*64
        data = dict(dataset(*rows), binary_sha256=dict(HASHES, D='d'*64))
        report = self.score(data, status=1)
        for row in report['runs']:
            self.assertEqual('cd_build' in row['mismatches'], row['arm'] in ('C', 'D'))
            self.assertEqual(row['scored_success'], row['arm'] in ('A', 'B'))

    def test_inconsistent_counts_are_retained_but_not_scored(self):
        for i, changes, reason in [*((i, dict(batches=1), 'batch_arm') for i in range(3)),
                                   (3, dict(batches=2), 'batch_count'),
                                   (3, dict(frames=3), 'frame_count'),
                                   (0, dict(observes=0), 'missing_evidence'),
                                   (0, dict(frames=0), 'missing_evidence')]:
            with self.subTest(i=i, changes=changes):
                rows = [trial(a) for a in 'ABCDDCBA']
                rows[i].update(changes)
                report = self.score(dataset(*rows), status=1)
                self.assertEqual(report['runs'][i]['mismatches'], [reason])
                self.assertFalse(report['runs'][i]['scored_success'])
                arm = report['arms'][rows[i]['arm']]
                self.assertEqual((arm['successes'], arm['started']), (1, 2))
        invalid = trial('A', outcome='invalid_start', matched_start=False, expected=[False]*3,
                        **dict.fromkeys(COUNTS, 0))
        report = self.score(dataset(invalid), status=1)
        self.assertEqual(report['runs'][0]['mismatches'], ['invalid_start'])

    def test_maximum_measurement_preserves_half_integer_median(self):
        limit = 2**48 - 1
        rows = [trial(a, wall_ms=limit - (i // 4)) for i, a in enumerate('ABCDDCBA')]
        report = self.score(dataset(*rows))
        self.assertEqual(report['arms']['A']['success_medians']['wall_ms'], limit - 0.5)
        self.invalid(dataset(trial('A', wall_ms=limit + 1)))

    def test_outcome_cannot_substitute_for_three_independent_goal_checks(self):
        for indicators in ([True, True, False], [True], [True]*4, [True, 1, True], 'PRIVATE'):
            with self.subTest(indicators=indicators):
                self.invalid(dataset(trial('A', expected=indicators)))

    def test_schema_rejects_private_text_unknown_fields_and_noninteger_costs(self):
        changes = [dict(start_key='PRIVATE'), dict(binary_sha256='PRIVATE'), dict(matched_start=1),
                   dict(outcome='PRIVATE'), dict(arm=['A']), dict(PRIVATE=True)]
        changes += [{field: bad} for field in ('wall_ms', *COUNTS) for bad in (False, -1, 1.0)]
        for change in changes:
            with self.subTest(change=change):
                self.invalid(dataset(trial('A', **change)))
        for field in trial('A'):
            row = trial('A')
            del row[field]
            self.invalid(dataset(row))

    def test_preregistration_requires_all_arms_and_anonymous_conditions(self):
        for changes in [dict(binary_sha256='PRIVATE'), dict(binary_sha256={'A': 'a' * 64}),
                        dict(start_key='PRIVATE'), dict(runs='PRIVATE'), dict(PRIVATE=17)]:
            with self.subTest(changes=changes):
                self.invalid(dict(dataset(), **changes))

    def test_help_defines_the_wall_clock_window(self):
        result = cli(b'', '--help')
        self.assertEqual(result.returncode, 0)
        help_text = ' '.join(result.stdout.decode().split())
        self.assertIn('first timed observe request', help_text)
        self.assertIn('final evidence or safe termination', help_text)

    def test_bad_files_and_duplicate_keys_do_not_echo_input(self):
        for payload, args in [(b'{"PRIVATE":', ()), (bytes([255]), ()),
                              (b'{"binary_sha256":"PRIVATE",'+json.dumps(dataset()).encode()[1:], ()),
                              (b'', ('/PRIVATE/not-present',))]:
            result = cli(payload, *args)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, b'')
            self.assertNotIn(b'PRIVATE', result.stderr)
            self.assertNotIn(b'Traceback', result.stderr)


if __name__ == '__main__':
    unittest.main()
