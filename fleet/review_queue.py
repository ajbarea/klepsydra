#!/usr/bin/env python3
"""The fleet's review queue on GitHub (#618): open PRs per engine across the active sisters.

    review_queue.py cap        JSON: the free-engine PRs waiting for review and the cap;
                               exit 0 under the cap, 3 at or over it, 4 when GitHub cannot be read
    review_queue.py report     JSON: per engine, open PRs, median age and review rounds
    review_queue.py unlabelled JSON: github_user's open PRs opened since LABELS_SINCE
                               with no engine:<x> label
    review_queue.py labels     create the missing engine:<x> labels in every active sister

Sisters are the `status = "active"` entries of ~/.claude/techne.toml
(FLEET_TECHNE_TOML); each is `<github_user>/<name>`, or its `repo = "owner/name"`.
One GraphQL call reads every sister; a good read is cached for FLEET_REVIEW_CAP_TTL
seconds (default 120) in $FLEET_STATE/review-queue-<mode>.json, a failed one never.
A PR is the fleet's when it carries an engine:<x> label, whoever opened it (a cloud
Copilot agent opens as itself), or when github_user opened it; Dependabot and outside
contributors never count. It counts against the cap when any of its engine labels is
a free engine's, so a free-engine PR an Opus session took over still waits. A draft
counts too. FLEET_REVIEW_CAP sets the cap (default 10).
"""

from __future__ import annotations

import json
import os
import re
import statistics
import subprocess
import sys
import time
import tomllib
from datetime import datetime, timezone
from pathlib import Path

ENGINES = ("agy", "copilot", "opus", "sonnet")
FREE = ("agy", "copilot")
# Okabe-Ito colours (colour-blind safe), one per engine.
COLOURS = {"agy": "0072B2", "copilot": "009E73", "opus": "E69F00", "sonnet": "CC79A7"}
LABEL_DESC = "PR opened by a fleet lane on {} (klepsydra#618)"
# A review verdict comment's first line, as the fleet's reviewers write them:
# "Round 2 ...", "R3: ...", "Independent review ...", "Opus review ...",
# "Review round 1", "Holding this one ...", "**Not clean: ...", "Clean at abc123".
# A first pass by a free engine is not an Opus round.
VERDICT = re.compile(
    r"^[\W_]*(round[- ]?\d+|r\d+\b|independent review|opus review|review round"
    r"|re-?review|holding this one|not clean|clean\b(?!\s+up))",
    re.I,
)
NOT_OPUS = re.compile(r"first[- ]pass|by (agy|copilot)\b", re.I)
ROUND_NO = re.compile(r"\bround[- ]?(\d+)\b", re.I)
# The engine-label rule's first day: an older PR's engine is not on record,
# so `unlabelled` (and fleet doctor) asks a label only of PRs opened since.
LABELS_SINCE = "2026-12-01T00:00:00Z"
# The cache's row shape; a cache of another shape is read again.
CACHE_V = 2


def fail(msg: str, code: int = 4) -> None:
    print(json.dumps({"error": msg}))
    sys.exit(code)


def sisters(team: bool = True) -> tuple[str, list[str]]:
    """github_user and the active sisters; team=False leaves out `kind = "team"` ones."""
    path = Path(
        os.environ.get("FLEET_TECHNE_TOML") or Path.home() / ".claude/techne.toml"
    )
    try:
        conf = tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError) as e:
        fail(f"cannot read the sister list {path}: {e}")
    user = conf.get("github_user")
    if not isinstance(user, str) or not re.fullmatch(r"[A-Za-z0-9-]+", user):
        fail(f"no github_user in {path}")
    repos = []
    for s in conf.get("sisters", []):
        if s.get("status") != "active" or (not team and s.get("kind") == "team"):
            continue
        repo = s.get("repo") or f"{user}/{s.get('name', '')}"
        if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", repo):
            fail(f"bad sister entry in {path}: {repo!r}")
        repos.append(repo)
    if not repos:
        fail(f"no active sisters in {path}")
    return user, repos


