// Pour's picture (#1000): jars on shelves, drawn on one canvas. The board itself is always ahead of it (rules.js); the
// pours it is told of wait here for their turn, so no tap waits for them. It asks for frames only while something moves.

import { CAP, done } from "./rules.js";
import { CAVITY, SHAPE, level, over, standing, tipFor, turned } from "./amphora.js";
import { clay as clayOf } from "./clay.js";
import { LANDS_S, beats, much } from "./finish.js";
import { LIQUIDS, drawSymbol } from "./liquids.js";
import { leaf } from "./medals.js";
import { DOWN, LIFT, SEEN, bow, face as faceAt, flow, half, level as calm, nudge, offset } from "./surface.js";

const TAU = Math.PI * 2;
const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
const mix = (a, b, t) => a + (b - a) * t;
const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - (2 - 2 * t) ** 3 / 2);
const out = (t) => 1 - (1 - t) ** 3;

const SHADE = [[0, "#00000058"], [0.05, "#00000030"], [0.11, "#00000014"], [0.2, "#0000"], [0.6, "#0000"], [0.66, "#00000003"], [0.72, "#0000000c"], [0.79, "#0000001e"], [0.86, "#0000003c"], [0.94, "#00000060"], [1, "#00000080"]]; // raw-ok: the shadow on a round jar: none in its middle, where the symbols are
const SHEEN = [[0, "#fff0"], [0.16, "#ffffff26"], [0.42, "#fff0"], [0.6, "#0000"], [1, "#0008"]]; // raw-ok: the same light on the clay
const GLEAM = "#fff"; // raw-ok: light on a wet or a glazed surface, in every palette
const SHADOW = "#000"; // raw-ok: the shadow under a jar, in every palette
/** Under this much of a unit, a liquid's top lets the one beneath it show through. */
const THIN = 0.45;
/** Each liquid's top, seen from above: half way from its color to its light. */
const TOPS = LIQUIDS.map(({ color, lit }) => {
  const [a, b] = [color, lit].map((hex) => [1, 3, 5].map((i) => Number.parseInt(hex.slice(i, i + 2), 16)));
  return `rgb(${a.map((v, i) => Math.round((v + b[i]) / 2))})`; // raw-ok: mixed from a liquid's own colors, in every palette
});
/** Where a surface is worked out between its two ends: close together where its oval turns. */
const ACROSS_IT = Array.from({ length: 21 }, (_, i) => (1 - Math.cos((i / 20) * Math.PI)) / 2);
const NECK = Array.from({ length: 9 }, (_, i) => -0.083 * Math.cos((i / 8) * Math.PI));
/** The gleam on a jar: a streak along its left wall, `k` wide, that swells on the shoulder. */
const streak = (k) => {
  const at = Array.from({ length: 25 }, (_, i) => i / 24);
  const edge = (out) => at.map((q) => {
    const v = mix(0.34, 0.765, q);
    return [-half(v) * 0.84 + out * k * Math.sin(Math.PI * q ** 1.7), v];
  });
  return [...edge(-0.45), ...edge(0.8).reverse()];
};
/** What the glass over a jar's liquids takes up, in jar heights: its half width, and its height. */
const GLASS = { u: 0.25, v: 1.02 };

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
 * - `release()` lets go of what is kept between two frames, as the box is shut or something comes over it;
 * - `frame(t)` draws at `t` seconds and says whether to ask for another; `busy()` whether a pour is still to be seen.
 */
