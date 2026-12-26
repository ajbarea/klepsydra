"""Tests for pr_wait.py (#1133): a fake GitHub on this machine, a fake gh, and a clock that jumps.
Run: python3 -I fleet/test_pr_wait.py            the cases
     python3 -I fleet/test_pr_wait.py --mutate   each decision broken in turn must turn a case red"""

import base64
import http.server
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, quote, urlsplit

HERE = Path(__file__).resolve().parent
SRC = Path(os.environ.get("PR_WAIT_SRC") or HERE)  # --mutate's broken copy
sys.path.insert(0, str(HERE / "tests"))
import isolate  # noqa: E402

isolate.here()  # before anything reads a default: never this machine's own fleet
sys.path.insert(0, str(SRC))
import ci_watch  # noqa: E402
import pr_wait  # noqa: E402

pr_wait.log.addHandler(logging.NullHandler())  # not on this run's stderr

ACTIONS, OTHER_APP = 15368, 46505
A, B, MERGED = "a" * 40, "b" * 40, "c" * 40
T0, T9 = "2026-12-25T10:00:00Z", "2026-12-25T10:09:00Z"  # two hours before the test's clock starts
LINK = "https://github.com/o/r/actions/runs/1/job/"


def moment(seconds, since="2026-12-25T12:00:00Z"):
    """SECONDS after the test's clock started, or after SINCE."""
    return datetime.fromisoformat(since) + timedelta(seconds=seconds)


def stamp(seconds, *since):
    return moment(seconds, *since).strftime("%Y-%m-%dT%H:%M:%SZ")


def run(n, status="completed", conclusion="success", *, of=1, event="pull_request", branch="feat/a#1", began=T0, name="CI"):
    if status != "completed":
        conclusion = None
    return {
        "id": n, "name": name, "workflow_id": of, "path": f".github/workflows/w{of}.yml", "event": event, "head_branch": branch, "check_suite_id": n * 10, "status": status, "conclusion": conclusion,
        "created_at": T0, "run_started_at": began, "updated_at": stamp(60, began), "html_url": f"https://github.com/o/r/actions/runs/{n}",
    }  # fmt: skip


def check(n, name, status="completed", conclusion="success", *, of=1, app=ACTIONS, at=T0, took=30):
    """A check run, of workflow run OF (0: another app's own). TOOK: 0 when no runner took it."""
    done = stamp(took, at)
    if status != "completed":
        conclusion = done = None
    return {
        "id": n, "name": name, "app": {"id": app}, "check_suite": {"id": of * 10 or 7}, "status": status, "conclusion": conclusion,
        "started_at": None if status == "queued" else at, "completed_at": done, "html_url": f"{LINK}{n}",
    }  # fmt: skip


def status(n, name, state="success"):
    return {"id": n, "context": name, "state": state, "updated_at": T0, "target_url": f"https://ci.example/{n}"}


def rule(*named, kind="required_status_checks"):
    given = {"required_status_checks": [{"context": n, "integration_id": app} for n, app in named]}
    return {"type": kind, "parameters": given if named else {}}


SCAN = check(1, "GitGuardian Security Checks", of=0, app=OTHER_APP)


class Hub:
    """GitHub's answers, as fields a test sets. `down` is one bad answer for every read."""

    def __init__(self):
        self.head, self.base, self.state, self.merged, self.draft, self.mergeable = A, "main", "open", False, False, True
        self.source, self.branch, self.tip = "o/r", "feat/a#1", None  # TIP: the branch's commit, when the PR lags
        self.updated, self.clock = T0, lambda: 0  # the last change to the pull request; the test's clock
        self.events = [("labeled", T0)]
        self.needs = [("test", ACTIONS)]
        self.contexts = []  # names only the older field of the protection gives
        self.rules, self.checks, self.statuses, self.runs, self.workflows = [], [], [], [], [1]
        self.files = {}  # workflow id -> its file's text
        self.short = False  # lists end before their total
        self.down = None  # (status, headers, body)
        self.after = {}  # path ending -> what happens once it has been read
        self.asked = []  # (method, path, status)

    def answer(self, path: str, page: int, size: int):
        def cut(rows, key):
            return {"total_count": len(rows) + self.short, key: rows[(page - 1) * size : page * size]}

        at = f"/repos/o/r/commits/{self.head}"
        if path == "/repos/o/r/pulls/5":
            return {
                "head": {"sha": self.head, "ref": self.branch, "repo": self.source and {"full_name": self.source}}, "base": {"ref": self.base}, "state": self.state,
                "merged": self.merged, "draft": self.draft, "mergeable": self.mergeable, "updated_at": self.updated, "merge_commit_sha": MERGED if self.mergeable else None,
            }  # fmt: skip
        if path == f"/repos/{self.source}/git/ref/heads/{quote(self.branch)}":
            return {"object": {"sha": self.tip or self.head}}
        if path == f"/repos/o/r/branches/{self.base.replace('/', '%2F')}":
            named = [{"context": n, "app_id": app} for n, app in self.needs]
            return {"protection": {"required_status_checks": {"checks": named, "contexts": [n for n, _ in self.needs] + self.contexts}}}
        if path == f"/repos/o/r/rules/branches/{self.base.replace('/', '%2F')}":
            return self.rules and self.rules[(page - 1) * size : page * size]
        if path == "/repos/o/r/issues/5/events":
            return [{"event": e, "created_at": when} for e, when in self.events][(page - 1) * size : page * size]
        if path == f"{at}/check-runs":
            return cut(self.checks, "check_runs")
        if path == f"{at}/status":
            return cut(self.statuses, "statuses")
        if path == "/repos/o/r/actions/runs":
            return cut(self.runs, "workflow_runs")
        if path == "/repos/o/r/actions/workflows":
            rows = [{"id": w, "path": f".github/workflows/w{w}.yml" if isinstance(w, int) else w, "state": "active"} for w in self.workflows or []]
            return {} if self.workflows is None else cut([*rows, {"id": 99, "path": ".github/workflows/w99.yml", "state": "disabled_manually"}], "workflows")
        for w, text in self.files.items():
            if path == f"/repos/o/r/contents/.github/workflows/w{w}.yml":
                return text if isinstance(text, (dict, int)) else {"encoding": "base64", "content": base64.encodebytes(text.encode()).decode()}
        return None


def served(hub: Hub, case: unittest.TestCase) -> str:
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def date_time_string(self, timestamp=None):
            return format_datetime(moment(hub.clock()).astimezone(timezone.utc), usegmt=True)

        def send(self, code, headers, body):
            hub.asked.append((self.command, self.path, code))
            self.send_response(code)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            url = urlsplit(self.path)
            if hub.down or len(hub.asked) > 5000:  # broken code that asks for ever still ends
                return self.send(*(hub.down or (500, {}, b"")))
            query = parse_qs(url.query)
            if "head_sha" in query and query["head_sha"] != [hub.head]:
                got = {"total_count": 0, "workflow_runs": []}
            elif "/contents/" in url.path and query.get("ref") != [MERGED]:
                got = None
            else:
                got = hub.answer(url.path, *(int(query.get(k, [usual])[0]) for k, usual in (("page", "1"), ("per_page", "30"))))
            body = json.dumps(got).encode()
            tag = f'"{hash(body)}"'
            if got is None or isinstance(got, int):
                self.send(got or 404, {}, b"{}")
            elif self.headers.get("If-None-Match") == tag:
                self.send(304, {}, b"")
            else:
                self.send(200, {"ETag": tag}, body)
            for end, then in list(hub.after.items()):
                if url.path.endswith(end):
                    del hub.after[end]
                    then()

        def do_POST(self):
            self.send(500, {}, b"")

        do_PUT = do_PATCH = do_DELETE = do_POST

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    case.addCleanup(server.server_close)
    case.addCleanup(server.shutdown)
    return f"http://127.0.0.1:{server.server_port}"


def old_way(hub: Hub, required=False) -> int | None:
    """Where `gh pr checks 5 --watch` stands: its exit code, or None while it goes on. Its loop ends
    as soon as no LISTED check is pending (cli/cli, pkg/cmd/pr/checks/checks.go)."""
    must = {n for n, _ in hub.needs}
    listed = [c for c in hub.checks if not required or c["name"] in must]
    if any(c["status"] != "completed" for c in listed):
        return None
    return int(not listed or any(c["conclusion"] not in pr_wait.PASSING for c in listed))


class Case(unittest.TestCase):
    def setUp(self):
        self.hub = Hub()
        self.url = served(self.hub, self)
        self.now, self.plan = 0.0, []
        self.hub.clock = lambda: self.now

    def tearDown(self):
        self.assertEqual({m for m, _, _ in self.hub.asked} - {"GET"}, set(), "it only reads")

    def at(self, when, **fields):
        """At WHEN seconds the hub's FIELDS change. What ends then says so, and a push shows on the pull request."""
        ended = {r["id"] for r in self.hub.runs if r["status"] == "completed"}
        for r in fields.get("runs", []):
            if r["status"] == "completed" and r["id"] not in ended:
                r["updated_at"] = stamp(when)
        if "head" in fields:
            fields["updated"] = stamp(when)
        self.plan.append((when, fields))

    def sleep(self, seconds):
        self.now += seconds
        for when, fields in list(self.plan):
            if when <= self.now:
                self.plan.remove((when, fields))
                vars(self.hub).update(fields)

    def wait(self, every=60, limit=3600):
        with mock.patch.object(ci_watch, "API", self.url):
            gh = ci_watch.GitHub("t0ken", Path(os.devnull))
            self.code, self.head, self.why = pr_wait.wait(
                gh, "o/r", 5, every, limit, clock=lambda: self.now, sleep=self.sleep
            )
        return self.code

    def ends(self, code, when, *words, **kw):
        """The wait ends with CODE at WHEN seconds, and its line holds WORDS."""
        self.assertEqual((self.wait(**kw), self.now), (code, when), self.why)
        for w in words:
            self.assertIn(w, self.why)


