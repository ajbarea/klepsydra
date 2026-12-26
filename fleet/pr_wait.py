"""fleet pr-wait N --repo OWNER/REPO: wait until a pull request's CI has its answer.

`gh pr checks N --watch` ends once the checks listed so far are done, and right after a push the
real jobs are not listed yet. This asks the base branch which checks it requires (its protection
and its rulesets), and one of those that is not listed yet is waited for. Every other check,
status and workflow run of the commit must finish and pass too. A result is set aside only by a
newer one of the same check that really ran.

After a change to the pull request (a push, a label, leaving draft) it is ready one minute later at
the earliest, as the change can start another run. A commit with no run yet, or in a repo that
requires nothing, gets 3 minutes for its runs to appear.

It prints one line and exits
  0  ready: on the newest commit nothing failed and nothing still runs, required or not. The line
     has the whole commit id, for `gh pr merge --match-head-commit`. If the repo has no workflow,
     or requires nothing and each of its workflows only covers certain files, it says none ran
  1  failed: a check failed, required or not; the line names the first three that did, with links.
     A required one ends the wait at once, another one once the rest is done
  2  the command was typed wrong
  3  cannot finish: conflicts, a draft, closed, no run started, a run that waits for approval or
     could not start, or GitHub cannot be asked. Or a required check is still not reported when
     nothing else has run for 3 minutes (15 if it need not come from GitHub Actions)
     One skipped because of the draft counts as not reported
  8  the time limit came first; the line names what is still waited for
130  stopped with Ctrl-C

It reads once a minute for at most an hour: FLEET_PR_WAIT_EVERY and FLEET_PR_WAIT_TIMEOUT, in
seconds, change that. A new push starts the wait again on the new commit, within the same limit.
A read that fails decides nothing. It only reads GitHub. What it waits for goes to
log/pr-wait.log in the fleet's state folder.
"""
# research(2026-12), docs.github.com:
# - troubleshooting-required-status-checks: success, skipped and neutral pass; the newest commit
#   counts; a check and a status of one name must both pass.
# - rest/branches/branches (get a branch) shows the required checks without admin rights;
#   rest/repos/rules (get rules for a branch) gives the active rulesets' rules.
# - rest/pulls/pulls: mergeable is null until GitHub has worked it out.
# - rest/using-the-rest-api: a 304 costs no rate limit; after a 403 or 429 wait for retry-after,
#   or for x-ratelimit-reset once x-ratelimit-remaining is 0. A secondary limit can come with
#   neither, and then only its message says so.
# Read live, 2026-12-25, in busy public repos:
# - a pull request's updated_at is the second of its ready_for_review event (4 of 4) and of a force
#   push (8 of 8 where nothing came later); that push's runs were listed at most 7 s after it.
# - the combined status lists each name once, its newest (20 commits).
# - of 200 jobs cancelled before a runner took them, 164 "completed" no later than they "started";
#   no job that ran did. The rest count as if they ran, which can only end in exit 1.

import argparse
import base64
import http.client
import logging
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

sys.path.append(
    str(Path(__file__).resolve().parent)
)  # -I leaves it out; last, as this folder has a trace.py too
import applog  # noqa: E402
import ci_watch  # noqa: E402
from fleet_version import fleet_version  # noqa: E402

