// Pour's rules as the page needs them, free of the DOM (#1000): a tap counts at once and the picture follows, so no tap
// ever waits. The boards and the hints are the app's own engine's (src-tauri/fleet/src/pour.rs), whose rules these are too.
// A jar is a list of liquids, bottom first.
import { joined, readHints, withHint } from "./hints.js";

/** One word for a board: which jar stands where changes nothing. */
const key = (jars) => jars.map((j) => j.join("")).sort().join("|");
/** Units in a full jar (pour.rs CAP). */
export const CAP = 4;

/** How many units of the top liquid stand together. */
export function topRun(jar) {
  let n = 0;
  while (n < jar.length && jar.at(-1 - n) === jar.at(-1)) n += 1;
  return n;
}
/** Whether `jar` is full of one liquid, and so out of play. */
export const done = (jar) => topRun(jar) === CAP;
export const solved = (jars) => jars.every((j) => !j.length || done(j));

/** How many units a pour from jar `a` to jar `b` moves: the whole top run, as much as fits; 0 when it is no pour. */
export function fits(jars, a, b) {
  const [from, to] = [jars[a], jars[b]];
  if (a === b || !from.length || done(from) || (to.length && to.at(-1) !== from.at(-1))) return 0;
  return Math.min(topRun(from), CAP - to.length);
}
export function poured(jars, a, b) {
  const n = fits(jars, a, b);
  return jars.map((j, i) => (i === a ? j.slice(0, j.length - n) : i === b ? [...j, ...Array(n).fill(jars[a].at(-1))] : j));
}

/** Whether any pour can be made. */
export const pours = (jars) => jars.some((_, a) => jars.some((_, b) => fits(jars, a, b)));

/** Boards that count as next to nothing: a player who has them all behind them only pours to and fro. */
const FEW = 12;
/** Whether the board is lost and next to nothing is left to try: at most FEW boards can still be reached, and none is solved. */
export function stuck(jars) {
  const seen = new Set([key(jars)]);
  const next = [jars];
  for (const now of next) {
    if (solved(now)) return false;
    for (let a = 0; a < now.length; a += 1) {
      for (let b = 0; b < now.length; b += 1) {
        if (!fits(now, a, b)) continue;
        const then = poured(now, a, b);
        const k = key(then);
        if (seen.has(k)) continue;
        if (seen.size === FEW) return false;
        seen.add(k);
        next.push(then);
      }
    }
  }
  return true;
}

/** Whether `v` holds the liquids of the board `start`, wherever they stand: what is kept on the device is not trusted. */
const sameLiquids = (v, start) => Array.isArray(v) && v.length === start.length && v.every((j) => Array.isArray(j) && j.length <= CAP && j.every(Number.isInteger))
  && String(v.flat().sort()) === String(start.flat().sort());
/** The most steps back that are kept. */
const KEPT = 500;

/** The jars as they stand, in one word. */
const word = (jars) => jars.map((j) => j.join()).join("|");
/** The one pour that makes `b` of the jars `a`, or null. */
function pourOf(a, b) {
  const from = a.findIndex((j, i) => b[i].length < j.length);
  const to = a.findIndex((j, i) => b[i].length > j.length);
  return from >= 0 && to >= 0 && fits(a, from, to) && word(poured(a, from, to)) === word(b) ? [from, to] : null;
}
/**
 * The pours that made the board of `state` (a Round's) of its start, [[from, to]]: what was undone, or left by a restart or a way back, is not
 * among them. Null when the steps kept do not go back to the start.
 */
export function wayOf({ jars, pours: made, past }) {
  const ways = [];
  for (const [i, now] of [...past, { jars, pours: made }].entries()) {
    const was = past[i - 1];
    const pour = was && now.pours === was.pours + 1 ? pourOf(was.jars, now.jars) : null;
    if (pour) ways.push(ways[i - 1] && [...ways[i - 1], pour]);
    else if (now.pours === 0) ways.push([]);
    else ways.push(ways[past.slice(0, i).findLastIndex((p) => p.pours === now.pours && word(p.jars) === word(now.jars))]); // a way back to a good spot
  }
  return ways.at(-1) ?? null;
}
/** What a Round of `start` is once the pours `way` are made, and they solve it; null when they do not. */
export function played(start, way) {
  const past = [];
  let jars = start;
  for (const [a, b] of way) {
    if (!jars[a] || !jars[b] || !fits(jars, a, b)) return null;
    past.push({ jars, pours: past.length });
    jars = poured(jars, a, b);
  }
  return solved(jars) ? { jars, pours: way.length, past } : null;
}

