// The wall's fit (#968): which size of card and how many columns, so that in Auto the wall never
// scrolls. The sizes run from the full card to the smallest one that still reads; each is tried at
// every column count its cards allow, fewest columns first, since fewer are wider. Before a size gives
// way to a smaller one, the wall drops the names of its groups (rooms.js lanes) and packs the cards, still in the
// groups' order: each group starts a row of its own, which costs far more room than a card. Past the smallest,
// finished cards fold into one line, then resting ones keep only their name and state, then a working
// card's message waits for its click, then the resting ones join the line, and last the rows of the app's one grid (`placed`)
// stop being even. A card that is working, asking or in error never folds. Kept free of the DOM: `fits` measures (wall.js).

/** Each size's narrowest card, and the width past which another column is better than a wider card. */
export const SIZES = {
  comfortable: { min: 420, most: 640 },
  compact: { min: 420, most: 640 },
  brief: { min: 206, most: 480 },
};
/** A few cards may grow this much past `most`, so three fill a wide wall. */
export const STRETCH = 1.35;

/** The steps, largest first: the card's size, whether the groups are packed, and how much has folded (1: the finished; 2: the resting too; 3: and the working cards' messages; 4: the resting ones whole; 5: and each row its own height, on the app's wall alone). */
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
  { size: "brief", packed: true, fold: 5 },
];

/** The steps a saved `choice` of density may take: Comfortable never shrinks, Compact starts there. A wall without `groups` has none to pack. `placed`: the app's wall, whose full cards are reckoned (placeWall) and whose smaller ones fill one grid, so no group starts a row. */
export const stepsFor = (choice, groups = true, placed = false) => (placed && choice !== "comfortable" ? STEPS.filter((s) => s.packed && s.size !== "comfortable") : STEPS.filter((s) => s.fold < 5 && (choice === "comfortable" ? s.size === "comfortable" : choice !== "compact" || s.size !== "comfortable") && (groups || !s.packed || s.size === "brief")));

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

// ---- The full cards' placing: one grid that fills the window, with no hole in it (#968). ----
// Reckoned from the count and the room alone, never from what the cards say, so a message that comes in moves
// nothing. Two rules, in order: the cleanest shape (every worker's card one size, straight edges, no hole), then the
// orchestrator plain to see in it: the cells to spare are his, as one block.

/** The least a full card reads at: its width, its height, and the width its words keep beside the figure. */
export const READS = { width: 420, height: 190, words: 210 };
/** The state's bar at a card's foot, before it grows with the card (cards.css --bar-h). */
export const BAR = 42;
const GAP = 22; // between two columns: a figure may stand 10 px out of its card
const FOOT = 12; // under the last row
const HEAD = 6; // between the bar and the highest figure
const FRAME = 6; // the orchestrator's double frame, a side
const OUT = [8, 20]; // how far a figure stands out of its card's left side, and how far the orchestrator's may
const HEAD_HALF = 0.1; // half his head, of his picture's width
const UNDER = 2; // what the bar's top edge covers of a picture that ends at it
const WORKER = 9 / 16; // a worker's picture, wide to high (tight.js CANVAS)
const SIDE = 0.46; // the most of its card's width a worker's figure takes beside its words,
const UPRIGHT = 0.72; // and under them
const LOW = 300; // the orchestrator's crest stands on his frame, over the card's top edge, in a card lower than this
const WIDE = 1.4; // a room this much wider than high is a whole window, not half of one
const LEAST = 0.8; // words reckoned smaller than this do not fit their card: what is reckoned is a long message, and a tight card gives rows up
const ALIKE = 0.9; // a shape whose figures come this close to the largest ones' is as good: then the fewest columns
const between = (least, x, most) => Math.min(most, Math.max(least, x));

/** The cells the first card takes across the top of `cols` columns of `n` cards, so that none is left empty. */
export const leadBlock = (n, cols) => 1 + cols * Math.ceil(n / cols) - n;

/** The shapes `n` cards may take in the room: the first card's block of spare cells across the top or, in a wide room, down the left. */
export function shapesFor(n, width, height) {
  const most = between(1, Math.floor((width + GAP) / (READS.width + GAP)), n);
  const shapes = [];
  for (let cols = Math.min(2, most); cols <= most; cols++) {
    const [rows, spare] = [Math.ceil(n / cols), leadBlock(n, cols)];
    if (spare > 1 && spare <= rows && width > height * WIDE) shapes.push({ cols, rows, block: [1, spare] });
    shapes.push({ cols, rows, block: [spare, 1] });
  }
  return shapes;
}

