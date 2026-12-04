import { test } from "node:test";
import assert from "node:assert/strict";
import { wheelIntent, zoomFactor } from "./fleet/gesture.js";

test("a plain wheel over the clock scrolls the page and never zooms (#699)", () => {
  assert.equal(wheelIntent({ deltaY: 100 }), "scroll");
  assert.equal(wheelIntent({ deltaY: -100 }), "scroll");
  // A two-finger scroll that drifts a little sideways is still a scroll.
  assert.equal(wheelIntent({ deltaX: 3, deltaY: 40 }), "scroll");
  assert.equal(wheelIntent({ deltaX: 40, deltaY: 40 }), "scroll");
});

test("Ctrl or Cmd with the wheel zooms, and so does a touchpad pinch (a ctrl wheel)", () => {
  assert.equal(wheelIntent({ ctrlKey: true, deltaY: 100 }), "zoom");
  assert.equal(wheelIntent({ ctrlKey: true, deltaY: -2.5 }), "zoom");
  assert.equal(wheelIntent({ metaKey: true, deltaY: 100 }), "zoom");
  // Ctrl wins over Shift and a sideways delta.
  assert.equal(wheelIntent({ ctrlKey: true, shiftKey: true, deltaX: 80, deltaY: 0 }), "zoom");
});

test("a sideways wheel or Shift with the wheel pans", () => {
  assert.equal(wheelIntent({ deltaX: 60, deltaY: 5 }), "pan");
  assert.equal(wheelIntent({ shiftKey: true, deltaY: 100 }), "pan");
});

test("the zoom factor: wheel up narrows, down widens, a pinch follows the fingers", () => {
  assert.ok(zoomFactor(-100) < 1);
  assert.ok(zoomFactor(100) > 1);
  assert.equal(zoomFactor(0), 1);
  // A notch keeps the rate the clock had (exp(100 * .0016)).
  assert.ok(Math.abs(zoomFactor(100) - Math.exp(0.16)) < 1e-9);
  assert.ok(Math.abs(zoomFactor(-40) - Math.exp(-40 * 0.0016)) < 1e-9);
  // Lines and pages are notches (zoom.js wheelPixels).
  assert.ok(Math.abs(zoomFactor(3, 1) - Math.exp(100 * 0.0016)) < 1e-9);
  assert.ok(Math.abs(zoomFactor(1, 2) - Math.exp(100 * 0.0016)) < 1e-9);
  // Chromium sends a pinch to scale s as deltas summing to -100 ln(s): spreading
  // the fingers to twice their distance halves the span shown, one to one.
  const steps = [1.1, 1.2, 1.05, Math.SQRT2 / (1.1 * 1.2 * 1.05) * Math.SQRT2];
  const span = steps.reduce((f, s) => f * zoomFactor(-100 * Math.log(s)), 1);
  assert.ok(Math.abs(span - 0.5) < 1e-9, String(span));
});
