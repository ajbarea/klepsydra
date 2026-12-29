import { test } from "node:test";
import assert from "node:assert/strict";
import { toRows } from "./gauge.js";
import {
  CLAUDE_MODELS,
  accountBadge,
  agyFamilies,
  agyGroups,
  buildEntries,
  choiceArgs,
  choiceOf,
  launchArgs,
  limitingRoom,
  lineOf,
  linesOf,
  roomWords,
  setupOf,
  valueOf,
  valueWords,
} from "./fleet/newsession.js";

// Readings as read_usage returns them on a real PC: one file per
// session, the account's uuid and its organisation's label, agy's quota under
// agy-primary with its Claude & GPT group as claude_gpt.
const NOW = 1_795_076_600_000;
const S = NOW / 1000;
const PERSONAL = "6f5fe38b-9f23-4588-b57a-6efd1225cadd";
const RIT = "96130a18-106b-49a2-9b8e-a0b4d52aa214";
const reading = (account, label, session, at, windows, extra = {}) => ({
  account, label, session, written_at: at, observed_at: at, api_ms: 1000, windows, ...extra,
});
const REAL = [
  reading(PERSONAL, "Personal", "537f9cf4", S - 15, {
    five_hour: { used_percentage: 3, resets_at: S + 15_400 },
    seven_day: { used_percentage: 57, resets_at: S + 380_200 },
  }),
  // A second session of the same account, older: the gauge reconciles it away.
  reading(PERSONAL, "Personal", "1111aaaa", S - 900, {
    five_hour: { used_percentage: 1, resets_at: S + 15_400 },
    seven_day: { used_percentage: 55, resets_at: S + 380_200 },
  }),
  reading(RIT, "RIT-CS-DQL", "14887126", S - 13, {
    five_hour: { used_percentage: 7, resets_at: S + 4_600 },
    seven_day: { used_percentage: 28, resets_at: S + 553_000 },
  }),
  reading("agy-primary", "Google AI Pro", "0e9aa7fa", S - 95, {
    five_hour: { used_percentage: 25.95, resets_at: S + 10_316 },
    seven_day: { used_percentage: 31.81, resets_at: S + 543_116 },
    claude_gpt: { used_percentage: 0, resets_at: S + 17_905 },
  }, { harness: "agy" }),
];
const AGY_MODELS = [
  { id: "gemini-3.8-flash-high", label: "Gemini 3.8 Flash (High)", group: "gemini" },
  { id: "gemini-3.8-flash-low", label: "Gemini 3.8 Flash (Low)", group: "gemini" },
  { id: "claude-opus-4-6-thinking", label: "Claude Opus 4.6 (Thinking)", group: "3p" },
  { id: "gpt-oss-120b-medium", label: "GPT-OSS 120B (Medium)", group: "3p" },
];
// `agy models` on 2026-12-24, in its own order.
const LIVE = [
  ["gemini-helium", "Gemini Helium"],
  ["gemini-4-hydrogen", "Gemini Hydrogen"],
].flatMap(([id, label]) => ["High", "XHigh", "Medium", "Low"].map((l) => ({ id: `${id}-${l.toLowerCase()}`, label: `${label} (${l})`, group: "gemini" })));
const ENGINES = { claude: [PERSONAL, RIT], agy: true, copilot: true };
const entriesOf = (readings = REAL, opts = {}) =>
  buildEntries({ rows: toRows(readings, NOW), engines: ENGINES, agy: { state: "ok", models: AGY_MODELS }, nowMs: NOW, ...opts });
const byId = (es, id) => es.find((e) => e.id === id);

test("the real readings give one Claude entry per account, named by the account's own label", () => {
  const es = entriesOf();
  assert.deepEqual(es.map((e) => e.id), [`claude:${PERSONAL}`, `claude:${RIT}`, "agy", "copilot"]);
  assert.deepEqual(es.map((e) => e.name), ["Claude on Personal", "Claude on RIT", "Antigravity", "Copilot"]);
  assert.equal(byId(es, `claude:${RIT}`).accountLabel, "RIT-CS-DQL account");
});

