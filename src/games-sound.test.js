// The box's sound (#1319) against a browser as measured: a context says `running` whatever it is heard on.
import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";
import { BEAT, HOLDS, LOOK, SETTLE, SOON, createSound } from "./fleet/games/sound.js";

let outputs, contexts, heard, hears, starts, hangs, asked;
const param = { setValueAtTime() {}, linearRampToValueAtTime() {}, exponentialRampToValueAtTime() {} };
class Context extends EventTarget {
  constructor() {
    super();
    this.state = "suspended";
    this.currentTime = 0;
    this.sampleRate = 48000;
    this.destination = {};
    // Deaf: made with no output there, or while one that lost its output was alive.
    this.deaf = !outputs || contexts.some((c) => c.state !== "closed" && (c.deaf || c.lost));
    contexts.push(this);
  }
  node = () => ({ gain: param, frequency: param, Q: {}, connect: (to) => to, start: () => this.state === "running" && !this.deaf && !this.lost && outputs && (heard += 1), stop() {} });
  createGain = this.node;
  createOscillator = this.node;
  createBufferSource = this.node;
  createBiquadFilter = this.node;
  createBuffer = (_, n) => ({ getChannelData: () => new Float32Array(n) });
  async resume() {
    if (this.state === "closed") throw new Error("closed");
    if (starts && !this.lost) this.state = "running";
  }
  async close() {
    this.state = "closed";
  }
  fail() {
    this.lost = true;
    this.state = "suspended";
    this.onerror?.();
  }
}
const real = { AudioContext: globalThis.AudioContext, navigator: Object.getOwnPropertyDescriptor(globalThis, "navigator") };
beforeEach((t) => {
  [outputs, contexts, heard, hears, starts, hangs, asked] = [1, [], 0, new Set(), true, false, 0];
  t.mock.timers.enable({ apis: ["setTimeout"] });
  globalThis.AudioContext = Context;
  const mediaDevices = {
    enumerateDevices: () => {
      asked += 1;
      return hangs ? new Promise(() => {}) : Promise.resolve([{ kind: "audioinput" }, ...Array(outputs).fill({ kind: "audiooutput", deviceId: "" })]);
    },
    addEventListener: (_, f) => hears.add(f),
    removeEventListener: (_, f) => hears.delete(f),
  };
  Object.defineProperty(globalThis, "navigator", { configurable: true, value: { mediaDevices } });
});
afterEach(() => {
  globalThis.AudioContext = real.AudioContext;
  Object.defineProperty(globalThis, "navigator", real.navigator);
});

function made(listed = true) {
  const lines = [];
  const log = { info: (text, f) => lines.push(["info", text, f]), warn: (text, err, f) => lines.push(["warn", text, f]), warnRepeat: (key, text, err, f) => lines.push(["warn", text, f]) };
  let changes = 0;
  const sound = createSound({ listed, log, changed: () => (changes += 1) });
  sound.wake();
  return { sound, lines, changes: () => changes };
}
const rest = async () => {
  for (let i = 0; i < 20; i += 1) await null;
};
const soon = async (t, ms = SOON) => {
  await rest();
  t.mock.timers.tick(ms);
  await rest();
};
/** Was a tap on clay heard? */
async function tap(sound) {
  const before = heard;
  await sound.clay();
  await rest();
  return heard > before;
}
const change = () => [...hears].forEach((f) => f());

test("off, nothing is made and nothing is looked for", async () => {
  const { sound } = made();
  for (const f of ["clay", "water", "full", "solved"]) await sound[f](1);
  assert.deepEqual([contexts.length, asked, hears.size], [0, 0, 0]);
});

test("no speaker at first, then one: the next sound plays on it, and the log says why", async (t) => {
  outputs = 0;
  const { sound, lines, changes } = made();
  sound.on = true;
  assert.equal(await tap(sound), false);
  await soon(t);
  assert.equal(sound.lack, "no speaker");
  for (let i = 0; i < 5; i += 1) await tap(sound);
  outputs = 1; // and no word of it: Chromium may not tell a page that has no permission
  assert.equal(await tap(sound), true);
  await soon(t);
  assert.equal(sound.lack, null);
  assert.equal(changes(), 2);
  assert.equal(lines.length, 1, "it has yet to hold");
  await soon(t, HOLDS);
  assert.deepEqual(lines.map(([level, text, f]) => [level, text, f.made]), [
    ["info", "the box's sound has no speaker", "switched on"],
    ["info", "the box's sound is on", "a speaker came"],
  ], "once a change, never once a sound");
  assert.deepEqual(lines[1][2], { event: "box_sound", state: "running", rate: 48000, output: "default", made: "a speaker came" });
  assert.equal(contexts.filter((c) => c.state !== "closed").length, 1, "the deaf one is let go");
});

