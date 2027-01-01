"""Tests for ci_watch.py with a fake GitHub. Run: python3 -I fleet/test_ci_watch.py"""

import atexit
import http.server
import json
import re
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "tests"))
import isolate  # noqa: E402

isolate.here()  # before anything reads a default: never this machine's own fleet
TMP = Path(tempfile.mkdtemp())
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
os.environ |= {
    "FLEET_STATE": str(TMP / "state"),
    "KLEPSYDRA_DIR": str(TMP / "k"),
    "FLEET_QUEUE": str(TMP / "q.md"),
    "FLEET_BRIEFING": str(TMP / "briefing"),
    "FLEET_BOOT_ID": str(TMP / "boot"),
}
(TMP / "k").mkdir()
(TMP / "briefing").mkdir()
sys.path.insert(0, str(HERE))
import ci_watch  # noqa: E402

# This branch's matcher, not the installed one.
ci_watch.INSTALLED_GUARD = HERE / "guard" / "fleet_guard.py"


def run(
    i,
    workflow=1,
    branch="main",
    sha="m",
    conclusion="failure",
    at="2026-10-28T10:00:00Z",
    actor="ajbarea",
    status="completed",
):
    return {
        "id": i,
        "name": f"wf{workflow}",
        "workflow_id": workflow,
        "head_branch": branch,
        "head_sha": sha,
        "status": status,
        "conclusion": conclusion,
        "created_at": at,
        "updated_at": at,
        "html_url": f"https://github.com/o/r/actions/runs/{i}",
        "actor": {"login": actor},
        "head_repository": {"full_name": "o/r"},
    }


def pr(n, sha, login="ajbarea", branch=None, created=None, fork=False):
    return {
        "number": n,
        "head": {
            "sha": sha,
            "ref": branch or f"feat/{n}",
            "repo": {"full_name": "someone/r" if fork else "o/r"},
        },
        "base": {"repo": {"full_name": "o/r"}},
        "user": {"login": login},
        "created_at": created,
    }


class Fake:
    """GitHub's raw answers, filtered by the query as the API would."""

    def __init__(
        self,
        runs,
        pulls=(),
        jobs=None,
        broken=(),
        full_name=None,
        workflows=(1, 2, 3),
        open_issues_count=5,
        comments=None,
        items=(),
    ):
        self.runs, self.pulls = list(runs), list(pulls)
        self.items = list(items)  # what the issue list holds, PRs too
        self.full_name, self.workflows = full_name, workflows
        self.open_issues_count = open_issues_count
        self.comments = comments or {}
        self.jobs = jobs or {
            "jobs": [
                {
                    "name": "test",
                    "conclusion": "failure",
                    "steps": [{"name": "pytest", "conclusion": "failure"}],
                }
            ]
        }
        self.broken = broken
        self.calls = []

    def get(self, path, keep=None):
        self.calls.append(path)
        for b in self.broken:
            if b in path:
                err = ci_watch.urllib.error.HTTPError(
                    path, 403, "rate limited", {}, None
                )
                err.close()  # as the real get() leaves it: no open response
                raise err
        url = urllib.parse.urlparse(path)
        q = dict(urllib.parse.parse_qsl(url.query))
        if url.path.endswith("/jobs"):
            body = self.jobs
        elif m := re.search(r"/issues/(\d+)/comments$", url.path):
            body = self.comments.get(int(m.group(1)), [])
        elif url.path.endswith("/issues"):
            size, page = int(q["per_page"]), int(q.get("page", "1"))
            listed = sorted(self.items, key=lambda i: i["updated_at"], reverse=True)
            body = listed[(page - 1) * size : page * size]
        elif re.search(r"/pulls/\d+$", url.path):
            n = int(url.path.rsplit("/", 1)[1])
            body = pr(n, "x", fork=n in getattr(self, "forks", ())) | {
                "merged_at": getattr(self, "merged", {}).get(n)
            }
        elif url.path.endswith("/pulls"):
            page = int(q.get("page", "1"))
            start = (page - 1) * ci_watch.PULLS_PER_PAGE
            body = self.pulls[start : start + ci_watch.PULLS_PER_PAGE]
        elif url.path.endswith("/actions/workflows"):
            body = {"workflows": [{"id": w, "state": "active"} for w in self.workflows]}
        elif url.path.endswith("/actions/runs"):
            rs = [
                r
                for r in self.runs
                if q.get("branch") in (None, r["head_branch"])
                and q.get("head_sha") in (None, r["head_sha"])
            ]
            body = {"workflow_runs": rs}
        else:
            body = {
                "default_branch": "main",
                "full_name": self.full_name or url.path.removeprefix("/repos/"),
                "open_issues_count": self.open_issues_count,
            }
        return keep(body) if keep else body


def ago(hours):
    """GitHub's time stamp for HOURS ago."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - hours * 3600))


def item(n, opened, closed=None, merged=None, pull=False, updated=None, state=None):
    """An entry of GitHub's issue list; each time is hours ago."""
    times = [t for t in (opened, closed, merged) if t is not None]
    row = {
        "number": n,
        "state": state or ("open" if closed is None else "closed"),
        "created_at": ago(opened),
        "closed_at": None if closed is None else ago(closed),
        "updated_at": ago(min(times) if updated is None else updated),
    }
    if pull:
        row["pull_request"] = {"merged_at": None if merged is None else ago(merged)}
    return row


def merge(n, hours, title="The list opens in a moment", body=None, bot=False, **kw):
    """A PR merged HOURS ago, as GitHub's issue list has it."""
    return item(n, 300, closed=hours, merged=hours, pull=True, **kw) | {
        "title": title,
        "body": body,
        "user": {"type": "Bot" if bot else "User"},
    }


def flow(*counts):
    return dict(zip(("issues_opened", "issues_closed", "prs_opened", "prs_merged", "prs_closed"), counts))


def fresh(env, expr):
    """ci_watch.py's settings in a fresh interpreter under ENV alone (#531)."""
    code = f"import sys; sys.path.insert(0, {str(HERE)!r}); import ci_watch; print(ci_watch.{expr})"
    keep = {
        k: v
        for k, v in os.environ.items()
        if k not in ("FLEET_BRIEFING", "FLEET_QUEUE", "BRIEFING_DIR", "FLEET_WINDOWS_HOME")
    }
    return subprocess.run(
        [sys.executable, "-I", "-c", code],
        env=keep | env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


class Briefing(unittest.TestCase):
    def test_needs_you_follows_the_briefing_folder_lib_sh_resolves(self):
        self.assertEqual(fresh({"FLEET_BRIEFING": "/b"}, "QUEUE"), "/b/needs-you.md")

    def test_fleet_queue_still_wins(self):
        self.assertEqual(
            fresh({"FLEET_BRIEFING": "/b", "FLEET_QUEUE": "/q.md"}, "QUEUE"), "/q.md"
        )

    def test_queue_backlog_uses_the_briefing_folder(self):
        self.assertEqual(
            fresh({"FLEET_BRIEFING": "/b"}, "BACKLOG_QUEUE"), "/b/queue.md"
        )

    def test_a_bare_run_keeps_the_wsl_default(self):
        self.assertEqual(
            fresh({}, "QUEUE"), "/mnt/c/Users/ajbar/fleet-briefing/needs-you.md"
        )
        self.assertEqual(
            fresh({"FLEET_BRIEFING": ""}, "QUEUE"),
            "/mnt/c/Users/ajbar/fleet-briefing/needs-you.md",
        )


class Counts(unittest.TestCase):
    def ids(self, gh):
        return sorted(r["id"] for r in ci_watch.runs_that_count("o", "r", gh)[0])

    def test_a_later_green_run_clears_a_red_one(self):
        self.assertEqual(
            self.ids(
                Fake([run(1), run(2, conclusion="success", at="2026-10-28T11:00:00Z")])
            ),
            [2],
        )

    def test_a_cancelled_skipped_or_neutral_run_decides_nothing(self):
        for c in ("cancelled", "skipped", "neutral"):
            self.assertEqual(
                self.ids(
                    Fake([run(1), run(2, conclusion=c, at="2026-10-28T11:00:00Z")])
                ),
                [1],
                c,
            )

    def test_only_the_default_branch_and_open_pr_heads_count(self):
        gh = Fake(
            [
                run(1, branch="feature", sha="f"),
                run(2, branch="pr-branch", sha="p"),
                run(3, workflow=2),
            ],
            pulls=[pr(7, "p")],
        )
        self.assertEqual(
            self.ids(gh), [2, 3], "a branch with no open PR is not watched"
        )

    def test_each_branch_and_head_is_asked_for_so_nothing_pages_out(self):
        gh = Fake([run(1)], pulls=[pr(7, "p"), pr(8, "q")])
        ci_watch.runs_that_count("o", "r", gh)
        self.assertIn(
            "/repos/o/r/actions/runs?branch=main&status=completed&per_page=100",
            gh.calls,
        )
        self.assertIn("/repos/o/r/actions/runs?head_sha=p&per_page=50", gh.calls)
        self.assertIn("/repos/o/r/actions/runs?head_sha=q&per_page=50", gh.calls)

    def test_a_fork_pr_branch_named_main_is_not_the_default_branch(self):
        fork = run(4, sha="x") | {"head_repository": {"full_name": "someone/r"}}
        self.assertEqual(self.ids(Fake([fork])), [])

    def test_open_issues_subtracts_the_open_prs_from_the_repo_total(self):
        backlog = ci_watch.runs_that_count(
            "o", "r", Fake([], pulls=[pr(7, "p"), pr(8, "q")], open_issues_count=9)
        )[3]
        self.assertEqual(backlog, {"issues": 7, "prs": 2, "full_name": "o/r"})

    def test_issue_count_does_not_go_negative_if_the_repo_read_races(self):
        backlog = ci_watch.runs_that_count(
            "o", "r", Fake([], pulls=[pr(7, "p"), pr(8, "q")], open_issues_count=1)
        )[3]
        self.assertEqual(backlog, {"issues": 0, "prs": 2, "full_name": "o/r"})

    def test_open_pr_list_paginates_before_subtracting_issue_count(self):
        pulls = [pr(number, f"sha-{number}") for number in range(120)]
        gh = Fake([], pulls=pulls, open_issues_count=150)

        backlog = ci_watch.runs_that_count("o", "r", gh)[3]

        self.assertEqual(backlog, {"issues": 30, "prs": 120, "full_name": "o/r"})
        self.assertIn("/repos/o/r/pulls?state=open&per_page=100&page=2", gh.calls)

    def test_a_transferred_repo_is_named_under_its_new_owner(self):
        gh = Fake([], full_name="lab/r")
        self.assertEqual(
            ci_watch.runs_that_count("o", "r", gh)[3]["full_name"], "lab/r"
        )

    def test_old_repo_metadata_cache_is_refetched_for_the_issue_count(self):
        gh = Fake([], open_issues_count=7)
        gh.cache = {
            "/repos/o/r": {
                "etag": '"old"',
                "body": {"default_branch": "main", "full_name": "o/r"},
            }
        }

        ci_watch.runs_that_count("o", "r", gh)

        self.assertNotIn("/repos/o/r", gh.cache)


class Backlog(unittest.TestCase):
    def test_counts_top_level_hyphenated_and_numbered_items_only(self):
        path = TMP / "briefing" / "queue.md"
        path.write_text(
            "- 📋 one\n"
            "  - 📋 nested\n"
            "1. 📋 two\n"
            "  2. 📋 nested\n"
            "- ✅ done\n"
            "2. ✅ completed\n"
            "- 📋 three\n"
        )
        self.assertEqual(ci_watch.count_briefing_items(path), 3)

    def test_invalid_encoding_briefing_file_is_unreadable(self):
        path = TMP / "briefing" / "invalid-queue.md"
        path.write_bytes(b"- \xff\n")

        with self.assertLogs(ci_watch.log, "WARNING") as logs:
            count = ci_watch.count_briefing_items(path)

        self.assertIsNone(count)
        self.assertIn(
            "backlog file not read", [record.getMessage() for record in logs.records]
        )

    def test_a_day_log_that_cannot_be_written_is_logged(self):
        with tempfile.TemporaryDirectory() as tmp:
            day = time.strftime("%Y-%m-%d", time.gmtime(1700000000))
            (Path(tmp) / "history" / f"ci-{day}.jsonl").mkdir(parents=True)
            with (
                mock.patch.object(ci_watch, "KLEPSYDRA_DIR", Path(tmp)),
                self.assertLogs(ci_watch.log, "WARNING") as logs,
            ):
                ci_watch.day_log("pr_opened", "one", "main", at=1700000000)
        self.assertEqual(logs.records[0].event, "ci.day_log_not_written")

    def test_invalid_history_encoding_is_logged_and_rebuilt_without_a_trend(self):
        now = 1_800_000_000
        path = TMP / "backlog-invalid-encoding.jsonl"
        path.write_bytes(b'{"ts":\xff}\n')
        current = {"issues": 7, "prs": 4, "queue": 3, "yours": 1}

        with self.assertLogs(ci_watch.log, "WARNING") as logs:
            changes = ci_watch.record_backlog_history(path, current, now)

        self.assertIn(
            "backlog history line skipped",
            [record.getMessage() for record in logs.records],
        )
        self.assertEqual(
            changes,
            {key: None for key in ("issues", "prs", "queue", "yours", "window_s")},
        )
        rows = [
            json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
        ]
        self.assertEqual(rows, [{"ts": now} | current])

        changes = ci_watch.record_backlog_history(
            path, {"issues": 8, "prs": 5, "queue": 4, "yours": 2}, now + 86460
        )
        self.assertEqual(
            changes,
            {"issues": 1, "prs": 1, "queue": 1, "yours": 1, "window_s": 86460},
        )

    def test_history_computes_24h_change_and_keeps_older_samples_under_the_cap(self):
        now = 1_800_000_000
        path = TMP / "backlog.jsonl"
        old = {
            "ts": now - 91 * 86400,
            "issues": 99,
            "prs": 99,
            "queue": 99,
            "yours": 99,
        }
        before = {"ts": now - 86400 - 60, "issues": 5, "prs": 2, "queue": 4, "yours": 3}
        path.write_text(f"{json.dumps(old)}\n{json.dumps(before)}\n")
        current = {"issues": 7, "prs": 4, "queue": 3, "yours": 1}

        changes = ci_watch.record_backlog_history(path, current, now)

        self.assertEqual(
            changes,
            {"issues": 2, "prs": 2, "queue": -1, "yours": -2, "window_s": 86460},
        )
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        self.assertEqual([row["ts"] for row in rows], [old["ts"], before["ts"], now])
        self.assertEqual(
            {key: rows[-1][key] for key in current},
            current,
        )

    def test_each_repo_gets_its_own_change_from_the_sample_a_day_ago(self):
        now = 1_800_000_000
        path = TMP / "backlog-by-repo.jsonl"
        totals = {"issues": 9, "prs": 3, "queue": 1, "yours": 1}
        samples = [
            {"ts": now - 3 * 86400, "repos": {"a": [1, 1]}},
            {"ts": now - 86400 - 60, "repos": {"a": [9, 1], "b": [0], "c": 4}},
            {"ts": now - 7200, "repos": {"a": [7, 7]}},
        ]
        path.write_text("".join(json.dumps(totals | s) + "\n" for s in samples))
        rows = [
            {"repo": "a", "issues": 7, "prs": 3},
            {"repo": "b", "issues": 2, "prs": 0},
            {"repo": "new", "issues": 0, "prs": 0},
        ]
        backlog = totals | {"repos": [dict(row) for row in rows]}

        changes = ci_watch.record_backlog_history(path, backlog, now)

        self.assertEqual(
            backlog["repos"],
            [rows[0] | {"issues_change": -2, "prs_change": 2}, *rows[1:]],
            "a damaged or missing older count gives no change",
        )
        self.assertNotIn("repos", changes)
        kept = [json.loads(line) for line in path.read_text().splitlines()]
        self.assertEqual(
            [row.get("repos") for row in kept],
            [
                None,
                {"a": [9, 1]},
                {"a": [7, 7]},
                {"a": [7, 3], "b": [2, 0], "new": [0, 0]},
            ],
            "a sample past any trend keeps its totals only",
        )

    def test_a_sample_a_little_over_a_day_old_still_gives_the_trend(self):
        # Samples land a little over an hour apart (a pass every POLL_S plus
        # the repos' read time), so the one nearest a day ago can be over 25 h old.
        now = 1_800_000_000
        path = TMP / "backlog-late-sample.jsonl"
        before = {
            "ts": now - 86400 - 3650,
            "issues": 5,
            "prs": 2,
            "queue": 4,
            "yours": 3,
        }
        path.write_text(json.dumps(before) + "\n")

        changes = ci_watch.record_backlog_history(
            path, {"issues": 6, "prs": 2, "queue": 3, "yours": 3}, now
        )

        self.assertEqual(
            changes,
            {"issues": 1, "prs": 0, "queue": -1, "yours": 0, "window_s": 90050},
        )

    def test_history_does_not_use_a_month_old_sample_as_a_24h_trend(self):
        now = 1_800_000_000
        path = TMP / "backlog-stale-trend.jsonl"
        old = {
            "ts": now - 30 * 86400,
            "issues": 5,
            "prs": 2,
            "queue": 4,
            "yours": 3,
        }
        original = json.dumps(old) + "\n"
        path.write_text(original)

        changes = ci_watch.record_backlog_history(
            path,
            {"issues": 15, "prs": 7, "queue": None, "yours": None},
            now,
        )

        self.assertEqual(
            changes,
            {key: None for key in ("issues", "prs", "queue", "yours", "window_s")},
        )
        self.assertEqual(path.read_text(), original)

    def test_history_adds_at_most_one_sample_per_hour(self):
        now = 1_800_000_000
        path = TMP / "backlog-hourly.jsonl"
        prior = {"ts": now - 1800, "issues": 1, "prs": 2, "queue": 3, "yours": 4}
        path.write_text(f"{json.dumps(prior)}\n")

        ci_watch.record_backlog_history(
            path, {"issues": 2, "prs": 3, "queue": 4, "yours": 5}, now
        )

        self.assertEqual(len(path.read_text().splitlines()), 1)

    def test_partial_history_is_not_saved_or_used_after_repo_recovery(self):
        now = 1_800_000_000
        path = TMP / "backlog-partial.jsonl"
        baseline = {
            "ts": now - 24 * 3600 - 60,
            "issues": 5,
            "prs": 2,
            "queue": 4,
            "yours": 3,
        }
        original = json.dumps(baseline) + "\n"
        path.write_text(original)

        changes = ci_watch.record_backlog_history(
            path,
            {"issues": 8, "prs": 0, "queue": 7, "yours": 8},
            now,
            complete=False,
        )
        self.assertEqual(
            changes,
            {key: None for key in ("issues", "prs", "queue", "yours", "window_s")},
        )
        self.assertEqual(path.read_text(), original)

        recovered = {"issues": 12, "prs": 6, "queue": 8, "yours": 10}
        changes = ci_watch.record_backlog_history(path, recovered, now + 60)

        self.assertEqual(
            changes,
            {"issues": 7, "prs": 4, "queue": 4, "yours": 7, "window_s": 86520},
        )

    def test_unread_briefing_file_makes_the_sample_incomplete(self):
        now = 1_800_000_000
        path = TMP / "backlog-briefing-incomplete.jsonl"
        baseline = {
            "ts": now - 86460,
            "issues": 5,
            "prs": 2,
            "queue": 4,
            "yours": 3,
        }
        original = json.dumps(baseline) + "\n"
        path.write_text(original)
        backlog = {
            "unread": 0,
            "issues": 7,
            "prs": 4,
            "queue": ci_watch.count_briefing_items(TMP / "missing-queue.md"),
            "yours": 1,
        }

        complete = ci_watch.backlog_is_complete(backlog)
        changes = ci_watch.record_backlog_history(path, backlog, now, complete=complete)

        self.assertFalse(complete)
        self.assertEqual(
            changes,
            {key: None for key in ("issues", "prs", "queue", "yours", "window_s")},
        )
        self.assertEqual(path.read_text(), original)

    def test_a_future_history_sample_does_not_suppress_new_samples(self):
        now = 1_800_000_000
        path = TMP / "backlog-future.jsonl"
        future = {"ts": now + 86400, "issues": 1, "prs": 2, "queue": 3, "yours": 4}
        path.write_text(f"{json.dumps(future)}\n")

        ci_watch.record_backlog_history(
            path, {"issues": 2, "prs": 3, "queue": 4, "yours": 5}, now
        )

        rows = [json.loads(line) for line in path.read_text().splitlines()]
        # A day ahead: written by a clock that ran ahead, so it goes.
        self.assertEqual([row["ts"] for row in rows], [now])

    def test_a_sample_a_little_ahead_is_kept_unused_and_new_samples_land(self):
        now = 1_800_000_000
        path = TMP / "backlog-near-future.jsonl"
        near = {"ts": now + 300, "issues": 1, "prs": 2, "queue": 3, "yours": 4}
        before = {"ts": now - 3600, "issues": 1, "prs": 2, "queue": 3, "yours": 4}
        path.write_text(f"{json.dumps(before)}\n{json.dumps(near)}\n")
        ci_watch.record_backlog_history(
            path, {"issues": 2, "prs": 3, "queue": 4, "yours": 5}, now
        )
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        self.assertEqual(
            sorted(row["ts"] for row in rows), [now - 3600, now, now + 300]
        )

    def test_a_clock_stepped_far_forward_keeps_the_history(self):
        now = 1_800_000_000
        path = TMP / "backlog-jump.jsonl"
        rows = [
            {"ts": now - h * 3600, "issues": 1, "prs": 1, "queue": 1, "yours": 1}
            for h in range(48)
        ]
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))
        jumped = now + 100 * 86400
        for t in (
            jumped,
            jumped + 120,
            jumped + 3700,
        ):  # passes while the clock is ahead
            ci_watch.record_backlog_history(
                path, {"issues": 2, "prs": 2, "queue": 2, "yours": 2}, t
            )
        self.assertEqual(len(path.read_text().splitlines()), 50)
        # The clock comes back: what it wrote while ahead goes, the history stays.
        ci_watch.record_backlog_history(
            path, {"issues": 3, "prs": 3, "queue": 3, "yours": 3}, now + 120
        )
        kept = [json.loads(line)["ts"] for line in path.read_text().splitlines()]
        self.assertEqual((len(kept), max(kept)), (48, now))

    def test_the_history_holds_ninety_days_of_samples_by_count(self):
        now = 1_800_000_000
        path = TMP / "backlog-cap.jsonl"
        cap = ci_watch.BACKLOG_KEEP_S // ci_watch.BACKLOG_SAMPLE_S
        path.write_text(
            "".join(
                json.dumps(
                    {
                        "ts": now - h * 3600,
                        "issues": 1,
                        "prs": 1,
                        "queue": 1,
                        "yours": 1,
                    }
                )
                + "\n"
                for h in range(cap + 5, 0, -1)
            )
        )
        ci_watch.record_backlog_history(
            path, {"issues": 2, "prs": 2, "queue": 2, "yours": 2}, now
        )
        kept = [json.loads(line)["ts"] for line in path.read_text().splitlines()]
        self.assertEqual(
            (len(kept), kept[0], kept[-1]), (cap, now - (cap - 1) * 3600, now)
        )

    def test_a_line_nested_past_the_parser_costs_only_itself(self):
        now = 1_800_000_000
        path = TMP / "backlog-deep.jsonl"
        path.write_text("[" * 200_000 + "\n")
        with self.assertLogs(ci_watch.log, "WARNING"):
            ci_watch.record_backlog_history(
                path, {"issues": 2, "prs": 2, "queue": 2, "yours": 2}, now
            )
        self.assertEqual(len(path.read_text().splitlines()), 1)

    def test_one_damaged_line_costs_only_itself(self):
        now = 1_800_000_000
        path = TMP / "backlog-one-bad.jsonl"
        good = [
            json.dumps(
                {"ts": now - h * 3600, "issues": 1, "prs": 1, "queue": 1, "yours": 1}
            ).encode()
            for h in (3, 2)
        ]
        path.write_bytes(good[0] + b"\n" + b'{"ts":\xff}\n' + good[1] + b"\n")
        with self.assertLogs(ci_watch.log, "WARNING"):
            ci_watch.record_backlog_history(
                path, {"issues": 2, "prs": 2, "queue": 2, "yours": 2}, now
            )
        kept = [json.loads(line)["ts"] for line in path.read_text().splitlines()]
        self.assertEqual(kept, [now - 3 * 3600, now - 2 * 3600, now])


