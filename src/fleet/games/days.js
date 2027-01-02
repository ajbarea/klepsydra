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

// ------------------------------------------------------------ a finish
/** What the finish of a month or a year is kept under: 202701 is January 2027, 2027 the year. No day is that small, so an older klepsydra passes it over. */
export const isSpan = (v) => Number.isInteger(v) && ((v >= monthOf(FIRST) && v < 1_000_000 && v % 100 >= 1 && v % 100 <= 12) || (v >= Math.floor(FIRST / 10_000) && v < 10_000));
/** The first and the last day of a month or a year. */
const endsOf = (span) => (span < 10_000 ? [span * 10_000 + 101, span * 10_000 + 1231] : [span * 100 + 1, span * 100 + daysIn(span)]);
const daysOf = (span) => (span < 10_000 ? Array.from({ length: 12 }, (_, i) => daysIn(span * 100 + i + 1)).reduce((a, b) => a + b) : daysIn(span));
const spansOf = (day) => [monthOf(day), Math.floor(day / 10_000)];
/**
 * How far a finish has come: its `step`, and since when (`at`, in ms). It only ever goes up, so of two the higher one holds, in whatever order they are
 * joined: `EARNED` by the last day; `BEGUN` in some window; `AGAIN`, when that was shut before there was much to see, and it is owed once more; `SEEN`, or
 * begun for the second time. Without a record it was full before finishes were kept.
 */
const [EARNED, BEGUN, AGAIN, SEEN] = [0, 1, 2, 3];
/** ms: longer than a year's finish takes to its name. One that is still no more than begun after it was ended by something that nobody was told of, such as a crash. */
export const LEASE = 15_000;
const isOwed = ({ step, at }) => step === EARNED || step === AGAIN || (step === BEGUN && Math.abs(Date.now() - at) > LEASE);
const stepOf = (v) => ({ step: Number.isInteger(v?.step) && v.step >= EARNED ? Math.min(v.step, SEEN) : SEEN, at: Number.isFinite(v?.at) ? v.at : 0 }); // a broken one is not thrown at anybody
const higher = (a, b) => (!b || (a && (a.step > b.step || (a.step === b.step && a.at >= b.at))) ? a : b);
const toStep = (step) => ({ step, at: step === EARNED ? 0 : Date.now() });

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
const RETRY_MS = 20_000; // what both stores refused is tried again after this
/**
 * The days of `game`. What is on this page is always whole: `get`, `solved` and `count` ask it alone. `changed()` hears that a read found more.
 * `keep(day, record)` keeps a solve and says whether it is safe; one that is not is tried again with the next, at each `read`, and every `retry` ms.
 */
