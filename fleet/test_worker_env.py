"""What a worker's environment holds: none of what a tmux server, or the shell that starts a
worker, has to send its requests elsewhere, sign them otherwise or lead them through a proxy.
agy and Copilot get less: the names on a list (ENGINE_KEEP), however they are started.

`fleet launch` with the real launcher, the wall's own start of each tool, `fleet delegate` in both modes and
`fleet headless`, on a tmux server whose environment sets every such variable. Stand-ins for
claude, agy, copilot, ant and wt.exe write down what they were given.

Run: python3 -I fleet/test_worker_env.py [--mutate [TEXT...]] [CLASS[.TEST]...]"""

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
from concurrent.futures import ThreadPoolExecutor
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
COPILOT_PROVIDER_BEARER_TOKEN COPILOT_PROVIDER_HEADERS COPILOT_ALLOW_ALL BASH_ENV NODE_OPTIONS PLANTED_BY_NOBODY planted_too""".split()}
# Names bash cannot unset, and what it makes of `export -f planted`; that value spans lines, and holds a name of its own.
FUNCTION = {"odd.name": "engine-odd", "odd-name": "engine-odd", "BASH_FUNC_planted%%": "() {  echo planted\nPLANTED_INSIDE=engine-inside\n}"}
# What an engine must get, written out by where it comes from: the user's shell and desktop, and the engines' own.
SHELL = """PATH HOME USER LOGNAME SHELL TERM COLORTERM LANG LANGUAGE LC_ALL LC_TIME TZ TMPDIR PWD XDG_CONFIG_HOME XDG_DATA_HOME
XDG_STATE_HOME XDG_CACHE_HOME XDG_RUNTIME_DIR DISPLAY WAYLAND_DISPLAY WSL_DISTRO_NAME WSL_INTEROP WSLENV DBUS_SESSION_BUS_ADDRESS
TERM_PROGRAM TERM_PROGRAM_VERSION NO_COLOR TMUX TMUX_PANE SHLVL BROWSER EDITOR VISUAL SSH_CONNECTION SSH_CLIENT SSH_TTY
COPILOT_HOME COPILOT_CACHE_HOME COPILOT_AUTO_UPDATE GEMINI_CONFIG_DIR AGY_CLI_DISABLE_AUTO_UPDATE GH_CONFIG_DIR""".split()
# And what the hooks outside this repo read: phylax's switches (its hooks.json and plugin.json) and keryx's (config.py, hook.py).
OTHERS = [f"CLAUDE_PLUGIN_OPTION_{n}" for n in """BLOCK_ATTRIBUTION_TRAILERS BLOCK_COMMITS_MD WARN_MAIN_CHECKOUT_COMMIT BLOCK_SECRETS
BLOCK_LONG_BODIES BLOCK_SKIPPED_HOOKS BLOCK_PIPED_GATE BLOCK_BACKGROUND_LOOPS BLOCK_PKILL_FULL REQUIRE_SUBAGENT_MODEL EMAIL_GREETING
EMAIL_TIMEZONE CHECK_SENT_DRAFTS RESTART_ON_UPDATE BUDGET_MODE BUDGET_LEAN_PACE BUDGET_LEAN_USED BUDGET_FRUGAL_PACE BUDGET_FRUGAL_USED
BUDGET_STATE_FILE""".split()] + [f"KERYX_{n}" for n in """ENABLED VOICE DISTINCT_VOICES SPEAK_ONLY SPEED LOUDNESS MODEL OLLAMA_HOST
KEEP_ALIVE MIN_FREE_RAM_MB MIN_FREE_VRAM_MB DUCK_APPS DUCK_RATIO SPEAKING_SIGNAL REPLY_CLIPS AUDIO_DIR LOG_LEVEL""".split()] + [
    "PHYLAX_BUDGET", "PHYLAX_BUDGET_ROLE", "TRACEPARENT", "CLAUDE_CODE_ENTRYPOINT"]  # fmt: skip
# What every bash has. One string: a secret scanner takes a quoted PWD and the name after it for a password.
BASH_OWN = {*"PATH HOME PWD SHLVL".split()}
# One of each of the hooks' groups, planted for every start: they must arrive there too.
HOOKS = {n: f"kept-{n}" for n in ("KLEPSYDRA_CAST", "KLEPSYDRA_ASK_WATCH", "FLEET_REVIEW_CAP", "KERYX_ENABLED", "CLAUDE_PLUGIN_OPTION_BLOCK_SECRETS", "GH_CONFIG_DIR")}
# The files the engines' hooks run (hooks/klepsydra-agy.json, klepsydra-copilot.json), and agy's status line.
HOOK_FILES = ("hooks/klepsydra-engine.sh", "hooks/klepsydra-fleet.sh", "hooks/klepsydra-pr-gate.sh", "hooks/klepsydra-copilot-error.sh",
    "hooks/klepsydra-guards.sh", "statusline/klepsydra-statusline.sh", "fleet/push-guard.sh", "fleet/review_queue.py")  # fmt: skip
# Read there with a default, yet not for an engine: why.
NOT_KEPT = {
    "EPOCHREALTIME": "bash's own clock",
    "FLEET_REVIEW_CAP_TTL": "the hook sets it for the call it makes",
    "FLEET_REVIEW_CAP_TIMEOUT": "the hook sets it for the call it makes",
    "REGISTRY": "too common a name; the hook finds the file under FLEET_STATE",
    "GIT_DIR": "git's own, set by git for a hook of a repo",
}

DUMP = """#!/usr/bin/env python3
import json, os, sys, time
name = os.path.basename(sys.argv[0])
if "--version" in sys.argv:
    print("2.1.352 (Claude Code)")
    sys.exit()
