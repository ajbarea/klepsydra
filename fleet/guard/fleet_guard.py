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
  protected  a write to the main checkout's fleet/ or hooks/, to an installed
             copy (the state folder's links, ~/.local/bin/fleet,
             ~/.claude/klepsydra-*), a destructive command on a folder holding
             them, or a git command that changes the main checkout's files
             (`git pull` passes)
  needs-you  a line added to needs-you.md that offers AJ a choice the fleet can
             settle (choice_ask)
  malformed  a payload it cannot read

It does not model bash: it splits the command at every place bash could start
a command and over-approximates. A quoted string, a heredoc body or a comment
counts as text only where bash certainly reads it as text (an argument of a
program that runs nothing, NO_EXEC); everywhere else its content is read as a
command too. A command it cannot split is read as code throughout.
tests/guard_differential.py checks this against bash running generated commands.
A command built to hide a word at run time (a variable filled elsewhere, an
encoding, a script file written first) is beyond any text check.
Run: python3 -I -S fleet_guard.py [--home DIR] < payload
"""

import fnmatch
import glob
import json
import os
import pwd
import re
import sys

FLEET_SOCKET = "klepsydra"
END = " Do not rephrase the command to get past this check."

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
# Commands that type into a pane, run commands, or restart a pane's program.
TMUX_REFUSED = {
    "send-keys", "paste-buffer", "run-shell", "if-shell", "source-file", "command-prompt",
    "confirm-before", "display-popup", "display-menu", "respawn-pane", "respawn-window",
    "set-hook", "bind-key", "pipe-pane",
}  # fmt: skip
# Their full names and aliases, which mean tmux wherever they stand.
TMUX_SEND_WORDS = {n for n in TMUX_REFUSED} | {
    e[1] for e in TMUX_TABLE if len(e) > 1 and e[0] in TMUX_REFUSED and len(e[1]) > 3
}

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
# Of those, the ones that write no file either.
NO_WRITE = {
    "grep", "egrep", "fgrep", "rg", "ag", "pgrep", "ps", "pidof", "cat", "tac", "head", "tail",
    "less", "more", "wc", "jq", "yq", "ls", "tree", "stat", "file", "du", "df", "echo", "printf",
    "diff", "cmp", "comm", "sort", "uniq", "cut", "tr", "column", "nl", "fold", "fmt",
    "basename", "dirname", "realpath", "readlink", "test", "[", "[[", "true", "false", "which",
    "whereis", "type", "date", "sleep", "cd", "pushd", "popd", "pwd", "md5sum", "sha256sum",
    "sha1sum", "base64", "xxd", "od", "hexdump", "strings", "id", "whoami",
}  # fmt: skip
# Programs that run shell commands they read (stdin, a file, their arguments):
# with one in a command, no argument anywhere in it is plain text.
RUNNERS = {
    "bash", "sh", "dash", "zsh", "ksh", "fish", "busybox", "eval", "source", ".", "xargs",
    "parallel", "ssh", "at", "batch", "crontab", "wsl", "wsl.exe", "su",
}  # fmt: skip
# Interpreters of another language: their code is searched as text, not read
# as shell (python3 - <<EOF holds Python).
CODE = re.compile(r"^(python[0-9.]*|node|nodejs|deno|bun|perl|ruby|php|lua[0-9.]*|tclsh|Rscript|awk|gawk|mawk)$")
# Words that run the next word as the program (timeout 5 python3 ...).
# Wrapper options that take the next word as their value (env -u NAME).
WRAPPER_VALUED = {"-u", "--unset", "-C", "--chdir", "-s", "--signal", "-k", "--kill-after", "-n", "--adjustment", "--with", "-p", "--python", "-f", "--format", "-o", "--output"}
WRAPPERS = {"timeout", "env", "nice", "ionice", "nohup", "setsid", "stdbuf", "command", "exec", "time", "chrt", "taskset", "uv", "uvx", "run"}
KEYWORDS = {
    "if", "then", "else", "elif", "fi", "do", "done", "while", "until", "for", "in", "case",
    "esac", "function", "select", "time", "!", "{", "}", "[[", "]]", "coproc",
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
    "ls-tree", "show-ref", "show-branch", "whatchanged", "count-objects", "init", "clone", "archive",
}  # fmt: skip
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
SED_READ = re.compile(r"^(?:[0-9$]+(?:,[0-9$]+)?p|/[^/]*/p|s(.)(?:(?!\1).)*\1(?:(?!\1).)*\1[gpI0-9]*)$")
# What a substitution leaves in a word: an expansion whose value is unknown,
# which never reads as a substitution again.
SUBST = "$\x01"
ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\[[^]]*\])?\+?=")


class Seg:
    """One simple command: its words (quotes removed), the inner text of its
    quoted parts, its heredoc bodies, its redirect targets, and where a
    command substitution that made it sits (parent segment, word index)."""

    def __init__(self, parent=None):
        self.words, self.strings, self.bodies, self.redirs = [], [], [], []
        self.subst_words = set()  # indexes of words holding a substitution
        self.glob_words = set()  # indexes of words with an unquoted * ? [ or {
        self.parent = parent
        self.paren = 0  # inside ( ): its cd moves no later command
        self.piped = False  # in a pipeline or backgrounded: a subshell too


class Lexer:
    """Splits a command into Segs wherever bash could start a command. ok is
    False when the text ends inside a quote, substitution or heredoc."""

    def __init__(self, s):
        self.s, self.segs, self.ok = s, [], True

    def run(self):
        i = self.parse(0, None, None)
        while i < len(self.s):  # a stray ")" at the top: go on after it
            i = self.parse(i + 1, None, None)
        return self.segs

    def parse(self, i, close, parent):
        s, n = self.s, len(self.s)
        st = {"seg": Seg(parent), "word": [], "has": False, "redir": None}
        self.segs.append(st["seg"])
        pending = []  # heredocs: [delim, strip_tabs, quoted, seg]
        depth = 0

        def endword():
            if st["has"]:
                w = "".join(st["word"])
                if st["redir"] is not None:
                    op = st["redir"]
                    if op in ("<<", "<<-"):
                        pending.append([w, op == "<<-", st["quoted"], st["seg"]])
                    else:
                        st["seg"].redirs.append((op, w))
                    st["redir"] = None
                else:
                    if close == ")" and w == "case" and not st["quoted"]:
                        # A case pattern's ")" would end this substitution early:
                        # read the whole command as code instead.
                        self.ok = False
                    if st.get("subst"):
                        st["seg"].subst_words.add(len(st["seg"].words))
                    if st.get("glob"):
                        st["seg"].glob_words.add(len(st["seg"].words))
                    st["seg"].words.append(w)
            st["word"], st["has"], st["quoted"], st["subst"], st["glob"] = [], False, False, False, False

        def endseg():
            endword()
            st["seg"] = Seg(parent)
            self.segs.append(st["seg"])

        def here():  # (segment, index) of the word being built
            return (st["seg"], -1 if st["redir"] is not None else len(st["seg"].words))

        st["quoted"] = st["subst"] = False
        while i < n:
            c = s[i]
            if c in " \t":
                endword()
                i += 1
            elif c == "\n":
                endseg()
                i = self.heredocs(i + 1, pending)
                pending = []
            elif c == "#" and not st["has"]:
                while i < n and s[i] != "\n":
                    i += 1
            elif c == "\\":
                if i + 1 < n and s[i + 1] == "\n":
                    i += 2
                else:
                    st["word"].append(s[i + 1] if i + 1 < n else "")
                    st["has"] = st["quoted"] = True
                    i += 2
            elif c == "'":
                j = s.find("'", i + 1)
                if j < 0:
                    self.ok = False
                    j = n
                st["word"].append(s[i + 1 : j])
                st["seg"].strings.append(s[i + 1 : j])
                st["has"] = st["quoted"] = True
                i = j + 1
            elif c == '"':
                i = self.dquote(i + 1, st, here)
            elif c == "`":
                i = self.backtick(i + 1, here())
                st["word"].append(SUBST)
                st["has"] = st["subst"] = True
            elif c == "$" and i + 1 < n and s[i + 1] == "(":
                i = self.parse(i + 2, ")", here())
                st["word"].append(SUBST)
                st["has"] = st["subst"] = True
            elif c == "$" and i + 1 < n and s[i + 1] == "{":
                i = self.brace(i + 2, st, here)
            elif c == "$" and i + 1 < n and s[i + 1] == "'":
                i = self.ansi(i + 2, st)
            elif c == "$" and i + 1 < n and s[i + 1] == '"':
                i = self.dquote(i + 2, st, here)
            elif c in "<>" and i + 1 < n and s[i + 1] == "(":
                endword()
                i = self.parse(i + 2, ")", (st["seg"], -1))
            elif c in "<>" or (c == "&" and i + 1 < n and s[i + 1] == ">"):
                w = "".join(st["word"])
                if st["has"] and not (w.isdigit() and not st["quoted"]) and not re.fullmatch(r"\{[A-Za-z_]\w*\}", w):
                    endword()
                st["word"], st["has"] = [], False
                m = re.match(r"<<<|<<-|<<|<>|<&|>>|>&|>\||&>>|&>|<|>", s[i:])
                op = m.group(0)
                i += len(op)
                if op == "<<<":
                    continue  # the next word is a here-string: an ordinary word
                st["redir"] = op
            elif c in ";|&":
                op = s[i : i + 2] if s[i : i + 2] in ("&&", "||", ";;", "|&") else c
                prev = st["seg"]
                endseg()
                st["seg"].paren = depth
                if op in ("|", "|&", "&"):
                    prev.piped = True
                    st["seg"].piped = op != "&"
                i += len(op)
            elif c == "(":
                endseg()
                depth += 1
                st["seg"].paren = depth
                i += 1
            elif c == ")":
                endseg()
                st["seg"].paren = max(depth - 1, 0)
                i += 1
                if close == ")" and depth == 0:
                    self.heredocs_unclosed(pending)
                    return i
                depth = max(depth - 1, 0)
            else:
                st["word"].append(c)
                st["has"] = True
                st["glob"] = st.get("glob") or c in "*?[{"
                i += 1
        endword()
        if close is not None or st["redir"] is not None:
            self.ok = False
        self.heredocs_unclosed(pending)
        return i

    def heredocs_unclosed(self, pending):
        if pending:  # a heredoc whose body never started: bash reads it from what follows
            self.ok = False

    def heredocs(self, i, pending):
        s, n = self.s, len(self.s)
        for delim, strip, quoted, seg in pending:
            body = []
            while True:
                if i >= n:
                    break  # bash takes the rest as the body, with a warning
                j = s.find("\n", i)
                j = n if j < 0 else j
                line = s[i:j]
                i = j + 1
                if (line.lstrip("\t") if strip else line) == delim:
                    break
                body.append(line)
            text = "\n".join(body)
            seg.bodies.append(text)
            if not quoted:
                self.expansions(text, (seg, -1))
        return min(i, n)

    def expansions(self, text, where):
        """The command substitutions in TEXT, which bash expands (an unquoted
        heredoc's body, a ${...} word): each becomes segments."""
        sub = Lexer(text)
        k, m = 0, len(text)
        while k < m:
            c = text[k]
            if c == "\\":
                k += 2
            elif c == "$" and k + 1 < m and text[k + 1] == "(":
                k = sub.parse(k + 2, ")", where)
            elif c == "`":
                k = sub.backtick(k + 1, where)
            else:
                k += 1
        self.segs.extend(sub.segs)
        self.ok = self.ok and sub.ok

    def dquote(self, i, st, here):
        s, n = self.s, len(self.s)
        k0 = len(st["word"])
        while i < n and s[i] != '"':
            c = s[i]
            if c == "\\" and i + 1 < n:
                if s[i + 1] != "\n":
                    st["word"].append(s[i + 1] if s[i + 1] in '$`"\\' else s[i : i + 2])
                i += 2
            elif c == "$" and i + 1 < n and s[i + 1] == "(":
                i = self.parse(i + 2, ")", here())
                st["word"].append(SUBST)
                st["subst"] = True
            elif c == "$" and i + 1 < n and s[i + 1] == "{":
                i = self.brace(i + 2, st, here)
            elif c == "`":
                i = self.backtick(i + 1, here())
                st["word"].append(SUBST)
                st["subst"] = True
            else:
                st["word"].append(c)
                i += 1
        if i >= n:
            self.ok = False
        # The string's value, as a command reading it would get it.
        st["seg"].strings.append("".join(st["word"][k0:]))
        st["has"] = st["quoted"] = True
        return i + 1

    def brace(self, i, st, here):
        """${...}: kept in the word as written; substitutions inside it run."""
        s, n = self.s, len(self.s)
        depth, j = 1, i
        while j < n and depth:
            if s[j] == "\\":
                j += 2
                continue
            if s[j] == "{":
                depth += 1
            elif s[j] == "}":
                depth -= 1
            j += 1
        if depth:
            self.ok = False
        inner = s[i : j - 1] if not depth else s[i:]
        st["word"].append("${" + inner + "}")
        st["has"] = True
        self.expansions(inner, here())
        # A default value can be text that becomes a word: read it as a command too.
        m = re.match(r"^[A-Za-z_0-9#!@*?$-]+(?::?[-=+?])(.*)$", inner, re.S)
        if m:
            sub = Lexer(m.group(1))
            sub.run()
            for seg in sub.segs:
                seg.parent = seg.parent or here()
            self.segs.extend(sub.segs)
        return j

    def ansi(self, i, st):
        s, n = self.s, len(self.s)
        j = i
        while j < n and s[j] != "'":
            j += 2 if s[j] == "\\" else 1
        if j >= n:
            self.ok = False
        raw = s[i:j]
        try:
            text = re.sub(
                r"\\(x[0-9A-Fa-f]{1,2}|u[0-9A-Fa-f]{1,4}|U[0-9A-Fa-f]{1,8}|[0-7]{1,3}|c.|.)",
                _ansi_escape,
                raw,
                flags=re.S,
            )
        except (ValueError, OverflowError):
            text, self.ok = raw, False
        st["word"].append(text)
        st["seg"].strings.append(text)
        st["has"] = st["quoted"] = True
        return j + 1

    def backtick(self, i, where):
        s, n = self.s, len(self.s)
        j, inner = i, []
        while j < n and s[j] != "`":
            if s[j] == "\\" and j + 1 < n and s[j + 1] in "`$\\":
                inner.append(s[j + 1])
                j += 2
            else:
                inner.append(s[j])
                j += 1
        if j >= n:
            self.ok = False
        sub = Lexer("".join(inner))
        sub.parse(0, None, where)
        self.segs.extend(sub.segs)
        self.ok = self.ok and sub.ok
        return j + 1


def _ansi_escape(m):
    e = m.group(1)
    simple = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b",
              "f": "\f", "v": "\v", "\\": "\\", "'": "'", '"': '"', "?": "?"}  # fmt: skip
    if e[0] in "xuU" and len(e) > 1:
        return chr(int(e[1:], 16))
    if e[0] in "01234567":
        return chr(int(e, 8) & 0xFF)
    if e[0] == "c" and len(e) == 2:
        return chr(ord(e[1]) & 0x1F)
    return simple.get(e, "\\" + e)