READY, FAILED, CANNOT, LIMIT, STOPPED = 0, 1, 3, 8, 130
PASSING = ("success", "skipped", "neutral")
FAILING = (
    "failure",
    "error",
    "timed_out",
    "cancelled",
    "action_required",
    "startup_failure",
    "stale",
)
# How a workflow run stands that goes no further by itself.
STUCK = {
    "waiting": "waits for approval",
    "action_required": "waits for approval",
    "startup_failure": "could not start",
}
UNSTARTED = (
    "GitHub started no workflow run for this commit: it missed the push, or no workflow is for "
    "these files"
)
ACTIONS = 15368  # GitHub Actions' app id
# What a change to the pull request gets for the runs it starts to be listed: SETTLE_S when there
# are runs already and the required checks are named, else START_S. A required check gets START_S
# more once nothing else runs, or OUTSIDE_S when another app than GitHub Actions may set it.
# Runs take seconds to be listed; GitHub names no limit.
SETTLE_S, START_S, OUTSIDE_S = 60, 180, 900
BACKOFF_MAX_S = 900
# Rounds in a row GitHub may refuse to show it: a pull request made just now can be one of them.
REFUSALS = 3
NAMED, LINKED = 8, 3  # checks one line names, and names with a link
# A comment in a workflow file. After other text it holds no quote, as it may be inside a string.
COMMENT = re.compile(r"^[ \t]*#.*$|[ \t]#[^'\"\n]*$", re.M)
# What starts a run on a pull request's commit.
STARTS = re.compile(r"(push|pull_request(_target)?)\b")
GH_S = 30  # what gh gets to print its token
# What a failed, empty or odd answer raises while it is read. None of them says anything about CI.
UNREAD = (OSError, http.client.HTTPException, ValueError, LookupError, TypeError, AttributeError)

GH = os.environ.get("FLEET_GH", "gh")
log = logging.getLogger("fleet::pr_wait")


def event(level: int, name: str, message: str, /, **fields: object) -> None:
    applog.event(log, level, name, message, **fields)


# --- what GitHub says ---


def every_row(gh, path: str, key: str, cut) -> list[dict]:
    """All pages of a list that gives its total. One that ends short of it raises."""
    rows, page = [], 1
    while True:
        got = gh.get(
            f"{path}per_page=100&page={page}",
            keep=lambda b: {"total": b["total_count"], "rows": [cut(r) for r in b[key]]},
        )
        rows += got["rows"]
        if len(rows) >= got["total"]:
            return rows
        if not got["rows"]:
            raise ValueError(f"{key}: {len(rows)} of {got['total']} listed")
        page += 1


def pages(gh, path: str, cut) -> list:
    """All pages of a list that does not give its total."""
    rows, page = [], 1
    while True:
        # [:], as an odd answer, {}, is no empty list
        got = gh.get(f"{path}?per_page=100&page={page}", keep=lambda b: [cut(r) for r in b[:]])
        rows += got
        if len(got) < 100:
            return rows
        page += 1


def pull(gh, repo: str, number: int) -> dict:
    return gh.get(
        f"/repos/{repo}/pulls/{number}",
        keep=lambda b: {
            "head": b["head"]["sha"],
            "branch": b["head"]["ref"],
            "source": (b["head"]["repo"] or {}).get("full_name"),  # null once a fork is deleted
            "base": b["base"]["ref"],
            "open": b["state"] == "open",
            "merged": b["merged"],
            "draft": b["draft"],
            "mergeable": b["mergeable"],
            "updated": b["updated_at"],
            "merged_as": b["merge_commit_sha"],  # GitHub's trial merge, whose workflow files run
        },
    )


def lags(gh, pr: dict) -> bool:
    """Whether the head branch, in its own repo, already has another commit than the pull request
    shows: GitHub updates the two one after the other."""
    if not pr["source"]:
        return False
    ref = f"/repos/{pr['source']}/git/ref/heads/{urllib.parse.quote(pr['branch'])}"
    return gh.get(ref, keep=lambda b: b["object"]["sha"]) != pr["head"]


