// Pour's picture (#1000): jars on shelves, drawn on one canvas. The board itself is always ahead of it (rules.js); the
// pours it is told of wait here for their turn, so no tap waits for them. It asks for frames only while something moves.

import { CAP, done } from "./rules.js";
import { CAVITY, SHAPE, level, over, standing, tipFor, turned } from "./amphora.js";
import { LANDS_S, beats, much } from "./finish.js";
import { LIQUIDS, drawSymbol } from "./liquids.js";
import { leaf } from "./medals.js";

const TAU = Math.PI * 2;
const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
const mix = (a, b, t) => a + (b - a) * t;
const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - (2 - 2 * t) ** 3 / 2);
const out = (t) => 1 - (1 - t) ** 3;

/** The clay, by scheme: the jar's line, its glaze and its dark inside, the shelf's edge, face and scroll. */
const CLAY = {
  dark: { line: "#c08a63", picked: "#ffe2c4", mark: "#ffe2c4", gold: "#ffd76a", laurel: "#a9c26b", glaze: "#1d1613", inside: "#0b0908", edge: "#5b4435", face: "#241b16", groove: "#0d0a09", scroll: "#7a5943" }, // raw-ok: painted clay, a picture and not a surface of the app
  light: { line: "#8a5534", picked: "#ffc890", mark: "#1d0f05", gold: "#ffd76a", laurel: "#7f9a3f", glaze: "#2a1f1a", inside: "#15100e", edge: "#b08a6e", face: "#d8c3b0", groove: "#4a382d", scroll: "#8d6b54" }, // raw-ok: painted clay, a picture and not a surface of the app
};
const SHADE = [[0, "#0007"], [0.16, "#0000"], [0.24, "#fff3"], [0.34, "#fff0"], [0.72, "#0000"], [1, "#0008"]]; // raw-ok: light and shadow on a round jar

/** A shelf takes this much of a jar's height under the jars, its channel included; the pouring jar this much above them. */
const SHELF = 0.17;
const ABOVE = 0.3;
const MOST_HIGH = 560; // px: a jar grows to this and no further
/** No more jars than this in a row (#1315): one look takes them in, and no pour is long. Not where two rows would leave jars lower than `LOW` px. */
const ACROSS = 5;
const LOW = 130;
/** A shelf that ends goes this much of a jar's height past the middle of its last jar. */
const PAST = 0.62;
/** Seconds the end takes: the jars empty and their streams run off. */
const FEAST_S = 4.2;
/** Before a jar empties a splash leaps out of it: seconds after the board was solved, and how much later for each jar along the row. */
const LEAP_S = 0.24;
const AFTER_S = 0.05;
/** An Olympian's laurel leaves. */
const LEAVES = 18;
/** How much faster a pour goes for each one that waits behind it. */
const HURRY = 0.7;

const layersOf = (jar) => jar.reduce((all, c) => {
  if (all.at(-1)?.c === c) all.at(-1).n += 1;
  else all.push({ c, n: 1 });
  return all;
}, []);
const sum = (layers) => layers.reduce((n, l) => n + l.n, 0);

/**
 * How many jars a row holds, and their height, for `n` jars in `w` by `h` px: the largest jars win, and of two that are
 * about as large the one with more rows, which fills the screen and keeps the jars near each other. Never more than `ACROSS`
 * in a row, but in a low room, where the largest jars are all that counts.
 */
export function grid(n, w, h) {
  let best = null;
  const low = h / (2 * (1 + SHELF) + ABOVE) < LOW;
  for (let rows = 1; rows <= 3 && rows <= n; rows += 1) {
    const per = Math.ceil(n / rows);
    if (per > ACROSS && !low) continue;
    const high = Math.min((w * 0.96) / per / 0.56, h / (rows * (1 + SHELF) + ABOVE), MOST_HIGH);
    if (!best || high > best.high * 0.94) best = { rows, per, high };
  }
  return best;
}

/**
 * The picture on `canvas`. `still()`: nothing travels, each pour is simply there. `marks()`: symbols are drawn.
 * `light()`: the page is a light one. Returns:
 * - `place(n, room, dpr, ends)` lays `n` jars out in `room`, `{ x, y, w, h }` in px of the canvas, which may be larger (a tilted
 *   jar and the rings go past it), and returns each jar's box in that room. The shelves go from side to side, or, with `ends`,
 *   stop past the last jar; `block` is then where jars and shelves stand, in px of the canvas;
 * - `show(round)` draws the board as it is; `event(e)` takes what the round tells; `ring(i)` marks jar `i`, or none;
 * - `frame(t)` draws at `t` seconds and says whether to ask for another; `busy()` whether a pour is still to be seen.
 */
