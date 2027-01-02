// The calendar of the daily boards (#1313): its days, the solves that are kept, and the vessels they fill.
import assert from "node:assert/strict";
import { test } from "node:test";
import { FIRST, LEASE, createDays, dayAfter, daysIn, isDay, isSpan, joined, monthAfter, newestOpen, readDay, weekdayOf } from "./fleet/games/days.js";
import { Round, played, wayOf } from "./fleet/games/rules.js";
import { ALL, PRIZE, VESSELS, drawVessel, heightOf, lopsided, sideOf, sizeIn } from "./fleet/games/vessels.js";

const quiet = { warn() {}, warnRepeat() {} };
/** A browser's store that takes `room` characters. */
function store(room = Infinity, first = {}) {
  const all = new Map(Object.entries(first));
  const s = { getItem: (k) => all.get(k) ?? null, removeItem: (k) => (all.delete(k), delete s[k]) };
  s.setItem = (k, v) => {
    if (v.length > s.room) throw new DOMException("full", "QuotaExceededError");
    all.set(k, v);
    s[k] = v;
  };
  s.room = Infinity;
  for (const [k, v] of Object.entries(first)) s.setItem(k, v);
  s.room = room;
  for (const k of ["getItem", "setItem", "removeItem", "room"]) Object.defineProperty(s, k, { enumerable: false });
  return s;
}

test("the days follow each other through months, leap years and changes of the clock", () => {
  const zone = process.env.TZ;
  for (const tz of ["UTC", "America/New_York", "Pacific/Auckland", "America/Sao_Paulo", "Pacific/Apia"]) {
    process.env.TZ = tz;
    let many = 0;
    for (let d = FIRST, was = 0; d < 20310101; was = d, d = dayAfter(d, 1)) {
      assert.ok(isDay(d) && d > was, `${d} in ${tz}`);
      if (was) assert.equal(weekdayOf(d), (weekdayOf(was) + 1) % 7, `${d} in ${tz}`);
      assert.equal(dayAfter(dayAfter(d, 1), -1), d);
      many += 1;
    }
    assert.equal(many, 365 * 5 + 1, tz);
  }
  if (zone === undefined) delete process.env.TZ;
  else process.env.TZ = zone;
  assert.equal(weekdayOf(20270101), 5);
  assert.deepEqual([202602, 202802, 202604, 202612].map(daysIn), [28, 29, 30, 31]);
  assert.deepEqual([monthAfter(202612, 1), monthAfter(202701, -1), monthAfter(202603, -12)], [202701, 202612, 202503]);
  for (const no of [20251231, 20260229, 20261301, 20260100, 2026, null, "20260101", 20260101.5, NaN]) assert.equal(isDay(no), false, String(no));
});

test("a record is read piece by piece: what is broken is unknown, and the day is solved all the same", () => {
  const good = { moves: 3, fewest: 2, hints: 1, way: "0120", on: 20270103 };
  assert.deepEqual(readDay(good), good);
  const none = { moves: null, fewest: null, hints: null, way: null, on: null };
  for (const bad of [null, undefined, 7, "x", [], {}, { moves: -1, fewest: "2", hints: {}, way: 5, on: 20270230 }]) assert.deepEqual(readDay(bad), none, JSON.stringify(bad));
  assert.equal(readDay({ ...good, way: "01" }).way, null, "a way that is cut is not theirs");
  assert.equal(readDay({ ...good, way: "01x0" }).way, null);
  assert.equal(readDay({ ...good, hints: 9 }).hints, null);
});

test("two records of a day join to one, in any order and however often", () => {
  const all = [{ moves: 15, fewest: 13, hints: 0, way: "01".repeat(15), on: 20270105 }, { moves: 14, fewest: null, hints: 1, way: "02".repeat(13), on: 20270107 }, { moves: 14, fewest: 13, hints: 0, way: "03".repeat(14), on: 20270106 }, { moves: 14, hints: 0, way: null }, { moves: 14, hints: 0, way: "04".repeat(14) }, null].map(readDay);
  for (const a of all) {
    assert.deepEqual(joined(a, a), a);
    for (const b of all) {
      assert.deepEqual(joined(a, b), joined(b, a));
      for (const c of all) assert.deepEqual(joined(joined(a, b), c), joined(a, joined(b, c)));
    }
  }
  assert.deepEqual(all.reduce(joined), { moves: 14, fewest: 13, hints: 0, way: "03".repeat(14), on: 20270105 }, "the fewest moves, with the fewest hints, and the day it was first solved");
});

