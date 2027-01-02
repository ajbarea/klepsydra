// The finish of a month and of a year (#1313), over the whole calendar. A month: its last drop falls, the vessel brims over, fountains rise round it,
// and it is carried to its place on the shelf. A year: the twelve vessels pour together into the prize amphora, all in gold. Each picture follows
// from its second alone, so a show can be skipped, begun again, or stand still at its best moment. It takes no time while none is on.
import { clay } from "./clay.js";
import { beats } from "./finish.js";
import { guestOf, regulars } from "./guests.js";
import { LIQUIDS } from "./liquids.js";
import { leaf } from "./medals.js";
import { EIGHTH, LINE_S } from "./samples.js";
import { PRIZE, VESSELS, drawPattern, drawVessel, heightOf, lopsided, mouthOf, sideOf } from "./vessels.js";

const TAU = Math.PI * 2;
const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
const mix = (a, b, t) => a + (b - a) * t;
const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - (2 - 2 * t) ** 3 / 2);
const out = (t) => 1 - (1 - t) ** 3;
/** How far `t` is on its way from `a` to `b`, of 1. */
const span = (t, a, b) => clamp((t - a) / (b - a));
/** A number from 0 to 1 that is the same for the same `n`. */
const chance = (n) => {
  const v = Math.sin(n * 127.1 + 311.7) * 43758.5453;
  return v - Math.floor(v);
};

/** ms: a press this soon after a show began still belongs to what opened it. */
const GRACE = 300;
/** Seconds from where the fountains end until all of it has come down: as long there is water under them. */
const DRY = 0.7;
/** Gold as a liquid, for what the twelve become in the amphora. */
const GOLD = LIQUIDS.find((l) => l.name === "honey");

/** The seconds of a month's finish. The first line of the song begins as the vessel brims over, and ends on the organ's own chord. */
const M = { glide: 1.1, falls: 1.25, lands: 1.85, brims: 2.7, jets: [3.24, 3.78, 4.32], off: 7.8, leaves: 8.2, home: 9.4, end: 10, still: 5.2 };
/** And of a year's. The song begins with the first vessel that pours, one more with each eighth; its third line with the gold that runs over. */
const Y = { up: 0.1, each: 0.09, glide: 1.9, pours: 2.7, full: 8.7, leaves: 15.2, home: 17.1, end: 17.8, still: 12 };
Y.brims = Y.pours + 2 * LINE_S;
Y.jets = Array.from({ length: 6 }, (_, i) => Y.brims + (i + 1) * 2 * EIGHTH);
Y.off = Y.pours + 4 * LINE_S - 1.2;

const SHOWS = {
  month: { ...M, heart: M.brims + 0.3, sounds: [[M.falls, "krotala"], [M.lands - 0.35, "full"], [M.brims, "drum"], [M.brims, "line"], ...M.jets.map((t) => [t, "drum"]), [M.brims + 9 * EIGHTH, "organ"], [M.home, "down"]] },
  year: { ...Y, heart: Y.brims + 0.3, sounds: [[Y.up, "lift"], [Y.up + 0.5, "lift"], [Y.up + 1, "lift"], [Y.pours, "song"], ...Array.from({ length: 8 }, (_, i) => [Y.pours + i * 6 * EIGHTH, "drum"]), [Y.full, "krotala"], [Y.home - 0.3, "down"], [Y.home, "down"]] },
};
for (const { sounds } of Object.values(SHOWS)) sounds.sort(([a], [b]) => a - b); // `beats` takes them in turn
/** What is heard of one that stands still. */
const ONE = { month: ["drum", "line"], year: ["drum", "song"] };

/**
 * The shows for the calendar, with the box's own `el`, `button`, `say`, `still`, `sound`, `beat`, `light` and `cast`. Returns `page`, which lies over the
 * calendar while one is `on`, `begin(show)`, `skip()`, `stop()` and `repaint()`.
 */
