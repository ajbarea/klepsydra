import { test } from "node:test";
import assert from "node:assert/strict";
import { ROUTE_ORDER, routeLane, toRows } from "./gauge.js";
import { AGE_TEXT_AFTER_MS, STALE_AFTER_MS, ageText, cellWhen, chipName, clockAt, dockKey, hiddenRows, leadOf, markOf, primaryChip, shownChips, toChips } from "./fleet/chips.js";

const NOW = Date.UTC(2026, 10, 18, 18, 23); // Wed 18 Nov, 1:23 PM EST
const S = NOW / 1000;
const win = (pct, inSec) => ({ used_percentage: pct, resets_at: S + inSec });
const reading = (account, label, windows, extra = {}) => ({
  account, label, written_at: S - 60, observed_at: S - 60, windows, ...extra,
});

// The readings the mockups show (readings.js SOURCE), times relative to NOW.
const LIVE = [
  reading("agy-primary", "Google AI Pro", { five_hour: win(7.2, 6720), seven_day: win(4.06, 590_000), claude_gpt: win(100, 7740) }, { harness: "agy", observed_at: S - 3000, written_at: S - 3000 }),
  reading("6f5fe38b-9f23", "Personal", { five_hour: win(9, 10_620), seven_day: win(45, 430_000) }),
  reading("96130a18-106b", "RIT-CS-DQL", { five_hour: win(2, 17_820), seven_day: win(0, 601_000) }, { observed_at: S - 30, written_at: S - 30 }),
];
const chips = (payload, now = NOW) => toChips(toRows(payload, now), now);

test("every route lane is reached by some engine's windows", () => {
  const lanes = [["agy", "five_hour"], ["agy", "claude_gpt"], ["copilot", "ai_credits"], ["api", "ai_credits"], ["claude", "five_hour"]]
    .map(([harness, window]) => routeLane({ harness, window }));
  assert.deepEqual(lanes, ROUTE_ORDER);
});

test("one chip per account, in route order, with Copilot's placeholder", () => {
  const c = chips(LIVE);
  assert.deepEqual(c.map((x) => x.name), ["Google AI Pro", "Copilot", "Claude · Personal", "Claude · RIT-CS-DQL"]);
  assert.equal(c[1].placeholder, true);
  assert.equal(c[1].when, "no reading yet");
});

test("order holds whichever account was read last", () => {
  const swapped = LIVE.map((r) => (r.label === "Personal" ? { ...r, written_at: S - 5, observed_at: S - 5 } : r));
  assert.deepEqual(chips(swapped).map((x) => x.name), chips(LIVE).map((x) => x.name));
});

test("the lead is the tightest account window; a spent model group never leads", () => {
  const [agy, , personal] = chips(LIVE);
  assert.equal(agy.lead.window, "five_hour", "claude_gpt is at 100% but is one group's pool");
  assert.equal(agy.value, "7%");
  assert.equal(agy.when, "1h 52m");
  assert.deepEqual(agy.pips.map((r) => r.window), ["five_hour", "seven_day", "claude_gpt"]);
  assert.equal(agy.out, false);
  assert.equal(personal.lead.window, "seven_day");
  assert.equal(personal.value, "45%");
});

test("a spent week reads out until its reset and hides the session", () => {
  const out = chips([reading("rit", "RIT-CS-DQL", { five_hour: win(0, 3600), seven_day: win(100, 33_120) })], NOW);
  const rit = out.find((c) => c.account === "rit");
  assert.equal(rit.out, true);
  assert.equal(rit.value, "out");
  assert.match(rit.when, /^until /);
  assert.deepEqual(rit.pips.map((r) => r.window), ["seven_day"]);
  assert.equal(rit.hidden.length, 1);
  assert.ok(rit.detail.some((l) => /hidden until the week resets/.test(l)));
});

test("a spent session (week not spent) leads and reads out", () => {
  const c = chips([reading("p", "Personal", { five_hour: win(100, 600), seven_day: win(40, 90_000) })]).find((x) => x.account === "p");
  assert.equal(c.lead.window, "five_hour");
  assert.equal(c.out, true);
  assert.deepEqual(c.hidden, []);
});

