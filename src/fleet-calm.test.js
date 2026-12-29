// The calm Streams view's sizes and words (#1016): how rows share the window,
// which density Auto shows, and what may speak at the now edge.
import test from "node:test";
import assert from "node:assert/strict";
import { crestOf, axisLabels, busyTimes, CANAL, edgeTag, emptyParts, endWord, gateSize, holdCrest, LEAST_WORDS, lineSeat, liveRow, liveScale, LONG_QUEUE_S, mostOf, SIZES, shareRoom, streamRows, streamsDensity } from "./fleet/calm.js";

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

const KINDS = ["orchestrator", "river", "still", "headless"];

test("comfortable: a row's water never reaches its name: every least height leaves a strip for the name and water under it", () => {
  const size = SIZES.comfortable;
  for (const kind of KINDS) {
    const [base, min] = size[kind];
    assert.ok(base >= min, kind);
    assert.ok(min - size.strip >= 12, `${kind}: water under the name`);
    if (kind === "still" || kind === "headless") assert.ok(mostOf(kind, base, "comfortable") > base, `${kind}: it grows with the window`);
  }
  assert.ok(size.still[0] - size.strip >= 24, "a finished stream's water is as tall as a small chart still read well (Heer et al. 2009: 24 px)");
  assert.ok(size.still[0] < size.river[0] / 1.8, "a finished stream is thin beside a live one");
});

test("#1187: compact is one line a stream: 56, 40 and 24 px, whatever the window", () => {
  const size = SIZES.compact;
  assert.deepEqual(KINDS.map((k) => size[k][0]), [56, 40, 24, 24]);
  for (const kind of KINDS) {
    const [h, min] = size[kind];
    assert.equal(min, h, `${kind}: it never shrinks: past the window the streams scroll`);
    assert.equal(mostOf(kind, h, "compact"), h, `${kind}: and never stretches`);
    assert.ok(h >= 24, `${kind}: a target of at least 24 px, and water a small chart still reads well at`);
  }
  // Under its strip a live row keeps 24 px of water; a finished one, its story over, 8.
  for (const kind of ["orchestrator", "river"]) assert.ok(size[kind][0] - size.strip >= 24, kind);
  const day = { orch: true, open: 3, ended: 4, queued: 0 };
  const streams = (density) => streamRows(day, density).filter((r) => ["orchestrator", "river", "still"].includes(r.kind)).reduce((a, r) => a + r.h, 0);
  assert.equal(streams("compact"), 272);
  assert.ok(streams("compact") < streams("comfortable") / 2, "less than half, before Comfortable grows at all");
});

/** Comfortable's rows in a window `tall` px high whose bar takes 82, as the Timeline lays them out: `crests`, one for each live stream, the orchestrator's first. */
function laidOut(tall, crests, ended = 4) {
  const day = { orch: crests.length > 0, open: Math.max(0, crests.length - 1), ended, queued: 0 };
  let n = 0;
  const rows = streamRows(day, "comfortable").map((r) => (r.kind === "orchestrator" || r.kind === "river" ? { kind: r.kind, ...liveRow("comfortable", crests[n++]) } : r.min ? { ...r, max: mostOf(r.kind, r.h, "comfortable") } : r));
  shareRoom(rows, tall - 82);
  const live = rows.filter((r) => r.crest !== undefined);
  return { rows, live, room: tall - 82, scale: live.length ? liveScale(live, "comfortable") : 0 };
}
/** From a live row's name to its water, and from its water to the row's foot: the water stands in the middle. */
const gapOf = (r, scale) => (r.h - r.strip - r.crest * scale) / 2;

