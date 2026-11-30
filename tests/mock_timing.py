"""Local stdio timing contract. Always uses --mock-backend, never the desktop."""
import argparse
import base64
import os
import re
import tempfile
import time
from pathlib import Path
from collections import Counter

from mcp_protocol import FAILURES, Host, call_tool, find_image_block, find_text_json, initialize

ENV = "KSS_COMPUTER_USE_TIMING_FILE"
FLAG = "KSS_COMPUTER_USE_TIMING"
PREFIX = "[kss-timing] "
LINE = re.compile(r"stage=([a-z_]+) duration_us=([0-9]+)(?: bytes=([0-9]+))?")
STAGES = {"capture", "scale", "inject", "settle", "stdio_queue", "tool_encode", "stdio_emit"}


def exercise(binary, path, *, flag="1", enabled=False):
    env = os.environ.copy()
    env.pop(ENV, None)
    env.pop(FLAG, None)
    if flag is not None:
        env[FLAG] = flag
    if path is not None:
        env[ENV] = str(path)
    host = Host([binary, "--mock-backend"], env=env)
    try:
        assert "result" in initialize(host)
        host.notify("notifications/initialized")
        def call(name, **arguments):
            reply = call_tool(host, "computer_" + name, arguments)
            assert not reply.get("isError", False), name
            return reply
        sid = find_text_json(call("open", max_width=32, max_height=32))["session_id"]
        observation = call("observe", session_id=sid)
        oid = find_text_json(observation)["observation_id"]
        png = find_image_block(observation)["data"]
        private = "sensitive-fixture-text"
        request = "private-regression-request"
        start = time.monotonic()
        reply = call("step", session_id=sid, based_on=oid, request_id=request,
                     action={"kind": "text_input", "method": "native", "text": private})
        elapsed = (time.monotonic() - start) * 1000
        assert find_text_json(reply)["input_outcome"] == "dispatched"
        call("close", session_id=sid)
        host.close_stdin()
        assert host.wait(5) == 0
        host._stderr_thread.join(5)
        assert not host._stderr_thread.is_alive()
        assert not FAILURES, "protocol stdout was polluted"
        stderr = host.stderr_text()
        assert all(secret not in stderr for secret in [sid, oid, private, request, png])
        assert PREFIX not in stderr, "timings must not consume stderr"
        print(f"mock step round trip: {elapsed:.1f} ms (timing enabled={enabled})")
        if not enabled:
            return
        if os.name == "posix":
            assert path.stat().st_mode & 0o077 == 0, "timing file must be private"
        rows = path.read_text(encoding="ascii").splitlines()
        counts = Counter()
        durations = {}
        for row in rows:
            assert row.startswith(PREFIX), "unexpected data in timing file"
            m = LINE.fullmatch(row[len(PREFIX):])
            assert m, "timing line exceeds the fixed schema"
            stage, us, size = m.groups()
            durations.setdefault(stage, []).append(int(us))
            counts[stage] += 1
            has_bytes = stage in {"capture", "scale", "tool_encode", "stdio_emit"}
            assert has_bytes == (size is not None), stage
            if stage == "scale":
                assert int(size) == len(base64.b64decode(png, validate=True))
        assert counts.keys() == STAGES, f"unexpected/missing timing stages: {counts}"
        assert counts["capture"] == counts["scale"] == 2, counts
        assert counts["inject"] == counts["settle"] == 1, counts
        print("mock stage durations (microseconds):", durations)
    finally:
        host.kill()


class UndrainedHost(Host):
    def _drain_stderr(self):
        pass  # Model an MCP client that never consumes stderr while the host is alive.


def undrained_exit(binary, path):
    host = UndrainedHost([binary, "--mock-backend"], env={**os.environ, ENV: str(path), FLAG: "1"})
    try:
        assert "result" in initialize(host)
        host.notify("notifications/initialized")
        # Sequential round trips exercise the writer without overflowing the ingress queue.
        for _ in range(8192):
            assert "result" in host.request("ping")
        host.close_stdin()
        assert host.wait(5) == 0, "EOF shutdown blocked by undrained timing stderr"
        assert PREFIX.encode() not in host.proc.stderr.read()
        assert path.stat().st_size > 0
    finally:
        host.kill()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", default="target/release/kss-computer-use")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        undrained_exit(args.binary, root / "backpressure.log")
        disabled = root / "disabled.log"
        for flag in (None, "0"):
            exercise(args.binary, disabled, flag=flag)
            assert not disabled.exists()
        exercise(args.binary, None)  # Old opt-in alone must not emit to stderr.
        existing = root / "existing.log"
        existing.write_bytes(b"preserve")
        exercise(args.binary, existing)
        assert existing.read_bytes() == b"preserve"
        if os.name == "posix":
            link = root / "symlink"
            link.symlink_to(disabled)
            exercise(args.binary, link)
            assert not disabled.exists()
        exercise(args.binary, root / "timing.log", enabled=True)
