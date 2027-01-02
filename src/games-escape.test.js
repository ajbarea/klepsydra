// Escape's rules (#1000).
import assert from "node:assert/strict";
import { test } from "node:test";
import { Escape, beside, inTheWay, nearest, wayOut } from "./fleet/games/escape-rules.js";
import { waters } from "./fleet/games/escape-scene.js";
import { ownOf, readBox } from "./fleet/games/keep.js";

// The engine's third lesson: the head of 0 points up at 1, 1 runs right into 2, and 2 is free.
const BOARD = { side: 5, streams: [[12, 17, 16], [8, 7, 6, 5], [4, 9, 14, 19]], marked: 0, chain: 2, first: 2 };
const played = (saved) => {
  const told = [];
  return { told, game: new Escape(BOARD, (e) => told.push(e), saved) };
};

test("a way out goes straight on from the head to the edge", () => {
  assert.deepEqual(wayOut(5, [12, 17]), [7, 2]);
  assert.deepEqual(wayOut(5, [8, 7]), [9]);
  assert.deepEqual(wayOut(5, [4, 9]), []);
  assert.deepEqual(wayOut(5, [5, 6]), [], "it does not wrap round to the row above");
  assert.deepEqual(inTheWay(BOARD), [[1], [2], []]);
});

test("a stream leaves when nothing is in its way, and bumps into the nearest when something is", () => {
  const { game, told } = played();
  game.tap(0); game.tap(1); game.tap(2);
  assert.deepEqual(told, [{ kind: "bump", at: 0, by: 1 }, { kind: "bump", at: 1, by: 2 }, { kind: "leave", at: 2, freed: false }]);
  game.tap(2);
  assert.equal(told.length, 3, "one that has left is not there");
  game.tap(1); game.tap(0);
  assert.deepEqual(told.at(-1), { kind: "leave", at: 0, freed: true });
  assert.deepEqual([game.solved, game.empty, game.sent], [true, true, 3]);
});

test("a hint shows one that can leave and must", () => {
  const { game } = played();
  const seen = [];
  while (!game.solved) { seen.push(game.first()); game.tap(game.first()); }
  assert.deepEqual(seen, [2, 1, 0]);
  assert.equal(game.sent, BOARD.first + 1, "following it frees the marked one in the fewest");
});

test("undo takes back a stream, and a restart", () => {
  const { game } = played();
  game.tap(2); game.tap(1); game.restart();
  assert.deepEqual(game.gone, []);
  game.undo();
  assert.deepEqual(game.gone, [2, 1]);
  game.undo(); game.undo(); game.undo();
  assert.deepEqual(game.gone, []);
});

test("a kept game goes on; one that could not have come about begins anew", () => {
  const { game } = played();
  game.tap(2); game.tap(1);
  const kept = JSON.parse(JSON.stringify(game.state));
  assert.deepEqual(played(kept).game.state, game.state);
  for (const bad of [{}, { ...kept, gone: [1, 2] }, { ...kept, gone: [2, 2] }, { ...kept, gone: [7] }, { ...kept, gone: "2" }, { ...kept, past: 1 }, { ...kept, past: [[0]] }, { ...kept, gone: [2, 1.5] }, { ...kept, gone: ["2"] }]) {
    assert.deepEqual(played(bad).game.gone, [], JSON.stringify(bad));
  }
});

test("all that are left go as one step, each after those in its way", () => {
  const { game, told } = played();
  game.tap(2);
  game.flood();
  assert.deepEqual(told.at(-1), { kind: "flood", all: [{ at: 1, by: [] }, { at: 0, by: [1] }], freed: true });
  assert.deepEqual([game.empty, game.first()], [true, -1]);
  game.flood();
  assert.equal(told.length, 2, "none is left to send off");
  game.undo();
  assert.deepEqual(game.gone, [2]);
});

test("once the marked one is free there is nothing to hint at, and what is kept says so", () => {
  const board = { side: 4, streams: [[0, 1], [6, 5], [11, 10]], marked: 0, chain: 0, first: 0 };
  const game = new Escape(board, () => {});
  assert.equal(game.first(), 0);
  game.tap(0);
  assert.deepEqual([game.first(), game.sent, game.state.freed], [-1, 1, true]);
});