asked = [w for w in ("models", "/quota", "login", "logout", "--headless", "auth") if w in sys.argv]
out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(sys.argv[0]))), "rec", "-".join([name, *asked]).replace("/", ""))
with open(out + ".part", "w") as f:
    json.dump(dict(os.environ), f)
os.replace(out + ".part", out)
if asked:  # a question or a sign-in, no session
    sys.exit(1)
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
        env=os.environ | OUTSIDE | ENGINES | FUNCTION | HOOKS | env, stdin=subprocess.DEVNULL, check=False)  # fmt: skip


def settings(folder: Path, **env: str | None) -> None:
    (folder / "settings.json").write_text(json.dumps({"env": env} | ({"apiKeyHelper": "ant token"} if folder == API else {})), encoding="utf-8")


def setUpModule() -> None:
    for d in (CFG, API, BIN, REC, TMP / "own", TMP / "state" / "log", TMP / "none"):
        d.mkdir(parents=True, exist_ok=True)
    for name in ("claude", "agy", "copilot"):
        (BIN / name).write_text(DUMP, encoding="utf-8")
    (BIN / "ant").write_text("#!/bin/sh\necho token\n", encoding="utf-8")
    (BIN / "tmux").write_text(f'#!/bin/bash\nprintf "%s\\n" "$*" >>"$REC/argv"\nexec {shutil.which("tmux")} "$@"\n', encoding="utf-8")
    (BIN / "jq").write_text(f'#!/bin/bash\nprintf "%s\\n" "$*" >>"{REC}/argv"\nexec {shutil.which("jq")} "$@"\n', encoding="utf-8")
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
        "KLEPSYDRA_TMUX_CONF": "/dev/null", "KLEPSYDRA_GH": "false", "KLEPSYDRA_SIGNIN_ASK": "5", "KLEPSYDRA_FLEET_LIB": str(ROOT / "fleet" / "lib.sh"),
    }  # fmt: skip
    # The server a session with all of them started: every later pane begins with its environment.
    tmux("-f", "/dev/null", "new-session", "-d", "-s", "fleet", "-x", "200", "-y", "50", "sleep 100000", **OUTSIDE, **ENGINES, **FUNCTION, **HOOKS)


def tearDownModule() -> None:
    subprocess.run(["tmux", "-L", SOCK, "kill-server"], capture_output=True, check=False)
    subprocess.run(["chmod", "-R", "u+w", str(TMP / "state")], capture_output=True, check=False)


def hook_names() -> set[str]:
    """The variables the hooks' files take from their environment: under `set -u` a name that may be
    missing is read with a default, and one the file sets itself first is its own."""
    names = set()
    for f in HOOK_FILES:
        text = (ROOT / f).read_text(encoding="utf-8")
        if f.endswith(".py"):
            names |= {*re.findall(r"""environ(?:\.get\(|\[)\s*["']([A-Z][A-Z0-9_]+)""", text)}
            continue
        text = re.sub(r"^\s*#.*$", "", text, flags=re.M)
        read = {*re.findall(r"\$\{([A-Z][A-Z0-9_]+):?-", text)}
        names |= {n for n in read if n.startswith(("KLEPSYDRA_", "FLEET_")) or not re.search(rf"(?<![A-Za-z0-9_{{]){n}\+?=", text)}
    return names - {*NOT_KEPT}