test("a badge comes from any account's label, not from a known name or id", () => {
  assert.equal(accountBadge("Acme-Team Org"), "Acme");
  assert.equal(accountBadge("ajbareaa@gmail.com's Organization"), "ajbareaa");
  assert.equal(accountBadge(""), "");
  for (const [label, word] of [["Élan Labs", "Élan"], ["\u2764\ufe0f Heart Labs", "Heart"], ["\u{1f680} Rocket Co", "Rocket"], ["हिन्दी समूह", "हिन्दी"], ["ශ්\u200dරී ලංකා", "ශ්\u200dරී"], ["★★", ""], ["\u2600\ufe0f", ""]])
    assert.equal(accountBadge(label), word, "a word in any script, never a mark alone");
  assert.equal(accountBadge("a𝒜𝒜𝒜𝒜𝒜𝒜𝒜𝒜𝒜𝒜𝒜"), "a𝒜𝒜𝒜𝒜𝒜𝒜𝒜𝒜𝒜", "cut between code points, never inside one");
  const one = entriesOf([REAL[2]], { engines: { ...ENGINES, claude: [RIT] } });
  assert.equal(byId(one, `claude:${RIT}`).name, "Claude", "one account needs no badge");
});

test("no two accounts share a name: the whole label, the folder, or the meter's own number tells them apart", () => {
  const names = (labels, opts = {}) => {
    const ids = labels.map((_, i) => `id${i}`);
    const rows = labels.flatMap((l, i) => (l ? [{ ...REAL[2], account: `id${i}`, label: l }] : []));
    return entriesOf(rows, { engines: { ...ENGINES, claude: ids }, ...opts }).filter((e) => e.engine === "claude").sort((a, b) => a.id.localeCompare(b.id)).map((e) => e.name);
  };
  assert.deepEqual(names(["Personal", "Personal"]), ["Claude on Personal 1", "Claude on Personal 2"]);
  assert.deepEqual(names(["RIT-CS-DQL", "RIT-Math", "Acme"]), ["Claude on RIT-CS-DQL", "Claude on RIT-Math", "Claude on Acme"]);
  assert.deepEqual(names(["Personal", "Personal", "Personal 1"]), ["Claude on Personal 2", "Claude on Personal 3", "Claude on Personal 1"], "as the meter numbers them");
  assert.deepEqual(names([null, null]), ["Claude 1", "Claude 2"], "two logins with no reading");
  assert.deepEqual(names(["日本大学", "★★", null]), ["Claude on 日本大学", "Claude on ★★", "Claude"], "a label with no letters stands whole");
  assert.deepEqual(names(["Acme", " Acme ", "   "]), ["Claude on Acme 1", "Claude on Acme 2", "Claude"], "spaces around a label, or alone, are no name");
  assert.deepEqual(names([7, "Acme"]), ["Claude on 7", "Claude on Acme"], "a label that is no text does not stop the list");
  const blank = entriesOf([{ ...REAL[2], label: "   " }], { engines: { ...ENGINES, claude: [RIT] } }).find((e) => e.engine === "claude");
  assert.equal(blank.accountLabel, "An account with no reading yet", "and Settings says the same of a blank one");
  const signins = ["~/.claude", "~/.claude-team"].map((folder, i) => ({ tool: "claude", state: "in", account: `id${i}`, folder }));
  assert.deepEqual(names([null, null], { signins }), ["Claude on ~/.claude", "Claude on ~/.claude-team"], "by the folder once the check names it");
  assert.deepEqual(names([null], { signins }), ["Claude"], "one account needs none");
});

test("room is the reconciled reading: an extra session adds no row and an older one does not win", () => {
  const p = byId(entriesOf(), `claude:${PERSONAL}`);
  assert.equal(p.room.pct, 43, "the newest session's week, 57% used");
  assert.equal(p.room.word, "week", "the week binds when it has less room than the session");
});

test("an ended window binds nothing: a spent session that has reset leaves the week", () => {
  const ended = [reading(RIT, "RIT-CS-DQL", "x", S - 20_000, {
    five_hour: { used_percentage: 100, resets_at: S - 60 },
    seven_day: { used_percentage: 28, resets_at: S + 553_000 },
  })];
  const e = byId(entriesOf(ended), `claude:${RIT}`);
  assert.equal(e.room.spent, false);
  assert.equal(e.room.pct, 72);
});

