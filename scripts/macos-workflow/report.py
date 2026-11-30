#!/usr/bin/env python3
"""Score an anonymous four-arm macOS experiment. No desktop or network access.

Usage: python3 report.py FILE  (use - to read UTF-8 JSON from stdin)

Input is one object, with exactly these fields:
  binary_sha256: {"A": hash, "B": hash, "C": hash, "D": hash}. Register the
    intended build per arm before the experiment. Hashes are 64 lowercase hex
    digits. C and D must share a build (D alone permits batched steps).
  start_key: a preregistered nonprivate conditions code (S1, S2, ...). Assign
    one code per combination of controlled conditions, not per run or arm.
  runs: one row per started trial in launch order, including interrupted trials
    (failure). Launch in ABCDDCBA order, repeating only in whole eight-run
    blocks. Never replace or omit a row on retry. Each row has exactly:
      arm: A, B, C or D; binary_sha256 and start_key: actual build and conditions;
      matched_start: boolean, independently checked before the first action;
      outcome: success, failure, login or invalid_start;
      expected: array of three booleans, one per independently visible goal,
        in the same preregistered order across all arms. Not a goal count;
      wall_ms: elapsed from dispatch of the first timed observe request to receipt
        of final evidence or safe termination. Include all interpretation, decisions
        and waits from the first frame onward. Exclude model scheduling and setup
        before that request, and the final summary. Report outer timings separately;
      decisions, steps, observes, frames, recoveries, batches: event counts.
    Times and counts must be nonnegative integers no larger than 2^48-1.
    Count a batched step once in both steps and batches. A/B/C have no batches;
    batches <= steps and frames <= steps + observes. Success needs at least one
    observe and one delivered frame. Invalid starts need not have a frame.

Outputs JSON. started/all_totals include all supplied launches. outcomes counts
labels as submitted; successes/success_medians use only matched, verified
success rows. A median is descriptive even when based on a single success;
no successes yields null. complete means one or more whole ABCDDCBA blocks
without any protocol mismatch (not a task pass). two_successes_per_arm is a separate
sample count, not an inference of performance. No multipliers are computed.
The collector, not this scorer, must check the evidence and include every launch.
Exit: 0 complete protocol, 1 incomplete protocol with report, 2 invalid input.
"""
import json
import re
import sys
from statistics import median


ARMS = ('A', 'B', 'C', 'D')
BLOCK = 'ABCDDCBA'
OUTCOMES = ('success', 'failure', 'login', 'invalid_start')
METRICS = ('wall_ms', 'decisions', 'steps', 'observes', 'frames', 'recoveries', 'batches')
CONDITIONS = ('binary_sha256', 'start_key')
MAX_BYTES = 4 * 1024 * 1024
MAX_INT = 2**48 - 1  # Exact midpoint, including .5, for any two valid values.


class InvalidInput(ValueError):
    """Only raise with static schema names and internally generated row indices."""


def require(condition, explanation):
    if not condition:
        raise InvalidInput(explanation)


def fields(obj, names):
    require(isinstance(obj, dict) and obj.keys() == set(names), 'missing or unexpected fields')


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, 'duplicate object field')
        obj[key] = value
    return obj


def check_hash(value):
    require(isinstance(value, str) and re.fullmatch('[a-f0-9]{64}', value),
            'binary_sha256 must be 64 lowercase hexadecimal digits')


def check_start(value):
    require(isinstance(value, str) and re.fullmatch('S[1-9][0-9]{0,8}', value),
            'start_key must be S followed by 1 to 9 digits, without leading zeros')


