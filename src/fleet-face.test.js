import { test } from "node:test";
import assert from "node:assert/strict";
import { showFace } from "./fleet/face.js";

/** An <img> that keeps its attributes and counts each write to one; still loading until told otherwise. */
const img = () => {
  const attrs = {}, writes = [];
  const put = (k, v) => { attrs[k] = v; writes.push(k); };
  const el = { attrs, writes, getAttribute: (k) => attrs[k] ?? null, setAttribute: put, complete: false, naturalWidth: 0 };
  for (const k of ["sizes", "srcset", "src"]) Object.defineProperty(el, k, { get: () => attrs[k] ?? "", set: (v) => put(k, v) });
  return el;
};

test("a face offers both files, by the width it is drawn at", () => {
  const el = img();
  showFace(el, "a-96.webp", "a-192.webp", 61.2);
  assert.deepEqual(el.attrs, { sizes: "62px", srcset: "a-96.webp 96w, a-192.webp 192w", src: "a-192.webp" });
});

test("a repaint of the same face writes nothing: a write makes Chromium ask the server again", () => {
  for (const [face, face2x] of [["a-96.webp", "a-192.webp"], ["a.svg", "a.svg"]]) {
    const el = img();
    showFace(el, face, face2x, 62);
    el.writes.length = 0;
    showFace(el, face, face2x, 62);
    assert.deepEqual(el.writes, [], face);
  }
});

test("a changed face or size writes what changed, and a one-file face drops the pair", () => {
  const el = img();
  showFace(el, "a-96.webp", "a-192.webp", 62);
  el.writes.length = 0;
  showFace(el, "a-96.webp", "a-192.webp", 40);
  assert.deepEqual(el.writes, ["sizes"]);
  showFace(el, "b.svg", "b.svg", 40);
  assert.deepEqual(el.attrs, { sizes: "40px", srcset: "", src: "b.svg" });
});

test("a face that failed to load is asked for again on the next repaint, and one on its way or loaded is not", () => {
  const el = img();
  const paint = (state) => { Object.assign(el, state); el.writes.length = 0; showFace(el, "a-96.webp", "a-192.webp", 62); return el.writes; };
  paint({});
  assert.deepEqual(paint({ complete: false, naturalWidth: 0 }), [], "on its way");
  assert.deepEqual(paint({ complete: true, naturalWidth: 0 }), ["sizes", "srcset", "src"], "failed");
  assert.deepEqual(paint({ complete: false, naturalWidth: 0 }), [], "asked again, on its way");
  assert.deepEqual(paint({ complete: true, naturalWidth: 192 }), [], "loaded");
});
