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
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "tests"))
import isolate  # noqa: E402

CODE = os.environ.get("TIDY_CODE") or str(HERE)  # a broken copy, for --mutate
isolate.here()  # before anything reads a default: never this machine's own fleet
sys.path.insert(1, CODE)
import briefing  # noqa: E402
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
def load_config(at): return types.SimpleNamespace(transient=["own"], keep=["mine"])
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
                f"Not an item {link('me/a', 1)}",
            ),
            [(2, closed + done), (3, closed + not_done), (9, done)],
        )

    def test_the_lines_that_belong_to_an_item_count_with_it(self):
        self.assertEqual(self.queue(f"- ✅ **a** {link('me/a', 1)}", f"  - then {link('me/a', 3)}"), [])
        self.assertEqual(self.queue("- ✅ **a**\r", "\t📋 the rest\r"), [])
        named = self.queue(f"- ✅ **a** {link('me/a', 1)}", "", "## Next", f"  {link('me/a', 3)}")
        self.assertEqual([n for n, _ in named], [1])

    def test_no_answer_from_github_names_no_line(self):
        for text in ("#!/bin/sh\necho no login >&2; exit 4\n", "#!/bin/sh\necho '{\"data\": null}'\n", "#!/bin/sh\necho '[]'\n"):
            self.gh(text)
            with self.subTest(text), self.assertRaises(briefing.Unread):
                self.queue(f"- ✅ **a** {link('me/a', 1)}")
        self.gh("#!/bin/sh\nexec sleep 60\n")
        with mock.patch.object(briefing, "GH_TIMEOUT", 0.2), self.assertRaises(briefing.Unread):
            self.queue(f"- ✅ **a** {link('me/a', 1)}")
        self.gh("#!/bin/sh\nexit 9\n")
        self.assertEqual(self.queue("- ✅ **a** no link, so nobody is asked"), [(1, "marked done")])

    def test_a_date_that_has_passed(self):
        self.assertEqual(
            self.needs(
                "- 📋 **Thu 12-24: call**",
                "- 📋 **Fri 12-25: today**",
                "- 📋 **Mon 01-04 or Tue 01-05: next year**",
                "- 📋 **Wed 12-23 or Mon 12-28: one is to come**",
                "- 📋 **Read it.** Sent on 12-01.",
                "- 📋 **Fri 02-30: no such day**",
                "- 📋 **By 2026-12-01: a year in front**",
                "- ✅ **Paid**",
                "- **Dr. X, nudge from Tue 12-22:** the form",
            ),
            [
                (1, "its date, Thu 12-24, has passed"),
                (8, "marked done"),
                (9, "its date, Tue 12-22, has passed"),
            ],
        )

    def test_the_year_is_the_nearest_one(self):
        self.assertEqual(briefing.nearest(12, 30, dt.date(2027, 1, 4)), dt.date(2026, 12, 30))
        self.assertEqual(briefing.nearest(1, 4, TODAY), dt.date(2027, 1, 4))
        self.assertEqual(briefing.nearest(2, 29, dt.date(2028, 1, 1)), dt.date(2028, 2, 29))
        self.assertIsNone(briefing.nearest(13, 1, TODAY))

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

    def test_a_techne_that_hangs_is_no_answer(self):
        self.techne("import time; time.sleep(60)")
        with mock.patch.object(briefing, "CHECK_TIMEOUT", 0.5), self.assertRaises(briefing.Unread):
            briefing.undated(self.at, TODAY)


# (what is broken in briefing.py, old, new): a case must then fail.
BROKEN = [
    ("a link GitHub did not answer for", 'in ("CLOSED", "MERGED")', 'in ("CLOSED", "MERGED", None)'),
    ("a merged one", '("CLOSED", "MERGED")', '("CLOSED",)'),
    ("one open link of two", "named <= shut", "named & shut"),
    ("a line with no link", "if named and named <= shut", "if named <= shut"),
    ("a check mark with an open mark", " and not any(m in text for m in OPEN)", ""),
    ("a check mark somewhere", ".startswith(DONE)", ".count(DONE)"),
    ("a check mark and an open link", "elif checked(item) and not named:", "elif checked(item):"),
    ("the lines below an item", 'line[:1] in (" ", "\\t")', "False"),
    ("a new paragraph", "            going = False\n    return", "            pass\n    return"),
    ("no answer from GitHub", "raise Unread(f\"GitHub did not say", "return set()\n        raise Unread(f\"GitHub did not say"),
    ("a GitHub that hangs", "    except (OSError, subprocess.TimeoutExpired) as exc:\n        raise Unread(f\"GitHub", "    except OSError as exc:\n        raise Unread(f\"GitHub"),
    ("today", "day < today", "day <= today"),
    ("the last of two dates", "return max((d for", "return min((d for"),
    ("a date in the text", "DAY.findall(lead[1])", "DAY.findall(text)"),
    ("a date with its year", "(?<![\\d-])(\\d{1,2})", "(\\d{1,2})"),
    ("the year", "(today.year - 1, today.year, today.year + 1)", "(today.year,)"),
    ("no such day", "except ValueError:  # no such day", "except KeyError:  # no such day"),
    ("the budget", "words > most", "words < most"),
    ("a folder that is not the briefing", 'or not (Path(named) / "needs-you.md").is_file()', ""),
    ("a folder named from here", "or not os.path.isabs(named)", ""),
    ("what stays without a date", '[*cfg.keep, *keep]', "keep"),
    ("a folder below", 'inside.split("/")[:2]', 'inside.split("/")'),
    ("a date that passed", 'for where, why in sorted(said["stale"].items())', "for where, why in ()"),
    ("a techne that hangs", "    except (OSError, subprocess.TimeoutExpired) as exc:\n        raise Unread(f\"techne", "    except OSError as exc:\n        raise Unread(f\"techne"),
]  # fmt: skip


def mutate() -> int:
    """How many of BROKEN no case sees; the unbroken copy must pass them first."""
    text, bad = (HERE / "briefing.py").read_text(), 0
    with tempfile.TemporaryDirectory(prefix="fleet-briefing-") as top:
        for i, (what, old, new) in enumerate([("nothing", "", ""), *BROKEN]):
            if old and text.count(old) != 1:
                sys.exit(f"{what}: {text.count(old)} times in briefing.py: {old}")
            at = Path(top, str(i))
            at.mkdir()
            for f in HERE.glob("*.py"):
                shutil.copy(f, at)
            (at / "briefing.py").write_text(text.replace(old, new) if old else text)
            run = subprocess.run(
                [sys.executable, "-I", __file__], env=os.environ | {"TIDY_CODE": str(at)},
                capture_output=True, text=True, timeout=120,
            )  # fmt: skip
            if not old and run.returncode:
                sys.exit(f"the unbroken file fails its own tests:\n{run.stderr[-1500:]}")
            if old:
                print(f"{'caught  ' if run.returncode else 'SURVIVED'}  {what}", flush=True)
                bad += not run.returncode
    print(f"{len(BROKEN) - bad} of {len(BROKEN)} caught")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(mutate()) if "--mutate" in sys.argv else unittest.main()
