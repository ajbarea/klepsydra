import { test } from "node:test";
import assert from "node:assert/strict";

// A just-enough DOM for chipview: elements, text, classes, dataset, style.
class El {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.parent = null;
    this.dataset = {};
    this.attrs = {};
    this.style = { setProperty: (k, v) => (this.style[k] = v) };
    this.className = "";
    this.text = "";
    this.title = "";
    this.innerHTML = "";
    this.classList = { add: (c) => (this.className = `${this.className} ${c}`.trim()) };
  }
  set textContent(t) { this.text = t; }
  get textContent() { return this.text + this.children.map((c) => (typeof c === "string" ? c : c.textContent)).join(""); }
  get firstChild() { return this.children[0]; }
  append(...kids) { kids.forEach((k) => this.insertBefore(k, null)); }
  replaceChildren(...kids) { this.children = []; this.append(...kids); }
  insertBefore(kid, ref) {
    if (typeof kid !== "string") {
      kid.parent?.children.splice(kid.parent.children.indexOf(kid), 1);
      kid.parent = this;
    }
    const i = ref ? this.children.indexOf(ref) : this.children.length;
    this.children.splice(i < 0 ? this.children.length : i, 0, kid);
  }
  remove() { this.parent?.children.splice(this.parent.children.indexOf(this), 1); this.parent = null; }
  setAttribute(k, v) { this.attrs[k] = v; }
  has(cls) { return this.className.split(" ").includes(cls); }
  /** Every element under this one, depth first. */
  all() { return this.children.filter((c) => typeof c !== "string").flatMap((c) => [c, ...c.all()]); }
}
globalThis.document = { createElement: (t) => new El(t) };

const { toRows } = await import("./gauge.js");
const { shownChips, toChips } = await import("./fleet/chips.js");
const { syncChips } = await import("./fleet/chipview.js");

const NOW = Date.UTC(2026, 10, 18, 18, 23);
const S = NOW / 1000;
const win = (pct, inSec) => ({ used_percentage: pct, resets_at: S + inSec });
const reading = (account, label, windows, extra = {}) => ({ account, label, written_at: S - 60, observed_at: S - 60, windows, ...extra });
const OPTS = { now: NOW, stops: { low: "#0f0", mid: "#ff0", high: "#f00", midAt: 60, highAt: 85 }, mode: "ramp" };
const draw = (payload, layout) => {
  const box = new El("div");
  const chips = toChips(toRows(payload, NOW), NOW);
  syncChips(box, chips, { ...OPTS, layout });
  return { box, chips };
};
const pips = (chipEl) => chipEl.all().filter((e) => e.has("pip"));
const PERSONAL = reading("me", "Personal", { five_hour: win(9, 10_620), seven_day: win(45, 430_000) });

test("the lead window's pip carries data-lead in both layouts (the tray icon reads its colour)", () => {
  for (const layout of ["linear", "stacked"]) {
    const { box, chips } = draw([PERSONAL], layout);
    const me = box.children.find((c) => c.dataset.key === "me");
    const led = pips(me).filter((p) => "lead" in p.dataset);
    assert.equal(led.length, 1, layout);
    assert.equal(chips.find((c) => c.key === "me").lead.window, "seven_day");
    // The stacked cells are in window order; its lead is the week, the second.
    if (layout === "stacked") assert.equal(pips(me).indexOf(led[0]), 1);
    assert.equal(led[0].has("big"), layout === "linear", "only the linear row draws the lead larger");
  }
});

test("a window kept from an older reading: its pip greys, its stacked cell says its age", () => {
  const fresh = reading("agy", "Google AI Pro", { five_hour: win(7, 6720) }, { harness: "agy" });
  const old = reading("agy", "Google AI Pro", { claude_gpt: win(100, 4 * 86_400) }, { harness: "agy", written_at: S - 2 * 86_400, observed_at: S - 2 * 86_400 });
  const linear = draw([fresh, old], "linear").box.children.find((c) => c.dataset.key === "agy");
  assert.deepEqual(pips(linear).map((p) => p.has("old")), [false, true]);
  assert.deepEqual(pips(linear).map((p) => p.has("full")), [false, true], "the spent pool's pip is notched");
  assert.equal("stale" in linear.dataset, false, "the chip itself is fresh");
  const stacked = draw([fresh, old], "stacked").box.children.find((c) => c.dataset.key === "agy");
  const cells = stacked.all().filter((e) => e.has("cell"));
  assert.match(cells[1].textContent, /· 2d old$/);
  assert.doesNotMatch(cells[0].textContent, /old/);
});