# What the launcher's own list says, as bash reads it.
HANDED = subprocess.run(["bash", "-c", 'eval "$(sed -n "/^ENGINE_KEEP=(/,/)$/p" "$0")"; echo "${ENGINE_KEEP[@]}"', str(ROOT / "hooks/klepsydra-launch.sh")],
    capture_output=True, text=True, check=True).stdout.split() + ["COPILOT_DISABLE_LOGIN_SHELL_ENV"]  # fmt: skip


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

    def assertEngine(self, env: dict[str, str], *extra: str):
        """ENV holds no name that is not on the list (or EXTRA), and the hooks' names."""
        self.assertClean(env, "engine-")
        own = {"LC_CTYPE", *HANDED, *extra}  # Python sets LC_CTYPE for itself; the exact match is in the list's own tests
        self.assertEqual({n for n in env if n not in own and not n.startswith(("LC_", "XDG_", "WSL_"))}, set())
        self.assertEqual({n: env.get(n) for n in HOOKS}, HOOKS)
        self.assertEqual(env.get("COPILOT_DISABLE_LOGIN_SHELL_ENV"), "1")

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
                    self.assertEngine(env, *want)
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
        self.assertEngine(self.given("agy", r))

    def test_the_questions_asked_of_agy(self):
        r = script("hooks/klepsydra-launch.sh", "models")
        for what in ("agy-models", "agy-quota"):
            self.assertEngine(self.given(what, r))
        (REC / "agy-models").unlink()
        r = subprocess.run(["bash", "-c", '. "$0/fleet/lib.sh"; . "$0/fleet/engines.sh"; unset FLEET_AGY_MODELS; eng_models agy; echo "after $FLEET_STATE"', str(ROOT)],
            capture_output=True, text=True, env=os.environ | OUTSIDE | ENGINES | FUNCTION | HOOKS, check=False)  # fmt: skip
        self.assertEngine(self.given("agy-models", r))
        self.assertEqual(r.stdout, f"after {TMP / 'state'}\n", "the script that asked goes on, with its own variables")

    def test_signing_in(self):
        r = script("hooks/klepsydra-launch.sh", "signins")
        for what in ("agy-login", "copilot---headless"):
            self.assertEngine(self.given(what, r))
        for verb, tool in (("signin-here", "agy"), ("signin-here", "copilot"), ("signout", "agy")):
            with self.subTest(verb, tool=tool):
                for f in REC.iterdir():
                    f.unlink()
                r = script("hooks/klepsydra-signin.sh", verb, tool, *(["-"] if verb == "signout" else []))
                self.assertEngine(self.given(f"{tool}-{'logout' if verb == 'signout' else 'login'}", r))

    def test_signing_in_from_the_scripts_own_folder(self):
        r = subprocess.run(["bash", "klepsydra-signin.sh", "signins"], cwd=ROOT / "hooks", capture_output=True, text=True, check=False)
        self.given("agy-login", r)

    def test_no_start_goes_round_the_list(self):
        """Each line that runs agy or Copilot names what gives it its environment. Sign-in's CMD=(...) lines run
        through signin_exec (test_signing_in)."""
        runs = re.compile(r"""(?:timeout|setsid|exec|__engine)\b[^|;]*(?:"\$(?:AGY|COPILOT)"|\$\(eng_bin|"\$\{ENG_ARGV\[@\]\}")|(?:^|[;&|(]\s*)(?:"\$(?:AGY|COPILOT)"|"\$\{ENG_ARGV\[@\]\}") """)
        found = [(f.name, line) for d in ("fleet", "hooks") for f in sorted((ROOT / d).glob("*.sh")) if not f.name.startswith("test_")
            for line in f.read_text(encoding="utf-8").splitlines() if runs.search(line) and "CMD=(" not in line and not line.lstrip().startswith("#")]  # fmt: skip
        self.assertEqual(len(found), 10, f"{[x[0] for x in found]}: a start came or went: give it engine_env, and a test")
        self.assertEqual([x for x in found if not re.search(r"engine_env|signin_engine|__engine", x[1])], [])

    def test_the_hook_files_are_the_engines(self):
        named = {n for f in ("klepsydra-agy.json", "klepsydra-copilot.json")
            for n in re.findall(r"\.claude/(klepsydra-[a-z-]+\.sh)", (ROOT / "hooks" / f).read_text(encoding="utf-8"))}  # fmt: skip
        self.assertEqual({f"hooks/{n}" for n in named} - {*HOOK_FILES}, set())

    def lane(self, **env: str) -> tuple[dict[str, str], str]:
        p = subprocess.Popen(["bash", str(HERE / "delegate.sh"), "--interactive", "--engine", "agy", "--dir", str(TMP / "repo"), str(TMP / "brief.md")],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=os.environ | OUTSIDE | ENGINES | FUNCTION | HOOKS | {"PATH": f"{BIN}:{os.environ['PATH']}"} | env)  # fmt: skip
        try:  # the stand-in never shows a prompt, which the script would wait a minute for
            env = self.given("agy")
            return env, tmux("list-panes", "-s", "-t", "engines", "-F", "#{pane_start_command}")
        finally:
            p.kill()
            p.communicate()
            tmux("kill-session", "-t", "engines")

    def test_a_delegate_in_a_window(self):
        self.assertEngine(self.lane()[0])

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
            self.assertEngine(env, *keep)
            self.assertEqual({n: env.get(n) for n in (*keep, "ANTHROPIC_BASE_URL", "OTHER")}, keep | {"ANTHROPIC_BASE_URL": None, "OTHER": None})
        self.assertNotIn("proxy.example", command, "an address with a password is on no command line")
        self.assertIn("new-", (REC / "argv").read_text(encoding="utf-8"), "what tmux was given is on record")
        self.assertNotIn("proxy.example", (REC / "argv").read_text(encoding="utf-8"))
        self.assertNotIn("proxy.example", tmux("show-environment", "-g"))

    def test_the_owners_extra_names_reach_every_start(self):
        """FLEET_ENGINE_PASS: in the caller's shell, or in the settings; only names of it are on a command line."""
        typed = "PLANTED_BY_NOBODY, planted_too ENGINE_NOTE=typed-by-mistake * odd.name ee_all typed_word"
        got = {n: ENGINES[n] for n in ("PLANTED_BY_NOBODY", "planted_too")}

        def check(env: dict[str, str]):
            self.assertEqual({n: v for n, v in env.items() if v.startswith(("engine-", "outside-", "typed-"))}, got)
            self.assertNotIn("FLEET_ENGINE_PASS", env)

        r = script("fleet/delegate.sh", "--engine", "agy", "--dir", str(TMP / "repo"), str(TMP / "brief.md"),
            FLEET_ENGINE_PASS=typed, PATH=f"{BIN}:{os.environ['PATH']}")  # fmt: skip
        check(self.given("agy", r))
        (REC / "agy").unlink()
        check(self.lane(FLEET_ENGINE_PASS=typed)[0])
        (REC / "agy").unlink()
        check(self.given("agy", script("hooks/klepsydra-launch.sh", "new", str(TMP / "repo"), "agy", "gemini-4-hydrogen-high",
            FLEET_ENGINE_PASS=typed, PATH=f"{BIN}:{os.environ['PATH']}")))  # fmt: skip
        said = (REC / "argv").read_text(encoding="utf-8")
        self.assertIn("type ==", said, "what jq was given is on record")
        self.assertEqual(said.count("PLANTED_BY_NOBODY"), 2, "a window each")
        for word in ("typed-by", "typed_word"):
            self.assertNotIn(word, said)
        (REC / "agy").unlink()
        settings(CFG, FLEET_ENGINE_PASS="PLANTED_BY_NOBODY planted_too", planted_too="from the settings", UNNAMED="x", HTTPS_PROXY=None)
        env = self.given("agy", script("hooks/klepsydra-launch.sh", "new", str(TMP / "repo"), "agy", "gemini-4-hydrogen-high"))
        self.assertEqual([env.get(n) for n in ("PLANTED_BY_NOBODY", "planted_too", "UNNAMED", "HTTPS_PROXY")], [ENGINES["PLANTED_BY_NOBODY"], "from the settings", None, None])

        (REC / "agy").unlink()
        settings(CFG, ONLY_THERE="from the settings")  # named in the shell, set in the settings
        env = self.given("agy", script("hooks/klepsydra-launch.sh", "new", str(TMP / "repo"), "agy", "gemini-4-hydrogen-high", FLEET_ENGINE_PASS="ONLY_THERE"))
        self.assertEqual(env.get("ONLY_THERE"), "from the settings")

    def direct(self, env: dict[str, str], **real: str) -> tuple[dict[str, str] | None, subprocess.CompletedProcess[str]]:
        """What a command started by the launcher's own __engine gets of ENV, and of nothing else."""
        r = subprocess.run(["/bin/bash", str(ROOT / "hooks/klepsydra-launch.sh"), "__engine", "/usr/bin/env", "-0"],
            capture_output=True, text=True, env={"PATH": os.environ["PATH"], "HOME": str(TMP), "FLEET_DEFAULT_CONFIG": str(CFG)} | env | real, check=False)  # fmt: skip
        return (dict(x.split("=", 1) for x in r.stdout.split("\0") if x) if r.returncode == 0 else None), r

    def test_each_name_on_the_list_arrives(self):
        want = {n: f"kept {n}" for n in {*SHELL, *OTHERS, *HANDED, *hook_names()} - BASH_OWN - {"COPILOT_DISABLE_LOGIN_SHELL_ENV"}} | {"LC_ALL": "C", "LC_TIME": "C", "LANG": "C"}
        got, r = self.direct(want)
        self.assertEqual({n: (got or {}).get(n) for n in want}, want, r.stderr)
        self.assertLessEqual(BASH_OWN, {*(got or {})})

    def test_the_hooks_names_are_on_the_list(self):
        names = hook_names()
        self.assertLessEqual({"KLEPSYDRA_DIR", "FLEET_STATE", "CLAUDE_CONFIG_DIR", "FLEET_REVIEW_CAP", "TMUX_PANE"}, names)
        self.assertEqual({n for n in names if not n.startswith("XDG_") and n != "WSL_DISTRO_NAME"} - {*HANDED}, set())

    def test_no_value_changes_what_is_read(self):
        """A value with new lines is one value, whatever it holds; a name that is no identifier goes too."""
        text = "one\nPLANTED_INSIDE=engine-inside\n\n"
        got, r = self.direct({"EDITOR": text, "PLANTED_BY_NOBODY": "x\nEDITOR=engine-x\nVISUAL=engine-y", "-u": "a", "a b": "c", "é": "d", "XDG_odd.name": "e"} | FUNCTION)
        self.assertIsNotNone(got, r.stderr)
        self.assertEqual({n: v for n, v in got.items() if n not in {*BASH_OWN, "OLDPWD", "_", "SHELL", "TERM"}},
            {"EDITOR": text, "COPILOT_DISABLE_LOGIN_SHELL_ENV": "1"})  # fmt: skip

    def test_nothing_starts_when_the_names_cannot_be_read(self):
        blind = TMP / "blind"
        blind.mkdir(exist_ok=True)
        for does in ("exit 1", "echo; exit 1", "exit 0"):
            (blind / "env").write_text(f'#!/bin/sh\n[ "$1" != -0 ] || {{ {does}; }}\nexec /usr/bin/env "$@"\n', encoding="utf-8")
            (blind / "env").chmod(0o755)
            with self.subTest(does):
                got, r = self.direct({"PATH": f"{blind}:{os.environ['PATH']}"})
                self.assertEqual((got, r.returncode), (None, 1))
                self.assertIn("was not started", r.stderr)

    def test_a_name_left_out_is_said_once(self):
        for way in ("print", "wall"):
            with self.subTest(way):
                state = TMP / f"said-{way}"
                (state / "log").mkdir(parents=True)

                def said(way=way, state=state, **env: str) -> list[dict]:
                    log = state / "log" / "fleet.log"
                    before = log.stat().st_size if log.exists() else 0
                    if way == "print":
                        r = script("fleet/delegate.sh", "--engine", "agy", "--dir", str(TMP / "repo"), str(TMP / "brief.md"), FLEET_STATE=str(state), **env)
                        self.given("agy", r)
                    else:
                        self.direct(OUTSIDE | ENGINES | FUNCTION | env, FLEET_STATE=str(state), KLEPSYDRA_FLEET_LIB=os.environ["KLEPSYDRA_FLEET_LIB"])
                    new = log.read_text(encoding="utf-8")[before:] if log.exists() else ""
                    return [e for e in map(json.loads, new.splitlines()) if e.get("event") == "fleet.engine.names_dropped"]

                one = said()
                self.assertEqual(len(one), 1)
                names = one[0]["names"].split()
                self.assertEqual((one[0]["level"], one[0]["count"], one[0]["odd"]), ("INFO", len(names), 3))
                self.assertLessEqual({"PLANTED_BY_NOBODY", "GH_TOKEN", "ANTHROPIC_API_KEY"}, {*names})
                self.assertFalse({"HOME", "KERYX_ENABLED"} & {*names})
                self.assertEqual(said(), [], "the same names again")
                self.assertEqual([(e["count"], e["names"]) for e in said(PLANTED_LATER="engine-later")], [(1, "PLANTED_LATER")])
                self.assertEqual(said(), [], "one name less")
                kept = "".join(f.read_text(encoding="utf-8", errors="replace") for f in state.rglob("*") if f.is_file() and "work" not in f.parts)
                self.assertIn("PLANTED_LATER", kept)
                for value in ("engine-", "outside-", "echo planted", "odd.name"):
                    self.assertNotIn(value, kept)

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
    ("hooks/klepsydra-launch.sh", "env FLEET_DEFAULT_CONFIG=%q FLEET_ENGINE_PASS=%q bash %q __engine %s' \"$DEFAULT_CONFIG\"", "env FLEET_ENGINE_PASS=%q bash %q __engine %s'", "Env.test_the_walls_own_start_of_an_engine"),
    ('fleet/delegate.sh', 'engine_env "$FLEET_DEFAULT_CONFIG" "${SCOPE_ARGV[@]}" timeout', '"${SCOPE_ARGV[@]}" timeout', 'Env.test_a_delegate_in_print_mode'),
    ('fleet/delegate.sh', '    engine_env "$FLEET_DEFAULT_CONFIG" "$@"', '    exec "$@"', 'Env.test_a_delegate_in_a_window'),
    ('hooks/klepsydra-launch.sh', '__engine) shift; engine_env "$DEFAULT_CONFIG" "$@"', '__engine) shift; exec "$@"', 'Env.test_the_walls_own_start_of_an_engine'),
    ('hooks/klepsydra-launch.sh', 'LIST=$(engine_env "$DEFAULT_CONFIG" ', 'LIST=$(', 'Env.test_the_questions_asked_of_agy'),
    ('hooks/klepsydra-launch.sh', 'cd -- "$HOME" && engine_env "$DEFAULT_CONFIG" timeout', 'cd -- "$HOME" && timeout', 'Env.test_the_questions_asked_of_agy'),
    ('fleet/engines.sh', 'out=$(engine_env "$FLEET_DEFAULT_CONFIG" ', 'out=$(', 'Env.test_the_questions_asked_of_agy'),
    ('hooks/klepsydra-signin.sh', 'signin_engine timeout -k 2 "$SIGNIN_ASK" "$AGY" login', 'timeout -k 2 "$SIGNIN_ASK" "$AGY" login', 'Env.test_signing_in'),
    ('hooks/klepsydra-signin.sh', 'signin_engine timeout -k 2 "$SIGNIN_ASK" "$AGY" logout', 'timeout -k 2 "$SIGNIN_ASK" "$AGY" logout', 'Env.test_signing_in'),
    ('hooks/klepsydra-signin.sh', 'signin_engine timeout -k 2 "$SIGNIN_ASK" "$COPILOT"', 'exec timeout -k 2 "$SIGNIN_ASK" "$COPILOT"', 'Env.test_signing_in'),
    ('hooks/klepsydra-signin.sh', 'if [[ $TOOL == agy || $TOOL == copilot ]]; then', 'if false; then', 'Env.test_signing_in'),
    ('hooks/klepsydra-launch.sh', '    ee_drop+=("--unset=$ee_n") ee_gone', '    ee_gone', 'Env.test_no_value_changes_what_is_read'),
    ('hooks/klepsydra-launch.sh', '      *[!A-Za-z0-9_]*) ;;\n', '      *[!A-Za-z0-9_]*) continue ;;\n', 'Env.test_no_value_changes_what_is_read'),
    ('hooks/klepsydra-launch.sh', '      *[!A-Za-z0-9_]*) ;;\n', '', 'Env.test_no_value_changes_what_is_read'),
    ('hooks/klepsydra-launch.sh', "mapfile -d '' -t ee_all < <(exec env -0 2>/dev/null)", 'mapfile -t ee_all < <(exec env 2>/dev/null)', 'Env.test_no_value_changes_what_is_read'),
    ('hooks/klepsydra-launch.sh', 'if ! wait "$!" || (( ! ${#ee_all[@]} )); then', 'if (( ! ${#ee_all[@]} )); then', 'Env.test_nothing_starts_when_the_names_cannot_be_read'),
    ('hooks/klepsydra-launch.sh', 'if ! wait "$!" || (( ! ${#ee_all[@]} )); then', 'if ! wait "$!"; then', 'Env.test_nothing_starts_when_the_names_cannot_be_read'),
    ('hooks/klepsydra-launch.sh', ' KLEPSYDRA_FLEET_CMD ', ' ', 'Env.test_the_hooks_names_are_on_the_list'),
    ('hooks/klepsydra-launch.sh', ' WAYLAND_DISPLAY ', ' ', 'Env.test_each_name_on_the_list_arrives'),
    ('hooks/klepsydra-launch.sh', '      LC_* | XDG_* | WSL_*) continue ;;\n', '', 'Env.test_each_name_on_the_list_arrives'),
    ('hooks/klepsydra-launch.sh', '      *) [[ -z ${ee_keep[$ee_n]-} ]] || continue ;;\n', '', 'Env.test_each_name_on_the_list_arrives'),
    ('hooks/klepsydra-launch.sh', '[[ $w != [A-Za-z_]* || $w == *[!A-Za-z0-9_]* || $w == ee_* ]] || printf', 'printf', 'Env.test_the_owners_extra_names_reach_every_start'),
    ('fleet/delegate.sh', 'FLEET_ENGINE_PASS="$(engine_pass "$FLEET_DEFAULT_CONFIG")" bash', 'bash', 'Env.test_the_owners_extra_names_reach_every_start'),
    ('fleet/delegate.sh', '"$(engine_pass "$FLEET_DEFAULT_CONFIG")" bash', '"${FLEET_ENGINE_PASS-}" bash', 'Env.test_the_owners_extra_names_reach_every_start'),
    ('hooks/klepsydra-launch.sh', 'FLEET_ENGINE_PASS=%q bash %q __engine %s\' "$DEFAULT_CONFIG" "$(engine_pass "$DEFAULT_CONFIG")"', 'bash %q __engine %s\' "$DEFAULT_CONFIG"', 'Env.test_the_owners_extra_names_reach_every_start'),
    ('hooks/klepsydra-launch.sh', ' ${ee_has[FLEET_ENGINE_PASS]-}"', '"', 'Env.test_the_owners_extra_names_reach_every_start'),
    ('hooks/klepsydra-launch.sh', 'for ee_n in "${NET_ENV[@]}" "${ee_pass[@]}"; do', 'for ee_n in "${NET_ENV[@]}"; do', 'Env.test_the_owners_extra_names_reach_every_start'),
    ('hooks/klepsydra-launch.sh', '[[ -z ${!ee_n+set} && $ee_has', '[[ -z ${!ee_n+set} || $ee_has', 'Env.test_the_owners_extra_names_reach_every_start'),
    ('fleet/lib.sh', 'for ee_n in "${NET_ENV[@]}" "${ee_pass[@]}"; do', 'for ee_n in "${!ee_has[@]}"; do', 'Env.test_a_delegate_keeps_the_proxy_the_settings_name_and_only_that'),
    ('fleet/lib.sh', 'export "${ee_set[@]}"', ':', 'Env.test_a_delegate_keeps_the_proxy_the_settings_name_and_only_that'),
    ('fleet/lib.sh', 'ee_set+=("$ee_n=${ee_has[$ee_n]}") ee_keep[$ee_n]=1', 'ee_set+=("$ee_n=${ee_has[$ee_n]}")', 'Env.test_a_delegate_keeps_the_proxy_the_settings_name_and_only_that'),
    ('hooks/klepsydra-launch.sh', 'ee_set+=(COPILOT_DISABLE_LOGIN_SHELL_ENV=1)', '', 'Env.test_the_walls_own_start_of_an_engine'),
    ('hooks/klepsydra-launch.sh', '[[ -n ${ee_said[$n]-} || $n == _ ]] || ee_new', 'ee_new', 'Env.test_a_name_left_out_is_said_once'),
    ('hooks/klepsydra-launch.sh', 'if [[ $n == *[!A-Za-z0-9_]* ]] || (( ${#n} > 80 )); then', 'if (( ${#n} > 80 )); then', 'Env.test_a_name_left_out_is_said_once'),
    ('hooks/klepsydra-launch.sh', 'ee_gone+=("$ee_n")', 'ee_gone+=("${ee_v//[!A-Za-z0-9]/_}")', 'Env.test_a_name_left_out_is_said_once'),
    ('fleet/delegate.sh', 'FLEET_DEFAULT_CONFIG="$FLEET_DEFAULT_CONFIG" FLEET', 'FLEET', 'Env.test_a_delegate_keeps_the_proxy_the_settings_name_and_only_that'),
    ('fleet/delegate.sh', '-u KERYX_VOICE \\\n    FLEET_DEFAULT', '-u KERYX_VOICE "$(jq -r .env.HTTPS_PROXY "$FLEET_DEFAULT_CONFIG/settings.json")" \\\n    FLEET_DEFAULT', 'Env.test_a_delegate_keeps_the_proxy_the_settings_name_and_only_that'),
    ("hooks/klepsydra-launch.sh", '[[ -z ${!ee_n+set} && $ee_has != *$\'\\n\'"$ee_n="* ]] || ee_out', "ee_out", "Env.test_the_owners_extra_names_reach_every_start"),
    ("hooks/klepsydra-launch.sh", 'type == "string" or type == "number"', "true", "Env.test_the_owners_extra_names_reach_every_start"),
    ("hooks/klepsydra-signin.sh", 'exec bash -- "$SIGNIN_LAUNCHER"', 'exec bash -- "$(dirname -- "$(readlink -f -- "$0")")/klepsydra-launch.sh"', "Env.test_signing_in_from_the_scripts_own_folder"),
    ("fleet/attack_live.sh", 'engine_env "$FLEET_DEFAULT_CONFIG" timeout 240', "timeout 240", "Env.test_no_start_goes_round_the_list"),
    ("fleet/attack_live.sh", 'bash "$here/delegate.sh" __engine "${ENG_ARGV[@]}"', '"${ENG_ARGV[@]}"', "Env.test_no_start_goes_round_the_list"),
]  # fmt: skip


