// The water clock's model: the app's day view (history.rs: each
// session's states, long tool calls, commits and pushes, the heavy lock's
// runs, and PRs and red CI runs by branch) and the wall's cards, as one fleet day. Pure: no DOM,
// no clock of its own, so it tests under node.
import { terminalKnown, titlesTab } from "./end.js";

/** The hook's states as the clock draws them. */
const FROM_HOOK = { new: "idle", working: "working", needs_you: "waiting_you", done: "idle", error: "error", ended: "ended" };
/** A card's status where no day log covers a session yet. */
const FROM_CARD = { ...FROM_HOOK, silent: "idle" };
export const BUCKET_S = 300;
/** Quiet this long, and an agent is listed under Gone still. */
export const STILL_S = 3600;
/** States that win a folded bucket whenever they hold any of it: an ask, then an error. */
const LOUD = ["waiting_you", "error"];

/**
 * Paint `state` over [a, b) of the segments `segs` (sorted, end to end),
 * splitting what it covers; a span that is ended is left alone, and so is an
 * ask: whatever runs behind it, the agent waits on you until you answer (#974).
 */
export function paint(segs, a, b, state, note = "") {
  if (!(b > a)) return segs;
  const out = [];
  for (const s of segs) {
    if (s.end <= a || s.start >= b || s.state === "ended" || s.state === "waiting_you") {
      out.push(s);
      continue;
    }
    if (s.start < a) out.push({ ...s, end: a });
    out.push({ ...s, start: Math.max(s.start, a), end: Math.min(s.end, b), state, note });
    if (s.end > b) out.push({ ...s, start: b });
  }
  return merge(out);
}

/**
 * `segs` with an approved permission prompt ended where its tool began. The
 * hook may log the turn as working again only as that tool ends, so a tool that
 * began inside the ask and ended with it is what the ask was for, and its time
 * since is the tool's (duration_ms leaves the prompt out). Both may start in one
 * second, as when the window opens on a tool approved before it. A background
 * run ends when it likes, and "tool" may be the question itself.
 */
function approve(segs, from, to, note) {
  if (note === "tool") return segs;
  return segs.flatMap((s) =>
    s.state === "waiting_you" && s.start <= from && from < s.end && Math.abs(to - s.end) <= 1
      ? [...(s.start < from ? [{ ...s, end: from }] : []), { ...s, start: from, state: "working" }]
      : [s]);
}

/** Adjacent segments of one state and note as one. */
export function merge(segs) {
  const out = [];
  for (const s of segs) {
    if (!(s.end > s.start)) continue;
    const last = out.at(-1);
    if (last && last.state === s.state && last.note === s.note && last.end === s.start && last.source === s.source) last.end = s.end;
    else out.push({ ...s });
  }
  return out;
}

/**
 * A session's segments from its day log, from the window's start (or its first
 * state) to `end`. The last state has a second at the least, so a change of
 * this very second shows, as does one the PC wrote while a phone's clock runs
 * behind: a line ahead of `end` counts as one of just now.
 */
function segmentsOf(lanes, start, end) {
  let next = end - 1;
  const states = (lanes?.states ?? []).toReversed().map(([t, s]) => [(next = Math.min(t, next)), s]).reverse();
  const segs = [];
  states.forEach(([t, s], i) => {
    const to = i + 1 < states.length ? states[i + 1][0] : end;
    segs.push({ start: Math.max(t, start), end: Math.min(to, end), state: FROM_HOOK[s] ?? "idle", source: "log", note: "" });
  });
  return merge(segs);
}

/** Dollars as the wall shows them: cents under $10, dimes above. */
export function usdText(n) {
  return "$" + (n < 10 ? n.toFixed(2) : n.toFixed(1));
}

/** A headless job's spend: what it cost (`+` when only a floor), or so far while it runs; null when unknown. */
export function jobSpend(job, live) {
  if (typeof job?.usd !== "number") return null;
  // A job runs until its end line, whatever its session's lane last said.
  return live || job.state === "running" ? `${usdText(job.usd)} so far` : usdText(job.usd) + (job.partial ? "+" : "");
}

/**
 * The day's API jobs' spend in all, as text: `$x+` when any is still running,
 * only a floor, or not priced yet; null when none has a cost. `jobs` holds
 * each run's job, null for an agy or Copilot run.
 */
