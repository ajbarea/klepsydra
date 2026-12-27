"""Tests for briefing.py and its part of `fleet tidy report`, with a fake gh and a fake techne.

    python3 -I fleet/test_briefing.py            the cases
    python3 -I fleet/test_briefing.py --mutate   each rule broken in a copy: a case must then fail

fleet/test_finished.py asks techne's own cleanup check, in CI.
"""

import contextlib
import datetime as dt
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "tests"))
import isolate  # noqa: E402

CODE = os.environ.get("TIDY_CODE") or str(HERE)  # a broken copy, for --mutate
isolate.here()  # before anything reads a default: never this machine's own fleet
sys.path.insert(1, CODE)
import briefing  # noqa: E402
import finished  # noqa: E402
import tidy  # noqa: E402

TODAY = dt.date(2026, 12, 25)
STATES = {("me/a", 1): "MERGED", ("me/a", 2): "CLOSED", ("me/a", 3): "OPEN", ("me/b.c", 1): "MERGED"}
FAKE_GH = f"""#!{sys.executable} -I
import json, re, sys
states = {STATES!r}
asked = re.findall(r'(r\\d+): repository\\(owner: "([^"]+)", name: "([^"]+)"\\) {{ it: issueOrPullRequest\\(number: (\\d+)\\)', sys.argv[-1])
if sys.argv[1:4] != ["api", "graphql", "-f"] or not asked: sys.exit("gh: what?")
data = {{}}
for name, owner, repo, n in asked:
    state = states.get((f"{{owner}}/{{repo}}", int(n)))
    data[name] = {{"it": {{"state": state}} if state else None}} if repo != "gone" else None
print(json.dumps({{"data": data}}))
sys.exit(1 if None in data.values() else 0)
"""
CLEANUP = """
import types
from pathlib import Path
def load_config(at): return types.SimpleNamespace(transient=["own"], keep=["mine"], errors=[])
def transient_status(at, cfg, today):
    assert cfg.transient == ["**"] and cfg.keep[0] == "mine" and "queue.md" in cfg.keep and "shots/**" in cfg.keep
    assert str(today) == "2026-12-25" and (at / "queue.md").is_file()
    bare = {"": ["x.txt"], "review": ["a", "b"], "review/deep": ["c"], "review/deep/er/still": ["d", "e"]}
    return types.SimpleNamespace(bare=bare, stale={"review/old.md": "expired 2026-12-01"})
"""


def link(repo: str, n: int, kind: str = "issues") -> str:
    return f"[{repo}#{n}](https://github.com/{repo}/{kind}/{n})"


