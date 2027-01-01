"""Text the fleet pastes into a pane arrives as text: `fleet send`, a brief, an inbox file and
`fleet delegate msg`, each through its real script, into a pane that logs every byte it is given.
A tmux server of its own, stand-ins for Claude Code and agy.

Run: python3 -I fleet/test_plain_text.py [--mutate] [CLASS[.TEST]...]
--mutate takes each condition out of a copy in turn: the test named beside it must then fail."""

import json
import os
import random
import re
import resource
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
sys.path.insert(0, str(HERE))
import plain_text  # noqa: E402

SOCK = f"plaintext-{os.getpid()}"
STATE = TMP / "state"
LOG = STATE / "log" / "fleet.log"
os.environ |= {
    "FLEET_SOCK": SOCK,
    "FLEET_STATE": str(STATE),
    "FLEET_TICK": "0.05",
    "FLEET_START_WAIT": "4",
    "FLEET_TURN_WAIT": "3",
    "FLEET_SENT_ANSWER_WAIT": "0.2",
    "FLEET_DEFAULT_CONFIG": str(TMP / "cfg"),
    "FLEET_ACCOUNTS": str(TMP / "cfg"),
    "FLEET_HOOK_DIR": str(ROOT / "hooks"),
    "FLEET_SYSTEMD_RUN": "none",
    "FLEET_MIN_AVAIL_MB": "1",
    "FLEET_ENGINE_PASS": "AGY_RAW",  # what the stand-in reads
    "FLEET_AGY": str(TMP / "bin" / "agy"),
    "FLEET_AGY_MODELS": "gemini-4-hydrogen-high",
    "FLEET_DELEGATE_POLL": "0.3",
    "FLEET_SEND_CMD": "true",  # a lane's notice is not what these tests read
}

PASTE, END = b"\x1b[200~", b"\x1b[201~"
CONTROLS = [c for c in (*range(0x20), *range(0x7F, 0xA0)) if chr(c) not in "\t\n"]
TEXTS = {
    "code": 'if [[ $a == *"\\x1b[0m"* ]]; then\n\tprintf \'%s\\n\' "$a" | grep -E "^[a-z]+\\s$" && exit 1\nfi # `x` ~ ^ \\',
    "emoji": "\u2764\ufe0f 1\ufe0f\u20e3 \u2764\ufe0f\u200d\U0001f525 \U0001f468\u200d\U0001f469\u200d\U0001f467\u200d\U0001f466 "
    "\U0001f44d\U0001f3fd \U0001f1fa\U0001f1f8 \U0001f3f4\U000e0067\U000e0062\U000e0073\U000e0063\U000e0074\U000e007f",
    "right to left": "\u05e9\u05dc\u05d5\u05dd run.sh\u200f (PR #12)\n\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645 \u0627\u0644\u0639\u0631\u0628\u064a\u0629 \u061c12",
    "joined scripts": "\u0915\u094d\u200d\u0937 \u0dc1\u0dca\u200d\u0dbb\u0dd3 \u0e20\u0e32\u0e29\u0e32\u200b\u0e44\u0e17\u0e22 \u1820\u180b \u845b\U000e0100",
    "right to left from the first mark": "\u200f\u05e9\u05dc\u05d5\u05dd (a)",
    "accents": "na\u00efve cafe\u0301 \u20ac5\u00a0000 \u201cquoted\u201d \u2026 \u2714 \u250c\u2500\u2510 \u65e5\u672c\u8a9e\u3000\ud55c\uae00",
    "escapes written out": r"\x1b[31m \u202e \033[0m \n \t %s $'\e'",
}

AGY = """#!/usr/bin/env python3
import os, select, sys, termios, time, tty
fd, raw = sys.stdin.fileno(), open(os.environ["AGY_RAW"], "ab", buffering=0)
tty.setraw(fd)
hist, line, inside, busy, buf = [], b"", False, 0.0, b""
sys.stdout.write("\\x1b[?2004h")
def draw():
    foot = "esc to cancel" if busy else "? for shortcuts"
    rule = "\\u2500" * 60
    sys.stdout.write("\\x1b[2J\\x1b[H" + "\\r\\n".join(["  Antigravity CLI", *hist, rule, ">", rule, foot]))
    sys.stdout.flush()
draw()
while True:
    if busy and time.time() > busy:
        busy = 0.0
        hist.append("  an answer")
        draw()
    if not select.select([fd], [], [], 0.1)[0]:
        continue
    data = os.read(fd, 65536)
    raw.write(data)
    buf += data
    while buf:
        if buf.startswith(b"\\x1b[200~"):
            inside, buf = True, buf[6:]
        elif buf.startswith(b"\\x1b[201~"):
            inside, buf = False, buf[6:]
        elif buf[:1] == b"\\r" and not inside:
            hist += ["\\u2500" * 60, "> " + line.decode("utf-8", "replace")]
            line, buf, busy = b"", buf[1:], time.time() + 1
            draw()
        else:
            line, buf = line + buf[:1], buf[1:]
"""


FLAG = "\U0001f3f4"


def tags(s: str) -> str:
    return "".join(chr(0xE0000 + ord(c)) for c in s)


def written(s: str) -> str:
    return "".join(rf"\U{0xE0000 + ord(c):08x}" for c in s)


def tmux(*args: str) -> str:
    return subprocess.run(["tmux", "-L", SOCK, *args], check=True, capture_output=True, text=True).stdout.strip()


def shell(code: str, *args: str, inp: bytes = b"", **env: str) -> subprocess.CompletedProcess[bytes]:
    """CODE after lib.sh, as a fleet script runs it."""
    r = subprocess.run(
        ["bash", "-c", f'set -u; . "{HERE}/lib.sh"; {code}', "t", *args],
        input=inp, capture_output=True, env=os.environ | env, timeout=120, check=False,
    )  # fmt: skip
    if b"unbound variable" in r.stderr:
        raise AssertionError(r.stderr)
    return r


def lines(event: str) -> list[dict]:
    rows = [json.loads(x) for x in LOG.read_text(encoding="utf-8").splitlines()] if LOG.exists() else []
    return [r for r in rows if r["event"] == event]


