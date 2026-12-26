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

test("the phone's line stands with an older count in it, and says which and how old", () => {
  const b = { issues: 8, prs: 4, queue: 3, yours: 1, unread: 0, changes: { issues: -2, prs: 1, queue: 0, yours: 0, window_s: 86460 }, repos: [{ repo: "klepsydra", issues: 5, prs: 2, behind_minutes: 12 }] };
  const v = backlogView(b);
  assert.equal(v.label, "Open: 8 issues (−2) · 4 PRs (+1) · 3 queue (0) · 1 yours (0)");
  assert.deepEqual([v.tone, v.title], ["ok", "Older counts: klepsydra, read 12m ago. Changes compare complete samples 24h 1m apart."]);
  b.repos[0].late = true;
  assert.equal(backlogView(b).tone, "warn");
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

const flow = (issues_opened, issues_closed, prs_merged, prs_opened, prs_closed = 0) => ({ issues_opened, issues_closed, prs_opened, prs_merged, prs_closed });
// A whole reading: every repo read this pass, with its last 24 hours.
const work = (over = {}) => ({
  issues: 13, prs: 4, queue: 3, yours: 1, unread: 0, unread_repos: [], complete: true,
  changes: { issues: -2, prs: 1, queue: 0, yours: 0, window_s: 89340 },
  flow_24h: flow(56, 14, 29, 25, 3),
  repos: [
    { repo: "quiet", full_name: "ajbarea/quiet", issues: 0, prs: 0, flow_24h: flow(0, 0, 0, 0) },
    { repo: "busy", full_name: "ajbarea/busy", issues: 9, prs: 2, issues_change: -3, prs_change: -5, flow_24h: flow(55, 14, 29, 25, 1) },
    { repo: "ldqis", full_name: "ldqis/ldqis", issues: 2, prs: 1, flow_24h: flow(1, 0, 0, 0, 2) },
    { repo: "arete", full_name: null, issues: 2, prs: 1, flow_24h: null },
  ],
  ...over,
});
const KEY = "Small figures, the last 24 h: issues opened (+) and closed (−), PRs merged and opened (new).";
/** That reading with REPO's counts kept from MINUTES before. */
const older = (repo, minutes, more = {}) => work({ repos: work().repos.map((r) => (r.repo === repo ? { ...r, behind_minutes: minutes, ...more } : r)) });

test("Open work lists every repo, the one with nothing too: the biggest backlog first, then by name", () => {
  const v = workView(work());
  assert.deepEqual(v.rows.map((r) => [r.repo, r.issues, r.prs]), [["busy", 9, 2], ["arete", 2, 1], ["ldqis", 2, 1], ["quiet", 0, 0]]);
  assert.deepEqual(v.rows.map((r) => r.fullName), ["ajbarea/busy", null, "ldqis/ldqis", "ajbarea/quiet"], "an owner is what GitHub gave, or not known");
  const pulls = { repos: [{ repo: "a", issues: 3, prs: 0 }, { repo: "b", issues: 1, prs: 3 }] };
  assert.deepEqual(repoRows(pulls).map((r) => r.repo), ["b", "a"], "a PR counts as much as an issue");
  assert.deepEqual([v.total.partial, v.total.issues, v.total.prs], [false, 13, 4]);
  assert.deepEqual([v.tone, v.sum], ["ok", "13 issues and 4 PRs open"]);
  assert.equal(workView(work({ issues: 1, prs: 1 })).sum, "1 issue and 1 PR open");
  assert.doesNotMatch(JSON.stringify(v), /queue|yours/, "those have places of their own");
});

test("Open work shows what was opened, closed and merged, never the net of them", () => {
  const v = workView(work());
  assert.deepEqual(v.rows.map((r) => [r.repo, r.issuesFlow, r.prsFlow]), [
    ["busy", "+55 / −14", "29 merged / 25 new"], ["arete", "?", "?"], ["ldqis", "+1 / −0", "2 closed"], ["quiet", "", ""],
  ], "nothing in the day is blank, and what is not known says so");
  assert.deepEqual([v.total.issuesFlow, v.total.prsFlow, v.window], ["+56 / −14", "29 merged / 25 new", "24 h"]);
  assert.deepEqual([v.rows[0].issuesTitle, v.rows[0].prsTitle], ["Last 24 h: 55 opened, 14 closed", "Last 24 h: 29 merged, 25 opened, 1 closed without merging"]);
  assert.equal(v.rows[1].prsTitle, "Last 24 h: not known");
  assert.equal(v.rows[3].issuesTitle, "Last 24 h: 0 opened, 0 closed");
  assert.deepEqual(v.notes, [`${KEY} 3 PRs were closed without merging: ldqis 2, busy 1.`, "24 h figures not up to date: arete, not known."], "a repo's own are in sight where others merged");
  assert.equal(v.tip, "Open work: 13 issues, 4 PRs\n24 h: issues +56 / −14, PRs 29 merged / 25 new");
  assert.equal(v.name, "Open work: 13 issues and 4 pull requests open. In 24 h: 56 issues opened and 14 closed, 29 pull requests merged and 25 opened");
  assert.doesNotMatch(JSON.stringify(v), /−3|−5/, "no net change");
  const still = workView(work({ flow_24h: flow(0, 0, 0, 0) }));
  assert.deepEqual([still.total.issuesFlow, still.total.prsFlow, still.notes[0]], ["+0 / −0", "0 merged / 0 new", KEY + " 3 PRs were closed without merging: ldqis 2, busy 1."], "a total of none says none");
  const one = (n) => workView(work({ repos: [{ repo: "a", issues: 1, prs: 1, flow_24h: flow(0, 0, 0, 0, n) }], flow_24h: flow(0, 0, 0, 0, n) })).notes;
  assert.deepEqual([one(0), one(1)], [[KEY], [`${KEY} 1 PR was closed without merging: a 1.`]]);
});

test("a figure for the day that is not known never looks like none", () => {
  for (const flow_24h of [null, undefined, { ...flow(1, 1, 1, 1), prs_merged: null }, { ...flow(1, 1, 1, 1), prs_closed: -1 }]) {
    const v = workView(work({ flow_24h }));
    assert.deepEqual([v.total.issuesFlow, v.total.prsFlow, v.window], ["?", "?", "24 h"]);
    assert.match(v.tip, /\n24 h: not known$/);
    assert.match(v.name, /\. In 24 h: not known$/);
    assert.equal(v.notes[0], `${KEY} At least 3 PRs were closed without merging: ldqis 2, busy 1.`);
  }
  const bare = work({ flow_24h: null, repos: work().repos.map((r) => ({ ...r, flow_24h: null })) });
  for (const [why, v, note] of [
    ["a watcher from before", workView(bare), "What was opened, closed and merged in 24 h is not known yet."],
    ["stale", workView(work(), { stale: true, ageMinutes: 17 }), "The CI watch stopped reporting, so this reading may be out of date and the last 24 h are not shown."],
  ]) {
    assert.ok([v.total, ...v.rows].every((r) => r.issuesFlow === "" && r.prsFlow === ""), why);
    assert.equal(v.window, "", `${why}: no "24 h" stands over a blank column`);
    assert.deepEqual(v.notes, [note], why);
  }
  assert.doesNotMatch(workView(work(), { stale: true, ageMinutes: 17 }).tip, /24 h/, "the day of an old reading is not the last one");
});

test("after a long outage, with no figure for the day left, the panel says they are not known beside whatever else it says", () => {
  const out = (over) => workView(work({ flow_24h: null, repos: work().repos.map((r) => ({ ...r, flow_24h: null, behind_minutes: 70, late: true })), ...over }));
  const unknown = "What was opened, closed and merged in 24 h is not known yet.";
  assert.deepEqual(out().notes, ["Not read for several passes: busy, arete, ldqis, quiet.", unknown]);
  assert.deepEqual(out({ unread: 1, unread_repos: ["x"] }).notes, ["Not read yet: x.", "Not read for several passes: busy, arete, ldqis, quiet.", unknown]);
  assert.ok(!workView(work()).notes.includes(unknown), "not while some are");
});

test("a repo missed for a pass keeps its counts and its age, and the totals stand", () => {
  const v = workView(older("busy", 12));
  assert.deepEqual([v.rows[0].repo, v.rows[0].issues, v.rows[0].issuesFlow, v.rows[0].age], ["busy", 9, "+55 / −14", "read 12m ago"]);
  assert.deepEqual(v.rows.slice(1).map((r) => r.age), ["", "", ""]);
  assert.deepEqual([v.total.partial, v.total.issues, v.total.prs, v.total.age], [false, 13, 4, "with 1 older count"]);
  assert.equal(v.sum, "13 issues and 4 PRs open, with 1 older count");
  assert.match(v.name, /open, with 1 older count\. In 24 h/);
  assert.match(v.tip, /4 PRs, with 1 older count\n/);
  assert.deepEqual([v.tone, v.notes.length], ["ok", 2], "one miss is no warning");
  assert.equal(workView(work()).total.age, "");
  assert.equal(workView(older("busy", 12), { stale: true, ageMinutes: 30 }).rows[0].age, "read 42m ago", "and it grows with the reading's own age");
});

test("24-hour figures that are older than the counts have an age of their own, and say so", () => {
  const v = workView(older("busy", null, { flow_behind_minutes: 12 }));
  assert.deepEqual([v.rows[0].age, v.total.age, v.tone], ["", "", "ok"], "its counts are new");
  assert.equal(v.notes[1], "24 h figures not up to date: busy, read 12m ago; arete, not known.");
  assert.equal(workView(older("busy", 12, { flow_behind_minutes: 12 })).notes[1], "24 h figures not up to date: arete, not known.", "the row's own age says it");
  assert.match(workView(older("busy", 3, { flow_behind_minutes: 12 })).notes[1], /: busy, read 12m ago;/);
});

test("the day's figures are in words for a screen reader, and the signs are not read out", () => {
  const drawer = read("./fleet/workdrawer.js");
  assert.match(drawer, /className: "visually-hidden", textContent: `\$\{r\[title\]\}\. `/);
  assert.match(drawer, /setAttribute\("aria-hidden", "true"\)/);
});

test("only a repo missed for several passes is a warning, on the mark and in words", () => {
  const v = workView(older("busy", 14, { late: true }));
  assert.deepEqual([v.tone, v.notes[0]], ["stale", "Not read for several passes: busy."]);
  assert.match(v.name, /open, with 1 older count\. Not read for several passes: busy\. In 24 h: /);
  assert.match(v.tip, /25 new\nNot read for several passes: busy$/);
  const all = workView(work({ repos: ["a", "b", "c", "d", "e"].map((repo) => ({ repo, issues: 1, prs: 0, behind_minutes: 14, late: true })) }));
  assert.equal(all.notes[0], "Not read for several passes: a, b, c, d, e.");
  for (const [n, says] of [[3, "a, b, c"], [4, "a, b, c and 1 more"], [5, "a, b, c and 2 more"]]) {
    const some = workView({ ...work(), repos: ["a", "b", "c", "d", "e"].slice(0, n).map((repo) => ({ repo, issues: 1, prs: 0, behind_minutes: 14, late: true })) });
    assert.ok(some.tip.endsWith(`\nNot read for several passes: ${says}`), `an outage does not fill the tooltip: ${some.tip}`);
    assert.ok(some.name.endsWith(`. Not read for several passes: ${says}`), `nor the name: ${some.name}`);
  }
  assert.equal(v.total.issues, 13);
  assert.equal(workView({ ...older("busy", 14, { late: true }), unread: 1, unread_repos: ["x"] }).tone, "partial", "a count that is missing is worse than an old one");
});

test("a repo that was not read leaves the rest whole: a floor for the total, and its name", () => {
  const v = workView(work({ issues: null, prs: null, flow_24h: null, unread: 1, unread_repos: ["phalanx-fl"], complete: false }));
  assert.equal(v.tone, "partial");
  assert.equal(v.rows.length, 4, "every repo that was read keeps its row");
  assert.deepEqual(v.unread, ["phalanx-fl"]);
  assert.deepEqual([v.total.partial, v.total.issues, v.total.prs], [true, 13, 4]);
  assert.equal(v.sum, "At least 13 issues and 4 PRs open");
  assert.deepEqual([v.total.issuesFlow, v.total.prsFlow, v.rows[0].issuesFlow], ["?", "?", "+55 / −14"]);
  assert.deepEqual([v.notes[0], v.notes.length], ["Not read yet: phalanx-fl.", 3]);
  assert.equal(v.name, "Open work: at least 13 issues and 4 pull requests open, 1 repository not read. In 24 h: not known");
  assert.deepEqual(workView(work({ unread: 2, unread_repos: undefined })).notes.slice(0, 1), ["Not read yet: 2 repositories."], "an app that names none counts them");
  assert.deepEqual(workView(work({ unread: 3, unread_repos: ["a", "b"] })).notes.slice(0, 1), ["Not read yet: a, b, 1 more repository."]);
  assert.deepEqual(workView(work({ unread: 1, unread_repos: ["a", "b"] })).notes.slice(0, 1), ["Not read yet: a, b."], "more names than the count");
  assert.equal(workView(work({ issues: 99, prs: 99, unread: 1 })).total.issues, 13, "a total given beside a repo not read is not believed");
  assert.equal(workView(work({ unread: 1 })).total.prsFlow, "?", "nor the day's figures given beside it");
});

test("with no repo read at all, or no total and no rows, Open work claims no count", () => {
  for (const [why, over] of [["every repo failed", { issues: null, prs: null, unread: 2, unread_repos: ["a", "b"] }], ["no totals", { issues: null, prs: null }], ["totals beside a repo not read", { unread: 1 }]]) {
    const v = workView(work({ ...over, repos: [] }));
    assert.deepEqual([v.tone, v.sum, v.total, v.name, v.tip], ["partial", "No repository was read", null, "Open work: no repository was read", "Open work: no repository was read"], why);
  }
  assert.equal(workView(work({ issues: 0, prs: 0, repos: [] })).sum, "0 issues and 0 PRs open", "a watch over no repo has none open");
});

test("a stale reading says how old it is, and an unread briefing file does not make the counts look partial", () => {
  const old = workView(work(), { stale: true, ageMinutes: 77 });
  assert.deepEqual([old.tone, old.sum], ["stale", "13 issues and 4 PRs open, last read 1h 17m ago"]);
  assert.deepEqual(old.notes, ["The CI watch stopped reporting, so this reading may be out of date and the last 24 h are not shown."]);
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
  const [r, ...rest] = repoRows({ repos: [{ repo: "a", issues: -1, prs: "4", issues_change: 1.5, behind_minutes: 0, late: "no" }, { repo: "" }, { issues: 3 }, null] });
  assert.deepEqual([r, rest], [{ repo: "a", fullName: null, issues: null, prs: null, issuesChange: null, prsChange: null, flow: null, behind: null, flowBehind: null, late: false }, []]);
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
