// Escape's rules (#1000), for an answer at once. A stream is a list of squares, its head first, counted along the rows from
// the top left of a square board (src-tauri/fleet/src/escape.rs makes them). A tapped one runs out straight ahead and leaves
// if no other lies in its way. Leaving only opens room, so no tap that works is a mistake and no board can be lost.
import { joined, readHints, withHint } from "./hints.js";

/** The squares from `stream`'s head to the edge of a board `side` wide. */
export function wayOut(side, [head, neck]) {
  const [x, y] = [head % side, Math.floor(head / side)];
  const [dx, dy] = [x - (neck % side), y - Math.floor(neck / side)];
  const out = [];
  for (let [u, v] = [x + dx, y + dy]; u >= 0 && v >= 0 && u < side && v < side; [u, v] = [u + dx, v + dy]) out.push(v * side + u);
  return out;
}
/** For each stream, those that lie in its way, the nearest first. */
export function inTheWay({ side, streams }) {
  const on = new Map(streams.flatMap((s, i) => s.map((at) => [at, i])));
  return streams.map((s) => [...new Set(wayOut(side, s).filter((at) => on.has(at)).map((at) => on.get(at)))]);
}

/** Of the streams not in `gone`, the one beside `i` toward `dx`,`dy`: the first met going straight from any of its squares, the least way off, from its head on. Where none is met, the nearest head that way; -1: there is none. */
export function beside(board, gone, i, dx, dy) {
  const { side, streams } = board;
  const on = new Map(streams.flatMap((s, k) => (k === i || gone.includes(k) ? [] : s.map((at) => [at, k]))));
  let [best, least] = [-1, Infinity];
  for (const at of streams[i]) {
    for (let [x, y, far] = [(at % side) + dx, Math.floor(at / side) + dy, 1]; far < least && x >= 0 && y >= 0 && x < side && y < side; [x, y, far] = [x + dx, y + dy, far + 1]) {
      const k = on.get(y * side + x);
      if (k !== undefined) [best, least] = [k, far];
    }
  }
  return best < 0 ? nearest(board, gone, i, dx, dy) : best;
}

/** Of the streams not in `gone`, the one whose head is nearest to that of `i`, straight ahead of `dx`,`dy` before aside; whichever way with none. -1: there is none. */
export function nearest({ side, streams }, gone, i, dx = 0, dy = 0) {
  const [x, y] = [streams[i][0] % side, Math.floor(streams[i][0] / side)];
  let [best, least] = [-1, Infinity];
  streams.forEach(([head], k) => {
    if (k === i || gone.includes(k)) return;
    const [u, v] = [(head % side) - x, Math.floor(head / side) - y];
    const ahead = u * dx + v * dy;
    if ((dx || dy) && ahead <= 0) return;
    const far = dx || dy ? ahead + 2.5 * Math.abs(u * dy + v * dx) : Math.hypot(u, v);
    if (far < least) [best, least] = [k, far];
  });
  return best;
}

/** The most steps back that are kept. */
const KEPT = 200;

/**
 * One board being played: `gone` holds the streams that left, in their order. Every change is one step that `undo` takes back.
 * `tell(event)` hears of each: { kind: "leave" | "bump" | "flood" | "set", ... }. `saved` is what `state` gave earlier.
 */
export class Escape {
  constructor(board, tell, saved = null) {
    this.board = board;
    this.tell = tell;
    this.before = inTheWay(board);
    Object.assign(this, { gone: [], past: [] }, readHints(null));
    /** Whether `v` is an order the streams can have left in: what is kept on the device is not trusted. */
    const order = (v) => {
      if (!Array.isArray(v)) return false;
      const left = new Set();
      return v.every((i) => Number.isInteger(i) && !left.has(i) && this.before[i]?.every((j) => left.has(j)) && left.add(i));
    };
    const past = Array.isArray(saved?.past) && saved.past.map((p) => (Array.isArray(p) ? { gone: p } : p)); // a step was its streams alone before #1314
    if (order(saved?.gone) && past && past.every((p) => order(p?.gone))) Object.assign(this, { gone: saved.gone, past: past.slice(-KEPT) }, readHints(saved));
  }
  /** `freed` is for who reads it without the board. */
  get state() {
    return { gone: this.gone, past: this.past, hints: this.hints, shown: this.shown, freed: this.solved };
  }
  /** Whether the marked stream is free. The others may still be sent off. */
  get solved() {
    return this.gone.includes(this.board.marked);
  }
  get empty() {
    return this.gone.length === this.board.streams.length;
  }
  /** How many streams it took to free the marked one, itself too; 0 while it is not free. */
  get sent() {
    return this.gone.indexOf(this.board.marked) + 1;
  }
  /** How many streams count: once the marked one is free, no more do. */
  get moves() {
    return this.solved ? this.sent : this.gone.length;
  }
  get begun() {
    return this.gone.length > 0 || this.hints > 0; // a hint alone costs a medal: it can be begun again, too
  }
  get undoable() {
    return this.past.length > 0;
  }
  /** The streams still in the way of `i`, the nearest first. */
  blocks(i) {
    return this.before[i].filter((j) => !this.gone.includes(j));
  }
  /** The stream a hint shows: one that can leave and has to before the marked one can; -1 once that is free. */
  first() {
    if (this.solved) return -1;
    let at = this.board.marked;
    for (let next = at; next !== undefined; [next] = this.blocks(at)) at = next;
    return at;
  }
  /** Where the keys go on from `i`, which has left: the nearest of those that it was the last to hold back, else the nearest there is. */
  after(i) {
    const held = this.board.streams.flatMap((_, k) => (!this.gone.includes(k) && this.before[k].includes(i) && !this.blocks(k).length ? [] : [k]));
    const freed = nearest(this.board, held, i);
    return freed < 0 ? nearest(this.board, this.gone, i) : freed;
  }
  tap(i) {
    if (this.gone.includes(i)) return;
    const [by] = this.blocks(i);
    if (by !== undefined) {
      this.tell({ kind: "bump", at: i, by });
      return;
    }
    const was = this.solved;
    this.#step([...this.gone, i]);
    this.tell({ kind: "leave", at: i, freed: this.solved && !was });
  }
  /** Send off all that are left, each after those in its way, as one step. */
  flood() {
    const gone = [...this.gone];
    const all = [];
    const go = (i) => {
      if (gone.includes(i)) return;
      const by = this.before[i].filter((j) => !gone.includes(j));
      by.forEach(go);
      gone.push(i);
      all.push({ at: i, by });
    };
    this.board.streams.forEach((_, i) => go(i));
    if (!all.length) return;
    const was = this.solved;
    this.#step(gone);
    this.tell({ kind: "flood", all, freed: !was });
  }
  /** A hint showed stream `i`. */
  hinted(i) {
    Object.assign(this, withHint(this, i));
  }
  #step(gone, more = null) {
    this.past = [...this.past.slice(1 - KEPT), { gone: this.gone, ...more }];
    this.gone = gone;
  }
  undo() {
    if (!this.past.length) return;
    const last = this.past.at(-1);
    Object.assign(this, { gone: last.gone, past: this.past.slice(0, -1) }, joined(readHints(last), this)); // a hint is not taken back with its stream, and one from before a restart is there again
    this.tell({ kind: "set", why: "undo" });
  }
  restart() {
    if (!this.begun) return;
    this.#step([], { hints: this.hints, shown: this.shown });
    Object.assign(this, readHints(null));
    this.tell({ kind: "set", why: "restart" });
  }
}
