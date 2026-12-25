import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { backlogView, ciView, repoRows, workView } from "./fleet/ci.js";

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
  assert.ok(html.indexOf('id="ci-open"') < html.indexOf('class="tools"'), "outside the desktop tool group, which the phone hides");
  assert.match(read("../src-tauri/src/main.rs"), /fleet::queue_subscribe,\s*fleet::needs_subscribe,\s*fleet::ci_subscribe,/);
  assert.match(read("../src-tauri/src/main.rs"), /fleet::start_ci\(app\.handle\(\), klepsydra_dir\(app\.handle\(\)\)\);/);
});

test("a triage waiting for an account with room says so", () => {
  const v = ciView({ repos: 1, red: [red({ triage: { state: "waiting" } })] });
  assert.match(v.rows[0].cause, /waits for an account with room/);
});

test("the phone's backlog line shows 24-hour changes", () => {
  const v = backlogView({
    issues: 8, prs: 4, queue: 3, yours: 1,
    changes: { issues: -2, prs: 1, queue: null, yours: 0, window_s: 86460 },
    repos: [{ repo: "klepsydra", issues: 5, prs: 2 }],
  });
  assert.equal(v.label, "Open: 8 issues (−2) · 4 PRs (+1) · 3 queue (?) · 1 yours (0)");
  assert.equal(v.tone, "ok");
  assert.equal(v.title, "Changes compare complete samples 24h 1m apart.");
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
  assert.equal(v.tone, "stale", "the phone's status button says it is not whole");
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

// A whole reading: every repo read, both briefing files too, and one a day before it.
const work = (over = {}) => ({
  issues: 13, prs: 4, queue: 3, yours: 1, unread: 0, unread_repos: [], complete: true,
  changes: { issues: -2, prs: 1, queue: 0, yours: 0, window_s: 89340 },
  repos: [
    { repo: "quiet", full_name: "ajbarea/quiet", issues: 0, prs: 0, issues_change: 0, prs_change: 0 },
    { repo: "busy", full_name: "ajbarea/busy", issues: 9, prs: 2, issues_change: -3, prs_change: 1 },
    { repo: "ldqis", full_name: "ldqis/ldqis", issues: 2, prs: 1, issues_change: 1, prs_change: 0 },
    { repo: "arete", full_name: null, issues: 2, prs: 1, issues_change: null, prs_change: null },
  ],
  ...over,
});

test("Open work lists every repo, the one with nothing too: the biggest backlog first, then by name", () => {
  const v = workView(work());
  assert.deepEqual(v.rows.map((r) => [r.repo, r.issues, r.prs]), [["busy", 9, 2], ["arete", 2, 1], ["ldqis", 2, 1], ["quiet", 0, 0]]);
  assert.deepEqual(v.rows.map((r) => r.fullName), ["ajbarea/busy", null, "ldqis/ldqis", "ajbarea/quiet"], "an owner is what GitHub gave, or not known");
  const pulls = { repos: [{ repo: "a", issues: 3, prs: 0 }, { repo: "b", issues: 1, prs: 3 }] };
  assert.deepEqual(repoRows(pulls).map((r) => r.repo), ["b", "a"], "a PR counts as much as an issue");
  assert.deepEqual([v.total.partial, v.total.issues, v.total.prs], [false, 13, 4]);
  assert.deepEqual([v.tone, v.sum], ["ok", "13 issues and 4 PRs open"]);
  assert.equal(v.name, "Open work: 13 issues and 4 pull requests open");
  assert.equal(v.tip, "Open work: 13 issues, 4 PRs");
  assert.equal(workView(work({ issues: 1, prs: 1 })).sum, "1 issue and 1 PR open");
  assert.doesNotMatch(JSON.stringify(v), /queue|yours/, "those have places of their own");
});

test("Open work shows the day's change only from a reading that can be trusted", () => {
  const changes = (v) => [...v.rows.flatMap((r) => [r.issuesChange, r.prsChange]), v.total.issuesChange, v.total.prsChange];
  const v = workView(work());
  assert.deepEqual(changes(v), ["−3", "+1", "?", "?", "+1", "", "", "", "−2", "+1"], "no change is blank, and a repo with no count of the day before says so");
  assert.deepEqual([v.notes, v.window], [["Small figures: the change in about 24 hours."], "Compared with the counts of 24h 49m ago."]);
  for (const [why, doubted] of [
    ["stale", workView(work(), { stale: true, ageMinutes: 17 })],
    ["a repo not read", workView(work({ unread: 1 }))],
    ["not complete", workView(work({ complete: false }))],
    ["no reading of a day before", workView(work({ changes: { issues: 5, window_s: null } }))],
  ]) {
    assert.ok(changes(doubted).every((c) => c === ""), why);
    assert.equal(doubted.window, "", why);
  }
});

test("a repo that was not read leaves the rest whole: a floor for the total, and its name", () => {
  const v = workView(work({ issues: null, prs: null, unread: 1, unread_repos: ["phalanx-fl"], complete: false }));
  assert.equal(v.tone, "partial");
  assert.equal(v.rows.length, 4, "every repo that was read keeps its row");
  assert.deepEqual(v.unread, ["phalanx-fl"]);
  assert.deepEqual([v.total.partial, v.total.issues, v.total.prs], [true, 13, 4]);
  assert.equal(v.sum, "At least 13 issues and 4 PRs open");
  assert.deepEqual(v.notes, ["Not read this time: phalanx-fl."]);
  assert.equal(v.name, "Open work: at least 13 issues and 4 pull requests open, 1 repository not read");
  assert.deepEqual(workView(work({ unread: 2, unread_repos: undefined })).notes, ["Not read this time: 2 repositories."], "an app that names none counts them");
  assert.deepEqual(workView(work({ unread: 3, unread_repos: ["a", "b"] })).notes, ["Not read this time: a, b, 1 more repository."]);
  assert.deepEqual(workView(work({ unread: 1, unread_repos: ["a", "b"] })).notes, ["Not read this time: a, b."], "more names than the count");
  assert.equal(workView(work({ issues: 99, prs: 99, unread: 1 })).total.issues, 13, "a total given beside a repo not read is not believed");
});

test("with no repo read at all, or no total and no rows, Open work claims no count", () => {
  for (const [why, over] of [["every repo failed", { issues: null, prs: null, unread: 2, unread_repos: ["a", "b"] }], ["no totals", { issues: null, prs: null }], ["totals beside a repo not read", { unread: 1 }]]) {
    const v = workView(work({ ...over, repos: [] }));
    assert.deepEqual([v.tone, v.sum, v.total, v.name, v.tip], ["partial", "No repository was read", null, "Open work: no repository was read", "Open work: no repository was read"], why);
  }
  assert.equal(workView(work({ issues: 0, prs: 0, repos: [] })).sum, "0 issues and 0 PRs open", "a watch over no repo has none open");
});

test("the note under the table says why there is no change", () => {
  assert.deepEqual(workView(work({ queue: null, complete: false })).notes, ["The reading is not whole, so the day's change is left out."]);
  assert.deepEqual(workView(work({ changes: {} })).notes, ["The change in 24 hours shows once there is a reading from a day before."]);
});

test("a stale reading says how old it is, and an unread briefing file does not make the counts look partial", () => {
  const old = workView(work(), { stale: true, ageMinutes: 77 });
  assert.deepEqual([old.tone, old.sum], ["stale", "13 issues and 4 PRs open, last read 1h 17m ago"]);
  assert.deepEqual(old.notes, ["The CI watch stopped reporting, so these counts may be out of date."]);
  assert.match(old.name, /, last read 1h 17m ago$/);
  assert.match(old.tip, /, last read 1h 17m ago$/);
  assert.match(workView(work(), { stale: true }).sum, /last read at least 15m ago$/);
  const both = workView(work({ unread: 1, unread_repos: ["x"] }), { stale: true, ageMinutes: 20 });
  assert.deepEqual([both.tone, both.notes.length, both.sum], ["stale", 2, "At least 13 issues and 4 PRs open, last read 20m ago"]);
  assert.equal(workView(work({ queue: null, complete: false })).tone, "ok", "queue.md is not GitHub's");
});

test("with no reading Open work says so and claims no count", () => {
  for (const value of [null, undefined, "no data", []]) {
    const v = workView(value);
    assert.deepEqual([v.tone, v.sum, v.total, v.rows, v.unread], ["none", "No reading yet", null, [], []]);
    assert.equal(v.name, "Open work: no reading yet");
  }
});

test("a repo's row takes only what is a count, a change or a name", () => {
  const [r, ...rest] = repoRows({ repos: [{ repo: "a", issues: -1, prs: "4", issues_change: 1.5 }, { repo: "" }, { issues: 3 }, null] });
  assert.deepEqual([r, rest], [{ repo: "a", fullName: null, issues: null, prs: null, issuesChange: null, prsChange: null }, []]);
  assert.equal(workView(work({ repos: [{ repo: "a", issues: null, prs: 1 }] })).tone, "partial");
});

test("the bar's one Open work control is an icon outside what More tucks away, and opens the shared panel", () => {
  const html = read("./wall.html");
  const button = html.match(/<button type="button" id="work-open"[^>]*>/)[0];
  assert.match(button, /class="bar-icon" aria-label="Open work" aria-controls="work" aria-expanded="false"/);
  assert.doesNotMatch(button, /hidden|popovertarget|data-phone/, "there at every width and on both views; the phone has its status sheet");
  const tools = html.slice(html.indexOf('<div class="tools">'));
  assert.ok(html.indexOf('id="work-open"') < html.indexOf('<div class="tools">') && !tools.slice(0, tools.indexOf("</div>")).includes("work-open"));
  assert.doesNotMatch(html, /backlog-open|data-for="work-open"/);
  assert.match(html, /<section id="backlog" aria-label="Open work by repository" hidden>/, "the phone's table is no popover");
  const start = html.indexOf('<dialog id="work"');
  const dialog = html.slice(start, html.indexOf("</dialog>", start));
  for (const part of ["resize", "body", "smaller", "reset", "larger", "full", "close"]) assert.match(dialog, new RegExp(`class="ledger-${part} work-${part}"`), `the Ledger's ${part}, by its style`);
  const drawer = read("./fleet/workdrawer.js");
  assert.match(drawer, /createSidePanel\(\{ name: "work", dialog, button, edge,/, "the shared side panel, not a copy");
  assert.match(drawer, /insertAdjacentHTML\("afterbegin", MAKER_ICONS\.github\)/, "the cards' own GitHub mark");
  assert.match(read("./fleet/wall.js"), /open: inTauri \? \(repo, list\) => tauri\("open_work_list", \{ repo, list \}\) : null,/, "the app opens a list; the page names a repo, never an address");
  assert.match(read("../src-tauri/src/main.rs"), /fleet::open_work_list,/);
  assert.doesNotMatch(read("./fleet/clock.css"), /work-open/, "Streams does not hide it");
});
