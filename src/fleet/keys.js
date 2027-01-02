// The app's shortcuts, one list (#1129). The handlers of the rooms (rooms.js), the streams (clock.js), the wall
// (wall.js) and the settings page (settings.js) look a key press up here, and every key a person reads comes from
// here: a key cap, a tooltip, `aria-keyshortcuts` and the "?" sheet (keysheet.js).
import { setTip } from "./tips.js";

/** The wall's three views: the agents, the Timeline and Needs you. */
const WALL = ["agents", "day", "needs"];
/** The games of the hidden box, each a view of its own. */
const GAMES = ["pour", "escape"];

/**
 * One row a key: `key` as KeyboardEvent says it (a letter in lower case; `ctrl` for Ctrl or Cmd with it), the views it
 * works `on`, the handler it is read `by`, the `act` that handler does, and what it `does` in words. Where a button does
 * the same, `goes` is that button's name, by view where it differs. `held`: a held key repeats. `free`: a focused button's own key comes first.
 * `layouts`: only in those of Needs you. `where`: "app" with the meter beside it, "pc" anywhere but the phone wall, "box" in the hidden box alone. `cap`: what its cap says, for a row that stands for several keys.
 * A view's own keys stand first, as the sheet shows them; of two keys to one button, its tooltip shows the first.
 */
