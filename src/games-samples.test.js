// The box's water, clay and chimes (#1316): what can be measured of them. How they sound is for a person to say.
import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";
import { EIGHTH, LINE_S, clay, drum, krotala, organ, pour, runs, song } from "./fleet/games/samples.js";
import { createSound } from "./fleet/games/sound.js";

const RATE = 24000;
/** The share of the energy of `x` at `f` Hz (Goertzel), over the samples `from` to `to`. */
function at(x, f, from = 0, to = x.length, rate = RATE) {
  const c = 2 * Math.cos((2 * Math.PI * f) / rate);
  let [a, b] = [0, 0];
  for (let i = from; i < to; i += 1) [a, b] = [x[i] + c * a - b, a];
  return a * a + b * b - c * a * b;
}
/** The mean pitch of `x` between `from` and `to`, each pitch weighed by its energy. */
function pitch(x, from, to) {
  let [sum, all] = [0, 0];
  for (let f = 300; f < 4000; f += 50) {
    const e = at(x, f, from, to);
    [sum, all] = [sum + e * f, all + e];
  }
  return sum / all;
}
/** The same chance at every run (mulberry32). */
function dice(seed) {
  return () => {
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 2 ** 32;
  };
}
const mean = (n, f) => Array.from({ length: n }, f).reduce((a, b) => a + b) / n;

test("every sample is sound: no gap, its highest point at 1, and it starts and ends in silence", () => {
  const all = [["lift"], ["down"], ["bump"]].map(([kind]) => clay({ kind }));
  for (let from = 0; from < 4; from += 1) for (let n = 1; n <= 4 - from; n += 1) all.push(pour({ n, from, rate: RATE }));
  all.push(krotala(), drum(), organ());
  for (const x of all) {
    assert.ok(x.every(Number.isFinite));
    assert.ok(Math.abs(Math.max(...x.map(Math.abs)) - 1) < 1e-6);
    assert.ok(Math.abs(x[0]) < 0.05 && Math.abs(x.at(-1)) < 1e-6);
  }
});

test("the song: a month has its first line and a year all four, each note where it belongs, with no gap between them and no click at its ends (#1313)", () => {
  const [line, whole] = [song({ lines: 1, rate: RATE, random: dice(1) }), song({ rate: RATE, random: dice(1) })];
  for (const [x, lines] of [[line, 1], [whole, 4]]) {
    assert.ok(x.every(Number.isFinite) && Math.abs(x.reduce((m, v) => Math.max(m, Math.abs(v)), 0) - 1) < 1e-6);
    assert.ok(Math.abs(x[0]) < 0.01 && Math.abs(x.at(-1)) < 1e-4, "silent at both ends");
    assert.ok(Math.abs(x.length / RATE - lines * LINE_S - 1.1) < 0.01, "as long as its lines, and its last breath");
    const step = Math.round(0.05 * RATE);
    for (let i = step; i < lines * LINE_S * RATE - step; i += step) assert.ok(Math.max(...x.subarray(i, i + step).map(Math.abs)) > 0.05, `it sounds at ${i / RATE} s`);
  }
  const scale = [329.63, 369.99, 392, 440, 493.88, 554.37, 587.33, 659.25];
  const tune = [[440, 1], [659.25, 2], [659.25, 3], [554.37, 1], [587.33, 1], [659.25, 1], [587.33, 3]]; // "While you live, shine"
  let eighths = 0;
  for (const [f, holds] of tune) {
    const [a, b] = [eighths + 0.3, eighths + holds - 0.15].map((n) => Math.round(n * EIGHTH * RATE));
    const loudest = scale.map((s) => [at(line, s, a, b), s]).sort(([p], [q]) => q - p)[0][1];
    assert.equal(loudest, f, `the note at ${eighths} eighths`);
    eighths += holds;
  }
  assert.equal(eighths, 12);
  const next = Math.round((LINE_S + 0.1) * RATE);
  assert.ok(Math.max(...line.subarray(next).map(Math.abs)) < 0.25, "a month's ends there: only its lowest pipe dies away");
});

test("two pours are never the same, nor two taps", () => {
  for (const make of [() => pour({ n: 2, rate: RATE }), () => clay({ kind: "down" }), krotala, drum]) {
    const [a, b] = [make(), make()];
    assert.ok(a.some((v, i) => Math.abs(v - b[i]) > 0.1));
  }
});

test("more units run longer, and a fuller jar rings higher", () => {
  assert.ok(runs(4) > runs(1) + 0.3);
  const whole = Math.floor(runs(1) * RATE);
  const [empty, full] = [0, 3].map((from) => mean(12, (_, i) => pitch(pour({ n: 1, from, rate: RATE, random: dice(i) }), 0, whole)));
  assert.ok(full > empty * 1.15, `${full} over ${empty}`);
  const long = Math.floor(runs(4) * RATE);
  const [first, last] = [mean(12, (_, i) => pitch(pour({ n: 4, rate: RATE, random: dice(i) }), 0, long >> 2)), mean(12, (_, i) => pitch(pour({ n: 4, rate: RATE, random: dice(i) }), long - (long >> 2), long))];
  assert.ok(last > first * 1.15, `it climbs as the jar fills: ${last} over ${first}`);
});

