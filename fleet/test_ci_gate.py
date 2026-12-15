"""Tests for ci_gate.py (#739) on real git repos, a bare remote and a stub gh.

    python3 -I fleet/test_ci_gate.py            the suite
    python3 -I fleet/test_ci_gate.py --mutate   each guard in ci_gate.py flipped in turn must turn a case red
"""

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
GATE = Path(os.environ.get("CI_GATE_SRC", HERE / "ci_gate.py")).resolve()
ZERO = "0" * 40
MANIFEST_NAME = "ci-gate.toml"

STUB_GH = r'''#!/usr/bin/env python3
import json, os, sys, time
d = os.environ["STUB_DIR"]
with open(os.path.join(d, "calls.log"), "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\n")
if os.path.exists(os.path.join(d, "sleep")):
    time.sleep(float(open(os.path.join(d, "sleep")).read()))
if os.path.exists(os.path.join(d, "fail")):
    sys.stderr.write(open(os.path.join(d, "fail")).read())
    sys.exit(1)
a = sys.argv[1:]
if a[:2] == ["run", "list"]:
    p = os.path.join(d, "runs.json")
    print(open(p).read() if os.path.exists(p) else "[]")
elif a[:2] == ["run", "view"]:
    p = os.path.join(d, "jobs-%s.json" % a[2])
    print(open(p).read() if os.path.exists(p) else '{"jobs": []}')
elif a[:2] == ["pr", "list"]:
    p = os.path.join(d, "prs.json")
    print(open(p).read() if os.path.exists(p) and "--state" in a and "merged" in a else "[]")
else:
    sys.stderr.write("stub gh: no answer for %s\n" % a)
    sys.exit(1)
'''

WORKFLOW = """\
name: CI
on:
  pull_request:
  push:
    branches: [main]
concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Unit tests
        run: bash check.sh
      - name: Docs lint
        run: bash docs.sh
"""

MANIFEST = """\
setup_uses = ["actions/checkout"]

[[check]]
id = "unit"
class = "tests"
ci = ["ci.yml/test/Unit tests"]
paths = ["src/**", "check.sh"]
run = "bash check.sh"

[[check]]
id = "docs"
class = "lint"
ci = ["ci.yml/test/Docs lint"]
paths = ["docs/**"]
run = "bash docs.sh"
"""


def sh(*args, cwd=None, env=None, check=True, inp=None):
    p = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, input=inp)
    if check and p.returncode != 0:
        raise AssertionError(f"{args} failed ({p.returncode}): {p.stdout}{p.stderr}")
    return p


