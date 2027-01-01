// The daily boards a player has solved (#1313), one record a day and game, and the days themselves. A day is a number, 20270101: the
// date where the player is. Free of the DOM.
//
// Solves are kept in IndexedDB. Measured in Chromium 2026-12 (2027-01-01): it writes localStorage to the disk 5 s after a change at the
// earliest, and no more than 60 times an hour, so while someone plays a solve is not there 20 s later if the app is stopped; an
// IndexedDB transaction with strict durability is there at once. Each day is a record of its own, and every write joins what is there
// with what is new, in one transaction: two windows, or later two devices, lose nothing whichever comes first. Where the database
// refuses, localStorage takes the record until it does not.
import { createLog } from "../../log.js";

// ------------------------------------------------------------ the days
/** The calendar goes back to here. */
export const FIRST = 20260101;
export const numberOf = (y, m, d) => y * 10_000 + m * 100 + d;
export const partsOf = (day) => [Math.floor(day / 10_000), Math.floor(day / 100) % 100, day % 100];
// Counted in UTC, where every day has 24 hours: a change of the clock moves no day.
const utc = (day) => {
  const [y, m, d] = partsOf(day);
  return new Date(Date.UTC(y, m - 1, d));
};
const numbered = (date) => numberOf(date.getUTCFullYear(), date.getUTCMonth() + 1, date.getUTCDate());
/** The day `by` days after `day`. */
export const dayAfter = (day, by) => {
  const date = utc(day);
  date.setUTCDate(date.getUTCDate() + by);
  return numbered(date);
};
/** 0 for a Sunday. */
export const weekdayOf = (day) => utc(day).getUTCDay();
export const isDay = (v) => Number.isInteger(v) && v >= FIRST && v < 100_000_000 && numbered(utc(v)) === v;
/** A month is a number too: 202701. */
export const monthOf = (day) => Math.floor(day / 100);
export const daysIn = (month) => new Date(Date.UTC(Math.floor(month / 100), month % 100, 0)).getUTCDate();
export const monthAfter = (month, by) => {
  const all = Math.floor(month / 100) * 12 + (month % 100) - 1 + by;
  return Math.floor(all / 12) * 100 + (all % 12) + 1;
};

// ------------------------------------------------------------ a record
/**
 * What is kept of a solved day, read with care: `moves` (the hints among them), `fewest` there can be, `hints`, `way` (the player's own
 * pours, two figures each: from, to) and `on`, the day it was solved. What is missing or cannot be is null: the day is solved all the same.
 */
export function readDay(v) {
  const whole = (x, least) => (Number.isInteger(x) && x >= least ? x : null);
  const moves = whole(v?.moves, 1);
  const hints = moves !== null && whole(v?.hints, 0) <= moves ? whole(v?.hints, 0) : null;
  const fewest = whole(v?.fewest, 1);
  const way = typeof v?.way === "string" && /^(\d\d)+$/.test(v.way) && v.way.length / 2 === moves - hints ? v.way : null;
  return { moves, fewest, hints, way, on: isDay(v?.on) ? v.on : null };
}
/** Of two records of one day the better solve, and the first day it was solved. In whatever order records are joined, and however often, the same comes out. */
export function joined(a, b) {
  if (!a || !b) return a ?? b;
  const rank = (r) => [r.moves ?? Infinity, r.hints ?? Infinity, r.way === null ? 1 : 0, r.way ?? ""];
  const [x, y] = [rank(a), rank(b)];
  const at = x.findIndex((v, i) => v !== y[i]);
  const best = at < 0 || x[at] < y[at] ? a : b;
  const least = (k) => (a[k] === null || b[k] === null ? a[k] ?? b[k] : Math.min(a[k], b[k]));
  return { ...best, fewest: least("fewest"), on: least("on") };
}
const same = (a, b) => Boolean(a && b) && ["moves", "fewest", "hints", "way", "on"].every((k) => a[k] === b[k]);

// ------------------------------------------------------------ the database
const NAME = "klepsydra.box";
let lasting = null; // the browser's answer, asked once, whether it keeps this page's stores when it runs short
/** ms to wait for the database before localStorage is asked: WebKit has lost one without a word (https://bugs.webkit.org/show_bug.cgi?id=277615). */
export const WAIT = 2000;
let opening = null;
function open() {
  return new Promise((ok, no) => {
    const ask = indexedDB.open(NAME); // no version: one that a later klepsydra raised opens too
    ask.onupgradeneeded = () => {
      for (const name of ["days", "half"]) ask.result.createObjectStore(name, { keyPath: ["game", "day"] });
    };
    ask.onerror = () => no(ask.error);
    ask.onsuccess = () => {
      const db = ask.result;
      const gone = () => (opening = null);
      db.onclose = gone;
      db.onversionchange = () => {
        db.close();
        gone();
      };
      ok(db);
    };
  });
}
const within = (work) => {
  let timer = 0;
  const late = new Promise((_, no) => {
    timer = setTimeout(() => no(new Error("the database did not answer")), WAIT);
  });
  return Promise.race([work, late]).finally(() => clearTimeout(timer));
};
/** Run `act(store)` in a transaction; what the request it returns found, once all of it is on the disk. A connection that was lost is opened once more. */
async function use(name, mode, act) {
  const run = async (from) => {
    const db = await from;
    return new Promise((ok, no) => {
      const work = db.transaction(name, mode, { durability: "strict" });
      const found = act(work.objectStore(name));
      work.oncomplete = () => ok(found?.result);
      work.onabort = () => no(work.error ?? new Error("the database gave up"));
    });
  };
  for (let again = false; ; again = true) {
    const mine = (opening ??= open());
    try {
      return await within(run(mine));
    } catch (err) {
      if (opening === mine) opening = null;
      if (again || err?.name === "QuotaExceededError") throw err;
    }
  }
}