export function createScene(canvas, { still, marks, light, beat }) {
  const g = canvas.getContext("2d");
  const back = document.createElement("canvas");
  let [W, dpr, high, per] = [0, 1, 0, 1];
  let shelf = { from: 0, to: 0, ends: false }; // in px of the room
  let room = { x: 0, y: 0 }; // where the jars' part begins on the canvas
  let cells = []; // each jar's foot, { x, y, row }
  let shelves = []; // each row's top, its first jar and its last, in px
  let jars = [];
  let line = []; // the pours, in order: { from, to, c, n, t, on, ... }
  let drops = [];
  let rings = []; // on the pool behind a jar that is full
  let feast = -1; // seconds since the board was solved
  let won = false;
  let gold = false; // solved in the fewest pours with no hint: the wreaths say so
  let medal = null; // what the board was solved with: its show has more for a better one
  let brims = -1; // the jar that was filled last
  let pass = null; // the beats of the show
  let marked = -1;
  let last = 0;
  const clay = () => CLAY[light() ? "light" : "dark"];

  function trace(poly) {
    g.beginPath();
    for (const p of poly) g.lineTo(p[0], p[1]);
    g.closePath();
  }

  function backdrop() {
    back.width = canvas.width;
    back.height = canvas.height;
    const c = back.getContext("2d");
    c.setTransform(dpr, 0, 0, dpr, room.x * dpr, room.y * dpr);
    const { edge, face, groove, scroll } = clay();
    const t = high * SHELF * 0.62;
    const { from, to } = shelf;
    c.beginPath();
    c.rect(from, -room.y, to - from, back.height / dpr);
    c.clip();
    for (const { y } of shelves) {
      c.fillStyle = edge;
      c.fillRect(from, y, to - from, Math.max(2, t * 0.09));
      c.fillStyle = face;
      c.fillRect(from, y + Math.max(2, t * 0.09), to - from, t);
      c.fillStyle = groove; // the channel the jars empty into at the end: where the shelf ends, it is open on the right
      c.fillRect(from + (shelf.ends ? t * 0.3 : 0), y + t * 0.24, to - from, t * 0.6);
      c.strokeStyle = scroll;
      c.lineWidth = Math.max(1, t * 0.055);
      c.beginPath();
      const s = t * 0.72;
      const [first, last] = shelf.ends ? [from + t * 0.3 + s * 0.6, to - s * 0.45] : [s * 0.6 - ((W / 2) % s), W + s]; // an end cuts no wave
      for (let x = first; x < last; x += s) { // a wave scroll, one stroke a wave
        c.moveTo(x - s * 0.5, y + t * 0.72);
        c.bezierCurveTo(x - s * 0.1, y + t * 0.72, x - s * 0.2, y + t * 0.36, x + s * 0.15, y + t * 0.36);
        c.bezierCurveTo(x + s * 0.42, y + t * 0.36, x + s * 0.38, y + t * 0.62, x + s * 0.1, y + t * 0.6);
      }
      c.stroke();
    }
  }

  const fresh = (jar) => ({ layers: layersOf(jar), full: done(jar), paint: done(jar) ? 1 : 0, up: 0, lift: 0, lean: 0, vel: 0, was: 0, x: 0, chop: 0, shake: 0 });

  /** The liquids in a jar whose cavity is `local` (turned) and `inside` (px), each drawn over the one above it. Returns the symbols to draw, [liquid, y, size]. */
  function liquids(j, local, inside, x, y, a, t) {
    const [left, right] = [Math.min(...inside.map((p) => p[0])) - 2, Math.max(...inside.map((p) => p[0])) + 2];
    const foot = Math.max(...inside.map((p) => p[1])) + 4;
    const height = (units) => y - (a ? level(local, units) : standing(units)) * high;
    const found = [];
    let to = sum(j.layers);
    const whole = to;
    for (const l of j.layers.toReversed()) {
      const from = to - l.n;
      if (l.n > 0.001) {
        const top = to === whole;
        const at = height(to);
        const sway = top ? 1 : 0.35;
        const wave = (px) => {
          const u = (px - x) / (high * 0.22);
          return at + sway * high * (j.lean * u * 0.05 + j.chop * 0.012 * Math.sin(u * 5 + t * 17));
        };
        const L = LIQUIDS[l.c];
        const surface = Array.from({ length: 15 }, (_, i) => mix(left, right, i / 14)).map((px) => [px, wave(px)]);
        trace([[left, foot], ...surface, [right, foot]]);
        g.fillStyle = L.color;
        g.fill();
        g.beginPath();
        for (const [px, py] of surface) g.lineTo(px, py + high * 0.005);
        g.strokeStyle = top ? L.lit : L.deep;
        g.lineWidth = high * (top ? 0.012 : 0.008);
        g.stroke();
        // One symbol a unit, in the middle of what is left of it: it sinks with the surface and fades. `thick` keeps it inside its layer in a tilted jar.
        for (let u = Math.floor(from + 0.001); u < to - 0.001; u += 1) {
          const [low, up] = [Math.max(u, from), Math.min(u + 1, to)];
          const part = up - low;
          if (part > 0.5) found.push([l.c, (height(low) + height(up)) / 2, clamp((part - 0.5) / 0.45), Math.abs(height(low) - height(up))]);
        }
      }
      to = from;
    }
    return found;
  }

  /** The middle and the width of `inside` at the height `y`, or null outside it. */
  function across(inside, y) {
    const xs = [];
    for (let i = 0; i < inside.length; i += 1) {
      const [ax, ay] = inside[i];
      const [bx, by] = inside[(i + 1) % inside.length];
      if (ay <= y !== by <= y) xs.push(ax + ((bx - ax) * (y - ay)) / (by - ay));
    }
    return xs.length < 2 ? null : { x: (Math.min(...xs) + Math.max(...xs)) / 2, w: Math.max(...xs) - Math.min(...xs) };
  }

  /** The sign of the liquid that fills a jar, painted on it in a wreath, which comes whole and puts out its leaves as `k` goes to 1. */
  function wreath(c, cx, cy, k, ink, leaves = ink) {
    const p = out(clamp(k));
    const r = high * 0.15;
    g.save();
    g.globalAlpha = p;
    drawSymbol(g, c, cx, cy, high * 0.2 * (p < 1 ? mix(0.6, 1, p) * (1 + 0.25 * Math.sin(p * Math.PI)) : 1), ink);
    g.strokeStyle = g.fillStyle = leaves;
    g.lineWidth = high * 0.007;
    for (const side of [1, -1]) {
      g.beginPath();
      g.arc(cx, cy, r, Math.PI / 2, Math.PI / 2 - side * 2.6, side > 0);
      g.stroke();
      for (let q = 1 / 8.6; q < 0.95; q += 1 / 8.6) {
        const b = Math.PI / 2 - side * q * 2.6;
        const grow = mix(0.3, 1, clamp(p * 1.6 - q * 0.6)) * high;
        for (const o of [1, -1]) {
          g.save();
          g.translate(cx + r * Math.cos(b), cy + r * Math.sin(b));
          g.rotate(b - (side * Math.PI) / 2 + o * 0.7);
          g.beginPath();
          g.ellipse(0.018 * grow, 0, 0.019 * grow, 0.0075 * grow, 0, 0, TAU);
          g.fill();
          g.restore();
        }
      }
    }
    g.restore();
  }

  /** Jar `j` with the middle of its foot at x,y, turned by `a`. */
  function drawJar(j, x, y, a, t) {
    const { line, picked, glaze, inside: dark } = clay();
    const rim = j.up ? picked : line;
    const place = (pts) => (a ? turned(pts, a) : pts).map(([u, v]) => [x + u * high, y - v * high]);
    const shape = place(SHAPE);
    const local = a ? turned(CAVITY, a) : CAVITY;
    const inside = local.map(([u, v]) => [x + u * high, y - v * high]);
    g.save();
    g.lineCap = g.lineJoin = "round";
    for (const m of [1, -1]) { // the handles
      const h = place([[m * 0.083, 0.93], [m * 0.2, 0.96], [m * 0.245, 0.86], [m * 0.2, 0.73]]);
      g.beginPath();
      g.moveTo(...h[0]);
      g.bezierCurveTo(...h[1], ...h[2], ...h[3]);
      for (const [color, width] of [[rim, 0.034], [glaze, 0.02]]) {
        g.strokeStyle = color;
        g.lineWidth = high * width;
        g.stroke();
      }
    }
    trace(shape);
    g.fillStyle = glaze;
    g.fill();
    g.save();
    trace(inside);
    g.fillStyle = dark;
    g.fill();
    g.clip();
    const found = liquids(j, local, inside, x, y, a, t);
    const [from, to] = place([[-0.23, 0.5], [0.23, 0.5]]);
    const shade = g.createLinearGradient(...from, ...to);
    for (const [at, color] of SHADE) shade.addColorStop(at, color);
    trace(inside);
    g.fillStyle = shade;
    g.fill();
    if (j.paint < 0.02 && marks()) {
      for (const [c, my, k, thick] of found) {
        const room = across(inside, my);
        g.globalAlpha = k;
        if (room) drawSymbol(g, c, room.x, my, Math.min(high * 0.1 * clamp(room.w / (high * 0.16), 0.4, 1), thick * 0.9));
      }
      g.globalAlpha = 1;
    }
    g.restore();
    trace(shape); // the clay's own line, a key around the neck and rays at the foot
    g.strokeStyle = rim;
    g.lineWidth = Math.max(1.5, high * 0.009);
    g.stroke();
    g.lineWidth = Math.max(1, high * 0.006);
    g.beginPath();
    const stroke = (pts) => place(pts).forEach((p, i) => g[i ? "lineTo" : "moveTo"](...p));
    for (const v of [0.876, 0.95]) stroke([[-0.083, v], [0.083, v]]);
    for (let i = 0; i < 4; i += 1) {
      const u = -0.066 + i * 0.037;
      stroke([[u, 0.888], [u, 0.938], [u + 0.026, 0.938], [u + 0.026, 0.905], [u + 0.012, 0.905]]);
    }
    for (let i = -3; i <= 3; i += 1) stroke([[i * 0.024, 0.03], [i * 0.034, 0.085]]);
    g.stroke();
    if (j.paint > 0) {
      const [cx, cy] = place([[0, 0.47]])[0];
      const L = LIQUIDS[j.of];
      const held = sum(j.layers);
      const shine = feast < 0 ? 0 : ease(clamp((feast - 2.7) / 1.2)); // at the end the wreath glows, and goes on glowing
      if (shine) {
        const glow = g.createRadialGradient(cx, cy, 0, cx, cy, high * 0.27);
        for (const [at, a] of [[0, 107], [0.5, 66], [1, 0]]) glow.addColorStop(at, `${gold ? clay().gold : L.lit}${Math.round(a * shine).toString(16).padStart(2, "0")}`);
        g.fillStyle = glow;
        g.fillRect(cx - high * 0.27, cy - high * 0.27, high * 0.54, high * 0.54);
      }
      if (held < CAP && !a) { // it empties at the end: the sign stays, light on the dark clay, and dark on what is left
        wreath(j.of, cx, cy, j.paint, L.lit, gold ? clay().gold : line);
        g.beginPath();
        g.rect(x - high, y - standing(held) * high, high * 2, high);
        g.clip();
      }
      if (held > 0.001) wreath(j.of, cx, cy, j.paint, L.ink);
    }
    g.restore();
  }

  /** The parts of a pour in seconds: go there, pour, come back. */
  const parts = (p) => (still() ? [0.02, 0.05, 0.02] : [0.22, 0.17 + 0.12 * p.n, 0.22]);
  const span = (p) => parts(p).reduce((a, b) => a + b);
  /** From which side jar `p.from` pours into `p.to`: 1 from its left. The side where it covers least: the edge or its own empty place, then an empty jar. */
  function sideOf(p) {
    const at = cells[p.to];
    const covers = (side) => {
      const i = p.to - side;
      if (at.x - side * high * 0.95 < shelf.from || at.x - side * high * 0.95 > shelf.to) return 9;
      if (i === p.from || !cells[i] || cells[i].row !== at.row) return 0;
      return jars[i].layers.length ? 2 : 1;
    };
    const near = cells[p.from].x < at.x ? 1 : -1;
    return covers(-near) < covers(near) ? -near : near;
  }
  /** What both jars hold before the first drop of `p`. */
  function begin(p) {
    const [a, b] = [jars[p.from], jars[p.to]];
    p.whole = sum(a.layers);
    p.top = a.layers.at(-1).n;
    if (b.layers.at(-1)?.c !== p.c) b.layers.push({ c: p.c, n: 0 });
    p.base = b.layers.at(-1).n;
    p.side = sideOf(p);
  }
  /** A pour that is over, though it may have come and gone between two frames: its last amounts, to the unit. */
  function settle(p) {
    if (p.whole === undefined) begin(p);
    const [a, b] = [jars[p.from], jars[p.to]];
    a.layers.at(-1).n = p.top - p.n;
    if (p.top === p.n) a.layers.pop();
    b.layers.at(-1).n = p.base + p.n;
    if (p.full) {
      Object.assign(b, { full: true, of: p.c });
      if (!still()) rings.push({ i: p.to, c: p.c, t: 0 });
    }
    if (p.solved) [won, gold, medal, brims] = [true, p.best, p.medal, p.to];
    if (!won || line.length) return;
    feast = 0;
    pass = beats([[LEAP_S, "krotala"], [LANDS_S, "drum"], ...(medal === "olympian" ? [[0.9, "organ"]] : [])], beat, still());
  }
  /** Move the pours on by `dt`: one waits for an earlier one that uses either of its jars. */
  function step(dt) {
    const taken = new Set();
    for (const p of [...line]) {
      const free = !taken.has(p.from) && !taken.has(p.to);
      taken.add(p.from).add(p.to);
      if (!free) continue;
      if (!p.on) begin(p);
      p.on = true;
      p.t += (dt / span(p)) * (1 + HURRY * (line.length - 1));
      if (p.t < 1) continue;
      line.splice(line.indexOf(p), 1);
      settle(p);
    }
  }

  /** Where the pouring jar of `p` is and how it leans; both jars' amounts are set to match. */
  function pouring(p) {
    const [go, run, come] = parts(p);
    const now = p.t * (go + run + come);
    const [home, at] = [cells[p.from], cells[p.to]];
    const near = now < go ? ease(now / go) : now > go + run ? 1 - ease((now - go - run) / come) : 1;
    const k = clamp((now - go) / run);
    const gone = p.n * k;
    jars[p.from].layers.at(-1).n = p.top - gone;
    jars[p.to].layers.at(-1).n = p.base + p.n * clamp((now - go - 0.05) / (run - 0.02));
    const tip = tipFor(p.whole - gone);
    const lean = now < go ? tip * ease(clamp((now / go - 0.25) / 0.75)) : now > go + run ? tip * (1 - ease(clamp(((now - go - run) / come) * 1.25))) : tip;
    const { mouth, x, y } = over(at, high, p.side, lean);
    return {
      x: mix(home.x, x, near),
      y: mix(home.y, y, near) - Math.sin(near * Math.PI) * high * 0.05,
      a: lean * p.side,
      stream: k > 0 && k < 1 ? { ...mouth, to: p.to, c: p.c, side: p.side, k } : null,
    };
  }

  function drawStream(s, t) {
    const L = LIQUIDS[s.c];
    const end = cells[s.to].y - standing(Math.max(sum(jars[s.to].layers), 0.05)) * high;
    const wide = high * 0.05 * (s.k > 0.9 ? mix(1, 0.5, (s.k - 0.9) / 0.1) : 1);
    const from = s.k > 0.9 ? (s.k - 0.9) / 0.1 : 0; // how far down its first and its last drop are
    const to = s.k < 0.12 ? s.k / 0.12 : 1;
    g.lineCap = g.lineJoin = "round";
    for (const [color, width] of [[L.color, wide], [L.lit, wide * 0.28]]) { // it falls as a thrown drop does: out of the lip, then ever steeper
      g.beginPath();
      for (let i = 0; i <= 14; i += 1) {
        const q = mix(from, to, (i / 14) ** 2);
        g.lineTo(s.x + s.side * high * 0.03 * Math.sqrt(q) + Math.sin(t * 26 + q * 9) * high * 0.003 * q, mix(s.y, end, q));
      }
      g.strokeStyle = color;
      g.lineWidth = width;
      g.stroke();
    }
    if (to === 1 && !still() && Math.random() < 0.4) splash(cells[s.to].x, end, s.c);
  }
  const splash = (x, y, c) => drops.push({ x, y, vx: (Math.random() - 0.5) * high * 0.35, vy: -high * (0.25 + Math.random() * 0.3), r: high * (0.004 + Math.random() * 0.005), c, life: 0.3 });

  /** The splash that leaps out of the mouth of a full jar, in its color; an Olympian's is gold. */
  function leap(x, y, c) {
    const ink = medal === "olympian" ? clay().gold : null;
    for (let n = 0; n < 7 * much(medal); n += 1) {
      const up = 0.85 + Math.random() * 0.75;
      drops.push({ x: x + (Math.random() - 0.5) * high * 0.1, y: y - high * 0.97, vx: (Math.random() - 0.5) * high * 0.75, vy: -high * up, r: high * (0.007 + Math.random() * 0.011), c, ink, life: 0.45 + up * 0.25 });
    }
  }
  /** Laurel for an Olympian: a few leaves sway down over the jars. Where each is goes by the time alone. */
  function drawLeaves() {
    const [top, floor] = [-room.y, canvas.height / dpr - room.y];
    g.globalAlpha = clamp((FEAST_S - feast) / 0.6);
    for (let i = 0; i < LEAVES; i += 1) {
      const own = (i * 0.618) % 1; // spread, and never in step
      const t = feast - LANDS_S - own * 0.9;
      if (t <= 0) continue;
      const sway = Math.sin(t * 2.1 + i * 2.4);
      const x = mix(shelf.from, shelf.to, (i + 0.5) / LEAVES) + sway * high * 0.13;
      const y = top + (floor - top) * (t / (2.9 + own));
      g.fillStyle = i % 3 ? clay().gold : clay().laurel;
      leaf(g, x, y, sway * 0.9 + i, high * 0.1);
    }
    g.globalAlpha = 1;
  }

  /** Solved: each jar empties through its foot into the channel under it, as a klepsydra does, and the channel runs off to the sea: out of the picture, or over the shelf's end. */
  function drawFeast() {
    const thick = high * SHELF * 0.62;
    const full = jars.map((j, i) => ({ j, i, ...cells[i] })).filter(({ j }) => j.full);
    const floor = canvas.height / dpr - room.y;
    const edge = shelf.ends ? shelf.to : W + 20;
    full.forEach(({ j, i, x, y, row }, k) => {
      const now = feast - 0.55 - k * 0.07;
      if (i === brims && now <= 0) j.layers = [{ c: j.of, n: CAP + 0.5 * Math.sin(clamp(feast / 0.55) * Math.PI) }]; // the last drop was one too many
      if (!j.leapt && feast >= LEAP_S + k * AFTER_S) {
        j.leapt = true;
        if (!still()) leap(x, y, j.of);
      }
      if (now <= 0) return;
      const empty = ease(clamp(now / 1.5));
      j.layers = [{ c: j.of, n: CAP * (1 - empty) }];
      const lanes = full.filter((f) => f.row === row);
      const lane = lanes.findIndex((f) => f.i === i);
      const h = (thick * 0.72) / Math.max(3, lanes.length);
      const top = shelves[row].y + thick * 0.18 + (thick * 0.72 - h * lanes.length) / 2 + lane * h;
      const L = LIQUIDS[j.of];
      const far = shelf.ends ? edge - x + floor - top : W;
      const head = x + far * 1.3 * ease(clamp(now / 1.9)); // the front, on its way to the sea
      const tail = x + far * 1.3 * ease(clamp((now - 1.4) / 2)); // and the last drop behind it
      g.fillStyle = L.color;
      if (empty < 1) { // out of the foot, and round the bend into its lane
        const [mid, bend] = [top + h / 2, h * 1.4];
        g.beginPath();
        g.moveTo(x, y - high * 0.1);
        g.lineTo(x, mid - bend);
        g.quadraticCurveTo(x, mid, x + bend, mid);
        g.strokeStyle = L.color;
        g.lineWidth = h;
        g.lineCap = "round";
        g.stroke();
      }
      const from = tail > x + 1 ? tail : x + h * 1.4;
      if (shelf.ends && head > edge) { // over the end: the top lane falls the furthest out, and an upper shelf's clear of a lower one's
        const out = (shelves.length - 1 - row) * h * (lanes.length + 1.5) + (lanes.length - lane - 0.5) * h;
        const [mid, bend] = [top + h / 2, top + h / 2 + out * 0.8];
        g.beginPath();
        if (tail <= edge) {
          g.moveTo(edge - 1, mid);
          g.quadraticCurveTo(edge + out, mid, edge + out, bend);
        } else g.moveTo(edge + out, Math.min(floor, bend + tail - edge));
        g.lineTo(edge + out, Math.min(floor, bend + head - edge));
        g.lineCap = "butt";
        for (const [color, width] of [[L.color, h], [L.lit, h * 0.2]]) {
          g.strokeStyle = color;
          g.lineWidth = width;
          g.stroke();
        }
      }
      const until = Math.min(head, edge);
      if (until <= from) return;
      g.beginPath();
      for (let n = 0; n <= 60; n += 1) {
        const px = mix(from, until, n / 60);
        g.lineTo(px, top + Math.sin(px / (high * 0.09) - feast * 7 + lane) * h * 0.16);
      }
      g.lineTo(until, top + h);
      g.lineTo(from, top + h);
      g.closePath();
      g.fill();
      g.strokeStyle = L.lit;
      g.lineWidth = Math.max(1, h * 0.14);
      g.beginPath();
      for (let px = from; px < until; px += high * 0.24) {
        const at = Math.min(px + ((feast * high * 0.9) % (high * 0.24)), until);
        g.moveTo(at, top + h * 0.5);
        g.lineTo(Math.min(at + high * 0.1, until), top + h * 0.5);
      }
      g.stroke();
    });
  }

  /** Rings of light on the pool behind a jar that has just been filled. */
  function drawRings(dt) {
    rings = rings.filter((r) => (r.t += dt / 1.5) < 1);
    for (const r of rings) {
      const { x, y } = cells[r.i];
      g.strokeStyle = LIQUIDS[r.c].lit;
      for (let n = 0; n < 3; n += 1) {
        const k = clamp(r.t * 1.4 - n * 0.16);
        if (k <= 0 || k >= 1) continue;
        g.globalAlpha = (1 - k) * 0.4;
        g.lineWidth = Math.max(1, high * 0.012 * (1 - k));
        g.beginPath();
        g.ellipse(x, y - high * 0.45, high * (0.2 + k * 0.75), high * (0.3 + k * 0.6), 0, 0, TAU);
        g.stroke();
      }
      g.globalAlpha = 1;
    }
  }

  /** Move jar `j`'s surface against its own speed `speed`, as a spring that settles. */
  function sway(j, x, dt) {
    const speed = dt ? (x - (j.x || x)) / dt / high : 0;
    j.vel += (-j.lean * 210 - j.vel * 7) * dt - (speed - j.was) * 0.55;
    j.lean = clamp(j.lean + j.vel * dt, -1.1, 1.1);
    Object.assign(j, { was: speed, x });
    if (still()) j.lean = j.vel = 0;
    return Math.abs(j.lean) + Math.abs(j.vel) * 0.05 > 0.01;
  }

  function draw(t, dt) {
    step(dt);
    if (feast >= 0) feast += still() ? FEAST_S : dt;
    pass?.(feast);
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.clearRect(0, 0, canvas.width, canvas.height);
    g.setTransform(dpr, 0, 0, dpr, room.x * dpr, room.y * dpr);
    drawRings(dt);
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.drawImage(back, 0, 0);
    g.setTransform(dpr, 0, 0, dpr, room.x * dpr, room.y * dpr);
    if (feast >= 0) drawFeast();
    const from = new Map(line.filter((p) => p.on).map((p) => [p.from, p]));
    const filling = new Set();
    const late = [];
    const streams = [];
    let busy = line.length > 0 || rings.length > 0 || (feast >= 0 && feast < FEAST_S);
    jars.forEach((j, i) => {
      let { x, y } = cells[i];
      let a = 0;
      j.lift += (j.up - j.lift) * (still() ? 1 : 1 - Math.exp(-dt * 22));
      if (Math.abs(j.up - j.lift) > 0.004) busy = true;
      else j.lift = j.up;
      y -= j.lift * high * 0.09;
      const p = from.get(i);
      if (p) {
        const at = pouring(p);
        ({ x, y, a } = at);
        if (at.stream) {
          streams.push(at.stream);
          filling.add(p.to);
        }
      }
      if (j.shake > 0) {
        j.shake = Math.max(0, j.shake - dt);
        x += Math.sin(j.shake * 55) * j.shake * high * 0.08;
        busy = true;
      }
      if (feast >= 0 && !still()) y -= Math.sin(clamp((feast - i * 0.05) / 0.45) * Math.PI) * high * 0.07;
      if (sway(j, x, dt)) busy = true;
      if (j.full && j.paint < 1) {
        j.paint = still() ? 1 : Math.min(1, j.paint + dt / 0.75);
        busy = true;
      }
      if (p) {
        late.push({ j, x, y, a });
        return;
      }
      drawJar(j, x, y, a, t);
      if (i === marked) drawMark(x, y);
    });
    jars.forEach((j, i) => {
      if (still()) j.chop = 0;
      else if (filling.has(i)) j.chop = 1;
      else j.chop *= Math.exp(-dt * 5);
      if (j.chop > 0.02) busy = true;
      else j.chop = 0;
    });
    for (const s of streams) drawStream(s, t);
    for (const { j, x, y, a } of late) drawJar(j, x, y, a, t);
    drops = drops.filter((d) => (d.life -= dt) > 0);
    for (const d of drops) {
      d.x += d.vx * dt;
      d.y += d.vy * dt;
      d.vy += high * 3.4 * dt;
      g.fillStyle = d.ink ?? LIQUIDS[d.c].color;
      g.globalAlpha = clamp(d.life * 4);
      g.beginPath();
      g.arc(d.x, d.y, d.r, 0, TAU);
      g.fill();
    }
    g.globalAlpha = 1;
    if (medal === "olympian" && feast > LANDS_S && feast < FEAST_S) drawLeaves();
    return busy || drops.length > 0;
  }

  /** The hint's mark over the jar to pour into: an arrow that points at its mouth. */
  function drawMark(x, y) {
    const s = high * 0.05;
    g.save();
    g.translate(x, y - high * 1.05);
    g.beginPath();
    for (const [u, v] of [[-1.3, -2], [0, 0], [1.3, -2]]) g.lineTo(u * s, v * s);
    g.lineCap = g.lineJoin = "round";
    g.strokeStyle = clay().mark;
    g.lineWidth = s * 0.7;
    g.stroke();
    g.restore();
  }

  return {
    place(n, space, scale, ends = false) {
      const { w, h } = space;
      [W, dpr, room] = [w, scale, space];
      const best = grid(n, w, h);
      ({ high, per } = best);
      const pitch = Math.min((w * 0.96) / per, high * 0.74);
      const row = high * (1 + SHELF);
      const spare = Math.max(0, h - best.rows * row - high * ABOVE);
      shelves = Array.from({ length: best.rows }, (_, r) => ({ y: spare / 2 + high * ABOVE + row * r + high }));
      cells = Array.from({ length: n }, (_, i) => {
        const r = Math.floor(i / per);
        const held = Math.min(per, n - r * per);
        return { x: w / 2 + ((i % per) - (held - 1) / 2) * pitch, y: shelves[r].y, row: r };
      });
      const half = ((per - 1) / 2) * pitch + high * PAST;
      shelf = ends ? { from: Math.max(0, w / 2 - half), to: Math.min(w, w / 2 + half), ends } : { from: 0, to: w, ends };
      backdrop();
      const wide = Math.min(pitch, high * 0.6);
      return cells.map((c) => ({ x: c.x - wide / 2, y: c.y - high * 1.04, w: wide, h: high * 1.08 }));
    },
    get block() {
      const top = shelves[0].y - high;
      return { x: room.x + shelf.from, y: room.y + top, w: shelf.to - shelf.from, h: shelves.at(-1).y - top };
    },
    /** How many jars stand in a row: an arrow down goes that far. */
    get perRow() {
      return per;
    },
    /** `best`: it was solved in the fewest pours with no hint. */
    show(round, best = false) {
      gold = best;
      line = [];
      drops = [];
      rings = [];
      feast = round.solved ? FEAST_S : -1;
      won = false;
      pass = medal = null;
      brims = -1;
      marked = -1;
      jars = round.jars.map((jar) => Object.assign(fresh(jar), done(jar) && { of: jar[0] }));
      if (round.solved) for (const j of jars) if (j.full) Object.assign(j, { layers: [], leapt: true }); // the show is over: no splash is left to leap
      if (round.picked >= 0) jars[round.picked].up = 1;
    },
    ring(i) {
      marked = i;
    },
    /** Whether a jar full of liquid `c` stands on the picture by now. */
    served: (c) => jars.some((j) => j.of === c && j.paint > 0.4),
    event(e) {
      if (e.kind === "pick") {
        if (e.was >= 0) {
          jars[e.was].up = 0;
          if (!still() && !e.shown) jars[e.at].shake = 0.24;
        }
        jars[e.at].up = 1;
      } else if (e.kind === "drop") jars[e.at].up = 0;
      else if (e.kind === "no" && !still()) jars[e.at].shake = 0.3;
      else if (e.kind === "pour") {
        jars[e.from].up = 0;
        line.push({ ...e, t: 0, on: false });
      }
    },
    busy: () => line.length > 0,
    frame(t) {
      const dt = clamp(last ? t - last : 0.016, 0, 0.05);
      last = t;
      const more = draw(t, dt);
      if (!more) last = 0;
      return more;
    },
    repaint: backdrop,
  };
}
