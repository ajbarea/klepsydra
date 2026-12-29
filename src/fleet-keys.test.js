// The one list of shortcuts (#1129): the handlers obey it, and no key is named by hand beside it. That each key a button
// names does what a click on it does, in the running page, is `keys-*` in scripts/test_rooms_browser.py.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { KEYS, capsOf, keyFor, keyRow, keySheet, keysTo, typingIn, wearKeys } from "./fleet/keys.js";

globalThis.window ??= {};
const { keyAction } = await import("./fleet/rooms.js");
const { separatorKey, textKey } = await import("./fleet/sidepanel.js");

const press = (row, more = {}) => ({ key: row.key, ctrlKey: Boolean(row.ctrl), metaKey: false, altKey: false, repeat: false, defaultPrevented: false, ...more });
const VIEWS = ["agents", "day", "needs"];

test("a key does one thing on a view", () => {
  for (const view of [...VIEWS, "settings", "drawer"])
    for (const layout of ["B", "D", "E"]) {
      const seen = new Map();
      for (const r of KEYS.filter((k) => k.on.includes(view) && !["jump", "dismiss"].includes(k.act) && (!k.layouts || k.layouts.includes(layout)))) {
        // A message's keys are its own while one is up. In Today Escape is the clock's first, by what it holds, and one row says both.
        const key = `${r.ctrl ? "Ctrl+" : ""}${r.key}`;
        assert.equal(seen.get(key) ?? r.act, r.act, `${view}, ${layout}: ${key}`);
        seen.set(key, r.act);
      }
    }
});

test("the rooms do what the list says, on its views and no other", () => {
  for (const view of VIEWS)
    for (const r of KEYS.filter((k) => k.by === "rooms")) {
      const ctx = { view, typing: false, modal: false, control: false, jump: r.act === "jump" };
      const same = KEYS.some((k) => k.by === "rooms" && k.key === r.key && k.act === r.act && k.on.includes(view));
      const got = keyAction(press(r), ctx);
      if (same) assert.equal(got, r.act, `${view}: ${r.key}`);
      else assert.notEqual(got, r.act, `${view}: ${r.key}`);
    }
  // Today's A is the clock's: the rooms leave it alone.
  assert.equal(keyAction(press({ key: "a" }), { view: "day" }), null);
});

test("a drawer's text keys are those the list names", () => {
  for (const [act, by] of [["text-up", 1], ["text-down", -1], ["text-reset", 0]]) assert.equal(textKey(press(KEYS.find((r) => r.act === act))), by, act);
  const to = (row) => separatorKey(row.key, "docked", 500, 800);
  const edge = { wider: (t) => t.width > 500 && t.width < 800, narrower: (t) => t.width < 500, narrowest: (t) => t.width < to({ key: "PageDown" }).width, widest: (t) => t.width === 800, "edge-shut": (t) => t.view === "shut" };
  for (const [act, is] of Object.entries(edge)) for (const row of KEYS.filter((r) => r.act === act)) assert.ok(is(to(row)), `${act}: ${row.key}`);
});

test("a letter is itself with Caps Lock or Shift; Ctrl makes it another key", () => {
  assert.equal(keyRow(press({ key: "E" }), "rooms", "needs")?.act, "done");
  assert.equal(keyRow(press({ key: "e", ctrl: true }), "rooms", "needs"), null);
  assert.equal(keyRow(press({ key: ",", ctrl: true }), "wall", "agents")?.act, "settings");
  assert.equal(keyRow(press({ key: "," }), "wall", "agents"), null);
  assert.equal(keyRow({}, "wall", "agents"), null, "a press with no key");
});

test("a switch or a slider takes no letters, so keys work beside it; a field and a list do", () => {
  const input = (type) => ({ tagName: "INPUT", type });
  for (const type of ["checkbox", "radio", "range"]) assert.equal(typingIn(input(type)), false, type);
  for (const at of [input("text"), input("search"), input("number"), { tagName: "TEXTAREA" }, { tagName: "SELECT" }, { tagName: "DIV", isContentEditable: true }]) assert.equal(typingIn(at), true, at.type ?? at.tagName);
});

function fakeButton({ cap = true } = {}) {
  const attrs = new Map();
  const kbd = { textContent: "", hidden: false };
  return {
    kbd, dataset: {}, querySelector: () => (cap ? kbd : null), textContent: "",
    getAttribute: (k) => attrs.get(k) ?? null, setAttribute: (k, v) => attrs.set(k, v), removeAttribute: (k) => attrs.delete(k),
  };
}

