// The water clock: the fleet's last 24 hours, one river per agent,
// flowing left to right into now, with the heavy lock as a sluice across the
// top and a pool that turns amber while someone waits on you. Ported from the
// Streams mockup (docs/mockups/2026-12-01-water-clock/streams); fed a fleet
// day by day.js. One rAF loop, only while the clock shows, the page is
// visible and motion is allowed; reduced motion gets one still frame.
import { focusLost, OVERLAYS } from "./dom.js";
import { keyFor, keyRow, typingIn } from "./keys.js";
import { setTip } from "./tips.js";
import { resting } from "./rest.js";
import { axisLabels, axisSize, busyTimes, CANAL, crestOf, edgeTag, emptyParts, endWord, GAP_H, gateSize, holdCrest, LEAST_WORDS, lineSeat, liveRow, liveScale, mostOf, SIZES, shareRoom, streamsDensity } from "./calm.js";
import { HARNESS_NAME } from "./chips.js";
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
 * It is calm (#1016): the streams take the window, `controls` holds the range
 * and Details, `onDensity` hears that the streams changed size, and `density()` says the streams' saved density, which sizes the
 * rows (calm.js). In the app `controls` sits in the page's bar and the rows
 * share the window. The phone wall has it over the streams, scrolls the page
 * where they need more, and says on a tap what a pointer's card does.
 * `bar` is the page's bar over them: `slim(on)` makes it Compact's or not, `spared()` is what that saves of its height,
 * and `hold`, `from`, `step` and `moving` take it along on a glide (barglide.js).
 * `keyTaken(e)` says a key press belongs to a panel open beside the clock, and
 * `onEscape` hears that what Escape does here changed (`escapeHeld`).
 */
export function createClock({ root, log, controls, onAnswer = null, onReplay = () => {}, density = () => "auto", onDensity = () => {}, bar = null, keyTaken = () => false, onEscape = () => {} }) {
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
// The phone wall draws the Timeline's controls TOUCH px tall under this query (wall.css has the
// same one): the rows make room for them exactly where they are drawn that tall.
const touchMQ = matchMedia("(max-width: 600px), (pointer: coarse)");
const TOUCH = 44;
const served = document.documentElement.classList.contains("served"); // scheme.js marks it before the first paint
/** The least a row that takes a tap may be. */
const leastRow = () => (served && touchMQ.matches ? TOUCH : 0);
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
  pinned: null, tapped: null, hover: null, expanded: false, density: "comfortable", scroll: 0,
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
  for (const r of S.rivers) r.busy = busyTimes(r.segs, r.ship);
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
  const runShips = runs.flatMap((r) => r.ship).sort((a, b) => a.at - b.at);
  S.headless = {
    key: "h", kind: "headless", name: "Headless runs", runs, lanes, maxN, famCount,
    // Unread, the API jobs are unknown, never none (klepsydra#894).
    jobsRead: d.jobsRead !== false, apiUsd: spendTotal(runs.map((r) => r.job)),
    accent: HEADLESS_ACC, ship: runShips, busy: busyTimes(runs.flatMap((r) => r.segs), runShips),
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
const NAME_W = 110; // px a row's name keeps from its own tag
const FOLD_W = 100; // px "Fold runs" takes at the start of the headless row
const LEAST_BAND = 80; // px of streams that show under the pinned rows, however low the window
/** Where `row` is drawn now: band rows move with the band's scroll. */
function vy(row) { return row.pin ? row.y : row.y - S.scroll; }
/** The height the rows may share: the window under the stage, less what sits under it. On the phone wall that is only
    what is fixed there: Details and the rest follow below the fold. */
function roomFor() {
  const top = stage.getBoundingClientRect().top + scrollY;
  const after = served ? 0 : root.getBoundingClientRect().bottom - stage.getBoundingClientRect().bottom;
  // Under the clock: its own margin and each ancestor's bottom padding, border and margin.
  let tail = 0;
  for (let e = root; e && e !== document.documentElement; e = e.parentElement) {
    const cs = getComputedStyle(e);
    tail += parseFloat(cs.marginBottom) || 0;
    if (e !== root) tail += (parseFloat(cs.paddingBottom) || 0) + (parseFloat(cs.borderBottomWidth) || 0);
  }
  // The root's own height: on a phone it holds still while the browser's address bar slides away.
  return Math.floor(document.documentElement.clientHeight - top - after - tail);
}
// The app's range and Details are in the page's bar already; the phone wall's
// stand over its streams, and the first visit's line waits under them.
if (served) {
  stage.before(controls);
  stage.after($("#wc-newcomer"));
}
/** The page around the streams, for a room that shows or just went; the width they have. */
function frameIn() {
  const cs = getComputedStyle(root);
  document.body.classList.toggle("streams-calm", !served && !root.hidden);
  controls.hidden = root.hidden;
  showLegend();
  // A control the bar puts away hands the keyboard to the view.
  const at = document.activeElement;
  if (!root.hidden && at !== document.body && at?.closest(".bar, #water-clock") && !at.checkVisibility()) root.focus({ preventScroll: true });
  return (root.clientWidth || document.documentElement.clientWidth) - (parseFloat(cs.paddingLeft) || 0) - (parseFloat(cs.paddingRight) || 0);
}
/** The rows' height as Auto judges it: the window under the bar, whatever is open or asking in it now. */
function calmRoom() {
  if (served) return roomFor() + controls.getBoundingClientRect().top - root.getBoundingClientRect().top; // a pool over them pushed them down
  const top = root.getBoundingClientRect().top + scrollY;
  const under = bar?.spared() ?? 0; // by Comfortable's bar: judged under its own, Compact would make the room to undo itself
  return roomFor() - under + (stage.getBoundingClientRect().top + scrollY - top) + (root.getBoundingClientRect().bottom - stage.getBoundingClientRect().bottom);
}
const stateNow = (r) => r.segs[r.segs.length - 1].state;
let crests = new Map(); // by stream: how high the water each live row is laid out for stands at its crest, of a full stream
let crestsFor = ""; // the range, the window and the streams they were measured for
/**
 * Measure the `live` streams' crests, asks and queues aside, over the range shown, on a plot `cols` px wide. While that range, the window and
 * the streams stay, a row keeps its own until its water has clearly outgrown or left it, so it never creeps as an
 * agent works. A view zoomed or panned by hand moves no row: the water keeps to the rows there (buildTextures).
 */
function measureCrests(live, cols, room) {
  const was = S.view, all = [S.win.start, S.win.end], shown = S.range && spanOf(S.range);
  const now = [S.range, cols, room, ...live.map((r) => r.key).sort()].join(" ");
  const next = new Map();
  for (const r of live) {
    const held = crests.get(r.key);
    if (!shown && held !== undefined) { next.set(r.key, held); continue; }
    const [t0, t1] = shown ?? all;
    S.view = { t0, t1 };
    const { crest } = waterOf(r, cols, true);
    next.set(r.key, now === crestsFor ? holdCrest(held, crest) : crest);
  }
  S.view = was;
  crests = next;
  if (shown) crestsFor = now;
}
const queuedNow = () => lockAt(S.gate, S.win.end).queued;
function layout(trimmed = false, trim = 0) {
  const W = frameIn();
  settle();
  const others = S.rivers.filter((r) => !r.orch), ended = others.filter((r) => stateNow(r) === "ended").length;
  const least = leastRow();
  const wore = S.density;
  S.density = streamsDensity(density(), S.density, density() === "auto" ? calmRoom() : 0, { orch: S.rivers.some((r) => r.orch), open: others.length - ended, ended, queued: queuedNow() }, least);
  root.dataset.density = S.density;
  bar?.slim(S.density === "compact");
  if (S.density !== wore) {
    onDensity();
    if (S.pinned) detail(); // it says what the rows of this size do not, and its height comes out of their room
  }
  const size = SIZES[S.density];
  // The strip along a row's top, for its name; the water has the rest.
  const strip = size.strip;
  // Compact is one line a stream: the names in a column beside the faces. A finger's rows are tall enough for both
  // lines and a phone has no width for a column, so there the words keep to the strip.
  const lines = S.density === "compact" && !least;
  root.classList.toggle("is-lines", lines);
  const labelW = lines ? size.names : 56, plotW = Math.max(120, W - labelW);
  L.plotW = plotW; // what the crests are measured on
  const byWater = Boolean(size.water); // a live row is as high as its water, and no higher (#1246)
  if (byWater) measureCrests(S.rivers.filter((r) => r.orch || stateNow(r) !== "ended"), Math.round(plotW), document.documentElement.clientHeight);
  const rows = [];
  const add = (r) => { rows.push(r); return r; };
  /** A row of `kind`'s size, which may shrink to its least and grow to its most. */
  const sized = (kind, r) => {
    if (byWater && crests.has(r.key)) return add({ ...r, ...liveRow(S.density, crests.get(r.key), least) });
    const h = Math.max(size[kind][0], least), min = Math.max(size[kind][1], least);
    // One line high, a row has all its height for water: seatLines gives a live one its strip while its water leaves no room beside it.
    return add({ ...r, strip: lines && kind !== "orchestrator" ? 0 : strip, h, min, max: mostOf(kind, h, S.density) });
  };
  add({ kind: "axis", h: axisSize(least), pin: true });
  stage.style.setProperty("--axis-h", `${axisSize(least)}px`); // the still pool stands in its corner
  const gateStrip = lines && S.gate.known ? 0 : strip; // it has words only for a gap in the record
  add({ kind: "gate", ref: S.gate, key: "g", h: gateSize(gateStrip, queuedNow(), least), strip: gateStrip, mode: 2, pin: true });
  const orch = S.rivers.find((r) => r.orch);
  if (orch) sized("orchestrator", { kind: "river", ref: orch, key: orch.key, mode: 0, pin: true });
  add({ kind: "gap", h: GAP_H, pin: true });
  // A finished session's stream is a thin one.
  for (const r of S.rivers) if (!r.orch) sized(stateNow(r) === "ended" ? "still" : "river", { kind: "river", ref: r, key: r.key, mode: 0 });
  if (S.expanded) {
    add({ kind: "gap", h: 6 });
    // A lane has no label: each kind's first one leaves a strip for its name, where the names have no column.
    for (const l of S.headless.lanes) {
      const over = l.first && !lines ? strip : 0;
      add({ kind: "lane", ref: l, key: l.key, strip: over, h: 15 + over, mode: 3 });
    }
  }
  sized("headless", { kind: "headless", ref: S.headless, key: "h", mode: 1 });
  add({ kind: "gap", h: GAP_H });
  const none = $("#wc-no-rivers"), words = none.offsetHeight; // a day with no stream says so under its rows
  const room = roomFor() - trim - words;
  shareRoom(rows, room);
  const live = rows.filter((r) => r.crest !== undefined);
  if (live.length) {
    const scale = liveScale(live, S.density);
    for (const r of live) r.full = scale / waterH(r); // a full stream's height there, of the row's water
  }
  let y = 0;
  for (const r of rows) { r.y = y; y += r.h; }
  rows.forEach((r, i) => { r.idx = i; });
  let tex = 0;
  for (const r of rows) if (r.mode != null) r.tex = tex++;
  const pinH = rows.filter((r) => r.pin).reduce((a, r) => a + r.h, 0);
  // What shows: all of it, as the phone's page scrolls; in the app the window's share, over which the band scrolls.
  const VH = served ? y : Math.min(y, Math.max(room, pinH + LEAST_BAND));
  // The room the rows leave stays at the foot, on the streams' own ground, and a card may stand in it: Compact never
  // stretches, and past a point nor does Comfortable. A phone has a sheet for that, and more of the page to come.
  const free = !served || (!words && S.density === "compact");
  const foot = words + (free ? Math.max(VH, room) : VH);
  L = { W, labelW, plotW, H: y, foot, pinH, rows, texRows: tex, base: size.base, strip, lines, none: words ? none : null };
  S.rows = rows;

  stage.style.height = foot + "px";
  const dpr = Math.min(2, devicePixelRatio || 1);
  L.dpr = dpr;
  for (const c of [unc, glc, ovc]) {
    c.style.left = labelW + "px"; c.style.width = plotW + "px";
    c.width = Math.round(plotW * dpr);
  }
  plot.style.left = labelW + "px"; plot.style.width = plotW + "px";
  reach(VH);
  bandAt(pinH);
  scroller.classList.toggle("is-scrolling", y > VH);
  // Anything the measure missed (a sibling under the clock) shows as page scroll: take it
  // from the rows once.
  if (!served && !trimmed) {
    const over = document.scrollingElement.scrollHeight - innerHeight;
    if (over > 0 && foot > pinH + LEAST_BAND) { layout(true, over); return; }
  }
  if (perf) window.__clockRunLabels = () => S.headless.runs.map(runLabel);
  if (perf) window.__clockAskTags = new Map();
  if (perf) window.__clockLayout = { pinH, VH, H: y, foot, labelW, plotW, density: S.density, rows: rows.map((r) => ({ kind: r.kind, key: r.key, y: r.y, h: r.h, get strip() { return r.strip; } })), xs: () => xOf(S.win.start) };
  buildSide();
  S.scroll = scroller.scrollTop; // only now: the labels that went held it where these rows may not reach
  fitWords();
  if (served) roomUnder(); // a phone turned with its sheet open has another sheet
  S.dirtyTex = S.dirtyOv = true;
}

// A row that moves or changes height glides there, so an ask, a switch of
// density or a session's end is seen to move the same streams: one short move
// (Heer and Robertson 2007), none under reduced motion or a resize.
const GLIDE_MS = 420;
let drawn = 1; // how much wider than its own width the plot is drawn now
let glide = null; // { from, moves, wide, tall, rest, floor, lead, pin } while rows are on their way
/** The clock drawn `px` lower than it stands: its top goes with the bar's foot. What that puts under the window's edge is no page to scroll to. */
function carry(px) {
  root.style.translate = px ? `0 ${px}px` : "";
  root.parentElement.style.overflowY = px > 0 ? "clip" : "";
}
/** Nothing is on its way any more. */
function settle() {
  glide = null;
  squeeze(1);
  carry(0);
  bar?.step(0);
}
/** Where the rows end now: the plot's lines end there, and an empty day's words follow. */
function endAt(y) {
  L.floor = y;
  if (L.none) L.none.style.top = y + "px";
}
/** The plot `h` px tall: its canvases, the band that scrolls in it, and its lines. */
function reach(h) {
  L.VH = h;
  endAt(h);
  for (const c of [unc, glc, ovc]) { c.style.height = h + "px"; c.height = Math.round(h * L.dpr); }
  plot.style.height = $("#wc-cross").style.height = h + "px";
  scroller.style.height = (h - L.pinH) + "px";
}
/** The band starts `px` down, at the foot of the pinned rows: its rows are cut there as they scroll. */
function bandAt(px) {
  L.pinH = px;
  scroller.style.top = px + "px";
  scroller.style.height = (L.VH - px) + "px";
  band.style.height = (L.H - px) + "px";
}
/** The plot drawn `k` times as wide, from now's end: a change of the names' column is a move of it, not a jump. */
function squeeze(k) {
  drawn = k;
  for (const c of [unc, glc, ovc]) c.style.scale = k === 1 ? "" : `${k} 1`;
}
/** Make `change` (which lays the rows out again), each row gliding from where it was. */
function glideTo(change) {
  const still = !L.rows || reduceMQ.matches || idle() || root.hidden;
  const top = stage.getBoundingClientRect().top, barWas = still ? null : bar?.hold();
  const plotWas = L.plotW * drawn, stood = drawn === 1 ? L.labelW : null, tallWas = L.VH, floorWas = L.floor, pinWas = L.pinH;
  const was = still ? null : new Map(L.rows.filter((r) => r.key).map((r) => [r.key, { y: vy(r), h: r.h }]));
  change();
  if (glide) { // a glide inside this one: from the first place, to the last
    for (const m of glide.moves) { m.row.y = m.y1; m.row.h = m.h1; }
    bandAt(glide.pin[1]);
  }
  glide = null;
  if (!was) return;
  carry(0);
  const lead = barWas ? bar.from(barWas) : 0;
  const up = top - stage.getBoundingClientRect().top - lead;
  const moves = [];
  for (const row of L.rows) {
    const w = was.get(row.key);
    if (!w) continue;
    const y0 = w.y + up + (row.pin ? 0 : S.scroll);
    if (Math.abs(y0 - row.y) > 1 || Math.abs(w.h - row.h) > 1) moves.push({ row, y0, h0: w.h, y1: row.y, h1: row.h });
  }
  // A pinned row that was not there stands in its place at once, and the band's streams come from under it.
  const pin0 = L.rows.some((r) => r.pin && r.key && !was.has(r.key)) ? L.pinH : pinWas + up;
  const wide = stood === L.labelW ? 1 : plotWas / L.plotW;
  if (!moves.length && wide === 1 && !bar?.moving) return;
  // Rows on their way up to a lower plot are cut at its foot: it keeps its height, as far as the ground goes, till they are there.
  const rest = L.VH, tall = Math.max(rest, Math.min(tallWas, L.foot));
  if (tall > rest) reach(tall);
  glide = { from: performance.now(), moves, wide, tall, rest, floor: Math.min(floorWas, L.VH), lead, pin: [pin0, L.pinH] };
  glideStep(glide.from);
}
/** The rows' places at `ts` (the page's clock, ms): one step of the glide, over in time however slow the frames. */
function glideStep(ts) {
  const k = clamp((ts - glide.from) / GLIDE_MS, 0, 1), e = 1 - (1 - k) ** 3;
  for (const m of glide.moves) {
    m.row.y = m.y0 + (m.y1 - m.y0) * e;
    m.row.h = m.h0 + (m.h1 - m.h0) * e;
  }
  bandAt(glide.pin[0] + (glide.pin[1] - glide.pin[0]) * e); // with the pinned rows, or it cuts the streams that move beside them
  if (glide.wide !== 1) squeeze(glide.wide + (1 - glide.wide) * e);
  if (glide.lead) carry(glide.lead * (1 - e));
  bar?.step(1 - e);
  endAt(glide.floor + (glide.rest - glide.floor) * e);
  for (const put of seats) put();
  followCard();
  S.dirtyOv = true;
  if (k < 1) return;
  if (glide.tall > glide.rest) reach(glide.rest);
  glide = null;
  rehover(); // another stream may have come to rest under a still pointer
}
/** The top and height of `row`'s water: all of it, but for the row's name strip. */
const waterY = (row) => row.y + (row.strip || 0);
const waterH = (row) => row.h - (row.strip || 0);
const midY = (row) => waterY(row) + waterH(row) / 2;
// Details, shut until asked for and then as left: the day's totals, Gone still and the legend. A first visit gets one
// line that says where the shapes are explained.
const LEGEND_KEY = "klepsydra.clockLegend";
const legendBtn = controls.querySelector(".legend-toggle"), newcomer = $("#wc-newcomer");
let legendSaved = null;
try { legendSaved = localStorage.getItem(LEGEND_KEY); } catch { /* as on a first visit */ }
let legendOpen = legendSaved === "open";
function showLegend() {
  root.classList.toggle("is-detailed", legendOpen);
  legendBtn.setAttribute("aria-expanded", String(legendOpen));
  newcomer.hidden = legendSaved !== null;
}
/** Open or shut Details, and remember it. */
function setLegend(open) {
  legendOpen = open;
  legendSaved = open ? "open" : "shut";
  try { localStorage.setItem(LEGEND_KEY, legendSaved); } catch { /* this page only */ }
  if (!S.win || root.hidden) { showLegend(); return; }
  glideTo(() => { showLegend(); layout(); });
  kick();
  if (open && served) reveal($("#wc-totals")); // it opens below the fold
}
/** Scroll the phone wall's page by `px`, at once under reduced motion. */
const scrollPage = (px) => scrollBy({ top: px, behavior: reduceMQ.matches ? "instant" : "smooth" });
/** Bring the top of `e` under the page's bar, which stays put where it is sticky. */
function reveal(e) {
  const bar = document.querySelector(".bar");
  const head = bar && getComputedStyle(bar).position === "sticky" ? bar.offsetHeight : 0;
  scrollPage(e.getBoundingClientRect().top - head - 8);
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
  if (!rehover()) followCard();
  kick();
}, { passive: true });

// ---------------------------------------------------------------- side columns (DOM)
const ICON = {
  gate: '<svg viewBox="0 0 32 32" aria-hidden="true"><rect x="3" y="4" width="5" height="25" fill="var(--stone)" stroke="var(--plinth-bg)"/><rect x="24" y="4" width="5" height="25" fill="var(--stone)" stroke="var(--plinth-bg)"/><rect x="8" y="10" width="16" height="14" fill="var(--band-line)" stroke="var(--band-gold)"/><path d="M8 14h16M8 18h16M8 22h16" stroke="var(--band-gold)" stroke-width=".8"/><path d="M16 2v8" stroke="var(--band-gold)" stroke-width="1.6"/><circle cx="16" cy="3" r="2.4" fill="none" stroke="var(--band-gold)" stroke-width="1.4"/><path d="M0 28h32" stroke="#4d4637" stroke-width="3"/></svg>',
  spring: '<svg viewBox="0 0 32 32" aria-hidden="true"><path d="M3 9c6 0 9 7 13 7M3 16h13M3 23c6 0 9-7 13-7" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><path d="M16 16h13" stroke="currentColor" stroke-width="4" stroke-linecap="round"/></svg>',
  copilot: '<svg viewBox="0 0 32 32" aria-hidden="true"><circle cx="16" cy="16" r="13" fill="none" stroke="currentColor" stroke-width="2"/><circle cx="11.5" cy="15" r="2.4" fill="currentColor"/><circle cx="20.5" cy="15" r="2.4" fill="currentColor"/><path d="M10 21c4 3 8 3 12 0" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
  needs: '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="7" fill="#e69f00"/><path d="M6 6.2a2 2 0 1 1 2.6 1.9c-.5.2-.6.5-.6 1v.6" fill="none" stroke="#000" stroke-width="1.5" stroke-linecap="round"/><circle cx="8" cy="12" r=".9" fill="#000"/></svg>',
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
    if (!focusLost()) return; // still here, or handed on meanwhile, as to a new block's row in Needs you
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
      const { word, detail } = lockWords(lockAt(S.gate, now));
      const s = served ? viewButton("src is-gate") : el("div", "src is-gate");
      s.innerHTML = `<span class="glyph" style="--acc:var(--band-gold)">${ICON.gate}</span>`;
      const t = el("span", "txt");
      t.append(el("span", "nm", "Heavy test lock"));
      s.append(t);
      place(s, row);
      if (served) s.addEventListener("click", () => pin(S.pinned === "g" ? null : "g"));
      else {
        // Nothing to press, but its card opens on the keyboard as on the pointer.
        s.tabIndex = 0;
        s.setAttribute("role", "img");
      }
      s.setAttribute("aria-label", `Heavy test lock: ${word}, ${detail}`);
      s.dataset.focus = "src:g";
      wireCard(s, row);
      // The water shows the queue; only a gap in the record speaks.
      speak(row, s, t, "", S.gate.known ? null : { word, tone: "unknown", detail });
    } else if (row.kind === "river" || row.kind === "headless") {
      const r = row.ref;
      const s = viewButton("src");
      s.style.setProperty("--acc", bothTones(r.accent));
      s.setAttribute("aria-pressed", String(S.pinned === r.key));
      s.dataset.key = r.key;
      if (r.orch) s.classList.add("is-orch");
      s.dataset.focus = "src:" + r.key;
      if (r.portrait) {
        const img = el("img", "face"); img.src = r.portrait; img.alt = ""; img.width = 52; img.height = 52; s.append(img);
      } else {
        const g = el("span", "glyph face"); g.innerHTML = row.kind === "headless" ? ICON.spring : ICON.copilot; s.append(g);
      }
      const t = el("span", "txt");
      // A row's name is its session's own, the orchestrator's too: the gold ring and the word beside it say which.
      t.append(el("span", "nm", r.orch ? r.holder : r.name));
      if (row.kind === "headless") {
        // a sibling button, never nested in the pin button
        const more = viewButton("more", S.expanded ? "Fold runs" : `Show ${r.runs.length} runs`);
        more.setAttribute("aria-expanded", String(S.expanded));
        more.setAttribute("aria-label", S.expanded ? "Fold the headless runs into one river" : `Show all ${r.runs.length} headless runs`);
        more.addEventListener("click", () => {
          S.expanded = !S.expanded;
          glideTo(layout);
          kick();
          // Folded with Details shut, the row's button goes: its row keeps the keyboard.
          queueMicrotask(() => ($("button.more") ?? $('.src[data-key="h"]'))?.focus());
        });
        more.dataset.focus = "more";
        // In Details; while the runs are shown, at the row too, so they can be folded with it shut.
        if (S.expanded || legendOpen) (legendOpen ? $("#wc-totals") : band).append(more);
        sideEls.push(more);
        if (!legendOpen) seat(() => { more.style.top = `${row.y - L.pinH}px`; });
      }
      s.append(t);
      const says = saysOf(row);
      s.setAttribute("aria-label", rowWords(row, says));
      s.addEventListener("click", () => pin(S.pinned === r.key ? null : r.key));
      place(s, row);
      wireCard(s, row);
      speak(row, s, t, row.kind === "headless" ? "" : calmTask(r), says);
    } else if (row.kind === "lane" && row.ref.first) {
      const s = el("div", "src is-lane", { api: `API jobs (${row.ref.count})`, agy: `agy runs (${row.ref.count})`, copilot: `Copilot runs (${row.ref.count})` }[row.ref.fam]);
      place(s, row);
      s.style.width = "";
    }
  }
  tellShy();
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
  // The pinned rows come first for the keyboard too, as they stand: the lock, the orchestrator, then the band.
  if (row.pin) scroller.before(e);
  else band.append(e);
  sideEls.push(e);
}
/** What a stream's session is on now. */
const taskOf = (r) => (r.orch ? r.members.find((m) => m.id === r.current)?.title : r.title);
/** The quiet words beside a row's name: the orchestrator's role, and what its session is on; Comfortable leaves that out for a finished one. */
function calmTask(r) {
  const shown = (x) => (x.orch ? x.holder : x.name);
  const twin = () => S.rivers.some((x) => x !== r && shown(x) === shown(r)); // two streams of one name need their work to tell them apart
  const task = S.density === "compact" || LIVE.has(stateNow(r)) || twin() ? taskOf(r) : null;
  return [r.orch ? "orchestrator" : null, task].filter(Boolean).join(", ");
}
/** A row in words, for a reader who cannot see the water: who, on what, in what state and for how long. Compact writes `says` on the row itself, so its name holds the very words (WCAG 2.5.3). */
function rowWords(row, says) {
  const r = row.ref;
  if (row.kind === "headless") {
    const edge = runsEdge(runsLive());
    return [r.name, `${r.runs.length} today`, edge && `running${S.density === "compact" ? "" : ":"} ${edge.strong}, ${edge.detail}`, r.jobsRead ? null : "API jobs not read"].filter(Boolean).join(", ");
  }
  const { state, since } = nowState(r);
  const age = `${WORD[state].toLowerCase()} ${ageWords(state, S.win.end - since)}`;
  if (S.density !== "compact") return [r.orch ? `${r.holder}, orchestrator` : r.name, r.orch ? null : r.title, age].filter(Boolean).join(", ");
  return [r.orch ? r.holder : r.name, calmTask(r), `${says.word} ${says.detail}`, state === "ended" && says.word !== WORD.ended ? age : null].filter(Boolean).join(", ");
}
const ageWords = (state, age) => (state === "ended" || state === "done" ? `${dur(age)} ago` : `for ${dur(age)}`);
const runsLive = () => S.headless.runs.filter(laneLive);
/** What a row says of its state, as { word, tone, detail }, or null: a live stream's own, how a finished one ended in Compact, a gap in the record. */
function saysOf(row) {
  if (row.kind === "headless") {
    if (!S.headless.jobsRead) return { word: "API jobs", tone: "unknown", detail: "not read" };
    const edge = S.expanded ? null : runsEdge(runsLive()); // unfolded, each run has its own words
    return edge && { word: "Running", tone: "quiet", detail: `${edge.strong}, ${edge.detail}` };
  }
  const { state, since } = nowState(row.ref), age = S.win.end - since;
  const live = edgeTag(state, age);
  if (live) return { ...live, detail: dur(age) };
  return S.density === "compact" ? endOf(row.ref) : null;
}
/** How a stream that is over ended, or that it reported done, and how long ago. */
function endOf(r) {
  const { state, since } = nowState(r), it = r.members.find((m) => m.id === r.current); // a river holds the sessions before this one too
  const segs = it?.segments ?? r.segs, ship = it?.events.filter((e) => SHIPPED.has(e.kind)) ?? r.ship;
  const end = state === "ended" ? endWord(segs.findLast((s) => s.state !== "ended")?.state, ship, worked({ segs })) : { word: WORD[state], tone: "done" };
  return { ...end, detail: `${dur(S.win.end - (end.at ?? since))} ago` };
}
/** `t`, a row's word on its state, drawn: its icon, its word and its time or count. */
function saysEl(t) {
  const e = el("span", `says is-${t.tone}`);
  const icon = { needs: ICON.needs, error: ICON.error, queued: ICON.dam, unknown: ICON.dam }[t.tone];
  if (icon) e.insertAdjacentHTML("afterbegin", icon);
  e.append(el("span", "w", t.word), el("span", "d", t.detail));
  return e;
}
/** Write `row`'s words beside its name `t`, on its face's button `s`: Comfortable has what it says at the now edge, Compact right after the task, on the row's one line. */
function speak(row, s, t, task, says) {
  const words = task ? [el("span", "sub", task)] : [];
  if (says && S.density === "compact") words.push(saysEl(says));
  if (L.lines) {
    if (!words.length) return;
    const e = el("span", "line");
    e.append(...words);
    s.append(e);
    const shy = row.kind === "river" && !row.ref.orch && stateNow(row.ref) === "ended";
    e.classList.toggle("is-shy", shy);
    row.line = { e, box: s, shy, task: e.querySelector(".sub"), says: e.querySelector(".says") };
    return;
  }
  t.append(...words);
  row.words = t;
  if (!says) return;
  if (S.density === "compact") row.says = { e: words.at(-1) };
  else tag(row, says);
}
/** A small tag at the now edge, in the row's name strip. */
function tag(row, t) {
  const e = saysEl(t), [w, d] = [".w", ".d"].map((c) => e.querySelector(c));
  e.classList.add("edge");
  place(e, row);
  row.tagW = row.tagFull = e.offsetWidth + 14;
  row.tagWord = row.tagFull - (d.offsetLeft + d.offsetWidth - w.offsetLeft - w.offsetWidth);
  row.tag = e;
}
/** `row`'s tag where the view stands now: its word alone where the whole of it would reach the row's name. */
function seatTag(row) {
  const short = nowEdge() - row.tagFull < NAME_W;
  row.tag.classList.toggle("is-short", short);
  row.tagW = short ? row.tagWord : row.tagFull;
  row.tag.style.right = `${8 + tagInset(row)}px`;
}
/** How far in from the plot's edge `row`'s tag stands: left of the now line while the view goes on past it, unless the tag fits after it. */
function tagInset(row) {
  const after = L.plotW - xOf(S.win.end);
  return after > 1 && after < L.plotW && after < row.tagW ? after : 0;
}
/** Where the row's own words end: at the now line, or the plot's edge while now is out of view. */
const nowEdge = () => clamp(xOf(S.win.end), 0, L.plotW);
/** The room `row`'s tag takes at the right of its strip. */
const tagSpan = (row) => (row.tagW ? row.tagW + tagInset(row) : 0);
/** The rows' words end before their tags and before the now line, however little of the window the streams have. */
function fitWords() {
  if (L.lines) { seatLines(); return; }
  for (const { says } of L.rows) {
    if (!says || says.full) continue;
    const [w, d] = [".w", ".d"].map((c) => says.e.querySelector(c).getBoundingClientRect()), box = says.e.getBoundingClientRect();
    Object.assign(says, { full: box.width, word: box.width - (d.right - w.right), name: says.e.parentElement.querySelector(".nm").scrollWidth });
  }
  const moved = L.rows.filter((row) => {
    if (row.tag) seatTag(row);
    if (!row.words) return false;
    const room = Math.round(Math.min(nowEdge(), L.plotW - (tagSpan(row) || 8)) - 14);
    if (room === row.room) return false;
    row.room = room;
    row.words.style.setProperty("--room", `${room}px`);
    if (row.says) { // on the name's own line: its word alone where the whole of it would not fit after the name, then nothing
      const { e, full, word, name } = row.says, left = room - Math.min(name, room * .6) - 8;
      e.classList.toggle("is-short", left < full);
      e.hidden = left < word;
    }
    return true;
  });
  // What a row's marks keep clear of: its name on the left, its tag on the right. Read after every write, so a drag lays the page out once a frame.
  for (const row of moved) row.nameW = row.words.offsetLeft + row.words.offsetWidth - L.labelW + 6;
}
/**
 * A finished stream's words in Compact are there while its card is open, which the pointer and the keyboard's focus do
 * and Escape undoes (WCAG 1.4.13), or while it is pinned, which a tap does. Its button's name has them always. They lie
 * over the row, so nothing moves for them.
 */