def query(repos: list[str], full: bool) -> str:
    extra = (
        " comments(last:60){nodes{body}} reviews(last:30){nodes{body}}" if full else ""
    )
    parts = []
    for i, repo in enumerate(repos):
        owner, name = repo.split("/")
        parts.append(
            f'r{i}: repository(owner:"{owner}",name:"{name}"){{nameWithOwner '
            "pullRequests(states:OPEN,first:100){pageInfo{hasNextPage} nodes{"
            "number title url createdAt isDraft author{login} labels(first:30){nodes{name}}"
            f"{extra}}}}}}}"
        )
    return "query{" + " ".join(parts) + "}"


def read(mode: str) -> dict:
    """Every active sister's open PRs, from the cache when fresh."""
    full = mode == "report"
    state = Path(
        os.environ.get("FLEET_STATE") or Path.home() / ".local/state/fleet-orchestrator"
    )
    cache = state / f"review-queue-{'full' if full else 'lite'}.json"
    try:
        ttl = int(os.environ.get("FLEET_REVIEW_CAP_TTL", "120"))
        gh_timeout = int(os.environ.get("FLEET_REVIEW_CAP_TIMEOUT", "30"))
    except ValueError:
        fail("FLEET_REVIEW_CAP_TTL or FLEET_REVIEW_CAP_TIMEOUT is not a number")
    user, repos = sisters()
    try:
        if 0 <= time.time() - cache.stat().st_mtime < ttl:
            data = json.loads(cache.read_text())
            if data.get("v") == CACHE_V and data.get("repos_asked") == repos:
                data["source"] = "cache"
                return data
    except (OSError, ValueError):
        pass
    try:
        p = subprocess.run(
            [
                os.environ.get("FLEET_GH", "gh"),
                "api",
                "graphql",
                "-f",
                f"query={query(repos, full)}",
            ],
            capture_output=True,
            text=True,
            timeout=gh_timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        fail(f"GitHub cannot be read: {e}")
    try:
        body = json.loads(p.stdout)
    except ValueError:
        fail(
            f"GitHub cannot be read: gh exit {p.returncode}: {(p.stderr or p.stdout).strip()[:300]}"
        )
    res = body.get("data") or {}
    errors = body.get("errors") or []
    # A sister with no GitHub repo (local only) is skipped; any other error fails closed.
    missing = {
        e["path"][0] for e in errors if e.get("type") == "NOT_FOUND" and e.get("path")
    }
    other = [e.get("message", "?") for e in errors if e.get("type") != "NOT_FOUND"]
    if other or not res or (p.returncode and not errors):
        fail(
            f"GitHub cannot be read: {'; '.join(other) or (p.stderr or '').strip()[:300] or f'gh exit {p.returncode}'}"
        )
    prs, skipped = [], []
    now = datetime.now(timezone.utc)
    for i, repo in enumerate(repos):
        node = res.get(f"r{i}")
        if node is None:
            if f"r{i}" in missing:
                skipped.append(repo)
                continue
            fail(f"GitHub cannot be read: no answer for {repo}")
        conn = node["pullRequests"]
        if conn["pageInfo"]["hasNextPage"]:
            fail(f"{repo} has over 100 open PRs; the queue cannot be counted")
        for pr in conn["nodes"]:
            # Only the four engine labels: an unknown engine:<x> names no engine.
            engines = sorted(
                {
                    n["name"].lower()[len("engine:") :]
                    for n in pr["labels"]["nodes"]
                    if n["name"].lower().startswith("engine:")
                }
                & set(ENGINES)
            )
            if not engines and ((pr.get("author") or {}).get("login") or "") != user:
                continue
            created = datetime.fromisoformat(pr["createdAt"].replace("Z", "+00:00"))
            row = {
                "repo": repo.split("/")[1],
                "number": pr["number"],
                "title": pr["title"],
                "url": pr["url"],
                "draft": pr["isDraft"],
                "engine": engines[0]
                if len(engines) == 1
                else ("mixed" if engines else ""),
                "free": any(e in FREE for e in engines),
                "created_at": pr["createdAt"],
                "age_days": round((now - created).total_seconds() / 86400, 1),
            }
            if full:
                row["rounds"] = rounds(
                    [n["body"] for n in pr["comments"]["nodes"]]
                    + [n["body"] for n in pr["reviews"]["nodes"]]
                )
            prs.append(row)
    # Every sister unseen is a token that sees none of them, not an empty queue.
    if len(skipped) == len(repos):
        fail(f"GitHub cannot be read: no active sister answered ({', '.join(skipped)})")
    data = {
        "v": CACHE_V,
        "repos_asked": repos,
        "skipped": skipped,
        "prs": prs,
        "read_at": now.isoformat(),
    }
    tmp = cache.with_suffix(f".tmp{os.getpid()}")
    try:
        state.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(data))
        tmp.replace(cache)
    except OSError:
        tmp.unlink(missing_ok=True)
    data["source"] = "github"
    return data