export const KEYS = [
  { key: "w", on: ["day"], by: "clock", act: "zoom-in", does: "Zoom in and out" },
  { key: "s", on: ["day"], by: "clock", act: "zoom-out", does: "Zoom in and out" },
  { key: "a", on: ["day"], by: "clock", act: "earlier", does: "Move to earlier and later" },
  { key: "d", on: ["day"], by: "clock", act: "later", does: "Move to earlier and later" },
  { key: "0", on: ["day"], by: "clock", act: "whole-day", does: "Show the whole day" },
  { key: "Home", on: ["day"], by: "clock", act: "whole-day", does: "Show the whole day" },
  { key: "Escape", on: ["day"], by: "rooms", act: "back", goes: "agents", does: "Let go of a pinned stream, then back to the agents" },

  { key: "j", on: ["needs"], by: "rooms", act: "down", held: true, does: "Next and previous" },
  { key: "k", on: ["needs"], by: "rooms", act: "up", held: true, does: "Next and previous" },
  { key: "ArrowDown", on: ["needs"], by: "rooms", act: "down", held: true, free: true, does: "Next and previous" },
  { key: "ArrowUp", on: ["needs"], by: "rooms", act: "up", held: true, free: true, does: "Next and previous" },
  { key: "o", on: ["needs"], by: "rooms", act: "open", goes: "open", does: "Open its link, or its terminal" },
  { key: "Enter", on: ["needs"], by: "rooms", act: "open", free: true, layouts: ["B", "D"], does: "Open its link, or its terminal" },
  { key: "Enter", on: ["needs"], by: "row", act: "details", layouts: ["E"], does: "Show or hide its details" },
  { key: " ", on: ["needs"], by: "row", act: "details", layouts: ["E"], does: "Show or hide its details" },
  { key: "c", on: ["needs"], by: "rooms", act: "copy", does: "Copy its link" },
  { key: "e", on: ["needs"], by: "rooms", act: "done", goes: "done", does: "Mark it done" },
  { key: "u", on: ["needs"], by: "rooms", act: "undo", does: "Undo that" },
  { key: "Escape", on: ["needs"], by: "rooms", act: "back", layouts: ["B", "D"], does: "Close Needs you" },
  { key: "Escape", on: ["needs"], by: "rooms", act: "back", layouts: ["E"], does: "Fold open details, then close Needs you" },

  { key: "/", on: ["settings"], by: "settings", act: "search", goes: "search", does: "Search the settings" },
  { key: "Escape", on: ["settings"], by: "settings", act: "back", goes: "wall", does: "Clear the search, then back to the wall" },

  { key: "+", ctrl: true, on: ["drawer"], by: "drawer", act: "text-up", does: "Larger and smaller text" },
  { key: "-", ctrl: true, on: ["drawer"], by: "drawer", act: "text-down", does: "Larger and smaller text" },
  { key: "0", ctrl: true, on: ["drawer"], by: "drawer", act: "text-reset", does: "Text back to 100%" },
  { key: "ArrowLeft", on: ["drawer"], by: "drawer", act: "wider", does: "Wider and narrower, from its edge" },
  { key: "ArrowRight", on: ["drawer"], by: "drawer", act: "narrower", does: "Wider and narrower, from its edge" },
  { key: "PageUp", on: ["drawer"], by: "drawer", act: "wider", does: "Wider and narrower, from its edge" },
  { key: "PageDown", on: ["drawer"], by: "drawer", act: "narrower", does: "Wider and narrower, from its edge" },
  { key: "Home", on: ["drawer"], by: "drawer", act: "narrowest", does: "Narrowest and widest, from its edge" },
  { key: "End", on: ["drawer"], by: "drawer", act: "widest", does: "Narrowest and widest, from its edge" },
  { key: "Enter", on: ["drawer"], by: "drawer", act: "edge-shut", does: "Close it, from its edge" },
  { key: "Escape", on: ["drawer"], by: "drawer", act: "shut", goes: "shut", does: "Leave full screen, then close" },

  { key: "1", cap: "1 to 0", on: ["pour"], by: "box", act: "jar", where: "box", does: "Pick jar 1 to 10, or pour into it" },
  { key: "ArrowUp", cap: "↑ ↓ ← →", on: ["escape"], by: "box", act: "head", where: "box", does: "Go to the stream beside this one; Tab goes to each in turn. On a Small board you see where it would run" },
  { key: "Enter", on: ["escape"], by: "box", act: "send", where: "box", does: "Send it off" },
  { key: "u", on: GAMES, by: "box", act: "undo", goes: "box-undo", where: "box", does: "Take the last step back, a restart too" },
  { key: "r", on: GAMES, by: "box", act: "restart", goes: "box-restart", where: "box", does: "Start this board again" },
  { key: "h", on: ["pour"], by: "box", act: "hint", goes: "box-hint", where: "box", does: "Show one good pour" },
  { key: "h", on: ["escape"], by: "box", act: "hint", goes: "box-hint", where: "box", does: "Show one that can go, and has to" },
  { key: "g", on: GAMES, by: "box", act: "goals", goes: "box-goal", where: "box", does: "Show what each medal costs on this board" },
  { key: "n", on: GAMES, by: "box", act: "next", where: "box", does: "Next board, once this one is solved" },
  { key: "s", on: GAMES, by: "box", act: "show", goes: "box-show", where: "box", does: "See a shortest way, once this one is solved" },
  { key: "c", on: ["pour"], by: "box", act: "calendar", goes: "box-calendar", where: "box", does: "Open the calendar of daily boards" },
  { key: "ArrowUp", cap: "↑ ↓ ← →", on: ["pour"], by: "box", act: "to-day", where: "box", does: "In the calendar: go to another day; Home and End go to the week's first and last" },
  { key: "PageUp", cap: "Page Up, Page Down", on: ["pour"], by: "box", act: "to-month", where: "box", does: "In the calendar: go to another month, and with Shift to another year" },
  { key: "?", on: GAMES, by: "box", act: "keys", where: "box", does: "Show or close these keys" },
  { key: "Escape", on: ["pour"], by: "box", act: "shut", goes: "box-shut", where: "box", does: "Put the jar down, or end a menu, Show me or the year; then close, and the board stays" },
  { key: "Escape", on: ["escape"], by: "box", act: "shut", goes: "box-shut", where: "box", does: "End a menu, the story or Show me; then close, and the board stays" },

  { key: "a", on: ["agents", "needs"], by: "rooms", act: "agents", goes: "agents", does: "Show the agents" },
  { key: "t", on: WALL, by: "rooms", act: "day", goes: { agents: "day", needs: "day", day: "agents" }, does: "Show the Timeline, or go back from it" },
  { key: "n", on: WALL, by: "rooms", act: "needs", goes: "needs", does: "Open or close Needs you" },
  { key: "+", on: WALL, by: "wall", act: "new", goes: "new", where: "app", does: "Start a new session: pick an engine" },
  { key: "m", on: WALL, by: "wall", act: "meter", where: "app", does: "Hide the meter, or bring it back" },
  { key: ",", ctrl: true, on: WALL, by: "wall", act: "settings", goes: "settings", where: "pc", does: "Open Settings" },
  { key: "Enter", on: WALL, by: "rooms", act: "jump", free: true, does: "Show the card a message is about" },
  { key: "Escape", on: WALL, by: "toast", act: "dismiss", does: "Shut a message" },
  { key: "?", on: [...WALL, "settings"], by: "wall", act: "keys", where: "pc", does: "Show or close this list" },
];

/** Inputs that take no text: a switch or a slider. */
const NO_TEXT = /^(checkbox|radio|range|color|file|button|submit|reset|image)$/;
/** Focus sits in a text field, whose keys are its own; a list's letters pick in it. */
export const typingIn = (a) => Boolean(a && (a.isContentEditable || /^(TEXTAREA|SELECT)$/.test(a.tagName) || (a.tagName === "INPUT" && !NO_TEXT.test(a.type))));

