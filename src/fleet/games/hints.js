// The hints taken on a board: each counts as a move. What a hint showed is kept beside the count, so the same one asked for again costs nothing more.

/** The hints that `v`, kept on the device, tells of. A board kept before #1314 has their number alone. */
export const readHints = (v) => ({ hints: Math.max(0, v?.hints | 0), shown: Array.isArray(v?.shown) ? v.shown : [] });
/** `had` and a hint that shows `what`. */
export const withHint = (had, what) => (had.shown.includes(what) ? had : { hints: had.hints + 1, shown: [...had.shown, what] });
/** The hints of a board from before it was begun again, and those since: one taken both times is one. */
export function joined(a, b) {
  const shown = [...new Set([...a.shown, ...b.shown])];
  return { hints: shown.length + [a, b].reduce((n, h) => n + Math.max(0, h.hints - h.shown.length), 0), shown };
}
