import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { idleLoops, mayPlay, setLoop } from "./fleet/idle.js";

test("#388: a loop plays only on screen, in a shown page, with motion allowed, on an awake card", () => {
  for (const onScreen of [false, true])
    for (const hidden of [false, true])
      for (const reduced of [false, true])
        for (const resting of [false, true]) {
          const want = onScreen && !hidden && !reduced && !resting;
          assert.equal(mayPlay({ onScreen, hidden, reduced, resting }), want, JSON.stringify({ onScreen, hidden, reduced, resting }));
        }
});

// Stand-ins for the page, the reduced-motion query, the observer and a video.
function rig() {
  const doc = Object.assign(new EventTarget(), { hidden: false });
  const reduce = Object.assign(new EventTarget(), { matches: false });
  let seen;
  const observed = new Set();
  globalThis.IntersectionObserver = class {
    constructor(cb) {
      seen = cb;
    }
    observe(v) {
      observed.add(v);
    }
    unobserve(v) {
      observed.delete(v);
    }
  };
  const video = (opts = {}) => {
    const v = {
      isConnected: true,
      paused: true,
      currentTime: 0,
      readyState: 0,
      dim: false,
      sources: opts.sources ?? true,
      plays: 0,
      play() {
        this.plays++;
        this.paused = false;
        this.readyState = 4;
        this.currentTime = 1.2;
        return Promise.resolve();
      },
      pause() {
        this.paused = true;
      },
      closest(sel) {
        return sel === ".card.dim" && this.dim ? {} : null;
      },
      querySelector(sel) {
        return sel === "source" && this.sources ? {} : null;
      },
      dataset: { key: "k" },
      heard: [],
      addEventListener(type, fn, capture) {
        if (type === "error" && capture) this.heard.push(fn);
      },
    };
    return v;
  };
  const show = (v, on) => seen([{ target: v, isIntersecting: on }]);
  return { doc, reduce, video, show, observed, loops: idleLoops(doc, reduce) };
}

test("#388: the controller plays a watched loop once it shows, and holds the poster otherwise", () => {
  const { doc, reduce, video, show, observed, loops } = rig();
  const v = video();
  loops.watch(v);
  assert.ok(observed.has(v), "observed for being on screen");
  assert.equal(v.paused, true, "not before it is seen");
  show(v, true);
  assert.equal(v.paused, false, "plays on screen");
  show(v, false);
  assert.deepEqual([v.paused, v.currentTime], [true, 0], "off screen: paused on its first frame, the poster");
  show(v, true);
  doc.hidden = true;
  doc.dispatchEvent(new Event("visibilitychange"));
  assert.deepEqual([v.paused, v.currentTime], [true, 0], "a hidden window rests it");
  doc.hidden = false;
  doc.dispatchEvent(new Event("visibilitychange"));
  assert.equal(v.paused, false, "and shown again plays it");
  reduce.matches = true;
  reduce.dispatchEvent(new Event("change"));
  assert.deepEqual([v.paused, v.currentTime], [true, 0], "reduced motion shows the still");
  reduce.matches = false;
  reduce.dispatchEvent(new Event("change"));
  assert.equal(v.paused, false);
  v.dim = true;
  loops.watch(v);
  assert.deepEqual([v.paused, v.currentTime], [true, 0], "a resting card rests its loop");
  v.dim = false;
  loops.watch(v);
  assert.equal(v.paused, false);
});

test("#388: a loop already playing is not played again, and one with no sources (the phone) never plays", () => {
  const { video, show, loops } = rig();
  const v = video();
  loops.watch(v);
  show(v, true);
  loops.watch(v);
  loops.watch(v);
  assert.equal(v.plays, 1, "a repaint does not restart it");
  loops.watch(v);
  assert.equal(loops.size, 1, "watched once");
  const phone = video({ sources: false });
  loops.watch(phone);
  show(phone, true);
  assert.equal(phone.plays, 0);
});

test("#388: a loop starts under reduced motion never, and one whose card left is dropped", () => {
  const { reduce, video, show, observed, loops } = rig();
  reduce.matches = true;
  const v = video();
  loops.watch(v);
  show(v, true);
  assert.equal(v.plays, 0, "never started under reduced motion");
  reduce.matches = false;
  reduce.dispatchEvent(new Event("change"));
  assert.equal(v.plays, 1);
  v.isConnected = false;
  reduce.dispatchEvent(new Event("change"));
  assert.equal(v.paused, true, "a detached loop stops");
  loops.prune();
  assert.deepEqual([loops.size, observed.has(v)], [0, false], "and is no longer watched");
});

