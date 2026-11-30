#!/usr/bin/env python3
"""Export assistant cycles from one explicit DSH V4 session in the current workspace.

Requires the zstd CLI and Python sqlite3 with JSON support. Run from the recorded
workspace root. Reads one unseeded local event stream; never opens the FTS index,
walks session directories, or uses the network. No prompts, tool arguments, results,
IDs, or paths in output. Only complete pairs with both real endpoints inside the requested bounds are emitted.
A pair crossing either boundary is omitted and counted on stderr, never clipped.
step/start -> assistant/message includes client work/retries, NOT inference time.
An empty span list means no eligible completed pair, not zero model or GPU time.

Example: python3 scripts/dsh_client_spans.py --session-file "$SESSION_FILE"
         --session-id "$SESSION_ID" --start-ms "$START_MS" --end-ms "$END_MS"

Inputs are exact epoch milliseconds (at most 24h). Export after the session has
persisted an event at or past end_ms. Malformed/oversized, still-changing or
insufficiently persisted inputs fail without writing partial JSON. Path support is
limited to a POSIX workspace with ASCII letters, digits and hyphens in each
component, using the explicit DSH --component-component-- namespace. Other
spellings (including spaces or Unicode) are rejected, never discovered or guessed.
"""
import argparse
import contextlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import sys

MAX_COMPRESSED = 64 << 20
MAX_EXPANDED = 256 << 20
MAX_ROW = 8 << 20
MAX_ROWS = 500_000
MAX_SPANS = 10_000
MAX_WINDOW_MS = 24 * 60 * 60 * 1000


def require(ok):
    if not ok:
        raise ValueError('unsupported or incomplete trace')


def source_path(path, session_id):
    # The current DSH macOS checkout uses this cwd namespace. Don't discover
    # or guess other namespaces if the caller provides a different location.
    require(re.fullmatch(r'(?:session-)?[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', session_id))
    workspace = str(Path.cwd())
    require(re.fullmatch(r'(?:/[a-zA-Z0-9-]+)+', workspace))
    home = Path(os.environ.get('DSH_HOME', str(Path.home() / '.dsh'))).absolute()
    expected = home / 'sessions' / ('--' + workspace.strip('/').replace('/', '-') + '--') / session_id / 'session.v4.jsonl.zstd'
    require(path.absolute() == expected)
    require(expected.resolve(strict=True) == home.resolve(strict=True) / expected.relative_to(home))
    return expected


