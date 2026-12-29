import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { LOOP_1X_HEIGHT, LOOP_1X_STRETCH, idleLoops, loopKind, mayPlay, setLoop, stillness } from "./fleet/idle.js";
import { identity } from "./fleet/model.js";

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

test("#388: a loop already playing is not played again, and one with no sources (WebKit, no VP9 alpha) never plays", () => {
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

// A WebM's frame size, [PixelWidth, PixelHeight], read down the EBML tree: Segment, Tracks,
// TrackEntry, Video. An element is an id and a size, each a variable-length integer.
const MASTERS = new Set([0x18538067, 0x1654ae6b, 0xae, 0xe0]);
function webmSize(webm) {
  const vint = (at, keepMarker) => {
    const first = webm[at];
    const len = first ? Math.clz32(first) - 23 : 9;
    if (len > 8 || at + len > webm.length) return null;
    let v = keepMarker ? first : first & (0xff >> len);
    for (let i = 1; i < len; i++) v = v * 256 + webm[at + i];
    return { v, len };
  };
  const size = [null, null];
  const walk = (from, to) => {
    for (let at = from; at < to; ) {
      const id = vint(at, true);
      const len = id && vint(at + id.len, false);
      if (!len) return;
      const body = at + id.len + len.len;
      const end = Math.min(to, body + len.v);
      if (MASTERS.has(id.v)) walk(body, end);
      else if (id.v === 0xb0 || id.v === 0xba) size[id.v === 0xb0 ? 0 : 1] = webm.readUIntBE(body, len.v);
      at = end;
    }
  };
  walk(0, webm.length);
  return size;
}

// Every character's loop slot (model.js idleLoop): a theme entry with `idle` and its three files.
const loopSlots = () => readdirSync(new URL("./fleet/themes/", import.meta.url))
  .filter((f) => f.endsWith(".json"))
  .flatMap((f) => {
    const theme = JSON.parse(readFileSync(new URL(`./fleet/themes/${f}`, import.meta.url), "utf8"));
    return Object.entries(theme.characters ?? {}).filter(([, c]) => "idle" in c).map(([voice, c]) => ({ theme: f, cast: theme, voice, folder: theme.faces, face: c.face }));
  });

test("#388: each character's loop is a file drop: seven files beside its face and one idle key, checked here", () => {
  const slots = loopSlots();
  // The stand's widths in css px, as wall.css lays them out: the short column, and the tall hero's.
  const css = readFileSync(new URL("./fleet/wall.css", import.meta.url), "utf8");
  const short = Number(css.match(/> \.card\.orchestrator \{ --stand-w: (\d+)px;/)[1]);
  const tall = Number(css.match(/\.wall\[data-hero="tall"\][^{]*\{ --stand-w: (\d+)px; \}/)[1]);
  assert.ok(slots.length >= 1, "Hephaestus's at least");
  for (const { theme, cast, voice, face } of slots) {
    // The loop the wall builds for a card wearing this character (a placed head, a stand and idle all needed).
    const { loop, figure } = identity({ session_id: `slot-${voice}`, face: voice }, cast);
    assert.ok(loop && figure?.stand, `${theme} ${face}: a card of theirs gets a loop (head [x, y, r], stand [aspect, x, y] and idle [x, y])`);
    const at = (path) => new URL(`./${path}`, import.meta.url);
    // The copies keep the stand's aspect: the 1x copy is LOOP_1X_HEIGHT tall, the 2x twice it. The short
    // stand draws the 1x copy smaller, the tall one at most LOOP_1X_STRETCH its size, at a 1x display.
    const h1 = LOOP_1X_HEIGHT;
    const w1 = Math.round((h1 * figure.stand.aspect) / 2) * 2;
    assert.ok(short / figure.stand.aspect <= h1, `${face}: the short stand (${short} px wide) is drawn within the 1x copy`);
    assert.ok(tall / figure.stand.aspect <= h1 * LOOP_1X_STRETCH, `${face}: the tall stand (${tall} px wide) within its stretch`);
    for (const [file, size] of [[loop.webm, [2 * w1, 2 * h1]], [loop.webm1x, [w1, h1]]]) {
      assert.ok(existsSync(at(file)), `${file} is there`);
      const webm = readFileSync(at(file));
      // A WebM audio track has an "A_" codec id (Matroska); VP9's alpha rides in BlockAdditions, flagged ALPHA_MODE (0x53C0) = 1.
      assert.ok(webm.includes("V_VP9") && !/A_(OPUS|VORBIS|AAC|MPEG)/.test(webm.toString("latin1")), `${file}: VP9 only`);
      assert.ok(webm.includes(Buffer.from([0x53, 0xc0, 0x81, 0x01])), `${file}: alpha`);
      assert.deepEqual(webmSize(webm), size, `${file}: its size`);
    }
    // Safari's copy: HEVC with alpha (Apple's `hvc1` and `muxa`; scripts/idle/hevc.py checks the rest), the 2x size, no sound, its index first.
    assert.ok(existsSync(at(loop.hevc)), `${loop.hevc} is there`);
    const hevc = readFileSync(at(loop.hevc));
    const entry = hevc.indexOf("hvc1", hevc.indexOf("stsd"));
    assert.ok(hevc.subarray(0, 64).includes("muxa") && entry > 0 && !hevc.includes("mp4a"), `${loop.hevc}: HEVC with alpha, no sound`);
    assert.deepEqual([hevc.readUInt16BE(entry + 28), hevc.readUInt16BE(entry + 30)], [2 * w1, 2 * h1], `${loop.hevc}: its size`);
    assert.ok(hevc.indexOf("moov") < hevc.indexOf("mdat"), `${loop.hevc}: its index before its frames`);
    // A WebP with alpha is VP8X with the alpha flag (0x10), or lossless VP8L.
    assert.ok(existsSync(at(loop.poster)), `${loop.poster} is there`);
    const webp = readFileSync(at(loop.poster));
    const kind = webp.toString("latin1", 12, 16);
    assert.ok((kind === "VP8X" && (webp[20] & 0x10) !== 0) || kind === "VP8L", `${face}: poster with alpha (${kind})`);
    // The whole figure the portrait opens to: square as the portrait's box, VP9 and H.264 (its index first, so it
    // plays as it arrives), no sound, and its first frame as the still.
    const full = readFileSync(at(loop.full.webm));
    assert.ok(full.includes("V_VP9") && !/A_(OPUS|VORBIS|AAC|MPEG)/.test(full.toString("latin1")), `${loop.full.webm}: VP9 only`);
    const [fw, fh] = webmSize(full);
    assert.ok(fw >= 640 && fw === fh, `${loop.full.webm}: square, at least 640 (${fw} x ${fh})`);
    const mp4 = readFileSync(at(loop.full.mp4));
    assert.ok(mp4.includes("ftyp") && mp4.includes("avc1") && !mp4.includes("mp4a"), `${loop.full.mp4}: H.264, no sound`);
    assert.ok(mp4.indexOf("moov") < mp4.indexOf("mdat"), `${loop.full.mp4}: its index before its frames`);
    assert.ok(existsSync(at(loop.full.poster)), `${loop.full.poster} is there`);
  }
  // And no loop file sits in a faces folder without its theme's key: it would never play.
  for (const folder of readdirSync(new URL("./fleet/faces/", import.meta.url), { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name)) {
    for (const file of readdirSync(new URL(`./fleet/faces/${folder}/`, import.meta.url)).filter((f) => /-idle(-1x|-full)?\.(webm|webp|mp4)$/.test(f))) {
      const face = file.replace(/-idle(-1x|-full)?\.(webm|webp|mp4)$/, "");
      assert.ok(slots.some((s) => s.folder === folder && s.face === face), `${folder}/${file} has an idle key in its theme`);
    }
  }
});

test("#388: the loop-size reader reads a real WebM, and a file of another size fails the slot", () => {
  const webm = readFileSync(new URL("./fleet/faces/kourai/hephaestus-idle-1x.webm", import.meta.url));
  assert.deepEqual(webmSize(webm), [282, 292]);
  // Video (0xE0) of 8 bytes: PixelWidth 480, PixelHeight 344; a stray B0 82 outside it is not read.
  assert.deepEqual(webmSize(Buffer.from([0xec, 0x84, 0xb0, 0x82, 0x00, 0x10, 0xe0, 0x88, 0xb0, 0x82, 0x01, 0xe0, 0xba, 0x82, 0x01, 0x58])), [480, 344]);
  assert.deepEqual(webmSize(Buffer.alloc(8)), [null, null], "no size elements");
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

test("#388: a loop drawn up to 1.25x the 1x copy plays it, a taller one the 2x; a repaint keeps it", () => {
  const loop = { webm: "x/h-idle.webm", webm1x: "x/h-idle-1x.webm", hevc: "x/h-idle.mp4", poster: "x/h-idle.webp" };
  const doc = { createElement: () => ({}) };
  const video = () => ({ dataset: {}, ownerDocument: doc, loads: 0, children: [], replaceChildren(...c) { this.children = c; }, load() { this.loads++; } });
  // Device px drawn: unknown, the short stand (Heph's, 228 css px tall) at 1x, 1.25x and 1.5x, the
  // tall one (362) at 1x, the 1x copy stretched as far as it may go, just past that, the tall one at
  // 1.25x, and the 2x copy's own height.
  const edge = LOOP_1X_HEIGHT * LOOP_1X_STRETCH;
  assert.equal(edge, 365, "the 1x copy at 125%");
  for (const [px, want] of [[0, loop.webm1x], [228, loop.webm1x], [285, loop.webm1x], [LOOP_1X_HEIGHT, loop.webm1x], [342, loop.webm1x], [362, loop.webm1x], [edge, loop.webm1x], [edge + 1, loop.webm], [453, loop.webm], [584, loop.webm]]) {
    const v = video();
    setLoop(v, loop, "vp9", px);
    assert.deepEqual([v.poster, v.children.map((s) => s.src)], [loop.poster, [want]], `${px} px`);
    setLoop(v, loop, "vp9", px);
    assert.equal(v.loads, 1, `${px} px: unchanged, it is left alone`);
  }
  for (const px of [0, 684]) {
    const safari = video();
    setLoop(safari, loop, "hevc", px);
    assert.deepEqual(safari.children.map((s) => [s.src, s.type]), [[loop.hevc, 'video/mp4; codecs="hvc1"']], `Safari has one copy, at ${px} px`);
  }
  const phone = video();
  setLoop(phone, loop, null, 1);
  assert.deepEqual([phone.poster, phone.children], [loop.poster, []], "no sources: the poster alone");
});

test("#1061: a loop the phone refuses to start, to save power, is said once and starts anew once it may", async () => {
  let saving = true;
  let made = 0;
  const away = new Set(); // below the fold
  // As WebKit does: whether a video may start is settled as it is made.
  const video = () => {
    const refuses = saving;
    made++;
    return {
      isConnected: true, paused: true, currentTime: 0, readyState: 0, plays: 0, dataset: {}, children: [], style: {},
      setAttribute() {},
      append(...c) { this.children = c; },
      querySelector() { return this.children[0]; },
      querySelectorAll() { return this.children; },
      replaceWith(next) { Object.assign(this, { isConnected: false, became: next }); },
      play() {
        this.plays++;
        if (refuses) return Promise.reject(Object.assign(new Error("low power"), { name: "NotAllowedError" }));
        this.paused = false;
        this.on.playing?.();
        return Promise.resolve();
      },
      pause() { this.paused = true; },
      closest: () => null,
      on: {},
      addEventListener(type, fn) { this.on[type] = fn; },
      ownerDocument: doc,
    };
  };
  const doc = Object.assign(new EventTarget(), { hidden: false, createElement: video });
  const reduce = Object.assign(new EventTarget(), { matches: false });
  let seen;
  globalThis.IntersectionObserver = class {
    constructor(cb) {
      seen = cb;
    }
    observe(v) {
      setTimeout(() => away.has(v) || v.became || seen([{ target: v, isIntersecting: true }]));
    }
    unobserve() {}
  };
  const wait = () => new Promise((r) => setTimeout(r, 5));
  const back = async () => {
    doc.hidden = true;
    doc.dispatchEvent(new Event("visibilitychange"));
    doc.hidden = false;
    doc.dispatchEvent(new Event("visibilitychange"));
    await wait();
  };
  const said = [];
  const loops = idleLoops(doc, reduce, (e) => said.push(e.name));
  const card = Object.assign(video(), { className: "loop", poster: "h.webp", dataset: { key: "k", px: "570" }, children: [{ src: "x/h-idle.mp4" }] });
  loops.watch(card);
  await wait();
  await back();
  assert.deepEqual([made, card.became.paused, said], [2, true, ["NotAllowedError"]], "still saving power: a new one, refused too, and nothing said twice");
  saving = false;
  await back();
  const now = card.became.became;
  assert.deepEqual([now.paused, now.poster, now.dataset.px, now.children[0].src, now.className], [false, "h.webp", "570", "x/h-idle.mp4", "loop"], "it moves, the same loop");
  assert.equal(loops.size, 1, "and the old ones are let go");
  await back();
  assert.equal(made, 3, "a loop that plays is kept");

  // One further down the page was made under the same rule, though never asked, and may have loaded; one that has played stays.
  saving = true;
  const card2 = (key, more) => Object.assign(video(), { className: "loop", dataset: { key }, children: [{ src: `x/${key}.mp4` }], ...more });
  const [top, below, plays] = [card2("top"), card2("below", { readyState: 1 }), card2("plays", { readyState: 4 })];
  away.add(below).add(plays);
  for (const v of [top, below, plays]) loops.watch(v);
  plays.on.playing();
  await wait();
  assert.deepEqual([top.plays, below.plays], [1, 0], "only the one in sight was asked");
  saving = false;
  await back();
  away.clear();
  assert.equal(plays.became, undefined, "a loop that has played keeps its element");
  seen([{ target: below.became, isIntersecting: true }]);
  assert.deepEqual([top.became.paused, below.became.paused], [false, false], "scrolled to later, it moves too");
  for (const v of [top.became, below.became, plays]) loops.drop(v);
  said.length = 1;
  // Nothing refused, as in Chrome and the app: one that never played, out of sight, keeps its element.
  const idle = card2("idle");
  away.add(idle);
  loops.watch(idle);
  await back();
  assert.equal(idle.became, undefined, "no refusal, no new element");
  loops.drop(idle);
  // One that has played and is refused later is stuck as well.
  saving = true;
  const later = card2("later");
  loops.watch(later);
  later.on.playing();
  await wait();
  saving = false;
  await back();
  assert.equal(later.became?.paused, false, "refused after it had played, it starts anew");
  loops.drop(later.became);
  said.length = 1;

  // Another copy refused is another thing said; and one refused can still break, and is then left alone.
  saving = true;
  const other = Object.assign(video(), { className: "full full-loop", dataset: { key: "a" }, children: [{ src: "x/a.mp4" }] });
  loops.watch(other);
  await wait();
  other.dataset.key = "b";
  loops.watch(other);
  await wait();
  assert.deepEqual(said, ["NotAllowedError", "NotAllowedError", "NotAllowedError"], "once for each source");
  await back();
  assert.equal(other.became, undefined, "the portrait keeps its own");
});

test("#1061: each browser gets the copy whose alpha it draws, or none", () => {
  const apple = "Apple Computer, Inc.";
  for (const [who, nav, want] of [
    ["the app and Chrome", { userAgentData: {}, vendor: "Google Inc.", platform: "Win32" }, "vp9"],
    ["Safari on an iPhone, and Chrome there", { vendor: apple, platform: "iPhone" }, "hevc"],
    ["an iPad, which says it is a Mac", { vendor: apple, platform: "MacIntel" }, "hevc"],
    ["WebKitGTK", { vendor: apple, platform: "Linux x86_64" }, null],
    ["Firefox on a Mac", { vendor: "", platform: "MacIntel" }, null],
    ["Chrome on a page with no secure origin", { vendor: "Google Inc.", platform: "Linux armv81" }, null],
  ]) assert.equal(loopKind(nav), want, who);
});

test("#388: a covered wall rests its loops as a hidden page does, and plays them again uncovered", async () => {
  const { isCovered, resting, setCovered } = await import("./fleet/rest.js");
  const doc = new EventTarget();
  doc.hidden = false;
  let heard = 0;
  doc.addEventListener("restchange", () => heard++);
  assert.equal(resting(doc), false);
  setCovered(true, doc);
  setCovered(true, doc);
  assert.deepEqual([isCovered(), resting(doc), heard], [true, true, 1], "one change, said once");
  setCovered(false, doc);
  assert.deepEqual([resting(doc), heard], [false, 2]);
  doc.hidden = true;
  assert.equal(resting(doc), true, "a hidden page rests too");
});

test("#388: the controller rests a loop while the wall is covered, and plays it once uncovered", async () => {
  const { setCovered } = await import("./fleet/rest.js");
  const { doc, video, show, loops } = rig();
  const v = video();
  loops.watch(v);
  show(v, true);
  assert.equal(v.paused, false);
  setCovered(true, doc);
  assert.deepEqual([v.paused, v.currentTime], [true, 0], "covered: paused on its first frame");
  loops.watch(v);
  assert.equal(v.paused, true, "a repaint while covered does not start it");
  setCovered(false, doc);
  assert.equal(v.paused, false, "uncovered, it plays again");
});

test("#388: the app tells the wall when it is covered, and the wall's loops listen", () => {
  const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
  assert.match(read("./fleet/wall.js"), /if \(inTauri\) follow\("covered_subscribe", \(m\) => setCovered\(m\?\.covered === true\)\)/);
  assert.match(read("./fleet/idle.js"), /hidden: resting\(doc\)/, "the loops read rest.js's one rule");
  assert.match(read("./fleet/wall.js"), /if \(svg && \(reducedMotion\(\) \|\| resting\(\)\)\) \{/, "the speaking waves rest too");
  assert.match(read("../src-tauri/src/main.rs"), /fleet::health_subscribe,\s*fleet::covered_subscribe,/);
  assert.match(read("../src-tauri/src/main.rs"), /\.manage\(fleet::CoveredFeed::default\(\)\)/);
  // The backdrop rests with the loops (the clock's frame loop: fleet-day.test.js).
  // One rule rests the backdrop and the speaking waves, for a hidden page and a covered wall alike.
  const wall = read("./fleet/wall.js");
  assert.match(wall, /const rest = \(\) => \{\n  wallBackdrop\?\.classList\.toggle\("paused", resting\(\)\);\n  if \(!resting\(\) && !frameId\) drawSpeaking\(\);/);
  assert.match(wall, /addEventListener\("restchange", rest\);\ndocument\.addEventListener\("visibilitychange", \(\) => \{\n  rest\(\);/);
});

test("#824: characters stand still when their setting is off or the system asks, and until the setting is known", () => {
  const reduce = Object.assign(new EventTarget(), { matches: false });
  const system = (on) => {
    reduce.matches = on;
    reduce.dispatchEvent(new Event("change"));
  };
  const still = stillness(null, reduce);
  let told = 0;
  still.addEventListener("change", () => (told += 1));
  assert.deepEqual([still.matches, still.on], [true, null], "not known yet: no loop starts only to stop");
  still.set(true);
  assert.deepEqual([still.matches, told], [false, 1]);
  still.set(true);
  assert.equal(told, 1, "the same again tells nobody");
  still.set(false);
  assert.deepEqual([still.matches, told], [true, 2]);
  system(true);
  assert.deepEqual([still.matches, told], [true, 2], "still already");
  still.set(true);
  assert.deepEqual([still.matches, still.on, told], [true, true, 2], "the system wins over the switch");
  system(false);
  assert.deepEqual([still.matches, told], [false, 3], "and the choice made meanwhile holds");
});
