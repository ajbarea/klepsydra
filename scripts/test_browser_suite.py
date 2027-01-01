"""The browser suites' split and their CI job (#659): every case runs in exactly one part, a run
that checks nothing fails, and a red suite makes a red job. Starts no browser.

    python3 -I scripts/test_browser_suite.py
"""

import ast
import contextlib
import io
import json
import os
import pathlib
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

import yaml

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import browser_suite  # noqa: E402

WALL = ast.parse((HERE / "test_wall_browser.py").read_text())
SECONDS = browser_suite.times("wall")


def wall_cases():
    """The names in main()'s `cases`, in order."""
    main = next(n for n in WALL.body if isinstance(n, ast.FunctionDef) and n.name == "main")
    listed = next(n for n in ast.walk(main) if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "cases")
    return [e.id for e in listed.value.elts]


def rooms_cases():
    """The names in the rooms suite's PARTS, in order."""
    rooms = ast.parse((HERE / "test_rooms_browser.py").read_text())
    listed = next(n for n in rooms.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "PARTS")
    return [k.value for k in listed.value.keys]


def games_cases():
    """The names in the games suite's CASES, in order."""
    games = ast.parse((HERE / "test_games_browser.py").read_text())
    listed = next(n for n in games.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "CASES")
    return [e.id for e in listed.value.elts]


CUT = {"wall": (wall_cases(), SECONDS), "rooms": (rooms_cases(), browser_suite.times("rooms")), "games": (games_cases(), browser_suite.times("games"))}
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/browser.yml").read_text())
# Stands in for `uv run ... python -u -I SUITE ARGS`: runs the wall suite's own main() with no browser,
# and with each case replaced by one that prints its name and passes, or fails for $RED; the rooms suite's
# the same with its PARTS, and the games suite's with its CASES and no server. The phone suite has no parts, so it is
# one check that passes or fails.
FAKE_UV = """#!/usr/bin/env python3
import importlib.util, os, pathlib, sys, types
at = next(i for i, a in enumerate(sys.argv) if a.endswith("_browser.py"))
path, sys.argv = pathlib.Path(sys.argv[at]).resolve(), sys.argv[at:]
red = os.environ.get("RED", "")
class Browser:
    contexts = ()
    def launch(self, **_): return self
    def new_page(self, *a, **k): raise AssertionError("no case opens a page here")
    def close(self): pass
class Playwright:
    chromium = Browser()
    def __enter__(self): return self
    def __exit__(self, *_): return False
api = types.ModuleType("playwright.sync_api")
api.sync_playwright, api.TimeoutError, api.Error = Playwright, TimeoutError, Exception
api.__getattr__ = lambda name: object
sys.modules["playwright"], sys.modules["playwright.sync_api"] = types.ModuleType("playwright"), api
sys.path.insert(0, str(path.parent))
spec = importlib.util.spec_from_file_location("wall_suite", path)
suite = importlib.util.module_from_spec(spec)
spec.loader.exec_module(suite)
if path.name == "test_phone_browser.py":
    run = suite.Run()
    print("case", path.name)
    run.check(True, "another")
    run.check(path.name != red, "stand-in")
    sys.exit(suite.browser_suite.verdict(run.passed, run.failed))
def stand_in(name):
    def case(wall):
        print("case", name)
        if red == name + " raises": raise ValueError(name)
        if red != name + " is empty": wall.check(red != name, name, "")
    case.__name__ = name
    return case
if path.name == "test_rooms_browser.py":
    def part(name): return lambda run, *_: stand_in(name)(run)
    suite.PARTS = {name: part(name) for name in suite.PARTS}
    sys.exit(suite.main())
if path.name == "test_games_browser.py":
    suite.phone.start_server = lambda snapshot: (types.SimpleNamespace(kill=lambda: print("server stopped")), "")
    suite.phone.served_fleet = lambda addr, fleet: red != "calm"
    suite.CASES = [stand_in(case.__name__) for case in suite.CASES]
    sys.exit(suite.main())
for name in os.environ["CASES"].split():
    setattr(suite, name, stand_in(name))
sys.exit(suite.main())
"""


# Stands in for uv where the question is which network a part runs on: it lists the links.
NET_UV = """#!/bin/bash
case "$*" in *" -c "*) exit 0 ;; esac
echo "part ${*: -1} offline ${UV_OFFLINE:-0}, links: $(python3 -I -c 'import socket; print(*(n for _, n in socket.if_nameindex()))')"
"""


def ci_job(suite, red=""):
    """Run `suite` as its CI job does, through the script, on FAKE_UV: (exit code, the cases it ran)."""
    with tempfile.TemporaryDirectory() as tmp:
        uv = pathlib.Path(tmp) / "uv"
        uv.write_text(FAKE_UV)
        uv.chmod(0o755)
        env = {k: v for k, v in os.environ.items() if k not in ("GITHUB_ACTIONS", "KLEPSYDRA_FAIL_SHOTS")}
        p = subprocess.run(["bash", str(ROOT / "scripts/ci-gate-browser.sh"), suite], capture_output=True, text=True,
                           env={**env, "PATH": f"{tmp}:{env['PATH']}", "CASES": " ".join(wall_cases()), "RED": red})
        if bool(p.returncode) != bool(red):  # not what any test wants: the script's own words say why
            print(f"{suite}: exit {p.returncode}\n{p.stdout}{p.stderr}", file=sys.stderr)
        return p.returncode, re.findall(r"^case (\S+)$", p.stdout, re.M)


def script(*args, changed=None, cwd=ROOT):
    env = {k: v for k, v in os.environ.items() if k != "CI_GATE_CHANGED_FILE"}
    if changed is not None:
        env["CI_GATE_CHANGED_FILE"] = str(changed)
    return subprocess.run(["bash", str(cwd / "scripts/ci-gate-browser.sh"), *args], env=env, capture_output=True, text=True)


