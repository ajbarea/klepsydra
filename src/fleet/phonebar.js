// What the phone wall's one-row header and its sheets say: which counts lead,
// what the status button names, whose usage shows, what a card's title is.
// Free of the DOM so it can be unit tested; phonetop.js draws it.
import { delta } from "./ci.js";
import { POLLED_HARNESSES, STALE_AFTER_MS } from "../gauge.js";
import { rowAge } from "./chips.js";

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

const whole = (n) => (Number.isSafeInteger(n) && n >= 0 ? n : null);

/**
 * The Open work table: repos with something open or just closed, the most first, each with its own change
 * since the day before: blank for none, "?" where only other repos have a day of samples.
 */
export function openRows(backlog, { stale = false } = {}) {
  const repos = Array.isArray(backlog?.repos) ? backlog.repos : [];
  const known = !stale && repos.some((r) => Number.isSafeInteger(r?.issues_change));
  const change = (n) => (!known || n === 0 ? "" : delta(n));
  const moved = (n) => known && Number.isSafeInteger(n) && n !== 0;
  const rows = repos
    .filter((r) => typeof r?.repo === "string" && r.repo)
    .filter((r) => whole(r.issues) !== 0 || whole(r.prs) !== 0 || moved(r.issues_change) || moved(r.prs_change))
    .map((r) => ({ repo: r.repo, issues: whole(r.issues), prs: whole(r.prs), issuesChange: change(r.issues_change), prsChange: change(r.prs_change) }))
    .sort((a, b) => b.issues + b.prs - (a.issues + a.prs) || a.repo.localeCompare(b.repo));
  return { rows, known };
}

/**
 * What a phone's card says a session is doing now. Its name is written once, for its first task; the hook
 * keeps `task`, the heading of the last brief it was given. The orchestrator is given no briefs, and the
 * name of its first request says nothing of today.
 */
export const taskNow = (session, orchestrator = false) => session?.task || (orchestrator ? "Running the fleet" : session?.name) || null;
