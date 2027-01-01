// The box's sound (#1319) against a browser as measured: a context says `running` whatever it is heard on.
import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";
import { BEAT, HOLDS, LOOK, SETTLE, SOON, createSound } from "./fleet/games/sound.js";

let outputs, contexts, heard, hears, starts, hangs, asked, answers;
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
  [outputs, contexts, heard, hears, starts, hangs, asked, answers] = [1, [], 0, new Set(), true, false, 0, []];
  t.mock.timers.enable({ apis: ["setTimeout"] });
  globalThis.AudioContext = Context;
  const mediaDevices = {
    enumerateDevices: () => {
      asked += 1;
      return hangs ? new Promise((ok, no) => answers.push({ ok, no })) : Promise.resolve([{ kind: "audioinput" }, ...Array(outputs).fill({ kind: "audiooutput", deviceId: "" })]);
    },
    addEventListener: (_, f) => hears.add(f),
    removeEventListener: (_, f) => hears.delete(f),
  };
  Object.defineProperty(globalThis, "navigator", { configurable: true, value: { mediaDevices } });
});
const open = []; // every box's sound a test made: off at its end, or its look for a speaker keeps the process alive
afterEach(async () => {
  for (const sound of open.splice(0)) {
    sound.rest();
    sound.on = false;
  }
  await null;
  globalThis.AudioContext = real.AudioContext;
  Object.defineProperty(globalThis, "navigator", real.navigator);
});

function made(listed = true) {
  const lines = [];
  const log = { info: (text, f) => lines.push(["info", text, f]), warn: (text, err, f) => lines.push(["warn", text, f]), warnRepeat: (key, text, err, f) => lines.push(["warn", text, f]) };
  let changes = 0;
  const sound = createSound({ listed, log, changed: () => (changes += 1) });
  open.push(sound);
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
/** Was a chime heard? It is the one sound that needs no samples. */
async function tap(sound) {
  const before = heard;
  sound.full(4, 4); // not awaited: one that waits for ever is not heard, and must not hold the test
  await rest();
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
  const late = sound.full(4, 4);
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
  sound.full(4, 4);
  await soon(t, LOOK);
  assert.ok(heard > before);
  const phone = made(false);
  asked = 0;
  phone.sound.on = true;
  phone.sound.full(4, 4); // made within the press itself, or a phone keeps it silent
  assert.equal(contexts.length, 2);
  await rest();
  assert.equal(asked, 0);
});

test("a list that cannot say (none to ask, or it refuses): what plays counts, and it is asked once", async (t) => {
  for (const mediaDevices of [undefined, { enumerateDevices: () => ((asked += 1), Promise.reject(new Error("no"))), addEventListener() {}, removeEventListener() {} }]) {
    Object.defineProperty(globalThis, "navigator", { configurable: true, value: { mediaDevices } });
    asked = 0;
    starts = false;
    const { sound, lines } = made();
    sound.on = true;
    await soon(t);
    assert.equal(sound.lack, "did not start");
    starts = true;
    await soon(t, BEAT);
    assert.equal(await tap(sound), true);
    await soon(t);
    await soon(t, HOLDS);
    assert.equal(sound.lack, null, "it plays, and nothing says it does not");
    assert.equal(lines.at(-1)[1], "the box's sound is on");
    const looks = asked;
    for (let i = 0; i < 5; i += 1) await soon(t, BEAT);
    assert.equal(asked, looks);
    sound.rest();
  }
});

test("a list that comes late: one with an output cuts nothing that plays, one without says so", async (t) => {
  hangs = true;
  const { sound } = made();
  sound.on = true;
  sound.solved();
  await soon(t, LOOK);
  const [ctx] = contexts;
  assert.equal(ctx.state, "running");
  for (const { ok } of answers.splice(0)) ok([{ kind: "audiooutput" }]);
  await rest();
  assert.equal(await tap(sound), true);
  assert.deepEqual([contexts.length, ctx.state], [1, "running"], "the chord rings on");
  sound.rest();
  sound.wake();
  await soon(t, LOOK);
  for (const { ok } of answers.splice(0)) ok([]);
  await rest();
  assert.equal(sound.lack, "no speaker");
});

