// The keys every menu on the wall answers (ARIA APG's menu and menu button
// patterns), and the bar's buttons that open one: More and New session.

import { usable } from "./dom.js";

/** `menu`'s items in order, less those hidden or in a hidden group. */
export const menuItems = (menu) => [...menu.querySelectorAll('[role^="menuitem"]')].filter((i) => !i.closest("[hidden]"));

/** Focus `menu`'s first item, or its last. */
export function enterMenu(menu, last = false) {
  menuItems(menu).at(last ? -1 : 0).focus();
}

// A held Enter clicks again at every repeat: in the menu or on its button only the first press counts, else one hold
// would go through the End question and back to Interrupt.
export const heldEnter = (e) => e.repeat && e.key === "Enter";

/**
 * Arrows walk `menu`'s items and wrap, Home and End go to the ends, Escape shuts it with the focus back on its button,
 * and Tab shuts it and moves on. `close(refocus)` shuts it.
 * @part Menu's keys: a `role="menu"` list of actions under a button; you write its `role="menuitem"` buttons. Not: a choice that stays on screen.
 */
export function wireMenuKeys(menu, close) {
  menu.addEventListener("keydown", (e) => {
    if (heldEnter(e)) e.preventDefault();
    const items = menuItems(menu);
    const at = items.indexOf(document.activeElement);
    const to = { ArrowDown: (at + 1) % items.length, ArrowUp: (at - 1 + items.length) % items.length, Home: 0, End: items.length - 1 }[e.key];
    if (to !== undefined) items[to].focus();
    else if (e.key === "Tab") {
      // APG: Tab closes the menu and moves on. The menu sits away from its button, so focus goes back there
      // first and the browser's own Tab step leaves from it.
      close(true);
      return;
    } else if (e.key === "Escape") close(true);
    else return;
    e.preventDefault();
    e.stopPropagation();
  });
}

const EDGE = 8; // px kept clear between a menu and the window's edge
const DROP = 6; // px between a button and its menu

/**
 * Wire `button` to `menu`, which opens under it: a click opens and shuts it, an arrow key on the button opens it at its
 * first or last item, and the item under the pointer is the one the keyboard is on, so one is marked at a time. `draw()`
 * fills it before it shows. `pick(item, close)` does what an item says; one that is off does nothing. `backs()` take the
 * focus when the button has gone. `end`: the menu's right edge is in line with the button's, not its left. Returns { open(last), close(refocus), has(node), shown }.
 * @part Menu button: a button in the bar and the list of actions it opens. Not: a card's own menu, which stays inside its card, or a drawer.
 */
export function createMenuButton({ button, menu, draw, pick, backs = () => [], end = false }) {
  const close = (refocus) => {
    if (menu.hidden) return;
    const held = menu.contains(document.activeElement);
    menu.hidden = true;
    button.setAttribute("aria-expanded", "false");
    if (refocus || held) [button, ...backs()].find(usable)?.focus({ preventScroll: true });
  };
  const open = (last = false) => {
    if (button.getAttribute("aria-disabled") === "true") return;
    draw();
    menu.hidden = false;
    button.setAttribute("aria-expanded", "true");
    const at = button.getBoundingClientRect();
    const top = at.bottom + DROP;
    const wide = document.documentElement.clientWidth; // with no scrollbar: what `right` is counted from
    Object.assign(menu.style, end ? { left: "auto", right: `${Math.max(EDGE, Math.min(wide - at.right, wide - menu.offsetWidth - EDGE))}px` } : { left: `${Math.max(EDGE, Math.min(at.left, innerWidth - menu.offsetWidth - EDGE))}px` });
    Object.assign(menu.style, { top: `${top}px`, maxHeight: `${innerHeight - top - EDGE}px` });
    menu.scrollTop = 0;
    enterMenu(menu, last);
  };
  button.addEventListener("click", () => (menu.hidden ? open() : close(true)));
  button.addEventListener("keydown", (e) => {
    if (heldEnter(e)) e.preventDefault();
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    open(e.key === "ArrowUp");
  });
  wireMenuKeys(menu, close);
  const itemOf = (e) => e.target.closest("[role^='menuitem']");
  menu.addEventListener("pointermove", (e) => {
    const item = itemOf(e);
    if (item && item !== document.activeElement) item.focus({ preventScroll: true });
  });
  menu.addEventListener("click", (e) => {
    const item = itemOf(e);
    if (item && item.getAttribute("aria-disabled") !== "true") pick(item, close);
  });
  return { open, close, has: (node) => menu.contains(node) || button.contains(node), get shown() { return !menu.hidden; } };
}