def required(gh, repo: str, base: str) -> tuple[set, bool]:
    """The checks BASE requires, as (name, app id or None), and whether a ruleset also requires
    whole workflows, whose checks it does not name."""

    def one(name: str, app: int | None) -> tuple:
        return name, app if app and app > 0 else None  # -1: any app may set it

    def protection(b: dict) -> list:
        rule = b["protection"]["required_status_checks"]
        named = [one(c["context"], c["app_id"]) for c in rule["checks"]]
        return named + [one(c, None) for c in rule["contexts"] if c not in dict(named)]

    branch = urllib.parse.quote(base, safe="")
    needed = set(gh.get(f"/repos/{repo}/branches/{branch}", keep=protection))
    rules = pages(
        gh, f"/repos/{repo}/rules/branches/{branch}", lambda r: (r["type"], r.get("parameters"))
    )
    for kind, given in rules:
        if kind == "required_status_checks":
            needed |= {one(c["context"], c.get("integration_id")) for c in given[kind]}
    return needed, any(kind == "workflows" for kind, _ in rules)


def workflow_file(gh, repo: str, path: str, ref: str | None) -> str | None:
    """A workflow file without its comments; None when there is none to read, as for the
    workflows GitHub makes up itself, a file over 1 MB, or one this login may not see."""

    def text(b: dict) -> str | None:
        if b["encoding"] != "base64":
            return None
        return COMMENT.sub(
            "", base64.b64decode(b["content"]).decode(errors="replace").replace("\r", "")
        )

    if not ref or not path.startswith(".github/workflows/"):
        return None
    try:
        return gh.get(f"/repos/{repo}/contents/{urllib.parse.quote(path)}?ref={ref}", keep=text)
    except urllib.error.HTTPError as e:
        if is_refusal(e):
            return None
        raise


def snapshot(gh, repo: str, number: int, pr: dict, now: str) -> dict:
    """All that judge() needs, as GitHub gives it. The runs are read last, so one that starts
    meanwhile is seen. Times are GitHub's own, never this machine's."""
    needed, workflows = required(gh, repo, pr["base"])
    events = pages(
        gh, f"/repos/{repo}/issues/{number}/events", lambda e: (e["event"], e["created_at"])
    )
    at = f"/repos/{repo}/commits/{pr['head']}"
    checks = every_row(
        gh,
        f"{at}/check-runs?",
        "check_runs",
        lambda c: {
            "id": c["id"],
            "name": c["name"],
            "app": (c["app"] or {}).get("id"),  # GitHub's schema lets both be null
            "suite": (c["check_suite"] or {}).get("id"),
            "status": c["status"],
            "conclusion": c["conclusion"],
            "began": c["started_at"],
            "done": c["completed_at"] or "",
            "url": c["html_url"],
        },
    )
    statuses = every_row(
        gh,
        f"{at}/status?",
        "statuses",
        lambda s: {
            "name": s["context"],
            "app": None,
            "suite": None,
            "status": "pending" if s["state"] == "pending" else "completed",
            "conclusion": s["state"],
            "done": s["updated_at"],
            "url": s["target_url"],
        },
    )
    runs = every_row(
        gh,
        f"/repos/{repo}/actions/runs?head_sha={pr['head']}&",
        "workflow_runs",
        lambda r: {
            "id": r["id"],
            "name": r["name"] or "a workflow run",
            "of": (r["workflow_id"], r["event"], r["head_branch"]),
            "path": r["path"].split("@")[0],
            "suite": r["check_suite_id"],
            "status": r["status"],
            "conclusion": r["conclusion"],
            "began": r["run_started_at"],  # of its latest attempt
            "done": r["updated_at"],
            "url": r["html_url"],
        },
    )
    left_draft = max((when for what, when in events if what == "ready_for_review"), default="")
    active = set()
    if not runs:
        listed = every_row(
            gh,
            f"/repos/{repo}/actions/workflows?",
            "workflows",
            lambda w: (w["path"], w["state"] == "active"),
        )
        # Dependabot's own job tests no pull request.
        active = {p for p, on in listed if on and not p.startswith("dynamic/dependabot/")}
    read = active or {r["path"] for r in runs if left_draft}
    return {
        "now": now,
        "pr": pr,
        "needed": needed,
        "workflows": workflows,
        "left_draft": left_draft,
        "checks": checks,
        "statuses": statuses,
        "runs": runs,
        "active": active,
        "files": {path: workflow_file(gh, repo, path, pr["merged_as"]) for path in sorted(read)},
    }