test("a spent window says out and when it comes back", () => {
  const rows = toRows([reading(RIT, "RIT-CS-DQL", "x", S, {
    five_hour: { used_percentage: 100, resets_at: S + 3_600 },
    seven_day: { used_percentage: 40, resets_at: S + 553_000 },
  })], NOW);
  const r = limitingRoom(rows, NOW);
  assert.equal(r.spent, true);
  assert.equal(roomWords(r).bold, "Out");
  assert.match(roomWords(r).detail, /^until \d/);
  assert.equal(limitingRoom([], NOW), null);
  assert.deepEqual(roomWords(null), { bold: "", detail: "no reading yet" });
});

test("agy's models sit in their quota group by agy's own grouping, never by id", () => {
  const odd = [...AGY_MODELS, { id: "gemini-lookalike", label: "Lookalike", group: "3p" }, { id: "mystery-1", label: "Mystery" }];
  const groups = agyGroups(odd, toRows(REAL, NOW).filter((r) => r.harness === "agy"), NOW);
  assert.deepEqual(groups.map((g) => g.key), ["gemini", "3p", "other"]);
  assert.ok(groups[1].models.some((m) => m.id === "gemini-lookalike"), "a gemini- id in the 3p group stays there");
  assert.deepEqual(groups[0].models.map((m) => m.label), ["Gemini 3.8 Flash"], "one line per model, not per level");
  assert.deepEqual(groups.map((g) => g.label), ["Gemini", "Claude & GPT", "Other models"]);
  assert.deepEqual(groups.map((g) => g.left), ["74% of the session, 68% of the week", "100% of the session", ""]);
});

const spentAgy = (window) => REAL.map((r) => (r.account === "agy-primary"
  ? { ...r, windows: { ...r.windows, [window]: { used_percentage: 100, resets_at: S + 3_000 } } }
  : r));
const spentRit = () => REAL.map((r) => (r.account === RIT
  ? { ...r, windows: { ...r.windows, five_hour: { used_percentage: 100, resets_at: S + 3_600 } } }
  : r));

test("a line says what it starts on and the room of that very model's quota", () => {
  const agy = byId(entriesOf(), "agy");
  const line = (want) => lineOf(agy, want);
  assert.deepEqual([line().on, line().room.pct, line().room.word], ["Gemini 3.8 Flash, High effort", 68, "week"]);
  const gpt = line({ model: "gpt-oss-120b-medium" });
  assert.deepEqual([gpt.on, gpt.room.pct, gpt.room.word], ["GPT-OSS 120B, Medium effort", 100, "session"], "not Gemini's");
  assert.equal(line({ model: "claude-opus-4-6-thinking" }).on, "Claude Opus 4.6 (Thinking)", "a model with no levels names none");
  const rit = byId(entriesOf(), `claude:${RIT}`);
  assert.equal(lineOf(rit).on, "Default model and effort");
  assert.equal(lineOf(rit, { model: "opus", effort: "max" }).on, "Opus, Max effort");
  assert.equal(lineOf(rit, { model: "opus" }).on, "Opus, default effort");
  assert.equal(lineOf(rit, { effort: "low" }).on, "Default model, Low effort");
  assert.equal(lineOf(byId(entriesOf(), "copilot")).on, "Auto model");
});

test("a spent quota group passes its models over; agy is out only once every group is", () => {
  const agy = byId(entriesOf(spentAgy("claude_gpt")), "agy");
  assert.equal(agy.groups.find((g) => g.key === "3p").left.replace(/\d.*/, ""), "out until ");
  const saved = lineOf(agy, { model: "claude-opus-4-6-thinking" });
  assert.deepEqual([saved.state, saved.on], ["go", "Gemini 3.8 Flash, High effort"], "the line names what it would start");
  assert.equal(saved.args.model, "gemini-3.8-flash-high");
  const other = lineOf(byId(entriesOf(spentAgy("five_hour")), "agy"));
  assert.deepEqual([other.state, other.on, other.room.pct], ["go", "Claude Opus 4.6 (Thinking)", 100], "Gemini spent: the other group still starts");
  const both = spentAgy("five_hour").map((r) => ({ ...r, windows: { ...r.windows, ...(r.windows.claude_gpt && { claude_gpt: { used_percentage: 100, resets_at: S + 60 } }) } }));
  const none = lineOf(byId(entriesOf(both), "agy"));
  assert.deepEqual([none.state, none.args, none.room.spent], ["out", null, true]);
});