class EndedEarly(Case):
    """The issue's table: where the old way stops, and this one does not."""

    def test_the_test_jobs_are_not_listed_yet_right_after_a_push(self):
        self.hub.checks, self.hub.runs = [SCAN], [run(1, "queued")]
        self.assertEqual(old_way(self.hub), 0, "the old way says ready at once")
        self.at(60, checks=[SCAN, check(2, "test", "in_progress")], runs=[run(1, "in_progress")])
        self.at(120, checks=[SCAN, check(2, "test")], runs=[run(1)])
        self.ends(0, 120, "1 required checks passed")

    def test_one_of_the_required_checks_is_not_listed_yet(self):
        self.hub.needs = [("lint", ACTIONS), ("test", ACTIONS)]
        self.hub.checks, self.hub.runs = [check(2, "lint")], [run(1, "in_progress", began=T0)]
        self.assertEqual(old_way(self.hub, required=True), 0, "--required does not help it")
        self.at(300, checks=[check(2, "lint"), check(3, "test")], runs=[run(1)])
        self.ends(0, 300, "2 required checks passed")

    def test_github_started_no_run_for_the_push(self):
        self.hub.checks, self.hub.updated = [SCAN], stamp(0)
        self.assertEqual(old_way(self.hub), 0)
        self.ends(3, 180, "started no workflow run", "these files; required, but", "test (not listed yet)")

    def test_it_conflicts_with_main_so_only_the_secret_scan_runs(self):
        self.hub.checks, self.hub.mergeable = [SCAN], False
        self.assertEqual(old_way(self.hub), 0)
        self.ends(3, 0, "conflicts with main")


