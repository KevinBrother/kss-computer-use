"""Offline tests; the integration case uses the Rust mock, never the native backend."""
import base64
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import unittest
from unittest.mock import patch
import zlib

import observe_benchmark as bench

ROOT = Path(__file__).resolve().parents[1]
HOST_NAME = "kss-computer-use.exe" if os.name == "nt" else "kss-computer-use"
HOST = Path(os.environ.get("KSS_TEST_HOST", ROOT / "target/debug" / HOST_NAME)).resolve()


class MockHostTest(unittest.TestCase):
    def test_cli_build_identity(self):
        desc = subprocess.run([HOST, "--mock-backend", "--describe"], check=True, capture_output=True)
        doc = json.loads(desc.stdout)
        build = doc.get("build", {})
        self.assertIsInstance(build.get("executable"), str)
        self.assertTrue(HOST.samefile(build["executable"]))
        self.assertEqual(build["package_version"], doc["version"])
        self.assertIs(type(build["debug_assertions"]), bool)
        self.assertEqual(build["os"], doc["platform"])
        self.assertTrue(build["arch"])

    def test_default_is_mock_and_thirty_observations(self):
        run = subprocess.run([sys.executable, ROOT / "scripts/observe_benchmark.py",
                              "--binary", HOST, "--allow-debug"], capture_output=True)
        self.assertEqual(run.returncode, 0, json.loads(run.stdout).get("error"))
        report = json.loads(run.stdout)
        self.assertEqual(report["backend"], "mock")
        self.assertEqual((report["requested"], report["completed"]), (30, 30))
        self.assertEqual(len(report["sha256"]), 64)
        self.assertGreater(report["first_ms"], 0)
        self.assertGreaterEqual(report["p95_ms"], report["median_ms"])
        for key in (b'"data":', b'"content":', b'iVBORw0KGgo', b'observation_id'):
            self.assertNotIn(key, run.stdout + run.stderr)

    def test_one_cold_plus_thirty_warm_in_one_mock_session(self):
        run = subprocess.run([sys.executable, ROOT / "scripts/observe_benchmark.py", "--warm-samples", "30",
                              "--binary", HOST, "--allow-debug"], capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr[:500])
        report = json.loads(run.stdout)
        self.assertEqual((report["requested"], report["completed"]), (31, 31))
        for cohort, size in (("cold", 1), ("warm", 30)):
            self.assertEqual(report[cohort]["requested"], size)
            self.assertEqual(report[cohort]["completed"], size)
        self.assertEqual(report["first_ms"], report["cold"]["median_ms"])

    def test_incorrect_binary_pin_fails_before_sampling(self):
        run = subprocess.run([sys.executable, ROOT / "scripts/observe_benchmark.py",
                              "--binary", HOST, "--allow-debug", "--expect-sha256", "0" * 64],
                             capture_output=True)
        self.assertEqual(run.returncode, 1)
        report = json.loads(run.stdout)
        self.assertEqual(report["error"], "binary_sha256_mismatch")
        self.assertEqual(report["completed"], 0)

    def test_empty_pin_does_not_disable_identity_guard(self):
        run = subprocess.run([sys.executable, ROOT / "scripts/observe_benchmark.py",
                              "--binary", HOST, "--allow-debug", "--expect-sha256", ""], capture_output=True)
        self.assertEqual(run.returncode, 1)
        self.assertEqual(json.loads(run.stdout)["completed"], 0)

    def test_debug_requires_explicit_opt_in(self):
        build = json.loads(subprocess.check_output([HOST, "--mock-backend", "--describe"]))["build"]
        if not build["debug_assertions"]:
            self.skipTest("this test needs a binary compiled with debug assertions")
        run = subprocess.run([sys.executable, ROOT / "scripts/observe_benchmark.py",
                              "--binary", HOST], capture_output=True)
        self.assertEqual(run.returncode, 1)
        self.assertEqual(json.loads(run.stdout)["error"], "debug_build_refused")


def chunk(kind, data):
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))


SIGNATURE = b"\x89PNG\r\n\x1a\n"
HEADER = chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
DATA = chunk(b"IDAT", zlib.compress(b"\0RGB"))
END = chunk(b"IEND", b"")
PNG = SIGNATURE + HEADER + DATA + END


def encoded(raw):
    return base64.b64encode(raw).decode("ascii")


