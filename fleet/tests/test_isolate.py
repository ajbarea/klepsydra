"""isolate.py and isolate.sh: what a suite can still reach. A planted "machine" stands in for the
real one, with a home, a tmux folder and a live server's socket.
Run: python3 -I fleet/tests/test_isolate.py"""

import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
import isolate  # noqa: E402

# Suites the shared setup does not fit, each with what closes its doors instead.
OWN_SETUP = {
    "fleet/test_finished.py": "its own home, state and roster per case",
    "fleet/test_holding.py": "its own home and state per case",
    "fleet/test_guard_log.py": "starts from an environment built by hand",
    "fleet/test_whatsnew.py": "starts from an environment built by hand",
    "fleet/test_orch_cost.py": "starts nothing and writes only what it makes",
}
FAKE_TMUX = '#!/bin/sh\necho "real: $*" >>"$(dirname "$0")/calls"\n'


class Isolate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(os.path.realpath(tmp.name))
        self.bin = self.top / "bin"
        self.bin.mkdir()
        (self.bin / "tmux").write_text(FAKE_TMUX)
        (self.bin / "tmux").chmod(0o755)
        self.live = self.top / "live-tmux-folder"
        self.uid = os.getuid()
        (self.live / f"tmux-{self.uid}").mkdir(parents=True)
        (self.top / "tmp").mkdir()
        self.env = {
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "TMPDIR": str(self.top / "tmp"),
            "HOME": str(self.top / "real-home"),
            "USER": "real",
            "FLEET_HEAVY_LOCK": "/real/heavy.lock",
            "SSH_AUTH_SOCK": "/real/agent",
            "TMUX_TMPDIR": str(self.live),
            "TMUX": f"{self.live}/tmux-{os.getuid()}/klepsydra,1,0",
            "REGISTRY": "/real/panes.tsv",  # what #860 inherited
            "XDG_STATE_HOME": "/real/state",
            "GIT_DIR": "/real/.git",
            "GH_TOKEN": "x",
            "KNOB": "asked for",
            "BASH_FUNC_helper%%": "() {  echo inherited; }",
        }

    def suite(self, body, *keep, before=""):
        """BODY as a shell suite would run it, after isolate."""
        text = f"""set -uo pipefail
work=$(mktemp -d {self.top}/suite.XXXX)
{before}. {HERE}/isolate.sh && isolate "$work" {" ".join(keep)} || exit 2
trap 'echo cleaned' EXIT
{body}
echo reached-the-end
"""
        return subprocess.run(
            ["bash", "-c", text], env=self.env, capture_output=True, text=True, timeout=30
        )

    def test_a_suite_that_cannot_be_read_again_is_refused(self):
        """From a pipe or stdin, the second start would go on after isolate: on the machine's own folders."""
        sh, py = self.top / "a suite.sh", self.top / "a suite.py"
        sh.write_text(f'work=$(mktemp -d {self.top}/suite.XXXX)\n. {HERE}/isolate.sh && isolate "$work" || exit 2\necho "ran $HOME"\n')
        py.write_text(f"import os, sys\nsys.path.insert(0, {str(HERE)!r})\nimport isolate\nisolate.here()\nprint('ran', os.environ['HOME'])\n")
        for line, runs in (
            ('bash "$1"', True),
            ('bash -c ". \\"$1\\""', True),
            ('cd "${1%/*}"; bash "${1##*/}"', True),
            ('bash <"$1"', False),
            ('cat "$1" | bash', False),
            ('cat "$1" | bash -s x', False),
            ('bash <(cat "$1")', False),
            ('python3 -I "$2"', True),
            ('python3 -I -c "$(cat "$2")"', True),
            ('python3 -I <"$2"', False),
            ('python3 -I - <"$2"', False),
            ('python3 -I <(cat "$2")', False),
        ):
            with self.subTest(line):
                r = subprocess.run(["bash", "-c", line, "x", str(sh), str(py)], env=self.env, capture_output=True, text=True, timeout=30)
                self.assertEqual(r.returncode, 0 if runs else 2, r.stderr)
                self.assertRegex(r.stdout, r"^ran /.*/(suite\.|fleet-suite-)" if runs else r"^$")
                self.assertNotIn("/real", r.stdout)

    def calls(self):
        f = self.bin / "calls"
        return f.read_text().splitlines() if f.exists() else []

    def test_only_kept_and_asked_for_variables_stay(self):
        out = self.suite("env; type helper", "KNOB").stdout
        got = dict(line.split("=", 1) for line in out.splitlines() if re.match(r"\w+=", line))
        self.assertEqual(got["KNOB"], "asked for")
        self.assertEqual(got["USER"], "fleet-test")
        for name in ("REGISTRY", "XDG_STATE_HOME", "GIT_DIR", "GH_TOKEN", "TMUX", "SSH_AUTH_SOCK"):
            self.assertNotIn(name, got)
        self.assertNotIn("inherited", out)
        moved = "HOME TMUX_TMPDIR KLEPSYDRA_DIR KLEPSYDRA_STAGE_ROOT FLEET_BRIEFING FLEET_HEAVY_LOCK FLEET_WINDOWS_HOME FLEET_ANT"
        for name in moved.split():
            self.assertRegex(got[name], rf"^{self.top}/suite\.")

    def test_no_setting_of_the_fleet_is_kept(self):
        """Every variable a fleet script reads with a default of its own."""
        code = "".join(f.read_text() for f in (*ROOT.glob("fleet/*.sh"), *ROOT.glob("hooks/klepsydra-*.sh")))
        read = set(re.findall(r"\$\{([A-Z][A-Z0-9_]*):?-", code))
        self.assertIn("FLEET_STATE", read)
        self.assertGreater(len(read), 50)
        ours = {n for n in read if n.startswith(("FLEET_", "KLEPSYDRA_", "KERYX_", "GH_", "GIT_", "XDG_", "CLAUDE"))}
        self.assertEqual(ours & isolate.KEEP, {"FLEET_HEAVY_HELD"})

    def test_a_callers_variable_of_a_suites_own_name_does_no_harm(self):
        self.env |= {"work": "/real/work", "mine": "/real/mine"}
        r = self.suite('echo "[$work]"; env')
        self.assertIn(f"[{self.top}/suite.", r.stdout, r.stderr)
        self.assertNotIn("/real/", r.stdout)

    def test_every_default_of_lib_sh_lands_in_the_suite_folder(self):
        names = "FLEET_STATE KLEPSYDRA_DIR FLEET_LOG FLEET_HOOK_DIR FLEET_BRIEFING REGISTRY FLEET_DEFAULT_CONFIG"
        out = self.suite(f'. {ROOT}/fleet/lib.sh; for n in {names}; do echo "$n=${{!n}}"; done').stdout
        rows = [line for line in out.splitlines() if "=" in line]
        self.assertEqual(len(rows), len(names.split()), out)
        for row in rows:
            self.assertRegex(row, rf"^\w+={self.top}/suite\.")

    # What each script makes of its folders, printed: lib.sh first, then the three Python files.
    FOLDERS = f"""
bash -c '. {ROOT}/fleet/lib.sh; printf "%s\\n" "$KLEPSYDRA_DIR" "$FLEET_BRIEFING"'
python3 -I -c 'import sys; sys.path.insert(0, "{ROOT}/fleet"); import ci_watch, trace, prune_shots
print(ci_watch.KLEPSYDRA_DIR, ci_watch.BRIEFING, trace.KDIR, prune_shots.REPO, sep="\\n")'
"""

    def folders(self, before):
        r = self.suite(before + self.FOLDERS)
        return [line for line in r.stdout.splitlines() if line.startswith("/")], r.stderr

    def test_code_that_loses_a_windows_folder_stays_in_the_suites(self):
        """#1118: no home folder moves these two paths."""
        for lose in ("unset KLEPSYDRA_DIR FLEET_BRIEFING", "export KLEPSYDRA_DIR= FLEET_BRIEFING="):
            with self.subTest(lose):
                got, err = self.folders(lose)
                self.assertEqual(len(got), 6, err)
                for path in got:
                    self.assertRegex(path, rf"^{self.top}/suite\..*/windows/")

    def test_the_fleet_itself_keeps_its_two_paths(self):
        """It never sets FLEET_WINDOWS_HOME. Only printed here, never opened."""
        home = "/mnt/c/Users/ajbar"
        app, briefing = f"{home}/AppData/Local/dev.ajsoftworks.klepsydra", f"{home}/fleet-briefing"
        got, err = self.folders("unset KLEPSYDRA_DIR FLEET_BRIEFING FLEET_WINDOWS_HOME")
        self.assertEqual(got, [app, briefing, app, briefing, app, briefing], err)

    def test_a_call_outside_the_suites_folder_stops_it_at_once(self):
        live = f"{self.live}/tmux-{self.uid}"
        for call in (
            "tmux -L klepsydra kill-server",  # lib.sh's default, after a dropped FLEET_SOCK
            "tmux kill-server",
            "tmux -f /dev/null -Lklepsydra kill-server",
            'TMUX="$work/x.sock,1,0" tmux -uL klepsydra kill-server',
            "env -u TMUX_TMPDIR tmux -L mine kill-server",
            'TMUX_TMPDIR="$work/gone" tmux -L mine kill-server',  # tmux then uses /tmp
            f"TMUX_TMPDIR={self.live} tmux -L mine kill-server",
            f"tmux -S {live}/other kill-server",
            f"tmux -S /tmp//tmux-{self.uid}/klepsydra kill-server",
            f"cd {self.live}; tmux -S tmux-{self.uid}/klepsydra kill-server",
            f'tmux -S "$work/../../{self.live.name}/tmux-{self.uid}/klepsydra" kill-server',
            f'ln -s {live} "$work/way"; tmux -S "$work/way/klepsydra" kill-server',
            f'ln -s {live}/klepsydra "$work/s"; tmux -S "$work/s" kill-server',
            f'ln -s {live}/klepsydra "$TMUX_TMPDIR/tmux-{self.uid}/s"; tmux -L s kill-server',
            "tmux -L ../klepsydra kill-server",
            f"TMUX={live}/klepsydra,1,0 tmux kill-server",
            "tmux -Z kill-server",
            "bash -c 'tmux -L klepsydra kill-server' 2>/dev/null || true",
        ):
            with self.subTest(call):
                r = self.suite(call)
                self.assertEqual(r.returncode, 143, r.stderr)
                self.assertNotIn("reached-the-end", r.stdout)
                self.assertIn("cleaned", r.stdout)
                self.assertEqual(self.calls(), [])

    def test_a_suites_own_sockets_reach_tmux(self):
        own = (
            "tmux -L mine-$$ ls",
            "tmux -f klepsydra.conf -L mine ls",
            "tmux -2uLmine new-session -L klepsydra",
            'tmux -S "$work/x.sock" ls',
            'cd "$work"; tmux -S x.sock ls',
            'TMUX="$work/x.sock,1,0" tmux ls',
            'mkdir "$work/b"; TMUX_TMPDIR="$work/b" tmux -L mine ls',
            "tmux -V",
        )
        r = self.suite("; ".join(own))
        self.assertIn("reached-the-end", r.stdout, r.stderr)
        self.assertEqual(len(self.calls()), len(own))
        self.assertIn("real: -L mine-", self.calls()[0])

    def test_tmux_can_make_no_server_of_the_live_name_in_the_suites_folder(self):
        r = self.suite(f'cd "$TMUX_TMPDIR/tmux-{self.uid}" && [ -d default ] && [ -d klepsydra ] || exit 9')
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_process_that_outlives_the_suite_still_meets_the_front(self):
        late = "(sleep 1; tmux -L klepsydra kill-server; echo rc=$? >{0}/late) >/dev/null 2>&1 &"
        r = self.suite(late.format(self.top) + ' rm -rf "${work:?}"')
        self.assertEqual(r.returncode, 0, r.stderr)
        for _ in range(100):
            if (self.top / "late").exists() and (self.top / "late").read_text():
                break
            time.sleep(0.1)
        self.assertEqual((self.top / "late").read_text(), "rc=97\n")
        self.assertEqual(self.calls(), [])

    def box(self):
        """As if the suite ran in a box already, whose folder this test removes."""
        folder = self.top / "box"
        folder.mkdir()
        (folder / ".test-box").write_text("x")
        self.env["TEST_BOX"] = str(folder)

    def test_a_front_never_stops_a_process_that_took_the_suites_number(self):
        self.box()
        r = self.suite("command -v tmux; echo pid=$$")
        front, pid = Path(r.stdout.splitlines()[0]), re.search(r"pid=(\d+)", r.stdout)[1]
        other = subprocess.Popen(["sleep", "30"])
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        text = front.read_text()
        self.assertIn(f"kill -TERM {pid}\n", text)
        front.write_text(text.replace(pid, str(other.pid)))
        done = subprocess.run([front, "-L", "klepsydra", "ls"], env=self.env, capture_output=True)
        self.assertEqual(done.returncode, 97)
        time.sleep(0.2)
        self.assertIsNone(other.poll())

    def test_a_suite_in_a_suite_reaches_only_its_own_sockets(self):
        inner = f"""in=$(mktemp -d); . {HERE}/isolate.sh && isolate "$in" || exit 2; {{0}}; echo inner-end"""
        for call, ends in (("tmux -L mine ls", True), ('tmux -S "$OUTER/x" ls', False)):
            with self.subTest(call):
                body = inner.format(call.replace("$OUTER", str(self.top / "tmp")))
                r = self.suite(f"bash -c '{body}'")
                self.assertEqual("inner-end" in r.stdout, ends, r.stderr)
        self.assertEqual(self.calls(), ["real: -L mine ls"])

    def test_a_suite_leaves_nothing_however_it_ends(self):
        """Its folder, its tmux front, what it made beside them and what it started: test_box.py has the rest."""
        started = 'mktemp -d; sleep 300 & echo pid=$!; '
        for end in ("exit 0", "exit 1", "kill -TERM $$", "kill -KILL $$", "tmux -L klepsydra ls"):
            with self.subTest(end):
                r = self.suite(started + end)
                pid = re.search(r"pid=(\d+)", r.stdout)[1]
                self.assertEqual(sorted(p.name for p in (self.top / "tmp").iterdir()), [], r.stderr)
                self.assertFalse(Path(f"/proc/{pid}").exists(), end)

    def test_a_suite_that_wrote_before_isolate_is_stopped_and_loses_nothing(self):
        r = self.suite("", before='echo mine >"$work/early"; ')
        self.assertEqual((r.returncode, "before anything is written" in r.stderr), (2, True), r.stderr)
        self.assertEqual([p.read_text() for p in self.top.glob("suite.*/early")], ["mine\n"])

    def test_no_folder_or_no_python_stops_the_suite(self):
        for broken in ("isolate ''", "isolate /no/such/folder", 'PATH=/nonexistent isolate "$work"'):
            with self.subTest(broken):
                r = self.suite(broken)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertNotIn("reached-the-end", r.stdout)
        (self.bin / "python3").write_text("#!/bin/sh\n")  # says nothing, and that it went well
        (self.bin / "python3").chmod(0o755)
        self.assertEqual(self.suite("").returncode, 2)
        self.box()
        self.assertEqual(self.suite("").returncode, 2)

    def test_a_python_suite_gets_the_same(self):
        code = f"""
import os, subprocess, sys
sys.path.insert(0, {str(HERE)!r})
import isolate
top = isolate.here("KNOB")
assert "REGISTRY" not in os.environ and "GIT_DIR" not in os.environ
assert os.environ["KNOB"] == "asked for"
assert os.path.expanduser("~") == str(top / "home")
subprocess.run(["tmux", "-L", "klepsydra", "kill-server"])
print("reached-the-end")
"""
        r = subprocess.run(
            [sys.executable, "-I", "-c", code], env=self.env, capture_output=True, text=True, timeout=30
        )
        self.assertEqual(r.returncode, -15, r.stderr)
        self.assertNotIn("reached-the-end", r.stdout)
        self.assertEqual(self.calls(), [])