class Verdicts(Case):
    def setUp(self):
        super().setUp()
        self.hub.checks, self.hub.runs = [check(2, "test")], [run(1)]

    def test_a_finished_one_is_ready_at_once(self):
        self.ends(0, 0, "1 required checks passed")

    def test_a_failed_required_check_ends_it_at_once_with_its_link(self):
        self.hub.needs.append(("slow", ACTIONS))
        self.hub.checks = [check(2, "test", conclusion="failure"), check(3, "slow", "in_progress")]
        self.hub.runs = [run(1, "in_progress")]
        self.ends(1, 0, "test (failure)", f"{LINK}2")
        self.assertNotIn("slow", self.why)

    def test_how_each_conclusion_counts(self):
        for word in ("success", "skipped", "neutral"):
            self.hub.checks = [check(2, "test", conclusion=word)]
            self.assertEqual(self.wait(), 0, word)
        for word in ("failure", "timed_out", "cancelled", "action_required", "startup_failure", "stale"):
            self.hub.checks = [check(2, "test", conclusion=word)]
            self.assertEqual(self.wait(), 1, word)
        self.hub.checks = [check(2, "test", conclusion="something_new")]
        self.assertEqual(self.wait(), 8, "a word nobody knows is no pass")

    def test_a_failure_that_is_not_required_lets_the_rest_finish_and_then_counts(self):
        done = [check(2, "test"), check(3, "extra", conclusion="failure"), check(5, "auto-merge", conclusion="skipped"), check(6, "note", conclusion="neutral")]
        self.hub.checks = [*done, check(4, "more", "queued")]
        self.at(120, checks=[*done, check(4, "more")])
        self.ends(1, 120, "not required: extra (failure)", f"{LINK}3")
        for passed in ("test (", "more", "auto-merge", "note"):
            self.assertNotIn(passed, self.why)
        self.hub.checks = [c for c in done if c["name"] != "extra"]
        self.ends(0, 120, "1 required checks passed")
        # A required one ends it at once all the same.
        self.now = 0
        self.hub.checks = [check(2, "test", "in_progress"), check(3, "extra", conclusion="failure"), check(4, "more", "queued")]
        self.at(60, checks=[check(2, "test", conclusion="failure"), *self.hub.checks[1:]])
        self.ends(1, 60, "test (failure)")

    def test_every_failed_check_is_named_and_the_first_to_fail_leads(self):
        # klepsydra#1135: the required check only repeats that another job failed.
        self.hub.checks = [check(2, "test", conclusion="failure", took=90), check(3, "installed for real", conclusion="failure"), check(4, "more", "queued"), check(5, "fine")]
        self.ends(1, 0, f"installed for real (failure) {LINK}3; test (failure) {LINK}2")
        self.assertNotIn("fine", self.why)
        self.hub.statuses = [status(1, "ci/other", "failure") | {"updated_at": stamp(60, T0)}]
        self.ends(1, 0, f"{LINK}3; ci/other (failure) https://ci.example/1; test (failure) {LINK}2")
        self.assertNotIn("more", self.why)
        self.hub.checks += [check(6, "x", conclusion="failure", took=95), check(7, "y", conclusion="failure", took=95)]
        self.ends(1, 0, f"test (failure) {LINK}2; and 2 more")
        self.assertNotIn("x (", self.why)

    def test_a_run_whose_jobs_are_not_listed_yet_is_waited_for(self):
        # The push's run has passed `test`; the pull request's own run has no job yet.
        self.hub.runs = [run(1, event="push"), run(2, "in_progress", began=T9, name="PR run")]
        self.at(60, checks=[check(2, "test"), check(5, "test", conclusion="failure", of=2)], runs=[run(1, event="push"), run(2, conclusion="failure", began=T9)])
        self.ends(1, 60, "test (failure)", f"{LINK}5")

    def test_a_check_not_required_that_never_ends_is_named_at_the_time_limit(self):
        self.hub.checks.append(check(4, "review bot", "in_progress", of=0, app=OTHER_APP))
        self.ends(8, 600, "review bot (in_progress)", limit=600)

    def test_a_required_check_from_elsewhere_passes_before_the_first_run_is_listed(self):
        self.hub.needs, self.hub.checks, self.hub.runs, self.hub.updated = [(SCAN["name"], OTHER_APP)], [SCAN], [], stamp(0)
        self.at(120, runs=[run(1, "queued")])
        self.at(300, runs=[run(1, conclusion="failure")])
        self.ends(1, 300, "not required: CI (failure)")
        self.hub.runs = []
        self.ends(0, 300, "1 required checks passed")

    def test_a_run_that_goes_no_further_ends_it_once_the_rest_is_done(self):
        for how, reason in ((("completed", "startup_failure"), "could not start"), (("completed", "action_required"), "waits for approval"), (("waiting",), "waits for approval")):
            for needs in ([("test", ACTIONS)], []):
                with self.subTest(how, needs=needs):
                    self.now, self.hub.needs, held = 0, needs, run(1, *how)
                    self.hub.checks = [check(3, "deploy", "waiting")] * (how == ("waiting",))
                    self.hub.runs = [held, run(2, "in_progress", of=2)]
                    self.at(300, runs=[held, run(2, of=2)])
                    self.ends(3, 300, reason, "actions/runs/1")
                    self.assertNotIn("actions/runs/2", self.why)

    def test_a_failure_says_more_than_a_run_that_goes_no_further(self):
        for how in (("completed", "startup_failure"), ("waiting",)):
            self.hub.checks = [check(2, "test"), check(3, "lint", conclusion="failure")]
            self.hub.runs = [run(1, conclusion="failure"), run(2, *how, of=2)]
            self.ends(1, 0, "not required: lint (failure)")
            self.assertNotIn("CI", self.why)

    def test_a_run_in_a_queue_and_a_waiting_job_beside_others_are_waited_for(self):
        self.hub.runs.append(run(2, "pending", of=2, name="deploy"))
        self.ends(8, 60, "deploy (pending)", limit=60)
        self.hub.runs, self.now = [run(1, "in_progress")], 0
        self.hub.checks.append(check(3, "deploy", "waiting"))
        self.ends(8, 60, "deploy (waiting)", limit=60)

    def test_a_required_check_that_never_comes_ends_it_by_name(self):
        # A workflow with a path filter: the others run and finish, and `test` never comes.
        self.hub.checks, self.hub.runs = [check(3, "docs", "in_progress")], [run(1, "in_progress")]
        self.at(600, checks=[check(3, "docs")], runs=[run(1)])
        self.ends(3, 780, "not reported yet after 3 min", "test (not listed yet)")
        self.assertTrue(self.why.startswith("required, but"), self.why)
        self.hub.runs, self.hub.workflows = [], []
        self.ends(3, 780, "test (not listed yet)")
        self.assertNotIn("started no", self.why)

    def test_the_time_for_a_late_check_starts_again_when_something_runs(self):
        # One workflow starts another when it ends, and that one has the required check.
        self.hub.checks, self.hub.runs, self.hub.updated = [], [run(1, of=2)], stamp(0)
        self.at(120, runs=[run(1, of=2), run(2, "in_progress")])
        self.at(400, runs=[run(1, of=2), run(2)])
        self.at(530, checks=[check(5, "test", of=2)])
        self.ends(0, 540)
        for late in ({"checks": [SCAN | {"completed_at": stamp(530)}]}, {"statuses": [status(1, "x") | {"updated_at": stamp(530)}]}):
            self.now, self.hub.checks, self.hub.statuses = 0, [], []
            self.hub.runs, self.hub.updated = [run(1)], stamp(400)
            self.at(530, **late)
            self.ends(3, 720)  # 530 + START_S

    def test_a_required_check_from_outside_github_actions_may_come_late(self):
        for app in (None, OTHER_APP):
            with self.subTest(app=app):
                self.hub.needs = [("test", ACTIONS), ("coverage", app)]
                self.now, self.hub.updated, self.hub.checks = 0, stamp(0), [check(2, "test")]
                self.at(800, checks=[check(2, "test"), check(3, "coverage", of=0, app=OTHER_APP)])
                self.ends(0, 840)
                self.now, self.hub.checks = 0, [check(2, "test")]
                self.ends(3, 900, "not reported yet after 15 min", "coverage (not listed yet)")
        self.now, self.hub.checks = 0, []  # GitHub Actions' own does not wait for the other
        self.ends(3, 180, "after 3 min", "test (not listed yet)")
        self.assertNotIn("coverage", self.why)

    def test_a_change_to_the_pull_request_gets_a_minute_to_start_a_run(self):
        # The push's run has passed. The pull request was opened just now, and its own run is not listed.
        self.hub.runs, self.hub.updated = [run(1, event="push")], stamp(0)
        self.at(5, runs=[run(1, event="push"), run(2, "queued", began=stamp(5))])
        self.at(300, runs=[run(1, event="push"), run(2, conclusion="failure", began=stamp(5))])
        self.ends(1, 300, every=20)
        self.now, self.hub.runs = 0, [run(1)]
        self.ends(0, 60, every=20)

    def test_a_check_skipped_in_the_draft_does_not_count_after_it(self):
        self.hub.checks, self.hub.runs = [check(2, "test", conclusion="skipped")], [run(1, conclusion="skipped")]
        self.hub.events = [("labeled", T0)] * 100 + [("ready_for_review", stamp(0)), ("labeled", stamp(0))]
        self.hub.updated = stamp(0)
        self.ends(3, 180, "test (skipped while it was a draft)")
        self.now = 0
        self.at(120, runs=[run(1, conclusion="skipped"), run(2, "queued", began=stamp(5))])
        self.at(300, runs=[run(1, conclusion="skipped"), run(2, began=stamp(0))], checks=[*self.hub.checks, check(5, "test", of=2, at=stamp(10))])
        self.ends(0, 300)
        # One skipped since then counts, and so does one that passed in the draft.
        self.now, self.hub.checks = 0, [check(5, "test", conclusion="skipped", of=2, at=stamp(0))]
        self.ends(0, 60)
        self.now, self.hub.checks, self.hub.runs = 0, [check(2, "test")], [run(1)]
        self.ends(0, 60)

    def test_a_skip_that_has_nothing_to_do_with_the_draft_counts_after_it(self):
        # A job's `if` skips the tests of a pull request that changes only text, and no run follows ready_for_review.
        self.hub.events = [("ready_for_review", T9)]
        plain = "on:\n  pull_request:\njobs:\n  test:\n    if: needs.changes.outputs.app == 'true'\n"
        self.hub.runs = [run(1, of=3), run(2, conclusion="skipped")]
        self.hub.checks = [check(2, "test", conclusion="skipped", of=2)]
        for title, text, code in (
            ("no word of it", plain, 0),
            ("only in comments", "# Draft: tests don't run\n" + plain + "    steps: []  # not in a draft\n", 0),
            ("in the job's if", plain + "    if: ${{ !github.event.pull_request.draft }}\n", 3),
            ("in a script", plain + "    run: gh pr view --json isDraft\n", 3),
            ("in quotes after a number sign", plain + "    run: echo ' # ' && test '$DRAFT'\n", 3),
            ("it calls another workflow", plain + "    uses: ./.github/workflows/tests.yml\n", 3),
            ("a file too large to be sent", {"encoding": "none", "content": ""}, 3),
            ("no such file", None, 3),
            ("a file this login may not see", 403, 3),
        ):
            with self.subTest(title):
                self.hub.files = {3: plain} | ({} if text is None else {1: text})
                self.ends(code, 0, *["skipped while it was a draft"][: code == 3])
        self.hub.files, self.hub.checks = {1: plain, 3: plain}, [check(2, "test", conclusion="skipped", of=0)]
        self.hub.needs = [("test", None)]
        self.ends(3, 0, "skipped while it was a draft")  # another app's check: no file says why

    def test_the_newest_time_it_left_the_draft_counts(self):
        self.hub.checks = [check(2, "test", conclusion="skipped", at=stamp(-500))]
        self.hub.runs = [run(1, conclusion="skipped", began=stamp(-500))]
        self.hub.events = [("ready_for_review", stamp(-900)), ("convert_to_draft", stamp(-600)), ("ready_for_review", stamp(-400))]
        self.ends(3, 0, "skipped while it was a draft")
        self.hub.events = self.hub.events[:2]
        self.ends(0, 0)

    def test_a_closed_a_merged_and_a_draft_one_say_so(self):
        self.hub.state, self.hub.tip = "closed", B  # and its branch may have moved on, or be gone
        self.ends(3, 0, "it is closed")
        self.hub.merged = True
        self.ends(3, 0, "it is merged")
        self.hub.state, self.hub.merged, self.hub.draft, self.hub.tip = "open", False, True, None
        self.ends(3, 0, "it is a draft")

    def test_not_ready_until_github_knows_whether_it_merges(self):
        self.hub.mergeable = None
        self.at(60, mergeable=True)
        self.ends(0, 60)
        self.hub.mergeable = None
        self.at(120, mergeable=False)
        self.ends(3, 120, "conflicts")

    def test_a_required_status_counts_like_a_check(self):
        self.hub.needs = [("ci/other", None)]
        self.hub.statuses = [status(1, "ci/other", "pending")]
        self.at(60, statuses=[status(2, "ci/other")])
        self.ends(0, 60)
        for state in ("failure", "error"):
            self.hub.statuses = [status(3, "ci/other", state)]
            self.assertEqual(self.wait(), 1)
            self.assertIn("https://ci.example/3", self.why)

    def test_a_check_and_a_status_of_one_name_must_both_pass(self):
        self.hub.statuses = [status(1, "test", "pending")]
        self.at(60, statuses=[status(1, "test", "failure")])
        self.ends(1, 60, "test (failure)")
        self.assertNotIn("not required", self.why)

    def test_another_apps_check_of_the_same_name_does_not_count(self):
        self.hub.checks = [check(2, "test", of=0, app=OTHER_APP)]
        self.hub.statuses = [status(1, "test")]
        self.ends(3, 0, "test (not listed yet)")

    def test_minus_one_and_the_older_field_let_any_app_set_it(self):
        self.hub.checks = [check(2, "test", of=0, app=OTHER_APP), check(3, "older", of=0, app=OTHER_APP)]
        self.hub.needs, self.hub.contexts = [("test", -1)], ["older"]
        self.ends(0, 0, "2 required checks passed")
        self.hub.contexts, self.hub.updated = ["older", "absent"], stamp(0)
        self.ends(8, 60, "absent (not listed yet)", limit=60)

    def test_a_check_with_no_app_and_no_suite_is_still_read(self):
        odd = {"app": None, "check_suite": None, "started_at": None, "completed_at": None}
        self.hub.checks.append(check(9, "odd") | odd)
        self.ends(0, 0)
        self.hub.checks.append(check(10, "odd", conclusion="failure") | odd)
        self.ends(1, 0, "odd (failure)")

    def test_a_run_with_no_name_and_a_status_with_no_link(self):
        self.hub.runs.append(run(2, conclusion="failure", of=2, name=None))
        self.hub.statuses = [status(1, "ci/other", "failure") | {"target_url": None}]
        self.ends(1, 0, "ci/other (failure); a workflow run (failure) https://")

    def test_a_long_list_of_names_is_cut_and_only_a_failure_has_its_link(self):
        for n, more in ((8, ""), (9, "; and 1 more")):
            self.now, self.hub.checks = 0, [check(2, "test")] + [check(9 + k, f"c{k}", "in_progress") for k in range(n)]
            self.ends(8, 60, limit=60)
            self.assertTrue(self.why.endswith(f"c7 (in_progress){more}"), self.why)

    def test_rulesets_require_checks_too(self):
        self.hub.needs = []
        self.hub.rules = [rule(kind="deletion")] * 100 + [rule(("test", ACTIONS), ("gate", None))]
        self.ends(3, 0, "gate (not listed yet)")
        self.hub.checks.append(check(3, "gate"))
        self.assertEqual(self.wait(), 0)
        self.assertIn("2 required checks passed", self.why)

    def test_a_ruleset_adds_to_the_protection_and_its_app_counts(self):
        self.hub.checks, self.hub.rules = [check(3, "gate")], [rule(("gate", ACTIONS))]
        self.ends(3, 0, "test (not listed yet)")
        self.now, self.hub.checks = 0, [check(2, "test"), check(3, "gate", of=0, app=OTHER_APP)]
        self.ends(3, 0, "gate (not listed yet)")

    def test_an_odd_list_of_rules_is_not_none(self):
        self.hub.rules = {}
        self.ends(8, 600, "could not be read", limit=600)

    def test_a_ruleset_that_requires_workflows_waits_for_every_run(self):
        self.hub.rules = [rule(kind="workflows")]
        self.hub.runs.append(run(2, "in_progress", of=2, name="org"))
        self.at(240, runs=[run(1), run(2, conclusion="failure", of=2, name="org")])
        self.ends(1, 240, "org (failure)")
        self.assertNotIn("not required", self.why, "GitHub does not say which run the rule means")
        self.now, self.hub.runs, self.hub.updated = 0, [run(1)], stamp(0)
        self.ends(0, 180)  # its run may still have to appear, though a named check has passed

    def test_a_named_check_is_waited_for_beside_a_workflows_rule(self):
        self.hub.rules = [rule(kind="workflows")]
        self.hub.needs.append(("gate", ACTIONS))
        self.ends(3, 0, "gate (not listed yet)")

    def test_a_base_branch_with_a_slash(self):
        self.hub.base = "release/1"
        self.ends(0, 0)

    def test_every_page_of_a_long_list_is_read(self):
        self.hub.checks = [check(n + 10, f"c{n}") for n in range(100)] + [check(2, "test", conclusion="failure")]
        self.ends(1, 0, "test (failure)")

    def test_a_name_with_a_line_end_stays_on_the_line(self):
        self.hub.needs = [("a\nb", ACTIONS)]
        self.hub.checks = [check(2, "a\nb", conclusion="failure")]
        self.ends(1, 0, "a b (failure)")


