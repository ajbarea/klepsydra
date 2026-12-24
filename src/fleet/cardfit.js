// The wall's fit (#968): which size of card and how many columns, so that in Auto the wall never
// scrolls. The sizes run from the full card to the smallest one that still reads; each is tried at
// every column count its cards allow, fewest columns first, since fewer are wider. Past the smallest,
// finished cards fold into one line, then resting ones keep only their name and state, then a working
// card's message waits for its click, then the resting ones join the line. A card that is working, asking or in error never folds. Kept free of the DOM: `fits` measures (wall.js).

/** Each size's narrowest card, and the width past which another column is better than a wider card. */
export const SIZES = {
  comfortable: { min: 420, most: 640 },
  compact: { min: 420, most: 640 },
  brief: { min: 206, most: 420 },
};
/** A few cards may grow this much past `most`, so three fill a wide wall. */
export const STRETCH = 1.35;

/** The steps, largest first: the card's size, and how much has folded (1: the finished; 2: the resting too; 3: and the working cards' messages; 4: the resting ones whole). */
export const STEPS = [
  { size: "comfortable", fold: 0 },
  { size: "compact", fold: 0 },
  { size: "brief", fold: 0 },
  { size: "brief", fold: 1 },
  { size: "brief", fold: 2 },
  { size: "brief", fold: 3 },
  { size: "brief", fold: 4 },
];

/** The steps a saved `choice` of density may take: Comfortable never shrinks, Compact starts there. */
export const stepsFor = (choice) =>
  choice === "comfortable" ? STEPS.slice(0, 1) : choice === "compact" ? STEPS.slice(1) : STEPS;

/**
 * The column counts to try for `n` cards of `size` in `width` px with `gap` between them, fewest first:
 * as many as keep a card at `most` or under (a few cards may stretch), up to as many as fit at `min`.
 */
export function columnsFor(size, n, width, gap) {
  const { min, most } = SIZES[size];
  const across = (w) => (width + gap) / (w + gap);
  const top = Math.max(1, Math.floor(across(min)));
  const least = Math.max(Math.ceil(across(most * STRETCH)), Math.min(n, Math.ceil(across(most))));
  const from = Math.min(top, Math.max(1, least));
  return Array.from({ length: top - from + 1 }, (_, i) => from + i);
}

const rank = (step) => STEPS.findIndex((s) => s.size === step?.size && s.fold === step?.fold);

/** Whether `a` shows larger cards than `b`: an earlier step, or the same in fewer columns. */
export const larger = (a, b) => rank(a) < rank(b) || (rank(a) === rank(b) && a.columns < b.columns);

/**
 * The largest fit: `{ size, fold, columns, fits }`. `columns(size)` gives a size's column counts and
 * `fits(candidate, extra)` says whether the wall holds with `extra` more cards. Anything larger than
 * what is `shown` must have room for one card more, so a wall at the edge between two sizes keeps the
 * one it has. When nothing fits (a tiny window, or enlarged text) it is the last step, and the page scrolls.
 */
export function pickFit(steps, columns, shown, fits) {
  const ok = (c) => fits(c, shown && larger(c, shown) ? 1 : 0);
  let last = null;
  for (const step of steps) {
    const all = columns(step.size).map((n) => ({ ...step, columns: n }));
    last = all.at(-1);
    if (!ok(last)) continue; // its narrowest cards do not fit, so its wider ones would not
    return { ...(all.slice(0, -1).find(ok) ?? last), fits: true };
  }
  return { ...last, fits: false };
}
