"""Re-score normalized, fixture-visible evidence; unknown is never a pass."""


def shows(frame, **expected):
    return isinstance(frame, dict) and all(
        type(frame.get(key)) is type(value) and frame[key] == value
        for key, value in expected.items()
    )


def verdict(arm, negative, initial, clicked, final, text_requested):
    empty = dict(first='PENDING', guard_clean=True, guard_empty=True,
                 target_empty=True, target_match=False)
    if not shows(initial, focus='GUARD', pointer='GUARD', target_down=False, **empty):
        return 'invalid_start'
    if negative:
        refused = dict(focus='GUARD', pointer='TARGET', target_down=True, **empty)
        if (arm == 'A' and text_requested is False and shows(clicked, **refused)
                and shows(final, **refused)):
            return 'withheld'
        return 'not_confirmed'
    if arm not in ('A', 'B') or text_requested is not True:
        return 'not_confirmed'
    if arm == 'A' and not shows(clicked, focus='TARGET', pointer='TARGET', target_down=True, **empty):
        return 'not_confirmed'
    if shows(final, focus='TARGET', first='OK', guard_clean=True, guard_empty=True,
             target_match=True, target_empty=False, target_down=True):
        return 'matched'
    return 'not_confirmed'


def score(row):
    if row['status'] == 'not_attempted' and not row['calls']:
        return 'not_attempted'
    for c in row['calls']:
        if c['phase'] in ('setup_observe','setup_park'):
            expected_op = 'observe' if c['phase'] == 'setup_observe' else 'move'
            if c.get('op') != expected_op or c.get('text_requested') is not False:
                return 'not_confirmed'
    calls = [c for c in row['calls'] if c['phase'] not in ('setup_observe','setup_park')]
    phases = [c['phase'] for c in calls]
    if not calls or calls[0]['phase'] != 'before':
        return 'no_valid_start'
    if (row.get('fresh_challenge_verified') is not True or row.get('recipe_advertised') is not True
            or [c['phase'] for c in row['calls']] != ['setup_observe','setup_park'] + phases):
        return 'not_confirmed'
    setup, park = row['calls'][:2]
    if not shows(setup.get('state'), focus='GUARD', first='PENDING', guard_clean=True,
                 guard_empty=True, target_empty=True, target_match=False, target_down=False):
        return 'not_confirmed'
    if (park.get('input_outcome') != 'dispatched' or park.get('observation_outcome') != 'available'
            or park.get('cleanup_outcome') not in ('released', 'not_needed')):
        return 'not_confirmed'
    if (type(setup.get('sequence')) is not int or park.get('basis_sequence') != setup['sequence']
            or park.get('sequence') != setup['sequence'] + 1 or calls[0].get('sequence') != park['sequence']):
        return 'not_confirmed'
    if row.get('close') != {'state':'closed','cleanup_outcome':'released'}:
        return 'not_confirmed'
    arm = row['arm']
    negative = row['negative']
    expected = [('before','observe',False)] + (
        [('batch','batch',True)] if arm == 'B' else [('click','click',False)] +
        ([] if negative else [('text','text_input',True)]))
    if [(c['phase'],c['op'],c.get('text_requested')) for c in calls] != expected:
        return 'not_confirmed'
    if row.get('reason') or row.get('status') != ('withheld' if negative else 'matched'):
        return 'not_confirmed'
    seq = calls[0].get('sequence')
    if type(seq) is not int:
        return 'not_confirmed'
    for c in calls[1:]:
        if c.get('basis_sequence') != seq or c.get('sequence') != seq + 1:
            return 'not_confirmed'
        seq += 1
        if (c.get('input_outcome') != 'dispatched' or c.get('observation_outcome') != 'available'
                or c.get('cleanup_outcome') not in ('released','not_needed')):
            return 'not_confirmed'
        if c['op'] == 'batch' and c.get('items') != [
                {'index':i,'kind':k,'input_outcome':'dispatched'}
                for i,k in enumerate(('click','text_input'))]:
            return 'not_confirmed'
    frames = {c['phase']:c.get('state') for c in calls}
    return verdict(arm, negative, frames['before'], frames.get('click'), frames[phases[-1]],
                   any(c.get('text_requested') for c in calls))


if __name__ == '__main__':
    import argparse
    from collections import Counter
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files', nargs='+', type=Path)
    for path in parser.parse_args().files:
        data = json.loads(path.read_text())
        if data.get('preflight') is True:
            print(path.name, 'read-only preflight (not scored)')
            continue
        counts = Counter((r['app'], r['arm'], 'refusal' if r['negative'] else 'normal', score(r))
                         for r in data['rows'])
        for group, n in sorted(counts.items()):
            print(path.name, *group, n)
