// The side drawer: one shell for every panel on the wall's right edge (#1072).
// It builds the edge and the scrolled body, whose header (title, one line, ×) stays at its top, and
// holds every rule they share; a drawer brings its name, its title and its content.
// Beside the page in a wide window, over it (a modal dialog, the page dimmed) in a
// narrow one, or full over the whole window. The drawers share one width and one
// text size, open one at a time, and each keeps whether it was left open.
// Its look is sidepanel.css alone.
import { focusLost } from "./dom.js";
import { served } from "./feed.js";
import { keysTo, wearKeys } from "./keys.js";
import { wheelPixels, wheelStep } from "../zoom.js";

/** At this window width and wider a drawer docks beside the page; below it, it covers the page as a modal dialog. */
export const DOCK_MIN_PX = 1200;
/** The docked width: its bounds, the default, and one arrow-key step. */
export const WIDTH = { min: 320, max: 900, initial: 480, step: 16 };
/** The room a docked panel leaves the cards. */
export const WALL_MIN = 700;
/** How wide a drawer over the page is, at most (sidepanel.css): in a window no wider, full screen would change nothing. */
export const COVER = 600;

/** What every drawer shares, and where each keeps its own view. */
export const STORE = { width: "klepsydra.side.width", text: "klepsydra.side.text", view: (name) => `klepsydra.${name}.view` };
/** The drawers that each kept a width and a text size before they shared one (#1072). */
const CARRIED = ["needs", "ledger", "work"];

/**
 * The shared `kind` ("width" or "text") as `get` has it, else the largest the
 * drawers kept when each had its own, so nothing its reader made roomier turns
 * tighter; null when none did.
 */
export function carried(kind, get) {
  const number = (key) => {
    const n = Number.parseFloat(get(key) ?? "");
    return Number.isFinite(n) ? n : null;
  };
  const own = number(STORE[kind]);
  if (own !== null) return own;
  const old = CARRIED.map((name) => number(`klepsydra.${name}.${kind}`)).filter((n) => n !== null);
  return old.length ? Math.max(...old) : null;
}

/** `w` held to the panel's bounds and to leave WALL_MIN for the cards; the default for a `w` that is no number. */
export function clampWidth(w, viewport) {
  const room = Math.max(WIDTH.min, Math.min(WIDTH.max, viewport - WALL_MIN));
  const want = typeof w === "number" && !Number.isNaN(w) ? w : WIDTH.initial;
  return Math.round(Math.min(room, Math.max(WIDTH.min, want)));
}

/** The panel's views: shut to its tab, docked beside the wall, or full over it. */
const VIEWS = new Set(["shut", "docked", "full"]);

/**
 * Where a drag of the separator to `w` px from the right edge lands. As
 * VS Code's split view and AppKit's NSSplitView snap a pane, one line each
 * way, half a minimum past it: the panel shuts under half its own minimum,
 * and fills the window once the cards would have under half of theirs.
 */
export function snap(w, viewport) {
  if (w < WIDTH.min / 2) return "shut";
  if (viewport - w < WALL_MIN / 2) return "full";
  return "docked";
}

/** The stored view; shut for anything that is none. */
export const parseView = (view) => (VIEWS.has(view) ? view : "shut");

const STEPS = new Map([["ArrowLeft", WIDTH.step], ["ArrowRight", -WIDTH.step], ["PageUp", WIDTH.step * 4], ["PageDown", -WIDTH.step * 4]]);

/**
 * A key on the separator, `{view, width}` after it, or null for a key it
 * leaves alone; `max` is the widest docked width. The APG window splitter:
 * arrows step, Home and End reach the bounds, Enter collapses or restores.
 * Pressed again at a bound, Home shuts and End fills, as a drag past it does.
 */
