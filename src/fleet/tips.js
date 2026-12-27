// The app's tooltip (#1127): one box for the whole page and one set of listeners. An element only says its words
// (setTip) and wears its key (keys.js wearKeys). The look and the place are tips.css alone.

/** A hover waits this long before it says anything, so a pointer passing over shows nothing. */
export const TIP_HOVER_MS = 400;
/** While a tip shows, the pointer may be this long off its element: on the way to the tip, or to the next button. */
export const TIP_NEAR_MS = 120;

const put = (el, name, value) => {
  // Written only when it changes: a wall that repaints every second leaves the page alone.
  if ((el.getAttribute(name) ?? "") === (value || "")) return;
  if (value) el.setAttribute(name, value);
  else el.removeAttribute(name);
};

/**
 * Say `words` in `el`'s tooltip; none takes it away. What they add to its name, a screen reader hears as its
 * description, so set the name first; `named`: the name says the same in other words.
 * @part Tooltip: what a button or an icon is or does, on hover and on focus. Not: a status or an error, which must stand on the page, or Streams' card.
 */
export function setTip(el, words, { named = false } = {}) {
  put(el, "data-tip", words);
  const name = el.getAttribute("aria-label") ?? el.textContent ?? "";
  put(el, "aria-description", named || words === name.trim() ? "" : words);
}

/** Keys that move the focus themselves: along a group of choices, a menu or a list. Tab counts until another input comes. */
const MOVES = /^(Arrow(Up|Down|Left|Right)|Home|End)$/;

/**
 * Wire the page's tooltip, once. It shows (WCAG 1.4.13)
 * - while a mouse or pen rests on an element that has one, after TIP_HOVER_MS, and on the tip itself. The pointer has
 *   to move there: a button that a new layout slides under it names nothing;
 * - from when Tab or an arrow key brings the focus to one until that focus leaves, in place of a hover's. Focus that a
 *   click or a script brought names nothing.
 * A press hides it, and so does Escape, which does nothing else then, unless the tip names Escape as its button's
 * key: that key keeps its word (#1129). Every other key works as with no tip.
 * Returns `shown`, the element whose tip shows, and `watch(fn)`, called as that changes.
 */
