#!/usr/bin/env python3
"""Tests for ci_step.py, which fails a CI step in which a check skipped itself and keeps a failed suite's logs.
Run: python3 -I fleet/tests/test_ci_step.py [--mutate]"""

import base64
import importlib.util
import json
import os
import re
import shutil
import signal
import string
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import box  # noqa: E402

box.enter()  # what a case leaves is ended with its folder
CODE = Path(os.environ.get("CI_STEP_CODE", HERE))  # a broken copy, under --mutate
WORKFLOW = HERE.parent.parent / ".github/workflows/ci.yml"
WORKERS = 4 if os.environ.get("GITHUB_ACTIONS") or os.environ.get("FLEET_HEAVY_HELD") else 2  # two on a person's machine, outside the heavy pool
TOKEN = "ghp_" + "a1B2" * 9  # the shape of a GitHub token, and none
# The made-up value every text here hides, and what a key's lines are made of. No line of this file holds a name with a
# value after it, nor a key: a scanner of secrets cannot tell that they are none. A text says VALUE, and `made_up` fills it in.
MADE = "".join(("s3c", "r3t") * 2)
CORE = base64.b64encode(MADE.encode()).decode()


def made_up(text):
    return text.replace("VALUE", MADE)


def key_of(kind, *body, dashes=("-----", "-----")):
    return "\n".join((f"BEGIN {kind}".join(dashes), *body, f"END {kind}".join(dashes)))


