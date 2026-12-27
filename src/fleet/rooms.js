// Needs you and Agents as two experiences, in three layouts the
// settings pick: B "Two rooms" (default), D "Inbox and Floor" and E "Amber
// Door". One model drives every number (needs.js); every word from the
// Needs you file or a session goes in as text (queue.js build), and links
// open only through the app's checked command.
import { build } from "./queue.js";
import { dueLabel, dueNow, isTodaySection, needsModel } from "./needs.js";
import { NOTE_MS, OVERLAYS, createToast, press, say, setOff, syncChildren, usable } from "./dom.js";
import { startedNeeding } from "./model.js";
import { createEdge, createSidePanel } from "./sidepanel.js";
import { mark } from "./chipview.js";
import { keyFor, keyRow, keysTo, typingIn, wearKeys } from "./keys.js";

export const LAYOUTS = ["B", "D", "E"];
export const DEFAULT_LAYOUT = "B";
export const LAYOUT_NAMES = { B: "Two rooms", D: "Inbox and Floor", E: "Amber Door" };
/** A saved layout, else the default. */
export const parseLayout = (v) => (LAYOUTS.includes(v) ? v : DEFAULT_LAYOUT);

/** How long Undo stays after Done, and a jump toast after a block or finish. */
export const UNDO_MS = 6000;
export const JUMP_MS = 8000;

/** Blocked on you: a question waits. The pill, the tally, the room and the lanes all mean this; the lanes count the workers alone. */
export const isBlocked = (status) => status === "needs_you";
const LANES = {
  B: [
    ["blocked", "Blocked", isBlocked],
    ["error", "Errors", (s) => s === "error"],
    ["working", "Working", (s) => s === "working"],
    ["finished", "Finished", (s) => s === "done"],
    ["idle", "Idle", () => true],
  ],
  D: [
    ["working", "Working", (s) => s === "working"],
    ["blocked", "Needs you", isBlocked],
    ["error", "Errors", (s) => s === "error"],
    ["finished", "Finished", (s) => s === "done"],
    ["idle", "Idle", () => true],
  ],
};

/** The orchestrator's card first, the rest in their own order (#951): it never moves with the sort. */
export function pinFirst(cards) {
  const at = cards.findIndex((c) => c.orchestrator);
  return at < 1 ? cards : [cards[at], ...cards.slice(0, at), ...cards.slice(at + 1)];
}

/**
 * The wall's children for `layout`: the orchestrator's card first, above every
 * lane, then the other cards in status lanes, a `{lane, label, count}` head
 * before each lane that has cards, each lane in the cards' own order. E has
 * no heads.
 */
export function lanes(all, layout) {
  const defs = LANES[layout];
  const pinned = pinFirst(all);
  if (!defs) return pinned;
  const lead = pinned[0]?.orchestrator ? [pinned[0]] : [];
  const cards = pinned.slice(lead.length);
  const groups = defs.map(() => []);
  for (const c of cards) groups[defs.findIndex(([, , takes]) => takes(c.status))].push(c);
  const out = lead;
  defs.forEach(([lane, label], i) => {
    if (!groups[i].length) return;
    out.push({ lane, label, count: groups[i].length });
    for (const c of groups[i]) out.push(c);
  });
  return out;
}

/** The sessions that finished since `before` (statuses()); none on the first look. */
export function finished(before, sessions) {
  if (!before) return new Set();
  return new Set(
    sessions.filter((s) => s.status === "done" && !String(before.get(s.session_id)).startsWith("done")).map((s) => s.session_id),
  );
}

/** The block and finish events between two looks, by session id: blocks first. */
export function transitions(before, sessions) {
  return [
    ...[...startedNeeding(before, sessions)].map((id) => ({ id, kind: "blocked" })),
    ...[...finished(before, sessions)].map((id) => ({ id, kind: "finished" })),
  ];
}

/** E opens its panel on a new block, once, and never while the user types or a dialog is open. */
export const autoOpens = ({ layout, typing, modal }) => layout === "E" && !typing && !modal;

/**
 * Where the rooms stand: `base` is the view in the wall's place (agents or
 * day), `open` whether Needs you is. Needs you either `covers` that view (Two
 * rooms, Inbox and Floor, and every layout on a phone-width page) or is Amber
 * Door's drawer beside it. `go` is the state after a move `to` needs, agents,
 * day or back; `viewOf` the view that then shows.
 */
export function go({ base, open }, to, covers) {
  if (to === "needs") return { base, open: true };
  if (to === "back") return open ? { base, open: false } : { base: "agents", open };
  return { base: to === "day" ? "day" : "agents", open: open && !covers };
}
export const viewOf = ({ base, open }, covers) => (open && covers ? "needs" : base);

/**
 * Whether a key press is the page's to act on: no other handler took it, no
 * text field or overlay has it, and no Ctrl, Cmd or Alt rides on it. The one
 * gate for the rooms' keys and the view switch's Escape. `ctx`: `typing`,
 * `modal`, as keyAction's.
 */
export function pageKey(e, ctx) {
  return !(e.defaultPrevented || ctx.typing || ctx.modal || e.ctrlKey || e.metaKey || e.altKey);
}

/**
 * The room's action for a key press (keys.js has the list), or null to leave it alone. `ctx`:
 * `view` ("needs" while Needs you is open, else "agents" or "day"), `typing` (focus in a text field), `modal` (a
 * dialog, popover or menu is open), `control` (focus on a button, link or
 * summary, whose Enter and Space are its own) and `jump` (a jump toast is up, and Enter is its).
 */
