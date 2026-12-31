"""Tests for engine_guards.py (does each engine's installed hook refuse?) and hooks/klepsydra-guards.sh.

    python3 -I fleet/test_engine_guards.py            the cases
    python3 -I fleet/test_engine_guards.py --mutate   each rule broken in a copy: a case must then fail

The guards here are stand-ins: a phylax and a fleet guard that refuse one word each. What the real ones refuse is
tested where they are (techne's tests/test_engine_guard.py, fleet/guard/test_guard.py).
"""

import json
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

ROOT = Path(os.environ.get("GUARDS_CODE") or HERE.parent)  # a broken copy, for --mutate
isolate.here()  # before anything reads a default: never this machine's own folders
sys.path.insert(1, str(ROOT / "fleet"))
import engine_guards as eg  # noqa: E402

# An adapter as phylax ships it: the engine, then the other files of hooks. It refuses what its own guard and,
# through the file it is given, the fleet guard would.
ADAPTER = r"""
call=$(cat); why=
printf '%s\n' "$@" >"$HOME/args"
case $call in *"pkill -f"*) [ -e "$HOME/phylax-off" ] || why="exit 144" ;; esac
[ -z "${2:-}" ] || case $call in *"claude '"*) why="fleet-guard (launch): no. $why" ;; esac
[ ! -e "$HOME/refuse-all" ] || why="broken"
[ -n "$why" ] || { echo '{}'; exit 0; }
if [ "$1" = agy ]; then printf '{"decision": "deny", "reason": "%s"}\n' "$why"
else printf '{"permissionDecision": "deny", "permissionDecisionReason": "%s"}\n' "$why"; fi
"""
ROOT_WAY = "AJ runs: the root update"
FLEET = "import sys; c = sys.stdin.read(); sys.exit('fleet-guard (launch): no' if \"claude '\" in c else 0)"


class Machine(unittest.TestCase):
    def setUp(self) -> None:
        top = tempfile.TemporaryDirectory(prefix="fleet-guards-test-")
        self.addCleanup(top.cleanup)
        self.home, self.managed = Path(top.name, "home"), Path(top.name, "managed")
        for folder in (".claude/plugins", ".gemini/config", ".copilot/hooks", "phylax/hooks"):
            (self.home / folder).mkdir(parents=True)
        self.managed.mkdir()
        self.fleet = self.managed / "50-fleet-guard.json"
        shutil.copy(ROOT / "hooks/klepsydra-guards.sh", self.home / ".claude")
        self.adapter = self.home / "phylax/hooks/engine_guard.sh"
        self.adapter.write_text(ADAPTER)
        self.plugins = self.home / ".claude/plugins/installed_plugins.json"
        self.phylax(("user", self.home / "phylax"))
        self.options(block_pkill_full=True)

    def guard(self, code: str = FLEET) -> None:
        script = self.managed / "fleet-guard.sh"
        script.write_text(code)
        hook = {"type": "command", "command": sys.executable, "args": [str(script)], "onFailure": "block"}
        groups = [{"matcher": "Bash|Write", "hooks": [hook]}, {"matcher": "Agent", "hooks": [{"command": "exit 2"}]}]
        self.fleet.write_text(json.dumps({"hooks": {"PreToolUse": groups}}))

    def phylax(self, *copies: tuple[str, Path]) -> None:
        rows = [{"scope": scope, "installPath": str(path)} for scope, path in copies]
        self.plugins.write_text(json.dumps({"plugins": {"other@x": [{"installPath": "/nowhere"}], "phylax@techne": rows}}))

    def options(self, **options: bool) -> None:
        config = {"pluginConfigs": {"phylax@techne": {"options": options}}}
        (self.home / ".claude/settings.json").write_text(json.dumps(config))

    def wire(self) -> None:
        """The hook files as fleet install writes them, with this test's managed folder."""
        for name, at in (("agy", ".gemini/config/hooks.json"), ("copilot", ".copilot/hooks/klepsydra-review-cap.json")):
            text = (ROOT / f"hooks/klepsydra-{name}.json").read_text()
            hook = f"klepsydra-guards.sh {name}"
            self.assertIn(hook, text)
            (self.home / at).write_text(text.replace(hook, f"{hook} --managed {self.managed}"))

    def env(self, **more: str) -> dict[str, str]:
        drop = ("GEMINI_CONFIG_DIR", "COPILOT_HOME", "FLEET_COPILOT_HOOKS", "CLAUDE_CONFIG_DIR")
        return {k: v for k, v in os.environ.items() if k not in drop} | {"HOME": str(self.home)} | more


