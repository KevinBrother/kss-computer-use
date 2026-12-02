#!/usr/bin/env python3
"""Same-release protocol control for click vs click+text. Mock ONLY; no GUI/vision claims."""
import argparse
import json
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from benchmark_workflow import NEW_RELEASE, identity, mock_host


def require(ok, why):
    if not ok:
        raise ValueError(why)


def trial(client, arm):
    opened, _ = client.tool('open')
    sid = opened['session_id']
    try:
        require(opened['platform'] == 'mock' and 'click_text' in opened.get('batch_recipes', []),
                'requires an opted-in mock host with click_text')
        frame, images = client.tool('observe', session_id=sid)
        require(images == 1 and frame['surface_id'] == 'mock-surface', 'invalid initial mock frame')
        # Intentionally fixed and synthetic: no target selection or OS access in this control.
        actions = [{'kind': 'click', 'position': [10, 10]}, {'kind': 'text_input', 'text': 'QRTV-4821'}]
        steps = actions if arm == 'A' else [{'kind': 'batch', 'actions': actions}]
        t = perf_counter_ns()
        for i, act in enumerate(steps):
            old_id = frame['observation_id']
            r, n = client.tool('step', session_id=sid, based_on=old_id, request_id=f'probe-{i}', action=act)
            require(r['input_outcome'] == 'dispatched' and r['observation_outcome'] == 'available'
                    and r['cleanup_outcome'] in ('released', 'not_needed') and n == 1, 'incomplete step')
            frame = r['observation']
            require(frame['session_id'] == sid and frame['surface_id'] == 'mock-surface' and
                    frame['observation_id'] != old_id, 'not a fresh bound frame')
            if arm == 'B':
                require([(it['index'], it['kind'], it['input_outcome']) for it in r['batch_items']]
                        == [(0, 'click', 'dispatched'), (1, 'text_input', 'dispatched')], 'invalid item outcomes')
            images += n
        return {'arm': arm, 'steps': len(steps), 'frames_with_initial': images,
                'step_sequence_ms': round((perf_counter_ns()-t)/1e6, 3)}
    finally:
        closed, _ = client.tool('close', session_id=sid)
        require(closed['state'] == 'closed' and closed['cleanup_outcome'] == 'released', 'unclean close')


def compare(client):
    runs = []
    order = 'ABBAABBA'
    failed = False
    for arm in order:
        if failed:
            runs.append({'arm': arm, 'status': 'not_run'})
            continue
        try:
            runs.append({**trial(client, arm), 'status': 'ok'})
        except (KeyError, ValueError, RuntimeError, OSError, TimeoutError) as exc:
            runs.append({'arm': arm, 'status': 'failed', 'error': str(exc)})
            failed = True  # a bad channel or uncertain cleanup must not trigger new input
    return {'runs': runs, 'failed_count': int(failed),
            'median_step_sequence_ms': None if failed else
            {a: median(r['step_sequence_ms'] for r in runs if r['arm'] == a) for a in 'AB'}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', default=NEW_RELEASE, type=Path)
    args = parser.parse_args()
    path = args.binary.resolve(strict=True)
    build = identity(path, 'new-release')
    with mock_host(path) as client:
        result = compare(client)
    print(json.dumps({'backend': 'mock', 'sha256': build['sha256'], **result}, indent=2))
    return result['failed_count']


if __name__ == '__main__':
    raise SystemExit(main())
