import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { contrast } from "./fleet/contrast.js";
import { CAVITY, LIP, SHAPE, UNIT, level, over, standing, tipFor, turned, under } from "./fleet/games/amphora.js";
import { counted, dayNumber, readBox, writeBox } from "./fleet/games/keep.js";
import { LIQUIDS } from "./fleet/games/liquids.js";
import { CAP, Round, done, fits, poured, pours, solved, stuck, topRun } from "./fleet/games/rules.js";
import { grid } from "./fleet/games/scene.js";

const jars = (words) => words.split("-").map((j) => [...j].map(Number));

/** A round on `words`, with what it told. */
function played(words, saved = null) {
  const told = [];
  const round = new Round(jars(words), (e) => told.push(e), saved);
  return { round, told, kinds: () => told.splice(0).map((e) => e.kind) };
}

test("a pour moves the whole top run, as much as fits, onto its own liquid or into an empty jar", () => {
  const b = jars("0011-111--0-2222");
  assert.deepEqual([topRun(b[0]), topRun(b[2])], [2, 0]);
  assert.equal(fits(b, 0, 1), 1, "one place is left");
  assert.equal(fits(b, 0, 2), 2);
  assert.equal(fits(b, 0, 3), 0, "another liquid");
  assert.equal(fits(b, 0, 0), 0);
  assert.equal(fits(b, 2, 0), 0, "an empty jar pours nothing");
  assert.equal(fits(b, 4, 2), 0, "a full jar is out of play");
  assert.deepEqual(poured(b, 0, 1), jars("001-1111--0-2222"));
  assert.deepEqual(b, jars("0011-111--0-2222"), "the board before stays as it was");
});

test("the page and the engine agree on a full jar, and every liquid of the largest board has a look", () => {
  const rust = readFileSync(new URL("../src-tauri/fleet/src/pour.rs", import.meta.url), "utf8");
  assert.equal(Number(/const CAP: usize = (\d+)/.exec(rust)[1]), CAP);
  assert.equal(LIQUIDS.length, 8, "the largest board has eight");
});

test("a tap picks, puts down, pours, or picks another jar instead", () => {
  const { round, kinds, told } = played("01-10-");
  round.tap(2);
  assert.deepEqual(kinds(), ["no"], "nothing to pour from an empty jar");
  round.tap(0);
  round.tap(0);
  assert.deepEqual(kinds(), ["pick", "drop"]);
  round.tap(0);
  round.tap(1);
  assert.deepEqual([round.picked, kinds()], [1, ["pick", "pick"]], "no pour fits, so the other jar is picked");
  round.tap(2);
  assert.deepEqual(told.pop(), { kind: "pour", from: 1, to: 2, c: 0, n: 1, full: false, solved: false });
  assert.deepEqual([round.jars, round.pours, round.picked], [jars("01-1-0"), 1, -1]);
});

test("undo takes back a pour, a restart and a way back alike; restart gives the same board", () => {
  const { round } = played("0011-1100-");
  const start = round.jars;
  round.tap(0); round.tap(2);
  round.tap(1); round.tap(0);
  const two = round.jars;
  round.restart();
  assert.deepEqual([round.jars, round.pours], [start, 0]);
  round.restart();
  assert.equal(round.past.length, 3, "a restart of a fresh board is no step");
  round.undo();
  assert.deepEqual([round.jars, round.pours], [two, 2]);
  round.back(0);
  assert.deepEqual([round.jars, round.pours], [start, 0]);
  round.undo();
  assert.deepEqual([round.jars, round.pours], [two, 2]);
  round.undo(); round.undo(); round.undo();
  assert.deepEqual([round.jars, round.pours, round.past.length], [start, 0, 0], "past the first step there is nothing");
});

test("a hint that is followed tap by tap is made, though its jar is lifted already", () => {
  const { round, kinds } = played("0011-1100-");
  round.pick(0);
  round.tap(0);
  assert.deepEqual([round.picked, kinds()], [0, ["pick", "pick"]], "the lifted jar stays up");
  round.tap(2);
  assert.deepEqual([round.pours, round.jars], [1, jars("00-1100-11")]);
  round.pick(1);
  round.tap(1); round.tap(1);
  assert.equal(round.picked, -1, "a second tap puts it down");
  round.pick(1);
  round.down();
  assert.equal(round.picked, -1, "and so does Escape");
});

test("undo takes back a hint that was not followed, and then the last pour", () => {
  const { round } = played("0011-1100-");
  assert.equal(round.undoable, false);
  round.pick(0);
  assert.equal(round.undoable, true, "on a fresh board too");
  round.undo();
  assert.deepEqual([round.picked, round.undoable], [-1, false]);
  round.tap(0); round.tap(2); round.pick(1); round.undo();
  assert.deepEqual([round.picked, round.pours], [-1, 1], "the pour stays");
  round.undo();
  assert.equal(round.pours, 0);
});