test("an account with only pools leads with the route's pool, the one with most room", () => {
  const api = chips([reading("api-1", "Personal API", { personal: win(30, 9000), ldqis: win(70, 9000) }, { harness: "api" })]);
  const c = api.find((x) => x.harness === "api");
  assert.equal(c.route?.window, "personal");
  assert.equal(c.lead.window, "personal");
});

test("a window that has reset shows the reset, not a countdown", () => {
  const r = reading("p", "Personal", { five_hour: win(50, -7200), seven_day: win(10, 90_000) });
  const c = chips([r]).find((x) => x.account === "p");
  // The ended session reads 0% and the week leads; the ended window stays a pip.
  assert.equal(c.lead.window, "seven_day");
  assert.ok(c.pips.some((p) => p.state === "reset"));
});

test("a stale reading dims and names its age; a fresh one does not", () => {
  const old = S - STALE_AFTER_MS / 1000 - 600;
  const c = chips([reading("agy", "Google AI Pro", { seven_day: win(95, 300_000) }, { harness: "agy", written_at: old, observed_at: old })]);
  assert.equal(c[0].stale, true);
  assert.equal(c[0].age, "ran 3h ago");
  assert.equal(chips(LIVE)[0].stale, false);
  assert.equal(chips(LIVE)[0].age, null);
});

test("#849: a stale Copilot reading shows ? and says its room is unknown; a fresh one its number", () => {
  const cop = (ago, pct = 19.15) => reading("copilot-primary", "GitHub Copilot (ajbarea)", { ai_credits: win(pct, 12 * 86400) },
    { harness: "copilot", written_at: S - ago, observed_at: S - ago });
  const stale = chips([cop(18 * 86400)]).find((x) => x.harness === "copilot");
  assert.equal(stale.value, "?");
  assert.equal(stale.unknown, true);
  assert.equal(stale.route, null);
  assert.ok(stale.detail.includes("Room unknown: too old to say; fleet accounts reads it again"));
  const fresh = chips([cop(600)]).find((x) => x.harness === "copilot");
  assert.equal(fresh.value, "19%");
  assert.equal(fresh.unknown, false);
  // A spent pool stays out however old: it holds until its reset.
  assert.equal(chips([cop(18 * 86400, 100)]).find((x) => x.harness === "copilot").value, "out");
  // A Claude or agy chip as old keeps its number, dimmed.
  const agy = chips([reading("agy", "Google AI Pro", { seven_day: win(40, 300_000) }, { harness: "agy", written_at: S - 86400, observed_at: S - 86400 })])[0];
  assert.equal(agy.value, "40%");
});

test("the route mark lands on the chip toRows recommends, once", () => {
  const c = chips(LIVE);
  const marked = c.filter((x) => x.route);
  assert.equal(marked.length, 1);
  assert.equal(marked[0].harness, "agy", "free first: agy Gemini (#411)");
  assert.ok(marked[0].detail.at(-1).startsWith("Route:"));
});

test("no readings: only the placeholder; no placeholder once Copilot reads", () => {
  assert.deepEqual(chips(null).map((c) => c.key), ["copilot:placeholder"]);
  assert.deepEqual(toChips([], NOW, []), []);
  const withCopilot = chips([...LIVE, reading("copilot-1", "Copilot", { five_hour: win(5, 999) }, { harness: "copilot" })]);
  assert.equal(withCopilot.filter((c) => c.harness === "copilot").length, 1);
  assert.equal(withCopilot.find((c) => c.harness === "copilot").placeholder, false);
});

test("marks: engine logos, an organisation's monogram, never a brand colour", () => {
  assert.deepEqual(markOf("claude", "Personal"), { icon: "claude" });
  assert.deepEqual(markOf("claude", "RIT-CS-DQL"), { mono: "RIT" });
  assert.deepEqual(markOf("claude", "  "), { icon: "claude" });
  assert.deepEqual(markOf("claude", "Acme Research Lab"), { mono: "ACME" });
  assert.deepEqual(markOf("agy", "Google AI Pro"), { icon: "agy" });
  assert.deepEqual(markOf("api", "LDQIS"), { icon: "anthropic" });
  assert.equal(chipName("claude", ""), "Claude");
  assert.equal(chipName("copilot", null), "Copilot");
});

