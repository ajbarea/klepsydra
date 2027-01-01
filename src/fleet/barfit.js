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
 * "tools"; "all", the size switch too; or "news", What's new as well, the last to go). `tools` is how many tools show:
 * More takes the room of one, so a lone one goes only with the size switch. Under ONE_ROW a row is kept where the
 * first of these alone keeps it.
 */
export function barTries(width, tools) {
  const tucks = tools > 1 ? ["none", "tools", "all", "news"] : ["none", "all", "news"];
  if (width >= ONE_ROW) return tucks.map((tuck) => ({ rows: 1, tuck }));
  return [...tucks.slice(0, 2).map((tuck) => ({ rows: 1, tuck })), ...tucks.map((tuck) => ({ rows: 2, tuck }))];
}

/**
 * The same for Compact's slim bar, one row at any width (#1244). First the counts lose their words, their tooltips have
 * them ("bare"), and everything stands closer ("snug"); then More takes the tools, the sizes and What's new as above, then the range and Details ("ranges");
 * at last what stays is as short as it can be ("tight"). More rows only where not even that fits, as with a wrap-up on.
 */
export function slimTries(tools) {
  const tucks = ["none", "bare", "snug", ...(tools > 1 ? ["tools"] : []), "all", "news", "ranges", "tight"];
  return [1, 2].flatMap((rows) => tucks.map((tuck) => ({ rows, tuck })));
}

/** The first of `tries` that fits, or, where none does, the one in the fewest rows, then the lowest; `lay(t)` lays one out and says { rows, clear, tall }. */
export function pickBar(tries, lay) {
  let least = null;
  for (const t of tries) {
    const got = lay(t);
    if (got.clear && got.rows <= t.rows) return t;
    // Spoiled first: a row more costs less than controls over one another.
    const cost = got.rows + (got.clear ? 0 : 100) + (got.tall ?? 0) / 10_000;
    if (!least || cost < least.cost) least = { t, cost };
  }
  return least.t;
}

/** `fit`, laid out as `without`, and where the still pool stands (#1318): "in" the bar where that changes nothing else of it, or "away", at the page's foot. */
export function withPool(fit, without, lay) {
  const got = lay({ ...fit, pool: "in" });
  return { ...fit, pool: got.clear && got.rows <= without.rows && got.tall <= without.tall ? "in" : "away" };
}