class EverySuite(unittest.TestCase):
    def test_a_copy_of_isolate_has_the_box_beside_it(self):
        """A mutation run copies a suite with the files it names; isolate.sh and isolate.py start box.py."""
        texts = {
            str(p.relative_to(ROOT)): p.read_text()
            for folder in ("fleet", "hooks", "scripts", "statusline")
            for p in ROOT.glob(f"{folder}/**/*test*")
            if p.suffix in (".sh", ".py") and p != Path(__file__).resolve()
        }
        naming = {name for name, text in texts.items() if re.search(r"""["']tests/isolate\.(sh|py)["']""", text)}
        self.assertIn("fleet/test_keepalive.sh", naming)
        self.assertEqual([name for name in naming if not re.search(r"""["']tests/box\.py["']""", texts[name])], [])

    # Not looked at here: fleet/guard/ (commands as text), fleet/root/ and scripts/.
    def test_every_suite_uses_it(self):
        suites = [
            p
            for pattern in ("fleet/test_*.sh", "hooks/test_*.sh", "statusline/test_*.sh", "fleet/test_*.py")
            for p in ROOT.glob(pattern)
        ]
        self.assertGreater(len(suites), 25)
        for p in suites:
            name = str(p.relative_to(ROOT))
            text = p.read_text()
            used = re.search(r'^(?:\. "\$.*/isolate\.sh" && isolate "\$\w+".* \|\| exit 2 #|isolate\.here\()', text, re.M)
            with self.subTest(name):
                self.assertNotEqual(bool(used), name in OWN_SETUP, "uses isolate, or stands in OWN_SETUP")
                if used:  # before that line, nothing at the top level starts anything of the fleet's
                    before = text[: used.start()].splitlines()
                    self.assertEqual([w for w in before if re.match(r"(tmux|bash|t|fleet|cd) ", w)], [])
                    # isolate starts the suite again in a box, so all that ran before it runs twice, and its traps never.
                    made = [w for w in before if re.search(r"^\s*[^#]*(\bmktemp\b|\bcoproc\b|[^&>]&\s*$)", w)]
                    self.assertLessEqual(len(made), 1, made)

    def test_every_shell_suite_keeps_its_logs_before_it_removes_them(self):
        """In CI a failed suite's logs are uploaded (ci_step.py), so its cleanup copies them first."""
        suites = {str(p.relative_to(ROOT)): p.read_text() for folder in ("fleet", "hooks", "statusline") for p in ROOT.glob(f"{folder}/test_*.sh")}
        using = {name: text for name, text in suites.items() if re.search(r'isolate\.sh" && isolate "', text)}
        self.assertGreater(len(using), 20)
        for name, text in using.items():
            with self.subTest(name):
                work = re.search(r'isolate\.sh" && isolate "\$(\w+)"', text)[1]
                removed = re.findall(rf"""(?m)^(.*)\brm -rf (?:-- )?"\$(?:{work}|\{{{work}:\?\}})"(?=[ ;'}}]|$)""", text)
                self.assertTrue(removed)
                self.assertEqual([line for line in removed if not line.endswith("keep_logs; ")], [])

    def test_a_script_that_does_more_before_it_enters_the_box_first(self):
        users = [p for p in (ROOT / "docs").rglob("*.sh") if "tests/isolate.sh" in p.read_text()]
        self.assertTrue(users)
        for p in users:
            text = p.read_text()
            box = re.search(r'^\[\[ -f \$\{TEST_BOX:-/nowhere\}/\.test-box \]\] \|\| exec python3 -I "\$repo/fleet/tests/box\.py" ', text, re.M)
            self.assertTrue(box, p)
            self.assertNotRegex(text[: box.start()], r"(?m)^[^#]*(\bmktemp\b|\bcoproc\b|powershell)", p)


if __name__ == "__main__":
    unittest.main()