test("the default stands first: your choice, else the last engine you started, else the first set up", () => {
  const first = (prefs, es = entriesOf()) => linesOf(es, prefs)[0].id;
  assert.equal(first({ default: "agy", last: "copilot" }), "agy");
  assert.equal(first({ default: null, last: "copilot" }), "copilot");
  assert.equal(first({}), `claude:${PERSONAL}`, "in the gauge's engine order");
  assert.equal(first({ default: "claude:gone" }), `claude:${PERSONAL}`);
  const noCopilot = entriesOf(REAL, { engines: { ...ENGINES, copilot: false } });
  assert.equal(first({ default: "copilot", last: `claude:${RIT}` }, noCopilot), `claude:${RIT}`, "a choice not set up now is passed over");
  assert.equal(first({ default: `claude:${RIT}`, last: "copilot" }, entriesOf(spentRit())), "copilot", "and one that is out: Enter always starts something");
  const asking = entriesOf(REAL, { agy: { state: "waiting", models: [] } });
  assert.equal(first({ default: null, last: "agy" }, asking), "agy", "one still being asked about keeps its place");
  assert.equal(lineOf(byId(asking, "agy")).args, null, "and Enter there starts nothing");
  // An account with no reading is known only as the saved choice until the launcher answers.
  const unread = (prefs, opts = {}) => linesOf(entriesOf([REAL[0]], { engines: null, saved: [prefs.default, prefs.last], ...opts }), prefs);
  for (const prefs of [{ default: `claude:${RIT}` }, { last: `claude:${RIT}` }]) {
    const [a, b] = unread(prefs);
    assert.deepEqual([a.id, a.state, a.args, b.name], [`claude:${RIT}`, "wait", null, "Claude on Personal"], "it stands first, and starts no other");
  }
  const failed = unread({ default: `claude:${RIT}` }, { enginesError: "no wsl" });
  assert.deepEqual([failed[0].id, failed.find((l) => l.id === `claude:${RIT}`).state], [`claude:${PERSONAL}`, "retry"], "when nobody can say, it can be asked for again");
  assert.equal(unread({ default: `claude:${RIT}` }, { engines: { ...ENGINES, claude: [PERSONAL] } }).some((l) => l.id === `claude:${RIT}`), false, "gone from here, it is not listed");
});

test("then what can start, then what is out, then what is not set up, each in the gauge's order", () => {
  const es = entriesOf(spentRit(), { engines: { ...ENGINES, copilot: false } });
  const lines = linesOf(es, { default: `claude:${PERSONAL}` });
  assert.deepEqual(lines.map((l) => [l.id, l.state]), [[`claude:${PERSONAL}`, "go"], ["agy", "go"], [`claude:${RIT}`, "out"], ["copilot", "install"]]);
  assert.deepEqual(linesOf(es, { choices: { agy: { model: "gemini-3.8-flash-low" } } }).find((l) => l.id === "agy").on, "Gemini 3.8 Flash, Low effort", "each on its own saved choice");
});

test("an engine that cannot start stays listed, with the reason and what puts it right", () => {
  const es = buildEntries({
    rows: toRows(REAL, NOW),
    engines: { claude: [RIT], agy: false, copilot: false },
    agy: { state: "missing", models: [] },
    nowMs: NOW,
  });
  const line = (id) => lineOf(byId(es, id));
  assert.deepEqual([line("agy").state, line("agy").why, line("agy").fix], ["install", "Not installed on this PC", "How to install"]);
  assert.equal(line("copilot").state, "install");
  assert.deepEqual([line(`claude:${PERSONAL}`).state, line(`claude:${PERSONAL}`).why, line(`claude:${PERSONAL}`).fix], ["signin", "Not signed in", "Sign in"], "a reading with no login here");
  assert.equal(line(`claude:${RIT}`).state, "go");
  for (const id of ["agy", "copilot", `claude:${PERSONAL}`]) assert.equal(line(id).args, null, `${id} has nothing to start`);
});