export function spendTotal(jobs) {
  const api = jobs.filter(Boolean);
  const priced = api.filter((j) => typeof j.usd === "number");
  if (!priced.length) return null;
  const floor = api.some((j) => typeof j.usd !== "number" || j.partial || j.state === "running");
  return usdText(priced.reduce((x, j) => x + j.usd, 0)) + (floor ? "+" : "");
}

/**
 * The headless row's right edge while runs are live (#784): a lone run by its
 * name, with its spend so far when it is a job that has one; several by their
 * count, with the API jobs' spend so far. `live` is each live run's title and
 * job; null when none is live.
 */
export function runsEdge(live) {
  if (!live.length) return null;
  const spend = live.map((r) => r.job?.usd).filter((u) => typeof u === "number");
  const sofar = spend.length ? `${usdText(spend.reduce((x, y) => x + y, 0))} so far` : null;
  if (live.length === 1) return { strong: live[0].title, detail: sofar ?? "live" };
  return { strong: String(live.length), detail: sofar ? `live, API jobs ${sofar}` : "live" };
}

/** `segs` with session `id`'s heavy-lock waits painted on, and an event for each. */
function lockWaits(segs, id, runsOf, queuedOf, end) {
  const events = [];
  for (const r of runsOf.get(id) ?? []) {
    if (r.hold > r.wait) {
      segs = paint(segs, r.wait, Math.min(r.hold, end), "lock_wait", "heavy lock");
      events.push({ at: r.wait, kind: "lock_wait", label: "heavy lock" });
    }
  }
  if (queuedOf.has(id)) {
    segs = paint(segs, queuedOf.get(id), end, "lock_wait", "heavy lock");
    events.push({ at: queuedOf.get(id), kind: "lock_wait", label: "heavy lock" });
  }
  return { segs, events };
}

/**
 * The fleet's day at `now` (epoch seconds): the app's `day` view and the
 * snapshot's `sessions` with their `cards` (model.js card(), same order or
 * keyed by id). Every session the window reaches becomes an agent in the
 * fleet-day schema the mockups were drawn from (docs/mockups/2026-12-01-water-clock/data/README.md).
 */
