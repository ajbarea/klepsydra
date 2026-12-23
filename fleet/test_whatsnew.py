"""Tests for whatsnew.py with a fake gh and a scratch repository.
Run: python3 -I fleet/test_whatsnew.py"""

import json
import logging
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import whatsnew  # noqa: E402

# Answers each pull request a query names from $GH_PRS, and notes the numbers asked.
FAKE_GH = f"""#!{sys.executable} -I
import json, os, re, sys
if os.environ.get("GH_DOWN"):
    sys.exit("HTTP 502")
asked = [int(n) for n in re.findall(r"pullRequest\\(number:(\\d+)\\)", " ".join(sys.argv))]
with open(os.environ["GH_CALLS"], "a") as f:
    f.write(json.dumps(asked) + "\\n")
prs = json.load(open(os.environ["GH_PRS"]))
print(json.dumps({{"data": {{"repository": {{f"p{{n}}": prs.get(str(n)) for n in asked}}}}}}))
"""

NOW = int(time.time())


class Line(unittest.TestCase):
    def test_the_what_sentence_is_the_line_in_every_shape_it_is_written_in(self):
        for body in (
            "**Why.** Old.\n\n**What.** The tray opens Settings. More of it.",
            "**Why:** Old.\n\n**What:** The tray opens Settings.",
            "## Why\n\nOld.\n\n## What\n\nThe tray opens Settings. And more.",
            "### What changed\r\n\r\nThe tray opens Settings.\r\n",
            "**What**\nThe tray opens Settings.",
            "**What.** The **tray** opens [Settings](https://x.y/z) (#12, #13).",
        ):
            with self.subTest(body):
                self.assertEqual(
                    whatsnew.plain_line("feat: t (#1)", body), "The tray opens Settings"
                )

    def test_a_table_a_list_or_the_folded_depth_is_never_the_line(self):
        for body in (
            "**What.**\n\n| a | b |\n|---|---|\n| c | d |",
            "**What.**\n\n- one\n- two",
            "**What.**\n\n```\ncode\n```",
            "<details><summary>More</summary>\n\n**What.** Hidden depth.\n</details>",
            "",
        ):
            with self.subTest(body):
                self.assertEqual(
                    whatsnew.plain_line("feat(wall): show `x` (klepsydra#9)", body),
                    "Show x",
                )

    def test_with_no_what_the_opening_says_how_things_are_now(self):
        line = whatsnew.plain_line
        self.assertEqual(
            line("fix: t", "It broke. A click now opens the card. It now works."),
            "A click now opens the card",
        )
        self.assertEqual(line("fix: t", "Rows no longer jump."), "Rows no longer jump")
        # A sentence that leans on another, or stands under another label, is no line.
        for body in ("This now works.", "**Status.** CI is now green.", "It broke."):
            with self.subTest(body):
                self.assertEqual(line("fix!: the row (a, b)", body), "The row (a, b)")
        self.assertEqual(
            line("fix: t", "**What.** It now opens. The tray now opens."), "T"
        )

    def test_a_long_line_ends_at_a_word(self):
        line = whatsnew.plain_line("feat: " + "word " * 80, "")
        self.assertLessEqual(len(line), whatsnew.MAX_LINE)
        self.assertTrue(line.endswith("word…"), line)

    def test_a_dependency_bump_is_told_by_its_author_or_its_scope(self):
        for title, author, deps in (
            ("Bump x from 1 to 2", "dependabot", True),
            ("chore(deps): bump x", "ajbarea", True),
            ("ci(deps-dev): bump x", "ajbarea", True),
            ("feat: depend on less", "ajbarea", False),
        ):
            with self.subTest(title):
                self.assertEqual(whatsnew.dependencies(title, author), deps)


class Parts(unittest.TestCase):
    def test_a_file_belongs_to_what_installs_it(self):
        for files, parts in (
            (["src/wall.html"], ["app"]),
            (["src-tauri/src/main.rs", "fleet/x.sh"], ["app", "fleet"]),
            (["hooks/a.sh"], ["fleet"]),
            (["statusline/a.sh"], ["fleet"]),
            (["src/fleet/themes/kourai.json"], ["app", "fleet"]),
            (["README.md", ".github/workflows/ci.yml", "scripts/x.py"], []),
            (
                [
                    "src/a.test.js",
                    "fleet/test_x.sh",
                    "src-tauri/fleet/tests/fixtures/a.json",
                    "src-tauri/fleet/examples/phone.rs",
                ],
                [],
            ),
        ):
            with self.subTest(files):
                self.assertEqual(whatsnew.parts_of(files), parts)


