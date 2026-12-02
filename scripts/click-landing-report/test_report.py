import unittest

from report import classify, outcome


def trial(a, b, hover='A'):
    return {'source':'A', 'target':'B', 'before':{'hover':hover, 'counts':{'A':[1,0,0], 'B':[0,0,0]}},
            'source_image_xy':[10,10], 'target_image_xy':[90,10], 'pointer_before_click':{'image_xy':[10,10]},
            'after':{'counts':{'A':a, 'B':b}}, 'click':{'image_xy':[90,10], 'input_outcome':'dispatched',
            'observation_outcome':'available', 'cleanup_outcome':'not_needed'}}


class DeltaEvidence(unittest.TestCase):
    def test_old_latches_do_not_count_again(self):
        self.assertEqual(outcome(trial([1,0,0], [1,1,1])), 'target')

    def test_split_down_up_wrong_even_without_click(self):
        self.assertEqual(outcome(trial([2,0,0], [0,1,0])), 'wrong')

    def test_missing_new_event_is_unconfirmed(self):
        self.assertEqual(outcome(trial([1,0,0], [1,1,0])), 'unconfirmed')

    def test_duplicate_target_click_is_not_success(self):
        self.assertNotEqual(outcome(trial([1,0,0], [1,1,2])), 'target')

    def test_prepositioned_target_excluded(self):
        self.assertEqual(outcome(trial([1,0,0], [1,1,1], hover='B')), 'invalid_start')

    def test_no_frame_after_attempt_stays_unknown(self):
        self.assertEqual(outcome({'source':'A','target':'B','status':'unknown'}), 'unconfirmed')

    def test_physical_start_must_match_visible_start(self):
        r = trial([1,0,0], [1,1,1]); r['pointer_before_click']['image_xy'] = [90,10]
        self.assertEqual(outcome(r), 'invalid_start')

    def test_verify_request_was_actually_sent_to_target(self):
        r = trial([1,0,0], [1,1,1]); r['click']['image_xy'] = [10,10]
        self.assertEqual(outcome(r), 'invalid_request')

    def test_same_point_control_is_valid_only_in_control_group(self):
        r = trial([2,1,1], [0,0,0]); r['target'] = 'A'
        r['target_image_xy'] = r['click']['image_xy'] = [10,10]
        self.assertEqual(outcome(r), 'invalid_start')
        self.assertEqual(outcome(r, control=True), 'target')

    def test_precheck_has_no_input(self):
        self.assertEqual(outcome({'status':'precheck'}), 'precheck')


class LandingTruth(unittest.TestCase):
    def test_all_three_events_are_at_the_requested_pad(self):
        self.assertEqual(classify('B', 'B', 'B', 'B'), 'target')

    def test_dispatched_to_old_pad_is_wrong(self):
        self.assertEqual(classify('B', 'A', 'A', 'A'), 'wrong')

    def test_down_at_old_pad_is_wrong_even_when_click_looks_correct(self):
        self.assertEqual(classify('B', 'A', 'B', 'B'), 'wrong')

    def test_missing_click_is_not_proven_success(self):
        self.assertEqual(classify('A', 'A', 'A', None), 'unconfirmed')

    def test_missing_evidence_does_not_hide_a_wrong_down(self):
        self.assertEqual(classify('A', 'B', None, None), 'wrong')

    def test_no_events_is_not_a_miss_at_the_other_pad(self):
        self.assertEqual(classify('B', None, None, None), 'unconfirmed')