test("where there is no database, each solve has an entry of its own beside it; a full store says no once, and the next save takes it along", async () => {
  const kept = store();
  const days = createDays("pour", { storage: () => kept, log: quiet });
  const solve = { moves: 14, fewest: 13, hints: 0, way: "01".repeat(14), on: 20270102 };
  assert.equal(await days.keep(20270102, solve), true);
  assert.deepEqual(JSON.parse(kept.getItem("klepsydra.day.pour.20270102")), solve);
  kept.room = 10;
  assert.equal(await days.keep(20270103, solve), false, "full: it is told");
  assert.equal(days.solved(20270103), true, "and counts all the same");
  kept.room = Infinity;
  assert.equal(await days.keep(20270104, solve), true);
  assert.ok(kept.getItem("klepsydra.day.pour.20270103"), "the one that was owed went with it");

  // another window: each day is read alone, and one that is broken costs no other
  kept.setItem("klepsydra.day.pour.20270105", "{\"moves\":1");
  kept.setItem("klepsydra.day.pour.20279999", "{}");
  kept.setItem("klepsydra.day.escape.20270106", "{}");
  const other = createDays("pour", { storage: () => kept, log: quiet });
  await other.read();
  assert.deepEqual([2, 3, 4, 5, 6].map((d) => other.solved(20270100 + d)), [true, true, true, true, false]);
  assert.deepEqual(other.get(20270102), solve);
  assert.equal(other.get(20270105).moves, null);
  assert.equal(other.count(202701), 4);
  // both windows solve one day: neither write loses the better one
  await other.keep(20270102, { ...solve, moves: 13, way: "02".repeat(13) });
  await days.keep(20270102, { ...solve, moves: 16, way: "03".repeat(16) });
  assert.equal(JSON.parse(kept.getItem("klepsydra.day.pour.20270102")).moves, 13);
});

test("of two boards half played of one day the further one stays, unless one goes on from the other, and one that retraces the solve takes no other's place", async () => {
  const kept = store();
  const window = () => createDays("pour", { storage: () => kept, wayTo: (b) => b.way ?? null, log: quiet });
  const board = (pours, more = {}) => ({ number: 20270110, jars: [[0]], pours, past: [], ...more });
  const stored = () => JSON.parse(kept.getItem("klepsydra.half.pour.20270110")).pours;
  const [one, two] = [window(), window()];
  assert.equal(await two.leave(20270110, board(9)), true);
  await one.leave(20270110, board(1));
  assert.equal(stored(), 9, "an older window's board takes no further one's place");
  assert.equal((await one.half(20270110)).pours, 9, "and its own page goes on with the further one, too");
  const three = window();
  await three.read();
  assert.equal(three.begun(20270110), true);
  const nine = await three.half(20270110);
  assert.equal(nine.pours, 9);
  await window().leave(20270110, board(4, { from: nine.at })); // the page was loaded again in between
  assert.equal(stored(), 4, "who went on from it may have begun again");
  three.keep(20270110, { moves: 14, way: "01".repeat(14) });
  const back = board(12, { way: "01".repeat(12) });
  await three.leave(20270110, back);
  assert.equal(stored(), 4, "a solved board taken back does not replace it");
  assert.equal((await three.further(20270110, back)).pours, 4, "nor does one go on with it");
  const own = board(3, { way: "020304" });
  assert.equal(await three.further(20270110, own), own, "a try of its own goes on as it is");
  await one.leave(20270110, null); // a window that knows of none
  assert.equal(kept.getItem("klepsydra.half.pour.20270110"), null);
  assert.equal(await window().half(20270110), null);
  await three.leave(20270110, board(5, { way: "01".repeat(5) }));
  const again = await three.further(20270110, board(6, { way: "01".repeat(6) }));
  assert.deepEqual([again.pours, again.from === (await three.half(20270110)).at], [6, true], "the same pours made once more are gone on with, the further ones");
  assert.equal((await three.further(20270110, board(2, { way: "0101" }))).pours, 5);
  await three.leave(20270110, board(2));
  assert.equal(stored(), 2, "but is replaced by one");
  await three.finish(20270110, true);
  assert.equal(stored(), 2, "the kept solve made once more takes no other try away");
  await three.leave(20270110, null);
  await three.leave(20270110, board(5, { way: "01".repeat(5) }));
  await three.finish(20270110, true);
  assert.equal(three.begun(20270110), false, "but the one that it finished");
  await three.leave(20270110, board(5, { way: "01".repeat(5) }));
  const finishing = three.finish(20270110, true);
  await Promise.all([finishing, three.leave(20270110, board(6))]);
  assert.equal(three.begun(20270110), true, "and not one that came while it looked");
  await three.leave(20270110, board(2));
  await three.finish(20270110, false);
  assert.equal(three.begun(20270110), false, "and a new way takes any");
  kept.room = 5;
  assert.equal(await three.leave(20270111, board(3)), false, "one that no store takes is told");
  assert.equal((await three.half(20270111)).pours, 3, "and is there while the page is");
});

