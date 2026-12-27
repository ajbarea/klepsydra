// The session view's line between the figure and the words (#1171): viewsplit.js.
import { test } from "node:test";
import assert from "node:assert/strict";

const { El, page } = await import("../scripts/fixtures/dom.mjs");
page();
const { SPLIT, TEXT_MIN, createViewSplit, roomFor, splitKey } = await import("./fleet/viewsplit.js");

/** The view's size in a window of `w` by `h` px, as wall.css has it. */
const viewIn = (w, h) => ({ width: Math.min(1240, w - 48), height: Math.min(860, h - 48), windowWidth: w });

test("the first split is what the view had before it could slide", () => {
  assert.deepEqual(roomFor({ ...viewIn(1920, 1050), figure: true }), { min: 258, max: 840, first: 484 });
  assert.equal(roomFor({ ...viewIn(960, 1050), figure: true }).first, 384);
});

test("at every window size the words keep their width, and the picture a face's width and no more than its height", () => {
  let slid = 0;
  for (const figure of [true, false]) {
    for (let w = 761; w <= 2600; w += 13) {
      for (let h = 400; h <= 1400; h += 50) {
        const v = viewIn(w, h);
        const r = roomFor({ ...v, figure });
        const said = `${w}x${h} ${figure ? "figure" : "face"} ${JSON.stringify(r)}`;
        if (!r) continue;
        slid++;
        assert.ok(v.width - r.max >= TEXT_MIN, said);
        assert.ok(r.max <= v.height, `${said}: wider than high, a square scene would lose its foot`);
        assert.ok(r.min >= v.height * (figure ? 0.3 : 0.5) - 1, `${said}: a face would be cut`);
        assert.ok(r.min < r.first + 1 && r.first <= r.max && r.max - r.min >= 48, said);
      }
    }
  }
  assert.ok(slid > 1000);
});

test("a figure has room to slide in every window the two stand side by side in; a face that fills its picture needs a wider one", () => {
  for (const h of [700, 1000, 1400]) for (let w = 761; w < 2600; w++) assert.ok(roomFor({ ...viewIn(w, h), figure: true }), `${w}x${h}`);
  assert.equal(roomFor({ ...viewIn(800, 1000), figure: false }), null);
  assert.ok(roomFor({ ...viewIn(945, 1000), figure: false }), "half a screen has it");
});

test("the keys of a window splitter: arrows step, Page keys step further, Home and End reach the limits", () => {
  const room = { min: 258, max: 840, first: 484 };
  const after = (key) => splitKey(key, 484, room);
  assert.deepEqual(["ArrowRight", "ArrowLeft", "PageUp", "PageDown", "Home", "End"].map(after), [500, 468, 548, 420, 258, 840]);
  assert.deepEqual(["ArrowUp", "Enter", "Tab", "a"].map(after), [null, null, null, null]);
});

/** The view, open in a window of `width` by `height`, its storage holding `kept`. */
function view({ width = 1920, height = 1050, kept = {}, figure = true, bare = false } = {}) {
  const p = page({ width, kept });
  const [v, stands, told, text] = [new El("dialog"), new El("div"), new El("div"), new El("div")];
  stands.className = "stands";
  told.className = "told";
  text.className = "view-text";
  told.append(text);
  v.append(stands, told);
  told.before = (el) => (v.replaceChildren(stands, el, told));
  v.hasAttribute = (k) => k === "data-bare" && bare;
  v.style.removeProperty = (k) => v.props.delete(k);
  const size = () => viewIn(innerWidth, height);
  Object.defineProperties(v, { clientWidth: { get: () => size().width }, offsetHeight: { get: () => size().height } });
  const split = createViewSplit(v);
  const grip = v.querySelector(".grip");
  grip.setPointerCapture = () => {};
  const open = (f = figure) => (v.showModal(), split.show(f));
  open();
  const at = () => v.props.get("--figure-w");
  const drag = (from, to) => {
    grip.send("pointerdown", { button: 0, clientX: from, pointerId: 1 });
    if (to !== from) grip.send("pointermove", { pointerId: 1, clientX: to });
    grip.send("pointerup", { pointerId: 1, clientX: to });
  };
  return { ...p, v, text, split, grip, open, at, drag };
}

test("it opens at the first split, says it as a share of the view, and slides by drag and by key", () => {
  const h = view();
  const says = () => ["aria-valuemin", "aria-valuenow", "aria-valuemax"].map((k) => h.grip.getAttribute(k));
  assert.deepEqual([h.at(), says(), h.kept[SPLIT]], ["484px", ["21", "39", "68"], undefined]);
  h.drag(830, 930);
  assert.equal(h.at(), "584px", "by as much as the pointer went, wherever on the handle it was taken");
  assert.equal(h.grip.send("keydown", { key: "ArrowRight" }).defaultPrevented, true);
  assert.equal(h.at(), "600px");
  h.drag(900, 5000);
  assert.deepEqual([h.at(), says()[1]], ["840px", "68"]);
  h.drag(1100, -5000);
  assert.deepEqual([h.at(), says()[1]], ["258px", "21"]);
  h.drag(500, 500);
  assert.equal(h.at(), "258px", "a press alone moves nothing");
});