class Hook(Machine):
    """klepsydra-guards.sh: which guards it runs, and that it refuses when it cannot run them."""

    def ask(self, engine: str = "agy", command: str = "ls", **env: str) -> dict:
        argv = [shutil.which("bash") or "bash", str(self.home / ".claude/klepsydra-guards.sh"), engine, "--managed", str(self.managed)]
        run = subprocess.run(argv, input=eg.payload(engine, command), cwd=self.home, env=self.env(**env), capture_output=True, text=True, timeout=20)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        return json.loads(run.stdout)

    def refused(self, says: str, **env: str) -> None:
        said = self.ask("agy", **env)
        self.assertEqual((said["decision"], says in said["reason"]), ("deny", True), said)
        said = self.ask("copilot", **env)
        self.assertEqual((said["permissionDecision"], says in said["permissionDecisionReason"]), ("deny", True), said)

    def test_text_for_a_running_shell_goes_to_the_guards_too(self) -> None:
        """Each engine's own hook file starts the guards for it, and they get the call as the engine wrote it: the
        shape techne keeps from each engine's reference (tests/fixtures/engines)."""
        self.guard()
        self.wire()
        with mock.patch.dict(os.environ, self.env(), clear=True):
            machine = eg.Machine(self.home, self.managed)
        for text, refused in (("claude 'x'\n", True), ("ls\n", False)):
            task = {"name": "manage_task", "args": {"Action": "send_input", "TaskId": "t", "Input": text}}
            shell = {"toolArgs": json.dumps({"shellId": "s1", "input": text})}
            for engine, tool, call in (
                ("agy", "manage_task", {"toolCall": task}),
                ("copilot", "write_bash", {"toolName": "write_bash"} | shell),
                ("copilot", "write_powershell", {"toolName": "write_powershell"} | shell),
            ):
                (hook,) = machine.hooks(engine, tool)
                run = subprocess.run(hook, input=json.dumps(call), cwd=self.home, env=self.env(), capture_output=True, text=True, timeout=20)
                self.assertEqual((run.returncode, "fleet-guard (launch)" in run.stdout), (0, refused), (tool, run))
        for engine, tool in (("agy", "manage_tasks"), ("copilot", "read_bash"), ("copilot", "stop_bash")):
            self.assertEqual(machine.hooks(engine, tool), [], tool)

    def test_the_adapter_gets_the_call_and_the_fleet_guards_file(self) -> None:
        self.guard()
        self.assertIn("fleet-guard", self.ask("agy", "claude 'x'")["reason"])
        self.assertEqual((self.home / "args").read_text().split(), ["agy", str(self.fleet)])
        self.assertEqual(self.ask("copilot"), {})
        self.assertEqual((self.home / "args").read_text().split(), ["copilot", str(self.fleet)])

    def test_without_the_fleet_guard_phylax_still_judges(self) -> None:
        self.assertEqual(self.ask("agy", "pkill -f x"), {"decision": "deny", "reason": "exit 144"})
        self.assertEqual((self.home / "args").read_text().split(), ["agy"])

    def test_with_neither_the_call_goes_on(self) -> None:
        for lost in (lambda: self.phylax(), self.plugins.unlink):
            lost()
            self.assertEqual((self.ask("agy"), self.ask("copilot")), ({}, {}))

    def test_a_guard_and_no_phylax_refuses(self) -> None:
        self.guard()
        self.phylax()
        self.refused("phylax is not installed")
        self.plugins.unlink()
        self.refused("phylax is not installed")

    def test_a_phylax_without_the_adapter_refuses(self) -> None:
        self.adapter.unlink()
        self.refused("claude plugin update phylax@techne")

    def test_a_list_that_cannot_be_read_refuses(self) -> None:
        blank = ("", " ", "\n \t\n")
        for fleet in (False, True):
            for text in ("{", "[]", "null", "3", "{} {}", '{"plugins": {"phylax@techne": 3}}', *blank):
                self.plugins.write_text(text)
                self.refused("list of plugins cannot be read (mend its installed_plugins.json)")
            self.guard()

    def shut(self, folder: Path) -> None:
        """No one may look in FOLDER, until the test ends."""
        if os.geteuid() == 0:
            self.skipTest("root looks in any folder")
        folder.chmod(0)
        self.addCleanup(folder.chmod, 0o755)

    def test_a_folder_of_plugins_that_cannot_be_read_refuses(self) -> None:
        self.shut(self.plugins.parent)
        self.refused("list of plugins cannot be read", LC_ALL="C.UTF-8")
        self.guard()
        self.refused("list of plugins cannot be read")
        # Another list that names phylax does not stand in for it, nor is one looked at once phylax is found.
        other = self.home / "other"
        (other / "plugins").mkdir(parents=True)
        (other / "plugins/installed_plugins.json").write_text("{")
        self.refused("list of plugins cannot be read", CLAUDE_CONFIG_DIR=str(other))
        self.plugins.parent.chmod(0o755)
        self.assertEqual(self.ask("agy", CLAUDE_CONFIG_DIR=str(other)), {})

    def test_a_file_in_place_of_the_folder_of_plugins_refuses(self) -> None:
        shutil.rmtree(self.plugins.parent)
        self.assertEqual(self.ask("agy"), {})
        self.plugins.parent.write_text("")
        self.refused("list of plugins cannot be read")

    def test_a_managed_folder_that_cannot_be_read_refuses(self) -> None:
        self.guard()
        self.shut(self.managed)
        for lost in (lambda: None, self.plugins.unlink):
            lost()
            self.refused("the fleet guard's settings cannot be read (mend the managed settings folder)")

    def test_an_install_that_names_no_folder_refuses(self) -> None:
        self.plugins.write_text('{"plugins": {"phylax@techne": [{"scope": "user"}]}}')
        self.refused("claude plugin update phylax@techne")

    def test_an_install_whose_folder_is_empty_refuses(self) -> None:
        self.plugins.write_text('{"plugins": {"phylax@techne": [{"scope": "user", "installPath": ""}]}}')
        self.refused("claude plugin update phylax@techne")
        # not one that the call's own folder holds
        (self.home / "nowhere/hooks").mkdir(parents=True)
        shutil.copy(self.adapter, self.home / "nowhere/hooks")
        self.refused("claude plugin update phylax@techne")
        self.phylax(("user", Path("nowhere")))
        self.refused("claude plugin update phylax@techne")

    def test_a_list_in_the_other_settings_folder(self) -> None:
        shutil.move(self.home / ".claude/plugins", self.home / "other/plugins")
        self.assertEqual(self.ask("agy", "pkill -f x"), {})
        self.assertEqual(self.ask("agy", "pkill -f x", CLAUDE_CONFIG_DIR=str(self.home / "other"))["decision"], "deny")
        # A home list without phylax does not hide it; one that names it comes first.
        (self.home / ".claude/plugins").mkdir()
        self.phylax()
        self.assertEqual(self.ask("agy", "pkill -f x", CLAUDE_CONFIG_DIR=str(self.home / "other"))["decision"], "deny")
        self.phylax(("user", self.home / "nowhere"))
        self.refused("claude plugin update", CLAUDE_CONFIG_DIR=str(self.home / "other"))
        self.phylax()
        self.assertEqual(self.ask("agy", "pkill -f x", CLAUDE_CONFIG_DIR="other"), {})

    def test_no_jq_refuses(self) -> None:
        self.refused("jq is not installed", PATH="/nonexistent")

    def test_the_users_own_install_comes_first(self) -> None:
        self.phylax(("project", self.home / "nowhere"), ("user", self.home / "phylax"))
        self.assertEqual(self.ask("agy"), {})

    def test_an_engine_it_does_not_know_is_refused(self) -> None:
        self.assertEqual(self.ask("gemini")["decision"], "deny")


