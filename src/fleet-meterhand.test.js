// Settings' sliders for the meter's size and place (fleet/meterhand.js, #1030).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { PAGE_LEVELS, PAST, createLane, createMeterHand, keyed, pixels, placeLine, placeSaid, placeSteps, placeWords, shareAt, travel } from "./fleet/meterhand.js";
import { ROWS } from "./settings/registry.js";
import { ZOOM_MAX_LEVEL, ZOOM_MIN_LEVEL, clampLevel, scaleAt } from "./zoom.js";

/** `turns` timers one after another, so a chain of the fake app's own is done first however slow the PC is. */
const tick = async (turns = 1) => {
  for (let i = 0; i < turns; i++) await new Promise((done) => setTimeout(done, 1));
};
const row = (id) => ROWS.find((r) => r.id === id);

test("the size slider has the wheel's own levels, in words, and 100% is its default", () => {
  const { min, max, step, words } = row("meter_size").control;
  assert.deepEqual([min, max, step], [ZOOM_MIN_LEVEL, ZOOM_MAX_LEVEL, 1]);
  const seen = [];
  for (let level = min; level <= max; level += step) {
    assert.equal(clampLevel(level), level, "each is a level the wheel can reach");
    assert.equal(words(level), `${Math.round(scaleAt(level) * 100)}%`);
    seen.push(words(level));
  }
  assert.deepEqual([seen[0], words(row("meter_size").fallback), seen.at(-1)], ["75%", "100%", "236%"]);
});

test("a place's share and its pixel are the app's own, line for line", () => {
  // geometry.rs is tested on the same file.
  const lines = readFileSync(new URL("../src-tauri/src/meter_shares.txt", import.meta.url), "utf8").split("\n").filter((l) => l && !l.startsWith("#"));
  assert.ok(lines.length > 100);
  for (const line of lines) {
    const [len, screen, share, start] = line.split(" ").map(Number);
    assert.equal(pixels(share, len, screen) + 0, start, line); // + 0: no -0
  }
  for (const [len, screen] of [[420, 1920], [32, 1080], [7, 1080], [1919, 1920]]) {
    const off = Math.floor(len / 4);
    for (let px = -off; px <= screen - len + off; px++) assert.equal(pixels(shareAt(px, len, screen), len, screen) + 0, px, `${px} of ${len}`);
    assert.deepEqual([-off - 50, 0, screen - len, screen + 50].map((px) => shareAt(px, len, screen) + 0), [-PAST, 0, 1, 1 + PAST]);
  }
  assert.equal(shareAt(-1, 3, 1080) + 0, 0, "too small to have a quarter");
});

test("a key moves a slider the way it points; Page keys go further; the ends hold", () => {
  // 1000 pixels of travel, and a quarter of 100 past each edge.
  const across = placeSteps(100, 1100);
  const down = { ...across, down: true };
  const at = (key, v, steps) => Math.round(keyed(key, v, steps) * 1000) / 1000 + 0;
  assert.deepEqual(["ArrowRight", "ArrowLeft", "ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End"].map((k) => at(k, 0.5, across)), [0.501, 0.499, 0.501, 0.499, 0.6, 0.4, -0.1, 1.1]);
  assert.deepEqual(["ArrowDown", "ArrowUp", "ArrowRight", "ArrowLeft", "PageDown", "PageUp", "Home", "End"].map((k) => at(k, 0.5, down)), [0.501, 0.499, 0.501, 0.499, 0.6, 0.4, -0.1, 1.1]);
  assert.deepEqual([at("ArrowUp", -0.1, down), at("ArrowDown", 1.1, down), at("PageUp", 1.05, across)], [-0.1, 1.1, 1.1]);
  const size = { step: (v, way) => v + way, page: (v, way) => v + way * PAGE_LEVELS, min: ZOOM_MIN_LEVEL, max: ZOOM_MAX_LEVEL };
  assert.deepEqual([keyed("PageUp", 0, size), keyed("PageDown", -1, size), keyed("ArrowRight", 9, size)], [3, -3, 9]);
  for (const other of ["Tab", "Enter", "a", " ", "Escape"]) assert.equal(keyed(other, 0.5, across), null, other);
});

