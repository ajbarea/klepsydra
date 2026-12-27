// The placing of the wall's cards (#968): AJ's table of shapes, and what holds for every wall.
import { test } from "node:test";
import assert from "node:assert/strict";
import { READS, leadBlock, placeWall, shapesFor } from "./fleet/cardfit.js";

const FIGURE = 564 / 584; // the orchestrator's own picture
const at = (n, width, height, more = {}) => placeWall({ n, width, height, lead: true, aspect: FIGURE, ...more });
const shape = (p) => p && [p.cols, p.rows, p.block.join("x")];

// The whole window and half of it, at the heights a bar of one or two lines and a queue line leave.
const FULL = [[1864, 780], [1864, 830], [1864, 880], [1864, 930]];
const HALF = [[889, 780], [889, 830], [889, 880]];

test("AJ's table: the whole window", () => {
  const want = { 1: [1, 1, "1x1"], 2: [2, 1, "1x1"], 3: [2, 2, "1x2"], 4: [2, 2, "1x1"], 5: [3, 2, "1x2"], 6: [3, 2, "1x1"] };
  for (const [w, h] of FULL) for (const [n, s] of Object.entries(want)) assert.deepEqual(shape(at(+n, w, h)), s, `${n} cards in ${w}x${h}`);
});

test("AJ's table: half the window", () => {
  const want = { 1: [1, 1, "1x1"], 2: [2, 1, "1x1"], 3: [2, 2, "2x1"], 4: [2, 2, "1x1"], 5: [2, 3, "2x1"], 6: [2, 3, "1x1"] };
  for (const [w, h] of HALF) for (const [n, s] of Object.entries(want)) assert.deepEqual(shape(at(+n, w, h)), s, `${n} cards in ${w}x${h}`);
});

test("two in a wide window: he is the wider card, 3 to 2; in half of one they are alike", () => {
  const wide = at(2, 1864, 850);
  assert.ok(Math.abs(wide.first.w / wide.cell.w - 1.5) < 0.01, JSON.stringify(wide));
  const half = at(2, 889, 850);
  assert.equal(half.first.w, half.cell.w);
  assert.equal(at(2, 1864, 850, { lead: false }).split, false, "with no orchestrator neither is wider");
});

test("no hole in any wall: the first card's block and the others fill the grid", () => {
  for (const lead of [true, false]) {
    for (let width = 380; width <= 2520; width += 107) {
      for (let height = 300; height <= 1300; height += 90) {
        for (let n = 1; n <= 24; n++) {
          for (const s of shapesFor(n, width, height)) {
            const [c, r] = s.block;
            assert.equal(c * r + n - 1, s.cols * s.rows, `${n} in ${width}x${height}: ${JSON.stringify(s)}`);
            assert.ok(c <= s.cols && r <= s.rows && (c === 1 || r === 1), JSON.stringify(s));
          }
          const p = at(n, width, height, { lead });
          if (!p) continue;
          const [c, r] = p.block;
          assert.equal(c * r + n - 1, p.cols * p.rows);
          // It fills the room to the pixel, and what is in a card fits the card.
          const wide = p.split ? p.first.w + p.gx + p.cell.w : p.cols * p.cell.w + (p.cols - 1) * p.gx;
          assert.ok(Math.abs(wide - width) < 0.01, `${n} in ${width}x${height}: ${wide}`);
          assert.ok(Math.abs(p.head + p.over + p.rows * p.cell.h + (p.rows - 1) * p.gy + p.foot - height) < 0.01);
          assert.ok(p.gy >= p.over + 8, "a figure stands clear of the card above it");
          if (n > 1) assert.ok(p.cell.h >= READS.height && p.cell.room >= READS.words && p.cell.fig > 0 && p.cell.words >= 1, `${n} in ${width}x${height}: ${JSON.stringify(p.cell)}`);
          assert.ok(p.first.fig > 0 && p.first.fig < p.first.w && p.first.words >= 1, `${n} in ${width}x${height}: ${JSON.stringify(p.first)}`);
        }
      }
    }
  }
});

test("the orchestrator has the most room of any card, and the largest figure", () => {
  for (const [w, h] of [...FULL, ...HALF, [1224, 670], [2504, 1150], [644, 870]]) {
    for (let n = 2; n <= 24; n++) {
      const p = at(n, w, h);
      if (!p) continue;
      assert.ok(p.first.w * p.first.h >= p.cell.w * p.cell.h - 0.01, `${n} in ${w}x${h}`);
      assert.ok(p.first.fig >= p.cell.fig * 0.99, `${n} in ${w}x${h}: his ${p.first.fig}, theirs ${p.cell.fig}`);
    }
  }
});