/** The row key press `e` means to the handler `by` on `view`, of those `may` lets through; null for any other key. A letter is itself with Shift or Caps Lock too. */
export function keyRow(e, by, view, may = () => true) {
  const key = e.key?.length === 1 ? e.key.toLowerCase() : e.key; // a browser filling a field in sends a press with no key
  const ctrl = Boolean(e.ctrlKey || e.metaKey);
  return KEYS.find((r) => r.key === key && Boolean(r.ctrl) === ctrl && r.by === by && r.on.includes(view) && may(r)) ?? null;
}

/** The keys that do on `view` what the button named `goes` does. */
export const keysTo = (goes, view) => KEYS.filter((r) => r.on.includes(view) && (r.goes?.[view] ?? r.goes) === goes);

const CAPS = { Escape: "Esc", ArrowLeft: "←", ArrowRight: "→", PageUp: "PgUp", PageDown: "PgDn", ArrowDown: "↓", ArrowUp: "↑", " ": "Space" };
/** `row`'s key as its caps say it: ["Ctrl", ","]. */
export const capsOf = (row) => row.cap ? [row.cap] : [...(row.ctrl ? ["Ctrl"] : []), CAPS[row.key] ?? (row.key.length === 1 ? row.key.toUpperCase() : row.key)];
/** The first key that does `act`, in words: "Ctrl+,". */
export const keyFor = (act) => capsOf(KEYS.find((r) => r.act === act)).join("+");

const ARIA = { " ": "Space", "+": "Plus" };
/** `row`'s key as `aria-keyshortcuts` writes it (WAI-ARIA 1.2): "Control+,". */
const ariaOf = (row) => `${row.ctrl ? "Control+" : ""}${ARIA[row.key] ?? (row.key.length === 1 ? row.key.toUpperCase() : row.key)}`;

/**
 * Put the keys `rows` (keysTo) on `button`: all of them in `aria-keyshortcuts`, the first in its key cap (a `<kbd>`
 * inside it) and in its tooltip, which says `words` where they are given. No rows: it names no key.
 * @part Shortcut: the key a button names, in its cap, its tooltip and for a screen reader. Not: a key with no button, which the list in this file has for the "?" sheet.
 */
export function wearKeys(button, rows, words = null) {
  const said = rows.map(ariaOf).join(" ");
  // Written only when it changes: a wall that repaints every second leaves the page alone.
  if ((button.getAttribute("aria-keyshortcuts") ?? "") !== said) {
    if (said) button.setAttribute("aria-keyshortcuts", said);
    else button.removeAttribute("aria-keyshortcuts");
  }
  const first = rows.length ? capsOf(rows[0]).join("+") : "";
  const cap = button.querySelector("kbd");
  if (cap && (cap.textContent !== first || cap.hidden === Boolean(first))) {
    cap.hidden = !first;
    cap.textContent = first;
  }
  if ((button.dataset.tipKey ?? "") !== first) {
    if (first) button.dataset.tipKey = first;
    else delete button.dataset.tipKey;
  }
  if (words) setTip(button, words);
}

/** Fill the key caps `root`'s markup names by what they do: `<kbd data-act="done">`. */
export function fillCaps(root) {
  for (const cap of root.querySelectorAll("kbd[data-act]")) cap.textContent = keyFor(cap.dataset.act);
}

/** The views in the sheet's order, each with its name there. */
const NAMES = { agents: "The agents", day: "The Timeline", needs: "Needs you", settings: "Settings", drawer: "A side drawer", pour: "Pour", escape: "Escape" };

/**
 * What the "?" sheet lists: `[{ view, name, rows: [{ does, keys }] }]`, `view`'s own keys first, then what the other
 * views add; keys that do one thing share a row. `layout` is Needs you's, `has(where)` whether this page is the app
 * ("app") or no phone ("pc"), or the hidden box is open ("box"), and `beside` the view next to an open Needs you drawer the focus is not in: the streams there take their keys first.
 */
export function keySheet(view, { layout = null, beside = null, has = () => true } = {}) {
  const taken = new Set(beside === "day" ? KEYS.filter((r) => r.by === "clock").map((r) => r.key) : []);
  const listed = new Set();
  // The box is modal: no key of the wall behind it acts, so none is listed.
  return [view, ...(GAMES.includes(view) ? [] : Object.keys(NAMES).filter((v) => v !== view))].map((v) => {
    const rows = new Map();
    for (const r of KEYS) {
      if (!r.on.includes(v) || listed.has(r) || (r.layouts && layout && !r.layouts.includes(layout)) || (r.where && !has(r.where))) continue;
      if (v === "needs" && r.by === "rooms" && taken.has(r.key)) continue;
      listed.add(r);
      rows.set(r.does, [...(rows.get(r.does) ?? []), capsOf(r)]);
    }
    return { view: v, name: NAMES[v], rows: [...rows].map(([does, keys]) => ({ does, keys })) };
  }).filter((g) => g.rows.length);
}