export function createScene(canvas, { still, marks, light, beat }) {
  let g = canvas.getContext("2d");
  const back = document.createElement("canvas");
  const glass = document.createElement("canvas"); // light and shadow on the round wall in front of the liquids, the same for every jar
  let pictures = []; // of each jar as it last stood at rest, { key, canvas }: most jars do, and each is drawn once
  let shells = []; // and of its clay alone, { back, front }, for a jar whose liquids move
  let origin = [0, 0]; // where what `g` draws on begins, in px of the canvas: a picture of one jar is a part of it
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
  const clay = () => clayOf(light());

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

  /** How high the middle of the surface is drawn in a jar that stands. */
  const surface = (j) => {
    const at = standing(Math.max(sum(j.layers), 0.05));
    return at + faceAt(half(at));
  };

  /** The glass, drawn once for this size: shadow along the wall, more on the right, and the gleam. */
  function polish() {
    glass.width = Math.ceil(2 * GLASS.u * high * dpr);
    glass.height = Math.ceil(GLASS.v * high * dpr);
    const c = glass.getContext("2d");
    c.setTransform(high * dpr, 0, 0, -high * dpr, glass.width / 2, glass.height); // jar heights, up from the foot
    const draw = (pts) => {
      c.beginPath();
      for (const p of pts) c.lineTo(p[0], p[1]);
      c.closePath();
    };
    draw(CAVITY);
    c.save();
    c.clip();
    const shade = c.createLinearGradient(-0.222, 0, 0.222, 0);
    for (const [at, color] of SHADE) shade.addColorStop(at, color);
    c.fillStyle = shade;
    c.fillRect(-GLASS.u, 0, 2 * GLASS.u, GLASS.v);
    c.strokeStyle = SHADOW;
    c.globalAlpha = 0.035;
    draw(CAVITY.map(([u, v]) => [u - 0.006, v + 0.004]));
    for (let n = 1; n <= 12; n += 1) {
      c.lineWidth = n * 0.0085;
      c.stroke();
    }
    const neck = c.createLinearGradient(0, 0.78, 0, 0.86); // little of it in the neck: what runs out there is seen
    neck.addColorStop(0, "transparent");
    neck.addColorStop(1, SHADOW);
    c.globalCompositeOperation = "destination-out";
    c.globalAlpha = 0.8;
    c.fillStyle = neck;
    c.fillRect(-GLASS.u, 0.78, 2 * GLASS.u, GLASS.v);
    c.globalCompositeOperation = "source-over";
    c.fillStyle = GLEAM;
    c.globalAlpha = 0.05;
    for (let n = 1; n <= 9; n += 1) {
      draw(streak(n * 0.0048));
      c.fill();
    }
    c.restore();
  }

  const fresh = (jar) => ({ layers: layersOf(jar), full: done(jar), paint: done(jar) ? 1 : 0, up: 0, lift: 0, was: 0, x: 0, chop: 0, shake: 0, bubbles: [] });

  function path(pts, down = 0) {
    g.beginPath();
    for (const p of pts) g.lineTo(p[0], p[1] + down);
  }

  /** The liquids in a jar whose cavity is `local` (turned) and `inside` (px), each drawn over the one above it. Returns the symbols to draw, [liquid, y, size]. */
  function liquids(j, local, inside, x, y, a, t) {
    const [left, right] = [Math.min(...inside.map((p) => p[0])) - 2, Math.max(...inside.map((p) => p[0])) + 2];
    const foot = Math.max(...inside.map((p) => p[1])) + 4;
    const height = (units) => y - (a ? level(local, units) : standing(units)) * high;
    const [cos, sin] = [Math.cos(a), Math.sin(a)];
    const found = [];
    let to = sum(j.layers);
    let over = null; // the liquid on top of this one
    let bared = 0; // how much this one shows through what little is left of that
    for (const [i, l] of j.layers.toReversed().entries()) {
      const from = to - l.n;
      const flat = l.n > 0.001 && across(inside, height(to));
      if (flat) {
        const L = LIQUIDS[l.c];
        const chop = over ? 0 : j.chop;
        const middle = height(to) - high * faceAt(flat.w / high / 2);
        const span = across(inside, middle) ?? flat; // under the shoulder the wall is nearer up there
        const wave = (px) => {
          const u = (px - span.x) / high;
          return middle + high * (offset(l, u, span.w / high / 2) + chop * 0.003 * Math.cos(Math.abs(u) * 48 - t * mix(12, 22, L.quick)));
        };
        const ends = (l.lean || l.dip || chop) && across(inside, wave) || span; // where it meets the wall, higher or lower while it rocks
        const [start, end] = [ends.x - ends.w / 2, ends.x + ends.w / 2];
        const skin = ACROSS_IT.map((q) => {
          const px = mix(start, end, q);
          const py = wave(px);
          const [u, v] = [(px - x) / high, (y - py) / high];
          return [px, py, high * bow(u * cos - v * sin, v * cos + u * sin)];
        });
        const front = [[left, wave(left)], ...skin.map(([px, py, b]) => [px, py + b]), [right, wave(right)]]; // on behind the wall, where it is cut off
        g.lineCap = "butt";
        trace([[left, foot], ...front, [right, foot]]);
        g.fillStyle = L.color;
        g.fill();
        const under = over ? null : j.layers.at(-2 - i);
        const thin = under ? clamp(1 - l.n / THIN) : 0;
        if (!over) face(l, skin, wave, span, chop, t, thin && TOPS[under.c], thin);
        // Light at its top, where its skin climbs the wall: none in front of a symbol.
        const low = Math.max(...skin.map((p) => p[1] + p[2]));
        g.fillStyle = L.lit;
        g.globalAlpha = 0.27;
        for (const k of [1.3, 0.6]) {
          trace([...front, ...skin.toReversed().map(([px, py, b]) => [px, py + b + Math.max(0, low - py - b) * k])]);
          g.fill();
        }
        g.globalAlpha = 1;
        path(front, high * 0.004);
        g.strokeStyle = over ? L.deep : L.lit;
        g.lineWidth = high * (over ? 0.008 : 0.01);
        g.stroke();
        if (over) { // a bowed line is softer than a level one, so it is darker
          g.strokeStyle = SHADOW;
          g.globalAlpha = 0.3;
          g.stroke();
          g.globalAlpha = 1;
          if (bared) {
            g.strokeStyle = L.lit;
            g.globalAlpha = bared;
            g.stroke();
            g.globalAlpha = 1;
          }
        }
        bared = thin;
        // One symbol a unit, in the middle of what is left of it: it sinks with the surface and fades. `thick` keeps it inside its layer in a tilted jar.
        for (let u = Math.floor(from + 0.001); u < to - 0.001; u += 1) {
          const [low, up] = [Math.max(u, from), Math.min(u + 1, to)];
          const part = up - low;
          if (part > 0.5) found.push([l.c, (height(low) + height(up)) / 2, clamp((part - 0.5) / 0.45), Math.abs(height(low) - height(up))]);
        }
        over = L;
      }
      to = from;
    }
    return found;
  }

  /** The top of the liquid, seen from a little above: its oval, the rings where a stream lands, and a glint that slides as it rocks. What is left of a liquid that runs out lets the top `beneath` show through by `thin`: the color never changes at once. */
  function face(l, skin, wave, span, chop, t, beneath, thin) {
    const L = LIQUIDS[l.c];
    trace([...skin.map(([px, py, b]) => [px, py + b]), ...skin.toReversed().map(([px, py, b]) => [px, py - b])]);
    g.fillStyle = TOPS[l.c];
    g.fill();
    if (thin) {
      g.fillStyle = beneath;
      g.globalAlpha = thin;
      g.fill();
      g.globalAlpha = 1;
    }
    const wide = span.w / 2;
    const deep = Math.max(...skin.map((p) => p[2]));
    if (chop > 0) {
      g.strokeStyle = L.deep;
      g.lineWidth = Math.max(0.8, high * 0.005);
      for (let n = 0; n < 3; n += 1) {
        const k = (t * mix(0.7, 1.7, L.quick) + n / 3) % 1;
        g.globalAlpha = chop * (1 - k) * 0.55;
        g.beginPath();
        g.ellipse(span.x, wave(span.x), wide * mix(0.12, 0.95, k), deep * mix(0.12, 0.95, k), 0, 0, TAU);
        g.stroke();
      }
    }
    const px = span.x + wide * clamp(-0.42 + (l.lean ?? 0) * 1.5, -0.8, 0.8);
    g.globalAlpha = L.gloss * 0.8;
    g.fillStyle = GLEAM;
    g.beginPath();
    g.ellipse(px, wave(px) - deep * 0.1, wide * 0.2, deep * 0.3, Math.atan2(wave(px + 1) - wave(px - 1), 2), 0, TAU);
    g.fill();
    g.globalAlpha = 1;
  }

  /** The middle and the width of `inside` along the line `y`, a height or the height at each x, or null outside it. */
  function across(inside, y) {
    const at = typeof y === "function" ? y : () => y;
    const gaps = inside.map(([px, py]) => py - at(px)); // how far under the line each corner is
    const xs = [];
    for (let i = 0; i < inside.length; i += 1) {
      const k = (i + 1) % inside.length;
      if (gaps[i] <= 0 === gaps[k] <= 0) continue;
      xs.push(mix(inside[i][0], inside[k][0], gaps[i] / (gaps[i] - gaps[k])));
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

  /** The outline and the cavity of a jar with the middle of its foot at x,y, turned by `a`, in px; `place` brings any points there, and `local` is the cavity turned only. */
  function form(x, y, a) {
    const place = (pts) => (a ? turned(pts, a) : pts).map(([u, v]) => [x + u * high, y - v * high]);
    const local = a ? turned(CAVITY, a) : CAVITY;
    return { x, y, a, place, local, shape: place(SHAPE), inside: local.map(([u, v]) => [x + u * high, y - v * high]) };
  }

  /** What is behind the liquids: the handles, the clay and the dark inside. */
  function drawBack({ place, shape, inside }, up) {
    const { line, picked, glaze, inside: dark } = clay();
    g.lineCap = g.lineJoin = "round";
    for (const m of [1, -1]) { // the handles
      const h = place([[m * 0.083, 0.93], [m * 0.2, 0.96], [m * 0.245, 0.86], [m * 0.2, 0.73]]);
      g.beginPath();
      g.moveTo(...h[0]);
      g.bezierCurveTo(...h[1], ...h[2], ...h[3]);
      for (const [color, width] of [[up ? picked : line, 0.034], [glaze, 0.02]]) {
        g.strokeStyle = color;
        g.lineWidth = high * width;
        g.stroke();
      }
    }
    trace(shape);
    g.fillStyle = glaze;
    g.fill();
    const [from, to] = place([[-0.24, 0.5], [0.24, 0.5]]);
    const sheen = g.createLinearGradient(...from, ...to);
    for (const [at, color] of SHEEN) sheen.addColorStop(at, color);
    g.fillStyle = sheen;
    g.fill();
    trace(inside);
    g.fillStyle = dark;
    g.fill();
  }

  /** What is in front of them: the glass, the edge of the opening, and the clay's own lines. */
  function drawFront({ x, y, a, place, shape, inside }, up) {
    const { line, picked, glaze, inside: dark } = clay();
    g.save();
    trace(inside);
    g.clip();
    g.translate(x, y);
    g.rotate(a);
    const over = clamp(-2 * Math.sin(a)); // tipped to the left, its right wall is the one in the light
    for (const [side, k] of [[1, 1 - over], [-1, over]]) {
      if (!k) continue;
      g.globalAlpha = k;
      g.scale(side, 1);
      g.drawImage(glass, -GLASS.u * high, -GLASS.v * high, 2 * GLASS.u * high, GLASS.v * high);
    }
    g.restore();
    g.lineCap = g.lineJoin = "round";
    trace(inside); // the edge of the opening, over the liquids' own
    g.strokeStyle = glaze;
    g.lineWidth = Math.max(1, high * 0.005);
    g.stroke();
    trace(shape); // the clay's own line, a key around the neck and rays at the foot
    g.strokeStyle = up ? picked : line;
    g.lineWidth = Math.max(1.5, high * 0.009);
    g.stroke();
    g.lineWidth = Math.max(1, high * 0.006);
    const [mx, my] = place([[0, 1 - 0.112 * SEEN]])[0]; // its mouth, open
    g.beginPath();
    g.ellipse(mx, my, high * 0.112, high * 0.112 * SEEN * Math.abs(Math.cos(a)), a, 0, TAU);
    g.fillStyle = dark;
    g.fill();
    g.stroke();
    g.beginPath();
    const ring = (u) => SEEN * Math.cos(a) * Math.sqrt(Math.max(0, 0.083 ** 2 - u * u)); // what goes round the neck bows with it
    const stroke = (pts) => place(pts).forEach((p, i) => g[i ? "lineTo" : "moveTo"](...p));
    const round = (pts) => stroke(pts.map(([u, v]) => [u, v - ring(u)]));
    for (const v of [0.876, 0.95]) round(NECK.map((u) => [u, v]));
    for (let i = 0; i < 4; i += 1) {
      const u = -0.066 + i * 0.037;
      round([[u, 0.888], [u, 0.938], [u + 0.026, 0.938], [u + 0.026, 0.905], [u + 0.012, 0.905]]);
    }
    for (let i = -3; i <= 3; i += 1) stroke([[i * 0.024, 0.03], [i * 0.034, 0.085]]);
    g.stroke();
  }

  /** How far the wreaths glow, 0 to 1: at the end of the show they do, and go on. */
  const shining = () => (feast < 0 ? 0 : ease(clamp((feast - 2.7) / 1.2)));

  /** The sign on a full jar. */
  function drawSign(j, { x, y, a, place }) {
    const [cx, cy] = place([[0, 0.47]])[0];
    const L = LIQUIDS[j.of];
    const held = sum(j.layers);
    const shine = shining();
    if (shine) {
      const glow = g.createRadialGradient(cx, cy, 0, cx, cy, high * 0.27);
      for (const [at, a] of [[0, 107], [0.5, 66], [1, 0]]) glow.addColorStop(at, `${gold ? clay().gold : L.lit}${Math.round(a * shine).toString(16).padStart(2, "0")}`);
      g.fillStyle = glow;
      g.fillRect(cx - high * 0.27, cy - high * 0.27, high * 0.54, high * 0.54);
    }
    g.save();
    if (held < CAP && !a) { // it empties at the end: the sign stays, light on the dark clay, and dark on what is left
      wreath(j.of, cx, cy, j.paint, L.lit, gold ? clay().gold : clay().line);
      g.beginPath();
      g.rect(x - high, y - surface(j) * high, high * 2, high);
      g.clip();
    }
    if (held > 0.001) wreath(j.of, cx, cy, j.paint, L.ink);
    g.restore();
  }

  /** Jar `j` with the middle of its foot at x,y, turned by `a`. Its clay comes from the pictures of jar `home`, if it stands there or right above. Returns what draws its symbols: they go over everything that moves. */
  function drawJar(j, x, y, a, t, home = -1) {
    const at = form(x, y, a);
    const shell = home < 0 ? null : shellOf(home);
    const hop = shell && y - cells[home].y;
    g.save();
    g.lineCap = g.lineJoin = "round";
    if (shell) stamp(home, cells[home].y, shell.back, hop);
    else drawBack(at, j.up);
    g.save();
    trace(at.inside);
    g.clip();
    const found = liquids(j, at.local, at.inside, x, y, a, t);
    drawBubbles(j, x, y);
    g.restore();
    if (shell) stamp(home, cells[home].y, shell.front, hop);
    else drawFront(at, j.up);
    if (j.paint > 0) drawSign(j, at);
    g.restore();
    return () => {
      if (j.paint >= 0.02 || !marks()) return;
      g.save();
      if (a) { // a thin layer's may reach the wall
        trace(at.inside);
        g.clip();
      }
      for (const [c, my, k, thick] of found) {
        const room = across(at.inside, my);
        g.globalAlpha = k;
        if (room) drawSymbol(g, c, room.x, my, Math.min(high * 0.1 * clamp(room.w / (high * 0.16), 0.4, 1), thick * 0.9));
      }
      g.restore();
    };
  }

  /** Where the picture of jar `i` begins with its foot at `y`, in px of the canvas: whole ones, so that it is the same as drawn there. */
  const corner = (i, y) => [Math.floor((room.x + cells[i].x - high * 0.27) * dpr), Math.floor((room.y + y - high * 1.03) * dpr)];
  /** What `paint` draws of jar `i`, as a picture on `own`. */
  function picture(i, y, own, paint) {
    const [left, top] = corner(i, y);
    own.width = Math.ceil(high * 0.54 * dpr) + 1;
    own.height = Math.ceil(high * 1.16 * dpr) + 1; // down to its shadow, lifted or not
    const was = [g, origin];
    [g, origin] = [own.getContext("2d"), [left, top]];
    inRoom();
    paint();
    [g, origin] = was;
    return own;
  }
  /** Back to px of the room. */
  const inRoom = () => g.setTransform(dpr, 0, 0, dpr, room.x * dpr - origin[0], room.y * dpr - origin[1]);
  /** Put the picture of jar `i` with its foot at `y` where it was made, or `down` from there. */
  function stamp(i, y, own, down = 0) {
    const [left, top] = corner(i, y);
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.drawImage(own, left - origin[0], top - origin[1] + down * dpr);
    inRoom();
  }
  /** The clay of jar `i` where it stands, behind its liquids and in front of them. */
  function shellOf(i) {
    if (!shells[i]) {
      const at = form(cells[i].x, cells[i].y, 0);
      const [back, front] = [drawBack, drawFront].map((part) => picture(i, at.y, document.createElement("canvas"), () => part(at, 0)));
      shells[i] = { back, front };
    }
    return shells[i];
  }
  /** All that a jar at rest shows: what is in it, whether it is lifted, and its symbols or its sign, which is whole by then. */
  const looks = (j) => `${j.layers.map((l) => `${l.c}:${l.n}`)} ${j.up} ${marks()} ${j.full ? `${gold} ${shining()}` : ""}`;
  /** Jar `i` at rest, lifted to `y` or not: from its picture, made anew when what it shows has changed. */
  function drawCalm(j, i, y) {
    const key = looks(j);
    if (pictures[i]?.key !== key) {
      const own = picture(i, y, pictures[i]?.canvas ?? document.createElement("canvas"), () => {
        drawShadow(cells[i], j.up);
        drawJar(j, cells[i].x, y, 0, 0, j.up ? -1 : i)();
      });
      pictures[i] = { key, canvas: own };
    }
    stamp(i, y, pictures[i].canvas);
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
    a.bubbles = [];
    p.whole = sum(a.layers);
    p.top = a.layers.at(-1).n;
    if (b.layers.at(-1)?.c !== p.c) b.layers.push({ ...b.layers.at(-1), c: p.c, n: 0 }); // it moves as the surface it lands on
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
      near,
      stream: k > 0 && k < 1 ? { ...mouth, to: p.to, c: p.c, side: p.side, k } : null,
    };
  }

  function drawStream(s, t) {
    const L = LIQUIDS[s.c];
    const end = topOf(s.to);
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
    if (to === 1 && !still() && Math.random() < 0.4) splash(s.to, end, s.c);
  }
  /** Where the surface in jar `i` is on the board. */
  const topOf = (i) => cells[i].y - surface(jars[i]) * high;
  const splash = (i, y, c) => drops.push({ x: cells[i].x, y, from: i, floor: y, vx: (Math.random() - 0.5) * high * 0.35, vy: -high * (0.25 + Math.random() * 0.3), r: high * (0.004 + Math.random() * 0.005), c, life: 0.3 });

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

  /** Move the surfaces in jar `j` against its own speed along the shelf; a stream that lands makes a dent. */
  function sway(j, x, dt) {
    const speed = dt ? (x - (j.x || x)) / dt / high : 0;
    const push = (speed - j.was) * 0.55;
    Object.assign(j, { was: speed, x });
    if (!still()) return flow(j.layers, push, j.chop > 0.9 ? 1 : 0, dt);
    calm(j.layers);
    return false;
  }

  /** Jar `i` was lifted or put down: its surface feels it. */
  const rock = (i, by) => !still() && nudge(jars[i].layers, by);

  /** The bubbles a stream takes down with it: they rise on either side of the symbols, wobbling, and are gone at the surface. */
  function bubble(j, filling, dt) {
    const top = j.layers.at(-1);
    if (!top) j.bubbles = [];
    else if (filling && LIQUIDS[top.c].gloss > 0.5 && j.bubbles.length < 6 && Math.random() < dt * 14) {
      const deep = Math.min(0.13, standing(sum(j.layers)) - standing(sum(j.layers) - top.n));
      if (deep > 0.03) j.bubbles.push({ u: (Math.random() < 0.5 ? -1 : 1) * mix(0.066, 0.105, Math.random()), down: mix(0.4, 0.95, Math.random()) * deep, r: mix(0.004, 0.009, Math.random()), t: Math.random() * 6 });
    }
    for (const b of j.bubbles) {
      b.t += dt;
      b.down -= dt * mix(0.1, 0.24, LIQUIDS[top.c].quick) * (0.6 + b.r * 60);
    }
    j.bubbles = j.bubbles.filter((b) => b.down > 0);
    return j.bubbles.length > 0;
  }
  function drawBubbles(j, x, y) {
    if (!j.bubbles.length) return;
    const L = LIQUIDS[j.layers.at(-1).c];
    const top = y - surface(j) * high;
    g.strokeStyle = L.lit;
    g.lineWidth = Math.max(0.8, high * 0.0035);
    for (const b of j.bubbles) {
      const px = x + (b.u + Math.sin(b.t * 9) * 0.004) * high;
      const py = top + b.down * high;
      g.globalAlpha = clamp(b.down * 40);
      g.beginPath();
      g.arc(px, py, b.r * high, 0, TAU);
      g.stroke();
    }
    g.globalAlpha = 1;
  }

  /** The shadow under the jar that stands at `cell`: fainter and wider the higher it is lifted, 0 to 1, and `gone` with it when it goes to pour. */
  function drawShadow({ x, y }, up, gone = 0) {
    const wide = high * mix(0.15, 0.185, up);
    g.fillStyle = SHADOW;
    for (const k of [1, 0.8, 0.6]) {
      g.globalAlpha = mix(0.2, 0.09, up) * (1 - gone);
      g.beginPath();
      g.ellipse(x, y + high * 0.006, wide * k, wide * k * 0.13, 0, 0, TAU);
      g.fill();
    }
    g.globalAlpha = 1;
  }

  function drawDrops(some, dt) {
    for (const d of some) {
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
  }

  function draw(t, dt) {
    if (!back.width) { // let go
      backdrop();
      polish();
    }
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
    const into = new Set([...from.values()].map((p) => p.to));
    const filling = new Set();
    const late = [];
    const streams = [];
    const symbols = []; // of the jars that stand: over the streams and the splashes, under a jar that is carried past
    let busy = line.length > 0 || rings.length > 0 || (feast >= 0 && feast < FEAST_S);
    jars.forEach((j, i) => {
      let { x, y } = cells[i];
      let [a, near] = [0, 0];
      j.lift += (j.up - j.lift) * (still() ? 1 : 1 - Math.exp(-dt * 22));
      const hops = feast >= 0 && !still() && feast < i * 0.05 + 0.45;
      let moves = hops || into.has(i) || j.chop > 0 || j.shake > 0 || j.bubbles.length > 0;
      if (Math.abs(j.up - j.lift) > 0.004) moves = true;
      else j.lift = j.up;
      y -= j.lift * high * 0.09;
      const p = from.get(i);
      if (p) {
        const at = pouring(p);
        ({ x, y, a, near } = at);
        if (at.stream) {
          streams.push(at.stream);
          filling.add(p.to);
        }
      }
      if (j.shake > 0) {
        j.shake = Math.max(0, j.shake - dt);
        x += Math.sin(j.shake * 55) * j.shake * high * 0.08;
      }
      if (hops) y -= Math.sin(clamp((feast - i * 0.05) / 0.45) * Math.PI) * high * 0.07;
      if (feast >= 0) { // in the show most jars stand still for most of it
        const now = looks(j);
        if (now !== j.seen) moves = true;
        j.seen = now;
      }
      if (sway(j, x, dt)) moves = true;
      if (j.full && j.paint < 1) {
        j.paint = still() ? 1 : Math.min(1, j.paint + dt / 0.75);
        moves = true;
      }
      if (moves) busy = true; // the last picture is always that of a jar at rest
      if (p || moves) drawShadow(cells[i], Math.max(j.lift, near), near);
      if (p) {
        late.push({ j, x, y, a });
        return;
      }
      if (moves) symbols.push(drawJar(j, x, y, a, t, x === cells[i].x && (hops || y === cells[i].y) && !j.up ? i : -1));
      else drawCalm(j, i, y);
      if (i === marked) drawMark(x, y);
    });
    jars.forEach((j, i) => {
      if (bubble(j, filling.has(i) && !still(), dt)) busy = true;
      if (still()) j.chop = 0;
      else if (filling.has(i)) j.chop = 1;
      else j.chop *= Math.exp(-dt * 5);
      if (j.chop > 0.02) busy = true;
      else j.chop = 0;
    });
    for (const s of streams) drawStream(s, t);
    for (const d of drops) if (d.from >= 0) { // it goes up with the surface it came from
      const floor = topOf(d.from);
      d.y += floor - d.floor;
      d.floor = floor;
    }
    drops = drops.filter((d) => (d.life -= dt) > 0 && !(d.y > d.floor)); // one that is back at the surface is gone
    drawDrops(drops.filter((d) => d.from >= 0), dt);
    for (const draw of symbols) draw();
    for (const { j, x, y, a } of late) drawJar(j, x, y, a, t)();
    drawDrops(drops.filter((d) => !(d.from >= 0)), dt);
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
      polish();
      pictures = [];
      shells = [];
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
          rock(e.was, -DOWN);
          if (!still() && !e.shown) jars[e.at].shake = 0.24;
        }
        jars[e.at].up = 1;
        rock(e.at, LIFT);
      } else if (e.kind === "drop") {
        jars[e.at].up = 0;
        rock(e.at, -DOWN);
      } else if (e.kind === "no" && !still()) jars[e.at].shake = 0.3;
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
    /** Let go of the kept pictures, which are large: each is made again when it is next drawn. An empty canvas gives its memory back at once. */
    release() {
      const kept = [back, glass, ...pictures.flatMap((p) => p?.canvas ?? []), ...shells.flatMap((s) => (s ? [s.back, s.front] : []))];
      for (const c of kept) c.width = c.height = 0;
      pictures = [];
      shells = [];
    },
    repaint() {
      if (back.width) backdrop(); // let go, it is made when it is next drawn
      pictures = [];
      shells = [];
    },
  };
}
