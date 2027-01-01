"""Tests for trace.py (fleet trace) and the trace context lib.sh gives every fleet line.
Run: python3 -I fleet/test_trace.py"""

import atexit
import contextlib
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "tests"))
import isolate  # noqa: E402

isolate.here()  # before anything reads a default: never this machine's own fleet
TMP = Path(tempfile.mkdtemp())
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
os.environ |= {
    "FLEET_STATE": str(TMP / "state"),
    "KLEPSYDRA_DIR": str(TMP / "k"),
    "PHYLAX_STATE_DIR": str(TMP / "phylax"),
    "KERYX_LOG": str(TMP / "keryx" / "daemon.log"),
    "AM_AUTH_LOG": str(TMP / "am-auth.jsonl"),
    "CLAUDE_PREFS_HOOK_LOG": str(TMP / "hooks.jsonl"),
    "FLEET_CLAUDE_DIRS": str(TMP / "claude"),
    "TZ": "America/New_York",
}
time.tzset()
sys.path.insert(0, str(HERE))
import trace as fleet_trace  # noqa: E402

# Fake secrets, built at run time so no secret scanner reads a fixture as a credential.
QZ = "Qzq" + "7ab"
CDZ = "cdZ" + "x9"
H2 = "hun" + "ter 2"
AAA1 = "aaa" + "1"
BBB2 = "bbb" + "2"
A1X = "a1x" + ""
B2Y = "b2y" + ""
X2Y2 = "x2 " + "y2"
AB12 = "aa1" + " bb2"
CC3 = "cc3" + ""
SX9 = "/x9" + ""
LEAK = "Zq9" + "leak"
VAL = "s3c" + "r3tVal"
PLAIN = "Hun" + "ter2plain"
HXYZ = "hun" + "ter2xyz"
S3 = "s3c" + "r3t"
LEAK_B = LEAK.encode()
S3_B = S3.encode()


STATE = TMP / "state"
SID_A = "aaaaaaaa-1111-4111-8111-111111111111"
SID_H = "cccccccc-3333-4333-8333-333333333333"
T0 = 1796200000.0  # 2026-12-02T05:46:40Z


def iso(t: float) -> str:
    return (
        time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t))
        + f".{int(t * 1000) % 1000:03d}Z"
    )


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def reset() -> None:
    import shutil

    for p in TMP.iterdir():
        shutil.rmtree(p) if p.is_dir() else p.unlink()
    STATE.mkdir(parents=True)


def run(*argv: str) -> str:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        fleet_trace.main(list(argv))
    return out.getvalue()


def events(*argv: str) -> list[dict]:
    return [json.loads(x) for x in run(*argv, "--json").splitlines() if x.strip()]


def cpu_s(v: str | dict) -> float:
    """The CPU time of one scrub: other programs' work is not in it."""
    fleet_trace.secret_key.cache_clear()
    start = time.process_time()
    fleet_trace.scrub(v)
    return time.process_time() - start


