"""Synthetic DSH V4 rows only. Run: python3 -m unittest discover -s scripts."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import dsh_client_spans as mod

SID = 'fb8077f3-3f2f-46da-935d-b48859bf61c7'
SECRET = 'PRIVATE_FIXTURE_DO_NOT_PRINT'


@unittest.skipUnless(shutil.which('zstd'), 'zstd CLI required')
class ExportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        # Synthetic supported namespace, independent of the checkout's real name.
        cwd = mock.patch.object(Path, 'cwd', return_value=Path('/example/safe-workspace'))
        cwd.start(); self.addCleanup(cwd.stop)
        self.file = self.home / 'sessions' / ('--' + str(Path.cwd()).strip('/').replace('/', '-') + '--') / SID / 'session.v4.jsonl.zstd'
        self.file.parent.mkdir(parents=True)
        env = mock.patch.dict(os.environ, {'DSH_HOME': str(self.home)}); env.start(); self.addCleanup(env.stop)
        self.header = dict(type='session', version=4, id=SID, createdAt=10, cwd=str(Path.cwd()), isSeeded=False)
        self.events = [(20, 'step/start', 0), (24, 'assistant/attempt', 0), (30, 'assistant/message', 0),
                       (31, 'tool/call', 0), (40, 'tool/result', 0), (42, 'step/end', 0),
                       (60, 'step/start', 1), (70, 'assistant/message', 1), (71, 'step/end', 1)]

    def pack(self, patch_row=None):
        rows = [self.header] + [dict(seq=i,time=t,type=k,data=dict(step=s,turn=1,content=SECRET))
                                for i,(t,k,s) in enumerate(self.events)]
        for n in getattr(self, 'interrupted', []):
            rows[n+1]['data']['interrupted'] = True
        texts = [json.dumps(r) for r in rows]
        if patch_row is not None:
            index, old, new = patch_row
            self.assertEqual(texts[index].count(old), 1)
            texts[index] = texts[index].replace(old, new)
        self.file.write_bytes(subprocess.run(['zstd', '-qc'], input=('\n'.join(texts)+'\n').encode(),
                                              stdout=subprocess.PIPE, check=True).stdout)

    def run_cli(self, lo=20, hi=70, file=None, sid=SID, relative=False):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = mod.main(['--session-file',str(file or self.file),'--session-id',sid,
                           '--start-ms',str(lo),'--end-ms',str(hi)] + (['--relative-to-start'] if relative else []))
        self.assertNotIn(SECRET, out.getvalue()+err.getvalue()); self.assertNotIn(SID, out.getvalue()+err.getvalue())
        return rc, out.getvalue(), err.getvalue()

    def reject(self, **kw):
        rc, out, err = self.run_cli(**kw); self.assertNotEqual(rc, 0); self.assertEqual(out, ''); self.assertTrue(err)

    def test_anonymous_only_after_two_real_endpoints(self):
        self.pack(); rc, out, _ = self.run_cli(); self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out), dict(start_ms=20,end_ms=70,spans=[
            dict(kind='assistant_cycle',start_ms=20,end_ms=30),dict(kind='assistant_cycle',start_ms=60,end_ms=70)]))

    def test_relative_endpoints_use_requested_origin_not_first_return(self):
        self.pack()
        rc, out, err = self.run_cli(lo=25, hi=71, relative=True)
        self.assertEqual(rc, 0)
        self.assertIn('boundary: 1', err)
        self.assertEqual(json.loads(out), dict(start_ms=0, end_ms=46, spans=[
            dict(kind='assistant_cycle', start_ms=35, end_ms=45)]))

    def test_crossing_either_bound_never_creates_artificial_endpoints(self):
        self.pack()
        for lo, hi, skipped in [(25, 65, 2), (25, 40, 1), (50, 65, 1), (22, 28, 1)]:
            rc, out, err = self.run_cli(lo=lo,hi=hi)
            self.assertEqual(rc, 0); self.assertEqual(json.loads(out)['spans'], [])
            self.assertIn(f'boundary: {skipped}', err)

    def test_failed_step_is_not_a_completed_assistant_cycle(self):
        self.events.pop(2); self.pack(); rc,out,err=self.run_cli(); self.assertEqual(rc,0)
        self.assertEqual(len(json.loads(out)['spans']),1); self.assertTrue(err)

    def test_interrupted_messages_are_not_successful_cycles(self):
        self.interrupted = [2]; self.pack()
        rc, out, err = self.run_cli(); self.assertEqual(rc, 0)
        self.assertEqual(len(json.loads(out)['spans']), 1); self.assertTrue(err)

    def test_pending_write_or_missing_return_is_not_full_coverage(self):
        # First the clock has passed hi but the in-window step is still open;
        # then even the requested right boundary has not been persisted yet.
        self.events = self.events[:7]+[(68,'assistant/attempt',1)]; self.pack(); self.reject(hi=65)
        self.events = self.events[:-1]; self.pack(); self.reject(hi=65)

    def test_wrong_scope_or_seed_rejected(self):
        self.pack(); self.reject(sid='../../other'); self.reject(lo=1); self.reject(lo=71)
        for k,val in [('cwd','/elsewhere'),('id',SECRET),('isSeeded',True),('version',3)]:
            with mock.patch.dict(self.header,{k:val}):
                self.pack(); self.reject()

    def test_duplicate_projection_keys_reject_entire_export(self):
        # Both parsers accept the syntax, but can choose different occurrences.
        # Message row 8 is AFTER the first real cycle: no partial stdout on error.
        cases = [(0, '"isSeeded": false', r'"isSeeded": false,"is\u0053eeded":true'),
                 (0, '"id":', r'"id":"' + SID + r'","\u0069d":'),
                 (8, '"time": 70', r'"time":70,"\u0074ime":69'),
                 (8, '"seq": 7', '"seq":7,"seq":9'),
                 (8, '"type": "assistant/message"', r'"type":"assistant/message","t\u0079pe":"tool/call"'),
                 (8, '"data":', r'"data":{"turn":1,"step":1},"\u0064ata":'),
                 (8, '"turn": 1', '"turn":1,"turn":2'),
                 (8, '"step": 1', r'"step":1,"\u0073tep":2'),
                 (8, '"step": 1', r'"interrupted":false,"interru\u0070ted":true,"step":1')]
        for index, old, new in cases:
            with self.subTest(index=index, field=old):
                self.pack((index, old, new))
                self.reject(relative=True)

    def test_only_projection_metadata_is_considered(self):
        self.pack((8, '"step": 1', r'"step":1,"interru\u0070ted":true,"payload":{"step":1,"step":2}'))
        rc, out, err = self.run_cli()
        self.assertEqual(rc, 0)
        self.assertEqual(len(json.loads(out)['spans']), 1)
        self.assertIn('unobserved: 1', err)

    def test_unsupported_workspace_namespace_is_not_guessed(self):
        # Even if a lookalike directory exists at the naive string substitution.
        for name in ('work space', '工作区'):
            cwd = Path('/example', name)
            lookalike = self.home / 'sessions' / ('--example-' + name + '--') / SID / self.file.name
            lookalike.parent.mkdir(parents=True)
            lookalike.touch()
            with mock.patch.object(Path, 'cwd', return_value=cwd), self.assertRaises(ValueError):
                mod.source_path(lookalike, SID)

    def test_bad_cli_argument_does_not_echo_input(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as ex:
            mod.main(['--start-ms', SECRET])
        self.assertEqual(ex.exception.code, 2)
        self.assertNotIn(SECRET, err.getvalue())

    def test_corrupt_including_truncated_frame_and_wrong_pair(self):
        self.pack(); self.file.write_bytes(self.file.read_bytes()[:-1]); self.reject()
        self.events[2] = (30,'assistant/message',7); self.pack(); self.reject()
        self.events[2] = (19,'assistant/message',0); self.pack(); self.reject()

    def test_size_bound_and_symlink(self):
        self.pack()
        with mock.patch.object(mod,'MAX_EXPANDED',100): self.reject()
        target=self.home/'other'; self.file.rename(target); self.file.symlink_to(target); self.reject()


if __name__=='__main__':
    unittest.main()