test("the sign-in check the wall already holds greys an engine that is signed out or whose login ran out", () => {
  const signins = (...rows) => entriesOf(REAL, { signins: rows });
  const state = (es, id) => [lineOf(byId(es, id)).state, lineOf(byId(es, id)).why];
  assert.deepEqual(state(signins({ tool: "copilot", state: "out" }), "copilot"), ["signin", "Not signed in"]);
  assert.deepEqual(state(signins({ tool: "agy", state: "out" }), "agy"), ["signin", "Not signed in"]);
  const rit = (...rows) => state(signins(...rows.map((r) => ({ tool: "claude", account: RIT, ...r }))), `claude:${RIT}`);
  assert.deepEqual(rit({ state: "expired" }), ["signin", "Login expired"]);
  assert.deepEqual(rit({ state: "in", ends: S - 60 }), ["signin", "Login expired"], "it ran out since the check");
  assert.equal(rit({ state: "in", ends: S + 60 })[0], "go");
  assert.equal(rit({ state: "out" }, { state: "in" })[0], "go", "signed out of one folder, in to another");
  for (const s of ["unknown", "other"]) assert.equal(rit({ state: s })[0], "go", `${s} is no sign-out`);
  assert.equal(state(signins({ tool: "claude", account: PERSONAL, state: "out" }), `claude:${RIT}`)[0], "go", "another account's");
  assert.equal(state(entriesOf(), "copilot")[0], "go", "no check yet");
});

test("agy that is installed but fails to list says so and offers a retry, never 'not signed in'", () => {
  const agy = (state, engines = ENGINES) => lineOf(byId(buildEntries({ rows: [], engines, agy: { models: [], ...state }, nowMs: NOW }), "agy"));
  const bad = agy({ state: "error", error: "agy models did not answer." });
  assert.deepEqual([bad.state, bad.why, bad.fix], ["retry", "agy models did not answer.", "Try again"]);
  assert.equal(agy({ state: "missing" }).state, "retry", "the launcher found it: its list is asked for again");
  assert.deepEqual([agy({ state: "waiting" }).state, agy({ state: "waiting" }).why, agy({ state: "waiting" }).fix], ["wait", "Asking Antigravity for its models…", ""]);
  assert.equal(agy({ state: "missing" }, null).state, "install");
});

test("before the launcher answers, Copilot is being checked, and a failed ask is an error to retry, never 'not installed'", () => {
  const waiting = byId(buildEntries({ rows: [], engines: null, nowMs: NOW }), "copilot");
  assert.deepEqual([lineOf(waiting).state, lineOf(waiting).why], ["wait", "Checking whether Copilot is installed…"]);
  const failed = byId(buildEntries({ rows: [], engines: null, enginesError: "no wsl", nowMs: NOW }), "copilot");
  assert.deepEqual([lineOf(failed).state, lineOf(failed).why], ["retry", "no wsl"]);
});