class Check(Machine):
    """engine_guards.py: guarded, unguarded, or refusing everything."""

    def setUp(self) -> None:
        super().setUp()
        self.guard()
        self.wire()

    def rows(self, *engines: str, **env: str) -> dict[str, list[str]]:
        argv = [sys.executable, "-I", str(ROOT / "fleet/engine_guards.py"), "--home", str(self.home), "--managed", str(self.managed)]
        argv += ["--root-update", ROOT_WAY, *engines]
        run = subprocess.run(argv, cwd=self.home, env=self.env(**env), capture_output=True, text=True, timeout=60)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        rows = [row.split("\t") for row in run.stdout.splitlines()]
        self.kinds = {engine: kind for engine, _, kind, *_ in rows}
        return {engine: [status, *rest] for engine, status, _, *rest in rows}

    def told(self, engine: str, status: str, says: str, do: str = "") -> None:
        row = self.rows(engine)[engine]
        self.assertEqual((row[0], says in row[1], do in row[2]), (status, True, True), row)

    def test_claude_codes_row_names_roots_update(self) -> None:
        at = self.fleet.read_text()
        # What the fleet guard says is not one of the ways out klepsydra-guards.sh names.
        self.guard("import sys; sys.exit('broken (install jq)')")
        refuses = self.fleet.read_text()
        for text, status, kind, says in (
            ("{}", "FAIL", "unguarded", "its settings start no guard"),
            (at.replace("fleet-guard.sh", "fleet-guard.sh.gone"), "FAIL", "refuses", "refuses every call"),
            (refuses, "FAIL", "refuses", "refuses every call: broken"),
            ("{", "FAIL", "unreadable", f"{self.fleet} cannot be read"),
            ("[]", "FAIL", "unreadable", f"{self.fleet} cannot be read"),
            ('{"hooks": []}', "warn", "unread", "could not be asked"),
        ):
            self.fleet.write_text(text)
            row = self.rows("claude")["claude"]
            self.assertEqual((row[0], self.kinds["claude"], says in row[1], row[2]), (status, kind, True, ROOT_WAY), row)
        self.guard("pass")
        self.assertEqual(self.rows("claude")["claude"][2], ROOT_WAY)
        self.assertEqual(self.kinds, {"claude": "unguarded"})
        with mock.patch.dict(os.environ, self.env()), mock.patch.object(eg, "TIMEOUT", 0.2):
            self.guard("import time; time.sleep(30)")
            found = eg.check("claude", eg.Machine(self.home, self.managed, ROOT_WAY))
            self.assertEqual((found[1], found[3]), ("late", f"run fleet doctor again when this PC is less busy; if it stays, {ROOT_WAY}"))
        self.assertIn("as root", eg.Machine(self.home, self.managed).mend("claude"))

    def test_a_managed_folder_that_cannot_be_read(self) -> None:
        if os.geteuid() == 0:
            self.skipTest("root looks in any folder")
        self.managed.chmod(0)
        self.addCleanup(self.managed.chmod, 0o755)
        rows = self.rows()
        self.assertEqual({e: r[0] for e, r in rows.items()}, dict.fromkeys(eg.ENGINES, "FAIL"), rows)
        self.assertEqual({e: r[2] for e, r in rows.items()}, {"claude": ROOT_WAY, "agy": f"mend {self.fleet}", "copilot": f"mend {self.fleet}"})

    def test_each_trouble_has_its_word(self) -> None:
        self.adapter.write_text("cat >/dev/null; echo '{}'\n")
        self.rows("agy")
        self.assertEqual(self.kinds, {"agy": "unguarded"})
        (self.home / "refuse-all").touch()
        self.adapter.write_text(ADAPTER)
        self.rows("agy")
        self.assertEqual(self.kinds, {"agy": "refuses"})
        (self.home / ".gemini/config/hooks.json").write_text("{")
        self.rows("agy")
        self.assertEqual(self.kinds, {"agy": "unreadable"})

    def test_every_engine_is_guarded(self) -> None:
        rows = self.rows()
        self.assertEqual({e: r[0] for e, r in rows.items()}, {"claude": "ok", "agy": "ok", "copilot": "ok"}, rows)

    def test_without_the_fleet_guard_phylaxs_count(self) -> None:
        self.fleet.unlink()
        self.told("claude", "ok", "nothing asked: the fleet guard is not installed")
        self.told("agy", "ok", "refused a stand-in")
        (self.home / ".gemini/config/hooks.json").unlink()
        self.told("agy", "FAIL", "unguarded: its settings start no guard")
        self.phylax()
        self.told("agy", "ok", "nor phylax")
        self.assertNotIn("phylax", self.rows("claude")["claude"][1])
        self.phylax(("user", self.home / "phylax"))
        self.options(block_pkill_full=False)
        self.told("agy", "ok", "nothing asked")

    def test_copilots_own_switch_for_every_hook(self) -> None:
        at = self.home / ".copilot/settings.json"
        at.write_text('{"disableAllHooks": false}')
        self.told("copilot", "ok", "")
        at.write_text('{"disableAllHooks": true}')
        self.told("copilot", "FAIL", "unguarded: disableAllHooks", f"take disableAllHooks out of {at}")
        self.told("agy", "ok", "")

    def test_copilots_settings_may_hold_comments(self) -> None:
        at = self.home / ".copilot/settings.json"
        for text in ('// mine\n{"a": 1}', '{"a": "http://x/*y", /* mine */ "b": [1, 2,],\n}', '{"a": "x\\", // y ,}"}'):
            at.write_text(text)
            self.told("copilot", "ok", "")
        at.write_text('{\n  // quiet\n  "url": "https://x", "disableAllHooks": true,\n}')
        self.told("copilot", "FAIL", "unguarded: disableAllHooks")

    def test_a_string_that_never_ends_is_read_once(self) -> None:
        started = time.monotonic()
        for text in ('"' + '\\"' * 200000, '"' + '\\"' * 200000 + "\\"):
            self.assertEqual(eg.plain(text), text)
        open_comment = '{"a": 1} ' + "/* " * 200000
        self.assertEqual(eg.plain(open_comment), open_comment)
        self.assertLess(time.monotonic() - started, 5)

    def test_copilots_settings_that_do_not_parse(self) -> None:
        at = self.home / ".copilot/settings.json"
        for text in ("{", "", "[]", '{"disableAllHooks": true'):
            at.write_text(text)
            self.told("copilot", "warn", f"{at} cannot be read", f"mend {at}")
            self.assertEqual(self.kinds, {"copilot": "unread"})
        self.adapter.write_text("cat >/dev/null; echo '{}'\n")
        self.told("copilot", "FAIL", "let a stand-in through")

    def test_copilots_settings_follow_its_folder(self) -> None:
        shutil.move(self.home / ".copilot", self.home / "c")
        (self.home / "c/settings.json").write_text('{"disableAllHooks": true}')
        self.assertEqual(self.rows("copilot", COPILOT_HOME=str(self.home / "c"))["copilot"][0], "FAIL")

    def test_another_tools_hooks_do_not_stop_the_check(self) -> None:
        (self.home / ".copilot/hooks/other.json").write_text("{")
        (self.home / ".copilot/hooks/shape.json").write_text('{"hooks": {"preToolUse": [3, {"bash": 3}, {"matcher": "("}]}}')
        (self.home / ".copilot/hooks/folder.json").mkdir()
        (self.home / ".copilot/hooks/loop.json").symlink_to("loop.json")
        (self.home / ".copilot/hooks/deep.json").write_text("[" * 200000)
        (self.home / ".copilot/hooks/args.json").write_text('{"hooks": {"preToolUse": [{"bash": "x", "args": 3}]}}')
        self.told("copilot", "ok", "")
        at = self.home / ".gemini/config/hooks.json"
        more = {"a": {"PreToolUse": 3}, "b": {"PreToolUse": [3, {"hooks": 3}, {"matcher": "(", "hooks": [3, {}, {"args": [1]}, {"command": "x", "args": 3}]}]}}
        at.write_text(json.dumps(more | json.loads(at.read_text())))
        self.told("agy", "ok", "")
        (self.home / ".copilot/hooks/other.json").write_text('{"bash": "~/.claude/klepsydra-guards.sh"')
        self.told("copilot", "FAIL", "other.json cannot be read")

    def test_an_engine_that_never_started(self) -> None:
        shutil.rmtree(self.home / ".gemini")
        shutil.rmtree(self.home / ".copilot")
        for engine in ("agy", "copilot"):
            self.told(engine, "FAIL", "unguarded", f"start {engine} once, then fleet install --hooks")
        (self.home / ".gemini").mkdir()
        self.assertEqual(self.rows("agy")["agy"][2], "fleet install --hooks")

    def test_the_first_list_that_names_phylax(self) -> None:
        self.fleet.unlink()
        other = self.home / "other"
        shutil.copytree(self.home / ".claude/plugins", other / "plugins")
        (other / "settings.json").write_text((self.home / ".claude/settings.json").read_text())
        self.phylax()
        self.assertEqual(self.rows("agy", CLAUDE_CONFIG_DIR=str(other))["agy"][:2], ["ok", "its installed hook refused a stand-in, and let a harmless call through"])
        self.assertIn("nothing asked", self.rows("agy", CLAUDE_CONFIG_DIR="other")["agy"][1])
        # Both name it, and one is gone: the home folder's counts.
        self.phylax(("user", self.home / "nowhere"))
        self.assertEqual(self.rows("agy", CLAUDE_CONFIG_DIR=str(other))["agy"][0], "FAIL")
        with mock.patch.dict(os.environ, self.env(CLAUDE_CONFIG_DIR=str(other)), clear=True):
            self.assertIn("nowhere", str(eg.Machine(self.home, self.managed).copies()))

    def test_a_copilot_hook_in_its_settings(self) -> None:
        hooks = self.home / ".copilot/hooks/klepsydra-review-cap.json"
        hooks.rename(self.home / ".copilot/settings.json")
        self.told("copilot", "ok", "refused a stand-in")

    def test_a_hook_that_is_switched_off_is_no_guard(self) -> None:
        at = self.home / ".gemini/config/hooks.json"
        data = json.loads(at.read_text())
        at.write_text(json.dumps({"klepsydra": data["klepsydra"] | {"enabled": True}}))
        self.told("agy", "ok", "")
        at.write_text(json.dumps({"klepsydra": data["klepsydra"] | {"enabled": False}}))
        self.told("agy", "FAIL", "unguarded: its settings start no guard")
        at = self.home / ".copilot/hooks/klepsydra-review-cap.json"
        data = json.loads(at.read_text())
        at.write_text(json.dumps(data | {"disableAllHooks": False}))
        self.told("copilot", "ok", "")
        at.write_text(json.dumps(data | {"disableAllHooks": True}))
        self.told("copilot", "FAIL", "unguarded: its settings start no guard")

    def test_an_answer_that_is_not_text_hides_no_other_engine(self) -> None:
        self.adapter.write_text("cat >/dev/null; printf '\\377'\n")
        rows = self.rows()
        self.assertEqual({e: r[0] for e, r in rows.items()}, {"claude": "ok", "agy": "FAIL", "copilot": "FAIL"}, rows)

    def test_a_refusal_that_names_its_way_out_gives_that(self) -> None:
        self.adapter.unlink()
        self.told("agy", "FAIL", "refuses every call", "claude plugin update phylax@techne")
        self.phylax()
        self.told("agy", "FAIL", "refuses every call", "claude plugin install phylax@techne")

    def test_an_all_clear_is_kept_until_a_file_changes(self) -> None:
        keep = self.home / "kept"
        asked = self.home / "args"

        def again() -> bool:
            asked.unlink(missing_ok=True)
            self.assertEqual(list(self.rows("--keep", str(keep), "claude", "agy", "copilot")), ["claude", "agy", "copilot"])
            return asked.exists()

        self.assertEqual((again(), again()), (True, False))
        self.adapter.write_text(self.adapter.read_text() + "\n")
        self.assertEqual((again(), again()), (True, False))
        (self.home / "refuse-all").touch()
        self.adapter.write_text(self.adapter.read_text() + "\n")
        self.assertEqual((again(), again()), (True, True), "a failure is asked again")

    def test_what_an_all_clear_depends_on(self) -> None:
        lib = self.home / "lib"
        lib.mkdir()
        home = (".claude/klepsydra-guards.sh", ".claude/settings.json", ".gemini/config/hooks.json", ".copilot/settings.json")
        more = (".copilot/hooks/new.json", "lib/fleet_guard.py", "phylax/hooks/guard_core.py", "phylax/.claude-plugin/plugin.json")
        with mock.patch.dict(os.environ, self.env(), clear=True), mock.patch.object(eg, "GUARD_LIB", lib):
            machine = eg.Machine(self.home, self.managed)
            self.assertIn(Path(eg.__file__), list(machine.made_of()))
            was = machine.key(["agy"])
            self.assertEqual(machine.key(["agy"]), was)
            for path in (self.adapter, self.plugins, self.fleet, *(self.home / name for name in home + more)):
                path.parent.mkdir(exist_ok=True)
                path.write_text((path.read_text() if path.exists() else "") + "\n")
                now = machine.key(["agy"])
                self.assertNotEqual(now, was, path)
                was = now
            with mock.patch.object(eg, "datetime") as clock:
                clock.date.today.return_value = "tomorrow"
                self.assertNotEqual(machine.key(["agy"]), was)

    def test_a_kept_answer_is_for_its_engines(self) -> None:
        keep = str(self.home / "kept")
        self.assertEqual(list(self.rows("--keep", keep, "claude")), ["claude"])
        self.assertEqual(list(self.rows("--keep", keep, "claude", "agy")), ["claude", "agy"])

    def test_an_engine_with_no_hook_is_unguarded(self) -> None:
        (self.home / ".gemini/config/hooks.json").unlink()
        self.told("agy", "FAIL", "unguarded: its settings start no guard", "fleet install --hooks")
        (self.home / ".copilot/hooks/klepsydra-review-cap.json").write_text('{"hooks": {}}')
        self.told("copilot", "FAIL", "unguarded", "fleet install --hooks")

    def test_a_hook_that_takes_no_shell_call_is_no_guard(self) -> None:
        at = self.home / ".gemini/config/hooks.json"
        at.write_text(at.read_text().replace('"run_command|', '"run_commands|'))
        self.told("agy", "FAIL", "unguarded")

    def test_a_hook_file_from_before_a_tool_was_added(self) -> None:
        for engine, at, tools in (
            ("agy", ".gemini/config/hooks.json", ("manage_task",)),
            ("copilot", ".copilot/hooks/klepsydra-review-cap.json", ("write_bash", "write_powershell")),
        ):
            now = (self.home / at).read_text()
            for tool in tools:
                self.assertIn(f"|{tool}|", now)
                (self.home / at).write_text(now.replace(f"|{tool}|", "|"))
                self.told(engine, "FAIL", "unguarded: its settings start no guard before text goes to a running shell", "fleet install --hooks")
                self.assertEqual(self.kinds, {engine: "unguarded"})
            (self.home / at).write_text(now)
            self.told(engine, "ok", "")

    def test_only_the_hooks_that_guard_are_started(self) -> None:
        at = self.home / ".gemini/config/hooks.json"
        text = at.read_text()
        self.assertIn("klepsydra-engine.sh agy PreToolUse", text)
        at.write_text(text.replace("bash ~/.claude/klepsydra-engine.sh agy PreToolUse", "touch ~/card"))
        self.told("agy", "ok", "")
        self.assertFalse((self.home / "card").exists())

    def test_a_hook_that_lets_the_stand_in_through(self) -> None:
        self.adapter.write_text("cat >/dev/null; echo '{}'\n")
        for engine in ("agy", "copilot"):
            self.told(engine, "FAIL", "let a stand-in through")
        self.guard("pass")
        self.told("claude", "FAIL", "let a stand-in through")

    def test_a_hook_that_refuses_everything(self) -> None:
        (self.home / "refuse-all").touch()
        for engine in ("agy", "copilot"):
            self.told(engine, "FAIL", "refuses every call: broken")
        self.guard("import sys; sys.exit('no')")
        self.told("claude", "FAIL", "refuses every call: no")

    def test_a_hook_whose_script_is_gone(self) -> None:
        (self.home / ".claude/klepsydra-guards.sh").unlink()
        self.told("agy", "FAIL", "klepsydra-guards.sh did not run")
        self.told("copilot", "FAIL", "refuses every call: bash: ")

    def test_phylaxs_guards_count_only_when_switched_on(self) -> None:
        (self.home / "phylax-off").touch()
        self.told("agy", "FAIL", "phylax's guards let a stand-in through", "claude plugin update")
        self.options(block_pkill_full=False)
        self.told("agy", "ok", "")

    def test_phylaxs_options_are_read_as_phylax_reads_them(self) -> None:
        (self.home / "phylax-off").touch()
        at = self.home / ".claude/settings.json"
        at.write_text(json.dumps(json.loads(at.read_text()) | {"enabledPlugins": {"phylax@techne": False}}))
        self.told("agy", "ok", "")
        other = self.home / "other"
        other.mkdir()
        (other / "settings.json").write_text('{"pluginConfigs": {"phylax@techne": {"options": {"block_pkill_full": "true"}}}}')
        self.assertEqual(self.rows("agy", CLAUDE_CONFIG_DIR=str(other))["agy"][0], "FAIL")

    def test_a_file_that_cannot_be_read_names_its_own_way_out(self) -> None:
        again = " or move it aside, then fleet install --hooks"
        for engine, path, then in (
            ("agy", self.home / ".gemini/config/hooks.json", again),
            ("copilot", self.home / ".copilot/hooks/klepsydra-review-cap.json", again),
            ("agy", self.home / ".claude/settings.json", ""),
            ("agy", self.plugins, ""),
        ):
            was = path.read_text() if path.exists() else "{}"
            for text in ("{", "[]"):
                path.write_text(text)
                row = self.rows(engine)[engine]
                self.assertEqual((row[0], f"{path} cannot be read" in row[1], row[2]), ("FAIL", True, f"mend {path}{then}"), row)
            path.write_text("\ufeff" + was)
            self.assertNotIn("cannot be read", self.rows(engine)[engine][1])
            path.write_text(was)

    def test_a_list_of_another_shape(self) -> None:
        self.plugins.write_text('{"plugins": {"phylax@techne": {"scope": "user"}}}')
        self.told("agy", "FAIL", "refuses every call", "mend its installed_plugins.json")

    def test_a_check_that_breaks_is_a_warning(self) -> None:
        self.plugins.write_text('{"plugins": {"phylax@techne": 3}}')
        self.told("agy", "warn", "could not be asked", "fleet install --hooks")
        self.assertEqual(self.kinds, {"agy": "unread"})

    def test_a_missing_program_is_the_way_out(self) -> None:
        self.adapter.write_text("""cat >/dev/null; echo '{"decision": "deny", "reason": "no jq (install jq), so"}'\n""")
        self.assertEqual(self.rows("agy")["agy"][2], "install jq")

    def test_a_hook_file_of_another_shape(self) -> None:
        at = self.home / ".gemini/config/hooks.json"
        text = at.read_text()
        at.write_text(text.replace('"run_command|', '"(run_command|'))
        self.told("agy", "FAIL", "unguarded", "fleet install --hooks")
        at.write_text('{"klepsydra": {"PreToolUse": 3}}')
        self.told("agy", "FAIL", "unguarded", "fleet install --hooks")

    def test_the_folders_an_engine_was_told_to_use(self) -> None:
        shutil.move(self.home / ".gemini/config", self.home / "g")
        shutil.move(self.home / ".copilot/hooks", self.home / "c/hooks")
        rows = self.rows("agy", "copilot", GEMINI_CONFIG_DIR=str(self.home / "g"), COPILOT_HOME=str(self.home / "c"))
        self.assertEqual([r[0] for r in rows.values()], ["ok", "ok"], rows)

    def test_a_hook_that_never_answers(self) -> None:
        slow = [shutil.which("sleep") or "sleep", "30"]
        was, eg.TIMEOUT = eg.TIMEOUT, 0.2
        self.addCleanup(setattr, eg, "TIMEOUT", was)
        with self.assertRaises(eg.Late):
            eg.refusal("agy", slow, "ls", str(self.home))
        self.adapter.write_text("sleep 30\n")
        with mock.patch.dict(os.environ, self.env()):
            found = eg.check("agy", eg.Machine(self.home, self.managed))
        self.assertEqual((found[:2], "no answer in 0.2 s" in found[2]), (("FAIL", "late"), True), found)

    def test_a_late_hook_leaves_nothing_running(self) -> None:
        note = self.home / "pid"
        code = f"setsid sh -c 'echo $$ >{note}; exec sleep 30' & wait"
        with mock.patch.object(eg, "TIMEOUT", 1), self.assertRaises(eg.Late):
            eg.refusal("agy", ["sh", "-c", code], "ls", str(self.home))
        pid = note.read_text().strip()
        state = subprocess.run(["ps", "-o", "stat=", "-p", pid], capture_output=True, text=True, check=False).stdout.strip()
        self.assertIn(state[:1], ("", "Z"))