test("a stacked chip names an age from 30 minutes; the linear row does not until stale", () => {
  const halfHour = reading("me", "Personal", { five_hour: win(9, 10_620) }, { written_at: S - 50 * 60, observed_at: S - 50 * 60 });
  const stacked = draw([halfHour], "stacked").box.children.find((c) => c.dataset.key === "me");
  assert.ok(stacked.all().some((e) => e.has("age") && e.textContent === "50m old"));
  const linear = draw([halfHour], "linear").box.children.find((c) => c.dataset.key === "me");
  assert.ok(!linear.all().some((e) => e.has("age")));
});

test("an unchanged chip is not rebuilt on the next redraw", () => {
  const box = new El("div");
  const chips = toChips(toRows([PERSONAL], NOW), NOW);
  syncChips(box, chips, { ...OPTS, layout: "linear" });
  const before = box.children.find((c) => c.dataset.key === "me").firstChild.children[0];
  syncChips(box, toChips(toRows([PERSONAL], NOW), NOW), { ...OPTS, layout: "linear" });
  assert.equal(box.children.find((c) => c.dataset.key === "me").firstChild.children[0], before);
});

test("the stacked grid has a column per window of the widest account", () => {
  const agy = reading("agy", "Google AI Pro", { five_hour: win(7, 6720), seven_day: win(4, 590_000), gemini: win(20, 7000), claude_gpt: win(50, 7740) }, { harness: "agy" });
  const { box } = draw([agy, PERSONAL], "stacked");
  assert.equal(box.style["--cells"], "4");
  assert.equal(draw([PERSONAL], "stacked").box.style["--cells"], "2");
});

