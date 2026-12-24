// Resetting a section or the whole page (settings/reset.js, #969).
import { test } from "node:test";
import assert from "node:assert/strict";
import { ROWS } from "./settings/registry.js";
import { due, explained, reached, resetEntries, resettable, standing, told, undoReset, withMoved } from "./settings/reset.js";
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

test("a refusal is told of until the row holds something else, or shows what was wanted and was saved", () => {
  const e = { shown: { value: "kourai" }, note: { textContent: "Not saved: disk full" } };
  const part = { e, want: "kourai", before: "dicebear", left: "kourai", says: "Not saved: disk full" };
  const at = (value, textContent) => {
    Object.assign(e, { shown: { value }, note: { textContent } });
    return [told([part]).length, explained([part])];
  };
  assert.deepEqual(at("kourai", "Not saved: disk full"), [1, true]);
  assert.deepEqual(at("dicebear", "Not saved: disk full"), [1, true], "the app sent back what it kept");
  assert.deepEqual(at("dicebear", ""), [1, false], "a fresh read cleared the words, and it is still not reset");
  assert.deepEqual(at("portraits", "Not saved: disk full"), [0, true], "another choice since");
  assert.deepEqual(at("kourai", ""), [0, false], "saved since");
  assert.deepEqual([told([{ ...part, left: "dicebear", done: true }]).length], [0], "answered late, and saved");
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
  assert.deepEqual(lost.map((p) => [p.e, p.want]), [[stays, "hue:200"], [wears, "plum"]]);
  assert.deepEqual(told(lost), lost);
  Object.assign(stays, { pick, note: { textContent: "" } });
  wears.kept = async () => true;
  assert.deepEqual(told(lost), lost, "a fresh read clears the words, not the loss");
  wears.shown = { value: null }; // the app's own word of what it kept, after its refusal
  assert.deepEqual(told(lost), lost);
  assert.deepEqual(await undoReset([], lost), []);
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
  const lost = await undoReset(undo, [], 20);
  assert.deepEqual(lost.map((p) => p.e), [b, c]);
  let answer;
  c.kept = () => new Promise((done) => (answer = done));
  const [late] = await undoReset([], [lost[1]], 20);
  assert.equal(told([late]).length, 1);
  answer(true);
  await late.late;
  assert.equal(told([late]).length, 0, "it was saved after all");
  const [refused2] = await undoReset([], [lost[1]], 20);
  c.note = { textContent: "Not saved: disk full" };
  assert.equal(told([refused2]).length, 1, "its row says so before the save is known to have failed");
  answer(false);
  await refused2.late;
  assert.deepEqual([told([refused2]).length, explained([refused2])], [1, true], "refused late, it is told of with its words");
});

test("a pick still on its way to another value is reset too, though the default still shows", async () => {
  const e = entry(ROWS.find((r) => r.id === "character_theme"), "kourai");
  assert.deepEqual(due([e]), []);
  e.picking = () => "dicebear";
  assert.deepEqual(due([e]), [e]);
  assert.deepEqual(due([{ ...e, shown: { ...e.shown, disabled: true } }]), []);
  await resetEntries([e]);
  assert.deepEqual(e.asked, ["kourai"]);
});

test("a change still on its way lands first, and is what Undo brings back", async () => {
  const folder = ROWS.find((r) => r.id === "launch_folder");
  const e = entry(folder, "~/old");
  e.idle = async () => {
    await new Promise((r) => setTimeout(r, 5));
    e.shown = { value: "~/typed" };
  };
  const { undo } = await resetEntries([e]);
  assert.equal(undo[0].before, "~/typed");
});

test("a hue of your own is named, not numbered", () => {
  const palette = ROWS.find((r) => r.id === "palette");
  assert.match(valueWords(palette, "hue:200"), /^Your own \(\w.*\)$/);
  assert.equal(valueWords(palette, "plum"), "Plum");
});

test("rows that move each other are reset and brought back in an order that holds", async () => {
  const order = [];
  const at = (id, value) => {
    const e = entry(ROWS.find((r) => r.id === id), value);
    const pick = e.pick;
    e.pick = async (v) => {
      order.push(`${id}>`);
      await new Promise((r) => setTimeout(r, 5));
      await pick(v);
      order.push(`${id}.`);
    };
    return e;
  };
  // Last to first, so the order on the page is not what sorts them.
  const all = [at("meter_spot", "0.1,1"), at("meter_size", 3), at("compact", true), at("gauge_opacity", 40), at("meter_shown", false)];
  const { undo } = await resetEntries(all);
  const turn = (id) => [order.indexOf(`${id}>`), order.indexOf(`${id}.`)];
  assert.ok(turn("gauge_opacity")[0] < turn("compact")[1], "the others still go at once");
  const inOrder = (...ids) => ids.slice(1).every((id, i) => turn(ids[i])[0] >= 0 && turn(ids[i])[1] < turn(id)[0]);
  assert.ok(inOrder("compact", "meter_size", "meter_spot") && inOrder("meter_shown", "meter_size"), order.join(" "));
  order.length = 0;
  await undoReset(undo);
  assert.ok(inOrder("meter_size", "compact", "meter_spot", "meter_shown"), order.join(" "));
  assert.deepEqual(all.map((e) => e.shown.value), ["0.1,1", 3, true, 40, false]);
});