class Split(unittest.TestCase):
    def test_every_case_runs_in_exactly_one_part(self):
        self.assertGreater(len(wall_cases()), 100)
        self.assertGreater(len(rooms_cases()), 10)
        self.assertGreater(len(games_cases()), 20)
        for names, measured in CUT.values():
            for seconds in (measured, {}, {names[0]: 500.0, "gone": 3.0}):
                for parts in (1, 2, 3, 8, 13, len(names) + 5):
                    got = [browser_suite.chosen(names, ["--part", f"{k}/{parts}"], seconds) for k in range(1, parts + 1)]
                    self.assertEqual(sorted(sum(got, [])), sorted(names), f"{parts} parts")
                    for part in got:
                        self.assertEqual(part, [n for n in names if n in part], "a part keeps the list's order")

    def test_the_parts_ci_runs_are_even(self):
        """By the times on file, no part is far over the mean: past that, write the times again."""
        at_once = {s: int(n) for s, n in re.findall(r"\[(\w+)\]=(\d+)", re.search(r"^declare -A at_once=\((.*)\)$", (HERE / "ci-gate-browser.sh").read_text(), re.M)[1])}
        self.assertEqual(at_once.keys(), CUT.keys())
        for suite, (names, seconds) in CUT.items():
            plan = [s for s in json.loads(script("--plan").stdout) if s.startswith(f"{suite} ")]
            usual = sorted(seconds.values())[len(seconds) // 2]
            load = [sum(seconds.get(n, usual) for n in part) for part in browser_suite.split(names, len(plan) * at_once[suite], seconds)]
            self.assertLess(max(load), 1.25 * sum(load) / len(load), (suite, load))

    def test_a_case_nobody_lists_is_found(self):
        """A test function no list names would never run: each one is listed, or called. A case takes its suite's run alone."""
        for suite, run, least in (("wall", "wall", 100), ("games", "t", 20)):
            tree = ast.parse((HERE / f"test_{suite}_browser.py").read_text())
            called = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
            cases = [f.name for f in tree.body if isinstance(f, ast.FunctionDef) and [a.arg for a in f.args.args] == [run]]
            self.assertGreater(len(cases), least)
            self.assertEqual([name for name in cases if name not in called], [], f"{suite}: in no list of cases")

    def test_no_name_is_defined_twice(self):
        """A second definition replaces the first for every case, wherever it stands: a list of
        calls became a script this way, and its check failed for weeks (#659)."""
        for name in ("wall", "phone", "rooms", "games"):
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
        for suite in CUT:
            parts = [s.removeprefix(f"{suite} ") for s in every if s.startswith(f"{suite} ")]
            self.assertGreater(len(parts), 1)
            self.assertEqual(parts, [f"{k}/{len(parts)}" for k in range(1, len(parts) + 1)])
        self.assertEqual([s for s in every if not s.startswith(tuple(f"{c} " for c in CUT))], ["phone"])
        with tempfile.TemporaryDirectory() as tmp:
            changed = pathlib.Path(tmp) / "changed"
            for f, want in (("src/wall.html", every), ("scripts/fixtures/day-demo.json", every), ("src-tauri/fleet/src/phone.rs", every),
                            (".github/workflows/browser.yml", every), ("fleet/ci_gate.py", every), ("README.md", []), ("fleet/lib.sh", []), ("docs/src/x.md", [])):
                changed.write_text(f"IMPL.md\n{f}\n")
                self.assertEqual(json.loads(script("--plan", changed=changed).stdout), want, f)
            gone = script("--plan", changed=pathlib.Path(tmp) / "gone")
            self.assertEqual((gone.returncode, gone.stdout), (2, ""), "a list that cannot be read is no empty list")

    def test_a_change_to_a_file_the_suites_read_runs_them(self):
        """What the suites and the phone server's crate read by name is inside the script's reach."""
        read = set()
        for name in ("wall", "phone", "rooms", "games"):
            read |= set(re.findall(r'ROOT / f?"([^"{]+)', (HERE / f"test_{name}_browser.py").read_text()))
        for rs in (ROOT / "src-tauri/fleet").glob("src/**/*.rs"):
            for rel in re.findall(r'include_(?:str|bytes)!\(\s*"([^"]+)"', rs.read_text()):
                read.add(os.path.relpath(os.path.normpath(rs.parent / rel), ROOT))
        read.discard("shots")  # where a case writes its pictures
        self.assertIn("fleet/voices.sh", read)
        read.add("fleet/tests/box.py")  # browser_suite.boxed starts each suite in it
        with tempfile.TemporaryDirectory() as tmp:
            changed = pathlib.Path(tmp) / "changed"
            for f in sorted(read):
                changed.write_text(f + ("/x" if (ROOT / f).is_dir() and not f.endswith("/") else "") + "\n")
                self.assertNotEqual(json.loads(script("--plan", changed=changed).stdout), [], f)

    def test_a_red_suite_makes_a_red_step(self):
        """The workflow's own step, on a runner script that fails, passes or is missing its suite."""
        job = WORKFLOW["jobs"]["suite"]
        step = next(s for s in job["steps"] if s.get("name") == "Run the suite")
        self.assertEqual(step["shell"], "bash")
        self.assertEqual(step["env"], {"SUITE": "${{ matrix.suite }}", "KLEPSYDRA_LAG": "${{ inputs.lag }}", "KLEPSYDRA_FAIL_SHOTS": "${{ runner.temp }}/browser"})
        self.assertIn({"name": "Install headless Chromium", "run": "bash scripts/ci-gate-browser.sh --install"}, job["steps"])
        self.assertFalse([s for s in job["steps"] if s.get("continue-on-error")] or job.get("continue-on-error"))
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            (t / "scripts").mkdir()
            for rc in (0, 1, 2):
                (t / "scripts/ci-gate-browser.sh").write_text(f'echo "ran $1"\nexit {rc}\n')
                # GitHub's `shell: bash`: bash --noprofile --norc -eo pipefail {0}
                p = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], cwd=t, capture_output=True,
                                   text=True, env={**os.environ, "SUITE": "wall 1/2", "KLEPSYDRA_FAIL_SHOTS": str(t / "out")})
                self.assertEqual((p.returncode, p.stdout), (rc, "ran wall 1/2\n"), p.stderr)
                self.assertEqual((t / "out/run.log").read_text(), "ran wall 1/2\n")

    def test_a_failed_install_is_tried_again_and_then_red(self):
        """The install command itself, on stand-ins for sudo, dpkg, apt-get and uv. `fails` names a
        part and how often it fails; dpkg failing is its lock still held by the try before. A try
        after the first asks the runner's next mirror (#1217)."""
        azure, others = "http://azure.archive.ubuntu.com/ubuntu/\tpriority:1\n", "https://archive.ubuntu.com/ubuntu/\tpriority:2\nhttps://security.ubuntu.com/ubuntu/\tpriority:3\n"
        packages, font, browser = "install-deps chromium", "install -y fonts-inter", "install --only-shell chromium"
        for fails, times, tries, rc in (("", 0, 1, 0), ("dpkg", 1, 1, 0), (packages, 2, 3, 0), (packages, 9, 3, 1), (font, 1, 2, 0), (font, 9, 3, 1), (browser, 9, 1, 1)):
            with tempfile.TemporaryDirectory() as tmp:
                t = pathlib.Path(tmp)
                fake = f"""#!/bin/bash
echo "${{0##*/}} $*" >>"{t}/log"
[[ -z "{fails}" || "${{0##*/}} $*" != *"{fails}"* ]] || [ "$(grep -c -- "{fails}" "{t}/log")" -gt {times} ]
"""
                for name in ("dpkg", "apt-get", "uv"):
                    (t / name).write_text(fake)
                (t / "sudo").write_text(f'#!/bin/bash\necho "$*" >>"{t}/sudo.log"\nexec "$@"\n')
                (t / "mirrors").write_text(azure + others)
                for f in ("dpkg", "apt-get", "uv", "sudo"):
                    (t / f).chmod(0o755)
                p = subprocess.run(["bash", str(HERE / "ci-gate-browser.sh"), "--install"], capture_output=True, text=True, env={**os.environ, "PATH": f"{t}:{os.environ['PATH']}", "APT_MIRRORS": str(t / "mirrors")})
                log = (t / "log").read_text()
                self.assertEqual(re.findall(r" timeout -k 15 (\d+) bash -c ", (t / "sudo.log").read_text()), ["60", "120", "240"][:tries], "each try has its limit")
                self.assertEqual((t / "mirrors").read_text(), others if tries > 1 else azure + others, fails)
                if fails == "dpkg":  # the try waits for the lock before it asks apt for anything
                    self.assertRegex(log, r"(dpkg --configure -a\n){2}uv ")
                self.assertEqual((log.count(packages), p.stdout.count("::warning::") + 1 - (rc and fails != browser), p.returncode), (tries, tries, rc), (fails, times, log, p.stderr))
                if not rc:
                    self.assertEqual([part for line in log.splitlines()[-4:] for part in ("--configure -a", packages, font, browser) if part in line],
                                     ["--configure -a", packages, font, browser], fails)

    def test_every_apt_install_of_ci_is_bounded(self):
        """An apt-get through ci-apt.sh gets fresh lists in each try, and what fails is red; no step of
        ci.yml calls apt-get but through it, so no slow mirror can hold a job (#1217)."""
        for fails, times, tries, rc in (("", 0, 1, 0), ("update", 1, 2, 0), ("install -y tmux acl", 2, 3, 0), ("install -y tmux acl", 9, 3, 1)):
            with tempfile.TemporaryDirectory() as tmp:
                t = pathlib.Path(tmp)
                for name in ("dpkg", "apt-get"):
                    (t / name).write_text(f'#!/bin/bash\necho "${{0##*/}} $*" >>"{t}/log"\n[[ -z "{fails}" || "$*" != "{fails}" ]] || [ "$(grep -c -- "{fails}" "{t}/log")" -gt {times} ]\n')
                (t / "sudo").write_text('#!/bin/bash\nexec "$@"\n')
                for f in ("dpkg", "apt-get", "sudo"):
                    (t / f).chmod(0o755)
                p = subprocess.run(["bash", str(HERE / "ci-apt.sh"), "apt-get", "install", "-y", "tmux", "acl"], capture_output=True, text=True,
                                   env={**os.environ, "PATH": f"{t}:{os.environ['PATH']}", "APT_MIRRORS": str(t / "none")})
                log = (t / "log").read_text().splitlines()
                self.assertEqual((p.returncode, log.count("apt-get update"), p.stdout.count("::warning::")), (rc, tries, tries - 1 + rc), (fails, log, p.stderr))
                if not rc:
                    self.assertEqual(log[-3:], ["dpkg --configure -a", "apt-get update", "apt-get install -y tmux acl"])
        self.assertEqual(subprocess.run(["bash", str(HERE / "ci-apt.sh")], capture_output=True).returncode, 2)
        for f in ("ci.yml", "browser.yml"):
            for line in (ROOT / ".github/workflows" / f).read_text().splitlines():
                if re.search(r"\bapt(-get)?\s", line) and not line.lstrip().startswith("#"):
                    self.assertIn("bash scripts/ci-apt.sh apt-get install -y ", line)

    def test_a_part_that_hangs_is_named_and_hides_no_other_s_failure(self):
        """GitHub stops a job at its limit with no word to the script, so a part has a limit of its own."""
        with tempfile.TemporaryDirectory() as tmp:
            uv = pathlib.Path(tmp) / "uv"
            for ends, hangs in (("sleep 60 & wait", 124), ("trap '' TERM; while :; do sleep 0.2; done", 137), ("exit 5", 5)):
                uv.write_text(f"""#!/bin/bash
case "$*" in
  *"--part 3/16") echo "case first took 1.0 s"; {ends} ;;
  *) echo "FAIL the other part's own check"; exit 1 ;;
esac
""")
                uv.chmod(0o755)
                text = (HERE / "ci-gate-browser.sh").read_text().replace("timeout -k 10 ", "timeout -k 1 ")
                (pathlib.Path(tmp) / "scripts").mkdir(exist_ok=True)
                (pathlib.Path(tmp) / "scripts/ci-gate-browser.sh").write_text(text)
                p = subprocess.run(["bash", f"{tmp}/scripts/ci-gate-browser.sh", "wall 2/8"], capture_output=True, text=True, timeout=30,
                                   env={**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}", "KLEPSYDRA_PART_LIMIT": "1s"})
                self.assertNotEqual(p.returncode, 0)
                said = f"exit {hangs}" if hangs == 5 else "still running after 1s, so it was stopped; the last case that begins above is the one it was in"
                self.assertIn(f"== wall, part 3/16\ncase first took 1.0 s\n::error::wall, part 3/16: {said}\n== wall, part 4/16\nFAIL the other part's own check\n",
                              re.sub(r".*: line \d+: +\d+ Killed .*\n", "", p.stdout), p.stderr)  # bash's own word for the last
        script_text = (HERE / "ci-gate-browser.sh").read_text()
        limit = int(re.search(r"KLEPSYDRA_PART_LIMIT:-(\d+)m", script_text)[1])
        install = sum(map(int, re.search(r"^limits=\((.*)\)$", (HERE / "ci-apt.sh").read_text(), re.M)[1].split())) / 60
        self.assertLess(limit + install + 1, WORKFLOW["jobs"]["suite"]["timeout-minutes"])

    def test_on_a_pc_the_pages_load_over_a_network_of_their_own(self):
        """#1233: Chromium drops what it is loading when a link of the PC changes. In CI, and where
        the kernel allows no such network, a part runs on the network there is."""
        here = subprocess.run(["unshare", "-rn", "ip", "link", "set", "lo", "up"], capture_output=True).returncode == 0
        env = {k: v for k, v in os.environ.items() if k not in ("CI", "UV_OFFLINE")}
        for name, extra, refused, alone in (("a PC", {}, False, here), ("CI", {"CI": "true"}, False, False), ("no such network", {}, True, False)):
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                fakes = {"uv": NET_UV} | ({"unshare": "#!/bin/sh\nexit 1\n"} if refused else {})
                for f, text in fakes.items():
                    (pathlib.Path(tmp) / f).write_text(text)
                    (pathlib.Path(tmp) / f).chmod(0o755)
                p = subprocess.run(["bash", str(HERE / "ci-gate-browser.sh"), "wall 2/8"], capture_output=True, text=True, env={**env, **extra, "PATH": f"{tmp}:{env['PATH']}"})
                self.assertEqual(p.returncode, 0, p.stderr)
                ran = re.findall(r"^part (\S+) offline (\d), links: (.*)$", p.stdout, re.M)
                self.assertEqual([r[0] for r in ran], ["3/16", "4/16"], p.stdout)
                for _, offline, links in ran:
                    self.assertEqual((offline, links.split() == ["lo"]), ("1", True) if alone else ("0", len(socket.if_nameindex()) == 1))
                self.assertEqual("no network of its own" in p.stderr, not alone and "CI" not in extra, p.stderr)
                # The whole run: the phone suite may build its server, which can need the internet.
                (pathlib.Path(tmp) / "changed").write_text("src/wall.html\n")
                p = subprocess.run(["bash", str(HERE / "ci-gate-browser.sh")], capture_output=True, text=True,
                                   env={**env, **extra, "PATH": f"{tmp}:{env['PATH']}", "CI_GATE_CHANGED_FILE": f"{tmp}/changed"})
                own = "1" if alone else "0"
                self.assertEqual(re.findall(r"^part scripts/test_(\w+)_browser.py offline (\d)", p.stdout, re.M), [("wall", own), ("rooms", own), ("phone", "0"), ("games", "0")], p.stdout + p.stderr)

    def test_an_unknown_suite_is_refused(self):
        for name in ("wal", "wall", "walls 1/2", "rooms", "rooms 9/2", "accounts", "--part"):
            p = script(name)
            self.assertEqual(p.returncode, 2, f"{name}: {p.stdout}{p.stderr}")

    def test_the_whole_run_goes_on_past_a_red_suite_and_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            (t / "scripts").mkdir()
            (t / "bin").mkdir()
            for f in ("ci-gate-browser.sh", "ci-gate-changed.sh"):
                shutil.copy(HERE / f, t / "scripts")
            (t / "changed").write_text("src/wall.html\n")
            for red in ("wall", "rooms", "phone", "games", "none"):
                (t / "bin/uv").write_text(f'#!/bin/sh\necho "$*"\ncase "$*" in *test_{red}_browser.py*) exit 1 ;; esac\n')
                (t / "bin/uv").chmod(0o755)
                p = subprocess.run(["bash", str(t / "scripts/ci-gate-browser.sh")], capture_output=True, text=True,
                                   env={**os.environ, "PATH": f"{t / 'bin'}:{os.environ['PATH']}", "CI_GATE_CHANGED_FILE": str(t / "changed")})
                self.assertEqual((p.returncode, p.stdout.count("_browser.py")), (red != "none", 4), f"{red}: {p.stdout}{p.stderr}")


    def test_ci_runs_every_case_once_and_a_red_one_reddens_its_job(self):
        """Every job of the plan, through the script and the suite's own main()."""
        plan = json.loads(script("--plan").stdout)
        ran = {suite: ci_job(suite) for suite in plan}
        self.assertEqual({rc for rc, _ in ran.values()}, {0})
        self.assertEqual(sorted(c for _, cases in ran.values() for c in cases), sorted([*wall_cases(), "test_phone_browser.py", *games_cases(), *rooms_cases()]))
        for suite, (_, cases) in ran.items():
            # red in the job's first part, which ends before its last
            self.assertEqual(ci_job(suite, cases[0]), (1, cases), f"{suite}: {cases[0]}")
            for how in ("", " raises", " is empty") if re.search(r" 1/", suite) else ("",):
                self.assertEqual(ci_job(suite, cases[-1] + how), (1, cases), f"{suite}: {cases[-1]}{how}")

    def test_what_one_case_leaves_reaches_no_other(self):
        """In a part another case comes next than in the list, so each starts on a page list and a fleet of its own (#1341)."""
        said, pages = [], [types.SimpleNamespace(is_closed=lambda: False, close=lambda: said.append("closed"))]
        run = types.SimpleNamespace(passed=0, failed=0, browser=types.SimpleNamespace(contexts=[types.SimpleNamespace(pages=pages)]))

        def check(ok, what, got=None):
            run.passed, run.failed = run.passed + bool(ok), run.failed + (not ok)
            said.append((ok, what))

        def raises():
            raise ValueError("x")
        run.check = check
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            browser_suite.run_cases(run, {"a": lambda: check(True, "a"), "b": raises, "c": lambda: None}, before=lambda: said.append("calm"))
        self.assertEqual(said, ["calm", (True, "a"), "closed", "calm", (False, "b raised ValueError"), "closed", "calm", (False, "c checks something"), "closed"])
        self.assertEqual(re.findall(r"^case (\w) took [\d.]+ s$", out.getvalue(), re.M), ["a", "b", "c"], "the lines `seconds` reads")

        def hangs():
            said.append(out.getvalue().splitlines()[-1])
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt), contextlib.redirect_stdout(out):
            browser_suite.run_cases(run, {"hangs": hangs})
        self.assertIn("case hangs begins", said, "its name is out before it runs, so a part that is stopped names it")
        games = f"games 1/{sum(s.startswith('games ') for s in json.loads(script('--plan').stdout))}"
        self.assertEqual(ci_job(games, "calm"), (1, []), "the games' fleet is made calm before each case")

    def test_a_suite_ends_on_its_verdict(self):
        """Red when a check failed, and when none ran; each suite's main() hands that to the shell."""
        with open(os.devnull, "w") as null, contextlib.redirect_stdout(null), contextlib.redirect_stderr(null):
            got = [browser_suite.verdict(*n) for n in ((3, 0), (3, 1), (0, 1), (0, 0))]
        self.assertEqual(got, [0, 1, 1, 1])
        for name in ("wall", "phone", "rooms", "games"):
            tree = ast.parse((HERE / f"test_{name}_browser.py").read_text())
            main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
            self.assertRegex(ast.unparse(main.body[-1]), r"^return browser_suite\.verdict\((wall|run)\.passed, \1\.failed\)$", name)
            self.assertEqual([ast.unparse(n) for n in tree.body[-1].body], ["browser_suite.boxed()", "sys.exit(main())"], name)
        with tempfile.TemporaryDirectory() as tmp:  # nor does a picture that cannot be taken end a suite
            page = types.SimpleNamespace(is_closed=lambda: False, screenshot=lambda **_: (_ for _ in ()).throw(RuntimeError()))
            os.environ["KLEPSYDRA_FAIL_SHOTS"] = tmp
            try:
                with contextlib.redirect_stderr(io.StringIO()) as said, contextlib.redirect_stdout(io.StringIO()):
                    browser_suite.failed(types.SimpleNamespace(contexts=[types.SimpleNamespace(pages=[page])]), "x", 1)
            finally:
                del os.environ["KLEPSYDRA_FAIL_SHOTS"]
            self.assertIn("RuntimeError", said.getvalue())

    def test_a_failed_check_names_its_case_file_and_line(self):
        """GitHub's annotation lands on the check itself, and a long value keeps its end, where the cause is."""
        code = compile("def check(got):\n    failed(None, 'what', got)\n\ndef a_case(got):\n    check(got)\n\ndef helper():\n    int('x')\n\ndef raises():\n    helper()\n\n"
                       "def main():\n    try:\n        raises()\n    except ValueError:\n        check('50%\\r')\n    check('plain')\n\n"
                       "def catches():\n    try:\n        helper()\n    except ValueError:\n        check('caught')\n", "/runner/scripts/test_wall_browser.py", "exec")
        suite = {"failed": browser_suite.failed}
        exec(code, suite)
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}), contextlib.redirect_stdout(out):
            os.environ.pop("KLEPSYDRA_FAIL_SHOTS", None)
            suite["a_case"]("x" * 2000 + "\nthe cause")
            suite["main"]()
            suite["catches"]()
        said = out.getvalue().splitlines()
        self.assertEqual(said[0], "  at scripts/test_wall_browser.py:5 in a_case")
        self.assertTrue(said[1].startswith("::error file=scripts/test_wall_browser.py,line=5,title=Browser check failed in a_case::what: xxx"), said[1][:200])
        self.assertTrue(said[1].endswith("%0Athe cause"), said[1][-80:])
        self.assertLess(len(said[1]), 1100)
        self.assertEqual(said[4::2], ["  at scripts/test_wall_browser.py:18 in main", "  at scripts/test_wall_browser.py:24 in catches"], "no case raised out to main()")
        self.assertEqual(said[2:4], ["  at scripts/test_wall_browser.py:11 in raises", "::error file=scripts/test_wall_browser.py,line=11,title=Browser check failed in raises::what: 50%25%0D"], "a case that raised")

    def test_an_element_that_never_rests_says_why(self):
        """Such a failure prints and annotates what the page did; any other failure watches nothing."""
        rest = "Timeout 30000ms exceeded.\nCall log:\n  - waiting for locator(\"#gear\")\n  - attempting click action\n    - waiting for element to be visible, enabled and stable\n"
        box = [10, 20, 30, 40]

        def said(answer, got=rest):
            asked = []

            def wait_for_function(script, arg=None, polling=None, timeout=None):
                asked.append((script, arg, polling, timeout))
                if isinstance(answer, Exception):
                    raise answer
                return types.SimpleNamespace(json_value=lambda: {"first": box, "last": box, "own": False, "moved": 0, **answer})
            page = types.SimpleNamespace(url="http://wall", is_closed=lambda: False, wait_for_function=wait_for_function, wait_for_timeout=lambda ms: asked.append(ms))
            out = io.StringIO()
            with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}), contextlib.redirect_stdout(out):
                os.environ.pop("KLEPSYDRA_FAIL_SHOTS", None)
                browser_suite.failed(types.SimpleNamespace(contexts=[types.SimpleNamespace(pages=[page])]), "what", got)
            return out.getvalue(), asked
        frozen, moving, still, gone = {"frames": 0}, {"frames": 120, "moved": 119, "last": [11, 20, 30, 40]}, {"frames": 120}, {"frames": 9, "moved": 1, "last": None}
        for answer, want in ((frozen, "drew 0 frames in 2 s, and nothing is seen at rest without two"), (moving, "drew 120 frames in 2 s; #gear moved in 119 of them, from [10, 20, 30, 40] to [11,"),
                             (still, "drew 120 frames in 2 s; #gear did not move in them"), (gone, "drew 9 frames in 2 s\n"), ({**still, "own": True}, "that the case replaced"), ({"frames": 1}, "drew 1 frames in 2 s, and nothing"),
                             (ValueError("no such page"), "could not be watched: no such page")):
            out, asked = said(answer)
            self.assertIn(f"http://wall {want}" if answer is not still and "replaced" not in want else want, out)
            self.assertIn(want.strip(), out.splitlines()[-1], "the annotation says it too")
            if not isinstance(answer, Exception):
                self.assertEqual(asked, [(browser_suite.WATCH, "#gear", 100, 5000), 2000, (browser_suite.WATCHED, None, 100, 5000)])
        self.assertNotIn("nothing is seen at rest", said({**frozen, "own": True})[0], "the case's own frames are not the page's")
        unstable = rest + "      - element is not stable\n    - retrying click action\n"
        self.assertIn("moved in 119", said(moving, unstable)[0])
        self.assertIn("moved in 119", said(moving, rest.replace(", enabled", ""))[0], "a hover's words")
        for other in ('get_by_role(\"button\")', 'locator(\"#gear\").first', 'locator(\".b\")', 'locator(\"[a=\\\"b\\\"]\")'):
            out, asked = said({**frozen, "first": None, "last": None}, rest.replace('locator("#gear")', other))
            self.assertEqual(asked[0][1], None, f"{other}: no element is named that may be another one")
            self.assertIn("drew 0 frames", out)
        covered = unstable + rest.split("action\n")[1] + "    - element is visible, enabled and stable\n    - <div></div> intercepts pointer events\n"
        for got in (covered, rest + "      - element is not enabled\n", rest + "      - element is not visible\n", "[1, 2]", None):
            self.assertEqual(said(moving, got)[1], [], got)

    def test_the_page_is_watched_frame_by_frame(self):
        """The two scripts themselves, in node: frames and moves are counted, afresh each time, and the count stops."""
        js = """let due = [], x = 0; globalThis.window = globalThis;
globalThis.requestAnimationFrame = (f) => { due.push(f); };
globalThis.document = { querySelector: (s) => s === '#gear' ? { getBoundingClientRect: () => ({ x, y: 1.26, width: 2, height: 3 }) } : null };
const frames = (n, by) => { for (let i = 0; i < n; i++) { x += by; const now = due; due = []; for (const f of now) f(); } };
const watch = eval(WATCH), watched = eval(WATCHED), out = [];
watch('#gear'); frames(5, 1); out.push(watched());
watch('#gear'); frames(3, 0); out.push(watched()); frames(2, 0); out.push(due.length);
watch(null); out.push(watched()); out.push(watched() === undefined);
console.log(JSON.stringify(out));"""
        p = subprocess.run(["node", "-e", f"const WATCH = {json.dumps(browser_suite.WATCH)}, WATCHED = {json.dumps(browser_suite.WATCHED)};\n{js}"], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout), [
            {"frames": 5, "moved": 5, "first": [0, 1.3, 2, 3], "last": [5, 1.3, 2, 3], "own": True}, {"frames": 3, "moved": 0, "first": [5, 1.3, 2, 3], "last": [5, 1.3, 2, 3], "own": True}, 0,
            {"frames": 0, "moved": 0, "first": None, "last": None, "own": True}, True])

    def test_the_workflow_runs_what_the_plan_lists(self):
        """The plan step itself: a pull request gets what it reaches, all if that cannot be told; any
        other event gets all. Nothing else in the workflow, or in ci.yml's call, skips a job or a step."""
        plan, suite = WORKFLOW["jobs"]["plan"], WORKFLOW["jobs"]["suite"]
        self.assertEqual(suite["strategy"]["matrix"], {"suite": "${{ fromJSON(needs.plan.outputs.suites) }}"})
        self.assertEqual(plan["outputs"], {"suites": "${{ steps.pick.outputs.suites }}"})
        self.assertEqual((plan.get("if"), suite["if"], suite["needs"]), (None, "needs.plan.outputs.suites != '[]'", "plan"))
        conditions = {s.get("name"): s["if"] for s in plan["steps"] + suite["steps"] if "if" in s}
        cache = next(s for s in suite["steps"] if s.get("name") == "Cache cargo registry and build output")
        self.assertEqual(conditions, {cache["name"]: "matrix.suite == 'phone' || startsWith(matrix.suite, 'games ')", "Name the evidence": "failure()",
                                      "Keep the log and pictures of a failed run": "failure()"})
        # One cache for all that build the server: no key of a suite's own, and one job that saves it.
        self.assertEqual(cache["with"], {"workspaces": "src-tauri -> target", "save-if": "${{ github.ref == 'refs/heads/main' && matrix.suite == 'phone' }}"})
        call = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]["browser"]
        self.assertEqual(sorted(call), ["name", "uses"])
        step = next(s for s in plan["steps"] if s.get("id") == "pick")
        self.assertEqual((step["shell"], step["env"]), ("bash", {"EVENT": "${{ github.event_name }}"}))
        every = script("--plan").stdout
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            (t / "fleet").mkdir()
            (t / "scripts").mkdir()
            for f in ("ci-gate-browser.sh", "ci-gate-changed.sh"):
                shutil.copy(HERE / f, t / "scripts")
            for event, change, rc, want in (("pull_request", "README.md", 0, "[]\n"), ("pull_request", "src/wall.html", 0, every),
                                            ("pull_request", "README.md", 1, every), ("push", "README.md", 0, every), ("workflow_dispatch", "README.md", 0, every)):
                (t / "fleet/ci_gate.py").write_text(f"import sys\nassert sys.argv[1:] == ['changed', 'HEAD^1', 'HEAD']\nprint({change!r})\nsys.exit({rc})\n")
                (t / "out").write_text("")
                env = {k: v for k, v in os.environ.items() if k != "CI_GATE_CHANGED_FILE"}
                subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], cwd=t, check=True, capture_output=True,
                               env={**env, "EVENT": event, "RUNNER_TEMP": tmp, "GITHUB_OUTPUT": str(t / "out")})
                self.assertEqual((t / "out").read_text(), f"suites={want}", (event, change, rc))
            (t / "scripts/ci-gate-browser.sh").write_text("echo '[]'\nexit 2\n")
            (t / "out").write_text("")
            p = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], cwd=t, capture_output=True,
                               env={**env, "EVENT": "push", "RUNNER_TEMP": tmp, "GITHUB_OUTPUT": str(t / "out")})
            self.assertEqual((p.returncode, (t / "out").read_text()), (2, ""), "a plan that fails is a red step, not an empty plan")


