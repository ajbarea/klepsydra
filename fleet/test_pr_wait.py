"""Tests for pr_wait.py (#1133): a fake GitHub on this machine, a fake gh, and a clock that jumps.
Run: python3 -I fleet/test_pr_wait.py            the cases
     python3 -I fleet/test_pr_wait.py --mutate   each decision broken in turn must turn a case red"""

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
A, B = "a" * 40, "b" * 40
T0, T9 = "2026-12-25T10:00:00Z", "2026-12-25T10:09:00Z"
LINK = "https://github.com/o/r/actions/runs/1/job/"


def run(n, status="completed", conclusion="success", *, of=1, event="pull_request", began=T0, name="CI"):
    if status != "completed":
        conclusion = None
    return {
        "id": n, "name": name, "workflow_id": of, "event": event, "check_suite_id": n * 10, "status": status,
        "conclusion": conclusion, "created_at": T0, "run_started_at": began, "html_url": f"https://github.com/o/r/actions/runs/{n}",
    }  # fmt: skip


def check(n, name, status="completed", conclusion="success", *, of=1, app=ACTIONS, done=T0):
    """A check run, of workflow run OF (0: another app's own)."""
    if status != "completed":
        conclusion = done = None
    return {
        "id": n, "name": name, "app": {"id": app}, "check_suite": {"id": of * 10 or 7}, "status": status,
        "conclusion": conclusion, "completed_at": done, "html_url": f"{LINK}{n}",
    }  # fmt: skip


def status(n, name, state="success"):
    return {"id": n, "context": name, "state": state, "target_url": f"https://ci.example/{n}"}


def rule(*named, kind="required_status_checks"):
    given = {"required_status_checks": [{"context": n, "integration_id": app} for n, app in named]}
    return {"type": kind, "parameters": given if named else {}}


SCAN = check(1, "GitGuardian Security Checks", of=0, app=OTHER_APP)


class Hub:
    """GitHub's answers, as fields a test sets. `down` is one bad answer for every read."""

    def __init__(self):
        self.head, self.base, self.state, self.merged, self.draft, self.mergeable = A, "main", "open", False, False, True
        self.source, self.branch, self.tip = "o/r", "feat/a#1", None  # TIP: the branch's commit, when the PR lags
        self.needs = [("test", ACTIONS)]
        self.contexts = []  # names only the older field of the protection gives
        self.rules, self.checks, self.statuses, self.runs, self.workflows = [], [], [], [], [1]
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
                "merged": self.merged, "draft": self.draft, "mergeable": self.mergeable,
            }  # fmt: skip
        if path == f"/repos/{self.source}/git/ref/heads/{quote(self.branch)}":
            return {"object": {"sha": self.tip or self.head}}
        if path == f"/repos/o/r/branches/{self.base.replace('/', '%2F')}":
            named = [{"context": n, "app_id": app} for n, app in self.needs]
            return {"protection": {"required_status_checks": {"checks": named, "contexts": [n for n, _ in self.needs] + self.contexts}}}
        if path == f"/repos/o/r/rules/branches/{self.base.replace('/', '%2F')}":
            return self.rules[(page - 1) * size : page * size]
        if path == f"{at}/check-runs":
            return cut(self.checks, "check_runs")
        if path == f"{at}/status":
            return cut(self.statuses, "statuses")
        if path == "/repos/o/r/actions/runs":
            return cut(self.runs, "workflow_runs")
        if path == "/repos/o/r/actions/workflows":
            return {} if self.workflows is None else {"workflows": [{"id": w, "state": "active"} for w in self.workflows]}
        return None