class Readers(unittest.TestCase):
    def setUp(self) -> None:
        reset()

    def check_linear(
        self, make: Callable[[int], str | dict], n: int, broken: float = 2
    ) -> None:
        """scrub's CPU time, from make(n / 8) to make(n), grows as a power of the size:
        1 is linear, BROKEN what a rescan would give; the bound is halfway. A time over it
        is taken again, twice at the most, since a busy machine can slow one."""
        small, big = make(n // 8), make(n)
        base = min(cpu_s(small) for _ in range(3))
        grown = math.log(len(big) / len(small))
        power = math.inf
        for _ in range(3):
            power = min(power, math.log(cpu_s(big) / base) / grown)
            if power < (1 + broken) / 2:
                return
        self.fail(f"grows as size to the {power:.2f}: {str(make(3))[:40]!r}")

    def test_a_fleet_line_keeps_its_ids_and_redacts_secret_keys(self) -> None:
        write_jsonl(
            STATE / "log" / "fleet.log",
            [
                {
                    "ts": iso(T0),
                    "level": "WARN",
                    "target": "fleet::delegate",
                    "message": "delegate refused",
                    "event": "fleet.delegate.refused",
                    "run_id": "abc",
                    "trace_id": "f" * 32,
                    "span_id": "1" * 16,
                    "caller_session": SID_A,
                    "test": "task_size",
                    "api_token": "" + S3 + "",
                    "bytes": "70000",
                }
            ],
        )
        [e] = events("--since", iso(T0 - 60))
        self.assertEqual(
            (e["event"], e["level"], e["trace"], e["caller"], e["reason"]),
            ("fleet.delegate.refused", "WARN", "f" * 32, SID_A, "task_size"),
        )
        self.assertEqual(e["attrs"]["api_token"], "<redacted>")
        self.assertNotIn("" + S3 + "", run("--since", iso(T0 - 60), "--all"))

    def test_a_usage_count_stays_while_a_credential_is_redacted(self) -> None:
        counts = {
            "tokens": "1200",
            "gen_ai.usage.input_tokens": "900",
            "output_tokens": "300",
            "token_count": "5",
            "max_tokens": "8000",
            "keyboard": "us",
            "authorization_url": "https://example.org/auth",
            "cookie_jar_path": "/tmp/jar",
            "secret_files": "2",
            "worktree": "/w/worktree-sk-1234567890abcdef",
        }
        secrets = {
            "token": "a",
            "gh_token": "b",
            "accessToken": "c",
            "api_key": "d",
            "Authorization": "e",
            "password": "f",
            "client_secret": "g",
            "set-cookie": "h",
            "id.token": "i",
            "secrets": "j",
            "passwords": "k",
            "cookies": "l",
            "privateKeyPem": "m",
            "access_tokens": "n",
            "gh_tokens": "o",
            "session_key": "p",
            "ssh_key": "q",
        }
        write_jsonl(
            STATE / "log" / "fleet.log",
            [{"ts": iso(T0), "level": "INFO", "message": "m", **counts, **secrets}],
        )
        [e] = events("--since", iso(T0 - 60))
        for k, v in counts.items():
            self.assertEqual(e["attrs"][k], v, k)
        for k in secrets:
            self.assertEqual(e["attrs"][k], "<redacted>", k)

    def test_a_secret_in_a_message_a_cause_or_a_nested_key_is_never_shown(
        self,
    ) -> None:
        tok = "ghp_" + "A1b2C3d4" * 5
        write_jsonl(
            STATE / "log" / "fleet.log",
            [
                {
                    "ts": iso(T0),
                    "level": "ERROR",
                    "target": "fleet::launch",
                    "message": f"launch failed: git push https://x:{tok}@github.com",
                    "said": f"GH_TOKEN={tok} claude --print",
                    "headers": {"Authorization": f"Bearer {tok}", "Accept": "json"},
                    "args": [f"Bearer {tok}", "ok"],
                    "remote": "https://bot:" + PLAIN + "@git.example.org/r.git",
                    "cmd": "mysql -u bot password=" + PLAIN + "",
                }
            ],
        )
        for argv in (
            ("--failures", "--since", iso(T0 - 60)),
            ("--since", iso(T0 - 60), "--json"),
            ("--since", iso(T0 - 60), "--all"),
        ):
            out = run(*argv)
            self.assertNotIn(tok, out, argv)
            self.assertNotIn("A1b2C3d4", out, argv)
            self.assertNotIn("" + PLAIN + "", out, argv)
        [e] = events("--since", iso(T0 - 60))
        self.assertEqual(e["attrs"]["headers"]["Accept"], "json")
        self.assertEqual(e["attrs"]["headers"]["Authorization"], "<redacted>")
        self.assertIn(
            "claude --print", e["reason"] if "reason" in e else e["attrs"]["said"]
        )

    def test_a_secret_in_text_is_hidden_exactly_when_its_key_would_be(self) -> None:
        keys = [
            "db_password",
            "MYSQL_PWD",
            "token",
            "client_secret",
            "secret",
            "password",
            "aws_session_token",
            "GH_TOKEN",
            "api_key",
            "access_tokens",
            "tokens",
            "input_tokens",
            "max_tokens",
            "name",
            "repo",
            "authorization_url",
            "pid",
            "sessionKey",
            "ssh_key",
            "passphrase",
            "cookie",
            "refresh_token",
            "url",
            "PGPASSWORD",
            "error",
            "https",
            "env",
            "api-key",
        ]
        secret = {
            "db_password",
            "MYSQL_PWD",
            "token",
            "client_secret",
            "secret",
            "password",
            "aws_session_token",
            "GH_TOKEN",
            "api_key",
            "access_tokens",
            "sessionKey",
            "ssh_key",
            "passphrase",
            "cookie",
            "refresh_token",
            "PGPASSWORD",
            "api-key",
        }
        self.assertEqual({k for k in keys if fleet_trace.secret_key(k)}, secret)
        self.assertNotIn(
            "" + BBB2 + "",
            fleet_trace.scrub("user=x password=" + AAA1 + " token=" + BBB2 + ""),
        )
        self.assertNotIn(
            "" + AAA1 + "",
            fleet_trace.scrub("user=x password=" + AAA1 + " token=" + BBB2 + ""),
        )
        for key in keys:
            hidden = fleet_trace.secret_key(key)
            self.assertEqual(
                fleet_trace.scrub({key: "" + VAL + ""})[key] == "<redacted>",
                hidden,
                key,
            )
            for text in (
                f"{key}={VAL} x",
                f"run with {key}: {VAL}",
                f"?{key}={VAL}&a=1",
                f'"{key}": "{VAL}"',
                f"error: {key}={VAL}",
                f"mysql --{key}={VAL} -u root",
                f"url=https://h/p?{key}={VAL}",
                f"env:{key}={VAL}",
                f"auth: {key}: {VAL}",
                f"stderr: {key}={VAL} not set",
            ):
                self.assertEqual(
                    "" + VAL + "" not in fleet_trace.scrub(text), hidden, text
                )
        self.assertEqual(fleet_trace.scrub("PWD=/home/ajbar"), "PWD=/home/ajbar")
        self.assertNotIn("" + SX9 + "", fleet_trace.scrub("pwd=" + SX9 + ""))
        self.assertNotIn("" + S3 + "", fleet_trace.scrub(b"password=" + S3_B + b""))

    def test_a_secret_value_never_shows_its_tail_whatever_it_holds(self) -> None:
        tail = "Zq9tail"
        for key in (
            "password",
            "PGPASSWORD",
            "AUTHTOKEN",
            "clientsecret",
            "aws_secret_access_key",
            "A" * 70 + "_PASSWORD",
            "GITHUBTOKEN",
            "accesstoken",
        ):
            for p in ")]}<>&;,'\"|`$":
                for shape in (
                    f"{key}=ab{p}{tail}",
                    f"error: {key}=ab{p}{tail} x",
                    f"{key}=<ab{p}{tail}>",
                ):
                    self.assertNotIn(tail, fleet_trace.scrub(shape), shape)
        for shape, want in (
            ("Authorization: Bearer " + HXYZ + "", "Authorization: Bearer <redacted>"),
            ("Authorization: Basic aHVudGVyMg==", "Authorization: Basic <redacted>"),
            (
                '{\\"password\\": \\"' + HXYZ + '\\"}',
                '{\\"password\\": \\"<redacted>\\"}',
            ),
            (
                "mysql --password " + HXYZ + " -u root",
                "mysql --password <redacted> -u root",
            ),
            ("password => xyz9", "password => <redacted>"),
            (
                "password='" + QZ + " " + CDZ + " then password='" + X2Y2 + "",
                "password='<redacted>",
            ),
            ("password='" + AB12 + " api_key' : '" + CC3 + "", "password='<redacted>"),
            ('"password": "' + H2 + '"', '"password": "<redacted>"'),
            (
                "run --name foo; see the token-file docs",
                "run --name foo; see the token-file docs",
            ),
            (
                "repo: klepsydra at 12:34 session_id: " + SID_A,
                "repo: klepsydra at 12:34 session_id: " + SID_A,
            ),
        ):
            self.assertEqual(fleet_trace.scrub(shape), want, shape)

    def test_every_shape_the_redaction_reviews_found_is_hidden_in_linear_time(
        self,
    ) -> None:
        hidden = [
            "1aws_secret_access_key=" + LEAK + "",
            "2AWS_SECRET_ACCESS_KEY: " + LEAK + "",
            "token=abc,aws_secret_access_key= " + LEAK + "",
            "token=abc,password: " + LEAK + "",
            "Cookie: a=b;token= " + LEAK + "",
            "?token=a&password=\n" + LEAK + "",
            "x\\napi_key=" + LEAK + "",
            "\\ncookie: " + LEAK + "",
            "?password%3D" + LEAK + "",
            "db%5Fpassword=" + LEAK + "",
            "%61pi%5Fkey=" + LEAK + "",
            "password: >\n  " + LEAK + "\n  more " + LEAK + "",
            "password: !!str " + LEAK + "",
            'Authorization: Digest username="a", response="' + LEAK + '"',
            '{"password":"a\\"b ' + LEAK + '"}',
            "GH_TOKEN=bearer",
            "password:\r\n" + LEAK + "",
        ]
        for text in hidden:
            out = fleet_trace.scrub(text)
            self.assertNotIn("" + LEAK + "", out, text)
            self.assertNotIn("bearer", out if text == "GH_TOKEN=bearer" else "", text)
        for text in (
            'password=" "',
            '{"password": " "}',
            "token='\t'",
            "PASSWORD='\r\n",
        ):
            fleet_trace.scrub(text)  # a blank value never raises
        self.check_linear(lambda n: "a.-" * n, 70000)
        self.check_linear(lambda n: "-".join(f"w{i}" for i in range(n)), 30000)
        self.check_linear(lambda n: "token=a,password:" * n, 12000)
        self.check_linear(lambda n: "a:" * n, 100000)

    def test_mixed_case_glued_and_aligned_keys_and_yaml_blocks(self) -> None:
        for text in (
            "passWord=" + LEAK + "",
            "user.passWord=" + LEAK + "",
            "pAsSwOrD=" + LEAK + "",
            "aPI_KEY=" + LEAK + "",
            "XAPI_KEY=" + LEAK + "",
            "OPENAIAPI_KEY=" + LEAK + "",
            "aws_secret_access_key     = " + LEAK + "",
            "AWS_SECRET_ACCESS_KEY\t\t\t\t\t: " + LEAK + "",
            "AWS_SECRET_ACCESS_KEY  \n  = " + LEAK + "",
            "password=\xa0" + LEAK + "",
        ):
            self.assertNotIn("" + LEAK + "", fleet_trace.scrub(text), text)
        self.assertEqual(
            fleet_trace.scrub(("password=" + LEAK + "",)), ["password=<redacted>"]
        )
        for key in ("compat", "tokens", "input_tokens", "max_tokens", "keyboard"):
            self.assertFalse(fleet_trace.secret_key(key), key)
        for key in ("gh_pat", "jwt", "id.jwt"):
            self.assertTrue(fleet_trace.secret_key(key), key)
        yaml = (
            "db:\n  password: |\n    "
            + LEAK
            + "\n    more "
            + LEAK
            + "\n  host: example.com\n  port: 5432"
        )
        out = fleet_trace.scrub(yaml)
        self.assertNotIn("" + LEAK + "", out)
        self.assertIn("host: example.com", out)
        self.check_linear(lambda n: "  pwd: |\n" * n, 20000)

    def test_compound_separators_flags_yaml_headers_brackets_and_adversarial_runs(
        self,
    ) -> None:
        for text in (
            "aws_secret_access_key" + " " * 129 + "= " + LEAK + "",
            '--password "two ' + LEAK + '"',
            'password := "' + LEAK + '"',
            "DB_PASSWORD ?= " + LEAK + "",
            "DB_PASSWORD += " + LEAK + "",
            "password: |2\n  " + LEAK + "",
            "password: !!binary |\n  " + LEAK + "",
            "password: &a |\n  " + LEAK + "",
            "user[password]=" + LEAK + "",
            "env['PASSWORD']='" + LEAK + "'",
            "password%3A" + LEAK + "",
            "%accesskey=" + LEAK + "",
            "eyJabcdefghijk.eyJabcdefghijk." + LEAK + "",
        ):
            self.assertNotIn("" + LEAK + "", fleet_trace.scrub(text), text)
        self.assertNotIn(
            "" + LEAK + "", fleet_trace.scrub(bytearray(b"password=" + LEAK_B + b""))
        )
        self.check_linear(lambda n: "%3D" * n, 66667)
        # n lines of up to n characters: each walked to the end again is size to the 1.5
        self.check_linear(
            lambda n: "".join(" " * i + "pwd: |\n" for i in range(n)), 600, 1.5
        )
        self.check_linear(lambda n: "eyJ" * n, 66667)
        self.check_linear(lambda n: "eyJaaaaaaaaaaa" * n, 14000)
        self.check_linear(lambda n: "glpat-" * n, 33000)

    def test_a_token_after_any_prefix_and_flag_yaml_stairs_stay_linear(self) -> None:
        # token shapes built at run time, so no secret scanner reads the fixture as one
        jwt = ".".join(
            ["eyJ" + "hbGciOiJIUzI1NiJ9", "eyJ" + "zdWIiOiIxMjM0NTY3ODkwIn0", "c2ln"]
        )
        for pre in (
            "line1\\n",
            "state%3D",
            "x%22",
            "x_",
            "\\u0022",
            "-",
            "x",
            "1",
            "\u00e9",
            " ",
        ):
            for tok in (
                jwt,
                "glpat" + "-" + "ABCDEFGHIJKLMNOPQRSTUV",
                "xox" + "b-1234567890ab",
            ):
                self.assertNotIn(
                    tok[6:16], fleet_trace.scrub(f"output: {pre}{tok} done"), (pre, tok)
                )
        self.assertEqual(
            fleet_trace.scrub({"password=" + LEAK + ""}), ["password=<redacted>"]
        )
        self.check_linear(lambda n: "eyJa_" * n, 40000)
        self.check_linear(lambda n: "eyJ_" * n, 50000)
        self.check_linear(
            lambda n: "".join(" " * i + "--password |\n" for i in range(n)), 600, 1.5
        )

    def test_a_jwt_of_any_length_is_hidden_and_dict_keys_are_scrubbed(self) -> None:
        h = (
            "ey" + "J" + "A" * 2200
        )  # built at run time: an x5c header runs to kilobytes
        for text in (
            h + ".ey" + "J" + "B" * 50 + ".c",
            '{"signedPayload": "' + h + ".ey" + "J" + "B" * 9000 + '.s"}',
            "X-Goog-IAP-JWT-Assertion: " + h + ".ey" + "J" + "C" * 30 + ".s",
        ):
            out = fleet_trace.scrub(text)
            self.assertNotIn("AAAAAAAA", out)
            self.assertNotIn("BBBBBBBB", out)
            self.assertNotIn("CCCCCCCC", out)
        self.assertEqual(
            fleet_trace.scrub({"password=" + LEAK + "": 1}), {"password=<redacted>": 1}
        )
        self.assertEqual(
            len(
                fleet_trace.scrub(
                    {"password=" + A1X + "": 1, "password=" + B2Y + "": 2}
                )
            ),
            2,
        )
        m = memoryview(b"password=" + LEAK_B + b"")
        m.release()
        self.assertEqual(fleet_trace.scrub(m), "<unreadable>")
        # a token shape inside a JWT never cuts it short (built at run time for the scanner)
        jwt = (
            "ey"
            + "J"
            + "AKIA"
            + "ABCDEFGHIJKLMNOP1"
            + ".ey"
            + "J"
            + "zdWIiOiIxMjM0"
            + ".Sfl"
            + "Kxw" * 5
        )
        self.assertEqual(fleet_trace.scrub(f"t {jwt} done"), "t <redacted> done")
        self.assertEqual(
            fleet_trace.scrub(memoryview(b"password=" + LEAK_B + b"")),
            "password=<redacted>",
        )

    def test_a_scheme_credential_holding_a_jwt_is_hidden_whole_and_key_dups_stay_linear(
        self,
    ) -> None:
        jwt = ".".join(
            ["ey" + "JhbGciOiJIUzI1NiJ9", "ey" + "JzdWIiOiIxMjM0NTY3ODkwIn0", "c2ln"]
        )
        for c in (
            f"Bearer {jwt}+{LEAK}",
            f"bearer {jwt}~{LEAK}",
            f"Bearer opaque.{jwt}",
            f"Basic abc.{jwt}={LEAK}",
        ):
            out = fleet_trace.scrub(c)
            self.assertNotIn("" + LEAK + "", out, c)
            self.assertNotIn("opaque", out, c)
        self.assertEqual(fleet_trace.scrub("Bearer <token>"), "Bearer <token>")
        # every pass reads the text as written: a scheme run never hides the next key's name
        out = fleet_trace.scrub(
            "(/Basic GH_TOKEN>BearerPWDaws_secret_access_key://" + LEAK + ""
        )
        self.assertNotIn("" + LEAK + "", out)
        jwt2 = ".".join(
            ["ey" + "JhbGciOiJIUzI1NiJ9", "ey" + "JzdWIiOiIxMjM0NTY3ODkwIn0", "c2ln"]
        )
        once = fleet_trace.scrub(f"Authorization: Bearer {jwt2} ok")
        self.assertEqual(
            fleet_trace.scrub(once), once
        )  # touching spans merge: idempotent
        tok = "gh" + "p_" + "A" * 36
        self.assertNotIn("" + LEAK + "", fleet_trace.scrub(f"{tok}--password {LEAK}"))

        def keys(n: int) -> dict[str, int]:
            return {f"password={i:06d}": 1 for i in range(n)}

        self.assertEqual(len(fleet_trace.scrub(keys(10000))), 10000)
        self.check_linear(keys, 10000)

    def test_a_generated_sweep_of_secret_pairs_leaks_nothing(self) -> None:
        import itertools

        keys = [
            "password",
            "PGPASSWORD",
            "db_password",
            "MYSQL_PWD",
            "GH_TOKEN",
            "AUTHTOKEN",
            "client_secret",
            "clientsecret",
            "api-key",
            "accessToken",
            "aws_secret_access_key",
        ]
        seps = ["=", ":", ": ", " = ", "=>", '="', "='", '": "', "\n=\n"]
        vals = ["Zq9ab" + p + "cdQ7" for p in ")]}<>&;,'\"|`$#%/+\\:="] + [
            "Zq9\u00fcn\u00efQ7"
        ]
        ctxs = [
            "{p}",
            "error: {p} x",
            "mysql --{p} -u root",
            "url=https://h/p?{p}&x=1",
            "env:{p}",
            "auth: {p}",
            "{p} {p}",
            '{{\\"{k}\\": \\"{v}\\"}}',
        ]
        leaks = []
        for k, sep, v, c in itertools.product(keys, seps, vals, ctxs):
            pair = f"{k}{sep}{v}" + (
                '"' if sep.endswith('"') else "'" if sep.endswith("'") else ""
            )
            text = c.format(p=pair, k=k, v=v)
            out = fleet_trace.scrub(text)
            if "cdQ7" in out or "Zq9" in out:
                leaks.append((text, out))
        self.assertEqual(leaks[:5], [])

    def test_rotated_fleet_logs_are_read_too(self) -> None:
        write_jsonl(
            STATE / "log" / "fleet.log",
            [{"ts": iso(T0), "level": "INFO", "target": "fleet::x", "message": "new"}],
        )
        write_jsonl(
            STATE / "log" / "fleet_20261201T000000Z.log",
            [
                {
                    "ts": iso(T0 - 10),
                    "level": "INFO",
                    "target": "fleet::x",
                    "message": "old",
                }
            ],
        )
        self.assertEqual(
            [e["msg"] for e in events("--since", iso(T0 - 60))], ["old", "new"]
        )

    def test_a_delegate_whose_answer_says_blocked_is_a_warning_with_its_words(
        self,
    ) -> None:
        d = STATE / "delegate" / "1201-200056-9fa0"
        d.mkdir(parents=True)
        (d / "meta.json").write_text(
            json.dumps(
                {
                    "kind": "research",
                    "engine": "agy",
                    "model": "m",
                    "status": "ok",
                    "secs": "74",
                }
            )
        )
        (d / "answer.md").write_text(
            "> lead\n\n**Blocked:** I cannot open the cited URLs in [TASK.md](file:///x) here.\n"
        )
        os.utime(d / "meta.json", (T0, T0))
        ev = events("--run", "delegate:1201-200056-9fa0")
        self.assertEqual(
            [e["event"] for e in ev], ["delegate.started", "delegate.blocked"]
        )
        self.assertEqual(ev[1]["level"], "WARN")
        self.assertIn("cannot open the cited URLs in TASK.md here", ev[1]["reason"])

    def test_an_ordinary_delegate_answer_is_no_failure(self) -> None:
        d = STATE / "delegate" / "1201-200056-0000"
        d.mkdir(parents=True)
        (d / "meta.json").write_text(
            json.dumps({"engine": "agy", "status": "ok", "secs": "5"})
        )
        (d / "answer.md").write_text("The blocked queue drains in order.\n")
        self.assertEqual(
            [e["level"] for e in events("--run", "delegate:1201-200056-0000")],
            ["INFO", "INFO"],
        )

    def test_no_subject_takes_in_a_unit_it_only_launched_or_named(self) -> None:
        """Every subject kind against every line that names a foreign unit: the foreign
        unit's own later lines never join (join-wider-than-unit, #804 rounds 1-3)."""
        sid_b = "bbbbbbbb-2222-4222-8222-222222222222"
        heph_tr, worker_tr, lane_tr = "1a" * 16, "2b" * 16, "4d" * 16
        (STATE / "orchestrator.session").write_text(SID_H + "\n")
        lane = STATE / "delegate" / "1207-121212-cafe"
        lane.mkdir(parents=True)
        (lane / "meta.json").write_text(
            json.dumps(
                {
                    "kind": "research",
                    "engine": "agy",
                    "status": "ok",
                    "trace_id": lane_tr,
                    "parent_trace": heph_tr,
                    "caller_session": SID_H,
                }
            )
        )
        write_jsonl(
            STATE / "log" / "fleet.log",
            [
                {
                    "ts": iso(T0 - 5),
                    "level": "INFO",
                    "target": "fleet::x",
                    "message": "heph's own line",
                    "session_id": SID_H,
                    "trace_id": heph_tr,
                },
                # what Heph's own commands wrote, under his trace
                {
                    "ts": iso(T0),
                    "level": "INFO",
                    "target": "fleet::launch",
                    "message": "window opened",
                    "event": "fleet.worker.launched",
                    "name": "k656",
                    "session_id": SID_A,
                    "worker_trace": worker_tr,
                    "trace_id": heph_tr,
                    "caller_session": SID_H,
                    "pr": 999,
                    "repo": "k",
                },
                {
                    "ts": iso(T0 + 1),
                    "level": "WARN",
                    "target": "fleet::send",
                    "message": "message not sent",
                    "session_id": sid_b,
                    "trace_id": heph_tr,
                    "caller_session": SID_H,
                },
                {
                    "ts": iso(T0 + 2),
                    "level": "INFO",
                    "target": "fleet::close",
                    "message": "closed",
                    "name": "k656",
                    "session_id": SID_A,
                    "trace_id": heph_tr,
                    "caller_session": SID_H,
                },
                {
                    "ts": iso(T0 + 3),
                    "level": "WARN",
                    "target": "fleet::delegate",
                    "message": "LANE LINE",
                    "id": "1207-121212-cafe",
                    "trace_id": lane_tr,
                    "caller_session": SID_H,
                },
                {
                    "ts": iso(T0 + 4),
                    "level": "INFO",
                    "target": "fleet::delegate",
                    "message": "LANE WATCH",
                    "id": "1207-121212-cafe",
                    "trace_id": lane_tr,
                },  # the lane's watcher: no caller
                # the foreign units' own lives, an hour later
                {
                    "ts": iso(T0 + 3600),
                    "level": "WARN",
                    "target": "fleet::done",
                    "message": "WORKER TRACE PRIVATE",
                    "trace_id": worker_tr,
                    "caller_session": SID_A,
                },
                {
                    "ts": iso(T0 + 3601),
                    "level": "WARN",
                    "target": "fleet::done",
                    "message": "WORKER A PRIVATE",
                    "trace_id": "5" * 32,
                    "caller_session": SID_A,
                },
                {
                    "ts": iso(T0 + 3602),
                    "level": "WARN",
                    "target": "fleet::done",
                    "message": "WORKER B PRIVATE",
                    "trace_id": "6" * 32,
                    "session_id": sid_b,
                },
            ],
        )
        private = {"WORKER TRACE PRIVATE", "WORKER A PRIVATE", "WORKER B PRIVATE"}
        for argv in (
            ("--pr", "999", "--repo", "k"),
            ("--run", "delegate:1207-121212-cafe"),
        ):
            msgs = {e["msg"] for e in events(*argv, "--since", iso(T0 - 60))}
            self.assertNotIn(
                "heph's own line", msgs, argv
            )  # nor the orchestrator's life
        for argv in (
            ("--session", SID_H[:8]),
            ("--name", "heph"),
            ("--pr", "999", "--repo", "k"),
            ("--run", heph_tr),
            ("--run", "delegate:1207-121212-cafe"),
        ):
            msgs = {e["msg"] for e in events(*argv, "--since", iso(T0 - 60))}
            self.assertFalse(msgs & private, (argv, msgs & private))
        heph = {
            e["msg"] for e in events("--session", SID_H[:8], "--since", iso(T0 - 60))
        }
        self.assertTrue(
            {"window opened", "message not sent", "LANE LINE", "LANE WATCH"} <= heph,
            heph,
        )
        worker = {e["msg"] for e in events("--name", "k656", "--since", iso(T0 - 60))}
        self.assertTrue(
            {"window opened", "WORKER TRACE PRIVATE", "WORKER A PRIVATE"} <= worker,
            worker,
        )

    def test_a_run_or_trace_takes_in_no_session_its_lines_only_name(self) -> None:
        w = "eeeeeeee-5555-4555-8555-555555555555"
        run, tr = "a1b2c3d4e5f6", "9c" * 16
        for caller, joins in ((None, False), (SID_H, False), (w, True)):
            reset()
            line = {
                "ts": iso(T0),
                "level": "INFO",
                "target": "fleet::watch",
                "message": "watched",
                "run_id": run,
                "trace_id": tr,
                "session_id": w,
            }
            if caller:
                line["caller_session"] = caller
            write_jsonl(
                STATE / "log" / "fleet.log",
                [
                    line,
                    {
                        "ts": iso(T0 + 600),
                        "level": "WARN",
                        "target": "fleet::done",
                        "message": "W PRIVATE",
                        "run_id": "ffffffffffff",
                        "trace_id": "8d" * 16,
                        "session_id": w,
                    },
                ],
            )
            for argv in (("--run", run), ("--run", tr)):
                msgs = {e["msg"] for e in events(*argv, "--since", iso(T0 - 60))}
                self.assertIn("watched", msgs, (caller, argv))
                self.assertEqual("W PRIVATE" in msgs, joins, (caller, argv))

    def test_a_unit_is_matched_whole_never_by_a_prefix(self) -> None:
        sid_c = "dddddddd-4444-4444-8444-444444444444"
        for name, tr, sid in (
            ("review-1", "7a" * 16, sid_c),
            ("review-12", "7b" * 16, None),
        ):
            d = STATE / "headless" / name
            d.mkdir(parents=True)
            rec = {
                "name": name,
                "model": "m",
                "started_at": iso(T0),
                "trace_id": tr,
                "parent_trace": "1a" * 16,
                "caller_session": SID_H,
            }
            if sid:
                rec["session_id"] = sid
            (d / "job.json").write_text(json.dumps(rec))
        write_jsonl(
            STATE / "log" / "fleet.log",
            [
                {
                    "ts": iso(T0 + 5),
                    "level": "WARN",
                    "target": "fleet::headless",
                    "message": "review-12 runner line",
                    "trace_id": "7b" * 16,
                },
                {
                    "ts": iso(T0 + 6),
                    "level": "WARN",
                    "target": "fleet::ci",
                    "message": "red run",
                    "run_id": 46832423457,
                    "repo": "k",
                },
            ],
        )
        write_jsonl(
            TMP / "hooks.jsonl",
            [
                {
                    "ts": iso(T0 + 7),
                    "level": "WARN",
                    "target": "claude-prefs::poll-loop",
                    "message": "JOB HOOK REFUSAL",
                    "event": "claude_prefs.hook.refused",
                    "session_id": sid_c,
                },
            ],
        )
        one = {
            e["msg"]
            for e in events("--run", "headless:review-1", "--since", iso(T0 - 60))
        }
        self.assertNotIn("review-12 runner line", one)
        self.assertNotIn("job review-12 on m", one)
        self.assertIn("job review-1 on m", one)
        self.assertIn("JOB HOOK REFUSAL", one, "a job's own session joins its view")
        self.assertEqual(events("--run", "4683", "--since", iso(T0 - 60)), [])

    def test_every_github_call_that_fails_says_gh_s_own_reason(self) -> None:
        bindir = TMP / "bin"
        bindir.mkdir(exist_ok=True)
        gh = bindir / "gh"
        gh.write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, sys\n"
            "a = ' '.join(sys.argv[1:])\n"
            "if os.environ['GH_FAIL'] in a:\n"
            "    sys.exit('HTTP 404: Not Found (' + os.environ['GH_FAIL'] + ')')\n"
            "if 'commits/' in a:\n"
            "    print('c02dbdc' + '0' * 33)\n"
            "elif a.startswith('run list'):\n"
            "    print('[]')\n"
            "elif '--attempt' in a:\n"
            "    print(json.dumps({'jobs': []}))\n"
            "else:\n"
            "    print(json.dumps({'attempt': 1, 'headBranch': 'main', 'workflowName': 'CI'}))\n"
        )
        gh.chmod(0o755)
        old = os.environ["PATH"]
        os.environ["PATH"] = f"{bindir}:{old}"
        try:
            for point, call in (
                (
                    "commits/",
                    lambda: list(fleet_trace.src_github("k", None, "c02dbdc")),
                ),
                ("run list", lambda: list(fleet_trace.src_github("k", "main", None))),
                ("attempt,headSha", lambda: list(fleet_trace.src_github_run("k", 5))),
                ("--attempt 1", lambda: list(fleet_trace.src_github_run("k", 5))),
            ):
                os.environ["GH_FAIL"] = point
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    call()
                self.assertIn(f"HTTP 404: Not Found ({point})", err.getvalue(), point)
        finally:
            os.environ["PATH"] = old
            os.environ.pop("GH_FAIL", None)

    def test_an_unread_attempt_is_said_and_the_run_stops_there(self) -> None:
        bindir = TMP / "bin"
        bindir.mkdir(exist_ok=True)
        gh = bindir / "gh"
        gh.write_text(
            "#!/usr/bin/env python3\n"
            "import json, sys\n"
            "a = sys.argv[1:]\n"
            "if '--attempt' in a:\n"
            "    n = a[a.index('--attempt') + 1]\n"
            "    if n == '1':\n"
            "        sys.exit('HTTP 502')\n"
            "    print(json.dumps({'jobs': [{'name': 'j', 'conclusion': 'success',"
            " 'startedAt': '2026-12-02T08:00:00Z', 'completedAt': '2026-12-02T08:05:00Z'}]}))\n"
            "elif a[:2] == ['run', 'view']:\n"
            "    print(json.dumps({'attempt': 2, 'headSha': 'c02dbdc0000', 'headBranch': 'main', 'createdAt': '2026-12-02T07:30:00Z',"
            " 'workflowName': 'CI'}))\n"
            "else:\n"
            "    print('[]')\n"
        )
        gh.chmod(0o755)
        old = os.environ["PATH"]
        os.environ["PATH"] = f"{bindir}:{old}"
        try:
            ev = list(fleet_trace.src_github_run("k", 99))
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                shown = run(
                    "--failures",
                    "--run",
                    "99",
                    "--repo",
                    "k",
                    "--gh",
                    "--since",
                    "2026-12-01T00:00:00Z",
                )
        finally:
            os.environ["PATH"] = old
        self.assertIn("cause: HTTP 502", shown)
        self.assertEqual([e["event"] for e in ev], ["ci.attempt.unread"])
        self.assertIn("HTTP 502", ev[0]["attrs"]["why"])
        self.assertNotIn("reason", ev[0], "the tool's gap is no cause of the red")
        self.assertEqual(ev[0]["t"], fleet_trace.parse_ts("2026-12-02T07:30:00Z"))
        red = fleet_trace.event(
            ev[0]["t"] - 60,
            "fleet::ci",
            "ci.red_run",
            "red run",
            "WARN",
            unit="ci:99",
            reason="failed step: test",
        )
        inc = fleet_trace.incidents([red, ev[0]])
        self.assertEqual(
            [(g["first"]["event"], g["reason"]) for g in inc],
            [("ci.red_run", "failed step: test"), ("ci.attempt.unread", None)],
        )

    def test_no_subject_follows_a_units_parent_trace(self) -> None:
        caller, job_tr, lane_tr = "a" * 32, "b" * 32, "c" * 32
        d = STATE / "headless" / "job1"
        d.mkdir(parents=True)
        (d / "job.json").write_text(
            json.dumps(
                {
                    "name": "job1",
                    "model": "m",
                    "started_at": iso(T0),
                    "session_id": SID_A,
                    "trace_id": job_tr,
                    "parent_trace": caller,
                }
            )
        )
        lane = STATE / "delegate" / "1207-101010-abcd"
        lane.mkdir(parents=True)
        (lane / "meta.json").write_text(
            json.dumps(
                {
                    "kind": "research",
                    "engine": "agy",
                    "status": "ok",
                    "trace_id": lane_tr,
                    "parent_trace": caller,
                }
            )
        )
        old = STATE / "delegate" / "1207-101011-beef"
        old.mkdir(parents=True)
        (old / "meta.json").write_text(
            json.dumps(
                {  # before lanes had a trace of their own
                    "kind": "research",
                    "engine": "agy",
                    "status": "ok",
                    "trace_id": caller,
                }
            )
        )
        write_jsonl(
            STATE / "log" / "fleet.log",
            [
                {
                    "ts": iso(T0 + 5),
                    "level": "WARN",
                    "target": "fleet::send",
                    "message": "UNRELATED caller line",
                    "trace_id": caller,
                },
                {
                    "ts": iso(T0 + 6),
                    "level": "INFO",
                    "target": "fleet::headless",
                    "message": "job runner line",
                    "trace_id": job_tr,
                    "parent_trace": caller,
                },
            ],
        )
        for argv in (
            ("--name", "job1"),
            ("--run", "headless:job1"),
            ("--session", SID_A[:8]),
            ("--run", "delegate:1207-101010-abcd"),
            ("--run", "delegate:1207-101011-beef"),
        ):
            msgs = [e["msg"] for e in events(*argv, "--since", iso(T0 - 60))]
            self.assertNotIn("UNRELATED caller line", msgs, argv)
        self.assertIn(
            "job runner line",
            [e["msg"] for e in events("--name", "job1", "--since", iso(T0 - 60))],
        )

    def test_a_stalled_headless_job_names_its_last_words(self) -> None:
        d = STATE / "headless" / "logging-sota"
        d.mkdir(parents=True)
        (d / "job.json").write_text(
            json.dumps(
                {
                    "name": "logging-sota",
                    "model": "m",
                    "started_at": iso(T0),
                    "ended_at": iso(T0 + 600),
                    "result": "stalled",
                    "resumes": 4,
                    "total_cost_usd": 4.95,
                    "trace_id": "e" * 32,
                }
            )
        )
        (d / "runner.log").write_text(
            "2026-12-01 04:50:15 WARN headless job resumed: name=logging-sota said=Credit balance is too low \n"
        )
        ev = events("--name", "logging-sota")
        self.assertEqual(ev[-1]["event"], "headless.stalled")
        self.assertEqual(ev[-1]["level"], "ERROR")
        self.assertEqual(ev[-1]["reason"], "said: Credit balance is too low")
        self.assertEqual(ev[-1]["trace"], "e" * 32)

    def test_a_heavy_run_the_pool_killed_is_a_warning_and_a_failing_suite_is_not(
        self,
    ) -> None:
        write_jsonl(
            TMP / "k" / "history" / "2026-12-02.jsonl",
            [
                {
                    "v": 1,
                    "t": T0,
                    "k": "lock",
                    "e": "ran",
                    "sid": SID_A,
                    "rc": 143,
                    "target": "suite",
                },
                {
                    "v": 1,
                    "t": T0 + 1,
                    "k": "lock",
                    "e": "ran",
                    "sid": SID_A,
                    "rc": 1,
                    "target": "suite",
                },
            ],
        )
        ev = events("--session", SID_A[:8])
        self.assertEqual([e["level"] for e in ev], ["WARN", "INFO"])

    def test_day_logs_long_before_since_are_not_read(self) -> None:
        for day in ("2026-11-01", "2026-11-30", "2026-12-02"):
            write_jsonl(
                TMP / "k" / "history" / f"hook-{day}.jsonl",
                [{"v": 1, "t": T0, "k": "state", "s": "error", "sid": SID_A}],
            )
        read: list[str] = []
        real = fleet_trace.read_jsonl

        def spy(p: Path) -> object:
            read.append(p.name)
            return real(p)

        with mock.patch.object(fleet_trace, "read_jsonl", spy):
            run("--since", iso(T0))
            some = [n for n in read if n.startswith("hook-2026")]
            read.clear()
            run("--session", SID_A[:8])
            every = [n for n in read if n.startswith("hook-2026")]
        self.assertEqual(some, ["hook-2026-11-30.jsonl", "hook-2026-12-02.jsonl"])
        self.assertEqual(len(every), 3)
        self.assertEqual(len(events("--since", "999999d")), 1)
        for old in (
            ["--since", "999999d"],
            ["--since", "999999d", "--utc"],
            ["--until", "999999d"],
            ["--failures", "--hours", "99999999"],
        ):
            self.assertIn("fleet trace: ", run(*old))

    def test_phylax_and_hook_log_lines_are_read(self) -> None:
        write_jsonl(
            TMP / "phylax" / "denied-calls.jsonl",
            [
                {
                    "epoch": T0,
                    "event": "deny",
                    "guard": "g",
                    "session_id": SID_A,
                    "reason": "refused: x",
                    "trace_id": "d" * 32,
                }
            ],
        )
        write_jsonl(
            TMP / "hooks.jsonl",
            [
                {
                    "ts": iso(T0 + 1),
                    "level": "WARN",
                    "target": "claude-prefs::poll-loop",
                    "message": "foreground wait refused",
                    "event": "claude_prefs.hook.refused",
                    "session_id": SID_A,
                }
            ],
        )
        self.assertEqual(
            [e["src"] for e in events("--session", SID_A[:8])],
            ["phylax", "claude-prefs::poll-loop"],
        )

    def test_two_kinds_of_exception_are_two_incidents_that_name_their_cause(
        self,
    ) -> None:
        line = {"level": "ERROR", "target": "fleet::ci", "message": "a pass failed"}
        line |= {"event": "ci.pass_failed", "service": "fleet", "run_id": "a1"}
        kinds = [
            ("PermissionError", "no"),
            ("KeyError", "'x'"),
            ("PermissionError", "no"),
        ]
        write_jsonl(
            STATE / "log" / "ci.log",
            [
                {**line, "ts": iso(T0 + n), "exception.type": k, "exception.message": m}
                for n, (k, m) in enumerate(kinds)
            ],
        )
        out = run("--failures", "--since", iso(T0 - 60))
        self.assertEqual(out.count("ci.pass_failed"), 2, out)
        self.assertIn("PermissionError: no", out)
        self.assertIn("KeyError: 'x'", out)

    def test_the_call_after_a_refusal_is_not_shown_as_a_refusal(self) -> None:
        row = {
            "epoch": T0,
            "event": "deny",
            "guard": "g",
            "session_id": SID_A,
            "id": "1",
        }
        after = {"epoch": T0 + 1, "event": "next_call", "of": "1", "session_id": SID_A}
        write_jsonl(TMP / "phylax" / "denied-calls.jsonl", [row, after])
        self.assertEqual(
            [(e["level"], e["msg"]) for e in events("--session", SID_A[:8])],
            [
                ("WARN", "g refused a call"),
                ("INFO", "the session's next call after a refusal"),
            ],
        )

    def test_heph_notes_are_approximate_and_join_a_pr_they_mention(self) -> None:
        (STATE / "HEPH.md").write_text(
            "- 12-02 01:5x CI red #611 sent to review.\n- 12-02 02:00 unrelated #612\n"
        )
        os.utime(STATE / "HEPH.md", (T0, T0))
        ev = events("--pr", "611")
        self.assertEqual(len(ev), 1)
        self.assertTrue(ev[0]["approx"])
        self.assertIn("≈", run("--pr", "611"))

    def test_the_notes_are_read_under_either_name_and_once(self) -> None:
        """Before the move, after it, and with the two files a save through the old name leaves (#451)."""
        old, new = STATE / "HEPH.md", STATE / "ORCHESTRATOR.md"
        line = "- 12-02 01:5x CI red #611 sent to review.\n"
        old.write_text(line)
        os.utime(old, (T0, T0))
        self.assertEqual(len(events("--pr", "611")), 1)
        old.rename(new)
        old.symlink_to(new.name)
        self.assertEqual(len(events("--pr", "611")), 1)
        self.assertIn("ORCHESTRATOR.md", run("--sources"))
        old.unlink()
        old.write_text(line + "- 12-02 02:00 and #611 again\n")
        os.utime(old, (T0, T0))
        self.assertEqual(len(events("--pr", "611")), 2)


