import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { at, fleetDay, fold, goneStill, lockAt, lockWords, merge, needsYou, paint, replayAt, jobSpend, runsEdge, shiftDay, spendTotal, shipped, spanLabel } from "./fleet/day.js";

const A = "11111111-2222-4333-8444-555555555555";
const B = "22222222-3333-4444-8555-666666666666";
const NOW = 1_796_153_100; // 2026-12-01 14:25 America/New_York
const TZ = "America/New_York";
const span = (segs) => segs.map((s) => [s.start, s.end, s.state]);
const total = (segs) => segs.reduce((n, s) => n + s.end - s.start, 0);

function sample() {
  const day = {
    v: 1,
    start: NOW - 86400,
    end: NOW,
    sessions: {
      [A]: {
        states: [
          [NOW - 3600, "working"],
          [NOW - 1800, "done"],
          [NOW - 1200, "working"],
          [NOW - 600, "needs_you"],
        ],
        tools: [[NOW - 3000, NOW - 2700, "make"]],
        ships: [[NOW - 2000, "commit", "0123456789ab", "klepsydra"]],
      },
    },
    lock: { runs: [[A, NOW - 3400, NOW - 3200, NOW - 3100, [1]]], queued: [[B, NOW - 300]] },
    branch_ships: [
      [NOW - 1990, "pr_open", "klepsydra", "feat/x", 42],
      [NOW - 900, "ci_red", "klepsydra", "feat/x", 42],
      [NOW - 800, "ci_red", "techne", "main", null],
      [NOW - 700, "deploy", "klepsydra", "feat/x", null],
    ],
  };
  const sessions = [
    { session_id: A, status: "needs_you", status_at: NOW - 600, where: { repo: "klepsydra", branch: "feat/x" }, tmux: { pane: "%3" }, account: { label: "Personal" }, engine: "claude" },
    { session_id: B, status: "working", status_at: NOW - 900, where: { repo: "techne", branch: "feat/y" } },
  ];
  const cards = [
    { id: A, name: "Athena", session: "klepsydra#1 day log", face: "fleet/faces/kourai/athena-96.webp", accent: "#7A8B3C", jump: { pane: "%3" } },
    { id: B, name: "Argos", session: null, face: null, accent: "#CC79A7", jump: null },
  ];
  return { day, sessions, cards };
}

test("the day log and the cards become one fleet day in the mockups' schema", () => {
  const { day, sessions, cards } = sample();
  const fd = fleetDay(day, sessions, cards, NOW, TZ);
  assert.deepEqual(fd.window, { start: NOW - 86400, end: NOW, tz: TZ, generated_at: NOW });
  const a = fd.agents.find((x) => x.id === A);
  assert.equal(a.character, "Athena");
  assert.equal(a.title, "klepsydra#1 day log");
  assert.equal(a.role, "agent");
  assert.deepEqual(span(a.segments), [
    [NOW - 3600, NOW - 3400, "working"],
    [NOW - 3400, NOW - 3200, "lock_wait"],
    [NOW - 3200, NOW - 3000, "working"],
    [NOW - 3000, NOW - 2700, "tool_wait"],
    [NOW - 2700, NOW - 1800, "working"],
    [NOW - 1800, NOW - 1200, "idle"],
    [NOW - 1200, NOW - 600, "working"],
    [NOW - 600, NOW, "waiting_you"],
  ]);
  // Every second of its day, once: painting never adds or loses time.
  assert.equal(total(a.segments), 3600);
  assert.deepEqual(
    a.events.filter((e) => e.kind !== "prompt").map((e) => [e.at, e.kind]),
    [
      [NOW - 3400, "lock_wait"],
      [NOW - 2000, "commit"],
      [NOW - 1990, "pr_open"],
      [NOW - 900, "ci_red"],
    ],
  );
  assert.deepEqual(a.activity, [
    [NOW - 3600 - ((NOW - 3600) % 300), 1, 1],
    [NOW - 1200 - ((NOW - 1200) % 300), 1, 1],
  ]);
});

test("a session with no logged change yet shows its card's state since status_at, and a queued lock wait", () => {
  const { day, sessions, cards } = sample();
  const b = fleetDay(day, sessions, cards, NOW, TZ).agents.find((x) => x.id === B);
  assert.equal(b.role, "run", "no terminal pane: a run, not a river");
  assert.deepEqual(span(b.segments), [
    [NOW - 900, NOW - 300, "working"],
    [NOW - 300, NOW, "lock_wait"],
  ]);
  assert.equal(b.segments[0].source, "card");
});

test("a red CI run with no session on its branch is still counted", () => {
  const { day, sessions, cards } = sample();
  const fd = fleetDay(day, sessions, cards, NOW, TZ);
  assert.deepEqual(
    fd.loose.map((e) => [e.at, e.kind, e.label]),
    [[NOW - 800, "ci_red", "techne"]],
  );
  assert.deepEqual(shipped(fd, NOW - 86400, NOW), { commit: 1, pr_open: 1, pr_merge: 0, ci_red: 2 });
  assert.deepEqual(shipped(fd, NOW - 1995, NOW), { commit: 0, pr_open: 1, pr_merge: 0, ci_red: 2 });
});

test("the lock's runs and live queue reach the gate", () => {
  const { day, sessions, cards } = sample();
  const fd = fleetDay(day, sessions, cards, NOW, TZ);
  assert.deepEqual(fd.lock.holds, [{ start: NOW - 3200, end: NOW - 3100, agent_id: A, target: "", slots: [1], open: false }]);
  assert.deepEqual(fd.lock.waits, [
    { start: NOW - 3400, end: NOW - 3200, agent_id: A, open: false },
    { start: NOW - 300, end: NOW, agent_id: B, open: true },
  ]);
});

const recorded = (name) => readFileSync(new URL(`../src-tauri/fleet/tests/fixtures/history/${name}`, import.meta.url), "utf8");

test("#974: an ask is one wait, whatever its background runs queue for meanwhile (recorded 12-21)", () => {
  const log = recorded("ask-2026-12-21.jsonl").trim().split("\n").map((l) => JSON.parse(l));
  const sid = log[0].sid;
  const end = log.at(-1).t;
  const day = {
    v: 1, start: end - 86400, end, branch_ships: [],
    sessions: { [sid]: { states: log.filter((r) => r.k === "state").map((r) => [r.t, r.s]), tools: [[1_797_890_000, 1_797_890_400, "make"]], ships: [] } },
    lock: { runs: log.filter((r) => r.e === "ran").map((r) => [r.sid, r.wait, r.hold, r.t, [r.slot]]), queued: [], held: [], size: 2, live: true },
  };
  const [asked, answered] = [1_797_888_102, 1_797_895_839]; // 16:21:42 and 18:30:39
  assert.ok(day.lock.runs.filter(([, wait, hold]) => hold > wait && wait > asked && hold < answered).length >= 5, "runs queued inside the ask");
  const fd = fleetDay(day, [], [], end + 60, TZ);
  const asks = fd.agents[0].segments.filter((s) => s.state === "waiting_you");
  assert.deepEqual(span(asks), [[asked, answered, "waiting_you"]], "2 h 9 m, in one piece");
  assert.ok(fd.lock.waits.some((w) => w.start > asked && w.end < answered), "the lock's own row still shows those waits");
});

