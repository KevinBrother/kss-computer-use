"""Recompute per-arm fixture metrics from the delivered frames (no desktop access)."""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
from statistics import median


def score(rows):
    groups = defaultdict(list)
    for row in rows:
        frames = [row['step'], *row['observes']]
        mode = row['mode']
        if mode not in ('immediate', 'delayed', 'staged', 'unchanged'):
            raise ValueError('unexpected fixture mode')
        prev = 0
        first_usable = None
        for f in frames:
            start, end = f['call_start_ms'], f['call_end_ms']
            if not (math.isfinite(start) and math.isfinite(end) and prev <= start <= end):
                raise ValueError('invalid or overlapping calls')
            prev = end
            terminal = f['state'] == 'green'
            if f['terminal'] is not terminal or (terminal and mode == 'unchanged'):
                raise ValueError('terminal claim contradicts fixture evidence')
            if terminal and first_usable is None:
                first_usable = end - frames[0]['call_start_ms']
        groups[row['arm'], mode].append((frames[0]['terminal'], len(frames)-1,
                                         frames[0]['call_end_ms']-frames[0]['call_start_ms'],
                                         first_usable))
    result = []
    for (arm, mode), values in sorted(groups.items()):
        first, counts, rtts, usable = zip(*values)
        proven = [x for x in usable if x is not None]
        result.append(dict(arm=arm, mode=mode, n=len(values), first_terminal=sum(first),
                           recovery_observes=sum(counts), unresolved=len(values)-len(proven),
                           step_p50_ms=round(median(rtts), 3),
                           first_usable_p50_ms=round(median(proven), 3) if proven else None))
    return result


def score_document(doc):
    if doc.get('run_status') != 'complete':
        raise ValueError('not a completed run: inspect raw preflight/aborted rows instead')
    rows = doc['rows']
    keys = [(r['arm'], r['mode'], r['trial']) for r in rows]
    expected = {(a, m, t) for a in ('300ms', '0ms')
                for m in ('immediate', 'delayed', 'staged', 'unchanged') for t in (1, 2)}
    if set(keys) != expected or len(keys) != len(expected):
        raise ValueError('missing or duplicate trial in matched two-repetition design')
    if any(r.get('status') != 'ok' for r in rows):
        raise ValueError('unfinished trial; inspect raw rows')
    return score(rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('evidence', type=Path)
    args = parser.parse_args()
    print(json.dumps(score_document(json.loads(args.evidence.read_text())), indent=2))
