// Whether the wall rests its motion (the idle loops, the clock, the backdrop):
// its page hidden (closed or minimized), the hidden box open over it (stillpool.js),
// or, in the app, the wall covered by other windows (src-tauri occlusion.rs). Covered, the page keeps painting,
// since Windows may still show it (a taskbar thumbnail, Alt+Tab), but no one
// sees it move. A change of either fires "visibilitychange" or "restchange".

let covered = false;
let behind = false;

/** Whether other windows cover the wall now. */
export const isCovered = () => covered;

/** Whether the wall's motion rests now. */
export const resting = (doc = document) => doc.hidden || covered || behind;

/** The app says whether the wall is covered; a change fires "restchange" on `doc`. */
export function setCovered(on, doc = document) {
  if (covered === Boolean(on)) return;
  covered = Boolean(on);
  doc.dispatchEvent(new Event("restchange"));
}

/** The hidden box opened over the whole wall, or shut again; a change fires "restchange" on `doc`. */
export function setBehind(on, doc = document) {
  if (behind === on) return;
  behind = on;
  doc.dispatchEvent(new Event("restchange"));
}
