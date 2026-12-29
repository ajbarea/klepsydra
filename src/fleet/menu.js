// The keys every menu on the wall answers (ARIA APG's menu and menu button
// patterns): a card's session menu and the Timeline's More.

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