test("a row the others move is reset by what it holds after them", async () => {
  // Each layout keeps its own size: leaving Compact shows another one.
  const [compact, size] = [entry(ROWS.find((r) => r.id === "compact"), true), entry(ROWS.find((r) => r.id === "meter_size"), 0)];
  size.idle = async () => compact.shown.value || (size.shown = { value: 4 });
  assert.deepEqual((await resetEntries([compact, size])).undo.map((p) => [p.e, p.before]), [[compact, true], [size, 4]]);
  assert.equal(size.shown.value, 0);
  const [c2, s2] = [entry(compact.row, true), entry(size.row, 3)];
  s2.idle = async () => c2.shown.value || (s2.shown = { value: 0 });
  assert.deepEqual((await resetEntries([c2, s2])).undo.map((p) => p.e), [c2], "nothing left to reset there");
  assert.deepEqual(s2.asked, []);
});

test("Undo puts the place back as it was before the size moved it", async () => {
  // A size change near the middle of the screen moves the meter: its place by its turn is not the one it had.
  const [size, spot] = [entry(ROWS.find((r) => r.id === "meter_size"), -3), entry(ROWS.find((r) => r.id === "meter_spot"), "0.5,0.9,0,0")];
  spot.idle = async () => size.shown.value === 0 && spot.shown.value !== "home" && (spot.shown = { value: "0.47,0.9,0,0" });
  const { undo } = await resetEntries([size, spot]);
  assert.deepEqual(undo.map((p) => p.before), [-3, "0.5,0.9,0,0"]);
  await undoReset(undo);
  assert.deepEqual([size.shown.value, spot.shown.value], [-3, "0.5,0.9,0,0"]);
});

test("a question names the rows the chosen ones move, in the page's order", () => {
  const at = (id, value, more) => entry(ROWS.find((r) => r.id === id), value, more);
  const all = [at("meter_shown", false), at("compact", false), at("gauge_opacity", 85), at("meter_size", 4, { disabled: true }), at("meter_spot", "home", { disabled: true })];
  assert.deepEqual(withMoved(due(all), all).map((e) => e.row.id), ["meter_shown", "meter_size", "meter_spot"]);
  assert.deepEqual(withMoved([all[2]], all), [all[2]]);
});

test("Undo sends a meter that started at home back there, though the size moves it", async () => {
  // Home is saved for 75% and it stands there at 146%: a size near the middle of the screen leaves it beside its home, each way.
  const [size, spot] = [entry(ROWS.find((r) => r.id === "meter_size"), 4), entry(ROWS.find((r) => r.id === "meter_spot"), "home")];
  const pick = size.pick;
  size.pick = async (v) => {
    await pick(v);
    spot.shown = { value: v === 0 ? "0.59,1,0,0" : "0.52,1,0,0" };
  };
  const { undo } = await resetEntries([size, spot]);
  assert.equal(spot.shown.value, "home");
  await undoReset(undo);
  assert.deepEqual([size.shown.value, spot.shown.value], [4, "home"]);
});

test("a place whose reset was refused leaves nothing to undo", async () => {
  const spot = entry(ROWS.find((r) => r.id === "meter_spot"), "0.1,1,0,0", { refuses: true });
  const { undo, refused } = await resetEntries([spot]);
  assert.deepEqual([undo, refused.length], [[], 1]);
});

test("a size is left out of the question when the layout the others leave has its default already", async () => {
  const at = (id, value) => entry(ROWS.find((r) => r.id === id), value);
  const all = [at("meter_shown", true), at("compact", true), at("meter_size", 2), at("meter_spot", "home")];
  const ids = async (full, asked = due(all)) => (await reached(asked, all, async (cmd, { layout }) => (cmd === "get_zoom" && layout === "full" ? full() : null), 20)).map((e) => e.row.id);
  assert.deepEqual(await ids(() => 0), ["compact", "meter_spot"]);
  assert.deepEqual(await ids(() => 4), ["compact", "meter_size", "meter_spot"]);
  for (const unknown of [() => Promise.reject("no"), () => new Promise(() => {})]) assert.deepEqual(await ids(unknown), ["compact", "meter_size", "meter_spot"]);
  assert.deepEqual(await ids(() => 0, [all[2]]), ["meter_size", "meter_spot"], "in the layout it wears, its own size counts");
});