function tellShy() {
  for (const { key, line } of L.rows ?? []) if (line?.shy) line.box.classList.toggle("is-told", key === card?.key || key === S.pinned);
}
/** Compact's words where the view stands now (calm.js `lineSeat`): in an empty part of the row, or over its water where none holds them, a live stream's in a strip of their own. */
function seatLines() {
  const lined = L.rows.filter((row) => row.line);
  // Each line's whole width, read once and before any write, so the page is laid out once.
  for (const { line } of lined) {
    if (line.wide) continue;
    line.wide = Math.ceil(line.e.getBoundingClientRect().width) + 1;
    line.state = Math.ceil(line.says?.getBoundingClientRect().width ?? 0) + 1;
  }
  const from = Math.max(0, xOf(S.win.start)) + 8, to = nowEdge() - 10;
  for (const row of lined) {
    const { e, box, shy, task, wide, state } = row.line;
    const start = row.kind === "headless" && S.expanded ? from + FOLD_W : from;
    let parts = emptyParts((row.ref.busy ?? []).map(([a, b]) => [xOf(a), xOf(b)]), start, to);
    let spot = lineSeat(parts, wide, state);
    const whole = spot && (spot.task || !task);
    if (!row.pin) {
      const beside = shy || (row.kind === "river" ? parts.some(([a, b]) => b - a >= Math.min(wide, LEAST_WORDS)) : whole);
      row.strip = beside ? 0 : L.strip;
    }
    if (row.strip || (shy && !whole)) {
      parts = emptyParts([], start, to);
      spot = lineSeat(parts, wide, state);
    }
    row.span = spot && !shy ? [spot.x, spot.x + spot.wide] : null; // a finished stream's lie on ground of their own
    row.nameW = row.strip && spot ? row.span[1] + 6 : 0;
    const at = `${spot?.x} ${spot?.wide} ${spot?.task} ${row.strip}`;
    if (at === row.line.at) continue;
    row.line.at = at;
    box.classList.toggle("is-stripped", row.strip > 0);
    e.hidden = !spot;
    if (!spot) continue;
    if (task) task.hidden = !spot.task;
    e.style.translate = `${spot.x}px 0`;
    e.style.maxWidth = spot.wide < wide ? `${spot.wide}px` : ""; // whole, it needs none, and the page no second layout
  }
}
/** No dry bed under a row's words: a line through them would read as struck out. */
function clearLine(row, { st, hw }) {
  if (row.strip || !row.span) return;
  const [a, b] = row.span;
  for (let c = Math.max(0, Math.floor(a - 8)); c < Math.min(st.length, b + 8); c++) if (st[c] === ST.ended) st[c] = hw[c] = 0;
}
function nowState(r) {
  const last = r.segs[r.segs.length - 1];
  return { state: last.state, since: last.start, seg: last };
}

