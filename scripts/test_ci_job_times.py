#!/usr/bin/env python3
"""Tests for ci_job_times.py: python3 -I scripts/test_ci_job_times.py"""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("ci_job_times", HERE / "ci_job_times.py")
times = importlib.util.module_from_spec(spec)
spec.loader.exec_module(times)

FLOW = """name: CI
jobs:
  # a comment
  long:
    name: Long one
    timeout-minutes: 100
    steps:
      - name: A step
        timeout-minutes: 1
  part:
    name: Part (${{ matrix.part }})
    timeout-minutes: 20 # twice its time
  bare:
    timeout-minutes: 5
  none:
    name: No limit
"""


def job(name, took, conclusion="success"):
    return {"name": name, "conclusion": conclusion, "started_at": "2026-12-31T00:00:00Z",
            "completed_at": f"2026-12-31T{took // 60:02}:{took % 60:02}:00Z"}


class Report(unittest.TestCase):
    def lines(self, *jobs):
        return times.report(list(jobs), times.limits(FLOW))

    def warned(self, *jobs):
        return [line for line in self.lines(*jobs) if line.startswith("::warning::")]

    def test_only_past_the_share(self):
        self.assertEqual(self.warned(job("Long one", 80)), [])
        self.assertEqual(self.warned(job("Long one", 81)), [
            "::warning::Long one took 81 of its 100 minutes: make it faster or split it before it is stopped"])

    def test_a_job_that_failed_or_was_stopped_counts(self):
        self.assertEqual(len(self.warned(job("Long one", 100, "cancelled"), job("bare", 5, "failure"))), 2)

    def test_a_matrix_and_a_called_workflow_have_their_own_limit(self):
        self.assertEqual(len(self.warned(job("Part (wall 1/8)", 17), job("Browser suites / Part (phone)", 17))), 2)
        self.assertEqual(self.warned(job("Part (wall 1/8)", 16)), [])

    def test_a_step_s_limit_is_not_the_job_s(self):
        self.assertEqual(self.warned(job("Long one", 2)), [])

    def test_skipped_and_running_jobs_have_no_time(self):
        running = {"name": "Long one", "conclusion": None, "started_at": "2026-12-31T00:00:00Z", "completed_at": None}
        self.assertEqual(self.lines(running, job("Long one", 90, "skipped")), [])

    def test_a_job_with_no_limit_is_named(self):
        self.assertEqual(self.lines(job("No limit", 3))[-1], "no time limit found for: No limit")

    def test_every_job_of_the_real_workflows_has_a_limit(self):
        import re
        for flow in ("ci.yml", "browser.yml"):
            text = (times.FLOWS / flow).read_text(encoding="utf-8")
            called = len(re.findall(r"^    uses: ", text, re.M))
            self.assertEqual(len(times.limits(text)), len(re.findall(r"^  [a-z-]+:$", text.split("\njobs:\n")[1], re.M)) - called, flow)

    def test_the_command_reads_every_page(self):
        with tempfile.TemporaryDirectory() as d:
            pages = Path(d) / "jobs.json"
            pages.write_text(json.dumps([{"jobs": [job("bare", 1)]}, {"jobs": [job("Long one", 99)]}]))
            flow = Path(d) / "ci.yml"
            flow.write_text(FLOW)
            done = subprocess.run([sys.executable, "-I", str(HERE / "ci_job_times.py"), str(pages), str(flow)], capture_output=True, text=True, check=True)
        self.assertIn("::warning::Long one took 99", done.stdout)
        self.assertIn("  99.0 min  Long one\n   1.0 min  bare", done.stdout)


if __name__ == "__main__":
    unittest.main()