export function keyAction(e, ctx) {
  if (!pageKey(e, ctx)) return null;
  return keyRow(e, "rooms", ctx.view, (r) => (r.held || !e.repeat) && !(r.free && ctx.control) && (r.key !== "Enter" || (r.act === "jump") === Boolean(ctx.jump)))?.act ?? null;
}

/**
 * Done and Undo for the room: `invoke` is the app's command call. One Done
 * at a time; Undo puts back the last one, once. Each answers with the file's
 * text as the app wrote it, so the room need not wait for the file watcher.
 */
export function createDone(invoke) {
  let token = null;
  let busy = false;
  return {
    get busy() {
      return busy;
    },
    get undoable() {
      return token !== null;
    },
    /** Mark `item` done; `seen` is the file's text as the room rendered it (the app writes only while it still is). */
    async done(item, seen) {
      if (busy) return { ok: false, why: null };
      busy = true;
      try {
        const r = await invoke("needs_done", { seen, block: item.block, line: item.line });
        token = r.undo;
        return { ok: true, text: r.text };
      } catch (err) {
        return { ok: false, why: String(err) };
      } finally {
        busy = false;
      }
    },
    async undo() {
      if (busy || token === null) return { ok: false, why: null };
      const t = token;
      token = null;
      busy = true;
      try {
        const text = await invoke("needs_undo", { undo: t });
        return { ok: true, text };
      } catch (err) {
        return { ok: false, why: String(err) };
      } finally {
        busy = false;
      }
    },
    /** A function that ends this Undo's window, and no later one's. */
    expiry() {
      const t = token;
      return () => {
        if (token === t) token = null;
      };
    },
  };
}

const el = (doc, tag, cls, text) => {
  const n = doc.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = text;
  return n;
};
const button = (doc, cls, text, label) => {
  const b = el(doc, "button", cls, text);
  b.type = "button";
  if (label) b.setAttribute("aria-label", label);
  return b;
};

/** A hover waits this long before naming a segment, so a pointer passing over shows nothing. */
export const TIP_HOVER_MS = 400;

/**
 * The view switch's tooltips, one state in one place (WCAG 1.4.13). A tip
 * shows while a mouse or pen rests on its segment (after TIP_HOVER_MS), or
 * from when focus lands on it while the last key pressed was Tab until that
 * focus leaves: focus that a click, or any other key before it, brought names
 * nothing, so a key after a click never pins one. Leaving, a pointer press or
 * blur hides it. Escape hides a shown tip and is spent on it when pageKey
 * lets it through, unless the tip names Escape as its button's key: then it
 * does that too (#1129). With no tip shown it stays the wall's back key.
 */
export function wireTips(segs, doc = document, onTip = () => {}) {
  let hovered = null; // the segment the pointer has rested on
  let focused = null; // the segment Tab brought focus to
  let shown = null;
  let tabbed = false; // the last input was Tab, so the next focus is the keyboard's
  let timer = 0;
  const paint = () => {
    shown = hovered ?? focused;
    for (const s of segs) s.classList.toggle("tip-on", s === shown);
    onTip();
  };
  doc.addEventListener(
    "pointerdown",
    () => {
      tabbed = false;
    },
    true,
  );
  doc.addEventListener("keydown", (e) => {
    tabbed = e.key === "Tab";
    if (e.key !== "Escape" || !shown) return;
    if (!pageKey(e, { typing: typingIn(doc.activeElement), modal: Boolean(doc.querySelector?.(OVERLAYS)) })) return;
    const named = shown.getAttribute("aria-keyshortcuts")?.split(" ").includes("Escape");
    clearTimeout(timer);
    hovered = null;
    focused = null;
    paint();
    if (!named) e.preventDefault(); // spent: the rooms' back key reads defaultPrevented
  });
  for (const seg of segs) {
    // A tap's pointerdown follows its pointerenter at once and clears the wait, so touch names nothing.
    seg.addEventListener("pointerenter", () => {
      timer = setTimeout(() => {
        hovered = seg;
        paint();
      }, TIP_HOVER_MS);
    });
    seg.addEventListener("pointerleave", () => {
      clearTimeout(timer);
      if (hovered === seg) hovered = null;
      paint();
    });
    seg.addEventListener("pointerdown", () => {
      clearTimeout(timer);
      hovered = null;
      focused = null;
      paint();
    });
    seg.addEventListener("focus", () => {
      focused = tabbed ? seg : null;
      paint();
    });
    seg.addEventListener("blur", () => {
      if (focused === seg) focused = null;
      paint();
    });
  }
}

/**
 * Wire the rooms. `nodes`: Needs you's toggle (`needsPill`), the view
 * switch's segments (`agentsPill`, `dayPill`), the bar's other icons with a name to show (`named`), the phone tabs,
 * the Needs you room, the empty dialog that is its drawer in Amber Door (`drawer`) with its `tab`, and the toast.
 * `cards()` is the wall's last painted cards; `makeFace(card)` a portrait
 * element for a blocked row; `focusCard(id)` shows a card on the wall;
 * `showAccount(id)` its row in Settings;
 * `invoke` the app's command call (null outside the app); `openLink(url)`
 * opens an https link; `canWrite` whether Done can write the file; `copy`
 * puts text on the clipboard; `onLayout(layout)` runs after each switch,
 * `onView(view)` after the view in the wall's place changes, which Amber
 * Door's drawer opening or shutting beside it does not;
 * `poolShows()` whether Today is on screen with its amber pool, which then
 * answers a new ask itself, unless the drawer lies over it; `escapeHeld()`
 * whether Today takes Escape for itself first (a card, a pinned stream).
 */
