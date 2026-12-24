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
  ["working", "working"],
  ["done", "done"],
  ["idle", "idle or ended"],
];

/** The header's counts, none of them zero, and whether the fleet is `still`: nothing runs and nothing waits. */
export function phoneCounts(tally) {
  const counts = COUNTS.map(([key, label]) => ({ key, label, n: tally?.[key] ?? 0 })).filter((c) => c.n > 0);
  return { counts, still: !counts.some((c) => ["needs", "error", "working"].includes(c.key)) };
}

const RANK = { red: 3, stale: 2, warn: 1 };

/**
 * The header's one status button, from the CI and Fleet views (ci.js, health.js). It names the most
 * urgent of what needs a look and counts the other; with nothing to look at it is an icon, a check only
 * when both were read and are well. A view with no label had no reading, which is not "well".
 */
export function statusView({ ci = null, health = null, backlog = null, news = false } = {}) {
  const read = [ci, health].filter((v) => v?.label);
  const look = read.filter((v) => RANK[v.tone]).sort((a, b) => RANK[b.tone] - RANK[a.tone]);
  const text = look.length ? `${look[0].label}${look.length > 1 ? ` +${look.length - 1}` : ""}` : "";
  const said = look.length > 1 ? `${text}: ${look.map((v) => v.label).join(" and ")}` : text;
  const well = read.length === 2 && !look.length;
  const quiet = well ? "Fleet status: CI and the fleet are well" : "Fleet status";
  return {
    hidden: !read.length && !backlog?.label && !news,
    text,
    tone: look[0]?.tone ?? "",
    mark: well ? "ok" : "info",
    news: Boolean(news),
    label: `${said || quiet}${news ? ". Something new" : ""}`,
  };
}

/**
 * The account to show on the page: the one the orchestrator runs on (`holder`), else the one read last.
 * Rows come most recently read first (gauge.js toRows); a polled engine's reading is not a use of it.
 */
export function accountInUse(rows, holder = null) {
  const label = holder?.account?.label;
  const row = (label && rows.find((r) => r.accountLabel === label && r.harness === "claude"))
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

/** The Open work table: repos with something open or just closed, the most first, each with its own change since the day before. */
export function openRows(backlog, { stale = false } = {}) {
  const change = (n) => (stale || !Number.isSafeInteger(n) || n === 0 ? "" : delta(n));
  const rows = (Array.isArray(backlog?.repos) ? backlog.repos : [])
    .filter((r) => typeof r?.repo === "string" && r.repo)
    .map((r) => ({ repo: r.repo, issues: whole(r.issues), prs: whole(r.prs), issuesChange: change(r.issues_change), prsChange: change(r.prs_change) }))
    .filter((r) => r.issues !== 0 || r.prs !== 0 || r.issuesChange || r.prsChange)
    .sort((a, b) => b.issues + b.prs - (a.issues + a.prs) || a.repo.localeCompare(b.repo));
  const known = !stale && (backlog?.repos ?? []).some((r) => Number.isSafeInteger(r?.issues_change));
  return { rows, known };
}

/**
 * What a phone's card says a session is doing now. Its name is written once, for its first task; the hook
 * keeps `task`, the heading of the last brief it was given. The orchestrator is given no briefs, and the
 * name of its first request says nothing of today.
 */
export const taskNow = (session, orchestrator = false) => session?.task || (orchestrator ? "Running the fleet" : session?.name) || null;
