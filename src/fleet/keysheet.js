// The "?" sheet: every shortcut, those of the view on screen first (keys.js keySheet).
import { keySheet } from "./keys.js";

const make = (tag, className, ...kids) => {
  const el = document.createElement(tag);
  if (className) el.className = className;
  el.append(...kids);
  return el;
};

const capsIn = (keys) => keys.map((caps) => make("span", "ks-key", ...caps.map((c) => make("kbd", "", c))));

function groupIn(group, here) {
  const list = make("dl", "ks-rows");
  for (const { does, keys } of group.rows) list.append(make("div", "ks-row", make("dt", "", ...capsIn(keys)), make("dd", "", does)));
  const head = make("h3", "", group.name);
  if (here) head.append(" ", make("span", "ks-here", "on screen now"));
  return make("section", here ? "ks-group is-here" : "ks-group", head, list);
}

/**
 * Wire the sheet into `dialog`, a modal with a `.ks-groups` box. `now()` says what is on screen: `{ view, ...}`, as
 * keySheet takes them. Returns `open()`. The browser gives the focus back to what had it as the dialog shuts.
 */
export function createKeySheet({ dialog, now }) {
  const box = dialog.querySelector(".ks-groups");
  dialog.addEventListener("keydown", (e) => {
    if (e.key !== "?" || e.repeat) return;
    e.preventDefault();
    e.stopPropagation(); // the page's "?" would open it again
    dialog.close();
  });
  return {
    open() {
      if (dialog.open) return;
      const { view, ...at } = now();
      box.replaceChildren(...keySheet(view, at).map((g) => groupIn(g, g.view === view)));
      dialog.showModal();
      box.parentElement.scrollTop = 0;
    },
  };
}