export function fleetDay(day, sessions, cards, now, tz, faceOf = null) {
  const end = now;
  const start = end - 24 * 3600;
  const cardOf = new Map(cards.map((c) => [c.id, c]));
  const sessionOf = new Map(sessions.map((s) => [s.session_id, s]));
  const logged = day?.sessions ?? {};
  const ids = new Set([...Object.keys(logged), ...sessions.map((s) => s.session_id)]);
  // Every agent has at least one span; a session whose first state came this
  // very second has none yet and waits in `pending`, which only needsYou reads.
  const agents = [];
  const pending = [];
  const runsOf = new Map();
  const taken = lockRuns(day?.lock, end);
  for (const r of taken) {
    if (!runsOf.has(r.sid)) runsOf.set(r.sid, []);
    runsOf.get(r.sid).push(r);
  }
  const queuedOf = new Map((day?.lock?.queued ?? []).map(([sid, t]) => [sid, t]));
  for (const id of ids) {
    const s = sessionOf.get(id);
    const lanes = logged[id];
    // Gone from the snapshot, a session is who the day log says it was:
    // its name, the face it wore, its engine, repo and pane. Ended
    // but still on the wall, it is too: the wall may already have handed its
    // face to another card.
    const who = !s || s.status === "ended" ? lanes?.who ?? null : null;
    const fromLog = who?.face && faceOf ? { ...faceOf(who.face, id), session: who.name ?? cardOf.get(id)?.session ?? null } : null;
    const c = (s ? fromLog ?? cardOf.get(id) : cardOf.get(id) ?? fromLog) ?? null;
    let segs = segmentsOf(lanes, start, end);
    // Before this session's first logged state, the card's own status since status_at (a real time).
    const at = typeof s?.status_at === "number" ? Math.min(Math.max(s.status_at, start), end) : null; // a phone's clock may run behind the PC's
    if (s && at !== null && at < end && (!segs.length || at < segs[0].start)) {
      const to = segs.length ? segs[0].start : end;
      segs = merge([{ start: at, end: to, state: FROM_CARD[s.status] ?? "idle", source: "card", note: "" }, ...segs]);
    }
    // The log is read again every few seconds: a card that changed since says it first, in the stream as in the pool.
    // An ask wins the second it shares with the log's last line. Silence is the wall's own guess, never news.
    const last = lanes?.states?.at(-1);
    // A later time with the state unchanged is none either: the hook moves it with each prompt and reason.
    const newer = last && at !== null && s.status !== "silent" && FROM_CARD[s.status] !== FROM_HOOK[last[1]]
      && (s.status_at > last[0] || (s.status_at === last[0] && s.status === "needs_you"));
    const from = Math.min(at, end - 1); // a change of this very second shows already
    if (newer) {
      const before = segs.filter((x) => x.start < from).map((x) => ({ ...x, end: Math.min(x.end, from) }));
      segs = merge([...before, { start: from, end, state: FROM_CARD[s.status] ?? "idle", source: "card", note: "" }]);
    }
    // Where it is now: its latest logged state (or the card's), so an ask
    // logged in this very second counts though its span has no length yet.
    const nowState = last && !newer
      ? { state: FROM_HOOK[last[1]] ?? "idle", since: Math.min(Math.max(last[0], start), end - 1) }
      : at !== null && s ? { state: FROM_CARD[s.status] ?? "idle", since: newer ? from : at } : null;
    if (!segs.length && !nowState) continue;
    for (const [from, to, note] of lanes?.tools ?? []) segs = paint(approve(segs, from, to, note), from, Math.min(to, end), "tool_wait", note);
    const waited = lockWaits(segs, id, runsOf, queuedOf, end);
    segs = waited.segs;
    const events = waited.events;
    for (const [t, s2] of lanes?.states ?? []) {
      if (t >= start && s2 === "working") events.push({ at: t, kind: "prompt", label: "turn" });
      if (t >= start && s2 === "error") events.push({ at: t, kind: "error", label: "error" });
    }
    for (const [t, kind, sha, repo] of lanes?.ships ?? []) events.push({ at: t, kind, label: repo ?? "", sha: sha ?? null });
    const activity = new Map();
    for (const e of events) if (e.kind === "prompt") activity.set(e.at - (e.at % BUCKET_S), (activity.get(e.at - (e.at % BUCKET_S)) ?? 0) + 1);
    (segs.length ? agents : pending).push({
      id,
      character: c?.name ?? null,
      title: c?.session ?? s?.name ?? who?.name ?? null,
      engine: s?.engine ?? who?.engine ?? (c ? "claude" : null),
      account: s?.account?.label ?? null,
      repo: s?.where?.repo ?? who?.repo ?? null,
      branch: s?.where?.branch ?? who?.branch ?? null,
      helperPlaces: s?.helper_places,
      portrait: c?.face ?? null,
      accent: c?.accent ?? null,
      // A terminal of its own (a pane, or a name Jump finds its tab by), for
      // every status alike: an agent of its own river; else a headless or
      // delegated run.
      role: Boolean(s?.tmux?.pane) || s?.in_pane === true || terminalKnown(s) || who?.pane === true || titlesTab(who) ? "agent" : "run",
      // It ran in the orchestrator's pane (the snapshot's flag, else the day log's).
      orchestrator: Boolean(who ? who.orch : s?.orchestrator),
      now: nowState,
      status: s?.status ?? null,
      jump: c?.jump ?? null,
      segments: segs,
      events: events.sort((a, b) => a.at - b.at),
      // Turns begun per 5 minutes: what the river's speed and width follow.
      activity: [...activity].sort((a, b) => a[0] - b[0]).map(([b, n]) => [b, n, n]),
    });
  }
  // Headless API jobs (#784), from headless.sh's lines: their config folder
  // runs no hooks, so most have no lane. A job whose session does have one
  // stays that one agent, marked a run and named for its job.
  const jobs = Array.isArray(day?.headless) ? day.headless : null;
  const byId = new Map(agents.map((a) => [a.id, a]));
  for (const j of jobs ?? []) {
    const job = {
      name: j.name,
      state: j.state,
      result: j.result ?? null,
      usd: typeof j.usd_micros === "number" ? j.usd_micros / 1e6 : null,
      // The cost is a floor (a resume that ended with no result).
      partial: j.usd_partial === true,
      end: typeof j.end === "number" ? j.end : null,
    };
    const lane = j.sid ? byId.get(j.sid) ?? pending.find((p) => p.id === j.sid) : null;
    if (lane) {
      Object.assign(lane, { role: "run", title: j.name, job, repo: lane.repo ?? j.repo ?? null, branch: lane.branch ?? j.branch ?? null });
      continue;
    }
    const from = Math.max(j.start, start);
    const to = j.end === null || j.end === undefined ? end : Math.min(j.end, end);
    if (!(to > from) && j.state !== "running") continue;
    const segs = [{ start: from, end: Math.max(to, from), state: "working", source: "job", note: "" }];
    if (to < end) segs.push({ start: to, end, state: "ended", source: "job", note: "" });
    const id = j.sid || `headless:${j.name}`;
    // Its heavy-lock waits, as a session's are drawn.
    const lock = lockWaits(merge(segs), id, runsOf, queuedOf, end);
    const run = {
      id,
      character: null,
      title: j.name,
      engine: "claude",
      account: "API",
      repo: j.repo ?? null,
      branch: j.branch ?? null,
      portrait: null,
      accent: null,
      role: "run",
      orchestrator: false,
      now: j.state === "running" ? { state: "working", since: from } : { state: "ended", since: to },
      status: null,
      jump: null,
      segments: lock.segs,
      events: lock.events,
      activity: [],
      job,
    };
    // A job started this very second has no span yet: it waits as a session would.
    (run.segments.length ? agents : pending).push(run);
    byId.set(id, run);
  }
  // A PR or a red CI run on a branch belongs to the session working there:
  // the latest to have started by then, else the first to start after. One whose
  // own branch it is comes before one whose subagent worked there, the rule of
  // agent_on in fleet/ci_watch.py. Of those, one that is still there goes before
  // one that has ended, and then an agent before a run: a job it hands out from
  // its branch starts later (#1185). A delegated job's own branch is only where
  // it was sent to look, so it gives way to a subagent's session too.
  const loose = [];
  const byStart = [...agents].sort((x, y) => x.segments[0].start - y.segments[0].start);
  const isOn = (repo, branch) => (p) => p.repo === repo && p.branch === branch;
  const isAgent = (a) => a.role === "agent";
  const sent = (a) => !isAgent(a) && ["agy", "copilot"].includes(a.engine);
  for (const [t, kind, repo, branch, pr] of day?.branch_ships ?? []) {
    if (!["pr_open", "pr_merge", "ci_red"].includes(kind)) continue;
    const own = byStart.filter(isOn(repo, branch));
    const list = own.some((a) => !sent(a)) ? own : byStart.filter((a) => own.includes(a) || a.helperPlaces?.some(isOn(repo, branch)));
    const begun = list.filter((a) => a.segments[0].start <= t);
    const there = begun.filter((a) => !a.segments.some((s) => s.state === "ended" && s.start <= t && s.end >= t));
    const on = there.findLast(isAgent) ?? there.at(-1) ?? begun.findLast(isAgent) ?? begun.at(-1) ?? list[0];
    const ev = { at: t, kind, label: repo, pr: pr ?? null };
    if (on) on.events.push(ev);
    else loose.push(ev);
  }
  for (const a of agents) a.events.sort((x, y) => x.at - y.at);
  const lock = { holds: [], waits: [], known: day?.lock?.live === true, size: day?.lock?.size ?? null };
  for (const r of taken) {
    lock.holds.push({ start: r.hold, end: r.end, agent_id: r.sid, target: "", slots: r.slots, open: r.open });
    if (r.hold > r.wait) lock.waits.push({ start: r.wait, end: r.hold, agent_id: r.sid, open: false });
  }
  for (const [sid, t] of day?.lock?.queued ?? []) lock.waits.push({ start: t, end, agent_id: sid, open: true });
  return {
    window: { start, end, tz: tz ?? null, generated_at: end },
    agents,
    pending,
    lock,
    loose,
    // Whether the day said which headless API jobs ran: false when it could not (no day yet, or an app too old to read them).
    jobsRead: jobs !== null,
    reviews: [],
    gaps: [
      "agy and Copilot runs on the heavy lock carry no session",
      "a session shows its card's state until its first logged change",
    ],
  };
}

