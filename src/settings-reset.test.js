// Resetting a section or the whole page (settings/reset.js, #969).
import { test } from "node:test";
import assert from "node:assert/strict";
import { ROWS } from "./settings/registry.js";
import { resetEntries, resettable, undoable, undoReset } from "./settings/reset.js";
import { valueWords } from "./fleet/settings.js";

/** A row on the page holding `value`; `refuses` keeps every value it is given out. */
const entry = (row, value, { refuses = false, disabled = false } = {}) => {
  const e = {
    row,
    shown: { value, disabled },
    asked: [],
    pick: async (v) => {
      e.asked.push(v);
      await null;
      if (!refuses) e.shown = { ...e.shown, value: v };
    },
  };
  return e;
};
/** A value `row` can hold that is not its default. */
const other = (row) => ({ boolean: !row.fallback, number: 40, string: "another", object: "ocean" })[typeof row.fallback];

test("every row with a default goes back to it, and Undo brings back what each held", async () => {
  const all = ROWS.filter((r) => "fallback" in r).map((r) => entry(r, other(r)));
  assert.ok(all.length >= 14 && all.every(resettable));
  const { undo, refused } = await resetEntries(all);
  assert.deepEqual(all.map((e) => e.shown.value), all.map((e) => e.row.fallback));
  assert.deepEqual([undo.length, refused], [all.length, 0]);
  await undoReset(undo);
  assert.deepEqual(all.map((e) => e.shown.value), all.map((e) => other(e.row)));
});

test("a row at its default, one that is held and one not read yet are left alone", async () => {
  const [a, b] = ROWS.filter((r) => typeof r.fallback === "boolean");
  const left = [entry(a, a.fallback), entry(b, !b.fallback, { disabled: true }), entry(a, undefined)];
  assert.deepEqual(await resetEntries(left), { undo: [], refused: 0 });
  assert.deepEqual(left.map((e) => e.asked), [[], [], []]);
});

test("one refused save is counted, holds up no other, and has nothing to undo", async () => {
  const [a, b] = ROWS.filter((r) => typeof r.fallback === "boolean").map((r, i) => entry(r, !r.fallback, { refuses: i === 0 }));
  const { undo, refused } = await resetEntries([a, b]);
  assert.deepEqual([refused, undo.map((u) => u.e)], [1, [b]]);
  assert.equal(b.shown.value, b.row.fallback);
});

test("Undo leaves a row changed since the reset as it is", async () => {
  const [a, b] = ROWS.filter((r) => typeof r.fallback === "boolean").map((r) => entry(r, !r.fallback));
  const { undo } = await resetEntries([a, b]);
  a.shown = { value: "newer" };
  assert.deepEqual(undoable(undo).map((u) => u.e), [b]);
  await undoReset(undo);
  assert.deepEqual([a.shown.value, b.shown.value], ["newer", !b.row.fallback]);
});

test("a change still on its way lands first, and is what Undo brings back", async () => {
  const folder = ROWS.find((r) => r.id === "launch_folder");
  const e = entry(folder, "~/old");
  e.idle = async () => {
    e.shown = { value: "~/typed" };
  };
  const { undo } = await resetEntries([e]);
  assert.equal(undo[0].was, "~/typed");
});

test("a hue of your own is named, not numbered", () => {
  const palette = ROWS.find((r) => r.id === "palette");
  assert.match(valueWords(palette, "hue:200"), /^Your own \(\w.*\)$/);
  assert.equal(valueWords(palette, "plum"), "Plum");
});
