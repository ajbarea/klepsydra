#!/usr/bin/env bash
# klepsydra-pr-gate.sh: the review cap (klepsydra#618) at the moment a free
# engine opens a PR, whoever started the engine. A shell command that opens one
# (gh pr create|new, a gh api write to a repo's /pulls, the createPullRequest
# mutation) is denied while FLEET_REVIEW_CAP of the free engines' PRs wait for
# review or the queue cannot be counted (`fleet prs --cap`, read fresh), and
# when its --label values do not name engine:<this engine>.
#   klepsydra-pr-gate.sh ENGINE < PAYLOAD   Copilot CLI's preToolUse hook: prints
#                                           the engine's deny decision, or nothing
# klepsydra-engine.sh sources it for agy, whose PreToolUse hook feeds the card too.
# Before a call that may run git push it also turns on the pre-push guard in the
# call's worktree (push_guard_ensure, klepsydra#596).

# What a shell command does about PRs, read as bash splits it: api-write,
# create-unlabelled, create-labelled or none, the worst of its commands, on any
# line, inside $(...), backticks, bash -c, sh -c and eval, past the shell's
# grammar (if, {, !, ...), env prefixes, wrappers (command, env, sudo, nice,
# timeout, ...) and a path to gh; comments and here-document bodies are text.
pr_classify() { # ENGINE COMMAND
  # The command goes on fd 3, not argv: one argument holds at most 128 KiB.
  python3 -I - "$1" 3<<<"$2" <<'PY'
import os, re, sys

eng = sys.argv[1]
with os.fdopen(3) as f:
    cmd = f.read()[:-1]  # the here-string's own newline
SEP = "\x00"  # a command boundary: newline ; & | ( ) and their doubles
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
               "--timeout", "--conflict-exit-code", "--replace", "--delimiter", "--max-procs"}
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


def scan(s, i=0, inner=False, subs=None, scripts=None):
    """The words of s from i as bash splits them, SEP between commands; every
    $(...) and `...` body goes to subs as its own word list
    (bash runs those too); every here-document body goes to scripts with the
    word count before it, so a shell that reads it can be read too. Comments,
    arithmetic and redirections with their targets are dropped. inner: a $( body, which ends
    at its closing ). Returns (words, index past the end)."""
    subs = [] if subs is None else subs
    scripts = [] if scripts is None else scripts
    out, n, cur, skip, heredocs, depth = [], len(s), None, False, [], 0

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
        words, j = scan(s, i, True, subs, scripts)
        subs.append(words)
        return j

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
                words, k = scan(text, k + 2, True, subs)
                subs.append(words)
            elif text[k] == "`":
                j = text.find("`", k + 1)
                if j < 0:
                    raise Unclosed
                subs.append(scan(text[k + 1:j], 0, False, subs)[0])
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
                    buf.append("_")
                elif s.startswith("$(", i):
                    i = body(i + 2)
                    buf.append("_")
                elif s[i] == "`":
                    j = s.find("`", i + 1)
                    if j < 0:
                        raise Unclosed
                    subs.append(scan(s[i + 1:j], 0, False, subs)[0])
                    i = j + 1
                    buf.append("_")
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
            add("_")
        elif s.startswith("$(", i):
            i = body(i + 2)
            add("_")
        elif c == "`":
            j = s.find("`", i + 1)
            if j < 0:
                raise Unclosed
            subs.append(scan(s[i + 1:j], 0, False, subs)[0])
            i = j + 1
            add("_")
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
        elif c in ";&|()":
            if inner:
                depth += {"(": 1, ")": -1}.get(c, 0)
            boundary()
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


def commands(ws):
    """Each command's words, with the index of its first word in ws."""
    cur, start = [], 0
    for k, w in enumerate(ws + [SEP]):
        if w == SEP:
            if cur:
                yield cur, start
            cur, start = [], k + 1
        else:
            cur.append(w)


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