def rounds(bodies: list[str]) -> int:
    """Opus review rounds on a PR: its verdict comments, or the highest "Round N" they name."""
    n, top = 0, 0
    for b in bodies:
        first = (b or "").strip().split("\n", 1)[0]
        if not VERDICT.match(first) or NOT_OPUS.search(first):
            continue
        n += 1
        # A round past 20 is a typo or another number, not a review round.
        top = max([top] + [int(m) for m in ROUND_NO.findall(b) if int(m) <= 20])
    return max(n, top)


def cap() -> None:
    try:
        limit = int(os.environ.get("FLEET_REVIEW_CAP", "10"))
    except ValueError:
        fail("FLEET_REVIEW_CAP is not a number")
    data = read("cap")
    free = sorted((p for p in data["prs"] if p["free"]), key=lambda p: -p["age_days"])
    over = len(free) >= limit
    print(
        json.dumps(
            {
                "count": len(free),
                "cap": limit,
                "refuse": over,
                "source": data["source"],
                "skipped": data["skipped"],
                "prs": free,
            }
        )
    )
    sys.exit(3 if over else 0)


def report() -> None:
    data = read("report")
    out = []
    for e in ENGINES + ("", "mixed"):
        rows = [p for p in data["prs"] if p["engine"] == e]
        if not rows:
            continue
        r = [p["rounds"] for p in rows]
        out.append(
            {
                "engine": e or "unlabelled",
                "open": len(rows),
                "median_age_days": round(
                    statistics.median(p["age_days"] for p in rows), 1
                ),
                "rounds_total": sum(r),
                "rounds_mean": round(sum(r) / len(rows), 2),
                "prs": [f"{p['repo']}#{p['number']}" for p in rows],
            }
        )
    print(
        json.dumps(
            {"engines": out, "source": data["source"], "skipped": data["skipped"]}
        )
    )


def unlabelled() -> None:
    data = read("cap")
    # A team repo's labels are its team's: no fleet label is asked of its PRs.
    solo = {r.split("/")[1]: r for r in sisters(team=False)[1]}
    rows = [
        p | {"slug": solo[p["repo"]]}
        for p in data["prs"]
        if p["engine"] == "" and p["created_at"] >= LABELS_SINCE and p["repo"] in solo
    ]
    print(
        json.dumps({"prs": rows, "source": data["source"], "skipped": data["skipped"]})
    )


def labels() -> None:
    gh = os.environ.get("FLEET_GH", "gh")
    # A team repo's labels are its team's to change, not the fleet's.
    _, repos = sisters(team=False)
    made, failed = [], []
    for repo in repos:
        p = subprocess.run(
            [
                gh,
                "label",
                "list",
                "-R",
                repo,
                "--search",
                "engine:",
                "--json",
                "name",
                "--limit",
                "100",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if p.returncode:
            failed.append(repo)
            continue
        # GitHub's label names ignore case: Engine:Agy is engine:agy.
        have = {x["name"].lower() for x in json.loads(p.stdout or "[]")}
        for e in ENGINES:
            if f"engine:{e}" in have:
                continue
            q = subprocess.run(
                [
                    gh,
                    "label",
                    "create",
                    f"engine:{e}",
                    "-R",
                    repo,
                    "--color",
                    COLOURS[e],
                    "--description",
                    LABEL_DESC.format(e),
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            (failed if q.returncode else made).append(f"{repo} engine:{e}")
    print(json.dumps({"created": made, "failed": failed}))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    modes = {"cap": cap, "report": report, "unlabelled": unlabelled, "labels": labels}
    if len(sys.argv) != 2 or sys.argv[1] not in modes:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    modes[sys.argv[1]]()
