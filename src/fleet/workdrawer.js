// Open work: every fleet repo's open issues and PRs, one click from the bar
// (#777), on the side panel the Ledger and Needs you share (sidepanel.js).
// ci.js `workView` says what it shows; this draws it, as text only.
import { workView } from "./ci.js";
import { openInApp } from "./dom.js";
import { MAKER_ICONS } from "./icons.js";
import { createSidePanel } from "./sidepanel.js";

const LISTS = [["issues", "issues", "issuesFlow", "issuesTitle"], ["prs", "pulls", "prsFlow", "prsTitle"]];
const MARKS = { stale: '<svg viewBox="0 0 12 12"><path d="M6 3.2V6l1.9 1.2"/></svg>', partial: "?", none: "?" };

const make = (tag, props = {}, ...kids) => {
  const el = Object.assign(document.createElement(tag), props);
  el.append(...kids);
  return el;
};

/**
 * Wire the drawer to `dialog`, toggled by `button`, sharing `edge` with the other side panels. `open(repo, list)`
 * opens a repo's "issues" or "pulls" in the browser; without it (a page in a browser) the links do.
 */
export function createWorkDrawer({ dialog, button, edge, open, onResized, saveWidth }) {
  const content = dialog.querySelector(".work-content");
  const sum = dialog.querySelector(".work-sum");
  const failed = make("p", { className: "hint work-failed" });
  failed.setAttribute("role", "status");
  const notes = make("div", { className: "work-notes" });
  const body = make("tbody");
  const foot = make("tfoot");
  const spans = LISTS.map(() => make("span", { className: "by" }));
  const head = make("tr", {}, make("th", { scope: "col", textContent: "Repository" }), ...["Issues", "PRs"].map((text, i) => make("th", { scope: "col", className: "num" }, spans[i], " ", text)));
  const table = make("table", { className: "work-table" }, make("thead", {}, head), body, foot);
  table.setAttribute("aria-labelledby", "work-title");
  content.replaceChildren(failed, table, notes);

  button.insertAdjacentHTML("afterbegin", MAKER_ICONS.github);
  const mark = make("span", { className: "bi-mark", hidden: true });
  mark.setAttribute("aria-hidden", "true");
  button.append(mark);
  const tip = button.querySelector(".vs-tip");

  /** A count, what the day did to it in front, and the way to its list when the repo's owner is known. */
  function cell(r, [key, list, by, title]) {
    const n = r[key];
    const td = make("td", { className: `num${n === 0 ? " is-zero" : ""}` });
    if (r[by]) {
      const small = make("span", { className: "by", textContent: r[by], title: r[title] });
      small.setAttribute("aria-hidden", "true"); // a screen reader hears it in words
      td.append(small, make("span", { className: "visually-hidden", textContent: `${r[title]}. ` }), " ");
    }
    if (!r.fullName || n === null) td.append(String(n ?? "?"));
    else {
      const a = make("a", { href: `https://github.com/${r.fullName}/${list}`, target: "_blank", rel: "noopener noreferrer", textContent: String(n) });
      a.dataset.at = `${r.repo} ${list}`;
      a.setAttribute("aria-label", `${n}, ${r.repo}'s open ${list === "pulls" ? "pull requests" : "issues"} on GitHub`);
      if (open) openInApp(a, () => open(r.repo, list), failed);
      td.append(a);
    }
    return td;
  }
  const row = (name, cells, { cls = "", age = "" } = {}) =>
    make("tr", { className: cls }, make("th", { scope: "row" }, name, ...(age ? [" ", make("span", { className: "age", textContent: age })] : [])), ...cells);

  let drawn = "";
  /** Draw VIEW's table, unless it is the one on screen; a link that has the focus keeps it. */
  function draw(view) {
    const key = JSON.stringify([view.rows, view.unread, view.total, view.window]);
    if (key === drawn) return;
    drawn = key;
    const held = table.contains(document.activeElement) ? document.activeElement.dataset.at : null;
    const unknown = () => ["?", "?"].map((textContent) => make("td", { className: "num", textContent }));
    for (const span of spans) span.textContent = view.window;
    body.replaceChildren(...view.rows.map((r) => row(r.repo, LISTS.map((l) => cell(r, l)), r)), ...view.unread.map((name) => row(name, unknown(), { cls: "is-unread" })));
    const { total } = view;
    foot.replaceChildren(...(total ? [row(total.partial ? "Total, at least" : "Total", LISTS.map((l) => cell(total, l)), total)] : []));
    table.hidden = !total;
    if (held) ([...table.querySelectorAll("a")].find((a) => a.dataset.at === held) ?? panel.title).focus({ preventScroll: true });
  }

  const panel = createSidePanel({ name: "work", dialog, button, edge, onResized, saveWidth, onShut: () => (failed.textContent = "") });

  /** Show the CI watch's `backlog`; `stale` once the watch has not reported for `ageMinutes`. */
  function show(backlog, { stale, ageMinutes } = {}) {
    const view = workView(backlog, { stale, ageMinutes });
    button.setAttribute("aria-label", view.name);
    tip.textContent = view.tip;
    mark.hidden = view.tone === "ok";
    if (mark.dataset.tone !== view.tone) {
      mark.dataset.tone = view.tone;
      mark.innerHTML = MARKS[view.tone] ?? "";
    }
    sum.textContent = view.sum;
    notes.replaceChildren(...view.notes.map((textContent) => make("p", { className: "hint", textContent })));
    draw(view);
  }
  show(null);

  return { show, setWidth: (w) => panel.setWidth(w) };
}
