// The app's tooltip (#1127): one box for the whole page and one set of listeners. An element only says its words
// (setTip) and wears its key (keys.js wearKeys). Text that its line or its box cuts short needs no call: it is said whole.
// The look and the place are tips.css alone.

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
 * @part Tooltip: what a button or an icon is or does, on hover and on focus. Not: text that is cut off, which it says whole by itself; a status or an error, which must stand on the page; or Streams' card.
 */
export function setTip(el, words, { named = false } = {}) {
  put(el, "data-tip", words);
  const name = el.getAttribute("aria-label") ?? el.textContent ?? "";
  put(el, "aria-description", named || name.includes(words) ? "" : words);
}

/** What can be pressed: with the focus, it says a label of its own that is cut. */
const PRESSED = "button, a[href], summary, [role=button]";

/** Keys that move the focus themselves: along a group of choices, a menu or a list. Tab counts until another input comes. */
const MOVES = /^(Arrow(Up|Down|Left|Right)|Home|End)$/;

/**
 * Wire the page's tooltip, once. It shows (WCAG 1.4.13)
 * - while a mouse or pen rests on an element that has one, after TIP_HOVER_MS, and on the tip itself. The pointer has
 *   to move there: a button that a new layout slides under it names nothing, nor does one a drag passes;
 * - from when Tab or an arrow key brings the focus to one until that focus leaves, in place of a hover's. Focus that a
 *   click or a script brought names nothing.
 * Text that the page cuts short (an ellipsis, or a clamp on its lines) and that has no tip of its own is said whole the same
 * way, and only while it is cut. Text in several parts of one line is one text under a `data-tip-whole`; its tip stands at
 * the part the pointer is on, as the whole may have no box of its own.
 * The tip lies over other buttons, so it takes no press: that goes to what is under it, as with the browser's own.
 * A press hides it, and so does scrolling its element out of sight, a panel that opens over it, and Escape, which does
 * nothing else then, unless the tip names Escape as its button's key: that key keeps its word (#1129). Every other key
 * works as with no tip.
 * Returns `shown`, the element whose tip shows, and `watch(fn)`, called as that changes.
 */
