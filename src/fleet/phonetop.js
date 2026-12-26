// The phone wall's header button and its two sheets, Fleet status and Usage
// (phonebar.js says what they show). The app's CI, Fleet and Open popovers
// move into the first; wall.js keeps painting them there.
import { focusLost } from "./dom.js";
import { openRows, statusView } from "./phonebar.js";

const make = (tag, props = {}, ...kids) => {
  const el = Object.assign(document.createElement(tag), props);
  el.append(...kids);
  return el;
};
const button = (props) => {
  const el = make("button", { type: "button", ...props });
  el.dataset.phone = ""; // shown on the phone wall (wall.css)
  return el;
};
const icon = (d) => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${d}"/></svg>`;
const CLOSE = icon("M6 6l12 12M18 6L6 18");
const CHEVRON = icon("M9 6l6 6-6 6");
const MARK = { ok: icon("M20 12a8 8 0 1 1-4.5-7.2M8.5 11.5l3 3L20 6"), info: icon("M12 11v6M12 7.5v.01M20 12a8 8 0 1 1-16 0 8 8 0 0 1 16 0z") };

const PULL_CLOSES = 80; // px down before a pull on the sheet's head closes it

/**
 * A bottom sheet: a modal dialog, so the page behind it is dimmed, inert and out of reach. It closes by
 * its button, Escape, a tap outside, or a pull down on its head, and `data-more` says more is below.
 * @part Bottom sheet: a panel on the phone wall. Not: the desktop, which has the side drawer.
 * @draws button
 */
export function createSheet({ id, title }) {
  const close = button({ className: "sheet-close", ariaLabel: "Close", innerHTML: CLOSE });
  const head = make("header", { className: "sheet-head" }, make("h2", { id: `${id}-title`, textContent: title }), close);
  const body = make("div", { className: "sheet-body", tabIndex: -1 });
  const dialog = make("dialog", { id, className: "sheet" }, head, body);
  dialog.setAttribute("aria-labelledby", `${id}-title`);
  document.body.append(dialog);

  let from = null;
  const shut = () => dialog.close();
  const more = () => dialog.toggleAttribute("data-more", body.scrollHeight - body.clientHeight - body.scrollTop > 4);
  body.addEventListener("scroll", more, { passive: true });
  new ResizeObserver(more).observe(body);
  close.addEventListener("click", shut);
  dialog.addEventListener("click", (e) => e.target === dialog && shut()); // its box is all head and body: this is the backdrop
  dialog.addEventListener("close", () => {
    dialog.style.translate = "";
    // Safari focuses no tapped button, so it has none to give back; and an opener with nothing left to open is gone.
    if (focusLost()) (from?.checkVisibility() ? from : document.querySelector("#wall > .card"))?.focus({ preventScroll: true });
  });

  let pull = null;
  head.addEventListener("pointerdown", (e) => {
    if (e.target.closest("button")) return;
    pull = { id: e.pointerId, y: e.clientY };
    head.setPointerCapture(e.pointerId);
  });
  const by = (e) => Math.max(0, e.clientY - pull.y);
  head.addEventListener("pointermove", (e) => {
    if (pull?.id === e.pointerId) dialog.style.translate = `0 ${by(e)}px`;
  });
  head.addEventListener("pointerup", (e) => {
    if (pull?.id !== e.pointerId) return;
    const far = by(e) > PULL_CLOSES;
    pull = null;
    if (far) shut();
    else dialog.style.translate = "";
  });
  head.addEventListener("pointercancel", () => {
    pull = null;
    dialog.style.translate = "";
  });

  return {
    dialog,
    body,
    title: head.querySelector("h2"),
    more,
    close: shut,
    open(opener) {
      from = opener;
      dialog.showModal();
      body.scrollTop = 0;
      more();
    },
  };
}

