import { test } from "node:test";
import assert from "node:assert/strict";
import { accountInUse, isOld, openRows, phoneCounts, statusView, taskNow, restRows, usageSplit } from "./fleet/phonebar.js";
import { clockAt } from "./fleet/chips.js";
import { ciView } from "./fleet/ci.js";
import { healthView } from "./fleet/health.js";
import { toRows } from "./gauge.js";

const NOW = 1_800_000_000_000;
const check = (status) => ({ status, check: "c", detail: "" });
const ci = (red = 0, more = {}) => ciView({ repos: 14, red: Array.from({ length: red }, () => ({ repo: "r" })), ...more });
const health = (...states) => healthView({ checks: states.map(check) });

test("the header counts only what there is, the most urgent first, and a fleet at rest is still water", () => {
  const { counts, still } = phoneCounts({ needs: 3, working: 8, done: 2, error: 1, idle: 0 });
  assert.deepEqual(counts.map((c) => `${c.n} ${c.label}`), ["3 blocked", "1 error", "8 working", "2 done"]);
  assert.equal(still, false);
  for (const key of ["needs", "error", "working"]) assert.equal(phoneCounts({ [key]: 1, done: 2 }).still, false, key);
  assert.deepEqual(phoneCounts({ needs: 0, working: 0, done: 2, error: 0, idle: 1 }).still, true);
  assert.deepEqual(phoneCounts({}), { counts: [], still: true });
  const crashed = phoneCounts({ done: 2, idle: 3 }, 1);
  assert.deepEqual(crashed.counts.map((c) => `${c.n} ${c.label}`), ["1 silent", "2 done", "2 idle or ended"]);
  assert.equal(crashed.still, false, "a session with no word is not calm");
});

test("the one status button names the most urgent thing and counts the other", () => {
  const cases = [
    [{ ci: ci(1), health: health("FAIL", "warn") }, "CI 1 red +1", "red"],
    [{ ci: ci(), health: health("FAIL") }, "Fleet 1 failing", "red"],
    [{ ci: ci(0, { stale: true }), health: health("FAIL") }, "Fleet 1 failing +1", "red"],
    [{ ci: ci(), health: health("warn", "warn", "ok") }, "Fleet 2 warnings", "warn"],
    [{ ci: ci(0, { stale: true }), health: health("ok") }, "CI ?", "stale"],
  ];
  for (const [views, text, tone] of cases) {
    const v = statusView(views);
    assert.deepEqual([v.text, v.tone, v.hidden], [text, tone, false]);
    assert.ok(v.label.startsWith(text), "its name starts with the words on it (WCAG 2.5.3)");
  }
  assert.match(statusView(cases[0][0]).label, /CI 1 red and Fleet 1 failing/);
});

test("quiet, the button is a check only when CI and the fleet were both read and are well", () => {
  const well = statusView({ ci: ci(), health: health("ok") });
  assert.deepEqual([well.text, well.mark, well.hidden], ["", "ok", false]);
  for (const views of [{ ci: ci() }, { health: health("ok") }, { ci: ciView(null), health: health("ok") }]) {
    const v = statusView(views);
    assert.equal(v.mark, "info");
    assert.doesNotMatch(v.label, /well/);
    assert.match(v.label, /no (CI|fleet) reading/, "it says which is missing");
  }
  const parts = [
    [{ ci: ci(0, { unread: 14 }), health: health("ok") }, "CI 14 not read"],
    [{ ci: ci(0, { unread: 1 }), health: health("ok") }, "CI 1 not read"],
    [{ ci: ci(0, { repos: 0 }), health: health("ok") }, "CI ?"],
    [{ ci: ciView({}), health: health("ok") }, "CI ?"],
    [{ ci: ci(), health: health() }, "Fleet ?"],
    [{ ci: ci(), health: health("ok", "odd") }, "Fleet ?"],
    [{ ci: ci(1, { unread: 3 }), health: health("ok") }, "CI 1 red"],
  ];
  for (const [views, text] of parts) {
    const v = statusView(views);
    assert.deepEqual([v.text, v.mark], [text, "info"], "a reading with a gap is never well");
    assert.ok(v.tone, text);
  }
  assert.equal(statusView({ ci: ci(), health: healthView({ checks: [check("ok")], odd: 1 }) }).text, "Fleet ?", "a check the server could not read");
  const part = statusView({ ci: ci(), health: health("ok"), backlog: { label: "Open", tone: "warn" } });
  assert.deepEqual([part.mark, /well/.test(part.label), /open work read in part/.test(part.label)], ["info", false, true]);
  assert.equal(statusView({ ci: ci(), health: health("ok"), backlog: { label: "Open", tone: "ok" } }).mark, "ok");
  const down = statusView({ ci: ci(), health: health("ok"), link: false });
  assert.equal(down.mark, "info", "no check while the link that brings the readings is down");
  assert.doesNotMatch(down.label, /well/);
  assert.match(down.label, /out of date/);
  assert.equal(statusView({}).hidden, true, "nothing to open");
  assert.equal(statusView({ news: true }).hidden, false);
  assert.match(statusView({ ci: ci(), health: health("ok"), news: true }).label, /Something new/, "the dot is in the name too");
});

