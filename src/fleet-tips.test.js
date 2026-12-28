// The app's tooltip (tips.js; #879, #1127) against a reference model, over random sequences of what a person and the
// page do: point at a button, at its tip or away, press, Tab, arrows and other keys, focus moved by a script, Escape,
// the window losing and regaining focus, a redraw, and time passing. Every step compares the tip that is drawn.
// How it looks, where it stands and what it does in a dialog: `tooltip*` in scripts/test_wall_browser.py.
import test, { mock } from "node:test";
import assert from "node:assert/strict";
import { setTip, wireTips, TIP_HOVER_MS, TIP_NEAR_MS } from "./fleet/tips.js";

const rect = (x, y, width, height) => ({ x, y, width, height, left: x, top: y, right: x + width, bottom: y + height });

/** An element as tips.js needs one; `at` gives its place. */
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
    hasAttribute: (k) => attrs.has(k),
    parentElement: null, children: [], querySelectorAll: () => [],
    style: { overflowX: "visible", textOverflow: "clip", webkitLineClamp: "none" }, clientWidth: 40, scrollWidth: 40, clientHeight: 8, scrollHeight: 8,
    getBoundingClientRect: () => rect(...(el.at?.() ?? [-99, -99, 0, 0])),
    append() {},
    remove() { this.isConnected = false; this.parentNode = null; },
  };
  if (tip) el.setAttribute("data-tip", tip);
  return el;
}

/** Text that ends in an ellipsis where it is longer than its line. */
const text = (name, words) => Object.assign(element(name), { textContent: words, style: { overflowX: "hidden", textOverflow: "ellipsis", webkitLineClamp: "none" } });

/**
 * The page: three buttons with tips between two without, 10 apart in a row, and under them a wide one with a tip, on
 * which theirs lie; beside them a text that is cut or whole. A pointer, focus and a clock. A tip stands 12 under its element.
 */