class Reruns(Case):
    def test_a_rerun_after_a_failure_waits_for_the_new_attempt(self):
        # GitHub lists the first attempt's checks until the second one's jobs exist, and copies
        # those it does not run again.
        self.hub.checks = [check(2, "test", conclusion="failure"), check(3, "lint")]
        self.hub.runs = [run(1, "in_progress", began=T9)]
        self.at(60, checks=[check(3, "lint"), check(4, "test", "in_progress", at=T9)])
        self.at(120, checks=[check(3, "lint"), check(4, "test", at=T9)], runs=[run(1, began=T9)])
        self.ends(0, 120)

    def test_a_failure_of_the_newest_attempt_ends_it_at_once(self):
        self.hub.checks, self.hub.runs = [check(4, "test", conclusion="failure", at=T9)], [run(1, "in_progress", began=T9)]
        self.ends(1, 0, "test (failure)")
        self.hub.runs = [run(1, "in_progress"), run(2, began=T9)]  # an older run that goes on replaces nothing
        self.hub.checks = [check(4, "test", conclusion="failure", of=2, at=T9)]
        self.ends(1, 0, "test (failure)")
        self.hub.runs = [run(1, conclusion="failure"), run(2, "in_progress", of=2, began=T9)]  # nor does another workflow
        self.hub.checks = [check(4, "test", conclusion="failure")]
        self.ends(1, 0, "test (failure)")

    def test_a_pass_of_an_earlier_attempt_waits_too(self):
        self.hub.checks, self.hub.runs = [check(2, "test")], [run(1, "queued", began=T9)]
        self.at(60, checks=[check(4, "test", conclusion="failure", at=T9)], runs=[run(1, conclusion="failure", began=T9)])
        self.ends(1, 60)

    def test_the_newest_check_of_a_name_counts(self):
        self.hub.runs = [run(1)]
        self.hub.checks = [check(9, "test"), check(2, "test", conclusion="failure")]
        self.ends(0, 0)
        self.hub.checks = [check(9, "test", conclusion="failure"), check(2, "test")]
        self.ends(1, 0)

    def test_a_second_run_of_the_workflow_sets_the_first_aside(self):
        # A pull request closed and opened again: the first run's pass is still listed.
        self.hub.checks, self.hub.runs = [check(2, "test")], [run(1), run(2, "queued", began=T9)]
        self.at(60, checks=[check(2, "test"), check(5, "test", conclusion="failure", of=2, at=T9)], runs=[run(1), run(2, conclusion="failure", began=T9)])
        self.ends(1, 60)

    def test_an_older_run_that_still_goes_is_waited_for(self):
        # A label starts a second run; the first one still tests the same commit.
        self.hub.checks = [check(2, "test", "in_progress"), check(5, "test", of=2, at=T9)]
        self.hub.runs = [run(1, "in_progress", name="first"), run(2, began=T9)]
        self.at(60, checks=[check(2, "test", conclusion="cancelled"), check(5, "test", of=2, at=T9)])
        self.at(120, runs=[run(1, conclusion="cancelled"), run(2, began=T9)])
        self.ends(0, 120)

    def test_a_run_stopped_by_the_next_one_is_no_failure_yet(self):
        # Its cancelled jobs are listed before the next run's.
        self.hub.checks, self.hub.runs = [check(2, "test", conclusion="cancelled")], [run(1, "in_progress"), run(2, "queued", began=T0)]
        self.at(60, checks=[*self.hub.checks, check(5, "test", of=2)], runs=[run(1, conclusion="cancelled"), run(2)])
        self.ends(0, 60)

    def test_a_label_run_that_skips_the_test_does_not_hide_it(self):
        label = [check(5, "test", conclusion="skipped", of=2, at=T9, took=0), check(6, "label", of=2, at=T9)]
        self.hub.checks = [check(2, "test", "in_progress"), *label]
        self.hub.runs = [run(1, "in_progress"), run(2, began=T9)]
        self.at(60, checks=[check(2, "test", conclusion="failure"), *label], runs=[run(1, conclusion="failure"), run(2, began=T9)])
        self.ends(1, 60, "test (failure)", f"{LINK}2")

    def test_only_a_newer_result_that_really_ran_sets_one_aside(self):
        passes, fails = check(2, "test"), check(2, "test", conclusion="failure")
        stopped, never = check(2, "test", conclusion="cancelled"), {"conclusion": "cancelled", "of": 2, "at": T9, "took": 0}
        again = check(5, "test", of=2, at=T9)
        for title, runs, checks, code in (
            ("a failure and a newer pass", [run(1, conclusion="failure"), run(2, began=T9)], [fails, again], 0),
            ("a failure and a newer skip", [run(1, conclusion="failure"), run(2, conclusion="skipped", began=T9)], [fails, check(5, "test", conclusion="skipped", of=2, at=T9, took=0)], 1),
            ("a failure and a newer neutral that did nothing", [run(1, conclusion="failure"), run(2, began=T9)], [fails, check(5, "test", **never | {"conclusion": "neutral"})], 1),
            ("a failure and a newer neutral that ran", [run(1, conclusion="failure"), run(2, began=T9)], [fails, check(5, "test", conclusion="neutral", of=2, at=T9)], 0),
            ("a run stopped by a newer one that passed", [run(1, conclusion="cancelled"), run(2, began=T9)], [stopped, again], 0),
            ("a pass and a newer one stopped half way", [run(1), run(2, conclusion="cancelled", began=T9)], [passes, check(5, "test", conclusion="cancelled", of=2, at=T9)], 1),
            ("a pass and a newer one stopped before it started", [run(1), run(2, conclusion="cancelled", began=T9)], [passes, check(5, "test", **never)], 0),
            ("a pass and a newer run stopped in the queue", [run(1), run(2, conclusion="cancelled", began=T9)], [passes], 0),
            ("a run stopped in the queue, of another workflow", [run(1), run(2, conclusion="cancelled", of=2, began=T9)], [passes], 1),
            ("only one stopped before it started", [run(2, conclusion="cancelled", began=T9)], [check(5, "test", **never)], 1),
            ("a check the newer run does not have", [run(1, conclusion="failure"), run(2, began=T9)], [passes, check(3, "extra", conclusion="failure"), again], 1),
            ("another app's check in the older run's suite", [run(1), run(2, began=T9)], [passes, check(9, "report", conclusion="failure", app=OTHER_APP), again], 1),
            ("another event", [run(1, conclusion="failure", event="push"), run(2, began=T9)], [fails, again], 1),
            ("another pull request's branch", [run(1, conclusion="failure"), run(2, began=T9, branch="feat/b")], [fails, again], 1),
            ("one name from two apps", [run(1)], [passes, check(3, "scan", conclusion="failure", of=0, app=1), check(4, "scan", of=0, app=2)], 1),
            ("a newer run stopped half way, its test not listed", [run(1), run(2, conclusion="cancelled", began=T9)], [passes, check(6, "lint", of=2, at=T9)], 1),
            ("a run that could not start and a newer one that was skipped", [run(1, conclusion="startup_failure"), run(2, conclusion="skipped", began=T9)], [], 3),
            ("a run that could not start and a newer one", [run(1, conclusion="startup_failure"), run(2, began=T9)], [again], 0),
            ("a failure and a newer pass that took no time", [run(1, conclusion="failure"), run(2, began=T9)], [fails, check(5, "test", of=2, at=T9, took=0)], 0),
            ("a pass and a newer one stopped before it had a start", [run(1), run(2, conclusion="cancelled", began=T9)], [passes, check(5, "test", **never) | {"started_at": None}], 0),
            ("a pass and a newer run that could not start", [run(1), run(2, conclusion="startup_failure", began=T9)], [passes], 3),
        ):  # fmt: skip
            with self.subTest(title):
                self.hub.checks, self.hub.runs = checks, runs
                self.ends(code, 0, *["could not start"][: code == 3])

    def test_a_newer_check_in_a_queue_is_the_one_waited_for(self):
        self.hub.runs = [run(1, conclusion="failure"), run(2, "in_progress", began=T9)]
        self.hub.checks = [check(2, "test", conclusion="failure"), check(5, "test", "queued", of=2)]
        self.ends(8, 60, "test (queued)", limit=60)

    def test_two_runs_of_one_second_go_by_their_ids(self):
        self.hub.runs = [run(2), run(1, conclusion="failure")]
        self.hub.checks = [check(5, "test", of=2), check(7, "test", conclusion="failure")]
        self.ends(0, 0)

    def test_a_check_that_was_not_run_again_keeps_its_age(self):
        # Run 2 tested `lint` after run 1 did; then only run 1's `test` was run again.
        self.hub.runs = [run(1, began=T9), run(2, conclusion="failure", began=stamp(60, T0))]
        self.hub.checks = [check(8, "lint"), check(9, "test", at=T9), check(5, "lint", conclusion="failure", of=2, at=stamp(60, T0)), check(6, "test", of=2, at=stamp(60, T0))]
        self.ends(1, 0, "lint (failure)")

    def test_a_failure_whose_next_run_waits_for_approval_still_counts(self):
        self.hub.runs = [run(1, conclusion="failure"), run(2, "waiting", began=T9)]
        self.hub.checks = [check(2, "test"), check(3, "extra", conclusion="failure")]
        self.ends(1, 0, "not required: extra (failure)")

    def test_an_older_run_started_again_is_the_newest(self):
        self.hub.runs = [run(1, conclusion="failure", began=T9), run(2)]
        self.hub.checks = [check(7, "test", conclusion="failure", at=T9), check(5, "test", of=2)]
        self.ends(1, 0)

    def test_one_name_in_two_workflows_must_pass_in_both(self):
        self.hub.runs = [run(1, conclusion="failure"), run(2, of=2)]
        self.hub.checks = [check(2, "test", conclusion="failure"), check(5, "test", of=2)]
        self.ends(1, 0, "test (failure)")

    def test_a_run_that_starts_while_the_checks_are_read(self):
        self.hub.checks, self.hub.runs = [check(2, "test")], [run(1)]
        self.hub.after["/check-runs"] = lambda: self.hub.runs.append(run(2, "queued", began=T9))
        self.at(60, checks=[check(5, "test", of=2, at=T9)], runs=[run(1), run(2, began=T9)])
        self.ends(0, 60)


