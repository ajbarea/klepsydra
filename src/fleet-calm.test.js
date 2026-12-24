// The calm Streams view's sizes and words (#1016): how rows share the window,
// which density Auto shows, and what may speak at the now edge.
import test from "node:test";
import assert from "node:assert/strict";
import { axisLabels, CANAL, edgeTag, gateSize, LONG_QUEUE_S, SIZES, shareRoom, streamRows, streamsDensity } from "./fleet/calm.js";

const river = (h, min) => ({ kind: "river", h, min });
const total = (rows) => rows.reduce((a, r) => a + r.h, 0);

test("rows share the room by one scale, each held at its least", () => {
  const rows = [{ h: 30 }, river(80, 40), river(80, 40), river(40, 28)];
  shareRoom(rows, 130);
  assert.deepEqual(rows.map((r) => r.h), [30, 40, 40, 28], "past the least they stop shrinking: the band scrolls");
  const roomy = [{ h: 30 }, river(80, 40), river(80, 40), river(40, 28)];
  shareRoom(roomy, 230);
  assert.deepEqual(roomy.map((r) => r.h), [30, 80, 80, 40]);
  const wide = [river(80, 40)];
  shareRoom(wide, 5000);
  assert.equal(wide[0].h, 116, "a row grows to 1.45 times its size, never past");
  // A row with a limit of its own holds there and the others take what it leaves.
  const tall = [{ ...river(40, 28), max: 50 }, { ...river(80, 40), max: 400 }];
  shareRoom(tall, 300);
  assert.deepEqual(tall.map((r) => r.h), [50, 250]);
  // Rows at both ends at once: the room is still shared to the pixel.
  const both = [{ ...river(100, 90), max: 100 }, { ...river(100, 10), max: 110 }, { ...river(100, 10), max: 400 }];
  shareRoom(both, 240);
  assert.deepEqual(both.map((r) => r.h), [90, 75, 75]);
  // One row at its least leaves the others the rest, and never more than there is.
  const mixed = [river(100, 90), river(100, 20)];
  shareRoom(mixed, 150);
  assert.deepEqual(mixed.map((r) => r.h), [90, 60]);
});

test("a row's water never reaches its name: every least height leaves a strip for the name and water under it", () => {
  for (const [name, size] of Object.entries(SIZES)) {
    for (const kind of ["orchestrator", "river", "still", "headless"]) {
      const [base, min] = size[kind];
      assert.ok(base >= min, `${name} ${kind}`);
      assert.ok(min >= 24, `${name} ${kind}: its face is a target of at least 24 px`);
      assert.ok(min - size.strip >= 12, `${name} ${kind}: water under the name`);
    }
    // At its usual size a finished stream's water is as tall as a small chart still read well (Heer et al. 2009: 24 px).
    assert.ok(size.still[0] - size.strip >= 24, name);
    assert.ok(size.still[0] < size.river[0] / 1.8, `${name}: a finished stream is thin beside a live one`);
  }
  for (const kind of ["orchestrator", "river", "still", "headless"]) assert.ok(SIZES.comfortable[kind][1] > SIZES.compact[kind][1], kind);
});

test("the lock is a slim canal until someone queues, and rises with the queue to a limit", () => {
  const { strip } = SIZES.compact;
  const slim = gateSize(strip, 0);
  assert.ok(slim <= 40, String(slim));
  assert.ok(gateSize(strip, 1) > slim);
  assert.ok(gateSize(strip, 3) > gateSize(strip, 1));
  assert.equal(gateSize(strip, 50), gateSize(strip, 200), "a long queue never pushes the streams off the page");
  assert.ok(gateSize(strip, 200) <= slim + 40);
  assert.equal(gateSize(strip, 3, 44), 44, "a finger tall on the phone, and no taller");
  assert.ok(44 - SIZES.comfortable.strip - CANAL.top > 0, "with room for its flood");
  assert.ok(CANAL.foot < CANAL.top);
});

test("on a touch screen every row that takes a tap is a finger tall, and Auto counts it so", () => {
  const day = { orch: true, open: 2, ended: 8, queued: 0 };
  for (const density of ["compact", "comfortable"]) {
    const taps = streamRows(day, density, 44).filter((r) => r.kind !== "axis" && r.kind !== "gap");
    assert.ok(taps.every((r) => r.h >= 44 && (r.min ?? r.h) >= 44), density);
    assert.equal(taps.length, 13, density);
  }
  const bare = streamRows(day, "comfortable").reduce((a, r) => a + (r.min ?? r.h), 0);
  assert.equal(streamsDensity("auto", "comfortable", bare, day), "comfortable");
  assert.equal(streamsDensity("auto", "comfortable", bare, day, 44), "compact", "what fits a pointer does not fit fingers");
});

const need = (counts, density) => total(streamRows(counts, density).map((r) => ({ h: r.min ?? r.h })));

test("Auto shows comfortable streams while every row fits at that size, else compact", () => {
  const counts = { orch: true, open: 2, ended: 8, queued: 0 };
  const at = need(counts, "comfortable");
  assert.equal(streamsDensity("auto", "comfortable", at, counts), "comfortable", "exactly fits");
  assert.equal(streamsDensity("auto", "comfortable", at - 1, counts), "compact", "one pixel short");
  assert.ok(need(counts, "compact") < at);
});

