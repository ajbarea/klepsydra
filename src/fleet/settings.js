// The settings page: rows from settings/registry.js, applied at once, found
// by search, beside a live preview (stage.js) that answers each change. A row
// shows what its command returned, never what was asked for, so a held or
// refused change reads as it is.

import { createLog } from "../log.js";
import { accountRow, filterRows, ROWS, SECTIONS } from "../settings/registry.js";
import { due, explained, movedBy, reached, resetEntries, resettable, settled, standing, told, undoReset } from "../settings/reset.js";
import { mark as accountMark } from "./chipview.js";
import { createSignin, signedInAs } from "./signin.js";
import { PAST } from "./meterhand.js";
import { dialTrack, hueOf, leastContrast, likeName, nearCall, paletteOf, swatch, tokensOf, twin } from "./palette.js";
import { createStage } from "./stage.js";

const log = createLog("fleet/settings");
const FOUND_MS = 1600; // how long a row the page was opened for stays marked (settings.css .found)

/** A row's view, from what its command returned (registry.js `view`). */
export function viewOf(row, raw) {
  return row.view ? row.view(raw) : { value: raw };
}

/**
 * What `row` shows now: its binding's view (state the wall holds), or its
 * read's answer through `view`. Rejects when the row cannot be read.
 */
export async function readRow(row, invoke, bindings = {}) {
  if (row.bind) {
    const b = bindings[row.bind];
    if (!b) throw new Error(`no ${row.bind} control to bind`);
    return b.view();
  }
  return viewOf(row, await row.read(invoke));
}

/**
 * Apply `value` to `row` the one way it is applied: a bound row through the
 * wall's own function; any other through its command. Resolves with what the
 * row shows afterwards, from the command's answer or the shared state the
 * function left.
 */
export async function apply(row, invoke, value, bindings = {}) {
  return (await applied(row, invoke, value, bindings)).view;
}

/** `apply`, with the command's raw answer, which rows sharing it (registry `shares`) show too. */
async function applied(row, invoke, value, bindings) {
  if (row.bind) {
    await bindings[row.bind].write(value);
    return { view: bindings[row.bind].view() };
  }
  const raw = await row.write(invoke, value);
  return { view: viewOf(row, raw), raw };
}

/**
 * Whether what a row read may still be shown: `turn` moves on with each read
 * and each write of the row, so a slow read that began before a click never
 * undoes it.
 */
export function createTurns() {
  let turn = 0;
  let writing = 0;
  return {
    /** A read begins; the function says, once it lands, whether it still counts. */
    read() {
      const mine = ++turn;
      return () => mine === turn && writing === 0;
    },
    /** A write begins; call the function when it has landed. */
    write() {
      turn++;
      writing++;
      return () => {
        turn++;
        writing--;
      };
    },
  };
}

/** The words of a refusal: a Tauri command rejects with a string. */
const why = (err) => (typeof err === "string" ? err : (err?.message ?? String(err)));

/** The words for `value` on `row`, as its control offers it. */
export function valueWords(row, value, options = row.control.options ?? []) {
  const o = [...options, ...(row.control.lights ?? [])].find((x) => x.value === value);
  if (o) return o.words ?? o.label;
  if (row.control.dial && hueOf(value) !== null) return `Your own (${paletteOf(value).light ? "light, " : ""}${likeName(hueOf(value))})`;
  if (row.control.words) return row.control.words(value);
  if (typeof value === "boolean") return value ? "on" : "off";
  return row.control.type === "range" ? `${value}%` : String(value);
}

const make = (tag, props = {}, ...children) => {
  const el = Object.assign(document.createElement(tag), props);
  el.append(...children);
  return el;
};

const LAYOUT_ART = {
  B: '<rect x="1" y="1" width="62" height="38" rx="4"/><path class="floor" d="M7 12h22v9H7zM35 12h22v9H35zM7 25h22v9H7zM35 25h22v9H35z"/><path class="door" d="M7 5h14v3H7z"/>',
  D: '<rect x="1" y="1" width="62" height="38" rx="4"/><path class="door" d="M5 5h20v30H5z"/><path class="floor" d="M30 7h28v12H30zM30 22h28v12H30z"/>',
  E: '<rect x="1" y="1" width="62" height="38" rx="4"/><path class="floor" d="M7 7h20v12H7zM7 22h20v12H7zM31 7h10v12H31zM31 22h10v12H31z"/><path class="door" d="M43 1h16a4 4 0 0 1 4 4v30a4 4 0 0 1-4 4H43z"/>',
};

// Pressed alone, these move nothing on the page.
const NOT_IN_USE = /^(Shift|Control|Alt|AltGraph|Meta|CapsLock|NumLock|ScrollLock|PrintScreen|AudioVolume\w+|Media\w+)$/;

/**
 * Keep `data-keys` on `root` while keys are the last input used, not the pointer.
 * Called as the wall loads: the click or key that first opens this page comes before it is built.
 */
export function watchKeys(root = document.documentElement) {
  root.toggleAttribute("data-keys", true);
  document.addEventListener("keydown", (e) => {
    if (!e.ctrlKey && !e.altKey && !e.metaKey && !NOT_IN_USE.test(e.key)) root.toggleAttribute("data-keys", true);
  }, true);
  document.addEventListener("pointerdown", () => root.toggleAttribute("data-keys", false), true);
}

/**
 * Mount the page into `container`. `bindings` holds the wall's state by
 * registry `bind` name, each { view(), write(value), flush?(), latest?, press?(button) } (flush
 * saves a choice still waiting, and resolves false when the last save was refused)
 * (`latest`: write() lets its last call win, so each choice goes to it at once
 * instead of waiting for the one before), or for a slider { view(), idle?(),
 * wire({ input, value, note, shown }) }, which returns the function that
 * picks a value (`idle`: resolves once no change of its is on its way); the
 * meter's place has two sliders and a drawing (meterhand.js). `accounts` { list(), write(id, on) } gives Accounts its rows,
 * one per account: { id, name, harness, mark, shown, value, bars, meter, signin }
 * (signin.js withSignins). Its sign-in part needs `act(id, account)`, `check()`
 * (the page opened) and `using(account)`, the sessions a sign-out would stop.
 * Outside the app (`inApp` false) a row the app reads is
 * hidden; in it, only an `optional` row is. `preview` is stage.js createStage's `cast`
 * and `loop`. Returns { refresh, sync(rowId), syncAccounts(), left(), dress(),
 * reveal(rowId), goTo(sectionId), destroy }: refresh reads every row (on each open, and when the window
 * comes back to the front), sync re-reads one bound row after its state
 * changed on the wall.
 */
