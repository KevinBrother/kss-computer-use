// Wire conformance only: this executable always passes --mock-backend. No real inputs.
import assert from 'node:assert/strict';
import {spawn, spawnSync} from 'node:child_process';
import {createInterface} from 'node:readline';
import {fileURLToPath} from 'node:url';
import {createFrameGapRecorder} from './capture.mjs';

const here = path => fileURLToPath(new URL(path, import.meta.url));
const child = spawn(here('../../target/release/kss-computer-use'), ['--mock-backend'],
  {stdio: ['pipe', 'pipe', 'ignore']});
const closed = new Promise((resolve, reject) => {
  child.once('error', reject); child.once('close', (code, signal) => resolve([code, signal]));
});
const timer = setTimeout(() => child.kill('SIGKILL'), 15000);
const lines = createInterface({input: child.stdout})[Symbol.asyncIterator]();
let sequence = 0;
function send(message) { child.stdin.write(JSON.stringify({jsonrpc:'2.0', ...message})+'\n'); }
async function rpc(method, params, allowToolError = false) {
  const id = ++sequence; send({method, params, id});
  for (;;) {
    const {value,done} = await lines.next(); assert.ok(!done, 'mock transport closed');
    const reply = JSON.parse(value);
    if (reply.id !== id) continue;
    assert.ok(reply.result && !reply.error && (allowToolError || !reply.result.isError), 'mock RPC failed');
    return reply.result;
  }
}
const call = name => args => rpc('tools/call', {name, arguments: args});
const meta = r => JSON.parse(r.content.find(b => b.type === 'text').text);
try {
  await rpc('initialize', {protocolVersion:'2024-11-05', capabilities:{}, clientInfo:{name:'frame-gap-smoke',version:'1'}});
  send({method:'notifications/initialized'});
  const {session_id} = meta(await call('computer_open')({max_width:32,max_height:32}));
  const r = createFrameGapRecorder();
  const frame = meta(await r.observe({session_id}, call('computer_observe')));
  const req = {session_id, based_on:frame.observation_id, request_id:'smoke-private', action:{kind:'move',position:[1,1]}};
  const step = meta(await r.step(req, call('computer_step')));
  assert.equal(step.input_outcome,'dispatched');
  const trace = r.exportTrace();
  assert.deepEqual(trace.events.map(e => e.kind), ['frame','action','frame']);
  assert.equal(trace.events[1].basis,trace.events[0].id);
  const output = spawnSync('python3',['-B',here('report.py'),'-'], {input:JSON.stringify(trace),encoding:'utf8',timeout:5000});
  assert.equal(output.status,0,'Python reporter rejected the recorded trace');
  const report = JSON.parse(output.stdout);
  assert.equal(report.gap_count, 1);
  assert.equal(report.gaps[0].basis, trace.events[0].id);
  assert.equal(report.gaps[0].assistant_cycle_overlap_ms, null);
  // A failed validation does not necessarily register its request ID on the server.
  const attempt = args => rpc('tools/call', {name:'computer_step', arguments:args}, true);
  const r2 = createFrameGapRecorder();
  const observe = async () => meta(await r2.observe({session_id}, call('computer_observe'))).observation_id;
  const idA = await observe();
  const x = {...req, based_on:idA, request_id:'wire-repeat', action:{kind:'move',position:[-1,-1]}};
  assert.equal(meta(await r2.step(x, attempt)).input_outcome, 'not_started');
  const idB = await observe();
  assert.equal(meta(await r2.step({...req, request_id:x.request_id, based_on:idB}, attempt)).input_outcome, 'dispatched');
  assert.equal(meta(await r2.step({...req, request_id:'wire-stale', based_on:idB}, attempt)).input_outcome, 'not_started');
  assert.equal(r2.exportTrace().events.at(-1).basis,null,'do not pair across a possibly executed repeated request');
  // macOS-only short form; keep the same real wire contract, mock inputs only.
  if (process.platform === 'darwin') {
    const {createMacShortStep} = await import('../macos-short-step/client.mjs');
    const c = createMacShortStep({platform:'macos',session_id,observe:call('computer_observe'),step:attempt});
    const first = await c.observe(); assert.ok(first.frame);
    await assert.rejects(async () => c.click(first.frame,32,0)); // outside 32x32; valid basis remains
    const moved = await c.click(first.frame,2,2);
    assert.ok(moved.frame); assert.notEqual(moved.frame, first.frame);
    assert.equal(moved.input_outcome,'dispatched');
    await assert.rejects(async () => c.step(first.frame,{kind:'move',position:[1,1]}));
  }
  await call('computer_close')({session_id});
  child.stdin.end(); assert.deepEqual(await closed,[0,null]);
  console.log('PASS: release mock stdio → capture → paired action → Python report');
} finally {
  clearTimeout(timer);
  child.stdin.destroy(); if (child.exitCode === null && child.signalCode === null) child.kill();
  await closed;
}