def served(hub: Hub, case: unittest.TestCase) -> str:
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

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
            else:
                got = hub.answer(url.path, *(int(query.get(k, [usual])[0]) for k, usual in (("page", "1"), ("per_page", "30"))))
            body = json.dumps(got).encode()
            tag = f'"{hash(body)}"'
            if got is None:
                self.send(404, {}, b"{}")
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

    def tearDown(self):
        self.assertEqual({m for m, _, _ in self.hub.asked} - {"GET"}, set(), "it only reads")

    def at(self, when, **fields):
        """At WHEN seconds the hub's FIELDS change."""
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
        self.hub.checks = [SCAN]
        self.assertEqual(old_way(self.hub), 0)
        self.ends(3, 180, "started no workflow run")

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
        self.assertNotIn("extra", self.why)

    def test_a_run_whose_jobs_are_not_listed_yet_is_waited_for(self):
        # The push's run has passed `test`; the pull request's own run has no job yet.
        self.hub.runs = [run(1, event="push"), run(2, "in_progress", began=T9, name="PR run")]
        self.at(60, checks=[check(2, "test"), check(5, "test", conclusion="failure", of=2)], runs=[run(1, event="push"), run(2, conclusion="failure", began=T9)])
        self.ends(1, 60, "test (failure)", f"{LINK}5")

    def test_a_check_not_required_that_never_ends_is_named_at_the_time_limit(self):
        self.hub.checks.append(check(4, "review bot", "in_progress", of=0, app=OTHER_APP))
        self.ends(8, 600, "review bot (in_progress)", limit=600)

    def test_a_required_check_from_elsewhere_passes_before_the_first_run_is_listed(self):
        self.hub.needs, self.hub.checks, self.hub.runs = [(SCAN["name"], OTHER_APP)], [SCAN], []
        self.at(60, runs=[run(1, "queued")])
        self.at(300, runs=[run(1, conclusion="failure")])
        self.ends(1, 300, "not required: CI (failure)")
        self.hub.runs = []
        self.ends(0, 480, "1 required checks passed")

    def test_a_run_that_cannot_start_ends_it_once_the_rest_is_done(self):
        for word, reason in (("startup_failure", "could not start"), ("action_required", "waits for approval")):
            for needs in ([("test", ACTIONS)], []):
                with self.subTest(word, needs=needs):
                    self.now, self.hub.needs, self.hub.checks = 0, needs, []
                    self.hub.runs = [run(1, conclusion=word), run(2, "in_progress", of=2)]
                    self.at(300, runs=[run(1, conclusion=word), run(2, of=2)])
                    self.ends(3, 300, reason, "actions/runs/1")

    def test_a_required_check_no_run_will_report_ends_it_by_name(self):
        # A workflow with a path filter: the others run and finish, and `test` never comes.
        self.hub.checks, self.hub.runs = [check(3, "docs", "in_progress")], [run(1, "in_progress")]
        self.at(600, checks=[check(3, "docs")], runs=[run(1)])
        self.ends(3, 780, "test (not listed yet)", "finished")
        self.now, self.hub.runs = 0, [run(1)]
        self.at(120, statuses=[status(1, "late")])
        self.hub.needs = [("late", None)]
        self.ends(0, 120)
        self.now, self.hub.runs, self.hub.workflows, self.hub.needs = 0, [], [], [("test", ACTIONS)]
        self.ends(3, 180, "test (not listed yet)")

    def test_a_closed_a_merged_and_a_draft_one_say_so(self):
        self.hub.state = "closed"
        self.ends(3, 0, "it is closed")
        self.hub.merged = True
        self.ends(3, 0, "it is merged")
        self.hub.state, self.hub.merged, self.hub.draft = "open", False, True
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
        self.at(60, statuses=[status(1, "ci/other", "pending"), status(2, "ci/other")])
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
        self.ends(3, 180, "test (not listed yet)")

    def test_minus_one_and_the_older_field_let_any_app_set_it(self):
        self.hub.checks = [check(2, "test", of=0, app=OTHER_APP), check(3, "older", of=0, app=OTHER_APP)]
        self.hub.needs, self.hub.contexts = [("test", -1)], ["older"]
        self.ends(0, 0, "2 required checks passed")
        self.hub.contexts = ["older", "absent"]
        self.ends(8, 60, "absent (not listed yet)", limit=60)

    def test_a_check_with_no_app_and_no_suite_is_still_read(self):
        self.hub.checks.append(check(9, "odd") | {"app": None, "check_suite": None})
        self.ends(0, 0)

    def test_rulesets_require_checks_too(self):
        self.hub.needs = []
        self.hub.rules = [rule(kind="deletion")] * 100 + [rule(("test", ACTIONS), ("gate", None))]
        self.ends(3, 180, "gate (not listed yet)")
        self.hub.checks.append(check(3, "gate"))
        self.assertEqual(self.wait(), 0)
        self.assertIn("2 required checks passed", self.why)

    def test_a_ruleset_adds_to_the_protection_and_its_app_counts(self):
        self.hub.checks, self.hub.rules = [check(3, "gate")], [rule(("gate", ACTIONS))]
        self.ends(3, 180, "test (not listed yet)")
        self.now, self.hub.checks = 0, [check(2, "test"), check(3, "gate", of=0, app=OTHER_APP)]
        self.ends(3, 180, "gate (not listed yet)")

    def test_a_ruleset_that_requires_workflows_waits_for_every_run(self):
        self.hub.rules = [rule(kind="workflows")]
        self.hub.runs.append(run(2, "in_progress", of=2, name="org"))
        self.at(240, runs=[run(1), run(2, conclusion="failure", of=2, name="org")])
        self.ends(1, 240, "org (failure)")
        self.assertNotIn("not required", self.why, "GitHub does not say which run the rule means")

    def test_a_named_check_is_waited_for_beside_a_workflows_rule(self):
        self.hub.rules = [rule(kind="workflows")]
        self.hub.needs.append(("gate", ACTIONS))
        self.ends(3, 180, "gate (not listed yet)")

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
        self.at(60, checks=[check(3, "lint"), check(4, "test", "in_progress")])
        self.at(120, checks=[check(3, "lint"), check(4, "test", done=T9)], runs=[run(1, began=T9)])
        self.ends(0, 120)

    def test_a_pass_of_an_earlier_attempt_waits_too(self):
        self.hub.checks, self.hub.runs = [check(2, "test")], [run(1, "queued", began=T9)]
        self.at(60, checks=[check(4, "test", conclusion="failure", done=T9)], runs=[run(1, conclusion="failure", began=T9)])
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
        self.at(60, checks=[check(2, "test"), check(5, "test", conclusion="failure", of=2)], runs=[run(1), run(2, conclusion="failure", began=T9)])
        self.ends(1, 60)

    def test_an_older_run_that_still_goes_counts_beside_the_newer_one(self):
        # A label starts a second run; the first one still tests the same commit.
        self.hub.checks = [check(2, "test", "in_progress"), check(5, "test", of=2)]
        self.hub.runs = [run(1, "in_progress", name="first"), run(2, began=T9)]
        self.at(60, checks=[check(2, "test", conclusion="cancelled"), check(5, "test", of=2)])  # its jobs end before it does
        self.at(120, runs=[run(1, conclusion="cancelled"), run(2, began=T9)])
        self.ends(0, 120)

    def test_a_run_skipped_whole_takes_no_ones_place(self):
        # The label's run had nothing to do: its skipped `test` is no answer about the commit.
        self.hub.checks = [check(2, "test", "in_progress"), check(5, "test", conclusion="skipped", of=2)]
        self.hub.runs = [run(1, "in_progress"), run(2, conclusion="skipped", began=T9)]
        self.at(60, checks=[check(2, "test", conclusion="failure"), self.hub.checks[1]], runs=[run(1, conclusion="failure"), self.hub.runs[1]])
        self.ends(1, 60, f"{LINK}2")

    def test_an_older_run_started_again_is_the_newest(self):
        self.hub.runs = [run(1, conclusion="failure", began=T9), run(2)]
        self.hub.checks = [check(7, "test", conclusion="failure", done=T9), check(5, "test", of=2)]
        self.ends(1, 0)

    def test_one_name_in_two_workflows_must_pass_in_both(self):
        self.hub.runs = [run(1, conclusion="failure"), run(2, of=2)]
        self.hub.checks = [check(2, "test", conclusion="failure"), check(5, "test", of=2)]
        self.ends(1, 0, "test (failure)")

    def test_a_run_that_starts_while_the_checks_are_read(self):
        self.hub.checks, self.hub.runs = [check(2, "test")], [run(1)]
        self.hub.after["/check-runs"] = lambda: self.hub.runs.append(run(2, "queued", began=T9))
        self.at(60, checks=[check(5, "test", of=2)], runs=[run(1), run(2, began=T9)])
        self.ends(0, 60)


