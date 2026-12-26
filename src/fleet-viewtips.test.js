// The view switch's tooltips (#879): wireTips against a reference model, over
// random sequences of what a person does: point at a segment or away, press,
// Tab and Shift+Tab (or one another handler took), keys and held keys, focus
// moved by a script, Escape (plain, taken, over an overlay, with a modifier,
// in a text field), the window losing and regaining focus, and time passing. Every step compares the tip drawn.
import test, { mock } from "node:test";
import assert from "node:assert/strict";

globalThis.window ??= {};
const { wireTips, TIP_HOVER_MS } = await import("./fleet/rooms.js");

function target(name, extra = {}) {
  const on = {};
  const classes = new Set();
  return {
    name,
    tagName: "BUTTON",
    keys: null, // its aria-keyshortcuts
    getAttribute(name) {
      return name === "aria-keyshortcuts" ? this.keys : null;
    },
    ...extra,
    addEventListener(type, fn, capture = false) {
      (on[type] ??= []).push({ fn, capture });
    },
    classList: { toggle: (c, yes) => (yes ? classes.add(c) : classes.delete(c)), contains: (c) => classes.has(c) },
    fire(type, ev = {}, phase = null) {
      for (const l of on[type] ?? []) if (phase === null || l.capture === (phase === "capture")) l.fn(ev);
    },
  };
}

const keyEvent = (key, { prevented = false, mods = {} } = {}) => ({
  key,
  ctrlKey: false,
  metaKey: false,
  altKey: false,
  shiftKey: key === "Tab" && mods.shift === true,
  ...mods,
  defaultPrevented: prevented,
  preventDefault() {
    this.defaultPrevented = true;
  },
});

/** The page: two segments between two other buttons, a pointer, focus and a clock. */
function page() {
  const doc = target("doc", { activeElement: null, overlay: false, querySelector() { return this.overlay ? {} : null; } });
  const segs = [target("agents"), target("day")];
  const field = target("search", { tagName: "INPUT" });
  const ring = [target("needs"), ...segs, target("ledger"), field];
  wireTips(segs, doc);
  const w = { doc, segs, ring, field, pointer: null, focus: null };
  w.drawn = () => segs.find((s) => s.classList.contains("tip-on"))?.name ?? null;
  w.moveFocus = (to) => {
    if (w.focus === to) return;
    w.focus?.fire("blur");
    w.focus = to;
    doc.activeElement = to;
    to?.fire("focus");
  };
  return w;
}

/**
 * The rules, said once as what has happened rather than as handlers:
 * a hover names the segment under the pointer once it has rested there
 * TIP_HOVER_MS since it came, unless a press or a spent Escape came since;
 * keyboard focus names its segment while focus a Tab brought sits there,
 * until a press or a spent Escape; the hover wins when both name one.
 */