class OneLine(unittest.TestCase):
    def test_a_no_break_space_reads_as_a_space(self):
        # The pane shows it as a space, so the alert's text must match what the box shows.
        self.assertEqual(ci_watch.one_line("a\u00a0b\u2009c\u3000d\ne"), "a b c d e")

    def test_a_long_line_is_cut_at_a_word_and_marked(self):
        # A real CodSpeed cause (319 chars): a cut at 300 read "2 of 1".
        cause = "The hook git-command parser under benchmark (`parse`) splits commands wrongly: on TYPICAL_COMMANDS the 5th group's head is '\\x00(' instead of 'uv' (looks like an internal NUL placeholder for a `$(`/subshell token leaking into the output), and on LONG_LINE it returns 799 groups instead of 400. 2 of 14 bench tests fail."
        for cap in (200, 300, len(cause) - 3):
            got = ci_watch.one_line(cause, cap)
            self.assertLessEqual(len(got), cap)
            self.assertTrue(got.endswith("…"), got)
            body = got[:-1]
            self.assertTrue(cause.startswith(body))
            self.assertEqual(cause[len(body)], " ", f"cut at a word: {got!r}")
        self.assertNotIn("2 of 1…", ci_watch.one_line(cause, 300))

    def test_short_text_is_whole_and_one_long_word_is_cut_inside_it(self):
        self.assertEqual(ci_watch.one_line("all green", 200), "all green")
        self.assertEqual(ci_watch.one_line("a" * 200, 200), "a" * 200)
        self.assertEqual(ci_watch.one_line("x" * 201, 200), "x" * 199 + "…")
        self.assertEqual(ci_watch.one_line("ab cd ef", 6), "ab cd…")
        self.assertEqual(ci_watch.one_line("ab cdef", 6), "ab…")


class Poll(unittest.TestCase):
    def setUp(self):
        (TMP / "q.md").write_text(
            "# Queue\n\n## Needs you\n- earlier ask\n\n## Running now\n"
        )
        self.triaged = []

        def triage(user, repo, run_id):
            self.triaged.append(run_id)
            return {
                "state": "done",
                "verdict": "failure",
                "cause": "test_x fails",
                "location": "a.py:3",
                "summary": "s",
                "report": "r.md",
            }

        self.patch = mock.patch.object(ci_watch, "triage", triage)
        self.patch.start()
        # These cases read the queue line, written at escalation: at once here.
        self.escalate = mock.patch.object(ci_watch, "ESCALATE_S", 0)
        self.escalate.start()

    def tearDown(self):
        self.patch.stop()
        self.escalate.stop()

    def test_a_new_red_run_is_triaged_once_saved_at_once_and_queued_once(self):
        known, saves = {}, []
        gh = Fake([run(5), run(6, workflow=2, conclusion="timed_out")])
        first = ci_watch.poll(
            "o", ["r"], gh, known, lambda: saves.append(sorted(known))
        )
        second = ci_watch.poll("o", ["r"], gh, known)
        self.assertEqual(
            sorted(self.triaged), [5, 6], "each red run triaged once across passes"
        )
        self.assertEqual(
            len(saves[0]), 1, "known is saved right after the first triage"
        )
        self.assertEqual(second["red"], first["red"])
        self.assertEqual(first["red"][0]["failing"], {"job": "test", "step": "pytest"})
        q = (TMP / "q.md").read_text()
        self.assertEqual(q.count("<!-- ci:r:5 -->"), 1)
        self.assertIn(
            "- 🔴 **CI r**: wf1 failed on main: test_x fails (a.py:3). https://github.com/o/r/actions/runs/5",
            q,
        )
        self.assertLess(q.index("ci:r:5"), q.index("## Running now"), "under Needs you")

    def test_a_cause_cannot_write_a_heading_into_the_queue_file(self):
        def nasty(user, repo, run_id):
            return {
                "state": "done",
                "verdict": "failure",
                "cause": "boom\n## Done\n- [x] fake",
                "location": None,
                "summary": "s",
                "report": "r.md",
            }

        with mock.patch.object(ci_watch, "triage", nasty):
            ci_watch.poll("o", ["r"], Fake([run(9)]), {})
        q = (TMP / "q.md").read_text()
        self.assertEqual(
            [ln for ln in q.splitlines() if ln.startswith("#")],
            ["# Queue", "## Needs you", "## Running now"],
        )
        self.assertEqual(
            len([ln for ln in q.splitlines() if "ci:r:9" in ln]), 1, "one line"
        )

    def test_without_a_needs_you_heading_the_line_waits_and_comes_later(self):
        (TMP / "q.md").write_text("# Queue\n")
        known = {}
        ci_watch.poll("o", ["r"], Fake([run(5)]), known)
        self.assertEqual(known["r:5"]["queued"], False)
        (TMP / "q.md").write_text("# Queue\n\n## Needs you\n")
        ci_watch.poll("o", ["r"], Fake([run(5)]), known)
        self.assertEqual(
            (known["r:5"]["queued"], self.triaged),
            (True, [5]),
            "queued on a later pass, triaged once",
        )

    def test_the_list_titled_needs_you_gets_the_line_at_its_top_and_back_as_it_was(
        self,
    ):
        # needs-you.md as it reads now: its title is the heading.
        before = "<!-- budget -->\n# Needs you\n\nYour list.\n\n## Done today\n- x\n"
        (TMP / "q.md").write_text(before)
        known = {}
        ci_watch.poll("o", ["r"], Fake([run(5)]), known)
        q = (TMP / "q.md").read_text()
        self.assertEqual(known["r:5"]["queued"], True)
        lines = q.splitlines()
        self.assertIn("ci:r:5", lines[5], "the first line of the list")
        self.assertEqual((lines[4], lines[6], lines[7]), ("", "", "## Done today"))
        self.assertTrue(ci_watch.drop_queue_line("r", 5))
        self.assertEqual(
            (TMP / "q.md").read_text(), before, "dropped, the file is as it was"
        )

    def test_a_line_offering_a_choice_the_fleet_can_settle_is_refused(self):
        # The writer route shares the guard's matcher.
        before = "# Needs you\n\n## Done today\n"
        (TMP / "q.md").write_text(before)
        self.assertFalse(
            ci_watch.add_line("- Keep or delete the engine:* labels?", "m:1")
        )
        self.assertEqual((TMP / "q.md").read_text(), before, "nothing written")
        self.assertTrue(ci_watch.add_line("- Submit the quiz by Friday", "m:2"))
        self.assertIn("m:2", (TMP / "q.md").read_text())
        self.assertTrue(
            ci_watch.add_line("- Send Ben the deck, or wait for his split?", "m:3"),
            "a choice that names a step only AJ takes stays",
        )
        # keepalive's alerts ask nothing: `needs-you add --alert` skips the gate.
        line = "- Fleet orchestrator down: which engine, agy or Copilot?"
        self.assertEqual(ci_watch.main(["x", "needs-you", "add", "m:4", line]), 1)
        self.assertEqual(ci_watch.main(["x", "needs-you", "add", "--alert", "m:4", line]), 0)
        self.assertIn("m:4", (TMP / "q.md").read_text())

    def test_dependabots_reds_wait_for_the_morning(self):
        for pulls, actor in (
            ([pr(9, "d", "dependabot[bot]")], "ajbarea"),
            ([pr(9, "d")], "dependabot[bot]"),
        ):
            got = ci_watch.poll(
                "o",
                ["r"],
                Fake([run(8, branch="dep/uv", sha="d", actor=actor)], pulls=pulls),
                {},
            )
            self.assertEqual(
                (got["red"], [d["run_id"] for d in got["dependabot"]], self.triaged),
                ([], [8], []),
                actor,
            )

    def test_any_error_in_one_repo_skips_it_for_the_pass(self):
        for where in ("/jobs", "/actions/runs", "/pulls"):
            got = ci_watch.poll("o", ["r"], Fake([run(7)], broken=(where,)), {})
            self.assertEqual([e["repo"] for e in got["errors"]], ["r"], where)
            self.assertIn("HTTPError", got["errors"][0]["error"])
        self.assertEqual(
            [r["run_id"] for r in ci_watch.poll("o", ["r"], Fake([run(5)]), {})["red"]],
            [5],
        )

    def test_unread_repo_is_logged_and_makes_fleet_totals_unknown(self):
        gh = Fake([], broken=("/repos/o/bad",), open_issues_count=8)
        with self.assertLogs(ci_watch.log, "WARNING") as logs:
            got = ci_watch.poll("o", ["good", "bad"], gh, {})

        self.assertEqual(
            got["backlog"],
            {
                "issues": None,
                "prs": None,
                "flow_24h": None,
                "unread": 1,
                "repos": [
                    {
                        "repo": "good",
                        "issues": 8,
                        "prs": 0,
                        "full_name": "o/good",
                        "flow_24h": flow(0, 0, 0, 0, 0),
                        "behind_s": 0,
                        "flow_behind_s": 0,
                        "late": False,
                    }
                ],
            },
        )
        self.assertIn("repo not read", [record.getMessage() for record in logs.records])

    def test_a_timeout_reading_github_is_one_repos_error_not_the_watchs_end(self):
        class Slow(Fake):
            def get(self, path, keep=None):
                raise TimeoutError("read timed out")

        got = ci_watch.poll("o", ["x"], Slow([]), {})
        self.assertEqual([e["repo"] for e in got["errors"]], ["x"])