test("leadOf keeps window order on a tie", () => {
  const rows = [
    { window: "five_hour", pct: 10, state: "live" },
    { window: "seven_day", pct: 10, state: "live" },
  ];
  assert.equal(leadOf(rows).lead.window, "five_hour");
});

test("the primary chip is the account read most recently", () => {
  assert.equal(primaryChip(chips(LIVE)).account, "96130a18-106b");
  assert.equal(primaryChip(chips(null)), null);
});

test("faces dock by account, then by engine, else nowhere", () => {
  const c = chips(LIVE);
  assert.equal(dockKey({ account: { id: "6f5fe38b-9f23" } }, c), "6f5fe38b-9f23");
  assert.equal(dockKey({ engine: "agy" }, c), "agy-primary");
  assert.equal(dockKey({ engine: "copilot" }, c), "copilot:placeholder");
  assert.equal(dockKey({ engine: "claude", account: { id: "gone" } }, c), null);
  assert.equal(dockKey({}, c), null);
  assert.equal(dockKey(null, c), null);
});

test("hiding any one account, any several, or all closes the rest up in order (#555)", () => {
  const all = chips(LIVE);
  const names = all.map((c) => c.id);
  for (let mask = 0; mask < 2 ** all.length; mask++) {
    const hidden = names.filter((_, i) => mask & (1 << i));
    assert.deepEqual(shownChips(all, hidden).map((c) => c.id), names.filter((id) => !hidden.includes(id)), `hidden: ${hidden}`);
  }
  assert.deepEqual(shownChips(all, ["gone", ""]).length, all.length, "an id no account has hides nothing");
});

test("a hidden account is still read: the route stays its own, never moved to an account that shows (#555)", () => {
  const all = chips(LIVE);
  const pick = all.find((c) => c.route);
  assert.equal(pick.id, "agy-primary");
  assert.ok(shownChips(all, [pick.id]).every((c) => !c.route), "no other chip takes the mark");
  assert.equal(all.find((c) => c.id === pick.id).route, pick.route, "and what was read is not written to");
});

test("Copilot hidden before its first reading stays hidden after it (#555)", () => {
  const waiting = chips(LIVE).find((c) => c.placeholder);
  const read = chips([...LIVE, reading("copilot-primary", "GitHub Copilot", { ai_credits: win(5, 999) }, { harness: "copilot" })]).find((c) => c.harness === "copilot");
  assert.equal(waiting.id, "copilot-primary");
  assert.equal(read.id, waiting.id);
});

test("two Claude accounts side by side are both named; one alone needs no name (#555)", () => {
  const all = chips(LIVE);
  const who = (list) => list.filter((c) => c.harness === "claude").map((c) => [c.who, c.mark]);
  assert.deepEqual(who(shownChips(all)), [["Personal", { icon: "claude" }], ["RIT", { icon: "claude" }]]);
  const others = (list) => list.filter((c) => c.harness !== "claude");
  assert.deepEqual(others(shownChips(all)), others(all), "the others stay as they are, mark and all");
  assert.deepEqual(who(shownChips(all, ["96130a18-106b"])), [[undefined, { icon: "claude" }]]);
  assert.deepEqual(who(shownChips(all, ["6f5fe38b-9f23"])), [[undefined, { mono: "RIT" }]]);
  const two = (a, b) => who(shownChips(chips([reading("a", a, { five_hour: win(1, 99) }), reading("b", b, { five_hour: win(2, 99) })]))).map(([w]) => w);
  assert.deepEqual(two("Acme Labs", "Acme Studio"), ["Acme Labs", "Acme Studio"], "one first word for two: each whole name");
  assert.deepEqual(two("", "Team"), ["Claude", "Team"]);
});

