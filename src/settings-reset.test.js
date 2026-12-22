// Resetting a section or the whole page (settings/reset.js, #969).
import { test } from "node:test";
import assert from "node:assert/strict";
import { ROWS } from "./settings/registry.js";
import { due, resetEntries, resettable, standing, told, undoReset } from "./settings/reset.js";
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
  assert.deepEqual([undo.length, refused], [all.length, []]);
  await undoReset(undo);
  assert.deepEqual(all.map((e) => e.shown.value), all.map((e) => other(e.row)));
});

test("a row at its default, one that is held and one not read yet are left alone", async () => {
  const [a, b] = ROWS.filter((r) => typeof r.fallback === "boolean");
  const left = [entry(a, a.fallback), entry(b, !b.fallback, { disabled: true }), entry(a, undefined)];
  assert.deepEqual(await resetEntries(left), { undo: [], refused: [] });
  assert.deepEqual(left.map((e) => e.asked), [[], [], []]);
});

test("one refused save is counted, holds up no other, and has nothing to undo", async () => {
  const [a, b] = ROWS.filter((r) => typeof r.fallback === "boolean").map((r, i) => entry(r, !r.fallback, { refuses: i === 0 }));
  const { undo, refused } = await resetEntries([a, b]);
  assert.deepEqual([refused.map((u) => u.e), undo.map((u) => u.e)], [[a], [b]]);
  assert.equal(b.shown.value, b.row.fallback);
});

test("Undo leaves a row changed since the reset as it is", async () => {
  const [a, b] = ROWS.filter((r) => typeof r.fallback === "boolean").map((r) => entry(r, !r.fallback));
  const { undo } = await resetEntries([a, b]);
  a.shown = { value: "newer" };
  assert.deepEqual(standing(undo).map((u) => u.e), [b]);
  await undoReset(undo);
  assert.deepEqual([a.shown.value, b.shown.value], ["newer", !b.row.fallback]);
});

test("a row that wears its default although the save was refused is counted, late saves too", async () => {
  const [a, b] = ROWS.filter((r) => typeof r.fallback === "boolean").map((r) => entry(r, !r.fallback));
  let saved = false;
  a.kept = async () => {
    await new Promise((r) => setTimeout(r, 5));
    saved = true;
    return false;
  };
  const { undo, refused } = await resetEntries([a, b]);
  assert.ok(saved, "the reset waits for the save");
  assert.deepEqual([refused.map((u) => u.e), undo.map((u) => u.e)], [[a], [a, b]]);
});

test("a refusal is told of while its row says why, also once the app sent back what it kept", () => {
  const e = { shown: { value: "kourai" }, note: { textContent: "Not saved: disk full" } };
  const part = { e, was: "dicebear", left: "kourai", says: "Not saved: disk full" };
  assert.deepEqual(told([part]), [part]);
  e.shown.value = "dicebear";
  assert.deepEqual(told([part]), [part]);
  e.shown.value = "portraits";
  assert.deepEqual(told([part]), [], "another choice since");
  Object.assign(e, { shown: { value: "kourai" }, note: { textContent: "" } });
  assert.deepEqual(told([part]), [], "saved since");
});

test("an Undo that was refused is told of and can be asked again", async () => {
  const row = ROWS.find((r) => r.id === "palette");
  const [stays, wears] = [entry(row, "hue:200"), entry(row, "plum")]; // the first keeps its value out, the second wears it unsaved
  const { undo } = await resetEntries([stays, wears]);
  const pick = stays.pick;
  stays.pick = async () => (stays.note = { textContent: "Not saved: disk full" });
  wears.kept = async () => {
    await new Promise((r) => setTimeout(r, 5));
    return false;
  };
  const lost = await undoReset(undo);
  assert.deepEqual(lost.map((p) => [p.e, p.was]), [[stays, "hue:200"], [wears, "plum"]]);
  assert.deepEqual(told(lost), lost);
  Object.assign(stays, { pick, note: { textContent: "" } });
  wears.kept = async () => true;
  assert.deepEqual(told(lost).map((p) => p.e), [wears], "the first row's words changed since");
  assert.deepEqual(await undoReset(lost), []);
  assert.deepEqual([stays.shown.value, wears.shown.value], ["hue:200", "plum"]);
});

test("a row that never answers is counted, and holds up nothing", { timeout: 2000 }, async () => {
  const [a, b, c] = ROWS.filter((r) => typeof r.fallback === "boolean").map((r) => entry(r, !r.fallback));
  const never = () => new Promise(() => {});
  a.pick = never;
  b.idle = never;
  c.kept = never;
  const { undo, refused } = await resetEntries([a, b, c], 20);
  assert.deepEqual([refused.map((p) => p.e), undo.map((p) => p.e)], [[a, c], [b, c]]);
  b.pick = never;
  assert.deepEqual((await undoReset(undo, 20)).map((p) => p.e), [b, c]);
});

test("a pick still on its way to another value is reset too, though the default still shows", async () => {
  const e = entry(ROWS.find((r) => r.id === "character_theme"), "kourai");
  assert.deepEqual(due([e]), []);
  e.picking = () => "dicebear";
  assert.deepEqual(due([e]), [e]);
  await resetEntries([e]);
  assert.deepEqual(e.asked, ["kourai"]);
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