test("an arrow key goes one pixel at a time through an edge; a Page key stops at it on its way", () => {
  const steps = placeSteps(420, 1920);
  const walk = (key, from, n) => Array.from({ length: n }, () => (from = keyed(key, from, steps))).map((v) => pixels(v, 420, 1920) + 0);
  assert.deepEqual(walk("ArrowLeft", 2 / 1500, 5), [1, 0, -1, -2, -3]);
  assert.deepEqual(walk("ArrowRight", shareAt(-2, 420, 1920), 4), [-1, 0, 1, 2]);
  assert.deepEqual(walk("ArrowRight", 1499 / 1500, 3), [1500, 1501, 1502]);
  assert.deepEqual(walk("ArrowLeft", shareAt(1501, 420, 1920), 3), [1500, 1499, 1498]);
  assert.deepEqual(walk("ArrowRight", 1.1, 2), [1605, 1605], "never more than a quarter");
  assert.deepEqual(walk("PageDown", 0.15, 4), [75, 0, -105, -105]);
  assert.deepEqual(walk("PageUp", -0.05, 2), [0, 150]);
  assert.deepEqual(walk("PageUp", 0.95, 3), [1500, 1605, 1605]);
  assert.deepEqual(walk("PageDown", 1.1, 2), [1500, 1350]);
  // A drag may leave it a hair off the edge, on the same pixel: that is the edge.
  assert.deepEqual(walk("PageDown", 0.0001, 1), [-105]);
});

test("a place reads as a person would say it, and only an edge is an edge", () => {
  assert.deepEqual(travel({ screen: [1920, 1080], size: [420, 58] }), [1500, 1022]);
  assert.deepEqual(travel({ screen: [1920, 1080], size: [2000, 1080] }), [0, 0]);
  const x = (share) => [placeWords("x", share, 420, 1920), placeLine("x", share, 420, 1920)];
  const y = (share) => [placeWords("y", share, 80, 1080), placeLine("y", share, 80, 1080)];
  assert.deepEqual(x(0), ["At the left edge", "0% across, 0 px"]);
  assert.deepEqual(x(1), ["At the right edge", "100% across, 1500 px"]);
  assert.deepEqual(y(0), ["At the top edge", "0% down, 0 px"]);
  assert.deepEqual(y(1), ["At the bottom edge", "100% down, 1000 px"]);
  assert.deepEqual(x(0.5), ["50% from the left, 750 pixels", "50% across, 750 px"]);
  assert.deepEqual(y(1 / 1000), ["1% from the top, 1 pixel", "1% down, 1 px"]);
  assert.deepEqual(y(0.999), ["99% from the top, 999 pixels", "99% down, 999 px"]);
  assert.deepEqual(x(-0.04), ["42 pixels past the left edge", "-4% across, 42 px off the left"]);
  assert.deepEqual(x(1.1), ["105 pixels past the right edge", "110% across, 105 px off the right"]);
  assert.deepEqual(x(shareAt(-1, 420, 1920)), ["1 pixel past the left edge", "-1% across, 1 px off the left"]);
  assert.deepEqual(x(shareAt(1501, 420, 1920)), ["1 pixel past the right edge", "101% across, 1 px off the right"]);
  assert.deepEqual(y(-0.1), ["20 pixels past the top edge", "-10% down, 20 px off the top"]);
  assert.deepEqual(y(1.05), ["10 pixels past the bottom edge", "105% down, 10 px off the bottom"]);
});