// ---------------------------------------------------------------- sampling into textures
let dataBuf, mixBuf, rowHW = new Map();
function xOf(t) { return (t - S.view.t0) / (S.view.t1 - S.view.t0) * L.plotW; }
function tOf(x) { return S.view.t0 + x / L.plotW * (S.view.t1 - S.view.t0); }

const WORK_LEAST = .3; // of a full stream: as high as one stands that works, but says next to nothing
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
        hw[c] = WORK_LEAST + .64 * i; sp[c] = .3 + .7 * i; break;
      }
      case ST.tool_wait: hw[c] = .3; sp[c] = .1; break;
      case ST.idle: hw[c] = .15; sp[c] = .025; break;
      case ST.waiting_you: hw[c] = .42 + .56 * Math.min(1, el_[c] / 1200); break;
      case ST.lock_wait: hw[c] = .34 + .5 * Math.min(1, el_[c] / 1800); break;
      case ST.error: hw[c] = .42; sp[c] = .5; break;
      case ST.done: hw[c] = .2; break;
      case ST.ended: hw[c] = opts.noEnded ? 0 : .05; break;
      default: hw[c] = 0;
    }
  }
  const r = clamp(Math.round(420 / dt), 2, 12);
  // Its own water, with no pool in it: an ask or a queue swells as long as it waits, and no row is sized by that.
  let own = null;
  if (opts.own) {
    own = hw.map((h, c) => (st[c] === ST.waiting_you || st[c] === ST.lock_wait ? Math.min(h, WORK_LEAST) : h));
    smooth(own, st, r); smooth(own, st, Math.ceil(r / 2));
  }
  smooth(hw, st, r); smooth(hw, st, Math.ceil(r / 2));
  smooth(sp, st, r);
  return { st, hw, sp, dt, own };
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
/** `r`'s water in `cols` columns of the view: how it stands (`st`), how high of a full stream (`hw`), how fast, and for a live row its `crest`. */
function waterOf(r, cols, live) {
  const s = sampleSegs(S.view.t1 - S.view.t0 > FOLD_SPAN_S ? r.folded : r.segs, cols, r.act, { own: live });
  calmStub(s, r.segs);
  if (live) s.crest = crestOf(s.own.filter((_, c) => s.st[c] === ST.working), WORK_LEAST);
  return s;
}
function calmStub(s, segs) {
  // Its whole live length at this zoom, not just the part in view.
  const live = segs.filter((x) => x.state !== "ended");
  if (!live.length || xOf(live.at(-1).end) - xOf(live[0].start) >= STUB_COLS) return;
  let a = -1, b = -1;
  for (let c = 0; c < s.st.length; c++) if (s.st[c] && s.st[c] !== ST.ended) { if (a < 0) a = c; b = c; }
  if (a < 0) return;
  for (const water of [s.hw, s.own]) {
    if (!water) continue;
    let sum = 0, n = 0;
    for (let c = a; c <= b; c++) if (s.st[c] && s.st[c] !== ST.ended) { sum += water[c]; n++; }
    for (let c = a; c <= b; c++) if (s.st[c] && s.st[c] !== ST.ended) water[c] = sum / n;
  }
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

/** Water `h` high in a row (1 fills it): past its row's own `crest` it rises ever slower, so a spike or a long wait's pool nears the edge, still higher than a lower one, and is never cut. */
const swell = (h, crest) => (h <= crest || crest >= 1 ? Math.min(h, 1) : 1 - (1 - crest) * Math.exp((crest - h) / (1 - crest)));
function buildTextures() {
  fitWords(); // every move of the view comes through here, and the water keeps clear of the words
  const cols = Math.max(1, Math.round(L.plotW)), rowsN = L.texRows;
  dataBuf = new Uint8Array(cols * rowsN * 4);
  mixBuf = new Uint8Array(cols * rowsN * 4);
  rowHW.clear();
  const put = (row, c, r, g, b, a, buf = dataBuf) => { const o = (row * cols + c) * 4; buf[o] = r; buf[o + 1] = g; buf[o + 2] = b; buf[o + 3] = a; };
  const { t0, t1 } = S.view, dt = (t1 - t0) / cols;
  const waters = new Map(L.rows.filter((row) => row.kind === "river").map((row) => [row, waterOf(row.ref, cols, Boolean(row.full))]));
  // Live streams stand by one scale (layout). Zoomed in, where a crest is less smoothed, it may be too much for a row: then
  // all of them stand lower by as much, so none is cut and they still compare. Only a pool or a spike goes on towards the edges.
  const low = [...waters].reduce((a, [row, { crest }]) => (row.full ? Math.min(a, 1 / (row.full * crest)) : a), 1);
  for (const [row, { hw, crest }] of waters) if (row.full) for (let c = 0; c < cols; c++) hw[c] = swell(hw[c] * row.full * low, row.full * low * crest);
  for (const row of L.rows) {
    if (row.mode == null) continue;
    const T = row.tex;
    if (row.kind === "river") {
      const r = row.ref;
      const s = waters.get(row);
      const ed = eventDist(r.ship.filter((e) => e.kind !== "commit"), cols);
      clearLine(row, s);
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
        else { st[c] = ST.ended; hw[c] = .05; }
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
      clearLine(row, { st, hw });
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
uniform float uDpr, uTime, uDim, uNowX, uRow, uTex, uMaxD, uLight;
uniform vec2 uCanal; // the lock's canal: its top and foot, up from the row's foot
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
    float per = canalTop / uMaxD;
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
      if (st == 8) res *= .6;                    // a dry bed steps back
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
  for (const n of ["uRect", "uRes", "uDpr", "uTime", "uDim", "uNowX", "uRow", "uTex", "uMaxD", "uCanal", "uMode", "uLight", "uAccent", "uData", "uMix"]) U[n] = gl.getUniformLocation(prog, n);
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
  gl.uniform2f(U.uCanal, CANAL.top, CANAL.foot);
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
    const lit = litKey();
    const dim = !lit || row.kind === "gate" || row.key === lit || (lit === "h" && row.kind === "lane") ? 1 : 0;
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
  const min = px < 600 ? 62 : 84;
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
    ctx.fillStyle = see(inks.sunk, .7); ctx.fillRect(0, axis.h, xs, L.floor - axis.h);
    // The hatch's diagonals run a plot height to the right: kept inside the strip they shade.
    ctx.beginPath(); ctx.rect(0, axis.h, xs, L.floor - axis.h); ctx.clip();
    ctx.strokeStyle = see(inks.faint, .22); ctx.lineWidth = 1;
    for (let x = -L.VH; x < xs; x += 9) { ctx.beginPath(); ctx.moveTo(x, L.VH); ctx.lineTo(x + L.VH, axis.h); ctx.stroke(); }
    ctx.restore();
    ctx.fillStyle = inks.sunk; ctx.fillRect(0, axis.h, Math.min(xs, 0), 0);
    if (xs > 260) { ctx.fillStyle = inks.faint; ctx.font = `500 12px ${FONT}`; ctx.textAlign = "right"; ctx.fillText("before the record", xs - 8, axis.h + 18); }
  }
  // ticks
  const step = niceStep(span, W);
  const off = tzOffset(t0);
  let tk = Math.ceil((t0 + off) / step) * step - off;
  ctx.font = `500 12px ${FONT}`; ctx.textAlign = "center"; ctx.textBaseline = "alphabetic";
  // The now label, over the line and inside the plot: the hours keep clear of it.
  const nx = xOf(S.win.end), nowShows = nx >= -2 && nx <= W + 2, nowLabel = "now " + hm(S.win.end);
  ctx.font = `600 12px ${FONT}`;
  const nowW = ctx.measureText(nowLabel).width + 14, nowX = clamp(nx - nowW / 2, 2, W - nowW - 2);
  ctx.font = `500 12px ${FONT}`;
  const ticks = [];
  for (; tk <= t1; tk += step) {
    const x = Math.round(xOf(tk)) + .5;
    const midnight = (tk + off) % 86400 === 0;
    ticks.push({ x, midnight, time: hm(tk), day: fmtDay.format(new Date(tk * 1000)) });
    ctx.strokeStyle = see(inks.text, midnight ? .2 : .07);
    ctx.beginPath(); ctx.moveTo(x, axis.h - 6); ctx.lineTo(x, L.floor); ctx.stroke();
  }
  // Midnight in the plain bright ink: the accent along the hours is now's alone.
  const labels = axisLabels(ticks, W, nowShows ? { left: nowX, right: nowX + nowW } : null, (t) => ctx.measureText(t).width);
  for (const l of labels) { ctx.fillStyle = l.midnight ? inks.text : inks.quiet; ctx.fillText(l.text, l.x, 21); }
  if (perf) window.__clockAxis = { labels, now: nowShows ? [nowX, nowX + nowW] : null, ticks: ticks.length };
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
  if (nowShows) {
    const x = Math.min(W - 1, Math.round(nx)) + .5;
    ctx.strokeStyle = inks.gold; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(x, axis.h - 2); ctx.lineTo(x, L.floor); ctx.stroke();
    ctx.lineWidth = 1;
    ctx.font = `600 12px ${FONT}`;
    ctx.fillStyle = inks.gold; roundRect(ctx, nowX, 5, nowW, 21, 4); ctx.fill();
    ctx.fillStyle = inks.onGold; ctx.textAlign = "left"; ctx.fillText(nowLabel, nowX + 7, 20);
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
  // Each stream's dams tell its own waits: the flood over the whole day shows with the lock's card.
  if (!depth || !gr || !hr || (card?.key !== "g" && S.pinned !== "g")) return;
  const top = canalFoot(), bot = clamp(midY(hr) - (hr.pin ? 0 : S.scroll), top, L.VH);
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
/** Where a thread up to the lock meets it: its canal's foot. */
function canalFoot() { const row = gateRow(); return row.y + row.h - CANAL.foot; }
function gateRow() { return L.rows.find((r) => r.kind === "gate"); }

function drawGate(ctx, row) {
  // A slim canal between two hairline banks; the busiest moment is on the lock's card.
  const W = L.plotW, top = row.y + row.h - CANAL.top, bot = row.y + row.h - CANAL.foot;
  ctx.fillStyle = see(inks.bank, .75); ctx.fillRect(0, top - 1, W, 1); ctx.fillRect(0, bot, W, 1);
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
  const { tagLimit = nowEdge(), tags = [] } = drawn ?? {};
  // The row's own name (its holder now) starts the strip, so that name is not drawn again on its stretch.
  const from = row.nameW + 4, plate = 15, line = top + L.base, y0 = line - 11;
  const clear = (a, b) => b <= tagLimit && a >= from && !tags.some(([x0, x1]) => a < x1 + 6 && b > x0 - 6);
  ctx.save();
  ctx.globalAlpha = litKey() && litKey() !== r.key ? .45 : 1;
  ctx.font = `600 11.5px ${FONT}`; ctx.textAlign = "left"; ctx.textBaseline = "alphabetic";
  let lastEnd = -1e9;
  for (const h of r.holders) {
    const xa = Math.max(0, xOf(h.from)), xb = Math.min(W, xOf(h.to));
    if (xb <= xa || (h === r.holders.at(-1) && h.name === r.holder)) continue;
    const tw = ctx.measureText(h.name).width;
    // Over the middle of its stretch: beside the row's name it would read as part of it.
    const tx = Math.max(from + 6, (xa + xb - tw) / 2);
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
    const R = 8, cy = top + 9;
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
 * What a stretch shipped, on its water. `lid(x)` is the highest a mark may stand at `x`: over a row's name or
 * tag a flag stands lower, on the water, and never above its own row, nor a diamond below its `foot`: in the `tall` px
 * of water that a finished row's strip leaves it is a smaller one.
 */
function drawShip(ctx, ship, cy, half, minGap, lid, foot, tall) {
  const gem = Math.min(6, tall / 2);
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
      const y0 = Math.max(cy - half - 2, lid(x) + 13);
      ctx.strokeStyle = inks.mark; ctx.lineWidth = 1.3;
      ctx.beginPath(); ctx.moveTo(x, cy); ctx.lineTo(x, y0 - 12); ctx.stroke();
      ctx.fillStyle = inks.gold; ctx.beginPath(); ctx.moveTo(x, y0 - 12); ctx.lineTo(x + 9, y0 - 9); ctx.lineTo(x, y0 - 6); ctx.fill();
    } else if (k === "pr_merge") {
      const y0 = Math.min(Math.max(cy - half - 8, lid(x) + gem + 1), foot - gem);
      ctx.fillStyle = inks.gold; ctx.strokeStyle = inks.sunk; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(x, y0 - gem); ctx.lineTo(x + gem - 1, y0); ctx.lineTo(x, y0 + gem); ctx.lineTo(x - gem + 1, y0); ctx.closePath(); ctx.fill(); ctx.stroke();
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
const NOTE_ROOM = 13; // px a tool's name takes at its row's foot
/** Where from `from` on a name `wide` px long has room under `row`'s water: past what still runs down from before its
 * call, if its end is then no further than `to`. Null where it would lie on the water. */
function noteAt(row, from, to, wide) {
  const low = 1 - NOTE_ROOM / (waterH(row) / 2); // as high as the water may stand over it
  let x = from;
  for (let c = from; c < Math.min(x + wide, L.plotW); c++) {
    if (hwAt(row.key, c) <= low) continue;
    x = c + 1;
    if (x + wide > to) return null;
  }
  return x;
}
/** The highest a mark may stand at `x` in a row: under its name and its tag, else at the row's own top. */
const lidOf = (row) => (x) => (x < (row.nameW ?? 0) || x > L.plotW - tagSpan(row) ? waterY(row) : row.y);
/** How long an ask waited; for one older than the day's window, how long before it is not known. */
const askLength = (s) => `${s.start <= S.win.start ? "over " : ""}${dur(s.end - s.start)}`;
function drawRiver(ctx, row, r) {
  const cy = midY(row), H2 = waterH(row) / 2, W = L.plotW;
  const pinned = S.pinned === r.key, dim = litKey() && !pinned;
  ctx.globalAlpha = dim ? .45 : 1;
  // source: a spring where the river begins
  const first = r.segs[0];
  const sx = xOf(first.start);
  if (sx > 2 && sx < W) {
    ctx.strokeStyle = tone(r.accent); ctx.lineWidth = 1.5;
    for (const rr of [4, 8]) { ctx.globalAlpha = (dim ? .45 : 1) * (rr === 4 ? .9 : .4); ctx.beginPath(); ctx.arc(sx, cy, rr, 0, 7); ctx.stroke(); }
    ctx.globalAlpha = dim ? .45 : 1; ctx.lineWidth = 1;
    ctx.setLineDash([2, 5]); ctx.strokeStyle = see(inks.faint, .25);
    const from = !row.strip && row.span?.[0] < sx ? row.span[1] + 8 : 0; // after its words
    if (from < sx - 10) { ctx.beginPath(); ctx.moveTo(from, cy + .5); ctx.lineTo(sx - 10, cy + .5); ctx.stroke(); }
    ctx.setLineDash([]);
  }
  // dams at the end of each lock wait, with a thread up to the gate it backed up against
  for (const s of r.segs) {
    if (s.state !== "lock_wait") continue;
    const x = xOf(s.end), xs = xOf(s.start);
    if (x < -4 || xs > W + 4) continue;
    if (x - xs < 1.5 && (S.view.t1 - S.view.t0) > 7200) continue;
    const half = hwAt(row.key, x - 2) * H2;
    // The thread to the lock shows for the stream you pin.
    if (pinned) {
      ctx.strokeStyle = see(inks.gold, .28); ctx.setLineDash([1, 3]);
      ctx.beginPath(); ctx.moveTo(x + .5, cy - half - 4); ctx.lineTo(x + .5, canalFoot()); ctx.stroke(); ctx.setLineDash([]);
    }
    drawDam(ctx, x, cy, half);
  }
  // tool notes when zoomed in enough to read them
  ctx.font = `500 11px ${FONT}`;
  const notes = [];
  for (const s of r.segs) {
    if (s.state !== "tool_wait" || !s.note) continue;
    const xa = xOf(s.start), xb = xOf(s.end);
    if (xb - xa < 44 || xb < 0 || xa > W) continue;
    const wide = ctx.measureText(s.note).width, x = noteAt(row, Math.max(2, xa + 3), Math.min(xb, W), wide);
    if (x === null) continue; // the card says it
    notes.push([s.note, x, wide]);
    ctx.fillStyle = inks.dim; ctx.fillText(s.note, x, row.y + row.h - 5);
  }
  const minGap = (S.view.t1 - S.view.t0) > 6 * 3600 ? 8 : 4;
  drawShip(ctx, r.ship, cy, Math.max(4, hwAt(row.key, xOf(r.ship[0]?.at ?? 0)) * H2), minGap, lidOf(row), row.y + row.h, waterH(row));
  const tagLimit = Math.min(nowEdge(), W - tagSpan(row));
  const textY = row.y + L.base; // in the row's strip, on its name's own line
  // asks: tag each pool that waited on AJ
  ctx.font = `600 11.5px ${FONT}`; ctx.textAlign = "left";
  let lastTag = -1e9;
  const tags = [];
  if (row.strip) for (const s of r.segs) { // with no strip its pool shows it, and its card says when and how long
    if (s.state !== "waiting_you" || (S.density === "compact" && s === r.segs.at(-1))) continue; // the open one is on the line
    const xa = xOf(s.start), xb = xOf(s.end);
    if (xb < 0 || xa > W) continue;
    if (s.end - s.start < 240 && (S.view.t1 - S.view.t0) > 3 * 3600) continue;
    const txt = `asked you, ${askLength(s)}`;
    const tw = ctx.measureText(txt).width;
    let x = clamp(xa, 2, W - tw - 4);
    // Beside the row's name, not under it, while that is still over the ask.
    if (x < row.nameW + 4 && row.nameW + 4 < Math.max(xb, xa + 40)) x = row.nameW + 4;
    if (x < lastTag + 8 || x + tw > tagLimit || x < row.nameW) continue;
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
  if (perf) (window.__clockNotes ??= new Map()).set(r.key, notes);
  // What it wrote along its top, for marks drawn after it to keep clear of.
  return { tagLimit, tags };
}
function drawLane(ctx, row) {
  const cy = midY(row), W = L.plotW;
  const hr = L.rows.find((r) => r.kind === "headless");
  const dim = litKey() && litKey() !== "h";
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
/** Whether `run` ever worked: one there since before the window did so before it. */
const worked = (run) => run.segs.some((s) => s.state === "working") || run.segs[0]?.start <= S.win.start;
/** An agy or Copilot job is one turn: that over, it is done, as its card says, though the hook says its process ended only a minute later. */
const turnOver = (run) => run.fam !== "api" && run.lastState === "idle" && worked(run);
/** Whether `run`'s own lane says it runs now. */
const laneLive = (run) => run.span[1] >= S.win.end - 1 && LIVE.has(run.lastState) && !turnOver(run);
/** Whether `run` still runs: a job does until its end line, though its hook lane may idle between runs. */
const runLive = (run) => laneLive(run) || run.job?.state === "running";
/** How a run ended, or that it still runs; null when its log does not say. */
function runResult(run) {
  const j = run.job, live = runLive(run);
  let end = live ? (run.lastState === "error" ? "error" : "running") : ENDED[run.endState];
  // Its process went while it worked or waited (stopped at its time limit, a crash, done with work still out), or it never worked. The log cannot say which.
  if (!j && !live && run.lastState === "ended" && (!end || (end === "done" && !worked(run)))) end = "ended";
  if (j && !live) end = j.state === "unknown" ? "end unknown" : JOB_END[j.result] ?? (j.result ? j.result.replaceAll("_", " ") : null);
  return end ?? null;
}
/** What ran it: "Antigravity", "Copilot", or "API job" for a Claude job on the API's credit. */
const runEngine = (run) => (run.fam === "api" ? "API job" : HARNESS_NAME[run.fam]);
/** A run's lane label: its job's name, then how it ended (or that it still runs), then its spend. */
function runLabel(run) {
  return [run.title, runResult(run), jobSpend(run.job, runLive(run))].filter(Boolean).join(" \u00b7 ");
}
function drawHeadless(ctx, row) {
  const H = S.headless, cy = midY(row), W = L.plotW;
  ctx.globalAlpha = litKey() && litKey() !== "h" ? .45 : 1;
  drawShip(ctx, H.ship, cy, Math.max(6, waterH(row) * .3), (S.view.t1 - S.view.t0) > 6 * 3600 ? 6 : 3, lidOf(row), row.y + row.h, waterH(row));
  // threads from the queued share of the river up to the gate, one per release
  if (!S.expanded && S.pinned === "h") {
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
  // The strip over the streams is there only for this pool or a replay.
  root.classList.toggle("is-speaking", asking.length > 0 || replaying);
  if (asking.length) {
    const water = el("span", "water");
    water.setAttribute("aria-hidden", "true");
    box.append(water);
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
      setTip(btn, `Open ${a.name}'s terminal`);
      const note = el("span", "answer-note");
      note.setAttribute("role", "status");
      btn.addEventListener("click", () => onAnswer(a.id, btn, note));
      box.append(btn, note);
    } else {
      const btn = viewButton("answer is-quiet", "Show"); btn.dataset.focus = "pool";
      setTip(btn, a.rowKey === "h" ? "Pin the headless river" : `Pin ${a.name}'s river`);
      btn.disabled = !a.rowKey;
      btn.addEventListener("click", () => a.rowKey && pin(a.rowKey));
      box.append(btn);
    }
  }

  const ls = $("#wc-losses"); ls.replaceChildren();
  const fig = (cls, b, k) => { const d = el("div", cls); d.append(el("b", null, b), el("span", "k", k)); ls.append(d); };
  const lo = S.loss;
  const agents = `${lo.lock.who} ${lo.lock.who === 1 ? "agent" : "agents"}`, asks = `${lo.you.n} ${lo.you.n === 1 ? "ask" : "asks"}`;
  fig("lock", dur(lo.lock.t), `queued for the lock, ${agents}`);
  fig("tool", dur(lo.tool.t), "in long tool calls");
  fig("you", dur(lo.you.t), `waiting on you, ${asks}`);

  const n = shipped(S.fd, S.win.start, now);
  const sh = $("#wc-shipped"); sh.replaceChildren();
  const tally = (v, one, many, mark) => {
    const d = el("div");
    d.insertAdjacentHTML("afterbegin", mark);
    d.append(el("b", null, String(v)), el("span", "k", v === 1 ? one : many));
    sh.append(d);
  };
  tally(n.commit, "commit", "commits", MARK.commit);
  tally(n.pr_open, "PR", "PRs", MARK.pr_open);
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
  gs.hidden = served || !still.length; // each has its stream; on a phone's small screen that says it once
  if (!gs.hidden) {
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
  const due = FLOW_MS;
  const out = {
    frames: probe.gaps.length,
    gl: Boolean(gl),
    p50: r1(q(probe.gaps, 0.5)), p95: r1(q(probe.gaps, 0.95)), p99: r1(q(probe.gaps, 0.99)), max: r1(Math.max(...probe.gaps)),
    over: probe.gaps.filter((g) => g > due * 1.5).length,
    work50: r1(q(probe.work, 0.5)), work95: r1(q(probe.work, 0.95)), workMax: r1(Math.max(...probe.work)),
  };
  probe = null;
  root.dataset.frames = JSON.stringify(out);
  if (out.p95 > due * 1.2 || out.work95 > 8) log.warn("clock: frames over budget", undefined, { event: "klepsydra.clock.frames_over_budget", ...out });
  else log.debug("clock: frames", out);
}

// ---------------------------------------------------------------- pin + detail
/** The stream the others stand back for: the pinned one, but never the lock, which is about them all. */
const litKey = () => (S.pinned === "g" ? null : S.pinned);
/** Pin the row `key` (null: none); `tapped` says where on the water, for the phone wall's sheet: { key, t }. */
function pin(key, tapped = null) {
  S.pinned = key;
  S.tapped = key ? tapped : null;
  tellShy();
  for (const b of root.querySelectorAll(".src[data-key]")) b.setAttribute("aria-pressed", String(b.dataset.key === key));
  onEscape();
  // In the app the detail's height comes out of the rows; the phone wall's is a sheet over them.
  if (served) { detail(); roomUnder(); clearSheet(); } else glideTo(() => { detail(); layout(); });
  S.dirtyOv = true; kick();
}
/** The page's room under the phone wall's sheet: as much as the sheet covers. */
function roomUnder() { root.style.paddingBottom = S.pinned ? `${$("#wc-detail").offsetHeight}px` : ""; }
/** Scroll the pinned row out from under the phone wall's sheet. */
function clearSheet() {
  const row = S.pinned && L.rows.find((r) => r.key === S.pinned);
  if (!row) return;
  const under = stage.getBoundingClientRect().top + row.y + row.h + 8 - $("#wc-detail").getBoundingClientRect().top;
  if (under > 0) scrollPage(under);
}
function detail() { keepFocus(fillDetail); }
function fillDetail() {
  const box = $("#wc-detail");
  box.replaceChildren();
  if (!S.pinned) { box.hidden = true; return; }
  const r = S.rows.find((x) => x.key === S.pinned)?.ref;
  if (!r) { box.hidden = true; return; }
  box.hidden = false;
  box.style.setProperty("--acc", r.accent ? bothTones(r.accent) : "var(--band-gold)");
  if (r.portrait) { const i = el("img"); i.src = r.portrait; i.alt = ""; box.append(i); } else box.append(el("span"));
  const mid = el("div");
  const x = viewButton("x", "✕"); x.setAttribute("aria-label", served ? "Close" : "Unpin"); setTip(x, served ? "Close" : "Unpin"); x.dataset.focus = "unpin";
  x.dataset.focusNext = "src:" + S.pinned;
  x.addEventListener("click", () => pin(null));
  if (served) {
    // The card a pointer opens, for the moment under the finger or for now.
    const { key, t } = S.tapped ?? { key: S.pinned, t: S.win.end };
    if (!tell(S.rows.find((a) => a.key === key), t, mid)) tell(S.rows.find((a) => a.key === S.pinned), t, mid);
    if (S.tapped && t < S.win.end - 60) {
      const back = viewButton("then-replay", `Replay ${hm(t)}`);
      back.addEventListener("click", () => { pin(null); onReplay(Math.round(t)); scrollTo({ top: 0 }); });
      mid.append(back);
    }
    if (S.pinned === "g") { box.append(mid, x); return; }
  }
  const segs = r.kind === "headless" ? r.runs.flatMap((x) => x.segs) : r.segs;
  const tot = {};
  for (const s of segs) tot[s.state] = (tot[s.state] || 0) + (s.end - s.start);
  const liveT = Object.entries(tot).filter(([k]) => LIVE.has(k) || k === "done").reduce((a, [, v]) => a + v, 0) || 1;
  if (!served) mid.append(el("h2", null, r.kind === "headless" ? `Headless runs, ${r.runs.length} today` : r.name));
  mid.append(el("div", "meta", r.kind === "headless"
    ? `${apiCount(r)}${r.apiUsd !== null ? ` (${r.apiUsd})` : ""}, ${r.famCount.agy} agy runs, ${r.famCount.copilot} Copilot runs; up to ${r.maxN} at once`
    : [served ? null : r.title, r.repo, r.branch, [r.engine, r.account].filter(Boolean).join(", ")].filter(Boolean).join("  /  ")));
  if (!served && r.kind !== "headless") {
    const { state, since } = nowState(r);
    mid.append(el("div", "nowline", `${WORD[state]} ${ageWords(state, S.win.end - since)}`));
    if (S.density === "compact") addUnsaid(mid, r);
  }
  if (r.kind === "headless" && r.runs.length) {
    const ul = el("ul", "runs"), last = r.runs.toReversed(); // the latest to start first
    for (const u of last.slice(0, 6)) ul.append(el("li", null, `${u.title}, ${runEngine(u)}${runResult(u) ? `: ${runResult(u)}` : ""}`));
    if (last.length > 6) ul.append(el("li", null, `and ${last.length - 6} more`));
    mid.append(ul);
  }
  const bar = el("div", "spent");
  const keys = el("div", "keys");
  for (const k of ["working", "tool_wait", "lock_wait", "waiting_you", "error", "idle", "done"]) {
    if (!tot[k]) continue;
    const i = el("i"); i.style.width = (tot[k] / liveT * 100) + "%"; i.style.background = STATE_COLOR[k]; setTip(i, `${WORD[k]}: ${dur(tot[k])}`, { named: true }); // the words under the bar say it too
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
  openCard(row, t, x, "pointer");
}

// A row's card: what its session is on, its state and for how long, and
// under the pointer the moment there. It opens on hover and on keyboard focus
// and keeps to WCAG 2.2's 1.4.13: Escape shuts it with the pointer and the
// focus where they are, the pointer can move onto it (it touches its row and
// stands still while the pointer is near), and it stays until either leaves.
let card = null; // { key, x, by } while one is open; x is where it was hung, in the plot
let shutKey = null; // the row whose card Escape shut under the pointer: it stays shut until the pointer is elsewhere
let shutFocus = null; // the same for the row the keyboard is on: until the focus moves
const CARD_REACH = 130; // px along the row before the card follows
const LABEL_X = -12; // hung from the faces, a card starts at the plot's edge: under the name, or in Compact under the row's words
function openCard(row, t, x, by) {
  if (row?.key !== shutKey) shutKey = null;
  // From its face, a pinned stream opens none: all of it and more stands under the rows (fillDetail).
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
  let lx = L.labelW + card.x + 18;
  // With no room on that side it opens to the other; one hung from the faces only moves over, or it would lie on them.
  if (lx + tw > L.W - 8) lx = card.x === LABEL_X ? L.W - 8 - tw : L.labelW + card.x - tw - 18;
  const under = top + row.h, below = under + th <= L.foot;
  // In a window too low for it over or under its row it lies on the row: past the words there, unless that is on the pointer.
  if (!below && top < th && row.line) {
    const words = row.line.e.getBoundingClientRect(), left = root.getBoundingClientRect().left;
    const past = words.right - left + 12, at = L.labelW + card.x;
    if (lx < past && lx + tw > words.left - left && past + tw <= L.W - 8 && (card.x === LABEL_X || at < past || at > past + tw)) lx = past;
  }
  tip.style.left = Math.max(4, lx) + "px";
  tip.style.top = (below ? under : Math.max(0, top - th)) + "px";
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
  const key = focusedRow();
  const row = key && key !== shutFocus && L.rows.find((r) => r.key === key);
  shutKey = null;
  if (row) openCard(row, S.win.end, LABEL_X, "focus");
  else shutCard();
}
/** Make `next` the open card, or none; the lock's brings its flood with it. */
function hang(next) {
  const flood = (c) => c?.key === "g";
  const turns = flood(card) !== flood(next);
  const first = !card !== !next;
  card = next;
  tellShy();
  if (first) onEscape();
  if (turns) { S.dirtyOv = true; kick(); }
}
/** The card of whatever stream is under a still pointer now, unless the keyboard opened the one that shows: whether it did. */
function rehover() {
  if (!S.hover || card?.by === "focus") return false;
  hover(S.hover.x, S.hover.y);
  return true;
}
/** The open card again after the rows were rebuilt under it: its row's new words and place, or gone with its row. */
function refreshCard() {
  if (!card || rehover()) return;
  const row = L.rows.find((r) => r.key === card.key);
  if (!row || (card.by === "focus" && document.activeElement?.closest(".src")?.dataset.focus !== "src:" + card.key)) shutCard();
  else openCard(row, S.win.end, card.x, card.by);
}
/** Open `row`'s card from its face, `s`. */
function wireCard(s, row) {
  s.dataset.ownCard = ""; // which says what its line cuts, so no tooltip over it (tips.js)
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
  if (plot.contains(e.relatedTarget)) return;
  S.hover = null;
  cross.hidden = true;
  leaveCard();
});

/** Fill `box`, the card unless it says, with what `row` is now and was at `t`; false for a row with nothing to say. */
function tell(row, t, box = tip) {
  box.replaceChildren();
  const now = S.win.end;
  if (row?.kind === "river") {
    const r = row.ref, s = segAt(r.segs, Math.min(t, now - 1e-3));
    const { state, since, seg } = nowState(r);
    const task = taskOf(r);
    box.append(el("h4", null, r.orch ? r.holder : r.name));
    if (r.orch) box.append(el("div", null, "The orchestrator"));
    if (task) box.append(el("div", "on", task));
    box.append(el("div", "st " + stateClass(state), `${WORD[state]} ${ageWords(state, now - since)}`));
    if (s === seg) {
      if (s.note && state !== "ended") box.append(el("div", null, s.note));
      addEvents(box, r.events, t);
      if (S.density === "compact") addUnsaid(box, r);
      return true;
    }
    box.append(el("div", "then", `At ${hm(t)}`));
    if (r.orch) {
      const h = holderAt(r, t);
      box.append(el("div", "st", h ? `Held by ${h.name}` : "Nobody held it"));
      const near = r.handovers.find((ho) => Math.abs(xOf(ho.at) - xOf(t)) < 10);
      if (near) box.append(el("div", null, `Handed over at ${hm(near.at)}: ${near.from} to ${near.to}`));
    }
    if (s) {
      box.append(el("div", "st " + stateClass(s.state), WORD[s.state]));
      box.append(el("div", null, `${hm(s.start)} to ${hm(s.end)}, ${dur(s.end - s.start)}`));
      if (s.note && s.state !== "ended") box.append(el("div", null, s.note));
      if (s.state === "waiting_you") box.append(el("div", null, "The turn ended on a question."));
      if (s.source === "coarse") box.append(el("div", null, "Only start and end are known; idle time inside is not measured."));
    } else box.append(el("div", null, "Not started yet"));
    addEvents(box, r.events, t);
    return true;
  }
  if (row?.kind === "lane") {
    const run = row.ref.runs.find((u) => t >= u.span[0] - 30 && t <= u.span[1] + 30);
    if (!run) return false;
    box.append(el("h4", null, run.title || run.name));
    const s = segAt(run.segs, t);
    if (s) { box.append(el("div", "st", WORD[s.state])); box.append(el("div", null, `${hm(s.start)} to ${hm(s.end)}, ${dur(s.end - s.start)}`)); }
    box.append(el("div", null, `${runEngine(run)}, ${run.repo || "no repo"}; ran ${hm(run.span[0])} to ${hm(run.span[1])}`));
    const live = runLive(run), result = runResult(run);
    if (result && !live) box.append(el("div", null, `Result: ${result}`));
    if (run.job) box.append(el("div", null, `Spend: ${jobSpend(run.job, live) ?? "unknown"}`));
    addEvents(box, run.events, t);
    return true;
  }
  if (row?.kind === "headless") {
    const live = S.headless.runs.map((u) => [u, segAt(u.segs, Math.min(t, now - 1e-3))]).filter(([, s]) => s && LIVE.has(s.state));
    box.append(el("h4", null, live.length ? `${live.length} headless ${live.length === 1 ? "run" : "runs"}` : "No headless runs"));
    const by = {};
    for (const [, s] of live) by[s.state] = (by[s.state] || 0) + 1;
    const parts = Object.entries(by).map(([k, v]) => `${v} ${WORD[k].toLowerCase()}`);
    if (parts.length) box.append(el("div", "st", parts.join(", ")));
    const ul = el("ul");
    for (const [u, s] of live.slice(0, 7)) ul.append(el("li", null, `${u.title}, ${runEngine(u)}: ${WORD[s.state].toLowerCase()}`));
    if (live.length > 7) ul.append(el("li", null, `and ${live.length - 7} more`));
    box.append(ul);
    const fc = S.headless.famCount;
    box.append(el("div", "then", `Today: ${apiCount(S.headless)}, ${fc.agy} agy, ${fc.copilot} Copilot`));
    return true;
  }
  if (row?.kind === "gate") {
    const g = S.gate;
    const { holding, queued } = lockAt(g, t);
    const by = (h) => (h.owner ? (h.owner.kind === "run" ? h.owner.title : h.owner.name) : "an agent");
    const span = (h) => `${hm(h.start)} to ${h.open ? "now" : hm(h.end)}`;
    box.append(el("h4", null, "Heavy test lock"));
    if (holding.length > 1) {
      box.append(el("div", "st", `Held by ${holding.length} runs`));
      const ul = el("ul");
      for (const h of holding) ul.append(el("li", null, `${by(h)}, ${span(h)}`));
      box.append(ul);
    } else if (holding.length) {
      box.append(el("div", "st", `Held by ${by(holding[0])}`), el("div", null, span(holding[0])));
    } else box.append(el("div", "st", g.known ? "No run logged" : "No run logged yet: one shows once it ends"));
    box.append(el("div", null, queued ? `${queued} queued${g.known ? "" : " or running"}` : "Nobody queued"));
    if (g.peakAt) box.append(el("div", null, `Busiest at ${hm(g.peakAt)}: ${g.maxD} queued`));
    box.append(el("div", null, "Tests and builds share a few slots. The gold bands down the page show when runs waited for one: the stronger the gold, the more runs waited. In the lock's own row, each line is one run waiting."));
    box.append(el("div", null, "Runs by agy and Copilot show without a name; a plain flock is not logged."));
    return true;
  }
  return false;
}
/** What a compact row shows but does not write, for the card of the stream as it stands now, so the keyboard and a finger reach it too: how it ended, each ask, each long tool call, who handed over; the latest first. */
function addUnsaid(box, r) {
  const { state, seg } = nowState(r), end = state === "ended" ? endOf(r) : null;
  if (end && end.word !== WORD.ended) box.append(el("div", `st ${{ error: "err", red: "err", done: "done" }[end.tone] ?? ""}`, `${end.word} ${end.detail}`));
  const past = (kind) => r.segs.filter((s) => s.state === kind && s !== seg).toReversed();
  for (const [title, lines, most] of [
    ["Asked you", past("waiting_you").map((s) => `${hm(s.start)}, ${askLength(s)}`), 6],
    ["Handed over", (r.handovers ?? []).toReversed().map((h) => `${hm(h.at)}, ${h.from} to ${h.to}`), 3],
    ["Long tool calls", past("tool_wait").filter((s) => s.note).map((s) => `${hm(s.start)}, ${s.note}, ${dur(s.end - s.start)}`), 4],
  ]) {
    if (!lines.length) continue;
    box.append(el("div", "then", title));
    const ul = el("ul");
    for (const line of lines.slice(0, most)) ul.append(el("li", null, line));
    if (lines.length > most) ul.append(el("li", null, `and ${lines.length - most} more`));
    box.append(ul);
  }
}
const stateClass = (state) => ({ waiting_you: "needs", error: "err", done: "done" })[state] ?? "";
function addEvents(box, events, t) {
  const near = events.filter((e) => SHIPPED.has(e.kind) && Math.abs(xOf(e.at) - xOf(t)) < 8);
  if (!near.length) return;
  const ul = el("ul");
  const name = { commit: "Commit", push: "Push", pr_open: "PR opened", pr_merge: "PR merged", ci_red: "CI red" };
  for (const e of near.slice(0, 5)) ul.append(el("li", null, `${name[e.kind]} ${hm(e.at)}${e.label && !/repo$/.test(e.label) ? ", " + e.label : ""}`));
  box.append(ul);
}

// ---------------------------------------------------------------- view + input
function setView(t0, t1, keepRange) {
  const W0 = S.win.start, W1 = S.win.end, full = W1 - W0;
  let span = clamp(t1 - t0, 120, full * 1.12);
  const c = (t0 + t1) / 2;
  t0 = c - span / 2; t1 = c + span / 2;
  // Past now at most to where the names end: the now line never runs through one.
  const lo = W0 - full * .06, hi = W1 + Math.min(full * .06, span * .3);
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
const rangeBtns = controls.querySelectorAll(".ranges button");
function markRange(r) {
  S.range = r;
  for (const b of rangeBtns) b.setAttribute("aria-pressed", String(b.dataset.range === r));
}
/** From when to when range `r` runs, or null for a rush on a day without one. */
function spanOf(r) {
  const e = S.win.end;
  if (r === "rush") { const [a, b] = S.gate.rush ?? [], p = (b - a) * .12; return S.gate.rush ? [a - p, b + p] : null; }
  return r === "recent" ? [e - 7200, e] : [S.win.start, e];
}
function range(r) {
  const span = spanOf(r);
  if (span) setView(...span, true);
  markRange(r);
}
/** Show range `r`, picked by hand: the live rows fit the water it shows. */
function pickRange(r) {
  range(r);
  if (SIZES[S.density].water) glideTo(layout);
  kick();
}
for (const b of rangeBtns) b.addEventListener("click", () => pickRange(b.dataset.range));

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
  if (e.pointerType === "touch") return; // a finger covers a card: its tap opens the sheet
  S.hover = { x: e.offsetX, y: e.offsetY };
  hover(e.offsetX, e.offsetY);
});
const endPointer = (e) => {
  pointers.delete(e.pointerId);
  if (drag && !drag.pinch && drag.moved <= 3 && e.type === "pointerup") {
    const row = rowAt(e.offsetY);
    const t = clamp(tOf(e.offsetX), S.win.start, S.win.end);
    // The hours are a strip too thin for a finger: there the sheet of any stream replays its moment.
    if (row?.kind === "axis") { if (e.pointerType !== "touch") onReplay(Math.round(t)); }
    else {
      const key = row && (row.kind === "river" ? row.key : row.kind === "headless" || row.kind === "lane" ? "h" : row.kind === "gate" && served ? "g" : null);
      pin(key && key !== S.pinned ? key : null, { key: row?.key, t });
    }
  }
  if (!pointers.size) { drag = null; plot.classList.remove("is-dragging"); }
};
plot.addEventListener("pointerup", endPointer);
plot.addEventListener("pointercancel", endPointer);
plot.addEventListener("pointerleave", (e) => {
  if (tip.contains(e.relatedTarget)) return; // onto the card: it stays
  S.hover = null;
  hover(null);
});

const MOVES = new Set(["zoom-in", "zoom-out", "earlier", "later"]);
const held = new Set(); // those whose key is down
plot.setAttribute("aria-label", `Timeline. ${keyFor("zoom-in")} and ${keyFor("zoom-out")} zoom, as do Ctrl with the wheel and a pinch; ${keyFor("earlier")} and ${keyFor("later")} pan, drag to pan, click a river to pin it, Escape unpins, ${keyFor("whole-day")} shows the whole day.`);
// Capture, so W A S D pan and zoom here before the wall reads A as its Agents key.
document.addEventListener("keydown", (e) => {
  // The same open overlays the rooms' keys yield to.
  if (root.hidden || e.metaKey || e.ctrlKey || e.altKey || typingIn(e.target) || keyTaken(e) || document.querySelector(OVERLAYS)) return;
  const act = keyRow(e, "clock", "day")?.act;
  if (MOVES.has(act)) { held.add(act); kick(); e.preventDefault(); }
  else if (e.key === "Escape" && card) { shutKey = card.key; shutFocus = focusedRow(); hang(null); tip.hidden = true; e.preventDefault(); }
  else if (e.key === "Escape" && S.pinned) { pin(null); e.preventDefault(); }
  // On a radio group or a slider, Home is its first choice.
  else if (act === "whole-day" && !(e.key === "Home" && e.target.closest?.("[role=radiogroup], input"))) { pickRange("day"); e.preventDefault(); }
}, true);
document.addEventListener("keyup", (e) => held.delete(keyRow({ key: e.key }, "clock", "day")?.act));
addEventListener("blur", () => held.clear());
function keys(dt) {
  if (!held.size) return;
  const x = S.hover ? S.hover.x : L.plotW / 2;
  if (held.has("zoom-in")) zoomAt(Math.exp(-2.4 * dt), x);
  if (held.has("zoom-out")) zoomAt(Math.exp(2.4 * dt), x);
  const span = S.view.t1 - S.view.t0;
  if (held.has("earlier")) setView(S.view.t0 - span * 1.1 * dt, S.view.t1 - span * 1.1 * dt);
  if (held.has("later")) setView(S.view.t0 + span * 1.1 * dt, S.view.t1 + span * 1.1 * dt);
}

// ---------------------------------------------------------------- the one loop
let raf = 0, lastT = 0, clock = 7.3;
let covered = false; // a panel fills the window: nothing here can be seen
const idle = () => covered || resting();
function kick() { if (!raf && !idle() && !root.hidden && S.win) raf = requestAnimationFrame(frame); }
const perf = new URLSearchParams(location.search).has("perf") ? (window.__frames = []) : null;
// The frame probe: frame intervals and work per frame over the first PROBE_FRAMES after each opening.
const PROBE_FRAMES = 600;
let probe = null;
// The streams fill the window, so their water flows at up to 30 frames a second, where a screen asks for 60 to 165:
// shading that many pixels is what the view costs (#700). A move (a pan, a glide, a new hour) draws every frame.
const FLOW_MS = 1000 / 30;
let drewAt = 0;
function frame(ts) {
  raf = 0;
  const moving = !reduceMQ.matches;
  // A little early is on time: a 60 Hz screen then draws every second frame, not every third.
  const flowing = moving && !S.dirtyTex && !S.dirtyOv && !glide && !held.size;
  if (!flowing || ts - drewAt >= FLOW_MS - 4) draw(ts, moving);
  // A kick() during this frame (a held key moves the view) already asked for
  // the next one: never a second loop, and none once the Timeline or the page hides.
  if ((moving || held.size) && !root.hidden && !idle()) {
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
const rest = () => { if (idle()) { cancelAnimationFrame(raf); raf = 0; lastT = 0; } else kick(); };
document.addEventListener("visibilitychange", rest);
document.addEventListener("restchange", rest);
reduceMQ.addEventListener("change", kick);
// The Timeline's controls are taller under touchMQ: a pointer or width change across it lays the rows out again.
touchMQ.addEventListener("change", () => { if (S.win && !root.hidden) { layout(); kick(); } });
let rz = 0, wide = innerWidth;
function refit(ts) {
  if (!S.win || root.hidden) return;
  layout();
  if (served && wide !== innerWidth) clearSheet(); // a turned phone, not the browser's bar sliding away
  wide = innerWidth;
  if (!resting()) draw(ts, !reduceMQ.matches); // in this same frame: a canvas just resized is empty, and would blink while the window is dragged
  kick();
}
addEventListener("resize", () => { cancelAnimationFrame(rz); rz = requestAnimationFrame(refit); });
// A panel docked beside the streams (Ledger, Needs you) narrows them with no resize of the window. An observer runs
// just before the paint, so they fit in the very frame the panel moves. It watches a line of no height: the streams'
// own height, which a refit changes, would call it again.
const ruler = root.appendChild(el("div"));
new ResizeObserver(([e]) => {
  if (e.contentRect.width && Math.abs(e.contentRect.width - L.W) >= 1) refit(document.timeline.currentTime);
}).observe(ruler);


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
      // A refilled detail of another height changes the rows' room, or the sheet's.
      if (served) roomUnder(); else layout();
    }
  }
}

/** A panel covers the whole clock, or no longer does: its loop rests, then goes on from a fresh frame. */
function cover(on) {
  if (covered === on) return;
  covered = on;
  if (!on) S.dirtyOv = true;
  rest();
}

/** Open the clock: lay it out for the space it has now, and time its first frames. */
function show() {
  root.hidden = false;
  // Armed on every opening, even before the first day arrives: its first
  // frames are timed when they come.
  probe = { gaps: [], work: [], last: 0 };
  // The page's bar takes its calm shape with the room, before the day has arrived.
  if (!S.win) { frameIn(); bar?.slim(density() === "compact"); return; }
  layout();
  kick();
}

function hide() {
  root.hidden = true;
  document.body.classList.remove("streams-calm");
  controls.hidden = true;
  settle();
  bar?.slim(false);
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
  if (!S.win || root.hidden) return;
  glideTo(layout);
  kick();
}

return { update, show, hide, cover, repaint, resize, get shown() { return !root.hidden; }, get density() { return S.density; }, get escapeHeld() { return Boolean(card || S.pinned); } };
}
