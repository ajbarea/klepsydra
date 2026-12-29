#!/usr/bin/env bash
# klepsydra-pr-gate.sh: the review cap at the moment a free
# engine opens a PR, whoever started the engine. A shell command that opens one
# (gh pr create|new, a gh api write to a repo's /pulls, the createPullRequest
# mutation) is denied while FLEET_REVIEW_CAP of the free engines' PRs wait for
# review or the queue cannot be counted (`fleet prs --cap`, read fresh), and
# when its --label values do not name engine:<this engine>.
#   klepsydra-pr-gate.sh ENGINE < PAYLOAD   Copilot CLI's preToolUse hook: prints
#                                           the engine's deny decision, or nothing
# klepsydra-engine.sh sources it for agy, whose PreToolUse hook feeds the card too.
# Before a call that may run git push it also turns on the pre-push guard in the
# call's worktree (push_guard_ensure).

# What a shell command does about PRs, read as bash splits it: api-write,
# create-unlabelled, create-labelled or none, the worst of its commands, on any
# line, inside $(...), backticks, bash -c, sh -c and eval, past the shell's
# grammar (if, {, !, ...), env prefixes, wrappers (command, env, sudo, nice,
# timeout, ...) and a path to gh; comments and here-document bodies are text.
pr_classify() { # ENGINE COMMAND
  # The command goes on fd 3, not argv: one argument holds at most 128 KiB.
  pr_scan classify "$1" 3<<<"$2"
}