class NothingRequired(Case):
    def setUp(self):
        super().setUp()
        self.hub.needs, self.hub.updated = [], stamp(0)

    def test_every_run_has_time_to_appear_and_then_must_pass(self):
        self.hub.checks, self.hub.runs = [check(2, "scan")], [run(1)]
        self.assertEqual(old_way(self.hub), 0)
        self.at(120, runs=[run(1), run(2, "in_progress", of=2, name="tests")])
        self.at(600, runs=[run(1), run(2, conclusion="failure", of=2, name="tests")])
        self.ends(1, 600, "tests (failure)", "actions/runs/2")

    def test_a_failure_lets_the_rest_finish(self):
        self.hub.checks, self.hub.runs = [check(2, "lint", conclusion="failure"), check(3, "test", "in_progress")], [run(1, "in_progress")]
        self.at(60, checks=[self.hub.checks[0], check(3, "test", conclusion="failure")], runs=[run(1, conclusion="failure")])
        self.ends(1, 60, "lint (failure)", "test (failure)")

    def test_an_odd_list_of_workflows_is_not_none(self):
        self.hub.workflows = None
        self.ends(8, 600, "could not be read", limit=600)

    def test_all_passed(self):
        self.hub.checks, self.hub.runs = [check(2, "scan")], [run(1)]
        self.ends(0, 180, "all 1 workflow runs and 1 checks passed", "requires no check")

    def test_a_failed_job_is_named_and_not_its_run(self):
        self.hub.checks, self.hub.runs = [check(2, "job", conclusion="failure")], [run(1, conclusion="failure")]
        self.ends(1, 0, "job (failure)")
        self.assertNotIn("CI", self.why)

    def test_a_check_from_elsewhere_is_waited_for(self):
        self.hub.checks, self.hub.runs = [check(2, "scan", "in_progress", of=0, app=OTHER_APP)], [run(1)]
        self.ends(8, 600, "scan (in_progress)", limit=600)

    def test_a_repo_with_no_workflow_never_says_tests_passed(self):
        self.hub.workflows = []
        self.ends(0, 180, "no test ran", "no workflow")

    def test_a_repo_whose_workflows_did_not_start(self):
        self.ends(3, 180, "started no workflow run")

    def test_only_github_s_own_dependabot_is_no_workflow(self):
        self.hub.workflows = ["dynamic/dependabot/dependabot-updates"]
        self.ends(0, 180, "no test ran")

    def test_no_run_is_fine_when_each_workflow_only_covers_certain_files(self):
        paths = "    paths:\n      - 'bin/push'\n"
        on = "name: x\non:\n  pull_request:\n" + paths + "  push:\n    branches: [main]\n" + paths + "jobs:\n  test:\n    steps: []\n"

        def push(*lines):
            return "on:\n  pull_request:\n" + paths + "  push:\n" + "".join(f"    {x}\n" for x in lines) + "jobs: {}\n"

        other = "on:\n  schedule:\n    - cron: '1 1 * * *'\njobs: {}\n"
        self.hub.updated, self.hub.checks = T0, [SCAN]
        for title, files, code in (
            ("each has a filter", [on, on.replace("paths:", "paths-ignore:")], 0),
            ("one is not for a push or a pull request", [on, other], 0),
            ("nor in the short form", [on, "on: workflow_dispatch\n"], 0),
            ("the word quoted, and comments", ["'on':\r\n  # any\r\n  'pull_request':  # some\r\n    paths: *some\r\n"], 0),
            ("none is for a pull request", [other], 3),
            ("one has no filter", [on, on.replace(paths, "")], 3),
            ("only the push has one", ["on:\n  push:\n" + paths + "  pull_request:\njobs: {}\n"], 3),
            ("only the pull request has one", ["on:\n  pull_request:\n" + paths + "  push:\njobs: {}\n"], 3),
            ("its target form has none", [on, "on:\n  pull_request_target:\n    types: [opened]\n"], 3),
            ("the filter is a comment", ["on:\n  pull_request:\n    # paths: [a]\n    branches: [main]\n"], 3),
            ("the filter is a job's", ["on:\n  pull_request:\njobs:\n  test:\n    paths: a\n"], 3),
            ("the short form", [on, "on: pull_request\n"], 3),
            ("a list", [on, "on: [push, pull_request]\n"], 3),
            ("a list in lines", [on, "on:\n- pull_request\njobs: {}\n"], 3),
            ("no trigger found", [on, "jobs: {}\n"], 3),
            ("a file too large to be sent", [on, {"encoding": "none", "content": ""}], 3),
            ("no such file", [on, None], 3),
            ("a file this login may not see", [on, 403], 3),
            ("the push is main's", [push("branches: [main]", "tags: ['v*']")], 0),
            ("in lines", [push("branches:", "  - main", "tags:", "  - 'v*'")], 0),
            ("in lines that do not go deeper", [push("branches:", "- main", "- 'v*'")], 3),
            ("the push is a tag's", [push("tags: ['v*']")], 0),
            ("the push is any branch's", [push("branches: ['**']", "tags: [v1]")], 3),
            ("any branch's, in lines", [push("branches:", "  - main", "  - 'feat/*'")], 3),
            ("the push leaves out one branch", [push("branches-ignore: [gh-pages]")], 3),
            ("the pull request's own branches are no filter", ["on:\n  pull_request:\n    branches: [main]\n"], 3),
        ):
            with self.subTest(title):
                self.hub.workflows = [n + 1 for n in range(len(files))]
                self.hub.files = {n + 1: text for n, text in enumerate(files) if text is not None}
                self.ends(code, 0, "started no workflow run" if code else "no workflow ran: each one only covers certain files")
        self.hub.workflows, self.hub.files = [1, "dynamic/dependabot/dependabot-updates"], {1: on}
        self.ends(0, 0)
        self.hub.workflows = [1, "dynamic/github-code-scanning/codeql"]
        self.ends(3, 0, "started no workflow run")
        self.hub.workflows, self.hub.checks = [1], [check(1, "scan", conclusion="failure", of=0, app=OTHER_APP)]
        self.ends(1, 0, "scan (failure)")
        self.hub.checks, self.hub.rules = [], [rule(kind="workflows")]
        self.ends(3, 0, "started no workflow run")
        self.hub.rules, self.hub.needs, self.hub.workflows = [], [("test", ACTIONS)], [1]
        self.ends(3, 0, "test (not listed yet)")
        self.hub.needs, self.hub.updated = [], stamp(0)
        self.ends(0, 180)
        self.hub.runs = [run(1)]
        self.ends(0, 180, "all 1 workflow runs")

    def test_the_workflow_files_are_not_judged_before_the_trial_merge_they_are_read_from(self):
        text = "on:\n  pull_request:\n    paths: [a]\n"
        self.hub.updated, self.hub.files, self.hub.workflows, self.hub.mergeable = T0, {1: text}, [1], None
        self.at(60, mergeable=True)
        self.ends(0, 60, "no workflow ran")
        self.now, self.hub.mergeable, self.hub.needs = 0, None, [("test", ACTIONS)]
        self.hub.events, self.hub.runs, self.hub.checks = [("ready_for_review", T9)], [run(1)], [check(2, "test", conclusion="skipped")]
        self.at(60, mergeable=True)
        self.ends(0, 60, "1 required checks passed")

    def test_a_workflow_file_that_cannot_be_read_now_decides_nothing(self):
        self.hub.updated, self.hub.files = T0, {1: {"encoding": "base64"}}
        self.ends(8, 60, "could not be read", limit=60)


