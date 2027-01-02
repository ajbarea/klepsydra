"""Tests for flog (lib.sh and flog.jq), and that the fleet's Python scripts log the same way
(applog.py): each line against the log schema and samples our
repos share (src-tauri/fleet/tests/fixtures/log/, techne's own files), its version, its
plain copy on stderr, and what happens when no line can be written.
Run: python3 -I fleet/test_flog.py"""

import datetime as dt
import http.server
import importlib.util
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "tests"))
import isolate  # noqa: E402

isolate.here()  # before anything reads a default: never this machine's own fleet
SHARED = HERE.parent / "src-tauri/fleet/tests/fixtures/log"
SCHEMA = json.loads((SHARED / "log_schema.json").read_text())
SAMPLES = [
    json.loads(x) for x in (SHARED / "log_samples.jsonl").read_text().splitlines()
]
TRACE = re.compile(r"00-((?!0{32})[0-9a-f]{32})-((?!0{16})[0-9a-f]{16})-[0-9a-f]{2}")
CRATE = re.search(
    r'^version = "(.+)"', (HERE.parent / "src-tauri/Cargo.toml").read_text(), re.M
)[1]


class Flog(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()

    def flog(
        self, *args: str, set_: str = "", lib: Path = HERE / "lib.sh", **env: str
    ) -> list[dict]:
        """The lines one flog call writes; what it says is in self.said."""
        log = self.tmp / "log/fleet.log"
        log.unlink(missing_ok=True)
        gone = (
            "TRACEPARENT",
            "FLEET_RUN_ID",
            "FLEET_TARGET",
            "FLEET_LOG",
            "CLAUDE_CODE_SESSION_ID",
        )
        e = {
            k: v
            for k, v in os.environ.items()
            if k not in gone and not k.startswith("GIT_")
        }
        e |= {"FLEET_STATE": str(self.tmp), "KLEPSYDRA_DIR": str(self.tmp / "k")} | env
        p = subprocess.run(
            ["bash", "-c", f'. "$1"; shift; {set_}\nflog "$@"', "x", str(lib), *args],
            env=e,
            capture_output=True,
            text=True,
            cwd=self.tmp,
        )
        self.assertEqual((p.returncode, p.stdout), (0, ""), p.stderr)
        self.said = p.stderr
        return (
            [json.loads(x) for x in log.read_bytes().decode().split("\n")[:-1]]
            if log.exists()
            else []
        )

    def test_a_line_is_what_the_shared_samples_say(self) -> None:
        ran = 0
        for s in SAMPLES:
            given, want = s["given"], s["line"]
            own = {"event": given["event"]} if given["event"] is not None else {}
            own |= given["fields"]
            own |= {
                f"exception.{k}": v
                for k, v in (given.get("exception") or {}).items()
                if v
            }
            if any(isinstance(v, (dict, list)) for v in own.values()):
                continue  # a shell call has no lists
            ran += 1
            tp = TRACE.fullmatch(given["traceparent"] or "")
            args = [
                f"{k}={v}" if isinstance(v, str) else f"{k}:={json.dumps(v)}"
                for k, v in own.items()
            ]
            with self.subTest(s["case"]):
                [got] = self.flog(
                    given["level"],
                    given["message"],
                    *args,
                    set_='FLEET_VERSION=$V FLEET_RUN_ID=$R FLEET_TRACE_ID=$T FLEET_SPAN_ID=$S FLEET_PARENT_SPAN=""',
                    V=given["version"],
                    R=given["run_id"],
                    T=tp[1] if tp else "",
                    S=tp[2] if tp else "",
                    FLEET_TARGET=given["target"],
                )
                self.assertRegex(got["ts"], SCHEMA["properties"]["ts"]["pattern"])
                want |= {"ts": got["ts"], "service": "fleet"}
                self.assertEqual(
                    json.dumps(got),
                    json.dumps({k: want[k] for k in got if k in want} | want),
                )
        self.assertGreater(ran, 30)

    def test_a_name_is_secret_by_the_schemas_word_lists(self) -> None:
        m = SCHEMA["x-masked"]

        def kind(name: str) -> str:
            w = [
                x.lower()
                for x in re.findall(
                    r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+", name
                )
            ]
            last, found = -1, ""
            for i, x in enumerate(w):
                two = f"{w[i - 1]} {x}" if i else ""
                if (
                    x in m["words"]
                    or x.endswith(tuple(m["endings"]))
                    or two in m["pairs"]
                ):
                    last, found = i, "one"
                elif (
                    x in m["plurals"]
                    or x.endswith(tuple(e + "s" for e in m["endings"]))
                    or two[:-1] in m["pairs"]
                    and x[-1] == "s"
                ):
                    last, found = i, found or "many"
            return "" if any(x in m["describing"] for x in w[last + 1 :]) else found

        filt = (HERE / "flog.jq").read_text().split("# The patterns of applog.py")[0]
        # Every word the filter names, and every word the schema does.
        vocab = {w for w in re.findall(r"[a-z]{2,}", filt)} | {"pane", "2", "x", "s"}
        vocab |= {
            w
            for k in ("words", "plurals", "endings", "pairs", "describing")
            for x in m[k]
            for w in x.split()
        }
        vocab = sorted(vocab | {w + "s" for w in vocab} | {"x" + w for w in vocab})
        rnd = random.Random(1)
        names = [
            *vocab,
            *(p.replace(" ", "_") + s for p in m["pairs"] for s in ("", "s")),
            "XMLToken",
            "apiKey",
            "API_KEY",
            "tokenCount",
        ]
        names += [
            rnd.choice(("_", "-", ".")).join(rnd.choices(vocab, k=rnd.randint(2, 4)))
            for _ in range(6000)
        ]
        out = subprocess.run(
            [
                "jq",
                "-nc",
                "--args",
                filt + "[$ARGS.positional[] | secret]",
                "--",
                *names,
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        got = dict(zip(names, json.loads(out), strict=True))
        self.assertEqual({k: v for k, v in got.items() if v != kind(k)}, {})
        self.assertEqual({"one", "many", ""}, set(got.values()))
        # The fleet guard's refusals go to the same log: it masks the value of each such name too.
        redact = self.guard().redact
        shown = [
            n
            for n in names
            if got[n] == "one" and "hunter2" in redact(f"{n.replace('.', '_')}=hunter2")
        ]
        self.assertEqual(shown, [])

    def guard(self):
        """fleet_guard.py, which is installed alone and so holds these lists itself."""
        spec = importlib.util.spec_from_file_location(
            "fleet_guard", HERE / "guard/fleet_guard.py"
        )
        sys.path.insert(0, str(HERE / "guard"))
        try:
            guard = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(guard)
        finally:
            sys.path.pop(0)
        return guard

    def test_a_colon_gives_a_number_or_a_truth_value_and_anything_else_stays_text(
        self,
    ) -> None:
        [got] = self.flog(
            "INFO",
            "m",
            "tokens:=512",
            "ok:=true",
            "n=512",
            "n=2",
            "x:=",
            "y:=soon",
            'z:={"a":1}',
            "w:=1 2",
            "nan:=nan",
            "-v=-1",
            "bare",
        )
        own = {k: got[k] for k in list(got)[10:]}
        self.assertEqual(
            own,
            {
                "tokens": 512,
                "ok": True,
                "n": "512",
                "x": "",
                "y": "soon",
                "z": '{"a":1}',
                "w": "1 2",
                "nan": "nan",
                "-v": "-1",
                "bare": "bare",
            },
        )
        self.assertIs(own["ok"], True)

    def test_a_secret_is_on_neither_copy_and_the_plain_one_stays_one_line(self) -> None:
        [got] = self.flog(
            "WARN",
            "two\nlines",
            "api_key=hunter2",
            'body={"password": "hunter2"}',
            "said=\x1b[31ma\tb\x9b\x7f\u2028c",
            "tokens=hunter2",
        )
        self.assertEqual(
            (got["api_key"], got["body"], got["tokens"]),
            ("[masked]", '{"password": [masked]}', "[masked]"),
        )
        self.assertNotIn("hunter2", self.said)
        self.assertRegex(
            self.said,
            r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d WARN two\\nlines api_key=\[masked\] ",
        )
        self.assertEqual(re.findall(r"[^\x20-\x7e]", self.said), ["\n"])

    def test_a_token_of_every_kind_is_masked_at_its_real_length(self) -> None:
        """The schema's forms are the filter's. In two pieces, so no scanner reads a token here."""
        x = SCHEMA["x-tokens"]
        jq = (HERE / "flog.jq").read_text()
        for pattern in ("|".join(x["forms"]), x["start"], f"[^{x['characters']}]"):
            self.assertIn(json.dumps(pattern), jq)
        guard = self.guard()
        self.assertEqual(guard.LOG_TOKENS, "|".join(x["forms"]))
        for start, rest in {
            "sk-ant-": "api03-" + "EXAMPLE_" * 11 + "EXAMPLEAA",
            "ghs_": "12345_eyJEXAMPLE1" + ".eyJEXAMPLE2EXAMPLE3.EXAMPLE_4-EXAMPLE5",
            "github_pat_": "EXAMPLE1EXAMPLE1EXAMPL_" + "EXAMPLE2" * 7 + "abc",
            "xoxp-": "111-222-333-" + "EXAMPLE1" * 4,
            "xoxe.xoxp-": "1-" + "EXAMPLE1" * 20,
            "xapp-": "1-A111-222-" + "EXAMPLE1" * 8,
            "ASIA": "IOSFODNN7EXAMPLE",
        }.items():
            with self.subTest(start):
                token = start + rest
                self.assertEqual(
                    guard.redact(f"curl {token}, stop"), "curl <redacted>, stop"
                )
                room = 4096 - 12  # characters before a token that the cut goes through
                [got] = self.flog(
                    "WARN",
                    f"refused {token}, stop",
                    f"cut={'x ' * (room // 2)}{token}",
                    "name=highs_and_lows_by_city",
                    f'body={{"a": "{"x " * (room // 2 - 4)}{token}"}}',
                    f"saw_{token}=1",
                    f"saw_{start}{rest[::-1] if start == 'ASIA' else rest + 'abc'}=2",
                )
                self.assertEqual(got["message"], "refused [masked], stop")
                self.assertEqual(got["name"], "highs_and_lows_by_city")
                self.assertRegex(
                    got["cut"], r" \[masked\]\[cut, 4096 of \d+ characters\]$"
                )
                self.assertRegex(
                    got["body"], r" \[masked\]\[cut, 4096 of \d+ characters\]$"
                )
                self.assertEqual(
                    (got["saw_[masked]"], got["field.saw_[masked]"]), ("1", "2")
                )
                self.assertNotRegex(json.dumps(got) + self.said, "EXA|MPLE")

    def test_a_secret_in_a_text_the_samples_do_not_cover(self) -> None:
        """Bodies jq reads as other parsers do not, or as no JSON at all."""
        for body, want in (
            (
                r'{"said": "login password=hun)ter2 failed", "icon": "\ud83d"}',
                r'{"said": "login password=[masked]", "icon": "\ud83d"}',
            ),
            ('\ufeff{"a": "token=hun)ter2 x"}', '\ufeff{"a": "token=[masked]'),
            (r'["GET /\ncookie: hunter2; b"]', r'["GET /\ncookie: [masked]"]'),
            (r'["GET /\\ncookie: hunter2; b"]', r'["GET /\\ncookie: [masked]"]'),
            (
                '{"a": "the token: is a word", "b": 1}',
                '{"a": "the token: is a word", "b": 1}',
            ),
            ("{'password=hunter2, user=bob'}", "{'password=[masked], user=bob'}"),
            ("{'token': None, 'x': 1}", "{'token': None, 'x': 1}"),
            ('{"x": "npwd=1"}', '{"x": "npwd=1"}'),
            ("['x password=hun ter2, more', 1]", "['x password=[masked]"),
            ('{"password²": "hunter2", "x": 1}', '{"password²": [masked], "x": 1}'),
            ('{"db pass": "hunter2", "x": 1}', '{"db pass": [masked], "x": 1}'),
            (r'["\\ud83d token=a)hunter2 x"]', r'["\\ud83d token=[masked]"]'),
            ("{'password=ab, e\u0301=hunter2'}", "{'password=[masked]"),
            # An escaped carriage return hides the rest as an escaped line feed does.
            ('{"out": "token=ab\\rc, user=hunter2', '{"out": "token=[masked]'),
            (
                "{\"depth\": 1, 'password=hunter2, x=1'}",
                "{\"depth\": 1, 'password=[masked], x=1'}",
            ),
        ):
            with self.subTest(body[:60]):
                [got] = self.flog("INFO", "m", f"body={body}")
                self.assertEqual(got["body"], want)
                self.assertNotIn("hun", got["body"] + self.said)

    def test_a_secret_deeper_than_jq_reads_is_masked(self) -> None:
        deep = "[" * 300 + '"token=hun)ter2 x"' + "]" * 300
        [got] = self.flog("INFO", "m", f"body={deep}")
        masked = "[" * 300 + '"token=[masked]'
        # jq before 1.8 reads 256 levels, and what it cannot read is masked to the end.
        self.assertIn(got["body"], (masked, masked + '"' + "]" * 300))

    def test_a_secret_is_found_in_every_form_a_name_and_value_take(self) -> None:
        """As the shared Python writer masks each. Each row shows hunter2 when one rule of flog.jq breaks."""
        forms = (
            ("['token=(hunter2)'", "['token=[masked]"),
            ("[(b'token', b'hunter2')]", "[(b'token', [masked])]"),
            ("[('token', 'hunter2')]", "[('token', [masked])]"),
            ('["db pass", "hunter2"]', '["db pass", [masked]]'),
            ('["token" , "hunter2"]', '["token" , [masked]]'),
            ('{"x": "access-token=hunter2"}', '{"x": "access-token=[masked]"}'),
            (r'{"x": "token\n=hunter2"}', r'{"x": "token\n=[masked]"}'),
            (r'{"x": "a\tcookie: hunter2"}', r'{"x": "a\tcookie: [masked]"}'),
            ("[{token: hunter2}]", "[{token: [masked]"),
            ("['token: hunter2']", "['token: [masked]"),
            ("['cookie: a, hunter2']", "['cookie: [masked]"),
            ("[('token', (a, hunter2))]", "[('token', [masked]"),
            (r"{'password': 'a\', hunter2'}", "{'password': [masked]}"),
            ("{'password': null e\u0301=hunter2}", "{'password': [masked]"),
            ('["token\x1c=hunter2"]', '["token\x1c=[masked]'),
            (r'{"x": "token\t=hunter2"}', r'{"x": "token\t=[masked]"}'),
            (r'{"x": "token\n\n=hunter2"}', r'{"x": "token\n\n=[masked]"}'),
            ("{'password': null hunter2==}", "{'password': [masked]"),
            (
                r"""{"x": "{'a': 1, token\": \"hunter2\"}"}""",
                r"""{"x": "{'a': 1, token\": [masked]""",
            ),
            (r'{"x": "{\"db pass\": \"hunter2\"}"}', r'{"x": "{\"db pass\": [masked]'),
            ("[('token', b'a, hunter2')]", "[('token', [masked])]"),
            (
                r'{"a": "password=x)hunter2", "i": "\uD83D"}',
                r'{"a": "password=[masked]", "i": "\uD83D"}',
            ),
            (r'{"token":\n"a}hunter2", 1}', r'{"token":\n[masked], 1}'),
        )
        [got] = self.flog("INFO", "m", *(f"b{i}={x}" for i, (x, _) in enumerate(forms)))
        for i, (body, want) in enumerate(forms):
            with self.subTest(body):
                self.assertEqual(got[f"b{i}"], want)
        self.assertNotIn("hunter2", self.said)

    def test_a_long_line_keeps_the_schemas_keys_and_says_so(self) -> None:
        [got] = self.flog(
            "ERROR",
            "m" * 5000,
            "event=fleet.x",
            "outcome=failure",
            *(f"f{i}={'é' * 4000}" for i in range(20)),
        )
        self.assertTrue(got["message"].endswith("m[cut, 4096 of 5000 characters]"))
        self.assertEqual(
            (got["event"], got["outcome"], "f1" in got), ("fleet.x", "failure", False)
        )
        self.assertRegex(
            got["log_error"],
            r"^the line was \d+ bytes, over 131072; its own fields were left out$",
        )

    def test_the_time_is_now_in_utc(self) -> None:
        [got] = self.flog("INFO", "m", TZ="America/New_York")
        at = dt.datetime.strptime(got["ts"], "%Y-%m-%dT%H:%M:%S.%f%z")
        off = abs((dt.datetime.now(dt.timezone.utc) - at).total_seconds())
        # New York is hours away. A minute leaves room for a clock that steps back.
        self.assertLess(off, 60, got["ts"])

    def test_a_line_holds_no_other_line_end(self) -> None:
        said = "a\u0085b\u2028c\u2029d\ne\rf"
        [got] = self.flog("INFO", said, f"said={said}", "event=")
        self.assertIsNone(got["event"], "an empty event is none")
        self.assertEqual((got["message"], got["said"]), (said, said))
        self.assertEqual(len((self.tmp / "log/fleet.log").read_text().splitlines()), 1)

    def test_a_number_json_cannot_hold_stays_text(self) -> None:
        own = {
            "a": "1e999",
            "b": "18446744073709551616",
            "c": "-9223372036854775809",
            "d": "Infinity",
            "e": "007",
        }
        [got] = self.flog(
            "INFO",
            "m",
            "ok:=-1.5e3",
            "null:=null",
            "lo:=-9223372036854775808",
            "hi:=18446744073709551615",
            *(f"{k}:={v}" for k, v in own.items()),
        )
        self.assertEqual(
            {k: got[k] for k in (*own, "ok", "null", "lo", "hi")},
            own | {"ok": -1500, "null": None, "lo": -(2**63), "hi": 2**64 - 1},
        )

    def test_a_name_the_line_already_has_gets_its_own(self) -> None:
        [got] = self.flog("INFO", "m", "field.message=1", "message=2")
        self.assertEqual(
            [got[k] for k in ("message", "field.message", "field.field.message")],
            ["m", "1", "2"],
        )

    def test_a_line_that_cannot_be_written_is_said(self) -> None:
        self.assertEqual(
            self.flog(
                "ERROR", "the disk is full\n\x1b[31m", set_="FLEET_LIB_DIR=/no/such"
            ),
            [],
        )
        self.assertIn(
            "ERROR a line of fleet::x is missing from the fleet log: jq could not write its 22 characters\n",
            self.said,
        )
        self.assertNotIn("disk", self.said, "only jq masks what is secret in it")

    def test_a_text_too_long_for_a_command_line_is_logged(self) -> None:
        """Linux takes no argument over 128 KiB."""
        token = "ghp_" + "EXAMPLE1" * 4 + "abcd"
        script = (
            'long=$(head -c "$SIZE" /dev/zero | sed "s/./$CHAR/g"); '
            'flog WARN "refused $SAID é" "out=$long" n:=3 last=; flog WARN "$long"'
        )
        for char, size in (("x", 200_000), ("😀", 33_000), ("x", 5000)):
            with self.subTest(char=char, size=size):
                (self.tmp / "log/fleet.log").unlink(missing_ok=True)
                got, long, _ = self.flog(
                    "INFO", "m", set_=script, SAID=token, CHAR=char, SIZE=str(size)
                )
                cut = char * 4096 + f"[cut, 4096 of {size} characters]"
                self.assertEqual(got["message"], "refused [masked] é")
                self.assertEqual((got["out"], got["n"], got["last"]), (cut, 3, ""))
                self.assertEqual(long["message"], cut)
                self.assertNotIn("", got)
                self.assertNotIn("EXAMPLE1", self.said)

    def test_half_a_character_in_a_long_text_takes_no_other_value(self) -> None:
        """jq reads a file 4096 bytes at a time, and lost what followed one at such an end."""
        script = (
            "x=$(printf '%4096s' | tr ' ' x); long=$(printf '%30000s' | tr ' ' x); "
            r"for half in $'\xf0\x9f\x98' $'\xf0\x9f' $'\xf0' $'\xe2\x82' $'\xe2' $'\xc3'; do "
            "for ((n = 4080; n < 4092; n++)); do "
            'flog WARN m "said=${x:0:n}$half" password=hunter2 n:=3 "out=$long"; done; done'
        )
        *lines, _ = self.flog("INFO", "m", set_=script)
        self.assertEqual(len(lines), 6 * 12)
        for at, line in enumerate(lines):
            with self.subTest(half=at // 12, at=4080 + at % 12):
                self.assertEqual((line["password"], line["n"]), ("[masked]", 3))
                self.assertEqual(line["said"].rstrip("\ufffd"), "x" * (4080 + at % 12))
        self.assertNotIn("hunter2", self.said)

    def test_a_message_is_cut_before_its_tokens_are_looked_for(self) -> None:
        """Each token costs jq a walk from the text's start: 820 KB of them took over 40 s."""
        token = "ghp_" + "EXAMPLE1" * 4 + "abcd "
        script = 'long=$(printf "$SAID%.0s" {1..5000}); flog WARN "$long"'
        line, _ = self.flog("INFO", "m", set_=script, SAID=token)
        cut = "[masked] " * 111 + "[masked][cut, 4096 of 205000 characters]"
        self.assertEqual(line["message"][-60:], cut[-60:])
        self.assertIn(line["message"], self.said)
        self.assertLess(len(self.said), 5000)
        self.assertNotIn("EXAMPLE1", self.said)

    def test_a_line_waits_for_the_lock(self) -> None:
        held = (
            'mkdir -p "$FLEET_STATE/log"; exec 7>>"$FLEET_STATE/log/.lock"; flock 7; flog INFO waits & '
            'sleep 1; ls "$FLEET_STATE/log" >"$FLEET_STATE/seen"; flock -u 7; wait'
        )
        lines = self.flog("INFO", "m", set_=held)
        self.assertEqual(
            (self.tmp / "seen").read_text(),
            "",
            "nothing written while another holds the lock",
        )
        self.assertEqual([x["message"] for x in lines], ["waits", "m"])

    def test_writers_at_once_lose_no_line_and_a_full_log_is_renamed(self) -> None:
        many = 'for w in 1 2 3; do (for i in 1 2 3 4 5; do flog INFO "$w.$i"; done) & done; wait'
        kept = self.flog("INFO", "last", set_=many, FLEET_LOG_MAX="1500")
        old = sorted((self.tmp / "log").glob("fleet_*.log"))
        self.assertIn(len(old), (2, 3, 4))
        self.assertTrue(
            all(f.stat().st_size > 1500 for f in old), "renamed only when full"
        )
        lines = [json.loads(x) for f in old for x in f.read_text().splitlines()] + kept
        want = {f"{w}.{i}" for w in (1, 2, 3) for i in (1, 2, 3, 4, 5)} | {"last"}
        self.assertEqual(sorted(x["message"] for x in lines), sorted(want))
        self.assertEqual(lines[-1]["message"], "last")
        self.assertEqual(
            self.flog("INFO", "fills it", set_="IFS=,", FLEET_LOG_MAX="1"), []
        )
        self.assertTrue((self.tmp / "log/fleet.log").exists(), "an empty log, not none")

    def checkout(self) -> Path:
        """A small checkout with this lib.sh, its flog.jq and one commit."""
        repo = self.tmp / "repo"
        (repo / "src-tauri").mkdir(parents=True)
        (repo / "fleet").mkdir()
        (repo / "src-tauri/Cargo.toml").write_text(
            '[package]\nname = "k"\nversion = "1.2.3"\n[dependencies]\nx = { version = "9" }\n'
        )
        for f in ("lib.sh", "flog.jq"):
            (repo / "fleet" / f).write_bytes((HERE / f).read_bytes())
        self.git(repo, "init", "-q", "-b", "main")
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-qm", "one")
        return repo

    def git(self, repo: Path, *args: str) -> str:
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {
            "GIT_CONFIG_GLOBAL": "/dev/null"
        }
        who = ("-c", "user.name=t", "-c", "user.email=t@example.com")
        return subprocess.run(
            ["git", "-C", str(repo), *who, *args],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    def test_a_script_that_stops_at_an_error_still_logs(self) -> None:
        repo = self.checkout()
        self.git(repo, "pack-refs", "--all")
        for git in ("packed", "none"):
            with self.subTest(git):
                [got] = self.flog(
                    "INFO",
                    "m",
                    set_="set -euo pipefail; IFS=,",
                    lib=repo / "fleet/lib.sh",
                )
                self.assertEqual(got["message"], "m")
            if (repo / ".git").exists():
                (repo / ".git").rename(self.tmp / "gone")

    def test_a_line_with_nowhere_to_go_does_not_stop_its_script(self) -> None:
        (self.tmp / "full").mkdir()
        (self.tmp / "full/fleet.log").symlink_to("/dev/full")
        (self.tmp / "shut").mkdir(mode=0o555)
        (self.tmp / "file").touch()
        for case, set_, log in (
            ("no folder can be made", "", "file/x/fleet.log"),
            ("the disk is full", "", "full/fleet.log"),
            ("the folder is not ours", "", "shut/fleet.log"),
            ("stderr is closed", "exec 2>&-;", "log/fleet.log"),
            (
                "stderr is closed and there is no jq",
                "exec 2>&-; jq() { false; };",
                "log/fleet.log",
            ),
        ):
            with self.subTest(case):
                self.flog(
                    "INFO",
                    "m",
                    set_=f"set -euo pipefail; {set_}",
                    FLEET_LOG=str(self.tmp / log),
                )

    def test_the_log_gets_the_line_when_nobody_reads_stderr(self) -> None:
        env = os.environ | {
            "FLEET_STATE": str(self.tmp),
            "KLEPSYDRA_DIR": str(self.tmp / "k"),
        }
        env["FLEET_LOG"] = str(self.tmp / "piped.log")
        read, write = os.pipe()
        os.close(read)
        script = '. "$1"; trap - PIPE; flog INFO kept; flog INFO after'
        subprocess.run(
            ["bash", "-c", script, "x", str(HERE / "lib.sh")],
            env=env,
            cwd=self.tmp,
            stderr=write,
        )
        os.close(write)
        self.assertIn('"message":"kept"', (self.tmp / "piped.log").read_text())

    def test_a_log_that_cannot_be_opened_is_not_the_callers_file(self) -> None:
        (self.tmp / "held").mkdir()
        self.flog(
            "INFO",
            "m",
            set_='exec 8>"$FLEET_STATE/mine"',
            FLEET_LOG=str(self.tmp / "held"),
        )
        self.assertEqual((self.tmp / "mine").read_text(), "")
        self.assertIn("held", self.said)

    def test_a_line_that_misses_the_log_is_still_on_stderr(self) -> None:
        for log in ("file/x/fleet.log", "held"):
            (self.tmp / "file").touch()
            (self.tmp / "held").mkdir(exist_ok=True)
            with self.subTest(log):
                self.flog("INFO", "still said", FLEET_LOG=str(self.tmp / log))
                self.assertIn("INFO still said", self.said)

    def test_the_version_names_the_commit_however_git_keeps_it(self) -> None:
        self.assertTrue(self.flog("INFO", "m")[0]["version"].startswith(CRATE))
        repo = self.checkout()

        def version(where: Path) -> str:
            return self.flog("INFO", "m", lib=where / "fleet/lib.sh")[0]["version"]

        def commit(where: Path) -> str:
            return "1.2.3+" + self.git(where, "rev-parse", "HEAD")[:12]

        self.assertEqual(version(repo), commit(repo), "a loose ref")
        self.git(repo, "worktree", "add", "-q", "-b", "a/b", str(self.tmp / "wt"))
        self.git(self.tmp / "wt", "commit", "-q", "--allow-empty", "-m", "two")
        self.assertNotEqual(commit(self.tmp / "wt"), commit(repo))
        self.assertEqual(
            version(self.tmp / "wt"), commit(self.tmp / "wt"), "a worktree"
        )
        (self.tmp / "wt/.git").write_text("gitdir: ../repo/.git/worktrees/wt\n")
        self.assertEqual(
            version(self.tmp / "wt"),
            commit(self.tmp / "wt"),
            "a worktree's relative path",
        )
        self.git(repo, "pack-refs", "--all")
        self.assertEqual(version(repo), commit(repo), "a packed ref")
        self.assertEqual(
            version(self.tmp / "wt"), commit(self.tmp / "wt"), "a worktree's packed ref"
        )
        self.git(repo, "checkout", "-q", "--detach")
        self.assertEqual(version(repo), commit(repo), "no branch")
        (repo / ".git").rename(self.tmp / "gone")
        self.assertEqual(version(repo), "1.2.3", "no repository")
        (repo / "src-tauri/Cargo.toml").unlink()
        self.assertEqual(version(repo), "0", "nothing to read")

    def test_a_script_that_changes_folder_still_finds_the_filter(self) -> None:
        self.checkout()
        for lib, cd in (("repo/fleet/lib.sh", "cd /"), ("lib.sh", "cd /")):
            with self.subTest(lib):
                if lib == "lib.sh":
                    (self.tmp / "lib.sh").write_bytes((HERE / "lib.sh").read_bytes())
                    (self.tmp / "flog.jq").write_bytes((HERE / "flog.jq").read_bytes())
                self.assertEqual(
                    self.flog("INFO", "m", set_=cd, lib=Path(lib))[0]["message"], "m"
                )


class Repeats(unittest.TestCase):
    """flog_change and its kin: a repeated state is logged when it changes, with one closing
    line, and no first failure or change of reason goes unlogged."""

    setUp, flog = Flog.setUp, Flog.flog
    TRY = 'try() { FLEET_NOW=$1 flog_change send-7 "$2" WARN "not sent" event=fleet.a.b pane=%7 why="$2"; }\n'

    def run_(self, script: str, **env: str) -> list[tuple]:
        """(message, times, why) of each line SCRIPT logs; flog itself adds one, "end"."""
        self.rows = self.flog("INFO", "end", "event=fleet.a.end", set_=self.TRY + script, **env)
        for r in self.rows:
            self.assertEqual(set(SCHEMA["required"]) - set(r), set())
            self.assertRegex(r["event"], r"^fleet(\.[a-z_]+){2,}$")
        self.assertEqual(self.rows[-1]["message"], "end")
        return [(r["message"], r.get("times"), r.get("why")) for r in self.rows[:-1]]

    def test_a_retried_failure_is_one_line_and_a_closing_one(self) -> None:
        got = self.run_("for i in {1..226}; do try $((1000 + i * 30)) busy; done; flog_change_end send-7; flog_change_end send-7")
        self.assertEqual(got, [("not sent", None, "busy"), ("not sent: 226 times in all", 226, "busy")])
        last = self.rows[1]
        self.assertEqual((last["event"], last["repeated"], last["pane"], last["level"]), ("fleet.log.repeats_ended", "fleet.a.b", "%7", "INFO"))
        self.assertEqual((last["first"], last["last"]), ("1970-01-01T00:17:10Z", "1970-01-01T02:09:40Z"))
        self.assertEqual(list((self.tmp / "repeats").iterdir()), [])

    def test_a_new_reason_is_logged_at_once_and_closes_the_old_one(self) -> None:
        got = self.run_("try 1 a; try 2 a; try 3 b; try 4 a; try 5 a; try 6 a; flog_change_end send-7")
        self.assertEqual(got, [("not sent", None, "a"), ("not sent: 2 times in all", 2, "a"), ("not sent", None, "b"),
                               ("not sent", None, "a"), ("not sent: 3 times in all", 3, "a")])  # fmt: skip

    def test_one_failure_has_no_closing_line_but_a_recovery_has_its_own(self) -> None:
        self.assertEqual(self.run_("try 1 a; flog_change_end send-7"), [("not sent", None, "a")])
        up = 'flog_change_end send-7 INFO "it works again" event=fleet.a.recovered'
        got = self.run_(f"{up}; try 1 a; {up}; {up}")
        self.assertEqual(got, [("not sent", None, "a"), ("it works again", 1, None)])

    def test_after_an_hour_without_a_try_it_is_a_first_failure_again(self) -> None:
        got = self.run_("try 1 a; try 2 a; try 3602 a; try 7201 a")
        self.assertEqual(got, [("not sent", None, "a"), ("not sent: 2 times in all", 2, "a"), ("not sent", None, "a")])
        self.assertEqual(self.run_("FLEET_NOW=10800 flog_change_sweep"), [])  # met 3599 s ago
        self.assertEqual(self.run_("FLEET_NOW=10801 flog_change_sweep"), [("not sent: 2 times in all", 2, "a")])

    def test_a_restart_keeps_the_count_and_two_keys_stay_apart(self) -> None:
        self.assertEqual(len(self.run_("try 1 a")), 1)
        other = 'FLEET_NOW=2 flog_change "send-7 x/../y" a WARN "other" event=fleet.a.b'
        self.assertEqual(self.run_(f"try 2 a; {other}; {other}; flog_change_end send-7"), [("other", None, None), ("not sent: 2 times in all", 2, "a")])
        self.assertEqual([f.name for f in (self.tmp / "repeats").iterdir()], ["send-7_x_.._y"])

    def test_a_count_that_cannot_be_kept_logs_every_time(self) -> None:
        (self.tmp / "repeats").write_text("no folder")
        self.assertEqual(self.run_("try 1 a; try 2 a"), [("not sent", None, "a")] * 2)
        (self.tmp / "repeats").unlink()
        for broken in ("", "a", "a\0x\0001\0001\0WARN\0m\0", "a\0001\000"):
            f = self.tmp / "repeats/send-7"
            f.parent.mkdir(exist_ok=True)
            f.write_text(broken)
            self.assertEqual(self.run_("try 1 a; try 2 a"), [("not sent", None, "a")], repr(broken))
            f.write_text(broken)
            self.assertEqual(self.run_("flog_change_sweep; flog_change_end send-7"), [])
            self.assertFalse(f.exists())

    def test_a_count_that_can_no_longer_be_written_logs_every_time(self) -> None:
        self.run_("try 1 a")
        (self.tmp / "repeats/send-7").chmod(0o444)
        self.assertEqual(self.run_("try 2 a; try 3 a"), [("not sent", None, "a")] * 2)

    def test_what_the_log_did_not_get_is_not_counted(self) -> None:
        (self.tmp / "folder.log").mkdir()
        (self.tmp / "full.log").symlink_to("/dev/full")
        nowhere = ("/proc/none/fleet.log", self.tmp / "folder.log", self.tmp / "full.log")
        for broken in (*(f"FLEET_LOG={x}" for x in nowhere), "FLOG_JQ=nonsense"):
            shutil.rmtree(self.tmp / "repeats", ignore_errors=True)
            got = self.run_(f"{broken} try 1 a; {broken} try 2 a; try 3 a; try 4 a; {broken} flog_change_end send-7; flog_change_end send-7")
            self.assertEqual(got, [("not sent", None, "a"), ("not sent: 2 times in all", 2, "a")], broken)
            got = self.run_(f"try 1 a; try 2 a; {broken} try 3 b; try 4 b; flog_change_end send-7")  # nor is a new reason
            self.assertEqual(got, [("not sent", None, "a"), ("not sent: 2 times in all", 2, "a"), ("not sent", None, "b")], broken)

    def test_what_goes_on_for_days_is_in_a_kept_log(self) -> None:
        """The first line goes with the oldest log; each day has another one, with the count so far."""
        noise = 'flog INFO "$(printf %01500d 0)" event=fleet.a.noise; '
        self.run_(f"for i in {{0..89}}; do try $((1000 + i * 3000)) a; (( i % 3 )) || {noise} done", FLEET_LOG_MAX="4000")
        logs = sorted((self.tmp / "log").glob("*.log"))
        rows = [json.loads(x) for f in logs for x in f.read_text().splitlines()]
        kept = [r for r in rows if r["event"] == "fleet.a.b"]
        self.assertEqual(len(logs), 5)
        self.assertEqual([(r["times"], r["first"], r["why"], r["level"]) for r in kept][-1:], [(88, "1970-01-01T00:16:40Z", "a", "WARN")])
        self.assertNotIn(None, [r.get("times") for r in kept], "the first line is still there: the logs hold too much")
        self.assertEqual(self.run_("flog_change_end send-7"), [("not sent: 90 times in all", 90, "a")])

    def test_the_daily_line_comes_once_a_day_and_is_not_lost(self) -> None:
        hours = "for i in {1..25} 25 26; do try $((i * 3500)) a; done"
        self.assertEqual(self.run_(hours), [("not sent", None, "a"), ("not sent", 27, "a")])
        got = self.run_("flog_change_end send-7; for i in {1..25}; do try $((i * 3500)) a; done; FLOG_JQ=nonsense try 91000 a; try 91001 a; try 91002 a; flog_change_end send-7")
        self.assertEqual([t for _, t, _ in got], [27, None, 27, 28])
        (self.tmp / "repeats").mkdir(exist_ok=True)
        got = self.run_("for i in {1..25}; do try $((i * 3500)) a; done; chmod 444 $FLEET_STATE/repeats/send-7; try 91000 a")
        self.assertEqual([t for _, t, _ in got], [None, 26])  # one line, though the count cannot be written

    def test_tries_at_the_same_time_are_one_line_and_all_counted(self) -> None:
        got = self.run_("for i in {1..60}; do try 1 a & done; wait; flog_change_end send-7")
        self.assertEqual(got, [("not sent", None, "a"), ("not sent: 60 times in all", 60, "a")])
        got = self.run_("ends() { for i in {1..20}; do flog_change_end send-7; done; }; for i in {1..40}; do try 1 a & done; ends & wait; flog_change_end send-7")
        counted = sum(t if t else 0 for _, t, _ in got)
        alone = sum(1 for (_, t, _), (_, after, _) in zip(got, [*got[1:], (None, None, None)]) if not t and not after)
        self.assertEqual(counted + alone, 40)  # a first line with no closing one was met once

    def test_a_lock_that_cannot_be_had_stops_nothing(self) -> None:
        (self.tmp / ".repeats.lock").mkdir()
        self.assertEqual(self.run_("set -eu; try 1 a; try 2 a; flog_change_end send-7"), [("not sent", None, "a"), ("not sent: 2 times in all", 2, "a")])

    def test_a_process_killed_as_it_closes_loses_no_closing_line(self) -> None:
        got = self.run_("try 1 a; try 2 a; (flog() { exit 9; }; flog_change_end send-7); flog_change_end send-7")
        self.assertEqual(got, [("not sent", None, "a"), ("not sent: 2 times in all", 2, "a")])

    def test_a_folder_that_lets_nothing_go_loses_nothing(self) -> None:
        self.run_("try 1 a; try 2 a")
        folder = self.tmp / "repeats"
        folder.chmod(0o555)
        self.addCleanup(folder.chmod, 0o755)
        up = 'flog_change_end send-7 INFO "works" event=fleet.a.up'
        got = self.run_(f"set -eu; try 3 b; {up}; {up}; try 4 b; try 5 b; {up}")
        self.assertEqual([m for m, *_ in got], ["not sent: 2 times in all", "not sent", "works", "not sent", "works"])

    def test_a_clock_that_steps_back_hides_nothing(self) -> None:
        self.assertEqual(self.run_("try 9000 a; try 5000 a; try 5001 a"), [("not sent", None, "a")] * 2)
        self.assertEqual(self.run_("FLEET_NOW=10 flog_change_sweep"), [("not sent: 2 times in all", 2, "a")])

    def test_the_count_holds_no_secret_and_the_closing_line_every_field(self) -> None:
        key = "sk-ant-" + "a1" * 12
        kv = f'said="it was {key}" api_key=hunter2hunter n:=3 ok:=true two=$\'l 1\nl 2\''
        got = self.run_(f'for i in 1 2 3; do FLEET_NOW=$i flog_change k "why {key}" WARN "m {key}" event=fleet.a.b {kv}; done')
        self.assertEqual(len(got), 1)
        [f] = (self.tmp / "repeats").iterdir()
        self.assertNotRegex(f.read_text(), "sk-ant-a1|hunter2")
        for why in ('{"api_key": "hunter2hunter"}', "[1, password=hunter2hunter]"):
            self.run_(f"try 1 '{why}'")
            self.assertNotIn("hunter2", (self.tmp / "repeats/send-7").read_text())
        got = self.run_("set -eu; sha256sum() { return 127; }; try 1 '[a]'; try 2 '[b]'; try 3 '[b]'")
        self.assertEqual([w for *_, w in got], ["[a]", "[b]", "[b]"])  # no hash: logged each time
        self.run_("flog_change_end k")
        last = self.rows[0] | {"times": self.rows[0]["times"]}
        self.assertEqual(last["message"], "m [masked]: 3 times in all")
        self.assertEqual([last[k] for k in ("said", "api_key", "n", "ok", "two")], ["it was [masked]", "[masked]", 3, True, "l 1\nl 2"])

    def test_no_token_of_any_form_is_in_the_count(self) -> None:
        starts = ("sk-ant-", "ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_", "xoxb-", "xoxp-", "xapp-", "xwfp-", "AKIA", "ASIA")
        for start in starts:
            token = start + "A1" * 8
            with self.subTest(start):
                got = self.run_(f"try 1 'it was {token}'; try 2 'it was {token}'; flog_change_sweep")
                self.assertEqual([w for *_, w in got][:1], ["it was [masked]"])
                self.run_(f"try 1 'it was {token}'")
                self.assertNotIn(token, (self.tmp / "repeats/send-7").read_text())
                self.run_("flog_change_end send-7")

    def test_the_counts_are_the_users_alone_and_a_long_key_has_a_file(self) -> None:
        call = f'FLEET_NOW=1 flog_change {"k" * 300} a WARN "not sent" event=fleet.a.b'
        self.assertEqual(len(self.run_(f"umask 022; {call}; {call}")), 1)
        self.assertEqual((self.tmp / "repeats").stat().st_mode & 0o777, 0o700)
        self.assertEqual([len(f.name) for f in (self.tmp / "repeats").iterdir()], [200])

    def test_the_resume_services_retries(self) -> None:
        """Its own lines, run here: the name of each, one line for two tries, and the key that closes it."""
        code = (HERE / "resume-at-reset.sh").read_text()
        given = """p=%7 got=not-pasted ACTIVE=A orch=0 RP_SID=s RP_TOKS=5 cur_sid=s cur_toks=5 inbox_name=n msg=/x/m-1.txt
            pane_who() { echo 1 s; }; account_label() { echo A; }; """
        for key, event in (
            ("remote-control", "fleet.remote_control.not_settled"),
            ("ask-back", "fleet.move_back.ask_not_delivered"),
            ("ci-alert", "fleet.ci_alert.not_delivered"),
            ("rotate-ask", "fleet.orchestrator.rotate.ask_not_delivered"),
            ("context-ask", "fleet.context_budget.ask_not_delivered"),
        ):
            with self.subTest(key):
                [said] = re.findall(rf'flog_change "{key}-.*', code)
                [ends] = re.findall(rf'flog_change_end "{key}-[^"]*"', code)
                said = said.removesuffix(";;")
                self.run_(f"{given}\ntwice() {{\n{said}\n{said}\n{ends}\n}}\ntwice 7 A B")
                rows = [(r["event"], r["level"], r.get("repeated"), r.get("times"), r["pane"]) for r in self.rows[:-1]]
                self.assertEqual(rows, [(event, "WARN", None, None, "%7"), ("fleet.log.repeats_ended", "INFO", event, 2, "%7")])

    def test_the_words_of_a_message_are_logged_once_and_kept_nowhere_else(self) -> None:
        said = 'he said "go", then \\ and ,"text":"x"'
        call = 'FLEET_NOW=1 flog_change k why WARN "not sent" event=fleet.a.b pane=%7 text="$SAID" result=held'
        self.run_(f"{call}; {call}", SAID=said)
        self.assertEqual(self.rows[0]["text"], said)
        self.assertNotIn("he said", (self.tmp / "repeats/k").read_text())
        self.run_("flog_change_end k")
        self.assertEqual([self.rows[0].get(k) for k in ("times", "pane", "result", "text")], [2, "%7", "held", None])

    def test_a_pane_id_used_again_is_another_pane(self) -> None:
        fake = 't() { echo "$PROC"; }; live_session() { echo "$SID"; }; one() { FLEET_NOW=$1 PROC=$2 SID=$3; '
        fake += 'FLEET_NOW=$1 flog_change send-7 "held $(pane_who %7)" WARN "not sent" event=fleet.a.b why="$2 $3"; }; '
        got = self.run_(fake + "one 1 100 s1; one 2 100 s1; one 3 200 s1; one 4 200 s2; one 5 200 s2")
        self.assertEqual([w for _, times, w in got if not times], ["100 s1", "200 s1", "200 s2"])

    def test_a_script_under_set_e_goes_on(self) -> None:
        got = self.run_("set -eu; flog_change_end send-7; flog_change_sweep; try 1 a; try 2 a; try 3 b; flog_change_sweep")
        self.assertEqual([w for _, _, w in got], ["a", "a", "b"])

    def test_a_repeat_starts_no_process(self) -> None:
        self.run_("try 1 a; PATH=/nonexistent; for i in {2..50}; do try $i a; done; PATH=/usr/bin:/bin; flog_change_end send-7")
        self.assertEqual(self.rows[1]["times"], 50)  # counted with no program to be had


class DoctorDetails(unittest.TestCase):
    """Which details doctor takes for the same trouble: those that differ in an age, a size or a time."""

    def steady(self, text: str) -> str:
        doctor = (HERE / "doctor.sh").read_text()
        code = doctor[doctor.index("MOVING_RE=") : doctor.index("\n}\n", doctor.index("\nsteady() {")) + 3]
        p = subprocess.run(["bash", "-c", code + 'steady "$1"; printf %s "$STEADY"', "x", text], capture_output=True, text=True, check=True)
        return p.stdout

    def test_the_same_trouble(self) -> None:
        for a, b in (
            ("observed 151 s ago while %116 runs a turn", "observed 9 s ago while %116 runs a turn"),
            ("unread for over 30 min: x (%96, 24645 min), y (%97, 3 min): z", "unread for over 30 min: x (%96, 24646 min), y (%97, 4 min): z"),
            ("failed 1 run in a row since 07:10 (1 min): push failed", "failed 12 runs in a row since 07:10 (1 h 5 min): push failed"),
            ("it was quit at 4:05 PM, and", "it was quit at 11:51 AM, and"),
            ("x overdue since Fri 12-25 09:52 (not-pasted)", "x overdue since Fri 12-25 10:52 (not-pasted)"),
            ("the peak, 4342 MiB, passed the 3831 MiB", "the peak, 5076 MiB, passed the 4300 MiB"),
            ("slot 2 (bash x, 37 min, 1069 of ~1024 MiB); 11 in line (first waiting 62 min); last 24 h: 501 runs, 460 waited 4086 min in all",
             "slot 2 (bash x, 8 min, 9 of ~1024 MiB); 2 in line (first waiting 70 min); last 24 h: 7 runs, 1 waited 2.5 min in all"),
            ("fleet-heph-9 7000/8745, x", "fleet-heph-9 7001/8745, x"),
        ):  # fmt: skip
            self.assertEqual(self.steady(a), self.steady(b))

    def test_another_trouble(self) -> None:
        for a, b in (
            ("undelivered over an hour: kl-1048", "undelivered over an hour: kl-1129"),
            ("no label: klepsydra#1167", "no label: klepsydra#1168"),
            ("still at a limit: %3", "still at a limit: %7"),
            ("on another account: %94 (x)", "on another account: %107 (x)"),
            ("the probe failed (exit 28)", "the probe failed (exit 7)"),
            ("HTTP 502 from the wall", "HTTP 404 from the wall"),
            ("no answer from http://127.0.0.1:8318", "no answer from http://127.0.0.1:8319"),
            ("stale: task-phone-927.src", "stale: task-phone-928.src"),
            ("pid 3819386 (no session, idle 0 min)", "pid 1789420 (no session, idle 0 min)"),
            ("2 differences: fleet accounts sync", "3 differences: fleet accounts sync"),
            ("gone: a1 b2", "gone: a1 b3"),
            ('line 41 ("Keep")', 'line 77 ("Keep")'),
        ):
            self.assertNotEqual(self.steady(a), self.steady(b))


class PythonScripts(unittest.TestCase):
    """What each script writes when it is run, never its functions called from here."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        (self.tmp / "bin").mkdir()

    def ran(
        self, script: str, *args: str, gh: str = "", until: str = "", **env: str
    ) -> list[dict]:
        """The lines SCRIPT wrote, with a `gh` that prints GH and closes nothing, and nothing real
        in reach. UNTIL: it runs for good, and is stopped once a line names that event."""
        fake = self.tmp / "bin/gh"
        fake.write_text(
            "#!/bin/sh\n"
            '[ "$2" != close ] || { echo "HTTP 403 for <me@box.local>" >&2; exit 1; }\n'
            f"printf '%s' '{gh}'\n"
        )
        fake.chmod(0o755)
        gone = ("TRACEPARENT", "FLEET_LOG_LEVEL", "FLEET_QUEUE")
        e = {
            k: v
            for k, v in os.environ.items()
            if k not in gone and not k.startswith("GIT_")
        }
        e |= {
            "HOME": str(self.tmp),
            "PATH": f"{self.tmp}/bin:{os.environ['PATH']}",
            "FLEET_STATE": str(self.tmp / "state"),
            "FLEET_BRIEFING": str(self.tmp / "briefing"),
            "KLEPSYDRA_DIR": str(self.tmp / "k"),
            "FLEET_GH": str(fake),
        } | env
        logs = self.tmp / "state/log"
        with subprocess.Popen(
            ["python3", "-I", str(HERE / script), *args],
            env=e,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=self.tmp,
        ) as p:
            end = time.monotonic() + 30
            while until and p.poll() is None and time.monotonic() < end:
                if any(until in x.read_text() for x in logs.glob("*.log")):
                    break
                time.sleep(0.05)
            if until:
                p.terminate()
            _, self.said = p.communicate(timeout=60)
        self.code = p.returncode
        [log] = logs.glob("*.log")
        self.log = log.name
        return [json.loads(x) for x in log.read_text().splitlines()]

    def fleet_version(self) -> str:
        return subprocess.run(
            [
                "bash",
                "-c",
                '. "$1"; fleet_version; printf %s "$FLEET_VERSION"',
                "x",
                HERE / "lib.sh",
            ],
            env={
                "PATH": os.environ["PATH"],
                "HOME": str(self.tmp),
                "FLEET_STATE": str(self.tmp / "s"),
            },
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    def same_shape(self, lines: list[dict], target: str) -> None:
        for line in lines:
            for key in SCHEMA["required"]:
                self.assertIn(key, line)
            self.assertRegex(line["ts"], SCHEMA["properties"]["ts"]["pattern"])
            self.assertEqual(
                (line["service"], line["version"]), ("fleet", self.fleet_version())
            )
        self.assertEqual(len({line["run_id"] for line in lines}), 1)
        self.assertEqual({line["target"] for line in lines[1:-1]}, {target})
        self.assertEqual(
            [lines[0]["event"], lines[-1]["event"]], ["process.start", "process.stop"]
        )

    def test_the_ci_watch_with_no_login(self) -> None:
        lines = self.ran("ci_watch.py", "--once")
        self.assertEqual((self.code, self.log), (1, "ci.log"), self.said)
        self.same_shape(lines, "fleet::ci")
        self.assertEqual([x["event"] for x in lines[1:-1]], ["ci.no_github_login"])
        self.assertIn("no GitHub login", self.said)

    def test_a_ci_pass_that_cannot_write_says_what_broke(self) -> None:
        (self.tmp / "k").write_text("a file where the folder goes")
        (self.tmp / "state/ci/known.json").mkdir(parents=True)
        (self.tmp / ".claude").mkdir()
        (self.tmp / ".claude/techne.toml").write_text(
            'github_user = "someone"\n[sisters]\n'
        )
        (self.tmp / "briefing").mkdir()
        for name in ("queue.md", "needs-you.md"):  # without them no history is due
            (self.tmp / "briefing" / name).touch()
        lines = self.ran(
            "ci_watch.py", "--once", gh="someone", HTTPS_PROXY="http://127.0.0.1:9"
        )
        self.assertEqual(self.code, 0, self.said)
        failed = [x for x in lines if x["level"] == "ERROR"]
        self.assertEqual(
            [x["event"] for x in failed],
            [
                "ci.backlog_history_not_written",
                "ci.state_not_written",
                "ci.pass_failed",
            ],
        )
        for line in failed:
            self.assertIn(
                line["exception.type"],
                ("FileExistsError", "NotADirectoryError", "IsADirectoryError"),
            )
            self.assertIn(str(self.tmp), line["exception.message"])
            self.assertIn("ci_watch.py", line["exception.stacktrace"])

    def test_the_daily_sweep_says_what_it_did_not_read_and_what_broke(self) -> None:
        (self.tmp / ".claude").mkdir()
        (self.tmp / ".claude/techne.toml").write_text(
            'github_user = "someone"\n[[sisters]]\nname = "one"\nstatus = "active"\n'
        )
        # A proxy that opens no tunnel: a closed port can leave a caller waiting, as on WSL.
        proxy = http.server.HTTPServer(
            ("127.0.0.1", 0), type("Refuses", (http.server.BaseHTTPRequestHandler,), {})
        )
        self.addCleanup(proxy.server_close)
        self.addCleanup(proxy.shutdown)
        proxy.RequestHandlerClass.log_message = lambda *_: None
        threading.Thread(target=proxy.serve_forever, daemon=True).start()
        away = {
            "CI_SWEEP_HOUR": "0",
            "HTTPS_PROXY": f"http://127.0.0.1:{proxy.server_port}",
        }
        lines = self.ran("ci_watch.py", gh="someone", until="ci.daily_sweep", **away)
        named = {x["event"]: x for x in lines}
        self.assertIn("URLError", named["ci.sweep_repo_not_read"]["error"])
        self.assertEqual(named["ci.daily_sweep"]["items"], 0)

        (self.tmp / "state/ci/sweep.json").unlink()
        (self.tmp / "state/ci/sweep-etags.tmp").mkdir()  # where a file is to go
        lines = self.ran(
            "ci_watch.py", gh="someone", until="ci.daily_sweep_failed", **away
        )
        [failed] = [x for x in lines if x["event"] == "ci.daily_sweep_failed"]
        self.assertEqual(
            (failed["level"], failed["exception.type"]), ("ERROR", "IsADirectoryError")
        )

    def test_no_line_of_the_ci_watch_takes_the_name_of_the_process_id(self) -> None:
        """GitHub's run is ci_run: a run_id= given by hand would replace the process's own."""
        self.assertNotRegex((HERE / "ci_watch.py").read_text(), r"\brun_id=")

    def test_a_git_hooks_repo_does_not_change_the_version(self) -> None:
        other = self.tmp / "other"
        subprocess.run(["git", "init", "-q", other], check=True)
        said = subprocess.run(
            [
                sys.executable,
                "-c",
                "import fleet_version as f; print(f.fleet_version())",
            ],
            env=os.environ | {"GIT_DIR": str(other / ".git")},
            cwd=HERE,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(said.stdout.strip(), self.fleet_version())

    def test_the_screenshot_prune(self) -> None:
        repo = self.tmp / "briefing"
        (repo / "shots").mkdir(parents=True)
        subprocess.run(["git", "init", "-q", repo], check=True)
        lines = self.ran("prune_shots.py", gh="[]", BRIEFING_DIR=str(repo))
        self.assertEqual((self.code, self.log), (0, "shots.log"), self.said)
        self.same_shape(lines, "fleet::shots")
        self.assertEqual([x["event"] for x in lines[1:-1]], ["shots.checked"])

    def test_the_wait_for_a_pull_request(self) -> None:
        lines = self.ran("pr_wait.py", "5", "--repo", "o/r", gh="")
        self.assertEqual((self.code, self.log), (3, "pr-wait.log"), self.said)
        self.same_shape(lines, "fleet::pr_wait")
        self.assertEqual(
            [x["event"] for x in lines[1:-1]], ["pr_wait.started", "pr_wait.ended"]
        )

    def test_a_review_that_cannot_be_closed_names_no_address(self) -> None:
        repo = self.tmp / "briefing"
        (repo / "shots").mkdir(parents=True)
        subprocess.run(["git", "init", "-q", repo], check=True)
        issue = {
            "number": 7,
            "title": "Review: shots",
            "body": "## 1. A\n- [x] ok",
            "comments": [],
        }
        lines = self.ran(
            "prune_shots.py",
            "--apply",
            gh=json.dumps([issue]),
            BRIEFING_DIR=str(repo),
        )
        [failed] = [x for x in lines if x["level"] == "ERROR"]
        self.assertEqual(
            (self.code, failed["event"], failed["issue"], failed["said"]),
            (1, "shots.review_not_closed", 7, "HTTP 403 for <[address]>\n"),
        )

    def test_a_long_word_with_no_address_costs_the_prune_little(self) -> None:
        said = subprocess.run(
            [
                sys.executable,
                "-c",
                "import time, prune_shots as p\n"
                "t = time.process_time(); end = p.end_of('a' * 60000)\n"
                "print(len(end), time.process_time() - t < 1)",
            ],
            cwd=HERE,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(said.stdout, "300 True\n")

    def test_a_prune_that_cannot_read_github_says_why(self) -> None:
        repo = self.tmp / "briefing"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", repo], check=True)
        gh = self.tmp / "no-login"
        gh.write_text("#!/bin/sh\necho HTTP 401 >&2\nexit 4\n")
        gh.chmod(0o755)
        lines = self.ran("prune_shots.py", BRIEFING_DIR=str(repo), FLEET_GH=str(gh))
        named = {x["event"]: x for x in lines}
        self.assertEqual(self.code, 1)
        self.assertEqual(
            (
                named["shots.github_not_read"]["said"],
                named["shots.github_not_read"]["exit_code"],
            ),
            ("HTTP 401\n", 4),
        )

    def test_a_copy_inside_another_repo_does_not_take_its_commit(self) -> None:
        repo = self.tmp / "other"
        (repo / "x/fleet").mkdir(parents=True)
        (repo / "x/fleet/fleet_version.py").write_bytes(
            (HERE / "fleet_version.py").read_bytes()
        )
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(repo)]
        subprocess.run(["git", "init", "-q", repo], check=True)
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
        said = subprocess.run(
            [
                sys.executable,
                "-c",
                "import fleet_version as f; print(f.fleet_version())",
            ],
            cwd=repo / "x/fleet",
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(said.stdout, "0\n")

    def test_whats_new_with_no_checkout(self) -> None:
        lines = self.ran("whatsnew.py", "installed", WHATSNEW_REPO=str(self.tmp))
        self.assertEqual((self.code, self.log), (1, "whatsnew.log"), self.said)
        self.same_shape(lines, "fleet::whatsnew")
        [failed] = [x for x in lines if x["level"] == "ERROR"]
        self.assertEqual(failed["event"], "whatsnew.not_written")
        self.assertIn("CalledProcessError", failed["error"])

    def test_whats_new_keeps_one_older_log(self) -> None:
        log = self.tmp / "state/log/whatsnew.log"
        log.parent.mkdir(parents=True)
        for n in range(3):
            log.write_text("x" * (1 << 20) + "\n")
            subprocess.run(
                ["python3", "-I", str(HERE / "whatsnew.py"), "installed"],
                env={"PATH": os.environ["PATH"], "HOME": str(self.tmp)}
                | {
                    "FLEET_STATE": str(self.tmp / "state"),
                    "WHATSNEW_REPO": str(self.tmp),
                },
                capture_output=True,
            )
        older = sorted(x.name for x in log.parent.glob("whatsnew.log.*"))
        self.assertEqual(older, ["whatsnew.log.1"])


if __name__ == "__main__":
    unittest.main()
