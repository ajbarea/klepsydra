// What's new (#950): the header's mark, and the sheet it opens, one plain line
// per pull request that came in since AJ last looked, on a river that runs
// through the faces of whoever made each. The view comes from the app
// (whatsnew_subscribe, src-tauri/fleet/src/whatsnew.rs) or the phone's
// /whatsnew.json. The first half of this file is free of the DOM.

import { focusLost } from "./dom.js";
import { bothTones } from "./model.js";

const FACES_ON_MARK = 3;
const DAY_MS = 86_400_000;

const count = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** Whether the look `seen` (commit times by part) covers everything `held` does. */
export const covers = (seen, held) => ["app", "fleet"].every((p) => (held?.[p] ?? 0) <= (seen?.[p] ?? 0));

/** The later of two looks for each part: a look at an older build takes nothing back. */
export const later = (a, b) => Object.fromEntries(["app", "fleet"].map((p) => [p, Math.max(a?.[p] ?? 0, b?.[p] ?? 0) || null]));

/** Whether the header's mark shows for `view`, and its words: only for what came in since the last look, or before a first one. */
export function markView(view, seen = null) {
  const fresh = view?.mark !== false && (view?.new > 0 || view?.first === true) && !covers(seen, view?.held);
  if (!fresh) return { hidden: true, title: "" };
  return { hidden: false, title: view.new > 0 ? `${count(view.new, "change")} since you last looked` : "What changed in klepsydra lately" };
}

/** "Hermes", "Hermes and Daphne", "Hermes, Daphne and 3 more": whoever made the most first. */
export function makers(changes, nameOf) {
  const by = new Map();
  for (const c of changes) {
    const name = c.face && nameOf(c.face);
    if (name) by.set(name, (by.get(name) ?? 0) + 1);
  }
  const names = [...by].sort((a, b) => b[1] - a[1]).map(([name]) => name);
  if (names.length > 3) return `${names[0]}, ${names[1]} and ${names.length - 2} more`;
  return names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : (names[0] ?? "");
}

/** The sheet's one line: what came in, and who made it. */
export function summary(view, nameOf, phone = false) {
  const all = Array.isArray(view?.changes) ? view.changes : [];
  const fresh = all.filter((c) => c.new);
  const looked = `since you last looked${phone ? " on the PC" : ""}`;
  if (!all.length) return "No change to show yet.";
  if (!fresh.length) return view.first ? `${count(all.length, "change")} came in over the last 30 days.` : `Nothing new ${looked}.`;
  const who = makers(fresh, nameOf);
  return `${count(fresh.length, "change")} came in ${looked}${who ? `, made by ${who}` : ""}.`;
}

/** What the list leaves out, and why: changes still on their way, and a part that cannot say what it holds. */
export function leftOut(view) {
  const said = [];
  const { app = 0, fleet = 0 } = view?.waiting ?? {};
  const arrive = (n) => (n === 1 ? "1 more change arrives" : `${n} more changes arrive`);
  if (app > 0) said.push(`${arrive(app)} with the next app build.`);
  if (fleet > 0) said.push(`${arrive(fleet)} with the next fleet install.`);
  const unknown = view?.unknown ?? [];
  if (unknown.includes("app")) said.push("This build of the app does not say which version it is, so its own changes are not listed.");
  if (unknown.includes("fleet")) said.push("The fleet scripts have no install on record yet, so their changes are not listed.");
  return said;
}

/** `changes` as rows, the dependency bumps among them folded into one, where the newest of them stood. */
export function fold(changes) {
  const bumps = changes.filter((c) => c.deps);
  if (bumps.length < 2) return changes.map((c) => ({ ...c, key: `pr-${c.pr}` }));
  const rows = [];
  for (const c of changes) {
    if (!c.deps) rows.push({ ...c, key: `pr-${c.pr}` });
    else if (c === bumps[0]) rows.push({ key: "deps", at: c.at, line: count(bumps.length, "dependency update"), prs: bumps.map((b) => b.pr), face: null, deps: true });
  }
  return rows;
}

/** `changes` by local day, newest first: [{ label, rows, total }]. */
export function byDay(changes, nowMs) {
  const start = (ms) => new Date(ms).setHours(0, 0, 0, 0);
  const days = new Map();
  for (const c of changes) {
    const day = start(c.at * 1000);
    if (!days.has(day)) days.set(day, []);
    days.get(day).push(c);
  }
  // Rounded: a day the clocks change on is an hour short or long.
  const ago = (day) => Math.round((start(nowMs) - day) / DAY_MS);
  const label = (day) => ["Today", "Yesterday"][ago(day)] ?? new Date(day).toLocaleDateString([], { weekday: "long", month: "short", day: "numeric" });
  return [...days].map(([day, list]) => ({ key: String(day), label: label(day), rows: fold(list), total: list.length }));
}

/**
 * The river through `points` ({x, y}, a face's middle, top to bottom), each
 * bend a smooth S: one path a stretch, from each face to the next, so each
 * takes the colour of the face it leaves. The first starts at `top`, the last
 * runs on to `bottom`.
 */
