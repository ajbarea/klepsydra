"""fleet pr-wait N --repo OWNER/REPO: wait until a pull request's CI has its answer.

`gh pr checks N --watch` ends once the checks listed so far are done, and right after a push the
real jobs are not listed yet. This asks the base branch which checks it requires (its protection
and its rulesets), and one of those that is not listed yet is waited for. Every other check,
status and workflow run of the commit must finish and pass too. A commit with no run yet, or in a
repo that requires nothing, first gets 3 minutes (START_S) for its runs to appear.

It prints one line and exits
  0  ready: on the newest commit nothing failed and nothing still runs, required or not. The line
     has the whole commit id, for `gh pr merge --match-head-commit`. If the repo has no workflow,
     it says that no test ran
  1  failed: a check failed, required or not; the line names it, with a link. A required one ends
     the wait at once, another one once the rest is done
  2  the command was typed wrong
  3  cannot finish: conflicts, a draft, closed, no run started, a run that waits for approval or
     could not start, a required check that nothing will report, or GitHub cannot be asked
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

import argparse
import http.client
import logging
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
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
# How a workflow run ends that never ran a job: none of its checks will appear.
STUCK = {"action_required": "waits for approval", "startup_failure": "could not start"}
# What a new commit's workflow runs get to appear, and a required check once every run is done.
# They take seconds; GitHub names no limit.
START_S = 180
BACKOFF_MAX_S = 900
# Rounds in a row GitHub may refuse to show it: a pull request made just now can be one of them.
REFUSALS = 3
NAMED = 8  # checks one line names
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
    workflows, page = False, 1
    while True:
        rules = gh.get(
            f"/repos/{repo}/rules/branches/{branch}?per_page=100&page={page}",
            keep=lambda b: [(r["type"], r.get("parameters") or {}) for r in b],
        )
        for kind, given in rules:
            workflows |= kind == "workflows"
            if kind == "required_status_checks":
                needed |= {one(c["context"], c.get("integration_id")) for c in given[kind]}
        if len(rules) < 100:
            return needed, workflows
        page += 1


def checks_of(gh, repo: str, head: str) -> tuple[list[dict], list[dict]]:
    """The commit's checks (check runs and statuses) and its workflow runs, the newest of each:
    a re-run, or a second run of one workflow for one event, takes the place of the first. An
    older run that still goes is listed beside it, without its checks: they stop to count when it
    ends. A run that was skipped whole says nothing about the commit, so it replaces no other.
    The runs are read last, so a run that starts meanwhile still sets its older checks aside."""
    at = f"/repos/{repo}/commits/{head}"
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
            "done": c["completed_at"] or "",
            "url": c["html_url"],
        },
    )
    statuses = every_row(
        gh,
        f"{at}/status?",
        "statuses",
        lambda s: {
            "id": s["id"],
            "name": s["context"],
            "app": None,
            "suite": None,
            "status": "pending" if s["state"] == "pending" else "completed",
            "conclusion": s["state"],
            "url": s["target_url"],
        },
    )
    all_runs = every_row(
        gh,
        f"/repos/{repo}/actions/runs?head_sha={head}&",
        "workflow_runs",
        lambda r: {
            "id": r["id"],
            "name": r["name"] or "a workflow run",
            "of": (r["workflow_id"], r["event"]),
            "suite": r["check_suite_id"],
            "status": r["status"],
            "conclusion": r["conclusion"],
            "began": r.get("run_started_at") or r["created_at"],  # of its latest attempt
            "url": r["html_url"],
        },
    )
    in_turn = sorted(all_runs, key=lambda r: (r["conclusion"] != "skipped", r["began"], r["id"]))
    runs = {r["of"]: r for r in in_turn}
    by_suite = {r["suite"]: r for r in all_runs}
    newest = {("status", s["name"]): s for s in sorted(statuses, key=lambda s: s["id"])}
    for c in sorted(checks, key=lambda c: c["id"]):
        run = by_suite.get(c["suite"])
        if run and runs[run["of"]] is not run:
            continue
        # While a run is going, a check that ended before its latest attempt began may run again.
        again = run and run["status"] != "completed" and c["done"] < run["began"]
        if again and c["status"] == "completed":
            c = c | {"status": "of an earlier attempt"}
        newest[run["of"] if run else c["app"], c["name"]] = c
    counted = [r for r in in_turn if runs[r["of"]] is r or r["status"] != "completed"]
    return list(newest.values()), counted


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
    more = f"; and {len(said) - NAMED} more" if len(said) > NAMED else ""
    return "; ".join(said[:NAMED]) + more


def verdict(
    needed: set, workflows: bool, checks: list[dict], runs: list[dict], waited, has_workflow
) -> tuple:
    """(exit code, why), or (None, what is waited for). WAITED(going) gives two spans in seconds:
    since this commit was first seen here, and since nothing of it was going any more.
    HAS_WORKFLOW asks GitHub whether the repo has an active one."""

    def those(result: bool | None) -> list[dict]:
        """The checks that stand so, and the runs of which no check does: a job says more."""
        found = [c for c in checks if passed(c) is result]
        told = {c["suite"] for c in found}
        return found + [r for r in runs if passed(r) is result and r["suite"] not in told]

    must, missing = [], []
    for name, app in sorted(needed, key=str):
        named = [c for c in checks if c["name"] == name]
        # A status does not say which app set it, so it alone never meets a rule that names one.
        if not any(app in (None, c["app"]) for c in named):
            missing.append({"name": name, "status": "not listed yet", "url": None})
        must += [c for c in named if app is None or c["app"] in (None, app)]
    if bad := [c for c in must if passed(c) is False]:
        return FAILED, names(bad, link=True)
    going = those(None)
    seen_s, quiet_s = waited(bool(going))
    if going:
        return None, names(missing + going)
    bad = those(False)
    stuck = [r for r in bad if r["conclusion"] in STUCK and r in runs]
    if failed := [c for c in bad if c not in stuck]:
        # A ruleset's required workflows are not named, so one of these may be required after all.
        return FAILED, ("" if workflows else "not required: ") + names(failed, link=True)
    if stuck:
        how = STUCK[stuck[0]["conclusion"]]
        alike = [r for r in stuck if STUCK[r["conclusion"]] == how]
        return CANNOT, f"a workflow run {how}: {names(alike, link=True)}"
    if missing and quiet_s < START_S:
        return None, names(missing)
    all_named = needed and not workflows
    if seen_s < START_S and not (runs and all_named):
        return None, "workflow runs that may still appear"
    if not runs and (missing or not all_named) and has_workflow():
        lost = f"; required: {names(missing)}" if missing else ""
        return CANNOT, (
            f"GitHub started no workflow run for this commit in {seen_s / 60:.0f} min: it missed "
            f"the push, or no workflow is for these files{lost}"
        )
    if missing:
        return CANNOT, (
            f"required, but nothing will report it: {names(missing)}. Every workflow run has "
            "finished; its own may not be for these files"
        )
    if all_named:
        return READY, f"{len(needed)} required checks passed, and nothing else failed or still runs"
    if not runs:
        return READY, f"no test ran, as the repo has no workflow; {len(checks)} other checks passed"
    rule = "" if needed or workflows else "; its base branch requires no check"
    return READY, f"all {len(runs)} workflow runs and {len(checks)} checks passed{rule}"


def look(gh, repo: str, number: int, waited) -> tuple[str, int | None, str]:
    """One round: the head commit, then the verdict. WAITED(head, going): see verdict()."""
    pr = pull(gh, repo, number)
    head = pr["head"]
    if not pr["open"]:
        return head, CANNOT, "it is merged" if pr["merged"] else "it is closed"
    if pr["draft"]:
        return head, CANNOT, "it is a draft"
    if pr["mergeable"] is False:
        code, why = CANNOT, f"it conflicts with {pr['base']}, so GitHub does not run its tests"
    else:
        needed, workflows = required(gh, repo, pr["base"])
        checks, runs = checks_of(gh, repo, head)
        code, why = verdict(
            needed,
            workflows,
            checks,
            runs,
            lambda going: waited(head, going),
            lambda: ci_watch.workflow_ids(*repo.split("/"), gh),
        )
    if code == READY and pr["mergeable"] is not True:
        return head, None, "GitHub to say whether it merges cleanly"
    if code is not None and pull(gh, repo, number) != pr:
        return head, None, "the pull request, which changed while it was read"
    if code is not None and lags(gh, pr):
        return head, None, "the pull request to show the newest commit of its branch"
    return head, code, why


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
    head, since, quiet, why = "", 0.0, None, "a first answer from GitHub"
    unread = refused = 0

    def waited(sha: str, going: bool) -> tuple[float, float]:
        nonlocal head, since, quiet
        if sha != head:
            if head:
                event(
                    logging.INFO,
                    "pr_wait.new_commit",
                    "a new commit: the wait starts again",
                    repo=repo,
                    pr=number,
                    head=sha,
                    was=head,
                )
            head, since, quiet = sha, clock(), None
        quiet = None if going else clock() if quiet is None else quiet
        return clock() - since, 0 if quiet is None else clock() - quiet

    while True:
        try:
            sha, code, now = look(gh, repo, number, waited)
        except UNREAD as e:
            unread += 1
            refused = refused + 1 if is_refusal(e) else 0
            said = ci_watch.one_line(f"{type(e).__name__}: {e}", 200)
            hold = max(min(every * 2**unread, BACKOFF_MAX_S), every, asked_to_wait(e))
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
            if now != why:
                event(
                    logging.INFO,
                    "pr_wait.waiting",
                    "waiting",
                    repo=repo,
                    pr=number,
                    head=sha,
                    waiting_for=now,
                )
            why, hold, unsure = now, every, ""
        left = end - clock()
        if hold >= left:
            spent = f"{limit} s" if limit % 60 else f"{limit // 60} min"
            sleep(max(left, 0))
            return LIMIT, head, f"after {spent}, still waiting for: {why}{unsure}"
        sleep(hold)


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