export function separatorKey(key, view, width, max) {
  if (view === "docked") {
    if (STEPS.has(key)) return { view, width: width + STEPS.get(key) };
    if (key === "Home") return width > WIDTH.min ? { view, width: WIDTH.min } : { view: "shut", width };
    if (key === "End") return width < max ? { view, width: max } : { view: "full", width };
    if (key === "Enter") return { view: "shut", width };
  } else if (view === "full") {
    if (key === "Enter") return { view: "docked", width };
    if (key === "Home") return { view: "docked", width: WIDTH.min };
    if (key === "ArrowRight" || key === "PageDown") return { view: "docked", width: max };
  }
  return null;
}

/** The text sizes, stepped as browsers step zoom: 75% to 200%, 100% the default. */
export const TEXT_SIZES = [0.75, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2];

/** A stored text size held to the nearest of TEXT_SIZES; 1 for anything that is no number. */
export function textSize(stored) {
  const n = typeof stored === "number" ? stored : Number.parseFloat(stored);
  if (!Number.isFinite(n)) return 1;
  return TEXT_SIZES.reduce((a, b) => (Math.abs(b - n) < Math.abs(a - n) ? b : a));
}

/** The size `by` steps from `size` (+1 larger, -1 smaller), kept within TEXT_SIZES. */
export function stepText(size, by) {
  const i = TEXT_SIZES.indexOf(textSize(size)) + by;
  return TEXT_SIZES[Math.max(0, Math.min(TEXT_SIZES.length - 1, i))];
}

const TEXT_KEYS = new Map([["=", 1], ["+", 1], ["-", -1], ["0", 0]]);
// Where the key's character is another (Ctrl+0 is "à" on AZERTY), its place, as browsers fall back.
const TEXT_CODES = new Map([["Digit0", 0], ["Numpad0", 0], ["NumpadAdd", 1], ["NumpadSubtract", -1]]);

/** What a key press does to the text size, as in browsers: +1 for Ctrl+= or Ctrl++, -1 for Ctrl+-, 0 (reset) for Ctrl+0, else null. */
export function textKey(e) {
  if (!e.ctrlKey || e.altKey || e.metaKey) return null;
  return TEXT_KEYS.get(e.key) ?? TEXT_CODES.get(e.code) ?? null;
}

const stored = (key) => {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
};
const store = (key, value) => {
  try {
    localStorage.setItem(key, value);
  } catch {
    // Private mode or blocked storage: the drawer just forgets.
  }
};

/**
 * The right edge and what its drawers share. One is open at a time, as
 * Chrome's side panel and VS Code's side bar show one view: opening one shuts
 * the others, and a shut drawer's tab shows only while every one is shut.
 * `saveWidth(w)` keeps the width in prefs.json; `onResized()` runs once a drag
 * or a reset of the width has settled; `onText(size)` as the text size changes;
 * `onFull(on)` as a drawer comes to fill the window, and as none does any more;
 * `guests`, elements such as the toasts, stay in reach over a modal drawer,
 * which makes the page around it inert.
 */