test("#1246: a live row is as high as its water: the gap from name to water is the same on each, at any height, and one scale holds for all", () => {
  for (const tall of [1047, 700]) for (const crests of [[.62], [.62, .94], [.94, .3], [.62, .94, .3, .5], [.38, .8, .8, .7], [.3, .62, .62, .62], [.3, .94, .94, .94]]) {
    const { rows, live, room, scale } = laidOut(tall, crests), at = `${tall} px, ${crests.length} live`;
    assert.equal(live.length, crests.length);
    assert.ok(total(rows) <= room, `${at}: the rows fit`);
    const gaps = live.map((r) => gapOf(r, scale));
    assert.ok(Math.max(...gaps) - Math.min(...gaps) <= 1, `${at}: one gap, ${gaps}`);
    assert.ok(Math.min(...gaps) >= 4 && Math.max(...gaps) <= 15, `${at}: a small one, ${gaps}`);
    assert.ok(scale >= 40, `${at}: ${scale}`);
  }
  // The room goes to the water first: two live streams fill the taller window all but a finger's height, one alone leaves the rest at the foot.
  const two = laidOut(1047, [.78, .84]), one = laidOut(1047, [.62]);
  assert.ok(two.room - total(two.rows) < 44, String(two.room - total(two.rows)));
  assert.equal(one.scale, SIZES.comfortable.water.at(-1));
  assert.ok(one.room - total(one.rows) > 100);
});

test("#1246: a live row's least is under the one Auto judges by, so a day Auto lays out in Comfortable fits", () => {
  for (const crest of [.3, .5, .62, .8, .94]) for (const kind of ["orchestrator", "river"]) assert.ok(liveRow("comfortable", crest).min <= SIZES.comfortable[kind][1], `${kind}, ${crest}`);
  assert.equal(liveRow("comfortable", .3).min, 50, "and a face stands whole in it");
});

test("#1246: with no live stream the finished rows keep the sizes they had", () => {
  for (const [tall, still, headless] of [[1047, 65, 96], [700, 65, 96], [380, 41, 49]]) {
    const { rows } = laidOut(tall, []);
    assert.deepEqual(rows.filter((r) => r.min).map((r) => r.h), [still, still, still, still, headless], String(tall));
  }
});