test("Auto does not flicker while the window is dragged across the boundary", () => {
  const counts = { orch: true, open: 2, ended: 8, queued: 0 };
  const at = need(counts, "comfortable");
  let shown = "comfortable";
  let flips = 0;
  for (const room of [at + 3, at - 1, at + 1, at - 1, at + 4, at - 2, at + 20, at]) {
    const next = streamsDensity("auto", shown, room, counts);
    if (next !== shown) flips += 1;
    shown = next;
  }
  assert.equal(flips, 1, "compact once, and it holds there");
  // Back only with room for one more live stream, the cards' own rule.
  const back = at + SIZES.comfortable.river[1];
  assert.equal(streamsDensity("auto", "compact", back - 1, counts), "compact");
  assert.equal(streamsDensity("auto", "compact", back, counts), "comfortable");
});

test("a chosen density is worn whatever the room, and anything else is Auto", () => {
  const counts = { orch: false, open: 30, ended: 0, queued: 0 };
  assert.equal(streamsDensity("comfortable", "compact", 100, counts), "comfortable");
  assert.equal(streamsDensity("compact", "comfortable", 9000, counts), "compact");
  assert.equal(streamsDensity("huge", "comfortable", 100, counts), "compact");
});

test("the now edge speaks only for an ask, an error or a long queue; comfortable adds a live stream's own state, quietly", () => {
  assert.deepEqual(edgeTag("waiting_you", 30, false), { word: "Asking you", tone: "needs" });
  assert.deepEqual(edgeTag("error", 30, false), { word: "API error", tone: "error" });
  assert.equal(edgeTag("lock_wait", LONG_QUEUE_S, false), null, "not over it yet");
  assert.deepEqual(edgeTag("lock_wait", LONG_QUEUE_S + 1, false), { word: "Queued", tone: "queued" });
  for (const s of ["working", "tool_wait", "idle", "done", "ended", "none"]) assert.equal(edgeTag(s, 99999, false), null, s);
  assert.deepEqual(edgeTag("working", 720, true), { word: "Working", tone: "quiet" });
  assert.deepEqual(edgeTag("lock_wait", 60, true), { word: "Queued", tone: "quiet" });
  assert.deepEqual(edgeTag("idle", 60, true), { word: "Idle", tone: "quiet" });
  for (const s of ["done", "ended", "none"]) assert.equal(edgeTag(s, 60, true), null, `${s}: finished streams show just the name`);
  assert.equal(edgeTag("waiting_you", 30, true).tone, "needs", "the loud ones stay loud");
});

test("#1067: midnight says its time and its date where both fit, else the date alone, and never overlaps", () => {
  const wide = (t) => t.length * 6.5; // 12 px type, near enough
  const hours = (n, gap, night, from = 30) => Array.from({ length: n }, (_, i) => ({ x: from + i * gap, midnight: i === night, time: i === night ? "00:00" : `${String((24 + i - night) % 24).padStart(2, "0")}:00`, day: "Thu 24 Dec" }));
  const words = (...a) => axisLabels(...a, wide).map((l) => l.text);
  const BOTH = "00:00 Thu 24 Dec", DATE = "Thu 24 Dec";
  assert.deepEqual(words(hours(4, 100, 2), 500, null), ["22:00", "23:00", BOTH, "01:00"]);
  assert.deepEqual(words(hours(4, 70, 2), 500, null), ["22:00", "23:00", DATE, "01:00"], "too near the hours beside it");
  assert.deepEqual(words(hours(4, 100, 3), 400, { left: 372, right: 400 }), ["21:00", "22:00", "23:00", DATE], "beside the now label");
  assert.deepEqual(words(hours(4, 100, 3), 400, { left: 340, right: 400 }), ["21:00", "22:00", "23:00"], "under it, the now label's alone");
  assert.deepEqual(words(hours(4, 100, 3), 370, null), ["21:00", "22:00", "23:00", DATE], "at the plot's right end");
  assert.deepEqual(words(hours(3, 100, 0, 40), 400, null), [DATE, "01:00", "02:00"], "and its left");
  assert.deepEqual(words(hours(3, 100, 0, 20), 400, null), ["01:00", "02:00"], "cut by the edge, it does not show");
  assert.deepEqual(words([{ x: 60, midnight: true, time: "00:00", day: DATE }, { x: 260, midnight: true, time: "00:00", day: "Fri 25 Dec" }], 400, null), [DATE, "Fri 25 Dec"], "only midnights: the dates alone");
  assert.deepEqual(words(hours(3, 40, 1), 400, null), [DATE], "an hour gives way to the date, never the other way");
  // Whatever the zoom and the place of midnight and now, nothing overlaps, and a date that fits is there.
  for (let gap = 62; gap < 180; gap += 3) for (let from = -20; from < 90; from += 7) for (const now of [null, { left: 300, right: 370 }]) {
    const ticks = hours(6, gap, 2, from), night = ticks[2], got = axisLabels(ticks, 600, now, wide);
    const half = wide(DATE) / 2 + 4, room = night.x - half >= 0 && night.x + half <= 600 && !(now && night.x + half > now.left && night.x - half < now.right);
    assert.equal(got.filter((l) => l.midnight).length, room ? 1 : 0, `${gap}, ${from}`);
    const boxes = [...got.map((l) => [l.x - wide(l.text) / 2, l.x + wide(l.text) / 2]), ...(now ? [[now.left, now.right]] : [])].sort((a, b) => a[0] - b[0]);
    for (let i = 1; i < boxes.length; i++) assert.ok(boxes[i][0] >= boxes[i - 1][1], `${gap}, ${from}: ${JSON.stringify(got)}`);
  }
});
