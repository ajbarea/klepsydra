// Split mode (Windows): the wall on the left half of its monitor's work area,
// the fleet terminal on the right. The app places both windows and remembers
// the choice; this wires the wall's toggle to it. Free of the DOM so it can be
// unit tested with stand-ins.
import { press } from "./dom.js";
import { setTip } from "./tips.js";

/** The toggle's name, the same pressed or not (a toggle button's state is aria-pressed). */
export const SPLIT_LABEL = "Split with terminal";

/** What the app says Split is, and the toggle's tooltip then. A split not made yet is chosen all the same. */
const TIPS = {
  off: SPLIT_LABEL,
  on: SPLIT_LABEL,
  trying: "Split is on, and is made as soon as both windows can move. Click to turn it off.",
  waiting: "Split is on, but could not be made yet. Click to try again.",
};

/**
 * Wire `button` (a toggle button) and its `note` to the app's split commands
 * through `invoke`. Hidden unless `app` and get_split_mode answers, which it
 * does only on Windows, making a saved split. Through `follow` the app says
 * what Split is, at once and as it changes: pressed only while the split
 * stands. A click turns it off, or on; while it waits, a click tries again. The
 * note says only what went wrong with a click.
 */
export function wireSplit({ button, note, invoke, app, follow }) {
  button.hidden = true;
  let mode = "off";
  const show = (now) => {
    mode = now;
    button.dataset.split = mode;
    button.setAttribute("aria-pressed", String(mode === "on"));
    // The word it shows then is in its name too (WCAG 2.5.3).
    button.setAttribute("aria-label", mode === "waiting" ? `${SPLIT_LABEL}, waiting` : SPLIT_LABEL);
    setTip(button, TIPS[mode]);
  };
  show("off");
  if (!app) return Promise.resolve();
  button.addEventListener("click", () => press(button, note, () => invoke("set_split_mode", { on: mode === "off" || mode === "waiting" })));
  return invoke("get_split_mode").then(
    () => {
      button.hidden = false;
      follow("split_subscribe", (said) => {
        if (Object.hasOwn(TIPS, said?.split ?? "")) show(said.split);
      }).catch(() => {});
    },
    () => {},
  );
}