def as_typed(text: str) -> bytes:
    """What a pane gets for TEXT and nothing else: one paste, then Enter. tmux writes a line break
    as a carriage return, as a terminal does."""
    return PASTE + text.encode().replace(b"\n", b"\r") + END + b"\r"


def setUpModule() -> None:
    for d in ("bin", "cfg", "state/log", "state/send"):
        (TMP / d).mkdir(parents=True, exist_ok=True)
    (TMP / "bin" / "agy").write_text(AGY, encoding="utf-8")
    (TMP / "bin" / "agy").chmod(0o755)
    os.environ["AGY_RAW"] = str(TMP / "agy.raw")
    tmux("-f", "/dev/null", "new-session", "-d", "-s", "fleet", "-x", "200", "-y", "50", "sleep 100000")


def tearDownModule() -> None:
    subprocess.run(["tmux", "-L", SOCK, "kill-server"], capture_output=True, check=False)
    subprocess.run(["chmod", "-R", "u+w", str(STATE)], capture_output=True, check=False)


class Cleaned(unittest.TestCase):
    """plain_text.py by itself: every byte class, and the text that must stay as it is."""

    def shown(self, data: bytes) -> str:
        return plain_text.clean(data)[0]

    def test_every_control_character_is_written_out(self):
        for c in CONTROLS:
            if c == 0x0D:
                continue
            want = rf"\x{c:02x}"
            with self.subTest(code=want):
                self.assertEqual(plain_text.clean(f"a{chr(c)}b".encode()), (f"a{want}b", 1))

    def test_every_byte_that_is_no_utf8_is_written_out(self):
        for b in range(0x80, 0x100):
            with self.subTest(byte=b):
                self.assertEqual(plain_text.clean(b"a" + bytes([b]) + b"b"), (rf"a\x{b:02x}b", 1))
        for name, data, want in (
            ("overlong", b"\xc0\x9b", r"\xc0\x9b"),
            ("surrogate", b"\xed\xa0\x80", r"\xed\xa0\x80"),
            ("cut short", b"\xe2\x82", r"\xe2\x82"),
            ("past the last code point", b"\xf4\x90\x80\x80", r"\xf4\x90\x80\x80"),
        ):
            with self.subTest(name):
                self.assertEqual(self.shown(data), want)

    def test_a_tab_and_a_line_break_stay_and_a_carriage_return_is_a_line_break(self):
        self.assertEqual(plain_text.clean(b"a\tb\nc"), ("a\tb\nc", 0))
        self.assertEqual(plain_text.clean(b"a\r\nb\rc\n\r\n"), ("a\nb\nc\n\n", 0))

    def test_an_escape_sequence_is_shown_whole(self):
        for data, want in (
            (b"\x1b[31mred\x1b[0m", r"\x1b[31mred\x1b[0m"),
            (b"\x1b]0;title\x07", r"\x1b]0;title\x07"),
            (b"\x1b\x1b[[201~", r"\x1b\x1b[[201~"),
            ("\x9b201~".encode(), r"\x9b201~"),
        ):
            with self.subTest(want):
                self.assertEqual(self.shown(data), want)

    def test_real_text_is_unchanged(self):
        for name, text in TEXTS.items():
            with self.subTest(name):
                self.assertEqual(plain_text.clean(text.encode()), (text, 0))

    def test_what_nobody_can_see_is_written_out(self):
        for name, text, want in (
            ("override", "a\u202eb\u202cc", r"a\u202eb\u202cc"),
            ("isolate", "a\u2066b\u2069c", r"a\u2066b\u2069c"),
            ("override in right-to-left text", "\u05e9\u202eb", "\u05e9\\u202eb"),
            ("zero width space in a word", "pass\u200bword", r"pass\u200bword"),
            ("joiners in a word", "a\u200cb\u200dc\u2060d", r"a\u200cb\u200dc\u2060d"),
            ("a mark with no right-to-left text", "a\u200eb\u200fc", r"a\u200eb\u200fc"),
            ("tag characters", "a\U000e0068\U000e0069", r"a\U000e0068\U000e0069"),
            ("a flag never ended", "\U0001f3f4\U000e0067\U000e0062", "\U0001f3f4\\U000e0067\\U000e0062"),
            ("a run of joiners", "\u5b57\u200d\u200d\u200c", "\u5b57\u200d\\u200d\\u200c"),
            ("a mark after something written out", "\x1b\u200f\u05e9", "\\x1b\\u200f\u05e9"),
            ("a run of marks at the start", "\u200f\u200f\u05e9", "\u200f\\u200f\u05e9"),
            ("a run of marks", "\u05e9\u200f\u200f\u200e", "\u05e9\u200f\\u200f\\u200e"),
            ("a run of selectors", "\u2764\ufe0f\ufe0f\U000e0100", "\u2764\ufe0f\\ufe0f\\U000e0100"),
            ("a joiner after something written out", "\u5b57\x1b\u200d", "\u5b57\\x1b\\u200d"),
            ("a selector on nothing", "a \ufe0f", r"a \ufe0f"),
            ("a selector on each letter", "a\ufe0fb\ufe01c\U000e0101", r"a\ufe0fb\ufe01c\U000e0101"),
            ("another selector on a digit", "1\ufe01 #\U000e0100", r"1\ufe01 #\U000e0100"),
            ("a flag with a longer end", FLAG + tags("gbabcd") + "\U000e007f", FLAG + written("gbabcd") + r"\U000e007f"),
            ("a flag with no country", FLAG + tags("1234") + "\U000e007f", FLAG + written("1234") + r"\U000e007f"),
            ("a flag with no end", FLAG + tags("gb") + "\U000e007f", FLAG + written("gb") + r"\U000e007f"),
            ("annotation", "a\ufff9b\ufffa\ufffb", r"a\ufff9b\ufffa\ufffb"),
            ("blank letters", "a\u3164\uffa0\u115f", r"a\u3164\uffa0\u115f"),
            ("a byte order mark inside", "a\ufeffb", r"a\ufeffb"),
        ):
            with self.subTest(name):
                got, n = plain_text.clean(text.encode())
                self.assertEqual(got, want)
                self.assertGreater(n, 0)

    def test_a_digits_two_selectors_and_each_length_of_flag_stay(self):
        for text in ("1\ufe0e 2\ufe0f #\ufe0f *\ufe0f\u20e3", *(FLAG + tags(x) + "\U000e007f" for x in ("gba", "us12", "gbsct"))):
            with self.subTest(text):
                self.assertEqual(plain_text.clean(text.encode()), (text, 0))

    def test_a_soft_hyphen_and_a_leading_byte_order_mark_go(self):
        self.assertEqual(plain_text.clean("\ufeffwon\u00adder".encode()), ("wonder", 2))

    def test_nothing_that_acts_is_ever_left_and_a_second_pass_changes_nothing(self):
        rng = random.Random(1168)
        parts = [bytes([b]) for b in range(256)] + [chr(c).encode() for c in (*CONTROLS, 0x202E, 0x200B, 0x200D, 0xFE0F, 0xE0041, 0x5E9, 0x1F525)]
        parts += [PASTE, END, b"\x1b[", b"201~", b"\r\n", b"word "]
        bad = {chr(c) for c in CONTROLS}
        for _ in range(3000):
            data = b"".join(rng.choices(parts, k=rng.randrange(1, 30)))
            text, _n = plain_text.clean(data)
            self.assertFalse(bad & set(text), data)
            self.assertEqual(plain_text.clean(text.encode()), (text, 0), data)


