// The water, the clay and the beats of the hidden box as samples (#1316, #1314): worked out at the moment they are asked for, never recorded, and
// never the same twice. sound.js plays them. All are made of rings, pitches that each die away by themselves, and of a
// little noise.

const TAU = 2 * Math.PI;
const BLOCK = 32; // samples a pitch or a filter stands still for: under a millisecond
/** How much of the way a smoothed noise goes at each sample: `k` at 48,000 a second, and as fast at any other rate. */
const pole = (k, rate) => 1 - (1 - k) ** (48000 / rate);

/** Add to `out` a ring of `f` Hz from `at` s on: up to `loud` in `soft` s, `damp` how fast it dies away, its pitch climbing by `rise` a second. */
function ring(out, rate, { at, f, damp, loud, soft, rise = 0 }) {
  const from = Math.floor(at * rate);
  const end = Math.min(out.length, from + Math.ceil((Math.log(loud / 0.001) / damp) * rate)); // the rest of it is not heard
  const fall = Math.exp(-damp / rate);
  const up = soft * rate;
  // A point that turns and draws nearer to the middle: a few products a sample, where a sine and a power take ten times as long.
  let [x, y] = [loud, 0];
  for (let start = from; start < end; start += BLOCK) {
    const turn = (TAU * f * (1 + (rise * (start - from)) / rate)) / rate;
    const [c, s] = [fall * Math.cos(turn), fall * Math.sin(turn)];
    const stop = Math.min(end, start + BLOCK);
    for (let i = start; i < stop; i += 1) {
      out[i] += i - from < up ? (y * (i - from)) / up : y;
      const was = x;
      x = was * c - y * s;
      y = was * s + y * c;
    }
  }
}
/** `out` with its highest point at 1, and nothing left at its end to click. */
function finished(out, rate) {
  let top = 0;
  for (let i = 0; i < out.length; i += 1) top = Math.max(top, Math.abs(out[i]));
  const end = 0.03 * rate;
  for (let i = 0; i < out.length; i += 1) out[i] *= Math.min(1, (out.length - 1 - i) / end) / (top || 1);
  return out;
}

/** How long `n` units run, in seconds. */
export const runs = (n) => 0.2 + 0.13 * n;
const DROPS_S = 0.42; // the last drops, after the stream has ended
/** The radius of the bubbles in m, from the smallest to the biggest. */
const [SMALL, BIG] = [0.0016, 0.0085];
const BUBBLES = 260; // a second
/** The jar as a pipe: its depth and half its width, in m. */
const [DEEP, WIDE] = [0.15, 0.035];

/**
 * `n` units run into a jar that holds `from` of the `cap` it takes. Each bubble the stream shuts in rings at the pitch of its size
 * (Minnaert) and dies away, and climbs a little as it nears the surface (van den Doel, ACM TAP 2005). The air left over the liquid
 * rings along, higher as the jar fills: a pipe shut at one end, c / (4 (L + 0.6 R)).
 */
export function pour({ n, from = 0, cap = 4, rate = 48000, random = Math.random }) {
  const long = runs(n);
  const out = new Float32Array(Math.ceil((long + DROPS_S) * rate));
  const [gulps, shift] = [7 + 2 * random(), random()];
  const flow = (t) => (t > long ? 0 : Math.max(0, Math.min(1, t / 0.05, (long - t) / 0.09)) * (1 - 0.25 * (0.5 + 0.5 * Math.cos(TAU * (gulps * t + shift)))));
  const bubble = (at, r, loud) => {
    const damp = 0.13 / r + 0.0072 * r ** -1.5;
    if (loud > 0.001) ring(out, rate, { at, f: 3 / r, damp, loud, soft: 0.0006, rise: random() < 0.6 ? 0.1 * damp : 0 });
  };
  for (let t = 0; t < long; t -= Math.log(1 - random()) / BUBBLES) {
    if (random() >= flow(t)) continue;
    const r = SMALL * (BIG / SMALL) ** (random() ** 1.25);
    bubble(t, r, (r / BIG) ** 0.7 * random() ** 2);
  }
  for (let [d, t] = [1, long + 0.03]; d <= 2; d += 1, t += 0.07 + 0.09 * random()) bubble(t, SMALL * 1.6 * (1 + random()), 0.5 / d);
  const soft = pole(0.35, rate);
  let [hiss, x1, x2, y1, y2] = [0, 0, 0, 0, 0];
  for (let start = 0; start < out.length; start += BLOCK) {
    const t = start / rate;
    const full = Math.min(0.94, (from + n * Math.min(1, t / long)) / cap);
    const w = (TAU * (343 / (4 * (DEEP * (1 - full) + 0.6 * WIDE)))) / rate;
    const [a, c, rush] = [Math.sin(w) / 14, 2 * Math.cos(w), 0.02 * flow(t)];
    const stop = Math.min(out.length, start + BLOCK);
    for (let i = start; i < stop; i += 1) {
      hiss += soft * (random() * 2 - 1 - hiss);
      const x = out[i] + rush * hiss;
      const y = (a * (x - x2) + c * y1 - (1 - a) * y2) / (1 + a);
      x2 = x1;
      x1 = x;
      y2 = y1;
      y1 = y;
      out[i] = x * 0.6 + y * 1.8;
    }
  }
  return finished(out, rate);
}

