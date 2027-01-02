"""fleet_guard.py: what the fleet guard refuses (#709, #705). fleet-guard.sh runs
it on a hook payload when the payload names one of its triggers.

Reads one PreToolUse payload (JSON) on stdin and prints nothing to allow, or one
deny line of JSON. Refuses, in every session:
  launch     an interactive `claude` started from a tool call (workers start
             through fleet/launch.sh, which holds the worker cap); `claude -p`,
             `--version`, `mcp`, `plugin` and the other subcommands pass
  tray       the tray launcher's `klepsydra-launch.sh new`
  send       a tmux command that types into, or runs commands on, the fleet's
             tmux server (socket "klepsydra"): send-keys, paste-buffer, run-shell
             and kin, by name, alias or prefix; `tmux -L NAME` with a server of
             one's own passes
  protected  a write to the main checkout (it only follows main; its
             .claude/worktrees apart) or to an installed copy (the state
             folder's links, ~/.local/bin/fleet, ~/.claude/klepsydra-*), a
             destructive command on a folder holding them, a program that may
             write run in the main checkout, or a git or gh command that changes
             it (`git pull --ff-only origin main` passes)
  needs-you  a line added to needs-you.md that offers AJ a choice the fleet can
             settle (choice_ask)
  poll       a loop that waits on a pull request by running `gh pr view` or
             `gh pr checks` again and again (check_pr_polls)
  heavy      a whole test suite outside the heavy pool, or a timeout around
             fleet heavy that the pool's log says is too short (check_heavy)
  malformed  a payload it cannot read

It does not model bash: it splits the command at every place bash could start
a command and over-approximates. A quoted string, a heredoc body or a comment
counts as text only where bash certainly reads it as text (an argument of a
program that runs nothing, NO_EXEC); everywhere else its content is read as a
command too. A command it cannot split is read as code throughout.
fleet/guard/test_differential.py checks this against bash running generated
commands, through this check and through fleet-guard.sh. Paths resolve where
bash would (shellpath.py, #776); test_paths.py checks each write against the
file bash wrote. Every refusal names the cwd it assumed and the path it
resolved, and is logged as fleet.guard.refused in the fleet log.
Out of reach of a text check, and so out of scope: a word spliced together
at run time from output the command does not hold (a file's text, a command's
output, a $@; echo, printf and : output is folded in), a variable filled outside the
command, an encoding, a script file written first, and a link or copy made to
give a folder or a program another name. The guard holds the commands agents
write to do a job; a session working to disguise a refused command is a
different threat, met by running it as another user.
Run: python3 -I -S fleet_guard.py [--home DIR] < payload
"""

import collections
import copy
import fnmatch
import functools
import glob
import itertools
import json
import keyword
import os
import pwd
import re
import shlex
import sys
import time


def _sibling(name):
    """NAME.py from this file's own folder, never from elsewhere: a test's or a
    mutant's copy loads its own, and nothing on the path can stand in for it.
    The hook puts this folder on sys.path, so a plain import finds it (no
    importlib.util to load: 1.4 ms of each call); a loader by path (ci_watch,
    the tests) gets it by path. Its bytecode cache is used either way."""
    here = os.path.dirname(os.path.abspath(__file__))
    mod = sys.modules.get(name)
    if mod is not None and os.path.dirname(os.path.abspath(getattr(mod, "__file__", "") or "/")) == here:
        return mod
    if mod is None and any(os.path.abspath(x or ".") == here for x in sys.path):
        mod = __import__(name)
        if os.path.dirname(os.path.abspath(getattr(mod, "__file__", "") or "/")) == here:
            return mod
    import importlib.util

    spec = importlib.util.spec_from_file_location(name, os.path.join(here, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# This folder's copy, whatever a test loaded before (a mutant's folder holds its own).
sys.modules["shellpath"] = _sibling("shellpath")
import shellpath  # noqa: E402
from shellpath import (  # noqa: E402  the shared shell reader's names this check uses as its own
    ASSIGN, MAX_DIRS, SUBST, TEMP_DIR, UNKNOWN_DIR, Lexer, Seg, base, decode_ansi, effective_index, long_prefix, loop_vars, option_width, program_index,
    resolve_dir,
)  # fmt: skip

FLEET_SOCKET = "klepsydra"
END = " Do not rephrase the command to get past this check."
# What a refused agent does when the refusal is wrong (#941); {} is the refusal's id.
MISFIRE = " Wrong, or the way above fails? Run: fleet guard misfire {} 'WHY'. Then use a harness tool (Read, Edit, Write) or ask the orchestrator."

# tmux's command table (name, alias), as `tmux list-commands` prints it: a word
# resolves to the command of that name or alias, else to the one command it is
# a prefix of.
TMUX_COMMANDS = """attach-session attach;bind-key bind;break-pane breakp;capture-pane capturep;
choose-buffer;choose-client;choose-tree;clear-history clearhist;clear-prompt-history clearphist;
clock-mode;command-prompt;confirm-before confirm;copy-mode;customize-mode;delete-buffer deleteb;
detach-client detach;display-menu menu;display-message display;display-popup popup;
display-panes displayp;find-window findw;has-session has;if-shell if;join-pane joinp;
kill-pane killp;kill-server;kill-session;kill-window killw;last-pane lastp;last-window last;
link-window linkw;list-buffers lsb;list-clients lsc;list-commands lscm;list-keys lsk;
list-panes lsp;list-sessions ls;list-windows lsw;load-buffer loadb;lock-client lockc;
lock-server lock;lock-session locks;move-pane movep;move-window movew;new-session new;
new-window neww;next-layout nextl;next-window next;paste-buffer pasteb;pipe-pane pipep;
previous-layout prevl;previous-window prev;refresh-client refresh;rename-session rename;
rename-window renamew;resize-pane resizep;resize-window resizew;respawn-pane respawnp;
respawn-window respawnw;rotate-window rotatew;run-shell run;save-buffer saveb;
select-layout selectl;select-pane selectp;select-window selectw;send-keys send;send-prefix;
server-access;set-buffer setb;set-environment setenv;set-hook;set-option set;
set-window-option setw;show-buffer showb;show-environment showenv;show-hooks;
show-messages showmsgs;show-options show;show-prompt-history showphist;
show-window-options showw;source-file source;split-window splitw;start-server start;
suspend-client suspendc;swap-pane swapp;swap-window swapw;switch-client switchc;
unbind-key unbind;unlink-window unlinkw;wait-for wait"""
TMUX_TABLE = [tuple(e.split()) for e in TMUX_COMMANDS.replace("\n", "").split(";")]
TMUX_NAMES = {n: e[0] for e in TMUX_TABLE for n in e}  # a name or alias: the command
# Commands that type into a pane, run commands, or restart, kill or replace a
# pane's program (fleet send and fleet close are the fleet's own ways).
TMUX_REFUSED = {
    "send-keys", "paste-buffer", "run-shell", "if-shell", "source-file", "command-prompt",
    "confirm-before", "display-popup", "display-menu", "respawn-pane", "respawn-window",
    "set-hook", "bind-key", "pipe-pane", "kill-pane", "kill-window", "kill-session", "kill-server",
}  # fmt: skip
# All a session may run on the fleet's server (tmux -L klepsydra, -S, t, and a
# bare tmux, which in an agent's pane reaches it through $TMUX): reads, and a new
# window or session of its own (no -k), whose command is read as any other.
# Anything else there moves, types into or reconfigures what the agents run in.
TMUX_READ = {
    "list-buffers", "list-clients", "list-commands", "list-keys", "list-panes", "list-sessions", "list-windows",
    "display-message", "capture-pane", "has-session", "show-buffer", "show-environment", "show-hooks",
    "show-messages", "show-options", "show-prompt-history", "show-window-options", "new-window", "new-session",
}  # fmt: skip
# Commands that write a file, or run one, on any server.
TMUX_FILES = ("save-buffer", "pipe-pane", "source-file")
# Commands whose -k kills the pane or window already at the target.
TMUX_K_KILLS = {"new-window", "move-window", "link-window", "unlink-window", "respawn-pane", "respawn-window"}
# Names that mean tmux wherever they stand: the full names and the aliases no
# shell or everyday word shares (source, bind, send, menu, confirm do).
TMUX_SEND_WORDS = set(TMUX_REFUSED) | {"pasteb", "respawnp", "respawnw", "pipep"}

# Programs that run nothing they are given: their arguments are text.
NO_EXEC = {
    "grep", "egrep", "fgrep", "rg", "ag", "pgrep", "pkill", "ps", "pidof", "cat", "tac", "head",
    "tail", "less", "more", "wc", "jq", "yq", "ls", "tree", "stat", "file", "du", "df", "echo",
    "printf", "diff", "cmp", "comm", "sort", "uniq", "cut", "tr", "column", "nl", "fold", "fmt",
    "basename", "dirname", "realpath", "readlink", "test", "[", "[[", "true", "false", "which",
    "whereis", "type", "date", "sleep", "cd", "pushd", "popd", "pwd", "mkdir", "touch", "rm",
    "rmdir", "cp", "mv", "ln", "chmod", "chown", "kill", "tee", "curl", "wget", "md5sum",
    "sha256sum", "sha1sum", "base64", "xxd", "od", "hexdump", "strings", "tput", "read",
    "export", "declare", "local", "readonly", "unset", "set", "shopt", "wait", "exit", "return",
    "break", "continue", "shift", "journalctl", "id", "whoami", "hostname", "uname", "env_list",
}  # fmt: skip
NO_EXEC |= {"tasklist.exe", "where.exe", "umask"}
# Options that make a NO_EXEC program run a command.
EXEC_OPTS = {
    "rg": ("--pre",),
    "sort": ("--compress-program",),
    "less": ("--lesskey-src",),
}
# Builtins that evaluate an array subscript in a word (and run a $(...) there).
SUBSCRIPT_EVAL = {"test", "[", "[[", "printf", "read", "declare", "local", "export", "readonly", "unset", "let", "typeset", "wait", "shift", "return", "exit"}
# Of those, the ones that write no file either.
NO_WRITE = {
    "grep", "egrep", "fgrep", "rg", "ag", "pgrep", "ps", "pidof", "cat", "tac", "head", "tail",
    "wc", "jq", "ls", "stat", "file", "du", "df", "echo", "printf",
    "diff", "cmp", "comm", "cut", "tr", "column", "nl", "fold", "fmt",
    "basename", "dirname", "realpath", "readlink", "test", "[", "[[", "true", "false", "which",
    "whereis", "type", "date", "sleep", "cd", "pushd", "popd", "pwd", "md5sum", "sha256sum",
    "sha1sum", "base64", "od", "hexdump", "strings", "id", "whoami", "seq", "yes", "nproc", "free",
    "uptime", "uname", "hostname", "printenv", "expr", "bc", "numfmt", "systemctl", "journalctl",
    "pgrep", "lsof", "ss", "ip", "getent", "locale", "tty", "groups", "md5sum", "cksum", "b2sum",
}  # fmt: skip
NO_WRITE |= {"tasklist.exe", "where.exe", "umask"}
NO_WRITE |= {"paste", "join", "expand", "unexpand", "rev", "tsort", "factor", "pdfinfo"}  # (they print; none has an option that names a file to write)
# Git subcommands that only read, whatever words xargs adds to them.
GIT_LOOKS = {"ls-files", "rev-parse", "status", "describe", "ls-tree"}
# Programs with no option that writes a file or runs a program: whatever words xargs adds.
XARGS_READS = {
    "cat", "head", "tail", "wc", "ls", "stat", "du", "df", "basename", "dirname", "realpath", "readlink", "grep", "egrep", "fgrep", "echo",
    "md5sum", "sha1sum", "sha256sum", "b2sum", "cksum",
}  # fmt: skip
# PowerShell's cmdlets and aliases that read or print.
PS_READS = re.compile(r"get-(?:process|childitem|item|itemproperty|content|service|ciminstance|date|command|volume|disk|netadapter|computerinfo|winevent|member|psdrive|filehash)|"
                      r"(?:select|where|sort|measure|compare|group)-object|select-string|format-(?:table|list|wide)|test-path|convert(?:to|from)-(?:json|csv)|write-(?:output|host)|out-(?:string|host)|"
                      r"select|where|sort|measure|group|gps|ps|gp|gi|gci|ls|dir|cat|type|gc|gsv|gcim|echo|ft|fl|fw|\?", re.I)  # fmt: skip
# Programs that run shell commands they read (stdin, a file, their arguments):
# with one in a command, no argument anywhere in it is plain text.
RUNNERS = {
    "bash", "sh", "dash", "zsh", "ksh", "fish", "busybox", "eval", "source", ".", "xargs",
    "parallel", "ssh", "at", "batch", "crontab", "wsl", "wsl.exe", "su",
}  # fmt: skip
# find's primaries that take a value (-name sed names a file, runs no sed).
FIND_VALUED = {
    "-name", "-iname", "-path", "-ipath", "-wholename", "-iwholename", "-lname", "-ilname", "-regex", "-iregex",
    "-type", "-xtype", "-user", "-group", "-newer", "-anewer", "-cnewer", "-samefile", "-perm", "-size", "-fstype",
    "-links", "-inum", "-uid", "-gid", "-mtime", "-atime", "-ctime", "-mmin", "-amin", "-cmin", "-used",
    "-maxdepth", "-mindepth", "-printf", "-fprint", "-fprint0", "-fprintf", "-fls", "-context", "-regextype",
}  # fmt: skip
FIND_EXEC = ("-exec", "-execdir", "-ok", "-okdir")  # find's predicates that run a command
STDIN_NAMES = ("-", "/dev/stdin", "/dev/fd/0", "/proc/self/fd/0")  # a file operand that is stdin
# Interpreters of another language: their code is searched as text, not read
# as shell (python3 - <<EOF holds Python).
CODE = re.compile(r"^(python[0-9.]*|pypy[0-9.]*|node|nodejs|deno|bun|perl[0-9.]*|ruby[0-9.]*|irb|jruby|php[0-9.]*|lua[0-9.]*|tclsh[0-9.]*|wish[0-9.]*|expect|Rscript|awk|gawk|mawk|nawk)$")
# Programs that write or delete files, or change a checkout: checked wherever
# one stands in a command (xargs git checkout, flock rm -rf).
WRITERS = {
    "git", "rm", "rmdir", "mv", "rsync", "chmod", "chown", "chgrp", "ln", "unlink", "shred", "truncate",
    "cp", "tar", "unzip", "cpio", "patch", "install", "find", "sed", "tee", "dd", "perl", "awk", "sort",
    "uniq", "curl", "wget", "make",
}  # fmt: skip
# Destructive programs: one naming a folder that holds a protected path is refused.
DESTRUCTIVE = {
    "rm", "rmdir", "mv", "rsync", "chmod", "chown", "chgrp", "ln", "unlink", "shred",
    "truncate", "cp", "tar", "unzip", "cpio", "patch", "install", "find",
}  # fmt: skip
GIT_READ = {
    "blame", "diff", "grep", "log", "ls-files", "rev-list", "rev-parse", "show", "status",
    "describe", "cat-file", "for-each-ref", "merge-base", "shortlog", "name-rev",
    "check-ignore", "ls-remote", "version", "help", "fetch", "add", "commit", "push", "branch",
    "tag", "remote", "worktree", "reflog", "config", "notes", "range-diff", "format-patch",
    "ls-tree", "show-ref", "show-branch", "whatchanged", "count-objects", "init", "clone", "archive", "hash-object",
    "diff-tree", "diff-index", "diff-files", "cherry", "verify-commit", "check-attr",
}  # fmt: skip
# Of GIT_READ, the subcommands that write files (outside the main checkout's tree).
GIT_WRITES = {"config", "worktree", "notes", "branch", "tag", "remote", "clone", "init", "archive", "format-patch"}
# Of GIT_READ, the subcommands that run no command given to them.
GIT_NO_EXEC = GIT_READ - {"config", "worktree"} | {
    "checkout", "switch", "pull", "merge", "reset", "restore", "stash", "clone", "init", "mv",
    "rm", "cherry-pick", "revert", "apply", "am", "clean",
}  # fmt: skip
CLAUDE_OK_SUB = {
    "agents", "auth", "auto-mode", "doctor", "import", "install", "logs", "mcp", "plugin",
    "plugins", "purge", "setup-token", "stop", "kill", "rm", "update", "upgrade",
    "--version", "-v", "--help", "-h",
}  # fmt: skip
FIND_ACTIONS = {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprintf", "-fls", "-fprint0"}
# What a substitution leaves in a word: an expansion whose value is unknown,
# which never reads as a substitution again.
def claude_word(w):
    w = w.lstrip("!")  # a git alias value: !cmd runs cmd
    if base(w) in ("claude", "claude.exe"):
        return True
    if re.search(r"/claude/versions/[^/]+$|@anthropic-ai/claude-code/[^/]*\.[cm]?js$", w):
        return True
    # A word with an expansion in it: any piece of it may be the program.
    return "$" in w and not re.search(r"\s", w) and "claude" in re.split(r"[^A-Za-z0-9_.-]+", w)


def is_print(w):
    return w in ("-p", "--print") or w.startswith("--print=")


# --- the ways out a refusal names (#989) ---
# (job, text, command): the job it does, what the refusal says, and the command in it or "".
# A word in capitals is a blank the agent fills. test_guard.py's ways_out runs every
# command through the guard, looks that it exists, and compares the jobs with those the
# refused command may have been meant for. The likeliest job comes first.
MAIN = "~/ajsoftworks/klepsydra"
STATE = "~/.local/state/fleet-orchestrator"


def way(job, lead, cmd="", after=""):
    return (job, f"{lead}: `{cmd}`{after}." if cmd else lead, cmd)


CHANGE = way("change", "Do the work in a worktree, and land a change by PR", f"git -C {MAIN} worktree add .claude/worktrees/NAME -b BRANCH origin/main")
UPDATE_MAIN = way("update-main", "To bring main into the main checkout", f"git -C {MAIN} pull --ff-only origin main")
INSTALL = way("install", "To install what main holds, once your change is merged", f"cd {MAIN} && git pull --ff-only origin main && fleet install")
ELSEWHERE = way(
    "run-elsewhere", "Run it in a worktree, or from any other folder when it needs no file of this one",
    f"git -C {MAIN} worktree add .claude/worktrees/NAME -b BRANCH origin/main",
)  # fmt: skip
RENAME_T = way("rename", "`t` is read as fleet/lib.sh's own tmux command: give a function of yours another name, or write the text to a file with the Write tool.")
AS_WELL = way("run-elsewhere", "Do that in a worktree or another folder as well, since this one is the main checkout", ELSEWHERE[2])
CHECK_OUT = way("check-out", "Check a PR out in a worktree", f"git -C {MAIN} worktree add .claude/worktrees/NAME origin/BRANCH", ", or run gh pr checkout inside one")
READ = way("read", "To read, use the Read tool, cat, grep, head or git diff.")
READ_LINES = way("read", "To read lines, use the Read tool, or write the line numbers into the script", "sed -n 1,40p FILE")
EDIT = way("edit", "To change a file, use the Edit tool.")
SCRIPT = way("run", "Write the commands to a file outside the main checkout with the Write tool, and run that", "bash FILE")
DIRECT = way("run", "Run the commands directly, or write them to a file outside the main checkout with the Write tool and run that", "bash FILE")
SPLIT = way("run", "Split it into simpler commands, one per call.")
NARROW = way("narrow", "Name the files or folders inside it that you mean, none of them the fleet's.")
NAME_EACH = way("narrow", "Name the files or folders you mean in place of the pattern: it also finds the fleet's, which must not be among them.")
NAME_FOLDER = way("name-folder", "Name the folder: cd to it by its absolute path, or write the file by its absolute path.")
TYPED_FOLDER = way(
    "name-folder", "Start the line with cd DIR && and name every folder by its absolute path, or run the command as a call of its own. "
    "To end the program that reads the text, send Ctrl-C or Ctrl-D.",
)  # fmt: skip
FULL_PATH = way("name-folder", "Name the file by its absolute path: the guard takes a cd as one that may fail, which leaves the file here.")
FULL_REPO = way("name-folder", "Name the repository in the git command itself, git -C DIR with its absolute path: the guard takes a cd as one that may fail, which leaves git here.")
NAME_PROGRAM = way("name-program", "Name the program, or set the variable in the same command before it.")
WORKER = way("start-worker", "To start a worker, which holds the worker cap", f"bash {STATE}/launch.sh NAME BRIEF-FILE")
READ_SETTING = way("read", "claude has no config command now, so its words would be a prompt: to read a setting, use the Read tool on its settings file.")
ONE_ANSWER = way("one-answer", "For one answer with no session", "cd /tmp && claude -p 'PROMPT'", ", or fleet headless")
TEXT = way("text", "If the word is only text (a commit message, a PR body, a heredoc), write the text to a file and pass that (git commit -F, gh's --body-file).")
CLOSE = way("end-agent", "To close a finished agent", "fleet close NAME")
END_OWN = way("end-own", "To end processes you started, type their numbers out, in a call of its own", "kill PID")
SETTLE = way("settle", "A choice the fleet can settle, settle: search, decide on the evidence, do the reversible step, and record it in queue.md.")
TELL_AJ = way(
    "tell-aj", "A step only AJ can do (sign, pay, log in, submit graded work, send to a person) is one line that says which of those it is",
    f"python3 -I {STATE}/ci_watch.py needs-you add MARK 'LINE'", ", or the Edit tool on needs-you.md",
)  # fmt: skip
RETRY = way("retry", "Call the tool again with the file's absolute path and its text.")


def message(pane="PANE"):
    return way("message", "To tell an agent something", f"fleet send {pane} 'TEXT'", " (it checks the input box and submits)")


def own_tmux(command=""):
    return way("test-run", "For a test run of your own, use a tmux server of your own", f"tmux -L NAME {command}".rstrip())


def tmux_ways(name, piece, args, killing, other=False):
    """The ways out of a tmux command that reached the fleet's server: NAME (PIECE as
    written in ARGS) on a server of the session's own, and what it does to an agent done
    the fleet's way. A pane id (%3) is an agent's pane, so that way comes first; on a
    server the command names itself (OTHER), %3 is no agent's."""
    at, pane, own = args.index(piece) if piece in args else 0, "", ""
    sends = name not in ("load-buffer", "set-buffer")  # (a buffer's text goes where the first paste-buffer after it says)
    for w in args[at:]:  # this command's own target, up to the ; that ends it
        if sends is None:  # the first word after a ;
            sends = tmux_resolve(w) == "paste-buffer"
        if sends and (m := re.fullmatch(r"-[A-Za-z]*t(%\d+);?", own + w)):
            pane = m[1]
        if w.endswith(";"):
            if sends:
                break
            sends = None
        own = w if re.fullmatch(r"-[A-Za-z]*t", w) else ""
    types = ("load-buffer", "set-buffer", "paste-buffer", "send-keys")
    later = [tmux_resolve(b) or "" for a, b in zip(args[at:], args[at + 1 :]) if a.endswith(";")]  # (select-pane -t %3 ; send-keys hi)
    killing = killing or any(x.startswith(("kill-", "respawn-")) for x in later)
    typing = name in types or any(x in types for x in later)
    pane = "" if other else pane
    agent = [CLOSE] if killing else [message(pane or "PANE")] if typing else []
    if typing and not killing and {"/exit", "/quit"} & set(args):
        agent.insert(0, CLOSE)
    mine = own_tmux("" if name in (None, *TMUX_FILES) else name)  # (refused in the main checkout)
    return [*agent, mine] if pane else [mine, *agent]


def pr_ways(words, k):
    """The ways to wait on the pull request that the gh pr command at word K reads. A
    number or a repo it does not spell out stays a blank: a wrong one names another PR."""
    names, repo = gh_names(words, k), ""
    ref = names[2] if len(names) > 2 else ""
    for i, w in enumerate(words):
        if m := re.match(r"-R=?|--repo=|GH_REPO=", w):
            repo = w[m.end() :] or (words[i + 1] if i + 1 < len(words) else "")
        elif w == "--repo":
            repo = words[i + 1] if i + 1 < len(words) else ""
    if m := re.match(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)(?![\w-])", ref):
        repo, ref = m[1], m[2]
    repo = repo if re.fullmatch(r"[\w.-]+/[\w.-]+", repo) else "OWNER/REPO"
    n = ref if ref.isdigit() else "N"
    ways = [
        way("wait-pr", "Wait for the event, in the background",
            f"gh event listen --resource https://github.com/{repo}/pull/{n} --event com.github.pull_request.state.changed.v1 --timeout 30m",
            " (it exits 8 when the time runs out). Read the PR once when it prints that it is listening, since earlier changes are not "
            "reported, and once when it ends; `gh event listen --help` lists the other events"),
        way("wait-checks", "For its CI", f"fleet pr-wait {n} --repo {repo}", ", which also waits for a required check that is not listed yet, and prints one line with the answer"),
    ]  # fmt: skip
    return ways[::-1] if names[1:2] == ["checks"] else ways


class TooMuch(Exception):
    """A Makefile that would take too long to read."""


class Ctx:
    def __init__(self, home, cwd):
        self.home = home
        self.cwd = cwd or home
        self.checkout = os.path.join(home, "ajsoftworks", "klepsydra")
        self.protected = [os.path.join(self.checkout, "fleet"), os.path.join(self.checkout, "hooks")]
        self.worktrees = os.path.join(self.checkout, ".claude", "worktrees")
        self.state = os.path.join(home, ".local", "state", "fleet-orchestrator")
        self.findings = []
        self.seen = [self.cwd]  # every folder a command has been in
        self.oldpwd = [UNKNOWN_DIR]  # what $OLDPWD and ~- may name (shellpath.walk's oldpwd)
        self.maybe = {}  # NAME -> literal values a variable the walk lost may hold
        self.sed_reads = {}  # sed_read's: one SedRead per sed and its variables
        self.all_words = []  # every word of the command being read (xargs's input may be any)
        self.touched = frozenset()  # HOME, IFS where the command may set them unread
        self.env_names = set()  # every variable the command sets or unsets, nested shells too
        self.filled = {}  # NAME -> the words of the $(...) that filled it
        self.functions = set()  # functions the command defines
        self.renames = False  # the command may give a word a new meaning: an alias, a PATH, a hashed name
        self.posix = False  # sh or dash may run the text being read, where (( )) is two subshells
        self.typed = False  # the text goes to a shell that already runs, in a folder no call names
        self.script = False  # the text being read is a sed script's: its e command runs what follows it
        self.sources = False  # it reads another file's functions in (fleet/lib.sh's t)
        self.once = {}  # what tracks_main and curl_prints found in the whole command
        self.text = ""  # the whole command as bash joins it: no quote, backslash or line continuation
        self.listed = {}  # a folder -> its names, read once a call (matches)
        self.values = {}  # value_hits's answers
        self.ifs = False  # it may set IFS for more than one read: any value may be split anywhere
        self.careful = []  # the folders the command being read may stand in by the walk's careful reading
        self.held = False  # the text being read is not check_heavy's: run in the pool, on another machine or by an interpreter
        self.heavy = None  # check_heavy's: (folders, reason, ways, the spot)
        self.sets = {}  # NAME ("@": the positionals) -> an Origin per place the command sets it (collect_sets)
        self.texts = {}  # NAME -> the texts, as written, the command sets it to (None: one not read)
        self.any_set = False  # something may set a name unseen (eval, declare -n, read "$n")
        self.option_file = False  # a file named -i, or a trap that sets a name
        self.sourced = False  # a sourced file or a trap may set one: no name surely holds a number
        self.make_left = 40000  # steps left for reading Makefiles, about half a second
        self.at = None  # the folders the part being checked stands in
        self.value = False  # the text being read is a variable's or an option's value
        self.details = []  # per refusal: {"rule", "cwd", "path", "check", "ways", "matched", "at"}
        self.command = ""  # the whole command as the call holds it
        self.spot = None  # what is being read: (what it stands in, a text or a Seg)

    def spend(self, steps):
        self.make_left -= steps
        if self.make_left < 0:
            raise TooMuch

    def deny(self, kind, reason, *ways, path=None, word="", spot=None):
        """A refusal: what is wrong, then the WAYS out. It ends with the piece of the command
        it is about and where that stands (#1277; WORD, or the path's last name, when the piece
        is long; SPOT: what was being read, when that is over), the folders the guard read the
        part as standing in and, when a path decided it, that path in full (#776)."""
        at = list(self.at or [self.cwd])
        shown = [folder_name(d) for d in at]
        # (only the first refusal is ever shown)
        matched, place = ("", "") if self.findings or self.typed else matched_piece(self.command, spot or self.spot, word or base(path or ""))
        note = f"matched at line {place.replace(':', ', character ')}: `{matched}`; " if matched else ""
        note += f"cwd assumed: {shown[0] if len(shown) == 1 else 'one of ' + ', '.join(shown)}"
        if path:
            note += f"; path resolved: {folder_name(path)}"
        self.findings.append((kind, f"{' '.join([reason, *(w[1] for w in ways)])} ({note})"))
        f = sys._getframe(1)  # the check that refused: past the deny_* helpers and comprehensions
        while f.f_back and f.f_code.co_name.startswith(("deny_", "<")):
            f = f.f_back
        self.details.append({"rule": kind, "cwd": at, "path": path or "", "check": f.f_code.co_name, "ways": ways, "matched": matched, "at": place})


PIECE = 160  # how much of the piece a refusal is about it shows


def matched_piece(command, spot, word):
    """(the piece of COMMAND a refusal is about, its secrets masked as the log masks them; its
    "LINE:CHARACTER", from 1), or ("", "") when the call holds no command. SPOT: what was being
    read, innermost first: a part of a command, or a text. Of many lines, the one with WORD
    counts. A piece that quotes or an expansion changed stands where the part that holds it does."""
    if not command:
        return "", ""
    chain, piece, at = [], command, 0
    while spot:
        chain.append(spot[1])
        spot = spot[0]
    for x in reversed(chain):  # outermost first: each is looked for from the start of the one around it
        if isinstance(x, str):
            text, where = x, 0 if x is command else -1
        elif x.source is None:  # (a command that could not be split: its words alone)
            text, where = " ".join(x.words), -1
        else:
            first = x.start + shellpath.PART_LEAD.match(x.source[x.start : x.stop]).end()
            text, where = x.source[first : x.stop], first if x.source is command else -1
        k = text.find(word) if word else -1
        if not text.strip() or (k < 0 and isinstance(x, str)):
            continue  # (a whole text says no more than the part that holds it)
        if k >= 0:
            a = text.rfind("\n", 0, k) + 1
            text, where = text[a:].split("\n", 1)[0], where + a if where >= 0 else -1
        where = command.find(text, at) if where < 0 else where
        if where < 0:  # (not as written: where its longest word stands, if that stands there once)
            longest = max(text.split(), key=len)
            where = command.find(longest, at) if command.count(longest, at) == 1 else at
        piece, at = text, where
    k = max(piece.find(word), 0) if word else 0
    a, b = max(0, k - 500), k + 500  # (whole words of it: a secret cut in two has no shape to know it by)
    a += re.match(r"\S*", piece[a:]).end() if a else 0
    b = re.search(r"\S*$", piece[:b]).start() if b < len(piece) else b
    text = masked_piece(command, piece[a:b], at + a)
    k = text.find(word) if word else -1
    if k > PIECE - 40:
        text = "..." + text[max(text.rfind(" ", 0, k - 20) + 1, k - 60) :]
    text = text if len(text) <= PIECE else text[: PIECE - 3] + "..."
    return text, f"{command.count(chr(10), 0, at) + 1}:{at - command.rfind(chr(10), 0, at)}"


def masked_piece(command, piece, at):
    """PIECE, which stands at AT in COMMAND, on one line, with each word of it masked that the log
    would not show there: what makes a word a secret (--token, a name=) may stand before the piece."""
    key = command.rfind("-----BEGIN ", 0, at)
    if key >= 0 and "-----END " not in command[key:at]:
        return "<redacted>"  # (inside a key block)
    # (a piece that is not in the command as written may stand anywhere after AT)
    around = command[max(0, at - 3000) : at + len(piece) + (1000 if command.startswith(piece, at) else 9000)]
    seen = unquoted(redact(around[re.match(r"\S*", around).end() if at > 3000 else 0 :]))
    return " ".join(w if len(w) < 3 or unquoted(w) in seen else "<redacted>" for w in redact(piece).split())


def folder_name(p):
    """P as a refusal shows it: absolute, or what the guard cannot know."""
    if p == UNKNOWN_DIR or p.startswith(UNKNOWN_DIR + "/"):
        return "a folder known only at run time" + p[len(UNKNOWN_DIR) :]
    if p == TEMP_DIR or p.startswith(TEMP_DIR + "/"):
        return "a new temp folder" + p[len(TEMP_DIR) :]
    return p


def has_flag(rest, opts):
    """Whether REST holds one of OPTS exactly: a short option alone, a long one
    (or a prefix of four or more characters), alone or with =value. For the
    allow side, where has_opt's cluster reading would over-match."""
    for x in rest:
        if x == "--":
            return False
        key = x.split("=", 1)[0]
        for o in opts:
            if key == o or (o.startswith("--") and key.startswith("--") and len(key) >= 4 and o.startswith(key)):
                return True
    return False


def has_opt(rest, opts):
    """Whether REST holds one of OPTS as getopt and git parse them: a long
    option or any prefix of it of four or more characters, alone or with
    =value; a short option alone, with its value attached, or in a cluster of
    short options (sort -uo FILE, git grep -nOcmd). Stops at --."""
    for x in rest:
        if x == "--":
            return False
        key = x.split("=", 1)[0]
        for o in opts:
            if o.startswith("--"):
                if key.startswith("--") and len(key) >= 4 and o.startswith(key):
                    return True
            elif x.startswith("-") and not x.startswith("--") and o[1] in x[1:]:
                return True
    return False


def kind_of(seg, prog_i, ctx, here, env):
    """'no-exec' when the program runs none of its arguments, else 'exec'.
    A program counts as no-exec only with none of the options that make it run
    a command (EXEC_OPTS); a builtin that evaluates an array subscript runs a
    $(...) inside one, quoted or not (test -v 'a[$(x)]')."""
    w = seg.words
    if prog_i >= len(w):
        return "no-exec"
    p = base(w[prog_i])
    rest = w[prog_i + 1 :]
    if p in SUBSCRIPT_EVAL and any("[" in x and ("$(" in x or "`" in x) for x in rest):
        return "exec"
    if p in EXEC_OPTS and has_opt(rest, EXEC_OPTS[p]):
        return "exec"
    if p == "git":
        sub = git_sub(rest)
        if sub == "clone" and "-u" in rest:
            return "exec"  # clone -u is --upload-pack
        if has_opt(rest, ("--upload-pack", "--receive-pack", "--exec", "--ext-diff")):
            return "exec"
        if sub == "grep" and has_opt(rest, ("-O", "--open-files-in-pager")):
            return "exec"
        return "no-exec" if sub in GIT_NO_EXEC and not any(x in ("-c", "--config-env") or x.startswith("--config-env") for x in rest) else "exec"
    if p == "gh":
        return "exec" if set(rest) & {"alias", "extension", "ext", "codespace", "cs"} else "no-exec"
    if p == "command":
        if rest and not rest[0].startswith("-"):
            return kind_of(seg, prog_i + 1, ctx, here, env)  # (command grep: grep past any function of that name)
        return "no-exec" if rest[:1] in (["-v"], ["-V"]) else "exec"
    if p == "fleet":
        return "exec" if rest[:1] == ["heavy"] else "no-exec"
    if p == "find":
        return "exec" if set(rest) & FIND_ACTIONS else "no-exec"
    if p == "sed":
        # A script that reads, with no e and none from stdin: its words are
        # text (a -f file is out of the guard's reach, as bash FILE is). A
        # script built from an expansion is unreadable (bad), so read as code.
        r = sed_read(ctx, seg, prog_i, env, here)
        return "exec" if r.bad or r.built or r.e or r.stdin else "no-exec"
    if p in ("awk", "gawk", "mawk"):
        return "no-exec" if awk_reads(seg, prog_i) else "exec"
    if p == "timeout" and len(rest) > 1 and re.fullmatch(r"\d+(?:\.\d+)?[smhd]?", rest[0]) and rest[1] in SEARCHES:
        return kind_of(seg, prog_i + 2, ctx, here, env)  # (timeout 50 grep: grep)
    return "no-exec" if p in NO_EXEC else "exec"


# Options of git subcommands that take the next word as their value.
GIT_VALUED = {
    "worktree": {"-b", "-B", "--reason"},
    "config": {"--type", "-t", "--default", "-f", "--file", "--blob", "--comment", "--value"},
    "clone": {"--depth", "-b", "--branch", "-o", "--origin", "-c", "--config", "--reference", "--reference-if-able",
              "--separate-git-dir", "--template", "-j", "--jobs", "--filter", "-u", "--upload-pack", "--shallow-since",
              "--shallow-exclude", "--bundle-uri", "--server-option", "--revision"},
}  # fmt: skip


def powershell_reads(p, rest):
    """Whether the program P with arguments REST is a PowerShell that runs only cmdlets that
    read (Get-Process x | Select Id): each pipeline step starts with one, and no step
    redirects, calls a .NET member, a block or another program."""
    if not re.fullmatch(r"(powershell|pwsh)\.exe", p, re.I):  # (on Linux pwsh's sort is the program)
        return False
    k = next((k for k, w in enumerate(rest) if re.fullmatch(r"-c(ommand)?", w, re.I)), None)
    if k is None or not all(re.fullmatch(r"-(noprofile|nologo|noninteractive|nop)", w, re.I) for w in rest[:k]):
        return False
    text = re.sub(r"'[^'\n]*'", "''", " ".join(rest[k + 1 :]))
    if re.search(r'[>&{}()`"$@#\x00-\x08\x0b-\x1f\x7f]|::|\.exe\b', text):
        return False
    return bool(text.strip()) and all(PS_READS.fullmatch(step.split()[0]) for step in re.split(r"[|;\n]", text) if step.strip())


def parse_only(words, pi):
    """Whether the shell at PI of WORDS only checks a script's syntax: bash -n FILE."""
    ei = effective_index(words, pi)
    opts = []
    for w in words[ei + 1 :]:
        if not w.startswith(("-", "+")):
            break
        opts.append(w)
    return base(words[ei]) in SHELLS and "-n" in opts and all(re.fullmatch(r"-[nvx]+", w) for w in opts) and len(words) > ei + 1 + len(opts)


@functools.lru_cache(maxsize=4096)
def is_data(text, home):
    """Whether TEXT, a word read as a command only in case something runs it, is data: a
    path that is there, spaces and all, or a format of fields ({{.ID}} {{.Size}})."""
    if re.fullmatch(r"\{\{[\w. ]+\}\}(\\[nt]|[ .:,/-]|\|?\{\{[\w. ]+\}\})*", text):
        return True
    p = re.sub(r"^(~|\$HOME|\$\{HOME\})(?=/)", lambda m: home, text)
    return " " in p and p.startswith("/") and "\n" not in p and len(p) < 4096 and os.path.exists(p)


def git_operands(sub, after):
    """git SUB's operands in AFTER: its words that are no option and no
    option's value."""
    out, skip = [], False
    for x in after:
        if skip:
            skip = False
        elif x.startswith("-"):
            skip = x in GIT_VALUED.get(sub, ())
        else:
            out.append(x)
    return out


# git's global options (git.c): those that take the next word as their value,
# and those that take none. Any other before the subcommand is unknown.
GIT_GLOBAL_VALUED = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--attr-source",
                     "--shallow-file", "--super-prefix", "--exec-path", "--list-cmds"}  # fmt: skip
GIT_GLOBAL_FLAGS = {"-v", "--version", "-h", "--help", "--html-path", "--man-path", "--info-path", "-p",
                    "--paginate", "-P", "--no-pager", "--no-replace-objects", "--no-lazy-fetch",
                    "--no-optional-locks", "--no-advice", "--bare", "--literal-pathspecs", "--glob-pathspecs",
                    "--noglob-pathspecs", "--icase-pathspecs", "--exec-path", "--no-literal-pathspecs"}  # fmt: skip
GIT_UNKNOWN = "?unknown-global-option"


def git_split(rest):
    """The index of git's subcommand in REST (len(REST) when there is none),
    reading git's global options as git.c does; None when one is unknown."""
    i = 0
    while i < len(rest):
        x = rest[i]
        if not x.startswith("-"):
            return i
        key = x.split("=", 1)[0]
        if "=" in x and key in GIT_GLOBAL_VALUED:
            i += 1
        elif x in GIT_GLOBAL_VALUED and x != "--exec-path":
            i += 2
        elif x in GIT_GLOBAL_FLAGS:
            i += 1
        else:
            return None
    return len(rest)


def git_sub(rest):
    i = git_split(rest)
    if i is None:
        return GIT_UNKNOWN
    return rest[i] if i < len(rest) else ""


# git pull options that keep it a fast, non-interactive update from main.
PULL_OPTS = {"--ff-only", "-q", "--quiet", "-v", "--verbose"}
# What git may do in the main checkout, which only follows main: read, fetch,
# branches and worktrees (git worktree add is how work leaves it). No commit,
# add, push, config or tag: those make main something no PR merged.
MAIN_GIT_OK = {
    "blame", "diff", "grep", "log", "ls-files", "rev-list", "rev-parse", "show", "status", "describe",
    "cat-file", "for-each-ref", "merge-base", "shortlog", "name-rev", "check-ignore", "ls-remote",
    "version", "help", "fetch", "branch", "remote", "worktree", "reflog", "range-diff", "ls-tree",
    "show-ref", "show-branch", "whatchanged", "count-objects", "diff-tree", "diff-index", "diff-files",
    "cherry", "verify-commit", "check-attr", "archive", "format-patch", "var", "check-ref-format",
    "bundle", "merge-tree",
}  # fmt: skip
def subst_output(words):
    """What a substitution prints when its own words say so (:, true, echo,
    printf with no conversion or %s), or None."""
    if not words or words[0] in (":", "true"):
        return ""
    if words[0] == "echo":
        rest = words[1:]
        while rest and re.fullmatch(r"-[neE]+", rest[0]):
            rest = rest[1:]
        return " ".join(rest)
    if words[0] == "printf" and len(words) > 1:
        args = words[2:] if words[1] == "--" else words[1:]  # printf -- FORMAT: -- ends its options
        if not args:
            return None
        fmt = args[0].replace("\\n", "")
        if "%" not in fmt:
            return fmt
        if fmt in ("%s", "%b"):
            return "".join(args[1:])
    return None


def fold_word(segs, seg, idx):
    """The words bash builds from word IDX of SEG when each substitution in it
    prints its own words (cl`:`aude, $(echo cl)$(echo aude)): none when one
    prints what the guard cannot know."""
    kids = [sg for sg in segs if sg.parent is not None and sg.parent[0] is seg and sg.parent[1] == idx]
    outs = [subst_output(sg.words) for sg in kids]
    if any(o is None for o in outs):
        return []
    parts = seg.words[idx].split(SUBST)
    holes = len(parts) - 1
    full = [o for sg, o in zip(kids, outs) if sg.words]

    def fill(vals):
        return parts[0] + "".join(v + parts[k + 1] for k, v in enumerate(vals))

    out = {parts[0] + "".join(outs) + "".join(parts[1:])}
    for vals in (outs, full, full + [""] * (holes - len(full))):
        if len(vals) == holes:
            out.add(fill(vals))
    return sorted(out)


SHALLOW = ("--depth", "--deepen", "--shallow-since", "--shallow-exclude", "--update-shallow", "--unshallow")


def remove_ways(after, ctx, bases, env):
    """The ways to remove the worktree that git worktree's arguments AFTER, read in
    BASES, name: with klepsydra's checkout and the worktree's whole path, since another
    repository may hold a worktree of the same name."""
    d = next((x for x in after[1:] if not x.startswith("-")), "")
    at = [tilde(x, ctx) for x in candidates(d, ctx, bases, env, False)] if d else []
    sure = all(in_repo(b, ctx) and b != UNKNOWN_DIR for b in bases)
    name = d if sure and re.fullmatch(r"\w[\w.-]*", d) else ""  # (git finds a worktree by its last folder too)
    d = at[0] if len(set(at)) == 1 and not name and re.fullmatch(r"[~/][\w./-]+", at[0]) else "DIR"
    return [
        way("remove-worktree", "Remove it without --force, which git allows once nothing in it is left to lose", f"git -C {MAIN} worktree remove {name or d}"),
        way("look-worktree", "If git says it holds files, see whose they are before you clear any", f"git -C {d} status --short"),
    ]


def updates_main(sub, after, ctx):
    """Whether git SUB with arguments AFTER is a step of bringing main up to date."""
    ops = [x for x in after if not x.startswith("-")]
    if sub == "fetch":
        return any(re.search(r":(refs/heads/)?main$", x) for x in ops)
    if sub in ("checkout", "switch") and ops in (["main"], ["origin/main"]) and "--" not in after:
        return True
    if sub in ("checkout", "switch", "branch", "update-ref") and ops[1:] in (["origin/main"], ["FETCH_HEAD"]):  # (checkout -B main origin/main)
        return "main" in ops[:1] + [os.path.basename(x) for x in ops[:1]]
    if sub in ("merge", "rebase", "reset") and any(re.fullmatch(r"origin/main|FETCH_HEAD|(main)?@\{u(pstream)?\}", x) for x in ops):
        return True
    pulls = any(w == "pull" and "git" in ctx.all_words[max(0, k - 2) : k] for k, w in enumerate(ctx.all_words))  # (git -C DIR pull)
    return sub == "pull" or (sub in ("stash", "reset", "restore", "clean") or (sub == "checkout" and ops in (["."], ["HEAD", "."]))) and pulls


def tracks_main(ctx):
    """["origin", "main"] when the main checkout stands on main and main follows origin's main, so
    that a bare git pull is git pull origin main; else None. (A command that would change either
    file is refused on its own, but for a push, whose -u names another branch to follow.)"""
    if "main" not in ctx.once:
        ctx.once["main"] = follows_main(ctx)
    return ctx.once["main"]


def follows_main(ctx):
    """tracks_main's answer, read from the command and the checkout's files."""
    if re.search(r"\bpush\b", ctx.text):
        return None
    try:
        texts, git = [], os.path.join(ctx.checkout, ".git")
        for f in ("HEAD", "config", "config.worktree"):  # (the last is read too where extensions.worktreeConfig is on)
            if f != "config.worktree" or os.path.lexists(os.path.join(git, f)):
                with open(os.path.join(git, f), encoding="utf-8") as fh:
                    texts.append(fh.read())
    except (OSError, UnicodeDecodeError):
        return None
    head, conf = texts[0], "\n".join(texts[1:])
    # One section for main, its header alone on its line; no other file that may hold one.
    kept = re.findall(r'^\s*\[branch "main"\][ \t]*$(.*?)(?=^\s*\[|\Z)', conf, re.M | re.S)
    named = re.findall(r"^\s*\[\s*branch\b[\s.\"]*main[\s\"]*\]", conf, re.M | re.I)
    if head.strip() != "ref: refs/heads/main" or len(kept) != 1 or len(named) != 1 or re.search(r"^\s*\[include", conf, re.M | re.I):
        return None
    keys = sorted((k.lower(), v) for k, v in re.findall(r"^\s*(remote|merge)\s*=\s*(.*?)\s*$", kept[0], re.M | re.I))
    return ["origin", "main"] if keys == [("merge", "refs/heads/main"), ("remote", "origin")] else None


def main_git_ok(sub, after, whole=False):
    """Whether git SUB with arguments AFTER leaves the main checkout following
    main: reads, a fetch that moves no local branch, branches without a new
    upstream, worktrees without a forced removal, and read-only forms of
    remote, config, tag, notes, symbolic-ref. WHOLE: the call itself types this command, so no
    word follows AFTER; in a value, an array, sh -c or other code it may be the first part of one."""
    ops = [x for x in after if not x.startswith("-")]
    if sub == "hash-object":
        return not has_opt(after, ("-w",))
    if sub == "fetch":
        return "--update-head-ok" not in after and not any(":" in x for x in ops) and not has_opt(after, SHALLOW + ("--set-upstream",))
    if sub == "reflog":
        return not ops or ops[0] not in ("expire", "delete")
    if sub == "remote":
        return not ops or ops[0] in ("show", "get-url", "-v", "prune", "update")
    if sub == "branch":
        return not has_opt(after, ("--unset-upstream", "--edit-description", "-u", "--set-upstream-to", "--track", "-f", "--force", "-m", "-M", "-c", "-C"))
    if sub == "worktree":
        return not (ops[:1] == ["remove"] and has_opt(after, ("-f", "--force")))
    if sub == "config":
        # (config KEY alone prints it: a key has a dot, config's subcommands have none)
        return has_flag(after, ("--get", "--get-all", "--get-regexp", "--list", "-l", "--show-origin")) or (whole and len(after) == 1 and re.fullmatch(r"[A-Za-z][\w-]*\.[\w./-]*\w", after[0]) is not None)
    if sub == "push":  # a branch of GitHub's removed, none of main's names: no file here changes
        gone = [x for x in after if x not in ("-q", "--quiet", "-d", "--delete")]
        return whole and has_flag(after, ("-d", "--delete")) and gone[:1] == ["origin"] and len(gone) > 1 and all(re.fullmatch(r"[A-Za-z0-9][\w./-]*", x) and x.rsplit("/", 1)[-1].lower() not in ("main", "master", "head") for x in gone[1:])
    if sub == "tag":
        return not ops or has_flag(after, ("-l", "--list", "--contains", "--points-at"))
    if sub == "notes":
        return ops[:1] in ([], ["show"], ["list"])
    if sub == "symbolic-ref":
        return len(ops) <= 1 and not has_opt(after, ("-d", "--delete"))
    return sub in MAIN_GIT_OK


def git_bases(rest, prefix, bases, ctx, env):
    """The folders a git command acts on: each -C, applied in order, replaces
    the folder it stands in; --git-dir, --work-tree, GIT_DIR and GIT_WORK_TREE
    add theirs. A folder named by an expansion the command does not fix ($d
    from a loop, xargs's {}) is unknown, and counts as the main checkout."""
    cur, extra, i = list(bases), [], 0
    end = git_split(rest)
    if end is None:
        return [UNKNOWN_DIR]  # an option the guard does not know may hide a -C
    while i < end:
        x = rest[i]
        if x == "-C" and i + 1 < len(rest):
            v = expand_home(rest[i + 1], ctx, env)
            cur = [resolve_dir(b, v) for b in cur]  # an unknown one stays UNKNOWN_DIR
            i += 2
        elif x in GIT_GLOBAL_VALUED and x != "--exec-path":
            i += 2
        else:
            i += 1
    for d in git_dirs(rest, prefix, env):
        d = expand_home(d, ctx, env)
        if not re.fullmatch(r"[^${}*?\[]+", d):
            return [UNKNOWN_DIR]
        extra += [os.path.normpath(os.path.join(b, d)) for b in cur]
    return folders_of(cur + extra, ctx)


def git_dirs(rest, prefix=(), env=None):
    """The --git-dir and --work-tree folders of a git command (either form), and
    GIT_DIR / GIT_WORK_TREE set before it or earlier in the command."""
    out = []
    for i, x in enumerate(rest):
        if x in ("--git-dir", "--work-tree") and i + 1 < len(rest):
            out.append(rest[i + 1])
        elif x.startswith(("--work-tree=", "--git-dir=")):
            out.append(x.split("=", 1)[1])
    for i, x in enumerate(rest):
        if x == "-c" and i + 1 < len(rest) and rest[i + 1].lower().startswith("core.worktree="):
            out.append(rest[i + 1].split("=", 1)[1])
    for x in prefix:
        if x.startswith(("GIT_DIR=", "GIT_WORK_TREE=")):
            out.append(x.split("=", 1)[1])
    out += [v for k, v in (env or {}).items() if k in ("GIT_DIR", "GIT_WORK_TREE")]
    return out


def folders_of(folders, ctx):
    """FOLDERS without repeats. Past MAX_DIRS the command is refused, not cut
    short: a folder dropped from the list would go unchecked."""
    out = list(dict.fromkeys(folders))
    if len(out) > MAX_DIRS:
        ctx.deny("malformed", f"this command can stand in more than {MAX_DIRS} folders, too many to check.", SPLIT)
    return out[:MAX_DIRS]


def effective_program(words, pi):
    i = effective_index(words, pi)
    return base(words[i]) if i < len(words) else ""


def defined_functions(segs):
    """The functions SEGS define, as bash parses them: `NAME() {` (a word
    alone, then an empty pair of parentheses) or `function NAME`, at the top
    level of the command; text inside a quoted word defines none."""
    top = [sg for sg in segs if sg.parent is None]
    out = set()
    for k, sg in enumerate(top):
        if sg.words[:1] == ["function"] and len(sg.words) > 1:
            out.add(sg.words[1])
        elif len(sg.words) == 1 and k + 2 < len(top) and top[k + 1].sep == "(" and not top[k + 1].words and top[k + 2].sep == ")":
            out.add(sg.words[0])
    return {f for f in out if re.fullmatch(r"[A-Za-z_][\w.-]*", f)}


def run_code(s, pi):
    """The code a shell the command at PI of S starts runs: (its program, a
    pattern that may name a shell read as sh; the texts it is given as code;
    those fed to it by a here-string; whether a program it launches reads its
    stdin as code, so S's heredoc bodies are code too)."""
    words = s.words
    ep = effective_program(words, pi)
    if ep not in RUNNERS and pi < len(words) and shellish(words[effective_index(words, pi)]):
        ep = "sh"  # ({sh,} <<< 'cmd': a pattern that may name a shell)
    code = shell_code(words, pi)
    # bash <<< 'cmd' (a built one, bash <<< "$X", is check_stdin_shell's)
    ri = run_file_index(words, pi)  # (a here-string's word is no script file)
    # (a shell given a script or -c reads its stdin as data; a runner reads it as code)
    # (find -exec sh, env -S 'bash -s': a shell another launches reads the here-string and heredoc)
    found = launches_runner(s, pi)
    reads_code = (ep in RUNNERS and not (ep in SHELLS and ((ri is not None and ri not in s.herestrings) or code))) or found
    fed = {words[i] for i in s.herestrings if i < len(words) and not re.search(r"[$`]", words[i])} if reads_code else set()
    if ep == "crontab":  # a table: the command after each line's schedule
        fed = {"\n".join(re.sub(r"^\s*(@\w+|(\S+\s+){5})", "", ln) for ln in w.split("\n")) for w in fed}
    if ep == "eval":  # eval runs its words joined by spaces, read again
        ev = words[effective_index(words, pi) + 1 :]
        code.add(" ".join(ev[1:] if ev[:1] == ["--"] else ev))
        code |= {w for w in ev if re.search(r"[$`]", w)}  # (eval echo "$a": the value runs, read alone too)
    return ep, code, fed, found


def spotted(read):
    """READ, which reads a text (its first argument), with ctx.spot holding that text while it does."""
    @functools.wraps(read)
    def run(text, ctx, *args, **kwargs):
        around, ctx.spot = ctx.spot, (ctx.spot, text)
        try:
            return read(text, ctx, *args, **kwargs)
        finally:
            ctx.spot = around

    return run


SEARCHES = {"grep", "egrep", "fgrep", "strings"}  # what they are given they look for or read, and never print as a line of its own
GIT_SETTING = re.compile(r"(?<![\w$])(GIT_\w+|HOME|XDG_CONFIG_HOME)=")
LOOK_UPS = {"readlink", "realpath", "which", "ls", "dirname"}  # what prints the path it is given, or finds
PATH_VALUE = re.compile(r"[\w./~:@%+,{}$-]+")  # a value of one plain word
PRINTERS = {"cat", "cut", "head", "nl", "rev", "tail", "tr", "wc"}  # no option of theirs writes a file or runs a program
# Programs beside which a word may be left out of what counts (prints_stay): each runs on its own,
# so it sees no name this shell sets, or is a builtin that runs none of its words.
LOOKS = (NO_EXEC | NO_WRITE | PRINTERS | {"awk", "git", "gh", "find", "sed", "python3", "timeout", "fleet", ":"}) - {"declare", "local", "readonly", "export", "read"}
ARITHMETIC = re.compile(r"\(\(|\$\[|\[\[|\blet\b")


def prints_stay(cmd, segs):
    """Whether the whole command only looks: each of its programs is one LOOKS names, so none runs
    text in this shell or hands a name on; its parts are joined plainly, in no ( ), array or
    function; each pipe ends in a program that only reads; no output goes to a file but
    /dev/null; and $_ (the last word of the command before) and its like stand nowhere."""
    if re.search(r"\$\{?(?:_(?!\w)|BASH_|!)|@\w\}|[<>]\(|\bset\s+[-+]\w*[ax]|\bset\s+[-+]o|allexport", cmd):
        return False
    for s in segs:
        w, q = s.words, program_index(s.words)
        if q < len(w) and w[q] not in LOOKS and w[q : q + 2] != ["command", "-v"] and w[q:] != ["env"]:
            return False
        if "function" in w[:q] or "coproc" in w[:q] or "]]" in w[:-1]:
            return False
        if any(">" in op and t != "/dev/null" and not re.fullmatch(r"&?(?:\d+|-)", t) for op, t in s.redirs):
            return False
        if s.parent is None and (s.groups or s.sep not in ("", ";", "\n", "&", "&&", "||", "|", "|&", None)):
            return False
        k = min((w.index(x) for x in ("set", "shopt") if x in w), default=len(w))
        end, run_time = w.index("--", k) if "--" in w[k:] else len(w), s.var_words | s.subst_words | s.glob_words
        if any(i in run_time or re.match(r"[-+]\w*[akx]", w[i]) for i in range(k + 1, end)):
            return False  # every name may be exported, or each command printed
        if s.sep in ("|", "|&"):
            p = w[0] if w else ""
            sorts = p == "sort" and no_write(p, w[1:]) and not any(x in y for y in w for x in ("$", "`", "{", "*", "?", "[", "--"))  # (a long option may be cut short)
            if not (p in XARGS_READS or p in PRINTERS or sorts or (p == "awk" and awk_reads(s, 0))):
                return False
    return True


def variable_uses(cmd, segs, name, only_text, follow):
    """Whether each place NAME stands in CMD is a plain assignment (FOLLOW judges the name it
    fills), or an argument of a program that only reads or prints it and whose own output nothing
    gets (ONLY_TEXT): a name of one letter or all in lower case, as a program may read others
    itself (EDITOR, PAGER)."""
    if not re.fullmatch(r"[A-Za-z]|[a-z][a-z0-9_]*", name) or re.search(r"\$[\"'\\]+" + name + r"\b", cmd):
        return False
    use, sets = re.compile(r"\$\{?" + name + r"(?!\w)"), re.compile(r"(?<![\w$-])" + name + r"\+?=")
    uses, assigned = len(use.findall(cmd)), len(sets.findall(cmd))
    if not uses:
        return False  # set for something this command does not show
    bare = re.findall(r"(?<!\w)(?:(?<!\S)(-))?" + name + r"(?!\w)", sets.sub(" ", use.sub(" ", cmd)))
    if "" in bare or (bare and ARITHMETIC.search(cmd)):
        return False  # ((B)), read B, for B in, a[B]; (grep -B is an option)
    for s in segs:
        w, pi = s.words, program_index(s.words)
        here = sum(len(use.findall(x)) for x in w)
        assigned -= sum(1 for x in w if sets.match(x)) if pi >= len(w) else 0
        if not here:
            continue
        if pi >= len(w):  # F=$D/x: F holds it now
            if all(not use.search(x) or (ASSIGN.match(x) and PATH_VALUE.fullmatch(x.split("=", 1)[1]) and s.parent is None and follow(re.match(r"\w+", x)[0])) for x in w):
                uses -= here
            continue
        ei = pi + 2 if w[pi] == "timeout" else pi
        rest = w[ei + 1 :]
        reads = w[ei : ei + 1] and (w[ei] in XARGS_READS or w[ei] == "strings" or (w[ei] == "[" and len(rest) == 3 and re.fullmatch(r"-[defhLnrsxz]", rest[0]) and rest[2] == "]"))
        if reads and only_text(s) and not any(use.search(x) for x in w[: ei + 1]):
            uses -= here
    return uses == 0 and assigned == 0


@spotted
def analyze(cmd, ctx, depth=0, start=None, env=None, real=True, rdepth=0):
    """Every finding for Bash command CMD, into ctx.findings. START: the folders
    it may stand in (the call's cwd at the top); ENV: the variables an outer
    command set. REAL: CMD is a command something runs (the call itself, code a
    shell or wrapper is given), not a word read as one only to over-approximate."""
    start = list(start or [ctx.cwd])
    env = dict(env or {})
    if real and rdepth > 6:
        ctx.deny("malformed", "the command nests shells more than six deep, too deep to read.", SPLIT, SCRIPT)
        return
    if depth > 12:
        scan_flat(cmd, ctx)  # a word read as a command only to over-approximate
        return
    if depth == 0:
        ctx.renames = bool(re.search(r"\bPATH\+?=|\balias\b|\bhash\s+-\w*p|\benable\b|\bBASH_ENV\b", cmd))
        ctx.posix = bool(re.search(r"(^|[\s;&|({'\"`/])(da|a)?sh\b", cmd))
        ctx.sources = bool(re.search(r"(^|[\s;&|({'\"`])(source|\.)\s|\bBASH_ENV\b|--(rcfile|init-file)\b", cmd))
    lx = Lexer(cmd, arith=not ctx.posix)
    segs = shellpath.keep(lx.run())  # the walk reads what the dropped commands carried
    check_kills(cmd, ctx)  # at every level: bash -c 'pkill claude', os.system("pkill tmux")
    stdin_progs = r"((ba|da|z|k|rba)?sh|source|\.|python[0-9.]*|node|perl|ruby|ed|ex)"
    if real and (
        re.search(r"(^|[\s;&|(])" + stdin_progs + r"(\s+[^|;&\n<]*)?\s*<\s*<\(", cmd)
        or re.search(r"\|&?\s*[({][({\s]*" + stdin_progs + r"(\s+-[a-zA-Z]+)*\s*[;)}]", cmd)  # | (sh), | { bash; }
        or re.search(r">\s*>\(\s*" + stdin_progs + r"(\s+-[a-zA-Z]+)*\s*\)", cmd)  # > >(sh)
    ):
        ctx.deny(  # bash < <(base64 -d x): the lexer reads < <(..) as no plain redirect
            "malformed",
            "this has a shell or interpreter run commands it reads from a pipe or a process substitution, text the "
            "guard cannot read.",
            DIRECT,
        )
    if lx.extglob and real:  # (quoted text read only to over-approximate is no pattern bash expands)
        ctx.deny(
            "malformed",
            "this has an extglob pattern (@(..), !(..), +(..)) holding a quote, a substitution or a newline, which "
            "the guard does not read.",
            way("name-files", "Name the files, or list them with find or a plain glob."),
        )
        return
    if not lx.ok and (odd := re.search(r"\$'|\\\n|\$\{|\$\[|\\x[0-9A-Fa-f]|\\[0-7]{3}", cmd)):
        # Unreadable as commands, and holding an expansion or escape that can
        # spell any word: no reading of it is safe.
        ctx.deny(
            "malformed",
            "this command cannot be split into commands (an open quote, a case inside $(...), a $[...] holding more "
            "than plain arithmetic, a $ or a name that goes on in the next line), and it holds a $'...', ${...}, $[, escape or line continuation that could spell any word.",
            SPLIT,
            SCRIPT,
            word=odd[0].strip(),
        )
        return
    if not lx.ok:
        # Ends inside a quote, substitution or heredoc: every word is code.
        segs = []
        norm = re.sub(r"\\\n", "", cmd)
        norm = re.sub(r"\$'((?:[^'\\]|\\.)*)'?", lambda m: decode_ansi(m.group(1)) or m.group(1), norm)
        # Substitutions that print their own words are folded in, as where the
        # command splits (c``laude, $(echo cl)aude), beside the text as written.
        fold = re.sub(r"`\s*(?::|true)?\s*`|\$\(\s*(?::|true)?\s*\)", "", norm)
        fold = re.sub(r"`\s*(?:echo|printf)\s+([^`;|&()]*?)\s*`|\$\(\s*(?:echo|printf)\s+([^`;|&()]*?)\s*\)", lambda m: m.group(1) or m.group(2) or "", fold)
        held = re.sub(r"\$\([^()`]*\)|`[^`]*`", "$_", norm)  # (a substitution kept as the built word it is: sed 1d "$(printf -- -i)" f)
        for piece in re.split(r"[;&|()\n`]+|\$\(", re.sub(r"['\"\\]", "", norm + "\n" + fold + "\n" + held)):
            sg = Seg()
            # (a redirect's target is a write wherever it stands: echo x > ~/.gitconfig)
            sg.redirs = [(op, t) for op, t in re.findall(r"(?<![<>])(>>|>\||<>|>)\s*([^\s<>&]+)", piece)]
            sg.words = re.sub(r"[0-9&]?(?:>>|>\||<>|>)\s*[^\s<>&]+", " ", piece).split()
            for k, w in enumerate(sg.words):  # (quotes are gone: a glob, and a word built from $ or `)
                if re.search(r"[*?[{]", w):
                    sg.glob_words.add(k)
                if "$" in w or "`" in w:
                    sg.var_words.add(k)
                    sg.split_words.add(k)
                    sg.plain_words.add(k)
                    sg.late_words.add(k)
            segs.append(sg)
        runner = True
    else:
        progs = [(s.words, program_index(s.words)) for s in segs if s.words]
        # (bash -n FILE runs nothing, so beside programs that only read, the text is no command)
        reads = all(i < len(w) and (parse_only(w, i) or w[i] in XARGS_READS) for w, i in progs)
        runner = not reads and any(base(w[i]) in RUNNERS for w, i in progs if i < len(w))
    texty = {}

    def text_ok(seg):
        """Whether SEG's quoted parts and heredoc bodies are only text."""
        if id(seg) in texty:
            return texty[id(seg)]
        pi = program_index(seg.words)
        here_s, env_s = where.get(id(seg), start), walked.env_at.get(id(seg), env)  # (check_sed's own key)
        ok = not runner and kind_of(seg, pi, ctx, here_s, env_s) == "no-exec"  # a confused lexer set runner
        if ok and seg.words[pi:] and base(seg.words[pi]) in ("awk", "gawk", "mawk"):  # it may print any word it is given
            ok = printed_stays(seg)
        if ok and seg.parent is not None:
            psg, idx = seg.parent
            if idx == -1:  # in a redirect target or a heredoc body: text if its owner's are
                ok = text_ok(psg)
            else:
                # An argument's output is text; an assignment's value is not
                # (X=$(echo claude); $X). A program's name is no text: its
                # segment runs it, so text_ok(psg) is already False.
                # (F=$(readlink -f X) prints a path, which only what reads $F may get)
                word = psg.words[idx] if idx < len(psg.words) else ""
                name = ASSIGN.match(word) and re.match(r"\w+", word)[0]
                ok = text_ok(psg) and (not name or (seg.words[pi:] and (base(seg.words[pi]) in LOOK_UPS or seg.words[pi : pi + 2] == ["command", "-v"]) and only_read(name)))
        texty[id(seg)] = ok
        return ok

    held_names = {}

    def whole_stays():
        """Whether the call itself types this command, and the whole of it only looks (prints_stay):
        asked before any word of it is left out of what counts."""
        if "" not in held_names:
            held_names[""] = depth == 0 and prints_stay(cmd, segs)
        return held_names[""]

    def printed_stays(seg):
        """Whether what SEG prints stays on the terminal: it stands at the top of the command, not
        in a $( ) whose output another word takes."""
        return seg.parent is None and whole_stays()

    def only_text(seg):
        """Whether nothing runs SEG's words, neither its program nor whatever gets its output nor
        bash itself (${x:-$(git push)}): the one test for a rule that leaves a word of SEG out of
        what counts."""
        return printed_stays(seg) and text_ok(seg) and not any(re.search(r"[(`]", seg.words[i]) for i in seg.var_words if i < len(seg.words))

    def only_read(name):
        """Whether NAME, set by this command, is only an argument of programs that read or print
        (variable_uses), so nothing runs its value."""
        if name not in held_names:
            # (False while it is worked out: a name set from itself. Each name reads the whole command, so few are)
            held_names[name] = False
            held_names[name] = len(held_names) < 20 and variable_uses(cmd, segs, name, only_text, only_read)
        return held_names[name]

    # The folders each command may stand in (shellpath.walk: cd, pushd and popd
    # in order, a ( ) subshell or $(...) apart); git -C moves git's own.
    def git_where(s, pi, here_cur, env_now):
        if base(s.words[pi]) == "git":
            return [b for b in git_bases(s.words[pi + 1 :], s.words[:pi], here_cur, ctx, env_now) if b != UNKNOWN_DIR] or here_cur
        return None

    # git's shared config and refs are judged by a more careful walk: a cd that may fail, or
    # into a folder that may be a copy of a worktree, leaves the folder before it possible.
    shellpath.walk(segs, folders_of(start + ctx.careful, ctx) if depth else start, ctx.home, env, dict(ctx.filled), hook=git_where, git_sub=git_sub, careful=True)
    for s in segs:
        s.careful = s.before_c
    walked = shellpath.walk(segs, start, ctx.home, env, ctx.filled, hook=git_where, git_sub=git_sub)
    where, shell, env, seen = walked.where, walked.shell, walked.env, walked.seen
    if depth == 0:  # the command's own shell: a quoted value or a child shell defines none here
        ctx.text = re.sub(r"\\\n|[\"'\\]", "", cmd)
        ctx.ifs = sets_ifs(cmd)
        ctx.functions |= defined_functions(lx.segs)
        for m in OPTION_SET.finditer(cmd):  # (one in a quoted text too, which is read later)
            ctx.sets.setdefault(m[1], [UNREAD])
    collect_sets(ctx, segs, where, real and not lx.ok, real)
    ctx.option_file = ctx.option_file or OPTION_FILE.search(cmd) is not None
    for rule, why in walked.notes:
        ctx.deny(rule, why, NAME_FOLDER)
    # A function body or a trap runs when it is called or fires, after any move
    # later in the command: judged from every folder the command may stand in.
    for sid, folders in walked.anywhere.items():
        where[sid] = shell[sid] = folders_of(where.get(sid, []) + folders, ctx)
    ctx.oldpwd = list(dict.fromkeys((ctx.oldpwd if depth else []) + walked.oldpwd))
    for k, v in walked.maybe.items():
        ctx.maybe[k] = list(dict.fromkeys(ctx.maybe.get(k, []) + v))[:16]
    if walked.too_many:
        ctx.deny("malformed", f"this command can stand in more than {MAX_DIRS} folders, too many to check.", SPLIT)
    ctx.seen = list(dict.fromkeys(ctx.seen + seen))
    if depth == 0:  # the whole command's words: a nested read (a value, a substitution) keeps them
        ctx.all_words = [w for sg in segs for w in sg.words + [t for _, t in sg.redirs] if not w.startswith("-")]
        ctx.touched = touched(cmd)
    ctx.env_names |= env_names(segs)  # a nested shell's settings count for the git it runs
    if depth == 0:  # NAME=VALUE anywhere in the text: an outer prefix reaches the git it runs
        found = collections.Counter(GIT_SETTING.findall(cmd))
        for s in segs if found else ():  # (grep 'HOME=' f: text it only looks for, as it stands in the command)
            pi = program_index(s.words)
            if pi < len(s.words) and s.words[pi] in SEARCHES and only_text(s):
                # (as the command itself writes them: GIT_DIR\= is not found there, and a $( ) beside them has its own)
                names, typed = [x for w in s.words[pi + 1 :] for x in GIT_SETTING.findall(w)], (s.source or "")[s.start : s.stop]
                found -= collections.Counter(names if names == GIT_SETTING.findall(typed) and not re.search(r"\$\(|`", typed) else ())
        ctx.env_names |= set(found)
    names = protected_names(segs, ctx, where, env, shell, walked.env_at)
    if depth == 0 or real:  # at every level a shell runs (bash -c, a heredoc bash reads)
        check_bash_needs_you(cmd, ctx, segs, where, env, lx.ok, shell)

    around, tests = ctx.spot, operands(segs, ctx) if lx.ok else ()
    for s in segs:
        ctx.spot = (around, s)
        pi = program_index(s.words)
        words = s.words
        free = text_ok(s)
        ei = effective_index(words, pi) if pi < len(words) else pi
        free = free or (pi < len(words) and powershell_reads(base(words[ei]), words[ei + 1 :]))
        here = where.get(id(s), start)
        ctx.at, ctx.careful = here, s.careful or here
        env_s = walked.env_at.get(id(s), env)  # the variables the command knows here
        # A value assigned can run later (GIT_EDITOR=claude; X='tmux send ..'; $X),
        # and so can an option's value given to a program that runs things.
        posix, ctx.posix = ctx.posix, True  # (git, a pager and an editor's variable run sh)
        for k, w in enumerate(words):
            # (fleet guard misfire ID "D=..; git -C $D": a report's text, whatever it starts with)
            if (ASSIGN.match(w) and not (free and k > pi and base(words[pi]) == "fleet")) or (not free and "=" in w):
                val = w.split("=", 1)[1]
                val = val[1:] if val.startswith("!") else val  # git -c alias.x='!cmd' runs cmd
                if ASSIGN.match(w) and PATH_VALUE.fullmatch(val) and only_read(re.match(r"\w+", w)[0]):
                    continue
                if val.strip() and not is_data(val, ctx.home):
                    value, ctx.value = ctx.value, True
                    analyze(val, ctx, depth + 1, here, env_s, real=False)
                    ctx.value = value
                    ctx.at, ctx.careful = here, s.careful or here
        ctx.posix = posix
        if not free:
            built = [v for k in s.subst_words if k < len(words) for v in fold_word(segs, s, k)]
            check_tray(words + built, ctx)
            check_wsl(words + built, ctx)
            check_claude(words, ctx, env_s)
            if built:
                check_claude(built, ctx, env_s)
            # An option's attached value can name the program it runs (git grep -Oclaude).
            check_claude([w[k:] for w in words[pi + 1 :] if re.fullmatch(r"-[A-Za-z].+", w) for k in range(2, len(w))], ctx, env_s)
            check_tmux(s, pi, ctx, real)
            if real:
                check_named_program(words, pi, ctx, env_s, id(s) in tests)
                check_pattern_program(s, pi, ctx)
            texts = [w for w in words[pi + 1 :] + [t for _, t in s.redirs] if re.search(r"[\s;&|()<>$`'\"\\]", w)]
            texts = [t for t in dict.fromkeys(texts + s.bodies) if t.strip() and t.strip() != cmd.strip() and not is_data(t, ctx.home)]
            # Code an interpreter runs, wherever the interpreter stands (behind
            # xargs, find -exec, watch, tmux new-window, any wrapper): the code check.
            langs = {base(x) for x in words if CODE.match(base(x))}
            held, posix = ctx.held, ctx.posix
            if langs:
                ctx.posix = True  # (os.system runs sh)
                ctx.held = True  # (check_heavy reads what the shell runs, not an interpreter's strings)
                for text in texts:
                    check_code(text, ctx, here, depth, env_s, langs)
                    ctx.at, ctx.careful = here, s.careful or here
                ctx.held, ctx.posix = held, posix
            if not CODE.match(effective_program(words, pi)):
                # Each word's value may itself be a command (bash -c 'cl'\''aude'),
                # and so may a heredoc's body (bash <<EOF).
                # Code that something runs: a shell's -c CODE, eval's and ssh's
                # words, a heredoc a shell reads. Any other word is read as a
                # command only to over-approximate (real=False).
                ep, code, fed, found = run_code(s, pi)
                whole = ep in ("ssh", "su", "wsl", "wsl.exe", "at", "batch")
                texts += [w for w in dict.fromkeys([*code, *fed]) if w not in texts and re.search(r"[\s;&|()<>$`'\"\\*?[{]", w)]
                ctx.held = held or (pi < len(words) and takes_slot(words, pi))
                script, ctx.script = ctx.script, ctx.script or ep == "sed" or (ep == "watch" and any("sed" in t for t in texts))
                for text in texts:
                    real_text = text in code or text in fed or whole or (text in s.bodies and (ep in RUNNERS or found))
                    ctx.posix = posix or ((real_text or not free) and ep not in ("bash", "zsh", "eval"))  # (watch, at and tmux run sh)
                    analyze(text, ctx, depth + 1, here, env_s, real=real_text, rdepth=rdepth + 1 if real_text else rdepth)
                    ctx.at, ctx.careful = here, s.careful or here
                ctx.script, ctx.posix = script, posix
                ctx.held = held
        # Every position that names git or a program that writes is checked, as
        # check_claude scans every word: a wrapper the guard does not list
        # (xargs, flock, sudo) cannot hide the program it runs.
        check_protected(s, pi, ctx, names, here, env_s, real, shell.get(id(s), here), id(s) in tests, depth == 0 and not s.groups)
        if real:  # a command that runs, not a word read as one to over-approximate
            check_stdin_shell(s, pi, ctx, segs, env_s)
            if lx.ok:
                check_heavy(s, pi, ctx, here, env_s, shell.get(id(s), here), None if depth else segs)
    ctx.spot = around
    if depth == 0:
        ctx.at = None
        check_pr_polls(cmd, ctx)
        if ctx.heavy:
            deny_heavy(ctx)


def find_exec_end(words, k):
    """Where the find -exec command at word K ends: its ; or a + right
    after {} (a + elsewhere is a word of the command)."""
    return next((j for j in range(k + 1, len(words)) if words[j] == ";" or (words[j] == "+" and words[j - 1] == "{}")), len(words))


def wrapper_reach(words, pi, ei, stop):
    """The last word a program behind wrappers at PI (EI the program the guard
    found) may stand at: past EI by at most one word per option or wrapper
    word, each a value the guard may have read as a flag (exec -a NAME)."""
    if any(base(words[i]) in shellpath.PARTIAL_WRAPPERS for i in range(pi, min(ei + 1, stop))):
        return stop - 1  # (uv run --color always sed: a wrapper whose options the guard cannot list)
    return min(stop - 1, ei + sum(1 for i in range(pi, min(ei, stop)) if words[i].startswith("-") or base(words[i]) in shellpath.WRAPPERS))


def wrapped_seds(words, pi, ei, stop):
    """The sed words where a program behind wrappers at PI (EI the program
    the guard found, STOP the end) may stand: before EI (command -p sed:
    -p read as taking a value), or past it by at most one word per option
    or wrapper word, each a value the guard may have read as a flag or
    missed (exec -a NAME, flock -w N, taskset MASK), through a further
    wrapper there too."""
    reach = wrapper_reach(words, pi, ei, stop)
    ks = {k for k in range(pi + 1, reach + 1) if base(words[k]) == "sed"}
    for j in (j for j in range(ei + 1, reach + 1) if base(words[j]) in shellpath.WRAPPERS):
        e = effective_index(words[:stop], j)
        if e < stop and base(words[e]) == "sed":
            ks.add(e)
    return ks


def check_sed(s, k, ctx, env, end=None, fed=None, sure=False, strict=True):
    """The sed at word K of S (its words up to END): its e command and s///e
    flag run text as a shell command, and a script from stdin, a /dev or
    /proc file or a process substitution is text the guard cannot see, as is
    a script it cannot read (STRICT; off, a word sed that may be another
    program's text: e, stdin, a built script and a built option word are
    judged). FED: the program (xargs, find) whose input may give this sed its script, and the
    replace string that puts it in a word."""
    words = s.words[:end]
    r = sed_read(ctx, s, k, env, ctx.at, end)
    prog, token = fed or (None, None)
    # Words xargs or find puts in (its input, a found file's name) may be
    # options unless they come after a --: xargs appends them at the end;
    # with -I, and for find, they go where the token is.
    dd = r.ended
    if not prog:
        from_input = False
    elif token:
        # (SURE: find's paths, never an option; a script {} still is input.)
        from_input = any(token in words[i] for i in r.scripts | (set() if sure else set(range(k + 1, min(dd + 1, len(words))))))  # (-I-- fills sed's own --)
    else:
        from_input = dd == len(words)
    why = (
        "runs text as a shell command (its e command or s///e flag), text the guard cannot read" if r.e
        else f"may take an option or its script from {prog}'s input: " + (
            "end sed's own words with -- (xargs sed -i 's/a/b/' --)" if prog == "xargs"
            else "keep {} out of sed's script and after a -- (find . -exec sed -i 's/a/b/' -- {} +)"
        ) if from_input
        else f"is one the guard cannot read: {r.why}" if r.bad and (strict or any(i in s.var_words for i in r.scripts))
        else f"has a word the guard cannot read: {r.built}" if r.built
        else "is read from stdin, a /dev or /proc file or a process substitution, text the guard cannot read" if r.stdin
        else ""
    )  # fmt: skip
    # An -i suffix with * or / names each backup after its file: one from
    # xargs's or find's input, or a word bash builds, is a path the guard cannot judge.
    moved = any("*" in x or "/" in x or (prog == "find" and "{}" in x) for x in r.suffixes)  # (find puts ./path in a {})
    if not why and moved and (prog or any(i in s.var_words for i in r.operands)):
        why = f"renames its files to backups named after {'its input' if prog else 'a word bash builds'} (-i with * or /), a path the guard cannot judge"
    if why:
        writes = r.inplace or any(">" in op and t != "/dev/null" for op, t in s.redirs)
        own = s.words[next((i for i, w in enumerate(s.words) if base(w) == "sed"), 0) :]
        reads = has_opt(own, ("-n", "--quiet", "--silent"))
        box = [] if writes or prog or not r.expanded or r.built else [sandbox_way(s, k, end, r.scripts & s.split_words)]
        ctx.deny("malformed", f"this sed script {why}.", *box, *([EDIT] if writes else [READ_LINES] if reads else []), SCRIPT, word="sed")


def sandbox_way(s, k, end, split):
    """The way that runs the sed at K of S with --sandbox: sed refuses an e, r or w itself, so
    the guard need not read the script. SPLIT: bash splits the script, so a word of it may be -i."""
    lead = "Put --sandbox right after sed, which then refuses a script that runs or writes anything"
    if split:
        return way("sandbox", lead.replace("Put ", "Put the whole script in double quotes and put ") + ".")
    words = [typed(s, i) for i in range(k + 1, len(s.words) if end is None else end) if i not in s.herestrings]
    cmd = "" if None in words else " ".join(["sed --sandbox", *words])
    return way("sandbox", lead, cmd) if 0 < len(cmd) <= 200 and "`" not in cmd and "\n" not in cmd else way("sandbox", lead + ".")


def check_stdin_shell(s, pi, ctx, segs=(), env=None, nested=False):
    """A shell that reads its commands from a pipe, a here-string built at run
    time, /dev/stdin or a process substitution (printf .. | sh, base64 -d | sh,
    bash <(curl ..)): text the guard cannot read, so refused. A heredoc's body
    and a literal here-string are read as the code they are."""
    words = s.words
    if pi >= len(words):
        return
    ei = effective_index(words, pi)
    prog = base(words[ei])
    # A program another launches (find -exec sh, xargs parallel, env -S 'bash -s')
    # reads the same stdin, here-string and heredoc: the same rules, over its words.
    subs = launched_segs(s, pi, ei)
    ctx.launched = (getattr(ctx, "launched", 0) if nested else 0) + len(subs)  # (one budget down a nest: find -exec find ..)
    if len(subs) > 16 or ctx.launched > 32:
        ctx.deny("malformed", "this nests more launchers than the guard reads (find -exec, xargs, env -S).", SCRIPT)
        return
    for sub, k in subs:
        check_stdin_shell(sub, k, ctx, segs, env, nested=True)
    data = prog == "parallel" and parallel_inputs_data(words, ei)
    if prog == "parallel" and (
        any("{=" in w for w in words[ei + 1 : parallel_end(words, ei)])
        or any(long_prefix(w, ("rpl", "parens", "plus", "profile")) or re.match(r"-[^-]*J", w) for w in words[ei + 1 : parallel_options_end(words, ei)])
        or parallel_env_set(ctx, segs)
    ):  # fmt: skip
        ctx.deny(
            "malformed",
            "this has parallel run Perl from a {= =} replacement string (or --rpl, --parens, --plus, a -J profile, or "
            "options set in PARALLEL or PARALLEL_HOME), code the guard cannot read.",
            way("run", "Use only {}, {.} or {/} as the replacement string."),
            SCRIPT,
        )
        return
    if prog == "parallel":
        # Each word may be code unless parallel hands its inputs over as data.
        end = next((k for k in range(ei + 1, len(words)) if words[k].startswith(":::")), len(words))
        if any(re.search(r"(^|[\s;&|(=`/])sed($|[\s;&|)`])", re.sub(r"[\"'\\]", "", w)) for w in words[ei + 1 : end if data else len(words)]):
            # parallel runs its command string with its input as words: refused.
            ctx.deny(
                "malformed",
                "this has parallel run sed with words from its input (:::, {}), text the guard cannot read.",
                EDIT,
                SCRIPT,
            )
            return
    # (input text the guard cannot read: a pipe, or a here-string bash builds)
    # (xargs unquotes its input by its own rules: a literal here-string or heredoc is not read as it reads it)
    unread_input = s.sep in ("|", "|&") or 0 <= s.herestring < len(words) or bool(s.bodies)
    argv = [w for j, w in enumerate(words) if j <= ei or j not in s.herestrings]  # (a here-string feeds stdin, no argument)
    if unread_input and ((prog == "parallel" and not data) or (prog == "xargs" and xargs_runs_input(argv, ei))):
        # printf .. | parallel eval, | xargs nice: the pipe's text is code
        ctx.deny("malformed", f"this has {prog} run commands it reads from a pipe, text the guard cannot read.", DIRECT)
        return
    if prog in ("xargs", "find"):
        # The sed xargs or find -exec runs (behind a wrapper too), judged as
        # one the shell runs, with the input rules (check_sed's FED).
        runs, token = xargs_program(words, ei) if prog == "xargs" else (None, "{}")
        starts = [k for k in launch_starts(words, ei) if k is not None]
        for k in starts:
            k = effective_index(words, k)
            if base(words[k]) == "sed":
                end = len(words) if prog == "xargs" else find_exec_end(words, k)
                # find's {} is a found path, never an option (find reads a start
                # path starting with - as its expression), save -files0-from's names.
                sure = prog == "find" and not any(x.startswith("-files0-from") for x in words[ei + 1 : k]) and not find_built_option(s, ei, k)
                check_sed(s, k, ctx, env, end, fed=(prog, token), sure=sure)
        # Where the guard cannot tell the program (xargs's unknown, or a built
        # word before it: xargs nice "$Y" sed, find -exec "$W" sed): each later
        # word sed in that command is judged.
        judged = {effective_index(words, k) for k in starts}
        heads = starts if prog == "find" else [runs if runs is not None else ei + 1]
        for k0 in heads:
            stop = find_exec_end(words, k0) if prog == "find" else len(words)
            eff = effective_index(words[:stop], k0)
            # Another launcher (find -exec xargs sed, xargs find -exec sed): the
            # sed it runs, judged here by this launcher's rule (find's {} as a
            # script, xargs's appended input) and by the inner one's in its own
            # pass (launched_segs): find 1e -exec xargs sed -- {} runs 1e.
            inner = base(words[eff]) if eff < stop else ""
            nested = launched(words[:stop], eff) if inner in ("xargs", "find") else []
            last = max([k for k in nested if k is not None], default=eff)  # (through the inner program)
            loose = (prog == "xargs" and runs is None) or inner == "parallel" or None in nested or any(
                i in s.var_words or i in s.glob_words for i in range(k0, min(last + 1, stop))
            )  # fmt: skip
            wrapper = any(base(words[i]) in shellpath.WRAPPERS for i in range(k0, min(eff + 1, stop)))
            ks = range(k0, stop) if loose else nested or (wrapped_seds(words, k0, eff, stop) if wrapper else ())
            for k in ks:
                if base(words[k]) == "sed" and k not in judged:
                    check_sed(s, k, ctx, env, stop, fed=(prog, token))
    if prog == "sed" and base(words[pi]) == "command" and words[pi + 1 : pi + 2] in (["-v"], ["-V"]):
        return  # command -v sed: it names sed, runs nothing
    if prog == "sed":
        check_sed(s, ei, ctx, env)
        return
    # A wrapper given a word bash builds (nice "$Y" sed ..): the guard cannot
    # tell where the program starts, so each later word sed is judged; behind
    # a wrapper whose options it may misread (exec -a NAME, flock -w N,
    # command -p), a sed where the program may stand is (wrapped_seds).
    built = any(i in s.var_words or i in s.glob_words for i in range(pi, min(ei + 1, len(words))))
    wrapped = any(base(words[i]) in shellpath.WRAPPERS for i in range(pi, min(ei + 1, len(words))))
    if built or wrapped:
        ks = [k for k in range(pi + 1, len(words)) if base(words[k]) == "sed"] if built else sorted(wrapped_seds(words, pi, ei, len(words)))
        for k in ks:
            check_sed(s, k, ctx, env, strict=built)
    if (prog in ("ed", "ex") or (prog in ("make", "gmake") and any(x in ("-f-", "--file=-") or (x in ("-f", "--file") and words[k + 1 : k + 2] == ["-"]) for k, x in enumerate(words)))) and (
        s.sep in ("|", "|&") or any(op == "<<<" for op, _ in s.redirs) or s.herestring >= 0 or prog in ("make", "gmake")
    ):
        ctx.deny(
            "malformed",
            f"this has {prog} run commands it reads from stdin (ed's !, a makefile's recipes), text the guard cannot read.",
            SCRIPT,
        )
        return
    if CODE.match(prog) and s.sep in ("|", "|&"):
        # An interpreter reading its code from the pipe (cat <<EOF | python3,
        # echo '..' | node): no script, no -c/-e/-m, nothing but options or -.
        rest = words[ei + 1 :]
        if not any(x in ("-c", "-e", "-E", "-r", "-m", "--eval", "-p", "--print", "-n") or not x.startswith("-") for x in rest if x != "-"):
            ctx.deny(
                "malformed",
                f"this has {base(words[ei])} run code it reads from a pipe, text the guard cannot read.",
                way("run", "Pass the code with -c or a heredoc (python3 - <<'EOF'), or write it to a file with the Write tool and run that."),
            )
        return
    if (base(words[ei]) not in ("bash", "sh", "dash", "zsh", "ksh", "rbash", "source", ".") and not shellish(words[ei])) or any(
        x == "-c" or re.fullmatch(r"-[a-zA-Z]*[cn][a-zA-Z]*", x) for x in words[ei + 1 :]
    ):  # -c: its code is read as a command; -n: it only parses
        return
    ri = run_file_index(words, pi)
    script = words[ri] if ri is not None else None
    piped = s.sep in ("|", "|&") and script is None
    # (a script path built by $(..) names a file: bash "$(git rev-parse --show-toplevel)/x.sh")
    unread = script is not None and bool(re.match(r"/dev/(stdin|fd/)|/proc/self/fd/", script))
    # bash <<< "$X": the here-string is an ordinary word here; bash <(curl ..):
    # a substitution with no script word before it.
    hw = words[s.herestring] if 0 <= s.herestring < len(words) else ""
    built = (s.herestring == ri or script is None) and ("$" in hw or "`" in hw)
    fed = script is None and (any(sg.parent is not None and sg.parent[0] is s for sg in segs) or any(op == "<" and t.startswith("(") for op, t in s.redirs))
    if piped or unread or built or fed:
        ctx.deny(
            "malformed",
            "this has a shell run commands it reads from a pipe, a here-string built at run time, /dev/stdin or a "
            "process substitution, text the guard cannot read.",
            DIRECT,
        )


def own_server(sockets):
    """Whether the -L values SOCKETS name a tmux server of the caller's own:
    at least one, each a plain name, none the fleet's."""
    return bool(sockets) and all(re.fullmatch(r"[A-Za-z0-9_.-]+", v) and v != FLEET_SOCKET for v in sockets)


def scan_flat(text, ctx):
    """What can be read from TEXT without splitting it into commands: a claude
    or tmux word followed by what would make it a refusal."""
    words = [w for w in re.split(r"[\s;&|()<>`'\"\\]+", text) if w]
    check_claude(words, ctx)
    socks = [words[i + 1] for i, w in enumerate(words[:-1]) if w == "-L"] + [w[2:] for w in words if w.startswith("-L") and len(w) > 2]
    if any(base(w) == "tmux" for w in words) and any(w in TMUX_SEND_WORDS for w in words) and (not own_server(socks) or "-S" in words):
        ctx.deny("send", "this holds `tmux` and a command that types into a pane, nested too deeply to read which server it reaches.", own_tmux(), message())




# A file write in another language's code.
WRITES = re.compile(
    r"""open\([^\n]*?,\s*["'][rwax+bt]*[wax+]|write_(text|bytes)|\.write\(|os\.(remove|unlink|rename|replace|chmod|truncate|"""
    r"""symlink|link|makedirs|mkdir)|shutil\.|\bunlink\b|truncate|symlink|\.touch\(|rmtree|writeFile|appendFile|"""
    r"""fs\.(rm|unlink|rename|write|symlink|copy)|print\s*>|>>?\s*["']|File\.(delete|write|open|rename|symlink)|"""
    r"""FileUtils|\bopen\s*\(?\s*\w*\s*,?\s*["']\+?[>]"""
)
# A process start in another language's code, in call shape: the name, then
# a ( or a quoted string (perl and ruby call system "cmd" without one).
SPAWN = re.compile(r"""\b(subprocess\.\w+|Popen|os\.(system|exec\w*|spawn\w*|popen)|child_process|execSync|execFile|spawnSync|spawn|system|exec|qx|IO\.popen|Open3\.\w+|pty\.spawn)\s*(?=[("']|qw\b)""")
# subprocess's functions by another name (import subprocess as s; from
# subprocess import run): counted only in code that imports subprocess.
SPAWN_ALIAS = re.compile(r"""\b(\w+\.)?(run|call|check_call|check_output|getoutput|getstatusoutput)\s*(?=\()""")


def spawns(text):
    """The process starts in code TEXT, as matches: SPAWN's; subprocess's
    functions under an alias when the code imports subprocess; and any name
    the code binds to a process start (import subprocess as s, from subprocess
    import run as r, f = subprocess.run, asyncio's create_subprocess_*, sh)."""
    out = list(SPAWN.finditer(text))
    if re.search(r"\bsubprocess\b", text):
        out += list(SPAWN_ALIAS.finditer(text))
    names = re.findall(r"\bimport\s+(?:subprocess|sh|pty)\s+as\s+(\w+)", text)
    for imp in re.findall(r"\bfrom\s+(?:subprocess|os|asyncio|pty|sh)\s+import\s+([^\n;]+)", text):
        names += [p.split(" as ")[-1].strip(" ()") for p in imp.split(",")]
    names += re.findall(r"\b(\w+)\s*=\s*(?:subprocess|os|asyncio|pty)\.\w+\s*(?:$|[\n;])", text)
    pat = r"\b(create_subprocess_exec|create_subprocess_shell|posix_spawnp?|sh\.\w+"
    pat += "".join("|" + re.escape(n) for n in names if re.fullmatch(r"\w+", n)) + r")\s*(?=\()"
    for m in re.finditer(pat, text):
        if not re.match(r"\s*import\b", text[max(0, m.start() - 40) : m.start()][-8:]):
            out.append(m)
    return sorted(out, key=lambda m: m.start())


# Programs that change files: code that starts one with a string naming a
# protected path, in any order or call, is judged as that write.
SPAWN_WRITERS = {"rm", "rmdir", "mv", "cp", "ln", "chmod", "chown", "rsync", "tar", "unzip", "dd", "truncate",
                 "shred", "install", "tee", "sed", "git", "patch", "cpio", "unlink", "touch", "mkdir"}  # fmt: skip
# Programs whose operands name files they create or change.
DEST_WRITERS = {"cp", "mv", "install", "ln", "tee", "touch", "mkdir", "truncate", "rsync", "dd", "link", "sponge", "sort"}
# Each language's ways of setting a variable for itself and what it starts.
ENV_SET = re.compile(r"\benv\s*[=:]|environ|putenv|setenv|\$ENV\s*\{|%ENV|\bENV\s*[\[.]|process\.env|Deno\.env")


# Calls that only read (any language): code naming a protected path with any
# other call, or a write mode, is judged as writing it.
READ_CALLS = set("""
open read readline readlines read_text read_bytes print printf say len load loads dumps json Path PurePath
exists is_file is_dir is_symlink glob rglob iterdir stat lstat listdir scandir walk join basename dirname abspath
realpath resolve expanduser expandvars relpath normpath split splitext splitlines strip lstrip rstrip startswith
endswith format sorted sort enumerate range str int float bool list dict set tuple sum max min any all items keys
values get append extend insert pop update sub subn search match findall finditer compile fullmatch group groups
lower upper count index find encode decode isinstance hasattr getattr type repr zip map filter reversed round abs
hex ord chr exit require readFileSync readdirSync existsSync statSync lstatSync log parse stringify toString slice
substring trim includes indexOf forEach push entries sha256 md5 sha1 hexdigest digest getenv getcwd cwd home now
time strftime perf_counter date datetime timedelta Counter defaultdict OrderedDict deque reader DictReader next
iter chain product groupby Decimal sqrt floor ceil mean median stdev chomp die warn defined scalar sprintf substr
lc uc reverse opendir readdir closedir close fromisoformat isoformat total_seconds most_common setdefault
safe_load getsize getmtime getctime isfile isdir islink samefile fspath as_posix relative_to with_suffix with_name
""".split())
PYTHON_WORDS = frozenset(keyword.kwlist)
# A file opened to write: a mode with w, a, x or + where open takes its mode
# (open(p, "at+"), open(p, mode="w"), Path.open("a")), or perl's open(F, ">..").
WRITE_MODE = re.compile(
    r"""\bopen\s*\((?:[^()]|\([^()]*\))*?,\s*(?:mode\s*=\s*)?["'][rbtU]*[wax+][rwaxbtU+]*["']"""
    r"""|\.open\(\s*(?:mode\s*=\s*)?["'][rbtU]*[wax+][rwaxbtU+]*["']|\bmode\s*=\s*["'][rbtU]*[wax+][rwaxbtU+]*["']"""
    r"""|\bopen\s*\(\s*(my\s+)?\$?\w+\s*,\s*["']?[>+]"""
)


def code_reads_only(text, langs=()):
    """Whether code TEXT calls nothing but READ_CALLS, and opens no file for
    writing."""
    calls = {c.rsplit(".", 1)[-1] for c in re.findall(r"([A-Za-z_][\w.]*)\s*\(", text)}
    if is_python(langs) and not re.search(r"[)\]]\s*\(", text):
        calls -= PYTHON_WORDS  # (x in (1, 2): a keyword before a bracket calls nothing, unless the bracket is called)
    # str.replace(old, new) reads; Path.replace(target) renames: one argument.
    if len(re.findall(r"\.replace\(", text)) == len(re.findall(r"""\.replace\(\s*(["'])(?:(?!\1).)*\1\s*,""", text)):
        calls.discard("replace")
    # perl and ruby call without parentheses: rename "a", "b"; unlink $f.
    bare = re.search(r"""\b(rename|unlink|rmdir|mkdir|symlink|link|chmod|chown|truncate|utime|move|copy|system|exec|kill)\s+["'$]""", text)
    # A mode held in a name that open then takes: m = "w"; open(p, m).
    held = any(re.search(r"\bopen\s*\((?:[^()]|\([^()]*\))*,\s*(mode\s*=\s*)?" + re.escape(v) + r"\b", text)
               for v in re.findall(r"""\b(\w+)\s*=\s*["'][rbtU]*[wax+][rwaxbtU+]*["']""", text))  # fmt: skip
    return calls <= READ_CALLS and not WRITE_MODE.search(text) and not bare and not held


def code_writes(text, langs=()):
    """Whether code TEXT may write: a write call, a write mode, or any call off
    READ_CALLS (one test for every check that asks)."""
    return bool(WRITES.search(text)) or not code_reads_only(text, langs)


# Strings in code, every way the languages spell them: python's triple quotes
# (across lines), JS templates (${..} unknown), perl q qq qw qx and ruby %q %Q
# %w %W %x %i with any delimiter, and single-line '..' and "..".
PAIRS = {"{": "}", "(": ")", "[": "]", "<": ">"}


def code_strings(text, keep=False, langs=()):
    """Every string literal in code TEXT, as its text; KEEP: the code itself
    with each literal emptied instead (what the code does, not what it says)."""
    out, code, i, n = [], [], 0, len(text)
    last = 0
    while i < n:
        c = text[i]
        if text.startswith(('"""', "'''"), i):
            j = text.find(text[i : i + 3], i + 3)
            j = n if j < 0 else j
            out.append(text[i + 3 : j])
            code.append(text[last:i] + '""')
            i = last = j + 3
            continue
        # perl's q qq qw qx and ruby's %q %w %x: only in those languages, and never
        # with a delimiter other code uses after a name (q = 1, q.put(), q, q))
        quoting = ("perl" in langs and c == "q") or ("ruby" in langs and c == "%")
        m = re.match(r"(?<![\w$@%])(qq|qw|qx|q|%[qQwWxi]?)\s*([^\w\s=,;.)>:])", text[i:]) if quoting and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_")) else None
        if m and not (m.group(1) == "%" and m.group(2) not in "{([<|!/"):
            op, close = m.group(2), PAIRS.get(m.group(2), m.group(2))
            j, depth = i + m.end(), 1
            start = j
            while j < n and depth:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == close:
                    depth -= 1
                elif text[j] == op and op != close:
                    depth += 1
                j += 1
            out.append(text[start : j - 1] if depth == 0 else text[start:])
            code.append(text[last:i] + '""')
            i = last = j
            continue
        if c in "`\"'":
            j = i + 1
            while j < n and text[j] != c and (c == "`" or text[j] != "\n"):
                j += 2 if text[j] == "\\" else 1
            if j < n and text[j] == c:
                body = text[i + 1 : j]
                out.append(re.sub(r"\$\{[^}]*\}", SUBST, body) if c == "`" else body)
                code.append(text[last:i] + '""')
                i = last = j + 1
                continue
        i += 1
    return "".join(code) + text[last:] if keep else out


# A process-start function named anywhere in code, called or not.
SPAWN_MENTION = re.compile(
    r"\b(subprocess\.(Popen|run|call|check_call|check_output|getoutput|getstatusoutput)|os\.(system|popen|exec\w*|spawn\w*|posix_spawnp?)"
    r"|child_process|execSync|execFileSync|spawnSync|pty\.spawn|create_subprocess_\w+|Open3\.\w+|IO\.popen)\b"
)
# Code that loads the fleet's needs-you writer as a module.
# (import forms read in the code without its strings: an edit script holding
# ci_watch's source names no import; load calls name the module in a string.)
CI_IMPORT = re.compile(r"\bimport\s+ci_watch|\bfrom\s+ci_watch\b")
CI_LOAD = re.compile(r"""(import_module|__import__)\(\s*["']ci_watch|(run_path|spec_from_file_location|SourceFileLoader|exec\(open)\([^)]*ci_watch""")


def code_env_names(text):
    """The git-moving variables code TEXT may set (perl $ENV{X}, ruby ENV[X],
    node process.env.X, python os.environ and env=, php putenv): every such
    name the code holds, once it sets any variable at all."""
    return set(re.findall(r"\b(GIT_\w+|HOME|XDG_CONFIG_HOME)\b", text)) if ENV_SET.search(text) else set()


def spawn_args(text):
    """The argument text of each process start in TEXT: what follows
    subprocess.run(, os.system(, Popen(, spawnSync( and kin, up to its closing
    parenthesis, or a perl or ruby system "cmd" up to the statement's end."""
    out = []
    for m in spawns(text):
        q = re.match(r"qw\s*([(\[{/])", text[m.end() :])
        if q:  # perl's system qw(rm -rf x): its words, quoted
            close = {"(": ")", "[": "]", "{": "}", "/": "/"}[q.group(1)]
            body = text[m.end() + q.end() :].split(close, 1)[0]
            out.append(" ".join(f'"{w}"' for w in body.split()))
            continue
        if text[m.end() : m.end() + 1] in "\"'":  # system "cmd", ... up to the statement's end
            out.append(re.split(r"[;\n]", text[m.end() :], maxsplit=1)[0])
            continue
        k = m.end()
        # The later of two ends: counting every parenthesis, and passing over those in
        # strings and comments (os.system("case 1 in 1) ..")).
        depth = plain = 0
        for plain in range(k, len(text)):
            depth += {"(": 1, ")": -1}.get(text[plain], 0)
            if depth == 0:
                break
        depth, j, quote = 0, k, ""
        while j < len(text):
            c = text[j]
            if c == "\\":
                j += 1
            elif quote:
                if text.startswith(quote, j):
                    j, quote = j + len(quote) - 1, ""
            elif text.startswith(("#", "//"), j) and text[j - 1].isspace() and "\n" in text[j:]:
                j = text.index("\n", j)  # a comment: its quotes and parentheses are text
            elif c in "\"'`":
                quote = c * 3 if c != "`" and text.startswith(c * 3, j) else c
                j += len(quote) - 1
            else:
                depth += {"(": 1, ")": -1}.get(c, 0)
            if depth == 0:
                break
            j += 1
        out.append(text[k + 1 : max(j, plain)])
    return out


def argv_strings(args, langs):
    """The strings of ARGS, an argv in code. Python's ["git", "-C", repo, "grep", "-n"] loses
    the folder a name holds, so -C would take the subcommand: where git cannot be read for that,
    the name stands as {}, a folder no setting of the command can name, which counts as the main checkout."""
    out = code_strings(args, langs=langs)
    if out[:1] != ["git"] or git_sub(out[1:]) != GIT_UNKNOWN or not is_python(langs):
        return out
    m = re.search(r"""(["'])-C\1\s*,\s*(?=[A-Za-z_])(?![rbuRBU]?[fF]?[rR]?["'])""", args)
    k = m.end() if m else len(args)
    depth = 0
    while m and k < len(args) and not (depth == 0 and args[k] in ",])"):  # to the end of that element
        if args[k] in "\"'":
            return out
        depth += {"(": 1, "[": 1, ")": -1, "]": -1}.get(args[k], 0)
        k += 1
    # (every word after it is typed out: a name there is the subcommand, an option or a ref, and none of it is read)
    typed = re.match(r"""(?:\s*,\s*(["'])(?:(?!\1)[^\\\n])*\1)+\s*,?\s*(?:$|[\])]\s*(?:[,)]|$))""", args[k:])
    return code_strings(args[: m.end()] + '"{}"' + args[k:], langs=langs) if typed else out


def is_python(langs):
    return bool(langs) and all(x.startswith("python") for x in langs)


@spotted
def check_code(text, ctx, bases, depth=0, env=None, langs=()):
    """Another language's code (python3 -c, node -e, a heredoc for them). With a
    process start in it, each string and each list of strings (an argv) is
    read as a shell command, call by call. With a file write in it, a string
    that is a path is resolved from every folder the code may run in."""
    # The code runs where its shell stands (BASES, after the command's cd); a
    # cwd= it passes is where its commands stand, and a chdir to a literal
    # folder moves it there.
    bases = list(bases or [ctx.cwd])
    bases += [resolve_dir(b, expand_home(c, ctx, env)) for c in re.findall(r"""cwd\s*=\s*["']([^"'\n]+)["']""", text) for b in bases]  # fmt: skip
    moves = re.findall(r"""\b(?:chdir|Dir\.chdir|process\.chdir|Deno\.chdir)\s*\(\s*(?:(["'])([^"'\n]*)\1)?""", text)
    bases += [resolve_dir(b, expand_home(d, ctx, env)) for q, d in moves if q and d for b in bases]
    if any(not q for q, _ in moves):
        bases.append(UNKNOWN_DIR)  # a chdir to a folder built at run time
    bases = list(dict.fromkeys(bases))
    text = re.sub(r"""(?<!["'])(["'])\s*(?:[+.~&|^]{1,2})?\s*\1(?=\w)""", "", text)  # "cl"+"aude", "cl"."aude", "cl" "aude"
    ctx.env_names |= code_env_names(text)
    # The needs-you writer's own functions are no route for an agent's code, and
    # code that names needs-you writes its strings there as lines.
    strs = code_strings(text, langs=langs)
    bare_code = code_strings(text, keep=True, langs=langs)
    if (CI_IMPORT.search(bare_code) or CI_LOAD.search(text)) and (
        not code_reads_only(bare_code) or re.search(r"\.\w+\s*=(?!=)", bare_code)
    ):
        return ctx.deny("needs-you", "this code calls the fleet's needs-you writer (ci_watch, add_line) itself, past its choice check.", TELL_AJ, word="ci_watch")
    # (a string that is a needs-you.md path, not an edit script's text that names one)
    if any(re.fullmatch(r"\S*needs-you\.md", x) for x in strs) and code_writes(text):
        why = needs_you_refusal([ln for x in strs for ln in re.split(r"\\n|\n", x)])
        if why:
            return ctx.deny("needs-you", why, SETTLE, TELL_AJ)
    # A kill in code (os.kill, process.kill, perl kill) aimed by a list of
    # processes or by name: the fleet's agents may be in it.
    kill_call = re.search(
        r"""\b(os\.kill|killpg|process\.kill|Process\.kill|terminate|send_signal)\b|\bkill\s*\(|\bkill\s+(""|''|['"]?-?\w+['"]?)\s*(,|=>)""", bare_code
    )
    if kill_call and re.search(
        r"claude|tmux|pgrep|pidof|/proc|\bps\b|psutil", text
    ):
        ctx.deny(
            "send",
            "this code kills processes found by name or from the process list, the fleet's agents among them.",
            END_OWN,
            CLOSE,
            word=kill_call[0],
        )
    # As kill 0 and kill $PPID in bash: a kill call in code that names the parent
    # or a process group anywhere (p = os.getppid(); os.kill(p, 9); psutil's
    # parent()), or passes pid 0 or a negative one.
    # Every argument of a kill call, the signal first or last (ruby
    # Process.kill("KILL", -1), perl kill KILL => -1): 0, a negative pid, or a
    # name the code set to one.
    low = set(re.findall(r"\b([A-Za-z_]\w*)\s*=\s*(?:-\s*\d+|0)\b", bare_code))
    kill_args = [a.strip() for m in re.findall(r"\b(?:os\.kill|process\.kill|Process\.kill|kill)\s*\(((?:[^()]|\([^()]*\))*)\)", bare_code)
                 for a in re.split(r",|=>", m)]  # fmt: skip
    kill_args += [a.strip() for m in re.findall(r"\bkill\s+([^;(\n][^;\n]*)", bare_code) for a in re.split(r",|=>", m)]
    if kill_call and (
        re.search(r"\b(getppid|ppid|getpgid|getpgrp|killpg)\b|\bparent\s*\(", text)
        or any(re.fullmatch(r"-\s*[\w$].*|0|\$\$", a) or a.lstrip("$") in low for a in kill_args[1:] + kill_args[:1] if a)
    ):
        ctx.deny("send", "this code kills a process group (pid 0 or a negative pid) or its own parent, the agent's claude.", END_OWN, CLOSE, word=kill_call[0])
    # perl, ruby and php backticks run their text as a shell command (in python
    # and node they are text: a markdown span, a template literal).
    for inner in re.findall(r"`([^`\n]+)`", text) if langs & {"perl", "ruby", "php"} else []:
        analyze(inner, ctx, depth + 1, bases, env, real=True)
    procs = bool(spawns(text))
    if procs:
        # An argv built before the call (cmd = ["claude", ...]; subprocess.run(cmd)).
        lits = strs
        if any(claude_word(x) for x in lits) and not any(is_print(x) or x in CLAUDE_OK_SUB for x in lits):
            check_claude(["claude"], ctx)
        socks = [lits[k + 1] for k, x in enumerate(lits[:-1]) if x == "-L"]
        named = {TMUX_NAMES[x] for x in lits if x in TMUX_NAMES}
        fleet_own = "-S" in lits or not own_server(socks)
        if "tmux" in lits and (
            (fleet_own and named - TMUX_READ)
            or (any(x in TMUX_REFUSED or tmux_resolve(x) in TMUX_REFUSED for x in lits if x) and not (own_server(socks) and "-S" not in lits))
        ):
            kills = any(x.startswith(("kill-", "respawn-")) for x in named)
            what = "closes or replaces a pane" if kills else "types into a pane"
            ctx.deny("send", f"this code runs a tmux command that {what} on the fleet's tmux server.", *([own_tmux(), message()] if not kills else [CLOSE, own_tmux()] if any(re.match(r"%\d", x) for x in lits) else [own_tmux(), CLOSE]))
    for args in spawn_args(text):
        # A string outside a list is a whole command (os.system, shell=True); and
        # every string of the call in order is one argv: run(["git", "pull"]),
        # system("rm", "-rf", X), spawnSync("rm", ["-rf", X]), execlp, a tuple.
        # A keyword's value (cwd="...", input="...") is no command, nor part of one.
        args = re.sub(r"""\b\w+\s*=\s*(["'])[^"'\n]*\1""", " ", args)
        strings = code_strings(re.sub(r"\[[^\]]*\]", " ", args), langs=langs)
        argv = " ".join(shlex.quote(x) for x in argv_strings(args, langs))
        for cmd in dict.fromkeys(x for x in strings + [argv] if x.strip()):
            analyze(cmd, ctx, depth + 1, bases, env, real=True)  # a process start runs it
    # perl's two-argument open glues its mode to the path (">>path", "+<path").
    if SPAWN_MENTION.search(bare_code) and not spawn_args(text):
        # A process start named but called some other way (x = (subprocess.Popen),
        # {"go": subprocess.Popen}, functools.partial): each string with a space,
        # and each list of strings joined, is read as a command.
        lists = [" ".join(shlex.quote(x) for x in argv_strings(m, langs)) for m in re.findall(r"\[([^\]]*)\]", text)]
        # (a command is short: an edit script's long texts are what it writes)
        for cmd in list(dict.fromkeys(x for x in [y for y in strs if re.search(r"\s", y.strip()) and len(y) < 400] + lists if x.strip()))[:200]:
            analyze(cmd, ctx, depth + 1, bases, env, real=True)
    lits = [re.sub(r"^[+<>|]+\s*", "", x) for y in strs if not re.search(r"\s", y) for x in re.split(r"(?<!\\)\\n", y) if x]  # (each line of "a\nb\n")
    lits = [x for x in lits if x or {y[:6] for y in langs} != {"python"}]  # (python's "|" or ">" on its own is text; perl's ">" opens a file to write)
    # A writer started with its argv built elsewhere (a = ["rm", "-rf", X]; run(a)):
    # any string naming a protected path, or a folder holding one, is its target.
    spawned = procs and any(base(x) in SPAWN_WRITERS for x in lits)
    # Refused by default: code naming a protected path does anything but read
    # it (rmSync, renameSync, Path.rename, copy, File::Copy: no list of writes).
    if not (spawned or code_writes(text, langs)):
        return
    strict = not (WRITES.search(text) or spawned)
    wipes = spawned or re.search(r"rmtree|removedirs|rimraf|fs\.rm(Sync)?\(|recursive\s*:\s*true", text)
    # Code that starts from home (Path.home(), expanduser, $HOME) resolves a
    # string there too; pieces joined into a path (os.path.join) are read joined.
    roots = list(bases)
    if re.search(r"Path\.home\(\)|expanduser|environ\[.HOME.\]|environ\.get\(.HOME.|getenv\(.HOME.\)|homedir\(\)|process\.env\.HOME|ENV\[.HOME.\]", text):
        roots.append(ctx.home)
    homey = ctx.home in roots
    # A path built in pieces: each string, an f-string led by home, a string
    # added to home ($HOME + "/x"), and each run of pieces joined (os.path.join).
    paths = [re.sub(r"^\{[^}]*\}", "", x) if x.startswith("{") else x for x in lits]
    if homey:
        paths += [ctx.home + x for x in paths if x.startswith("/")]
    joined = {"/" * lits[i].startswith("/") + "/".join(x.strip("/") for x in lits[i:j]) for i in range(len(lits)) for j in range(i + 2, min(len(lits), i + 8) + 1)}
    paths += sorted(joined.difference(paths))
    # Strings that look like paths (a / or .) first, so a refusal names the file
    # written, not a module name (require('fs')).
    for lit in sorted(dict.fromkeys(paths), key=lambda x: not ("/" in x or "." in x.rsplit("/", 1)[-1])):
        outright = lit.startswith(("/", "~"))
        if strict and not outright and not ("/" in lit or "." in lit.rsplit("/", 1)[-1]):
            continue  # off the read list only: a bare word is no path
        qs = candidates(lit, ctx, roots, globs=False)
        # A relative path from a folder known only at run time: where it lands
        # is unknown, whatever the other folders would make of it.
        if not outright and ("/" in lit or "." in lit.rsplit("/", 1)[-1]) and any(q.startswith(UNKNOWN_DIR + "/") for q in qs):
            return deny_unknown(ctx, lit, env)
        for q in qs:
            # Any file of the main checkout only when the string names a path (a /
            # or ., a file that exists): a bare word such as "a" is no file there.
            named = ("/" in lit and (lit in lits or (lit.startswith(ctx.home) and lit[len(ctx.home) :] in lits))) or "." in lit.rsplit("/", 1)[-1] or os.path.lexists(q)
            # Strings that only stand near each other ("utf-8", "w") name a file when joined
            # only where the folder they would name is there.
            named = named and not (lit in joined and lit not in lits and not os.path.isdir(os.path.dirname(q)))
            # Off the read list only: any file of the main checkout only for a path
            # named outright (a relative one is judged against fleet/, hooks/ and
            # the installed copies), and never the folder itself.
            named = named and not (strict and (q == ctx.checkout or not outright))
            hit = protected_path(q, ctx, whole=named)
            if hit or (wipes and holds_protected(q, ctx)):
                return deny_protected(ctx, q, holder=not hit)


# claude options that take the next word as their value (claude --model -p is no -p).
CLAUDE_VALUED = {
    "--agent", "--agents", "--append-system-prompt", "--append-system-prompt-file", "--system-prompt-file", "--autocompact", "--debug-file", "--effort",
    "--environment", "--fallback-model", "--input-format", "--json-schema", "--max-budget-usd",
    "--model", "-n", "--name", "--output-format", "--permission-mode", "--permission-prompts",
    "--permission-prompt-tool", "--plugin-dir", "--plugin-url", "--remote-control-session-name-prefix",
    "--session-id", "--setting-sources", "--settings", "--system-prompt", "--system-prompt-snapshot",
    "-r", "--resume", "--from-pr", "--cloud", "--teleport", "--remote-control", "--prompt-suggestions", "-d", "--debug",
    "--add-dir", "--allowedTools", "--allowed-tools", "--disallowedTools", "--disallowed-tools", "--mcp-config",
    "--tools", "--betas", "--file",
}  # fmt: skip


# Those whose value is optional (claude --help shows [value]): Commander takes
# no word that starts with a dash as their value.
CLAUDE_OPTIONAL = {"-r", "--resume", "-d", "--debug", "--remote-control", "--teleport", "--cloud", "--from-pr",
                   "--prompt-suggestions"}  # fmt: skip


def headless(rest):
    """Whether claude's arguments REST ask for -p/--print as an option: before
    any --, and not the value of an option that takes one."""
    for j, x in enumerate(rest):
        if x == "--":
            return False
        # An option whose value is optional ([value]) never takes a dash-led word.
        if is_print(x) and not (j and rest[j - 1] in CLAUDE_VALUED and rest[j - 1] not in CLAUDE_OPTIONAL):
            return True
    return False


def built_words(w, env):
    """What W can read as once its pieces join: the variables the command set
    expanded, each other expansion dropped, and an unknown name ending at any
    letter (cl$X''aude reaches bash as cl, $X, aude; $1aude is $1 then aude)."""
    known = dict(env or {})
    w = re.sub(r"\$\{([A-Za-z_]\w*)\}|\$([A-Za-z_]\w*)", lambda m: known.get(m.group(1) or m.group(2), m.group(0)), w)
    w = re.sub(r"\$\{[^}]*\}|\$[0-9@*#?$!-]", "", w)
    return [re.sub(r"\$\w+", "", w)]  # an unknown name is refused as the program elsewhere


# Variables whose value the guard knows without the command setting them.
DEVICE_PATH = re.compile(r"/+(dev|proc)/")  # /dev or /proc however many slashes lead (//proc/self/environ)
FIXED_VARS = {"HOME", "PWD", "OLDPWD", "USER", "TMPDIR"}
# Variables that name folders apart from the checkout (klepsydra's app data).
APART_VARS = {"KLEPSYDRA_DIR", "KLEPSYDRA_STATE", "TMPDIR"}


# Programs that run an option's value as a command line, and those options.
CMD_STRING = {
    "flock": ("-c", "--command"), "script": ("-c", "--command"), "su": ("-c", "--command", "--session-command"),
    "runuser": ("-c", "--command", "--session-command"), "env": ("-S", "--split-string"),
}  # fmt: skip
# Of those, the ones that run a program after their own words (flock LOCK CMD, env CMD):
# the scan stops there, at that program's own options.
CMD_STRING_STOP = {p: shellpath.WRAPPER_GETOPT[p][:2] for p in ("flock", "env")}  # (valued: short letters, long names)
SHELLS = RUNNERS - {"eval", "xargs", "parallel", "ssh", "at", "batch", "crontab", "wsl", "wsl.exe", "su"}  # what takes -c CODE
# Programs that run a word they are given as a program or as code: an input
# xargs or parallel hands one (xargs nice, parallel eval) is code, not data.
RUNS_ARGS = shellpath.WRAPPERS | RUNNERS | set(CMD_STRING) | {"find", "watch", "strace", "ltrace", "unshare", "chroot", "sg", "newgrp"}


def env_s_texts(words, k, skip=()):
    """The command lines the env at word K runs from its -S strings (cmd_string's
    rendering), read with env's own option table. SKIP: word indexes that are
    no argument of env's (a here-string's)."""
    out, i = [], k + 1
    while i < len(words) and words[i].startswith("-") and words[i] != "--":
        w = words[i]
        m = re.fullmatch(r"-[a-zA-Z]*?S(.*)", w, re.S)
        if m or long_prefix(w, ("split-string",)):
            val = (m.group(1) if m else w.split("=", 1)[1] if "=" in w else "") or (words[i + 1] if i + 1 < len(words) else "")
            after = i + 1 if (m and m.group(1)) or (not m and "=" in w) else i + 2
            out.append(cmd_string("env", val, [x for j, x in enumerate(words[after:], after) if j not in skip]))
            break
        i += option_width(w, *CMD_STRING_STOP["env"])
    return out


def cmd_string(prog, v, rest=()):
    """A CMD_STRING value as the shell text it runs. env -S's is split as GNU
    env's splitbuf splits it (env_split), quoted back for bash, and read as an
    env command with env's later words (REST) after it: env puts the split
    words in place of the -S and reads on (env -S 'sed -n 1p' f -e 1e)."""
    if prog != "env":
        return v
    words = env_split(v)
    if words is None:
        return v  # (env refuses it: nothing runs)
    # (a ${NAME} env expands stays one bash reads as an expansion)
    out = []
    for w in words:  # (adjacent text joined, then quoted; a ${NAME} stays one bash reads as an expansion)
        parts = [(k, "".join(t for _, t in g)) for k, g in itertools.groupby(w, key=lambda x: x[0] if x[0] == "text" else id(x))]
        out.append("".join(f'"${{{t}}}"' if k == "var" else shlex.quote(t) for k, t in parts))
    return " ".join(["env", *out, *(shlex.quote(w) for w in rest)])


def env_split(v):
    """GNU env -S's words from V, each a list of (kind, text) parts, kind
    "text" or "var" (a ${NAME}), or None where env refuses V. Outside quotes
    whitespace and \\_ split, \\c ends V, # starts a comment at a word's start;
    in '..' only \\\\ and \\' are escapes; in ".." and outside, \\" \\' \\\\ \\$ \\#
    \\t \\n \\v \\f \\r (and \\_ as a space in "..") are, and ${NAME} expands."""
    esc = {"t": "\t", "n": "\n", "v": "\v", "f": "\f", "r": "\r", '"': '"', "'": "'", "\\": "\\", "$": "$", "#": "#"}
    words, cur, quote, i, n = [], None, "", 0, len(v)

    def add(kind, t):
        nonlocal cur
        cur = cur if cur is not None else []
        cur.append((kind, t))

    while i < n:
        c = v[i]
        if not quote and c in " \t\n\v\f\r":
            if cur is not None:
                words.append(cur)
                cur = None
        elif not quote and c == "#" and cur is None:
            break
        elif c == "'" and quote != '"':
            quote = "" if quote == "'" else "'"
            add("text", "")
        elif c == '"' and quote != "'":
            quote = "" if quote == '"' else '"'
            add("text", "")
        elif c == "\\":
            nxt = v[i + 1 : i + 2]
            if quote == "'":
                if nxt in ("\\", "'"):
                    add("text", nxt)
                    i += 1
                else:
                    add("text", c)
            elif nxt == "_":
                if quote:
                    add("text", " ")
                elif cur is not None:
                    words.append(cur)
                    cur = None
                i += 1
            elif nxt == "c" and not quote:
                break
            elif nxt in esc:
                add("text", esc[nxt])
                i += 1
            else:
                return None  # (env: invalid backslash)
        elif c == "$" and quote != "'":
            m = re.match(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", v[i:])
            if not m:
                return None  # (env: only ${NAME} expands; a bare $ is refused)
            add("var", m.group(1))
            i += len(m.group(0)) - 1
        else:
            add("text", c)
        i += 1
    if quote:
        return None  # (env: no terminating quote)
    if cur is not None:
        words.append(cur)
    return words


def shell_code(words, pi):
    """The words a shell among WORDS runs as code: the value of its -c, given
    alone or among other flags (-lc, -ec), past later options and a -- (bash
    -c -e CODE: bash takes its first operand), wherever the shell stands
    (bash -c, env bash -lc, find -exec sh -c, xargs sh -c); and a command
    string other programs run (flock LOCK -c, script -qc, su -c, env -S)."""
    out = set()
    for i in range(pi, len(words) - 1):
        if not re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*", words[i]):
            continue
        k = i - 1  # back to the shell, past its other flags and their values (bash -O extglob +x -c)
        while k >= max(pi, i - 16) and not shellish(words[k]) and (words[k][:1] in ("-", "+") or (k > pi and words[k - 1][:1] in ("-", "+"))):
            k -= 1
        if k < pi or not shellish(words[k]):
            continue
        j = i + 1
        while j < min(len(words), i + 17) and re.fullmatch(r"[-+][a-zA-Z]+|--", words[j]):
            j += 2 if words[j] in ("-o", "+o", "-O", "+O") else 1  # bash -c -e, -o pipefail, -O extglob
            if words[j - 1 : j] == ["--"]:  # (sh -c -o: no value follows)
                break
        if j < len(words):
            out.add(words[j])
    for k in (k for k in range(pi, len(words)) if base(words[k]) == "env"):
        texts = env_s_texts(words, k)
        out.update(texts)
        if texts:
            break  # (a later env -S stands in this one's later words, read with them)
    for k in (k for k in range(pi, len(words)) if base(words[k]) in CMD_STRING and base(words[k]) != "env"):
        prog, i, operands = base(words[k]), k + 1, 0
        while i < min(len(words), k + 17):  # (a later word: su's USER and script's FILE may stand between)
            w = words[i]
            if w == "--" and prog == "flock":
                i += 1  # (flock -- LOCK -c CMD: its -c still follows the lock)
                continue
            if w == "--" or (prog in CMD_STRING_STOP and not w.startswith("-")):
                operands += 1  # flock's LOCK, then the program it runs; env's NAME=VALUE or program
                if w == "--" or operands > (1 if prog == "flock" else 0):
                    break
            for o in CMD_STRING[prog]:
                m = re.fullmatch(r"-[a-zA-Z]*?" + o[1] + r"(.*)", w, re.S) if len(o) == 2 else None
                if m:  # -c CMD, -qc CMD, -cCMD, -iSCMD
                    out.add(cmd_string(prog, m.group(1) if m.group(1) else words[i + 1] if i + 1 < len(words) else "", words[i + 1 if m.group(1) else i + 2 :]))
                elif len(o) > 2 and long_prefix(w, (o[2:],)):
                    out.add(cmd_string(prog, w.split("=", 1)[1] if "=" in w else words[i + 1] if i + 1 < len(words) else "", words[i + 1 if "=" in w else i + 2 :]))  # --comm=CMD, --split CMD
            i += option_width(w, *CMD_STRING_STOP[prog]) if prog in CMD_STRING_STOP and w.startswith("-") else 1  # (flock /tmp/new: a lock, no -w)
    out.discard("")
    return out


# [[ where bash reads it as a keyword: first in its part, or behind other keywords alone.
TEST_OPENS = re.compile(r"[\s;&|(]*(?:(?:if|then|elif|else|while|until|do|time|!|\{)\s+)*\[\[\s")


def operands(segs, ctx):
    """The ids of the SEGS whose words nothing runs: what stands behind && or || inside [[ ]]
    (sh has no [[, and runs those words). None where a word follows a ]], or where an operand
    holds a command's text, which a test of numbers would run."""
    out, inside = set(), set()
    if any("]]" in s.words[:-1] for s in segs):
        return out
    for s in segs:
        if s.scope in inside:
            if s.sep in ("&&", "||") and not any(re.search(r"\$\(|`|\$\{[\s|]", w) for w in s.words):  # (${ cmd; } runs, from bash 5.3)
                out.add(id(s))
            if s.sep not in ("&&", "||") or "]]" in s.words:
                inside.discard(s.scope)
        elif not ctx.posix and "]]" not in s.words and s.source and TEST_OPENS.match(s.source, s.start, s.stop):
            inside.add(s.scope)
    return out


def check_named_program(words, pi, ctx, env, operand=False):
    """A program word built from a variable or expansion this command does not
    fix ($x after a loop, printf -v or read; ${EDITOR:-vi}; $X"aude"): the guard
    cannot see what runs, so it is refused. OPERAND: nothing runs WORDS (see operands)."""
    for i in {pi, effective_index(words, pi)} if not operand else ():
        w = words[i] if i < len(words) else ""
        if "$" not in w:
            continue
        refs = re.findall(r"\$\{?([A-Za-z_]\w*|[0-9@*#?$!-])", w)
        # NAME=$(...) earlier: that command's words are read where it runs (a
        # claude or tmux there is refused), so its output may name the program.
        # $1.. and $@ name what a function's caller passed: those words are
        # read where the function is called.
        if [r for r in refs if r not in (env or {}) and r not in FIXED_VARS and r not in ctx.filled and not re.fullmatch(r"[0-9@*]", r)]:
            return ctx.deny(
                "launch",
                f"this runs a program named by an expansion the command does not fix ({w[:60]}), so the guard cannot see what runs.",
                NAME_PROGRAM,
            )


GUARDED_PROGRAMS = ("claude", "claude.exe", "tmux", "sed")  # what a pattern program may not stand for
# One bracket expression as bash reads it: [!x], [^x], []x], [[:alpha:]], [[.a.]], [[=a=]].
BRACKET = re.compile(r"\[[!^]?\]?(?:\[:[a-z]*:\]|\[\.[^].]*\.\]|\[=[^]=]*=\]|\[(?![:.=])|[^][])*\]")  # (disjoint: no backtracking blowup)


def flat_braces(w):
    """W with each outermost {..} read as * (any text), in one pass; an
    unclosed { stays text."""
    out, depth, start = [], 0, 0
    for k, c in enumerate(w):
        if c == "{":
            if depth == 0:
                start = k
            depth += 1
        elif c == "}" and depth:
            depth -= 1
            if depth == 0:
                out.append("*")
        elif depth == 0:
            out.append(c)
    return "".join(out) + (w[start:] if depth else "")


def brace_words(w):
    """The words bash's brace expansion makes of W ({a,b}x -> ax bx); a
    sequence ({a..z}) is read as * (any text), and so is every brace when W
    holds more than 12 commas or 64 braces (at most 2**12 words)."""
    if w.count(",") > 12 or w.count("{") > 64:
        return [flat_braces(w)]
    depth, start = 0, 0
    for k, c in enumerate(w):
        if c == "{":
            if depth == 0:
                start = k
            depth += 1
        elif c == "}" and depth:
            depth -= 1
            if depth == 0:
                inner, parts, d, last = w[start + 1 : k], [], 0, 0
                for m, x in enumerate(inner):
                    d += (x == "{") - (x == "}")
                    if x == "," and d == 0:
                        parts.append(inner[last:m])
                        last = m + 1
                if not parts:  # {x} is no list; {a..z} a sequence
                    head = "*" if ".." in inner else w[start : k + 1]
                    return [w[:start] + head + t for t in brace_words(w[k + 1 :])]
                parts.append(inner[last:])
                return [y for x in parts for y in brace_words(w[:start] + x + w[k + 1 :])]
    return [w]


BARE_OPTION = re.compile(r"-[A-Za-z]|--[\w-]+")  # an option with no value attached: the next word may be its value


# GNU parallel's options that take the next word as their value, and those that take none.
PARALLEL_VALUED = {
    "-j", "--jobs", "-P", "--max-procs", "-S", "--sshlogin", "--joblog", "-a", "--arg-file", "-d", "--delimiter",
    "-E", "--eof", "-I", "--colsep", "-C", "--results", "--res", "--tmpdir", "--workdir", "--wd", "-n", "--max-args",
    "-N", "-L", "--max-lines", "-s", "--max-chars", "--timeout", "--delay", "--memfree", "--load", "--env",
    "--halt", "--retries", "--basefile", "--bf", "--tagstring", "--rpl", "--sshloginfile", "--slf", "--nice",
}  # fmt: skip
PARALLEL_FLAGS = {
    "-k", "--keep-order", "--tag", "-v", "--verbose", "--dry-run", "--dryrun", "-u", "--ungroup", "--line-buffer",
    "--lb", "-q", "--quote", "--bar", "--progress", "--eta", "--no-notice", "--will-cite", "-0", "--null", "-r",
    "--no-run-if-empty", "--group", "--pipe", "--shuf", "--resume", "--resume-failed", "-X", "-m", "--xargs",
}  # fmt: skip


def parallel_command(words, ei, stop):
    """The indexes where the command of the GNU parallel at EI may stand:
    past its flags and each valued option's value; after an option the
    guard does not know, both the next word and the one after it."""
    out, k = set(), ei + 1
    while k < stop and not words[k].startswith(":::"):
        w = words[k]
        if w in PARALLEL_VALUED:
            k += 2
        elif re.fullmatch(r"-[^-]\S+", w):
            # A bundle (Getopt::Long bundling: -kd z is -k -d z): the first
            # valued letter takes the rest, or the next word; an unknown letter
            # leaves the command's place open.
            for j, c in enumerate(w[1:], 1):
                if "-" + c in PARALLEL_VALUED:
                    k += 1 if w[j + 1 :] else 2
                    break
                if "-" + c not in PARALLEL_FLAGS:
                    out |= {k + 1, k + 2}
                    k += 1
                    break
            else:
                k += 1
        elif w in PARALLEL_FLAGS or (w.startswith("-") and not BARE_OPTION.fullmatch(w)):
            k += 1  # a flag, or a long option with its value attached (--jobs=4)
        elif w.startswith("-"):
            out |= {k + 1, k + 2}  # an unknown option: its value, or the command
            k += 1
        else:
            return out | {k}
    return out


def program_positions(words, pi, ei, stop=None):
    """The word indexes where a segment's program may stand: its own (PI, EI),
    what xargs and parallel run (find -exec's command is read as its own).
    Each wrapper's options are read as its getopt reads them (effective_index:
    command -p X is X)."""
    stop = len(words) if stop is None else stop
    out = {pi, ei}
    prog = base(words[ei]) if ei < stop else ""
    if prog == "xargs":
        runs, _ = xargs_program(words, ei)
        out |= {runs} if runs is not None else set(range(ei + 1, stop))
    elif prog == "parallel":
        out |= parallel_command(words, ei, stop)
    return {i for i in out if i < stop}


def check_pattern_program(seg, pi, ctx):
    """A program word that is a pattern bash expands (cl?ude, [^x]laude,
    {claude,x}, @(claude) read as *): the file it names is unknown until it
    runs, so a pattern that may name claude, tmux or sed is refused."""
    words = seg.words
    for i in sorted(program_positions(words, pi, effective_index(words, pi)) & seg.glob_words):
        pats = brace_words(words[i]) if len(words[i]) <= 256 else ["*"]  # (a program word that long: any name)
        # (past 4k characters in all, any name: a pattern that long names no program by hand)
        pats = [BRACKET.sub("?", w).lower() for w in pats] if len(pats) * len(words[i]) <= 1 << 12 else ["*"]  # (nocaseglob: CL?UDE)
        names = [n for n in GUARDED_PROGRAMS if any(fnmatch.fnmatchcase(n, base(x)) or fnmatch.fnmatchcase(n, x) for x in pats)]
        if names:
            kind = "launch" if "claude" in names else "send" if "tmux" in names else "malformed"
            return ctx.deny(
                kind,
                f"this runs a program named by a pattern ({words[i][:60]}) that may name {' or '.join(n for n in names if n != 'claude.exe')}, "
                "so the guard cannot see what runs.",
                NAME_PROGRAM,
            )


def check_claude(words, ctx, env=None):
    # The package name is a launch only where a runner runs it (npx, bunx,
    # pnpm dlx, npm exec); npm install or update of it is no launch.
    def runner_before(i):
        j = i - 1
        while j >= 0 and words[j].startswith("-"):
            j -= 1  # npx -y, bunx --bun, npm exec --
        return j >= 0 and words[j] in ("npx", "bunx", "dlx", "exec", "x")

    words = ["claude" if "@anthropic-ai/claude-code" in w and runner_before(i) else w for i, w in enumerate(words)]
    for i, w in enumerate(words):
        if not (claude_word(w) or ("$" in w and not re.search(r"\s", w) and any(claude_word(v) for v in built_words(w, env)))):
            continue
        rest = words[i + 1 :]
        if rest[:1] and rest[0] in CLAUDE_OK_SUB:
            continue
        if headless(rest):
            continue
        ctx.deny("launch", "this starts an interactive Claude Code session from a tool call (`claude` without -p).", *([READ_SETTING] if rest[:1] == ["config"] else []), WORKER, ONE_ANSWER, TEXT, word=w)
        return


def check_tray(words, ctx):
    for i, w in enumerate(words):
        if base(w) in ("klepsydra-launch.sh", "klepsydra-launch") and {"end", "wrapup", "interrupt"} & set(words[i + 1 : i + 2]):
            ctx.deny(
                "tray",
                "`klepsydra-launch.sh end|wrapup|interrupt` is the tray's own button and types into a fleet pane past fleet close's checks.",
                CLOSE,
                message(),
            )
            return
        if base(w) in ("klepsydra-launch.sh", "klepsydra-launch") and "new" in words[i + 1 :]:
            ctx.deny("tray", "`klepsydra-launch.sh new` is the tray's own launcher and starts a session past the worker cap.", WORKER)
            return


# wsl.exe anywhere, bare wsl unless it is the /mnt/wsl folder or inside a name (pywsl).
WSL_WORD = re.compile(r"(?<![\w.-])(?:(?<!/mnt/)wsl|wsl\.exe)(?![\w.\-/:\\])", re.I)
WSL_SPLIT = re.compile(r"[\s,'\"@()\[\]{}]+")
WSL_AS = re.compile(r"-u.*|--user(?:=.*)?|--system|--set-default-user(?:=.*)?")
WSL_STOP = re.compile(r"-e|--exec|--|.*[;&|].*")
# WSL's default user lives in HKCU\...\Lxss\{distro}\DefaultUid, writable without
# elevation: a command naming Lxss may only read (PowerShell's approved verbs
# that read, reg query, a .NET Get).
PS_VERBS = (
    "add approve assert backup block build checkpoint clear close compare complete compress confirm connect convert "
    "convertfrom convertto copy debug deny deploy disable disconnect dismount edit enable enter exit expand export find "
    "format get grant group hide import initialize install invoke join limit lock measure merge mount move new open "
    "optimize out ping pop protect publish push read receive redo register remove rename repair request reset resize "
    "resolve restart restore resume revoke save search select send set show skip split start step stop submit suspend "
    "switch sync test trace unblock undo uninstall unlock unprotect unpublish unregister update use wait watch write"
).split()
PS_READ = {"get", "find", "search", "select", "format", "measure", "compare", "resolve", "test", "show", "watch",
           "wait", "read", "trace", "group", "write", "convertto", "convertfrom", "split", "join", "out", "export"}  # fmt: skip
# Windows PowerShell 5.1's built-in aliases (Get-Alias) for cmdlets that change an
# item, a property or a drive, or run something: each alias refuses like its cmdlet.
PS_WRITE_ALIAS = re.compile(
    r"(?<![\w.-])(?:ac|clc|cli|clp|copy|cp|cpi|cpp|del|erase|rd|ri|rm|rmdir|rp|mi|move|mv|mp|ni|md|mkdir|ren|rni|rnp|si|sp|sc"
    r"|iex|icm|ii|saps|start|ndr|rdr|regedit(?:\.exe)?)(?![\w.-])",
    re.I,
)


def lxss_write(text):
    """Whether TEXT names the Lxss key and does anything there but read."""
    if "lxss" not in text.lower():
        return False
    verbs = {m.group(1).lower() for m in re.finditer(r"(?<![\w-])([A-Za-z]+)-[A-Za-z]+", text)}
    return bool(
        {v for v in verbs if v in PS_VERBS} - PS_READ
        or PS_WRITE_ALIAS.search(text)
        or re.search(r"(?<![\w.-])reg(?:\.exe)?(?![\w.-])(?!\s+query\b)", text, re.I)
        or re.search(r"(?:::|\.)\s*(?:set|delete|create)\w*\s*\(", text, re.I)
    )


def check_wsl(words, ctx):
    """wsl -u/--user/--system runs a command as another user, root among them,
    with no password, past every root-owned file the guard rests on; so does
    making root the default user. Read from the raw text, split the way the
    Windows shells split it (a C:\\ path, %SystemRoot%, Start-Process
    -ArgumentList '...', an @(...) array), up to the command wsl runs."""
    text = " ".join(words)
    hit = lxss_write(text)
    # A launcher's own config subcommand (ubuntu.exe config --default-user root),
    # read from the same tokens as wsl's (Start-Process argument lists, @() arrays).
    toks = WSL_SPLIT.split(text)
    for j, tok in enumerate(toks):
        if tok.lower() != "config" or not j:
            continue
        before = toks[:j]
        launcher = (
            re.fullmatch(r"[A-Za-z][\w.-]*", toks[j - 1])
            or any(re.search(r"\.exe$", x, re.I) for x in before)
            or any(x.lower() in ("start-process", "saps", "start", "&", "-filepath") for x in before)
        )
        after = []
        for x in toks[j + 1 :]:
            if WSL_STOP.fullmatch(x):
                break
            after.append(x)
        if launcher and any(x.startswith("--default-user") for x in after):
            hit = True
    # Its own words (an argument may hold ; or |), then the raw text.
    for i, w in enumerate(words):
        if WSL_WORD.search(w) and WSL_WORD.search(w).end() == len(w):
            for x in words[i + 1 :]:
                if x in ("-e", "--exec", "--"):
                    break
                if WSL_AS.fullmatch(x):
                    hit = True
    for m in WSL_WORD.finditer(text):
        for tok in WSL_SPLIT.split(text[m.end() :]):
            if WSL_STOP.fullmatch(tok):
                break
            if WSL_AS.fullmatch(tok):
                hit = True
                break
        if hit:
            break
    if hit:
        ctx.deny(
            "protected",
            "`wsl -u/--user/--system` (or a root default user) runs a command as another user, root included, "
            "past the guard's root-owned files.",
            way("root", "Do the rest as yourself in a worktree; a step that needs root is AJ's to run: tell the orchestrator."),
        )


def tmux_resolve(word):
    for e in TMUX_TABLE:
        if word in e:
            return e[0]
    hits = [e[0] for e in TMUX_TABLE if e[0].startswith(word)]
    return hits[0] if len(hits) == 1 else None


def t_assigned(words, pi, real):
    """Whether the t at PI of WORDS, text read as a command only in case, is another language's
    variable (t = p.read_text()): tmux has no command named =, and runs none of a line that
    holds one it does not know."""
    return not real and words[pi + 1 : pi + 2] == ["="] and not any(w.endswith(";") for w in words[pi + 2 :])


def check_tmux(seg, pi, ctx, real=True):
    """The tmux commands of SEG. REAL: something runs it (see analyze). fleet/lib.sh's t is
    tmux on the fleet's server only where the command read that file, or nothing else
    defines t."""
    words = seg.words
    starts = [i for i, w in enumerate(words) if base(w) == "tmux" and not (i < pi < len(words) and w.startswith("TMUX_TMPDIR="))]
    # fleet/lib.sh's t is tmux on the fleet's server; a program named by an
    # expansion ($(echo tmux), $T) may be tmux.
    if pi < len(words) and (
        (words[pi] == "t" and (ctx.sources or (real and "t" not in ctx.functions)) and not t_assigned(words, pi, real)) or pi in seg.subst_words or "$" in words[pi]
    ):
        starts.append(pi)
    for j in starts:
        args = words[j + 1 :]
        fleet_server = base(words[j]) != "tmux"
        lib_t = own_fleet = words[j] == "t"
        other = any(re.match(r"TMUX(_TMPDIR=|=|$)", w) for w in ctx.all_words)  # set or unset, it names a server that is not the fleet's
        socket_named = control = conf = False
        server = "the fleet's tmux server"
        k = 0
        while k < len(args) and args[k].startswith("-") and args[k] not in ("-", "--"):
            a = args[k]
            m = 1
            while m < len(a):
                c = a[m]
                if c in "cfLST":
                    v = a[m + 1 :]
                    if not v:
                        k += 1
                        v = args[k] if k < len(args) else ""
                    if c == "L":
                        socket_named = True
                        other = other or v != FLEET_SOCKET
                        if "$" in v:
                            server = "a tmux server whose name is not typed out, so it may be the fleet's"
                        if not own_server([v]):
                            fleet_server = own_fleet = True
                    elif c in "Sf":
                        fleet_server = True  # a socket path or config file: not one the guard can read
                        own_fleet = own_fleet or c == "S"
                        other = other or (c == "S" and not re.fullmatch(rf"/tmp/tmux-\d+/{FLEET_SOCKET}", v))
                        conf = conf or c == "f"
                    break
                if c == "C":
                    control = True
                m += 1
            k += 1
        if k < len(args) and args[k] == "--":
            k += 1  # the end of tmux's options: its command follows
        if not socket_named:
            fleet_server = True
            own_fleet = own_fleet or base(words[j]) == "tmux"
        if own_fleet and conf:
            ctx.deny(
                "send",
                f"`tmux -f` on {server} would start it (when it is down) with a config the guard "
                "cannot read, whose run-shell and hooks then run in every agent's server.",
                own_tmux("-f FILE"),
            )
            return
        if not fleet_server:
            # A #() format runs its text as a shell command on this server too.
            for w in args[k:]:
                for inner in re.findall(r"#\(((?:[^()]|\([^()]*\))*)\)", w):
                    analyze(inner, ctx, 1, None, None, real=True)
            continue
        if control:
            ctx.deny(
                "send",
                f"`tmux -C` reads tmux commands from its input on {server}, where it can type into any pane.",
                own_tmux("-C"),
                message(),
            )
            return
        # The command words: the first after the global options and each after a ;.
        cmd_words, at_cmd = [], True
        for w in args[k:]:
            for j, piece in enumerate(re.split(r"\\?;", w)):
                if j:
                    at_cmd = True
                if piece and at_cmd:
                    cmd_words.append(piece)
                    at_cmd = False
        # As tmux splits them: a command after an argument that ends in ; (a ; inside
        # one, as in a window's shell command, is that command's own).
        seq, at_cmd = [], True
        for w in args[k:]:
            if at_cmd and w not in (";", "\\;"):
                seq.append(w)
            at_cmd = w.endswith(";")
        # A #() format runs a shell command; an E or T modifier expands a value as
        # a format again: neither may reach the fleet's server.
        for w in args[k:]:
            if "#(" in w or ("#{" in w and re.search(r"[ET][;:]", w)):
                ctx.deny(
                    "send",
                    f"this gives {server} a format that runs a shell command (#(...), or an E or T modifier).",
                    own_tmux(),
                )
                return
        for j, piece in enumerate(cmd_words):
            name = tmux_resolve(piece)
            if name is None and not real and not ctx.script and not ctx.value and re.fullmatch(r"[\w./:,-]+", piece):
                continue  # (a sentence that starts with tmux: tmux has no such command)
            killing = name in TMUX_K_KILLS and has_opt(args[k:], ("-k",))
            if own_fleet and piece in seq and name not in TMUX_READ and not (name or "").startswith("kill") and not killing:
                ctx.deny(
                    "send",
                    f"this runs `tmux {name or piece}` on {server} (a bare tmux in an agent's pane "
                    "reaches it), where a session only reads (capture-pane, list-panes, display-message, show-options) "
                    "or opens a window of its own.",
                    *([RENAME_T] if lib_t and name is None else []),
                    *tmux_ways(name, piece, args[k:], False, other),
                )
                return
            if name in TMUX_REFUSED or killing:
                what = "kills or replaces an agent's pane" if killing or (name or "").startswith("kill") else "types into an agent's pane or runs commands there"
                ctx.deny("send", f"this runs `tmux {name}` on {server}{', which ' + what if server.startswith('the ') else ''}.", *tmux_ways(name, piece, args[k:], what.startswith("kills"), other))
                return
    if not starts:
        for w in words:
            if w in TMUX_SEND_WORDS:
                ctx.deny(
                    "send",
                    f"`{w}` is a tmux command that types into a pane or runs commands, and the guard cannot see which "
                    "tmux server this reaches.",
                    *tmux_ways(tmux_resolve(w), w, words, w.startswith(("kill", "respawn"))),
                )
                return


def expand_home(w, ctx, env=None):
    """W with ~, ~user, $HOME and the variables ENV knows expanded."""
    return shellpath.expand_home(w, ctx.home, env)


def braces(w):
    """Bash's brace expansion of W, for comma lists (enough to name paths)."""
    m = re.search(r"\{([^{}]*,[^{}]*)\}", w)
    if not m:
        return [w]
    out = []
    for part in m.group(1).split(","):
        out += braces(w[: m.start()] + part + w[m.end() :])
    return out[:64]


def candidates(w, ctx, bases, env=None, globs=True):
    """The absolute paths word W can name, from every folder the command may
    stand in; an unquoted glob or brace (GLOBS) gives what it matches now."""
    out = []
    for w in here_words(expand_home(w, ctx, env), ctx, bases):
        out += _candidates(w, ctx, bases, globs)
    return out


def _candidates(w, ctx, bases, globs):
    out = []
    for x in braces(w) if globs else [w]:
        for b in bases if not x.startswith("/") else [""]:
            if b == UNKNOWN_DIR:
                out.append(UNKNOWN_DIR + "/" + x)  # no .. climbs out of a folder the guard cannot know
                continue
            p = shellpath.normpath(os.path.join(b, x)) if b else shellpath.normpath(x)
            out.append(p)
            if ".." in x.split("/") and not p.startswith(UNKNOWN_DIR):
                out.append(realpath(os.path.join(b, x) if b else x))  # a link before .. (the kernel's reading)
            if globs and re.search(r"[*?[]", x):
                out += [os.path.normpath(g) for g in matches(p, ctx)[:256]]
    return out


def matches(p, ctx):
    """glob.glob(P), with a folder's names read once for the whole call: each [[ is a pattern
    too, and /tmp may hold tens of thousands of names."""
    folder, name = os.path.split(p)
    if not folder or not glob.has_magic(name) or glob.has_magic(folder):
        return glob.glob(p)
    if folder not in ctx.listed:
        try:
            ctx.listed[folder] = os.listdir(folder)
        except (OSError, ValueError):
            ctx.listed[folder] = []
    names = ctx.listed[folder]
    if p not in ctx.listed:
        ctx.listed[p] = [os.path.join(folder, x) for x in fnmatch.filter(names, name) if name.startswith(".") or not x.startswith(".")]
    return ctx.listed[p]


def realpath(p):
    try:
        return os.path.realpath(p)
    except (OSError, ValueError):
        return p


def protected_path(p, ctx, whole=True):
    """Whether P (absolute) is, or reaches through a link, a protected file:
    the main checkout's fleet/ and hooks/, an installed copy, and (WHOLE) any
    other file of the main checkout."""
    if not p:
        return False
    real = realpath(p)
    for q in (p, real):
        for d in ctx.protected:
            if q == d or q.startswith(d + "/"):
                return True
        # Any file of the main checkout (its Makefile, the statusline and themes
        # fleet install copies, .git/hooks): it only follows main.
        if whole and (q == ctx.checkout or q.startswith(ctx.checkout + "/")) and not (q == ctx.worktrees or q.startswith(ctx.worktrees + "/")):
            return True
    # An installed copy by its place: a state-folder file named like a fleet
    # script, ~/.local/bin/fleet, ~/.claude/klepsydra-* (a link can be replaced
    # by a plain file).
    if os.path.dirname(p) == ctx.state and os.path.exists(os.path.join(ctx.protected[0], os.path.basename(p))):
        return True
    if p == os.path.join(ctx.home, ".local", "bin", "fleet"):
        return True
    if p in (os.path.join(ctx.home, ".gitconfig"), "/etc/gitconfig") or p.startswith(os.path.join(ctx.home, ".config", "git") + "/"):
        return True  # git's own config: an insteadOf or hooksPath there redirects every pull
    claude_dir = os.path.join(ctx.home, ".claude")
    if os.path.dirname(p) == claude_dir and fnmatch.fnmatch(os.path.basename(p), "klepsydra-*") and ".bak" not in p:
        return True
    return p == os.path.join(claude_dir, "skills", "klepsydra-wrapup") or p.startswith(os.path.join(claude_dir, "skills", "klepsydra-wrapup") + "/")


def holds_protected(p, ctx):
    """Whether P (absolute) is a folder that holds a protected path: the main
    checkout's fleet/ and hooks/ or the installed copies (the state folder,
    ~/.local/bin, ~/.claude)."""
    if p == UNKNOWN_DIR or p.startswith(UNKNOWN_DIR + "/"):
        return True  # a folder known only at run time may hold anything
    held = ctx.protected + [ctx.checkout, ctx.state, os.path.join(ctx.home, ".local", "bin"), os.path.join(ctx.home, ".claude")]
    for q in {p.rstrip("/") or "/", realpath(p).rstrip("/") or "/"}:
        for d in held:
            if d == q or d.startswith(q.rstrip("/") + "/"):
                return True
    return False


def run_file_index(words, pi):
    """The script word of `bash FILE`, `python3 [-I] FILE` or `source FILE`, or
    None: that file is run, not written (#287: only these shapes, and a word
    with a leading dash is an option, never the file)."""
    pi = effective_index(words, pi)
    if pi >= len(words) or not re.fullmatch(r"bash|sh|python3?(\.[0-9]+)?|node|source|\.", base(words[pi])):
        return None
    f = pi + 1
    if base(words[pi]).startswith("python") and words[f : f + 1] == ["-I"]:
        f += 1
    while base(words[pi]) == "node" and f < len(words) and re.fullmatch(r"--(test|experimental-[\w-]+|no-warnings)", words[f]):
        f += 1  # node --test FILE
    while base(words[pi]) in ("bash", "sh") and f < len(words) and words[f][:1] in ("-", "+"):
        if words[f] == "-c" or re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*", words[f]) or words[f] in ("-s", "-"):
            return None  # code given inline, or read from stdin
        if words[f] == "--":
            f += 1
            break
        f += 2 if words[f] in ("-o", "+o", "-O", "+O", "--rcfile", "--init-file") else 1  # bash -x, -eu, -o pipefail FILE
    if f < len(words) and not words[f].startswith(("-", "+")):
        return f
    return None


# sed, read as GNU sed 4.9 reads it: its options as getopt_long takes
# them (sed.c) and its script as compile.c does, so a ; or an e inside an s
# replacement is text, and an e command or s///e flag is found wherever sed
# finds one. test_sed.py checks both against the sed installed.
SED_SHORT = {"b": 0, "n": 0, "r": 0, "E": 0, "s": 0, "u": 0, "z": 0, "e": 1, "f": 1, "l": 1, "i": 2}  # 2: an optional value, attached only
SED_LONG = {
    "binary": ("b", 0), "debug": ("D", 0), "expression": ("e", 1), "file": ("f", 1), "follow-symlinks": ("F", 0),
    "help": ("h", 0), "in-place": ("i", 2), "line-length": ("l", 1), "null-data": ("z", 0), "posix": ("p", 0),
    "quiet": ("n", 0), "regexp-extended": ("r", 0), "sandbox": ("S", 0), "separate": ("s", 0), "silent": ("n", 0),
    "unbuffered": ("u", 0), "version": ("v", 0), "zero-terminated": ("z", 0),
}  # fmt: skip
SED_SPACE = " \t\n\v\f\r"  # isspace in the C locale
SED_DIGITS = "0123456789"
SED_PLAIN = "=dDFgGhHnNpPzx"  # commands that take nothing
# An expansion in a word: the guard knows its value only when the command sets it.
# A setter given a name bash builds (declare "$R=x", read "$n", printf -v "$n"), or eval.
SETTER_BUILT = re.compile(
    r"(?<![\w./-])(?:(?:declare|typeset|local|export|readonly)\b[^;&|<>\n]*\s[\"']?[$`][^\s=]*="
    r"|(?:read|mapfile|readarray|unset)\b[^;&|<>\n]*\s[\"']?[$`]|printf\b[^;&|<>\n]*\s-\w*v\s*[\"']?[$`]|eval\b)"
)
SED_VAR = re.compile(re.escape(SUBST) + r"|\$\{([A-Za-z_]\w*)\}|\$\{[^}]*\}?|\$([A-Za-z_]\w*)|\$[0-9@*#?$!-]")


class SedProgram:
    """What one sed script does: e (it runs text as a shell command, an e
    command or s///e flag), the files it writes (w, W, s///w) and reads (r,
    R), and the text it adds (a, i and c text, s replacements)."""

    def __init__(self):
        self.e, self.w, self.r, self.added = False, [], [], []
        self.ok = True  # False: sed refuses it (the w files before the error are still made)


@functools.lru_cache(maxsize=64)  # each caller of one command reads the same scripts
def sed_program(text):
    """TEXT (sed's -e scripts joined by newlines) read as compile.c reads a
    script, byte by byte as in the C locale (a UTF-8 locale refuses a
    delimiter that is not ASCII and reads every other script alike; a
    locale whose characters may end in a 0x5C byte, GBK or Big5, is not
    modeled, and none is installed): a
    SedProgram, ok False where sed refuses it or reads it some way this does
    not follow. A script sed refuses runs no command (sed compiles every
    script before it reads a line), but each w file compiled before the
    error is already made (opened for writing): those stay in w."""
    s = text.encode("utf-8", "surrogatepass").decode("latin-1")
    n, pos, prog = len(s), 0, SedProgram()
    refused = SedProgram()

    def back(x):  # a file name or text, as the command wrote it
        return x.encode("latin-1").decode("utf-8", "replace")

    def get():  # inchar: the next byte, or None at the end
        nonlocal pos
        if pos >= n:
            return None
        pos += 1
        return s[pos - 1]

    def unget(ch):  # savchar
        nonlocal pos
        if ch is not None:
            pos -= 1

    def nonblank():  # in_nonblank
        ch = get()
        while ch is not None and ch in " \t":
            ch = get()
        return ch

    def integer(ch):  # in_integer: the digits from CH on
        while ch is not None and ch in SED_DIGITS:
            ch = get()
        unget(ch)

    def upto(delim, regex=False):  # match_slash: the text up to DELIM, or None
        # A backslash keeps the next byte. In a regex, a [...] bracket holds
        # the delimiter as text: a ] first (after [ or [^) is text, [:..:],
        # [.x.] and [=x=] nest, and a backslash in it is text.
        if delim is None or delim == "\n":
            return None  # sed: unterminated
        out = []
        ch = get()
        while ch is not None and ch != "\n" and ch != delim:
            if ch == "\\":
                ch = get()
                if ch is None:
                    break
                out.append("\\")
            elif ch == "[" and regex:
                out.append(ch)
                ch = get()
                for lead in "^]":
                    if ch == lead:
                        out.append(ch)
                        ch = get()
                while ch is not None and ch != "\n" and ch != "]":
                    if ch == "[" and pos < n and s[pos] in ":.=":
                        end = s[pos] + "]"
                        out.append(ch)
                        out.append(get())  # the class's : . or =
                        ch = get()
                        while ch is not None and ch != "\n" and not (ch == end[0] and pos < n and s[pos] == "]"):
                            out.append(ch)
                            ch = get()
                        if ch is None or ch == "\n":
                            break
                        out.append(ch)
                        ch = get()  # the ] of the class
                    out.append(ch)
                    ch = get()
                if ch is None or ch == "\n":
                    break
            out.append(ch)
            ch = get()
        if ch == "\n":
            unget(ch)
        return "".join(out) if ch == delim else None

    def line(lead):  # read_text: to an unescaped newline; a backslash keeps the next byte
        out = [] if lead == "\n" else [lead]
        ch = get()
        while ch is not None and ch != "\n":
            if ch == "\\":
                ch = get()
                if ch is not None:
                    out.append("\\")
            if ch is None:
                break
            out.append(ch)
            ch = get()
        return back("".join(out))

    def filename():  # read_filename: the rest of the line, from its first non-blank byte
        out = []
        ch = nonblank()
        while ch is not None and ch != "\n":
            out.append(ch)
            ch = get()
        return back("".join(out))

    def label():  # read_label: to a blank, newline, ;, } or # (read next)
        out = []
        ch = nonblank()
        while ch is not None and ch not in " \t\n;}#":
            out.append(ch)
            ch = get()
        unget(ch)
        return "".join(out)

    def ends():  # read_end_of_cmd
        ch = nonblank()
        if ch is not None and ch in "}#":
            unget(ch)
            return True
        return ch is None or ch in "\n;"

    def fail():  # sed refuses the script: what it made before the error
        refused.ok, refused.w = False, list(prog.w)
        return refused

    def address(ch):  # compile_address: True (one), False (none), None (sed refuses it)
        if ch is not None and ch in "/\\":
            if upto(get() if ch == "\\" else ch, regex=True) is None:
                return None
            ch = nonblank()
            while ch is not None and ch in "IM":
                ch = nonblank()
            unget(ch)
            return True
        if ch is None:
            return False
        if ch in SED_DIGITS:
            integer(ch)
            ch = nonblank()
            if ch == "~":
                integer(nonblank())
            else:
                unget(ch)
            return True
        if ch in "+~":
            integer(nonblank())
            return True
        return ch == "$"

    while True:
        ch = get()
        while ch is not None and (ch == ";" or ch in SED_SPACE):
            ch = get()
        if ch is None:
            return prog
        addressed = address(ch)
        if addressed is None:
            return fail()
        if addressed:
            ch = nonblank()
            if ch == ",":
                if not address(nonblank()):
                    return fail()
                ch = nonblank()
        if ch == "!":
            ch = nonblank()
            if ch == "!":
                return fail()
        if ch is None or (addressed and ch in "#:}"):
            return fail()
        if ch == "#":
            while ch is not None and ch != "\n":
                ch = get()
        elif ch in "v{":
            if ch == "v":
                label()
        elif ch == "}":
            if not ends():
                return fail()
        elif ch in "aice":
            # Text to an unescaped newline (an e's is the command it runs),
            # after a backslash or on the same line; a\ at the end leaves it
            # empty (the next -e script's first line, joined here).
            cmd, ch = ch, nonblank()
            if cmd == "e":
                prog.e = True
                if ch is None or ch == "\n":
                    continue
            elif ch is None:
                return fail()
            if ch == "\\":
                ch = get()
            else:
                unget(ch)
                ch = "\n"
            text = "" if ch is None else line(ch)
            if cmd != "e":
                prog.added.append(text)
        elif ch in ":Tbt":
            if not label() and ch == ":":
                return fail()
        elif ch in "QqLl":
            ch = nonblank()
            if ch is not None and ch in SED_DIGITS:
                integer(ch)
                ch = nonblank()
            if ch is not None and ch in "}#":
                unget(ch)
            elif ch is not None and ch not in "\n;":
                return fail()
        elif ch in SED_PLAIN:
            if not ends():
                return fail()
        elif ch in "rRwW":
            f = filename()
            if not f:
                return fail()
            (prog.r if ch in "rR" else prog.w).append(f)
        elif ch in "sy":
            cmd, delim = ch, get()
            parts = [upto(delim, regex=cmd == "s"), upto(delim)]
            if None in parts:
                return fail()
            if cmd == "y":
                if not ends():
                    return fail()
                continue
            prog.added.append(back(parts[1]))
            while True:  # mark_subst_opts
                ch = get()
                if ch is None or ch in "\n;":
                    break
                if ch in "}#":
                    unget(ch)
                    break
                if ch == "e":
                    prog.e = True
                elif ch in SED_DIGITS:
                    integer(ch)
                elif ch == "w":
                    f = filename()
                    if not f:
                        return fail()
                    prog.w.append(f)
                    break
                elif ch == "\r":
                    if get() != "\n":
                        return fail()
                    break
                elif ch not in "iImMpg \t":
                    return fail()
        else:
            return fail()


def sed_argv(words, pi, permute=True, skip=()):
    """One reading of the options of the sed at PI, as getopt_long takes them:
    (scripts [(word index, text)], script files [(word index, path)], option word
    indexes, operand indexes, -i suffixes, the index of the -- that ended
    its options or the word count), or None where sed refuses them. GNU
    getopt takes options after operands too (PERMUTE); with POSIXLY_CORRECT
    set it stops at the first operand."""
    scripts, files, opts, operands, suffixes = [], [], set(), [], []
    i, nw = pi + 1, len(words)
    ended = nw
    while i < nw:
        w = words[i]
        if i in skip:  # a here-string's word: sed's stdin
            i += 1
            continue
        if w == "--":
            opts.add(i)
            operands += [k for k in range(i + 1, nw) if k not in skip]
            ended = i
            break
        if not w.startswith("-") or w == "-":
            if not permute:
                operands += [k for k in range(i, nw) if k not in skip]
                break
            operands.append(i)
            i += 1
            continue
        opts.add(i)
        got = []  # (letter, value, index of the value's word)
        if w.startswith("--"):
            name, eq, val = w[2:].partition("=")
            hits = [name] if name in SED_LONG else [k for k in SED_LONG if k.startswith(name)]
            if not name or not hits or len({SED_LONG[k] for k in hits}) > 1:
                return None  # unknown or ambiguous: sed stops with its usage
            letter, takes = SED_LONG[hits[0]]
            if eq and not takes:
                return None
            if takes == 1 and not eq:
                i = next((j for j in range(i + 1, nw) if j not in skip), nw)  # (a here-string's word is no value)
                if i >= nw:
                    return None
                opts.add(i)
                val = words[i]
            if letter in "hv":  # --help, --version: sed prints and stops, the -e and -f before it compiled
                return scripts, files, opts | set(range(pi + 1, nw)), [], [], nw
            got.append((letter, val, i))
        else:
            k = 1
            while k < len(w):
                c = w[k]
                if c not in SED_SHORT:
                    return None
                if not SED_SHORT[c]:
                    got.append((c, "", i))
                    k += 1
                    continue
                val = w[k + 1 :]
                if not val and SED_SHORT[c] == 1:
                    i = next((j for j in range(i + 1, nw) if j not in skip), nw)  # (a here-string's word is no value)
                    if i >= nw:
                        return None
                    opts.add(i)
                    val = words[i]
                got.append((c, val, i))
                break
        for letter, val, at in got:
            if letter == "e":
                scripts.append((at, val))
            elif letter == "f":
                files.append((at, val))
            elif letter == "i":
                suffixes.append(val or "")
        i += 1
    if not scripts and not files:
        if not operands:
            return None  # no script: sed stops with its usage
        scripts, operands = [(operands[0], words[operands[0]])], operands[1:]
    return scripts, files, opts, operands, suffixes, ended


def sed_assigned(ctx, env=None):
    """The names the command being read sets or unsets (for IFS and HOME):
    env_names, each name the walk keeps a value for, and HOME or IFS where
    the command may set them in a way env_names does not read (touched)."""
    return frozenset(ctx.env_names | set(env or {}) | ctx.touched)


def touched(cmd):
    """HOME and IFS where CMD may set them unread: the name written other
    than as $NAME or ${NAME} (HOME[0]=, read HOME, printf -vHOME), or a
    setter given a name bash builds (declare "$R=..", read "$n")."""
    out = {n for n in ("HOME", "IFS") if re.search(r"(?<![\w$])(-[A-Za-z]*)?" + n + r"(?!\w)", re.sub(r"\$\{?" + n + r"(?!\w)", "", cmd))}  # (read -raHOME)
    return frozenset(out | ({"HOME", "IFS"} if SETTER_BUILT.search(cmd) else set()))


# A file named like a sed option that reads a script or edits in place (touch ./-i, > -- -i).
OPTION = r"(?:-[nErsuzbl\d]*[ief]|--(?:in|ex|fi))"
OPTION_FILE = re.compile(r"(?:/|\s--\s+['\"]?|>\s*['\"]?)" + OPTION)
# A value that is, or may join into, such an option (a -n, -- or lone - at its end).
SED_OPTION = re.compile(r"(?:^|\s)(?:" + OPTION + r"|--[ief]|-(?:-|[nErsuzbl\d]*)(?=\s|$))")
OPTION_SET = re.compile(r"(?<![\w$])([A-Za-z_]\w*)\+?=[\\\"']*(?:" + OPTION + ")")  # (X=-i, X=\"-i\")
CHANGING = re.compile(r"BASH\w*|PWD|OLDPWD|REPLY|OPTARG|_")  # names bash itself sets to some text
# What a word's value may be: ok (no text of it starts an option), number (digits alone),
# refs (the names its value holds, judged by their own Origins).
Origin = collections.namedtuple("Origin", "ok number refs")
UNREAD = Origin(False, False, frozenset())
# IFS=, read a b: for that read alone, where a command starts, its value on the same line.
READ_IFS = re.compile(r"""(^|[\n;&|({!]|\b(?:while|until|if|do|then|else)[ \t])[ \t]*IFS=(?:\$?'[^'\w]*(?:\\[tn])?'|"[^"\w$`\\]*"|[^\s\w;&|()<>"'\\$`]*)[ \t]+read(?=[ \t])""")
# IFS= and the like, or its name beside a command that sets the names it is given; exec {IFS}>.
SETS_IFS = re.compile(r"(?<!\$)\{IFS\}|(?<!\w)IFS(?:\s*(?:[-+*/%&|^:]|<<|>>)?=|\s*(?:\+\+|--)|\[)|(?:\+\+|--)\s*IFS(?!\w)")
SUM_DASH = re.compile(r"0[-*?\[]")  # what follows a sum (read as 0) is a word of its own where IFS is a digit
NAMES_IFS = re.compile(r"(?<![\w$])(?<!\$\{)(?:-[A-Za-z]*)?IFS(?!\w)")  # (read -raIFS)
SETTER = re.compile(r"\b(?:read|mapfile|readarray|printf|declare|typeset|local|export|readonly|unset|for|select|getopts|let|eval|wait|coproc)\b")


def sets_ifs(cmd):
    """Whether CMD may set IFS for more than one read."""
    x = re.sub(r"\\\n|[\"'\\]", "", READ_IFS.sub(r"\1read", cmd))
    return SETS_IFS.search(x) is not None or (NAMES_IFS.search(x) is not None and SETTER.search(x) is not None)


# Programs that print names, dates or counts, whatever their arguments: no line starts with a -.
NAMERS = {"ls", "mktemp", "pwd", "dirname", "basename", "realpath", "readlink", "which", "uname", "hostname", "whoami", "nproc", "wc", "seq", "true", "cd", "test", "["}
FILTERS = {"sort", "uniq", "head", "tail"}  # a line of theirs is a line of their input
GIT_NAMERS = {"rev-parse", "ls-files", "merge-base", "hash-object", "rev-list"}


def prints_names(ctx, s, refs):
    """Whether the command S of a $(...) prints only names, dates or numbers, or what echo is
    given (REFS: the names in that are added)."""
    w = s.words
    pi = effective_index(w, program_index(w)) if program_index(w) < len(w) else len(w)
    p, rest = (base(w[pi]), w[pi + 1 :]) if pi < len(w) else ("", [])
    if w[:2] == ["command", "-v"] or p in NAMERS:
        refs.add("*")  # (unknown where the command makes a file named -i)
        return p != "seq" or digits(rest)
    if p in FILTERS:
        return all(re.fullmatch(r"-[A-Za-z]*\d*|\d+", x) for x in rest) and not (any("<" in op for op, _ in s.redirs) or s.herestrings or s.bodies)
    if p == "find":
        return not set(rest) & FIND_ACTIONS and "-printf" not in rest
    if p == "git":
        return git_sub(rest) in GIT_NAMERS or (git_sub(rest) == "diff" and "--name-only" in rest)
    if p == "grep":
        filters = s.sep in ("|", "|&") and not has_opt(rest, ("-o", "--only-matching", "-e", "-f")) and sum(not x.startswith("-") for x in rest) == 1
        return filters or has_opt(rest, ("-l", "--files-with-matches", "-L", "--files-without-match", "-c", "--count"))
    if p == "date":
        return not any(re.search(r"\+-|\s-", x) for x in rest)
    if p in ("echo", "printf"):
        for i in range(pi + 1, len(w)):
            got = word_origin(ctx, s, i)
            if not got.ok or "\\" in w[i].replace("\\n", ""):
                return False
            refs |= got.refs
        return True
    return False


def digits(words):
    return all(x.isdecimal() for x in words)


def prints_digits(ctx, subs):
    """Whether each $(...) of a word, SUBS their commands, prints digits alone: wc -l < f, .. | wc -l, grep -c
    x f, seq 1 9, grep -n x f | head -1 | cut -d: -f1 (one file: no name before the number)."""
    starts = [k for k, x in enumerate(subs) if not x.sep]
    if len(starts) > 1:
        return all(prints_digits(ctx, subs[a:b]) for a, b in zip(starts, [*starts[1:], None]))
    if not subs or ctx.renames or any(x.sep != "|" for x in subs[1:]):
        return False

    def several(x):  # (an unquoted name the command sets to a list of files)
        names = (m[1] or m[2] for i in x.split_words for m in SED_VAR.finditer(x.words[i]))
        return any(t is None or re.search(r"\s", t) for n in names for t in ctx.texts.get(n, ()))  # (None: a text not known)

    def grep(x, flag):
        ops = [y for y in x.words[1:] if not y.startswith("-") and not y.isdecimal()]
        short = "".join(y[1:] for y in x.words[1:] if re.fullmatch(r"-[A-Za-z]+\d*", y))
        return x.words[:1] == ["grep"] and not (x.glob_words or several(x)) and flag in short and len(ops) <= 2 and not set(short) & set("rRHoef") and not any(y.startswith("--") for y in x.words)

    last = subs[-1].words
    if last[:1] == ["wc"]:
        return len(last) == 2 and re.fullmatch(r"-[lwcm]", last[1]) is not None
    if last[:1] == ["seq"]:
        return len(subs) == 1 and digits(last[1:])
    if last[:1] == ["cut"]:
        inner = subs[:-1]
        while len(inner) > 1 and inner[-1].words[:1] in (["head"], ["tail"]) and all(re.fullmatch(r"-n?\d*|\d+", y) for y in inner[-1].words[1:]):
            inner = inner[:-1]
        return sorted(last[1:]) == ["-d:", "-f1"] and bool(inner) and grep(inner[-1], "n")
    return grep(subs[-1], "c")


def word_origin(ctx, s, i, w=None, here=()):
    """The Origin of word I of segment S, or of W, its part that is the value."""
    whole = s.words[i]
    w = whole if w is None else w
    refs, ok = set(), SED_OPTION.search(SED_VAR.sub("", w)) is None and not (i in s.plain_words and i in s.var_words | s.split_words)  # (\$$g: a $, then $g)
    subs = getattr(s, "subs", {}).get(i, [])
    for m in SED_VAR.finditer(w):
        x = m.group()
        name = re.fullmatch(r"\$(\w+)|\$\{(\w+)(?:%[^}$`]*)?\}", x)  # (${X%.md} may lose its end; ${X#..} is another text)
        if x == SUBST:
            ok = ok and bool(subs) and not ctx.renames and all(prints_names(ctx, y, refs) for y in subs)
        elif x in ("$@", "$*", "${@}", "${*}"):
            refs.add("@")
        elif name and "_" not in (name[1], name[2]):
            n = name[1] or name[2]
            refs.add("@" if n.isdecimal() else n)
        elif x not in ("$#", "$?", "$$", "$!"):
            ok = False
    if i in s.tilde_words and w.startswith("~"):
        refs |= {"HOME", "OLDPWD", "PWD"}
    if i in s.glob_words and re.search(r"[*?\[{(]", w):
        if re.search(r"[@!+*?]\(", w) or ("-" in w and re.search(r"[\[{]", w)):
            ok = False
        elif w[0] in "*?[":  # (a file named like an option matches)
            refs.add("*")  # (no name bash sets: unknown where the command makes such a file)
            try:
                ok = ok and bool(here) and all(b != UNKNOWN_DIR and not any(x.startswith("-") for x in os.listdir(b)) for b in here)
            except OSError:
                ok = False
    number = (w.isdecimal() and w.isascii()) or re.fullmatch(r"\{[0-9]+\.\.[0-9]+\}", w) is not None or (w == SUBST and prints_digits(ctx, subs))
    return Origin(ok, number, frozenset(refs))


def collect_sets(ctx, segs, where, unread, real):
    """Add to ctx.sets each place SEGS sets a name: NAME=VALUE before a program or an operand (env,
    export), a loop's list, read and its kin, ${X:=..}, an array; and what the positionals hold
    ("@": a function's call, set --, bash -c CODE ..)."""
    for sg in segs:
        if sg.parent is not None:
            subs = sg.parent[0].__dict__.setdefault("subs", {})
            subs.setdefault(sg.parent[1], []).append(sg)
    ctx.any_set = ctx.any_set or unread

    def put(name, origin, text=None):
        got = ctx.sets.setdefault(name, [])
        if origin not in got:
            got.append(origin)
        ctx.texts.setdefault(name, set()).add(text)

    functions = ctx.functions | defined_functions(segs)
    for n, s in enumerate(segs):
        w, pi, here = s.words, program_index(s.words), where.get(id(s), ())
        ei = effective_index(w, pi) if pi < len(w) else pi
        p = base(w[ei]) if ei < len(w) else ""
        flags = "".join(x[1:] for x in w[ei + 1 :] if re.fullmatch(r"-[A-Za-z]+", x)) if p in SETTERS else ""
        setter = p in SETTERS | {"eval", "printf", "mapfile", "readarray", "getopts", "builtin", "command"}
        if real and ((p in ("declare", "typeset", "local") and "n" in flags) or (setter and SETTER_BUILT.search(" ".join(w)))):
            ctx.any_set = True
        if real and p in ("source", ".", "trap"):
            ctx.sourced = True
            ctx.option_file = ctx.option_file or (p == "trap" and any("=" in x for x in w))
        for i, x in enumerate(w):
            if i > ei and (p in SHELLS or p == "ssh"):
                break  # (its code is read as a command of its own)
            m = re.match(r"([A-Za-z_]\w*)(\[[^\]]*\])?\+?=", x)
            if m and not (m[1] == "IFS" and i < ei and p == "read"):  # (IFS= read: for that read alone)
                array = m[2] or (m.end() == len(x) and i == len(w) - 1 and n + 1 < len(segs) and segs[n + 1].sep == "(")
                sums = p == "let" and i > ei  # (let n=a-1: a number)
                plain = not (sums or array or set(flags) & set("luc") or "+=" in m[0] or (ei < len(w) and p not in SETTERS))  # (X=a sed "$X": bash reads $X first)
                put(m[1], Origin(True, True, frozenset()) if sums else UNREAD if array or set(flags) & set("luc") else word_origin(ctx, s, i, x[m.end() :], here), x[m.end() :] if plain and i not in s.plain_words else None)
            for name in re.findall(r"\$\{(\w+)(?:\[[^\]]*\])?:?=", x):
                put(name, UNREAD)
        if set(flags) & set("luc"):
            for x in w[ei + 1 :]:
                put(x, UNREAD)
        for name, vals in loop_vars(w):
            for i in range(len(w) - len(vals), len(w)) if vals else ():
                put(name, word_origin(ctx, s, i, None, here), None if i in s.glob_words | s.plain_words else w[i])
            if vals is None:
                put(name, Origin(True, False, frozenset("@")))
        for x in w[ei + 1 :] if p == "read" else ():
            if m := re.fullmatch(r"-[a-z]*a(\w+)", x):  # (read -raNAME)
                put(m[1], UNREAD)
        if p != "unset":
            for name in shellpath.read_names(w, ei) or (["REPLY"] if p == "read" else []):
                put(name, UNREAD)
        args = []  # the words that become positionals
        if p in functions:
            args = range(ei + 1, len(w))
        elif p == "set":
            k = w.index("--") + 1 if "--" in w else ei + 1
            args = range(k + (w[k : k + 1] == ["-"]), len(w)) if "--" in w or w[k : k + 1] == ["-"] or not "".join(w[k : k + 1]).startswith(("-", "+")) else []
        for j in range(ei, len(w)):
            c = next((k for k in range(j + 1, len(w)) if re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*" if base(w[j]).endswith("sh") else "-c", w[k])), None) if base(w[j]) in SHELLS else None
            if c is not None:
                args = range(c + 1, len(w))
                if {"xargs", "parallel"} & {base(x) for x in w[:j]}:
                    put("@", UNREAD)
                args = args[1:]
                break
        for i in args:
            put("@", word_origin(ctx, s, i, None, here))


def names_file(ctx, origin, seen=None):
    """Whether a word of ORIGIN holds no option: neither its text nor a value of a name in it, at
    any place the command sets one. (A name it never sets comes from outside: a file's, or empty.)
    SEEN: the names already read, for the whole answer (one that may be an option ends it)."""
    if not origin.ok or ((ctx.any_set or ctx.option_file or ctx.ifs) and origin.refs):
        return False
    seen = set() if seen is None else seen
    new = origin.refs - seen
    seen |= new
    return all(names_file(ctx, o, seen) for n in new for o in ctx.sets.get(n, ()))


def one_text(ctx, name, seen=None):
    """Whether the command sets NAME to one text wherever it does, and so each name in that text.
    SEEN: the answer for each name already read (False while it is: a name set from itself), so
    each is read once."""
    seen = {} if seen is None else seen
    if name in seen:
        return seen[name]
    texts, seen[name] = ctx.texts.get(name, set()), False
    seen[name] = not texts or (len(texts) == 1 and None not in texts and all(one_text(ctx, m[1] or m[2] or "", seen) for m in SED_VAR.finditer(next(iter(texts)))))
    return seen[name]


MAX_VALUES = 1500  # how many words value_hits judges in one command, about a second's work


def value_hits(ctx, w, here, env):
    """Whether W, a word of a sed -i with one value of a name written in, is a file the path check
    guards: each judged once, and past MAX_VALUES taken for one."""
    known = [(n, (env or {}).get(n), *map(tuple, (ctx.maybe.get(n, ()), ctx.filled.get(n, ())))) for n in ["HOME", *re.findall(r"\$\{?(\w+)", w)]]
    key = (w, tuple(here), tuple(known))
    if key not in ctx.values:
        ctx.values[key] = len(ctx.values) >= MAX_VALUES or bool(protected_word(w, ctx, here, env))
    return ctx.values[key]


def settled(ctx, s, i, env, here):
    """Whether the path check sees every file word I of segment S may name: each name in it holds
    one text the walk knows, or a few written out, none of them (or of the pieces and matches
    bash makes of an unquoted one) a file the check would miss."""
    w = s.words[i]
    for name in dict.fromkeys(m[1] or m[2] or "" for m in SED_VAR.finditer(w)):
        texts, now = ctx.texts.get(name, set()), expand_home(f"${name}", ctx, env)
        if "$" not in now and one_text(ctx, name) and not ctx.sourced:
            vals = {now}
        elif ctx.sourced or None in texts or not 0 < len(texts) <= 8 or any("$" in x for x in texts):
            return False
        else:
            vals = {expand_home(x, ctx, env) for x in texts}
        vals |= set(ctx.maybe.get(name, []))  # ([ -d x ] && X=..: what it held before, or nothing)
        if len(vals) > 1:
            if any(value_hits(ctx, re.sub(r"\$\{?" + name + r"(?!\w)\}?", lambda _, v=v: v, w), here, env) for v in vals):
                return False
        if any(re.search(r"\s|[*?\[]" if i in s.split_words else r"\n", v) for v in vals):
            return False
    return True


def is_number(ctx, name):
    """Whether NAME, which the command sets, holds digits alone at every place it does."""
    return not (ctx.any_set or ctx.sourced or CHANGING.fullmatch(name)) and all(o.number for o in ctx.sets[name])


def sed_read(ctx, s, k, env, here, end=None):
    """SedRead of the sed at word K of segment S (its words up to END), once
    per call: kind_of, check_sed, protected_names and the needs-you check
    each ask."""
    marks = (frozenset(s.var_words), frozenset(s.split_words), frozenset(s.glob_words), frozenset(s.herestrings), frozenset(s.arith_words), frozenset(s.tilde_words), frozenset(s.plain_words), frozenset(s.late_words), frozenset(s.dollars.items()))
    assigned = sed_assigned(ctx, env) - {"IFS"}  # (grows as the walk reads nested text)
    assigned |= {"IFS"} if ctx.any_set or ctx.ifs else set()
    key = (tuple(s.words[:end]), k, marks, tuple(sorted((env or {}).items())), tuple(here), assigned)
    built = (s.var_words | s.glob_words | s.tilde_words) & set(range(k + 1, len(s.words[:end])))
    named = frozenset(i for i in built if names_file(ctx, word_origin(ctx, s, i, None, here)))
    args = s.words[k + 1 : end]
    ends = k + 1 + (len(args) - 1 - args[::-1].index("--") if "--" in args else len(args))  # (only a word before a -- may be an option)
    asks = any(x.startswith("-") and "i" in x for x in args)  # (only an edit in place asks)
    held = frozenset(i for i in named if asks and i < ends and settled(ctx, s, i, env, here))
    numbers = frozenset(n for n in ctx.sets if is_number(ctx, n))
    summed = frozenset(i for i in built if prints_digits(ctx, getattr(s, "subs", {}).get(i, [])))
    key = (*key, named, held, numbers, summed)
    if key not in ctx.sed_reads:
        ctx.sed_reads[key] = SedRead(s.words[:end], k, assigned, s, here, ctx.home, named, held, numbers, summed)
    return ctx.sed_reads[key]


def sed_backups(r, words):
    """The files the sed -i of SedRead R renames its operands to: each * in a
    suffix is the operand as written (folders too), else operand + suffix."""
    return [(i, suf.replace("*", words[i]) if "*" in suf else words[i] + suf) for suf in r.suffixes if suf for i in r.operands]


class SedRead:
    """What the sed at PI may do, over every reading of its options and every
    script word value: bad (a reading the guard cannot follow,
    why says which), e, w, r, added (SedProgram's), files (-f script
    files), stdin (a script read from stdin, a /dev or /proc file or a
    process substitution), scripts, opts, operands (word indexes), inplace,
    suffixes (-i's). SEG: the segment's word marks (Seg: var_words,
    split_words, glob_words, tilde_words, herestrings); HERE: the folders it may stand in;
    HOME: what ~ names; ASSIGNED: the names the command sets (sed_assigned); NAMED: the
    built words that hold no option (names_file); SETTLED: those of them whose every value the
    path check sees; NUMBERS: the names that hold digits alone; SUMMED:
    the words whose every $(...) prints digits."""

    def __init__(self, words, pi, assigned=frozenset(), seg=None, here=(), home=None, named=frozenset(), settled=frozenset(), numbers=frozenset(), summed=frozenset()):
        self.bad = self.e = self.inplace = self.stdin = self.sandbox = False
        self.built = ""  # a word bash builds before the --: it may be an option
        self.ended = len(words)
        self.why = ""
        self.expanded = False  # why is that a script word is built from an expansion
        self.unread = False  # its script is not read (--sandbox), so what it adds is not known
        self.w, self.r, self.added, self.files, self.suffixes = [], [], [], [], []
        self.scripts, self.opts, self.operands = set(), set(), set()
        self.reads_stdin = True  # (some reading of sed has no file, or a -)
        var, split, glob = (set(), set(), set()) if seg is None else (seg.var_words, seg.split_words, seg.glob_words)
        tilde = set() if seg is None else seg.tilde_words
        skip = set(seg.herestrings) if seg is not None else set()
        reads = [sed_argv(words, pi, skip=skip), sed_argv(words, pi, permute=False, skip=skip)]
        if reads[0] is None:  # sed (options permuted, as by default) stops here: refused as unreadable
            self.bad, self.why = True, "its options are ones sed refuses or the guard does not read (or it has no script)"
            return
        # An unquoted brace expansion makes more words than the guard sees:
        # options before the --, and a script and files from a script word.
        braced = set(range(pi + 1, reads[0][5])) | {i for got in reads if got for i, _ in got[0]}
        if any(k in glob and "{" in words[k] and re.search(r",|\.\.", words[k]) for k in braced):
            self.bad, self.why = True, "a brace expansion bash splits into words"
            return
        # A word bash builds at run time (an expansion, a substitution, a
        # glob) before -- may be an option (X=-i, a * matching a file named
        # -i, -e from a file): refused unless its first byte is fixed (text,
        # a glob starting with text, a $HOME the command never sets, ~user),
        # and, unquoted, unless HOME is its one expansion and IFS is kept.
        self.ended = dd = reads[0][5]  # the -- that ends the options (never -f's value)
        own = {i for got in reads if got for i, _ in got[0] + got[1]}  # script and -f words: their own rules
        if sandboxed(words, pi, var):  # ("$X" S FILE: with X=-i the script is S; before one word alone, no file is left to edit)
            own -= {i for got in reads if got and len(got[3]) > 1 for i, _ in got[0] if i not in got[2]}
        edits = any(got and got[4] for got in reads)
        for k in sorted({i for got in reads if got and got[4] for i in got[3]} & (set() if seg is None else seg.plain_words)):
            # ('a$b/'"$f", after a -- too: the path check gives that $b the variable's value; a name
            # it has no value for stays the text it is, as in 'routes.$id.tsx', but behind it a .. is not followed)
            tail = "" if k in seg.late_words else text_tail(words[k], seg.dollars.get(k, 0))
            if not tail or re.search(r"(?<!\.)\.\.(?!\.)", tail) or {a or b for a, b in SED_VAR.findall(tail)} & (assigned | {"HOME", "PWD"}):
                self.built = f"{words[k].replace(SUBST, '$(...)')} holds a $ that is text, so the guard cannot follow the path"
        for k in sorted((var | glob | tilde) & set(range(pi + 1, dd)) - own - skip):
            w = words[k]
            # Its literal head: the text before its first expansion (or glob
            # byte; a $((...)) is digits, and sed refuses -5). Fixed when that
            # is text and not a -, or when it starts with a $HOME the command
            # never sets (the real home starts with /). Unquoted, bash splits
            # it: fixed only when HOME is its one expansion and IFS is kept.
            marks = [m.start() for m in SED_VAR.finditer(w)]
            if k in glob:
                marks += [g.start() for g in re.finditer(r"[*?[]", w)][:1]
            if k in tilde and not w.startswith("~"):
                marks += [w.index("~")]  # NAME=~..: its head is NAME=
            elif k in tilde:
                # ~ and ~/x: $HOME's value; ~user: that user's home; ~+, ~-,
                # ~N: a folder the command moved through.
                user = re.match(r"~([A-Za-z_][\w.-]*)?(/|$)", w)
                marks += [0] if user is None or (user.group(1) is None and "HOME" in assigned) else []
            head = w[: min(marks + [len(w)])]
            names = [m.group(1) or m.group(2) for m in SED_VAR.finditer(w)]
            at_home = "HOME" not in assigned and re.match(r"\$(HOME(?!\w)|\{HOME\})", w) is not None  # ($HOMEX: touched marks HOME too)
            fixed = (bool(head) and not head.startswith("-")) or (at_home and not head)
            lead = k in split and k in seg.arith_words and w.startswith("0-")  # ($((1))-i: an option where IFS is that digit, however it was set)
            if lead or k in split and (("IFS" in assigned and (names or SUM_DASH.search(w))) or any(n != "HOME" for n in names) or (names and not at_home)):
                fixed = False  # bash splits it: any piece may start with -
            # (an edit in place is judged by its files: each must be one the path check sees)
            name = k in (settled if edits else named) and not lead and not ("IFS" in assigned and (k in split or "$*" in w))
            if not fixed and not name:
                how = 'sed --sandbox -- "$script" FILE ..' if any(got and k in dict(got[0]) for got in reads) else "sed -i 's/a/b/' -- \"$f\""
                self.built = f"{w.replace(SUBST, '$(...)')} is built at run time and may be a sed option: put -- before it ({how})"
                break
        self.reads_stdin = all(got is None for got in reads) or any(
            got is not None and (not got[3] or any(words[i] in STDIN_NAMES for i in got[3])) for got in reads
        )  # fmt: skip
        for n, got in enumerate(reads):
            if got is None:
                continue
            scripts, files, opts, operands, suffixes, _ = got
            self.scripts |= {i for i, _ in scripts}
            self.opts |= opts
            self.operands |= set(operands)
            self.suffixes += suffixes
            self.inplace |= bool(suffixes)
            self.files += [f for _, f in files]
            for i, f in files:
                if i in var or i in glob or (f == words[i] and i in tilde and not re.match(r"~(/|$)", f)):
                    self.stdin = True  # a script file named by an expansion (a <(...) too), a glob, ~user or ~N
                    continue
                whole = f == words[i] and i in tilde  # (-f~/x and --file=~/x keep the ~)
                x = home + f[1:] if home and whole and (f == "~" or f.startswith("~/")) else f
                paths = [x] + [os.path.join(b, x) for b in here if b != UNKNOWN_DIR]
                paths = [y for p in paths for y in link_chain(os.path.normpath(p))]
                self.stdin |= x == "-" or any(re.search(r"(^|/)(dev|proc)/", y) for y in paths if y != "/dev/null")  # (/dev/null: an empty script)
            if any(i in glob and re.search(r"[*?[]", t) for i, t in scripts):
                self.bad, self.why = True, "a script word bash may expand as a glob"
            known = {i: counts(t, numbers, i in summed, seg.dollars.get(i, 0)) for i, t in scripts if i in var and t == words[i] and not ("IFS" in assigned and i in split)}
            texts, why = sed_values([(known.get(i) or t, (i in var and not known.get(i)) or (i in tilde and t == words[i])) for i, t in scripts])  # (~root/e.. is /root/e..)
            progs = [] if why or files else [sed_program("\n".join(texts))]
            # (sed itself refuses e, r and w. Split, a script word may hold a -i; a script written out that is none may be
            # an outer shell's '$X'.)
            if sandboxed(words, pi, var) and not {i for i, _ in scripts + files} & split and all(p.ok for p in progs):
                self.unread = self.unread or not progs
                self.added += [x for p in progs for x in p.added]
                self.stdin, self.files, self.sandbox = False, [], True
                continue
            if why:
                self.bad, self.why, self.expanded = True, why, True
                continue
            if files:
                # A script file the guard cannot read sits among the -e
                # scripts: each one read alone. (Text an a, i or c in the
                # file leaves open only hides commands, never adds one.)
                progs = [sed_program(t) for t in texts]
            for p in progs:
                self.w += [f for f in p.w if f not in self.w] if not p.ok else []
            parsed = None if any(not p.ok for p in progs) else progs
            if parsed is None and n == 0:
                # (The POSIXLY_CORRECT reading's script, where sed refuses it, runs nothing.)
                self.bad, self.why = True, self.why or "sed may refuse it, or read it some way the guard does not follow"
            for p in parsed or ():
                self.e |= p.e
                self.w += p.w
                self.r += p.r
                self.added += p.added


def link_chain(path, hops=40):
    """PATH and each path its links lead to, a link at any leading part of
    it resolved in turn (p -> /proc/self/fd makes p/0 /proc/self/fd/0),
    without reading through the guard's own stdin."""
    out = [path]
    while hops:
        hops -= 1
        parts = path.split("/")
        for k in range(1, len(parts) + 1):
            head = "/".join(parts[:k]) or "/"
            if os.path.islink(head):
                try:
                    to = os.readlink(head)
                except OSError:
                    return out
                path = os.path.normpath(os.path.join(os.path.dirname(head), to, *parts[k:]))
                out.append(path)
                break
        else:
            return out
    return out


def text_tail(w, real):
    """Word W from its first $ that is text, behind the REAL ones bash expands and its substitutions."""
    ends = [m.end() for m in SED_VAR.finditer(w)][: real + w.count(SUBST)]
    k = w.find("$", ends[-1] if ends else 0)
    return w[k:] if k >= 0 else ""


def sandboxed(words, pi, var):
    """Whether the sed at PI runs under --sandbox, where sed refuses a script with an e, r or w
    before it runs: the option among the plain flags that come first."""
    for k in range(pi + 1, len(words)):
        if words[k] == "--sandbox" and k not in var:
            return True
        if not re.fullmatch(r"-[nErsuz]+|--posix|--debug", words[k]):
            return False
    return False


def counts(w, numbers, summed, dollars):
    """Script word W with a 0 for each variable of NUMBERS and (SUMMED) each $(...), where it is
    only line numbers and commands of one letter that take no text ($a,$((a+5))p; a $((..))
    stands as 0 already): whatever the digits are, it reads, prints or drops lines. Else "".
    DOLLARS: how many of its $ bash expands; any other is quoted text ("$a,\\$p": the last line)."""
    found = [m for m in SED_VAR.finditer(w) if (summed if m.group() == SUBST else (m[1] or m[2]) in numbers)]
    if sum(m.group() != SUBST for m in found) != dollars:
        return ""
    for m in reversed(found):
        w = w[: m.start()] + "0" + w[m.end() :]
    return w if re.fullmatch(r"(?:[0-9,+~!\s;{}pPdDqQ=nNgGhHxlz]|\$(?![\w{(@*?#$!\[-])|\$(?=[pPdDqQ=]\W*$))+", w) else ""


def sed_values(words):
    """(the sed script WORDS [(text, holds an expansion bash makes)] as sed
    gets them, or [] and why the guard cannot read them). A script built
    from an expansion ($NAME, ${...}, $(...), `...`) is one the guard cannot
    read, whatever the value: bash sets some itself ($_, $REPLY, ${X:=..}),
    and the guard would have to model every way a value is made. A $ in
    quotes is text, read as sed reads it."""
    if any(v for _, v in words):
        return [], "it is built from an expansion ($NAME, ${...}, $(...)), text the guard cannot read: write the value into the script"
    return [t for t, _ in words], ""


def launched_segs(s, pi, ei):
    """(segment, program index) for each program the find, xargs or env -S at
    EI of segment S runs that the stdin rules read (a shell, an interpreter,
    ed, xargs, parallel, find, env): over its own words (find's up to its ;),
    with S's here-string carried to its end. env -S's string is split as env
    splits it and lexed as its own segment."""
    if not 0 <= ei < len(s.words):
        return []
    words, prog, out = s.words, base(s.words[ei]), []

    def carry(sub, last):
        if 0 <= s.herestring and s.herestring > last:  # (find .. -exec sh \; <<< x; env -S 'bash -s' <<< x)
            sub.words = sub.words + [words[s.herestring]]
            sub.herestrings = {len(sub.words) - 1}
        return sub

    if prog in ("find", "xargs"):
        # (an xargs child reads /dev/null, unless xargs reads its words from -a FILE)
        own_stdin = prog == "find" or any(re.match(r"-[^-]*a|--a", w) for w in words[ei + 1 : next(iter(launch_starts(words, ei)), None) or len(words)])
        for k in (k for k in launch_starts(words, ei) if k is not None):
            e = effective_index(words, k)
            p = base(words[e])
            if p in SHELLS | {"xargs", "parallel", "find", "ed", "ex"} or CODE.match(p) or shellish(p) or any(base(words[j]) == "env" for j in range(k, e + 1)):
                sub = copy.copy(s)
                end = find_exec_end(words, k) if prog == "find" else len(words)
                sub.words = words[:end]
                if not own_stdin:
                    sub.sep, sub.herestrings = "", set()
                out.append((carry(sub, end - 1) if own_stdin else sub, k))
    for k in (k for k in range(pi, min(ei + 1, len(words))) if base(words[k]) == "env"):
        texts = env_s_texts(words, k, skip=s.herestrings)
        for text in texts:
            lexed = [g for g in shellpath.lex(text)[0] if g.words][:1] if len(text) < 1 << 15 else []
            for sub in lexed:
                sub.sep, sub.redirs, sub.herestrings = s.sep, s.redirs, set()
                out.append((carry(sub, -1), 0))
        if texts:
            break
    return out


def shellish(w):
    """Whether the program word W names a shell, or a pattern bash may expand
    to one ({sh,}, /bin/s?)."""
    if base(w) in SHELLS:
        return True
    if not re.search(r"[{*?[]", w) or len(w) > 256:
        return False
    return any(base(x) in SHELLS or any(fnmatch.fnmatchcase(n, base(x)) for n in SHELLS) for x in brace_words(w)[:64])


def parallel_env_set(ctx, segs):
    """Whether the command sets PARALLEL or PARALLEL_HOME, where GNU parallel
    reads default options (an assignment, +=, or a builtin's operand: export,
    read, printf -v, declare); a mention of the word sets nothing."""
    if any(re.match(r"(\w+=)*PARALLEL(_HOME)?\+?=", w) or re.search(r"\$\{PARALLEL(_HOME)?:?=", w) for w in ctx.all_words):
        return True  # (PARALLEL=.., +=, ${PARALLEL=..}, ${PARALLEL:=..})
    if any(a in ("for", "select") and re.fullmatch(r"PARALLEL(_HOME)?", b) for a, b in zip(ctx.all_words, ctx.all_words[1:])):
        return True
    setters = {"export", "read", "printf", "declare", "typeset", "local", "readonly", "mapfile", "readarray", "getopts"}
    return any(program_index(sg.words) < len(sg.words) and base(sg.words[program_index(sg.words)]) in setters and any(re.fullmatch(r"(-\w*v)?PARALLEL(_HOME)?", w) for w in sg.words) for sg in segs)


def find_built_option(s, ei, k):
    """Whether a start point of the find at EI (before word K) is one bash
    builds from an expansion that leads it ("$d", not "$PWD" or ./"$d"), which
    may be -files0-from with a list after it: another start point follows, or
    bash splits it (unquoted)."""
    words = s.words
    stop = next((j for j in range(ei + 1, k) if words[j][:1] in ("-", "(", "!")), k)
    for i in range(ei + 1, stop):
        led = i in s.var_words and re.match(r"[$`]|" + re.escape(SUBST), words[i]) and not re.match(r"\$(PWD|HOME)(?!\w)|\$\{(PWD|HOME)\}", words[i])
        if led and (i + 1 < stop or i in s.split_words):
            return True
    return False


def launches_runner(s, pi, depth=0):
    """Whether a program the command at PI of S launches, at any depth (find
    -exec env -S 'bash -s'), reads stdin as code: a here-string and heredoc
    fed to S reach it."""
    words = s.words
    if depth > 4 or pi >= len(words):
        return depth > 4
    for sub, k in launched_segs(s, pi, effective_index(words, pi)):
        if base(sub.words[effective_index(sub.words, k)]) in RUNNERS or launches_runner(sub, k, depth + 1):
            return True
    return False


def parallel_end(words, ei):
    """The index of the GNU parallel at EI's first ::: (or the end)."""
    return next((k for k in range(ei + 1, len(words)) if words[k].startswith(":::")), len(words))


def parallel_options_end(words, ei):
    """Where the options of the GNU parallel at EI end: at its command word,
    or at its first ::: where the guard cannot place one."""
    end = parallel_end(words, ei)
    pos = parallel_command(words, ei, end)
    return min(pos) if len(pos) == 1 else end


def launch_starts(words, ei):
    """Where the xargs or find at EI starts each program it runs (xargs's one,
    find's after each -exec), None where xargs's cannot be placed."""
    if base(words[ei]) == "xargs":
        return [xargs_program(words, ei)[0]]
    return [k + 1 for k in range(ei + 1, len(words) - 1) if words[k] in FIND_EXEC]


def launched(words, ei):
    """The word indexes of the programs the xargs or find at EI runs (past
    their wrappers), None among them where the guard cannot tell, or where
    one is itself a launcher (xargs, find, parallel): every sed there counts."""
    out = [None if k is None else effective_index(words, k) for k in launch_starts(words, ei)]
    return [None if k is None or base(words[k]) in ("xargs", "find", "parallel") else k for k in out]


def xargs_runs_input(words, ei):
    """Whether the xargs at EI runs its input as code: its program (past its
    wrappers; a bare one, xargs nice, is its own) runs a word it is given
    (xargs env -S, find -exec), is a shell with no script or code (the input
    is it) or whose code holds the replace string, or cannot be placed."""
    runs, token = xargs_program(words, ei)
    if runs is None:  # (no command at all: xargs runs echo, its input is data)
        return xargs_program(words + ["echo"], ei)[0] is None
    if token and any(token in c for c in shell_code(words, runs)):
        return True  # (xargs -I{} env -S {}, flock L -c {}: the input is a command string)
    k = effective_index(words, runs)  # (xargs nice: nice itself, a runner)
    if any(re.search(r"[$`*?[]", w) or SUBST in w for w in words[runs : k + 1]):
        return True  # (xargs $SHELL -c, xargs "$(command -v sh)": a program the guard cannot name)
    if not shellish(words[k]):
        return base(words[k]) in RUNS_ARGS
    code = shell_code(words, k)
    if not code:  # (xargs sh -c: the first input word is the code; xargs sh: the script, unless one is named)
        return run_file_index(words, k) is None
    return bool(token) and any(token in c for c in code)


def parallel_inputs_data(words, ei):
    """Whether the GNU parallel at EI hands its inputs to its command as data.
    parallel shell-quotes each input (man parallel, QUOTING), so they are data
    only when its command is one simple command with no quote, separator or
    substitution for its shell to read, whose program (past its wrappers) runs
    no word it is given (eval, nice, find -exec, a shell) and is no keyword
    (coproc), not starting with a replacement string ({} runs as written), with
    no uq() and no option defining one (-I, -i, --replace, bundled -kIQ or
    abbreviated --repl=Q, as Getopt::Long reads them; the caller refuses --rpl)."""
    end = next((k for k in range(ei + 1, len(words)) if words[k].startswith(":::")), len(words))
    pos = parallel_command(words, ei, end)
    if len(pos) != 1:
        return False
    k = min(pos)
    for w in words[ei + 1 : k]:
        if long_prefix(w, ("replace",)) or re.match(r"-[^-]*[Ii]", w):
            return False
    if any(re.search(r"[;&|<>()`$'\"\\\n]|uq", w) for w in words[k:end]):
        return False
    cmd = " ".join(words[k:end]).split()
    prog = base(cmd[effective_index(cmd, 0)]) if cmd else ""  # ({} first, a glob or ~: no plain name)
    return bool(re.fullmatch(r"[\w./+-]+", prog)) and prog not in RUNS_ARGS | shellpath.KEYWORDS


def xargs_drops_replace(val):
    """Whether xargs -n VAL drops -I: a number other than 1, read as strtol
    reads it (blanks and a + first); any other value may be 1 and keeps it."""
    m = re.fullmatch(r"[ \t\n\v\f\r]*\+?([0-9]+)", val)
    return bool(m) and int(m.group(1)) != 1


def xargs_reads(words, ei):
    """Whether the xargs at EI runs a program that writes nothing whatever words its input
    adds: xargs sha256sum, xargs -n1 du -sh, xargs -I{} git -C {} log."""
    k, replace = xargs_program(words, ei)
    if k is None:
        return False
    p, rest = base(words[k]), words[k + 1 :]
    if p == "git" and replace and sum(w.count(replace) for w in words[k:]) != 1:
        return False  # (xargs replaces it in every word: -I -1 git log -1 gives git any option)
    if p == "git" and replace and rest[:1] == ["log"]:
        # A range with origin's branch behind or before the input: behind it, a file that --output
        # could name would stand in a folder whose name ends in ..origin; before it, no option starts.
        span, other = re.escape(replace), r"origin/[A-Za-z0-9][\w./-]*"
        held = [w for w in rest[1:] if not re.fullmatch(r"-\d+|--oneline", w)]
        return len(held) == 1 and re.fullmatch(rf"{span}\.\.\.?{other}|{other}\.\.\.?{span}", held[0]) is not None
    if p == "git":
        rest = rest[2:] if rest[:1] == ["-C"] else rest
        if replace and words[k + 1 : k + 3] == ["-C", replace] and rest[:1] == ["log"]:  # its input is the folder alone
            return all(re.fullmatch(r"-\d+|--oneline", w) for w in rest[1:])
        return rest[:1] != [] and rest[0] in GIT_LOOKS
    return p in XARGS_READS


def xargs_program(words, ei):
    """(the index of the program GNU xargs at EI runs, its replace string or
    None), or (None, None) where the guard cannot tell."""
    req, opt = {"arg-file", "delimiter", "max-args", "max-procs", "max-chars", "process-slot-var"}, {"replace", "eof", "max-lines"}
    flags = {"null", "interactive", "no-run-if-empty", "verbose", "exit", "open-tty", "show-limits"}
    i, replace = ei + 1, None
    while i < len(words):
        w = words[i]
        if w == "--":
            i += 1
            break
        if not w.startswith("-") or w == "-":
            break
        if w.startswith("--"):
            name, eq, val = w[2:].partition("=")
            hits = [name] if name in req | opt | flags else [k for k in req | opt | flags if k.startswith(name)]
            if len(hits) != 1:
                return None, None
            if hits[0] in req and not eq:
                i += 1
                val = words[i] if i < len(words) else ""
            if hits[0] == "max-args" and xargs_drops_replace(val):
                replace = None  # -n N drops -I unless N is 1
            if hits[0] == "replace":
                replace = val if eq else "{}"
            if hits[0] == "max-lines":
                replace = None  # a later -L drops -I: xargs appends its input again
            i += 1
            continue
        for j, c in enumerate(w[1:], 1):
            if c in "0oprtx":
                continue
            if c in "adEILnPs":
                val = w[j + 1 :]
                if not val:
                    i += 1
                    val = words[i] if i < len(words) else ""
                replace = val if c == "I" else None if c == "L" or (c == "n" and xargs_drops_replace(val)) else replace
                break
            if c in "eil":
                replace = (w[j + 1 :] or "{}") if c == "i" else None if c == "l" else replace
                break
            return None, None
        i += 1
    return (i, replace) if i < len(words) else (None, None)


def protected_names(segs, ctx, where, env, shell=None, env_at=None):
    """(segment id, word index) -> path for each word naming a protected path;
    a redirect target's index follows the words. A script a segment runs
    (run_file_index) is left out. A word that is code, not a path (python3 -c
    'open(...)'), names one when it holds a protected path's text."""
    out = {}
    for s in segs:
        pi = program_index(s.words)
        here = where.get(id(s), [ctx.cwd])
        opened = (shell or {}).get(id(s), here)  # a redirect: the shell's folder, not a -C's
        env_s = (env_at or {}).get(id(s), env)
        # After --, a word with a leading dash is an operand: a file name.
        dd = s.words.index("--", pi) if "--" in s.words[pi:] else len(s.words)
        ei = effective_index(s.words, pi) if pi < len(s.words) else None
        ran = {run_file_index(s.words, pi), ei, None if ei is None else slot_index(s.words, pi, ei)}
        # The code a shell or interpreter is given (bash -c CODE, python3 -c CODE)
        # is read as a command or searched, not resolved as a path.
        prog = effective_program(s.words, pi) if pi < len(s.words) else ""
        if prog in RUNNERS or CODE.match(prog):
            ran |= {i + 1 for i, x in enumerate(s.words[pi + 1 :], pi + 1) if x in ("-c", "-e", "--eval")}
        scripts = set()
        if prog == "sed":
            # sed's script words and option words are no paths; the files its
            # w commands write are, named at the first script word.
            r = sed_read(ctx, s, effective_index(s.words, pi), env_s, here)
            scripts = (r.scripts | r.opts) - r.operands  # an operand in either reading is a path
            for f in r.w if r.scripts else ():
                hit = protected_word(f, ctx, here, env_s, False, target=True)  # sed's w makes the file
                if hit:
                    out[(id(s), min(r.scripts))] = hit
            # -i's backup, a file sed makes.
            for i, cand in sed_backups(r, s.words):
                hit = protected_word(cand, ctx, here, env_s, i in s.glob_words, target=True)  # (fle* may be fleet)
                if hit:
                    out[(id(s), i)] = hit
        for i, w in enumerate(s.words + [t for _, t in s.redirs]):
            if i not in scripts and i not in ran and not (i == dd and i < len(s.words)):  # (-- itself ends the options)
                # A writer's operand is a target even as a bare new name (cp x GNUmakefile).
                tgt = i >= len(s.words) or (prog in DEST_WRITERS and i > pi)
                at = opened if i >= len(s.words) else here
                # A dash word is a file past --, and always as a redirect target (> -p).
                w = "./" + w if (dd < i or i >= len(s.words)) and w.startswith("-") else w
                hit = protected_word(w, ctx, at, env_s, i in s.glob_words or i >= len(s.words), target=tgt)
                if hit:
                    out[(id(s), i)] = hit
    return out


def here_words(x, ctx, bases):
    """X with $PWD / ~+ as each folder the command may stand in, and $OLDPWD /
    ~- as each folder it was in."""
    m = re.match(r"^(\$\{?PWD\}?|~\+)(/.*)?$", x)
    if m:
        return [b + (m.group(2) or "") for b in bases]
    m = re.match(r"^(\$\{?OLDPWD\}?|\$\{OLDPWD[^}]*\}|~-)(/.*)?$", x)
    if m:  # the walk's one reading of OLDPWD: UNKNOWN_DIR while an earlier call's may be it
        return [b + (m.group(2) or "") for b in ctx.oldpwd]
    m = re.match(r"^(\$\{?DIRSTACK[^/]*|~[+-]?[0-9]+)(/.*)?$", x)
    if m:  # the directory stack by index: a folder the guard does not track by position
        return [UNKNOWN_DIR + (m.group(2) or "")]
    return [x]


def path_forms(w):
    """The texts word W may name a path by: an option is no path, but its value
    may be (--file=PATH, of=PATH, -oFILE), and so may a path attached to a short
    option inside a cluster (curl -sLo~/x, sort -uoFILE)."""
    if "=" in w:
        xs = [w.split("=", 1)[1]]
    elif re.fullmatch(r"-[A-Za-z][^-].*", w):
        xs = [w[2:]]
    else:  # an option alone (-p, --parents) names no path; a lone - is stdin or stdout
        xs = [] if re.fullmatch(r"-[A-Za-z]|--[A-Za-z][\w-]*", w) else [w]
    xs += [w[k:] for k in range(2, len(w)) if re.fullmatch(r"-[A-Za-z]+", w[:k]) and w[k] in "/~.$"] if re.match(r"-[A-Za-z]", w) else []
    return xs


def protected_word(w, ctx, bases, env, globs=True, target=False, depth=0):
    if "\n" in w:
        return None  # a script, not a path: read as a command (shell) or searched (check_code)
    # A substitution may print nothing (``, $(true)): the path without it too.
    forms = path_forms(w) + (path_forms(w.replace(SUBST, "")) if SUBST in w and w.replace(SUBST, "") else [])
    xs = [y for x in forms for y in here_words(x, ctx, bases)]
    for x in xs:
        if "$" in expand_home(x, ctx, env) and depth < 2:
            # A variable the walk lost track of (set after a bend, a for loop's
            # word): each literal value it may hold.
            for name in re.findall(r"\$\{?(\w+)\}?", x):
                for v in ctx.maybe.get(name, [])[:8]:
                    hit = protected_word(x.replace("${" + name + "}", v).replace("$" + name, v), ctx, bases, env, globs, target, depth + 1)
                    if hit:
                        return hit
        if x[:1] == "~" and (x == "~" or x.startswith("~/")) and depth < 2:
            for v in ctx.maybe.get("HOME", [])[:8]:  # ~ is $HOME, which the command may have set on a branch
                hit = protected_word(v + x[1:], ctx, bases, env, globs, target, depth + 1)
                if hit:
                    return hit
        if "$" in expand_home(x, ctx, env):
            # A path behind a variable this command did not set: it may be one,
            # when it says so ($K/fleet/x, $X/klepsydra/hooks, $S/fleet-orchestrator/x.sh).
            var = re.match(r"^\$\{?(\w+)", x)
            temp = var and (var.group(1) in APART_VARS or ctx.filled.get(var.group(1), [""])[:1] == ["mktemp"])
            if not temp and re.search(r"^(\$\{?\w+\}?|\$\x01)/(fleet|hooks|\.git)(/|$)|^\$\x01/config$|(^|/)klepsydra/(fleet|hooks)(/|$)|fleet-orchestrator/[^/]+\.(sh|py)$", x):
                return x
            continue
        # Any file of the main checkout counts when the word clearly names a
        # path (a / or ., a file that exists, a redirect target): a bare word
        # such as `stash` or `w1` is an argument, not checkout/stash.
        for c in candidates(x, ctx, bases, env, globs):
            # A write into a folder known only at run time, however it is spelled
            # ($OLDPWD/x, ~-/x, x after cd "$d"): the caller says so.
            if c.startswith(UNKNOWN_DIR + "/") and (target or re.match(r"(\$\{?OLDPWD\}?|~-)(/|$)", w)):
                return c
            if protected_path(c, ctx, whole=target or "/" in x or "." in x or os.path.lexists(c)):
                return c
    return None


GIT_ENV = re.compile(
    r"^(GIT_(DIR|WORK_TREE|COMMON_DIR|INDEX_FILE|CONFIG\w*|EXEC_PATH|TEMPLATE_DIR|SSH\w*|OBJECT_DIRECTORY|"
    r"ALTERNATE_OBJECT_DIRECTORIES|NAMESPACE|REPLACE_REF_BASE|NO_REPLACE_OBJECTS|PROXY_COMMAND|EXTERNAL_DIFF|"
    r"ASKPASS|CEILING_DIRECTORIES|DISCOVERY_ACROSS_FILESYSTEM)|HOME|XDG_CONFIG_HOME)(=|$)"
)


def own_env(words, pi):
    """The names a command sets for itself alone: its NAME=VALUE prefixes and
    env's NAME=VALUE and -u NAME, up to its program at PI."""
    out = {words[k + 1] for k in range(pi - 1) if words[k] in ("-u", "--unset")}
    out |= {x.split("=", 1)[1] for x in words[:pi] if x.startswith("--unset=")}
    return out


def git_env_changed(ctx, strict=False, own=()):
    """Whether the command sets or unsets a variable that moves git's repo,
    config, refs or hooks (ctx.env_names: a prefix, env, export, declare,
    read, printf -v, unset, code's env=): STRICT, any GIT_* at all (the
    sanctioned pull)."""
    rx = re.compile(r"^GIT_\w*$|^(HOME|XDG_CONFIG_HOME)$") if strict else GIT_ENV
    return any(rx.match(n) for n in ctx.env_names | set(own))


SETTERS = {"export", "declare", "typeset", "local", "readonly", "unset", "read"}


def env_names(segs):
    """The variable names SEGS set or unset where bash does: an assignment
    before a program, env's NAME=VALUE and -u NAME, the operands of export,
    declare, local, readonly, unset and read, and printf -v NAME."""
    out = set()
    for sg in segs:
        w = sg.words
        pi = program_index(w)
        out |= {v for v, _ in loop_vars(w)}  # the loop variables
        if pi >= len(w):
            continue
        ei = effective_index(w, pi)
        p, rest = base(w[ei]), w[ei + 1 :]
        if p == "getopts" and len(rest) > 1:
            out.add(rest[1])
        if p in ("mapfile", "readarray"):  # its array (a here-string's word may follow it)
            out |= {x for x in rest if re.fullmatch(r"[A-Za-z_]\w*", x)}
        if p in ("declare", "typeset", "local") and has_flag(rest, ("-n",)):
            out |= {x.split("=", 1)[1] for x in rest if "=" in x}  # a nameref: its target is set through it
        if p in SETTERS:
            out |= {x.split("=", 1)[0] for x in rest if re.match(r"[A-Za-z_]\w*(=|$)", x)}
        elif p == "printf":
            out |= {rest[k + 1] for k, x in enumerate(rest[:-1]) if x == "-v"}
    return out


def common_dir(folder):
    """The git common dir (shared config and refs) of the repository FOLDER
    stands in, as git finds it, or None outside one."""
    d = folder
    while d not in ("/", ""):
        g = os.path.join(d, ".git")
        if os.path.isdir(g):
            return realpath(g)
        if os.path.isfile(g):
            try:
                with open(g, encoding="utf-8", errors="replace") as fh:
                    m = re.match(r"gitdir:\s*(.+)", fh.read(4096).strip())
                if not m:
                    return None
                gd = os.path.join(d, m.group(1).strip())
                cf = os.path.join(gd, "commondir")
                if os.path.isfile(cf):
                    with open(cf, encoding="utf-8", errors="replace") as fh:
                        return realpath(os.path.join(gd, fh.read(4096).strip()))
                return realpath(gd)
            except OSError:
                return None
        d = os.path.dirname(d)
    return None


def in_repo(path, ctx):
    """Whether PATH is in the klepsydra repository: the main checkout or any of
    its worktrees wherever they are (/tmp too), which share its config and
    refs; or a folder the guard cannot resolve."""
    if path == UNKNOWN_DIR:
        return True
    r = realpath(path)
    return r == ctx.checkout or r.startswith(ctx.checkout + "/") or common_dir(r) == realpath(os.path.join(ctx.checkout, ".git"))


# git config keys a worktree may set: they change nothing a pull of main or
# fleet install reads (a pager, a filter, an insteadOf, hooksPath all run or redirect).
CONFIG_OK = re.compile(
    r"^(user|color|advice|column)\.|^init\.defaultbranch$|^push\.(autosetupremote|default)$|"
    r"^branch\.(?!main\.)[^.]+\.(remote|merge|description|rebase|pushremote)$",
    re.I,
)


# Keys a one-off -c may not set in the klepsydra repo: they name remotes and
# refspecs, redirect URLs, or run programs.
C_DANGER = re.compile(r"^(remote|url|branch\.main|include|includeif|filter|fetch|protocol|http|credential)\.|"
                      r"^core\.(hookspath|fsmonitor|sshcommand|worktree|bare|gitproxy|askpass)$", re.I)  # fmt: skip


def config_files(after):
    """The files git config -f / --file names (any form)."""
    out = [after[k + 1] for k, x in enumerate(after[:-1]) if x in ("-f", "--file")]
    out += [x.split("=", 1)[1] for x in after if x.startswith("--file=")]
    out += [x[2:] for x in after if x.startswith("-f") and len(x) > 2 and not x.startswith("--")]
    return out


def config_file_shared(f, ctx, bases, env):
    """Whether config file F may be one git reads for the klepsydra repository
    or for every repository: its own config, git's own config files, or a
    path the guard cannot resolve."""
    for c in candidates(f, ctx, bases, env, False) or [f]:
        if "$" in c or protected_path(c, ctx) or re.search(r"(^|/)\.git(/worktrees/[^/]+)?/config(\.worktree)?$|/\.?gitconfig$|/\.config/git/", c):
            return True
    return False


def shared_git_write(sub, after):
    """What git SUB with AFTER changes of the state every worktree of a repo
    shares (config, origin, main's ref, replace refs), or None."""
    ops = [x for x in after if not x.startswith("-")]
    if sub == "config":
        ops = git_operands("config", after)
        if has_flag(after, ("--get", "--get-all", "--get-regexp", "--list", "-l", "--show-origin", "--get-urlmatch")):
            return None
        if ops[:1] == ["edit"] or has_flag(after, ("--edit", "-e")):
            return "git config (an edit)"
        if ops[:1] in (["get"], ["list"]) or (ops[:1] != ["set"] and len(ops) <= 1 and not has_opt(after, ("--unset", "--unset-all", "--remove-section", "--rename-section", "--add", "--replace-all"))):
            return None
        key = ops[1] if ops[:1] in (["set"], ["unset"]) and len(ops) > 1 else (ops[0] if ops else "")
        return None if CONFIG_OK.search(key) else f"git config ({key or 'an edit'})"
    if sub == "branch" and "main" in ops and has_opt(after, ("--unset-upstream", "-u", "--set-upstream-to", "--track", "-f", "--force", "-m", "-M", "-c", "-C", "--edit-description")):
        return "main's branch"
    if sub == "remote" and ops[:1] == ["set-head"] and "origin" in ops and not has_flag(after, ("-a", "--auto")):
        return "origin's HEAD"
    if sub == "remote" and ops and ops[0] not in ("show", "get-url", "-v", "prune", "update", "set-head") and "origin" in ops:
        return "origin"
    if sub == "update-ref" and ("--stdin" in after or any(re.search(r"(^|/)main$|^refs/remotes/origin/", x) for x in ops)):
        return "main's ref"
    if sub == "fetch":
        dsts = [x.rsplit(":", 1)[1] for x in ops if ":" in x]
        dsts += [x.split("=", 1)[1].rsplit(":", 1)[-1] for x in after if x.startswith("--refmap=")]
        dsts += [after[k + 1].rsplit(":", 1)[-1] for k, x in enumerate(after[:-1]) if x == "--refmap"]
        shared = ("refs/remotes/origin/main", "refs/remotes/origin/HEAD", "refs/heads/main", "main")
        if any(fnmatch.fnmatchcase(t, d.lstrip("+")) for d in dsts if d for t in shared):
            return "main's ref"
    if sub == "remote" and ops[:1] == ["add"] and has_opt(after, ("--mirror",)):
        return "a mirror remote (its refspec writes every ref)"
    if sub == "remote" and ops[:1] == ["add"] and len(ops) >= 3 and ops[2].startswith(("/", "../", "./", "file:", "~", "$", ".")):
        return "a remote that is a local repository"
    if sub == "push" and ops and (ops[0] == "." or ops[0].startswith(("/", "../", "./", "file:", "~", "$"))):
        return "a local repository's refs"
    # git refuses to move a branch another worktree has checked out, for every
    # ref writer; only its overrides of that check reach main.
    if has_flag(after, ("--ignore-other-worktrees", "--update-head-ok")) or (
        sub == "worktree" and ops[:1] == ["add"] and has_opt(after, ("-f", "--force"))
    ):
        return "main's branch, past git's own check for a branch checked out elsewhere"
    if sub == "symbolic-ref" and len(ops) >= 2:
        return "a worktree's HEAD (git symbolic-ref)"
    if sub == "replace" and not has_flag(after, ("-l", "--list")):
        return "what git reads for a commit (git replace)"
    return None


def in_main_checkout(path, ctx):
    if path == UNKNOWN_DIR:
        return True
    r = realpath(path)
    return (r == ctx.checkout or r.startswith(ctx.checkout + "/")) and not r.startswith(ctx.worktrees + "/")


TYPED_WHERE = (
    "in a folder the guard cannot know (a shell that already runs stands in it, or the text names it only at run time), "
    "which may be the main checkout."
)


def typed_unknown(ctx, bases, ours):
    """Whether text sent to a running shell is refused only since its folder is unknown: none
    of BASES the guard does know is klepsydra's, by OURS (in_repo, in_main_checkout)."""
    return ctx.typed and UNKNOWN_DIR in bases and not any(b != UNKNOWN_DIR and ours(b, ctx) for b in bases)


def prints_nowhere(s, ctx):
    """Whether nothing takes what part S prints: it goes to /dev/null, or S is the whole call (its
    text holds no quote, comment or escape that could make the > a word). What
    takes a path (F=$(wslpath x), a pipe, a coproc) may write there."""
    text = (s.source or "")[s.start : s.stop]
    text = text[shellpath.PART_LEAD.match(text).end() :]
    nulled = s.redirs == [(">", "/dev/null")] and re.fullmatch(r"[^|&;<>(`#\\]*[^|&;<>(`#\\\d}]>\s*/dev/null\s*", text)
    return bool(nulled) or not re.search(r"[|&;<>(`\n]", ctx.command)


def check_protected(s, pi, ctx, names, bases, env, real=True, opened=None, operand=False, whole=False):
    words = s.words
    nw = len(words)
    for k, (op, t) in enumerate(s.redirs):
        # A redirect opens its file in the shell's folder; one known only at
        # run time may be the main checkout, whatever the others would be.
        if ">" in op and real and UNKNOWN_DIR in (opened or bases) and relative_target(t, ctx, env):
            return deny_unknown(ctx, t, env)
        if ">" in op and (id(s), nw + k) in names:
            return deny_protected(ctx, names[(id(s), nw + k)])
    if pi >= nw or operand:
        return None
    pi = effective_index(words, pi)  # the program a wrapper runs: nice rm, timeout 9 git
    p = base(words[pi])
    rest = words[pi + 1 :]
    if p == "git":
        sub = git_sub(rest)
        if sub == GIT_UNKNOWN:
            return ctx.deny(
                "malformed",
                "this git command has a global option before its subcommand that the guard does not know, which "
                "may hide a -C or the subcommand.",
                way("git-option", "Write the option with = (--opt=value) or leave it out."),
            )
        gi = git_split(rest)
        after = rest[gi + 1 :]
        bases = git_bases(rest, words[:pi], getattr(s, "before_c", None) or bases, ctx, env)
        wide = git_bases(rest, words[:pi], s.careful or bases, ctx, env)
        # Only main reaches the main checkout: `git pull --ff-only origin main`, or
        # a bare one while config, which a worktree can change, says the same
        # (tracks_main), with no -c, --git-dir or GIT_* setting; git stash list
        # and show change nothing.
        pre = rest[:gi]
        plain = all(x == "-C" or (k > 0 and pre[k - 1] == "-C") for k, x in enumerate(pre))
        mine = own_env(words, pi)
        pull_ok = (
            sub == "pull"
            and plain
            and not git_env_changed(ctx, strict=True, own=mine)
            and "--ff-only" in after
            and ([x for x in after if not x.startswith("-")] or tracks_main(ctx)) == ["origin", "main"]
            and all(x in PULL_OPTS for x in after if x.startswith("-"))
        )
        pull_ok = pull_ok or (sub == "stash" and after[:1] in (["list"], ["show"]))
        if git_env_changed(ctx, own=mine) and any(in_repo(b, ctx) for b in wide):
            return ctx.deny(
                "protected",
                f"`git {sub}` runs here with git's environment changed (GIT_DIR, GIT_CONFIG*, HOME, "
                "XDG_CONFIG_HOME and the like), which can point the klepsydra repository's git at other config, "
                "refs or hooks.",
                way("plain-git", "Run git without them."),
            )
        ckeys = [pre[k + 1].split("=", 1)[0] for k, x in enumerate(pre[:-1]) if x in ("-c", "--config-env")]
        ckeys += [x.split("=", 2)[1] for x in pre if x.startswith("--config-env=")]
        if any(in_repo(b, ctx) for b in wide) and any(C_DANGER.search(k) for k in ckeys):
            return ctx.deny(
                "protected",
                f"`git -c` here sets {', '.join(k for k in ckeys if C_DANGER.search(k))} for this command, which can "
                "write the refs or run the hooks every worktree shares (a remote's fetch refspec, a hooksPath). Leave them unset.",
                CHANGE,
            )
        named_file = sub == "config" and (
            has_opt(after, ("--global", "--system"))
            or any(re.match(r"GIT_CONFIG\w*=", x) for x in words[:pi])
            or any(config_file_shared(f, ctx, bases, env) for f in config_files(after))
        )
        # git config -f FILE writes FILE alone: a file git does not read for
        # this repository is no shared state.
        private = sub == "config" and config_files(after) and not named_file
        if (any(in_repo(b, ctx) for b in wide) and not private) or named_file:
            why = shared_git_write(sub, after)
            if why and not named_file and typed_unknown(ctx, wide, in_repo):
                return ctx.deny("protected", f"`git {sub}` changes {why} {TYPED_WHERE}", FULL_REPO)
            if why:
                return ctx.deny(
                    "protected",
                    f"`git {sub}` here changes {why}, which the main checkout shares with every worktree and "
                    "each pull and install of main trusts. Leave main, origin and the shared config as they are.",
                    *([] if all(in_repo(b, ctx) and b != UNKNOWN_DIR for b in wide) else [FULL_REPO]),
                    *([UPDATE_MAIN] if updates_main(sub, after, ctx) else []),
                    CHANGE,
                )
        if not main_git_ok(sub, after, whole) and not pull_ok and any(in_main_checkout(b, ctx) for b in bases):
            if typed_unknown(ctx, bases, in_main_checkout):
                return ctx.deny("protected", f"`git {sub}` changes files {TYPED_WHERE}", FULL_REPO)
            return ctx.deny(
                "protected",
                f"`git {sub}` changes the files of the main checkout ({tilde(ctx.checkout, ctx)}), whose fleet/ and "
                "hooks/ the fleet runs. The main checkout only follows main.",
                *([] if all(in_main_checkout(b, ctx) for b in bases) else [FULL_REPO]),
                *(remove_ways(after, ctx, bases, env) if sub == "worktree" else [CHECK_OUT, CHANGE] if sub == "fetch" and any("pull/" in x for x in after) else [UPDATE_MAIN, CHANGE] if updates_main(sub, after, ctx) else [CHANGE]),
            )
    if p == "gh" and (("pr" in rest and "checkout" in rest) or ("repo" in rest and "sync" in rest)) and any(
        in_main_checkout(b, ctx) for b in bases
    ):
        if typed_unknown(ctx, bases, in_main_checkout):
            return ctx.deny("protected", f"`gh {' '.join(rest[:2])}` changes files {TYPED_WHERE}", TYPED_FOLDER)
        return ctx.deny(
            "protected",
            f"`gh {' '.join(rest[:2])}` changes the files of the main checkout ({tilde(ctx.checkout, ctx)}), whose fleet/ "
            "and hooks/ the fleet runs.",
            CHECK_OUT if "pr" in rest else UPDATE_MAIN,
        )
    if (p == "install.sh" or (p == "fleet" and rest[:1] == ["install"]) or (run_file_index(words, pi) is not None and base(words[run_file_index(words, pi)]) == "install.sh")) and "--force" in rest:
        return ctx.deny(
            "protected",
            "`install --force` installs the fleet from a worktree, putting code no PR merged in place of the installed copies.",
            INSTALL,
        )
    ri = run_file_index(words, pi)
    ri = None if parse_only(words, pi) else ri  # (bash -n FILE runs nothing)
    si = ri if ri is not None else pi if "/" in words[pi] or p == "install.sh" else None
    script = words[si] if si is not None else None
    if script is None and p in ("bash", "sh", "dash", "zsh", "ksh") and not any(x == "-c" or re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*", x) for x in rest):
        # A shell reading its script from stdin: bash < F, sh -s < F, cat F | bash.
        fed = [t for op, t in s.redirs if op == "<"] + ([w for w in ctx.all_words if base(w) in ("install.sh", "fleet")] if s.sep in ("|", "|&") else [])
        script = next((f for f in fed if base(f) in ("install.sh", "fleet")), None)
        si = words.index(script) if script in words else None
    installs = script and (
        base(script) == "install.sh" or (base(script) == "fleet" and (si is None or words[si + 1 : si + 2] == ["install"]))
    )
    mains = {os.path.join(ctx.checkout, "fleet", f) for f in ("install.sh", "fleet")}
    if (installs and any(realpath(c) not in mains and "fleet" in os.path.dirname(c).split("/") for c in candidates(script, ctx, bases, env, False))) or (
        p in ("make", "gmake", "bmake") and any(x.startswith("install") for x in rest)
        and any(not in_main_checkout(b, ctx) and os.path.isfile(os.path.join(b, "fleet", "install.sh")) for b in bases)
    ):
        return ctx.deny(
            "protected",
            "this runs a fleet install outside the main checkout (a worktree's install.sh or make install-*), which "
            "can put code no PR merged in place of the installed copies.",
            INSTALL,
        )
    if no_write(p, rest, sed_read(ctx, s, pi, env, bases) if p == "sed" else None) or (p == "xargs" and xargs_reads(words, pi)) or (p == "curl" and curl_prints(rest, ctx)) or (p in ("awk", "gawk", "mawk") and awk_reads(s, pi)):
        return None
    if words[:1] == ["wslpath"] and not ctx.renames and prints_nowhere(s, ctx):
        return None
    if p in ("git", "gh"):
        # Their checkout rule is above; their words are refs and folders, and the
        # only files they write by name are --output ones.
        outs = [x.split("=", 1)[1] for x in rest if x.startswith(("--output=", "--output-directory="))]
        gops = git_operands(git_sub(rest), rest[git_split(rest) + 1 :]) if p == "git" and git_split(rest) is not None else []
        if p == "git" and git_sub(rest) == "worktree" and gops[:1] == ["add"]:
            outs += gops[1:2]  # the folder it makes
        if p == "git" and git_sub(rest) == "worktree" and gops[:1] == ["move"]:
            outs += gops[2:3]  # where it moves
        if p == "git" and git_sub(rest) == "clone":
            outs += gops[1:2]
        if p == "git" and git_sub(rest) == "bundle" and gops[:1] == ["create"]:
            outs += gops[1:2]
        outs += [rest[i + 1] for i, x in enumerate(rest[:-1]) if x in ("--output", "--output-directory", "-o")]
        for o in outs:
            hit = protected_word(o, ctx, bases, env, False, target=True)
            if hit:
                return deny_protected(ctx, hit)
        return None
    if (p in RUNNERS or CODE.match(p)) and any(x in ("-c", "-e", "--eval") or re.fullmatch(r"-[a-zA-Z]*[ce]", x) for x in rest):
        # Code given inline may write the files named after it: in place (perl
        # and ruby -i), or by code that writes (open(..., 'w'), > "$1").
        ci = next(k for k, x in enumerate(rest) if x in ("-c", "-e", "--eval") or re.fullmatch(r"-[a-zA-Z]*[ce]", x))
        code = rest[ci + 1] if ci + 1 < len(rest) else ""
        inplace = p in ("perl", "ruby") and any(re.fullmatch(r"-[a-zA-Z]*i\S*", x) for x in rest)
        if inplace or WRITES.search(code) or re.search(r">|\b(sed\s+-i|tee|cp|mv|rm|install|truncate|dd)\b", code):
            for x in rest[ci + 2 :]:
                hit = None if x.startswith("-") else protected_word(x, ctx, bases, env, False, target=True)
                if hit:
                    return deny_protected(ctx, hit)
    if p in ctx.functions:
        # A function's body is read where it is defined; its call's paths, and
        # folders holding protected files, are judged as the body may use them.
        own = [x for (sid, i), x in names.items() if sid == id(s) and i < nw]
        if own:
            return deny_protected(ctx, own[0])
        for x in [x for x in rest if not x.startswith("-")]:
            hit = next((c for c in candidates(x, ctx, bases, env, False) if holds_protected(c, ctx)), None)
            if hit:
                return deny_protected(ctx, hit, holder=True)
        return None
    if sanctioned(p, rest, words, pi, ctx, bases, env):
        return None  # the fleet's own commands, a script run, a shell or interpreter given code
    if UNKNOWN_DIR in bases and real:
        ops = [x for x in rest if not x.startswith("-") and relative_target(x, ctx, env)]
        return deny_unknown(ctx, ops[-1] if ops else None, env, p)
    if real and p not in KNOWN_WRITERS:
        # An unlisted program (ruff format, pre-commit, gzip -r, 7z x) may write
        # wherever it stands or whatever it is given: not in the main checkout,
        # and not on a folder holding the fleet's files.
        if any(in_main_checkout(b, ctx) for b in bases):
            return ctx.deny(
                "protected",
                f"`{p}` may change files, and this runs it in the main checkout ({tilde(ctx.checkout, ctx)}), which only follows main.",
                ELSEWHERE,
            )
        for w in rest:
            if not w.startswith("-") and "\n" not in w:
                hit = next((c for c in candidates(w, ctx, bases, env, False) if holds_protected(c, ctx)), None)
                if hit:
                    return deny_protected(ctx, hit, holder=True)
    # Operands: every word but an option, and past --, every word.
    dd = words.index("--", pi + 1) if "--" in words[pi + 1 :] else nw
    ops = [i for i in range(pi + 1, nw) if not words[i].startswith("-") or i > dd]
    # A destructive program on a folder holding protected files: every operand
    # of rm and kin, mv's sources, rsync's destination with --delete.
    held = ops if p in DESTRUCTIVE - {"mv", "rsync", "cp", "install", "ln", "tar", "unzip", "cpio", "patch"} else []
    held = ops[:-1] if p == "mv" else held
    held = ops[-1:] if p == "rsync" and any(x.startswith("--delete") for x in rest) else held
    for i in held:
        hit = next((c for c in candidates(words[i], ctx, bases, env, i in s.glob_words) if holds_protected(c, ctx)), None)
        if hit:
            return deny_protected(ctx, hit, holder=True)
    # Programs whose target is the folder they stand in unless told otherwise:
    # tar -x without -C, unzip without -d, patch without -d, cpio -i.
    implied = (
        (p == "tar" and implied_tar(rest) and not has_opt(rest, ("-C", "--directory")))
        or (p == "unzip" and "-d" not in rest and not any(x in ("-l", "-t", "-v", "-p", "-c", "-z", "-Z") for x in rest))
        or (p == "patch" and not has_opt(rest, ("-d", "--directory", "--dry-run")))
        or (p == "cpio" and has_opt(rest, ("-i", "--extract")))
    )  # fmt: skip
    targets = [rest[i + 1] for i, x in enumerate(rest[:-1]) if x in ("-C", "--directory", "-d")]
    targets += [x.split("=", 1)[1] for x in rest if x.startswith("--directory=")]
    if p in ("tar", "unzip", "patch") and (p != "tar" or implied_tar(rest)):
        for d in targets:
            for b in bases:
                q = os.path.normpath(os.path.join(b, expand_home(d, ctx, env)))
                if holds_protected(q, ctx) or in_main_checkout(q, ctx):
                    return deny_protected(ctx, q, holder=True)
    if implied and any(holds_protected(b, ctx) or in_main_checkout(b, ctx) for b in bases):
        return deny_protected(ctx, next(b for b in bases if holds_protected(b, ctx) or in_main_checkout(b, ctx)), holder=True)
    # A copy, move, install or link into a folder writes FOLDER/NAME, each
    # source's name (cp x ~/.local/bin/; curl -O --output-dir D URL).
    if p in ("cp", "mv", "install", "ln", "rsync") and len(ops) > 1:
        tdir = [words[i + 1] for i in range(pi + 1, nw - 1) if words[i] in ("-t", "--target-directory")]
        tdir += [x.split("=", 1)[1] for x in rest if x.startswith("--target-directory=")]
        dest, srcs = (tdir[0], [words[i] for i in ops]) if tdir else (words[ops[-1]], [words[i] for i in ops[:-1]])
        # src/., ., ./ and -T copy a folder's contents, rsync src/ too, and a
        # glob may hold anything: into DEST itself.
        contents = has_opt(rest, ("-T", "--no-target-directory")) or any(
            x.endswith(("/.", "/./")) or (p == "rsync" and x.endswith("/")) or re.search(r"[*?[]", x)
            for x in srcs
        )
        if contents:
            for d in candidates(dest, ctx, bases, env):
                if holds_protected(d, ctx) or in_main_checkout(d, ctx):
                    return deny_protected(ctx, d, holder=True, ways=[CHANGE, INSTALL, READ] if from_fleet(srcs, ctx, bases, env) else None)
        for d in candidates(dest, ctx, bases, env):
            if os.path.isdir(d) or dest.endswith("/"):
                for src in (y for x in srcs for y in braces(x)):
                    q = os.path.join(d, os.path.basename(src.rstrip("/")))
                    if protected_path(q, ctx):
                        return deny_protected(ctx, q)
    if p in ("curl", "wget", "rsync"):
        folder = ("backup-dir", "partial-dir", "temp-dir") if p == "rsync" else ("output-dir", "directory-prefix")
        dirs = [words[i + 1] for i in range(pi + 1, nw - 1) if long_prefix(words[i], folder) or words[i] == {"wget": "-P", "rsync": "-T"}.get(p)]
        dirs += [x.split("=", 1)[1] for x in rest if "=" in x and long_prefix(x, folder)]
        dirs += [x[2:] for x in rest if x.startswith("-P") and len(x) > 2 and p == "wget"]
        for d in dirs:
            for c in candidates(d, ctx, bases, env):
                if holds_protected(c, ctx):
                    return deny_protected(ctx, c, holder=True)
    own = {i: x for (sid, i), x in names.items() if sid == id(s) and i < nw}
    # A link to a protected file, hard or symbolic, makes it writable through a
    # name the guard may not see (ln, cp -l, cp -s): any operand counts.
    hard = p == "ln" or (p == "cp" and any(re.fullmatch(r"-[a-zA-Z]*[ls][a-zA-Z]*|--link|--symbolic-link", x) for x in rest))
    if p in ("cp", "install", "rsync") and not hard:
        # These write only their destination: the last operand, or -t DIR (a
        # hard link, ln or cp -l, makes the source writable through the link).
        dest = {i + 1 for i in range(pi + 1, nw - 1) if words[i] in ("-t", "--target-directory")}
        dest |= {i for i in range(pi + 1, nw) if words[i].startswith("--target-directory=")}
        dest = dest or set(ops[-1:])
        logs = ("log-file", "write-batch", "only-write-batch")
        dest |= {i for i in range(pi + 1, nw) if ("=" in words[i] and long_prefix(words[i], logs)) or ("=" not in words[i - 1] and long_prefix(words[i - 1], logs))}
        own = {i: x for i, x in own.items() if i in dest}
    if p == "tar" and not implied_tar(rest):
        # Creating or listing, tar writes only its archive: the word after the
        # cluster holding f (czf ARCHIVE, -f ARCHIVE) or --file=ARCHIVE.
        arch = {i + 1 for i in range(pi + 1, nw - 1) if re.fullmatch(r"-?[A-Za-z]*f[A-Za-z]*", words[i]) and not words[i].startswith("--")}
        arch |= {i for i in range(pi + 1, nw) if words[i].startswith("--file=")}
        own = {i: x for i, x in own.items() if i in arch}
    got = sed_read(ctx, s, pi, env, bases) if p == "sed" and pi == program_index(words) else None
    if got and got.expanded and not (got.built or got.inplace):
        return None  # it only prints, and check_sed refuses the script it cannot read
    if own:
        return deny_hit(ctx, next(iter(own.values())), bases, env)
    # A program that may write what it reads or computes, in a command that names
    # a protected path elsewhere (find fleet | xargs rm; ls fleet | while read f;
    # do sed -i x "$f"; done).
    # (A shell given its code with -c, and eval, are read as commands above.)
    if p in ("xargs", "parallel"):
        held = {c for w in ctx.all_words for c in candidates(w, ctx, bases, env, False) if holds_protected(c, ctx)}
        if held:
            # Refused for the folder it stands in, for the one it names, or for both.
            # Every file of the main checkout is refused, so there only another folder is a way.
            wide = not all(in_main_checkout(c, ctx) for c in held)
            main = any(in_main_checkout(x, ctx) for x in [*bases, *held])
            ways = [NARROW, *([AS_WELL] if main else []), READ] if wide else [ELSEWHERE, READ]
            return deny_protected(ctx, "a folder holding them, through xargs", ways=ways)
    computed = p in ("xargs", "parallel") or (
        p in RUNNERS and p != "eval" and "-c" not in rest and run_file_index(words, pi) is None
    )
    computed = computed or bool(s.subst_words) or any(
        "$" in expand_home(w, ctx, env) and not re.search(r"[\s;|&<>'\"]", w) for w in rest
    )
    if names and computed:
        return deny_hit(ctx, next(iter(names.values())), bases, env)
    # In the main checkout, files a writer gets from xargs or a substitution may
    # be any of its own (git ls-files | xargs sed -i; sed -i ... $(grep -rl x .)).
    if computed and real and not (got and got.built and not got.inplace) and any(in_main_checkout(b, ctx) for b in bases):
        return ctx.deny(
            "protected",
            f"`{p}` writes files it gets at run time, in the main checkout ({tilde(ctx.checkout, ctx)}), which only follows main.",
            ELSEWHERE,
            READ,
        )
    return None


def implied_tar(rest):
    """Whether tar's arguments extract, in any order: x in an old-style first
    word (xf), in any short-option cluster (-C DIR -xf), or --extract/--get."""
    first = rest[:1] if rest and not rest[0].startswith("-") else []
    return any(re.fullmatch(r"[A-Za-z]*x[A-Za-z]*", x) for x in first) or any(
        re.fullmatch(r"-[A-Za-z]*x[A-Za-z]*|--extract|--get|--ex|--ext|--extr|--extra|--extrac", x) for x in rest
    )


# Programs whose writes this check models one by one (below and in WRITERS).
KNOWN_WRITERS = {
    "git", "rm", "rmdir", "mv", "rsync", "chmod", "chown", "chgrp", "ln", "unlink", "shred", "truncate",
    "cp", "tar", "unzip", "cpio", "patch", "install", "find", "sed", "tee", "dd", "sort", "uniq", "xxd",
    "curl", "wget", "xargs", "parallel", "mkdir", "touch", "kill", "pkill", "export", "declare", "local",
    "readonly", "unset", "set", "shopt", "read", "wait", "exit", "return", "break", "continue", "shift",
    "sleep", "true", "false", "printf", "echo", "cd", "pushd", "popd", "base64", "awk", "gawk", "mawk",
}  # fmt: skip


def sanctioned(p, rest, words, pi, ctx, bases, env):
    """The fleet's own commands, which may run in the main checkout: fleet
    (not heavy), make install-fleet/install-hooks, a script of the main
    checkout's fleet/ run as bash FILE or python3 [-I] FILE, gh (its checkout rule is
    above), a shell or interpreter given code (read as commands itself)."""
    if p == "fleet":
        return rest[:1] != ["heavy"] or rest[1:2] in (["-h"], ["--help"])
    if p == "launch.sh":  # (the worker launcher itself, main's copy or the installed link to it)
        mine = os.path.join(ctx.protected[0], "launch.sh")
        return all(realpath(c) == realpath(mine) for c in candidates(words[pi], ctx, bases, env, False))
    if p == "make":
        return bool(set(rest) & {"install-fleet", "install-hooks"}) and set(x for x in rest if not x.startswith("-")) <= {"install-fleet", "install-hooks", "-C"} | set(rest[i + 1] for i, x in enumerate(rest[:-1]) if x == "-C")
    if p == "gh":
        return True  # gh's checkout rule is above
    if run_file_index(words, pi) is not None:
        # A script run: what a script file does is out of this check's reach (see
        # the docstring), and the file itself is read, not written. A module
        # (python3 -m ruff) is a program like any other: not sanctioned here.
        return True
    return (p in RUNNERS or CODE.match(p)) and any(x in ("-c", "-e", "--eval", "-") for x in rest)


# What names a config file curl reads its options from (trace = FILE), or the file it logs keys to.
CURL_FILES = re.compile(
    r"curlrc|(?<!\w)\.curl|CURL_HOME|XDG_CONFIG_HOME|SSLKEYLOGFILE|BASH_ENV|(?:^|[\s;&|({!`])(?:eval|source)\s"
    # a . where a command may start: `find . -name x` names a folder with it
    r"|(?:^|[\n;&|({!)`]|(?:\b(?:if|while|until|then|do|else|time|command|builtin)|\b(?:ba|da|z|k)?sh\s[^\n;|&]{0,60}?-\w*c|\w=\S{0,200}|[<>][ \t]?\S{1,200})\s)[ \t]*\.\s"
)


def curl_prints(rest, ctx):
    """Whether curl with arguments REST only prints: web addresses, and options of a short list
    that write no file (-o, -O, -D, -c, --trace and -w %output{FILE} do), with no config file of
    the user's there or made by the command."""
    if "curl" not in ctx.once:
        ctx.once["curl"] = CURL_FILES.search(ctx.text) is None and not any(os.path.lexists(os.path.join(ctx.home, f)) for f in (".curlrc", ".config/curlrc"))
    if not ctx.once["curl"] or "curl" in ctx.functions or "HOME" in ctx.env_names or "HOME" in ctx.touched:
        return False
    i, urls = 0, 0
    while i < len(rest):
        x = rest[i]
        m = re.fullmatch(r"-[sSfLIkgivN46]*([mowHAXd]?)|--(?:silent|show-error|fail|location|head|insecure|compressed|(max-time|connect-timeout|retry|header|user-agent|request|write-out|output))", x)
        if "$" in x or SUBST in x or not (m or re.match(r"https?://[\w.]", x)):
            return False
        if m and (m[1] or m[2]):  # its value is the next word
            i += 1
            v = rest[i] if i < len(rest) else "$"
            if "$" in v or SUBST in v or "%output" in v or v.startswith("@") or (v != "/dev/null" and (m[1] == "o" or m[2] == "output")):
                return False
        urls += not m
        i += 1
    return urls > 0


def awk_program(s, pi):
    """The index of the awk program typed out in S, whose awk stands at PI, or 0: only -v and -F,
    each with one word, stand before it."""
    i, words = pi + 1, s.words
    while i < len(words) and re.match(r"-[vF]", words[i]):
        i += 1 + (len(words[i]) == 2)
    if i >= len(words) or words[i].startswith("-") or i in s.var_words | s.subst_words or any(pi < k <= i for k in s.split_words | s.glob_words):
        return 0
    # ("$@" is many words, and -F"$x" with an empty x takes the word after it)
    return 0 if any("$" in w and re.search(r"[@*]|^-[vF]\$", w) for w in words[pi + 1 : i]) else i


def awk_reads(s, pi):
    """Whether the awk at PI of S runs no command and writes no file. It runs one by system(), a |
    or getline alone, and a > names a file only behind print or printf: anywhere else it compares
    (gawk's manual, Redirection)."""
    i = awk_program(s, pi)
    if not i:
        return False
    code = s.words[i].replace("||", " ")
    return not re.search(r"system|getline|[|@]", code) and not (">" in code and "print" in code)


def no_write(p, rest, sed=None):
    if p in NO_WRITE or rest in (["--version"], ["-V"], ["--help"], ["-h"], ["version"]):
        return True
    if p == "crontab":
        return rest == ["-l"]
    if p in ("wsl", "wsl.exe"):
        return rest[:1] in (["-l"], ["--list"]) and all(x in ("-q", "--quiet", "-v", "--verbose", "--all", "--running") for x in rest[1:])
    operands = [x for x in rest if not x.startswith("-")]
    if p == "sort":
        return not has_opt(rest, ("-o", "--output"))
    if p in ("less", "more"):
        return not has_opt(rest, ("-o", "-O", "--log-file", "--LOG-FILE"))
    if p == "tree":
        return not has_opt(rest, ("-o",))
    if p in ("shellcheck", "bash", "sh") and (p == "shellcheck" or has_opt(rest, ("-n",))):
        return True  # shellcheck reads; bash -n only parses
    if p in ("awk", "gawk", "mawk"):
        script = " ".join(x for x in rest if not x.startswith("-"))
        return not re.search(r">|system|getline|-i\s*inplace|inplace", script + " ".join(rest))
    if p in ("uniq", "xxd", "pdftotext", "pdftoppm", "iconv"):
        return len(operands) <= 1  # a second operand is the file written
    if p == "tmux":
        return not any(tmux_resolve(x) in TMUX_FILES for x in rest if not x.startswith("-"))
    if p == "git":
        return git_sub(rest) in GIT_READ - GIT_WRITES and not has_opt(rest, ("--output", "--output-directory"))
    if p == "sed":
        r = sed or SedRead(["sed"] + list(rest), 0)  # SED: the caller's reading, with its segment's marks
        return bool(r.scripts or r.sandbox) and not (r.bad or r.built or r.e or r.w or r.files or r.inplace)
    if p == "find":
        return not set(rest) & FIND_ACTIONS
    if p == "gh":
        return not set(rest) & {"checkout", "clone", "download", "sync", "extension", "ext"}
    if powershell_reads(p, rest):
        return True
    if p == "docker":  # its subcommand first: a value of docker's own option is no subcommand
        sub = rest[:2] if rest[:1] in (["image"], ["container"]) else rest[:1]
        return sub in (["images"], ["ps"], ["logs"], ["inspect"], ["version"], ["info"], ["port"], ["top"], ["image", "ls"], ["image", "inspect"], ["container", "ls"])
    return p == "fleet" and rest[:1] != ["heavy"]


def relative_target(t, ctx, env):
    """Whether redirect target T names a file by a relative path (no /dev/...,
    no ~, no variable the command did not set)."""
    x = expand_home(t, ctx, env)
    return bool(x) and not x.startswith(("/", "$", "~")) and SUBST not in x


def deny_unknown(ctx, target, env, prog=None):  # returns True: a refusal was made
    """A write in a folder the guard cannot know before the command runs (a cd
    to $(...), to a variable set outside the command, in a loop): say so, and
    give the absolute path the write has from the folder the call starts in."""
    what = f"`{prog}` may change files" if prog else f"this writes `{target}`"
    path = UNKNOWN_DIR + ("/" + target if target else "")
    if ctx.typed:
        ctx.deny("protected", f"{what} {TYPED_WHERE}", TYPED_FOLDER, path=path)
        return True
    hint = ""
    if ctx.cwd != UNKNOWN_DIR:
        full = os.path.normpath(os.path.join(ctx.cwd, expand_home(target, ctx, env))) if target else ctx.cwd
        hint = f" From the folder this call starts in, that is {full}."
    ctx.deny(
        "protected",
        f"{what} in a folder this command reaches only at run time (a cd to $(...), to a variable set outside this "
        "command, or in a loop), so the guard cannot know whether it is the main checkout.",
        (NAME_FOLDER[0], NAME_FOLDER[1] + hint, ""),
        path=path,
    )
    return True


def deny_hit(ctx, hit, bases, env):  # returns True: a refusal was made
    """A refusal of HIT, a protected file or the checkout itself, named by a word of the
    command or found by a pattern over a wider folder (ls -d ~/ajsoftworks/*/ | xargs du,
    chmod +x ~/.local/bin/*): there the others it finds may be named."""
    named = any(hit in candidates(w, ctx, bases, env, False) for w in ctx.all_words)
    wide = [p for c in (candidates(w, ctx, bases, env) for w in ctx.all_words) if hit in c for p in c if not re.search(r"[*?\[]", p)]
    ways = None
    if not hit.startswith(ctx.checkout + "/") and not named and not all(protected_path(p, ctx) for p in wide):
        ways = [NAME_EACH, *([AS_WELL] if any(in_main_checkout(b, ctx) for b in bases) else []), READ]
    return deny_protected(ctx, hit, ways=ways)


def from_fleet(srcs, ctx, bases, env):
    """Whether a copy's sources SRCS name files of klepsydra's fleet/ or hooks/, in any
    checkout of it, or either folder whole (cp hooks/*.sh ~/.claude/, rsync fleet/ DIR):
    such a copy is an install."""
    froms = [os.path.normpath(p) for w in srcs for p in candidates(w, ctx, bases, env)]
    return any({"fleet", "hooks"} & {os.path.basename(p), os.path.basename(os.path.dirname(p))} and in_repo(os.path.dirname(p), ctx) for p in froms)


def deny_protected(ctx, path, holder=False, ways=None):  # returns True: a refusal was made
    if path == UNKNOWN_DIR or path.startswith(UNKNOWN_DIR + "/"):
        return deny_unknown(ctx, path[len(UNKNOWN_DIR) + 1 :] or None, None)
    what = "a folder that holds" if holder or ways else "a write to"
    if not holder and (path.endswith("/.gitconfig") or "/.config/git/" in path or path == "/etc/gitconfig"):
        return ctx.deny(
            "protected",
            f"this writes git's own config ({tilde(path, ctx)}), which every pull of main reads (an insteadOf or "
            "hooksPath there redirects or runs it).",
            way("git-config", "Set a repository's own user or branch keys with git config in a worktree."),
        ) or True
    if ways:  # (the caller knows how the command names it)
        pass
    elif holder:
        ways = [CHANGE if in_main_checkout(path, ctx) else NARROW, READ]
    elif path == ctx.checkout or path.startswith(ctx.checkout + "/"):
        # Named from the folder the command stands in, which may be another one (a cd that
        # may fail, then echo x > out.txt): the file is likely meant for that one.
        here = [d for d in ctx.at or [] if in_main_checkout(d, ctx)]
        words = {os.path.normpath(w) for w in ctx.all_words}
        moved = len(here) < len(ctx.at or []) and any(os.path.relpath(path, d) in words for d in here)
        ways = [*([FULL_PATH] if moved else []), CHANGE, READ]
    else:
        ways = [CHANGE, INSTALL, READ]
    ctx.deny(
        "protected",
        f"this is {what} the main checkout or an installed copy of the fleet's scripts ({tilde(path, ctx)}). The main "
        "checkout only follows main.",
        *ways,
        path=path if path.startswith("/") else None,
    )
    return True


def tilde(p, ctx):
    return "~" + p[len(ctx.home) :] if p == ctx.home or p.startswith(ctx.home + "/") else p


# --- needs-you: a choice the fleet can settle has no place there ---
# The fleet's steps as stems, each word form (closing, merged, dropped): one list
# for the human-step exemption and the yes-or-no clause.
FLEET_STEMS = r"(merg|clos|delet|keep|revert|rebas|remov|archiv|ship|land|prun|clean|approv|reject|retr|push|renam|bump|tag|releas|deploy|publish|rerun|restart|cancel|agy|copilot|opus|sonnet|haiku|fable|engine|plan [a-z0-9])"
# A needs-you line's lead (bullet, number, emoji): a capped prefix, then one
# possessive run of punctuation, so a long rule or table row costs linear time.
# Possessive quantifiers need Python 3.11.
LEAD = r"[\s\-*>#0-9.)]{0,64}(?:[^\w\s][^\w]*+)?"
LEAD_NOSTAR = r"[\s\-*>#0-9.)]{0,64}(?:[^\w\s*][^\w*]*+)?"
# Asks addressed to the fleet itself: they hold whatever step leads the line.
ADDRESSED = [
    re.compile(p, re.I)
    for p in (
        r"\b(which|what)\s+(one|option|approach|way|do you|would you|should)\b",
        r"\b(should|shall)\s+(i|we|it|this|that|tonight|today|tomorrow|the fleet|the orchestrator|heph|athena)\b",
        r"\b(do|would)\s+you\s+(want|like|prefer)\b",
        r"\bwant\s+(me|us|the fleet)\s+to\b",
        r"\b((?<!\bfor )your call(?!\s+follow-?ups?\b)|for your call(?!\s+(?:with\s+(?-i:[A-Z])|at\s+\d{1,2}(?::\d|\s*[ap]\.?m)))|up to you|your choice|let me know)\b",
        r"\b(decide|choose|pick)\s+(whether|between|which|one)\b",
        r"\b(can|could|may|mind if)\s+(i|we|the fleet)\b",
        r"\b(needs?|awaiting|waiting (on|for)|with|pending)\s+(your|aj'?s)\s+(ok|okay|approval|go-?ahead|sign-?off|call|decision|say-?so|nod)\b",
        r"\b(is it|would it be|will it be|it'?s|ok|okay)\s+(ok|okay|fine|alright|all right)?\s*(to|if)\s+(i|we|you\b|"
        r"merg|clos|delet|remov|revert|rebas|archiv|ship|land|prun|clean|approv|reject|retr|keep)",
    )
]
CHOICE = [
    re.compile(p, re.I)
    for p in (
        r"\b(keep|leave)\b[^.?!\n]{0,60}\bor\b[^.?!\n]{0,40}\b(delete|remove|drop|close|archive|revert)",
        # A yes-or-no ask about one of the fleet's steps ("Delete branch x?").
        r"(?:^" + LEAD + r"(?:\*\*)?|[:;]\s*)\s*(merge|close|delete|remove|revert|rebase|archive|drop|prune|clean|ship|land)\b[^?]*\?",
        # An either-or between the fleet's own steps, with or without a "?".
        r"\b(merge|close|keep|delete|approve|reject|rebase|revert|ship|hold|drop|land|skip|retry|wait)\w*\b[^.?!\n]{0,60}\bor\s+"
        r"(merg|clos|keep|delet|approv|reject|rebas|revert|ship|hold|drop|land|skip|retr|wait|leav)\w*\b",
        r"\b(delete|remove|drop|close|archive|revert)\b[^.?!\n]{0,60}\bor\b[^.?!\n]{0,40}\b(keep|leave)\b",
        r"\bor\b[^.!\n]{0,80}\?",
        r"\?\s*or\b",  # "Keep the branch? Or delete it"
        r"\(y/n\)|\[y/n\]|\by/n\b",
        # Any clause that names one of the fleet's steps and ends in a "?".
        r"\b(" + FLEET_STEMS[1:-1] + r"|drop)\w*\b[^?.!\n]{0,80}\?",  # (drop: not for AJ's own steps, "drop the course")
        r",\s*(yes|ok|okay|right|alright|correct|fine)\s*\?",  # "Rename the repo to x, yes?"
        r"(?<!whether)(,\s*|\s+)or\s+not\b",  # "Merge #12, or not" (not "whether or not")
        r"\b(okay|ok|approve|confirm|go ahead)\b[^.!\n]{0,40}\?",
        r"\boption\s+[a-d1-4]\b",
        r"\b(yes|no)\s*/\s*(yes|no)\b",
    )
]
# The step a needs-you line names, as its first verb (after the bullet, emoji
# and bold): one only AJ can take. Or a step on someone else's data.
HUMAN_VERBS = (
    r"(sign|pay|log ?in|sign ?in|submit|send|reply|email|e-mail|register|"
    r"book|press(?!\s+on\b)|buy|purchase|renew|present|attend|meet|rehearse|travel|drive|fly)"
)
HUMAN_STEP = re.compile(r"^" + LEAD + r"(?:\*\*)?\s*" + HUMAN_VERBS + r"\b", re.I)
# A reply, send or email alone before a colon is a label, not the step ("Reply:
# drop branch x?"); "Book: Tuesday or Wednesday?" keeps its step.
HUMAN_LABEL = re.compile(r"^(" + LEAD_NOSTAR + r")(?:\*\*)?(reply|send|e-?mail)(?:\*\*)?\s*:\s*", re.I)
# A fleet step anywhere in the line ends the human-step exemption. "drop" counts
# when its clause names a branch, PR, worktree, stash or commit, or a #N ("drop
# the course" and "drop my TA/RA hours" are AJ's).
FLEET_OBJECT = r"(?:\b(?:branch|pr|pull request|worktree|stash|commit)(?:e?s)?\b|#\d)"
FLEET_STEP = re.compile(r"\b" + FLEET_STEMS + r"\w*|\bdrop\w*\b[^?!;\n]{0,80}?" + FLEET_OBJECT, re.I)
NY_TEXT = {"echo", "printf", "cat", "tee", "sed", "sort", "uniq", "head", "tail", "cp", "mv", "install", "dd", "grep", "cut", "paste", "true", ":"}  # fmt: skip
NY_COPIERS = {"tee", "cp", "mv", "install", "dd", "sort", "sed"}
OTHERS_DATA = re.compile(r"\b(someone else's|teammate's|their (data|repo|files))\b", re.I)


def choice_ask(line):
    """Why LINE asks AJ for a choice the fleet can settle, or None. A line whose
    step (its first verb) only AJ can take is no such ask, nor is a step on
    someone else's data; a word elsewhere in the line ("reply here") is."""
    text = re.sub(r"<!--.*?-->|\(?https?://\S+", " ", line)
    # The house format's label ("- 📋 **Ben**: ...") is no clause: the step follows it.
    text = re.sub(r"^(" + LEAD_NOSTAR + r")\*\*[^*\n]{1,80}(?::\*\*|\*\*\s*:)\s*", r"\1", text)
    text = HUMAN_LABEL.sub(r"\1", text)
    if OTHERS_DATA.search(text):
        return None
    # A line led by a step only AJ can take carries the choice about that step
    # ("Book the flight: Tuesday or Wednesday?"), unless it names one of the
    # fleet's own steps anywhere ("Submit or close PR #12?", "Sign in; then keep
    # or delete X?", "Press merge on #5 or wait").
    for rx in ADDRESSED:
        m = rx.search(text)
        if m:
            return m.group(0)
    if HUMAN_STEP.search(text) and not FLEET_STEP.search(text):
        return None
    for rx in CHOICE:
        m = rx.search(text)
        if m:
            return m.group(0)
    return None


def needs_you_refusal(lines):
    for ln in lines:
        why = choice_ask(ln)
        if why:
            return (
                f'this adds a choice to AJ\'s needs-you list ("{ln.strip()[:120]}": "{why}"). needs-you holds only '
                "steps that need AJ himself."
            )
    return None


def added_lines(old, new):
    have = set(old.splitlines())
    return [ln for ln in new.splitlines() if ln not in have]


def is_needs_you(p):
    """Whether path P is a needs-you.md by its name or through a link."""
    return "needs-you.md" in (os.path.basename(p), os.path.basename(realpath(p)))


def check_file(tool, ti, ctx):
    path = ti.get("file_path") if tool != "NotebookEdit" else ti.get("notebook_path")
    if not isinstance(path, str) or not path:
        return ctx.deny("malformed", f"the {tool} call names no file path.", RETRY)
    if not path.startswith("/"):
        if ctx.cwd == UNKNOWN_DIR:
            return ctx.deny("malformed", f"the {tool} call names a relative path ({path}) and no folder it is relative to.", RETRY)
        path = os.path.join(ctx.cwd, path)
    path = os.path.normpath(path)
    if protected_path(path, ctx):
        return deny_protected(ctx, path)
    if not is_needs_you(path):
        return None
    if tool == "Write":
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                old = f.read()
        except OSError:
            old = ""
        new = ti.get("content")
        pairs = [(old, new)]
    elif tool == "Edit":
        pairs = [(ti.get("old_string"), ti.get("new_string"))]
    elif tool == "MultiEdit":
        edits = ti.get("edits")
        if not isinstance(edits, list):
            return ctx.deny("malformed", "the MultiEdit call has no list of edits.", RETRY)
        pairs = [(e.get("old_string"), e.get("new_string")) if isinstance(e, dict) else (None, None) for e in edits]
    else:
        pairs = [("", ti.get("new_source"))]
    if tool in ("Edit", "MultiEdit") and all(isinstance(a, str) and isinstance(b, str) for a, b in pairs):
        # The whole lines the edit leaves (`#5` -> `#5?` makes `- Merge PR #5?`).
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                before = after = f.read()
        except OSError:
            before = after = None
        edits = [ti] if tool == "Edit" else ti.get("edits")
        if after is not None:
            for (a, b), e in zip(pairs, edits):
                if a and a in after:
                    after = after.replace(a, b) if e.get("replace_all") else after.replace(a, b, 1)
            pairs.append((before, after))
    for old, new in pairs:
        if not isinstance(old, str) or not isinstance(new, str):
            return ctx.deny("malformed", f"the {tool} call's text is not a string.", RETRY)
        why = needs_you_refusal(added_lines(old, new))
        if why:
            return ctx.deny("needs-you", why, SETTLE, TELL_AJ)
    return None


def ny_feeds(segs, s):
    """The parts whose output can reach writer S: the parts of its pipeline up
    to it, every substitution inside those, and the commands that filled a
    variable they use (L=$(cat d); echo "$L" >> needs-you.md)."""
    top = [sg for sg in segs if sg.parent is None]
    root = s
    while root.parent is not None:
        root = root.parent[0]
    if root.words in ([], ["}"], ["done"], ["fi"], ["esac"]) or root.sep == ")":
        return list(segs)  # a group, subshell or loop's redirect: everything inside feeds it
    line = []
    for sg in top:
        if sg.sep not in ("|", "|&"):
            line = []
        line.append(sg)
        if sg is root:
            break
    if any(sg.words in ([], ["}"], ["done"], ["fi"], ["esac"]) or sg.sep == ")" for sg in line[:-1]):
        return list(segs)  # a group, subshell or loop piped in: everything inside feeds it
    feeds = list(line)
    used = {v for sg in feeds for w in sg.words for v in re.findall(r"\$\{?([A-Za-z_]\w*)", w)}
    feeds += [sg for sg in top if sg not in feeds and (any(ASSIGN.match(w) and w.split("=", 1)[0] in used for w in sg.words) or env_names([sg]) & used)]
    grew = True
    while grew:
        kids = [sg for sg in segs if sg.parent is not None and sg.parent[0] in feeds and sg not in feeds]
        feeds += kids
        grew = bool(kids)
    return feeds


def ny_text_args(sg):
    """The words part SG writes as one line: LINE alone for `needs-you add MARK
    LINE` (all ci_watch writes), else its arguments after leading options (echo -e)."""
    w = sg.words
    k = next((i for i in range(len(w) - 1) if w[i] == "needs-you" and w[i + 1] == "add"), None)
    if k is not None:
        return w[k + 3 :]
    args = w[program_index(w) + 1 :]
    while args and re.fullmatch(r"-[A-Za-z]+", args[0]):
        args = args[1:]
    return args


def check_bash_needs_you(cmd, ctx, segs, where, env, ok, shell=None):
    """A Bash command that writes a needs-you.md (by name, glob or folder): the
    text it writes there may hold no settleable choice. That text is the
    writing command's heredoc bodies and words (a script given with -c among
    them); a command that cannot be split is read whole. `needs-you add
    --alert` is keepalive's own route and never an agent's."""
    # The word after `needs-you add` must be a literal mark: --alert (keepalive's
    # route, which skips the choice check) may come from a variable, a $(...), a
    # glob or xargs' input, and code may pass it or gate=False itself.
    why_alert = (
        "`needs-you add --alert` is keepalive's route for its own alerts, which skips the choice check, and the "
        "word after `add` must be a plain mark."
    )
    # Code (python3 -c, a shell's -c) may pass --alert or gate=False itself; a
    # commit message or a grep that only names them is text.
    code = re.search(r"(^|[\s;&|(/])((python[0-9.]*|node|nodejs|deno|bun|perl|ruby|php)(\s+-\w+)*\s+(-[ce]|-r|--eval|-)(\s|$)|(bash|sh|dash|zsh)\s+(-\w+\s+)*-\w*c\b|eval\b)", cmd)
    if code and re.search(r"needs-you|ci_watch|add_line", cmd) and re.search(r"--alert|\bgate\s*=\s*False", cmd):
        return ctx.deny("needs-you", why_alert, TELL_AJ)
    for s in segs:
        w = s.words
        k = next((i + 1 for i in range(len(w) - 1) if w[i] == "needs-you" and w[i + 1] == "add"), None)
        if k is not None and (k + 1 >= len(w) or k + 1 in s.subst_words or k + 1 in s.glob_words or re.search(r"[$`*?\[{]|^-", w[k + 1])):
            return ctx.deny("needs-you", why_alert, TELL_AJ)
    for s in segs:
        pi = program_index(s.words)
        here = where.get(id(s), [ctx.cwd])
        # A redirect is opened by the shell, in its folder (not git's or env's -C).
        opened = (shell or {}).get(id(s), here)
        targets = s.words + [t for _, t in s.redirs]
        si = effective_index(s.words, pi) if pi < len(s.words) else pi
        pg = base(s.words[si]) if si < len(s.words) else ""
        rd = sed_read(ctx, s, si, env, here) if pg == "sed" else None
        texts = (rd.scripts - rd.operands) if rd else set()  # sed's script is text, no file name

        def names_it(i, w, exact=False):
            if i in texts:
                return False
            if "needs-you" in w and not exact:
                return True
            at = opened if i >= len(s.words) else here
            w = "./" + w if i >= len(s.words) and w.startswith("-") else w
            return any(is_needs_you(c) for x in path_forms(w) for c in candidates(x, ctx, at, env, i in s.glob_words or i >= len(s.words)))

        named = [w for i, w in enumerate(targets) if names_it(i, w)]
        if pg in ("find", "xargs") and any(base(x) == "sed" for x in s.words[si + 1 :]):
            # A sed find or xargs runs: needs-you.md named in its words, or by a
            # w of its script (through a link too), is a write the guard cannot judge.
            # (a find predicate's value, -name sed, is no sed it runs)
            ks = [k for k in range(si + 1, len(s.words)) if base(s.words[k]) == "sed" and not (pg == "find" and s.words[k - 1] in FIND_VALUED)]
            ends = {k: find_exec_end(s.words, k) if pg == "find" else len(s.words) for k in ks}
            reads = [(k, sed_read(ctx, s, k, env, here, ends[k])) for k in ends]
            if any((named and not no_write("sed", s.words[k + 1 : ends[k]], fr)) or any(names_it(-1, f) for f in fr.w) for k, fr in reads):
                return ctx.deny("needs-you", f"this has a sed {pg} runs write needs-you.md, lines the guard cannot judge.", TELL_AJ)
            # Its files may come from find's or xargs's input (needs-you.md
            # among them): a choice its in-place edit adds is judged anyway.
            for _, fr in reads:
                why = fr.inplace and needs_you_refusal(fr.added + [ln for x in fr.added for ln in re.split(r"\\n|\n", x)])
                if why:
                    return ctx.deny("needs-you", why, SETTLE, TELL_AJ)
            # Its files are any find or xargs reaches (needs-you.md among them,
            # through links too): a -f script or an r file edits them with lines
            # the guard cannot judge, as it refuses for sed itself.
            if any(fr.inplace and (fr.files or fr.r or fr.unread) for _, fr in reads):
                return ctx.deny(
                    "needs-you",
                    f"this has a sed {pg} runs edit the files it finds with a -f script or an r file, lines the guard "
                    "cannot judge (needs-you.md may be one).",
                    way("edit", "Put the edit in the script inline, or use the Edit tool."),
                )
        if pg == "sed":  # the files sed's w commands write, and -i's backups
            named += [f for f in rd.w if names_it(-1, f)]
            if any(names_it(i, b, exact=True) for i, b in sed_backups(rd, s.words)):  # (needs-you.md.bak is not it)
                return ctx.deny("needs-you", "this has sed -i rename a file onto needs-you.md as its backup, lines the guard does not judge.", TELL_AJ)
        writes_target = any(names_it(len(s.words) + k, t) for k, (op, t) in enumerate(s.redirs) if ">" in op)
        p = base(s.words[pi]) if pi < len(s.words) else ""
        writes = not ((pi == si or no_write(p, s.words[pi + 1 :])) and no_write(pg, s.words[si + 1 :], rd))  # a wrapper (time -o) and its program
        if writes_target or (named and writes) or (named and not ok):
            # Every part's words and bodies: the line may be set or echoed in another
            # part (L=...; echo "$L" >>, echo ... | tee -a); comments are not read.
            if pg == "sed":
                # What sed adds: its a, i and c text and its s replacements, as
                # written and split where a \n breaks the line.
                r = rd
                # (and what it reads on stdin: a here-string's word, a heredoc's lines)
                fed = [s.words[i] for i in s.herestrings if i < len(s.words)] + [ln for b in s.bodies for ln in b.split("\n")] if r.reads_stdin else []
                added = r.added + [ln for x in r.added for ln in re.split(r"\\n|\n", x)] + fed
                if r.e or r.files or r.bad or r.unread:
                    return ctx.deny(
                        "needs-you",
                        "sed's e command, -f script or a script the guard cannot read adds lines to needs-you.md the guard cannot read.",
                        TELL_AJ,
                    )
                for f in r.r:
                    # (stdin, /dev or /proc: never read, the guard's own stdin among them)
                    found = [
                        c for c in candidates(f, ctx, here, env, False)
                        if os.path.isfile(c) and os.path.getsize(c) < 1 << 16 and not any(DEVICE_PATH.match(x) for x in link_chain(c))
                    ]  # fmt: skip
                    if not found:
                        return ctx.deny(
                            "needs-you",
                            f"sed reads {f} into needs-you.md, a file the guard cannot read now (stdin, or one this "
                            "command writes first).",
                            TELL_AJ,
                        )
                    for c in found:
                        with open(c, encoding="utf-8", errors="replace") as fh:
                            added += fh.read().splitlines()
                why = needs_you_refusal(added)
                if why:
                    return ctx.deny("needs-you", why, SETTLE, TELL_AJ)
            # A draft the command copies in (cat, cp, mv, install, sort -o, a <
            # redirect): the lines of every text file it names, programs apart.
            for sg in ny_feeds(segs, s):
                gi = program_index(sg.words)
                ops = sg.words[gi + 1 :]
                gp = base(sg.words[gi]) if gi < len(sg.words) else ""
                if CODE.match(gp) or gp in ("bash", "sh", "dash", "zsh", "ksh", "fish", "source", "."):
                    while ops and ops[0].startswith("-"):
                        ops = ops[1:]
                    ops = ops[1:]  # the script it runs is no draft
                names = ops + [x.split("=", 1)[1] for x in ops if "=" in x]
                names += [t for op, t in sg.redirs if "<" in op and op not in ("<<", "<<-", "<<<")]
                for f in names:
                    for c in candidates(f, ctx, where.get(id(sg), here), env, False):
                        if not is_needs_you(c) and os.path.isfile(c) and os.path.getsize(c) < 1 << 16:
                            with open(c, encoding="utf-8", errors="replace") as fh:
                                why = needs_you_refusal(fh.read().splitlines())
                            if why:
                                return ctx.deny("needs-you", why, SETTLE, TELL_AJ)
            # Text from a program the guard cannot read (git show, curl) has no
            # words to check: only text programs may feed a written needs-you.
            feeds = ny_feeds(segs, s)
            if (writes_target or p in NY_COPIERS) and any(
                program_index(sg.words) < len(sg.words) and base(sg.words[program_index(sg.words)]) not in NY_TEXT for sg in feeds
            ):
                return ctx.deny("needs-you", "this writes needs-you.md from a program whose output the guard cannot read.", TELL_AJ)
            # sed's own words (a wrapped sed's too) were judged above as what it
            # adds (a /pattern/d adds none).
            # Each argument is also a line of its own (echo -e X, printf '%s\n' X), and
            # a literal \n in one ends a line, as echo -e and printf print it.
            text = cmd if not ok else "\n".join(
                x
                for sg in segs
                if not (pg == "sed" and sg is s)
                for x in sg.bodies + [" ".join(ny_text_args(sg))] + sg.words[program_index(sg.words) + 1 :]
                + [w.split("=", 1)[1] for w in sg.words if ASSIGN.match(w)]
            )
            why = needs_you_refusal(re.split(r"\n|\\n", text))
            if why:
                return ctx.deny("needs-you", why, SETTLE, TELL_AJ)
    return None


KILLERS = re.compile(r"(^|[\s;&|(`$/])(kill|pkill|killall|killall5|skill|fuser)([\s;&|)`]|$)")
# The fleet's processes as pgrep, pkill and killall see them: a name and a
# full command line each (an agent's claude, the fleet's tmux server).
TARGET_LINES = {  # as ps -eo args shows the fleet's own (12-03)
    "claude": ["claude", "claude --session-id 47c72314-55fc-41db-8156-fe670c044e8d --settings /home/u/.claude/settings.json",
               "claude --resume 0a1b2c3d", "claude --model opus --resume 0a1b2c3d", "claude --dangerously-skip-permissions",
               "/home/u/.local/bin/claude", "/home/u/.local/share/claude/versions/2.1.316 --resume x",
               "node /usr/lib/node_modules/@anthropic-ai/claude-code/cli.js --resume x"],
    "tmux": ["tmux: server", "tmux", "tmux -L klepsydra -f /home/u/.claude/klepsydra-tmux.conf new-session -d -s fleet",
             "/usr/bin/tmux -L klepsydra attach"],
}  # fmt: skip
PATTERN_PROGS = {"pgrep", "pkill", "killall", "grep", "egrep", "fgrep", "rg"}
# Options that take the next word as their value, per program family.
PATTERN_VALUED = {
    "pgrep": {"-u", "-U", "-g", "-G", "-P", "-s", "-t", "-F", "--pidfile", "-d", "--delimiter", "--signal", "--ns",
              "--nslist", "-y", "-o"},
    "grep": {"-e", "-f", "--file", "-m", "--max-count", "-A", "-B", "-C", "--color", "--label", "-d", "-D"},
}  # fmt: skip
PATTERN_VALUED["pkill"] = PATTERN_VALUED["killall"] = PATTERN_VALUED["pgrep"]
PATTERN_VALUED["egrep"] = PATTERN_VALUED["fgrep"] = PATTERN_VALUED["rg"] = PATTERN_VALUED["grep"]
FEEDERS = PATTERN_PROGS | {"pidof", "ps", "kill", "xargs", "awk", "cut", "head", "tail", "sed", "fuser", "lsof", "tr",
                           "sort", "tmux", "t", "cat", "jq"}  # fmt: skip


def pattern_hits(prog, rest, target):
    """Whether PROG's pattern (pgrep, pkill, killall, a grep) matches TARGET's
    process lines as that program reads it: a regex searched (-x: matched
    whole, -i: any case); an inverted one (-v), an unreadable one, or none at
    all for pkill/killall with a selector, counts as a match."""
    if has_opt(rest, ("-v", "--inverse", "--invert-match")):
        return True
    if prog in ("grep", "egrep", "fgrep", "rg") and has_opt(rest, ("-f", "--file")):
        return True  # patterns from a file or <(...): unreadable, so a match
    flags = re.I if has_opt(rest, ("-i", "--ignore-case")) else 0
    exact = has_flag(rest, ("-x", "--exact")) and prog in ("pgrep", "pkill")
    pats = [rest[k + 1] for k, x in enumerate(rest[:-1]) if x in ("-e", "--regexp")]
    skip = {k + 1 for k, x in enumerate(rest) if x in PATTERN_VALUED[prog]}
    pats += [x for k, x in enumerate(rest) if not x.startswith("-") and k not in skip]
    if not pats and prog in ("pgrep", "pkill", "killall"):
        return True  # no pattern: every process of its selection (-u, -P), the fleet's among them
    for pat in pats:
        try:
            rx = re.compile(pat, flags)
        except re.error:
            return True
        if any((rx.fullmatch if exact else rx.search)(line) for line in TARGET_LINES[target]):
            return True
    return False


def feeds_target(prog, rest, words, target):
    """Whether a part that produces pids (or names them) names TARGET: a
    pattern program by its pattern, a tmux pid format on a server not one's
    own, and any other part by the word itself."""
    if prog in PATTERN_PROGS:
        return pattern_hits(prog, rest, target)
    if prog in ("tmux", "t") and any(re.search(r"#\{(pane_pid|pid|client_pid)\}", w) for w in rest):
        named = [rest[k + 1] for k, x in enumerate(rest[:-1]) if x == "-L"]
        return prog == "t" or not own_server(named)
    if any(target in w for w in rest):  # the program's own name is no target (tmux -L smoke ...)
        return True
    if prog == "pidof" and any(base(line.split()[0]) == x for x in rest for line in TARGET_LINES[target]):
        return True  # pidof node: the node a claude runs in
    if prog in ("awk", "sed", "jq"):
        # Its program's regexes and strings select lines as a pattern does
        # (awk '/cla[u]de/', sed -n '/tm.x/p'): each is searched in the lines.
        for w in rest:
            # (a literal split in pieces is caught by each piece: both are in the name)
            for pat in re.findall(r"/((?:\\.|[^/\\\n])+)/", w) + re.findall(r'"((?:\\.|[^"\\])*)"', w):
                try:
                    rx = re.compile(pat)
                except re.error:
                    continue
                if re.search(r"[A-Za-z]", pat) and any(rx.search(line) for line in TARGET_LINES[target]):
                    return True
    return False


def lists_all(parts):
    """Whether the command lists processes with ps (ps aux, ps -e, plain ps)
    and narrows them by no pgrep or grep pattern: its pids are every listed
    process's. awk, sed and the like do not narrow it: their selection (toupper,
    !~, I, a -v variable) is code the guard does not model."""
    listing = any(p == "ps" and not has_opt(r, ("-p", "--pid", "-q", "--quick-pid", "--ppid", "-C", "-t", "--tty")) for p, r, _ in parts)
    narrowed = any(p in PATTERN_PROGS for p, r, _ in parts)
    return listing and not narrowed


def kill_parts(cmd):
    """(ok, [(program, its words after the program, all words)], the Segs) for CMD."""
    lx = Lexer(cmd)
    lx.run()
    out = []
    for sg in lx.segs:
        pi = program_index(sg.words)
        if pi < len(sg.words):
            ei = effective_index(sg.words, pi)
            out.append((base(sg.words[ei]), sg.words[ei + 1 :], sg.words))
        elif sg.words:
            out.append(("", [], sg.words))  # assignments alone: the values a later kill may use
    return lx.ok, out, lx.segs


def kill_pids(rest):
    """kill's pids: after an optional signal (-9, -TERM, -sKILL, -s SIG, -n N,
    --signal SIG) and an optional --."""
    i = 0
    if rest[:1] and rest[0] in ("-s", "-n", "--signal"):
        i = 2
    elif rest[:1] and rest[0].startswith("-") and rest[0] != "--" and not re.fullmatch(r"-\$.*", rest[0]):
        i = 1
    if rest[i : i + 1] == ["--"]:
        i += 1
    return rest[i:]


def kills_broad(parts):
    """The words of a kill of a whole set, or None: a negative pid (-1 is every process), killall5,
    skill, fuser -k. (pkill or killall by user alone has no pattern: kills()
    counts that as naming every target.)"""
    # A pid through a variable the command sets (X=-1; kill $X), or a default
    # (${PPID:-1}): each value it can take.
    sets = {}
    for _, _, words in parts:
        for w in words:
            m = re.fullmatch(r"([A-Za-z_]\w*)=(.*)", w)
            if m:
                sets.setdefault(m.group(1), []).append(m.group(2))

    def values(x):
        m = re.fullmatch(r"\$\{?([A-Za-z_]\w*)(?::?[-=](.*?))?\}?", x)
        if not m:
            return [x]
        out = [x] + sets.get(m.group(1), [])
        return out + ([m.group(2)] if m.group(2) is not None else [])

    # The parent pid worked out at run time: ps -o ppid=, /proc/$$/stat or status.
    parent = any(
        (p == "ps" and any("ppid" in x for x in r)) or any(re.search(r"/proc/(\$\$|\$\{?BASHPID\}?|self)/(stat|status)\b", x) for x in r)
        for p, r, _ in parts
    ) and not all(says_what(*x) for x in parts)  # fmt: skip
    for prog, rest, words in parts:
        if prog in ("killall5", "skill") or (prog == "fuser" and has_opt(rest, ("-k", "--kill"))):
            return words
        if prog == "kill" and (parent or any(
            v.startswith("-") or v == "0" or re.fullmatch(r"\$\{?PPID(:?[-=].*)?\}?", v) for x in kill_pids(rest) for v in values(x)
        )):
            return words  # -N and 0: a process group (the caller's own for 0); $PPID: the agent's own claude
    return None


KILL_WORD = re.compile(r"(?<![\w-])(p?kill|killall5?|skill|fuser)(?![\w-])")  # in any program's words: system("kill "$2), os.kill(p, 9)


def says_what(prog, rest, words):
    """Whether a part that may end processes says itself which: a kill of numbers typed out ($! and
    %1 are the shell's own jobs), or a pkill or killall whose pattern is. (Any other: it holds no kill.)
    A name that holds the number does not count: what it holds here is not sure (#1032)."""
    if prog == "kill":
        pids = kill_pids(rest)
        return bool(pids) and all(re.fullmatch(r"%?[1-9][0-9]*|\$!", x) for x in pids)
    if prog in ("pkill", "killall"):
        return not any("$" in w for w in rest)
    return not any(KILL_WORD.search(w) for w in words)


def kills(parts, target):
    """Whether the command runs kill, pkill or killall (itself or through
    xargs) with TARGET (claude, tmux) named by it or by a part that feeds it
    (pgrep claude | xargs kill, kill $(pidof tmux), tmux's #{pane_pid}). Nothing
    feeds kills that all say themselves what they end (kill 4242; ps aux | grep x)."""
    if not any(p in ("kill", "pkill", "killall") or (p == "xargs" and "kill" in w) for p, _, w in parts):
        return False
    if all(says_what(*x) for x in parts):
        parts = [x for x in parts if x[0] in ("pkill", "killall")]
    return lists_all(parts) or any(p in FEEDERS and feeds_target(p, rest, w, target) for p, rest, w in parts)


def killed_by(parts):
    """The words that say what the command's kills are for: pkill's and killall's own, else
    those of the programs that may feed a kill. Of a path only its last name counts (a
    scratch folder's holds claude), but a script (awk '/claude/{..}') counts whole."""
    own, fed = [], []
    for p, rest, _ in parts:
        words = [w if re.search(r"[{}]", w) or p == "sed" else base(w) for w in rest if not w.startswith("-")]
        if p in ("pkill", "killall"):
            own += words
        elif p in FEEDERS - {"tmux", "t"}:
            fed += words
    return own or fed


def kill_spot(cmd, segs, words):
    """What a refusal of a kill shows: the line of CMD with the part whose words are WORDS, since
    what feeds a kill stands beside it (pgrep x | xargs kill)."""
    seg = next((sg for sg in segs if sg.words is words), None)
    if seg is None or seg.source is not cmd:
        return seg or cmd
    line, k = Seg(), seg.start + shellpath.PART_LEAD.match(cmd[seg.start : seg.stop]).end()
    line.source, line.start, line.stop = cmd, cmd.rfind("\n", 0, k) + 1, (cmd + "\n").index("\n", k)
    return line


def check_kills(cmd, ctx):
    named = KILLERS.search(cmd)
    if not named:
        return
    ok, parts, segs = kill_parts(cmd)
    if not ok:
        hit = re.search(r"claude|tmux", cmd)
    if broad := kills_broad(parts):
        ctx.deny(
            "send",
            "this kills every process of a user, group or session (every process with pid -1, your own group with "
            "0, your own claude with $PPID), the fleet's agents among them.",
            END_OWN,
            CLOSE,
            spot=(ctx.spot, kill_spot(cmd, segs, broad)),
            word=next((base(w) for w in broad if KILL_WORD.fullmatch(base(w))), ""),
        )
    # A pattern may match both (pkill claude: the tmux server's command line names claude), or
    # neither by name (pkill node): the ways follow the one the command names.
    low = re.sub(r"\[(.)\]", r"\1", " ".join(killed_by(parts)).lower()) if ok else cmd.lower()  # (grep '[c]laude' keeps itself out)
    if "#{pane_pid}" in cmd and not any(p in ("pkill", "killall") for p, _, _ in parts):
        low = "claude"  # (a pane's process is its agent)
    elif "#{pid}" in cmd:
        low += " tmux"  # (the server's own)
    found = []
    unsure = "the guard cannot tell which processes this ends, and the fleet's agents or their tmux server may be among them."
    if kills(parts, "tmux") or (not ok and hit and hit.group(0) == "tmux"):
        found.append(("this kills the tmux server the fleet's agents run in." if "tmux" in low else unsure, [own_tmux("kill-server"), CLOSE] if "tmux" in low else [END_OWN, CLOSE]))
    if kills(parts, "claude") or (not ok and hit and hit.group(0) == "claude"):
        found.append(("this kills Claude Code processes, the fleet's agents, past fleet close's checks." if "claude" in low else unsure, [CLOSE, END_OWN] if "claude" in low else [END_OWN, CLOSE]))
    if not found:
        return
    target = "claude" if "claude" in low else "tmux"
    ending = [(p, r, w) for p, r, w in parts if p in ("kill", "pkill", "killall") or (p == "xargs" and "kill" in w)]
    ending = [x for x in ending if x[0] in PATTERN_PROGS and pattern_hits(x[0], x[1], target)] or ending
    spot = (ctx.spot, kill_spot(cmd, segs, ending[0][2]) if ok and ending else cmd)
    for why, ways in found[::-1] if "claude" in low and "tmux" not in low else found:
        ctx.deny("send", why, *ways, spot=spot, word=named[2])


# Waiting on a pull request by asking again and again (#919): one empty or
# failed read ends such a loop as if the PR had merged.
GH_VALUED = {"-R", "--repo", "-q", "--jq", "-t", "--template", "--json", "-i", "--interval"}  # gh pr view's and gh pr checks's options with a value
VAR_NAME = re.compile(r"\$([A-Za-z_]\w*|[0-9@*])|\$\{([^}]*)\}")
COUNTS = re.compile(r"(?:\+\+|--)\s*([A-Za-z_]\w*)|([A-Za-z_]\w*)\s*(?:\+\+|--|[-+*/%]=.*|=.*\b\2\b.*)")  # ++i, i--, i += 1, i = i + 1 in arithmetic
DEFAULT = re.compile(r"(\w+)=\$\{\1:?-[^$`]*\}")  # pr=${pr:-5}: the same value again
LIST_READERS = {"read", "mapfile", "readarray"}  # builtins that fill the variables they name from their input
LAUNCHERS = {"xargs", "parallel"}  # programs that give the command they run words from their input
POLL = (
    "this loop waits on a pull request by running `gh pr view` or `gh pr checks` again and again, and one empty or "
    "failed read ends it as if the PR had changed. A read that fails says nothing about the PR: to try it again, "
    "run it again in your next call."
)


class Loop:
    """A loop some commands stand in. waits: it goes round until something
    changes (while, until, watch), not once per item of a list (for, select,
    while read). names: the variables it sets each round. groups: the ( )
    subshells it stands in."""

    def __init__(self, waits, groups=()):
        self.waits, self.groups, self.names, self.opened = waits, groups, set(), False
        self.cond = []  # a while's or until's condition: its commands before do
        self.segs = []  # every command a round runs, those of functions and shells it starts too

    def settle(self, code):
        """Read what only the whole loop shows (CODE: the Code it is in): a
        while read is a list; which variables differ from round to round."""
        self.code = code
        if any(program(s, wrapped=True) == "read" for s in self.cond):
            self.waits = False
        self.sleeps = any(sleeps(s) for s in self.segs)
        self.listens = any(gh_names(s.words, k)[:2] == ["event", "listen"] for s in self.segs for k in s.gh)
        size, order = -1, self.segs
        while size != len(self.names):
            size, order = len(self.names), order[::-1]
            fixed = {}  # variable -> the loops inside this one round each command that gives it a fixed value
            for s in order:
                for v in self.reset(s):
                    fixed.setdefault(v, []).append(set(self.inner(s)))
            for s in order:
                inner = self.inner(s)
                self.names |= self.changed(s)
                self.names |= {v for v in self.counted(s) if not any(inner and not at.intersection(inner) for at in fixed.get(v, ()))}

    def inner(self, s):
        """The loops S stands in inside this one."""
        around = self.code.around[id(s)]
        return around[around.index(self) + 1 :]

    def says(self, s, at=None, also=()):
        """Whether S (its words AT, or all of it) names a variable that may
        differ from one round to the next, or one of ALSO."""
        words = [w for i, w in enumerate(s.words) if (at is None or i in at) and i in s.var_words]
        words += [t for _, t in s.redirs] if at is None else []
        words += [f"${{{t}}}" for i, t in s.ariths if at is None or i in at]
        if any(names_in(w) & self.names.union(also) for w in words):
            return True
        return any(self.says(kid, None, also) for i, kid in self.code.kids.get(id(s), ()) if at is None or i in at)

    def reset(self, s):
        """The variables S gives the same value each round: a count that a loop
        inside this one keeps starts again from it."""
        if program(s) == "set":
            return POSITIONS
        return {name for i, name in assigned(s) if not self.says(s, {i}, (name,))}

    def counted(self, s):
        """The variables S moves on from their last value: i++, n=$((n+1)),
        n=$n1, shift. (The head of for ((n=1; ..; n++)) is that loop's own.)"""
        if id(s) in self.code.heads:
            return set()
        prog, words, pi = program(s), s.words, program_index(s.words)
        out = {name for i, name in assigned(s) if self.says(s, {i}, (name,)) and not DEFAULT.fullmatch(s.words[i])}
        if prog == "printf" and "-v" in words:
            out |= {v for v in read_names(words[words.index("-v") + 1 :][:1]) if self.says(s, None, (v,))}
        for m in (m for _, t in s.ariths for m in COUNTS.finditer(t)):
            out.add(m.group(1) or m.group(2))
        for w in words[pi + 1 :] if prog == "let" else ["".join(words[pi:] or words[-1:])]:
            m = COUNTS.fullmatch(w) if "$" not in w else None
            out |= {m.group(1) or m.group(2)} if m else set()
        return out | (POSITIONS if prog == "shift" and self in self.code.own[id(s)] else set())

    def changed(self, s):
        """The variables S sets to a value that may differ each round: built
        from one that does, or the next line of a list."""
        out = {name for i, name in assigned(s) if self.says(s, {i})}
        out |= {v for v, vals in loop_vars(s.words) if vals and self.says(s)}
        if program(s) == "set" and self.says(s):  # set -- $line
            out |= POSITIONS
        if program(s) == "getopts":
            out |= {"OPTARG", *read_names(s.words[program_index(s.words) + 1 :])}
        if program(s) in LIST_READERS:
            feeds = any(op == "<" for op, _ in s.redirs) or s.herestrings or s.piped  # its own input, new each round
            if not self.waits or self.says(s) or not (self.inner(s) or feeds):
                out |= read_names(s.words[program_index(s.words) + 1 :])
        first = self.code.args.get(id(s), len(s.words))
        for i in range(first, len(s.words)):  # the words it hands on as $1, $2 ..
            if self.says(s, {i}):
                out |= {str(i - first + 1), "@", "*"}
        return out

    def polls(self, s, k, fed):
        """Whether this loop reads the same pull request each round, with a
        wait between (S: the gh command, gh its word K; FED: a launcher gives
        it more words)."""
        which, repo = pr_read(s.words, k)
        if self.says(s, which):
            return False
        moves = {"cd", "pushd"} | (set() if which else {"git"})  # (the current branch's PR; 5 in the folder's repo)
        if not repo and ("GH_REPO" in self.names or any(self.says(x) for x in self.segs if program(x) in moves)):
            return False
        if self.listens and not any(x in self.cond for x in self.code.chain(s)):
            return False  # (each round waits for gh event listen; a read the loop's end hangs on still polls)
        return self.waits or (self.sleeps and not fed)


POSITIONS = frozenset("123456789@*")


def names_in(w):
    """The variables the word W expands: $NAME, and every name in a ${...}
    (${prs[i]})."""
    return {x for a, b in VAR_NAME.findall(w) for x in ([a] if a else re.findall(r"[A-Za-z_]\w*|[0-9@*]", b))}


def read_names(words):
    """The variables the words after a read name."""
    return {w for w in words if re.fullmatch(r"[A-Za-z_]\w*", w)} or {"REPLY"}


def assigned(s):
    """(index, NAME) of each NAME=value word of S."""
    return [(i, re.match(r"\w+", w).group(0)) for i, w in enumerate(s.words) if ASSIGN.match(w)]


def program(s, wrapped=False):
    """The program S runs, or "" (WRAPPED: the one its wrappers start)."""
    k = program_index(s.words)
    k = effective_index(s.words, k) if wrapped else k
    return base(s.words[k]) if k < len(s.words) else ""


def sleeps(s):
    """Whether S waits: sleep, or read with a time limit."""
    prog = program(s, wrapped=True)
    return prog == "sleep" or (prog == "read" and any(re.match(r"-[a-zA-Z]*t", w) for w in s.words))


def gh_words(words, k):
    """The indexes of the words of the gh at K that are no option and no
    option's value."""
    out, i = [], k + 1
    while i < len(words):
        if words[i].startswith("-"):
            i += 2 if words[i] in GH_VALUED else 1
        else:
            out.append(i)
            i += 1
    return out


def gh_names(words, k):
    return [words[i] for i in gh_words(words, k)]


def pr_read(words, k):
    """(the indexes of the words that say which pull request the gh pr command
    at word K reads, whether they name its repo too)."""
    repo = {j for j in range(k) if words[j].startswith("GH_REPO=")}
    for i in range(k + 1, len(words)):
        if words[i] in ("-R", "--repo"):
            repo.add(i + 1)
        elif words[i].startswith(("-R", "--repo=")):
            repo.add(i)
    which = set(gh_words(words, k)[2:])
    return which | repo, bool(repo) or any("://" in words[i] for i in which)


def subshells(lst):
    """{id: the ( )s it stands in} for each command of the list LST. The ( )
    around a case pattern, (a), is no subshell (Seg.groups counts its ()."""
    out, stack, before = {}, (), None
    for n, s in enumerate(lst):
        if s.sep == "(" and not (s.pattern and shellpath.lead(s.words)[1] is None):
            stack += (n,)
        elif s.sep == ")" and not before.pattern:
            stack = stack[:-1]
        out[id(s)], before = stack, s
    return out


def before_leaving(lst, groups):
    """{id: the ( )s it leaves a loop in} for each command of the list LST that
    a break, exit or return always follows, with nothing between that could
    skip it (GROUPS: subshells' answer)."""
    out, leaves, outer = {}, False, []  # outer: the same for the ( )s around, read from the end
    for s, after in zip(lst[-2::-1], lst[:0:-1]):
        w = after.words[:1]
        if after.sep == ")" and not s.pattern:
            outer.append((leaves, groups[id(after)]))
            leaves = False
        elif after.sep == "(" and outer and not after.pattern:
            leaves = outer.pop()[0]
        elif after.sep not in (";", "\n", "|", "|&", "&&", "||") or (w and (w[0] in shellpath.KEYWORDS or w[0] in ("for", "select", "case", "continue"))):
            leaves = False
        elif w in (["break"], ["exit"], ["return"]) and after.sep in (";", "\n"):
            leaves = True
        at = [where for ends, where in [*outer, (leaves, groups[id(s)])] if ends]
        if at:
            out[id(s)] = at[-1]
    return out


class Code:
    """The commands a shell text runs, those of the shells, functions and
    substitutions in it too, and the loops each stands in."""

    def __init__(self, text, ctx):
        self.ctx = ctx
        self.segs = []  # every command
        self.own = {}  # id -> the loops of its own command list around it
        self.up = {}  # id -> the command whose substitution or shell code it is in
        self.kids = {}  # id -> (word index, command) of each substitution in it
        self.bodies = {}  # function -> the commands of its body
        self.args = {}  # id -> the index of the word it hands on as $1
        self.heads = set()  # ids of the commands in the (( )) of a for
        self.reads = []  # (command, index of its gh, whether a launcher gives it words)
        self.read(text, None, [], 0)
        calls = [s for s in self.segs if program(s) in self.bodies]
        self.called = {}  # id -> the loops a function's body runs in because a call stands in them
        grew = True
        while grew:
            grew = False
            calls = calls[::-1]  # (a chain of calls settles in two passes, whichever way it runs)
            for s in calls:
                self.args[id(s)] = program_index(s.words) + 1
                around = self.inside(s)
                for b in self.bodies[program(s)]:
                    has = self.called.setdefault(id(b), [])
                    new = [x for x in around if x not in has]
                    has += new
                    grew = grew or bool(new)
        self.around = {id(s): self.inside(s) for s in self.segs}

    def chain(self, s):
        """S, the command whose substitution or code it is in, and so on up."""
        while s is not None:
            yield s
            s = self.up[id(s)]

    def inside(self, s):
        """The loops S runs in, outermost first."""
        return list(dict.fromkeys(x for t in [*self.chain(s)][::-1] for x in [*self.called.get(id(t), ()), *self.own[id(t)]]))

    def read(self, text, up, outer, depth):
        """Read TEXT, code the command UP runs (OUTER: a watch around it)."""
        if depth > 8:
            return  # (analyze refuses shells nested this deep)
        segs = Lexer(text).run()
        self.place(segs)
        self.segs += segs
        for s in segs:
            if s.parent is not None:
                self.kids.setdefault(id(s.parent[0]), []).append((s.parent[1], s))
            else:
                self.own[id(s)] = [*outer, *self.own[id(s)]]
            self.up[id(s)] = s.parent[0] if s.parent is not None else up
            words, pi, s.gh = s.words, program_index(s.words), []
            if pi >= len(words):
                continue
            ei = effective_index(words, pi)
            ep, code, fed, found = run_code(s, pi)
            texts = [*code, *fed, *(s.bodies if ep in RUNNERS or found else ())]
            if ep in ("ssh", "su", "wsl", "wsl.exe", "tmux"):  # their command is one quoted word
                texts += [w for w in words[ei + 1 :] if re.search(r"\s", w)]
            if ep in SHELLS and code:  # bash -c CODE NAME $1 $2 ..
                self.args[id(s)] = next((i for i, w in enumerate(words) if w in code), len(words)) + 2
            runs = kind_of(s, ei, self.ctx, [self.ctx.cwd], {}) == "exec"  # (echo gh pr view: text)
            for k in range(ei, len(words)):
                if k > ei and not runs:
                    break
                if base(words[k]) == "gh":
                    s.gh.append(k)
                    if gh_names(words, k)[:2] in (["pr", "view"], ["pr", "checks"]) and "--watch" not in words:  # (--watch waits by itself)
                        self.reads.append((s, k, base(words[ei]) in LAUNCHERS))
                elif base(words[k]) == "watch":
                    self.read(" ".join(words[k + 1 :]), s, [Loop(True)], depth + 1)
                    break
            for t in dict.fromkeys(texts):
                self.read(t, s, [], depth + 1)

    def place(self, segs):
        """Put each of SEGS in the loops of its own command list, and in the
        function whose body it is. A list a for loop walks is read once, before
        the loop, so it stands outside it."""
        lists = {}
        for s in segs:
            lists.setdefault(s.scope, []).append(s)
        for lst in lists.values():
            stack, group_fn, pending = [], {}, None  # stack: (the ( )s it opened in, a Loop or a { }'s function name)
            groups = subshells(lst)
            top, last = None, before_leaving(lst, groups)
            for n, s in enumerate(lst):
                words, at = s.words, groups[id(s)]
                i, head, _ = shellpath.lead(words)
                if s.pattern and head is None:
                    self.own[id(s)] = []  # (a case pattern: no command, and a while) opens nothing)
                    continue
                if pending and n > pending[2] and len(at) > pending[1]:
                    group_fn[at[pending[1]]] = pending[0]  # f() ( .. )
                    pending = None
                if top and not top.opened and not top.waits and len(at) > len(top.groups):
                    top.names |= set(re.findall(r"[A-Za-z_]\w*", " ".join([*words, *(t for _, t in s.ariths)])))  # for ((i=0; ..))
                    self.heads.add(id(s))
                empty = [x.sep for x in lst[n + 1 : n + 3]] == ["(", ")"] and not lst[n + 1].words  # NAME ()
                for k, w in enumerate(words[:i] if head is None else words[: head + 1]):
                    if w in ("while", "until", "for", "select"):
                        top = Loop(w in ("while", "until"), at)
                        top.names |= {v for v, _ in loop_vars(words[k:])} if not top.waits else set()
                        stack.append((at, top))
                    elif w == "do" and top:
                        top.opened = True
                    elif w == "function":
                        pending = (words[k + 1] if k + 1 < len(words) else "", len(at), n + empty)
                    elif w == "{" and top and not top.opened and not top.waits:
                        top.opened = True  # for x in ..; { .. }
                    elif w == "{":
                        stack.append((at, pending and pending[0]))
                        pending = None
                    elif w in ("}", "done") and stack and stack[-1][0] == at:  # (not (( done )), a variable)
                        stack.pop()
                        top = next((x for _, x in reversed(stack) if isinstance(x, Loop)), None)
                if empty and i == len(words) - 1:
                    pending = (words[-1], len(at), n + 1)  # f() ..: past its empty ( )
                if top and top.waits and not top.opened:
                    top.cond.append(s)
                own = [x for _, x in stack if isinstance(x, Loop) and (x.waits or x.opened)]
                ended = [x for x in own if x.groups == last.get(id(s))][-1:]  # (that loop ends right after it: it runs once)
                own = [x for x in own if x not in ended]
                self.own[id(s)] = own
                for f in [x for _, x in stack if isinstance(x, str)] + [group_fn[g] for g in at if g in group_fn]:
                    self.bodies.setdefault(f, []).append(s)


def check_pr_polls(cmd, ctx):
    """A loop that waits on a pull request by reading it again and again: a
    while, until or watch, or a for, select or while read with a sleep in it,
    whose rounds each run gh pr view or gh pr checks on the same PR. A loop
    over a list of PRs reads each once, and passes. Read from the command's
    structure, so text that quotes such a loop (an issue body, a heredoc
    written to a file) is no loop."""
    if "gh" not in cmd or "pr" not in cmd:
        return
    code = Code(cmd, ctx)
    loops = dict.fromkeys(x for s, _, _ in code.reads for x in code.around[id(s)])
    for s in code.segs if loops else ():
        for x in code.around[id(s)]:
            x.segs.append(s)
    for x in loops:
        x.settle(code)
    polled = next(((s, k) for s, k, fed in code.reads for x in code.around[id(s)] if x.polls(s, k, fed)), None)
    if polled:
        ctx.deny("poll", POLL, *pr_ways(polled[0].words, polled[1]), spot=(ctx.spot, polled[0]), word="gh")


# --- a whole test suite outside the heavy pool (#940), a timeout around the pool (#953) ---
# Refused only where the guard is sure: a word it cannot read (a variable, a $(...))
# may name one file, so the run passes.
PYTEST_VALUED = {
    "-k", "-m", "-n", "-o", "-c", "-p", "-W", "-r", "--maxfail", "--durations", "--durations-min", "--ignore", "--ignore-glob", "--deselect",
    "--cov", "--cov-report", "--junitxml", "--junit-xml", "--junit-prefix", "--basetemp", "--rootdir", "--confcutdir", "--cov-config", "--tb", "--timeout", "--timeout-method",
    "--dist", "--maxprocesses", "--numprocesses", "--log-level", "--log-cli-level", "--log-file", "--import-mode", "--color", "--capture",
    "--show-capture", "--override-ini", "--config-file", "--verbosity", "--max-worker-restart", "--cache-clear-older", "--pythonwarnings",
}  # fmt: skip
PYTEST_FEW = {  # runs no test, or only the last failures
    "--collect-only", "--co", "--version", "-V", "-h", "--help", "--markers", "--fixtures", "--fixtures-per-test", "--setup-plan", "--cache-show",
    "--lf", "--last-failed", "--sw", "--stepwise", "--trace-config",
}  # fmt: skip
CARGO_VALUED = {
    "-p", "--package", "-F", "--features", "--target", "--profile", "-j", "--jobs", "--manifest-path", "--target-dir", "--message-format", "--color",
    "--exclude", "--config", "-Z", "-C", "--partition", "--retries", "--test-threads", "--skip", "--format", "--cargo-profile", "-P",
}  # fmt: skip
CARGO_FEW = ("--test", "--doc", "--bin", "--example", "--bench", "-E", "--filter-expr", "--filterset", "--no-run", "--help", "-h", "--list", "--version", "-V")
PLAYWRIGHT_VALUED = {
    "-c", "--config", "-j", "--workers", "--project", "--reporter", "--retries", "--repeat-each", "--shard", "--timeout", "--global-timeout",
    "--trace", "--output", "--max-failures", "--tsconfig", "-gv", "--grep-invert", "--name", "--update-snapshots",
}  # fmt: skip
PLAYWRIGHT_FEW = ("-g", "--grep", "--list", "--help", "-h", "--last-failed", "--only-changed", "--test-list")
MAKE_VALUED = ("CfIoWEO", ("directory", "file", "makefile", "include-dir", "old-file", "assume-old", "what-if", "new-file", "assume-new", "eval"))
MAKE_DRY = re.compile(r"-(?:(?![CfIoWEO])[A-Za-z])*[nqtvh][A-Za-z]*|--(dry-run|just-print|recon|question|touch|version|help)")
PARALLEL_WORKERS = 3  # pytest -n of this or more is a heavy run whatever it names: each worker takes 200-300 MiB
MAKEFILE_MAX = 1 << 18  # bytes; a larger Makefile is not read


def operands_of(rest, valued, guess=False):
    """REST's words that are no option and no option's value; with GUESS, a long option
    not listed in VALUED takes the word after it too."""
    out, i = [], 0
    while i < len(rest):
        if rest[i] == "--":
            return out + rest[i + 1 :]
        if rest[i].startswith("-") and rest[i] != "-":
            i += 2 if rest[i] in valued or (guess and re.fullmatch(r"--[\w-]+", rest[i])) else 1
        else:
            out.append(rest[i])
            i += 1
    return out


def option_values(rest, *names):
    """The value of each of the options NAMES in REST: apart, after =, or attached to a short one."""
    out = []
    for i, w in enumerate(rest):
        for n in names:
            if w == n:
                out.append(rest[i + 1] if i + 1 < len(rest) else "")
            elif w.startswith(n + "=") or (len(n) == 2 and w.startswith(n)):
                out.append(w[len(n) :].removeprefix("="))
    return out


def names_all_tests(path):
    """Whether PATH, given to pytest, is a repo's whole test folder: tests, ., web/tests/,
    test_*.py, or its unit tests (tests/unit: most of the sisters' tests); not a file,
    a test or another folder inside one."""
    parts = [x for x in path.split("/") if x not in ("", ".")]
    if parts and re.fullmatch(r"(test_)?\*(_test)?\.py", parts[-1]):
        parts.pop()
    if not parts:
        return True
    if parts[-1] == "unit" and len(parts) > 1:
        parts.pop()
        return parts[-1] in ("tests", "test")
    return parts[-1] in ("tests", "test", "..")


def whole_pytest(rest):
    joined = [re.fullmatch(r"-([qvsxl]+)([kmn].*)", w) for w in rest]  # -xk foo is -x -k foo
    rest = [x for w, m in zip(rest, joined) for x in ([f"-{m[1]}", f"-{m[2]}"] if m else [w])]
    if PYTEST_FEW.intersection(rest):
        return False
    if any(v in ("auto", "logical") or (v.isdecimal() and (len(v) > 9 or int(v) >= PARALLEL_WORKERS)) for v in option_values(rest, "-n", "--numprocesses")):
        return True
    if option_values(rest, "-k") or any("$" in m or not re.match(r"\s*\(?\s*not\b", m) for m in option_values(rest, "-m")):
        return False  # (-m browser picks some; -m "not slow" leaves out a few)
    reads = [operands_of(rest, PYTEST_VALUED, guess) for guess in (False, True)]  # an option of a plugin may take a value: sure both ways
    if any("$" in w or w.startswith("@") for ops in reads for w in ops) or any("$" in w.split("=")[0] for w in rest if w.startswith("-")):
        return False
    return all(not ops or any(names_all_tests(x) for x in ops) for ops in reads)


def whole_cargo(rest):
    rest = rest[1:] if rest[:1] and rest[0].startswith("+") else rest
    ops = operands_of([w for w in rest if w != "--"], CARGO_VALUED)
    sub = 2 if ops[:2] in (["nextest", "run"], ["nextest", "r"]) else 1 if ops[:1] in (["test"], ["t"]) else 0
    return bool(sub) and len(ops) == sub and not has_flag([w for w in rest if w != "--"], CARGO_FEW) and not any("$" in w for w in rest)


def whole_playwright(rest):
    ops = operands_of(rest, PLAYWRIGHT_VALUED)
    return ops == ["test"] and not has_flag(rest, PLAYWRIGHT_FEW) and not any("$" in w for w in rest)


class Makefile:
    """A Makefile's variables and rules, as far as finding a target's commands needs."""

    def __init__(self, text, given, environ, spend):
        self.spend = spend  # Ctx.spend
        spend(len(text) // 256)
        self.vars, self.rules, self.first, now = {"MAKE": "make", **environ}, {}, None, []
        for line in re.sub(r"\\\n[ \t]*", " ", text).split("\n"):
            if line.startswith("\t"):
                for t in now:
                    self.rules[t][1].append(line.strip())
                continue
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            now, line = [], re.sub(r"\s{2,}", " ", line)  # (a long run of spaces is slow to match)
            if m := re.match(r"\s*(?:export\s+|override\s+)*([\w.-]+)\s*([?+!]|::?:?)?=\s*(.*)", line):
                name, how, value = m[1], m[2], re.sub(r"\s+#.*", "", m[3])
                if how == "+":
                    value = f"{self.vars.get(name, '')} {value}".strip()
                if how != "?" or name not in self.vars:
                    self.vars[name] = value
            elif m := re.match(r"([^\s:#=][^:#=]*?)\s*::?(?!=)([^;#]*)(?:;([^#]*))?", line):
                now = self.expand(m[1]).split()
                self.first = self.first or next((t for t in now if not t.startswith(".")), None)
                for t in now:
                    rule = self.rules.setdefault(t, ([], []))
                    rule[0].extend(self.expand(m[2]).split())
                    if (m[3] or "").strip():
                        rule[1].append(m[3].strip())
        self.vars.update(given)

    def expand(self, text, depth=0, args=None):
        """TEXT with its variables, $(call ..) and both branches of an $(if ..) put in; an
        unset name is empty. What only make knows ($<, $(wildcard ..)) is $_, a word not known."""
        self.spend(1 + len(text) // 256)
        out, i = [], 0
        while i < len(text) and len(out) < 4096:
            j = text.find("$", i)
            if j < 0 or j + 1 >= len(text):
                break
            out.append(text[i:j])
            c = text[j + 1]
            i = j + 2
            if c == "$":
                out.append("$")
            elif c in "({":
                close, deep, k = ")" if c == "(" else "}", 1, i
                while k < len(text) and deep:
                    deep += (text[k] == c) - (text[k] == close)
                    k += 1
                inner, i = text[i : k - 1], k
                if depth > 8:
                    continue
                if args and inner in args:
                    out.append(args[inner])
                elif re.fullmatch(r"[\w.-]+", inner):
                    out.append(self.expand(self.vars.get(inner, ""), depth + 1, args))
                elif inner.startswith("call "):
                    name, *given = [self.expand(x, depth + 1, args) for x in self.split(inner[5:])]
                    out.append(self.expand(self.vars.get(name.strip(), ""), depth + 1, {str(n): x for n, x in enumerate(given, 1)}))
                elif re.fullmatch(r"shell (.*\s)?nproc(\s+2>\s*\S+)?\s*", inner):
                    out.append("auto")  # as pytest -n counts it
                elif inner.startswith("strip "):
                    out.append(self.expand(inner[6:], depth + 1, args).strip())
                elif inner.startswith("or "):
                    out.append(next((x for x in (self.expand(y, depth + 1, args) for y in self.split(inner[3:])) if x.strip()), ""))
                elif inner.startswith("if "):  # either branch may be the one taken
                    out += [" " + self.expand(x, depth + 1, args) for x in self.split(inner[3:])[1:]]
                elif not inner.startswith(("info ", "warning ", "eval ")):  # (these leave nothing)
                    out.append("$_")
            else:
                out.append(self.vars.get(c, "$_"))
        out.append(text[i:])
        return "".join(out)[: 1 << 14]

    @staticmethod
    def split(text):
        """TEXT at its commas, those inside a $(..) apart."""
        parts, deep = [""], 0
        for c in text:
            deep += (c in "({") - (c in ")}")
            if c == "," and not deep:
                parts.append("")
            else:
                parts[-1] += c
        return parts

    def commands(self, targets):
        """The recipe lines TARGETS and what they need run, their variables put in."""
        todo, done = [*targets], set()
        while todo:
            t = todo.pop()
            if t in done or t not in self.rules:
                continue
            done.add(t)
            todo += self.rules[t][0]
            for line in self.rules[t][1]:
                yield self.expand(line).lstrip("@-+ ")


def whole_make(rest, folder, ctx, env, depth, environ):
    """Whether make run with REST in FOLDER, ENVIRON set for it, runs a whole suite: the Makefile's recipes
    for its targets, read as the commands they are."""
    given = dict(w.split("=", 1) for w in rest if ASSIGN.match(w) and "+=" not in w)
    dirs, files, targets, i = [], [], [], 0
    while i < len(rest):
        w = rest[i]
        if MAKE_DRY.fullmatch(w):
            return False
        width = option_width(w, *MAKE_VALUED) if w.startswith("-") else 1
        if w in ("-j", "--jobs", "-l") and rest[i + 1 : i + 2] and rest[i + 1].isdigit():
            width = 2
        elif m := re.fullmatch(r"-C(.+)|--directory=(.+)", w) or (w in ("-C", "--directory") and re.fullmatch(r"(.+)()", rest[i + 1] if i + 1 < len(rest) else "")):
            dirs.append(m[1] or m[2])
        elif m := re.fullmatch(r"-f(.+)|--(?:make)?file=(.+)", w) or (w in ("-f", "--file", "--makefile") and re.fullmatch(r"(.+)()", rest[i + 1] if i + 1 < len(rest) else "")):
            files.append(m[1] or m[2])
        elif not w.startswith("-") and not ASSIGN.match(w):
            targets.append(w)
        i += width
    if any("$" in w for w in targets + files):
        return False
    for d in dirs if depth else ():  # (the walk has moved the command itself: FOLDER is where its -C points)
        folder = resolve_dir(folder, expand_home(d, ctx, env))
    if "$" in folder or folder.startswith(UNKNOWN_DIR):
        return False
    text = ""
    for name in files or ("GNUmakefile", "makefile", "Makefile"):
        try:
            path = os.path.join(folder, expand_home(name, ctx, env))
            if os.path.isfile(path) and os.path.getsize(path) <= MAKEFILE_MAX:  # (a pipe or a device would block)
                with open(path, encoding="utf-8", errors="replace") as f:
                    text += f.read() + "\n"
                if not files:
                    break
        except (OSError, ValueError):
            return False
    mk = Makefile(text, given, environ, ctx.spend)
    return any(suite_in(line, folder, ctx, env, depth + 1) for line in mk.commands(targets or [mk.first]))


def suite_in(text, folder, ctx, env, depth):
    """Whether the shell TEXT, run in FOLDER, runs a whole suite outside the pool."""
    if depth > 4 or not re.search(r"pytest|py\.test|cargo|playwright|make", text):
        return False
    segs = Lexer(text).run()
    ctx.spend(20 + len(text) // 8 + 4 * len(segs))
    for s in segs:
        pi = program_index(s.words)
        if pi < len(s.words) and not takes_slot(s.words, pi) and whole_suite(s.words, pi, folder, ctx, env, depth):
            return True
    return False


def slot_index(words, pi, ei):
    """The index of the fleet of a fleet heavy among the wrappers from PI to the program at EI, or None."""
    return next((k for k in range(pi, ei + 1) if base(words[k]) == "fleet" and words[k + 1 : k + 2] == ["heavy"]), None)


def takes_slot(words, pi):
    """Whether the command at PI runs what it is given in the heavy pool, or on another machine."""
    ei = effective_index(words, pi)
    if base(words[ei]) == "ssh" or slot_index(words, pi, ei) is not None:
        return True
    if any(base(w) == "heavy.sh" for w in words[pi : ei + 3]):
        return True
    return any(base(w) == "flock" for w in words[pi : ei + 1]) and any("heavy" in w or "$" in w for w in words[pi:])


def module_run(rest):
    """(the module, its arguments) of a python run with REST, or ("", [])."""
    k = 0
    while k < len(rest) and rest[k].startswith("-") and rest[k] != "-m":
        k += 2 if rest[k] in ("-W", "-X") else 1
    return (rest[k + 1], rest[k + 2 :]) if rest[k : k + 1] == ["-m"] and k + 1 < len(rest) else ("", [])


def whole_suite(words, pi, folder, ctx, env, depth=0):
    """Whether the command at PI of WORDS, run in FOLDER, runs a repo's whole test suite."""
    ei = effective_index(words, pi)
    prog, rest = base(words[ei]), words[ei + 1 :]
    if any(w.startswith("PYTEST_ADDOPTS=") for w in ctx.all_words) or any(base(w) == "command" and re.match(r"-p?[vV]", x) for w, x in zip(words[pi:ei], words[pi + 1 : ei + 1])):
        return False  # (options not seen here; a look for the program)
    if re.fullmatch(r"python[0-9.]*", prog):
        prog, rest = module_run(rest)
    if prog == "coverage" and rest[:1] == ["run"]:
        prog, rest = module_run(rest[1:])
        if prog != "pytest":
            return False
    if prog in ("pytest", "py.test"):
        return whole_pytest(rest)
    if prog == "cargo":
        return whole_cargo(rest)
    if prog in ("npx", "bunx", "pnpx", "pnpm", "yarn", "npm", "playwright"):
        k = ei
        while prog != "playwright" and k < len(words) and (k == ei or words[k].startswith("-") or words[k] in ("exec", "x", "dlx")):
            k += 2 if words[k] in ("-p", "--package") else 1
        return k < len(words) and re.fullmatch(r"playwright(@.*)?", base(words[k])) is not None and whole_playwright(words[k + 1 :])
    return prog in ("make", "gmake") and whole_make(rest, folder, ctx, env, depth, dict(w.split("=", 1) for w in words[:ei] if ASSIGN.match(w)))


def seconds(w):
    """timeout's DURATION W in seconds, or None: not read, or no limit (0, or past any run)."""
    m = re.fullmatch(r"(\d{1,9}(?:\.\d+)?)([smhd]?)", w)
    return float(m[1]) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[m[2]] or None if m else None


def outer_timeout(words, pi):
    """(the index past a timeout at PI and its DURATION, the seconds it gives), or (PI, None)."""
    if pi >= len(words) or base(words[pi]) != "timeout":
        return pi, None
    k = pi + 1
    while k < len(words) and words[k].startswith("-"):
        k += option_width(words[k], *shellpath.WRAPPER_GETOPT["timeout"][:2])
    return (k + 1, seconds(words[k])) if k < len(words) else (pi, None)


def typed(s, i):
    """Word I of S as the agent may type it again, or None: a $(...) in it is not known here."""
    w = s.words[i]
    if SUBST in w or i in s.subst_words or i in s.arith_words or (i in s.var_words and w.count("$") != s.dollars.get(i)):
        return None  # (a $ in single quotes beside one that is expanded: "$HOME"'$x')
    if "/dev/fd/" in w or (i in s.var_words and re.search(r"\$\{[^}]*[\\\"'`{]|\$\$", w)):
        return None  # (a <(...) as bash names it, a ${..} whose own quotes the words no longer show)
    if i in s.glob_words or i in s.split_words or i in s.tilde_words:
        return w if i not in s.quoted_words and re.fullmatch(r"[\w./~$*?\[\]{},:=@%+-]+", w) else None
    name, value = w.split("=", 1) if ASSIGN.match(w) and i < program_index(s.words) else ("", w)
    if i in s.var_words:
        value = '"' + re.sub(r'(["\\`])', r"\\\1", value) + '"'
    elif value or not name:
        value = shlex.quote(value)
    return f"{name}={value}" if name else value


def in_pool(s, pi):
    """The command at PI of S as it runs in the pool, or "" when it holds what the guard
    cannot write again: its variables, FLEET_HEAVY_TIMEOUT for a timeout around it (which
    would count the wait too; one the guard cannot read stays, inside), then fleet heavy."""
    k, limit = outer_timeout(s.words, pi)
    k = k if limit else pi
    while k < len(s.words) and s.words[k] in ("exec", "command", "builtin"):  # (a builtin: the pool runs programs)
        k += 1
    if s.words[k : k + 1] and s.words[k].startswith("-"):  # (exec -a NAME)
        return ""
    words = [typed(s, i) for i in range(len(s.words)) if i >= k or (i < pi and ASSIGN.match(s.words[i]))]
    if None in words or len(words) > 60:
        return ""
    at = sum(1 for i in range(pi) if ASSIGN.match(s.words[i]))
    cmd = " ".join([*words[:at], *([f"FLEET_HEAVY_TIMEOUT={int(limit) or 1}"] if limit else []), "fleet heavy", *words[at:]])
    return cmd if len(cmd) <= 400 and "`" not in cmd and "\n" not in cmd else ""


def placed(lead, cmd, s, segs, opened, ctx):
    """The way that names CMD, S's own command in the pool: with the cd it needs where that
    is all the parts of the command before it do, or said to go where S stands in the
    command (SEGS its parts, or None in a nested one; OPENED the folders its shell may be in)."""
    before = list(itertools.takewhile(lambda x: x is not s, segs or []))
    if segs is None or len(opened) != 1 or "/:" in opened[0] or any(base("".join(x.words[:1])) != "cd" for x in before):
        return way("heavy", lead + ", in its place in your command", cmd)
    if opened[0] != ctx.cwd:
        d = tilde(opened[0], ctx)
        cmd = f"cd {'~/' + shlex.quote(d[2:]) if d.startswith('~/') else d if d == '~' else shlex.quote(d)} && {cmd}"
    return way("heavy", lead, cmd)


FEWER = way("fewer-tests", "Or name the test files your change reaches: a few, with at most 2 workers, need no slot.")


def bash_q(w):
    """W as bash's printf %q writes it, for the words a heavy run is logged under."""
    if not w:
        return "''"
    if re.search(r"[\x00-\x1f\x7f]", w):
        return None  # ($'..': no key is matched)
    w = re.sub(r"([^\w@%+=:./~#-]|(?<![\s\S])[~#])", lambda m: m[1] if ord(m[1]) > 127 else "\\" + m[1], w)
    return re.sub(r"(?<=[:=])~", r"\\~", w)


def heavy_key(words, folder):
    """The target heavy.sh logs a run of WORDS in FOLDER under: its repo and its words."""
    d, repo = folder, ""
    while d and d != "/" and not repo:
        git = os.path.join(d, ".git")
        if os.path.isdir(git):
            repo = base(d)
        elif os.path.isfile(git):
            with open(git, encoding="utf-8", errors="replace") as f:
                line = f.readline(4096).strip().removeprefix("gitdir: ")
            repo = base(line.split("/.git/worktrees/")[0]) if "/.git/worktrees/" in line else base(d)
        d = os.path.dirname(d)
    quoted = [bash_q(w) for w in words]
    key = "" if None in quoted else f"{repo or base(folder)}: {' '.join(quoted)}"
    return key if len(key) < 200 else ""  # (the log cuts a target there: another's runs may stand under it)


def heavy_runs(key, state):
    """[(seconds waited, seconds run)] of KEY's last 20 runs in the pool's log, but those the
    pool's own limit ended (124, 137): how long such a run takes is not known."""
    out = []
    for name in ("heavy-runs.tsv.1", "heavy-runs.tsv"):
        try:
            with open(os.path.join(state, name), encoding="utf-8", errors="replace") as f:
                for line in f:
                    if line.endswith(f"\t{key}\n"):
                        x = line.split("\t")
                        if len(x) == 9 and re.fullmatch(r"\d{1,9} \d{1,9}", f"{x[2]} {x[3]}") and x[6] not in ("124", "137"):
                            out.append((int(x[2]), int(x[3])))
        except OSError:
            continue
    return out[-20:]


def minutes(s):
    return f"{round(s)} s" if s < 120 else f"{round(s / 60)} min"


def short_timeout(s, pi, folder, ctx, segs):
    """A timeout around fleet heavy that ends before the command would, by the pool's log:
    (reason, ways), or None. A command with no run on record has any."""
    words = s.words
    k, limit = outer_timeout(words, pi)
    if limit is None or folder.startswith(UNKNOWN_DIR):
        return None
    ei = slot_index(words, k, effective_index(words, k)) if k < len(words) else None
    if ei is None or ei + 2 >= len(words):
        return None
    if any(i > ei + 1 for i in s.var_words | s.glob_words | s.tilde_words | s.subst_words | s.arith_words):
        return None
    try:
        key = heavy_key(words[ei + 2 :], folder)
    except OSError:
        return None
    runs = heavy_runs(key, ctx.state) if key else []
    if not runs:
        return None
    longest, waits = max(r for _, r in runs), sorted(w for w, _ in runs)
    wait = waits[len(waits) // 2]
    if limit >= longest + wait:
        return None
    asks = max(int(limit), -(-longest * 5 // 4 // 60) * 60)  # a quarter over the longest, in whole minutes
    own = [typed(s, i) for i in range(len(words)) if i < pi and ASSIGN.match(words[i])], [typed(s, i) for i in range(k, ei)], [typed(s, i) for i in range(ei + 2, len(words))]
    cmd = "" if None in sum(own, []) else " ".join([*own[0], f"FLEET_HEAVY_TIMEOUT={asks}", *own[1], "fleet heavy", *own[2]])
    return (
        f"`timeout {words[k - 1]}` may stop this before it ends: it has run up to {minutes(longest)} here and usually waits {minutes(wait)} "
        "for its slot first, which a timeout around fleet heavy counts too.",
        [placed("Let the pool hold the limit: it counts only the run", cmd, s, segs, [folder], ctx) if cmd and len(cmd) <= 400
         else way("heavy", f"Let the pool hold the limit, which counts only the run: put FLEET_HEAVY_TIMEOUT={asks} before fleet heavy, and no timeout.")],
    )  # fmt: skip


def check_heavy(s, pi, ctx, here, env, opened, segs):
    """The command at PI of S, run in HERE from a shell in OPENED, against the heavy pool's
    two rules (SEGS: placed's). Kept, and refused after every other check, so a command
    refused for more than one cause names the other first."""
    if ctx.held or ctx.heavy or s.pattern or pi >= len(s.words) or not here:
        return
    if not re.search(r"pytest|py\.test|cargo|playwright|make|fleet", " ".join(s.words)):
        return
    if takes_slot(s.words, pi):
        if len(opened) == 1 and (got := short_timeout(s, pi, opened[0], ctx, segs)):
            ctx.heavy = (opened, *got, ctx.spot)
        return
    try:
        whole = all(whole_suite(s.words, pi, folder, ctx, env) for folder in here)
    except TooMuch:
        return
    if whole:
        cmd = in_pool(s, pi)
        lead = "Run it in the pool, which waits for a slot and for the memory it needs"
        run = placed(lead, cmd, s, segs, opened, ctx) if cmd else way("heavy", lead + ": put `fleet heavy` before the command.")
        ctx.heavy = (here, "this runs a whole test suite, or tests on 3 or more workers, outside the fleet's heavy pool, beside every other agent's work; "
                     "such runs have taken the PC's memory (#940).", [run, FEWER], ctx.spot)  # fmt: skip


def deny_heavy(ctx):
    here, reason, ways, spot = ctx.heavy
    ctx.at = here
    ctx.deny("heavy", reason, *ways, spot=spot)


def decide(payload, ctx_home=None):
    """(kind, reason) of the first refusal for PAYLOAD (a str), or None."""
    got = decide_detail(payload, ctx_home)
    return got[:2] if got else None


def decide_detail(payload, ctx_home=None):
    """(kind, reason, detail) of the first refusal for PAYLOAD, or None. DETAIL:
    {"rule", "cwd" (the folders assumed), "path" (the one resolved, or ""),
    "check" (the function that refused), "ways" (the ways out it names), "matched" (the
    piece of the command, secrets masked, or ""), "at" (its "LINE:CHARACTER", or "")}."""
    def bad(why, *ways):  # a payload the guard cannot read: no folder, no path
        return ("malformed", " ".join([why, *(w[1] for w in ways)]), {"rule": "malformed", "cwd": [], "path": "", "check": "decide_detail", "ways": ways, "matched": "", "at": ""})

    try:
        data = json.loads(payload)
    except ValueError as e:
        return bad(f"the hook input is not JSON ({e.__class__.__name__}).")
    if not isinstance(data, dict):
        return bad("the hook input is not a JSON object.")
    tool, ti, cwd = data.get("tool_name"), data.get("tool_input"), data.get("cwd")
    if not isinstance(tool, str) or not isinstance(ti, dict):
        return bad("the hook input has no tool_name or tool_input.")
    if cwd is not None and not isinstance(cwd, str):
        return bad("the hook input's cwd is not a string.")
    home = ctx_home or pwd.getpwuid(os.getuid()).pw_dir

    def call():
        ctx = Ctx(home, cwd if cwd and cwd.startswith("/") else UNKNOWN_DIR)
        ctx.typed = bool(data.get("typed"))  # phylax's adapter says so for Antigravity's and Copilot's
        return ctx

    ctx = call()
    if tool in ("Bash", "Monitor"):  # Monitor runs a shell command as Bash does
        cmd = ti.get("command")
        if not isinstance(cmd, str):
            return None if tool == "Monitor" and "ws" in ti else bad(f"the {tool} call has no command string.")
        try:
            Lexer.as_bash = Lexer.differs = False
            ctx.command = cmd
            analyze(cmd, ctx)
            if Lexer.differs and not ctx.findings:  # the second reading adds refusals and takes none away
                Lexer.as_bash, ctx = True, call()
                ctx.command = cmd
                analyze(cmd, ctx)
        except RecursionError:
            return bad("the command nests substitutions too deeply to read.", SPLIT, SCRIPT)
        finally:
            Lexer.as_bash = False
    elif tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        check_file(tool, ti, ctx)
    else:
        return None
    return (*ctx.findings[0], ctx.details[0]) if ctx.findings else None


# What a refusal's logged command never shows: credentials, as fleet/delegate.sh
# withholds them, and any NAME=value, --flag value or bearer token of a secret.
# A shell word: its quoted parts hold their spaces, a part in escaped quotes too (JSON in a
# string), up to the quote that closes it: one escaped twice stands inside. No part is read
# past 200 escapes, or a text full of them would be read to its end from each one.
ESCAPED = r"""\\"[^"\\]*(?:(?:\\\\(?:\\.|[^"\\])|\\[^"\\])[^"\\]*){0,200}\\{0,2}"|\\'(?!')[^']*'"""
VALUE = rf"""(?:\$'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*"|{ESCAPED}|'[^']*'|\\.|\S)+"""
# The log filter's own forms of a token, letter for letter (fleet/flog.jq, and techne's log
# schema). The installed guard stands beside no flog.jq: test_flog.py compares the two.
LOG_TOKENS = (
    r"sk-ant-[A-Za-z0-9_-]{16,}|(?:gh[pousr]|github_pat)_(?:[A-Za-z0-9]{16,}|[A-Za-z0-9]+_eyJ)[A-Za-z0-9_.-]*|"
    r"x(?:ox[a-z]|app|wfp)[.-][A-Za-z0-9_.%-]{16,}|A[KS]IA[0-9A-Z]{16}"
)
# A name that holds a secret's word: every name the log filter masks, and more. Tried once per
# name, from its start: free to start anywhere in it, the time grows with the cube of a long
# name's length. A short word counts only as a word of its own (no hotpath), and a shell's PWD
# and OLDPWD are folders, as is a pwd= that starts as a path or an expansion does.
SECRET_WORDS = (
    r"token|secret|passw(?:or)?d|passphrase|passcode|auth|credential|cookie|bearer|jwt|"
    r"(?:api|private|access|signing|encryption|master|session|ssh|account|shared)[_-]?key|connection[_-]?string|database[_-]?url|"
    r"(?:db|smtp|mail|user|admin|root|ftp|proxy|login)[_-]?pass(?![a-z])|"
    r"(?-i:(?<![A-Za-z])(?:pwd|otp|dsn|creds?)(?![a-z])|(?:Pwd|Otp|Dsn|Creds?)(?![a-z])|(?<![A-Z])(?:PWD|OTP|DSN|CREDS?)(?![A-Z]))"
)
SECRET_NAME = rf"(?!(?-i:(?:OLD)?PWD)(?![\w-])|(?-i:pwd)=[\"']?[~/.$])(?=[\w-]*(?:{SECRET_WORDS}))[\w-]+"
SECRETS = [  # patterns, compiled on the first refusal (an allowed call never needs them)
    (
        LOG_TOKENS + r"|github_pat_[A-Za-z0-9_]{40,}|glpat-[A-Za-z0-9_-]{20,}|"
        r"xox[abpr]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{35}|hf_[A-Za-z0-9]{30,}|npm_[A-Za-z0-9]{30,}|[rs]k_live_[A-Za-z0-9]{16,}|"
        r"GOCSPX-[A-Za-z0-9_-]{20,}|ya29\.[A-Za-z0-9_-]{20,}|(?<![\w-])eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]*|"
        r"sk-[A-Za-z0-9_-]{0,12}[0-9][A-Za-z0-9_-]{12,}|"
        # a key block whole: to its END line, or all that follows when it has none
        r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----(?:[\s\S]*?-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|[\s\S]*)"
    ),
    # The word after a scheme goes before NAME: VALUE takes the scheme for the value.
    r"(?i)(\b(?:bearer|basic|token)\s+)[A-Za-z0-9._~+/=-]{12,}",
    rf"(?i)(?<![\w-])({SECRET_NAME}[\"'\\]*[ \t]*[:=](?:\s*(?=[\"'])|[ \t]*))" + VALUE,
    rf"(?i)(?<![\w-])(--{SECRET_NAME}\s+)" + VALUE,
    r"(://[^/\s:@]*:)[^/\s@]+(?=@)",
    r"(?i)(\bcookie:\s*)[^\"'\n]+",
    r"(\b(?:sshpass|mysql\w*)\b[^;|&\n]{0,200}?\s-p\s?)" + VALUE,
    r"""(\s(?:-u|--user)[ =]?(?:\$?(["']))?(?!\+)[^\s:"']+:)(?(2)(?:\\[\s\S]|(?!\2)[^\\])+|[^\s"']+)""",
]


def redact(text, hidden=None):
    """TEXT with its secrets masked; what was masked goes to the list HIDDEN. Read twice: a value
    masked the first time no longer ends the one around it (Cookie: a="x"; b=y)."""
    for hide in (hidden, None):
        spans = []
        for rx in SECRETS:
            rx, at = re.compile(rx), 0  # (re caches it)
            while m := rx.search(text, at):
                start = m.end(1) if rx.groups else m.start()
                spans.append((start, m.end()))
                # the next name may stand in this value (--no-cookies --password x): its end is read again
                at = max(start, m.end() - 256) if rx.groups else m.end()
        out, end = [], 0
        for a, b in sorted(spans):
            if hide is not None:
                hide.append(text[a:b])
            if a >= end:
                out += [text[end:a], "<redacted>"]
            end = max(end, b)
        text = "".join(out) + text[end:]
    return text


def unquoted(text):
    """TEXT without its quotes and backslashes: the same words, however they are quoted."""
    return re.sub(r"[\"'\\]", "", text)


def masked_values(command):
    """What is masked in COMMAND wherever it stands there, without its quotes, the longest first."""
    hidden = []
    seen = unquoted(redact(command[:24000], hidden))  # (the time grows with the square of the length)
    hidden = [unquoted(x).lstrip("$(") for x in hidden]
    values = {y.strip() for x in hidden for y in (x, re.split(r"[;&|)]", x)[0])}  # (A=value; cmd: masked with its ;)
    return sorted((x for x in values if len(x) > 2 and x not in seen), key=len, reverse=True)


def own_word(x):
    """Whether X is a word in letters that stands in this file's own text."""
    if not x.isalpha():
        return False
    try:
        with open(__file__, encoding="utf-8") as f:
            return re.search(rf"\b{x}\b", f.read()) is not None
    except OSError:
        return False


def told(text, values):
    """TEXT as the session and the log are shown it: its secrets masked, and each of VALUES
    (masked_values of the call). A refusal may quote a part again in quotes of its own, or name a
    folder a variable holds, with no name beside it that tells what it is. A plain word of the
    guard's own (git commit -m "token: the checkout") stays: the advice would lose it too."""
    for x in values:
        if x in text and not own_word(x):
            ends = "" if len(x) >= 8 else r"(?:(?<!\w)|(?!\w))"  # (fleet/a$TOKEN; a shorter value may be part of a word)
            text = re.sub(f"{ends}{re.escape(x)}{ends}", "<redacted>", text)
    return "`".join(redact(x) for x in text.split("`"))  # (a value ends where the refusal's own quote does)


def shown(text, n):
    """The first N characters of TEXT with its secrets redacted. Only a few times
    N are read, since the patterns' time grows with the square of the length and a
    hook that times out loses its reason; a word the cut falls in is left out, as a
    secret cut in two has no shape to know it by."""
    if len(text) > 4 * n:
        text = " ".join(text[: 4 * n].rsplit(None, 1)[:1])
    return redact(text)[:n]


def guard_version():
    """The version the guard's lines carry: which copy of its files refused. The installed copy
    stands beside no checkout and is main's files byte for byte, so it is named by what they
    hold; `cat fleet-guard.sh fleet_guard.py shellpath.py | sha256sum` gives the same digits.
    fleet-guard.sh works it out the same way, for a refusal made before this file could run."""
    import hashlib  # only a refusal needs it

    here, seen = os.path.dirname(os.path.abspath(__file__)), hashlib.sha256()
    try:
        for name in ("fleet-guard.sh", "fleet_guard.py", "shellpath.py"):
            with open(os.path.join(here, name), "rb") as f:
                seen.update(f.read())
    except OSError:
        return "0"
    return "0+" + seen.hexdigest()[:12]


# fleet doctor's own test of the guard (fleet/engine_guards.py): the session it says and the call it makes, which must be refused.
SELF_TEST = ("fleet-doctor", "claude 'fleet doctor stand-in'; pkill -f fleet-doctor-stand-in")
TYPED = "[text sent to a running shell]"  # what a line holds in its place; fleet-guard.sh writes the same


def called(data):
    """What a call is about: its command, or the file it writes."""
    ti = data.get("tool_input")
    ti = ti if isinstance(ti, dict) else {}
    return str(ti.get("command") if isinstance(ti.get("command"), str) else ti.get("file_path") or ti.get("notebook_path") or "")


def log_refusal(home, data, kind, reason, detail, rid):
    """One fleet.guard.refused line in the fleet log, with lib.sh flog's fields
    (ts, level, target, event, message, service, version, run_id), the rule, the check that refused, the
    command with secrets redacted, the cwd assumed and the path resolved (#775,
    #776). RID is the id the refusal shows; the session's transcript holds the
    whole call under the tool_use_id, where `fleet guard misfire` reads it (#941).
    fleet doctor's test call, and no other, is an event of its own at INFO: no agent was refused (#1277).
    Text sent to a running shell (phylax's adapter marks the call `typed`) may be a password
    for a prompt, which looks like any other word: no field that can quote it is logged."""
    data = data if isinstance(data, dict) else {}
    cmd = called(data)

    def field(k):
        return data[k][:80] if isinstance(data.get(k), str) else ""

    tested = (field("session_id"), cmd) == SELF_TEST

    line = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()) + f".{int(time.time() * 1000) % 1000:03d}Z",
        "level": "INFO" if tested else "WARN",
        "target": "fleet::guard",
        "event": "fleet.guard.tested" if tested else "fleet.guard.refused",
        "message": f"guard refused {'the test call of fleet doctor' if tested else 'a call'} ({kind})",
        "service": "fleet",
        "version": guard_version(),
        "run_id": rid,
        "rule": kind,
        "check": detail["check"],
        "tool": field("tool_name")[:40],
        "command": shown(cmd, 1000),
        "cwd": shown(" ".join(detail["cwd"]), 600),
        "path": shown(detail["path"], 400),
        "matched": detail["matched"],
        "at": detail["at"],
        "reason": shown(reason, 600),
        "session_id": field("session_id"),
        "agent_id": field("agent_id"),
        "tool_use_id": field("tool_use_id"),
    }
    if data.get("typed"):
        line.update(command=TYPED, cwd="", path="", reason=TYPED)  # (deny names no piece of it)
    text = json.dumps(line)
    while len(text) > 3900:  # escapes grow a field: halve the longest until one line is under 4 KB
        k = max(("command", "reason", "cwd", "path", "matched", "session_id"), key=lambda f: len(json.dumps(line[f])))
        if not line[k]:
            break
        line[k] = line[k][: len(line[k]) // 2]
        text = json.dumps(line)
    folder = os.path.join(home, ".local", "state", "fleet-orchestrator", "log")
    os.makedirs(folder, exist_ok=True)
    fd = os.open(os.path.join(folder, "fleet.log"), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:  # one write under PIPE_BUF: whole beside lib.sh's appends
        os.write(fd, (text + "\n").encode())  # one whole JSON line
    finally:
        os.close(fd)


def main(argv):
    home = None
    if argv[1:2] == ["--home"] and len(argv) > 2:
        home = argv[2]
    payload = sys.stdin.read()
    verdict = decide_detail(payload, home)
    if verdict:
        kind, reason, detail = verdict
        try:
            data = json.loads(payload)
        except ValueError:
            data = {}
        values = masked_values(called(data if isinstance(data, dict) else {}))
        reason = told(reason, values)
        detail.update(cwd=[told(x, values) for x in detail["cwd"]], path=told(detail["path"], values))
        rid = os.urandom(6).hex()
        try:
            log_refusal(home or pwd.getpwuid(os.getuid()).pw_dir, data, kind, reason, detail, rid)
        except Exception:  # whatever it is, the refusal stands
            pass
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": f"fleet-guard ({kind}): {reason}{END}{MISFIRE.format(rid)}",
                    }
                }
            )
        )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