test("in a card no wider than theirs he stands at their scale, and in every card he shows as tall (#1186)", () => {
  const WORKER = 9 / 16; // a worker's cut-out
  const seen = new Set();
  for (const face of [0.48, 0.502]) { // where his face, and hers, is across the picture
    for (let width = 380; width <= 2500; width += 40) {
      for (let height = 400; height <= 1400; height += 50) {
        for (let n = 2; n <= 12; n++) {
          const p = at(n, width, height, { face });
          if (!p) continue;
          const { first, cell, over } = p;
          // How much of a picture shows: beside the words it stands behind the bar, which hides its foot.
          const shows = (tall, card) => (card.form === "side" || card.form === "broad" ? Math.min(card.h - 42 * card.bar + over, tall) : tall);
          const his = first.art / FIGURE, theirs = cell.fig / WORKER;
          const where = `${n} in ${width}x${height}, ${first.form} beside ${cell.form}`;
          assert.ok(shows(his, first) >= shows(theirs, cell) - 1, `${where}: he shows ${shows(his, first)}, they ${shows(theirs, cell)}`);
          if (p.block[0] > 1) continue;
          assert.ok(his >= theirs - 1, `${where}: he is ${his} tall, they are ${theirs}`);
          seen.add(first.form);
        }
      }
    }
  }
  assert.ok(seen.size > 1, [...seen].join());
});

test("fewer cards are never smaller ones", () => {
  for (const [w, h] of [...FULL, ...HALF, [1224, 670], [2504, 1150]]) {
    let before = Infinity;
    for (let n = 2; n <= 24; n++) {
      const p = at(n, w, h);
      if (!p) {
        before = 0;
        continue;
      }
      assert.ok(before > 0, `${n} cards in ${w}x${h} read where fewer did not`);
      assert.ok(p.cell.w * p.cell.h <= before + 0.01, `${n} cards in ${w}x${h} are larger than ${n - 1}`);
      before = p.cell.w * p.cell.h;
    }
  }
});

test("with no orchestrator the cards are alike where the count allows, and the first takes what is spare where it does not", () => {
  for (const n of [2, 4, 6]) assert.deepEqual(at(n, 1864, 850, { lead: false }).block, [1, 1], `${n}`);
  const five = at(5, 1864, 850, { lead: false });
  assert.equal(five.block[0] * five.block[1], 2);
  assert.equal(five.first.fig, five.cell.fig, "his figure is the others' size");
  assert.equal(five.first.words, five.cell.words, "and his words");
});

test("with no orchestrator cards of one size are laid out one way", () => {
  for (const [w, h] of [...FULL, ...HALF]) {
    for (let n = 1; n <= 24; n++) {
      const p = at(n, w, h, { lead: false });
      if (p && p.block.join() === "1,1") assert.equal(p.first.form, p.cell.form, `${n} cards in ${w}x${h}`);
    }
  }
});

test("a shape may be given (#1089): the cards take it, or none where they would not read", () => {
  const given = at(5, 1864, 850, { shape: { cols: 3, rows: 2, block: [2, 1] } });
  assert.deepEqual(shape(given), [3, 2, "2x1"]);
  assert.equal(at(5, 1864, 850, { shape: { cols: 5, rows: 1, block: [1, 1] } }), null, "five across are too narrow");
  assert.equal(at(5, 1864, 850, { shape: { cols: 3, rows: 2, block: [1, 1] } }), null, "a shape with a hole");
});

test("too many cards, or too small a window: none, and the smaller sizes take over", () => {
  assert.equal(at(24, 1864, 850), null);
  assert.equal(at(3, 889, 300), null);
  assert.equal(at(1, 300, 850), null);
});

test("the smaller sizes fill their grid the same way", () => {
  for (let cols = 1; cols <= 12; cols++) {
    for (let n = 1; n <= 40; n++) {
      const span = leadBlock(n, cols);
      const rows = Math.ceil(n / cols);
      assert.ok(span >= 1 && span <= cols && span + n - 1 === cols * rows, `${n} in ${cols}`);
    }
  }
});