def typed_limits(source):
    """Each place in a suite's source that sets a time limit of its own on a wait, by line. A constant named JUDGED_...
    may stand there: the test judges that time itself, and the comment on the constant's line says so. It does not see
    a loop that counts the time by hand."""
    tree, lines, found = ast.parse(source), source.splitlines(), []
    judged = {t.id for n in tree.body if isinstance(n, ast.Assign) and "  # " in lines[n.lineno - 1] for t in n.targets if isinstance(t, ast.Name) and t.id.startswith("JUDGED_")}
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        name = n.func.attr if isinstance(n.func, ast.Attribute) else ""
        limits = [k.value for k in n.keywords if k.arg == "timeout"] + (n.args if name.startswith("set_default") and name.endswith("timeout") else [])
        found += [v.lineno for v in limits if not (isinstance(v, ast.Name) and v.id in judged)]
    return sorted(found)


class TimeoutError(Exception):
    """Playwright's, by name."""


class Page:
    def __init__(self, answers):
        self.answers, self.asked, self.limit, self.viewport_size = answers, [], None, {"width": 964, "height": 1047}

    def set_default_timeout(self, ms):
        self.limit = ms

    def wait_for_function(self, expression, **how):
        self.asked.append((expression, how))
        got = self.answers.pop(0)
        if isinstance(got, Exception):
            raise got
        return types.SimpleNamespace(json_value=lambda: got)


