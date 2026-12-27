// The app's tooltip (tips.js; #879, #1127) against a reference model, over random sequences of what a person and the
// page do: point at a button, at its tip or away, press, Tab, arrows and other keys, focus moved by a script, Escape,
// the window losing and regaining focus, a redraw, and time passing. Every step compares the tip that is drawn.
// How it looks, where it stands and what it does in a dialog: `tooltip*` in scripts/test_wall_browser.py.
import test, { mock } from "node:test";
import assert from "node:assert/strict";
import { setTip, wireTips, TIP_HOVER_MS, TIP_NEAR_MS } from "./fleet/tips.js";

/** An element as tips.js needs one. */
function element(name, tip = null) {
  const attrs = new Map();
  const classes = new Set();
  const el = {
    name, parentNode: null, isConnected: true, textContent: "", hidden: false, dataset: {},
    get tip() { return this.dataset.tip; },
    getAttribute: (k) => attrs.get(k) ?? null,
    setAttribute(k, v) {
      attrs.set(k, v);
      if (k === "data-tip") this.dataset.tip = v;
    },
    removeAttribute(k) {
      attrs.delete(k);
      if (k === "data-tip") delete this.dataset.tip;
    },
    classList: { add: (c) => classes.add(c), remove: (c) => classes.delete(c), toggle: (c, on) => (on ? classes.add(c) : classes.delete(c)), contains: (c) => classes.has(c) },
    checkVisibility() { return this.isConnected && !this.hidden; },
    closest(sel) { return sel === "[data-tip]" && this.dataset.tip ? this : null; },
    contains(other) { return other === this; },
    matches: () => false,
    getBoundingClientRect: () => ({ x: el.place ?? -1, y: 1, width: 0, height: 0 }),
    append() {},
    remove() { this.isConnected = false; this.parentNode = null; },
  };
  if (tip) el.setAttribute("data-tip", tip);
  return el;
}

/** The page: three buttons with tips between two without, a pointer, focus and a clock. */
function page() {
  const heard = { doc: {}, win: {} };
  const on = (at) => (type, fn, capture = false) => (heard[at][type] ??= []).push({ fn, capture: capture === true || capture?.capture === true });
  const off = (at) => (type, fn) => (heard[at][type] = heard[at][type].filter((l) => l.fn !== fn));
  const box = Object.assign(element("tip"), { isConnected: false, open: false, showPopover() { this.open = true; }, hidePopover() { this.open = false; } });
  const w = { pointer: null, focus: null, box, watching: false, heard };
  w.body = Object.assign(element("body"), { append: (el) => Object.assign(el, { parentNode: w.body, isConnected: true }) });
  const win = { addEventListener: on("win"), MutationObserver: class {
    constructor(fn) { w.redraw = () => w.watching && fn([]); }
    observe() { w.watching = true; }
    disconnect() { w.watching = false; }
  } };
  const doc = {
    defaultView: win, body: w.body, documentElement: element("html"),
    addEventListener: on("doc"), removeEventListener: off("doc"),
    createElement: (tag) => (tag === "div" ? box : element(tag)),
    elementFromPoint: (x, y) => (!y ? w.pointer : w.ring[x] === w.gone ? null : w.ring[x]), // the pointer's own place is 0, 0
  };
  w.tips = wireTips(doc, win);
  w.buttons = [element("agents", "Agents"), element("day", "Today"), element("ledger", "Ledger")];
  w.ring = [element("needs"), ...w.buttons, element("search")];
  w.ring.forEach((el, i) => (el.place = i));
  /** An event goes to the window's capturing listeners, then the page's: capturing first. Stopped, it goes no further. */
  w.fire = (type, ev = {}) => {
    const e = { clientX: 0, clientY: 0, defaultPrevented: false, stopped: false, preventDefault() { this.defaultPrevented = true; }, stopImmediatePropagation() { this.stopped = true; }, ...ev };
    for (const at of ["win", "doc"]) for (const l of [...(heard[at][type] ?? [])].sort((a, b) => b.capture - a.capture)) if (!e.stopped) l.fn(e);
    return e;
  };
  w.point = (to) => {
    if (w.pointer === to) return;
    w.pointer = to;
    w.fire("pointerout", { relatedTarget: to });
    if (!to) return;
    w.fire("pointerover", { target: to, pointerType: "mouse" });
    w.fire("pointermove", { target: to, pointerType: "mouse" });
  };
  /** The page moves and the pointer does not: it is on `to`, and the browser says so with no move. */
  w.slide = (to) => {
    w.pointer = to;
    w.fire("pointerover", { target: to, pointerType: "mouse" });
  };
  w.land = (to) => {
    if (to === w.focus) return;
    const was = w.focus;
    w.focus = to;
    if (was) w.fire("focusout", { target: was });
    if (to) w.fire("focusin", { target: to });
  };
  w.drawn = () => {
    const marked = w.ring.filter((b) => b.classList.contains("tip-on")).map((b) => b.name);
    assert.ok(marked.length <= 1, `one at a time: ${marked}`);
    assert.equal(box.open, marked.length === 1, "the box shows with it, and only then");
    assert.equal(box.isConnected, box.open, "and is no part of the page else");
    assert.equal(w.tips.shown?.name ?? null, marked[0] ?? null);
    return marked[0] ?? null;
  };
  return w;
}

