// The CI watch on the wall: a button in the bar that says whether any fleet
// repo's CI is red, and a popover listing each red run. The view comes from
// the app (ci_subscribe) or, on the phone, with each snapshot. Free of the DOM
// so it can be unit tested; wall.js draws what this returns.

/** What the bar button and its popover show for CI watch VIEW (ci.rs `view`); hidden without one, and while all is green with nothing to note. */
export function ciView(view) {
  if (!view || typeof view !== "object") return { hidden: true, label: "", tone: "", title: "", rows: [], note: "" };
  const red = Array.isArray(view.red) ? view.red : [];
  const repos = Number(view.repos) || 0;
  const later = Number(view.dependabot) || 0;
  const unread = Number(view.unread) || 0;
  const rows = red.map((r) => ({
    head: [r.repo, r.workflow, r.pr ? `PR #${r.pr}` : r.branch].filter(Boolean).join(" · "),
    step: [r.failing?.job, r.failing?.step].filter(Boolean).join(" › "),
    cause: r.triage?.state === "done" ? [r.triage.cause, r.triage.location && `(${r.triage.location})`].filter(Boolean).join(" ") : triageNote(r.triage?.state),
    url: typeof r.url === "string" && r.url.startsWith("https://github.com/") ? r.url : null,
  }));
  const extras = [later && `${later} Dependabot ${later === 1 ? "run" : "runs"} for the morning`, unread && `${unread} ${unread === 1 ? "repo" : "repos"} not read`].filter(Boolean);
  if (view.stale) {
    const age = duration(count(view.age_minutes)) ?? "at least 15m";
    return { hidden: false, label: "CI ?", tone: "stale", title: `The CI watch stopped reporting; its last reading is ${age} old.`, rows, note: `The CI watch stopped reporting; its last reading is ${age} old.` };
  }
  if (rows.length) {
    return { hidden: false, label: `CI ${rows.length} red`, tone: "red", title: `${rows.length} red CI ${rows.length === 1 ? "run" : "runs"} across ${repos} repos`, rows, note: extras.join("; ") };
  }
  // What was not read is not known to be well: the phone's one button says so (phonebar.js).
  const gap = unread ? `CI ${unread} not read` : repos ? "" : "CI ?";
  return { hidden: !extras.length, label: "CI ok", tone: "ok", gap, title: `CI green across ${repos} repos`, rows, note: extras.join("; ") || `Green across ${repos} repos.` };
}

const count = (value) => Number.isSafeInteger(value) && value >= 0 ? value : null;
const whole = (value) => (Number.isSafeInteger(value) ? value : null);
/** "+3", "−2", "0", or "?" for a change that is not known. */
export const delta = (value) => {
  if (!Number.isSafeInteger(value)) return "?";
  if (value > 0) return `+${value}`;
  if (value < 0) return `−${Math.abs(value)}`;
  return "0";
};
const duration = (minutes) => {
  if (!Number.isSafeInteger(minutes) || minutes < 0) return null;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return hours ? `${hours}h${rest ? ` ${rest}m` : ""}` : `${minutes}m`;
};

const FLOW = ["issues_opened", "issues_closed", "prs_opened", "prs_merged", "prs_closed"];
/** The five 24-hour figures, or null when any of them is not known. */
const flowOf = (flow) => (FLOW.every((k) => count(flow?.[k]) !== null) ? flow : null);

/**
 * Each repo ci.json counted: the biggest backlog first, then by name. A count or a change that is not known is
 * null; `behind` is the age in minutes of counts kept from an earlier pass, null for this one's, and `flowBehind`
 * that of its 24-hour figures.
 */
export function repoRows(backlog) {
  return (Array.isArray(backlog?.repos) ? backlog.repos : [])
    .filter((r) => typeof r?.repo === "string" && r.repo)
    .map((r) => ({
      repo: r.repo, fullName: r.full_name ?? null, issues: count(r.issues), prs: count(r.prs),
      issuesChange: whole(r.issues_change), prsChange: whole(r.prs_change), flow: flowOf(r.flow_24h),
      behind: count(r.behind_minutes) || null, flowBehind: count(r.flow_behind_minutes) || null, late: r.late === true,
    }))
    .sort((a, b) => b.issues + b.prs - (a.issues + a.prs) || a.repo.localeCompare(b.repo));
}

const OPEN_WORK = "Open work";
const DAY = "24 h";
const counted = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
/** "read 12m ago" for counts MINUTES old. */
export const readAgo = (minutes) => `read ${duration(minutes)} ago`;

