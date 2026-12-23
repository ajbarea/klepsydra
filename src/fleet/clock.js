// The water clock: the fleet's last 24 hours, one river per agent,
// flowing left to right into now, with the heavy lock as a sluice across the
// top and a pool that turns amber while someone waits on you. Ported from the
// Streams mockup (docs/mockups/2026-12-01-water-clock/streams); fed a fleet
// day by day.js. One rAF loop, only while the clock shows, the page is
// visible and motion is allowed; reduced motion gets one still frame.
import { OVERLAYS } from "./dom.js";
import { resting } from "./rest.js";
import { AXIS_H, CANAL, edgeTag, GAP_H, gateSize, mostOf, SIZES, shareRoom, streamsDensity } from "./calm.js";
import { fold, goneStill, jobSpend, lockAt, lockWords, needsYou, runsEdge, shipped, spanLabel, spendTotal } from "./day.js";
import { wheelIntent, zoomFactor } from "./gesture.js";
import { holderAt, orchestratorDay } from "./orch.js";
import { wheelPixels } from "../zoom.js";
import { accentLight, bothTones } from "./model.js";

const MARK = {
  commit: '<svg viewBox="0 0 16 18" aria-hidden="true"><circle cx="8" cy="9" r="3.2" fill="var(--mark)" stroke="var(--plinth-bg)"/></svg>',
  pr_open: '<svg viewBox="0 0 16 18" aria-hidden="true"><path d="M4 16V2" stroke="var(--mark)" stroke-width="1.4"/><path d="M4 2l9 3-9 3z" fill="var(--band-gold)"/></svg>',
  pr_merge: '<svg viewBox="0 0 16 18" aria-hidden="true"><path d="M8 3l5 6-5 6-5-6z" fill="var(--band-gold)" stroke="var(--plinth-bg)"/></svg>',
  ci_red: '<svg viewBox="0 0 16 18" aria-hidden="true"><path d="M3 4l10 10M13 4 3 14" stroke="var(--red)" stroke-width="2.4" stroke-linecap="round"/></svg>',
};

/**
 * The clock in `root` (the wall's #water-clock). `onAnswer(id, button, note)`
 * opens a waiting session's terminal (the app only); `onReplay(t)` asks for
 * the day as it stood at epoch second `t` (null: now). `log` is createLog's.
 *
 * On the desktop it is calm (#1016): the streams take the window, `controls`
 * (a slot in the page's bar) holds the range and Details, and `density()` says
 * the wall's saved card density, which sizes the rows (calm.js). The phone's
 * layout and the served wall's stay as they were.
 */
export function createClock({ root, log, onAnswer = null, onReplay = () => {}, controls = null, density = () => "auto" }) {
let replaying = false;
let started = false;

// ---------------------------------------------------------------- constants
const ST = { none: 0, working: 1, tool_wait: 2, idle: 3, waiting_you: 4, lock_wait: 5, error: 6, done: 7, ended: 8 };
const WEIGHT = [0, 1.4, 1.2, 1, 4, 2.2, 2.2, 1, .9];
const LIVE = new Set(["working", "tool_wait", "idle", "waiting_you", "lock_wait", "error"]);
const SHIPPED = new Set(["commit", "push", "pr_open", "pr_merge", "ci_red"]);
const WORD = {
  working: "Working", tool_wait: "Waiting on a tool", idle: "Idle", waiting_you: "Asking you",
  lock_wait: "Queued for the heavy lock", error: "API error", done: "Reported done", ended: "Ended",
};
const STATE_COLOR = {
  working: "light-dark(#a08347, #c9b48a)", tool_wait: "light-dark(#c4b08a, #8a7a5c)", idle: "light-dark(#a8a29a, #4a453d)", waiting_you: "#e69f00",
  lock_wait: "light-dark(#77612f, #6f5a2c)", error: "light-dark(#c04a12, #d55e00)", done: "light-dark(#00805c, #009e73)",
};
const HEADLESS_ACC = "#d9c6a5";
const COPILOT_ACC = "#a7a4a1";
const GOLD = "#c9a24a";
// Whether the page is light, and an accent as each scheme draws it: on a light page deepened until its edge holds 3:1.
const isLight = () => document.documentElement.dataset.scheme === "light";
let light = isLight();
const tone = (accent) => (light ? accentLight(accent) : accent);
const reduceMQ = matchMedia("(prefers-reduced-motion: reduce)");
// The phone wall draws Today's controls TOUCH px tall under this query (wall.css has the
// same one): the rows make room for them exactly where they are drawn that tall.
const touchMQ = matchMedia("(max-width: 600px), (pointer: coarse)");
const TOUCH = 44;
const isServed = () => document.documentElement.classList.contains("served");
const touchSized = () => isServed() && touchMQ.matches;
// Wider than this, a minute is under a pixel: short spans fold into 5-minute strata.
const FOLD_SPAN_S = 6 * 3600;

const $ = (s) => root.querySelector(s);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
// A button that only changes what the page shows (pin, fold, replay, unpin):
// marked data-phone, so the phone wall shows it. The phone hides every other
// button, so one that acts (Answer) is made with el() and stays off it.
const viewButton = (cls, text) => { const b = el("button", cls, text); b.type = "button"; b.dataset.phone = ""; return b; };
const hex = (h) => { const n = parseInt(h.slice(1), 16); return [(n >> 16 & 255) / 255, (n >> 8 & 255) / 255, (n & 255) / 255]; };
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

let TZ; // the fleet's time zone; the viewer's own when the day names none
let fmtHM, fmtDay;
function hm(t) { return fmtHM.format(new Date(t * 1000)); }
function dur(s) {
  s = Math.max(0, Math.round(s));
  if (s < 60) return s + " s";
  const m = Math.round(s / 60);
  if (m < 60) return m + " m";
  const h = Math.floor(m / 60), r = m % 60;
  return r ? `${h} h ${r} m` : `${h} h`;
}

// ---------------------------------------------------------------- model
const S = {
  win: null, rivers: [], headless: null, gate: null, rows: [], view: { t0: 0, t1: 1 },
  pinned: null, hover: null, expanded: false, phone: false, calm: false, density: "comfortable", scroll: 0,
  dirtyTex: true, dirtyOv: true, maxTok: 1, maxTools: 1, range: "day",
};

function portraitOf(a) {
  return a.portrait || null;
}
// A run is a session with no terminal pane of its own: headless, or handed to agy or Copilot.
function isTributary(a) {
  return a.role === "run";
}
function familyOf(a) {
  if (a.engine === "agy") return "agy";
  if (a.engine === "copilot") return "copilot";
  return "api";
}

function liveSpan(segs) {
  const live = segs.filter((s) => LIVE.has(s.state));
  if (!live.length) return null;
  return [live[0].start, live[live.length - 1].end];
}

function actIndex(agents) {
  const m = new Map();
  for (const a of agents) for (const [b, tools, tok] of a.activity) {
    const v = m.get(b) || [0, 0];
    v[0] += tools; v[1] += tok; m.set(b, v);
  }
  return m;
}
function intensity(act, t) {
  const x = (t - 150) / 300, b0 = Math.floor(x), f = x - b0;
  const val = (b) => {
    const v = act.get(b * 300);
    if (!v) return 0;
    return Math.min(1, Math.sqrt(v[1] / (S.maxTok * .6))) * .75 + Math.min(1, v[0] / (S.maxTools * .5)) * .25;
  };
  return val(b0) * (1 - f) + val(b0 + 1) * f;
}

// The end of a session's last live span: now while it runs, its end once ended.
function liveUntil(a, end) {
  const live = a.segments.filter((s) => s.state !== "ended");
  if (!live.length) return a.segments[0]?.start ?? end;
  return a.segments.at(-1).state === "ended" ? live.at(-1).end : end;
}

function mergeSegments(agents, end) {
  // Live and done spans from every member, then "ended" after the last one closes.
  let segs = [];
  for (const a of agents) for (const s of a.segments) if (s.state !== "ended") segs.push(s);
  segs.sort((a, b) => a.start - b.start);
  const out = [];
  for (const s of segs) {
    const last = out[out.length - 1];
    if (last && s.start < last.end) {
      // a later member supersedes a finished member's tail
      if (last.state === "done" || last.state === "idle") last.end = s.start;
      else { out.push({ ...s, start: last.end }); continue; }
      if (last.end <= last.start) out.pop();
    }
    out.push({ ...s });
  }
  const anyLive = agents.some((a) => !a.segments.some((s) => s.state === "ended"));
  // Every member ended with no live span in the window: a dry bed from the
  // earliest end, so no river is ever empty.
  const firstEnd = Math.min(...agents.flatMap((a) => a.segments.filter((s) => s.state === "ended").map((s) => s.start)), end);
  const lastEnd = out.length ? out[out.length - 1].end : firstEnd;
  if (!anyLive && lastEnd < end) out.push({ start: lastEnd, end, state: "ended", note: "exited", source: "" });
  return out.filter((s) => s.end > s.start);
}

/**
 * The orchestrator's row: every session that ran in the orchestrator's
 * pane, whoever wore the role, as one river; orch.js decides its holders and
 * water.
 */
function orchRiver(members, end) {
  if (!members.length) return null;
  const faceOf = (m) => ({ name: m.character || "Orchestrator", accent: m.accent || GOLD, portrait: portraitOf(m), id: m.id });
  const day = orchestratorDay(members, end, faceOf);
  if (!day.segs.length) return null;
  const { segs, holders, handovers, now, current } = day;
  // Everything the row says of "its session" comes from `current` alone.
  const face = faceOf(current);
  const events = members.flatMap((m) => m.events).sort((a, b) => a.at - b.at);
  return {
    key: "r:orchestrator", kind: "river", orch: true,
    name: "Orchestrator",
    title: now ? `${face.name} holds it` : `${face.name} held it last`,
    repo: current.repo ?? null, branch: current.branch ?? null, engine: "claude", account: current.account ?? null,
    portrait: face.portrait, accent: face.accent, holder: face.name,
    coarse: segs.some((x) => x.source === "coarse"),
    segs, folded: fold(segs), events, ship: events.filter((e) => SHIPPED.has(e.kind)),
    act: actIndex(members), members: day.members, holders, handovers,
    current: current.id,
  };
}

function build(d) {
  S.rivers = []; S.headless = null; S.gate = null; S.maxTok = 1; S.maxTools = 1;
  S.win = d.window; S.fd = d;
  TZ = d.window.tz || undefined;
  fmtHM = new Intl.DateTimeFormat("en-GB", { timeZone: TZ, hour: "2-digit", minute: "2-digit", hour12: false });
  fmtDay = new Intl.DateTimeFormat("en-GB", { timeZone: TZ, weekday: "short", day: "numeric", month: "short" });
  for (const a of d.agents) for (const [, tools, tok] of a.activity) {
    S.maxTok = Math.max(S.maxTok, tok); S.maxTools = Math.max(S.maxTools, tools);
  }
  const byId = new Map();
  S.byId = byId;
  const groups = new Map();
  const tribs = [];
  // The orchestrator's sessions, whoever held the role, share one row.
  const orchs = [];
  for (const a of d.agents) {
    if (isTributary(a)) { tribs.push(a); continue; }
    if (a.orchestrator) { orchs.push(a); continue; }
    const key = a.character || a.title || a.id;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(a);
  }
  const end = d.window.end;
  // A character's sessions share a river only one after another: two at once
  // (the hook gives a face twice once every face is taken) get a river each, so
  // neither hides the other's ask.
  const lanesOf = new Map();
  for (const [key, all] of groups) {
    all.sort((a, b) => a.segments[0].start - b.segments[0].start);
    const subs = [];
    for (const m of all) {
      const from = m.segments[0].start;
      let sub = subs.find((g) => g.until <= from);
      if (!sub) { sub = { members: [], until: -Infinity }; subs.push(sub); }
      sub.members.push(m);
      sub.until = Math.max(sub.until, liveUntil(m, end));
    }
    // A second river at once is keyed by its first session, so a pin stays put when an earlier one ages out.
    subs.forEach((g, i) => lanesOf.set(i ? `${key}#${g.members[0].id}` : key, g.members));
  }
  for (const [key, members] of lanesOf) {
    const lead = members[members.length - 1];
    const segs = mergeSegments(members, end);
    if (!segs.length) continue;
    const folded = fold(segs);
    const r = {
      key: "r:" + key, kind: "river",
      name: lead.character || (lead.engine === "copilot" ? "Copilot" : lead.engine === "agy" ? "agy" : "Session"),
      title: lead.character ? lead.title : (lead.title || "").replace(/^copilot\s+/i, ""),
      repo: lead.repo, branch: lead.branch, engine: lead.engine, account: lead.account, role: lead.role,
      portrait: portraitOf(lead),
      accent: lead.accent || (lead.engine === "copilot" ? COPILOT_ACC : HEADLESS_ACC),
      coarse: segs.some((s) => s.source === "coarse"),
      segs, folded, events: members.flatMap((m) => m.events).sort((a, b) => a.at - b.at),
      act: actIndex(members), members,
      // The session the river stands for now (every reader of "its current session" uses this).
      current: lead.id,
    };
    r.ship = r.events.filter((e) => SHIPPED.has(e.kind));
    for (const m of members) byId.set(m.id, r);
    S.rivers.push(r);
  }
  // order: asking you now, then live, then done, then ended most recent first
  const tier = (r) => {
    const s = r.segs[r.segs.length - 1].state;
    return s === "waiting_you" ? 0 : LIVE.has(s) ? 1 : s === "done" ? 2 : 3;
  };
  S.rivers.sort((a, b) => tier(a) - tier(b) || b.segs[b.segs.length - 1].start - a.segs[a.segs.length - 1].start);
  // Pinned above every tier: one orchestrator at a time, so one row (none on a day without one).
  const orch = orchRiver(orchs, end);
  if (orch) {
    for (const m of orch.members) byId.set(m.id, orch);
    S.rivers.unshift(orch);
  }
  if (perf) {
    window.__clockOrch = orch && { holders: orch.holders.map((h) => [h.name, h.from, h.to, h.portrait]), handovers: orch.handovers.map((h) => [h.from, h.to, h.at]),
      segs: orch.segs.map((x) => [x.start, x.end, x.state]), title: orch.title };
    window.__clockHW = (key) => { const x = rowHW.get(key); return x ? [...x.hw] : null; };
  }

  // headless tributaries
  const runs = tribs.map((a) => {
    const segs = a.segments.filter((s) => s.state !== "ended" && s.state !== "done");
    const fam = familyOf(a);
    const name = a.character || (fam === "api" ? "API job" : fam === "agy" ? "agy" : "Copilot");
    return {
      key: "t:" + a.id, kind: "run", id: a.id, fam, name,
      // A run seen only in the day log has no card title: its repo, else its kind.
      title: a.title || a.repo || name, repo: a.repo, branch: a.branch, engine: a.engine, account: a.account,
      accent: a.accent || (fam === "copilot" ? COPILOT_ACC : HEADLESS_ACC),
      coarse: a.segments.some((s) => s.source === "coarse"),
      segs, span: liveSpan(a.segments) || [segs[0]?.start ?? a.segments[0].start, segs[0]?.end ?? a.segments[0].start],
      events: a.events, ship: a.events.filter((e) => SHIPPED.has(e.kind)), act: actIndex([a]),
      lastState: a.segments[a.segments.length - 1].state,
      endState: a.segments.findLast((x) => x.state !== "ended")?.state ?? null,
      // A headless API job's own record (#784): its end and spend.
      job: a.job ?? null,
    };
  }).sort((a, b) => a.span[0] - b.span[0]);
  for (const r of runs) byId.set(r.id, r);
  // pack runs into lanes, one family block after another
  const lanes = [];
  for (const fam of ["api", "agy", "copilot"]) {
    const famLanes = [];
    for (const r of runs.filter((x) => x.fam === fam)) {
      let lane = famLanes.find((l) => l.end + 90 <= r.span[0]);
      if (!lane) { lane = { key: "l:" + fam + famLanes.length, kind: "lane", fam, runs: [], end: 0 }; famLanes.push(lane); }
      lane.runs.push(r); lane.end = r.span[1];
    }
    famLanes.forEach((l, i) => { l.first = i === 0; l.count = runs.filter((x) => x.fam === fam).length; });
    lanes.push(...famLanes);
  }
  // concurrency peak, for a width that stays put while zooming
  const pts = [];
  for (const r of runs) for (const s of r.segs) if (LIVE.has(s.state)) { pts.push([s.start, 1], [s.end, -1]); }
  pts.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  let c = 0, maxN = 1;
  for (const [, dd] of pts) { c += dd; maxN = Math.max(maxN, c); }
  const famCount = { api: 0, agy: 0, copilot: 0 };
  runs.forEach((r) => famCount[r.fam]++);
  S.headless = {
    key: "h", kind: "headless", name: "Headless runs", runs, lanes, maxN, famCount,
    // Unread, the API jobs are unknown, never none (klepsydra#894).
    jobsRead: d.jobsRead !== false, apiUsd: spendTotal(runs.map((r) => r.job)),
    accent: HEADLESS_ACC, ship: runs.flatMap((r) => r.ship).sort((a, b) => a.at - b.at),
  };

  // the heavy lock
  // A hold by one of the orchestrator's sessions keeps that session's name and colour.
  const asMember = (o, id) => {
    const m = o?.orch ? o.members.find((x) => x.id === id) : null;
    return m ? { ...o, name: m.character || o.name, accent: m.accent || o.accent } : o;
  };
  const holds = d.lock.holds.map((h) => ({ ...h, owner: asMember(byId.get(h.agent_id), h.agent_id) }));
  const waits = d.lock.waits.map((w) => ({ ...w, owner: byId.get(w.agent_id) }));
  const dpts = [];
  for (const w of waits) dpts.push([w.start, 1], [w.end, -1]);
  dpts.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  c = 0; let maxD = 1, peakAt = 0;
  for (const [t, dd] of dpts) { c += dd; if (c > maxD) { maxD = c; peakAt = t; } }
  // the busiest stretch: the longest run of 2 or more waiting
  let best = null, cur = null; c = 0;
  for (const [t, dd] of dpts) {
    const prev = c; c += dd;
    if (prev < 2 && c >= 2) cur = { a: t, area: 0, last: t, c };
    if (cur) { cur.area += prev * (t - cur.last); cur.last = t; }
    if (prev >= 2 && c < 2 && cur) { cur.b = t; if (!best || cur.area > best.area) best = cur; cur = null; }
  }
  S.gate = { key: "g", kind: "gate", known: d.lock.known, size: d.lock.size, holds, waits, maxD, peakAt, rush: best ? [best.a, best.b] : null };

  // losses
  const sum = (pred) => { let t = 0; const who = new Set(); let n = 0;
    for (const a of d.agents) for (const s of a.segments) if (pred(s)) { t += s.end - s.start; who.add(a.id); n++; }
    return { t, who: who.size, n }; };
  S.loss = {
    lock: sum((s) => s.state === "lock_wait"),
    tool: sum((s) => s.state === "tool_wait"),
    you: sum((s) => s.state === "waiting_you"),
  };
  S.gaps = d.gaps || [];
  S.loose = d.loose || [];
}

// ---------------------------------------------------------------- layout
const stage = $("#wc-stage"), plot = $("#wc-plot"), glc = $("#wc-gl"), ovc = $("#wc-ov"), unc = $("#wc-un");
// The river band: every row under the lock. Past the rows' readable minimum
// it scrolls on its own, under the pinned axis and lock row; its labels scroll natively.
const scroller = $("#wc-scroll"), band = $("#wc-band");
let L = {};
// A row's base height, and the least it shrinks to so its label still reads.
const ROW = {
  gate: [112, 72], river: [74, 40], orchestrator: [96, 50], headless: [116, 88],
};
/** Where `row` is drawn now: band rows move with the band's scroll. */
function vy(row) { return row.pin ? row.y : row.y - S.scroll; }
/** The height the rows may share: the window under the stage, less what sits under it. */
function roomFor() {
  const top = stage.getBoundingClientRect().top + scrollY;
  const after = root.getBoundingClientRect().bottom - stage.getBoundingClientRect().bottom;
  // Under the clock: its own margin and each ancestor's bottom padding, border and margin.
  let tail = 0;
  for (let e = root; e && e !== document.documentElement; e = e.parentElement) {
    const cs = getComputedStyle(e);
    tail += parseFloat(cs.marginBottom) || 0;
    if (e !== root) tail += (parseFloat(cs.paddingBottom) || 0) + (parseFloat(cs.borderBottomWidth) || 0);
  }
  return Math.floor(innerHeight - top - after - tail);
}
// Which of the three layouts this page has room for: the phone's column, the
// calm streams, or the served wall's wide one (labels left, states right).
// The calm one keeps the range and Details in the page's bar and the day's
// totals under the rows; the others keep them above the rows.
const SEATS = [
  { node: $(".ranges"), calm: controls },
  { node: $("#wc-legend-toggle"), calm: controls },
  { node: $(".mid"), calm: $("#wc-totals") },
].map((seat) => ({ ...seat, home: seat.node.parentElement, before: seat.node.nextElementSibling }));
function frameIn() {
  const cs = getComputedStyle(root);
  const W = (root.clientWidth || document.documentElement.clientWidth) - (parseFloat(cs.paddingRight) || 0);
  S.phone = W < 700;
  const calm = !S.phone && !isServed();
  if (calm !== S.calm) {
    S.calm = calm;
    const held = document.activeElement;
    if (calm) for (const seat of SEATS) seat.calm?.append(seat.node);
    // Back in reverse, so each one's next sibling is home before it.
    else for (const seat of [...SEATS].reverse()) seat.home.insertBefore(seat.node, seat.before);
    if (held !== document.activeElement) held?.focus?.({ preventScroll: true });
    shutCard(); // the other layout's rows would never shut it
  }
  // Fit the window on the desktop; the phone keeps its page scroll.
  root.classList.toggle("is-fit", !S.phone);
  root.classList.toggle("is-calm", calm);
  document.body.classList.toggle("streams-calm", calm && !root.hidden);
  if (controls) controls.hidden = !calm || root.hidden;
  showLegend();
  // A control the new layout does not have hands the keyboard to the view.
  const at = document.activeElement;
  if (!root.hidden && at !== document.body && at?.closest(".bar, #water-clock") && !at.checkVisibility()) root.focus({ preventScroll: true });
  return W;
}
/** The calm rows' height as Auto judges it: the window under the bar, whatever is open or asking in it now. */
function calmRoom() {
  const top = root.getBoundingClientRect().top + scrollY;
  return roomFor() + (stage.getBoundingClientRect().top + scrollY - top) + (root.getBoundingClientRect().bottom - stage.getBoundingClientRect().bottom);
}
const stateNow = (r) => r.segs[r.segs.length - 1].state;
const queuedNow = () => lockAt(S.gate, S.win.end).queued;
function layout(trimmed = false, trim = 0) {
  const W = frameIn();
  const fit = !S.phone, calm = S.calm;
  glide = null;
  if (calm) {
    const others = S.rivers.filter((r) => !r.orch), ended = others.filter((r) => stateNow(r) === "ended").length;
    S.density = streamsDensity(density(), S.density, calmRoom(), { orch: S.rivers.some((r) => r.orch), open: others.length - ended, ended, queued: queuedNow() });
    root.dataset.density = S.density;
  } else delete root.dataset.density;
  const size = calm ? SIZES[S.density] : null;
  // The strip along a calm row's top, for its name; the water has the rest.
  const strip = size ? size.strip : 0;
  const labelW = S.phone ? 68 : calm ? 56 : 236, mouthW = S.phone || calm ? 0 : 200;
  const plotW = Math.max(120, W - labelW - mouthW);
  const rows = [];
  const add = (r) => { rows.push(r); return r; };
  add({ kind: "axis", h: calm ? AXIS_H : 34, pin: true });
  if (calm) add({ kind: "gate", ref: S.gate, key: "g", h: gateSize(strip, queuedNow()), strip, mode: 2, pin: true });
  else add({ kind: "gate", ref: S.gate, key: "g", h: S.phone ? 84 : ROW.gate[0], min: ROW.gate[1], mode: 2, pin: true });
  const orch = S.rivers.find((r) => r.orch);
  if (orch) {
    const [base, min] = (size ?? ROW).orchestrator;
    add({ kind: "river", ref: orch, key: orch.key, strip, h: S.phone ? 72 : base, min: Math.max(min, touchSized() ? TOUCH + 4 : 0), mode: 0, pin: true });
  }
  add({ kind: "gap", h: S.phone ? 10 : calm ? GAP_H : 14, pin: true });
  for (const r of S.rivers) {
    if (r.orch) continue;
    // In the calm view a finished session's stream is a thin one.
    const [base, min] = size ? size[stateNow(r) === "ended" ? "still" : "river"] : ROW.river;
    // On touch a label is a 44 px target, so its row never goes under that.
    add({ kind: "river", ref: r, key: r.key, strip, h: S.phone ? 58 : base, min: Math.max(min, touchSized() ? TOUCH + 4 : 0), mode: 0 });
  }
  if (S.expanded) {
    add({ kind: "gap", h: 6 });
    // A calm lane has no label column: each kind's first one leaves a strip for its name.
    for (const l of S.headless.lanes) add({ kind: "lane", ref: l, key: l.key, strip: l.first ? strip : 0, h: (S.phone ? 13 : 15) + (l.first ? strip : 0), mode: 3 });
  }
  // Room under the label for its Show runs button: TOUCH less its usual 26 px where it is that tall.
  const tall = touchSized() ? TOUCH - 26 : 0;
  if (calm) add({ kind: "headless", ref: S.headless, key: "h", strip, h: size.headless[0], min: size.headless[1], mode: 1 });
  else add({ kind: "headless", ref: S.headless, key: "h", h: (S.phone ? 86 : ROW.headless[0]) + tall, min: ROW.headless[1] + tall, mode: 1 });
  add({ kind: "gap", h: calm ? GAP_H : 8 });
  let room = Infinity;
  if (calm) for (const r of rows) if (r.min) r.max = mostOf(r.ref.orch ? "orchestrator" : r.kind === "headless" ? "headless" : stateNow(r.ref) === "ended" ? "still" : "river", r.h);
  if (fit) {
    // Share the room: rows grow up to 1.45x to read from across the room, or
    // shrink to their minimum; past that the band scrolls.
    room = roomFor() - trim;
    shareRoom(rows, room);
  }
  let y = 0;
  for (const r of rows) { r.y = y; y += r.h; }
  rows.forEach((r, i) => { r.idx = i; });
  let tex = 0;
  for (const r of rows) if (r.mode != null) r.tex = tex++;
  const pinH = rows.filter((r) => r.pin).reduce((a, r) => a + r.h, 0);
  // What shows: all of it, or the window's share with at least a river's room for the band.
  const VH = fit ? Math.min(y, Math.max(room, pinH + 2 * ROW.river[1])) : y;
  L = { W, labelW, mouthW, plotW, H: y, VH, pinH, rows, texRows: tex, base: size?.base ?? 0 };
  S.rows = rows;

  stage.style.height = VH + "px";
  const dpr = Math.min(2, devicePixelRatio || 1);
  L.dpr = dpr;
  for (const c of [unc, glc, ovc]) {
    c.style.left = labelW + "px"; c.style.width = plotW + "px"; c.style.height = VH + "px";
    c.width = Math.round(plotW * dpr); c.height = Math.round(VH * dpr);
  }
  plot.style.left = labelW + "px"; plot.style.width = plotW + "px"; plot.style.height = VH + "px";
  $("#wc-cross").style.height = VH + "px";
  scroller.style.top = pinH + "px"; scroller.style.height = (VH - pinH) + "px";
  scroller.classList.toggle("is-scrolling", y > VH);
  band.style.height = (y - pinH) + "px";
  // Anything the measure missed (a sibling under the clock) shows as page scroll: take it
  // from the rows once.
  if (fit && !trimmed) {
    const over = document.scrollingElement.scrollHeight - innerHeight;
    if (over > 0 && VH > pinH + 2 * ROW.river[1]) { layout(true, over); return; }
  }
  S.scroll = scroller.scrollTop;
  if (perf) window.__clockRunLabels = () => S.headless.runs.map(runLabel);
  if (perf) window.__clockAskTags = new Map();
  if (perf) window.__clockLayout = { pinH, VH, H: y, labelW, plotW, strip, density: calm ? S.density : null, rows: rows.map((r) => ({ kind: r.kind, key: r.key, y: r.y, h: r.h })), xs: () => xOf(S.win.start) };
  buildSide();
  S.dirtyTex = S.dirtyOv = true;
}

// A calm row that moves or changes height glides there, so an ask, a switch of
// density or a session's end is seen to move the same streams: one short move
// (Heer and Robertson 2007), none under reduced motion or a resize.
const GLIDE_MS = 420;
let glide = null; // { from, moves } while rows are on their way
/** Make `change` (which lays the rows out again), each row gliding from where it was. */
function glideTo(change) {
  const still = !S.calm || !L.rows || reduceMQ.matches || resting() || root.hidden;
  const top = stage.getBoundingClientRect().top;
  const was = still ? null : new Map(L.rows.filter((r) => r.key).map((r) => [r.key, { y: vy(r), h: r.h }]));
  change();
  if (glide) for (const m of glide.moves) { m.row.y = m.y1; m.row.h = m.h1; } // a glide inside this one: from the first place, to the last
  glide = null;
  if (!was || !S.calm) return;
  const up = top - stage.getBoundingClientRect().top;
  const moves = [];
  for (const row of L.rows) {
    const w = was.get(row.key);
    if (!w) continue;
    const y0 = w.y + up + (row.pin ? 0 : S.scroll);
    if (Math.abs(y0 - row.y) > 1 || Math.abs(w.h - row.h) > 1) moves.push({ row, y0, h0: w.h, y1: row.y, h1: row.h });
  }
  if (!moves.length) return;
  glide = { from: performance.now(), moves };
  glideStep(glide.from);
}
/** The rows' places at `ts` (the page's clock, ms): one step of the glide, over in time however slow the frames. */
function glideStep(ts) {
  const k = clamp((ts - glide.from) / GLIDE_MS, 0, 1), e = 1 - (1 - k) ** 3;
  for (const m of glide.moves) {
    m.row.y = m.y0 + (m.y1 - m.y0) * e;
    m.row.h = m.h0 + (m.h1 - m.h0) * e;
  }
  for (const put of seats) put();
  followCard();
  S.dirtyOv = true;
  if (k < 1) return;
  glide = null;
  if (S.hover) hover(S.hover.x, S.hover.y); // another stream may have come to rest under a still pointer
}
/** The top and height of `row`'s water: all of it, but for a calm row's name strip. */
const waterY = (row) => row.y + (row.strip || 0);
const waterH = (row) => row.h - (row.strip || 0);
const midY = (row) => waterY(row) + waterH(row) / 2;
// The legend folds behind a toggle. On the served wall it is open on a first visit, then as
// left. On the desktop the toggle is Details, with the day's totals and Gone still beside the
// legend, shut until asked for; a first visit gets one line that says where the shapes are explained.
const LEGEND_KEY = "klepsydra.clockLegend";
const legendBtn = $("#wc-legend-toggle"), legend = $("#wc-legend"), newcomer = $("#wc-newcomer");
let legendSaved = null;
try { legendSaved = localStorage.getItem(LEGEND_KEY); } catch { /* as on a first visit */ }
let legendOpen = isServed() ? legendSaved !== "shut" : legendSaved === "open";
// The phone has no toggle and keeps its legend under the rows.
function showLegend() {
  legend.hidden = !S.phone && !legendOpen;
  root.classList.toggle("is-detailed", legendOpen);
  legendBtn.setAttribute("aria-expanded", String(legendOpen));
  newcomer.hidden = !S.calm || legendSaved !== null;
}
/** Open or shut Details, and remember it. */
function setLegend(open) {
  legendOpen = open;
  legendSaved = open ? "open" : "shut";
  try { localStorage.setItem(LEGEND_KEY, legendSaved); } catch { /* this page only */ }
  if (!S.win || root.hidden) { showLegend(); return; }
  glideTo(() => { showLegend(); layout(); });
  kick();
}
showLegend();
legendBtn.addEventListener("click", () => setLegend(!legendOpen));
// Either answer puts its line away for good, and the keyboard goes to Details.
newcomer.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  setLegend(b.dataset.show === "details");
  legendBtn.focus({ preventScroll: true });
});