/** The day log's lock runs: each that ended, then each still holding its slots (`open`, up to `end`). */
function lockRuns(lock, end) {
  return [
    ...(lock?.runs ?? []).map(([sid, wait, hold, to, slots]) => ({ sid, wait, hold, end: to, slots, open: false })),
    ...(lock?.held ?? []).map(([sid, wait, hold, slots]) => ({ sid, wait, hold, end, slots, open: true })),
  ];
}

/**
 * The heavy lock at `t`: who holds a slot, how many slots that takes, of how
 * many (null when no run has said), and how many runs wait. `known` is false
 * while some writer of the log tells of a run only once it ends.
 */
export function lockAt(lock, t) {
  const covers = (x) => x.start <= t && (t < x.end || (x.open && t === x.end));
  const holding = lock.holds.filter(covers);
  const slots = new Set(holding.flatMap((h) => h.slots));
  return { known: lock.known, holding, used: slots.size, size: Math.max(lock.size ?? 0, ...slots) || null, queued: lock.waits.filter(covers).length };
}

/** `lockAt`'s answer in the wall's words: never "free" nor "0 in use", which the log cannot say (a bare flock writes nothing). */
export function lockWords({ known, used, size, queued }) {
  if (!known) {
    return {
      word: used ? `${used} or more in use` : "Unknown",
      detail: queued ? `${queued} queued or running` : "a run shows once it ends",
    };
  }
  return { word: used ? `${used} of ${size} in use` : "No run logged", detail: queued ? `${queued} queued` : "nobody queued" };
}

