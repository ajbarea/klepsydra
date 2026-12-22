// Resetting many settings at once (a section, the whole page) and taking that
// back. Each row goes by its own way of saving, all at the same time, so one
// refused save says so on its own row and holds up no other.
//
// An entry is a row on the page: { row, shown (its view now), pick(value),
// idle?() (resolves once no change of its own is on its way), kept?()
// (resolves once its last change was saved, false when that was refused) }.

import { changed } from "./registry.js";

/** Whether entry `e` can be reset: its value differs from the default, and it is not held. */
export const resettable = (e) => changed(e.row, e.shown.value) && !e.shown.disabled;

/**
 * Put `entries` back to their defaults. Resolves with `undo`, what each row
 * that moved held and what it was left with, and `refused`, the same for each
 * whose default was not saved: some rows then show the default all the same,
 * since the wall wears a choice before it is saved.
 */
export async function resetEntries(entries) {
  // A click on a reset first saves the field it left: that change is part of what Undo brings back.
  await Promise.all(entries.map((e) => e.idle?.()));
  const due = entries.filter(resettable).map((e) => ({ e, was: e.shown.value }));
  await Promise.all(due.map(({ e }) => e.pick(e.row.fallback)));
  const kept = await Promise.all(due.map(({ e }) => e.kept?.()));
  const all = due.map((d, i) => ({ ...d, left: d.e.shown.value, failed: kept[i] === false || resettable(d.e) }));
  return { undo: all.filter((d) => d.left !== d.was), refused: all.filter((d) => d.failed) };
}

/** The parts of a reset's `undo` or `refused` that still stand: a row changed since is newer, and is left alone. */
export const standing = (parts) => parts.filter(({ e, left }) => e.shown.value === left);

/**
 * The parts of `refused` still to tell of: the row says why, and holds what the
 * reset left it with or, since the app sends back what it kept, what it held before.
 */
export const stillRefused = (refused) => refused.filter(({ e, was, left }) => [was, left].includes(e.shown.value) && e.note.textContent);

/** Bring back what a reset took. Resolves once it is saved. */
export async function undoReset(undo) {
  const parts = standing(undo);
  await Promise.all(parts.map(({ e, was }) => e.pick(was)));
  await Promise.all(parts.map(({ e }) => e.kept?.()));
}
