import { test } from "node:test";
import assert from "node:assert/strict";
import { CAVITY, standing } from "./fleet/games/amphora.js";
import { LIQUIDS } from "./fleet/games/liquids.js";
import { Round } from "./fleet/games/rules.js";
import { createScene } from "./fleet/games/scene.js";
import { DOWN, LIFT, SEEN, bow, face, flow, half, level, nudge, offset } from "./fleet/games/surface.js";

/**
 * A canvas that notes each path it fills or strokes, { kind, style, alpha, width, pts, ovals, clip }, those of a canvas that is
 * drawn on it, and each symbol, { kind, box, of }. Boxes are [left, top, right, bottom]. `direct` are the paths of its own.
 */
let made = 0; // paths on any canvas
function paper() {
  const drawn = [];
  const direct = [];
  const canvas = { width: 1000, drawn, direct, get height() { return 600; }, set height(_) { // a new size clears it
    drawn.length = 0;
    clip = null;
    Object.assign(own, FRESH);
  } };
  let pts = [];
  let ovals = []; // the box of each
  let clip = null;
  const saved = [];
  const note = (d) => {
    drawn.push({ ...d, alpha: g.globalAlpha, clip });
    direct.push(drawn.at(-1));
    made += 1;
  };
  const shades = () => {
    const stops = [];
    return { stops, addColorStop: (...stop) => stops.push(stop) };
  };
  const FRESH = { globalAlpha: 1, fillStyle: "", strokeStyle: "", lineWidth: 1, lineCap: "butt", lineJoin: "miter" };
  const own = {
    ...FRESH,
    save: () => saved.push([clip, Object.fromEntries(Object.keys(FRESH).map((k) => [k, own[k]]))]),
    restore: () => {
      const [was, all] = saved.pop();
      clip = was;
      Object.assign(own, all);
    },
    clip: () => { clip = pts; },
    beginPath: () => { pts = []; ovals = []; },
    moveTo: (...p) => pts.push(p),
    lineTo: (...p) => pts.push(p),
    arc: (x, y, r) => ovals.push([x - r, y - r, x + r, y + r]),
    ellipse: (x, y, w, h) => ovals.push([x - w, y - h, x + w, y + h]),
    fill: () => note({ kind: "fill", style: g.fillStyle, pts, ovals }),
    fillRect: (x, y, w, h) => note({ kind: "rect", style: g.fillStyle, pts: [], ovals: [[x, y, x + w, y + h]] }),
    stroke: () => note({ kind: "stroke", style: g.strokeStyle, width: g.lineWidth, caps: g.lineCap, joins: g.lineJoin, pts, ovals }),
    drawImage: (from, x, y, w, h) => drawn.push(...(w && w === h ? [{ kind: "symbol", box: [x, y, x + w, y + h], alpha: g.globalAlpha, clip, of: from.drawn }] : [...(w ? [{ kind: "scaled", width: from.width / w }] : []), ...(from.drawn ?? [])])),
    getTransform: () => ({ a: 1 }),
    createLinearGradient: shades,
    createRadialGradient: shades,
  };
  const g = new Proxy(own, { get: (o, k) => (k in o ? o[k] : () => {}) });
  canvas.getContext = () => g;
  return { canvas, take: () => ({ direct: direct.splice(0), drawn: drawn.splice(0) }) };
}
globalThis.document ??= { createElement: () => paper().canvas };