test("a place is said in a reset's question, a missing way left out", () => {
  const { words } = row("meter_spot").control;
  const said = (value) => placeSaid(value, [420, 80], [1920, 1080]) ?? words(value);
  assert.deepEqual(["home", "0.142,1,-1920,0", ",0.5,0,0", ",,0,0"].map(said), ["its home", "14% from the left, 213 pixels; at the bottom edge", "50% from the top, 500 pixels", "where it is"]);
  // A few pixels past an edge are never "0%": the slider's words, whole.
  assert.equal(said(`${shareAt(-5, 420, 1920)},${shareAt(1001, 80, 1080)},0,0`), "5 pixels past the left edge; 1 pixel past the bottom edge");
  // The row has them for the meter as it is now, and none before it is heard.
  const s = setup();
  assert.equal(s.hand.spot.said("0,0,0,0"), undefined);
  s.push();
  assert.equal(s.hand.spot.said("0,1.1,0,0"), "at the left edge; 20 pixels past the bottom edge");
});

test("a lane sends one ask at a time, the newest of each key, at most one a frame", async () => {
  const frames = [];
  const sent = [];
  let rests = 0;
  const lane = createLane({
    frame: () => new Promise((r) => frames.push(r)),
    send: (ask) => new Promise((r) => sent.push({ ask, done: r })),
    rest: () => rests++,
  });
  const draw = async () => {
    for (const f of frames.splice(0)) f();
    await tick();
  };
  const first = lane.ask({ x: 1 });
  lane.ask({ x: 2 });
  lane.ask({ y: 5 });
  assert.equal(sent.length, 0, "nothing before the frame");
  await draw();
  assert.deepEqual(sent.map((s) => s.ask), [{ x: 2, y: 5 }]);
  for (let x = 3; x <= 50; x++) lane.ask({ x });
  await draw();
  assert.equal(sent.length, 1, "none while one is on its way");
  sent[0].done();
  await tick();
  assert.equal(sent.length, 1, "nor in the frame its answer came in");
  await draw();
  assert.deepEqual(sent[1].ask, { x: 50 });
  assert.equal(rests, 0);
  sent[1].done();
  await first;
  assert.deepEqual([rests, lane.idle()], [1, null]);
  lane.ask({ x: 9 });
  lane.drop();
  await draw();
  assert.deepEqual([sent.length, lane.idle(), rests], [2, null, 2], "one dropped is never sent");
  lane.ask({ x: 10 });
  await draw();
  assert.deepEqual(sent[2].ask, { x: 10 }, "and the next one is");
});

/** Something that takes listeners, and `fire`s them. */
const target = (more = {}) => {
  const on = {};
  return {
    ...more,
    addEventListener(type, fn) {
      on[type] ??= new Set();
      on[type].add(fn);
    },
    removeEventListener: (type, fn) => on[type]?.delete(fn),
    fire(type, e = {}) {
      for (const fn of [...(on[type] ?? [])]) fn({ preventDefault() {}, ...e });
    },
  };
};
const slider = () => target({ value: "", attrs: {}, disabled: false, setAttribute(k, v) { this.attrs[k] = v; } });