class Transcripts(unittest.TestCase):
    def setUp(self) -> None:
        reset()
        self.tr = TMP / "claude" / "projects" / "p" / f"{SID_H}.jsonl"

    def test_a_usage_limit_names_the_turn_it_ended_and_the_error_state_gets_its_cause(
        self,
    ) -> None:
        write_jsonl(
            self.tr,
            [
                {
                    "type": "assistant",
                    "timestamp": iso(T0),
                    "isApiErrorMessage": True,
                    "error": "rate_limit",
                    "apiErrorStatus": 429,
                    "message": {
                        "content": [{"type": "text", "text": "You've hit your limit"}]
                    },
                }
            ],
        )
        write_jsonl(
            TMP / "k" / "history" / "hook-2026-12-02.jsonl",
            [{"v": 1, "t": T0 + 1, "sid": SID_H, "k": "state", "s": "error"}],
        )
        out = run("--failures", "--since", iso(T0 - 60))
        self.assertIn("turn ended by an API error: rate_limit", out)
        self.assertIn("cause: rate_limit: You've hit your limit", out)

    def test_a_hook_refusal_in_a_tool_result_is_a_warning(self) -> None:
        write_jsonl(
            self.tr,
            [
                {
                    "type": "user",
                    "timestamp": iso(T0),
                    "message": {
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": "t1",
                                "is_error": True,
                                "content": "PreToolUse:Monitor hook error: Foreground polling wait-loop refused.\nmore",
                            }
                        ]
                    },
                }
            ],
        )
        [e] = events("--session", SID_H[:8])
        self.assertEqual((e["event"], e["level"]), ("hook.refused", "WARN"))
        self.assertIn("wait-loop refused", e["reason"])

    def test_a_keryx_clip_cut_names_the_turn_that_stopped_it(self) -> None:
        write_jsonl(
            TMP / "keryx" / "daemon.log",
            [
                {
                    "ts": iso(T0),
                    "level": "INFO",
                    "message": f"say ldqis 526 chars session={SID_H} -> ok",
                },
                {
                    "ts": iso(T0 + 3.9),
                    "level": "INFO",
                    "message": f"stop ldqis 0 chars session={SID_H} -> ok",
                },
                {
                    "ts": iso(T0 + 10),
                    "level": "INFO",
                    "message": f"say ldqis 30 chars session={SID_H} -> ok",
                },
                {
                    "ts": iso(T0 + 13),
                    "level": "INFO",
                    "message": f"stop ldqis 0 chars session={SID_H} -> ok",
                },
            ],
        )
        write_jsonl(
            self.tr,
            [
                {
                    "type": "system",
                    "subtype": "scheduled_task_fire",
                    "timestamp": iso(T0 + 3.8),
                    "taskId": "0eca079c",
                    "cron": "*/20 * * * *",
                }
            ],
        )
        cuts = [
            e
            for e in events("--failures", "--since", iso(T0 - 60))
            if e["event"] == "keryx.clip_cut"
        ]
        self.assertEqual(len(cuts), 1, "a clip that had time to finish is no cut")
        self.assertIn("scheduled task turn 0.10 s before", cuts[0]["reason"])

    def test_a_stop_with_nothing_in_the_transcript_says_so(self) -> None:
        write_jsonl(
            TMP / "keryx" / "daemon.log",
            [
                {
                    "ts": iso(T0),
                    "level": "INFO",
                    "message": f"say x 600 chars session={SID_H} -> ok",
                },
                {
                    "ts": iso(T0 + 5),
                    "level": "INFO",
                    "message": f"stop x 0 chars session={SID_H} -> ok",
                },
            ],
        )
        write_jsonl(
            self.tr, [{"type": "user", "timestamp": iso(T0 + 1), "turnOrigin": "human"}]
        )
        [cut] = [
            e
            for e in events("--failures", "--since", iso(T0 - 60))
            if e["event"] == "keryx.clip_cut"
        ]
        self.assertIn("nothing in the transcript", cut["reason"])


