"""shellpath.py: where the paths in a bash command land (#776).

One rule: a path resolves against the folder bash stands in at that point of
the command: after each earlier cd, pushd or popd in the same command list,
inside a ( ) subshell or a $(...) from the folder its shell stood in, and never
past the subshell's close. `[n]>&digit`, `>&-` and `<&digit` copy or close a
descriptor and name no file (POSIX Shell Command Language 2.7.5, 2.7.6).

Self-contained (the standard library only), so every guard can share it: the
fleet guard imports it, and techne#520 moves it into phylax. It reads a command
as text and runs nothing. Where it cannot know a folder (a cd to $(...), to a
variable set outside the command, inside a loop), it says UNKNOWN_DIR, and the
caller decides; where bash may stand in one of several folders (a cd after an
if or a ||), it lists each.

    segs, ok = lex(cmd)
    w = walk(segs, [cwd], home)
    w.where[id(seg)]          # the folders SEG may run in
    locate(cmd, cwd, home)    # each command's folders and the files its redirects write

fleet/guard/test_differential.py runs generated commands in bash and checks
every write path this resolves against the file bash wrote.
"""

import itertools
import os
import pwd
import re

_IDS = itertools.count(1)  # scope and group ids: unique across every Lexer
FD_WORD = re.compile(r"[0-9]+-?|-")  # after >& or <&: a descriptor (2, 2-) or a close (-)
CDS = ("cd", "pushd", "popd")
PART_LEAD = re.compile(r"(?:[\s;|&()]|#[^\n]*\n)*")  # what stands before a Seg's first word: an operator, comments
UNKNOWN_DIR = "/:unknown-folder:"  # a folder named by something the reader cannot resolve
TEMP_DIR = "/tmp/:new-temp-folder:"  # what $(mktemp -d) makes
MAX_DIRS = 64  # folders a command may stand in before the walk gives up (too_many)

KEYWORDS = {
    "if", "then", "else", "elif", "fi", "do", "done", "while", "until", "for", "in", "case",
    "esac", "function", "select", "time", "!", "{", "}", "]]", "coproc",
}  # fmt: skip
# Words that run the next word as the program (timeout 5 python3 ...).
WRAPPERS = {"builtin", "flock", "sudo", "doas", "unbuffer", "xvfb-run", "timeout", "env", "nice", "ionice", "nohup", "setsid", "stdbuf", "command", "exec", "time", "chrt", "taskset", "uv", "uvx", "runuser", "setpriv", "nsenter"}
# Each wrapper's options as its getopt reads them (from its --help): the short
# letters that take a value, the long names that do, and the operands before
# its program (flock LOCK, timeout DURATION, taskset MASK, chrt PRIORITY).
# A command-string option (env -S, flock -c, runuser -c) is read by the
# fleet guard's shell_code, so it stands here as a flag.
WRAPPER_GETOPT = {
    "env": ("uC", ("unset", "chdir"), 0),
    "flock": ("wE", ("timeout", "wait", "conflict-exit-code"), 1),
    "timeout": ("ks", ("kill-after", "signal"), 1),
    "nice": ("n", ("adjustment",), 0),
    "ionice": ("cnpPu", ("class", "classdata", "pid", "pgid", "uid"), 0),
    "stdbuf": ("ioe", ("input", "output", "error"), 0),
    "chrt": ("TPD", ("sched-runtime", "sched-period", "sched-deadline"), 1),
    "taskset": ("", (), 1),
    "setpriv": ("", ("ambient-caps", "inh-caps", "bounding-set", "ruid", "euid", "rgid", "egid", "reuid", "regid", "groups", "securebits", "pdeathsig", "selinux-label", "apparmor-profile"), 0),
    "nsenter": ("tSG:muinpCUTrwW", ("target", "setuid", "setgid"), 0),  # (2.39.3: -W DIR only as -WDIR)
    "runuser": ("uwgGs", ("user", "whitelist-environment", "group", "supp-group", "shell"), 0),
    "sudo": ("pgCDhrRtUuT", ("prompt", "group", "close-from", "chdir", "chroot", "host", "role", "type", "other-user", "user", "command-timeout"), 0),
    "doas": ("uC", (), 0),
    "xvfb-run": ("efnpsw", ("error-file", "auth-file", "server-num", "xauth-protocol", "server-args", "wait"), 0),
    "uv": ("wifPCp", ("allow-insecure-host", "cache-dir", "color", "config-file", "config-setting", "config-settings-package", "default-index", "directory", "env-file", "exclude-newer", "exclude-newer-package", "extra", "extra-index-url", "find-links", "fork-strategy", "group", "index", "index-strategy", "index-url", "keyring-provider", "link-mode", "no-binary-package", "no-build-isolation-package", "no-build-package", "no-editable-package", "no-extra", "no-group", "no-sources-package", "only-group", "package", "prerelease", "prerelease-package", "project", "python", "python-platform", "refresh-package", "reinstall-package", "resolution", "upgrade-group", "upgrade-package", "with", "with-editable", "with-requirements"), 0),  # (uv run --help and uv --help, 2026-12)
    "uvx": ("wcbifPCp", ("allow-insecure-host", "build-constraints", "cache-dir", "color", "config-file", "config-setting", "config-settings-package", "constraints", "default-index", "directory", "env-file", "exclude-newer", "exclude-newer-package", "extra-index-url", "find-links", "fork-strategy", "from", "index", "index-strategy", "index-url", "keyring-provider", "link-mode", "no-binary-package", "no-build-isolation-package", "no-build-package", "no-sources-package", "overrides", "prerelease", "prerelease-package", "project", "python", "python-platform", "refresh-package", "reinstall-package", "resolution", "torch-backend", "upgrade-group", "upgrade-package", "with", "with-editable", "with-requirements"), 0),  # (uvx --help)
    "time": ("fo", ("format", "output"), 0),
    "exec": ("a", (), 0),
    "command": ("", (), 0), "builtin": ("", (), 0), "nohup": ("", (), 0), "setsid": ("", (), 0), "unbuffer": ("", (), 0),
    # (an option before any wrapper: those of the common wrappers, -p a flag as for command and time)
    "": ("uCskno", ("unset", "chdir", "signal", "kill-after", "adjustment", "with", "python", "format", "output"), 0),
}  # fmt: skip
# Wrappers whose option tables are partial (uv parses with clap, and its options grow
# with each release): a sed anywhere behind one is judged.
PARTIAL_WRAPPERS = {"uv", "uvx"}
# Wrappers whose parser takes long options by full name only (clap): uv run --upgrade
# is a flag, not an abbreviation of --upgrade-package.
EXACT_LONG = {"uv", "uvx"}


def long_prefix(w, names):
    """Whether W is a long option getopt_long may read as one of NAMES: --NAME
    or --NAME=VALUE where NAME is a prefix of one (abbreviated, as getopt and
    Getopt::Long take them; an ambiguous one errors, so any match counts)."""
    name = w[2:].split("=", 1)[0] if w.startswith("--") else ""
    return bool(name) and any(x.startswith(name) for x in names)


def option_width(w, short, long, exact=False):
    """How many words the option W takes, read as getopt_long reads it: 2 when
    a valued letter ends a bundle (-nw 5) or a long name or a prefix of one
    (--timeo 5) has no =VALUE; else 1. SHORT: the valued letters; LONG: the
    valued long names; EXACT: the parser takes no abbreviation (clap: uv). The
    letters after a : in SHORT take a value only when it is attached (-nFILE)."""
    if w.startswith("--"):
        return 2 if "=" not in w and (w[2:] in long if exact else long_prefix(w, long)) else 1
    valued, _, attached = short.partition(":")
    for j, c in enumerate(w[1:], 1):
        if c in valued:
            return 1 if w[j + 1 :] else 2
        if c in attached:
            break
    return 1
# Options that run a program in another folder, per program.
CHDIR_OPTS = {
    "env": ("-C", "--chdir"), "make": ("-C", "--directory"), "uv": ("--directory", "--project"),
    "uvx": ("--directory",), "npm": ("--prefix", "-C"), "pnpm": ("-C", "--dir"), "yarn": ("--cwd",),
    "cargo": ("-C",), "just": ("-d", "--working-directory"),
}  # fmt: skip

