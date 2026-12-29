import { test } from "node:test";
import assert from "node:assert/strict";
import {
  MODEL_CAP, NAME_CAP, OTHER, PARTIAL_LABEL, costText, modelName, tokensByModel, activeTime, attributionName, cacheShare, chipLabel, compactNumber, compactPick, costLine, fullNumber,
  ledgerLine, receiptParts, receiptText, sumTotals, todaySessions, tokensByCharacter, topAttribution, totalTokens,
} from "./fleet/ledger.js";
import { drawerCharacters } from "./fleet/model.js";

test("compactNumber reads at a glance and rounds up into the next unit", () => {
  const cases = [[0, "0"], [999, "999"], [1000, "1k"], [1234, "1.2k"], [34_000, "34k"], [34_400, "34k"], [999_499, "999k"],
    [999_950, "1M"], [1_200_000, "1.2M"], [9_960_000, "10M"], [86_000_000, "86M"], [1_500_000_000, "1.5B"], [999_960_000, "1B"]];
  for (const [value, text] of cases) assert.equal(compactNumber(value), text, String(value));
  for (const bad of [-5, NaN, undefined, null, "x"]) assert.equal(compactNumber(bad), "0", String(bad));
});

test("the cached share is cache reads over every input-side token, output left out", () => {
  assert.equal(cacheShare({ input: 100, output: 9999, cache_read: 800, cache_creation: 100 }), 0.8);
  assert.equal(cacheShare({ input: 0, output: 50, cache_read: 0, cache_creation: 0 }), null);
  assert.equal(cacheShare({}), null);
  assert.equal(totalTokens({ input: 1, output: 2, cache_read: 3, cache_creation: 4 }), 10);
});

test("the receipt names what happened, with the zeros left out", () => {
  const full = {
    lines_added: 312, lines_removed: 40, commits: 2, pull_requests: 1,
    tokens: { input: 100_000, output: 40_000, cache_read: 1_000_000, cache_creation: 60_000 },
  };
  // 1,000,000 / 1,160,000 = 86% of the input side.
  assert.equal(receiptText(receiptParts(full)), "+312 −40 lines · 2 commits · 1 PR · 1.2M tokens (86% cached)");
  const some = { ...full, commits: 0, lines_removed: 0, tokens: { output: 12 } };
  assert.equal(receiptText(receiptParts(some)), "+312 −0 lines · 1 PR · 12 tokens");
  assert.deepEqual(receiptParts({}), []);
  assert.deepEqual(receiptParts({ commits: 0, tokens: { input: 0 } }), []);
  assert.equal(receiptText(receiptParts({ commits: 1 })), "1 commit");
});

test("the compact receipt keeps the three most informative parts in reading order", () => {
  const parts = receiptParts({
    lines_added: 5, lines_removed: 1, commits: 2, pull_requests: 1, tokens: { input: 5 },
  });
  assert.deepEqual(parts.map((p) => p.key), ["lines", "commits", "prs", "tokens"]);
  assert.deepEqual(compactPick(parts).map((p) => p.key), ["lines", "commits", "prs"], "tokens go first");
  const noPr = receiptParts({ lines_added: 5, commits: 2, tokens: { input: 5 } });
  assert.deepEqual(compactPick(noPr).map((p) => p.key), ["lines", "commits", "tokens"]);
  assert.deepEqual(compactPick(noPr.slice(0, 1)).map((p) => p.key), ["lines"]);
});

test("the guardrail chip counts refused calls and names them in full, never as 'blocked', which the header says of a stuck session (#974)", () => {
  assert.equal(chipLabel(0), null);
  assert.equal(chipLabel(undefined), null);
  assert.deepEqual(chipLabel(1), { short: "1 refused", full: "1 refused: tool call a hook or config rule turned down" });
  assert.deepEqual(chipLabel(3), { short: "3 refused", full: "3 refused: tool calls a hook or config rule turned down" });
  for (const n of [1, 2, 40]) assert.ok(chipLabel(n).full.startsWith(chipLabel(n).short), "label in name");
});

