import test from 'node:test';
import assert from 'node:assert/strict';
import { createMacShortStep } from './client.mjs';

// Synthetic SDK envelopes only. No session, screenshots, tool server or desktop required.
const session_id = 'session-A';
const meta = (observation_id, changes) => ({ session_id, observation_id, width_px: 1, height_px: 1, settled: false, ...changes });
const image = { type: 'image', attachment: { attachmentId: 'private-ref', mediaType: 'image/png', bytes: 73, width: 1, height: 1 } };
const png = { type:'image', mimeType:'image/png', data:'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR4nGNgAAIAAAUAAXpeqz8AAAAASUVORK5CYII=' };
const text = m => ({type:'text', text: JSON.stringify(m)});
const pack = (m, img = image) => ({ content: [img, text(m)] });
const done = (req, changes) => ({request_id: req, input_outcome:'dispatched', observation_outcome:'available', cleanup_outcome:'not_needed', image_available:true, cancelled:false, observation:meta('obs-B',{settled:true,image_available:true}), ...changes});
const move = {kind:'move',position:[0,0]};
function setup(overrides) {
  let n = 0; const calls = [];
  const sdk = {observe: () => pack(meta('obs-' + ++n)), step: a => pack(done(a.request_id)), ...overrides};
  const client = createMacShortStep({platform:'macos',session_id,
    observe: a => { calls.push(['observe',a]); return sdk.observe(a); },
    step: a => { calls.push(['step',a]); return sdk.step(a); }});
  return {client,calls};
}

test('even an observe envelope with image cannot hide a failed capture or unsafe input',async()=>{
  for (const [extra,next] of [[{input_outcome:'partial'},'recover'],[{observation_outcome:'failed'},'observe'],[{cleanup_outcome:'unknown'},'close']]) {
    const {client:c} = setup({observe:()=>pack(meta('bad',extra))});
    const out=await c.observe(); assert.equal(out.next,next); assert.equal(out.frame,undefined);
  }
});

test('exception on observe has no phantom request_id and retires the previous token',async()=>{
  let first=true; const cause = new Error('capture disconnected'); const {client:c,calls} = setup({observe(){if(first){first=false;return pack(meta('a'))}throw cause}});
  const f=await c.observe(); await assert.rejects(c.observe(),e=>e.cause===cause && e.request_id===undefined && e.next==='observe');
  await assert.rejects(c.step(f.frame,move)); assert.equal(calls.length,2);
});

test('explicit click rejects invalid pixels without spending the original frame, then submits exactly once', async () => {
  const {client:c,calls} = setup({observe:()=>pack(meta('view',{width_px:8,height_px:5}),
    {...image,attachment:{...image.attachment,width:8,height:5}})});
  const f = await c.observe(); f.width_px = 999; // editing public metadata cannot widen the bounds
  for (const [x,y] of [[8,0],[0,5],[-1,0],[0,-1],[0.5,0],[0,NaN],['1',0],[null,0],[0,undefined],[Infinity,0]]) {
    await assert.rejects(c.click(f.frame,x,y),/pixel/);
  }
  await assert.rejects(c.click({...f.frame},0,0),/frame/);
  assert.equal(calls.length,1);
  const g = await c.click(f.frame,7,4);
  assert.ok(g.frame); assert.deepEqual(calls[1],['step',{session_id,request_id:g.request_id,
    based_on:'view',action:{kind:'click',position:[7,4]}}]);
  await assert.rejects(c.click(f.frame,0,0),/frame/); assert.equal(calls.length,2);
});

