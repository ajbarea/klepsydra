"""What a worker's environment holds: none of what a tmux server, or the shell that starts a
worker, has to send its requests elsewhere, sign them otherwise or lead them through a proxy.

`fleet launch` with the real launcher, the wall's own start of each tool, `fleet delegate` in both modes and
`fleet headless`, on a tmux server whose environment sets every such variable. Stand-ins for
claude, agy, copilot, ant and wt.exe write down what they were given.

Run: python3 -I fleet/test_worker_env.py [--mutate] [CLASS[.TEST]...]"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import warnings
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE / "tests"))
import isolate  # noqa: E402

isolate.here()  # before anything reads a default: never this machine's own fleet
TMP = Path.home().parent
SOCK = f"workerenv-{os.getpid()}"
CFG, API, BIN, REC = (TMP / d for d in ("cfg", "api", "bin", "rec"))

# Written out here, not read from the code under test. Claude Code's docs name each one:
# research(2026-12): code.claude.com/docs/en/env-vars, /network-config, /authentication;
# platform.claude.com/docs/en/manage-claude/wif-reference
CLOUDS = ("ANTHROPIC_AWS", "ANTHROPIC_GOOGLE_CLOUD", "BEDROCK", "FOUNDRY", "MANTLE", "VERTEX")
SIGNS = """ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN ANTHROPIC_PROFILE ANTHROPIC_CONFIG_DIR ANTHROPIC_CUSTOM_HEADERS
ANTHROPIC_FEDERATION_RULE_ID ANTHROPIC_IDENTITY_TOKEN ANTHROPIC_IDENTITY_TOKEN_FILE ANTHROPIC_ORGANIZATION_ID
ANTHROPIC_SERVICE_ACCOUNT_ID ANTHROPIC_WORKSPACE_ID CLAUDE_CODE_OAUTH_TOKEN CLAUDE_CODE_OAUTH_REFRESH_TOKEN
CLAUDE_CODE_OAUTH_SCOPES ANTHROPIC_AWS_API_KEY ANTHROPIC_FOUNDRY_API_KEY ANTHROPIC_FOUNDRY_AUTH_TOKEN
AWS_BEARER_TOKEN_BEDROCK CLAUDE_CODE_CLIENT_CERT CLAUDE_CODE_CLIENT_KEY CLAUDE_CODE_CLIENT_KEY_PASSPHRASE""".split()
SENDS = """ANTHROPIC_BASE_URL ANTHROPIC_AWS_BASE_URL ANTHROPIC_AWS_WORKSPACE_ID ANTHROPIC_BEDROCK_BASE_URL
ANTHROPIC_BEDROCK_MANTLE_BASE_URL ANTHROPIC_FOUNDRY_BASE_URL ANTHROPIC_FOUNDRY_RESOURCE ANTHROPIC_GOOGLE_CLOUD_BASE_URL
ANTHROPIC_GOOGLE_CLOUD_LOCATION ANTHROPIC_GOOGLE_CLOUD_PROJECT ANTHROPIC_GOOGLE_CLOUD_WORKSPACE_ID
ANTHROPIC_VERTEX_BASE_URL ANTHROPIC_VERTEX_PROJECT_ID CLAUDE_CODE_GOOGLE_CREDENTIAL_HOSTS
CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST""".split() + [f"CLAUDE_CODE_{v}" for c in CLOUDS for v in (f"USE_{c}", f"SKIP_{c}_AUTH")]
WAYS = """HTTP_PROXY HTTPS_PROXY ALL_PROXY NO_PROXY http_proxy https_proxy all_proxy no_proxy CLAUDE_CODE_PROXY_RESOLVES_HOSTS
CLAUDE_CODE_CERT_STORE NODE_EXTRA_CA_CERTS NODE_TLS_REJECT_UNAUTHORIZED""".split()
OUTSIDE = {n: f"outside-{n}" for n in SIGNS + SENDS + WAYS}
# What agy and Copilot must not get either, though a Claude session may.
# research(2026-12): `copilot help environment`
ENGINES = {n: f"engine-{n}" for n in """COPILOT_GITHUB_TOKEN GH_TOKEN GITHUB_TOKEN GH_HOST COPILOT_GH_HOST GEMINI_API_KEY GOOGLE_API_KEY
COPILOT_PROVIDERS_CONFIG COPILOT_PROVIDER_BASE_URL COPILOT_PROVIDER_API_KEY COPILOT_PROVIDER_API_KEY_COMMAND
COPILOT_PROVIDER_BEARER_TOKEN COPILOT_PROVIDER_HEADERS""".split()}

DUMP = """#!/usr/bin/env python3
import json, os, sys, time
name = os.path.basename(sys.argv[0])
if "--version" in sys.argv:
    print("2.1.352 (Claude Code)")
    sys.exit()
