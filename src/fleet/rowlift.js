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

/**
 * Sets --row-lift on every card of a comfortable `grid`, and --next-lift on each other child (a
 * lane's name) as the lift of the row after it (rooms.css spaces the name by it); clears both on a
 * compact one. A grid not laid out (hidden) keeps what it has. Reads every card before writing
 * any, and writes only a value that changed, so the wall lays out once.
 */
export function liftRows(grid) {
  const kids = [...grid.children];
  const cards = kids.filter((el) => el.classList.contains("card"));
  if (grid.dataset.density === "compact") {
    for (const el of kids) put(el, el.classList.contains("card") ? "--row-lift" : "--next-lift", null);
    return;
  }
  if (!grid.getClientRects().length) return;
  const gap = parseFloat(getComputedStyle(grid).rowGap) || 0;
  const read = cards.map((card) => ({ track: card.offsetTop - (parseFloat(getComputedStyle(card).marginTop) || 0), rise: riseOf(card) }));
  const lifts = new Map(rowLifts(read, gap).map((lift, i) => [cards[i], `${lift}px`]));
  let next = null; // the lift of the nearest card after: one pass, back to front
  for (let i = kids.length - 1; i >= 0; i--) {
    const lift = lifts.get(kids[i]);
    if (lift) put(kids[i], "--row-lift", (next = lift));
    else put(kids[i], "--next-lift", next);
  }
}
