// Cooperative wheel gestures over the water clock (#699), as map widgets do
// them: a plain wheel scrolls the page and never zooms; Ctrl (or Cmd) with the
// wheel zooms, and so does a touchpad pinch, which Chromium sends as a wheel
// event with ctrlKey set. A sideways wheel, or Shift with the wheel, pans.
import { MIN_NOTCH_PX, wheelPixels } from "../zoom.js";

/**
 * What one wheel event over the clock does: "zoom", "pan", or "scroll" (the
 * page's own scroll, left alone).
 */
export function wheelIntent({ ctrlKey = false, metaKey = false, shiftKey = false, deltaX = 0, deltaY = 0 }) {
  if (ctrlKey || metaKey) return "zoom";
  if (shiftKey || Math.abs(deltaX) > Math.abs(deltaY)) return "pan";
  return "scroll";
}

// A notch keeps the clock's rate. A pinch arrives as many small deltas of
// 100 * ln(scale) (Chromium's touchpad_pinch_event_queue.cc), so exp(d / 100)
// follows the fingers one to one. Smaller than a notch reads as a touchpad,
// as the gauge's own wheel zoom reads it (zoom.js).
const NOTCH_RATE = 0.0016;

/** The span factor for a zoom wheel event: above 1 widens (zooms out). */
export function zoomFactor(deltaY, deltaMode = 0) {
  const d = wheelPixels(deltaY, deltaMode);
  return Math.exp(Math.abs(d) >= MIN_NOTCH_PX ? d * NOTCH_RATE : d / 100);
}
