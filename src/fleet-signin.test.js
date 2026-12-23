import { test } from "node:test";
import assert from "node:assert/strict";
import { SOON_DAYS, loginsDue, sessionsOn, signedInAs, signinOf, withSignins } from "./fleet/signin.js";

const NOW = new Date(2026, 11, 23, 12, 0).getTime();
const days = (n) => NOW / 1000 + n * 86_400;
const HOME = { key: "claude-aaaaaaaaaaaa", tool: "claude", state: "in", folder: "~/.claude", account: "a1", plan: "max" };
const of = (row, more = {}) => signinOf({ row, ...more }, NOW);
const acts = (v) => v.acts.map((a) => a.id);
const TOOLS = ["claude", "agy", "gh", "copilot"];

test("each state has its own words, and only a signed-out one offers a first sign-in", () => {
  const words = {};
  for (const state of ["missing", "out", "in", "expired", "other", "unknown"]) words[state] = of({ ...HOME, state });
  assert.equal(new Set(Object.values(words).map((v) => v.state)).size, 6, "no two states read the same");
  assert.deepEqual(acts(words.out), ["signin"]);
  assert.deepEqual(acts(words.expired), ["signin"]);
  assert.deepEqual(acts(words.missing), []);
  assert.deepEqual(acts(words.other), []);
  assert.deepEqual(acts(words.unknown), ["check"]);
});

test("could not check is never said as signed out, whatever the tool", () => {
  for (const tool of TOOLS)
    for (const state of ["unknown", "a word of a newer launcher"]) {
      const v = of({ key: tool, tool, state });
      assert.equal(v.state, "Could not check");
      assert.doesNotMatch(`${v.state} ${v.more}`, /signed out|not signed in/i);
    }
  assert.equal(of({ ...HOME, state: "unknown" }, { failed: "WSL did not answer." }).more, "WSL did not answer.", "with the reason when there is one");
});

test("an expired login says it is no usage limit (#836)", () => {
  const v = of({ ...HOME, state: "expired" });
  assert.equal(v.state, "Login expired");
  assert.match(v.more, /not a usage limit/);
});

test("every button names the tool as its maker asks: Sign in to Claude Code, never with Claude", () => {
  const label = (tool) => of({ key: tool, tool, state: "out" }).acts[0].label;
  assert.deepEqual(TOOLS.map(label), ["Sign in to Claude Code", "Sign in to Antigravity", "Sign in to GitHub", "Sign in to GitHub Copilot"]);
});

test("a login says its end from ten days before, on the day it ends", () => {
  assert.equal(SOON_DAYS, 10);
  for (const [n, tone, says] of [[30, "ok", /ends on Fri, Jan 22\.$/], [10.01, "ok", /ends on/], [9.9, "soon", /in 10 days, on Sat, Jan 2/], [3, "soon", /in 3 days/], [0.9, "soon", /tomorrow/], [0.1, "soon", /today/]]) {
    const v = of({ ...HOME, ends: days(n) });
    assert.equal(v.tone, tone, `${n} days`);
    assert.match(v.more, says);
    assert.match(v.state, /^Signed in · Max$/);
  }
  assert.equal(of(HOME).more, "", "no known end: nothing said of one");
});