class NothingRequired(Case):
    def setUp(self):
        super().setUp()
        self.hub.needs = []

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


class Moving(Case):
    def test_a_new_push_starts_the_wait_again(self):
        self.hub.needs = []
        self.hub.checks, self.hub.runs = [check(2, "test", "in_progress")], [run(1, "in_progress")]
        self.at(120, head=B, checks=[], runs=[])
        self.at(180, checks=[check(3, "test", of=2)], runs=[run(2)])
        self.ends(0, 300)  # 120 + START_S, not 180
        self.assertEqual(self.head, B)

    def test_a_push_while_the_checks_are_read_is_no_verdict_on_the_old_commit(self):
        for word in ("success", "cancelled"):
            with self.subTest(word):
                self.now, self.hub.head = 0, A
                self.hub.checks, self.hub.runs = [check(2, "test", conclusion=word)], [run(1, conclusion=word)]

                def push():
                    self.hub.head, self.hub.checks, self.hub.runs = B, [], [run(2, "queued")]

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
                    self.ends(0, 60)
                    self.assertEqual(self.head, B)
        self.hub.tip = A
        self.ends(8, 660, "newest commit of its branch", limit=600)
        self.hub.source = None  # the fork is gone: nobody can push to it
        self.ends(0, 660)

    def test_a_new_base_while_the_checks_are_read(self):
        self.hub.checks, self.hub.runs = [check(2, "test")], [run(1)]
        self.hub.after["/actions/runs"] = lambda: vars(self.hub).update(base="release", needs=[("test", ACTIONS), ("gate", ACTIONS)])
        self.ends(3, 180, "gate (not listed yet)")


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
        self.assertEqual(len(self.hub.asked), 7, "at 0, 2, 6, 14, 29, 44 and 59 minutes")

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
        self.ends(8, 3600)

    def test_a_pull_request_it_cannot_see_ends_after_three_answers(self):
        for code in (401, 404):
            self.now, self.hub.down = 0, (code, {}, b"{}")
            self.ends(3, 360, "does not show it", str(code))

    def test_a_403_is_a_refusal_unless_it_is_a_rate_limit(self):
        self.hub.down = (403, {"X-RateLimit-Remaining": "4999"}, b'{"message":"Upgrade to GitHub Pro"}')
        self.ends(3, 360, "does not show it", "Upgrade to GitHub Pro")
        self.now, self.hub.down = 0, (403, {"X-RateLimit-Remaining": "4999"}, b'{"message":"You have exceeded a secondary rate limit."}')
        self.at(700, down=None)
        self.ends(0, 840)

    def test_the_time_limit_names_what_it_waits_for(self):
        self.hub.checks = [check(2, "test", "in_progress")]
        self.ends(8, 600, "after 10 min", "test (in_progress)", limit=600)

    def test_an_unchanged_answer_costs_no_rate_limit(self):
        self.hub.checks = [check(2, "test", "in_progress")]
        self.wait(limit=600)
        codes = [c for _, _, c in self.hub.asked]
        self.assertEqual((codes[:6], set(codes[6:])), ([200] * 6, {304}))
        self.assertEqual(len(codes), 60, "ten rounds of six reads: once a minute")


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