class Moving(Case):
    def test_a_new_push_starts_the_wait_again(self):
        self.hub.needs, self.hub.updated = [], stamp(0)
        self.hub.checks, self.hub.runs = [check(2, "test", "in_progress")], [run(1, "in_progress")]
        self.at(120, head=B, checks=[], runs=[])
        self.at(180, checks=[check(3, "test", of=2)], runs=[run(2)])
        self.ends(0, 300)  # 120 + START_S, not 180
        self.assertEqual(self.head, B)

    def test_a_push_while_the_checks_are_read_is_no_verdict_on_the_old_commit(self):
        for word in ("success", "cancelled"):
            with self.subTest(word):
                self.now, self.hub.head, self.hub.updated = 0, A, T0
                self.hub.checks, self.hub.runs = [check(2, "test", conclusion=word)], [run(1, conclusion=word)]

                def push():
                    self.hub.head, self.hub.checks, self.hub.runs, self.hub.updated = B, [], [run(2, "queued")], stamp(0)

                self.hub.after["/actions/runs"] = push
                self.at(120, checks=[check(3, "test", of=2)], runs=[run(2)])
                self.ends(0, 120)
                self.assertEqual(self.head, B)

    def test_the_pull_request_can_lag_its_branch(self):
        # The branch has the push already, while the pull request still shows the commit before it.
        for source in ("o/r", "someone/r"):
            for merges in (True, False):
                with self.subTest(source, merges=merges):
                    self.now, self.hub.source, self.hub.head, self.hub.tip, self.hub.mergeable = 0, source, A, B, merges
                    self.hub.checks, self.hub.runs = [check(2, "test")], [run(1)]
                    self.at(60, head=B, mergeable=True, checks=[check(3, "test", of=2)], runs=[run(2)])
                    self.hub.updated = T0
                    self.ends(0, 120)  # a minute after the push shows
                    self.assertEqual(self.head, B)
        self.hub.tip = A
        self.ends(8, 720, "newest commit of its branch", limit=600)
        self.hub.source = None  # the fork is gone: nobody can push to it
        self.ends(0, 720)

    def test_a_new_base_while_the_checks_are_read(self):
        self.hub.checks, self.hub.runs = [check(2, "test")], [run(1)]
        self.hub.after["/actions/runs"] = lambda: vars(self.hub).update(base="release", needs=[("test", ACTIONS), ("gate", ACTIONS)])
        self.ends(3, 60, "gate (not listed yet)")


class Unread(Case):
    def setUp(self):
        super().setUp()
        self.hub.checks, self.hub.runs = [check(2, "test")], [run(1)]

    def test_a_failed_read_decides_nothing_and_the_next_one_does(self):
        for what in ((502, {}, b"bad gateway"), (200, {}, b""), (200, {}, b"{}"), (200, {}, b"[]"), (200, {}, b'{"head'), (404, {}, b"{}"),
                     (200, {"Content-Length": "50"}, b"{")):  # fmt: skip
            with self.subTest(what):
                self.now, self.hub.down = 0, what
                self.at(100, down=None)
                self.ends(0, 120)

    def test_a_list_cut_short_decides_nothing(self):
        self.hub.short = True
        self.at(100, short=False)
        self.ends(0, 120)

    def test_it_backs_off_and_ends_at_the_limit(self):
        self.hub.down = (502, {}, b"")
        self.ends(8, 3600, "a first answer", "could not be read", "502")
        self.assertEqual(len(self.hub.asked), 8, "at 0, 2, 6, 14, 29, 44, 59 and 60 minutes")

    def test_the_last_read_is_at_the_limit(self):
        self.hub.checks, self.hub.runs = [check(2, "test", "in_progress")], [run(1, "in_progress")]
        self.at(95, checks=[check(2, "test")], runs=[run(1)])
        self.ends(0, 100, limit=100)

    def test_a_good_read_forgets_the_refusals_before_it(self):
        self.hub.checks, no = [check(2, "test", "in_progress")], (404, {}, b"{}")
        for when, down in ((0, no), (300, None), (400, no), (700, None)):  # two refusals, twice
            self.at(when, down=down)
        self.sleep(0)
        self.at(1000, checks=[check(2, "test")])
        self.wait()
        self.assertEqual(self.code, 0, self.why)

    def test_it_asks_no_sooner_than_github_allows(self):
        self.hub.down = (403, {"Retry-After": "1000"}, b"{}")
        self.at(1, down=None)
        self.ends(0, 1000)
        self.now, self.hub.down = 0, (403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(int(time.time()) + 2000)}, b"{}")
        self.at(1, down=None)
        self.assertEqual(self.wait(), 0)
        self.assertGreaterEqual(self.now, 1990)
        self.now, self.hub.down = 0, (429, {"Retry-After": "9000"}, b"{}")
        self.at(1, down=None)
        asked = len(self.hub.asked)
        self.ends(8, 3600)
        self.assertEqual(len(self.hub.asked), asked + 1)

    def test_a_pull_request_it_cannot_see_ends_after_three_answers(self):
        for code in (401, 404):
            self.now, self.hub.down = 0, (code, {}, b"{}")
            self.ends(3, 360, "does not show it", str(code))

    def test_a_403_is_a_refusal_unless_it_is_a_rate_limit(self):
        self.hub.down = (403, {"X-RateLimit-Remaining": "4999", "X-RateLimit-Reset": str(int(time.time()) + 2000)}, b'{"message":"Upgrade to GitHub Pro"}')
        self.ends(3, 360, "does not show it", "Upgrade to GitHub Pro")
        self.now, self.hub.down = 0, (403, {"X-RateLimit-Remaining": "4999"}, b'{"message":"You have exceeded a secondary rate limit."}')
        self.at(700, down=None)
        self.ends(0, 840)
        for limited in ((403, {"Retry-After": "10"}, b"{}"), (403, {"X-RateLimit-Remaining": "0"}, b'{"message":"API rate limit exceeded"}')):
            self.now, self.hub.down = 0, limited
            self.at(700, down=None)
            self.ends(0, 840)

    def test_the_time_limit_names_what_it_waits_for(self):
        self.hub.checks = [check(2, "test", "in_progress")]
        self.ends(8, 600, "after 10 min", "test (in_progress)", limit=600)

    def test_an_unchanged_answer_costs_no_rate_limit(self):
        self.hub.checks = [check(2, "test", "in_progress")]
        self.wait(limit=600)
        codes = [c for _, _, c in self.hub.asked]
        self.assertEqual((codes[:7], set(codes[7:])), ([200] * 7, {304}))
        self.assertEqual(len(codes), 77, "eleven rounds of seven reads: once a minute, and at the limit")


# pr_wait.py as `fleet pr-wait` starts it, but its GitHub is the test's: nothing here can leave the machine.
AIMED = """
import signal, sys
src, url, *sys.argv = sys.argv[1:]
sys.path.insert(0, src)
import ci_watch, pr_wait
assert url.startswith("http://127.0.0.1:")
ci_watch.API = url
signal.signal(signal.SIGINT, signal.default_int_handler)  # a job started with & ignores it
if sys.argv[-1] == "break":
    sys.argv.pop()
    pr_wait.look = lambda *a: 1 / 0
pr_wait.GH_S = 1
sys.exit(pr_wait.main())
"""


