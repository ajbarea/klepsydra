// The handle between two panes (#1171), used by the side drawers and the session view: grip.js.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { code } from "../scripts/ui-parts.mjs";

const { page } = await import("../scripts/fixtures/dom.mjs");
page();
const { createGrip } = await import("./fleet/grip.js");

/** A handle on a fresh page whose frames run when `frame()` is called; `did` holds what it asked of its owner. */
function grip(opts = {}) {
  const p = page();
  const did = [];
  let due = null;
  globalThis.requestAnimationFrame = (fn) => ((due = fn), 7);
  globalThis.cancelAnimationFrame = () => (due = null);
  const g = createGrip({
    label: "Picture width",
    controls: "pane",
    key: (key) => key === "ArrowLeft" && Boolean(did.push("left")),
    reset: () => did.push("reset"),
    grab: (from) => ({ move: (x) => did.push(["move", from, x]), land: (x) => did.push(["land", from, x, g.held]), undo: () => did.push(["undo", from, g.held]) }),
    ...opts,
  });
  g.el.setPointerCapture = () => {};
  return { ...p, g, did, frame: () => due?.() };
}

test("it is a window splitter with a name, its pane, a place in the Tab order and its value", () => {
  const { g } = grip({ className: "side-grip" });
  const attrs = () => Object.fromEntries(["role", "aria-orientation", "aria-label", "aria-controls", "tabindex", "aria-valuemin", "aria-valuemax", "aria-valuenow", "aria-valuetext"].map((k) => [k, g.el.getAttribute(k)]));
  g.set({ min: 20, max: 68, now: 39, text: "Full screen" });
  assert.deepEqual(attrs(), { role: "separator", "aria-orientation": "vertical", "aria-label": "Picture width", "aria-controls": "pane", tabindex: "0", "aria-valuemin": "20", "aria-valuemax": "68", "aria-valuenow": "39", "aria-valuetext": "Full screen" });
  g.set({ min: 20, max: 68, now: 40 });
  assert.deepEqual([attrs()["aria-valuenow"], attrs()["aria-valuetext"]], ["40", null], "words of its own only while it has some");
  assert.deepEqual([g.el.classList.contains("grip"), g.el.classList.contains("side-grip")], [true, true]);
});

test("a key its owner takes does nothing else; any other is the page's", () => {
  const { g, did } = grip();
  assert.equal(g.el.send("keydown", { key: "ArrowLeft" }).defaultPrevented, true);
  assert.equal(g.el.send("keydown", { key: "Tab" }).defaultPrevented, false);
  g.el.send("dblclick");
  assert.deepEqual(did, ["left", "reset"]);
});

test("a drag moves once a frame, to where the pointer is by then, and lands once", () => {
  const { g, did, frame } = grip();
  g.el.send("pointerdown", { button: 0, clientX: 100, pointerId: 1 });
  assert.equal(g.held, true);
  for (const clientX of [110, 120, 130]) g.el.send("pointermove", { pointerId: 1, clientX });
  assert.deepEqual(did, []);
  frame();
  assert.deepEqual(did, [["move", 100, 130]]);
  g.el.send("pointermove", { pointerId: 1, clientX: 140 });
  g.el.send("pointerup", { pointerId: 1, clientX: 140 });
  g.el.send("lostpointercapture", { pointerId: 1 });
  frame();
  assert.deepEqual(did.slice(1), [["land", 100, 140, false]], "what the release found on the way is not lost, and nothing follows it");
  assert.equal(g.held, false);
});

test("a press that does not move, a cancelled drag, one let go by its owner and Escape all put it back", () => {
  const ends = {
    "a press alone": ({ g }) => g.el.send("pointerup", { pointerId: 1, clientX: 100 }),
    cancelled: ({ g }) => (g.el.send("pointermove", { pointerId: 1, clientX: 150 }), g.el.send("pointercancel", { pointerId: 1 })),
    "its capture lost": ({ g }) => (g.el.send("pointermove", { pointerId: 1, clientX: 150 }), g.el.send("lostpointercapture", { pointerId: 1 })),
    "let go": ({ g }) => (g.el.send("pointermove", { pointerId: 1, clientX: 150 }), g.letGo()),
    Escape: ({ g, key }) => {
      g.el.send("pointermove", { pointerId: 1, clientX: 150 });
      const e = key({ key: "Escape" });
      assert.deepEqual([e.defaultPrevented, e.cancelBubble], [true, true], "and Escape does nothing else");
    },
  };
  for (const [how, end] of Object.entries(ends)) {
    const h = grip();
    h.g.el.send("pointerdown", { button: 0, clientX: 100, pointerId: 1 });
    end(h);
    h.g.el.send("pointerup", { pointerId: 1, clientX: 150 });
    h.frame();
    assert.deepEqual([h.did, h.g.held], [[["undo", 100, false]], false], how);
    assert.equal(h.key({ key: "Escape" }).defaultPrevented, false, `${how}: only during the drag`);
    h.g.letGo();
    assert.equal(h.did.length, 1, `${how}: nothing in hand to let go`);
  }
});

test("the main button drags it, and only the pointer that took it moves it, be it the first finger down or not", () => {
  const { g, did, frame } = grip();
  g.el.send("pointerdown", { button: 2, clientX: 100, pointerId: 1 });
  assert.equal(g.held, false);
  // A palm rests on the page: the finger that takes the handle is not the browser's primary one.
  g.el.send("pointerdown", { button: 0, clientX: 100, pointerId: 2, isPrimary: false });
  g.el.send("pointerdown", { button: 0, clientX: 300, pointerId: 3, isPrimary: false });
  for (const type of ["pointermove", "pointerup"]) g.el.send(type, { pointerId: 3, clientX: 320, isPrimary: false });
  // A mouse is the primary one of its own kind.
  g.el.send("pointermove", { pointerId: 9, clientX: 310, isPrimary: true });
  for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) g.el.send(type, { pointerId: 9, clientX: 310, isPrimary: true });
  frame();
  assert.deepEqual([did, g.held], [[], true]);
  g.el.send("pointermove", { pointerId: 2, clientX: 90, isPrimary: false });
  frame();
  g.el.send("pointerup", { pointerId: 2, clientX: 90, isPrimary: false });
  assert.deepEqual([did, g.held], [[["move", 100, 90], ["land", 100, 90, false]], false]);
});

test("the app has one handle: no other file makes a splitter or shows the pointer's resize arrow (a menu's <hr> only parts its lines)", () => {
  const at = new URL("./", import.meta.url);
  const wrong = readdirSync(at, { recursive: true })
    .map((f) => f.replaceAll("\\", "/"))
    .filter((f) => /\.(js|css|html)$/.test(f) && !f.endsWith(".test.js") && !f.startsWith("vendor/") && !/^fleet\/grip\.(js|css)$/.test(f))
    .filter((f) => /(?<!<hr )role["'`]?\s*[:,=]\s*["'`]separator|\b(col|ew)-resize\b/.test(code(readFileSync(new URL(f, at), "utf8"))));
  assert.deepEqual(wrong, []);
});
