#!/usr/bin/env python3
"""Measure one cold MCP observe and subsequent warm observes. Mock by default; never send input."""
import argparse
import asyncio
import base64
import binascii
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import struct
import time
import zlib

COUNT = 30
BOUNDS = {"max_width": 1366, "max_height": 768}
PROTOCOL = "2024-11-05"
FRAME_LIMIT = 64 * 1024 * 1024
TIMEOUT = 45
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BINARY = ROOT / "target/release" / ("kss-computer-use.exe" if os.name == "nt" else "kss-computer-use")


class BenchError(Exception):
    """Only locally defined error codes, never peer-supplied text."""


def require(condition, code):
    if not condition:
        raise BenchError(code)


def validate_png(encoded, dims):
    """Check the host's non-interlaced PNG in memory, after timing the RPC."""
    try:
        png = memoryview(base64.b64decode(encoded, validate=True))
    except (ValueError, binascii.Error):
        raise BenchError("invalid_base64") from None
    require(png[:8] == b"\x89PNG\r\n\x1a\n", "invalid_png")
    offset = 8
    compressed = bytearray()
    seen_idat = ended_idat = palette = False
    stride = None
    while offset + 12 <= len(png):
        size, kind = struct.unpack_from(">I4s", png, offset)
        start = offset + 8
        end = start + size
        require(end + 4 <= len(png), "invalid_png")
        crc, = struct.unpack_from(">I", png, end)
        require(zlib.crc32(png[offset + 4:end]) == crc, "invalid_png")
        offset = end + 4
        if stride is None:
            require(kind == b"IHDR" and size == 13, "invalid_png")
            w, h, depth, color, compression, filtering, interlace = struct.unpack_from(">IIBBBBB", png, start)
            require((w, h) == dims, "png_size_mismatch")  # dims already bounded by the request
            depths = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
            require(depth in depths.get(color, ()) and (compression, filtering, interlace) == (0, 0, 0),
                    "invalid_png")
            channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color]
            stride = 1 + (w * channels * depth + 7) // 8
        elif kind == b"IDAT":
            require(not ended_idat and (color != 3 or palette), "invalid_png")
            seen_idat = True
            compressed.extend(png[start:end])
        elif kind == b"IEND":
            require(size == 0 and offset == len(png) and compressed, "invalid_png")
            break
        elif kind == b"PLTE":
            require(not palette and not seen_idat and color not in (0, 4) and size % 3 == 0
                    and 0 < size <= 3 * (2 ** depth if color == 3 else 256), "invalid_png")
            palette = True
        else:
            # Allow ancillary chunks (e.g. color profiles), but no unknown critical chunks.
            require(kind.isalpha() and kind[:1].islower() and kind[2:3].isupper(), "invalid_png")
            ended_idat = seen_idat
    else:
        raise BenchError("invalid_png")  # missing/truncated IEND

    expected = stride * h
    stream = zlib.decompressobj()
    try:
        rows = stream.decompress(compressed, expected + 1)
    except zlib.error:
        raise BenchError("invalid_png") from None
    require(len(rows) == expected and stream.eof and not stream.unused_data
            and all(f <= 4 for f in rows[::stride]), "invalid_png")


def statistics_ms(samples):
    if not samples:
        return {k: None for k in ("first_ms", "median_ms", "p95_ms")}
    ordered = sorted(samples)
    return {k: round(v / 1e6, 3) for k, v in (
        ("first_ms", samples[0]), ("median_ms", statistics.median(ordered)),
        ("p95_ms", ordered[math.ceil(len(ordered) * .95) - 1]))}


def cohort_stats(samples, requested):
    def summarize(values, target):
        stats = statistics_ms(values)
        return {"requested": target, "completed": len(values),
                "median_ms": stats["median_ms"], "p95_ms": stats["p95_ms"]}
    return {"cold": summarize(samples[:1], 1), "warm": summarize(samples[1:], requested - 1)}


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


