// What's new (#950): the bar's icon, and the side drawer it opens (sidepanel.js),
// one plain line per pull request that came in since AJ last looked, on a river
// that runs through the faces of whoever made each. The view comes from the app
// (whatsnew_subscribe, src-tauri/fleet/src/whatsnew.rs) or the phone's
// /whatsnew.json. The first half of this file is free of the DOM.

import { openInApp, usable } from "./dom.js";
import { bothTones } from "./model.js";
import { createSidePanel } from "./sidepanel.js";

const FACES_ON_MARK = 3;
const DAY_MS = 86_400_000;

const count = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** Whether the look `seen` (commit times by part) covers everything `held` does. */
export const covers = (seen, held) => ["app", "fleet"].every((p) => (held?.[p] ?? 0) <= (seen?.[p] ?? 0));

/** The later of two looks for each part: a look at an older build takes nothing back. */
export const later = (a, b) => Object.fromEntries(["app", "fleet"].map((p) => [p, Math.max(a?.[p] ?? 0, b?.[p] ?? 0) || null]));

/** Whether the mark of something new shows for `view`, and its words: only for what came in since the last look, or before a first one. */
export function markView(view, seen = null) {
  const fresh = view?.mark !== false && (view?.new > 0 || view?.first === true) && !covers(seen, view?.held);
  if (!fresh) return { hidden: true, title: "" };
  return { hidden: false, title: view.new > 0 ? `${count(view.new, "change")} since you last looked` : "What changed in klepsydra lately" };
}

