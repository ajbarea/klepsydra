// Resetting many settings at once (a section, the whole page) and taking that
// back. Each row goes by its own way of saving, all at the same time, so one
// refused save says so on its own row and holds up no other.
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

/** Resolves once every change of the entries' own has landed. A click on a reset first saves the field it left. */
export const settled = (entries, ms = SETTLE_MS) => Promise.all(entries.map((e) => within(e.idle?.(), null, ms)));

/** Give `e` a value. Resolves with whether it was saved, and false when it did not answer in time. */
const put = (e, value, ms) => within(Promise.resolve(e.pick(value)).then(() => e.kept?.()), false, ms).then((kept) => kept !== false);

/**
 * Put `entries` back to their defaults. Resolves with two lists of parts, { e,
 * was, left, says }: what a row held, what it was left with, and its words then.
 * `undo` has the rows that moved, `refused` those whose default was not saved;
 * some of these show the default all the same, since the wall wears a choice
 * before it is saved.
 */
export async function resetEntries(entries, ms = SETTLE_MS) {
  await settled(entries, ms);
  const parts = await Promise.all(
    due(entries).map(async (e) => {
      const was = e.shown.value;
      const saved = await put(e, e.row.fallback, ms);
      return { e, was, saved };
    }),
  );
  const all = parts.map(({ e, was, saved }) => ({ e, was, left: e.shown.value, says: words(e), failed: !saved || resettable(e) }));
  return { undo: all.filter((p) => p.left !== p.was), refused: all.filter((p) => p.failed) };
}

/** The parts that still stand: a row changed since is newer, and is left alone. */
export const standing = (parts) => parts.filter(({ e, left }) => e.shown.value === left);

/**
 * The parts that failed and are still to be told of: the row's words are the
 * same, and it holds what it was left with or, since the app sends back what it
 * kept, what it held before.
 */
export const told = (parts) => parts.filter(({ e, was, left, says }) => [was, left].includes(e.shown.value) && words(e) === says);

/** Bring back what a reset took. Resolves with the parts that were not brought back, to try again. */
export async function undoReset(parts, ms = SETTLE_MS) {
  const again = parts.filter((p) => standing([p]).length || told([p]).length);
  const tried = await Promise.all(
    again.map(async ({ e, was }) => {
      const before = e.shown.value;
      const saved = await put(e, was, ms);
      return { e, was, left: e.shown.value, says: words(e), failed: !saved || (before !== was && e.shown.value === before) };
    }),
  );
  return tried.filter((p) => p.failed);
}