export function createDays(game, { changed = () => {}, wayTo = () => null, storage = () => globalThis.localStorage, retry = RETRY_MS, log = createLog("fleet/games/days.js") } = {}) {
  const all = new Map(); // by day, its record
  const owed = new Set(); // days that are on this page alone
  let lefts = 0; // how often a board was left half played: one that came during a read is not judged by it
  let trying = null; // the timer of the next try for them, and for the boards half played that are, too
  let known = false; // what is kept was asked for, whatever came
  let lost = false; // and the database gave nothing
  const steps = new Map(); // by month or year, how far its finish has come
  const lent = new Map(); // and of those this page has on: { was: how far it had come before, by: the mark of its begin }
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
    ask.onsuccess = () => {
      if (!ask.result) spansOf(day).forEach((span) => fills(store, span, day)); // asked before the day is put: a refusal ends the transaction there
      store.put({ ...ask.result, ...joined(ask.result && readDay(ask.result), all.get(day)), game, day });
    };
  });
  /** `day` is about to come into `store`: if all others of `span` are there, whichever window had them, its finish is earned. */
  function fills(store, span, day) {
    const [first, last] = endsOf(span);
    const ask = store.getAllKeys(IDBKeyRange.bound([game, first], [game, last]));
    ask.onsuccess = () => ask.result.filter(([, d]) => isDay(d) && d !== day).length === daysOf(span) - 1 && putStep(store, span, toStep(EARNED));
  }
  const raise = (span, step) => steps.set(span, higher(steps.get(span), step));
  /** In `store`, and here, the higher of the two steps. */
  function putStep(store, span, step) {
    const ask = store.get([game, span]);
    ask.onsuccess = () => {
      const was = ask.result && stepOf(ask.result);
      raise(span, higher(was, step));
      if (higher(was, step) !== was) store.put({ ...ask.result, game, day: span, ...step });
    };
  }
  /** Keep how far the finish of `span` has come, as a day is kept: beside the database where that refuses. */
  const keepStep = (span) => both("days", beside + span, (was) => {
    if (was !== null) raise(span, spanIn(was));
    return steps.get(span);
  }, () => use("days", "readwrite", (store) => putStep(store, span, steps.get(span))));
  function spanIn(text) {
    try {
      return stepOf(JSON.parse(text));
    } catch {
      return stepOf(null);
    }
  }
  function parsed(text) {
    try {
      return readDay(JSON.parse(text));
    } catch { // half written: the day was solved, and that is all it says
      return readDay(null);
    }
  }
  const LOGGED = { days: ["the box's database took no solve", "box_day_refused"], half: ["the box's database took no half-played board", "box_half_refused"] };
  /**
   * Keep what belongs under `name`, in localStorage first, which answers at once where a database may take seconds to say no, and then in the
   * database. `joins(was)` takes in the entry that is there, null for none, and gives the whole of the new one; `put()` writes no less than that. So
   * an entry that goes, by this window or another, is always in the database. Returns whether one of the two has it.
   */
  async function both(store, name, joins, put) {
    let here = null;
    try {
      here = JSON.stringify(joins(storage().getItem(name)));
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
    drop(name, here);
    return true;
  }
  /** The entry `name` goes, if it still is `text`. */
  function drop(name, text) {
    try {
      if (text !== null && storage().getItem(name) === text) storage().removeItem(name);
    } catch {
      // Denied: there is none.
    }
  }
  async function safe(day) {
    const joins = (was) => {
      if (was !== null) add(day, parsed(was));
      return all.get(day);
    };
    if (await both("days", beside + day, joins, () => write(day))) {
      owed.delete(day);
      lasting ??= Promise.resolve(globalThis.navigator?.storage?.persist?.()).catch(() => false); // https://developer.mozilla.org/en-US/docs/Web/API/StorageManager/persist
      return true;
    }
    if (!owed.has(day)) log.warn("a solve is on this page alone", undefined, { event: "box_day_unkept" });
    owed.add(day);
    later();
    return false;
  }

  // A board half played. Each that is kept has a stamp, `at`, and who goes on with it says so in `from`, which the box saves with the board.
  /** Whether `board` of `day` only goes the way of the solve that is kept, as a solved board does that was taken back: there is nothing new in it. */
  const retraces = (day, board) => {
    const way = wayTo(board);
    return way !== null && Boolean(all.get(day)?.way?.startsWith(way));
  };
  /** Which of two of `day` stays: `mine`, if it goes on from `was` or is no less far. One that retraces the solve never takes the place of one that does not. */
  const stays = (day, was, mine) => {
    if (!was || was.at === mine.at || was.at === mine.from) return true;
    const old = retraces(day, was);
    return old === retraces(day, mine) ? !(was.pours > mine.pours) : old;
  };
  const putHalf = (day, mine) => use("half", "readwrite", (store) => {
    const ask = store.get([game, day]);
    ask.onsuccess = () => stays(day, ask.result, mine) && store.put({ ...mine, game, day });
  });
  function halfIn(text) {
    try {
      const v = JSON.parse(text);
      return Array.isArray(v?.jars) ? v : null;
    } catch {
      return null;
    }
  }
  /** Keep `here`, the board of `day` on this page, or the further one that localStorage has. */
  async function safeHalf(day, here) {
    let mine = here;
    const joins = (was) => {
      if (!stays(day, halfIn(was), mine)) mine = halfIn(was);
      return mine;
    };
    const kept = await both("half", waiting + day, joins, () => putHalf(day, mine));
    if (!kept) later();
    else if (halves.get(day) === here) halves.set(day, null);
    return kept;
  }
  /** How much is on this page alone. */
  const left = () => owed.size + [...halves.values()].filter(Boolean).length;
  /** Try that again; `changed` hears when some of it was taken. */
  async function settle() {
    const many = left();
    for (const day of [...owed]) await safe(day);
    for (const [day, board] of [...halves]) if (board && halves.get(day) === board) await safeHalf(day, board);
    if (left() < many) changed();
  }
  /** What no store took is tried again every so often, for as long as there is some. */
  function later() {
    trying ??= setTimeout(async () => {
      await settle();
      trying = null;
      if (left()) later();
    }, retry);
    trying.unref?.(); // node's: a test does not wait for it
  }
  /** The days that localStorage has under `start`, or what else `is` one. */
  const namesOf = (start, is = isDay) => Object.keys(storage()).filter((k) => k.startsWith(start) && is(Number(k.slice(start.length)))).map((name) => [name, Number(name.slice(start.length))]);
  /** What localStorage has beside the database: [its name, its day, how it goes into the database]. What it says counts from here on. */
  function gather() {
    try {
      const solves = namesOf(beside).map(([name, day]) => [name, day, (text) => (add(day, parsed(text)), write(day))]);
      const boards = namesOf(waiting).map(([name, day]) => [name, day, async (text) => halfIn(text) && putHalf(day, halfIn(text))]);
      const ends = namesOf(beside, isSpan).map(([name, span]) => [name, span, (text) => use("days", "readwrite", (store) => putStep(store, span, spanIn(text)))]);
      for (const [name, day] of solves) add(day, parsed(storage().getItem(name)));
      for (const [name, span] of ends) raise(span, spanIn(storage().getItem(name)));
      for (const [name, day] of boards) if (halfIn(storage().getItem(name)) && !halves.has(day)) halves.set(day, null);
      return [...ends, ...solves, ...boards]; // the finishes first: a day that goes in would earn one anew
    } catch {
      return []; // denied: there is nothing in it
    }
  }
  /** Each of them goes into the database, and leaves localStorage once it is there; and what is on this page alone is tried again. */
  async function tidy(entries) {
    try {
      for (const [name, , put] of entries) {
        const text = storage().getItem(name);
        if (text === null) continue;
        await put(text);
        drop(name, text);
      }
    } catch {
      // The database refuses: the rest stays where it is.
    }
    await settle();
  }
  /** Read what is kept, by another window too. */
  async function read() {
    const before = all.size;
    const was = lost;
    let more = false;
    try {
      for (const v of await use("days", "readonly", (store) => store.getAll(range()))) {
        if (isDay(v.day)) more = add(v.day, readDay(v)) || more;
        else if (isSpan(v.day)) raise(v.day, stepOf(v));
      }
      for (const [, day] of await use("half", "readonly", (store) => store.getAllKeys(range()))) if (!halves.has(day)) halves.set(day, null);
      lost = false;
    } catch (err) {
      lost = true;
      log.warnRepeat("unread", "the box's database was not read", undefined, { event: "box_days_unread", why: String(err?.name ?? err) });
    }
    const entries = gather();
    known = true;
    if (more || all.size !== before || lost !== was) changed();
    tidy(entries); // it may take a while, and nobody waits for it
  }

  /** How many of `month`'s days are solved. */
  function count(month) {
    let n = 0;
    for (let d = daysIn(month); d > 0; d -= 1) n += all.has(month * 100 + d);
    return n;
  }
  const full = (span) => (span < 10_000 ? Array.from({ length: 12 }, (_, i) => span * 100 + i + 1).every(full) : count(span) === daysIn(span));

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
    /** Whether something of `day` is on this page alone: its solve, or (but for `only` "solve") its board half played. */
    owes: (day, only) => owed.has(day) || (only !== "solve" && Boolean(halves.get(day))),
    /** The last day that is solved: after today, for someone who has flown west. */
    get last() {
      return Math.max(0, ...all.keys());
    },
    /** The days that are solved and have no `fewest` yet: one from before the calendar. */
    get unmeasured() {
      return [...all].filter(([, r]) => r.moves !== null && r.fewest === null).map(([day]) => day);
    },
    count,
    /** Whether every day of `span`, a month or a year, is solved. */
    full,
    /** The finish that is earned and not seen yet: of `first` if it is that one's, else the oldest month's, else a year's. Null when there is none. */
    due(first = null) {
      const some = [...steps].filter(([span, step]) => isOwed(step) && full(span)).map(([span]) => span);
      return some.includes(first) ? first : some.sort((a, b) => (a < 10_000) - (b < 10_000) || a - b)[0] ?? null;
    },
    /** ms until one that began, and was not seen since, is owed again; null when there is none. */
    back() {
      const left = [...steps].filter(([span, { step }]) => step === BEGUN && full(span)).map(([, { at }]) => LEASE - Math.abs(Date.now() - at));
      return left.length ? Math.max(0, Math.min(...left)) + 50 : null;
    },
    /** Whether the finish of `span` was ever begun. */
    begunWith: (span) => steps.get(span)?.step > EARNED,
    /** Ask to begin the finish of `span`. False when it is not owed any more: of two windows only one is told that it may. */
    async begin(span) {
      const by = String(Math.random()); // one that the database was slow to confirm is asked for twice: it knows its own
      let was = null;
      let now = null;
      let ours = false;
      const take = (kept) => {
        was = higher(steps.get(span), kept) ?? toStep(EARNED);
        ours = isOwed(was);
        now = ours ? toStep(was.step === EARNED ? BEGUN : SEEN) : was;
      };
      try {
        await use("days", "readwrite", (store) => {
          const ask = store.get([game, span]);
          ask.onsuccess = () => {
            if (ask.result?.by === by) return;
            take(ask.result && stepOf(ask.result));
            if (ours) store.put({ ...ask.result, game, day: span, ...now, by });
          };
        });
        raise(span, now);
      } catch { // no database: what is beside it is asked, and what is here
        let text = null;
        try {
          text = storage().getItem(beside + span);
        } catch {
          // Denied: there is none.
        }
        take(text === null ? undefined : spanIn(text));
        raise(span, now);
        if (ours) keepStep(span);
      }
      if (ours) lent.set(span, { was, by });
      return ours;
    },
    /** Nothing of the finish of `span` came to the screen: it is as if it had not begun. */
    async unbegin(span) {
      const { was, by } = lent.get(span);
      lent.delete(span);
      steps.set(span, was);
      try {
        if (storage().getItem(beside + span) !== null) storage().setItem(beside + span, JSON.stringify(was));
      } catch {
        // Denied: there is none.
      }
      const put = (store) => {
        const ask = store.get([game, span]);
        ask.onsuccess = () => ask.result?.by === by && store.put({ ...ask.result, ...was, by: null });
      };
      await use("days", "readwrite", put).catch(() => {}); // with no database there is what is beside it
    },
    /** Whether the finish of `span` is on here, and could be given back. */
    lent: (span) => lent.has(span) && steps.get(span).step === BEGUN,
    /** The finish of `span` was taken away. If its name had not been there, it is owed once more, but no third time. */
    async giveBack(span) {
      if (!this.lent(span)) return;
      raise(span, toStep(AGAIN));
      await keepStep(span);
    },
    /** The finish of `span` was seen, or skipped, or asked for from the shelf: it does not begin by itself again. */
    async seen(span) {
      if (steps.get(span)?.step === SEEN) return;
      raise(span, toStep(SEEN));
      await keepStep(span);
    },
    /** Keep `record` of `day`. It counts at once; the promise says whether it is safe. What is known already is not written again. */
    async keep(day, record) {
      const fresh = !all.has(day);
      if (!add(day, readDay(record)) && !owed.has(day)) return true;
      const ended = fresh ? spansOf(day).filter((span) => !steps.has(span) && full(span)) : [];
      for (const span of ended) raise(span, toStep(EARNED));
      const kept = await safe(day);
      for (const span of ended) await keepStep(span);
      if (kept) for (const other of [...owed]) await safe(other);
      return kept;
    },
    begun: (day) => halves.has(day),
    retraces,
    /** The board of `day` that was left half played, or null. It throws when there is one and it does not come. */
    async half(day) {
      const mine = halves.get(day);
      if (mine) return mine;
      let beside = null;
      try {
        beside = halfIn(storage().getItem(waiting + day));
      } catch {
        // Denied: nothing is there.
      }
      try {
        const kept = await use("half", "readonly", (store) => store.get([game, day]));
        return kept && !(beside && stays(day, kept, beside)) ? kept : beside;
      } catch (err) {
        if (!beside && halves.has(day)) throw err;
        return beside; // a database that gives nothing stops nobody from playing; if it has one, the further of the two stays
      }
    },
    /** `day` was solved: the board half played that waits for it goes. When that was the kept solve made `again`, one that goes another way stays. */
    async finish(day, again) {
      const before = lefts;
      const was = again ? await this.half(day).catch(() => null) : null;
      if (!again || (lefts === before && was && retraces(day, was))) await this.leave(day, null);
    },
    /** What to go on with on `day`: `board`, the one the box has of it, or the one that waits here if that one stays. */
    async further(day, board) {
      if (board && !(halves.has(day) && retraces(day, board))) return board;
      const was = await this.half(day).catch((err) => {
        if (!board) throw err;
      });
      return board && stays(day, was, board) ? { ...board, from: was?.at ?? board.from } : was;
    },
    /** Keep `board` of `day` half played, or null to let it go; the promise says whether it is safe. `board.from` is the `at` of the one it goes on from. */
    async leave(day, board) {
      if (!isDay(day)) return true; // of no day there is: nobody could open it again
      if (!board) {
        halves.delete(day);
        try {
          storage().removeItem(waiting + day);
        } catch {
          // Denied: nothing is there.
        }
        await use("half", "readwrite", (store) => store.delete([game, day])).catch(() => {}); // the day is solved: one that stays is only offered again
        return true;
      }
      lefts += 1;
      const here = { ...board, at: `${Date.now()}.${Math.random()}` };
      if (!stays(day, halves.get(day), here)) return true;
      halves.set(day, here);
      return safeHalf(day, here);
    },
  };
}
/** The newest day up to `today` that is not solved, back to `from`; null when all of them are. */
export function newestOpen(days, today, from = FIRST) {
  for (let day = today; day >= from; day = dayAfter(day, -1)) if (!days.solved(day)) return day;
  return null;
}