test("#974: the lock says what the log knows of it (recorded 12-22, 12:34)", () => {
  const T = 1_797_960_840;
  const views = JSON.parse(recorded("lock-1234.view.json"));
  const read = (lock) => fleetDay({ v: 1, start: T - 86400, end: T, sessions: {}, lock, branch_ships: [] }, [], [], T, TZ).lock;
  const now = lockAt(read(views.took), T);
  assert.deepEqual([now.used, now.size, now.queued, now.known], [2, 2, 1, true]);
  assert.deepEqual(lockWords(now), { word: "2 of 2 in use", detail: "1 queued" });
  // Written by a heavy.sh that tells of a run only at its end, the same minute is not known.
  assert.deepEqual(lockWords(lockAt(read(views.ends_only), T)), { word: "Unknown", detail: "2 queued or running" });
  // Ten minutes before, a run held slot 3 of a pool now sized 2.
  const back = lockAt(read(views.took), 1_797_960_500);
  assert.deepEqual(lockWords(back), { word: "3 of 3 in use", detail: "2 queued" });
});

test("an approved prompt is an ask only until its tool began, though the turn reads working only at the tool's end", () => {
  const T = NOW - 5000;
  const segs = (tools, runs = []) => span(fleetDay({
    v: 1, start: NOW - 86400, end: NOW, branch_ships: [],
    sessions: { [A]: { states: [[T - 100, "working"], [T, "needs_you"], [T + 1860, "working"], [T + 2000, "ended"]], tools, ships: [] } },
    lock: { runs, queued: [] },
  }, [], [], NOW, TZ).agents[0].segments).slice(1, -2).map(([a, b, s]) => [a - T, b - T, s]);
  assert.deepEqual(segs([[T + 60, T + 1860, "make"]]), [[0, 60, "waiting_you"], [60, 1860, "tool_wait"]]);
  assert.deepEqual(segs([[T + 60, T + 1860, "fleet"]], [[A, T + 60, T + 600, T + 1859, [1]]]), [[0, 60, "waiting_you"], [60, 600, "lock_wait"], [600, 1860, "tool_wait"]]);
  // Approved within the second, or before the window opened, which cuts both to its start.
  assert.deepEqual(segs([[T, T + 1860, "make"]]), [[0, 1860, "tool_wait"]]);
  // A background run's tool ends when it likes; the question's own is the ask.
  const whole = [[0, 1860, "waiting_you"]];
  assert.deepEqual(segs([[T + 60, T + 1700, "make"]]), whole);
  assert.deepEqual(segs([[T + 1, T + 1860, "tool"]]), whole);
});

test("a run that kept every slot still counts them all once it ended", () => {
  const fd = fleetDay({ v: 1, start: NOW - 86400, end: NOW, sessions: {}, branch_ships: [], lock: { runs: [["", NOW - 500, NOW - 400, NOW - 100, [1, 2]]], queued: [], held: [], size: 2, live: true } }, [], [], NOW, TZ);
  assert.equal(lockWords(lockAt(at(fd, NOW - 200).lock, NOW - 200)).word, "2 of 2 in use");
});

test("#974: the lock's words, in each state", () => {
  const w = (o) => Object.values(lockWords({ known: true, used: 0, size: 2, queued: 0, ...o })).join(" / ");
  assert.equal(w({}), "No run logged / nobody queued");
  assert.equal(w({ used: 1, queued: 3 }), "1 of 2 in use / 3 queued");
  assert.equal(w({ size: null }), "No run logged / nobody queued");
  assert.equal(w({ known: false }), "Unknown / a run shows once it ends");
  assert.equal(w({ known: false, used: 1 }), "1 or more in use / a run shows once it ends");
});

test("#974: a run that holds its slot now is held up to now, and ends its agent's wait", () => {
  const { day, sessions, cards } = sample();
  day.lock = { runs: [], queued: [], held: [[B, NOW - 300, NOW - 200, [1, 2]]], size: 2, live: true };
  const fd = fleetDay(day, sessions, cards, NOW, TZ);
  assert.deepEqual(span(fd.agents.find((x) => x.id === B).segments), [
    [NOW - 900, NOW - 300, "working"],
    [NOW - 300, NOW - 200, "lock_wait"],
    [NOW - 200, NOW, "working"],
  ]);
  const at_ = (t, l = fd.lock) => { const { used, queued } = lockAt(l, t); return [used, queued]; };
  assert.deepEqual([at_(NOW - 301), at_(NOW - 300), at_(NOW - 200), at_(NOW), at_(NOW + 1)], [[0, 0], [0, 1], [2, 0], [2, 0], [0, 0]]);
  // A replay reads its own moment.
  assert.deepEqual(at_(NOW - 250, at(fd, NOW - 250).lock), [0, 1]);
  assert.deepEqual(at_(NOW - 100, at(fd, NOW - 100).lock), [2, 0]);
  assert.deepEqual(shiftDay(day, 50).lock, { runs: [], queued: [], held: [[B, NOW - 250, NOW - 150, [1, 2]]], size: 2, live: true });
});

test("an empty or missing day still draws the cards", () => {
  const { sessions, cards } = sample();
  for (const day of [null, {}, { sessions: {} }]) {
    const fd = fleetDay(day, sessions, cards, NOW, TZ);
    assert.equal(fd.agents.length, 2);
    assert.deepEqual(fd.lock, { holds: [], waits: [], known: false, size: null });
    assert.equal(lockWords(lockAt(fd.lock, NOW)).word, "Unknown", "no day read yet: not an idle lock");
  }
  assert.deepEqual(fleetDay(null, [], [], NOW, TZ).agents, []);
});

test("paint splits what it covers and leaves an ended span alone", () => {
  const segs = [
    { start: 0, end: 100, state: "working", source: "log", note: "" },
    { start: 100, end: 200, state: "ended", source: "log", note: "" },
  ];
  assert.deepEqual(span(paint(segs, 50, 150, "tool_wait")), [
    [0, 50, "working"],
    [50, 100, "tool_wait"],
    [100, 200, "ended"],
  ]);
  assert.deepEqual(span(paint(segs, 60, 60, "tool_wait")), span(segs), "an empty span paints nothing");
  assert.deepEqual(span(merge([...segs.slice(0, 1), { start: 100, end: 120, state: "working", source: "log", note: "" }])), [[0, 120, "working"]]);
});