/** The header's status button at the end of `lead`, and the sheet it opens, holding `panels` and What's new's mark (`news`). */
export function createStatus({ lead, panels, news }) {
  const sheet = createSheet({ id: "status-sheet", title: "Fleet status" });
  const open = button({ id: "status-open" });
  open.setAttribute("aria-haspopup", "dialog");
  lead.insertBefore(open, news.nextSibling);
  open.addEventListener("click", () => sheet.open(open));

  const { ci, health, backlog } = panels;
  for (const panel of [ci, health, backlog]) {
    panel.removeAttribute("popover");
    panel.hidden = true;
    sheet.body.append(panel);
  }
  sheet.body.append(news);
  // The list it opens is outside this dialog, which would hold it inert.
  news.addEventListener("click", () => sheet.close(), { capture: true });

  // The checks that pass fold behind their count: what needs a look is the list.
  const passed = make("ul", { className: "health-checks" });
  const count = make("summary");
  const fold = make("details", {}, count, passed);
  health.querySelector(".health-checks").after(fold);

  const totals = make("p", { className: "open-sum" });
  const note = make("p", { className: "open-note" });
  backlog.querySelector(".backlog-title").after(totals);
  backlog.append(note);

  const views = { ci: null, health: null, backlog: null, link: true };
  function paint() {
    const v = statusView({ ...views, news: !news.hidden });
    open.hidden = v.hidden;
    if (v.hidden && sheet.dialog.open) sheet.close();
    open.dataset.tone = v.tone;
    open.toggleAttribute("data-news", v.news);
    open.setAttribute("aria-label", v.label);
    if (v.text) open.textContent = v.text;
    else open.innerHTML = MARK[v.mark];
    for (const [key, panel] of Object.entries(panels)) panel.hidden = !views[key]?.label;
    sheet.title.textContent = views.link ? "Fleet status" : "Fleet status, maybe out of date";
    sheet.more();
  }

  new MutationObserver(paint).observe(news, { attributes: true, attributeFilter: ["hidden"] }); // new changes, or a look at them

  return {
    /** Whether the stream that brings the readings is up. */
    link(up) {
      if (views.link === up) return;
      views.link = up;
      paint();
    },
    ci(view) {
      views.ci = view;
      if (view.gap) ci.querySelector(".ci-title").textContent = "CI was not fully read"; // "green across" would be a guess
      ci.querySelector(".ci-note").hidden = view.hidden; // all well: its title says so already
      paint();
    },
    health(view) {
      views.health = view;
      if (view.gap) health.querySelector(".health-title").textContent = `fleet doctor: ${view.note ? `${view.note}, and ` : ""}not every check was read`;
      const list = health.querySelector(".health-checks");
      const ok = [...list.children].filter((li) => li.dataset.status === "ok");
      list.hidden = ok.length === list.children.length;
      passed.replaceChildren(...ok);
      count.textContent = `${ok.length} ${ok.length === 1 ? "check" : "checks"} OK`;
      fold.hidden = !ok.length;
      health.querySelector(".health-note").hidden = view.tone !== "stale"; // else it counts the warnings listed above it
      paint();
    },
    backlog(raw, view, stale) {
      views.backlog = view;
      const { rows, known } = openRows(raw, { stale });
      const cell = (n, change) => {
        const td = make("td", { textContent: String(n ?? "?") });
        if (change) td.append(" ", make("span", { className: "by", textContent: change }));
        return td;
      };
      backlog.querySelector(".backlog-title").textContent = "Open work";
      totals.textContent = view.label.replace(/^Open: /, "");
      note.textContent = known || view.tone !== "ok" ? view.title : "Each repository's own change shows once a day of samples is in.";
      backlog.querySelector("tbody").replaceChildren(
        ...rows.map((r) => {
          const name = make("th", { scope: "row", textContent: r.repo });
          if (r.age) name.append(" ", make("span", { className: "by", textContent: r.age }));
          return make("tr", {}, name, cell(r.issues, r.issuesChange), cell(r.prs, r.prsChange));
        }),
      );
      paint();
    },
  };
}

/** The page's gauges open the Usage sheet; returns the list its gauges go in. */
export function createUsage({ limits }) {
  const sheet = createSheet({ id: "usage-sheet", title: "Usage" });
  const rows = make("ul", { className: "limit-rows" });
  sheet.body.append(make("div", { className: "limits" }, rows));
  const open = button({ id: "usage-open", ariaLabel: "Usage of every account", innerHTML: CHEVRON });
  open.setAttribute("aria-haspopup", "dialog");
  limits.append(open);
  open.addEventListener("click", () => sheet.open(open));
  return {
    rows,
    /** Shown while there is an account past the page's own. */
    paint(others) {
      open.hidden = !others;
      if (!others && sheet.dialog.open) sheet.close();
      sheet.more();
    },
  };
}
