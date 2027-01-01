// Escape's picture (#1000): a dark basin full of bent streams. A tapped one runs out ahead of its head, its body
// following it round every bend, and off to the sea; one that is blocked runs up to what stops it and slips back. The
// marked one, set free, comes up again as a spring beside who waits for it.
// Frames are asked for only while something moves, and the picture follows the rules (escape-rules.js), never the other way.
import { wayOut } from "./escape-rules.js";
import { LANDS_S, beats, much } from "./finish.js";

const TAU = Math.PI * 2;
const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
const mix = (a, b, t) => a + (b - a) * t;
/** The waters: neighbors never share one. The marked stream has a color, a symbol and an edge of its own. */
const WATERS = [
  { color: "#3f7fcf", deep: "#173a6b", lit: "#8fc0ff" }, // raw-ok: a stream's own colors, in every palette
  { color: "#2f9d92", deep: "#0f4a45", lit: "#8ee8da" }, // raw-ok: a stream's own colors, in every palette
  { color: "#6a6fc9", deep: "#2b2e6b", lit: "#b9bcff" }, // raw-ok: a stream's own colors, in every palette
  { color: "#93a7b8", deep: "#3a4a59", lit: "#dfeaf3" }, // raw-ok: a stream's own colors, in every palette
];
export const MARKED = { color: "#f2c758", deep: "#a87a1c", lit: "#ffe7a1", ink: "#3a2500" }; // raw-ok: the marked stream's own colors, in every palette
/** The clay by scheme: the rim's line, its face and its wave scroll. */
const CLAY = {
  dark: { line: "#c4845c", face: "#241b16", scroll: "#8f6247" }, // raw-ok: painted clay, a picture and not a surface of the app
  light: { line: "#8a5534", face: "#d8c3b0", scroll: "#8d6b54" }, // raw-ok: painted clay, a picture and not a surface of the app
};
const GLAZE = "#0d0b09"; // raw-ok: the glaze inside the basin, in every palette
const CHALK = "#fff3dc"; // raw-ok: chalk on the glaze, in every palette
const SILVER = { deep: "#4a5a66", lit: "#d6e4ee" }; // raw-ok: the silver of a coin, in every palette
/** Where the dolphins of one side rest: the angle, and how far out in half widths of the head. */
const COIN = [[-0.42, 1.62], [0.42, 1.62]];
const SPEED = 30; // squares a second, once it runs
const BUMP_S = 0.34;
/** A blocked stream meets what stops it this many seconds after it set out. */
export const MEETS_S = BUMP_S * 0.5 ** (1 / 0.7);
const WAVE_S = 0.13; // when all go, each waits this long for the one in its way
const SPRING_S = 1.4;
/** Seconds the show over the board takes, and an Olympian's. */
const FETE_S = 1.9;
const LEAPS_S = 2.9;
/** How high the sea comes up in the basin, as a share of the board: it grows with the medal. */
const SEA = { bronze: 0.2, silver: 0.28, gold: 0.38, olympian: 0.52 };
/** An Olympian's dolphins: when each leaps, and from where to where, in widths of the board; how high over the sea. Side by side, never two through one place in a second: they are bright, and the night behind them is dark (WCAG 2.3.1). */
const LEAPS = [[0.55, 0.05, 0.4, 0.3], [0.8, 0.95, 0.6, 0.34], [1.3, 0.34, 0.04, 0.33], [1.55, 0.66, 0.96, 0.3], [1.85, 0.32, 0.7, 0.4]];
const LEAP_S = 1.05;
const DEEP = 0.14; // how far under the sea's face a leap begins and ends
const BEND = 0.46; // how early a stream turns before a corner, in squares
const HEAD = 0.62; // the head's length, in squares
const LIGHT = [-0.6, -0.8]; // where the light comes from

/** A leaping dolphin, the marked stream's sign, in a 24 by 24 box round 0,0: the spring of Syracuse has them on its coins. */
const DOLPHIN = typeof Path2D === "undefined" ? null : new Path2D("M-11 6.5C-9.5-3-3-8.5 3.5-7.6 4-10 6-11.4 8.4-11.6 7.4-9.8 7.3-8.2 7.7-6.4 10-4.6 11-2 11.4 1.6 9.6.4 8 .1 6.2.4 6.4 2.4 5.6 4.2 3.8 5.6 3.8 3.6 3 2 1.6 1-2.4 1-5.6 3-7.4 6.4-6.6 8-6.6 9.6-7.4 11.4-8.6 9.8-9.8 9-11.4 9-12.4 9-13 9.4-13.6 10-13.2 8.4-12.4 7.2-11 6.5Z");
/** Draw the sign `size` px wide round x,y. */
export function drawSign(g, x, y, size, ink = MARKED.ink) {
  g.save();
  g.translate(x, y);
  g.scale(size / 26, size / 26);
  g.fillStyle = ink;
  g.fill(DOLPHIN);
  g.restore();
}