class Pane(unittest.TestCase):
    """Into a stand-in Claude Code pane that logs each byte it is given."""

    n = 0

    def setUp(self):
        Pane.n += 1
        self.state, self.log = TMP / f"pane{Pane.n}.json", TMP / f"pane{Pane.n}.log"
        self.state.write_text(json.dumps({"log_raw": True, "on_submit": "none"}), encoding="utf-8")
        self.log.write_text("", encoding="utf-8")
        cmd = f"python3 -I {HERE}/tests/fake_pane.py {self.state} {self.log}"
        self.pane = tmux("new-window", "-d", "-P", "-F", "#{pane_id}", "-t", "fleet:", cmd)
        self.addCleanup(tmux, "kill-window", "-t", self.pane)
        self.assertEqual(shell('wait_for "$1" 15 idle_empty', self.pane).returncode, 0, "the pane never drew its box")
        LOG.unlink(missing_ok=True)

    def raw(self) -> bytes:
        """Every byte the pane got, once it has seen the last Enter."""
        for _ in range(100):
            rows = [x[4:] for x in self.log.read_text(encoding="utf-8").splitlines() if x.startswith("RAW ")]
            got = bytes.fromhex("".join(rows))
            if got.endswith(b"\r") or not got:
                break
            time.sleep(0.05)
        return got

    def send(self, data: bytes) -> str:
        r = subprocess.run(["bash", str(HERE / "send.sh"), self.pane, "-"], input=data, capture_output=True, timeout=60, check=False)
        return r.stdout.decode().strip()

    def test_send_a_paste_end_in_the_text_ends_no_paste(self):
        for name, data in (("7-bit", b"log: \x1b[201~\rone\ntwo\nthree"), ("8-bit", b"log: \x9b201~\rone\ntwo\nthree"), ("UTF-8", "log: \x9b201~\rone\ntwo\nthree".encode())):
            with self.subTest(name):
                self.log.write_text("", encoding="utf-8")
                self.assertEqual(self.send(data), "sent")
                self.assertEqual(self.raw(), as_typed(plain_text.clean(data)[0]))

    def test_send_every_control_character_and_loose_byte_at_once(self):
        data = b"".join(b"%d:" % c + chr(c).encode() + b"\n" for c in CONTROLS)
        data += b"".join(b"%d:" % b + bytes([b]) + b"\n" for b in range(0x80, 0x100)) + b"last"
        self.assertEqual(self.send(data), "sent")
        raw = self.raw()
        self.assertEqual(raw, as_typed(plain_text.clean(data)[0]))
        inside = raw.removeprefix(PASTE).removesuffix(END + b"\r")
        self.assertFalse({*inside} & ({*range(0x20), 0x7F} - {0x09, 0x0D}))
        self.assertIn(rb"0:\x00", inside)

    def test_send_words_given_as_arguments_are_cleaned_too(self):
        r = subprocess.run(["bash", str(HERE / "send.sh"), self.pane, "a\x1b[201~\rb", "c"], capture_output=True, timeout=60, check=False)
        self.assertEqual(r.stdout, b"sent\n")
        self.assertEqual(self.raw(), as_typed("a\\x1b[201~\nb c"))
        self.assertEqual([x["count"] for x in lines("fleet.message.cleaned")], [1])

    def test_send_real_text_arrives_byte_for_byte(self):
        texts = TEXTS | {"long": "\n".join(f"{i} {t}" for i in range(20) for t in TEXTS.values()), "longer than a pipe": "a line of a log\n" * 6000}
        for name, text in texts.items():
            with self.subTest(name):
                self.log.write_text("", encoding="utf-8")
                text += "\n\na last line"
                self.assertEqual(self.send(text.encode()), "sent")
                self.assertEqual(self.raw(), as_typed(text))
        self.assertEqual(lines("fleet.message.cleaned"), [])

    def test_the_log_says_how_many_and_never_what(self):
        self.assertEqual(self.send(b"secretword\x1b[201~\x00\xff"), "sent")
        (row,) = lines("fleet.message.cleaned")
        self.assertEqual((row["level"], row["pane"], row["count"]), ("WARN", self.pane, 3))
        self.assertNotIn("secretword", json.dumps(row))

    def test_a_held_message_is_said_to_be_cleaned_once_it_arrives_not_at_each_try(self):
        tmux("send-keys", "-t", self.pane, "-l", "words")
        self.assertEqual(shell('wait_for "$1" 10 holds_input', self.pane).returncode, 0)
        self.assertEqual([self.send(b"a\x1bb") for _ in range(2)], ["not-pasted"] * 2)
        self.assertEqual(lines("fleet.message.cleaned"), [])
        tmux("send-keys", "-t", self.pane, "-N", "5", "BSpace")
        self.assertEqual(shell('wait_for "$1" 10 box_empty', self.pane).returncode, 0)
        self.assertEqual(self.send(b"a\x1bb"), "sent")
        self.assertEqual([x["count"] for x in lines("fleet.message.cleaned")], [1])

    def test_an_inbox_file_and_a_brief(self):
        f = TMP / "file.txt"
        data = b"one\x1b[201~\r\x15two\nthree\nfour\x00\xe2\x80\xae"
        want = "one\\x1b[201~\n\\x15two\nthree\nfour\\x00\\u202e"
        f.write_bytes(data)
        for call, said in (("inbox_deliver", b"sent"), ("deliver", b"not-delivered")):  # no turn starts here, so a brief's wait runs out
            with self.subTest(call):
                self.log.write_text("", encoding="utf-8")
                LOG.unlink(missing_ok=True)
                r = shell(f'{call} "$1" "$2"', self.pane, str(f))
                self.assertEqual(r.stdout.strip(), said, r.stderr)
                self.assertEqual(self.raw(), as_typed(want))
                self.assertEqual([x["count"] for x in lines("fleet.message.cleaned")], [4])
                self.assertEqual(f.read_bytes(), data, "the caller's file is his own")

    def test_a_brief_that_quotes_a_login_line_is_no_expired_login(self):
        self.state.write_text(json.dumps({"log_raw": True, "on_submit": "none", "echo_lines": True}), encoding="utf-8")
        f = TMP / "quote.txt"
        f.write_bytes(b"The log read:\n\xe2\x8e\xbf  Login expired \x07 Run /login to sign in again")
        r = shell('deliver "$1" "$2"', self.pane, str(f), FLEET_TURN_WAIT="1")
        self.assertEqual(r.stdout.strip(), b"not-delivered", r.stderr)

    def test_typed_text_is_one_plain_line(self):
        r = shell('type_exactly "$1" "$2"', self.pane, "a\x1b[201~\rb\tc\nd")
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = [x[4:] for x in self.log.read_text(encoding="utf-8").splitlines() if x.startswith("RAW ")]
        self.assertEqual(bytes.fromhex("".join(rows)), rb"a\x1b[201~ b c d")

    def test_when_the_cleaner_fails_nothing_is_pasted_and_plain_words_still_go(self):
        stub = TMP / "nopy"
        stub.mkdir(exist_ok=True)
        (stub / "python3").write_text("#!/bin/sh\necho 0\necho half\nexit 1\n", encoding="utf-8")
        (stub / "python3").chmod(0o755)
        path = f"{stub}:{os.environ['PATH']}"
        f = TMP / "dirty.txt"
        f.write_bytes(b"a\x1b[201~b")
        mark = TMP / "pasting"
        for call, said in (("inbox_deliver", b"not-pasted"), ("deliver", b"not-delivered")):
            r = shell(f'{call} "$1" "$2"', self.pane, str(f), PATH=path, FLEET_SEND_MARK=str(mark))
            self.assertEqual(r.stdout.strip(), said, r.stderr)
        self.assertFalse(mark.exists(), "a sender is not told that a paste began")
        self.assertNotEqual(shell('type_exactly "$1" "$2"', self.pane, "a\x1bb", PATH=path).returncode, 0)
        r = subprocess.run(["bash", str(HERE / "send.sh"), self.pane, "-"], input=b"a\x1bb", capture_output=True, env=os.environ | {"PATH": path}, check=False)
        self.assertNotEqual((r.returncode, r.stdout), (0, b"sent\n"))
        self.assertEqual(self.raw(), b"")
        self.assertTrue(lines("fleet.message.clean_failed"))
        r = shell('type_exactly "$1" /exit', self.pane, PATH=path)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_failed_cleaning_is_logged_once_with_its_pane_and_its_end_too(self):
        env = os.environ | {"PATH": f"{no_cleaner()}:{os.environ['PATH']}"}
        for _ in range(3):
            r = subprocess.run(["bash", str(HERE / "send.sh"), self.pane, "-"], input=b"a\x1bb", capture_output=True, env=env, check=False)
            self.assertEqual((r.returncode, r.stdout), (1, b""))
            self.assertIn(b"could not be cleaned", r.stderr, "each caller hears it")
        self.assertEqual([x.get("pane") for x in lines("fleet.message.clean_failed")], [self.pane])
        self.assertEqual(self.send(b"a\x1bb"), "sent")
        self.assertEqual([(x["repeated"], x["times"]) for x in lines("fleet.log.repeats_ended")], [("fleet.message.clean_failed", 3)])

    def test_a_message_that_cannot_be_written_whole_is_not_sent(self):
        r = subprocess.run(["bash", str(HERE / "send.sh"), self.pane, "-"], input=b"x" * 9003, capture_output=True, check=False, **SHORT)
        self.assertEqual((r.returncode, r.stdout), (1, b""), r.stderr)
        self.assertIn(b"could not be written", r.stderr)
        self.assertEqual(self.raw(), b"")
        self.assertEqual(list((STATE / "send").glob("msg-*")), [])

    def test_no_file_is_no_message(self):
        r = shell('inbox_deliver "$1" "$2"', self.pane, str(TMP / "gone.txt"))
        self.assertEqual(r.stdout.strip(), b"not-pasted")
        self.assertEqual(self.raw(), b"")