test("a card's ledger line is absent when all zero, and shows a chip with no receipt", () => {
  assert.equal(ledgerLine(undefined), null);
  assert.equal(ledgerLine({ tokens: {}, guardrail_rejects: 0, commits: 0 }), null);
  const chipOnly = ledgerLine({ guardrail_rejects: 2 });
  assert.equal(chipOnly.full, "");
  assert.equal(chipOnly.chip.short, "2 refused");
  const both = ledgerLine({ commits: 2, pull_requests: 1, lines_added: 1, tokens: { input: 1 }, guardrail_rejects: 1 });
  assert.equal(both.short, "+1 \u22120 lines \u00b7 2 commits \u00b7 1 PR");
});

test("#515: the receipt names the last request's context, and warns on it alone at the budget", () => {
  const normal = ledgerLine({ tokens: { input: 50_000, output: 1_000 } }, false, 50_000);
  assert.equal(normal.warn, false);
  assert.equal(normal.why, null);
  assert.equal(normal.full, "50k context \u00b7 51k tokens (0% cached)");

  const atBudget = ledgerLine({ tokens: { input: 100_000 } }, false, 300_000);
  assert.equal(atBudget.warn, true);
  assert.equal(atBudget.full, "300k context \u00b7 100k tokens (0% cached)");
  assert.match(atBudget.why, /300k tokens of context, past the fleet's 300k budget/);
  assert.equal(ledgerLine({ tokens: { input: 1 } }, false, 299_999).warn, false, "one under the budget");

  // A session's total grows with every call by design: 211M in one session is the cost, not the alarm.
  const bigTotal = ledgerLine({ tokens: { input: 211_000_000, cache_read: 200_000_000 } }, false, 10_000);
  assert.equal(bigTotal.warn, false);
  assert.equal(ledgerLine({ tokens: { input: 5_000_000 } }).warn, false, "no request size recorded: no warning");

  const busy = { lines_added: 40, lines_removed: 2, commits: 3, pull_requests: 1, tokens: { input: 900_000 } };
  assert.doesNotMatch(ledgerLine(busy, false, 120_000).short, /context/, "under the budget a compact card keeps its usual parts");
  const over = ledgerLine(busy, false, 420_000);
  assert.match(over.short, /420k context/, "past it a compact card keeps the request size");
  assert.equal(over.short.split(" \u00b7 ").length, 3);
});

test("the drawer's totals add every session", () => {
  const day = {
    sessions: {
      a: { tokens: { input: 1, output: 2, cache_read: 3, cache_creation: 4 }, commits: 1, active: { user_ms: 60_000, cli_ms: 5000 }, api_errors: 2, cost_usd_estimate_micros: 1_500_000 },
      b: { tokens: { input: 10 }, commits: 2, active: { cli_ms: 120_000 }, api_refusals: 1 },
    },
  };
  const all = sumTotals(todaySessions(day).map(([, t]) => t));
  assert.deepEqual(all.tokens, { input: 11, output: 2, cache_read: 3, cache_creation: 4 });
  assert.equal(all.commits, 3);
  assert.deepEqual(all.active, { user_ms: 60_000, cli_ms: 125_000 });
  assert.equal(all.api_errors, 2);
  assert.equal(all.api_refusals, 1);
  assert.deepEqual(todaySessions(day, "b").map(([id]) => id), ["b"]);
  assert.deepEqual(todaySessions(day, "zzz"), []);
  assert.deepEqual(todaySessions(undefined), []);
});

test("active time, counts and the cost line print plainly", () => {
  assert.equal(activeTime(0), "0m");
  assert.equal(activeTime(30_000), "<1m");
  assert.equal(activeTime(4 * 60_000), "4m");
  assert.equal(activeTime(72 * 60_000), "1h 12m");
  assert.equal(activeTime(125 * 60_000), "2h 05m");
  assert.equal(fullNumber(1234567), "1,234,567");
  assert.equal(costLine(0), null);
  assert.match(costLine(500), /^≈ under \$0\.01 /);
  assert.equal(costText(1_234_567), "$1.23");
  assert.equal(costText(500), "under $0.01");
  assert.equal(costText(0), "none");
});

const CAST = {
  faces: "kourai",
  characters: {
    af_heart: { name: "Cupid", accent: "#D55E00", face: "cupid" },
    am_puck: { name: "Puck", accent: "#009E73", face: "puck" },
  },
};

test("the Ledger's character for a session is its face's, on the wall or gone from it", () => {
  const named = (sessions, day) => Object.fromEntries(drawerCharacters(sessions, CAST, day));
  const cupid = { name: "Cupid", accent: "#D55E00", character: true };
  const onWall = { session_id: "s1", face: "af_heart" };
  assert.deepEqual(named([onWall], {}), { s1: cupid });
  assert.deepEqual(named([], { faces: { s2: "af_heart" } }), { s2: cupid }, "its card is gone");
  assert.deepEqual(named([onWall], { faces: { s1: "am_puck" } }), { s1: cupid }, "the card's record names it while it is there");
  // A face this theme cannot draw: a card is its medallion, a session gone is no one.
  assert.deepEqual(named([{ session_id: "w", name: "docs", face: "am_onyx" }], {}), { w: { name: "docs", accent: null, character: false } });
  for (const faces of [{ g: "am_onyx" }, { g: "constructor" }, { g: "" }, { g: null }, { g: 7 }, null, undefined]) {
    assert.deepEqual(named([], { faces }), {}, JSON.stringify(faces));
  }
  const odd = drawerCharacters([], CAST, { faces: JSON.parse('{"__proto__":"af_heart"}') });
  assert.deepEqual(odd.get("__proto__"), cupid, "own keys, whatever they are called");
  assert.deepEqual([...drawerCharacters([onWall], undefined, null).values()].map((w) => w.character), [false], "no theme, no character");
});

test("tokens by character: one row a character, largest first, with Other sessions last", () => {
  const t = (input) => ({ tokens: { input } });
  const faces = { a: "af_heart", b: "af_heart", c: "am_puck", odd: "am_michael" };
  const names = drawerCharacters([{ session_id: "b", name: "docs", face: "af_heart" }], CAST, { faces });
  // "gone" has no card and no face kept; "odd" has a face this cast lacks.
  const sessions = [["a", t(10)], ["b", t(5)], ["c", t(40)], ["odd", t(7)], ["gone", t(2)], ["zero", t(0)], ["huge", t(900)]];
  const rows = tokensByCharacter(sessions, names);
  assert.deepEqual(rows.map((r) => [r.name, r.tokens]), [["Puck", 40], ["Cupid", 15], ["Other sessions", 909]]);
  assert.equal(rows[0].accent, "#009E73");
  // Other sessions is last whatever its size, and says what it holds.
  assert.equal(rows[2].label, "Other sessions: 3 with no character");
  assert.equal(rows[2].other, true);
  assert.ok(!rows[0].other && rows[0].label === undefined);
  assert.equal(rows.reduce((n, r) => n + r.tokens, 0), 10 + 5 + 40 + 7 + 2 + 900, "totals unchanged");
  assert.deepEqual(tokensByCharacter([["x", t(0)]], new Map()), []);
  // A medallion's card is no character: its tokens are Other sessions'.
  const plain = drawerCharacters([{ session_id: "m", name: "docs" }], CAST, {});
  assert.deepEqual(tokensByCharacter([["m", t(4)]], plain).map((r) => [r.name, r.tokens]), [["Other sessions", 4]]);
});

test("attribution is honest about redacted and capped names", () => {
  assert.equal(attributionName("skills", "third-party"), "third-party (names redacted by Claude Code)");
  assert.equal(attributionName("plugins", "third-party"), "third-party (names redacted by Claude Code)");
  assert.equal(attributionName("mcp_servers", "custom"), "custom (names redacted by Claude Code)");
  assert.equal(attributionName("skills", "custom"), "custom", "custom is redaction only for MCP servers");
  assert.equal(attributionName("mcp_servers", "third-party"), "third-party");
  assert.match(attributionName("skills", "(other)"), /^other \(past the 32 names/);
  assert.equal(attributionName("skills", "other"), "other", "a real name is never the cap");
  assert.equal(attributionName("skills", "graphe:latex"), "graphe:latex");
});

test("the cap's key and size match ledger.rs", async () => {
  const { readFileSync } = await import("node:fs");
  const rust = readFileSync(new URL("../src-tauri/fleet/src/ledger.rs", import.meta.url), "utf8");
  assert.match(rust, new RegExp(`pub const MAX_NAMES: usize = ${NAME_CAP};`));
  assert.ok(rust.includes(`pub const OTHER: &str = "${OTHER}";`));
});

test("the top attribution rows merge sessions, rank and count the rest", () => {
  const attribution = {
    a: { skills: { x: 5, y: 1, z: 9 } },
    b: { skills: { x: 6, w: 0 }, plugins: { p: 3 } },
    c: { skills: { x: 100 } },
  };
  const top = topAttribution(attribution, "skills", ["a", "b"], 2);
  assert.deepEqual(top.rows, [{ name: "x", tokens: 11 }, { name: "z", tokens: 9 }]);
  assert.deepEqual([top.more, top.moreTokens], [1, 1]);
  assert.deepEqual(topAttribution(attribution, "mcp_servers", ["a", "b", "c"]), { rows: [], more: 0, moreTokens: 0 });
  assert.deepEqual(topAttribution(undefined, "skills", ["a"]).rows, []);
});

test("the cost line says whose estimate it is and where the bill is", () => {
  const line = costLine(1_234_567);
  assert.ok(line.startsWith("≈ $1.23 "), line);
  assert.match(line, /Claude Code's local list-price estimate/);
  assert.match(line, /not your bill/);
  assert.match(line, /Console usage page or claude\.ai usage settings/);
  assert.ok(!line.includes("\u2014"), "no em-dash");
});

test("a partial session shows a short mark with the reason in full", () => {
  assert.equal(PARTIAL_LABEL, "Some telemetry for this session was not received: klepsydra was not running for part of it.");
  assert.deepEqual(ledgerLine({ commits: 1 }, true).partial, { text: "partial", label: PARTIAL_LABEL });
  assert.equal(ledgerLine({ commits: 1 }).partial, null);
  assert.equal(ledgerLine({ commits: 1 }, false).partial, null);
  // The mark is on the line even when nothing else is, but never without a ledger.
  const alone = ledgerLine({ tokens: {}, commits: 0 }, true);
  assert.equal(alone.full, "");
  assert.equal(alone.partial.text, "partial");
  assert.equal(ledgerLine(undefined, true), null);
  // It does not cost the receipt a part: the compact fit budget stays three.
  const full = ledgerLine({ commits: 2, pull_requests: 1, lines_added: 1, tokens: { input: 1 } }, true);
  assert.equal(full.short, "+1 \u22120 lines \u00b7 2 commits \u00b7 1 PR");
});

test("tokens by model add a model's sessions, largest first, with its estimate", () => {
  const models = {
    a: { "claude-opus-5-5": { tokens: { input: 1, output: 2, cache_read: 3, cache_creation: 4 }, cost_usd_estimate_micros: 1_500_000 }, "claude-haiku-5": { tokens: { input: 100 }, cost_usd_estimate_micros: 500 } },
    b: { "claude-opus-5-5": { tokens: { output: 10 }, cost_usd_estimate_micros: 250_000 }, "(other)": { tokens: { input: 1 } } },
    c: { "claude-opus-5-5": { tokens: { output: 999 } } },
  };
  assert.deepEqual(tokensByModel(models, ["a", "b"]), [
    { name: "claude-opus-5-5", tokens: 20, micros: 1_750_000 },
    { name: "claude-haiku-5", tokens: 100, micros: 500 },
    { name: "(other)", tokens: 1, micros: 0 },
  ].sort((x, y) => y.tokens - x.tokens || x.name.localeCompare(y.name)));
  assert.deepEqual(tokensByModel(models, ["zzz"]), []);
  assert.deepEqual(tokensByModel(undefined, ["a"]), []);
  // A model with no tokens and no cost is not a row.
  assert.deepEqual(tokensByModel({ a: { m: { tokens: {} } } }, ["a"]), []);
});

test("the model cap is named honestly and matches ledger.rs", async () => {
  assert.match(modelName("(other)"), /^other \(past the 16 models/);
  assert.equal(modelName("claude-opus-5-5"), "claude-opus-5-5");
  const { readFileSync } = await import("node:fs");
  const rust = readFileSync(new URL("../src-tauri/fleet/src/ledger.rs", import.meta.url), "utf8");
  assert.match(rust, new RegExp(`pub const MAX_MODELS: usize = ${MODEL_CAP};`));
});