test("a store that is denied stops nothing", async () => {
  const days = createDays("pour", { storage: () => { throw new DOMException("denied", "SecurityError"); }, log: quiet });
  await days.read();
  assert.equal(await days.keep(20270102, { moves: 3 }), false);
  assert.equal(days.solved(20270102), true);
});

test("the day to begin with is the newest that is not solved, and never a later one", () => {
  const days = createDays("pour", { storage: () => store(), log: quiet });
  days.keep(20270103, { moves: 3 });
  days.keep(20270102, { moves: 3 });
  assert.equal(newestOpen(days, 20270103), 20270101);
  assert.equal(newestOpen(days, 20270104), 20270104);
  days.keep(20270101, { moves: 3 });
  assert.equal(newestOpen(days, 20270103), 20261231, "over the new year");
  assert.equal(newestOpen(days, 20270103, 20270101), null);
  assert.equal(days.last, 20270103);
});

// ------------------------------------------------------------ the pours of a solve
const START = [[0, 1, 0, 1], [1, 0, 1, 0], [], []];
/** Play `pours` on `round`. */
const play = (round, ...pours) => {
  for (const [a, b] of pours) {
    round.tap(a);
    round.tap(b);
  }
};
const WAY = [[0, 2], [1, 3], [0, 3], [1, 2], [0, 2], [1, 3], [0, 3], [1, 2]];

test("the player's own pours are found among the steps: not what was undone, left by a restart, or by a way back", () => {
  const round = new Round(START, () => {});
  play(round, [0, 2]);
  round.undo();
  play(round, WAY[0], WAY[1], WAY[2]);
  round.restart();
  play(round, [1, 2], [0, 3]);
  round.back(round.past.findLastIndex((p) => p.pours === 2 && p.jars[0].length === 3 && p.jars[2][0] === 1)); // the two before the third, in the first try
  play(round, ...WAY.slice(2));
  assert.equal(round.solved, true);
  assert.deepEqual(wayOf(round.state), WAY);
  assert.deepEqual(wayOf(JSON.parse(JSON.stringify(round.state))), WAY, "as it is kept, too");
  const again = played(START, WAY);
  assert.deepEqual([again.jars, again.pours], [round.jars, WAY.length]);
  assert.equal(new Round(START, () => {}, again).solved, true, "and laid out again it is solved");
});

test("steps that do not go back to the start give no way, and pours that solve nothing are not theirs", () => {
  const round = new Round(START, () => {});
  play(round, ...WAY);
  const { jars, pours, past } = round.state;
  assert.equal(wayOf({ jars, pours, past: past.slice(2) }), null);
  assert.equal(played(START, WAY.slice(0, -1)), null);
  assert.equal(played(START, [[0, 1]]), null);
  assert.equal(played(START, [[9, 1]]), null);
  assert.equal(played(START, [[0, 0]]), null);
});

// ------------------------------------------------------------ the vessels
/** A canvas that only counts. */
const pen = () => new Proxy({}, { get: (_, k) => (k === "createLinearGradient" ? () => ({ addColorStop() {} }) : () => {}), set: () => true });

test("a month of 28, 29, 30 or 31 days fills its vessel to the brim, and never looks full a day early", () => {
  assert.equal(VESSELS.length, 12);
  assert.equal(new Set(VESSELS.map((v) => v.name)).size, 12);
  for (const n of [28, 29, 30, 31]) {
    assert.equal(heightOf(0, n), 0);
    assert.equal(heightOf(n, n), 1);
    for (let d = 1; d <= n; d += 1) assert.ok(heightOf(d, n) > heightOf(d - 1, n), `day ${d} of ${n} is seen`);
    for (const [m, v] of VESSELS.entries()) for (const [w, h] of [[560, 620], [374, 245], [128, 111], [72, 80]]) {
      const at = (d) => drawVessel(pen(), m, { x: 0, y: 0, w, h }, { up: heightOf(d, n), days: n });
      const [full, early] = [at(n), at(n - 1)];
      assert.ok(Math.abs(full.surface.y - full.mouth.y) < 1e-9, `${v.name}, ${n} days: to the brim`);
      assert.ok(early.surface.y - early.mouth.y >= 0.05 * sizeIn(m, w, h) && early.surface.y - early.mouth.y > 1.5, `${v.name}, ${n - 1} of ${n} at ${w}x${h}: ${early.surface.y - early.mouth.y} px are left`);
    }
  }
});

