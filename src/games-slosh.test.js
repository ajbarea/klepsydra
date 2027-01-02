import { test } from "node:test";
import assert from "node:assert/strict";
import { CAVITY, standing } from "./fleet/games/amphora.js";
import { LIQUIDS } from "./fleet/games/liquids.js";
import { Round } from "./fleet/games/rules.js";
import { createScene } from "./fleet/games/scene.js";
import { DOWN, LIFT, SEEN, bow, face, flow, half, level, nudge, offset } from "./fleet/games/surface.js";

/** A canvas that notes each path it fills or strokes, { kind, style, alpha, width, pts, ovals }, those of a canvas that is drawn on it, and each symbol, { kind, box }. Boxes are [left, top, right, bottom]. */
function paper() {
  const drawn = [];
  const canvas = { width: 1000, drawn, get height() { return 600; }, set height(_) { drawn.length = 0; } }; // a new size clears it
  let pts = [];
  let ovals = []; // the box of each
  const own = {
    globalAlpha: 1,
    beginPath: () => { pts = []; ovals = []; },
    moveTo: (...p) => pts.push(p),
    lineTo: (...p) => pts.push(p),
    arc: (x, y, r) => ovals.push([x - r, y - r, x + r, y + r]),
    ellipse: (x, y, w, h) => ovals.push([x - w, y - h, x + w, y + h]),
    fill: () => drawn.push({ kind: "fill", style: g.fillStyle, alpha: g.globalAlpha, pts, ovals }),
    stroke: () => drawn.push({ kind: "stroke", style: g.strokeStyle, alpha: g.globalAlpha, width: g.lineWidth, pts, ovals }),
    drawImage: (from, x, y, w, h) => drawn.push(...(w && w === h ? [{ kind: "symbol", box: [x, y, x + w, y + h] }] : from.drawn ?? [])),
    getTransform: () => ({ a: 1 }),
    createLinearGradient: () => ({ addColorStop() {} }),
    createRadialGradient: () => ({ addColorStop() {} }),
  };
  const g = new Proxy(own, { get: (o, k) => (k in o ? o[k] : () => {}) });
  canvas.getContext = () => g;
  return { canvas, take: () => drawn.splice(0) };
}
globalThis.document ??= { createElement: () => paper().canvas };

/** The game's picture of `jars`, with a round that is played on it and a clock. */
function table(jars, { still = false, marks = false } = {}) {
  const { canvas, take } = paper();
  const scene = createScene(canvas, { still: () => still, marks: () => marks, light: () => false, beat() {} });
  scene.place(jars.length, { x: 0, y: 0, w: 1000, h: 600 }, 1);
  const round = new Round(jars, (e) => scene.event(e));
  scene.show(round);
  let t = 1;
  const frame = () => {
    take();
    const more = scene.frame((t += 1 / 60));
    return { more, drawn: take() };
  };
  /** Frames until none is asked for: how many, and the last. */
  const settle = (most = 600) => {
    for (let n = 1; n <= most; n += 1) {
      const { more, drawn } = frame();
      if (!more) return { n, drawn };
    }
    throw new Error(`it still moves after ${most} frames`);
  };
  return { round, frame, settle };
}
/** The surface of the liquid `c` as it is drawn: its front line, from wall to wall. */
const surfaceOf = (drawn, c, color = "lit") => drawn.find((d) => d.kind === "stroke" && d.style === LIQUIDS[c][color] && d.pts.length > 20)?.pts;
/** How much higher one end of a surface is than the other, in px. */
const tilt = (pts) => Math.abs(pts[0][1] - pts.at(-1)[1]);
/** The most a surface tilts in the next second. */
function rocks(at, c) {
  let most = 0;
  for (let i = 0; i < 60; i += 1) most = Math.max(most, tilt(surfaceOf(at.frame().drawn, c)));
  return most;
}

test("a lift and a put-down each start a small slosh, which settles in about a second, and then nothing is drawn", () => {
  for (const c of LIQUIDS.keys()) {
    const at = table([[c, c], []]);
    at.settle();
    at.round.tap(0);
    const lifted = rocks(at, c);
    assert.ok(at.settle().n <= 45, `${LIQUIDS[c].name}: at rest in 1.75 s`);
    at.round.tap(0);
    const down = rocks(at, c);
    const { drawn } = at.settle();
    assert.ok(lifted > 2 && lifted < 30, `${LIQUIDS[c].name}, lifted: ${lifted} px from wall to wall`);
    assert.ok(down > 2 && down < lifted, `${LIQUIDS[c].name}, put down: a touch less, ${down} px`);
    assert.equal(tilt(surfaceOf(drawn, c)), 0, "level again, to the pixel");
  }
});