# --- what it means ---


def passed(c: dict) -> bool | None:
    """None while it runs, and for a word GitHub has not used before."""
    if c["status"] != "completed":
        return None
    return True if c["conclusion"] in PASSING else False if c["conclusion"] in FAILING else None


def names(checks: list[dict], link: bool = False) -> str:
    """Checks as one line's list, each once: a name, how it stands, and its link."""
    said = []
    for c in checks:
        word = c["conclusion"] if c["status"] == "completed" else c["status"]
        url = f" {ci_watch.one_line(c['url'], 300)}" if link and c["url"] else ""
        said.append(f"{ci_watch.one_line(c['name'], 100)} ({word}){url}")
    said = list(dict.fromkeys(said))
    most = LINKED if link else NAMED
    more = f"; and {len(said) - most} more" if len(said) > most else ""
    return "; ".join(said[:most]) + more


def is_filtered(trigger: str) -> bool:
    """Whether this trigger, with the lines under it, can leave a pull request without a run
    because of what it changes, or is a push that is no pull request's."""
    if re.search(r"^ +paths(-ignore)?:", trigger, re.M):
        return True
    if not trigger.startswith("push"):
        return False
    on = re.search(r"^( +)branches:.*(\n\1[ -].*)*", trigger, re.M)
    return "*" not in on[0] if on else bool(re.search(r"^ +tags:", trigger, re.M))


def only_some_files(text: str | None) -> bool | None:
    """Whether each trigger of this workflow that a pull request's commit can set off is filtered.
    None: it has no such trigger. False too when the file does not tell."""
    on = re.search(r"^(['\"]?)on\1[ \t]*:(.*)((?:\n(?:[ \t-].*)?)*)", text or "", re.M)
    if not on:
        return False
    block = [line for line in on[3].splitlines() if line.strip()]
    if on[2].strip() or not block or block[0].lstrip().startswith("-"):  # a name, or a list
        return False if STARTS.search(on[2] + on[3]) else None
    indent = re.match(" *", block[0])[0]
    triggers = re.split(rf"^{indent}(?! )", "\n".join(block), flags=re.M)
    found = [x.lstrip("'\"") for x in triggers if STARTS.match(x.lstrip("'\""))]
    return all(is_filtered(x) for x in found) if found else None


def may_skip_a_draft(text: str | None) -> bool:
    """Whether a job of this workflow can have been skipped because of the draft: it says so, or
    leaves it to another file, or cannot be read."""
    return text is None or bool(re.search(r"draft|uses:.*\.ya?ml", text, re.I))


def newest(results: list[dict]) -> list[dict]:
    """A result is set aside only by a newer one of the same name that really ran. When none of
    them did, all of them stand."""
    named = {}
    for r in sorted(results, key=lambda r: r["order"]):
        named.setdefault(r["of"], []).append(r)
    return [r for rows in named.values() for r in [r for r in rows if r["ran"]][-1:] or rows]