/** What the small figures are, and which repos closed PRs without merging: the table has no room for those beside others. */
function flowKey(rows, whole) {
  const closed = rows.filter((r) => r.flow?.prs_closed).sort((a, b) => b.flow.prs_closed - a.flow.prs_closed);
  const n = closed.reduce((sum, r) => sum + r.flow.prs_closed, 0);
  const said = n ? ` ${whole ? "" : "At least "}${counted(n, "PR was", "PRs were")} closed without merging: ${closed.map((r) => `${r.repo} ${r.flow.prs_closed}`).join(", ")}.` : "";
  return `Small figures, the last ${DAY}: issues opened (+) and closed (−), PRs merged and opened (new).${said}`;
}

const issuesFlow = (f) => `+${f.issues_opened} / −${f.issues_closed}`;
const prsFlow = (f) => `${f.prs_merged} merged / ${f.prs_opened} new`;
/** The day's figures of one table row, with what each is in words; `known` when other rows have theirs. */
function flowCells(f, known) {
  if (!f) return { issuesFlow: known ? "?" : "", prsFlow: known ? "?" : "", issuesTitle: known ? `Last ${DAY}: not known` : "", prsTitle: known ? `Last ${DAY}: not known` : "" };
  return {
    issuesFlow: f.issues_opened || f.issues_closed ? issuesFlow(f) : "",
    prsFlow: f.prs_merged || f.prs_opened ? prsFlow(f) : f.prs_closed ? `${f.prs_closed} closed` : "",
    issuesTitle: `Last ${DAY}: ${f.issues_opened} opened, ${f.issues_closed} closed`,
    prsTitle: `Last ${DAY}: ${f.prs_merged} merged, ${f.prs_opened} opened, ${f.prs_closed} closed without merging`,
  };
}

/**
 * The Open work drawer and its button: `sum` is the line under the title, `rows` every repo, `unread` those with
 * no count yet, `total` of the ones counted, `notes` what a reader must know of the reading. `tone` is "ok",
 * "partial" (some repo was never read: its counts are a floor), "stale" (the watch stopped, or a repo was missed
 * for several passes), or "none" with no reading; `name` and `tip` say the same for the button. `window` names the
 * span of the small figures: what was opened, closed and merged in it, from a reading that is not stale.
 */
export function workView(backlog, { stale = false, ageMinutes = null } = {}) {
  if (!backlog || typeof backlog !== "object" || Array.isArray(backlog)) {
    return {
      tone: "none", name: `${OPEN_WORK}: no reading yet`, tip: `${OPEN_WORK}: no reading yet`, sum: "No reading yet",
      rows: [], unread: [], total: null, notes: ["The fleet's CI watch counts these and has not written a reading yet."], window: "",
    };
  }
  const rows = repoRows(backlog);
  const unread = (Array.isArray(backlog.unread_repos) ? backlog.unread_repos : []).filter((r) => typeof r === "string" && r);
  const missing = Math.max(count(backlog.unread) ?? 0, unread.length);
  const none = !rows.length && (missing > 0 || count(backlog.issues) === null || count(backlog.prs) === null);
  const partial = none || missing > 0 || rows.some((r) => r.issues === null || r.prs === null);
  // With a repo missing the app gives no total; what was read is still a floor.
  const total = (key) => (partial ? null : count(backlog[key])) ?? rows.reduce((n, r) => n + (r[key] ?? 0), 0);
  const issues = total("issues");
  const prs = total("prs");
  const older = rows.filter((r) => r.behind).length;
  const late = rows.filter((r) => r.late).map((r) => r.repo);
  const known = !stale && rows.some((r) => r.flow);
  const flow = known && !partial ? flowOf(backlog.flow_24h) : null;
  const old = count(ageMinutes);
  const age = duration(old) ?? "at least 15m";
  const floor = partial ? "at least " : "";
  const aged = older ? `with ${counted(older, "older count")}` : "";
  const when = `${aged && `, ${aged}`}${stale ? `, last read ${age} ago` : ""}`;
  const notes = [];
  if (stale) notes.push(`The CI watch stopped reporting, so this reading may be out of date and the last ${DAY} are not shown.`);
  if (missing) {
    const nameless = missing - unread.length;
    notes.push(`Not read yet: ${[...unread, nameless && counted(nameless, unread.length ? "more repository" : "repository", unread.length ? "more repositories" : "repositories")].filter(Boolean).join(", ")}.`);
  }
  if (late.length) notes.push(`Not read for several passes: ${late.join(", ")}.`);
  if (known) {
    notes.push(flowKey(rows, flow !== null));
    // A row's own age says it where its counts are as old.
    const behind = rows.filter((r) => !r.flow || r.flowBehind > (r.behind ?? 0));
    if (behind.length) notes.push(`${DAY} figures not up to date: ${behind.map((r) => `${r.repo}, ${r.flow ? readAgo(r.flowBehind) : "not known"}`).join("; ")}.`);
  } else if (!stale) notes.push(`What was opened, closed and merged in ${DAY} is not known yet.`);
  const said = (prs1, joint) => (none ? "no repository was read" : `${floor}${counted(issues, "issue")}${joint}${counted(prs, prs1)}`);
  const open = none ? "" : " open";
  const sum = `${said("PR", " and ")}${open}${when}`;
  const day = flow
    ? [`issues ${issuesFlow(flow)}, PRs ${prsFlow(flow)}`, `${counted(flow.issues_opened, "issue")} opened and ${flow.issues_closed} closed, ${counted(flow.prs_merged, "pull request")} merged and ${flow.prs_opened} opened`]
    : ["not known", "not known"];
  // The button names three; the panel names them all.
  const lateSaid = late.length ? `Not read for several passes: ${late.slice(0, 3).join(", ")}${late.length > 3 ? ` and ${late.length - 3} more` : ""}` : "";
  return {
    tone: stale ? "stale" : partial ? "partial" : late.length ? "stale" : "ok",
    name: `${OPEN_WORK}: ${said("pull request", " and ")}${open}${when}${missing && !none ? `, ${counted(missing, "repository", "repositories")} not read` : ""}${lateSaid && `. ${lateSaid}`}${known ? `. In ${DAY}: ${day[1]}` : ""}`,
    tip: `${OPEN_WORK}: ${said("PR", ", ")}${when}${known ? `\n${DAY}: ${day[0]}` : ""}${lateSaid && `\n${lateSaid}`}`,
    sum: sum[0].toUpperCase() + sum.slice(1),
    rows: rows.map((r) => ({
      repo: r.repo, fullName: r.fullName, issues: r.issues, prs: r.prs, ...flowCells(stale ? null : r.flow, known),
      age: r.behind ? readAgo(r.behind + (stale ? (old ?? 0) : 0)) : "",
    })),
    unread,
    total: none ? null : { partial, issues, prs, ...flowCells(flow, known), ...(flow && { issuesFlow: issuesFlow(flow), prsFlow: prsFlow(flow) }), age: aged },
    notes,
    window: known ? DAY : "",
  };
}

