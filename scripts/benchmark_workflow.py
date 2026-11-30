#!/usr/bin/env python3
"""Compare four MCP keyboard workflows. Mock ONLY: no desktop lease or OS input.

Usage (Python 3.8+, stdlib; supply trusted kss host binaries):
  python3 scripts/benchmark_workflow.py --self-test
  python3 scripts/benchmark_workflow.py --original-dir /path/to/stages --samples 10
  python3 scripts/benchmark_workflow.py --original-dir /path/to/stages \
      --groups old-debug old-release --samples 3
  python3 scripts/benchmark_workflow.py --new-release target/release/kss-computer-use \
      --groups new-release batch-release --samples 3

The stage directory contains original-debug and original-release. The same NEW
release binary runs both new policies. No build, GUI option, or native fallback.
One task: cmd+l, type about:blank, tap Enter; all input goes to a memory-only
backend, not an actual address bar. A real MultiPost check is a separate,
explicitly authorized task with a verified target; these results cannot prove
navigation, task success, model turns, or native/remote latency.
"""

import argparse
from collections import Counter, defaultdict
from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import queue
import statistics
import subprocess
import sys
import threading
import time


ACTIONS = ({'kind': 'key_chord', 'modifiers': ['cmd'], 'key': 'l'},
           {'kind': 'text_input', 'text': 'about:blank'},
           {'kind': 'key_hold', 'key': 'enter', 'duration_ms': 0})
GROUPS = ('old-debug', 'old-release', 'new-release', 'batch-release')
NEW_RELEASE = Path(__file__).resolve().parents[1] / 'target/release/kss-computer-use'


def elapsed_ms(start):
    return (time.perf_counter() - start) * 1000


def identity(path, group):
    debug = group == 'old-debug'
    desc = json.loads(subprocess.run([path, '--mock-backend', '--describe'], timeout=10,
                                     stdout=subprocess.PIPE, check=True).stdout)
    if desc.get('backend') != 'mock':
        raise ValueError('host failed --describe mock preflight')
    build = desc.get('build', {})
    if group in ('new-release', 'batch-release') and 'debug_assertions' not in build:
        raise ValueError('candidate does not report build identity')
    if 'debug_assertions' in build and build['debug_assertions'] is not debug:
        raise ValueError(f'unexpected debug_assertions in {path}')
    digest = hashlib.sha256()
    with path.open('rb') as binary:
        for block in iter(lambda: binary.read(1048576), b''):
            digest.update(block)
    return dict(binary=str(path), sha256=digest.hexdigest(), version=desc['version'],
                debug_assertions=build.get('debug_assertions'), platform=desc['platform'])


class Client:
    def __init__(self, proc):
        self.proc = proc
        self.seq = 0
        self.lines = queue.Queue()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        try:
            for line in self.proc.stdout:
                self.lines.put(line)
        finally:
            self.lines.put(None)

    def send(self, **message):
        frame = json.dumps(dict(jsonrpc='2.0', **message)).encode() + b'\n'
        self.proc.stdin.write(frame)
        self.proc.stdin.flush()

    def request(self, method, params):
        self.seq += 1
        self.send(id=self.seq, method=method, params=params)
        deadline = time.monotonic() + 30
        while True:
            try:
                raw = self.lines.get(timeout=max(0, deadline - time.monotonic()))
            except queue.Empty:
                raise TimeoutError(f'{method} timed out; no retries') from None
            if raw is None:
                raise RuntimeError(f'host exited during {method}')
            reply = json.loads(raw)
            if 'id' not in reply and 'method' in reply:
                continue  # MCP notification, not our response
            if reply.get('id') != self.seq or 'result' not in reply:
                raise RuntimeError(f'{method}: invalid JSON-RPC response')
            return reply['result']

    def tool(self, name, **args):
        result = self.request('tools/call', {'name': 'computer_' + name, 'arguments': args})
        content = result['content']
        meta = json.loads(next(block['text'] for block in content if block['type'] == 'text'))
        if result.get('isError') or meta.get('is_error'):
            code = (meta.get('error') or {}).get('code', 'tool_error')
            raise RuntimeError(f'computer_{name}: {code}; no retries')
        images = [b for b in content if b['type'] == 'image']
        if any(b.get('mimeType') != 'image/png' or not b.get('data') for b in images):
            raise ValueError(f'computer_{name}: missing PNG payload')
        return meta, len(images)


