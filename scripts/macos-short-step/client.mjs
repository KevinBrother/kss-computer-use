import { randomUUID } from 'node:crypto';
import { isDeepStrictEqual } from 'node:util';

const id = s => typeof s === 'string' && s.trim().length > 0;
const positive = n => Number.isSafeInteger(n) && n > 0;
const clean = c => c === 'released' || c === 'not_needed';
const unsafeCleanup = c => c === 'failed' || c === 'unknown';
const flagged = m => m?.isError || m?.is_error || m?.step_is_error || m?.error || m?.delivery_error || m?.cancelled || m?.image_available === false;

// Confirm one image *envelope*, not the pixels or model visibility. Never copy or
// decode the full PNG. DSH normally supplies an admitted attachment reference.
function delivered(block, obs) {
  if (!positive(obs?.width_px) || !positive(obs?.height_px)) return false;
  const ref = block?.attachment;
  if (ref) return id(ref.attachmentId) && ['image/png','image/webp','image/jpeg','image/gif'].includes(ref.mediaType) &&
    positive(ref.bytes) && ref.width === obs.width_px && ref.height === obs.height_px;
  const s = block?.data;
  if (block?.mimeType !== 'image/png' || typeof s !== 'string' || s.length < 80 || s.length % 4 ||
      !s.startsWith('iVBORw0KGgoAAAANSUhEU') || /[^A-Za-z0-9+/=]/.test(s)) return false;
  const padding = s.indexOf('=');
  if (padding !== -1 && (padding < s.length - 2 || !s.endsWith('='))) return false;
  try {
    const header = Buffer.from(s.slice(0,32),'base64');
    return header.readUInt32BE(16) === obs.width_px && header.readUInt32BE(20) === obs.height_px &&
      atob(s.slice(-24)).endsWith('\x00\x00\x00\x00IEND\xae\x42\x60\x82');
  } catch { return false; }
}

function unpack(reply) {
  const blocks = Array.isArray(reply?.content) ? reply.content : [];
  const images = blocks.filter(b => b?.type === 'image'), texts = blocks.filter(b => b?.type === 'text');
  const metas = reply?.structuredContent === undefined ? [] : [reply.structuredContent];
  let invalid = texts.length > 1;
  for (const b of texts) {
    try { metas.push(JSON.parse(b.text)); } catch { invalid = true; }
  }
  const meta = metas[0];
  let conflict = metas.some(m => !isDeepStrictEqual(m,meta));
  const envelopes = [reply,...metas], facts = {};
  // The wrapper may repeat some facts but normally only carries content/isError.
  // Never pick a preferred witness for a disputed outcome, even in diagnostics.
  for (const key of ['input_outcome','observation_outcome','cleanup_outcome','cancelled','request_id',
    'session_id','image_available','error','delivery_error']) {
    // Optional SDK diagnostics can originate in just the wrapper. Only two
    // *present*, differing diagnostics dispute one another.
    const diagnostic = key === 'error' || key === 'delivery_error';
    const values = metas.map(m => m?.[key]).filter(v => !diagnostic || v !== undefined);
    if (reply?.[key] !== undefined) values.push(reply[key]);
    if (values.some(v => !isDeepStrictEqual(v,values[0]))) conflict = true;
    else if (values[0] !== undefined) facts[key] = values[0];
  }
  invalid ||= !meta || typeof meta !== 'object' || Array.isArray(meta) || conflict;
  return {meta, facts, invalid, conflict, unsafe: envelopes.some(m => unsafeCleanup(m?.cleanup_outcome)),
    uncertain: envelopes.some(m => ['partial','unknown'].includes(m?.input_outcome)),
    image: images.length === 1 ? images[0] : undefined};
}

function brief(error) {
  if (!error) return undefined;
  // Native diagnostics can contain arbitrary data. Keep only bounded code/message,
  // never the result, screenshot, action, or embedded diagnostic objects.
  return {code: String(error.code ?? 'tool_error').slice(0,80),
    ...(typeof error.message === 'string' && {message:error.message.slice(0,240)})};
}

