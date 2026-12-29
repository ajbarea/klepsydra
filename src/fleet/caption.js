// The fleet window's own title bar in the app on Windows (#1051, caption.rs): the page draws Minimize,
// Maximize and Close; a window of the app's lies over them, answers the pointer and says what they look like.
// Their clicks land here only from the keyboard, a screen reader, or where that window could not be made.

import { setTip } from "./tips.js";

/** What a look from the app makes of the three buttons: `{ name: { over, down } }` and Maximize's own words. */
export function looks({ over = null, down = false, maximized = false } = {}) {
  const at = (name) => ({ over: over === name, down: over === name && down });
  return { minimize: at("minimize"), maximize: at("maximize"), close: at("close"), words: maximized ? "Restore" : "Maximize", maximized: Boolean(maximized) };
}

/** Wire the buttons in `box`: `follow` and `invoke` reach the app (ipc.js), `failed(err)` hears a press that did nothing. */
export function wireCaption({ box, follow, invoke, failed, win = window }) {
  const buttons = Object.fromEntries([...box.querySelectorAll("[data-caption]")].map((b) => [b.dataset.caption, b]));
  const show = (message) => {
    const look = looks(message ?? undefined);
    for (const [name, b] of Object.entries(buttons)) {
      b.classList.toggle("over", look[name].over);
      b.classList.toggle("down", look[name].down);
    }
    buttons.maximize.setAttribute("aria-label", look.words);
    setTip(buttons.maximize, look.words);
    box.classList.toggle("maximized", look.maximized);
  };
  show();
  box.addEventListener("click", (e) => {
    const b = e.target.closest("[data-caption]");
    if (b) invoke("caption_press", { button: b.dataset.caption }).catch(failed);
  });
  // The scale holds the monitor's own and Windows' text size: a change of either resizes the page, and so
  // does the width that decides whether the bar is one row, which the buttons are as tall as. A scrollbar
  // stands between them and the window's edge, and comes and goes with the cards.
  let told = "";
  const place = () => {
    const scale = win.devicePixelRatio;
    const height = box.offsetHeight;
    const right = win.innerWidth - win.document.documentElement.clientWidth;
    if (`${scale} ${height} ${right}` === told) return;
    const now = `${scale} ${height} ${right}`;
    told = now;
    invoke("caption_place", { scale, height, right }).catch((err) => {
      if (told === now) told = ""; // not taken: said again with the next resize
      failed(err);
    });
  };
  win.addEventListener("resize", place);
  const lit = () => box.classList.toggle("asleep", !win.document.hasFocus());
  win.addEventListener("focus", lit);
  win.addEventListener("blur", lit);
  lit();
  // Their place goes once the app has the buttons, which it has once it follows.
  return follow("caption_subscribe", show).finally(() => {
    place(); // said even where the app could not be followed: a click must land on the button it is on
    const sizes = new win.ResizeObserver(place);
    sizes.observe(win.document.documentElement); // a scrollbar resizes no window
    sizes.observe(box); // nor does Compact's slim bar, with buttons as tall as itself (wall.css)
  });
}
