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

# What a shell command does about PRs, read as bash splits it: api-write,
# create-unlabelled, create-labelled or none, the worst of its commands, on any
# line, inside $(...), backticks, bash -c, sh -c and eval, past the shell's
# grammar (if, {, !, ...), env prefixes, wrappers (command, env, sudo, nice,
# timeout, ...) and a path to gh; comments and here-document bodies are text.
pr_classify() { # ENGINE COMMAND
  python3 -I - "$1" "$2" <<'PY'
import os, re, sys

eng, cmd = sys.argv[1], sys.argv[2]
SEP = "\x00"  # a command boundary: newline ; & | ( ) and their doubles
WRAP = {"command", "env", "sudo", "doas", "exec", "nohup", "time", "timeout",
        "xargs", "builtin", "nice", "ionice", "stdbuf"}
# Words that start no command: the shell's own grammar.
RESERVED = {"if", "then", "else", "elif", "fi", "do", "done", "while", "until",
            "{", "}", "!", "esac", "function", "coproc", "[[", "]]"}
# A segment headed by one of these runs no command of its own (for x in ...).
HEADS = {"for", "case", "select"}
RANK = {"none": 0, "create-labelled": 1, "create-unlabelled": 2, "api-write": 3}
# gh options that take the next word as their value (gh api and gh pr create).
VALUED = {
    "-X", "--method", "-H", "--header", "--head", "-f", "-F", "--field",
    "--raw-field", "--input", "-q", "--jq", "-t", "--template", "-p", "--preview",
    "--hostname", "--cache", "-l", "--label", "-T", "--title", "-b", "--body",
    "--body-file", "-B", "--base", "-a", "--assignee", "-r", "--reviewer", "-m",
    "--milestone", "-P", "--project",
}


def close_paren(s, i):
    """The index of the ) that closes the ( at s[i], past quotes; len(s) if none."""
    depth, q = 0, ""
    while i < len(s):
        c = s[i]
        if q:
            if c == "\\" and q == '"':
                i += 1
            elif c == q:
                q = ""
        elif c in "'\"":
            q = c
        elif c == "\\":
            i += 1
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return len(s)


def scan(s):
    """The words of s as bash splits them, SEP between commands, and the text
    of every $(...) and `...` in it (run too, so classified apart). Comments,
    here-document bodies and redirections with their targets are dropped."""
    out, subs, cur, i, n = [], [], None, 0, len(s)
    skip_target, heredocs = False, []

    def flush():
        nonlocal cur, skip_target
        if cur is not None:
            if skip_target:
                skip_target = False
            else:
                out.append(cur)
        cur = None

    def sub_at(i):  # $( or ` at i: the substitution's text and the index past it
        if s[i] == "`":
            j = s.find("`", i + 1)
            j = n if j < 0 else j
            return s[i + 1:j], j + 1
        j = close_paren(s, i + 1)
        return s[i + 2:j], j + 1

    while i < n:
        c = s[i]
        if c == "\\":
            if i + 1 < n and s[i + 1] == "\n":
                i += 2
                continue
            cur = (cur or "") + s[i + 1:i + 2]
            i += 2
        elif c == "'":
            j = s.find("'", i + 1)
            j = n if j < 0 else j
            cur = (cur or "") + s[i + 1:j]
            i = j + 1
        elif c == '"':
            i, buf = i + 1, ""
            while i < n and s[i] != '"':
                if s[i] == "\\" and i + 1 < n:
                    buf, i = buf + s[i + 1], i + 2
                elif s[i] == "`" or s.startswith("$(", i):
                    t, i = sub_at(i)
                    subs.append(t)
                    buf += "_"
                else:
                    buf, i = buf + s[i], i + 1
            cur, i = (cur or "") + buf, i + 1
        elif c == "`" or s.startswith("$(", i):
            t, i = sub_at(i)
            subs.append(t)
            cur = (cur or "") + "_"
        elif c == "#" and cur is None:
            j = s.find("\n", i)
            i = n if j < 0 else j
        elif c in " \t\r":
            flush()
            i += 1
        elif c == "\n":
            flush()
            out.append(SEP)
            i += 1
            for delim, strip in heredocs:  # here-document bodies are text, not commands
                while i < n:
                    j = s.find("\n", i)
                    j = n if j < 0 else j
                    line, i = s[i:j], j + 1
                    if (line.lstrip("\t") if strip else line) == delim:
                        break
            heredocs = []
        elif c in ";&|()":
            flush()
            out.append(SEP)
            i += 1
        elif c in "<>":
            if cur is not None and cur.isdigit():
                cur = None  # 2>&1: the fd number is no word
            flush()
            j = i
            while j < n and s[j] in "<>&|-":
                j += 1
            op, i = s[i:j], j
            if op.startswith("<<") and not op.startswith("<<<"):
                while i < n and s[i] in " \t":
                    i += 1
                m = re.match(r"""(['"]?)([^\s'";&|<>()]+)\1""", s[i:])
                if m:
                    heredocs.append((m.group(2), op.endswith("-")))
                    i += m.end()
            else:
                skip_target = True
        else:
            cur = (cur or "") + c
            i += 1
    flush()
    return out, subs


def commands(ws):
    cur = []
    for w in ws + [SEP]:
        if w == SEP:
            if cur:
                yield cur
            cur = []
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


def classify(s, depth=0):
    worst = "none"
    ws, subs = scan(s)
    verdicts = [classify(t, depth + 1) for t in subs] if depth < 4 else []
    for c in commands(ws):
        # Past the shell's grammar, VAR=value prefixes and wrappers (with their
        # options and a duration).
        i, wrapped = 0, False
        while i < len(c):
            w = c[i]
            if w in RESERVED:
                i += 1
            elif re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", w) or w in WRAP:
                wrapped = wrapped or w in WRAP
                i += 1
            elif wrapped and w.startswith("-"):
                i += 2 if w in ("-u", "-g", "-n", "-s", "-k") else 1
            elif wrapped and re.fullmatch(r"[0-9.]+[smhd]?", w):
                i += 1
            else:
                break
        if i >= len(c) or c[i] in HEADS:
            continue
        word, args, v = os.path.basename(c[i]), c[i + 1:], "none"
        if word == "gh":
            v = gh(args)
        elif depth < 4 and word in ("bash", "sh", "zsh", "dash", "ksh"):
            for k, a in enumerate(args):
                if re.fullmatch(r"-[a-z]*c[a-z]*", a) and k + 1 < len(args):
                    v = classify(args[k + 1], depth + 1)
                    break
        elif depth < 4 and word == "eval":
            v = classify(" ".join(args), depth + 1)
        verdicts.append(v)
    for v in verdicts:
        if RANK[v] > RANK[worst]:
            worst = v
    return worst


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
    *) echo "this command could not be read for the review cap, so it does not run (klepsydra#618)" ;;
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

# pr_gate_payload ENGINE PAYLOAD: the reason to deny the payload's call, or nothing.
pr_gate_payload() {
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