def standing(checks: list[dict], runs: list[dict]) -> tuple[list[dict], list[dict]]:
    """The check runs and the workflow runs that count. One name is one check only within one
    workflow, event and head branch; another app's check goes by its app. A run that still goes
    always counts, and what it may yet replace is marked "again"."""
    going = [r for r in runs if r["status"] != "completed"]
    by_suite = {r["suite"]: r for r in runs}
    placed = []
    for c in checks:
        began = c["began"] or c["done"]
        idle = c["conclusion"] in ("cancelled", "neutral") and began >= c["done"]
        said = {
            "ran": c["conclusion"] != "skipped" and not idle,
            "again": False,
            "since": began,
            "path": None,
        }
        if run := by_suite.get(c["suite"]):
            # A re-run lists the checks it leaves alone once more, with the times they had.
            since = min(run["began"], began or run["began"])
            said |= {
                "since": since,
                "path": run["path"],
                "of": (run["of"], c["name"]),
                "order": (since, run["id"], c["id"]),
            }
            said["again"] = any(
                r["of"] == run["of"] and (r["began"], r["id"]) > said["order"][:2] for r in going
            )
        else:
            said |= {"of": (c["app"], c["name"]), "order": ("", 0, c["id"])}
        placed.append(c | said)
    worked = {c["suite"] for c in placed if c["ran"]}
    finished = [
        r
        | {
            "order": (r["began"], r["id"]),
            "ran": r["conclusion"] != "skipped"
            and (r["conclusion"] != "cancelled" or r["suite"] in worked),
        }
        for r in runs
        if r["status"] == "completed"
    ]
    return newest(placed), going + newest(finished)


def seconds(since: str, until: str) -> float:
    return (datetime.fromisoformat(until) - datetime.fromisoformat(since)).total_seconds()


def ended(pr: dict) -> str:
    """Why the pull request itself ends the wait, or ""."""
    if not pr["open"]:
        return "it is merged" if pr["merged"] else "it is closed"
    if pr["draft"]:
        return "it is a draft"
    if pr["mergeable"] is False:
        return f"it conflicts with {pr['base']}, so GitHub does not run its tests"
    return ""


def judge(s: dict) -> tuple:
    """(exit code, why), or (None, what is waited for), from one snapshot and nothing else."""
    pr, needed = s["pr"], s["needed"]
    checks, runs = standing(s["checks"], s["runs"])
    checks += s["statuses"]

    def those(rows: list[dict], fits) -> list[dict]:
        """The checks that fit, and the runs that do but have no such check: a job says more."""
        found = [c for c in checks if fits(c)]
        told = {c["suite"] for c in found}
        return found + [r for r in rows if fits(r) and r["suite"] not in told]

    must, missing = [], []
    for name, app in sorted(needed, key=str):
        named = [c for c in checks if c["name"] == name and app in (None, c["app"])]
        # Skipped because it was a draft, it says nothing about what left the draft.
        real = [
            c
            for c in named
            if c["conclusion"] != "skipped"
            or c["since"] >= s["left_draft"]
            or not may_skip_a_draft(s["files"].get(c["path"]))
        ]
        if not real:
            word = "skipped while it was a draft" if named else "not listed yet"
            grace = START_S if app == ACTIONS else OUTSIDE_S
            missing.append({"name": name, "status": word, "url": None, "grace": grace})
        # A status does not say which app set it: it never meets a rule that names one, but it
        # must pass beside the check.
        must += real + [c for c in s["statuses"] if c["name"] == name]
    stuck = [r for r in runs if (r["conclusion"] or r["status"]) in STUCK]
    others = [r for r in runs if r not in stuck]
    # The first to fail in front: a gate only repeats what failed before it.
    failed = those(others, lambda c: passed(c) is False)
    failed.sort(key=lambda c: c["done"])
    if any(c in must and not c.get("again") for c in failed):
        return FAILED, names(failed, link=True)
    held = {(r["suite"], "waiting") for r in stuck}
    if going := those(
        others, lambda c: passed(c) is None and (c["suite"], c["status"]) not in held
    ):
        return None, names(missing + going)
    if failed:
        # A ruleset's required workflows are not named, so one of these may be required after all.
        return FAILED, ("" if s["workflows"] else "not required: ") + names(failed, link=True)
    if stuck:
        how = STUCK[stuck[0]["conclusion"] or stuck[0]["status"]]
        alike = [r for r in stuck if STUCK[r["conclusion"] or r["status"]] == how]
        return CANNOT, f"a workflow run {how}: {names(alike, link=True)}"
    unstarted = UNSTARTED if s["active"] else ""
    last = max([pr["updated"], *(r["done"] for r in s["checks"] + s["statuses"] + s["runs"])])
    # Until GitHub has merged it on trial, its workflow files cannot be read.
    tried = pr["mergeable"] is True
    if late := [m for m in missing if tried and seconds(last, s["now"]) >= m["grace"]]:
        return CANNOT, (
            f"{unstarted and unstarted + '; '}required, but not reported yet after "
            f"{late[0]['grace'] // 60} min in which nothing else ran: {names(late)}"
        )
    if missing:
        return None, names(missing)
    all_named = needed and not s["workflows"]
    if seconds(pr["updated"], s["now"]) < (SETTLE_S if runs and all_named else START_S):
        return None, "workflow runs that the last change to the pull request may still start"
    if not tried:
        return None, "GitHub to say whether it merges cleanly"
    covers = {only_some_files(text) for text in s["files"].values()} - {None}
    fine = covers == {True} and not needed and not s["workflows"]
    if unstarted and not all_named and not fine:
        return CANNOT, unstarted
    if all_named:
        return READY, f"{len(needed)} required checks passed, and nothing else failed or still runs"
    if not runs:
        reason = (
            "no workflow ran: each one only covers certain files"
            if s["active"]
            else "no test ran, as the repo has no workflow"
        )
        return READY, f"{reason}; {len(checks)} other checks passed"
    rule = "" if s["workflows"] else "; its base branch requires no check"
    return READY, f"all {len(runs)} workflow runs and {len(checks)} checks passed{rule}"