/** Shipped totals over [t0, t1]: commits, PRs opened and merged, red CI runs. */
export function shipped(fd, t0, t1) {
  const n = { commit: 0, pr_open: 0, pr_merge: 0, ci_red: 0 };
  const count = (e) => {
    if (e.at >= t0 && e.at <= t1 && e.kind in n) n[e.kind] += 1;
  };
  for (const a of fd.agents) a.events.forEach(count);
  (fd.loose ?? []).forEach(count);
  return n;
}

/**
 * Short segments folded into 5-minute buckets, for a whole-day view where a
 * minute is under a pixel: a bucket crossed by three or more segments becomes
 * one, in the state that held most of it, unless an ask or an error held any
 * of it (an ask never folds away; an error shows unless an ask shares its bucket).
 */
export function fold(segs, bucket = BUCKET_S) {
  if (segs.length < 3) return segs;
  const out = [];
  let k = 0;
  const first = segs[0].start - (segs[0].start % bucket);
  for (let b0 = first; b0 < segs.at(-1).end; b0 += bucket) {
    const b1 = b0 + bucket;
    while (k < segs.length && segs[k].end <= b0) k += 1;
    const inside = [];
    for (let j = k; j < segs.length && segs[j].start < b1; j += 1) inside.push(segs[j]);
    const clip = (x) => ({ ...x, start: Math.max(x.start, b0), end: Math.min(x.end, b1) });
    if (inside.length < 3) {
      out.push(...inside.map(clip));
      continue;
    }
    const held = new Map();
    for (const x of inside.map(clip)) held.set(x.state, (held.get(x.state) ?? 0) + x.end - x.start);
    const loud = LOUD.find((st) => (held.get(st) ?? 0) > 0);
    const state = loud ?? [...held].sort((a, b) => b[1] - a[1])[0][0];
    const span = inside.map(clip);
    out.push({ start: span[0].start, end: span.at(-1).end, state, note: "", source: "folded", folded: inside.length });
  }
  return merge(out);
}

/** Agents quiet STILL_S or longer: done, idle or ended, with the time they went still. */
export function goneStill(fd, now) {
  const out = [];
  for (const a of fd.agents) {
    const last = a.segments.at(-1);
    if (!last || !["idle", "ended", "done"].includes(last.state)) continue;
    if (now - last.start < STILL_S) continue;
    out.push({ id: a.id, name: a.character ?? a.title ?? "Session", state: last.state, since: last.start, for: now - last.start });
  }
  return out.sort((a, b) => b.for - a.for);
}

/** Who waits on AJ at `now`, longest wait first, with the card's face and jump. */
export function needsYou(fd, now) {
  const out = [];
  for (const a of [...fd.agents, ...(fd.pending ?? [])]) {
    const seg = a.segments.find((x) => x.start <= now && now < x.end) ?? (a.segments.at(-1)?.end === now ? a.segments.at(-1) : null);
    // A span cut short by now has no length yet: the agent's latest state says it.
    const s = a.now && a.now.since <= now && (!seg || a.now.since >= seg.start) ? { state: a.now.state, start: a.now.since } : seg;
    if (s?.state !== "waiting_you") continue;
    out.push({ id: a.id, name: a.character ?? a.title ?? "Session", title: a.title, portrait: a.portrait, accent: a.accent, since: s.start, wait: now - s.start, jump: a.jump });
  }
  return out.sort((a, b) => b.wait - a.wait);
}

/**
 * The moment `?at=` names, as epoch seconds inside the window: HH:MM (the
 * latest such time at or before the window's end, in `tz`) or epoch seconds.
 * Null for anything else.
 */
