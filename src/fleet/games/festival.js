// The finish of a month and of a year (#1313), over the whole calendar. A month: its last drop falls, the vessel brims over, fountains rise round it,
// and it is carried to its place on the shelf. A year: the twelve vessels pour together into the prize amphora, all in gold. Each picture follows
// from its second alone, so a show can be skipped, begun again, or stand still at its best moment. It takes no time while none is on.
import { clay } from "./clay.js";
import { beats } from "./finish.js";
import { guestOf, regulars } from "./guests.js";
import { LIQUIDS } from "./liquids.js";
import { leaf } from "./medals.js";
import { EIGHTH, LINE_S } from "./samples.js";
import { PRIZE, VESSELS, drawVessel, heightOf, sideOf } from "./vessels.js";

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
/** Gold as a liquid, for what the twelve become in the amphora. */
const GOLD = LIQUIDS.find((l) => l.name === "honey");

/** The seconds of a month's finish. The first line of the song begins as the vessel brims over, and ends on the organ's own chord. */
const M = { glide: 1.1, falls: 1.25, lands: 1.85, brims: 2.7, jets: [3.24, 3.78, 4.32], off: 6.3, leaves: 6.7, home: 7.9, end: 8.5, still: 5.2 };
/** And of a year's. The song begins with the first vessel that pours, one more with each eighth; its third line with the gold that runs over. */
const Y = { up: 0.1, each: 0.09, glide: 1.4, pours: 2.7, full: 8.7, leaves: 15.2, home: 16.6, end: 17.3, still: 12 };
Y.brims = Y.pours + 2 * LINE_S;
Y.jets = Array.from({ length: 6 }, (_, i) => Y.brims + (i + 1) * 2 * EIGHTH);
Y.off = Y.pours + 4 * LINE_S - 1.2;

const SHOWS = {
  month: { ...M, heart: M.brims + 0.3, sounds: [[M.falls, "krotala"], [M.lands - 0.35, "full"], [M.brims, "drum"], [M.brims, "line"], ...M.jets.map((t) => [t, "drum"]), [M.brims + 9 * EIGHTH, "organ"], [M.home, "down"]] },
  year: { ...Y, heart: Y.brims + 0.3, sounds: [[Y.up, "lift"], [Y.up + 0.5, "lift"], [Y.up + 1, "lift"], [Y.pours, "song"], ...Array.from({ length: 8 }, (_, i) => [Y.pours + i * 6 * EIGHTH, "drum"]), [Y.full, "krotala"], [Y.home - 0.3, "down"], [Y.home, "down"]] },
};
/** What is heard of one that stands still. */
const ONE = { month: ["drum", "line"], year: ["drum", "song"] };