test("from one picked jar to another both slosh, and a second tap never stops the first one's", () => {
  const at = table([[0, 0], [4, 4], []]);
  at.settle();
  at.round.tap(0);
  at.settle();
  at.round.tap(1);
  const tilts = [0, 0];
  for (let i = 0; i < 40; i += 1) {
    const { drawn } = at.frame();
    [0, 4].forEach((c, k) => { tilts[k] = Math.max(tilts[k], tilt(surfaceOf(drawn, c))); });
  }
  assert.ok(tilts.every((px) => px > 2), `${tilts}`);
  for (const by of [LIFT, -DOWN]) for (const vel of [3, -3]) { // a push on a surface that moves
    const layers = [{ c: 0, n: 1, vel }];
    nudge(layers, by);
    assert.ok(Math.abs(layers[0].vel) > 3);
  }
  assert.doesNotThrow(() => nudge([], LIFT), "an empty jar has nothing to slosh");
});

test("with reduced motion nothing sloshes, and the next frame is the last", () => {
  const at = table([[0, 1], [1], []], { still: true });
  at.settle();
  at.round.tap(0);
  for (let i = 0; i < 20; i += 1) assert.equal(tilt(surfaceOf(at.frame().drawn, 1)), 0);
  at.round.tap(1);
  assert.ok(at.settle().n <= 20);
});

test("at rest each layer ends, on average, where its units say, before a move and after it", () => {
  const at = table([[0, 1, 2], [3, 3, 3, 4], []]);
  const ends = ({ drawn }, want) => {
    const high = high0(drawn);
    const foot = footOf(drawn);
    for (const [c, units, top] of want) {
      const pts = surfaceOf(drawn, c, top ? "lit" : "deep").slice(1, -1); // between the walls
      const mean = pts.slice(1).reduce((all, [x, y], i) => all + ((y + pts[i][1]) / 2) * (x - pts[i][0]), 0) / (pts.at(-1)[0] - pts[0][0]);
      assert.ok(Math.abs(mean - 0.004 * high - (foot - standing(units) * high)) < 0.002 * high, `${LIQUIDS[c].name} at ${units}: ${mean}`);
    }
  };
  const first = [[2, 3, true], [1, 2, false], [0, 1, false], [4, 4, true], [3, 3, false]];
  ends(at.settle(), first);
  at.round.tap(0);
  at.round.tap(0);
  ends(at.settle(), first);
  at.round.tap(0);
  at.round.tap(2);
  ends(at.settle(), [[2, 1, true], [1, 2, true], [0, 1, false]]);
});
/** The jars' height and foot, from the first jar's outline: its handles and its glaze come first. */
const outline = (drawn) => drawn.find((d) => d.kind === "fill" && d.pts.length > 100).pts.map((p) => p[1]);
const high0 = (drawn) => Math.max(...outline(drawn)) - Math.min(...outline(drawn));
const footOf = (drawn) => Math.max(...outline(drawn));

test("a layer under the top one starts later, moves less and ends with it", () => {
  const layers = [{ c: 3, n: 1 }, { c: 0, n: 1 }, { c: 7, n: 1 }];
  nudge(layers, LIFT);
  const most = [0, 0, 0];
  const when = [0, 0, 0];
  let n = 0;
  while (flow(layers, 0, 0, 1 / 60)) {
    n += 1;
    assert.ok(n < 180, "it settles");
    layers.forEach((l, i) => {
      if (Math.abs(l.lean) > most[i]) [most[i], when[i]] = [Math.abs(l.lean), n];
    });
  }
  assert.ok(most[2] > most[1] && most[1] > most[0] && most[0] > 0, `less and less: ${most}`);
  assert.ok(when[2] < when[1] && when[1] < when[0], `later and later: ${when}`);
  assert.deepEqual(layers.map((l) => [l.lean, l.dip]), [[0, 0], [0, 0], [0, 0]]);
});