// The band's own scroll: the labels move natively, the canvases follow.
scroller.addEventListener("scroll", () => {
  S.scroll = scroller.scrollTop;
  S.dirtyOv = true;
  if (S.hover) hover(S.hover.x, S.hover.y);
  else followCard();
  kick();
}, { passive: true });

// ---------------------------------------------------------------- side columns (DOM)
const ICON = {
  gate: '<svg viewBox="0 0 32 32" aria-hidden="true"><rect x="3" y="4" width="5" height="25" fill="var(--stone)" stroke="var(--plinth-bg)"/><rect x="24" y="4" width="5" height="25" fill="var(--stone)" stroke="var(--plinth-bg)"/><rect x="8" y="10" width="16" height="14" fill="var(--band-line)" stroke="var(--band-gold)"/><path d="M8 14h16M8 18h16M8 22h16" stroke="var(--band-gold)" stroke-width=".8"/><path d="M16 2v8" stroke="var(--band-gold)" stroke-width="1.6"/><circle cx="16" cy="3" r="2.4" fill="none" stroke="var(--band-gold)" stroke-width="1.4"/><path d="M0 28h32" stroke="#4d4637" stroke-width="3"/></svg>',
  spring: '<svg viewBox="0 0 32 32" aria-hidden="true"><path d="M3 9c6 0 9 7 13 7M3 16h13M3 23c6 0 9-7 13-7" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><path d="M16 16h13" stroke="currentColor" stroke-width="4" stroke-linecap="round"/></svg>',
  copilot: '<svg viewBox="0 0 32 32" aria-hidden="true"><circle cx="16" cy="16" r="13" fill="none" stroke="currentColor" stroke-width="2"/><circle cx="11.5" cy="15" r="2.4" fill="currentColor"/><circle cx="20.5" cy="15" r="2.4" fill="currentColor"/><path d="M10 21c4 3 8 3 12 0" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
  needs: '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="7" fill="#e69f00"/><path d="M6 6.2a2 2 0 1 1 2.6 1.9c-.5.2-.6.5-.6 1v.6" fill="none" stroke="#000" stroke-width="1.5" stroke-linecap="round"/><circle cx="8" cy="12" r=".9" fill="#000"/></svg>',
  flow: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M1 6c3-2 5 2 7 0s4-2 7 0M1 11c3-2 5 2 7 0s4-2 7 0" fill="none" stroke="var(--tone-working)" stroke-width="1.6" stroke-linecap="round"/></svg>',
  still: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 8h12" stroke="var(--tone-quiet)" stroke-width="2" stroke-linecap="round"/></svg>',
  done: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 8.5 6.5 12 13 4.5" fill="none" stroke="var(--done-text)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  ended: '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="3" cy="8" r="1.2" fill="var(--tone-quiet)"/><circle cx="8" cy="8" r="1.2" fill="var(--tone-quiet)"/><circle cx="13" cy="8" r="1.2" fill="var(--tone-quiet)"/></svg>',
  dam: '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="6" y="1" width="4" height="14" fill="var(--stone)"/></svg>',
  error: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M1 11 4 5l3 6 3-6 3 6 2-4" fill="none" stroke="var(--red)" stroke-width="1.7"/></svg>',
};
// Rebuilt parts keep the keyboard where it was: each control they make carries
// a stable data-focus key, and the same key takes focus back after the rebuild
// (in a microtask: buildSide adds its "Show runs" button in one).
// A control that removes itself (Unpin, Return to now) names where the
// keyboard goes next in data-focus-next.
function keepFocus(rebuild) {
  const a = document.activeElement;
  const held = root.contains(a) ? a.closest("[data-focus]") : null;
  const key = held?.dataset.focus, next = held?.dataset.focusNext;
  rebuild();
  if (key) queueMicrotask(() => {
    if (root.contains(document.activeElement)) return;
    const find = (k) => k && root.querySelector(`[data-focus="${CSS.escape(k)}"]`);
    // Last, the timeline: a pinned river may have aged out with its Unpin.
    (find(key) || find(next) || find("plot"))?.focus({ preventScroll: true });
  });
}