export function riverPaths(points, top, bottom) {
  if (!points.length) return [];
  const bend = (a, b) => {
    const mid = (a.y + b.y) / 2;
    return `M${a.x} ${a.y}C${a.x} ${mid} ${b.x} ${mid} ${b.x} ${b.y}`;
  };
  const middle = (points[0].x + (points[1]?.x ?? points[0].x)) / 2;
  const course = [{ x: middle, y: top }, ...points, { x: middle, y: bottom }];
  return course.slice(1).map((p, i) => bend(course[i], p));
}

const make = (tag, props = {}, ...children) => {
  const el = Object.assign(document.createElement(tag), props);
  el.append(...children);
  return el;
};
const svg = (tag, props = {}) => {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(props)) el.setAttribute(k, v);
  return el;
};

/**
 * Wire the header's `button` to the `sheet`. `person(face, id)` is a face in
 * the cast worn now ({ name, face, face2x, accent }); `host()` the orchestrator
 * on duty, whose loop `stand(slot, who)` plays, or false; `open(pr, url)` opens
 * a pull request in the app (null: the link opens itself); `read()` fetches the
 * list where it does not come with the view (the phone); `looked(held)` keeps
 * that AJ has looked, `seen()` what this page alone remembers of that. `home()`
 * takes the focus when the sheet closes and the mark that opened it is gone.
 */