// ------------------------------------------------------------ what is kept
/**
 * The days of `game`. What is on this page is always whole: `get`, `solved` and `count` ask it alone. `changed()` hears that a read found more.
 * `keep(day, record)` keeps a solve and says whether it is safe; one that is not is tried again with the next, and at each `read`.
 */
export function createDays(game, { changed = () => {}, storage = () => globalThis.localStorage, log = createLog("fleet/games/days.js") } = {}) {
  const all = new Map(); // by day, its record
  const owed = new Set(); // days that are on this page alone
  let known = false; // what is kept was asked for, whatever came
  let lost = false; // and the database gave nothing
  const halves = new Map(); // by day, a board half played that gave its place to another; null while it is in the database
  const beside = `klepsydra.day.${game}.`;
  const waiting = `klepsydra.half.${game}.`;
  const range = () => IDBKeyRange.bound([game], [game, []]);

  const add = (day, record) => {
    const was = all.get(day);
    const now = joined(was, record);
    all.set(day, now);
    return !same(was, now);
  };
  const write = (day) => use("days", "readwrite", (store) => {
    const ask = store.get([game, day]);
    ask.onsuccess = () => store.put({ ...ask.result, ...joined(ask.result && readDay(ask.result), all.get(day)), game, day });
  });
  function parsed(text) {
    try {
      return readDay(JSON.parse(text));
    } catch { // half written: the day was solved, and that is all it says
      return readDay(null);
    }
  }
  const LOGGED = { days: ["the box's database took no solve", "box_day_refused"], half: ["the box's database took no half-played board", "box_half_refused"] };
  /**
   * Keep what `text(was)` makes of what localStorage has under `name`, and then `put()` it in the database; the entry goes once it is there.
   * localStorage is first, as it answers at once: a database may take seconds to say no. Returns whether one of them has it.
   */
  async function both(store, name, text, put) {
    let here = null;
    try {
      here = text(storage().getItem(name));
      storage().setItem(name, here);
    } catch (full) {
      here = null;
      log.warnRepeat("full", "localStorage took nothing of the box", undefined, { event: "box_store_full", why: String(full?.name ?? full) });
    }
    try {
      await put();
    } catch (err) {
      const [words, event] = LOGGED[store];
      log.warnRepeat(store, words, undefined, { event, why: String(err?.name ?? err) });
      return here !== null;
    }
    if (here !== null && storage().getItem(name) === here) storage().removeItem(name);
    return true;
  }
  async function safe(day) {
    if (await both("days", beside + day, (was) => JSON.stringify(joined(was === null ? null : parsed(was), all.get(day))), () => write(day))) {
      owed.delete(day);
      lasting ??= Promise.resolve(globalThis.navigator?.storage?.persist?.()).catch(() => false); // https://developer.mozilla.org/en-US/docs/Web/API/StorageManager/persist
      return true;
    }
    owed.add(day);
    log.warn("a solve is on this page alone", undefined, { event: "box_day_unkept" });
    return false;
  }

  // A board half played. Each that is kept has a stamp, `at`; `took` has the one this page knows, so that it may take its place.
  const took = new Map();
  /** Which of two stays: `mine`, if it goes on from `was` or is the further one. One that a solved board was taken back to (`replay`) never takes the place of one that was played. */
  const stays = (was, mine) => !was || (Boolean(was.replay) >= Boolean(mine.replay) && (was.at === mine.from || !(was.pours > mine.pours) || (was.replay && !mine.replay)));
  const putHalf = (day, mine) => use("half", "readwrite", (store) => {
    const ask = store.get([game, day]);
    ask.onsuccess = () => stays(ask.result, mine) && store.put({ ...mine, game, day });
  });
  function halfIn(text) {
    try {
      const v = JSON.parse(text);
      return Array.isArray(v?.jars) ? v : null;
    } catch {
      return null;
    }
  }
  /** The days that localStorage has under `start`. */
  const namesOf = (start) => Object.keys(storage()).filter((k) => k.startsWith(start) && isDay(Number(k.slice(start.length)))).map((name) => [name, Number(name.slice(start.length))]);
  /** What localStorage took goes into the database, and leaves it once it is there. */
  async function tidy() {
    let names = [];
    let left = [];
    try {
      names = namesOf(beside);
      left = namesOf(waiting);
    } catch {
      return; // denied: there is nothing in it
    }
    for (const [name, day] of names) add(day, parsed(storage().getItem(name)));
    for (const [name, day] of left) if (halfIn(storage().getItem(name)) && !halves.has(day)) halves.set(day, null);
    for (const [name, day, put] of [...names.map(([n, d]) => [n, d, (v) => (add(d, parsed(v)), write(d))]), ...left.map(([n, d]) => [n, d, (v) => halfIn(v) && putHalf(d, halfIn(v))])]) {
      const was = storage().getItem(name);
      if (was === null) continue;
      try {
        await put(was, day);
      } catch {
        return; // it stays where it is
      }
      if (storage().getItem(name) === was) storage().removeItem(name);
    }
  }
  /** Read what is kept, by another window too. */
  async function read() {
    const before = all.size;
    const was = lost;
    let more = false;
    try {
      for (const v of await use("days", "readonly", (store) => store.getAll(range()))) if (isDay(v.day)) more = add(v.day, readDay(v)) || more;
      for (const [, day] of await use("half", "readonly", (store) => store.getAllKeys(range()))) if (!halves.has(day)) halves.set(day, null);
      lost = false;
    } catch (err) {
      lost = true;
      log.warnRepeat("unread", "the box's database was not read", undefined, { event: "box_days_unread", why: String(err?.name ?? err) });
    }
    await tidy();
    for (const day of [...owed]) await safe(day);
    known = true;
    if (more || all.size !== before || lost !== was) changed();
  }

  return {
    read,
    /** Whether `read` has looked, and whether the database gave nothing the last time. */
    get known() {
      return known;
    },
    get lost() {
      return lost;
    },
    get: (day) => all.get(day),
    solved: (day) => all.has(day),
    /** The last day that is solved: after today, for someone who has flown west. */
    get last() {
      return Math.max(0, ...all.keys());
    },
    /** The days that are solved and have no `fewest` yet: one from before the calendar. */
    get unmeasured() {
      return [...all].filter(([, r]) => r.moves !== null && r.fewest === null).map(([day]) => day);
    },
    /** How many of `month`'s days are solved. */
    count(month) {
      let n = 0;
      for (let d = daysIn(month); d > 0; d -= 1) n += all.has(month * 100 + d);
      return n;
    },
    /** Keep `record` of `day`. It counts at once; the promise says whether it is safe. What is known already is not written again. */
    async keep(day, record) {
      if (!add(day, readDay(record)) && !owed.has(day)) return true;
      const kept = await safe(day);
      if (kept) for (const other of [...owed]) await safe(other);
      return kept;
    },
    begun: (day) => halves.has(day),
    /** The board of `day` that was left half played, or null. It throws when there is one and it does not come. */
    async half(day) {
      const mine = halves.get(day);
      if (mine) return mine;
      try {
        const kept = halfIn(storage().getItem(waiting + day));
        if (kept) return took.set(day, kept.at) && kept;
      } catch {
        // Denied: nothing is there.
      }
      try {
        const kept = await use("half", "readonly", (store) => store.get([game, day]));
        if (kept) took.set(day, kept.at);
        return kept ?? null;
      } catch (err) {
        if (halves.has(day)) throw err;
        return null; // a database that gives nothing stops nobody from playing; if there was one, the further of the two stays
      }
    },
    /** Keep `board` of `day` half played, or null to let it go; the promise says whether it is safe. */
    async leave(day, board) {
      if (!board) {
        if (!halves.delete(day)) return true;
        try {
          storage().removeItem(waiting + day);
        } catch {
          // Denied: nothing is there.
        }
        await use("half", "readwrite", (store) => store.delete([game, day])).catch(() => {}); // the day is solved: one that stays is only offered again
        return true;
      }
      const was = halves.get(day);
      const mine = { ...board, at: `${Date.now()}.${Math.random()}`, from: took.get(day) };
      if (was && !stays(was, mine)) return true;
      halves.set(day, mine);
      took.set(day, mine.at);
      const kept = await both("half", waiting + day, (text) => JSON.stringify(stays(halfIn(text), mine) ? mine : halfIn(text)), () => putHalf(day, mine));
      if (kept && halves.get(day) === mine) halves.set(day, null); // the database has it, or a further one of another window
      return kept;
    },
  };
}
/** The newest day up to `today` that is not solved, back to `from`; null when all of them are. */
export function newestOpen(days, today, from = FIRST) {
  for (let day = today; day >= from; day = dayAfter(day, -1)) if (!days.solved(day)) return day;
  return null;
}
