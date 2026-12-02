import unittest

from score import score


def frame(start, end, state):
    return dict(call_start_ms=start, call_end_ms=end, state=state, terminal=state == 'green')


def row(mode, *frames):
    return dict(mode=mode, arm='early', trial=1, step=frames[0], observes=list(frames[1:]))


class Scores(unittest.TestCase):
    def test_staged_recovery_counts_gap_and_does_not_call_transition_success(self):
        r = row('staged', frame(10, 25, 'yellow'), frame(45, 75, 'green'))
        result = score([r])[0]
        self.assertEqual((result['first_terminal'], result['recovery_observes'],
                          result['step_p50_ms'], result['first_usable_p50_ms']), (0, 1, 15, 65))

    def test_unchanged_has_no_proven_completion(self):
        r = row('unchanged', frame(0, 15, 'gray'), frame(20, 60, 'gray'))
        result = score([r])[0]
        self.assertEqual((result['unresolved'], result['first_usable_p50_ms']), (1, None))

    def test_reject_false_success(self):
        r = row('staged', dict(frame(0, 20, 'yellow'), terminal=True))
        with self.assertRaises(ValueError):
            score([r])

    def test_unchanged_must_not_turn_green(self):
        with self.assertRaises(ValueError):
            score([row('unchanged', frame(0, 20, 'green'))])

    def test_abort_or_no_green_never_enters_latency_median(self):
        r = row('delayed', frame(10, 25, 'gray'), frame(55, 90, 'gray'))
        r2 = dict(row('delayed', frame(1, 30, 'green')), trial=2)
        result = score([r, r2])[0]
        self.assertEqual((result['n'], result['unresolved'], result['first_usable_p50_ms']), (2, 1, 29))

    def test_preflight_is_not_a_scored_trial(self):
        import score as scoring
        with self.assertRaisesRegex(ValueError, 'not a completed run'):
            scoring.score_document({'run_status': 'aborted', 'rows': [{'status': 'preparation'}]})

    def test_incomplete_arm_cannot_be_presented_as_complete(self):
        import score as scoring
        with self.assertRaisesRegex(ValueError, 'missing or duplicate'):
            scoring.score_document({'run_status': 'complete', 'rows': [row('immediate', frame(0, 30, 'green'))]})

    def test_non_monotonic_rejected(self):
        with self.assertRaises(ValueError):
            score([row('delayed', frame(1, 30, 'gray'), frame(29, 120, 'green'))])


if __name__ == '__main__':
    unittest.main()