class Subjects(unittest.TestCase):
    def setUp(self) -> None:
        reset()
        write_jsonl(
            STATE / "log" / "ci.log",
            [
                {
                    "ts": iso(T0),
                    "level": "WARN",
                    "target": "fleet::ci",
                    "message": "red run",
                    "repo": "k",
                    "run_id": 11,
                    "branch": "fix/a",
                },
                {
                    "ts": iso(T0 + 1),
                    "level": "WARN",
                    "target": "fleet::ci",
                    "message": "red run",
                    "repo": "k",
                    "run_id": 22,
                    "branch": "main",
                },
                {
                    "ts": iso(T0 + 2),
                    "level": "INFO",
                    "target": "fleet::ci",
                    "message": "red run superseded",
                    "repo": "k",
                    "run_id": 11,
                    "pr": 611,
                },
            ],
        )

    def test_a_pr_pulls_in_its_branch_and_runs(self) -> None:
        self.assertEqual(
            [e.get("run") for e in events("--pr", "611", "--repo", "k")], [11, 11]
        )

    def test_a_pr_does_not_pull_in_a_workers_whole_trace(self) -> None:
        tr = "c" * 32
        write_jsonl(
            STATE / "log" / "fleet.log",
            [
                {
                    "ts": iso(T0 + 3),
                    "level": "WARN",
                    "target": "fleet::ship",
                    "message": "ci red",
                    "repo": "k",
                    "pr": 611,
                    "trace_id": tr,
                },
                {
                    "ts": iso(T0 + 4),
                    "level": "WARN",
                    "target": "fleet::send",
                    "message": "message not sent",
                    "trace_id": tr,
                },
            ],
        )
        msgs = [e["msg"] for e in events("--pr", "611", "--repo", "k")]
        self.assertIn("ci red", msgs)
        self.assertNotIn("message not sent", msgs)

    def test_a_unit_pulls_in_the_lines_of_its_own_trace(self) -> None:
        tr = "d" * 32
        write_jsonl(
            STATE / "log" / "fleet.log",
            [
                {
                    "ts": iso(T0 + 3),
                    "level": "INFO",
                    "target": "fleet::delegate",
                    "message": "delegate started",
                    "id": "1207-000000-abcd",
                    "trace_id": tr,
                },
                {
                    "ts": iso(T0 + 4),
                    "level": "WARN",
                    "target": "fleet::delegate",
                    "message": "delegate refused",
                    "trace_id": tr,
                },
            ],
        )
        msgs = [e["msg"] for e in events("--run", "delegate:1207-000000-abcd")]
        self.assertIn("delegate refused", msgs)

    def test_an_all_digit_fleet_run_id_still_finds_its_lines(self) -> None:
        write_jsonl(
            STATE / "log" / "fleet.log",
            [
                {
                    "ts": iso(T0 + 3),
                    "level": "INFO",
                    "target": "fleet::x",
                    "message": "digits",
                    "run_id": "123456789012",
                }
            ],
        )
        self.assertIn("digits", [e["msg"] for e in events("--run", "123456789012")])

    def test_every_head_a_prs_branch_was_tested_at_joins_its_view(self) -> None:
        import argparse

        a = argparse.Namespace(
            session=None, name=None, pr=[804], repo="k", run=None, commit=None
        )
        subj = fleet_trace.Subject(a, {})
        ev = fleet_trace.event
        red = ev(
            T0,
            "fleet::ci",
            "ci.red_run",
            "red run",
            "WARN",
            repo="k",
            pr=804,
            branch="feat/x",
        )
        green = ev(
            T0 + 60,
            "github",
            "ci.run.success",
            "green",
            repo="k",
            branch="feat/x",
            attrs={"sha": "abcdef1234567"},
        )
        push = ev(
            T0 + 30,
            "klepsydra::hook",
            "ship.push",
            "push k abcdef1",
            repo="k",
            attrs={"sha": "abcdef1234567"},
        )
        other = ev(
            T0 + 40,
            "klepsydra::hook",
            "ship.push",
            "push k 9999999",
            repo="k",
            attrs={"sha": "9999999000000"},
        )
        subj.grow([red, green, push, other])
        self.assertEqual([subj.match(e) for e in (push, other)], [True, False])

    def test_a_line_names_github_run_apart_from_its_own_process(self) -> None:
        line = {
            "ts": iso(T0 + 3),
            "level": "WARN",
            "target": "fleet::ci",
            "event": "ci.red_run",
            "message": "red run",
            "service": "fleet",
            "version": "1",
            "run_id": "123456789012",
            "repo": "k",
        }
        old = {k: v for k, v in line.items() if k != "service"} | {"run_id": 45}
        write_jsonl(STATE / "log" / "ci.log", [line | {"ci_run": 44}, line, old])
        self.assertEqual(
            [e.get("run") for e in fleet_trace.src_ci_log()][-3:], [44, None, 45]
        )
        self.assertFalse(
            [e for e in fleet_trace.src_ci_log() if "ci_run" in e.get("attrs", {})]
        )

    def test_what_failed_in_the_scripts_own_logs_is_shown_each_kind_apart(self) -> None:
        def line(target: str, event: str, **more: object) -> dict:
            return {
                "ts": iso(T0 + 3),
                "level": "ERROR",
                "target": f"fleet::{target}",
                "event": event,
                "message": event,
                "service": "fleet",
                "version": "1",
                "run_id": "a1b2c3d4e5f6",
            } | more

        log = STATE / "log"
        write_jsonl(
            log / "shots.log", [line("shots", "shots.prune_failed", said="locked")]
        )
        write_jsonl(
            log / "whatsnew.log", [line("whatsnew", "whatsnew.not_written", error="E")]
        )
        kinds = ("KeyError", "OSError", ["KeyError"])  # all in one second
        write_jsonl(
            log / "ci.log",
            [line("ci", "ci.pass_failed", **{"exception.type": k}) for k in kinds]
            + [line("ci", "ci.repo_not_read", repo=r) for r in ("one", "two")],
        )
        got = [
            e
            for e in fleet_trace.collect(["shots", "whatsnew", "ci"], {})
            if e["t"] == T0 + 3 and e["level"] == "ERROR"  # not another test's
        ]
        found = fleet_trace.incidents(fleet_trace.dedupe(got))
        self.assertEqual(len(found), 7)
        for path in ("shots", "whatsnew"):
            (log / f"{path}.log").unlink()

    def test_a_run_id_never_grows_to_its_whole_branch(self) -> None:
        write_jsonl(
            STATE / "log" / "ci.log",
            [
                {
                    "ts": iso(T0 + 3),
                    "level": "WARN",
                    "target": "fleet::ci",
                    "message": "red run",
                    "repo": "k",
                    "run_id": 33,
                    "branch": "main",
                }
            ],
        )
        self.assertEqual([e.get("run") for e in events("--run", "22")], [22])

    def test_a_name_finds_its_sessions_and_the_lines_its_commands_wrote(self) -> None:
        (STATE / "panes.tsv").write_text(f"%3\tk656\t/b\t{SID_A}\t/w\t/c\n")
        write_jsonl(
            STATE / "log" / "fleet.log",
            [
                {
                    "ts": iso(T0 + 5),
                    "level": "INFO",
                    "target": "fleet::done",
                    "message": "done",
                    "caller_session": SID_A,
                },
                {
                    "ts": iso(T0 + 6),
                    "level": "INFO",
                    "target": "fleet::done",
                    "message": "someone else's",
                    "caller_session": SID_H,
                },
                # A session's own lines carry the traces of whoever called it; those traces do not join.
                {
                    "ts": iso(T0 + 7),
                    "level": "INFO",
                    "target": "fleet::send",
                    "message": "sent",
                    "session_id": SID_A,
                    "trace_id": "9" * 32,
                },
                {
                    "ts": iso(T0 + 8),
                    "level": "INFO",
                    "target": "fleet::send",
                    "message": "the sender's next line",
                    "trace_id": "9" * 32,
                },
            ],
        )
        ev = events("--name", "k656")
        self.assertEqual([e["msg"] for e in ev], ["done", "sent"])
        self.assertIn("via k656 (aaaaaaaa)", run("--name", "k656"))

    def test_a_workers_launch_line_joins_its_trace(self) -> None:
        (STATE / "panes.tsv").write_text(f"%3\tk656\t/b\t{SID_A}\t/w\t/c\n")
        write_jsonl(
            STATE / "log" / "fleet.log",
            [
                {
                    "ts": iso(T0),
                    "level": "INFO",
                    "target": "fleet::launch",
                    "message": "window opened",
                    "name": "k656",
                    "session_id": SID_A,
                    "worker_trace": "b" * 32,
                    "trace_id": "0" * 31 + "1",
                },
                {
                    "ts": iso(T0 + 9),
                    "level": "INFO",
                    "target": "fleet::heavy",
                    "message": "a child of the worker",
                    "trace_id": "b" * 32,
                },
            ],
        )
        self.assertEqual(
            [e["msg"] for e in events("--name", "k656")],
            ["window opened", "a child of the worker"],
        )

    def test_a_commit_finds_the_push_that_shipped_it(self) -> None:
        write_jsonl(
            TMP / "k" / "history" / "hook-2026-12-02.jsonl",
            [
                {
                    "v": 1,
                    "t": T0,
                    "sid": SID_A,
                    "k": "ship",
                    "e": "push",
                    "sha": "17aadc5b1fef",
                    "repo": "k",
                },
                {
                    "v": 1,
                    "t": T0 + 1,
                    "sid": SID_A,
                    "k": "ship",
                    "e": "push",
                    "sha": "17aadc6000000",
                    "repo": "k",
                },
            ],
        )
        self.assertEqual(
            [e["msg"] for e in events("--commit", "17aadc5")], ["push k 17aadc5"]
        )

    def test_a_short_session_prefix_is_refused(self) -> None:
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            run("--session", "c")


