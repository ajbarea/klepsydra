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

/** The backlog line and its per-repository popover rows, hidden until ci.json has backlog data; its `tone` says whether the counts can be trusted. */
export function backlogView(backlog, { stale = false, ageMinutes = null } = {}) {
  if (!backlog || typeof backlog !== "object" || Array.isArray(backlog)) {
    return { hidden: true, label: "", tone: "", title: "", rows: [] };
  }
  const unread = count(backlog.unread) ?? 0;
  const repoIncomplete = unread > 0;
  const briefingIncomplete = ["issues", "prs", "queue", "yours"].some((key) => count(backlog[key]) === null);
  const incomplete = repoIncomplete || briefingIncomplete || backlog.complete === false;
  const windowSeconds = count(backlog.changes?.window_s);
  const window = windowSeconds === null ? null : duration(Math.floor(windowSeconds / 60));
  const staleAge = duration(count(ageMinutes)) ?? "at least 15m";
  const metric = (key, name) => {
    const total = repoIncomplete && (key === "issues" || key === "prs") ? null : count(backlog[key]);
    return `${total ?? "?"} ${name} (${delta(incomplete || stale ? null : backlog.changes?.[key])})`;
  };
  const rows = (Array.isArray(backlog.repos) ? backlog.repos : [])
    .filter((r) => typeof r?.repo === "string" && r.repo)
    .map((r) => ({ repo: r.repo, issues: count(r.issues), prs: count(r.prs) }));
  return {
    hidden: false,
    tone: stale ? "stale" : incomplete ? "warn" : "ok",
    label: `Open${stale ? ` (stale ${staleAge})` : ""}: ${metric("issues", "issues")} · ${metric("prs", "PRs")} · ${metric("queue", "queue")} · ${metric("yours", "yours")}`,
    title: stale
      ? `The CI watch last reported ${staleAge} ago; backlog totals may be outdated, and trend changes are withheld.`
      : repoIncomplete
        ? `${unread} active ${unread === 1 ? "repository could" : "repositories could"} not be read; issue and PR totals are unknown, and all 24-hour changes are withheld.`
        : incomplete
          ? "The queue or to-do file could not be read; all 24-hour changes are withheld."
      : window
        ? `Changes compare complete samples ${window} apart.`
        : "24-hour changes appear after a complete history sample is available.",
    rows,
  };
}

function triageNote(state) {
  if (state === "unavailable") return "Not triaged: ci-audit's report mode is not installed.";
  if (state === "failed") return "Triage failed; open the run.";
  if (state === "waiting") return "Triage waits for an account with room; it runs again then.";
  return "Triage pending.";
}