test("it is kept as a share, for every character and any window; one too small shows less of it and forgets nothing", () => {
  const h = view();
  h.drag(800, 1000);
  assert.equal(h.kept[SPLIT], String(684 / 1240));
  const later = view({ kept: h.kept });
  assert.equal(later.at(), "684px");
  later.resize(960);
  assert.equal(later.at(), "503px", "the same share of a smaller view");
  later.resize(800);
  assert.equal(later.at(), "352px", "held to the words' width");
  later.resize(1920);
  assert.equal(later.at(), "684px");
  const small = view({ kept: { [SPLIT]: "0.21" } });
  assert.equal(small.at(), "260px");
  small.open(false);
  assert.equal(small.at(), "430px", "a face that fills its picture stops sooner");
  small.open(true);
  assert.equal(small.at(), "260px");
});

test("pressed or dragged on against a limit, what is kept stays", () => {
  const h = view({ width: 945, kept: { [SPLIT]: "0.6" } });
  assert.equal(h.at(), "497px");
  h.grip.send("keydown", { key: "ArrowRight" });
  h.drag(540, 700);
  assert.equal(h.kept[SPLIT], "0.6");
  h.resize(1920);
  assert.equal(h.at(), "744px");
  h.grip.send("keydown", { key: "ArrowLeft" });
  assert.equal(h.kept[SPLIT], String(728 / 1240));
});

test("a window that shrinks during a drag, to a limit where the picture first stood, keeps what is let go", () => {
  const h = view({ kept: { [SPLIT]: String(600 / 1240) } });
  let frame = null;
  globalThis.requestAnimationFrame = (fn) => ((frame = fn), 1);
  h.grip.send("pointerdown", { button: 0, clientX: 900, pointerId: 1 });
  h.grip.send("pointermove", { pointerId: 1, clientX: 1100 });
  frame();
  h.resize(1048);
  assert.equal(h.at(), "600px");
  h.grip.send("pointerup", { pointerId: 1, clientX: 1100 });
  assert.deepEqual([h.at(), h.kept[SPLIT]], ["600px", "0.6"], "it does not jump as it is let go");
});

test("a stored value that is no share is no split", () => {
  for (const bad of ["junk", "", "0", "1", "-0.4", "684", "NaN", "Infinity"]) assert.equal(view({ kept: { [SPLIT]: bad } }).at(), "484px", bad);
});

test("a double click puts the first split back, for good", () => {
  const h = view({ kept: { [SPLIT]: "0.6" } });
  globalThis.localStorage.removeItem = (k) => delete h.kept[k];
  h.grip.send("dblclick");
  assert.deepEqual([h.at(), SPLIT in h.kept], ["484px", false]);
  h.resize(960);
  assert.equal(h.at(), "384px", "the first split of that window, not a share of the last");
});

test("a repaint and a new size during a drag leave it in hand; Escape, and the view closing, put it back", () => {
  const h = view();
  let frame = null;
  globalThis.requestAnimationFrame = (fn) => ((frame = fn), 1);
  h.grip.send("pointerdown", { button: 0, clientX: 800, pointerId: 1 });
  h.grip.send("pointermove", { pointerId: 1, clientX: 850 });
  frame();
  h.split.show(true);
  assert.deepEqual([h.at(), h.kept[SPLIT]], ["534px", undefined], "shown, and not yet anyone's to keep");
  assert.equal(h.key({ key: "Escape" }).defaultPrevented, true);
  assert.equal(h.at(), "484px");
  h.grip.send("pointerdown", { button: 0, clientX: 800, pointerId: 1 });
  h.grip.send("pointermove", { pointerId: 1, clientX: 850 });
  h.resize(700);
  assert.equal(h.key({ key: "Escape" }).defaultPrevented, false, "a handle that goes is let go of");
  h.resize(1920);
  assert.equal(h.at(), "484px");
  h.grip.send("pointerdown", { button: 0, clientX: 800, pointerId: 1 });
  h.grip.send("pointermove", { pointerId: 1, clientX: 850 });
  h.v.close();
  h.v.send("close");
  h.grip.send("pointerup", { pointerId: 1, clientX: 900 });
  h.open();
  assert.deepEqual([h.at(), h.kept[SPLIT]], ["484px", undefined]);
});

test("no handle where the two are stacked, where there is no picture, or where neither could give way", () => {
  assert.equal(view().grip.hidden, false);
  assert.equal(view({ width: 760 }).grip.hidden, true, "stacked");
  assert.equal(view({ bare: true }).grip.hidden, true, "no picture");
  const tight = view({ width: 800, figure: false });
  assert.deepEqual([tight.grip.hidden, tight.at()], [true, undefined], "the style sheet's own split");
  const h = view();
  h.grip.focus();
  h.resize(700);
  assert.equal(document.activeElement, h.text, "a handle that goes gives its focus to the words");
});
