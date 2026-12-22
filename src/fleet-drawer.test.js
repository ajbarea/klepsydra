// The Ledger under Settings, which shuts it and brings it back: drawer.js and
// sidepanel.js as they ship, on a small DOM and a held clock.
import { mock, test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

class El extends EventTarget {
  constructor(tag, parts = {}) {
    super();
    Object.assign(this, { tag, parts, kids: [], attrs: {}, dataset: {}, style: { setProperty() {} }, hidden: false, parent: null, id: "", open: false });
    const held = new Set();
    this.classList = {
      add: (...c) => c.forEach((x) => held.add(x)),
      remove: (...c) => c.forEach((x) => held.delete(x)),
      contains: (c) => held.has(c),
      toggle: (c, on = !held.has(c)) => (on ? held.add(c) : held.delete(c), on),
    };
  }
  get isConnected() { return true; }
  get textContent() { return this.kids.map((k) => (typeof k === "string" ? k : k.textContent)).join(""); }
  set textContent(v) { this.kids = [String(v)]; }
  get rows() { return this.kids.flatMap((k) => (k.tag === "tr" ? [k] : (k.rows ?? []))); }
  get cells() { return this.kids; }
  get tHead() { return this.kids.find((k) => k.tag === "thead"); }
  get tBodies() { return this.kids.filter((k) => k.tag === "tbody"); }
  setAttribute(k, v) { this.attrs[k] = v; if (k === "id") this.id = v; }
  getAttribute(k) { return this.attrs[k] ?? null; }
  removeAttribute(k) { delete this.attrs[k]; }
  append(...kids) { for (const k of kids) { if (k instanceof El) k.parent = this; this.kids.push(k); } }
  replaceChildren(...kids) { this.kids = []; this.append(...kids); }
  contains(n) { for (let x = n; x; x = x.parent) if (x === this) return true; return false; }
  closest() { return null; }
  matches() { return false; }
  querySelector(sel) { return this.parts[sel] ?? null; }
  querySelectorAll() { return []; }
  focus() { document.activeElement = this; }
  blur() { document.activeElement = null; }
  show() { this.open = true; }
  showModal() { this.open = true; }
  close() { this.open = false; }
  find(id) { for (const k of this.kids) { if (!(k instanceof El)) continue; const f = k.id === id ? k : k.find(id); if (f) return f; } return null; }
}

let content = null;
const kept = {};
Object.assign(globalThis, {
  HTMLElement: El,
  document: {
    createElement: (t) => new El(t),
    createTextNode: (t) => t,
    body: new El("body"),
    documentElement: new El("html"),
    activeElement: null,
    addEventListener() {},
    querySelector: () => null,
    getElementById: (id) => content?.find(id) ?? null,
  },
  matchMedia: () => ({ matches: true, addEventListener() {} }),
  innerWidth: 1920,
  addEventListener() {},
  localStorage: { getItem: (k) => kept[k] ?? null, setItem: (k, v) => { kept[k] = v; } },
  location: { protocol: "http:", search: "", hash: "", hostname: "x", pathname: "/" },
});
globalThis.window = globalThis;

const { createDrawer, REFRESH_MS } = await import("./fleet/drawer.js");
const { createEdge } = await import("./fleet/sidepanel.js");
const demo = JSON.parse(readFileSync(new URL("../scripts/fixtures/ledger-demo.json", import.meta.url)));

mock.timers.enable({ apis: ["setTimeout", "Date"], now: new Date(2026, 11, 22, 12).getTime() });
let now = 0;
Object.defineProperty(globalThis, "performance", { value: { now: () => now }, configurable: true });
const pass = async (ms) => {
  now += ms;
  mock.timers.tick(ms);
  for (let i = 0; i < 10; i++) await null;
};

/** An open Ledger; `st.fail` and `st.delay` shape its next reads, `reads` their filters. */
async function ledger(session) {
  for (const k of Object.keys(kept)) delete kept[k];
  content = new El("div");
  const title = new El("h2");
  const day = new El("p");
  const dialog = new El("dialog", { ".ledger-content": content, ".ledger-day": day, "#ledger-title": title });
  dialog.append(title, content);
  const edge = createEdge();
  const reads = [];
  const st = { fail: false, delay: 0 };
  const fetchToday = (filter) => {
    reads.push(filter);
    const { fail, delay } = st;
    return new Promise((ok, no) => {
      const answer = () => (fail ? no("no answer") : ok(structuredClone(demo)));
      if (delay) setTimeout(answer, delay);
      else answer();
    });
  };
  const drawer = createDrawer({ dialog, button: new El("button"), tab: new El("button"), edge, sessions: () => [], cast: () => ({ label: "A", characters: {} }), fetchToday });
  await drawer.open(session);
  await pass(1000);
  return { drawer, edge, reads, st, says: (text) => content.textContent.includes(text) };
}

test("back from Settings the Ledger shows its last read at once, and reads once for what it missed", async () => {
  const l = await ledger();
  const before = content.textContent;
  l.edge.hold();
  await pass(500);
  l.edge.release();
  assert.equal(content.textContent, before, "never blank");
  await pass(REFRESH_MS - 1600);
  assert.equal(l.reads.length, 1, "no read before the last is REFRESH_MS old");
  await pass(200);
  assert.equal(l.reads.length, 2);
  await pass(REFRESH_MS * 3);
  assert.equal(l.reads.length, 2, "and only one");
});

test("after a failed read it does not bring older figures back as current", async () => {
  const l = await ledger();
  l.st.fail = true;
  await pass(REFRESH_MS);
  l.drawer.refresh();
  await pass(0);
  assert.ok(l.says("could not be read"));
  l.edge.hold();
  l.edge.release();
  assert.ok(l.says("Reading the ledger"), content.textContent.slice(0, 80));
});

test("one session's figures are not shown as everyone's after Show all sessions", async () => {
  const l = await ledger("s1");
  l.st.delay = 500;
  content.find("ledger-show-all").dispatchEvent(new Event("click"));
  l.edge.hold();
  l.edge.release();
  assert.ok(l.says("Reading the ledger"), content.textContent.slice(0, 80));
  assert.equal(l.reads.at(-1), null, "it reads for all sessions");
});

test("opened for another session under Settings, it starts on that session", async () => {
  const l = await ledger("s1");
  l.edge.hold();
  l.drawer.open("s2");
  l.edge.release();
  await pass(0);
  assert.deepEqual(l.reads, ["s1", "s2"]);
});
