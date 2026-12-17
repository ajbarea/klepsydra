import assert from "node:assert/strict";
import { test } from "node:test";
import { CLEAR, laneSpacing, rowLifts } from "./fleet/rowlift.js";

const GAP = 16;

test("#877: a row leaves its tallest figure's rise and 8 px clear, less the grid's gap", () => {
  // A row of standing figures (rise 51), then a row of slim busts (13), then a row with both.
  const cards = [
    { track: 0, rise: 51 },
    { track: 0, rise: 50 },
    { track: 300, rise: 13 },
    { track: 300.4, rise: 13 }, // a fraction off the row's track is the same row
    { track: 500, rise: 13 },
    { track: 500, rise: 51 },
  ];
  assert.equal(CLEAR, 8);
  assert.deepEqual(rowLifts(cards, GAP), [43, 43, 5, 5, 43, 43]);
});

test("#877: a row of cards with no figure leaves only the grid's gap, never less", () => {
  assert.deepEqual(rowLifts([{ track: 0, rise: 0 }, { track: 0, rise: 0 }], GAP), [0, 0]);
  assert.deepEqual(rowLifts([{ track: 0, rise: 4 }], GAP), [0]);
});

test("#877: rows are told apart by their tracks, in any order, and lifts are whole pixels", () => {
  const got = rowLifts([{ track: 200, rise: 50.2 }, { track: 0, rise: 13 }, { track: 200, rise: 0 }, { track: 0, rise: 0 }], GAP);
  assert.deepEqual(got, [43, 5, 43, 5]);
});

const SIZES = { gap: GAP, space5: 12, space6: 14 };

test("#877: a lane's name sits --space-6 over a standing figure's card, and above it what the figure rises past the name", () => {
  // A figure rising 52 beside a 14 px name 14 px over the card tops out 24 px over the name: 8 more, less the gap.
  assert.deepEqual(laneSpacing({ stand: true, firstRise: 52, rowRise: 52, line: 14, first: false }, SIZES), { lift: -2, above: 16 });
  // The wall's first name: the same, under the wall's padding.
  assert.deepEqual(laneSpacing({ stand: true, firstRise: 52, rowRise: 52, line: 14, first: true }, SIZES), { lift: -2, above: 16 });
});

test("#877: a lane of slim cards sits by its name, and its name as close to the lane above as any", () => {
  // A bust rising 12: the name keeps 8 px over it (20 from the card), and --space-5 above it.
  assert.deepEqual(laneSpacing({ stand: false, firstRise: 12, rowRise: 12, line: 14, first: false }, SIZES), { lift: 4, above: 12 });
  // The wall's first name over slim cards: no margin past the wall's padding.
  assert.deepEqual(laneSpacing({ stand: false, firstRise: 12, rowRise: 12, line: 14, first: true }, SIZES), { lift: 4, above: 0 });
  // No art at all: --space-6 under the name.
  assert.deepEqual(laneSpacing({ stand: false, firstRise: 0, rowRise: 0, line: 14, first: false }, SIZES), { lift: -2, above: 12 });
});

test("#877: a row-mate's standing figure rises beside the name; the name keeps to its own first card", () => {
  // The first card slim (12), a row-mate standing (52): the name 20 over the row, the figure's room above it.
  assert.deepEqual(laneSpacing({ stand: false, firstRise: 12, rowRise: 52, line: 14, first: false }, SIZES), { lift: 4, above: 12 });
  // A name wrapped to two lines (29 px): less room above, as the figure rises past less of it.
  assert.deepEqual(laneSpacing({ stand: true, firstRise: 52, rowRise: 52, line: 29, first: false }, SIZES), { lift: -2, above: 12 });
  // Heph's tall loop rising 120: its room above, whatever the floor.
  assert.deepEqual(laneSpacing({ stand: true, firstRise: 120, rowRise: 120, line: 14, first: false }, SIZES), { lift: -2, above: 84 });
});
