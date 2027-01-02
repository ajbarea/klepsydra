#!/usr/bin/env python3
"""The two log lints refuse what they are for: python3 -I scripts/test_log_lints.py

check_log_events.py is given planted calls in a repo of its own, and then this one with a name taken
out. logcheck.sh runs against techne at its pin (one shallow fetch) in a repo holding one finding.
"""

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "fleet/tests"))
import isolate  # noqa: E402

isolate.here()  # no GIT_DIR of a rebase or an alias: its repos are its own
spec = importlib.util.spec_from_file_location("check_log_events", HERE / "check_log_events.py")
lint = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lint)


def lines(found):
    return [n for n, _ in found]


class Shell(unittest.TestCase):
    def test_named_calls_pass(self):
        for text in (
            'flog INFO "a message" event=fleet.send.sent pane="$p"',
            'flog "${lvl:-INFO}" "it said \\"$x\\"; then # that" event=fleet.send.sent',
            'x || flog WARN "$(printf "%s" "a b") (c)" a="$(cat <<<"$x" | tr a b)" \\\n  event=fleet.a.b_c 2>/dev/null',
            "(flog INFO 'one ; two' event=fleet.a.b)",
            '"flog" INFO "m" event=fleet.a.b; flog\\\n  INFO "m" event=fleet.a.b',
            'echo "a flog, INFO"; say "$x" INFO; [[ $lvl == "$a" ]] # $l INFO "m"',
            'flog() { :; }\nilog() { flog "$@"; }',
            'flog_change() {\n  flog "$@"\n}\nflog_change "$(key "$p")" "$got" WARN "m" event=fleet.a.b',
            'flog_change "$k" \\\n  "$why" WARN "m" event=fleet.a.b',
            'x=("$a" INFO WARN)',
            'echo X=y $l INFO x',
            'echo X=$(date) $l INFO x; echo 2>&1 $l INFO x',
            'x=(\n  "$a" INFO WARN \n)',
            'flog_change $(key $p) "$why" WARN "m" event=fleet.a.b',
            'echo "$(date) $lvl INFO x"; echo (a) $lvl INFO x',
            'flog_change_end "$k" 2>/dev/null; flog_change_end "$k" 2> /dev/null; flog_change_end "$k" >>"$f" 2>&1',
            'flog INFO "m" 2>&1 event=fleet.a.b',
            'echo "a; $lvl INFO x"; echo "it is ($lvl INFO x)"',
            'echo "$(a "b") c; $lvl INFO x"',
            'flog_change_end "$k"; flog_change_end k INFO "m" event=fleet.a.b',
            "# flog INFO x\necho 1 # then flog says so\nflog_max=3; my-flog x; run_flog a",
        ):
            self.assertEqual(list(lint.shell(text)), [], text)

    def test_unnamed_and_misnamed_calls_are_found(self):
        for text in (
            'flog INFO "a message"',
            'flog INFO "a message" pane="$p"; echo event=fleet.a.b',
            'flog INFO "a message, event=fleet.a.b"',
            'flog INFO "a message" event="$name"',
            'flog INFO "a message" event=fleet.$name.done',
            'flog INFO "a message" event=fleet.send',
            'flog INFO "a message" event=fleet.send.Not-Sent',
            'flog INFO "a message" event=fleet.a.b event=fleet.a.c',
            'flog INFO "a message" # event=fleet.a.b',
            'flog "a message" event=fleet.a.b',
            'if x; then ilog WARN "m"; fi',
            '"flog" INFO "m"',
            "'flog' INFO m",
            'flog\\\n  INFO "m"',
            'l=flog\n$l INFO "m"',
            'if $l INFO "m"; then x; fi',
            'if ! $l INFO "m"; then x; fi',
            'X=y $l INFO "m"',
            'X="a b" $l INFO "m"',
            'X=$(date) $l INFO "m"',
            'X=$(date -d "$(a b)" +%s)z Y=1 $l INFO "m"',
            '2>&1 $l INFO "m"',
            '&>f {fd}>>g >&2 $l INFO "m"',
            '>f $l INFO "m"',
            '2>"$f" X=1 $l INFO "m"',
            'time $l INFO "m"',
            'case x in (a) $l INFO "m" ;; esac',
            'x="$(\n  $l INFO "m"\n)"',
            'x="it is $(cat; $l INFO m)"',
            'flog INFO "m" >event=fleet.a.b',
            'flog_change_end k INFO "m" 2>/dev/null',
            'x; A=1 B="$c" $l INFO "m"',
            'x && \\\n  $l INFO "m"',
            'if x; then \\\n  $l INFO "m"; fi',
            'x=(a b)\n$l INFO "m"',
            'x=$(\n  $l INFO "m"\n)',
            'case $x in\n  a | b) $l INFO "m" ;;\nesac',
            'case $x in a) $l INFO "m" ;; esac',
            'x && "${l}" WARN "m" event=fleet.a.b',
            'send() { flog "$@"; }',
            'flog() {\n  :\n}\nsend() {\n  flog "$@"\n}',
            'flog() {\n  :\n}\nflog "$@"',
            'ilog() { :; }\nflog "$@"',
            'flog() {\n  :\n}\nif x; then\n  send() {\n    flog "$@"\n  }\nfi',
            'flog() {\n  :\n}\nfunction send {\n  flog "$@"\n}',
            'flog_change k why WARN "m" pane=1',
            'flog_change_end k INFO "m"',
            'case $x in a) flog ERROR "m" rc=1 ;; esac',
        ):
            self.assertEqual(len(list(lint.shell(text))), 1, text)

    def test_the_line_is_the_calls(self):
        self.assertEqual(lines(lint.shell('a\nflog INFO "x\ny" event=fleet.a.b\nflog INFO "z"\n')), [4])