def base(w):
    return os.path.basename(w.rstrip("/")) if "/" in w else w


def claude_word(w):
    if base(w) in ("claude", "claude.exe"):
        return True
    if "@anthropic-ai/claude-code" in w or re.search(r"/claude/versions/[^/]+$", w):
        return True
    # A word with an expansion in it: any piece of it may be the program.
    return "$" in w and not re.search(r"\s", w) and "claude" in re.split(r"[^A-Za-z0-9_.-]+", w)


def is_print(w):
    return w in ("-p", "--print") or w.startswith("--print=")


class Ctx:
    def __init__(self, home, cwd):
        self.home = home
        self.cwd = cwd or home
        self.checkout = os.path.join(home, "ajsoftworks", "klepsydra")
        self.protected = [os.path.join(self.checkout, "fleet"), os.path.join(self.checkout, "hooks")]
        self.state = os.path.join(home, ".local", "state", "fleet-orchestrator")
        self.findings = []

    def deny(self, kind, reason):
        self.findings.append((kind, reason))


def program_index(words):
    """The index of a segment's program: past keywords and assignments."""
    if words[:1] and words[0] in ("for", "select", "case"):
        return len(words)  # a word list or a case word: no program
    i = 0
    while i < len(words) and (words[i] in KEYWORDS or ASSIGN.match(words[i])):
        i += 1
    return i