class SyntheticPeer(bench.Peer):
    """Exercise the real tool result parser; only replace transport."""
    def __init__(self, frames):
        super().__init__(None)
        self.frames = iter(frames)
        self.observations = 0
        self.closed = False

    async def rpc(self, method, params, notify=False):
        if method == "initialize":
            return {"protocolVersion": bench.PROTOCOL}
        if notify:
            return
        content = []
        if params["name"] == "computer_observe":
            payload, dims = next(self.frames)
            self.observations += 1
            meta = {"session_id": "sid", "observation_id": str(self.observations), "input_sequence": 0,
                    "width_px": dims[0], "height_px": dims[1]}
            content.append({"type": "image", "mimeType": "image/png", "data": payload})
        elif params["name"] == "computer_open":
            meta = {"session_id": "sid", "platform": "mock"}
        else:
            assert params["name"] == "computer_close"
            self.closed = True
            meta = {"state": "closed", "cleanup_outcome": "not_needed"}
        return {"isError": False, "content": content + [{"type": "text", "text": json.dumps(meta)}]}


class ProtocolTest(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_images_never_become_samples(self):
        bad_crc = DATA[:-1] + bytes([DATA[-1] ^ 1])
        cases = {
            "base64": (encoded(PNG) + "?private-image!", (1, 1)),
            "signature": (encoded(b"not a png"), (1, 1)),
            "truncated": (encoded(PNG[:-3]), (1, 1)),
            "bad_crc": (encoded(SIGNATURE + HEADER + bad_crc + END), (1, 1)),
            "no_IHDR": (encoded(SIGNATURE + DATA + END), (1, 1)),
            "no_IDAT": (encoded(SIGNATURE + HEADER + END), (1, 1)),
            "no_IEND": (encoded(SIGNATURE + HEADER + DATA), (1, 1)),
            "bad_zlib": (encoded(SIGNATURE + HEADER + chunk(b"IDAT", b"broken") + END), (1, 1)),
            "size_mismatch": (encoded(PNG), (2, 1)),
        }
        for name, frame in cases.items():
            with self.subTest(case=name):
                peer, samples, report = SyntheticPeer([frame]), [], {"backend": "mock", "requested": 1}
                with self.assertRaises(bench.BenchError) as caught:
                    await bench.sample(peer, samples, report)
                self.assertIn(str(caught.exception), ("invalid_base64", "invalid_png", "png_size_mismatch"))
                self.assertEqual(samples, [])
                self.assertNotIn("width_px", report)
                self.assertTrue(peer.closed)

    async def test_validation_cost_is_excluded_and_bad_warm_sample_is_not_counted(self):
        peer = SyntheticPeer([(encoded(PNG), (1, 1)), ("?private-image!", (1, 1))])
        samples, report = [], {"backend": "mock", "requested": 2}
        ticks = []
        decode = base64.b64decode

        def clock():
            ticks.append("clock")
            return len(ticks)

        def traced_decode(*args, **kwargs):
            ticks.append("decode")
            return decode(*args, **kwargs)

        with patch.object(base64, "b64decode", traced_decode), patch.object(bench.time, "perf_counter_ns", clock):
            with self.assertRaisesRegex(bench.BenchError, "^invalid_base64$"):
                await bench.sample(peer, samples, report)
        self.assertEqual(ticks, ["clock", "clock", "decode"] * 2)
        self.assertEqual(samples, [1])
        self.assertTrue(peer.closed)

    async def test_bad_backend_stops_before_first_capture_and_closes(self):
        from observe_benchmark import BenchError, sample
        calls = []

        class Peer:
            synchronized = True

            async def rpc(self, name, params, notify=False):
                return {"protocolVersion": "2024-11-05"}

            async def tool(self, name, args):
                calls.append(name)
                if name == "computer_open":
                    return {"session_id": "sid", "platform": "macos"}, None
                if name == "computer_close":
                    return {"state": "closed", "cleanup_outcome": "not_needed"}, None
                raise AssertionError("unexpected capture")

        with self.assertRaisesRegex(BenchError, "backend_mismatch"):
            await sample(Peer(), [], {"backend": "mock"})
        self.assertEqual(calls, ["computer_open", "computer_close"])


class StatisticsTest(unittest.TestCase):
    def test_warm_percentiles_exclude_slow_first_observation(self):
        from observe_benchmark import cohort_stats
        cold = 999_000_000
        warm = [i * 1_000_000 for i in range(1, 31)]
        report = cohort_stats([cold] + warm, 31)
        self.assertEqual(report["cold"], {"requested": 1, "completed": 1, "median_ms": 999, "p95_ms": 999})
        self.assertEqual(report["warm"], {"requested": 30, "completed": 30, "median_ms": 15.5, "p95_ms": 29})
        self.assertEqual(cohort_stats([cold], 31)["warm"], {"requested": 30, "completed": 0, "median_ms": None, "p95_ms": None})

    def test_uses_first_call_and_nearest_rank_p95(self):
        from observe_benchmark import statistics_ms
        samples = [30_000_000] + [i * 1_000_000 for i in range(1, 30)]
        self.assertEqual(statistics_ms(samples), {"first_ms": 30, "median_ms": 15.5, "p95_ms": 29})


if __name__ == "__main__":
    unittest.main()