const sideEls = [];
const seats = []; // puts each of them on its row, again at each step of a glide
let rebuilding = false; // the labels are going and coming back: the focus moving with them opens and shuts no card
function buildSide() {
  rebuilding = true;
  keepFocus(fillSide);
  queueMicrotask(() => { rebuilding = false; refreshCard(); }); // after keepFocus's own
}
function fillSide() {
  for (const e of sideEls) e.remove();
  sideEls.length = seats.length = 0;
  const now = S.win.end;
  for (const row of L.rows) {
    if (row.kind === "gate") {
      const s = el("div", "src is-gate");
      s.innerHTML = `<span class="glyph" style="--acc:var(--band-gold)">${ICON.gate}</span>`;
      const t = el("span", "txt");
      t.append(el("span", "nm", S.phone ? "Lock" : "Heavy test lock"));
      if (!S.calm) {
        t.append(el("span", "sub", "Heavy runs share a few slots. Each line in the flood is one run queued."));
        t.querySelector(".sub").style.whiteSpace = "normal";
      }
      if (!S.calm) s.title = "Heavy runs share a few slots. Each line in the flood is one run queued.";
      s.append(t);
      place(s, row);
      const { word, detail } = lockWords(lockAt(S.gate, now));
      if (S.calm) {
        // Nothing to press, but its card opens on the keyboard as on the pointer.
        s.tabIndex = 0;
        s.setAttribute("role", "img");
        s.setAttribute("aria-label", `Heavy test lock: ${word}, ${detail}`);
        s.dataset.focus = "src:g";
        wireCard(s, row);
        // The water shows the queue; only a gap in the record speaks.
        if (!S.gate.known) tag(row, { word, tone: "unknown" }, detail);
      } else if (!S.phone) {
        const m = mouth(row, word, detail, S.gate.known ? "" : "is-stale");
        m.querySelector(".w").insertAdjacentHTML("afterbegin", ICON.dam);
      }
    } else if (row.kind === "river" || row.kind === "headless") {
      const r = row.ref;
      const s = viewButton("src");
      s.style.setProperty("--acc", bothTones(r.accent));
      s.setAttribute("aria-pressed", String(S.pinned === r.key));
      s.dataset.key = r.key;
      if (r.orch) { s.classList.add("is-orch"); s.setAttribute("aria-label", `Orchestrator, ${r.title}`); }
      s.dataset.focus = "src:" + r.key;
      if (r.portrait) {
        const img = el("img", "face"); img.src = r.portrait; img.alt = ""; img.width = 52; img.height = 52; s.append(img);
      } else {
        const g = el("span", "glyph face"); g.innerHTML = row.kind === "headless" ? ICON.spring : ICON.copilot; s.append(g);
      }
      const t = el("span", "txt");
      // Calm, a row's name is its session's own, the orchestrator's too: the gold ring and the word beside it say which.
      t.append(el("span", "nm", S.phone && r.orch ? "Orch." : S.calm && r.orch ? r.holder : r.name));
      if (row.kind === "headless") {
        const fc = r.famCount;
        t.append(el("span", "sub", `${r.runs.length} runs: ${apiCount(r)}, ${fc.agy} agy, ${fc.copilot} Copilot`));
        // a sibling button, never nested in the pin button
        const more = viewButton("more", S.expanded ? (S.phone ? "Fold" : "Fold runs") : (S.phone ? "Show" : `Show ${r.runs.length} runs`));
        more.setAttribute("aria-expanded", String(S.expanded));
        more.setAttribute("aria-label", S.expanded ? "Fold the headless runs into one river" : `Show all ${r.runs.length} headless runs`);
        more.addEventListener("click", () => {
          S.expanded = !S.expanded;
          glideTo(layout);
          kick();
          // Folded with Details shut, a calm row's button goes: its row keeps the keyboard.
          queueMicrotask(() => ($("button.more") ?? $('.src[data-key="h"]'))?.focus());
        });
        more.dataset.focus = "more";
        if (S.calm) {
          // In Details; while the runs are shown, at the row too, so they can be folded with it shut.
          if (S.expanded || legendOpen) (legendOpen ? $("#wc-totals") : band).append(more);
          sideEls.push(more);
          if (!legendOpen) seat(() => { more.style.top = `${row.y - L.pinH}px`; });
        } else {
          // Just under the label; at 44 px on touch, held inside the row.
          const y0 = row.y - L.pinH;
          const under = y0 + row.h / 2 + (S.phone ? 26 : 22);
          more.style.top = Math.min(under, y0 + row.h - (touchSized() ? TOUCH + 6 : 30)) + "px";
          s.style.paddingBottom = (touchSized() ? TOUCH + 4 : S.phone ? 26 : 30) + "px";
          queueMicrotask(() => { band.append(more); sideEls.push(more); });
        }
      } else {
        t.append(el("span", "sub", S.calm ? calmTask(r) : [r.title, r.engine !== "claude" ? r.engine : r.account].filter(Boolean).join(", ")));
      }
      s.append(t);
      if (S.calm) s.setAttribute("aria-label", rowWords(row));
      else s.title = row.kind === "headless" ? "Pin the headless river" : `Pin ${r.name}`;
      s.addEventListener("click", () => pin(S.pinned === r.key ? null : r.key));
      place(s, row);
      if (S.calm) {
        s.querySelector(".sub").hidden = !s.querySelector(".sub").textContent || row.kind === "headless";
        wireCard(s, row);
        tagFor(row);
        // Its words end before its tag, however little of the window the streams have.
        t.style.setProperty("--room", `${L.plotW - 14 - (row.tagW || 8)}px`);
        // What the row's marks keep clear of: its name on the left, its tag on the right.
        row.nameW = t.offsetLeft + t.offsetWidth - L.labelW + 6;
      } else if (!S.phone) mouthFor(row);
    } else if (row.kind === "lane" && row.ref.first) {
      const s = el("div", "src is-lane", { api: `API jobs (${row.ref.count})`, agy: `agy runs (${row.ref.count})`, copilot: `Copilot runs (${row.ref.count})` }[row.ref.fam]);
      place(s, row);
      if (S.calm) s.style.width = "";
    }
  }
}
/** Run `put`, which sets a part on its row, now and at each step of a glide. */
function seat(put) { put(); seats.push(put); }
// A pinned row's label sits on the stage; a band row's in the band, which scrolls.
function place(e, row) {
  seat(() => {
    e.style.top = (row.pin ? row.y : row.y - L.pinH) + "px"; e.style.height = row.h + "px";
    e.style.setProperty("--rh", row.h + "px");
  });
  if (e.classList.contains("src")) e.style.width = L.labelW + "px";
  // Calm, the pinned rows come first for the keyboard too, as they stand: the lock, the orchestrator, then the band.
  if (!row.pin) band.append(e);
  else stage.insertBefore(e, S.calm ? scroller : null);
  sideEls.push(e);
}
/** The quiet words beside a calm row's name: the orchestrator's role, and with room for it what a live session is on. */
function calmTask(r) {
  const shown = (x) => (x.orch ? x.holder : x.name);
  const twin = S.rivers.some((x) => x !== r && shown(x) === shown(r)); // two streams of one name need their work to tell them apart
  const task = twin || (S.density === "comfortable" && LIVE.has(stateNow(r))) ? (r.orch ? r.members.find((m) => m.id === r.current)?.title : r.title) : null;
  return [r.orch ? "orchestrator" : null, task].filter(Boolean).join(", ");
}
/** A calm row in words, for a reader who cannot see the water: who, on what, in what state and for how long. */
function rowWords(row) {
  const r = row.ref;
  if (row.kind === "headless") {
    const edge = runsEdge(runsLive());
    return [r.name, `${r.runs.length} today`, edge && `running: ${edge.strong}, ${edge.detail}`, r.jobsRead ? null : "API jobs not read"].filter(Boolean).join(", ");
  }
  const { state, since } = nowState(r);
  return [r.orch ? `${r.holder}, orchestrator` : r.name, r.orch ? null : r.title, `${WORD[state].toLowerCase()} ${ageWords(state, S.win.end - since)}`].filter(Boolean).join(", ");
}
const ageWords = (state, age) => (state === "ended" || state === "done" ? `${dur(age)} ago` : `for ${dur(age)}`);
const runsLive = () => S.headless.runs.filter((r) => r.span[1] >= S.win.end - 1 && LIVE.has(r.lastState));
/** A small tag at the now edge, in the row's name strip: `t` is calm.js's word and tone, `detail` its time or count. */
function tag(row, t, detail) {
  const e = el("div", `edge is-${t.tone}`);
  const icon = { needs: ICON.needs, error: ICON.error, queued: ICON.dam, unknown: ICON.dam }[t.tone];
  if (icon) e.insertAdjacentHTML("afterbegin", icon);
  e.append(el("span", "w", t.word), el("span", "d", detail));
  place(e, row);
  row.tagW = e.offsetWidth + 14;
}
/** What a calm row says at the now edge, if anything (calm.js). */
function tagFor(row) {
  const roomy = S.density === "comfortable";
  if (row.kind === "headless") {
    const edge = roomy ? runsEdge(runsLive()) : null;
    if (!S.headless.jobsRead) tag(row, { word: "API jobs", tone: "unknown" }, "not read");
    else if (edge) tag(row, { word: "Running", tone: "quiet" }, `${edge.strong}, ${edge.detail}`);
    return;
  }
  const { state, since } = nowState(row.ref), age = S.win.end - since;
  const t = edgeTag(state, age, roomy);
  if (t) tag(row, t, dur(age));
}
function mouth(row, word, detail, cls, strong) {
  const m = el("div", "mouth " + (cls || ""));
  m.style.left = (L.labelW + L.plotW) + "px"; m.style.width = L.mouthW + "px";
  const w = el("span", "w", word);
  const d = el("span", "d");
  if (strong) { d.append(el("b", null, strong), document.createTextNode(" " + detail)); } else d.textContent = detail;
  m.append(w, d);
  place(m, row);
  return m;
}
function nowState(r) {
  const last = r.segs[r.segs.length - 1];
  return { state: last.state, since: last.start, seg: last };
}
function mouthFor(row) {
  const now = S.win.end;
  if (row.kind === "headless") {
    const live = runsLive();
    // The right edge names a lone running job and its spend so far (#784).
    const edge = runsEdge(live);
    if (edge) mouth(row, "Running", edge.detail, "", edge.strong);
    else if (!S.headless.jobsRead) {
      mouth(row, "Unknown", "API jobs not read", "is-stale");
    } else {
      const ends = S.headless.runs.map((r) => r.span[1]).filter(Number.isFinite);
      const m = ends.length
        ? mouth(row, "No runs", "ago", "is-ended is-stale", dur(now - Math.max(...ends)))
        : mouth(row, "No runs", "today", "is-ended is-stale");
      m.querySelector(".w").insertAdjacentHTML("afterbegin", ICON.ended);
    }
    return;
  }
  const { state, since } = nowState(row.ref);
  const age = now - since;
  const stale = age > 3600 && (state === "idle" || state === "done" || state === "ended");
  const icon = { working: ICON.flow, tool_wait: ICON.flow, idle: ICON.still, waiting_you: ICON.needs, lock_wait: ICON.dam, error: ICON.error, done: ICON.done, ended: ICON.ended }[state];
  let m;
  if (state === "ended") m = mouth(row, "Ended", "ago", "is-ended" + (stale ? " is-stale" : ""), dur(age));
  else if (state === "done") m = mouth(row, "Done", "ago, not closed", "is-done" + (stale ? " is-stale" : ""), dur(age));
  else if (state === "waiting_you") m = mouth(row, "Asking you", "waiting", "is-needs is-stale", dur(age));
  else m = mouth(row, WORD[state], "so far", stale ? "is-stale" : "", dur(age));
  m.querySelector(".w").insertAdjacentHTML("afterbegin", icon);
}

// ---------------------------------------------------------------- sampling into textures
let dataBuf, mixBuf, rowHW = new Map();
function xOf(t) { return (t - S.view.t0) / (S.view.t1 - S.view.t0) * L.plotW; }
function tOf(x) { return S.view.t0 + x / L.plotW * (S.view.t1 - S.view.t0); }

function sampleSegs(segs, cols, act, opts = {}) {
  const { t0, t1 } = S.view, dt = (t1 - t0) / cols;
  const K = 9, cov = new Float32Array(cols * K);
  for (const s of segs) {
    if (s.end < t0 || s.start > t1) continue;
    const code = ST[s.state];
    if (!code) continue;
    const c0 = (s.start - t0) / dt, c1 = (s.end - t0) / dt;
    const a = Math.max(0, Math.floor(c0)), b = Math.min(cols - 1, Math.floor(c1));
    for (let c = a; c <= b; c++) cov[c * K + code] += (Math.min(c + 1, c1) - Math.max(c, c0)) * WEIGHT[code];
  }
  const st = new Uint8Array(cols), hw = new Float32Array(cols), sp = new Float32Array(cols), el_ = new Float32Array(cols);
  for (let c = 0; c < cols; c++) {
    let best = 0, bv = .12;
    for (let k = 1; k < K; k++) if (cov[c * K + k] > bv) { bv = cov[c * K + k]; best = k; }
    st[c] = best;
  }
  // time spent in the current pool, for a level that rises the longer it waits
  for (const s of segs) {
    const code = ST[s.state];
    if (code !== ST.waiting_you && code !== ST.lock_wait) continue;
    if (s.end < t0 || s.start > t1) continue;
    const a = Math.max(0, Math.floor((s.start - t0) / dt)), b = Math.min(cols - 1, Math.floor((s.end - t0) / dt));
    for (let c = a; c <= b; c++) el_[c] = Math.max(0, t0 + (c + .5) * dt - s.start);
  }
  for (let c = 0; c < cols; c++) {
    const t = t0 + (c + .5) * dt;
    switch (st[c]) {
      case ST.working: {
        const i = act && act.size ? Math.max(.12, intensity(act, t)) : .5;
        hw[c] = .30 + .64 * i; sp[c] = .3 + .7 * i; break;
      }
      case ST.tool_wait: hw[c] = .3; sp[c] = .1; break;
      case ST.idle: hw[c] = .15; sp[c] = .025; break;
      case ST.waiting_you: hw[c] = .42 + .56 * Math.min(1, el_[c] / 1200); break;
      case ST.lock_wait: hw[c] = .34 + .5 * Math.min(1, el_[c] / 1800); break;
      case ST.error: hw[c] = .42; sp[c] = .5; break;
      case ST.done: hw[c] = .2; break;
      case ST.ended: hw[c] = opts.noEnded ? 0 : S.calm ? .05 : .11; break;
      default: hw[c] = 0;
    }
  }
  const r = clamp(Math.round(420 / dt), 2, 12);
  smooth(hw, st, r); smooth(hw, st, Math.ceil(r / 2));
  smooth(sp, st, r);
  return { st, hw, sp, dt };
}
// box blur that keeps "no river" crisp so sources start cleanly
function smooth(a, st, r) {
  const src = a.slice(), n = a.length;
  for (let i = 0; i < n; i++) {
    if (!st[i]) continue;
    let s = 0, k = 0;
    for (let j = Math.max(0, i - r); j <= Math.min(n - 1, i + r); j++) if (st[j]) { s += src[j]; k++; }
    a[i] = s / k;
  }
}
// A river whose live span is only minutes long at this zoom is too short for
// its width to say anything (a minutes-old river at whole-day zoom): its
// widths and pools averaged out, so it draws as a clean short river
// instead of a wedge where the smoothing and a rising pool meet its source.
const STUB_COLS = 28;
function calmStub(s, segs) {
  // Its whole live length at this zoom, not just the part in view.
  const live = segs.filter((x) => x.state !== "ended");
  if (!live.length || xOf(live.at(-1).end) - xOf(live[0].start) >= STUB_COLS) return;
  let a = -1, b = -1;
  for (let c = 0; c < s.st.length; c++) if (s.st[c] && s.st[c] !== ST.ended) { if (a < 0) a = c; b = c; }
  if (a < 0) return;
  let sum = 0, n = 0;
  for (let c = a; c <= b; c++) if (s.st[c] && s.st[c] !== ST.ended) { sum += s.hw[c]; n++; }
  const mean = sum / n;
  for (let c = a; c <= b; c++) if (s.st[c] && s.st[c] !== ST.ended) s.hw[c] = mean;
}
function eventDist(events, cols) {
  const d = new Float32Array(cols).fill(255);
  for (const e of events) {
    const x = xOf(e.at);
    if (x < -40 || x > cols + 40) continue;
    const c0 = Math.max(0, Math.floor(x - 40)), c1 = Math.min(cols - 1, Math.ceil(x + 40));
    for (let c = c0; c <= c1; c++) d[c] = Math.min(d[c], Math.abs(c + .5 - x));
  }
  return d;
}

