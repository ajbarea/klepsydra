// What the phone wall's one-row header and its sheets say: which counts lead,
// what the status button names, whose usage shows, what a card's title is.
// Free of the DOM so it can be unit tested; phonetop.js draws it.
import { delta, readAgo, repoRows } from "./ci.js";
import { POLLED_HARNESSES, STALE_AFTER_MS, restingLast } from "../gauge.js";
import { clockAt, rowAge } from "./chips.js";

// Most urgent first: the row keeps the counts that fit whole and leaves the rest out (wall.css).
const COUNTS = [
  ["needs", "blocked"],
  ["error", "error"],
  ["silent", "silent"],
  ["working", "working"],
  ["done", "done"],
  ["idle", "idle or ended"],
];

/**
 * The header's counts, none of them zero, and whether the fleet is `still`: nothing runs, waits or has gone
 * quiet unexplained. `silent` sessions (no word for a while, as after a crash) are in the tally's idle (model.js).
 */
export function phoneCounts(tally, silent = 0) {
  const n = { ...tally, silent, idle: (tally?.idle ?? 0) - silent };
  const counts = COUNTS.map(([key, label]) => ({ key, label, n: n[key] ?? 0 })).filter((c) => c.n > 0);
  return { counts, still: !counts.some((c) => ["needs", "error", "silent", "working"].includes(c.key)) };
}

const RANK = { red: 3, stale: 2, warn: 1 };

/**
 * The header's one status button, from the CI and Fleet views (ci.js, health.js). It names the most
 * urgent of what needs a look and counts the other; with nothing to look at it is an icon, a check only
 * while both were read whole, are well, and the `link` that brings them is up. A view with no label had
 * no reading, and one with a `gap` was read in part: neither is "well".
 */
export function statusView({ ci = null, health = null, backlog = null, news = false, link = true } = {}) {
  const read = [ci, health].filter((v) => v?.label).map((v) => (v.gap && !RANK[v.tone] ? { label: v.gap, tone: "stale" } : v));
  const look = read.filter((v) => RANK[v.tone]).sort((a, b) => RANK[b.tone] - RANK[a.tone]);
  const text = look.length ? `${look[0].label}${look.length > 1 ? ` +${look.length - 1}` : ""}` : "";
  const said = look.length > 1 ? `${text}: ${look.map((v) => v.label).join(" and ")}` : text;
  const work = !backlog?.label || backlog.tone === "ok"; // all of it read, or none to read
  const well = link && work && read.length === 2 && !look.length;
  const missing = [["CI", ci], ["fleet", health]].filter(([, v]) => !v?.label).map(([name]) => name);
  const quiet = well ? "Fleet status: CI and the fleet are well" : missing.length ? `Fleet status: no ${missing.join(" or ")} reading` : work ? "Fleet status" : "Fleet status: open work read in part";
  return {
    hidden: !read.length && !backlog?.label && !news,
    text,
    tone: look[0]?.tone ?? "",
    mark: well ? "ok" : "info",
    news: Boolean(news),
    label: `${said || quiet}${link ? "" : ", maybe out of date"}${news ? ". Something new" : ""}`,
  };
}

/**
 * The account to show on the page: the one the orchestrator runs on (`holder`), else the one read last.
 * Accounts can share a label ("Personal"), so the label counts only for a session that names no id.
 * The phone server gives a session's account and its readings one name (phone.rs name_accounts).
 * Rows come most recently read first (gauge.js toRows); a polled engine's reading is not a use of it.
 */
export function accountInUse(rows, holder = null) {
  const { id, label } = holder?.account ?? {};
  const his = id ? (r) => r.account === id : (r) => label && r.accountLabel === label && r.harness === "claude";
  const row = rows.find(his)
    || rows.find((r) => !POLLED_HARNESSES.has(r.harness))
    || rows[0];
  return row?.account ?? null;
}

/** A reading that no longer says how things stand: past STALE_AFTER_MS, of no known age, or of a window that has ended. */
export const isOld = (row, nowMs) => row.state === "reset" || !(rowAge(row, nowMs) <= STALE_AFTER_MS);

/** The gauges on the page (`now`: the account in use) and in the Usage sheet (`all`: that account, then what is current, then what is old). */
export function usageSplit(rows, holder, nowMs) {
  const account = accountInUse(rows, holder);
  const place = (r) => (r.account === account ? 0 : isOld(r, nowMs) ? 2 : 1);
  return { now: rows.filter((r) => r.account === account), all: rows.map((r, i) => [r, i]).sort(([a, i], [b, j]) => place(a) - place(b) || i - j).map(([r]) => r) };
}

/**
 * One list's rows (`some` of `all`) with the accounts that are out apart, as the meter has them (gauge.js restingLast):
 * `open` as they came, and `resting`, soonest back first. Who is out, and whether anyone has room, is asked of `all`.
 * A phone has no hover, so a resting account keeps the rows it had, the one it waits for first, and a spent one says when it
 * is back in place of its countdown. Accounts back in one minute stand by id, as these rows come by their last reading.
 */
export function restRows(some, all, nowMs) {
  const by = new Map(all.map((r) => [r.account, []]));
  for (const r of all) by.get(r.account).push(r);
  const { resting } = restingLast([...by.keys()].sort(), (id) => by.get(id));
  const out = new Set(resting.map((r) => r.item));
  const said = (r) => (r.isCapped ? `${clockAt(r.resetsAt, nowMs, { brief: true }) ?? "no reset time"}${r.aged ?? ""}` : r.short);
  return {
    open: some.filter((r) => !out.has(r.account)),
    resting: resting.flatMap(({ item, back, next }) =>
      some.filter((r) => r.account === item).sort((a, b) => (b === back) - (a === back)).map((r) => ({ ...r, next, short: said(r) }))),
  };
}

/**
 * The Open work table: repos with something open or just closed, the most first, each with its own change
 * since the day before: blank for none, "?" where only other repos have a day of samples.
 */
export function openRows(backlog, { stale = false } = {}) {
  const repos = repoRows(backlog);
  const known = !stale && repos.some((r) => r.issuesChange !== null);
  const change = (n) => (!known || n === 0 ? "" : delta(n));
  const moved = (n) => known && Boolean(n);
  const rows = repos
    .filter((r) => r.issues !== 0 || r.prs !== 0 || moved(r.issuesChange) || moved(r.prsChange))
    .map(({ repo, issues, prs, issuesChange, prsChange, behind }) => ({ repo, issues, prs, issuesChange: change(issuesChange), prsChange: change(prsChange), age: behind ? readAgo(behind) : "" }));
  return { rows, known };
}

/**
 * What a phone's card says a session is doing now. Its name is written once, for its first task; the hook
 * keeps `task`, the heading of the last brief it was given. The orchestrator is given no briefs, and the
 * name of its first request says nothing of today.
 */
export const taskNow = (session, orchestrator = false) => session?.task || (orchestrator ? "Running the fleet" : session?.name) || null;