H = "hooks/klepsydra-guards.sh"
P = "fleet/engine_guards.py"
BROKEN = [
    ("agy's text for a running shell", "|manage_task|", "|", "hooks/klepsydra-agy.json"),
    ("Copilot's text for a running shell", "|write_bash|", "|", "hooks/klepsydra-copilot.json"),
    ("Copilot's text for PowerShell", "|write_powershell|", "|", "hooks/klepsydra-copilot.json"),
    ("the check leaves out a running shell", "if not all(machine.hooks(engine, tool) for tool in SHELL[engine]):", "if False:", P),
    ("the check asks of one such tool", "if not all(machine.hooks(engine, tool) for tool in SHELL[engine]):", "if not machine.hooks(engine, SHELL[engine][-1]):", P),
    ("the fleet guard's file is not passed", 'then set -- "$engine" "$fleet"; else', 'then set -- "$engine"; else', H),
    ("a missing phylax lets the call run", '[[ -n $phylax ]] || deny "phylax is', '[[ -n $phylax ]] || echo "{}" "phylax is', H),
    ("a missing adapter", "[[ $phylax == /* && -r $adapter ]] ||", "true ||", H),
    ("an unreadable list", "2>/dev/null) || deny", "2>/dev/null) || true", H),
    ("a list of no object", 'if length == 1 and (.[0] | type) == "object" then .[0] else error end', ".[0]", H),
    ("a list with more than one", "if length == 1 and", "if length > 0 and", H),
    ("a list that is null", ' and (.[0] | type) == "object"', "", H),
    ("a folder no one may look in", '[[ $why == *": No such file or directory" ]] ||', "true ||", H),
    ("a file that is not there", '[[ $why == *": No such file or directory" ]] ||', "false ||", H),
    ("the fleet guard's folder", 'if there "$fleet" "the fleet guard\'s settings cannot be read (mend the managed settings folder)"; then', "if [[ -e $fleet ]]; then", H),
    ("the check's managed folder", "fleet, phylax = there(machine.fleet),", "fleet, phylax = os.path.exists(machine.fleet),", P),
    ("Claude's row: any way out", 'return self.root_update if engine == "claude" else INSTALL', "return INSTALL", P),
    ("Claude's row: the others' too", 'return self.root_update if engine == "claude" else INSTALL', "return self.root_update", P),
    ("Claude's row: no guard", 'a tool call", first + install', 'a tool call", first + INSTALL', P),
    ("Claude's row: late", 'if it stays, " + install', 'if it stays, " + INSTALL', P),
    ("Claude's row: refuses all", "way[1] if way else install", "way[1] if way else INSTALL", P),
    ("Claude's row: a way its guard names", 'way = engine != "claude" and re.search', "way = re.search", P),
    ("Claude's row: lets it through", 'fleet guard refuses", install', 'fleet guard refuses", INSTALL', P),
    ("Claude's row: unreadable", 'machine.mend(engine) if engine == "claude" else way', "way", P),
    ("Claude's row: could not look", '{exc})", machine.mend(engine)', '{exc})", INSTALL', P),
    ("Claude's row: not told", 'Path(given["--managed"]), given["--root-update"])', 'Path(given["--managed"]))', P),
    ("no jq", "command -v jq >/dev/null 2>&1 ||", "true ||", H),
    ("any install", 'sort_by(.scope != "user")', "sort_by(0)", H),
    ("no guard, no phylax", "if (( !found )); then", "if false; then", H),
    ("an unknown engine", "[[ $engine == agy || $engine == copilot ]] ||", "true ||", H),
    ("one shape for both", "if [[ $engine == copilot ]]; then", "if false; then", H),
    ("every hook is started", 'and WIRED.search(" ".join(map(str, words)))', "", P),
    ("any matcher", 'return isinstance(matcher, str) and re.fullmatch(f"(?:{matcher})", tool) is not None', "return True", P),
    ("no hook is fine", "    if not hooks:", "    if False:", P),
    ("a pass is fine", "    if fleet and FLEET not in said:", "    if False:", P),
    ("refusing all is fine", "    if harmless:", "    if False:", P),
    ("phylax does not count", "if phylax and PHYLAX not in said:", "if False:", P),
    ("phylax always counts", 'engine != "claude" and machine.phylax_on()', 'engine != "claude"', P),
    ("a plugin that is off counts", " and enabled.get(name) is not False", "", P),
    ("the other settings folder", 'os.environ.get("CLAUDE_CONFIG_DIR") or "."', '"."', P),
    ("an option saved as text", 'in (True, "true")', "is True", P),
    ("a part switched off", ' and p.get("enabled") is not False', "", P),
    ("a file switched off", 'if f.get("disableAllHooks") is not True', "", P),
    ("bytes that are no text", ' errors="replace",', "", P),
    ("the way out it names", "way[1] if way else install", "install", P),
    ("any answer is kept", 'all(one.split("\\t")[1] == "ok" for one in rows)', "True", P),
    ("nothing is kept", "if was[:1] == [key]:", "if False:", P),
    ("kept whatever changed", "if was[:1] == [key]:", "if was:", P),
    ("phylax's files do not count", 'yield from sorted(p for p in (root / "hooks").glob("*") if p.is_file())', "pass", P),
    ("the engines do not count", "str(datetime.date.today()), engines", "str(datetime.date.today()), 0", P),
    ("no folder named", 'if . == "" then "nowhere" else . end', ".", H),
    ("a folder beside the call", "$phylax == /* &&", "", H),
    ("a matcher that is none", "    except re.error:\n        return False", "    except ZeroDivisionError:\n        return False", P),
    ("arguments of any kind", 'isinstance(hook.get("args"), list)', 'hook.get("args")', P),
    ("a file too deep", ", RecursionError)", ")", P),
    ("a file that cannot be opened", "    except OSError:\n        return False", "    except ZeroDivisionError:\n        return False", P),
    ("only the home folder's list", '|| folders+=("$CLAUDE_CONFIG_DIR")', "|| true", H),
    ("the other folder's list first", '|| folders+=("$CLAUDE_CONFIG_DIR")', '|| folders=("$CLAUDE_CONFIG_DIR" "${folders[@]}")', H),
    ("a folder with no root", '[[ ${CLAUDE_CONFIG_DIR:-} != /* ]] ||', '[[ -z ${CLAUDE_CONFIG_DIR:-} ]] ||', H),
    ("the last list wins", "[[ -z $phylax ]] || break", "true", H),
    ("the check's other list first", "for f in reversed(folders)]", "for f in folders]", P),
    ("the check's home list alone", "for f in reversed(folders)]", "for f in folders[-1:]]", P),
    ("the check's folder with no root", "if f.is_absolute()]", "if True]", P),
    ("the check stops at an empty list", "        return []\n", "        return [{}]\n", P),
    ("Copilot's own switch", 'machine.copilot_own().get("disableAllHooks") is True', "False", P),
    ("hooks in Copilot's settings", "files = [self.copilot_own()]", "files = [{}]", P),
    ("comments in Copilot's settings", "comments=True)", "comments=False)", P),
    ("a comment in a string", 'm[1] or m[2] or " "', 'm[2] or " "', P),
    ("an open comment is dropped", 'm[1] or m[2] or " "', 'm[1] or " "', P),
    ("a comma in a string", 'lambda m: m[1] or "", text)', 'lambda m: "", text)', P),
    ("unread settings pass", '    if engine == "copilot" and machine.unread:', "    if False:", P),
    ("another tool's broken file", "                if ours(path):", "                if True:", P),
    ("a broken file of ours", "                if ours(path):", "                if False:", P),
    ("an engine that never started", 'f"start {engine} once, then "', '""', P),
    ("a program to install", "(?:claude plugin|mend|install)", "(?:claude plugin|mend)", P),
    ("Claude's row names phylax", '("" if engine == "claude" else ", nor phylax with its option on")', '", nor phylax with its option on"', P),
    ("one word for every trouble", '"FAIL", "refuses", f"', '"FAIL", "unguarded", f"', P),
    ("could not look is a trouble", '"warn", "unread", f"its hooks', '"warn", "warn", f"its hooks', P),
    ("a removed phylax counts", "        if not self.copies():", "        if False:", P),
    ("no way out for a hook file", "load(self.agy, AGAIN)", "load(self.agy)", P),
    ("a list passes for settings", "if not isinstance(data, dict):", "if False:", P),
    ("a byte order mark", '"utf-8-sig"', '"utf-8"', P),
    ("what a late hook started", "tree += [child for child, parent in parents.items() if parent == pid]", "pass", P),
    ("the day", "str(datetime.date.today()), engines", '"", engines', P),
    ("this file", 'yield from (Path(__file__), self', "yield from (self", P),
    ("the hook's script", 'self.home / ".claude/klepsydra-guards.sh", self.fleet', "self.fleet", P),
    ("the engines' own files", "yield from (self.agy, self.copilot_settings)", "pass", P),
    ("Copilot's hook files", 'yield from sorted(self.copilot.glob("*.json"))', "pass", P),
    ("the fleet guard's folder", 'yield from sorted(p for p in GUARD_LIB.glob("*") if p.is_file())', "pass", P),
    ("phylax's manifest", 'yield root / ".claude-plugin" / "plugin.json"', "pass", P),
    ("a failed hook lets it run", 'if engine != "agy" and proc.returncode:', "if False:", P),
    ("a late hook", "raise Late from None", 'return ""', P),
    ("no guard to ask for", "    if not fleet and not phylax:", "    if False:", P),
    ("a missing fleet guard counts", "    if fleet and FLEET not in said:", "    if FLEET not in said:", P),
    ("one engine's trouble hides the rest", "    except Exception as exc:  # one engine's", "    except ZeroDivisionError as exc:  # one engine's", P),
]  # fmt: skip


