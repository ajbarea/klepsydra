import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

globalThis.window ??= {}; // feed.js asks it whether the app is there
const { byDay, covers, fold, joined, later, leftOut, makers, markView, riverPaths, summary } = await import("./fleet/whatsnew.js");
const { demoWhatsNewUrl } = await import("./fleet/feed.js");

const NOW = new Date(2026, 11, 22, 15, 0).getTime();
const at = (day, hour) => new Date(2026, 11, day, hour).getTime() / 1000;
const change = (pr, more = {}) => ({ pr, at: at(22, 9), line: `Line ${pr}`, face: null, deps: false, new: true, ...more });
const NAMES = { a: "Hermes", b: "Daphne", c: "Argos", d: "Metis" };
const nameOf = (face) => NAMES[face];

test("the mark shows for what is new, or before a first look, unless it is off", () => {
  const held = { app: 5, fleet: 7 };
  const shown = (view, seen) => !markView(view, seen).hidden;
  assert.equal(shown(null), false);
  assert.equal(shown({ new: 0, first: false, mark: true, held }), false);
  assert.equal(shown({ new: 2, first: false, mark: true, held }), true);
  assert.equal(shown({ new: 0, first: true, mark: true, held }), true);
  assert.equal(shown({ new: 2, first: true, mark: false, held }), false);
  assert.equal(markView({ new: 1, held }).title, "1 change since you last looked");
});

test("a look on this page hides its own mark until something newer is held", () => {
  const view = { new: 2, mark: true, held: { app: 5, fleet: 7 } };
  assert.equal(markView(view, { app: 5, fleet: 7 }).hidden, true);
  assert.equal(markView(view, { app: 5, fleet: 6 }).hidden, false);
  assert.equal(markView(view, { app: 5 }).hidden, false);
  for (const odd of [null, "x", 3, [], {}]) assert.equal(markView(view, odd).hidden, false, "storage of no use hides nothing");
  assert.equal(covers({ app: 5, fleet: 7 }, { app: null, fleet: 7 }), true, "a part that cannot say what it holds");
});

test("a look at an older build takes nothing back", () => {
  assert.deepEqual(later({ app: 5, fleet: 7 }, { app: 3, fleet: 9 }), { app: 5, fleet: 9 });
  assert.deepEqual(later(null, { app: 3, fleet: null }), { app: 3, fleet: null });
  assert.deepEqual(later({ app: 3 }, null), { app: 3, fleet: null });
});

test("the summary counts what came in and names who made the most", () => {
  const view = (changes, more = {}) => ({ changes, ...more });
  const say = (v, phone) => summary(v, nameOf, phone);
  assert.equal(say(view([change(1, { face: "a" })])), "1 change came in since you last looked, made by Hermes.");
  assert.equal(say(view([change(1, { face: "a" }), change(2, { face: "b" }), change(3, { face: "b" })])), "3 changes came in since you last looked, made by Daphne and Hermes.");
  assert.equal(say(view([change(1)]), true), "1 change came in since you last looked on the PC.");
  assert.equal(say(view([change(1, { new: false })])), "Nothing new since you last looked.");
  assert.equal(say(view([change(1, { new: false })], { first: true })), "1 change came in over the last 30 days.");
  assert.equal(say(view([])), "No change to show yet.");
  assert.equal(say(null), "No change to show yet.");
  assert.equal(makers(["a", "b", "c"].map((face) => ({ face })), nameOf), "Hermes, Daphne and Argos");
  assert.equal(makers(["a", "b", "c", "d"].map((face) => ({ face })), nameOf), "Hermes, Daphne and 2 more");
});

test("what is left out is said, and nothing when nothing is", () => {
  assert.deepEqual(leftOut({ waiting: { app: 0, fleet: 0 }, unknown: [] }), []);
  assert.deepEqual(leftOut(null), []);
  assert.deepEqual(leftOut({ waiting: { app: 3, fleet: 1 } }), ["3 more changes arrive with the next app build.", "1 more change arrives with the next fleet install."]);
  assert.equal(leftOut({ unknown: ["app", "fleet"] }).length, 2);
});

test("dependency bumps fold into one row where the newest stood; one alone keeps its own", () => {
  const rows = fold([change(5), change(4, { deps: true }), change(3), change(2, { deps: true })]);
  assert.deepEqual(rows.map((r) => r.line), ["Line 5", "2 dependency updates", "Line 3"]);
  assert.deepEqual(rows[1].prs, [4, 2]);
  assert.deepEqual(fold([change(4, { deps: true })]).map((r) => r.line), ["Line 4"]);
});

test("past updates stand by local day, each with its own count", () => {
  const days = byDay([change(4), change(3, { at: at(21, 23), deps: true }), change(2, { at: at(21, 1), deps: true }), change(1, { at: at(18, 12) })], NOW);
  assert.deepEqual(days.map((d) => [d.label, d.total, d.rows.length]), [["Today", 1, 1], ["Yesterday", 2, 1], [days[2].label, 1, 1]]);
  assert.match(days[2].label, /18/);
});

test("the river is one stretch a face and one to the end, each starting where the last stopped", () => {
  const paths = riverPaths([{ x: 34, y: 40 }, { x: 58, y: 110 }], 0, 150);
  assert.equal(paths.length, 3);
  const ends = paths.map((p) => p.match(/^M(\S+ \S+)C.* (\S+ \S+)$/).slice(1));
  assert.deepEqual(ends, [["46 0", "34 40"], ["34 40", "58 110"], ["58 110", "46 150"]]);
  assert.deepEqual(riverPaths([], 0, 10), []);
});

test("what comes in while the list is read joins it, and what was new stays new", () => {
  const shown = { changes: [change(2), change(1, { new: false })] };
  const next = { held: { app: 9 }, changes: [change(3), change(2, { new: false }), change(1, { new: false })] };
  assert.deepEqual(joined(next, shown).changes.map((c) => c.new), [true, true, false]);
  assert.deepEqual(joined(next, null).changes.map((c) => c.new), [true, false, false]);
});

test("the sample shows only where it is asked for", () => {
  assert.equal(demoWhatsNewUrl(false, "?demo&whatsnew"), "../scripts/fixtures/whatsnew-demo.json");
  for (const [app, search] of [[true, "?demo&whatsnew"], [false, "?demo"], [false, "?whatsnew"], [false, ""]]) assert.equal(demoWhatsNewUrl(app, search), null);
});

test("the sample has the shape the app sends", () => {
  const v = JSON.parse(readFileSync(new URL("../scripts/fixtures/whatsnew-demo.json", import.meta.url)));
  const rust = readFileSync(new URL("../src-tauri/fleet/src/whatsnew.rs", import.meta.url), "utf8").split("#[cfg(test)]")[0];
  const sent = (from) => [...rust.slice(rust.indexOf(from)).split("}))")[0].matchAll(/^ {8,12}"(\w+)":/gm)].map(([, k]) => k);
  const { at: _, ...rest } = v;
  assert.deepEqual(Object.keys(rest).sort(), [...sent('Some(json!({\n        "repo"'), "mark"].sort());
  assert.deepEqual(Object.keys(v.changes[0]).sort(), sent('changes.push(json!({').sort());
  assert.equal(v.new, v.changes.filter((c) => c.new).length);
});
