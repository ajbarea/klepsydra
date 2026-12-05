// The orchestrator's row on Today (#740): who held the role when, and the
// water the row draws, from every session that ran in the orchestrator's
// pane. Free of the DOM so its rules are tested as plain functions.
import { paint } from "./day.js";

/** A session's live spans: each run of states up to an end (a resumed session has several). */
export function liveSpans(a, end) {
  const out = [];
  for (const sg of a.segments) {
    if (sg.state === "ended") continue;
    const last = out.at(-1);
    if (last && sg.start <= last[1]) last[1] = Math.max(last[1], sg.end);
    else out.push([sg.start, sg.end]);
  }
  for (const sp of out) sp[1] = Math.min(sp[1], end);
  return out.filter(([a0, b0]) => b0 > a0);
}

/**
 * The role's day. One sweep decides who holds it: at each moment, the live
 * session that most recently started or resumed (a handover overlap, a warm
 * backup and a resumed pane all read right). The water is that holder's own
 * states over each stretch, with every member's ask painted on top, so an
 * ask on the role always shows, whoever made it. `holders` are the stretches
 * by face (a restart under the same face is no handover), `handovers` where
 * the face changes, `now` the stretch that reaches `end`, if any, and
 * `current` the one session the row stands for now (its holder, else the
 * last that held it; every reader of the row's session uses it). `faceOf`
 * turns a session into { name, accent, portrait, id }.
 */
export function orchestratorDay(members, end, faceOf) {
  // By first start, then id: the order, and so every tie, never depends on how they came in.
  const sorted = [...members].sort((a, b) => a.segments[0].start - b.segments[0].start || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  const spans = sorted.flatMap((m, i) => liveSpans(m, end).map(([a0, b0]) => ({ a: a0, b: b0, m, i })));
  const cuts = [...new Set(spans.flatMap((x) => [x.a, x.b]))].sort((x, y) => x - y);
  const held = []; // [from, to, member], contiguous by member
  for (let k = 0; k + 1 < cuts.length; k++) {
    const [a0, b0] = [cuts[k], cuts[k + 1]];
    let best = null;
    // The newest start wins; two at the same second go to the later session in that order.
    for (const x of spans) if (x.a <= a0 && x.b >= b0 && (!best || x.a > best.a || (x.a === best.a && x.i > best.i))) best = x;
    if (!best) continue;
    const last = held.at(-1);
    if (last && last[2] === best.m && last[1] === a0) last[1] = b0;
    else held.push([a0, b0, best.m]);
  }
  let segs = [];
  for (const [a0, b0, m] of held) {
    for (const sg of m.segments) {
      if (sg.state === "ended" || sg.end <= a0 || sg.start >= b0) continue;
      segs.push({ ...sg, start: Math.max(sg.start, a0), end: Math.min(sg.end, b0) });
    }
  }
  segs.sort((x, y) => x.start - y.start);
  for (const m of sorted) for (const sg of m.segments) if (sg.state === "waiting_you") segs = paint(segs, sg.start, Math.min(sg.end, end), "waiting_you", sg.note ?? "");
  const lastTo = held.length ? held.at(-1)[1] : (sorted[0]?.segments[0]?.start ?? end);
  if (lastTo < end) segs.push({ start: lastTo, end, state: "ended", note: "exited", source: "" });
  segs = segs.filter((x) => x.end > x.start);
  const holders = [];
  for (const [from, to, m] of held) {
    const f = faceOf(m), last = holders.at(-1);
    if (last && last.name === f.name && last.to === from) { last.to = to; continue; }
    holders.push({ from, to, ...f });
  }
  const handovers = holders.slice(1)
    .map((h, i) => ({ at: h.from, from: holders[i].name, to: h.name, portrait: h.portrait, accent: h.accent }))
    .filter((ho) => ho.from !== ho.to);
  const now = holders.at(-1)?.to >= end ? holders.at(-1) : null;
  // The one session the row stands for now: the holder, else the last one that held it, else the newest.
  const current = (now ? held.at(-1)[2] : null) ?? held.at(-1)?.[2] ?? sorted.at(-1) ?? null;
  return { held, holders, handovers, segs, now, current, members: sorted };
}

/** Who held the role at `t`, or null. */
export function holderAt(r, t) {
  return r.holders?.find((h) => t >= h.from && t < h.to) ?? null;
}