class Model {
  constructor() {
    Object.assign(this, { now: 0, pointer: null, since: 0, armed: false, kbd: null, focus: null, tabbed: false });
  }
  shown() {
    const hover = this.pointer && this.armed && this.now - this.since >= TIP_HOVER_MS ? this.pointer : null;
    return hover ?? this.kbd;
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

const STEPS = ["point", "point", "away", "press", "tab", "shiftTab", "tabTaken", "script", "esc", "escTaken", "escOverlay", "escMod", "escTyping", "key", "repeat", "cycle", "short", "long", "long"];

function step(w, m, what, pick) {
  const { doc, segs, ring, field } = w;
  const land = (to) => {
    if (to === w.focus) return; // focus already there: no event, nothing lands
    // Focus lands: a keyboard tip leaves with the focus it rode; a segment gets one if the last key was Tab.
    if (m.kbd && m.kbd !== to?.name) m.kbd = null;
    w.moveFocus(to);
    m.focus = segOrNull(to);
    if (m.focus && m.tabbed) m.kbd = m.focus;
  };
  const segOrNull = (f) => (segs.includes(f) ? f.name : null);
  if (what === "point" || what === "away") {
    const to = what === "away" ? null : pick(segs);
    if (w.pointer !== to) {
      w.pointer?.fire("pointerleave");
      w.pointer = to;
      to?.fire("pointerenter");
      m.pointer = to?.name ?? null;
      m.since = m.now;
      m.armed = to !== null;
    }
  } else if (what === "press") {
    doc.fire("pointerdown", {}, "capture");
    w.pointer?.fire("pointerdown");
    m.tabbed = false;
    m.armed = false;
    m.kbd = null;
    w.moveFocus(w.pointer);
    m.focus = segOrNull(w.pointer);
  } else if (what === "tab" || what === "shiftTab") {
    doc.fire("keydown", keyEvent("Tab", { mods: { shift: what === "shiftTab" } }), "bubble");
    m.tabbed = true;
    const at = ring.indexOf(w.focus);
    land(ring[(at + (what === "tab" ? 1 : ring.length - 1) + (at < 0 ? 1 : 0)) % ring.length]);
  } else if (what === "tabTaken") {
    // Another handler took the Tab: focus stays put.
    doc.fire("keydown", keyEvent("Tab", { prevented: true }), "bubble");
    m.tabbed = true;
  } else if (what === "script") {
    // A script moves focus (a dialog closing, setView): no key comes with it.
    land(pick(ring));
  } else if (what.startsWith("esc")) {
    if (what === "escTyping") land(field);
    const taken = what === "escTaken";
    const mods = what === "escMod" ? { [pick(["ctrlKey", "metaKey", "altKey"])]: true } : {};
    doc.overlay = what === "escOverlay";
    const shownBefore = m.shown();
    const e = keyEvent("Escape", { prevented: taken, mods });
    doc.fire("keydown", e, "bubble");
    doc.overlay = false;
    m.tabbed = false;
    // Escape belongs to the page only when nothing else had it: no handler, overlay, modifier or text field.
    const pages = !taken && what !== "escOverlay" && what !== "escMod" && w.focus !== field;
    const hides = shownBefore !== null && pages;
    if (hides) {
      m.armed = false;
      m.kbd = null;
    }
    // A tip that names Esc as its button's key keeps its word: hidden, and the page's back key still goes.
    const named = segs.find((s) => s.name === shownBefore)?.keys?.split(" ").includes("Escape") ?? false;
    assert.equal(e.defaultPrevented, taken || (hides && !named), `Escape (${what}) is spent only on a shown tip that does not name it`);
  } else if (what === "key") {
    doc.fire("keydown", keyEvent(pick(["t", "a", "n", "x"])), "bubble");
    m.tabbed = false;
  } else if (what === "repeat") {
    // A held key repeats: still the last key pressed.
    const k = pick(["Tab", "t"]);
    doc.fire("keydown", { ...keyEvent(k), repeat: true }, "bubble");
    m.tabbed = k === "Tab";
  } else if (what === "cycle") {
    // The window loses focus and gets it back: blur, then focus, with no key between.
    const f = w.focus;
    if (f) {
      f.fire("blur");
      if (m.kbd === f.name) m.kbd = null;
      f.fire("focus");
      if (segs.includes(f) && m.tabbed) m.kbd = f.name;
    }
  } else {
    const ms = what === "short" ? TIP_HOVER_MS / 4 : TIP_HOVER_MS;
    mock.timers.tick(ms);
    m.now += ms;
  }
}

test("#879: the view switch names a segment exactly when the rules say, over random sequences", () => {
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    for (let seed = 1; seed <= 400; seed++) {
      const r = rng(seed);
      const pick = (xs) => xs[Math.floor(r() * xs.length)];
      const w = page();
      w.segs[0].keys = [null, "A", "Escape", "Escape T"][seed % 4];
      const m = new Model();
      const trail = [];
      for (let i = 0; i < 40; i++) {
        const what = pick(STEPS);
        trail.push(what);
        step(w, m, what, pick);
        assert.equal(w.drawn(), m.shown(), `seed ${seed}: ${trail.join(" ")}`);
      }
    }
  } finally {
    mock.timers.reset();
  }
});

test("#879: the cases that broke before, by name", () => {
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    const run = (steps) => {
      const w = page();
      const m = new Model();
      for (const [what, which] of steps) step(w, m, what, (xs) => xs.find((x) => x.name === which) ?? xs[0]);
      return [w.drawn(), m.shown()];
    };
    // A click, a key and the window coming back pin nothing (review r3).
    assert.deepEqual(run([["point", "day"], ["press"], ["away"], ["key", "t"], ["cycle"], ["long"]]), [null, null]);
    assert.deepEqual(run([["point", "day"], ["press"], ["away"], ["esc"], ["cycle"], ["long"]]), [null, null]);
    // Passing over in less than the wait, then away: nothing, ever.
    assert.deepEqual(run([["point", "day"], ["short"], ["away"], ["long"], ["long"]]), [null, null]);
    // Resting names it; leaving hides it at once.
    assert.deepEqual(run([["point", "day"], ["long"]]), ["day", "day"]);
    assert.deepEqual(run([["point", "day"], ["long"], ["away"]]), [null, null]);
    // Tab names at once; Escape hides it; an Escape another handler took leaves it.
    assert.deepEqual(run([["tab"]]), ["agents", "agents"]);
    assert.deepEqual(run([["tab"], ["esc"]]), [null, null]);
    assert.deepEqual(run([["tab"], ["escTaken"]]), ["agents", "agents"]);
    assert.deepEqual(run([["tab"], ["escOverlay"]]), ["agents", "agents"]);
    // Ctrl, Cmd or Alt with Escape, or Escape typed in a field, leaves a hover tip alone.
    assert.deepEqual(run([["point", "day"], ["long"], ["escMod"]]), ["day", "day"]);
    assert.deepEqual(run([["point", "day"], ["long"], ["escTyping"]]), ["day", "day"]);
    // A script moving focus onto a segment after a click names nothing.
    assert.deepEqual(run([["point", "day"], ["press"], ["away"], ["script", "agents"]]), [null, null]);
  } finally {
    mock.timers.reset();
  }
});