test("two accounts under one name are numbered by their ids, the same whichever is hidden or read last (#555)", () => {
  const two = (late) => chips(["b", "a"].map((id) => reading(id, "Personal", { five_hour: win(5, 99) }, id === late ? { written_at: S - 1, observed_at: S - 1 } : {})));
  for (const late of ["a", "b"]) {
    const all = two(late).filter((c) => !c.placeholder);
    assert.deepEqual(all.map((c) => [c.id, c.name]), [["a", "Claude · Personal 1"], ["b", "Claude · Personal 2"]]);
    assert.deepEqual(shownChips(all).map((c) => c.who), ["Personal 1", "Personal 2"]);
    assert.equal(shownChips(all, ["a"])[0].name, "Claude · Personal 2", "its number stays its own");
    assert.deepEqual(all[0].mark, { icon: "claude" });
  }
  assert.deepEqual(chips(LIVE).map((c) => c.name).filter((n) => / \d$/.test(n)), [], "no number where names differ");
  const none = chips(["a", "b"].map((id) => reading(id, "", { five_hour: win(5, 99) }))).filter((c) => !c.placeholder);
  assert.deepEqual(none.map((c) => c.name), ["Claude 1", "Claude 2"]);
});

test("a number stays its account's own: when its twin is hidden, and beside a name that ends in one (#555)", () => {
  const all = (...labels) => chips(labels.map((l, i) => reading(`id${i}`, l, { five_hour: win(5, 99) }))).filter((c) => !c.placeholder);
  assert.deepEqual(shownChips(all("Personal", "Personal", "Acme"), ["id0"]).map((c) => c.who).sort(), ["Acme", "Personal 2"]);
  const names = all("Personal", "Personal", "Personal 1").map((c) => c.name).sort();
  assert.deepEqual(names, ["Claude · Personal 1", "Claude · Personal 2", "Claude · Personal 3"]);
});

test("no account's name on the meter changes as another is hidden (#555)", () => {
  for (const labels of [["Quarry-Works-Engineering-Team", "Quarry-Works-Marketing-Team", "Quarry-Works-Fundraising-Team"], ["Acme", "Acme Engineering Lab", "RIT"], ["Personal", "Personal", "RIT"]]) {
    const all = chips(labels.map((l, i) => reading(`id-${i}`, l, { five_hour: win(5, 99) }))).filter((c) => !c.placeholder);
    const names = new Map(shownChips(all).map((c) => [c.id, c.who]));
    for (const { id } of all) for (const c of shownChips(all, [id])) assert.equal(c.who, names.get(c.id), `${id} hidden`);
  }
});

test("a long organisation's name is cut in the middle, and two that differ at the end still do (#555)", () => {
  const who = (...labels) => shownChips(chips(labels.map((l, i) => reading(`id${i}`, l, { five_hour: win(5, 99) })))).filter((c) => c.who).map((c) => c.who).sort();
  const long = "Acme Research Laboratory for Distributed Systems";
  const [n, s] = who(`${long} North`, `${long} South`);
  assert.ok([...n].length <= 18 && [...s].length <= 18 && n !== s, `${n} | ${s}`);
  assert.ok([...who("x".repeat(150), "Personal").at(-1)].length <= 18);
  assert.ok(chips([reading("a", long, { five_hour: win(5, 99) })]).some((c) => c.name.endsWith(long)), "its hover has it whole");
  // Names that differ only in the middle would be cut to the same letters.
  assert.deepEqual(who("Quarry Works Engineering Team", "Quarry Works Marketing Team"), ["Engineering Team", "Marketing Team"]);
  assert.deepEqual(who("Quarry Works Engineering Team", "Quarry Works Marketing Team", "Quarry Works"), ["Engineering Team", "Marketing Team", "Quarry Works"]);
  assert.deepEqual(who("Quarry Works Big Team", "Quarry Works Big Team Big Team"), ["Team", "Team Big Team"], "a name keeps its last word");
  assert.deepEqual(who("Quarry-Works-East-Team", "Quarry-Works-West-Team"), ["Quarry-Wo…ast-Team", "Quarry-Wo…est-Team"]);
  assert.deepEqual(who("Quarry-Works-Engineering-Team", "Quarry-Works-Marketing-Team"), ["Quarry-Wo…ing-Team 1", "Quarry-Wo…ing-Team 2"]);
  assert.deepEqual(who("Quarry Works Engineering Team", "Quarry Works Marketing Team", "Engineering Team", "Engineering Team 1"),
    ["Engineering Team 1", "Engineering Team 2", "Engineering Team 3", "Marketing Team"], "a number another name has is passed over");
});