def classify_words(ws, depth):
    verdicts = []
    for c, at in commands(ws):
        # Past the shell's grammar, VAR=value prefixes and wrappers (with their
        # options and a duration).
        i, wrapped, lockfile = 0, False, False
        while i < len(c):
            w = c[i]
            if w in ("function", "coproc") and i + 2 < len(c) and (w == "function" or c[i + 2] == "{"):
                i += 2  # function NAME { / coproc NAME {: the name runs nothing
            elif w in RESERVED:
                i += 1
            elif re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", w) or w in WRAP:
                wrapped = wrapped or w in WRAP
                lockfile = lockfile or w == "flock"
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
        if i >= len(c) or c[i] in HEADS:
            continue
        word, args, v = os.path.basename(c[i]), c[i + 1:], "none"
        if word == "gh":
            v = gh(args)
        elif depth < 4 and word in SHELLS:
            for k, a in enumerate(args):
                if re.fullmatch(r"-[a-z]*c[a-z]*", a) and k + 1 < len(args):
                    v = classify(args[k + 1], depth + 1)
                    break
            else:
                # Its words past options (-o NAME, -euo NAME take a value): none
                # means a script on its input, from a pipe or a here-document.
                k, named = 0, False
                while k < len(args) and not named:
                    a = args[k]
                    if a[:1] in "-+":
                        k += 2 if a[-1:] in "oO" else 1
                    else:
                        named = True
                if not named:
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
    for w in subs:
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

# git, any global options (-C DIR, -c K=V, --flag), then the push subcommand.
PUSH_RE='(^|[;&|(`[:space:]])git([[:space:]]+-[^[:space:]]+([[:space:]]+[^-[:space:]][^[:space:]]*)?)*[[:space:]]+push([[:space:];&|)]|$)'
# push_guard_ensure PAYLOAD: before a call that may run git push, the pre-push
# guard (klepsydra#596, `fleet push-guard install`) is on in the worktree the
# call runs in, so a worker never has to remember it and a branch in review
# refuses its push. Prints the reason to deny when it cannot be turned on there;
# a call that names no push costs nothing.
push_guard_ensure() {
  [[ $1 == *git* && $1 == *push* ]] || return 0
  command -v jq >/dev/null 2>&1 || { echo "jq is not installed, so the push guard cannot read where this call runs (klepsydra#596)"; return 0; }
  local cmd cwd out
  # Only a shell command that runs git push (git, its options, then push): an
  # edit's text, git stash push or a commit message that says push do not.
  cmd=$(pr_payload_command "$1")
  [[ $cmd =~ $PUSH_RE ]] || return 0
  # Where it runs: agy names it in the call's own args (Cwd, at times
  # JSON-quoted), Copilot and Claude-shaped payloads at the top.
  cwd=$(jq -r 'def p: if type == "string" then ((fromjson? | strings) // .) else empty end;
    [((.toolCall.args // .toolInput // .tool_input // .toolArgs // {}) | if type == "string" then (fromjson? // {}) else . end
      | objects | (.Cwd, .cwd)), .cwd, .workingDirectory, (.workspacePaths[0]?)]
    | map(p | select(. != "")) | first // ""' <<<"$1" 2>/dev/null)
  [[ -n $cwd && -d $cwd ]] || cwd=$PWD
  git -C "$cwd" rev-parse --git-dir >/dev/null 2>&1 || return 0
  [[ $(git -C "$cwd" config --worktree --get core.hooksPath 2>/dev/null) == "$(git -C "$cwd" rev-parse --absolute-git-dir 2>/dev/null)/fleet-hooks" ]] && return 0
  out=$(timeout 10 "${KLEPSYDRA_FLEET_CMD:-$HOME/.local/bin/fleet}" push-guard install "$cwd" 2>&1) ||
    echo "the push guard could not be turned on in $cwd ($(head -c 200 <<<"$out" | tr '\n' ' ')), so no push runs from there; report it (klepsydra#596)"
}

# pr_gate_payload ENGINE PAYLOAD: the reason to deny the payload's call, or nothing.
pr_gate_payload() {
  local why
  why=$(push_guard_ensure "$2")
  [[ -z $why ]] || { echo "$why"; return 0; }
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