/**
 * A water for each stream but the marked one, so that no two that touch share one. Streams that touch make a flat map, for which four
 * are always enough; the one with the fewest left to choose from has its turn first, and a choice that leads nowhere is taken back.
 */
export function waters({ side, streams, marked }) {
  const on = new Map(streams.flatMap((s, i) => s.map((at) => [at, i])));
  const near = streams.map((s, i) => new Set(s.flatMap((at) => [at % side ? at - 1 : -1, at % side < side - 1 ? at + 1 : -1, at - side, at + side]).map((at) => on.get(at)).filter((k) => k !== undefined && k !== i && k !== marked)));
  const got = streams.map((_, i) => (i === marked ? 0 : -1));
  const free = (i) => WATERS.map((_, k) => (k + i) % WATERS.length).filter((k) => [...near[i]].every((j) => got[j] !== k));
  const fill = () => {
    let [at, best] = [-1, null];
    got.forEach((k, i) => {
      if (k >= 0) return;
      const can = free(i);
      if (!best || can.length < best.length || (can.length === best.length && near[i].size > near[at].size)) [at, best] = [i, can];
    });
    if (!best) return true;
    for (const k of best) {
      got[at] = k;
      if (fill()) return true;
    }
    got[at] = -1;
    return false;
  };
  fill();
  return got;
}