test("a vessel's room lies inside its clay", () => {
  assert.equal(ALL[PRIZE].name, "Prize amphora");
  for (const v of ALL) for (const [y, w] of v.in) {
    const i = Math.max(1, v.out.findIndex((p) => p[0] >= y));
    const [[y0, w0], [y1, w1]] = [v.out[i - 1], v.out[i]];
    assert.ok(w < w0 + ((w1 - w0) * (y - y0)) / (y1 - y0), `${v.name} at ${y}`);
  }
});

test("what runs over a vessel follows its clay from the lip to the ground", () => {
  for (const [m, v] of ALL.entries()) {
    const side = sideOf(m, 40);
    assert.equal(side.length, 41);
    assert.deepEqual(side[0], v.out.at(-1), `${v.name}: from the lip`);
    assert.ok(side.every(([y, w], i) => w > 0 && (i === 0 || y < side[i - 1][0])), `${v.name}: always down, and always beside clay`);
    assert.equal(side.at(-1)[0], 0);
  }
});

test("only what has a handle on one side turns round on its way: the others keep the shape they are known by", () => {
  assert.deepEqual(ALL.filter((_, m) => lopsided(m)).map((v) => v.name), ["Oinochoe", "Hydria", "Lekythos", "Aryballos"]);
});

test("a tilted vessel keeps its liquid level", () => {
  const drawn = (lean) => {
    const path = [];
    const g = new Proxy({}, { get: (_, k) => (k === "createLinearGradient" ? () => ({ addColorStop() {} }) : k === "lineTo" ? (...p) => path.push(p) : () => {}), set: () => true });
    const at = drawVessel(g, 0, { x: 0, y: 0, w: 400, h: 400 }, { up: 0.5, lean });
    return { ...at, path };
  };
  const turned = ([x, y], a) => x * Math.sin(a) + y * Math.cos(a); // how low a point of the picture is once it is turned by `a`
  for (const lean of [0.4, -0.4]) {
    const { surface, high, path } = drawn(lean);
    const mid = (400 - surface.y) / high; // the vessel is drawn in its own lengths, upwards
    const top = path.filter(([x, y]) => Math.abs(turned([x, mid - y], lean)) < 1e-9 && Math.abs(x) > 0.1);
    assert.ok(top.length >= 10, `leaning by ${lean}, its surface is level: ${top.length} points of it`);
  }
});

// ------------------------------------------------------------ the two stores together
/** As much of IndexedDB as days.js asks for. One transaction comes after the other; `refuses` aborts those that write. */
const all = { days: new Map(), half: new Map(), refuses: false, held: null, lost: false };
let queue = Promise.resolve(); // one for every connection, as the browser has it
function base() {
  all.days.clear();
  all.half.clear();
  const key = (k) => k.join();
  const db = {
    transaction(name, mode) {
      if (all.lost) throw new DOMException("closing", "InvalidStateError");
      const asks = [];
      const ask = (find) => (asks.push({ find }), asks.at(-1));
      const at = all[name];
      const work = {
        objectStore: () => ({
          get: (k) => ask(() => structuredClone(at.get(key(k)))),
          put: (v) => ask(() => void at.set(key([v.game, v.day]), structuredClone(v))),
          delete: (k) => ask(() => void at.delete(key(k))),
          getAll: (range) => ask(() => structuredClone([...at.values()].filter(range))),
          getAllKeys: (range) => ask(() => [...at.values()].filter(range).map((v) => [v.game, v.day])),
        }),
      };
      queue = queue.then(async () => {
        if (mode === "readwrite") await all.held;
        if (mode === "readwrite" && all.refuses) return work.onabort(Object.assign(work, { error: new DOMException("full", "QuotaExceededError") }));
        for (const a of asks) { // one that is asked in an answer comes after it
          await null;
          a.result = a.find();
          a.onsuccess?.();
        }
        return work.oncomplete();
      });
      return work;
    },
  };
  globalThis.indexedDB = { open: () => (queueMicrotask(() => ask.onsuccess()), ask) };
  const ask = { result: db };
  globalThis.IDBKeyRange = { bound: ([game, from = 0], [, to]) => (v) => v.game === game && v.day >= from && (Array.isArray(to) || v.day <= to) };
}
const settled = () => new Promise((ok) => setTimeout(ok, 30));