/** The page's sliders beside a fake app that holds the meter. */
function setup({ refuse = null, deaf = false, on = true, wait = 40 } = {}) {
  const meter = { level: 0, layout: "full", size: [420, 80], screen: [1920, 1080], on: [-1920, 0], x: 0.5, y: 0.5, home: false };
  let n = 0;
  let shows = on;
  let tell;
  const calls = [];
  const notes = { size: "", spot: "" };
  const shown = {};
  const app = (change = {}) => ({ ...Object.assign(meter, change), size: [...meter.size], n: ++n });
  const push = (change) => tell(app(change));
  const invoke = async (cmd, args) => {
    calls.push([cmd, args]);
    await tick();
    if (cmd === "get_layout") return meter.layout === "compact";
    if (cmd === "meter_spot") return app();
    if (refuse) throw refuse;
    if (cmd === "set_meter_level") {
      if (!deaf) setTimeout(push, 1, { level: args.level });
      return undefined;
    }
    if (cmd === "reset_meter_spot") return app({ x: 0.9, y: 1, home: true });
    return app({ x: args.x ?? meter.x, y: args.y ?? meter.y, home: false });
  };
  const win = target();
  const input = slider();
  const [x, y] = [slider(), slider()];
  const value = {};
  const box = { style: { setProperty(k, v) { this[k] = v; } }, ownerDocument: { createElement: () => ({}) } };
  const says = { replaceChildren(...parts) { this.text = parts.map((p) => p.textContent); } };
  const hand = createMeterHand({
    invoke,
    subscribe: (fn) => { tell = fn; },
    meterOn: () => shows,
    log: { error() {}, warnRepeat() {} },
    win,
    frame: () => tick(),
    wait,
  });
  const pickSize = hand.size.wire({ input, value, words: String, note: (t) => { notes.size = t; }, shown: (v) => { shown.size = v; } });
  const pickSpot = hand.spot.wire({ box, x, y, says, note: (t) => { notes.spot = t; }, shown: (v) => { shown.spot = v; } });
  return {
    hand, meter, calls, notes, shown, input, value, x, y, box, says, win, push, tell: (s) => tell(s), pickSize, pickSpot,
    sent: (cmd) => calls.filter(([c]) => c === cmd).map(([, a]) => a),
    show(v) {
      shows = v;
      hand.look();
    },
    drag(el, v) {
      el.value = String(v);
      el.fire("input");
    },
  };
}

test("while a slider is held the hand wins, and let go it shows what the app told", async () => {
  const s = setup();
  s.push();
  assert.deepEqual([s.x.value, s.y.value, s.input.value], ["50", "50", "0"]);
  s.x.fire("pointerdown");
  s.push({ x: 0.1, y: 0.2 }); // someone else moved it
  assert.deepEqual([s.x.value, s.y.value], ["50", "20"], "only the one held stands still");
  s.drag(s.x, 80);
  await tick(20);
  s.push({ x: 0.3 });
  assert.equal(s.x.value, "80", "still held, though its ask was answered");
  s.win.fire("pointerup");
  assert.equal(s.x.value, "30", "let go");
  s.push({ x: 0.4 });
  assert.equal(s.x.value, "40", "and it follows again");
  s.x.fire("pointerdown");
  s.drag(s.x, 90);
  s.win.fire("pointerup");
  s.push({ x: 0.41 }); // told before the last ask was answered
  assert.equal(s.x.value, "90", "let go, it waits for its answer");
  await tick(20);
  assert.deepEqual([s.x.value, s.meter.x], ["90", 0.9]);
});

test("a slider is let go when the window loses the pointer, and the app is asked afresh when it comes back", async () => {
  const s = setup();
  s.push();
  s.x.fire("pointerdown");
  s.win.fire("blur");
  s.push({ x: 0.2 });
  assert.equal(s.x.value, "20", "no button came up here, and it follows all the same");
  s.meter.x = 0.6; // its screen changed while the window was behind: nothing was told
  s.win.fire("focus");
  await tick(20);
  assert.deepEqual([s.x.value, s.sent("meter_spot").length], ["60", 1]);
});

test("a meter shown for the first time is waited for", async () => {
  const s = setup({ on: false, wait: 60_000 }); // on a busy machine the ticks below outlast a short wait
  s.show(true);
  let there = false;
  const waits = s.hand.size.idle().then(() => { there = true; });
  await tick(10);
  assert.equal(there, false);
  s.push({ level: 4 });
  await waits;
  assert.equal(s.hand.size.view().value, 4);
  await setup().hand.size.idle(); // one that is only slow to start holds up nothing
});

test("an older word that comes late changes nothing", () => {
  const s = setup();
  s.push();
  s.tell({ ...s.meter, n: 9, x: 0.7 });
  s.tell({ ...s.meter, n: 8, x: 0.2 });
  s.tell("ok");
  s.tell(null);
  assert.equal(s.x.value, "70");
});