def score_run(row, plan, ordinal):
    fields(row, ('arm', *CONDITIONS, 'matched_start', 'outcome', 'expected', *METRICS))
    require(row['arm'] in ARMS, 'unrecognized arm')
    check_hash(row['binary_sha256'])
    check_start(row['start_key'])
    require(type(row['matched_start']) is bool, 'matched_start must be boolean')
    require(row['outcome'] in OUTCOMES, 'unrecognized outcome')
    goals = row['expected']
    require(isinstance(goals, list) and len(goals) == 3 and all(type(g) is bool for g in goals),
            'expected must contain exactly three booleans')
    claimed_success = row['outcome'] == 'success'
    require(not claimed_success or all(goals), 'success requires all three visible goals')
    for name in METRICS:
        require(type(row[name]) is int and 0 <= row[name] <= MAX_INT,
                f'{name} must be an integer between 0 and {MAX_INT}')

    mismatches = []
    arm = row['arm']
    builds = plan['binary_sha256']
    if arm != BLOCK[(ordinal - 1) % len(BLOCK)]:
        mismatches.append('launch_order')
    if arm in ('C', 'D') and builds['C'] != builds['D']:
        mismatches.append('cd_build')
    if arm != 'D' and row['batches']:
        mismatches.append('batch_arm')
    if row['batches'] > row['steps']:
        mismatches.append('batch_count')
    if row['frames'] > row['steps'] + row['observes']:
        mismatches.append('frame_count')
    if claimed_success and not (row['frames'] and row['observes']):
        mismatches.append('missing_evidence')
    if row['binary_sha256'] != builds[arm]:
        mismatches.append('binary_sha256')
    if row['start_key'] != plan['start_key']:
        mismatches.append('start_key')
    if not row['matched_start'] or row['outcome'] == 'invalid_start':
        mismatches.append('invalid_start')
    return dict(row, ordinal=ordinal, mismatches=mismatches, scored_success=claimed_success and not mismatches)


def summarize(rows):
    successes = [r for r in rows if r['scored_success']]
    return {
        'started': len(rows), 'successes': len(successes),
        'outcomes': {o: sum(r['outcome'] == o for r in rows) for o in OUTCOMES},
        'all_totals': {k: sum(r[k] for r in rows) for k in METRICS},
        'success_medians': {k: median(r[k] for r in successes) for k in METRICS} if successes else None,
    }


def score(plan):
    fields(plan, (*CONDITIONS, 'runs'))
    fields(plan['binary_sha256'], ARMS)
    for digest in plan['binary_sha256'].values():
        check_hash(digest)
    check_start(plan['start_key'])
    require(isinstance(plan['runs'], list), 'runs must be an array')
    rows = []
    for ordinal, row in enumerate(plan['runs'], 1):
        try:
            rows.append(score_run(row, plan, ordinal))
        except InvalidInput as exc:
            raise InvalidInput(f'run {ordinal}: {exc}') from None
    arms = {a: summarize([r for r in rows if r['arm'] == a]) for a in ARMS}
    reasons = []
    if not rows or len(rows) % len(BLOCK):
        reasons.append('incomplete_block')
    if any(r['mismatches'] for r in rows):
        reasons.append('run_mismatch')
    return {
        'complete': not reasons, 'incomplete_reasons': reasons,
        'two_successes_per_arm': all(s['successes'] >= 2 for s in arms.values()),
        'binary_sha256': plan['binary_sha256'], 'start_key': plan['start_key'],
        'arms': arms, 'runs': rows,
    }


def read_input(stream):
    payload = stream.read(MAX_BYTES + 1)
    require(len(payload) <= MAX_BYTES, 'input exceeds 4 MiB')
    return json.loads(payload.decode('utf-8'), object_pairs_hook=unique_object)


def main(args):
    if args in (['-h'], ['--help']):
        print(__doc__)
        return 0
    if len(args) != 1:
        print('usage: python3 report.py FILE|-', file=sys.stderr)
        return 2
    try:
        if args[0] == '-':
            data = read_input(sys.stdin.buffer)
        else:
            with open(args[0], 'rb') as stream:
                data = read_input(stream)
        result = score(data)
    except InvalidInput as exc:
        print(f'invalid input: {exc}', file=sys.stderr)
        return 2
    except (ValueError, OSError, RecursionError):
        # Decoder/OS diagnostics may include raw text, unexpected keys or paths.
        print('invalid or unreadable JSON input', file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0 if result['complete'] else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
