// The medals of the box's games (#1314): one list of marks decides the medal, fills Goals and chooses the words.
import assert from "node:assert/strict";
import { test } from "node:test";
import { Escape } from "./fleet/games/escape-rules.js";
import { LANDS_S, beats, much } from "./fleet/games/finish.js";
import { readBox } from "./fleet/games/keep.js";
import { MEDALS, limits, many, medalFor, price, verdict, within } from "./fleet/games/medals.js";
import { Round } from "./fleet/games/rules.js";

test("the marks are those of the issue: a tenth and a quarter over the fewest, rounded, and never under one and two", () => {
  for (const [best, gold, silver] of [[1, 2, 3], [6, 7, 8], [11, 12, 14], [13, 14, 16], [18, 20, 22], [26, 29, 32]]) {
    assert.deepEqual(limits(best), { olympian: best, gold, silver, bronze: Infinity }, `a best of ${best}`);
  }
  assert.deepEqual([13, 14, 15, 16, 17, 99].map((n) => medalFor(n, 13)), ["olympian", "gold", "silver", "silver", "bronze", "bronze"]);
});

test("each medal costs more than the one before it, whatever the board", () => {
  for (let best = 1; best <= 60; best += 1) {
    const most = MEDALS.map((m) => limits(best)[m]);
    assert.ok(most.every((n, i) => !i || n > most[i - 1]), `a best of ${best}: ${most}`);
  }
});

test("Goals says one number as a number, and more as the most there may be", () => {
  assert.deepEqual(MEDALS.map((m) => price(m, 13)), ["13", "14", "up to 16", "any solve"]);
  assert.deepEqual(MEDALS.map((m) => price(m, 26)), ["26", "up to 29", "up to 32", "any solve"]);
  assert.deepEqual([0, 1, 2].map((n) => many(n, "pour")), ["0 pours", "1 pour", "2 pours"]);
});

test("the end says the medal and how far from perfect, for one move and for several, with a hint and without", () => {
  const says = (moves, best, one = "pour", hints = 0) => {
    const { name, far } = verdict({ moves, best, one, hints });
    return `${name} ${far}`;
  };
  assert.equal(says(27, 26), "Gold! One pour from perfect.");
  assert.equal(says(27, 25), "Gold! Two pours from perfect.");
  assert.equal(says(26, 26), "Olympian! Perfect. Nobody can do it in fewer.");
  assert.equal(says(14, 13, "stream"), "Gold! One stream from perfect.");
  assert.equal(says(16, 13, "stream"), "Silver! Three streams from perfect.");
  assert.equal(says(40, 13, "stream"), "Bronze! 27 streams from perfect.");
  assert.equal(says(14, 13, "stream", 1), "Gold! One stream from perfect, counting the hint.");
  assert.equal(says(15, 11, "pour", 2), "Bronze! Four pours from perfect, counting 2 hints.");
});

test("while a board is played the medal is the best still to be had, and `left` the moves there are for it", () => {
  assert.deepEqual(within({ moves: 0, hints: 0, best: 11 }, false), { medal: "olympian", left: 11 });
  assert.deepEqual(within({ moves: 10, hints: 0, best: 11 }, false), { medal: "olympian", left: 1 });
  assert.deepEqual(within({ moves: 11, hints: 0, best: 11 }, false), { medal: "gold", left: 1 }, "not solved, it takes one more at least");
  assert.deepEqual(within({ moves: 11, hints: 0, best: 11 }, true), { medal: "olympian", left: 0 }, "solved, it does not");
  assert.deepEqual(within({ moves: 14, hints: 0, best: 11 }, false), { medal: "bronze", left: Infinity });
  for (let best = 1; best <= 30; best += 1) {
    for (let moves = 1; moves <= 50; moves += 1) assert.equal(within({ moves, hints: 0, best }, true).medal, within({ moves: moves - 1, hints: 0, best }, false).medal, "the move that solves a board never costs the medal the bar shows");
  }
});

test("with a hint taken, no medal is promised that perfect play can no longer win", () => {
  assert.deepEqual(within({ moves: 1, hints: 1, best: 7 }, false), { medal: "gold", left: 7 });
  for (let best = 1; best <= 40; best += 1) {
    for (let hints = 0; hints <= 12; hints += 1) {
      const { medal, left } = within({ moves: hints, hints, best }, false);
      assert.equal(medal, medalFor(best + hints, best), `${hints} hints on a best of ${best}, and then a shortest way`);
      assert.ok(left >= best, "and there are moves enough left for it");
    }
  }
});

test("what is kept of the hints is not trusted", () => {
  const jars = [[0, 0, 1, 1], [1, 1, 0, 0], []];
  for (const [hints, shown, want] of [[-3, [], 0], ["x", null, 0], [2.7, "ab", 2], [1, {}, 1], [undefined, undefined, 0]]) {
    const round = new Round(jars, () => {}, { jars, pours: 0, hints, shown, past: [] });
    assert.equal(round.hints, want, JSON.stringify([hints, shown]));
    round.hinted();
    round.restart();
    round.undo();
    assert.equal(round.hints, want + 1);
  }
  const round = new Round(jars, () => {}, { jars, pours: 0, hints: 1, shown: ["a", "b", "c"], past: [{ jars, pours: 0, hints: -9, shown: 7 }] });
  round.undo();
  assert.ok(round.hints >= 0);
});