export function createEdge({ saveWidth = () => {}, onResized = () => {}, onText = () => {}, onFull = () => {}, guests = [] } = {}) {
  const panels = new Set();
  let held = null; // the panels a page standing in the wall's place shut, to reopen
  let full = false;
  // The width asked for; a narrow window shows less of it without forgetting it.
  let width = clampWidth(carried("width", stored) ?? NaN, Infinity);
  let text = textSize(carried("text", stored));
  const layAll = () => {
    for (const p of panels) p.layout();
  };
  /** Keep the guests in `to`: the drawer that makes the page around it inert, else the page. */
  const host = (to) => {
    for (const g of guests) {
      if (g.parentElement === to) continue;
      to.append(g);
      g.dispatchEvent(new Event("pointerleave")); // a pointer over it when it moved is told nothing, and a toast would wait on it for good
    }
  };
  return {
    join(panel) {
      panels.add(panel);
    },
    /** Every drawer is wired: the one left open in a wide window opens again, moving no focus. */
    start() {
      for (const p of panels) p.start();
    },
    onResized,
    get width() {
      return width;
    },
    /** The reader set the width, of whichever drawer: keep it. */
    resizeTo(w) {
      width = clampWidth(w, innerWidth);
      store(STORE.width, String(width));
      saveWidth(width);
      layAll();
    },
    /** The width prefs.json holds, which came after the page. */
    setWidth(w) {
      if (typeof w !== "number" || !Number.isFinite(w)) return;
      width = clampWidth(w, Infinity);
      store(STORE.width, String(width));
      layAll();
    },
    /** The text size of every drawer's content, 1 for 100%. */
    get textSize() {
      return text;
    },
    setText(to) {
      const next = textSize(to);
      if (next === text) return;
      text = next;
      store(STORE.text, String(text));
      for (const p of panels) p.showText();
      onText(text);
    },
    /**
     * A page stands in the wall's place (Settings): shut every open panel,
     * so no hidden modal holds the focus, and keep their keys from opening
     * one until `release`, which reopens what was open.
     */
    hold() {
      held ??= [...panels].filter((p) => p.isOpen).map((p) => [p, p.view]);
      for (const [p] of held) p.shut(false);
    },
    release() {
      const open = held ?? [];
      held = null;
      for (const [p, view, asked] of open) p.restore(view, asked);
    },
    get held() {
      return held !== null;
    },
    /** `panel` is to open on release, in the view it was held in or else in `view`; `asked`: someone asked for it, and it is remembered. */
    later(panel, view = "docked", asked = true) {
      const was = held.find(([p]) => p === panel);
      held = [...held.filter((h) => h !== was), [panel, was?.[1] ?? view, asked]];
    },
    /** Whether a panel waits for `release`. */
    get waits() {
      return Boolean(held?.length);
    },
    /** Shut every panel but `panel`, leaving focus to the one that opens. */
    opening(panel) {
      for (const p of panels) if (p !== panel && p.isOpen) p.shut();
    },
    /** Shut a panel that lies over the wall; one docked beside it stays. */
    uncover() {
      for (const p of panels) if (p.isOpen && p.dialog.dataset.mode !== "docked") p.shut();
    },
    /** Whether a panel other than `panel` is open. */
    othersOpen: (panel) => [...panels].some((p) => p !== panel && p.isOpen),
    /** Lay out the panels but `panel`, whose tabs follow its view. */
    changed(panel) {
      for (const p of panels) if (p !== panel) p.layout();
    },
    /** Say on the page what stands at its right edge now: a docked drawer, tabs, or a drawer over all of it, which takes the guests in. */
    mark() {
      const all = [...panels];
      host(all.find((p) => p.covers)?.dialog ?? document.body);
      const docked = all.find((p) => p.takes > 0);
      if (docked) document.documentElement.style.setProperty("--dock-w", `${docked.takes}px`);
      document.body.classList.toggle("side-docked", Boolean(docked));
      document.body.classList.toggle("side-tabbed", all.some((p) => p.tabbed));
      const now = all.some((p) => p.fills);
      if (now === full) return;
      full = now;
      onFull(full);
    },
    /** Whether `dialog` is one of the edge's panels. */
    holds: (dialog) => [...panels].some((p) => p.dialog === dialog),
    /** The room the docked panel takes from the wall, in px; 0 when none is docked. */
    dockedWidth: () => [...panels].reduce((sum, p) => sum + p.dockedWidth(), 0),
    /** True while any panel's separator is being dragged. */
    get resizing() {
      return [...panels].some((p) => p.resizing);
    },
  };
}

const make = (tag, className, attrs = {}, ...kids) => {
  const el = document.createElement(tag);
  el.className = className;
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  el.append(...kids);
  return el;
};
const icon = (d) => {
  const at = (tag, attrs) => {
    const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    return el;
  };
  const svg = at("svg", { viewBox: "0 0 24 24", "aria-hidden": "true" });
  svg.append(at("path", { d }));
  return svg;
};

