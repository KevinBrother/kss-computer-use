#!/usr/bin/env python3
"""Recompute retained tool-stream timings from one explicit, unseeded DSH V4 window.

From the recorded workspace, supply --session-file, --session-id, --start-ms and
--end-ms as for dsh_client_spans. The shared validator scans the one physical
stream for integrity; private stream fields are inspected only inside the window.
Supports the observed single-tool format only. A retry, missing dispatch, other
block layout, incomplete cycle or ambiguous join rejects the entire report.
These are client persistence/stream clocks, not provider/network timings.
"""
import contextlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dsh_client_spans as base


# Do not decode private fields into Python objects or write them to disk. SQLite
# compares decoded strings in memory, returning only allowlisted numbers. Reject
# duplicate keys even in nested blocks, not just the shared outer event fields.
UNIQUE = """SELECT NOT EXISTS (SELECT 1 FROM json_tree(?) WHERE typeof(key)='text'
                               GROUP BY parent,key HAVING count(*)>1)"""

PAIR = """WITH m AS (SELECT ?1->'$.data' d, ?2->'$.data' call),
  s AS (SELECT *, d->'$.stream[0]' head, d->'$.stream[1]' batch,
            d->'$.stream[2]' tail, d->'$.stream[3]' usage, d->'$.stream[4]' finish,
            d->'$.message.content[0]' completed FROM m),
  b AS (SELECT *, tail->'$.chunk.block' closed, batch->'args' args, batch->'dt' dt FROM s),
  identity(id,name,arguments) AS (
    SELECT batch->'id', batch->'name', json_quote((SELECT group_concat(value,'') FROM
        (SELECT value FROM json_each(b.args) ORDER BY key))) FROM b
    UNION ALL SELECT closed->'id', closed->'name', closed->'arguments' FROM b
    UNION ALL SELECT completed->'id', completed->'name', completed->'arguments' FROM b
    UNION ALL SELECT call->'callId', call->'name', call->'arguments' FROM b)
SELECT head->>'time', batch->>'time0', (SELECT coalesce(sum(value),0) FROM json_each(dt)),
       tail->>'time', usage->>'time', finish->>'time', json_array_length(args), d->>'$.usage.outputTokens'
FROM b WHERE json_array_length(d,'$.stream')=5 AND json_array_length(d,'$.message.content')=1
  AND (json_type(d,'$.interrupted') IS NULL OR json_type(d,'$.interrupted')='false')
  AND d->>'$.message.role'='assistant' AND completed->>'type'='tool-call'
  AND head->>'type'='chunk' AND head->>'$.chunk.type'='block-start'
  AND head->>'$.chunk.blockType'='tool-call' AND head->'$.chunk.index'='0'
  AND batch->>'type'='tool-call-chunks' AND batch->'index'='0'
  AND tail->>'type'='chunk' AND tail->>'$.chunk.type'='block-end'
  AND tail->'$.chunk.index'='0' AND closed->>'type'='tool-call'
  AND usage->>'type'='chunk' AND usage->>'$.chunk.type'='usage'
  AND finish->>'type'='chunk' AND finish->>'$.chunk.type'='finish' AND finish->>'$.chunk.reason.kind'='tool-calls'
  AND json_type(head,'$.time')='integer' AND json_type(batch,'$.time0')='integer'
  AND json_type(tail,'$.time')='integer' AND json_type(usage,'$.time')='integer' AND json_type(finish,'$.time')='integer'
  AND json_type(d,'$.usage.outputTokens')='integer' AND json_type(usage,'$.chunk.usage.outputTokens')='integer'
  AND d->>'$.usage.outputTokens'=usage->>'$.chunk.usage.outputTokens'
  AND json_type(args)='array' AND json_type(dt)='array'
  AND json_array_length(args)=json_array_length(dt)+1
  AND NOT EXISTS (SELECT 1 FROM json_each(args) WHERE type!='text' OR value='')
  AND NOT EXISTS (SELECT 1 FROM json_each(dt) WHERE type!='integer' OR value<0)
  AND (SELECT count(*) FROM identity WHERE json_type(id)='text' AND json_type(name)='text'
       AND json_type(arguments)='text' AND id!='""' AND name!='""')=4
  AND (SELECT count(*) FROM (SELECT DISTINCT json_extract(id,'$'),json_extract(name,'$'),
                             json_extract(arguments,'$') FROM identity))=1"""