function page() {
  const heard = { doc: {}, win: {} };
  const on = (at) => (type, fn, capture = false) => (heard[at][type] ??= []).push({ fn, capture: capture === true || capture?.capture === true });
  const off = (at) => (type, fn) => (heard[at][type] = heard[at][type].filter((l) => l.fn !== fn));
  const box = Object.assign(element("tip"), { append(...all) { this.children = all; }, isConnected: false, open: false, showPopover({ source }) { Object.assign(this, { open: true, source }); }, hidePopover() { this.open = false; } });
  const w = { spot: null, slid: null, focus: null, box, watching: false, sees: false, heard };
  w.body = Object.assign(element("body"), { append: (el) => Object.assign(el, { parentNode: w.body, isConnected: true }) });
  const win = { addEventListener: on("win"), getComputedStyle: (el) => el.style, MutationObserver: class {
    constructor(fn) { w.redraw = () => w.watching && fn([]); }
    observe() { w.watching = true; }
    disconnect() { w.watching = false; }
  }, IntersectionObserver: class {
    constructor(fn) { w.sight = (...on) => w.sees && fn(on.map((isIntersecting) => ({ isIntersecting }))); }
    observe() { w.sees = true; }
    disconnect() { w.sees = false; }
  } };
  const doc = {
    defaultView: win, body: w.body, documentElement: (w.html = element("html")),
    addEventListener: on("doc"), removeEventListener: off("doc"),
    createElement: (tag) => (tag === "div" ? box : element(tag)),
    elementFromPoint: (x, y) => w.under({ x, y }),
  };
  w.tips = wireTips(doc, win);
  w.buttons = [element("agents", "Agents"), element("day", "Timeline"), element("ledger", "Ledger")];
  w.ring = [element("needs"), ...w.buttons, element("search")];
  w.ring.forEach((el, i) => (el.at = () => [i * 10, 0, 8, 8]));
  w.wide = Object.assign(element("wide", "Wide"), { at: () => [0, 16, 48, 12] });
  w.text = Object.assign(text("text", "A long line"), { at: () => [70, 0, 20, 8] });
  w.cut = (on) => (w.text.scrollWidth = on ? 90 : 40);
  w.all = () => [...w.ring, w.wide, w.text];
  w.middle = (el) => { const r = el.getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; };
  box.at = () => { const r = w.tips.shown?.getBoundingClientRect(); return r && [r.x + r.width / 2 - 4, r.bottom + 12, 8, 8]; };
  /** What the browser finds at a place: never the tip, which takes no press. What slid under the pointer is there until it moves. */
  w.under = ({ x, y }) => (w.slid && x === w.spot?.x && y === w.spot?.y ? w.slid
    : w.all().find((el) => { const r = el.getBoundingClientRect(); return el.isConnected && !el.hidden && el !== w.gone && x >= r.left && x <= r.right && y >= r.top && y <= r.bottom; }) ?? w.body);
  /** An event goes to the window's capturing listeners, then the page's: capturing first. Stopped, it goes no further. */
  w.fire = (type, ev = {}) => {
    const e = { clientX: 0, clientY: 0, defaultPrevented: false, stopped: false, preventDefault() { this.defaultPrevented = true; }, stopImmediatePropagation() { this.stopped = true; }, ...ev };
    for (const at of ["win", "doc"]) for (const l of [...(heard[at][type] ?? [])].sort((a, b) => b.capture - a.capture)) if (!e.stopped) l.fn(e);
    return e;
  };
  const mouse = (type, more) => w.fire(type, { target: w.spot ? w.under(w.spot) : null, pointerType: "mouse", buttons: 0, clientX: w.spot?.x, clientY: w.spot?.y, ...more });
  /** The pointer moves to `spot`, or out of the window. */
  w.move = (spot, more) => {
    const was = w.spot && w.under(w.spot);
    [w.spot, w.slid] = [spot, null];
    const now = spot && w.under(spot);
    if (was !== now) {
      w.fire("pointerout", { relatedTarget: now });
      if (now) mouse("pointerover", more);
    }
    if (spot) mouse("pointermove", more);
  };
  /** The page moves and the pointer does not: it is on `to`, and the browser says so with no move. */
  w.slide = (to) => {
    w.slid = to;
    mouse("pointerover");
  };
  w.press = () => mouse("pointerdown", { buttons: 1 });
  w.land = (to) => {
    if (to === w.focus) return;
    const was = w.focus;
    w.focus = to;
    if (was) w.fire("focusout", { target: was });
    if (to) w.fire("focusin", { target: to });
  };
  w.said = () => box.children[0].textContent;
  w.drawn = () => {
    const marked = w.all().filter((b) => b.getAttribute("data-tip-on") !== null).map((b) => b.name);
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
 * on the tip itself, and on the way there, the pointer holds it, whatever lies under it. Focus that Tab, an arrow, Home or End brought names its button until it
 * leaves. A press, wherever it is, an Escape, or the element going out of sight hides both. Of the two the last to come shows; a hover that ends gives way to the focus.
 * What slides under a pointer that did not move is not pointed at. A text is named only while it is cut.
 */
class Model {
  constructor() {
    Object.assign(this, { now: 0, on: null, turns: null, hover: null, kbd: null, mover: null, hold: false, cut: false });
  }
  rest(name) {
    if (name === this.on) return;
    this.on = name;
    this.turns = name === this.hover ? null : { at: this.now + (this.hover ? TIP_NEAR_MS : TIP_HOVER_MS), name };
  }
  pass(ms) {
    this.now += ms;
    if (this.turns && this.turns.at <= this.now) {
      [this.hover, this.turns] = [this.turns.name === "text" && !this.cut ? null : this.turns.name, null];
      if (this.hover) this.mover = null; // a hover that shows is an input after the key
    }
  }
  hush() {
    this.hover = this.kbd = this.turns = null;
    this.hold = false;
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

const STEPS = ["point", "point", "wide", "text", "text", "cut", "whole", "away", "out", "slide", "nudge", "onTip", "onTip", "onWay", "drag", "press", "tab", "tab", "arrow", "tabTaken", "script", "esc", "escMod", "key", "cycle", "redraw", "gone", "scrolled", "panel", "tick", "near", "long", "long"];
const tipOf = (el) => (el?.tip || el?.name === "text" ? el.name : null); // what may have one

function step(w, m, what, pick) {
  const land = (to) => {
    if (to === w.focus) return;
    w.land(to);
    m.kbd = m.mover && to?.tip ? to.name : null; // a text takes no focus
    if (m.kbd) m.hover = m.turns = null;
  };
  /** The place on the tip of what shows, or on the way there. */
  const onto = (up) => {
    const r = w.all().find((el) => el.name === m.shown).getBoundingClientRect();
    return { x: r.x + r.width / 2, y: r.bottom + (up ? 6 : 16) };
  };
  const held = () => m.shown !== null && w.spot && [true, false].some((up) => w.spot.x === onto(up).x && w.spot.y === onto(up).y);
  const moved = () => {
    if (held()) [m.on, m.hover, m.turns, m.mover] = [m.shown, m.shown, null, null];
    else m.rest(w.spot && tipOf(w.under(w.spot)));
  };
  if (what === "cut" || what === "whole") {
    m.cut = what === "cut";
    w.cut(m.cut);
    w.redraw(); // the text changed, or its line
    if (m.hover === "text" && !m.cut) {
      m.hover = null;
      if (!m.hold && tipOf(w.spot && w.under(w.spot)) !== m.on) m.rest(null);
    }
  } else if (["point", "wide", "text", "away", "out", "onTip", "onWay"].includes(what)) {
    if (what.startsWith("on") && !w.box.open) return;
    const to = what === "point" ? w.middle(pick(w.buttons)) : what === "wide" ? { x: 47, y: 27 } : what === "text" ? w.middle(w.text) : what === "away" ? w.middle(w.ring[0]) : what === "out" ? null : onto(what === "onWay");
    const before = m.shown;
    w.move(to);
    m.hold = m.shown === before && held();
    moved();
  } else if (what === "slide") {
    if (!w.spot || m.hold) return;
    const to = pick(w.all());
    w.slide(to);
    if (tipOf(to) !== m.on) m.rest(null);
  } else if (what === "nudge") {
    if (!w.spot) return;
    w.fire("pointermove", { target: w.under(w.spot), pointerType: "mouse", buttons: 0, clientX: w.spot.x, clientY: w.spot.y });
    m.hold = held();
    moved();
  } else if (what === "drag") {
    if (!w.spot || m.hold) return;
    w.fire("pointermove", { target: pick(w.all()), pointerType: "mouse", buttons: 1, clientX: 1, clientY: 1 }); // names nothing
  } else if (what === "press") {
    if (!w.spot) return;
    const on = w.under(w.spot);
    w.press();
    m.mover = null;
    m.hush();
    m.on = tipOf(on);
    land(on);
  } else if (what === "scrolled") {
    if (m.shown === null) return;
    w.sight(true);
    assert.equal(w.drawn(), m.shown);
    w.sight(true, false);
    m.hush();
  } else if (what === "panel") {
    for (const newState of ["closed", "open"]) {
      w.fire("beforetoggle", { newState, target: w.box }); // its own coming and going
      assert.equal(w.drawn(), m.shown);
    }
    const panel = Object.assign(element("ci"), { popover: "auto" });
    for (const [newState, target] of [["closed", panel], ["open", Object.assign(element("needs"), { popover: null })]]) {
      w.fire("beforetoggle", { newState, target }); // one that shuts, and a drawer docked beside the page
      assert.equal(w.drawn(), m.shown);
    }
    w.fire("beforetoggle", { newState: "open", target: panel });
    m.hush();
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
    const on = w.spot !== null && w.under(w.spot) === old;
    old.isConnected = false;
    old.removeAttribute("data-tip-on"); // what the page no longer has shows nothing
    fresh.at = old.at;
    w.gone = what === "gone" ? fresh : null; // until the page has looked
    [w.buttons[at], w.ring[at + 1]] = [fresh, fresh];
    if (w.slid === old) w.slid = what === "gone" ? w.body : fresh;
    if (w.focus === old) {
      w.focus = null; // Chromium says nothing where the element with the focus is taken out
      if (m.kbd === old.name) m.kbd = null;
    }
    w.redraw();
    if (m.hover === old.name) {
      if (what === "redraw" && (on || m.hold)) [m.on, m.turns] = [old.name, null];
      else {
        m.hover = null;
        if (on || m.hold || tipOf(w.spot && w.under(w.spot)) !== m.on) m.rest(null);
      }
    } else if (m.on === old.name) m.on = Symbol("gone");
    if (on) {
      w.slide(w.under(w.spot)); // the browser says so after the next frame
      if (m.hover !== old.name && !m.hold) m.rest(null);
    }
    w.gone = null;
    if (on && what === "gone") step(w, m, "away", pick);
  } else {
    const ms = { tick: 40, near: TIP_NEAR_MS, long: TIP_HOVER_MS }[what];
    mock.timers.tick(ms);
    m.pass(ms);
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
  assert.equal(after(["point", "day"], ["long"], ["onTip"], ["press"], ["long"]), null, "a press on the tip goes to what is under it");
  assert.equal(after(["point", "day"], ["long"], ["onWay"], ["long"]), "day", "so it does on the way there");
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
  assert.equal(after(["point", "day"], ["long"], ["out"], ["redraw", "day"], ["long"]), null, "the pointer is out of the window");
  assert.equal(after(["point", "day"], ["long"], ["away"], ["slide", "day"], ["redraw", "day"], ["long"]), "day", "back under the pointer in time");
  assert.equal(after(["point", "day"], ["long"], ["away"], ["slide", "ledger"], ["redraw", "day"], ["long"]), null, "what slid under a still pointer is not named by a redraw either");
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
  assert.equal(w.box.getAttribute("aria-hidden"), "true", "a screen reader has the element's own words");
  step(w, m, "away");
  step(w, m, "long");
  assert.deepEqual([count(), w.watching, w.box.isConnected], [idle, false, false]);
}));

test("it stays until the pointer or the focus leaves, however long that is (WCAG 1.4.13)", timed(() => {
  const w = page();
  w.move(w.middle(w.buttons[1]));
  mock.timers.tick(TIP_HOVER_MS + 10_000);
  assert.equal(w.drawn(), "day");
  w.move(w.middle(w.ring[0]));
  mock.timers.tick(TIP_NEAR_MS);
  w.fire("keydown", { key: "Tab" });
  w.land(w.buttons[0]);
  mock.timers.tick(10_000);
  assert.equal(w.drawn(), "agents");
}));

test("a button that loses its words before the wait is over shows no empty tip", timed(() => {
  const w = page();
  w.move(w.middle(w.buttons[1]));
  mock.timers.tick(TIP_HOVER_MS - 1);
  setTip(w.buttons[1], "");
  mock.timers.tick(TIP_HOVER_MS);
  assert.equal(w.drawn(), null);
}));

test("while the cards change places the browser finds the whole page under the pointer, and the tip stays", timed(() => {
  const w = page();
  w.move(w.middle(w.buttons[1]));
  mock.timers.tick(TIP_HOVER_MS);
  w.slide(w.html);
  mock.timers.tick(TIP_HOVER_MS);
  assert.equal(w.drawn(), "day");
  w.move(w.middle(w.ring[0]));
  mock.timers.tick(TIP_NEAR_MS);
  assert.equal(w.drawn(), null);
}));

test("text that is cut is said whole, and only while it is cut (#1127)", timed(() => {
  assert.equal(after(["text"], ["long"]), null, "all of it can be read");
  assert.equal(after(["cut"], ["text"], ["long"]), "text");
  assert.equal(after(["cut"], ["text"], ["long"], ["whole"]), null, "a new line of words that fits");
  assert.equal(after(["cut"], ["text"], ["long"], ["onTip"], ["long"]), "text", "the pointer can rest on it");
  assert.equal(after(["cut"], ["text"], ["long"], ["esc"]), null);
  const w = page();
  const show = (el, more) => {
    Object.assign(w.text, { scrollWidth: 40, scrollHeight: 8, ...more });
    w.move(w.middle(w.ring[0]));
    mock.timers.tick(TIP_HOVER_MS);
    w.move(w.middle(el));
    mock.timers.tick(TIP_HOVER_MS);
    return w.drawn();
  };
  assert.equal(show(w.text, { scrollHeight: 14 }), null, "a low letter that hangs out of the line is no cut");
  assert.equal(show(w.text, { scrollHeight: 22 }), null, "an ellipsis shortens a line, not a box that is too low");
  const clamp = { overflowX: "hidden", textOverflow: "clip", webkitLineClamp: "2" };
  assert.equal(show(w.text, { style: clamp, scrollHeight: 22 }), "text", "a line past the clamp");
  assert.equal(show(w.text, { style: clamp, scrollHeight: 14 }), null, "nor under a clamp");
  assert.equal(show(w.text, { style: { ...clamp, overflowX: "visible" }, scrollHeight: 22 }), null, "what runs over its box can be read");
  assert.equal(show(w.text, { style: { ...clamp, webkitLineClamp: "none" }, scrollHeight: 22, scrollWidth: 90 }), null, "a list that scrolls is no text that is cut");
  assert.equal(show(w.text, { style: clamp, scrollWidth: 90, clientWidth: 1 }), null, "words for a screen reader alone");
}));

test("one text in parts is said whole at the part the pointer is on, though the whole has no box (#1127)", timed(() => {
  const w = page();
  const lead = w.text, keep = w.ring[4], whole = element("whole");
  Object.assign(whole, { textContent: "approve the tool", children: [lead, keep], checkVisibility: () => false }); // display: contents
  whole.setAttribute("data-tip-whole", "");
  for (const p of [lead, keep]) p.closest = (sel) => (sel === "[data-tip-whole]" ? whole : null);
  w.cut(true);
  for (const p of [lead, keep]) {
    w.move(w.middle(p));
    mock.timers.tick(TIP_HOVER_MS);
    assert.equal(w.drawn(), p.name);
    assert.equal(w.said(), "approve the tool");
    assert.ok(w.box.classList.contains("is-text"));
  }
  w.move(w.middle(w.buttons[0]));
  mock.timers.tick(TIP_HOVER_MS);
  assert.equal(w.box.classList.contains("is-text"), false, "a button's words are no text");
}));

test("a drawing's tip has the page's element around it for its source", timed(() => {
  const w = page();
  const portrait = element("portrait");
  Object.assign(w.buttons[1], { ownerSVGElement: null, parentElement: portrait });
  w.move(w.middle(w.buttons[1]));
  mock.timers.tick(TIP_HOVER_MS);
  assert.equal(w.drawn(), "day");
  assert.equal(w.box.source, portrait);
}));

test("a cut text that is hidden, with nothing under the pointer, takes its tip along", timed(() => {
  const w = page();
  w.cut(true);
  w.move(w.middle(w.text));
  mock.timers.tick(TIP_HOVER_MS);
  assert.equal(w.drawn(), "text");
  w.under = () => null; // what the browser finds outside the page
  w.text.hidden = true;
  w.redraw();
  mock.timers.tick(TIP_HOVER_MS);
  assert.equal(w.drawn(), null);
}));

test("Tab on a button whose own label is cut says it whole; on anything else with cut text, nothing", timed(() => {
  for (const [pressed, scrollWidth, want, card] of [[true, 90, "needs"], [true, 40, null], [false, 90, null], [true, 90, null, "a card of its own says it"]]) {
    const w = page();
    const label = Object.assign(text("label", "Open Mnemosyne's terminal"), { scrollWidth, closest: () => null });
    Object.assign(w.ring[0], { matches: () => pressed, querySelectorAll: () => [label] });
    if (card) w.ring[0].dataset.ownCard = "";
    w.fire("keydown", { key: "Tab" });
    w.land(w.ring[0]);
    assert.equal(w.drawn(), want);
  }
  const w = page();
  w.cut(true); // a list with the keyboard on it whose own text is cut
  w.fire("keydown", { key: "Tab" });
  w.land(w.text);
  assert.equal(w.drawn(), null);
}));

test("a redraw that gives a button its focus back takes nothing from the pointer (WCAG 1.4.13)", timed(() => {
  assert.equal(after(["tab"], ["tab"], ["point", "ledger"], ["long"], ["script", "needs"], ["script", "agents"]), "ledger");
  assert.equal(after(["tab"], ["tab"], ["onTip"], ["script", "needs"], ["script", "day"]), "agents", "nor from one that rests on a tip");
}));

test("the pointer can go to the tip on whichever side it stands", timed(() => {
  for (const [side, at] of [["over", [20, -20, 8, 8]], ["left", [-20, 0, 20, 8]], ["right", [60, 0, 20, 8]]]) {
    const w = page();
    w.box.at = () => at;
    for (const el of w.all()) if (el !== w.buttons[1]) el.at = () => [500, 500, 1, 1];
    w.move(w.middle(w.buttons[1]));
    mock.timers.tick(TIP_HOVER_MS);
    const [b, t] = [w.middle(w.buttons[1]), { x: at[0] + at[2] / 2, y: at[1] + at[3] / 2 }];
    for (const spot of [{ x: (b.x + t.x) / 2, y: (b.y + t.y) / 2 }, t]) {
      w.move(spot);
      mock.timers.tick(10_000);
      assert.equal(w.drawn(), "day", side);
    }
  }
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
  el.setAttribute("aria-label", "Ledger, 3 new");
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
