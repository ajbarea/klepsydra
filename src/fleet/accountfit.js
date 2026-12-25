// How a full card says its account (#1107): the whole label where it fits, else a short form, else its
// icon beside the repo's marks, with the name on hover and to a screen reader. Left out only when even
// the icon would cut the repo.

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

const wear = (acct, form, up = false) => {
  const { full = "", short } = acct.dataset;
  acct.dataset.form = form;
  acct.toggleAttribute("data-up", up);
  const text = form === "short" ? short : full;
  const words = acct.lastElementChild;
  if (words.textContent !== text) words.textContent = text;
  if (form === "full") {
    acct.removeAttribute("role");
    acct.removeAttribute("aria-label");
  } else {
    acct.setAttribute("role", "img");
    acct.setAttribute("aria-label", acct.title);
  }
};

// The largest first; `up` puts it on the repo's line, before the branch.
const FORMS = [["full"], ["full", true], ["short"], ["short", true], ["icon", true]];

/**
 * Give each account on `grid`'s cards the largest form its row has room for, when `fit`; else the
 * whole label. A form has room when it shows whole and takes nothing from the repo or the branch.
 * Every card tries a form at once, so a wall lays out once a form, and only while a card still looks.
 */
export function wearAccounts(grid, fit) {
  const shown = [...grid.querySelectorAll(":scope > .card .acct:not([hidden])")];
  for (const acct of shown) wear(acct, "full");
  if (!fit) return;
  const within = (el, row) => el.getBoundingClientRect().bottom <= row.getBoundingClientRect().bottom + 1;
  const whole = (el) => el.scrollWidth <= el.clientWidth + 1;
  // What a row shows of its repo and its branch: the account may cost neither.
  const others = (row) => {
    const branch = row.querySelector(".branch:not([hidden])");
    return [whole(row.querySelector(".repo")), !branch || within(branch, row), !branch || whole(branch.lastElementChild)];
  };
  let looking = shown.map((acct) => ({ acct, row: acct.closest(".where") })).filter(({ row }) => row.offsetHeight);
  for (const it of looking) it.had = others(it.row);
  for (const [form, up] of FORMS) {
    const trying = looking.filter(({ acct }) => form !== "short" || acct.dataset.short);
    for (const { acct } of trying) wear(acct, form, up);
    const fits = new Set(trying.filter(({ acct, row, had }) => {
      const has = others(row);
      return within(acct, row) && whole(acct.lastElementChild) && had.every((h, i) => !h || has[i]);
    }));
    looking = looking.filter((it) => !fits.has(it));
    if (!looking.length) return;
  }
  for (const { acct } of looking) wear(acct, "none");
}