SUBST = "$\x01"
PROCSUB = "/dev/fd/63"  # what bash passes for a <(...) or >(...)
ARITH_PLAIN = re.compile(r"[A-Za-z0-9_ \t+*/%<>=!~^&|?:,.()#-]*\]")  # a $[...] with no escape, quote or expansion
COMPOUND_OPEN = {"{", "if", "while", "until", "for", "case", "select", "[[", "(("}  # what opens a compound command
NEGATE_AFTER = {"if", "then", "elif", "else", "while", "until", "do", "time", "-p", "--", "{", "!"}  # !(cmd) after these negates a subshell
ASSIGN_TILDE = re.compile(r"[A-Za-z_]\w*\+?=(.*:)?", re.S)  # the text before a ~ bash expands in NAME=.. or NAME+=..
# An (( )) command's text: names, numbers and $NAME, ${NAME} or $(..) between operators,
# never two words side by side or a path's . or / after a name (dash runs (( )) as commands).
ARITH_COMMAND = re.compile(r"(?:(?!\w\s+[\w$]|[\w}\])]\s*/\s*[A-Za-z_])(?:[\w\s+*/%<>=!&|^~?:;,()\[\]-]|\$\w+|\$\{\w+\}|\$[#?]|\$\([^()]*\)))*")
VAR_START = re.compile(r"[A-Za-z0-9_@*#?$!-]")  # what may follow $ in an expansion of a name or a special parameter
# A $NAME that a quote, or a letter outside ASCII, ends inside a word.
NAME_THEN_QUOTE = re.compile(r"""([A-Za-z_][A-Za-z0-9_]*)(?:(?=[^\W\x00-\x7f])|(?:\\\n)*["'$\\](?:\\\n|["'$\\])*[\w(\[])""")
# What starts a word, and no redirect (2>f, {fd}>f), comment, operator or joined line.
WORD_STARTS = re.compile(r"(?!\\\n|[0-9]+[<>]|\{[A-Za-z_]\w*\}[<>])[^\s;|&()<>#]")
PARENS = re.compile(r"""'[^']*'|"(?:[^"\\]|\\.)*"|\\.|[()]""", re.S)  # each, and the quoted text that may hold one
BRACKETS = re.compile(r"""'[^']*'|"(?:[^"\\]|\\.)*"|\\.|[][]""", re.S)  # the same for [ and ]
SPLITS = re.compile(r"[\s<>;|&()#]")  # what would end a word or start a comment outside a subscript
# A $ and what it expands, or a name, over two lines: bash joins them before it reads either.
SPLIT_DOLLAR = re.compile(r"\$(?:\\\n)+[\w({\[@*#?!$'\"-]|\$[A-Za-z_][A-Za-z0-9_]*(?:\\\n)+\w")
ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\[[^]]*\])?\+?=")


class Seg:
    """One simple command: its words (quotes removed), the inner text of its
    quoted parts, its heredoc bodies, its redirect targets, and where a
    command substitution that made it sits (parent segment, word index)."""

    def __init__(self, parent=None, scope=0, groups=()):
        self.words, self.strings, self.bodies, self.redirs = [], [], [], []
        self.dups = []  # [n]>&digit, >&-, <&digit: a descriptor copied or closed, never a file
        self.subst_words = set()  # indexes of words holding a substitution
        self.glob_words = set()  # indexes of words with an unquoted * ? [ or {
        self.var_words = set()  # indexes of words holding a $NAME, ${...} or $(...) bash expands
        self.split_words = set()  # indexes of words with an unquoted expansion (bash splits its value)
        self.dollars = {}  # word index -> how many of its $ bash expands (the others are quoted text)
        self.arith_words = set()  # indexes of words holding a $((...)): its digits stand as 0
        self.ariths = []  # (word index, text) of each $((...))
        self.tilde_words = set()  # indexes of words with an unquoted ~ bash expands (at the start, in NAME=..)
        self.parent = parent
        self.paren = 0  # inside ( ): its cd moves no later command
        self.scope = scope  # the command list it is in: the whole command, a $(...), a <(...)
        self.groups = groups  # the ( ) subshells it is inside, outermost first
        self.after_group = False  # it starts where a ( ) subshell closes (not a case pattern's ))
        self.sep = ""  # the operator before it: "", ";", "\n", "&&", "||", "|", "&", "(", ")"
        self.before_c = None  # the folders before a git -C
        self.careful = None  # the same, by the careful walk
        self.pattern = False  # a case pattern
        self.piped = False  # in a pipeline or backgrounded: a subshell too
        self.herestrings = set()  # the index of each <<< word: the command reads it on stdin
        self.quoted_words = set()  # indexes of words holding a quote or backslash (never a reserved word)
        self.plain_words = set()  # indexes of words holding a $ that is text ('a$b', \$, a lone $)
        self.late_words = set()  # the indexes of those with an expansion behind such a $ ('a$b/'"$f")
        self.redirected = False  # a redirect, heredoc included, seen in it
        self.begun = False  # its program is known to stand in the words so far (compound_at)
        self.source, self.start, self.stop = None, 0, 0  # where it stands: source[start:stop], its operator first

    @property
    def herestring(self):
        """The index of the last <<< word, or -1."""
        return max(self.herestrings, default=-1)


