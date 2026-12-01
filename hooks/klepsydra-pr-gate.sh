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

# What a shell command does about PRs, as a shell would split it (python's shlex):
# api-write, create-unlabelled, create-labelled or none, the worst of its
# commands, looking inside bash -c, sh -c and eval and past env prefixes,
# command/env/sudo/timeout and a path to gh.
pr_classify() { # ENGINE COMMAND
  python3 -I - "$1" "$2" <<'PY'
import os, re, shlex, sys

eng, cmd = sys.argv[1], sys.argv[2]
SEP = set(";&|()\n")
WRAP = {"command", "env", "sudo", "exec", "nohup", "time", "timeout", "xargs", "builtin"}
RANK = {"none": 0, "create-labelled": 1, "create-unlabelled": 2, "api-write": 3}
# gh options that take the next word as their value (gh api and gh pr create).
VALUED = {
    "-X", "--method", "-H", "--header", "--head", "-f", "-F", "--field",
    "--raw-field", "--input", "-q", "--jq", "-t", "--template", "-p", "--preview",
    "--hostname", "--cache", "-l", "--label", "-T", "--title", "-b", "--body",
    "--body-file", "-B", "--base", "-a", "--assignee", "-r", "--reviewer", "-m",
    "--milestone", "-P", "--project",
}


def words(s):
    lx = shlex.shlex(s.replace("\\\n", " "), posix=True, punctuation_chars=";&|()")
    lx.whitespace_split = True
    try:
        return list(lx)
    except ValueError:  # an unclosed quote: read it word by word
        return s.split()


def commands(ws):
    cur = []
    for w in ws:
        if w and set(w) <= SEP:
            if cur:
                yield cur
            cur = []
        else:
            cur.append(w)
    if cur:
        yield cur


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
    for c in commands(words(s)):
        # Past VAR=value prefixes and wrappers (with their options and a duration).
        i, wrapped = 0, False
        while i < len(c):
            w = c[i]
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", w) or w in WRAP:
                wrapped = wrapped or w in WRAP
                i += 1
            elif wrapped and w.startswith("-"):
                i += 2 if w in ("-u", "-g", "-n", "-s", "-k") else 1
            elif wrapped and re.fullmatch(r"[0-9.]+[smhd]?", w):
                i += 1
            else:
                break
        if i >= len(c):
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
  pr_gate "$1" "$(pr_payload_command "$2")"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  engine=${1:-}
  [[ $engine == agy || $engine == copilot ]] || exit 0
  payload=$(cat)
  why=$(pr_gate_payload "$engine" "$payload")
  [[ -z $why ]] || pr_decision "$engine" "$why"
  exit 0
fi
