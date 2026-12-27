// The session view's line between the figure and the words (#1171): viewsplit.js.
import { test } from "node:test";
import assert from "node:assert/strict";

const { El, page } = await import("../scripts/fixtures/dom.mjs");
page();
const { SPLIT, TEXT_MIN, WORDS, aloneAt, createViewSplit, roomFor, splitKey } = await import("./fleet/viewsplit.js");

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
function view({ width = 1920, height = 1050, kept = {}, figure = true, bare = false, asks = false } = {}) {
  const p = page({ width, kept });
  const [v, stands, told, text] = [new El("dialog"), new El("div"), new El("div"), new El("div")];
  stands.className = "stands";
  told.className = "told";
  text.className = "view-text";
  told.append(text);
  v.append(stands, told);
  told.before = (...els) => (v.replaceChildren(stands, ...els, told));
  v.hasAttribute = (k) => k === "data-bare" && bare;
  text.checkVisibility = () => asks || v.getAttribute("data-only") !== "figure"; // wall.css keeps a question that waits
  let fades = 0;
  stands.animate = told.animate = () => fades++;
  globalThis.localStorage.removeItem = (k) => delete p.kept[k];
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
  const [back, hint] = [".view-back", ".view-hint"].map((q) => v.querySelector(q));
  const only = () => v.getAttribute("data-only");
  return { ...p, v, text, split, grip, open, at, drag, back, hint, only, fades: () => fades };
}

