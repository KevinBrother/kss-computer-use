#!/usr/bin/env python3
"""Report frame receipt → next client step call gaps from one anonymous v1 trace.

Use '-' for stdin. Event numbers start at 1. A sample ends just before the client calls the step function, not at OS dispatch or
runtime acceptance. Its basis must identify the latest delivered frame uniquely;
no intervening action is allowed. A long gap does not establish session freshness.
--cycles requires the same run and clock origin; its [0, end_ms] window must end
at the last event. Matching bounds alone cannot verify provenance. Host assistant
cycles are not model inference timings.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median
import sys

MAX_BYTES = 4 * 1024 * 1024
MAX_TIME_MS = 2**53 - 1  # Interoperable JSON milliseconds; reject infinities.


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fields(obj, *names):
    require(isinstance(obj, dict) and obj.keys() == set(names), 'missing or unexpected fields')


def ms(value):
    require(type(value) in (int, float) and 0 <= value <= MAX_TIME_MS,
            'expected finite nonnegative milliseconds in safe numeric range')
    return value


def positive_id(value):
    require(type(value) is int and value > 0, 'expected a positive integer run-local ID')


def validate_trace(trace):
    fields(trace, 'version', 'events')
    require(type(trace['version']) is int and trace['version'] == 1, 'unsupported trace version')
    events = trace['events']
    require(isinstance(events, list), 'expected events array')
    previous = 0
    for i, e in enumerate(events, 1):
        try:
            require(isinstance(e, dict), 'expected event object')
            if e.get('kind') == 'frame':
                fields(e, 'kind', 'id', 'at_ms')
                positive_id(e['id'])
            elif e.get('kind') == 'action':
                fields(e, 'kind', 'basis', 'at_ms')
                if e['basis'] is not None:
                    positive_id(e['basis'])
            else:
                raise ValueError('expected frame or action')
            now = ms(e['at_ms'])
            require(now >= previous, 'timestamps are out of order')
            previous = now
        except ValueError as exc:
            raise ValueError(f'event {i}: {exc}') from None
    return events


def validate_cycles(data, events):
    fields(data, 'start_ms', 'end_ms', 'spans')
    end = ms(data['end_ms'])
    require(ms(data['start_ms']) == 0 and events and end > 0 and end == events[-1]['at_ms'],
            'cycles must cover exactly the same relative window [0, last event]')
    require(isinstance(data['spans'], list), 'expected spans array')
    intervals = []
    previous = 0
    for span in data['spans']:
        fields(span, 'kind', 'start_ms', 'end_ms')
        require(span['kind'] == 'assistant_cycle', 'only assistant_cycle spans are accepted')
        a, b = ms(span['start_ms']), ms(span['end_ms'])
        require(previous <= a <= b <= end, 'expected ordered, disjoint spans within window')
        intervals.append((a, b))
        previous = b
    return intervals


def pair_events(events):
    counts = Counter(e['id'] for e in events if e['kind'] == 'frame')
    gaps, unmatched, retries, ambiguities = [], [], [], []
    seen, attempted = set(), set()
    latest_id = pending = None

    def exclude(rows, i, reason):
        rows.append(dict(event=i + 1, **events[i], reason=reason))

    for i, e in enumerate(events):
        if e['kind'] == 'frame':
            if pending is not None:
                exclude(unmatched, pending, 'superseded_frame')
            latest_id = e['id']
            seen.add(latest_id)
            pending = i
            if counts[latest_id] > 1:
                # Quarantine every occurrence: this ID is not unique in this run.
                exclude(ambiguities, i, 'duplicate_frame_id')
                pending = None
            continue

        basis = e['basis']
        if basis is None:
            bucket, reason = unmatched, 'missing_basis'
        elif counts[basis] > 1:
            bucket, reason = ambiguities, 'ambiguous_basis'
        elif basis in attempted:
            # Repeated basis, not proof of identical input or a successful retry.
            bucket, reason = retries, 'repeated_basis'
        elif basis not in seen:
            bucket, reason = unmatched, 'unknown_basis'
        elif basis != latest_id:
            bucket, reason = unmatched, 'stale_basis'
        elif pending is None:
            bucket, reason = unmatched, 'intervening_action'
        else:
            start = events[pending]['at_ms']
            gaps.append(dict(basis=basis, frame_event=pending + 1, action_event=i + 1,
                             frame_at_ms=start, action_at_ms=e['at_ms'], gap_ms=e['at_ms'] - start))
            reason = None
        if reason is not None:
            if pending is not None:
                exclude(unmatched, pending, 'unmatched_next_action')
            exclude(bucket, i, reason)
        if basis is not None:
            attempted.add(basis)
        pending = None  # Never bridge an intervening step, even one with unknown basis.

    if pending is not None:
        exclude(unmatched, pending, 'no_next_action')
    return dict(gaps=gaps, gap_count=len(gaps),
                median_gap_ms=median(g['gap_ms'] for g in gaps) if gaps else None,
                unmatched=unmatched, retries=retries, ambiguities=ambiguities)


def summarize(trace, cycles=None):
    events = validate_trace(trace)
    intervals = validate_cycles(cycles, events) if cycles is not None else []
    result = pair_events(events)
    # Both windows and cycles are ordered/disjoint. A cycle may span several gaps.
    cursor = 0
    for g in result['gaps']:
        start, end = g['frame_at_ms'], g['action_at_ms']
        while cursor < len(intervals) and intervals[cursor][1] <= start:
            cursor += 1
        j = cursor
        overlap = 0
        while j < len(intervals) and intervals[j][0] < end:
            a, b = intervals[j]
            overlap += min(end, b) - max(start, a)
            j += 1
        g['assistant_cycle_overlap_ms'] = overlap if intervals else None
        g['unattributed_ms'] = max(0, g['gap_ms'] - overlap)
    return result


def unique_object(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), 'duplicate JSON key')
    return obj


def read_json(path):
    if path == '-':
        data = sys.stdin.buffer.read(MAX_BYTES + 1)
    else:
        path = Path(path)
        require(path.is_file(), 'expected a regular input file')
        with path.open('rb') as f:
            data = f.read(MAX_BYTES + 1)
    require(len(data) <= MAX_BYTES, 'input exceeds 4 MiB limit')
    # Parser exceptions can contain private input. Never echo them.
    try:
        obj = json.loads(data.decode('utf-8'), object_pairs_hook=unique_object)
    except (ValueError, RecursionError):
        raise ValueError('invalid UTF-8 JSON or duplicate keys') from None
    require(isinstance(obj, dict), 'expected JSON object')
    return obj


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace', help='one anonymous frame/action JSON file, or - for stdin')
    parser.add_argument('--cycles', help='independently measured same-run relative assistant cycles')
    args = parser.parse_args()
    try:
        require(not (args.trace == args.cycles == '-'), 'cannot read two documents from stdin')
        result = summarize(read_json(args.trace), read_json(args.cycles) if args.cycles is not None else None)
    except OSError:
        parser.exit(2, 'error: cannot read input file\n')
    except ValueError as exc:
        parser.exit(2, f'error: {exc}\n')
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