test("a click sends the engine, account and model the launcher takes", () => {
  const es = entriesOf();
  const claude = byId(es, `claude:${RIT}`);
  const args = (want) => launchArgs(claude, choiceOf(claude, want));
  assert.deepEqual(args({ model: "opus", effort: "xhigh" }), { engine: "claude", account: RIT, model: "opus", effort: "xhigh" });
  assert.deepEqual(args({ model: "opus" }), { engine: "claude", account: RIT, model: "opus" });
  assert.deepEqual(args({ effort: "max" }), { engine: "claude", account: RIT, effort: "max" }, "an effort without a model");
  assert.deepEqual(args(), { engine: "claude", account: RIT }, "nothing changed: no model and no effort sent, as before");
  const agy = byId(es, "agy");
  assert.deepEqual(launchArgs(agy, choiceOf(agy, { model: "gemini-3.8-flash-*", effort: "low" })), { engine: "agy", model: "gemini-3.8-flash-low" }, "agy's id carries the effort");
  assert.deepEqual(launchArgs(byId(es, "copilot")), { engine: "copilot" });
  assert.deepEqual([lineOf(byId(buildEntries({ rows: [], engines: null, nowMs: NOW }), "claude")).why], ["Checking which accounts are here…"], "an account may still come");
  const none = buildEntries({ rows: [], engines: { claude: [], agy: false, copilot: false }, nowMs: NOW });
  assert.equal(launchArgs(byId(none, "claude"), choiceOf(byId(none, "claude"))), null, "no account known: plain claude, as before");
  assert.deepEqual(byId(none, "claude").models, [], "and it offers no model the launch would drop");
  assert.deepEqual([lineOf(byId(none, "claude")).state, lineOf(byId(none, "claude")).args], ["go", null], "its line starts it all the same");
  assert.deepEqual(lineOf(claude, { model: "opus" }).args, args({ model: "opus" }), "a line carries what its click sends");
});

test("Settings shows each engine's saved model and effort, and saves a change as the launcher takes it", () => {
  const es = entriesOf(REAL, { agy: { state: "ok", models: [...LIVE, ...AGY_MODELS.slice(2)] } });
  const [claude, agy] = [byId(es, `claude:${RIT}`), byId(es, "agy")];
  const lists = (e, want) => setupOf(e, want).parts.map((p) => [p.label, p.value, p.options.map((o) => o.label).join()]);
  assert.deepEqual(lists(claude), [["Model", "", "Default,Opus,Sonnet,Fable"], ["Effort", "", "Default,Low,Medium,High,XHigh,Max"]]);
  assert.deepEqual(lists(agy, { model: "gemini-4-hydrogen-low" }), [
    ["Model", "gemini-4-hydrogen-*", "Gemini Helium,Gemini Hydrogen,Claude Opus 4.6 (Thinking),GPT-OSS 120B"],
    ["Effort", "low", "Low,Medium,High,XHigh"],
  ]);
  assert.deepEqual(setupOf(agy).parts[0].options.map((o) => o.group), ["Gemini", "Gemini", "Claude & GPT", "Claude & GPT"]);
  assert.deepEqual(lists(agy, { model: "claude-opus-4-6-thinking" }).map((l) => l[0]), ["Model"], "a model with no levels has no Effort");
  assert.equal(setupOf(agy).description, "Google AI Pro. Left now: Gemini 74% of the session, 68% of the week. Claude & GPT 100% of the session.");
  assert.match(setupOf(byId(es, "copilot")).description, /Auto picks a model for each task/);

  const saves = (e, model, effort) => choiceArgs(e, valueOf(model, effort));
  assert.deepEqual(saves(claude, "opus", "max"), { id: `claude:${RIT}`, model: "opus", effort: "max" });
  assert.deepEqual(saves(claude, "", "max"), { id: `claude:${RIT}`, model: null, effort: "max" });
  assert.deepEqual(saves(claude, "", ""), { id: `claude:${RIT}`, model: null, effort: null }, "Default keeps nothing");
  assert.deepEqual(choiceArgs(claude, ""), { id: `claude:${RIT}`, model: null, effort: null }, "and so does a reset");
  assert.deepEqual(saves(agy, "gemini-4-hydrogen-*", "xhigh"), { id: "agy", model: "gemini-4-hydrogen-xhigh", effort: null }, "agy's id carries the effort");
  assert.deepEqual(saves(agy, "gemini-helium-*", "high"), { id: "agy", model: null, effort: null }, "what it starts on anyway is not pinned");
  assert.equal(saves(agy, "gemini-4-hydrogen-*", "").model, "gemini-4-hydrogen-high", "from a model with no levels: High, as the first time");
});

