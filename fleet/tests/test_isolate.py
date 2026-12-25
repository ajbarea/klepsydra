"""isolate.py and isolate.sh: what a suite can still reach. A planted "machine" stands in for the
real one, with a home, a tmux folder and a live server's socket.
Run: python3 -I fleet/tests/test_isolate.py"""

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
# Suites the shared setup does not fit, each with what closes its doors instead.
OWN_SETUP = {
    "fleet/test_finished.py": "its own home, state and roster per case",
    "fleet/test_holding.py": "its own home and state per case",
    "fleet/test_ci_gate.py": "starts from an environment built by hand",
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
        self.env = {
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "HOME": str(self.top / "real-home"),
            "TMUX_TMPDIR": str(self.live),
            "TMUX": f"{self.live}/tmux-{os.getuid()}/klepsydra,1,0",
            "REGISTRY": "/real/panes.tsv",  # what #860 inherited
            "XDG_STATE_HOME": "/real/state",
            "GIT_DIR": "/real/.git",
            "GH_TOKEN": "x",
            "KNOB": "asked for",
            "BASH_FUNC_helper%%": "() {  echo inherited; }",
        }

    def suite(self, body, *keep):
        """BODY as a shell suite would run it, after isolate."""
        text = f"""set -uo pipefail
work=$(mktemp -d {self.top}/suite.XXXX)
. {HERE}/isolate.sh; isolate "$work" {" ".join(keep)}
trap 'echo cleaned' EXIT
{body}
echo reached-the-end
"""
        return subprocess.run(
            ["bash", "-c", text], env=self.env, capture_output=True, text=True, timeout=30
        )

    def calls(self):
        f = self.bin / "calls"
        return f.read_text().splitlines() if f.exists() else []

    def test_only_kept_and_asked_for_variables_stay(self):
        out = self.suite("env; type helper", "KNOB").stdout
        got = dict(line.split("=", 1) for line in out.splitlines() if re.match(r"\w+=", line))
        self.assertEqual(got["KNOB"], "asked for")
        for name in ("REGISTRY", "XDG_STATE_HOME", "GIT_DIR", "GH_TOKEN", "TMUX"):
            self.assertNotIn(name, got)
        self.assertNotIn("inherited", out)
        for name in ("HOME", "TMUX_TMPDIR", "KLEPSYDRA_DIR", "FLEET_BRIEFING", "KLEPSYDRA_STAGE_ROOT"):
            self.assertRegex(got[name], rf"^{self.top}/suite\.")

    def test_every_default_of_lib_sh_lands_in_the_suite_folder(self):
        names = "FLEET_STATE KLEPSYDRA_DIR FLEET_LOG FLEET_HOOK_DIR FLEET_BRIEFING REGISTRY FLEET_DEFAULT_CONFIG"
        out = self.suite(f'. {ROOT}/fleet/lib.sh; for n in {names}; do echo "$n=${{!n}}"; done').stdout
        rows = [line for line in out.splitlines() if "=" in line]
        self.assertEqual(len(rows), len(names.split()), out)
        for row in rows:
            self.assertRegex(row, rf"^\w+={self.top}/suite\.")

    def test_a_call_on_the_live_server_stops_the_suite_at_once(self):
        for call in (
            "tmux -L klepsydra kill-server",  # lib.sh's default, after a dropped FLEET_SOCK
            "tmux kill-server",
            "tmux -f /dev/null -Lklepsydra kill-server",
            "env -u TMUX_TMPDIR tmux -L klepsydra kill-server",
            f"tmux -S {self.live}/tmux-{os.getuid()}/other kill-server",
            "bash -c 'tmux -L klepsydra kill-server' 2>/dev/null || true",
        ):
            with self.subTest(call):
                # env -u leaves tmux's own default, /tmp: count that as the live folder there.
                if "env -u" in call:
                    self.env.pop("TMUX_TMPDIR", None)
                r = self.suite(call)
                self.env["TMUX_TMPDIR"] = str(self.live)
                self.assertEqual(r.returncode, 143, r.stderr)
                self.assertNotIn("reached-the-end", r.stdout)
                self.assertIn("cleaned", r.stdout)
                self.assertEqual(self.calls(), [])

    def test_a_suites_own_sockets_reach_tmux(self):
        r = self.suite('tmux -L mine-$$ ls; tmux -S "$work/x.sock" ls; TMUX="$work/x.sock,1,0" tmux ls; tmux -V')
        self.assertIn("reached-the-end", r.stdout, r.stderr)
        self.assertEqual(len(self.calls()), 4)

    def test_no_folder_or_no_python_stops_the_suite(self):
        for broken in ("isolate ''", "isolate /no/such/folder", 'PATH=/nonexistent isolate "$work"'):
            with self.subTest(broken):
                r = self.suite(broken)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertNotIn("reached-the-end", r.stdout)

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
    def test_every_suite_uses_it(self):
        suites = [
            p
            for pattern in ("fleet/test_*.sh", "hooks/test_*.sh", "statusline/test_*.sh", "fleet/test_*.py")
            for p in ROOT.glob(pattern)
        ]
        self.assertGreater(len(suites), 25)
        for p in suites:
            name = str(p.relative_to(ROOT))
            used = re.search(r'^(?:\. .*/isolate\.sh"; isolate "\$\w+"|isolate\.here\()', p.read_text(), re.M)
            with self.subTest(name):
                self.assertNotEqual(bool(used), name in OWN_SETUP, "uses isolate, or stands in OWN_SETUP")


if __name__ == "__main__":
    unittest.main()
