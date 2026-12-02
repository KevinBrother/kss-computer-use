"""Score the visible latch outputs, never the driver's dispatch status."""


def classify(target, down, up, click):
    if target not in ('A', 'B'):
        raise ValueError('unknown target')
    events = (down, up, click)
    if any(e in ('A', 'B', 'outside') and e != target for e in events):
        return 'wrong'
    if all(e == target for e in events):
        return 'target'
    return 'unconfirmed'


def outcome(row, *, control=False):
    """Reconstruct the three event landings from two fresh visual counter snapshots."""
    if row.get('status') == 'precheck' and not row.get('click'):
        return 'precheck'
    if not row.get('before') or not row.get('after'):
        return 'unconfirmed'
    source, target = row['source'], row['target']
    if (source not in ('A','B') or target not in ('A','B') or (source == target) != control
            or row['before']['hover'] != source):
        return 'invalid_start'
    start = row.get('source_image_xy')
    actual = row.get('pointer_before_click', {}).get('image_xy')
    if not (start and actual and len(start)==len(actual)==2 and all(abs(a-b)<=2 for a,b in zip(start, actual))):
        return 'invalid_start'
    dest = row.get('target_image_xy')
    if not dest or (dest == start) != control or row.get('click', {}).get('image_xy') != dest:
        return 'invalid_request'
    deltas = {}
    other = 'A' if target == 'B' else 'B'
    for side in (other, target):
        old, new = [row[k]['counts'][side] for k in ('before','after')]
        if any(len(xs)!=3 or any(type(x) is not int or x<0 for x in xs) for xs in (old,new)):
            raise ValueError('invalid visual counts')
        deltas[side] = [n-o for n,o in zip(new,old)]
    if any(x<0 for side in deltas.values() for x in side):
        return 'unconfirmed'  # reset/wrap cannot prove a single click
    if any(deltas[other]):
        return 'wrong'
    call = row.get('click', {})
    if (call.get('input_outcome') != 'dispatched' or call.get('observation_outcome') != 'available'
            or call.get('cleanup_outcome') not in ('not_needed','released')):
        return 'unconfirmed'
    if any(x>1 for x in deltas[target]):
        return 'extra_events'
    return classify(target, *(target if x else None for x in deltas[target]))


if __name__ == '__main__':
    import argparse
    from collections import Counter
    import json
    from pathlib import Path

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('files', type=Path, nargs='+')
    for path in p.parse_args().files:
        doc = json.loads(path.read_text())
        counts = Counter((group,r.get('source','?'),r.get('target','?'),outcome(r, control=(group=='controls')))
                         for group in ('rows','controls') for r in doc.get(group, []))
        print(doc['arm'], doc['run_status'], 'records:', len(doc['rows']))
        for (group,src,dst,result), n in sorted(counts.items()):
            print(f'  {group} {src} -> {dst}: {result}: {n}')