class Command(Case):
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
        self.hub.checks = []
        self.says(8, rf"time limit: o/r#5 at {A}: after 2 s, still waiting for: test \(not listed yet\)")
        self.hub.merged, self.hub.state = True, "closed"
        self.says(3, f"cannot finish: o/r#5 at {A}: it is merged")
        log = (self.tmp / "state/log/pr-wait.log").read_text()
        events = [json.loads(line)["event"] for line in log.splitlines()]
        self.assertEqual(events[:4], ["process.start", "pr_wait.started", "pr_wait.ended", "process.stop"])
        self.assertIn("pr_wait.waiting", events)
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
    ("a required check not listed is forgotten", '            missing.append({"name": name', '            [].append({"name": name'),
    ("what still runs is not waited for", "    if going:\n", "    if False:\n"),
    ("a new conclusion passes", "return True if c[\"conclusion\"] in PASSING else False if c[\"conclusion\"] in FAILING else None", "return c[\"conclusion\"] not in FAILING"),
    ("cancelled passes", '    "cancelled",\n', ""),
    ("the runs still going are not judged", "    going = those(None)\n", "    going = [c for c in those(None) if c not in runs]\n"),
    ("only what is required is waited for", "    going = those(None)\n", "    going = [c for c in must if passed(c) is None]\n"),
    ("a failure that is not required is ready", "if failed := [c for c in bad if c not in stuck]:", "if failed := []:"),
    ("any failure ends it at once", "if bad := [c for c in must if passed(c) is False]:", "if bad := those(False):"),
    ("a required failure waits for the rest", "if bad := [c for c in must if passed(c) is False]:", "if bad := []:"),
    ("a failure is not said to be not required", '"" if workflows else "not required: "', '""'),
    ("a run no ruleset names is said to be not required", '"" if workflows else "not required: "', '"not required: "'),
    ("a run that waits for approval failed", '"action_required": "waits for approval", ', ""),
    ("a run that could not start failed", ', "startup_failure": "could not start"', ""),
    ("a check nothing will report is waited for", "if missing and quiet_s < START_S:", "if missing:"),
    ("a check may not appear late", "if missing and quiet_s < START_S:", "if False:"),
    ("the late check's time starts with the commit", "if missing and quiet_s < START_S:", "if missing and seen_s < START_S:"),
    ("a named check beside a workflows rule is forgotten", "if not any(app in (None, c[\"app\"]) for c in named):", "if not workflows and not any(app in (None, c[\"app\"]) for c in named):"),
    ("rulesets replace the protection", "needed |= {one(c[", "needed = {one(c["),
    ("a ruleset's app is not read", 'one(c["context"], c.get("integration_id"))', 'one(c["context"], None)'),
    ("rules come thirty to a page", "?per_page=100&page={page}\",\n            keep=lambda b: [(r", "?page={page}\",\n            keep=lambda b: [(r"),
    ("rulesets are not asked", 'if kind == "required_status_checks":', "if False:"),
    ("one page of rules is enough", "if len(rules) < 100:", "if True:"),
    ("a workflows rule is not seen", 'workflows |= kind == "workflows"', "pass"),
    ("the older field is not read", " + [one(c, None) for c in rule[\"contexts\"] if c not in dict(named)]", ""),
    ("any app may set a pinned check", "if not any(app in (None, c[\"app\"]) for c in named):", "if not named:"),
    ("a status beside a check is not read", "must += [c for c in named if app is None or c[\"app\"] in (None, app)]", "must += [c for c in named if c[\"app\"] is not None]"),
    ("a second run does not set the first aside", 'if run and runs[run["of"]] is not run:', "if False:"),
    ("an older run that still goes is dropped", ' or r["status"] != "completed"]', "]"),
    ("an older run that ended still counts", ' or r["status"] != "completed"]', " or True]"),
    ("a run skipped whole takes the older one's place", 'r["conclusion"] != "skipped", ', ""),
    ("an older run started again is not the newest", '"skipped", r["began"], r["id"])', '"skipped", r["id"])'),
    ("an earlier attempt's checks count", 'if again and c["status"] == "completed":', "if False:"),
    ("two workflows' checks of one name are one", 'newest[run["of"] if run else c["app"], c["name"]] = c', 'newest[c["app"], c["name"]] = c'),
    ("the first check of a name counts", 'for c in sorted(checks, key=lambda c: c["id"]):', 'for c in sorted(checks, key=lambda c: -c["id"]):'),
    ("the first status of a name counts", 'for s in sorted(statuses, key=lambda s: s["id"])', 'for s in sorted(statuses, key=lambda s: -s["id"])'),
    ("a list cut short passes", 'if len(rows) >= got["total"]:', "if True:"),
    ("a short list asks for ever", 'if not got["rows"]:', "if False:"),
    ("runs get no time to appear", "if seen_s < START_S and not (runs and all_named):", "if False:"),
    ("no run yet is fine once the required ones passed", "not (runs and all_named):", "not all_named:"),
    ("the wait does not start again on a push", "            head, since, quiet = sha, clock(), None", "            head = sha"),
    ("a push during the reads is not seen", "if code is not None and pull(gh, repo, number) != pr:", "if False:"),
    ("only a new commit is seen", "pull(gh, repo, number) != pr:", 'pull(gh, repo, number)["head"] != head:'),
    ("a branch ahead of the pull request is not seen", "if code is not None and lags(gh, pr):", "if False:"),
    ("a fork's branch is looked for here", "/repos/{pr['source']}/git", "/repos/o/r/git"),
    ("a deleted fork is asked for ever", 'if not pr["source"]:', "if False:"),
    ("an unknown merge state is ready", 'if code == READY and pr["mergeable"] is not True:', "if False:"),
    ("a conflict is waited out", 'if pr["mergeable"] is False:', "if False:"),
    ("a draft is waited for", 'if pr["draft"]:', "if False:"),
    ("a closed one is waited for", 'if not pr["open"]:', "if False:"),
    ("no run at all is waited for", "if not runs and (missing or not all_named) and has_workflow():", "if False:"),
    ("a missed push reads as no workflow", "(missing or not all_named) and has_workflow():", "missing and has_workflow():"),
    ("no workflow reads as tests passed", "    if not runs:\n", "    if False:\n"),
    ("a failed read ends it", "        except UNREAD as e:\n", "        except ZeroDivisionError as e:\n"),
    ("it does not back off", "min(every * 2**unread, BACKOFF_MAX_S)", "every"),
    ("it asks before GitHub allows", "every, asked_to_wait(e))", "every)"),
    ("the time limit is ready", "return LIMIT, head,", "return READY, head,"),
    ("one 404 ends it", "REFUSALS = 3", "REFUSALS = 1"),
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