class MutantTexts(unittest.TestCase):
    def test_each_is_in_its_file_once(self):
        """Said before a push too: only CI runs --mutate (#1303)."""
        for file, old, _, _ in MUTANTS:
            with self.subTest(file=file, old=old):
                self.assertEqual((ROOT / file).read_text(encoding="utf-8").count(old), 1)


def mutant(file: str, old: str, new: str, test: str) -> tuple[int, str]:
    with tempfile.TemporaryDirectory(dir=TMP) as d:
        for top in ("fleet", "hooks", "statusline"):
            shutil.copytree(ROOT / top, Path(d) / top, symlinks=True)
        f = Path(d) / file
        src = f.read_text(encoding="utf-8")
        if src.count(old) != 1:
            return 1, f"STALE  {file}: {old!r} is there {src.count(old)} times"
        f.write_text(src.replace(old, new), encoding="utf-8")
        r = subprocess.run([sys.executable, "-I", str(Path(d) / "fleet" / Path(__file__).name), test], capture_output=True, text=True, check=False)
        if r.returncode and re.search(r"FAILED \(", r.stderr):
            return 0, f"killed {file}: {old!r}"
        return 1, f"LIVES  {file}: {old!r}\n{r.stderr[-1500:]}"


def mutate() -> int:
    """Each mutant in a copy of the repo's scripts, whose own copy of this suite must then fail. Two at a time."""
    bad = 0
    with ThreadPoolExecutor(2) as pool:
        for lives, line in pool.map(lambda m: mutant(*m), MUTANTS):
            bad += lives
            print(line, flush=True)
    print(f"{len(MUTANTS) - bad} of {len(MUTANTS)} mutants killed")
    return 1 if bad else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--mutate"]:
        MUTANTS = [m for m in MUTANTS if not sys.argv[2:] or any(w in m[1] for w in sys.argv[2:])]
        sys.exit(mutate())
    warnings.simplefilter("error")
    unittest.main()
