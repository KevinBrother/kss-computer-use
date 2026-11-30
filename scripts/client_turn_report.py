#!/usr/bin/env python3
"""Partition a single client's measured wall time; accepts anonymous interval files only."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

KINDS = ('mcp', 'ocr', 'model_request')
MAX_BYTES = 4 * 1024 * 1024


def check(condition):
    if not condition:
        raise ValueError('invalid anonymous timing trace')


def adjacent_gaps(intervals, phase):
    # OCR is deliberately ignored for adjacency; the resulting gap can include OCR.
    label = 'cycle' if phase == 'assistant_cycle' else 'request'
    names = {('mcp', phase): f'mcp_end_to_{label}_start',
             (phase, 'mcp'): f'{label}_end_to_mcp_start'}
    gaps = {name: [] for name in names.values()}
    clusters = []
    for a, b, k in sorted(intervals):
        if k == 'ocr' or a == b:
            continue
        if clusters and a < clusters[-1][1]:
            clusters[-1][1] = max(b, clusters[-1][1])
            clusters[-1][2] = None
        else:
            clusters.append([a, b, k])
    for left, right in zip(clusters, clusters[1:]):
        name = names.get((left[2], right[2]))
        if name:
            gaps[name].append(right[0] - left[1])
    return gaps


def summarize(traces):
    check(1 <= len(traces) <= len(KINDS))
    window, streams, intervals = None, set(), []
    for t in traces:
        check(isinstance(t, dict) and set(t) == {'start_ms', 'end_ms', 'spans'})
        a, b = t['start_ms'], t['end_ms']
        check(type(a) is int and type(b) is int and 0 <= a < b)
        check(window is None or window == (a, b))
        window = a, b
        check(isinstance(t['spans'], list))
        kinds = set()
        for v in t['spans']:
            check(isinstance(v, dict) and set(v) == {'start_ms', 'end_ms', 'kind'})
            x, y, k = v['start_ms'], v['end_ms'], v['kind']
            check(type(x) is int and type(y) is int and a <= x <= y <= b and k in (*KINDS, 'assistant_cycle'))
            kinds.add(k)
            intervals.append((x, y, k))
        check(streams.isdisjoint(kinds))
        streams |= kinds
    # Sweep all endpoints together. Same-kind concurrency is not double counted.
    check(not {'assistant_cycle', 'model_request'}.issubset(streams))
    phase = 'assistant_cycle' if 'assistant_cycle' in streams else 'model_request'
    counts = dict.fromkeys(('mcp', 'ocr', phase), 0)
    exclusive = counts.copy()
    events = defaultdict(Counter)
    active = Counter()
    overlap = unknown = 0
    a, b = window
    events[b] = Counter()
    last = a
    for x, y, k in intervals:
        counts[k] += 1
        events[x][k] += 1
        events[y][k] -= 1
    for tick, delta in sorted(events.items()):
        live = [k for k in counts if active[k]]
        if not live:
            unknown += tick - last
        elif len(live) == 1:
            exclusive[live[0]] += tick - last
        else:
            overlap += tick - last
        active.update(delta)
        last = tick
    # No samples is not an observed zero: absence and an idle collector are indistinguishable.
    measured = {k: value if counts[k] else None for k, value in exclusive.items()}
    return dict(wall_ms=b - a, counts=counts, exclusive_ms=measured, overlap_ms=overlap,
                unobserved_ms=unknown, adjacent_gap_ms=adjacent_gaps(intervals, phase))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace', type=Path, nargs='+', help='1–3 local files with identical window')
    args = parser.parse_args()
    traces = []
    try:
        check(len(args.trace) <= len(KINDS))
        for path in args.trace:
            check(path.is_file())
            with path.open('rb') as f:
                data = f.read(MAX_BYTES + 1)
            check(len(data) <= MAX_BYTES)
            traces.append(json.loads(data))
        print(json.dumps(summarize(traces), indent=2))
    except (ValueError, OSError, RecursionError):
        print('Invalid, unreadable, or incompatible anonymous timing traces.', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