test("an entry leaves localStorage only once all it says is in the database", async () => {
  const kept = store();
  base();
  const window = () => createDays("pour", { storage: () => kept, log: quiet });
  const best = { moves: 13, fewest: 13, hints: 0, way: "01".repeat(13), on: 20270107 };
  const names = () => Object.keys(kept);
  all.refuses = true;
  assert.equal(await window().keep(20270107, best), true);
  assert.equal(all.days.size, 0);
  assert.deepEqual(names(), ["klepsydra.day.pour.20270107"]);

  // the same day again, from a page that has not read the entry, with less to say of it
  all.refuses = false;
  await window().keep(20270107, { moves: 16 });
  assert.deepEqual(readDay(all.days.get("pour,20270107")), best, "the pours, the better count and the day it was solved");
  assert.deepEqual(names(), []);
  await window().keep(20270107, { moves: 15 });
  assert.deepEqual(readDay(all.days.get("pour,20270107")), best, "nor does a page that knows less of it than the database");

  // and a board half played
  const board = (pours) => ({ number: 20270108, jars: [[0]], pours, past: [] });
  all.refuses = true;
  await window().leave(20270108, board(9));
  all.refuses = false;
  await window().leave(20270108, board(1));
  assert.equal(all.half.get("pour,20270108").pours, 9);
  assert.deepEqual(names(), []);

  // one that was refused goes in when the page is there again, and both are read before that
  all.refuses = true;
  await window().keep(20270109, best);
  await window().leave(20270110, board(5));
  const again = window();
  await again.read();
  assert.deepEqual([again.known, again.solved(20270107), again.solved(20270109), again.begun(20270110)], [true, true, true, true]);
  assert.equal((await again.half(20270110)).pours, 5);
  all.refuses = false;
  await again.read();
  await settled();
  assert.deepEqual([names(), all.days.size, all.half.size], [[], 2, 2]);

  // solved in a window that did not know of the half-played one: it is no more
  await window().leave(20270110, null);
  assert.equal(await window().half(20270110), null);
});

test("what both stores refused is tried again, until one takes it", async () => {
  const kept = store();
  base();
  let heard = 0;
  const days = createDays("pour", { storage: () => kept, retry: 5, log: quiet, changed: () => (heard += 1) });
  kept.room = 5;
  all.refuses = true;
  assert.equal(await days.keep(20270107, { moves: 14 }), false);
  assert.equal(await days.leave(20270108, { number: 20270108, jars: [[0]], pours: 3, past: [] }), false);
  await settled();
  assert.deepEqual([days.owes(20270107), days.owes(20270107, "solve"), days.owes(20270108), days.owes(20270108, "solve"), all.days.size, heard], [true, true, true, false, 0, 0]);
  all.refuses = false;
  await settled();
  assert.deepEqual([days.owes(20270107), all.days.size, all.half.size, heard], [false, 1, 1, 1]);

  const slow = createDays("pour", { storage: () => kept, wayTo: (b) => b.way ?? null, retry: 1e6, log: quiet, changed: () => (heard += 1) });
  await slow.keep(20270106, { moves: 14, way: "01".repeat(14) });
  await slow.read();
  all.refuses = true;
  await slow.leave(20270109, { number: 20270109, jars: [[0]], pours: 3, past: [] });
  all.refuses = false;
  heard = 0;
  await slow.read(); // the window is looked at again, long before the next try
  await settled();
  assert.deepEqual([slow.owes(20270109), all.half.size, heard], [false, 2, 1], "looked at again, it tries at once, and is heard of");

  // the database gives nothing: what the box has is gone on with, and without it the player is told
  await slow.leave(20270106, { number: 20270106, jars: [[0]], pours: 3, past: [] });
  all.lost = true;
  const own = { jars: [[0]], pours: 1, past: [], way: "01" };
  assert.equal((await slow.further(20270106, own)).pours, 1);
  await assert.rejects(slow.further(20270106, null));
  all.lost = false;
  await days.leave(undefined, { jars: [[0]], pours: 3, past: [] });
  assert.equal(all.half.size, 3, "a board of no day is not kept");
});