/** Build the shell in `dialog`, around `content`; `art`, if any, stands beside the title. */
function shell(dialog, name, title, content, art) {
  const grip = make("div", "side-grip", { role: "separator", "aria-orientation": "vertical", "aria-label": `${title} panel width`, "aria-controls": dialog.id, tabindex: "0" });
  const expand = make("button", "side-expand", { type: "button", "aria-label": "Full screen", "aria-pressed": "false" }, icon("M14 4h6v6M20 4l-7 7M10 20H4v-6M4 20l7-7"));
  const heading = make("h2", "side-title", { id: `${name}-title`, tabindex: "-1" }, title);
  const line = make("p", "side-line", { id: `${name}-line` });
  const close = make("button", "side-close", { type: "button", "aria-label": "Close", "data-phone": "" }, icon("M6 6l12 12M18 6 6 18"));
  const zoomed = make("div", "side-content", {}, content);
  const head = make("header", "side-head", {}, ...(art ? [make("div", "side-art", { "aria-hidden": "true" }, art)] : []), make("div", "side-words", {}, heading, line), close);
  const body = make("div", "side-body", {}, head, make("div", "side-room", {}, zoomed)); // the header inside, so the wheel, the keys and a finger on it scroll the drawer
  const live = make("p", "side-live visually-hidden", { role: "status" });
  dialog.classList.add("side-panel");
  dialog.setAttribute("aria-labelledby", heading.id);
  dialog.setAttribute("aria-describedby", line.id);
  dialog.replaceChildren(make("div", "side-edge", {}, make("div", "side-strip"), grip, expand), body, live);
  return { grip, expand, head, heading, line, close, zoomed, body, live };
}

/**
 * Wire the drawer `name`, headed `title`, into the empty `<dialog>` `dialog`
 * around `content`, with `art` beside the title if it is given. `button` toggles it (`wireButton` false: its owner does)
 * and `tab`, where it has one, opens it from the page's right edge.
 * `active()` says whether it is a drawer now (Needs you is a page in two of its
 * layouts); `escapes(modal, close)` whether Escape is its own now, over the page (`modal`) or docked, `close` being the × that names it; `returnTo()` is where focus goes when closed (×, Esc, outside);
 * `onOpen()`, `onShut(forGood, byButton)` (`forGood` false when shut for a
 * while, as Settings does) and `onLayout(anew)` (`anew`: the dialog was shut
 * and shown again, in another mode or not) run at those points. The api's
 * `line` is the header's one plain line, for the drawer to fill.
 * @part Side drawer: a list or a detail beside the wall, opened from the bar. Not: a question, a menu, or the phone's own sheets.
 * @draws button
 */