test("a row in Settings is changed only when it differs from what the engine starts on by itself", () => {
  const es = entriesOf(REAL, { agy: { state: "ok", models: LIVE } });
  const [claude, agy] = [byId(es, `claude:${RIT}`), byId(es, "agy")];
  assert.equal(setupOf(claude).value, "");
  assert.equal(setupOf(agy).value, "");
  assert.equal(setupOf(agy, { model: "gemini-helium-high" }).value, "", "saved by a start before Settings had it");
  assert.equal(setupOf(claude, { model: "opus" }).value, valueOf("opus", ""));
  assert.equal(valueWords(claude, valueOf("opus", "max")), "Opus, Max effort", "as a reset names it");
  assert.equal(valueWords(agy, ""), "Gemini Helium, High effort");
});

test("Settings keeps a saved model whose quota is spent, though a start passes it over", () => {
  const agy = byId(entriesOf(spentAgy("claude_gpt")), "agy");
  const saved = { model: "claude-opus-4-6-thinking" };
  assert.equal(setupOf(agy, saved).parts[0].value, "claude-opus-4-6-thinking");
  assert.equal(lineOf(agy, saved).args.model, "gemini-3.8-flash-high");
  assert.equal(choiceArgs(agy, valueOf("claude-opus-4-6-thinking", "")).model, "claude-opus-4-6-thinking", "and it can still be picked");
});

test("a row in Settings says what is wrong with its engine and the step that puts it right", () => {
  const es = buildEntries({ rows: toRows(REAL, NOW), engines: { claude: [RIT], agy: false, copilot: false }, agy: { state: "missing", models: [] }, nowMs: NOW });
  const note = (id) => setupOf(byId(es, id)).note;
  assert.equal(note("copilot"), "Not installed on this PC. To install it, run in a terminal: npm install -g @github/copilot");
  assert.equal(note(`claude:${PERSONAL}`), "Not signed in. Sign in under Accounts, or in a terminal: claude, then /login");
  assert.equal(note(`claude:${RIT}`), "");
  assert.deepEqual([setupOf(byId(es, "agy")).parts, setupOf(byId(es, "agy")).disabled], [[], true], "no list from agy: nothing to pick, and nothing to reset");
  assert.equal(setupOf(byId(es, `claude:${PERSONAL}`)).parts.length, 2, "an account signed out can still be set up");
  const saved = { model: "claude-sonnet-4-6", effort: null };
  const { value, disabled } = setupOf(byId(es, "agy"), saved);
  assert.deepEqual([Boolean(value), disabled, valueWords(byId(es, "agy"), value)], [true, false, "claude-sonnet-4-6"], "a choice saved before is still named and can be reset");
  assert.deepEqual([choiceArgs(byId(es, "agy"), ""), choiceArgs(byId(es, "agy"), value)], [{ id: "agy", model: null, effort: null }, { id: "agy", ...saved }], "and an Undo brings it back whole");
});

const agyOf = (models) => byId(entriesOf(REAL, { agy: { state: "ok", models } }), "agy");

test("agy's eight lines are two models, each with its levels lowest to highest", () => {
  const ms = agyOf(LIVE).models;
  assert.deepEqual(ms.map((m) => m.label), ["Gemini Helium", "Gemini Hydrogen"]);
  for (const m of ms) assert.deepEqual(m.efforts.map((e) => e.label), ["Low", "Medium", "High", "XHigh"]);
  assert.equal(ms[1].efforts[3].model, "gemini-4-hydrogen-xhigh", "a level starts the id agy listed");
});

test("a model whose id and label do not name the same level keeps its own line, so none is ever hidden", () => {
  const odd = [
    { id: "gemini-helium-high", label: "Gemini Helium (High)" },
    { id: "gemini-helium-low", label: "Gemini Helium (Medium)" }, // they disagree
    { id: "gemini-helium-medium", label: "Gemini Neon (Medium)" }, // another model's label
    { id: "gemini-helium-xhigh", label: "Gemini Helium (XHigh)", group: "3p" }, // another quota group
    { id: "claude-opus-4-6-thinking", label: "Claude Opus 4.6 (Thinking)" },
    { id: "gpt-oss-high", label: "GPT-OSS" },
    { id: "nano-none", label: "Nano (None)" },
    { id: "orchestrator", label: "Orchestrator" },
    { id: "gemini-helium-high", label: "Gemini Helium (High)" }, // listed twice
  ];
  const ms = agyFamilies(odd);
  assert.deepEqual(ms[0], { id: "gemini-helium-*", label: "Gemini Helium", group: undefined, efforts: [{ id: "high", label: "High", model: "gemini-helium-high" }] });
  assert.deepEqual(ms.slice(1).map((m) => [m.id, m.label, m.efforts.length]), odd.slice(1, 8).map((m) => [m.id, m.label, 0]));
  const reach = new Set(ms.flatMap((m) => (m.efforts.length ? m.efforts.map((e) => e.model) : [m.id])));
  assert.deepEqual([...reach].sort(), [...new Set(odd.map((m) => m.id))].sort(), "every id agy lists can be started");
});