const reading = (account, label, ago, windows, harness) => ({
  account, label, harness, observed_at: NOW / 1000 - ago, written_at: NOW / 1000 - ago,
  windows: Object.fromEntries(Object.entries(windows).map(([k, [used_percentage, t]]) => [k, { used_percentage, resets_at: NOW / 1000 + t }])),
});
const rows = () => toRows([
  reading("a1", "Lab team", 60, { five_hour: [17, 6000], seven_day: [40, 90000] }),
  reading("a2", "Personal", 600, { five_hour: [55, 3600], seven_day: [50, 90000] }),
  reading("a3", "Google", 22 * 3600, { five_hour: [40, -3600], seven_day: [56, 90000] }, "agy"),
  reading("a4", "Copilot", 1, { ai_credits: [10, 90000] }, "copilot"),
], NOW);

test("the page shows the orchestrator's account, else the one read last, never one that is only polled", () => {
  assert.equal(accountInUse(rows(), { account: { label: "Personal" } }), "a2");
  assert.equal(accountInUse(rows(), null), "a1");
  assert.equal(accountInUse(rows(), { account: { label: "Gone" } }), "a1");
  assert.equal(accountInUse(rows(), { account: { label: "Google" } }), "a1", "another engine's account of the same name");
  const twins = rows().map((r) => ({ ...r, accountLabel: "Personal" }));
  assert.equal(accountInUse(twins, { account: { id: "a2", label: "Personal" } }), "a2", "two accounts of one label");
  assert.equal(accountInUse(rows(), { account: { id: "a3", label: "Google" } }), "a3", "an orchestrator on another engine");
  assert.equal(accountInUse(rows(), { account: { id: "gone", label: "Personal" } }), "a1", "an account with no reading lends no other its place");
  assert.equal(accountInUse(rows().filter((r) => r.account === "a4")), "a4", "all there is");
  assert.equal(accountInUse([]), null);
});

test("the Usage sheet holds every row once: the account in use, the current ones, then the old", () => {
  const all = rows();
  const split = usageSplit(all, { account: { label: "Personal" } }, NOW);
  assert.deepEqual(split.now.map((r) => r.key), ["a2:five_hour", "a2:seven_day"]);
  assert.deepEqual([...new Set(split.all.map((r) => r.account))], ["a2", "a4", "a1", "a3"]);
  assert.equal(split.all.length, all.length);
});

test("a reading is old past three hours, of no known age, or once its window has ended", () => {
  const row = (ago, state = "live") => ({ state, readAt: NOW / 1000 - ago });
  assert.equal(isOld(row(3 * 3600), NOW), false);
  assert.equal(isOld(row(3 * 3600 + 1), NOW), true);
  assert.equal(isOld(row(NaN), NOW), true);
  assert.equal(isOld(row(5, "reset"), NOW), true);
});