def kind_of(seg, prog_i):
    """'no-exec' when the program runs none of its arguments, else 'exec'."""
    w = seg.words
    if prog_i >= len(w):
        return "no-exec"
    p = base(w[prog_i])
    rest = w[prog_i + 1 :]
    if p == "git":
        sub = git_sub(rest)
        return "no-exec" if sub in GIT_NO_EXEC and not any(x in ("-c", "--config-env") or x.startswith("--config-env") for x in rest) else "exec"
    if p == "gh":
        return "exec" if set(rest) & {"alias", "extension", "ext", "codespace", "cs"} else "no-exec"
    if p == "command":
        return "no-exec" if rest[:1] in (["-v"], ["-V"]) else "exec"
    if p == "fleet":
        return "exec" if rest[:1] == ["heavy"] else "no-exec"
    if p == "find":
        return "exec" if set(rest) & FIND_ACTIONS else "no-exec"
    return "no-exec" if p in NO_EXEC else "exec"


def git_sub(rest):
    i = 0
    while i < len(rest):
        x = rest[i]
        if x in ("-C", "-c", "--git-dir", "--work-tree", "--namespace"):
            i += 2
        elif x.startswith("-"):
            i += 1
        else:
            return x
    return ""


def git_dirs(rest):
    return [rest[i + 1] for i, x in enumerate(rest[:-1]) if x == "-C"] + [
        x.split("=", 1)[1] for x in rest if x.startswith(("--work-tree=", "--git-dir="))
    ]