/** The pitches of a struck jar, as shares of its lowest, and how loud each is: no chord, which is what tells clay from a beep. */
const MODES = [[1, 1], [1.47, 0.62], [2.09, 0.5], [2.56, 0.3], [3.39, 0.2], [4.08, 0.12]];

/**
 * A clay jar on a wooden table: "lift" is a short scrape and a light ring, "down" a knock, the ring and a small second touch,
 * and "bump" the knock alone. Higher pitches die away sooner, and how fast they all do tells the ear the material; the table
 * adds a short, low knock of its own.
 */
export function clay({ kind, rate = 48000, random = Math.random }) {
  const out = new Float32Array(Math.ceil(0.34 * rate));
  const near = (v, by) => v * (1 + by * (2 * random() - 1));
  const body = near(kind === "lift" ? 683 : 610, 0.04);
  const [quick, slow] = [pole(0.42, rate), pole(0.09, rate)];
  const scrape = (at, long, loud) => {
    const from = Math.floor(at * rate);
    const many = Math.ceil(long * rate);
    let [low, lower] = [0, 0];
    for (let i = 0; i < many; i += 1) {
      low += quick * (2 * random() - 1 - low);
      lower += slow * (low - lower);
      out[from + i] += loud * (low - lower) * Math.sin((Math.PI * i) / many) ** 2 * (0.6 + 0.4 * random());
    }
  };
  const hit = (at, loud) => {
    for (const [ratio, share] of MODES) ring(out, rate, { at, f: near(body * ratio, 0.012), damp: ratio ** 0.6 / near(0.045, 0.15), loud: loud * share * near(1, 0.25), soft: 0.0008 });
    if (kind !== "lift") ring(out, rate, { at, f: near(172, 0.05), damp: 1 / 0.055, loud: loud * 1.1, soft: 0.0008 });
    scrape(at, 0.006, loud * 0.64);
  };
  if (kind === "lift") {
    scrape(0, near(0.06, 0.2), 0.384);
    hit(0.05, 0.6);
  } else {
    hit(0.004, 1);
    if (kind === "down") hit(near(0.062, 0.2), 0.25);
  }
  return finished(out, rate);
}

/** The pitches of a clapper of hard wood, as shares of its lowest, and how loud each is. No measurement of one was found: these are chosen by hand, high and far from any chord. */
const CLACK = [[1, 1], [1.62, 0.7], [2.43, 0.45], [3.71, 0.2]];
/** Krotala, the clappers of Greek dancers, closed `hits` times `gap` s apart: two halves that meet, so each click is two a few ms apart. */
export function krotala({ hits = 4, gap = 0.05, rate = 48000, random = Math.random } = {}) {
  const out = new Float32Array(Math.ceil((hits * gap + 0.12) * rate));
  const near = (v, by) => v * (1 + by * (2 * random() - 1));
  for (let n = 0; n < hits; n += 1) {
    const loud = n === hits - 1 ? 1 : 0.55 + 0.1 * n; // the last one closes it
    for (const [late, share] of [[0, 1], [0.0035, 0.6]]) {
      const at = n * gap + late + 0.002 * random();
      for (const [ratio, part] of CLACK) ring(out, rate, { at, f: near(1180 * ratio, 0.03), damp: near(150, 0.15) * ratio ** 0.5, loud: loud * share * part, soft: 0.0004 });
    }
  }
  return finished(out, rate);
}