test("the steps kept have an end, and the last of them are the ones kept", () => {
  const { round } = played("0-1-");
  for (let i = 0; i < 700; i += 1) { round.tap(i % 2 ? 2 : 0); round.tap(i % 2 ? 0 : 2); }
  assert.equal(round.pours, 700);
  assert.equal(round.past.length, 500);
  assert.equal(round.past.at(-1).pours, 699);
});

test("a solved board takes no tap, and undo opens it again", () => {
  const { round, told } = played("00-00");
  round.tap(0); round.tap(1);
  assert.deepEqual([told.at(-1).solved, told.at(-1).full, round.solved], [true, true, true]);
  told.length = 0;
  round.tap(1);
  assert.equal(told.length, 0);
  round.undo();
  assert.equal(round.solved, false);
});

test("a kept round goes on; one that is not this board's begins anew", () => {
  const { round } = played("0011-1100-");
  round.tap(0); round.tap(2);
  const kept = JSON.parse(JSON.stringify(round.state));
  assert.deepEqual(played("0011-1100-", kept).round.state, round.state);
  for (const bad of [{}, { ...kept, jars: jars("0022-2200-") }, { ...kept, jars: jars("0011-1100") }, { ...kept, jars: jars("00111-100-") }, { ...kept, jars: jars("0011-110-").with(2, ["0"]) }, { ...kept, past: 3 }, { ...kept, past: [null] }, { ...kept, past: [{ jars: kept.jars }] }]) {
    assert.deepEqual(played("0011-1100-", bad).round.pours, 0, JSON.stringify(bad).slice(0, 80));
  }
});

test("a board with next to nothing left to try says so, and no other", () => {
  assert.equal(stuck(jars("0001-1110")), true, "no pour at all");
  assert.equal(pours(jars("0001-1110")), false);
  assert.deepEqual([stuck(jars("2000-122-1102-1")), pours(jars("2000-122-1102-1"))], [true, true], "lost, with a pour left");
  // Both are lost: from the one 12 boards can still be reached, from the other 13, and there the player finds out alone or asks.
  assert.deepEqual([stuck(jars("0110-0222-2110-")), stuck(jars("1202-1001-1022-"))], [true, false]);
  assert.equal(stuck(jars("0011-1100-")), false, "solvable");
  assert.equal(stuck(jars("00-00")), false);
  assert.equal(stuck(jars("0000-1111-")), false, "solved");
});

test("a jar holds each unit's own area, however it is tilted", () => {
  assert.ok(Math.abs(under(CAVITY, standing(CAP)) - CAP * UNIT) < UNIT / 100);
  for (const a of [0, 0.4, 1.1, 1.7]) {
    const at = [0, 1, 2, 3, 4].map((u) => level(turned(CAVITY, a), u));
    assert.ok(at.every((y, i) => !i || y > at[i - 1]), `rises at ${a}`);
    assert.ok(Math.abs(under(turned(CAVITY, a), at[2]) - 2 * UNIT) < UNIT / 50, `two units at ${a}`);
  }
  // Pouring, the surface stands at the lip: what leaves, leaves there.
  const tips = [4, 3, 2, 1].map((u) => {
    const a = tipFor(u);
    const lip = LIP[1] * Math.cos(a) - LIP[0] * Math.sin(a);
    assert.ok(Math.abs(level(turned(CAVITY, a), u) - lip) < 0.02, `${u} units reach the lip`);
    return a;
  });
  assert.ok(tips.every((a, i) => !i || a > tips[i - 1]), "the emptier, the further it leans");
});

test("every liquid's symbol reads on it, and its light color on the dark clay of an empty jar", () => {
  for (const l of LIQUIDS) {
    assert.ok(contrast(l.color, l.ink) >= 3, `${l.name}: its symbol ${contrast(l.color, l.ink).toFixed(1)}`);
    for (const dark of ["#0b0908", "#15100e"]) assert.ok(contrast(l.lit, dark) >= 3, `${l.name}: emptied`);
  }
  assert.equal(new Set(LIQUIDS.map((l) => l.draw)).size, LIQUIDS.length, "each has a symbol of its own");
});

test("the jars fit their room at every size, and each is a target of 44 px or more", () => {
  for (const [w, h] of [[1920, 826], [1280, 560], [390, 600], [360, 460], [728, 290], [900, 480]]) {
    for (const n of [2, 3, 4, 6, 8, 10]) {
      const { rows, per, high } = grid(n, w, h);
      assert.ok(rows * per >= n, `${n} in ${w}x${h}`);
      assert.ok(rows * high * 1.17 + high * 0.3 <= h + 1, `${n} in ${w}x${h}: height`);
      assert.ok(per * high * 0.56 <= w, `${n} in ${w}x${h}: width`);
      assert.ok(Math.min((w * 0.96) / per, high * 0.6) >= 44, `${n} in ${w}x${h}: ${Math.round(high)} high`);
    }
  }
});