async def preflight(path, args, report):
    digest = sha256(path)
    report.update(executable=str(path), sha256=digest)
    require(args.expect_sha256 is None or args.expect_sha256.lower() == digest, "binary_sha256_mismatch")
    # No native resources: this exits inside CLI dispatch, before worker/lock creation.
    proc = await asyncio.create_subprocess_exec(str(path), "--describe", "--mock-backend",
                                               stdin=asyncio.subprocess.DEVNULL,
                                               stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    raw, _ = await asyncio.wait_for(proc.communicate(), TIMEOUT)
    require(proc.returncode == 0, "describe_failed")
    build = json.loads(raw).get("build", {})
    require(isinstance(build.get("executable"), str) and path.samefile(build["executable"]), "wrong_executable")
    debug = build.get("debug_assertions")
    require(type(debug) is bool, "missing_build_identity")
    report["debug_assertions"] = debug
    for key in ("package_version", "arch", "os"):
        value = build.get(key)
        require(isinstance(value, str) and 0 < len(value) <= 64 and value.isascii()
                and all(c.isalnum() or c in "._+-" for c in value), "missing_build_identity")
        report[key] = value
    require(not debug or args.allow_debug, "debug_build_refused")


class Peer:
    def __init__(self, proc):
        self.proc = proc
        self.serial = 0
        self.synchronized = True

    async def rpc(self, method, params, notify=False):
        request = {"jsonrpc": "2.0", "method": method, "params": params}
        self.serial += 1
        if not notify:
            request["id"] = self.serial
        self.synchronized = False
        self.proc.stdin.write(json.dumps(request).encode() + b"\n")
        await self.proc.stdin.drain()
        if notify:
            self.synchronized = True
            return
        frame = json.loads(await self.proc.stdout.readline())
        require(frame.get("jsonrpc") == "2.0" and type(frame.get("id")) is int
                and frame["id"] == self.serial, "unexpected_rpc_frame")
        self.synchronized = True
        require("error" not in frame and isinstance(frame.get("result"), dict), "rpc_failed")
        return frame["result"]

    async def tool(self, name, args):
        require(name in ("computer_open", "computer_observe", "computer_close"), "unexpected_tool")
        result = await asyncio.wait_for(self.rpc("tools/call", {"name": name, "arguments": args}), TIMEOUT)
        require(result.get("isError") is False, "tool_failed")
        content = result["content"]
        texts = [item["text"] for item in content if item.get("type") == "text"]
        images = [item for item in content if item.get("type") == "image"]
        require(len(texts) == 1 and len(images) == int(name == "computer_observe"), "invalid_tool_content")
        if images:
            require(images[0].get("mimeType") == "image/png" and isinstance(images[0].get("data"), str)
                    and images[0]["data"], "missing_png")
        return json.loads(texts[0]), images[0]["data"] if images else None


async def sample(peer, samples, report):
    initialized = await asyncio.wait_for(peer.rpc("initialize", {
        "protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": {"name": "observe-bench", "version": "1"}}), TIMEOUT)
    require(initialized.get("protocolVersion") == PROTOCOL, "unsupported_protocol")
    await peer.rpc("notifications/initialized", {}, notify=True)
    opened, _ = await peer.tool("computer_open", {"display": {"kind": "primary"}, **BOUNDS})
    sid = opened.get("session_id")
    require(isinstance(sid, str) and sid, "invalid_session")
    try:
        expected = "mock" if report["backend"] == "mock" else report["os"]
        require(opened.get("platform") == expected, "backend_mismatch")
        obs_ids = set()
        for _ in range(report["requested"]):
            start = time.perf_counter_ns()
            meta, data = await peer.tool("computer_observe", {"session_id": sid})
            elapsed = time.perf_counter_ns() - start
            obs = meta.get("observation_id")
            require(meta.get("session_id") == sid and isinstance(obs, str) and obs and obs not in obs_ids,
                    "observation_provenance")
            require(type(meta.get("input_sequence")) is int and meta["input_sequence"] == 0, "unexpected_input")
            dims = (meta.get("width_px"), meta.get("height_px"))
            require(all(type(v) is int and 0 < v <= bound for v, bound in zip(dims, BOUNDS.values())), "invalid_size")
            validate_png(data, dims)
            del data
            if samples:
                require(dims == (report["width_px"], report["height_px"]), "image_size_changed")
            report["width_px"], report["height_px"] = dims
            obs_ids.add(obs)
            samples.append(elapsed)
    finally:
        if peer.synchronized:
            closed, _ = await peer.tool("computer_close", {"session_id": sid})
            require(closed.get("state") == "closed" and closed.get("cleanup_outcome") in ("released", "not_needed"),
                    "close_failed")


async def benchmark(args):
    samples = []
    report = {"backend": "desktop" if args.desktop else "mock", "requested": 1 + args.warm_samples, **BOUNDS}
    try:
        path = args.binary.resolve(strict=True)
        await preflight(path, args, report)
        proc = await asyncio.create_subprocess_exec(str(path), *([] if args.desktop else ["--mock-backend"]),
                                                   stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                                                   stderr=asyncio.subprocess.DEVNULL, limit=FRAME_LIMIT)
        try:
            await sample(Peer(proc), samples, report)
        finally:
            proc.stdin.close()  # EOF releases our stdio host; never signal another process.
            require(await asyncio.wait_for(proc.wait(), TIMEOUT) == 0, "host_exit_failed")
        require(sha256(path) == report["sha256"], "binary_changed_during_run")
    except BenchError as e:
        report["error"] = str(e)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, asyncio.TimeoutError):
        report["error"] = "transport_or_metadata_failure"  # never print exception content
    report.update(completed=len(samples), **statistics_ms(samples), **cohort_stats(samples, report["requested"]))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=DEFAULT_BINARY, help="exact host executable; no PATH fallback")
    parser.add_argument("--allow-debug", action="store_true", help="explicit debug comparison only")
    parser.add_argument("--expect-sha256", help="refuse to launch a different artifact")
    parser.add_argument("--desktop", action="store_true", help="capture the real primary display (operator consent required)")
    parser.add_argument("--warm-samples", type=int, default=COUNT - 1, metavar="N",
                        help="sequential observations after a single cold observe (default: 29; use 30 for 1+30)")
    args = parser.parse_args()
    if args.warm_samples < 1:
        parser.error("--warm-samples must be positive")
    report = asyncio.run(benchmark(args))
    print(json.dumps(report, ensure_ascii=True))
    return int("error" in report)


if __name__ == "__main__":
    raise SystemExit(main())