test("a jar put down knocks on the table, and a lifted one does not", () => {
  const low = (kind) => mean(8, (_, i) => at(clay({ kind, random: dice(i) }), 172, 0, 8000, 48000));
  assert.ok(low("down") > 10 * low("lift") && low("bump") > 10 * low("lift"));
});

test("the krotala click as often as asked, the last time the loudest, far above the drum", () => {
  const x = krotala({ hits: 4, gap: 0.05, rate: RATE, random: dice(1) });
  const hits = [0, 1, 2, 3].map((n) => Math.max(...x.slice(n * 1200, (n + 1) * 1200).map(Math.abs)));
  assert.ok(hits.every((h) => h > 0.3) && hits[3] === 1, `${hits}`);
  const between = Math.max(...x.slice(1200 - 240, 1200 - 24).map(Math.abs));
  assert.ok(between < hits[0] * 0.2, `each click is over before the next: ${between}`);
  const skin = drum({ random: dice(1) });
  assert.ok(pitch(x, 0, x.length) > 1000 && at(skin, 98, 0, 9000) > 20 * at(skin, 1200, 0, 9000));
});

test("the drum rings at the pitches of a round skin, and the organ plays the chimes' own chord, coming slowly", () => {
  const skin = drum({ random: dice(3) });
  const [on, off] = [[1, 1.593, 2.295], [1.28, 1.86, 2.6]].map((all) => all.map((k) => at(skin, 98 * k, 0, 6000)));
  assert.ok(on.every((e, i) => e > 2 * off[i]), `${on.map(Math.round)} over ${off.map(Math.round)}`);
  const pipes = organ({ random: dice(3) });
  for (const f of [146.83, 293.66, 440, 587.33]) assert.ok(at(pipes, f, 12000, 36000) > 20 * at(pipes, f * 1.06, 12000, 36000), `${f} Hz`);
  for (const f of [349.23, 415.3, 466.16]) assert.ok(at(pipes, 440, 12000, 36000) > 20 * at(pipes, f, 12000, 36000), `${f} Hz is not in it`);
  const high = (from, to) => Math.max(...pipes.slice(from, to).map(Math.abs));
  assert.ok(high(0, 480) < 0.25 && high(6000, 24000) > 0.8, "no click at its start");
});

// What sound.js does with them, against a browser that only writes down what it is given.
let played, buffers, later;
const real = { AudioContext: globalThis.AudioContext, requestIdleCallback: globalThis.requestIdleCallback };
class Context extends EventTarget {
  state = "running";
  currentTime = 1;
  sampleRate = 48000;
  destination = {};
  async resume() {}
  async close() {}
  createGain = () => ({ gain: { setValueAtTime() {}, linearRampToValueAtTime(v) { this.peak = v; }, exponentialRampToValueAtTime() {} }, connect: (to) => to });
  createOscillator = () => {
    const o = { frequency: { setValueAtTime: (f) => (o.f = f) }, connect: (g) => (o.g = g), start: (t) => played.push({ f: o.f, t, peak: o.g.gain.peak }), stop() {} };
    return o;
  };
  createBufferSource = () => {
    const s = { connect: (to) => to, start: (t) => played.push({ data: s.buffer.data, t }) };
    return s;
  };
  createBuffer = (_, n) => {
    const data = new Float32Array(n);
    buffers += 1;
    return { data, getChannelData: () => data };
  };
}
beforeEach((t) => {
  [played, buffers, later] = [[], 0, []];
  t.mock.timers.enable({ apis: ["setTimeout"] });
  globalThis.AudioContext = Context;
  globalThis.requestIdleCallback = (f) => later.push(f);
});
const open = [];
afterEach(() => {
  for (const sound of open.splice(0)) {
    sound.rest();
    sound.on = false;
  }
  Object.assign(globalThis, real);
});
function box() {
  const sound = createSound({ log: { info() {}, warn() {}, warnRepeat() {} } });
  open.push(sound);
  sound.wake();
  return sound;
}
const quiet = async (t) => {
  for (let i = 0; i < 20; i += 1) await null;
  t.mock.timers.tick(1);
};
/** Let the page be idle until it has nothing left to do; how many turns that took. */
function idle() {
  let n = 0;
  for (; later.length && n < 100; n += 1) later.shift()();
  return n;
}