def run_all(cmd, seconds=20, **how):
    """subprocess.run in a process group of its own, which ends with it: a step that hangs may not hold the tests."""
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, process_group=0, **how) as one:
        try:
            out, err = one.communicate(timeout=seconds)
        finally:
            try:
                os.killpg(one.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    return subprocess.CompletedProcess(cmd, one.returncode, out, err)


class Broken(unittest.TestCase):
    def test_each_broken_version_still_breaks_something(self):
        for what, old, new, *name in BROKEN:
            with self.subTest(what):
                self.assertEqual((HERE / (name or ["ci_step.py"])[0]).read_text().count(old), 1)
                self.assertNotEqual(old, new)


class Step(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(os.path.realpath(tmp.name))
        self.tests = self.top / "fleet/tests"  # a copy, with a list of its own
        self.tests.mkdir(parents=True)
        for name in ("ci_step.py", "box.py", "box.sh", "isolate.py", "isolate.sh", "engine_guards_ok.py"):
            shutil.copy(CODE / name if (CODE / name).exists() else HERE / name, self.tests)
        for name in ("trace.py", "orch_file.py"):  # the second is the first's import
            shutil.copy(HERE.parent / name, self.top / "fleet")
        self.listed("")
        self.temp = self.top / "runner"
        self.temp.mkdir()
        self.logs = self.temp / "suite-logs"

    def listed(self, text):
        (self.tests / "ci-skips.txt").write_text(text, encoding="utf-8")

    def step(self, script, **env):
        file = self.top / "step.sh"
        file.write_text(script)
        clean = {k: v for k, v in os.environ.items() if k not in ("TEST_LOGS", "RUNNER_TEMP", "GITHUB_ACTIONS")}
        cmd = [sys.executable, "-I", str(self.tests / "ci_step.py"), "bash", "-e", str(file)]
        return run_all(cmd, env=clean | {"RUNNER_TEMP": str(self.temp)} | env, cwd=self.top)

    def suite(self, body, tail="exit 1"):
        """A shell suite that isolates itself, writes BODY and cleans up as the real ones do."""
        file = self.top / "test_demo.sh"
        file.write_text(f"""work=$(mktemp -d)
. {self.tests}/isolate.sh && isolate "$work" || exit 2
trap 'keep_logs; rm -rf -- "${{work:?}}"' EXIT
{body}
{tail}
""")
        return f"bash {file}\n"

    def kept(self):
        return {str(p.relative_to(self.logs)): p.read_text() for p in self.logs.rglob("*") if p.is_file()} if self.logs.exists() else {}


class Skips(Step):
    # Each form a suite of this repository prints, as it prints it.
    FORMS = (
        "  skip #1223: this checkout does not hold the guard's history",
        "  skip the scope's reaper: no systemd user manager",
        "skip: no user namespace for a read-only or full tmpfs",
        "SKIP #726 review 7: no setfacl here, so the ACL case runs in CI only",
        "SKIP: no strace (strace)",
        "live runs: skipped",
        "  a slow end: skipped (no kernel log to read)",
        "OK (skipped=2)",
        "FAILED (failures=1, skipped=2)",
        "\u2139 skipped 3",
        "# skipped 3",
        "test result: ok. 5 passed; 0 failed; 2 ignored; 0 measured; 0 filtered out; finished in 0.10s",
        "\x1b[33m  skip in colour\x1b[0m",
        "skipped the ACL case: no setfacl",
        "skipping: no tmux",
    )
    # What only looks like one.
    NONE = (
        "  ok   an empty ticket of a live waiter: skipped and kept",
        "  FAIL a red run: skipped or not",
        "  ok   skip is a word here",
        "caught    a skipped check really ran",
        "OK",
        "\u2139 skipped 0",
        "test result: ok. 5 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out",
        "2026-12-31 06:00:00 INFO  fleet::ci: red run already routed; escalation skipped event=ci.escalation_skipped",
        "caught    a card: skipped",
        "\u2714 a card: skipped by the sweep",
    )

    def test_each_form_fails_a_step_that_passed(self):
        with ThreadPoolExecutor(WORKERS) as pool:
            for form, one in zip(self.FORMS, [pool.submit(self.copy().step, f"cat <<'X'\n{f}\nX\n") for f in self.FORMS], strict=True):
                with self.subTest(form):
                    self.assertEqual(one.result().returncode, 1)
                    self.assertIn("::error title=A check skipped itself::", one.result().stdout)

    def copy(self):
        """Another case's folder, for a step that runs beside this one."""
        other = Step()
        other.setUp()
        self.addCleanup(other.doCleanups)
        return other

    def test_what_only_looks_like_one_passes(self):
        done = self.step("cat <<'X'\n" + "\n".join(self.NONE) + "\nX\n")
        self.assertEqual((done.returncode, done.stdout), (0, "\n".join(self.NONE) + "\n"))

    def test_the_list_allows_one_by_its_whole_text(self):
        self.listed("# why\n\nskip the scope's reaper: .*\tit needs a session bus\n")
        self.assertEqual(self.step("echo \"  skip the scope's reaper: none\"").returncode, 0)
        self.assertEqual(self.step("echo \"  skip more than the scope's reaper: none\"").returncode, 1)
        self.assertEqual(self.step("echo \"skip: here skip the scope's reaper: none\"").returncode, 1)
        self.assertEqual(self.step("echo \"  skip the scope's reaper: none\"; echo skip: another").returncode, 1)

    def test_a_line_with_no_reason_is_refused(self):
        for text in ("skip: .*\n", "skip: .*\t\n", "skip: .*\tbecause\n", "\tno text to match here\n"):
            with self.subTest(text):
                self.listed(text)
                self.assertNotEqual(self.step("echo hello").returncode, 0)

    def test_a_skip_on_a_last_line_with_no_end_and_on_stderr(self):
        self.assertEqual(self.step("printf 'skip: no end'").returncode, 1)
        self.assertEqual(self.step("echo 'skip: said on stderr' >&2").returncode, 1)

    def test_a_skip_that_comes_in_two_writes(self):
        self.assertEqual(self.step("printf '  sk'; sleep 0.3; echo 'ip: in two'").returncode, 1)


class Passes(Step):
    def test_the_status_is_the_command_s(self):
        for script, code in (("exit 0", 0), ("exit 7", 7), ("echo skip: x; exit 7", 7), ("kill -TERM $$", 143)):
            with self.subTest(script):
                self.assertEqual(self.step(script).returncode, code)

    def test_output_passes_unchanged(self):
        file = self.top / "bytes"
        file.write_bytes(bytes(range(256)) * 2000 + b"no end")
        run = subprocess.run([sys.executable, "-I", str(self.tests / "ci_step.py"), "cat", str(file)], capture_output=True, timeout=60)
        self.assertEqual(run.stdout, file.read_bytes())

    def test_a_process_left_with_the_output_does_not_hold_the_step(self):
        began = time.monotonic()
        done = self.step("sleep 20 & echo done")
        self.assertEqual(done.returncode, 1)
        self.assertRegex(done.stdout, r"::error title=A step left a process::\d+ sleep 20 still held")
        self.assertLess(time.monotonic() - began, 10)

    def test_nor_does_one_that_keeps_writing(self):
        began = time.monotonic()
        done = self.step("while :; do echo tick; sleep 0.1; done & echo done")
        self.assertEqual((done.returncode, "done\n" in done.stdout), (1, True))
        self.assertLess(time.monotonic() - began, 10)

    def test_one_that_is_gone_soon_passes_and_is_read_to_its_end(self):
        self.assertEqual(self.step("(sleep 1; echo late) & echo done").stdout, "done\nlate\n")
        self.assertEqual(self.step("(sleep 1; echo skip: said late) & echo done").returncode, 1)
        self.assertEqual(self.step("(sleep 1; echo late) & exit 0").returncode, 0)

    def test_a_slow_reader_is_not_a_process_left(self):
        file = self.top / "s.sh"
        # Full before the step ends, and written to once more after it.
        file.write_text("x() { head -c $1 /dev/zero | tr '\\0' x; }\nx 60000; (sleep 0.5; x 140000) &\n")
        run = subprocess.Popen([sys.executable, "-I", str(self.tests / "ci_step.py"), "bash", str(file)], stdout=subprocess.PIPE, process_group=0)
        time.sleep(2.6)  # its pipe is full meanwhile
        self.assertEqual((len(run.communicate(timeout=20)[0]), run.returncode), (200_000, 0))

    def test_a_long_line_with_no_end_takes_no_time(self):
        began = time.monotonic()
        self.assertEqual(self.step("printf '\\nskip: '; head -c 30000000 /dev/zero | tr '\\0' x").returncode, 1)
        self.assertLess(time.monotonic() - began, 10)

    def test_the_command_starts_with_the_signals_the_box_set(self):
        script = "grep SigIgn /proc/self/status"
        file = self.top / "s.sh"
        file.write_text(script)
        want = subprocess.run(["bash", "-e", str(file)], capture_output=True, text=True, preexec_fn=self.as_the_box, restore_signals=False)
        got = subprocess.run([sys.executable, "-I", str(self.tests / "ci_step.py"), "bash", "-e", str(file)], capture_output=True, text=True, preexec_fn=self.as_the_box, restore_signals=False)
        self.assertEqual(got.stdout, want.stdout)

    @staticmethod
    def as_the_box():
        signal.signal(signal.SIGPIPE, signal.SIG_IGN)
        signal.signal(signal.SIGXFSZ, signal.SIG_DFL)

    def test_a_stopped_step_still_says_what_its_suite_said(self):
        file = self.top / "s.sh"
        file.write_text("trap 'echo cleaned; exit 143' TERM\necho ready\nwhile :; do sleep 0.1; done\n")
        run = subprocess.Popen([sys.executable, "-I", str(self.tests / "ci_step.py"), "bash", str(file)], stdout=subprocess.PIPE, text=True, process_group=0)
        self.assertEqual(run.stdout.readline(), "ready\n")
        os.killpg(run.pid, signal.SIGTERM)
        try:
            out, _ = run.communicate(timeout=10)
        finally:
            if run.poll() is None:
                os.killpg(run.pid, signal.SIGKILL)
                run.communicate()
        self.assertEqual((out.splitlines()[-1], run.returncode), ("cleaned", 143))


class Logs(Step):
    def test_a_failed_suite_leaves_its_logs(self):
        done = self.step(self.suite('mkdir "$work/state" "$work/old"; rm -r "$work/old"; echo one >"$work/state/fleet.log"; echo two >"$work/run.jsonl"'))
        self.assertEqual(done.returncode, 1)
        self.assertEqual(sorted((Path(k).name, v) for k, v in self.kept().items()), [("fleet.log", "one\n"), ("run.jsonl", "two\n")])
        self.assertFalse((self.temp / "suite-logs-as-written").exists())

    def test_one_that_passed_leaves_none(self):
        self.assertEqual(self.step(self.suite('echo one >"$work/a.log"', "exit 0")).returncode, 0)
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_a_skip_leaves_them_too(self):
        self.assertEqual(self.step(self.suite('echo one >"$work/a.log"; echo "skip: x"', "exit 0")).returncode, 1)
        self.assertEqual(list(self.kept().values()), ["one\n"])

    def python(self, body):
        file = self.top / "test_demo.py"
        file.write_text(f"""import os, sys, tempfile, unittest
sys.path.insert(0, {str(self.tests)!r})
import isolate
isolate.here()
print(*[k for k in os.environ if k == "TEST_LOGS"])
class Demo(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        os.mkdir(t.name + "/.local")
        open(t.name + "/.local/fleet.log", "w").write(self.id())
{body}
unittest.main()
""")
        (self.top / "tmp").mkdir()
        return self.step(f"python3 -I {file}", TMPDIR=str(self.top / "tmp"))

    def test_a_failed_case_of_a_python_suite_does_too_and_only_it(self):
        done = self.python("""    def test_a(self): pass
    def test_b(self): self.fail()
    def test_c(self):
        with self.subTest(1): self.fail()
""")
        self.assertEqual((done.returncode, "TEST_LOGS" in done.stdout), (1, False))
        self.assertEqual(sorted(self.kept().values()), ["__main__.Demo.test_b", "__main__.Demo.test_c"])

    def test_what_a_suite_in_the_box_starts_does_not_see_the_folder(self):
        file = self.top / "own.py"
        file.write_text(f"import os, sys\nsys.path.insert(0, {str(self.tests)!r})\nimport box\nprint('TEST_LOGS' in os.environ)\nbox.enter()\nprint('TEST_LOGS' in os.environ)\n")
        self.assertEqual(self.step(f"python3 -I {file}").stdout, "True\nFalse\n")

    def test_a_name_it_cannot_write_loses_that_log_alone(self):
        done = self.step(self.suite('mkdir "$work/z_.log"; echo 1 >"$work/z:.log"; echo 2 >"$work/z_.log/x.log"; echo 3 >"$work/zz.log"', "exit 7"))
        self.assertEqual((done.returncode, sorted(self.kept().values())), (7, ["1\n", "3\n"]))
        self.assertIn("a log is not kept", done.stdout)

    def test_a_python_suite_that_is_stopped_keeps_them(self):
        self.python("    def test_a(self): raise KeyboardInterrupt")
        self.assertEqual(list(self.kept().values()), ["__main__.Demo.test_a"])

    def test_the_failed_cases_kept_have_a_limit(self):
        self.python("\n".join(f"    def test_{i}(self): self.fail()" for i in range(30)))
        self.assertEqual(len(self.kept()), 20)

    def test_a_secret_is_hidden_in_what_is_kept(self):
        self.step(self.suite(made_up("""echo 'got {"api_key": {"now": "VALUE"}}' >"$work/a.log" """)))
        self.assertEqual(list(self.kept().values()), ['got {"api_key": "<redacted>"}\n'])

    def loaded(self):
        spec = importlib.util.spec_from_file_location("ci_step_here", self.tests / "ci_step.py")
        step = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(step)
        return step, step.tracer()

    def test_shapes_a_secret_comes_in(self):
        step, trace = self.loaded()
        nested = json.dumps({"api_key": {"now": "VALUE"}})
        key = key_of("OPENSSH PRIVATE KEY", CORE, CORE[:-1] + "1")
        for name, text in {
            "a key": f"before\n{key}\nafter",
            "a key with no end": "before\n" + key.partition("\n-----END")[0] + "\nczA9\nafter",
            "a key with other lines in it": "before\n" + key.replace("\n", "\ntick 1\ntick 2\n") + "\nafter",
            "a key with no start": key.partition("-----\n")[2] + "\nafter",
            "a record after words": f"2026-12-31 INFO  got {nested} and [1.50, {nested}] after",
            "a record after a mark": f"\ufeff{nested}",
            "a record and a comma": f"{nested},",
            "a record with a rare line end in it": json.dumps({"a": "x\u2028y\x85z", "api_key": {"now": "VALUE"}}, ensure_ascii=False),
            "a colour in it": f"{TOKEN[:12]}\x1b[0m{TOKEN[12:]}",
            "a record in a record's text": json.dumps({"event": "fleet.x", "body": json.dumps({"m": json.dumps({"api_key": {"now": "VALUE"}})})}),
            "a record cut short": 'before\n{"api_key": {"now": "VALUE"}, "m": "cut\nafter',
            "a list cut short": 'before\n{"api_key": ["a", "VALUE"], "m": "cut\nafter',
            "Python's own form": "before\n{'api_key': {'now': 'VALUE'}}\nafter",
            "a key in a record's text": json.dumps({"m": key}),
            "the head of a key in a record": "before\n" + json.dumps({"m": key[:60]}) + "\nafter",
            "the end of a key in a record": "before\n" + json.dumps({"m": key[-60:]}) + "\nafter",
            "a key in Python's own form, cut": "before\n" + repr({"m": key})[:70] + "\nafter",
            "a key with a mark on each line": "before\n" + "\n".join(f"12:01 | {line}" for line in [*key.split("\n")[:-1], "czA9", key.split("\n")[-1]]) + "\nafter",
            "the same, cut": "before\n" + "\n".join(f"> {line}" for line in key.split("\n")[:-1]) + "\nafter",
            "a key with a header": "before\n" + key.replace("-----\n", "-----\nProc-Type: 4,ENCRYPTED\n\n", 1).partition("\n-----END")[0] + "\nafter",
            "an object": "before\nCfg(api_key=Secret(id=1, now='VALUE'))\nafter",
            "an arrow": "before\n{'api_key' => ['a', 'VALUE']}\nafter",
            "a record over lines, cut short": "before\n" + json.dumps({"api_key": {"was": "zz", "now": "VALUE"}}, indent=2)[:-3] + "\nafter",
            "a name with its value below": "before\napi_key:\n  was: zz\n\n  now: VALUE\nafter",
            "a name with its value on the next line": "before\nPaste the token:\nVALUE\nafter",
            "the same, over an empty line": 'before\n"token":\r\n\r\n"VALUE"\nafter',
            "a name with a list below": "before\napi_keys:\n- zz\n- VALUE\nafter",
            "two keys joined, one cut": "before\n" + key + key.partition("\n-----END")[0] + "\nafter",
            "the end of one joined to the start of another": "before\n" + key.partition("-----\n")[2] + key.partition("\n-----END")[0] + "\nafter",
            "two joined, with other lines in the first": "before\n" + key.replace("\n", "\ntick 1\ntick 2\n") + key.partition("\n-----END")[0] + "\nafter",
            "a list below an empty line": "before\napi_keys:\n\n- zz\n- VALUE\nafter",
            "a list less deep than a name": "before\n  secrets:\n  - zz\n- password: |\n  VALUE\nafter",
            "a key cut off in a line of letters": "before\n" + key.partition("\n-----END")[0] + "\nczAaaaabbbb=\nafter",
            "a name after a key cut off": "before\n" + key.partition("\n-----END")[0] + "\npassword=\nVALUE\nafter",
            "a text with its value below": "before\n" + json.dumps({"m": "api_key: |\n  VALUE\n"}) + "\nafter",
            "another kind of key": "before\n" + key_of("SSH2 ENCRYPTED PRIVATE KEY", CORE, dashes=("---- ", " ----")) + "\nafter",
        }.items():
            with self.subTest(name):
                said = step.clean(made_up(text), trace)
                for secret in (MADE, CORE[:-1], "czA9", "czAaaa", TOKEN[12:]):
                    self.assertNotIn(secret, said)
                self.assertIn("redacted", said)
                self.assertEqual("before" in said, "before" in text)
                self.assertEqual("after" in said, "after" in text)

    def test_what_holds_no_secret_stays_as_written(self):
        text = 'x [1.50, 2] {"a":  1e3} [ {\n{"b": "\\u00e9"}\n'
        source = self.top / "lines"
        source.write_text(text)
        self.step(self.suite(f'cp {source} "$work/a.log"'))
        self.assertEqual(list(self.kept().values()), [text])

    def test_a_key_only_spoken_of_hides_no_more(self):
        source = self.top / "lines"
        begin, end = (f"-----{word} PRIVATE KEY-----" for word in ("BEGIN", "END"))
        source.write_text(f"no {begin} line in it\nthe failure\nnor {end}\nafter it\nAssertionError: 3 != 4\n")
        self.step(self.suite(f'cp {source} "$work/a.log"; echo "{begin}" >"$work/b.log"; echo "the failure" >>"$work/b.log"'))
        said = self.kept()[next(k for k in self.kept() if k.endswith("a.log"))]
        for line in ("the failure", "after it", "AssertionError: 3 != 4"):
            self.assertIn(line, said)
        self.assertIn("the failure", self.kept()[next(k for k in self.kept() if k.endswith("b.log"))])

    def test_a_text_that_would_take_long_does_not(self):
        source = self.top / "big"
        for text in ("[" * 260_000, '{"a":' * 50_000, ("[" * 900 + "x\n") * 290, "-----END " + "PRIVATE KEY" * 20_000):
            source.write_text(text)
            began = time.monotonic()
            self.step(self.suite(f'cp {source} "$work/a.log"'))
            self.assertLess(time.monotonic() - began, 8, text[:9])

    def test_what_is_read_as_a_record_has_a_limit(self):
        step, trace = self.loaded()
        work, decode = 0, step.DECODER.raw_decode

        class Counts:
            def raw_decode(self, text, at):
                nonlocal work
                try:
                    found, end = decode(text, at)
                except json.JSONDecodeError as e:
                    work += e.pos - at
                    raise
                except RecursionError:  # how deep that is depends on Python's version
                    work += 1000
                    raise
                work += end - at
                return found, end

        step.DECODER = Counts()
        record = json.dumps([{"a": [{"b": [1, 2]}] * 9}] * 900)
        for what, text, most in (
            ("open brackets", ("[" * 900 + "x\n") * 290, 2 * step.VAIN),
            ("a very deep record", "[" * 20_000 + "]" * 20_000, 2 * step.VAIN),
            ("a record is read once", record, len(record)),
        ):
            with self.subTest(what):
                work = 0
                step.clean(text, trace)
                self.assertLessEqual(work, most)

    def test_a_log_cut_inside_a_block_starts_after_it(self):
        source = self.top / "big"
        source.write_text("x" * 99 + "\napi_key:\n" + made_up("  now: VALUE\n") * 9_000 + "after\n" * 20_000)
        self.step(self.suite(f'cp {source} "$work/a.log"'))
        (said,) = self.kept().values()
        self.assertEqual(set(said.splitlines()), {"after"})

    def test_a_deep_record_loses_no_log(self):
        source = self.top / "deep"
        source.write_text("[" + "9" * 5000 + "]\n" + "[" * 1200 + "]" * 1200 + "\nthe failure\n")  # and a number too long to read
        self.step(self.suite(f'cp {source} "$work/a.log"'))
        self.assertIn("the failure", "".join(self.kept().values()))

    def test_half_an_emoji_loses_no_log(self):
        (self.top / "a").write_text(made_up('{"token": "VALUE", "message": "cut \\ud83d"}\n'))
        self.step(self.suite(f'cp {self.top}/a "$work/a.log"; echo one >"$work/b.log"'))
        self.assertEqual(sorted(len(v) > 3 for v in self.kept().values()), [True, True])

    def test_what_cannot_be_read_line_by_line_is_left_out(self):
        big = self.top / "big"
        big.write_text("x" * 99 + "\n" + "[\n" * 200_000)
        wide = self.top / "wide"
        wide.write_text(f"token {TOKEN}\n", encoding="utf-16")
        one = self.top / "one"
        one.write_text("x" * 300_000)
        self.step(self.suite(f'cp {big} "$work/a.json"; cp {big} "$work/a.txt"; cp {wide} "$work/w.log"; cp {one} "$work/o.log"; echo one >"$work/b.log"'))
        self.assertEqual(list(self.kept().values()), ["one\n"])

    def test_names_that_become_one_are_both_kept_and_the_status_stands(self):
        done = self.step(self.suite('mkdir "$work/q?.log" "$work/a:b" "$work/a_b"; echo 1 >"$work/q?.log/x.log"; echo 2 >"$work/q_.log"; echo 3 >"$work/a:b/x.log"; echo 4 >"$work/a_b/x.log"', "exit 7"))
        self.assertEqual(done.returncode, 7)
        self.assertEqual({"3\n", "4\n"} - set(self.kept().values()), set())
        self.assertGreaterEqual(len(self.kept()), 3)

    def test_secrets_are_hidden(self):
        alphabet = string.ascii_lowercase + string.digits
        lines = [f"plain {TOKEN} text", json.dumps({"password": MADE[::-1], "deep": {"api_key": {"now": MADE}}, "message": f"x {TOKEN}"}),
                 f"Authorization: Bearer {alphabet}"]
        source = self.top / "lines"
        source.write_text("\n".join(lines) + "\n")
        self.step(self.suite(f'cp {source} "$work/a.log"; cp {source} "$work/{TOKEN}.log"'))
        self.assertEqual(len(self.kept()), 2)
        said = json.dumps(self.kept())
        for secret in (TOKEN, MADE[::-1], MADE, alphabet):
            self.assertNotIn(secret, said)
        self.assertIn("plain", said)

    def test_a_secret_in_a_file_that_is_one_record_over_many_lines(self):
        source = self.top / "one.json"
        source.write_text(json.dumps({"api_key": {"now": MADE}, "plain": 1}, indent=2))
        self.step(self.suite(f'cp {source} "$work/a.json"'))
        self.assertEqual([json.loads(v) for v in self.kept().values()], [{"api_key": "<redacted>", "plain": 1}])

    def test_only_logs_and_no_link(self):
        outside = self.top / "outside.log"
        outside.write_text("not the suite's")
        self.step(self.suite(f'ln -s {outside} "$work/link.log"; mkfifo "$work/pipe.log"; echo x >"$work/tool"; : >"$work/empty.log"; ln -s {self.top} "$work/dir"; echo one >"$work/a.log"'))
        self.assertEqual(list(self.kept().values()), ["one\n"])

    def test_a_long_log_keeps_its_end_from_a_whole_line_on(self):
        self.step(self.suite('for i in {1..60000}; do echo "line $i"; done >"$work/a.log"'))
        (text,) = self.kept().values()
        self.assertLess(len(text), 300_000)
        self.assertTrue(text.endswith("line 60000\n"))
        self.assertRegex(text.splitlines()[0], r"\Aline \d{5}\Z")

    def test_a_name_an_artifact_takes(self):
        self.step(self.suite('echo one >"$work/a:b?.log"'))
        self.assertEqual([Path(k).name for k in self.kept()], ["a_b_.log"])

    def test_the_suite_and_what_it_starts_do_not_see_the_folder(self):
        self.step(self.suite('env >"$work/a.log"'))
        (text,) = self.kept().values()
        self.assertNotIn("TEST_LOGS", text)

    def test_a_suite_s_programs_are_its_own(self):
        """One looks `rm` up by its name, and another puts a python3 of its own in PATH (#1282 review 1)."""
        done = self.step(self.suite('command -v rm; mkdir "$work/bin"; printf "#!/bin/sh\\nexit 9\\n" >"$work/bin/python3"; chmod +x "$work/bin/python3"; PATH=$work/bin:$PATH; echo one >"$work/a.log"'))
        self.assertTrue(done.stdout.startswith("/"), done.stdout)
        self.assertEqual(list(self.kept().values()), ["one\n"])

    def test_outside_a_step_nothing_is_kept(self):
        file = self.top / "s.sh"
        file.write_text(self.suite('echo one >"$work/a.log"'))
        clean = {k: v for k, v in os.environ.items() if k != "TEST_LOGS"}
        done = run_all(["bash", str(file)], env=clean | {"RUNNER_TEMP": str(self.temp)}, cwd=self.top)
        self.assertEqual((done.returncode, done.stderr), (1, ""))
        self.assertEqual(list(self.top.glob("test_demo.sh-*")), [])
        self.assertEqual(list(self.temp.iterdir()), [])


class Workflow(unittest.TestCase):
    """ci.yml uses it: read as text by its own indentation, as this suite has no YAML reader."""

    def jobs(self):
        parts = re.split(r"(?m)^  ([a-z-]+):\n", WORKFLOW.read_text(encoding="utf-8").split("\njobs:\n", 1)[1])
        return {name: text for name, text in zip(parts[1::2], parts[2::2], strict=True) if "shell: bash fleet/tests/box.sh {0}" in text}

    def test_a_step_s_shell_goes_through_it(self):
        self.assertRegex((HERE / "box.sh").read_text(), r'(?m)^exec python3 -I "\$here/box\.py" --alone python3 -I "\$here/ci_step\.py" bash -e "\$1"$')

    def test_each_job_uploads_the_logs_of_a_failed_suite_last(self):
        self.assertGreaterEqual(len(self.jobs()), 10)
        names = set()
        for job, text in self.jobs().items():
            with self.subTest(job):
                last = text.split("      - name: ")[-1]
                self.assertTrue(last.startswith("Keep the logs of a failed suite\n        if: ${{ failure() || cancelled() }}\n"), last[:120])
                self.assertRegex(last, r"uses: actions/upload-artifact@[0-9a-f]{40} # v")
                self.assertIn("path: ${{ runner.temp }}/suite-logs\n", last)
                self.assertIn("retention-days: 14\n", last)
                self.assertIn("include-hidden-files: true\n", last)
                names.add(re.search(r"name: (logs-\S+)", last)[1])
                self.assertEqual("strategy:" in text, "${{" in re.search(r"name: (logs-.*)", last)[1], "a part of a matrix has a name of its own")
        self.assertEqual(len(names), len(self.jobs()))


BROKEN = [  # what each case is for: the text, and what breaks it
    ("a process that holds the output", "if ended and time.monotonic() - ended - min(stalled, STALL) >= LEFT:", "if False:"),
    ("a slow reader", "- min(stalled, STALL) ", ""),
    ("the name of what is left", 'who = holders(os.fstat(fd).st_ino)', 'who = "it"'),
    ("a secret in a text", 'return trace.scrub("\\n".join(lines))', 'return "\\n".join(lines)'),
    ("only what changes is written anew", "if safe != found:", "if True:"),
    ("a value on the next line", "                    break  # its value is the next word", "                    pass  # its value is the next word"),
    ("a list at its name's indent", """ or (listed and indent == under and line.lstrip().startswith("- "))""", ""),
    ("a list less deep", "(listed and indent == under and", "(listed and"),
    ("two names, the first", 'if first == "END":', 'if last == "END":'),
    ("two names, the next mark's first", "marks[n + 1][:2]", "marks[n + 1][::2]"),
    ("a list below an empty line", "lines[i + 1 : i + 20]", "lines[i + 1 : i + 2]"),
    ("two names of a key on a line", 'if last == "BEGIN":', 'if first == "BEGIN":'),
    ("a name after a key", "(?!(?:[A-Za-z]{4})*[A-Za-z]{0,2}=\\s*\\Z)", ""),
    ("a line that names a key", '        lines[i] = "<redacted: a private key>"', "        pass"),
    ("the lines of a key", "                if j in of_one:\n                    gone.add(j)", "                if j in of_one:\n                    pass"),
    ("the last line of a key cut off", "KEY_LAST.fullmatch(lines[j]) and j - 1 in gone", "False"),
    ("what is between two names of a key", 'elif then != "END" and', "elif"),
    ("a key with no start", "            while j in of_one and j not in gone:", "            while False:"),
    ("a key's short last line", "(KEY_LAST.fullmatch(lines[j]) or j - 1 in of_one)", "KEY_LAST.fullmatch(lines[j])"),
    ("a colour in a secret", 'no_keys(ANSI.sub("", text))', "no_keys(text)"),
    ("a secret under its name", "trace.scrub(inside(found, trace, depth))", "inside(found, trace, depth)"),
    ("a record in a text of a record", "trace.scrub(inside(found, trace, depth))", "trace.scrub(found)"),
    ("a value that is an object", "([\\w.]{0,80}[\\[{(]", "([\\[{]"),
    ("the lines below a name", "if under is not None and (", "if False and ("),
    ("a record that is not whole", "if trace.secret_key(m[1]):", "if False:"),
    ("a number too long to read", "except ValueError as e:  # no record", "except json.JSONDecodeError as e:  # no record"),
    ("a very deep record", "and each try costs\n            break\n", "and each try costs\n            continue\n"),
    ("a run of brackets", "            if vain > VAIN:\n", "            if False:\n"),
    ("a record read once", "        past = end\n", ""),
    ("a cut inside a block", 'raw = re.sub(rb"\\A(?:', 'raw = re.sub(rb"\\Z\\A(?:x'),
    ("a secret in a file's name", "trace.scrub(str(path.relative_to(kept)))", "str(path.relative_to(kept))"),
    ("a name it cannot write", "        except Exception as e:  # that log's alone", "        except KeyError as e:"),
    ("half an emoji", ', errors="backslashreplace"', ""),
    ("a suite that is stopped", "    sys.excepthook = stopped\n", ""),
    ("one that was left fails the step", "return code or int(held)", "return code"),
    ("one that ends soon", "LEFT = 2.0", "LEFT = 0.1"),
    ("a long line", "        self.rest = self.rest[:LINE]\n", ""),
    ("a check named skipped", "(?!\\s*(?:ok|FAIL|caught|killed|SURVIVED|\\u2714|\\u2716)\\s)", ""),
    ("a cut file that is no log", "if cut and not A_LINE_A_RECORD.fullmatch(name):", "if False:"),
    ("a text in another encoding", 'if not raw or b"\\0" in raw:', "if not raw:"),
    ("a cut file with no line", 'if not raw or b"\\0" in raw:', 'if b"\\0" in raw:'),
    ("two names made one", "while to.exists():", "while False:"),
    ("a failed case's logs", "            keep(work, dest, f\"{name}/", "            (lambda *_: None)(work, dest, f\"{name}/"),
    ("a failed case's alone", 'if not getattr(getattr(case, "_outcome", None), "success", False) and', "if"),
    ("a limit on cases", "and len(seen) < CASES", ""),
    ("a suite in a suite", 'os.environ.pop("TEST_LOGS", "")', 'os.environ.get("TEST_LOGS", "")', "box.py"),
    ("a skip found", "code = code or (1 if found else 0)", "code = code"),
    ("a skip on the last line", "        self.line(self.rest)\n", ""),
    ("a skip cut in two", "self.rest + data", "data"),
    ("a skip's whole text", "what.fullmatch(text.strip())", "what.search(text.strip())"),
    ("colours", 'text = ANSI.sub("", raw', "text = (lambda _, t: t)(0, raw"),
    ("a reason", "len(why.split()) < 3", "False"),
    ("a line with no text", "not what.strip() or ", ""),
    ("unittest's count", r"\bskipped=[1-9].*", r"\bskipped=[0-9]{9}.*"),
    ("node's count", r"skipped [1-9].*", r"skipped [0-9].*"),
    ("cargo's count", "[1-9][0-9]* ignored", "[0-9]* ignored"),
    ("stderr", "stderr=subprocess.STDOUT", "stderr=None"),
    ("the command's status", "return code or int(held)", "return int(held)"),
    ("a signal's status", "128 - code if code < 0 else code", "abs(code)"),
    ("a stop", "signal.signal(sig, lambda *_: None)", "pass"),
    ("a stop the suite gets", "signal.signal(sig, lambda *_: None)", "signal.signal(sig, signal.SIG_IGN)"),
    ("SIGPIPE as the box set it", "restore_signals=False", "restore_signals=True"),
    ("SIGXFSZ as the box set it", "signal.signal(signal.SIGXFSZ, signal.SIG_DFL)", "None"),
    ("a passed step's logs", "if temp and code and", "if temp and"),
    ("the copies as written", "            shutil.rmtree(kept, ignore_errors=True)\n", "            pass\n"),
    ("a link", " | os.O_NOFOLLOW", ""),
    ("a pipe", " | os.O_NONBLOCK", ""),
    ("only logs", "if not LOGS.fullmatch(name):", "if False:"),
    ("a log's end", "f.seek(max(0, now.st_size - LARGEST))", "pass"),
    ("a log's first line", 'raw = raw.partition(b"\\n")[2]', "pass"),
    ("a name an artifact takes", 'UNNAMED.sub("_", ', "(lambda _, t: t)(0, "),
    ("the step's own folder alone", "    env.pop(VAR, None)\n", "    env[VAR] = 'x'\n    temp = None\n"),
    ("the copy, in a shell", '--keep "$isolate_work"', '--keep /nowhere', "isolate.sh"),
    ("a python3 of the suite's", "isolate_python=$(command -v python3)", "isolate_python=python3", "isolate.sh"),
    ("nothing outside CI", "[[ -z ${isolate_logs:-} ]] ||", "", "isolate.sh"),
]  # fmt: skip


def broken(top, i, name, old, new):
    at = Path(top, str(i))
    (at / "tmp").mkdir(parents=True)
    (at / name).write_text((HERE / name).read_text().replace(old, new))
    cmd = [sys.executable, "-I", __file__, "-f", "Skips", "Logs", "Passes"]  # the slowest last
    env = os.environ | {"CI_STEP_CODE": str(at)}
    if old:  # a broken one that hangs is killed before its suite cleans up; the unbroken one has to leave nothing
        env["TMPDIR"] = str(at / "tmp")
    return run_all(cmd, 120, env=env)


def mutate():
    rows, bad = [(what, old, new, *(name or ["ci_step.py"])) for what, old, new, *name in BROKEN], 0
    for what, old, _, name in rows:
        if (n := (HERE / name).read_text().count(old)) != 1:
            sys.exit(f"{what}: {n} times in {name}: {old}")
    with tempfile.TemporaryDirectory() as top, ThreadPoolExecutor(WORKERS) as pool:
        if (run := broken(top, 0, "ci_step.py", "", "")).returncode:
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