/**
 * Bind *one* already-open, independently verified macOS session in native-vision
 * DSH run_code. Pass the original SDK methods, not a transport or screenshot
 * reader. Use one client exclusively; do not mix captures/inputs or rebind to
 * bypass a recovery stop. Never opens, closes, picks a target, or retries.
 *
 * const c = createMacShortStep({session_id,platform,observe:tools.mcp__computer__computer_observe,step:tools.mcp__computer__computer_step});
 * const f = await c.observe(); f                  // inspect the tool-delivered image
 * const g = await c.click(f.frame, x, y); g      // next turn, caller's inspected image pixels
 * const h = await c.step(g.frame, action); h     // for another native action
 * An admitted attachment or plausible raw PNG is NOT proof of visibility: only
 * act if you actually see the image, verify the prior effect and see a clear target.
 *
 * Frames are frozen objects: pass the original reference, not a copy, number,
 * or a 'latest' variable silently rebound to another observation. next:'observe'
 * requires an explicit fresh look. 'recover' locks this client: inspect the
 * original get_step(request_id) and reassess/close via the normal SDK; do not
 * replay. 'close' requires the original close tool. No automatic recovery calls.
 * If a hard run_code termination loses the request_id, stop and close; never replay.
 */
export function createMacShortStep({session_id, platform, observe, step}) {
  if (platform !== 'macos' || !id(session_id) || typeof observe !== 'function' || typeof step !== 'function')
    throw new TypeError('expected macos platform, an open session_id and original observe/step SDK functions');
  const seen = new Set(); // opaque observation IDs only; detect even non-consecutive replays
  let current, busy = false, stop;

  async function invoke(method, frame, action) {
    const isStep = method !== 'observe';
    if (busy) throw new Error('a short-step call is already in flight');
    if (stop) throw Object.assign(new Error('shortcut stopped: ' + stop.next), stop);
    if (isStep && (!current || current.frame !== frame)) throw new Error('expected original current frame from this client');
    if (method === 'click') {
      const [x,y] = action.position;
      if (!Number.isSafeInteger(x) || !Number.isSafeInteger(y) || x < 0 || y < 0 || x >= current.width || y >= current.height)
        throw new RangeError('click requires integer pixels inside the inspected frame');
    }
    const request_id = isStep ? randomUUID() : undefined, based_on = current?.basis;
    current = undefined; busy = true;
    try {
      const reply = isStep ? await step({session_id, based_on, request_id, action}) : await observe({session_id});
      const {meta,facts,invalid,conflict,unsafe,uncertain,image} = unpack(reply);
      const out = isStep ? {request_id} : {};
      for (const k of ['input_outcome','observation_outcome','cleanup_outcome']) {
        if (typeof facts[k] === 'string') out[k] = facts[k];
      }
      if (typeof facts.cancelled === 'boolean') out.cancelled = facts.cancelled;
      if (facts.error) out.error = brief(facts.error);
      if (facts.delivery_error) out.delivery_error = brief(facts.delivery_error);
      if (reply?.isError || reply?.is_error || meta?.is_error || meta?.step_is_error) out.is_error = true;
      const obs = isStep ? meta?.observation : meta;
      // Recovery takes precedence over a superficially available image. In
      // particular, an unmatched request cannot attest that THIS input is done.
      if (conflict) out.reason = 'metadata_conflict';
      if (unsafe) out.next = 'close';
      else if (conflict || uncertain || (isStep && (invalid || meta.request_id !== request_id || !clean(meta.cleanup_outcome) ||
          !['dispatched','not_started'].includes(meta.input_outcome)))) out.next = 'recover';
      else if (invalid || flagged(reply) || flagged(meta) || flagged(obs) || obs?.session_id !== session_id ||
          (!isStep && meta.observation_outcome !== undefined && meta.observation_outcome !== 'available') ||
          !id(obs?.observation_id) || seen.has(obs.observation_id) || !delivered(image,obs) ||
          (isStep && (meta.input_outcome !== 'dispatched' || meta.observation_outcome !== 'available' ||
            meta.image_available !== true || meta.cancelled !== false || obs.settled !== true))) out.next = 'observe';
      else {
        seen.add(obs.observation_id);
        out.frame = Object.freeze({n:seen.size});
        out.width_px = obs.width_px; out.height_px = obs.height_px;
        current = {frame:out.frame,basis:obs.observation_id,width:obs.width_px,height:obs.height_px};
      }
      if (out.next === 'close' || out.next === 'recover') stop = {next:out.next,request_id};
      return out;
    } catch (cause) {
      // Tool exceptions aren't evidence of not_started. Keep the original cause
      // for the caller without holding it (or the arguments) in client state.
      const next = unsafeCleanup(cause?.cleanup_outcome) ? 'close' : isStep ? 'recover' : 'observe';
      if (next !== 'observe') stop = {next,request_id};
      const key = request_id ? ' (request_id: ' + request_id + ')' : '';
      throw Object.assign(new Error('short-step call failed: ' + next + key, {cause}), {next,request_id});
    } finally { busy = false; }
  }
  return Object.freeze({
    observe: () => invoke('observe'),
    step: (frame,action) => invoke('step',frame,action),
    click: (frame,x,y) => invoke('click',frame,{kind:'click',position:[x,y]}),
  });
}