class Python(unittest.TestCase):
    WRAPPER = "def event(level, name, message, /, **fields):\n    applog.event(log, level, name, message, **fields)\n"

    def test_named_calls_pass(self):
        for text in (
            'applog.event(log, logging.INFO, "a.b", "m", x=1)',
            'applog.event(log, 20, "a.b" if ok else "a.c", "m")',
            'with applog.unit(log, "a.b", "m"):\n    pass',
            self.WRAPPER + 'event(20, "a.b", "m")',
            self.WRAPPER + 'def second(name):\n    event(20, name, "m")\nsecond("a.b")\nsecond(name="a.b")',
            'def flog(level, message, **kv):\n    pass\nflog("INFO", "m", event="a.b")',
            'import applog as a\na.event(log, 20, "a.b", "m")\nfrom applog import event as e\ne(log, 20, "a.b", "m")',
            'threading.Event().set(); self.log("x"); page.event("x"); math.log(2)',
        ):
            self.assertEqual(list(lint.python(text)), [], text)

    def test_unnamed_and_misnamed_calls_are_found(self):
        for text in (
            'log.info("m")',
            'logging.getLogger("x").warning("m %s", 1)',
            "logging.exception('m')",
            'self.log.info("m")',
            'self._log.warning("m")',
            'w = logging.getLogger("x")\nw.error("m")',
            'self.out = logging.getLogger("x")\nself.out.error("m")',
            'from logging import getLogger as g\nw = g("x")\nw.error("m")',
            'from logging import getLogger\ngetLogger("x").error("m")',
            'w: logging.Logger = logging.getLogger("x")\nw.error("m")',
            'import logging as l\nl.info("m")',
            'from logging import warning as w\nw("m")',
            'import applog as a\na.event(log, 20, "a message", "m")',
            'from applog import event\nevent(log, 20, "a message", "m")',
            'from applog import unit as u\nu(log, "a message")',
            'applog.event(log, 20, "a message", "m")',
            'applog.event(log, 20, f"a.{x}", "m")',
            "applog.event(log, 20, *rest)",
            'applog.unit(log, name, "m")',
            self.WRAPPER + 'event(20, x, "m")',
            self.WRAPPER + 'def second(name):\n    event(20, name, "m")\nsecond("not one")',
            'def flog(level, message, **kv):\n    pass\nflog("INFO", "m")',
        ):
            self.assertEqual(len(list(lint.python(text))), 1, text)


