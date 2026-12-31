#!/usr/bin/env python3
"""Warn when a CI job came close to its time limit (#1281).

  python3 -I scripts/ci_job_times.py JOBS.json [WORKFLOW.yml...]

JOBS.json is what `gh api --paginate --slurp repos/OWNER/REPO/actions/runs/ID/jobs` prints. The limits are
the workflows' own `timeout-minutes` (default: ci.yml and browser.yml). A job past SHARE of its limit is
one `::warning::` line, which GitHub shows on the run and the pull request; the slowest five are listed.
It only tells: a job that is over its limit is already red. A job whose limit is not found is named.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from pathlib import Path

SHARE = 0.8
FLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"
JOB = re.compile(r"^  ([A-Za-z0-9_-]+):\s*(?:#.*)?$")
KEY = re.compile(r"^    (name|timeout-minutes|uses):\s*(.+?)\s*$")
EXPR = re.compile(r"\$\{\{.*?\}\}")


def limits(text: str) -> list[tuple[re.Pattern, int]]:
    """Each job with a limit: what its name reads as (an expression is any text) and its minutes."""
    out, job = [], None
    jobs = text.split("\njobs:\n", 1)[1] if "\njobs:\n" in text else ""
    for line in [*jobs.splitlines(), "  end:"]:
        if start := JOB.match(line):
            if job and job.get("timeout-minutes", "").isdigit():
                name = job.get("name", job["id"]).strip("'\"")
                read = ".+".join(re.escape(part) for part in EXPR.split(name))
                # A called workflow's jobs read "CALLER / NAME".
                out.append((re.compile(rf"(?:.+ / )?{read}"), int(job["timeout-minutes"])))
            job = {"id": start[1]}
        elif job is not None and (key := KEY.match(line)):
            job[key[1]] = key[2].split(" #")[0].strip()
    return out


def minutes(job: dict) -> float | None:
    """How long a job that ran took; None for one that is skipped or still runs."""
    if job.get("conclusion") in (None, "skipped") or not job.get("started_at") or not job.get("completed_at"):
        return None
    began, ended = (datetime.fromisoformat(job[k].replace("Z", "+00:00")) for k in ("started_at", "completed_at"))
    return (ended - began).total_seconds() / 60


def report(jobs: list[dict], known: list[tuple[re.Pattern, int]]) -> list[str]:
    timed = sorted(((took, job["name"]) for job in jobs if (took := minutes(job)) is not None), reverse=True)
    lines, unknown = [], []
    for took, name in timed:
        limit = next((most for read, most in known if read.fullmatch(name)), None)
        if limit is None:
            unknown.append(name)
        elif took > SHARE * limit:
            lines.append(f"::warning::{name} took {took:.0f} of its {limit} minutes: make it faster or split it before it is stopped")
    lines += [f"{took:6.1f} min  {name}" for took, name in timed[:5]]
    if unknown:
        lines.append(f"no time limit found for: {', '.join(sorted(unknown))}")
    return lines


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    pages = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    jobs = [job for page in pages for job in page["jobs"]]
    flows = [Path(p) for p in argv[1:]] or [FLOWS / "ci.yml", FLOWS / "browser.yml"]
    known = [row for flow in flows for row in limits(flow.read_text(encoding="utf-8"))]
    print("\n".join(report(jobs, known)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
