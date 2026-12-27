// How a full card says its account (#1107): the whole label where it fits, else a short form, else its
// icon, with the name on hover and to a screen reader. Where even the icon has no room of its own it
// takes the engine mark's, which is as wide: no label is cut for it, and it is left out only on a card
// with no such mark. On a grown card, whose height is set, a form that would push the bar past the foot has no room either.

import { spills } from "./tight.js";

/**
 * Each account label's short form: its first word, when no other label starts with that word. Two
 * accounts never share one, and a label of one word has none.
 */
export function shortLabels(labels) {
  const first = (label) => label.split(/[\s\-_/·.]+/).find(Boolean) ?? label;
  const all = [...new Set(labels)];
  return new Map(all.map((label) => {
    const word = first(label);
    const alone = all.every((other) => other === label || first(other).toLowerCase() !== word.toLowerCase());
    return [label, alone && word !== label ? word : null];
  }));
}

const wear = (acct, form, up = false, swap = false) => {
  const { full = "", short } = acct.dataset;
  acct.dataset.form = form;
  acct.toggleAttribute("data-up", up);
  acct.toggleAttribute("data-swap", swap);
  const text = form === "short" ? short : full;
  const words = acct.lastElementChild;
  if (words.textContent !== text) words.textContent = text;
  if (form === "full") {
    acct.removeAttribute("role");
    acct.removeAttribute("aria-label");
  } else {
    acct.setAttribute("role", "img");
    acct.setAttribute("aria-label", acct.dataset.tip);
  }
};

// The largest first; `up` puts it on the repo's line, before the branch, and `swap` in the engine mark's place there.
const FORMS = [["full"], ["full", true], ["short"], ["short", true], ["icon", true], ["icon"], ["icon", true, true]];

// What each row was fitted to: the same again needs no look. Its width to the fraction, since cards three across are thirds of a pixel wide.
let fitted = new WeakMap();
const looksOf = (acct, row) => JSON.stringify([
  row.getBoundingClientRect().width, row.closest(".card").className, row.closest(".card").dataset.tight, acct.dataset.full, acct.dataset.short,
  ...[".repo", ".engine-badge", ".gh", ".branch", ".browser-chip"].map((s) => { const el = row.querySelector(s); return el && !el.hidden ? el.textContent : null; }),
]);

/**
 * Give each account on `grid`'s cards the largest form its row has room for, when `fit`; else the
 * whole label. A form has room when it shows whole and costs the row's other labels nothing: each that
 * is whole, or in sight, without the account stays so, and the repo's name shows no less of itself. Every card tries a form at once, so a wall lays out once a form, and only while a card
 * still looks; a card whose row is as it was is left alone, unless `afresh` (another font has other widths).
 */
export function wearAccounts(grid, fit, afresh = false) {
  const shown = [...grid.querySelectorAll(":scope > .card .acct:not([hidden])")];
  if (!fit) {
    for (const acct of shown) {
      wear(acct, "full");
      fitted.delete(acct);
    }
    return;
  }
  if (afresh) fitted = new WeakMap();
  const rows = shown.map((acct) => ({ acct, row: acct.closest(".where") })).filter(({ row }) => row.offsetHeight);
  for (const it of rows) it.looks = looksOf(it.acct, it.row);
  let looking = rows.filter(({ acct, looks }) => fitted.get(acct) !== looks);
  if (!looking.length) return;
  for (const { acct, looks } of looking) fitted.set(acct, looks);
  // A branch that holds the focus may have scrolled its row (wall.js): judged from the top, and put back.
  const scrolled = looking.filter(({ row }) => row.scrollTop).map(({ row }) => [row, row.scrollTop]);
  for (const [row] of scrolled) row.scrollTop = 0;
  const within = (el, row) => el.getBoundingClientRect().bottom <= row.getBoundingClientRect().bottom + 1;
  const whole = (el) => el.scrollWidth <= el.clientWidth + 1;
  // The repo by its width, since a name too long for its line could lose more, and one a tenth of a pixel short loses two letters; the rest by yes or no (1 or 0).
  const others = (row) => [row.querySelector(".repo").getBoundingClientRect().width, ...[...row.querySelectorAll(":is(.branch, .browser-chip):not([hidden])")].flatMap((el) => [within(el, row), whole(el.lastElementChild)])];
  for (const { acct } of looking) wear(acct, "none");
  const set = grid.dataset.placed === "grown";
  for (const it of looking) it.had = others(it.row);
  for (const it of looking) it.card = set && !spills(it.row.closest(".card")) ? it.row.closest(".card") : null; // one past its foot without it is not the account's doing
  for (const [form, up, swap] of FORMS) {
    const trying = looking.filter(({ acct }) => form !== "short" || acct.dataset.short);
    for (const { acct } of trying) wear(acct, form, up, swap);
    const fits = new Set(trying.filter(({ acct, row, had, card }) => {
      const has = others(row);
      return within(acct, row) && whole(acct.lastElementChild) && had.every((h, i) => has[i] > h - 0.02) && !(card && spills(card));
    }));
    looking = looking.filter((it) => !fits.has(it));
    if (!looking.length) break;
  }
  for (const { acct } of looking) wear(acct, "none");
  for (const [row, top] of scrolled) row.scrollTop = top;
}