def look(gh, repo: str, number: int) -> tuple[str, int | None, str]:
    """One round: (head commit, exit code or None, why)."""
    pr = pull(gh, repo, number)
    now = parsedate_to_datetime(gh.date).isoformat()
    if why := ended(pr):
        code = CANNOT
    else:
        code, why = judge(snapshot(gh, repo, number, pr, now))
    if code is not None and pr["open"]:
        if pull(gh, repo, number) != pr:
            return pr["head"], None, "the pull request, which changed while it was read"
        if lags(gh, pr):
            return pr["head"], None, "the pull request to show the newest commit of its branch"
    return pr["head"], code, why


# --- the wait ---


def asked_to_wait(e: Exception) -> float:
    """Seconds GitHub asks for with a refusal."""
    headers = getattr(e, "headers", None) or {}
    after, reset = headers.get("Retry-After") or "", headers.get("X-RateLimit-Reset") or ""
    if after.isdecimal():
        return int(after)
    if headers.get("X-RateLimit-Remaining") == "0" and reset.isdecimal():
        return int(reset) - time.time() + 1
    return 0


def is_refusal(e: Exception) -> bool:
    """GitHub will not show it to this login: a 401, a 404, or a 403 that is no rate limit."""
    code = getattr(e, "code", None)
    limited = asked_to_wait(e) or "rate limit" in str(e).lower()
    return code in (401, 404) or (code == 403 and not limited)


def wait(
    gh, repo: str, number: int, every: float, limit: float, clock=time.monotonic, sleep=time.sleep
) -> tuple:
    """Rounds until there is an answer: (exit code, head commit or "", why)."""
    end = clock() + limit
    head, why, unread, refused = "", "a first answer from GitHub", 0, 0
    while True:
        asked = 0
        try:
            sha, code, now = look(gh, repo, number)
        except UNREAD as e:
            unread += 1
            refused = refused + 1 if is_refusal(e) else 0
            said = ci_watch.one_line(f"{type(e).__name__}: {e}", 200)
            asked = asked_to_wait(e)
            hold = max(min(every * 2**unread, BACKOFF_MAX_S), every, asked)
            event(
                logging.WARNING,
                "pr_wait.not_read",
                "GitHub not read; nothing decided",
                repo=repo,
                pr=number,
                error=said,
                next_s=round(hold),
            )
            if refused >= REFUSALS:
                return CANNOT, head, f"GitHub does not show it to this login ({said})"
            unsure = f" (GitHub could not be read: {said})"
        else:
            unread = refused = 0
            if code is not None:
                return code, sha, now
            if (sha, now) != (head, why):
                event(
                    logging.INFO,
                    "pr_wait.waiting",
                    "waiting",
                    repo=repo,
                    pr=number,
                    head=sha,
                    waiting_for=now,
                )
            head, why, hold, unsure = sha, now, every, ""
        left = max(end - clock(), 0)
        if not left or asked > left:  # else the last sleep is cut short, and one more read follows
            sleep(left)
            spent = f"{limit} s" if limit % 60 else f"{limit // 60} min"
            return LIMIT, head, f"after {spent}, still waiting for: {why}{unsure}"
        sleep(min(hold, left))