test("a browser that gives no audio at all: said once, and nothing is thrown", async (t) => {
  let tries = 0;
  globalThis.AudioContext = class {
    constructor() {
      tries += 1;
      throw new DOMException("no", "NotSupportedError");
    }
  };
  const { sound, lines } = made();
  sound.on = true;
  await soon(t);
  assert.equal(await tap(sound), false);
  await soon(t, BEAT);
  assert.ok(tries > 2, "it goes on trying while the box is open");
  assert.equal(sound.lack, "did not start");
  assert.deepEqual(lines.map(([level, , f]) => [level, f.state]), [["warn", "NotSupportedError"]]);
  globalThis.AudioContext = Context;
  await soon(t, BEAT);
  assert.equal(await tap(sound), true);
});

test("a speaker that comes while the list is slow is heard, though the context before it was deaf", async (t) => {
  outputs = 0;
  const { sound } = made();
  sound.on = true;
  assert.equal(await tap(sound), false);
  await soon(t);
  assert.equal(sound.lack, "no speaker");
  outputs = 1;
  hangs = true;
  await soon(t, BEAT);
  await soon(t, LOOK);
  for (const { ok } of answers.splice(0)) ok([{ kind: "audiooutput" }]);
  await rest();
  hangs = false;
  assert.equal(await tap(sound), true);
  await soon(t);
  assert.equal(sound.lack, null);
});

test("two looks at once are one question, and its late answer counts", async (t) => {
  outputs = 0;
  hangs = true;
  const { sound } = made();
  sound.on = true;
  await soon(t, LOOK - 50);
  sound.full(4, 4);
  await soon(t, 50);
  assert.equal(asked, 1);
  for (const { ok } of answers.splice(0)) ok([]);
  await rest();
  assert.equal(sound.lack, "no speaker");
  hangs = false;
  outputs = 1;
  await soon(t, BEAT);
  assert.equal(await tap(sound), true, "it goes on looking, and a speaker that comes is heard");
});

test("a late answer to a box that is shut, or has its sound off, changes nothing", async (t) => {
  for (const leave of [(sound) => sound.rest(), (sound) => (sound.on = false)]) {
    hangs = true;
    const { sound, lines } = made();
    sound.on = true;
    await soon(t, LOOK);
    leave(sound);
    const [n, looks] = [contexts.length, asked];
    for (const { ok } of answers.splice(0)) ok([]);
    await rest();
    await soon(t, BEAT);
    assert.deepEqual([sound.lack, lines.length, contexts.length, asked], [null, 0, n, looks]);
  }
});

test("one seen late is one seen: when it goes, no context is made without it", async (t) => {
  hangs = true;
  const { sound } = made();
  sound.on = true;
  await soon(t, LOOK);
  for (const { ok } of answers.splice(0)) ok([{ kind: "audiooutput" }]);
  await rest();
  hangs = false;
  outputs = 0;
  for (const f of hears) f();
  await soon(t, SETTLE);
  await soon(t, BEAT);
  const n = contexts.length;
  assert.equal(await tap(sound), false);
  assert.equal(contexts.length, n);
  assert.equal(sound.lack, "no speaker");
});

test("two taps before the first answer are both heard, on one context", async () => {
  const { sound } = made();
  sound.on = true;
  sound.full(4, 4);
  const before = heard;
  sound.full(4, 4);
  await rest();
  assert.ok(heard - before >= 2, "a note each");
  assert.deepEqual(contexts.map((c) => c.state), ["running"]);
});

test("a slow list that says there is none after all: what was made meanwhile is let go", async (t) => {
  const { sound } = made();
  sound.on = true;
  await soon(t);
  hangs = true;
  outputs = 0;
  for (const f of hears) f();
  await soon(t, SETTLE);
  await soon(t, BEAT);
  await soon(t, LOOK);
  assert.equal(contexts.at(-1).state, "running");
  for (const { ok } of answers.splice(0)) ok([]);
  await rest();
  assert.ok(contexts.every((c) => c.state === "closed"), "one that lost its output keeps later ones silent");
  assert.equal(sound.lack, "no speaker");
});

test("one look gives up, and the one beside it still hears yes: what was made stays", async (t) => {
  hangs = true;
  const { sound } = made();
  sound.on = true;
  await soon(t, LOOK - 50);
  sound.full(4, 4);
  await soon(t, 50);
  for (const { ok } of answers.splice(0)) ok([{ kind: "audiooutput" }]);
  await rest();
  assert.deepEqual(contexts.map((c) => c.state), ["running"]);
});