class Repos(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="log-lints."))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo = self.tmp / "repo"
        (self.repo / "scripts").mkdir(parents=True)
        self.sh("git", "init", "-q", str(self.repo))

    def sh(self, *a):
        return subprocess.run(a, cwd=self.repo, capture_output=True, text=True)

    def plant(self, name, text):
        p = self.repo / name
        p.parent.mkdir(exist_ok=True)
        p.write_text(text)
        self.sh("git", "add", "-A")

    def names(self, *a):
        r = self.sh("python3", "-I", str(HERE / "check_log_events.py"), *a, str(self.repo))
        self.assertEqual(r.stderr, "")
        return r.returncode, r.stdout.splitlines()

    def test_one_planted_call_fails_the_lint_where_it_stands(self):
        good = 'flog INFO "m" event=fleet.a.b\n'
        self.plant("fleet/a.sh", good)
        self.plant("fleet/tool", "#!/usr/bin/env bash\n" + good)
        self.plant("fleet/test_a.sh", 'flog INFO "m"\n')
        self.plant("notes.md", 'flog INFO "m"\n')
        self.assertEqual(self.names()[0], 0)
        self.plant("fleet/tool", "#!/usr/bin/env bash\n" + good + 'flog INFO "m"\n')
        rc, out = self.names()
        self.assertEqual((rc, len(out)), (1, 2))
        self.assertTrue(out[0].startswith("fleet/tool:3: flog has no event"), out)
        self.assertIn("::error file=fleet/tool,line=3,", self.names("--format", "github")[1][0])

    def test_another_repos_git_variables_change_nothing(self):
        """As under `git rebase --exec` in a linked worktree: both the lint and this suite keep to their own repo."""
        other, linked = self.tmp / "other", self.tmp / "linked"
        git = ("git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(other))
        subprocess.run(["git", "init", "-q", str(other)], check=True)
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
        subprocess.run([*git, "worktree", "add", "-q", "-b", "l", str(linked)], check=True)
        gd = subprocess.run(["git", "-C", str(linked), "rev-parse", "--absolute-git-dir"], capture_output=True, text=True, check=True).stdout.strip()
        config, env = (other / ".git/config").read_text(), os.environ | {"GIT_DIR": gd}
        self.plant("fleet/a.sh", 'flog INFO "m"\n')
        lint_ = subprocess.run([sys.executable, "-I", str(HERE / "check_log_events.py"), str(self.repo)], env=env, capture_output=True, text=True)
        self.assertEqual((lint_.returncode, lint_.stdout.splitlines()[-1]), (1, "1 log calls to name"), lint_.stderr)
        one = "Repos.test_one_planted_call_fails_the_lint_where_it_stands"
        r = subprocess.run([sys.executable, "-I", str(Path(__file__).resolve()), one], cwd=linked, env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((other / ".git/config").read_text(), config)
        self.assertFalse((Path(gd) / "index").read_bytes().count(b"fleet/"))

    def test_this_repo_reads_calls_and_passes(self):
        """Every call here is named, and the lint does see them: one name taken out is found."""
        self.assertEqual(self.sh("python3", "-I", str(HERE / "check_log_events.py")).returncode, 0)
        for name, taken in (("fleet/send.sh", " event=fleet.send.not_sent"), ("fleet/ci_gate.py", '"fleet.ci_gate.passed", ')):
            text = (HERE.parent / name).read_text(encoding="utf-8")
            self.assertIn(taken, text)
            f = lint.python if name.endswith(".py") else lint.shell
            self.assertEqual(list(f(text)), [])
            self.assertEqual(len(list(f(text.replace(taken, "", 1)))), 1, name)

    def test_logcheck_fails_on_a_planted_finding(self):
        for f in ("logcheck.sh", "techne-at.sh"):
            shutil.copy(HERE / f, self.repo / "scripts")
        self.plant("run.sh", '#!/usr/bin/env bash\necho "error: no such file: $1"\nexit 1\n')
        r = self.sh("bash", "scripts/logcheck.sh")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("run.sh:2: stderr-for-errors", r.stdout)
        self.plant("run.sh", '#!/usr/bin/env bash\necho "error: no such file: $1" >&2\nexit 1\n')
        self.assertNotIn("stderr-for-errors", self.sh("bash", "scripts/logcheck.sh").stdout)


if __name__ == "__main__":
    unittest.main()
