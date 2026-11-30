import assert from 'node:assert/strict';
import test from 'node:test';
import { createFrameGapRecorder } from './capture.mjs';

// Synthetic transport facts only: no screenshot fixture or desktop access.
const session_id = 'private-session';
const metadata = observation_id => ({ session_id, observation_id });
const png = { type: 'image', mimeType: 'image/png', data: 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR4nGNgAAIAAAUAAXpeqz8AAAAASUVORK5CYII=' }; // synthetic 1×1 PNG
const text = value => ({ type: 'text', text: JSON.stringify(value) });
const reply = (value, image = png) => ({ content: [text(value), image] });
const done = (request_id, id) => ({ request_id, observation: metadata(id), image_available: true,
  input_outcome: 'dispatched', observation_outcome: 'available', cleanup_outcome: 'not_needed', cancelled: false });
const args = (request_id, based_on) => ({ session_id, request_id, based_on,
  action: { kind: 'type_text', text: 'https://private.invalid/secret' } });
const capture = (r, id) => r.observe({ session_id }, () => reply(metadata(id)));
const frame = (id, at_ms) => ({ kind: 'frame', id, at_ms });
const action = (basis, at_ms) => ({ kind: 'action', basis, at_ms });
const fixedClockRecorder = () => createFrameGapRecorder({ now: () => 10 });

test('full reply first, action before submit; chain step frames without extra calls', async () => {
  let t = 0, calls = 0, resolveObserve;
  const r = createFrameGapRecorder({ now: () => t });
  const initial = reply(metadata('private-a'));
  const observing = r.observe({ session_id }, () => { calls++; return new Promise(y => { resolveObserve = y; }); });
  assert.deepEqual(r.exportTrace(), { version: 1, events: [] });
  t = 101.25; resolveObserve(initial);
  assert.equal(await observing, initial);
  t = 135; const input = args('private-req', 'private-a');
  const output = reply(done(input.request_id, 'private-b'));
  assert.equal(await r.step(input, received => {
    calls++; assert.equal(received, input);
    assert.deepEqual(r.exportTrace().events, [frame(1, 101.25), action(1, 135)]);
    t = 141.75; return output;
  }), output);
  t = 190; await r.step(args('second', 'private-b'), () => { calls++; return {}; });
  const expected = { version: 1, events: [frame(1,101.25), action(1,135), frame(2,141.75), action(2,190)] };
  assert.equal(calls, 3);
  const snap = r.exportTrace(); assert.deepEqual(snap, expected);
  snap.events[0].id = 300; snap.events.splice(1); assert.deepEqual(r.exportTrace(), expected);
});

test('unknown, superseded and duplicate observation IDs never alias a fresh basis', async () => {
  const r = fixedClockRecorder();
  await capture(r, 'older'); await capture(r, 'newer');
  await r.step(args('old', 'older'), () => ({}));
  await capture(r, 'older'); // seeing the same ID again cannot refresh its clock
  await r.step(args('dup', 'older'), () => ({}));
  await r.step(args('new', 'elsewhere'), () => ({}));
  assert.deepEqual(r.exportTrace().events, [frame(1, 10), frame(2, 10), action(null, 10), action(null, 10), action(null, 10)]);
});

test('lost reply and idempotent replay forward once per caller, never measure retransmission', async () => {
  const r = fixedClockRecorder(); await capture(r, 'a');
  const input = args('same-key', 'a'), error = new Error('private transport details'); let calls = 0;
  await assert.rejects(r.step(input, () => { calls++; throw error; }), e => e === error);
  const replay = reply(done(input.request_id, 'b'));
  assert.equal(await r.step(input, () => { calls++; return replay; }), replay);
  await r.step(args('next', 'b'), () => ({}));
  assert.equal(calls, 2); assert.deepEqual(r.exportTrace().events, [frame(1, 10), action(1, 10), action(null, 10)]);
});

test('successful replay after a newer frame neither creates events nor makes the replay current', async () => {
  const r = fixedClockRecorder(); await capture(r, 'a');
  const input = args('one', 'a'), output = reply(done('one', 'b'));
  await r.step(input, () => output); await capture(r, 'c');
  await r.step(input, () => output); await r.step(args('two', 'c'), () => ({}));
  assert.deepEqual(r.exportTrace().events, [frame(1, 10), action(1, 10), frame(2, 10), frame(3, 10), action(null, 10)]);
});

test('a repeated ID can really execute after initial validation rejection; isolate its old and returned bases', async () => {
  const r = fixedClockRecorder();
  await capture(r, 'A');
  await assert.rejects(r.step(args('X', 'A'), () => { throw new Error('not registered'); }));
  await capture(r, 'B');
  const retry = args('X', 'B'), output = reply(done('X', 'C'));
  let calls = 0;
  assert.equal(await r.step(retry, actual => { calls++; assert.equal(actual, retry); return output; }), output);
  assert.equal(calls, 1);
  await r.step(args('Y', 'B'), () => ({})); // B may now be stale
  await capture(r, 'D');
  await r.step(args('Z', 'D'), () => ({}));
  assert.deepEqual(r.exportTrace().events, [frame(1, 10), action(1, 10), frame(2, 10),
    action(null, 10), frame(3, 10), action(3, 10)]);
});

test('overlap and wrong session rejected before dispatch without corrupting a pending call', async () => {
  const r = fixedClockRecorder(); let finish, calls = 0;
  const pending = r.observe({ session_id }, () => new Promise(y => { finish = y; }));
  await assert.rejects(r.step(args('busy','a'), () => calls++), /in flight/);
  finish(reply(metadata('a'))); await pending;
  await assert.rejects(r.observe({ session_id: 'another' }, () => calls++), /session/);
  assert.equal(calls, 0);
  await r.step(args('ok','a'), () => ({})); assert.deepEqual(r.exportTrace().events, [frame(1, 10), action(1, 10)]);
});

test('no new frame on missing image, ambiguous/malformed metadata or cross-session reply', async () => {
  const r = fixedClockRecorder(), value = metadata('bad');
  for (const bad of [null, {}, {content:[text(value)]}, reply(value,{type:'image'}),
    reply(value,{...png,data:''}), reply(value,{...png,data:'iVBORw0KGgo='}),
    reply(value,{...png,data:png.data.slice(0,-16)}), {content:[png,{type:'text',text:'not JSON'}]},
    {content:[png,text(value),text(metadata('conflict'))]}, reply({...value, session_id:'another'}),
    reply({observation_id:'bad'}), {...reply(value), isError:true}, reply({...value,image_available:false})]) {
    await r.observe({session_id}, () => bad);
  }
  assert.deepEqual(r.exportTrace().events, []);
  await capture(r,'valid'); await r.observe({session_id}, () => ({content:[text(value)]}));
  await r.step(args('after-missing','valid'), () => ({}));
  assert.deepEqual(r.exportTrace().events, [frame(1, 10), action(null, 10)]);
});

test('no frame from a partial/cancelled/failed/mismatched step even when it includes image bytes', async () => {
  const changes = [ {input_outcome:'partial'}, {input_outcome:'unknown'}, {cleanup_outcome:'failed'},
    {observation_outcome:'skipped'}, {cancelled:true}, {error:{message:'private'}}, {image_available:false},
    {request_id:'not-this-request'}, {observation:{...metadata('output'),image_available:false}} ];
  for (const patch of changes) {
    const r = fixedClockRecorder(); await capture(r,'basis');
    await r.step(args('one','basis'), () => reply({...done('one','output'), ...patch}));
    await r.step(args('two','output'), () => ({}));
    assert.deepEqual(r.exportTrace().events, [frame(1, 10),action(1, 10),action(null, 10)]);
  }
});

test('DSH image reference and structured-only metadata count; URLs and explanatory text do not', async () => {
  const r = fixedClockRecorder();
  const attachment = {attachmentId:'secret-hash',mediaType:'image/png',width:8,height:12,bytes:54};
  await r.observe({ session_id }, () => ({content:[{type:'image', attachment}],structuredContent:metadata('basis')}));
  for (const image of [{type:'image',attachment:{}},{type:'resource_link',uri:'https://private.invalid/image'},
    {type:'text',text:'[image omitted]'}]) await r.observe({ session_id }, () => reply(metadata('bad'), image));
  assert.deepEqual(r.exportTrace().events, [frame(1, 10)]);
});

test('take receive timestamp immediately on resolution, before inspecting content', async () => {
  let t = 1;
  const r = createFrameGapRecorder({ now: () => t });
  const result = { get content() { t = 99; return [png, text(metadata('a'))]; } };
  assert.equal(await r.observe({ session_id }, () => { t = 23; return result; }), result);
  assert.deepEqual(r.exportTrace().events, [frame(1,23)]);
});

for (const mode of ['nan', 'backwards', 'oversized', 'throw']) {
  for (const failsAt of ['send', 'receive']) {
    test(`clock ${mode} at ${failsAt}: keep trace prefix, forward once, never resume sampling`, async () => {
      let broken = false, calls = 0, clockCalls = 0;
      const r = createFrameGapRecorder({ now: () => {
        clockCalls++;
        if (!broken) return 100;
        if (mode === 'throw') throw new Error('clock unavailable');
        if (mode === 'oversized') return 2 ** 53;
        return mode === 'nan' ? NaN : 90;
      } });
      await capture(r,'a');
      broken = failsAt === 'send';
      const output = reply(done('req','b'));
      assert.equal(await r.step(args('req','a'), () => { calls++; broken = true; return output; }), output);
      broken = false;
      const readsAtFailure = clockCalls;
      await r.observe({ session_id }, () => { calls++; return reply(metadata('c')); });
      await r.step(args('next','c'), () => { calls++; return reply(done('next','d')); });
      assert.equal(calls, 3);
      assert.equal(clockCalls, readsAtFailure);
      assert.deepEqual(r.exportTrace().events, failsAt === 'send' ? [frame(1,100)] : [frame(1,100), action(1,100)]);
    });
  }
}