for (const source of ['top','structured','text']) {
  for (const [key,different,next] of [['input_outcome','not_started','recover'],['input_outcome','partial','recover'],
    ['observation_outcome','failed','recover'],['cleanup_outcome','unknown','close'],['cancelled',true,'recover']]) {
    test(source+' conflict: never assert a definite '+key+' or mint a frame',async()=>{
      const {client:c,calls} = setup({step:a=>{
        const m = done(a.request_id), conflicting = {...m,[key]:different};
        const r = {...pack(source==='text'?conflicting:m),structuredContent:source==='structured'?conflicting:m};
        if (source==='top') r[key]=different;
        return r;
      }});
      const f = await c.observe(), g = await c.step(f.frame,move);
      assert.equal(g[key],undefined); assert.equal(g.frame,undefined); assert.equal(g.next,next);
      assert.equal(g.reason,'metadata_conflict'); assert.equal(g.request_id,calls[1][1].request_id);
      await assert.rejects(c.observe(),new RegExp(next));
    });
  }
}

test('matching PNG header and tail do not excuse an invalid base64 alphabet or padding in the middle',async()=>{
  for (const char of ['!', '=', '\n']) {
    const corrupt = {...png,data:png.data.slice(0,44)+char+png.data.slice(45)};
    const {client:c} = setup({observe:()=>pack(meta('bad'),corrupt)});
    const f = await c.observe(); assert.equal(f.frame,undefined); assert.equal(f.next,'observe');
  }
});

test('explicit macOS binding; no implicit open or native call at construction', () => {
  const {calls} = setup(); assert.deepEqual(calls, []);
  const options = {session_id, platform:'macos', observe(){}, step(){}};
  for (const patch of [{platform:'windows'},{platform:undefined},{session_id:''},{step:undefined}])
    assert.throws(() => createMacShortStep({...options,...patch}), TypeError);
});

test('one exact SDK call per decision, each against the inspected immutable frame', async () => {
  const {client:c,calls} = setup({observe: () => ({structuredContent:meta('obs-A'),content:[png]})});
  const f = await c.observe(); assert.ok(f.frame); assert.equal(f.width_px,1); assert.equal(f.height_px,1);
  const g = await c.step(f.frame,move); assert.ok(g.frame); assert.notEqual(f.frame,g.frame);
  assert.equal(g.input_outcome,'dispatched'); assert.equal(g.cleanup_outcome,'not_needed');
  assert.equal(g.observation_outcome,'available'); assert.equal(typeof g.request_id,'string');
  await assert.rejects(c.step(f.frame,move),/frame/);
  const h = await c.step(g.frame,move); assert.notEqual(h.request_id,g.request_id);
  assert.deepEqual(calls,[['observe',{session_id}],['step',{session_id,request_id:g.request_id,based_on:'obs-A',action:move}],['step',{session_id,request_id:h.request_id,based_on:'obs-B',action:move}]]);
  assert.doesNotMatch(JSON.stringify([f,g,h]),/iVBOR|private-ref|obs-A|obs-B|position/);
});

test('never accepts a missing, superseded, copied or other-client frame', async () => {
  const {client:c,calls} = setup();
  const d = createMacShortStep({platform:'macos',session_id:'session-B',observe:()=>pack(meta('same',{session_id:'session-B'})),step(){assert.fail()}});
  const a = await c.observe(), b = await c.observe(), x = await d.observe();
  for (const frame of [a.frame,x.frame,undefined,null,{...b.frame}]) await assert.rejects(c.step(frame,move),/frame/);
  assert.equal(calls.length,2); assert.ok((await c.step(b.frame,move)).frame);
});

test('overlapping calls refuse locally rather than queue or invalidate the in-flight decision',async()=>{
  let resolve; const {client:c,calls} = setup({step: a => new Promise(r=>{resolve=()=>r(pack(done(a.request_id)))} )});
  const f = await c.observe(), pending = c.step(f.frame,move);
  await assert.rejects(c.observe(),/in flight/); await assert.rejects(c.step(f.frame,move),/in flight/);
  resolve(); assert.ok((await pending).frame); assert.equal(calls.length,2);
});