test("a button wears the keys that do what it does, and none when none does", () => {
  const tip = (b) => [b.getAttribute("data-tip"), b.dataset.tipKey].filter(Boolean).join(", ");
  const b = fakeButton();
  wearKeys(b, keysTo("agents", "day"), "Agents");
  assert.deepEqual([b.getAttribute("aria-keyshortcuts"), b.kbd.textContent, b.kbd.hidden, tip(b)], ["Escape T", "Esc", false, "Agents, Esc"]);
  wearKeys(b, keysTo("agents", "agents"), "Agents");
  assert.deepEqual([b.getAttribute("aria-keyshortcuts"), b.kbd.textContent, tip(b)], ["A", "A", "Agents, A"]);
  wearKeys(b, keysTo("day", "day"), "Timeline");
  assert.deepEqual([b.getAttribute("aria-keyshortcuts"), b.kbd.hidden, tip(b)], [null, true, "Timeline"], "T leaves the Timeline, so its button names no key there");
  wearKeys(b, keysTo("settings", "agents"), "Settings");
  assert.deepEqual([b.getAttribute("aria-keyshortcuts"), tip(b)], ["Control+,", "Settings, Ctrl+,"]);
});

test("the sheet lists every key once, this view's first", () => {
  for (const view of [...VIEWS, "settings"]) {
    const groups = keySheet(view);
    assert.equal(groups[0].view, view);
    const caps = groups.flatMap((g) => g.rows.flatMap((r) => r.keys.map((k) => `${k.join("+")}: ${r.does}`)));
    assert.equal(new Set(caps).size, caps.length, `${view}: no row twice`);
    assert.equal(caps.length, KEYS.length, `${view}: none left out`);
    const own = KEYS.filter((r) => r.on.includes(view)).map((r) => capsOf(r).join("+"));
    assert.deepEqual(new Set(groups[0].rows.flatMap((r) => r.keys.map((k) => k.join("+")))), new Set(own), `${view}: all of its own on top`);
  }
  const first = (view, at) => keySheet(view, at)[0].rows.flatMap((r) => r.keys.map((k) => k.join("+")));
  assert.ok(!first("agents", { has: (w) => w !== "app" }).includes("M"), "no meter outside the app");
  assert.ok(first("needs", { layout: "B" }).includes("Enter") && !first("needs", { layout: "B" }).includes("Space"));
  assert.ok(first("needs", { layout: "E" }).includes("Space"));
  assert.ok(!first("needs", { layout: "E", beside: "day" }).includes("A"), "beside Needs you the streams take A");
});

/** The keys `text` names by hand: in `aria-keyshortcuts`, in a `<kbd>`, or at the end of a title. */
function byHand(text) {
  const found = [];
  for (const [, key] of text.matchAll(/aria-keyshortcuts\s*["']?\s*[=:,]\s*["'`]([^"'`]+)/g)) found.push(key);
  for (const [, attrs, cap] of text.matchAll(/<kbd([^>]*)>([^<]*)<\/kbd>/g)) {
    const act = /data-act="([\w-]+)"/.exec(attrs)?.[1];
    if (act ? cap && cap !== keyFor(act) : cap && cap !== "Ctrl") found.push(cap); // Ctrl with the wheel is no key of the list
  }
  // Whatever the words are for: a string that ends in a key in brackets.
  for (const [, key] of text.matchAll(/["'`][^"'`\n]*\((Esc|Escape|Enter|Space|Tab|Home|End|(?:Ctrl|Cmd|Alt|Shift)\b[^)"'`]*|[A-Z0-9/?,])\)["'`]/g)) found.push(key);
  return found;
}

test("no key is named by hand: a button wears it from the list", () => {
  const files = ["src/wall.html", ...["src/fleet", "src/settings"].flatMap((d) => readdirSync(new URL(`../${d}`, import.meta.url)).filter((f) => f.endsWith(".js")).map((f) => `${d}/${f}`))];
  for (const file of files) if (file !== "src/fleet/keys.js") assert.deepEqual(byHand(readFileSync(new URL(`../${file}`, import.meta.url), "utf8")), [], file);
  for (const planted of ['<button aria-keyshortcuts="A">', 'b.setAttribute("aria-keyshortcuts", "A")', "<kbd>A</kbd>", '<kbd data-act="done">D</kbd>', 'b.title = "Close (Esc)";', 'title="Needs you (N)"', '{ title: "Settings (Ctrl+,)" }', 'open ? "Leave full screen (Esc)" : "Full screen"', 'done.title = writer ? "Remove this item (E)" : "Off"', 'b.setAttribute("title", "Done (E)")'])
    assert.equal(byHand(planted).length > 0, true, planted);
  for (const fine of ['<kbd data-act="done">E</kbd>', "<kbd>Ctrl</kbd> + scroll", 'title="Sessions (all)"']) assert.deepEqual(byHand(fine), [], fine);
});

test("a view's button says the view's name, then its key, and nothing else (#1175)", () => {
  const html = readFileSync(new URL("./wall.html", import.meta.url), "utf8");
  const views = [...html.matchAll(/<button[^>]*\bclass="vs-seg"[^>]*>/g)].map(([tag]) => ["id", "aria-label", "data-tip"].map((k) => tag.match(new RegExp(`\\b${k}="([^"]*)"`))?.[1]));
  assert.deepEqual(views, [["agents-pill", "Agents", "Agents"], ["day-pill", "Timeline", "Timeline"]]);
  assert.match(html, /<section id="water-clock"[^>]* aria-label="Timeline"/, "a screen reader hears it too");
  assert.match(html, /data-view="day"[^>]*><span class="pt-name">Timeline</, "the phone's tab says the same");
});