def effective_index(words, pi):
    """The index of the program a wrapper runs (timeout 5 python3 x -> 2), or
    the segment's own."""
    i = pi
    while i < len(words) and (base(words[i]) in WRAPPERS or words[i].startswith("-") or words[i].isdigit() or ASSIGN.match(words[i])):
        i += 2 if words[i] in WRAPPER_VALUED else 1
    return i if i < len(words) else pi


def effective_program(words, pi):
    i = effective_index(words, pi)
    return base(words[i]) if i < len(words) else ""


def analyze(cmd, ctx, depth=0, start=None, env=None):
    """Every finding for Bash command CMD, into ctx.findings. START: the folders
    it may stand in (the call's cwd at the top); ENV: the variables an outer
    command set."""
    start = list(start or [ctx.cwd])
    env = dict(env or {})
    if depth > 6:
        scan_flat(cmd, ctx)
        return
    lx = Lexer(cmd)
    segs = [s for s in lx.run() if s.words or s.redirs or s.bodies]
    if not lx.ok:
        # Ends inside a quote, substitution or heredoc: every word is code.
        segs = []
        for piece in re.split(r"[;&|()\n`]+|\$\(", re.sub(r"['\"\\]", "", cmd)):
            sg = Seg()
            sg.words = piece.split()
            segs.append(sg)
        runner = True
    else:
        runner = any(
            base(s.words[program_index(s.words)]) in RUNNERS for s in segs if program_index(s.words) < len(s.words)
        )
    texty = {}

    def text_ok(seg):
        """Whether SEG's quoted parts and heredoc bodies are only text."""
        if id(seg) in texty:
            return texty[id(seg)]
        pi = program_index(seg.words)
        ok = not runner and kind_of(seg, pi) == "no-exec"  # a confused lexer set runner
        if ok and seg.parent is not None:
            psg, idx = seg.parent
            if idx == -1:  # in a redirect target or a heredoc body: text if its owner's are
                ok = text_ok(psg)
            else:
                # An argument's output is text; an assignment's value is not
                # (X=$(echo claude); $X), nor is a program's name.
                word = psg.words[idx] if idx < len(psg.words) else ""
                listed = psg.words[:1] in (["for"], ["select"], ["case"])  # a word list
                ok = text_ok(psg) and (idx > program_index(psg.words) or listed) and not ASSIGN.match(word)
        texty[id(seg)] = ok
        return ok

    # The folders each command may stand in, following cd in order: a cd to a
    # folder that exists moves what follows, unless it runs in a subshell or
    # pipeline; any other cd adds its target to the folders already possible.
    cur, where, made = start, {}, set()
    for s in segs:
        if s.parent is not None and id(s.parent[0]) in where:
            where[id(s)] = where[id(s.parent[0])]
            continue
        where[id(s)] = cur
        w, pi = s.words, program_index(s.words)
        if pi >= len(w):
            if not s.piped and not s.paren:
                for x in w:
                    m = re.match(r"([A-Za-z_][A-Za-z0-9_]*)=(.*)", x, re.S)  # a plain NAME=value
                    if m and SUBST not in x:
                        env[m.group(1)] = expand_home(m.group(2), ctx, env)
            continue
        p = base(w[pi])
        if p in ("cd", "pushd", "popd"):
            arg = next((x for x in w[pi + 1 :] if not x.startswith("-") or x == "-"), None)
            if arg is None:
                targets = [ctx.home] if p == "cd" else [ctx.cwd]
            elif arg == "-":
                targets = [ctx.cwd]
            else:
                t = expand_home(arg, ctx, env)
                targets = [os.path.normpath(os.path.join(b, t)) for b in cur]
            if not s.paren and not s.piped and "$" not in "".join(targets) and all(os.path.isdir(t) or t in made for t in targets):
                cur = targets
            else:
                cur = cur + targets
            cur = list(dict.fromkeys(cur))[:16]
        elif p == "mkdir" or (p == "git" and git_sub(w[pi + 1 :]) in ("worktree", "clone")):
            # Folders this command makes: a later cd into one moves what follows.
            ops = [x for x in w[pi + 1 :] if not x.startswith("-") and x not in ("worktree", "add", "clone")]
            if p == "git" and ops:
                ops = ops[-1:] if git_sub(w[pi + 1 :]) == "clone" else ops[:1]
            made |= {os.path.normpath(os.path.join(b, expand_home(x, ctx, env))) for x in ops for b in cur}
        if p in ("git", "make"):
            rest = w[pi + 1 :]
            dirs = git_dirs(rest) if p == "git" else [rest[i + 1] for i, x in enumerate(rest[:-1]) if x in ("-C", "--directory")]
            extra = [os.path.normpath(os.path.join(b, expand_home(d, ctx, env))) for d in dirs for b in cur]
            where[id(s)] = list(dict.fromkeys(cur + extra))[:16]
    names = protected_names(segs, ctx, where, env)

    for s in segs:
        pi = program_index(s.words)
        words = s.words
        free = text_ok(s)
        here = where.get(id(s), start)
        # A value assigned can run later (GIT_EDITOR=claude; X='tmux send ..'; $X),
        # and so can an option's value given to a program that runs things.
        for w in words:
            if ASSIGN.match(w) or (not free and "=" in w):
                val = w.split("=", 1)[1]
                if val.strip():
                    analyze(val, ctx, depth + 1, here, env)
        if not free:
            check_tray(words, ctx)
            check_claude(words, ctx)
            check_tmux(s, pi, ctx)
            texts = [w for w in words[pi + 1 :] + [t for _, t in s.redirs] if re.search(r"[\s;&|()<>$`'\"\\]", w)]
            texts = [t for t in dict.fromkeys(texts + s.bodies) if t.strip() and t.strip() != cmd.strip()]
            if CODE.match(effective_program(words, pi)):
                for text in texts:
                    check_code(text, ctx, here)
            else:
                # Each word's value may itself be a command (bash -c 'cl'\''aude'),
                # and so may a heredoc's body (bash <<EOF).
                for text in texts:
                    analyze(text, ctx, depth + 1, here, env)
        check_protected(s, pi, ctx, names, here, env)