/**
 * One board being played. Every change is one step that `undo` takes back, a restart and a way back too. `tell(event)` hears of
 * each: { kind: "pick" | "drop" | "no" | "pour" | "set", ... }. `saved` is what `state` gave earlier.
 */
export class Round {
  constructor(start, tell, saved = null) {
    this.start = start;
    this.tell = tell;
    this.picked = -1;
    this.offered = -1; // the jar a hint lifted: a tap on it follows the hint, and does not put it down
    const past = saved?.past;
    const good = sameLiquids(saved?.jars, start) && Array.isArray(past) && past.every((p) => sameLiquids(p?.jars, start) && Number.isInteger(p.pours));
    Object.assign(this, good ? { jars: saved.jars, pours: saved.pours | 0, past } : { jars: start, pours: 0, past: [] }, readHints(good ? saved : null));
  }
  get state() {
    return { jars: this.jars, pours: this.pours, hints: this.hints, shown: this.shown, past: this.past };
  }
  get solved() {
    return solved(this.jars);
  }
  get begun() {
    return this.pours > 0 || this.hints > 0; // a hint alone costs a medal: it can be begun again, too
  }
  #step(jars, pours, more = null) {
    this.past = [...this.past.slice(1 - KEPT), { jars: this.jars, pours: this.pours, ...more }];
    Object.assign(this, { jars, pours, picked: -1, offered: -1 });
  }
  /** Jar `i` is tapped: it is picked, put down, or poured into. */
  tap(i) {
    const was = this.picked;
    if (this.solved) return;
    const follows = this.offered === i && was === i;
    this.offered = -1;
    if (follows) this.tell({ kind: "pick", at: i, was: -1, shown: true });
    else if (was === i) this.down();
    else if (was >= 0 && fits(this.jars, was, i)) this.#pour(was, i);
    else if (!this.jars[i].length || done(this.jars[i])) this.tell({ kind: "no", at: i, from: was });
    else {
      this.picked = i;
      this.tell({ kind: "pick", at: i, was });
    }
  }
  /** A hint was given for the board as it stands. */
  hinted() {
    Object.assign(this, withHint(this, key(this.jars)));
  }
  /** Put the picked jar down, a hint's too. */
  down() {
    const at = this.picked;
    if (at < 0) return;
    this.picked = this.offered = -1;
    this.tell({ kind: "drop", at });
  }
  /** Pick jar `i` whatever was picked before: a hint's jar. */
  pick(i) {
    const was = this.picked === i ? -1 : this.picked;
    this.picked = this.offered = i;
    this.tell({ kind: "pick", at: i, was, shown: true });
  }
  #pour(from, to) {
    const n = fits(this.jars, from, to);
    const c = this.jars[from].at(-1);
    this.#step(poured(this.jars, from, to), this.pours + 1);
    this.tell({ kind: "pour", from, to, c, n, full: done(this.jars[to]), solved: this.solved });
  }
  get undoable() {
    return this.offered >= 0 || this.past.length > 0;
  }
  /** Take the last step back, and a picked jar down with it. A hint not yet followed is such a step. */
  undo() {
    if (this.offered >= 0) {
      this.down();
      return;
    }
    const last = this.past.at(-1);
    if (!last) return;
    this.past = this.past.slice(0, -1);
    Object.assign(this, { jars: last.jars, pours: last.pours, picked: -1, offered: -1 }, joined(readHints(last), this)); // a hint is not taken back with its pour, and one from before a restart is there again
    this.tell({ kind: "set", why: "undo" });
  }
  restart() {
    if (!this.begun) return;
    this.#step(this.start, 0, { hints: this.hints, shown: this.shown });
    Object.assign(this, readHints(null));
    this.tell({ kind: "set", why: "restart" });
  }
  /** Go back to the step `at` of the past, as a step of its own. */
  back(at) {
    const { jars, pours } = this.past[at];
    this.#step(jars, pours);
    this.tell({ kind: "set", why: "back" });
  }
}