class Lexer:
    """Splits a command into Segs wherever bash could start a command. ok is
    False when the text ends inside a quote, substitution or heredoc.

    There are two readings. The plain one knows no more of [[ ]], (( )) and NAME[..] than where
    one word ends and the next starts. The close one (AS_BASH) ends a [[ ]] or an empty case at its
    close, and takes arithmetic and subscripts whole. Where they part, DIFFERS says so, and the
    guard reads the command both ways and refuses what either shows it (decide_detail)."""

    as_bash = False
    differs = False

    def __init__(self, s, arith=True):
        self.s, self.segs, self.ok = s, [], True
        self.compound = arith  # the shell has (( )) (bash, zsh): in sh and dash it is two subshells
        self.number_until = 0  # the )) the arithmetic being read ends at, or 0: a << before it shifts, and starts no heredoc
        self.extglob = False  # an extglob pattern (@(..), !(..), +(..)) the guard cannot read

    def close_reading(self):
        """Called where the readings part: whether this is the close one."""
        Lexer.differs = True
        return self.as_bash

    def nested(self, text):
        """A Lexer for TEXT, which the same shell reads."""
        sh = not self.compound and re.search(r"\(\(|\[\[", text) and self.close_reading()
        return Lexer(text, arith=not sh)

    def run(self):
        i = self.parse(0, None, None)
        while i < len(self.s):  # a stray ")" at the top: go on after it
            i = self.parse(i + 1, None, None)
        for sg in self.segs:
            sg.redirs += [(">", f) for f in time_files(sg.words)]
        return self.segs

    def parse(self, i, close, parent):
        s, n = self.s, len(self.s)
        scope = next(_IDS)
        st = {"seg": Seg(parent, scope), "word": [], "has": False, "redir": None, "groups": []}
        cases = []  # each case open here, outermost first: at a "pattern" or in a "body"
        st["seg"].source, st["seg"].start = s, i
        self.segs.append(st["seg"])
        pending = []  # heredocs: [delim, strip_tabs, quoted, seg]
        st["depth"] = 0
        st["test"] = None  # the depth of an open [[ that stood where bash reads a command
        st["list"] = 0  # the depth inside an open NAME=( list
        st["ended"] = False  # a ]] or an esac ended a command: the next word starts one (then, do, })

        def endword():
            if st["has"]:
                w = "".join(st["word"])
                if st["redir"] is not None:
                    op = st["redir"]
                    st["seg"].redirected = True
                    if op in ("<<", "<<-"):
                        pending.append([w, op == "<<-", st["quoted"], st["seg"]])
                    elif op in (">&", "<&") and FD_WORD.fullmatch(w):
                        st["seg"].dups.append((op, w))  # POSIX 2.7.5, 2.7.6: no file
                    else:
                        st["seg"].redirs.append((op, w))
                    st["redir"] = None
                else:
                    sg = st["seg"]
                    if (not st["quoted"] and w == "in" and not (sg.redirs or sg.dups or sg.redirected)
                            and not any(k < len(sg.words) - 1 for k in sg.quoted_words)
                            and not (sg.sep in ("|", "|&") and sg.words[:1] == ["time"])
                            and case_word_done(sg.words)):
                        cases.append("pattern")  # case WORD in: patterns until a ) (do case ..: lead)
                    if not st["quoted"] and w == "esac" and cases and (command_position(sg.words) or sg.words[-1:] == ["in"] and case_word_done(sg.words[:-1])):  # (echo esac ends none)
                        cases.pop()
                        st["ended"] = sg.words[-1:] == ["in"]  # (case x in esac then ..)
                    elif not st["quoted"] and w in ("[[", "]]"):
                        if st["test"] is None:
                            st["test"] = st["depth"] if w == "[[" and self.compound_at(sg) else None
                        elif w == "]]" and st["depth"] <= st["test"]:  # (a =~ (]]): a pattern's)
                            st["test"], st["ended"] = None, True
                    if st.get("subst"):
                        st["seg"].subst_words.add(len(st["seg"].words))
                    if st.get("glob"):
                        st["seg"].glob_words.add(len(st["seg"].words))
                    if st.get("var") or st.get("subst"):
                        st["seg"].var_words.add(len(st["seg"].words))
                        st["seg"].dollars[len(st["seg"].words)] = st.get("dollars", 0)
                    if st.get("split"):
                        st["seg"].split_words.add(len(st["seg"].words))
                    if st.get("arith"):
                        st["seg"].arith_words.add(len(st["seg"].words))
                    if st.get("tilde"):
                        st["seg"].tilde_words.add(len(st["seg"].words))
                    if st["quoted"]:
                        st["seg"].quoted_words.add(len(st["seg"].words))
                    if st.get("plain"):
                        st["seg"].plain_words.add(len(st["seg"].words))
                    if st.get("late"):
                        st["seg"].late_words.add(len(st["seg"].words))
                    st["seg"].words.append(w)
            st["word"], st["has"], st["quoted"], st["subst"], st["glob"] = [], False, False, False, False
            st["var"] = st["split"] = st["arith"] = st["tilde"] = st["plain"] = st["late"] = False
            st["dollars"] = 0

        def endseg(op):
            endword()
            st["seg"].stop = i
            st["seg"] = Seg(parent, scope, tuple(st["groups"]))
            st["seg"].paren, st["seg"].sep = st["depth"], op
            st["seg"].source, st["seg"].start = s, i
            st["ended"] = False
            self.segs.append(st["seg"])

        def here():  # (segment, index) of the word being built
            return (st["seg"], -1 if st["redir"] is not None else len(st["seg"].words))

        st["quoted"] = st["subst"] = False
        while i < n:
            c = s[i]
            if self.number_until and i >= self.number_until:  # bash ends the number there, whatever still stands open in it
                if (i > self.number_until or st["redir"]) and self.close_reading():
                    self.ok, st["redir"] = self.ok and i == self.number_until, None
                self.number_until = 0
            if st["ended"] and not st["has"] and st["redir"] is None and WORD_STARTS.match(s, i):
                st["ended"] = False
                if self.close_reading():
                    endseg(";")  # [[ .. ]] then CMD is [[ .. ]]; then CMD
            if c in " \t":
                endword()
                i += 1
            elif c == "\n":
                endword()
                x = st["seg"]
                if x.sep not in ("||", "&&", "|", "|&") or x.words or x.redirs or x.dups or x.bodies or st["redir"]:
                    endseg("\n")  # (after an operator with nothing behind it the line goes on)
                i = self.heredocs(i + 1, pending)
                st["seg"].start = i if pending else st["seg"].start  # (past a heredoc's body)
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
                    st["plain"] = st.get("plain") or st["word"][-1] == "$"
                    i += 2
            elif c == "'":
                j = s.find("'", i + 1)
                if j < 0:
                    self.ok = False
                    j = n
                st["word"].append(s[i + 1 : j])
                st["seg"].strings.append(s[i + 1 : j])
                st["has"] = st["quoted"] = True
                st["plain"] = st.get("plain") or "$" in st["word"][-1]
                i = j + 1
            elif c == '"':
                i = self.dquote(i + 1, st, here)
            elif c == "`":
                i = self.backtick(i + 1, here())
                st["word"].append(SUBST)
                st["has"] = st["subst"] = st["split"] = True
                st["late"] = st.get("plain")
            elif c == "$" and SPLIT_DOLLAR.match(s, i):
                self.ok = False
                st["word"].append(c)
                st["has"] = True
                i += 1
            elif c == "$" and s.startswith("$((", i) and self.arith_end(i + 3) is not None:
                i = self.arith(i, st, here)
                st["has"] = st["split"] = True  # (IFS=0 splits $((10)))
            elif c == "$" and s.startswith("$[", i):
                i = self.arith_bracket(i, st, here)
                st["has"] = st["split"] = True
            elif c == "$" and i + 1 < n and s[i + 1] == "(":
                i = self.substitution(i, here())
                st["word"].append(SUBST)
                st["has"] = st["subst"] = st["split"] = True
                st["late"] = st.get("plain")
            elif c == "$" and i + 1 < n and s[i + 1] == "{":
                st["split"] = True
                i = self.brace(i + 2, st, here)
            elif c == "$" and i + 1 < n and s[i + 1] == "'":
                i = self.ansi(i + 2, st)
            elif c == "$" and i + 1 < n and s[i + 1] == '"':
                i = self.dquote(i + 2, st, here)
            elif c == "$" and i + 1 < n and VAR_START.match(s[i + 1]):
                k = self.name_end(i, st)
                st["word"].append("${" + s[i + 1 : k] + "}" if k else s[i : i + 1 + (s[i + 1] == "$")])  # $NAME, $1, $@: kept as written
                st["has"] = st["var"] = st["split"] = True
                st["dollars"] = st.get("dollars", 0) + 1
                st["late"] = st.get("plain")
                i = k or i + 1 + (s[i + 1] == "$")  # ($$_y: the $$, then _y)
            elif c in "<>" and i + 1 < n and s[i + 1] == "(":
                # bash puts a /dev/fd path where it stands, in the word around it.
                i = self.substitution(i, (st["seg"], -1))
                st["word"].append(PROCSUB)
                st["has"] = st["var"] = True
            elif c in "<>" or (c == "&" and i + 1 < n and s[i + 1] == ">"):
                w = "".join(st["word"])
                fd = w.isdigit() and not st["quoted"] and not st.get("arith")  # 2>f; a $((..)) or $[..] is a word
                if st["has"] and not fd and not re.fullmatch(r"\{[A-Za-z_]\w*\}", w):
                    endword()
                st["word"], st["has"] = [], False
                m = re.match(r"<<<|<<-|<<|<>|<&|>>|>&|>\||&>>|&>|<|>", s[i:])
                op = m.group(0)
                i += len(op)
                if op == "<<<":
                    st["seg"].herestrings.add(len(st["seg"].words))
                    continue  # the next word is a here-string: an ordinary word
                if op in ("<<", "<<-") and self.number_until and self.close_reading():
                    continue  # (a shift)
                st["redir"] = op
            elif c in ";|&":
                op = s[i : i + 2] if s[i : i + 2] in ("&&", "||", ";;", "|&", ";&") else c
                if op == "|" and cases[-1:] == ["pattern"]:
                    endword()  # a | between case patterns is no pipe
                    i += 1
                    continue
                prev = st["seg"]
                endseg(";;" if op == ";&" else op)
                if op in (";;", ";&") and cases:  # (after endseg: the word before it may be an inner esac)
                    cases[-1] = "pattern"  # the next case pattern
                if op in ("|", "|&", "&"):
                    prev.piped = True
                    st["seg"].piped = op != "&"
                i += len(op)
            elif c == "(" and st["has"] and st["word"][-1:] in (["?"], ["*"], ["+"], ["@"], ["!"]) and not (
                (st["word"] == ["!"] and command_position(st["seg"].words))
                or (re.match(r"\(\s*\)", s[i:]) and st["redir"] is None and command_position(st["seg"].words))  # f@() { ..; }: a function (after the function keyword, lead() reads the name either way)
            ):  # fmt: skip
                # x@(a|b): an extglob pattern (without extglob, a syntax
                # error), read as the glob * it may stand for (klep!(x) as
                # klep*); one holding a quote, a substitution or a newline,
                # or never closed, is unreadable. A command's !(..) negates.
                j = self.extglob_end(i)
                if j is None:
                    self.ok, self.extglob = False, True
                    st["word"].append(c)
                    i += 1
                elif st["redir"] in ("<<", "<<-"):
                    st["word"].append(s[i : j + 1])  # a heredoc's delimiter is its text as written
                    i = j + 1
                else:
                    st["word"][-1] = "*"
                    st["glob"] = True
                    i = j + 1
            elif self.compound and s.startswith("((", i) and not st["has"] and command_position(st["seg"].words + ["{"] * (st["seg"].words[-1:] == ["for"])) and self.arith_command(i) is not None:
                # (( c > n )): bash's arithmetic, no redirect and no command; its substitutions run.
                # It stands as a group holding true.
                j = self.arith_command(i)
                st["groups"].append(next(_IDS))
                endseg("(")
                self.expansions(s[i + 2 : j], here())
                st["seg"].ariths.append((0, s[i + 2 : j]))
                st["word"], st["has"] = ["true"], True
                endword()
                st["groups"].pop()
                endseg(")")
                st["seg"].after_group = True
                i = j + 2
            elif c == "(" and cases[-1:] == ["pattern"] and not st["has"] and not re.match(r"\(\s*esac\b", s[i:]):
                i += 1  # the ( a case pattern may start with: no group
            elif c == "(":
                if self.compound and st["test"] is None and not self.number_until:
                    self.numbers(i)
                st["depth"] += 1
                st["groups"].append(next(_IDS))
                if ASSIGN.fullmatch("".join(st["word"])):
                    st["list"] = st["depth"]
                endseg("(")
                i += 1
            elif c == ")" and cases[-1:] == ["pattern"] and not (
                "".join(st["word"]) == "esac" and not st["quoted"] and not st["seg"].words
            ):  # (esac) after ;; or ( closes the case: the ) is the $(..)'s or ( )'s (bash 5.2: $(case q in (esac) x;; esac) runs no x)
                st["seg"].pattern = True  # a case pattern, not a command
                cases[-1] = "body"
                endseg(")")
                i += 1
            elif c == ")":
                if close == ")" and st["depth"] == 0:
                    endseg(")")
                    self.heredocs_unclosed(pending)
                    return i + 1
                endword()  # (the word before it still stands inside)
                st["list"] = 0 if st["list"] == st["depth"] else st["list"]
                st["depth"] -= 1 if st["depth"] else 0
                if st["groups"]:
                    st["groups"].pop()
                endseg(")")
                st["seg"].after_group = True
                i += 1
            elif c == "[" and (j := self.subscript(i, st, cases)) and self.close_reading():
                st["seg"].strings.append(s[i + 1 : j - 1])
                st["word"].append("[0]")
                st["has"], st["var"] = True, True
                i = j
            else:
                # ~ at a word's start, or after the = or a : of NAME=.. (bash
                # expands both, the second outside posix mode)
                st["tilde"] = st.get("tilde") or (c == "~" and (not st["has"] or bool(ASSIGN_TILDE.fullmatch("".join(st["word"])))))
                st["word"].append(c)
                st["has"] = True
                st["glob"] = st.get("glob") or c in "*?[{"
                st["plain"] = st.get("plain") or c == "$"
                i += 1
        endword()
        st["seg"].stop = i
        if self.number_until and self.close_reading():
            self.ok = False  # (what stood open in it took the rest)
        if close is not None or st["redir"] is not None:
            self.ok = False
        self.heredocs_unclosed(pending)
        return i

    def arith(self, i, st, here):
        """$((...)) at I: a number in the word, its substitutions run; the
        index after it."""
        j = self.arith_end(i + 3)
        self.expansions(self.s[i + 3 : j], here())
        here()[0].ariths.append((here()[1], self.s[i + 3 : j]))
        st["word"].append("0")  # a number (its digits come at run time)
        st["var"] = st["arith"] = True
        return j + 2

    def arith_bracket(self, i, st, here):
        """$[...] at I, bash's old arithmetic: a number, as $((...)), where
        it holds plain arithmetic (bash ends it at the first ]). Any other
        $[ (an escape, a quote, an expansion, a nested [) leaves the command
        unreadable: where bash ends it is not modelled."""
        st["var"] = st["arith"] = True
        m = ARITH_PLAIN.match(self.s, i + 2)
        if m:
            here()[0].ariths.append((here()[1], m.group(0)))
            st["word"].append("0")
            return m.end()
        self.ok = False
        st["word"].append("$[")
        return i + 2

    def extglob_end(self, i):
        """The index of the ) closing the extglob pattern list whose ( is at
        I, or None where it holds a quote, a substitution or a newline, or
        never closes."""
        s, depth, j = self.s, 0, i + 1
        while j < len(s):
            c = s[j]
            if c in "`\n" or s.startswith(("$(", "${", "$[", "<(", ">(", "$'", '$"'), j):
                return None
            if c == "\\":  # an escaped character: text in the pattern
                j += 2
                continue
            if c in "'\"":  # a quoted part: text; one with a backslash, or a substitution in "..", is unreadable
                k = s.find(c, j + 1)
                if k < 0 or (c == '"' and re.search(r"\$[({\[]|[`\\]", s[j + 1 : k])):
                    return None
                j = k + 1
                continue
            if c == "(":
                depth += 1
            elif c == ")":
                if depth == 0:
                    return j
                depth -= 1
            j += 1
        return None

    def arith_command(self, i):
        """The index of the )) that ends the arithmetic command whose (( is at
        I, or None where the text may be commands, a ( ( ) ) subshell: anything
        but numbers, names, $ and operators."""
        j = self.arith_end(i + 2, "&|;")
        return j if j is not None and ARITH_COMMAND.fullmatch(self.s, i + 2, j) else None

    def substitution(self, i, where):
        """The $(..), <(..) or >(..) at I: the index after it. What holds it may be arithmetic, its
        own commands are not."""
        outer, self.number_until = self.number_until, 0
        if self.s[i] == "$":
            self.numbers(i + 1)
        i = self.parse(i + 2, ")", where)
        self.number_until = self.number_until or outer
        return i

    def subscript(self, i, st, cases):
        """The index behind the ] of the [ at I where bash reads to it as one word, in NAME[..] that
        may start an assignment and in [..] of a NAME=( list, and the text between runs nothing and
        holds what ends a word elsewhere; else 0."""
        if st["quoted"] or st["redir"] is not None or cases[-1:] == ["pattern"]:
            return 0
        if not (re.fullmatch(r"[A-Za-z_]\w*", "".join(st["word"])) if st["has"] else st["list"] and st["list"] == st["depth"]):
            return 0
        end = depth = 0
        window = i + 1024  # (no subscript is longer: a text full of [ is read once)
        for m in BRACKETS.finditer(self.s, i + 1, window) if self.s.find("]", i, window) > 0 else ():
            depth += (m[0] == "[") - (m[0] == "]")
            if depth < 0:
                end = m.end()
                break
        if not end or not SPLITS.search(self.s, i, end) or re.search(r"[$<>]\(|`|\$'", self.s[i:end]):
            return 0
        return end if not st["has"] or self.compound_at(st["seg"]) else 0

    def compound_at(self, seg):
        """compound_position of SEG's words so far; once a program stands there, none follows."""
        if seg.begun or compound_position(seg.words):
            return not seg.begun
        seg.begun = seg.words[-1:] != ["function"]  # (the name that follows may be [[)
        return False

    def numbers(self, i):
        """Where (( stands at I and bash reads arithmetic, up to the )) that closes it, remember its
        end: what arith_command and arith_end leave to be read as subshells holds no heredoc. None
        where a command in it may hold a ) that closes nothing (a case, a comment)."""
        if not self.s.startswith("((", i) or self.s.find("))", i) < 0:
            return
        depth = 0
        for m in PARENS.finditer(self.s, i + 2, i + 4096):  # (no number is longer: a text full of (( is read once)
            if m[0] == "(":
                depth += 1
            elif m[0] == ")":
                if not depth:
                    inside = self.s[i : m.start()]
                    if self.s.startswith("))", m.start()) and not (re.search(r"[$<>]\(|`", inside) and re.search(r"\bcase\b|#", inside)):
                        self.number_until = m.start()
                    return
                depth -= 1

    def arith_end(self, i, allow=""):
        """Where the $(( )) opened before I closes (the index of its "))"), or
        None when the text is a $( ( ) ) subshell instead."""
        s, depth = self.s, 0
        while i < len(s):
            c = s[i]
            if c == "(":
                depth += 1
            elif c == ")":
                if depth == 0:
                    return i if s.startswith("))", i) else None
                depth -= 1
            elif c in "'\"`;&|\n" and c not in allow:
                return None  # quotes or a command separator: not arithmetic
            i += 1
        return None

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
            if not quoted:
                self.expansions(text, (seg, -1))
                text = unescape_dq(text)  # what a shell reading the body gets
            seg.bodies.append(text)
        return min(i, n)

    def expansions(self, text, where):
        """The command substitutions in TEXT, which bash expands (an unquoted
        heredoc's body, a ${...} word): each becomes segments."""
        sub = self.nested(text)
        k, m = 0, len(text)
        while k < m:
            c = text[k]
            if c == "\\":
                k += 2
            elif c == "$" and SPLIT_DOLLAR.match(text, k) and re.compile(r"\$(?:\\\n)+\(").match(text, k):
                sub.ok = False
                k += 1
            elif c == "$" and k + 1 < m and text[k + 1] == "(":
                k = sub.substitution(k, where)
            elif c == "`":
                k = sub.backtick(k + 1, where)
            else:
                k += 1
        self.segs.extend(sub.segs)
        self.ok = self.ok and sub.ok and not (sub.number_until and self.close_reading())

    def name_end(self, i, st):
        """Where the name of the $NAME at I ends, when a quote, a \\ or a letter bash takes in no name
        ends it with more of the word behind it ("$X"e is ${X}e, not $Xe), else 0. A heredoc's
        delimiter is its text: $Xe."""
        m = st["redir"] not in ("<<", "<<-") and NAME_THEN_QUOTE.match(self.s, i + 1)
        return m.end(1) if m else 0

    def dquote(self, i, st, here):
        s, n = self.s, len(self.s)
        k0 = len(st["word"])
        while i < n and s[i] != '"':
            c = s[i]
            if c == "\\" and i + 1 < n:
                if s[i + 1] != "\n":
                    st["word"].append(s[i + 1] if s[i + 1] in '$`"\\' else s[i : i + 2])
                    st["plain"] = st.get("plain") or s[i + 1] == "$"
                i += 2
            elif SPLIT_DOLLAR.match(s, i):
                self.ok = False
                st["word"].append(c)
                i += 1
            elif s.startswith("$((", i) and self.arith_end(i + 3) is not None:
                i = self.arith(i, st, here)  # in quotes too
            elif s.startswith("$[", i):
                i = self.arith_bracket(i, st, here)
            elif c == "$" and i + 1 < n and s[i + 1] == "(":
                i = self.substitution(i, here())
                st["word"].append(SUBST)
                st["subst"] = True
                st["late"] = st.get("plain")
            elif c == "$" and i + 1 < n and s[i + 1] == "{":
                i = self.brace(i + 2, st, here)
            elif c == "`":
                i = self.backtick(i + 1, here())
                st["word"].append(SUBST)
                st["subst"] = True
                st["late"] = st.get("plain")
            else:
                k = own = 0
                if c == "$" and i + 1 < n and VAR_START.match(s[i + 1]):
                    st["var"], st["dollars"] = True, st.get("dollars", 0) + 1
                    st["late"] = st.get("plain")
                    k, own = self.name_end(i, st), s[i + 1] == "$"
                elif c == "$":
                    st["plain"] = True
                st["word"].append("${" + s[i + 1 : k] + "}" if k else s[i : i + 1 + own])
                i = k or i + 1 + own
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
        st["has"] = st["var"] = True
        st["dollars"] = st.get("dollars", 0) + 1
        st["late"] = st.get("plain")
        self.expansions(inner, here())
        # A default value can be text that becomes a word: read it as a command too.
        m = re.match(r"^[A-Za-z_0-9#!@*?$-]+(?::?[-=+?])(.*)$", inner, re.S)
        if m:
            sub = self.nested(m.group(1))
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
        text = decode_ansi(raw)
        if text is None:
            text, self.ok = raw, False
        st["word"].append(text)
        st["plain"] = st.get("plain") or "$" in text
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
        sub = self.nested("".join(inner))
        sub.parse(0, None, where)
        self.segs.extend(sub.segs)
        self.ok = self.ok and sub.ok
        return j + 1