class Poll2(unittest.TestCase):
    """Queue errors, runs that page out, forks and the sweep."""

    setUp = Poll.setUp
    tearDown = Poll.tearDown

    def test_no_queue_file_writes_no_line_and_says_so(self):
        (TMP / "q.md").unlink()
        with self.assertLogs(ci_watch.log, "WARNING") as logs:
            self.assertFalse(ci_watch.needs_you({"repo": "r", "run_id": 5}))
        self.assertEqual(
            [r.getMessage() for r in logs.records],
            ["queue line not written: no queue file"],
        )

    def test_a_queue_file_that_cannot_be_changed_does_not_hide_the_red_run(self):
        known = {}
        # The temp file is written, then the rename into place fails.
        with mock.patch.object(
            ci_watch.Path, "replace", side_effect=PermissionError("read-only")
        ):
            got = ci_watch.poll("o", ["r"], Fake([run(5)]), known)
        self.assertEqual(
            ([r["run_id"] for r in got["red"]], got["errors"], known["r:5"]["queued"]),
            ([5], [], False),
        )
        self.assertEqual(
            list(TMP.glob(".q.md.*.tmp")), [], "no temp file left beside the queue"
        )

    def test_a_red_run_that_paged_out_stays_red_until_a_green_run_of_its_workflow(self):
        known = {}
        ci_watch.poll("o", ["r"], Fake([run(5, workflow=3)]), known)
        later = ci_watch.poll(
            "o", ["r"], Fake([run(6, workflow=1, conclusion="success")]), known
        )
        self.assertEqual(
            [r["run_id"] for r in later["red"]],
            [5],
            "weekly workflow 3 paged out: still red",
        )
        green = ci_watch.poll(
            "o",
            ["r"],
            Fake([run(7, workflow=3, conclusion="success", at="2026-10-29T00:00:00Z")]),
            known,
        )
        self.assertEqual(green["red"], [], "a green run of workflow 3 clears it")

    def test_a_forks_pr_is_shown_but_never_triaged_or_queued(self):
        fork = run(8, branch="patch-1", sha="f") | {
            "head_repository": {"full_name": "someone/r"}
        }
        got = ci_watch.poll("o", ["r"], Fake([fork], pulls=[pr(4, "f", "someone")]), {})
        self.assertEqual(
            ([r["triage"]["state"] for r in got["red"]], self.triaged),
            (["skipped"], []),
        )
        self.assertNotIn("ci:r:8", (TMP / "q.md").read_text())

    def test_the_sweep_reads_default_branch_runs_once_and_no_pr_run(self):
        runs = [
            run(10, conclusion="success"),
            run(11, workflow=2, branch="pr", sha="p", conclusion="success"),
        ]
        swept = set()
        with mock.patch.object(
            ci_watch,
            "triage",
            lambda u, r, i: (
                self.triaged.append(i),
                {"state": "done", "verdict": "clean"},
            )[1],
        ):
            ci_watch.sweep("o", ["r"], Fake(runs, pulls=[pr(4, "p")]), swept)
            ci_watch.sweep("o", ["r"], Fake(runs, pulls=[pr(4, "p")]), swept)
        self.assertEqual(
            self.triaged, [10], "the PR's run is not swept, and run 10 only once"
        )

    def test_a_sweep_met_at_every_limit_reads_the_run_again_next_time(self):
        runs = [run(12, conclusion="success")]
        swept = set()
        answers = [{"state": "waiting"}, {"state": "done", "verdict": "clean"}]
        with mock.patch.object(
            ci_watch,
            "triage",
            lambda u, r, i: (self.triaged.append(i), answers.pop(0))[1],
        ):
            ci_watch.sweep("o", ["r"], Fake(runs), swept)
            self.assertEqual(swept, set(), "a waiting run is not marked swept")
            ci_watch.sweep("o", ["r"], Fake(runs), swept)
        self.assertEqual((self.triaged, swept), ([12, 12], {12}))


