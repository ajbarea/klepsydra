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

test("a note clears itself, and has no browser tooltip: tips.js says one that is cut (#1127)", () => {
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    const note = { textContent: "" };
    const long = "Error: no tmux window named Hephaestus in the fleet session, so nothing was selected";
    say(note, long);
    assert.deepEqual({ ...note }, { textContent: long });
    mock.timers.tick(NOTE_MS);
    assert.equal(note.textContent, "");
  } finally {
    mock.timers.reset();
  }
});

function toastDoc() {
  const listeners = new Map();
  const makeEl = (tag) => {
    const elListeners = new Map();
    const focus = () => { doc.activeElement = el; };
    const classes = new Set();
    const el = {
      tagName: tag.toUpperCase(),
      children: [],
      attrs: {},
      textContent: "",
      parent: null,
      focus,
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
    toast.show("First", { key: "a" });
    toast.show("Second", { key: "b", error: true });
    toast.show("Third", { key: "c" });
    assert.equal(root.children.length, MAX_TOASTS);
    assert.deepEqual(root.children.map((c) => c.children[0].textContent), ["Third", "Second", "First"]);
    assert.equal(root.children[1].getAttribute("role"), "alert");
    assert.equal(root.children[0].getAttribute("role"), null);

    // 4th drops the oldest ("First")
    toast.show("Fourth", { key: "d" });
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
    const a = toast.show("One", { key: "a" });
    const b = toast.show("Two", { key: "b" });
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
  assert.equal(toast.count(), 1, "in the older one's place");
  assert.equal(root.children[0].getAttribute("role"), "alert");
  assert.equal(root.children[0].children[0].textContent, "Error: boom");

  await press(b, sink, async () => null);
  assert.equal(root.children.length, 0, "a call that worked and has nothing to say takes the old failure away");
});

test("#1177: one source shows one message, its newest; another source's stays", () => {
  mock.timers.enable({ apis: ["setTimeout", "Date"] });
  try {
    const { doc, root } = toastDoc();
    const toast = createToast(root, doc);
    const shown = () => root.children.map((c) => c.children[0].textContent);
    const split = toast.sink("split");
    for (const said of ["on", "off", "on again"]) split.say(said);
    assert.deepEqual(shown(), ["on again"], "never three from one button");
    toast.show("Done: tea", { key: "done", action: "Undo" });
    toast.show("Copied the link.");
    toast.show("This item has no link to copy.");
    assert.deepEqual(shown(), ["This item has no link to copy.", "Done: tea", "on again"], "no name given is one source too, and an Undo is no other message's to take");
    let over = 0;
    toast.show("Done: rice", { key: "done", onExpire: () => over++ });
    toast.show("Done: salt", { key: "done" });
    assert.equal(over, 1, "the older one's end is told");
    split.say("");
    assert.deepEqual(shown(), ["Done: salt", "This item has no link to copy."]);
  } finally {
    mock.timers.reset();
  }
});

test("#1177: a full stack drops a session's news first, then the oldest that is no offer to undo", () => {
  const { doc, root } = toastDoc();
  const toast = createToast(root, doc);
  const said = () => root.children.map((c) => c.children[0].textContent);
  let expired = 0;
  toast.show("Done", { key: "done", action: "Undo", ms: 0, onExpire: () => { expired += 1; } });
  for (const n of [1, 2, 3, 4]) toast.show(`${n} finished`, { key: n, action: "Show card", jump: String(n), ms: 0 });
  assert.deepEqual(said(), ["4 finished", "3 finished", "Done"]);
  toast.show("Failed", { key: "f", ms: 0 });
  toast.show("Reset", { key: "r", action: "Undo", ms: 0 });
  assert.deepEqual(said(), ["Reset", "Failed", "Done"]);
  toast.show("Sent", { key: "s", ms: 0 });
  assert.deepEqual([said(), expired], [["Sent", "Reset", "Done"], 0]);
  toast.show("Cleared", { key: "c", action: "Undo", ms: 0 });
  toast.show("Moved", { key: "m", action: "Undo", ms: 0 });
  assert.deepEqual([said(), expired], [["Moved", "Cleared", "Reset"], 1], "offers alone: the oldest goes");
});

test("#1177: a failure never goes while a finish stands", () => {
  const { doc, root } = toastDoc();
  const toast = createToast(root, doc);
  const said = () => root.children.map((c) => c.children[0].textContent);
  const finish = (n) => toast.show(`${n} finished`, { key: `session:${n}`, action: "Show card", jump: n, ms: 0 });
  toast.show("Done", { key: "done", action: "Undo", ms: 0 });
  toast.show("Not done", { key: "write", ms: 0 });
  finish("A");
  finish("B");
  assert.deepEqual(said(), ["B finished", "Not done", "Done"]);
  toast.show("Not opened", { key: "open", ms: 0 });
  assert.deepEqual(said(), ["Not opened", "Not done", "Done"]);
  assert.equal(finish("C"), null, "no room but a failure's or an Undo's");
  assert.deepEqual(said(), ["Not opened", "Not done", "Done"]);
});

test("#1177: a message that takes the place of one in use keeps the focus and waits as it did", () => {
  mock.timers.enable({ apis: ["setTimeout", "Date"] });
  try {
    const { doc, root } = toastDoc();
    const toast = createToast(root, doc);
    doc.activeElement = toast.show("One", { key: "a" }).el.children.at(-1);
    const two = toast.show("Two", { key: "a" });
    assert.equal(doc.activeElement, two.el.children.at(-1), "on the new one's Dismiss, not lost to the page");
    mock.timers.tick(60_000);
    assert.equal(toast.count(), 1);
    toast.show("Elsewhere", { key: "b" });
    assert.equal(doc.activeElement, two.el.children.at(-1), "another source's message takes no focus");
  } finally {
    mock.timers.reset();
  }
});