def scan_flat(text, ctx):
    """What can be read from TEXT without splitting it into commands: a claude
    or tmux word followed by what would make it a refusal."""
    words = [w for w in re.split(r"[\s;&|()<>`'\"\\]+", text) if w]
    check_claude(words, ctx)
    if any(base(w) == "tmux" for w in words) and any(w in TMUX_SEND_WORDS for w in words) and "-L" not in words:
        ctx.deny("send", "this holds `tmux` and a command that types into a pane, nested too deeply to read which server it reaches. Send to an agent with: fleet send PANE TEXT.")


CLAUDE_LITERAL = re.compile(r"""["'][ \t]*(?:[^"'\s]*/)?claude(?:\.exe)?(?:[ \t][^"'\n]*)?["']""")


# A file write in another language's code.
WRITES = re.compile(
    r"""open\([^\n]*?,\s*["'][rwax+bt]*[wax+]|write_(text|bytes)|\.write\(|os\.(remove|unlink|rename|replace|chmod)|shutil\.|"""
    r"""unlink\(|rmtree|writeFile|appendFile|fs\.(rm|unlink|rename|write)|print\s*>|>>?\s*["']"""
)
# A process start in another language's code.
SPAWN = re.compile(r"\b(subprocess|Popen|os\.(system|exec\w*|spawn\w*|popen)|child_process|exec(Sync|File)|spawn(Sync)?|system\s*\(|qx|IO\.popen|pty\.spawn)")


def check_code(text, ctx, bases):
    """Another language's code (python3 -c, node -e, a heredoc for them): with a
    process start in it, a string that starts claude with no -p near it, a tmux send, or the text of
    a protected path (in the main checkout, a relative fleet/ or hooks/ too)."""
    spawns = SPAWN.search(text)
    for m in CLAUDE_LITERAL.finditer(text if spawns else ""):
        near = text[m.start() : m.end() + 80]
        if not re.search(r"(^|[\s\"',\[])(-p|--print)\b", near) and not re.search(
            r"claude(?:\.exe)?[\"']?\s*[,\s]\s*[\"']?(" + "|".join(re.escape(x) for x in CLAUDE_OK_SUB) + r")\b", near
        ):
            check_claude(["claude"], ctx)
            break
    if re.search(r"\btmux\b", text) and any(re.search(r"\b" + re.escape(w) + r"\b", text) for w in TMUX_SEND_WORDS):
        if not re.search(r"""["']-L["']|-L\s*[A-Za-z]""", text):
            ctx.deny("send", "this code runs a tmux command that types into a pane on the fleet's tmux server. Send to an agent with: fleet send PANE TEXT; for a smoke test use tmux -L NAME.")
    m = MARKERS.search(text) if WRITES.search(text) else None
    if not m and WRITES.search(text) and any(in_main_checkout(b, ctx) for b in bases):
        m = re.search(r"""(?:^|[\s"'(=])(?:\./)?((?:fleet|hooks)/[^\s"')]*)""", text)
    if m:
        deny_protected(ctx, m.group(0).strip(" \"'(="))


def check_claude(words, ctx):
    for i, w in enumerate(words):
        if not claude_word(w):
            continue
        rest = words[i + 1 :]
        if rest[:1] and rest[0] in CLAUDE_OK_SUB:
            continue
        if any(is_print(x) for x in rest):
            continue
        ctx.deny(
            "launch",
            "this starts an interactive Claude Code session from a tool call (`claude` without -p). "
            "Workers start through the fleet's launcher, which holds the worker cap: "
            "bash ~/.local/state/fleet-orchestrator/launch.sh NAME BRIEF-FILE. A headless job is `claude -p` "
            "or `fleet headless`. If the word is only text (a commit message, a PR body, a heredoc), "
            "write the text to a file and pass the file (git commit -F FILE, gh ... --body-file FILE).",
        )
        return


def check_tray(words, ctx):
    for i, w in enumerate(words):
        if base(w) in ("klepsydra-launch.sh", "klepsydra-launch") and "new" in words[i + 1 :]:
            ctx.deny(
                "tray",
                "`klepsydra-launch.sh new` is the tray's own launcher and starts a session past the worker cap. "
                "Start a worker with: bash ~/.local/state/fleet-orchestrator/launch.sh NAME BRIEF-FILE.",
            )
            return


def tmux_resolve(word):
    for e in TMUX_TABLE:
        if word in e:
            return e[0]
    hits = [e[0] for e in TMUX_TABLE if e[0].startswith(word)]
    return hits[0] if len(hits) == 1 else None


