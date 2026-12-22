// Resetting many settings at once (a section, the whole page) and taking that
// back. Each row goes by its own way of saving, all at the same time, so one
// refused save says so on its own row and holds up no other.
//
// An entry is a row on the page: { row, shown (its view now), pick(value),
// idle?() (resolves once no change of its own is on its way) }.

import { changed } from "./registry.js";

/** Whether entry `e` can be reset: its value differs from the default, and it is not held. */
export const resettable = (e) => changed(e.row, e.shown.value) && !e.shown.disabled;

/**
 * Put `entries` back to their defaults. Resolves with `undo`, what each row
 * that moved held and what it was left with, and `refused`, how many are still
 * not at their default.
 */
export async function resetEntries(entries) {
  // A click on a reset first saves the field it left: that change is part of what Undo brings back.
  await Promise.all(entries.map((e) => e.idle?.()));
  const due = entries.filter(resettable).map((e) => ({ e, was: e.shown.value }));
  await Promise.all(due.map(({ e }) => e.pick(e.row.fallback)));
  return {
    undo: due.filter(({ e, was }) => e.shown.value !== was).map((d) => ({ ...d, left: d.e.shown.value })),
    refused: due.filter(({ e }) => resettable(e)).length,
  };
}

/** The parts of `undo` that still stand: a row changed since is newer, and is left alone. */
export const undoable = (undo) => undo.filter(({ e, left }) => e.shown.value === left);

/** Bring back what a reset took. */
export const undoReset = (undo) => Promise.all(undoable(undo).map(({ e, was }) => e.pick(was)));