test("folding keeps long spans, folds micro-turns into 5-minute buckets, and never folds an ask away", () => {
  const segs = [{ start: 0, end: 600, state: "working", source: "log", note: "" }];
  for (let t = 600; t < 900; t += 20) segs.push({ start: t, end: t + 20, state: t % 40 ? "idle" : "working", source: "log", note: "" });
  segs.push({ start: 900, end: 960, state: "working", source: "log", note: "" });
  segs.push({ start: 960, end: 1000, state: "waiting_you", source: "log", note: "" });
  segs.push({ start: 1000, end: 1020, state: "idle", source: "log", note: "" });
  segs.push({ start: 1020, end: 1800, state: "working", source: "log", note: "" });
  const f = fold(segs);
  assert.equal(total(f), total(segs), "folding loses no time");
  assert.ok(f.length < segs.length / 3, `${f.length} folded segments from ${segs.length}`);
  assert.deepEqual(f[0], segs[0], "the long span before stays");
  assert.deepEqual([f[1].start, f[1].end, f[1].state, f[1].source, f[1].folded], [600, 900, "working", "folded", 15], "the bucket goes to its larger share");
  assert.deepEqual(
    f.filter((s) => s.state === "waiting_you").map((s) => [s.start, s.end]),
    [[900, 1200]],
    "a 40 s ask wins its bucket",
  );
  assert.deepEqual(fold(segs.slice(0, 2)), segs.slice(0, 2), "fewer than three segments are never folded");
});

test("Gone still lists agents quiet for an hour or more, longest first", () => {
  const { day, sessions, cards } = sample();
  day.sessions[B] = { states: [[NOW - 9000, "working"], [NOW - 7200, "done"]], tools: [], ships: [] };
  sessions[1].status = "done";
  sessions[1].status_at = NOW - 7200;
  day.lock.queued = [];
  const still = goneStill(fleetDay(day, sessions, cards, NOW, TZ), NOW);
  assert.deepEqual(
    still.map((s) => [s.name, s.state, s.for]),
    [["Argos", "idle", 7200]],
  );
});

test("Needs you names who waits now, longest first, with the face and the jump", () => {
  const { day, sessions, cards } = sample();
  const fd = fleetDay(day, sessions, cards, NOW, TZ);
  const n = needsYou(fd, NOW);
  assert.deepEqual(
    n.map((x) => [x.name, x.wait, x.portrait, x.jump?.pane]),
    [["Athena", 600, "fleet/faces/kourai/athena-96.webp", "%3"]],
  );
  assert.deepEqual(needsYou(fd, NOW - 700), [], "nobody waited then");
});

test("?at= names a clock time in the fleet's zone or epoch seconds, inside the window only", () => {
  const w = { start: NOW - 86400, end: NOW };
  assert.equal(replayAt("05:50", w, TZ), NOW - (8 * 3600 + 35 * 60));
  assert.equal(replayAt("14:25", w, TZ), NOW);
  assert.equal(replayAt("14:26", w, TZ), NOW - 86400 + 60, "a time later than now today is yesterday's");
  assert.equal(replayAt(String(NOW - 60), w, TZ), NOW - 60);
  for (const bad of ["", null, "24:00", "5:5", "noon", String(NOW + 60), String(NOW - 90000), "1e9"]) {
    assert.equal(replayAt(bad, w, TZ), null, String(bad));
  }
});

test("a snapshot newer than the day log says who asks, and who was answered", () => {
  const { day, sessions, cards } = sample();
  const has = (n, id) => n.some((x) => x.id === id);
  const now = (id, status, at) => sessions.map((s) => (s.session_id === id ? { ...s, status, status_at: at } : s));
  assert.ok(has(needsYou(fleetDay(day, sessions, cards, NOW, TZ), NOW), A));
  const logged = day.sessions[A].states.at(-1)[0];
  assert.ok(!has(needsYou(fleetDay(day, now(A, "working", logged + 60), cards, NOW, TZ), NOW), A), "answered, the log not read again yet");
  assert.ok(has(needsYou(fleetDay(day, now(A, "working", logged - 60), cards, NOW, TZ), NOW), A), "an older snapshot does not undo the log");
  assert.ok(!has(needsYou(fleetDay(day, sessions, cards, NOW, TZ), NOW), B));
  const ask = needsYou(fleetDay(day, now(B, "needs_you", NOW - 2), cards, NOW, TZ), NOW).find((x) => x.id === B);
  assert.equal(ask?.wait, 2, "an ask two seconds old, before the log is read again");
  // The stream says what the pool says: one source for both.
  const stream = (id, status, at) => fleetDay(day, now(id, status, at), cards, NOW, TZ).agents.find((a) => a.id === id).segments;
  assert.deepEqual([stream(B, "needs_you", NOW - 2).at(-1).state, stream(B, "needs_you", NOW - 2).at(-1).start], ["waiting_you", NOW - 2]);
  const answered = stream(A, "working", logged + 60);
  assert.deepEqual(answered.slice(-2).map((s) => [s.state, s.end]), [["waiting_you", logged + 60], ["working", NOW]], "the ask ends where the answer came");
  assert.ok(answered.every((s, i) => !i || s.start === answered[i - 1].end), "end to end");
  assert.deepEqual(stream(A, "silent", logged + 60), stream(A, "needs_you", logged), "a card gone silent is no news");
  // The page's clock behind the PC's: the ask stays once the log holds it too.
  const ahead = { ...day, sessions: { ...day.sessions, [A]: { ...day.sessions[A], states: [...day.sessions[A].states.slice(0, -1), [logged, "working"], [NOW + 30, "needs_you"]] } } };
  for (const snapshot of [now(A, "needs_you", NOW + 30), now(A, "needs_you", logged)]) {
    const fd = fleetDay(ahead, snapshot, cards, NOW, TZ);
    assert.ok(has(needsYou(fd, NOW), A));
    const segs = fd.agents.find((a) => a.id === A).segments;
    assert.equal(segs.at(-1).state, "waiting_you");
    assert.ok(segs.every((s, i) => s.end > s.start && s.end <= NOW && (!i || s.start === segs[i - 1].end)), "end to end, none past now");
  }
  // Both times ahead of the page's clock: the later one still speaks, and says so now.
  const both = fleetDay({ ...day, sessions: { ...day.sessions, [A]: { ...day.sessions[A], states: [...day.sessions[A].states.slice(0, -1), [NOW + 10, "needs_you"]] } } }, now(A, "working", NOW + 30), cards, NOW, TZ);
  assert.ok(!has(needsYou(both, NOW), A));
  assert.equal(both.agents.find((a) => a.id === A).segments.at(-1).state, "working");
  // One second holds the log's last line and a new ask: the ask wins, an answer does not.
  const worked = { ...day, sessions: { ...day.sessions, [A]: { ...day.sessions[A], states: [...day.sessions[A].states.slice(0, -1), [logged, "working"]] } } };
  assert.ok(has(needsYou(fleetDay(worked, now(A, "needs_you", logged), cards, NOW, TZ), NOW), A));
  for (const at of [NOW, NOW + 30]) {
    const fd = fleetDay(worked, now(A, "needs_you", at), cards, NOW, TZ);
    assert.ok(has(needsYou(fd, NOW), A), "an ask of this very second, or from a clock ahead of the page's");
    const seg = fd.agents.find((a) => a.id === A).segments.at(-1);
    assert.deepEqual([seg.state, NOW - seg.start], ["waiting_you", needsYou(fd, NOW).find((x) => x.id === A).wait], "the stream and the pool count alike");
  }
  assert.ok(has(needsYou(fleetDay(day, now(A, "working", logged), cards, NOW, TZ), NOW), A));
});