test("every chip carries a spoken line naming each shown window", () => {
  for (const c of chips(LIVE)) {
    assert.ok(c.spoken.startsWith(c.name));
    if (!c.placeholder) for (const r of c.windows) assert.ok(c.spoken.length > c.name.length, r.window);
  }
});

test("the chip view's imports resolve (a missing export fails here, not in the strip)", async () => {
  const view = await import("./fleet/chipview.js");
  assert.equal(typeof view.syncChips, "function");
  assert.equal(typeof view.dockSlots, "function");
});

// Each window keeps its own reading's age.
const agyFresh = reading("agy", "Google AI Pro", { five_hour: win(7, 6720), seven_day: win(4, 590_000) }, { harness: "agy" });
const agyOld = (pct, age) => reading("agy", "Google AI Pro", { claude_gpt: win(pct, 4 * 86_400) }, { harness: "agy", written_at: S - age, observed_at: S - age });

test("a window kept from an older reading names its own age in the hover", () => {
  const [agy] = chips([agyFresh, agyOld(100, 2 * 86_400)]);
  assert.equal(agy.lead.window, "five_hour");
  assert.equal(agy.stale, false, "the lead's own reading is fresh");
  assert.ok(agy.detail.some((l) => /^Claude & GPT 100% · out until \w{3} \d{1,2}:\d\d [AP]M · read 2d ago$/.test(l)), agy.detail.join(" | "));
  assert.ok(agy.detail.some((l) => /^Current session 7% · resets [^·]+\)$/.test(l)), "a fresh window carries no age");
});

test("a chip whose lead window is old is stale and says its age", () => {
  const old = reading("agy", "Google AI Pro", { five_hour: win(70, 6720) }, { harness: "agy", written_at: S - 4 * 3600, observed_at: S - 4 * 3600 });
  const [agy] = chips([old]);
  assert.equal(agy.stale, true);
  assert.equal(agy.age, "ran 4h ago", "its number is as new as its last run");
  assert.ok(agy.detail.includes("Antigravity reports its usage only while it runs"), agy.detail.join(" | "));
  // Only the lead decides: a fresh lead beside an old window is not stale.
  assert.equal(chips([agyFresh, agyOld(10, 4 * 3600)])[0].stale, false);
  // And an old lead under a fresh reading of another window is.
  const weekOld = reading("me", "Personal", { seven_day: win(90, 86_400) }, { written_at: S - 4 * 3600, observed_at: S - 4 * 3600 });
  const me = chips([reading("me", "Personal", { five_hour: win(5, 3600) }), weekOld]).find((c) => c.account === "me");
  assert.equal(me.lead.window, "seven_day");
  assert.equal(me.stale, true);
  assert.equal(me.age, "4h old");
  assert.ok(!me.detail.some((l) => l.includes("only while it runs")));
});

test("ages are written from 30 minutes; the linear row only once stale", () => {
  assert.equal(ageText(AGE_TEXT_AFTER_MS - 60_000), null);
  assert.equal(ageText(AGE_TEXT_AFTER_MS), "30m old");
  assert.equal(ageText(Number.NaN), null);
  const at = (min) => chips([reading("p", "Personal", { five_hour: win(9, 9000) }, { written_at: S - min * 60, observed_at: S - min * 60 })])
    .find((c) => c.account === "p");
  assert.equal(at(20).ageText, null);
  assert.equal(at(50).ageText, "50m old");
  assert.equal(at(50).age, null, "the linear row stays quiet until stale");
  assert.equal(at(200).age, "3h old");
});

