// The Ledger under Settings, which shuts it and brings it back: drawer.js and
// sidepanel.js as they ship, on a small DOM and a held clock.
import { mock, test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const { El, page } = await import("../scripts/fixtures/dom.mjs");
const { kept } = page();
let content = null;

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
  const dialog = new El("dialog");
  document.body.replaceChildren(dialog);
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
  content = dialog.querySelector(".ledger-content");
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