/**
 * The rules, said once as what has happened rather than as handlers: a hover names what the pointer has rested on for
 * TIP_HOVER_MS, and once something is named, for TIP_NEAR_MS, which is also how long it stays after the pointer left;
 * on the tip itself the pointer holds it. Focus that Tab, an arrow, Home or End brought names its button until it
 * leaves. A press or an Escape hides both. Of the two the last to come shows; a hover that ends gives way to the focus.
 * What slides under a pointer that did not move is not pointed at.
 */
class Model {
  constructor() {
    Object.assign(this, { now: 0, on: null, turns: null, hover: null, kbd: null, mover: null });
  }
  rest(name) {
    if (name === this.on) return;
    this.on = name;
    this.turns = name === this.hover ? null : { at: this.now + (this.hover ? TIP_NEAR_MS : TIP_HOVER_MS), name };
  }
  pass(ms) {
    this.now += ms;
    if (this.turns && this.turns.at <= this.now) [this.hover, this.turns] = [this.turns.name, null];
  }
  hush() {
    this.hover = this.kbd = this.turns = null;
  }
  get shown() {
    return this.hover ?? this.kbd;
  }
}

function rng(seed) {
  let x = seed >>> 0 || 1;
  return () => {
    x ^= x << 13;
    x ^= x >>> 17;
    x ^= x << 5;
    return (x >>> 0) / 2 ** 32;
  };
}

const STEPS = ["point", "point", "away", "out", "slide", "nudge", "onTip", "press", "pressTip", "tab", "tab", "arrow", "tabTaken", "script", "esc", "escMod", "key", "cycle", "redraw", "gone", "tick", "near", "long", "long"];
const tipOf = (el) => (el?.tip ? el.name : null);