test('only a single delivered image paired with matching unambiguous fresh metadata issues a token',async()=>{
  const a = meta('obs-A');
  for (const bad of [{content:[text(a)]},pack(a,{type:'image'}),pack(a,{...png,data:png.data.slice(0,-16)}),
    {content:[image,image,text(a)]},{content:[image,text(a),text(a)]},{content:[image,{type:'text',text:'not JSON'}]},
    pack({...a,session_id:'wrong'}),pack({...a,observation_id:''}),pack({...a,width_px:0}),pack({...a,height_px:2}),
    {...pack(a),structuredContent:{...a,observation_id:'different'}},pack({...a,image_available:false}),{...pack(a),isError:true}]) {
    let next; const {client:c,calls} = setup({observe:()=>next}); next=pack(meta('first')); const old = await c.observe(); next=bad;
    assert.equal((await c.observe()).frame,undefined); await assert.rejects(c.step(old.frame,move)); assert.equal(calls.length,2);
  }
  const {client:c} = setup({observe:()=>pack(a)}); assert.ok((await c.observe()).frame); assert.equal((await c.observe()).frame,undefined);
});

for (const [changes, next] of [
  [{input_outcome:'partial'},'recover'],[{input_outcome:'unknown'},'recover'],[{input_outcome:undefined},'recover'],
  [{cleanup_outcome:'failed'},'close'],[{cleanup_outcome:'unknown'},'close'],[{cleanup_outcome:undefined},'recover'],
  [{request_id:'someone-else'},'recover'],[{error:{code:'capture_error',message:'cannot capture'},observation_outcome:'failed'},'observe'],
  [{delivery_error:{code:'output_budget'},image_available:false},'observe'],[{observation_outcome:'skipped'},'observe'],
  [{cancelled:true},'observe'],[{observation:meta('obs-B',{settled:false})},'observe'],
]) test('unsafe step never becomes a frame: '+JSON.stringify(changes),async()=>{
  const {client:c,calls} = setup({step:a=>pack(done(a.request_id,changes))});
  const f = await c.observe(), bad = await c.step(f.frame,move);
  assert.equal(bad.frame,undefined); assert.equal(bad.next,next); assert.equal(bad.request_id,calls[1][1].request_id);
  for (const k of ['input_outcome','cleanup_outcome','observation_outcome']) if (changes[k]) assert.equal(bad[k],changes[k]);
  if (changes.error) assert.equal(bad.error.code,changes.error.code);
  if (changes.delivery_error) assert.equal(bad.delivery_error.code,changes.delivery_error.code);
  await assert.rejects(c.step(f.frame,move));
  if (next !== 'observe') await assert.rejects(c.observe(),new RegExp(next)); else assert.ok((await c.observe()).frame);
  assert.equal(calls.filter(x=>x[0]==='step').length,1);
});

test('SDK-level diagnostics are not discarded when the inner metadata has no error field',async()=>{
  const err = {code:'capture_error',message:'capture did not finish'};
  const {client:c} = setup({step:a=>({...pack(done(a.request_id)),isError:true,error:err})});
  const f = await c.observe(), g = await c.step(f.frame,move);
  assert.deepEqual(g.error,err); assert.ok(g.next); assert.equal(g.frame,undefined);
});

test('transport rejection preserves the thrown cause and submitted request ID; no blind retries',async()=>{
  const cause = new Error('SDK connection closed'); const {client:c,calls} = setup({step(){throw cause}}); const f = await c.observe();
  await assert.rejects(c.step(f.frame,move),e=>e.cause===cause && e.request_id===calls[1][1].request_id && e.message.includes(e.request_id) && e.next==='recover');
  await assert.rejects(c.step(f.frame,move),/recover/); await assert.rejects(c.observe(),/recover/); assert.equal(calls.length,2);
});

test('conflicting text/structured outcomes cannot hide unsafe cleanup',async()=>{
  const {client:c} = setup({step:a=>({...pack(done(a.request_id)),structuredContent:done(a.request_id,{cleanup_outcome:'failed'})})});
  const f = await c.observe(); const g = await c.step(f.frame,move); assert.equal(g.next,'close'); assert.equal(g.frame,undefined);
  assert.equal(g.reason,'metadata_conflict'); assert.equal(g.cleanup_outcome,undefined);
  await assert.rejects(c.observe(),/close/);
});