/** The phone's backlog line, hidden until ci.json has backlog data; its `tone` says whether the counts can be trusted. */
export function backlogView(backlog, { stale = false, ageMinutes = null } = {}) {
  if (!backlog || typeof backlog !== "object" || Array.isArray(backlog)) {
    return { hidden: true, label: "", tone: "", title: "" };
  }
  const unread = count(backlog.unread) ?? 0;
  const repoIncomplete = unread > 0;
  const briefingIncomplete = ["issues", "prs", "queue", "yours"].some((key) => count(backlog[key]) === null);
  const incomplete = repoIncomplete || briefingIncomplete || backlog.complete === false;
  const windowSeconds = count(backlog.changes?.window_s);
  const window = windowSeconds === null ? null : duration(Math.floor(windowSeconds / 60));
  const staleAge = duration(count(ageMinutes)) ?? "at least 15m";
  const rows = repoRows(backlog);
  const older = rows.filter((r) => r.behind).map((r) => `${r.repo}, ${readAgo(r.behind)}`).join("; ");
  const metric = (key, name) => {
    const total = repoIncomplete && (key === "issues" || key === "prs") ? null : count(backlog[key]);
    return `${total ?? "?"} ${name} (${delta(incomplete || stale ? null : backlog.changes?.[key])})`;
  };
  return {
    hidden: false,
    tone: stale ? "stale" : incomplete || rows.some((r) => r.late) ? "warn" : "ok",
    label: `Open${stale ? ` (stale ${staleAge})` : ""}: ${metric("issues", "issues")} · ${metric("prs", "PRs")} · ${metric("queue", "queue")} · ${metric("yours", "yours")}`,
    title: `${older && !stale ? `Older counts: ${older}. ` : ""}${stale
      ? `The CI watch last reported ${staleAge} ago; backlog totals may be outdated, and trend changes are withheld.`
      : repoIncomplete
        ? `${unread} active ${unread === 1 ? "repository could" : "repositories could"} not be read; issue and PR totals are unknown, and all 24-hour changes are withheld.`
        : incomplete
          ? "The queue or to-do file could not be read; all 24-hour changes are withheld."
      : window
        ? `Changes compare complete samples ${window} apart.`
        : "24-hour changes appear after a complete history sample is available."}`,
  };
}

function triageNote(state) {
  if (state === "unavailable") return "Not triaged: ci-audit's report mode is not installed.";
  if (state === "failed") return "Triage failed; open the run.";
  if (state === "waiting") return "Triage waits for an account with room; it runs again then.";
  return "Triage pending.";
}