class Gate(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ci-gate-test."))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.stub = self.tmp / "stub"
        self.stub.mkdir()
        bindir = self.tmp / "bin"
        bindir.mkdir()
        (bindir / "gh").write_text(STUB_GH)
        (bindir / "gh").chmod(0o755)
        home = self.tmp / "home"
        home.mkdir()
        self.env = {
            "PATH": f"{bindir}:{os.environ['PATH']}",
            "HOME": str(home),
            "STUB_DIR": str(self.stub),
            "FLEET_GH": str(bindir / "gh"),
            "FLEET_STATE": str(self.tmp / "state"),
            "FLEET_LOG": str(self.tmp / "fleet.log"),
            "FLEET_CI_GATE_PATH": str(GATE),
            "FLEET_CI_GATE_TIMEOUT": "5",
            "FLEET_HEAVY_HELD": "1",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
        }
        self.remote = self.tmp / "remote.git"
        sh("git", "init", "-q", "--bare", "-b", "main", str(self.remote), env=self.env)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", "https://github.com/acme/widget.git")
        self.git("config", f"url.{self.remote}.insteadOf", "https://github.com/acme/widget.git")
        self.write(".github/workflows/ci.yml", WORKFLOW)
        self.write("ci-gate.toml", MANIFEST)
        self.write("check.sh", 'test "$(cat src/state 2>/dev/null)" != bad\n')
        self.write("docs.sh", "true\n")
        self.write("src/state", "good\n")
        self.write("docs/a.md", "a\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.git("push", "-q", "origin", "main")  # no hook yet
        self.git("fetch", "-q", "origin")
        self.gate("install", str(self.repo))
        self.git("checkout", "-qb", "feat")

    # helpers
    def git(self, *a, check=True, env=None):
        return sh("git", *a, cwd=self.repo, env=env or self.env, check=check).stdout.strip()

    def write(self, rel, text):
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def gate(self, *a, cwd=None, check=True, inp=None):
        return sh(sys.executable, "-I", str(GATE), *a, cwd=cwd or self.repo, env=self.env, check=check, inp=inp)

    def commit(self, rel="src/x.txt", text="x\n", msg="change"):
        self.write(rel, text)
        self.git("add", "-A")
        self.git("commit", "-qm", msg)
        return self.git("rev-parse", "HEAD")

    def push(self, *a, env=None):
        return sh("git", "push", "origin", *(a or ("HEAD:feat",)), cwd=self.repo, env=env or self.env, check=False)

    def remote_sha(self, branch="feat"):
        p = sh("git", "rev-parse", f"refs/heads/{branch}", cwd=self.remote, env=self.env, check=False)
        return p.stdout.strip() if p.returncode == 0 else None

    def runs(self, *runs):
        """Runs gh lists; each is a pull request run of workflow CI unless it says otherwise."""
        (self.stub / "runs.json").write_text(json.dumps([{"event": "pull_request", "workflowName": "CI", **r} for r in runs]))

    def calls(self):
        p = self.stub / "calls.log"
        return p.read_text() if p.exists() else ""

    def published(self):
        """Stamp and push feat, so the remote has a head with CI on it."""
        sha = self.commit()
        self.gate("run")
        p = self.push()
        self.assertEqual(p.returncode, 0, p.stderr)
        return sha

    # --- the stamp ---------------------------------------------------------------------
    def test_unstamped_push_refused(self):
        sha = self.commit()
        p = self.push()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn('refused: push to "feat"', p.stderr)
        self.assertIn("make pre-push has not run", p.stderr)
        self.assertIn(sha[:12], p.stderr)
        self.assertNotIn("--no-verify", p.stderr)
        self.assertIsNone(self.remote_sha())

    def test_stamped_push_accepted(self):
        sha = self.commit()
        out = self.gate("run").stdout
        self.assertIn("stamped", out)
        p = self.push()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.remote_sha(), sha)

    def test_amended_commit_with_new_content_refused(self):
        self.commit()
        self.gate("run")
        self.write("src/x.txt", "changed after the gate\n")
        self.git("commit", "-qa", "--amend", "--no-edit")
        p = self.push()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("make pre-push has not run", p.stderr)
        self.assertIsNone(self.remote_sha())

    def test_amended_message_keeps_the_tree_and_its_stamp(self):
        self.commit()
        self.gate("run")
        self.git("commit", "-q", "--amend", "-m", "reworded")
        p = self.push()
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_agy_style_push_without_claude_hooks_refused(self):
        self.commit()
        bare = {k: v for k, v in self.env.items() if k in ("PATH", "HOME", "GIT_CONFIG_NOSYSTEM")}
        p = self.push(env=bare)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("make pre-push has not run", p.stderr)
        self.assertIsNone(self.remote_sha())

    def test_failed_check_names_check_and_rerun(self):
        self.commit("src/state", "bad\n")
        r = self.gate("run", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("FAILED", r.stderr)
        self.assertIn("unit (tests): rerun with: bash check.sh", r.stderr)
        p = self.push()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("make pre-push failed", p.stderr)
        self.assertIn("unit (tests), rerun with: bash check.sh", p.stderr)

    def test_one_failure_does_not_hide_the_next(self):
        self.write("docs.sh", "exit 3\n")
        self.git("commit", "-qam", "docs gate red")
        self.commit("src/state", "bad\n")
        self.commit("docs/b.md", "b\n")
        r = self.gate("run", check=False)
        self.assertIn("- unit (tests)", r.stderr)
        self.assertIn("- docs (lint)", r.stderr)

    def test_worktree_changed_during_run_leaves_no_stamp(self):
        self.write("check.sh", "echo late >> src/late.txt\n")
        self.git("commit", "-qam", "a check that writes")
        r = self.gate("run", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("changed while the checks ran", r.stderr)
        (self.repo / "src/late.txt").unlink()
        p = self.push()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("did not stamp", p.stderr)

    def test_untracked_files_stop_the_run(self):
        self.commit()
        self.write("src/extra.txt", "untracked\n")
        r = self.gate("run", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("untracked files (src/extra.txt)", r.stderr)
        self.assertIn("git add them", r.stderr)
        self.assertFalse((self.repo / ".git/ci-gate/trees").exists())

    def test_staged_file_is_part_of_the_stamped_tree(self):
        self.commit()
        self.write("src/extra.txt", "not committed\n")
        self.git("add", "src/extra.txt")
        out = self.gate("run").stdout
        self.assertIn("not committed yet", out)
        p = self.push()
        self.assertNotEqual(p.returncode, 0, "the pushed commit lacks the file the gate saw")
        self.git("add", "-A")
        self.git("commit", "-qm", "add the file")
        p = self.push()
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_unreached_check_skipped_and_reruns_cached(self):
        self.write("docs.sh", "exit 3\n")  # red, but only docs/ reaches it
        self.git("commit", "-qam", "docs red")
        self.git("push", "-q", "--no-verify", "origin", "HEAD:main")  # test setup only: move base
        self.git("fetch", "-q", "origin")
        self.commit("src/y.txt", "y\n")
        out = self.gate("run").stdout
        self.assertIn("1 run, 0 passed before, 1 not reached", out)
        self.commit("docs-free.txt", "z\n")
        out = self.gate("run").stdout
        self.assertIn("0 run, 1 passed before", out)

    def test_a_pass_on_a_moving_tree_is_not_cached(self):
        self.write("check.sh", 'test "$(cat src/state 2>/dev/null)" != bad\n[ -e src/late.txt ] || echo late > src/late.txt\n')
        self.git("commit", "-qam", "a check that writes once")
        self.assertEqual(self.gate("run", check=False).returncode, 1)
        (self.repo / "src/late.txt").unlink()
        out = self.gate("run", check=False).stdout
        self.assertIn("unit (tests): bash check.sh", out)
        self.assertNotIn("passed before on these files", out)

    def test_a_run_stopped_midway_resumes_past_its_passes(self):
        m = MANIFEST + textwrap.dedent("""
            [[check]]
            id = "stop"
            class = "tests"
            ci = ["ci.yml/test/Stop"]
            paths = ["**"]
            run = 'if [ ! -e "$HOME/stopped" ]; then touch "$HOME/stopped"; kill -KILL $PPID; fi'
            """)
        self.write("ci-gate.toml", m)
        self.write(".github/workflows/ci.yml", WORKFLOW + "      - name: Stop\n        run: true\n")
        self.write("src/z.txt", "z\n")  # reaches unit, which runs before stop
        self.git("add", "-A")
        self.git("commit", "-qm", "a check that stops the gate once")
        self.assertNotEqual(self.gate("run", check=False).returncode, 0)
        out = self.gate("run").stdout
        self.assertIn("unit (tests): passed before on these files", out)
        self.assertIn("1 run, 1 passed before", out)

    def test_no_cache_reaches_the_checks(self):
        m = MANIFEST + textwrap.dedent("""
            [[check]]
            id = "nc"
            class = "tests"
            ci = ["ci.yml/test/NC"]
            paths = ["**"]
            run = 'echo "[${CI_GATE_NO_CACHE:-}]" > "$HOME/nc.out"'
            """)
        self.write("ci-gate.toml", m)
        self.write(".github/workflows/ci.yml", WORKFLOW + "      - name: NC\n        run: true\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "nc")
        self.gate("run")
        self.assertEqual((self.tmp / "home/nc.out").read_text(), "[]\n")
        self.gate("run", "--no-cache")
        self.assertEqual((self.tmp / "home/nc.out").read_text(), "[1]\n")

    def test_checks_see_every_changed_file_deletions_included(self):
        m = MANIFEST + textwrap.dedent("""
            [[check]]
            id = "all"
            class = "tests"
            ci = ["ci.yml/test/All"]
            paths = ["**"]
            run = 'cp "$CI_GATE_CHANGED_FILE" "$HOME/changed.out"'
            """)
        self.write("ci-gate.toml", m)
        self.write(".github/workflows/ci.yml", WORKFLOW + "      - name: All\n        run: true\n")
        self.git("rm", "-q", "docs/a.md")
        self.commit()
        self.gate("run")
        got = (self.tmp / "home/changed.out").read_text().split()
        self.assertIn("docs/a.md", got)
        self.assertIn("src/x.txt", got)

    def test_a_changed_list_past_one_environment_string_reaches_the_checks(self):
        """The list goes in a file: as one environment string it would stop every check from
        starting past 128 KiB (#758)."""
        m = MANIFEST + textwrap.dedent("""
            [[check]]
            id = "all"
            class = "tests"
            ci = ["ci.yml/test/All"]
            paths = ["**"]
            run = 'wc -l < "$CI_GATE_CHANGED_FILE" > "$HOME/count.out"'
            """)
        self.write("ci-gate.toml", m)
        self.write(".github/workflows/ci.yml", WORKFLOW + "      - name: All\n        run: true\n")
        many = self.tmp / "repo" / "docs" / "many"
        many.mkdir(parents=True)
        for i in range(9000):
            (many / f"a-long-enough-file-name-{i:05}.md").write_text("x\n")
        self.commit()
        self.gate("run")
        self.assertGreaterEqual(int((self.tmp / "home/count.out").read_text()), 9000)

    def test_missing_tool_fails_the_check(self):
        m = MANIFEST.replace('run = "bash check.sh"', 'run = "bash check.sh"\nrequires = ["no-such-tool-739"]')
        self.write("ci-gate.toml", m)
        self.commit()
        r = self.gate("run", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("needs no-such-tool-739 on PATH", r.stdout)

    def test_deletion_and_tags_need_no_stamp(self):
        self.published()
        p = self.push(":feat")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.git("tag", "v1")
        p = self.push("v1")
        self.assertEqual(p.returncode, 0, p.stderr)

    def drop_gate(self):
        """A commit outside the gate: no manifest, and no base on origin that has one."""
        self.git("rm", "-q", "ci-gate.toml")
        self.git("commit", "-qm", "no gate")
        self.git("update-ref", "-d", "refs/remotes/origin/main")

    def test_commit_without_manifest_is_outside_the_gate(self):
        """Outside the gate when its base lacks the manifest too; a commit that drops the
        manifest its base carries is refused (CI's parity step would fail on it)."""
        self.git("rm", "-q", "ci-gate.toml")
        self.git("commit", "-qm", "no gate")
        p = self.push()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("drops ci-gate.toml, which its base carries", p.stderr)
        # A push to the remote's URL reads origin's base.
        url = self.git("config", "--get", "remote.origin.url").strip()
        p = sh("git", "push", url, "HEAD:feat", cwd=self.repo, env=self.env, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("drops ci-gate.toml", p.stderr)
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        p = self.push()
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_linked_worktree_is_gated(self):
        wt = self.tmp / "wt"
        self.git("worktree", "add", "-q", "-b", "side", str(wt))
        (wt / "src/w.txt").write_text("w\n")
        sh("git", "add", "-A", cwd=wt, env=self.env)
        sh("git", "commit", "-qm", "w", cwd=wt, env=self.env)
        p = sh("git", "push", "origin", "HEAD:side", cwd=wt, env=self.env, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("make pre-push has not run", p.stderr)
        self.gate("run", cwd=wt)
        p = sh("git", "push", "origin", "HEAD:side", cwd=wt, env=self.env, check=False)
        self.assertEqual(p.returncode, 0, p.stderr)

    def own_hook_block(self, repo=None):
        """The block install's refusal names for a repo's own hook."""
        r = self.gate("install", str(repo or self.repo), check=False)
        self.assertEqual(r.returncode, 1)
        return r.stderr.split("as it is:\n", 1)[1].rstrip("\n")

    def test_repo_own_pre_push_is_never_moved_and_runs_the_block(self):
        hooks = Path(self.git("rev-parse", "--path-format=absolute", "--git-common-dir")) / "hooks"
        own = "#!/bin/sh\nwhile read -r l; do echo seen:$l >&2; done\nexit 7\n"
        (hooks / "pre-push").write_text(own)
        (hooks / "pre-push").chmod(0o755)
        block = self.own_hook_block()
        self.assertEqual((hooks / "pre-push").read_text(), own)
        self.assertIn("neither is the gate's", self.doctor_problem(self.repo) or "")
        for bad in ("\n".join("# " + x for x in block.splitlines()),
                    block.replace('"$ci_gate_w" "$@" || exit 1', '"$ci_gate_w" "$@" </dev/null || exit 1'),
                    block.replace(" || exit 1", "")):
            (hooks / "pre-push").write_text("#!/bin/sh\n" + bad + "\n" + own.split("\n", 1)[1])
            self.assertIn("neither is the gate's", self.doctor_problem(self.repo) or "", bad)
        rest = own.split("\n", 1)[1]
        # where git would never reach it, or would skip it, the block counts for nothing
        for bad in (rest + block + "\n",                       # after a stdin reader and an exit
                    "exit 0\n" + block + "\n",                 # after an exit
                    "if false; then\n" + block + "\nfi\n"):  # inside a branch never taken
            (hooks / "pre-push").write_text("#!/bin/sh\n" + bad)
            self.assertIn("opens with its block", self.doctor_problem(self.repo) or "", bad)
        (hooks / "pre-push").write_text("#!/bin/sh\n" + block + "\n" + rest)
        self.assertIsNone(self.doctor_problem(self.repo))
        (hooks / "pre-push").chmod(0o644)
        self.assertIn("not executable", self.doctor_problem(self.repo) or "")
        (hooks / "pre-push").chmod(0o755)
        wrapper = Path(self.git("rev-parse", "--path-format=absolute", "--git-common-dir")) / "ci-gate/pre-push"
        wrapper.chmod(0o644)
        self.assertIn("missing or not executable", self.doctor_problem(self.repo) or "")
        wrapper.chmod(0o755)
        sha = self.commit()
        p = self.push()
        self.assertIn("make pre-push has not run", p.stderr)
        self.assertNotIn("seen:", p.stderr)
        self.gate("run")
        p = self.push()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn(f"seen:HEAD {sha} refs/heads/feat {ZERO}", p.stderr)  # git's stdin, handed on

    def test_the_block_in_a_path_with_spaces_and_a_clone_without_the_gate(self):
        sp = self.tmp / "my repo"
        sh("git", "clone", "-q", str(self.remote), str(sp), env=self.env)
        sh("git", "remote", "set-url", "origin", "https://github.com/acme/widget.git", cwd=sp, env=self.env)
        sh("git", "config", f"url.{self.remote}.insteadOf", "https://github.com/acme/widget.git", cwd=sp, env=self.env)
        hook = sp / ".git/hooks/pre-push"
        hook.write_text("#!/bin/sh\necho own >&2\n")
        hook.chmod(0o755)
        block = self.own_hook_block(sp)
        hook.write_text("#!/bin/sh\n" + block + "\necho own-ran >&2\n")
        (sp / "src/s.txt").write_text("s\n")
        sh("git", "add", "-A", cwd=sp, env=self.env)
        sh("git", "commit", "-qm", "s", cwd=sp, env=self.env)
        p = sh("git", "push", "origin", "HEAD:spaced", cwd=sp, env=self.env, check=False)
        self.assertIn("make pre-push has not run", p.stderr)
        shutil.rmtree(sp / ".git/ci-gate")  # a clone where the gate was never installed
        p = sh("git", "push", "origin", "HEAD:spaced", cwd=sp, env=self.env, check=False)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("own-ran", p.stderr)

    def test_the_block_hands_on_stdin_byte_for_byte_under_dash_and_bash(self):
        block = self.own_hook_block_text()
        wrapper = Path(self.git("rev-parse", "--path-format=absolute", "--git-common-dir")) / "ci-gate/pre-push"
        real = wrapper.read_text()
        self.addCleanup(wrapper.write_text, real)
        out = self.tmp / "seen"
        wrapper.write_text(f"#!/bin/sh\ncat > {shlex.quote(str(out))}.wrapper\n")
        hook = self.tmp / "h.sh"
        hook.write_text(block + f"\ncat > {shlex.quote(str(out))}\n")
        z = "0" * 40
        cases = ["", f"HEAD {z} refs/heads/a {z}\n",
                 f"$(id) `id` \\x {z} refs/heads/a {z}\nCI_GATE_REFS {z} refs/heads/b {z}\n",
                 f"x\t\u2028 {z} refs/heads/c {z}\n" * 3]
        for sh_ in ("sh", "bash"):
            for c in cases:
                out.unlink(missing_ok=True)
                p = subprocess.run([sh_, str(hook)], cwd=self.repo, input=c.encode(), capture_output=True)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertEqual(out.read_bytes(), c.encode(), (sh_, c))

    def own_hook_block_text(self):
        hooks = Path(self.git("rev-parse", "--path-format=absolute", "--git-common-dir")) / "hooks"
        mine = (hooks / "pre-push").read_text()
        (hooks / "pre-push").write_text("#!/bin/sh\nexit 0\n")
        try:
            return self.own_hook_block()
        finally:
            (hooks / "pre-push").write_text(mine)

    def test_a_branch_name_with_a_line_separator_is_gated(self):
        self.commit()
        for name in ("feat\u2028x", "feat\u2029x", "feat\u0085x"):
            p = self.push(f"HEAD:refs/heads/{name}")
            self.assertNotEqual(p.returncode, 0, name)
            self.assertIn("make pre-push has not run", p.stderr)

    def test_hook_refuses_lines_it_cannot_read_and_a_disagreement(self):
        r = self.gate("hook", "origin", "u", inp="garbage-line\n", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("does not read as git's pre-push format", r.stderr)
        self.env["CI_GATE_GATED"] = "a" * 40
        r = self.gate("hook", "origin", "u", inp=f"HEAD {'b' * 40} refs/heads/x {ZERO}\n", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("did not read the same", r.stderr)

    def test_install_reports_an_unwritable_hooks_folder(self):
        hooks = self.repo / ".git/hooks"
        (hooks / "pre-push").unlink()
        hooks.chmod(0o555)
        self.addCleanup(hooks.chmod, 0o755)
        r = self.gate("install", str(self.repo), check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("not installed", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_a_ref_typed_with_spaces_is_still_gated(self):
        self.commit()
        p = self.push("HEAD@{0 seconds ago}:refs/heads/feat")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("make pre-push has not run", p.stderr)
        self.assertIsNone(self.remote_sha())

    def test_a_mixed_push_gates_only_the_gated_branch(self):
        self.git("branch", "old", "main~0")
        self.git("checkout", "-q", "old")
        self.drop_gate()
        self.git("checkout", "-q", "feat")
        self.commit()
        self.gate("run")
        p = self.push("feat:feat", "old:old")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIsNotNone(self.remote_sha("old"))

    # --- the CI run in progress ----------------------------------------------------------
    def test_new_branch_asks_no_github(self):
        self.commit()
        self.gate("run")
        self.assertEqual(self.push().returncode, 0)
        self.assertNotIn("run list", self.calls())

    def test_push_during_in_progress_run_refused(self):
        head = self.published()
        self.runs({"databaseId": 5, "status": "in_progress", "conclusion": "", "headSha": head,
                   "workflowName": "CI", "createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 300)), "url": "https://x/5"})
        self.commit("src/z.txt", "z\n")
        self.gate("run")
        p = self.push()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("is still going", p.stderr)
        self.assertIn("#5", p.stderr)
        self.assertIn("started 5 min ago", p.stderr)
        self.assertEqual(self.remote_sha(), head)

    def test_run_on_an_older_head_does_not_hold_the_push(self):
        head = self.published()
        self.runs({"databaseId": 4, "status": "in_progress", "conclusion": "", "headSha": "f" * 40})
        self.commit("src/z.txt", "z\n")
        self.gate("run")
        self.assertEqual(self.push().returncode, 0)
        self.assertNotEqual(self.remote_sha(), head)

    def test_push_after_red_run_allowed(self):
        head = self.published()
        self.runs(
            {"databaseId": 6, "status": "in_progress", "conclusion": "", "headSha": head},
            {"databaseId": 7, "status": "completed", "conclusion": "failure", "headSha": head},
        )
        self.commit("src/z.txt", "z\n")
        self.gate("run")
        p = self.push()
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_push_after_a_failed_job_in_a_running_run_allowed(self):
        head = self.published()
        self.runs({"databaseId": 8, "status": "in_progress", "conclusion": "", "headSha": head})
        (self.stub / "jobs-8.json").write_text(json.dumps({"jobs": [{"conclusion": "success"}, {"conclusion": "failure"}]}))
        self.commit("src/z.txt", "z\n")
        self.gate("run")
        p = self.push()
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_cancelled_run_is_not_red(self):
        head = self.published()
        self.runs(
            {"databaseId": 9, "status": "in_progress", "conclusion": "", "headSha": head},
            {"databaseId": 10, "status": "completed", "conclusion": "cancelled", "headSha": head},
        )
        self.commit("src/z.txt", "z\n")
        self.gate("run")
        self.assertNotEqual(self.push().returncode, 0)

    def test_a_run_waiting_on_approval_or_stuck_does_not_hold(self):
        head = self.published()
        old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 3 * 3600))
        self.runs(
            {"databaseId": 11, "status": "waiting", "conclusion": "", "headSha": head},
            {"databaseId": 12, "status": "in_progress", "conclusion": "", "headSha": head, "createdAt": old},
        )
        self.commit("src/z.txt", "z\n")
        self.gate("run")
        p = self.push()
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_a_queued_run_holds(self):
        head = self.published()
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self.runs({"databaseId": 13, "status": "queued", "conclusion": "", "headSha": head, "createdAt": now})
        self.commit("src/z.txt", "z\n")
        self.gate("run")
        p = self.push()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("#13", p.stderr)

    def test_a_rerun_counts_from_its_start(self):
        head = self.published()
        old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 3 * 3600))
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self.runs({"databaseId": 14, "status": "in_progress", "headSha": head, "createdAt": old, "startedAt": now})
        self.commit("src/z.txt", "z\n")
        self.gate("run")
        self.assertNotEqual(self.push().returncode, 0)

    def test_only_runs_a_push_cancels_hold(self):
        head = self.published()
        # a push-event run of the same workflow: its concurrency cancels pull request runs only
        self.runs({"databaseId": 15, "status": "in_progress", "headSha": head, "event": "push"})
        self.commit("src/z.txt", "z\n")
        self.gate("run")
        p = self.push()
        self.assertEqual(p.returncode, 0, p.stderr)
        # a workflow with no concurrency at all is never cancelled
        self.write(".github/workflows/ci.yml", WORKFLOW.replace("concurrency:", "x-concurrency:"))
        self.git("commit", "-qam", "no concurrency")
        self.runs({"databaseId": 16, "status": "in_progress", "headSha": self.remote_sha()})
        self.gate("run")
        p = self.push()
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_cancel_in_progress_true_holds_every_event(self):
        head = self.published()
        self.write(".github/workflows/ci.yml", WORKFLOW.replace("${{ github.event_name == 'pull_request' }}", "true"))
        self.git("commit", "-qam", "always cancel")
        self.runs({"databaseId": 19, "status": "in_progress", "headSha": head, "event": "push"})
        self.gate("run")
        self.assertNotEqual(self.push().returncode, 0)

    def test_any_other_concurrency_expression_holds(self):
        head = self.published()
        wf = WORKFLOW.replace("${{ github.event_name == 'pull_request' }}",
                              "${{ github.event_name == 'pull_request' || github.event_name == 'push' }}")
        self.write(".github/workflows/ci.yml", wf)
        self.git("commit", "-qam", "wider cancel")
        self.runs({"databaseId": 18, "status": "in_progress", "headSha": head, "event": "push"})
        self.gate("run")
        self.assertNotEqual(self.push().returncode, 0)

    def test_a_run_of_an_unknown_workflow_holds(self):
        head = self.published()
        self.runs({"databaseId": 17, "status": "in_progress", "headSha": head, "workflowName": "Elsewhere"})
        self.commit("src/z.txt", "z\n")
        self.gate("run")
        self.assertNotEqual(self.push().returncode, 0)

    # --- GitHub cannot be asked ----------------------------------------------------------
    def offline(self, how="rate"):
        if how == "rate":
            (self.stub / "fail").write_text("HTTP 403: API rate limit exceeded\n")
        else:
            (self.stub / "sleep").write_text("3")
            self.env["FLEET_CI_GATE_TIMEOUT"] = "1"

    def test_gh_failure_inside_window_waits_for_it(self):
        self.published()  # our push of the head, recorded now
        self.offline()
        self.commit("src/z.txt", "z\n")
        self.gate("run")
        p = self.push()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("cannot ask GitHub", p.stderr)
        self.assertIn("rate limit", p.stderr)
        self.assertIn("push after", p.stderr)

    def test_gh_failure_past_window_goes_with_warning(self):
        self.published()
        self.env["FLEET_CI_GATE_WINDOW_MIN"] = "0"
        self.offline("timeout")
        self.commit("src/z.txt", "z\n")
        self.gate("run")
        p = self.push()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("warning: cannot ask GitHub", p.stderr)
        self.assertIn("no answer in 1 s", p.stderr)
        self.assertIn("push let through: GitHub unreachable", (self.tmp / "fleet.log").read_text())

    def test_gh_failure_with_a_head_pushed_elsewhere_goes_with_warning(self):
        self.published()
        # someone else moved the remote head: our record no longer names it
        self.git("push", "-q", "--no-verify", "origin", "main:feat", "--force")  # test setup only
        self.offline()
        self.commit("src/z.txt", "z\n")
        self.gate("run")
        p = self.push("--force", "HEAD:feat")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("warning: cannot ask GitHub", p.stderr)

    # --- parity --------------------------------------------------------------------------
    def test_parity_clean(self):
        self.assertIn("covers every CI step", self.gate("parity").stdout)

    def test_parity_fails_when_ci_gains_a_step(self):
        self.write(".github/workflows/ci.yml", WORKFLOW + "      - name: Mutation check\n        run: mutmut run\n")
        r = self.gate("parity", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("ci.yml/test/Mutation check", r.stdout)
        self.commit()
        r = self.gate("run", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("out of step with CI", r.stderr)
        self.assertNotEqual(self.push().returncode, 0)

    def test_parity_fails_on_a_new_step_under_a_name_the_job_has(self):
        self.write(".github/workflows/ci.yml", WORKFLOW + "      - name: Unit tests\n        run: cargo deny check\n")
        r = self.gate("parity", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("two steps labelled 'ci.yml/test/Unit tests'", r.stdout)

    def test_parity_allows_two_setup_steps_of_one_label(self):
        wf = WORKFLOW.replace("      - uses: actions/checkout@v4\n", "      - uses: actions/checkout@v4\n" * 2)
        self.write(".github/workflows/ci.yml", wf)
        self.assertIn("covers every CI step", self.gate("parity").stdout)

    def test_parity_fails_on_a_run_step_sharing_a_setup_step_label(self):
        for order in ((0, 1), (1, 0)):
            pair = ["      - name: Sneaky\n        run: echo untested\n", "      - name: Sneaky\n        uses: actions/checkout@v4\n"]
            self.write(".github/workflows/ci.yml", WORKFLOW + pair[order[0]] + pair[order[1]])
            r = self.gate("parity", check=False)
            self.assertEqual(r.returncode, 1, order)
            self.assertIn("two steps labelled 'ci.yml/test/Sneaky'", r.stdout)
            self.assertIn("CI runs 'ci.yml/test/Sneaky'", r.stdout)

    def test_parity_fails_on_a_stale_entry_and_a_new_workflow(self):
        self.write(".github/workflows/ci.yml", WORKFLOW.replace("Docs lint", "Docs check"))
        self.write(".github/workflows/nightly.yml", "on:\n  schedule:\n    - cron: '0 4 * * *'\njobs: {}\n")
        out = self.gate("parity", check=False).stdout
        self.assertIn("names 'ci.yml/test/Docs lint', which no workflow", out)
        self.assertIn("'ci.yml/test/Docs check'", out)
        self.assertIn("workflow 'nightly.yml' runs on no push", out)

    def test_parity_reads_quoted_on_and_job_level_uses(self):
        wf = WORKFLOW.replace("on:", "'on':") + "  reuse:\n    uses: acme/w/.github/workflows/x.yml@v1\n"
        self.write(".github/workflows/ci.yml", wf)
        out = self.gate("parity", check=False).stdout
        self.assertIn("ci.yml/reuse/acme/w/.github/workflows/x.yml@v1", out)

    def test_manifest_typos_refused(self):
        self.write("ci-gate.toml", MANIFEST.replace("paths =", "path =", 1))
        r = self.gate("parity", check=False)
        self.assertIn("unknown key(s) ['path']", r.stderr)
        self.write("ci-gate.toml", MANIFEST.replace('class = "tests"', 'class = "test"'))
        r = self.gate("parity", check=False)
        self.assertIn("has class 'test'", r.stderr)

    # --- install and doctor --------------------------------------------------------------
    def test_doctor_flags_a_repo_without_the_hook_and_a_gone_gate(self):
        root = self.tmp
        bare = root / "plain"
        sh("git", "init", "-q", str(bare), env=self.env)
        ungated = root / "ungated"
        sh("git", "init", "-q", str(ungated), env=self.env)
        (bare / MANIFEST_NAME).write_text(MANIFEST)
        sh("git", "add", "-A", cwd=bare, env=self.env)
        sh("git", "commit", "-qm", "gated", cwd=bare, env=self.env)
        out = self.gate("doctor", str(root), check=False)
        self.assertEqual(out.returncode, 1)
        self.assertIn(f"{bare}: ", out.stdout)
        self.assertIn("pre-push is missing", out.stdout)
        self.assertNotIn(str(ungated), out.stdout)
        self.gate("ensure", str(root))
        self.assertEqual(self.gate("doctor", str(root)).returncode, 0)
        gone = self.tmp / "gone.py"
        gone.write_text("")
        self.env["FLEET_CI_GATE_PATH"] = str(gone)
        self.gate("install", str(bare))
        gone.unlink()
        out = self.gate("doctor", str(root), check=False)
        self.assertIn("which is gone", out.stdout)

    def test_a_gone_gate_holds_only_gated_commits(self):
        gone = self.tmp / "gone.py"
        gone.write_text("")
        self.env["FLEET_CI_GATE_PATH"] = str(gone)
        self.gate("install", str(self.repo))
        gone.unlink()
        self.commit()
        p = self.push()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("is gone, and", p.stderr)
        self.drop_gate()
        p = self.push()
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_a_broken_gate_holds_only_gated_commits(self):
        broken = self.tmp / "broken.py"
        broken.write_text("<<<<<<< HEAD\nx = 1\n=======\n")
        self.env["FLEET_CI_GATE_PATH"] = str(broken)
        self.gate("install", str(self.repo))
        self.commit()
        self.assertNotEqual(self.push().returncode, 0)
        self.drop_gate()
        p = self.push()
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_a_push_from_a_bare_repo(self):
        self.git("checkout", "-qb", "plain")
        self.git("rm", "-q", "ci-gate.toml")
        self.git("commit", "-qm", "no gate")
        self.git("checkout", "-q", "feat")
        self.commit()
        bare = self.tmp / "b.git"
        sh("git", "clone", "-q", "--bare", str(self.repo), str(bare), env=self.env)
        hooks = Path(self.git("rev-parse", "--path-format=absolute", "--git-common-dir")) / "hooks"
        shutil.copy2(hooks / "pre-push", bare / "hooks/pre-push")
        sh("git", "config", "remote.up.url", "https://github.com/acme/widget.git", cwd=bare, env=self.env)
        sh("git", "config", f"url.{self.remote}.insteadOf", "https://github.com/acme/widget.git", cwd=bare, env=self.env)
        p = sh("git", "push", "up", "feat:feat", cwd=bare, env=self.env, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("make pre-push has not run", p.stderr)
        p = sh("git", "push", "up", "plain:plain", cwd=bare, env=self.env, check=False)
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_non_ascii_names_reach_checks_whole(self):
        m = MANIFEST.replace('run = "bash check.sh"', 'run = "bash check.sh && for f in {files}; do test -e \\"$f\\" || exit 9; done"')
        self.write("ci-gate.toml", m)
        self.commit("src/café\tx.txt", "x\n")
        out = self.gate("run").stdout
        self.assertIn("stamped", out)

    def test_run_takes_no_base(self):
        r = self.gate("run", "--base", "HEAD", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("usage: ci_gate.py run [--no-cache]", r.stderr)

    def test_install_refuses_a_gate_inside_a_worktree(self):
        main = self.tmp / "k"
        sh("git", "init", "-q", "-b", "main", str(main), env=self.env)
        sh("git", "commit", "-q", "--allow-empty", "-m", "x", cwd=main, env=self.env)
        sh("git", "worktree", "add", "-q", "--detach", str(self.tmp / "kwt"), cwd=main, env=self.env)
        copy = self.tmp / "kwt/ci_gate.py"
        shutil.copyfile(GATE, copy)
        env = {k: v for k, v in self.env.items() if k != "FLEET_CI_GATE_PATH"}
        p = sh(sys.executable, "-I", str(copy), "install", str(self.repo), env=env, check=False)
        self.assertEqual(p.returncode, 1)
        self.assertIn("sits in a git worktree", p.stderr)
        shutil.copyfile(GATE, main / "ci_gate.py")
        p = sh(sys.executable, "-I", str(main / "ci_gate.py"), "install", str(self.repo), env=env, check=False)
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_install_refuses_a_repo_hooks_path(self):
        self.git("config", "core.hooksPath", ".githooks")
        r = self.gate("install", str(self.repo), check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("core.hooksPath=.githooks", r.stderr)
        # under ensure, a repo with its own hooks path is a problem only once it is gated
        other = self.tmp / "own-hooks"
        sh("git", "init", "-q", str(other), env=self.env)
        sh("git", "config", "core.hooksPath", ".husky/_", cwd=other, env=self.env)
        r = self.gate("ensure", str(self.tmp), check=False)
        self.assertNotIn(str(other), r.stderr)
        self.assertIn(str(self.repo), r.stderr)

    def test_one_unwritable_repo_stops_no_other(self):
        bad, good = self.tmp / "a-bad", self.tmp / "b-good"
        for r in (bad, good):
            sh("git", "init", "-q", str(r), env=self.env)
        (bad / ".git/hooks").chmod(0o555)
        self.addCleanup((bad / ".git/hooks").chmod, 0o755)
        self.gate("ensure", str(self.tmp), check=False)
        self.assertTrue(is_gate_hook(good / ".git/hooks/pre-push"))

    def test_doctor_judges_the_gate_files_whole(self):
        common = Path(self.git("rev-parse", "--path-format=absolute", "--git-common-dir"))
        f = common / "hooks/pre-push"
        good = f.read_text()
        f.write_text(good.replace("\ngate=", "\nexit 0\ngate=", 1))
        self.assertIn("not what fleet ci-gate install writes", self.doctor_problem(self.repo) or "")
        f.write_text(good)
        # the wrapper too, once a repo's own hook runs it
        (common / "hooks/pre-push").write_text("#!/bin/sh\n" + self.own_hook_block_text() + "\n")
        w = common / "ci-gate/pre-push"
        w.write_text(w.read_text().replace("\ngate=", "\nexit 0\ngate=", 1))
        self.assertIn("not what fleet ci-gate install writes", self.doctor_problem(self.repo) or "")

    def test_husky_hooks_take_the_block_in_husky_pre_push(self):
        (self.repo / ".husky/_").mkdir(parents=True)
        stub = self.repo / ".husky/_/pre-push"
        stub.write_text('#!/bin/sh\n. "$(dirname "$0")/../pre-push"\n')
        stub.chmod(0o755)
        self.git("config", "core.hooksPath", ".husky/_")
        r = self.gate("install", str(self.repo), check=False)
        self.assertIn(".husky/pre-push (husky's stubs in .husky/_ run it)", r.stderr)
        block = r.stderr.split("as it is:\n", 1)[1].rstrip("\n")
        (self.repo / ".husky/pre-push").write_text("echo husky-own >&2\n")
        self.assertIn("opens with its block", self.doctor_problem(self.repo) or "")
        (self.repo / ".husky/pre-push").write_text(block + "\necho husky-own >&2\n")
        self.assertIsNone(self.doctor_problem(self.repo))
        self.commit()
        p = self.push()
        self.assertIn("make pre-push has not run", p.stderr)

    def test_checks_run_without_the_workers_bash_env(self):
        m = MANIFEST.replace('run = "bash check.sh"', 'run = "bash check.sh && echo \\"[${BASH_ENV:-}]\\" > \\"$HOME/bash_env.out\\""')
        self.write("ci-gate.toml", m)
        self.commit()
        self.env["BASH_ENV"] = str(self.tmp / "nothing.sh")
        self.gate("run")
        self.assertEqual((self.tmp / "home/bash_env.out").read_text().strip(), "[]")

    def test_a_mangled_gate_line_is_reported_not_raised(self):
        hook = self.repo / ".git/hooks/pre-push"
        for line in ("gate=   ", "gate='unclosed"):
            hook.write_text(hook.read_text().split("\ngate=", 1)[0] + "\n" + line + "\n")
            self.assertIn("which is gone", self.doctor_problem(self.repo) or "")

    def test_keryx_check_runs_on_a_fresh_clone_of_the_default_branch(self):
        work = self.tmp / "keryx-work"
        sh("git", "init", "-q", "-b", "trunk", str(work), env=self.env)
        (work / "src").mkdir()
        for branch, mark in (("trunk", "default"), ("other", "other")):
            sh("git", "checkout", "-q", "-B", branch, cwd=work, env=self.env)
            (work / "src/marker").write_text(mark + "\n")
            sh("git", "add", "-A", cwd=work, env=self.env)
            sh("git", "commit", "-qm", mark, cwd=work, env=self.env)
        sh("git", "checkout", "-q", "trunk", cwd=work, env=self.env)
        k = self.tmp / "keryx.git"
        sh("git", "clone", "-q", "--bare", str(work), str(k), env=self.env)
        tree = self.tmp / "ktree"
        (tree / "scripts").mkdir(parents=True)
        (tree / "hooks").mkdir()
        shutil.copy2(HERE.parent / "scripts/ci-gate-keryx.sh", tree / "scripts/")
        (tree / "hooks/test_fleet.sh").write_text('cat "$KERYX_SRC/marker"; echo "$KERYX_SRC" > "$HOME/ksrc"\n')
        p = sh("bash", str(tree / "scripts/ci-gate-keryx.sh"), env={**self.env, "KERYX_URL": str(k)}, check=False)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), "default")
        self.assertFalse(Path((self.tmp / "home/ksrc").read_text().strip()).exists(), "its temp clone is gone")
        p = sh("bash", str(tree / "scripts/ci-gate-keryx.sh"), env={**self.env, "KERYX_URL": str(self.tmp / "none.git")}, check=False)
        self.assertNotEqual(p.returncode, 0)

    def test_a_check_without_cache_reruns(self):
        self.write("ci-gate.toml", MANIFEST.replace('run = "bash check.sh"', 'run = "bash check.sh"\ncache = false'))
        self.commit()
        self.gate("run")
        self.commit("other.txt", "o\n")
        out = self.gate("run").stdout
        self.assertIn("unit (tests): bash check.sh", out)
        self.assertNotIn("passed before on these files", out)

    def test_install_refuses_a_tracked_hooks_folder(self):
        common = Path(self.git("rev-parse", "--path-format=absolute", "--git-common-dir"))
        shutil.rmtree(common / "hooks")
        (self.repo / "hooks").mkdir()
        (common / "hooks").symlink_to(self.repo / "hooks")
        r = self.gate("install", str(self.repo), check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("resolves inside the worktree", r.stderr)

    def test_review_guard_worktree_still_runs_the_gate(self):
        guard = HERE / "push-guard.sh"
        wt = self.tmp / "wt2"
        self.git("worktree", "add", "-q", "-b", "side2", str(wt))
        sh("bash", str(guard), "install", str(wt), env=self.env)
        (wt / "src/w.txt").write_text("w\n")
        sh("git", "add", "-A", cwd=wt, env=self.env)
        sh("git", "commit", "-qm", "w", cwd=wt, env=self.env)
        p = sh("git", "push", "origin", "HEAD:side2", cwd=wt, env=self.env, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("make pre-push has not run", p.stderr)
        self.assertIsNone(self.doctor_problem(wt))

    def test_doctor_follows_the_review_guard_to_the_repo_hooks_path(self):
        """The guard's wrapper runs the repo's core.hooksPath folder, not .git/hooks: doctor
        judges that folder, so a plain hook there is reported (and does skip the gate)."""
        guard = HERE / "push-guard.sh"
        wt = self.tmp / "wt3"
        self.git("worktree", "add", "-q", "-b", "side3", str(wt))
        sh("bash", str(guard), "install", str(wt), env=self.env)
        self.assertIsNone(self.doctor_problem(wt))
        (wt / ".githooks").mkdir()
        (wt / ".githooks/pre-push").write_text("#!/bin/sh\nexit 0\n")
        (wt / ".githooks/pre-push").chmod(0o755)
        self.git("config", "core.hooksPath", ".githooks")
        problem = self.doctor_problem(wt)
        self.assertIsNotNone(problem)
        self.assertIn(".githooks/pre-push neither is the gate's", problem)
        (wt / "src/w3.txt").write_text("w\n")
        sh("git", "add", "-A", cwd=wt, env=self.env)
        sh("git", "commit", "-qm", "w3", cwd=wt, env=self.env)
        p = sh("git", "push", "origin", "HEAD:side3", cwd=wt, env=self.env, check=False)
        self.assertEqual(p.returncode, 0, p.stderr)  # what doctor warned of

    def doctor_problem(self, wt):
        out = self.gate("doctor", str(self.tmp), check=False).stdout
        return next((line for line in out.splitlines() if line.startswith(f"{wt}:")), None)

    def test_stats(self):
        self.runs(*[{"status": "completed", "conclusion": c} for c in
                    ("success", "failure", "failure", "cancelled", "timed_out", "success", "skipped")],
                  {"status": "in_progress", "conclusion": ""})
        (self.stub / "prs.json").write_text(json.dumps([{"number": 1}, {"number": 2}]))
        out = self.gate("stats", "7", "acme/widget").stdout
        row = next(line for line in out.splitlines() if line.startswith("acme/widget"))
        # each 3-day slice of the 7 days lists the same stub runs: 3 slices
        self.assertEqual(row.split()[1:], ["18", "9", "17%", "2", "4.50"])
        self.assertIn("--event pull_request", self.calls())
        self.assertEqual(self.calls().count("run list"), 3)
        import datetime as dt
        today = dt.datetime.now(dt.timezone.utc).date()
        spans = [line.split("--created ")[1].split()[0] for line in self.calls().splitlines() if "run list" in line]
        days = [today - dt.timedelta(days=7 - i) for i in range(8)]
        want = [f"{days[i]}..{days[min(i + 2, 7)]}" for i in range(0, 8, 3)]
        self.assertEqual(spans, want)  # contiguous, from `since` to today, no overlap
        self.assertEqual(self.gate("stats", "0", check=False).returncode, 1)
        self.runs(*[{"status": "completed", "conclusion": "success"}] * 1000)
        self.assertIn("truncated", self.gate("stats", "1", "acme/widget").stdout)
        self.runs()
        (self.stub / "prs.json").write_text(json.dumps([{"number": i} for i in range(1000)]))
        self.assertIn("truncated", self.gate("stats", "1", "acme/widget").stdout)
        self.runs()
        (self.stub / "prs.json").write_text("[]")
        row = next(x for x in self.gate("stats", "1", "acme/widget").stdout.splitlines() if x.startswith("acme/"))
        self.assertEqual(row.split()[1:], ["0", "0", "n/a", "0", "n/a"])

    def test_status(self):
        self.commit()
        self.assertEqual(self.gate("status", check=False).returncode, 1)
        self.gate("run")
        self.assertIn("stamped:", self.gate("status").stdout)


def is_gate_hook(path):
    try:
        return "# fleet ci-gate (klepsydra#739)" in Path(path).read_text()
    except OSError:
        return False


class Shards(unittest.TestCase):
    """scripts/ci-gate-shards.sh resumes at the first shard that has not passed on this tree."""

    def test_a_shard_passed_on_this_tree_is_not_run_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = Path(tmp)
            (r / "scripts").mkdir()
            shutil.copy(HERE.parent / "scripts/ci-gate-shards.sh", r / "scripts")
            (r / "scripts/split-fleet-suite.sh").write_text('cat >/dev/null; echo \'["a", "b"]\'\n')
            # Shard b fails once (its marker sits outside the tree), then passes.
            (r / "Makefile").write_text(
                "test-fleet:\n\techo ran $(FLEET_SHARD) >> ../ran-$(notdir $(CURDIR))\n"
                "\t@if [ $(FLEET_SHARD) = b ] && [ ! -e ../b-once-$(notdir $(CURDIR)) ]; then "
                "touch ../b-once-$(notdir $(CURDIR)); exit 1; fi\n")
            env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
            env.pop("FLEET_SHARD", None)
            for a in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"]):
                sh("git", *a, cwd=r, env=env)
            tree = sh("git", "rev-parse", "HEAD^{tree}", cwd=r, env=env).stdout.strip()
            (Path(tmp).parent / f"ran-{r.name}").unlink(missing_ok=True)
            changed = r / ".git/changed"
            changed.write_text("x\n")
            run_env = {**env, "CI_GATE_TREE": tree, "CI_GATE_CHANGED_FILE": str(changed)}
            ran = Path(tmp).parent / f"ran-{r.name}"
            try:
                first = sh("bash", "scripts/ci-gate-shards.sh", cwd=r, env=run_env, check=False)
                self.assertEqual(first.returncode, 1, first.stdout + first.stderr)
                second = sh("bash", "scripts/ci-gate-shards.sh", cwd=r, env=run_env, check=False)
                self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
                self.assertIn("shard a: passed before on this tree", second.stdout)
                self.assertEqual(ran.read_text().split("\n"), ["ran a", "ran b", "ran b", ""])
                # --no-cache reruns a shard that passed.
                fresh = sh("bash", "scripts/ci-gate-shards.sh", cwd=r, env={**run_env, "CI_GATE_NO_CACHE": "1"}, check=False)
                self.assertNotIn("passed before", fresh.stdout)
                # Another tree runs every shard again.
                third = sh("bash", "scripts/ci-gate-shards.sh", cwd=r, env={**run_env, "CI_GATE_TREE": "0" * 40}, check=False)
                self.assertNotIn("passed before", third.stdout)
            finally:
                ran.unlink(missing_ok=True)
                (Path(tmp).parent / f"b-once-{r.name}").unlink(missing_ok=True)


    def test_a_shard_that_moved_the_tree_is_not_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = Path(tmp)
            (r / "scripts").mkdir()
            shutil.copy(HERE.parent / "scripts/ci-gate-shards.sh", r / "scripts")
            (r / "scripts/split-fleet-suite.sh").write_text('cat >/dev/null; echo \'["a"]\'\n')
            (r / "Makefile").write_text("test-fleet:\n\tdate +%N >> left-behind\n")
            env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
            env.pop("FLEET_SHARD", None)
            for a in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"]):
                sh("git", *a, cwd=r, env=env)
            tree = sh("git", "rev-parse", "HEAD^{tree}", cwd=r, env=env).stdout.strip()
            changed = r / ".git/changed"
            changed.write_text("x\n")
            run_env = {**env, "CI_GATE_TREE": tree, "CI_GATE_CHANGED_FILE": str(changed)}
            sh("bash", "scripts/ci-gate-shards.sh", cwd=r, env=run_env)
            (r / "left-behind").unlink()
            again = sh("bash", "scripts/ci-gate-shards.sh", cwd=r, env=run_env)
            self.assertNotIn("passed before", again.stdout)


class Harness(unittest.TestCase):
    def test_every_check_without_a_heavy_slot_runs_on_any_change(self):
        """A check scoped by paths misses what its tests read elsewhere (seven rounds found such
        files), so only a check that takes a heavy slot (heavy = true, or a Makefile target that
        takes one) may be scoped."""
        import re
        import tomllib

        root = HERE.parent
        mk = (root / "Makefile").read_text()
        heavy_targets = set(re.findall(r"^([A-Za-z][\w-]*):.*\n\t@?\$\(HEAVY\)", mk, re.M))
        self.assertIn("test-fleet", heavy_targets)
        # shellcheck's runner takes a slot per run itself (#841).
        if (re.search(r"^shellcheck:.*\n\t\$\(SHELLCHECK\) ", mk, re.M) and "\nSHELLCHECK ?= bash scripts/shellcheck.sh\n" in mk
                and 'bash "$heavy"' in (root / "scripts/shellcheck.sh").read_text()):
            heavy_targets.add("shellcheck")
        for c in tomllib.loads((root / "ci-gate.toml").read_text())["check"]:
            takes_slot = c.get("heavy") or any(f"make --no-print-directory {t}" in c["run"] for t in heavy_targets) \
                or "ci-gate-shards.sh" in c["run"]
            if not takes_slot:
                self.assertEqual(c.get("paths"), ["**"], f"check {c['id']} takes no heavy slot, so it runs on any change")

    def test_the_shellcheck_check_reaches_every_file_make_shellcheck_reads(self):
        """Each SHELL_FILES glob in the Makefile (the files CI's Shell lint checks) is a path of
        the shellcheck check, so a change to any of them runs it (#709 added fleet/guard/*.sh)."""
        import re
        import tomllib

        root = HERE.parent
        words = re.search(r"^SHELL_FILES = (.*)$", (root / "Makefile").read_text(), re.M).group(1).split()
        self.assertIn("fleet/guard/*.sh", words)
        sc = next(c for c in tomllib.loads((root / "ci-gate.toml").read_text())["check"] if c["id"] == "shellcheck")
        for w in words:
            self.assertIn(w, sc["paths"], f"make shellcheck reads {w}, outside the shellcheck check's paths")

    def test_ci_and_the_gate_pick_the_guard_suite_with_one_script(self):
        """CI's guard step runs scripts/ci-gate-guard.sh on a pull request, as the gate's
        fleet-guard check does, and the script picks the whole suite exactly for the changed
        files the pattern matches; a pattern grep cannot read fails rather than passing."""
        import tomllib

        root = HERE.parent
        ci = (root / ".github/workflows/ci.yml").read_text()
        self.assertIn("CI_GATE_CHANGED_FILE=$RUNNER_TEMP/changed bash scripts/ci-gate-guard.sh", ci)
        check = next(c for c in tomllib.loads((root / "ci-gate.toml").read_text())["check"] if c["id"] == "fleet-guard")
        self.assertEqual(check["run"], "bash scripts/ci-gate-guard.sh")
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            (t / "scripts").mkdir()
            (t / "fleet/guard").mkdir(parents=True)
            (t / "bin").mkdir()
            shutil.copy(root / "scripts/ci-gate-guard.sh", t / "scripts")
            shutil.copy(root / "fleet/guard/full-suite-paths.re", t / "fleet/guard")
            for name, said in (("make", "whole"), ("python3", "cases")):
                stub = t / "bin" / name
                stub.write_text(f"#!/bin/sh\necho {said}\n")
                stub.chmod(0o755)
            env = {**os.environ, "PATH": f"{t / 'bin'}:{os.environ['PATH']}"}

            def pick(changed):
                (t / "changed").write_text(changed + "\n")
                env["CI_GATE_CHANGED_FILE"] = str(t / "changed")
                return subprocess.run(["bash", str(t / "scripts/ci-gate-guard.sh")], env=env, capture_output=True, text=True)

            whole = ["fleet/guard/x.py", "Makefile", "README.md\nMakefile", "fleet/lib.sh", "fleet/fleet",
                     "fleet/doctor.sh", "fleet/ci_watch.py", "fleet/keepalive.sh", ".github/workflows/ci.yml",
                     "\n".join(f"src/f{i}.js" for i in range(20000)) + "\nMakefile",
                     "Makefile\n" + "\n".join(f"src/f{i}.js" for i in range(20000))]
            cases = ["", "README.md", "fleet/libXsh", "fleet/doctor.sh.bak", "src/fleet/fleet", "xfleet/guard/a"]
            for changed in whole:
                p = pick(changed)
                self.assertEqual((p.returncode, p.stdout.split()[-1]), (0, "whole"), changed[-60:])
            for changed in cases:
                p = pick(changed)
                self.assertEqual((p.returncode, p.stdout.strip()), (0, "cases"), changed)
            (t / "fleet/guard/full-suite-paths.re").write_text("^(fleet/guard/|Makefile$\n")
            p = pick("README.md")
            self.assertEqual(p.returncode, 2, p.stdout)
            self.assertIn("could not read", p.stderr)

    def test_each_tool_ci_installs_for_a_job_is_required_by_one_of_its_checks(self):
        """A tool CI installs with apt for a job is one some check of that job requires, so a
        machine without it stops the gate instead of skipping the cases that need it (#726's
        ACL cases skip without setfacl). Each package is mapped to its command or exempted."""
        import re
        import tomllib

        import yaml

        root = HERE.parent
        commands = {"strace": "strace", "mawk": "mawk", "tmux": "tmux", "acl": "setfacl", "ffmpeg": "ffmpeg"}
        exempt = {
            "python3-yaml": "a module: the gate's own tests import yaml and fail without it",
            "libwebkit2gtk-4.1-dev": "the app crate's Linux headers; WSL checks the fleet crate (deferred)",
            "libxdo-dev": "as libwebkit2gtk-4.1-dev",
            "libssl-dev": "as libwebkit2gtk-4.1-dev",
            "libayatana-appindicator3-dev": "as libwebkit2gtk-4.1-dev",
            "librsvg2-dev": "as libwebkit2gtk-4.1-dev",
        }
        checks = tomllib.loads((root / "ci-gate.toml").read_text())["check"]
        jobs = yaml.safe_load((root / ".github/workflows/ci.yml").read_text())["jobs"]
        seen = set()
        install = re.compile(r"\bapt(?:-get)?((?:\s+-[\w-]+)*)\s+install\b([^;&|}\n]*)")
        for job, spec in jobs.items():
            for step in spec.get("steps", []):
                text = step.get("run", "").replace("\\\n", " ")
                for line in text.split("\n"):
                    if re.search(r"\bapt(-get)?\b", line) and " install" in line:
                        self.assertRegex(line, install, f"ci.yml job {job}: an apt install this test cannot read")
                for m in install.finditer(text):
                    for pkg in [w for w in m.group(2).split() if not w.startswith("-")]:
                        seen.add(pkg)
                        if pkg in exempt:
                            continue
                        self.assertIn(pkg, commands, f"ci.yml job {job} installs {pkg}: map it to its command or exempt it")
                        mine = [c for c in checks if any(e.split("/")[1] == job for e in c["ci"])]
                        if not mine:  # every step of this job is a skip with a why
                            continue
                        self.assertTrue(
                            any(commands[pkg] in c.get("requires", []) for c in mine),
                            f"ci.yml job {job} installs {pkg}, and none of its checks requires {commands[pkg]}",
                        )
        self.assertTrue({"acl", "tmux", "strace"} <= seen, seen)

    def test_ci_and_the_gate_read_one_changed_file_list(self):
        """CI's change-scoped steps take their list from `ci_gate.py changed`, as the gate does:
        a rename under both names and a non-ASCII name unquoted, where `git diff --name-only`
        shows only the new name and quotes the other."""
        root = HERE.parent
        ci = (root / ".github/workflows/ci.yml").read_text()
        self.assertNotIn("git diff --name-only", ci)
        # The shard pick, the guard job and the idle-loops job.
        self.assertEqual(ci.count("python3 -I fleet/ci_gate.py changed"), 3)
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                   "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                   "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}

            def g(*a):
                return subprocess.run(["git", *a], cwd=tmp, env=env, check=True, capture_output=True, text=True).stdout

            g("init", "-q", "-b", "main")
            (Path(tmp) / "fleet/guard").mkdir(parents=True)
            (Path(tmp) / "fleet/guard/a.py").write_text("a body long enough to be found as a rename\n" * 5)
            g("add", "-A")
            g("commit", "-q", "-m", "1")
            g("mv", "fleet/guard/a.py", "fleet/moved.py")
            (Path(tmp) / "fleet/guard/\u00e9.py").write_text("x\n")
            g("add", "-A")
            g("commit", "-q", "-m", "2")
            out = subprocess.run([sys.executable, "-I", str(GATE), "changed", "HEAD^1", "HEAD"], cwd=tmp, env=env,
                                 check=True, capture_output=True, text=True).stdout.split("\n")
            self.assertEqual(sorted(f for f in out if f), ["fleet/guard/a.py", "fleet/guard/\u00e9.py", "fleet/moved.py"])

    def test_the_cache_key_holds_the_deletions_under_its_paths(self):
        """Two runs on one tree whose changed lists differ only by a deletion never share a
        cached pass: a check may choose what it runs from the deletions too."""
        import importlib.util

        spec = importlib.util.spec_from_file_location("ci_gate_key", GATE)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        check = {"id": "x", "run": "true"}
        self.assertNotEqual(mod.check_key(None, "t", check, ["a"], ["a"]),
                            mod.check_key(None, "t", check, ["a"], ["a", "fleet/guard/gone.py"]))

    def test_what_the_rust_code_compiles_in_reaches_the_cargo_checks(self):
        """Every file a Rust source pulls in at compile time (include_str!, include_bytes!) is under
        the paths of each cargo check, so a change to it runs clippy and the tests."""
        import fnmatch
        import re
        import tomllib

        root = HERE.parent
        m = tomllib.loads((root / "ci-gate.toml").read_text())
        cargo = [c for c in m["check"] if c["id"].startswith("cargo-") and c["id"] != "cargo-fmt"]
        self.assertTrue(cargo)
        tracked = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True).stdout.split()
        found = 0
        for rs in [t for t in tracked if t.startswith("src-tauri/") and t.endswith(".rs")]:
            for rel in re.findall(r'include_(?:str|bytes)!\(\s*"([^"]+)"', (root / rs).read_text()):
                target = os.path.relpath(os.path.normpath(os.path.join(root, os.path.dirname(rs), rel)), root)
                found += 1
                for c in cargo:
                    hit = any(fnmatch.fnmatch(target, p.replace("**", "*")) for p in c["paths"])
                    self.assertTrue(hit, f"{rs} compiles in {target}, outside {c['id']}'s paths")
        self.assertGreater(found, 0)

    def test_bash_and_python_read_refs_alike(self):
        """Differential: generated pre-push lines in git's format through the hook's bash reader
        and parse_refs, which must agree on every (local sha, remote ref)."""
        import importlib.util
        import random

        spec = importlib.util.spec_from_file_location("ci_gate_under_test", GATE)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        rng = random.Random(739)
        pool = [chr(c) for c in range(0x20, 0x7F)] + ["\t", "\r", "\u2028", "\u2029", "\x85", "\u00e9", "\U0001F600", "\u3000"]
        name_pool = [c for c in pool if c not in " \t\r~^:?*[\\" and c.isprintable() or c in "\u2028\u2029\x85\u3000"]
        hexd = "0123456789abcdef"
        lines = []
        for _ in range(3000):
            lref = "".join(rng.choice(pool) for _ in range(rng.randint(1, 12))) or "HEAD"
            name = "".join(rng.choice(name_pool) for _ in range(rng.randint(1, 10)))
            lines.append(f"{lref} {''.join(rng.choice(hexd) for _ in range(40))} refs/heads/{name} {ZERO}")
        data = "\n".join(lines).encode("utf-8", "surrogateescape") + b"\n"
        want = [f"{lsha} {rref}" for _l, lsha, rref, _r in mod.parse_refs(data)]
        p = subprocess.run(["bash", "-c", mod.BASH_REFS + "\nci_gate_refs"], input=data, capture_output=True)
        got = p.stdout.decode("utf-8", "surrogateescape").split("\n")[:-1]
        self.assertEqual(len(want), len(lines))
        for w, g, line in zip(want, got, lines):
            self.assertEqual(w, g, repr(line))
        self.assertEqual(len(got), len(want))

    @unittest.skipIf(os.environ.get("CI_GATE_MUTATING"), "a mutant run: its own text is gone by construction")
    def test_every_mutant_still_names_its_guard(self):
        src = GATE.read_text(encoding="utf-8")
        for name, old, _new in MUTANTS + [CANARY]:
            self.assertEqual(src.count(old), 1, f"mutant {name!r}: its text appears {src.count(old)} times in ci_gate.py")


# Each guard in ci_gate.py replaced in turn; the suite must fail on every one.
MUTANTS = [
    ("no stamp", "        if not rec:\n            refuse(branch", "        if False:\n            refuse(branch"),
    ("failed stamp", '        if not rec.get("passed"):\n            bad =', '        if False:\n            bad ='),
    ("no manifest", '!= 0:\n            if drops_manifest', '!= 0 and False:\n            if drops_manifest'),
    ("new branch", "if not slug or rsha == ZERO:", "if not slug:"),
    ("nothing going", "    if not going:\n        return None", "    if True:\n        return None"),
    ("red run", 'if any(r.get("conclusion") in RED for r in mine', 'if False and any(r.get("conclusion") in RED for r in mine'),
    ("red job", 'if any(isinstance(j, dict) and j.get("conclusion") in RED', 'if False and any(isinstance(j, dict) and j.get("conclusion") in RED'),
    ("cancelled is red", 'RED = {"failure", "timed_out", "startup_failure"}', 'RED = {"failure", "timed_out", "startup_failure", "cancelled"}'),
    ("window wait", 'if rec.get("sha") == rsha and since < WINDOW_MIN:', "if False:"),
    ("window always", 'if rec.get("sha") == rsha and since < WINDOW_MIN:', "if True:"),
    ("timeout", "timeout=timeout or ASK_S, stdin", "stdin"),
    ("moved tree", "    if after != tree:", "    if False:"),
    ("failed check", '    rec["passed"] = not failed', '    rec["passed"] = True'),
    ("parity in run", "    if problems:\n        print(", "    if False:\n        print("),
    ("parity unnamed", '        out.append(f"CI runs {key!r}', '        pass  # (f"CI runs {key!r}'),
    ("parity stale", "        if key not in steps:", "        if False:"),
    ("unreached", '        if not reached or ("{files}"', '        if ("{files}"'),
    ("cache", "        if use_cache and (sd", "        if False and (sd"),
    ("no cache write", 'if c.get("cache", True) and worktree_tree(top) == tree:', "if worktree_tree(top) == tree:"),
    ("requires", "    if missing:\n        msg", "    if False:\n        msg"),
    ("keep repo hook", "and not is_ours(target):\n        # Never moved", "and False:\n        # Never moved"),
    ("untracked", "    if untracked:\n        listed", "    if False:\n        listed"),
    ("tracked hooks", "    if hooks.resolve().is_relative_to(top.resolve())", "    if False and hooks.resolve().is_relative_to(top.resolve())"),
    ("hooksPath", "if hp and not hp.rstrip", "if False and hp and not hp.rstrip"),
    ("doctor gone gate", "    if not gate or not Path(gate).is_file():", "    if not gate:"),
    ("doctor whole file", "    if text != hook_text(gate):", "    if False:"),
    ("env strip", 'if k not in ("BASH_ENV", "ENV")}', "if True}"),
    ("cache on a moved tree", 'if c.get("cache", True) and worktree_tree(top) == tree:', 'if c.get("cache", True):'),
    ("changed list", 'changed_file.write_text("".join(f + "\\n" for f in changed)',
     'changed_file.write_text("".join(f + "\\n" for f in changed if (top / f).exists())'),
    ("key deletions", '"\\n".join(files), "\\n".join(gone)):', '"\\n".join(files)):'),
    ("stale run", "and age_min(r) < STALE_MIN]", "]"),
    ("waiting run", 'r.get("status") in ("queued", "in_progress")', 'r.get("status") != "completed"'),
    ("bash gated", "then gated=$lsha; break; fi", "then gated=''; break; fi"),
    ("bash ungated", "if [[ -n $gated ]]; then", "if true; then"),
    ("cancel true", "        if c is True:\n            return True", "        if c is True:\n            return False"),
    ("cancel event", 'if run.get("event") == "pull_request":', "if True:"),
    ("unknown workflow", 'not in workflows:\n        return True', 'not in workflows:\n        return False'),
    ("startedAt", 'str(run.get("startedAt") or run["createdAt"])', 'str(run["createdAt"])'),
    ("doctor ungated", "        if not repo_gated(top):\n            continue", "        if False:\n            continue"),
    ("ensure ungated", "        if why and repo_gated(top):", "        if why:"),
    ("ensure one repo", "        except (GateError, OSError) as e:  # one repo's", "        except GateError as e:  # one repo's"),
    ("python refs from the right", '.rsplit(" ", 3)', ".split()"),
    ("bash blank local ref", "(( n >= 3 )) || continue", "(( n >= 4 )) || continue"),
    ("bash refs from the right", '"${f[n-3]}" "${f[n-2]}"', '"${f[1]}" "${f[2]}"'),
    ("canonical expression", 'if " ".join(c.split()) == PR_ONLY:', 'if "pull_request" in c:'),
    ("doctor block first", 'return (body + "\\n").startswith(REPO_BLOCK + "\\n")', 'return REPO_BLOCK in body'),
    ("doctor block", "        if not opens_with_block(text):", "        if False:"),
    ("doctor hook executable", "    if not os.access(hook, os.X_OK):", "    if False:"),
    ("doctor wrapper executable", "        if not os.access(wrapper, os.X_OK):", "        if False:"),
    ("doctor husky", 'if hooks.name == "_" and hooks.parent.name == ".husky":', "if False:"),
    ("block empty stdin", '  if [ -n "$ci_gate_refs" ]; then', "  if true; then"),
    ("python unread line", "        if len(parts) != 4:\n            raise GateError", "        if False:\n            raise GateError"),
    ("bash and python agree", "    if want and not any(lsha == want", "    if False and not any(lsha == want"),
    ("lines end at newline only", 'for raw in data.split(b"\\n"):', "for raw in data.splitlines():"),
    ("install reports", "        except (GateError, OSError) as e:\n            why = str(e)\n        if why:\n            print(f\"ci-gate: not installed", "        except GateError as e:\n            why = str(e)\n        if why:\n            print(f\"ci-gate: not installed"),
    ("worktree gate", 'and in_linked_worktree(gate):', "and False:"),
    ("doctor guarded hooks", "        hooks = guarded_hooks(wt, hooks)", '        hooks = common_dir(wt) / "hooks"'),
    ("drops manifest", "            if drops_manifest(top, remote, lsha):", "            if False:"),
    ("dup setup exempt", "           for key in dups if not all_setup(key)]", "           for key in dups]"),
    ("setup any not all", 'return all(u and u.split("@")[0] in setup for u in steps[key])', 'return any(u and u.split("@")[0] in setup for u in steps[key])'),
    ("setup exempt", "        if key in named or all_setup(key):", "        if key in named:"),
    ("bash drops via origin", '"$1/master" origin/main origin/master; do', '"$1/master"; do'),
    ("parity duplicates", "                    dups.append(key)", "                    pass"),
    ("no-cache to checks", '        env["CI_GATE_NO_CACHE"] = "1"', "        pass"),
    ("bash drops manifest", 'git cat-file -e "$mb:{MANIFEST}" 2>/dev/null && {{', 'false && {{'),
]


# A mutant that changes nothing: it must survive, or the harness kills every mutant unseen.
# Like a real mutant it removes its own text, so a mutant run that checked mutant texts would
# turn red here and stop the harness.
CANARY = ("canary", 'PR_ONLY = "${{ github.event_name == \'pull_request\' }}"',
          'PR_ONLY = "${{ github.event_name " "== \'pull_request\' }}"')


def run_suite(src_path):
    return subprocess.run([sys.executable, "-I", __file__], env={**os.environ, "CI_GATE_SRC": str(src_path),
                          "CI_GATE_MUTATING": "1"}, capture_output=True, text=True, timeout=900)


def mutate():
    src = GATE.read_text(encoding="utf-8")
    # The unmutated copy first, then the canary: red there, every mutant would read killed.
    for name, old, new in [("baseline", "", ""), CANARY]:
        d = Path(tempfile.mkdtemp(prefix="ci-gate-mut."))
        try:
            m = d / "ci_gate.py"
            m.write_text(src.replace(old, new) if old else src, encoding="utf-8")
            p = run_suite(m)
        finally:
            shutil.rmtree(d, ignore_errors=True)
        if p.returncode != 0:
            print(f"the {name} copy fails the suite, so no mutant result means anything: fix the harness\n{p.stderr[-2000:]}")
            return 1
    killed = survived = 0
    for name, old, new in MUTANTS:
        if src.count(old) != 1:
            print(f"MUTANT {name}: its text appears {src.count(old)} times in ci_gate.py; fix the harness")
            survived += 1
            continue
        d = Path(tempfile.mkdtemp(prefix="ci-gate-mut."))
        try:
            m = d / "ci_gate.py"
            m.write_text(src.replace(old, new), encoding="utf-8")
            p = run_suite(m)
        finally:
            shutil.rmtree(d, ignore_errors=True)
        if p.returncode == 0:
            print(f"SURVIVED {name}")
            survived += 1
        else:
            print(f"killed   {name}")
            killed += 1
    print(f"{killed} killed, {survived} survived")
    return 1 if survived else 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--mutate"]:
        sys.exit(mutate())
    unittest.main(verbosity=1)
