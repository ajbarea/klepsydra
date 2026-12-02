import { test, mock } from "node:test";
import assert from "node:assert/strict";
import { MAX_TOASTS, NOTE_MS, announcer, createToast, press, say, setOff } from "./fleet/dom.js";

// A button and a note: just the attributes, dataset and text the helpers touch.
const button = () => ({
  dataset: {},
  attrs: {},
  setAttribute(k, v) { this.attrs[k] = String(v); },
  getAttribute(k) { return this.attrs[k] ?? null; },
  removeAttribute(k) { delete this.attrs[k]; },
});
const off = (b) => b.getAttribute("aria-disabled") === "true";
const settle = () => new Promise((r) => setImmediate(r));

test("a button is off while its call runs, and on again after a success", async () => {
  const b = button();
  const note = { textContent: "" };
  setOff(b, false);
  let finish;
  const done = press(b, note, () => new Promise((r) => { finish = r; }));
  assert.ok(off(b), "off while the call runs");
  setOff(b, false); // a snapshot repaints the reused card mid-call
  assert.ok(off(b), "a repaint does not turn it on mid-call");
  finish();
  await done;
  assert.ok(!off(b), "on again once the call succeeds");
  assert.ok(!("disabled" in b), "never the disabled property, so focus stays");
});

test("a button the card says is unavailable stays off after its call", async () => {
  const b = button();
  setOff(b, false);
  const done = press(b, { textContent: "" }, async () => "ok");
  setOff(b, true);
  await done;
  assert.ok(off(b));
  setOff(b, false);
  assert.ok(!off(b));
});

test("an off button ignores a press", async () => {
  const b = button();
  setOff(b, true);
  let calls = 0;
  await press(b, { textContent: "" }, async () => calls++);
  assert.equal(calls, 0);
});

test("a result or error shows for eight seconds, and a newer one restarts the clock", async () => {
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    const b = button();
    const note = { textContent: "" };
    setOff(b, false);
    await press(b, note, async () => { throw new Error("no tmux window"); });
    await settle();
    assert.equal(note.textContent, "Error: no tmux window");
    assert.ok(!off(b), "on again after an error");
    mock.timers.tick(NOTE_MS - 1);
    say(note, "Opened Hephaestus");
    mock.timers.tick(NOTE_MS - 1);
    assert.equal(note.textContent, "Opened Hephaestus", "the first timer no longer clears it");
    mock.timers.tick(1);
    assert.equal(note.textContent, "");
    say(note, "Starting…", 0);
    mock.timers.tick(NOTE_MS * 2);
    assert.equal(note.textContent, "Starting…", "a pending note stays until its result");
  } finally {
    mock.timers.reset();
  }
});

test("a pending note shows during the call, then its result", async () => {
  const b = button();
  const note = { textContent: "" };
  setOff(b, false);
  let seen;
  await press(b, note, async () => { seen = note.textContent; return "Started"; }, "Starting…");
  assert.equal(seen, "Starting…");
  assert.equal(note.textContent, "Started");
});

test("a different announcement soon after a repeated one is the one left", () => {
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    const live = { textContent: "" };
    const announce = announcer(live);
    announce("Ada speaking");
    announce("Ada speaking"); // repeated: cleared, then set again
    mock.timers.tick(50);
    announce("Bo needs you");
    mock.timers.tick(500);
    assert.equal(live.textContent, "Bo needs you");
    announce("Bo needs you");
    assert.equal(live.textContent, "", "a repeat clears first");
    mock.timers.tick(100);
    assert.equal(live.textContent, "Bo needs you", "then says it again");
  } finally {
    mock.timers.reset();
  }
});

test("a note's full text is its title, so a cut-off note can still be read", () => {
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    const note = { textContent: "", title: "" };
    const long = "Error: no tmux window named Hephaestus in the fleet session, so nothing was selected";
    say(note, long);
    assert.equal(note.title, long);
    mock.timers.tick(NOTE_MS);
    assert.deepEqual([note.textContent, note.title], ["", ""], "cleared together");
  } finally {
    mock.timers.reset();
  }
});