test("nobody waits for a slow database, and what changes meanwhile is left alone", async () => {
  const kept = store();
  const entry = "klepsydra.day.pour.20270107";
  const hold = () => {
    let go;
    all.held = new Promise((ok) => (go = ok));
    return () => ((all.held = null), go());
  };
  base();
  kept.setItem(entry, JSON.stringify({ moves: 15 }));
  let go = hold();
  const days = createDays("pour", { storage: () => kept, retry: 5, log: quiet });
  days.read();
  await settled();
  assert.deepEqual([days.known, days.solved(20270107)], [true, true], "what localStorage has is known before it is in the database");
  kept.setItem(entry, JSON.stringify({ moves: 13 })); // another window's
  go();
  await settled();
  assert.equal(JSON.parse(kept.getItem(entry)).moves, 13, "an entry that is another's by now stays");

  const board = (day) => ({ number: day, jars: [[0]], pours: 3, past: [] });
  kept.room = 5;
  all.refuses = true;
  for (const day of [20270110, 20270111]) await days.leave(day, board(day));
  assert.equal(days.owes(20270111), true);
  all.refuses = false;
  go = hold();
  await settled(); // it is trying the first again
  const gone = days.leave(20270111, null);
  go();
  await gone;
  await settled();
  assert.deepEqual([[...all.half.keys()], days.begun(20270111), days.owes(20270110)], [["pour,20270110"], false, false], "one that was let go meanwhile does not come back");
});

test("two windows that write one day at once lose nothing", async () => {
  const kept = store();
  base();
  const window = () => createDays("pour", { storage: () => kept, log: quiet });
  const solve = (moves, on) => ({ moves, fewest: 13, hints: 0, way: "01".repeat(moves), on });
  const [one, two] = [window(), window()];
  assert.deepEqual(await Promise.all([one.keep(20270107, solve(15, 20270109)), two.keep(20270107, solve(13, 20270110)), one.keep(20270108, solve(14, 20270110)), two.read()]), [true, true, true, undefined]);
  assert.deepEqual(readDay(all.days.get("pour,20270107")), { ...solve(13, 20270109) });
  assert.equal(all.days.size, 2);
  await two.read();
  assert.equal(two.count(202701), 2);
});

// ------------------------------------------------------------ the finish of a month and of a year
const SOLVE = { moves: 14, fewest: 13, hints: 0, way: "01".repeat(14), on: 20270102 };
/** The days from `from` to `to`, straight into the database, as they were before finishes were kept. */
const before = (from, to, game = "pour") => {
  for (let d = from; d <= to; d = dayAfter(d, 1)) all.days.set(`${game},${d}`, { ...SOLVE, game, day: d });
};
const stepIn = (span) => all.days.get(`pour,${span}`)?.step;

test("what a finish is kept under is no day: an older klepsydra passes it over", () => {
  for (const yes of [202601, 202612, 202701, 2026, 2027]) assert.deepEqual([isSpan(yes), isDay(yes)], [true, false], String(yes));
  for (const no of [202600, 202700, 202613, 2025, 202512, 20260101, 10_000, null, "202601", 2026.5]) assert.equal(isSpan(no), false, String(no));
});

test("a finish is earned by the last day, whichever that is, and begins once in all windows", async () => {
  for (const last of [20270201, 20270213, 20270228]) {
    base();
    before(20270201, 20270228);
    all.days.delete(`pour,${last}`);
    before(20270201, 20270228, "escape"); // another game's year is its own
    const kept = store();
    const window = () => createDays("pour", { storage: () => kept, log: quiet });
    const [one, two] = [window(), window()];
    await Promise.all([one.read(), two.read()]);
    assert.deepEqual([one.full(202702), one.due()], [false, null]);
    await one.keep(last, SOLVE);
    await two.read();
    assert.deepEqual([one.due(), two.due(), stepIn(202702), one.begunWith(202702)], [202702, 202702, 0, false]);
    const got = await Promise.all([one.begin(202702), two.begin(202702)]);
    assert.equal(got[0] === 0 && got[1] > LEASE - 1000 && got[1] <= LEASE, true, `one of two windows, and the other knows when to ask again: ${got}`);
    await one.shown(202702);
    await one.seen(202702);
    await two.read();
    assert.deepEqual([one.due(), two.due(), one.begunWith(202702)], [null, null, true]);
    await one.keep(last, { ...SOLVE, moves: 13, way: "02".repeat(13) });
    const later = window();
    await later.read();
    assert.deepEqual([later.due(), await later.begin(202702)], [null, null], "nor is it earned again by a better solve");
  }
});

test("two windows that each bring one of the last two days earn it, though neither had the other's", async () => {
  base();
  before(20260301, 20260329);
  const kept = store();
  const [one, two] = [0, 0].map(() => createDays("pour", { storage: () => kept, log: quiet }));
  await Promise.all([one.read(), two.read()]);
  await one.keep(20260330, SOLVE);
  await two.keep(20260331, SOLVE);
  assert.deepEqual([stepIn(202603), two.due()], [0, null]);
  await two.read();
  assert.equal(two.due(), 202603);
});