class WholeCommand(Case):  # the slow ones: last, so a broken copy fails before them
    def setUp(self):
        super().setUp()
        self.tmp = Path(tempfile.mkdtemp(dir=os.environ["HOME"]))
        self.gh = self.tmp / "gh"
        self.gh.write_text('#!/bin/sh\n[ "$*" = "auth token" ] && echo gho_0123456789abcdefghij\necho "hint: poll less" >&2\n')
        self.gh.chmod(0o755)
        self.hub.checks, self.hub.runs = [check(2, "test")], [run(1)]

    def start(self, *args, **env):
        base = {"FLEET_GH": str(self.gh), "FLEET_STATE": str(self.tmp / "state"), "FLEET_PR_WAIT_EVERY": "1", "FLEET_PR_WAIT_TIMEOUT": "2"}
        return subprocess.Popen(
            [sys.executable, "-I", "-c", AIMED, str(SRC), self.url, "pr_wait.py", *args],
            env=os.environ | base | env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )  # fmt: skip

    def cli(self, *args, **env):
        with self.start(*args, **env) as p:
            out, err = p.communicate(timeout=60)
        return subprocess.CompletedProcess(p.args, p.returncode, out, err)

    def says(self, code, line, *args, **env):
        got = self.cli(*(args or ("5", "--repo", "o/r")), **env)
        self.assertEqual((got.returncode, got.stderr), (code, ""), got.stdout)
        self.assertRegex(got.stdout, rf"\A{line}[^\n]*\n\Z")

    def test_one_line_and_one_exit_code_for_each_end(self):
        self.says(0, f"ready: o/r#5 at {A}: 1 required checks passed")
        self.hub.checks = [check(2, "test", conclusion="failure")]
        self.says(1, rf"failed: o/r#5 at {A}: test \(failure\) https://github.com/")
        self.hub.checks, self.hub.updated = [], stamp(0)
        self.says(8, rf"time limit: o/r#5 at {A}: after 2 s, still waiting for: test \(not listed yet\)")
        self.hub.merged, self.hub.state = True, "closed"
        self.says(3, f"cannot finish: o/r#5 at {A}: it is merged")
        log = (self.tmp / "state/log/pr-wait.log").read_text()
        events = [json.loads(line)["event"] for line in log.splitlines()]
        self.assertEqual(events[:4], ["process.start", "pr_wait.started", "pr_wait.ended", "process.stop"])
        self.assertEqual(events.count("pr_wait.waiting"), 1, "said once, not each round")
        self.assertNotIn("gho_", log)

    def test_no_login_asks_github_nothing(self):
        self.says(3, "cannot finish: o/r#5: no GitHub login", FLEET_GH="/bin/false")
        self.says(3, "cannot finish: o/r#5: no GitHub login", FLEET_GH="/no/such/gh")
        self.assertEqual(self.hub.asked, [])

    def test_a_gh_that_hangs_is_not_a_missing_login(self):
        self.gh.write_text("#!/bin/sh\nexec sleep 45\n")
        self.says(3, "cannot finish: o/r#5: gh gave no answer in 1 s")

    def test_ctrl_c_prints_one_line(self):
        self.hub.checks = [check(2, "test", "in_progress")]
        with self.start("5", "--repo", "o/r", FLEET_PR_WAIT_TIMEOUT="50") as p:
            end = time.monotonic() + 30
            while len(self.hub.asked) < 6 and time.monotonic() < end:
                time.sleep(0.02)
            p.send_signal(signal.SIGINT)
            out, err = p.communicate(timeout=60)
        self.assertEqual((p.returncode, err, out), (130, "", "stopped: o/r#5: Ctrl-C\n"))

    def test_a_crash_is_not_a_failed_check(self):
        with self.subTest("an error no read raises"):
            self.says(3, "cannot finish: o/r#5: fleet pr-wait itself broke", "5", "--repo", "o/r", "break")

    def test_a_wrong_command_line_exits_2_and_asks_nothing(self):
        for args in ((), ("5",), ("--repo", "o/r"), ("x", "--repo", "o/r"), ("0", "--repo", "o/r"), ("5", "--repo", "r"), ("5", "--repo", "o/.."),
                     ("5", "--repo", "o/r/../x"), ("5", "--repo", "o/r?x"), ("5", "--repo", "o/r", "--bogus")):  # fmt: skip
            got = self.cli(*args)
            self.assertEqual((got.returncode, got.stdout), (2, ""), args)
            self.assertIn("usage: fleet pr-wait N --repo OWNER/REPO", got.stderr)
        for bad in ("0", "-1", "1m", "²"):
            self.assertEqual(self.cli("5", "--repo", "o/r", FLEET_PR_WAIT_EVERY=bad).returncode, 2, bad)
        self.assertEqual(self.hub.asked, [])

    def test_fleet_starts_it(self):
        got = subprocess.run(["bash", str(HERE / "fleet"), "pr-wait", "--bogus"], capture_output=True, text=True, timeout=60)
        self.assertEqual(got.returncode, 2)
        self.assertIn("--bogus", got.stderr)
        self.assertIn("fleet pr-wait N --repo OWNER/REPO", got.stderr)