test("the speaker goes and comes back: silence between, no context without one, and nothing is made up for", async (t) => {
  const { sound, lines } = made();
  sound.on = true;
  assert.equal(await tap(sound), true);
  await soon(t);
  await soon(t, HOLDS);
  outputs = 0;
  contexts.at(-1).fail();
  for (let i = 0; i < 4; i += 1) assert.equal(await tap(sound), false);
  await soon(t, BEAT);
  assert.equal(contexts.length, 1, "none is made while there is no output: it would keep later ones silent");
  outputs = 1;
  const before = heard;
  await soon(t, BEAT);
  assert.equal(heard, before, "what was missed stays missed");
  assert.equal(await tap(sound), true);
  await soon(t);
  await soon(t, HOLDS);
  assert.deepEqual(lines.map(([level, , f]) => [level, f.event, f.made]), [
    ["info", "box_sound", "switched on"], ["warn", "box_sound_lost", undefined], ["info", "box_sound", "an error"], ["info", "box_sound", "a speaker came"],
  ]);
});

test("with the box open a fresh one is ready before the next sound, and a first one that fails costs no second sound", async (t) => {
  outputs = 0;
  const { sound } = made();
  sound.on = true;
  await soon(t);
  assert.equal(contexts.length, 0, "nothing was played, and there is nothing to play on");
  outputs = 1;
  await soon(t, BEAT);
  assert.equal(contexts.length, 1);
  contexts[0].fail(); // as the first one after an output is back does
  await soon(t, BEAT);
  assert.equal(contexts.length, 2);
  const looks = asked;
  assert.equal(await tap(sound), true);
  for (let i = 0; i < 5; i += 1) await soon(t, BEAT);
  assert.equal(asked, looks, "one that plays needs no looking after");
  outputs = 0;
  contexts.at(-1).fail();
  sound.rest();
  for (let i = 0; i < 5; i += 1) await soon(t, BEAT);
  assert.equal(asked, looks, "and a box that is shut looks for nothing");
});

test("the outputs change while it plays: one fresh context, after the last word of it", async (t) => {
  const { sound } = made();
  sound.on = true;
  await tap(sound);
  await soon(t);
  for (let i = 0; i < 4; i += 1) {
    change();
    await soon(t, SETTLE - 10);
  }
  assert.equal(contexts[0].state, "running", "it has not settled");
  await soon(t, SETTLE);
  assert.equal(contexts[0].state, "closed");
  await soon(t, BEAT);
  assert.equal(await tap(sound), true);
  assert.equal(contexts.length, 2);
});

test("one the system interrupted is left alone until it is given back", async (t) => {
  const { sound } = made();
  sound.on = true;
  await tap(sound);
  await soon(t);
  const [ctx] = contexts;
  ctx.state = "interrupted";
  change();
  await soon(t, SETTLE);
  assert.equal(await tap(sound), false);
  assert.deepEqual([contexts.length, ctx.state], [1, "interrupted"]);
  ctx.state = "running";
  ctx.dispatchEvent(new Event("statechange"));
  await soon(t, SETTLE);
  assert.equal(await tap(sound), true);
  assert.equal(contexts.length, 2, "and then the change of outputs counts");
});

test("a context that does not run: said once, let go, and tried afresh at the next sound", async (t) => {
  starts = false;
  const { sound, lines } = made();
  sound.on = true;
  for (let i = 0; i < 3; i += 1) {
    assert.equal(await tap(sound), false);
    await soon(t);
  }
  assert.equal(sound.lack, "did not start");
  assert.equal(contexts.filter((c) => c.state !== "closed").length, 0, "none is kept");
  assert.deepEqual(lines.map(([level, text, f]) => [level, text, f.state]), [["warn", "the box's sound did not start", "suspended"]]);
  starts = true;
  await tap(sound);
  assert.equal(await tap(sound), true);
  await soon(t);
  assert.equal(sound.lack, null);
});

test("an output that fails again and again is never said to be on", async (t) => {
  const { sound, lines } = made();
  sound.on = true;
  for (let i = 0; i < 6; i += 1) {
    await tap(sound);
    await soon(t);
    await soon(t, 600);
    contexts.at(-1).fail();
  }
  assert.deepEqual([...new Set(lines.map(([, text]) => text))], ["the box's sound lost its output"]);
});

test("the box shut: its audio is let go, a look still under way plays nothing, and opened again it sounds", async (t) => {
  const { sound, lines } = made();
  sound.on = true;
  await tap(sound);
  await soon(t);
  await soon(t, HOLDS);
  sound.rest();
  assert.deepEqual([contexts[0].state, hears.size], ["closed", 0]);
  const before = heard;
  const late = sound.clay();
  sound.rest();
  await late;
  assert.deepEqual([heard, contexts.length], [before, 1]);
  outputs = 0; // gone while it was shut, and back
  outputs = 1;
  sound.wake();
  assert.equal(await tap(sound), true);
  await soon(t);
  await soon(t, HOLDS);
  assert.equal(lines.length, 1, "opening the box is no news");
});

test("a list that never comes holds no sound back for long, and a phone's is not asked for", async (t) => {
  hangs = true;
  const { sound } = made();
  sound.on = true;
  const before = heard;
  sound.clay();
  await soon(t, LOOK);
  assert.ok(heard > before);
  const phone = made(false);
  asked = 0;
  phone.sound.on = true;
  phone.sound.clay(); // made within the press itself, or a phone keeps it silent
  assert.equal(contexts.length, 2);
  await rest();
  assert.equal(asked, 0);
});