export function wireTips(doc = document, win = doc.defaultView) {
  let over = null; // what the pointer is on
  let hovered = null; // what it has rested on
  let focused = null; // what the keyboard brought the focus to
  let shown = null;
  let mover = null; // the key that may be moving the focus
  let timer = 0;
  let at = { x: 0, y: 0 }; // the pointer
  let stood = { x: 0, y: 0 }; // the middle of the element it shows for, as it came
  const told = new Set();

  const box = doc.createElement("div");
  box.className = "tip-box";
  box.popover = "manual";
  box.setAttribute("aria-hidden", "true"); // a screen reader has the element's own name and description
  const words = doc.createElement("span");
  const cap = doc.createElement("kbd"); // the key keys.js put on the element, none of its own
  box.append(words, cap);

  const tipOf = (node) => node?.closest?.("[data-tip]") ?? null;
  const stands = (el) => el.isConnected && Boolean(el.dataset.tip) && el.checkVisibility();

  function fill() {
    const { tip, tipKey = "" } = shown.dataset;
    if (words.textContent !== tip) words.textContent = tip;
    if (cap.textContent !== tipKey) cap.textContent = tipKey;
    if (cap.hidden === Boolean(tipKey)) cap.hidden = !tipKey; // the same again would be a change to `redraws`, without end
  }

  function paint() {
    const next = hovered ?? focused;
    if (next === shown) {
      if (shown) fill();
      return;
    }
    const before = shown;
    before?.classList.remove("tip-on");
    if (box.isConnected) box.hidePopover();
    shown = next;
    if (shown) {
      shown.classList.add("tip-on");
      const r = shown.getBoundingClientRect();
      stood = { x: r.x + r.width / 2, y: r.y + r.height / 2 };
      fill();
      // Under a modal dialog the rest of the page takes no pointer, so the tip stands in that dialog; in a popover,
      // outside of which a press shuts it, in that.
      const home = shown.closest("dialog:modal, [popover]") ?? doc.body;
      if (box.parentNode !== home) home.append(box);
      box.classList.toggle("is-next", Boolean(before)); // from one to the next it does not fade in again
      box.showPopover({ source: shown });
      if (!before) redraws.observe(doc.documentElement, { subtree: true, childList: true, attributes: true, attributeFilter: ["hidden", "open", "data-tip", "data-tip-key"] });
    } else {
      box.remove();
      redraws.disconnect();
    }
    for (const fn of told) fn();
  }

  // The page changed while a tip shows: new words are said at once, an element drawn anew under the pointer keeps the
  // tip up, and one that went, or that a dialog now lies over, takes it along.
  const redraws = new win.MutationObserver((changes) => {
    if (changes.some((c) => c.attributeName === "open" && c.target.matches("dialog:modal") && !c.target.contains(shown))) return hush();
    if (focused && !stands(focused)) focused = null;
    if (hovered && !stands(hovered)) {
      const said = hovered.dataset.tip;
      const under = doc.elementFromPoint(at.x, at.y);
      const now = tipOf(box.contains(under) ? doc.elementFromPoint(stood.x, stood.y) : under); // on the tip, the pointer holds what stands where its element stood
      hovered = null;
      if (now?.dataset.tip === said) hovered = over = now;
      else rest(now);
    }
    paint();
  });

  /** The pointer is on `el` now, or on nothing that has a tip. */
  function rest(el) {
    if (el === over) return;
    over = el;
    clearTimeout(timer);
    if (el === hovered) return; // back in time
    timer = setTimeout(() => {
      hovered = el;
      paint();
    }, hovered ? TIP_NEAR_MS : TIP_HOVER_MS);
  }
  /** Hide it; the pointer has to come again. */
  function hush() {
    clearTimeout(timer);
    hovered = null;
    focused = null;
    paint();
  }

  doc.addEventListener("pointermove", (e) => {
    if (e.pointerType === "touch") return; // a tap names nothing
    at = { x: e.clientX, y: e.clientY };
    if (!box.contains(e.target)) rest(tipOf(e.target));
    else if (shown) {
      clearTimeout(timer);
      over = hovered = shown;
    }
  }, { passive: true });
  // Something else is under the pointer. A move says next what it rests on; with none, the page moved, not the pointer.
  doc.addEventListener("pointerover", (e) => {
    if (e.pointerType !== "touch" && !box.contains(e.target) && tipOf(e.target) !== over) rest(null);
  });
  doc.addEventListener("pointerout", (e) => {
    if (!e.relatedTarget) rest(null); // out of the window
  });
  doc.addEventListener("pointerdown", (e) => {
    mover = null;
    if (!box.contains(e.target)) hush();
  }, true);
  doc.addEventListener("focusin", (e) => {
    focused = mover && e.target.dataset?.tip ? e.target : null;
    if (focused) {
      clearTimeout(timer);
      hovered = null; // the last to come is the one that shows
    }
    paint();
  });
  doc.addEventListener("focusout", (e) => {
    if (focused !== e.target) return;
    focused = null;
    paint();
  });
  // First of all the page's handlers, so an Escape spent here reaches no other, a dialog's own included.
  win.addEventListener("keydown", (e) => {
    mover = e.key === "Tab" || MOVES.test(e.key) ? e.key : null;
    if (e.key !== "Escape" || !shown || e.ctrlKey || e.metaKey || e.altKey) return;
    const named = shown.getAttribute("aria-keyshortcuts")?.split(" ").includes("Escape");
    hush();
    if (named) return;
    e.preventDefault();
    e.stopImmediatePropagation();
  }, true);
  win.addEventListener("keyup", () => {
    if (mover !== "Tab") mover = null; // an arrow moves the focus as it goes down, or not at all
  }, true);

  return {
    get shown() {
      return shown;
    },
    watch: (fn) => void told.add(fn),
  };
}