test("Open work lists the most first, each repo with its own change, and no repo with nothing", () => {
  const repos = [
    { repo: "b", issues: 1, prs: 1, issues_change: 0, prs_change: null },
    { repo: "none", issues: 0, prs: 0, issues_change: 0, prs_change: 0 },
    { repo: "closed", issues: 0, prs: 0, issues_change: -4, prs_change: 0 },
    { repo: "a", issues: 2, prs: 0 },
    { repo: "big", issues: 320, prs: 8, issues_change: 12, prs_change: -2 },
  ];
  const { rows: got, known } = openRows({ repos });
  assert.deepEqual(got.map((r) => r.repo), ["big", "a", "b", "closed"]);
  assert.deepEqual([got[0].issuesChange, got[0].prsChange, got[2].issuesChange, got[3].issuesChange], ["+12", "−2", "", "−4"]);
  assert.equal(known, true);
  assert.deepEqual([got[1].issuesChange, got[2].prsChange], ["?", "?"], "a repo with no sample yet is not one with no change");
  const old = openRows({ repos }, { stale: true });
  assert.deepEqual([old.known, old.rows.map((r) => r.repo), old.rows[0].issuesChange], [false, ["big", "a", "b"], ""], "a stale reading claims no change");
  assert.equal(openRows({ repos: [{ repo: "a", issues: 2, prs: 0 }] }).known, false);
  assert.deepEqual(openRows({ repos: [{ repo: "a", issues: 2, prs: 0, behind_minutes: 12 }, { repo: "b", issues: 1, prs: 0, behind_minutes: null }] }).rows.map((r) => r.age), ["read 12m ago", ""]);
  for (const odd of [null, {}, { repos: { a: 1 } }]) assert.deepEqual(openRows(odd), { rows: [], known: false });
});

test("a card's title is its last brief, the orchestrator's is his standing job, and else the session's name", () => {
  assert.equal(taskNow({ name: "first", task: "second" }), "second");
  assert.equal(taskNow({ name: "first", task: null }), "first");
  assert.equal(taskNow({ name: "first" }, true), "Running the fleet");
  assert.equal(taskNow({ name: "first", task: "a brief" }, true), "a brief");
  assert.equal(taskNow({}), null);
});

// ── accounts that are out (#1274) ───────────────────────────────────────────
test("the phone's rows: accounts that are out last, soonest back first, each with every window (#1274)", () => {
  const at = NOW / 1000;
  const one = (account, ago, windows) => ({ account, label: account, written_at: at - ago, observed_at: at - ago,
    windows: Object.fromEntries(Object.entries(windows).map(([k, [pct, left]]) => [k, { used_percentage: pct, resets_at: at + left }])) });
  const payload = (agoB = 20) => [one("a", 9000, { five_hour: [4, 90], seven_day: [100, 90_000] }), one("b", agoB, { five_hour: [100, 7200], seven_day: [30, 90_000] }), one("c", 50, { five_hour: [5, 90] })];
  const keys = (list) => list.map((r) => r.key);
  const rows = toRows(payload(), NOW);
  const rest = restRows(rows, rows, NOW);
  assert.deepEqual(keys(rest.open), ["c:five_hour"]);
  assert.deepEqual(keys(rest.resting), ["b:five_hour", "b:seven_day", "a:seven_day", "a:five_hour"], "the window it waits for first");
  assert.equal(rest.open.length + rest.resting.length, rows.length, "nothing lost");
  const said = Object.fromEntries(rest.resting.map((r) => [r.key, r.short]));
  assert.equal(said["b:five_hour"], clockAt(at + 7200, NOW, { brief: true }));
  assert.equal(said["a:seven_day"], `${clockAt(at + 90_000, NOW, { brief: true })} · 2h old`, "an old reading still says so");
  assert.equal(said["b:seven_day"], "1d 1h", "a window with room keeps its countdown");
  const only = rows.filter((r) => r.account === "b");
  const page = restRows(only, rows, NOW);
  assert.deepEqual([keys(page.resting), page.resting.some((r) => r.next)], [["b:five_hour", "b:seven_day"], false], "on the page alone, yet another account has room");
  assert.ok(restRows(only, only, NOW).resting.every((r) => r.next), "no account has room: the first back reads whole");
  assert.deepEqual(restRows([], [], NOW), { open: [], resting: [] });
  // Back in one minute, whichever was read last.
  for (const ago of [1, 9999]) {
    const twins = toRows([one("x", 50, { five_hour: [100, 7200] }), one("y", ago, { five_hour: [100, 7200] })], NOW);
    assert.deepEqual(keys(restRows(twins, twins, NOW).resting), ["x:five_hour", "y:five_hour"]);
  }
});