def unescape_dq(text):
    r"""TEXT as bash passes on a double-quoted string or an unquoted heredoc's
    body: \` \$ \\ (and \" in quotes) lose the backslash, \<newline> joins."""
    return re.sub(r'\\([$`"\\\n])', lambda m: "" if m.group(1) == "\n" else m.group(1), text)


def decode_ansi(raw):
    """The text of a $'...' body, or None when an escape cannot be decoded."""
    try:
        return re.sub(r"\\(x[0-9A-Fa-f]{1,2}|u[0-9A-Fa-f]{1,4}|U[0-9A-Fa-f]{1,8}|[0-7]{1,3}|c.|.)", _ansi_escape, raw, flags=re.S)
    except (ValueError, OverflowError):
        return None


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




def command_position(words):
    """Whether the next word of a segment holding WORDS stands where bash reads
    a command: at the segment's start, or after a reserved word that opens a
    command list (if { :; } then, { for x do, time -p --, function f {,
    coproc X {), with no program word before it (rm -- !(keep) is a glob).
    Bash reads !(cmd) there as negation and f@() as a function's name."""
    if not words:
        return True
    i = program_index(words)
    closed = words[i : i + 1] == ["[["] and words[-2:-1] == ["]]"]  # while [[ 1 ]] do
    return words[-1] in NEGATE_AFTER and (i == len(words) or closed)


