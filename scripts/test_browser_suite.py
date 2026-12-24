"""The browser suites' split and their CI job (#659): every case runs in exactly one part, a run
that checks nothing fails, and a red suite makes a red job. Starts no browser.

    python3 -I scripts/test_browser_suite.py
"""

import ast
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import browser_suite  # noqa: E402

WALL = ast.parse((HERE / "test_wall_browser.py").read_text())
SECONDS = json.loads(browser_suite.SECONDS.read_text())


def wall_cases():
    """The names in main()'s `cases`, in order."""
    main = next(n for n in WALL.body if isinstance(n, ast.FunctionDef) and n.name == "main")
    listed = next(n for n in ast.walk(main) if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "cases")
    return [e.id for e in listed.value.elts]


def script(*args, changed=None, cwd=ROOT):
    env = {k: v for k, v in os.environ.items() if k != "CI_GATE_CHANGED_FILE"}
    if changed is not None:
        env["CI_GATE_CHANGED_FILE"] = str(changed)
    return subprocess.run(["bash", str(cwd / "scripts/ci-gate-browser.sh"), *args], env=env, capture_output=True, text=True)


class Split(unittest.TestCase):
    def test_every_case_runs_in_exactly_one_part(self):
        names = wall_cases()
        self.assertGreater(len(names), 100)
        for seconds in (SECONDS, {}, {names[0]: 500.0, "gone": 3.0}):
            for parts in (1, 2, 3, 8, 13, len(names) + 5):
                got = [browser_suite.chosen(names, ["--part", f"{k}/{parts}"], seconds) for k in range(1, parts + 1)]
                self.assertEqual(sorted(sum(got, [])), sorted(names), f"{parts} parts")
                for part in got:
                    self.assertEqual(part, [n for n in names if n in part], "a part keeps the list's order")

    def test_the_parts_ci_runs_are_even(self):
        """By the times on file, no part is far over the mean: past that, write the times again."""
        names = wall_cases()
        plan = [s for s in json.loads(script("--plan").stdout) if s.startswith("wall ")]
        usual = sorted(SECONDS.values())[len(SECONDS) // 2]
        load = [sum(SECONDS.get(n, usual) for n in part) for part in browser_suite.split(names, len(plan), SECONDS)]
        self.assertLess(max(load), 1.25 * sum(load) / len(load), load)

    def test_a_case_nobody_lists_is_found(self):
        """A test function main() does not list would never run: each one is listed, or called."""
        listed = set(wall_cases())
        called = {n.id for n in ast.walk(WALL) if isinstance(n, ast.Name)}
        for f in WALL.body:
            if isinstance(f, ast.FunctionDef) and [a.arg for a in f.args.args] == ["wall"]:
                self.assertTrue(f.name in listed or f.name in called, f"{f.name} is in no list of cases")

    def test_no_name_is_defined_twice(self):
        """A second definition replaces the first for every case, wherever it stands: a list of
        calls became a script this way, and its check failed for weeks (#659)."""
        for name in ("wall", "phone", "rooms"):
            seen = set()
            for n in ast.parse((HERE / f"test_{name}_browser.py").read_text()).body:
                names = [n.name] if isinstance(n, ast.FunctionDef | ast.ClassDef) else [x.id for x in getattr(n, "targets", []) if isinstance(x, ast.Name)]
                for d in names:
                    self.assertNotIn(d, seen, f"test_{name}_browser.py:{n.lineno}")
                    seen.add(d)

    def test_an_argument_that_names_nothing_ends_the_run(self):
        for argv in (["gone"], ["a", "gone"], ["--part"], ["--part", "3/2"], ["--part", "0/2"], ["--part", "1"], ["--part", "1/2", "a"]):
            with self.assertRaises(SystemExit) as end, open(os.devnull, "w") as null:
                old, sys.stderr = sys.stderr, null
                try:
                    browser_suite.chosen(["a", "b"], argv, {})
                finally:
                    sys.stderr = old
            self.assertEqual(end.exception.code, 2, argv)
        self.assertEqual(browser_suite.chosen(["a", "b"], ["b"], {}), ["b"])
        self.assertEqual(browser_suite.chosen(["a", "b"], [], {}), ["a", "b"])
        with self.assertRaises(SystemExit):
            browser_suite.chosen(["a", "a"], [], {})


class Job(unittest.TestCase):
    def test_the_plan_is_every_suite_or_none(self):
        every = json.loads(script("--plan").stdout)
        parts = [s.removeprefix("wall ") for s in every if s.startswith("wall ")]
        self.assertEqual(parts, [f"{k}/{len(parts)}" for k in range(1, len(parts) + 1)])
        self.assertEqual([s for s in every if not s.startswith("wall ")], ["phone", "rooms"])
        with tempfile.TemporaryDirectory() as tmp:
            changed = pathlib.Path(tmp) / "changed"
            for f, want in (("src/wall.html", every), ("scripts/fixtures/day-demo.json", every), ("src-tauri/fleet/src/phone.rs", every),
                            (".github/workflows/browser.yml", every), ("README.md", []), ("fleet/lib.sh", []), ("docs/src/x.md", [])):
                changed.write_text(f"IMPL.md\n{f}\n")
                self.assertEqual(json.loads(script("--plan", changed=changed).stdout), want, f)
            gone = script("--plan", changed=pathlib.Path(tmp) / "gone")
            self.assertEqual((gone.returncode, gone.stdout), (2, ""), "a list that cannot be read is no empty list")

    def test_a_change_to_a_file_the_suites_read_runs_them(self):
        """What the suites and the phone server's crate read by name is inside the script's reach."""
        read = set()
        for name in ("wall", "phone", "rooms"):
            read |= set(re.findall(r'ROOT / f?"([^"{]+)', (HERE / f"test_{name}_browser.py").read_text()))
        for rs in (ROOT / "src-tauri/fleet").glob("src/**/*.rs"):
            for rel in re.findall(r'include_(?:str|bytes)!\(\s*"([^"]+)"', rs.read_text()):
                read.add(os.path.relpath(os.path.normpath(rs.parent / rel), ROOT))
        read.discard("shots")  # where a case writes its pictures
        self.assertIn("fleet/voices.sh", read)
        with tempfile.TemporaryDirectory() as tmp:
            changed = pathlib.Path(tmp) / "changed"
            for f in sorted(read):
                changed.write_text(f + ("/x" if (ROOT / f).is_dir() and not f.endswith("/") else "") + "\n")
                self.assertNotEqual(json.loads(script("--plan", changed=changed).stdout), [], f)

    def test_a_red_suite_makes_a_red_step(self):
        """The workflow's own step, on a runner script that fails, passes or is missing its suite."""
        import yaml

        job = yaml.safe_load((ROOT / ".github/workflows/browser.yml").read_text())["jobs"]["suite"]
        step = next(s for s in job["steps"] if s.get("name") == "Run the suite")
        self.assertEqual(step["shell"], "bash")
        self.assertFalse([s for s in job["steps"] if s.get("continue-on-error")] or job.get("continue-on-error"))
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            (t / "scripts").mkdir()
            for rc in (0, 1, 2):
                (t / "scripts/ci-gate-browser.sh").write_text(f'echo "ran $1"\nexit {rc}\n')
                # GitHub's `shell: bash`: bash --noprofile --norc -eo pipefail {0}
                p = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], cwd=t, capture_output=True,
                                   text=True, env={**os.environ, "SUITE": "wall 1/2", "KLEPSYDRA_FAIL_SHOTS": str(t / "out")})
                self.assertEqual((p.returncode, p.stdout), (rc, "ran wall 1/2\n"))
                self.assertEqual((t / "out/run.log").read_text(), "ran wall 1/2\n")

    def test_an_unknown_suite_is_refused(self):
        for name in ("wal", "wall", "walls 1/2", "accounts", "--part"):
            self.assertEqual(script(name).returncode, 2, name)

    def test_the_whole_run_goes_on_past_a_red_suite_and_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            (t / "scripts").mkdir()
            (t / "bin").mkdir()
            for f in ("ci-gate-browser.sh", "ci-gate-changed.sh"):
                shutil.copy(HERE / f, t / "scripts")
            (t / "changed").write_text("src/wall.html\n")
            for red in ("wall", "rooms", "phone", "none"):
                (t / "bin/uv").write_text(f'#!/bin/sh\necho "$*"\ncase "$*" in *test_{red}_browser.py*) exit 1 ;; esac\n')
                (t / "bin/uv").chmod(0o755)
                p = subprocess.run(["bash", str(t / "scripts/ci-gate-browser.sh")], capture_output=True, text=True,
                                   env={**os.environ, "PATH": f"{t / 'bin'}:{os.environ['PATH']}", "CI_GATE_CHANGED_FILE": str(t / "changed")})
                self.assertEqual((p.returncode, p.stdout.count("_browser.py")), (red != "none", 3), red)


class Times(unittest.TestCase):
    def test_times_are_read_from_githubs_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = pathlib.Path(tmp) / "log"
            log.write_text("Browser (wall 1/8)\tRun the suite\t2026-12-24T13:00:00Z case fit took 2.0 s\n"
                           "x case grows took 11.4 s\ny case fit took 4.0 s\n")
            p = subprocess.run([sys.executable, "-I", str(HERE / "browser_suite.py"), "seconds", str(log)], capture_output=True, text=True)
            self.assertEqual(json.loads(p.stdout), {"fit": 3.0, "grows": 11.4})
            log.write_text("nothing\n")
            p = subprocess.run([sys.executable, "-I", str(HERE / "browser_suite.py"), "seconds", str(log)], capture_output=True, text=True)
            self.assertEqual((p.returncode, p.stdout), (1, ""))


if __name__ == "__main__":
    unittest.main()
