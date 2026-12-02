import unittest

from disposition import disposition


class TrialDisposition(unittest.TestCase):
    def test_only_complete_triplets_can_advance(self):
        self.assertEqual(disposition([1,1,1],[0,0,0]), ('landed', True))
        self.assertEqual(disposition([0,0,0],[1,1,1]), ('mislanded', True))

    def test_partial_and_absent_do_not_mean_wrong_pad(self):
        for target in ([1,1,0],[0,0,0]):
            self.assertEqual(disposition(target,[0,0,0]), ('unknown', False))

    def test_split_landing_is_wrong_but_must_stop(self):
        self.assertEqual(disposition([0,1,0],[1,0,0]), ('mislanded', False))

    def test_extra_and_rewound_counts_stop(self):
        self.assertEqual(disposition([1,1,2],[0,0,0]), ('extra_events', False))
        self.assertEqual(disposition([1,1,1],[-1,0,0]), ('unknown', False))
