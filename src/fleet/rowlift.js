// Each comfortable row leaves room above it for the art its own cards raise past their top
// edge, and CLEAR px more (#877): a row of slim busts sits closer to the row above than a row
// of standing figures. Grid gives every row one gap, so the wall's row gap is the least a row
// leaves and each card's --row-lift (wall.css) adds the rest, the same on every card of a row so
// their tops stay level.

export const CLEAR = 8;

/**
 * The lift for each card in `cards` ({ track, rise }): a card's row is its grid track's top
 * (`track`, within 1 px), and the row leaves `rise` of its tallest art plus `clear`, less the
 * `gap` the grid already leaves, never below none.
 */
export function rowLifts(cards, gap, clear = CLEAR) {
  const rows = [];
  const rowOf = cards.map(({ track, rise }) => {
    let row = rows.find((r) => Math.abs(r.track - track) <= 1);
    if (!row) rows.push((row = { track, rise: 0 }));
    row.rise = Math.max(row.rise, rise);
    return row;
  });
  return rowOf.map((row) => Math.max(0, Math.ceil(row.rise + clear - gap)));
}

const ART = ".figure, video.loop";

/** How far `card`'s art rises past its border box's top, by layout boxes (an arrival's scale ignored). */
function riseOf(card) {
  let rise = 0;
  for (const art of card.querySelectorAll(ART)) {
    if (!art.getClientRects().length) continue;
    let y = 0;
    let el = art;
    for (; el && el !== card; el = el.offsetParent) y += el.offsetTop;
    if (el !== card) continue; // the card is not its offset parent: no figure of this card's frame
    rise = Math.max(rise, -(y + card.clientTop));
  }
  return rise;
}

/**
 * Sets --row-lift on every card of a comfortable `grid` (cleared on a compact one). Reads every
 * card before writing any, and writes only a lift that changed, so the wall lays out once.
 */
export function liftRows(grid) {
  const cards = [...grid.children].filter((el) => el.classList.contains("card"));
  if (grid.dataset.density === "compact") {
    for (const card of cards) card.style.removeProperty("--row-lift");
    return;
  }
  const gap = parseFloat(getComputedStyle(grid).rowGap) || 0;
  const read = cards.map((card) => ({ track: card.offsetTop - (parseFloat(getComputedStyle(card).marginTop) || 0), rise: riseOf(card) }));
  rowLifts(read, gap).forEach((lift, i) => {
    const want = `${lift}px`;
    if (cards[i].style.getPropertyValue("--row-lift") !== want) cards[i].style.setProperty("--row-lift", want);
  });
}