def compound_position(words):
    """Whether a [[ behind WORDS opens a compound command, or NAME[..] an assignment: only keywords,
    assignments, or the NAME of function NAME and coproc NAME, stand before it."""
    return program_index([*words, "(("]) == len(words)


def lead(words):
    """(the index past a segment's leading keywords, assignments and the NAME
    of function NAME and coproc NAME {; the index of the for, select or case
    that heads a word list or a case word there, or None; the loop variables
    its for NAME do and select NAME { set, before the commands after them)."""
    i, loops, assigned = 0, [], False
    while i < len(words) and (words[i] in KEYWORDS or ASSIGN.match(words[i])):
        if ASSIGN.match(words[i]):
            assigned = True
        elif assigned:
            break  # X=1 case ..: after an assignment a reserved word is a command name
        if words[i] in ("for", "select") and words[i + 2 : i + 3] in (["do"], ["{"]):
            loops.append(words[i + 1])
            i += 3  # for x do CMD, select x { CMD: "$@" and a command list
            continue
        if words[i] in ("for", "select", "case"):
            return i, i, loops
        if words[i] in ("time", "!") and words[i - 1 : i] == ["coproc"]:
            if words[i] == "time" and words[i + 1 : i + 2] and words[i + 1] in COMPOUND_OPEN:
                i += 1  # coproc time { ..: time is its NAME
                continue
            break  # coproc time -p ..: /usr/bin/time
        i += 1
        prev = words[i - 1]
        if prev == "time":
            t = i - 1
            i += words[i : i + 1] == ["-p"]  # the time keyword's own -p, then --, once each
            i += words[i : i + 1] == ["--"]
            if words[i : i + 1] and words[i].startswith("-"):
                # time -f FMT CMD: after a | it is /usr/bin/time running CMD; at a pipeline's
                # start bash's keyword runs -f and fails. Read it as the time wrapper either way.
                i = t
                break
        elif prev == "function" and i < len(words):
            i += 1  # function NAME: never a program
        elif prev == "coproc" and words[i + 1 : i + 2] and words[i] not in KEYWORDS and not ASSIGN.match(words[i]) and words[i + 1] in COMPOUND_OPEN:
            i += 1  # coproc NAME { ..; }: NAME names it (coproc claude runs claude)
    return i, None, loops


def case_word_done(words):
    """Whether WORDS end a case head's word (case WORD, after any leading
    keywords: do case "$f"), so an in next opens its patterns."""
    if words[-2:-1] != ["case"]:
        return False  # (lead() only for a word after case: once per in, on any length)
    h = lead(words)[1]
    return h is not None and words[h] == "case" and len(words) == h + 2


def program_index(words):
    """The index of a segment's program (len(words) for none: a for, select
    or case head has none)."""
    i, head, _ = lead(words)
    return len(words) if head is not None else i


def time_files(words):
    """The files `time -o` opens for WORDS, whatever program it times: each is written as a redirect's target is."""
    out, end = [], effective_index(words, program_index(words)) if words else 0
    for i in range(end):
        k = i + 1
        while base(words[i]) == "time" and k < end and re.match(r"--?\w", words[k]):
            w, width = words[k], option_width(words[k], *WRAPPER_GETOPT["time"][:2])
            name, eq, value = w[2:].partition("=") if w.startswith("--") else re.match(r"[^fo]*(.?)()(.*)", w[1:], re.S).groups()
            if name and "output".startswith(name):
                out += [value] if eq or value else words[k + 1 : k + width]
            k += width
    return out


def read_names(words, pi):
    """The variables read, mapfile, readarray, getopts or printf -v at PI of WORDS fills, or unset empties."""
    p = base(words[pi]) if pi < len(words) else ""
    if p == "printf":
        got = [words[pi + 1][2:]] if words[pi + 1 : pi + 2] != ["-v"] and "".join(words[pi + 1 : pi + 2]).startswith("-v") else words[pi + 2 : pi + 3] * (words[pi + 1 : pi + 2] == ["-v"])
    else:
        got = words[pi + 1 :] if p in ("read", "mapfile", "readarray", "getopts", "unset") else []
    return [m[1] for m in (re.fullmatch(r"([A-Za-z_]\w*)(\[.*\])?", w) for w in got) if m]  # (X[0] sets X)


def loop_vars(words):
    """[(each loop variable WORDS's segment sets, its word list or None when
    it has no in)]: for NAME do and select NAME { before its commands, and a
    for or select head."""
    _, h, loops = lead(words)
    out = [(v, None) for v in loops]
    if h is not None and words[h] != "case" and len(words) > h + 1:
        out.append((words[h + 1], words[h + 3 :] if words[h + 2 : h + 3] == ["in"] else None))
    return out


def subst_words(segs, seg, idx):
    """The words of the $(...) at word IDX of SEG."""
    return [w for sg in segs if sg.parent is not None and sg.parent[0] is seg and sg.parent[1] == idx for w in sg.words]


def toplevel(folder):
    """The top of the git checkout or worktree FOLDER stands in."""
    d = folder
    while d not in ("/", "") and d != UNKNOWN_DIR:
        if os.path.lexists(os.path.join(d, ".git")):
            return d
        d = os.path.dirname(d)
    return UNKNOWN_DIR


def chdir_targets(words, pi, ei):
    """The folders the options of a segment's programs move it to, in order:
    each wrapper's (env -C) and the program's own (make -C, uv --directory)."""
    out = []
    owner = None
    for i in range(pi, len(words)):
        w = words[i]
        if base(w) in CHDIR_OPTS and (i == pi or i == ei or (i < ei and base(words[i]) in WRAPPERS)):
            owner = base(w)
            continue
        if owner is None:
            continue
        opts = CHDIR_OPTS[owner]
        if w in opts and i + 1 < len(words):
            out.append(words[i + 1])
        else:
            for o in opts:
                if w.startswith(o + "=") or (len(o) == 2 and w.startswith(o) and len(w) > 2 and not w.startswith("--")):
                    out.append(w.split("=", 1)[1] if "=" in w else w[2:])
    return out


def normpath(p):
    """os.path.normpath, and /home for the //home it keeps ("/$HOME")."""
    p = os.path.normpath(p)
    return p[1:] if p.startswith("//") else p


def resolve_dir(base_dir, target):
    """The folder TARGET names from BASE_DIR, or UNKNOWN_DIR when it is built at
    run time ($d from a loop, $(...), xargs's {}, a glob): one resolver for cd,
    pushd, env -C, make -C and git -C."""
    if target.startswith("/") and re.fullmatch(r"[^${}*?\[`]+", target) and SUBST not in target:
        return normpath(target)  # an absolute folder: the base does not matter
    if base_dir == UNKNOWN_DIR or not re.fullmatch(r"[^${}*?\[`]+", target) or SUBST in target:
        return UNKNOWN_DIR
    return normpath(os.path.join(base_dir, target))


