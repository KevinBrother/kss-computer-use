"""Synthetic rows only; no sessions needed: python3 -B -m unittest discover -s scripts/macos-decision"""
import contextlib
import copy
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import stream_spans as mod

SID = '12121212-1212-1212-1212-121212121212'
SECRET = '/private/PROMPT-API-KEY'


def fixture():
    header = dict(type='session', version=4, id=SID, cwd=str(Path.cwd()), createdAt=100, isSeeded=False)
    block = dict(type='tool-call', id='private-id', name='private-tool', arguments=SECRET)
    def chunk(time, **body):
        return dict(type='chunk', time=time, chunk=body)
    stream = [chunk(112, type='block-start', index=0, blockType='tool-call'),
              dict(type='tool-call-chunks', index=0, id=block['id'], name=block['name'],
                   args=[SECRET[:3], SECRET[3:6], SECRET[6:]], time0=112, dt=[2, 1]),
              chunk(116, type='block-end', index=0, block=block.copy()),
              chunk(117, type='usage', usage=dict(outputTokens=7)),
              chunk(117, type='finish', reason=dict(kind='tool-calls'))]
    def event(seq, time, kind, **data):
        return dict(seq=seq, time=time, type=kind, data=dict(turn=0, step=1, **data))
    return [header, event(0, 101, 'step/start'),
            event(1, 118, 'assistant/message', message=dict(role='assistant', content=[block]),
                  usage=dict(outputTokens=7), stream=stream),
            event(2, 119, 'tool/call', callId=block['id'], name=block['name'], arguments=SECRET)]


def extract(rows, lo=100, hi=119):
    return mod.decompose(iter(json.dumps(row) if isinstance(row, dict) else row for row in rows), SID, lo, hi)


class StreamTests(unittest.TestCase):
    def test_exact_relative_only_projection(self):
        self.assertEqual(extract(fixture()), {'samples': [dict(step_start_to_first_tool_block_ms=11,
            first_to_last_argument_fragment_ms=3, last_fragment_to_block_end_ms=1,
            block_end_to_assistant_message_ms=2, argument_fragments=3, output_tokens=7)]})

    def test_one_fragment_has_zero_observed_width(self):
        rows = fixture(); group = rows[2]['data']['stream'][1]
        group.update(args=[SECRET], dt=[])
        self.assertEqual(extract(rows)['samples'][0]['first_to_last_argument_fragment_ms'], 0)

    def test_reject_ambiguous_clocks_attempts_and_private_payload_mismatches(self):
        cases = [([0, 'cwd'], SECRET), ([0, 'isSeeded'], True), ([1, 'seq'], 1), ([3,'time'], 117),
                 ([3, 'data', 'turn'], 1), ([3, 'data', 'step'], 2), ([3,'data','callId'], SECRET),
                 ([3, 'data', 'name'], SECRET), ([3,'data','arguments'], 'different'),
                 ([2,'data','message','content',0,'id'], SECRET), ([2,'data','message','role'], 'user'),
                 ([2,'data','interrupted'], True), ([2,'data','interrupted'], 'false'),
                 ([2,'data','stream',0,'time'], 100), ([2,'data','stream',1,'time0'], 113),
                 ([2,'data','stream',1,'index'], False), ([2,'data','stream',1,'dt'], [3,-1]),
                 ([2,'data','stream',1,'dt'], [True,1]), ([2,'data','stream',1,'dt'], [0.5,1]),
                 ([2,'data','stream',1,'dt'], [3]), ([2,'data','stream',1,'dt'], [3,3]),
                 ([2,'data','stream',1,'args'], [SECRET,'','']),
                 ([2,'data','stream',2,'chunk','block','name'], SECRET),
                 ([2,'data','stream',3,'time'], 115), ([2,'data','stream',4,'time'], 119),
                 ([2,'data','stream',4,'chunk','reason','kind'], 'error'),
                 ([2,'data','usage','outputTokens'], 8)]
        for path, value in cases:
            rows = fixture(); at = rows
            for key in path[:-1]: at = at[key]
            at[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError): extract(rows)
        for index in [2,3]:
            rows = fixture(); extra = copy.deepcopy(rows[index-1]); extra.update(type='assistant/attempt'); rows.insert(index, extra)
            for i,r in enumerate(rows[1:]): r['seq']=i
            with self.subTest(insert=index), self.assertRaises(ValueError): extract(rows)
        for field in ['content','stream']:
            rows = fixture(); a = rows[2]['data']['message']['content'] if field=='content' else rows[2]['data']['stream']
            a.append(a[-1]);
            with self.subTest(extra=field), self.assertRaises(ValueError): extract(rows)

    def test_not_clipped_or_borrowed_from_outside_window(self):
        for lo, hi in [(102,119), (100,117), (100,118), (100,120)]:
            with self.subTest(lo=lo,hi=hi), self.assertRaises(ValueError): extract(fixture(),lo,hi)

    def test_second_dispatch_is_ambiguous_even_with_matching_id(self):
        rows = fixture(); duplicate = copy.deepcopy(rows[-1]); duplicate.update(seq=3,time=120)
        with self.assertRaises(ValueError): extract(rows+[duplicate],hi=120)

    def test_invalid_window_does_not_open_any_source(self):
        with patch.object(mod.base,'source_path',side_effect=AssertionError('opened')):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(mod.main(['--session-file',SECRET,'--session-id',SID,
                                           '--start-ms','120','--end-ms','119']), 2)

    def test_duplicate_escaped_keys_in_fresh_projections(self):
        for idx, old, new in [(2,'"time0":',r'"time0":112,"tim\u00650":'),
                              (2,'"outputTokens": 7',r'"outputTokens":7,"output\u0054okens":7'),
                              (3,'"callId":',r'"callId":"dup","call\u0049d":')]:
            rows = fixture(); rows[idx]=json.dumps(rows[idx]).replace(old,new,1)
            with self.subTest(key=old), self.assertRaises(ValueError): extract(rows)

    def test_cli_never_discloses_input_or_paths_even_after_first_valid_pair(self):
        rows=fixture(); rows.append(dict(type='other', seq=99, time=120, data=SECRET))
        def synthetic(_): return contextlib.nullcontext(iter(map(json.dumps,rows)))
        with patch.object(mod.base, 'source_path', return_value=Path(SECRET)), patch.object(mod.base, 'physical_rows', side_effect=synthetic):
            out,err=io.StringIO(),io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc=mod.main(['--session-file',SECRET,'--session-id',SID,'--start-ms','100','--end-ms','119'])
            self.assertEqual(rc,2); self.assertEqual(out.getvalue(),''); self.assertTrue(err.getvalue())
            for private in (SECRET,SID,'private-id','private-tool',str(Path.cwd())): self.assertNotIn(private,err.getvalue())


if __name__=='__main__': unittest.main()
