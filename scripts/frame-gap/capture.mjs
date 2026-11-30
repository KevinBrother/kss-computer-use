/**
 * Zero dependencies, no I/O. Import this factory or paste it (without 'export')
 * in a persistent DSH run_code scope. Use one instance for one entire session;
 * route every observe/step through it, with no out-of-band inputs or captures.
 *
 *   const r = createFrameGapRecorder();
 *   const observed = await r.observe(observeArgs, tools.mcp__computer__computer_observe);
 *   const stepped = await r.step(stepArgs, tools.mcp__computer__computer_step);
 *   console.log(r.exportTrace()); // not the raw results or arguments
 *
 * Pass { now: () => milliseconds } to use another shared monotonic clock.
 * A broken clock ends this trace permanently; tool calls still pass through.
 * Start a new recorder (and a fresh observe) for a new measurement window.
 * Measures receipt by the caller, not model visibility or OS dispatch time.
 */
export function createFrameGapRecorder({ now = () => performance.now() } = {}) {
  const events = [], seenFrames = new Set(), seenRequests = new Set();
  let session, current, nextId = 1, busy = false;
  let recording = true, lastTime = 0;
  const hasId = value => typeof value === 'string' && value.length > 0;

  function timestamp() {
    try {
      const time = now();
      if (Number.isFinite(time) && time >= lastTime && time <= Number.MAX_SAFE_INTEGER) {
        lastTime = time;
        return time;
      }
    } catch { /* Instrumentation failure must never prevent or retry an input. */ }
    recording = false;
    current = undefined;
    seenFrames.clear();
    seenRequests.clear();
  }

  function isDeliveredImage(block) {
    if (block?.type !== 'image') return false;
    // Cheap transport envelope check, not pixel decoding or proof of model delivery.
    if (block.mimeType === 'image/png' && typeof block.data === 'string') {
      const s = block.data;
      if (s.length < 80 || s.length % 4 || !s.startsWith('iVBORw0KGgoAAAANSUhEU')) return false;
      return atob(s.slice(-24)).endsWith('\x00\x00\x00\x00IEND\xae\x42\x60\x82');
    }
    // DSH also projects admitted image blocks to immutable attachment references.
    const ref = block.attachment;
    return hasId(ref?.attachmentId) && ['image/png','image/webp','image/jpeg','image/gif'].includes(ref.mediaType) &&
      Number.isSafeInteger(ref.bytes) && ref.bytes > 0;
  }

  function deliveredId(reply, isStep, requestId) {
    if (!Array.isArray(reply?.content) || reply.isError || reply.is_error || reply.error) return;
    const images = reply.content.filter(block => block?.type === 'image');
    if (images.length !== 1 || !isDeliveredImage(images[0])) return;
    const texts = reply.content.filter(block => block?.type === 'text');
    if (texts.length > 1) return; // do not guess which metadata describes this image
    const candidates = [];
    if (texts.length) candidates.push(JSON.parse(texts[0].text));
    if (reply.structuredContent !== undefined) candidates.push(reply.structuredContent);
    let id;
    for (const meta of candidates) {
      if (!meta || meta.error || meta.is_error || meta.step_is_error || meta.cancelled || meta.image_available === false) return;
      if (isStep && (meta.request_id !== requestId || meta.input_outcome !== 'dispatched' ||
          meta.observation_outcome !== 'available' || !['not_needed','released'].includes(meta.cleanup_outcome))) return;
      const obs = isStep ? meta.observation : meta;
      if (obs?.session_id !== session || obs.image_available === false || !hasId(obs.observation_id)) return;
      if (id !== undefined && id !== obs.observation_id) return;
      id = obs.observation_id;
    }
    return id;
  }

  async function invoke(isStep, args, call) {
    if (busy) throw new Error('a recorder call is already in flight');
    if (typeof call !== 'function' || !hasId(args?.session_id)) throw new TypeError('expected tool function and session_id');
    if (session !== undefined && args.session_id !== session) throw new Error('recorder is bound to another session');
    const requestId = isStep ? args.request_id : undefined;
    if (isStep && !hasId(requestId)) throw new TypeError('expected step request_id');
    busy = true;
    session = args.session_id;
    try {
      if (!recording) return await call(args);
      // A repeated key may replay a stored result OR execute if validation
      // failed before registration. Neither the old basis nor this reply is
      // fresh evidence. Forward exactly once and resume from a later frame.
      if (isStep && seenRequests.has(requestId)) {
        current = undefined;
        return await call(args);
      }
      if (isStep) {
        const basis = current && args.based_on === current.raw ? current.id : null;
        const at_ms = timestamp();
        if (at_ms === undefined) return await call(args);
        events.push({ kind: 'action', basis, at_ms });
        seenRequests.add(requestId);
      }
      current = undefined; // a rejection or unusable reply MUST NOT revive the old frame
      const reply = await call(args);
      const at_ms = timestamp(); // arrival, before inspecting or parsing any block
      if (at_ms === undefined) return reply;
      try {
        const raw = deliveredId(reply, isStep, requestId);
        if (raw !== undefined && !seenFrames.has(raw)) {
          seenFrames.add(raw);
          const id = nextId++;
          events.push({ kind: 'frame', id, at_ms });
          current = { raw, id };
        }
      } catch {
        // Malformed metadata is missing evidence,
        // not a failed tool call. Never encourage retries of an executed input.
      }
      return reply;
    } finally {
      busy = false;
    }
  }

  return {
    observe: (args, call) => invoke(false, args, call),
    step: (args, call) => invoke(true, args, call),
    exportTrace: () => ({ version: 1, events: events.map(event => ({ ...event })) }),
  };
}