test("#388: the loop is VP9 with alpha and no sound track, its poster a cut-out", () => {
  const faces = new URL("./fleet/faces/kourai/", import.meta.url);
  // A WebM audio track has an "A_" codec id (Matroska); VP9's alpha rides in BlockAdditions, flagged ALPHA_MODE (0x53C0) = 1.
  for (const file of ["hephaestus-idle.webm", "hephaestus-idle-1x.webm"]) {
    const webm = readFileSync(new URL(file, faces));
    assert.ok(webm.includes("V_VP9") && !/A_(OPUS|VORBIS|AAC|MPEG)/.test(webm.toString("latin1")), `${file}: VP9 only`);
    assert.ok(webm.includes(Buffer.from([0x53, 0xc0, 0x81, 0x01])), `${file}: alpha`);
  }
  // A WebP with alpha is VP8X with the alpha flag (0x10), or lossless VP8L.
  const webp = readFileSync(new URL("hephaestus-idle.webp", faces));
  const kind = webp.toString("latin1", 12, 16);
  assert.ok((kind === "VP8X" && (webp[20] & 0x10) !== 0) || kind === "VP8L", `poster with alpha (${kind})`);
});

test("#388: a loop that cannot start is said once and tried no more; a pause that cut its start is not a failure", async () => {
  const doc = Object.assign(new EventTarget(), { hidden: false });
  const reduce = Object.assign(new EventTarget(), { matches: false });
  let seen;
  globalThis.IntersectionObserver = class {
    constructor(cb) {
      seen = cb;
    }
    observe() {}
    unobserve() {}
  };
  const said = [];
  const loops = idleLoops(doc, reduce, (e) => said.push(e.name === "Error" ? e.message : e.name));
  const sources = [{ src: "x/heph-idle.webm" }, { src: "x/heph-idle.mp4" }];
  const fake = (play) => ({
    isConnected: true,
    paused: true,
    currentTime: 0,
    readyState: 0,
    plays: 0,
    dataset: { key: "k" },
    heard: [],
    play() {
      this.plays++;
      return play();
    },
    pause() {
      this.paused = true;
    },
    closest: () => null,
    querySelector: () => sources[0],
    querySelectorAll: () => sources,
    lastElementChild: sources[1],
    addEventListener(type, fn, capture) {
      if (type === "error" && capture) this.heard.push(fn);
    },
  });
  const reject = (name) => () => Promise.reject(Object.assign(new Error(name), { name }));
  const aborted = fake(reject("AbortError"));
  const unsupported = fake(reject("NotSupportedError"));
  // Every source failed: play() stays pending, and only the last source's error says so.
  const pending = fake(() => new Promise(() => {}));
  for (const v of [aborted, unsupported, pending]) {
    loops.watch(v);
    seen([{ target: v, isIntersecting: true }]);
  }
  await new Promise((r) => setTimeout(r));
  pending.heard[0]({ currentTarget: pending, target: sources[0] });
  assert.deepEqual(said, ["NotSupportedError"], "one failed source of two is not yet a failure");
  pending.heard[0]({ currentTarget: pending, target: sources[1] });
  assert.deepEqual(said, ["NotSupportedError", "no playable source: heph-idle.webm, heph-idle.mp4"]);
  assert.equal(pending.paused, true, "a loop with no source is paused, so the pending play settles");
  for (const v of [unsupported, pending]) {
    const before = v.plays;
    loops.watch(v);
    doc.dispatchEvent(new Event("visibilitychange"));
    assert.equal(v.plays, before, "a broken loop is not tried again on each repaint");
  }
  const decoding = fake(() => Promise.resolve());
  decoding.error = { code: 3, message: "" };
  loops.watch(decoding);
  decoding.heard[0]({ currentTarget: decoding, target: decoding });
  assert.equal(said.at(-1), "the loop stopped: media error 3", "a frame that will not decode, mid-play");
  pending.dataset.key = "k2"; // new sources (setLoop)
  loops.watch(pending);
  assert.equal(pending.plays, 2, "new sources are tried");
  assert.equal(pending.heard.length, 1, "its error is heard once, however often it is watched");
});

test("#388: a display at 1.25x or less plays the 1x copy, a sharper one the 2x; a repaint keeps it", () => {
  const loop = { webm: "x/h-idle.webm", webm1x: "x/h-idle-1x.webm", poster: "x/h-idle.webp" };
  const doc = { createElement: () => ({}) };
  const video = () => ({ dataset: {}, ownerDocument: doc, loads: 0, children: [], replaceChildren(...c) { this.children = c; }, load() { this.loads++; } });
  for (const [dpr, want] of [[1, loop.webm1x], [1.25, loop.webm1x], [1.5, loop.webm], [2, loop.webm]]) {
    const v = video();
    setLoop(v, loop, true, dpr);
    assert.deepEqual([v.poster, v.children.map((s) => s.src)], [loop.poster, [want]], `dpr ${dpr}`);
    setLoop(v, loop, true, dpr);
    assert.equal(v.loads, 1, `dpr ${dpr}: unchanged, it is left alone`);
  }
  const phone = video();
  setLoop(phone, loop, false, 1);
  assert.deepEqual([phone.poster, phone.children], [loop.poster, []], "no sources: the poster alone");
});