# pr_scan MODE ARG, the command on fd 3: classify ENGINE prints pr_classify's
# verdict; push CWD prints, as JSON, each git push the command runs (push_guard_ensure).
pr_scan() {
  python3 -I - "$@" <<'PY'
import json, os, re, sys

mode, arg = sys.argv[1], sys.argv[2]
eng = arg
with os.fdopen(3) as f:
    cmd = f.read()[:-1]  # the here-string's own newline
SEP = "\x00"  # a command boundary: newline ; & | ( ) and their doubles
SUB = "\x01"  # what a $(...), `...` or $((...)) stands for in a word: unknown text
# Marks after a boundary: a subshell opens or closes, a pipe joins two commands
# (each side a subshell of its own). Commands read them as boundaries.
OPEN, CLOSE, PIPE, BG = "\x02(", "\x02)", "\x02|", "\x02&"
MARKS = {OPEN, CLOSE, PIPE, BG}
WRAP = {"command", "env", "sudo", "doas", "exec", "nohup", "time", "timeout",
        "xargs", "builtin", "nice", "ionice", "stdbuf", "setsid", "flock"}
# Words that start no command: the shell's own grammar.
RESERVED = {"if", "then", "else", "elif", "fi", "do", "done", "while", "until",
            "{", "}", "!", "esac", "function", "coproc", "[[", "]]"}
# A segment headed by one of these runs no command of its own (for x in ...).
HEADS = {"for", "case", "select"}
# Wrapper options that take the next word (sudo -u USER, timeout -s SIG, nice -n N).
WRAP_VALUED = {"-u", "-g", "-n", "-s", "-k", "-c", "-C", "-I", "-w", "-E", "-d", "-P",
               "--signal", "--kill-after", "--user", "--group", "--adjustment", "--class",
               "--timeout", "--conflict-exit-code", "--replace", "--delimiter", "--max-procs",
               "-D", "--chdir"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
RANK = {"none": 0, "create-labelled": 1, "create-unlabelled": 2, "api-write": 3, "unreadable": 4}
# What names a PR being opened, read from the raw text when the scan cannot finish.
NAMES_PR = re.compile(r"\bgh\b.*\bpr\b.*\b(create|new)\b|/pulls\b|createpullrequest", re.I | re.S)
# gh options that take the next word as their value (gh api and gh pr create).
VALUED = {
    "-X", "--method", "-H", "--header", "--head", "-f", "-F", "--field",
    "--raw-field", "--input", "-q", "--jq", "-t", "--template", "-p", "--preview",
    "--hostname", "--cache", "-l", "--label", "-T", "--title", "-b", "--body",
    "--body-file", "-B", "--base", "-a", "--assignee", "-r", "--reviewer", "-m",
    "--milestone", "-P", "--project",
}


# Runs of characters that mean nothing special, read in one step.
PLAIN_RUN = re.compile(r"[^\\'\"$`\s;&|()<>]+")
QUOTED_RUN = re.compile(r'[^"\\$`]+')


class Unclosed(Exception):
    """The text ends inside a quote, a substitution or a here-document."""


def arith_end(s, i):
    """Past the )) that closes the (( at s[i]."""
    depth = 0
    while i < len(s):
        depth += {"(": 1, ")": -1}.get(s[i], 0)
        i += 1
        if depth == 0:
            return i
    raise Unclosed


def scan(s, i=0, inner=False, subs=None, scripts=None, pos=None):
    """The words of s from i as bash splits them, SEP between commands; every
    $(...) and `...` body goes to subs as (where, its own word list), where the
    index in the outermost word list of the word it sits in (pos, when this
    scan is itself a body) (bash runs those too, before that word's command); every here-document body goes to scripts with the
    word count before it, so a shell that reads it can be read too. Comments,
    arithmetic and redirections with their targets are dropped. inner: a $( body, which ends
    at its closing ). Returns (words, index past the end)."""
    subs = [] if subs is None else subs
    scripts = [] if scripts is None else scripts
    out, n, cur, skip, heredocs, depth = [], len(s), None, False, [], 0

    def sub(text, k, nested):  # a body of text from k, kept with where it sits
        at = len(out) if pos is None else pos
        words, j = scan(text, k, nested, subs, scripts if nested else None, at)
        subs.append((at, words))
        return j

    def add(part):  # the word so far is a list of parts: a long word stays linear
        nonlocal cur
        if cur is None:
            cur = []
        cur.append(part)

    def flush():
        nonlocal cur, skip
        if cur is not None:
            if skip:
                skip = False
            else:
                out.append("".join(cur))
        cur = None

    def boundary():
        nonlocal skip
        flush()
        skip = False
        out.append(SEP)

    def body(i):  # a $( or <( body at s[i] (just past the open paren)
        return sub(s, i, True)

    def word_text(i):  # a here-document delimiter: one word, quotes removed
        w, quoted = "", False
        while i < n and s[i] not in " \t\n;&|<>()":
            if s[i] in "'\"":
                j = s.find(s[i], i + 1)
                if j < 0:
                    raise Unclosed
                w, i, quoted = w + s[i + 1:j], j + 1, True
            elif s[i] == "\\" and i + 1 < n:
                w, i, quoted = w + s[i + 1], i + 2, True
            else:
                w, i = w + s[i], i + 1
        return w, quoted, i

    def expand(text):  # an unquoted here-document body: bash runs its $(...) and `...`
        k = 0
        while k < len(text):
            if text[k] == "\\":
                k += 2
            elif text.startswith("$((", k):
                k = arith_end(text, k + 1)
            elif text.startswith("$(", k):
                k = sub(text, k + 2, True)
            elif text[k] == "`":
                j = text.find("`", k + 1)
                if j < 0:
                    raise Unclosed
                sub(text[k + 1:j], 0, False)
                k = j + 1
            else:
                k += 1

    while i < n:
        c = s[i]
        if c == "\\":
            if i + 1 < n and s[i + 1] == "\n":
                i += 2
                continue
            add(s[i + 1:i + 2])
            i += 2
        elif s.startswith("$'", i):  # ANSI-C quoting: backslash escapes inside
            j = i + 2
            while j < n and s[j] != "'":
                j += 2 if s[j] == "\\" else 1
            if j >= n:
                raise Unclosed
            add(s[i + 2:j])
            i = j + 1
        elif c == "'":
            j = s.find("'", i + 1)
            if j < 0:
                raise Unclosed
            add(s[i + 1:j])
            i = j + 1
        elif c == '"':
            i, buf = i + 1, []
            while i < n and s[i] != '"':
                if s[i] == "\\" and i + 1 < n:
                    buf.append(s[i + 1])
                    i += 2
                elif s.startswith("$((", i):
                    i = arith_end(s, i + 1)
                    buf.append(SUB)
                elif s.startswith("$(", i):
                    i = body(i + 2)
                    buf.append(SUB)
                elif s[i] == "`":
                    j = s.find("`", i + 1)
                    if j < 0:
                        raise Unclosed
                    sub(s[i + 1:j], 0, False)
                    i = j + 1
                    buf.append(SUB)
                else:
                    m = QUOTED_RUN.match(s, i)
                    j = m.end() if m else i + 1
                    buf.append(s[i:j])
                    i = j
            if i >= n:
                raise Unclosed
            add("".join(buf))
            i += 1
        elif s.startswith("$((", i):
            i = arith_end(s, i + 1)
            add(SUB)
        elif s.startswith("$(", i):
            i = body(i + 2)
            add(SUB)
        elif c == "`":
            j = s.find("`", i + 1)
            if j < 0:
                raise Unclosed
            sub(s[i + 1:j], 0, False)
            i = j + 1
            add(SUB)
        elif c == "(" and cur is None and s.startswith("((", i):  # an arithmetic command
            i = arith_end(s, i)
        elif c == "#" and cur is None:
            j = s.find("\n", i)
            i = n if j < 0 else j
        elif c in " \t\r":
            flush()
            i += 1
        elif c == "\n":
            boundary()
            i += 1
            # Here-document bodies are the command's input: text, except what an
            # unquoted one expands, and a script when a shell reads it.
            for delim, strip, quoted, at in heredocs:
                start, early = i, False
                while True:
                    if i >= n:
                        raise Unclosed
                    j = s.find("\n", i)
                    j = n if j < 0 else j
                    ls, line, i = i, s[i:j], j + 1
                    key = line.lstrip("\t") if strip else line
                    if key == delim:
                        break
                    if inner and key.startswith(delim) and key[len(delim):].lstrip(" \t").startswith(")"):
                        # Inside $(, bash also ends the body at "EOF)" and goes on at the ).
                        i = ls + len(line) - len(key) + len(delim)
                        while s[i] in " \t":
                            i += 1
                        early = True
                        break
                text = s[start:ls]
                if not quoted:
                    expand(text)
                scripts.append((at, text))
                if early:
                    break
            heredocs = []
        elif c == ")" and inner and depth == 0:
            flush()
            if heredocs:
                raise Unclosed
            return out, i + 1
        elif c == "&" and s[i + 1:i + 2] == ">":  # &>FILE, &>>FILE: a redirection
            flush()
            i += 1
            while i < n and s[i] == ">":
                i += 1
            skip = True
        elif c in ";&|()":
            if inner:
                depth += {"(": 1, ")": -1}.get(c, 0)
            boundary()
            if c == "(":
                out.append(OPEN)
            elif c == ")":
                out.append(CLOSE)
            elif c == "|" and s[i + 1:i + 2] != "|" and s[i - 1:i] != "|":
                out.append(PIPE)
            elif c == "&" and s[i + 1:i + 2] != "&" and s[i - 1:i] not in ("&", "|"):
                out.append(BG)
            i += 1
        elif c in "<>":
            if cur is not None and "".join(cur).isdigit():
                cur = None  # 2>&1: the fd number is no word
            flush()
            j = i
            while j < n and s[j] in "<>&|-":
                j += 1
            op, i = s[i:j], j
            # <(...) and >(...) need nothing here: ( is a boundary, so the body
            # reads as the commands it is.
            if op.startswith("<<") and not op.startswith("<<<"):
                while i < n and s[i] in " \t":
                    i += 1
                delim, quoted, i = word_text(i)
                heredocs.append((delim, op.endswith("-"), quoted, len(out)))
            else:
                skip = True
        else:
            m = PLAIN_RUN.match(s, i)
            j = m.end() if m else i + 1
            add(s[i:j])
            i = j
    flush()
    if inner or heredocs:
        raise Unclosed
    return out, i


def segments(ws):
    """Each command's words with the index of its first word in ws, and the
    MARKS between them, in order."""
    cur, start = [], 0
    for k, w in enumerate(ws + [SEP]):
        if w == SEP or w in MARKS:
            if cur:
                yield cur, start
            cur, start = [], k + 1
            if w in MARKS:
                yield w
        else:
            cur.append(w)


def commands(ws):
    """Each command's words, with the index of its first word in ws."""
    return (x for x in segments(ws) if not isinstance(x, str))


def gh(args):
    if "--help" in args or "-h" in args:
        return "none"
    rest, i = [], 0
    while i < len(args):
        a = args[i]
        if a in ("-R", "--repo"):
            i += 2
            continue
        if a.startswith("--repo=") or (a.startswith("-R") and len(a) > 2):
            i += 1
            continue
        rest.append(a)
        i += 1
    # The words that are not options or an option's value.
    pos, i = [], 0
    while i < len(rest):
        a = rest[i]
        if a in VALUED:
            i += 2
            continue
        if not a.startswith("-"):
            pos.append(a)
        i += 1
    if pos[:1] == ["pr"] and len(pos) > 1 and pos[1] in ("create", "new"):
        labels, i = set(), 0
        while i < len(rest):
            a, v = rest[i], None
            if a in ("--label", "-l") and i + 1 < len(rest):
                v, i = rest[i + 1], i + 1
            elif a.startswith("--label="):
                v = a[len("--label="):]
            elif a.startswith("-l") and len(a) > 2 and not a.startswith("--"):
                v = a[2:]
            if v is not None:
                labels |= {x.strip().lower() for x in v.split(",")}
            i += 1
        return "create-labelled" if f"engine:{eng}" in labels else "create-unlabelled"
    if pos[:1] == ["api"] and len(pos) > 1:
        writes = any(
            re.match(r"(-[fF]|--field|--raw-field|--input)(=|$)|-[fF].", a) for a in rest
        ) or any(
            a in ("-X", "--method") and i + 1 < len(rest) and rest[i + 1].upper() == "POST"
            or a.upper() in ("-XPOST", "--METHOD=POST")
            for i, a in enumerate(rest)
        )
        if pos[1] == "graphql" and "createpullrequest" in " ".join(rest).lower():
            return "api-write"
        if re.search(r"(^|/)pulls/?$", pos[1].split("?")[0]) and writes:
            return "api-write"
    return "none"


def head(c):
    """The index of the word c runs, past the shell's grammar, VAR=value
    prefixes and wrappers (with their options and a duration); len(c) or a
    HEADS word when it runs none."""
    i, wrapped, lockfile = 0, False, False
    while i < len(c):
        w = c[i]
        if w in ("function", "coproc") and i + 2 < len(c) and (w == "function" or c[i + 2] == "{"):
            i += 2  # function NAME { / coproc NAME {: the name runs nothing
        elif w in RESERVED:
            i += 1
        elif re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", w) or os.path.basename(w) in WRAP:
            wrapped = wrapped or os.path.basename(w) in WRAP
            lockfile = lockfile or os.path.basename(w) == "flock"
            i += 1
        elif lockfile and not w.startswith("-"):
            lockfile = False  # flock FILE COMMAND: the file runs nothing
            i += 1
        elif wrapped and w.startswith("-"):
            i += 2 if w in WRAP_VALUED else 1
        elif wrapped and re.fullmatch(r"[0-9.]+[smhd]?", w):
            i += 1
        else:
            break
    return i


def shell_script(args):
    """For bash/sh ARGS: ("c", TEXT) for -c TEXT, ("stdin", None) when it reads
    a script on its input, else (None, None)."""
    for k, a in enumerate(args):
        if re.fullmatch(r"-[a-z]*c[a-z]*", a) and k + 1 < len(args):
            return "c", args[k + 1]
    # Its words past options (-o NAME, -euo NAME take a value): none means a
    # script on its input, from a pipe or a here-document.
    k = 0
    while k < len(args):
        a = args[k]
        if a[:1] not in "-+":
            return None, None
        k += 2 if a[-1:] in "oO" else 1
    return "stdin", None


FLOCK_VALUED = {"-w", "--wait", "--timeout", "-E", "--conflict-exit-code"}


def flock_script(c):
    """The script of flock [OPTIONS] FILE -c TEXT, when flock is a wrapper in
    front of the command (flock runs TEXT with sh -c), else None. Only the -c
    right after the lock file is flock's: a later one is the command's own
    (git -c KEY=VALUE)."""
    i = head(c)
    for k in range(min(i, len(c))):
        if os.path.basename(c[k]) != "flock":
            continue
        j = k + 1
        while j < len(c) and c[j].startswith("-") and c[j] not in ("-c", "--command") and not c[j].startswith("--command="):
            j += 2 if c[j] in FLOCK_VALUED else 1
        j += 1  # the lock file
        if j < len(c) and c[j] in ("-c", "--command") and j + 1 < len(c):
            return c[j + 1]
        if j < len(c) and c[j].startswith("--command="):
            return c[j].partition("=")[2]
        return None
    return None


def classify_words(ws, depth):
    verdicts = []
    for c, at in commands(ws):
        t = flock_script(c)
        if t is not None:
            verdicts.append((classify(t, depth + 1) if depth < 4 else "unreadable", at))
            continue
        i = head(c)
        if i >= len(c) or c[i] in HEADS:
            continue
        word, args, v = os.path.basename(c[i]), c[i + 1:], "none"
        if word == "gh":
            v = gh(args)
        elif depth < 4 and word in SHELLS:
            how, text = shell_script(args)
            if how == "c":
                v = classify(text, depth + 1)
            elif how == "stdin":
                v = "stdin"
        elif depth < 4 and word == "eval":
            v = classify(" ".join(args), depth + 1)
        verdicts.append((v, at))
    return verdicts


def classify(s, depth=0):
    """The worst verdict of s's commands; unreadable when the scan cannot
    finish and the text names a PR being opened (the next corner fails closed)."""
    subs, scripts = [], []
    try:
        ws, _ = scan(s, 0, False, subs, scripts)
    except (Unclosed, RecursionError):
        return "unreadable" if NAMES_PR.search(s) else "none"
    found = classify_words(ws, depth)
    for _, w in subs:
        found += classify_words(w, depth)
    verdicts = []
    for v, at in found:
        if v == "stdin":
            # A shell reading its input runs a here-document given to it, or
            # what a pipe sends, which the gate cannot see.
            bodies = [t for k, t in scripts if at <= k] if depth < 4 else []
            v = max([classify(t, depth + 1) for t in bodies[:1]], key=RANK.get, default="none")
            if not bodies and NAMES_PR.search(s):
                v = "unreadable"
        verdicts.append(v)
    return max(verdicts, key=RANK.get, default="none")


# git's options before its subcommand that take the next word (git(1)).
GIT_VALUED = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix",
              "--config-env", "--shallow-file", "--attr-source"}
# Variables that point git at another repository or other config, so another hooks path.
GIT_ENV = {"GIT_DIR", "GIT_WORK_TREE", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT"}
NAMES_PUSH = re.compile(r"\bgit\b.*\bpush\b", re.S)
NAMES_MOVE = re.compile(r"\bgit\b.*\b(checkout|switch)\b.*(?:\s|^)(?:-[A-Za-z]*[BC]|--f)", re.S)
# Shapes whose cd the walk cannot place, denied beside a push rather than modelled.
UNPLACED = {
    "bg": "a command runs in the background (&) beside a cd, so the folder the push runs in cannot be told",
    "wrapped": "a cd runs under a wrapper, coproc or CDPATH, so the folder the push runs in cannot be told",
    "compound": "a cd runs inside { }, if, while, until, for or case's body, so the folder the push runs in cannot be told",
}
# Every folder a cd, pushd, popd or git -C in the command reaches, however the
# shell scopes it, and the call's own. The hook denies the call when one is
# another linked worktree and guards each main checkout among them, so a push
# the walk places wrongly (a cd later in a piped group, one that did not run)
# still runs where the guard is, or is refused, or fails outside any repo.
REACH = set()
ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*")


def resolve(cur, d):
    """The folder cd D (or git -C D) moves to from cur; None when it cannot be told."""
    if cur is None or SUB in d or "$" in d or d == "-":
        return None
    if d == "~" or d.startswith("~/"):
        d = os.path.expanduser(d)
    elif d.startswith("~"):
        return None
    return os.path.normpath(os.path.join(cur, d))


def git_push(args, cur, env):
    """[(folder, why)] when git ARGS is a push, else []: the folder it runs in
    (None when unknown) and why it may not run (None when it may)."""
    d, why, k = cur, None, 0
    if env & GIT_ENV:
        why = "it sets " + "/".join(sorted(env & GIT_ENV)) + ", which can point git past the push guard"
    while k < len(args):
        a = args[k]
        key, _, val = a.partition("=")
        if key in GIT_VALUED and not _:
            val = args[k + 1] if k + 1 < len(args) else ""
            k += 2
        else:
            k += 1
        if key == "-C" and val:
            d = resolve(d, val)
        elif key in ("-c", "--config-env") and val.lower().startswith("core.hookspath"):
            why = "-c core.hooksPath sets the hooks path, so the push guard would not run"
        elif key in ("--git-dir", "--work-tree"):
            why = key + " points git at another repository, past the push guard"
        elif not a.startswith("-"):
            if "$" in a or SUB in a:  # git $OPTS push: the subcommand cannot be told
                return [(d, "a variable or substitution stands before git's subcommand")] if "push" in args[k:] else []
            if a != "push":
                return []
            break
    else:
        return []
    for a in args[k:]:
        if a == "--":
            break
        if len(a) > len("--no-ver") and "--no-verify".startswith(a):
            why = "--no-verify skips the push guard"
    if d:
        REACH.add(d)
    return [(d, why)]


# Each subcommand's long options as git 2.43 lists them (--git-completion-helper-all):
# parse-options takes any prefix that names one of them alone (--force-c is --force-create).
GIT_LONG = {
    "switch": ("--create", "--force-create", "--guess", "--discard-changes", "--quiet",
               "--recurse-submodules", "--progress", "--merge", "--conflict", "--detach", "--track",
               "--force", "--orphan", "--overwrite-ignore", "--ignore-other-worktrees"),
    "checkout": ("--guess", "--overlay", "--quiet", "--recurse-submodules", "--progress", "--merge",
                 "--conflict", "--detach", "--track", "--force", "--orphan", "--overwrite-ignore",
                 "--ignore-other-worktrees", "--ours", "--theirs", "--patch",
                 "--ignore-skip-worktree-bits", "--pathspec-from-file", "--pathspec-file-nul"),
}
# A word that may force-create: a short bundle holding B or C, or a --f... long option.
FORCE_ARG = re.compile(r"-[A-Za-z]*[BC]|--f")
# Why a call that may move a branch cannot be read; each one refuses it, as the push guard
# refuses a push it cannot read.
UNREAD = {
    "branch": "the branch name is a variable, a substitution or xargs' to fill in",
    "sub": "git's subcommand is a variable or a substitution",
    "cmd": "the command's name is a variable or a substitution",
    "text": "the command could not be read (an unclosed quote, substitution or here-document)",
    "pipe": "a shell reads its script from a pipe, which the guard cannot see",
}


def git_long(sub, key):
    """KEY as git reads it for SUB: the option it names, or abbreviates alone; else KEY."""
    opts = GIT_LONG[sub]
    if key in opts:
        return key
    hits = [o for o in opts if o.startswith(key)] if len(key) > 2 else []
    return hits[0] if len(hits) == 1 else key


# Set when any command the walk reads, at any depth, runs under xargs: xargs fills in the
# names of what it runs, whatever its -I placeholder, so no branch move in the line is read.
XARGS = [False]


def xargs_unread(moves):
    """MOVES as unreadable when the walk met xargs as a command (directly, or around
    sh -c, flock -c or find -exec)."""
    if moves and XARGS[0]:
        return [(d, None, UNREAD["branch"]) for d, _, _ in moves]
    return moves


def may_move(words):
    """Whether WORDS (git's arguments) name checkout or switch with a force-create word."""
    return bool({"checkout", "switch"} & set(words)) and any(FORCE_ARG.match(w) for w in words)


def git_branch_move(args, cur):
    """[(folder, branch, why)] when git ARGS is checkout -B or switch -C/--force-create, else
    []: why says the move cannot be read. (git 2.43 refuses `branch -f`, -M and -C on a branch
    another worktree holds by itself.)"""
    d, k = cur, 0
    while k < len(args):
        a = args[k]
        key, sep, val = a.partition("=")
        if key in GIT_VALUED and not sep:
            val = args[k + 1] if k + 1 < len(args) else ""
            k += 2
        else:
            k += 1
        if key == "-C" and val:
            d = resolve(d, val)
        elif not a.startswith("-"):
            if ("$" in a or SUB in a) and may_move(args[k:]):
                return [(d, None, UNREAD["sub"])]
            sub, rest = a, args[k:]
            break
    else:
        return []
    if sub not in GIT_LONG:
        return []
    # git checkout -B NAME and git switch -C NAME; parse-options also takes the letter inside a
    # bundle (-qB NAME, -fBNAME) and the long --force-create[=NAME], abbreviated or not.
    force, valued, long_force = ("B", "bU", None) if sub == "checkout" else ("C", "c", "--force-create")
    long_valued = ({"--orphan", "--conflict", "--pathspec-from-file"} if sub == "checkout"
                   else {"--create", "--orphan", "--conflict"})
    forced, branch, i = False, None, 0
    while i < len(rest) and not forced:
        a, nxt = rest[i], (rest[i + 1] if i + 1 < len(rest) else None)
        if a == "--":
            break
        if a.startswith("--"):
            key, sep, val = a.partition("=")
            key = git_long(sub, key)
            if key == long_force:
                forced, branch = True, val if sep else nxt
            i += 2 if (key in long_valued and not sep) else 1
            continue
        if a.startswith("-") and len(a) > 1:
            used = False
            for j, ch in enumerate(a[1:], 1):
                if ch == force:
                    forced, branch = True, a[j + 1:] or nxt
                    break
                if ch in valued:  # its value is the bundle's rest, else the next word
                    used = j + 1 == len(a)
                    break
            i += 2 if used else 1
            continue
        i += 1
    if not forced:
        return []
    # No name: xargs appends it, so the guard cannot see it ({} is xargs -I's).
    if not branch or branch == "{}" or "$" in branch or SUB in branch:
        return [(d, None, UNREAD["branch"])]
    return [(d, branch, None)]


def walk_git(s, cwd, kind="push", depth=0):
    """Walk shell command s from cwd, collecting git push or branch-move ops."""
    subs, scripts = [], []
    try:
        ws, _ = scan(s, 0, False, subs, scripts)
    except (Unclosed, RecursionError):
        if kind == "push" and NAMES_PUSH.search(s):
            return [(None, "the command could not be read (an unclosed quote, substitution or here-document)")]
        if kind != "push" and NAMES_MOVE.search(s):
            return [(None, None, UNREAD["text"])]
        return []
    found, todo, seen = [], list(subs), set()  # seen: shapes from UNPLACED, and "cd"
    UNKNOWN_CMD = "the command's name is a variable or a substitution, so it cannot be told whether it runs git push"

    def walk(ws, cur, top):
        saved, dirs = [], []  # cur at each open subshell; pushd's stack
        items = list(segments(ws))
        for n, item in enumerate(items):
            if item == OPEN:
                saved.append(cur)
                continue
            if item == CLOSE:
                cur = saved.pop() if saved else cur
                continue
            if item == PIPE:
                continue
            if item == BG:
                seen.add("bg")
                continue
            c, at = item
            if kind != "push" and any(os.path.basename(w) == "xargs" for w in c[: head(c)]):
                XARGS[0] = True  # the words ahead of what runs: parsed, so "xargs" and x\args too
            t = flock_script(c)
            if t is not None:  # flock ... -c TEXT: a shell runs TEXT where flock runs
                if depth < 4:
                    found.extend(walk_git(t, cur, kind, depth + 1))
                elif kind == "push":
                    found.append((cur, "the command nests too deep to read"))
                continue
            # A command on either side of a pipe runs in a subshell: its cd ends with it.
            piped = (n > 0 and items[n - 1] == PIPE) or (n + 1 < len(items) and items[n + 1] == PIPE)
            if top:  # the substitutions in this command's words run first, where it runs
                while todo and todo[0][0] <= at + len(c):
                    walk(todo.pop(0)[1], cur, False)
            i = head(c)
            if i >= len(c) or c[i] in HEADS:
                continue
            word, args = os.path.basename(c[i]), c[i + 1:]
            to = cur
            if "$" in c[i] or SUB in c[i]:
                if kind == "push" and "push" in args and "git" in c[i].lower():
                    found.append((cur, UNKNOWN_CMD))
                elif kind != "push" and may_move(args) and "git" in c[i].lower():
                    found.append((cur, None, UNREAD["cmd"]))
            elif word in ("cd", "pushd", "popd") and ({os.path.basename(w) for w in c[:i] if not ASSIGN.fullmatch(w)} & (WRAP - {"command", "builtin"}) or "coproc" in c[:i]):
                seen.add("wrapped")  # timeout cd X, coproc cd X: never the shell's own folder
                REACH.update(d for d in [resolve(cur, a) for a in args if not a.startswith("-")][:1] if d)
            elif word in ("cd", "pushd", "popd") and set(c[:i]) & RESERVED:
                seen.add("compound")  # { cd X; } | cat, while ...; do cd X; done | ...
                REACH.update(d for d in [resolve(cur, a) for a in args if not a.startswith("-")][:1] if d)
            elif word in ("cd", "pushd") and any(w.startswith("CDPATH=") for w in c[:i]):
                seen.add("wrapped")  # CDPATH=X cd Y: the folder is CDPATH's to pick
            elif word in ("cd", "pushd"):
                seen.add("cd")
                rest = [a for a in args if a == "-" or not a.startswith("-")]
                to = resolve(cur, rest[0]) if rest else (None if word == "pushd" else os.path.expanduser("~") if cur is not None else None)
                if word == "pushd" and not piped:
                    dirs.append(cur)
            elif word == "popd":
                seen.add("cd")
                to = dirs.pop() if dirs else None
            elif word == "git":
                if kind == "push":
                    env = {w.partition("=")[0] for w in c[:i] if ASSIGN.fullmatch(w)}
                    moved = any(w in ("-C", "-D", "--chdir") or w.startswith("--chdir=") for w in c[:i])
                    for d, why in git_push(args, cur, env):
                        # env -C DIR / sudo -D DIR git push: the wrapper moves git's folder.
                        found.append((d, why or ("a wrapper (env -C, sudo -D) moves git's folder past the push guard" if moved else None)))
                else:
                    found.extend(git_branch_move(args, cur))
            elif word == "find":
                # find ... -exec git ... \; runs git in each place it finds (-execdir: there).
                for k, a in enumerate(args):
                    if a in ("-exec", "-execdir", "-ok", "-okdir") and k + 1 < len(args) and os.path.basename(args[k + 1]) == "git":
                        tail = args[k + 2:]
                        end = next((j for j, t in enumerate(tail) if t in (";", "+")), len(tail))
                        d = cur if a in ("-exec", "-ok") else None
                        if kind == "push":
                            found.extend(git_push(tail[:end], d, set()))
                        else:
                            found.extend(git_branch_move(tail[:end], d))
            elif depth < 4 and word in SHELLS:
                how, text = shell_script(args)
                if how == "c":
                    found.extend(walk_git(text, cur, kind, depth + 1))
                elif how == "stdin":
                    bodies = [t for k, t in scripts if at <= k]
                    if bodies:
                        found.extend(walk_git(bodies[0], cur, kind, depth + 1))
                    elif kind == "push" and NAMES_PUSH.search(s):
                        found.append((cur, "a shell reads its script from a pipe, which the push guard cannot see"))
                    elif kind != "push" and NAMES_MOVE.search(s):
                        found.append((cur, None, UNREAD["pipe"]))
            elif depth < 4 and word == "eval":
                if kind == "push" and any(a in ("cd", "pushd", "popd") for a in args) and NAMES_PUSH.search(s):
                    found.append((cur, "eval runs a cd, whose folder the push guard cannot follow"))
                found.extend(walk_git(" ".join(args), cur, kind, depth + 1))
            if to and to != cur:
                REACH.add(to)
            if not piped:
                cur = to
        while top and todo:
            walk(todo.pop(0)[1], cur, False)

    walk(ws, cwd, True)
    if found and kind == "push":
        # A function body's cd is a cd in { } (compound) or in ( ) (scoped).
        for shape in ("wrapped", "compound") + (("bg",) if "cd" in seen else ()):
            if shape in seen:
                found.insert(0, (cwd, UNPLACED[shape]))
    return found


if mode == "branch-move":
    found = xargs_unread(walk_git(cmd, arg, kind="branch-move"))
    print(json.dumps([{"dir": d, "branch": b, "why": w} for d, b, w in found]))
elif mode == "push":
    found = walk_git(cmd, arg, kind="push")
    out = [{"dir": d, "why": w} for d, w in found]
    if found:  # the call's own folder and every folder it reaches, guarded where a worktree
        out += [{"dir": d, "why": None, "extra": True} for d in sorted(REACH | {arg}) if d not in {f for f, _ in found}]
    print(json.dumps(out))
else:
    print(classify(cmd))
PY
}

# pr_gate ENGINE COMMAND: the reason to deny COMMAND, or nothing when it may run.
pr_gate() {
  local verdict out
  verdict=$(pr_classify "$1" "$2") || verdict=unreadable
  case $verdict in
    none) return 0 ;;
    api-write) echo "open the PR with gh pr create --label engine:$1, so the fleet can count it (klepsydra#618)" ;;
    create-unlabelled) echo "label the PR with the engine that wrote it: add --label engine:$1 to gh pr create (klepsydra#618)" ;;
    create-labelled)
      # The queue as it is now: two workers a minute apart see each other's PRs.
      out=$(FLEET_REVIEW_CAP_TTL=0 FLEET_REVIEW_CAP_TIMEOUT=6 timeout 8 "${KLEPSYDRA_FLEET_CMD:-$HOME/.local/bin/fleet}" prs --cap 2>&1) && return 0
      out=$(grep -E '^(error: )?refused:' <<<"$out" | head -n 1 | sed 's/^error: //; s/\.$//')
      echo "${out:-refused: the review queue could not be checked (fleet prs --cap), so no free-engine PR opens}. Stop here: push the branch, leave the PR unopened, and report that the review cap held it (klepsydra#618)." ;;
    *) echo "this command could not be read for the review cap (an unclosed quote, substitution or here-document, or no python3), so it does not run; open the PR with gh pr create as a command of its own (klepsydra#618)" ;;
  esac
}

