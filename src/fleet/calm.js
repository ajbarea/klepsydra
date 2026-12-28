// The calm Streams view (#1016), free of the DOM so it can be unit tested: how
// tall each row is, which density Auto shows, and what may speak at the now
// edge. clock.js draws it, in the app and on the phone wall.
import { resolveDensity } from "./density.js";

/**
 * Each density's rows, as [usual height, least height], and the strip along
 * the top of a row that holds its name, so the water under it never reaches
 * the letters. `still` is a finished session's row. At its usual size its
 * water keeps 24 px: Heer, Kong and Agrawala (CHI 2009) found small charts
 * read about as well down to there, and worse below. `base` is the strip's
 * line of text, down from the row's top.
 */
export const SIZES = {
  // PROTOTYPE (#1187): one line a stream, and never stretched. A finished row has no strip, so all of its 24 px are water.
  compact: { strip: 16, base: 12, names: 152, orchestrator: [56, 56], river: [40, 40], still: [24, 24], headless: [24, 24] },
  comfortable: { strip: 21, base: 15, orchestrator: [128, 78], river: [106, 68], still: [50, 38], headless: [60, 46] },
};
/** The hours along the top, and the gaps: under the pinned rows and after the last one. */
const AXIS_H = 30;
export const GAP_H = 6;
/** The hours' row: slimmer where rows are finger tall (`least`), so a phone on its side still shows three streams. */
export const axisSize = (least = 0) => (least ? 24 : AXIS_H);
/** The lock's canal, up from its row's foot: its top and its foot. */
export const CANAL = { top: 15, foot: 4 };

const LABEL_PAD = 4; // clear of a label on each side of an hour's words
/**
 * The words along the hours, [{x, text, midnight}]: each tick `{x, midnight,
 * time, day}` says its time, and midnight its date too. Where both do not fit
 * between the hours beside it, the plot's ends and `now` (the now label's
 * `{left, right}`, or null), midnight says the date alone, before any hour.
 * `wide(text)` is a text's width, `width` the plot's.
 */
export function axisLabels(ticks, width, now, wide) {
  const box = (t, text) => { const half = wide(text) / 2 + LABEL_PAD; return { x: t.x, text, midnight: t.midnight, left: t.x - half, right: t.x + half }; };
  const fits = (b, others) => b.left >= 0 && b.right <= width && others.every((o) => b.right <= o.left || b.left >= o.right);
  const taken = now ? [now] : [];
  const nights = ticks.filter((t) => t.midnight && fits(box(t, t.day), taken));
  const dates = nights.map((t) => box(t, t.day));
  const hours = ticks.filter((t) => !t.midnight).map((t) => box(t, t.time)).filter((b) => fits(b, [...taken, ...dates]));
  // With no hour beside it, a midnight needs no time to tell it from one.
  const both = nights.map((t, i) => {
    const b = box(t, `${t.time} ${t.day}`);
    return hours.length && fits(b, [...taken, ...hours, ...dates.filter((_, j) => j !== i)]) ? b : dates[i];
  });
  return [...hours, ...both].sort((a, b) => a.x - b.x).map(({ x, text, midnight }) => ({ x, text, midnight }));
}

const RISE_H = 5; // the flood's room with nobody queued: a past queue still shows as a ripple
const LEVEL_H = 9; // and a level more for each agent queued now
const LEVELS = 4;
/**
 * The lock row's height under a name strip of `strip` px: slim, and higher by a
 * level for each of the first few queued now. Where it takes a finger it is
 * `least` px and stays so, the flood drawn to fit: a phone on its side has no
 * room to spare.
 */
export const gateSize = (strip, queued, least = 0) => least || strip + RISE_H + Math.min(LEVELS, queued) * LEVEL_H + CANAL.top;

/**
 * The rows a day of `counts` takes at `density`, top to bottom: orchestrator
 * or not, sessions still open, ended ones, agents queued now. `least` is the
 * least a row that takes a tap may be.
 */
export function streamRows({ orch, open, ended, queued }, density, least = 0) {
  const z = SIZES[density];
  const row = (kind) => ({ kind, h: Math.max(least, z[kind][0]), min: Math.max(least, z[kind][1]) });
  return [
    { kind: "axis", h: axisSize(least) },
    { kind: "gate", h: gateSize(z.strip, queued, least) },
    ...(orch ? [row("orchestrator")] : []),
    { kind: "gap", h: GAP_H },
    ...Array.from({ length: open }, () => row("river")),
    ...Array.from({ length: ended }, () => row("still")),
    row("headless"),
    { kind: "gap", h: GAP_H },
  ];
}

/** How far a row grows past its usual height to fill a window: a finished stream stays thin, and live ones take the rest. */
const GROW = { orchestrator: 2.2, river: 2.6, still: 1.3, headless: 1.6 };
/** The most a `kind` of row grows to from `h`. */
export const mostOf = (kind, h, density) => (density === "compact" ? h : h * (GROW[kind] ?? 1.45));