test("never more than five jars in a row: 2 by 3, 2 by 4, 2 by 5, and on a phone on its side as large as they go (#1315)", () => {
  for (const [w, h] of [[1555, 715], [1834, 594], [955, 594], [955, 751], [1280, 560], [2560, 1200]]) {
    for (const n of [6, 8, 10]) {
      const { rows, per } = grid(n, w, h);
      assert.deepEqual([rows, per], [2, n / 2], `${n} in ${w}x${h}`);
    }
  }
  for (const n of [6, 8, 10]) assert.equal(grid(n, 728, 220).rows, 1, "too low for two rows that can be seen");
});

test("a jar that leans over another to pour keeps out of its way", () => {
  for (const side of [1, -1]) {
    for (let units = 0.25; units <= CAP; units += 0.25) {
      const lean = tipFor(units);
      const { x, y, mouth } = over({ x: 0, y: 0 }, 1, side, lean);
      const seen = turned(SHAPE, lean).map(([px, py]) => ({ x: x + px * side, y: y - py }));
      const wide = (up) => SHAPE.reduce((a, p) => (p[0] >= 0 && Math.abs(p[1] - up) < Math.abs(a[1] - up) ? p : a))[0];
      const hides = seen.filter((p) => p.y <= 0 && p.y >= -1 && Math.abs(p.x) < wide(-p.y));
      assert.deepEqual(hides, [], `${units} units, from side ${side}: it covers the jar it pours into`);
      assert.ok(mouth.y < -1, "the lip is above the other's");
      const [[lx, ly]] = turned([LIP], lean);
      assert.ok(Math.hypot(x + lx * side - mouth.x, y - ly - mouth.y) < 1e-9 && Math.abs(mouth.x) < 0.09, "and over its opening");
    }
  }
});

test("what the box keeps is read with care", () => {
  const store = (text) => ({ getItem: () => text, setItem() { throw new Error("full"); } });
  const first = readBox(store(null));
  assert.deepEqual([first.lessons, first.tab, first.boards, first.sound, first.motion, first.symbols], [0, null, {}, false, true, true]);
  for (const bad of ["", "{", "null", "3", "[]", '{"lessons":"2","boards":[],"tally":null,"sound":1,"tab":4}']) assert.deepEqual(readBox(store(bad)), first, bad);
  assert.deepEqual(readBox({ getItem() { throw new Error("blocked"); } }), first);
  assert.equal(readBox(store('{"lessons":2,"tab":"large","other":1}')).tab, "large");
  const real = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  Object.defineProperty(globalThis, "localStorage", { configurable: true, get() { throw new Error("denied"); } });
  try {
    assert.deepEqual(readBox(), first, "where even its name is denied");
    writeBox(first);
  } finally {
    if (real) Object.defineProperty(globalThis, "localStorage", real);
    else delete globalThis.localStorage;
  }
  assert.equal(readBox(store('{"tab":"huge"}')).tab, null, "a tab that is none");
  writeBox(first, store(null)); // a full store stops no game
});

test("only what was played counts, once a board", () => {
  let tally = counted({}, "small", false, null);
  assert.deepEqual(tally, { small: { solved: 1, fewest: 0 } });
  tally = counted(tally, "small", true, "solved");
  assert.deepEqual(tally.small, { solved: 1, fewest: 1 }, "better the second time");
  assert.deepEqual(counted(tally, "small", true, "clean").small, { solved: 1, fewest: 1 });
  assert.deepEqual(counted(tally, "large", true, null).large, { solved: 1, fewest: 1 });
  assert.equal(dayNumber(new Date(2026, 11, 31, 23, 59)), 20261231);
  assert.equal(dayNumber(new Date(2027, 0, 1)), 20270101);
});

test("the wall loads nothing of the box until it opens", () => {
  const seen = new Set();
  const load = (f) => {
    if (seen.has(f)) return;
    seen.add(f);
    for (const [, to] of readFileSync(new URL(f, import.meta.url), "utf8").matchAll(/^(?:import|export)\s[^;]*?from\s+"(\.[^"]+)"/gm)) load(new URL(to, new URL(f, "file:///")).pathname.replace(/^\//, "./"));
  };
  load("./fleet/wall.js");
  assert.ok(seen.has("./fleet/stillpool.js") && seen.size > 30, "the imports are followed");
  assert.deepEqual([...seen].filter((f) => f.includes("/games/")), []);
});
