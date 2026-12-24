import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { CANVAS, STEPS, fitCards } from "./fleet/tight.js";

test("a card gives up only the rows it must, and gets them back", () => {
  const depth = 300;
  // Each card's height with no step, then with each one more.
  const heights = { short: [280], reply: [320, 296], wrap: [360, 330, 300], all: [420, 390, 370, 350, 330, 310] };
  const worn = {};
  let reads = 0;
  const over = (c) => { reads++; return heights[c][worn[c]] > depth; };
  const wear = (c, n) => { worn[c] = n; };
  assert.deepEqual(fitCards(Object.keys(heights), over, wear), ["all"], "a card no step could fit is named");
  assert.deepEqual(worn, { short: 0, reply: 1, wrap: 2, all: STEPS.length }, "a card at the figure's own depth fits");
  assert.equal(reads, 4 + 3 + 2 + 1 + 1 + 1, "a card that fits is read no more");
  heights.all = [290];
  assert.deepEqual(fitCards(["all"], over, wear), []);
  assert.equal(worn.all, 0, "its rows are back once they fit");
});

test("wall.css has a rule for every step, and the canvas is the one the pictures are cut on", () => {
  const css = readFileSync(new URL("./fleet/wall.css", import.meta.url), "utf8");
  assert.ok(css.includes(".card[data-tight] .said p.reply"), "step 1, worn by every tight card");
  for (let n = 2; n <= STEPS.length; n++) assert.ok(css.includes(`[data-tight~="${n}"]`), `step ${n}`);
  assert.ok(!css.includes(`[data-tight~="${STEPS.length + 1}"]`), "and none past the last");
  assert.equal(CANVAS, 16 / 9);
});