DIRTY = b"Do\x1b[201~ it.\r\nThen\xe2\x80\xae\x9b this \xf3\xa0\x81\x81\x00 \xe2\x9d\xa4\xef\xb8\x8f\n"
SHOWN = "Do\\x1b[201~ it.\nThen\\u202e\\x9b this \\U000e0041\\x00 \u2764\ufe0f"


def no_cleaner() -> Path:
    """A folder for PATH whose python3 cannot clean, and does all else."""
    d = TMP / "noclean"
    d.mkdir(exist_ok=True)
    (d / "python3").write_text(f'#!/bin/sh\ncase "$*" in *plain_text.py) echo 0; exit 1 ;; esac\nexec {shutil.which("python3")} "$@"\n', encoding="utf-8")
    (d / "python3").chmod(0o755)
    return d


def small_files(most: int = 8192) -> None:
    """No file grows past MOST bytes: a write is cut there and fails, as on a full disk."""
    resource.setrlimit(resource.RLIMIT_FSIZE, (most, most))


SHORT = {"preexec_fn": small_files, "restore_signals": False}  # Python ignores SIGXFSZ, and so then do its children
SHORTER = SHORT | {"preexec_fn": lambda: small_files(512)}  # less than what a headless turn that ended early is told


class Handed(unittest.TestCase):
    """Text a session gets with no paste: a new worker's brief, a headless job's, a delegate's task
    and the orchestrator's handoff state."""

    @classmethod
    def setUpClass(cls):
        cls.bin, cls.got = TMP / "bin2", TMP / "got"
        cls.bin.mkdir()
        stub = f'printf \'%s\' "$*" >"{cls.got}.args"; if [ "$1" = -p ] || [ "$1" = --print ]; then cat >"{cls.got}"; else for a; do :; done; printf \'%s\' "$a" >"{cls.got}"; fi'
        for name, body in {
            "claude": stub,
            "agy": f'cat TASK.md >"{cls.got}"; echo an answer',
            "ant": "echo token",
            "launcher": 'timeout 5 bash -c "$KLEPSYDRA_CLAUDE" >/dev/null 2>&1 </dev/null',
        }.items():
            (cls.bin / name).write_text(f"#!/bin/bash\n{body}\n", encoding="utf-8")
            (cls.bin / name).chmod(0o755)
        # Short shared rules, which launch.sh writes out first: under SHORT the whole ones would be what is cut, not the brief.
        STATE.mkdir(exist_ok=True)
        (STATE / "brief-tail.md").write_text("Resources: a test's own.\n", encoding="utf-8")
        api = TMP / "api"
        api.mkdir()
        (api / "settings.json").write_text('{"apiKeyHelper": "ant token"}', encoding="utf-8")
        cls.repo = TMP / "repo2"
        cls.repo.mkdir()
        git = ["git", "-C", str(cls.repo), "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run([*git, "init", "-q", "-b", "main", "."], check=True)
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
        cls.env = os.environ | {
            "FLEET_CLAUDE": str(cls.bin / "claude"), "FLEET_ANT": str(cls.bin / "ant"), "FLEET_AGY": str(cls.bin / "agy"),
            "FLEET_LAUNCHER": str(cls.bin / "launcher"), "FLEET_DIR": str(TMP), "FLEET_SCOPE": "0", "FLEET_GH": "false",
            "FLEET_CAP_CONF": str(TMP / "none"), "FLEET_MAX_WORKERS": "99", "FLEET_HEADLESS_CONFIG": str(api), "FLEET_LAUNCH_DEADLINE": "5",
        }  # fmt: skip

    def setUp(self):
        LOG.unlink(missing_ok=True)
        self.got.unlink(missing_ok=True)
        self.file = TMP / "handed.md"
        self.file.write_bytes(DIRTY)

    def run_(self, name: str, *args: object, inp: bytes = b"", more: dict | None = None, **env: str) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(["bash", str(HERE / name), *map(str, args)], input=inp, capture_output=True, timeout=120,
            env=self.env | env, check=False, **(more or {}))  # fmt: skip

    def starts(self) -> dict[str, tuple]:
        n = self.id().rsplit(".", 1)[1][5:25].replace("_", "-").strip("-")
        return {
            "launch": ("launch.sh", f"w-{n}", self.file),
            "headless": ("headless.sh", f"h-{n}", self.file, "--repo", self.repo, "--wait"),
            "delegate": ("delegate.sh", "--engine", "agy", "--dir", self.repo, self.file),
        }

    def test_each_is_cleaned_and_the_file_stays_as_it_was(self):
        for name, args in self.starts().items():
            with self.subTest(name):
                self.got.unlink(missing_ok=True)
                LOG.unlink(missing_ok=True)
                r = self.run_(*args)
                self.assertTrue(self.got.exists(), r)
                self.assertTrue(self.got.read_text(encoding="utf-8").rstrip("\n").endswith(SHOWN), self.got.read_bytes())
                self.assertFalse({*self.got.read_bytes()} & ({*range(0x20), 0x7F} - {9, 10}))
                self.assertEqual([x["count"] for x in lines("fleet.message.cleaned")], [5])
                self.assertEqual(self.file.read_bytes(), DIRTY)

    def test_nothing_starts_when_the_cleaning_fails_and_the_caller_hears_it(self):
        for name, args in self.starts().items():
            with self.subTest(name):
                r = self.run_(*args, PATH=f"{no_cleaner()}:{self.env['PATH']}")
                self.assertNotEqual(r.returncode, 0)
                self.assertRegex(r.stderr, b"could not be cleaned(, so nothing starts|; nothing was sent)")
                self.assertFalse(self.got.exists())

    def test_nothing_starts_on_a_text_that_was_cut(self):
        self.file.write_bytes(b"word " * 1801)
        for name, args in self.starts().items():
            with self.subTest(name):
                r = self.run_(*args, more=SHORT)
                self.assertFalse(self.got.exists(), r)
                self.assertTrue(r.returncode or b"status=refused" in r.stdout, r)

    def test_a_headless_job_whose_second_text_was_cut_is_not_started(self):
        self.file.write_bytes(b"Do it.\n")
        for args in ((), ("--wait",)):
            with self.subTest(args):
                r = self.run_("headless.sh", "h-second", self.file, "--repo", self.repo, *args, more=SHORTER)
                self.assertEqual((r.returncode, r.stdout), (1, b""), r)
                self.assertIn(b"takes no more text, so nothing starts", r.stderr)
                self.assertFalse(self.got.exists())
                self.assertFalse((STATE / "headless" / "h-second").exists())

    def test_a_brief_is_checked_as_it_goes_in(self):
        for data, said in ((b"\xef\xbb\xbf--help", b"cannot start with -"), (b"\xc2\xad \n", b"no brief"), (b"\x01" * 40000, b"holds")):
            with self.subTest(said):
                self.file.write_bytes(data)
                r = self.run_("launch.sh", "w-checked", self.file)
                self.assertEqual(r.returncode, 2, r)
                self.assertIn(said, r.stderr)
        self.assertFalse(self.got.exists())

    def test_the_handoff_state_a_new_orchestrator_is_given(self):
        note = "wait\x1b[31m for\u202e it \u2764\ufe0f"
        r = self.run_("handoff.sh", "--note", note)
        self.assertEqual(r.returncode, 0, r)
        out = self.run_("handoff.sh", "--show").stdout.decode()
        self.assertIn("wait\\x1b[31m for\\u202e it \u2764\ufe0f", out)


class Lane(unittest.TestCase):
    """`fleet delegate --interactive` and its follow-ups, into a stand-in agy."""

    def run_(self, *args: str, inp: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(["bash", str(HERE / "delegate.sh"), *args], input=inp, capture_output=True, timeout=120, check=False)

    def test_a_follow_up_is_cleaned_and_its_answer_still_found(self):
        repo, task = TMP / "repo", TMP / "task.md"
        repo.mkdir()
        task.write_text("Look.\n", encoding="utf-8")
        git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run([*git, "init", "-q", "."], check=True)
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
        r = self.run_("--interactive", "--engine", "agy", "--dir", str(repo), str(task))
        self.assertIn(b"status=working", r.stdout, r.stderr)
        lane = re.search(rb"id=(\S+)", r.stdout)[1].decode()
        self.addCleanup(self.run_, "stop", lane)
        meta = STATE / "delegate" / lane / "meta.json"

        def turn(n: str) -> None:
            for _ in range(100):
                if json.loads(meta.read_text(encoding="utf-8")).get("turn") == n and not self.watching(lane):
                    return
                time.sleep(0.1)
            self.fail(f"turn {n} was never read: {meta.read_text(encoding='utf-8')}")

        turn("1")
        raw = TMP / "agy.raw"
        raw.write_bytes(b"")
        LOG.unlink(missing_ok=True)
        r = self.run_("msg", lane, "-", inp=b"why\x1b[201~\r did\x9b\x00 it \xd7\xa9 fail")
        self.assertEqual(r.stdout, b"sent\n", r.stderr)
        self.assertEqual(raw.read_bytes(), as_typed("[fleet:1] why\\x1b[201~ did\\x9b\\x00 it \u05e9 fail"))
        self.assertEqual([x["count"] for x in lines("fleet.message.cleaned")], [3])
        turn("2")

    def watching(self, lane: str) -> bool:
        pid = (STATE / "delegate" / lane / "watch.pid").read_text(encoding="utf-8").strip()
        return Path(f"/proc/{pid}").exists()


KEY = re.compile(r"(Enter|Escape|BSpace|C-[a-z]|q)")
TYPES = re.compile(r"load-buffer|loadb\b|set-buffer|setb\b|paste-buffer|pasteb\b|send-keys|send-prefix|(?:^|[\s;&|(])keys (?=[-\"$A-Z])")
# Each place that hands a pane text not cleaned by pane_paste, or keys the scan cannot read, and why it may.
ALLOWED = {
    ("fleet/lib.sh", "pane_paste", "load-buffer"): "the one paste",
    ("fleet/lib.sh", "pane_paste", "paste-buffer"): "the one paste",
    ("fleet/lib.sh", "type_exactly", "send-keys"): "types what plain_text cleaned",
    ("fleet/delegate.sh", "cmd_interactive", "send-keys"): "the trust dialog's key, a constant of engines.sh",
    ("fleet/orch_cost.py", "tool_kind", "send-keys"): "a word it looks for in a transcript",
    ("fleet/attack_live.sh", "", "send-keys"): "types its own constant questions, on a server of its own",
    ("hooks/klepsydra-launch.sh", "keys", "send-keys"): "the launcher's keys, checked at each call",
    ("hooks/klepsydra-launch.sh", "run_command", "keys"): "types a command, a constant at each call",
}


def typing(path: Path) -> set[tuple[str, str]]:
    """(function, tmux command) of each line of PATH that gives a pane more than named keys."""
    out, fn = set(), ""
    for line in path.read_text(encoding="utf-8").replace("\\\n", " ").splitlines():
        if m := re.match(r"\s*(?:def\s+)?(\w+)\s*\(.*\)\s*(?:->.*)?[{:(]", line):
            fn = m[1]
        elif line.startswith("}"):
            fn = ""
        if line.lstrip().startswith(("#", "//")):
            continue
        for m in TYPES.finditer(line):
            what = m[0].strip(" \t;&|(")
            if what in ("send-keys", "keys"):
                rest = re.split(r"\s(?:&&|\|\|)|;|\s2>|\s\|", line[m.end() :])[0]
                rest = re.sub(r"(^|\s)-[tN]\s+(\"[^\"]*\"|\S+)", " ", rest).strip(" }")
                if rest == "-X cancel" or all(KEY.fullmatch(k) for k in rest.split()):
                    continue
            out.add((fn, what))
        if line.rstrip().endswith("}") and re.match(r"\w+\(\)", line):
            fn = ""
    return out


def shipped(root: Path) -> list[Path]:
    """The code that could type into a pane: every script and source file but the suites, their
    stand-ins, and the guard, which judges commands and gives none."""
    found = []
    for top in ("fleet", "hooks", "statusline", "scripts", "src", "src-tauri/src", "src-tauri/fleet/src"):
        for f in sorted((root / top).rglob("*")):
            rel = f.relative_to(root).as_posix()
            if f.is_file() and (f.suffix in (".sh", ".py", ".rs", ".js", ".mjs", ".ps1") or rel == "fleet/fleet") \
                    and not re.search(r"(^|/)(test_|tests/|target/|vendor/)|\.test\.", rel) and not rel.startswith("fleet/guard/"):  # fmt: skip
                found.append(f)
    return found


class OnePlace(unittest.TestCase):
    """Nothing pastes or types past the shared cleaning, and a new place that does fails here."""

    def test_every_paste_goes_through_pane_paste(self):
        files = shipped(ROOT)
        self.assertGreater(len(files), 60, "the scan reads the shipped scripts")
        found = {(f.relative_to(ROOT).as_posix(), *t) for f in files for t in typing(f)}
        self.assertEqual(found - ALLOWED.keys(), set(), "clean it with pane_paste (fleet/lib.sh), or say in ALLOWED why it is safe")
        self.assertEqual(ALLOWED.keys() - found, set(), "ALLOWED names a place that is gone")

    def test_a_file_that_is_handed_on_was_written_whole(self):
        """Each write to a file a delivery or a launch then reads says what happens when it fails."""
        seen = 0
        for f in sorted(HERE.glob("*.sh")):
            if f.name.startswith("test_"):
                continue
            src = f.read_text(encoding="utf-8")
            names = set(re.findall(r'(?:inbox_deliver|deliver|launch|"\$LAUNCH")[ ]"\$\w+" "\$(\w+)"', src))
            for line in src.splitlines():
                for name in names:
                    if re.search(rf'>"\${name}"', line):
                        seen += 1
                        with self.subTest(file=f.name, line=line.strip()[:90]):
                            self.assertRegex(line, rf'>"\${name}" (&&|\|\|) ')
        self.assertGreater(seen, 10)

    def test_the_scan_sees_a_raw_one(self):
        f = TMP / "new.sh"
        for line in (
            't load-buffer -b x "$file"', "tmux loadb -", 'tmux set-buffer -- "$text"', "t paste-buffer -p -t %1", "t pasteb",
            't send-keys -t "$p" -l "$text"', 't send-keys -t "$p" "$text" Enter', 'tmux send-keys -lt "$p" hello', 't send-keys -H 1b',
            'keys -l "$1"', 't send-keys -t "$p" Enter; t send-keys -t "$p" "$x"',
        ):  # fmt: skip
            with self.subTest(line):
                f.write_text(f"fn() {{\n  {line}\n}}\n", encoding="utf-8")
                self.assertEqual({x[0] for x in typing(f)}, {"fn"})
        for line in ('t send-keys -t "$p" Enter', 't send-keys -t "$1" -N "${#b}" BSpace', 't send-keys -t "$1" -X cancel 2>/dev/null ;;', "# t paste-buffer"):
            with self.subTest(line):
                f.write_text(f"fn() {{\n  {line}\n}}\n", encoding="utf-8")
                self.assertEqual(typing(f), set())

    def test_the_launcher_types_only_its_own_commands(self):
        src = (ROOT / "hooks" / "klepsydra-launch.sh").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r"^\s*run_command (.*)$", src, re.M)), {"/exit", "/klepsydra-wrapup"})