export function createFestival({ el, button, say, still, sound, beat, light, cast }) {
  const canvas = el("canvas");
  canvas.setAttribute("aria-hidden", "true");
  const g = canvas.getContext("2d");
  const name = el("h3", "box-fest-name");
  const words = el("p");
  const word = el("div", "box-fest-word", name, words);
  const guests = el("ul", "box-fest-guests");
  guests.setAttribute("aria-hidden", "true");
  const onward = button("box-act", "");
  onward.addEventListener("click", (e) => e.detail || skip()); // a screen reader's; a press has been heard as it went down
  const page = el("div", "box-fest", canvas, word, guests, el("div", "box-row", onward));
  page.hidden = true;

  let act = null; // the show that is on
  let raf = 0;
  let [W, H, top, floor, free, dpr] = [0, 0, 0, 0, 0, 1]; // the canvas, and the room on it: between which heights, and how wide round its middle, in px

  function measure() {
    const all = canvas.getBoundingClientRect();
    [W, H] = [all.width, all.height];
    dpr = Math.min(devicePixelRatio || 1, 2);
    canvas.width = Math.round(W * dpr);
    canvas.height = Math.round(H * dpr);
    const [said, seated] = [word, guests].map((e) => e.getBoundingClientRect());
    const beside = said.right <= seated.left; // on a phone on its side they stand left and right of it, and it has all of the height
    [top, floor, free] = beside ? [page.getBoundingClientRect().top - all.top, H - 24, seated.left - said.right] : [said.bottom - all.top, seated.top - all.top - clamp(H * 0.045, 12, 44), W];
    act.places = null;
  }
  /** Where `r`, a rectangle of the page, is on the canvas. */
  const here = (r) => {
    const all = canvas.getBoundingClientRect();
    return { x: r.x - all.x, y: r.y - all.y, w: r.w, h: r.h };
  };
  const between = (a, b, k) => Object.fromEntries(["x", "y", "w", "h"].map((s) => [s, mix(a[s], b[s], k)]));

  // ------------------------------------------------------------ the water
  /** The light of liquid `L` behind x,y, `r` px wide. */
  function glow(x, y, r, L, much) {
    if (much <= 0) return;
    const light = g.createRadialGradient(x, y, 0, x, y, r);
    light.addColorStop(0, L.color);
    light.addColorStop(1, `${L.color}00`); // to nothing of itself: to "transparent" it would go by way of grey
    g.globalAlpha = much;
    g.fillStyle = light;
    g.fillRect(x - r, y - r, r * 2, r * 2);
    g.globalAlpha = 1;
  }
  /** What has run over lies round the foot, `r` px wide. */
  function pool(x, y, r, L, t) {
    if (r < 2) return;
    const flat = 0.075;
    const deep = g.createLinearGradient(0, y - r * flat, 0, y + r * flat);
    deep.addColorStop(0, L.color);
    deep.addColorStop(1, L.deep);
    g.beginPath();
    g.ellipse(x, y, r, r * flat, 0, 0, TAU);
    g.fillStyle = deep;
    g.fill();
    g.strokeStyle = L.lit;
    g.lineWidth = 1.5;
    g.stroke();
    for (let n = 0; n < 4; n += 1) { // rings go out over it
      const k = (t * 0.42 + n / 4) % 1;
      g.globalAlpha = (1 - k) * 0.55 * Math.min(1, k * 6);
      g.beginPath();
      g.ellipse(x, y, r * k, r * flat * k, 0, 0, TAU);
      g.stroke();
    }
    g.globalAlpha = 1;
  }
  /** What comes down the front of it, in tongues: `k` of the way is done, and `ebb` is what is left of it. */
  function apron(m, { mouth, high }, k, ebb, t, L) {
    if (k <= 0 || ebb <= 0) return;
    const side = sideOf(m, 40);
    const foot = mouth.y + side[0][0] * high;
    const tall = side[0][0];
    const halfAt = (down) => side[Math.min(40, Math.round((down / tall) * 40))][1];
    const many = 120;
    const low = (u) => { // how far down it has come at `u` of the way across
      const tongue = 0.5 + 0.5 * Math.cos(u * Math.PI * 9 + m);
      const own = chance(Math.floor((u * 9 + m / Math.PI + 1) / 2) + m * 7);
      return tall * ebb * Math.min(0.74, (0.05 + (0.1 + 0.5 * own) * tongue ** 1.6 * Math.sin(Math.PI * u) ** 0.4) * k + 0.01 * Math.sin(t * 5 + u * 17));
    };
    const edge = Array.from({ length: many + 1 }, (_, i) => {
      const u = i / many;
      const d = Math.max(0, low(u));
      return [mouth.x + (u * 2 - 1) * halfAt(d) * high, foot - (tall - d) * high];
    });
    g.beginPath();
    g.moveTo(mouth.x - side[0][1] * high, mouth.y);
    for (const p of edge) g.lineTo(...p);
    g.lineTo(mouth.x + side[0][1] * high, mouth.y);
    g.closePath();
    const sheen = g.createLinearGradient(mouth.x - side[0][1] * high, 0, mouth.x + side[0][1] * high, 0);
    for (const [at, ink] of [[0, L.deep], [0.22, L.color], [0.36, L.lit], [0.5, L.color], [1, L.deep]]) sheen.addColorStop(at, ink);
    g.fillStyle = sheen;
    g.fill();
    g.beginPath();
    for (const p of edge) g.lineTo(...p);
    g.strokeStyle = L.lit;
    g.lineWidth = Math.max(1, high * 0.007);
    g.stroke();
  }
  /** What runs over the lip of vessel `m`, whose mouth is at `mouth`, and down both its sides; `k` of the way is done, and `gone` of it has run dry again. */
  function sheets(m, { mouth, high }, k, gone, t, L) {
    const n = 44;
    const side = sideOf(m, n);
    const from = Math.floor(gone * n);
    const until = Math.ceil(k * n);
    if (until <= from) return;
    const foot = mouth.y + side[0][0] * high;
    const wide = (i) => high * 0.03 * (0.55 + 0.45 * Math.sin(i * 0.55 - t * 11)) * Math.min(1, (until - i) / 4, (i - from + 1) / 3);
    for (const s of [1, -1]) {
      const edge = side.slice(from, until + 1).map(([y, w], i) => [mouth.x + s * (w * high + wide(from + i)), foot - y * high]);
      g.beginPath();
      for (const [x, y] of edge) g.lineTo(x, y);
      for (const [y, w] of side.slice(from, until + 1).reverse()) g.lineTo(mouth.x + s * (w * high - high * 0.008), foot - y * high);
      g.closePath();
      g.fillStyle = L.color;
      g.fill();
      g.beginPath();
      for (const [x, y] of edge) g.lineTo(x, y);
      g.strokeStyle = L.lit;
      g.lineWidth = Math.max(1, high * 0.005);
      g.stroke();
    }
  }
  /**
   * A fountain at x,y from second `on` to `off`: `high` px at its top, and `wide` of that to each side. It opens like a palm: strands that rise and bend over,
   * each `size` px thick, and drops that fall off them. They come down `deep` px under where they rose.
   */
  function jet({ x, y, high, wide, strands = 7, size, L, seed, deep = 0 }, t, on, off) {
    if (!deep) wide = Math.min(wide, (free * 0.05) / high); // on a narrow screen they stand closer
    const life = 1.1 + 0.25 * (high / 500);
    const head = out(span(t, on, on + life * 0.8));
    const tail = span(t, off, off + life * 0.7) ** 2;
    if (head <= 0 || tail >= 1) return;
    const mid = (strands - 1) / 2;
    const all = Array.from({ length: strands }, (_, i) => {
      const k = (i - mid) / mid;
      const tall = high * (1 - 0.42 * k * k) * (1 + 0.025 * Math.sin(t * 3.1 + seed + i * 1.7));
      const far = high * wide * k * 1.5;
      const last = (1 + Math.sqrt(1 + deep / tall)) / 2;
      return { k, far: far * last, at: (q) => { const p = q * last; return [x + far * p, y - tall * 4 * p * (1 - p)]; } };
    });
    // The outer ones first, and the darker: the middle one stands before them.
    for (const { k, at } of all.toSorted((p, q) => Math.abs(q.k) - Math.abs(p.k))) {
      const until = Math.abs(k) < 0.01 ? Math.min(head, deep ? 0.3 : 0.5) : head; // the middle one goes straight up, and comes down in drops
      if (until <= tail) continue;
      const thick = size * (1.15 - 0.45 * Math.abs(k));
      const way = () => {
        g.beginPath();
        for (let n = 0; n <= 18; n += 1) g.lineTo(...at(mix(tail, until, n / 18)));
      };
      way();
      g.strokeStyle = Math.abs(k) > 0.8 ? L.deep : L.color;
      g.lineWidth = thick;
      g.stroke();
      way();
      g.strokeStyle = L.lit;
      g.lineWidth = Math.max(1, thick * 0.26);
      g.globalAlpha = 0.55;
      g.setLineDash([high * 0.16, high * 0.05, high * 0.04, high * 0.09]);
      g.lineDashOffset = -t * high * 0.9 + k * 40;
      g.stroke();
      g.setLineDash([]);
      g.globalAlpha = 1;
    }
    for (const ink of ["color", "lit"]) { // the drops: round, and each on a way of its own
      g.beginPath();
      for (let n = ink === "lit" ? 1 : 0; n < 34; n += 2) {
        const born = Math.floor((t - on) / life - n / 34);
        if (born < 0) continue;
        const p = (((t - on) / life - n / 34) % 1 + 1) % 1;
        if (on + (born + n / 34) * life > off) continue;
        const own = chance(seed * 977 + n * 13.7 + born * 5.3) * 2 - 1;
        const tall = high * (1.12 - 0.5 * own * own);
        const r = size * (0.2 + 0.3 * chance(n * 3.1 + born)) * (1 - p * 0.35);
        const [px, py] = [x + high * wide * own * 1.75 * p, y - tall * 4 * p * (1 - p)];
        g.moveTo(px + r, py);
        g.arc(px, py, r, 0, TAU);
      }
      g.fillStyle = L[ink];
      g.fill();
    }
    // Where it leaves the water, and where it comes back.
    g.strokeStyle = L.lit;
    g.lineWidth = Math.max(1, size * 0.16);
    for (const [px, much] of [...(deep ? [] : [[x, 1 - tail]]), ...[all[0], all.at(-1)].map(({ far }) => [x + far, span(head, 0.96, 1) * (1 - tail)])]) {
      const k = (t * 1.7 + seed * 0.37) % 1;
      g.globalAlpha = (1 - k) * much;
      g.beginPath();
      g.ellipse(px, y + deep, size * (1 + 3.4 * k), size * (0.3 + 0.9 * k), 0, 0, TAU);
      g.stroke();
    }
    g.globalAlpha = 1;
  }
  function drop(x, y, r, L) {
    g.beginPath();
    g.moveTo(x, y - r * 2.4);
    g.bezierCurveTo(x + r * 0.3, y - r * 1.3, x + r, y - r * 0.7, x + r, y);
    g.arc(x, y, r, 0, Math.PI);
    g.bezierCurveTo(x - r, y - r * 0.7, x - r * 0.3, y - r * 1.3, x, y - r * 2.4);
    g.fillStyle = L.color;
    g.fill();
    g.strokeStyle = L.lit;
    g.lineWidth = Math.max(1, r * 0.22);
    g.stroke();
  }

  // ------------------------------------------------------------ a month
  function drawMonth(t) {
    const m = (act.of % 100) - 1;
    const L = LIQUIDS[VESSELS[m].liquid];
    const room = floor - top;
    const middle = { x: W / 2 - Math.min(free * 0.33, room * 0.62), y: top + room * 0.2, w: Math.min(free * 0.66, room * 1.24), h: room * 0.8 };
    act.places ??= { from: here(act.from()), to: here(act.to()) };
    const go = ease(span(t, 0, M.glide));
    const back = ease(span(t, M.leaves, M.home));
    const box = back ? between(middle, act.places.to, back) : between(act.places.from, middle, go);
    const ebb = 1 - ease(span(t, M.off, M.off + 0.8));
    const wide = Math.min(free * 0.47, room * 1.5);
    const tall = Math.min(room, free * 1.1);
    glow(W / 2, top + room * 0.55, room * 0.95, L, 0.34 * out(span(t, M.lands, M.brims + 0.6)) * ebb);
    pool(W / 2, floor, wide * out(span(t, M.brims, M.brims + 1)) * (1 - ease(span(t, M.off + DRY, M.off + DRY + 0.7))), L, t);
    for (const [k, on] of M.jets.entries()) for (const s of [1, -1]) {
      jet({ x: W / 2 + s * wide * (free < 700 ? [0.56, 0.72, 0.88] : [0.46, 0.63, 0.8])[k], y: floor + room * [0.03, 0, -0.03][k], high: tall * [0.5, 0.74, 1][k], wide: [0.2, 0.17, 0.13][k], strands: free < 700 ? 5 : 7, size: Math.max(2.5, tall * 0.014 - 1.5 * (free < 700)), L, seed: k * 2 + (s > 0) }, t, on, M.off);
    }
    const short = heightOf(act.days - 1, act.days);
    const rises = span(t, M.lands, M.brims - 0.35);
    const up = t < M.lands ? (act.again ? mix(1, short, go) : short) : mix(short, 1, out(rises));
    const shakes = span(t, M.brims - 0.5, M.brims); // it holds its breath
    const over = t < M.brims ? 0.05 * shakes : 0.05 * ebb * (0.75 + 0.25 * Math.sin(t * 8));
    const wave = t < M.lands ? 0 : 1.4 * (1 - span(t, M.lands, M.lands + 1.4)) + 0.5 * (t > M.brims) * ebb;
    const at = drawVessel(g, m, box, { up, days: box.h > 150 ? act.days : 0, light: light(), wave, t, over: back ? 0 : over });
    if (t >= M.brims && ebb > 0) {
      sheets(m, at, span(t, M.brims, M.brims + 0.5), span(t, M.off - 0.1, M.off + 0.7), t, L);
      apron(m, at, out(span(t, M.brims, M.brims + 1.3)), ebb, t, L);
    }
    drawPattern(g, m, box, span(t, M.brims, M.brims + 0.7) * (1 - back)); // what is on it comes out as it brims over, over all that runs down: each month is known by its own
    if (t > M.falls && t < M.lands) drop(at.mouth.x, mix(-20, at.surface.y, span(t, M.falls, M.lands) ** 2), Math.max(7, room * 0.022), L);
  }

  // ------------------------------------------------------------ a year
  /**
   * Where the twelve stand round the amphora, whose mouth is at `at`: on a half ellipse over it, the first at the left and low, as the sun goes, all as far from
   * each other. Returns the `size` of each, and { x, y, s: the side it pours to } of every one.
   */
  function arch(room, at) {
    const most = Math.min(room * 0.27, free * 0.17);
    const rx = Math.min(free / 2 - most * 0.55, room * 1.3);
    const ry = at.y - top - most * 0.62;
    const way = [[0, -ry, 0]];
    for (let n = 1; n <= 200; n += 1) {
      const a = (n / 200) * (Math.PI / 2);
      const p = [rx * Math.sin(a), -ry * Math.cos(a)];
      way.push([...p, way.at(-1)[2] + Math.hypot(p[0] - way.at(-1)[0], p[1] - way.at(-1)[1])]);
    }
    const step = way.at(-1)[2] / 6.5; // with room in the middle, for what rises there
    const spots = Array.from({ length: 6 }, (_, k) => way.find((p) => p[2] >= step * (k + 1)));
    const size = Math.min(most, step * 1.12);
    return { size, spots: Array.from({ length: 12 }, (_, i) => {
      const s = i < 6 ? 1 : -1;
      const [x, y] = spots[i < 6 ? 5 - i : i - 6];
      return { s, x: W / 2 - s * x, y: at.y + y - most * 0.05 };
    }) };
  }
  /** What vessel `i` pours from `a` into the mouth at `b`: `head` and `tail` of it are on their way, of 1. */
  function stream(a, b, wide, L, head, tail, t) {
    if (head <= tail) return;
    const turn = { x: mix(a.x, b.x, 0.62), y: Math.min(a.y, b.y) - Math.abs(a.x - b.x) * 0.16 };
    const at = (k) => [0, 1].map((d) => { const p = ["x", "y"][d]; return (1 - k) ** 2 * a[p] + 2 * k * (1 - k) * turn[p] + k * k * b[p]; });
    const turns = g.createLinearGradient(a.x, a.y, b.x, b.y);
    for (const [k, ink] of [[0, L.color], [0.45, L.color], [1, GOLD.color]]) turns.addColorStop(k, ink);
    g.beginPath();
    for (let n = 0; n <= 20; n += 1) g.lineTo(...at(mix(tail, head, n / 20)));
    g.strokeStyle = turns;
    g.lineWidth = wide;
    g.stroke();
    g.strokeStyle = L.lit;
    g.lineWidth = Math.max(1, wide * 0.2);
    g.globalAlpha = 0.6;
    g.setLineDash([wide * 4, wide * 2, wide, wide * 3]);
    g.lineDashOffset = -t * wide * 30;
    g.stroke();
    g.setLineDash([]);
    g.globalAlpha = 1;
  }
  /** The sun behind what is won. */
  function rays(x, y, r, much, t) {
    if (much <= 0) return;
    const light = g.createRadialGradient(x, y, r * 0.1, x, y, r);
    light.addColorStop(0, GOLD.lit);
    light.addColorStop(1, `${GOLD.lit}00`);
    g.globalAlpha = 0.24 * much;
    g.fillStyle = light;
    g.beginPath();
    for (let i = 0; i < 20; i += 1) {
      const a = (i / 20) * TAU + t * 0.05;
      g.moveTo(x, y);
      g.lineTo(x + Math.cos(a - 0.075) * r, y + Math.sin(a - 0.075) * r);
      g.lineTo(x + Math.cos(a + 0.075) * r, y + Math.sin(a + 0.075) * r);
      g.closePath();
    }
    g.fill();
    g.globalAlpha = 1;
  }
  function drawYear(t) {
    const room = floor - top;
    const high = Math.min(room * 0.56, free * 0.72);
    act.places ??= { from: act.from().map(here), to: act.to().map(here), ...arch(room, { y: floor - high }) };
    const { size } = act.places;
    const middle = { x: W / 2 - high * 0.5, y: floor - high, w: high, h: high };
    const back = ease(span(t, Y.leaves, Y.home));
    const grows = ease(span(t, Y.up, Y.up + 1.6));
    const box = back ? between(middle, act.places.to[PRIZE], back) : between(act.places.from[PRIZE], middle, grows);
    const ebb = 1 - span(t, Y.off, Y.off + 1.1);
    const joy = out(span(t, Y.brims, Y.brims + 1));
    const wide = Math.min(free * 0.48, room * 1.5);
    const mouth = { x: W / 2, y: floor - high };
    rays(W / 2, floor - high * 0.55, Math.hypot(W / 2, H) * 0.9, joy * ebb, t);
    glow(W / 2, floor - high * 0.55, room * 0.9, GOLD, 0.16 * span(t, Y.pours, Y.full) + 0.2 * joy * ebb - 0.16 * span(t, Y.off, Y.home));
    pool(W / 2, floor, wide * joy * (1 - ease(span(t, Y.off + DRY, Y.off + DRY + 0.7))), GOLD, t);
    for (const [k, on] of Y.jets.entries()) for (const s of [-1, 1]) { // one for every month, in its own liquid
      const m = s < 0 ? k : 11 - k;
      jet({ x: W / 2 + s * wide * mix(0.88, 0.36, k / 5), y: floor + room * mix(-0.03, 0.03, k / 5), high: room * mix(0.72, 0.3, k / 5), wide: 0.13, strands: 5, size: Math.max(2, Math.min(room, free * 0.6) * 0.011), L: LIQUIDS[VESSELS[m].liquid], seed: 20 + m }, t, on, Y.off);
    }
    jet({ x: mouth.x, y: mouth.y, high: room * 0.26, wide: 0.56, strands: 9, deep: high * 0.99, size: Math.max(3, room * 0.013), L: GOLD, seed: 3 }, t, Y.brims, Y.off);

    const jugs = act.places.spots.map(({ s, x, y }, i) => {
      const starts = Y.pours + i * EIGHTH;
      const go = ease(span(t, Y.up + i * Y.each, Y.up + i * Y.each + Y.glide));
      const own = { x: x - size / 2, y: y - size / 2, w: size, h: size };
      const at = back ? between(own, act.places.to[i], back) : between(act.places.from[i], own, go);
      const k = span(t, starts + 0.2, Y.full - 0.35); // how much of it is poured
      const tip = ease(span(t, starts - 0.45, starts + 0.15)) * (1 - ease(span(t, Y.full - 0.2, Y.brims)));
      const lean = s * tip * mix(0.6, 1.05, k); // no further than it can still be known by its shape
      const box = { x: -at.w / 2, y: -at.h / 2, w: at.w, h: at.h };
      return { i, s, starts, go, at, k, tip, lean, box, flip: s > 0 && lopsided(i) ? -1 : 1 }; // a jug's one handle is on the side away from the middle; the others stay as they are known
    });
    for (const { i, s, starts, at, lean, box, flip } of jugs) { // all the streams go behind the jugs: each of those is seen whole
      const lip = mouthOf(i, box);
      const [lx, ly] = [flip * lip.x + s * lip.half * 0.8, lip.y];
      const from = { x: at.x + at.w / 2 + lx * Math.cos(lean) - ly * Math.sin(lean), y: at.y + at.h / 2 + lx * Math.sin(lean) + ly * Math.cos(lean) };
      stream(from, { x: mouth.x + (i - 5.5) * high * 0.011, y: mouth.y + high * 0.05 }, Math.max(3, size * 0.075), LIQUIDS[VESSELS[i].liquid], span(t, starts, starts + 0.4), span(t, Y.full - 0.45, Y.full - 0.05), t);
    }
    for (const { i, go, at, k, tip, lean, box, flip } of jugs) {
      g.save();
      g.translate(at.x + at.w / 2, at.y + at.h / 2);
      g.rotate(lean + (t > Y.brims ? Math.sin(t * 5 + i) * 0.05 * ebb : 0));
      g.scale(mix(flip, 1, back || 1 - go) || 0.01, 1); // it turns round on its way
      const up = back ? out(back) : 1 - k; // on the shelf they are full again: each has its month in it
      drawVessel(g, i, box, { up, light: light(), wave: tip, t: t + i, lean: flip * lean, gold: t >= Y.brims && !back, strong: !back });
      if (!back) drawPattern(g, i, box, (1 - k) * span(t, Y.up, Y.pours));
      g.restore();
    }
    const shakes = span(t, Y.full, Y.brims);
    const up = act.again && t < Y.pours ? 1 - grows : span(t, Y.pours + 0.35, Y.full);
    const over = t < Y.brims ? 0.03 * shakes : 0.03 * ebb;
    const prize = drawVessel(g, PRIZE, box, { up, light: light(), wave: 1.2 * span(t, Y.pours, Y.pours + 1) * ebb, t, gold: true, over: back ? 0 : over, sign: act.of });
    if (t >= Y.brims && ebb > 0) sheets(PRIZE, prize, span(t, Y.brims, Y.brims + 0.6), span(t, Y.off - 0.1, Y.off + 0.7), t, GOLD); // none over its front: the year stands there
    if (t > Y.brims) laurel(t, room);
  }
  /** Leaves of laurel come down over all of it. */
  function laurel(t, room) {
    const many = Math.round(clamp(W / 22, 22, 70));
    g.globalAlpha = 1 - span(t, Y.off, Y.off + 1);
    for (let i = 0; i < many; i += 1) {
      const own = chance(i * 3.3);
      const s = t - Y.brims - own * 3.4;
      if (s <= 0) continue;
      const sway = Math.sin(s * 2 + i * 2.4);
      const y = -20 + (H + 40) * (s / (4.2 + chance(i) * 2));
      if (y > H + 20) continue;
      g.fillStyle = i % 3 ? clay(light()).metal : clay(light()).laurel;
      leaf(g, W * chance(i * 9.1) + sway * room * 0.05, y, sway * 0.9 + i, room * 0.04);
    }
    g.globalAlpha = 1;
  }

  // ------------------------------------------------------------ one show
  function paint(t) {
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, W, H);
    g.lineCap = g.lineJoin = "round";
    if (act.kind === "year") drawYear(t);
    else drawMonth(t);
  }
  /** Picture `t` of the show itself, which a new size does not count as. */
  function show(t) {
    stages(t);
    paint(t);
    if (act.up) return;
    act.up = true;
    act.onShown();
  }
  /** The words and the guests come as the vessel brims over, and go before it does. */
  function stages(t) {
    page.classList.toggle("is-told", t >= act.show.heart && t < act.show.leaves);
    for (const li of guests.children) li.classList.toggle("is-served", t >= act.show.heart + 0.1 * (li.dataset.at ?? 0));
    if (!act.homing && t >= act.show.leaves) {
      act.homing = true;
      act.onHome();
    }
  }
  /** It is seen: its name is there. */
  function tell() {
    if (act.seen) return;
    act.seen = true;
    act.onTold();
  }
  /** One picture of it, the best, until it is put away. */
  function stand() {
    cancelAnimationFrame(raf);
    onward.textContent = "To the shelf";
    act.t = act.show.still;
    show(act.t);
    tell();
  }
  function frame(now) {
    if (still()) { // motion was switched off in the middle
      sound.hush();
      if (act.homing) finish();
      else stand();
      return;
    }
    raf = requestAnimationFrame(frame);
    act.t += Math.min(0.1, Math.max(0, (now - (act.last ?? now)) / 1000)); // what was not seen is not passed over
    act.last = now;
    if (act.t >= act.show.end) {
      finish();
      return;
    }
    act.pass(act.t);
    show(act.t);
    if (act.t >= act.show.heart) tell();
  }
  /** One sound of the show: the clay, or a beat. */
  const play = (what) => (what === "full" ? sound.full(1, 1) : ["lift", "down"].includes(what) ? sound.clay(what) : beat(what));
  function stop() {
    cancelAnimationFrame(raf);
    act = null;
    page.hidden = true;
    page.classList.remove("is-told");
    guests.replaceChildren();
    canvas.width = 0; // a large picture is not kept
  }
  function finish() {
    const { done } = act;
    stop();
    done();
  }
  /** To the end of the show at once. */
  function skip() {
    if (!act) return;
    sound.hush();
    if (!act.homing) act.onHome();
    finish();
  }

  return {
    page,
    get on() {
      return act !== null;
    },
    /** What has the keys while it is on. */
    home: onward,
    /**
     * Begin the finish `of` a month (202701) or a year (2027). `from()` and `to()` say where its vessel stands before and after, on the page: one place, or for a
     * year those of the twelve and of the amphora. `days` is how many the month has, `again` whether it is seen again. `onShown()` is called with the first picture, `onTold()` once its name is there, `onHome()` as it leaves for
     * the shelf, and `done()` at the end, skipped or not.
     */
    begin({ of, title, line, days, again, from, to, onShown, onTold, onHome, done }) {
      const kind = of < 10_000 ? "year" : "month";
      const show = SHOWS[kind];
      act = { of, kind, show, days, again, from, to, onShown, onTold, onHome, done, up: false, seen: false, t: 0, began: performance.now(), pass: beats(show.sounds, play) };
      name.textContent = title;
      words.textContent = line;
      onward.textContent = "Skip";
      page.dataset.kind = kind;
      page.hidden = false;
      const theme = cast();
      const all = regulars(theme);
      const many = Math.min(all.length, kind === "year" ? 12 : 7); // as many as have room are seen (games.css)
      const shift = (of % 97) * 5; // not the same ones each month
      guests.replaceChildren(...Array.from({ length: many }, (_, i) => {
        const li = guestOf(el, all[(i + shift) % all.length], theme, kind === "year" ? VESSELS[i].liquid : VESSELS[(of % 100) - 1].liquid);
        return li;
      }));
      const row = [...guests.children].filter((li) => li.offsetTop + li.offsetHeight <= guests.clientHeight); // the others are cut off
      for (const [i, li] of row.entries()) li.dataset.at = Math.abs(i - (row.length - 1) / 2); // the middle ones come first
      sound.ready(kind === "year" ? "song" : "line");
      measure();
      onward.focus({ preventScroll: true });
      if (!still()) {
        raf = requestAnimationFrame(frame);
        return;
      }
      for (const what of ONE[kind]) play(what);
      stand();
    },
    skip,
    /** A press or a key while it is on. */
    hurry: () => act && performance.now() - act.began > GRACE && skip(),
    /** Away with it, and no `done()`: the box is shut. */
    stop() {
      if (act) sound.hush();
      if (act) stop();
    },
    repaint() {
      if (!act) return;
      measure();
      paint(act.t);
    },
  };
}