test("a month that was full before is not owed: its finish waits to be asked for", async () => {
  base();
  before(20260101, 20261231);
  const days = createDays("pour", { storage: () => store(), log: quiet });
  await days.read();
  await days.keep(20260105, { ...SOLVE, moves: 13, way: "02".repeat(13) });
  assert.deepEqual([days.full(202601), days.full(2026), days.due(), days.begunWith(202601), stepIn(202601)], [true, true, null, false, undefined]);
  await days.seen(202601);
  assert.deepEqual([days.begunWith(202601), stepIn(202601), days.due()], [true, 2, null]);
});

/** Windows on one store, January 2027 full but for its last day, which the first of them solves. */
async function january(many = 1, kept = store()) {
  base();
  before(20270101, 20270130);
  const window = async () => {
    const days = createDays("pour", { storage: () => kept, log: quiet });
    await days.read();
    return days;
  };
  const all = [];
  for (let n = 0; n < many; n += 1) all.push(await window());
  await all[0].keep(20270131, SOLVE);
  for (const w of all) await w.read();
  return { window, kept, windows: all };
}
const JAN = 202701;

test("cut before its name was there, a finish is owed once more, and no third time", async () => {
  const { window, windows: [days] } = await january();
  assert.equal(await days.begin(JAN), 0);
  await days.shown(JAN);
  assert.deepEqual([stepIn(JAN), days.lent(JAN)], [1, true]);
  await days.release(JAN);
  const next = await window();
  assert.deepEqual([next.due(), await next.begin(JAN)], [JAN, 0]);
  await next.shown(JAN);
  assert.deepEqual([next.due(), next.lent(JAN)], [null, false], "what is on for the last time is not taken away because the window is left");
  await next.release(JAN);
  const last = await window();
  assert.deepEqual([last.due(), stepIn(JAN), last.begunWith(JAN), await days.begin(JAN)], [null, 2, true, null]);
});

test("a window that ended in the middle without a word loses nothing: after a while another one has the finish, once more and no third time", async (t) => {
  const { window, windows: [gone, other] } = await january(2);
  let now = Date.now();
  t.mock.method(Date, "now", () => now);
  assert.equal(await gone.begin(JAN), 0);
  await gone.shown(JAN);
  now += LEASE - 1000;
  assert.equal(await other.begin(JAN), 1000, "it may still be on over there, and this is how long to wait");
  now += 1000;
  const next = await window();
  const got = await Promise.all([other.begin(JAN), next.begin(JAN)]);
  assert.deepEqual(got, [0, LEASE], "and again one window has it");
  await other.shown(JAN);
  now += 10 * LEASE;
  const last = await window();
  assert.deepEqual([last.due(), await last.begin(JAN), stepIn(JAN)], [null, null, 2]);
});

test("a clock that was set back does not keep a finish away", async (t) => {
  const { windows: [gone, other] } = await january(2);
  await gone.begin(JAN);
  const now = Date.now() - 3_600_000;
  t.mock.method(Date, "now", () => now);
  assert.equal(await other.begin(JAN), 0);
  all.days.get("pour,202701").at = "broken";
  assert.equal(await gone.begin(JAN), 0);
});

test("a finish whose name was seen is not owed again, whatever a window that is behind knows or does", async () => {
  const { windows: [days, behind] } = await january(2);
  await days.begin(JAN);
  await days.shown(JAN);
  await days.seen(JAN);
  await behind.release(JAN);
  await behind.shown(JAN);
  assert.deepEqual([days.due(), stepIn(JAN), await behind.begin(JAN), behind.due()], [null, 2, null, null]);
  all.days.get("pour,202701").step = 0; // as a database that took nothing of it
  assert.equal(await days.begin(JAN), null, "what this page knows counts, too");
});

test("a finish that never came to the screen costs nothing, however often it began, and whoever read meanwhile", async () => {
  for (const lost of [false, true]) {
    const { kept, windows: [days, other] } = await january(2);
    all.lost = lost;
    for (const step of [0, 1]) {
      for (let n = 0; n < 3; n += 1) {
        const [ours] = await Promise.all([days.begin(JAN), days.read(), other.read()]);
        assert.equal(ours, 0);
        assert.ok(await other.begin(JAN) > 0, "while one has it, the other does not");
        await Promise.all([days.release(JAN), days.read(), other.read()]);
        assert.equal(await other.begin(JAN), 0, "and has it at once when it is free");
        await other.release(JAN);
        assert.deepEqual([days.due(), other.due()], [JAN, JAN], `it is owed as before, step ${step}`);
        if (!lost) assert.equal(stepIn(JAN), step);
      }
      await days.begin(JAN);
      await days.shown(JAN);
      await days.release(JAN);
    }
    await settled();
    all.lost = false;
    assert.deepEqual([days.due(), await other.begin(JAN)], [null, null], "and shown twice it is over");
    for (const k of Object.keys(kept)) kept.removeItem(k);
  }
});

