import assert from "node:assert/strict";
import { test } from "node:test";
import { CLEAR, rowLifts } from "./fleet/rowlift.js";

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
