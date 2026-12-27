// The handle between two panes: the edge of a side drawer, and the line between the figure and the words of the session
// view (#1171). It is WAI-ARIA's window splitter (www.w3.org/WAI/ARIA/apg/patterns/windowsplitter): a separator that takes
// the focus and says where it stands. It knows a pointer's drag and nothing of what it moves; its owner has the sizes.
// Its look is grip.css alone.
import { setTip } from "./tips.js";

/**
 * Make a handle named `label` for the pane whose id is `controls`; its owner puts `el` where the panes meet.
 * - `key(name, repeat)`: a key on it, `repeat` while it is held down; true when it did something, which is then all the key does.
 * - `reset()`: a double click.
 * - `grab(x)`: a pointer took hold at `x`. What it gives back hears the drag: `move(x)` once a frame, then `land(x)` where
 *   it is let go, or `undo()` for a press that moved nothing, a drag the browser cancelled, and Escape, which does nothing
 *   else then.
 * `tip` says in its tooltip what a pointer can do with it.
 * @part Handle: the line between two panes, slid by a drag or the arrow keys. Not: a slider that sets a value.
 */
export function createGrip({ label, controls, className = "", tip = "", key, reset, grab }) {
  const el = document.createElement("div");
  el.className = `grip ${className}`.trim();
  for (const [k, v] of Object.entries({ role: "separator", "aria-orientation": "vertical", "aria-label": label, "aria-controls": controls, tabindex: "0" })) el.setAttribute(k, v);
  if (tip) setTip(el, tip);
  let letGo = null; // puts a held drag back where it began

  el.addEventListener("keydown", (e) => {
    if (key(e.key, e.repeat)) e.preventDefault();
  });
  el.addEventListener("dblclick", () => reset());
  el.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || letGo) return; // a second pointer takes nothing over
    el.setPointerCapture(e.pointerId);
    const drag = grab(e.clientX);
    let x = e.clientX;
    let frame = 0;
    const mine = (m) => m.pointerId === e.pointerId; // not `isPrimary`: with a palm on the page, the finger that took it is not
    const move = (m) => {
      if (!mine(m)) return;
      x = m.clientX;
      frame ||= requestAnimationFrame(() => {
        frame = 0;
        drag.move(x);
      });
    };
    const end = (land) => {
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", done);
      el.removeEventListener("pointercancel", lost);
      el.removeEventListener("lostpointercapture", lost);
      removeEventListener("keydown", escape, { capture: true });
      cancelAnimationFrame(frame);
      letGo = null;
      if (land) drag.land(x);
      else drag.undo();
    };
    const done = (m) => mine(m) && end(x !== e.clientX);
    const lost = (m) => mine(m) && end(false);
    // Wherever the focus is.
    const escape = (k) => {
      if (k.key !== "Escape") return;
      k.preventDefault();
      k.stopPropagation();
      end(false);
    };
    letGo = () => end(false);
    addEventListener("keydown", escape, { capture: true });
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", done);
    el.addEventListener("pointercancel", lost);
    el.addEventListener("lostpointercapture", lost);
    e.preventDefault();
  });

  return {
    el,
    /** Say where it stands, between its limits; `text` where words say it better than the number. */
    set({ min, max, now, text = "" }) {
      for (const [k, v] of [["aria-valuemin", min], ["aria-valuemax", max], ["aria-valuenow", now]]) el.setAttribute(k, String(v));
      if (text) el.setAttribute("aria-valuetext", text);
      else el.removeAttribute("aria-valuetext");
    },
    /** Whether a drag has it in hand. */
    get held() {
      return letGo !== null;
    },
    /** Put a held drag back; nothing without one. */
    letGo: () => letGo?.(),
  };
}