/**
 * The shows for the calendar, with the box's own `el`, `button`, `say`, `still`, `sound`, `beat`, `light` and `cast`. Returns `page`, which lies over the
 * calendar while one is `on`, `play(show)`, `skip()`, `stop()` and `repaint()`.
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
  const onward = button("box-act", "", () => skip());
  const page = el("div", "box-fest", canvas, word, guests, el("div", "box-row", onward));
  page.hidden = true;

  let act = null; // the show that is on
  let raf = 0;
  let [W, H, top, floor, dpr] = [0, 0, 0, 0, 1]; // the canvas, and between which heights there is room on it, in px

  function measure() {
    const all = canvas.getBoundingClientRect();
    [W, H] = [all.width, all.height];
    dpr = Math.min(devicePixelRatio || 1, 2);
    canvas.width = Math.round(W * dpr);
    canvas.height = Math.round(H * dpr);
    top = word.getBoundingClientRect().bottom - all.top;
    floor = guests.getBoundingClientRect().top - all.top - clamp(H * 0.045, 12, 44);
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
    light.addColorStop(1, "transparent"); // raw-ok: nothing, where the light ends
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
  const GROUPS = [["deep", 1.25], ["color", 1], ["color", 0.8], ["lit", 0.5]];
  /**
   * A fountain at x,y from second `on` to `off`: `high` px at its top, leaning by `lean` (px to the side for one up), `wide` how far it spreads, `many` drops
   * in the air, each `size` px. Every drop has a flight of its own, and the same one each time.
   */
  function jet({ x, y, high, lean = 0, wide = 0.12, many = 90, size, L, seed }, t, on, off) {
    if (t <= on) return;
    const fall = 1900 * (high / 500) ** 0.35; // px a second, every second: a taller one takes longer, and not by much
    const fast = Math.sqrt(2 * fall * high);
    const life = (2 * fast) / fall;
    const s = t - on;
    for (const [i, [ink, share]] of GROUPS.entries()) {
      g.beginPath();
      for (let n = i; n < many; n += GROUPS.length) {
        const turn = Math.floor(s / life - n / many);
        if (turn < 0) continue;
        const born = (turn + n / many) * life;
        if (on + born > off) continue;
        const age = s - born;
        const own = chance(seed * 977 + n * 13.7 + turn * 5.3);
        const up = fast * (0.9 + 0.1 * chance(n * 7.1 + seed)) * Math.min(1, 0.45 + born * 0.9);
        const out = fast * (lean + wide * (own - 0.5) * 2);
        const before = Math.max(0, age - 0.04);
        const at = (a) => [x + out * a, y - up * a + (fall / 2) * a * a];
        const [x1, y1] = at(age);
        if (y1 > y) continue;
        g.moveTo(...at(before));
        g.lineTo(x1, y1 + 0.5);
      }
      g.strokeStyle = L[ink];
      g.lineWidth = Math.max(1, size * share);
      g.stroke();
    }
    const strong = Math.min(1, s / 0.4) * (1 - span(t, off, off + 0.3));
    if (strong <= 0) return; // and the thick of it, as it leaves the water
    const core = g.createLinearGradient(0, y, 0, y - high * 0.55 * strong);
    core.addColorStop(0, L.color);
    core.addColorStop(1, "transparent"); // raw-ok: nothing, where the jet has come apart
    g.beginPath();
    g.moveTo(x - size * 1.7, y);
    g.quadraticCurveTo(x - size * 0.5 + lean * high * 0.2, y - high * 0.2, x + lean * high * 0.5, y - high * 0.55 * strong);
    g.quadraticCurveTo(x + size * 0.5 + lean * high * 0.2, y - high * 0.2, x + size * 1.7, y);
    g.fillStyle = core;
    g.fill();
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
    const middle = { x: W / 2 - Math.min(W * 0.42, room * 0.62), y: top + room * 0.2, w: Math.min(W * 0.84, room * 1.24), h: room * 0.8 };
    act.places ??= { from: here(act.from()), to: here(act.to()) };
    const go = ease(span(t, 0, M.glide));
    const back = ease(span(t, M.leaves, M.home));
    const box = back ? between(middle, act.places.to, back) : between(act.places.from, middle, go);
    const ebb = 1 - span(t, M.off, M.off + 1.1);
    const wet = out(span(t, M.brims, M.brims + 1)) * ebb;
    const wide = Math.min(W * 0.47, room * 1.5);
    glow(W / 2, top + room * 0.55, room * 0.95, L, 0.34 * out(span(t, M.lands, M.brims + 0.6)) * ebb);
    pool(W / 2, floor, wide * wet, L, t);
    for (const [k, on] of M.jets.entries()) for (const s of [1, -1]) {
      jet({ x: W / 2 + s * wide * [0.5, 0.7, 0.88][k], y: floor, high: room * [0.62, 0.84, 1.06][k], lean: -s * [0.02, 0.035, 0.05][k], many: 110, size: Math.max(2, room * 0.0085), L, seed: k * 2 + (s > 0) }, t, on, M.off);
    }
    const short = heightOf(act.days - 1, act.days);
    const rises = span(t, M.lands, M.brims - 0.35);
    const up = t < M.lands ? (act.again ? mix(1, short, go) : short) : mix(short, 1, out(rises));
    const shakes = span(t, M.brims - 0.5, M.brims); // it holds its breath
    const over = t < M.brims ? 0.05 * shakes : 0.05 * ebb * (0.75 + 0.25 * Math.sin(t * 8));
    const wave = t < M.lands ? 0 : 1.4 * (1 - span(t, M.lands, M.lands + 1.4)) + 0.5 * (t > M.brims) * ebb;
    const at = drawVessel(g, m, box, { up, days: box.h > 150 ? act.days : 0, light: light(), wave, t, over: back ? 0 : over });
    if (t >= M.brims && ebb > 0) sheets(m, at, span(t, M.brims, M.brims + 0.5), span(t, M.off - 0.1, M.off + 0.7), t, L);
    if (t > M.falls && t < M.lands) drop(at.mouth.x, mix(-20, at.surface.y, span(t, M.falls, M.lands) ** 2), Math.max(7, room * 0.022), L);
  }

  // ------------------------------------------------------------ a year
  /** Where the twelve stand round the amphora, the first at the left and low, as the sun goes: { x, y, s: the side they pour to }. */
  function arch(i, room, size, at, far) {
    const s = i < 6 ? 1 : -1;
    const k = i < 6 ? i : 11 - i;
    const a = mix(1.34, 0.4, k / 5);
    return { s, x: W / 2 - s * (Math.min(W * 0.5 - size * 0.62, room * 1.05) * far) * Math.sin(a), y: at.y - size * 0.35 - (at.y - top - size * 0.6) * Math.cos(a) };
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
    g.setLineDash([wide * 2.2, wide * 1.8]);
    g.lineDashOffset = -t * wide * 26;
    g.stroke();
    g.setLineDash([]);
  }
  /** The sun behind what is won. */
  function rays(x, y, r, much, t) {
    if (much <= 0) return;
    const light = g.createRadialGradient(x, y, r * 0.1, x, y, r);
    light.addColorStop(0, GOLD.lit);
    light.addColorStop(1, "transparent"); // raw-ok: nothing, where a ray ends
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
    const size = Math.min(W * 0.145, room * 0.2);
    act.places ??= { from: act.from().map(here), to: act.to().map(here) };
    const high = room * 0.6;
    const middle = { x: W / 2 - high * 0.5, y: floor - high, w: high, h: high };
    const back = ease(span(t, Y.leaves, Y.home));
    const grows = ease(span(t, Y.up, Y.up + 1.6));
    const box = back ? between(middle, act.places.to[PRIZE], back) : between(act.places.from[PRIZE], middle, grows);
    const ebb = 1 - span(t, Y.off, Y.off + 1.1);
    const joy = out(span(t, Y.brims, Y.brims + 1));
    const wide = Math.min(W * 0.48, room * 1.5);
    const mouth = { x: W / 2, y: floor - high };
    rays(W / 2, floor - high * 0.55, Math.hypot(W / 2, H) * 0.9, joy * ebb, t);
    glow(W / 2, floor - high * 0.55, room * 0.9, GOLD, 0.16 * span(t, Y.pours, Y.full) + 0.2 * joy * ebb - 0.16 * span(t, Y.off, Y.home));
    pool(W / 2, floor, wide * joy * ebb, GOLD, t);
    for (const [k, on] of Y.jets.entries()) for (const s of [-1, 1]) { // one for every month, in its own liquid
      const m = s < 0 ? k : 11 - k;
      jet({ x: W / 2 + s * wide * mix(0.94, 0.42, k / 5), y: floor, high: room * mix(0.94, 0.42, k / 5), lean: -s * 0.03, many: 72, size: Math.max(2, room * 0.007), L: LIQUIDS[VESSELS[m].liquid], seed: 20 + m }, t, on, Y.off);
    }
    jet({ x: mouth.x, y: mouth.y, high: room * 0.34, wide: 0.42, many: 240, size: Math.max(2, room * 0.008), L: GOLD, seed: 3 }, t, Y.brims, Y.off);

    const lips = [];
    for (let i = 0; i < 12; i += 1) {
      const starts = Y.pours + i * EIGHTH;
      const go = ease(span(t, Y.up + i * Y.each, Y.up + i * Y.each + Y.glide));
      const place = arch(i, room, size, mouth, 1 + 0.06 * joy);
      const own = { x: place.x - size / 2, y: place.y - size / 2, w: size, h: size };
      const at = back ? between(own, act.places.to[i], back) : between(act.places.from[i], own, go);
      const k = span(t, starts + 0.2, Y.full - 0.35);
      const tip = ease(span(t, starts - 0.45, starts + 0.15)) * (1 - ease(span(t, Y.full - 0.2, Y.brims)));
      const lean = place.s * tip * mix(0.85, 1.5, k);
      const sways = t > Y.brims ? Math.sin(t * 5 + i) * 0.05 * ebb : 0;
      const flip = place.s > 0 ? -1 : 1; // a jug's handle is on the side away from the middle
      g.save();
      g.translate(at.x + at.w / 2, at.y + at.h / 2);
      g.rotate(lean + sways);
      g.scale(mix(flip, 1, back || 1 - go) < 0 ? -1 : 1, 1);
      const fills = back ? out(back) : 0; // on the shelf they are full again: each has its month in it
      const got = drawVessel(g, i, { x: -at.w / 2, y: -at.h / 2, w: at.w, h: at.h }, { up: fills || 1 - k, light: light(), wave: tip, t: t + i, lean: flip * lean, gold: t >= Y.brims });
      g.restore();
      const [lx, ly] = [flip * got.mouth.x + place.s * got.mouth.half * 0.8, got.mouth.y];
      const [c, s] = [Math.cos(lean), Math.sin(lean)];
      lips.push({ a: { x: at.x + at.w / 2 + lx * c - ly * s, y: at.y + at.h / 2 + lx * s + ly * c }, head: span(t, starts, starts + 0.4), tail: span(t, Y.full - 0.45, Y.full - 0.05), L: LIQUIDS[VESSELS[i].liquid] });
    }
    for (const [i, { a, head, tail, L }] of lips.entries()) stream(a, { x: mouth.x + (i - 5.5) * high * 0.011, y: mouth.y + high * 0.05 }, Math.max(3, size * 0.075), L, head, tail, t);
    const shakes = span(t, Y.full, Y.brims);
    const up = act.again && t < Y.pours ? 1 - grows : span(t, Y.pours + 0.35, Y.full);
    const over = t < Y.brims ? 0.03 * shakes : 0.03 * ebb;
    const prize = drawVessel(g, PRIZE, box, { up, light: light(), wave: 1.2 * span(t, Y.pours, Y.pours + 1) * ebb, t, gold: true, over: back ? 0 : over, sign: act.of });
    if (t >= Y.brims && ebb > 0) sheets(PRIZE, prize, span(t, Y.brims, Y.brims + 0.6), span(t, Y.off - 0.1, Y.off + 0.7), t, GOLD);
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
  /** The words and the guests come as the vessel brims over, and go before it does. */
  function stages(t) {
    page.classList.toggle("is-told", t >= act.show.heart && t < act.show.leaves);
    for (const li of guests.children) li.classList.toggle("is-served", t >= act.show.heart + 0.1 * (li.dataset.at ?? 0));
    if (!act.homing && t >= act.show.leaves) {
      act.homing = true;
      act.onHome();
    }
  }
  function frame(now) {
    raf = requestAnimationFrame(frame);
    act.t += Math.min(0.1, Math.max(0, (now - (act.last ?? now)) / 1000)); // what was not seen is not passed over
    act.last = now;
    if (act.t >= act.show.end) {
      finish();
      return;
    }
    act.pass(act.t);
    stages(act.t);
    paint(act.t);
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
    /** Whether the heart of it has been seen. */
    get told() {
      return act !== null && (still() || act.t >= act.show.heart);
    },
    /**
     * Begin the finish `of` a month (202701) or a year (2027). `from()` and `to()` say where its vessel stands before and after, on the page: one place, or for a
     * year those of the twelve and of the amphora. `days` is how many the month has, `again` whether it is seen again. `onHome()` is called as it leaves for
     * the shelf, and `done()` at the end, skipped or not.
     */
    play({ of, title, line, days, again, from, to, onHome, done }) {
      const kind = of < 10_000 ? "year" : "month";
      const show = SHOWS[kind];
      act = { of, kind, show, days, again, from, to, onHome, done, t: 0, began: performance.now(), pass: beats(show.sounds, play) };
      name.textContent = title;
      words.textContent = line;
      onward.textContent = still() ? "To the shelf" : "Skip";
      page.dataset.kind = kind;
      page.hidden = false;
      const theme = cast();
      const all = regulars(theme);
      const many = Math.min(all.length, kind === "year" ? 12 : 7, Math.floor((page.clientWidth - 32) / 52));
      const shift = (of % 97) * 5; // not the same ones each month
      guests.replaceChildren(...Array.from({ length: many }, (_, i) => {
        const li = guestOf(el, all[(i + shift) % all.length], theme, kind === "year" ? VESSELS[i].liquid : VESSELS[(of % 100) - 1].liquid);
        li.dataset.at = Math.abs(i - (many - 1) / 2);
        return li;
      }));
      sound.ready(kind === "year" ? "song" : "line");
      measure();
      onward.focus({ preventScroll: true });
      if (!still()) {
        raf = requestAnimationFrame(frame);
        return;
      }
      act.t = show.still;
      for (const what of ONE[kind]) play(what);
      stages(act.t);
      paint(act.t);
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