test("waiting fades the grip and chips by name: not the portraits, not the zoom readout, and both fade", async () => {
  const { readFileSync } = await import("node:fs");
  const css = readFileSync(new URL("./style.css", import.meta.url), "utf8");
  const waiting = [...css.matchAll(/#panel\[data-state="waiting"\]([^{]*)\{([^}]*)\}/g)];
  assert.equal(waiting.length, 1, "one waiting rule");
  assert.equal(waiting[0][1].trim(), "> :is(#grip, #content)");
  assert.match(waiting[0][2], /opacity: var\(--waiting-opacity\)/);
  // Each faded part's own transition carries opacity, or the switch snaps.
  for (const id of ["#grip", "#content"]) {
    const own = [...css.matchAll(new RegExp(`(?:^|\\n)${id} \\{([^}]*)\\}`, "g"))].map((m) => m[1]).join("");
    const transitions = [...own.matchAll(/transition: ([^;]*);/g)].map((m) => m[1]);
    assert.ok(transitions.length === 1 && /opacity/.test(transitions[0]), `${id}: ${transitions}`);
  }
});

test("a chip's name is drawn after its mark, and leaves when the other Claude account is hidden (#555)", () => {
  const box = new El("div");
  const all = toChips(toRows([PERSONAL, reading("rit", "RIT-CS-DQL", { five_hour: win(2, 17_820) })], NOW), NOW);
  const names = (hidden, layout) => {
    syncChips(box, shownChips(all, hidden), { ...OPTS, layout });
    return box.children.filter((c) => !c.has("placeholder")).map((c) => c.all().find((e) => e.has("who"))?.textContent ?? null);
  };
  assert.deepEqual(names(["copilot-primary"], "linear"), ["Personal", "RIT"]);
  assert.deepEqual(names(["copilot-primary", "rit"], "linear"), [null], "redrawn though its numbers did not change");
  assert.deepEqual(names(["copilot-primary"], "linear"), ["Personal", "RIT"]);
});

// ── accounts that are out (#1274) ───────────────────────────────────────────
globalThis.matchMedia = () => ({ matches: true }); // reduced motion: the glide is fleet-groups.test.js's
document.documentElement = { dataset: {} };

test("an account that runs out moves, faces and all, to a named group at the end, and back at its reset (#1274)", () => {
  for (const layout of ["linear", "stacked"]) {
    const box = new El("div");
    const payload = (pct) => [reading("me", "Personal", { five_hour: win(pct, 3600) }), reading("rit", "RIT", { five_hour: win(5, 9000) })];
    const at = (pct, now = NOW) => syncChips(box, shownChips(toChips(toRows(payload(pct), now), now, [])), { ...OPTS, now, layout });
    const ids = (el) => el.children.map((c) => c.dataset.key);
    at(40);
    assert.deepEqual(ids(box), ["me", "rit"], "none out: no group");
    const me = box.children[0];
    const faces = me.children[1];
    at(100);
    assert.deepEqual(ids(box), ["rit", ":resting"], layout);
    const group = box.children[1];
    assert.deepEqual([group.attrs.role, group.attrs["aria-label"]], ["group", "Out until reset"]);
    assert.equal(group.children[0], me, "the same element");
    assert.equal(me.children[1], faces, "with its portraits");
    assert.deepEqual(me.children[0].children.map((c) => c.className), ["mark", "when"], "its mark and when it is back, no number");
    assert.match(me.title, /Current session 100% · out until/, "the hover has the window");
    assert.ok(me.attrs["aria-label"].includes("100%"));
    at(100, NOW + 3_600_000);
    assert.deepEqual(ids(box), ["me", "rit"], "back in its place, and no group left");
    assert.equal(box.children[0], me);
    assert.ok(pips(me).length > 0);
  }
});

test("a resting chip is never marked stale, whose fade would cost its mark the contrast (#1274)", () => {
  const old = reading("me", "Personal", { seven_day: win(100, 86_400) }, { written_at: S - 9 * 3600, observed_at: S - 9 * 3600 });
  const box = new El("div");
  syncChips(box, shownChips(toChips(toRows([old], NOW), NOW, [])), { ...OPTS, layout: "linear" });
  const [me] = box.children[0].children;
  assert.deepEqual(["stale" in me.dataset, "next" in me.dataset], [false, true]);
  assert.match(me.title, /read 9h ago/, "its age is in the hover");
});

test("the stacked form keeps no column for a resting account's windows (#1274)", () => {
  const box = new El("div");
  const agy = reading("agy", "Google AI Pro", { five_hour: win(7, 6720), seven_day: win(100, 590_000), claude_gpt: win(100, 7740) }, { harness: "agy" });
  syncChips(box, shownChips(toChips(toRows([agy, PERSONAL], NOW), NOW, [])), { ...OPTS, layout: "stacked" });
  assert.equal(box.style["--cells"], "2");
});

test("a resting chip reads whole the moment no shown account has room, though nothing else about it changed (#1274)", () => {
  const box = new El("div");
  const all = toChips(toRows([reading("me", "Personal", { five_hour: win(100, 3600) }), reading("rit", "RIT", { five_hour: win(5, 9000) })], NOW), NOW, []);
  const at = (hidden) => { syncChips(box, shownChips(all, hidden), { ...OPTS, layout: "linear" }); return "next" in box.children.at(-1).children[0].dataset; };
  assert.deepEqual([at([]), at(["rit"]), at([])], [false, true, false]);
});

test("a change of layout jumps, even when an account runs out in the same draw (#1274)", () => {
  globalThis.matchMedia = () => ({ matches: false });
  let measured = 0;
  El.prototype.getBoundingClientRect = () => (measured++, { left: 0, top: 0, width: 10 });
  El.prototype.getAnimations = () => [];
  const box = new El("div");
  const at = (pct, layout) => { measured = 0; syncChips(box, shownChips(toChips(toRows([reading("me", "Personal", { five_hour: win(pct, 3600) }), PERSONAL_2], NOW), NOW, [])), { ...OPTS, layout }); return measured > 0; };
  const PERSONAL_2 = reading("rit", "RIT", { five_hour: win(5, 9000) });
  at(40, "linear");
  assert.deepEqual([at(100, "stacked"), at(40, "stacked")], [false, true]);
  globalThis.matchMedia = () => ({ matches: true });
});

test("an account whose id is the word for the group is an account like any other (#1274)", () => {
  const box = new El("div");
  const at = (pct) => { syncChips(box, shownChips(toChips(toRows([reading("resting", "Personal", { five_hour: win(pct, 3600) })], NOW), NOW, [])), { ...OPTS, layout: "linear" }); return box.children.map((c) => [c.dataset.key, c.children.length]); };
  const [[key], ...others] = at(5);
  assert.deepEqual([key, others.some(([k]) => k === "resting" || k === ":resting")], ["resting", false]);
  const last = at(100).at(-1);
  assert.deepEqual([last, box.children.at(-1).children[0].dataset.key], [[":resting", 1], "resting"]);
});