/** The game's picture of `jars`, with a round that is played on it, and a clock and a chance of its own, so that two play alike. */
function table(jars, { still = false, marks = false, light = false, w = 1000, h = 600, seed = 7 } = {}) {
  const { canvas, take } = paper();
  const now = { marks, light };
  const scene = createScene(canvas, { still: () => still, marks: () => now.marks, light: () => now.light, beat() {} });
  const sized = (wide, high) => scene.place(jars.length, { x: 0, y: 0, w: wide, h: high }, 1);
  sized(w, h);
  const round = new Round(jars, (e) => scene.event(e.solved ? { ...e, best: true, medal: "olympian" } : e));
  scene.show(round);
  let t = 1;
  const chance = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const frame = () => {
    take();
    const real = Math.random;
    Math.random = chance;
    try {
      return { more: scene.frame((t += 1 / 60)), ...take() };
    } finally {
      Math.random = real;
    }
  };
  /** Frames until none is asked for: how many, and the last. */
  const settle = (most = 600) => {
    for (let n = 1; n <= most; n += 1) {
      const { more, drawn } = frame();
      if (!more) return { n, drawn };
    }
    throw new Error(`it still moves after ${most} frames`);
  };
  const from = (at, chosen) => { [t, seed] = [at, chosen]; };
  return { round, scene, now, sized, frame, settle, from };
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
    assert.ok(at.settle().n <= 6, `${LIQUIDS[c].name}: at rest in 1.1 s`);
    at.round.tap(0);
    const down = rocks(at, c);
    const { n, drawn } = at.settle();
    assert.ok(n <= 6, `${LIQUIDS[c].name}: and again`);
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
  for (const l of [{ lean: 1.1 }, { dip: 1.1 }, { lean: -1.1, dip: -1.1 }]) for (const wide of [0.1, 0.3, 0.45]) { // a jar that lies has a surface twice as wide
    assert.ok(Math.abs(offset(l, wide, wide)) <= Math.abs(offset(l, 0.22)) + 1e-9, `${JSON.stringify(l)}, ${wide}`);
  }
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
  if (!["fill", "stroke"].includes(kind)) return [];
  const stream = kind === "stroke" && pts.length === 15 && [LIQUIDS[c].color, LIQUIDS[c].lit].includes(style);
  return stream ? pts.map(([x, y]) => [x - width / 2, y - width / 2, x + width / 2, y + width / 2]) : ovals;
}
test("at no moment of a pour is anything that moves drawn over a symbol, and no bubble touches one", () => {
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

const ALL = [...LIQUIDS.keys()];
const ROOM = CAVITY.length;
const alike = (a, b) => a.length === b.length && a.every((v, i) => (Array.isArray(v) && Array.isArray(b[i]) ? alike(v, b[i]) : v === b[i]));
/** The same is drawn, in the same order; if not, what differs first. */
function same(a, b, words) {
  const i = a.findIndex((d, k) => {
    const o = b[k];
    return !o || d.kind !== o.kind || d.alpha !== o.alpha || d.width !== o.width || d.of !== o.of || d.caps !== o.caps || d.joins !== o.joins
      || !alike([d.style?.stops ?? d.style], [o.style?.stops ?? o.style]) || !["pts", "ovals", "box", "clip"].every((k) => d[k] === o[k] || alike(d[k] ?? [], o[k] ?? []));
  });
  assert.ok(i < 0 && a.length === b.length, `${words}: ${a.length} and ${b.length} drawn, and at ${i} ${JSON.stringify(a[i])?.slice(0, 300)} is not ${JSON.stringify(b[i])?.slice(0, 300)}`);
}
/** Play `taps` on `at`, each `gap` frames after the last, then until all is at rest; `each(frame, n)` sees every frame. */
function play(at, taps, each = () => {}, gap = 1) {
  let n = 0;
  for (const i of taps) {
    at.round.tap(i);
    for (let k = 0; k < gap; k += 1) each(at.frame(), (n += 1));
  }
  for (let more = true; more; each(at.last, (n += 1))) {
    at.last = at.frame();
    more = at.last.more;
    assert.ok(n < 900, "it comes to rest");
  }
}

test("the last picture is that of a board at rest: one more frame draws the very same", () => {
  for (const c of ALL) for (const [seed, still] of [[7, false], [11, false], [7, true]]) {
    const d = (c + 1) % 8;
    for (const [jars, ...taps] of [[[[c, c], [c], [], [d]], 0, 1], [[[c, c], [c], [], [d]], 0, 0], [[[c, c], [d], [c]], 0, 1, 1], [[[c, c, c], [d], [c]], 2, 0], [[[c, c, c], [c]], 1, 0]]) {
      const at = table(jars, { marks: true, seed, still });
      play(at, taps);
      const again = at.frame();
      same(again.drawn, at.last.drawn, `${LIQUIDS[c].name}, ${JSON.stringify(jars)}, ${taps}`);
      assert.equal(again.more, false);
    }
  }
});

test("a kept picture is what would be drawn now, at every moment of a round and its show", () => {
  const jars = [[0, 0, 0], [0], [3, 3, 3, 3], [5, 5], [5, 5]];
  const taps = [3, 3, 2, 2, 1, 0, 3, 4];
  const [kept, anew] = [table(jars, { marks: true }), table(jars, { marks: true })];
  const both = (words) => {
    anew.scene.repaint();
    const [a, b] = [kept.frame(), anew.frame()];
    same(a.drawn, b.drawn, words);
    return a.more || b.more;
  };
  const rest = (words) => { for (let n = 0; both(`${words}, frame ${n}`); n += 1) assert.ok(n < 900); both(`${words}, at rest`); };
  rest("dealt");
  for (const marks of [false, true]) {
    kept.now.marks = anew.now.marks = marks;
    rest(`symbols ${marks}`);
  }
  for (const i of taps) {
    kept.round.tap(i);
    anew.round.tap(i);
    rest(`after a tap on jar ${i}`);
  }
  assert.ok(kept.round.solved);
  for (const [of, best] of [[1, false], [6, false], [6, true]]) { // solved boards one after the other: another sign on each jar
    for (const at of [kept, anew]) at.scene.show({ jars: jars.map((_, i) => (i < 3 ? [of, of, of, of] : [])), picked: -1, solved: true }, best);
    rest(`${LIQUIDS[of].name}, in the fewest pours ${best}`);
  }
});

test("another palette and another size leave no picture of the last", () => {
  const jars = [[0, 2, 2], [2], [5]];
  const together = (a, b, words) => {
    for (const at of [a, b]) at.from(50, 9);
    const taps = [0, 1];
    for (let n = 0; n < 150; n += 1) {
      if (n === 2 || n === 60) for (const at of [a, b]) at.round.tap(taps[n === 2 ? 0 : 1]);
      same(a.frame().drawn, b.frame().drawn, `${words}, frame ${n}`);
    }
  };
  const seen = (options) => {
    const at = table(jars, { marks: true, ...options });
    play(at, [0, 1, 1, 0]); // every jar has its pictures
    at.round.restart?.();
    at.scene.show(new Round(jars, () => {}));
    at.settle();
    return at;
  };
  const turned = seen({});
  turned.now.light = true;
  turned.scene.repaint();
  const moved = seen({});
  moved.sized(700, 420);
  for (const [at, options, words] of [[turned, { light: true }, "light"], [moved, { w: 700, h: 420 }, "smaller"]]) {
    const other = table(jars, { marks: true, ...options });
    other.settle();
    const round = new Round(jars, (e) => at.scene.event(e));
    at.scene.show(round);
    at.round = round;
    at.settle();
    together(at, other, words);
  }
});

test("a jar at rest comes from its picture, and the clay of one that only stands does too", () => {
  const clay = ({ direct }) => direct.filter((d) => d.kind === "stroke" && d.pts.length > 100).length; // a jar's outline
  const at = table([[0, 0], [0], [1, 2], [3], []], { marks: true });
  at.settle();
  const before = made;
  assert.equal(at.frame().direct.length, 0, "nothing is drawn anew at rest");
  assert.equal(made, before, "nor on a picture");
  at.round.tap(0);
  for (let n = 0; n < 30; n += 1) assert.ok(clay(at.frame()) <= 1, "only the one that is lifted");
  at.round.tap(1);
  for (let n = 0; n < 90; n += 1) assert.ok(clay(at.frame()) <= 1, "only the one that pours");
});

test("liquids, and the symbols of a jar that is carried, are cut off at the wall", () => {
  const [low, high] = [0, 3];
  const at = table([[low, high], [high], []], { marks: true });
  const count = { fills: 0, carried: 0 };
  play(at, [0, 1], ({ drawn }) => {
    let room = null;
    for (const d of drawn) {
      if (d.kind === "fill" && d.pts.length === ROOM) room = d.pts; // the dark inside comes before what is in it
      if (d.kind === "fill" && d.pts.length > 20 && d.pts.length < ROOM && [low, high].some((c) => d.style === LIQUIDS[c].color)) {
        count.fills += 1;
        assert.deepEqual(d.clip, room);
      }
      if (d.kind === "symbol" && Math.abs(room[0][1] - room.at(-1)[1]) > 1) {
        count.carried += 1;
        assert.deepEqual(d.clip, room);
      }
    }
  });
  assert.ok(count.fills > 150 && count.carried > 20, JSON.stringify(count));
});

test("no push is too much for a surface: however often and hard, it keeps to its bounds", () => {
  for (const c of ALL) {
    const layers = [{ c, n: 1 }, { c: (c + 3) % 8, n: 1 }];
    for (let n = 0; n < 20; n += 1) nudge(layers, LIFT);
    assert.ok(Math.abs(layers[1].vel) <= 9, `${layers[1].vel}`);
    for (let n = 0; n < 200; n += 1) {
      flow(layers, n % 40 < 20 ? 40 : -40, 1, 1 / 20);
      for (const l of layers) assert.ok(Math.abs(l.lean) <= 1.1 && Math.abs(l.dip) <= 1.1, `${l.lean} ${l.dip}`);
    }
  }
});

test("the last move of a surface, to level, is too small to see", () => {
  for (const c of ALL) for (const push of [LIFT, -DOWN]) {
    const layers = [{ c, n: 1 }, { c: (c + 3) % 8, n: 1 }];
    nudge(layers, push);
    let last = 0;
    for (;;) {
      const ends = layers.flatMap((l) => [-0.22, 0, 0.22].map((u) => Math.abs(offset(l, u))));
      if (!flow(layers, 0, 0, 1 / 60)) break;
      last = Math.max(...ends);
    }
    assert.ok(last < 0.002, `${LIQUIDS[c].name}: ${last} of the jar's height`);
  }
});

test("the top of a liquid is seen as an oval of its own color with a glint on it, and only the top", () => {
  for (const c of ALL) {
    const d = (c + 1) % 8;
    const at = table([[d, c], []]);
    const { drawn } = at.settle();
    const line = surfaceOf(drawn, c).slice(1, -1);
    const ovals = drawn.filter((o) => o.kind === "fill" && o.pts.length === 2 * line.length && String(o.style).startsWith("rgb("));
    assert.equal(ovals.length, 1, LIQUIDS[c].name);
    const [xs, ys] = [0, 1].map((k) => ovals[0].pts.map((p) => p[k]));
    const [wide, deep] = [xs, ys].map((v) => Math.max(...v) - Math.min(...v));
    assert.ok(Math.abs(deep / wide - SEEN) < 0.02, `${deep / wide}`);
    const half = (k) => (Number.parseInt(LIQUIDS[c].color.slice(k, k + 2), 16) + Number.parseInt(LIQUIDS[c].lit.slice(k, k + 2), 16)) / 2;
    assert.deepEqual(ovals[0].style.match(/\d+/g).map(Number), [1, 3, 5].map((k) => Math.round(half(k))));
    const glints = drawn.filter((o) => o.kind === "fill" && o.ovals.length === 1 && Math.abs(o.alpha - LIQUIDS[c].gloss * 0.8) < 1e-9);
    assert.equal(glints.length, 1, `${LIQUIDS[c].name}: a glint`);
    const [l, t, r, b] = glints[0].ovals[0];
    assert.ok(l > Math.min(...xs) && r < Math.max(...xs) && t > Math.min(...ys) && b < Math.max(...ys), "inside the oval");
  }
});

test("the top never changes its color at once: what runs out lets the one beneath show through", () => {
  const top = (c) => `rgb(${[1, 3, 5].map((k) => Math.round((Number.parseInt(LIQUIDS[c].color.slice(k, k + 2), 16) + Number.parseInt(LIQUIDS[c].lit.slice(k, k + 2), 16)) / 2)).join()})`;
  for (const jars of [[[2, 5], []], [[2, 5, 5], [5]], [[4, 2, 5], []]]) { // 5 leaves 2
    const shown = [];
    const line = [];
    play(table(jars), [0, 1], ({ drawn }) => {
      shown.push(Math.max(0, ...drawn.filter((d) => d.kind === "fill" && d.pts.length === 42 && d.style.replaceAll(" ", "") === top(2)).map((d) => d.alpha)));
      line.push(Math.max(0, ...drawn.filter((d) => d.kind === "stroke" && d.pts.length === 23 && d.style === LIQUIDS[2].lit).map((d) => d.alpha)));
    });
    for (const seen of [shown, line]) {
      const steps = seen.slice(1).map((v, i) => Math.abs(v - seen[i]));
      assert.ok(Math.max(...seen) === 1 && Math.min(...seen) === 0, `${seen}`);
      assert.ok(Math.max(...steps) < 0.4, `${Math.max(...steps)}: ${seen.filter((v) => v > 0 && v < 1)}`);
    }
  }
});

test("the line between two layers keeps its width and its darkness", () => {
  for (const c of ALL) {
    const at = table([[c, (c + 3) % 8], []]);
    const { drawn } = at.settle();
    const high = high0(drawn);
    const i = drawn.findIndex((d) => d.kind === "stroke" && d.style === LIQUIDS[c].deep && d.pts.length > 20);
    assert.ok(Math.abs(drawn[i].width / high - 0.008) < 1e-4 && drawn[i].alpha === 1, `${LIQUIDS[c].name}: ${drawn[i].width / high}`);
    const dark = drawn[i + 1];
    assert.ok(dark.kind === "stroke" && dark.pts === drawn[i].pts && dark.width === drawn[i].width && dark.alpha === 0.3, "and darker by a stroke over it");
  }
});

test("the stream and its drops come first, then the symbols of the jar they fall into", () => {
  for (const c of ALL) {
    const at = table([[c, c, c], [c]], { marks: true });
    let seen = 0;
    play(at, [0, 1], ({ drawn }) => {
      const stream = drawn.findLastIndex((d) => d.kind === "stroke" && d.pts.length === 15 && d.style === LIQUIDS[c].lit);
      if (stream < 0) return;
      const drop = drawn.findLastIndex((d) => d.kind === "fill" && d.ovals.length === 1 && d.style === LIQUIDS[c].color);
      seen += 1;
      assert.ok(drawn.findIndex((d) => d.kind === "symbol") > Math.max(stream, drop), LIQUIDS[c].name);
    });
    assert.ok(seen > 10, `${seen}`);
  }
});

/** How far `p` is from the outline `poly`. */
function off([x, y], poly) {
  return Math.min(...poly.map(([ax, ay], i) => {
    const [bx, by] = poly[(i + 1) % poly.length];
    const long = (bx - ax) ** 2 + (by - ay) ** 2;
    const k = long ? Math.max(0, Math.min(1, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / long)) : 0;
    return Math.hypot(ax + k * (bx - ax) - x, ay + k * (by - ay) - y);
  }));
}
/** How high the surface with this `oval` is at `x`, past its ends too: it is a parabola, and halfway between the oval's near and far edge. */
function onward(oval, x) {
  const at = [0, 10, 20].map((i) => [oval[i][0], (oval[i][1] + oval[41 - i][1]) / 2]);
  return at.reduce((y, [xi, yi], i) => y + yi * at.reduce((k, [xj], j) => (i === j ? k : k * (x - xj) / (xi - xj)), 1), 0);
}
test("every surface ends at the wall, in a jar that stands, rocks, or is tipped as far as it goes", () => {
  const boards = [[[5, 0, 2], [2, 2], [3, 3, 3, 1]], [[3, 3], [], []], [[0], [], [1]], [[7, 7, 7], [], [2]], [[1, 4, 6, 6], [6], []], [[2, 7, 2, 7], [7, 7], [0]], [[3, 5, 5, 5], [], [1]]];
  let tipped = 0;
  let rise = 0; // the most one end stands over the other in a tipped jar
  let bent = 0; // the most the line turns off on its way on behind the wall
  for (const jars of boards) for (const [gap, ...order] of [[1, 0, 1], [25, 0, 1], [9, 1, 1, 0, 1], [1, 0, 2, 0, 1], [9, 0, 2, 0, 1]]) {
    const at = table(jars);
    const { drawn } = at.settle();
    const high = high0(drawn);
    play(at, order, (frame, n) => {
      let room = null;
      let oval = null; // the top of the liquid in it
      for (const d of frame.drawn) {
        if (d.kind === "fill" && d.pts.length === ROOM) [room, oval] = [d.pts, null];
        if (d.kind === "fill" && d.pts.length === 42) oval = d.pts;
        if (d.kind !== "stroke" || d.pts.length !== 23 || !room) continue;
        if (Math.abs(room[0][1] - room.at(-1)[1]) > 0.05 * high) {
          tipped += 1;
          rise = Math.max(rise, Math.abs(d.pts[1][1] - d.pts.at(-2)[1]) / high);
          if (oval) for (const end of [d.pts[0], d.pts.at(-1)]) bent = Math.max(bent, Math.abs(onward(oval, end[0]) + 0.004 * high - end[1]) / high); // the line is drawn that much under its surface
          oval = null; // the line under it belongs to the next liquid
        }
        for (const [x, y] of [d.pts[1], d.pts.at(-2)]) { // the line is drawn a little under its surface, and in the open mouth its oval is not quite closed
          const far = off([x, y - 0.004 * high], room) / high;
          assert.ok(far < 0.006, `${JSON.stringify(jars)}, ${order}, frame ${n}: ${far} of the jar's height from the wall`);
        }
      }
    }, gap);
  }
  assert.ok(tipped > 1000, `${tipped}`);
  assert.ok(bent < 1e-6, `the liquid goes on behind the wall as it runs in front of it: ${bent}`);
  assert.ok(rise > 0.02 && rise < 0.06, `it rocks there, and no further than in a jar that stands: ${rise}`);
});