class Makers(unittest.TestCase):
    def test_the_face_is_the_session_that_made_most_of_the_commits(self):
        with tempfile.TemporaryDirectory() as tmp:
            day = Path(tmp)
            (day / "hook-1.jsonl").write_text(
                "\n".join(
                    json.dumps({"k": "ship", "e": "commit", "sid": s, "sha": c * 12})
                    for s, c in (("s1", "a"), ("s2", "b"), ("s1", "c"), ("s3", "d"))
                )
                + '\n{"commit"\n["commit"]\n'
            )
            (day / "wall-1.jsonl").write_text(
                "".join(
                    json.dumps({"k": "who", "sid": s, "face": f}) + "\n"
                    for s, f in (("s1", "one"), ("s2", "two"))
                )
            )
            faces = whatsnew.makers(day)
        full = [c * 40 for c in "abcde"]
        self.assertEqual(whatsnew.maker(full, faces), "one")
        self.assertEqual(whatsnew.maker(full[:2], faces), "two", "a tie: the later")
        self.assertIsNone(whatsnew.maker(full[3:], faces), "no face known")
        self.assertIsNone(whatsnew.maker([], faces))


class Run(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.repo, self.data = self.tmp / "repo", self.tmp / "data"
        self.repo.mkdir()
        gh = self.tmp / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(0o755)
        self.prs = {}
        self.env = {
            "PATH": os.environ["PATH"],
            "HOME": str(self.tmp),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "FLEET_GH": str(gh),
            "GH_CALLS": str(self.tmp / "calls"),
            "GH_PRS": str(self.tmp / "prs.json"),
            "FLEET_STATE": str(self.tmp / "state"),
            "KLEPSYDRA_DIR": str(self.data),
            "WHATSNEW_REPO": str(self.repo),
        }
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", "git@github.com:o/r.git")

    def git(self, *args, at=NOW):
        env = self.env | {"GIT_COMMITTER_DATE": f"@{at} +0000"}
        who = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        return subprocess.run(
            ["git", "-C", str(self.repo), *who, *args],
            env=env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def merge(self, pr, at, path="src/a.js", main=True):
        """A squash merge of PR to main at time AT; returns its commit."""
        f = self.repo / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(f"{pr}\n")
        self.git("add", "-A")
        self.git("commit", "-qm", f"feat: subject {pr} (#{pr})", at=at)
        self.prs[pr] = {
            "title": f"feat: title {pr}",
            "body": f"**What.** Line {pr}.",
            "author": {"login": "ajbarea"},
            "commits": {"nodes": [{"commit": {"oid": "a" * 40}}]},
        }
        Path(self.env["GH_PRS"]).write_text(json.dumps(self.prs))
        if main:
            self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        return self.git("rev-parse", "HEAD")

    def run_it(self, mode, **env):
        return subprocess.run(
            [sys.executable, "-I", str(HERE / "whatsnew.py"), mode],
            env=self.env | env,
            capture_output=True,
            text=True,
        )

    def written(self, name):
        return json.loads((self.data / name).read_text())

    def lines(self):
        return [c["line"] for c in self.written("whatsnew.json")["changes"]]

    def asked(self):
        calls = Path(self.env["GH_CALLS"])
        return [json.loads(x) for x in calls.read_text().splitlines()]

    def test_an_install_records_its_commit_and_the_one_before_it(self):
        one = self.merge(1, NOW - 50)
        self.assertEqual(self.run_it("installed").returncode, 0)
        first = self.written("installed.json")["fleet"]
        self.assertEqual((first["commit"], first["previous"]), (one, None))
        self.assertEqual(first["committed_at"], NOW - 50)
        two = self.merge(2, NOW - 40)
        self.run_it("installed")
        # The same commit again: the one before it stays the last different one.
        for _ in range(2):
            fleet = self.written("installed.json")["fleet"]
            self.assertEqual(fleet["commit"], two)
            self.assertEqual(fleet["previous"]["commit"], one)
            self.assertNotIn("previous", fleet["previous"])
            self.run_it("installed")

    def test_a_branch_claims_only_the_main_it_left(self):
        one = self.merge(1, NOW - 50)
        self.git("checkout", "-qb", "work")
        self.merge(7, NOW - 30, main=False)
        self.assertEqual(self.run_it("stamp").stdout, f"{one} {NOW - 50}\n")
        self.run_it("installed")
        self.assertEqual(self.written("installed.json")["fleet"]["commit"], one)
        self.assertEqual(self.lines(), ["Line 1"], "nothing unmerged is listed")

    def test_the_list_is_main_newest_first_and_asks_once_a_pull_request(self):
        self.merge(1, NOW - 40 * 86400)
        self.merge(2, NOW - 50)
        self.merge(3, NOW - 40, path="README.md")
        self.run_it("installed")
        self.assertEqual(self.lines(), ["Line 3", "Line 2"], "30 days, newest first")
        self.assertEqual(
            [c["parts"] for c in self.written("whatsnew.json")["changes"]],
            [[], ["app"]],
        )
        self.merge(4, NOW - 30)
        self.run_it("stamp")
        self.assertEqual(self.lines(), ["Line 4", "Line 3", "Line 2"])
        self.assertEqual(self.asked(), [[3, 2], [4]])

    def test_with_github_down_the_subjects_stand_in_until_the_next_run(self):
        self.merge(1, NOW - 50)
        self.assertEqual(self.run_it("installed", GH_DOWN="1").returncode, 0)
        self.assertEqual(self.lines(), ["Subject 1"])
        self.assertIn(
            "HTTP 502", (self.tmp / "state/log/whatsnew.log").read_text(), "says why"
        )
        self.run_it("installed")
        self.assertEqual(self.lines(), ["Line 1"])

    def test_another_repository_or_a_broken_list_is_read_afresh(self):
        self.merge(1, NOW - 50)
        self.run_it("installed")
        self.git("remote", "set-url", "origin", "https://github.com/o/other")
        self.run_it("installed")
        (self.data / "whatsnew.json").write_text("[")
        self.run_it("installed")
        self.assertEqual(self.asked(), [[1], [1], [1]])
        self.assertEqual(self.written("whatsnew.json")["repo"], "o/other")
        # A remote elsewhere: GitHub is not asked at all.
        self.git("remote", "set-url", "origin", "https://example.org/o/r")
        self.run_it("installed")
        self.assertEqual(len(self.asked()), 3)
        self.assertEqual(self.lines(), ["Subject 1"])

    def test_the_makers_face_is_kept_once_found(self):
        self.merge(1, NOW - 50)
        day = self.data / "history"
        day.mkdir(parents=True)
        log = day / "wall-1.jsonl"
        log.write_text(
            json.dumps({"k": "ship", "e": "commit", "sid": "s", "sha": "a" * 12})
            + "\n"
            + json.dumps({"k": "who", "sid": "s", "face": "af_bella"})
        )
        for _ in range(2):
            self.run_it("installed")
            self.assertEqual(
                self.written("whatsnew.json")["changes"][0]["face"], "af_bella"
            )
            log.unlink(missing_ok=True)

    def test_a_folder_that_is_no_repository_fails_and_leaves_the_record(self):
        self.merge(1, NOW - 50)
        self.run_it("installed")
        before = self.written("installed.json")
        away = {
            "WHATSNEW_REPO": str(self.tmp),
            "GIT_CEILING_DIRECTORIES": str(self.tmp),
        }
        self.assertEqual(self.run_it("installed", **away).returncode, 1)
        stamp = self.run_it("stamp", **away)
        self.assertEqual(stamp.stdout, "")
        self.assertEqual(self.written("installed.json"), before)
        self.assertEqual(self.run_it("--help").returncode, 2, "no other word runs it")

    def test_more_than_a_batch_is_asked_in_several(self):
        numbers = list(range(1, whatsnew.BATCH + 3))
        prs = {n: {"title": str(n)} for n in numbers}
        Path(self.env["GH_PRS"]).write_text(json.dumps(prs))
        old, whatsnew.GH = whatsnew.GH, self.env["FLEET_GH"]
        self.addCleanup(setattr, whatsnew, "GH", old)
        os.environ |= {k: self.env[k] for k in ("GH_PRS", "GH_CALLS")}
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.assertEqual(sorted(whatsnew.ask_github("o/r", numbers)), numbers)
        self.assertEqual(sorted(len(a) for a in self.asked()), [2, whatsnew.BATCH])


if __name__ == "__main__":
    unittest.main()
