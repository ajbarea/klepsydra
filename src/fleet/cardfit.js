// The wall's fit (#968): which size of card and how many columns, so that in Auto the wall never
// scrolls. The sizes run from the full card to the smallest one that still reads; each is tried at
// every column count its cards allow, fewest columns first, since fewer are wider. Before a size gives
// way to a smaller one, the wall drops the names of its groups (rooms.js lanes) and packs the cards, still in the
// groups' order: each group starts a row of its own, which costs far more room than a card. Past the smallest,
// finished cards fold into one line, then resting ones keep only their name and state, then a working
// card's message waits for its click, then the resting ones join the line. A card that is working, asking or in error never folds. Kept free of the DOM: `fits` measures (wall.js).

/** Each size's narrowest card, and the width past which another column is better than a wider card. */
export const SIZES = {
  comfortable: { min: 420, most: 640 },
  compact: { min: 420, most: 640 },
  brief: { min: 206, most: 480 },
};
/** A few cards may grow this much past `most`, so three fill a wide wall. */
export const STRETCH = 1.35;

/** The steps, largest first: the card's size, whether the groups are packed, and how much has folded (1: the finished; 2: the resting too; 3: and the working cards' messages; 4: the resting ones whole). */
export const STEPS = [
  { size: "comfortable", packed: false, fold: 0 },
  { size: "comfortable", packed: true, fold: 0 },
  { size: "compact", packed: false, fold: 0 },
  { size: "compact", packed: true, fold: 0 },
  { size: "brief", packed: true, fold: 0 },
  { size: "brief", packed: true, fold: 1 },
  { size: "brief", packed: true, fold: 2 },
  { size: "brief", packed: true, fold: 3 },
  { size: "brief", packed: true, fold: 4 },
];

/** The steps a saved `choice` of density may take: Comfortable never shrinks, Compact starts there. A wall without `groups` has none to pack. */
export const stepsFor = (choice, groups = true) =>
  STEPS.filter((s) => (choice === "comfortable" ? s.size === "comfortable" : choice !== "compact" || s.size !== "comfortable") && (groups || !s.packed || s.size === "brief"));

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

const rank = (step) => STEPS.findIndex((s) => s.size === step?.size && s.packed === step?.packed && s.fold === step?.fold);

/** Whether `a` shows larger cards than `b`: an earlier step, or the same in fewer columns. */
export const larger = (a, b) => rank(a) < rank(b) || (rank(a) === rank(b) && a.columns < b.columns);

/**
 * The largest fit: `{ size, packed, fold, columns, fits }`. `columns(size)` gives a size's column counts and
 * `fits(candidate, extra)` says whether the wall holds with `extra` more cards. Anything larger than
 * what is `shown` must have room for one card more, so a wall at the edge between two sizes keeps the
 * one it has. When nothing fits (a tiny window, or enlarged text) it is the last step, and the page scrolls,
 * with its groups named if that size has them: a long page is read by its headings.
 * `near`: the same cards in the same room, one of them taller or shorter. While what is shown still
 * holds, only the sizes next above it are tried, since each try lays the whole wall out.
 */
export function pickFit(steps, columns, shown, fits, near = false) {
  const ok = (c) => fits(c, shown && larger(c, shown) ? 1 : 0);
  if (near && shown?.fits) {
    const all = steps.flatMap((step) => columns(step.size).map((n) => ({ ...step, columns: n })));
    const at = all.findIndex((c) => rank(c) === rank(shown) && c.columns === shown.columns);
    // The next above, and the narrowest of the size above that one: groups that pack may hold where named ones do not.
    const next = all[at - 1];
    const past = next && all.findLast((c) => rank(c) < rank(next));
    if (at >= 0 && ok(shown) && ![next, past].some((c) => c && ok(c))) return shown;
  }
  let last = null;
  for (const step of steps) {
    const all = columns(step.size).map((n) => ({ ...step, columns: n }));
    last = all.at(-1);
    if (!ok(last)) continue; // its narrowest cards do not fit, so its wider ones would not
    return { ...(all.slice(0, -1).find(ok) ?? last), fits: true };
  }
  return { ...last, packed: steps.find((s) => s.size === last.size && s.fold === last.fold).packed, fits: false };
}