export function createSidePanel({
  name, title, dialog, content, art = null, button, tab = null, edge = createEdge(), returnTo = () => button,
  active = () => true, wireButton = true, escapes = (modal) => modal || dialog.contains(document.activeElement), onOpen = () => {}, onShut = () => {}, onLayout = () => {},
}) {
  const { grip, expand, head, heading, line, close, zoomed, body, live } = shell(dialog, name, title, content, art);
  const VIEW = STORE.view(name);
  const wide = matchMedia(`(min-width: ${DOCK_MIN_PX}px)`);
  const roomy = matchMedia(`(min-width: ${COVER + 1}px)`); // full screen is more than the drawer already is
  let view = "shut";
  let parted = null; // the view it had when its content became a page, to come back to
  let preview = null; // where a held drag would land
  let dragged = null; // the width a held drag shows, before it is anyone's to keep
  let width = clampWidth(edge.width, innerWidth);

  const docked = () => active() && view === "docked" && wide.matches;
  /** A row brought into view stops under the header, however many lines that has. Shut, it has no height to tell. */
  const measureHead = () => {
    if (head.offsetHeight) dialog.style.setProperty("--side-head", `${head.offsetHeight}px`);
  };

  function layout(anew = false) {
    const want = dragged ?? edge.width;
    width = clampWidth(want, innerWidth);
    const max = clampWidth(Infinity, innerWidth);
    const on = active();
    dialog.style.setProperty("--panel-w", `${width}px`);
    // The tab needs an edge to spare: none when inactive, on the phone, in a half-screen
    // window, or while another panel holds the edge.
    api.tabbed = Boolean(tab) && on && view === "shut" && wide.matches && !served && !edge.othersOpen(api);
    api.takes = docked() && preview !== "shut" ? width : 0;
    api.covers = on && view !== "shut" && dialog.dataset.mode !== "docked";
    api.fills = on && view !== "shut" && (preview ?? dialog.dataset.mode) === "full";
    if (tab) tab.hidden = !api.tabbed;
    if (on && preview) dialog.dataset.snap = preview;
    else delete dialog.dataset.snap;
    // Nothing to drag, or to expand to: a hidden control would drop the focus it has.
    if ([[grip, wide], [expand, roomy]].some(([part, fits]) => !fits.matches && part === document.activeElement)) heading.focus({ preventScroll: true });
    grip.hidden = !wide.matches;
    expand.hidden = !roomy.matches;
    grip.setAttribute("aria-valuemin", String(WIDTH.min));
    grip.setAttribute("aria-valuemax", String(max));
    grip.setAttribute("aria-valuenow", String(view === "full" ? max : width));
    if (view === "full") grip.setAttribute("aria-valuetext", "Full screen");
    else grip.removeAttribute("aria-valuetext");
    expand.setAttribute("aria-pressed", String(view === "full"));
    markKeys();
    if (on) button.setAttribute("aria-expanded", String(view !== "shut"));
    else if (!wireButton) button.removeAttribute("aria-expanded");
    edge.mark();
    onLayout(anew);
  }

  /** Say which button Escape presses now (#1129): full screen first, then ×, and neither while it is not this drawer's. */
  function markKeys() {
    const esc = view !== "shut" && escapes(dialog.matches(":modal"), close) ? keysTo("shut", "drawer") : [];
    const leaves = view === "full" && roomy.matches;
    wearKeys(expand, leaves ? esc : [], view === "full" ? "Leave full screen" : "Full screen");
    wearKeys(close, leaves ? [] : esc, "Close");
  }

  /** Where the focus of a shut panel goes: its tab while that shows. */
  const outside = () => (tab && !tab.hidden ? tab : returnTo());

  /** Show the panel in the mode the view and the window's width call for; `focus` as setView's. */
  function place(focus) {
    const before = document.activeElement;
    if (dialog.open) dialog.close();
    if (!active() || view === "shut") {
      delete dialog.dataset.mode;
      layout();
      return;
    }
    const mode = view === "full" ? "full" : wide.matches ? "docked" : "modal";
    dialog.dataset.mode = mode;
    if (mode === "docked") dialog.show();
    else dialog.showModal();
    layout(true);
    measureHead(); // now: what opens the drawer may bring a row into view before the observer runs
    // show() focuses the first control inside; a panel reopened at load
    // leaves focus where it was, and one over the page starts at its title.
    if (focus === true || (!focus && mode !== "docked")) heading.focus({ preventScroll: true });
    else if (focus) {
      focus.focus({ preventScroll: true });
      if (document.activeElement !== focus) heading.focus({ preventScroll: true }); // the edge, where there is none to drag
    } else if (dialog.contains(document.activeElement)) {
      if (before && !dialog.contains(before)) before.focus({ preventScroll: true });
      if (dialog.contains(document.activeElement)) document.activeElement.blur();
    }
  }

  /**
   * Shut, dock or fill the panel, and remember it unless `remember` is false
   * (Settings shuts it for a while). `focus`: true for the
   * title, an element to focus, or false to leave focus be; shutting moves
   * focus that was inside to the tab, or where the tab is hidden to
   * returnTo(). Opening shuts the edge's other panels. `quiet` (a shut by
   * another panel) moves no focus: the panel opening takes it.
   */
  function setView(next, focus = next !== "shut", { quiet = false, remember = true, byButton = false } = {}) {
    letGo?.(); // its edge in hand when a key or another drawer changes the view: that drag is over, and its release lands nowhere
    const had = dialog.contains(document.activeElement);
    const was = view;
    const replaces = edge.othersOpen(api);
    if (next !== "shut") edge.opening(api);
    view = next;
    parted = null;
    if (remember) store(VIEW, view);
    if (was === "shut" && view !== "shut") {
      dialog.classList.toggle("side-arrives", !quiet && !replaces); // it slides in when asked for: not in another's place, back from Settings or as the page loads
      onOpen();
    }
    place(view === "shut" ? false : focus);
    edge.changed(api);
    if (view !== "shut") return;
    if (focus instanceof HTMLElement) focus.focus();
    else if (had && !quiet) outside().focus();
    if (was !== "shut") onShut(remember, byButton);
  }

  /** The button's toggle: shut opens docked; open shuts, focus staying on the button. */
  const toggle = () => (view === "shut" ? setView("docked") : setView("shut", button, { byButton: true }));

  if (wireButton) button.addEventListener("click", toggle);
  tab?.addEventListener("click", () => setView("docked"));
  expand.addEventListener("click", () => setView(view === "full" ? "docked" : "full", expand));
  close.addEventListener("click", () => setView("shut", returnTo()));
  dialog.addEventListener("animationend", (e) => {
    if (e.target === dialog) dialog.classList.remove("side-arrives"); // a change of size is no arrival
  });
  // A modal closes itself on Esc; the docked panel shuts on it too, and full
  // steps back to docked (its keydown default, the modal's cancel, prevented).
  // The close event comes a task later, so one from a switch of mode finds
  // the dialog open again and is ignored.
  dialog.addEventListener("close", () => {
    if (view !== "shut" && active() && !dialog.open) setView("shut", focusLost() && returnTo());
  });
  dialog.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || e.defaultPrevented || view === "shut" || behind()) return;
    // In a window as narrow as the drawer, full screen looks no different: one Esc shuts it.
    if (view === "full" && roomy.matches) setView("docked");
    else if (!dialog.matches(":modal")) setView("shut", returnTo());
    else return;
    e.preventDefault();
    e.stopPropagation();
  });
  // The focus came or went, or a pointer is about to read them.
  for (const type of ["focusin", "pointerover"]) dialog.addEventListener(type, markKeys);
  dialog.addEventListener("focusout", () => queueMicrotask(markKeys));
  // A click outside lands on the dialog itself, never on its parts; so does the end of
  // a selection dragged out of it, which shuts nothing: the press began inside.
  let pressed = null;
  dialog.addEventListener("pointerdown", (e) => {
    pressed = e.target;
  });
  dialog.addEventListener("click", (e) => {
    if (e.target === dialog && pressed === dialog && dialog.dataset.mode === "modal") setView("shut", returnTo());
  });
  wide.addEventListener("change", () => {
    letGo?.(); // there is no edge to drag on the other side of it
    if (!active()) {
      layout();
      return;
    }
    const at = document.activeElement;
    place(dialog.contains(at) ? at : false);
    edge.changed(api);
  });
  addEventListener("resize", () => layout());
  // A key acts unless another dialog is in front: a modal keeps the focus
  // inside itself, so focus elsewhere means another. A panel on the same
  // edge does not count: opening this one shuts it.
  const behind = () => {
    const modal = document.querySelector("dialog:modal");
    return Boolean(modal) && !dialog.contains(document.activeElement) && !edge.holds(modal);
  };

  // A drag moves the panel once a frame and settles once, on release: the
  // wall's Auto measure skips the frames in between (`resizing`).
  let resizing = false;
  let letGo = null; // puts a held drag back where it began
  let frame = 0;
  grip.addEventListener("keydown", (e) => {
    const to = separatorKey(e.key, view, width, clampWidth(Infinity, innerWidth));
    if (!to) return;
    e.preventDefault();
    if (to.width !== width) edge.resizeTo(to.width);
    if (to.view !== view) setView(to.view, to.view === "shut" ? tab : grip);
  });
  grip.addEventListener("dblclick", () => {
    if (!wide.matches) return;
    if (view === "full") setView("docked", grip);
    edge.resizeTo(WIDTH.initial);
    edge.onResized();
  });
  grip.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    grip.setPointerCapture(e.pointerId);
    resizing = true;
    const had = dialog.contains(document.activeElement);
    // The edge keeps the distance it was taken hold of at, so it does not jump to the pointer, and a press alone moves nothing.
    let x = e.clientX;
    const off = view === "full" ? 0 : x - (document.documentElement.clientWidth - width);
    const reach = () => document.documentElement.clientWidth - x + off;
    const move = (m) => {
      x = m.clientX;
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        preview = snap(reach(), innerWidth);
        dragged = preview === "docked" ? clampWidth(reach(), innerWidth) : null; // a drag that snaps keeps the width, as VS Code keeps a snapped view's size
        layout();
      });
    };
    // Released, the drag lands; cancelled or its capture lost, it puts the panel back.
    const end = (land) => {
      grip.removeEventListener("pointermove", move);
      grip.removeEventListener("pointerup", done);
      grip.removeEventListener("pointercancel", undo);
      grip.removeEventListener("lostpointercapture", undo);
      removeEventListener("keydown", escape, { capture: true });
      cancelAnimationFrame(frame);
      frame = 0;
      letGo = null;
      resizing = false;
      preview = null;
      dragged = null;
      const to = land ? snap(reach(), innerWidth) : view;
      if (to === "docked" && land) edge.resizeTo(reach());
      // A modal's focus would drop to the page as it docks; it stays on the separator.
      // Shut, the separator goes with the panel, so the focus moves to the tab once it shows.
      if (to !== view) {
        setView(to, to !== "shut" && had ? grip : false);
        if (to === "shut" && had) outside().focus();
      }
      else layout();
      edge.onResized();
    };
    const done = () => end(x !== e.clientX);
    const undo = () => end(false);
    // Escape takes the drag back and does nothing else, wherever the focus is.
    const escape = (k) => {
      if (k.key !== "Escape") return;
      k.preventDefault();
      k.stopPropagation();
      undo();
    };
    letGo = undo;
    addEventListener("keydown", escape, { capture: true });
    grip.addEventListener("pointermove", move);
    grip.addEventListener("pointerup", done);
    grip.addEventListener("pointercancel", undo);
    grip.addEventListener("lostpointercapture", undo);
    e.preventDefault();
  });

  const announce = (text) => {
    live.textContent = "";
    setTimeout(() => {
      live.textContent = text;
    }, 50);
  };

  // Text size: the content only, by CSS zoom, so tables and buttons grow with the words.
  // The setting is every drawer's (Settings); the keys act on the one that is open.
  function showText() {
    // Keep the reader's place: the same share of the way down.
    const range = () => body.scrollHeight - body.clientHeight;
    const share = range() > 0 ? body.scrollTop / range() : 0;
    zoomed.style.zoom = String(edge.textSize);
    dialog.style.setProperty("--side-text", String(edge.textSize));
    body.scrollTop = share * range();
  }
  function stepTo(size) {
    if (size === edge.textSize) return;
    edge.setText(size);
    announce(`Text ${Math.round(size * 100)}%`);
  }
  // The keys act while the panel is open, unless another dialog is in front of it.
  addEventListener("keydown", (e) => {
    const by = textKey(e);
    if (by === null || !active() || view === "shut" || behind()) return;
    e.preventDefault();
    stepTo(by === 0 ? 1 : stepText(edge.textSize, by));
  });
  // Ctrl+wheel over the panel (not the page around it), a notch a step; touchpad pinches add up to one.
  let wheel = null;
  dialog.addEventListener(
    "wheel",
    (e) => {
      if (!e.ctrlKey || e.target === dialog) return; // the target is the dialog itself over what it dims
      e.preventDefault();
      const turn = wheelStep(wheel, wheelPixels(e.deltaY, e.deltaMode), e.timeStamp);
      wheel = turn.state;
      if (turn.steps) stepTo(stepText(edge.textSize, turn.steps));
    },
    { passive: false },
  );
  showText();
  new ResizeObserver(measureHead).observe(head);

  const api = {
    dialog,
    title: heading,
    /** The header's one plain line. */
    line,
    /** What layout() last found: whether the tab shows, the px a docked panel takes from the page, whether it lies over the page, and whether it fills the window. */
    tabbed: false,
    takes: 0,
    covers: false,
    fills: false,
    layout: () => layout(),
    /** What `escapes()` says changed. */
    markKeys,
    showText,
    /**
     * Open as it was left, at the page's start (the edge calls it once all are wired). Only where it docks:
     * over the page it would hide the wall at launch, so a narrow start keeps the stored view for a wide one.
     * The phone has no button to open a panel, so it never starts one open.
     */
    start() {
      const left = parseView(stored(VIEW));
      if (left === "shut" || view !== "shut" || !active() || !wide.matches || served || edge.othersOpen(api)) return;
      if (!edge.held) api.restore(left);
      else if (!edge.waits) edge.later(api, left, false); // the page started on Settings
    },
    /** Shut by another panel opening, or for a while (`remember` false: kept as it was for the next start): no focus moves. */
    shut: (remember = true) => setView("shut", false, { quiet: true, remember }),
    /** Back to `to` after a shut that was not remembered, moving no focus; `remember` where someone asked for it meanwhile. A page by now, it keeps that for when it is a drawer again. */
    restore(to, remember = false) {
      if (active()) setView(to, false, { quiet: true, remember });
      else parted = to;
    },
    /** shut, docked or full. */
    get view() {
      return view;
    },
    /** Open docked (or over the page when narrow) if shut; an open panel keeps its view and focuses `focus` if given. While Settings holds the edge, it opens once that lets go. */
    open(focus = true) {
      if (!active()) return;
      if (edge.held) edge.later(api, parted ?? "docked");
      else if (view === "shut") setView(parted ?? "docked", focus);
      else if (focus === true) heading.focus();
      else if (focus instanceof HTMLElement) focus.focus();
    },
    /** Step back from full screen, the focus staying where it is. */
    dock() {
      if (view === "full") setView("docked", dialog.contains(document.activeElement) ? document.activeElement : false);
    },
    /** Close the panel and move focus to `focus` (defaults to `returnTo()`). */
    close(focus = returnTo()) {
      if (view !== "shut") setView("shut", focus);
    },
    /** Its content was closed while it stood as a page: the drawer starts shut next time. */
    forget() {
      parted = null;
      store(VIEW, "shut");
    },
    /** Re-sync after `active()` changes (e.g. layout switch in Settings). */
    sync() {
      if (!active() && view !== "shut") {
        parted = view;
        view = "shut";
        place(false);
      } else layout();
      edge.changed(api);
    },
    /** The docked panel's width in px; 0 while it is closed or over the page. */
    dockedWidth: () => (docked() ? width : 0),
    /** True while the separator is being dragged. */
    get resizing() {
      return resizing;
    },
    get isOpen() {
      return active() && view !== "shut";
    },
  };
  edge.join(api);
  layout();
  edge.changed(api);
  return api;
}
