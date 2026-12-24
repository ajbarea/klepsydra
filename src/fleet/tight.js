// A worker's card is never taller than its figure is deep (#824): the figure hangs from the card's
// top at the one size every worker shares, and the card's foot cuts it. A card with more to show than
// that gives up rows until it fits, the least needed first. Measured on each card, so it holds at any
// width, in any layout and for any words. The rows are wall.css's, by the steps in `data-tight`.

/** A worker's picture is 9:16 and painted to its foot (scripts/cut_workers.py). */
export const CANVAS = 16 / 9;

/** What a tight card gives up, in order (wall.css: [data-tight], then [data-tight~="2"] and on). */
export const STEPS = [
  "the reply's words: an ask's and an error's Play moves onto their own line, any other reply keeps one line",
  "the wrap-up's second line, and the whole of it while a note speaks",
  "the repo and branch",
  "an ask's or an error's lines past the first",
  "a note's lines past the second",
];

const FULL = ".card.has-stand:not(.slim, .orchestrator, .has-loop)";

/**
 * Give each card in `cards` the fewest steps that make it fit. `over(card)` measures, and
 * `wear(card, n)` puts on its first `n` steps. Every card is read before any is changed, so a
 * wall lays out once more for each step some card needs, and only cards that are over pay for it.
 * Returns the cards no step could fit.
 */
export function fitCards(cards, over, wear) {
  for (const card of cards) wear(card, 0);
  let left = cards.filter(over);
  for (let n = 1; n <= STEPS.length && left.length; n++) {
    for (const card of left) wear(card, n);
    left = left.filter(over);
  }
  return left;
}

/** Whether `card` runs past the foot of its figure, as the shared canvas draws it. */
function over(card) {
  const look = card.querySelector(".look");
  const art = look.querySelector(".figure");
  if (!look.clientHeight || !art.offsetWidth) return false;
  // Down to the card's outer edge, and a pixel for what the browser rounds.
  return look.clientHeight + card.clientTop + 1 > art.offsetTop + art.offsetWidth * CANVAS;
}

function wear(card, n) {
  const steps = STEPS.slice(0, n).map((_, i) => i + 1).join(" ");
  if ((card.dataset.tight ?? "") === steps) return;
  if (steps) card.dataset.tight = steps;
  else delete card.dataset.tight;
}

/** All that a card's height comes from: its words, seen or not, its kind, and the widths of card and figure. */
const looksOf = (card) => [card.offsetWidth, card.offsetHeight, card.querySelector(".figure").offsetWidth, card.className, card.textContent].join("|");
const fitted = new WeakMap(); // each tight card's looks once fitted: with the same ones, its steps stand unmeasured

/**
 * Fits the comfortable cards of `grid` (all, or those in `only`) to their figures; a compact card
 * wears no step. The phone's page cuts no card to a figure, so its cards keep every row. A card
 * still past its art's foot is marked `data-past`, and wall.css fades the foot.
 */
export function tighten(grid, only = [...grid.children]) {
  const full = grid.dataset.density === "compact" ? [] : only.filter((el) => el.matches(FULL));
  const past = new Set();
  if (document.documentElement.classList.contains("served")) for (const card of full.filter(over)) past.add(card);
  else {
    const kept = new Set(full);
    for (const card of only) if (card.dataset.tight && !kept.has(card)) wear(card, 0);
    const changed = full.filter((card) => !card.dataset.tight || fitted.get(card) !== looksOf(card));
    for (const card of full) if (card.hasAttribute("data-past") && !changed.includes(card)) past.add(card);
    for (const card of fitCards(changed, over, wear)) past.add(card);
    for (const card of changed) if (card.dataset.tight) fitted.set(card, looksOf(card));
  }
  for (const card of only) if (card.hasAttribute("data-past") !== past.has(card)) card.toggleAttribute("data-past", past.has(card));
}