test("a sign-in on its way offers its page, a terminal and Cancel, and shows GitHub's code", () => {
  const start = of(HOME, { going: { url: null, opened: false, code: null } });
  assert.deepEqual([start.state, acts(start)], ["Waiting for your browser", ["terminal", "cancel"]]);
  const open = of(HOME, { going: { url: "https://claude.com/x", opened: true, code: null } });
  assert.deepEqual(acts(open), ["open", "copylink", "terminal", "cancel"]);
  assert.match(open.more, /Claude's page/);
  const code = of({ key: "gh", tool: "gh", state: "out" }, { going: { url: "https://github.com/login/device", opened: true, code: "AB12-CD34" } });
  assert.equal(code.code, "AB12-CD34");
  const asked = of(HOME, { going: { url: "https://claude.com/x", opened: true, code: null, finished: true } });
  assert.deepEqual([asked.state, asked.acts], ["Checking the sign-in", []], "the tool is over: nothing is left to cancel");
  const over = of(HOME, { going: { url: "https://claude.com/x", opened: true, code: "AB12-CD34", cancelled: true } });
  assert.deepEqual([over.state, over.code, acts(over)], ["Cancelling", null, []]);
});

test("a sign-in that is over says how, and another account back asks which one", () => {
  const out = { ...HOME, state: "out" };
  for (const [ended, says] of [["failed", /did not finish/], ["timeout", /too long/], ["cancelled", /was cancelled/]]) {
    const v = of(out, { ended });
    assert.match(v.more, says);
    assert.equal(v.state, "Not signed in", "the row still says how it stands");
    assert.ok(acts(v).includes("signin"));
  }
  assert.deepEqual(acts(of(out, { ended: "failed" })), ["signin", "terminal"], "one that failed can go on in a terminal");
  for (const ended of ["other", "twin"]) assert.deepEqual(acts(of(HOME, { ended })), ["keep", "signin", "name"]);
  assert.equal(of(HOME, { ended: "in" }).more, "", "one that worked shows as signed in");
});

test("Copilot has no sign-out here, and says when it uses GitHub's sign-in", () => {
  assert.deepEqual(acts(of({ key: "copilot", tool: "copilot", state: "in" })), ["name"]);
  assert.match(of({ key: "copilot", tool: "copilot", state: "in" }).more, /\/logout/, "its row says how");
  assert.match(of({ key: "copilot", tool: "copilot", state: "in", via: "gh" }).more, /GitHub sign-in/);
  assert.deepEqual(acts(of({ key: "agy", tool: "agy", state: "in" })), ["signout"], "agy does not say who");
});

const CHIPS = [
  { id: "agy-primary", at: 0, name: "Google AI Pro", harness: "agy", shown: true },
  { id: "copilot-primary", at: 1, name: "GitHub Copilot", harness: "copilot", shown: true },
  { id: "a1", at: 2, name: "Claude · Personal", harness: "claude", shown: true },
  { id: "a3", at: 3, name: "Claude · RIT", harness: "claude", shown: true },
];
const TEAM = { ...HOME, key: "claude-bbbbbbbbbbbb", folder: "~/.claude-team", account: "a2" };
const ROWS = [HOME, TEAM, { key: "agy", tool: "agy", state: "in" }, { key: "gh", tool: "gh", state: "in" }, { key: "copilot", tool: "copilot", state: "in", via: "gh" }];
const book = (more = {}) => ({ rows: ROWS, at: 1, checking: false, failed: null, going: {}, ended: {}, ...more });

test("each sign-in joins its own account's row; one with no reading has a row without a meter switch", () => {
  const list = withSignins(CHIPS, book({ going: { gh: { code: "AB12-CD34" } }, ended: { [HOME.key]: "other" } }));
  assert.deepEqual(list.map((a) => [a.name, a.signin?.row.key ?? null, a.meter ?? true]), [
    ["Google AI Pro", "agy", true],
    ["GitHub Copilot", "copilot", true],
    ["Claude · Personal", HOME.key, true],
    ["Claude · RIT", null, true], // another account's sign-in is never shown as its own
    ["Claude · ~/.claude-team", TEAM.key, false],
    ["GitHub", "gh", false],
  ]);
  assert.equal(list[2].signin.ended, "other");
  assert.equal(list[5].signin.going.code, "AB12-CD34");
  assert.equal(withSignins(CHIPS, null), CHIPS, "before the app answers, and on the phone");
  assert.equal(new Set(list.map((a) => a.id)).size, list.length);
});

test("only an expired login, or one that ends soon, needs you", () => {
  const due = (row) => loginsDue([{ id: "x", name: "N", signin: { row, going: null } }], NOW).map((l) => l.detail);
  assert.match(due({ ...HOME, state: "expired" })[0], /expired/);
  assert.match(due({ ...HOME, ends: days(3) })[0], /in 3 days/);
  for (const state of ["out", "unknown", "missing", "other"]) assert.deepEqual(due({ ...HOME, state, ends: days(3) }), [], state);
  assert.deepEqual(due({ ...HOME, ends: days(30) }), []);
  assert.deepEqual(loginsDue([{ id: "x", name: "N", signin: { row: { ...HOME, state: "expired" }, going: {} } }], NOW), [], "one being renewed asks no more");
});

test("a login whose end came since the last check is expired, not ending today", () => {
  const old = { ...HOME, state: "in", ends: days(-3) };
  assert.equal(signinOf({ row: old }, NOW).state, "Login expired");
  assert.match(loginsDue([{ id: "x", name: "N", signin: { row: old, going: null } }], NOW)[0].detail, /expired/);
  assert.equal(signinOf({ row: { ...old, state: "unknown" } }, NOW).state, "Could not check");
});

test("a check that failed before any answer has a row to say why", () => {
  const list = withSignins(CHIPS, { rows: [], going: {}, ended: {}, failed: "The sign-in script is not installed. Run: fleet install" });
  assert.equal(list.length, CHIPS.length + 1);
  const shown = signinOf(list.at(-1).signin, NOW);
  assert.deepEqual([list.at(-1).name, shown.state, shown.more, shown.acts.map((a) => a.id)], ["Sign-ins", "Could not check", "The sign-in script is not installed. Run: fleet install", ["check"]]);
  assert.equal(withSignins(CHIPS, { rows: [], failed: null }).length, CHIPS.length, "none before the first answer");
  assert.equal(withSignins(CHIPS, book({ failed: "x" })).some((a) => a.name === "Sign-ins"), false, "rows that are there say it themselves");
});

test("another account back is asked about only while it is signed in", () => {
  for (const ended of ["other", "twin"]) {
    assert.equal(signinOf({ row: { ...HOME, state: "in" }, ended }, NOW).state, "Check this account");
    for (const state of ["expired", "out", "unknown"]) {
      const plain = signinOf({ row: { ...HOME, state } }, NOW);
      assert.deepEqual(signinOf({ row: { ...HOME, state }, ended }, NOW), plain, `${ended} ${state}`);
    }
  }
});

test("a sign-in that finished and could not be checked says both, until a check can", () => {
  const now = signinOf({ row: { ...HOME, state: "unknown" }, ended: "unchecked" }, NOW);
  assert.deepEqual([now.state, now.acts.map((a) => a.id)], ["Could not check", ["check"]]);
  assert.match(now.more, /^The sign-in finished\. /);
  for (const state of ["in", "out", "expired"]) assert.deepEqual(signinOf({ row: { ...HOME, state }, ended: "unchecked" }, NOW), signinOf({ row: { ...HOME, state } }, NOW), state);
});

test("an account signed out of one folder and in to another shows the one it is in", () => {
  const out = { ...HOME, key: "claude-000000000009", state: "out" };
  const own = (rows) => withSignins(CHIPS, { rows, going: {}, ended: {}, failed: null }).find((a) => a.id === HOME.account).signin.row.key;
  assert.equal(own([out, HOME]), HOME.key);
  assert.equal(own([out]), out.key, "signed out everywhere, its row still has the button");
});

test("a gh that names nobody offers no name and no sign-out", () => {
  const old = signinOf({ row: { key: "gh", tool: "gh", state: "in", old: true } }, NOW);
  assert.deepEqual([old.state, old.acts], ["Signed in", []]);
  assert.match(old.more, /Update it/);
});

test("a sign-out is about the account signed in when it was asked", async () => {
  const none = () => assert.fail("only GitHub's tool is asked");
  assert.equal(await signedInAs({ tool: "claude", account: "a1" }, none), "a1");
  assert.equal(await signedInAs({ tool: "claude" }, none), "-");
  assert.equal(await signedInAs({ tool: "agy" }, none), "-");
  assert.equal(await signedInAs({ tool: "gh" }, async () => "ada-quarry"), "ada-quarry");
});

test("a sign-out names the sessions it would stop, and no others", () => {
  const cards = [
    { name: "Asuka", engine: "claude", accountId: "a1", status: "working" },
    { name: "Rei", engine: "claude", accountId: "a2", status: "working" },
    { name: "Misato", engine: "claude", accountId: null, status: "working" },
    { name: "Mari", engine: null, accountId: null, status: "working" },
    { name: "Kaworu", engine: "claude", accountId: "a1", status: "ended" },
    { name: "Shinji", engine: "agy", accountId: null, status: "idle" },
    { name: "Toji", engine: "copilot", accountId: null, status: "idle" },
  ];
  const on = (row, rows = ROWS) => sessionsOn({ signin: { row } }, cards, rows);
  assert.deepEqual(on(HOME), ["Asuka", "Misato", "Mari"], "one whose account or engine is not known may be on it");
  assert.deepEqual(on(ROWS[2]), ["Shinji"]);
  assert.deepEqual(on(ROWS[3]), ["Toji"], "Copilot borrows GitHub's sign-in");
  assert.deepEqual(on(ROWS[3], []), []);
  assert.deepEqual(on(ROWS[3], [{ key: "copilot", tool: "copilot", state: "unknown" }]), ["Toji"], "one that could not be checked may borrow it");
  assert.deepEqual(on(ROWS[3], [{ key: "copilot", tool: "copilot", state: "in" }]), [], "one with its own sign-in does not");
});
