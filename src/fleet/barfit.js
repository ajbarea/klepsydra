// What the wall's bar has room for (#1090). Its tools and the size switch are icons; where the window is too narrow for
// them they go behind one button, More, and only then. Free of the DOM so it can be unit tested.

/** From this width the bar is one row, as tall as the window's buttons (caption.css); under it, two rows are fine too. */
export const ONE_ROW = 1360;

/** How many rows `boxes` ({ top, bottom }) stand in: one box clear under another starts a row, one centred beside two rows does not. */
export function rowsOf(boxes) {
  let rows = 0;
  let foot = -Infinity;
  for (const b of [...boxes].sort((x, y) => x.bottom - y.bottom)) {
    if (b.top < foot - 2) continue;
    rows++;
    foot = b.bottom;
  }
  return rows;
}

/** Whether any of `a` lies over any of `b` (each { left, right, top, bottom }): the bar's two ends run into one another. */
export const collide = (a, b) => a.some((p) => b.some((q) => p.left < q.right && q.left < p.right && p.top < q.bottom && q.top < p.bottom));

/**
 * The ways to lay out a bar `width` px wide, best first: `rows` it may take and what More holds (`tuck`: "none",
 * "tools", or "all", the size switch too). `tools` is how many tools show: More takes the room of one, so a lone one
 * goes only with the size switch.
 */
export function barTries(width, tools) {
  const tucks = tools > 1 ? ["none", "tools", "all"] : ["none", "all"];
  if (width >= ONE_ROW) return tucks.map((tuck) => ({ rows: 1, tuck }));
  return [{ rows: 1, tuck: "none" }, ...tucks.map((tuck) => ({ rows: 2, tuck }))];
}

/** The first of `tries` that fits, or, where none does, the one in the fewest rows; `lay(t)` lays one out and says { rows, clear }. */
export function pickBar(tries, lay) {
  let least = null;
  for (const t of tries) {
    const got = lay(t);
    if (got.clear && got.rows <= t.rows) return t;
    // Spoiled first: a row more costs less than a control under the window's buttons.
    const cost = got.rows + (got.clear ? 0 : 100);
    if (!least || cost < least.cost) least = { t, cost };
  }
  return least.t;
}