test("a spent week hides only its own account's session, on every surface", () => {
  const rows = toRows([
    reading("rit", "RIT", { five_hour: win(0, 3600), seven_day: win(100, 33_120) }),
    reading("me", "Personal", { five_hour: win(5, 3600), seven_day: win(40, 33_120) }),
  ], NOW);
  const hidden = [...hiddenRows(rows)];
  assert.deepEqual(hidden.map((r) => r.key), ["rit:five_hour"]);
  assert.deepEqual(leadOf(rows.filter((r) => r.account === "rit")).hidden, hidden);
});

test("boundary inputs: no rows, a spent window with no reset time, a label that names no organisation", () => {
  assert.deepEqual(leadOf([]), { lead: null, out: false, hidden: [] });
  assert.equal(cellWhen({ state: "live", pct: 100, isCapped: true, resetsAt: Number.NaN }, NOW), "until it resets");
  assert.equal(chipName("claude", "Claude"), "Claude");
  assert.deepEqual(markOf("claude", "Claude"), { icon: "claude" });
  assert.deepEqual(markOf("claude", "RIT-CS-DQL"), { mono: "RIT" });
});

test("clockAt: today's time alone, another day's with its weekday, as toLocale* wrote them", () => {
  // Local noon, so an hour either way stays on the same day in any time zone.
  const noon = new Date(2026, 10, 18, 12, 0).getTime();
  const sec = (ms) => ms / 1000;
  const time = (ms) => new Date(ms).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
  assert.equal(clockAt(sec(noon + 3_600_000), noon), time(noon + 3_600_000));
  const later = noon + 2 * 86_400_000;
  assert.equal(clockAt(sec(later), noon), `${new Date(later).toLocaleDateString("en-US", { weekday: "short" })} ${time(later)}`);
  assert.equal(clockAt(sec(later), noon), "Fri 12:00 PM");
  assert.equal(clockAt(Number.NaN, noon), null);
  assert.equal(clockAt(1e13, noon), null, "past Date's range: no time, no throw");
  assert.equal(clockAt(null, noon), null, "null is no time, not 1970");
});

test("a reset time past Date's range draws instead of stopping the redraw", () => {
  const bad = reading("me", "Personal", { five_hour: win(100, 3600), seven_day: { used_percentage: 40, resets_at: 1e13 } });
  const me = chips([bad]).find((c) => c.account === "me");
  assert.ok(me.detail.includes("This week 40% · resets at a time the reading does not give"), me.detail.join(" | "));
});

// The chip classifies windows as routing does (routeGroup), not by a list of its own.
test("a spent agy week closes only the Gemini lane: Claude & GPT leads, with the route, not 'out'", () => {
  const rows = toRows([reading("agy", "Google AI Pro", { five_hour: win(0, 3600), seven_day: win(100, 86_400), claude_gpt: win(10, 7200) }, { harness: "agy" })], NOW);
  assert.deepEqual(rows.filter((r) => r.isBestRoute).map((r) => r.key), ["agy:claude_gpt"], "gauge.test.js's real AGY windows case");
  const [agy] = toChips(rows, NOW);
  assert.equal(agy.out, false);
  assert.equal(agy.lead.window, "claude_gpt");
  assert.equal(agy.value, "10%");
  assert.ok(agy.route, "the chip carries the route");
  assert.deepEqual(agy.hidden.map((r) => r.window), ["five_hour"], "the Gemini lane's session waits for its week");
  assert.ok(agy.pips.some((r) => r.window === "seven_day"), "the spent week still shows as a full pip");
});

test("a spent pool never leads while another lane is open: Gemini leads over a spent Claude & GPT", () => {
  const rows = toRows([reading("agy", "Google AI Pro", { gemini: win(20, 3600), claude_gpt: win(100, 7200) }, { harness: "agy" })], NOW);
  assert.deepEqual(rows.filter((r) => r.isBestRoute).map((r) => r.window), ["gemini"]);
  const [agy] = toChips(rows, NOW);
  assert.equal(agy.out, false);
  assert.equal(agy.lead.window, "gemini");
  assert.equal(agy.value, "20%");
  assert.deepEqual(agy.hidden, [], "a spent pool hides nothing in another lane");
});

