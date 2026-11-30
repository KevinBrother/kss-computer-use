"""Run with python3 -B; only the two compiled executables live in tempdir."""
import json
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def chunk(kind, data):
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))


@unittest.skipUnless(sys.platform == 'darwin', 'requires macOS Vision and Swift')
class FrameCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.exe = Path(cls.temp.name, 'frame-check')
        fixture = Path(cls.temp.name, 'fixture')
        subprocess.run(['swiftc', ROOT / 'tests/fixture.swift', '-o', fixture], check=True)
        cls.png = subprocess.check_output([fixture])
        # No absent binary or stale cached build may be mistaken for a green test.
        assert (ROOT / 'main.swift').is_file(), 'missing frame-check implementation'
        subprocess.run(['swiftc', '-O', ROOT / 'main.swift', '-o', cls.exe], check=True)

    def run_cli(self, args, data):
        return subprocess.run([self.exe, *args], input=data, capture_output=True, timeout=30)

    def test_real_vision(self):
        r = self.run_cli(['ＲＥＡＤＹ   now', '上传视频', 'Duplicate', 'Ready', 'absent'], self.png)
        self.assertEqual(r.returncode, 0, r.stderr)
        reply = json.loads(r.stdout)
        self.assertEqual(set(reply), {'status', 'matches'})
        self.assertEqual(reply['status'], 'ok')
        hits = reply['matches']
        self.assertEqual([h['index'] for h in hits], list(range(5)))
        self.assertEqual([h['matched'] for h in hits], [True, True, True, False, False])
        self.assertEqual(hits[2:], [dict(index=i, matched=i == 2, ambiguous=i == 2) for i in range(2, 5)])
        for hit, left, top in [(hits[0], 40, 45), (hits[1], 680, 500)]:
            self.assertEqual(set(hit), {'index', 'matched', 'ambiguous', 'box'})
            self.assertIs(hit['ambiguous'], False)
            x, y, w, h = hit['box']
            self.assertLess(abs(x-left), 20)
            self.assertLess(abs(y-top), 30)
            self.assertTrue(80 < w < 300 and 15 < h < 60)
        for text in ['private', 'sentinel', 'duplicate', 'ready', '上传视频']:
            self.assertNotIn(text, (r.stdout + r.stderr).decode().casefold())

    def expect_error(self, args, data, code):
        r = self.run_cli(args, data)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(json.loads(r.stdout), {'status': 'error', 'code': code})

    def test_invalid_expectations(self):
        for args in [[], ['  '], ['x' * 65], ['a\nb'], ['x'] * 17, ['Ａ', 'a']]:
            with self.subTest(args=args):
                self.expect_error(args, b'', 'invalid_expectations')

    def test_bad_png(self):
        for data in [b'', b'not png', self.png[:-8], self.png + b'suffix']:
            with self.subTest(size=len(data)):
                self.expect_error(['OK'], data, 'invalid_png')

    def test_oversize(self):
        for w, h in [(8193, 1), (4097, 4097)]:
            image = self.png[:8] + chunk(b'IHDR', struct.pack('>II', w, h) + self.png[24:29]) + self.png[33:]
            self.expect_error(['OK'], image, 'input_limit')
        self.expect_error(['OK'], b'x' * (16 * 1024**2 + 1), 'input_limit')

    def test_corrupt_chunks(self):
        header = self.png[:33]
        for data in [header[:-1] + bytes([header[-1] ^ 1]) + self.png[33:],
                     header + b'\xff' * 4 + b'IDAT' + b'\0' * 4,
                     header + chunk(b'IDAT', b'broken') + chunk(b'IEND', b'')]:
            self.expect_error(['OK'], data, 'invalid_png')

    def test_metadata_is_not_recognized_text(self):
        # Plain white pixels with a non-pixel text chunk; only visible text counts.
        image = (self.png[:8] + chunk(b'IHDR', struct.pack('>IIBBBBB', 200, 100, 8, 0, 0, 0, 0))
                 + chunk(b'tEXt', b'Title\0Private Sentinel')
                 + chunk(b'IDAT', zlib.compress((b'\0' + b'\xff' * 200) * 100)) + chunk(b'IEND', b''))
        r = self.run_cli(['Private Sentinel'], image)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(json.loads(r.stdout), dict(status='ok', matches=[dict(index=0, matched=False, ambiguous=False)]))

    def test_animation_rejected(self):
        image = self.png[:33] + chunk(b'acTL', struct.pack('>II', 1, 0)) + self.png[33:]
        self.expect_error(['OK'], image, 'unsupported_png')


if __name__ == '__main__':
    unittest.main()