def effective_index(words, pi):
    """The index of the program a wrapper runs (timeout 5 python3 x -> 2), or
    the segment's own. Each wrapper's options and operands are read as its
    getopt reads them (WRAPPER_GETOPT: env -iu X, flock -nw 5 LOCK, taskset
    0x1); an option before any wrapper, by the common ones ("" there)."""
    i, last, operands = pi, "", 0
    while i < len(words):
        w = words[i]
        if operands and not w.startswith("-"):
            operands -= 1  # flock's LOCK, timeout's DURATION, taskset's MASK
            i += 1
        elif base(w) in WRAPPERS:
            last = base(w)
            operands = WRAPPER_GETOPT.get(last, ("", (), 0))[2]
            i += 1
        elif w.startswith("-"):
            i += option_width(w, *WRAPPER_GETOPT.get(last, WRAPPER_GETOPT[""])[:2], exact=last in EXACT_LONG)
        elif (
            re.fullmatch(r"[0-9]+(\.[0-9]+)?[smhd]?", w)
            or ASSIGN.match(w)
            or (w == "run" and i > pi and (last == "uv" or base(words[i - 1]) in ("tool", "poetry", "pipenv", "pdm", "hatch", "rye")))  # (uv -q run X)
            or (base(w) in ("poetry", "pipenv", "pdm", "hatch", "rye") and words[i + 1 : i + 2] == ["run"])  # (poetry run X; poetry install stays poetry)
            or (w == "tool" and last == "uv" and words[i + 1 : i + 2] == ["run"])  # (uv tool run X)
            or (base(w) == "fleet" and words[i + 1 : i + 2] == ["heavy"] and not "".join(words[i + 2 : i + 3]).startswith("-"))  # (fleet heavy X)
            or (w == "heavy" and i > pi and base(words[i - 1]) == "fleet")
        ):
            i += 1
        else:
            break
    return i if i < len(words) else pi


def expand_home(w, home, env=None):
    """W with ~, ~user, $HOME and the variables ENV knows expanded. ~ stays the
    real home even after a HOME= in the command: unset, local, readonly, read
    and printf -v can each leave or restore it unseen (verify round of #787)."""
    if w == "~" or w.startswith("~/"):
        w = home + w[1:]
    else:
        m = re.match(r"^~([a-z_][a-z0-9_-]*)(/.*)?$", w)
        if m:
            try:
                w = pwd.getpwnam(m.group(1)).pw_dir + (m.group(2) or "")
            except KeyError:
                pass
    known = {"HOME": home, **(env or {})}

    def sub(m):
        name = m.group(1) or m.group(2)
        return known[name] if name in known else m.group(0)

    return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::[?][^}]*)?\}|\$([A-Za-z_][A-Za-z0-9_]*)", sub, w)


def lex(cmd):
    """(the simple commands of CMD that do something, whether it lexed whole)."""
    lx = Lexer(cmd)
    return keep(lx.run()), lx.ok


def keep(segs):
    """SEGS without case patterns and empty commands. A command left out may
    carry the operator that ends an && chain or bends the line (the ; before
    a ( ), the newline before a case): each kept one holds, per level it
    stands in, the operators of the commands left out there since the last
    kept one (dropped: {groups prefix: (operator, ...)}), which walk reads."""
    out, pend = [], {}
    for s in segs:
        top = s.scope if s.parent is not None else None
        if (s.words or s.redirs or s.bodies) and not s.pattern:
            s.dropped = {}
            for k in range(len(s.groups) + 1):
                seps = pend.pop((top, s.groups[:k]), ())
                if seps:
                    s.dropped[s.groups[:k]] = seps
            out.append(s)
        else:
            # (a case pattern's ), before a newline or a ( ): the body after it may not run)
            pend[(top, s.groups)] = pend.get((top, s.groups), ()) + ("case )" if s.sep == ")" and not s.after_group else s.sep,)
    return out


class _Scope:
    """Where one command list stands: the whole command, a ( ) subshell, a
    $(...). A subshell starts from a copy of its parent's state (its folders,
    variables, OLDPWD and directory stack) and hands nothing back: its cd and
    its variables end at its close."""

    __slots__ = ("cur", "env", "unsure", "filled", "seen", "moved", "moved_chain", "physical", "straight", "bent", "chain_from", "chain_via", "chained", "chain", "body", "head", "hoped", "after_line", "step_sure", "set_here", "gone", "skipped")

    def __init__(self, cur, env, unsure, filled, seen, moved=False):
        self.cur, self.env, self.unsure = list(cur), dict(env), set(unsure)
        self.filled = filled  # NAME -> the words of the $(...) that filled it
        self.seen = list(seen)  # every folder this shell has stood in: OLDPWD and the pushd stack
        self.moved = moved  # a cd surely ran here: OLDPWD is one of seen (a failed cd sets none)
        self.moved_chain = None  # the && chain of a sure cd: a cd - later in it ran after that cd
        self.physical = False  # set -P / set -o physical: every cd resolves links
        self.straight = True  # no if, loop or function yet, and no pipeline or || in this line: a cd surely moves what follows
        self.bent = False  # one of those before it: never straight again (a pipeline or a || ends with its line)
        self.chain_from, self.chained = self.cur, False  # the folders before this && chain; a cd in it
        self.chain_via = []  # the folders a cd in the chain left: where the chain stops if a later cd fails
        self.chain = next(_IDS)  # this && chain: a folder made in it is sure only in it
        self.after_line = False  # an earlier line held a pipeline or a ||
        self.step_sure = True  # each step of this && chain so far surely succeeds: a cd that moved, a NAME=value
        self.set_here = {}  # NAME -> what it held before this && chain set it
        self.hoped = False  # a cd to a folder that does not exist yet: the rest of the chain runs only if it did
        self.gone = None  # the && chain with a cd to a folder that is not there now
        self.skipped = {}  # NAME -> that chain, when it sets NAME after the cd: it may never run
        self.body = []  # the loop and brace bodies open here: "loop", "fn", "brace"
        self.head = ""  # the last command's first word: for/select before a { body

    def fork(self, cur=None):
        sc = _Scope(self.cur if cur is None else cur, self.env, self.unsure, dict(self.filled), self.seen, self.moved)
        sc.physical, sc.skipped = self.physical, dict(self.skipped)
        return sc


class Walk:
    """What walk() found. where: id(seg) -> the folders it may run in (after
    its own env -C or make -C); shell: id(seg) -> the folders its shell stands
    in; env_at: id(seg) -> the variables the command knows there; anywhere: the
    commands that may run after any later move (function bodies, trap); notes: (rule,
    reason) for the caller to refuse (a return to an earlier call's folder); seen: every
    folder the top-level shell may have been in; oldpwd: every folder $OLDPWD
    or ~- may name (UNKNOWN_DIR while an earlier call's may still be it);
    maybe: NAME -> the literal values a variable the walk lost track of may
    hold (set after a bend, a for loop's words); too_many: past MAX_DIRS."""

    def __init__(self):
        self.where, self.shell, self.env_at, self.seen, self.notes, self.too_many = {}, {}, {}, [], [], False
        self.anywhere = {}  # id -> folders, for commands that may run later wherever their shell then stands: function bodies, traps
        self.trail = []  # the folders each command, in order, starts in

        self.env, self.oldpwd, self.maybe = {}, [], {}

    def cap(self, folders):
        out = list(dict.fromkeys(folders))
        if len(out) > MAX_DIRS:
            self.too_many = True
        return out[:MAX_DIRS]


