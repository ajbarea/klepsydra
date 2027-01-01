import { test } from "node:test";
import assert from "node:assert/strict";
import { WINDOW_ORDER, ROUTE_ORDER, FLEET_ROOM_PCT, rampColor, rampPosition, formatCountdown, formatCountdownShort, formatAge, formatAgeShort, evaluate, formatPct, formatPctShort, ringDash, ringCap, ringStyle, entryText, usageRows, toRows, SHOW_AGE_AFTER_MS, STALE_AFTER_MS, DROP_AFTER_MS, WAITING, harnessOf, harnessGroups, routeLane, backOf, restingLast } from "./gauge.js";

const STOPS = { low: "#3b82f6", mid: "#eab308", high: "#ef4444", midAt: 60, highAt: 85 };
const NOW = 1_800_000_000_000; // fixed clock
const secs = (ms) => ms / 1000;

test("blend ramp lands exactly on each stop", () => {
  assert.equal(rampColor(0, STOPS), "color-mix(in oklab, #eab308 0%, #3b82f6)");
  assert.equal(rampColor(60, STOPS), "color-mix(in oklab, #eab308 100%, #3b82f6)");
  assert.equal(rampColor(100, STOPS), "color-mix(in oklab, #ef4444 100%, #eab308)");
});

test("blend ramp mixes proportionally between stops", () => {
  assert.equal(rampPosition(30, 60).t, 0.5);
  assert.equal(rampPosition(80, 60).t, 0.5);
  assert.equal(rampColor(30, STOPS), "color-mix(in oklab, #eab308 50%, #3b82f6)");
});

test("bands ramp switches at its own thresholds", () => {
  assert.equal(rampColor(0, STOPS, "bands"), "#3b82f6");
  assert.equal(rampColor(59, STOPS, "bands"), "#3b82f6");
  assert.equal(rampColor(60, STOPS, "bands"), "#eab308");
  assert.equal(rampColor(84, STOPS, "bands"), "#eab308");
  assert.equal(rampColor(85, STOPS, "bands"), "#ef4444");
  assert.equal(rampColor(100, STOPS, "bands"), "#ef4444");
});

test("ramp clamps out-of-range input", () => {
  // spend_limit can report above 100; it must pin, not overshoot into nonsense.
  assert.equal(rampColor(140, STOPS), rampColor(100, STOPS));
  assert.equal(rampColor(-20, STOPS), rampColor(0, STOPS));
  assert.equal(rampColor(NaN, STOPS), rampColor(0, STOPS));
});

