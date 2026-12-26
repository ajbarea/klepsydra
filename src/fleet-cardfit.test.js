import { test } from "node:test";
import assert from "node:assert/strict";
import { SIZES, STEPS, STRETCH, columnsFor, larger, pickFit, stepsFor } from "./fleet/cardfit.js";

const GAP = 16;
const widthOf = (cols, wall, gap = GAP) => (wall - gap * (cols - 1)) / cols;

test("columnsFor never offers a card under its size's narrowest, nor one stretched past its widest", () => {
  for (const size of Object.keys(SIZES)) {
    for (let wall = SIZES[size].min; wall <= 2600; wall += 7) {
      for (const n of [1, 2, 3, 7, 24]) {
        const cols = columnsFor(size, n, wall, GAP);
        assert.ok(cols.length > 0, `${size} ${wall}`);
        assert.deepEqual(cols, [...cols].sort((a, b) => a - b), "fewest first");
        assert.ok(widthOf(cols.at(-1), wall) >= SIZES[size].min - 1e-6, `${size} ${wall}: ${cols}`);
        // One column more at the least would be the only way under: allowed only where the narrowest card forbids it.
        if (cols.length > 1) assert.ok(widthOf(cols[0], wall) <= SIZES[size].most * STRETCH + 1e-6, `${size} ${wall} ${n}: ${cols}`);
      }
    }
  }
});

test("a wall narrower than one card still has a column", () => {
  assert.deepEqual(columnsFor("comfortable", 5, 200, GAP), [1]);
});

test("three cards fill a wide wall, one does not stretch across it", () => {
  assert.equal(columnsFor("comfortable", 3, 2504, GAP)[0], 3);
  assert.equal(columnsFor("comfortable", 1, 1864, GAP)[0], 3);
});

test("the choice of density bounds the steps", () => {
  assert.deepEqual(stepsFor("comfortable").map((s) => [s.size, s.packed]), [["comfortable", false], ["comfortable", true]]);
  assert.deepEqual(stepsFor("compact"), STEPS.slice(2, -1));
  assert.deepEqual(stepsFor("auto"), STEPS.slice(0, -1), "uneven rows are the app's one grid's last step alone");
  assert.deepEqual(stepsFor("auto", true, true).at(-1), STEPS.at(-1));
  assert.deepEqual(stepsFor("auto", false).filter((s) => s.size !== "brief").map((s) => [s.size, s.packed]), [["comfortable", false], ["compact", false]], "a wall without groups has none to pack");
});

// A wall whose height follows from its cards: `n` cards of each size's height, in rows.
const HEIGHT = { comfortable: 300, compact: 150, brief: 90 };
const room = (n, height, folds = 0) => (c, extra) => {
  const cards = n + extra - (c.fold ? folds : 0);
  return Math.ceil(cards / c.columns) * (HEIGHT[c.size] + GAP) <= height;
};
const at = (n, width) => (size) => columnsFor(size, n, width, GAP);

test("fewer cards are never smaller, whatever the wall", () => {
  for (const [w, h] of [[676, 880], [1864, 900], [2504, 1200]]) {
    let before = null;
    for (let n = 1; n <= 60; n++) {
      const got = pickFit(STEPS, at(n, w), null, room(n, h));
      if (before) assert.ok(!larger(got, before) || got.size === before.size, `${w}x${h}, ${n} cards: ${JSON.stringify([before, got])}`);
      before = got;
    }
  }
});

test("a finished card folds only when the smallest size does not hold", () => {
  const got = (n, folds) => pickFit(STEPS, at(n, 676), null, room(n, 880, folds));
  assert.equal(got(24, 6).fold, 0);
  assert.deepEqual([got(27, 6).fold, got(27, 6).fits], [1, true]);
});

test("a wall at the edge between two sizes keeps the one it has", () => {
  // Seven cards of two rows hold exactly; with the spare one they would not.
  const wall = 1864;
  for (let n = 1; n <= 40; n++) {
    for (let h = 200; h <= 1200; h += 9) {
      const first = pickFit(STEPS, at(n, wall), null, room(n, h, 3));
      const again = pickFit(STEPS, at(n, wall), first, room(n, h, 3));
      assert.deepEqual(again, first, `${n} cards in ${h}`);
      const closer = pickFit(STEPS, at(n, wall), first, room(n, h + 9, 3));
      assert.deepEqual(pickFit(STEPS, at(n, wall), closer, room(n, h, 3)).fits, first.fits, "and back");
    }
  }
});

test("what is shown changes to a larger size only with room for one card more", () => {
  const shown = { size: "compact", packed: true, fold: 0, columns: 4 };
  const asked = [];
  pickFit(STEPS, () => [3, 4], shown, (c, extra) => {
    asked.push([c.size, c.packed, c.columns, extra]);
    return c.size === "compact" && c.packed;
  });
  assert.deepEqual(asked, [["comfortable", false, 4, 1], ["comfortable", true, 4, 1], ["compact", false, 4, 1], ["compact", true, 4, 0], ["compact", true, 3, 1]]);
});

test("a card that grew or shrank in place is looked at near the size it had, and lands where a whole look would", () => {
  const wall = 1864;
  for (let n = 1; n <= 40; n += 3) {
    for (let h = 200; h <= 1200; h += 9) {
      const shown = pickFit(STEPS, at(n, wall), null, room(n, h, 3));
      for (const by of [-260, -40, 0, 40, 260]) {
        assert.deepEqual(pickFit(STEPS, at(n, wall), shown, room(n, h + by, 3), true), pickFit(STEPS, at(n, wall), shown, room(n, h + by, 3)), `${n} cards, ${h} by ${by}`);
      }
    }
  }
  const shown = { size: "brief", packed: true, fold: 0, columns: 4, fits: true };
  let looks = 0;
  assert.equal(pickFit(STEPS, () => [3, 4], shown, (c) => (looks++, c.size === "brief" && c.columns === 4), true), shown);
  assert.equal(looks, 3, "what is shown and the two above it");
});

test("the groups pack before the cards shrink", () => {
  // Five groups of cards, each starting a row: named they take five rows, packed two.
  const fits = (rows) => (c) => (c.packed ? Math.ceil(8 / c.columns) : rows) * (HEIGHT[c.size] + GAP) <= 880;
  assert.deepEqual(pickFit(STEPS, at(8, 1864), null, fits(5)), { size: "comfortable", packed: true, fold: 0, columns: 4, fits: true });
  assert.deepEqual(pickFit(STEPS, at(8, 1864), null, fits(2)).packed, false, "with room they keep their names");
});

test("a Comfortable wall too full for its window scrolls with its groups named", () => {
  const got = pickFit(stepsFor("comfortable"), at(24, 1864), null, () => false);
  assert.deepEqual([got.size, got.packed, got.fits], ["comfortable", false, false]);
});

test("nothing fits: the last step, and the page may scroll", () => {
  const got = pickFit(STEPS, at(24, 300), null, () => false);
  assert.deepEqual([got.size, got.fold, got.fits], ["brief", 5, false]);
});
