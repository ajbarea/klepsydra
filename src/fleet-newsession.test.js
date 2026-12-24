import { test } from "node:test";
import assert from "node:assert/strict";
import { toRows } from "./gauge.js";
import {
  CLAUDE_MODELS,
  accountBadge,
  agyFamilies,
  agyGroups,
  buildEntries,
  buttonTitle,
  choiceOf,
  launchArgs,
  limitingRoom,
  menuEntries,
  pickDefault,
  roomWords,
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
const ENGINES = { claude: [PERSONAL, RIT], agy: true, copilot: true };
const entriesOf = (readings = REAL, opts = {}) =>
  buildEntries({ rows: toRows(readings, NOW), engines: ENGINES, agy: { state: "ok", models: AGY_MODELS }, nowMs: NOW, ...opts });
const byId = (es, id) => es.find((e) => e.id === id);

test("the real readings give one Claude entry per account, named by the account's own label", () => {
  const es = entriesOf();
  assert.deepEqual(es.map((e) => e.id), [`claude:${PERSONAL}`, `claude:${RIT}`, "agy", "copilot"]);
  assert.deepEqual(es.map((e) => e.name), ["Claude on Personal", "Claude on RIT", "Antigravity", "Copilot"]);
  assert.equal(byId(es, `claude:${RIT}`).badge, "RIT");
  assert.equal(byId(es, `claude:${RIT}`).accountLabel, "RIT-CS-DQL account");
});

test("a badge comes from any account's label, not from a known name or id", () => {
  assert.equal(accountBadge("Acme-Team Org"), "Acme");
  assert.equal(accountBadge("ajbareaa@gmail.com's Organization"), "ajbareaa");
  assert.equal(accountBadge(""), "");
  const one = entriesOf([REAL[2]], { engines: { ...ENGINES, claude: [RIT] } });
  assert.equal(byId(one, `claude:${RIT}`).name, "Claude", "one account needs no badge");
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
  assert.equal(roomWords(r).bold, "out");
  assert.match(roomWords(r).detail, /^until \d/);
  assert.equal(limitingRoom([], NOW), null);
  assert.deepEqual(roomWords(null), { bold: "–", detail: "no reading yet" });
});

test("agy's models sit in their quota group by agy's own grouping, never by id", () => {
  const odd = [...AGY_MODELS, { id: "gemini-lookalike", label: "Lookalike", group: "3p" }, { id: "mystery-1", label: "Mystery" }];
  const groups = agyGroups(odd, toRows(REAL, NOW).filter((r) => r.harness === "agy"), NOW);
  assert.deepEqual(groups.map((g) => g.key), ["gemini", "3p", "other"]);
  assert.ok(groups[1].models.some((m) => m.id === "gemini-lookalike"), "a gemini- id in the 3p group stays there");
  assert.deepEqual(groups[0].models.map((m) => m.label), ["Gemini 3.8 Flash"], "one line per model, not per level");
  assert.equal(groups[0].label, "Gemini · 74% of the session, 68% of the week");
  assert.equal(groups[1].label, "Claude & GPT · 100% of the session");
});

test("a spent Claude & GPT group turns off only its own models", () => {
  const spent = REAL.map((r) => (r.account === "agy-primary"
    ? { ...r, windows: { ...r.windows, claude_gpt: { used_percentage: 100, resets_at: S + 3_000 } } }
    : r));
  const agy = byId(entriesOf(spent), "agy");
  const g3p = agy.groups.find((g) => g.key === "3p");
  assert.ok(g3p.spent && g3p.models.every((m) => m.disabled && m.why === "spent"));
  assert.match(g3p.label, /^Claude & GPT · spent, back \d/);
  assert.ok(agy.groups.find((g) => g.key === "gemini").models.every((m) => !m.disabled));
  assert.equal(launchArgs(agy, choiceOf(agy)).model, "gemini-3.8-flash-high", "Gemini first, on High");
  assert.equal(launchArgs(agy, choiceOf(agy, { model: "claude-opus-4-6-thinking" })).model, "gemini-3.8-flash-high", "a saved model that is spent is passed over");
  assert.equal(agy.room.spent, false, "agy's own room is Gemini's");
});

test("the default: your choice, else the last engine you started, else the first set up", () => {
  const es = entriesOf();
  assert.equal(pickDefault(es, { userDefault: "agy", lastUsed: "copilot" }).entry.id, "agy");
  assert.equal(pickDefault(es, { userDefault: null, lastUsed: "copilot" }).reason, "the engine you used last");
  assert.equal(pickDefault(es, {}).entry.id, `claude:${PERSONAL}`);
  const noCopilot = entriesOf(REAL, { engines: { ...ENGINES, copilot: false } });
  assert.equal(pickDefault(noCopilot, { userDefault: "copilot", lastUsed: "agy" }).entry.id, "agy", "a choice not set up now is passed over");
  assert.equal(pickDefault(es, { userDefault: "claude:gone" }).reason, "the first engine set up here");
});

test("the menu puts the free-first Recommended engine first and the default last, so its model and effort can be picked too", () => {
  const es = entriesOf();
  const rec = es.filter((e) => e.recommended).map((e) => e.id);
  assert.deepEqual(rec, ["agy"], "the gauge's free-first route picks agy's Gemini");
  const menu = menuEntries(es, `claude:${RIT}`);
  assert.deepEqual(menu.map((e) => e.id), ["agy", `claude:${PERSONAL}`, "copilot", `claude:${RIT}`]);
});

test("a missing engine stays listed, off, with the one step that fixes it", () => {
  const es = buildEntries({
    rows: toRows(REAL, NOW),
    engines: { claude: [RIT], agy: false, copilot: false },
    agy: { state: "missing", models: [] },
    nowMs: NOW,
  });
  assert.equal(byId(es, "agy").fix, "install");
  assert.equal(byId(es, "copilot").fix, "install");
  assert.equal(byId(es, `claude:${PERSONAL}`).fix, "signin", "a reading with no login here");
  assert.ok(!byId(es, `claude:${PERSONAL}`).usable && byId(es, `claude:${RIT}`).usable);
});

test("agy that is installed but fails to list says so and offers a retry, never 'not signed in'", () => {
  const es = buildEntries({ rows: [], engines: ENGINES, agy: { state: "error", models: [], error: "agy models did not answer." }, nowMs: NOW });
  const agy = byId(es, "agy");
  assert.equal(agy.fix, "retry");
  assert.equal(agy.signedIn, true);
  assert.equal(agy.failed, "agy models did not answer.");
  assert.equal(agy.recommended, false, "the free-first route only where a session can start");
  const ok = buildEntries({ rows: toRows(REAL, NOW), engines: ENGINES, agy: { state: "ok", models: AGY_MODELS }, nowMs: NOW });
  assert.equal(byId(ok, "agy").recommended, true);
});

test("before the launcher answers, Copilot is being checked, and a failed ask is an error to retry, never 'not installed'", () => {
  const waiting = byId(buildEntries({ rows: [], engines: null, nowMs: NOW }), "copilot");
  assert.ok(waiting.waiting && !waiting.usable && waiting.fix === null);
  const failed = byId(buildEntries({ rows: [], engines: null, enginesError: "no wsl", nowMs: NOW }), "copilot");
  assert.ok(failed.installed && failed.fix === "retry" && failed.failed === "no wsl");
});

test("a spent account is marked spent, so its Start is off", () => {
  const spent = [{ ...REAL[2], windows: { ...REAL[2].windows, five_hour: { used_percentage: 100, resets_at: S + 3_600 } } }];
  const e = byId(entriesOf(spent), `claude:${RIT}`);
  assert.ok(e.spent && e.usable, "still listed and startable once it returns");
});

test("Start sends the engine, account and model the launcher takes", () => {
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
  const none = buildEntries({ rows: [], engines: null, nowMs: NOW });
  assert.equal(launchArgs(byId(none, "claude"), choiceOf(byId(none, "claude"))), null, "no account known: plain claude, as before");
  assert.deepEqual(byId(none, "claude").models, [], "and it offers no model the launch would drop");
});

test("the button's title names the engine and its room", () => {
  const es = entriesOf();
  assert.equal(buttonTitle(byId(es, `claude:${RIT}`)), "Claude on RIT: 72% of the week left", "its week has less room than its session");
  assert.equal(buttonTitle(byId(es, "copilot")), "Start a Copilot session");
  const titled = (id, want) => buttonTitle(byId(es, id), choiceOf(byId(es, id), want));
  assert.equal(titled(`claude:${RIT}`), "Claude on RIT: 72% of the week left", "Default names nothing");
  assert.equal(titled(`claude:${RIT}`, { model: "opus", effort: "max" }), "Claude on RIT, Opus, Max effort: 72% of the week left");
  assert.equal(titled("agy"), "Antigravity, Gemini 3.8 Flash, High effort: 68% of the week left");
  assert.equal(titled("copilot"), "Start a Copilot session");
});

// `agy models` on 2026-12-24, in its own order.
const LIVE = [
  ["gemini-helium", "Gemini Helium"],
  ["gemini-4-hydrogen", "Gemini Hydrogen"],
].flatMap(([id, label]) => ["High", "XHigh", "Medium", "Low"].map((l) => ({ id: `${id}-${l.toLowerCase()}`, label: `${label} (${l})`, group: "gemini" })));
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
