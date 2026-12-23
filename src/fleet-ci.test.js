import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { backlogView, ciView } from "./fleet/ci.js";

const read = (f) => readFileSync(new URL(f, import.meta.url), "utf8");
const red = (over = {}) => ({
  repo: "pharos", workflow: "CI", branch: "main", pr: null, conclusion: "failure",
  url: "https://github.com/ajbarea/pharos/actions/runs/5",
  failing: { job: "test", step: "pytest" },
  triage: { state: "done", cause: "test_croissant fails", location: "tests/test_c.py:12" },
  ...over,
});

test("without a CI watch the button stays hidden", () => {
  for (const v of [null, undefined, "x", 3]) assert.equal(ciView(v).hidden, true);
});

test("all green says so, with the Dependabot runs kept for the morning", () => {
  const v = ciView({ repos: 14, red: [], dependabot: 2, unread: 0, stale: false });
  assert.deepEqual([v.hidden, v.label, v.tone], [false, "CI ok", "ok"]);
  assert.equal(v.title, "CI green across 14 repos");
  assert.equal(v.note, "2 Dependabot runs for the morning");
});

test("all green with nothing to note keeps the bar quiet (#248)", () => {
  const v = ciView({ repos: 14, red: [], dependabot: 0, unread: 0, stale: false });
  assert.deepEqual([v.hidden, v.label, v.tone], [true, "CI ok", "ok"]);
  assert.equal(ciView({ repos: 14, red: [], dependabot: 0, unread: 0, stale: true }).hidden, false, "a stale watch still shows");
});

test("a red run names its repo, workflow, branch or PR, failing step and triaged cause", () => {
  const v = ciView({ repos: 14, red: [red(), red({ repo: "klepsydra", pr: 160, triage: { state: "unavailable" } })], dependabot: 0, unread: 1 });
  assert.deepEqual([v.label, v.tone], ["CI 2 red", "red"]);
  assert.deepEqual(v.rows[0], {
    head: "pharos · CI · main", step: "test › pytest",
    cause: "test_croissant fails (tests/test_c.py:12)", url: "https://github.com/ajbarea/pharos/actions/runs/5",
  });
  assert.equal(v.rows[1].head, "klepsydra · CI · PR #160");
  assert.match(v.rows[1].cause, /not installed/);
  assert.equal(v.note, "1 repo not read");
});

test("only a github.com link is a link", () => {
  assert.equal(ciView({ red: [red({ url: "javascript:alert(1)" })] }).rows[0].url, null);
});

test("a watch that stopped reporting says so before anything else", () => {
  const v = ciView({ repos: 14, red: [red()], stale: true, age_minutes: 17 });
  assert.deepEqual([v.label, v.tone], ["CI ?", "stale"]);
  assert.match(v.note, /17m old/);
  assert.equal(v.rows.length, 1, "its last reading still shows");
});

test("the wall wires the button to the app and the phone, and the app registers the command", () => {
  const wall = read("./fleet/wall.js");
  assert.match(wall, /if \(inTauri\) follow\("ci_subscribe", showCi\)/);
  assert.match(wall, /showBacklog\(view\?\.backlog, view\?\.stale, view\?\.age_minutes\)/);
  assert.match(wall, /if \(served && "ci" in \(message \?\? \{\}\)\) showCi\(message\.ci\);/);
  const html = read("./wall.html");
  assert.match(html, /<button type="button" id="ci-open" popovertarget="ci" data-phone hidden>CI<\/button>/, "shown on the phone too");
  assert.match(html, /<button type="button" id="backlog-open" popovertarget="backlog" data-phone hidden>/, "shown on the phone too");
  assert.ok(html.indexOf('id="ci-open"') < html.indexOf('class="tools"'), "outside the desktop tool group, which the phone hides");
  assert.match(read("../src-tauri/src/main.rs"), /fleet::queue_subscribe,\s*fleet::needs_subscribe,\s*fleet::ci_subscribe,/);
  assert.match(read("../src-tauri/src/main.rs"), /fleet::start_ci\(app\.handle\(\), klepsydra_dir\(app\.handle\(\)\)\);/);
});