test("agy starts on High the first time, then on the last id started, as the older format saved it", () => {
  const agy = agyOf(LIVE);
  assert.deepEqual(choiceOf(agy), { model: "gemini-helium-*", effort: "high" });
  assert.deepEqual(choiceOf(agy, { model: "gemini-4-hydrogen-low" }), { model: "gemini-4-hydrogen-*", effort: "low" });
  assert.equal(launchArgs(agy, choiceOf(agy, { model: "gemini-4-hydrogen-low" })).model, "gemini-4-hydrogen-low");
  assert.deepEqual(choiceOf(agy, { model: "gemini-2-gone-low" }), { model: "gemini-helium-*", effort: "low" }, "a model agy dropped: the first one, on its level");
  const own = agyOf([...LIVE, { id: "orchestrator", label: "Orchestrator", group: "gemini" }]);
  assert.deepEqual(choiceOf(own, { model: "orchestrator", effort: "low" }), { model: "orchestrator", effort: null }, "no levels, no effort");
  assert.deepEqual(launchArgs(own, choiceOf(own, { model: "orchestrator" })), { engine: "agy", model: "orchestrator" });
  assert.deepEqual(choiceOf(agyOf([])), { model: null, effort: null });
});

test("changing the model keeps the effort where the new one has it, else takes the nearest lower, else its lowest", () => {
  const some = (id, label, ...levels) => levels.map((l) => ({ id: `${id}-${l.toLowerCase()}`, label: `${label} (${l})`, group: "gemini" }));
  const agy = agyOf([...LIVE, ...some("carbon", "Carbon", "Low", "Medium"), ...some("argon", "Argon", "High", "Max")]);
  const to = (model, effort) => choiceOf(agy, { model, effort }).effort;
  assert.equal(to("gemini-4-hydrogen-*", "xhigh"), "xhigh");
  assert.equal(to("carbon-*", "xhigh"), "medium");
  assert.equal(to("argon-*", "xhigh"), "high");
  assert.equal(to("argon-*", "low"), "high");
  assert.equal(choiceOf(agy, { model: "carbon-high" }).effort, "medium", "a saved level its model no longer has");
});

test("Claude offers its own default, then its models, and Effort from Default up to Max", () => {
  const claude = byId(entriesOf(), `claude:${RIT}`);
  assert.deepEqual(claude.models.map((m) => m.label), ["Default", "Opus", "Sonnet", "Fable"]);
  for (const m of claude.models) assert.deepEqual(m.efforts.map((e) => e.label), ["Default", "Low", "Medium", "High", "XHigh", "Max"]);
  assert.deepEqual(choiceOf(claude), { model: "", effort: "" });
  for (const junk of [{ model: "gone", effort: "ultra" }, { model: 3, effort: [] }, null, "opus"]) {
    assert.deepEqual(choiceOf(claude, junk), { model: "", effort: "" }, `${JSON.stringify(junk)} starts on Default`);
  }
  assert.deepEqual(CLAUDE_MODELS.map((m) => m.id), ["opus", "sonnet", "fable"]);
});

test("Copilot has no model or effort to pick: it starts on Auto, which ignores an effort", () => {
  const copilot = byId(entriesOf(), "copilot");
  assert.deepEqual(copilot.models, []);
  assert.deepEqual(launchArgs(copilot, choiceOf(copilot, { effort: "max" })), { engine: "copilot" });
});