class Failures(unittest.TestCase):
    def setUp(self) -> None:
        reset()

    def test_one_message_from_several_scripts_folds_into_one_incident(self) -> None:
        rows = [
            {
                "ts": iso(T0 + i),
                "level": "WARN",
                "target": f"fleet::{src}",
                "message": "session file parse mismatch",
            }
            for i, src in enumerate(["resume", "doctor", "resume", "close"])
        ]
        write_jsonl(STATE / "log" / "fleet.log", rows)
        out = run("--failures", "--since", iso(T0 - 60))
        self.assertIn("1 incidents", out)
        self.assertIn("×4", out)

    def test_local_shorthand_times_parse_and_a_bad_one_is_a_usage_error(self) -> None:
        import datetime as dt

        now = dt.datetime(2026, 12, 7, 22, 0).timestamp()
        pw = fleet_trace.parse_when
        self.assertEqual(
            pw("12-01 19:00", now), dt.datetime(2026, 12, 1, 19, 0).timestamp()
        )
        self.assertEqual(
            pw("2026-12-02 07:05", now), dt.datetime(2026, 12, 2, 7, 5).timestamp()
        )
        self.assertEqual(pw("08:30", now), dt.datetime(2026, 12, 7, 8, 30).timestamp())
        self.assertEqual(pw("2h", now), now - 7200)
        with self.assertRaises(ValueError):
            pw("13-40 10:00", now)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
            fleet_trace.main(["--since", "bogus"])
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("not a time: 'bogus'", err.getvalue())

    def test_a_derived_event_name_ends_at_a_word(self) -> None:
        write_jsonl(
            STATE / "log" / "fleet.log",
            [
                {
                    "ts": iso(T0),
                    "level": "WARN",
                    "target": "fleet::ci",
                    "message": "queue line not written: no Needs you heading",
                }
            ],
        )
        [e] = events("--since", iso(T0 - 60))
        self.assertEqual(e["event"], "ci.queue_line_not_written_no_needs_you_heading")
        self.assertEqual(fleet_trace.slug("x" * 70), "x" * 60)

    def test_one_red_run_is_one_incident_with_the_alerts_cause(self) -> None:
        ev = fleet_trace.event
        red = ev(
            T0,
            "fleet::ci",
            "ci.red_run",
            "red run",
            "WARN",
            unit="ci:7",
            repo="t",
            branch="b",
        )
        alert = ev(
            T0 + 30,
            "fleet::ci",
            "ci.alert.heph",
            "CI red",
            "WARN",
            unit="ci:7",
            repo="t",
            branch="b",
            reason="ty reports 5 errors",
        )
        ship = ev(
            T0 + 30,
            "klepsydra::ci",
            "ship.ci_red",
            "ci_red t #5",
            "WARN",
            repo="t",
            branch="b",
            pr=5,
        )
        late = ev(
            T0 + 4000,
            "klepsydra::ci",
            "ship.ci_red",
            "ci_red t #5",
            "WARN",
            repo="t",
            branch="b",
            pr=5,
        )
        other = ev(
            T0 + 40,
            "klepsydra::ci",
            "ship.ci_red",
            "ci_red t #6",
            "WARN",
            repo="t",
            branch="c",
            pr=6,
        )
        inc = fleet_trace.incidents([late, other, ship, alert, red])
        self.assertEqual([g["count"] for g in inc], [3, 1, 1])
        self.assertEqual(inc[0]["first"]["event"], "ci.red_run")
        self.assertEqual(inc[0]["reason"], "ty reports 5 errors")

    def test_info_and_a_withdrawn_alert_are_no_failure(self) -> None:
        write_jsonl(
            STATE / "log" / "fleet.log",
            [{"ts": iso(T0), "level": "INFO", "target": "fleet::x", "message": "ok"}],
        )
        write_jsonl(
            STATE / "ci" / "alerts.jsonl",
            [
                {
                    "at": T0,
                    "kind": "withdrawn",
                    "repo": "k",
                    "run_id": 5,
                    "text": "red run withdrawn",
                }
            ],
        )
        self.assertIn("0 incidents", run("--failures", "--since", iso(T0 - 60)))

    def test_the_window_bounds_the_failures(self) -> None:
        write_jsonl(
            STATE / "log" / "fleet.log",
            [
                {
                    "ts": iso(T0 - 7200),
                    "level": "ERROR",
                    "target": "fleet::x",
                    "message": "old",
                }
            ],
        )
        self.assertIn("0 incidents", run("--failures", "--since", iso(T0 - 60)))

    def test_sources_lists_a_missing_source_as_missing(self) -> None:
        out = run("--sources")
        self.assertRegex(out, r"hooks\s+missing")

    def test_source_reads_only_the_sources_it_names(self) -> None:
        shot = {
            "ts": iso(T0),
            "level": "ERROR",
            "target": "fleet::shots",
            "message": "no space for the shot",
        }
        write_jsonl(STATE / "log" / "shots.log", [shot])
        limit = {
            "timestamp": iso(T0 + 1),
            "type": "assistant",
            "isApiErrorMessage": True,
            "message": {"content": [{"type": "text", "text": "the usage limit"}]},
        }
        turn = {"type": "user", "timestamp": iso(T0 + 2), "turnOrigin": "human"}
        write_jsonl(TMP / "claude" / "projects" / "p" / f"{SID_H}.jsonl", [limit, turn])
        stop = f"stop reply 90 chars session={SID_H}"
        write_jsonl(
            TMP / "keryx" / "daemon.log",
            [{"ts": iso(T0 + 3), "level": "INFO", "message": stop}],
        )
        since = ("--since", iso(T0 - 60))
        both = run(*since)
        self.assertIn("no space for the shot", both)
        self.assertIn("the usage limit", both)
        shots = run(*since, "--source", "shots")
        self.assertIn("no space for the shot", shots)
        self.assertNotIn("the usage limit", shots)
        self.assertNotIn(
            "the usage limit", run(*since, "--source", "shots", "--session", SID_H)
        )
        record = run(*since, "--source", "transcripts")
        self.assertNotIn("no space for the shot", record)
        self.assertIn("the usage limit", record)
        voice = run(*since, "--source", "keryx", "--all")
        self.assertIn("stop reply 90 chars", voice)
        self.assertNotIn("turn started by human", voice)
        self.assertIn("turn started by human", run(*since, "--all"))
        named = run(*since, "--source", "shots", "--source", "transcripts")
        self.assertIn("no space for the shot", named)
        self.assertIn("the usage limit", named)

    def test_a_cut_clip_names_no_cause_when_the_transcripts_were_not_read(self) -> None:
        turn = {"type": "user", "timestamp": iso(T0 + 2), "turnOrigin": "human"}
        write_jsonl(TMP / "claude" / "projects" / "p" / f"{SID_H}.jsonl", [turn])
        said = [("say reply 900 chars", 1), ("stop reply 900 chars", 2.5)]
        write_jsonl(
            TMP / "keryx" / "daemon.log",
            [
                {"ts": iso(T0 + at), "level": "INFO", "message": f"{m} session={SID_H}"}
                for m, at in said
            ],
        )
        since = ("--since", iso(T0 - 60), "--failures")
        for sources in ((), ("--source", "keryx", "--source", "transcripts")):
            self.assertIn("stopped by a human turn 0.50 s", run(*since, *sources))
        voice = run(*since, "--source", "keryx")
        self.assertIn("cause: unknown: the transcripts were not read", voice)
        self.assertNotIn("stopped by", voice)

    def test_the_logs_find_a_subjects_transcripts_and_are_not_shown(self) -> None:
        limit = {
            "timestamp": iso(T0 + 1),
            "type": "assistant",
            "isApiErrorMessage": True,
            "message": {"content": [{"type": "text", "text": "the usage limit"}]},
        }
        write_jsonl(TMP / "claude" / "projects" / "p" / f"{SID_H}.jsonl", [limit])
        own = {"session_id": SID_H, "caller_session": SID_H, "agent": "euler"}
        own["trace_id"] = "ab" * 16
        write_jsonl(
            STATE / "log" / "fleet.log",
            [{"ts": iso(T0), "level": "WARN", "message": "a line of the log"} | own],
        )
        since = ("--since", iso(T0 - 60))
        for subject in (("--name", "euler"), ("--run", "ab" * 16)):
            with self.subTest(subject=subject):
                self.assertIn("a line of the log", run(*since, *subject))
                record = run(*since, *subject, "--source", "transcripts")
                self.assertIn("the usage limit", record)
                self.assertNotIn("a line of the log", record)
        launched = {"session_id": SID_H, "agent": "gauss", "message": "launched"}
        write_jsonl(STATE / "log" / "fleet.log", [{"ts": iso(T0)} | launched])
        record = run(*since, "--name", "gauss", "--source", "transcripts")
        self.assertIn("the usage limit", record)

    def test_sources_lists_the_transcripts_and_what_was_not_read(self) -> None:
        write_jsonl(TMP / "claude" / "projects" / "p" / f"{SID_H}.jsonl", [{}])
        self.assertRegex(run("--sources"), r"transcripts +1 files +/.*/projects")
        stop = {"ts": iso(T0), "level": "INFO", "message": f"stop session={SID_H}"}
        write_jsonl(TMP / "keryx" / "daemon.log", [stop])
        self.assertRegex(run("--sources", "--source", "heph"), r"keryx +not read")
        shutil.rmtree(TMP / "claude")
        self.assertRegex(run("--sources"), r"transcripts +missing")