function step(w, m, what, pick) {
  const before = m.shown;
  const land = (to) => {
    if (to === w.focus) return;
    w.land(to);
    m.kbd = m.mover && tipOf(to) ? to.name : null;
    if (m.kbd) m.hover = m.turns = null;
  };
  if (what === "point" || what === "away" || what === "out") {
    const to = what === "point" ? pick(w.buttons) : what === "away" ? w.ring[0] : null;
    if (to !== w.pointer) {
      w.point(to);
      m.rest(tipOf(to));
    }
  } else if (what === "slide") {
    if (w.pointer === w.box) return;
    const to = pick(w.ring);
    w.slide(to);
    if (tipOf(to) !== m.on) m.rest(null);
  } else if (what === "nudge") {
    if (!w.pointer) return;
    if (w.pointer === w.box) return step(w, m, "onTip", pick);
    w.fire("pointermove", { target: w.pointer, pointerType: "mouse" });
    m.rest(tipOf(w.pointer));
  } else if (what === "onTip") {
    if (!w.box.open) return;
    if (w.pointer === w.box) w.fire("pointermove", { target: w.box, pointerType: "mouse" });
    else w.point(w.box);
    [m.on, m.hover, m.turns] = [m.shown, m.shown, null];
  } else if (what === "press") {
    w.fire("pointerdown", { target: w.pointer });
    m.mover = null;
    if (w.pointer !== w.box) {
      m.hush();
      land(w.pointer);
    }
  } else if (what === "pressTip") {
    if (w.pointer === w.box) step(w, m, "press", pick);
  } else if (what === "tab" || what === "arrow") {
    const key = what === "tab" ? "Tab" : pick(["ArrowRight", "Home"]);
    w.fire("keydown", { key });
    m.mover = key;
    land(w.ring[(w.ring.indexOf(w.focus) + 1) % w.ring.length]);
    w.fire("keyup", { key });
    if (what === "arrow") m.mover = null;
  } else if (what === "tabTaken") {
    w.fire("keydown", { key: "Tab" }); // another handler keeps the focus where it is
    m.mover = "Tab";
  } else if (what === "script") {
    land(pick(w.ring)); // a dialog that closes, a view that changes
  } else if (what === "esc" || what === "escMod") {
    const named = w.buttons.find((b) => b.name === m.shown)?.getAttribute("aria-keyshortcuts")?.split(" ").includes("Escape") ?? false;
    const e = w.fire("keydown", { key: "Escape", ctrlKey: what === "escMod" });
    m.mover = null;
    const hides = m.shown !== null && what === "esc";
    if (hides) m.hush();
    assert.deepEqual([e.defaultPrevented, e.stopped], [hides && !named, hides && !named], "Escape is spent on a tip that shows, unless that names it");
  } else if (what === "key") {
    const e = w.fire("keydown", { key: pick(["t", "a", "n", "Enter"]) });
    assert.ok(!e.defaultPrevented && !e.stopped, "any other key is the page's");
    w.fire("keyup", { key: "t" });
    m.mover = null;
  } else if (what === "cycle") {
    const f = w.focus; // the window loses the focus and gets it back, with no key between
    if (!f) return;
    w.land(null);
    m.kbd = null;
    land(f);
  } else if (what === "redraw" || what === "gone") {
    // A button is drawn anew where it was, or goes.
    const at = w.buttons.indexOf(pick(w.buttons));
    const old = w.buttons[at];
    const fresh = element(old.name, old.tip);
    if (old.getAttribute("aria-keyshortcuts")) fresh.setAttribute("aria-keyshortcuts", old.getAttribute("aria-keyshortcuts"));
    const watched = m.shown !== null;
    old.isConnected = false;
    old.classList.remove("tip-on"); // what the page no longer has shows nothing
    fresh.place = at + 1;
    w.gone = what === "gone" ? fresh : null; // until the page has looked: then another stands there
    [w.buttons[at], w.ring[at + 1]] = [fresh, fresh];
    if (w.focus === old) {
      w.focus = null; // Chromium says nothing where the element with the focus is taken out
      if (m.kbd === old.name) m.kbd = null;
    }
    const under = w.pointer === old;
    if (under) w.pointer = what === "redraw" ? fresh : w.ring[0];
    if (what === "gone") w.point(w.pointer);
    w.redraw();
    w.gone = null;
    if (!watched) {
      // Nothing showed, so nobody looked; the browser says where the pointer is after the next frame.
      if (under) {
        w.slide(w.pointer);
        m.rest(null);
      }
    } else if (under) {
      if (m.hover === old.name) {
        if (what === "gone") {
          m.hover = null;
          m.on = null;
          m.turns = null;
        }
      } else {
        w.slide(w.pointer);
        m.rest(null);
      }
    } else if (m.hover === old.name && !(what === "redraw" && w.pointer === w.box)) {
      // The pointer is on its way, or on the tip of a button that went.
      m.hover = null;
      const here = tipOf(w.pointer);
      if (m.on !== here) m.rest(here);
    }
  } else {
    const ms = { tick: 40, near: TIP_NEAR_MS, long: TIP_HOVER_MS }[what];
    mock.timers.tick(ms);
    m.pass(ms);
  }
  if (w.pointer === w.box && m.shown !== before) {
    w.point(w.ring[0]); // the tip hid or moved away under the pointer, which is on the page again
    m.rest(null);
  }
}

const timed = (fn) => () => {
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    fn();
  } finally {
    mock.timers.reset();
  }
};

test("a button is named exactly when the rules say, over random sequences", timed(() => {
  for (let seed = 1; seed <= 600; seed++) {
    const r = rng(seed);
    const pick = (xs) => xs[Math.floor(r() * xs.length)];
    const w = page();
    const keys = [null, "A", "Escape", "Escape T"][seed % 4];
    if (keys) w.buttons[0].setAttribute("aria-keyshortcuts", keys);
    const m = new Model();
    const trail = [];
    for (let i = 0; i < 40; i++) {
      const what = pick(STEPS);
      trail.push(what);
      step(w, m, what, pick);
      assert.equal(w.drawn(), m.shown, `seed ${seed}: ${trail.join(" ")}`);
    }
  }
}));

/** What shows after `steps`: each a step and, where it picks one, which. */
const after = (...steps) => {
  const w = page();
  const m = new Model();
  for (const [what, which] of steps) step(w, m, what, (xs) => xs.find((x) => x.name === which) ?? xs[0]);
  assert.equal(w.drawn(), m.shown, "the model says so too");
  return w.drawn();
};