test("honey is slow, wine and dew are quick", () => {
  const peak = (c) => {
    const layers = [{ c, n: 1 }];
    nudge(layers, LIFT);
    let n = 0;
    for (let last = -1; Math.abs(layers[0].lean ?? 0) > last; n += 1) {
      last = Math.abs(layers[0].lean ?? 0);
      flow(layers, 0, 0, 1 / 120);
    }
    return n;
  };
  const by = Object.fromEntries(LIQUIDS.map((l, c) => [l.name, peak(c)]));
  assert.ok(by.honey > by.wine * 1.25 && by.honey > by.dew * 1.25, JSON.stringify(by));
});

test("a dent holds no more than the surface had: what sinks in the middle climbs at the wall, and a level one is level", () => {
  for (const u of [-0.22, -0.1, 0, 0.1, 0.22]) assert.equal(offset({}, u) + 0, 0);
  assert.ok(offset({ dip: 1 }, 0) > 0 && offset({ dip: 1 }, 0.22) < 0 && offset({ dip: 1 }, -0.22) < 0);
  const layers = [{ c: 0, n: 1, lean: 0.5, dip: 0.2, vel: 1, fall: 1 }];
  level(layers);
  assert.equal(offset(layers[0], 0.2), 0);
});

test("the oval of a surface is thin and stays inside the jar at every height", () => {
  for (const [w, v] of CAVITY.slice(0, CAVITY.length / 2)) {
    assert.ok(Math.abs(half(v) - w) < 0.004, `the wall at ${v}`);
    assert.ok(bow(0, v) <= SEEN * w + 1e-3);
    assert.ok(bow(w * 1.02, v) < 0.003, "it ends at the wall");
  }
  assert.equal(half(0.01), 0);
  assert.equal(half(1.2), 0);
  // A symbol is a tenth of the jar high and stands in the middle of its unit: the line above it bows down to less than where it begins.
  for (const u of [0, 1, 2, 3]) {
    const [low, up] = [standing(u), standing(u + 1)];
    assert.ok((up - low) / 2 - 0.05 > bow(0, up) - face(half(up)) + 0.004, `unit ${u + 1}: ${(up - low) / 2 - 0.05} of room`);
  }
});

const meet = (a, b) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];
/** What moves in front of a jar or in it: a bubble, a ring, the glint, a drop, or the stream, whose line has 15 points. */
function moving({ kind, pts, ovals, width, style }, c) {
  if (kind === "symbol") return [];
  const stream = kind === "stroke" && pts.length === 15 && [LIQUIDS[c].color, LIQUIDS[c].lit].includes(style);
  return stream ? pts.map(([x, y]) => [x - width / 2, y - width / 2, x + width / 2, y + width / 2]) : ovals;
}
test("at no moment of a pour is anything that moves drawn over a symbol, and no bubble touches one", (t) => {
  let seed = 7;
  t.mock.method(Math, "random", () => (seed = (seed * 16807) % 2147483647) / 2147483647);
  const seen = { symbols: 0, bubbles: 0, drops: 0 };
  for (const c of LIQUIDS.keys()) for (const jars of [[[c, c], [c]], [[c, c, c], []], [[(c + 1) % 8, c], [c, c]]]) {
    const at = table(jars, { marks: true });
    at.settle();
    at.round.tap(0);
    at.round.tap(1);
    for (let n = 0, more = true; more; n += 1) {
      const got = at.frame();
      more = got.more;
      const where = `${LIQUIDS[c].name}, ${JSON.stringify(jars)}, frame ${n}`;
      got.drawn.forEach((mark, i) => {
        if (mark.kind !== "symbol") return;
        seen.symbols += 1;
        for (const d of got.drawn.slice(i + 1)) assert.ok(!moving(d, c).some((box) => meet(box, mark.box)), `over a symbol: ${where}`);
      });
      const bubbles = got.drawn.filter((d) => d.kind === "stroke" && d.ovals.length === 1 && d.style === LIQUIDS[c].lit);
      seen.bubbles += bubbles.length;
      seen.drops += got.drawn.filter((d) => d.kind === "fill" && d.ovals.length === 1 && d.style === LIQUIDS[c].color).length;
      for (const b of bubbles) for (const m of got.drawn) if (m.kind === "symbol") assert.ok(!meet(b.ovals[0], m.box), `a bubble on a symbol: ${where}`);
    }
  }
  assert.ok(seen.symbols > 1000 && seen.bubbles > 200 && seen.drops > 200, JSON.stringify(seen));
});