def check_window(lo, hi):
    base.require(0 <= lo < hi < 2**53 and hi-lo <= base.MAX_WINDOW_MS)


def decompose(rows, session_id, lo, hi):
    check_window(lo, hi)
    samples, endpoints, keys = [], [], set()
    with contextlib.closing(sqlite3.connect(':memory:')) as db:
        db.execute('PRAGMA temp_store=MEMORY')

        def tapped():
            # Yield first: shared project() checks scope, seq, clocks and pairing
            # *before* this projection sees the row. No second file open/replay.
            yield next(rows, '')
            start = message = None
            for row in rows:
                yield row
                tick, = db.execute("SELECT json_extract(?,'$.time')", (row,)).fetchone()
                if not lo <= tick <= hi:
                    continue
                kind, turn, step = db.execute("SELECT CASE ?1->>'type' WHEN 'step/start' THEN 1 "
                    "WHEN 'assistant/message' THEN 2 WHEN 'tool/call' THEN 3 ELSE 0 END, "
                    "CASE json_type(?1,'$.data.turn') WHEN 'integer' THEN ?1->>'$.data.turn' END, "
                    "CASE json_type(?1,'$.data.step') WHEN 'integer' THEN ?1->>'$.data.step' END", (row,)).fetchone()
                if start is None:
                    if kind == 1 and tick < hi:
                        base.require((turn,step) not in keys)
                        keys.add((turn,step))
                        start = (turn,step,tick)
                    else:
                        # Never borrow an orphan/second dispatch or silently skip a message.
                        base.require(kind not in (2,3))
                elif message is None:
                    base.require(kind == 2 and (turn,step) == start[:2])
                    message = (row,tick)
                else:
                    base.require(kind == 3 and (turn,step) == start[:2])
                    for raw in (message[0],row):
                        base.require(db.execute(UNIQUE,(raw,)).fetchone()[0])
                    timing = db.execute(PAIR,(message[0],row)).fetchone()
                    base.require(timing is not None and all(type(x) is int for x in timing))
                    first, time0, width, end, usage, finish, n, tokens = timing
                    base.require(start[2] <= first == time0 <= time0+width <= end <= usage <= finish <= message[1]
                                 and tokens >= 0)
                    endpoints.append((start[2],message[1]))
                    samples.append(dict(step_start_to_first_tool_block_ms=first-start[2],
                        first_to_last_argument_fragment_ms=width, last_fragment_to_block_end_ms=end-time0-width,
                        block_end_to_assistant_message_ms=message[1]-end, argument_fragments=n, output_tokens=tokens))
                    start = message = None
            base.require(start is None)

        result, missed, crossing = base.project(tapped(),session_id,lo,hi)
        base.require(not missed and not crossing and samples and endpoints == [
            (span['start_ms'],span['end_ms']) for span in result['spans']])
    return dict(samples=samples)


def main(argv=None):
    parser = base.SafeParser(description=__doc__)
    parser.add_argument('--session-file', type=Path, required=True)
    parser.add_argument('--session-id', required=True)
    parser.add_argument('--start-ms', type=int, required=True)
    parser.add_argument('--end-ms', type=int, required=True)
    args = parser.parse_args(argv)
    try:
        check_window(args.start_ms, args.end_ms)
        with base.physical_rows(base.source_path(args.session_file,args.session_id)) as rows:
            report = decompose(rows,args.session_id,args.start_ms,args.end_ms)
        print(json.dumps(report,indent=2))
        return 0
    except (ValueError,OSError,RuntimeError,sqlite3.Error,subprocess.SubprocessError):
        print('No export: invalid scope, unsupported or incomplete stream.',file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