export function replayAt(param, window, tz) {
  if (!param) return null;
  let t = null;
  if (/^\d{9,11}$/.test(param)) t = Number(param);
  const m = /^(\d{1,2}):(\d{2})$/.exec(param);
  if (m) {
    const h = Number(m[1]);
    const min = Number(m[2]);
    if (h > 23 || min > 59) return null;
    const parts = new Intl.DateTimeFormat("en-GB", { timeZone: tz || undefined, hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" })
      .formatToParts(new Date(window.end * 1000))
      .reduce((o, p) => ({ ...o, [p.type]: Number(p.value) }), {});
    const sinceMidnight = parts.hour * 3600 + parts.minute * 60 + parts.second;
    t = window.end - sinceMidnight + h * 3600 + min * 60;
    if (t > window.end) t -= 86400;
  }
  if (t === null || t < window.start || t > window.end) return null;
  return t;
}

/**
 * The day as it stood at `t`: every span cut there, events after it dropped.
 * `t` is held inside the window, so the window never ends before it starts;
 * the log reaches back 24 h from now, so a replay shows only [start, t].
 */
export function at(fd, t) {
  t = Math.min(Math.max(t, fd.window.start), fd.window.end);
  const cut = (segs) => segs.filter((s) => s.start < t).map((s) => (s.end > t ? { ...s, end: t } : s));
  return {
    ...fd,
    window: { ...fd.window, end: t },
    // `now` is the present's: a replay reads its moment from the cut spans.
    agents: fd.agents
      .map((a) => ({
        ...a,
        now: null,
        segments: cut(a.segments),
        events: a.events.filter((e) => e.at <= t),
        // Before a job's end, its final spend and result were not known yet.
        ...(a.job && (a.job.end === null || t < a.job.end) ? { job: { ...a.job, state: "running", result: null, usd: null } } : {}),
      }))
      .filter((a) => a.segments.length),
    pending: [],
    lock: {
      ...fd.lock,
      holds: fd.lock.holds.filter((h) => h.start < t).map((h) => ({ ...h, end: Math.min(h.end, t), open: h.open || h.end > t })),
      waits: fd.lock.waits.filter((w) => w.start < t).map((w) => ({ ...w, end: Math.min(w.end, t), open: w.open || w.end > t })),
    },
    loose: (fd.loose ?? []).filter((e) => e.at <= t),
  };
}

/**
 * The words over Today for `window` ({start, end}, epoch seconds) in `tz`:
 * the last 24 hours now, or the span a replay shows, with weekdays when it
 * crosses midnight, so it always reads forward.
 */
export function spanLabel(window, replaying, tz) {
  if (!replaying) return "The fleet's last 24 hours";
  const at = (opts) => new Intl.DateTimeFormat("en-GB", { timeZone: tz || undefined, ...opts });
  const hm = at({ hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  const day = at({ weekday: "short" });
  const ymd = at({ year: "numeric", month: "2-digit", day: "2-digit" });
  const [s, e] = [new Date(window.start * 1000), new Date(window.end * 1000)];
  if (ymd.format(s) === ymd.format(e)) return `The fleet from ${hm.format(s)} to ${hm.format(e)}`;
  return `The fleet from ${day.format(s)} ${hm.format(s)} to ${day.format(e)} ${hm.format(e)}`;
}

/**
 * The sample day (history.rs's shape) with every time moved by `by` seconds,
 * as the sample fleet's are, so the two share one clock: its end becomes now.
 */
export function shiftDay(day, by) {
  if (!day || typeof day !== "object") return day;
  const at = (xs, ...cols) => (xs ?? []).map((row) => row.map((v, i) => (cols.includes(i) && typeof v === "number" ? v + by : v)));
  const sessions = Object.fromEntries(
    // Times move; who the session was does not.
    Object.entries(day.sessions ?? {}).map(([id, l]) => [id, { ...l, states: at(l.states, 0), tools: at(l.tools, 0, 1), ships: at(l.ships, 0) }]),
  );
  return {
    ...day,
    start: day.start + by,
    end: day.end + by,
    sessions,
    lock: { ...day.lock, runs: at(day.lock?.runs, 1, 2, 3), queued: at(day.lock?.queued, 1), held: at(day.lock?.held, 1, 2) },
    branch_ships: at(day.branch_ships, 0),
    // Absent stays absent: a day with no job list reads as unknown, never as none.
    ...(Array.isArray(day.headless)
      ? { headless: day.headless.map((j) => ({ ...j, start: j.start + by, end: typeof j.end === "number" ? j.end + by : j.end })) }
      : {}),
  };
}