test("it opens at the first split, says it as a share of the view, and slides by drag and by key", () => {
  const h = view();
  const says = () => ["aria-valuemin", "aria-valuenow", "aria-valuemax"].map((k) => h.grip.getAttribute(k));
  assert.deepEqual([h.at(), says(), h.kept[SPLIT]], ["484px", ["21", "39", "68"], undefined]);
  h.drag(830, 930);
  assert.equal(h.at(), "584px", "by as much as the pointer went, wherever on the handle it was taken");
  assert.equal(h.grip.send("keydown", { key: "ArrowRight" }).defaultPrevented, true);
  assert.equal(h.at(), "600px");
  h.drag(900, 1200);
  assert.deepEqual([h.at(), says()[1]], ["840px", "68"], "a little past the limit it stops there");
  h.drag(1100, 400);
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
  for (const key of ["Enter", "End"]) h.grip.send("keydown", { key });
  assert.deepEqual([h.only(), h.kept[SPLIT]], [null, "0.6"], "back from the words alone too");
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

test("past halfway from a limit to the edge one side stands alone; anywhere nearer the line stays between its limits", () => {
  const room = { min: 258, max: 840 };
  assert.deepEqual([-50, 0, 128, 129, 258, 500, 840, 1040, 1041, 5000].map((px) => aloneAt(px, room, 1240)), ["words", "words", "words", null, null, null, null, null, "figure", "figure"]);
});

/** Hold the handle from `from` at each of `xs` in turn; the hint and the side that would go, at each. */
function hold(h, from, xs) {
  let frame = null;
  globalThis.requestAnimationFrame = (fn) => ((frame = fn), 1);
  h.grip.send("pointerdown", { button: 0, clientX: from, pointerId: 1 });
  h.move = (x) => {
    h.grip.send("pointermove", { pointerId: 1, clientX: x });
    frame();
    return [h.at(), h.only(), h.hint.hidden ? null : h.hint.textContent, h.v.getAttribute("data-going")];
  };
  return xs.map(h.move);
}

test("past a limit a drag says what letting go does, and does it only then", () => {
  const h = view();
  assert.deepEqual(hold(h, 500, [400, 200, 100, 200, 400]), [
    ["384px", null, null, null],
    ["258px", null, "Further left for words only", null],
    ["258px", null, "Let go for words only", "words"],
    ["258px", null, "Further left for words only", null],
    ["384px", null, null, null],
  ]);
  assert.deepEqual(h.move(412.4), ["396px", null, null, null], "a pointer between two pixels, as on a scaled screen, is past nothing");
  h.grip.send("pointermove", { pointerId: 1, clientX: 100 });
  h.grip.send("pointerup", { pointerId: 1, clientX: 100 });
  assert.deepEqual([h.only(), h.hint.hidden, h.v.getAttribute("data-going"), h.back.hidden, h.back.textContent], ["words", true, null, false, "Show character"]);
  assert.deepEqual(["aria-valuemin", "aria-valuenow", "aria-valuetext"].map((k) => h.grip.getAttribute(k)), ["0", "0", "Words only"]);
  const f = view();
  assert.deepEqual(hold(f, 500, [900, 1200]).map((x) => x.slice(1)), [[null, "Further right for the character only", null], [null, "Let go for the character only", "figure"]]);
  assert.equal(f.key({ key: "Escape" }).defaultPrevented, true);
  assert.deepEqual([f.at(), f.only(), f.hint.hidden, f.v.getAttribute("data-going")], ["484px", null, true, null], "Escape leaves nothing of it");
  f.drag(500, 5000);
  assert.deepEqual([f.only(), f.back.textContent, f.grip.getAttribute("aria-valuemax"), f.grip.getAttribute("aria-valuenow"), f.grip.getAttribute("aria-valuetext")], ["figure", "Show words", "100", "100", "Character only"]);
});

test("words only is there the next time; the character only goes with the view that showed it", () => {
  const h = view({ kept: { [SPLIT]: "0.5" } });
  h.drag(620, 0);
  assert.deepEqual([h.only(), h.kept[WORDS], h.kept[SPLIT]], ["words", "1", "0.5"]);
  h.v.close();
  h.v.send("close");
  h.open();
  assert.equal(h.only(), "words");
  const next = view({ kept: h.kept });
  assert.equal(next.only(), "words");
  next.grip.send("keydown", { key: "End" });
  next.grip.send("keydown", { key: "End" });
  assert.deepEqual([next.only(), WORDS in next.kept], ["figure", false]);
  next.v.close();
  next.v.send("close");
  next.open();
  assert.deepEqual([next.only(), next.at()], [null, "840px"]);
});

test("the button, Enter and a drag bring the other side back, the first two at the split it had", () => {
  for (const [side, x] of [["words", 0], ["figure", 1240]]) {
    const h = view({ kept: { [SPLIT]: "0.5" } });
    h.text.focus();
    h.drag(620, x);
    assert.equal(document.activeElement, side === "figure" ? h.back : h.text, "the focus is on something in sight");
    h.back.focus();
    h.back.send("click");
    assert.deepEqual([h.only(), h.at(), h.back.hidden, document.activeElement], [null, "620px", true, h.text], side);
    h.drag(620, x);
    h.grip.focus();
    assert.equal(h.grip.send("keydown", { key: "Enter" }).defaultPrevented, true);
    assert.deepEqual([h.only(), h.at(), document.activeElement], [null, "620px", h.grip], "the handle keeps the focus");
    h.drag(620, x);
    const inward = side === "words" ? 1 : -1;
    assert.deepEqual(hold(h, x, [x + inward * 40, x + inward * 460]).map((y) => y[1]), [side, null], "it stays until the pointer has left its end");
    h.grip.send("pointerup", { pointerId: 1, clientX: x + inward * 460 });
    assert.deepEqual([h.only(), h.at(), WORDS in h.kept], [null, side === "words" ? "460px" : "780px", false]);
    h.drag(620, x === 0 ? -400 : 1700);
    assert.equal(h.only(), side);
    h.drag(x, x + inward * 40);
    assert.equal(h.only(), side, "let go near its end, it stays there");
    h.grip.send("dblclick");
    assert.deepEqual([h.only(), h.at(), SPLIT in h.kept, WORDS in h.kept], [null, "484px", false, false], "a double click: the first split");
  }
});

test("a question that waits beside the character keeps the focus, at every repaint", () => {
  const h = view({ asks: true });
  h.text.focus();
  h.drag(500, 5000);
  assert.deepEqual([h.only(), document.activeElement], ["figure", h.text]);
  h.split.show(true);
  assert.equal(document.activeElement, h.text);
});

test("a view that closes on the character alone is ready to open on its words", () => {
  const h = view();
  h.drag(500, 5000);
  h.v.close();
  h.v.send("close");
  assert.equal(h.only(), null, "before it opens: showModal gives the focus to what is in sight then");
  h.open();
  h.drag(500, 5000);
  h.v.send("close"); // told of late: it is open again already
  assert.deepEqual([h.only(), h.back.hidden], [null, true]);
});

test("the words come back where they were read", () => {
  const h = view({ asks: true });
  h.text.scrollTop = 150;
  h.drag(500, 5000);
  h.text.scrollTop = 0; // all but the question is out of sight
  h.split.show(true);
  h.back.send("click");
  assert.equal(h.text.scrollTop, 150);
});

test("a key held down never goes past a limit, nor to and fro", () => {
  const h = view();
  const hold = (key) => [false, true, true, true].map((repeat) => (h.grip.send("keydown", { key, repeat }), h.only()));
  assert.deepEqual(hold("End"), [null, null, null, null]);
  assert.deepEqual(hold("End"), ["figure", "figure", "figure", "figure"]);
  assert.deepEqual(hold("Enter"), [null, null, null, null]);
  assert.deepEqual(hold("Enter"), ["words", "words", "words", "words"]);
});

test("by key: at a limit Home or End once more goes to the end, Enter hides the character, an arrow comes back", () => {
  const h = view();
  const press = (...keys) => (keys.forEach((key) => h.grip.send("keydown", { key })), [h.only(), h.at()]);
  assert.deepEqual(press("Home"), [null, "258px"]);
  assert.deepEqual(press("Home"), ["words", "258px"]);
  assert.deepEqual(press("Home", "ArrowLeft", "PageDown"), ["words", "258px"], "and no further");
  assert.deepEqual(press("ArrowRight"), [null, "274px"]);
  assert.deepEqual(press("End", "End"), ["figure", "840px"]);
  assert.deepEqual(press("End", "ArrowRight"), ["figure", "840px"]);
  assert.deepEqual(press("ArrowLeft"), [null, "824px"]);
  assert.deepEqual(press("Enter"), ["words", "824px"]);
  assert.deepEqual(press("Enter"), [null, "824px"]);
  assert.deepEqual(press("Home", "ArrowLeft", "PageDown"), [null, "258px"], "steps alone never hide a side");
});

test("where there is no handle neither side stands alone, and what was asked for waits", () => {
  const h = view({ kept: { [WORDS]: "1" } });
  assert.equal(h.only(), "words");
  h.back.focus();
  h.resize(700);
  assert.deepEqual([h.only(), h.back.hidden, document.activeElement], [null, true, h.text]);
  h.resize(1920);
  assert.equal(h.only(), "words");
  const bare = view({ kept: { [WORDS]: "1" }, bare: true });
  assert.deepEqual([bare.only(), bare.back.hidden], [null, true]);
});

test("a side that comes or goes fades in, and a slide does not", () => {
  const h = view();
  h.drag(500, 0);
  assert.equal(h.fades(), 2);
  h.drag(0, 500);
  assert.equal(h.fades(), 4);
  h.drag(500, 600);
  assert.equal(h.fades(), 4, "a slide has none");
});

test("a stored value that is no share is no split", () => {
  for (const bad of ["junk", "", "0", "1", "-0.4", "684", "NaN", "Infinity"]) assert.equal(view({ kept: { [SPLIT]: bad } }).at(), "484px", bad);
});

test("a double click puts the first split back, for good", () => {
  const h = view({ kept: { [SPLIT]: "0.6" } });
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