/** A round skin's pitches as shares of its lowest (Bessel's zeros: Russell, Penn State), and how loud each is when it is struck near the middle. */
const SKIN = [[1, 1], [1.593, 0.42], [2.135, 0.26], [2.295, 0.34], [2.917, 0.16], [3.598, 0.12]];
/** One beat on a frame drum, with the flat of the hand: the skin is tightest when it is struck, so its pitch sinks a little. */
export function drum({ rate = 24000, random = Math.random } = {}) {
  const out = new Float32Array(Math.ceil(0.75 * rate));
  const low = 98 * (1 + 0.03 * (2 * random() - 1));
  for (const [ratio, loud] of SKIN) ring(out, rate, { at: 0.002, f: low * ratio, damp: 7.5 * ratio ** 1.1, loud, soft: 0.0015, rise: -0.16 });
  const soft = pole(0.16, rate);
  let hand = 0;
  for (let i = 0; i < 0.03 * rate; i += 1) { // the hand on the skin
    hand += soft * (2 * random() - 1 - hand);
    out[i] += 0.9 * hand * Math.sin((Math.PI * i) / (0.03 * rate));
  }
  return finished(out, rate);
}

/** The chord of the water organ: the chimes' own, D major, so that it lies under them. */
const PIPES = [146.83, 293.66, 440, 587.33];
/** The hydraulis, the organ whose air was held steady by water: open pipes, so every harmonic, each a little less than the one under it, and all of them coming slowly. */
export function organ({ rate = 24000, random = Math.random } = {}) {
  const long = 2.6;
  const out = new Float32Array(Math.ceil(long * rate));
  for (const [n, f] of PIPES.entries()) {
    const own = f * (1 + 0.0015 * (2 * random() - 1)); // no two pipes are quite in tune
    for (let h = 1; h <= 6; h += 1) ring(out, rate, { at: 0.04 * n, f: own * h, damp: 0.25, loud: (n ? 1 : 0.8) / h ** 1.7, soft: 0.22 / h ** 0.3 });
  }
  const fall = 1.1 * rate;
  for (let i = 0; i < out.length; i += 1) out[i] *= Math.min(1, (out.length - i) / fall) ** 2;
  return finished(out, rate);
}

/** Seconds of an eighth in the song. */
export const EIGHTH = 0.27;
/**
 * The song of Seikilos, from a tombstone of the first or second century, the oldest one that is known whole: "While you live, shine". Each note's pitch and
 * its eighths, twelve a line (https://en.wikipedia.org/wiki/Seikilos_epitaph). It happens to lie in the chimes' own key, D major.
 */
const [E4, F4, G4, A4, B4, C5, D5, E5] = [329.63, 369.99, 392, 440, 493.88, 554.37, 587.33, 659.25]; // F and C are sharp
const SONG = [
  [[A4, 1], [E5, 2], [E5, 3], [C5, 1], [D5, 1], [E5, 1], [D5, 3]],
  [[C5, 2], [D5, 1], [E5, 1], [D5, 1], [C5, 1], [B4, 1], [A4, 2], [B4, 1], [G4, 2]],
  [[A4, 1], [C5, 1], [E5, 1], [D5, 1], [C5, 1], [D5, 1], [C5, 1], [A4, 2], [B4, 1], [G4, 2]],
  [[A4, 1], [C5, 1], [B4, 1], [D5, 1], [E5, 1], [C5, 1], [A4, 1], [A4, 2], [A4, 1], [F4, 1], [E4, 1]],
];
export const LINE_S = 12 * EIGHTH;
/** The first `lines` of it on the water organ: a pipe for the tune, and low ones that are held under it. */
export function song({ lines = SONG.length, rate = 24000, random = Math.random } = {}) {
  const long = lines * LINE_S;
  const out = new Float32Array(Math.ceil((long + 1.1) * rate));
  const pipe = (at, holds, f, loud, [soft, off], harmonics) => {
    const own = f * (1 + 0.0012 * (2 * random() - 1)); // no two pipes are quite in tune
    const [from, until] = [Math.floor(at * rate), Math.min(out.length, Math.ceil((at + holds + off) * rate))];
    for (let h = 1; h <= harmonics; h += 1) {
      const [c, s] = [Math.cos((TAU * own * h) / rate), Math.sin((TAU * own * h) / rate)];
      let [x, y] = [loud / h ** 1.6, 0];
      for (let i = from; i < until; i += 1) {
        const t = (i - from) / rate;
        out[i] += y * Math.min(1, t / (soft / h ** 0.3), Math.max(0, holds + off - t) / off);
        const was = x;
        x = was * c - y * s;
        y = was * s + y * c;
      }
    }
  };
  let at = 0;
  for (const line of SONG.slice(0, lines)) for (const [f, eighths] of line) {
    pipe(at, eighths * EIGHTH - 0.03, f, 1, [0.035, 0.12], 5);
    at += eighths * EIGHTH;
  }
  pipe(0, long, 220, 0.34, [0.5, 1], 4);
  if (lines > 1) pipe(0, long, E4, 0.16, [0.5, 1], 3);
  return finished(out, rate);
}