test("a triage waiting for an account with room says so", () => {
  const v = ciView({ repos: 1, red: [red({ triage: { state: "waiting" } })] });
  assert.match(v.rows[0].cause, /waits for an account with room/);
});

test("the backlog line shows 24-hour changes and keeps per-repo counts", () => {
  const v = backlogView({
    issues: 8, prs: 4, queue: 3, yours: 1,
    changes: { issues: -2, prs: 1, queue: null, yours: 0, window_s: 86460 },
    repos: [{ repo: "klepsydra", issues: 5, prs: 2 }],
  });
  assert.equal(v.label, "Open: 8 issues (−2) · 4 PRs (+1) · 3 queue (?) · 1 yours (0)");
  assert.equal(v.tone, "ok");
  assert.equal(v.title, "Changes compare complete samples 24h 1m apart.");
  assert.deepEqual(v.rows, [{ repo: "klepsydra", issues: 5, prs: 2 }]);
  assert.equal(v.hidden, false);
});

test("missing repo totals withhold every trend, even with nothing unread", () => {
  const v = backlogView({
    issues: null, prs: null, queue: 3, yours: 1, unread: 0,
    changes: { issues: -2, prs: 1, queue: 0, yours: 0, window_s: 86460 },
    repos: [],
  });
  assert.equal(v.label, "Open: ? issues (?) · ? PRs (?) · 3 queue (?) · 1 yours (?)");
});

test("a stale backlog says its age and withholds trends", () => {
  const v = backlogView(
    {
      issues: 8, prs: 4, queue: 3, yours: 1,
      changes: { issues: -2, prs: 1, queue: 2, yours: 3, window_s: 86460 },
      repos: [{ repo: "klepsydra", issues: 5, prs: 2 }],
    },
    { stale: true, ageMinutes: 17 },
  );
  assert.equal(v.label, "Open (stale 17m): 8 issues (?) · 4 PRs (?) · 3 queue (?) · 1 yours (?)");
  assert.equal(v.tone, "stale", "Today's quiet bar shows it again");
  assert.equal(
    v.title,
    "The CI watch last reported 17m ago; backlog totals may be outdated, and trend changes are withheld.",
  );
});

test("a partial backlog hides fleet totals and all changes", () => {
  const v = backlogView({
    issues: 8, prs: 4, queue: 3, yours: 1, unread: 1,
    changes: { issues: -2, prs: 1, queue: 2, yours: 3 },
    repos: [{ repo: "klepsydra", issues: 5, prs: 2 }],
  });
  assert.equal(v.label, "Open: ? issues (?) · ? PRs (?) · 3 queue (?) · 1 yours (?)");
  assert.equal(
    v.title,
    "1 active repository could not be read; issue and PR totals are unknown, and all 24-hour changes are withheld.",
  );
  assert.deepEqual(v.rows, [{ repo: "klepsydra", issues: 5, prs: 2 }]);
});

test("a missing briefing count withholds trends but keeps repo totals", () => {
  const v = backlogView({
    issues: 8, prs: 4, queue: null, yours: 1, unread: 0,
    changes: { issues: -2, prs: 1, queue: null, yours: 3, window_s: null },
    repos: [{ repo: "klepsydra", issues: 5, prs: 2 }],
  });
  assert.equal(v.label, "Open: 8 issues (?) · 4 PRs (?) · ? queue (?) · 1 yours (?)");
  assert.equal(v.tone, "warn");
  assert.equal(v.title, "The queue or to-do file could not be read; all 24-hour changes are withheld.");
});

test("the completeness marker overrides otherwise valid-looking trend inputs", () => {
  const v = backlogView({
    complete: false,
    issues: 8, prs: 4, queue: 3, yours: 1, unread: 0,
    changes: { issues: -2, prs: 1, queue: 2, yours: 3, window_s: 86460 },
    repos: [],
  });
  assert.equal(v.label, "Open: 8 issues (?) · 4 PRs (?) · 3 queue (?) · 1 yours (?)");
  assert.equal(v.title, "The queue or to-do file could not be read; all 24-hour changes are withheld.");
});

test("the backlog line stays hidden before the watcher has written it", () => {
  for (const value of [null, undefined, "no data", []]) {
    assert.equal(backlogView(value).hidden, true);
  }
});
