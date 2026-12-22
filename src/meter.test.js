import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createSampler } from "./meter.js";

const setup = () => {
  const live = new Map();
  let n = 0;
  const said = [];
  const sampler = createSampler({
    read: () => said.push("read"),
    readMs: 5,
    draw: () => said.push("draw"),
    drawMs: 15,
    every: (fn, ms) => (live.set(++n, [fn, ms]), n),
    stop: (id) => live.delete(id),
  });
  return { sampler, live, said };
};

test("the meter reads at once when shown, then on its clock, and not at all while hidden", () => {
  const { sampler, live, said } = setup();
  assert.equal(sampler.shown, false);
  assert.deepEqual([said.length, live.size], [0, 0], "at rest until told it shows");
  sampler.set(true);
  assert.deepEqual(said, ["read"]);
  assert.deepEqual([...live.values()].map(([, ms]) => ms), [5, 15]);
  sampler.set(false);
  assert.deepEqual([sampler.shown, live.size, said.length], [false, 0, 1], "hidden: no timer is left to read usage");
  sampler.set(true);
  sampler.set(true);
  assert.deepEqual([live.size, said.length], [2, 2], "back: one read and one pair of timers, however often it is told");
});

test("the gauge follows the app, and draws nothing while hidden", () => {
  const main = readFileSync(new URL("./main.js", import.meta.url), "utf8");
  assert.match(main, /follow\("meter_subscribe", \(on\) => \{\s*meterOn = Boolean\(on\);\s*lastTray = "";[^\n]*\n\s*if \(started\) sampler\.set\(meterOn\);/);
  assert.match(main, /const payload = await readUsage\(\);\s*if \(!sampler\.shown\) return;/, "a read that lands after the meter was hidden is dropped");
  assert.match(main, /function render\(pin = false\) \{\s*if \(started && !meterOn\) return;/);
  assert.equal((main.match(/setInterval\(/g) ?? []).length, 0, "no timer runs outside the sampler");
});