class TraceContext(unittest.TestCase):
    """lib.sh: each process gets a span under its parent's, in the same trace."""

    def sh(self, script: str, **env: str) -> str:
        e = {
            k: v
            for k, v in os.environ.items()
            if k not in ("TRACEPARENT", "FLEET_RUN_ID", "CLAUDE_CODE_SESSION_ID")
        }
        e |= {
            "FLEET_STATE": str(STATE),
            "FLEET_TARGET": "fleet::test",
            "KLEPSYDRA_DIR": str(TMP / "k"),
        } | env
        return subprocess.run(
            ["bash", "-c", f". '{HERE}/lib.sh'; {script}"],
            env=e,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    def lines(self) -> list[dict]:
        return [
            json.loads(x)
            for x in (STATE / "log" / "fleet.log").read_text().splitlines()
        ]

    def setUp(self) -> None:
        reset()

    def test_a_child_keeps_the_trace_and_names_its_parent_span(self) -> None:
        self.sh(f"flog INFO parent; bash -c \". '{HERE}/lib.sh'; flog INFO child\"")
        parent, child = self.lines()
        self.assertRegex(parent["trace_id"], r"^[0-9a-f]{32}$")
        self.assertRegex(parent["span_id"], r"^[0-9a-f]{16}$")
        self.assertNotIn("parent_span_id", parent)
        self.assertEqual(child["trace_id"], parent["trace_id"])
        self.assertEqual(child["parent_span_id"], parent["span_id"])
        self.assertNotEqual(child["span_id"], parent["span_id"])

    def test_an_incoming_traceparent_is_continued(self) -> None:
        tp = "00-" + "a" * 32 + "-" + "b" * 16 + "-01"
        self.sh("flog INFO x", TRACEPARENT=tp)
        [line] = self.lines()
        self.assertEqual(
            (line["trace_id"], line["parent_span_id"]), ("a" * 32, "b" * 16)
        )

    def test_an_invalid_or_all_zero_traceparent_starts_a_new_trace(self) -> None:
        for tp in (
            "00-" + "0" * 32 + "-" + "b" * 16 + "-01",
            "00-" + "a" * 32 + "-" + "0" * 16 + "-01",
            "garbage",
            "00-" + "A" * 32 + "-" + "b" * 16 + "-01",
        ):
            reset()
            self.sh("flog INFO x", TRACEPARENT=tp)
            [line] = self.lines()
            self.assertNotIn(line["trace_id"], ("0" * 32, "a" * 32, "A" * 32), tp)
            self.assertNotIn("parent_span_id", line, tp)

    def test_the_calling_session_is_on_each_line_and_a_named_session_stays_apart(
        self,
    ) -> None:
        self.sh(f"flog INFO x session_id={SID_H}", CLAUDE_CODE_SESSION_ID=SID_A)
        [line] = self.lines()
        self.assertEqual((line["caller_session"], line["session_id"]), (SID_A, SID_H))

    def test_no_calling_session_writes_no_empty_field(self) -> None:
        self.sh("flog INFO x said=")
        [line] = self.lines()
        self.assertNotIn("caller_session", line)
        self.assertEqual(line["said"], "", "an event's own empty field is kept")

    def test_a_stale_run_id_without_a_trace_starts_over_and_one_with_it_is_kept(
        self,
    ) -> None:
        self.sh("flog INFO x", FLEET_RUN_ID="480c1fa7dc90")
        tp = "00-" + "a" * 32 + "-" + "b" * 16 + "-01"
        self.sh("flog INFO y", FLEET_RUN_ID="deadbeef0000", TRACEPARENT=tp)
        x, y = self.lines()
        self.assertEqual(x["run_id"], x["span_id"][:12])
        self.assertEqual(y["run_id"], "deadbeef0000")

    def test_each_command_a_worker_runs_is_its_own_run_and_a_child_keeps_its_parents(
        self,
    ) -> None:
        tp = (
            "00-" + "a" * 32 + "-" + "b" * 16 + "-01"
        )  # a worker's shell: a trace, no run id
        self.sh("flog INFO one", TRACEPARENT=tp)
        self.sh(
            f"flog INFO two; bash -c \". '{HERE}/lib.sh'; flog INFO child\"",
            TRACEPARENT=tp,
        )
        one, two, child = self.lines()
        self.assertEqual({one["trace_id"], two["trace_id"]}, {"a" * 32})
        self.assertNotEqual(one["run_id"], two["run_id"])
        self.assertEqual(child["run_id"], two["run_id"])

    def test_a_new_unit_names_its_caller_and_a_follow_up_rejoins_it(self) -> None:
        tp = "00-" + "a" * 32 + "-" + "b" * 16 + "-01"
        self.sh("fleet_start_unit; flog INFO new", TRACEPARENT=tp)
        self.sh("fleet_start_unit " + "c" * 32 + "; flog INFO again", TRACEPARENT=tp)
        new, again = self.lines()
        self.assertNotEqual(new["trace_id"], "a" * 32)
        self.assertEqual(
            (new["parent_trace"], new["run_id"]), ("a" * 32, new["span_id"][:12])
        )
        self.assertNotIn("parent_span_id", new)
        self.assertEqual(
            (again["trace_id"], again["parent_trace"]), ("c" * 32, "a" * 32)
        )
        reset()
        self.sh("fleet_start_unit " + "a" * 32 + "; flog INFO same", TRACEPARENT=tp)
        [same] = self.lines()
        self.assertEqual(same["trace_id"], "a" * 32)
        self.assertNotIn("parent_trace", same, "rejoining its own unit names no caller")

    def test_no_tmux_server_the_fleet_starts_holds_a_trace(self) -> None:
        sock = f"trace-test-{os.getpid()}"
        tp = "00-" + "a" * 32 + "-" + "b" * 16 + "-01"
        try:
            self.sh(
                "t -f /dev/null new-session -d -s x 'sleep 30'",
                FLEET_SOCK=sock,
                TRACEPARENT=tp,
                FLEET_RUN_ID="deadbeef0000",
            )
            got = subprocess.run(
                ["tmux", "-L", sock, "show-environment", "-g"],
                capture_output=True,
                text=True,
            ).stdout
        finally:
            subprocess.run(["tmux", "-L", sock, "kill-server"], capture_output=True)
        self.assertNotIn("TRACEPARENT=", got)
        self.assertNotIn("FLEET_RUN_ID=", got)

    def test_a_new_traceparent_is_valid_and_new_each_time(self) -> None:
        a, b = self.sh("fleet_new_traceparent; echo; fleet_new_traceparent").split()
        for tp in (a, b):
            self.assertRegex(tp, r"^00-[0-9a-f]{32}-[0-9a-f]{16}-01$")
        self.assertNotEqual(a[3:35], b[3:35])

    def test_an_unreadable_session_file_is_logged_once_per_change(self) -> None:
        fleet = TMP / "k" / "fleet"
        fleet.mkdir(parents=True)
        (fleet / f"{SID_A}.json").write_text("{not json")
        self.sh(
            "fleet_sessions_tsv >/dev/null; fleet_sessions_tsv >/dev/null; fleet_sessions_tsv >/dev/null"
        )
        warn = [
            x for x in self.lines() if x.get("event") == "fleet.session_file.unreadable"
        ]
        self.assertEqual(len(warn), 1)
        (fleet / f"{SID_A}.json").unlink()
        self.sh("fleet_sessions_tsv >/dev/null; fleet_sessions_tsv >/dev/null")
        self.assertEqual(
            [x["event"] for x in self.lines()].count("fleet.session_file.readable"), 1
        )


if __name__ == "__main__":
    unittest.main()