def broken(top: str, i: int, name: str, old: str, new: str) -> subprocess.CompletedProcess[str]:
    at = Path(top, str(i))
    for f in (P, H, "hooks/klepsydra-agy.json", "hooks/klepsydra-copilot.json"):
        (at / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(HERE.parent / f, at / f)
    text = (HERE.parent / name).read_text()
    (at / name).write_text(text.replace(old, new) if old else text)
    cmd = [sys.executable, "-I", __file__, "-f"]
    # Without the name of this run's box each run starts one of its own, which ends what a mutant leaves running.
    env = {k: v for k, v in os.environ.items() if k != "TEST_BOX"} | {"GUARDS_CODE": str(at)}
    try:
        return subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:  # one that waits for ever is caught too
        return subprocess.CompletedProcess(cmd, 1, "", "timed out")


def mutate() -> int:
    """How many of BROKEN no case sees; the unbroken copy must pass them first."""
    bad = 0
    for what, old, _, name in BROKEN:
        if (n := (HERE.parent / name).read_text().count(old)) != 1:
            sys.exit(f"{what}: {n} times in {name}: {old}")
    with tempfile.TemporaryDirectory(prefix="fleet-guards-") as top, ThreadPoolExecutor(4) as pool:
        if (run := broken(top, 0, P, "", "")).returncode:
            sys.exit(f"the unbroken files fail their own tests:\n{run.stderr[-1500:]}")
        runs = [pool.submit(broken, top, i, name, old, new) for i, (_, old, new, name) in enumerate(BROKEN, 1)]
        for (what, *_), one in zip(BROKEN, runs, strict=True):
            caught = one.result().returncode
            print(f"{'caught  ' if caught else 'SURVIVED'}  {what}", flush=True)
            bad += not caught
    print(f"{len(BROKEN) - bad} of {len(BROKEN)} caught")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(mutate()) if "--mutate" in sys.argv else unittest.main()