test("both sliders' asks go in one call, and an axis not touched is not sent", async () => {
  const s = setup();
  s.push();
  s.drag(s.x, 25);
  s.drag(s.y, 75);
  await tick(20);
  s.drag(s.y, 100);
  await tick(20);
  assert.deepEqual(s.sent("move_meter"), [{ x: 0.25, y: 0.75, on: null }, { x: null, y: 1, on: null }]);
  assert.deepEqual([s.y.attrs["aria-valuetext"], s.says.text], ["At the bottom edge", ["25% across, 375 px", "100% down, 1000 px"]]);
});

test("a size goes to the meter with its layout, and one for a layout since left is dropped", async () => {
  const s = setup();
  s.push();
  s.input.fire("pointerdown");
  s.drag(s.input, 4);
  await tick(20);
  assert.deepEqual([s.sent("set_meter_level"), s.input.value, s.value.textContent], [[{ level: 4, layout: "full" }], "4", "4"]);
  s.drag(s.input, 6);
  s.push({ layout: "compact", level: -1 });
  await tick(20);
  assert.equal(s.sent("set_meter_level").length, 1, "never sent to the other layout");
  assert.equal(s.input.value, "-1", "whose own size shows");
});

test("a refusal, or a meter that never answers, says so and puts the slider back", async () => {
  const s = setup({ refuse: "the meter has no window." });
  s.push();
  s.drag(s.x, 90);
  s.drag(s.input, 5);
  await tick(20);
  assert.deepEqual([s.x.value, s.input.value], ["50", "0"]);
  assert.deepEqual(s.notes, { spot: "Not moved: the meter has no window.", size: "Not changed: the meter has no window." });
  const quiet = setup({ deaf: true });
  quiet.push();
  quiet.drag(quiet.input, 5);
  await tick(80);
  assert.deepEqual([quiet.input.value, quiet.notes.size], ["0", "Not changed: the meter did not answer."]);
});

test("hidden, or not told of yet, the rows are off and say why; shown again they work", async () => {
  const s = setup();
  assert.deepEqual([s.hand.size.view().disabled, s.hand.size.view().note], [true, "The meter is still starting."]);
  s.push();
  assert.deepEqual([s.hand.size.view(), s.hand.spot.view()], [{ value: 0, disabled: false, note: "" }, { value: "0.5,0.5,-1920,0", disabled: false, note: "" }]);
  s.x.fire("pointerdown");
  s.drag(s.x, 90);
  s.show(false);
  await tick(20);
  assert.deepEqual(s.sent("move_meter"), [], "a place still waiting is not sent to a hidden meter");
  assert.deepEqual([s.x.disabled, s.x.value, s.hand.spot.view().disabled], [true, "50", true]);
  assert.match(s.hand.spot.view().note, /hidden/);
  s.show(true);
  assert.deepEqual([s.x.disabled, s.hand.spot.view().note], [false, ""]);
});

test("a meter as wide as its screen moves only up and down", () => {
  const s = setup();
  s.push({ size: [1920, 80], x: null });
  assert.deepEqual([s.x.disabled, s.y.disabled], [true, false]);
  assert.match(s.hand.spot.view().note, /only up and down/);
  s.x.fire("keydown", { key: "ArrowRight" });
  assert.deepEqual(s.calls, []);
});