def login() -> str:
    """gh's token, or "" when it has none to give. A gh that hangs raises TimeoutExpired."""
    try:
        return subprocess.run(
            [GH, "auth", "token"], capture_output=True, text=True, timeout=GH_S
        ).stdout.strip()
    except OSError:
        return ""


SAY = {
    READY: "ready",
    FAILED: "failed",
    CANNOT: "cannot finish",
    LIMIT: "time limit",
    STOPPED: "stopped",
}


def main() -> int:
    ap = argparse.ArgumentParser(
        prog="fleet pr-wait",
        usage="fleet pr-wait N --repo OWNER/REPO",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("number", nargs="?", metavar="N", help="the pull request's number")
    ap.add_argument("--repo", metavar="OWNER/REPO", help="its repository")
    args = ap.parse_args()
    if not re.fullmatch(r"[1-9][0-9]{0,9}", args.number or ""):
        ap.error("N, the pull request's number, is missing or not a number")
    if not re.fullmatch(r"[A-Za-z0-9-]+/(?!\.\.?$)[A-Za-z0-9._-]+", args.repo or ""):
        ap.error("--repo OWNER/REPO is missing or not of that form")
    spans = []
    for name, default in (("FLEET_PR_WAIT_EVERY", "60"), ("FLEET_PR_WAIT_TIMEOUT", "3600")):
        said = os.environ.get(name) or default
        if not re.fullmatch(r"[1-9][0-9]{0,5}", said):
            ap.error(f"{name} is a number of seconds, not {said!r}")
        spans.append(int(said))
    every, limit = spans
    number = int(args.number)
    applog.setup("fleet", fleet_version(), file=ci_watch.STATE / "log/pr-wait.log", stderr=False)
    event(
        logging.INFO,
        "pr_wait.started",
        "wait started",
        repo=args.repo,
        pr=number,
        every_s=every,
        limit_s=limit,
    )
    head = ""
    try:
        if token := login():
            gh = ci_watch.GitHub(token, Path(os.devnull))  # its ETags live as long as this run
            code, head, why = wait(gh, args.repo, number, every, limit)
        else:
            code, why = CANNOT, "no GitHub login: run gh auth login"
    except KeyboardInterrupt:
        code, why = STOPPED, "Ctrl-C"
    except subprocess.TimeoutExpired:
        code, why = (
            CANNOT,
            f"gh gave no answer in {GH_S} s, so there is no token to ask GitHub with",
        )
    except Exception as e:  # noqa: BLE001 - Python would exit 1, which means a failed check here
        event(
            logging.ERROR,
            "pr_wait.broke",
            "the wait broke",
            repo=args.repo,
            pr=number,
            exc_info=True,
        )
        code, why = CANNOT, f"fleet pr-wait itself broke ({type(e).__name__}); see log/pr-wait.log"
    event(
        logging.INFO,
        "pr_wait.ended",
        SAY[code],
        repo=args.repo,
        pr=number,
        head=head,
        exit_code=code,
        why=why,
    )
    print(f"{SAY[code]}: {args.repo}#{number}{f' at {head}' if head else ''}: {why}")
    return code


if __name__ == "__main__":
    sys.exit(main())
