"""A stand-in for Claude Code in a tmux pane, for the fleet script tests.

It draws the screen shapes the fleet scripts read, as Claude Code 2.1 draws
them (captured 2026-10-28): the transcript, the spinner, the input box between
two rules with its dim placeholder, the status lines, the limit banners and
the Remote Control menu. It takes keys as a terminal would and appends what
happened to a log, one event per line (SUBMIT <text>, INTERRUPTED, RC ...).

A test steers it through a JSON state file, re-read on every tick. Once a state
with a new "mark" is on tmux's screen, that mark is written to STATE.drawn, so a
test can wait for it.
  above      transcript lines above the input box
  below      status lines below it
  busy       a turn is running (the spinner shows)
  input      text to put in the input box now (then removed from the file)
  clear      empty the input box now (then removed from the file)
  on_submit  what a submitted line starts: "busy" (default), "limit",
             "login" (an expired login's error record and banner),
             "reply" (an assistant record and a reply line, then idle), "none",
             "taken" (its prompt record, then no turn) or
             "queue" (Claude Code queued it: its line shows above the box,
             and queue_box, when set, is what the box holds after)
  echo_lines a submitted text's later lines show under its first, indented
             two spaces, as Claude Code echoes a prompt (default: the first only)
  reply_lines  the lines a "reply" draws (default: "⏺ ok")
  rc         "off" (default) or "on": Remote Control already connected
  rc_delay   seconds before /remote-control's answer shows
  rc_pick    "disconnect": the Remote Control menu's ❯ is on Disconnect, not Continue
  version    "2.1.352": the Remote Control menu as 2.1.352 draws it
             (hooks/fixtures/pane-rc-menu-2.1.352.txt), and the limit menu's and
             exit dialog's key hints in lower case, as 2.1.341's changelog says
             (their 2.1.352 text is not captured)
  limit_delay  seconds a "limit" submit spins before its synthetic error record and banner
  limit_when  a file: a "limit" submit spins until it exists (30 s at most), whatever
             limit_delay says, so a test sets the order by an event, not by a time
  login_delay  seconds a "login" submit spins before its error record and banner
  busy_delay seconds before a submitted turn's spinner shows
  thinking   a "busy" turn writes no assistant record (still thinking: no answer yet)
  submit_delay seconds submit() takes before clearing the box and redrawing
  menu       "limit" shows Claude Code's limit menu
  paste_prefix  text typed into the box just before the next paste (AJ
             typing as a paste goes in), then removed from the file
  enter_ignore  Enters lost right after a paste (the next ones submit)
  stall      seconds after start in which Enter does nothing (10-29: a new
             session showed the pasted brief but took no Enter for 9 min)
  exit_on_exit  /exit ends the process, so its pane closes as Claude Code's does
  die_on_submit  any submitted line ends the process (a pane killed mid-send)
  exit_delay seconds /exit takes before the process ends (with exit_on_exit)
  meta_first a meta prompt record (isMeta, as Claude Code writes for a local
             command's caveat) is in the transcript before anything else
  slash_menu  a "/" word typed with no space after it opens Claude Code's
             command menu just above the box, over the transcript's last rows,
             and a space shuts it (2.1.316, checked live 11-20), wrapped as in
             an 84-column pane ("wide": as at 160 columns)
  slash_menu_space  the menu stays open after a space too (a Claude Code that
             changed how it draws it)
  The next four take effect once text starting with "/" is in the box (output
  arriving as /exit goes in), whether or not the menu shows:
  slash_adds  a transcript line just above the box (a phone prompt)
  slash_after  a line just above the box, under the menu when it shows
  slash_hidden  lines added to the transcript, under the menu when it shows
             (a prompt and its spinner)
  slash_fill  lines that take the place of the transcript's last (blank) rows,
             nothing scrolling: a turn arriving in the gap a bottom-pinned box
             leaves under a short transcript
  exit_dialog  /exit opens Claude Code's "Background work is running" dialog
             (2.1.316, captured 2026-11-18): Enter exits, Esc cancels it
  log_typed  log each run of typed keys (TYPED <text>), so a test can tell
             text was typed even when it was erased before any Enter
  log_raw    log every byte the pane is given, in hex (RAW <hex>), before it is read as keys
  echo_delay  seconds the input box takes to show text typed into it (a pane
             slow to redraw); the keys themselves take effect at once. Only
             typed keys are delayed: text set from state shows at once
  linger     ignore SIGHUP and SIGTERM and stay running once the pane closes
             (a hung Claude Code whose pane was killed)
  deaf       no key reaches the pane (logged DEAF <keys>): one that will not
             take /exit, whatever the cause (#715)
  on_exit    a command /exit runs first, as Claude Code's SessionEnd hook
             (prompt_input_exit) runs the fleet hook on a real /exit

Claude Code's own arguments follow STATE and LOG. With --session-id it keeps
a transcript as Claude Code does (CONFIG/projects/fake/SID.jsonl, CONFIG being
CLAUDE_CONFIG_DIR, else FLEET_DEFAULT_CONFIG): a prompt record per submitted
line, an assistant record when a turn starts, and a bridge_status record when
Remote Control comes up. --remote-control NAME turns it on at start (after
rc_delay; logged "RC ARG NAME"), and a last argument that is no option's value
is submitted at start as the first prompt, as `claude "query"` does (after
stall, when set).

Run: python3 -I fake_pane.py STATE LOG [claude args...]
"""

