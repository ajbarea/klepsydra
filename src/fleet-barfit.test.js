import assert from "node:assert/strict";
import test from "node:test";
import { ONE_ROW, barTries, collide, pickBar, rowsOf, slimTries, withPool } from "./fleet/barfit.js";

const box = (top, bottom) => ({ top, bottom });

test("rows: one under another starts a row, one centred beside two rows does not", () => {
  assert.equal(rowsOf([]), 0);
  assert.equal(rowsOf([box(6, 38), box(10, 34), box(8, 36)]), 1);
  assert.equal(rowsOf([box(6, 34), box(40, 72)]), 2);
  assert.equal(rowsOf([box(40, 72), box(23, 55), box(6, 34)]), 2, "in any order");
  assert.equal(rowsOf([box(6, 34), box(33, 60)]), 2, "a pixel of overlap is still a row");
  assert.equal(rowsOf([box(0, 20), box(30, 50), box(60, 80)]), 3);
});

test("the bar's two ends collide only where they lie over one another", () => {
  const at = (left, right, top = 0, bottom = 32) => ({ left, right, top, bottom });
  assert.ok(collide([at(0, 100), at(120, 210)], [at(200, 260)]));
  assert.ok(!collide([at(0, 100)], [at(100, 160)]), "edge to edge");
  assert.ok(!collide([at(0, 100, 0, 32)], [at(50, 160, 40, 72)]), "a row apart");
  assert.ok(!collide([], [at(0, 1)]));
});

test("one row from 1360 px, two under it, and More only when the rest is not enough", () => {
  assert.deepEqual(barTries(ONE_ROW, 2), [{ rows: 1, tuck: "none" }, { rows: 1, tuck: "tools" }, { rows: 1, tuck: "all" }, { rows: 1, tuck: "news" }]);
  assert.deepEqual(barTries(ONE_ROW - 1, 2).map((t) => `${t.rows} ${t.tuck}`), ["1 none", "1 tools", "2 none", "2 tools", "2 all", "2 news"]);
  assert.ok(!barTries(900, 1).some((t) => t.tuck === "tools"), "More for one icon alone would save nothing");
});

test("#1244: Compact's slim bar stays one row while anything can still go under More", () => {
  const all = slimTries(2).map((t) => `${t.rows} ${t.tuck}`);
  assert.deepEqual(all.slice(0, 8), ["1 none", "1 bare", "1 snug", "1 tools", "1 all", "1 news", "1 ranges", "1 tight"]);
  assert.deepEqual(all.slice(8), all.slice(0, 8).map((t) => t.replace("1", "2")), "two rows only after all of them");
  assert.ok(!slimTries(1).some((t) => t.tuck === "tools"), "More for one icon alone would save nothing");
  const wide = { none: 900, bare: 800, snug: 770, tools: 750, all: 670, news: 640, ranges: 460, tight: 330 };
  const at = (room) => pickBar(slimTries(2), ({ rows, tuck }) => ({ rows, clear: wide[tuck] <= room }));
  assert.deepEqual([920, 815, 780, 760, 500, 340].map((room) => at(room).tuck), ["none", "bare", "snug", "tools", "ranges", "tight"]);
});

test("the first that fits is taken, and none that puts a control under the window's buttons", () => {
  const seen = [];
  const lay = (rows) => (t) => (seen.push(t.tuck), rows[t.tuck]);
  assert.equal(pickBar(barTries(1440, 2), lay({ none: { rows: 1, clear: true } })).tuck, "none");
  assert.deepEqual(seen, ["none"], "and no other is laid out");
  assert.equal(pickBar(barTries(1440, 2), lay({ none: { rows: 1, clear: false }, tools: { rows: 1, clear: true } })).tuck, "tools");
  // Nothing fits: the fewest rows, the least hidden among equals.
  assert.equal(pickBar(barTries(1440, 2), lay({ none: { rows: 3, clear: true }, tools: { rows: 2, clear: true }, all: { rows: 2, clear: true }, news: { rows: 2, clear: true } })).tuck, "tools");
  assert.equal(pickBar(barTries(420, 2), lay({ none: { rows: 3, clear: true, tall: 156 }, tools: { rows: 3, clear: true, tall: 156 }, all: { rows: 3, clear: true, tall: 156 }, news: { rows: 3, clear: true, tall: 146 } })).tuck, "news", "then the lowest");
  assert.equal(pickBar(barTries(1440, 2), lay({ none: { rows: 2, clear: false }, tools: { rows: 3, clear: false }, all: { rows: 4, clear: true }, news: { rows: 5, clear: true } })).tuck, "all");
});

test("the still pool is in the bar only where it costs it nothing (#1318)", () => {
  const fit = { rows: 1, tuck: "tools" };
  const at = (got) => withPool(fit, { rows: 1, tall: 42, clear: true }, (t) => t.pool === "in" && { rows: 1, tall: 42, clear: true, ...got });
  assert.deepEqual(at({}), { ...fit, pool: "in" });
  for (const got of [{ rows: 2 }, { tall: 43 }, { clear: false }]) assert.deepEqual(at(got), { ...fit, pool: "away" }, JSON.stringify(got));
});
