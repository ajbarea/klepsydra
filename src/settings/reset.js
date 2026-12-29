// Resetting many settings at once (a section, the whole page) and taking that
// back. Each row goes by its own way of saving, all at the same time, so one
// refused save says so on its own row and holds up no other. Only a row that
// others move takes its turn (`after` and `undoAfter`, registry.js).
//
// An entry is a row on the page: { row, shown (its view now), note (the element
// with its words), pick(value), idle?() (resolves once no change of its own is
// on its way), picking?() (the value a pick is still on its way to, for a row
// whose last pick wins), kept?() (resolves once its last change was saved,
// false when that was refused) }.

import { changed } from "./registry.js";

export const SETTLE_MS = 10_000; // the longest a reset or an Undo waits for one row, so no save that never answers holds up the rest

const within = (work, late, ms) => {
  let timer;
  const cut = new Promise((done) => (timer = setTimeout(done, ms, late)));
  return Promise.race([work, cut]).finally(() => clearTimeout(timer));
};
const words = (e) => e.note?.textContent ?? "";

/** Whether entry `e` can be reset: its value differs from the default, and it is not held. */
export const resettable = (e) => changed(e.row, e.shown.value) && !e.shown.disabled;

/** The entries a reset has work for: those it can reset, and one on its way to another value than its default. */
export const due = (entries) => entries.filter((e) => resettable(e) || (e.picking?.() !== undefined && !e.shown.disabled));

/** Whether a reset of `asked` moves `e` before its own turn: what it holds now is then not what its reset starts from. */
export const movedBy = (e, asked) => Boolean(e.row.after?.some((id) => asked.some((a) => a.row.id === id)));

/** `asked`, and those of `entries` they move: resetting them may leave these to reset. In the order of `entries`. */
export const withMoved = (asked, entries) => entries.filter((e) => asked.includes(e) || movedBy(e, asked));

/** `withMoved`, less each row that the others leave at its default (`lands`, registry.js): a reset has nothing to do there. */
export async function reached(asked, entries, invoke, ms = SETTLE_MS) {
  const all = withMoved(asked, entries);
  const lands = async (e) => (movedBy(e, asked) ? e.row.lands?.(invoke) : undefined);
  const held = await Promise.all(all.map((e) => within(lands(e).catch(() => undefined), undefined, ms))); // not known: it is named
  return all.filter((e, i) => held[i] === undefined || held[i] !== e.row.fallback);
}

/** Resolves once every change of the entries' own has landed. A click on a reset first saves the field it left. */
export const settled = (entries, ms = SETTLE_MS) => Promise.all(entries.map((e) => within(e.idle?.(), null, ms)));

/**
 * Give `e` the value `want`. Resolves with its part: { e, want, before (what it
 * held), left (what it holds now), moved, says (its words now), saved }. One that did
 * not answer in time is not saved, and has `late`: resolves once it answers
 * after all, with `done` set if it was saved.
 */
async function put(e, want, ms) {
  const before = e.shown.value;
  const saving = Promise.resolve(e.pick(want)).then(async () => (await e.kept?.()) !== false);
  const saved = await within(saving, null, ms);
  const part = { e, want, before, left: e.shown.value, moved: e.shown.value !== before, says: words(e), saved: saved === true };
  if (saved === null) {
    part.late = saving.then((ok) => {
      part.done = ok;
      part.says = words(e); // a refusal's, when it was one
    });
  }
  return part;
}

/** Run `jobs` ({ e, go }) all at once, but one whose row names others in `order` once theirs are done and it has settled. */
function inTurn(jobs, order, ms) {
  const going = new Map();
  const start = (job) => {
    if (!going.has(job)) {
      const before = jobs.filter((o) => job.e.row[order]?.includes(o.e.row.id));
      going.set(job, before.length ? Promise.all(before.map(start)).then(() => settled([job.e], ms)).then(job.go) : job.go());
    }
    return going.get(job);
  };
  return Promise.all(jobs.map(start));
}

/**
 * Put `entries` back to their defaults. Resolves with two lists of parts:
 * `undo` has the rows that moved, `refused` those whose default was not saved.
 * Some of these show the default all the same, since the wall wears a choice
 * before it is saved.
 */
export async function resetEntries(entries, ms = SETTLE_MS) {
  await settled(entries, ms);
  const now = due(entries);
  const start = new Map(entries.map((e) => [e, e.shown.value]));
  const go = async (e) => {
    // By its turn a row the others move may need no reset.
    if (!due([e]).length) return null;
    const part = await put(e, e.row.fallback, ms);
    if (e.row.undoTo === "start") part.before = start.get(e) ?? part.before;
    return part;
  };
  const all = (await inTurn(withMoved(now, entries).map((e) => ({ e, go: () => go(e) })), "after", ms)).filter(Boolean);
  // One back where it started has moved all the same: an Undo of the others moves it again.
  return { undo: all.filter((p) => p.moved || p.left !== p.before), refused: all.filter((p) => !p.saved || resettable(p.e)) };
}

/** The parts that still stand: a row changed since is newer, and is left alone. */
export const standing = (parts) => parts.filter(({ e, left }) => e.shown.value === left);

/**
 * The parts that failed and are still to be told of. A row that shows the value
 * wanted was not saved while its words stay the same; one that does not is told
 * of until it holds another value than the two it had, since the app may send
 * back what it kept after its refusal, and a fresh read clears the words. One
 * whose save has not answered yet is told of until it does.
 */
export const told = (parts) => parts.filter(({ e, want, before, left, says, late, done }) => !done && (e.shown.value === want ? (late && done === undefined) || words(e) === says : [before, left].includes(e.shown.value)));

/** Whether every one of `parts` still says on its row what went wrong. */
export const explained = (parts) => parts.every(({ e, says }) => says !== "" && words(e) === says);

/** Bring back what a reset took: `undo` from a reset, `lost` from an earlier try. Resolves with what was not brought back. */
export async function undoReset(undo, lost = [], ms = SETTLE_MS) {
  const back = [...standing(undo).map((p) => [p.e, p.before]), ...told(lost).map((p) => [p.e, p.want])];
  const all = await inTurn(back.map(([e, was]) => ({ e, go: () => put(e, was, ms) })), "undoAfter", ms);
  return all.filter((p) => !p.saved || (p.before !== p.want && p.left === p.before));
}