function buildTextures() {
  const cols = Math.max(1, Math.round(L.plotW)), rowsN = L.texRows;
  dataBuf = new Uint8Array(cols * rowsN * 4);
  mixBuf = new Uint8Array(cols * rowsN * 4);
  rowHW.clear();
  const put = (row, c, r, g, b, a, buf = dataBuf) => { const o = (row * cols + c) * 4; buf[o] = r; buf[o + 1] = g; buf[o + 2] = b; buf[o + 3] = a; };
  const { t0, t1 } = S.view, dt = (t1 - t0) / cols;
  for (const row of L.rows) {
    if (row.mode == null) continue;
    const T = row.tex;
    if (row.kind === "river") {
      const r = row.ref;
      const s = sampleSegs(S.view.t1 - S.view.t0 > FOLD_SPAN_S ? r.folded : r.segs, cols, r.act);
      const ed = eventDist(r.ship.filter((e) => e.kind !== "commit"), cols);
      calmStub(s, r.segs);
      rowHW.set(row.key, s);
      for (let c = 0; c < cols; c++) put(T, c, s.st[c] | (r.coarse && (s.st[c] === ST.working || s.st[c] === ST.idle) ? 16 : 0), Math.round(clamp(s.hw[c], 0, 1) * 255), Math.round(ed[c]), Math.round(s.sp[c] * 255));
      // The orchestrator's row wears each holder's accent where it held the role.
      for (const h of r.holders ?? []) {
        const acc = hex(tone(h.accent));
        const a = Math.max(0, Math.floor(xOf(h.from))), b = Math.min(cols - 1, Math.ceil(xOf(h.to)));
        for (let c = a; c <= b; c++) put(T, c, acc[0] * 255, acc[1] * 255, acc[2] * 255, 255, mixBuf);
      }
    } else if (row.kind === "lane") {
      const segs = [], ships = [];
      const owner = new Float32Array(cols * 3);
      for (const run of row.ref.runs) {
        segs.push(...run.segs); ships.push(...run.ship);
        const a = Math.max(0, Math.floor(xOf(run.span[0]))), b = Math.min(cols - 1, Math.ceil(xOf(run.span[1])));
        const acc = hex(tone(run.accent));
        for (let c = a; c <= b; c++) { owner[c * 3] = acc[0]; owner[c * 3 + 1] = acc[1]; owner[c * 3 + 2] = acc[2]; }
      }
      segs.sort((a, b) => a.start - b.start);
      const act = actIndex(row.ref.runs.map((x) => ({ activity: [...x.act].map(([b, v]) => [b, v[0], v[1]]) })));
      const s = sampleSegs(segs, cols, act, { noEnded: true });
      const ed = eventDist(ships, cols);
      rowHW.set(row.key, s);
      const coarse = row.ref.fam !== "api";
      for (let c = 0; c < cols; c++) {
        put(T, c, s.st[c] | (coarse && s.st[c] === ST.working ? 16 : 0), Math.round(clamp(s.hw[c] * 1.1, 0, 1) * 255), Math.round(ed[c]), Math.round(s.sp[c] * 255));
        put(T, c, owner[c * 3] * 255, owner[c * 3 + 1] * 255, owner[c * 3 + 2] * 255, 255, mixBuf);
      }
    } else if (row.kind === "headless") {
      const H = S.headless, K = 5; // working, tool, lock, error, idle
      const cnt = new Float32Array(cols * K), act = new Float32Array(cols);
      const map = { working: 0, tool_wait: 1, lock_wait: 2, error: 3, idle: 4, waiting_you: 4 };
      for (const run of H.runs) for (const sg of run.segs) {
        const k = map[sg.state];
        if (k == null || sg.end < t0 || sg.start > t1) continue;
        const c0 = (sg.start - t0) / dt, c1 = (sg.end - t0) / dt;
        const a = Math.max(0, Math.floor(c0)), b = Math.min(cols - 1, Math.floor(c1));
        for (let c = a; c <= b; c++) {
          const f = Math.min(c + 1, c1) - Math.max(c, c0);
          cnt[c * K + k] += f;
          if (k === 0) act[c] += f * (run.act.size ? Math.max(.15, intensity(run.act, t0 + (c + .5) * dt)) : .5);
        }
      }
      const st = new Uint8Array(cols), hw = new Float32Array(cols);
      for (let c = 0; c < cols; c++) {
        let n = 0; for (let k = 0; k < K; k++) n += cnt[c * K + k];
        if (n > .04) { st[c] = 9; hw[c] = .16 + .82 * Math.sqrt(Math.min(1, n / H.maxN)); }
        else { st[c] = ST.ended; hw[c] = S.calm ? .05 : .1; }
      }
      const r = clamp(Math.round(420 / dt), 2, 12);
      smooth(hw, st, r); smooth(hw, st, Math.ceil(r / 2));
      const ed = eventDist(H.ship.filter((e) => e.kind !== "commit"), cols);
      for (let k = 0; k < K; k++) {
        const ch = new Float32Array(cols);
        for (let c = 0; c < cols; c++) ch[c] = cnt[c * K + k];
        smooth(ch, st, Math.ceil(r / 2)); smooth(ch, st, Math.ceil(r / 2));
        for (let c = 0; c < cols; c++) cnt[c * K + k] = ch[c];
      }
      rowHW.set(row.key, { st, hw });
      for (let c = 0; c < cols; c++) {
        let n = 0; for (let k = 0; k < K; k++) n += cnt[c * K + k];
        n = Math.max(n, 1e-6);
        const w = cnt[c * K] ? act[c] / cnt[c * K] : 0;
        put(T, c, st[c], Math.round(hw[c] * 255), Math.round(ed[c]), Math.round(clamp(.25 + .75 * w, 0, 1) * 255));
        put(T, c, cnt[c * K] / n * 255, cnt[c * K + 1] / n * 255, cnt[c * K + 2] / n * 255, cnt[c * K + 3] / n * 255, mixBuf);
      }
    } else if (row.kind === "gate") {
      const g = S.gate, depth = new Float32Array(cols), held = new Float32Array(cols), own = new Float32Array(cols * 3);
      for (const w of g.waits) {
        if (w.end < t0 || w.start > t1) continue;
        const c0 = (w.start - t0) / dt, c1 = (w.end - t0) / dt;
        for (let c = Math.max(0, Math.floor(c0)); c <= Math.min(cols - 1, Math.floor(c1)); c++) depth[c] += Math.min(c + 1, c1) - Math.max(c, c0);
      }
      for (const h of g.holds) {
        if (h.end < t0 || h.start > t1) continue;
        const c0 = (h.start - t0) / dt, c1 = (h.end - t0) / dt;
        const acc = hex(tone(h.owner ? h.owner.accent : HEADLESS_ACC));
        for (let c = Math.max(0, Math.floor(c0)); c <= Math.min(cols - 1, Math.floor(c1)); c++) {
          const f = Math.min(c + 1, c1) - Math.max(c, c0);
          if (f >= held[c]) { own[c * 3] = acc[0]; own[c * 3 + 1] = acc[1]; own[c * 3 + 2] = acc[2]; }
          held[c] = Math.max(held[c], f);
        }
      }
      for (let c = 0; c < cols; c++) {
        put(T, c, held[c] > .3 ? 1 : 0, Math.round(clamp(depth[c] / g.maxD, 0, 1) * 255), 0, 160);
        put(T, c, own[c * 3] * 255, own[c * 3 + 1] * 255, own[c * 3 + 2] * 255, 255, mixBuf);
      }
      g.depth = depth;
    }
  }
  L.cols = cols;
}

// ---------------------------------------------------------------- WebGL
const VS = `#version 300 es
in vec2 p;
uniform vec4 uRect; uniform vec2 uRes;
void main(){ vec2 px = uRect.xy + p * uRect.zw; vec2 c = px / uRes * 2. - 1.; gl_Position = vec4(c.x, -c.y, 0., 1.); }`;
const FS = `#version 300 es
precision highp float;
uniform sampler2D uData, uMix;
uniform vec4 uRect; uniform vec2 uRes;
uniform float uDpr, uTime, uDim, uNowX, uRow, uTex, uMaxD, uLight, uBed;
uniform vec3 uCanal; // the lock's canal: its top and foot, up from the row's foot, and the clear space above a full flood
uniform int uMode;
uniform vec3 uAccent;
out vec4 o;
const vec3 IVORY = vec3(.953,.918,.843);
const vec3 AMBER = vec3(.902,.624,0.);
const vec3 ERR = vec3(.835,.369,0.);
const vec3 DONEC = vec3(0.,.62,.451);
float h21(vec2 p){ p = fract(p*vec2(123.34,456.21)); p += dot(p, p+45.32); return fract(p.x*p.y); }
float vn(vec2 p){ vec2 i = floor(p), f = fract(p); vec2 u = f*f*(3.-2.*f);
  return mix(mix(h21(i), h21(i+vec2(1,0)), u.x), mix(h21(i+vec2(0,1)), h21(i+vec2(1,1)), u.x), u.y); }
float fbm(vec2 p){ float a = .5, s = 0.; for (int i = 0; i < 3; i++){ s += a*vn(p); p = p*2.03 + vec2(17.1,9.2); a *= .5; } return s; }

// flowing water, flow-mapped: two phases of noise advected along x, cross-faded so speed can vary per column
vec3 flowing(vec2 p, float yc, float hw, float spd, vec3 acc){
  float depth = 1. - (yc*yc)/(hw*hw + 1e-4);
  float calm = smoothstep(.0, .35, spd);          // 0 = still trickle, 1 = running
  vec3 deep = mix(vec3(.03,.028,.025), acc, mix(.12, .22, calm));
  vec3 shal = mix(vec3(.09,.083,.075), acc, mix(.30, .58, calm));
  vec3 c = mix(shal, deep, smoothstep(0., .8, depth));
  float T = 2.4, v = spd * 95.;
  float ph0 = fract(uTime/T), ph1 = fract(uTime/T + .5);
  vec2 q = p * vec2(.026, .21);
  float n0 = fbm(q - vec2(v*ph0*T*.026, 0.));
  float n1 = fbm(q - vec2(v*ph1*T*.026, 0.) + vec2(3.7, 1.3));
  float n = mix(n0, n1, abs(ph0*2. - 1.));
  float streak = smoothstep(.52, .82, n) * (.3 + .7*depth);
  c += mix(acc, IVORY, .7) * streak * (.05 + .5*spd);
  // fine glints that ride the current
  vec2 g = p * vec2(.035, .45) - vec2(uTime * v * .035, 0.);
  c += IVORY * pow(vn(g), 9.) * (.15 + .9*spd) * depth;
  c += (n - .5) * .06;
  return c;
}
vec3 still(vec2 p, float yc, float hw, vec3 tint, float k){
  float depth = 1. - (yc*yc)/(hw*hw + 1e-4);
  vec3 deep = mix(vec3(.028,.026,.024), tint, .16*k);
  vec3 shal = mix(vec3(.075,.07,.064), tint, .34*k);
  vec3 c = mix(shal, deep, smoothstep(0., .9, depth));
  c += IVORY * .06 * exp(-pow((yc/max(hw,.01) + .55)*4., 2.));
  c += (vn(p*vec2(.04,.25) + vec2(uTime*.06, 0.)) - .5) * .025;
  return c;
}
// contour lines parallel to the banks: the pooled, levelled look
float contours(float yc, float hw, float hpx, float gap){
  float d = (hw - abs(yc)) * hpx * .5;
  float f = abs(fract(d/gap) - .5);
  return smoothstep(.36, .5, f) * step(1.5, d);
}
float hatch(vec2 p){ return step(.55, fract((p.x - p.y)/7.)); }

// On a light page the water is a wash on paper: pale in the middle, its pigment gathered at the
// banks as it dries, which is also the edge it is seen by. Highlights are the paper showing through.
const vec3 PAPER = vec3(1.,.995,.985);
const float RIM = 1.6; // px of bank in full pigment: one whole pixel wherever the bank falls, so the edge holds the accent's 3:1
float fromBank(float yc, float hw, float hpx){ return max(0., (hw - abs(yc)) * hpx * .5); }
vec3 wash(float yc, float hw, float hpx, vec3 pig, float body){
  float across = hw * hpx * .5;
  vec3 pale = mix(PAPER, pig, body);
  return mix(pale, pig, exp(-max(0., fromBank(yc, hw, hpx) - RIM) / clamp(across*.2, 1., 4.)));
}
vec3 flowingL(vec2 p, float yc, float hw, float hpx, float spd, vec3 pig){
  float depth = 1. - (yc*yc)/(hw*hw + 1e-4), calm = smoothstep(.0, .35, spd);
  vec3 c = wash(yc, hw, hpx, pig, mix(.46, .58, calm));
  float T = 2.4, v = spd * 95.;
  float ph0 = fract(uTime/T), ph1 = fract(uTime/T + .5);
  vec2 q = p * vec2(.026, .21);
  float n0 = fbm(q - vec2(v*ph0*T*.026, 0.));
  float n1 = fbm(q - vec2(v*ph1*T*.026, 0.) + vec2(3.7, 1.3));
  float n = mix(n0, n1, abs(ph0*2. - 1.));
  c = mix(c, pig, smoothstep(.52, .2, n) * .5 * depth);
  c = mix(c, PAPER, smoothstep(.5, .8, n) * (.25 + .75*depth) * (.18 + .6*spd));
  vec2 g = p * vec2(.035, .45) - vec2(uTime * v * .035, 0.);
  c = mix(c, PAPER, pow(vn(g), 9.) * (.3 + .7*spd) * depth);
  return mix(pig, c, smoothstep(RIM, RIM + 1.5, fromBank(yc, hw, hpx))); // no highlight crosses the bank
}
vec4 shadeL(int st, vec2 p, float yc, float hw, float spd, float evd, float hpx, vec3 pig, bool coarse){
  vec3 c;
  float depth = 1. - (yc*yc)/(hw*hw + 1e-4), dome = sqrt(max(depth, 0.));
  if (st >= 1 && st <= 3) {
    c = flowingL(p, yc, hw, hpx, spd, pig);
    if (st == 2) c = mix(c, pig*.6, step(.5, fract(p.x/14.)) * (1. - smoothstep(.0, .12, abs(yc))) * .6);
  }
  else if (st == 4) {                      // asking you: the amber pool, the brightest thing on the page
    c = mix(vec3(.62,.37,0.), vec3(1.,.76,.2), smoothstep(0., .55, dome));
    c = mix(c, vec3(.76,.47,.02), contours(yc, hw, hpx, 4.5)*.45);
    c = mix(c, PAPER, exp(-pow((yc/hw + .45)*3.2, 2.)) * dome * .5);
    c += AMBER * .07 * sin(uTime*1.7 - dome*5.);
  }
  else if (st == 5) {                      // queued on the lock: levelled, its lines parallel to the banks
    c = wash(yc, hw, hpx, vec3(.49,.38,.18), .3);
    c = mix(c, vec3(.49,.38,.18), contours(yc, hw, hpx, 3.6)*.55);
  }
  else if (st == 6) {                      // API error: roiling
    float n = fbm(p*vec2(.11,.26) + vec2(uTime*1.1, -uTime*.8));
    c = mix(vec3(1.,.84,.74), vec3(.8,.31,.05), smoothstep(.2, .72, n));
    c = mix(vec3(.66,.22,.02), c, smoothstep(0., 3., (hw - abs(yc)) * hpx * .5));
  }
  else if (st == 7) {                      // reported done: still and clear, never closed
    c = wash(yc, hw, hpx, vec3(0.,.46,.33), .34);
    c = mix(c, vec3(0.,.46,.33), (1. - smoothstep(0., .18, abs(yc)))*.45);
  }
  else if (st == 8) {                      // dry bed
    float pb = step(.78, h21(floor(p/vec2(3.,2.))));
    c = vec3(.51,.487,.455) - pb*.12 + (vn(p*.4) - .5)*.05;
  }
  else { return vec4(0.); }
  if (coarse) c = mix(c, PAPER, hatch(p)*.45);
  if (st >= 1 && st <= 7 && evd < 254.) {     // ripples ring out from what shipped
    float r = length(vec2(evd, yc*hpx*.5));
    c = mix(c, PAPER, .45 * smoothstep(.6, 1., sin(r*.85 - uTime*3.2)) * exp(-r/9.));
  }
  if (st >= 1 && st <= 6) {                  // the leading edge where water arrives at now
    float d = uNowX - p.x;
    if (d >= 0. && d < 40.) c = mix(c, PAPER, .4 * exp(-d/7.));
  }
  return vec4(clamp(c, 0., 1.), 1.);
}

vec4 shade(int st, vec2 p, float yc, float hw, float spd, float evd, float hpx, vec3 acc, bool coarse){
  if (uLight > .5) return shadeL(st, p, yc, hw, spd, evd, hpx, acc, coarse);
  vec3 c; float a = 1.;
  if (st >= 1 && st <= 3) {               // working, a long tool call, idle: one water, its speed from the data
    c = flowing(p, yc, hw, spd, acc);
    if (st == 2) {                         // a long tool call: a dashed line down the slow current
      float dash = step(.5, fract(p.x/14.)) * (1. - smoothstep(.0, .12, abs(yc)));
      c = mix(c, IVORY*.6, dash*.5);
    }
  }
  else if (st == 4) {                      // asking you: an amber pool that rises toward the viewer
    float depth = 1. - (yc*yc)/(hw*hw + 1e-4);
    float dome = sqrt(max(depth, 0.));
    c = mix(vec3(.30,.18,.02), AMBER, .35 + .55*dome);
    float l = contours(yc, hw, hpx, 4.5);
    c = mix(c, vec3(1.,.86,.55), l*.55);
    float spec = exp(-pow((yc/hw + .45)*3.2, 2.)) * dome;
    c += vec3(1.,.93,.75) * spec * .35;
    c += AMBER * .18 * (.5 + .5*sin(uTime*1.7 - dome*5.));
  }
  else if (st == 5) {                      // queued on the lock: dark, held-back, levelled
    c = still(p, yc, hw, vec3(.62,.47,.2), 1.5);
    float l = contours(yc, hw, hpx, 3.6);
    c = mix(c, vec3(.62,.5,.26), l*.7);
  }
  else if (st == 6) {                      // API error: roiling
    float n = fbm(p*vec2(.11,.26) + vec2(uTime*1.1, -uTime*.8));
    c = mix(vec3(.22,.08,.02), ERR, .35 + .6*n);
    c = mix(c, vec3(.98,.65,.45), smoothstep(.62,.8,n)*.6);
  }
  else if (st == 7) {                      // reported done: still and clear, never closed
    c = still(p, yc, hw, DONEC, 1.6);
    c = mix(c, DONEC*.9 + .1, (1. - smoothstep(0., .18, abs(yc)))*.35);
  }
  else if (st == 8) {                      // dry bed
    float pb = step(.78, h21(floor(p/vec2(3.,2.))));
    c = vec3(.19,.18,.165) + pb*.13 + (vn(p*.4) - .5)*.04;
  }
  else { return vec4(0.); }
  if (coarse) c = mix(c, c*.55 + vec3(.06,.05,.03), hatch(p));
  if (st >= 1 && st <= 7 && evd < 254.) {     // ripples ring out from what shipped
    float r = length(vec2(evd, yc*hpx*.5));
    float ring = sin(r*.85 - uTime*3.2);
    c += IVORY * .13 * smoothstep(.6, 1., ring) * exp(-r/9.);
  }
  if (st >= 1 && st <= 6) {                  // the leading edge where water arrives at now
    float d = uNowX - p.x;
    if (d >= 0. && d < 40.) c += IVORY * .14 * exp(-d/7.);
  }
  float edge = (hw - abs(yc)) * hpx * .5;
  c += IVORY * .06 * (1. - smoothstep(0., 2.5, edge));
  return vec4(c, a);
}

void main(){
  vec2 fc = vec2(gl_FragCoord.x, uRes.y - gl_FragCoord.y);
  vec2 lp = (fc - uRect.xy) / uDpr;            // CSS px inside the row
  float hpx = uRect.w / uDpr;
  int col = int(floor((gl_FragCoord.x) / uDpr));
  vec4 d = texelFetch(uData, ivec2(col, int(uTex)), 0);
  vec4 mx = texelFetch(uMix, ivec2(col, int(uTex)), 0);
  int code = int(d.r*255. + .5);
  bool coarse = code >= 16; int st = code - (coarse ? 16 : 0);
  float spd = d.a;
  float evd = d.b * 255.;
  vec2 p = vec2(lp.x, lp.y);
  vec4 res = vec4(0.);

  if (uMode == 2) {                             // the heavy lock: a canal with a flood backed up behind the gate
    float canalTop = hpx - uCanal.x, canalBot = hpx - uCanal.y;
    float per = (canalTop - uCanal.z) / uMaxD;
    float level = d.g * uMaxD * per;
    if (lp.y >= canalTop && lp.y <= canalBot) {
      float yc = (lp.y - (canalTop+canalBot)*.5) / ((canalBot-canalTop)*.5);
      if (uLight > .5) {
        res = st == 1 ? vec4(flowingL(p, yc, .95, canalBot - canalTop, .55, mx.rgb), 1.)
          : vec4(mix(vec3(.84,.82,.785), vec3(.66,.635,.595), smoothstep(.36, .28, abs(yc)) * (.75 + .5*(vn(p*vec2(.04,.25)) - .5))), 1.);
      }
      else if (st == 1) res = vec4(flowing(p, yc, .95, .55, mx.rgb*.7), 1.);
      else {
        float hw = .32;
        float m = clamp((hw - abs(yc))*11.*.5 + .5, 0., 1.);
        res = vec4(still(p, yc, hw, vec3(.4,.38,.34), .5)*m, m);
        res += vec4(vec3(.09,.085,.08), 1.) * (1. - m) * .9;
      }
    } else if (lp.y < canalTop) {
      float fd = canalTop - lp.y;
      if (fd < level && uLight > .5) {           // the queue, as a wash stacked one level an agent
        vec3 pig = vec3(.56,.39,.09);
        vec3 c = mix(mix(PAPER, pig, .62), mix(PAPER, pig, .3), clamp(fd/max(level,1.), 0., 1.));
        c = mix(c, pig, smoothstep(.40, .5, abs(fract(fd/per) - .5)) * .45);
        res = vec4(mix(c, pig*.86, 1. - smoothstep(0., 1.8, level - fd)), 1.);
      } else if (fd < level) {
        vec3 c = mix(vec3(.16,.13,.075), vec3(.055,.05,.04), clamp(fd/max(level,1.), 0., 1.));
        c += (vn(p*vec2(.03,.3) + vec2(uTime*.04,0.)) - .5)*.03;
        float lf = abs(fract(fd/per) - .5);
        c = mix(c, vec3(.55,.44,.2), smoothstep(.40, .5, lf) * .8);
        float surf = 1. - smoothstep(0., 1.6, level - fd);
        c = mix(c, IVORY*.75, surf*.8);
        res = vec4(c, 1.);
      }
    }
  } else {
    float yc = (lp.y - hpx*.5) / (hpx*.5);
    vec3 acc = uMode == 3 || (uMode == 0 && mx.a > .5) ? mx.rgb : uAccent;
    float hw = d.g;
    if (st != 0) {
      float wob = vn(vec2(lp.x*.045, uRow*3.1 + (yc < 0. ? 5. : 0.)));
      hw *= 1. + .07*(wob - .5);
    }
    float m = clamp((hw - abs(yc))*hpx*.5 + .5, 0., 1.);
    // most of each row is dry land: skip the water maths there (an ask still glows past its banks)
    if (m <= 0. && st != 4) { o = vec4(0.); return; }
    if (uMode == 1 && st == 9) {                // braided headless river: bands of working, tool, lock, error, idle
      float s = (yc/hw + 1.) * .5;
      float b1 = mx.r, b2 = b1 + mx.g, b3 = b2 + mx.b, b4 = b3 + mx.a;
      int sub = s < b1 ? 1 : s < b2 ? 2 : s < b3 ? 5 : s < b4 ? 6 : 3;
      float ssp = sub == 1 ? spd : sub == 2 ? .1 : .025;
      res = shade(sub, p, yc, hw, ssp, evd, hpx, acc, false);
      float bandEdge = min(min(abs(s-b1), abs(s-b2)), min(abs(s-b3), abs(s-b4))) * hw * hpx;
      res.rgb *= mix(.62, 1., smoothstep(0., 1.1, bandEdge));
      res *= m;
    } else if (st != 0 && m > 0.) {
      res = shade(st, p, yc, hw, spd, evd, hpx, acc, coarse) * m;
      if (st == 8) res *= uBed;                  // a dry bed steps back in the calm view
    }
    if (st == 4) {                               // the glow that makes an ask visible from across the room
      float out_ = max(0., (abs(yc) - hw) * hpx * .5);
      // On paper it is a soft halo that fades before the row ends, never a block of tan.
      float g = uLight > .5 ? exp(-out_/2.6) * (1. - m) * (.42 + .08*sin(uTime*1.7)) : exp(-out_/9.) * (1. - m) * (.62 + .1*sin(uTime*1.7));
      res += vec4(AMBER * g, g);
    }
  }
  if (uLight > .5) { o = res * mix(.38, 1., uDim); return; }
  res.rgb *= mix(.4, 1., uDim);
  res.a *= mix(.55, 1., uDim);
  o = res;
}`;