/**
 * Share `room` px among `rows` by one scale: a row with a `min` shrinks to it
 * at the least and grows to its `max` at the most (1.45 times its height
 * unless it says). Rows held at an end leave the others what is left, the
 * way CSS flexible lengths are resolved. Past every least the rows are
 * taller than the room.
 */
export function shareRoom(rows, room) {
  let free = rows.filter((r) => r.min);
  const base = new Map(free.map((r) => [r, r.h]));
  let left = room - rows.filter((r) => !r.min).reduce((a, r) => a + r.h, 0);
  while (free.length) {
    const k = Math.max(0, left / free.reduce((a, r) => a + base.get(r), 0));
    let over = 0; // px the ends add (rows too short) or take away (too tall), in all
    for (const r of free) {
      const want = base.get(r) * k;
      r.h = Math.max(r.min, Math.min(r.max ?? base.get(r) * 1.45, want));
      over += r.h - want;
    }
    const held = Math.abs(over) < 1e-6 ? [] : free.filter((r) => (over > 0 ? r.h > base.get(r) * k : r.h < base.get(r) * k));
    if (!held.length) break;
    left -= held.reduce((a, r) => a + r.h, 0);
    free = free.filter((r) => !held.includes(r));
  }
  for (const r of base.keys()) r.h = Math.max(r.min, Math.floor(r.h));
}

/**
 * The density the streams wear in `room` px: the streams' saved `choice`,
 * and for Auto the cards' own rule (density.js): comfortable while every row
 * fits at its least, and back from compact only with room for one more live
 * stream, so a window dragged across the boundary changes it once.
 */
export const streamsDensity = (choice, shown, room, counts, least = 0) =>
  resolveDensity(choice, shown, (extra) =>
    streamRows({ ...counts, open: counts.open + extra }, "comfortable", least).reduce((a, r) => a + (r.min ?? r.h), 0) <= room);

/** Clear of a stream's own water and marks on each side, px. */
const WORDS_PAD = 12;
/** The least room, px, that holds a live stream's words beside its water; with less they stand over it, in a strip. */
export const LEAST_WORDS = 240;
/**
 * The empty parts of a row, [[from, to]] left to right in px, given what is
 * drawn on it (`busy`, spans as [from, to]) between `0` and `end`.
 */
export function emptyParts(busy, end) {
  const out = [];
  let x = 8;
  for (const [a, b] of [...busy].sort((p, q) => p[0] - q[0])) {
    if (a - WORDS_PAD > x) out.push([x, Math.min(a - WORDS_PAD, end)]);
    x = Math.max(x, b + WORDS_PAD);
  }
  if (end > x) out.push([x, end]);
  return out.filter(([a, b]) => b > a);
}
/** The part `wide` px of words take: the first that holds them whole, so they stand by the name, else the widest. */
export const partFor = (parts, wide) => parts.find(([a, b]) => b - a >= wide) ?? parts.reduce((m, p) => (!m || p[1] - p[0] > m[1] - m[0] ? p : m), null);

/** How a finished stream ended, from its last live state and what it shipped: { word, tone, at }, `at` the time of a pull request's own news. Never more than the day log says. */
export function endWord(last, ship) {
  if (last === "error") return { word: "API error", tone: "error" };
  if (last === "waiting_you") return { word: "Ended on a question", tone: "quiet" };
  const pr = ship.findLast((e) => ["pr_open", "pr_merge", "ci_red"].includes(e.kind));
  if (pr) return { ...{ pr_open: { word: "PR opened", tone: "quiet" }, pr_merge: { word: "PR merged", tone: "done" }, ci_red: { word: "CI red", tone: "red" } }[pr.kind], at: pr.at };
  return last === "idle" || last === "done" ? { word: "Done", tone: "done" } : { word: "Ended", tone: "quiet" };
}

/** A wait on the heavy lock longer than this speaks up. */
export const LONG_QUEUE_S = 1800;
const LOUD = { waiting_you: { word: "Asking you", tone: "needs" }, error: { word: "API error", tone: "error" } };
const QUIET = { working: "Working", tool_wait: "Waiting on a tool", idle: "Idle", lock_wait: "Queued" };
/**
 * What a stream says at the now edge after `age` s in `state`, or null: an ask,
 * an error or a long queue, always; its own state quietly where there is room
 * for it (`roomy`, the comfortable density) while it is live.
 */
export function edgeTag(state, age, roomy) {
  if (LOUD[state]) return { ...LOUD[state] };
  if (state === "lock_wait" && age > LONG_QUEUE_S) return { word: "Queued", tone: "queued" };
  return roomy && QUIET[state] ? { word: QUIET[state], tone: "quiet" } : null;
}