/** `still()` says whether motion is off, `marks()` whether the marked stream shows its sign, `light()` whether the page is light. */
export function createEscapeScene(canvas, { still, marks, light, beat }) {
  const out = canvas.getContext("2d");
  let g = out; // where the hand draws: the canvas, or the layer of what rests
  const rest = document.createElement("canvas");
  let stale = true; // the layer has to be drawn again
  let board = null;
  let tone = [];
  let ways = []; // each stream's points from its tail to its head, then on past the edge
  let state = []; // of each stream: { gone, wait, on, run, hit, bump, far, shake }
  let box = { x: 0, y: 0, c: 0 }; // the basin's corner and a square's side
  let rim = 0;
  let dpr = 1;
  let reach = 0; // squares from the head to where nothing is seen any more
  let shown = -1; // the stream that is looked at
  let told = false; // its way out is shown too
  let met = -1; // the stream that was last stopped: with no other way shown, its own is, up to what stopped it
  let focus = -1;
  let aim = -1; // the stream a hint points at
  let last = 0;
  let drops = [];
  let spring = -1; // seconds since the marked stream came up as a spring; -1 while it has not
  let well = null; // where it comes up: { x, y, r }, the middle and half the width of who waits
  let gold = false;
  let fete = -1; // seconds since the marked stream ran over the rim; -1 before that
  let freed = null; // { medal }: the next time it does, it is for the board
  let pass = null; // the beats of the show

  const middle = (at) => [box.x + ((at % board.side) + 0.5) * box.c, box.y + (Math.floor(at / board.side) + 0.5) * box.c];
  function lines() {
    ways = board.streams.map((s) => {
      const pts = s.toReversed().map(middle);
      const [hx, hy] = pts.at(-1);
      const [nx, ny] = pts.at(-2);
      return [...pts, [hx + (hx - nx) * reach, hy + (hy - ny) * reach]];
    });
  }
  /** The point `d` squares from the tail of stream `i`, bends rounded, past the edge too. */
  function spot(i, d) {
    const pts = ways[i];
    const n = pts.length - 2; // whole squares from the tail to the head
    const on = (u) => {
      const k = Math.min(Math.floor(u), n);
      const f = k === n ? (u - n) / reach : u - k;
      return [mix(pts[k][0], pts[k + 1][0], f), mix(pts[k][1], pts[k + 1][1], f)];
    };
    const k = Math.round(d);
    if (k < 1 || k >= n || Math.abs(d - k) >= BEND) return on(d);
    const [a, b, f] = [on(k - BEND), on(k + BEND), (d - k + BEND) / (2 * BEND)];
    return [0, 1].map((x) => (1 - f) ** 2 * a[x] + 2 * f * (1 - f) * pts[k][x] + f * f * b[x]);
  }
  /** Points along stream `i` from `a` to `b` squares, each with the way across it. */
  function along(i, a, b) {
    const many = Math.max(2, Math.ceil((b - a) * 9));
    const pts = Array.from({ length: many + 1 }, (_, k) => {
      const d = mix(a, b, k / many);
      return { d, p: spot(i, d) };
    });
    pts.forEach((q, k) => {
      const [u, v] = [pts[Math.max(0, k - 1)].p, pts[Math.min(many, k + 1)].p];
      const len = Math.hypot(v[0] - u[0], v[1] - u[1]) || 1;
      q.n = [-(v[1] - u[1]) / len, (v[0] - u[0]) / len];
    });
    return pts;
  }
  /** Half the width of a stream at `d`: it swells from its spring `a`, runs even, and ends in a head that points ahead. */
  function half(d, a, tip) {
    const left = tip - d;
    return (left < HEAD ? 0.43 * (left / HEAD) ** 0.8 : 0.17 + 0.11 * clamp((d - a) / 0.9) ** 0.5 + 0.012 * Math.sin(d * 5)) * box.c;
  }
  const beside = (q, w) => [q.p[0] + q.n[0] * w, q.p[1] + q.n[1] * w];
  /** The outline of a stream, `more` px wider on each side. */
  function outline(pts, a, tip, more = 0) {
    g.beginPath();
    const [x, y] = pts[0].p;
    const t = Math.atan2(pts[0].n[1], pts[0].n[0]);
    g.arc(x, y, half(pts[0].d, a, tip) + more, t, t + Math.PI);
    for (const q of pts) g.lineTo(...beside(q, -half(q.d, a, tip) - more));
    for (const q of pts.toReversed()) g.lineTo(...beside(q, half(q.d, a, tip) + more));
    g.closePath();
  }
  /** Light on the bank that faces it (`to` 1), or shade on the one that does not (-1): a band as wide as the bank faces that way. */
  function bank(pts, a, tip, to, ink) {
    g.fillStyle = ink;
    for (const k of [1, -1]) {
      const band = pts.map((q) => {
        const w = half(q.d, a, tip);
        const face = clamp(to * k * (q.n[0] * LIGHT[0] + q.n[1] * LIGHT[1]));
        return [beside(q, k * w), beside(q, k * w * (1 - 0.5 * face))];
      });
      g.beginPath();
      for (const [p] of band) g.lineTo(...p);
      for (const [, p] of band.toReversed()) g.lineTo(...p);
      g.closePath();
      g.fill();
    }
  }

  /** The rim's inner line, `by` px further out. */
  function inner(by = 0) {
    const [w, m] = [box.c * board.side, Math.max(2, box.c * 0.06) + by];
    g.roundRect(box.x - m, box.y - m, w + 2 * m, w + 2 * m, box.c * 0.3);
  }
  /** The basin: glaze inside, and round it a rim of clay with a running wave, the sea as Greek potters drew it. */
  function drawBasin() {
    const { x, y, c } = box;
    const w = c * board.side;
    const { line, face, scroll } = CLAY[light() ? "light" : "dark"];
    g.lineWidth = Math.max(1.5, rim * 0.09);
    g.strokeStyle = line;
    g.fillStyle = face;
    g.beginPath();
    g.roundRect(x - rim, y - rim, w + 2 * rim, w + 2 * rim, rim * 1.1);
    g.fill();
    g.stroke();
    // One wave after another along each side, whole ones only.
    const long = w - rim * 0.2;
    const many = Math.max(4, Math.round(long / (rim * 1.05)));
    const s = long / many;
    g.strokeStyle = scroll;
    g.lineWidth = Math.max(1, rim * 0.11);
    g.lineCap = "round";
    for (let k = 0; k < 4; k += 1) {
      g.save();
      g.translate(x + w / 2, y + w / 2);
      g.rotate((k * TAU) / 4);
      g.translate(-long / 2, -w / 2 - rim * 0.52);
      g.beginPath();
      for (let i = 0; i < many; i += 1) {
        const at = (i + 0.5) * s;
        g.moveTo(at - s * 0.5, rim * 0.26);
        g.bezierCurveTo(at - s * 0.1, rim * 0.26, at - s * 0.2, -rim * 0.26, at + s * 0.15, -rim * 0.26);
        g.bezierCurveTo(at + s * 0.42, -rim * 0.26, at + s * 0.38, rim * 0.12, at + s * 0.1, rim * 0.08);
      }
      g.stroke();
      g.restore();
    }
    // A boss at each corner, as a potter hides where two bands meet.
    g.fillStyle = scroll;
    for (const [cx, cy] of [x - rim * 0.42, x + w + rim * 0.42].flatMap((u) => [y - rim * 0.42, y + w + rim * 0.42].map((v) => [u, v]))) {
      g.beginPath();
      g.arc(cx, cy, rim * 0.13, 0, TAU);
      g.fill();
      g.beginPath();
      g.arc(cx, cy, rim * 0.3, 0, TAU);
      g.stroke();
    }
    g.fillStyle = GLAZE;
    g.strokeStyle = line;
    g.lineWidth = Math.max(1, rim * 0.07);
    g.beginPath();
    inner();
    g.fill();
    g.stroke();
    g.fillStyle = line;
    g.globalAlpha = 0.3;
    g.beginPath();
    for (let k = 0; k < board.side ** 2; k += 1) {
      const [px, py] = middle(k);
      g.moveTo(px + c * 0.035, py);
      g.arc(px, py, Math.max(0.8, c * 0.035), 0, TAU);
    }
    g.fill();
    g.globalAlpha = 1;
  }

  /** Where stream `i` would run: dots to the edge, or to the one that stops it, which gets a cross. */
  function drawWay(i) {
    const way = wayOut(board.side, board.streams[i]);
    const on = new Set(board.streams.flatMap((s, k) => (state[k].gone ? [] : s)));
    const stop = way.findIndex((sq) => on.has(sq));
    const [hx, hy] = middle(board.streams[i][0]);
    const [nx, ny] = middle(board.streams[i][1]);
    const [dx, dy] = [(hx - nx) / box.c, (hy - ny) / box.c];
    g.fillStyle = CHALK;
    for (const sq of stop < 0 ? way : way.slice(0, stop)) {
      const [px, py] = middle(sq);
      for (const k of [-0.25, 0.25]) {
        g.beginPath();
        g.arc(px + dx * k * box.c, py + dy * k * box.c, box.c * 0.075, 0, TAU);
        g.fill();
      }
    }
    if (stop < 0) return;
    const [px, py] = middle(way[stop]);
    const r = box.c * 0.17; // a cross: this way is shut, whatever its color
    g.lineCap = "round";
    for (const [ink, wide] of [[GLAZE, 0.2], [CHALK, 0.1]]) {
      g.strokeStyle = ink;
      g.lineWidth = box.c * wide;
      g.beginPath();
      for (const k of [1, -1]) {
        g.moveTo(px - r, py - r * k);
        g.lineTo(px + r, py + r * k);
      }
      g.stroke();
    }
  }

  function drawStream(i) {
    const s = state[i];
    const { c } = box;
    const mine = i === board.marked;
    const L = mine ? MARKED : WATERS[tone[i]];
    const long = board.streams[i].length - 1;
    const a = s.run + s.bump;
    const b = a + long;
    const jolt = s.shake > 0 ? Math.sin(s.shake * 60) * s.shake * c * 0.25 : 0;
    const tip = b + 0.42;
    const pts = along(i, a, tip);
    const k = pts.findIndex(({ d }) => d >= tip - HEAD);
    pts.splice(k, 0, { ...pts[k], d: tip - HEAD + 1e-6, p: spot(i, tip - HEAD) }); // the barbs, square to the body
    pts.splice(k, 0, { ...pts[k], d: tip - HEAD - 1e-6 });
    g.save();
    g.translate(jolt, 0);
    g.lineCap = g.lineJoin = "round";
    // A hint's ring is of dashes, that of the keys whole; the one looked at has a thin one: a press is answered though its way out is short.
    const ring = (room, wide, dash = []) => {
      outline(pts, a, tip, c * room);
      g.strokeStyle = CHALK;
      g.lineWidth = c * wide;
      g.setLineDash(dash.map((d) => d * c));
      g.stroke();
      g.setLineDash([]);
    };
    if (i === aim) ring(i === focus ? 0.17 : 0.07, i === focus ? 0.12 : 0.18, [0.3, 0.26]);
    if (i === focus) ring(0.05, 0.16);
    else if (i === shown && i !== aim && g === out) ring(0.05, 0.07); // never on the kept layer: it goes with the next look
    outline(pts, a, tip);
    g.strokeStyle = mine ? L.lit : L.deep;
    g.lineWidth = c * (mine ? 0.12 : 0.09);
    g.stroke();
    g.fillStyle = L.color;
    g.fill();
    g.globalAlpha = 0.55;
    bank(pts, a, tip, -1, L.deep);
    bank(pts, a, tip, 1, L.lit);
    // ripples it runs over: they stay where they are as it moves
    g.globalAlpha = 0.85;
    g.strokeStyle = L.lit;
    g.lineWidth = Math.max(1, c * 0.045);
    g.beginPath();
    for (let k = Math.ceil(a + 0.2); k < tip - HEAD - 0.3; k += 1) {
      const n = ways[i].length - 2;
      if (k > 0 && k < n && (ways[i][k - 1][0] !== ways[i][k + 1][0] && ways[i][k - 1][1] !== ways[i][k + 1][1])) continue; // none in a bend
      const [u, v] = [spot(i, k - 0.21), spot(i, k + 0.21)];
      const len = Math.hypot(v[0] - u[0], v[1] - u[1]) || 1;
      for (let m = 0; m <= 8; m += 1) {
        const w = (Math.sin((m / 8) * TAU) * 0.06 * c) / len;
        g[m ? "lineTo" : "moveTo"](mix(u[0], v[0], m / 8) - (v[1] - u[1]) * w, mix(u[1], v[1], m / 8) + (v[0] - u[0]) * w);
      }
    }
    g.stroke();
    // the crest: white water on the head
    g.globalAlpha = 1;
    const [hx, hy] = spot(i, tip);
    const [ux, uy] = spot(i, tip - 0.2);
    g.translate(hx, hy);
    g.rotate(Math.atan2(hy - uy, hx - ux));
    g.beginPath();
    g.moveTo(-0.45 * c, -0.27 * c);
    g.quadraticCurveTo(-0.16 * c, -0.17 * c, -0.08 * c, 0);
    g.quadraticCurveTo(-0.16 * c, 0.17 * c, -0.45 * c, 0.27 * c);
    g.strokeStyle = mine ? "#fff8e0" : L.lit; // raw-ok: the marked stream's own light
    g.lineWidth = c * 0.1;
    g.stroke();
    if (i === focus) { // the keys go from head to head
      g.beginPath();
      g.arc(-0.36 * c, 0, 0.13 * c, 0, TAU);
      g.fillStyle = CHALK;
      g.fill();
    }
    g.restore();
    if (mine && marks()) {
      const [mx, my] = spot(i, Math.max(a + 0.1, b - 1));
      g.fillStyle = L.lit;
      g.beginPath();
      g.arc(mx + jolt, my, c * 0.38, 0, TAU);
      g.fill();
      g.strokeStyle = L.deep;
      g.lineWidth = Math.max(1, c * 0.03);
      g.stroke();
      drawSign(g, mx + jolt, my, c * 0.64);
    }
  }

  /** The marked stream comes up beside who waits for it, as the coins of Syracuse show her: dolphins on both sides of a head. */
  function drawSpring() {
    if (!well) return;
    const { x, y, r } = well;
    const L = gold ? MARKED : SILVER;
    COIN.forEach(([rest, far], n) => {
      const k = clamp((spring - n * 0.09) / 0.8);
      if (k <= 0) return;
      const swim = 1 - (1 - k) ** 3;
      const at = mix(TAU / 4, rest, swim); // up from under the head, each to its own place
      for (const side of [1, -1]) {
        g.save();
        g.translate(x, y);
        g.scale(side, 1);
        g.translate(Math.cos(at) * r * far, Math.sin(at) * r * far);
        g.rotate(at - TAU / 4 + 0.25);
        g.globalAlpha = clamp(k * 3);
        g.lineWidth = 1.6;
        g.strokeStyle = L.deep;
        g.scale((r * 0.78) / 26, (r * 0.78) / 26);
        g.stroke(DOLPHIN);
        g.fillStyle = L.lit;
        g.fill(DOLPHIN);
        g.restore();
      }
    });
    g.globalAlpha = 1;
  }
  const splash = (x, y, ink, vx, vy, r = box.c * 0.05) => drops.push({ x, y, vx, vy, r: r * (0.6 + Math.random()), ink, life: 0.45 + Math.random() * 0.25 });
  function drawDrops(dt) {
    drops = drops.filter((d) => (d.life -= dt) > 0);
    for (const d of drops) {
      d.x += d.vx * dt;
      d.y += d.vy * dt;
      d.vy += box.c * 9 * dt;
      g.globalAlpha = clamp(d.life * 3);
      g.fillStyle = d.ink;
      g.beginPath();
      g.arc(d.x, d.y, d.r, 0, TAU);
      g.fill();
    }
    g.globalAlpha = 1;
  }

  function cheer() {
    fete = 0;
    const olympian = freed.medal === "olympian";
    pass = beats([[LANDS_S, "drum"], ...(olympian ? [[LEAPS[0][0], "krotala"], [0.9, "organ"]] : [])], beat, still());
  }
  const lasts = () => (freed?.medal === "olympian" ? LEAPS_S : FETE_S);
  /** How high the sea stands in the basin now, in px: it comes up, and runs off again. */
  const tide = () => Math.sin(clamp(fete / lasts()) * Math.PI) ** 0.8 * (SEA[freed.medal] ?? SEA.bronze) * box.c * board.side;
  /** The sea's face `x` px from the basin's left, as waves run over it; `lag` for the one behind. */
  function face(x, up, lag = 0) {
    const w = box.c * board.side;
    const calm = Math.min(1, up / (w * 0.08)); // no wave is higher than the water under it
    return box.y + w - up + calm * w * (Math.sin(x / (w * 0.09) + fete * 5 + lag) * 0.012 + Math.sin(x / (w * 0.21) - fete * 3 + lag) * 0.018);
  }
  function trace(up, lag = 0) {
    const w = box.c * board.side;
    for (let n = -1; n <= 41; n += 1) g.lineTo(box.x + (w * n) / 40, face((w * n) / 40, up, lag)); // and a little past the basin's squares, to its rim
  }
  function drawSea(up, lag, ink, a) {
    const w = box.c * board.side;
    g.globalAlpha = a;
    g.beginPath();
    trace(up, lag);
    g.lineTo(box.x + w * 1.025, box.y + w * 1.025);
    g.lineTo(box.x - w * 0.025, box.y + w * 1.025);
    g.fillStyle = ink;
    g.fill();
  }
  /** The show over the board: the sea she runs to fills the basin, rings go out where the medal lands, and for an Olympian dolphins leap out of the water. */
  function drawFete() {
    const w = box.c * board.side;
    const up = tide();
    const sea = WATERS[0];
    g.save();
    g.beginPath();
    inner(-rim * 0.035); // its own line stays dry
    g.clip();
    if (up > 1) drawSea(up * 1.08, 1.6, sea.deep, 0.8);
    g.strokeStyle = MARKED.lit;
    for (let n = 0; n < Math.round(1.5 * much(freed.medal)); n += 1) {
      const k = (fete - LANDS_S - n * 0.17) / 1.1;
      if (k <= 0 || k >= 1) continue;
      g.globalAlpha = (1 - k) * 0.34; // under a tenth of white's light: a ring that passes is no flash
      g.lineWidth = box.c * 0.13 * (1 - k) + 1;
      g.beginPath();
      g.arc(box.x + w / 2, box.y + w / 2, w * (0.2 + 0.55 * (1 - (1 - k) ** 2)), 0, TAU);
      g.stroke();
    }
    g.globalAlpha = 1;
    if (freed.medal === "olympian") for (const leap of LEAPS) drawLeap(leap, up);
    if (up > 1) {
      drawSea(up, 0, sea.color, 0.62);
      g.globalAlpha = 0.9;
      g.strokeStyle = sea.lit;
      g.lineWidth = Math.max(1.5, w * 0.006);
      g.beginPath();
      trace(up);
      g.stroke();
    }
    g.restore();
    g.globalAlpha = 1;
  }
  /** One dolphin on its way: up through the sea's face, over the board, and back into it. */
  function drawLeap([from, x, to, high], up) {
    const k = (fete - from) / LEAP_S;
    if (k <= 0 || k >= 1) return;
    const w = box.c * board.side;
    const way = Math.sign(to - x);
    const at = (q) => [box.x + w * mix(x, to, q), box.y + w - up + w * (DEEP - (high + DEEP) * 4 * q * (1 - q))];
    const [[px, py], [qx, qy]] = [at(k), at(k + 0.01)];
    const size = (w * 0.22) / 26;
    g.save();
    g.translate(px, py);
    g.scale(way * size, size);
    g.rotate(Math.atan2(qy - py, Math.abs(qx - px)) + 0.55);
    g.lineWidth = 1.4;
    g.strokeStyle = MARKED.deep;
    g.stroke(DOLPHIN);
    g.fillStyle = MARKED.lit;
    g.fill(DOLPHIN);
    g.restore();
    if (Math.abs(py - face(px - box.x, up)) < w * 0.05) for (let n = 0; n < 3; n += 1) splash(px, face(px - box.x, up), n ? WATERS[0].lit : MARKED.lit, (Math.random() - 0.5) * box.c * 7, -box.c * (2 + Math.random() * 4), box.c * 0.09);
  }

  /** Move what moves on by `dt`; returns whether anything does. */
  function step(dt) {
    let more = false;
    state.forEach((s, i) => {
      if (s.wait > 0) {
        s.wait -= dt;
        more = true;
        if (s.wait <= 0) Object.assign(s, { wait: 0, on: 1e-6 });
        return;
      }
      if (s.on > 0) {
        s.on += dt;
        s.run = SPEED * (s.on < 0.18 ? s.on ** 2 / 0.36 : s.on - 0.09);
        const edge = wayOut(board.side, board.streams[i]).length + 0.4;
        if (!s.over && s.run >= edge) { // over the rim it throws a few drops
          s.over = true;
          const [[px, py], [qx, qy]] = [spot(i, board.streams[i].length - 1 + edge), spot(i, board.streams[i].length + edge)];
          const mine = i === board.marked && freed;
          if (mine) cheer();
          for (let n = 0; n < (mine ? 16 * much(freed.medal) : 9); n += 1) splash(px, py, (i === board.marked ? MARKED : WATERS[tone[i]]).lit, (qx - px) * 6 * Math.random() + (Math.random() - 0.5) * box.c * 6, (qy - py) * 5 * Math.random() - box.c * (1 + Math.random() * 2.5));
        }
        if (s.run > reach + board.streams[i].length) {
          s.on = 0;
          if (i === board.marked) spring = 0;
        }
        more = true;
      }
      if (s.hit > 0) {
        s.hit = Math.max(0, s.hit - dt);
        s.bump = Math.sin((1 - s.hit / BUMP_S) ** 0.7 * Math.PI) * s.far;
        more = true;
      } else s.bump = 0;
      if (s.shake > 0) {
        s.shake = Math.max(0, s.shake - dt);
        more = true;
      }
    });
    if (fete >= 0 && fete < lasts()) {
      fete += dt;
      pass(fete);
      more = true;
    }
    if (spring >= 0 && spring < SPRING_S) {
      spring = still() ? SPRING_S : spring + dt;
      more = true;
      if (well && !still() && spring < SPRING_S - 0.4 && Math.random() < dt * 60) {
        const side = Math.random() < 0.5 ? 1 : -1;
        splash(well.x + side * well.r * (0.8 + Math.random() * 1.6), well.y - well.r * 0.4, (gold ? MARKED : SILVER).lit, side * well.r * (0.4 + Math.random()), -well.r * (0.5 + Math.random() * 1.5), well.r * 0.05);
      }
    }
    return more;
  }
  const fresh = (gone) => ({ gone, wait: 0, on: 0, run: 0, hit: 0, bump: 0, far: 0, shake: 0, over: false });
  const moving = (s) => s.wait > 0 || s.on > 0 || s.hit > 0 || s.shake > 0;

  return {
    /** Lay `made` out in `space`; returns where each head's button goes. */
    place(made, space, scale) {
      board = made;
      dpr = scale;
      tone = waters(made);
      const all = Math.min(space.w - 12, space.h - 8);
      const c = all / (made.side + 0.9);
      rim = Math.max(9, c * 0.42);
      box = { c: Math.min(c, (all - 2 * rim) / made.side) };
      Object.assign(box, { x: space.x + (space.w - box.c * made.side) / 2, y: space.y + (space.h - box.c * made.side) / 2 });
      reach = Math.ceil(Math.max(canvas.width, canvas.height) / dpr / box.c) + 2;
      lines();
      stale = true;
      return made.streams.map(([head]) => {
        const [x, y] = middle(head);
        return { x: x - space.x - box.c / 2, y: y - space.y - box.c / 2, w: box.c, h: box.c };
      });
    },
    /** The stream that lies at x,y of the canvas, or the nearest within half a square: a finger is wide. */
    at(x, y) {
      const [u, v] = [(x - box.x) / box.c, (y - box.y) / box.c];
      let [best, near] = [-1, 0.5];
      board.streams.forEach((s, i) => {
        if (state[i].gone) return;
        for (const sq of s) {
          const d = Math.max(Math.abs(u - (sq % board.side) - 0.5), Math.abs(v - Math.floor(sq / board.side) - 0.5)) - 0.5;
          if (d < near) [best, near] = [i, d];
        }
      });
      return best;
    },
    /** Show `game` as it stands, at rest. `best`: the marked one was freed in the fewest, with no hint. */
    show(game, best = false) {
      state = board.streams.map((_, i) => fresh(game.gone.includes(i)));
      [aim, shown, met, gold, drops, stale] = [-1, -1, -1, best, [], true];
      [fete, freed, pass] = [-1, null, null];
      spring = game.solved ? SPRING_S : -1;
    },
    /** Where the spring comes up. */
    well(at) {
      well = at;
    },
    /** Light stream `i` up, and with `way` show its way out; -1 for none. Returns whether that is another look than before. */
    look(i, way = false) {
      const other = shown !== i || told !== way;
      [shown, told] = [i, way];
      return other;
    },
    /** Keep what stopped stream `i` marked, whatever is looked at; -1 for none. */
    mark(i) {
      met = i;
    },
    focus(i) {
      focus = i;
      stale = true;
    },
    ring(i) {
      aim = i;
      stale = true;
    },
    event(e) {
      const go = (i, wait) => Object.assign(state[i], fresh(true), still() ? {} : wait ? { wait } : { on: 1e-6 });
      if (e.kind === "leave") go(e.at, 0);
      else if (e.kind === "flood") {
        const when = new Map(); // each a moment after the last of those in its way
        for (const { at, by } of e.all) {
          when.set(at, Math.max(0, ...by.map((j) => (when.get(j) ?? 0) + WAVE_S)));
          go(at, when.get(at));
        }
      } else if (e.kind === "bump" && !still()) {
        const way = wayOut(board.side, board.streams[e.at]);
        Object.assign(state[e.at], { hit: BUMP_S, far: way.findIndex((sq) => board.streams[e.by].includes(sq)) + 0.35 });
        state[e.by].shake = BUMP_S;
      }
      if (e.freed) {
        [gold, freed] = [e.best, { medal: e.medal }];
        if (still()) {
          spring = 0;
          cheer();
          pass(Infinity);
          fete = -1;
        }
      }
      stale = true;
    },
    /** Whether the marked stream has come up as a spring. */
    get arrived() {
      return spring >= 0;
    },
    /** Whether a stream is on its way still; the marked one is where it belongs once it is over the rim. */
    busy() {
      const mine = state[board.marked];
      return mine.on > 0 || mine.wait > 0 ? !mine.over : state.some((s) => s.on > 0 || s.wait > 0);
    },
    /** The middle of the board, and how large a medal looks well there. */
    middle() {
      const w = box.c * board.side;
      return { x: box.x + w / 2, y: box.y + w / 2, size: Math.min(w * 0.55, 320) };
    },
    frame(t) {
      const dt = clamp(last ? t - last : 0.016, 0, 0.1); // in time down to ten frames a second; a page put away for longer goes on from there
      last = t;
      const was = state.filter(moving).length;
      const more = step(dt);
      const go = state.map((s, i) => (moving(s) ? i : -1)).filter((i) => i >= 0);
      if (go.length !== was) stale = true;
      if (stale) {
        stale = false;
        if (rest.width !== canvas.width || rest.height !== canvas.height) Object.assign(rest, { width: canvas.width, height: canvas.height });
        g = rest.getContext("2d");
        g.setTransform(1, 0, 0, 1, 0, 0);
        g.clearRect(0, 0, rest.width, rest.height);
        g.setTransform(dpr, 0, 0, dpr, 0, 0);
        drawBasin();
        state.forEach((s, i) => s.gone || moving(s) || drawStream(i));
        g = out;
      }
      g.setTransform(1, 0, 0, 1, 0, 0);
      g.clearRect(0, 0, canvas.width, canvas.height);
      g.drawImage(rest, 0, 0);
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      if (shown >= 0 && !state[shown].gone && !moving(state[shown])) drawStream(shown);
      const way = told && shown >= 0 ? shown : met;
      if (way >= 0 && !state[way].gone) drawWay(way);
      for (const i of go) drawStream(i);
      if (spring >= 0) drawSpring();
      if (fete >= 0 && fete < lasts()) drawFete();
      drawDrops(dt);
      const going = more || drops.length > 0;
      if (!going) last = 0;
      return going;
    },
    repaint() {
      stale = true;
    },
  };
}