export function createRooms({
  doc = document,
  body = document.body,
  nodes,
  edge = createEdge(),
  cards = () => [],
  makeFace = () => null,
  focusCard = () => {},
  showAccount = () => {},
  invoke = null,
  openLink = () => Promise.reject(new Error("Opening links needs the app")),
  copy = (text) => navigator.clipboard.writeText(text),
  savedLayout = DEFAULT_LAYOUT,
  saveLayout = () => Promise.resolve(),
  onLayout = () => {},
  onView = () => {},
  poolShows = () => false,
  escapeHeld = () => false,
  countAll = null, // how many cards are under the tab, where it counts them all and not only the working ones
  now = () => new Date(),
}) {
  const { needsPill, agentsPill, dayPill = null, named = [], tabs, room, drawer, tab, toast } = nodes;
  const groupsBox = room.querySelector(".ny-groups");
  const sub = room.querySelector(".ny-sub");
  const problemLine = room.querySelector(".ny-problem");
  const nextLine = room.querySelector(".ny-next");
  const clear = room.querySelector(".ny-clear");
  const live = room.querySelector(".needs-live");
  const writer = invoke ? createDone(invoke) : null;

  let layout = parseLayout(savedLayout);
  let at = { base: "agents", open: false }; // go()'s state
  const tipped = []; // the header's buttons that show a tip
  let told = "agents"; // the view onView last heard of
  const phone = matchMedia("(max-width: 640px)"); // rooms.css: there the tabs pick, and each view is the page
  const covers = () => layout !== "E" || phone.matches;
  const inDrawer = () => !covers(); // Amber Door's: beside the view, or over it, never in its place
  const shown = () => viewOf(at, covers());
  let needs = { items: [], count: 0, next: null };
  let fileState = { text: null, problem: null, calm: false };
  let hidden = new Set(); // items whose Done is on its way to the file
  let focusKey = null;
  let expandedKey = null;
  let before = null; // statuses at the last look
  const toastCtl = typeof toast?.show === "function" ? toast : createToast(toast, doc);
  let activeUndoToast = null;

  const slot = el(doc, "div", "needs-slot"); // where the drawer holds the room
  const panel = createSidePanel({
    name: "needs", title: "Needs you", dialog: drawer, content: slot, button: needsPill, tab, edge,
    active: () => inDrawer(),
    wireButton: false,
    // Its Escape is the page's too: an open row has it first, and outside the drawer a message or a tip.
    escapes: (modal) => !(expandedKey && room.contains(doc.activeElement)) && (modal || panel.dialog.contains(doc.activeElement) || !(toastCtl.count() || tipOff())),
    onOpen: () => {
      at = go(at, "needs", covers());
      settle();
    },
    onShut: (forGood) => {
      // Shut for Settings, it stays open: another layout may show it in the wall's place on the way back.
      if (!forGood) return;
      at = { ...at, open: false };
      settle();
      edge.onResized();
    },
  });

  const blocked = () => cards().filter((c) => isBlocked(c.status));
  let logins = []; // the sign-ins that need you (signin.js loginsDue)
  const shownItems = () => needs.items.filter((i) => !hidden.has(i.key));
  const rows = () => [...room.querySelectorAll(".ny-row")];

  /** Every number on screen, from the one model: open asks, blocked sessions and logins to renew. */
  function count() {
    return shownItems().length + blocked().length + logins.length;
  }

  function paintPills() {
    const n = count();
    const agents = countAll ? countAll() : cards().filter((c) => c.status === "working").length;
    needsPill.querySelector(".rp-count").textContent = String(n);
    needsPill.classList.toggle("is-amber", n > 0);
    needsPill.setAttribute("aria-label", `Needs you, ${n === 0 ? "all clear" : n}`);
    tab.classList.toggle("is-amber", n > 0);
    // Needs you is a drawer in Amber Door (the side panel sets aria-expanded)
    // and an on/off room otherwise; never both states on one button.
    if (inDrawer()) needsPill.removeAttribute("aria-pressed");
    else needsPill.setAttribute("aria-pressed", String(at.open));
    // The view switch says what the wall shows, beside an open drawer too.
    const view = shown();
    agentsPill.setAttribute("aria-pressed", String(view === "agents"));
    dayPill?.setAttribute("aria-pressed", String(view === "day"));
    paintKeys();
    for (const t of tabs.querySelectorAll("[data-view]")) {
      t.setAttribute("aria-pressed", String(t.dataset.view === view));
      t.classList.toggle("is-amber", t.dataset.view === "needs" && n > 0);
      const badge = t.querySelector(".pt-count");
      if (badge) badge.textContent = t.dataset.view === "needs" ? String(n) : String(agents);
    }
  }

  /** Whether Esc has something else to do before it leaves Today: a drawer, a card, a pinned stream, a message, or the tip of another button. */
  const escTaken = () => (at.open && inDrawer()) || escapeHeld() || toastCtl.count() > 0 || Boolean(doc.activeElement?.closest?.("dialog[open]"))
    || tipOff(agentsPill);
  /** Whether the header shows the tip of a button other than `mine`: Escape hides that first. */
  function tipOff(mine = null) {
    return tipped.some((s) => s !== mine && s.classList.contains("tip-on"));
  }
  /** The keys the header's buttons name: those that do on this view, as it stands, what the button does (#1129). */
  function paintKeys() {
    const view = shown();
    const to = (goes) => keysTo(goes, view).filter((r) => r.key !== "Escape" || !escTaken());
    wearKeys(needsPill, to("needs"), "Needs you");
    wearKeys(agentsPill, to("agents"));
    if (dayPill) wearKeys(dayPill, to("day"));
  }
  /** What has Escape first came or went. */
  function paintEscape() {
    paintKeys();
    panel.markKeys();
  }
  /** Done and Answer name their key on the row the keys act on, and on no other. */
  function rowKeys(row, current) {
    const [done, answer] = [row.querySelector(".ny-done"), row.querySelector(".ny-answer")];
    const to = (goes) => (current ? keysTo(goes, "needs") : []);
    if (done) wearKeys(done, writer ? to("done") : [], writer ? "Remove this item from the Needs you file" : "Marking done writes the file in the app only");
    if (answer) wearKeys(answer, answer.dataset.why ? [] : to("open"), answer.dataset.why || "Open its terminal");
  }

  function paintBody() {
    body.dataset.layout = layout;
    body.dataset.view = shown();
    house();
    room.hidden = !at.open && !inDrawer(); // in the drawer, that shows and hides it
  }

  /** Put the room where it stands now: in its drawer, or on the page just before it. */
  function house() {
    if (panel.dialog.contains(room) === inDrawer()) return;
    if (inDrawer()) slot.append(room);
    else panel.dialog.before(room);
  }

  /** A row's due chip, or nothing. */
  function dueChip(item) {
    if (!item.due) return null;
    const d = dueLabel(item.due, now());
    const chip = el(doc, "span", `ny-due due-${d.tone}`, d.label);
    return chip;
  }

  function copyText(text, from) {
    Promise.resolve()
      .then(() => copy(text))
      .then(
        () => showToast("Copied the link."),
        () => showToast(`Could not copy. The link is ${text}`),
      );
    from?.focus?.();
  }

  function itemRow(row, item) {
    row.replaceChildren();
    row.className = "ny-row ny-item";
    row.tabIndex = -1;
    row.dataset.key = item.key;
    const chip = dueChip(item);
    const lead = el(doc, "div", "ny-lead");
    if (chip) lead.append(chip);
    const main = el(doc, "div", "ny-main");
    const title = el(doc, "h3", "ny-title");
    if (layout === "E") {
      const toggle = button(doc, "ny-title-toggle", item.title);
      toggle.setAttribute("aria-expanded", String(expandedKey === item.key));
      title.append(toggle);
    } else title.textContent = item.title;
    main.append(title);
    if (item.detail.length) {
      const p = el(doc, "p", "ny-detail");
      for (const n of build(item.detail, doc, { copy: (t) => copyText(t), linkButtons: false })) p.append(n);
      main.append(p);
    }
    if (item.more.length) {
      const more = el(doc, "div", "ny-more");
      for (const n of build(item.more, doc, { copy: (t) => copyText(t), linkButtons: false })) more.append(n);
      main.append(more);
    }
    const links = item.links.length ? el(doc, "div", "ny-links") : null;
    if (links) {
      for (const l of item.links) {
        // A link the app would not open (not https, or re-encoded from how the file writes it) copies instead.
        const b = button(doc, l.opens ? "ny-link" : "ny-link ny-link-copy", l.label, `${l.opens ? "Open" : "Copy"} ${l.label}`);
        b.title = l.opens ? l.url : `${l.url} (copies; it opens from the file only as written)`;
        b.dataset.url = l.url;
        links.append(b);
      }
      main.append(links);
    }
    const acts = el(doc, "div", "ny-acts");
    if (links) {
      // Amber Door keeps Copy beside the links, so Done's column stays one width as a row opens.
      const inLinks = layout === "E";
      const c = button(doc, inLinks ? "ny-link ny-link-copy ny-copy" : "ny-copy", "Copy link", `Copy link: ${item.title}`);
      c.dataset.url = item.links[0].url;
      c.title = item.links[0].url;
      (inLinks ? links : acts).append(c);
    }
    const done = button(doc, "ny-done", "Done", `Done: ${item.title}`);
    if (!writer) setOff(done, true);
    acts.append(done);
    row.append(lead, main, acts);
    row.setAttribute("aria-label", item.title);
  }

  function blockedRow(row, c) {
    row.replaceChildren();
    row.className = "ny-row ny-blocked";
    row.tabIndex = -1;
    row.dataset.key = `s:${c.id}`;
    row.dataset.id = c.id;
    const lead = el(doc, "div", "ny-lead");
    const face = makeFace(c);
    if (face) lead.append(face);
    const main = el(doc, "div", "ny-main");
    const who = el(doc, "h3", "ny-title");
    who.append(el(doc, "strong", null, c.name));
    if (c.task) who.append(el(doc, "span", "ny-task", ` · ${c.task}`));
    main.append(who, el(doc, "p", "ny-detail", c.ask ?? c.pill?.label ?? "Waiting on you"));
    const acts = el(doc, "div", "ny-acts");
    const answer = button(doc, "ny-answer", "Answer", `Answer ${c.name} in its terminal`);
    answer.dataset.why = c.jump?.why ?? "";
    setOff(answer, !invoke || !c.jump?.enabled);
    const show = button(doc, "ny-card", "Show card", `Show ${c.name}'s card`);
    const said = el(doc, "span", "ny-said");
    said.setAttribute("role", "status");
    acts.append(answer, show, said);
    row.append(lead, main, acts);
    row.setAttribute("aria-label", `${c.name}, blocked: ${c.ask ?? ""}`);
  }

  function loginRow(row, l) {
    row.replaceChildren();
    row.className = "ny-row ny-login";
    row.tabIndex = -1;
    row.dataset.key = l.key;
    const main = el(doc, "div", "ny-main");
    main.append(el(doc, "h3", "ny-title", l.name), el(doc, "p", "ny-detail", l.detail));
    const acts = el(doc, "div", "ny-acts");
    acts.append(button(doc, "ny-account", "Sign in again", `Sign in again: ${l.name}, in Settings`));
    const lead = el(doc, "div", "ny-lead");
    lead.append(mark(l));
    row.append(lead, main, acts);
    row.setAttribute("aria-label", `${l.name}. ${l.detail}`);
  }

  /** The groups: Blocked first, then logins, then the file's sections in order. */
  function groups() {
    const out = [];
    const b = blocked();
    if (b.length) out.push({ key: "blocked", title: "Blocked on you", rows: b.map((c) => ({ kind: "blocked", key: `s:${c.id}`, c })) });
    if (logins.length) out.push({ key: "logins", title: "Sign in again", rows: logins.map((l) => ({ kind: "login", key: l.key, l })) });
    for (const item of shownItems()) {
      const title = item.section ?? "Asks";
      let g = out.find((x) => x.key === `sec:${title}`);
      if (!g) out.push((g = { key: `sec:${title}`, title, rows: [] }));
      g.rows.push({ kind: "item", key: item.key, item });
    }
    return out;
  }

  function paintRoom() {
    const day = now().toDateString();
    const gs = groups();
    const order = gs.flatMap((g) => g.rows);
    if (!order.some((r) => r.key === focusKey)) focusKey = order[0]?.key ?? null;
    if (!order.some((r) => r.kind === "item" && r.key === expandedKey)) expandedKey = null;
    const n = order.length;
    sub.textContent = n === 0 ? "" : `${n} open${blocked().length ? `, ${blocked().length} blocked` : ""}`;
    panel.line.textContent = sub.textContent || "All clear";
    problemLine.hidden = !fileState.problem;
    problemLine.classList.toggle("is-calm", fileState.calm);
    problemLine.textContent = fileState.problem ?? "";
    clear.hidden = n > 0;
    const today = now();
    const nowItems = shownItems().filter((i) => dueNow(i, today) || isTodaySection(i.section));
    const next = needs.next && !hidden.has(needs.next.key) ? needs.next : null;
    const showNext = next && !blocked().length && !logins.length && !nowItems.length;
    nextLine.hidden = !showNext;
    nextLine.replaceChildren();
    if (showNext) {
      nextLine.append(el(doc, "span", "ny-next-lead", n ? "Nothing due today. Next: " : "Next: "));
      nextLine.append(el(doc, "strong", null, next.title));
      nextLine.append(` · ${dueLabel(next.due, today).label}`);
    }
    syncChildren(
      groupsBox,
      gs,
      (g) => g.key,
      () => {
        const sec = el(doc, "section", "ny-group");
        const h = el(doc, "h2", "ny-group-head");
        h.append(el(doc, "span", "ny-group-title"), el(doc, "span", "ny-group-count"));
        sec.append(h, el(doc, "ul", "ny-list"));
        return sec;
      },
      (sec, g) => {
        sec.classList.toggle("is-blocked", g.key === "blocked");
        sec.querySelector(".ny-group-title").textContent = g.title;
        sec.querySelector(".ny-group-count").textContent = String(g.rows.length);
        syncChildren(
          sec.querySelector(".ny-list"),
          g.rows,
          (r) => r.key,
          () => doc.createElement("li"),
          (row, r) => {
            // Rebuilt only when what it shows changed: an open detail or focus survives a repaint.
            // An item's due chip reads from today, so a new day rebuilds it.
            const sig = r.kind === "blocked" ? JSON.stringify([r.c.name, r.c.task, r.c.ask, r.c.jump, Boolean(invoke)]) : r.kind === "login" ? JSON.stringify(r.l) : `${r.key}\u0000${day}\u0000${layout}`;
            if (row.dataset.sig !== sig) {
              if (r.kind === "blocked") blockedRow(row, r.c);
              else if (r.kind === "login") loginRow(row, r.l);
              else itemRow(row, r.item);
              row.dataset.sig = sig;
            }
            row.classList.toggle("is-focused", layout === "E" ? r.key === expandedKey : r.key === focusKey);
            row.setAttribute("aria-current", String(r.key === focusKey));
            rowKeys(row, r.key === focusKey);
            const toggle = row.querySelector(".ny-title-toggle");
            if (toggle) toggle.setAttribute("aria-expanded", String(r.key === expandedKey));
          },
        );
      },
    );
  }

  function paint() {
    paintPills();
    paintBody();
    if (at.open) paintRoom();
  }

  // Every change of state, layout or width ends here, the side panel's own
  // open and shut too, so the caller always hears of a new view in the wall's
  // place (Today's loop stops on leaving, and never for a drawer beside it).
  function settle() {
    paint();
    if (shown() === told) return;
    told = shown();
    onView(told);
    paintKeys(); // Today, shown again, still holds the stream pinned before
  }
  // At phone width Needs you is a page in every layout, and the drawer again past it.
  phone.addEventListener("change", () => setLayout(layout));
  /** Whether `node` is in Needs you, its drawer's header and edge included. */
  const inside = (node) => room.contains(node) || panel.dialog.contains(node);

  /** Move `to` needs, agents, day or back. A view picked behind a full-screen drawer would change unseen, so the drawer docks (`dock`). */
  function setView(to, { focus = true, focusTo = null, dock = true } = {}) {
    const inRoom = inside(doc.activeElement);
    const was = at.open;
    at = go(at, to, covers());
    settle();
    if (was && !at.open && !inDrawer()) panel.forget();
    if (inDrawer()) {
      if (to === "needs") panel.open(false);
      else if (!at.open) panel.close(focusTo ?? needsPill);
      else if (dock) panel.dock();
    } else if (!at.open && inRoom) (focusTo || needsPill).focus({ preventScroll: true }); // the room hid its focus
    if (to === "needs" && focus && !focusRow(focusKey)) (inDrawer() ? panel.title : room).focus({ preventScroll: true });
  }
  const toggleNeeds = () => setView(at.open ? "back" : "needs", { focusTo: needsPill });

  function focusRow(key) {
    const row = rows().find((r) => r.dataset.key === key);
    if (!row) return null;
    focusKey = key;
    for (const r of rows()) {
      r.classList.toggle("is-focused", layout === "E" ? r.dataset.key === expandedKey : r === row);
      r.setAttribute("aria-current", String(r === row));
      rowKeys(r, r === row);
      const toggle = r.querySelector(".ny-title-toggle");
      if (toggle) toggle.setAttribute("aria-expanded", String(r.dataset.key === expandedKey));
    }
    row.focus({ preventScroll: true });
    row.scrollIntoView({ block: "nearest" });
    panel.markKeys(); // an open row has Escape before the drawer
    return row;
  }

  function step(by) {
    const all = rows();
    const at = all.findIndex((r) => r.dataset.key === focusKey);
    const to = all[Math.max(0, Math.min(all.length - 1, (at < 0 ? 0 : at) + by))];
    if (to) {
      if (layout === "E") expandedKey = to.classList.contains("ny-item") ? to.dataset.key : null;
      focusRow(to.dataset.key);
    }
  }

  function toggleDetails(key) {
    const item = shownItems().find((i) => i.key === key);
    if (!item) return;
    focusKey = key;
    expandedKey = expandedKey === key ? null : key;
    paintRoom();
    rows().find((r) => r.dataset.key === key)?.focus({ preventScroll: true });
    panel.markKeys();
    if (live) live.textContent = `${item.title} ${expandedKey === key ? "expanded" : "collapsed"}`;
  }

  const focusedItem = () => shownItems().find((i) => i.key === focusKey) ?? null;
  const focusedCard = () => blocked().find((c) => `s:${c.id}` === focusKey) ?? null;

  function answer(c, from) {
    const row = rows().find((r) => r.dataset.key === `s:${c.id}`);
    const b = from ?? row?.querySelector(".ny-answer");
    if (!b || !invoke) return;
    press(b, row?.querySelector(".ny-said"), () => invoke("jump_to_terminal", { id: c.id, name: c.session ?? "" }));
  }

  function openUrl(url) {
    Promise.resolve()
      .then(() => openLink(url))
      .catch((err) => showToast(`Not opened: ${err?.message ?? err}`));
  }

  function open(item) {
    const link = item?.links.find((l) => l.opens);
    if (link) openUrl(link.url);
    else showToast(item?.links.length ? `This link opens from the file only; ${keyFor("copy")} copies it.` : "This item has no link to open.");
  }

  /** The model of `text`; a file the room cannot read is a problem line, never a frozen room. */
  function modelOf(text) {
    try {
      return { model: needsModel(text ?? "", now()), problem: null };
    } catch (err) {
      return { model: { items: [], count: 0, next: null }, problem: `The Needs you file could not be shown: ${err?.message ?? err}` };
    }
  }

  /** The file as the app just wrote it: the room shows it now, not when the watcher next reads. */
  function written(text) {
    if (typeof text !== "string") return;
    const { model, problem } = modelOf(text);
    fileState = { ...fileState, text, problem, calm: problem ? false : fileState.calm };
    needs = model;
  }

  async function markDone(item) {
    if (!item) return;
    if (!writer) {
      showToast("Marking done writes the Needs you file in the app only.");
      return;
    }
    if (writer.busy) return;
    const order = rows().map((r) => r.dataset.key);
    const nextKey = order[order.indexOf(item.key) + 1] ?? order[order.indexOf(item.key) - 1] ?? null;
    hidden.add(item.key);
    focusKey = nextKey;
    paint();
    if (at.open && nextKey) focusRow(nextKey);
    const r = await writer.done(item, fileState.text ?? "");
    hidden.delete(item.key);
    if (r.ok) written(r.text);
    paint();
    if (!r.ok) {
      if (r.why) showToast(`Not done: ${r.why}`);
      return;
    }
    showToast(`Done: ${item.title}`, { action: "Undo", onAction: undo, ms: UNDO_MS, onExpire: writer.expiry() });
  }

  async function undo() {
    if (!writer?.undoable) return;
    hideToast();
    const r = await writer.undo();
    if (r.ok) {
      written(r.text);
      paint();
      showToast("Put back.");
    } else if (r.why) showToast(`Not undone: ${r.why}`);
  }

  const hideToast = () => {
    toastCtl.dismiss(activeUndoToast, { immediate: true, runExpire: false });
    activeUndoToast = null;
  };
  const showToast = (text, opts = {}) => {
    // One Undo at a time: the writer keeps only the newest Done's, so an older Undo toast goes.
    if (opts.onExpire && activeUndoToast) toastCtl.dismiss(activeUndoToast, { immediate: true, runExpire: true });
    const item = toastCtl.show(text, opts);
    if (opts.onExpire) activeUndoToast = item;
    return item;
  };

  function jumpTo(id) {
    toastCtl.clear();
    focusCard(id);
  }

  /** The agents in the wall's place; Amber Door's drawer stays, and `edge` shuts it if it lies over them. */
  const showWall = () => setView("agents", { focus: false, dock: false });
  /** Amber Door's Needs you lies over the wall or the streams: dimming them, or hiding them whole. */
  const over = () => layout === "E" && at.open && panel.dialog.dataset.mode !== "docked";

  room.addEventListener("click", (e) => {
    const t = e.target;
    const row = t.closest(".ny-row");
    const key = row?.dataset.key;
    const item = shownItems().find((i) => i.key === key) ?? null;
    const c = blocked().find((x) => `s:${x.id}` === key) ?? null;
    if (t.closest(".ny-title-toggle") && item && layout === "E") toggleDetails(key);
    else if (t.closest(".ny-done")) {
      if (t.closest(".ny-done").getAttribute("aria-disabled") === "true") showToast("Marking done writes the Needs you file in the app only.");
      else markDone(item);
    } else if (t.closest(".ny-link-copy")) copyText(t.closest(".ny-link-copy").dataset.url, t.closest(".ny-link-copy"));
    else if (t.closest(".ny-link")) openUrl(t.closest(".ny-link").dataset.url);
    else if (t.closest(".ny-copy")) copyText(t.closest(".ny-copy").dataset.url, t.closest(".ny-copy"));
    else if (t.closest(".ny-answer") && c) answer(c, t.closest(".ny-answer"));
    else if (t.closest(".ny-card") && c) jumpTo(c.id);
    else if (t.closest(".ny-account")) showAccount(logins.find((l) => l.key === key)?.account);
    else if (row?.classList.contains("ny-row") && !t.closest("button, a")) {
      focusKey = key;
      if (layout === "E") expandedKey = item ? key : null;
      focusRow(key);
    }
  });

  room.addEventListener(
    "keydown",
    (e) => {
      if (e.key !== "Escape" || layout !== "E" || !at.open || modalOpen() || !expandedKey) return;
      e.preventDefault();
      e.stopPropagation();
      const key = expandedKey;
      expandedKey = null;
      focusRow(key);
      const item = shownItems().find((i) => i.key === key);
      if (live && item) live.textContent = `${item.title} collapsed`;
    },
    true,
  );

  // A swipe right on a phone marks an ask done: mostly sideways, never a scroll.
  let touch = null;
  room.addEventListener(
    "touchstart",
    (e) => {
      const row = e.target.closest(".ny-item");
      touch = row && e.touches.length === 1 ? { row, x: e.touches[0].clientX, y: e.touches[0].clientY, off: false } : null;
    },
    { passive: true },
  );
  room.addEventListener(
    "touchmove",
    (e) => {
      if (!touch) return;
      const dx = e.touches[0].clientX - touch.x;
      const dy = e.touches[0].clientY - touch.y;
      if (Math.abs(dy) > 24 || Math.abs(dy) > Math.abs(dx) / 2) touch.off = true;
    },
    { passive: true },
  );
  room.addEventListener("touchcancel", () => {
    touch = null;
  });
  room.addEventListener("touchend", (e) => {
    const t = touch;
    touch = null;
    if (!t || t.off) return;
    const dx = e.changedTouches[0].clientX - t.x;
    const dy = e.changedTouches[0].clientY - t.y;
    if (swipeDone(dx, dy)) markDone(shownItems().find((i) => i.key === t.row.dataset.key));
  });

  needsPill.addEventListener("click", toggleNeeds);
  agentsPill.addEventListener("click", () => setView("agents", { focusTo: inside(doc.activeElement) ? agentsPill : false }));
  dayPill?.addEventListener("click", () => setView("day", { focusTo: dayPill }));
  if (agentsPill.closest?.(".view-switch")) {
    tipped.push(...[agentsPill, dayPill, ...named].filter(Boolean));
    wireTips(tipped, doc, paintEscape);
  }
  // A message has Escape first, and so has a drawer the focus is in.
  toastCtl.watch?.(paintEscape);
  doc.addEventListener("focusin", paintKeys);
  doc.addEventListener("focusout", () => queueMicrotask(paintKeys));
  for (const t of tabs.querySelectorAll("[data-view]")) t.addEventListener("click", () => setView(t.dataset.view));

  function setLayout(next) {
    const was = layout;
    const held = inside(doc.activeElement) ? doc.activeElement : null;
    layout = parseLayout(next);
    // A page as the window widens, under a drawer opened over it since: that one stays, and Needs you is shut.
    if (inDrawer() && at.open && edge.othersOpen(panel)) {
      at = { ...at, open: false };
      panel.forget();
    }
    settle(); // the room moves into its drawer before that opens, and out of it before that shuts
    if (inDrawer() && at.open) panel.open(false);
    else panel.sync();
    // Moved, the room lost the focus, and only now is it live again. The drawer's title and buttons have no place on the page.
    held?.focus({ preventScroll: true });
    if (held && at.open && !(doc.activeElement === held && usable(held))) (inDrawer() ? panel.title : room).focus({ preventScroll: true });
    if (layout !== was) onLayout(layout);
  }

  /** Show `next` and save it, for the settings page; rejects when it could not be saved. */
  async function pickLayout(next) {
    setLayout(next);
    await saveLayout(layout);
  }

  /** An overlay other than Needs you's own drawer, whose keys work over the page as beside it. */
  const modalOpen = () => [...doc.querySelectorAll(OVERLAYS)].some((o) => o !== panel.dialog);
  const onControl = (a) => Boolean(a && a !== room && a.closest?.("button, a, summary, [role='menuitem'], [role='button']"));

  doc.addEventListener("keydown", (e) => {
    const a = doc.activeElement;
    // A message's Show card has Enter first, as in the other layouts.
    if (layout === "E" && at.open && !modalOpen() && !(e.key === "Enter" && toastCtl.jumpId())) {
      if (a?.classList?.contains("ny-row") && !e.altKey && keyRow(e, "row", "needs")) {
        e.preventDefault();
        if (!e.repeat && a.classList.contains("ny-item")) toggleDetails(a.dataset.key);
        return;
      }
    }
    const act = keyAction(e, { view: at.open ? "needs" : at.base, typing: typingIn(a), modal: modalOpen(), control: onControl(a), jump: Boolean(toastCtl.jumpId()) });
    if (!act) return;
    e.preventDefault();
    if (act === "needs") toggleNeeds();
    else if (act === "agents") setView("agents", { focusTo: inside(a) ? agentsPill : false });
    else if (act === "back") setView("back", { focusTo: needsPill });
    else if (act === "day") setView(shown() === "day" ? "agents" : "day", { focusTo: false });
    else if (act === "jump") jumpTo(toastCtl.jumpId());
    else if (act === "down") step(1);
    else if (act === "up") step(-1);
    else if (act === "undo") undo();
    else if (act === "open" && e.key === "Enter" && layout === "E") toggleDetails(focusKey); // as on the row itself
    else if (act === "open") {
      const c = focusedCard();
      const login = logins.find((l) => l.key === focusKey);
      if (c) answer(c);
      else if (login) showAccount(login.account);
      else open(focusedItem());
    } else if (act === "done") markDone(focusedItem());
    else if (act === "copy") {
      const item = focusedItem();
      if (item?.links[0]) copyText(item.links[0].url);
      else if (item) showToast("This item has no link to copy.");
    }
  });

  paint();

  return {
    /** A new read of the Needs you file: `{path, text, problem, missing}`; `calm` shows the problem as a note. */
    updateNeeds(view_) {
      const { model, problem } = modelOf(view_.text);
      fileState = { text: view_.text ?? null, problem: problem ?? (view_.missing ? null : view_.problem ?? null), calm: problem ? false : view_.calm === true };
      needs = model;
      // A Done on its way stays hidden only while the file still holds the item.
      hidden = new Set([...hidden].filter((k) => needs.items.some((i) => i.key === k)));
      paint();
    },
    /** The logins that need you now. */
    updateLogins(list) {
      if (JSON.stringify(list) === JSON.stringify(logins)) return;
      logins = list;
      paint();
    },
    /** A new snapshot: its sessions, after the wall painted their cards. */
    updateSessions(sessions, { snapshot = true, typing = typingIn(doc.activeElement), modal = modalOpen() } = {}) {
      paint();
      // Only a snapshot moves the baseline: a tick or the paint before the first snapshot is no event.
      if (!snapshot) return;
      const events = transitions(before, sessions);
      before = new Map(sessions.map((s) => [s.session_id, s.status]));
      const first = events[0];
      if (!first) return;
      const c = cards().find((x) => x.id === first.id);
      // Today's own pool rises with Answer in it, so no room takes its place while it can be seen and pressed.
      if (first.kind === "blocked" && !modal && poolShows() && !over()) return;
      const name = c?.name ?? "A session";
      if (first.kind === "blocked" && autoOpens({ layout, typing: typing || edge.resizing, modal })) { // a drawer's edge in hand is as busy as typing
        setView("needs", { focus: false });
        focusRow(`s:${first.id}`);
        return;
      }
      if (at.open || layout === "E")
        showToast(first.kind === "blocked" ? `${name} needs you.` : `${name} finished.`, {
          action: "Show card",
          onAction: () => jumpTo(first.id),
          jump: first.id,
          ms: JUMP_MS,
        });
    },
    setLayout,
    pickLayout,
    setView,
    showWall,
    /** Open Needs you on session `id`'s blocked row. */
    showBlocked(id) {
      setView("needs", { focus: false });
      if (!focusRow(`s:${id}`)) room.focus({ preventScroll: true });
    },
    get layout() {
      return layout;
    },
    /** The view in the wall's place: agents, day, or needs where Needs you covers them. */
    get view() {
      return shown();
    },
    /** The view Needs you is over or beside: agents or day, whichever was picked last. */
    get base() {
      return at.base;
    },
    /** Whether key press `e` is the open drawer's and not the streams' beside it: any in the drawer or while it hides them, and Escape anywhere. */
    takesKey: (e) => at.open && (inside(e.target) || e.key === "Escape" || panel.view === "full"),
    /** What took Escape in Today changed: the header's keys again. */
    paintKeys,
    /** What the "?" sheet asks: the view the keys act on, and the one beside its drawer, whose keys come first while the focus is outside that. */
    keysAt: () => ({ view: at.open ? "needs" : at.base, beside: at.open && inDrawer() && panel.view !== "full" && !inside(doc.activeElement) ? at.base : null, layout }),
    /** The header's count, as the pills show it. */
    count,
  };
}

/** A touch that moved `dx`, `dy` is a Done swipe: rightward, far enough, and mostly sideways. */
export const swipeDone = (dx, dy) => dx > 80 && Math.abs(dy) <= 24 && Math.abs(dy) <= dx / 2;