test("a hint counts once, whatever came between: an undo, a restart taken back, the page opened again", () => {
  const jars = [[0, 0, 1, 1], [1, 1, 0, 0], []];
  const board = { side: 4, streams: [[3, 2], [5, 4], [12, 13]], marked: 0 };
  for (const [open, ask, move, other] of [
    [(saved) => new Round(jars, () => {}, saved), (r) => r.hinted(), (r) => (r.tap(0), r.tap(2)), (r) => r.hinted()],
    [(saved) => new Escape(board, () => {}, saved), (r) => r.hinted(1), (r) => r.tap(1), (r) => r.hinted(2)],
  ]) {
    const again = (r) => open(JSON.parse(JSON.stringify(r.state)));
    let r = open(null);
    ask(r);
    ask(r);
    assert.equal(r.hints, 1, "asked twice");
    r = again(r);
    ask(r);
    assert.equal(r.hints, 1, "and on the page opened again");
    r.restart();
    assert.equal(r.hints, 0);
    r = again(r);
    r.undo();
    ask(r);
    assert.equal(r.hints, 1, "a restart taken back knows what was shown before it");
    r.restart();
    ask(r);
    r.undo();
    assert.equal(r.hints, 1, "the same one before a restart and after it, the restart taken back");
    move(r);
    other(r);
    assert.equal(r.hints, 2, "another one counts");
    r.undo();
    assert.equal(r.hints, 2, "and is not taken back with its move");
    ask(r);
    assert.equal(r.hints, 2);
  }
  const old = new Round(jars, () => {}, { jars, pours: 1, hints: 2, past: [{ jars, pours: 0 }] });
  old.hinted();
  assert.equal(old.hints, 3, "one kept before hints had names counts beside the new ones");
});

test("a hint alone can be begun again, one kept by an older version too", () => {
  const jars = [[0, 0, 1, 1], [1, 1, 0, 0], []];
  const round = new Round(jars, () => {}, { jars, pours: 0, hints: 3, past: [{ jars, pours: 2 }] }); // as main kept a board that was restarted
  assert.deepEqual([round.hints, round.begun], [3, true]);
  round.restart();
  assert.deepEqual([round.hints, round.begun], [0, false]);
  const streams = new Escape({ side: 4, streams: [[3, 2], [5, 4], [12, 13]], marked: 0 }, () => {}, { gone: [], past: [[1]], hints: 2 });
  assert.deepEqual([streams.hints, streams.begun], [2, true]);
  streams.restart();
  assert.deepEqual([streams.hints, streams.begun], [0, false]);
});

test("a hint stays counted when its move is taken back, a board begun again has none, and undo brings them back with the board", () => {
  const round = new Round([[0, 0, 1, 1], [1, 1, 0, 0], []], () => {});
  round.hints += 1;
  round.tap(0); round.tap(2);
  round.undo();
  assert.deepEqual([round.pours, round.hints], [0, 1], "undo and the same pour again is no way round a hint");
  round.tap(0); round.tap(2);
  round.restart();
  assert.deepEqual([round.pours, round.hints], [0, 0]);
  round.undo();
  assert.deepEqual([round.pours, round.hints], [1, 1]);
  round.hints += 1;
  round.undo();
  assert.deepEqual([round.pours, round.hints], [0, 2], "nor is a move before the hint");

  const streams = new Escape({ side: 4, streams: [[3, 2], [5, 4], [12, 13]], marked: 0 }, () => {});
  streams.hints += 1;
  streams.tap(1);
  streams.undo();
  assert.deepEqual([streams.moves, streams.hints], [0, 1]);
  streams.tap(1);
  streams.restart();
  assert.deepEqual([streams.moves, streams.hints], [0, 0]);
  streams.undo();
  assert.deepEqual([streams.moves, streams.hints], [1, 1]);
  streams.hints += 1;
  streams.undo();
  assert.deepEqual([streams.moves, streams.hints], [0, 2], "nor is a stream before the hint");
});

test("of the streams only those up to the marked one count, and what an older version kept is read still", () => {
  const board = { side: 4, streams: [[3, 2], [7, 6], [11, 10]], marked: 1 };
  const streams = new Escape(board, () => {});
  for (const i of [0, 1, 2]) streams.tap(i);
  assert.deepEqual([streams.gone.length, streams.moves], [3, 2]);
  const old = new Escape(board, () => {}, { gone: [0, 1], past: [[], [0]], hints: 0 });
  assert.equal(old.moves, 2);
  old.undo();
  assert.deepEqual([old.gone, old.hints], [[0], 0]);
  assert.deepEqual(new Escape(board, () => {}, { gone: [0], past: [{ gone: [9] }], hints: 0 }).gone, [], "but no step that cannot have been");
});

test("the medals are on until they are switched off, and Goals is open until the first board with them is solved", () => {
  const store = (v) => ({ getItem: () => (v ? JSON.stringify(v) : null) });
  assert.deepEqual([readBox(store()).medals, readBox(store()).goals], [true, "first"]);
  assert.deepEqual([readBox(store({ medals: false, goals: "open" })).medals, readBox(store({ goals: "open" })).goals], [false, "open"]);
  assert.equal(readBox(store({ goals: "ajar" })).goals, "first");
});

test("the beats come in their order, each once, and with no motion only those that are no roll of clicks", () => {
  const list = [[0.2, "krotala"], [LANDS_S, "drum"], [0.9, "organ"]];
  const heard = [];
  const pass = beats(list, (name) => heard.push(name), false);
  for (const t of [0, 0.1, 0.25, 0.25, 2, 3]) pass(t);
  assert.deepEqual(heard.splice(0), ["krotala", "drum", "organ"]);
  beats(list, (name) => heard.push(name), true)(9);
  assert.deepEqual(heard, ["drum", "organ"]);
  assert.equal(list.length, 3);
});

test("a finish grows with the medal, and a board without one has the least", () => {
  const all = MEDALS.map(much);
  assert.ok(all.every((n, i) => !i || n < all[i - 1]));
  assert.equal(much(null), much("bronze"));
});
