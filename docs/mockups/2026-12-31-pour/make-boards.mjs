// Deals boards at random, solves each, and keeps the ones asked for:
//   node make-boards.mjs > boards.js
import "./rules.js";


const { solve, moves } = globalThis.Pour;
const rng = (seed) => {
  let s = seed;
  return () => {
    s = (s + 0x6d2b79f5) | 0;
    let t = Math.imul(s ^ (s >>> 15), 1 | s);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
};
function deal(seed, kinds, empty, cap = 4) {
  const next = rng(seed), all = Array.from({ length: kinds * cap }, (_, i) => i % kinds);
  for (let i = all.length - 1; i > 0; i--) {
    const j = Math.floor(next() * (i + 1));
    [all[i], all[j]] = [all[j], all[i]];
  }
  return [...Array.from({ length: kinds }, (_, i) => all.slice(i * cap, i * cap + cap)), ...Array.from({ length: empty }, () => [])];
}
function find(name, kinds, empty, from, least, most) {
  for (let seed = from; ; seed++) {
    const jars = deal(seed, kinds, empty);
    if (jars.some((j) => j.length && j.every((c) => c === j[0])) || !moves(jars, 4).length) continue;
    const way = solve(jars, 4);
    if (way && way.length >= least && way.length <= most) return { name, cap: 4, seed, jars, best: way.length };
  }
}
const taught = [
  { name: "First", cap: 4, jars: [[0, 0], [0, 0]] },
  { name: "Second", cap: 4, jars: [[0, 0, 1, 1], [1, 1, 0, 0], []] },
  { name: "Third", cap: 4, jars: [[2, 0, 0, 1], [1, 2, 2, 0], [1, 1, 0, 2], []] },
].map((b) => ({ ...b, best: solve(b.jars, b.cap)?.length ?? null }));
const boards = [...taught, find("Easy", 4, 2, 100, 8, 9), find("Middle", 6, 2, 200, 14, 16), find("Hard", 8, 2, 300, 21, 30)];
if (boards.some((b) => !b.best)) throw new Error("a board has no answer");
process.stdout.write(`// Written by make-boards.mjs: each board was solved first.\nglobalThis.BOARDS = ${JSON.stringify(boards)};\n`);