def check_tmux(seg, pi, ctx):
    words = seg.words
    starts = [i for i, w in enumerate(words) if base(w) == "tmux"]
    # fleet/lib.sh's t is tmux on the fleet's server; a program named by an
    # expansion ($(echo tmux), $T) may be tmux.
    if pi < len(words) and (words[pi] == "t" or pi in seg.subst_words or "$" in words[pi]):
        starts.append(pi)
    for j in starts:
        args = words[j + 1 :]
        fleet_server = base(words[j]) != "tmux"
        socket_named = control = False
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
                        if v == FLEET_SOCKET or not re.fullmatch(r"[A-Za-z0-9_.-]+", v):
                            fleet_server = True
                    elif c in "Sf":
                        fleet_server = True  # a socket path or config file: not one the guard can read
                    break
                if c == "C":
                    control = True
                m += 1
            k += 1
        if not socket_named:
            fleet_server = True
        if not fleet_server:
            continue
        if control:
            ctx.deny(
                "send",
                "`tmux -C` reads tmux commands from its input on the fleet's tmux server, where it can type into any "
                "pane. Send to an agent with: fleet send PANE TEXT; for a smoke test use tmux -L NAME.",
            )
            return
        for w in args[k:]:
            for piece in re.split(r"\\?;", w):
                name = tmux_resolve(piece) if piece and not piece.startswith("-") else None
                if name in TMUX_REFUSED:
                    ctx.deny(
                        "send",
                        f"this runs `tmux {name}` on the fleet's tmux server, which types into an agent's pane or runs "
                        "commands there. Send a message to an agent with: fleet send PANE TEXT (it checks the input box "
                        "and submits). To drive a CLI for a smoke test, use a tmux server of your own: tmux -L NAME ....",
                    )
                    return
    if not starts:
        for w in words:
            if w in TMUX_SEND_WORDS:
                ctx.deny(
                    "send",
                    f"`{w}` is a tmux command that types into a pane or runs commands, and the guard cannot see which "
                    "tmux server this reaches. Send to an agent with: fleet send PANE TEXT; for a smoke test call "
                    "tmux -L NAME directly.",
                )
                return


def expand_home(w, ctx, env=None):
    """W with ~, $HOME, $PWD and the variables ENV knows expanded."""
    if w == "~" or w.startswith("~/"):
        w = ctx.home + w[1:]
    else:
        m = re.match(r"^~([a-z_][a-z0-9_-]*)(/.*)?$", w)
        if m:
            try:
                w = pwd.getpwnam(m.group(1)).pw_dir + (m.group(2) or "")
            except KeyError:
                pass
    known = {"HOME": ctx.home, "PWD": ctx.cwd, **(env or {})}

    def sub(m):
        name = m.group(1) or m.group(2)
        return known[name] if name in known else m.group(0)

    return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::[?][^}]*)?\}|\$([A-Za-z_][A-Za-z0-9_]*)", sub, w)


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
    w = expand_home(w, ctx, env)
    out = []
    for x in braces(w) if globs else [w]:
        for b in bases if not x.startswith("/") else [""]:
            p = os.path.normpath(os.path.join(b, x)) if b else os.path.normpath(x)
            out.append(p)
            if globs and re.search(r"[*?[]", x):
                out += [os.path.normpath(g) for g in glob.glob(p)[:256]]
    return out


def realpath(p):
    try:
        return os.path.realpath(p)
    except (OSError, ValueError):
        return p


def protected_path(p, ctx):
    """Whether P (absolute) is, or reaches through a link, a protected file."""
    if not p:
        return False
    real = realpath(p)
    for q in (p, real):
        for d in ctx.protected:
            if q == d or q.startswith(d + "/"):
                return True
    claude_dir = os.path.join(ctx.home, ".claude")
    if os.path.dirname(p) == claude_dir and fnmatch.fnmatch(os.path.basename(p), "klepsydra-*") and ".bak" not in p:
        return True
    return p == os.path.join(claude_dir, "skills", "klepsydra-wrapup") or p.startswith(os.path.join(claude_dir, "skills", "klepsydra-wrapup") + "/")


def holds_protected(p, ctx):
    """Whether P (absolute) is a folder that holds a protected path, from
    ~/ajsoftworks down (a wider folder is beyond what this guard watches)."""
    top = os.path.join(ctx.home, "ajsoftworks")
    for q in {p.rstrip("/") or "/", realpath(p).rstrip("/") or "/"}:
        if q == top or q.startswith(top + "/"):
            for d in ctx.protected + [ctx.checkout]:
                if d == q or d.startswith(q + "/"):
                    return True
    return False


def run_file_index(words, pi):
    """The script word of `bash FILE`, `python3 [-I] FILE` or `source FILE`, or
    None: that file is run, not written (#287: only these shapes, and a word
    with a leading dash is an option, never the file)."""
    pi = effective_index(words, pi)
    if pi >= len(words) or not re.fullmatch(r"bash|python3(\.[0-9]+)?|source|\.", base(words[pi])):
        return None
    f = pi + 1
    if base(words[pi]).startswith("python3") and words[f : f + 1] == ["-I"]:
        f += 1
    if f < len(words) and not words[f].startswith(("-", "+")):
        return f
    return None


MARKERS = re.compile(
    r"(~|\$HOME|\$\{HOME\}|/home/[^/\s'\"]+)/(ajsoftworks/klepsydra/(fleet|hooks)(/|\b)|"
    r"\.local/state/fleet-orchestrator/[^/\s'\"]+\.(sh|py)\b|\.local/bin/fleet\b|\.claude/klepsydra-)"
)


def protected_names(segs, ctx, where, env):
    """(segment id, word index) -> path for each word naming a protected path;
    a redirect target's index follows the words. A script a segment runs
    (run_file_index) is left out. A word that is code, not a path (python3 -c
    'open(...)'), names one when it holds a protected path's text."""
    out = {}
    for s in segs:
        pi = program_index(s.words)
        # The program and the script it runs are run, not written (#287).
        ran = {run_file_index(s.words, pi), effective_index(s.words, pi) if pi < len(s.words) else None}
        for i, w in enumerate(s.words + [t for _, t in s.redirs]):
            if i not in ran:
                hit = protected_word(w, ctx, where.get(id(s), [ctx.cwd]), env, i in s.glob_words or i >= len(s.words))
                if hit:
                    out[(id(s), i)] = hit
    return out