def walk(segs, start, home, env=None, filled=None, hook=None, git_sub=None, careful=False):
    """The folders each of SEGS may stand in, following cd, pushd and popd in
    order. START: where the command starts; ENV: variables an outer command
    set; FILLED: NAME -> the words of the $(...) that filled it (read and
    added to; a subshell's own end at its close). HOOK(seg, pi, folders,
    env), when given, may return the folders a program acts on instead (git
    -C). GIT_SUB(rest): git's subcommand (by default the first word).

    While a command list is a straight line (commands joined by ; or a
    newline, or an && chain), a cd to a folder that exists moves what
    follows, and NAME=value sets NAME; a folder the command makes counts only
    in the && chain that made it (mkdir X && cd X: a failed mkdir stops the
    chain). In a line with a pipeline or a ||, and after the first bend (an if,
    loop, function or background), nothing is sure: a cd adds its target to the folders
    possible, and a variable set there is unknown from then on. A relative cd
    in a loop or a function body may run any number of times: the folder is
    unknown. A ( ) subshell or a $(...) starts straight from where its shell
    stood and changes nothing after its close.

    CAREFUL: a pipeline or a || makes every later cd unsure too, and so is a cd to a
    folder that does not exist yet, unless mkdir or git clone made it in the same chain."""
    res = Walk()
    filled = {} if filled is None else filled
    git_sub = git_sub or git_sub_simple
    top = _Scope(start, env or {}, (), filled, start)
    scopes, of_seg = {}, {}
    made = {}  # folder this command makes -> (scope, && chain) that made it

    def scope_of(s, groups):
        key = (s.scope if s.parent is not None else None, groups)
        if key == (None, ()):
            return top
        if key not in scopes:
            if groups:
                scopes[key] = scope_of(s, groups[:-1]).fork()
            elif id(s.parent[0]) in res.shell:
                scopes[key] = of_seg[id(s.parent[0])].fork(res.shell[id(s.parent[0])])
            else:  # its command was dropped (a case word): from that command's own shell, past its operator
                psc = scope_of(s.parent[0], s.parent[0].groups)
                ends(psc, (s.parent[0].sep,))
                scopes[key] = psc.fork()
        return scopes[key]

    def ends(sc, seps):
        """The operators SEPS before a command in SC: one that ends the line
        ends the && chain (after a cd in it, either folder); one that forks or
        branches bends it."""
        def undo(names):  # a value the chain may not have set, or set in the background only
            for name in names:
                old = sc.set_here[name]
                res.maybe.setdefault(name, []).extend(x for x in (sc.env.pop(name, None), old) if x is not None)
                sc.unsure.add(name)

        if "&" in seps:
            undo(sc.set_here)
            sc.set_here = {}
        if any(x in ("", ";", "\n", "(") for x in seps):
            if sc.chained:
                sc.cur = res.cap(sc.chain_from + sc.chain_via + sc.cur)
            sc.chain_from, sc.chain_via, sc.chained, sc.chain = sc.cur, [], False, next(_IDS)
            sc.hoped, sc.after_line, sc.straight = False, sc.after_line or not sc.straight, not sc.bent
            sc.step_sure, sc.set_here = True, {}
        if "&" in seps or sc.hoped and any(x in ("||", "|", "|&") for x in seps):  # its cd ran in the background, or may have failed
            sc.cur, sc.hoped = res.cap(sc.chain_from + sc.chain_via + sc.cur), False
        if any(x in ("||", "|", "|&", "&", "case )") for x in seps):
            sc.straight, sc.bent = False, sc.bent or careful or any(x in ("&", "case )") for x in seps)

    nexts = {id(a): b.sep for a, b in zip(segs, segs[1:]) if not getattr(b, "dropped", None)}  # the operator after each
    for s in segs:
        # Operators of commands left out (lex): at each level, before its scope
        # forks a subshell or goes on.
        for level, seps in sorted(getattr(s, "dropped", {}).items(), key=lambda kv: len(kv[0])):
            ends(scope_of(s, level), seps)
        sc = scope_of(s, s.groups)
        of_seg[id(s)] = sc
        w, pi = s.words, program_index(s.words)
        ends(sc, (s.sep,))
        res.trail.append(list(sc.cur))
        # A case body follows a pattern's ); the redirect of a ( ) group stands
        # where the group does, as one command of its list.
        bent = s.piped or s.sep in ("||", "|", "&") or (s.sep == ")" and not s.after_group)
        bent = bent or (w[:1] and (w[0] in KEYWORDS or w[0].endswith("()")))
        sc.straight = sc.straight and not bent
        # A pipeline's parts run in subshells and what follows || may not run: both are over at the next ; or newline.
        one_line = s.sep not in ("&", ")") and (s.sep in ("|", "|&", "||") or nexts.get(id(s)) in ("|", "|&")) and not (w[:1] and (w[0] in KEYWORDS or w[0].endswith("()")))
        sc.bent = sc.bent or bool(bent and not one_line)
        # Loop and function bodies by their leading keywords: do ... done,
        # NAME() { ... } (the { just after the empty ( )), { ... }.
        head = lead(w)[1]
        for k, x in enumerate(w[: pi if head is None else head]):
            if x == "do":
                sc.body.append("loop")
            elif x == "{":
                sc.body.append("fn" if k == 0 and s.after_group else "loop" if k == 0 and sc.head in ("for", "select") else "brace")
            elif x in ("done", "}") and sc.body:
                sc.body.pop()
        if "function" in w[:pi] and "{" in w:
            sc.body.append("fn")  # function NAME { ...: its body runs whenever it is called
        for name, vals in loop_vars(w):
            if vals and not any(SUBST in v or re.search(r"[$*?\[{`]", v) for v in vals):
                res.maybe.setdefault(name, []).extend(expand_home(v, home, sc.env) for v in vals)
        sc.head = w[head] if head is not None else w[0] if w else ""
        if "fn" in sc.body or (pi < len(w) and base(w[pi]) == "trap"):
            # from its definition on (a loop runs it again from its top: all of it)
            res.anywhere[id(s)] = 0 if "loop" in sc.body else len(res.trail) - 1
        cur = sc.cur
        res.where[id(s)] = res.shell[id(s)] = cur
        s.before_c = cur  # before a git -C: the caller applies -C itself
        assigns = [x for x in w if ASSIGN.match(x)] if pi >= len(w) or (pi < len(w) and base(w[pi]) in ("export", "declare", "local", "readonly", "typeset")) else []
        for x in assigns:
            m = re.match(r"([A-Za-z_][A-Za-z0-9_]*)\+?=(.*)", x, re.S)
            if not m:
                continue
            name = m.group(1)
            # (behind a step that may fail, on a line after a pipeline, it is as unsure as the pipeline's own)
            if sc.straight and (sc.step_sure or not sc.after_line) and (name not in sc.unsure or sc.step_sure) and SUBST not in x and "+=" not in x[: m.end(1) + 2]:
                sc.set_here.setdefault(name, sc.env.get(name))
                sc.unsure.discard(name)
                if s.sep == "&&":  # an earlier step may fail and leave the old value: it is possible too
                    res.maybe.setdefault(name, []).append(sc.env.get(name, home if name == "HOME" else ""))
                sc.env[name] = expand_home(m.group(2), home, sc.env)
            elif SUBST in x and name not in sc.unsure and "+=" not in x[: m.end(1) + 2]:
                # NAME=$(...): its value is that command's output; keep the
                # substitution's words to judge NAME by where it is run.
                idx = w.index(x)
                inner = [sg for sg in segs if sg.parent is not None and sg.parent[0] is s and sg.parent[1] == idx]
                sc.filled[name] = [wd for sg in inner for wd in sg.words]
                sc.skipped[name] = sc.chain if sc.gone == sc.chain else None
                if sc.filled[name][:1] == ["mktemp"]:
                    sc.env[name] = TEMP_DIR  # a new temp folder: no checkout's
                sc.env.pop(name, None)
            else:
                if SUBST not in x and "+=" not in x[: m.end(1) + 2]:
                    res.maybe.setdefault(name, []).append(expand_home(m.group(2), home, sc.env))
                if name in sc.env:
                    res.maybe.setdefault(name, []).append(sc.env[name])
                sc.env.pop(name, None)
                sc.unsure.add(name)
        # (read X, printf -v X, unset X, for X in ..: a value the walk does not know)
        for name in [*read_names(w, pi), *(n for n, _ in loop_vars(w) if n in sc.env)]:
            if name in sc.env:
                res.maybe.setdefault(name, []).append(sc.env.pop(name))
            sc.unsure.add(name)
        res.env_at[id(s)] = dict(sc.env)
        so_far, sc.step_sure = sc.step_sure, sc.step_sure and pi >= len(w) and bool(assigns) and not any(SUBST in x for x in assigns)
        if pi >= len(w):
            continue
        p = base(w[pi])
        ei = effective_index(w, pi)
        # A folder-changing option (env -C, make -C, uv --directory, npm --prefix)
        # runs the program in that folder: each replaces the last.
        here_cur = cur
        for d in chdir_targets(w, pi, ei):
            here_cur = res.cap([resolve_dir(b, expand_home(d, home, sc.env)) for b in here_cur])
        if here_cur is not cur:
            res.where[id(s)] = s.before_c = here_cur
        ci = pi  # where the cd stands: its own program, or behind wrappers, options or builtin
        for j in range(pi, len(w)):
            if w[j] in CDS:
                ci, p = j, w[j]
                break
            if not (w[j].startswith("-") or base(w[j]) in WRAPPERS or w[j] == "builtin" or ASSIGN.match(w[j]) or re.fullmatch(r"[0-9.]+[smhd]?", w[j])):
                break
        cd_word = re.compile(r"(^|[\s;&|(`])(cd|pushd|popd)(\s|$|;)")
        evals = "eval" in (p, base(w[ei]))  # eval, or behind builtin, command and other wrappers
        if p not in CDS and any(cd_word.search(unescape_dq(x).replace("\\", "")) for x in w[pi + 1 :]) and (evals or "function" in w[:pi]):
            sc.cur = res.cap(cur + [UNKNOWN_DIR])  # a cd the walk cannot place: eval's text, a body
            sc.seen = res.cap(sc.seen + [UNKNOWN_DIR])
        if p == "set" and any(x == "-P" or x == "physical" or re.fullmatch(r"-[a-zA-Z]*P[a-zA-Z]*", x) for x in w[pi + 1 :]):
            sc.physical = True
        if p in CDS:
            rest = w[ci + 1 :]
            arg = next((x for x in rest if not x.startswith("-") or x == "-"), None)
            physical = sc.physical or p == "cd" and any(re.fullmatch(r"-[LPe@]*P[LPe@]*", x) for x in rest[: rest.index(arg) if arg in rest else len(rest)])
            # popd, cd -, pushd alone (a swap) and pushd/popd +N or -N return
            # to a folder from OLDPWD or the stack.
            back = p == "popd" or arg in ("-", "~-", "$OLDPWD", "${OLDPWD}") or (p == "pushd" and (arg is None or any(re.fullmatch(r"[+-][0-9]+", x) for x in rest)))
            stack_only = p == "pushd" and "-n" in rest[: rest.index(arg) if arg in rest else len(rest)]
            cdpath = None
            known = sc.moved or (sc.moved_chain == sc.chain and sc.straight)
            if back and sc.seen == list(start):
                # No cd yet in this shell: it returns to a folder an earlier call
                # left, whatever runs after it (a function, a trap). Refused, as before.
                res.notes.append((
                    "protected",
                    f"`{' '.join([p] + rest[:1])}` returns to a folder an earlier call left, which the guard cannot "
                    "see.",
                ))
            if back:
                # OLDPWD or the stack: any folder this shell was in, a value the
                # command set, or, before a cd surely ran, the one an earlier call left.
                targets = list(sc.seen) + ([] if known else [UNKNOWN_DIR])
                if "OLDPWD" in sc.env:
                    targets.append(literal_dir(sc.env["OLDPWD"]))
                if "OLDPWD" in sc.unsure:
                    targets.append(UNKNOWN_DIR)
            elif arg is None:
                # cd alone goes to $HOME as the command set it (relative too), or,
                # set on a branch, to a folder the reader cannot know.
                vals = ([sc.env["HOME"]] if "HOME" in sc.env else []) + [v for v in res.maybe.get("HOME", []) if v]
                # The real home stays possible too: unset, local, readonly, read
                # and printf -v can each leave or restore it unseen.
                targets = [home]
                if "HOME" in sc.unsure and not vals:
                    targets.append(UNKNOWN_DIR)
                elif vals:
                    targets += [d for v in dict.fromkeys(vals) for d in logical_cd(cur, v)]
                    if any(not v.startswith("/") for v in vals) and any(k in ("loop", "fn") for k in sc.body):
                        targets.append(UNKNOWN_DIR)  # a relative $HOME, again and again
            else:
                t = expand_home(arg, home, sc.env)
                inner = subst_words(segs, s, w.index(arg)) if SUBST in arg else sc.filled.get((re.fullmatch(r"\$\{?(\w+)\}?", t) or [None, None])[1], None)
                if inner is not None and inner[:1] == ["mktemp"]:
                    skipped = sc.skipped.get(t.strip("${}")) not in (None, sc.chain)
                    targets = [*cur, TEMP_DIR] if skipped else [TEMP_DIR]  # a new temp folder: no checkout's (cd "" stays)
                elif inner is not None and inner[:3] == ["git", "rev-parse", "--show-toplevel"]:
                    targets = [toplevel(b) for b in cur]
                elif physical:  # cd -P: links resolved before .. (the kernel's reading)
                    targets = [UNKNOWN_DIR if b == UNKNOWN_DIR or not re.fullmatch(r"[^${}*?\[`]+", t) or SUBST in t else os.path.realpath(os.path.join(b, t)) for b in cur]
                else:
                    # cd -L reads .. as text; when that folder does not exist,
                    # bash tries the physical path (a link resolved before ..).
                    targets = logical_cd(cur, t)
                cdpath = [x.split("=", 1)[1] for x in w[:pi] if x.startswith("CDPATH=")] + ([sc.env["CDPATH"]] if "CDPATH" in sc.env else [])
                if cdpath and not t.startswith("/"):
                    # cd searches CDPATH first: any of its folders may hold the target.
                    targets += [os.path.normpath(os.path.join(expand_home(d, home, sc.env), t)) for c in cdpath for d in c.split(":") if d]
                    cdpath = True
                if not t.startswith("/") and any(k in ("loop", "fn") for k in sc.body):
                    targets.append(UNKNOWN_DIR)  # run again and again, a relative cd goes on moving
            if back and any(k in ("loop", "fn") for k in sc.body):
                targets.append(UNKNOWN_DIR)
            sure = sc.straight and not (arg not in (None, "-") and cdpath is True) and s.sep in ("", ";", "\n", "&&", "(") and not back
            mine = (id(sc), sc.chain)
            hoped = sure and nexts.get(id(s)) == "&&" and all(t.startswith("/") and not re.search(r"[$*?\[`{]|^/(dev|proc)(/|$)", t) for t in targets)
            if stack_only:  # pushd -n: the stack changes, the folder does not
                sc.seen = res.cap(sc.seen + targets)
            elif sure and "$" not in "".join(targets) and all(os.path.isdir(t) or made.get(t) == mine and s.sep == "&&" or t == TEMP_DIR for t in targets):
                if s.sep == "&&":
                    sc.chain_via = res.cap(sc.chain_via + cur)
                sc.cur, sc.step_sure = targets, so_far and not s.redirs
                sc.chained = sc.chained or s.sep == "&&"
                # OLDPWD is surely this shell's own only after a cd that surely
                # ran: one that starts its line (after &&, an earlier step may fail).
                sc.moved = sc.moved or s.sep in ("", ";", "\n", "(")
                sc.moved_chain = sc.chain
            elif hoped and not careful:
                # A folder not there now: what && joins to this cd runs only when it is.
                sc.chain_via, sc.cur = res.cap(sc.chain_via + cur), targets
                sc.chained = sc.hoped = True
                sc.gone = sc.chain
            else:
                sc.cur = cur + targets
                sc.gone = sc.chain if hoped else sc.gone
            sc.cur = res.cap(sc.cur)
            sc.seen = res.cap(sc.seen + sc.cur)
        elif p == "mkdir" or (p == "git" and git_sub(w[pi + 1 :]) in ("clone", *(() if careful else ("worktree",)))):
            # Folders this command makes: a later cd into one, in the same &&
            # chain, moves what follows.
            ops = [x for x in w[pi + 1 :] if not x.startswith("-") and x not in ("worktree", "add", "clone")]
            if p == "git" and ops:
                ops = ops[-1:] if git_sub(w[pi + 1 :]) == "clone" else ops[:1]
            for x in ops:
                for b in cur:
                    made[os.path.normpath(os.path.join(b, expand_home(x, home, sc.env)))] = (id(sc), sc.chain)
        if hook is not None:
            got = hook(s, pi, here_cur, sc.env)
            if got is not None:
                res.where[id(s)] = got
    res.seen, res.env = top.seen, top.env
    scs = [top, *scopes.values()]
    ends_at = [d for x in scs for d in x.cur]
    for sid, start in list(res.anywhere.items()):
        # every folder any shell here may stand in from the definition on, and
        # where each shell ends (a trap on EXIT): a function is inherited by
        # subshells and runs where it is called, never before it is defined
        res.anywhere[sid] = res.cap([d for t in res.trail[start:] for d in t] + ends_at)
    res.oldpwd = res.cap([d for x in scs for d in x.seen] + ([] if top.moved else [UNKNOWN_DIR])
                         + [literal_dir(x.env["OLDPWD"]) for x in scs if "OLDPWD" in x.env]
                         + ([UNKNOWN_DIR] if any("OLDPWD" in x.unsure for x in scs) or "OLDPWD" in res.maybe else []))
    return res