# (file, what, instead, the test that must then fail)
MUTANTS = [
    ("plain_text.py", 'ch not in "\\t\\n"', 'ch not in "\\t\\n\\x1b"', "Cleaned.test_every_control_character_is_written_out"),
    ("plain_text.py", 'cat == "Cc" or ', "", "Cleaned.test_every_control_character_is_written_out"),
    ("plain_text.py", '"surrogateescape"', '"ignore"', "Cleaned.test_every_byte_that_is_no_utf8_is_written_out"),
    ("plain_text.py", '.replace("\\r\\n", "\\n")', "", "Cleaned.test_a_tab_and_a_line_break_stay_and_a_carriage_return_is_a_line_break"),
    ("plain_text.py", '.replace("\\r", "\\n")', "", "Cleaned.test_a_tab_and_a_line_break_stay_and_a_carriage_return_is_a_line_break"),
    ("plain_text.py", "(invisible(ch) and", "(False and", "Cleaned.test_what_nobody_can_see_is_written_out"),
    ("plain_text.py", "if ch in SELECTORS:", "if False:", "Cleaned.test_real_text_is_unchanged"),
    ("plain_text.py", "return seen and not last.isspace()", "return True", "Cleaned.test_what_nobody_can_see_is_written_out"),
    ("plain_text.py", "if ch in JOINERS:", "if False:", "Cleaned.test_real_text_is_unchanged"),
    ("plain_text.py", 'return base > "\\x7f"', "return seen", "Cleaned.test_what_nobody_can_see_is_written_out"),
    ("plain_text.py", "if ch in MARKS:", "if False:", "Cleaned.test_real_text_is_unchanged"),
    ("plain_text.py", "return rtl and (seen or first)", "return seen or first", "Cleaned.test_what_nobody_can_see_is_written_out"),
    ("plain_text.py", "return rtl and (seen or first)", "return rtl", "Cleaned.test_what_nobody_can_see_is_written_out"),
    ("plain_text.py", "(seen or first)", "seen", "Cleaned.test_real_text_is_unchanged"),
    ("plain_text.py", "rtl, not out)", 'rtl, kept == "")', "Cleaned.test_what_nobody_can_see_is_written_out"),
    ("headless.sh", '>"$dir/continue.md" || {', '>"$dir/continue.md"; false && {', "Handed.test_a_headless_job_whose_second_text_was_cut_is_not_started"),
    ("plain_text.py", "for c in text if c not in MARKS", "for c in text", "Cleaned.test_what_nobody_can_see_is_written_out"),
    ("plain_text.py", 'out.append(written(ch))\n            kept = ""', "out.append(written(ch))", "Cleaned.test_what_nobody_can_see_is_written_out"),
    ("plain_text.py", "FLAG.match(text, i)", "None", "Cleaned.test_real_text_is_unchanged"),
    ("plain_text.py", 'if ch == "\\u00ad" or (ch == "\\ufeff" and i == 0):', "if False:", "Cleaned.test_a_soft_hyphen_and_a_leading_byte_order_mark_go"),
    ("lib.sh", "- < <(printf '%s' \"$PLAIN\") || return 1", '- <<<"$PLAIN" || return 1', "Pane.test_send_real_text_arrives_byte_for_byte"),
    ("lib.sh", "[[ $raw != *[!$'\\t\\n'\\ -~]* ]]", "true", "Pane.test_send_a_paste_end_in_the_text_ends_no_paste"),
    ("lib.sh", "elif [[ $raw !=", "elif false && [[ $raw !=", "Pane.test_when_the_cleaner_fails_nothing_is_pasted_and_plain_words_still_go"),
    ("lib.sh", "{ printf '\\0'; cat; }", ":", "Pane.test_an_inbox_file_and_a_brief"),
    ("lib.sh", 'plain_text "pane=$1" || return 1', 'plain_text "pane=$1" || :', "Pane.test_when_the_cleaner_fails_nothing_is_pasted_and_plain_words_still_go"),
    ("lib.sh", '  plain_said "pane=$1"\n', "", "Pane.test_send_words_given_as_arguments_are_cleaned_too"),
    ("lib.sh", "&& text=${PLAIN//[$'\\t\\n']/ }", "&& text=$PLAIN", "Pane.test_typed_text_is_one_plain_line"),
    ("lib.sh", 'text=$PLAIN # as it was pasted', 'text=$(<"$file")', "Pane.test_an_inbox_file_and_a_brief"),
    ("lib.sh", 'squash "$PLAIN"', 'squash "$(<"$2")"', "Pane.test_a_brief_that_quotes_a_login_line_is_no_expired_login"),
    ("send.sh", 'text=$(printf \'%s\' "$PLAIN")', "text=$(cat)", "Pane.test_the_log_says_how_many_and_never_what"),
    ("send.sh", '  plain_said "pane=$p" #', "  #", "Pane.test_the_log_says_how_many_and_never_what"),
    ("send.sh", 'exit 1; }\n    text=', 'exit 1; }\n    plain_said "pane=$target"; text=', "Pane.test_a_held_message_is_said_to_be_cleaned_once_it_arrives_not_at_each_try"),
    ("delegate.sh", "  text=$PLAIN\n", '  text="$*"\n', "Lane.test_a_follow_up_is_cleaned_and_its_answer_still_found"),
    ('plain_text.py', 'last in KEYCAPS and ', '', 'Cleaned.test_what_nobody_can_see_is_written_out'),
    ('plain_text.py', ' and ch in "\\ufe0e\\ufe0f"', '', 'Cleaned.test_what_nobody_can_see_is_written_out'),
    ('plain_text.py', '\\U000e0061-\\U000e007a]{1,3}', '\\U000e0061-\\U000e007a]{1,4}', 'Cleaned.test_what_nobody_can_see_is_written_out'),
    ('plain_text.py', '[\\U000e0061-\\U000e007a]{2}', '[\\U000e0030-\\U000e007a]{2}', 'Cleaned.test_what_nobody_can_see_is_written_out'),
    ('handoff.py', 'plain_text.clean("\\n".join(out).encode("utf-8", "surrogatepass"))[0]', '"\\n".join(out)', 'Handed.test_the_handoff_state_a_new_orchestrator_is_given'),
    ('lib.sh', 'flog_change "unclean-$1" "$1" ERROR', 'flog ERROR', 'Pane.test_a_failed_cleaning_is_logged_once_with_its_pane_and_its_end_too'),
    ('lib.sh', '    flog_change_end "unclean-$1"\n', '', 'Pane.test_a_failed_cleaning_is_logged_once_with_its_pane_and_its_end_too'),
    ('lib.sh', 'event=fleet.message.clean_failed "$1"', 'event=fleet.message.clean_failed', 'Pane.test_a_failed_cleaning_is_logged_once_with_its_pane_and_its_end_too'),
    ('send.sh', '"$text" >"$f" || {', '"$text" >"$f"; false && {', 'Pane.test_a_message_that_cannot_be_written_whole_is_not_sent'),
    ('launch.sh', 'plain_text "name=$name" <"$txt" || refuse', 'PLAIN=$(<"$txt") PLAIN_CHANGED=5; false && refuse', 'Handed.test_each_is_cleaned_and_the_file_stays_as_it_was'),
    ('launch.sh', '<"$txt" || refuse "the brief could', '<"$txt" || : "the brief could', 'Handed.test_nothing_starts_when_the_cleaning_fails_and_the_caller_hears_it'),
    ('launch.sh', '"$PLAIN" >"$txt") || {', '"$PLAIN" >"$txt"); false && {', 'Handed.test_nothing_starts_on_a_text_that_was_cut'),
    ('launch.sh', '[[ $PLAIN != -* ]] ||', '[[ $(head -c1 -- "$txt") != - ]] ||', 'Handed.test_a_brief_is_checked_as_it_goes_in'),
    ('launch.sh', 'fits "$(LC_ALL=C;', ': "$(LC_ALL=C;', 'Handed.test_a_brief_is_checked_as_it_goes_in'),
    ('launch.sh', '[[ $PLAIN == *[![:space:]]* ]] ||', '[[ -s $txt ]] ||', 'Handed.test_a_brief_is_checked_as_it_goes_in'),
    ('headless.sh', 'fi || { err "the brief could not be cleaned', 'fi; false && { err "the brief could not be cleaned', 'Handed.test_nothing_starts_when_the_cleaning_fails_and_the_caller_hears_it'),
    ('headless.sh', '>"$dir/brief.md" || {', '>"$dir/brief.md"; false && {', 'Handed.test_nothing_starts_on_a_text_that_was_cut'),
    ('headless.sh', 'text=$(printf \'%s\' "$PLAIN")', 'text=$(<"$brief")', 'Handed.test_each_is_cleaned_and_the_file_stays_as_it_was'),
    ('delegate.sh', 'TASK_TEXT=$PLAIN\n', 'TASK_TEXT=$(<"$TASK")\n', 'Handed.test_each_is_cleaned_and_the_file_stays_as_it_was'),
    ('delegate.sh', '<"$TASK" || die', '<"$TASK" || :', 'Handed.test_nothing_starts_when_the_cleaning_fails_and_the_caller_hears_it'),
    ('delegate.sh', '>"$snap/TASK.md" || return 1', '>"$snap/TASK.md"', 'Handed.test_nothing_starts_on_a_text_that_was_cut'),
]  # fmt: skip


class MutantTexts(unittest.TestCase):
    def test_each_is_in_its_file_once(self):
        """Said before a push too: only CI runs --mutate (#1303)."""
        for file, old, _, _ in MUTANTS:
            with self.subTest(file=file, old=old):
                self.assertEqual((HERE / file).read_text(encoding="utf-8").count(old), 1)


def mutate() -> int:
    """Each mutant in a copy of the repo's scripts, whose own copy of this suite must then fail."""
    bad = 0
    for file, old, new, test in MUTANTS:
        with tempfile.TemporaryDirectory(dir=TMP) as d:
            for top in ("fleet", "hooks"):
                shutil.copytree(ROOT / top, Path(d) / top, symlinks=True)
            f = Path(d) / "fleet" / file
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
