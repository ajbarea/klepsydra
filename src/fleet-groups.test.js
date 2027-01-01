import { test } from "node:test";
import assert from "node:assert/strict";
import { syncGroups } from "./fleet/groups.js";

// A just-enough DOM: lists side by side, each row 10 wide, and the animations a row was given.
let measured = 0;
class El {
  constructor(key) { this.children = []; this.parent = null; this.dataset = key === undefined ? {} : { key }; this.running = []; this.at = 0; }
  get isConnected() { return this.home || Boolean(this.parent); }
  insertBefore(kid, ref) {
    kid.remove();
    kid.parent = this;
    this.children.splice(ref ? this.children.indexOf(ref) : this.children.length, 0, kid);
  }
  remove() { if (this.parent) this.parent.children.splice(this.parent.children.indexOf(this), 1); this.parent = null; }
  getBoundingClientRect() {
    measured++;
    const left = this.parent ? this.parent.at + this.parent.children.indexOf(this) * 10 + this.running.reduce((a, r) => a + r.shift, 0) : 0;
    return { left, top: 0, width: this.width ?? 10 };
  }
  getAnimations() { return [...this.running]; }
  animate([from], opts) {
    const a = { id: opts.id, shift: Number(/translate\((-?[\d.]+)px/.exec(from.transform)[1]), cancel: () => this.running.splice(this.running.indexOf(a), 1) };
    this.running.push(a);
  }
}
let reduce = false;
globalThis.matchMedia = (q) => ({ matches: reduce && q === "(prefers-reduced-motion: reduce)" });
globalThis.document = { documentElement: { dataset: {} } };

const setup = (...start) => {
  const [a, b] = [new El(), new El()];
  b.at = 100;
  a.home = b.home = true; // on the page
  const made = [];
  const sync = (one, two, opts) => syncGroups([[a, one], [b, two]], (k) => k, (k) => (made.push(k), new El(k)), (el) => { el.updated = (el.updated ?? 0) + 1; }, opts);
  sync(...start);
  made.length = measured = 0;
  return { a, b, sync, made, keys: () => [a, b].map((l) => l.children.map((c) => c.dataset.key).join("")) };
};
const shifts = (list) => list.children.map((c) => c.running.map((r) => r.shift));

test("a row that changes lists is the same element, and it and the rows that close up glide", () => {
  const { a, b, sync, made, keys } = setup(["x", "y", "z"], []);
  const y = a.children[1];
  sync(["x", "z"], ["y"]);
  assert.deepEqual(keys(), ["xz", "y"]);
  assert.equal(b.children[0], y);
  assert.deepEqual(made, []);
  assert.deepEqual([shifts(a), shifts(b)], [[[], [10]], [[-90]]], "x did not move; z and y start where they stood");
  sync(["x", "y", "z"], []);
  assert.deepEqual(keys(), ["xyz", ""]);
  assert.deepEqual(shifts(a), [[], [], []], "turned back before it had moved: nothing to slide");
});

test("no row that changes lists: nothing is measured and nothing glides, a new order or a new row too", () => {
  const { a, sync, keys } = setup(["x", "y"], ["r"]);
  sync(["y", "x", "n"], ["r"]);
  assert.deepEqual(keys(), ["yxn", "r"]);
  assert.equal(measured, 0);
  assert.deepEqual(shifts(a), [[], [], []]);
  assert.equal(a.children[0].updated, 2, "each draw updates each row once");
});

test("at rest a draw writes nothing: an element's key is set when it is made, and never again", () => {
  const { a, b, sync } = setup(["x"], ["y"]);
  for (const el of [a.children[0], b.children[0]]) Object.freeze(el.dataset);
  sync(["x"], ["y"]);
  assert.throws(() => { "use strict"; a.children[0].dataset.key = "z"; }, TypeError, "a write would have thrown");
});

test("reduced motion, a still page or glide: false jumps", () => {
  const jumps = (opts) => {
    const { a, b, sync, keys } = setup(["x", "y"], []);
    sync(["y"], ["x"], opts);
    assert.deepEqual(keys(), ["y", "x"]);
    assert.deepEqual([...shifts(a), ...shifts(b)].flat(), []);
    assert.equal(measured, 0);
  };
  jumps({ glide: false });
  reduce = true;
  jumps();
  reduce = false;
  document.documentElement.dataset.still = "";
  jumps();
  delete document.documentElement.dataset.still;
});

test("a row that is not drawn, as in a closed sheet, does not glide; one that left is gone", () => {
  const { a, b, sync, keys } = setup(["x", "y"], []);
  a.children[0].width = 0;
  sync([], ["x"]);
  assert.deepEqual(keys(), ["", "x"]);
  assert.deepEqual(shifts(b), [[]]);
});

test("every row on the page moves with moveBefore where the browser has it, so the focus stays in it and in each row it passes", () => {
  const { a, b, sync } = setup(["x", "y"], []);
  const moved = [];
  for (const l of [a, b]) l.moveBefore = (el, next) => { moved.push(el.dataset.key); l.insertBefore(el, next); };
  sync(["y"], ["x"]);
  sync(["n", "y"], ["x"]);
  assert.deepEqual(moved, ["y", "x"], "y makes room for x, and a new row n is put in");
});