/** How high a card's words stand at their own size in `w` px: a name, a task of 40 letters, the labels, an ask's line and a message of 220. `lead`: what his crest and his larger name take, for a worker's name. `round`: how a part of a line counts. */
function wordsHeight(w, lead, message = true, round = Math.ceil) {
  const lines = (letters, px) => round((letters * px) / w);
  return 20 + (lead || 20) + 4 + lines(40, 8.8) * 22 + 8 + (w < 330 ? 54 : 24) + 36 + (message ? 8 + lines(220, 7) * 21 : 0);
}

/** The largest scale, from 1 to `most`, at which `holds(scale)` is true: in steps. */
function scaleFor(most, holds) {
  let t = most;
  while (t > 1 && !holds(t, Math.ceil)) t -= 0.05;
  return Math.max(1, t);
}

/** The same with no step, and a part of a line for a part, to compare two cards: sizes in steps trade places over and over as a window grows. */
function smoothScale(most, holds) {
  let [low, high] = [0, most];
  for (let i = 0; i < 48; i++) {
    const t = (low + high) / 2;
    if (holds(t, (lines) => lines + 0.5)) low = t;
    else high = t;
  }
  return low;
}

/** One worker's cell: the largest figure that reaches the base and leaves the words their room; in a cell higher than wide it stands under them. */
function workerCell(w, h, over) {
  const bar = between(1, Math.min(h / 330, w / 420), 1.35); // as wide as its words need, and as high
  const tall = h - BAR * bar;
  const upright = h > w * 1.35;
  const reach = (tall + over) * WORKER; // the figure that stands on the base and rises `over` the card's edge
  const fig = upright ? Math.min(w * UPRIGHT, tall * 0.6 * WORKER) : reach > w * SIDE ? w * SIDE : Math.max(reach, Math.min(w * 0.42, reach / 0.7));
  const room = upright ? w : w - fig;
  const holds = (t, round) => (room - 26) / t >= 200 && wordsHeight((room - 26) / t, 0, true, round) * t <= (upright ? tall - fig / WORKER : tall);
  return { w, h, bar, fig, room, words: scaleFor(2.1, holds), holds, form: upright ? "upright" : "side" };
}

/**
 * The orchestrator's block. `side`: the figure beside the words; `broad`: and his news in a column of its own; `upright`: under them; `pair`: under them, the news at its side.
 * `fig` is the column his words leave him, `art` his picture's width. Neither he nor his face is smaller than a worker's (#1186): the
 * picture is as high as a worker's whole one, whose foot the bar cuts too, though what stands beside him in it
 * (an anvil, smoke) then passes behind the words. Only his head must stay in the column: its middle is at `face` of the picture, and
 * `out` is how far that one stands out of the card, `high` how much of it shows over the bar, and `past` whether it runs on past its column. A card of more columns than theirs,
 * or alone (`wide`), shows all of him.
 */
