"""Contract tests for the no-desktop protocol control."""
import unittest
from benchmark_click_text import compare, trial


class Stub:
    def __init__(self, mode='ok'):
        self.mode = mode
        self.calls = []
        self.num = 0

    def frame(self):
        return dict(session_id='s', surface_id='mock-surface', observation_id=f'o-{self.num}')

    def tool(self, name, **args):
        self.calls.append((name, args))
        if name == 'open':
            return dict(session_id='s', platform=('macos' if self.mode == 'desktop' else 'mock'),
                        batch_recipes=['click_text']), 0
        if name == 'close':
            return dict(state='closed', cleanup_outcome='released'), 0
        if name == 'observe':
            return self.frame(), 1
        if name != 'step' or args['based_on'] != self.frame()['observation_id']:
            raise AssertionError('not based on latest frame')
        if self.mode != 'stale':
            self.num += 1
        rec = dict(observation=self.frame(), input_outcome='dispatched',
                   cleanup_outcome='released', observation_outcome='available')
        if args['action']['kind'] == 'batch':
            rec['batch_items'] = [dict(index=i, kind=a['kind'], input_outcome='dispatched')
                                  for i, a in enumerate(args['action']['actions'])]
            if self.mode == 'skipped':
                rec['batch_items'][1]['input_outcome'] = 'skipped'
        return rec, 1


class Comparison(unittest.TestCase):
    def test_arms_only_count_returned_frames(self):
        for arm, steps, frames in [('A', 2, 3), ('B', 1, 2)]:
            stub = Stub()
            run = trial(stub, arm)
            self.assertEqual((run['steps'], run['frames_with_initial']), (steps, frames))
            self.assertEqual(stub.calls[-1][0], 'close')

    def test_failed_second_trial_preserves_full_denominator_without_median(self):
        result = compare(Stub('skipped'))
        self.assertEqual(result['failed_count'], 1)
        self.assertEqual([r['status'] for r in result['runs']], ['ok', 'failed'] + ['not_run'] * 6)
        self.assertIsNone(result['median_step_sequence_ms'])

    def test_desktop_stale_or_skipped_never_count_as_success(self):
        for mode in ['desktop', 'stale', 'skipped']:
            with self.subTest(mode=mode):
                stub = Stub(mode)
                with self.assertRaises(ValueError):
                    trial(stub, 'B')
                if mode == 'desktop':
                    self.assertEqual([n for n, _ in stub.calls], ['open', 'close'])
                self.assertEqual(stub.calls[-1][0], 'close')


if __name__ == '__main__':
    unittest.main()