@contextmanager
def mock_host(path):
    with subprocess.Popen([path, '--mock-backend'], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        client = Client(proc)
        try:
            client.request('initialize', {'protocolVersion': '2024-11-05', 'capabilities': {},
                                          'clientInfo': {'name': 'workflow-bench', 'version': '1'}})
            client.send(method='notifications/initialized')
            desc, _ = client.tool('describe')
            if desc.get('platform') != 'mock':
                raise RuntimeError('refusing open: MCP platform is not mock')
            yield client
        finally:
            try:
                proc.stdin.close()
                proc.wait(timeout=5)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                client.reader.join()
        if proc.returncode:
            raise RuntimeError(f'mock host exited with code {proc.returncode}')


def workflow(client, group):
    """Measure one open→close session, using the latest returned observation."""
    if group not in GROUPS:
        raise ValueError('unknown workflow')
    counts = dict(opens=0, closes=0, steps=0, actions=0, observes=0, images=0)
    times = defaultdict(list)

    def call(name, **kwargs):
        tick = time.perf_counter()
        meta, images = client.tool(name, **kwargs)
        times[name].append(elapsed_ms(tick))
        counts[name + 's'] += 1
        counts['images'] += images
        if images != int(name in ('step', 'observe')):
            raise ValueError(f'{name}: unexpected number of returned images: {images}')
        return meta

    def basis(obs):
        if not obs.get('observation_id') or obs.get('surface_id') != 'mock-surface':
            raise ValueError('refusing input: missing mock observation')
        return obs['observation_id']

    start = time.perf_counter()
    opened = call('open')
    sid = opened['session_id']
    try:
        if opened.get('platform') != 'mock':
            raise ValueError('refusing input: session platform is not mock')
        latest = basis(call('observe', session_id=sid))
        batched = group == 'batch-release'
        steps = [{'kind': 'batch', 'actions': list(ACTIONS)}] if batched else ACTIONS
        for i, action in enumerate(steps):
            record = call('step', session_id=sid, request_id=f'wf-{i}', based_on=latest, action=action)
            if (record.get('input_outcome') != 'dispatched' or record.get('observation_outcome') != 'available'
                    or record.get('cleanup_outcome') not in ('not_needed', 'released')):
                raise ValueError('step did not return a clean mock dispatch and observation')
            if batched:
                items = [(r.get('index'), r.get('input_outcome')) for r in record.get('batch_items', [])]
                if items != list(enumerate(['dispatched'] * len(ACTIONS))):
                    raise ValueError('batch did not report every item dispatched in order')
            counts['actions'] += len(ACTIONS) if batched else 1
            latest = basis(record['observation'])
            if group in ('old-debug', 'old-release'):
                latest = basis(call('observe', session_id=sid))
    finally:
        closed = call('close', session_id=sid)
        if closed.get('state') != 'closed' or closed.get('cleanup_outcome') != 'released':
            raise ValueError('close did not report clean release')
    times['open_to_close'].append(elapsed_ms(start))
    return {'counts': counts, 'times': times}


def summarize(values):
    ordered = sorted(values)
    return dict(n=len(values), total_ms=round(sum(values), 3),
                p50_ms=round(statistics.median(ordered), 3),
                p95_ms=round(ordered[math.ceil(.95 * len(ordered)) - 1], 3))


def run_group(group, path, n):
    tick = time.perf_counter()
    artifact = identity(path, group)
    totals = Counter()
    times = defaultdict(list)
    with mock_host(path) as client:
        for _ in range(n):
            sample = workflow(client, group)
            totals.update(sample['counts'])
            for metric, measurements in sample['times'].items():
                times[metric].extend(measurements)
    return dict(group=group, artifact=artifact, samples=n, counts_total=dict(totals),
                timing={key: summarize(v) for key, v in times.items()},
                group_wall_ms=round(elapsed_ms(tick), 3))



def self_test():
    """Exercise the client orchestration; fake timings are NOT benchmark data."""
    class Probe:
        def __init__(self):
            self.actions = []
            self.calls = []
            self.frame = 0

        def tool(self, name, **args):
            self.calls.append(name)
            if name == 'open':
                return {'session_id': 's', 'platform': 'mock'}, 0
            assert args['session_id'] == 's'
            if name == 'close':
                return {'state': 'closed', 'cleanup_outcome': 'released'}, 0
            previous = str(self.frame)
            self.frame += 1
            obs = {'observation_id': str(self.frame), 'surface_id': 'mock-surface'}
            if name == 'observe':
                return obs, 1
            assert name == 'step' and args['based_on'] == previous
            action = args['action']
            items = action['actions'] if action['kind'] == 'batch' else [action]
            self.actions.extend(items)
            return {'input_outcome': 'dispatched', 'observation_outcome': 'available',
                    'cleanup_outcome': 'not_needed', 'observation': obs,
                    'batch_items': [{'index': i, 'input_outcome': 'dispatched'}
                                    for i in range(len(items))]}, 1

    expected = {'old-debug': (3, 4, 7), 'old-release': (3, 4, 7),
                'new-release': (3, 1, 4), 'batch-release': (1, 1, 2)}
    for group, (steps, observes, images) in expected.items():
        probe = Probe()
        sample = workflow(probe, group)
        assert probe.actions == list(ACTIONS)
        assert probe.calls.count('step') == steps and probe.calls.count('observe') == observes
        assert sample['counts'] == dict(opens=1, closes=1, steps=steps, actions=3,
                                        observes=observes, images=images)
        assert probe.calls[0] == 'open' and probe.calls[-1] == 'close'
    print('PASS: 4 policies; identical ordered input; fresh basis; expected RPC/image counts')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--original-dir', type=Path, help='directory of archived original-debug and original-release')
    parser.add_argument('--new-release', type=Path, default=NEW_RELEASE, help='new release host (not the remote client)')
    parser.add_argument('--groups', choices=GROUPS, nargs='+', default=GROUPS)
    parser.add_argument('--samples', type=int, default=5, help='fresh sessions per group (default: 5)')
    parser.add_argument('--self-test', action='store_true', help='check equivalent actions and expected counts without binaries')
    args = parser.parse_args()
    if args.self_test:
        if not __debug__:
            parser.error('--self-test requires Python without -O')
        self_test()
        return
    if args.samples < 1 or len(set(args.groups)) != len(args.groups):
        parser.error('samples must be positive and groups unique')
    stages = {}
    for group in args.groups:
        if group.startswith('old-'):
            if args.original_dir is None:
                parser.error('--original-dir required for old stages')
            path = args.original_dir / group.replace('old-', 'original-')
        else:
            path = args.new_release
        if not path.is_file():
            parser.error(f'missing host for {group}: {path}')
        stages[group] = path.resolve()
    tick = time.perf_counter()
    reports = [run_group(group, path, args.samples) for group, path in stages.items()]
    print(json.dumps(dict(backend='mock only', topology='local Python -> stdio MCP host -> in-process Rust mock; '
                          'one sequential server per group, one session per sample, no remote relay or desktop',
                          scope='No model calls, application success checks, or real MultiPost verification.',
                          timings='ms; p50=median, p95=nearest rank. No warm-up. open_to_close includes all workflow RPCs. '
                                  'Group wall also includes identity preflight/hash, process startup, handshake and exit.',
                          actions=list(ACTIONS), groups=reports, total_wall_ms=round(elapsed_ms(tick), 3)), indent=2))


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, ValueError, OSError, KeyError, StopIteration, subprocess.SubprocessError) as exc:
        sys.exit(f'benchmark aborted; no comparison reported: {exc}')