test("off, no sample is made, not even ahead of time; on, none before the first sound", async (t) => {
  const made = t.mock.method(Math, "random").mock; // no sample comes about without it
  const sound = box();
  sound.clay("down");
  sound.water(2, 1);
  await quiet(t);
  assert.deepEqual([buffers, later.length, played.length, made.callCount()], [0, 0, 0, 0]);
  sound.on = true;
  await quiet(t);
  assert.deepEqual([buffers, later.length, made.callCount()], [0, 0, 0]);
  sound.clay("lift");
  await quiet(t);
  assert.deepEqual([buffers, later.length], [1, 1]);
  assert.equal(idle(), 16, "one of each, and then it is done");
  sound.water(1, 3);
  await quiet(t);
  assert.equal(idle(), 1, "one is played, one is made");
  sound.clay("lift");
  await quiet(t);
  for (const stop of [() => (sound.on = false), () => sound.rest()]) {
    assert.equal(later.length, 1, "one is to be made");
    stop();
    const before = made.callCount();
    idle();
    assert.equal(made.callCount(), before, "switched off or shut, no more are made");
    sound.on = true;
    sound.clay("lift");
    await quiet(t);
  }
});

test("ten fast taps are all heard, and no two sounds are the same samples", async (t) => {
  const sound = box();
  sound.on = true;
  await quiet(t);
  for (let i = 0; i < 10; i += 1) sound.clay(i % 2 ? "down" : "lift");
  for (let i = 0; i < 3; i += 1) sound.water(2, 0);
  await quiet(t);
  idle();
  sound.water(2, 0);
  await quiet(t);
  assert.equal(played.length, 14);
  for (const [i, a] of played.entries()) for (const b of played.slice(i + 1)) assert.ok(a.data.length !== b.data.length || a.data.some((v, j) => v !== b.data[j]));
});

test("a sound that has to be made first is made after the move, and is on time if it can be", async (t) => {
  const sound = box();
  sound.on = true;
  await quiet(t);
  sound.water(4, 0);
  for (let i = 0; i < 20; i += 1) await null;
  assert.equal(buffers, 0, "not in the move");
  t.mock.timers.tick(1);
  assert.deepEqual([buffers, played[0].t], [1, 1.18]);
});

test("a sound that has to be made waits for the move to be drawn, and one that comes too late is left out", async (t) => {
  const frames = [];
  globalThis.requestAnimationFrame = (f) => frames.push(f);
  t.after(() => delete globalThis.requestAnimationFrame);
  let clock = 1;
  globalThis.AudioContext = class extends Context {
    constructor() {
      super();
      Object.defineProperty(this, "currentTime", { get: () => clock });
    }
  };
  const sound = box();
  sound.on = true;
  await quiet(t);
  sound.clay("lift");
  await quiet(t);
  assert.equal(played.length, 0, "no frame yet");
  frames.shift()();
  t.mock.timers.tick(1);
  assert.equal(played.length, 1);
  sound.clay("bump");
  await quiet(t);
  clock = 1.6;
  frames.shift()();
  t.mock.timers.tick(1);
  assert.equal(played.length, 1, "more than half a second after the knock");
});

test("a stream that is stopped sounds when it gets there, and a sound still to be made goes with its audio", async (t) => {
  const sound = box();
  sound.on = true;
  await quiet(t);
  sound.clay("bump", 0.25);
  await quiet(t);
  assert.equal(played[0].t, 1.25);
  for (const stop of [() => (sound.on = false), () => sound.rest()]) {
    sound.on = true;
    sound.water(3, 1);
    for (let i = 0; i < 20; i += 1) await null;
    stop();
    sound.on = true;
    sound.solved(0); // another context is there by now
    await quiet(t);
  }
  assert.equal(played.filter((p) => p.data).length, 1);
});

test("the chimes climb: n jars take the last n notes, the last jar the top one, and the finish plays them all, four at least", async (t) => {
  const climb = [110, 146.83, 185, 220, 293.66, 369.99, 440, 587.33];
  const sound = box();
  sound.on = true;
  await quiet(t);
  const loud = () => played.splice(0).filter((p) => Math.abs(p.peak - 0.128) < 1e-9).map((p) => p.f); // without the octave under the deep ones
  for (const all of [1, 2, 3, 4, 6, 8]) {
    for (let n = 1; n <= all; n += 1) sound.full(n, all);
    await quiet(t);
    assert.deepEqual(loud(), climb.slice(-all));
    sound.solved(all);
    await quiet(t);
    assert.deepEqual(loud(), climb.slice(-Math.max(4, all)));
  }
  for (let n = 1; n <= 4; n += 1) sound.full(n, 4);
  sound.solved(4);
  await quiet(t);
  assert.equal(played.length, 8, "a small board's are what they were: one pitch each");
  played = [];
  sound.full(1, 8);
  await quiet(t);
  assert.deepEqual(played.map((p) => p.f), [110, 220], "a deep one has its octave, which a small speaker carries");
});