export function createWhatsNew({ button, sheet, person, host, stand, open = null, read = null, looked, seen = () => null, home, phone = false, now = Date.now }) {
  let view = null; // the latest: what the mark tells
  let turn = 0; // one a time the sheet opens: a list that comes late for the last one is dropped

  const close = make("button", { type: "button", className: "wn-close", ariaLabel: "Close" });
  close.dataset.phone = "";
  close.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg>';
  close.autofocus = true;
  close.addEventListener("click", () => sheet.hidePopover());
  const slot = make("span", { className: "wn-host" });
  slot.setAttribute("aria-hidden", "true");
  const sum = make("p", { className: "wn-sum", id: "wn-sum" });
  const note = make("p", { className: "wn-note" }); // why a link did not open
  note.setAttribute("role", "status");
  const title = make("h2", { id: "wn-title", textContent: "What's new" });
  const body = make("div", { className: "wn-body", tabIndex: -1 });
  sheet.setAttribute("role", "dialog");
  sheet.setAttribute("aria-labelledby", "wn-title");
  sheet.setAttribute("aria-describedby", "wn-sum");
  sheet.replaceChildren(make("header", { className: "wn-top" }, slot, make("div", { className: "wn-words" }, title, sum, note), close), body);

  const nameOf = (face) => person(face, face).name;
  const tone = (el, accent) => accent && el.style.setProperty("--maker", bothTones(accent));

  /** Pull request `pr`'s link: in the app the app opens it, since its window opens no other. */
  function link(repo, pr, text) {
    const el = make("a", { textContent: text });
    if (!repo) return el;
    Object.assign(el, { href: `https://github.com/${repo}/pull/${pr}`, target: "_blank", rel: "noopener noreferrer" });
    if (open) {
      const go = (e) => {
        e.preventDefault();
        if (e.type === "auxclick" && e.button !== 1) return;
        open(pr).then(
          () => (note.textContent = ""),
          (err) => (note.textContent = `Not opened: ${typeof err === "string" ? err : (err?.message ?? err)}`),
        );
      };
      el.addEventListener("click", go);
      el.addEventListener("auxclick", go);
    }
    return el;
  }

  function row(repo, c, when) {
    const who = c.face ? person(c.face, c.face) : null;
    const li = make("li", { className: "wn-row" });
    li.dataset.key = c.key;
    const drop = make("span", { className: "wn-face" });
    if (who) {
      drop.append(make("img", { src: who.face, alt: "", decoding: "async" }));
      tone(li, who.accent);
    } else drop.classList.add("wn-drop");
    const at = new Date(c.at * 1000);
    const meta = make("span", { className: "wn-meta" });
    const time = make("time", { dateTime: at.toISOString(), textContent: at.toLocaleString([], when) });
    if (c.prs) meta.append(...c.prs.flatMap((pr) => [link(repo, pr, `#${pr}`), " "]), time);
    else meta.append(...(who ? [make("b", { textContent: who.name }), " "] : []), make("span", { textContent: `#${c.pr}` }), " ", time);
    li.append(drop, make("div", { className: "wn-text" }, c.prs ? make("span", { className: "wn-line", textContent: c.line }) : Object.assign(link(repo, c.pr, c.line), { className: "wn-line" }), meta));
    return li;
  }

  const river = svg("svg", { class: "wn-river", "aria-hidden": "true" });
  let run = null; // the list the river runs through, while one is shown
  function drawRiver() {
    if (!run?.isConnected) return;
    const rows = [...run.children].filter((el) => el.matches(".wn-row"));
    const points = rows.map((li) => {
      const f = li.firstElementChild;
      return { x: li.offsetLeft + f.offsetLeft + f.offsetWidth / 2, y: li.offsetTop + f.offsetTop + f.offsetHeight / 2 };
    });
    const height = run.offsetHeight;
    river.setAttribute("height", height);
    const paths = riverPaths(points, 0, height);
    river.replaceChildren(
      ...["bed", "flow"].flatMap((kind) =>
        paths.map((d, i) => {
          const p = svg("path", { d, class: kind });
          const from = rows[Math.max(0, i - 1)];
          p.style.setProperty("--maker", from.style.getPropertyValue("--maker") || "var(--tone-quiet)");
          return p;
        }),
      ),
    );
  }
  new ResizeObserver(drawRiver).observe(body);

  /** Fill the sheet with view `v`, kept as it is until the sheet closes, so what was new stays marked while it is read. */
  function fill(v) {
    const all = v?.changes ?? [];
    const fresh = all.filter((c) => c.new);
    const past = all.filter((c) => !c.new);
    sum.textContent = summary(v, nameOf, phone);
    const parts = [];
    run = null;
    if (fresh.length) {
      run = make("ol", { className: "wn-run" });
      const day = (c) => new Date(c.at * 1000).toDateString();
      const oneDay = day(fresh[0]) === day(fresh.at(-1)) && day(fresh[0]) === new Date(now()).toDateString();
      const when = { hour: "numeric", minute: "2-digit", ...(!oneDay && { weekday: "short" }) };
      run.append(...fold(fresh).map((c, i) => {
        const li = row(v.repo, c, when);
        li.style.setProperty("--i", Math.min(i, 12)); // what stands below the first screen waits no longer
        return li;
      }));
      run.prepend(river);
      parts.push(run);
    }
    const said = leftOut(v);
    if (said.length) parts.push(make("p", { className: "wn-left", textContent: said.join(" ") }));
    if (past.length) {
      parts.push(make("h3", { className: "wn-past", textContent: v.first ? "The last 30 days" : "Past updates" }));
      byDay(past, now()).forEach((d, i) => {
        const days = make("details", { className: "wn-day", open: !fresh.length && i === 0 });
        const list = make("ol", { className: "wn-bed" }, ...d.rows.map((c) => row(v.repo, c, { hour: "numeric", minute: "2-digit" })));
        days.append(make("summary", {}, make("span", { textContent: d.label }), make("span", { className: "wn-n", textContent: count(d.total, "change") })), list);
        parts.push(days);
      });
    }
    body.replaceChildren(...parts);
    body.scrollTop = 0;
    drawRiver();
    // Played once a time it opens, never again for a resize.
    sheet.classList.remove("wn-arrive");
    void sheet.offsetWidth;
    sheet.classList.add("wn-arrive");
  }

  function standHost() {
    const who = host();
    tone(slot, who.accent);
    if (stand(slot, who)) return;
    slot.replaceChildren(make("img", { src: who.figure?.src ?? who.face2x ?? who.face, alt: "" }));
  }

  async function show() {
    const mine = ++turn;
    note.textContent = "";
    standHost();
    let v = view;
    if (read) {
      sum.textContent = "Reading what changed…";
      body.replaceChildren();
      v = await read().catch(() => null);
      if (mine !== turn) return;
    }
    if (!v) {
      sum.textContent = read ? "The list could not be read. Close this and try again." : "No list yet: the next fleet install or app build writes it.";
      body.replaceChildren();
      return;
    }
    fill(v);
    looked(v.held);
    paint(); // the phone's own memory of the look, at once
  }

  function paint() {
    const m = markView(view, seen());
    button.hidden = m.hidden;
    if (m.hidden) return;
    button.title = m.title;
    const faces = [...new Set((view.changes ?? []).filter((c) => c.new || view.first).map((c) => c.face).filter(Boolean))].slice(0, FACES_ON_MARK);
    const stack = button.querySelector(".wn-stack");
    const key = faces.map((f) => person(f, f).face).join(" ");
    if (stack.dataset.key === key) return;
    stack.dataset.key = key;
    stack.replaceChildren(...faces.map((f) => {
      const who = person(f, f);
      const img = make("img", { src: who.face, alt: "", decoding: "async" });
      tone(img, who.accent);
      return img;
    }));
  }

  sheet.addEventListener("toggle", (e) => {
    if (e.newState === "open") show();
    else {
      turn++;
      slot.replaceChildren(); // its loop with it
      // The mark went with the look, so the browser has nothing to give the focus back to, and
      // leaves it in the sheet while that slides out.
      if (button.hidden && (focusLost() || sheet.contains(document.activeElement))) home().focus({ preventScroll: true });
    }
  });
  button.addEventListener("click", () => sheet.showPopover({ source: button }));

  return {
    /** The newest view; null once there is none. The sheet, if open, keeps what it shows. */
    take(v) {
      view = v;
      paint();
    },
    /** Open the sheet from elsewhere: `from` gets the focus back. */
    open: (from) => sheet.showPopover({ source: from }),
    /** The cast changed: the mark's faces with it. */
    dress: paint,
  };
}