# pr_payload_command PAYLOAD: the shell command an agy or Copilot pre-tool payload runs.
pr_payload_command() {
  jq -r '
    (.toolInput // .tool_input // .toolCall.args // .toolArgs // {})
    | if type == "string" then (fromjson? // {}) else . end
    | if type == "object" then (.CommandLine // .command // "") else "" end
    | if type == "string" then . else "" end' <<<"$1" 2>/dev/null
}

# pr_maybe PAYLOAD: whether the payload could open a PR at all (no process spawned).
pr_maybe() {
  [[ $1 == *gh* && ( $1 == *pr* || $1 == *pulls* || $1 == *[Pp]ull[Rr]equest* ) ]]
}

# pr_decision ENGINE REASON: the deny decision in the engine's own shape.
pr_decision() {
  if command -v jq >/dev/null 2>&1; then
    if [[ $1 == agy ]]; then jq -cn --arg r "$2" '{decision: "deny", reason: $r}'
    else jq -cn --arg r "$2" '{permissionDecision: "deny", permissionDecisionReason: $r}'; fi
  elif [[ $1 == agy ]]; then
    printf '{"decision":"deny","reason":"%s"}\n' "${2//[\"\\]/ }"
  else
    printf '{"permissionDecision":"deny","permissionDecisionReason":"%s"}\n' "${2//[\"\\]/ }"
  fi
}

# pr_payload_cwd PAYLOAD: the folder the payload's command runs in (or $PWD).
pr_payload_cwd() {
  local cwd
  cwd=$(jq -r 'def p: if type == "string" then ((fromjson? | strings) // .) else empty end;
    [((.toolInput // .tool_input // .toolCall.args // .toolArgs // {}) | if type == "string" then (fromjson? // {}) else . end
      | objects | (.Cwd, .cwd)), .cwd, .workingDirectory, (.workspacePaths[0]?)]
    | map(p | select(. != "")) | first // ""' <<<"$1" 2>/dev/null)
  [[ -n $cwd && -d $cwd ]] || cwd=$PWD
  printf '%s\n' "$cwd"
}

# branch_move_guard PAYLOAD: refuse git checkout -B and git switch -C on a branch that
# another worktree has checked out. Git 2.44+ refuses these itself unless
# --ignore-other-worktrees; older git (WSL 2.43) does not. git branch -f, -M and -C it
# refuses on such a branch already.
branch_move_guard() {
  [[ $1 == *checkout* || $1 == *switch* ]] || return 0
  # A call that may force-create (a -B or -C letter, a --f... option) and cannot be read is
  # refused, as the push guard refuses a push it cannot read.
  local force_re='(^|[^[:alnum:]-])-[[:alnum:]]*[BC]|--f'
  command -v jq >/dev/null 2>&1 || {
    [[ $1 =~ $force_re ]] && echo "refused: jq is not installed, so the branch-move guard cannot read this command, which holds ${BASH_REMATCH[0]@Q} (klepsydra#679)"
    return 0
  }
  local cmd cwd list dir branch why cur_top other_wt main_wt main_branch wt line advice gd held f
  cmd=$(pr_payload_command "$1")
  [[ $cmd == *checkout* || $cmd == *switch* ]] || return 0
  cwd=$(pr_payload_cwd "$1")
  if ! list=$(pr_scan branch-move "$cwd" 3<<<"$cmd" 2>/dev/null) || ! jq -e 'type == "array"' >/dev/null 2>&1 <<<"$list"; then
    [[ $cmd =~ $force_re ]] && echo "refused: this command, which holds ${BASH_REMATCH[0]@Q}, could not be read for the branch-move guard (no python3?), so it does not run (klepsydra#679)"
    return 0
  fi
  while IFS= read -r -d '' dir && IFS= read -r -d '' branch && IFS= read -r -d '' why; do
    # The walk could not place the folder git runs in (cd "$WT", git -C "$WT"): unreadable too.
    [[ -n $why || -n $dir ]] || why="the folder git runs in is a variable or a substitution"
    if [[ -n $why ]]; then
      echo "refused: $why, so it does not run (klepsydra#679). Name the branch and folder in the command itself, or work detached (git checkout --detach origin/<branch>)."
      return 0
    fi
    # A folder that is no worktree yet (made earlier in the same command, or a find -exec {})
    # cannot be checked against the worktrees that hold the branch.
    if ! cur_top=$(git -C "$dir" rev-parse --show-toplevel 2>/dev/null) || [[ -z $cur_top ]]; then
      echo "refused: the folder git runs in ($dir) is not a git worktree yet, so it cannot be told whether another worktree has the branch checked out, and it does not run (klepsydra#679). Run the move as its own command once the folder exists."
      return 0
    fi
    other_wt="" wt="" main_wt="" main_branch=""
    while IFS= read -r line; do
      case $line in
        worktree\ *) wt=${line#worktree }; [[ -n $main_wt ]] || main_wt=$wt ;;
        branch\ refs/heads/*)
          [[ $wt == "$main_wt" ]] && main_branch=${line#branch refs/heads/}
          if [[ ${line#branch refs/heads/} == "$branch" && $wt != "$cur_top" ]]; then
            other_wt=$wt
            break
          fi ;;
        detached)
          # A rebase or bisect stopped mid-way still holds its branch, though git lists it detached.
          if [[ $wt != "$cur_top" ]] && gd=$(git -C "$wt" rev-parse --absolute-git-dir 2>/dev/null); then
            held=""
            for f in rebase-merge/head-name rebase-apply/head-name; do
              [[ -f $gd/$f ]] && held=$(<"$gd/$f") && break
            done
            [[ -z $held && -f $gd/BISECT_START ]] && held=refs/heads/$(<"$gd/BISECT_START")
            if [[ $held == "refs/heads/$branch" ]]; then
              other_wt=$wt
              break
            fi
          fi ;;
        "") wt="" ;;
      esac
    done < <(git -C "$dir" worktree list --porcelain 2>/dev/null)
    if [[ -n $other_wt ]]; then
      # The main checkout's branch and the default branch change only by PR: no push advice.
      if [[ $branch == "$main_branch" || $(git -C "$dir" symbolic-ref -q --short refs/remotes/origin/HEAD 2>/dev/null) == "origin/$branch" ]]; then
        advice="Work detached (git checkout --detach origin/$branch); '$branch' changes only by pull request."
      else
        advice="Work detached (git checkout --detach origin/$branch) and push with git push --force-with-lease origin HEAD:$branch."
      fi
      echo "refused: branch '$branch' is checked out in another worktree ($other_wt), so moving it would strand that worktree's index (klepsydra#679). $advice"
      return 0
    fi
  done < <(jq -j '.[] | (.dir // ""), "\u0000", (.branch // ""), "\u0000", (.why // ""), "\u0000"' <<<"$list")
}

# push_guard_ensure PAYLOAD: before a call that runs git push, the pre-push
# guard (`fleet push-guard install`) is on in each worktree a push
# runs in, so a worker never has to remember it and a branch in review refuses
# its push. The folder is the call's own (agy's Cwd, Copilot's cwd) moved by
# each cd, pushd and git -C before the push, read as bash splits the command
# (pr_scan push): agy pushes as `cd WORKTREE && git push` from a folder that is
# no repo. Prints the reason to deny when the guard cannot be on there, or the
# push would get round it; a call that names no push costs no process.
push_guard_ensure() {
  [[ $1 == *push* ]] || return 0
  command -v jq >/dev/null 2>&1 || { echo "jq is not installed, so the push guard cannot read where this call runs (klepsydra#596)"; return 0; }
  local cmd cwd list why dir extra top gd linked out fleet=${KLEPSYDRA_FLEET_CMD:-$HOME/.local/bin/fleet}
  local -A seen=() pushed=() mains=()
  cmd=$(pr_payload_command "$1")
  [[ $cmd == *push* ]] || return 0
  # agy names the folder in the call's own args (Cwd, at times JSON-quoted),
  # Copilot and Claude-shaped payloads at the top.
  cwd=$(pr_payload_cwd "$1")
  if ! list=$(pr_scan push "$cwd" 3<<<"$cmd" 2>/dev/null) || ! jq -e 'type == "array"' >/dev/null 2>&1 <<<"$list"; then
    echo "this command could not be read for the push guard (no python3?), so it does not run (klepsydra#596)"
    return 0
  fi
  # Each push's own folder first: a linked worktree, where the guard goes once
  # nothing denies the call. Then every other folder the call reaches (extra):
  # another linked worktree denies the call, so the guard never lands in a
  # worktree the worker does not push from (a reviewer's); a main checkout gets
  # the guard too, as a net for a push the walk placed wrongly (pushes to main
  # go by PR, reviewers work in their own worktrees, and a worktree made from
  # it skips an inherited guard); a folder that is no repo is passed over.
  while IFS= read -r -d '' why && IFS= read -r -d '' dir && IFS= read -r -d '' extra; do
    [[ -z $why ]] || { echo "this git push does not run: $why; push with plain git push from the worktree (klepsydra#596)"; return 0; }
    [[ -n $dir ]] || { echo "the folder this git push runs in cannot be told before it runs (a variable, a substitution or cd -), so it does not run; cd to the worktree by its path, then push (klepsydra#596)"; return 0; }
    [[ -z ${seen[$dir]:-} ]] || continue
    seen[$dir]=1
    linked="" gd=""
    if top=$(git -C "$dir" rev-parse --show-toplevel 2>/dev/null) &&
       gd=$(git -C "$top" rev-parse --absolute-git-dir 2>/dev/null) &&
       [[ $gd != "$(git -C "$top" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" ]]; then
      linked=1
    fi
    if [[ -n $extra ]]; then
      [[ -n $linked && -z ${pushed[$top]:-} ]] &&
        { echo "this call reaches the worktree $top as well as the one it pushes from, so it does not run (the push guard stays out of worktrees a worker does not push from); push as a command of its own (klepsydra#596)"; return 0; }
      [[ -z $linked && -n $top && -n $gd ]] && mains[$top]=$gd
      continue
    fi
    [[ -n $linked ]] ||
      { echo "this git push runs in $dir, which is not a linked git worktree (a repo's main checkout, or no repo yet), so the push guard is not turned on there and the push does not run; push from your own worktree (klepsydra#596)"; return 0; }
    pushed[$top]=$gd
  done < <(jq -j '.[] | (.why // ""), "\u0000", (.dir // ""), "\u0000", (if .extra then "1" else "" end), "\u0000"' <<<"$list")
  # Nothing denied it: the guard goes on where each push runs, and on each
  # main checkout the call reaches.
  for top in "${!mains[@]}"; do [[ -n ${pushed[$top]:-} ]] || pushed[$top]=${mains[$top]}; done
  for top in "${!pushed[@]}"; do
    [[ $(git -C "$top" config --worktree --get core.hooksPath 2>/dev/null) == "${pushed[$top]}/fleet-hooks" ]] && continue
    out=$(timeout 10 "$fleet" push-guard install "$top" 2>&1) ||
      { echo "the push guard could not be turned on in $top ($(head -c 200 <<<"$out" | tr '\n' ' ')), so no push runs from there; report it (klepsydra#596)"; return 0; }
  done
}

# pr_gate_payload ENGINE PAYLOAD: the reason to deny the payload's call, or nothing.
pr_gate_payload() {
  local why
  if [[ $2 == *checkout* || $2 == *switch* || $2 == *branch* ]]; then
    why=$(branch_move_guard "$2")
    [[ -z $why ]] || { echo "$why"; return 0; }
  fi
  if [[ $2 == *push* ]]; then
    why=$(push_guard_ensure "$2")
    [[ -z $why ]] || { echo "$why"; return 0; }
  fi
  pr_maybe "$2" || return 0
  if ! command -v jq >/dev/null 2>&1; then
    # No jq, no reading the payload: a call that names a PR is held.
    [[ $2 =~ gh.*pr.*(create|new)|pulls|[Pp]ull[Rr]equest ]] &&
      echo "jq is not installed, so the review cap cannot read this call (klepsydra#618)"
    return 0
  fi
  local cmd
  cmd=$(pr_payload_command "$2")
  # A call with no shell command (an edit, a read) opens no PR.
  [[ -n $cmd ]] || return 0
  pr_gate "$1" "$cmd"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  engine=${1:-}
  [[ $engine == agy || $engine == copilot ]] || exit 0
  payload=$(cat)
  why=$(pr_gate_payload "$engine" "$payload")
  [[ -z $why ]] || pr_decision "$engine" "$why"
  exit 0
fi