def logical_cd(cur, t):
    """Where cd T goes from each of CUR: .. read as text (cd -L), or, when that
    folder does not exist, the physical path (a link resolved before ..), as
    bash falls back."""
    targets = [resolve_dir(b, t) for b in cur]
    if ".." in t.split("/"):
        targets = [os.path.realpath(os.path.join(b, t)) if d != UNKNOWN_DIR and not os.path.isdir(d) else d for b, d in zip(cur, targets)]
    return targets


def literal_dir(v):
    """A folder a command set by value (OLDPWD=...): a literal absolute path as
    written, anything else a folder the reader cannot know."""
    if v.startswith("/") and re.fullmatch(r"[^${}*?\[`]+", v) and SUBST not in v:
        return logical_cd(["/"], v)[0]  # with bash's physical fallback through a link
    return UNKNOWN_DIR


def git_sub_simple(rest):
    """git's subcommand when no global option comes first (the walk's mkdir
    rule only), else None."""
    return rest[0] if rest and not rest[0].startswith("-") else None


def resolve(word, folders, home, env=None):
    """The absolute paths WORD names from each of FOLDERS (~, $HOME, $PWD and
    ENV's variables expanded; no glob). A folder the walk could not know
    gives a path under UNKNOWN_DIR."""
    x = expand_home(word, home, env)
    m = re.match(r"^(\$\{?PWD\}?|~\+)(/.*)?$", x)
    if m:
        return [normpath(b + (m.group(2) or "")) for b in folders]
    if x.startswith("/"):
        return [normpath(x)]
    return [UNKNOWN_DIR + "/" + x if b == UNKNOWN_DIR else normpath(os.path.join(b, x)) for b in folders]


def locate(cmd, cwd, home, env=None):
    """Each simple command of CMD that runs (substitutions included), as
    {"words", "folders", "writes", "dups"}: the folders it may run in, the
    absolute paths its > and >> redirects write, and the descriptors it copies
    or closes. None when CMD does not lex whole."""
    segs, ok = lex(cmd)
    if not ok:
        return None
    w = walk(segs, [cwd], home, env)
    out = []
    for s in segs:
        folders = w.shell[id(s)]
        writes = [p for op, t in s.redirs if ">" in op for p in resolve(t, folders, home, w.env_at.get(id(s), w.env))]
        out.append({"words": s.words, "folders": w.where[id(s)], "writes": writes, "dups": list(s.dups)})
    return out