test("#1246: a row holds its height while its water grows a little, then takes one step", () => {
  assert.equal(holdCrest(undefined, .4), .4);
  assert.equal(holdCrest(.4, .45), .4, "it has the air to grow in");
  assert.equal(holdCrest(.4, .35), .4);
  assert.equal(holdCrest(.4, .5), .5);
  assert.equal(holdCrest(.4, .2), .2);
  // From the quietest work to the busiest there is: a handful of steps, and its water inside its row at each.
  let held, steps = 0;
  for (let crest = .3; crest <= .94; crest += .002) {
    const next = holdCrest(held, crest);
    if (next !== held) steps++;
    held = next;
    const row = { ...liveRow("comfortable", held) };
    row.h = Math.floor(row.at(4));
    assert.ok(crest * liveScale([row], "comfortable") <= row.h - row.strip, `at ${crest} the water stays in its row`);
  }
  assert.ok(steps <= 10, String(steps));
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

test("a live stream says its state: an ask, an error and a long queue loudly, the rest quietly, and a finished one nothing", () => {
  assert.deepEqual(edgeTag("waiting_you", 30), { word: "Asking you", tone: "needs" });
  assert.deepEqual(edgeTag("error", 30), { word: "API error", tone: "error" });
  assert.deepEqual(edgeTag("lock_wait", LONG_QUEUE_S), { word: "Queued", tone: "quiet" }, "not over it yet");
  assert.deepEqual(edgeTag("lock_wait", LONG_QUEUE_S + 1), { word: "Queued", tone: "queued" });
  assert.deepEqual(edgeTag("working", 720), { word: "Working", tone: "quiet" });
  assert.deepEqual(edgeTag("idle", 60), { word: "Idle", tone: "quiet" });
  for (const s of ["done", "ended", "none"]) assert.equal(edgeTag(s, 60), null, s);
});

test("#1187: how a finished stream ended comes from the day log alone, in one order", () => {
  const ship = (...kinds) => kinds.map((kind, i) => ({ kind, at: 100 + i }));
  assert.deepEqual(endWord("done", ship("pr_open", "commit", "pr_merge", "push"), true), { word: "PR merged", tone: "done", at: 102 });
  assert.deepEqual(endWord("idle", ship("pr_merge", "pr_open")), { word: "PR opened", tone: "quiet", at: 101 }, "the latest news of a pull request, not the best");
  assert.deepEqual(endWord("working", ship("pr_open", "ci_red")), { word: "CI red", tone: "red", at: 101 });
  assert.deepEqual(endWord("error", ship("pr_merge")), { word: "API error", tone: "error" }, "an error it ended on comes first");
  assert.deepEqual(endWord("waiting_you", ship("pr_open")), { word: "Ended on a question", tone: "quiet" });
  for (const s of ["idle", "done"]) assert.deepEqual(endWord(s, ship("commit", "push"), true), { word: "Done", tone: "done" }, s);
  assert.deepEqual(endWord("idle", [], false), { word: "Ended", tone: "quiet" }, "opened, never prompted, shut: idle all along, and nothing done");
  for (const s of ["working", "tool_wait", "lock_wait", undefined]) assert.deepEqual(endWord(s, [], true), { word: "Ended", tone: "quiet" }, `${s}: its process went, and the log cannot say more`);
});

test("#1187: what is drawn along a row, as few spans: touching states are one, and a mark on the water adds none", () => {
  const seg = (start, end, state = "working") => ({ start, end, state });
  assert.deepEqual(busyTimes([seg(0, 10), seg(10, 20, "idle"), seg(30, 40), seg(40, 90, "ended")], []), [[0, 20], [30, 40]]);
  assert.deepEqual(busyTimes([seg(30, 40), seg(0, 20), seg(5, 10)], []), [[0, 20], [30, 40]], "in any order, one inside another");
  assert.deepEqual(busyTimes([seg(0, 20), seg(20, 90, "ended")], [{ kind: "commit", at: 5 }, { kind: "pr_merge", at: 60 }, { kind: "push", at: 70 }]), [[0, 20], [60, 60]], "a push has no mark");
  assert.deepEqual(busyTimes([seg(0, 90, "ended")], []), []);
});

test("#1187: a row's words take the first empty part that holds them whole, else the widest, and never touch the water", () => {
  const parts = emptyParts([[300, 500], [800, 900]], 8, 1000);
  assert.deepEqual(parts, [[8, 282], [518, 782], [918, 1000]]);
  assert.deepEqual(emptyParts([], 8, 1000), [[8, 1000]]);
  assert.deepEqual(emptyParts([[-50, 2000]], 8, 1000), []);
  assert.deepEqual(emptyParts([[-500, -100], [1500, 1600]], 8, 1000), [[8, 1000]], "what is out of view takes no room");
  assert.deepEqual(emptyParts([[100, 400], [150, 200]], 8, 1000), [[8, 82], [418, 1000]], "one span inside another");
  assert.deepEqual(emptyParts([], 8, 0), [], "now is out of view on the left");
  assert.deepEqual(lineSeat(parts, 200, 90), { x: 8, wide: 200, task: true }, "beside the name");
  assert.deepEqual(lineSeat(emptyParts([[100, 200]], 8, 1000), 300, 90), { x: 218, wide: 300, task: true }, "past the water when the first part is too short");
  assert.deepEqual(lineSeat(parts, 900, 90), { x: 8, wide: 274, task: true }, "too long for any: cut in the widest");
  assert.deepEqual(lineSeat([[8, 118]], 300, 90), { x: 8, wide: 90, task: false }, "no room for a task that reads: how it ended alone");
  assert.equal(lineSeat([[8, 60]], 300, 90), null, "and with less than that nothing: its card says it");
  assert.equal(lineSeat([], 300, 90), null);
  assert.deepEqual(lineSeat([[8, 60]], 40, 40), { x: 8, wide: 40, task: true });
  assert.ok(LEAST_WORDS >= 200);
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

test("a row is sized by where its water stands for a while, never by a lone spike (#1246)", () => {
  const steady = Array(95).fill(.4), spiked = [...steady, .9, .9, .9, .9, .9];
  assert.equal(crestOf(spiked, .3), .4, "one prompt in hours of work");
  assert.equal(crestOf([...Array(80).fill(.4), ...Array(20).fill(.9)], .3), .9, "as high as it stands for a fifth of the time");
  assert.equal(crestOf([.5, .6], .3), .6, "a stream minutes old");
  assert.equal(crestOf([], .3), .3, "one that has not worked yet");
  assert.equal(crestOf([.1, .1], .3), .3);
  assert.deepEqual(spiked.slice(-1), [.9], "and its heights are left in their order");
});
