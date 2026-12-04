import { test } from "node:test";
import assert from "node:assert/strict";
import { at, fleetDay, fold, goneStill, merge, needsYou, paint, replayAt, shipped, spanLabel } from "./fleet/day.js";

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
    lock: { runs: [[A, NOW - 3400, NOW - 3200, NOW - 3100, 1]], queued: [[B, NOW - 300]] },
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
  assert.deepEqual(fd.lock.holds, [{ start: NOW - 3200, end: NOW - 3100, agent_id: A, target: "" }]);
  assert.deepEqual(fd.lock.waits, [
    { start: NOW - 3400, end: NOW - 3200, agent_id: A },
    { start: NOW - 300, end: NOW, agent_id: B },
  ]);
});

test("an empty or missing day still draws the cards", () => {
  const { sessions, cards } = sample();
  for (const day of [null, {}, { sessions: {} }]) {
    const fd = fleetDay(day, sessions, cards, NOW, TZ);
    assert.equal(fd.agents.length, 2);
    assert.deepEqual(fd.lock, { holds: [], waits: [] });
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
  assert.match(src, /function kick\(\) \{ if \(!raf && !resting\(\) && !root\.hidden && S\.win\) raf = requestAnimationFrame\(frame\); \}/);
  assert.match(src, /const moving = !reduceMQ\.matches;/);
  assert.match(src, /if \(\(moving \|\| held\.size\) && !root\.hidden && !resting\(\)\) \{\n\s+if \(!raf\) raf = requestAnimationFrame\(frame\);/, "with reduced motion, a frame only while a key is held; never a second loop (the browser case holds D)");
  const hide = src.slice(src.indexOf("function hide()"), src.indexOf("return { update"));
  assert.match(hide, /cancelAnimationFrame\(raf\)/);
  assert.match(src, /const rest = \(\) => \{ if \(resting\(\)\) \{ cancelAnimationFrame\(raf\)/);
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

test("an ask counts from its own second: a span cut at now still says who waits", () => {
  for (let lag = 0; lag <= 30; lag += 1) {
    const t = NOW - lag;
    const day = { v: 1, start: NOW - 86400, end: NOW, sessions: { [A]: { states: [[t - 600, "working"], [t, "needs_you"]], tools: [], ships: [] } }, lock: { runs: [], queued: [] }, branch_ships: [] };
    const fd = fleetDay(day, [], [], NOW, TZ);
    assert.equal(needsYou(fd, NOW).length, 1, `asked ${lag} s before the draw`);
    assert.equal(needsYou(fd, NOW)[0].since, t);
  }
  // From the card alone, in its own second too.
  const fd = fleetDay(null, [{ session_id: B, name: "x", status: "needs_you", status_at: NOW, tmux: { pane: "%2" } }], [], NOW, TZ);
  assert.equal(needsYou(fd, NOW).length, 1);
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
  assert.deepEqual(s.lock.runs[0], [A, NOW - 3400 + by, NOW - 3200 + by, NOW - 3100 + by, 1]);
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