/** `view`, which came while the list `shown` is being read: what is new in either stays marked. */
export function joined(view, shown) {
  const kept = new Set((shown?.changes ?? []).filter((c) => c.new).map((c) => c.pr));
  return { ...view, changes: (view.changes ?? []).map((c) => (kept.has(c.pr) ? { ...c, new: true } : c)) };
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

/** The header's one line: what came in, and who made it. */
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
 * Wire What's new to the empty `<dialog>` `dialog`, on the drawers' `edge`, toggled
 * by `button`: the bar's icon, whose dot and tip say something is new, or the
 * phone's pill, there only while something is. `person(face, id)` is a face in
 * the cast worn now ({ name, face, face2x, accent }); `host()` the orchestrator
 * on duty, whose loop `stand(slot, who)` plays, or false; `open(pr, url)` opens
 * a pull request in the app (null: the link opens itself); `read()` fetches the
 * list where it does not come with the view (the phone); `looked(held)` keeps
 * that AJ has looked, or answers false where it could not; `seen()` is what
 * this page alone remembers of that. `home()`
 * takes the focus when the drawer closes and what opened it is gone.
 */
export function createWhatsNew({ button, dialog, edge, person, host, stand, open = null, read = null, looked, seen = () => null, home, phone = false, now = Date.now }) {
  let view = null; // the latest: what the mark tells
  let shown = null; // the one on show, whose new changes stay marked while they are read
  let shownDay = ""; // the date it was filled on, which its days are named by
  let arrival = 0; // one a time the river plays in
  let told = null; // what the last look kept here covered
  let turn = 0; // one a time the drawer opens: a list that comes late for the last one is dropped
  let resuming = false; // shut for a while (Settings): the list waits as it is
  let from = null; // what opened it, if not its button

  const slot = make("span", { className: "wn-host" });
  const note = make("p", { className: "wn-note" }); // why a link did not open
  note.setAttribute("role", "status");
  const body = make("div", { className: "wn-body" });
  const panel = createSidePanel({
    name: "whatsnew", title: "What's new", dialog, content: make("div", {}, note, body), art: slot, button, edge,
    returnTo: () => [from, button].find(usable) ?? home(),
    onOpen: () => show(),
    onLayout: (anew) => {
      if (anew && body.classList.contains("wn-arrive")) settle();
    },
    onShut: (forGood) => {
      turn++;
      settle();
      slot.replaceChildren(); // its loop with it
      resuming = !forGood;
      if (resuming) return;
      look(); // what came in while it was open was on show
      from = null;
    },
  });
  const sum = panel.line;

  const nameOf = (face) => person(face, face).name;
  const tone = (el, accent) => accent && el.style.setProperty("--maker", bothTones(accent));

  /** Pull request `pr`'s link: in the app the app opens it, since its window opens no other. */
  function link(repo, pr, text) {
    const el = make("a", { textContent: text });
    if (!repo) return el;
    Object.assign(el, { href: `https://github.com/${repo}/pull/${pr}`, target: "_blank", rel: "noopener noreferrer" });
    if (open) openInApp(el, () => open(pr), note);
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
    const tones = rows.map((li) => li.style.getPropertyValue("--maker"));
    const key = JSON.stringify([points, height, tones]);
    if (river.dataset.key === key) return; // the same river: it flows on
    river.dataset.key = key;
    river.setAttribute("height", height);
    const paths = riverPaths(points, 0, height);
    river.replaceChildren(
      ...["bed", "flow"].flatMap((kind) =>
        paths.map((d, i) => {
          const p = svg("path", { d, class: kind });
          p.style.setProperty("--maker", tones[Math.max(0, i - 1)] || "var(--tone-quiet)");
          return p;
        }),
      ),
    );
  }
  new ResizeObserver(drawRiver).observe(body);

  /**
   * Where the reader is in the list: the days they unfolded or shut, the link or the day that has the focus, and the
   * row at the top. `back()` puts them there again once the list was filled anew.
   */
  function place() {
    const days = new Map([...body.querySelectorAll(".wn-day")].map((d) => [d.dataset.key, d.open]));
    const has = body.contains(document.activeElement) ? document.activeElement : null;
    const [href, day] = [has?.href, has?.closest("summary")?.parentElement.dataset.key];
    const scroller = body.closest(".side-body");
    const rows = () => [...body.querySelectorAll(".wn-row, .wn-day")].filter((el) => el.checkVisibility());
    const id = (el) => [el.closest(".wn-day")?.dataset.key, el.dataset.key].join(); // each day may fold its own dependency updates
    const top = (el) => el.getBoundingClientRect().top;
    const head = scroller.firstElementChild.getBoundingClientRect().bottom;
    const row = scroller.scrollTop > 0 ? rows().find((el) => top(el) >= head) : null;
    const [was, key] = row ? [top(row), id(row)] : [];
    return {
      days,
      back() {
        const now = row && rows().find((el) => id(el) === key);
        if (now) scroller.scrollTop += top(now) - was;
        if (!has) return;
        const same = day ? body.querySelector(`.wn-day[data-key="${day}"] > summary`) : [...body.querySelectorAll("a")].find((a) => a.href === href && a.checkVisibility());
        (same ?? panel.title).focus({ preventScroll: true });
      },
    };
  }

  /** Fill the drawer with view `v`; `arrive` plays the river in from the top, else the reader keeps their place. */
  function fill(v, arrive) {
    const reader = arrive ? null : place();
    shown = v;
    shownDay = new Date(now()).toDateString();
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
        const days = make("details", { className: "wn-day", open: reader?.days.get(d.key) ?? (!fresh.length && i === 0) });
        days.dataset.key = d.key;
        const list = make("ol", { className: "wn-bed" }, ...d.rows.map((c) => row(v.repo, c, { hour: "numeric", minute: "2-digit" })));
        days.append(make("summary", {}, make("span", { textContent: d.label }), make("span", { className: "wn-n", textContent: count(d.total, "change") })), list);
        parts.push(days);
      });
    }
    body.replaceChildren(...parts);
    drawRiver();
    settle();
    reader?.back();
    if (arrive) playIn();
  }

  /** The river has arrived, or need not: every row stands. */
  function settle() {
    arrival++;
    body.classList.remove("wn-arrive");
  }

  /**
   * Play the river in from the top, once a time the drawer opens. A drawer put in another mode, or in the same one for
   * another width, is shut and shown anew, which would play it again and empty a list being read: that settles it, as
   * shutting does (onLayout, onShut).
   */
  async function playIn() {
    const mine = ++arrival;
    await null; // filled as it opens, it is on screen only now: hidden, nothing scrolls or plays
    if (mine !== arrival || !panel.isOpen) return;
    drawRiver(); // before it flows: a stretch drawn anew ends it
    body.closest(".side-body").scrollTop = 0;
    void body.offsetWidth;
    body.classList.add("wn-arrive");
    await Promise.allSettled(body.getAnimations({ subtree: true }).map((a) => a.finished));
    if (mine === arrival) settle();
  }

  /** Bring what is on show up to date in place: with what came in since, in the cast worn now, its days named as of today. */
  function refresh() {
    if (view && !read && !(shown && covers(shown.held, view.held))) fill(joined(view, shown), !shown);
    else if (shown) fill(view && !read ? { ...shown, waiting: view.waiting, unknown: view.unknown } : shown, false);
    else if (!read) none();
  }

  /** Keep that what is on show was looked at. */
  function look() {
    if (!shown || (told && covers(told, shown.held))) return;
    const [was, mine] = [told, shown.held];
    told = mine;
    Promise.resolve(looked(mine)).then((kept) => {
      if (kept === false && told === mine) told = was; // the next look tells it again
    });
    paint(); // the phone's own memory of the look, at once
  }

  function standHost() {
    const who = host();
    tone(slot, who.accent);
    if (stand(slot, who)) return;
    slot.replaceChildren(make("img", { src: who.figure?.src ?? who.face2x ?? who.face, alt: "" }));
  }

  const none = () => {
    sum.textContent = read ? "The list could not be read. Close this and try again." : "No list yet: the next fleet install or app build writes it.";
    body.replaceChildren();
  };

  /** The drawer opens. As the page loads there is no list yet: what comes is looked at once the drawer is shut (onShut). */
  async function show() {
    const mine = ++turn;
    standHost();
    if (resuming) {
      resuming = false;
      await null; // on screen, so the reader's place in it can be told
      if (mine === turn) refresh();
      return;
    }
    note.textContent = "";
    shown = null;
    let v = view;
    if (read) {
      sum.textContent = "Reading what changed…";
      body.replaceChildren();
      v = await read().catch(() => null);
      if (mine !== turn) return;
    }
    if (!v) {
      none();
      return;
    }
    fill(v, true);
    look();
  }

  function paint() {
    const m = markView(view, seen());
    if (!phone) {
      const by = makers((view?.changes ?? []).filter((c) => c.new), nameOf);
      const news = m.hidden ? "" : `${m.title}${by ? `, made by ${by}` : ""}`;
      button.querySelector(".bi-dot").hidden = m.hidden;
      button.querySelector(".vs-tip").textContent = news ? `What's new: ${news}` : "What's new";
      button.setAttribute("aria-label", news ? `What's new: ${news}` : "What's new");
      return;
    }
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

  return {
    /** The newest view; null once there is none. An open drawer adds what came in since it was filled, and drops nothing. */
    take(v) {
      view = v;
      paint();
      if (read || !panel.isOpen) return;
      if (v ? !shown || !covers(shown.held, v.held) || leftOut(v).join() !== leftOut(shown).join() : !shown) refresh();
    },
    /** Open the drawer from elsewhere: `opener`, if given, gets the focus back. */
    open(opener = null) {
      panel.open();
      from = opener;
    },
    /** The cast changed: the mark's faces with it, and an open drawer's. */
    dress() {
      paint();
      if (!panel.isOpen) return;
      standHost();
      if (shown) refresh();
    },
    /** The date may have moved on: an open drawer names its days anew. */
    checkDay() {
      if (panel.isOpen && shown && new Date(now()).toDateString() !== shownDay) refresh();
    },
  };
}