let gl = null, prog = null, U = {}, texData = null, texMix = null;
function initGL() {
  gl = glc.getContext("webgl2", { premultipliedAlpha: true, antialias: false, alpha: true });
  if (!gl) return false;
  const sh = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) { log.warn("clock: shader did not compile", { why: gl.getShaderInfoLog(s) }); return null; } return s; };
  const v = sh(gl.VERTEX_SHADER, VS), f = sh(gl.FRAGMENT_SHADER, FS);
  if (!v || !f) { gl = null; return false; }
  prog = gl.createProgram(); gl.attachShader(prog, v); gl.attachShader(prog, f); gl.linkProgram(prog);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) { log.warn("clock: shader did not link", { why: gl.getProgramInfoLog(prog) }); gl = null; return false; }
  gl.useProgram(prog);
  for (const n of ["uRect", "uRes", "uDpr", "uTime", "uDim", "uNowX", "uRow", "uTex", "uMaxD", "uBed", "uCanal", "uMode", "uLight", "uAccent", "uData", "uMix"]) U[n] = gl.getUniformLocation(prog, n);
  const buf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, buf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([0, 0, 1, 0, 0, 1, 1, 1]), gl.STATIC_DRAW);
  const loc = gl.getAttribLocation(prog, "p"); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
  const mk = () => { const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE); return t; };
  texData = mk(); texMix = mk();
  gl.uniform1i(U.uData, 0); gl.uniform1i(U.uMix, 1);
  gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
  return true;
}
function uploadTextures() {
  if (!gl) return;
  // the shader reads one texel per CSS px column; keep device columns mapped by uDpr
  gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, texData);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, L.cols, L.texRows, 0, gl.RGBA, gl.UNSIGNED_BYTE, dataBuf);
  gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, texMix);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, L.cols, L.texRows, 0, gl.RGBA, gl.UNSIGNED_BYTE, mixBuf);
}
function renderGL(time) {
  if (!gl) { render2D(); return; }
  gl.viewport(0, 0, glc.width, glc.height);
  gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
  gl.uniform2f(U.uRes, glc.width, glc.height);
  gl.uniform1f(U.uDpr, L.dpr); gl.uniform1f(U.uTime, time); gl.uniform1f(U.uLight, light ? 1 : 0);
  gl.uniform1f(U.uNowX, xOf(S.win.end)); gl.uniform1f(U.uMaxD, S.gate.maxD);
  gl.uniform1f(U.uBed, S.calm ? .6 : 1);
  gl.uniform3f(U.uCanal, canal().top, canal().foot, canal().clear);
  // Band rows are cut at the pinned lock row's foot (GL's scissor counts from the bottom).
  gl.scissor(0, 0, glc.width, Math.round((L.VH - L.pinH) * L.dpr));
  for (const row of L.rows) {
    if (row.mode == null) continue;
    const y = vy(row);
    if (!row.pin && (y + row.h <= L.pinH || y >= L.VH)) continue;
    if (row.pin) gl.disable(gl.SCISSOR_TEST); else gl.enable(gl.SCISSOR_TEST);
    gl.uniform4f(U.uRect, 0, (y + (row.strip || 0)) * L.dpr, glc.width, waterH(row) * L.dpr);
    gl.uniform1i(U.uMode, row.mode); gl.uniform1f(U.uTex, row.tex); gl.uniform1f(U.uRow, row.idx);
    const acc = row.ref && row.ref.accent ? hex(tone(row.ref.accent)) : light ? [.42, .36, .27] : [.8, .75, .65];
    gl.uniform3f(U.uAccent, acc[0], acc[1], acc[2]);
    const dim = !S.pinned || row.kind === "gate" || row.key === S.pinned || (S.pinned === "h" && row.kind === "lane") ? 1 : 0;
    gl.uniform1f(U.uDim, dim);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }
  gl.disable(gl.SCISSOR_TEST);
}

// a plain, still fallback when WebGL2 is missing
function render2D() {
  const ctx = glc.getContext("2d");
  if (!ctx) return;
  ctx.setTransform(L.dpr, 0, 0, L.dpr, 0, 0);
  ctx.clearRect(0, 0, L.plotW, L.VH);
  const pal = light ? ["", "#a08347", "#c4b08a", "#a8a29a", "#e69f00", "#b5a37d", "#c04a12", "#5aa98c", "#96908a", "#b39b69"] : ["", "#8a7a5c", "#5d5444", "#2a2620", "#e69f00", "#3b3326", "#d55e00", "#0d4a38", "#33302c", "#7a6c52"];
  for (const row of L.rows) {
    const s = rowHW.get(row.key);
    if (!s) continue;
    const top = vy(row), half = waterH(row) / 2, cy = top + (row.strip || 0) + half;
    if (!row.pin && top + row.h <= L.pinH) continue;
    ctx.save();
    if (!row.pin) { ctx.beginPath(); ctx.rect(0, L.pinH, L.plotW, L.VH - L.pinH); ctx.clip(); }
    for (let c = 0; c < s.st.length; c++) {
      if (!s.st[c]) continue;
      const h = s.hw[c] * half;
      ctx.fillStyle = pal[s.st[c]] || "#555";
      ctx.fillRect(c, cy - h, 1, h * 2);
    }
    ctx.restore();
  }
}

