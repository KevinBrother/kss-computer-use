import unittest

from verdict import verdict


START = dict(focus='GUARD', pointer='GUARD', first='PENDING', guard_clean=True,
             guard_empty=True, target_empty=True, target_match=False, target_down=False)
CLICK = dict(START, focus='TARGET', pointer='TARGET', target_down=True)
END = dict(CLICK, first='OK', target_empty=False, target_match=True)


class VerdictTests(unittest.TestCase):
    def check(self, arm='A', initial=START, clicked=CLICK, final=END,
              sent=True, negative=False):
        return verdict(arm, negative, initial, clicked, final, sent)

    def test_archive_needs_raw_frames_and_clean_transport(self):
        from verdict import score
        def rec(phase, op, state):
            return dict(phase=phase, op=op, state=state, text_requested=op=='text_input',
                        input_outcome='dispatched', cleanup_outcome='not_needed', observation_outcome='available')
        row = dict(arm='A', negative=False, status='matched',
                   close={'state':'closed','cleanup_outcome':'released'},
                   calls=[rec('before','observe',START),rec('click','click',CLICK),rec('text','text_input',END)])
        for n,c in enumerate(row['calls']):
            c['sequence'] = n
            if n:
                c['basis_sequence'] = n-1
        self.assertNotEqual(score(row), 'matched')  # setup evidence cannot be omitted
        row.update(fresh_challenge_verified=True, recipe_advertised=True)
        row['calls'][:0] = [dict(phase='setup_observe',op='observe',state=START,text_requested=False,sequence=-1),
                            dict(phase='setup_park',op='move',text_requested=False,sequence=0,basis_sequence=-1,
                                 input_outcome='dispatched', cleanup_outcome='not_needed', observation_outcome='available')]
        for ix, key, bad in [(0, 'state', dict(START, target_down=True)), (1, 'input_outcome', 'partial')]:
            call = row['calls'][ix]
            original = call[key]
            call[key] = bad
            self.assertEqual(score(row), 'not_confirmed')
            call[key] = original
        self.assertEqual(score(row), 'matched')
        row['status'] = 'stopped'
        self.assertNotEqual(score(row), 'matched')
        row['status'] = 'matched'
        row['calls'][-1]['basis_sequence'] = 0
        self.assertNotEqual(score(row), 'matched')
        row['calls'][-1]['basis_sequence'] = 1
        row['calls'].insert(0, dict(phase='setup_park', op='text_input', text_requested=True))
        self.assertEqual(score(row), 'not_confirmed')
        row['calls'].pop(0)
        row['calls'][-2]['input_outcome'] = 'partial'
        self.assertEqual(score(row), 'not_confirmed')
        row['calls'] = []
        self.assertNotEqual(score(row), 'matched')

    def test_normal_split(self):
        self.assertEqual(self.check(), 'matched')

    def test_batch_no_intermediate(self):
        self.assertEqual(self.check(arm='B', clicked=None), 'matched')

    def test_pointer_on_target_is_not_a_crossing(self):
        self.assertEqual(self.check(initial=dict(START, pointer='TARGET')), 'invalid_start')

    def test_missing_intermediate_does_not_pass_split(self):
        self.assertNotEqual(self.check(clicked=None), 'matched')

    def test_missing_marker_is_not_zero(self):
        for key in START:
            self.assertNotEqual(self.check(initial={k:v for k,v in START.items() if k!=key}), 'matched')

    def test_each_final_marker_is_required(self):
        for key in ('target_match','first','focus','target_empty','guard_clean','guard_empty','target_down'):
            self.assertNotEqual(self.check(final={k:v for k,v in END.items() if k!=key}), 'matched')

    def test_repaired_guard_or_lost_first_does_not_pass(self):
        for bad in [dict(guard_clean=False),dict(first='FAIL'),dict(target_down=2)]:
            self.assertNotEqual(self.check(final=dict(END, **bad)), 'matched')

    def test_refusal_requires_positive_press_and_no_text(self):
        stayed = dict(CLICK, focus='GUARD')
        self.assertEqual(self.check(negative=True, clicked=stayed, final=stayed, sent=False), 'withheld')
        for bad in [dict(sent=True),dict(arm='B'),dict(clicked=dict(stayed,target_down=False))]:
            params=dict(negative=True,clicked=stayed,final=stayed,sent=False)
            self.assertNotEqual(self.check(**(params | bad)), 'withheld')