@contextlib.contextmanager
def physical_rows(path):
    # zstd checks concatenated frames, checksums and truncated frames for us.
    # Never send its diagnostics (which may contain local details) to the caller.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as src:
        before = os.fstat(fd)
        require(stat.S_ISREG(before.st_mode) and 0 < before.st_size <= MAX_COMPRESSED)
        with subprocess.Popen(['zstd','-dqc','-M32MB'], stdin=src, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as proc:
            try:
                def lines():
                    total = 0
                    for _ in range(MAX_ROWS + 1):
                        row = proc.stdout.readline(MAX_ROW + 1)
                        if not row:
                            return
                        total += len(row)
                        require(len(row) <= MAX_ROW and row.endswith(b'\n') and total <= MAX_EXPANDED)
                        yield row.decode('utf-8')
                    raise ValueError('event limit')
                yield lines()
                require(proc.wait() == 0)
                after = os.fstat(fd)
                require((before.st_size,before.st_mtime_ns) == (after.st_size,after.st_mtime_ns))
            finally:
                if proc.poll() is None:
                    proc.kill()


# An in-memory SELECT over the current row, not a database of session text.
# Only booleans, integer coordinates, and fixed event codes leave SQLite.
# Do not materialize the payload as Python objects. Group only decoded field
# names, never values; JSON.parse and json_extract disagree on duplicate keys.
UNIQUE_ROOT = """json_valid(?1) AND NOT EXISTS (
    SELECT 1 FROM json_each(?1) GROUP BY key HAVING count(*) > 1)"""
UNIQUE_COORDS = """NOT EXISTS (
    SELECT 1 FROM json_each(?1, '$.data') WHERE key IN ('turn','step','interrupted')
    GROUP BY key HAVING count(*) > 1)"""
HEADER = f"""SELECT {UNIQUE_ROOT} AND json_extract(?1,'$.type')='session' AND json_extract(?1,'$.version')=4
    AND json_type(?1,'$.isSeeded')='false' AND json_extract(?1,'$.id')=?2
    AND json_extract(?1,'$.cwd')=?3 AND json_type(?1,'$.createdAt')='integer'
    AND json_extract(?1,'$.createdAt') BETWEEN 0 AND ?4"""
EVENT = f"""SELECT CASE json_extract(?1,'$.type') WHEN 'step/start' THEN 1
    WHEN 'assistant/message' THEN CASE WHEN json_type(?1,'$.data.interrupted') = 'true' THEN 4 ELSE 2 END
    WHEN 'step/end' THEN 3 ELSE 0 END,
    CASE json_type(?1,'$.seq') WHEN 'integer' THEN json_extract(?1,'$.seq') END,
    CASE json_type(?1,'$.time') WHEN 'integer' THEN json_extract(?1,'$.time') END,
    CASE json_type(?1,'$.data.turn') WHEN 'integer' THEN json_extract(?1,'$.data.turn') END,
    CASE json_type(?1,'$.data.step') WHEN 'integer' THEN json_extract(?1,'$.data.step') END
    WHERE json_type(?1,'$.type')='text' AND {UNIQUE_ROOT} AND {UNIQUE_COORDS}"""


def project(rows, session_id, lo, hi):
    spans, missed, crossing = [], 0, 0
    pending, last = None, 0
    with contextlib.closing(sqlite3.connect(':memory:')) as db:
        db.execute('PRAGMA temp_store=MEMORY')
        # Refuse SQLite builds whose JSON path/key handling does not decode
        # escaped field names consistently; do not silently lose interrupted=true.
        probe = r'{"\u0064ata":{"\u0074urn":1,"turn":2}}'
        require(db.execute("SELECT json_extract(?1,'$.data.turn'), count(*) "
                           "FROM json_each(?1,'$.data') WHERE key='turn'", (probe,)).fetchone() == (1, 2))
        require(db.execute(HEADER, (next(rows, ''), session_id, str(Path.cwd()), lo)).fetchone()[0] == 1)
        for i, row in enumerate(rows):
            event = db.execute(EVENT, (row,)).fetchone()
            require(event is not None)
            kind, seq, tick, turn, step = event
            require(seq == i and type(tick) is int and tick >= last)
            last = tick
            if not kind:
                continue
            require(type(turn) is int and turn >= 0 and type(step) is int and step >= 0)
            key = (turn, step)
            if kind == 1:
                require(pending is None)
                pending = (key,tick)
            elif kind == 2:
                require(pending is not None and pending[0] == key)
                a, b = pending[1], tick
                if lo <= a < hi and b <= hi:
                    require(len(spans) < MAX_SPANS)
                    spans.append(dict(kind='assistant_cycle',start_ms=a,end_ms=b))
                elif a < hi and lo < b:
                    crossing += 1
                pending = None
            elif kind == 4 or pending is not None:  # interrupted message, or step ended without one
                require(pending is not None)
                require(pending[0] == key)
                missed += max(lo,pending[1]) < min(hi,tick)
                pending = None
    # A replay ending early cannot substantiate coverage up to the requested bound.
    require(last >= hi and (pending is None or pending[1] >= hi))
    return dict(start_ms=lo,end_ms=hi,spans=spans), missed, crossing


class SafeParser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, 'Invalid arguments. Use --help for the required scope.\n')


def main(argv=None):
    p = SafeParser(description=__doc__)
    p.add_argument('--session-file', type=Path, required=True)
    p.add_argument('--session-id', required=True)
    p.add_argument('--start-ms', type=int, required=True)
    p.add_argument('--end-ms', type=int, required=True)
    p.add_argument('--relative-to-start', action='store_true',
                   help='use start-ms as zero for the window and all completed endpoints')
    args = p.parse_args(argv)
    try:
        lo, hi = args.start_ms, args.end_ms
        require(0 <= lo < hi < 2**53 and hi-lo <= MAX_WINDOW_MS)
        with physical_rows(source_path(args.session_file,args.session_id)) as rows:
            result, missed, crossing = project(rows, args.session_id, lo, hi)
        if crossing:
            print(f'Omitted complete pairs crossing a window boundary: {crossing}', file=sys.stderr)
        if missed:
            print(f'Interrupted steps or steps without a final assistant message left unobserved: {missed}', file=sys.stderr)
        if args.relative_to_start:
            # Translate *after* checking real endpoints; never manufacture a crossing pair.
            for interval in [result, *result['spans']]:
                interval['start_ms'] -= lo
                interval['end_ms'] -= lo
        print(json.dumps(result,separators=(',',':')))
        return 0
    except (ValueError, OSError, RuntimeError, sqlite3.Error, subprocess.SubprocessError):
        print('No export: invalid scope, unsupported input, exceeded limit, or incomplete window.', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