test("a slider goes past both ends, and dragged close to an edge rests on it", async () => {
  const s = setup();
  s.push();
  const to = [];
  for (const v of [-10, -9.99, -2.1, -2, -0.3, 1.9, 2.1, 97.9, 98.2, 101.5, 102.1, 110]) {
    s.drag(s.x, v);
    await s.hand.spot.idle(); // until the move is answered
    to.push(Math.round(s.meter.x * 1e4) / 100 + 0);
  }
  assert.deepEqual(to, [-10, -9.99, -2.1, 0, 0, 0, 2.1, 97.9, 100, 100, 102.1, 110]);
  assert.equal(s.x.attrs["aria-valuetext"], "105 pixels past the right edge");
  assert.equal(s.says.text[0], "110% across, 105 px off the right");
  // An arrow key does not rest: the pixel beside the edge can be reached.
  s.push({ x: 0 });
  s.x.fire("keydown", { key: "ArrowLeft" });
  await s.hand.spot.idle();
  assert.equal(s.says.text[0], "-1% across, 1 px off the left");
});

test("the drawing hangs as much of the meter off as the screen does", () => {
  const s = setup();
  const of = (x, y) => {
    s.push({ x, y });
    return ["--x", "--y"].map((k) => parseFloat(s.box.style[k]));
  };
  // 1920 by 1080 in 240 by 135: an eighth. The meter is 420 by 80.
  assert.deepEqual(["--w", "--h", "--past-x", "--past-y"].map((k) => (of(0, 0), s.box.style[k])), ["52.5px", "10px", "18.8px", "11.7px"]);
  assert.deepEqual(of(0, 1), [0, 125]);
  assert.deepEqual(of(0.5, 0.5), [93.8, 62.5]);
  assert.deepEqual(of(-0.1, -0.1), [-13.1, -2.5]);
  assert.deepEqual(of(1.1, 1.05), [200.6, 126.3]);
});

test("an arrow key moves one pixel, with a modifier none", async () => {
  const s = setup();
  s.push();
  s.x.fire("keydown", { key: "ArrowRight" });
  s.y.fire("keydown", { key: "ArrowDown", ctrlKey: true });
  await tick(20);
  const [ask, ...more] = s.sent("move_meter");
  assert.deepEqual([Math.round(ask.x * 1500), ask.y, more], [751, null, []]);
});

test("a reset sends the meter home and an Undo brings back the very place", async () => {
  const s = setup();
  s.push({ x: 0.123456, y: null });
  const before = s.shown.spot;
  s.drag(s.x, 30); // still waiting as the reset is asked for: the reset is newer
  await s.pickSpot("home");
  assert.deepEqual([s.shown.spot, s.sent("reset_meter_spot").length, s.sent("move_meter").length], ["home", 1, 0]);
  await s.pickSpot(before);
  assert.deepEqual(s.sent("move_meter"), [{ x: 0.123456, y: null, on: [-1920, 0] }], "on the screen it was on");
  s.push({ x: -0.0123, y: 1.05 }); // past two edges
  const past = s.shown.spot;
  await s.pickSpot("home");
  await s.pickSpot(past);
  assert.deepEqual(s.sent("move_meter").at(-1), { x: -0.0123, y: 1.05, on: [-1920, 0] }, "past an edge too");
  s.push({ x: 1.1, y: 1.1, home: true });
  assert.equal(s.shown.spot, "home", "a home past an edge is home");
  s.push({ level: 7 });
  await s.pickSize(0);
  assert.deepEqual([s.shown.size, s.meter.level], [0, 0]);
});

test("a row waits until the meter wears the layout last chosen", async () => {
  const s = setup({ wait: 60_000 });
  s.push();
  await s.hand.size.idle();
  s.meter.layout = "compact"; // saved, and the gauge not switched yet
  let there = false;
  const waits = s.hand.size.idle().then(() => { there = true; });
  await tick(10);
  assert.equal(there, false);
  s.push({ layout: "compact" });
  await waits;
  assert.ok(there);
});

test("the phone wall gets none of it: only the app's page makes the hand", () => {
  const wall = readFileSync(new URL("./fleet/wall.js", import.meta.url), "utf8");
  assert.equal(wall.match(/handOnMeter\(\)/g).length, 1);
  assert.match(wall, /const meterRow = \(part\) => \(inTauri \? handOnMeter\(\)\[part\] : /);
});