if name == "agy" and {"models", "/quota"} & {*sys.argv}:  # the launcher asks before it starts one
    sys.exit(1)
out = os.path.join(os.environ["REC"], name)
with open(out + ".part", "w") as f:
    json.dump(dict(os.environ), f)
os.replace(out + ".part", out)
if name == "claude" and "-p" in sys.argv:
    sys.stdin.read()
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.1,
        "duration_ms": 1, "num_turns": 1, "session_id": "s", "result": "FINAL REPORT: done"}))
elif "-p" in sys.argv:
    print("an answer")
else:
    time.sleep(600)
"""


def tmux(*args: str, **env: str) -> str:
    r = subprocess.run(["tmux", "-L", SOCK, *args], check=True, capture_output=True, text=True, env=os.environ | env)
    return r.stdout.strip()


def script(name: str, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    """A fleet script from a shell that holds every variable of OUTSIDE."""
    return subprocess.run(["bash", str(ROOT / name), *args], capture_output=True, text=True, timeout=120,
        env=os.environ | OUTSIDE | ENGINES | env, stdin=subprocess.DEVNULL, check=False)  # fmt: skip


def settings(folder: Path, **env: str) -> None:
    (folder / "settings.json").write_text(json.dumps({"env": env} | ({"apiKeyHelper": "ant token"} if folder == API else {})), encoding="utf-8")


def setUpModule() -> None:
    for d in (CFG, API, BIN, REC, TMP / "own", TMP / "state" / "log", TMP / "none"):
        d.mkdir(parents=True, exist_ok=True)
    for name in ("claude", "agy", "copilot"):
        (BIN / name).write_text(DUMP, encoding="utf-8")
    (BIN / "ant").write_text("#!/bin/sh\necho token\n", encoding="utf-8")
    (BIN / "tmux").write_text(f'#!/bin/bash\nprintf "%s\\n" "$*" >>"$REC/argv"\nexec {shutil.which("tmux")} "$@"\n', encoding="utf-8")
    (BIN / "wt.exe").write_text(
        '#!/usr/bin/env bash\nwhile [[ $1 != -e ]]; do shift; done; shift\n'
        'TERM=xterm-256color script -qfc "$(printf \'%q \' "$@")" /dev/null >/dev/null 2>&1 </dev/null &\n', encoding="utf-8")  # fmt: skip
    for f in BIN.iterdir():
        f.chmod(0o755)
    (TMP / "rules.md").write_text("Be brief.\n", encoding="utf-8")
    (TMP / "brief.md").write_text("Do the thing.\n", encoding="utf-8")
    (TMP / "hostname").write_text("testhost\n", encoding="utf-8")
    repo = TMP / "repo"
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    repo.mkdir()
    subprocess.run([*git, "init", "-q", "-b", "main", "."], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    os.environ |= {
        "FLEET_SOCK": SOCK, "KLEPSYDRA_TMUX_SOCKET": SOCK, "FLEET_STATE": str(TMP / "state"), "REC": str(REC),
        "FLEET_DIR": str(TMP), "FLEET_SCOPE": "0", "FLEET_SYSTEMD_RUN": "none", "FLEET_MIN_AVAIL_MB": "1", "FLEET_PRS": "0",
        "FLEET_MAX_WORKERS": "99", "FLEET_CAP_CONF": str(TMP / "none" / "cap.conf"), "FLEET_GH": "false",
        "FLEET_CLAUDE": str(BIN / "claude"), "KLEPSYDRA_CLAUDE": str(BIN / "claude"), "FLEET_ANT": str(BIN / "ant"),
        "FLEET_AGY": str(BIN / "agy"), "FLEET_AGY_MODELS": "gemini-4-hydrogen-high", "FLEET_SEND_CMD": "true",
        "FLEET_DEFAULT_CONFIG": str(CFG), "FLEET_ACCOUNTS": str(CFG), "FLEET_HEADLESS_CONFIG": str(API),
        "FLEET_HOOK_DIR": str(ROOT / "hooks"), "FLEET_LAUNCHER": str(ROOT / "hooks" / "klepsydra-launch.sh"),
        "FLEET_READY_WAIT": "1", "FLEET_TURN_WAIT": "1", "FLEET_LAUNCH_DEADLINE": "15",
        "KLEPSYDRA_AGY": str(BIN / "agy"), "KLEPSYDRA_COPILOT": str(BIN / "copilot"), "KLEPSYDRA_RULES_SRC": str(TMP / "rules.md"),
        "KLEPSYDRA_AGY_RULES": str(TMP / "none" / "rules.md"), "KLEPSYDRA_AGY_LOCK": str(ROOT / "hooks" / "klepsydra-agy-locked.json"),
        "KLEPSYDRA_WT": str(BIN / "wt.exe"), "WSL_DISTRO_NAME": "Test", "KLEPSYDRA_HOSTNAME": str(TMP / "hostname"),
        "KLEPSYDRA_TMUX_CONF": "/dev/null",
    }  # fmt: skip
    # The server a session with all of them started: every later pane begins with its environment.
    tmux("-f", "/dev/null", "new-session", "-d", "-s", "fleet", "-x", "200", "-y", "50", "sleep 100000", **OUTSIDE, **ENGINES)


def tearDownModule() -> None:
    subprocess.run(["tmux", "-L", SOCK, "kill-server"], capture_output=True, check=False)
    subprocess.run(["chmod", "-R", "u+w", str(TMP / "state")], capture_output=True, check=False)


class Env(unittest.TestCase):
    def setUp(self):
        settings(CFG)
        settings(API)
        for f in REC.iterdir():
            f.unlink()

    def given(self, engine: str, said: object = "") -> dict[str, str]:
        for _ in range(100):
            if (REC / engine).exists():
                return json.loads((REC / engine).read_text(encoding="utf-8"))
            time.sleep(0.1)
        self.fail(f"{engine} never started: {said}")

    def assertClean(self, env: dict[str, str], *more: str):
        self.assertEqual({n for n, v in env.items() if v.startswith(("outside-", *more))}, set())
        self.assertIn("HOME", env)

    def test_the_server_itself_holds_them(self):
        got = dict(x.split("=", 1) for x in tmux("show-environment", "-g").splitlines() if "=" in x)
        self.assertEqual({n: got.get(n) for n in OUTSIDE | ENGINES}, OUTSIDE | ENGINES)

    def test_launch(self):
        r = script("fleet/launch.sh", "w1", str(TMP / "brief.md"))
        env = self.given("claude", r)
        self.assertClean(env)
        self.assertEqual(env["KLEPSYDRA_AGENT"], "w1")

    def test_launch_drops_them_whatever_opens_the_window(self):
        stub = BIN / "launcher"
        stub.write_text('#!/bin/sh\ntimeout 2 bash -c "$KLEPSYDRA_CLAUDE" >/dev/null 2>&1 </dev/null\n', encoding="utf-8")
        r = script("fleet/launch.sh", "w3", str(TMP / "brief.md"), FLEET_LAUNCHER=str(stub))
        self.assertClean(self.given("claude", r))

    def test_launch_with_a_proxy_in_the_settings_is_not_refused(self):
        settings(CFG, HTTPS_PROXY="http://proxy.example:8080", ANTHROPIC_BASE_URL="https://gateway.example")
        r = script("fleet/launch.sh", "w2", str(TMP / "brief.md"))
        self.assertClean(self.given("claude", r))  # Claude Code itself reads its settings

    def test_the_walls_own_start(self):
        r = script("hooks/klepsydra-launch.sh", "new", str(TMP / "repo"))
        self.assertClean(self.given("claude", r))

    def test_the_walls_own_start_of_an_engine(self):
        keep = {"HTTPS_PROXY": "http://user:pa ss@proxy.example:8080", "NODE_EXTRA_CA_CERTS": "/etc/ca.pem"}
        settings(own := TMP / "own", **keep, ANTHROPIC_BASE_URL="https://gateway.example", GH_TOKEN="x")
        for tool, model in (("agy", "gemini-4-hydrogen-high"), ("copilot", "auto")):
            for folder, want in ((CFG, {}), (own, keep)):
                with self.subTest(tool, want=want):
                    (REC / tool).unlink(missing_ok=True)
                    r = script("hooks/klepsydra-launch.sh", "new", str(TMP / "repo"), tool, model, FLEET_DEFAULT_CONFIG=str(folder))
                    env = self.given(tool, r)
                    self.assertClean(env, "engine-")
                    self.assertEqual({n: env[n] for n in (*keep, "ANTHROPIC_BASE_URL", "GH_TOKEN") if n in env}, want)
        self.assertNotIn("proxy.example", tmux("list-panes", "-a", "-F", "#{pane_start_command}"), "an address with a password is on no command line")

    def test_headless(self):
        r = script("fleet/headless.sh", "job1", str(TMP / "brief.md"), "--repo", str(TMP / "repo"), "--wait")
        env = self.given("claude", r)
        self.assertClean(env)
        self.assertEqual(env["CLAUDE_CONFIG_DIR"], str(API))

    def test_a_delegate_in_print_mode(self):
        r = script("fleet/delegate.sh", "--engine", "agy", "--dir", str(TMP / "repo"), str(TMP / "brief.md"))
        self.assertIn("status=ok", r.stdout, r.stderr)
        self.assertClean(self.given("agy", r), "engine-")

    def lane(self, **env: str) -> tuple[dict[str, str], str]:
        p = subprocess.Popen(["bash", str(HERE / "delegate.sh"), "--interactive", "--engine", "agy", "--dir", str(TMP / "repo"), str(TMP / "brief.md")],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=os.environ | OUTSIDE | ENGINES | {"PATH": f"{BIN}:{os.environ['PATH']}"} | env)  # fmt: skip
        try:  # the stand-in never shows a prompt, which the script would wait a minute for
            env = self.given("agy")
            return env, tmux("list-panes", "-s", "-t", "engines", "-F", "#{pane_start_command}")
        finally:
            p.kill()
            p.communicate()
            tmux("kill-session", "-t", "engines")

    def test_a_delegate_in_a_window(self):
        self.assertClean(self.lane()[0], "engine-")

    def test_a_delegate_keeps_the_proxy_the_settings_name_and_only_that(self):
        keep = {"HTTPS_PROXY": "http://user:pa ss@proxy.example:8080", "NODE_EXTRA_CA_CERTS": "/etc/ca.pem"}
        settings(CFG, **keep, ANTHROPIC_BASE_URL="https://gateway.example", OTHER="x")
        r = script("fleet/delegate.sh", "--engine", "agy", "--dir", str(TMP / "repo"), str(TMP / "brief.md"))
        one = self.given("agy", r)
        (REC / "agy").unlink()
        settings(CFG, HTTP_PROXY="http://another.example")
        settings(own := TMP / "own", **keep)  # the caller's folder, not the one the tmux server knows
        two, command = self.lane(FLEET_DEFAULT_CONFIG=str(own))
        for env in (one, two):
            self.assertClean(env)
            self.assertEqual({n: env.get(n) for n in (*keep, "ANTHROPIC_BASE_URL", "OTHER")}, keep | {"ANTHROPIC_BASE_URL": None, "OTHER": None})
        self.assertNotIn("proxy.example", command, "an address with a password is on no command line")
        self.assertIn("new-", (REC / "argv").read_text(encoding="utf-8"), "what tmux was given is on record")
        self.assertNotIn("proxy.example", (REC / "argv").read_text(encoding="utf-8"))
        self.assertNotIn("proxy.example", tmux("show-environment", "-g"))

    def test_the_launchers_list_is_lib_shs(self):
        blocks = [re.search(r"^# --- outside api: .*?^# --- end outside api ---$", (ROOT / f).read_text(encoding="utf-8"), re.M | re.S)
            for f in ("fleet/lib.sh", "hooks/klepsydra-launch.sh")]  # fmt: skip
        self.assertEqual(*(b and b[0] for b in blocks))
        self.assertIsNotNone(blocks[0])


# (file, what, instead, the test that must then fail)
MUTANTS = [
    ("fleet/launch.sh", "${NO_KEY_ENV}", "", "Env.test_launch_drops_them_whatever_opens_the_window"),
    ("hooks/klepsydra-launch.sh", 'cmd="env ${NO_KEY_ENV}$cmd"', ":", "Env.test_the_walls_own_start"),
    ("fleet/headless.sh", 'read -ra envargs <<<"$NO_KEY_ENV"', "envargs=()", "Env.test_headless"),
    ("hooks/klepsydra-launch.sh", "if [[ $tool == agy || $tool == copilot ]]; then", "if [[ $tool == agy ]]; then", "Env.test_the_walls_own_start_of_an_engine"),
    ("hooks/klepsydra-launch.sh", "if [[ $tool == agy || $tool == copilot ]]; then", "if [[ $tool == copilot ]]; then", "Env.test_the_walls_own_start_of_an_engine"),
    ("hooks/klepsydra-launch.sh", "env FLEET_DEFAULT_CONFIG=%q bash %q __engine %s' \"$DEFAULT_CONFIG\"", "bash %q __engine %s'", "Env.test_the_walls_own_start_of_an_engine"),
    ("fleet/lib.sh", '"${ENGINE_ENV[@]}" "${!COPILOT_PROVIDER@}"', '"${ENGINE_ENV[@]}"', "Env.test_a_delegate_in_print_mode"),
    ("fleet/lib.sh", '"${ENGINE_ENV[@]}" "${!COPILOT_PROVIDER@}"', '"${!COPILOT_PROVIDER@}"', "Env.test_a_delegate_in_print_mode"),
    ("fleet/lib.sh", '  unset -v "${API_ENV[@]}" "${NET_ENV[@]}"', "  unset -v", "Env.test_a_delegate_in_print_mode"),
    ("fleet/delegate.sh", '    engine_env "$FLEET_DEFAULT_CONFIG"\n    export -n', "    export -n", "Env.test_a_delegate_in_a_window"),
    ("fleet/lib.sh", 'export "${net_kept[@]}"', ":", "Env.test_a_delegate_keeps_the_proxy_the_settings_name_and_only_that"),
    ("fleet/delegate.sh", 'FLEET_DEFAULT_CONFIG="$FLEET_DEFAULT_CONFIG" bash', "bash", "Env.test_a_delegate_keeps_the_proxy_the_settings_name_and_only_that"),
    ("fleet/delegate.sh", '-u KERYX_VOICE \\\n    FLEET_DEFAULT', '-u KERYX_VOICE "$(engine_env "$FLEET_DEFAULT_CONFIG"; env | grep PROXY=)" \\\n    FLEET_DEFAULT', "Env.test_a_delegate_keeps_the_proxy_the_settings_name_and_only_that"),
    ("fleet/lib.sh", '--args "${NET_ENV[@]}"', '--args "${NET_ENV[@]}" "${API_ENV[@]}"', "Env.test_a_delegate_keeps_the_proxy_the_settings_name_and_only_that"),
]  # fmt: skip


class MutantTexts(unittest.TestCase):
    def test_each_is_in_its_file_once(self):
        """Said before a push too: only CI runs --mutate (#1303)."""
        for file, old, _, _ in MUTANTS:
            with self.subTest(file=file, old=old):
                self.assertEqual((ROOT / file).read_text(encoding="utf-8").count(old), 1)


def mutate() -> int:
    """Each mutant in a copy of the repo's scripts, whose own copy of this suite must then fail."""
    bad = 0
    for file, old, new, test in MUTANTS:
        with tempfile.TemporaryDirectory(dir=TMP) as d:
            for top in ("fleet", "hooks"):
                shutil.copytree(ROOT / top, Path(d) / top, symlinks=True)
            f = Path(d) / file
            src = f.read_text(encoding="utf-8")
            if src.count(old) != 1:
                print(f"STALE  {file}: {old!r} is there {src.count(old)} times")
                bad += 1
                continue
            f.write_text(src.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, "-I", str(Path(d) / "fleet" / Path(__file__).name), test], capture_output=True, text=True, check=False)
            if r.returncode and re.search(r"FAILED \(", r.stderr):
                print(f"killed {file}: {old!r}")
            else:
                print(f"LIVES  {file}: {old!r}\n{r.stderr[-1500:]}")
                bad += 1
    print(f"{len(MUTANTS) - bad} of {len(MUTANTS)} mutants killed")
    return 1 if bad else 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--mutate"]:
        sys.exit(mutate())
    warnings.simplefilter("error")
    unittest.main()