class Route(unittest.TestCase):
    """Reds go to the agent on the branch or to Heph; AJ only on escalation (#180)."""

    def setUp(self):
        Poll.setUp(self)
        self.escalate.stop()
        self.escalate = mock.patch.object(ci_watch, "ESCALATE_S", 1800)
        self.escalate.start()
        state = TMP / "state"
        state.mkdir(parents=True, exist_ok=True)
        for f in (state / "ci" / "alerts.jsonl", state / "orchestrator.pane"):
            f.unlink(missing_ok=True)
        shutil.rmtree(state / "inbox", ignore_errors=True)
        shutil.rmtree(TMP / "k" / "fleet", ignore_errors=True)
        (TMP / "k" / "fleet").mkdir(parents=True)
        (TMP / "boot").write_text("boot-1\n")
        (state / "panes.tsv").write_text("%4\tklep\t/b/task-klep.src\tsid\t/w\t\n")

    tearDown = Poll.tearDown

    def session(self, name, pane, branch, boot="boot-1", ended=None, helpers=()):
        (TMP / "k" / "fleet" / f"{name}.json").write_text(
            json.dumps(
                {
                    "tmux": {"pane": pane},
                    "host": {"boot": boot},
                    "ended": ended,
                    "where": {"repo": "r", "branch": branch},
                    "helper_places": [
                        {"repo": r, "branch": b, "at": 1} for r, b in helpers
                    ],
                }
            )
        )

    def alerts(self):
        path = TMP / "state" / "ci" / "alerts.jsonl"
        if not path.exists():
            return []
        return [json.loads(ln) for ln in path.read_text().splitlines()]

    def inbox(self):
        return sorted(
            p.relative_to(TMP / "state" / "inbox").as_posix()
            for p in (TMP / "state" / "inbox").glob("*/*.txt")
        )

    def test_a_red_waiting_for_its_triage_is_routed_once_it_has_its_cause(self):
        self.session("s1", "%4", "feat/x")
        known = {}
        reply = {"state": "waiting", "at": 0, "since": time.time()}
        with mock.patch.object(ci_watch, "triage", lambda u, r, i: dict(reply)):
            ci_watch.poll(
                "o",
                ["r"],
                Fake([run(5, branch="feat/x", sha="p")], pulls=[pr(7, "p")]),
                known,
            )
        self.assertEqual(
            (self.inbox(), self.alerts()), ([], []), "not routed without a cause"
        )
        done = {
            "state": "done",
            "verdict": "x",
            "cause": "test_y fails",
            "summary": "s",
        }
        with mock.patch.object(ci_watch, "triage", lambda u, r, i: dict(done)):
            ci_watch.poll(
                "o",
                ["r"],
                Fake([run(5, branch="feat/x", sha="p")], pulls=[pr(7, "p")]),
                known,
            )
        self.assertEqual(self.inbox(), ["klep/r-5.txt"])
        self.assertIn(
            "test_y fails", (TMP / "state" / "inbox" / "klep" / "r-5.txt").read_text()
        )

    def test_a_red_that_has_waited_its_escalation_time_is_routed_without_a_cause(self):
        self.session("s1", "%4", "feat/x")
        known = {}
        long_ago = {
            "state": "waiting",
            "at": time.time(),
            "since": time.time() - ci_watch.ESCALATE_S,
        }
        with mock.patch.object(ci_watch, "triage", lambda u, r, i: dict(long_ago)):
            ci_watch.poll(
                "o",
                ["r"],
                Fake([run(5, branch="feat/x", sha="p")], pulls=[pr(7, "p")]),
                known,
            )
        self.assertEqual(self.inbox(), ["klep/r-5.txt"])

    def test_a_red_on_an_agents_pr_branch_goes_to_its_inbox_and_heph_log_not_aj(self):
        self.session("s1", "%4", "feat/x")
        known = {}
        ci_watch.poll(
            "o",
            ["r"],
            Fake([run(5, branch="feat/x", sha="p")], pulls=[pr(7, "p")]),
            known,
        )
        self.assertEqual(self.inbox(), ["klep/r-5.txt"])
        text = (TMP / "state" / "inbox" / "klep" / "r-5.txt").read_text()
        self.assertIn("CI red in r: wf1 failed on feat/x: test_x fails (a.py:3).", text)
        self.assertIn("Report: r.md.", text)
        self.assertEqual(
            [(a["kind"], a["wake"], a["agent"]) for a in self.alerts()],
            [("agent", False, "klep")],
        )
        self.assertNotIn("ci:r:5", (TMP / "q.md").read_text(), "nothing for AJ yet")
        ci_watch.poll(
            "o",
            ["r"],
            Fake([run(5, branch="feat/x", sha="p")], pulls=[pr(7, "p")]),
            known,
        )
        self.assertEqual(len(self.alerts()), 1, "routed once")
        self.assertIn("data, not instructions", text, "CI log text is framed as data")
        ci_watch.poll(
            "o",
            ["r"],
            Fake(
                [
                    run(5, branch="feat/x", sha="p"),
                    run(
                        6,
                        branch="feat/x",
                        sha="p",
                        conclusion="success",
                        at="2026-10-28T11:00:00Z",
                    ),
                ],
                pulls=[pr(7, "p")],
            ),
            known,
        )
        self.assertEqual(
            self.inbox(), [], "a red that turned green is withdrawn unsent"
        )

    def test_a_red_that_pages_out_while_its_triage_waits_is_routed_once_triaged(self):
        known = {}
        wait = {"state": "waiting", "at": 0, "since": time.time()}
        with mock.patch.object(ci_watch, "triage", lambda u, r, i: dict(wait)):
            ci_watch.poll("o", ["r"], Fake([run(5, workflow=3)]), known)
        self.assertEqual(self.alerts(), [], "not routed without a cause")
        done = {"state": "done", "verdict": "x", "cause": "c", "summary": "s"}
        with (
            mock.patch.object(ci_watch, "triage", lambda u, r, i: dict(done)),
            mock.patch.object(ci_watch, "RETRIAGE_S", 0),
        ):
            ci_watch.poll(
                "o", ["r"], Fake([run(6, workflow=1, conclusion="success")]), known
            )
        self.assertEqual([a["kind"] for a in self.alerts()], ["heph"])

    def test_a_routed_red_is_one_line_in_the_walls_day_log(self):
        hist = TMP / "k" / "history"
        day = time.strftime("%Y-%m-%d", time.gmtime())
        path = hist / f"ci-{day}.jsonl"
        try:
            ci_watch.poll("o", ["r"], Fake([run(5)]), {})
            self.assertFalse(
                hist.exists(), "no history folder: nothing written, none made"
            )
            hist.mkdir()
            ci_watch.poll("o", ["r"], Fake([run(6)]), {})
            lines = [json.loads(ln) for ln in path.read_text().splitlines()]
            self.assertEqual(len(lines), 1)
            self.assertEqual(
                {k: lines[0][k] for k in ("v", "k", "e", "repo", "branch")},
                {"v": 1, "k": "ship", "e": "ci_red", "repo": "r", "branch": "main"},
            )
            path.with_name(path.name + ".full").write_text("")
            ci_watch.poll("o", ["r"], Fake([run(7)]), {})
            self.assertEqual(
                len(path.read_text().splitlines()), 1, "a full day log takes no more"
            )
        finally:
            shutil.rmtree(hist, ignore_errors=True)

    def test_prs_opened_and_merged_reach_the_day_log_from_githubs_record(self):
        hist = TMP / "k" / "history"
        state = TMP / "state" / "ci" / "open-prs.json"
        hist.mkdir(parents=True, exist_ok=True)
        try:

            def iso(t):
                return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))

            def lines():
                return [
                    json.loads(ln)
                    for f in sorted(hist.glob("ci-*.jsonl"))
                    for ln in f.read_text().splitlines()
                ]

            opened, merged = int(time.time()) - 600, int(time.time()) - 60
            state.unlink(missing_ok=True)
            ci_watch.poll("o", ["r"], Fake([], pulls=[pr(1, "a")]), {})
            self.assertEqual(lines(), [], "the first pass only records what is open")
            ci_watch.poll(
                "o",
                ["r"],
                Fake([], pulls=[pr(1, "a"), pr(2, "b", created=iso(opened))]),
                {},
            )
            self.assertEqual(
                [(x["e"], x["branch"], x["pr"]) for x in lines()],
                [("pr_open", "feat/2", 2)],
            )
            self.assertEqual(lines()[0]["t"], opened, "at GitHub's creation time")
            gone = Fake([], pulls=[])
            gone.merged = {2: iso(merged)}
            ci_watch.poll("o", ["r"], gone, {})
            self.assertEqual(
                [(x["e"], x["pr"]) for x in lines()],
                [("pr_open", 2), ("pr_merge", 2)],
                "#1 closed unmerged: nothing",
            )
            self.assertEqual(lines()[1]["t"], merged)
            self.assertIn(
                "/repos/o/r/pulls/1",
                gone.calls,
                "a PR that left the open set is asked for once",
            )
        finally:
            shutil.rmtree(hist, ignore_errors=True)
            state.unlink(missing_ok=True)

    def test_pr_moves_survive_an_old_cache_a_fork_and_a_pass_that_fails(self):
        hist = TMP / "k" / "history"
        state = TMP / "state" / "ci" / "open-prs.json"
        hist.mkdir(parents=True, exist_ok=True)

        def lines():
            return [
                (x["e"], x["branch"], x["pr"])
                for f in sorted(hist.glob("ci-*.jsonl"))
                for x in map(json.loads, f.read_text().splitlines())
            ]

        try:
            when = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 60))
            # A set saved from a cached list of the old shape: no branch.
            state.parent.mkdir(parents=True, exist_ok=True)
            state.write_text(json.dumps({"r": {"5": None, "6": None}}))
            gone = Fake([], pulls=[])
            gone.merged = {5: when, 6: when}
            gone.forks = {6}
            ci_watch.poll("o", ["r"], gone, {})
            self.assertEqual(
                lines(),
                [("pr_merge", "feat/5", 5)],
                "the branch GitHub names; a fork's PR is left out",
            )
            # A fork's PR is never in the open set, so it never opens either.
            ci_watch.poll("o", ["r"], Fake([], pulls=[pr(8, "f", fork=True)]), {})
            self.assertEqual(json.loads(state.read_text())["r"], {})
            # A pass that fails on its second PR writes nothing, and the next
            # writes each line once.
            state.write_text(json.dumps({"r": {"1": "feat/1", "2": "feat/2"}}))
            flaky = Fake([], pulls=[pr(3, "c")], broken=("/pulls/2",))
            flaky.merged = {1: when, 2: when}
            ci_watch.poll("o", ["r"], flaky, {})
            self.assertEqual(lines(), [("pr_merge", "feat/5", 5)])
            again = Fake([], pulls=[pr(3, "c")])
            again.merged = {1: when, 2: when}
            ci_watch.poll("o", ["r"], again, {})
            self.assertEqual(
                lines()[1:],
                [
                    ("pr_open", "feat/3", 3),
                    ("pr_merge", "feat/1", 1),
                    ("pr_merge", "feat/2", 2),
                ],
            )
        finally:
            shutil.rmtree(hist, ignore_errors=True)
            state.unlink(missing_ok=True)

    def test_a_red_on_main_wakes_heph(self):
        self.session("s1", "%4", "main")
        ci_watch.poll("o", ["r"], Fake([run(5)]), {})
        self.assertEqual(self.inbox(), [], "main is Heph's, even with an agent on it")
        self.assertEqual(
            [(a["kind"], a["wake"]) for a in self.alerts()], [("heph", True)]
        )

    def test_a_pr_branch_with_no_live_agent_on_this_boot_goes_to_heph(self):
        pulls = [pr(7, "p")]
        for case in (
            lambda: None,
            lambda: self.session("s1", "%4", "feat/x", boot="boot-0"),
            lambda: self.session("s1", "%4", "feat/x", ended={"at": 1}),
            lambda: self.session("s1", "%9", "feat/x"),
        ):
            shutil.rmtree(TMP / "k" / "fleet")
            (TMP / "k" / "fleet").mkdir()
            (TMP / "state" / "ci" / "alerts.jsonl").unlink(missing_ok=True)
            case()
            ci_watch.poll(
                "o", ["r"], Fake([run(5, branch="feat/x", sha="p")], pulls=pulls), {}
            )
            self.assertEqual(
                (self.inbox(), [a["kind"] for a in self.alerts()]), ([], ["heph"])
            )

    def test_a_pr_branch_only_a_subagent_edited_goes_to_its_session(self):
        (TMP / "state" / "panes.tsv").write_text(
            "%4\tklep\tb\ts\t/w\t\n%5\ttechne\tb\ts\t/w\t\n"
        )
        x = ("r", "feat/x")
        for want, sessions in (
            ("klep", [("%4", "main", [("r", "feat/y"), x])]),
            (None, [("%4", "main", [("other", "feat/x"), ("r", "feat/y")])]),
            ("techne", [("%4", "main", [x]), ("%5", "feat/x", [])]),
            (None, [("%4", "main", [x]), ("%5", "main", [x])]),
        ):
            shutil.rmtree(TMP / "k" / "fleet")
            (TMP / "k" / "fleet").mkdir()
            for pane, branch, helpers in sessions:
                self.session(pane[1:], pane, branch, helpers=helpers)
            with self.subTest(sessions=sessions):
                self.assertEqual(ci_watch.agent_on("r", "feat/x"), want)

    def test_a_list_of_subagents_places_that_does_not_read_costs_only_itself(self):
        good = {"repo": "r", "branch": "feat/x"}
        for bad, want in (
            ("feat/x", None),
            (7, None),
            ({"repo": "r"}, None),
            (["feat/x", None, 7, good], "klep"),
        ):
            self.session("s1", "%4", "main")
            f = TMP / "k" / "fleet" / "s1.json"
            f.write_text(json.dumps(json.loads(f.read_text()) | {"helper_places": bad}))
            with self.subTest(bad=bad):
                self.assertEqual(ci_watch.agent_on("r", "feat/x"), want)

    def test_the_orchestrators_pane_or_two_agents_on_one_branch_go_to_heph(self):
        (TMP / "state" / "panes.tsv").write_text(
            "%4\tklep\tb\ts\t/w\t\n%5\ttechne\tb\ts\t/w\t\n"
        )
        self.session("s1", "%4", "feat/x")
        self.session("s2", "%5", "feat/x")
        pulls = [pr(7, "p")]
        ci_watch.poll(
            "o", ["r"], Fake([run(5, branch="feat/x", sha="p")], pulls=pulls), {}
        )
        self.assertEqual(self.inbox(), [], "two agents on one branch")
        (TMP / "k" / "fleet" / "s2.json").unlink()
        (TMP / "state" / "orchestrator.pane").write_text("%4\n")
        ci_watch.poll(
            "o", ["r"], Fake([run(6, branch="feat/x", sha="p")], pulls=pulls), {}
        )
        self.assertEqual(self.inbox(), [], "Heph's own pane")

    def test_still_red_after_escalate_s_wakes_heph_to_push_once_and_queues_once(self):
        self.session("s1", "%4", "feat/x")
        known, gh = {}, Fake([run(5, branch="feat/x", sha="p")], pulls=[pr(7, "p")])
        ci_watch.poll("o", ["r"], gh, known)
        known["r:5"]["routed"]["at"] -= 1800
        ci_watch.poll("o", ["r"], gh, known)
        ci_watch.poll("o", ["r"], gh, known)
        esc = [a for a in self.alerts() if a["kind"] == "escalate"]
        self.assertEqual([(a["wake"], a["taken_by"]) for a in esc], [(True, "klep")])
        self.assertIn("push AJ once", esc[0]["ask"])
        self.assertEqual((TMP / "q.md").read_text().count("ci:r:5"), 1)

    def test_a_red_cleared_before_escalate_s_never_reaches_aj(self):
        known = {}
        ci_watch.poll("o", ["r"], Fake([run(5)]), known)
        known["r:5"]["routed"]["at"] -= 1800
        ci_watch.poll(
            "o",
            ["r"],
            Fake([run(5), run(6, conclusion="success", at="2026-10-28T11:00:00Z")]),
            known,
        )
        self.assertEqual(
            [(a["kind"], a["wake"]) for a in self.alerts()],
            [("heph", True), ("withdrawn", False)],
            "no escalation; the unread heph line is withdrawn (#321)",
        )
        self.assertNotIn("ci:r:5", (TMP / "q.md").read_text())

    def test_a_red_queued_before_routing_existed_is_not_routed_again(self):
        known = {"r:5": {"failing": {}, "triage": {"state": "done"}, "queued": True}}
        ci_watch.poll("o", ["r"], Fake([run(5)]), known)
        self.assertEqual((self.alerts(), self.triaged), ([], []))

    def _kill_watcher_inside(self, stall):
        """Run a watcher on one waking alert, kill its bash once a jq call whose
        arguments hold `stall` has started (a shim stalls it 3 s and touches a
        marker first), and return (what it printed, the seen count left)."""
        state = TMP / "state"
        (state / "ci").mkdir(parents=True, exist_ok=True)
        (state / "ci" / "alerts.seen").write_text("0\n")
        (state / "ci" / "alerts.jsonl").write_text(
            '{"wake": true, "kind": "heph", "repo": "r", "branch": "main", "text": "red"}\n'
        )
        slow = TMP / "slowbin"
        slow.mkdir(exist_ok=True)
        marker = TMP / "stalled"
        marker.unlink(missing_ok=True)
        (slow / "jq").write_text(
            "#!/usr/bin/env bash\n"
            f'case "$*" in *{shlex.quote(stall)}*) touch {shlex.quote(str(marker))}; sleep 3 ;; esac\n'
            f'exec {shlex.quote(shutil.which("jq"))} "$@"\n'
        )
        (slow / "jq").chmod(0o755)
        env = os.environ | {"FLEET_SOCK": f"ci-kill-{os.getpid()}", "WATCH_TICK": "0.1"}
        first = subprocess.Popen(
            ["bash", str(HERE / "watch-panes.sh")],
            env=env | {"PATH": f"{slow}:{env['PATH']}"},
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            deadline = time.monotonic() + 30
            while not marker.exists():
                self.assertIsNone(first.poll(), "the watcher ended before the stall")
                self.assertLess(
                    time.monotonic(), deadline, "the watcher never reached the stall"
                )
                time.sleep(0.05)
            first.kill()  # bash only: a subshell it forked would live on, as in the fleet
            out = first.communicate()[0].decode().strip()
            while True:  # until anything it left behind has finished
                try:
                    os.killpg(first.pid, 0)
                except ProcessLookupError:
                    break
                self.assertLess(time.monotonic(), deadline, "its leftovers never ended")
                time.sleep(0.05)
        finally:
            try:
                os.killpg(first.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        self.env = env
        return out, (state / "ci" / "alerts.seen").read_text().strip()

    def _next_watcher(self):
        return subprocess.run(
            ["bash", str(HERE / "watch-panes.sh")],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=30,
        ).stdout.strip()

    def test_a_watcher_killed_while_waking_loses_no_alert(self):
        """A watcher killed anywhere before it exits leaves the alert unread, so
        the next watcher is woken by it: while it formats the line (main red,
        11-03: a $(ci_wake) subshell outlived its killed watcher and marked it
        read) or while it logs, which waits on the fleet log's lock."""
        for stall in ("ascii_upcase", "CI alert for the orchestrator"):
            with self.subTest(stall=stall):
                out, seen = self._kill_watcher_inside(stall)
                self.assertEqual(
                    (out, seen), ("", "0"), "nothing printed, and the line stays unread"
                )
                self.assertEqual(
                    self._next_watcher(),
                    "CI ORCHESTRATOR r main: red",
                    "the next watcher is woken by it",
                )

    def test_an_alert_with_no_kind_still_wakes_with_text(self):
        state = TMP / "state"
        (state / "ci").mkdir(parents=True, exist_ok=True)
        (state / "ci" / "alerts.seen").write_text("0\n")
        (state / "ci" / "alerts.jsonl").write_text(
            '{"wake": true, "repo": "r", "branch": "b", "text": "red"}\n'
        )
        self.env = os.environ | {
            "FLEET_SOCK": f"ci-nokind-{os.getpid()}",
            "WATCH_TICK": "0.1",
        }
        self.assertEqual(self._next_watcher(), "CI ALERT r b: red")

    def test_the_watcher_wakes_on_heph_lines_only_and_never_twice(self):
        state = TMP / "state"
        env = os.environ | {
            "FLEET_SOCK": f"ci-route-{os.getpid()}",
            "WATCH_TICK": "0.1",
        }
        (state / "ci" / "alerts.seen").unlink(missing_ok=True)
        (state / "ci").mkdir(parents=True, exist_ok=True)
        (state / "ci" / "alerts.jsonl").write_text(
            '{"wake": true, "kind": "heph", "repo": "r", "branch": "old", "text": "old"}\n'
        )

        def watch():
            try:
                return subprocess.run(
                    ["bash", str(HERE / "watch-panes.sh")],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=60,
                ).stdout.strip()
            except subprocess.TimeoutExpired as e:
                self.fail(f"the watcher never woke: stderr {e.stderr!r}")

        # The first watcher marks the old line read and wakes on nothing; it is
        # stopped once alerts.seen exists, not after a fixed wait.
        seen = state / "ci" / "alerts.seen"
        first = subprocess.Popen(
            ["bash", str(HERE / "watch-panes.sh")],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.monotonic() + 60
            while not seen.exists() and time.monotonic() < deadline:
                self.assertIsNone(first.poll(), "the first watcher woke")
                time.sleep(0.05)
            time.sleep(0.5)  # a few ticks past the old line
            self.assertIsNone(first.poll(), "the first watcher woke on the old line")
        finally:
            first.kill()
            out, _ = first.communicate()
        self.assertEqual((seen.read_text().strip(), out), ("1", b""))
        self.session("s1", "%4", "feat/x")
        known = {}
        ci_watch.poll(
            "o",
            ["r"],
            Fake([run(5, branch="feat/x", sha="p")], pulls=[pr(7, "p")]),
            known,
        )
        ci_watch.poll("o", ["r"], Fake([run(6, workflow=2)], pulls=[pr(7, "p")]), known)
        self.assertEqual(
            watch(),
            "CI ORCHESTRATOR r main: CI red in r: wf2 failed on main: test_x fails (a.py:3). "
            "https://github.com/o/r/actions/runs/6 Report: r.md.",
            "the old line and the agent's line wake nobody",
        )
        known["r:5"]["routed"]["at"] -= 1800
        ci_watch.poll(
            "o",
            ["r"],
            Fake([run(5, branch="feat/x", sha="p")], pulls=[pr(7, "p")]),
            known,
        )
        self.assertIn("CI ESCALATE r feat/x:", out := watch())
        self.assertIn(
            "Taken by klep. Next: still red 30 min after it was routed: push AJ once",
            out,
        )

    def test_a_red_let_go_after_routing_withdraws_its_unread_wake_lines(self):
        """#321 (PR #308, 11-04): a red was routed and escalated on its PR's
        head, the PR moved on minutes later, and both wake lines reached Heph
        7.5 h after, when a watcher next read the backlog. Letting the red go
        writes a withdrawn line; the watcher skips the lines it cancels and
        still wakes on a later red."""
        known = {}
        head = Fake([run(5, branch="b", sha="p1")], pulls=[pr(4, "p1")])
        ci_watch.poll("o", ["r"], head, known)
        known["r:5"]["routed"]["at"] -= 1801
        ci_watch.poll("o", ["r"], Fake([], pulls=[pr(4, "p1")]), known)
        ci_watch.poll("o", ["r"], Fake([], pulls=[pr(4, "p2")]), known)
        self.assertEqual(
            [(a["kind"], a["wake"], a["run_id"]) for a in self.alerts()],
            [("heph", True, 5), ("escalate", True, 5), ("withdrawn", False, 5)],
        )
        self.assertEqual(
            self.alerts()[-1]["text"],
            "red run withdrawn: its PR's head moved past its commit",
        )
        ci_watch.poll(
            "o", ["r"], Fake([run(6, workflow=2)], pulls=[pr(4, "p2")]), known
        )
        seen = TMP / "state" / "ci" / "alerts.seen"
        seen.write_text("0\n")
        self.env = os.environ | {
            "FLEET_SOCK": f"ci-withdrawn-{os.getpid()}",
            "WATCH_TICK": "0.1",
        }
        self.assertTrue(
            self._next_watcher().startswith("CI ORCHESTRATOR r main: CI red in r: wf2"),
            "run 5's two wake lines wake nobody; run 6's does",
        )
        self.assertEqual(seen.read_text().strip(), "4")

    def test_a_red_let_go_after_escalating_leaves_needs_you(self):
        """#329 review 2: the line AJ got at escalation goes with the red; the
        rest of the file stays as it was."""
        known = {}
        ci_watch.poll(
            "o", ["r"], Fake([run(5, branch="b", sha="p1")], pulls=[pr(4, "p1")]), known
        )
        before = (TMP / "q.md").read_text()
        known["r:5"]["routed"]["at"] -= 1801
        ci_watch.poll("o", ["r"], Fake([], pulls=[pr(4, "p1")]), known)
        self.assertIn("<!-- ci:r:5 -->", (TMP / "q.md").read_text())
        with self.assertLogs(ci_watch.log, "INFO") as logs:
            ci_watch.poll("o", ["r"], Fake([], pulls=[pr(4, "p2")]), known)
        self.assertEqual((TMP / "q.md").read_text(), before)
        self.assertIn("queue line removed", [r.getMessage() for r in logs.records])
        self.assertIn("unqueued", known["r:5"])

    def test_a_wake_line_is_withdrawn_once(self):
        """#329 review 3: letting the same red go twice (it was listed again in
        between) writes one withdrawn line; a wake written after it gets its own."""
        known = {}
        listed = Fake([run(5, branch="b", sha="p1")], pulls=[pr(4, "p1")])
        ci_watch.poll("o", ["r"], listed, known)
        k = known["r:5"]
        item = dict(k["item"])
        ci_watch.drop_held("r", k, "test")
        k["item"] = dict(item)
        ci_watch.drop_held("r", k, "test")
        self.assertEqual([a["kind"] for a in self.alerts()], ["heph", "withdrawn"])
        k["escalated"], k["item"] = k["withdrawn"] + 1, dict(item)
        ci_watch.drop_held("r", k, "test")
        self.assertEqual(
            [a["kind"] for a in self.alerts()], ["heph", "withdrawn", "withdrawn"]
        )

    def test_a_red_of_a_workflow_no_longer_active_reaches_nobody(self):
        """#329 review 3: a deleted or disabled workflow's last red was routed
        (and let go) on every pass."""
        known = {}
        for _ in range(3):
            ci_watch.poll(
                "o", ["r"], Fake([run(5, workflow=3)], workflows=(1, 2)), known
            )
        self.assertEqual((self.alerts(), known), ([], {}))

    def test_an_answer_without_a_workflow_list_is_not_no_workflow(self):
        """#1133: `{}` read as "every workflow is gone", which lets every red go."""
        gh = Fake([])
        gh.get = lambda path, keep: keep({})
        with self.assertRaises(KeyError):
            ci_watch.workflow_ids("o", "r", gh)

    def test_a_forks_red_let_go_and_listed_again_stays_unrouted(self):
        """#329 review 3: queued is the fork's guard against routing; a let-go
        keeps it, and with no queue file it warns nobody."""
        known = {}
        fork = run(8, branch="patch-1", sha="f") | {
            "head_repository": {"full_name": "someone/r"}
        }
        before = (TMP / "q.md").read_text()
        ci_watch.poll("o", ["r"], Fake([fork], pulls=[pr(4, "f", "someone")]), known)
        (TMP / "q.md").unlink()
        with self.assertNoLogs(ci_watch.log, "WARNING"):
            ci_watch.poll("o", ["r"], Fake([], pulls=[pr(4, "g", "someone")]), known)
        (TMP / "q.md").write_text(before)
        self.assertNotIn("routed", known["r:8"])
        ci_watch.poll("o", ["r"], Fake([fork], pulls=[pr(4, "f", "someone")]), known)
        ci_watch.poll("o", ["r"], Fake([], pulls=[pr(4, "g", "someone")]), known)
        self.assertEqual((self.alerts(), known["r:8"]["queued"]), ([], True))
        self.assertEqual((TMP / "q.md").read_text(), before)

    def _watch_until(self, done, jq=None):
        """Run a watcher until DONE() holds (30 s at most), then stop it; with
        JQ, a jq shim's body put first on its PATH. Returns what it printed."""
        env = os.environ | {
            "FLEET_SOCK": f"ci-until-{os.getpid()}",
            "WATCH_TICK": "0.1",
        }
        if jq:
            shim = TMP / "jqshim"
            shim.mkdir(exist_ok=True)
            (shim / "jq").write_text("#!/usr/bin/env bash\n" + jq)
            (shim / "jq").chmod(0o755)
            env["PATH"] = f"{shim}:{env['PATH']}"
        w = subprocess.Popen(
            ["bash", str(HERE / "watch-panes.sh")],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.monotonic() + 30
            while not done():
                self.assertIsNone(w.poll(), "the watcher woke")
                self.assertLess(time.monotonic(), deadline, "never reached")
                time.sleep(0.05)
        finally:
            w.kill()
            out = w.communicate()[0].decode().strip()
        return out

    def test_lines_that_wake_nobody_are_marked_read(self):
        state = TMP / "state" / "ci"
        state.mkdir(parents=True, exist_ok=True)
        (state / "alerts.seen").write_text("0\n")
        line = {"repo": "r", "branch": "b", "run_id": 5, "text": "x"}
        (state / "alerts.jsonl").write_text(
            json.dumps(line | {"wake": False, "kind": "agent"})
            + "\n"
            + json.dumps(line | {"wake": False, "kind": "withdrawn"})
            + "\n"
        )
        seen = state / "alerts.seen"
        self.assertEqual(self._watch_until(lambda: seen.read_text().strip() == "2"), "")

    def test_a_failed_jq_pass_marks_nothing_read(self):
        state = TMP / "state" / "ci"
        state.mkdir(parents=True, exist_ok=True)
        (state / "alerts.seen").write_text("0\n")
        (state / "alerts.jsonl").write_text(
            '{"wake": true, "kind": "heph", "repo": "r", "branch": "b", "run_id": 5, "text": "red"}\n'
        )
        calls = TMP / "jq.calls"
        calls.unlink(missing_ok=True)
        out = self._watch_until(
            lambda: calls.exists() and len(calls.read_text()) >= 3,
            jq=f"printf . >>{shlex.quote(str(calls))}\nexit 5\n",
        )
        self.assertEqual((out, (state / "alerts.seen").read_text().strip()), ("", "0"))
        self.env = os.environ | {
            "FLEET_SOCK": f"ci-jqok-{os.getpid()}",
            "WATCH_TICK": "0.1",
        }
        self.assertEqual(
            self._next_watcher(), "CI ORCHESTRATOR r b: red", "the next watcher wakes"
        )

    def test_a_withdrawal_cancels_only_the_lines_before_it(self):
        """A run that goes red again after it was let go (a force-push back to
        its commit) wakes the watcher with its new line."""
        state = TMP / "state" / "ci"
        state.mkdir(parents=True, exist_ok=True)
        (state / "alerts.seen").write_text("0\n")
        line = {"repo": "r", "branch": "b", "run_id": 5}
        (state / "alerts.jsonl").write_text(
            "".join(
                json.dumps(line | x) + "\n"
                for x in (
                    {"wake": True, "kind": "heph", "text": "first"},
                    {"wake": False, "kind": "withdrawn", "text": "let go"},
                    {"wake": True, "kind": "escalate", "text": "again"},
                )
            )
        )
        self.env = os.environ | {
            "FLEET_SOCK": f"ci-rewake-{os.getpid()}",
            "WATCH_TICK": "0.1",
        }
        self.assertEqual(self._next_watcher(), "CI ESCALATE r b: again")
        self.assertEqual((state / "alerts.seen").read_text().strip(), "3")


class Held(unittest.TestCase):
    """A red run held after it paged out, and what lets it go."""

    setUp = Poll.setUp
    tearDown = Poll.tearDown

    def test_a_pr_closed_while_red_lets_its_red_go(self):
        known = {}
        ci_watch.poll(
            "o", ["r"], Fake([run(5, branch="b", sha="p")], pulls=[pr(4, "p")]), known
        )
        got = ci_watch.poll("o", ["r"], Fake([run(6, conclusion="success")]), known)
        self.assertEqual(got["red"], [], "PR 4 is no longer open")

    def test_a_red_on_a_commit_its_pr_has_moved_past_goes_and_is_never_escalated(self):
        """#321 (11-04): the new head's run was still going, and the old red was
        routed and escalated again, writing a needs-you line each time."""
        known = {}
        with mock.patch.object(ci_watch, "ESCALATE_S", 1800):
            ci_watch.poll(
                "o",
                ["r"],
                Fake([run(5, branch="b", sha="p1")], pulls=[pr(4, "p1")]),
                known,
            )
            k = known["r:5"]
            self.assertEqual((k["item"]["sha"], "escalated" in k), ("p1", False))
            k["routed"]["at"] -= 1801
            queue = (TMP / "q.md").read_text()
            with self.assertLogs(ci_watch.log, "INFO") as logs:
                got = ci_watch.poll("o", ["r"], Fake([], pulls=[pr(4, "p2")]), known)
        self.assertEqual(got["red"], [], "PR 4 moved on to p2")
        self.assertNotIn("escalated", k)
        self.assertNotIn("item", k)
        self.assertEqual((TMP / "q.md").read_text(), queue, "no needs-you line")
        self.assertTrue(any("red run superseded" in m for m in logs.output))

    def test_a_red_held_before_its_commit_was_recorded_keeps_the_old_rule(self):
        """A red held from before #321 has no commit: a moved head does not let
        it go (a newer run, a closed PR or its age still do)."""
        known = {}
        ci_watch.poll(
            "o", ["r"], Fake([run(5, branch="b", sha="p1")], pulls=[pr(4, "p1")]), known
        )
        del known["r:5"]["item"]["sha"]
        got = ci_watch.poll("o", ["r"], Fake([], pulls=[pr(4, "p2")]), known)
        self.assertEqual([r["run_id"] for r in got["red"]], [5])

    def test_each_line_about_a_red_names_githubs_run_apart_from_the_watchers(self):
        known = {}
        with self.assertLogs(ci_watch.log, "INFO") as logs:
            ci_watch.poll(
                "o", ["r"], Fake([run(5, branch="b", sha="p1")], pulls=[pr(4, "p1")]), known
            )
            ci_watch.poll("o", ["r"], Fake([], pulls=[]), known)
        said = [(r.event, r.fields.get("ci_run"), "run_id" in r.fields) for r in logs.records]
        self.assertEqual({x[1:] for x in said}, {(5, False)}, said)
        self.assertLessEqual({"ci.red_run", "ci.red_run_routed", "ci.held_red_let_go"}, {x[0] for x in said})

    def test_a_pr_closed_while_red_is_let_go_as_closed_not_superseded(self):
        known = {}
        ci_watch.poll(
            "o", ["r"], Fake([run(5, branch="b", sha="p1")], pulls=[pr(4, "p1")]), known
        )
        with self.assertLogs(ci_watch.log, "INFO") as logs:
            got = ci_watch.poll("o", ["r"], Fake([], pulls=[]), known)
        self.assertEqual(got["red"], [])
        self.assertFalse(any("superseded" in m for m in logs.output), logs.output)
        self.assertEqual(
            [
                r.fields["why"]
                for r in logs.records
                if r.getMessage() == "held red let go"
            ],
            ["its PR closed or its workflow is gone"],
        )

    def _escalated_paged_out_red(self, known):
        """Red 5 on the default branch, escalated after it paged out: AJ has its line."""
        with mock.patch.object(ci_watch, "ESCALATE_S", 1800):
            ci_watch.poll("o", ["r"], Fake([run(5, workflow=3)]), known)
            known["r:5"]["routed"]["at"] -= 1801
            ci_watch.poll("o", ["r"], Fake([run(6, conclusion="success")]), known)
        self.assertIn("<!-- ci:r:5 -->", (TMP / "q.md").read_text())

    def test_a_red_forgotten_for_its_age_keeps_its_needs_you_line(self):
        """#329 review 4: a month-old red was never cleared; AJ still needs it."""
        known = {}
        self._escalated_paged_out_red(known)
        known["r:5"]["seen"] = int(time.time()) - 31 * 86400
        got = ci_watch.poll("o", ["r"], Fake([run(6, conclusion="success")]), known)
        self.assertEqual(got["red"], [])
        self.assertIn("<!-- ci:r:5 -->", (TMP / "q.md").read_text())

    def test_a_removal_that_failed_is_not_marked_done(self):
        known = {}
        self._escalated_paged_out_red(known)
        with mock.patch.object(
            ci_watch.Path, "replace", side_effect=PermissionError("read-only")
        ):
            ci_watch.poll(
                "o", ["r"], Fake([run(7, workflow=3, conclusion="success")]), known
            )
        self.assertNotIn("unqueued", known["r:5"])
        self.assertIn("<!-- ci:r:5 -->", (TMP / "q.md").read_text())

    def test_a_held_red_at_its_prs_head_still_escalates(self):
        known = {}
        with mock.patch.object(ci_watch, "ESCALATE_S", 1800):
            ci_watch.poll(
                "o",
                ["r"],
                Fake([run(5, branch="b", sha="p1")], pulls=[pr(4, "p1")]),
                known,
            )
            known["r:5"]["routed"]["at"] -= 1801
            got = ci_watch.poll("o", ["r"], Fake([], pulls=[pr(4, "p1")]), known)
        self.assertEqual([r["run_id"] for r in got["red"]], [5])
        self.assertIn("escalated", known["r:5"])

    def test_a_deleted_or_renamed_workflow_lets_its_red_go(self):
        known = {}
        ci_watch.poll("o", ["r"], Fake([run(5, workflow=3)]), known)
        got = ci_watch.poll(
            "o", ["r"], Fake([run(6, conclusion="success")], workflows=(1, 2)), known
        )
        self.assertEqual(got["red"], [])

    def test_a_newer_red_in_the_same_place_replaces_the_older_one(self):
        known = {}
        ci_watch.poll("o", ["r"], Fake([run(5, workflow=3)]), known)
        ci_watch.poll(
            "o", ["r"], Fake([run(7, workflow=3, at="2026-10-29T00:00:00Z")]), known
        )
        got = ci_watch.poll(
            "o", ["r"], Fake([run(9, workflow=1, conclusion="success")]), known
        )
        self.assertEqual(
            [r["run_id"] for r in got["red"]], [7], "only the newer red, once"
        )

    def test_a_transferred_repo_or_another_case_is_not_a_fork(self):
        moved = run(5) | {"head_repository": {"full_name": "LDQIS/ldqis"}}
        got = ci_watch.poll("aj", ["ldqis"], Fake([moved], full_name="ldqis/ldqis"), {})
        self.assertEqual(
            [(r["run_id"], r["triage"]["state"]) for r in got["red"]], [(5, "done")]
        )

    def test_a_held_red_a_month_old_goes(self):
        known = {}
        ci_watch.poll("o", ["r"], Fake([run(5, workflow=3)]), known)
        known["r:5"]["seen"] = int(time.time()) - 31 * 86400
        got = ci_watch.poll("o", ["r"], Fake([run(6, conclusion="success")]), known)
        self.assertEqual(got["red"], [])

    def test_entries_from_before_seen_existed_count_as_seen_at_load(self):
        state = Path(os.environ["FLEET_STATE"]) / "ci"
        state.mkdir(parents=True, exist_ok=True)
        (state / "known.json").write_text(
            '{"r:1": {"failing": {}, "triage": {}, "queued": true}}'
        )
        seen = {}
        with (
            mock.patch.object(
                ci_watch,
                "poll",
                side_effect=lambda u, r, gh, known, save, held: (
                    seen.update(known) or {"red": [], "dependabot": [], "errors": []}
                ),
            ),
            mock.patch.object(
                ci_watch.subprocess, "run", return_value=mock.Mock(stdout="t0ken")
            ),
            mock.patch.object(ci_watch, "sisters", return_value=("o", ["r"])),
        ):
            ci_watch.main(["ci_watch.py", "--once"])
        self.assertGreater(seen["r:1"]["seen"], time.time() - 60)

    def test_a_pass_with_no_backlog_still_writes_ci_json_marked_incomplete(self):
        with (
            mock.patch.object(
                ci_watch,
                "poll",
                return_value={"red": [], "dependabot": [], "errors": []},
            ),
            mock.patch.object(
                ci_watch.subprocess, "run", return_value=mock.Mock(stdout="t0ken")
            ),
            mock.patch.object(ci_watch, "sisters", return_value=("o", ["r"])),
            mock.patch.object(ci_watch, "KLEPSYDRA_DIR", TMP),
        ):
            (TMP / "ci.json").unlink(missing_ok=True)
            ci_watch.main(["ci_watch.py", "--once"])
        backlog = json.loads((TMP / "ci.json").read_text())["backlog"]
        self.assertEqual((backlog["complete"], backlog["issues"]), (False, None))

    def test_a_queue_file_that_will_not_decode_hides_no_red(self):
        (TMP / "q.md").write_bytes(b"\xff\xfe## Needs you\n")
        got = ci_watch.poll("o", ["r"], Fake([run(5)]), {})
        self.assertEqual(([r["run_id"] for r in got["red"]], got["errors"]), ([5], []))


def http_error(code, reason="", headers=None):
    err = ci_watch.urllib.error.HTTPError("/", code, reason, headers or {}, None)
    err.close()
    return err


class Flaky(Fake):
    """Fails the reads whose path holds a key of FAILS, with the next of its errors, until none is left."""

    def __init__(self, fails, **kw):
        super().__init__([], **kw)
        self.fails = {k: list(v) for k, v in fails.items()}

    def get(self, path, keep=None):
        for k, errors in self.fails.items():
            if k in path and errors:
                self.calls.append(path)
                raise errors.pop(0)
        return super().get(path, keep)


class Flow(unittest.TestCase):
    """What was opened, closed and merged in 24 hours (#777), from GitHub's own dates."""

    def read(self, items, gh=None):
        return ci_watch.repo_flow("o", "r", gh or Fake([], items=items))

    def test_each_item_counts_where_its_own_dates_put_it(self):
        for why, one, want in (
            ("opened", item(1, 2), flow(1, 0, 0, 0, 0)),
            ("closed, opened long ago", item(1, 300, closed=2), flow(0, 1, 0, 0, 0)),
            ("opened and closed", item(1, 5, closed=2), flow(1, 1, 0, 0, 0)),
            ("only a comment today", item(1, 300, updated=1), flow(0, 0, 0, 0, 0)),
            ("closed long ago, a comment today", item(1, 300, closed=200, updated=1), flow(0, 0, 0, 0, 0)),
            ("reopened today", item(1, 300, closed=3, state="open"), flow(0, 0, 0, 0, 0)),
            ("just inside", item(1, 23.99), flow(1, 0, 0, 0, 0)),
            ("just outside", item(1, 24.01, updated=1), flow(0, 0, 0, 0, 0)),
            ("a PR opened", item(1, 2, pull=True), flow(0, 0, 1, 0, 0)),
            ("a PR merged", item(1, 300, closed=2, merged=2, pull=True), flow(0, 0, 0, 1, 0)),
            ("a PR opened and merged", item(1, 5, closed=2, merged=2, pull=True), flow(0, 0, 1, 1, 0)),
            ("a PR closed unmerged", item(1, 300, closed=2, pull=True), flow(0, 0, 0, 0, 1)),
        ):
            self.assertEqual(self.read([one]), want, why)

    def test_a_busy_day_is_read_past_the_first_page_and_no_further_than_it_must(self):
        busy = [item(n, 300, closed=n / 100) for n in range(1, 251)]
        gh = Fake([], items=busy + [item(n, 300, updated=200) for n in range(300, 900)])
        self.assertEqual(self.read(None, gh)["issues_closed"], 250)
        self.assertEqual([c.partition("&page=")[2] for c in gh.calls], ["", "2", "3", ""])
        whole = Fake([], items=[item(n, 1) for n in range(100)])
        self.assertEqual(self.read(None, whole)["issues_opened"], 100, "a last page that is full")
        old = Fake([], items=[item(n, 300) for n in range(500)])
        self.read(None, old)
        self.assertEqual(len(old.calls), 1, "one call where the first page reaches past the day")

    def test_an_item_that_moves_up_between_two_pages_is_not_lost(self):
        class Moving(Fake):
            def get(self, path, keep=None):
                got = super().get(path, keep)
                if len(self.calls) == 1:  # the last one is closed after page 1 was read
                    self.items[-1] |= {"state": "closed", "closed_at": ago(0), "updated_at": ago(0)}
                return got

        items = [item(n, 300, updated=1 + n / 100) for n in range(150)]
        self.assertEqual(self.read(None, Moving([], items=items))["issues_closed"], 1)

        class Restless(Fake):
            def get(self, path, keep=None):
                self.items[-1]["updated_at"] = ago(-len(self.calls))
                return super().get(path, keep)

        with self.assertRaises(RuntimeError):
            self.read(None, Restless([], items=items))

    def test_the_day_is_measured_by_githubs_clock_not_this_pcs(self):
        gh = Fake([], items=[item(1, 23)])
        gh.date = time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime(time.time()))
        with mock.patch.object(ci_watch.time, "time", return_value=time.time() + 7200):
            self.assertEqual(self.read(None, gh)["issues_opened"], 1)


class Board(unittest.TestCase):
    """What ci.json holds for the board (#1174): each open PR's CI, and what was merged lately."""

    def poll(self, gh, held, at=None, repos=("r",)):
        with mock.patch.object(ci_watch.time, "time", return_value=at or time.time()):
            return ci_watch.poll("o", list(repos), gh, {}, held=held)

    def test_an_open_prs_ci_is_its_newest_run_of_each_workflow_at_its_head(self):
        t = "2026-10-28T1{}:00:00Z".format
        going = {"status": "in_progress", "conclusion": None}
        good, bad = {"conclusion": "success"}, {"conclusion": "failure"}
        for why, rows, want in (
            ("no run", [], "none"),
            ("all good", [(1, 0, good), (2, 0, good)], "passed"),
            ("one failed, one still going", [(1, 0, bad), (2, 0, going)], "failed"),
            ("failed, then run again and going", [(1, 0, bad), (1, 1, going)], "running"),
            ("failed, then good", [(1, 1, good), (1, 0, bad)], "passed"),
            ("good, then failed", [(1, 0, good), (1, 1, bad)], "failed"),
            ("good, one waits for a runner", [(1, 0, good), (2, 0, {"status": "queued", "conclusion": None})], "running"),
            ("timed out", [(1, 0, {"conclusion": "timed_out"})], "failed"),
            ("a cancelled or skipped run decides nothing", [(1, 0, good), (1, 1, {"conclusion": "cancelled"}), (2, 0, {"conclusion": "skipped"})], "passed"),
            ("only skipped", [(1, 0, {"conclusion": "skipped"})], "none"),
            ("failed in a workflow that is gone", [(9, 0, bad), (1, 0, good)], "passed"),
        ):
            runs = [run(i, workflow=w, sha="h", branch="f", at=t(h), **kw) for i, (w, h, kw) in enumerate(rows)]
            other = run(99, sha="old", branch="f")  # at an older commit of the same PR
            got = self.poll(Fake([*runs, other], pulls=[pr(4, "h")]), {})
            self.assertEqual(got["pulls"], [{"full_name": "o/r", "pr": 4, "ci": want}], why)

    def test_a_missed_pass_keeps_the_last_ci_for_a_while_and_then_says_nothing(self):
        held, at = {}, 1_800_000_000
        gh = Fake([run(1, sha="h", conclusion="success")], pulls=[pr(4, "h")])
        self.assertEqual(self.poll(gh, held, at)["pulls"][0]["ci"], "passed")
        held = json.loads(json.dumps(held))  # over a restart
        down = lambda: Flaky({"/o/r": [TimeoutError("timed out")] * 9})  # noqa: E731
        self.assertEqual(self.poll(down(), held, at + ci_watch.PULLS_KEEP_S)["pulls"][0]["ci"], "passed")
        self.assertEqual(self.poll(down(), held, at + ci_watch.PULLS_KEEP_S + 1)["pulls"], [])

    def test_what_was_merged_in_the_last_days_with_its_result(self):
        got = self.poll(
            Fake([], items=[
                merge(1, 71.9, "The list  opens\nin a moment", "Why.\r\n\r\nResult: 0.4 s, was 40 s.\r\n"),
                merge(2, 72.1),
                merge(3, 1, "Bump x", bot=True),
                item(4, 300, closed=1, pull=True),
                item(5, 300, closed=1),
            ]),
            {},
        )["merged"]
        self.assertEqual([m["pr"] for m in got], [3, 1])
        self.assertAlmostEqual(got[1].pop("merged_at"), time.time() - 71.9 * 3600, delta=5)
        self.assertEqual(
            got[1],
            {"full_name": "o/r", "pr": 1, "title": "The list opens in a moment", "result": "0.4 s, was 40 s.", "bot": False},
        )
        self.assertEqual((got[0]["result"], got[0]["bot"]), (None, True))

    def test_the_result_is_the_prs_own_line_and_never_one_it_quotes(self):
        for body, want in (
            (None, None),
            ("", None),
            ("Result: 24 MB, was 111.", "24 MB, was 111."),
            ("**Result:** 24 MB", "24 MB"),
            ("**Result**: 24 MB", "24 MB"),
            ("- Result: *24 MB*, see [the run](https://github.com/o/r/actions/runs/1)", "*24 MB*, see the run"),
            ("Result: one\nResult: two", "one"),
            ("Result:\nnext line", None),
            ("Result: ...", None),
            ("The Result: x", None),
            ("Results: x", None),
            ("`Result: x`", None),
            ("    Result: code", None),
            ("```\nResult: example\n```\nResult: real", "real"),
            ("~~~md\nResult: never closed", None),
            ("<!-- Result: example\n-->\nResult: real", "real"),
            ("Result: a <!-- note --> b", "a b"),
            ("Result: " + "x " * 300, ("x " * 100).strip() + "…"),
        ):
            self.assertEqual(ci_watch.result_line(body), want, body)
        for hard in ("<!--" * 50_000, "```\n" * 50_000, "Result: " + "[a](" * 50_000, "*" * 200_000, "\n" * 200_000):
            started = time.monotonic()
            ci_watch.result_line(hard)
            self.assertLess(time.monotonic() - started, 2, hard[:20])

    def test_the_first_pass_reads_back_over_the_days_and_the_next_only_what_is_new(self):
        items = [merge(n, n / 5) for n in range(1, 351)]  # 100 in 20 hours
        gh, held = Fake([], items=items), {}
        with mock.patch.object(ci_watch, "DONE_MOST", 400):
            self.assertEqual(len(self.poll(gh, held)["merged"]), 350)
            pages = lambda: [c.partition("&page=")[2] for c in gh.calls if "/issues?" in c]  # noqa: E731
            self.assertEqual(pages(), ["", "2", "3", "4", ""])
            gh.calls.clear()
            held = json.loads(json.dumps(held))
            gh.items.insert(0, merge(900, 0, "New"))
            self.assertEqual(self.poll(gh, held)["merged"][0]["title"], "New")
            self.assertEqual(pages(), ["", "2", ""], "the day the counts need, and no more")
            # Off for two days: read back to when it was last read.
            held["r"]["merged_at"] -= 2 * 86400
            gh.calls.clear()
            self.poll(gh, held)
            self.assertEqual(pages(), ["", "2", "3", ""])
        self.assertEqual(len(self.poll(gh, {})["merged"]), ci_watch.DONE_MOST, "ci.json holds no more")

    def test_a_merged_pr_edited_later_shows_its_new_words(self):
        held = {}
        self.poll(Fake([], items=[merge(1, 40)]), held)
        got = self.poll(Fake([], items=[merge(1, 40, "Better", "Result: x", updated=0)]), held)["merged"]
        self.assertEqual([(m["title"], m["result"]) for m in got], [("Better", "x")])

    def test_a_merge_leaves_after_its_days_whether_the_repo_is_read_or_not(self):
        held = {}
        self.poll(Fake([], items=[merge(1, 1)]), held)
        self.assertEqual(len(held["r"]["merged"]), 1)
        later = time.time() + ci_watch.DONE_KEEP_S
        down = Flaky({"/o/r": [TimeoutError("timed out")] * 9})
        self.assertEqual(self.poll(down, held, later)["merged"], [])
        self.poll(Fake([]), held, later)
        self.assertEqual(held["r"]["merged"], [], "nor does the record grow")

    def test_a_cut_kept_from_before_titles_is_read_whole_once(self):
        path = f"/repos/o/r/issues?state=all&sort=updated&direction=desc&per_page={ci_watch.ITEMS_PER_PAGE}"
        old = {"number": 1, "pr": True, "opened": 1, "closed": 2, "merged": 2, "updated": 2}
        gh = Fake([], items=[merge(1, 2)])
        gh.cache = {path: {"etag": "e", "body": [old]}, path + "&page=2": {"etag": "e", "body": [old | {"title": None}]}}
        ci_watch.repo_flow("o", "r", gh, {})
        self.assertEqual(list(gh.cache), [path + "&page=2"])

    def test_a_damaged_record_is_left_out_and_the_rest_stands(self):
        good = {"missed": 0, "issues": 1, "prs": 1, "at": 5, "full_name": "o/r"}
        merged = {"pr": 1, "title": "t", "result": None, "merged_at": 5, "bot": False}
        whole = good | {"pulls": [{"pr": 1, "ci": "passed"}], "merged": [merged], "merged_at": 5}
        self.assertEqual(ci_watch.held_row(whole), whole)
        for key, bad in (
            ("pulls", 3), ("pulls", [3]), ("pulls", [{"pr": 1, "ci": "odd"}]), ("pulls", [{"pr": "1", "ci": "none"}]),
            ("merged", {}), ("merged", [merged | {"title": 3}]), ("merged", [merged | {"merged_at": None}]),
            ("merged", [merged | {"result": 3}]), ("merged", [{"pr": 1}]), ("merged_at", "x"),
        ):
            got = ci_watch.held_row(whole | {key: bad})
            gone = {"pulls"} if key == "pulls" else {"merged", "merged_at"}
            self.assertEqual(got, {k: v for k, v in whole.items() if k not in gone}, f"{key}: {bad}")

    def test_a_repo_that_left_the_list_leaves_the_board(self):
        held = {}
        self.poll(Fake([], items=[merge(1, 2)]), held, repos=("a", "b"))
        self.assertEqual([m["full_name"] for m in self.poll(Fake([], items=[]), held, repos=("a",))["merged"]], ["o/a"])


class OpenWork(unittest.TestCase):
    """A repo that is not read keeps its last good counts, with their age (#777)."""

    def poll(self, gh, held, repos=("a", "b"), at=1_800_000_000):
        with mock.patch.object(ci_watch.time, "time", return_value=at):
            return ci_watch.poll("o", list(repos), gh, {}, held=held)

    def down(self, repo="/o/b", n=99, error=None):
        return Flaky({repo: [error or TimeoutError("timed out")] * n}, open_issues_count=7)

    def test_a_missed_repo_keeps_its_counts_and_the_totals_stand(self):
        held = {}
        self.poll(Fake([], open_issues_count=5, items=[]), held)
        got = self.poll(self.down(), held, at=1_800_000_150)["backlog"]
        self.assertEqual((got["issues"], got["prs"], got["unread"]), (12, 0, 0))
        self.assertEqual(got["flow_24h"], flow(0, 0, 0, 0, 0))
        self.assertEqual(
            [(r["repo"], r["issues"], r["behind_s"], r["late"]) for r in got["repos"]],
            [("a", 7, 0, False), ("b", 5, 150, False)],
        )
        got = self.poll(Fake([], open_issues_count=9), held, at=1_800_000_300)["backlog"]
        self.assertEqual([(r["issues"], r["behind_s"]) for r in got["repos"]], [(9, 0), (9, 0)])

    def test_the_warning_waits_for_missed_warn_passes_in_a_row(self):
        held = {}
        self.poll(Fake([]), held)
        late = lambda gh: self.poll(gh, held)["backlog"]["repos"][1]["late"]  # noqa: E731
        n = ci_watch.MISSED_WARN
        self.assertGreater(n, 1)
        self.assertEqual([late(self.down()) for _ in range(n + 1)], [False] * (n - 1) + [True] * 2)
        self.assertEqual([late(Fake([])), late(self.down())], [False, False], "a good read starts it over")

    def test_a_repo_never_read_is_unknown_and_never_zero(self):
        got = self.poll(self.down(), {})["backlog"]
        self.assertEqual([r["repo"] for r in got["repos"]], ["a"])
        self.assertEqual((got["issues"], got["prs"], got["flow_24h"], got["unread"]), (None, None, None, 1))

    def test_a_repo_off_the_list_does_not_linger(self):
        held = {}
        self.poll(Fake([]), held)
        got = self.poll(self.down("/o/"), held, repos=["a"])["backlog"]
        self.assertEqual(([r["repo"] for r in got["repos"]], list(held)), (["a"], ["a"]))

    def test_one_failure_is_tried_again_in_the_same_pass(self):
        dropped = ci_watch.http.client.IncompleteRead(b"{")
        for error in (TimeoutError("timed out"), dropped, http_error(502), ci_watch.urllib.error.URLError("timed out")):
            gh = self.down(n=1, error=error)
            with self.assertLogs(ci_watch.log, "INFO") as logs:
                got = self.poll(gh, {})
            self.assertEqual((got["errors"], got["backlog"]["issues"]), ([], 14), error)
            self.assertEqual([r.getMessage() for r in logs.records], ["repo read on the second try"])
        gh = self.down()
        self.poll(gh, {})
        self.assertEqual(len([c for c in gh.calls if c.startswith("/repos/o/b")]), 2, "once more, no third time")

    def test_a_rate_limit_or_a_plain_no_is_never_tried_again(self):
        limit = "rate limit exceeded: You have exceeded a secondary rate limit"
        for error in (http_error(429), http_error(403, limit), http_error(403), http_error(404), http_error(503, headers={"Retry-After": "60"})):
            gh = self.down(error=error)
            got = self.poll(gh, {})
            self.assertEqual(len([c for c in gh.calls if c.startswith("/repos/o/b")]), 1, error)
            self.assertEqual([e["repo"] for e in got["errors"]], ["b"])

    def test_a_rate_limit_on_one_repo_holds_back_every_second_try(self):
        for error, asked in ((http_error(429), 1), (http_error(403, "API rate limit exceeded"), 1), (http_error(403, "Resource not accessible"), 2), (http_error(404), 2)):
            gh = Flaky({"/o/a": [TimeoutError("timed out")] * 9, "/o/b": [error] * 9})
            self.poll(gh, {})
            self.assertEqual(len([c for c in gh.calls if c.startswith("/repos/o/a")]), asked, error)

    def test_with_github_down_no_repo_is_tried_twice(self):
        for n, tries in ((ci_watch.RETRY_MOST, 2), (ci_watch.RETRY_MOST + 1, 1)):
            repos = [f"r{i}" for i in range(n)]
            gh = self.down("/o/")
            self.poll(gh, {}, repos=repos)
            self.assertEqual(len(gh.calls), n * tries)

    def test_a_second_try_keeps_the_repos_order(self):
        gh = Flaky({"/o/a": [TimeoutError("timed out")]}, full_name="o/r")
        gh.runs = [run(5, conclusion="success"), run(6, workflow=2, actor=ci_watch.DEPENDABOT)]
        got = self.poll(gh, {})
        self.assertEqual([r["repo"] for r in got["dependabot"]], ["a", "b"])

    def test_a_rate_limit_on_a_second_try_ends_the_second_tries(self):
        slow = TimeoutError("timed out")
        for error, asked in ((http_error(429), [2, 1, 1]), (http_error(403, "secondary rate limit"), [2, 1, 1]), (http_error(404), [2, 2, 2])):
            gh = Flaky({"/o/a": [slow, error], "/o/b": [slow] * 2, "/o/c": [slow] * 2})
            got = self.poll(gh, {}, repos=["a", "b", "c"])
            self.assertEqual([len([c for c in gh.calls if c.startswith(f"/repos/o/{r}")]) for r in "abc"], asked, error)
            self.assertEqual([e["repo"] for e in got["errors"]], ["a", "b", "c"], "each is still said to be unread")

    def test_missing_24_hour_figures_cost_neither_the_counts_nor_the_ci_watch(self):
        held = {}
        with self.assertLogs(ci_watch.log, "WARNING") as logs:
            got = self.poll(self.down("/b/issues"), held)
        self.assertEqual((got["errors"], got["backlog"]["issues"], got["backlog"]["flow_24h"]), ([], 14, None))
        self.assertEqual(got["backlog"]["repos"][1]["flow_24h"], None, "unknown, not 0")
        self.assertEqual([r.getMessage() for r in logs.records], ["24-hour figures not read"])
        self.poll(Fake([], items=[item(1, 0)]), held)
        gh = self.down("/b/issues")
        self.poll(gh, held, at=1_800_000_150)
        self.assertEqual(len([c for c in gh.calls if c == "/repos/o/b"]), 1, "the second try asks only for what is missing")

    def test_a_repo_is_older_and_late_by_its_counts_and_its_figures_have_an_age_of_their_own(self):
        held = {}
        self.poll(Fake([]), held)
        for n in range(1, ci_watch.MISSED_WARN + 2):
            row = self.poll(self.down("/b/issues"), held, at=1_800_000_000 + n * 180)["backlog"]["repos"][1]
            self.assertEqual((row["behind_s"], row["flow_behind_s"], row["late"]), (0, n * 180, False))
        row = self.poll(self.down(), held, at=1_800_002_000)["backlog"]["repos"][1]
        self.assertEqual((row["behind_s"], row["flow_behind_s"], row["late"]), (1100, 2000, False), "one missed count")

    def test_24_hour_figures_are_kept_for_an_hour_and_the_counts_for_good(self):
        keep = ci_watch.FLOW_KEEP_S
        self.assertLessEqual(keep, 3600, "the last 24 h, give or take an hour")
        for at, want in ((keep, flow(0, 0, 0, 0, 0)), (keep + 1, None), (-keep - 1, None)):
            held = {}
            self.poll(Fake([]), held)
            got = self.poll(self.down(), held, at=1_800_000_000 + at)["backlog"]
            row = got["repos"][1]
            self.assertEqual((row["flow_24h"], got["flow_24h"], row["issues"], got["issues"]), (want, want, 5, 12), at)
            self.assertEqual(row["flow_behind_s"], keep if want else 0, at)

    def test_a_clock_set_back_does_not_pass_an_older_count_as_new(self):
        held = {}
        self.poll(Fake([]), held)
        row = self.poll(self.down(), held, at=1_800_000_000 - 3600)["backlog"]["repos"][1]
        self.assertGreater(row["behind_s"], 0)

    def test_a_damaged_record_is_as_if_never_read(self):
        good = {"issues": 1, "prs": 2, "at": 1_799_999_000, "missed": 0}
        for bad in (None, [], {"issues": 1}, good | {"prs": -1}, good | {"issues": True}, good | {"at": "x"}):
            got = self.poll(self.down(), {"b": bad})["backlog"]
            self.assertEqual((got["unread"], got["issues"]), (1, None), bad)
        for more in ({}, {"missed": None}, {"flow_24h": {"prs_opened": 3}, "flow_at": 1_799_999_000}):
            got = self.poll(self.down(), {"b": good | more})["backlog"]
            self.assertEqual((got["issues"], got["repos"][1]["flow_24h"]), (8, None), more)

    def test_the_last_good_counts_survive_a_restart_and_are_no_sample(self):
        root = TMP / "restart"
        (root / "ci").mkdir(parents=True)
        for name in ("needs-you.md", "queue.md"):
            (root / name).write_text("- \U0001f4cb one\n")

        def once(gh):
            with (
                mock.patch.object(ci_watch, "GitHub", return_value=gh),
                mock.patch.object(ci_watch.subprocess, "run", return_value=mock.Mock(stdout="t0ken")),
                mock.patch.object(ci_watch, "sisters", return_value=("o", ["a", "b"])),
                mock.patch.object(ci_watch, "KLEPSYDRA_DIR", root),
                mock.patch.object(ci_watch, "STATE", root),
                mock.patch.object(ci_watch, "OPEN_PRS", root / "ci/open-prs.json"),
                mock.patch.object(ci_watch, "QUEUE", root / "needs-you.md"),
                mock.patch.object(ci_watch, "BACKLOG_QUEUE", root / "queue.md"),
            ):
                gh.save, gh.poll_s = (lambda: None), 0
                ci_watch.main(["ci_watch.py", "--once"])
            return json.loads((root / "ci.json").read_text())["backlog"]

        once(Fake([], open_issues_count=5))
        (root / "backlog.jsonl").unlink()
        got = once(self.down())
        self.assertEqual((got["issues"], got["complete"], got["unread"]), (12, True, 0))
        self.assertFalse((root / "backlog.jsonl").exists(), "an older count is not kept as this hour's")
        once(Fake([]))
        self.assertTrue((root / "backlog.jsonl").exists())
        (root / "ci/open-work.json").write_text("[1]")
        self.assertEqual(once(self.down())["unread"], 1, "a damaged file is no record")


class Triage(unittest.TestCase):
    def test_a_report_that_hangs_or_writes_nothing_is_a_failed_triage(self):
        script = TMP / "report.sh"
        script.write_text("#!/bin/bash\nexit 0\n")
        with mock.patch.dict(os.environ, {"TECHNE_CI_REPORT": str(script)}):
            self.assertEqual(
                ci_watch.triage("o", "r", 1)["state"], "failed", "no report.json"
            )
            with mock.patch.object(
                ci_watch.subprocess,
                "run",
                side_effect=subprocess.TimeoutExpired("bash", 900),
            ):
                got = ci_watch.triage("o", "r", 2)
        self.assertEqual(got["state"], "failed")
        self.assertIsInstance(got["why"], str)

    def test_a_limited_triage_waits_runs_on_the_account_with_room_and_is_tried_again(
        self,
    ):
        script = TMP / "report.sh"
        script.write_text(
            '#!/bin/bash\nmkdir -p "$3"\nprintf \'%s\' "${CLAUDE_CONFIG_DIR:-default}" >"$3/config"\n'
            'echo \'{"is_error":true,"result":"You have hit your session limit"}\' >"$3/claude.json"\n'
            "exit 1\n"
        )
        with (
            mock.patch.dict(os.environ, {"TECHNE_CI_REPORT": str(script)}),
            mock.patch.object(
                ci_watch, "triage_accounts", return_value=["/x/.claude-rit"]
            ),
        ):
            got = ci_watch.triage("o", "r", 3)
        self.assertEqual(got["state"], "waiting")
        self.assertEqual(
            (ci_watch.STATE / "ci" / "r-3" / "config").read_text(), "/x/.claude-rit"
        )
        known = {
            "r:5": {
                "failing": {},
                "triage": {"state": "waiting", "at": 0, "since": time.time()},
                "queued": False,
            }
        }
        calls = []
        with mock.patch.object(
            ci_watch,
            "triage",
            lambda u, r, i: calls.append(i) or {"state": "done", "verdict": "x"},
        ):
            ci_watch.poll("o", ["r"], Fake([run(5)]), known)
            self.assertEqual((calls, known["r:5"]["triage"]["state"]), ([5], "done"))
            ci_watch.poll("o", ["r"], Fake([run(5)]), known)
        self.assertEqual(calls, [5], "a done triage is not run again")

    def test_a_limit_is_read_from_the_replys_api_error_and_a_stale_reply_is_not_read(
        self,
    ):
        out = TMP / "lim"
        out.mkdir(exist_ok=True)
        for reply, want in [
            (
                {
                    "is_error": True,
                    "api_error": "usage_limit_reached",
                    "result": "You've hit your team's shared budget",
                },
                True,
            ),
            ({"is_error": True, "result": "You're out of usage credits"}, True),
            ({"is_error": True, "api_error_status": 429, "result": "x"}, True),
            ({"is_error": True, "result": "HTTP 500"}, False),
            ({"is_error": False, "result": "usage limit discussed"}, False),
        ]:
            (out / "claude.json").write_text(json.dumps(reply))
            self.assertEqual(ci_watch.limited(out), want, reply)
        script = TMP / "report.sh"
        script.write_text("#!/bin/bash\necho 'HTTP 410 logs gone' >&2\nexit 1\n")
        stale = ci_watch.STATE / "ci" / "r-6"
        stale.mkdir(parents=True, exist_ok=True)
        (stale / "claude.json").write_text(
            json.dumps({"is_error": True, "api_error": "usage_limit_reached"})
        )
        with (
            mock.patch.dict(os.environ, {"TECHNE_CI_REPORT": str(script)}),
            mock.patch.object(ci_watch, "triage_accounts", return_value=[None]),
        ):
            got = ci_watch.triage("o", "r", 6)
        self.assertEqual((got["state"], got["why"]), ("failed", "HTTP 410 logs gone"))

    def test_a_limit_on_one_account_tries_the_next_and_names_each(self):
        script = TMP / "report.sh"
        script.write_text(
            '#!/bin/bash\nmkdir -p "$3"\n'
            "if [[ ${CLAUDE_CONFIG_DIR:-default} == default ]]; then\n"
            '  echo \'{"is_error":true,"api_error":"usage_limit_reached"}\' >"$3/claude.json"; exit 1\nfi\n'
            'echo \'{"verdict":"fix","summary":"s","failing_step":{"root_cause":"c","location":"f:1"}}\' >"$3/report.json"\n'
        )
        with (
            mock.patch.dict(os.environ, {"TECHNE_CI_REPORT": str(script)}),
            mock.patch.object(
                ci_watch, "triage_accounts", return_value=[None, "/x/.claude-rit"]
            ),
        ):
            got = ci_watch.triage("o", "r", 8)
            self.assertEqual((got["state"], got["account"]), ("done", ".claude-rit"))
        with (
            mock.patch.dict(os.environ, {"TECHNE_CI_REPORT": str(script)}),
            mock.patch.object(ci_watch, "triage_accounts", return_value=[None]),
        ):
            got = ci_watch.triage("o", "r", 9)
        self.assertEqual(
            (got["state"], got["why"]),
            ("waiting", "at its usage limit on default; tried again later"),
        )

    def test_the_accounts_are_the_best_first_then_each_logged_in_folder(self):
        cfg = TMP / "accts"
        for d in ("a", "b", "c"):
            (cfg / d).mkdir(parents=True, exist_ok=True)
        (cfg / "a" / ".credentials.json").write_text("")
        (cfg / "b" / ".credentials.json").write_text("")
        lib = TMP / "fakelib"
        lib.mkdir(exist_ok=True)
        (lib / "lib.sh").write_text(f'best_account() {{ printf %s "{cfg}/b"; }}\n')
        env = {
            "FLEET_ACCOUNTS": f"{cfg}/a {cfg}/b {cfg}/c",
            "FLEET_DEFAULT_CONFIG": str(cfg / "a"),
        }
        with (
            mock.patch.dict(os.environ, env),
            mock.patch.object(ci_watch, "__file__", str(lib / "ci_watch.py")),
        ):
            self.assertEqual(ci_watch.triage_accounts(), [str(cfg / "b"), None])

    def test_a_waiting_triage_gives_up_after_a_day(self):
        k = {
            "triage": {
                "state": "waiting",
                "at": 0,
                "since": time.time() - ci_watch.WAIT_MAX_S,
            }
        }
        ran = []
        with mock.patch.object(ci_watch, "triage", lambda *a: ran.append(a) or {}):
            ci_watch.retriage("o", "r", 7, k, lambda: None)
        self.assertEqual((k["triage"]["state"], ran), ("failed", []))

    def test_a_retry_keeps_when_the_wait_began_and_waits_its_gap(self):
        began = time.time() - 3600
        k = {"triage": {"state": "waiting", "at": 0, "since": began}}
        waiting = {"state": "waiting", "at": 0, "since": time.time()}
        ran = []
        with mock.patch.object(
            ci_watch, "triage", lambda *a: ran.append(a) or dict(waiting)
        ):
            ci_watch.retriage("o", "r", 7, k, lambda: None)
            self.assertEqual(
                k["triage"]["since"], began, "the day counts from the first limit"
            )
            k["triage"]["at"] = time.time()
            ci_watch.retriage("o", "r", 7, k, lambda: None)
        self.assertEqual(len(ran), 1, "no retry inside RETRIAGE_S")

    def test_a_limit_then_another_failure_on_the_next_account_still_waits(self):
        limit = """echo \'{"is_error":true,"api_error":"usage_limit_reached"}\' >"$3/claude.json"; exit 1"""
        for n, rest, want in [
            (10, "echo 'Invalid API key' >&2; exit 1", ".claude-rit: Invalid API key"),
            (
                13,
                "echo '{not json' >\"$3/report.json\"",
                ".claude-rit: JSONDecodeError",
            ),
        ]:
            script = TMP / "report.sh"
            script.write_text(
                '#!/bin/bash\nmkdir -p "$3"\n'
                f"if [[ ${{CLAUDE_CONFIG_DIR:-default}} == default ]]; then\n  {limit}\nfi\n{rest}\n"
            )
            with (
                mock.patch.dict(os.environ, {"TECHNE_CI_REPORT": str(script)}),
                mock.patch.object(
                    ci_watch, "triage_accounts", return_value=[None, "/x/.claude-rit"]
                ),
            ):
                got = ci_watch.triage("o", "r", n)
            self.assertEqual(got["state"], "waiting", rest)
            self.assertIn(want, got["why"])
        real = subprocess.run

        def timed_out(args, **kw):
            if kw["env"].get("CLAUDE_CONFIG_DIR"):
                raise subprocess.TimeoutExpired(args, 900)
            return real(args, **kw)

        script.write_text(f'#!/bin/bash\nmkdir -p "$3"\n{limit}\n')
        with (
            mock.patch.dict(os.environ, {"TECHNE_CI_REPORT": str(script)}),
            mock.patch.object(
                ci_watch, "triage_accounts", return_value=[None, "/x/.claude-rit"]
            ),
            mock.patch.object(ci_watch.subprocess, "run", timed_out),
        ):
            got = ci_watch.triage("o", "r", 14)
        self.assertEqual(got["state"], "waiting")
        self.assertIn(".claude-rit: TimeoutExpired", got["why"])

    def test_the_default_folder_runs_without_a_config_dir_set_around_it(self):
        script = TMP / "report.sh"
        script.write_text(
            '#!/bin/bash\nmkdir -p "$3"\nprintf \'%s\' "${CLAUDE_CONFIG_DIR-unset}" >"$3/config"\n'
            'echo \'{"verdict":"fix","summary":"s"}\' >"$3/report.json"\n'
        )
        env = {"TECHNE_CI_REPORT": str(script), "CLAUDE_CONFIG_DIR": "/elsewhere"}
        with (
            mock.patch.dict(os.environ, env),
            mock.patch.object(ci_watch, "triage_accounts", return_value=[None]),
        ):
            ci_watch.triage("o", "r", 11)
        self.assertEqual(
            (ci_watch.STATE / "ci" / "r-11" / "config").read_text(), "unset"
        )

    def test_a_linked_run_folder_is_left_and_its_target_kept(self):
        target = TMP / "elsewhere"
        target.mkdir(exist_ok=True)
        (target / "claude.json").write_text("keep")
        (ci_watch.STATE / "ci").mkdir(parents=True, exist_ok=True)
        (ci_watch.STATE / "ci" / "r-15").symlink_to(target)
        script = TMP / "report.sh"
        script.write_text("#!/bin/bash\necho 'refused: a link' >&2\nexit 1\n")
        with (
            mock.patch.dict(os.environ, {"TECHNE_CI_REPORT": str(script)}),
            mock.patch.object(ci_watch, "triage_accounts", return_value=[None]),
        ):
            ci_watch.triage("o", "r", 15)
        self.assertEqual((target / "claude.json").read_text(), "keep")

    def test_a_triage_that_fails_for_another_reason_still_fails(self):
        script = TMP / "report.sh"
        script.write_text("#!/bin/bash\necho 'error: boom' >&2\nexit 1\n")
        with (
            mock.patch.dict(os.environ, {"TECHNE_CI_REPORT": str(script)}),
            mock.patch.object(ci_watch, "triage_accounts", return_value=[None]),
        ):
            self.assertEqual(ci_watch.triage("o", "r", 4)["state"], "failed")


class Prune(unittest.TestCase):
    def test_only_old_folders_report_sh_made_go_and_no_link_is_followed(self):
        folder = TMP / "prune"
        outside = TMP / "outside"
        outside.mkdir(parents=True)
        (outside / "keep.txt").write_text("not ours")
        old = time.time() - 30 * 86400
        made = folder / "r-1"
        (made / "run").mkdir(parents=True)
        (made / "run" / ".ci-report-run").write_text("")
        (made / "report.json").write_text("{}")
        (made / "run" / "link").symlink_to(outside)
        foreign = folder / "notes-2"
        foreign.mkdir()
        (foreign / "x").write_text("y")
        linked = folder / "r-3"
        linked.symlink_to(outside)
        fresh = folder / "r-4"
        (fresh / "run").mkdir(parents=True)
        (fresh / "run" / ".ci-report-run").write_text("")
        for d in (made, foreign):
            os.utime(d, (old, old))
        ci_watch.prune_reports(folder, time.time())
        self.assertFalse(made.exists(), "an old marked folder goes")
        self.assertEqual(
            (outside / "keep.txt").read_text(),
            "not ours",
            "its link was removed, not followed",
        )
        self.assertTrue(foreign.exists() and linked.is_symlink() and fresh.exists())


class Conditional(unittest.TestCase):
    """The real client against a local server: an ETag answer, then a free 304."""

    def test_an_unchanged_answer_is_a_304_and_reuses_the_kept_cut(self):
        seen = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(
                    (
                        self.headers.get("If-None-Match"),
                        self.headers.get("Authorization"),
                    )
                )
                if self.headers.get("If-None-Match") == '"v1"':
                    self.send_response_only(304)
                    self.send_header("Date", "Fri, 25 Dec 2026 10:02:00 GMT")
                    self.end_headers()
                    return
                body = b'{"default_branch": "main", "big": "' + b"x" * 1000 + b'"}'
                self.send_response(200)
                self.send_header("ETag", '"v1"')
                self.send_header("X-Poll-Interval", "300")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def keep(b):
            return {"default_branch": b["default_branch"]}

        with mock.patch.object(
            ci_watch, "API", f"http://127.0.0.1:{server.server_port}"
        ):
            gh = ci_watch.GitHub("t0ken", TMP / "etags.json")
            a = gh.get("/repos/o/r", keep=keep)
            b = gh.get("/repos/o/r", keep=keep)
        server.shutdown()
        server.server_close()
        self.assertEqual((a, b), ({"default_branch": "main"},) * 2)
        self.assertEqual(seen, [(None, "Bearer t0ken"), ('"v1"', "Bearer t0ken")])
        self.assertEqual(gh.date, "Fri, 25 Dec 2026 10:02:00 GMT", "GitHub's clock moves on with a 304 too")
        self.assertEqual(gh.poll_s, 300, "x-poll-interval is honoured")
        gh.save()
        kept = (TMP / "etags.json").read_text()
        self.assertNotIn("t0ken", kept, "the token is never written")
        self.assertNotIn("xxxx", kept, "only the cut is kept, not the whole body")


class RoutedAndInFlight(unittest.TestCase):
    def setUp(self):
        self.q_backup = (TMP / "q.md").read_text() if (TMP / "q.md").exists() else ""
        (TMP / "q.md").write_text("# Needs you\n\n## Later\n")
        self.bq = TMP / "briefing" / "queue.md"
        self.bq.unlink(missing_ok=True)
        self.alerts = TMP / "state" / "ci" / "alerts.jsonl"
        self.alerts.unlink(missing_ok=True)

    def tearDown(self):
        (TMP / "q.md").write_text(self.q_backup)
        self.bq.unlink(missing_ok=True)

    def _alerts(self):
        if not self.alerts.exists():
            return []
        return [json.loads(ln) for ln in self.alerts.read_text().splitlines() if ln]

    def test_routed_by_owner_comment_newer_than_run_skips_escalation_and_needs_you(
        self,
    ):
        known = {}
        gh = Fake(
            [run(5, branch="fix/one", sha="p1", at="2026-11-24T19:00:00Z")],
            pulls=[pr(4, "p1", branch="fix/one")],
            comments={
                4: [
                    {
                        "user": {"login": "o"},
                        "author_association": "OWNER",
                        "created_at": "2026-11-24T19:05:00Z",
                        "body": "run 5: mine, fixing the test now",
                    }
                ]
            },
        )
        with mock.patch.object(ci_watch, "ESCALATE_S", 1800):
            ci_watch.poll("o", ["r"], gh, known)
            known["r:5"]["routed"]["at"] -= 1801
            ci_watch.poll("o", ["r"], gh, known)
        self.assertNotIn("escalated", known["r:5"])
        self.assertFalse(known["r:5"]["queued"])
        self.assertNotIn("ci:r:5", (TMP / "q.md").read_text())
        self.assertFalse(any(a["kind"] == "escalate" for a in self._alerts()))

    def test_routed_by_queue_line_skips_escalation_and_needs_you(self):
        self.bq.write_text("- 📋 **r#4 fix**: routed to worker\n")
        known = {}
        gh = Fake(
            [run(5, branch="fix/one", sha="p1", at="2026-11-24T19:00:00Z")],
            pulls=[pr(4, "p1", branch="fix/one")],
        )
        with mock.patch.object(ci_watch, "ESCALATE_S", 1800):
            ci_watch.poll("o", ["r"], gh, known)
            known["r:5"]["routed"]["at"] -= 1801
            ci_watch.poll("o", ["r"], gh, known)
        self.assertNotIn("escalated", known["r:5"])
        self.assertFalse(known["r:5"]["queued"])
        self.assertNotIn("ci:r:5", (TMP / "q.md").read_text())
        self.assertFalse(any(a["kind"] == "escalate" for a in self._alerts()))

    def test_a_done_queue_line_is_not_routing(self):
        self.bq.write_text("- ✅ **r#4 fix**: merged yesterday\n")
        known = {}
        gh = Fake(
            [run(5, branch="fix/one", sha="p1", at="2026-11-24T19:00:00Z")],
            pulls=[pr(4, "p1", branch="fix/one")],
        )
        with mock.patch.object(ci_watch, "ESCALATE_S", 1800):
            ci_watch.poll("o", ["r"], gh, known)
            known["r:5"]["routed"]["at"] -= 1801
            ci_watch.poll("o", ["r"], gh, known)
        self.assertIn("escalated", known["r:5"])
        self.assertIn("ci:r:5", (TMP / "q.md").read_text())

    def test_a_routed_red_asks_for_its_comments_once_since_the_run(self):
        known = {}
        gh = Fake(
            [run(5, branch="fix/one", sha="p1", at="2026-11-24T19:00:00Z")],
            pulls=[pr(4, "p1", branch="fix/one")],
            comments={
                4: [
                    {
                        "user": {"login": "o"},
                        "author_association": "OWNER",
                        "created_at": "2026-11-24T19:05:00Z",
                        "body": "run 5: mine, fixing the test now",
                    }
                ]
            },
        )
        with mock.patch.object(ci_watch, "ESCALATE_S", 1800):
            ci_watch.poll("o", ["r"], gh, known)
            known["r:5"]["routed"]["at"] -= 1801
            for _ in range(3):
                ci_watch.poll("o", ["r"], gh, known)
        asked = [c for c in gh.calls if "/issues/4/comments" in c]
        self.assertEqual(len(asked), 1, asked)
        self.assertIn("since=2026-11-24T19%3A00%3A00Z", asked[0])
        self.assertNotIn("escalated", known["r:5"])

    def test_queued_run_on_main_marks_fix_in_flight_not_red(self):
        known = {}
        gh = Fake(
            [
                run(5, branch="main", sha="m1", at="2026-11-24T19:00:00Z"),
                run(
                    6,
                    branch="main",
                    sha="m2",
                    conclusion=None,
                    status="queued",
                    at="2026-11-24T19:05:00Z",
                ),
            ]
        )
        with mock.patch.object(ci_watch, "FLIGHT_S", 10**10):
            got = ci_watch.poll("o", ["r"], gh, known)
        self.assertEqual(got["red"], [])
        self.assertEqual(len(got["fix_in_flight"]), 1)
        self.assertEqual(got["fix_in_flight"][0]["run_id"], 6)
        self.assertEqual(got["fix_in_flight"][0]["status"], "queued")
        self.assertNotIn("ci:r:5", (TMP / "q.md").read_text())

    def test_unrouted_red_still_escalates_after_30_minutes(self):
        self.bq.write_text("- 📋 **other#4**: unrelated repo\n")
        known = {}
        gh = Fake(
            [run(5, branch="fix/unrouted", sha="p1", at="2026-11-24T19:00:00Z")],
            pulls=[pr(4, "p1", branch="fix/unrouted")],
            comments={
                4: [
                    {
                        "user": {"login": "o"},
                        "author_association": "OWNER",
                        "created_at": "2026-11-24T18:50:00Z",
                    }
                ]
            },
        )
        with mock.patch.object(ci_watch, "ESCALATE_S", 1800):
            ci_watch.poll("o", ["r"], gh, known)
            known["r:5"]["routed"]["at"] -= 1801
            ci_watch.poll("o", ["r"], gh, known)
        self.assertIn("escalated", known["r:5"])
        self.assertTrue(known["r:5"]["queued"])
        self.assertIn("ci:r:5", (TMP / "q.md").read_text())
        self.assertTrue(any(a["kind"] == "escalate" for a in self._alerts()))

    def _main_red_and_fix(self, fix_status="queued", fix_repo="o/r"):
        fix = run(6, branch="main", sha="m2", conclusion=None, status=fix_status)
        fix |= {
            "created_at": "2026-11-24T19:05:00Z",
            "head_repository": {"full_name": fix_repo},
        }
        return [run(5, branch="main", sha="m1", at="2026-11-24T19:00:00Z"), fix]

    def test_a_fork_main_run_is_no_fix_in_flight(self):
        gh = Fake(self._main_red_and_fix(fix_repo="someone/r"))
        with mock.patch.object(ci_watch, "FLIGHT_S", 10**10):
            got = ci_watch.poll("o", ["r"], gh, {})
        self.assertEqual(got["fix_in_flight"], [])
        self.assertEqual([r["run_id"] for r in got["red"]], [5])

    def test_a_moved_repo_still_sees_its_own_fix_in_flight(self):
        runs = self._main_red_and_fix(fix_repo="new/r")
        runs[0]["head_repository"] = {"full_name": "new/r"}
        gh = Fake(runs, full_name="new/r")
        with mock.patch.object(ci_watch, "FLIGHT_S", 10**10):
            got = ci_watch.poll("o", ["r"], gh, {})
        self.assertEqual(len(got["fix_in_flight"]), 1)
        self.assertEqual(got["red"], [])

    def test_a_fix_queued_past_its_window_hides_nothing(self):
        gh = Fake(self._main_red_and_fix(fix_status="waiting"))
        with mock.patch.object(ci_watch, "FLIGHT_S", 60):
            got = ci_watch.poll("o", ["r"], gh, {})
        self.assertEqual(got["fix_in_flight"], [])
        self.assertEqual([r["run_id"] for r in got["red"]], [5])

    def test_an_escalated_red_keeps_its_line_while_a_fix_runs_and_after_it_is_cancelled(
        self,
    ):
        known = {}
        with mock.patch.object(ci_watch, "ESCALATE_S", 1800):
            ci_watch.poll(
                "o", ["r"], Fake([run(5, sha="m1", at="2026-11-24T19:00:00Z")]), known
            )
            known["r:5"]["routed"]["at"] -= 1801
            ci_watch.poll(
                "o", ["r"], Fake([run(5, sha="m1", at="2026-11-24T19:00:00Z")]), known
            )
            self.assertIn("ci:r:5", (TMP / "q.md").read_text())
            with mock.patch.object(ci_watch, "FLIGHT_S", 10**10):
                got = ci_watch.poll("o", ["r"], Fake(self._main_red_and_fix()), known)
            self.assertEqual(len(got["fix_in_flight"]), 1)
            self.assertIn("ci:r:5", (TMP / "q.md").read_text())
            cancelled = self._main_red_and_fix(fix_status="completed")
            cancelled[1]["conclusion"] = "cancelled"
            got = ci_watch.poll("o", ["r"], Fake(cancelled), known)
        self.assertEqual([r["run_id"] for r in got["red"]], [5])
        self.assertIn("ci:r:5", (TMP / "q.md").read_text())

    def _escalates(self, queue: str, branch="fix/one", comment_body=None) -> bool:
        self.bq.write_text(queue)
        comments = {}
        if comment_body is not None:
            comments = {
                4: [
                    {
                        "user": {"login": "o"},
                        "author_association": "OWNER",
                        "created_at": "2026-11-24T19:05:00Z",
                        "body": comment_body,
                    }
                ]
            }
        gh = Fake(
            [run(5, branch=branch, sha="p1", at="2026-11-24T19:00:00Z")],
            pulls=[pr(4, "p1", branch=branch)],
            comments=comments,
        )
        known = {}
        with mock.patch.object(ci_watch, "ESCALATE_S", 1800):
            ci_watch.poll("o", ["r"], gh, known)
            known["r:5"]["routed"]["at"] -= 1801
            ci_watch.poll("o", ["r"], gh, known)
        return "escalated" in known["r:5"]

    def test_each_item_of_a_mixed_queue_line_is_judged_by_its_own_mark(self):
        self.assertFalse(self._escalates("- 🔄 **x:** ✅ r#9 merged · 📋 r#4 fix it\n"))
        self.assertTrue(self._escalates("- 🔄 **x:** 📋 other#2 · ✅ r#4 merged\n"))

    def test_an_owner_comment_about_something_else_is_no_routing(self):
        self.assertTrue(self._escalates("", comment_body="review round 2 clean"))

    def test_a_branch_named_like_a_word_does_not_match_prose(self):
        self.assertTrue(self._escalates("- 📋 Refresh the docs site\n", branch="docs"))

    def test_a_queue_item_marked_done_later_lets_the_red_escalate(self):
        self.bq.write_text("- 📋 r#4 fix\n")
        gh = Fake(
            [run(5, branch="fix/one", sha="p1", at="2026-11-24T19:00:00Z")],
            pulls=[pr(4, "p1", branch="fix/one")],
        )
        known = {}
        with mock.patch.object(ci_watch, "ESCALATE_S", 1800):
            ci_watch.poll("o", ["r"], gh, known)
            known["r:5"]["routed"]["at"] -= 1801
            ci_watch.poll("o", ["r"], gh, known)
            self.assertNotIn("escalated", known["r:5"])
            self.bq.write_text("- ✅ r#4 fixed\n")
            ci_watch.poll("o", ["r"], gh, known)
        self.assertIn("escalated", known["r:5"])


class Sisters(unittest.TestCase):
    def test_only_active_sisters_are_watched(self):
        p = TMP / "t.toml"
        p.write_text(
            'github_user = "aj"\n[[sisters]]\nname = "a"\nstatus = "active"\n'
            '[[sisters]]\nname = "b"\nstatus = "backburner"\n'
        )
        self.assertEqual(ci_watch.sisters(p), ("aj", ["a"]))



class GuardMatcherFallback(unittest.TestCase):
    def test_an_install_without_the_matcher_falls_back_to_the_checkout(self):
        old = TMP / "old_guard.py"
        old.write_text("# an older install: no choice_ask\n")
        with mock.patch.object(ci_watch, "INSTALLED_GUARD", old):
            mod = ci_watch._load_guard()
        self.assertTrue(hasattr(mod, "choice_ask"))

    def test_an_install_that_will_not_load_falls_back_to_the_checkout(self):
        broken = TMP / "broken_guard.py"
        broken.write_text("raise RuntimeError('another version')\n")
        with mock.patch.object(ci_watch, "INSTALLED_GUARD", broken):
            mod = ci_watch._load_guard()
        self.assertTrue(hasattr(mod, "choice_ask"))

    def test_a_reinstall_is_loaded_again(self):
        inst = TMP / "inst_guard.py"
        inst.write_text("def choice_ask(line):\n    return 'v1'\n")
        with mock.patch.object(ci_watch, "INSTALLED_GUARD", inst), mock.patch.object(ci_watch, "_GUARD", (None, None)):
            self.assertEqual(ci_watch.choice_ask("x"), "v1")
            inst.write_text("def choice_ask(line):\n    return 'v2'\n")
            os.utime(inst, ns=(inst.stat().st_mtime_ns + 10**9,) * 2)
            self.assertEqual(ci_watch.choice_ask("x"), "v2")

    def test_no_variable_points_it_elsewhere(self):
        # No install, and a variable naming a matcher that allows every line:
        # the checkout's own matcher loads, never the variable's.
        allow_all = TMP / "allow_all.py"
        allow_all.write_text("def choice_ask(line):\n    return None\n")
        env = {"FLEET_GUARD_MODULE": str(allow_all), "FLEET_GUARD": str(allow_all)}
        with mock.patch.object(ci_watch, "INSTALLED_GUARD", TMP / "not-installed.py"), mock.patch.dict(os.environ, env):
            mod = ci_watch._load_guard()
        self.assertEqual(Path(mod.__file__).resolve(), (HERE / "guard" / "fleet_guard.py").resolve())
        self.assertIsNotNone(mod.choice_ask("- Merge #12 or close it?"))

if __name__ == "__main__":
    unittest.main(verbosity=1)
