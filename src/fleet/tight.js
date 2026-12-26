// A worker's card is never taller than its figure is deep (#824): the figure hangs from the card's
// top at the one size every worker shares, and the card's foot cuts it. A card with more to show than
// that gives up rows until it fits, the least needed first. Measured on each card, so it holds at any
// width, in any layout and for any words. The rows are wall.css's, by the steps in `data-tight`.

/** A worker's picture is 9:16 and painted to its foot (scripts/cut_workers.py). */
export const CANVAS = 16 / 9;

/** What a tight card gives up, in order (wall.css: [data-tight], then [data-tight~="2"] and on). */
export const STEPS = [
  "the reply's words: an ask's and an error's Play moves onto their own line, any other reply keeps one line",
  "the labels' and the wrap-up's second line, and the whole wrap-up line while a note speaks",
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

/** Whether what is in a card of a set height (cardfit.js placeWall) pushes its bar past its foot. */
export const spills = (card) => {
  const bar = card.querySelector(".actions");
  return bar.getBoundingClientRect().bottom > card.getBoundingClientRect().bottom - card.clientTop * (card.currentCSSZoom ?? 1) + 1;
};

/** Whether `card` runs past the foot of its figure, as the shared canvas draws it. */
function over(card) {
  if (card.parentElement.dataset.placed === "grown") return spills(card);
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

/** A card's words, its account by its whole name whatever form it wears: that form follows the steps (accountfit.js), so it may not ask for them again. */
function wordsOf(card) {
  const acct = card.querySelector(".where > .acct");
  if (!acct) return card.textContent;
  const rest = document.createRange();
  rest.selectNodeContents(card);
  rest.setEndBefore(acct);
  const before = rest.toString();
  rest.selectNodeContents(card);
  rest.setStartAfter(acct);
  return [before, acct.dataset.full, rest].join("|");
}

let fonts = 0;
/** A font came in: every word may be as wide as it was not, so each card is measured again. */
export const refit = () => void fonts++;

/** All that a card's height comes from: its words, seen or not, its kind, and the widths of card and figure. */
const looksOf = (card) => [fonts, card.parentElement.dataset.placed, card.offsetWidth, card.offsetHeight, card.querySelector(".figure").offsetWidth, card.className, wordsOf(card)].join("|");
const fitted = new WeakMap(); // each tight card's looks once fitted: with the same ones, its steps stand unmeasured

/** `copy` is a clone of `card`: it stands as fitted as `card` does, so an unseen copy of the wall is measured only where it differs. */
export function carryFit(card, copy) {
  if (fitted.has(card)) fitted.set(copy, fitted.get(card));
}

/**
 * Fits the comfortable cards of `grid` (all, or those in `only`) to their figures; a compact card
 * wears no step. The phone's page cuts no card to a figure, so its cards keep every row. A card
 * still past its art's foot is marked `data-past`, and wall.css fades the foot. The card whose repo or
 * branch holds the focus is marked `data-keeps-where`, and keeps that row until it is fitted again: decided
 * here, not by :focus-within, and never while the card is pressed, or a press on Open terminal would move the
 * button from under the pointer.
 */
export function tighten(grid, only = [...grid.children]) {
  const full = grid.dataset.density === "compact" ? [] : only.filter((el) => el.matches(grid.dataset.placed === "grown" ? ".card" : FULL));
  const past = new Set();
  if (document.documentElement.classList.contains("served")) for (const card of full.filter(over)) past.add(card);
  else {
    const kept = new Set(full);
    for (const card of only) if (card.dataset.tight && !kept.has(card)) wear(card, 0);
    const focused = document.activeElement?.closest?.(".where")?.closest(".card");
    const freed = full.filter((card) => card.hasAttribute("data-keeps-where") && card !== focused && !card.matches(":active"));
    for (const card of freed) card.removeAttribute("data-keeps-where");
    if (full.includes(focused)) focused.setAttribute("data-keeps-where", "");
    const changed = full.filter((card) => !card.dataset.tight || freed.includes(card) || fitted.get(card) !== looksOf(card));
    for (const card of full) if (card.hasAttribute("data-past") && !changed.includes(card)) past.add(card);
    for (const card of fitCards(changed, over, wear)) past.add(card);
    for (const card of changed) if (card.dataset.tight) fitted.set(card, looksOf(card));
  }
  for (const card of only) if (card.hasAttribute("data-past") !== past.has(card)) card.toggleAttribute("data-past", past.has(card));
}