test("every lane spent: the chip is out until the lane that comes back first", () => {
  const rows = toRows([reading("agy", "Google AI Pro", { five_hour: win(10, 3600), seven_day: win(100, 3 * 86_400), claude_gpt: win(100, 7200) }, { harness: "agy" })], NOW);
  const [agy] = toChips(rows, NOW);
  assert.equal(agy.out, true);
  assert.equal(agy.lead.window, "claude_gpt", "back in 2 h, before the week");
});

test("an API key's pools: the one with most room leads, a spent one never does", () => {
  const rows = toRows([reading("api", "LDQIS", { ai_credits: win(100, 3600), personal: win(70, 3600), ldqis: win(30, 3600) }, { harness: "api" })], NOW);
  const [api] = toChips(rows, NOW, []);
  assert.equal(api.out, false);
  assert.equal(api.lead.window, "ldqis");
});

test("spent is the row's own isCapped, the one routing reads", () => {
  const rows = toRows([reading("me", "Personal", { five_hour: win(40, 3600), seven_day: win(50, 86_400) })], NOW);
  for (const r of rows) r.isCapped = true; // routing's verdict, whatever the percent
  const me = toChips(rows, NOW, []).find((c) => c.account === "me");
  assert.equal(me.out, true);
});

test("chips follow the route order by their windows' lanes (agy, Copilot, API, Claude)", () => {
  const c = toChips(toRows([
    reading("me", "Personal", { five_hour: win(1, 3600) }),
    reading("api", "Key", { ai_credits: win(1, 3600) }, { harness: "api" }),
    reading("agy", "Google AI Pro", { five_hour: win(1, 3600) }, { harness: "agy" }),
  ], NOW), NOW);
  assert.deepEqual(c.map((x) => x.harness), ["agy", "copilot", "api", "claude"]);
});

test("the route's group leads even when an earlier lane is open but has no room to route", () => {
  // agy's session at 92% is not spent, but routing needs more room than that.
  const rows = toRows([reading("agy", "Google AI Pro", { five_hour: win(92, 3600), seven_day: win(10, 86_400), claude_gpt: win(10, 7200) }, { harness: "agy" })], NOW);
  assert.deepEqual(rows.filter((r) => r.isBestRoute).map((r) => r.window), ["claude_gpt"]);
  const [agy] = toChips(rows, NOW);
  assert.equal(agy.lead.window, "claude_gpt");
});

test("with the route on another chip: the open groups in route order, the one with most room first", () => {
  const agyFree = reading("agy", "Google AI Pro", { five_hour: win(5, 3600), seven_day: win(5, 86_400) }, { harness: "agy" });
  // personal comes first in window order; ldqis has more room, so it leads.
  const pools = reading("api", "Key", { personal: win(70, 3600), ldqis: win(30, 3600) }, { harness: "api" });
  const api = toChips(toRows([agyFree, pools], NOW), NOW).find((c) => c.harness === "api");
  assert.equal(api.route, null);
  assert.equal(api.lead.window, "ldqis");
  // Neither agy lane can route (Gemini's session and the pool are nearly full), so the route is Claude's;
  // the agy chip still leads with its first lane in route order, not the emptier one.
  const tight = reading("agy", "Google AI Pro", { five_hour: win(99.8, 3600), seven_day: win(10, 86_400), claude_gpt: win(99.2, 7200) }, { harness: "agy" });
  const [agy] = toChips(toRows([tight, reading("me", "Personal", { five_hour: win(5, 3600) })], NOW), NOW);
  assert.equal(agy.route, null);
  assert.equal(agy.lead.window, "five_hour");
});

// ── accounts that are out (#1274) ───────────────────────────────────────────
const spent = (id, label, inSec, extra) => reading(id, label, { five_hour: win(3, 60), seven_day: win(100, inSec) }, extra);
const order = (list) => list.map((c) => `${c.resting ? "-" : ""}${c.id}`);