def protected_word(w, ctx, bases, env, globs=True):
    if re.search(r"[\s();|&<>'\"]", w):
        return None  # code, not a path: read as a command (shell) or searched (check_code)
    # An option is no path; its value (--file=PATH) may be.
    xs = [w.split("=", 1)[1]] if "=" in w else ([] if w.startswith("-") else [w])
    for x in xs:
        if "$" in expand_home(x, ctx, env):
            # A path behind a variable this command did not set: it may be one,
            # when it says so ($K/fleet/x, $X/klepsydra/hooks, $S/fleet-orchestrator/x.sh).
            if re.search(r"^\$\{?\w+\}?/(fleet|hooks)(/|$)|(^|/)klepsydra/(fleet|hooks)(/|$)|fleet-orchestrator/[^/]+\.(sh|py)$", x):
                return x
            continue
        hit = next((p for p in candidates(x, ctx, bases, env, globs) if protected_path(p, ctx)), None)
        if hit:
            return hit
    return None


def in_main_checkout(path, ctx):
    r = realpath(path)
    return (r == ctx.checkout or r.startswith(ctx.checkout + "/")) and not r.startswith(
        os.path.join(ctx.checkout, ".claude", "worktrees") + "/"
    )


def check_protected(s, pi, ctx, names, bases, env):
    words = s.words
    nw = len(words)
    for k, (op, _) in enumerate(s.redirs):
        if ">" in op and (id(s), nw + k) in names:
            return deny_protected(ctx, names[(id(s), nw + k)])
    if pi >= nw:
        return None
    p = base(words[pi])
    rest = words[pi + 1 :]
    if p == "git":
        sub = git_sub(rest)
        after = rest[rest.index(sub) + 1 :] if sub in rest else []
        # Only main reaches the main checkout: git pull [origin main], git merge
        # --ff-only origin/main; git stash list and show change nothing.
        pull_ok = sub == "pull" and all(x.startswith("-") or x in ("origin", "main") for x in after)
        pull_ok = pull_ok or (sub == "merge" and "--ff-only" in after and all(x.startswith("-") or x == "origin/main" for x in after))
        pull_ok = pull_ok or (sub == "stash" and after[:1] in (["list"], ["show"]))
        if sub not in GIT_READ and not pull_ok and any(in_main_checkout(b, ctx) for b in bases):
            return ctx.deny(
                "protected",
                f"`git {sub}` changes the files of the main checkout ({tilde(ctx.checkout, ctx)}), whose fleet/ and "
                "hooks/ the fleet runs. The main checkout only follows main: work in a worktree "
                "(git worktree add .claude/worktrees/NAME -b BRANCH origin/main) and land the change by PR; "
                "`git pull` in the main checkout then brings it in.",
            )
    if no_write(p, rest):
        return None
    if p in DESTRUCTIVE:
        for w in rest:
            if not w.startswith("-"):
                hit = next((c for c in candidates(w, ctx, bases, env) if holds_protected(c, ctx)), None)
                if hit:
                    return deny_protected(ctx, hit, holder=True)
    own = {i: x for (sid, i), x in names.items() if sid == id(s) and i < nw}
    if p in ("cp", "install", "rsync", "ln"):
        # These write only their destination: the last operand, or -t DIR.
        ops = [i for i in range(pi + 1, nw) if not words[i].startswith("-")]
        dest = {i + 1 for i in range(pi + 1, nw - 1) if words[i] in ("-t", "--target-directory")}
        dest |= {i for i in range(pi + 1, nw) if words[i].startswith("--target-directory=")}
        dest = dest or set(ops[-1:])
        own = {i: x for i, x in own.items() if i in dest}
    if own:
        return deny_protected(ctx, next(iter(own.values())))
    # A program that may write what it reads or computes, in a command that names
    # a protected path elsewhere (find fleet | xargs rm; ls fleet | while read f;
    # do sed -i x "$f"; done).
    # (A shell given its code with -c, and eval, are read as commands above.)
    computed = p in ("xargs", "parallel") or (
        p in RUNNERS and p != "eval" and "-c" not in rest and run_file_index(words, pi) is None
    )
    computed = computed or bool(s.subst_words) or any(
        "$" in expand_home(w, ctx, env) and not re.search(r"[\s;|&<>'\"]", w) for w in rest
    )
    if names and computed:
        return deny_protected(ctx, next(iter(names.values())))
    return None


def no_write(p, rest):
    if p in NO_WRITE:
        return True
    if p == "tmux":
        return not any(tmux_resolve(x) in ("save-buffer", "pipe-pane", "source-file") for x in rest if not x.startswith("-"))
    if p == "git":
        return git_sub(rest) in GIT_READ - {"config", "worktree", "notes", "branch", "tag", "remote"}
    if p == "sed":
        if any(x.startswith(("-i", "--in-place")) or re.fullmatch(r"-[a-zA-Z]*i[a-zA-Z]*", x) for x in rest):
            return False
        scripts = [x for x in rest if not x.startswith("-")][:1]
        return bool(scripts) and bool(SED_READ.match(scripts[0]))
    if p == "find":
        return not set(rest) & FIND_ACTIONS
    if p == "gh":
        return not set(rest) & {"checkout", "clone", "download", "sync", "extension", "ext"}
    return p == "fleet" and rest[:1] != ["heavy"]


def deny_protected(ctx, path, holder=False):
    what = "a folder that holds" if holder else "a write to"
    ctx.deny(
        "protected",
        f"this is {what} the fleet's own scripts ({tilde(path, ctx)}): the main checkout's fleet/ and hooks/, or an "
        "installed copy. Change them in a worktree and land the change by PR; `git pull` in the main checkout and "
        "`fleet install` put it in place. Reading them with cat, grep, head, sed -n or git diff is fine.",
    )


def tilde(p, ctx):
    return "~" + p[len(ctx.home) :] if p == ctx.home or p.startswith(ctx.home + "/") else p


