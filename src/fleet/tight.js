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
];

const FULL = ".card.has-stand:not(.slim, .orchestrator, .has-loop, .open-text)";

/**
 * Give each card in `cards` the fewest steps that make it fit. `over(card)` measures, and
 * `wear(card, n)` puts on its first `n` steps. Every card is read before any is changed, so a
 * wall lays out once more for each step some card needs, and only cards that are over pay for it.
 */
export function fitCards(cards, over, wear) {
  let left = cards;
  for (const card of left) wear(card, 0);
  for (let n = 1; n <= STEPS.length && left.length; n++) {
    left = left.filter(over);
    for (const card of left) wear(card, n);
  }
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

/** Fits the comfortable cards of `grid` (all, or those in `only`) to their figures. The phone's page has no such cards. */
export function tighten(grid, only = [...grid.children]) {
  if (document.documentElement.classList.contains("served")) return;
  for (const card of only) if (card.dataset.tight && !card.matches(FULL)) wear(card, 0);
  if (grid.dataset.density !== "compact") fitCards(only.filter((el) => el.matches(FULL)), over, wear);
}
