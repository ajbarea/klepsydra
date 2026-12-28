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

test("a card wider than theirs, or alone, shows all of him as it did: his form, his column and his picture (#1186)", () => {
  const FRAMES = 12; // his double frame, both sides
  for (const [n, w, h, form, fig, words] of [[1, 800, 860, "upright", 397.3, 1.1], [1, 861, 980, "pair", 424.5, 2.05], [1, 700, 1100, "upright", 531.7, 1.4], [5, 961, 980, "side", 251.1, 1], [3, 1340, 980, "broad", 397.5, 1.4]]) {
    const p = at(n, w, h, { face: 0.48 });
    assert.ok(n === 1 || p.block[0] > 1, `${n} in ${w}x${h}: ${p.block}`);
    assert.equal(p.first.form, form, `${n} in ${w}x${h}`);
    assert.ok(Math.abs(p.first.fig - fig) < 0.1, `${n} in ${w}x${h}: his column was ${fig}, not ${p.first.fig}`);
    assert.ok(Math.abs(p.first.words - words) < 0.01, `${n} in ${w}x${h}: his words were ${words}, not ${p.first.words}`);
    assert.ok(p.first.art >= p.first.fig && p.first.art <= p.first.fig + FRAMES, `${n} in ${w}x${h}: ${p.first.art} in ${p.first.fig}`);
  }
});

test("his larger picture never costs his words their size: they stay near the workers', or as they were (#1186)", () => {
  for (const [w, h] of [[1864, 850], [2526, 980], [2600, 1015], [2119, 1225], [2504, 1150], [1420, 850]]) {
    for (let n = 2; n <= 9; n++) {
      const p = at(n, w, h, { face: 0.48 });
      if (!p) continue;
      const was = at(n, w, h, { face: 0 }).first.words;
      if (p.first.form === "upright") continue; // below
      assert.ok(p.first.words >= Math.min(p.cell.words, was) * 0.88, `${n} in ${w}x${h}, ${p.first.form}: ${p.first.words}, theirs ${p.cell.words}, before ${was}`);
    }
  }
});

test("under his words in a narrow card he is as large as they are, and his words pay for it, never by more than a third (#1186)", () => {
  let seen = 0;
  for (let n = 2; n <= 9; n++) {
    for (let w = 860; w <= 2600; w += 20) {
      for (let h = 700; h <= 1400; h += 20) {
        const p = at(n, w, h, { face: 0.48 });
        if (p?.first.form !== "upright") continue;
        seen++;
        assert.ok(p.first.words >= Math.max(1, p.cell.words * 0.66), `${n} in ${w}x${h}: ${p.first.words}, theirs ${p.cell.words}`);
      }
    }
  }
  assert.ok(seen > 100, `${seen} rooms`);
});

test("as a window's lower edge is dragged his layout never goes back and forth (#1186)", () => {
  const back = [];
  for (const [n, rooms] of [889, 1680, 1864, 2504, 3384, 3784].flatMap((w) => [2, 3, 4, 5, 6].map((n) => [n, (v) => [w, v]]))) {
    const seen = {}; // his layouts in each shape of the wall, which has its own turns
    for (let v = 700; v <= 1400; v++) {
      const p = at(n, ...rooms(v), { face: 0.48 });
      if (!p) continue;
      const his = (seen[`${p.cols}, ${p.block}`] ??= []);
      if (p.first.form !== his.at(-1)) his.push(p.first.form);
    }
    for (const his of Object.values(seen)) if (new Set(his).size !== his.length) back.push([n, rooms(0), his]);
  }
  assert.deepEqual(back, []);
});

test("as a window's side edge is dragged his layout changes a few times, never at each pixel (#1186)", () => {
  for (const h of [820, 1174, 1230, 1324, 1400]) {
    for (let n = 2; n <= 6; n++) {
      const seen = {};
      for (let w = 860; w <= 3800; w++) {
        const p = at(n, w, h, { face: 0.48 });
        if (!p) continue;
        const his = (seen[`${p.cols}, ${p.block}`] ??= []);
        if (p.first.form !== his.at(-1)) his.push(p.first.form);
      }
      for (const his of Object.values(seen)) assert.ok(his.length <= 6, `${n}, ${h} high: ${his.length} layouts, ${his.slice(0, 9)}`);
    }
  }
});

test("what shows of him is reckoned as it is drawn: beside his words up to the bar, under them a little more than theirs (#1186)", () => {
  const seen = { broad: 0, side: 0, upright: 0 };
  for (let w = 700; w <= 3800; w += 50) {
    for (let h = 700; h <= 1500; h += 50) {
      for (const n of [2, 3, 4]) {
        const p = at(n, w, h, { face: 0.48 });
        if (!p) continue;
        const { first, cell, over } = p;
        const where = `${n} in ${w}x${h}, ${first.form}`;
        if (first.form === "side" || first.form === "broad") {
          const drawn = Math.min(first.art / FIGURE, first.h - 42 * first.bar + over);
          assert.ok(Math.abs(first.high - drawn) < 0.01, `${where}: ${first.high}, drawn ${drawn}`);
          seen[first.form]++;
        } else if (n === 2 && first.form === "upright" && cell.form === "upright" && w <= 1300 && h >= 900) {
          assert.ok(first.art / FIGURE > cell.fig / (9 / 16) + 3, `${where}: a little more than theirs, which the bar's edge takes`);
          seen.upright++;
        }
      }
    }
  }
  assert.ok(Object.values(seen).every((n) => n > 5), JSON.stringify(seen));
});

test("on a very wide window his larger picture never takes the room his words need, which would shrink the whole wall (#1186)", () => {
  let seen = 0;
  for (const w of [1864, 2504, 3384, 3784]) {
    for (let h = 700; h <= 1400; h += 2) {
      for (const n of [2, 3, 4]) {
        const p = at(n, w, h, { face: 0.48 });
        if (!p) continue;
        seen++;
        assert.ok(p.first.holds(0.8, Math.ceil), `${n} in ${w}x${h}: ${p.first.form}`);
      }
    }
  }
  assert.ok(seen > 3000, `${seen} rooms`);
});

test("where his picture runs past its column no line is drawn at it, and it shows all that theirs do (#1186)", () => {
  const three = at(3, 1864, 850, { face: 0.48 }).first, alone = at(1, 861, 980, { face: 0.48 }).first;
  assert.deepEqual([three.form, three.past, alone.form, alone.past], ["pair", true, "pair", false]);
  const { first, cell } = at(2, 1644, 1155, { face: 0.502 });
  assert.ok(first.art / FIGURE > cell.fig / (9 / 16) + 1, "a little more than theirs, which the bar's edge takes");
});

test("his whole head stays in his column, and he stands no further out of the card than 20 px (#1186)", () => {
  let past = 0;
  for (const face of [0.33, 0.48, 0.502]) {
    for (let w = 380; w <= 2600; w += 60) {
      for (let h = 420; h <= 1400; h += 70) {
        for (let n = 1; n <= 9; n++) {
          const f = at(n, w, h, { face })?.first;
          if (!f || f.form === "upright") continue; // there the picture stands in the middle of the card
          const where = `${n} in ${w}x${h}, ${f.form}, face at ${face}`;
          assert.ok(f.out <= 20.01, `${where}: ${f.out} out`);
          assert.ok(f.art * (face + 0.1) - f.out <= f.fig - 7.99, `${where}: his head ends at ${f.art * (face + 0.1) - f.out} of ${f.fig}`);
          if (f.art > f.fig) past++;
        }
      }
    }
  }
  assert.ok(past > 100, `${past} pictures run past their column`);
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