function toastDoc() {
  const listeners = new Map();
  const makeEl = (tag) => {
    const elListeners = new Map();
    const classes = new Set();
    const el = {
      tagName: tag.toUpperCase(),
      children: [],
      attrs: {},
      textContent: "",
      parent: null,
      classList: {
        add: (...cs) => cs.forEach((c) => classes.add(c)),
        contains: (c) => classes.has(c),
      },
      set className(v) { classes.clear(); for (const c of String(v).split(/\s+/).filter(Boolean)) classes.add(c); },
      get className() { return [...classes].join(" "); },
      setAttribute(k, v) { this.attrs[k] = String(v); },
      getAttribute(k) { return this.attrs[k] ?? null; },
      append(...nodes) { for (const n of nodes) { n.parent = this; this.children.push(n); } },
      prepend(...nodes) { for (const n of [...nodes].reverse()) { n.parent = this; this.children.unshift(n); } },
      remove() { if (!this.parent) return; const i = this.parent.children.indexOf(this); if (i !== -1) this.parent.children.splice(i, 1); this.parent = null; },
      contains(other) { return other === this || this.children.some((c) => c.contains(other)); },
      addEventListener(type, fn) { if (!elListeners.has(type)) elListeners.set(type, []); elListeners.get(type).push(fn); },
      fire(type, ev = {}) { for (const fn of elListeners.get(type) ?? []) fn(ev); },
    };
    return el;
  };
  const doc = {
    activeElement: null,
    createElement: (tag) => makeEl(tag),
    querySelector: () => null,
    addEventListener(type, fn) { if (!listeners.has(type)) listeners.set(type, []); listeners.get(type).push(fn); },
    fire(type, ev = {}) { for (const fn of listeners.get(type) ?? []) fn({ defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }, ...ev }); },
  };
  const root = makeEl("div");
  return { doc, root };
}

test("createToast stacks newest on top up to MAX_TOASTS, marks errors as alert, pauses on hover, and dismisses via close or Escape", () => {
  mock.timers.enable({ apis: ["setTimeout", "Date"] });
  try {
    const { doc, root } = toastDoc();
    const toast = createToast(root, doc);
    toast.show("First");
    toast.show("Second", { error: true });
    toast.show("Third");
    assert.equal(root.children.length, MAX_TOASTS);
    assert.deepEqual(root.children.map((c) => c.children[0].textContent), ["Third", "Second", "First"]);
    assert.equal(root.children[1].getAttribute("role"), "alert");
    assert.equal(root.children[0].getAttribute("role"), null);

    // 4th drops the oldest ("First")
    toast.show("Fourth");
    assert.equal(root.children.length, MAX_TOASTS);
    assert.deepEqual(root.children.map((c) => c.children[0].textContent), ["Fourth", "Third", "Second"]);

    // Hover pauses timers
    root.fire("pointerenter");
    mock.timers.tick(10000);
    assert.equal(toast.count(), MAX_TOASTS);
    root.fire("pointerleave");
    mock.timers.tick(4000);
    assert.equal(toast.count(), 0);
    mock.timers.tick(250);
    assert.equal(root.children.length, 0);

    // Close button and Escape dismiss
    const a = toast.show("One");
    const b = toast.show("Two");
    assert.equal(toast.count(), 2);
    a.el.children.at(-1).fire("click"); // close button on "One"
    assert.equal(toast.count(), 1);
    doc.fire("keydown", { key: "Escape" });
    assert.equal(toast.count(), 0);
    assert.ok(b);
  } finally {
    mock.timers.reset();
  }
});

test("toast.sink replaces a pending message from press() and marks rejected errors as alert", async () => {
  const { doc, root } = toastDoc();
  const toast = createToast(root, doc);
  const sink = toast.sink("test");
  const b = button();
  await press(b, sink, async () => {
    assert.equal(root.children[0].children[0].textContent, "Working…");
    return "Done";
  }, "Working…");
  assert.equal(toast.count(), 1);
  assert.equal(root.children[0].children[0].textContent, "Done");

  await press(b, sink, async () => { throw new Error("boom"); });
  assert.equal(toast.count(), 2);
  assert.equal(root.children[0].getAttribute("role"), "alert");
  assert.equal(root.children[0].children[0].textContent, "Error: boom");
});