class Briefing(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.top = Path(os.path.realpath(tempfile.mkdtemp(prefix="fleet-briefing-")))
        self.addCleanup(shutil.rmtree, self.top)
        self.at = self.top / "briefing"
        self.at.mkdir()
        self.write("", "")
        self.gh(FAKE_GH)
        self.techne(CLEANUP)
        env = mock.patch.dict(os.environ, FLEET_BRIEFING=str(self.at), FLEET_TECHNE=str(self.top / "techne"))
        env.start()
        self.addCleanup(env.stop)
        for module, name, value in (
            (briefing, "GH", str(self.top / "gh")),
            (tidy, "NOW", dt.datetime(2026, 12, 25, 12).timestamp()),
        ):
            patch = mock.patch.object(module, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def gh(self, text: str) -> None:
        (self.top / "gh").write_text(text)
        (self.top / "gh").chmod(0o755)

    def techne(self, text: str) -> None:
        at = self.top / "techne/plugins/techne/_shared/cleanup.py"
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_text(text)

    def write(self, queue: str, needs: str) -> None:
        (self.at / "queue.md").write_text(queue)
        (self.at / "needs-you.md").write_text(needs)

    def said(self) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = tidy.briefing_report()
        return code, out.getvalue()

    def queue(self, *lines: str) -> list[tuple[int, str]]:
        return [(x.number, x.why) for x in briefing.queue_lines("\n".join(lines))]

    def needs(self, *lines: str) -> list[tuple[int, str]]:
        return [(x.number, x.why) for x in briefing.needs_you_lines("\n".join(lines), TODAY)]

    def test_a_queue_line_is_named_when_all_it_links_is_closed(self):
        done, not_done = "marked done", "not marked done"
        closed = "all it links is closed on GitHub; "
        self.assertEqual(
            self.queue(
                "# Fleet queue",
                f"- ✅ **a** {link('me/a', 1, 'pull')}",
                f"- 📋 **b** {link('me/a', 1)} and {link('me/b.c', 1)}",
                f"- 🔄 **c** {link('me/a', 2)} then {link('me/a', 3)}",
                f"- ✅ **d** {link('me/a', 3)}",
                f"- 📋 **e** {link('me/a', 99)}",
                f"- 📋 **f** {link('me/gone', 1)}",
                "- 📋 **g** no link",
                "- ✅ **h** no link",
                "- ✅ **i** this part 📋 the next one",
                "- **j** part one ✅ is done, part two is not",
                "",
                f"Not an item {link('me/a', 1)}",
            ),
            [(2, closed + done), (3, closed + not_done), (9, done)],
        )

    def test_a_part_still_marked_open_leaves_the_line_open(self):
        a = link("me/a", 1)
        self.assertEqual(self.queue(f"- 📋 **x** ✅ {a} merged. 📋 Next: y", f"- ✅ **x** {a}", "  ⏳ y", f"- **x** {a} 🔄 y"), [])
        self.assertEqual([n for n, _ in self.queue(f"- 📋 **x** ✅ {a} merged.", f"- 🔴 {a}", f"- **x** {a} ✅")], [1, 2, 3])

    def test_the_lines_that_belong_to_an_item_count_with_it(self):
        self.assertEqual(self.queue(f"- ✅ **a** {link('me/a', 1)}", f"  - then {link('me/a', 3)}"), [])
        self.assertEqual(self.queue("- ✅ **a**\r", "\t📋 the rest\r"), [])
        self.assertEqual(self.queue(f"- ✅ **a** {link('me/a', 1)}", f"and then {link('me/a', 3)}, still open"), [])
        self.assertEqual(self.queue(f"- ✅ **a** {link('me/a', 1)}", "", f"  and {link('me/a', 3)}"), [])
        self.assertEqual(self.queue(f"1. ✅ **a** {link('me/a', 1)}\rand {link('me/a', 3)}"), [])
        for after in (("", f"Text {link('me/a', 3)}"), ("## Next", f"  {link('me/a', 3)}"), (f"2) {link('me/a', 3)}",)):
            with self.subTest(after):
                named = self.queue(f"- ✅ **a** {link('me/a', 1)}", *after)
                self.assertEqual([n for n, _ in named], [1])

    def test_a_link_it_cannot_read_leaves_the_line_open(self):
        done = f"- ✅ **a** {link('me/a', 1)}"
        self.assertEqual(len(self.queue(f"{done} and http://www.GitHub.com/me/a/issues/1")), 1)
        for more in (
            "https://www.github.com/me/a/issues/3", "http://GitHub.com/me/a/pull/3", "https://GitHub.com/me/a/milestone/2",
            f"https://github.com/me/a/issues/{'1' * 5000}", "#3", "(#3)", "me/a#3", "a#3", "[a list](https://github.com/me/a/issues)",
            "b#1", "you/a#1", "[#1](https://example.org)/#3", f"[#1 and #3]({'https://github.com/me/a/issues/1'})", "[#3 waits](x)",
            f"{'r' * 200}#1", "x\n#3 is next", "x\n#nothing, then #3",
        ):  # fmt: skip
            with self.subTest(more[:60]):
                self.assertEqual(self.queue(f"{done} and {more}"), [])
                self.assertEqual(self.queue(f"- ✅ **a** {more}"), [])
        self.assertEqual(self.queue(f"{done} {link('me/b.c', 1)}, and #1 of who knows"), [])
        self.assertEqual(len(self.queue(f"{done}, #1, a#1, (A#1), ME/a#1", "# 3 is a heading, and #3 not the item's")), 1)

    def test_a_very_long_line_is_read_at_once(self):
        for long in ("-" * 200_000, "a." * 100_000, "#1 " * 60_000, "[" * 200_000, "https://github.com/" * 10_000):
            with self.subTest(long[:5]):
                began = time.monotonic()
                self.queue(f"- ✅ **a** {link('me/a', 1)} {long}")
                self.assertLess(time.monotonic() - began, 5)  # it took minutes

    def test_no_answer_from_github_names_no_line(self):
        for text in ("#!/bin/sh\necho no login >&2; exit 4\n", "#!/bin/sh\necho '{\"data\": null}'\n", "#!/bin/sh\necho '[]'\n"):
            self.gh(text)
            with self.subTest(text), self.assertRaises(briefing.Unread):
                self.queue(f"- ✅ **a** {link('me/a', 1)}")
        self.gh("#!/bin/sh\nexec sleep 60\n")
        with mock.patch.object(briefing, "GH_TIMEOUT", 0.2), self.assertRaisesRegex(briefing.Unread, r"^.{,60}$"):
            self.queue(f"- ✅ **a** {link('me/a', 1)}")
        self.gh("#!/bin/sh\nexit 9\n")
        self.assertEqual(self.queue("- ✅ **a** no link, so nobody is asked"), [(1, "marked done")])

    def test_a_date_that_has_passed(self):
        self.assertEqual(
            self.needs(
                "- 📋 **Thu 12-24: call**",
                "- 📋 **Fri 12-25: today**",
                "- 📋 **Mon 01-04 or Tue 01-05: next year**",
                "- 📋 **Thu 07-01: more than half a year on**",
                "- 📋 **Thu 12-24 to 12-28: not over yet**",
                "- 📋 **Read pages 10-12**",
                "- 📋 **Mon 12-24: that was a Thursday**",
                "- 📋 **Thu 12-24 or Fri 02-30: who knows**",
                "- 📋 **Tue 12-22, or by 2027-01-05**",
                "- 📋 **By 2026-12-01**",
                "- 📋 **Wed 12-23 or Mon 12-28: one is to come**",
                "- 📋 **Read it.** Sent on Tue 12-01.",
                "- 📋 **Fri 02-30: no such day**",
                "- 📋 **Mon 2026-12-01: that was a Tuesday**",
                "- ✅ **Paid**",
                "- **Dr. X, nudge from Tue 12-22:** the form",
            ),
            [
                (1, "its date, Thu 12-24, has passed"),
                (10, "its date, Tue 12-01, has passed"),
                (15, "marked done"),
                (16, "its date, Tue 12-22, has passed"),
            ],
        )

    def test_the_year_is_the_nearest_one(self):
        self.assertEqual(briefing.nearest(12, 30, dt.date(2027, 1, 4)), dt.date(2026, 12, 30))
        self.assertEqual(briefing.nearest(1, 4, TODAY), dt.date(2027, 1, 4))
        self.assertEqual(briefing.nearest(2, 29, dt.date(2028, 1, 1)), dt.date(2028, 2, 29))
        self.assertIsNone(briefing.nearest(13, 1, TODAY))
        self.assertEqual(briefing.nearest(7, 1, TODAY), dt.date(2026, 7, 1))
        self.assertEqual(briefing.nearest(7, 1, TODAY, "Thu"), dt.date(2027, 7, 1))

    def test_the_report_names_each_part(self):
        self.write(
            f"<!-- budget: 5 words -->\n- ✅ **a** {link('me/a', 1)} {'long ' * 40}\n",
            "<!-- budget: 1,000 words, 2 pages -->\n- 📋 **Thu 12-24: call\x1b[2J**\n",
        )
        code, said = self.said()
        self.assertEqual(code, 0, said)
        for line in (
            "queue.md: 49 words, over its budget of 5",
            "queue.md: 1 lines to look at:",
            "  line 2: all it links is closed on GitHub; marked done: - ✅ **a**",
            "needs-you.md: 1 lines to look at:",
            "  line 2: its date, Thu 12-24, has passed: - 📋 **Thu 12-24: call\\x1b[2J**",
            "briefing files: 4 places with no end date, or past it:",
            "  at the top: 1 file(s) with no owner and end date",
            "  review/: 2 file(s) with no owner and end date",
            "  review/deep/: 3 file(s) with no owner and end date",
            "  review/old.md: expired 2026-12-01",
        ):
            self.assertIn(line, said)
        self.assertNotIn("needs-you.md: 1,", said)
        self.assertNotIn("\x1b", said)
        self.assertLess(max(map(len, said.splitlines())), 200)

    def test_a_part_that_cannot_be_read_hides_no_other(self):
        self.write(f"- ✅ **a** {link('me/a', 1)}\n", "- ✅ **paid**\n")
        self.gh("#!/bin/sh\necho no login >&2; exit 4\n")
        self.techne("raise SystemExit('broken')")
        code, said = self.said()
        self.assertEqual(code, 1)
        self.assertIn("queue.md: not looked at: GitHub did not say which links are closed: no login", said)
        self.assertIn("needs-you.md: 1 lines to look at:", said)
        self.assertIn("briefing files: not looked at: techne's cleanup check", said)
        self.assertIn("broken", said)

    def test_what_is_written_by_hand_ends_no_report(self):
        for budget in ("<!-- budget: , words -->", f"<!-- budget: {'9' * 5000} words -->"):
            self.write(f"{budget}\n- ✅ **a**\n", "")
            self.assertIn("queue.md: 1 lines to look at:", self.said()[1])
        (self.at / "queue.md").write_bytes(b"- \xe2\x9c\x85 **a\xff**\n")
        code, said = self.said()
        self.assertEqual(code, 0)
        self.assertIn("line 1: marked done: - ✅ **a\\udcff**", said)

    def test_a_queue_line_the_board_cannot_read_is_named(self):
        self.write("- 📋 **a** {agent: Mara}\n", "")
        self.assertEqual(self.said()[1].splitlines()[0], "queue.md: 0 lines to look at")
        self.write("- 📋 **a\x1b[2J** {craft: paint}\n", "")
        self.assertIn('queue.md: line 1 ("a [2J") has `craft: paint`: use one of', self.said()[1].splitlines()[0])

    def test_any_part_that_fails_is_said_and_ends_with_1(self):
        self.write("- ✅ **a**\n", "- ✅ **paid**\n")
        for part in ("queue_lines", "needs_you_lines", "undated", "folder"):
            for error in (briefing.Unread, finished.Unread, OSError, ValueError):
                with self.subTest(part=part, error=error), mock.patch.object(briefing, part, side_effect=error("n\x1bo")):
                    code, said = self.said()
                    self.assertEqual(code, 1)
                    self.assertIn("not looked at: n\\x1bo", said)
                    self.assertEqual(said.count("not looked at"), 1)

    def test_the_whole_report_ends_with_1_when_the_briefing_did(self):
        for work, built, before, brief in ((0, 0, 0, 0), (0, 0, 0, 1), (0, 0, 1, 0), (0, 1, 0, 0), (1, 0, 0, 0)):
            with (
                self.subTest(work=work, built=built, before=before, brief=brief),
                mock.patch.object(tidy, "work_report", return_value=work),
                mock.patch.object(tidy, "stages_report", return_value=built),
                mock.patch.object(tidy, "before_report", return_value=before),
                mock.patch.object(tidy, "briefing_report", return_value=brief),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(tidy.report(), work | built | before | brief)

    def test_a_folder_that_cannot_be_read_and_an_odd_name_are_said(self):
        self.techne(CLEANUP.replace('"": ["x.txt"]', '"a\\x1b[2J": ["x.txt"]'))
        (self.at / "review").mkdir()
        with mock.patch.object(briefing, "ASKED", "import os\nreal = os.scandir\ndef no(at):\n    if str(at).endswith('review'): raise PermissionError(13, 'no', str(at))\n    return real(at)\nos.scandir = no\n" + briefing.ASKED):
            code, said = self.said()
        self.assertEqual(code, 1)
        self.assertIn("briefing files: not looked at: review/: cannot be read", said)
        self.assertIn("  a\\x1b[2J/: 1 file(s)", said)
        self.assertNotIn("\x1b", said)

    def test_a_file_that_cannot_be_read_is_said(self):
        (self.at / "review").mkdir()
        (self.at / "review/README.md").touch(0o000)
        os.mkfifo(self.at / "pipe.md")  # never opened: it would wait for a writer
        no = "import builtins\nreal = open\ndef no(p, *a, **k):\n    if str(p).endswith('README.md'): raise PermissionError(13, 'no', str(p))\n    return real(p, *a, **k)\nbuiltins.open = no\n"
        asked = mock.patch.object(briefing, "ASKED", no + briefing.ASKED)  # root may read any mode
        with asked, mock.patch.object(briefing, "CHECK_TIMEOUT", 15):
            code, said = self.said()
        self.assertEqual((code, said.splitlines()[-1]), (1, "briefing files: not looked at: review/README.md: cannot be read"))

    def test_a_rule_that_techne_cannot_read_ends_with_1(self):
        self.techne(CLEANUP.replace("errors=[]", 'errors=["a bad\\x1b rule"]'))
        code, said = self.said()
        self.assertEqual((code, said.splitlines()[-1]), (1, "briefing files: not looked at: a bad\\x1b rule"))
        self.assertIn("briefing files: 4 places", said)

    def test_each_mutants_text_is_in_its_file_once(self):
        for what, old, _, *name in BROKEN:
            with self.subTest(what):
                self.assertEqual((HERE / (name or ["briefing.py"])[0]).read_text().count(old), 1)

    def test_the_folder_the_dispatcher_resolved_comes_first(self):
        with mock.patch.dict(os.environ, BRIEFING_DIR=str(self.at), FLEET_BRIEFING="/nowhere"):
            self.assertEqual(briefing.folder(), self.at)

    def test_only_the_briefing_is_looked_at(self):
        for change in ({"FLEET_BRIEFING": ""}, {"FLEET_BRIEFING": "briefing"}, {"FLEET_BRIEFING": str(self.top)}):
            with self.subTest(change), mock.patch.dict(os.environ, change):
                code, said = self.said()
                self.assertEqual((code, said.splitlines()[0][:27]), (1, "briefing: not looked at: FL" if "/" not in change["FLEET_BRIEFING"] else f"briefing: not looked at: {self.top}"[:27]))
        (self.at / "needs-you.md").unlink()
        self.assertIn("so it is not the briefing", self.said()[1])

    def test_it_writes_nothing(self):
        self.write(f"- ✅ **a** {link('me/a', 1)}\n", "- 📋 **Thu 12-24: call**\n")
        before = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.at.rglob("*")}
        self.said()
        self.assertEqual({p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.at.rglob("*")}, before)
        self.assertEqual([p.name for p in (self.top / "techne").rglob("*") if p.is_file()], ["cleanup.py"])

    def test_a_techne_that_hangs_is_no_answer(self):
        self.techne("import time; time.sleep(60)")
        with mock.patch.object(briefing, "CHECK_TIMEOUT", 0.5), self.assertRaisesRegex(briefing.Unread, r"^.{,60}$"):
            briefing.undated(self.at, TODAY)


T = "tidy.py"
# (what is broken, old, new, in tidy.py and not briefing.py): a case must then fail.
BROKEN = [
    ("a link GitHub did not answer for", 'in ("CLOSED", "MERGED")', 'in ("CLOSED", "MERGED", None)'),
    ("a merged one", '("CLOSED", "MERGED")', '("CLOSED",)'),
    ("one open link of two", "named <= shut", "named & shut"),
    ("a line with no link", "if named and named <= shut", "if named <= shut"),
    ("a check mark with an open mark", " and not any(m in text for m in OPEN)", ""),
    ("a check mark somewhere", ".startswith(DONE)", ".count(DONE)"),
    ("a check mark and an open link", "elif checked(item) and not named:", "elif checked(item):"),
    ("the lines below an item", 'line[:1] in (" ", "\\t") or', "False or"),
    ("the next line, not indented", '(near and not HEADING.match(line))', "False"),
    ("a heading", 'near and not HEADING.match(line)', "near"),
    ("a number at the start of a line", 'HEADING.match(line)', 'line.startswith("#")'),
    ("a new paragraph", "            near = False\n        elif going", "            pass\n        elif going"),
    ("the end of an item", "        else:\n            going = near = False", "        else:\n            pass"),
    ("a numbered item", "|\\d{1,9}[.)]", ""),
    ("work it cannot read", "if names_more(item, named):", "if False:"),
    ("another page of GitHub", 'if "github.com" in rest.lower():', "if False:"),
    ("another page's spelling", "rest.lower()", "rest"),
    ("a number no link goes to", ", hit[1]) not in known:", ", hit[1]) in ():"),
    ("another repo's number", 'for repo in (slug.lower(),', 'for repo in ("b", slug.lower(),'),
    ("a number of its own link", ', slug.split("/")[1].lower())', ",)"),
    ("another owner's repo", 'r"[^\\w./-]"', 'r"[^\\w.-]"'),
    ("a bare number of two repos", " if len(slugs) == 1}", "}"),
    ("a file that cannot be opened", "except OSError: shut.append", "except OSError: list"),
    ("a pipe among the files", " and os.path.isfile(path)", ""),
    ("a repo's name in capitals", "before)[-1].lower()", "before)[-1]"),
    ("a part still open", " and not open_later(item)", ""),
    ("the first mark is the line's own", "body[len(first) :]", "body"),
    ("another spelling of a link", "https?://(?:www\\.)?github", "https://github"),
    ("a number too long", "(\\d{1,9})(?!\\d)", "(\\d+)"),
    ("a budget of commas", "(\\d[\\d,]{0,11})", "([\\d,]+)"),
    ("the weekday", "if not name or WEEK[d.weekday()] == name", "if True"),
    ("pages", "any(name or year for name, year, _, _ in said) and ", ""),
    ("one that is no date", " and all(found) else None", " and any(found) else None"),
    ("the installed techne", '"-I", "-B", "-c"', '"-I", "-c"'),
    ("a folder that cannot be read", 'sorted(said["shut"])', "()"),
    ("a rule techne cannot read", ', *said["errors"]]', "]"),
    ("an unread folder ends with 1", "return 1 if shut else failed", "return failed", T),
    ("a code in an unread name", 'print(f"briefing files: not looked at: {shown(said)}")', 'print(f"briefing files: not looked at: {said}")', T),
    ("the dispatcher's folder", 'os.environ.get("BRIEFING_DIR") or ', ""),
    ("bytes that are no text", 'errors="surrogateescape"', 'errors="strict"'),
    ("any error of a part", "(briefing.Unread, finished.Unread, OSError, ValueError)", "(briefing.Unread,)", T),
    ("an unread list ends with 1", "            failed = 1\n            continue", "            continue", T),
    ("the build folders' own end", "failed |= stages_report(asked, seen)", "stages_report(asked, seen)", T),
    ("the earlier reports' own end", "failed |= before_report(seen)", "before_report(seen)", T),
    ("the briefing's own end", "failed |= briefing_report()", "briefing_report()", T),
    ("a code in a file's name", 'print(f"  {shown(said)}")', 'print(f"  {said}")', T),
    ("a code in an error", 'print(f"{name}: not looked at: {shown(exc)}")', 'print(f"{name}: not looked at: {exc}")', T),
    ("no answer from GitHub", "raise Unread(f\"GitHub did not say which", "return set()\n        raise Unread(f\"GitHub did not say which"),
    ("a GitHub that hangs", "raise Unread(f\"GitHub did not say in {GH_TIMEOUT} s which links are closed\")", "raise Unread(str(exc) * 9)"),
    ("today", "day < today", "day <= today"),
    ("the last of two dates", "return max(found)", "return min(found)"),
    ("a date in the text", "DAY.findall(lead[1]) if lead", "DAY.findall(text) if lead"),
    ("a date with its year", "(int(year),) if year else (today", "(today"),
    ("the year", "else (today.year - 1, today.year, today.year + 1)", "else (today.year,)"),
    ("no such day", "except ValueError:  # no such day", "except KeyError:  # no such day"),
    ("the budget", "words > most", "words < most"),
    ("a folder that is not the briefing", 'or not (Path(named) / "needs-you.md").is_file()', ""),
    ("a folder named from here", "or not os.path.isabs(named)", ""),
    ("what stays without a date", '[*cfg.keep, *keep]', "keep"),
    ("a folder below", 'inside.split("/")[:2]', 'inside.split("/")'),
    ("a date that passed", 'for where, why in sorted(said["stale"].items())', "for where, why in ()"),
    ("a techne that hangs", "raise Unread(f\"techne's cleanup check did not answer in {CHECK_TIMEOUT} s\")", "raise Unread(str(exc) * 9)"),
]  # fmt: skip


def broken(top: str, i: int, name: str, old: str, new: str) -> subprocess.CompletedProcess[str]:
    at = Path(top, str(i))
    at.mkdir()
    for f in HERE.glob("*.py"):
        shutil.copy(f, at)
    text = (HERE / name).read_text()
    (at / name).write_text(text.replace(old, new) if old else text)
    cmd = [sys.executable, "-I", __file__, "-f"]
    return subprocess.run(cmd, env=os.environ | {"TIDY_CODE": str(at)}, capture_output=True, text=True, timeout=120)


def mutate() -> int:
    """How many of BROKEN no case sees; the unbroken copy must pass them first."""
    rows, bad = [(what, old, new, *(name or ["briefing.py"])) for what, old, new, *name in BROKEN], 0
    for what, old, _, name in rows:
        if (n := (HERE / name).read_text().count(old)) != 1:
            sys.exit(f"{what}: {n} times in {name}: {old}")
    with tempfile.TemporaryDirectory(prefix="fleet-briefing-") as top, ThreadPoolExecutor(4) as pool:
        if (run := broken(top, 0, "briefing.py", "", "")).returncode:
            sys.exit(f"the unbroken file fails its own tests:\n{run.stderr[-1500:]}")
        runs = [pool.submit(broken, top, i, name, old, new) for i, (_, old, new, name) in enumerate(rows, 1)]
        for (what, *_), one in zip(rows, runs, strict=True):
            caught = one.result().returncode
            print(f"{'caught  ' if caught else 'SURVIVED'}  {what}", flush=True)
            bad += not caught
    print(f"{len(BROKEN) - bad} of {len(BROKEN)} caught")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(mutate()) if "--mutate" in sys.argv else unittest.main()