# --- needs-you (#705): a choice the fleet can settle has no place there ---
CHOICE = [
    re.compile(p, re.I)
    for p in (
        r"\b(keep|leave)\b[^.?!\n]{0,60}\bor\b[^.?!\n]{0,40}\b(delete|remove|drop|close|archive|revert)",
        r"\b(delete|remove|drop|close|archive|revert)\b[^.?!\n]{0,60}\bor\b[^.?!\n]{0,40}\b(keep|leave)\b",
        r"\bor\b[^.!\n]{0,80}\?",
        r"\b(which|what)\s+(one|option|approach|way|do you|would you|should)\b",
        r"\b(should|shall)\s+(i|we|the fleet|heph|athena)\b",
        r"\b(do|would)\s+you\s+(want|like|prefer)\b",
        r"\bwant\s+(me|us|the fleet)\s+to\b",
        r"\b(your call|up to you|your choice|let me know)\b",
        r"\b(decide|choose|pick)\s+(whether|between|which|one)\b",
        r"\b(okay|ok|approve|confirm|go ahead)\b[^.!\n]{0,40}\?",
        r"\boption\s+[a-d1-4]\b",
        r"\b(yes|no)\s*/\s*(yes|no)\b",
    )
]
HUMAN_ONLY = re.compile(
    r"\b(sign|signs|signed|signature|e-?sign|notari[sz]e|identity|id card|passport|pay|pays|paid|payment|purchase|buy|"
    r"invoice|billing|credit card|log ?in|sign ?in|captcha|2fa|mfa|password|passkey|submit|submission|quiz|exam|"
    r"dropbox|graded|send|email|e-mail|reply|linkedin|youtube|slack|whatsapp|dm|post|publish|phone call|meeting|"
    r"someone else's|teammate's|their data|their repo)\b|\$\d",
    re.I,
)


def choice_ask(line):
    """Why LINE asks AJ for a choice the fleet can settle, or None. A line that
    names a step only AJ can take (HUMAN_ONLY) is no such ask."""
    text = re.sub(r"<!--.*?-->|\(?https?://\S+", " ", line)
    for rx in CHOICE:
        m = rx.search(text)
        if m and not HUMAN_ONLY.search(text):
            return m.group(0)
    return None


def needs_you_refusal(lines):
    for ln in lines:
        why = choice_ask(ln)
        if why:
            return (
                f'this adds a choice to AJ\'s needs-you list ("{ln.strip()[:120]}": "{why}"). needs-you holds only '
                "steps that need AJ himself: sign, pay, log in, submit graded work, send to a person. A choice the "
                "fleet can settle, settle: search, decide on the evidence, do the reversible step, and record it in "
                "queue.md. If the step does need AJ, say which of those it is in the line."
            )
    return None


def added_lines(old, new):
    have = set(old.splitlines())
    return [ln for ln in new.splitlines() if ln not in have]


def check_file(tool, ti, ctx):
    path = ti.get("file_path") if tool != "NotebookEdit" else ti.get("notebook_path")
    if not isinstance(path, str) or not path:
        return ctx.deny("malformed", f"the {tool} call names no file path.")
    if not path.startswith("/"):
        path = os.path.join(ctx.cwd, path)
    path = os.path.normpath(path)
    if protected_path(path, ctx):
        return deny_protected(ctx, path)
    if os.path.basename(os.path.realpath(path)) != "needs-you.md" and os.path.basename(path) != "needs-you.md":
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
            return ctx.deny("malformed", "the MultiEdit call has no list of edits.")
        pairs = [(e.get("old_string"), e.get("new_string")) if isinstance(e, dict) else (None, None) for e in edits]
    else:
        pairs = [("", ti.get("new_source"))]
    for old, new in pairs:
        if not isinstance(old, str) or not isinstance(new, str):
            return ctx.deny("malformed", f"the {tool} call's text is not a string.")
        why = needs_you_refusal(added_lines(old, new))
        if why:
            return ctx.deny("needs-you", why)
    return None


def check_bash_needs_you(cmd, ctx):
    if "needs-you" not in cmd:
        return
    lx = Lexer(cmd)
    segs = lx.run()
    for s in segs:
        pi = program_index(s.words)
        names = [w for w in s.words + [t for _, t in s.redirs] if "needs-you" in w]
        writes_target = any("needs-you" in t for op, t in s.redirs if ">" in op)
        p = base(s.words[pi]) if pi < len(s.words) else ""
        if writes_target or (names and not no_write(p, s.words[pi + 1 :])) or (names and not lx.ok):
            why = needs_you_refusal(cmd.splitlines())
            if why:
                ctx.deny("needs-you", why)
            return


def decide(payload, ctx_home=None):
    """(kind, reason) of the first refusal for PAYLOAD (a str), or None."""
    try:
        data = json.loads(payload)
    except ValueError as e:
        return ("malformed", f"the hook input is not JSON ({e.__class__.__name__}).")
    if not isinstance(data, dict):
        return ("malformed", "the hook input is not a JSON object.")
    tool, ti, cwd = data.get("tool_name"), data.get("tool_input"), data.get("cwd")
    if not isinstance(tool, str) or not isinstance(ti, dict):
        return ("malformed", "the hook input has no tool_name or tool_input.")
    if cwd is not None and not isinstance(cwd, str):
        return ("malformed", "the hook input's cwd is not a string.")
    home = ctx_home or pwd.getpwuid(os.getuid()).pw_dir
    ctx = Ctx(home, cwd if cwd and cwd.startswith("/") else None)
    if tool == "Bash":
        cmd = ti.get("command")
        if not isinstance(cmd, str):
            return ("malformed", "the Bash call has no command string.")
        analyze(cmd, ctx)
        check_bash_needs_you(cmd, ctx)
    elif tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        check_file(tool, ti, ctx)
    else:
        return None
    return ctx.findings[0] if ctx.findings else None


def main(argv):
    home = None
    if argv[1:2] == ["--home"] and len(argv) > 2:
        home = argv[2]
    payload = sys.stdin.read()
    verdict = decide(payload, home)
    if verdict:
        kind, reason = verdict
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": f"fleet-guard ({kind}): {reason}{END}",
                    }
                }
            )
        )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