export function wireTips(doc = document, win = doc.defaultView) {
  let over = null; // what the pointer is on
  let hovered = null; // what it has rested on
  let focused = null; // what the keyboard brought the focus to
  let shown = null;
  let mover = null; // the key that may be moving the focus, until another input: a press, another key, a hover that shows
  let timer = 0;
  let at = { x: 0, y: 0 }; // the pointer
  let held = false; // it is on the tip
  let stood = { x: 0, y: 0 }; // the middle of the element it shows for, as it came
  const told = new Set();

  const box = doc.createElement("div");
  box.className = "tip-box";
  box.popover = "manual";
  box.setAttribute("aria-hidden", "true"); // a screen reader has the element's own name and description
  const words = doc.createElement("span");
  const cap = doc.createElement("kbd"); // the key keys.js put on the element, none of its own
  box.append(words, cap);

  /** The whole text that `el` is, or is a part of. */
  const textOf = (el) => el.closest("[data-tip-whole]") ?? el;
  const parts = (text) => (text.hasAttribute("data-tip-whole") ? [...text.children] : [text]);
  /** How the page's style would cut `el`'s text: at the end of its line, or after some lines; null where it would not. */
  const cuts = (el) => {
    const s = win.getComputedStyle(el);
    return s.overflowX === "visible" ? null : s.webkitLineClamp !== "none" ? "lines" : s.textOverflow !== "clip" ? "end" : null;
  };
  /** Whether it does now. A low letter can hang a few pixels out of its line; a line that is hidden is more. */
  const isCut = (el) => parts(textOf(el)).some((p) => {
    const wide = p.scrollWidth - p.clientWidth;
    const high = p.scrollHeight - p.clientHeight;
    if ((wide <= 0 && high <= 6) || p.clientWidth <= 1) return false;
    const how = cuts(p);
    return how === "lines" || (how === "end" && wide > 0);
  });
  /** What `el`'s tip says: its own words, else its text while that is cut, or the first text cut in a button that opens no card of its own. */
  function wordsOf(el) {
    if (el.dataset.tip) return el.dataset.tip;
    const cut = [el, ...(el.matches(PRESSED) && el.dataset.ownCard === undefined ? el.querySelectorAll("*") : [])].find(isCut);
    return cut ? textOf(cut).textContent.trim() : "";
  }
  /** What at `node` may have a tip: what has words, else the text there that the page's style would cut. */
  function tipOf(node) {
    if (!node?.closest) return null;
    const said = node.closest("[data-tip]");
    if (said) return said;
    const whole = node.closest("[data-tip-whole]");
    if (whole) return parts(whole).find((p) => p.contains(node)) ?? whole;
    let el = node;
    while (el && !cuts(el)) el = el.parentElement;
    return el;
  }
  const inside = (r, { x, y }) => x >= r.left && x <= r.right && y >= r.top && y <= r.bottom;
  /** Whether the pointer is on the tip, or on the way there from its element, on whichever side it stands. */
  function onTip() {
    if (!shown) return false;
    const [b, s] = [box, shown].map((el) => el.getBoundingClientRect());
    return inside({ left: b.left, right: b.right, top: Math.min(b.top, s.bottom), bottom: Math.max(b.bottom, s.top) }, at)
      || inside({ left: Math.min(b.left, s.right), right: Math.max(b.right, s.left), top: b.top, bottom: b.bottom }, at);
  }
  /** What the pointer is on. While the cards change places the browser says the whole page, wherever it is. */
  const under = (target) => (target === doc.documentElement && over?.isConnected && inside(over.getBoundingClientRect(), at) ? over : tipOf(target));
  const stands = (el) => el.isConnected && Boolean(wordsOf(el)) && el.checkVisibility();

  function fill() {
    const { tipKey = "" } = shown.dataset;
    const tip = wordsOf(shown);
    box.classList.toggle("is-text", !shown.dataset.tip);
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
    before?.removeAttribute("data-tip-on");
    if (box.isConnected) box.hidePopover();
    sight.disconnect();
    shown = next;
    if (shown) {
      shown.setAttribute("data-tip-on", ""); // no class: those are the page's own to read and to write
      const r = shown.getBoundingClientRect();
      stood = { x: r.x + r.width / 2, y: r.y + r.height / 2 };
      fill();
      if (!before) doc.body.append(box);
      box.classList.toggle("is-next", Boolean(before)); // from one to the next it does not fade in again
      let source = shown;
      while (source.ownerSVGElement !== undefined) source = source.parentElement; // a drawing cannot be a popover's source
      box.showPopover({ source });
      sight.observe(shown);
      if (!before) redraws.observe(doc.documentElement, { subtree: true, childList: true, attributes: true, attributeFilter: ["hidden", "open", "data-tip", "data-tip-key"] });
    } else {
      box.remove();
      redraws.disconnect();
    }
    for (const fn of told) fn();
  }

  // Scrolled out of sight, a tip would still have the next Escape.
  const sight = new win.IntersectionObserver((all) => all.at(-1).isIntersecting || hush());

  // The page changed while a tip shows: new words are said at once, an element drawn anew under the pointer keeps the
  // tip up, and one that went, or that a dialog now lies over, takes it along.
  const redraws = new win.MutationObserver((changes) => {
    if (changes.some((c) => c.attributeName === "open" && c.target.matches("dialog:modal") && !c.target.contains(shown))) return hush();
    if (changes.some((c) => c.attributeName === "hidden" && c.target.matches("[role='menu']:not([hidden])"))) return hush(); // so has a menu
    if (focused && !stands(focused)) focused = null;
    if (hovered && !stands(hovered)) {
      const said = words.textContent;
      const place = held ? stood : at; // on the tip, the pointer holds what stands where its element stood
      const now = tipOf(doc.elementFromPoint(place.x, place.y));
      hovered = null;
      if (now && wordsOf(now) === said) {
        clearTimeout(timer);
        hovered = over = now;
      } else if (now !== over) rest(null);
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
      hovered = el && stands(el) ? el : null; // it may have gone, or lost its words, meanwhile
      if (hovered) mover = null; // a redraw that gives a button its focus back takes nothing from the pointer
      paint();
    }, hovered ? TIP_NEAR_MS : TIP_HOVER_MS);
  }
  /** Hide it; the pointer has to come again. */
  function hush() {
    clearTimeout(timer);
    held = false;
    hovered = null;
    focused = null;
    paint();
  }

  doc.addEventListener("pointermove", (e) => {
    if (e.pointerType === "touch" || e.buttons) return; // a tap and a drag name nothing
    at = { x: e.clientX, y: e.clientY };
    held = onTip();
    if (!held) return rest(under(e.target));
    clearTimeout(timer);
    over = hovered = shown;
    mover = null;
  }, { passive: true });
  // Something else is under the pointer. A move says next what it rests on; with none, the page moved, not the pointer.
  doc.addEventListener("pointerover", (e) => {
    if (e.pointerType !== "touch" && !held && under(e.target) !== over) rest(null);
  });
  doc.addEventListener("pointerout", (e) => {
    if (e.relatedTarget) return;
    held = false; // out of the window
    at = { x: -1, y: -1 };
    rest(null);
  });
  doc.addEventListener("pointerdown", (e) => {
    mover = null;
    hush();
    if (e.pointerType !== "touch") over = tipOf(e.target); // what it pressed, which may have lain under the tip
  }, true);
  // A popover's panel comes to lie over it: the next Escape is the panel's. A dialog says this too, one docked beside
  // the page as well, which takes nothing away; one over the page is `redraws`' to see.
  doc.addEventListener("beforetoggle", (e) => {
    if (e.newState === "open" && e.target.popover && e.target !== box) hush();
  }, true);
  doc.addEventListener("focusin", (e) => {
    focused = mover && (e.target.dataset?.tip || (e.target.matches(PRESSED) && wordsOf(e.target))) ? e.target : null;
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