test("the cases that broke before, by name", timed(() => {
  // A click, a key and the window coming back pin nothing (#879, review r3).
  assert.equal(after(["point", "day"], ["press"], ["away"], ["key", "t"], ["cycle"], ["long"]), null);
  assert.equal(after(["point", "day"], ["press"], ["away"], ["esc"], ["cycle"], ["long"]), null);
  // Passing over in less than the wait, then away: nothing, ever. A click before it ends: nothing.
  assert.equal(after(["point", "day"], ["near"], ["away"], ["long"], ["long"]), null);
  assert.equal(after(["point", "day"], ["press"], ["long"]), null);
  // Resting names it; off it, it stays only as long as the way to the tip takes.
  assert.equal(after(["point", "day"], ["long"]), "day");
  assert.equal(after(["point", "day"], ["long"], ["away"], ["tick"]), "day");
  assert.equal(after(["point", "day"], ["long"], ["away"], ["near"]), null);
  assert.equal(after(["point", "day"], ["long"], ["away"], ["tick"], ["onTip"], ["long"]), "day", "on the tip it stays");
  assert.equal(after(["point", "day"], ["long"], ["onTip"], ["press"], ["long"]), "day", "a press on the tip is no press on the page");
  assert.equal(after(["point", "day"], ["long"], ["point", "ledger"], ["near"]), "ledger", "the next button's comes soon");
  // A button that slides under a still pointer names nothing until the pointer moves; Tab shows its own over a hover's.
  assert.equal(after(["point", "day"], ["press"], ["slide", "ledger"], ["long"]), null);
  assert.equal(after(["point", "day"], ["press"], ["slide", "ledger"], ["nudge"], ["long"]), "ledger");
  assert.equal(after(["point", "day"], ["long"], ["tab"], ["tab"]), "agents");
  assert.equal(after(["point", "agents"], ["long"], ["tab"], ["tab"], ["onTip"], ["script", "search"]), "agents", "the pointer holds the tip Tab brought");
  // Tab and the arrows name at once; Escape hides it; focus a script moved names nothing.
  assert.equal(after(["tab"], ["tab"]), "agents");
  assert.equal(after(["tab"], ["arrow"], ["arrow"]), "day");
  assert.equal(after(["tab"], ["tab"], ["esc"]), null);
  assert.equal(after(["point", "day"], ["press"], ["away"], ["script", "agents"], ["long"]), null);
  assert.equal(after(["point", "day"], ["long"], ["escMod"]), "day", "Ctrl with Escape is another key");
}));

test("a redraw keeps the tip of the button under the pointer, and takes that of one that went", timed(() => {
  assert.equal(after(["point", "day"], ["long"], ["redraw", "day"]), "day");
  assert.equal(after(["point", "day"], ["long"], ["redraw", "ledger"]), "day");
  assert.equal(after(["point", "day"], ["long"], ["gone", "day"]), null);
  assert.equal(after(["tab"], ["tab"], ["gone", "agents"]), null, "the focus went with it");
}));

test("no cost while idle: one box, no listener per button, and nobody watches the page until a tip shows", timed(() => {
  const w = page();
  const count = () => Object.values(w.heard).flatMap((at) => Object.values(at).flat()).length;
  const idle = count();
  assert.ok(!w.watching && !w.box.isConnected);
  const m = new Model();
  step(w, m, "point", (xs) => xs[1]);
  step(w, m, "long");
  assert.ok(w.watching && w.box.isConnected);
  step(w, m, "away");
  step(w, m, "long");
  assert.deepEqual([count(), w.watching, w.box.isConnected], [idle, false, false]);
}));

test("it stays until the pointer or the focus leaves, however long that is (WCAG 1.4.13)", timed(() => {
  const w = page();
  w.point(w.buttons[1]);
  mock.timers.tick(TIP_HOVER_MS + 10_000);
  assert.equal(w.drawn(), "day");
  w.point(w.ring[0]);
  mock.timers.tick(TIP_NEAR_MS);
  w.fire("keydown", { key: "Tab" });
  w.land(w.buttons[0]);
  mock.timers.tick(10_000);
  assert.equal(w.drawn(), "agents");
}));

test("a tap names nothing", timed(() => {
  const w = page();
  for (const type of ["pointerover", "pointermove"]) w.fire(type, { target: w.buttons[0], pointerType: "touch" });
  mock.timers.tick(TIP_HOVER_MS * 2);
  assert.equal(w.drawn(), null);
}));

test("a tooltip's words are a description only where the name lacks them, and are written only when they change", () => {
  const el = element("b");
  const said = () => [el.getAttribute("data-tip"), el.getAttribute("aria-description")];
  el.setAttribute("aria-label", "Ledger");
  setTip(el, "Ledger");
  assert.deepEqual(said(), ["Ledger", null]);
  setTip(el, "Open the ledger for this session");
  assert.deepEqual(said(), ["Open the ledger for this session", "Open the ledger for this session"]);
  setTip(el, "Ledger: today", { named: true });
  assert.deepEqual(said(), ["Ledger: today", null]);
  el.setAttribute = () => assert.fail("written again");
  setTip(el, "Ledger: today", { named: true });
  setTip(el, "");
  assert.deepEqual(said(), [null, null]);
});