export function mountSettings({ container, invoke, inApp = true, bindings: given = {}, accounts = null, preview = null, onBack }) {
  const bindings = { ...given }; // an account's row adds its own
  const all = [...ROWS]; // the page's rows, the accounts' among them
  const rows = new Map(); // row id -> { row, el, label, note, reset, ctrl, turns, shown, show(view), pick(value) }
  const labels = new Map(); // row id -> the label shown now
  const unavailable = new Set(); // rows whose read failed: hidden
  const sections = new Map();
  const bulk = []; // the resets of many settings (bulkReset): each section's, then the page's

  container.innerHTML = `
    <div class="set-page">
      <header class="settings-top">
        <button type="button" class="back-btn" id="settings-back" aria-label="Back to the wall" title="Back to the wall (Esc)">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg>
        </button>
        <h1 id="settings-title">Settings</h1>
        <div class="settings-search" role="search">
          <svg class="search-icon" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.35-4.35"/></svg>
          <input type="search" class="search-input" id="settings-search-input" placeholder="Search settings" aria-label="Search settings" aria-keyshortcuts="/" autocomplete="off" spellcheck="false" />
          <kbd class="search-kbd" aria-hidden="true">/</kbd>
          <button type="button" class="search-clear" id="settings-search-clear" aria-label="Clear search" hidden>&times;</button>
        </div>
      </header>
      <nav class="settings-nav" aria-label="Settings sections">
        ${SECTIONS.map((s) => `<a href="#sec-${s.id}" class="nav-item" data-section="${s.id}">${s.title}</a>`).join("")}
      </nav>
      <div class="set-cols">
        <div class="settings-sections">
          ${SECTIONS.map(
            (s) => `<section id="sec-${s.id}" class="settings-section" aria-labelledby="heading-${s.id}">
              <div class="settings-head"><h2 id="heading-${s.id}">${s.title}</h2></div>
              <p class="settings-why">${s.why}</p>
              <div class="settings-rows" data-section="${s.id}"></div>
            </section>`,
          ).join("")}
          <div class="settings-foot"></div>
          <p class="settings-empty" id="settings-no-results" role="status" hidden>No setting matches &ldquo;<span class="search-term"></span>&rdquo;. Browse a section instead:</p>
          <div class="settings-browse" hidden>${SECTIONS.map((s) => `<button type="button" data-section="${s.id}">${s.title}</button>`).join("")}</div>
        </div>
        <div class="set-stage"></div>
      </div>
    </div>
    <dialog class="end-dialog reset-dialog" role="alertdialog" aria-labelledby="reset-title" aria-describedby="reset-text">
      <div class="end-body">
        <h2 id="reset-title">Reset all settings?</h2>
        <div id="reset-text">
          <ul class="reset-list"></ul>
          <div class="reset-works"><h3>These change how the app works</h3><ul class="reset-list"></ul></div>
          <p>Your Fleet queue and Needs you files stay as chosen. The wall stays where it is, and nothing restarts.</p>
        </div>
        <div class="end-buttons">
          <button type="button" class="reset-cancel">Cancel</button>
          <button type="button" class="end-confirm"></button>
        </div>
      </div>
    </dialog>
    <dialog class="end-dialog signout-dialog" role="alertdialog" aria-labelledby="signout-title" aria-describedby="signout-text">
      <div class="end-body">
        <h2 id="signout-title"></h2>
        <div id="signout-text"><p class="signout-what"></p><ul class="reset-list signout-list"></ul><p>Signing in again takes your browser.</p></div>
        <div class="end-buttons">
          <button type="button" class="reset-cancel">Cancel</button>
          <button type="button" class="end-confirm">Sign out</button>
        </div>
      </div>
    </dialog>
  `;
  const $ = (s) => container.querySelector(s);
  const stage = preview ? createStage({ root: $(".set-stage"), ...preview }) : null;
  if (!stage) $(".set-stage").remove();
  for (const s of SECTIONS) sections.set(s.id, $(`#sec-${s.id}`));
  const nav = new Map(SECTIONS.map((s) => [s.id, $(`.nav-item[data-section="${s.id}"]`)]));
  // The section links scroll the page, not the URL: #settings stays the page's hash.
  $(".settings-nav").addEventListener("click", (e) => {
    const a = e.target.closest(".nav-item");
    if (!a) return;
    e.preventDefault();
    goTo(a.dataset.section);
  });
  /** Bring section `id` to the top, its tab marked. */
  function goTo(id) {
    // Its rows may still be on their way (Accounts, on a wall just made): gone to once they are here.
    awaited = sections.get(id).hidden ? id : null;
    if (awaited) return;
    sections.get(id).scrollIntoView({ block: "start" });
    clicked = { id, y: scrollY };
    markReading();
  }
  // The tab marked is the section at one line across the page, just under where a
  // tab's scroll puts a section's top: the last whose top has passed it, or the
  // first of all. At the page's end it is the last one, which a tall window never
  // brings to the line; so a tab just clicked stays marked until the page moves.
  // Worked out whole each time, so there is always one and only one.
  const READ_AT = 90;
  let awaited = null; // the section to go to once it has rows
  let clicked = null; // { id, y }: the section gone to last, and where that put the page
  function markReading() {
    if (container.hidden) return;
    const on = [...container.querySelectorAll(".settings-section")].filter((s) => !s.hidden);
    const at = (on[0] ? Number.parseFloat(getComputedStyle(on[0]).scrollMarginTop) || 0 : 0) + READ_AT;
    const end = scrollY > 0 && scrollY + innerHeight >= document.documentElement.scrollHeight - 2;
    if (clicked && Math.abs(scrollY - clicked.y) >= 2) clicked = null;
    const pick = clicked && on.find((s) => s.id === `sec-${clicked.id}`);
    const here = pick ?? (end ? on.at(-1) : (on.findLast((s) => s.getBoundingClientRect().top <= at) ?? on[0]));
    for (const [id, a] of nav) {
      if (here?.id === `sec-${id}`) a.setAttribute("aria-current", "true");
      else a.removeAttribute("aria-current");
    }
  }
  let marking = 0;
  const onMove = () => {
    marking ||= requestAnimationFrame(() => {
      marking = 0;
      markReading();
    });
  };
  window.addEventListener("scroll", onMove, { passive: true });
  window.addEventListener("resize", onMove);
  // Someone who has moved on is not brought back by rows that come late.
  const MOVED_ON = ["wheel", "touchmove", "pointerdown", "keydown"];
  const onMovedOn = () => (awaited = null);
  for (const type of MOVED_ON) window.addEventListener(type, onMovedOn, { passive: true });

  function addRow(row) {
    const el = make("div", { className: `settings-row type-${row.control.type}`, id: `row-${row.id}` });
    el.dataset.rowId = row.id;
    const label = make("span", { className: "settings-row-label", id: `label-${row.id}`, textContent: row.label });
    const mark = make("span", { className: "row-changed", hidden: true });
    mark.innerHTML = '<span class="visually-hidden">Changed from the default</span>';
    const reset = make("button", { type: "button", className: "row-reset", hidden: true, textContent: "Reset" });
    const head = make("span", { className: "settings-row-head" }, label, mark, reset);
    const desc = make("span", { className: "settings-row-desc", id: `desc-${row.id}`, textContent: row.description });
    const note = make("span", { className: "settings-row-note", id: `note-${row.id}` });
    note.setAttribute("role", "status");
    const ctrl = make("div", { className: "settings-row-control" });
    el.append(make("div", { className: "settings-row-info" }, head, desc, note), ctrl);
    const e = { row, el, label, note, mark, reset, ctrl, turns: createTurns(), shown: {}, refusal: "" };
    Object.assign(e, control(e));
    reset.addEventListener("click", () => {
      // The button goes with the change it undoes: the focus moves to the setting itself.
      focusControl(e);
      e.pick(row.fallback);
    });
    $(`.settings-rows[data-section="${row.section}"]`).append(el);
    rows.set(row.id, e);
    return e;
  }
  for (const row of ROWS) addRow(row);

  let listed = ""; // the accounts on the page, in order
  /**
   * What account `a`'s row reads and writes. An account that is gone keeps its
   * row, not shown: a save or an Undo on its way to it still lands.
   */
  function accountBinding(a) {
    let last = a.shown;
    return {
      view() {
        const now = accounts.list().find((x) => x.id === a.id);
        if (!now) return { value: last, available: false, chip: null };
        if (now.meter === false) return { available: true, label: now.name };
        last = now.shown;
        return { value: now.shown, available: true, label: now.name, chip: now };
      },
      async write(on) {
        await accounts.write(a.id, on);
        last = on;
      },
    };
  }

  /** Show each account as the wall now knows it: a row for a new one, none for one gone. */
  function syncAccounts() {
    const list = accounts?.list() ?? [];
    const ids = list.map((a) => `account-${a.id}`);
    if (ids.join() !== listed) {
      listed = ids.join();
      for (const a of list) {
        const row = accountRow(a);
        if (rows.has(row.id)) continue;
        bindings[row.id] = accountBinding(a);
        addRow(row);
      }
      const gone = all.filter((r) => r.section === "accounts" && !ids.includes(r.id));
      const here = [...ids.map((id) => rows.get(id).row), ...gone];
      // Each section's rows in the page's order: a search ranks equals by it.
      all.splice(0, all.length, ...SECTIONS.flatMap((s) => (s.id === "accounts" ? here : ROWS.filter((r) => r.section === s.id))));
      const box = $('.settings-rows[data-section="accounts"]');
      // Moved only when out of order: a row moved loses the focus inside it.
      here.forEach(({ id }, i) => box.children[i] === rows.get(id).el || box.insertBefore(rows.get(id).el, box.children[i] ?? null));
    }
    for (const a of list) {
      const e = rows.get(`account-${a.id}`);
      const look = JSON.stringify(a.mark);
      if (e.look === look) continue;
      e.look = look; // new, or its organisation's name changed
      e.icon?.remove();
      e.icon = accountMark(a);
      e.label.before(e.icon);
    }
    for (const r of all) {
      const e = rows.get(r.id);
      const a = list.find((x) => `account-${x.id}` === r.id);
      if (a?.signin) {
        if (!e.signin) e.el.append((e.signin = createSignin({ act: signinAct })).el);
        e.signin.update(a);
      } else if (e.signin) {
        // Its folder has another account now, or the account is gone: nothing of the sign-in stays.
        e.signin.forget();
        e.signin.el.remove();
        e.signin = null;
      }
    }
    for (const r of all) if (r.section === "accounts") sync(r.id);
    applySearch(); // with no account, no section
  }

  // The resets of many settings: one in each section's heading, and one for the page at its end.
  for (const s of SECTIONS) bulk.push(bulkReset($(`#sec-${s.id} .settings-head`), `Reset ${s.title}`, s.title, () => entriesOf(s.id)));
  bulk.push(bulkReset($(".settings-foot"), "Reset all settings…", "All settings", () => entriesOf(null), askAll));

  // The preview lights what the row in use changes: the one under the pointer, else
  // the one the focus is in while keys are in use (watchKeys). A click leaves its focus on the option, and that
  // must not hold the effect (#997). `:focus-visible` cannot tell: a clicked select or text field has it too.
  let relight = 0;
  function light() {
    cancelAnimationFrame(relight); // the frame after: a focusout still finds the focus where it was
    relight = requestAnimationFrame(() => {
      const el = container.querySelector(".settings-row:hover") ?? container.querySelector("[data-keys] .settings-row:focus-within");
      stage.light(rows.get(el?.dataset.rowId)?.row.stage ?? null);
    });
  }
  if (stage) {
    for (const type of ["pointerover", "pointerleave", "focusin", "focusout", "keydown"]) container.addEventListener(type, light, true);
    document.addEventListener("pointerdown", light, true); // the window's scrollbar is outside the page's container
  }

  // A row's own control: a button beside its switch is something else.
  const focusControl = (e) => (e.ctrl.querySelector("[role='switch']") ?? e.ctrl.querySelector("[tabindex='0'], input:enabled, select, button:not([tabindex='-1'])"))?.focus();

  /**
   * Row `e`'s last change was refused, in `text`; "" once it no longer is. The
   * one place a note is painted: the refusal, else the note its value came with.
   */
  function refuse(e, text) {
    e.refusal = text;
    e.refused?.(Boolean(text));
    const words = text || (e.shown.note ?? "");
    // Rewritten only when it changes: a status note is read out each time it is.
    if (e.note.textContent !== words) e.note.textContent = words;
    for (const b of bulk) b.paint(); // what a reset says of this row ends with these words
  }

  /**
   * Show `view` on row `id`: its value, and its label, note and disabled state
   * when given. `keep` leaves a refusal standing: nothing newer was heard.
   */
  function show(id, view, keep = false) {
    const e = rows.get(id);
    if (!e || !view) return;
    e.shown = { ...e.shown, ...view }; // what the row shows now, to go back to after a refusal
    if (view.label) {
      e.label.textContent = view.label;
      labels.set(id, view.label);
    }
    if (view.available === false) unavailable.add(id);
    else unavailable.delete(id);
    // A value shown afresh ends the last refusal, unless the row still holds what was refused.
    refuse(e, "value" in view && !keep && !e.holds?.() ? "" : e.refusal);
    e.show(view);
    shown(e);
    applySearch();
  }

  /** What row `e` is called away from its own line, where the words beside its switch are not seen. */
  const titleOf = (e) => e.label.textContent + (e.row.control.says ? `, ${e.row.control.says.toLowerCase()}:` : "");

  /** Mark row `e` as changed or not from the value it shows, and let the preview answer. */
  function shown(e) {
    const off = resettable(e);
    e.mark.hidden = !off;
    e.reset.hidden = !off;
    if (off) e.reset.setAttribute("aria-label", `Reset ${titleOf(e).replace(/:$/, "")} to ${wordsFor(e, e.row.fallback)}`);
    stage?.show(e.row.id, e.shown);
    for (const b of bulk) b.paint();
  }

  /** The words for `value` on row `e`: its binding's own (`said`), else among the choices its view gave and its own. */
  function wordsFor(e, value) {
    return bindings[e.row.bind]?.said?.(value) ?? valueWords(e.row, value, [...(e.shown.options ?? []), ...(e.row.control.options ?? [])]);
  }

  /** The rows a reset of section `id` reaches, null for every section: those with a default that this system has. */
  function entriesOf(id) {
    return [...rows.values()].filter((e) => "fallback" in e.row && (id === null || e.row.section === id) && !unavailable.has(e.row.id));
  }

  let turn = Promise.resolve(); // one reset or Undo at a time on the page: the next waits for it
  /**
   * A button in `box` that resets `entries()`, shown while one of them is
   * changed, then what came of it and an Undo, until those rows change again.
   * `ask(entries)` resolves with the entries to go on with, none for a no.
   */
  function bulkReset(box, words, name, entries, ask = null) {
    const says = make("span", { className: "bulk-says" });
    says.setAttribute("role", "status");
    const back = make("button", { type: "button", className: "row-reset bulk-undo", textContent: "Undo", hidden: true });
    back.setAttribute("aria-label", `Undo: ${words.replace("…", "")}`);
    const button = make("button", { type: "button", className: ask ? "bulk-reset" : "row-reset bulk-reset", textContent: words, hidden: true });
    if (ask) button.setAttribute("aria-haspopup", "dialog");
    box.append(says, back, button);
    let undo = [];
    let refused = [];
    let lost = []; // what an Undo could not bring back: it can be asked again
    let running = false;
    let waiting = false; // for a change on its way, before the question
    const paint = () => {
      if (running) return; // half done: painted once, whole
      // A search shows some rows of a section: a reset never reaches past what is on screen.
      const searching = Boolean(container.querySelector("#settings-search-input").value.trim());
      undo = standing(undo);
      refused = told(refused);
      lost = told(lost);
      const more = entries().some(resettable);
      back.hidden = searching || !(undo.length || lost.length);
      button.hidden = searching || !more;
      const failed = lost.length ? lost : refused;
      const one = failed.length === 1;
      const why = !explained(failed) ? "" : one ? ": its row says why" : ": their rows say why";
      const kept = entries().find((e) => e.row.elsewhere && e.shown.value === null && e.shown.note);
      const text = failed.length
        ? `${one ? "1 setting was" : `${failed.length} settings were`} not ${lost.length ? "brought back" : "reset"}${why}.`
        : undo.length && !more
          ? `Back to the defaults${kept ? `, except ${kept.label.textContent}: its row says why` : ""}.`
          : "";
      const shown = text && !searching ? [make("span", { className: "visually-hidden", textContent: `${name}: ` }), text] : [];
      if (says.textContent !== shown.map((n) => n.textContent ?? n).join("")) says.replaceChildren(...shown);
    };
    /** Run `work`, then leave the focus on `next()` if it was here and its button went. */
    const run = async (work, next) => {
      if (running) return;
      running = true;
      box.setAttribute("aria-busy", "true");
      const before = turn;
      let over;
      turn = new Promise((done) => (over = done));
      try {
        await before;
        await work();
      } finally {
        over();
        running = false;
        box.removeAttribute("aria-busy");
        const here = box.contains(document.activeElement);
        for (const b of bulk) b.paint();
        if (here) [next(), button, back].find((b) => !b.hidden)?.focus();
      }
    };
    button.addEventListener("click", async () => {
      if (running || waiting) return;
      let chosen = entries();
      if (ask) {
        waiting = true;
        box.setAttribute("aria-busy", "true");
        await settled(chosen); // a folder just typed is asked about as typed
        chosen = await reached(due(chosen), chosen, invoke);
        waiting = false;
        box.removeAttribute("aria-busy");
        if (container.hidden) return; // the page was left meanwhile
        if (chosen.length) chosen = await ask(chosen);
      }
      if (!chosen.length) return;
      run(async () => {
        // Undo takes back one reset, the last: the others' would bring back only part of it.
        for (const b of bulk) b.forget();
        ({ undo, refused } = await resetEntries(chosen));
        for (const p of refused) p.late?.then(paint);
      }, () => back);
    });
    back.addEventListener("click", () =>
      run(async () => {
        const taken = [undo, lost];
        undo = [];
        refused = [];
        lost = await undoReset(...taken);
        for (const p of lost) p.late?.then(paint);
      }, () => button),
    );
    return {
      paint,
      forget() {
        undo = [];
        refused = [];
        lost = [];
        paint();
      },
    };
  }

  /**
   * Ask before every setting goes back: each one, from what to what; a row the
   * others move, only to what. Resolves with `asked`, or none for a no.
   */
  function askAll(asked) {
    const dialog = $(".reset-dialog");
    const item = (e) => {
      const to = make("span", { className: "visually-hidden", textContent: " to " });
      const arrow = make("span", { textContent: " → " });
      arrow.setAttribute("aria-hidden", "true");
      const words = (v) => wordsFor(e, v);
      const from = movedBy(e, asked) ? [] : [words(e.picking?.() ?? e.shown.value)];
      return make("li", {}, make("b", { textContent: titleOf(e) }), " ", make("span", { className: "reset-from-to" }, ...from, arrow, to, words(e.row.fallback)));
    };
    const [looks, works] = dialog.querySelectorAll("ul");
    looks.replaceChildren(...asked.filter((e) => !e.row.works).map(item));
    works.replaceChildren(...asked.filter((e) => e.row.works).map(item));
    looks.hidden = !looks.children.length;
    works.parentElement.hidden = !works.children.length;
    const yes = dialog.querySelector(".end-confirm");
    yes.textContent = asked.length === 1 ? "Reset 1 setting" : `Reset ${asked.length} settings`;
    return new Promise((done) => {
      answer?.(false);
      answer = (yes) => done(yes ? asked : []);
      dialog.showModal();
      dialog.querySelector(".reset-cancel").focus(); // the safe answer first
    });
  }
  let answer = null; // answers the question last asked

  /** Do what a sign-in button says; a sign-out asks first, naming the sessions it would stop. */
  const signinAct = async (id, a) => {
    if (id !== "signout") return accounts.act(id, a);
    const who = await signedInAs(a.signin.row, () => accounts.act("name", a));
    if (container.hidden) return ""; // the page was left meanwhile
    return (await askOut(a)) ? accounts.act(id, a, who) : "";
  };
  function askOut(a) {
    const dialog = $(".signout-dialog");
    // One question at a time: a yes answers the one that is read.
    if (dialog.open) throw "Another sign-out was being asked about. Try again.";
    const using = accounts.using(a);
    dialog.querySelector("h2").textContent = `Sign out of ${a.name}?`;
    dialog.querySelector(".signout-what").textContent = !using.length
      ? "No session on the wall uses this sign-in now."
      : using.length === 1 ? "This running session uses it and would stop working:" : `These ${using.length} running sessions use it and would stop working:`;
    dialog.querySelector("ul").replaceChildren(...using.map((name) => make("li", { textContent: name })));
    dialog.querySelector("ul").hidden = !using.length;
    return new Promise((done) => {
      dialog.returnValue = "";
      dialog.addEventListener("close", () => done(dialog.returnValue === "yes"), { once: true });
      dialog.showModal();
      dialog.querySelector(".reset-cancel").focus(); // the safe answer first
    });
  }
  $(".signout-dialog .reset-cancel").addEventListener("click", () => $(".signout-dialog").close(""));
  $(".signout-dialog .end-confirm").addEventListener("click", () => $(".signout-dialog").close("yes"));
  const close = (yes) => {
    $(".reset-dialog").close();
    answer?.(yes);
    answer = null;
  };
  $(".reset-dialog .reset-cancel").addEventListener("click", () => close(false));
  $(".reset-dialog .end-confirm").addEventListener("click", () => close(true));
  // Escape, or the page left. The browser tells of it late: a question asked again since is not the one that closed.
  $(".reset-dialog").addEventListener("close", (e) => e.target.open || close(false));

  /** Row `id`'s bound state changed on the wall: show it as the wall does, unless a choice on its way is newer. */
  function sync(id) {
    const e = rows.get(id);
    const held = bindings[e?.row.bind];
    if (!held || !(held.latest || e.turns.read()())) return;
    const view = held.view();
    show(id, view, view.value === e.shown.value); // a save that failed still has
  }

  /** Read every row afresh, all at once; reads that share a command share one call. */
  async function refresh() {
    const asked = new Map();
    const once = (cmd, args) => {
      const key = `${cmd} ${JSON.stringify(args ?? null)}`;
      if (!asked.has(key)) asked.set(key, invoke(cmd, args));
      return asked.get(key);
    };
    await Promise.all(
      all.map((r) => {
        // The wall holds a bound row's value: shown in the frame the page opens, never an empty group first.
        if (bindings[r.bind]) return sync(r.id);
        const counts = rows.get(r.id).turns.read();
        return readRow(r, once, bindings).then(
          (view) => counts() && show(r.id, { note: "", ...view }), // read now: "Not read" goes
          (err) => {
            if (inApp && !r.optional) {
              log.warn(`settings: ${r.id} was not read`, err);
              if (counts()) show(r.id, { note: `Not read: ${why(err)}` });
              return;
            }
            // What this system lacks (Ping off Windows), or a page outside the app: no row for it.
            log.debug(`settings: ${r.id} hidden: ${why(err)}`);
            if (counts()) show(r.id, { available: false });
          },
        );
      }),
    );
  }

  const search = $("#settings-search-input");
  const kbd = $(".search-kbd");
  const clear = $("#settings-search-clear");
  const empty = $("#settings-no-results");
  const browse = $(".settings-browse");
  browse.addEventListener("click", (e) => {
    const id = e.target.closest("button")?.dataset.section;
    if (!id) return;
    clearSearch();
    goTo(id);
    all.map((r) => rows.get(r.id)).filter((r) => r.row.section === id && !r.el.hidden).slice(0, 1).forEach(focusControl);
  });

  function applySearch() {
    const query = search.value;
    const found = filterRows(all, query, labels);
    const matches = new Set(found.map((r) => r.id));
    const active = Boolean(query.trim());
    for (const b of bulk) b.paint();
    clear.hidden = !active;
    kbd.hidden = active;
    let total = 0;
    for (const [id, sec] of sections) {
      let count = 0;
      for (const r of all.filter((x) => x.section === id)) {
        const on = matches.has(r.id) && !unavailable.has(r.id);
        rows.get(r.id).el.hidden = !on;
        if (on) count++;
      }
      sec.hidden = count === 0;
      nav.get(id).hidden = count === 0;
      browse.querySelector(`[data-section="${id}"]`).hidden = !all.some((r) => r.section === id && !unavailable.has(r.id));
      total += count;
    }
    // The best match's section first; with no search, back in the page's own order.
    const order = [...new Set([...found.map((r) => r.section), ...sections.keys()])].map((id) => sections.get(id));
    const now = [...$(".settings-sections").querySelectorAll(".settings-section")];
    // Moved only when the order changes: a section moved loses the focus inside it.
    if (order.some((sec, i) => sec !== now[i])) {
      $(".settings-foot").before(...order);
      $(".settings-nav").append(...order.map((sec) => nav.get(sec.id.slice("sec-".length))));
    }
    if (awaited && !sections.get(awaited).hidden) goTo(awaited);
    onMove(); // the tab marked may be one the search hid, or the reverse
    empty.hidden = total > 0 || !active;
    browse.hidden = empty.hidden;
    const term = empty.querySelector(".search-term");
    if (!empty.hidden && term.textContent !== query.trim()) term.textContent = query.trim();
  }

  // A search puts other sections under the same scroll position.
  const onSearch = () => {
    clicked = null;
    applySearch();
  };
  const clearSearch = () => {
    search.value = "";
    onSearch();
  };
  search.addEventListener("input", onSearch);
  clear.addEventListener("click", () => {
    clearSearch();
    search.focus();
  });
  $("#settings-back").addEventListener("click", () => onBack?.());

  function onKeyDown(e) {
    if (container.hidden || e.defaultPrevented || $("dialog[open]") || document.querySelector(":popover-open")) return; // a question's keys are its own, and a sheet's over the page
    const at = e.target instanceof HTMLElement ? e.target : null;
    if (e.key === "/" && !at?.matches("input, select, textarea") && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault();
      search.focus();
    } else if (e.key === "Escape") {
      // A select's own Escape closes its list; it never leaves the page.
      if (at?.matches("select")) return;
      e.preventDefault();
      if (at === search && search.value) clearSearch();
      else onBack?.();
    }
  }
  window.addEventListener("keydown", onKeyDown);
  // The tray or a terminal may have changed something while the window was behind.
  const onFocus = () => container.hidden || refresh();
  window.addEventListener("focus", onFocus);

  return {
    /** The page opens: read every row. An Undo from the last visit is over. */
    refresh() {
      for (const b of bulk) b.forget();
      clicked = null;
      awaited = null;
      markReading();
      syncAccounts();
      accounts?.check?.();
      return refresh();
    },
    sync,
    syncAccounts,
    /** The page was left: no account's name stays on it. */
    left() {
      for (const e of rows.values()) e.signin?.forget();
    },
    /** Bring section `id` to the top, now or once it has rows. */
    goTo(id) {
      if (!sections.has(id)) return;
      clearSearch();
      goTo(id);
    },
    /** The cast changed: put it on the preview. */
    dress: () => stage?.dress(),
    /** Bring row `id` into view, its control focused. */
    reveal(id) {
      const e = rows.get(id);
      if (!e) return;
      clearSearch();
      e.el.scrollIntoView({ block: "center" });
      focusControl(e);
      clicked = { id: e.row.section, y: scrollY };
      markReading();
      e.el.classList.add("found");
      setTimeout(() => e.el.classList.remove("found"), FOUND_MS);
    },
    destroy() {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("focus", onFocus);
      window.removeEventListener("scroll", onMove);
      window.removeEventListener("resize", onMove);
      for (const type of MOVED_ON) window.removeEventListener(type, onMovedOn);
      document.removeEventListener("pointerdown", light, true);
      cancelAnimationFrame(marking);
      cancelAnimationFrame(relight);
      container.replaceChildren();
    },
  };

  /** Build row `e`'s control in its cell: `show(view)` draws a view, `pick(value)` applies a value as the user would. */
  function control(e) {
    const { row } = e;
    const labelled = (el) => {
      el.setAttribute("aria-labelledby", `label-${row.id}`);
      el.setAttribute("aria-describedby", `desc-${row.id} note-${row.id}`);
      return el;
    };
    // One call at a time per row: a choice made while one runs waits, and only
    // the last such choice is sent (a held arrow key sends two, not one a step).
    let running = null;
    let next = null; // { value } waiting for the running call
    /** Apply `value` and show what came back; a refusal keeps what was shown and says why. */
    const run = (value, busy) => {
      if (bindings[row.bind]?.latest) return runLatest(value, busy);
      if (running) {
        next = { value };
        return running;
      }
      running = (async () => {
        const landed = e.turns.write();
        busy.setAttribute("aria-busy", "true");
        let view = null;
        try {
          let ask = { value };
          while (ask) {
            view = await once(ask.value);
            ask = next;
            next = null;
          }
        } finally {
          landed();
          busy.removeAttribute("aria-busy");
          running = null;
        }
        return view;
      })();
      return running;
    };
    // A binding that lets its last choice win (`latest`) hears each at once: a
    // theme whose file never answers must not hold back the next pick.
    let picks = 0;
    let way = null; // { value } the last pick is on its way to
    const runLatest = async (value, busy) => {
      const landed = e.turns.write();
      const mine = ++picks;
      way = { value };
      busy.setAttribute("aria-busy", "true");
      try {
        return await once(value);
      } finally {
        landed();
        if (mine === picks) {
          way = null;
          busy.removeAttribute("aria-busy");
        }
      }
    };
    const once = async (value) => {
      const others = row.shares ? ROWS.filter((r) => r !== row && r.shares === row.shares).map((r) => ({ r, landed: rows.get(r.id).turns.write() })) : [];
      try {
        const { view, raw } = await applied(row, invoke, value, bindings);
        // A newer choice waits: show its answer, not this older one in between.
        if (!next) {
          show(row.id, { note: "", ...view });
          refuse(e, ""); // saved, though its words may still be in the field
        }
        for (const { r } of others) show(r.id, viewOf(r, raw));
        return view;
      } catch (err) {
        log.warn(`settings: ${row.id} was not changed`, err);
        // Back to what the app last said (a radio checked as chosen goes back too); bound state
        // may have changed the wall before its save failed, so show it as it is.
        show(row.id, row.bind ? bindings[row.bind].view() : e.shown);
        refuse(e, `${row.bind ? "Not saved" : "Not changed"}: ${why(err)}`);
        return null;
      } finally {
        for (const { landed } of others) landed();
      }
    };
    e.idle = () => running ?? bindings[row.bind]?.idle?.();
    e.picking = () => (way && way.value !== row.fallback ? way.value : undefined);
    e.kept = async () => (await bindings[row.bind]?.flush?.()) !== false && !e.refusal;
    const { type } = row.control;
    /** A slider shows `value` now: the row's mark and the resets follow. */
    const moved = (value) => {
      e.shown = { ...e.shown, value };
      if (rows.has(row.id)) shown(e);
    };

    if (type === "none") return { pick() {}, show() {} };

    if (type === "toggle") {
      const tog = labelled(make("button", { type: "button", className: "tog" }, make("i")));
      tog.setAttribute("role", "switch");
      if (row.control.says) {
        // The words beside the switch come first in its name, then whose switch it is.
        const says = make("span", { className: "tog-says", id: `says-${row.id}`, textContent: row.control.says });
        says.addEventListener("click", () => tog.click());
        tog.setAttribute("aria-labelledby", `says-${row.id} label-${row.id}`);
        e.ctrl.append(says);
      }
      tog.setAttribute("aria-checked", "false");
      const pick = async (want) => {
        const view = await run(want, tog);
        if (view && Boolean(view.value) !== want && !view.note) refuse(e, `Not changed: the app kept it ${view.value ? "on" : "off"}.`);
      };
      tog.addEventListener("click", () => {
        if (tog.getAttribute("aria-disabled") === "true" || tog.getAttribute("aria-busy") === "true") return;
        pick(tog.getAttribute("aria-checked") !== "true");
      });
      if (row.control.button) {
        const act = make("button", { type: "button", className: "btn-action", textContent: row.control.button });
        act.addEventListener("click", () => bindings[row.bind].press(act));
        e.ctrl.append(act);
      }
      e.ctrl.append(tog);
      return {
        pick,
        show(view) {
          if ("value" in view) tog.setAttribute("aria-checked", view.value ? "true" : "false");
          if ("disabled" in view) tog.setAttribute("aria-disabled", view.disabled ? "true" : "false");
        },
      };
    }

    if (type === "seg" || type === "cards") {
      const group = labelled(make("div", { className: type === "seg" ? "seg" : "choice-cards" }));
      const { list, check } = radioGroup(group, (value) => pick(lights ? twin(value, Boolean(paletteOf(worn).light)) : value), (b, o) => {
        if (type === "seg") b.textContent = o.label;
        else b.append(art(row.control.art, o.value), make("span", { className: "choice-name", textContent: o.label }), ...(o.hint ? [make("span", { className: "choice-hint", textContent: o.hint })] : []));
      });
      const { options: dark, lights } = row.control;
      let worn = null; // the palette shown, or picked and on its way
      const pick = (value) => {
        // Checked as chosen while the app answers; its answer then shows.
        check(value);
        worn = value;
        return run(value, group);
      };
      // The palette's two schemes: a switch between them keeps the hue.
      const schemes = lights ? make("div", { className: "seg palette-schemes" }) : null;
      const scheme = schemes && radioGroup(schemes, (value) => {
        scheme.check(value);
        worn = twin(worn, value === "light");
        return run(worn, schemes);
      }, (b, o) => (b.textContent = o.label));
      if (schemes) {
        schemes.setAttribute("aria-label", `${row.label}: dark or light`);
        scheme.list([{ value: "dark", label: "Dark" }, { value: "light", label: "Light" }]);
        e.ctrl.append(schemes);
      }
      // A choice still waiting to be saved (the cast's) is saved as the group lets go of the focus.
      group.addEventListener("focusout", (ev) => group.contains(ev.relatedTarget) || (row.bind && bindings[row.bind]?.flush?.()));
      if (dark) list(dark);
      e.ctrl.append(group);
      const dial = row.control.dial ? hueDial(e, (value) => {
        worn = twin(value, Boolean(paletteOf(worn).light));
        return run(worn, group);
      }) : null;
      return {
        pick,
        show(view) {
          if (view.options && !dark) list(view.options);
          // A choice's words can say more as the wall changes (Auto, what it picked): the same button, new words.
          for (const b of group.children) if (view.labels?.[b.dataset.value] && b.textContent !== view.labels[b.dataset.value]) b.textContent = view.labels[b.dataset.value];
          if (!("value" in view)) return;
          const now = String(view.shows ?? view.value);
          if (scheme) {
            const light = Boolean(paletteOf(now).light);
            worn = now;
            list(light ? lights : dark);
            scheme.check(light ? "light" : "dark");
          }
          check(now);
          dial?.(now);
        },
      };
    }

    if (type === "select") {
      const sel = labelled(make("select", { className: "sel-control" }));
      const pick = (value) => run(value, sel);
      sel.addEventListener("change", () => pick(sel.value));
      e.ctrl.append(sel);
      let listed = "";
      return {
        pick,
        show(view) {
          if (view.options) {
            const value = String(view.value ?? "");
            const options = view.options.some((o) => o.value === value) ? view.options : [...view.options, { value, label: value }];
            // Rebuilt only when the list changes: a rebuild closes a list the user has open.
            const key = JSON.stringify(options);
            if (key !== listed) {
              listed = key;
              sel.replaceChildren(...options.map((o) => make("option", { value: o.value, textContent: o.label })));
            }
          }
          if ("value" in view) sel.value = String(view.value ?? "");
          if ("disabled" in view) sel.disabled = Boolean(view.disabled);
        },
      };
    }

    if (type === "range") {
      const { min, max, step, words } = row.control;
      const input = labelled(make("input", { type: "range", min, max, step, className: "range-control" }));
      const value = make("output", { className: "range-value" });
      value.setAttribute("aria-hidden", "true"); // the slider says its own value
      e.ctrl.append(input, value);
      const pick = bindings[row.bind]?.wire?.({
        input,
        value,
        words,
        note: (text) => refuse(e, text),
        shown(v) {
          input.style.setProperty("--at", `${((v - min) / (max - min)) * 100}%`);
          moved(v);
        },
      });
      return {
        pick: pick ?? (() => {}),
        show(view) {
          if ("disabled" in view) input.disabled = Boolean(view.disabled);
        },
      };
    }

    if (type === "spot") {
      // The screen in small with the meter in it, and a slider along its foot and its side.
      const slider = (name, way) => {
        const input = make("input", { type: "range", min: -100 * PAST, max: 100 + 100 * PAST, step: "any", className: `spot-slider spot-${way}`, disabled: true });
        input.setAttribute("aria-label", name);
        input.setAttribute("aria-describedby", `desc-${row.id} note-${row.id}`);
        return input;
      };
      const x = slider("Left and right", "x");
      const y = slider("Up and down", "y");
      y.setAttribute("aria-orientation", "vertical");
      const screen = make("div", { className: "spot-screen" }, make("i", { className: "spot-meter" }));
      const says = make("div", { className: "spot-says" });
      for (const el of [screen, says]) el.setAttribute("aria-hidden", "true"); // each slider says its own place
      const box = make("div", { className: "spot" }, screen, x, y, says);
      box.setAttribute("role", "group");
      box.setAttribute("aria-labelledby", `label-${row.id}`);
      e.ctrl.append(box);
      const pick = bindings[row.bind]?.wire?.({ box, x, y, says, note: (text) => refuse(e, text), shown: moved });
      return {
        pick: pick ?? (() => {}),
        show(view) {
          if ("disabled" in view) box.classList.toggle("off", Boolean(view.disabled));
        },
      };
    }

    if (type === "text") {
      const input = labelled(make("input", { type: "text", className: "text-control", placeholder: row.control.placeholder ?? "", autocomplete: "off", spellcheck: false }));
      const saved = () => String(e.shown.value ?? "");
      let typed = false;
      let edits = 0;
      const holds = () => typed && document.activeElement === input; // words being typed are never replaced
      const pick = async (value) => {
        const at = edits;
        const view = await run(value, input);
        if (edits !== at) return; // typed on while it was saved: those words are the next change
        // Refused: what was typed stays, to be put right; the note says why.
        typed = view === null;
        input.value = typed ? value : saved();
      };
      // Back to what is saved: nothing is refused any more.
      const settle = () => {
        typed = false;
        input.value = saved();
        refuse(e, "");
      };
      const commit = () => {
        if (typed) input.value === saved() ? settle() : pick(input.value);
      };
      input.addEventListener("input", () => {
        edits++;
        typed = true;
      });
      input.addEventListener("blur", commit);
      input.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") commit();
        else if (ev.key === "Escape" && typed) {
          ev.preventDefault(); // back to what is saved, not off the page
          settle();
        }
      });
      e.ctrl.append(input);
      return {
        pick,
        holds,
        refused: (on) => (on ? input.setAttribute("aria-invalid", "true") : input.removeAttribute("aria-invalid")),
        show(view) {
          if (!("value" in view) || holds()) return;
          typed = false;
          input.value = String(view.value ?? "");
        },
      };
    }

    // A path and the button that picks another.
    const path = make("bdi", { className: "path-val", textContent: "—" });
    const btn = make("button", { type: "button", className: "btn-action", textContent: row.control.buttonLabel });
    btn.setAttribute("aria-label", `Choose the ${row.label} file`);
    btn.setAttribute("aria-describedby", `desc-${row.id} note-${row.id}`);
    const pick = () => run(undefined, btn);
    btn.addEventListener("click", () => btn.getAttribute("aria-busy") === "true" || pick());
    e.ctrl.append(make("span", { className: "path-box" }, path), btn);
    return {
      pick,
      show(view) {
        if (!("value" in view)) return;
        path.textContent = view.value || "—";
        path.parentElement.title = view.value || "";
      },
    };
  }

  /**
   * Make `group` a radio group (WAI-ARIA APG): one tab stop, arrows move and
   * choose. `draw(button, option)` fills each radio, `choose(value)` is a pick.
   */
  function radioGroup(group, choose, draw) {
    group.setAttribute("role", "radiogroup");
    let radios = [];
    let listed = "";
    let moved = false; // the list was rebuilt under the focus, which goes to the one checked next
    const check = (value) => {
      for (const b of radios) b.setAttribute("aria-checked", String(b.dataset.value === value));
      const on = radios.find((b) => b.getAttribute("aria-checked") === "true") ?? radios[0];
      for (const b of radios) b.tabIndex = b === on ? 0 : -1;
      if (moved) on?.focus();
      moved = false;
    };
    group.addEventListener("keydown", (ev) => {
      const at = radios.indexOf(document.activeElement);
      const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[ev.key];
      const to = step ? (at + step + radios.length) % radios.length : { Home: 0, End: radios.length - 1 }[ev.key];
      if (to === undefined || at < 0) return;
      ev.preventDefault();
      radios[to].focus();
      radios[to].click();
    });
    return {
      check,
      list(options) {
        const key = JSON.stringify(options);
        if (key === listed) return;
        listed = key;
        const held = group.contains(document.activeElement);
        radios = options.map((o) => {
          const b = make("button", { type: "button" });
          b.setAttribute("role", "radio");
          b.dataset.value = o.value;
          draw(b, o);
          b.addEventListener("click", () => b.getAttribute("aria-checked") === "true" || choose(o.value));
          return b;
        });
        group.replaceChildren(...radios);
        check(null);
        if (held) radios[0]?.focus();
        moved = held;
      },
    };
  }

  /** The palette's hue dial, for one of your own; returns the function that shows palette `id` on it. */
  function hueDial(e, pick) {
    const input = make("input", { type: "range", min: "0", max: "359", step: "1", className: "hue-dial" });
    input.setAttribute("aria-label", "Your own hue");
    input.setAttribute("aria-describedby", `hue-says-${e.row.id}`);
    const says = make("span", { className: "hue-says", id: `hue-says-${e.row.id}` });
    e.ctrl.append(make("div", { className: "hue-row" }, make("span", { className: "hue-label", textContent: "Your own" }), input), says);
    input.addEventListener("input", () => pick(`hue:${input.value}`));
    return (id) => {
      const { hue, light } = paletteOf(id);
      const own = hueOf(id) !== null;
      input.style.setProperty("--track-hues", dialTrack(light));
      if (hue !== undefined) input.value = String(hue);
      input.classList.toggle("own", own);
      input.setAttribute("aria-valuetext", hue === undefined ? "No hue of your own" : `${hue} degrees, ${likeName(hue)}`);
      const tokens = tokensOf(id);
      const least = tokens["--text"] ? `The faintest words keep ${leastContrast(tokens, light).toFixed(1)}:1 contrast; 4.5:1 is the bar.` : "";
      says.textContent = own && nearCall(hue) ? `This hue is close to the amber and red that call you, so accents stay gold. ${least}` : least;
    };
  }

  /** The picture on a choice's card: a layout's plan, a palette's colours, or three of a cast's faces. */
  function art(kind, value) {
    const box = make("span", { className: `choice-art art-${kind}` });
    box.setAttribute("aria-hidden", "true");
    if (kind === "layout") box.innerHTML = `<svg viewBox="0 0 64 40">${LAYOUT_ART[value] ?? ""}</svg>`;
    else if (kind === "palette") {
      const { ground, card, word, accent } = swatch(value);
      box.innerHTML = `<svg viewBox="0 0 64 34" preserveAspectRatio="none"><rect width="64" height="34" fill="${ground}"/><path fill="none" stroke="${accent}" stroke-width="4" stroke-linecap="round" d="M-3 27q9-6 18 0t18 0 18 0 18 0"/><rect x="7" y="6" width="36" height="12" rx="3" fill="${card}"/><rect x="11" y="10.5" width="20" height="3" rx="1.5" fill="${word}"/></svg>`;
    } else
      preview?.faces?.(value).then(
        (faces) => box.replaceChildren(...faces.map((src) => make("img", { src, alt: "", decoding: "async" }))),
        (err) => log.warn(`settings: the ${value} faces could not be shown`, err),
      );
    return box;
  }
}