# (what goes wrong, the text, what it becomes): most would say ready too early.
MUTANTS = [
    ("a newer result that never ran sets one aside", 'if r["ran"]][-1:] or rows]', "][-1:]]"),
    ("the oldest result counts", '][-1:] or rows]', '][:1] or rows]'),
    ("a check nobody ran is forgotten", "][-1:] or rows]", "][-1:]]"),
    ("a skipped check really ran", '"ran": c["conclusion"] != "skipped" and not idle', '"ran": not idle'),
    ("a check stopped before it started really ran", '!= "skipped" and not idle', '!= "skipped"'),
    ("a check stopped half way never ran", ' and began >= c["done"]', ""),
    ("neutral always ran", 'in ("cancelled", "neutral")', 'in ("cancelled",)'),
    ("another workflow's result sets one aside", '(r["workflow_id"], r["event"], r["head_branch"])', '(r["event"], r["head_branch"])'),
    ("another event's result sets one aside", '(r["workflow_id"], r["event"], r["head_branch"])', '(r["workflow_id"], r["head_branch"])'),
    ("another branch's result sets one aside", '(r["workflow_id"], r["event"], r["head_branch"])', '(r["workflow_id"], r["event"])'),
    ("another app's result sets one aside", '"of": (c["app"], c["name"])', '"of": c["name"]'),
    ("a check left alone by a re-run is as new as it", 'min(run["began"], began or run["began"])', 'run["began"]'),
    ("an older run started again is not the newest", 'r["run_started_at"]', 'r["created_at"]'),
    ("an older run that still goes is dropped", "return newest(placed), going + newest(finished)", 'return newest(placed), newest([r | {"of": r["of"], "order": (r["began"], r["id"]), "ran": True} for r in runs])'),
    ("a failure that a run may replace ends it", 'and not c.get("again")', ""),
    ("a failure that a run may replace never counts", "lambda c: passed(c) is False)\n", 'lambda c: passed(c) is False and not c.get("again"))\n'),
    ("any run that goes may replace a failure", 'r["of"] == run["of"] and (r["began"]', '(r["began"]'),
    ("an older run may replace a failure", ' and (r["began"], r["id"]) > said["order"][:2]', ""),
    ("a skipped run really ran", '"ran": r["conclusion"] != "skipped"', '"ran": True'),
    ("a run stopped in the queue really ran", '(r["conclusion"] != "cancelled" or r["suite"] in worked)', "True"),
    ("a run stopped half way never ran", ' or r["suite"] in worked', ""),
    ("a required check not listed is forgotten", "        if not real:\n", "        if False:\n"),
    ("a check skipped in the draft counts", '            or c["since"] >= s["left_draft"]\n', "            or True\n"),
    ("a check skipped after the draft does not count", '            or c["since"] >= s["left_draft"]\n', ""),
    ("the first time it left the draft counts", "left_draft = max(", "left_draft = min("),
    ("any app may set a pinned check", 'app in (None, c["app"])]', "True]"),
    ("a status beside a check is not judged", " + [c for c in s[\"statuses\"] if c[\"name\"] == name]", ""),
    ("a check from outside gets no more time", "if app == ACTIONS else OUTSIDE_S", "if True else OUTSIDE_S"),
    ("one from GitHub Actions gets as much", "START_S if app == ACTIONS else OUTSIDE_S", "OUTSIDE_S"),
    ("a late check may not come", 'if tried and seconds(last, s["now"]) >= m["grace"]]', "if tried]"),
    ("a check that never comes is waited out", 'if tried and seconds(last, s["now"]) >= m["grace"]]', "if False]"),
    ("the late check's time does not start again when a run ends", 's["checks"] + s["statuses"] + s["runs"])', 's["checks"] + s["statuses"])'),
    ("nor when a check ends", 's["checks"] + s["statuses"] + s["runs"])', 's["statuses"] + s["runs"])'),
    ("nor when a status is set", 's["checks"] + s["statuses"] + s["runs"])', 's["checks"] + s["runs"])'),
    ("nor on a change to the pull request", 'max([pr["updated"], *(', 'max(["", *('),
    ("what still runs is not waited for", "        return None, names(missing + going)\n", "        pass\n"),
    ("the runs still going are not judged", "if fits(r) and r[\"suite\"] not in told]", "if fits(r) and r[\"suite\"] not in told and r[\"status\"] == \"completed\"]"),
    ("a run is named beside its job", "if fits(r) and r[\"suite\"] not in told]", "if fits(r)]"),
    ("a failure that is not required is ready", "    if failed:\n", "    if False:\n"),
    ("any failure ends it at once", 'if any(c in must and not c.get("again") for c in failed):', "if failed:"),
    ("a required failure waits for the rest", 'if any(c in must and not c.get("again") for c in failed):', "if False:"),
    ("a failure is not said to be not required", '"" if s["workflows"] else "not required: "', '""'),
    ("a run no ruleset names is said to be not required", '"" if s["workflows"] else "not required: "', '"not required: "'),
    ("a run that waits for a reviewer is waited out", '    "waiting": "waits for approval",\n', ""),
    ("a run that waits for approval failed", '    "action_required": "waits for approval",\n', ""),
    ("a run that could not start failed", '    "startup_failure": "could not start",\n', ""),
    ("a job that waits is waited out with its run", 'and (c["suite"], c["status"]) not in held', ""),
    ("a job that waits is no job", '(c["suite"], c["status"]) not in held', 'c["status"] != "waiting"'),
    ("a run that goes no further beats a failure", "    if failed:\n", "    if failed and not stuck:\n"),
    ("a new conclusion passes", "return True if c[\"conclusion\"] in PASSING else False if c[\"conclusion\"] in FAILING else None", "return c[\"conclusion\"] not in FAILING"),
    ("cancelled passes", '    "cancelled",\n', ""),
    ("rulesets replace the protection", "needed |= {one(c[", "needed = {one(c["),
    ("a ruleset's app is not read", 'one(c["context"], c.get("integration_id"))', 'one(c["context"], None)'),
    ("rules come thirty to a page", "?per_page=100&page={page}\", keep=lambda b: [cut", "?page={page}\", keep=lambda b: [cut"),
    ("rulesets are not asked", 'if kind == "required_status_checks":', "if False:"),
    ("one page is enough", "if len(got) < 100:", "if True:"),
    ("an odd list is an empty one", "for r in b[:]]", "for r in b]"),
    ("a workflows rule is not seen", 'any(kind == "workflows" for kind, _ in rules)', "False"),
    ("the older field is not read", " + [one(c, None) for c in rule[\"contexts\"] if c not in dict(named)]", ""),
    ("a list cut short passes", 'if len(rows) >= got["total"]:', "if True:"),
    ("a short list asks for ever", 'if not got["rows"]:', "if False:"),
    ("a change gets no time to start a run", "(SETTLE_S if runs and all_named else START_S)", "(0 if runs and all_named else START_S)"),
    ("it gets the short time when nothing is named", "(SETTLE_S if runs and all_named else START_S)", "(SETTLE_S if runs else START_S)"),
    ("it gets the short time when no run is listed", "(SETTLE_S if runs and all_named else START_S)", "(SETTLE_S if all_named else START_S)"),
    ("a push during the reads is not seen", "if pull(gh, repo, number) != pr:", "if False:"),
    ("only a new commit is seen", "if pull(gh, repo, number) != pr:", 'if pull(gh, repo, number)["head"] != pr["head"]:'),
    ("a branch ahead of the pull request is not seen", "        if lags(gh, pr):", "        if False:"),
    ("it is seen only when ready", "        if lags(gh, pr):", "        if code == READY and lags(gh, pr):"),
    ("a fork's branch is looked for here", "/repos/{pr['source']}/git", "/repos/o/r/git"),
    ("the branch's name is not quoted", "urllib.parse.quote(pr['branch'])", "pr['branch']"),
    ("a deleted fork is asked for ever", 'if not pr["source"]:', "if False:"),
    ("an unknown merge state is ready", "    if not tried:\n", "    if False:\n"),
    ("a conflict is waited out", 'if pr["mergeable"] is False:', "if False:"),
    ("a draft is waited for", 'if pr["draft"]:', "if False:"),
    ("a closed one is waited for", 'if not pr["open"]:', "if False:"),
    ("no run at all reads as no workflow", "if unstarted and not all_named and not fine:", "if False:"),
    ("a check from elsewhere needs a run", "if unstarted and not all_named and not fine:", "if unstarted and not fine:"),
    ("workflows that did not start are never fine", "if unstarted and not all_named and not fine:", "if unstarted and not all_named:"),
    ("one filtered workflow is enough", "covers == {True}", "True in covers"),
    ("a workflow for other events needs a filter", "for text in s[\"files\"].values()} - {None}", "for text in s[\"files\"].values()}"),
    ("no workflow for a pull request is fine", "covers == {True}", "covers <= {True}"),
    ("a ruleset's workflow need not run", 'and not needed and not s["workflows"]', "and not needed"),
    ("a filter is said to be no workflow", '            if s["active"]\n', "            if False\n"),
    ("a file is judged before the trial merge", "if tried and seconds(", "if seconds("),
    ("a file is read from the main branch", "?ref={ref}", ""),
    ("a file this login may not see stops it", "        if is_refusal(e):\n            return None\n", ""),
    ("an empty file hides nothing", 'if b["encoding"] != "base64":', "if False:"),
    ("a comment counts", "COMMENT.sub(\n            \"\", ", "str(\n            "),
    ("a comment after text counts", "|[ \\t]#[^'\\\"\\n]*$", ""),
    ("a number sign in quotes starts a comment", "#[^'\\\"\\n]*$", "#.*$"),
    ("a turned off workflow counts", "if on and not p.startswith", "if not p.startswith"),
    ("GitHub's own dependabot is a workflow", ' and not p.startswith("dynamic/dependabot/")', ""),
    ("a file without a trigger is filtered", "    if not on:\n        return False\n", "    if not on:\n        return None\n"),
    ("the short form is filtered", "return False if STARTS.search(on[2] + on[3]) else None", "return None"),
    ("the short form always starts it", "return False if STARTS.search(on[2] + on[3]) else None", "return False"),
    ("a push is not looked at", "(push|pull_request(_target)?)", "(pull_request(_target)?)"),
    ("the target form is not looked at", "(_target)?)\\b", ")\\b"),
    ("one trigger's filter is enough", "return all(is_filtered(x)", "return any(is_filtered(x)"),
    ("paths-ignore is no filter", "paths(-ignore)?:\", trigger", "paths:\", trigger"),
    ("a push needs paths", '    if not trigger.startswith("push"):', "    if True:"),
    ("a pull request's branches are a filter", '    if not trigger.startswith("push"):', "    if False:"),
    ("any list of branches will do", 'return "*" not in on[0] if on', "return True if on"),
    ("only the first line of branches is read", 'branches:.*(\\n\\1[ -].*)*', "branches:.*"),
    ("any push is filtered", 'bool(re.search(r"^ +tags:", trigger, re.M))', "True"),
    ("no push is filtered by its tags", 'bool(re.search(r"^ +tags:", trigger, re.M))', "False"),
    ("a skip counts whatever its file says", "return text is None or bool(", "return False and bool("),
    ("a skip counts when its file is not known", "return text is None or bool(re.search(r\"draft|uses:.*\\.ya?ml\", text, re.I))", "return bool(re.search(r\"draft|uses:.*\\.ya?ml\", text or '', re.I))"),
    ("a workflow it calls is not thought of", "|uses:.*\\.ya?ml", ""),
    ("draft in capitals is not seen", "text, re.I))", "text))"),
    ("a gate that failed last leads", '    failed.sort(key=lambda c: c["done"])\n', ""),
    ("only the required failure is named", "return FAILED, names(failed, link=True)\n    held", "return FAILED, names([c for c in failed if c in must], link=True)\n    held"),
    ("a failure names as many as the rest", "most = LINKED if link else NAMED", "most = NAMED"),
    ("no workflow reads as tests passed", "    if not runs:\n        reason", "    if False:\n        reason"),
    ("a failed read ends it", "        except UNREAD as e:\n", "        except ZeroDivisionError as e:\n"),
    ("it does not back off", "min(every * 2**unread, BACKOFF_MAX_S)", "every"),
    ("it asks before GitHub allows", "BACKOFF_MAX_S), every, asked)", "BACKOFF_MAX_S), every)"),
    ("it asks at the limit all the same", "if not left or asked > left:", "if not left:"),
    ("the last sleep is wasted", "if not left or asked > left:", "if hold >= left:"),
    ("the time limit is ready", "return LIMIT, head,", "return READY, head,"),
    ("one 404 ends it", "REFUSALS = 3", "REFUSALS = 1"),
    ("a good read keeps the refusals", "unread = refused = 0\n            if", "unread = 0\n            if"),
    ("a missing right is waited out", "or (code == 403 and not limited)", ""),
    ("a rate limit is a missing right", "code == 403 and not limited", "code == 403"),
    ("a hung gh is no login", "    except OSError:\n", "    except (OSError, subprocess.SubprocessError):\n"),
    ("Ctrl-C is a traceback", "    except KeyboardInterrupt:\n", "    except ZeroDivisionError:\n"),
    ("the commit is cut short", "f' at {head}'", "f' at {head[:8]}'"),
    ("a crash exits 1", "    except Exception as e:  # noqa: BLE001", "    except KeyError as e:  # noqa: BLE001"),
]  # fmt: skip


def mutate() -> int:
    """Each mutant, four at a time, must turn a case red. The whole copy runs first: red there,
    every mutant would read as caught. The checkout itself is never changed."""
    text = (HERE / "pr_wait.py").read_text(encoding="utf-8")

    def suite(broken: str) -> int:
        with tempfile.TemporaryDirectory(prefix="fleet-pr-wait-mutant-") as d:
            for n in ("applog.py", "ci_watch.py", "fleet_version.py"):
                shutil.copy(HERE / n, d)
            (Path(d) / "pr_wait.py").write_text(broken, encoding="utf-8")
            return subprocess.run(
                [sys.executable, "-I", __file__, "--failfast"],
                env=os.environ | {"PR_WAIT_SRC": d}, capture_output=True, timeout=300,
            ).returncode  # fmt: skip

    def one(mutant: tuple[str, str, str]) -> tuple[bool, str]:
        name, old, new = mutant
        if text.count(old) != 1:
            return False, f"BAD       {name}: its text is there {text.count(old)} times"
        try:
            caught = suite(text.replace(old, new)) != 0
        except subprocess.TimeoutExpired:  # no answer is no proof
            return False, f"HUNG      {name}"
        return caught, f"{'caught  ' if caught else 'SURVIVED'}  {name}"

    if suite(text):
        print("the whole copy fails, so no mutant means anything")
        return 1
    with ThreadPoolExecutor(4) as pool:
        got = list(pool.map(one, MUTANTS))
    print("\n".join(line for _, line in got))
    print(f"{sum(ok for ok, _ in got)} of {len(got)} caught")
    return 0 if all(ok for ok, _ in got) else 1


if __name__ == "__main__":
    sys.exit(mutate()) if sys.argv[1:] == ["--mutate"] else unittest.main()