test("the meter's chips: those with room in the route's order, then the resting ones, soonest back first (#1274)", () => {
  const all = chips([LIVE[0], spent("b", "Acme", 9000), reading("c", "Personal", { five_hour: win(9, 60) }), spent("d", "RIT", 7000)]);
  assert.deepEqual(all.map((c) => c.id), ["agy-primary", "copilot-primary", "b", "c", "d"], "Settings keeps the order it had");
  assert.deepEqual(order(shownChips(all)), ["agy-primary", "copilot-primary", "c", "-d", "-b"]);
  assert.ok(shownChips(chips(LIVE)).every((c) => !c.resting), "none out");
  assert.deepEqual(order(shownChips(all, ["d"])), ["agy-primary", "copilot-primary", "c", "-b"], "a hidden account that is out is not in the group");
  assert.deepEqual(order(shownChips(all, ["agy-primary", "copilot-primary", "c"])), ["-d", "-b"]);
  const [d, b] = shownChips(all).slice(-2);
  assert.ok(!d.next && !b.next);
  assert.equal(shownChips(all, ["agy-primary", "copilot-primary", "c"])[0].next, true, "nobody shown has room: the first back reads whole");
});

test("a resting chip wears its own mark, and a name only when two of them share one (#1274)", () => {
  const rest = (...payload) => shownChips(chips(payload)).filter((c) => c.resting).map((c) => [c.who ?? null, c.mark.mono ?? c.mark.icon]);
  assert.deepEqual(rest(spent("a", "Personal", 60), spent("b", "RIT", 120)), [[null, "claude"], [null, "RIT"]]);
  assert.deepEqual(rest(spent("a", "Personal", 60), spent("b", "Personal", 120), spent("c", "RIT", 180)), [["Personal 1", "claude"], ["Personal 2", "claude"], [null, "RIT"]]);
  assert.deepEqual(rest(spent("a", "Acme Labs", 60), spent("b", "Acme Studio", 120)), [["Acme Labs", "ACME"], ["Acme Studio", "ACME"]]);
  const agy = { harness: "agy" };
  assert.deepEqual(rest(spent("a", "Google AI Pro", 60, agy), spent("b", "Google AI Pro", 120, agy)), [["Google AI Pro 1", "agy"], ["Google AI Pro 2", "agy"]]);
  // The one left with room is named as it was, so nothing but the group changes.
  const [me] = shownChips(chips([spent("b", "RIT", 60), reading("a", "Personal", { five_hour: win(5, 60) })])).filter((c) => c.id === "a");
  assert.deepEqual([me.who, me.mark], ["Personal", { icon: "claude" }]);
});

test("a resting chip says when it is back, and its hover keeps every window (#1274)", () => {
  const [rit] = chips([spent("r", "RIT", 2 * 86_400)]).filter((c) => c.out);
  assert.equal(rit.back, clockAt(S + 2 * 86_400, NOW, { brief: true }));
  assert.deepEqual(rit.detail.slice(0, 3), ["Claude · RIT", "Current session: hidden until the week resets", `This week 100% · out until ${clockAt(S + 2 * 86_400, NOW)}`]);
  const row = { ...rit.lead, resetsAt: Number.NaN };
  assert.equal(toChips([row], NOW).find((c) => c.out).back, "no reset time");
});

test("clockAt: brief drops the minutes on the hour; a day a week off or more has its date, not a day of this week (#1274)", () => {
  const noon = new Date(2026, 10, 18, 12, 0); // a Wednesday
  const at = (d, h, m, opts) => clockAt(new Date(2026, 10, 18 + d, h, m).getTime() / 1000, noon.getTime(), opts);
  const brief = { brief: true };
  assert.deepEqual([at(0, 19, 0, brief), at(0, 19, 5, brief), at(1, 19, 0, brief), at(6, 23, 30, brief), at(7, 0, 0, brief), at(12, 19, 0, brief)], ["7 PM", "7:05 PM", "Thu 7 PM", "Tue 11:30 PM", "Nov 25", "Nov 30"]);
  assert.deepEqual([at(1, 19, 0), at(7, 11, 0), at(12, 19, 0)], ["Thu 7:00 PM", "Nov 25, 11:00 AM", "Nov 30, 7:00 PM"]);
});