// ---------------------------------------------------------------- overlay (2D, redrawn only on change)
const ov = ovc.getContext("2d");
const FONT = getComputedStyle(root).getPropertyValue("--font");
// What the overlay writes and rules with: the page's palette, read when it changes.
// The stone, the marks and the colours that call you have one set for every dark
// palette and one for every light one (clock.css), as the water has (the shader's uLight).
const INKS = {
  wall: "--wall-bg", sunk: "--plinth-bg", line: "--card-line", text: "--text", dim: "--text-dim", quiet: "--text-quiet", faint: "--text-faint", gold: "--band-gold",
  onGold: "--on-gold", mark: "--mark", stone: "--stone", joint: "--stone-joint", bank: "--bank", red: "--red", ask: "--ask", done: "--done-text",
};
const readInks = () => {
  const css = getComputedStyle(root);
  return Object.fromEntries(Object.entries(INKS).map(([k, name]) => [k, css.getPropertyValue(name).trim()]));
};
let inks = readInks();
/** `ink` (#rrggbb), seen through at `alpha`. */
const see = (ink, alpha) => ink + Math.round(alpha * 255).toString(16).padStart(2, "0");
/** Draw in the palette now worn; nothing when it has not changed (the phone says it with every snapshot). */
function repaint() {
  const next = readInks();
  const lit = isLight();
  if (lit === light && Object.keys(INKS).every((k) => next[k] === inks[k])) return;
  inks = next;
  if (lit !== light) S.dirtyTex = true; // the accents in the water's own data have a tone for each scheme
  light = lit;
  S.dirtyOv = true;
  kick();
}
function niceStep(span, px) {
  const steps = [60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600];
  const min = S.phone ? 62 : 84;
  for (const s of steps) if (s / span * px >= min) return s;
  return 43200;
}
function tzOffset(t) {
  // seconds east of UTC for TZ at t, so ticks land on local hours
  const parts = new Intl.DateTimeFormat("en-US", { timeZone: TZ, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" }).formatToParts(new Date(t * 1000));
  const g = (k) => +parts.find((p) => p.type === k).value;
  return (Date.UTC(g("year"), g("month") - 1, g("day"), g("hour"), g("minute"), g("second")) / 1000) - t;
}
function drawOverlay() {
  const ctx = ov, W = L.plotW;
  ctx.setTransform(L.dpr, 0, 0, L.dpr, 0, 0);
  ctx.clearRect(0, 0, W, L.VH);
  const { t0, t1 } = S.view, span = t1 - t0;
  const axis = L.rows[0];
  // outside the record: before the window
  const xs = xOf(S.win.start);
  if (xs > 0) {
    ctx.save();
    ctx.fillStyle = see(inks.sunk, .7); ctx.fillRect(0, axis.h, xs, L.VH - axis.h);
    // The hatch's diagonals run a plot height to the right: kept inside the strip they shade.
    ctx.beginPath(); ctx.rect(0, axis.h, xs, L.VH - axis.h); ctx.clip();
    ctx.strokeStyle = see(inks.faint, .22); ctx.lineWidth = 1;
    for (let x = -L.VH; x < xs; x += 9) { ctx.beginPath(); ctx.moveTo(x, L.VH); ctx.lineTo(x + L.VH, axis.h); ctx.stroke(); }
    ctx.restore();
    ctx.fillStyle = inks.sunk; ctx.fillRect(0, axis.h, Math.min(xs, 0), 0);
    if (xs > (S.calm ? 260 : 90)) { ctx.fillStyle = inks.faint; ctx.font = `500 12px ${FONT}`; ctx.textAlign = "right"; ctx.fillText("before the record", xs - 8, axis.h + 18); }
  }
  // ticks
  const step = niceStep(span, W);
  const off = tzOffset(t0);
  let tk = Math.ceil((t0 + off) / step) * step - off;
  ctx.font = `500 12px ${FONT}`; ctx.textAlign = "center"; ctx.textBaseline = "alphabetic";
  let lastDay = null;
  for (; tk <= t1; tk += step) {
    const x = Math.round(xOf(tk)) + .5;
    const local = (tk + off) % 86400;
    const midnight = local === 0;
    ctx.strokeStyle = midnight ? see(inks.gold, .35) : see(inks.text, .07);
    ctx.beginPath(); ctx.moveTo(x, axis.h - 6); ctx.lineTo(x, L.VH); ctx.stroke();
    ctx.fillStyle = midnight ? inks.gold : inks.quiet;
    const lbl = midnight ? fmtDay.format(new Date(tk * 1000)) : hm(tk);
    if (x > 24 && x < W - (S.calm ? 100 : 60)) ctx.fillText(lbl, x, 21); // clear of the now label, which ends at the calm view's edge
    lastDay = midnight ? tk : lastDay;
  }
  ctx.strokeStyle = inks.line; ctx.beginPath(); ctx.moveTo(0, axis.h - .5); ctx.lineTo(W, axis.h - .5); ctx.stroke();

  for (const row of L.rows) {
    if (row.kind === "gate") drawGate(ctx, row);
    else if (row.pin && row.kind === "river") drawHolders(ctx, row, drawRiver(ctx, row, row.ref, true));
  }
  // The band, drawn where it has scrolled to and cut at the lock row's foot.
  ctx.save();
  ctx.beginPath(); ctx.rect(0, L.pinH, W, L.VH - L.pinH); ctx.clip();
  ctx.translate(0, -S.scroll);
  for (const row of L.rows) {
    if (row.pin || row.y + row.h <= L.pinH + S.scroll || row.y >= L.VH + S.scroll) continue;
    if (row.kind === "river") drawRiver(ctx, row, row.ref, true);
    else if (row.kind === "lane") drawLane(ctx, row);
    else if (row.kind === "headless") drawHeadless(ctx, row);
  }
  ctx.restore();
  // now line
  const nx = xOf(S.win.end);
  if (nx >= -2 && nx <= W + 2) {
    const x = Math.min(W - 1, Math.round(nx)) + .5;
    ctx.strokeStyle = inks.gold; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(x, axis.h - 2); ctx.lineTo(x, L.VH); ctx.stroke();
    ctx.lineWidth = 1;
    const label = "now " + hm(S.win.end);
    ctx.font = `600 12px ${FONT}`;
    const tw = ctx.measureText(label).width + 14;
    const lx = clamp(x - tw / 2, 2, W - tw - 2);
    ctx.fillStyle = inks.gold; roundRect(ctx, lx, 5, tw, 21, 4); ctx.fill();
    ctx.fillStyle = inks.onGold; ctx.textAlign = "left"; ctx.fillText(label, lx + 7, 20);
  }
  drawFlood();
  S.dirtyOv = false;
}
// beneath the rivers: while agents queue, backed-up water fills the space between them and the gate
const un = unc.getContext("2d");
const FLOOD = { dark: ["rgba(140,108,52,.55)", "rgba(110,84,40,.30)", "rgba(90,70,36,.12)"], light: ["rgba(190,138,46,.34)", "rgba(196,150,66,.15)", "rgba(200,160,84,.04)"] };
function drawFlood() {
  un.setTransform(L.dpr, 0, 0, L.dpr, 0, 0);
  un.clearRect(0, 0, L.plotW, L.VH);
  const gr = gateRow(), hr = L.rows.find((r) => r.kind === "headless");
  const depth = S.gate.depth;
  // Calm, each stream's dams tell its own waits: the flood over the whole day shows with the lock's card.
  if (!depth || !gr || !hr || (S.calm && card?.key !== "g")) return;
  const top = gr.y + gr.h - canal().foot, bot = clamp(midY(hr) - (hr.pin ? 0 : S.scroll), top, L.VH);
  const grad = un.createLinearGradient(0, top, 0, bot);
  FLOOD[light ? "light" : "dark"].forEach((colour, i) => grad.addColorStop([0, .55, 1][i], colour));
  un.fillStyle = grad;
  for (let c = 0; c < depth.length; c++) {
    const v = depth[c] / S.gate.maxD;
    if (v < .02) continue;
    un.globalAlpha = Math.min(1, .15 + v * .85);
    un.fillRect(c, top, 1, bot - top);
  }
  un.globalAlpha = 1;
}
function roundRect(ctx, x, y, w, h, r) { ctx.beginPath(); ctx.roundRect ? ctx.roundRect(x, y, w, h, r) : ctx.rect(x, y, w, h); }
const WIDE_CANAL = { top: 30, foot: 8, clear: 8 }, CALM_CANAL = { ...CANAL, clear: 0 };
const canal = () => (S.calm ? CALM_CANAL : WIDE_CANAL);
/** Where a thread up to the lock meets it: its canal's foot. */
function canalFoot() { const row = gateRow(); return row.y + row.h - canal().foot; }
function gateRow() { return L.rows.find((r) => r.kind === "gate"); }

function drawGate(ctx, row) {
  const W = L.plotW, { top: up, foot, clear } = canal(), top = row.y + row.h - up, bot = row.y + row.h - foot;
  if (S.calm) {
    // A slim canal between two hairline banks; the busiest moment is on the lock's card.
    ctx.fillStyle = see(inks.bank, .75); ctx.fillRect(0, top - 1, W, 1); ctx.fillRect(0, bot, W, 1);
    return;
  }
  ctx.fillStyle = inks.bank; ctx.fillRect(0, top - 2, W, 2); ctx.fillRect(0, bot, W, 3);
  // label the flood's peak
  const g = S.gate, px = xOf(g.peakAt);
  const per = (row.h - up - clear) / g.maxD;
  if (px > 40 && px < W - 40) {
    const y = top - g.maxD * per;
    ctx.fillStyle = inks.text; ctx.font = `600 12.5px ${FONT}`;
    const txt = `${g.maxD} queued at ${hm(g.peakAt)}`;
    const tw = ctx.measureText(txt).width;
    const left = px + 10 + tw < W - 4;
    ctx.textAlign = left ? "left" : "right";
    ctx.fillText(txt, px + (left ? 10 : -10), Math.max(row.y + 13, y + 4));
    ctx.strokeStyle = inks.text; ctx.beginPath(); ctx.moveTo(px + .5, Math.max(row.y + 4, y - 2)); ctx.lineTo(px + .5, Math.max(row.y + 4, y + 8)); ctx.stroke();
  }
}

// Portraits drawn on the canvas (the orchestrator's handovers): loaded once,
// and the overlay redrawn when one arrives.
const IMGS = new Map();
function loaded(src) {
  if (!src) return null;
  let i = IMGS.get(src);
  if (!i) { i = new Image(); i.onload = () => { S.dirtyOv = true; kick(); }; i.src = src; IMGS.set(src, i); }
  return i.complete && i.naturalWidth ? i : null;
}
/** The orchestrator's row: each holder's name on its stretch, and at each handover a mark with the incoming face. */
function drawHolders(ctx, row, drawn) {
  const r = row.ref, W = L.plotW, top = row.y;
  if (!r.holders) return;
  const { tagLimit = W, tags = [] } = drawn ?? {};
  // Calm, the row's own name (its holder now) starts the strip, so that name is not drawn again on its stretch.
  const from = S.calm ? row.nameW + 4 : 0, plate = S.calm ? 15 : 17, y0 = S.calm ? top + L.base - 11 : top + 3, line = S.calm ? top + L.base : top + 15;
  const clear = (a, b) => b <= tagLimit && a >= from && !tags.some(([x0, x1]) => a < x1 + 6 && b > x0 - 6);
  ctx.save();
  ctx.globalAlpha = S.pinned && S.pinned !== r.key ? .45 : 1;
  ctx.font = `600 11.5px ${FONT}`; ctx.textAlign = "left"; ctx.textBaseline = "alphabetic";
  let lastEnd = -1e9;
  for (const h of r.holders) {
    const xa = Math.max(0, xOf(h.from)), xb = Math.min(W, xOf(h.to));
    if (xb <= xa || (S.calm && h === r.holders.at(-1) && h.name === r.holder)) continue;
    const tw = ctx.measureText(h.name).width;
    // Calm, over the middle of its stretch: beside the row's name it would read as part of it.
    const tx = S.calm ? Math.max(from + 6, (xa + xb - tw) / 2) : xa + 16;
    if (tx + tw + 6 > xb || tx < lastEnd + 10 || !clear(tx - 5, tx + tw + 5)) continue;
    ctx.fillStyle = see(inks.sunk, .8); roundRect(ctx, tx - 5, y0, tw + 10, plate, 4); ctx.fill();
    ctx.fillStyle = tone(h.accent); ctx.fillRect(tx - 5, y0 + plate - 2, tw + 10, 2);
    ctx.fillStyle = inks.mark; ctx.fillText(h.name, tx, line);
    lastEnd = tx + tw;
  }
  for (const ho of r.handovers) {
    const x = xOf(ho.at);
    if (x < -12 || x > W + 12) continue;
    ctx.strokeStyle = tone(ho.accent); ctx.lineWidth = 2;
    const R = S.calm ? 8 : 9, cy = top + (S.calm ? 9 : 12);
    ctx.beginPath(); ctx.moveTo(x, cy + R + 1); ctx.lineTo(x, top + row.h - 4); ctx.stroke();
    const face = loaded(ho.portrait);
    if (!clear(x - R, x + R)) continue; // the tick stays; the face would cover a tag
    ctx.save();
    ctx.beginPath(); ctx.arc(x, cy, R, 0, 7); ctx.closePath();
    if (face) { ctx.clip(); ctx.drawImage(face, x - R, cy - R, R * 2, R * 2); }
    else { ctx.fillStyle = tone(ho.accent); ctx.fill(); }
    ctx.restore();
    ctx.lineWidth = 2; ctx.strokeStyle = tone(ho.accent);
    ctx.beginPath(); ctx.arc(x, cy, R, 0, 7); ctx.stroke();
  }
  ctx.restore();
}

function drawDam(ctx, x, cy, half) {
  const h = Math.max(10, half * 2 + 8);
  ctx.fillStyle = inks.stone; ctx.strokeStyle = inks.sunk; ctx.lineWidth = 1;
  ctx.fillRect(x - 2.5, cy - h / 2, 5, h); ctx.strokeRect(x - 2.5, cy - h / 2, 5, h);
  ctx.fillStyle = inks.joint;
  for (let y = cy - h / 2 + 4; y < cy + h / 2 - 2; y += 5) ctx.fillRect(x - 2, y, 4, 1);
}
/**
 * What a stretch shipped, on its water. `lid(x)` is the highest a mark may stand at `x`: over a calm row's name or
 * tag a flag stands lower, on the water, and never above its own row.
 */
function drawShip(ctx, ship, cy, half, minGap, lid = null, foot = Infinity) {
  const last = {};
  for (const e of ship) {
    const x = xOf(e.at);
    if (x < -6 || x > L.plotW + 6) continue;
    const k = e.kind === "push" ? null : e.kind;
    if (!k) continue;
    if (last[k] != null && x - last[k] < minGap) continue;
    last[k] = x;
    if (k === "commit") {
      ctx.fillStyle = inks.mark; ctx.strokeStyle = inks.sunk; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.arc(x, cy, 2.3, 0, 7); ctx.fill(); ctx.stroke();
    } else if (k === "pr_open") {
      const y0 = Math.max(cy - half - 2, lid ? lid(x) + 13 : -Infinity);
      ctx.strokeStyle = inks.mark; ctx.lineWidth = 1.3;
      ctx.beginPath(); ctx.moveTo(x, cy); ctx.lineTo(x, y0 - 12); ctx.stroke();
      ctx.fillStyle = inks.gold; ctx.beginPath(); ctx.moveTo(x, y0 - 12); ctx.lineTo(x + 9, y0 - 9); ctx.lineTo(x, y0 - 6); ctx.fill();
    } else if (k === "pr_merge") {
      const y0 = Math.max(cy - half - 8, lid ? lid(x) + 7 : -Infinity);
      ctx.fillStyle = inks.gold; ctx.strokeStyle = inks.sunk; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(x, y0 - 6); ctx.lineTo(x + 5, y0); ctx.lineTo(x, y0 + 6); ctx.lineTo(x - 5, y0); ctx.closePath(); ctx.fill(); ctx.stroke();
    } else if (k === "ci_red") {
      const y0 = Math.min(cy + half + 8, foot - 5);
      ctx.strokeStyle = inks.red; ctx.lineWidth = 2.2; ctx.lineCap = "round";
      ctx.beginPath(); ctx.moveTo(x - 4, y0 - 4); ctx.lineTo(x + 4, y0 + 4); ctx.moveTo(x + 4, y0 - 4); ctx.lineTo(x - 4, y0 + 4); ctx.stroke();
      ctx.lineCap = "butt";
    }
    ctx.lineWidth = 1;
  }
}
function hwAt(key, x) {
  const s = rowHW.get(key);
  if (!s) return 0;
  const c = clamp(Math.round(x), 0, s.hw.length - 1);
  return s.hw[c];
}
/** The highest a mark may stand at `x` in a calm row: under its name and its tag, else at the row's own top. */
const lidOf = (row) => (S.calm ? (x) => (x < (row.nameW ?? 0) || x > L.plotW - (row.tagW ?? 0) ? waterY(row) : row.y) : null);
function drawRiver(ctx, row, r) {
  const cy = midY(row), H2 = waterH(row) / 2, W = L.plotW;
  const pinned = S.pinned === r.key, dim = S.pinned && !pinned;
  ctx.globalAlpha = dim ? .45 : 1;
  // source: a spring where the river begins
  const first = r.segs[0];
  const sx = xOf(first.start);
  if (sx > 2 && sx < W) {
    ctx.strokeStyle = tone(r.accent); ctx.lineWidth = 1.5;
    for (const rr of [4, 8]) { ctx.globalAlpha = (dim ? .45 : 1) * (rr === 4 ? .9 : .4); ctx.beginPath(); ctx.arc(sx, cy, rr, 0, 7); ctx.stroke(); }
    ctx.globalAlpha = dim ? .45 : 1; ctx.lineWidth = 1;
    ctx.setLineDash([2, 5]); ctx.strokeStyle = see(inks.faint, .25);
    ctx.beginPath(); ctx.moveTo(0, cy + .5); ctx.lineTo(sx - 10, cy + .5); ctx.stroke(); ctx.setLineDash([]);
  }
  // dams at the end of each lock wait, with a thread up to the gate it backed up against
  for (const s of r.segs) {
    if (s.state !== "lock_wait") continue;
    const x = xOf(s.end), xs = xOf(s.start);
    if (x < -4 || xs > W + 4) continue;
    if (x - xs < 1.5 && (S.view.t1 - S.view.t0) > 7200) continue;
    const half = hwAt(row.key, x - 2) * H2;
    // Calm, the thread to the lock shows for the stream you pin.
    if (!S.calm || pinned) {
      ctx.strokeStyle = see(inks.gold, .28); ctx.setLineDash([1, 3]);
      ctx.beginPath(); ctx.moveTo(x + .5, cy - half - 4); ctx.lineTo(x + .5, canalFoot()); ctx.stroke(); ctx.setLineDash([]);
    }
    drawDam(ctx, x, cy, half);
  }
  // tool notes when zoomed in enough to read them
  ctx.font = `500 11px ${FONT}`;
  for (const s of r.segs) {
    if (s.state !== "tool_wait" || !s.note) continue;
    const xa = xOf(s.start), xb = xOf(s.end);
    if (xb - xa < 44 || xb < 0 || xa > W) continue;
    ctx.fillStyle = inks.dim; ctx.fillText(s.note, Math.max(2, xa + 3), row.y + row.h - 5);
  }
  const minGap = (S.view.t1 - S.view.t0) > 6 * 3600 ? 8 : 4;
  drawShip(ctx, r.ship, cy, Math.max(4, hwAt(row.key, xOf(r.ship[0]?.at ?? 0)) * H2), minGap, lidOf(row), S.calm ? row.y + row.h : Infinity);
  // on a phone, the state at now sits on the river itself
  let tagLimit = W - (row.tagW ?? 0);
  const textY = row.y + (S.calm ? L.base : 12); // in a calm row's strip, on its name's own line
  if (S.phone) {
    const { state, since } = nowState(r);
    const age = S.win.end - since;
    const txt = state === "waiting_you" ? `asking you, ${dur(age)}` : state === "ended" ? `ended ${dur(age)} ago` : state === "done" ? `done ${dur(age)} ago` : `${WORD[state].toLowerCase()}, ${dur(age)}`;
    ctx.font = `600 11px ${FONT}`; ctx.textAlign = "right";
    ctx.lineWidth = 4; ctx.strokeStyle = inks.wall; ctx.lineJoin = "round";
    ctx.strokeText(txt, W - 6, row.y + 12);
    ctx.fillStyle = state === "waiting_you" ? inks.ask : state === "done" ? inks.done : inks.text;
    ctx.fillText(txt, W - 6, row.y + 12); ctx.lineWidth = 1;
    tagLimit = W - 6 - ctx.measureText(txt).width - 8;
  }
  // asks: tag each pool that waited on AJ
  ctx.font = `600 11.5px ${FONT}`; ctx.textAlign = "left";
  let lastTag = -1e9;
  const tags = [];
  for (const s of r.segs) {
    if (s.state !== "waiting_you") continue;
    const xa = xOf(s.start), xb = xOf(s.end);
    if (xb < 0 || xa > W) continue;
    if (s.end - s.start < 240 && (S.view.t1 - S.view.t0) > 3 * 3600) continue;
    // An ask older than the day's window: how long before it is not known.
    const txt = `asked you, ${s.start <= S.win.start ? "over " : ""}${dur(s.end - s.start)}`;
    const tw = ctx.measureText(txt).width;
    let x = clamp(xa, 2, W - tw - 4);
    // Beside the row's name, not under it, while that is still over the ask.
    if (S.calm && x < row.nameW + 4 && row.nameW + 4 < Math.max(xb, xa + 40)) x = row.nameW + 4;
    if (x < lastTag + 8 || x + tw > tagLimit || (S.calm && x < row.nameW)) continue;
    lastTag = x + tw;
    tags.push([x, x + tw, txt]);
    ctx.lineWidth = 4; ctx.strokeStyle = inks.wall; ctx.lineJoin = "round";
    ctx.strokeText(txt, x, textY);
    ctx.fillStyle = inks.ask;
    ctx.fillText(txt, x, textY);
    ctx.lineWidth = 1;
  }
  ctx.globalAlpha = 1;
  if (perf) window.__clockAskTags?.set(r.key, tags.map((t) => t[2]));
  // What it wrote along its top, for marks drawn after it to keep clear of.
  return { tagLimit, tags };
}
function drawLane(ctx, row) {
  const cy = midY(row), W = L.plotW;
  const hr = L.rows.find((r) => r.kind === "headless");
  const dim = S.pinned && S.pinned !== "h";
  ctx.globalAlpha = dim ? .45 : 1;
  ctx.font = `500 10.5px ${FONT}`; ctx.textAlign = "left";
  let lastDam = -1e9;
  for (const run of row.ref.runs) {
    const xa = xOf(run.span[0]), xb = xOf(run.span[1]);
    if (xb < 0 || xa > W) continue;
    // feed: where the run joins the headless river
    ctx.strokeStyle = light ? see(inks.faint, .35) : "rgba(217,198,165,.16)";
    ctx.beginPath(); ctx.moveTo(xb, cy); ctx.bezierCurveTo(xb + 10, cy, xb + 10, midY(hr), xb + 22, midY(hr)); ctx.stroke();
    for (const s of run.segs) if (s.state === "lock_wait") {
      const x = xOf(s.end);
      if (x > 0 && x < W && x - xOf(s.start) > 3 && x - lastDam > 6) { drawDam(ctx, x, cy, hwAt(row.key, x - 2) * waterH(row) / 2 * 1.1); lastDam = x; }
    }
  }
  // Each run's name and how it ended, on top of its marks, inside its own span
  // and clear of the label before it in the lane.
  let lastEnd = -1e9;
  for (const run of row.ref.runs) {
    const xa = Math.max(0, xOf(run.span[0])), xb = Math.min(W, xOf(run.span[1]));
    if (xb <= xa) continue;
    const txt = runLabel(run), tw = ctx.measureText(txt).width;
    const tx = xa + 3;
    if (tx + tw + 4 > xb || tx < lastEnd + 8) continue;
    ctx.fillStyle = see(inks.sunk, .78); roundRect(ctx, tx - 2, waterY(row) + 1, tw + 4, waterH(row) - 2, 3); ctx.fill();
    ctx.fillStyle = inks.text; ctx.fillText(txt, tx, row.y + row.h - 4);
    lastEnd = tx + tw;
  }
  ctx.globalAlpha = 1;
}
// How a run ended, from its last state before it ended: day.js draws a turn
// reported done as idle, so idle there means it finished.
const ENDED = { idle: "done", done: "done", error: "error" };
/** How a headless job ended, in words (headless.sh's results). */
const JOB_END = { success: "done", stalled: "stalled", "credit-exhausted": "credit spent", timeout: "timed out", stopped: "stopped", error_max_budget_usd: "budget spent" };
/** The headless row's API count: unknown when the day could not say. */
function apiCount(h) {
  return h.jobsRead ? `${h.famCount.api} API jobs` : "API jobs unknown";
}
/** A run's lane label: its job's name, then how it ended (or that it still runs), then its spend. */
function runLabel(run) {
  const j = run.job;
  // A job runs until its end line, though its hook lane may idle between runs.
  const live = (run.span[1] >= S.win.end - 1 && LIVE.has(run.lastState)) || j?.state === "running";
  let end = live ? (run.lastState === "error" ? "error" : "running") : ENDED[run.endState];
  if (j && !live) end = j.state === "unknown" ? "end unknown" : JOB_END[j.result] ?? (j.result ? j.result.replaceAll("_", " ") : null);
  const spend = jobSpend(j, live);
  return [run.title, end, spend].filter(Boolean).join(" \u00b7 ");
}
function drawHeadless(ctx, row) {
  const H = S.headless, cy = midY(row), W = L.plotW;
  ctx.globalAlpha = S.pinned && S.pinned !== "h" ? .45 : 1;
  drawShip(ctx, H.ship, cy, Math.max(6, waterH(row) * .3), (S.view.t1 - S.view.t0) > 6 * 3600 ? 6 : 3, lidOf(row), S.calm ? row.y + row.h : Infinity);
  // threads from the queued share of the river up to the gate, one per release
  if (!S.expanded && (!S.calm || S.pinned === "h")) {
    ctx.strokeStyle = see(inks.gold, .10);
    ctx.setLineDash([1, 3]);
    let lastX = -9;
    for (const w of S.gate.waits) {
      if (!w.owner || w.owner.kind !== "run") continue;
      const x = xOf(w.end);
      if (x < 0 || x > W || x - lastX < 3) continue;
      lastX = x;
      ctx.beginPath(); ctx.moveTo(x + .5, cy - hwAt("h", x) * waterH(row) / 2); ctx.lineTo(x + .5, canalFoot()); ctx.stroke();
    }
    ctx.setLineDash([]);
  }
  ctx.globalAlpha = 1;
}

// ---------------------------------------------------------------- header text
function header() { keepFocus(fillHeader); }
function fillHeader() {
  const now = S.win.end;
  // Who waits on you now: every ask, each session on its own (day.js),
  // longest wait first, shown on the row that holds it (its river, or the
  // headless river for a run).
  const asking = needsYou(S.fd, now).map((a) => {
    const r = S.byId.get(a.id);
    // The orchestrator's row stands for many faces: an ask there keeps the asker's own.
    const river = r?.kind === "river" && !r.orch ? r : null;
    // A run's ask shows on the headless river; one with no row yet (its first second) pins nothing.
    const rowKey = (r?.kind === "river" ? r.key : null) ?? (r?.kind === "run" ? S.headless?.key : null) ?? null;
    return { ...a, name: river?.name ?? a.name, portrait: river?.portrait ?? a.portrait, rowKey };
  });
  // Not a live region: the page's own announcer (#live) already says each ask.
  const box = $("#wc-needs");
  box.replaceChildren();
  box.classList.toggle("is-asking", asking.length > 0);
  // Calm, the strip over the streams is there only for this pool or a replay.
  root.classList.toggle("is-speaking", asking.length > 0 || replaying);
  const water = el("span", "water");
  water.setAttribute("aria-hidden", "true");
  box.append(water);
  if (asking.length) {
    const a = asking[0];
    if (a.portrait) {
      const i = el("img", "face"); i.src = a.portrait; i.alt = ""; i.width = 96; i.height = 96; box.append(i);
    }
    const say = el("div", "say");
    say.append(el("b", "who", a.name));
    say.append(el("span", "wait", `has waited ${dur(now - a.since)}`));
    if (a.title) say.append(el("span", "what", a.title));
    if (asking.length > 1) say.append(el("span", "more-ask", `and ${asking.length - 1} more asking`));
    box.append(say);
    if (!replaying && onAnswer && a.jump?.enabled) {
      const btn = el("button", "answer", "Answer"); btn.type = "button"; btn.dataset.focus = "pool";
      btn.title = `Open ${a.name}'s terminal`;
      const note = el("span", "answer-note");
      note.setAttribute("role", "status");
      btn.addEventListener("click", () => onAnswer(a.id, btn, note));
      box.append(btn, note);
    } else {
      const btn = viewButton("answer is-quiet", "Show"); btn.dataset.focus = "pool";
      btn.title = a.rowKey === "h" ? "Pin the headless river" : `Pin ${a.name}'s river`;
      btn.disabled = !a.rowKey;
      btn.addEventListener("click", () => a.rowKey && pin(a.rowKey));
      box.append(btn);
    }
  } else {
    let last = null, lastR = null;
    // By the asker's own name: the Orchestrator row stands for several faces.
    let lastName = null;
    for (const r of S.rivers) {
      for (const m of r.orch ? r.members : [null]) {
        for (const s of m ? m.segments : r.segs) {
          if (s.state !== "waiting_you" || (last && s.start <= last.start)) continue;
          last = s; lastR = r; lastName = m?.character || r.name;
        }
      }
    }
    const say = el("div", "say");
    say.append(el("b", "who", "Still water"));
    say.append(el("span", "wait", "nobody is waiting on you"));
    if (last) say.append(el("span", "what", `Last ask: ${lastName ?? lastR.name} at ${hm(last.start)}, answered in ${dur(last.end - last.start)}`));
    box.append(say);
  }

  const ls = $("#wc-losses"); ls.replaceChildren();
  const fig = (cls, b, k) => { const d = el("div", cls); d.append(el("b", null, b), el("span", "k", k)); ls.append(d); };
  const lo = S.loss;
  // The fitted strip has one line for them all: the same figures, fewer words.
  const short = (root.clientWidth || innerWidth) >= 700;
  const agents = `${lo.lock.who} ${lo.lock.who === 1 ? "agent" : "agents"}`, asks = `${lo.you.n} ${lo.you.n === 1 ? "ask" : "asks"}`;
  fig("lock", dur(lo.lock.t), short ? `queued for the lock, ${agents}` : `queued for the heavy lock, across ${agents}`);
  fig("tool", dur(lo.tool.t), "in long tool calls");
  fig("you", dur(lo.you.t), short ? `waiting on you, ${asks}` : `waiting on your answer, ${asks}`);

  const n = shipped(S.fd, S.win.start, now);
  const sh = $("#wc-shipped"); sh.replaceChildren();
  const tally = (v, one, many, mark) => {
    const d = el("div");
    d.insertAdjacentHTML("afterbegin", mark);
    d.append(el("b", null, String(v)), el("span", "k", v === 1 ? one : many));
    sh.append(d);
  };
  tally(n.commit, "commit", "commits", MARK.commit);
  tally(n.pr_open, short ? "PR" : "PR opened", short ? "PRs" : "PRs opened", MARK.pr_open);
  tally(n.pr_merge, "merged", "merged", MARK.pr_merge);
  tally(n.ci_red, "CI red", "CI red", MARK.ci_red);

  const rp = $("#wc-replay");
  rp.hidden = !replaying;
  rp.replaceChildren(); // emptied when hidden too: a hidden button cannot take focus back
  if (replaying) {
    rp.replaceChildren(el("span", null, "Replaying "), el("b", null, hm(now)));
    const back = viewButton(null, "Return to now"); back.dataset.focus = "replay"; back.dataset.focusNext = "plot";
    back.addEventListener("click", () => onReplay(null));
    rp.append(back);
  }
  $("#wc-span-label").textContent = spanLabel(S.win, replaying, TZ);

  // Gone still (day.js): quiet an hour or more, done, idle or ended (the card
  // would say "done 8 h"), one line per river, by the session that is its now.
  const still = [];
  for (const g of goneStill(S.fd, now)) {
    const r = S.byId.get(g.id);
    if (r?.kind !== "river" || r.current !== g.id || still.some((x) => x.r === r)) continue;
    still.push({ r, st: { state: g.state, since: g.since } });
  }
  $("#wc-no-rivers").hidden = S.rivers.length > 0;
  const gs = $("#wc-still"); gs.replaceChildren();
  gs.hidden = !still.length;
  if (still.length) {
    gs.append(el("h3", null, "Gone still"));
    const ul = el("ul");
    for (const { r, st } of still) {
      const li = el("li");
      li.style.setProperty("--acc", bothTones(r.accent));
      const word = { idle: "idle", done: "done", ended: "ended" }[st.state];
      li.append(el("b", null, r.name), document.createTextNode(` ${word} at ${hm(st.since)}, still for ${dur(now - st.since)}`));
      ul.append(li);
    }
    gs.append(ul);
  }
}

// The frame probe's sample, and its summary once PROBE_FRAMES are in.
function sample(ts, work) {
  if (probe.last) { probe.gaps.push(ts - probe.last); probe.work.push(work); }
  probe.last = ts;
  if (probe.gaps.length < PROBE_FRAMES) return;
  const q = (a, p) => { const s = [...a].sort((x, y) => x - y); return s[Math.min(s.length - 1, Math.floor(p * s.length))]; };
  const r1 = (v) => Math.round(v * 10) / 10;
  const due = S.calm ? FLOW_MS : 1000 / 60; // the calm water's own pace, else a 60 Hz screen's
  const out = {
    frames: probe.gaps.length,
    gl: Boolean(gl),
    p50: r1(q(probe.gaps, 0.5)), p95: r1(q(probe.gaps, 0.95)), p99: r1(q(probe.gaps, 0.99)), max: r1(Math.max(...probe.gaps)),
    over: probe.gaps.filter((g) => g > due * 1.5).length,
    work50: r1(q(probe.work, 0.5)), work95: r1(q(probe.work, 0.95)), workMax: r1(Math.max(...probe.work)),
  };
  probe = null;
  root.dataset.frames = JSON.stringify(out);
  if (out.p95 > due * 1.2 || out.work95 > 8) log.warn("clock: frames over budget", out);
  else log.debug("clock: frames", out);
}

// ---------------------------------------------------------------- pin + detail
function pin(key) {
  S.pinned = key;
  for (const b of root.querySelectorAll(".src[data-key]")) b.setAttribute("aria-pressed", String(b.dataset.key === key));
  // Fitted, the detail's height comes out of the rows.
  glideTo(() => { detail(); if (root.classList.contains("is-fit")) layout(); });
  S.dirtyOv = true; kick();
}
function detail() { keepFocus(fillDetail); }
function fillDetail() {
  const box = $("#wc-detail");
  box.replaceChildren();
  if (!S.pinned) { box.hidden = true; return; }
  const r = S.pinned === "h" ? S.headless : S.rivers.find((x) => x.key === S.pinned);
  if (!r) { box.hidden = true; return; }
  box.hidden = false;
  box.style.setProperty("--acc", bothTones(r.accent));
  if (r.portrait) { const i = el("img"); i.src = r.portrait; i.alt = ""; box.append(i); } else box.append(el("span"));
  const mid = el("div");
  const segs = r.kind === "headless" ? r.runs.flatMap((x) => x.segs) : r.segs;
  const tot = {};
  for (const s of segs) tot[s.state] = (tot[s.state] || 0) + (s.end - s.start);
  const liveT = Object.entries(tot).filter(([k]) => LIVE.has(k) || k === "done").reduce((a, [, v]) => a + v, 0) || 1;
  mid.append(el("h2", null, r.kind === "headless" ? `Headless runs, ${r.runs.length} today` : r.name));
  mid.append(el("div", "meta", r.kind === "headless"
    ? `${apiCount(r)}${r.apiUsd !== null ? ` (${r.apiUsd})` : ""}, ${r.famCount.agy} agy runs, ${r.famCount.copilot} Copilot runs; up to ${r.maxN} at once`
    : [r.title, r.repo, r.branch, [r.engine, r.account].filter(Boolean).join(", ")].filter(Boolean).join("  /  ")));
  if (S.calm && r.kind !== "headless") {
    const { state, since } = nowState(r);
    mid.append(el("div", "nowline", `${WORD[state]} ${ageWords(state, S.win.end - since)}`));
  }
  const bar = el("div", "spent");
  const keys = el("div", "keys");
  for (const k of ["working", "tool_wait", "lock_wait", "waiting_you", "error", "idle", "done"]) {
    if (!tot[k]) continue;
    const i = el("i"); i.style.width = (tot[k] / liveT * 100) + "%"; i.style.background = STATE_COLOR[k]; i.title = `${WORD[k]}: ${dur(tot[k])}`;
    bar.append(i);
    const kv = el("span"); kv.append(el("b", null, dur(tot[k])), document.createTextNode(" " + WORD[k].toLowerCase())); keys.append(kv);
  }
  mid.append(bar, keys);
  const ship = el("div", "ship");
  const ev = r.kind === "headless" ? r.runs.flatMap((x) => x.events) : r.events;
  const n = (k) => ev.filter((e) => e.kind === k).length;
  for (const [k, one, many] of [["commit", "commit", "commits"], ["push", "push", "pushes"], ["pr_open", "PR opened", "PRs opened"], ["pr_merge", "PR merged", "PRs merged"], ["ci_red", "CI red", "CI red"], ["review", "review", "reviews"]]) {
    const v = n(k); if (!v) continue;
    const s = el("span"); s.append(el("b", null, String(v)), document.createTextNode(" " + (v === 1 ? one : many))); ship.append(s);
  }
  if (r.coarse || r.kind === "headless") ship.append(el("span", null, r.kind === "headless" ? "API jobs show their start, lock waits and end; agy and Copilot runs only start and end" : "Only start and end are known for this engine"));
  mid.append(ship);
  const x = viewButton("x", "✕"); x.title = "Unpin"; x.setAttribute("aria-label", "Unpin"); x.dataset.focus = "unpin";
  x.dataset.focusNext = "src:" + S.pinned;
  x.addEventListener("click", () => pin(null));
  box.append(mid, x);
}

// ---------------------------------------------------------------- hover
const tip = $("#wc-tip"), cross = $("#wc-cross");
/** The row drawn at stage height `y`: a band row only below the pinned rows. */
function rowAt(y) {
  return L.rows.find((r) => { const top = vy(r); return y >= top && y < top + r.h && (r.pin || y >= L.pinH); });
}
function segAt(segs, t) { for (const s of segs) if (t >= s.start && t < s.end) return s; return null; }
function hover(x, y) {
  if (x == null) { leaveCard(); cross.hidden = true; return; }
  const t = tOf(x);
  cross.hidden = false; cross.style.left = x + "px"; // inside the plot, as x is; the tooltip is outside it
  cross.querySelector("span").textContent = hm(t);
  const row = rowAt(y);
  if (S.calm) { openCard(row, t, x, "pointer"); return; }
  if (!tell(row, t)) { tip.hidden = true; return; }
  tip.hidden = false;
  const tw = tip.offsetWidth, th = tip.offsetHeight;
  let lx = L.labelW + x + 16; if (lx + tw > L.W - 8) lx = L.labelW + x - tw - 16;
  let ly = y + 14; if (ly + th > L.VH) ly = Math.max(0, y - th - 10);
  tip.style.left = Math.max(4, lx) + "px"; tip.style.top = ly + "px";
}

// A calm row's card: what its session is on, its state and for how long, and
// under the pointer the moment there. It opens on hover and on keyboard focus
// and keeps to WCAG 2.2's 1.4.13: Escape shuts it with the pointer and the
// focus where they are, the pointer can move onto it (it touches its row and
// stands still while the pointer is near), and it stays until either leaves.
let card = null; // { key, x, by } while one is open; x is where it was hung, in the plot
let shutKey = null; // the row whose card Escape shut under the pointer: it stays shut until the pointer is elsewhere
let shutFocus = null; // the same for the row the keyboard is on: until the focus moves
const CARD_REACH = 130; // px along the row before the card follows
const LABEL_X = -12; // hung from the faces, a card starts under the name
function openCard(row, t, x, by) {
  if (row?.key !== shutKey) shutKey = null;
  // From its face, a pinned stream opens none: all of it and more stands under the rows.
  const none = !row?.key || (!shutKey && !tell(row, t));
  if (none && by === "pointer") { leaveCard(); return; }
  if (none || shutKey || (by !== "pointer" && S.pinned === row.key)) { tip.hidden = true; hang(null); return; }
  if (card?.key !== row.key || Math.abs(x - card.x) > CARD_REACH) hang({ key: row.key, x, by });
  placeCard(row);
}
/** The open card under `row` where it stands now, or over it at the foot; out of sight while the row has scrolled away. */
function placeCard(row) {
  const top = vy(row);
  tip.hidden = !row.pin && (top + row.h <= L.pinH || top >= L.VH);
  if (tip.hidden) return;
  const tw = tip.offsetWidth, th = tip.offsetHeight;
  let lx = L.labelW + card.x + 18; if (lx + tw > L.W - 8) lx = L.labelW + card.x - tw - 18;
  const under = top + row.h;
  tip.style.left = Math.max(4, lx) + "px";
  tip.style.top = (under + th <= L.VH ? under : Math.max(0, top - th)) + "px";
}
/** The open card goes with its row as the row glides or scrolls. */
function followCard() {
  const row = card && L.rows.find((r) => r.key === card.key);
  if (row) placeCard(row);
}
function shutCard() { tip.hidden = true; hang(null); shutKey = null; }
/** The key of the row whose face the keyboard is on, else null. */
function focusedRow() {
  const a = document.activeElement?.closest("#water-clock .src");
  return a?.matches(":focus-visible") ? a.dataset.focus?.slice("src:".length) ?? null : null;
}
/** The pointer has left: back to the card of the stream the keyboard is on, else none. */
function leaveCard() {
  const key = S.calm ? focusedRow() : null;
  const row = key && key !== shutFocus && L.rows.find((r) => r.key === key);
  shutKey = null;
  if (row) openCard(row, S.win.end, LABEL_X, "focus");
  else shutCard();
}
/** Make `next` the open card, or none; the lock's brings its flood with it. */
function hang(next) {
  const flood = (c) => S.calm && c?.key === "g";
  const turns = flood(card) !== flood(next);
  card = next;
  if (turns) { S.dirtyOv = true; kick(); }
}
/** The open card again after the rows were rebuilt under it: its row's new words and place, or gone with its row. */
function refreshCard() {
  if (!card || S.hover) { if (S.hover && S.calm && card) hover(S.hover.x, S.hover.y); return; }
  const row = L.rows.find((r) => r.key === card.key);
  if (!row || (card.by === "focus" && document.activeElement?.closest(".src")?.dataset.focus !== "src:" + card.key)) shutCard();
  else openCard(row, S.win.end, card.x, card.by);
}
/** Open `row`'s card from its face, `s`. */
function wireCard(s, row) {
  s.addEventListener("pointerenter", (e) => { if (e.pointerType !== "touch") openCard(row, S.win.end, LABEL_X, "label"); });
  s.addEventListener("pointerleave", (e) => { if (!tip.contains(e.relatedTarget) && !plot.contains(e.relatedTarget)) leaveCard(); });
  s.addEventListener("focus", () => { if (!rebuilding && s.matches(":focus-visible")) { shutKey = shutFocus = null; openCard(row, S.win.end, LABEL_X, "focus"); } });
  s.addEventListener("blur", () => { if (rebuilding) return; shutFocus = null; if (card?.by === "focus") shutCard(); });
}
// A face rebuilt or moved from under the pointer never says it was left.
document.addEventListener("pointermove", (e) => {
  if (card?.by === "label" && !e.target.closest?.("#water-clock .src, #wc-tip, #wc-plot")) leaveCard();
}, { passive: true });
tip.addEventListener("pointerleave", (e) => {
  if (!S.calm || plot.contains(e.relatedTarget)) return;
  S.hover = null;
  cross.hidden = true;
  leaveCard();
});

/** Fill the card with what `row` was at `t`, and in the calm view what it is now; false for a row with nothing to say. */
function tell(row, t) {
  tip.replaceChildren();
  const now = S.win.end;
  if (row?.kind === "river") {
    const r = row.ref, s = segAt(r.segs, Math.min(t, now - 1e-3));
    tip.append(el("h4", null, S.calm && r.orch ? r.holder : r.name));
    if (S.calm) {
      const { state, since, seg } = nowState(r);
      const task = r.orch ? r.members.find((m) => m.id === r.current)?.title : r.title;
      if (r.orch) tip.append(el("div", null, "The orchestrator"));
      if (task) tip.append(el("div", "on", task));
      tip.append(el("div", "st " + stateClass(state), `${WORD[state]} ${ageWords(state, now - since)}`));
      if (s === seg) {
        if (s.note && state !== "ended") tip.append(el("div", null, s.note));
        addEvents(r.events, t);
        return true;
      }
      tip.append(el("div", "then", `At ${hm(t)}`));
    }
    if (r.orch) {
      const h = holderAt(r, t);
      tip.append(el("div", "st", h ? `Held by ${h.name}` : "Nobody held it"));
      const near = r.handovers.find((ho) => Math.abs(xOf(ho.at) - xOf(t)) < 10);
      if (near) tip.append(el("div", null, `Handed over at ${hm(near.at)}: ${near.from} to ${near.to}`));
    }
    if (s) {
      tip.append(el("div", "st " + stateClass(s.state), WORD[s.state]));
      tip.append(el("div", null, `${hm(s.start)} to ${hm(s.end)}, ${dur(s.end - s.start)}`));
      if (s.note && s.state !== "ended") tip.append(el("div", null, s.note));
      if (s.state === "waiting_you") tip.append(el("div", null, "The turn ended on a question."));
      if (s.source === "coarse") tip.append(el("div", null, "Only start and end are known; idle time inside is not measured."));
    } else tip.append(el("div", null, "Not started yet"));
    addEvents(r.events, t);
    return true;
  }
  if (row?.kind === "lane") {
    const run = row.ref.runs.find((u) => t >= u.span[0] - 30 && t <= u.span[1] + 30);
    if (!run) return false;
    tip.append(el("h4", null, run.title || run.name));
    const s = segAt(run.segs, t);
    if (s) { tip.append(el("div", "st", WORD[s.state])); tip.append(el("div", null, `${hm(s.start)} to ${hm(s.end)}, ${dur(s.end - s.start)}`)); }
    tip.append(el("div", null, `${run.name}, ${run.repo || "no repo"}; ran ${hm(run.span[0])} to ${hm(run.span[1])}`));
    const live = run.span[1] >= now - 1 && LIVE.has(run.lastState);
    if (run.job) tip.append(el("div", null, `Spend: ${jobSpend(run.job, live) ?? "unknown"}`));
    addEvents(run.events, t);
    return true;
  }
  if (row?.kind === "headless") {
    const live = S.headless.runs.map((u) => [u, segAt(u.segs, Math.min(t, now - 1e-3))]).filter(([, s]) => s && LIVE.has(s.state));
    tip.append(el("h4", null, live.length ? `${live.length} headless ${live.length === 1 ? "run" : "runs"}` : "No headless runs"));
    const by = {};
    for (const [, s] of live) by[s.state] = (by[s.state] || 0) + 1;
    const parts = Object.entries(by).map(([k, v]) => `${v} ${WORD[k].toLowerCase()}`);
    if (parts.length) tip.append(el("div", "st", parts.join(", ")));
    const ul = el("ul");
    for (const [u, s] of live.slice(0, 7)) ul.append(el("li", null, `${u.title}: ${WORD[s.state].toLowerCase()}`));
    if (live.length > 7) ul.append(el("li", null, `and ${live.length - 7} more`));
    tip.append(ul);
    if (S.calm) {
      const fc = S.headless.famCount;
      tip.append(el("div", "then", `Today: ${apiCount(S.headless)}, ${fc.agy} agy, ${fc.copilot} Copilot`));
    }
    return true;
  }
  if (row?.kind === "gate") {
    const g = S.gate;
    const { holding, queued } = lockAt(g, t);
    const by = (h) => (h.owner ? (h.owner.kind === "run" ? h.owner.title : h.owner.name) : "an agent");
    const span = (h) => `${hm(h.start)} to ${h.open ? "now" : hm(h.end)}`;
    tip.append(el("h4", null, "Heavy test lock"));
    if (holding.length > 1) {
      tip.append(el("div", "st", `Held by ${holding.length} runs`));
      const ul = el("ul");
      for (const h of holding) ul.append(el("li", null, `${by(h)}, ${span(h)}`));
      tip.append(ul);
    } else if (holding.length) {
      tip.append(el("div", "st", `Held by ${by(holding[0])}`), el("div", null, span(holding[0])));
    } else tip.append(el("div", "st", g.known ? "No run logged" : "No run logged yet: one shows once it ends"));
    tip.append(el("div", null, queued ? `${queued} queued${g.known ? "" : " or running"}` : "Nobody queued"));
    if (S.calm && g.peakAt) tip.append(el("div", null, `Busiest at ${hm(g.peakAt)}: ${g.maxD} queued`));
    if (S.calm) tip.append(el("div", null, "Heavy runs share a few slots. Each line in the flood is one run queued."));
    tip.append(el("div", null, "Runs by agy and Copilot show without a name; a plain flock is not logged."));
    return true;
  }
  return false;
}
const stateClass = (state) => ({ waiting_you: "needs", error: "err", done: "done" })[state] ?? "";
function addEvents(events, t) {
  const near = events.filter((e) => SHIPPED.has(e.kind) && Math.abs(xOf(e.at) - xOf(t)) < 8);
  if (!near.length) return;
  const ul = el("ul");
  const name = { commit: "Commit", push: "Push", pr_open: "PR opened", pr_merge: "PR merged", ci_red: "CI red" };
  for (const e of near.slice(0, 5)) ul.append(el("li", null, `${name[e.kind]} ${hm(e.at)}${e.label && !/repo$/.test(e.label) ? ", " + e.label : ""}`));
  tip.append(ul);
}

// ---------------------------------------------------------------- view + input
function setView(t0, t1, keepRange) {
  const W0 = S.win.start, W1 = S.win.end, full = W1 - W0;
  let span = clamp(t1 - t0, 120, full * 1.12);
  const c = (t0 + t1) / 2;
  t0 = c - span / 2; t1 = c + span / 2;
  const lo = W0 - full * .06, hi = W1 + full * .06;
  if (t0 < lo) { t0 = lo; t1 = lo + span; }
  if (t1 > hi) { t1 = hi; t0 = hi - span; }
  S.view = { t0, t1 };
  if (perf) window.__clockView = S.view;
  if (!keepRange) markRange(null);
  S.dirtyTex = S.dirtyOv = true; kick();
}
function zoomAt(f, x) {
  const t = tOf(x), { t0, t1 } = S.view;
  setView(t - (t - t0) * f, t + (t1 - t) * f);
}
const rangeBtns = root.querySelectorAll(".ranges button"); // held from the start: calm, they sit in the page's bar
function markRange(r) {
  S.range = r;
  for (const b of rangeBtns) b.setAttribute("aria-pressed", String(b.dataset.range === r));
}
function range(r) {
  const e = S.win.end;
  if (r === "day") setView(S.win.start, e, true);
  else if (r === "recent") setView(e - 7200, e, true);
  else if (r === "rush" && S.gate.rush) { const [a, b] = S.gate.rush, p = (b - a) * .12; setView(a - p, b + p, true); }
  markRange(r);
}
for (const b of rangeBtns) b.addEventListener("click", () => range(b.dataset.range));

// Cooperative gestures (gesture.js): a plain wheel scrolls the page, so the
// clock never zooms by surprise; Ctrl+wheel and a touchpad pinch zoom.
plot.addEventListener("wheel", (e) => {
  const intent = wheelIntent(e);
  if (intent === "scroll") {
    zoomHint(e.offsetY);
    // The plot lies over the band's scroller, not in it: a plain wheel scrolls
    // the band while it can move that way, then the page as before.
    const dy = wheelPixels(e.deltaY, e.deltaMode), top = scroller.scrollTop;
    const room = scroller.scrollHeight - scroller.clientHeight;
    if (room > 0 && ((dy > 0 && top < room) || (dy < 0 && top > 0))) {
      e.preventDefault();
      scroller.scrollTop = clamp(top + dy, 0, room);
    }
    return;
  }
  e.preventDefault();
  if (intent === "zoom") { zoomAt(zoomFactor(e.deltaY, e.deltaMode), e.offsetX); return; }
  const d = wheelPixels(e.shiftKey ? e.deltaY || e.deltaX : e.deltaX, e.deltaMode);
  const k = (S.view.t1 - S.view.t0) / L.plotW;
  setView(S.view.t0 + d * k, S.view.t1 + d * k);
}, { passive: false });

// "Ctrl + scroll to zoom", the first time a plain wheel crosses the clock in
// this session: a passing note, never a modal, and still under reduced motion.
const HINT_KEY = "klepsydra.clockZoomHint";
const HINT_MS = 2200;
const zhint = $("#wc-zoomhint");
let hinted = false;
try { hinted = sessionStorage.getItem(HINT_KEY) === "1"; } catch { /* storage blocked: once per page */ }
function zoomHint(y) {
  if (hinted || !zhint) return;
  hinted = true;
  try { sessionStorage.setItem(HINT_KEY, "1"); } catch { /* once per page */ }
  zhint.style.left = L.labelW + L.plotW / 2 + "px";
  zhint.style.top = clamp(y, 24, Math.max(24, L.VH - 24)) + "px";
  zhint.hidden = false;
  requestAnimationFrame(() => zhint.classList.add("is-on"));
  setTimeout(() => {
    zhint.classList.remove("is-on");
    setTimeout(() => { zhint.hidden = true; }, reduceMQ.matches ? 0 : 300);
  }, HINT_MS);
}

const pointers = new Map();
let drag = null;
plot.addEventListener("pointerdown", (e) => {
  plot.setPointerCapture(e.pointerId);
  pointers.set(e.pointerId, { x: e.offsetX, y: e.offsetY });
  if (pointers.size === 1) drag = { x: e.offsetX, y: e.offsetY, t0: S.view.t0, t1: S.view.t1, moved: 0 };
  else if (pointers.size === 2) {
    const [a, b] = [...pointers.values()];
    drag = { pinch: Math.abs(a.x - b.x) || 1, mid: (a.x + b.x) / 2, t0: S.view.t0, t1: S.view.t1, moved: 99 };
  }
});
plot.addEventListener("pointermove", (e) => {
  if (pointers.has(e.pointerId)) pointers.set(e.pointerId, { x: e.offsetX, y: e.offsetY });
  if (drag && pointers.size >= 2 && drag.pinch) {
    const [a, b] = [...pointers.values()];
    const f = drag.pinch / (Math.abs(a.x - b.x) || 1);
    const t = drag.t0 + drag.mid / L.plotW * (drag.t1 - drag.t0);
    setView(t - (t - drag.t0) * f, t + (drag.t1 - t) * f);
    return;
  }
  if (drag && pointers.size === 1 && !drag.pinch) {
    const dx = e.offsetX - drag.x;
    drag.moved = Math.max(drag.moved, Math.abs(dx), Math.abs(e.offsetY - drag.y));
    if (drag.moved > 3) {
      plot.classList.add("is-dragging");
      const k = (drag.t1 - drag.t0) / L.plotW;
      setView(drag.t0 - dx * k, drag.t1 - dx * k);
    }
  }
  S.hover = { x: e.offsetX, y: e.offsetY };
  hover(e.offsetX, e.offsetY);
});
const endPointer = (e) => {
  pointers.delete(e.pointerId);
  if (drag && !drag.pinch && drag.moved <= 3 && e.type === "pointerup") {
    const row = rowAt(e.offsetY);
    if (row?.kind === "axis") onReplay(Math.round(clamp(tOf(e.offsetX), S.win.start, S.win.end)));
    else {
      const key = row && (row.kind === "river" ? row.key : row.kind === "headless" || row.kind === "lane" ? "h" : null);
      pin(key && key !== S.pinned ? key : null);
    }
  }
  if (!pointers.size) { drag = null; plot.classList.remove("is-dragging"); }
};
plot.addEventListener("pointerup", endPointer);
plot.addEventListener("pointercancel", endPointer);
plot.addEventListener("pointerleave", (e) => {
  if (S.calm && tip.contains(e.relatedTarget)) return; // onto the card: it stays
  S.hover = null;
  hover(null);
});

const held = new Set();
const typing = (e) => e.target instanceof Element && e.target.closest("input, textarea, select, [contenteditable]");
// Capture, so W A S D pan and zoom here before the wall reads A as its Agents key.
document.addEventListener("keydown", (e) => {
  // The same open overlays the rooms' keys yield to.
  if (root.hidden || e.metaKey || e.ctrlKey || e.altKey || typing(e) || document.querySelector(OVERLAYS)) return;
  const k = e.key.toLowerCase();
  if ("wasd".includes(k) && k.length === 1) { held.add(k); kick(); e.preventDefault(); }
  else if (k === "escape" && card) { shutKey = card.key; shutFocus = focusedRow(); hang(null); tip.hidden = true; e.preventDefault(); }
  else if (k === "escape" && S.pinned) { pin(null); e.preventDefault(); }
  else if (k === "0" || k === "home") { range("day"); e.preventDefault(); }
}, true);
document.addEventListener("keyup", (e) => held.delete(e.key.toLowerCase()));
addEventListener("blur", () => held.clear());
function keys(dt) {
  if (!held.size) return;
  const x = S.hover ? S.hover.x : L.plotW / 2;
  if (held.has("w")) zoomAt(Math.exp(-2.4 * dt), x);
  if (held.has("s")) zoomAt(Math.exp(2.4 * dt), x);
  const span = S.view.t1 - S.view.t0;
  if (held.has("a")) setView(S.view.t0 - span * 1.1 * dt, S.view.t1 - span * 1.1 * dt);
  if (held.has("d")) setView(S.view.t0 + span * 1.1 * dt, S.view.t1 + span * 1.1 * dt);
}

// ---------------------------------------------------------------- the one loop
let raf = 0, lastT = 0, clock = 7.3;
function kick() { if (!raf && !resting() && !root.hidden && S.win) raf = requestAnimationFrame(frame); }
const perf = new URLSearchParams(location.search).has("perf") ? (window.__frames = []) : null;
// The frame probe: frame intervals and work per frame over the first PROBE_FRAMES after each opening.
const PROBE_FRAMES = 600;
let probe = null;
// The calm streams fill the window, so their water flows at up to 30 frames a second, where a screen asks for 60 to 165:
// shading that many pixels is what the view costs (#700). A move (a pan, a glide, a new hour) draws every frame.
const FLOW_MS = 1000 / 30;
let drewAt = 0;
function frame(ts) {
  raf = 0;
  const moving = !reduceMQ.matches;
  // A little early is on time: a 60 Hz screen then draws every second frame, not every third.
  const flowing = S.calm && moving && !S.dirtyTex && !S.dirtyOv && !glide && !held.size;
  if (!flowing || ts - drewAt >= FLOW_MS - 4) draw(ts, moving);
  // A kick() during this frame (a held key moves the view) already asked for
  // the next one: never a second loop, and none once Today or the page hides.
  if ((moving || held.size) && !root.hidden && !resting()) {
    if (!raf) raf = requestAnimationFrame(frame);
  } else lastT = 0;
}
function draw(ts, moving) {
  drewAt = ts;
  const tw = performance.now();
  const t0 = perf ? performance.now() : 0;
  const dt = lastT ? Math.min(.05, (ts - lastT) / 1000) : 0;
  lastT = ts;
  keys(dt);
  if (S.dirtyTex) { buildTextures(); uploadTextures(); S.dirtyTex = false; S.dirtyOv = true; }
  if (glide) glideStep(ts);
  if (S.dirtyOv) drawOverlay();
  if (moving) clock += dt;
  renderGL(clock);
  if (perf) { const js = performance.now() - t0; if (gl) gl.finish(); perf.push([js, performance.now() - t0]); }
  if (probe) sample(ts, performance.now() - tw);
}
const rest = () => { if (resting()) { cancelAnimationFrame(raf); raf = 0; lastT = 0; } else kick(); };
document.addEventListener("visibilitychange", rest);
document.addEventListener("restchange", rest);
reduceMQ.addEventListener("change", kick);
// Today's controls are taller under touchMQ: a pointer or width change across it lays the rows out again.
touchMQ.addEventListener("change", () => { if (S.win && !root.hidden) { layout(); kick(); } });
let rz = 0;
const relayout = () => { if (!S.win || root.hidden) return; cancelAnimationFrame(rz); rz = requestAnimationFrame((ts) => {
  layout();
  if (!resting()) draw(ts, !reduceMQ.matches); // in this same frame: a canvas just resized is empty, and would blink while the window is dragged
  kick();
}); };
addEventListener("resize", relayout);
// A panel docked beside the streams (Ledger, Needs you) narrows them with no resize of the window.
let sawW = 0;
new ResizeObserver(([e]) => {
  const w = Math.round(e.contentRect.width);
  if (w && w !== sawW) { sawW = w; relayout(); }
}).observe(root);


/** Draw `fd` (day.js fleetDay, or at() for a replay), keeping the viewer's zoom, pin and fold. */
function update(fd, opts = {}) {
  replaying = Boolean(opts.replaying);
  const prev = started ? { view: { ...S.view }, range: S.range, pinned: S.pinned } : null;
  const first = !started;
  if (first) redraw(fd, prev);
  else glideTo(() => redraw(fd, prev));
  S.dirtyTex = S.dirtyOv = true;
  kick();
}
function redraw(fd, prev) {
  build(fd);
  header();
  for (const b of rangeBtns) if (b.dataset.range === "rush") b.hidden = !S.gate.rush;
  if (!started) {
    started = true;
    initGL();
    layout();
    range("day");
  } else {
    layout();
    if (prev.range && (prev.range !== "rush" || S.gate.rush)) range(prev.range);
    else setView(prev.view.t0, prev.view.t1, true);
    const keys = new Set(S.rows.map((r) => r.key));
    if (prev.pinned && !keys.has(prev.pinned)) pin(null);
    else if (prev.pinned) {
      detail();
      // Fitted, a refilled detail of another height changes the rows' room.
      if (root.classList.contains("is-fit")) layout();
    }
  }
}

/** Open the clock: lay it out for the space it has now, and time its first frames. */
function show() {
  root.hidden = false;
  // Armed on every opening, even before the first day arrives: its first
  // frames are timed when they come.
  probe = { gaps: [], work: [], last: 0 };
  // The page's bar takes its calm shape with the room, before the day has arrived.
  if (!S.win) { frameIn(); return; }
  layout();
  kick();
}

function hide() {
  root.hidden = true;
  document.body.classList.remove("streams-calm");
  if (controls) controls.hidden = true;
  glide = null;
  S.hover = null;
  shutCard();
  cross.hidden = true;
  cancelAnimationFrame(raf);
  raf = 0;
  lastT = 0;
  held.clear();
  probe = null;
}

/** The saved density changed: size the streams for it, each one gliding there. */
function resize() {
  if (!S.win || root.hidden || !S.calm) return;
  glideTo(layout);
  kick();
}

return { update, show, hide, repaint, resize, get shown() { return !root.hidden; }, get density() { return S.density; } };
}
