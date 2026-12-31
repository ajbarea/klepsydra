// Pour's rules, its history and a solver, shared by the three mockups and by
// Node (make-boards.mjs). A jar is a list of liquids, bottom first.
// The model is always ahead of the picture: a tap counts at once, and each
// page draws the pours it is told of in its own time, so no tap waits.
(function (root) {
  const topRun = (jar) => {
    let n = 0;
    while (n < jar.length && jar[jar.length - 1 - n] === jar[jar.length - 1]) n++;
    return n;
  };
  const done = (jar, cap) => jar.length === cap && topRun(jar) === cap;
  /** How many units pour from `a` onto `b`: the whole top run, as much as fits. */
  function fits(jars, cap, a, b) {
    const A = jars[a], B = jars[b];
    if (a === b || !A?.length || !B || B.length >= cap || done(A, cap)) return 0;
    if (B.length && B[B.length - 1] !== A[A.length - 1]) return 0;
    return Math.min(topRun(A), cap - B.length);
  }
  const pour = (jars, cap, a, b) => {
    const n = fits(jars, cap, a, b), out = jars.map((j) => j.slice());
    for (let i = 0; i < n; i++) out[b].push(out[a].pop());
    return out;
  };
  const solved = (jars, cap) => jars.every((j) => !j.length || done(j, cap));
  /** Pours worth making: one that only moves a single-liquid jar into an empty one changes nothing. */
  function moves(jars, cap) {
    const out = [];
    const empty = jars.findIndex((j) => !j.length);
    for (let a = 0; a < jars.length; a++) for (let b = 0; b < jars.length; b++) {
      if (!fits(jars, cap, a, b)) continue;
      if (!jars[b].length && (b !== empty || topRun(jars[a]) === jars[a].length)) continue;
      out.push([a, b]);
    }
    return out;
  }
  const key = (jars) => jars.map((j) => j.join("")).sort().join("|");
  /** Runs that still have to go: each pour ends at most one of them, so no answer is shorter. */
  function least(jars) {
    let runs = 0;
    const kinds = new Set();
    for (const j of jars) j.forEach((c, i) => { kinds.add(c); if (!i || j[i - 1] !== c) runs++; });
    return runs - kinds.size;
  }
  /** A shortest answer as [[from, to]], null when there is none, undefined past `budget` boards. `rush` > 1 trades length for speed. */
  function solve(start, cap, budget = 4e5, rush = 1) {
    const heap = [], seen = new Map([[key(start), 0]]);
    let open = 0, tried = 0, f = 0;
    const put = (at, node) => { while (heap.length <= at) heap.push([]); heap[at].push(node); open++; };
    put(0, { jars: start, g: 0, from: null, move: null });
    while (open) {
      if (!heap[f]?.length) { f++; continue; }
      const node = heap[f].pop();
      open--;
      if (node.g > seen.get(key(node.jars))) continue;
      if (solved(node.jars, cap)) {
        const out = [];
        for (let n = node; n.move; n = n.from) out.unshift(n.move);
        return out;
      }
      if (++tried > budget) return undefined;
      for (const m of moves(node.jars, cap)) {
        const jars = pour(node.jars, cap, ...m), k = key(jars), g = node.g + 1;
        if (seen.has(k) && seen.get(k) <= g) continue;
        seen.set(k, g);
        const at = Math.round(g + rush * least(jars));
        put(at, { jars, g, from: node, move: m });
        if (at < f) f = at;
      }
    }
    return null;
  }

  /** One round: what is picked, each pour made, and an undo that also takes back a restart. */
  class Round {
    constructor(board, tell) {
      Object.assign(this, { board, cap: board.cap, tell, past: [], pours: 0, picked: -1 });
      this.jars = board.jars.map((j) => j.slice());
    }
    get solved() { return solved(this.jars, this.cap); }
    get stuck() { return !this.solved && !moves(this.jars, this.cap).length; }
    keep() { this.past.push({ jars: this.jars, pours: this.pours }); }
    tap(i) {
      if (this.solved) return;
      const p = this.picked;
      if (p === i) { this.picked = -1; this.tell({ kind: "drop", at: i }); return; }
      if (p >= 0 && fits(this.jars, this.cap, p, i)) { this.picked = -1; this.make(p, i); return; }
      if (!this.jars[i].length || done(this.jars[i], this.cap)) { this.tell({ kind: "no", at: i, from: p }); return; }
      this.picked = i;
      this.tell({ kind: "pick", at: i, was: p });
    }
    make(a, b, hint = false) {
      const n = fits(this.jars, this.cap, a, b), c = this.jars[a].at(-1);
      this.keep();
      this.jars = pour(this.jars, this.cap, a, b);
      this.pours++;
      this.tell({ kind: "pour", from: a, to: b, c, n, hint, full: done(this.jars[b], this.cap), solved: this.solved, stuck: this.stuck });
    }
    undo() {
      const was = this.past.pop();
      if (!was) return;
      Object.assign(this, was, { picked: -1 });
      this.tell({ kind: "set", why: "undo" });
    }
    restart() {
      if (!this.past.length) return;
      this.keep();
      Object.assign(this, { jars: this.board.jars.map((j) => j.slice()), pours: 0, picked: -1 });
      this.tell({ kind: "set", why: "restart" });
    }
    /** One safe pour, shown and made; from a board with no answer left it says so. */
    hint() {
      if (this.solved) return;
      const way = solve(this.jars, this.cap, 6e4, 2);
      if (!way?.length) { this.tell({ kind: "lost" }); return; }
      this.picked = -1;
      this.make(...way[0], true);
    }
  }
  const api = { topRun, done, fits, pour, solved, moves, solve, least, key, Round };
  root.Pour = api;
})(globalThis);