test("a card whose time moved on with its state unchanged cuts nothing: the queue and the ask keep their whole wait", () => {
  const states = [[NOW - 9000, "working"]];
  const day = (last) => ({ v: 1, start: NOW - 86400, end: NOW, sessions: { [A]: { states: [...states, ...last], tools: [], ships: [] } }, lock: { runs: [], queued: [[A, NOW - 2700]] }, branch_ships: [] });
  const of = (d, s) => fleetDay(d, [{ session_id: A, name: "x", tmux: { pane: "%2" }, ...s }], [], NOW, TZ);
  // The turn ended with its run still queued behind it: "working" again, a later time, no new log line.
  const queued = of(day([]), { status: "working", reason: "background", status_at: NOW - 600 }).agents[0].segments.at(-1);
  assert.deepEqual([queued.state, queued.end - queued.start], ["lock_wait", 2700]);
  // An ask that asks for something else now.
  const asked = of(day([[NOW - 3000, "needs_you"]]), { status: "needs_you", status_at: NOW - 600 });
  assert.equal(needsYou(asked, NOW)[0].wait, 3000);
  assert.equal(asked.agents[0].segments.filter((s) => s.state === "waiting_you").length, 1);
});

test("the day at a moment cuts every span there and drops what came after", () => {
  const { day, sessions, cards } = sample();
  const fd = fleetDay(day, sessions, cards, NOW, TZ);
  const then = at(fd, NOW - 1500);
  const a = then.agents.find((x) => x.id === A);
  assert.equal(a.segments.at(-1).end, NOW - 1500);
  assert.equal(a.segments.at(-1).state, "idle");
  assert.ok(a.events.every((e) => e.at <= NOW - 1500));
  assert.equal(then.agents.find((x) => x.id === B), undefined, "not begun yet");
  assert.equal(then.window.end, NOW - 1500);
  assert.deepEqual(needsYou(at(fd, NOW - 300), NOW - 300).map((x) => x.wait), [300]);
});