test("blend ramp advances monotonically across the whole scale", () => {
  // Guards against a stop reordering silently producing a non-draining look.
  let prevPos = -1;
  for (let p = 0; p <= 100; p++) {
    const { from, t } = rampPosition(p, STOPS.midAt);
    const pos = (from === "low" ? 0 : 1) + t;
    assert.ok(pos >= prevPos, `regressed at ${p}%`);
    prevPos = pos;
    assert.match(rampColor(p, STOPS), /^color-mix\(in oklab, #[0-9a-f]{6} \d+%, #[0-9a-f]{6}\)$/);
  }
});

test("countdown formatting", () => {
  assert.equal(formatCountdown(secs(NOW + 4 * 3600e3 + 58 * 60e3), NOW), "Resets in 4 hr 58 min");
  assert.equal(formatCountdown(secs(NOW + 58 * 60e3), NOW), "Resets in 58 min");
  assert.equal(formatCountdown(secs(NOW + 2 * 3600e3), NOW), "Resets in 2 hr");
  assert.equal(formatCountdown(secs(NOW + 30e3), NOW), "Resets in under a minute");
});

test("short countdown formatting, for the compact layout", () => {
  assert.equal(formatCountdownShort(secs(NOW + 4 * 3600e3 + 58 * 60e3), NOW), "4h 58m");
  assert.equal(formatCountdownShort(secs(NOW + 58 * 60e3), NOW), "58m");
  assert.equal(formatCountdownShort(secs(NOW + 2 * 3600e3), NOW), "2h");
  assert.equal(formatCountdownShort(secs(NOW + 30e3), NOW), "<1m");
  assert.equal(formatCountdownShort(secs(NOW + 3 * 86400e3 + 4 * 3600e3 + 5 * 60e3), NOW), "3d 4h");
  assert.equal(formatCountdownShort(secs(NOW + 2 * 86400e3 + 30 * 60e3), NOW), "2d");
  assert.equal(formatCountdownShort(secs(NOW - 1), NOW), null);
  assert.equal(formatCountdownShort(undefined, NOW), null);
});

test("long and short countdowns agree on every unit boundary", () => {
  for (const mins of [0, 1, 59, 60, 61, 119, 120, 1439, 1440, 1441, 1500, 2880, 10079]) {
    const at = secs(NOW + mins * 60e3 + 30e3);
    const long = formatCountdown(at, NOW).replace("Resets in ", "");
    const short = formatCountdownShort(at, NOW);
    const expand = short
      .replace("<1m", "under a minute")
      .replace(/(\d+)d/, (_, d) => `${d} day${d === "1" ? "" : "s"}`)
      .replace(/(\d+)h/, "$1 hr")
      .replace(/(\d+)m$/, "$1 min");
    assert.equal(expand, long, `${mins} min`);
  }
});

test("short ages read in the largest whole unit", () => {
  assert.equal(formatAgeShort(30e3), "now");
  assert.equal(formatAgeShort(59 * 60e3), "59m");
  assert.equal(formatAgeShort(3 * 3600e3 + 59 * 60e3), "3h");
  assert.equal(formatAgeShort(25 * 3600e3), "1d");
});

test("countdown returns null once the window has passed", () => {
  assert.equal(formatCountdown(secs(NOW - 1), NOW), null);
  assert.equal(formatCountdown(secs(NOW), NOW), null);
  assert.equal(formatCountdown(undefined, NOW), null);
});

const live = (pct, resetsInMs = 2 * 3600e3, writtenAgoMs = 0) => ({
  written_at: secs(NOW - writtenAgoMs),
  windows: { five_hour: { used_percentage: pct, resets_at: secs(NOW + resetsInMs) } },
});

test("live reading renders percentage and countdown", () => {
  const r = evaluate(live(73.2), "five_hour", NOW);
  assert.equal(r.state, "live");
  assert.equal(r.label, "Current session");
  assert.equal(r.pct, 73.2);
  assert.equal(r.sub, "Resets in 2 hr");
});

test("0% is a real reading, not a missing one", () => {
  const r = evaluate(live(0), "five_hour", NOW);
  assert.equal(r.state, "live");
  assert.equal(r.pct, 0);
  assert.equal(formatPct(r.pct), "0% used");
});

test("an old reading says how old it is instead of dimming", () => {
  const fresh = evaluate(live(50, 2 * 3600e3, SHOW_AGE_AFTER_MS - 1000), "five_hour", NOW);
  assert.equal(fresh.sub, "Resets in 2 hr");
  const old = evaluate(live(50, 2 * 3600e3, SHOW_AGE_AFTER_MS + 1000), "five_hour", NOW);
  assert.equal(old.state, "live");
  assert.equal(old.pct, 50);
  assert.equal(old.sub, "Resets in 2 hr \u00b7 updated 15 min ago");
});

test("a window whose reset has passed reads as an empty window", () => {
  const r = evaluate(live(73, -1000), "five_hour", NOW);
  assert.equal(r.state, "reset");
  assert.equal(r.pct, 0);
  assert.equal(r.sub, "Reset just now");
  assert.equal(formatPct(r.pct), "0% used");
  assert.equal(evaluate(live(73, -2 * 3600e3), "five_hour", NOW).sub, "Reset 2 hr ago");
});

test("every reading carries a short form that keeps its warnings", () => {
  const fresh = evaluate(live(73.2), "five_hour", NOW);
  assert.equal(fresh.short, "2h");
  assert.equal(formatPctShort(fresh.pct), "73%");
  const old = evaluate(live(50, 2 * 3600e3, SHOW_AGE_AFTER_MS + 1000), "five_hour", NOW);
  assert.equal(old.short, "2h · 15m old");
  const unknown = evaluate({ windows: { five_hour: { used_percentage: 5, resets_at: secs(NOW + 3600e3) } } }, "five_hour", NOW);
  assert.equal(unknown.short, "1h · age unknown");
  assert.equal(evaluate(live(73, -1000), "five_hour", NOW).short, "just reset");
  assert.equal(evaluate(live(73, -2 * 3600e3), "five_hour", NOW).short, "reset 2h ago");
  assert.equal(formatPctShort(null), "--");
  assert.equal(formatPctShort(118.7), "118%");
});

test("ages read in the largest whole unit", () => {
  assert.equal(formatAge(30e3), "just now");
  assert.equal(formatAge(59 * 60e3), "59 min ago");
  assert.equal(formatAge(3 * 3600e3 + 59 * 60e3), "3 hr ago");
  assert.equal(formatAge(25 * 3600e3), "1 day ago");
  assert.equal(formatAge(3 * 86400e3), "3 days ago");
});

test("missing, empty and malformed payloads all degrade to waiting", () => {
  for (const bad of [null, undefined, "nope", 42, {}, { windows: {} }, { windows: { five_hour: {} } }]) {
    const r = evaluate(bad, "five_hour", NOW);
    assert.equal(r.state, "waiting", `payload: ${JSON.stringify(bad)}`);
    assert.equal(r.pct, null);
  }
});

test("a reading with no usable time says so rather than passing as fresh", () => {
  const r = evaluate({ windows: { five_hour: { used_percentage: 50, resets_at: secs(NOW + 2 * 3600e3) } } }, "five_hour", NOW);
  assert.equal(r.pct, 50);
  assert.equal(r.sub, "Resets in 2 hr \u00b7 age unknown");
});

test("asking for a window the file does not carry is waiting, not a crash", () => {
  assert.equal(evaluate(live(50), "seven_day", NOW).state, "waiting");
});

// ── multi-account rows ──────────────────────────────────────────────────────
const acct = (id, label, windows, writtenAgoMs = 0) => ({
  account: id, label, written_at: secs(NOW - writtenAgoMs), observed_at: secs(NOW - writtenAgoMs), windows,
});
const win = (pct, resetsInMs = 2 * 3600e3) => ({
  used_percentage: pct, resets_at: secs(NOW + resetsInMs),
});

test("a single account reads like the desktop app", () => {
  const rows = toRows({ a: acct("a", "Personal", { five_hour: win(30), seven_day: win(10) }) }, NOW);
  assert.deepEqual(rows.map((r) => r.label), ["Current session", "This week"]);
});

test("two accounts are each labelled so their numbers cannot be confused", () => {
  const rows = toRows({
    t: acct("t", "RIT-CS-DQL", { five_hour: win(80) }),
    p: acct("p", "Personal", { five_hour: win(20), seven_day: win(5) }),
  }, NOW);
  assert.deepEqual(rows.map((r) => r.label), [
    "Personal · session", "Personal · week", "RIT-CS-DQL · session",
  ]);
  assert.deepEqual(rows.map((r) => r.pct), [20, 5, 80]);
});

test("an account is named by its newest reading, whichever comes first", () => {
  const older = acct("t", "Old Org", { five_hour: win(10) }, 3600e3);
  const newer = acct("t", "New Org", { five_hour: win(20) });
  for (const list of [[older, newer], [newer, older]]) {
    const rows = toRows([...list, acct("p", "Personal", { five_hour: win(5) }, 7200e3)], NOW);
    assert.equal(rows[0].label, "New Org · session");
  }
});

test("the account in use now sits above the one signed out of", () => {
  const rows = toRows({
    p: acct("p", "Personal", { five_hour: win(100), seven_day: win(66) }, 3 * 3600e3),
    t: acct("t", "RIT-CS-DQL", { five_hour: win(20) }),
  }, NOW);
  assert.deepEqual(rows.map((r) => r.label), [
    "RIT-CS-DQL \u00b7 session", "Personal \u00b7 session", "Personal \u00b7 week",
  ]);
});

test("row order is stable regardless of object key order", () => {
  const a = { t: acct("t", "RIT-CS-DQL", { five_hour: win(80) }), p: acct("p", "Personal", { five_hour: win(20) }) };
  const b = { p: a.p, t: a.t };
  assert.deepEqual(toRows(a, NOW).map((r) => r.key), toRows(b, NOW).map((r) => r.key));
});

test("windows always appear in a fixed order", () => {
  const rows = toRows({ a: acct("a", "P", { spend_limit: win(3), seven_day: win(2), five_hour: win(1) }) }, NOW);
  assert.deepEqual(rows.map((r) => r.pct), [1, 2, 3]);
});

test("a long-unused account is dropped rather than left dim forever", () => {
  const rows = toRows({
    live: acct("live", "Personal", { five_hour: win(20) }),
    gone: acct("gone", "Old", { five_hour: win(90) }, DROP_AFTER_MS + 1000),
  }, NOW);
  assert.deepEqual(rows.map((r) => r.label), ["Current session"]);
});

test("an expired window still shows while the account is active", () => {
  const rows = toRows({ a: acct("a", "P", { five_hour: win(73, -1000) }) }, NOW);
  assert.equal(rows.length, 1);
  assert.equal(rows[0].sub, "Reset just now");
  assert.equal(rows[0].pct, 0);
});

test("junk in the file produces no rows instead of throwing", () => {
  for (const bad of [null, undefined, {}, { a: null }, { a: "x" }, { a: { windows: "no" } }]) {
    assert.deepEqual(toRows(bad, NOW), []);
  }
});

test("multi-day countdowns read in days, not tens of hours", () => {
  assert.equal(formatCountdown(secs(NOW + 83 * 3600e3 + 19 * 60e3), NOW), "Resets in 3 days 11 hr");
  assert.equal(formatCountdown(secs(NOW + 25 * 3600e3), NOW), "Resets in 1 day 1 hr");
  assert.equal(formatCountdown(secs(NOW + 48 * 3600e3), NOW), "Resets in 2 days");
  // The 24-hour boundary must not regress the hour formatting below it.
  assert.equal(formatCountdown(secs(NOW + 23 * 3600e3 + 59 * 60e3), NOW), "Resets in 23 hr 59 min");
});

test("a switched-away account stays while its window is still burning", () => {
  const rows = toRows({
    now: acct("now", "Personal", { five_hour: win(10) }),
    was: acct("was", "RIT-CS-DQL", { five_hour: win(70) }, 40 * 60e3), // old reading, window live
  }, NOW);
  assert.deepEqual(rows.map((r) => r.label), ["Personal · session", "RIT-CS-DQL · session"]);
  assert.equal(rows[1].sub, "Resets in 2 hr \u00b7 updated 40 min ago");
});

test("a switched-away account stays once its window resets", () => {
  // An emptied window is the reason to switch back, so it is the last thing
  // to hide.
  const rows = toRows({
    now: acct("now", "Personal", { five_hour: win(10) }),
    was: acct("was", "RIT-CS-DQL", { five_hour: win(70, -60e3) }, 40 * 60e3),
  }, NOW);
  assert.deepEqual(rows.map((r) => [r.label, r.pct, r.sub]), [
    ["Personal · session", 10, "Resets in 2 hr"],
    ["RIT-CS-DQL · session", 0, "Reset 1 min ago"],
  ]);
});

test("an account unused for days keeps its rows", () => {
  const rows = toRows({
    now: acct("now", "Personal", { five_hour: win(10) }),
    was: acct("was", "RIT-CS-DQL", { five_hour: win(70, -2 * 86400e3) }, 3 * 86400e3),
  }, NOW);
  assert.deepEqual(rows.map((r) => r.label), ["Personal · session", "RIT-CS-DQL · session"]);
});

// ── reconciling several sessions of one account ─────────────────────────────
const sess = (id, pct, resetsInMs = 2 * 3600e3, writtenAgoMs = 0, label = "Personal") => ({
  account: "acct", label, session: id,
  written_at: secs(NOW - writtenAgoMs), observed_at: secs(NOW - writtenAgoMs),
  windows: { five_hour: { used_percentage: pct, resets_at: secs(NOW + resetsInMs) } },
});

test("idle sessions holding stale numbers do not drag the reading down", () => {
  // Three terminals on one login publishing 62/3/35 and the bar flipping
  // between them. The hook publishes only new readings, so the terminal heard
  // from last is current.
  const rows = toRows([sess("a", 62, 2 * 3600e3, 10e3), sess("b", 3, 2 * 3600e3, 3 * 3600e3), sess("c", 35, 2 * 3600e3, 3600e3)], NOW);
  assert.equal(rows.length, 1);
  assert.equal(rows[0].pct, 62);
});

test("order of sessions does not change the reading", () => {
  const a = toRows([sess("a", 62), sess("b", 3), sess("c", 35)], NOW)[0].pct;
  const b = toRows([sess("c", 35), sess("a", 62), sess("b", 3)], NOW)[0].pct;
  assert.equal(a, b);
});

test("a newer window wins even though its number is lower", () => {
  // After a reset the fresh session reports ~0 against a later resets_at; the
  // stale session still reports the old window's 95.
  const rows = toRows([
    sess("stale", 95, -60e3, 30 * 60e3),
    sess("fresh", 2, 5 * 3600e3),
  ], NOW);
  assert.equal(rows.length, 1);
  assert.equal(rows[0].pct, 2);
});

test("a reset inside a window is believed, not overruled by older readings", () => {
  // Seen twice in a fortnight: the weekly fell from 94 to 29, and from 100 to 1
  // after a plan upgrade, with resets_at unchanged. Idle sessions kept the old
  // number, and taking the highest showed it for days.
  const rows = toRows([
    sess("before", 94, 30 * 3600e3, 3 * 86400e3),
    sess("after", 29, 30 * 3600e3, 60e3),
  ], NOW);
  assert.equal(rows[0].pct, 29);
});

test("sessions timestamping one window seconds apart are not treated as two", () => {
  const rows = toRows([
    sess("a", 62, 2 * 3600e3),
    sess("b", 20, 2 * 3600e3 + 45e3), // 45s later, same window
  ], NOW);
  assert.equal(rows[0].pct, 62);
});

test("a genuinely later window is still preferred over a near miss", () => {
  const rows = toRows([
    sess("old", 90, 2 * 3600e3),
    sess("new", 5, 2 * 3600e3 + 120e3), // beyond the match tolerance
  ], NOW);
  assert.equal(rows[0].pct, 5);
});

test("reconciliation is per account, never across them", () => {
  const rows = toRows([
    { ...sess("x", 90), account: "team", label: "RIT-CS-DQL" },
    { ...sess("y", 10), account: "pers", label: "Personal" },
  ], NOW);
  assert.deepEqual(rows.map((r) => [r.label, r.pct]), [
    ["Personal · session", 10],
    ["RIT-CS-DQL · session", 90],
  ]);
});

test("an account whose freshest session is recent counts as live", () => {
  const rows = toRows([
    sess("old", 40, 2 * 3600e3, 40 * 60e3),
    sess("new", 61, 2 * 3600e3, 10e3),
  ], NOW);
  assert.equal(rows[0].state, "live");
  assert.equal(rows[0].pct, 61);
});

test("a reset window the account no longer reports is left out", () => {
  // A team seat reports no weekly window. One misfiled under it before the
  // hook stopped republishing re-renders must not linger as an empty row.
  const rows = toRows([
    { account: "t", label: "RIT-CS-DQL", session: "misfiled", written_at: secs(NOW - 5 * 86400e3),
      windows: { seven_day: win(92, -5 * 86400e3) } },
    { account: "t", label: "RIT-CS-DQL", session: "real", written_at: secs(NOW - 6 * 3600e3),
      windows: { five_hour: win(100, -3600e3) } },
    { account: "p", label: "Personal", session: "now", written_at: secs(NOW),
      windows: { five_hour: win(10), seven_day: win(31, 30 * 3600e3) } },
  ], NOW);
  assert.deepEqual(rows.map((r) => r.label), [
    "Personal \u00b7 session", "Personal \u00b7 week", "RIT-CS-DQL \u00b7 session",
  ]);
});

test("a live window stays even when the latest reading omits it", () => {
  const rows = toRows([
    { ...sess("older", 40), windows: { five_hour: win(40), seven_day: win(20, 86400e3) }, written_at: secs(NOW - 600e3) },
    { ...sess("newer", 45), windows: { five_hour: win(45) } },
  ], NOW);
  assert.deepEqual(rows.map((r) => r.pct), [45, 20]);
});

// ── an old hook still installed ─────────────────────────────────────────────
// Before `observed_at`, the hook restamped every session on every re-render,
// so `written_at` says when a terminal last redrew, not when its reading came.
const legacy = (id, pct, writtenAgoMs, resetsInMs = 2 * 3600e3) => {
  const { observed_at, ...s } = sess(id, pct, resetsInMs, writtenAgoMs);
  return s;
};
const observed = (id, pct, agoMs, resetsInMs = 2 * 3600e3) => sess(id, pct, resetsInMs, agoMs);

test("files from an old hook keep the highest reading rather than flapping", () => {
  // An old hook with refreshInterval restamps idle sessions every 30s, so the
  // newest stamp is whichever terminal redrew last.
  for (const order of [["a", "b", "c"], ["b", "c", "a"], ["c", "a", "b"]]) {
    const pcts = { a: 62, b: 3, c: 35 };
    const rows = toRows(order.map((id, i) => legacy(id, pcts[id], i * 1000)), NOW);
    assert.equal(rows[0].pct, 62, `newest stamp on ${order[0]}`);
  }
});

test("observed readings take the newest, not the highest", () => {
  const rows = toRows([
    observed("before", 94, 3 * 86400e3, 30 * 3600e3),
    observed("after", 29, 60e3, 30 * 3600e3),
  ], NOW);
  assert.equal(rows[0].pct, 29);
});

test("an old hook still writing beside the new one makes the times untrusted", () => {
  // A new reading from weeks ago, and an old hook restamping a live session
  // now: the newer file wins its windows rather than being thrown away.
  const rows = toRows([
    { ...observed("old", 90, 20 * 86400e3, -13 * 86400e3), windows: { seven_day: win(90, -13 * 86400e3) } },
    { ...legacy("live", 40, 0), windows: { five_hour: win(40), seven_day: win(30, 30 * 3600e3) } },
  ], NOW);
  assert.deepEqual(rows.map((r) => [r.label, r.pct]), [["Current session", 40], ["This week", 30]]);
});

test("old files the new hook has since overtaken are ignored", () => {
  const rows = toRows([
    legacy("frozen", 100, 3600e3, 30 * 3600e3),
    observed("fresh", 29, 60e3, 30 * 3600e3),
  ], NOW);
  assert.equal(rows[0].pct, 29);
});

test("a session with no usable time reads as age unknown, not decades old", () => {
  const { written_at, ...undated } = legacy("undated", 50, 0);
  const rows = toRows([legacy("dated", 10, 0), undated], NOW);
  assert.equal(rows[0].pct, 50);
  assert.equal(rows[0].sub, "Resets in 2 hr \u00b7 age unknown");
});


test("the ring's drawn arc, caps included, is the percentage", () => {
  const cap = 5;
  assert.equal(ringDash(97, cap) + cap, 97, "97% leaves a gap, not a closed ring");
  assert.equal(ringDash(50, cap) + cap, 50);
  assert.equal(ringDash(100, cap), 100, "a full window closes the ring");
  assert.equal(ringDash(118, cap), 100, "over the limit is still one full ring");
  assert.equal(ringDash(0, cap), 0);
  assert.equal(ringDash(null, cap), 0);
  assert.ok(ringDash(1, cap) > 0 && ringDash(1, cap) < 0.1, "1% is a dot, the caps alone");
});

// ── what an entry shows, on the desktop gauge and the phone wall alike ─────

test("an entry's text is the compact layout's in compact, the full layout's otherwise", () => {
  const row = { ...evaluate(live(57.9, 8 * 60e3), "five_hour", NOW), label: "Personal \u00b7 session" };
  assert.deepEqual(entryText(row, true), {
    label: "Personal \u00b7 session",
    pct: "57%",
    sub: "8m",
    spoken: "Personal \u00b7 session: 57% used. Resets in 8 min",
  });
  const full = entryText(row, false);
  assert.equal(full.pct, "57% used");
  assert.equal(full.sub, "Resets in 8 min");
  assert.equal(full.spoken, entryText(row, true).spoken, "one spoken form for both layouts");
});

test("a reset entry says when it reset, in both forms", () => {
  const row = evaluate(live(73, -7 * 3600e3), "five_hour", NOW);
  assert.deepEqual(entryText(row, true), { label: "Current session", pct: "0%", sub: "reset 7h ago", spoken: "Current session: 0% used. Reset 7 hr ago" });
});

test("the ring's style draws the percentage from 12 o'clock and hides an empty one", () => {
  const cap = ringCap(3, 9.5);
  assert.ok(Math.abs(cap - (3 / (2 * Math.PI * 9.5)) * 100) < 1e-12);
  assert.deepEqual(ringStyle(57, cap), { dasharray: `${ringDash(57, cap)} 100`, dashoffset: `${-cap / 2}`, visible: true });
  assert.equal(ringStyle(0, cap).visible, false, "0% draws no dot");
  assert.equal(ringStyle(null, cap).visible, false);
  assert.equal(ringStyle(0.4, cap).visible, true, "under 1% is still a dot");
  assert.equal(ringStyle(140, cap).dasharray, "100 100", "over the limit closes the ring");
});

test("waiting is one phrase, the gauge's and the phone's", () => {
  assert.equal(WAITING, "waiting for Claude Code");
  assert.equal(evaluate(null, "five_hour", NOW).sub, WAITING);
});

test("the phone's rows are the gauge's rows of the snapshot's readings", () => {
  const usage = [
    acct("a2", "Team", { five_hour: win(0, -7 * 3600e3) }, 3600e3),
    acct("a1", "Personal", { five_hour: win(57, 8 * 60e3), seven_day: win(27, (6 * 24 + 6) * 3600e3) }),
  ];
  assert.deepEqual(usageRows({ sessions: [], usage }, NOW), toRows(usage, NOW));
  assert.deepEqual(usageRows({ sessions: [], usage }, NOW).map((r) => entryText(r, true)).map((t) => `${t.pct} ${t.sub} ${t.label}`), [
    "57% 8m Personal \u00b7 session",
    "27% 6d 6h Personal \u00b7 week",
    "0% reset 7h ago Team \u00b7 session",
  ]);
  assert.deepEqual(usageRows({ sessions: [], usage: [] }, NOW), [], "a source with no readings: waiting");
});

test("a snapshot without readings (an older server, or none to read) has no gauges at all", () => {
  for (const snap of [{ sessions: [] }, { sessions: [], usage: null }, { sessions: [], usage: {} }, { sessions: [], usage: "x" }, null, undefined]) {
    assert.equal(usageRows(snap, NOW), null, JSON.stringify(snap));
  }
});

test("only JSON numbers are readings, as the phone server sends them", () => {
  const strings = { account: "a", label: "P", written_at: String(secs(NOW)), observed_at: String(secs(NOW)), windows: { five_hour: { used_percentage: "57", resets_at: String(secs(NOW + 3600e3)) } } };
  assert.deepEqual(toRows([strings], NOW), [], "numeric strings draw nothing");
  assert.equal(evaluate({ windows: { five_hour: { used_percentage: "57", resets_at: secs(NOW + 3600e3) } } }, "five_hour", NOW).state, "waiting");
  const stringStamp = { ...acct("a", "P", { five_hour: win(5) }), observed_at: String(secs(NOW)) };
  const rows = toRows([stringStamp, acct("a", "P", { five_hour: win(9) }, 3600e3)], NOW);
  assert.equal(rows[0].pct, 9, "a string observed_at is not trusted as an observation");
});

test("the phone server sends exactly the windows the gauge draws", async () => {
  const { readFileSync } = await import("node:fs");
  const rs = readFileSync(new URL("../src-tauri/fleet/src/usage.rs", import.meta.url), "utf8");
  const list = rs.match(/pub const WINDOWS: \[&str; \d+\] = \[([^\]]*)\];/)[1];
  assert.deepEqual([...list.matchAll(/"(\w+)"/g)].map((m) => m[1]), WINDOW_ORDER);
});

test("the gauge mirrors the fleet's room threshold", async () => {
  const { readFileSync } = await import("node:fs");
  const lib = readFileSync(new URL("../fleet/lib.sh", import.meta.url), "utf8");
  assert.equal(Number(lib.match(/^FLEET_ROOM_PCT=\$\{FLEET_ROOM_PCT:-([0-9]+)\}/m)[1]), FLEET_ROOM_PCT);
});

test("harnessOf classifies harness from account prefix or engine", () => {
  assert.equal(harnessOf({ account: "agy-primary" }), "agy");
  assert.equal(harnessOf({ engine: "agy" }), "agy");
  assert.equal(harnessOf({ account: "copilot-work" }), "copilot");
  assert.equal(harnessOf({ engine: "copilot" }), "copilot");
  assert.equal(harnessOf({ account: "api-anthropic" }), "api");
  assert.equal(harnessOf({ account: "6f5fe38b" }), "claude");
  assert.equal(harnessOf({ harness: "custom" }), "custom");
});

test("legacy AGY Gemini windows stay in the AGY Gemini lane", () => {
  assert.equal(routeLane({ harness: "agy", window: "gemini" }), "agy_gemini");
});

test("multi-harness toRows tags rows with harness and route recommendation", () => {
  const claudeAcct = {
    account: "6f5fe38b",
    label: "Personal",
    written_at: secs(NOW),
    observed_at: secs(NOW),
    windows: {
      five_hour: { used_percentage: 100, resets_at: secs(NOW + 3600e3) },
      seven_day: { used_percentage: 45, resets_at: secs(NOW + 86400e3) },
    },
  };
  const agyAcct = {
    account: "agy-account",
    label: "Antigravity",
    written_at: secs(NOW),
    observed_at: secs(NOW),
    windows: {
      five_hour: { used_percentage: 20, resets_at: secs(NOW + 7200e3) },
      seven_day: { used_percentage: 30, resets_at: secs(NOW + 7200e3) },
      claude_gpt: { used_percentage: 60, resets_at: secs(NOW + 7200e3) },
    },
  };

  const rows = toRows([claudeAcct, agyAcct], NOW);
  assert.equal(rows.length, 5);

  // Claude rows
  const claude5h = rows.find((r) => r.key === "6f5fe38b:five_hour");
  assert.equal(claude5h.harness, "claude");
  assert.equal(claude5h.isCapped, true);
  assert.equal(claude5h.isBestRoute, false);

  // AGY rows
  const agyGemini = rows.find((r) => r.key === "agy-account:five_hour");
  assert.equal(agyGemini.harness, "agy");
  assert.equal(agyGemini.isCapped, false);
  assert.equal(rows.find((r) => r.key === "agy-account:seven_day").isBestRoute, true, "AGY is uncapped and recommended route when Claude is capped");

  const agyClaudeGpt = rows.find((r) => r.key === "agy-account:claude_gpt");
  assert.equal(agyClaudeGpt.note, undefined, "no date typed into the code (#421): the reading says whether the window lives");
  assert.equal(agyClaudeGpt.isBestRoute, false, "only the selected row gets the badge");
  assert.equal(rows.filter((r) => r.isBestRoute).length, 1);

  // Groups
  const groups = harnessGroups(rows);
  assert.equal(groups.length, 2);
  assert.equal(groups[0].harness, "claude");
  assert.equal(groups[0].isCapped, false); // seven_day is 45% so not all capped, but Claude's bottleneck is 100%
  assert.equal(groups[1].harness, "agy");
  assert.equal(groups[1].isBestRoute, true);
});

test("routing is free-first, judges model groups independently, and marks one row", () => {
  assert.deepEqual(ROUTE_ORDER, ["agy_gemini", "agy_claude_gpt", "copilot", "api_credit", "claude_subscription"]);
  assert.equal(routeLane({ harness: "agy", window: "five_hour" }), "agy_gemini");
  assert.equal(routeLane({ harness: "agy", window: "seven_day" }), "agy_gemini");
  assert.equal(routeLane({ harness: "agy", window: "claude_gpt" }), "agy_claude_gpt");
  assert.equal(routeLane({ harness: "copilot", window: "ai_credits" }), "copilot");
  assert.equal(routeLane({ harness: "api", window: "ai_credits" }), "api_credit");
  assert.equal(routeLane({ harness: "claude", window: "five_hour" }), "claude_subscription");

  const account = (id, harness, window, pct) => ({
    account: id,
    harness,
    label: id,
    written_at: secs(NOW),
    observed_at: secs(NOW),
    windows: { [window]: { used_percentage: pct, resets_at: secs(NOW + 3600e3) } },
  });
  const rows = toRows([
    {
      ...account("agy", "agy", "five_hour", 0),
      windows: {
        five_hour: { used_percentage: 0, resets_at: secs(NOW + 3600e3) },
        seven_day: { used_percentage: 10, resets_at: secs(NOW + 3600e3) },
      },
    },
    account("agy", "agy", "claude_gpt", 100),
    account("copilot", "copilot", "ai_credits", 1),
    account("api", "api", "ai_credits", 2),
    account("claude", "claude", "five_hour", 3),
  ], NOW);
  assert.deepEqual(rows.filter((r) => r.isBestRoute).map((r) => r.key), ["agy:seven_day"]);

  const noGemini = toRows([
    {
      ...account("agy", "agy", "five_hour", 100),
      windows: {
        five_hour: { used_percentage: 100, resets_at: secs(NOW + 3600e3) },
        seven_day: { used_percentage: 10, resets_at: secs(NOW + 3600e3) },
      },
    },
    account("copilot", "copilot", "ai_credits", 1),
    account("api", "api", "ai_credits", 2),
    account("claude", "claude", "five_hour", 3),
  ], NOW);
  assert.deepEqual(noGemini.filter((r) => r.isBestRoute).map((r) => r.key), ["copilot:ai_credits"]);
});

test("#849: a stale Copilot reading is never the route; a fresh one is", () => {
  const copilot = (readSecsAgo) => ({
    account: "copilot-primary", harness: "copilot", label: "GitHub Copilot",
    written_at: secs(NOW) - readSecsAgo, observed_at: secs(NOW) - readSecsAgo,
    windows: { ai_credits: { used_percentage: 19.15, resets_at: secs(NOW + 12 * 86400e3) } },
  });
  const claude = {
    account: "claude", harness: "claude", label: "claude", written_at: secs(NOW), observed_at: secs(NOW),
    windows: { five_hour: { used_percentage: 3, resets_at: secs(NOW + 3600e3) } },
  };
  const route = (rows) => rows.filter((r) => r.isBestRoute).map((r) => r.key);
  // The 12-20 strip: a 12-02 reading, 18 days old, still read 19% and led the route.
  assert.deepEqual(route(toRows([copilot(18 * 86400), claude], NOW)), ["claude:five_hour"]);
  assert.deepEqual(route(toRows([copilot(STALE_AFTER_MS / 1000 + 60), claude], NOW)), ["claude:five_hour"]);
  assert.deepEqual(route(toRows([copilot(STALE_AFTER_MS / 1000 - 60), claude], NOW)), ["copilot-primary:ai_credits"]);
  // Only polled engines: a Claude reading as old still routes.
  const oldClaude = { ...claude, written_at: secs(NOW) - 86400, observed_at: secs(NOW) - 86400 };
  assert.deepEqual(route(toRows([oldClaude], NOW)), ["claude:five_hour"]);
});

test("routing rejects a spent coupled window and follows real AGY windows", () => {
  const account = (id, harness, windows) => ({
    account: id, harness, label: id, written_at: secs(NOW), observed_at: secs(NOW), windows,
  });
  const rows = toRows([
    account("agy", "agy", {
      five_hour: win(0),
      seven_day: win(100),
      claude_gpt: win(10),
    }),
    account("claude", "claude", {
      five_hour: win(20),
      seven_day: win(30),
    }),
  ], NOW);
  assert.deepEqual(rows.filter((r) => r.isBestRoute).map((r) => r.key), ["agy:claude_gpt"]);
});

test("routing ranks a group by its tightest window", () => {
  const account = (id, five, seven) => ({
    account: id, harness: "claude", label: id, written_at: secs(NOW), observed_at: secs(NOW),
    windows: { five_hour: win(five), seven_day: win(seven) },
  });
  const rows = toRows([account("tight-week", 0, 94), account("balanced", 10, 10)], NOW);
  assert.deepEqual(rows.filter((r) => r.isBestRoute).map((r) => r.key), ["balanced:five_hour"]);
});

test("fleet thresholds floor remaining room at the five-hour and weekly boundaries", () => {
  const account = (id, windows) => ({
    account: id, harness: "claude", label: id, written_at: secs(NOW), observed_at: secs(NOW), windows,
  });
  for (const [id, windows] of [
    ["session-89.5", { five_hour: win(89.5), seven_day: win(10) }],
    ["session-90", { five_hour: win(90), seven_day: win(10) }],
    ["week-94.5", { five_hour: win(10), seven_day: win(94.5) }],
    ["week-95", { five_hour: win(10), seven_day: win(95) }],
  ]) {
    assert.deepEqual(toRows([account(id, windows)], NOW).filter((r) => r.isBestRoute), [], `${id} is spent`);
  }
  const rows = toRows([account("room", { five_hour: win(10), seven_day: win(10) })], NOW);
  assert.deepEqual(rows.filter((r) => r.isBestRoute).map((r) => r.key), ["room:five_hour"]);
});

test("desktop and phone classify a harness-less Copilot reading alike", () => {
  const reading = { ...acct("copilot-primary", "Copilot", { ai_credits: win(10) }) };
  delete reading.harness;
  const desktop = toRows([reading], NOW);
  const phone = usageRows({ usage: [{ ...reading, account: "a1", harness: "copilot" }] }, NOW);
  assert.equal(desktop[0].harness, phone[0].harness);
  assert.equal(desktop[0].isBestRoute, phone[0].isBestRoute);
});

test("a reading marked hidden marks its account's rows and changes no other word of them (#555)", () => {
  const S = 1_800_000_000;
  const r = (account, pct, extra = {}) => ({ account, label: account, written_at: S - 5, observed_at: S - 5, windows: { five_hour: { used_percentage: pct, resets_at: S + 900 }, seven_day: { used_percentage: pct, resets_at: S + 90_000 } }, ...extra });
  const plain = toRows([r("a", 10, { harness: "agy" }), r("b", 40)], S * 1000);
  const marked = toRows([r("a", 10, { harness: "agy", hidden: true }), r("b", 40)], S * 1000);
  assert.deepEqual([...new Set(marked.filter((x) => x.hidden).map((x) => x.account))], ["a"]);
  assert.deepEqual(marked.map(({ hidden, ...x }) => x), plain.map(({ hidden, ...x }) => x), "the route and every number stand");
  assert.ok(marked.some((x) => x.account === "a" && x.isBestRoute), "the hidden account still holds the route");
});

// ── accounts that are out (#1274) ───────────────────────────────────────────
const restSec = NOW / 1000;
const restReading = (account, windows, extra = {}) => ({
  account, label: account, written_at: restSec - 60, observed_at: restSec - 60,
  windows: Object.fromEntries(Object.entries(windows).map(([k, [pct, inSec]]) => [k, { used_percentage: pct, resets_at: restSec + inSec }])), ...extra,
});
/** `payload`'s accounts by id at `now`, split as the meter splits them: "a b | c" with "*" on one at full strength. */
const restSplit = (payload, now = NOW, order = [...new Set(payload.map((r) => r.account))]) => {
  const rows = toRows(payload, now);
  const { open, resting } = restingLast(order, (id) => rows.filter((r) => r.account === id));
  return [open.join(" "), resting.map((r) => `${r.item}${r.next ? "*" : ""}`).join(" ")].join(" | ");
};
const DAY = 86_400;

test("an account is out only when every lane it has holds a spent window (#1274)", () => {
  const back = (payload, now = NOW) => backOf(toRows([payload], now))?.window ?? null;
  const agy = { harness: "agy" };
  for (const [what, payload, want] of [
    ["room in both", restReading("me", { five_hour: [99.9, 60], seven_day: [99, DAY] }), null],
    ["a spent session", restReading("me", { five_hour: [100, 60], seven_day: [10, DAY] }), "five_hour"],
    ["a spent week", restReading("me", { five_hour: [5, 60], seven_day: [100, DAY] }), "seven_day"],
    ["both spent: the later one keeps the lane shut", restReading("me", { five_hour: [100, 60], seven_day: [100, DAY] }), "seven_day"],
    ["a spend limit past 100", restReading("me", { five_hour: [5, 60], spend_limit: [130, DAY] }), "spend_limit"],
    ["one lane of two spent", restReading("agy", { five_hour: [5, 60], seven_day: [100, DAY], claude_gpt: [99, 60] }, agy), null],
    ["two lanes of two spent: the first back", restReading("agy", { seven_day: [100, DAY], claude_gpt: [100, 60] }, agy), "claude_gpt"],
    ["a stale reading with room", restReading("copilot", { ai_credits: [40, DAY] }, { harness: "copilot", written_at: restSec - 9 * 3600, observed_at: restSec - 9 * 3600 }), null],
    ["a reading of no known age", restReading("me", { five_hour: [40, 60] }, { observed_at: null }), null],
  ]) assert.equal(back(payload), want, what);
  assert.equal(backOf([]), null, "no reading is not out");
});

test("accounts that are out rest last, soonest back first; the others keep their order (#1274)", () => {
  const room = (id) => restReading(id, { five_hour: [10, 3600] });
  const out = (id, inSec) => restReading(id, { seven_day: [100, inSec] });
  assert.equal(restSplit([room("a"), room("b")]), "a b | ", "none out");
  assert.equal(restSplit([room("a"), out("b", 60), room("c")]), "a c | b", "one out");
  assert.equal(restSplit([out("a", 9000), room("b"), out("c", 60), out("d", 5000)]), "b | c d a", "never marked while one has room");
  assert.equal(restSplit([out("a", 9000), out("b", 60)]), " | b* a", "all out: the first back at full strength");
  assert.equal(restSplit([out("a", 9000)], NOW, ["copilot:placeholder", "a"]), "copilot:placeholder | a*", "an engine with no reading has no room we know of");
  assert.deepEqual(restingLast([], () => []), { open: [], resting: [] });
});

test("two readings of one reset a second apart never trade places; a missing reset time comes last (#1274)", () => {
  const minute = Math.ceil(restSec / 60) * 60 - restSec + 3600;
  const at = (a, b) => restSplit([restReading("a", { seven_day: [100, minute + a] }), restReading("b", { seven_day: [100, minute + b] })]);
  for (const [a, b] of [[0, 0], [0, -1], [-1, 0], [1, 0]]) assert.equal(at(a, b), " | a* b*", `${a} ${b}`);
  assert.equal(at(60, 0), " | b* a");
  const row = (account, resetsAt) => ({ account, window: "seven_day", harness: "claude", isCapped: true, pct: 100, resetsAt });
  const rows = { a: row("a", Number.NaN), b: row("b", Number.NaN), c: row("c", restSec + 60) };
  assert.deepEqual(restingLast(["a", "b", "c"], (id) => [rows[id]]).resting.map((r) => [r.item, r.next]), [["c", true], ["a", false], ["b", false]]);
});

test("at its reset an account is back in its place with no new reading, two at once too (#1274)", () => {
  const all = [restReading("a", { five_hour: [100, 3600], seven_day: [20, DAY] }), restReading("b", { five_hour: [10, 7200] }), restReading("c", { five_hour: [100, 3600] }), restReading("d", { seven_day: [100, DAY] })];
  const order = ["a", "b", "c", "d"];
  assert.equal(restSplit(all, NOW + 3_599_000, order), "b | a c d");
  assert.equal(restSplit(all, NOW + 3_600_000, order), "a b c | d", "the second it resets");
  assert.equal(restSplit(all, NOW + 9 * 3_600_000, order), "a b c | d", "and when the PC slept past it");
});