test("an arrow key reaches the stream that lies beside this one, wherever its head is", () => {
  // 0 points up from (1,1) and lies down to (1,3); 1 lies along its right side with its head far off, at (4,4).
  const board = { side: 5, streams: [[6, 11, 16], [24, 23, 22, 17, 12], [20, 21]] };
  assert.equal(beside(board, [], 0, 1, 0), 1, "beside its body, not only its head");
  assert.equal(beside(board, [], 0, 0, 1), 2, "past its own squares");
  assert.equal(beside(board, [], 0, -1, 0), 2, "none is straight that way: the nearest head");
  assert.equal(beside(board, [1], 0, 1, 0), -1);
  assert.equal(beside(board, [], 0, 0, -1), -1);
});

test("the keys go on to the one that a stream held back", () => {
  const { game } = played();
  game.tap(2);
  assert.equal(game.after(2), 1);
  game.tap(1);
  assert.equal(game.after(1), 0);
  const free = new Escape({ side: 4, streams: [[0, 1], [6, 5], [15, 14]], marked: 0 }, () => {});
  free.tap(0);
  assert.equal(free.after(0), 1, "it held none back: the nearest");
  free.flood();
  assert.equal(free.after(0), -1);
});

test("an arrow key goes to the nearest head that way, one straight ahead first", () => {
  // Heads at (2,2), (3,1) and (4,0), and one more straight above the first.
  const board = { side: 5, streams: [[12, 17], [8, 7], [4, 9], [2, 1]] };
  assert.equal(nearest(board, [], 0, 0, -1), 3, "straight up, though (3,1) is nearer");
  assert.equal(nearest(board, [3], 0, 0, -1), 1);
  assert.equal(nearest(board, [], 0, 1, 0), 1);
  assert.equal(nearest(board, [], 0, -1, 0), -1, "none is that way");
  assert.equal(nearest(board, [1], 0), 3, "whichever way");
  assert.equal(nearest(board, [1, 2, 3], 0), -1, "it is the last");
});

test("each game's own boards and records are kept apart, and what is wrong of one leaves the other", () => {
  const read = (v) => readBox({ getItem: () => JSON.stringify(v) });
  const old = read({ lessons: 3, tab: "large", tally: { large: { solved: 2, fewest: 1 } } });
  assert.deepEqual([old.game, ownOf(old, "pour").tab, ownOf(old, "escape").lessons, ownOf(old, "escape").tab], ["pour", "large", 0, null], "what the first version kept is Pour's");
  const both = read({ lessons: 3, game: "escape", escape: { lessons: 2, tab: "day", boards: { day: { number: 1 } }, left: [], other: 1 } });
  assert.deepEqual([both.game, both.lessons], ["escape", 3]);
  assert.deepEqual(ownOf(both, "escape"), { lessons: 2, tab: "day", calendar: false, boards: { day: { number: 1 } }, left: {}, tally: {} });
  for (const bad of [null, 3, [], "x", { tab: "huge", lessons: "2", boards: [] }]) {
    const got = read({ tab: "small", game: "chess", escape: bad });
    assert.deepEqual([got.game, got.tab, got.escape], ["pour", "small", read({}).escape], JSON.stringify(bad));
  }
  const one = read({});
  one.escape.boards.day = 1;
  one.boards.small = 1;
  assert.deepEqual([read({}).escape.boards, read({}).boards, one.escape.boards], [{}, {}, { day: 1 }], "no two states share a part");
});

test("no two streams that touch have the same water, where the first that fits would run out", () => {
  // The engine's Small board 10: taken in their order, each with the first water its neighbors leave, two that touch would share one.
  const board = { side: 7, marked: 2, streams: [[27, 34, 41, 48, 47, 46, 39, 32, 25, 18], [22, 21, 28, 35, 42, 43, 44, 45, 38, 31], [29, 30, 37, 36], [19, 12, 5, 4, 3, 2, 9, 16, 17, 10], [1, 0, 7, 8, 15, 14], [40, 33, 26], [6, 13, 20], [24, 23]] };
  const got = waters(board);
  const on = new Map(board.streams.flatMap((s, i) => s.map((at) => [at, i])));
  for (const [at, i] of on) for (const to of [at % 7 < 6 ? at + 1 : -1, at + 7]) {
    const k = on.get(to);
    if (k !== undefined && k !== i && i !== 2 && k !== 2) assert.notEqual(got[i], got[k], `${i} and ${k}`);
  }
  assert.ok(got.every((k) => k >= 0 && k < 4));
});

test("the steps back that are kept have an end", () => {
  const { game } = played();
  for (let n = 0; n < 300; n += 1) (game.begun ? game.restart() : game.tap(2));
  assert.equal(game.past.length, 200);
});