function leadCell(w, h, over, cell, aspect, face, split, wide) {
  const bar = cell.bar;
  const [lw, lh] = [w - 2 * FRAME, h - 2 * FRAME];
  const tall = lh - BAR * bar;
  const plate = h < LOW ? 44 : 76;
  const large = lw > 800 && (wide || !(face && cell.form === "upright"));
  const broad = !split && lw > 1000;
  // A round portrait (no `face`) has nothing to pass behind the words.
  const edge = face + HEAD_HALF;
  const picture = (fig) => (!face ? fig : wide ? fig + 2 * FRAME * aspect : Math.max(fig, Math.min((cell.fig / WORKER + UNDER) * aspect, (fig - OUT[0] + OUT[1]) / edge)));
  const out = (art, fig) => (face ? Math.max(OUT[0], art * edge - fig + OUT[0]) : OUT[0]);
  // The least column: a worker's own, or in a broad card what his head takes at their scale.
  const least = wide ? 0 : broad ? (cell.fig / WORKER) * aspect * (face && edge) + OUT[0] - OUT[1] : w * SIDE;
  const beside = Math.min((tall + over) * aspect, Math.max(lw * (split ? 0.6 : broad ? 0.42 : 0.47), least));
  const below = large ? Math.min(tall * 0.68 * aspect, lw * 0.5) : wide ? tall * 0.58 * aspect : Math.min(tall * (face ? 0.62 : 0.58), (w * UPRIGHT) / WORKER + 2 * UNDER) * aspect;
  const stood = () => {
    const fig = Math.min(below, lw * 0.94);
    const art = wide ? fig : large ? picture(fig) : face ? below : fig;
    // The bar cuts his feet as it cuts theirs, which leaves his words the room over him.
    const high = large && !wide ? Math.min(art / aspect, Math.max(fig / aspect, Math.min(cell.h - BAR * bar + over, cell.fig / WORKER) + UNDER)) : art / aspect;
    const above = tall - high;
    const holds = (t, round) => (lw - 32) / t >= 220 && wordsHeight((lw - 32) / t, plate, !large, round) * t <= above && (!large || round((220 * 7 * t) / (lw - fig - 40)) * 21 * t <= high - 16);
    return { w, h, bar, fig, art, high, out: large ? out(art, fig) : OUT[0], words: scaleFor(3, holds), holds, past: large && art > fig, form: large ? "pair" : "upright" };
  };
  const sat = () => {
    const [fig, art] = [beside, picture(beside)];
    const room = lw - fig - 32;
    const holds = (t, round) => {
      if (!broad) return room / t >= 210 && wordsHeight(room / t, plate, true, round) * t <= tall;
      const col = (room - 40) / 2 / t;
      return col >= 220 && wordsHeight(col, plate, false, round) * t <= tall && round((220 * 7) / col) * 21 * t + 20 * t <= tall;
    };
    return { w, h, bar, fig, art, high: Math.min(art / aspect, tall + 2 * FRAME + over), out: out(art, fig), words: scaleFor(3, holds), holds, form: broad ? "broad" : "side" };
  };
  if (split) return sat();
  // Where he stands larger, but not where his words would then be smaller than theirs while the other leaves them more.
  const [first, other] = below > (large || wide ? beside : picture(beside)) ? [stood(), sat] : [sat(), stood];
  const size = (card, most = 3) => smoothScale(most, card.holds);
  if (wide || size(first) >= size(cell, 2.1) * ALIKE) return first;
  const second = other();
  if (!first.holds(LEAST, Math.ceil) && size(second) >= 1) return second; // or no full card would fit, his nor theirs
  // On a very wide window the two heights are the same by reckoning: without the slack, rounding would pick, another way at each pixel.
  return size(second) > size(first) && second.high >= Math.min(first.high, cell.fig / WORKER, cell.h - BAR * bar + over) - 0.01 ? second : first;
}

/** `shape` laid out in the room, or null where a card would not read. All in px of the window. */
function layOut({ cols, rows, block }, { n, width, height, lead, aspect, face }) {
  if (block[0] * block[1] + n - 1 !== cols * rows) return null; // a hole
  const over = between(26, (height / rows) * 0.15, 64); // how far a figure rises over its card's edge
  const gy = over + 10;
  const h = (height - HEAD - over - FOOT - (rows - 1) * gy) / rows;
  const split = lead && n === 2 && cols === 2 && width > height * WIDE;
  const w = split ? (width - GAP) * 0.4 : (width - (cols - 1) * GAP) / cols;
  const cell = workerCell(w, h, over);
  const firstW = split ? (width - GAP) * 0.6 : w * block[0] + GAP * (block[0] - 1);
  const firstH = h * block[1] + gy * (block[1] - 1);
  if (w < Math.min(READS.width, width) || firstW < READS.width - 60 || h < READS.height || (n > 1 && cell.room < READS.words)) return null;
  // Without an orchestrator the first card is a worker's: its figure and its words keep their one size (#824).
  const first = lead ? leadCell(firstW, firstH, over, cell, aspect, face, split, block[0] > 1 || n === 1) : { ...cell, art: cell.fig, high: cell.fig / WORKER, out: OUT[0], w: firstW, h: firstH, form: block[0] * block[1] === 1 ? cell.form : "side" };
  return { cols, rows, block, split, low: lead && firstH < LOW, gx: GAP, gy, over, head: HEAD, foot: FOOT, cell, first };
}

/**
 * Where `n` full cards go in a room of `width` by `height` px, and how large all in them is, or null when they would not
 * read there. `lead`: the first is the orchestrator's, whose picture is `aspect` wide to high, his head at `face` of its width (0: a round portrait). A `shape` ({ cols, rows,
 * block }) is taken as given; without one it is the one with the largest worker's figure, the fewest columns among near alikes.
 */
export function placeWall({ n, width, height, lead = true, aspect = 1, face = 0, shape = null }) {
  const room = { n, width, height, lead, aspect, face };
  if (shape) return layOut(shape, room);
  const all = shapesFor(n, width, height).map((s) => layOut(s, room)).filter(Boolean);
  if (!all.length) return null;
  const largest = Math.max(...all.map((p) => p.cell.fig));
  // With nobody to give the spare cells to, a shape that has none wins while its figures come near.
  const whole = lead ? null : all.filter((p) => p.block[0] * p.block[1] === 1 && p.cell.fig >= largest * 0.7).sort((a, b) => b.cell.fig - a.cell.fig)[0];
  return whole ?? all.find((p) => p.cell.fig >= largest * ALIKE);
}
