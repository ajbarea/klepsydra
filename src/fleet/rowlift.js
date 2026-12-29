// Each comfortable row leaves room above it for the art its own cards raise past their top
// edge, and CLEAR px more (#877): a row of slim busts sits closer to the row above than a row
// of standing figures. Grid gives every row one gap, so the wall's row gap is the least a row
// leaves and each card's --row-lift (wall.css) adds the rest, the same on every card of a row so
// their tops stay level. A lane's name (rooms.css) sits close over its own first row and leaves
// above it what that row's figures need: --lane-above on the name, the row's lift under it.

import { tighten } from "./tight.js";

export const CLEAR = 8;

/** The rows of `cards` ({ track, rise }): a card's row is its grid track's top, within 1 px; each row's tallest rise. */
function rowsOf(cards) {
  const rows = [];
  const rowOf = cards.map(({ track, rise }) => {
    let at = rows.findIndex((r) => Math.abs(r.track - track) <= 1);
    if (at < 0) at = rows.push({ track, rise: 0 }) - 1;
    rows[at].rise = Math.max(rows[at].rise, rise);
    return at;
  });
  return { rows, rowOf };
}

/** A row's lift: its tallest `rise` plus `clear`, less the `gap` the grid already leaves, never below none. */
const liftOf = (rise, gap, clear) => Math.max(0, Math.ceil(rise + clear - gap));

/**
 * The lift for each card in `cards` ({ track, rise }): every card of a row leaves the row's tallest
 * rise plus `clear`, less the `gap` the grid already leaves, never below none.
 */
export function rowLifts(cards, gap, clear = CLEAR) {
  const { rows, rowOf } = rowsOf(cards);
  return rowOf.map((at) => liftOf(rows[at].rise, gap, clear));
}

/**
 * How a lane's name sits over its first row. `stand`: the first card's figure stands beside the
 * name (rooms.css pads the name past it), so the name sits `space6` over the card; else the name
 * sits clear of that card's own art (`firstRise`). Row-mates' figures rise beside the name in their
 * own columns. `rowRise`: the row's tallest rise; `line`: the name's height; `first`: the wall's
 * first child, under the wall's padding (one `gap`) instead of a row gap.
 * Returns the row's `lift` (from its track's top after the gap; may be below 0) and `above`, the
 * name's margin-top: `space5` past the gap (none for the first), or as much as the row's figures
 * rise past the name's top, plus `clear`.
 */
export function laneSpacing({ stand, firstRise, rowRise, line, first }, { gap, space5, space6 }, clear = CLEAR) {
  const dist = stand ? space6 : Math.max(space6, Math.ceil(firstRise + clear));
  const over = Math.ceil(rowRise - dist - line + clear - gap);
  return { lift: dist - gap, above: Math.max(first ? 0 : space5, over) };
}

const ART = ".figure, video.loop";
const STAND = ".has-stand:not(.slim)";

/** How far `card`'s art rises past its border box's top, by layout boxes (an arrival's scale ignored). */
function riseOf(card) {
  let rise = 0;
  for (const art of card.querySelectorAll(ART)) {
    if (!art.getClientRects().length) continue;
    let y = 0;
    let el = art;
    // offsetTop runs from its offset parent's padding edge: each parent's top border, the card's too, adds in.
    for (; el && el !== card; el = el.offsetParent) y += el.offsetTop + (el.offsetParent?.clientTop ?? 0);
    if (el !== card) continue; // the card is not its offset parent: no figure of this card's frame
    rise = Math.max(rise, -y);
  }
  return rise;
}

const put = (el, prop, value) => {
  if (value === null) el.style.removeProperty(prop);
  else if (el.style.getPropertyValue(prop) !== value) el.style.setProperty(prop, value);
};

/** The tallest worker's card, one with Full text open left out: the orchestrator's card is never smaller (wall.css --worker-h). */
function workerHeight(cards) {
  let tallest = 0;
  for (const card of cards) if (!card.matches(".orchestrator, .open-text")) tallest = Math.max(tallest, card.offsetHeight);
  return tallest;
}

/** Compact: the orchestrator's card, alone on its row in the split view, is a row of its own height (wall.css data-lead-row). */
function leadRow(grid, kids) {
  const lead = kids.find((el) => el.matches(".card.orchestrator"));
  const alone = Boolean(lead) && getComputedStyle(lead).gridColumnEnd === "-1";
  if (grid.hasAttribute("data-lead-row") !== alone) grid.toggleAttribute("data-lead-row", alone);
  if (lead) put(lead, "--worker-h", alone ? `${workerHeight(kids.filter((el) => el.classList.contains("card")))}px` : null);
}

/**
 * Fits each worker's card to its figure (tight.js), then sets --row-lift on every card of a
 * comfortable `grid`, --lane-above on each lane's name (rooms.css) and --worker-h on the orchestrator's card; a compact one keeps only the last. A
 * grid not laid out (hidden) keeps what it has. Reads every box before writing any, and writes
 * only a value that changed, so the wall lays out once.
 */
export function liftRows(grid) {
  const kids = [...grid.children];
  tighten(grid);
  if (grid.dataset.placed) { // one grid of even rows: nothing to lift
    grid.removeAttribute("data-lead-row");
    for (const el of kids) for (const prop of ["--row-lift", "--lane-above", "--worker-h"]) put(el, prop, null);
    return;
  }
  if (grid.dataset.density === "compact") {
    for (const el of kids) put(el, el.classList.contains("card") ? "--row-lift" : "--lane-above", null);
    leadRow(grid, kids);
    return;
  }
  if (!grid.getClientRects().length) return;
  const style = getComputedStyle(grid);
  const sizes = { gap: parseFloat(style.rowGap) || 0, space5: parseFloat(style.getPropertyValue("--space-5")) || 0, space6: parseFloat(style.getPropertyValue("--space-6")) || 0 };
  const cards = kids.filter((el) => el.classList.contains("card"));
  const index = new Map(cards.map((card, i) => [card, i]));
  const read = cards.map((card) => ({ track: card.offsetTop - (parseFloat(getComputedStyle(card).marginTop) || 0), rise: riseOf(card) }));
  const lead = cards.find((card) => card.classList.contains("orchestrator"));
  const workerH = lead ? workerHeight(cards) : 0;
  const { rows, rowOf } = rowsOf(read);
  const lifts = rows.map((row) => liftOf(row.rise, sizes.gap, CLEAR));
  const above = new Map();
  for (const head of kids) {
    const first = head.nextElementSibling;
    if (index.has(head) || !index.has(first) || !head.offsetHeight) continue; // a card, a name over no card, or one not shown (a packed wall)
    const at = rowOf[index.get(first)];
    const lane = laneSpacing({ stand: first.matches(STAND), firstRise: read[index.get(first)].rise, rowRise: rows[at].rise, line: head.getBoundingClientRect().height, first: head === kids[0] }, sizes);
    lifts[at] = lane.lift;
    above.set(head, `${lane.above}px`);
  }
  if (lead) put(lead, "--worker-h", `${workerH}px`);
  for (const el of kids) {
    if (index.has(el)) put(el, "--row-lift", `${lifts[rowOf[index.get(el)]]}px`);
    else put(el, "--lane-above", above.get(el) ?? null);
  }
}