test("the clock runs one frame loop, only while it shows on a visible, uncovered page, and reduced motion gets a still frame", async () => {
  const { readFileSync } = await import("node:fs");
  const src = readFileSync(new URL("./fleet/clock.js", import.meta.url), "utf8");
  assert.equal((src.match(/requestAnimationFrame\(frame\)/g) ?? []).length, 2, "the loop is kicked and continued, nowhere else");
  assert.match(src, /const idle = \(\) => covered \|\| resting\(\);/, "a panel over the whole clock rests it as a hidden page does");
  assert.match(src, /function kick\(\) \{ if \(!raf && !idle\(\) && !root\.hidden && S\.win\) raf = requestAnimationFrame\(frame\); \}/);
  assert.match(src, /const moving = !reduceMQ\.matches;/);
  assert.match(src, /if \(\(moving \|\| held\.size\) && !root\.hidden && !idle\(\)\) \{\n\s+if \(!raf\) raf = requestAnimationFrame\(frame\);/, "with reduced motion, a frame only while a key is held; never a second loop (the browser case holds D)");
  assert.match(src, /if \(!flowing \|\| ts - drewAt >= FLOW_MS - 4\) draw\(ts, moving\);/, "calm, the flow is capped (#700); a move is not (the browser case times both)");
  const hide = src.slice(src.indexOf("function hide()"), src.indexOf("return { update"));
  assert.match(hide, /cancelAnimationFrame\(raf\)/);
  assert.match(src, /const rest = \(\) => \{ if \(idle\(\)\) \{ cancelAnimationFrame\(raf\)/);
  assert.match(src, /addEventListener\("visibilitychange", rest\);\s*document\.addEventListener\("restchange", rest\);/, "a hidden page and a covered wall (rest.js) both stop the loop");
  assert.doesNotMatch(src, /console\./, "the pages log through log.js");
});

test("a PR or red run on a branch goes to the session there by then, never to one that came later", () => {
  const { day, sessions, cards } = sample();
  // B moves onto A's branch later in the day.
  sessions[1].where = { repo: "klepsydra", branch: "feat/x" };
  sessions[1].status_at = NOW - 500;
  const fd = fleetDay(day, sessions, cards, NOW, TZ);
  const kinds = (id) => fd.agents.find((x) => x.id === id).events.filter((e) => e.kind === "pr_open" || e.kind === "ci_red").map((e) => [e.at, e.kind]);
  assert.deepEqual(kinds(A), [
    [NOW - 1990, "pr_open"],
    [NOW - 900, "ci_red"],
  ]);
  assert.deepEqual(kinds(B), []);
  // Unknown kinds are not shipped.
  assert.equal(fd.agents.flatMap((a) => a.events).filter((e) => e.kind === "deploy").length, 0);
});

test("a PR or red run on a branch only a subagent worked on goes to its session, as agent_on in fleet/ci_watch.py has it (#1178)", () => {
  const place = (repo, branch) => ({ repo, branch, at: NOW - 3000 });
  const kinds = (fd, id) => fd.agents.find((x) => x.id === id).events.filter((e) => ["pr_open", "pr_merge", "ci_red"].includes(e.kind)).map((e) => e.at);
  const run = (a, b) => {
    const { day, sessions, cards } = sample();
    day.branch_ships = [[NOW - 900, "ci_red", "klepsydra", "feat/x", 42], [NOW - 100, "pr_merge", "klepsydra", "feat/x", 42]];
    Object.assign(sessions[0], a);
    Object.assign(sessions[1], b);
    const fd = fleetDay(day, sessions, cards, NOW, TZ);
    return [kinds(fd, A), kinds(fd, B), fd.loose.map((e) => e.at)];
  };
  const main = { repo: "klepsydra", branch: "main" };
  const both = [NOW - 900, NOW - 100];
  assert.deepEqual(run({ where: main, helper_places: [place("klepsydra", "feat/z"), place("klepsydra", "feat/x")] }, {}), [both, [], []], "its session's, not nobody's");
  assert.deepEqual(run({ where: null, helper_places: [place("klepsydra", "feat/x")] }, {}), [both, [], []], "a session with no place of its own too");
  assert.deepEqual(run({ where: main, helper_places: [place("klepsydra", "feat/x")] }, { where: { repo: "klepsydra", branch: "feat/x" } }), [[], both, []], "the session whose own branch it is comes first");
  assert.deepEqual(run({}, { helper_places: [place("klepsydra", "feat/x")] }), [both, [], []], "also when the other one began later");
  assert.deepEqual(run({ where: main, helper_places: [place("ideas", "feat/x"), place("klepsydra", null)] }, {}), [[], [], both], "another repo's branch of that name is another branch");
  for (const helper_places of [undefined, null, []]) assert.deepEqual(run({ where: main, helper_places }, {}), [[], [], both]);
});

test("a short ask in a busy bucket still shows when folded, and an error does when no ask shares it", () => {
  const busy = (t0, odd) => {
    const segs = [];
    for (let t = t0; t < t0 + 300; t += 30) segs.push({ start: t, end: t + 30, state: t % 60 ? "idle" : "working", source: "log", note: "" });
    segs[3] = { ...segs[3], state: odd, end: segs[3].start + 10 };
    segs.splice(4, 0, { start: segs[3].end, end: segs[4].start, state: "working", source: "log", note: "" });
    return segs;
  };
  const f = fold([...busy(0, "waiting_you"), ...busy(300, "error")]);
  assert.deepEqual(f.map((s) => s.state), ["waiting_you", "error"], "10 s of each wins its bucket");
});

test("a replay before the window holds at its start: the window never ends before it starts", () => {
  const { day, sessions, cards } = sample();
  const fd = fleetDay(day, sessions, cards, NOW, TZ);
  const early = at(fd, fd.window.start - 3600);
  assert.equal(early.window.end, fd.window.start);
  assert.ok(early.window.end >= early.window.start);
  assert.equal(early.agents.length, 0, "nothing had happened yet");
  const late = at(fd, NOW + 3600);
  assert.equal(late.window.end, NOW, "and never past now");
});

test("every ask reaches Needs you, whatever the session's shape (property, 300 fleets)", () => {
  let seed = 656;
  const rand = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
  const pick = (xs) => xs[Math.floor(rand() * xs.length)];
  for (let n = 0; n < 300; n += 1) {
    const sessions = [];
    const cards = [];
    const logged = {};
    let want = 0;
    for (let i = 0; i < 1 + Math.floor(rand() * 8); i += 1) {
      const id = `${String(n).padStart(8, "0")}-0000-4000-8000-${String(i).padStart(12, "0")}`;
      const last = pick(["working", "needs_you", "done", "ended", "error"]);
      // Some sessions changed state this very second: no span yet.
      const since = rand() < 0.15 ? NOW : NOW - 60 - Math.floor(rand() * 7200);
      const pane = pick([true, false]);
      sessions.push({ session_id: id, status: last, status_at: since, where: { repo: "r", branch: pick(["main", "feat/x"]) }, ...(pane ? { tmux: { pane: "%1" } } : {}), engine: pick(["claude", "agy", "copilot"]) });
      cards.push({ id, name: pick(["Athena", "Argos", null]), session: pick(["t", null]), face: null, accent: null, jump: { enabled: pick([true, false]) } });
      if (rand() < 0.7) logged[id] = { states: [[since - 600, "working"], [since, last]], tools: [], ships: [] };
      if (last === "needs_you") want += 1;
    }
    const ships = [[NOW - 1, "pr_open", "r", "main", 1], [NOW, "ci_red", "r", "feat/x", 2]];
    const fd = fleetDay({ v: 1, start: NOW - 86400, end: NOW, sessions: logged, lock: { runs: [], queued: [] }, branch_ships: ships }, sessions, cards, NOW, TZ);
    assert.equal(needsYou(fd, NOW).length, want, `fleet ${n}`);
    assert.ok(fd.agents.every((x) => x.segments.length > 0), `fleet ${n}: every agent has a span`);
  }
});

test("the replay label always reads forward, across midnight and time zones", () => {
  for (const tz of ["America/New_York", "UTC", "Asia/Kolkata", "Pacific/Auckland"]) {
    for (let t = NOW - 86400 + 60; t <= NOW; t += 1800) {
      const label = spanLabel({ start: NOW - 86400, end: t }, true, tz);
      const times = [...label.matchAll(/(\d\d):(\d\d)/g)].map((m) => m[0]);
      const days = label.match(/\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun)\b/g) ?? [];
      assert.equal(times.length, 2, label);
      if (!days.length) assert.ok(times[0] <= times[1], `${tz}: ${label}`);
      else assert.notEqual(days[0], days[1], `${tz}: ${label}`);
    }
  }
  assert.equal(spanLabel({ start: 0, end: 1 }, false, "UTC"), "The fleet's last 24 hours");
});

test("a session's role is the same for every status: a name or a pane makes a river, else a run", () => {
  for (const name of ["", "klepsydra#656 view"]) {
    for (const tmux of [null, { pane: "%4", socket: "/tmp/tmux-1/klepsydra" }]) {
      for (const inPane of [undefined, false, true]) {
        const roles = new Set();
        for (const status of ["new", "working", "needs_you", "done", "error", "ended"]) {
          const s = { session_id: A, name, status, status_at: NOW - 100, ...(tmux ? { tmux } : {}), ...(inPane === undefined ? {} : { in_pane: inPane }) };
          roles.add(fleetDay(null, [s], [], NOW, TZ).agents[0].role);
        }
        const want = name || tmux || inPane ? "agent" : "run";
        assert.deepEqual([...roles], [want], JSON.stringify({ name, tmux, inPane }));
      }
    }
  }
});

test("a delegated job has a name and stays a run, on the wall and in the day log (#1185)", () => {
  const states = [[NOW - 900, "working"], [NOW - 60, "done"], [NOW - 30, "ended"]];
  for (const engine of ["agy", "copilot", "claude"]) {
    const who = { name: "Bug hunt", engine, repo: "klepsydra", pane: false, orch: false };
    const day = { v: 1, sessions: { [A]: { states, tools: [], ships: [], who } } };
    const s = { session_id: A, name: "Bug hunt", engine, status: "ended", status_at: NOW - 30, where: { repo: "klepsydra" } };
    // Only Claude Code titles its terminal with its name, so only its name says there is one.
    const want = engine === "claude" ? "agent" : "run";
    for (const [from, sessions] of [["the log", []], ["the wall", [s]], ["the wall, live", [{ ...s, status: "working" }]]]) {
      const [a] = fleetDay(day, sessions, [], NOW, TZ).agents;
      assert.deepEqual([a.role, a.title, a.repo, a.engine], [want, "Bug hunt", "klepsydra", engine], `${engine}, from ${from}`);
    }
    const [inPane] = fleetDay({ v: 1, sessions: { [A]: { states, tools: [], ships: [], who: { ...who, pane: true } } } }, [], [], NOW, TZ).agents;
    assert.equal(inPane.role, "agent", "a locked window is a river, as before");
  }
});

test("a PR stays with the run that opened it when an agent takes the branch over later (#1185)", () => {
  const at = (start, end, engine, pane) => ({
    states: [[start, "working"], ...(end ? [[end, "done"], [end + 60, "ended"]] : [])], tools: [], ships: [],
    who: { name: pane ? "worker" : "job", engine, repo: "k", branch: "feat/x", pane, orch: false },
  });
  const [run, agent] = ["bbbbbbbb-1111-4222-8333-444444444444", "aaaaaaaa-1111-4222-8333-444444444444"];
  const day = { v: 1, sessions: { [agent]: at(NOW - 3600, null, "claude", true), [run]: at(NOW - 9000, NOW - 7000, "copilot", false) },
    branch_ships: [[NOW - 7500, "pr_open", "k", "feat/x", 7], [NOW - 600, "ci_red", "k", "feat/x", 7]] };
  const got = fleetDay(day, [], [], NOW, TZ).agents.map((a) => [a.title, a.events.filter((e) => ["pr_open", "ci_red"].includes(e.kind)).map((e) => e.kind)]);
  assert.deepEqual(got.sort(), [["job", ["pr_open"]], ["worker", ["ci_red"]]]);
});

test("a branch's PR goes to who worked there: an agent that is still there, else the latest run (#1185)", () => {
  const who = (name, pane) => ({ name, engine: pane ? "claude" : "copilot", repo: "k", branch: "feat/x", pane, orch: false });
  const ran = (name, start, end, pane = false) => ({ states: [[start, "working"], [end, "ended"]], tools: [], ships: [], who: who(name, pane) });
  const id = (n) => `${String(n).repeat(8)}-1111-4222-8333-444444444444`;
  const holder = (sessions, at) => fleetDay({ v: 1, sessions, branch_ships: [[at, "pr_open", "k", "feat/x", 7]] }, [], [], NOW, TZ)
    .agents.find((a) => a.events.some((e) => e.kind === "pr_open"))?.title;
  assert.equal(holder({ [id(1)]: ran("worker", NOW - 9000, NOW - 8000, true), [id(2)]: ran("later job", NOW - 7000, NOW - 5000) }, NOW - 6000), "later job", "an agent that has ended made nothing after it");
  assert.equal(holder({ [id(1)]: ran("first", NOW - 9000, NOW - 5000), [id(2)]: ran("second", NOW - 7000, NOW - 5000) }, NOW - 6000), "second", "the latest of two runs");
  assert.equal(holder({ [id(1)]: ran("first", NOW - 9000, NOW - 5000), [id(2)]: ran("second", NOW - 7000, NOW - 5000) }, NOW - 7000), "second", "one that starts that very second has begun");
  const worker = { [id(1)]: ran("worker", NOW - 9000, NOW - 4800, true), [id(2)]: ran("its job", NOW - 7000, NOW - 6440) };
  assert.equal(holder(worker, NOW - 6500), "worker", "while both work, the worker, though it ends later");
  assert.equal(holder(worker, NOW - 5500), "worker", "its job over");
  const two = { [id(1)]: ran("first", NOW - 9000, NOW - 8000), [id(2)]: ran("second", NOW - 7000, NOW - 6000) };
  assert.equal(holder(two, NOW - 5000), "second", "both runs over, the latest");
  assert.equal(holder(two, NOW - 9500), "first", "neither begun, the first to start after");
  assert.equal(holder(worker, NOW - 3000), "worker", "both over, as when a PR merges after its worker has gone: never the job it handed out");
});

test("a job sent to look at a branch never takes its PR from the session whose subagent works there (#1185, #1178)", () => {
  const { day, sessions, cards } = sample();
  day.branch_ships = [[NOW - 1950, "pr_open", "klepsydra", "feat/x", 42], [NOW - 100, "ci_red", "klepsydra", "feat/x", 42]];
  Object.assign(sessions[0], { where: { repo: "klepsydra", branch: "main" }, helper_places: [{ repo: "klepsydra", branch: "feat/x", at: NOW - 3000 }] });
  const C = "cccccccc-1111-4222-8333-444444444444";
  const kinds = (fd, id) => fd.agents.find((x) => x.id === id).events.filter((e) => ["pr_open", "ci_red"].includes(e.kind)).map((e) => e.kind);
  for (const engine of ["agy", "copilot"]) {
    day.sessions[C] = { states: [[NOW - 1900, "working"]], tools: [], ships: [], who: { name: "Review", engine, repo: "klepsydra", branch: "feat/x", pane: false, orch: false } };
    const fd = fleetDay(day, sessions, cards, NOW, TZ);
    assert.deepEqual([kinds(fd, A), kinds(fd, C)], [["pr_open", "ci_red"], []], engine);
  }
  sessions[0].helper_places = [];
  assert.ok(kinds(fleetDay(day, sessions, cards, NOW, TZ), C).includes("ci_red"), "with nobody else there it keeps its own");
});

test("a run never takes the PR or red CI of an agent on its branch (#1185)", () => {
  const on = (pane, t) => ({ states: [[t, "working"]], tools: [], ships: [], who: { name: "x", engine: pane ? "claude" : "agy", repo: "klepsydra", branch: "feat/x", pane, orch: false } });
  const ships = { branch_ships: [[NOW - 100, "pr_open", "klepsydra", "feat/x", 7]] };
  const kinds = (fd, id) => fd.agents.find((a) => a.id === id).events.filter((e) => e.kind === "pr_open").length;
  // The job starts after the worker that handed it out: the latest on the branch, and still not whose PR it is.
  const both = fleetDay({ v: 1, sessions: { [A]: on(true, NOW - 5000), [B]: on(false, NOW - 500) }, ...ships }, [], [], NOW, TZ);
  assert.deepEqual([kinds(both, A), kinds(both, B)], [1, 0]);
  const alone = fleetDay({ v: 1, sessions: { [B]: on(false, NOW - 500) }, ...ships }, [], [], NOW, TZ);
  assert.equal(kinds(alone, B), 1, "a run alone on its branch, such as an API job, keeps its own");
});

test("an ask counts from its own second: a span cut at now still says who waits", () => {
  for (let lag = 0; lag <= 30; lag += 1) {
    const t = NOW - lag;
    const day = { v: 1, start: NOW - 86400, end: NOW, sessions: { [A]: { states: [[t - 600, "working"], [t, "needs_you"]], tools: [], ships: [] } }, lock: { runs: [], queued: [] }, branch_ships: [] };
    const fd = fleetDay(day, [], [], NOW, TZ);
    assert.equal(needsYou(fd, NOW).length, 1, `asked ${lag} s before the draw`);
    assert.equal(needsYou(fd, NOW)[0].since, Math.min(t, NOW - 1), "a second at the least, as its stream shows");
  }
  // From the card alone, in its own second too, and from a clock ahead of the page's.
  for (const at of [NOW, NOW + 30]) {
    const fd = fleetDay(null, [{ session_id: B, name: "x", status: "needs_you", status_at: at, tmux: { pane: "%2" } }], [], NOW, TZ);
    assert.equal(needsYou(fd, NOW).length, 1);
  }
});

test("the sample day moves up to now with every time in it, as the sample fleet does", async () => {
  const { shiftDay } = await import("./fleet/day.js");
  const { day } = sample();
  day.sessions[A].tools.push([NOW - 300, NOW - 200, "make"]);
  day.sessions[A].who = { name: "logged", face: "bf_emma", pane: true, orch: true };
  const by = 1000;
  const s = shiftDay(day, by);
  assert.deepEqual(s.sessions[A].who, day.sessions[A].who, "who a session was moves with it (#678)");
  assert.deepEqual([s.start, s.end], [day.start + by, day.end + by]);
  assert.deepEqual(s.sessions[A].states.map((x) => x[0]), day.sessions[A].states.map((x) => x[0] + by));
  assert.deepEqual(s.sessions[A].tools.at(-1), [NOW - 300 + by, NOW - 200 + by, "make"]);
  assert.deepEqual(s.sessions[A].ships, day.sessions[A].ships.map(([t, ...rest]) => [t + by, ...rest]), "ship times move, sha and repo stay");
  assert.deepEqual(s.lock.runs[0], [A, NOW - 3400 + by, NOW - 3200 + by, NOW - 3100 + by, [1]]);
  assert.deepEqual(s.lock.queued[0], [B, NOW - 300 + by]);
  assert.deepEqual(s.branch_ships.map((x) => x[0]), day.branch_ships.map((x) => x[0] + by));
  // The model from the moved day equals the model from the original, moved.
  const a = fleetDay(day, [], [], NOW, TZ);
  const b = fleetDay(s, [], [], NOW + by, TZ);
  assert.deepEqual(b.agents.map((x) => x.segments.map((g) => g.start - by)), a.agents.map((x) => x.segments.map((g) => g.start)));
});

test("a session gone from the snapshot keeps its river, character and title from the day log (#678)", () => {
  // The same session, in the snapshot and then known only by the day log's who line.
  const faceOf = (face, id) => ({ name: face === "bf_emma" ? "Athena" : "Other", face: `fleet/faces/kourai/${face}-96.webp`, accent: "#7A8B3C", id });
  const who = { name: "Orchestrator: overnight queue", face: "bf_emma", engine: "claude", repo: "fleet-briefing", branch: "main", pane: true, orch: true };
  const shape = (a) => ({ role: a.role, character: a.character, portrait: a.portrait, accent: a.accent, title: a.title, engine: a.engine, repo: a.repo, branch: a.branch, orchestrator: a.orchestrator });
  for (const [hook, card] of [["working", "working"], ["needs_you", "needs_you"], ["done", "done"], ["error", "error"], ["ended", "ended"], ["new", "working"]]) {
    const day = { v: 1, start: NOW - 86400, end: NOW, sessions: { [A]: { states: [[NOW - 7200, "working"], [NOW - 600, hook]], tools: [], ships: [], who } } };
    // Ended, the real wall has already handed her face back (reserve_heph):
    // its card is a worker's, no longer flagged orchestrator.
    const ended = card === "ended";
    const live = fleetDay(
      day,
      [{ session_id: A, status: card, status_at: NOW - 600, name: who.name, tmux: { pane: "%7" }, orchestrator: !ended, engine: "claude", where: { repo: "fleet-briefing", branch: "main" } }],
      [{ id: A, ...faceOf(ended ? "af_bella" : "bf_emma", A), session: who.name, jump: null }],
      NOW, TZ, faceOf,
    ).agents.find((x) => x.id === A);
    const gone = fleetDay(day, [], [], NOW, TZ, faceOf).agents.find((x) => x.id === A);
    assert.deepEqual(shape(gone), shape(live), `${hook}: the same river either way`);
    assert.equal(gone.role, "agent");
    assert.equal(gone.character, "Athena", "the face it wore then, from the day log");
    assert.equal(gone.orchestrator, true);
  }
});

const C = "33333333-4444-4555-8666-777777777777";
test("a day-log identity: a headless job stays a run, a face it never had stays unknown, and the snapshot wins", () => {
  const faceOf = (face) => ({ name: face, face: `${face}.webp`, accent: "#000000" });
  const day = {
    v: 1, start: NOW - 86400, end: NOW,
    sessions: {
      [A]: { states: [[NOW - 7200, "working"], [NOW - 3600, "ended"]], tools: [], ships: [], who: { engine: "claude", repo: "techne", pane: false, orch: false } },
      [B]: { states: [[NOW - 7200, "working"]], tools: [], ships: [], who: { name: "logged name", face: "bf_emma", pane: true, orch: true } },
      [C]: { states: [[NOW - 7200, "working"], [NOW - 3600, "ended"]], tools: [], ships: [], who: { pane: true, orch: false } },
    },
  };
  const fd = fleetDay(day, [{ session_id: B, status: "working", status_at: NOW - 7200, name: "live name", tmux: { pane: "%1" } }], [{ id: B, name: "Argos", session: "live name", face: "argos.webp", accent: "#CC79A7" }], NOW, TZ, faceOf);
  const job = fd.agents.find((x) => x.id === A), b = fd.agents.find((x) => x.id === B);
  assert.equal(job.role, "run");
  assert.equal(job.character, null);
  assert.equal(job.repo, "techne");
  assert.equal(fd.agents.find((x) => x.id === C).role, "agent", "a pane, even unnamed, is a river of its own");
  assert.equal(b.character, "Argos", "a session still on the wall is the wall's card");
  assert.equal(b.title, "live name");
  assert.equal(b.orchestrator, false, "the snapshot's flag, not the log's");
  // Without a resolver (an older caller), the day log still names the river.
  const bare = fleetDay(day, [], [], NOW, TZ).agents.find((x) => x.id === B);
  assert.equal(bare.title, "logged name");
  assert.equal(bare.role, "agent");
});

// Headless API jobs (#784): the day's `headless` list, as history.rs builds it
// from headless.sh's lines. The 12-20 jobs are the real ledger's.
const R895 = "c32b0987-9808-4cc2-a46d-7b0e65e0b8ad";
const F895 = "5b94ba81-7740-451b-b580-ffb32c58b4ea";
const AT_1028 = 1_797_780_480; // 2026-12-20 15:28Z, the issue's 10:28 screenshot
const job = (name, sid, start, end, state, result, usd) => ({
  name, sid, start, end, state, result, usd_micros: usd, repo: "klepsydra", branch: `headless-${name}`, model: "claude-opus-5-5",
});
const day1220 = (extra = {}) => ({
  v: 1, start: AT_1028 - 86400, end: AT_1028, sessions: {}, lock: { runs: [[R895, 1_797_772_814, 1_797_772_873, 1_797_772_966, [2]]], queued: [] }, branch_ships: [],
  headless: [
    job("review-agy-895", R895, 1_797_768_085, 1_797_773_342, "ended", "success", 6_288_403),
    job("finish-895", F895, 1_797_775_357, 1_797_777_880, "ended", "success", 3_199_698),
  ],
  ...extra,
});

test("the 12-20 API jobs are runs on the headless row, with their end and spend", () => {
  const fd = fleetDay(day1220(), [], [], AT_1028, TZ);
  assert.equal(fd.jobsRead, true);
  const runs = fd.agents.filter((a) => a.role === "run");
  assert.deepEqual(runs.map((a) => [a.id, a.title, a.engine]), [[R895, "review-agy-895", "claude"], [F895, "finish-895", "claude"]]);
  // Its heavy-lock wait (the real 12-20 one) is drawn on its lane, as a session's is.
  assert.deepEqual(span(runs[0].segments), [
    [1_797_768_085, 1_797_772_814, "working"],
    [1_797_772_814, 1_797_772_873, "lock_wait"],
    [1_797_772_873, 1_797_773_342, "working"],
    [1_797_773_342, AT_1028, "ended"],
  ]);
  assert.deepEqual(runs[0].events.map((e) => e.kind), ["lock_wait"]);
  assert.deepEqual(runs[0].job, { name: "review-agy-895", state: "ended", result: "success", usd: 6.288403, partial: false, end: 1_797_773_342 });
  // Replayed before its end, the job was still running: no final spend or result yet.
  const replay = at(fleetDay(day1220(), [], [], AT_1028, TZ), 1_797_770_000).agents.find((a) => a.id === R895);
  assert.deepEqual([replay.job.state, replay.job.usd, replay.job.result], ["running", null, null]);
  const after = at(fleetDay(day1220(), [], [], AT_1028, TZ), 1_797_774_000).agents.find((a) => a.id === R895);
  assert.equal(after.job.usd, 6.288403);
  // Its heavy-lock run names it: the gate's hold has an owner now.
  assert.equal(fd.lock.holds[0].agent_id, runs[0].id);
});

test("a running job is a live run from its start to now, with its spend so far", () => {
  const live = job("live-1", A, NOW - 900, null, "running", null, 412_000);
  const fd = fleetDay({ v: 1, sessions: {}, headless: [live] }, [], [], NOW, TZ);
  const [r] = fd.agents;
  assert.equal(r.role, "run");
  assert.deepEqual(span(r.segments), [[NOW - 900, NOW, "working"]]);
  assert.deepEqual(r.now, { state: "working", since: NOW - 900 });
  assert.equal(r.job.usd, 0.412);
  // Started this very second: no span yet, so it waits in pending.
  const fresh = fleetDay({ v: 1, sessions: {}, headless: [job("new-1", B, NOW, null, "running", null, null)] }, [], [], NOW, TZ);
  assert.deepEqual([fresh.agents.length, fresh.pending.map((p) => p.title)], [0, ["new-1"]]);
  // Past its limit with no record: drawn up to the limit, then ended, its end unknown.
  const lost = fleetDay({ v: 1, sessions: {}, headless: [job("died-1", B, NOW - 5000, NOW - 1400, "unknown", null, null)] }, [], [], NOW, TZ);
  assert.deepEqual(span(lost.agents[0].segments), [[NOW - 5000, NOW - 1400, "working"], [NOW - 1400, NOW, "ended"]]);
  assert.equal(lost.agents[0].job.state, "unknown");
});

test("a job whose config folder runs the hooks stays one run: its lane, named for the job", () => {
  // The session logged states (hooks in its config folder) and named itself, which alone would make it a river.
  const day = {
    v: 1, sessions: { [A]: { states: [[NOW - 900, "working"], [NOW - 60, "ended"]], tools: [], ships: [], who: { name: "orch-ish", pane: false, orch: false } } },
    headless: [job("hooked-1", A, NOW - 900, NOW - 60, "ended", "success", 1_000_000)],
  };
  const fd = fleetDay(day, [], [], NOW, TZ);
  assert.equal(fd.agents.length, 1);
  const [a] = fd.agents;
  assert.deepEqual([a.id, a.role, a.title, a.job.usd], [A, "run", "hooked-1", 1]);
  assert.deepEqual(span(a.segments), [[NOW - 900, NOW - 60, "working"], [NOW - 60, NOW, "ended"]]);
  // A job with no session id is its own run, keyed by its name.
  const noSid = fleetDay({ v: 1, sessions: {}, headless: [job("old-1", "", NOW - 900, NOW - 60, "ended", "timeout", null)] }, [], [], NOW, TZ);
  assert.deepEqual([noSid.agents[0].id, noSid.agents[0].job.usd], ["headless:old-1", null]);
});

test("a day that cannot say which API jobs ran reads unknown, never none", () => {
  assert.equal(fleetDay(null, [], [], NOW, TZ).jobsRead, false);
  assert.equal(fleetDay({ v: 1, sessions: {} }, [], [], NOW, TZ).jobsRead, false);
  assert.equal(fleetDay({ v: 1, sessions: {}, headless: [] }, [], [], NOW, TZ).jobsRead, true);
  assert.equal(at(fleetDay(day1220(), [], [], AT_1028, TZ), AT_1028 - 3600).jobsRead, true);
  // The sample day moves its jobs with it, and a day without a list stays without one.
  const moved = shiftDay(day1220(), 100);
  assert.deepEqual(moved.headless.map((j) => [j.start, j.end]), [[1_797_768_185, 1_797_773_442], [1_797_775_457, 1_797_777_980]]);
  assert.equal(shiftDay({ ...day1220(), headless: [job("r", A, 10, null, "running", null, null)] }, 5).headless[0].end, null);
  assert.equal("headless" in shiftDay({ v: 1, start: 0, end: 1, sessions: {} }, 5), false);
});

test("the headless row's right edge names a lone run and its spend, else the count and the API jobs' spend", () => {
  const job = (usd) => ({ name: "j", state: "running", result: null, usd, partial: false, end: null });
  assert.equal(runsEdge([]), null);
  assert.deepEqual(runsEdge([{ title: "finish-640", job: job(1.2314) }]), { strong: "finish-640", detail: "$1.23 so far" });
  assert.deepEqual(runsEdge([{ title: "agy", job: null }]), { strong: "agy", detail: "live" });
  assert.deepEqual(runsEdge([{ title: "a", job: job(1.5) }, { title: "agy", job: null }, { title: "b", job: job(12.25) }]), { strong: "3", detail: "live, API jobs $13.8 so far" });
  assert.deepEqual(runsEdge([{ title: "a", job: null }, { title: "b", job: job(null) }]), { strong: "2", detail: "live" });
  // A floor's cost (a resume that ended with no result) is carried from the day.
  const fd = fleetDay({ v: 1, sessions: {}, headless: [{ ...job(null), name: "p", sid: "", start: NOW - 900, end: NOW - 60, state: "ended", result: "no result", usd_micros: 1_000_000, usd_partial: true }] }, [], [], NOW, TZ);
  assert.deepEqual([fd.agents[0].job.usd, fd.agents[0].job.partial], [1, true]);
  assert.deepEqual([jobSpend(fd.agents[0].job, false), jobSpend({ ...job(6.2884), state: "ended" }, false), jobSpend(job(0.41), true), jobSpend(job(null), true), jobSpend(null, false)], ["$1.00+", "$6.29", "$0.41 so far", null, null]);
  // Between runs a job's hook lane may idle; the job still runs.
  assert.equal(jobSpend({ ...job(0.41), state: "running" }, false), "$0.41 so far");
});

test("the day's API spend in all is a floor while any job runs, is a floor or has no cost yet", () => {
  const j = (usd, state = "ended", partial = false) => ({ name: "j", state, result: null, usd, partial, end: null });
  assert.equal(spendTotal([]), null);
  assert.equal(spendTotal([null, j(null)]), null);
  assert.equal(spendTotal([j(6.2884), j(3.1997), null]), "$9.49");
  assert.equal(spendTotal([j(6.2884), j(1.23, "running")]), "$7.52+");
  assert.equal(spendTotal([j(6.2884), j(1, "ended", true)]), "$7.29+");
  assert.equal(spendTotal([j(6.2884), j(null)]), "$6.29+");
});