test("one window does not free the finish that another one has", async () => {
  const { windows: [one, two] } = await january(2);
  await one.begin(JAN);
  await one.shown(JAN);
  await two.begin(JAN);
  await two.release(JAN); // it saw it from the shelf, and was shut
  assert.ok(await two.begin(JAN) > 0);
  assert.deepEqual([one.lent(JAN), two.lent(JAN)], [true, false]);
});

test("a window that had a finish for too long does not free it for the one that has it now", async (t) => {
  for (const lost of [false, true]) {
    const { kept, windows: [slow, next] } = await january(2);
    all.lost = lost;
    let now = Date.now();
    const clock = t.mock.method(Date, "now", () => now);
    assert.equal(await slow.begin(JAN), 0);
    now += LEASE;
    assert.equal(await next.begin(JAN), 0);
    await slow.release(JAN);
    assert.equal(await slow.begin(JAN), LEASE, lost ? "with no database" : "");
    clock.mock.restore();
    all.lost = false;
    for (const k of Object.keys(kept)) kept.removeItem(k);
  }
});

test("a slow database has a finish begin once, and one that was given up takes nothing later", async () => {
  for (const [ms, ours] of [[2300, 0], [4300, 0]]) { // the first try is given up after 2 s, and the second after 4 s: then what is beside it counts
    const { windows: [days] } = await january();
    let free;
    all.held = new Promise((ok) => (free = ok));
    const done = new Promise((ok) => setTimeout(() => ok((all.held = null, free())), ms));
    assert.equal(await days.begin(JAN), ours);
    days.shown(JAN);
    await days.release(JAN);
    await done;
    await settled();
    assert.deepEqual([stepIn(JAN), days.due(), await days.begin(JAN)], [1, JAN, 0], `${ms} ms: shown in part, once`);
  }
});

test("with no database, too, one of two windows begins a finish", async () => {
  base();
  before(20260401, 20260429);
  const kept = store();
  const [one, two] = [0, 0].map(() => createDays("pour", { storage: () => kept, log: quiet }));
  await Promise.all([one.read(), two.read()]);
  all.lost = true;
  await one.keep(20260430, SOLVE);
  await two.read();
  assert.deepEqual([one.due(), two.due()], [202604, 202604]);
  const got = [await one.begin(202604), await two.begin(202604)];
  all.lost = false;
  assert.ok(got[0] === 0 && got[1] > 0, String(got));
});

test("the last day of a year earns its month and its year, the month first, and the year alone stays when the month is seen", async () => {
  base();
  before(20280101, 20281231);
  all.days.delete("pour,20280229");
  const days = createDays("pour", { storage: () => store(), log: quiet });
  await days.read();
  await days.keep(20280229, SOLVE);
  assert.deepEqual([days.due(), stepIn(202802), stepIn(2028)], [202802, 0, 0]);
  await days.seen(202802);
  assert.equal(days.due(), 2028);
  await days.seen(2028);
  assert.deepEqual([days.full(2028), days.due()], [true, null]);
});

test("with no database a finish is earned, begun once and remembered beside it, and goes into it later", async () => {
  base();
  const kept = store();
  const window = async () => {
    const days = createDays("pour", { storage: () => kept, log: quiet });
    await days.read();
    return days;
  };
  for (const how of ["refuses", "lost"]) {
    base();
    for (const k of Object.keys(kept)) kept.removeItem(k);
    before(20260401, 20260429);
    const days = await window();
    all[how] = true;
    await days.keep(20260430, SOLVE);
    assert.equal(days.due(), 202604);
    assert.equal(await days.begin(202604), 0, how);
    await days.shown(202604);
    const entry = JSON.parse(kept.getItem("klepsydra.day.pour.202604"));
    assert.deepEqual([entry.step, typeof entry.by], [1, "string"], "how far it is, and who has it");
    all[how] = false;
    const next = await window();
    await settled();
    assert.deepEqual([next.due(), stepIn(202604), all.days.has("pour,20260430"), Object.keys(kept)], [202604, 1, true, []], how);
  }
  kept.setItem("klepsydra.day.pour.202604", "{\"ste");
  const days = await window();
  await settled();
  assert.deepEqual([days.due(), stepIn(202604)], [null, 2], "one that is broken is thrown at nobody");
});