class Waits(unittest.TestCase):
    """A wait ends as soon as its condition holds, so its limit only says when to give up: one long one for all (#1253)."""

    def test_no_wait_of_the_wall_types_a_limit_of_its_own(self):
        source = (HERE / "test_wall_browser.py").read_text()
        self.assertEqual([f"test_wall_browser.py:{n}: {source.splitlines()[n - 1].strip()[:90]}" for n in typed_limits(source)], [],
                         "leave the limit out: browser_suite.WAIT_MS holds for every wait. Where the time itself is what the test judges, name it JUDGED_... and say so on that line")

    def test_a_typed_limit_is_found(self):
        for bad in ("p.wait_for_function('x', timeout=3000)", "p.click('x', timeout=SHORT)", "p.wait_for_selector('x', timeout=3 * S)", "p.set_default_timeout(5000)",
                    "c.set_default_navigation_timeout(5000)", "JUDGED_X = 5\np.click('x', timeout=JUDGED_X)", "p.click('x', timeout=JUDGED_Y)"):
            self.assertEqual(len(typed_limits(bad)), 1, bad)
        for good in ("p.wait_for_function('x')", "p.wait_for_timeout(300)", "JUDGED_X = 5  # it must come within a second blink\np.click('x', timeout=JUDGED_X)"):
            self.assertEqual(typed_limits(good), [], good)

    def test_a_condition_is_read_in_its_parts(self):
        for expression, want in {
            "document.querySelectorAll('#a .b').length === 4": ("() => ", ["document.querySelectorAll('#a .b').length"]),
            "scrollY + document.getElementById('s').scrollTop > 0": ("() => ", ["scrollY + document.getElementById('s').scrollTop"]),
            "(n) => window.__calls.filter(([c]) => c === 'x').length >= n": ("(n) => ", ["window.__calls.filter(([c]) => c === 'x').length", "n"]),
            "!a.hidden && (b.x === 1 || c) && d.t.includes(' && ')": ("() => ", ["!a.hidden", "(b.x === 1 || c)", "d.t.includes(' && ')"]),
            "([x, y]) => at(x, y) !== null": ("([x, y]) => ", ["at(x, y)"]),
            "sel => q(sel).open": ("sel => ", ["q(sel).open"]),
            "(want) => { const s = 1; return s === want; }": ("(want) => ", []),
            "a < b || `${c === d}` == e": ("() => ", ["a", "b", "`${c === d}`", "e"]),
        }.items():
            self.assertEqual(browser_suite.sides(expression), want, expression)

    @mock.patch("time.sleep")
    def test_a_wait_that_gives_up_says_what_it_saw(self, _):
        browser_suite.forget_misses()
        self.addCleanup(browser_suite.forget_misses)
        drew = [True, {"frames": 60}]
        late = "Page.wait_for_function: Timeout 60000ms exceeded."
        page = browser_suite.patient(Page([TimeoutError(late), *drew, {"is": 5}]))
        self.assertEqual(page.limit, browser_suite.WAIT_MS)
        with self.assertRaises(TimeoutError) as gave_up:
            page.wait_for_function("rows().length === 4")
        self.assertEqual(str(gave_up.exception), f"{late} Waited for: rows().length === 4 in a window of 964x1047. Saw: 60 frames drawn in a second; rows().length = 5")
        for _, how in page.asked[1:]:
            self.assertLess(how["timeout"], browser_suite.WAIT_MS, "a page that hangs is not asked for as long again")
            self.assertEqual(how["polling"], 100, "a page that draws no frame still answers by the clock")
        # The page hangs: said, not waited for. A side that is no expression of its own is left out.
        page = browser_suite.patient(Page([TimeoutError(late), TimeoutError("x")]))
        with self.assertRaisesRegex(TimeoutError, r"Saw: the page did not answer$"):
            page.wait_for_function("a() === b()")
        page = browser_suite.patient(Page([TimeoutError(late), *drew, ValueError("SyntaxError"), {"is": "7"}]))
        with self.assertRaisesRegex(TimeoutError, r"Saw: 60 frames drawn in a second; b\(\) = 7$"):
            page.wait_for_function("a.1 === b()", arg=3)
        page = browser_suite.patient(Page([TimeoutError(late), True, {"frames": 0}, {"is": "false"}]))
        with self.assertRaisesRegex(TimeoutError, r"Saw: 0 frames drawn in a second; it = false$"):
            page.wait_for_function("(n) => { return n === 4; }", arg=3)
        # What holds is handed on as it is, and so is an error that is no time limit.
        browser_suite.forget_misses()
        page = browser_suite.patient(Page([7, ValueError("no")]))
        self.assertEqual(page.wait_for_function("x", arg=2).json_value(), 7)
        with self.assertRaisesRegex(ValueError, "^no$"):
            page.wait_for_function("x")
        self.assertEqual(page.asked, [("x", {"arg": 2}), ("x", {})])
        # Once a wait ran out, the rest of the case waits briefly: a loop that goes on after each miss would take hours.
        browser_suite.forget_misses()
        page, second = browser_suite.patient(Page([TimeoutError(late), *drew, {"is": 1}])), browser_suite.patient(Page([TimeoutError("short"), *drew, {"is": 1}, 7, 7]))
        for p, how in ((page, {}), (second, {"timeout": browser_suite.ASK_MS})):
            with self.assertRaises(TimeoutError) as gave_up:
                p.wait_for_function("x")
            self.assertEqual(p.asked[0], ("x", how))
        self.assertIn("An earlier wait of this case ran out, so this one was short.", str(gave_up.exception))
        second.wait_for_function("x", timeout=9)
        self.assertEqual(second.asked[-1], ("x", {"timeout": 9}), "a limit of the wait's own stands")
        browser_suite.forget_misses()
        second.wait_for_function("x")
        self.assertEqual(second.asked[-1], ("x", {}), "the next case has the whole limit again")

    def test_every_page_of_the_wall_has_the_limit(self):
        """A browser is launched in two places, and both hand its pages to patient(), as does each page of a context."""
        source = (HERE / "test_wall_browser.py").read_text()
        self.assertEqual(source.count(".launch("), 2, "a second browser comes from with_scrollbars()")
        second = source.split("def with_scrollbars(wall):")[1].split("\ndef ")[0]
        self.assertIn(".launch(", second)
        self.assertIn("browser_suite.patient(plain(", second)
        self.assertNotRegex(source, r"(?<!patient\()\bcontext\.new_page\(")
        self.assertIn("browser_suite.run_cases(wall, ", source)
        seen, run = [], types.SimpleNamespace(passed=0, failed=0, browser=types.SimpleNamespace(contexts=()), check=lambda *_: None)
        self.addCleanup(browser_suite.forget_misses)
        with contextlib.redirect_stdout(io.StringIO()):
            browser_suite.run_cases(run, {"misses": lambda: setattr(browser_suite, "_ran_out", True), "next": lambda: seen.append(browser_suite._ran_out)})
        self.assertEqual(seen, [False], "the next case has the whole limit again")

    def test_an_open_that_is_loaded_again_has_the_whole_limit_again(self):
        """painted() lets a wait run out when the PC's network changed under the page, and opens it anew."""
        source = (HERE / "test_wall_browser.py").read_text()
        painted = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == "painted")
        names = {"browser_suite": browser_suite, "sys": types.SimpleNamespace(stderr=io.StringIO())}
        exec(compile(ast.Module([painted], []), "painted", "exec"), names)
        browser_suite.forget_misses()
        self.addCleanup(browser_suite.forget_misses)
        page = browser_suite.patient(Page([TimeoutError("late"), True, {"frames": 60}, {"is": 0}, 7]))
        page.seen, page.reload = {"said": ["failed x: net::ERR_NETWORK_CHANGED"], "asked": [], "done": set()}, lambda: None
        self.assertEqual(names["painted"](page, "x").json_value(), 7)
        self.assertEqual(page.asked[-1], ("x", {}))


    def test_a_late_run_holds_back_every_step_and_not_only_the_clicks(self):
        """Playwright's own slow_mo delays clicks and keys alone, and most steps read the page."""
        class Page:
            url = "x"

            def evaluate(self, x):
                return x

            def click(self, sel, button="left"):
                return sel, button

            def locator(self, sel):
                return sel

            def on(self, event, f):
                return event

            def _own(self):
                return 1

        class Mouse:
            def move(self, x, y):
                return x, y

        with mock.patch("time.sleep") as sleep:
            browser_suite.late(250, Page, Mouse)
            self.assertEqual((Page().evaluate(3), Page().click("a", button="right"), Mouse().move(1, 2)), (3, ("a", "right"), (1, 2)))
            self.assertEqual(sleep.call_args_list, [mock.call(0.25)] * 3)
            sleep.reset_mock()
            self.assertEqual((Page().locator("a"), Page().on("close", 1), Page().url, Page()._own()), ("a", "close", "x", 1))
            sleep.assert_not_called()  # these send the browser nothing
        source = (HERE / "test_wall_browser.py").read_text()
        self.assertNotIn("slow_mo", source)
        self.assertRegex(source, r"browser_suite\.late\(\w+, Page, Locator, ElementHandle, Keyboard, Mouse, Touchscreen\)")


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