import json
import os
import re
import select
import signal
import subprocess
import sys
import termios
import time
import tty

RULE = "─" * 60
PROMPT = "\x1b[39m❯ "
PLACEHOLDER = '\x1b[2mTry\x1b[0m \x1b[2m"edit\x1b[0m \x1b[2m<filepath>\x1b[0m \x1b[2mto..."\x1b[0m'
SPINNER = "✢ Churning… (12s · ↓ 1.2k tokens · esc to interrupt)"
RC_ACTIVE = [
    "  /remote-control is active · Continue here, on your phone, or at",
    "  https://claude.ai/code/session_01FakeFakeFakeFakeFake",
]
RC_MENU = [
    "  Remote Control",
    "  This session is available in the Claude mobile app and at https://claude.ai/code/session_01FakeFakeFakeFakeFake.",
    "    Disconnect this session",
    "    Show QR code   Scan with your phone to open this session",
    "  ❯ Continue",
    "  Enter to select · Esc to continue",
]
RC_MENU_352 = [
    "▔" * 60,
    "  Remote Control",
    "",
    "  This session is available in the Claude mobile app and at",
    "  https://claude.ai/code/session_01FakeFakeFakeFakeFake.",
    "",
    "    Disconnect this session",
    "    Show QR code   Scan with your phone to open this session",
    "  ❯ Continue",
    "",
    "  ↑/↓ to navigate · enter to select · esc to close",
]
# The menu typing /exit opens, as Claude Code 2.1.316 draws it: in an
# 84-column pane two descriptions wrap onto lines indented to their column; at 160 none do.
SLASH_MENU = [
    "  ❯ /exit                            Exit the CLI",
    "    /context                         Visualize current context usage as a colored",
    "                                     grid",
    "    /usage-credits                   Configure usage credits or request them from",
    "                                     your admin when you hit a limit",
]
SLASH_MENU_WIDE = [
    "  ❯ /exit                                                Exit the CLI",
    "    /context                                             Visualize current context usage as a colored grid",
    "    /usage-credits                                       Configure usage credits or request them from your admin when you hit a limit",
]
EXIT_DIALOG = [
    "▔" * 60,
    "   Background work is running",
    "   The following will stop when you exit:",
    "   shell · sleep 300",
    "   ❯ 1. Exit and stop tasks",
    "     2. Move to background and exit",
    "     3. Stay",
    "   Enter to confirm · Esc to cancel",
]
LIMIT_MENU = [
    "  You've hit your session limit · resets 1:10pm (America/New_York)",
    "  ❯ 1. Stop and wait for limit to reset",
    "    2. Upgrade your plan",
    "  Enter to confirm · Esc to cancel",
]


def lower_hints(menu):
    """MENU with its key-hint footer (its last line) in lower case, as from 2.1.341."""
    return menu[:-1] + [menu[-1].lower()]


LIMIT_BANNER = "  ⎿  You've hit your session limit · resets 1:10pm (America/New_York)"
LOGIN_TEXT = "Login expired · Run /login to sign in again, or re-authenticate your Anthropic profile"
LOGIN_BANNER = "  ⎿  " + LOGIN_TEXT


