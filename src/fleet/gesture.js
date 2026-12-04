// Cooperative wheel gestures over the water clock (#699), as map widgets do
// them: a plain wheel scrolls the page and never zooms; Ctrl (or Cmd) with the
// wheel zooms, and so does a touchpad pinch, which Chromium sends as a wheel
// event with ctrlKey set. A sideways wheel, or Shift with the wheel, pans.
import { wheelPixels } from "../zoom.js";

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
// follows the fingers one to one, up to one notch's zoom per event; between
// that and a notch an event zooms one notch. The factor never falls as the
// delta grows, whatever mix of sizes a mouse or touchpad sends.
const NOTCH_RATE = 0.0016;
const NOTCH_LOG = 100 * NOTCH_RATE;

/** The span factor for a zoom wheel event: above 1 widens (zooms out). */
export function zoomFactor(deltaY, deltaMode = 0) {
  const d = wheelPixels(deltaY, deltaMode);
  const a = Math.abs(d);
  const log = a < NOTCH_LOG * 100 ? a / 100 : Math.max(NOTCH_LOG, a * NOTCH_RATE);
  return Math.exp(Math.sign(d) * log);
}