def writing(f):
    """Which writing of a file this is: an inode alone is given out again once its file is gone."""
    st = os.stat(f)
    return st.st_ino, st.st_mtime_ns


class Pane:
    def __init__(self, state_path, log_path):
        self.state_path = state_path
        self.log_path = log_path
        self.state = {}
        self.input = ""
        self.pastes = 0
        self.pasted = (0, 0)  # where the last paste sits in the input, and its length
        self.menu = None
        self.rc_at = None  # when /remote-control's answer shows
        self.rc_was_on = False
        self.busy_at = None
        self.limit_at = (
            None  # when a limit submit's error record is written (limit_delay)
        )
        self.banner_at = None  # and when its banner follows
        self.login_at = None  # when a login submit's record is written (login_delay)
        self.last_submit = ""
        self.buf = b""
        self.shown = None
        self.started = time.time()
        self.lost_enters = 0
        self.transcript = None
        self.rc_name = None
        self.first_prompt = None
        self.typed = [(0.0, "")]  # (when, the box's text from then on), for echo_delay
        self.file = None  # which writing of the state file was last read or made here
        self.mark = None  # the last mark asked about
        self.asked = []  # the marks drawn, whose cursor report is still to come

    def args(self, argv):
        """Claude Code's arguments: the session id, Remote Control's name, the prompt."""
        sid, valued, i = (
            None,
            ("--session-id", "--settings", "--remote-control", "--resume", "--model"),
            0,
        )
        while i < len(argv):
            a = argv[i]
            if a in valued and i + 1 < len(argv):
                if a == "--session-id":
                    sid = argv[i + 1]
                elif a == "--remote-control":
                    self.rc_name = argv[i + 1]
                i += 2
                continue
            if i == len(argv) - 1 and not a.startswith("-"):
                self.first_prompt = a
            i += 1
        config = os.environ.get("CLAUDE_CONFIG_DIR") or os.environ.get(
            "FLEET_DEFAULT_CONFIG"
        )
        if sid and config:
            os.makedirs(os.path.join(config, "projects", "fake"), exist_ok=True)
            self.transcript = os.path.join(config, "projects", "fake", sid + ".jsonl")
        if self.state.get("meta_first"):
            self.record(
                {
                    "type": "user",
                    "isMeta": True,
                    "message": {"role": "user", "content": "caveat"},
                }
            )
        if self.rc_name is not None:
            self.log("RC ARG " + self.rc_name)
            self.rc_was_on = False
            self.rc_at = time.time() + float(self.state.get("rc_delay", 0))

    def record(self, rec):
        if self.transcript:
            with open(self.transcript, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, separators=(",", ":")) + "\n")

    def log(self, line):
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def load(self):
        try:
            with open(self.state_path, encoding="utf-8") as f:
                state = json.load(f)
                self.file = writing(f.fileno())
        except (OSError, ValueError):
            return
        changed = False
        if "input" in state:
            self.input = state.pop("input")
            changed = True
        if state.pop("clear", False):
            self.input = ""
            changed = True
        self.state = state
        if changed:
            self.save()
        if state.get("menu") == "limit":
            self.menu = "limit"

    def save(self):
        try:  # a state the test put there since the last read is not written over
            if writing(self.state_path) != self.file:
                return
        except OSError:
            pass
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump(self.state, f)
            f.flush()
            self.file = writing(f.fileno())

    def submit(self):
        delay = float(self.state.get("submit_delay", 0))
        if delay:
            time.sleep(delay)
        text = self.input
        self.input = ""
        if text.strip() == "/remote-control":
            self.rc_was_on = self.state.get("rc") == "on"
            self.rc_at = time.time() + float(self.state.get("rc_delay", 0))
            self.log("RC REQUESTED")
            return
        self.log("SUBMIT " + text.replace("\n", "\\n"))
        if self.state.get("die_on_submit"):
            raise SystemExit(0)
        if text.strip() == "/exit" and self.state.get("exit_dialog"):
            self.menu = "exit"
            return
        if text.strip() == "/exit" and self.state.get("on_exit"):
            subprocess.run(self.state["on_exit"], shell=True, check=False)
        if text.strip() == "/exit" and self.state.get("exit_on_exit"):
            time.sleep(float(self.state.get("exit_delay", 0)))
            raise SystemExit(0)
        self.last_submit = text
        self.state.setdefault("above", []).append(
            "❯ " + text.splitlines()[0] if text else "❯"
        )
        if self.state.get("echo_lines"):
            self.state["above"].extend("  " + line for line in text.splitlines()[1:])
        then = self.state.get("on_submit", "busy")
        if then != "none":
            self.record({"type": "user", "message": {"role": "user", "content": text}})
        if then == "busy":
            self.busy_at = time.time() + float(self.state.get("busy_delay", 0))
        elif then == "queue":
            self.state["above"].append("  Press up to edit queued messages")
            self.input = self.state.get("queue_box", "")
        elif then == "limit":
            # As Claude Code does: the prompt record, a spinner while the API refuses, then a
            # synthetic assistant record (isApiErrorMessage) and the banner.
            held = self.state.get("limit_when")
            delay = 30 if held else float(self.state.get("limit_delay", 0))
            if delay:
                self.limit_at = time.time() + delay
                self.state["busy"] = True
            else:
                self.limited()
        elif then == "reply":
            self.record(
                {
                    "type": "assistant",
                    "message": {
                        "role": "assistant",
                        "content": [{"type": "text", "text": "ok"}],
                    },
                }
            )
            self.state.setdefault("above", []).extend(
                self.state.get("reply_lines", ["⏺ ok"])
            )
        elif then == "login":
            # As a limit: a spinner first (login_delay), then the record and banner.
            delay = float(self.state.get("login_delay", 0))
            if delay:
                self.login_at = time.time() + delay
                self.state["busy"] = True
            else:
                self.expired()
        self.save()

    def expired(self):
        self.record(
            {
                "type": "assistant",
                "isApiErrorMessage": True,
                "error": "invalid_request",
                "message": {
                    "role": "assistant",
                    "model": "<synthetic>",
                    "content": [{"type": "text", "text": LOGIN_TEXT}],
                },
            }
        )
        self.state.setdefault("above", []).append(LOGIN_BANNER)

    def key(self, data):
        if self.state.get("deaf"):
            data = re.sub(rb"\x1b\[\d+;\d+R", self.on_screen, self.buf + data)
            part = re.search(rb"\x1b(\[[\d;]*)?$", data) if self.asked else None
            at = part.start() if part else len(data)  # a report still coming in
            data, self.buf = data[:at], data[at:]
            if data:
                self.log("DEAF " + data.decode("utf-8", "replace"))
            return
        self.buf += data
        while self.buf:
            b = self.buf
            if b == b"\x1b" and self.asked:
                return  # it may be a report's first byte, and one is coming
            if b.startswith(b"\x1b[200~"):
                end = b.find(b"\x1b[201~")
                if end < 0:
                    return
                text = b[6:end].decode("utf-8", "replace").replace("\r", "\n")
                self.buf = b[end + 6 :]
                self.pastes += 1
                prefix = self.state.pop("paste_prefix", "")
                if prefix:
                    self.save()
                self.input += prefix
                self.pasted = (len(self.input), len(text))
                self.input += text
                self.log("PASTE " + str(len(text)))
                continue
            if b.startswith(b"\x1b["):  # an arrow or other CSI key
                i = 2
                while i < len(b) and not (0x40 <= b[i] <= 0x7E):
                    i += 1
                if i >= len(b):
                    return
                if b[i : i + 1] == b"R":
                    self.on_screen()
                self.buf = b[i + 1 :]
                continue
            self.buf = b[1:]
            c = b[:1]
            if c == b"\x1b":
                if self.state.get("busy") or self.busy_at is not None:
                    self.busy_at = None
                    self.state["busy"] = False
                    # Claude Code 2.1: an interrupt before any reply puts the prompt back.
                    self.input = self.last_submit
                    self.save()
                    self.log("INTERRUPTED")
                elif self.menu:
                    self.log("MENU ESC " + self.menu)
                    self.menu = None
                else:
                    self.log("ESC")
            elif c in (b"\r", b"\n"):
                if time.time() - self.started < float(self.state.get("stall", 0)):
                    self.log("KEY ENTER (stalled)")
                elif (
                    self.pastes
                    and self.lost_enters < int(self.state.get("enter_ignore", 0))
                    and self.menu is None
                    and self.rc_at is None
                ):
                    self.lost_enters += 1
                    self.log("KEY ENTER (lost after a paste)")
                elif self.menu == "exit":
                    self.log("EXIT AND STOP TASKS")
                    raise SystemExit(0)
                elif self.menu == "rc":
                    self.log("RC CONTINUE")
                    self.menu = None
                elif self.menu == "limit":
                    self.log("LIMIT MENU STOP")
                    self.menu = None
                    self.state.pop("menu", None)
                    self.state.setdefault("above", []).append(LIMIT_MENU[0])
                    self.save()
                elif self.rc_at is not None:
                    self.log("KEY ENTER (while /remote-control answers)")
                else:
                    self.submit()
            elif c == b"\x03":  # C-c: clears a box with text in it
                if self.input:
                    self.input = ""
                else:
                    self.log("CTRL-C ON AN EMPTY BOX")
            elif c == b"\x15":  # C-u
                self.input = ""
            elif c in (b"\x7f", b"\x08"):  # Backspace
                self.input = self.input[:-1]
            elif c >= b" ":
                rest = c
                while self.buf and self.buf[:1] >= b" " and self.buf[:1] != b"\x7f":
                    rest += self.buf[:1]
                    self.buf = self.buf[1:]
                rest = rest.decode("utf-8", "replace")
                self.input += rest
                if self.state.get("log_typed"):
                    self.log("TYPED " + rest)

    def limited(self, banner=True):
        self.record(
            {
                "type": "assistant",
                "isApiErrorMessage": True,
                "error": "rate_limit",
                "message": {
                    "role": "assistant",
                    "model": "<synthetic>",
                    "content": [{"type": "text", "text": LIMIT_BANNER.split("⎿  ")[1]}],
                },
            }
        )
        if banner:
            self.state.setdefault("above", []).append(LIMIT_BANNER)

    def tick(self):
        held = self.state.get("limit_when")
        if self.limit_at is not None and (
            time.time() >= self.limit_at or (held and os.path.exists(held))
        ):
            self.limit_at = None
            self.state["busy"] = False
            self.limited(banner=False)
            self.banner_at = time.time() + 0.5  # the banner trails the record
            self.save()
        if self.login_at is not None and time.time() >= self.login_at:
            self.login_at = None
            self.state["busy"] = False
            self.expired()
            self.save()
        if self.banner_at is not None and time.time() >= self.banner_at:
            self.banner_at = None
            self.state.setdefault("above", []).append(LIMIT_BANNER)
            self.save()
        if self.busy_at is not None and time.time() >= self.busy_at:
            self.busy_at = None
            self.state["busy"] = True
            self.save()
            if not self.state.get("thinking"):
                self.record(
                    {
                        "type": "assistant",
                        "message": {"role": "assistant", "content": []},
                    }
                )
        if self.rc_at is not None and time.time() >= self.rc_at:
            self.rc_at = None
            if self.rc_was_on:
                self.menu = "rc"
            else:
                self.state["rc"] = "on"
                self.state.setdefault("above", []).extend(RC_ACTIVE)
                self.save()
                self.log("RC ON")
                self.record(
                    {
                        "type": "system",
                        "subtype": "bridge_status",
                        "url": RC_ACTIVE[1].strip(),
                    }
                )
        if self.first_prompt is not None and time.time() - self.started >= float(
            self.state.get("stall", 0)
        ):
            self.input, self.first_prompt = self.first_prompt, None
            self.submit()

    def lines(self):
        text = self.input
        delay = float(self.state.get("echo_delay", 0))
        if delay:
            text = [t for at, t in self.typed if at <= time.time() - delay][-1]
        above = list(self.state.get("above", []))
        if self.state.get("busy"):
            above.append(SPINNER)
        new = self.state.get("version") == "2.1.352"
        if self.menu == "limit":
            return above + [RULE] + (lower_hints(LIMIT_MENU) if new else LIMIT_MENU)
        if self.menu == "rc":
            menu = RC_MENU_352 if new else [RULE] + RC_MENU
            if self.state.get("rc_pick") == "disconnect":
                menu = [
                    "  ❯ Disconnect this session"
                    if m == "    Disconnect this session"
                    else "    Continue"
                    if m == "  ❯ Continue"
                    else m
                    for m in menu
                ]
            return above + menu
        if self.menu == "exit":
            return above + (lower_hints(EXIT_DIALOG) if new else EXIT_DIALOG)
        at, n = self.pasted
        pasted = text[at : at + n] if self.pastes else ""
        if pasted and ("\n" in pasted or len(pasted) > 800):
            # Claude Code collapses a long paste in place, typed text around it
            # kept; " +N lines" only when it has newlines.
            lines = pasted.count(chr(10))
            more = f" +{lines} line{'s' * (lines > 1)}" if lines else ""
            rest = text[:at] + f"[Pasted text #{self.pastes}{more}]" + text[at + n :]
            box = [PROMPT + rest.replace(chr(10), " ")]
        elif text:
            first, *more = text.split("\n")
            box = [PROMPT + first] + ["  " + m for m in more]
        else:
            box = [PROMPT + PLACEHOLDER]
        if text.startswith("/"):
            # Lines that arrive as /exit goes in grow the transcript, so the screen
            # scrolls up (under the menu, when it shows).
            above += self.state.get("slash_hidden", [])
            fill = self.state.get("slash_fill", [])
            if fill:
                above = above[: max(0, len(above) - len(fill))] + fill
            menu = []
            shut = any(c.isspace() for c in text)
            if self.state.get("slash_menu") and (
                not shut or self.state.get("slash_menu_space")
            ):
                wide = self.state["slash_menu"] == "wide"
                menu = SLASH_MENU_WIDE if wide else SLASH_MENU
            if self.state.get("slash_after"):
                menu = menu + [self.state["slash_after"]]
            adds = [self.state["slash_adds"]] if self.state.get("slash_adds") else []
            if menu:
                # Drawn over the transcript's last rows, as many as it has (2.1.316).
                above = above[: max(0, len(above) - len(menu))] + menu
            above += adds
        below = self.state.get("below", ["  ⏵⏵ bypass permissions on · 1 shell"])
        return above + [RULE] + box + [RULE] + below

    def draw(self):
        lines = self.lines()
        if lines == self.shown:
            return
        self.shown = lines
        sys.stdout.write("\x1b[H\x1b[2J" + "\r\n".join(lines))
        sys.stdout.flush()

    def ask(self):
        """Ask tmux for a cursor report once a state with a new mark is drawn: tmux
        answers in order, so only once it has read all that was drawn before it."""
        mark = self.state.get("mark")
        if mark is not None and mark != self.mark:
            self.mark = mark
            self.asked.append(mark)
            sys.stdout.write("\x1b[6n")
            sys.stdout.flush()

    def on_screen(self, _=None):
        """A cursor report came, among the keys: the oldest state asked about is on the screen."""
        if self.asked:
            with open(self.state_path + ".drawn", "w", encoding="utf-8") as f:
                f.write(self.asked.pop(0) + "\n")
        return b""


def main():
    pane = Pane(sys.argv[1], sys.argv[2])
    pane.load()
    pane.args(sys.argv[3:])
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        pane.log("CONFIG " + os.environ["CLAUDE_CONFIG_DIR"])
    if pane.state.get("linger"):
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    tty.setraw(fd)
    # Claude Code asks for bracketed paste, so tmux's paste-buffer -p marks a paste.
    sys.stdout.write("\x1b[?2004h")
    try:
        while True:
            pane.load()
            pane.tick()
            pane.draw()
            pane.ask()
            ready, _, _ = select.select([fd], [], [], 0.05)
            if ready:
                try:
                    data = os.read(fd, 4096)
                except OSError:
                    data = b""
                if data and pane.state.get("log_raw"):
                    pane.log("RAW " + data.hex())
                if not data:
                    while pane.state.get("linger"):
                        time.sleep(1)
                    break
                pane.key(data)
                if pane.input != pane.typed[-1][1]:
                    pane.typed.append((time.time(), pane.input))
                pane.draw()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


if __name__ == "__main__":
    main()
