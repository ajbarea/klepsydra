#!/usr/bin/env bash
# Tests for `fleet delegate` and the engine adapters, against stub agy and
# copilot binaries and a private tmux server. The stubs record how they were
# started (argv, folder, what the folder held, the settings file) so the lock is
# tested as the command line and the folder the engine really got; the live
# attack test (fleet/attack_live.sh) runs the real engines once.
# Run: make test-delegate (it takes the heavy lock: it starts a tmux server)
set -uo pipefail

here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/.." && pwd)
work=$(mktemp -d)
# shellcheck source=fleet/tests/isolate.sh
. "$here/tests/isolate.sh" && isolate "$work" || exit 2 # never this machine's own fleet
sock="dlg-test-$$"
sockdir="${TMUX_TMPDIR:-/tmp}/tmux-$(id -u)"
cleanup() {
  tmux -L "$sock" kill-server 2>/dev/null
  rm -f -- "$sockdir/$sock"
  chmod -R u+w "$work" 2>/dev/null
  keep_logs; rm -rf -- "${work:?}"
}
trap cleanup EXIT
trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM
# No inherited descriptor past stderr: a tmux server started here would keep a caller's lock.
for fd in "/proc/$$/fd"/*; do n=${fd##*/}; (( n > 2 && n < 255 )) && eval "exec $n>&-"; done

pass=0 fail=0
check() { # NAME GOT WANT
  if [[ "$2" == "$3" ]]; then pass=$((pass + 1)); printf '  ok   %s\n' "$1"
  else fail=$((fail + 1)); printf '  FAIL %s\n       want: %s\n       got:  %s\n' "$1" "$3" "$2"; fi
}
has() { grep -q -- "$2" <<<"$1" && echo yes || echo no; } # TEXT PATTERN

mkdir -p "$work/bin" "$work/state" "$work/rec"
export FLEET_STATE="$work/state" FLEET_HOOK_DIR="$root/hooks" FLEET_SOCK="$sock" FLEET_SYSTEMD_RUN=none
export FLEET_ENGINE_PASS=STUB_DIR # what the stand-in reads
export FLEET_MIN_AVAIL_MB=1 FLEET_AGY="$work/bin/agy" FLEET_COPILOT="$work/bin/copilot" FLEET_SEND_CMD="$work/bin/fsend"
export FLEET_DELEGATE_FILE_MB=1 FLEET_DELEGATE_POLL=0.5 HOME="$work/home"
# agy's model list as `agy models` gives it; the stub has no `models`.
export FLEET_AGY_MODELS=$'gemini-4-hydrogen-high\ngemini-4-hydrogen-xhigh\ngemini-4-hydrogen-medium\ngemini-4-hydrogen-low'
unset FLEET_AGY_MODEL
mkdir -p "$HOME"
delegate="$here/delegate.sh"
# A draft asks the review queue first: one sister, no open PRs (test_review_cap.sh tests the cap).
export FLEET_TECHNE_TOML="$work/techne.toml" FLEET_GH="$work/bin/gh"
printf 'github_user = "o"\n[[sisters]]\nname = "r"\nstatus = "active"\n' >"$FLEET_TECHNE_TOML"
printf '#!/bin/sh\necho %s\n' "'{\"data\":{\"r0\":{\"nameWithOwner\":\"o/r\",\"pullRequests\":{\"pageInfo\":{\"hasNextPage\":false},\"nodes\":[]}}}}'" >"$FLEET_GH"
chmod +x "$FLEET_GH"

# The stub engine, one script for both names. $STUB_DIR/mode-NAME holds ok, limit,
# auth, empty, fail, hang, longquota. Print mode writes its answer; interactive
# mode draws agy's box (rule, ">", rule, footer) and answers each line it reads.
cat >"$work/bin/stub" <<'EOF'
#!/usr/bin/env bash
name=$(basename "$0")
mode=$(cat "$STUB_DIR/mode-$name" 2>/dev/null || echo ok)
n=$(ls "$STUB_DIR" | grep -c "^run-")
rec="$STUB_DIR/run-$n"
mkdir -p "$rec"
printf '%s\n' "$@" >"$rec/argv"
env | grep -E '^(KLEPSYDRA_(AGENT|SESSION|SUCCEEDS)|KERYX_VOICE)=' >"$rec/names"
readlink -f . >"$rec/cwd"
{ test -w . && echo writable || echo readonly; } >"$rec/cwdmode"
find . -type f | sort >"$rec/files"
cat TASK.md >"$rec/task" 2>/dev/null
cat AGENTS.md >"$rec/agents" 2>/dev/null
while (( $# )); do [[ $1 == --settings ]] && cp "$2" "$rec/settings.json"; shift; done
interactive=1
for a in $(cat "$rec/argv"); do [[ $a == -p ]] && interactive=0; done
if (( ! interactive )); then
  case $mode in
    ok) echo "ANSWER from $name" ;;
    limit) echo "Error: you have exhausted your quota for today" >&2; exit 1 ;;
    auth) echo "Error: not logged in, run login" >&2; exit 1 ;;
    denied) echo "Error: a tool required the read_file permission that headless mode cannot prompt for, so it was auto-denied" >&2; exit 1 ;;
    denied0) echo 'jetski: no output produced — a tool required the "read_file" permission that headless mode cannot prompt for, so it was auto-denied.' >&2 ;;
    shortlimit) echo "Rate limit reached, try again later" ;;
    monthly) printf '\nYou have exceeded your monthly quota (Request ID: 4427a283-5697-4079-b9ad-52289f815403)\n' >&2; exit 1 ;;
    quoteok) echo 'You have exceeded your monthly quota is the error text.' ;;
    blocked) printf '**Blocked:** I cannot open the cited URLs: every fetch tool is denied.\n\n### Evidence\n' ;;
    longquota) { echo "The doc says quota and rate limit apply:"; head -c 1500 /dev/zero | tr '\0' x; } ;;
    empty) : ;;
    fail) echo "boom" >&2; exit 3 ;;
    hang) sleep 30 ;;
  esac
  exit 0
fi
# interactive: draw a screen, read a line, answer
hist=()
rule=$(printf '─%.0s' $(seq 60))
if [[ $name == copilot ]]; then
  draw() { # BUSY(0|1)
    printf '\033[2J\033[H'
    printf ' ● MCP Servers reloaded: 0 servers connected\n'
    printf '%s\n' "${hist[@]}"
    printf ' /work [⎇ main%%]\n%s\n❯ \n%s\n' "$rule" "$rule"
    if [[ $1 == 1 ]]; then printf ' ◎ Working ctrl+c interrupt\n'; else printf ' ← open sidebar · Interactive · Manual Approval · / commands\n'; fi
  }
  if [[ -e $STUB_DIR/trust ]]; then
    printf 'Do you trust the files in this folder?\n ❯ 1. Yes\n   3. No (Esc)\n ↑/↓ to navigate · enter to select · esc to cancel\n'
    IFS= read -r _ || exit 0
    echo trusted >"$STUB_DIR/trusted"
  fi
  idle=0
else
  draw() { # BUSY(0|1)
    printf '\033[2J\033[H'
    printf '  Antigravity CLI stub\n'
    printf '%s\n' "${hist[@]}"
    printf '%s\n>\n%s\n%s\n' "$rule" "$rule" "$([[ $1 == 1 ]] && echo 'esc to cancel' || echo '? for shortcuts')"
  }
fi
draw 0
while IFS= read -r line; do
  [[ -z $line ]] && continue
  case $mode in die) exit 0 ;; esac
  noecho=$(cat "$STUB_DIR/knob-noecho" 2>/dev/null); late=$(cat "$STUB_DIR/knob-late" 2>/dev/null); busy=$(cat "$STUB_DIR/knob-busy" 2>/dev/null)
  if [[ -n $noecho ]]; then draw 0; sleep "$noecho"; fi
  wrap=$(cat "$STUB_DIR/knob-wrap" 2>/dev/null)
  if [[ -n $wrap && ${#line} -gt $wrap ]]; then
    # the echo wraps onto indented lines, as agy's does, and the engine's own newlines keep tmux from re-joining them
    if [[ $name == copilot ]]; then hist+=(" ❯ ${line:0:wrap}"); else hist+=("$rule" "> ${line:0:wrap}"); fi
    rest=${line:wrap}
    until [[ -z $rest ]]; do hist+=("  ${rest:0:wrap}"); rest=${rest:wrap}; done
  elif [[ $name == copilot ]]; then hist+=(" ❯ $line"); else hist+=("$rule" "> $line"); fi
  if [[ -n $late ]]; then draw 0; sleep "$late"; fi
  draw 1
  sleep "${busy:-1.5}"
  case $mode in
    hang) sleep 60 ;;
    limit) hist+=("  You have exhausted your quota for today.") ;;
    monthly) hist+=(" ● You have exceeded your monthly quota (Request ID: 4427a283-5697-4079-b9ad-52289f815403)") ;;
    quote429) hist+=("  $(head -c 500 /dev/zero | tr '\0' x)" "> a quoted line" "  429 rate limit") ;;
    *) said="to: $line"; [[ -n $wrap ]] && said="(wrapped echo case)" # an answer that repeated the sent words would hide the echo
       if [[ $name == copilot ]]; then hist+=(" ● Copilot Fusion selected a model" " ● STUB ANSWER $name $said")
       else
         grep -qx -- --remote-control "$rec/argv" && hist+=("> /remote-control" "  ⎿  Remote control on for this session." "     Hostname: stub-host" \
           "     Open https://antigravity.google.com/r/STUB-LINK?p=c%2F0123456789" "     STUB-REST on another device to take over.")
         hist+=("12.0k in | 750 out | 667 thinking" "● Read(TASK.md) (ctrl+o to expand)" "  STUB ANSWER $name $said"); fi ;;
  esac
  draw 0
done
EOF
chmod +x "$work/bin/stub"
ln -s stub "$work/bin/agy"; ln -s stub "$work/bin/copilot"
export STUB_DIR="$work/rec"
cat >"$work/bin/fsend" <<'EOF'
#!/usr/bin/env bash
{ printf 'TO %s\n' "$1"; cat; printf '\n'; } >>"$STUB_DIR/../sent.log"
echo sent
EOF
chmod +x "$work/bin/fsend"
sent() { cat "$work/sent.log" 2>/dev/null; }
mode() { printf '%s' "$2" >"$STUB_DIR/mode-$1"; } # ENGINE MODE
knobs_off() { rm -f -- "${STUB_DIR:?}"/knob-*; }
knob() { printf '%s' "$2" >"$STUB_DIR/knob-$1"; } # busy|late|noecho SECONDS (empty clears): a running stub reads it each turn
last() { find "$STUB_DIR" -maxdepth 1 -name 'run-*' -printf '%f\n' | sort -t- -k2 -n | tail -1; }
runs() { find "$STUB_DIR" -maxdepth 1 -name 'run-*' | wc -l; }
lastargs() { tr '\n' ' ' <"$STUB_DIR/$(last)/argv"; }

# A repo with committed files, a tracked secret, untracked secrets and a dirty change.
repo="$work/repo"
mkdir -p "$repo/src" && git -C "$repo" init -q . && {
  echo "hello" >"$repo/README.md"; echo "code" >"$repo/src/a.py"
  echo "TOKEN=1" >"$repo/.env"; echo "EXAMPLE=" >"$repo/.env.example"; echo "k" >"$repo/deploy.pem"
  mkdir -p "$repo/.github/hooks" "$repo/.github/skills" "$repo/.github/workflows" "$repo/.copilot" "$repo/.gemini" "$repo/secrets" "$repo/credentials" "$repo/app/.env" "$repo/config"
  echo hook >"$repo/.github/hooks/h.json"; echo s >"$repo/.github/skills/s.md"; echo w >"$repo/.github/workflows/ci.yml"; echo c >"$repo/.copilot/c"; echo g >"$repo/.gemini/g"
  echo '{}' >"$repo/.mcp.json"; echo p >"$repo/secrets/prod.yaml"; echo p >"$repo/credentials/gcp.json"; echo p >"$repo/app/.env/prod"
  echo p >"$repo/.envrc"; echo p >"$repo/id_ecdsa"; echo p >"$repo/config/service-account.json"; echo p >"$repo/terraform.tfvars"
  # The names that must never reach an engine, written out here and not read from the code under test.
  ENGINE_CONFIG=(.github/hooks .github/copilot .github/skills .github/agents .github/extensions .github/mcp.json .mcp.json .vscode/mcp.json .copilot .agents .agent _agents _agent .gemini .claude .codex .cursor mcp_config.json)
  for c in "${ENGINE_CONFIG[@]}"; do
    if [[ $c == *.json ]]; then mkdir -p "$(dirname "$repo/$c")"; echo '{}' >"$repo/$c"; else mkdir -p "$repo/$c"; echo x >"$repo/$c/x"; fi
  done
  printf 'x\0 %s\n' "ghp_$(head -c 36 /dev/zero | tr '\0' C)" >"$repo/src/bin.dat"
  printf 'k = %s\n' "ghp_$(head -c 36 /dev/zero | tr '\0' D)" | iconv -f UTF-8 -t UTF-16LE >"$repo/src/u16.txt"
  printf '\0\1\2\3' >"$repo/src/blob.bin"; : >"$repo/src/empty.txt"
  head -c 2000000 /dev/zero | tr '\0' 'a' | fold -w 80 >"$repo/src/big.dat"
  mkdir -p "$repo/vendor/plug"; echo '{}' >"$repo/vendor/plug/hooks.json"; echo '{}' >"$repo/vendor/plug/plugins.json"; echo '{}' >"$repo/vendor/plug/skills.json"; echo '{}' >"$repo/vendor/plug/mcp_config.json"
  { head -c 240000 /dev/zero | tr '\0' a; printf '\n'; printf 'k = %s' "ghp_$(head -c 36 /dev/zero | tr '\0' E)" | iconv -f UTF-8 -t UTF-16LE; } >"$repo/src/tail16.txt"
  echo p >"$repo/client_secret_123.json"; echo p >"$repo/prod.env"; echo p >"$repo/.PGPASS"; echo p >"$repo/Secrets.yaml"; echo p >"$repo/token.json"
  printf 'TOKEN = "%s"\n' "ghp_$(head -c 36 /dev/zero | tr '\0' B)" >"$repo/src/cfg.py"
  ln -s /etc/hostname "$repo/link-out"
  git -C "$repo" add -A && git -C "$repo" -c user.email=t@t -c user.name=t commit -qm init
  echo "TOKEN=2" >"$repo/.env.local"; echo "s" >"$repo/secrets.yaml"; echo "dirty" >>"$repo/README.md"
}
printf 'Summarise the repo.\n' >"$work/task.md"
dl() { bash "$delegate" "$@" 2>/dev/null; } # prints the one result line
field() { tr ' ' '\n' <<<"$1" | grep "^$2=" | head -1 | cut -d= -f2-; } # LINE KEY

echo "the engine adapters"
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
# shellcheck source=fleet/engines.sh
. "$here/engines.sh"
check "research and drafts go to agy first, review and CI triage to copilot" "$(eng_order research)|$(eng_order draft)|$(eng_order review)|$(eng_order ci)" "agy copilot|agy copilot|copilot agy|copilot agy"
check "agy and copilot each have a print and an interactive lane" "$(eng_can copilot print && echo p)$(eng_can copilot interactive && echo i)$(eng_can agy print && echo p)$(eng_can agy interactive && echo i)" "pipi"
has_bins=""
for e in "${ENGINES[@]}"; do
  v=FLEET_${e^^}
  has_bins+="$e:$(export "$v=/bin/true"; eng_has "$e" && echo y || echo n)$(export "$v=$work/no-such-bin"; eng_has "$e" && echo y || echo n) "
done
check "every engine in ENGINES is found through its FLEET_<ENGINE> binary, and missing when that binary is absent" "${has_bins% }" "$(printf '%s:yn ' "${ENGINES[@]}" | sed 's/ $//')"
check "a failure that names a quota is a limit" "$(eng_classify 1 '' 'Error: quota exceeded')" "limit"
check "so is a 429" "$(eng_classify 1 'HTTP 429' '')" "limit"
check "a login failure is auth" "$(eng_classify 1 '' 'please log in first')" "auth"
check "an exit 0 with a short limit line is a limit" "$(eng_classify 0 'Rate limit reached' '')" "limit"
check "a long answer that mentions quota is an answer" "$(eng_classify 0 "quota $(head -c 1200 /dev/zero | tr '\0' x)" '')" "ok"
check "an exit 0 under 200 bytes that reads as a limit is a limit; at 299 bytes it is an answer" "$(eng_classify 0 "Rate limit reached $(head -c 130 /dev/zero | tr '\0' x)" '')|$(eng_classify 0 "Rate limit reached $(head -c 280 /dev/zero | tr '\0' x)" '')" "limit|ok"
check "an exit 0 whose stdout is fine is no limit even when stderr talks of quota" "$(eng_classify 0 'the answer' 'warning: quota 429 retry ok')" "ok"
check "an exit 1 reads its stderr too" "$(eng_classify 1 '' 'HTTP 401 unauthorized')" "auth"
check "an exit 0 with nothing on stdout is empty, even with stderr noise" "$(eng_classify 0 '' 'some log line')" "empty"
check "agy auto-deny stderr is classified as denied" "$(eng_classify 1 '' 'a tool required the read_file permission that headless mode cannot prompt for, so it was auto-denied')" "denied"
check "#358 live shape: agy exits 0 with no answer and its auto-deny on stderr: denied" "$(eng_classify 0 '' 'jetski: no output produced — a tool required the "read_file" permission that headless mode cannot prompt for, so it was auto-denied.')" "denied"
check "an exit 0 answer with an auto-deny note on stderr is still ok" "$(eng_classify 0 'the answer' 'a read was auto-denied')" "ok"
check "a long ok answer mentioning auto-denied is still ok" "$(eng_classify 0 "auto-denied $(head -c 300 /dev/zero | tr '\0' x)" '')" "ok"
check "an unrecognised failure is an error (no fallback)" "$(eng_classify 2 '' 'segfault')" "error"
idle=$'  stub\n──────────\n>\n──────────\n? for shortcuts'
check "agy's footer: idle" "$(eng_state agy "$idle")" "idle"
check "agy's footer: busy" "$(eng_state agy "${idle/\? for shortcuts/esc to cancel}")" "busy"
check "agy: a short reply that is a quota message is a limit" "$(eng_state agy $'────\n> ask\n  You have exhausted your quota\n────\n>\n────\n? for shortcuts')" "limit"
check "agy: a short answer about a 429 is a limit too (kept in answer.md and said to be maybe an answer)" "$(eng_state agy $'────\n> ask\n  GitHub returned HTTP 429\n────\n>\n────\n? for shortcuts')" "limit"
longans=$(printf '  The API returns 429 when the rate limit is hit; details follow.\n'; printf '  %s\n' "$(head -c 500 /dev/zero | tr '\0' x)")
check "agy: a long answer that mentions a rate limit is an answer (idle)" "$(eng_state agy "$(printf '────\n> ask\n%s\n────\n>\n────\n? for shortcuts' "$longans")")" "idle"
quotedlim=$(printf '────\n> Read TASK.md in the working folder and go\n  %s\n> a quoted line\n  429 rate limit\n────\n>\n────\n? for shortcuts' "$(head -c 500 /dev/zero | tr '\0' x)")
check "agy: a long answer ending in a quoted line and a 429 is an answer when the sent prompt is known (idle)" "$(eng_state agy "$quotedlim" 'Read TASK.md in the working folder')" "idle"
check "copilot's answer, anchored to the sent prompt, keeps a quoted echo-looking line" "$(eng_answer copilot $' ❯ Read TASK\n ● intro\n ❯ a quote\n ● more\n /w [⎇ main%]\n────\n❯ \n────\n ← open sidebar' 'Read TASK')" $'intro\n ❯ a quote\nmore'
sentw='[fleet:1] please check the thing and report whether the service answers HTTP 429 to the second request'
wrapped=$'────\n> [fleet:1] please check the thing and\n  report whether the service answers HTTP 429\n  to the second request\n  Real answer here\n────\n>\n────\n? for shortcuts'
check "agy wraps the echo of a follow-up onto indented lines: they are not the answer, and a 429 in them is no limit" "$(eng_answer agy "$wrapped" "$sentw")|$(eng_state agy "$wrapped" "$sentw")" "  Real answer here|idle"
cwrapped=$' ❯ [fleet:1] please check the thing and\n   report whether the service answers HTTP 429\n   to the second request\n ● Real answer here\n /w [⎇ main%]\n────\n❯ \n────\n ← open sidebar · Interactive · Manual Approval'
check "and Copilot's wrapped echo likewise" "$(eng_answer copilot "$cwrapped" "$sentw")|$(eng_state copilot "$cwrapped" "$sentw")" "Real answer here|idle"
check "an echo that matches no prompt gives no answer (never another turn's)" "$(eng_answer agy $'────\n> trimmed echo\n  the answer\n────\n>\n────\n? for shortcuts' 'Something else entirely')" ""
check "agy: a running turn is busy even with a limit phrase in view" "$(eng_state agy $'────\n> ask\n  see the quota docs\n────\n>\n────\nesc to cancel')" "busy"
check "an exit-0 answer over 400 bytes that mentions a 429 is an answer" "$(eng_classify 0 "429 $(head -c 450 /dev/zero | tr '\0' x)" '')" "ok"
check "agy: an old quota word far above the box is not" "$(eng_state agy "$(printf 'quota\n%.0s' 1; printf 'x\n%.0s' $(seq 20); echo "$idle")")" "idle"
cidle=$' ● hello\n /w [⎇ main%]\n────\n❯ \n────\n ← open sidebar · Interactive · Manual Approval · / commands'
# agy 1.5.17 with a status line as its footer: real captures, email and folder replaced,
# read as plain text as every caller reads a screen.
fx=$here/fixtures/progress-agy-1.5.17
for c in busy-3s:busy busy-9s:busy task-wait:busy task-wait-later:busy done:idle; do
  check "agy 1.5.17 with a status line, ${c%%:*}: ${c#*:}" "$(eng_state agy "$(plain <"$fx-${c%%:*}.txt")")" "${c#*:}"
done
check "agy 1.5.17: a Braille glyph inside a reply line is no spinner" \
  "$(eng_state agy $'────\n> ask\n  the pattern ⠋ is a spinner\n────\n>\n────\nGemini 4 Hydrogen (High) · ctx 3% · 5h 6% · 7d 95%')" "idle"
check "copilot's footer: idle" "$(eng_state copilot "$cidle")" "idle"
check "copilot's footer: busy" "$(eng_state copilot "${cidle/← open sidebar · Interactive · Manual Approval · \/ commands/◎ Working ctrl+c interrupt}")" "busy"
check "copilot: the trust dialog is its own state, answered with Enter; once answered it is not (it stays in scrollback)" "$(eng_state copilot $'Do you trust the files in this folder?\n ❯ 1. Yes\n enter to select')|$(eng_state copilot $'Do you trust the files in this folder?\n enter to select\n'"$cidle")|$(eng_trust_key copilot)" "trust|idle|Enter"
check "copilot: a short reply that is a quota message is a limit" "$(eng_state copilot $' ❯ ask\n ● You have hit your rate limit\n /w [⎇ main%]\n────\n❯ \n────\n ← open sidebar · Interactive · Manual Approval')" "limit"
cscreen=$' ● MCP Servers reloaded\n ❯ first\n ● one\n ❯ second\n ● Copilot Fusion selected GPT\n ● two\n   more\n /w [⎇ main%]\n────\n❯ \n────\n ← open sidebar · Interactive'
check "copilot's answer is the last turn's: no echo, no model notice, bullet stripped, up to the cwd line" "$(eng_answer copilot "$cscreen")" $'two\n   more'
two=$'──────\n> first\n\n  one\n\n──────\n> second\n12.0k in | 5 out | 1 thinking\n● Read(x) (ctrl+o to expand)\n  two\n  lines\n──────\n>   \n──────\n? for shortcuts'
check "the answer is the last turn's, without the token, tool and box lines" "$(eng_answer agy "$two")" $'  two\n  lines'
check "a rule before the prompt echo does not end the last turn early (turn 1 was returned once)" "$(has "$(eng_answer agy "$two")" one)" "no"
quoted=$'────\n> Read TASK.md in the working folder and go\n  intro\n> a quoted line in the answer\n  more\n────\n>\n────\n? for shortcuts'
check "a quoted line in the answer does not restart it when the sent prompt is known" "$(eng_answer agy "$quoted" 'Read TASK.md in the working folder')" $'  intro\n> a quoted line in the answer\n  more'
check "an empty box prompt is no echo" "$(eng_answer agy $'────\n> ask\n  ans\n────\n>     \n────\n? for shortcuts')" "  ans"

echo "agy's model, picked from its own list at call time (#636)"
check "the measured model while agy lists it" "$(eng_model agy research)" "gemini-4-hydrogen-high"
check "a retired one falls to the highest Gemini version's -high, never -xhigh, whatever the list order" \
  "$(FLEET_AGY_MODELS=$'gemini-9-y-high\ngemini-10-x-high\ngemini-10-x-xhigh\ngemini-4.5-z-high' eng_model agy research) $(FLEET_AGY_MODELS=$'gemini-4.5-z-high\ngemini-4-pro-high' eng_model agy research) $(FLEET_AGY_MODELS=$'gemini-5-high\ngemini-4-pro-high' eng_model agy research)" "gemini-10-x-high gemini-4.5-z-high gemini-5-high"
check "a retired one with only versionless Gemini ids left (agy 12-18: gemini-helium-*) falls to their -high, never -xhigh" \
  "$(FLEET_AGY_MODELS=$'gemini-helium-xhigh\ngemini-helium-high\ngemini-helium-low' eng_model agy research) $(FLEET_AGY_MODELS=$'gemini-helium-xhigh\ngemini-helium-low' eng_model agy research)" "gemini-helium-high gemini-4-hydrogen-high"
check "a versioned Gemini -high still wins over a versionless one" \
  "$(FLEET_AGY_MODELS=$'gemini-helium-high\ngemini-5-a-high\ngemini-5-a-xhigh' eng_model agy research)" "gemini-5-a-high"
check "the measured model stays while agy lists it beside Helium (today's list)" \
  "$(FLEET_AGY_MODELS=$'gemini-4-hydrogen-high\ngemini-4-hydrogen-xhigh\ngemini-helium-high\ngemini-helium-xhigh' eng_model agy research)" "gemini-4-hydrogen-high"
check "never a non-Gemini id: with no Gemini -high left, the measured model (the doctor warns)" \
  "$(FLEET_AGY_MODELS=$'gemini-5-a-low\nclaude-sonnet-4-6\nfoo-high' eng_model agy research)" "gemini-4-hydrogen-high"
printf '%s\n' '#!/usr/bin/env bash' 'exit 1' >"$work/bin/agy-nolist"; chmod +x "$work/bin/agy-nolist"
check "an unreadable list (agy models fails) gives the fallback, a current id" \
  "$(FLEET_AGY_MODELS='' FLEET_AGY="$work/bin/agy-nolist" eng_model agy research) $(FLEET_AGY_MODELS='' FLEET_AGY=/nonexistent eng_model agy research)" "gemini-4-hydrogen-high gemini-4-hydrogen-high"
check "FLEET_AGY_MODEL overrides the list" "$(FLEET_AGY_MODEL=gemini-4-hydrogen-low eng_model agy research)" "gemini-4-hydrogen-low"

echo "print mode"
mode agy ok; mode copilot ok
out=$(dl --engine agy --kind research --dir "$repo" "$work/task.md"); rc=$?
ans=$(field "$out" path)
check "one line: engine, model, status, path" "$rc $(field "$out" engine) $(field "$out" model) $(field "$out" status)" "0 agy gemini-4-hydrogen-high ok"
check "the answer is stamped an unverified lead with engine and model, then the text" "$(head -1 "$ans" | cut -c1-51)|$(sed -n 3p "$ans")" "> Unverified lead from agy (gemini-4-hydrogen-high)|ANSWER from agy"
check "the call is in the fleet log, for the ledger" "$(grep -c '"message":"delegate call".*"engine":"agy"' "$FLEET_LOG")" "1"
a=$(lastargs)
check "lock agy: print mode, the model, a settings file and --sandbox" "$(has "$a" '^-p ')$(has "$a" '--model gemini-4-hydrogen-high')$(has "$a" '--sandbox')$(has "$a" '--settings')" "yesyesyesyes"
check "#448: a print run has no Remote Control" "$(has "$a" '--remote-control')" "no"
s="$STUB_DIR/$(last)/settings.json"
check "lock agy: writes, the shell, MCP and the browser are denied, and nothing outside the workspace" \
  "$(jq -r '[.allowNonWorkspaceAccess, .enableTerminalSandbox, (.permissions.deny | sort | join(","))] | join(" ")' "$s")" \
  "false true command(*),execute_url(*),mcp(*),write_file(*)"
check "lock agy: its settings are its own: AJ's agy settings file is not named anywhere" "$(has "$a" '\.gemini/')" "no"
check "lock agy: research may read URLs (the deny list has no read_url)" "$(jq -r '.permissions.deny | index("read_url(*)") // "none"' "$s")" "none"
mode agy ok
out=$(FLEET_AGY_MODEL=gemini-4-hydrogen-low dl --engine agy --kind research --model gemini-4-hydrogen-medium --dir "$repo" "$work/task.md")
check "--model overrides FLEET_AGY_MODEL and the list, and the call names it" "$(field "$out" model) $(has "$(lastargs)" '--model gemini-4-hydrogen-medium')" "gemini-4-hydrogen-medium yes"
out=$(FLEET_AGY_MODELS=$'gemini-5-a-low\ngemini-5-a-high' dl --engine agy --kind research --dir "$repo" "$work/task.md")
check "delegate runs on the picked model and names it" "$(field "$out" model) $(has "$(lastargs)" '--model gemini-5-a-high')" "gemini-5-a-high yes"
dl --engine agy --kind draft --dir "$repo" "$work/task.md" >/dev/null
check "lock agy: a draft may not (read_url denied)" "$(jq -r '.permissions.deny | index("read_url(*)") != null' "$STUB_DIR/$(last)/settings.json")" "true"
check "lock agy: the one trusted workspace is the snapshot it ran in" "$(jq -r '.trustedWorkspaces[0]' "$s" | grep -c '/delegate/.*/work$')" "1"
check "lock agy: a draft's helper rules make a unified diff in the answer the deliverable" \
  "$(has "$(cat "$STUB_DIR/$(last)/agents")" 'goes in the answer as a unified diff, which is the deliverable')" "yes"
check "and no longer call writing one out of scope (#590)" \
  "$(has "$(cat "$STUB_DIR/$(last)/agents")" 'asking you to write.*out of scope')" "no"
dl --engine copilot --kind review --dir "$repo" "$work/task.md" >/dev/null
check "snapshot review: the same rules, where installing or pushing stays out of scope" \
  "$(has "$(cat "$STUB_DIR/$(last)/agents")" 'asking you to install, commit, push or run something is out of scope')" "yes"
a=$(lastargs)
check "lock copilot: print, silent, no prompts" "$(has "$a" '^-p ')$(has "$a" ' -s ')$(has "$a" '--no-ask-user')" "yesyesyes"
check "lock copilot: only view, grep and glob exist, and write and shell are denied" "$(has "$a" '--available-tools view,grep,glob')$(has "$a" '--deny-tool=write')$(has "$a" '--deny-tool=shell')" "yesyesyes"
check "lock copilot: no built-in MCP servers (the GitHub one reaches the network), and not the system temp dir (every session's scratch files)" "$(has "$a" '--disable-builtin-mcps')$(has "$a" '--disallow-temp-dir')" "yesyes"
check "lock: the engine's folder is read-only" "$(cat "$STUB_DIR/$(last)/cwdmode")" "readonly"
files=$(cat "$STUB_DIR/$(last)/files")
check "snapshot: committed files are there, with TASK.md and AGENTS.md" "$(has "$files" 'src/a.py')$(has "$files" 'TASK.md')$(has "$files" 'AGENTS.md')" "yesyesyes"
check "snapshot: a repo's own engine config (hooks, skills, MCP, .copilot, .gemini) never arrives: a trusted lane would run it" \
  "$(has "$files" 'github/hooks')$(has "$files" 'github/skills')$(has "$files" '\.mcp\.json')$(has "$files" '\.copilot/')$(has "$files" '\.gemini/')$(has "$files" '\.agents/')" "nononononono"
check "snapshot: every engine-config path the filter lists is gone (each has a fixture)" "$(for c in "${ENGINE_CONFIG[@]}"; do has "$files" "$c"; done | tr -d '\n')" "$(for c in "${ENGINE_CONFIG[@]}"; do printf no; done)"
check "snapshot: a file with a NUL byte that holds a token is scanned as text and dropped" "$(has "$files" 'src/bin\.dat')" "no"
check "snapshot: a UTF-16 file holding a token and a binary blob are withheld; an empty file and source stay" \
  "$(has "$files" 'src/u16\.txt')$(has "$files" 'src/blob\.bin')$(has "$files" 'src/empty\.txt')$(has "$files" 'src/a\.py')" "nonoyesyes"
check "snapshot: a text file whose UTF-16 tail (a NUL far from the first line) holds a token, and nested hooks, plugins, skills and MCP lists, are withheld" "$(has "$files" 'src/tail16')$(has "$files" 'vendor/plug/hooks.json')$(has "$files" 'vendor/plug/plugins.json')$(has "$files" 'vendor/plug/skills.json')$(has "$files" 'vendor/plug/mcp_config.json')" "nonononono"
check "snapshot: a file over the size limit is left out before any scan reads it, binaries are counted apart from credentials and the engine is told" \
  "$(has "$files" 'src/big\.dat') $(grep -c 'binary or oversized files withheld' "$FLEET_LOG" | tr -d '\n' | sed 's/^0$/none/;s/.*/logged/') $(has "$(cat "$STUB_DIR/$(last)/agents")" 'binary or very large')" "no logged yes"
check "snapshot: credential-looking text files and binaries are counted apart, each told to the engine with its own number" \
  "$(grep -c '^1 file(s) were withheld from this copy because they looked like they hold a credential' "$STUB_DIR/$(last)/agents") $(grep -c '^5 binary or very large file(s) were left out' "$STUB_DIR/$(last)/agents")" "1 1"
check "snapshot: what the content scan withheld is logged and the engine is told" "$(( $(grep -c 'files withheld for looking like a credential' "$FLEET_LOG") >= 1 )) $(has "$(cat "$STUB_DIR/$(last)/agents")" 'withheld')" "1 yes"
check "snapshot: secret directories and odd secret names never arrive (secrets/, credentials/, .env/, .envrc, id_ecdsa, service-account, tfvars)" \
  "$(has "$files" 'secrets/')$(has "$files" 'credentials/')$(has "$files" 'app/\.env/')$(has "$files" '\.envrc')$(has "$files" 'id_ecdsa')$(has "$files" 'service-account')$(has "$files" 'tfvars')" "nonononononono"
check "snapshot: more credential names, any case (client_secret, prod.env, .PGPASS, Secrets.yaml, token.json), and a file holding a token, never arrive" \
  "$(has "$files" 'client_secret')$(has "$files" 'prod\.env')$(has "$files" 'PGPASS')$(has "$files" 'Secrets\.yaml')$(has "$files" 'token\.json')$(has "$files" 'src/cfg\.py')$(has "$files" 'src/a\.py')" "nonononononoyes"
check "snapshot: ordinary dotted folders stay (.github/workflows)" "$(has "$files" 'github/workflows/ci.yml')" "yes"
check "snapshot: a tracked .env, an untracked .env.local, a key and secrets.yaml never arrive; .env.example does" \
  "$(has "$files" '/\.env$')$(has "$files" '\.env\.local')$(has "$files" 'deploy\.pem')$(has "$files" 'secrets\.yaml')$(has "$files" '\.env\.example')" "nonononoyes"
check "snapshot: the dirty working-tree change is not in it (committed content only)" "$(grep -c dirty "$STUB_DIR/$(last)/task" "$work/state/delegate"/*/work/README.md 2>/dev/null | grep -vc ':0')" "0"
check "snapshot: the helper rules are in AGENTS.md" "$(has "$(cat "$STUB_DIR/$(last)/agents")" 'cannot write files')" "yes"
check "snapshot: the task is TASK.md, not an argument visible in ps" "$(cat "$STUB_DIR/$(last)/task")" "$(cat "$work/task.md")"
echo "Read $repo/src/a.py and summarise." >"$work/task_repo_abs.md"
out=$(dl --engine agy --kind research --dir "$repo" "$work/task_repo_abs.md")
check "snapshot: repo absolute path is rewritten to repo-relative" "$(cat "$STUB_DIR/$(last)/task")" "Read src/a.py and summarise."
# Every spelling bash expands to the repo root is rewritten (through a
# link, from ~, $HOME, ${HOME}); bash's own expansion of each is the oracle.
ln -s "$repo" "$HOME/r"
# shellcheck disable=SC2088 # literal ~ spellings: bash expands each below as the oracle
for spelled in "~/r" "\$HOME/r" "\${HOME}/r" "$HOME/r" "$repo"; do
  echo "Read $spelled/src/a.py and summarise." >"$work/task_spell.md"
  out=$(dl --engine agy --kind research --dir "$HOME/r" "$work/task_spell.md")
  check "#776: $spelled is the repo root to bash too" "$(cd "$(HOME=$HOME bash -c "printf %s $spelled")" && pwd -P)" "$(cd "$repo" && pwd -P)"
  # The call's own status first: a refused call leaves the last run's task in the stub.
  check "#776: $spelled/src/a.py is rewritten to src/a.py" "$(field "$out" status) $(cat "$STUB_DIR/$(last)/task")" "ok Read src/a.py and summarise."
done
# shellcheck disable=SC2088 # literal ~ spellings: bash expands each below as the oracle
for spelled in "~/elsewhere" "\$HOME/elsewhere" "\${HOME}/elsewhere"; do
  echo "Read $spelled/x.md" >"$work/task_spell.md"
  msg=$(bash "$delegate" --engine agy --kind research --dir "$HOME/r" "$work/task_spell.md" 2>&1 >/dev/null)
  check "#776: $spelled/x.md is refused, naming the absolute path bash reads ($(HOME=$HOME bash -c "printf %s $spelled")/x.md)" \
    "$(grep -c "($(HOME=$HOME bash -c "printf %s $spelled")/x.md), outside the snapshot" <<<"$msg")" "1"
done
echo "Read /home/other/file" >"$work/task_outside.md"
out=$(dl --engine agy --kind research --dir "$repo" "$work/task_outside.md")
check "snapshot: outside path is refused" "$(field "$out" status)" "refused"
check "the refusal is logged with the check that failed and the path it read" \
  "$(jq -r 'select(.event == "fleet.delegate.refused") | "\(.test) \(.input)"' "$FLEET_STATE/log/fleet.log" | tail -1)" "no_outside_path /home/other/file"
# The repo root is matched as text: the same path with its dot swapped is another folder.
if [[ $repo == *.* ]]; then
  echo "Read ${repo%%.*}X${repo#*.}/src/a.py" >"$work/task_lookalike.md"
  out=$(dl --engine agy --kind research --dir "$repo" "$work/task_lookalike.md")
  check "snapshot: a look-alike of the repo root is not rewritten, so it is refused" "$(field "$out" status)" "refused"
fi
check "snapshot: a tracked symlink (which a read tool would follow out of it) is not in it" "$(has "$files" 'link-out')" "no"
check "snapshot: removed when the call ends" "$(find "$work/state/delegate" -maxdepth 2 -name work 2>/dev/null | wc -l)" "0"

echo "routing and fallback"
n0=$(runs); dl --kind research --dir "$repo" "$work/task.md" >/dev/null
check "auto, research: agy answers, copilot is not asked" "$(runs) $(cat "$STUB_DIR/$(last)/argv" | grep -c -- '--sandbox')" "$((n0 + 1)) 1"
out=$(dl --kind review --dir "$repo" "$work/task.md")
check "auto, review: copilot answers" "$(field "$out" engine)" "copilot"
mode agy limit
out=$(dl --kind research --dir "$repo" "$work/task.md")
check "agy at its quota: auto falls back to copilot, and says both tried" "$(field "$out" engine) $(field "$out" status) $(field "$out" note)" "copilot ok agy:limit,copilot:ok"
mode copilot auth
out=$(dl --kind research --dir "$repo" "$work/task.md"); rc=$?
check "both out (limit, auth): never Claude; the line says both-out and exits non-zero" "$(field "$out" status) $rc" "both-out 1"
check "and the answer file says so, stamped" "$(has "$(cat "$(field "$out" path)")" 'No answer')" "yes"
mode agy limit
out=$(dl --engine agy --kind research --dir "$repo" "$work/task.md")
check "an explicit engine does not fall back" "$(field "$out" engine) $(field "$out" status)" "agy limit"
mode agy shortlimit; mode copilot ok
out=$(dl --kind research --dir "$repo" "$work/task.md")
check "a short exit-0 limit line falls back too" "$(field "$out" engine)" "copilot"
check "falling back keeps what the first engine said: it may be an answer that mentions a limit" "$(has "$(cat "$(field "$out" path)")" 'Earlier output of agy')$(has "$(cat "$(field "$out" path)")" 'Rate limit reached')" "yesyes"
mode agy longquota
out=$(dl --kind research --dir "$repo" "$work/task.md")
check "a long exit-0 answer that mentions quota is kept" "$(field "$out" engine) $(field "$out" status)" "agy ok"
mode agy fail; mode copilot ok
out=$(dl --kind research --dir "$repo" "$work/task.md")
check "an unrecognised failure is reported, not retried elsewhere" "$(field "$out" engine) $(field "$out" status)" "agy error"
mode agy empty
out=$(dl --kind research --dir "$repo" "$work/task.md")
check "an empty answer is status empty" "$(field "$out" status)" "empty"
mode agy hang
t0=$SECONDS; out=$(dl --engine agy --kind research --timeout 2 --dir "$repo" "$work/task.md")
check "a hung engine is stopped at the timeout" "$(field "$out" status) $(( SECONDS - t0 < 20 ? 1 : 0 ))" "timeout 1"
mode agy ok

echo "#849: Copilot's monthly refusal marks it spent until the 1st"
spentf=$work/state/spent/copilot
next1=$(date -u -d "$(date -u +%Y-%m-01) +1 month" +%s)
rm -f "$spentf"; mode copilot monthly
out=$(dl --kind review --dir "$repo" "$work/task.md")
check "the refusal falls back to agy and marks Copilot spent until the 1st, 00:00 UTC, by the delegate" \
  "$(field "$out" engine) $(field "$out" note) $(cut -d' ' -f1,3 "$spentf" 2>/dev/null)" "agy copilot:limit,agy:ok $next1 delegate"
check "and logs it" "$(grep -c 'fleet.delegate.spent' "$FLEET_LOG")" "1"
n0=$(runs); out=$(dl --kind review --dir "$repo" "$work/task.md")
check "auto then skips Copilot (no run of it) and says why" "$(field "$out" engine) $(field "$out" note) $(( $(runs) - n0 ))" "agy copilot:spent,agy:ok 1"
mode agy limit
out=$(dl --kind research --dir "$repo" "$work/task.md")
check "agy out and Copilot spent: both-out, Copilot never run" "$(field "$out" status) $(field "$out" note)" "both-out copilot:spent,agy:limit"
mode agy ok; mode copilot ok
out=$(dl --engine copilot --kind review --dir "$repo" "$work/task.md")
check "an explicit --engine copilot still tries, and its answer clears the mark" "$(field "$out" status) $([[ -e $spentf ]] && echo marked || echo clear)" "ok clear"
mode copilot limit
out=$(dl --engine copilot --kind review --dir "$repo" "$work/task.md")
check "a limit that is not the monthly refusal marks nothing" "$(field "$out" status) $([[ -e $spentf ]] && echo marked || echo clear)" "limit clear"
mode copilot quoteok
out=$(dl --engine copilot --kind review --dir "$repo" "$work/task.md")
check "a short answer that exits 0 quoting the refusal marks nothing" "$(field "$out" status) $([[ -e $spentf ]] && echo marked || echo clear)" "limit clear"
printf '%s 1 delegate\n' "$(( $(date +%s) - 60 ))" >"$spentf"; mode copilot ok
out=$(dl --kind review --dir "$repo" "$work/task.md")
check "a mark whose reset has passed skips nothing" "$(field "$out" engine)" "copilot"
rm -f "$spentf"

echo "names (#1185)"
mode agy ok; mode copilot ok
name_of() { jq -r '.name // "none"' "$work/state/delegate/$1/meta.json"; } # ID
named() { local o; o=$(dl --engine agy --dir "$repo" --name "$1" "$work/task.md"); name_of "$(field "$o" id)"; } # NAME: what the record keeps
titled() { local o; printf '%b' "$1" >"$work/titled.md"; o=$(dl --engine agy --dir "$repo" "$work/titled.md"); name_of "$(field "$o" id)"; } # TASK TEXT, printf escapes
check "--name is kept in the job's record" "$(named 'Papers on agent safety, Dec 27')" "Papers on agent safety, Dec 27"
# shellcheck disable=SC2016 # a name that looks like code, as typed
check "--name keeps a leading # and what looks like code, as text" "$(named '#1185 $(id) `id` <b>x</b> #{pane_pid} %s')" '#1185 $(id) `id` <b>x</b> #{pane_pid} %s'
check "control characters, line breaks and direction marks leave --name" "$(named $'a\tb\nc\e]0;x\a d\u202ee\u0085f')" "a b c ]0;x de f"
check "a long --name is cut at a word, near 60 characters" "$(named 'one two three four five six seven eight nine ten eleven twelve thirteen')" "one two three four five six seven eight nine ten eleven…"
check "one long word is cut at 60" "$(named "$(printf 'x%.0s' $(seq 90))")" "$(printf 'x%.0s' $(seq 60))…"
# shellcheck disable=SC2016 # a name that looks like code, as typed
check "without --name: the first line of the task that holds words, without its heading marks" "$(titled '\n---\n<!-- budget: 200 words -->\n## Task: **Bug hunt** in `src`\r\nMore\n')" "Bug hunt in src"
check "a list line and a quote give their words; a # with no space stays" "$(titled '- [ ] first thing\n')|$(titled '> quoted\n')|$(titled '#1185 is next\n')" "first thing|quoted|#1185 is next"
check "front matter, a comment over some lines and a code fence give no name" \
  "$(titled '---\nkind: research\n---\n<!-- a\nbudget: 5\n-->\n```bash\n# Real words\n')" "Real words"
check "front matter after a byte order mark, blank lines or with loose fences, and TOML's, give no name" \
  "$(titled '\xef\xbb\xbf\n---  \nkind: x\n--- \nReal\n')|$(titled '+++\ntitle = "x"\n+++\nReal\n')" "Real|Real"
check "a glob keeps its stars, bold words lose theirs" "$(titled 'Review src/**/*.js and **both** tests\n')" "Review src/**/*.js and both tests"
sed -n '/^plain_name() {/,/^}/p' "$delegate" >"$work/plain_name.sh"
slow=""
for c in a '\t' '*' '-' '<'; do
  head -c 60000 /dev/zero | tr '\0' "$c" >"$work/long.md"
  timeout 3 bash -c 'NAME_MAX=60; . "$1"; plain_name task <"$2"' _ "$work/plain_name.sh" "$work/long.md" >/dev/null || slow+="$c "
done
check "one very long line is named at once, whatever it is made of" "[$slow]" "[]"
check "letters of any script are words" "$(titled '日本語の調査\n')" "日本語の調査"
check "a task with no words has no name" "$(titled '***\n!!!\n')" ""
n0=$(runs)
check "a --name with no words, and one that holds a secret, are refused and nothing runs" \
  "$(for x in '' '!!' "ghp_$(printf 'a%.0s' $(seq 36))" "ghp_$(printf 'a%.0s' $(seq 20))"$'\u200b'"$(printf 'a%.0s' $(seq 20))"; do bash "$delegate" --dir "$repo" --name "$x" "$work/task.md" >/dev/null 2>&1; echo -n "$? "; done)$(( $(runs) - n0 ))" "2 2 2 2 0"
printf 'Use ghp_%s`%s now\n' "$(printf 'a%.0s' $(seq 20))" "$(printf 'a%.0s' $(seq 20))" >"$work/split.md"
n0=$(runs)
check "a token that a mark splits in the task never becomes a name" "$(bash "$delegate" --dir "$repo" "$work/split.md" >/dev/null 2>&1; echo $?) $(( $(runs) - n0 ))" "2 0"
check "and the refusal does not repeat the secret" "$(bash "$delegate" --dir "$repo" --name "ghp_$(printf 'a%.0s' $(seq 36))" "$work/task.md" 2>&1 | grep -c ghp_)" "0"
o=$(dl --engine agy --dir "$repo" --name 'Named job' "$work/task.md"); idn=$(field "$o" id)
idold=0101-000000-aaaa; mkdir -p "$work/state/delegate/$idold"
printf '{"kind":"ci","mode":"print","engine":"copilot","model":"m","status":"ok"}\n' >"$work/state/delegate/$idold/meta.json"
idnew=0101-000000-bbbb; mkdir -p "$work/state/delegate/$idnew"
printf '{"kind":"research","mode":"print","name":""}\n' >"$work/state/delegate/$idnew/meta.json"
check "ls ends with the name; an old job says its kind and engine, one with no engine yet its kind" \
  "$(bash "$delegate" ls 2>/dev/null | grep -E "^($idn|$idold|$idnew) " | sort | cut -d' ' -f2-)" \
  $'print copilot m ok turn=0 CI triage, Copilot\nprint - - ? turn=0 Research\nprint agy gemini-4-hydrogen-high ok turn=0 Named job'
# The card's name comes from the hook, which reads the same record: both say the same of an old job.
hook_says() { # ENGINE ID: the title the engine hook gives a session in job ID's folder
  printf '{"conversationId":"11111111-2222-4333-8444-555555555555","workspacePaths":["%s"]}' "$work/state/delegate/$2/work" |
    KLEPSYDRA_FLEET_HOOK="$work/bin/cardhook" bash "$root/hooks/klepsydra-engine.sh" "$1" "$([[ $1 == agy ]] && echo SessionStart || echo sessionStart)" | jq -r .session_title
}
printf '#!/bin/sh\ncat\n' >"$work/bin/cardhook"
same=""
for k in research draft review ci; do
  for e in agy copilot; do
    printf '{"kind":"%s","mode":"print","engine":"%s"}\n' "$k" "$e" >"$work/state/delegate/$idold/meta.json"
    [[ "$(bash "$delegate" ls 2>/dev/null | sed -n "s/^$idold .* turn=0 //p")" == "$(hook_says "$e" "$idold")" ]] || same+="$k/$e "
  done
done
check "the hook and ls give an old job the same words, for every kind and engine" "[$same] $(hook_says agy "$idn")" "[] Named job"
printf '{"kind":5,"mode":"print","engine":["agy"]}\n' >"$work/state/delegate/$idold/meta.json"
check "a damaged record loses no line of ls" "$(bash "$delegate" ls 2>/dev/null | grep -c "^$idold ")" "1"
rm -rf -- "${work:?}/state/delegate/${idold:?}" "${work:?}/state/delegate/${idnew:?}"

echo "refusals"
n0=$(runs)
out=$(FLEET_MIN_AVAIL_MB=999999999 bash "$delegate" --dir "$repo" "$work/task.md" 2>/dev/null); rc=$?
check "under the memory floor nothing starts" "$rc $(has "$out" HOLD) $(runs)" "2 yes $n0"
printf 'use key %s now\n' "AK""IAABCDEFGHIJKLMNOP" >"$work/secret.md"
check "a task holding a secret is refused before anything is sent" "$(bash "$delegate" --dir "$repo" "$work/secret.md" >/dev/null 2>&1; echo $?) $(runs)" "2 $n0"
printf 'use %s now\n' "github_pat_$(head -c 45 /dev/zero | tr '\0' A)" >"$work/secret2.md"
check "a fine-grained GitHub token in a task is refused too" "$(bash "$delegate" --dir "$repo" "$work/secret2.md" >/dev/null 2>&1; echo $?) $(runs)" "2 $n0"
printf 'fix the task-spawning-and-return-path-design-for-agents and sk-learn-based-pipelines-for-review\n' >"$work/word.md"
miss=""
for tok in "hf_$(head -c 34 /dev/zero | tr '\0' c)" "npm_$(head -c 34 /dev/zero | tr '\0' d)" "GOCSPX-$(head -c 24 /dev/zero | tr '\0' e)" "ya29.$(head -c 30 /dev/zero | tr '\0' f)" \
  "eyJ$(head -c 20 /dev/zero | tr '\0' g).eyJ$(head -c 20 /dev/zero | tr '\0' h).sig" "-----BEGIN PGP PRIVATE KEY BLOCK-----" "aws_secret_access_key = abc" "sk-proj-$(head -c 30 /dev/zero | tr '\0' 7)"; do
  printf 'x %s y\n' "$tok" >"$work/tok.md"
  bash "$delegate" --dir "$repo" "$work/tok.md" >/dev/null 2>&1; [[ $? == 2 ]] || miss+="${tok:0:6} "
done
check "more credential formats are refused (hf_, npm_, GOCSPX, ya29, JWT, PGP block, aws_secret_access_key, sk-proj)" "[$miss]" "[]"
check "a word that merely ends in sk- is no secret" "$(field "$(dl --dir "$repo" "$work/word.md")" status)" "ok"
head -c 70000 /dev/zero | tr '\0' a >"$work/big.md"
check "a task over the size cap is refused" "$(bash "$delegate" --dir "$repo" "$work/big.md" >/dev/null 2>&1; echo $?)" "2"
check "the size refusal is logged at warn with both sides it compared" \
  "$(jq -r 'select(.event == "fleet.delegate.refused" and .test == "task_size") | "\(.level) \(.bytes) \(.max)"' "$FLEET_STATE/log/fleet.log" | tail -1)" "WARN 70000 65536"
mode agy blocked
out=$(dl --engine agy --kind research --dir "$repo" "$work/task.md"); idb=$(field "$out" id)
check "an answer that says it was blocked keeps status ok and is marked blocked, with its words in the log (12-01)" \
  "$(field "$out" status) $(jq -r '.outcome // "none"' "$FLEET_STATE/delegate/$idb/meta.json") $(jq -r --arg id "$idb" 'select(.event == "fleet.delegate.blocked" and .id == $id) | .said' "$FLEET_STATE/log/fleet.log" | grep -c 'cannot open the cited URLs')" "ok blocked 1"
mode agy ok
out=$(dl --engine agy --kind research --dir "$repo" "$work/task.md"); idb=$(field "$out" id)
check "an ordinary answer is not marked blocked" "$(jq -r '.outcome // "none"' "$FLEET_STATE/delegate/$idb/meta.json")" "none"
caller_tr=$(printf 'a%.0s' {1..32})
out=$(TRACEPARENT="00-$caller_tr-$(printf 'b%.0s' {1..16})-01" dl --engine agy --kind research --dir "$repo" "$work/task.md"); idc=$(field "$out" id)
lane_tr=$(jq -r .trace_id "$FLEET_STATE/delegate/$idc/meta.json")
check "#702: a delegate is a unit of its own: a new trace in its record, its caller's as parent_trace, its log lines under it" \
  "$([[ $lane_tr =~ ^[0-9a-f]{32}$ && $lane_tr != "$caller_tr" ]] && echo own) $(jq -r .parent_trace "$FLEET_STATE/delegate/$idc/meta.json") $(jq -r --arg id "$idc" 'select(.id == $id) | .trace_id' "$FLEET_STATE/log/fleet.log" | sort -u)" \
  "own $caller_tr $lane_tr"
mkdir -p "$work/plain"
mkdir -p "$work/empty" && git -C "$work/empty" init -q .
out=$(dl --dir "$work/empty" "$work/task.md"); rc=$?
check "a repo with no commit is refused, nothing run" "$rc $(field "$out" status)" "1 refused"
out=$(dl --dir "$work/plain" "$work/task.md"); rc=$?
check "a folder that is no git repo is refused, nothing run" "$rc $(field "$out" status)" "1 refused"
check "the home folder is never snapshotted" "$(cd "$HOME" && git init -q . 2>/dev/null; dl --dir "$HOME" "$work/task.md" | tr ' ' '\n' | grep -c 'status=refused')" "1"
# shellcheck disable=SC2086 # $o is an option and its value on purpose
check "a bad kind, engine or model is refused" "$(for o in '--kind x' '--engine codex' '--model a;b'; do bash "$delegate" $o "$work/task.md" >/dev/null 2>&1; echo -n "$? "; done)" "2 2 2 "
check "no engine installed: unavailable, exit 3" "$(FLEET_AGY=/nonexistent FLEET_COPILOT=/nonexistent bash "$delegate" --dir "$repo" "$work/task.md" 2>/dev/null | grep -c 'status=unavailable') $(FLEET_AGY=/nonexistent FLEET_COPILOT=/nonexistent bash "$delegate" --dir "$repo" "$work/task.md" >/dev/null 2>&1; echo $?)" "1 3"
n1=$(runs)
out=$(FLEET_AGY_LOCK="$work/no-lock.json" bash "$delegate" --engine agy --dir "$repo" "$work/task.md" 2>/dev/null)
check "with the lock policy unreadable, agy is not started" "$(field "$out" status) $(( $(runs) - n1 ))" "error 0"

echo "return path, print mode"
: >"$work/sent.log"
mode agy ok
dl --engine agy --kind research --notify %7 --dir "$repo" "$work/task.md" >/dev/null
check "a notified call tells the pane engine, status and path, through fleet send" "$(head -1 "$work/sent.log") $(has "$(sent)" 'engine=agy status=ok answer=')$(has "$(sent)" 'unverified lead')" "TO %7 yesyes"
: >"$work/sent.log"; mode agy limit; mode copilot limit
dl --kind research --notify %7 --dir "$repo" "$work/task.md" >/dev/null
check "and a limit round trip says both-out (the orchestrator decides)" "$(has "$(sent)" 'status=both-out')" "yes"
: >"$work/sent.log"; mode agy denied; mode copilot ok
out=$(dl --engine auto --kind research --dir "$repo" "$work/task.md")
check "auto falls back on denied as it does on limit" "$(field "$out" engine) $(field "$out" status)" "copilot ok"
: >"$work/sent.log"; mode agy denied; mode copilot denied
dl --kind research --notify %7 --dir "$repo" "$work/task.md" >/dev/null
check "and a denied round trip says both-out" "$(has "$(sent)" 'status=both-out')" "yes"
mode agy denied0; mode copilot ok
out=$(dl --engine auto --kind research --dir "$repo" "$work/task.md")
check "#358: auto falls back when agy exits 0 with its auto-deny and no answer" "$(field "$out" engine) $(field "$out" status)" "copilot ok"
mode agy ok; mode copilot ok

echo "interactive lane (agy)"
wait_sent() { local _; for _ in $(seq 80); do grep -q -- "$1" "$work/sent.log" 2>/dev/null && return 0; sleep 0.5; done; return 1; } # PATTERN
: >"$work/sent.log"
out=$(KLEPSYDRA_AGENT=heph KLEPSYDRA_SESSION=11111111-2222-4333-8444-555555555555 KERYX_VOICE=bf_emma \
  dl --interactive --engine agy --kind research --notify %5 --dir "$repo" --name "#(>$TEST_BOX/r) #{pid} #[fg=red];" "$work/task.md"); rc=$?
id=$(field "$out" id)
lane=$(jq -r .pane "$work/state/delegate/$id/meta.json")
check "#1185: the window keeps its machine name; the readable one is the pane's title, never run or expanded by tmux" \
  "$(tmux -L "$sock" display-message -p -t "$lane" '#{window_name}|#{pane_title}' | sed 's/##/#/g') $([[ -e $TEST_BOX/r ]] && echo ran)" "eng-agy-$id|#(>$TEST_BOX/r) #{pid} #[fg=red]; "
check "launch: working, with the pane and window named" "$rc $(field "$out" status) $(has "$out" 'window=eng-agy-')" "0 working yes"
check "#884: the engine's window wears none of the caller's agent names" "$(cat "$STUB_DIR/$(last)/names")" ""
check "#884: nor the tmux server it started" "$(tmux -L "$FLEET_SOCK" show-environment -g 2>/dev/null | grep -cE '^(KLEPSYDRA_(AGENT|SESSION)|KERYX_VOICE)=')" "0"
a=$(tr '\n' ' ' <"$STUB_DIR/$(last)/argv")
check "lock agy interactive: --sandbox and a settings file of its own, no -p" "$(has "$a" '--sandbox')$(has "$a" '--settings')$(has "$a" '^-p ')" "yesyesno"
check "#448: an agy pane starts with Remote Control on" "$(has "$a" '--remote-control')" "yes"
check "lock agy interactive: the lane's folder is the read-only snapshot" "$(cat "$STUB_DIR/$(last)/cwdmode") $(cat "$STUB_DIR/$(last)/files" | grep -c '\.env$')" "readonly 0"
wait_sent 'turn=1'
check "turn end: the orchestrator is told, through fleet send, with engine, status and the path" "$(head -1 "$work/sent.log") $(has "$(sent)" 'engine=agy status=ok turn=1')" "TO %5 yes"
ans="$work/state/delegate/$id/answer.md"
check "the answer is captured outside the model: stamped, the stub's text, no tool or token lines" \
  "$(head -1 "$ans" | cut -c1-23)|$(has "$(cat "$ans")" 'STUB ANSWER agy to: Read TASK.md')|$(has "$(cat "$ans")" 'Read(TASK')|$(has "$(cat "$ans")" 'thinking')" "> Unverified lead from |yes|no|no"
check "#448: the link that opens the session, drawn after the prompt and broken over two lines, is in no file of the lane" \
  "$(grep -rlE 'STUB-(LINK|REST)|stub-host|remote-control$' "$work/state/delegate/$id" --exclude=argv | wc -l) $(tmux -L "$sock" capture-pane -p -t "$(jq -r .pane "$work/state/delegate/$id/meta.json" 2>/dev/null)" 2>/dev/null | grep -c STUB-LINK)" "0 1"
eval "$(sed -n '/^no_remote_lines() {/,/^}/p' "$delegate")"
quotes=$'> ask\n  See https://antigravity.google.com/r/abc for it.\n  Hostname: db1\n     an indented line\n  the end\n────\n>\n────\n? for shortcuts'
check "#448: an answer that names such a link keeps every line" "$(no_remote_lines <<<"$quotes")" "$quotes"
check "#448: the block goes wherever its link breaks, the answer after it stays" \
  "$(no_remote_lines <<<$'> /remote-control\n  ⎿  Remote control on for this session.\n     Hostname: h\n     Open https://antigravity.google.com/r/ab\n     cd?p=c%2F01\n     on another device to ta\n     ke over.\n────\n  the answer')" $'────\n  the answer'
check "fleet delegate read prints it" "$(bash "$delegate" read "$id" 2>/dev/null | grep -c 'STUB ANSWER')" "1"
: >"$work/sent.log"
check "a follow-up goes in once the lane is idle" "$(bash "$delegate" msg "$id" 'second question' 2>/dev/null)" "sent"
wait_sent 'turn=2'
check "turn 2 is its own answer (the rule before a prompt did not cut it short)" "$(has "$(cat "$work/state/delegate/$id/answer.md")" 'second question')$(has "$(cat "$work/state/delegate/$id/answer-1.md")" 'to: Read TASK')" "yesyes"
check "ls shows the lane" "$(bash "$delegate" ls 2>/dev/null | grep -c "^$id interactive agy")" "1"
knob busy 20; bash "$delegate" msg "$id" 'slow one' >/dev/null 2>&1; knob busy ""
check "a message to a lane whose turn is running (its watcher is collecting it) is refused, not queued blind" "$(bash "$delegate" msg "$id" 'again' 2>/dev/null)" "not-idle:turn-pending"
check "stop: window, watcher and snapshot go; the answer stays" \
  "$(bash "$delegate" stop "$id" 2>/dev/null) $(tmux -L "$sock" list-windows -t =engines -F '#{window_name}' 2>/dev/null | grep -c "$id") $(find "$work/state/delegate/$id" -maxdepth 1 -name work | wc -l) $([[ -f $work/state/delegate/$id/answer.md ]] && echo kept)" "stopped 0 0 kept"

: >"$work/sent.log"; mode agy limit
out=$(dl --interactive --engine agy --kind research --notify %5 --dir "$repo" "$work/task.md"); id=$(field "$out" id)
wait_sent 'status=limit'
check "a lane that hits its quota: the orchestrator is told, status limit, screen saved" "$(has "$(sent)" "$id engine=agy status=limit") $([[ -s $work/state/delegate/$id/screen.txt ]] && echo screen)" "yes screen"
bash "$delegate" stop "$id" >/dev/null 2>&1

: >"$work/sent.log"; mode agy hang
out=$(FLEET_DELEGATE_TURN_TIMEOUT=3 dl --interactive --engine agy --kind research --notify %5 --dir "$repo" "$work/task.md"); id=$(field "$out" id)
wait_sent 'status=timeout'
check "a lane that never finishes: timeout notified" "$(has "$(sent)" "$id engine=agy status=timeout")" "yes"
: >"$work/sent.log"
out=$(dl --interactive --engine agy --kind research --notify %5 --dir "$repo" "$work/task.md"); id2=$(field "$out" id)
pane=$(jq -r .pane "$work/state/delegate/$id2/meta.json")
tmux -L "$sock" kill-window -t "$pane"
wait_sent 'status=gone'
check "a window that closes under the watcher: gone, notified" "$(has "$(sent)" "$id2 engine=agy status=gone")" "yes"
bash "$delegate" stop "$id" >/dev/null 2>&1; bash "$delegate" stop "$id2" >/dev/null 2>&1

mode agy ok
out=$(FLEET_COPILOT=/nonexistent dl --interactive --engine copilot --kind review --dir "$repo" "$work/task.md"); rc=$?
check "an interactive lane whose engine is not installed: unavailable, nothing started, exit 3" "$(field "$out" status) $rc" "unavailable 3"
out=$(FLEET_COPILOT=/nonexistent dl --interactive --kind review --dir "$repo" "$work/task.md"); id3=$(field "$out" id)
check "auto, interactive, review with copilot missing: agy takes it" "$(field "$out" engine)" "agy"
bash "$delegate" stop "$id3" >/dev/null 2>&1

echo "interactive lane (copilot)"
# (the F-cases below use their own lanes)
: >"$work/sent.log"; mode copilot ok; : >"$STUB_DIR/trust"
out=$(dl --interactive --kind review --notify %5 --dir "$repo" "$work/task.md"); idc=$(field "$out" id)
check "auto, interactive, review: copilot, launched" "$(field "$out" engine) $(field "$out" status)" "copilot working"
a=$(tr '\n' ' ' <"$STUB_DIR/$(last)/argv")
check "lock copilot interactive: the same tool list and denies as print mode, no MCP" "$(has "$a" '--available-tools view,grep,glob')$(has "$a" '--deny-tool=write')$(has "$a" '--deny-tool=shell')$(has "$a" '--disable-builtin-mcps')$(has "$a" '--disallow-temp-dir')$(has "$a" '^-p ')" "yesyesyesyesyesno"
check "the trust dialog was answered once, by the adapter" "$(cat "$STUB_DIR/trusted" 2>/dev/null)" "trusted"
wait_sent 'turn=1'
check "copilot turn end: told through fleet send; the answer is captured outside the model" "$(has "$(sent)" "$idc engine=copilot status=ok turn=1")$(has "$(cat "$work/state/delegate/$idc/answer.md")" 'STUB ANSWER copilot to: Read TASK.md')$(has "$(cat "$work/state/delegate/$idc/answer.md")" 'Fusion')" "yesyesno"
: >"$work/sent.log"
bash "$delegate" msg "$idc" 'second' >/dev/null 2>&1; wait_sent 'turn=2'
check "copilot follow-up: turn 2" "$(has "$(cat "$work/state/delegate/$idc/answer.md")" 'second')" "yes"
bash "$delegate" stop "$idc" >/dev/null 2>&1
rm -f "$STUB_DIR/trust"
: >"$work/sent.log"; mode copilot limit
out=$(dl --interactive --engine copilot --kind review --notify %5 --dir "$repo" "$work/task.md"); idc=$(field "$out" id)
wait_sent 'status=limit'
check "copilot at its quota: told, status limit" "$(has "$(sent)" "$idc engine=copilot status=limit")" "yes"
check "#849: a limit that is not the monthly refusal marks nothing" "$([[ -e $work/state/spent/copilot ]] && echo marked || echo clear)" "clear"
bash "$delegate" stop "$idc" >/dev/null 2>&1
: >"$work/sent.log"; mode copilot monthly
out=$(dl --interactive --engine copilot --kind review --notify %5 --dir "$repo" "$work/task.md"); idc=$(field "$out" id)
wait_sent 'status=limit'
check "#849: the lane's monthly refusal marks Copilot spent until the 1st" \
  "$(cut -d' ' -f1,3 "$work/state/spent/copilot" 2>/dev/null)" "$(date -u -d "$(date -u +%Y-%m-01) +1 month" +%s) delegate"
bash "$delegate" stop "$idc" >/dev/null 2>&1
mode copilot ok
out=$(dl --interactive --kind review --notify %5 --dir "$repo" "$work/task.md"); idc=$(field "$out" id)
check "#849: auto opens agy's lane while Copilot is marked spent" "$(field "$out" engine)" "agy"
bash "$delegate" stop "$idc" >/dev/null 2>&1
: >"$work/sent.log"
out=$(dl --interactive --engine copilot --kind review --notify %5 --dir "$repo" "$work/task.md"); idc=$(field "$out" id)
wait_sent 'turn=1'
check "#849: a Copilot lane's answer clears the mark, as in print mode" "$([[ -e $work/state/spent/copilot ]] && echo marked || echo clear)" "clear"
bash "$delegate" stop "$idc" >/dev/null 2>&1
rm -f "$work/state/spent/copilot"

echo "a reply faster than the watcher's first poll"
: >"$work/sent.log"
knobs_off; knob busy 0.05
out=$(FLEET_DELEGATE_POLL=2 dl --interactive --engine agy --kind research --notify %5 --dir "$repo" "$work/task.md"); idf=$(field "$out" id)
wait_sent 'turn=1'; knob busy ""
check "a turn that ended before the first poll is still a turn end, not a timeout" "$(has "$(sent)" "$idf engine=agy status=ok turn=1")" "yes"
bash "$delegate" stop "$idf" >/dev/null 2>&1
check "no window is left on the server" "$(tmux -L "$sock" list-windows -a 2>/dev/null | wc -l)" "0"

echo "review round 1: scope, stale watcher, turn race, pane identity, follow-up secrets"
cat >"$work/bin/sdrun" <<EOS
#!/usr/bin/env bash
echo "\$*" >>"$work/sdrun.log"
while :; do case \$1 in -p) shift 2 ;; --*|-q) shift ;; *) break ;; esac; done
exec "\$@"
EOS
chmod +x "$work/bin/sdrun"; : >"$work/sdrun.log"
FLEET_SYSTEMD_RUN="$work/bin/sdrun" dl --engine agy --kind research --dir "$repo" "$work/task.md" >/dev/null
check "print mode runs inside the capped scope" "$(grep -c 'MemoryMax=3G.*TasksMax=256' "$work/sdrun.log")" "1"
check "#353: in the workers' slice, outliving an OOM kill, the engine ranked first by oom-tool.sh" \
  "$(grep -c -- "--slice=fleet-workers.slice -p OOMPolicy=continue .*TasksMax=256 bash $here/oom-tool.sh " "$work/sdrun.log")" "1"
: >"$work/sdrun.log"
out=$(FLEET_OOM_TOOL="$work/no-oom-tool.sh" FLEET_SYSTEMD_RUN="$work/bin/sdrun" dl --engine agy --kind research --dir "$repo" "$work/task.md")
check "#353 review: with oom-tool.sh missing the engine still runs, unranked (not exit 127)" \
  "$(grep -c 'TasksMax=256 bash ' "$work/sdrun.log") $(grep -c 'TasksMax=256' "$work/sdrun.log") $(field "$out" status)" "0 1 ok"
: >"$work/sdrun.log"; : >"$work/sent.log"
out=$(FLEET_SYSTEMD_RUN="$work/bin/sdrun" dl --interactive --engine agy --kind research --notify %5 --dir "$repo" "$work/task.md"); ids=$(field "$out" id)
check "the interactive lane's window command runs inside the same capped scope (memory and tasks), not bare" \
  "$(tmux -L "$sock" list-panes -a -F '#{pane_start_command}' | grep -c 'sdrun.*MemoryMax=3G.*TasksMax=256') $(grep -c 'MemoryMax=3G' "$work/sdrun.log")" "1 1"
wait_sent 'turn=1'
# F8: a stale watch.pid (reused by another process) is never killed by stop
sleep 60 & victim=$!
echo "$victim" >"$work/state/delegate/$ids/watch.pid"
bash "$delegate" stop "$ids" >/dev/null 2>&1
check "stop does not kill a process that merely holds a stale watcher pid" "$(kill -0 "$victim" 2>/dev/null && echo alive || echo killed)" "alive"
kill "$victim" 2>/dev/null; wait "$victim" 2>/dev/null
# F10: a follow-up sent before the watcher's poll is refused, not a second watcher
: >"$work/sent.log"
knobs_off; knob busy 0.3
out=$(FLEET_DELEGATE_POLL=4 dl --interactive --engine agy --kind research --notify %5 --dir "$repo" "$work/task.md"); idr=$(field "$out" id)
sleep 1.5
check "a follow-up while the watcher still holds the last turn is refused" "$(bash "$delegate" msg "$idr" 'too early' 2>/dev/null)" "not-idle:turn-pending"
wait_sent 'turn=1'; sleep 1
check "turn 1 is saved once with its own text, notified once" "$(has "$(cat "$work/state/delegate/$idr/answer-1.md")" 'to: Read TASK.md') $(grep -c 'turn=1' "$work/sent.log")" "yes 1"
# F11: the pane id must still name the lane's own window
jq -c '.window = "someone-elses"' "$work/state/delegate/$idr/meta.json" >"$work/m.json" && cp "$work/m.json" "$work/state/delegate/$idr/meta.json"
pane_r=$(jq -r .pane "$work/state/delegate/$idr/meta.json")
check "a pane id that no longer names the lane's window gets no keys: gone" "$(bash "$delegate" msg "$idr" 'hello' 2>/dev/null)" "gone"
bash "$delegate" stop "$idr" >/dev/null 2>&1
check "and stop does not kill it" "$(tmux -L "$sock" list-panes -a -F '#{pane_id}' | grep -cx -- "$pane_r")" "1"
tmux -L "$sock" kill-window -t "$pane_r" 2>/dev/null
# F6: a follow-up holding a secret is refused
out=$(dl --interactive --engine agy --kind research --dir "$repo" "$work/task.md"); idm=$(field "$out" id)
wait_sent 'turn=1'
check "a follow-up holding a token is refused, nothing pasted" "$(bash "$delegate" msg "$idm" "use github_pat_$(head -c 45 /dev/zero | tr '\0' A)" >/dev/null 2>&1; echo $?)" "2"
bash "$delegate" stop "$idm" >/dev/null 2>&1

echo "review round 2: late busy footer, pane revived, one follow-up at a time, limit false alarm, unreadable policy"
: >"$work/sent.log"
knobs_off; knob late 1.5; knob busy 0.3
out=$(dl --interactive --engine agy --kind research --notify %5 --dir "$repo" "$work/task.md"); idl=$(field "$out" id)
wait_sent 'turn=1'; sleep 2
check "an engine whose busy footer shows late is not a finished turn: the answer saved is the real one, notified once" \
  "$(has "$(cat "$work/state/delegate/$idl/answer-1.md")" 'STUB ANSWER agy to: Read TASK.md') $(grep -c 'turn=1' "$work/sent.log")" "yes 1"
pane_l=$(jq -r .pane "$work/state/delegate/$idl/meta.json")
tmux -L "$sock" respawn-pane -k -t "$pane_l" "sleep 100"
check "a pane brought back by the pane-died hook (same id and name, new process) is not the lane: gone" "$(bash "$delegate" msg "$idl" 'hello' 2>/dev/null)" "gone"
tmux -L "$sock" kill-window -t "$pane_l" 2>/dev/null; bash "$delegate" stop "$idl" >/dev/null 2>&1
: >"$work/sent.log"
out=$(dl --interactive --engine agy --kind research --notify %5 --dir "$repo" "$work/task.md"); idq=$(field "$out" id)
wait_sent 'turn=1'; sleep 2
r=$( { bash "$delegate" msg "$idq" 'first' 2>/dev/null & bash "$delegate" msg "$idq" 'second' 2>/dev/null & wait; } | sort | tr '\n' ' ')
check "two follow-ups at once: one goes in, the other is told a turn is pending (one watcher)" "$r" "not-idle:turn-pending sent "
sleep 4; bash "$delegate" stop "$idq" >/dev/null 2>&1
mode agy limit; : >"$work/sent.log"
out=$(dl --interactive --engine agy --kind research --notify %5 --dir "$repo" "$work/task.md"); idz=$(field "$out" id)
wait_sent 'status=limit'; mode agy ok
check "a lane that read as limited (maybe an answer that mentions one) can still be sent to, and keeps the reply" \
  "$(bash "$delegate" msg "$idz" 'carry on' 2>/dev/null) $([[ -s $work/state/delegate/$idz/answer.md ]] && echo reply)" "sent reply"
sleep 4; bash "$delegate" stop "$idz" >/dev/null 2>&1
n1=$(runs)
out=$(FLEET_AGY_LOCK="$work/no-lock.json" dl --interactive --engine agy --kind research --dir "$repo" "$work/task.md")
check "an interactive lane with the lock policy unreadable is refused and nothing starts" "$(field "$out" status) $(( $(runs) - n1 ))" "refused 0"

echo "review round 3: multibyte follow-up, launcher workspaces"
: >"$work/sent.log"
out=$(dl --interactive --engine agy --kind research --notify %5 --dir "$repo" "$work/task.md"); idu=$(field "$out" id)
wait_sent 'turn=1'; sleep 2; : >"$work/sent.log"
bash "$delegate" msg "$idu" "   $(printf 'a%.0s' $(seq 29))ééé tail" >/dev/null 2>&1
check "the prompt kept for anchoring is valid UTF-8 with no replacement character, however the cut fell" \
  "$(jq -r .prompt "$work/state/delegate/$idu/meta.json" | iconv -f UTF-8 -t UTF-8 >/dev/null 2>&1; echo $?) $(jq -r .prompt "$work/state/delegate/$idu/meta.json" | grep -c $'\xef\xbf\xbd')" "0 0"
wait_sent 'turn=2'
check "a follow-up with leading spaces, tagged for its turn, whose 40th byte falls inside a UTF-8 character still ends its turn (the answer is saved, not a timeout)" "$(has "$(sent)" 'status=ok turn=2') $(has "$(cat "$work/state/delegate/$idu/answer.md")" 'STUB ANSWER')" "yes yes"
sleep 3; bash "$delegate" stop "$idu" >/dev/null 2>&1

echo "review round 4: fail-closed secret reads, the echo rule, the anchored limit read"
# looks_secret fails closed on a grep error (an invalid pattern), as the real function is written
SECRET_RE='('
eval "$(grep '^looks_secret()' "$delegate")"
check "looks_secret treats a grep error as a secret, not as clean" "$(echo x | looks_secret && echo secret || echo clean)" "secret"
# shellcheck disable=SC2034 # read by the looks_secret function eval-ed from delegate.sh
SECRET_RE='x{9}' ; check "and a plain non-match as clean" "$(echo y | looks_secret && echo secret || echo clean)" "clean"
# a failing content scan refuses the snapshot
mkdir -p "$work/shim"
cat >"$work/shim/grep" <<EOS
#!/usr/bin/env bash
m=\$(cat "$work/shimmode" 2>/dev/null)
for a in "\$@"; do [[ \$a == "\$m" ]] && exit 2; done
exec $(command -v grep) "\$@"
EOS
chmod +x "$work/shim/grep"
n1=$(runs)
for flag in -rlaZE -rlaZP; do
  printf '%s' "$flag" >"$work/shimmode"
  out=$(PATH="$work/shim:$PATH" dl --engine agy --kind research --dir "$repo" "$work/task.md")
  check "a scan that errors ($flag) refuses the snapshot: nothing runs" "$(field "$out" status) $(( $(runs) - n1 ))" "refused 0"
done
rm -f "$work/shimmode"
# the watcher reads the limit anchored to the prompt: a long answer ending in a quoted line and a 429 is an answer
mode agy quote429; : >"$work/sent.log"
out=$(dl --interactive --engine agy --kind ci --notify %5 --dir "$repo" "$work/task.md"); idv=$(field "$out" id)
wait_sent 'status='
check "a long reply ending in a quoted line about a 429 is a finished turn, not a limit (the watcher passes the sent prompt)" "$(has "$(sent)" "$idv engine=agy status=ok turn=1")" "yes"
bash "$delegate" stop "$idv" >/dev/null 2>&1; mode agy ok
# a turn is over only when a NEW echo is on screen: the previous answer is never the new turn's
: >"$work/sent.log"
knobs_off; knob noecho 2; knob busy 0.3
out=$(dl --interactive --engine agy --kind research --notify %5 --dir "$repo" "$work/task.md"); idn=$(field "$out" id)
wait_sent 'turn=1'; sleep 3; : >"$work/sent.log"
bash "$delegate" msg "$idn" 'second prompt' >/dev/null 2>&1
wait_sent 'turn=2'
check "a second turn whose echo shows late is not answered with the first turn's text" "$(has "$(cat "$work/state/delegate/$idn/answer-2.md")" 'second prompt')$(has "$(cat "$work/state/delegate/$idn/answer-2.md")" 'to: Read TASK')" "yesno"
sleep 2; TRACEPARENT="00-$(printf 'd%.0s' {1..32})-$(printf 'e%.0s' {1..16})-01" bash "$delegate" stop "$idn" >/dev/null 2>&1
check "#702: a stop from another session is logged under the lane's own trace" \
  "$(jq -r --arg id "$idn" 'select(.id == $id and .message == "delegate lane stopped by request") | .trace_id' "$FLEET_STATE/log/fleet.log")" \
  "$(jq -r .trace_id "$work/state/delegate/$idn/meta.json")"

echo "review round 5: unique turn tags, short follow-ups, a timeout read"
knobs_off; knob noecho 1.5; knob busy 0.3; : >"$work/sent.log"
out=$(dl --interactive --engine agy --kind research --notify %5 --dir "$repo" "$work/task.md"); idt=$(field "$out" id)
wait_sent 'turn=1'; sleep 3; : >"$work/sent.log"
bash "$delegate" msg "$idt" $'\n\ncontinue' >/dev/null 2>&1; wait_sent 'turn=2'; sleep 3; : >"$work/sent.log"
bash "$delegate" msg "$idt" 'continue' >/dev/null 2>&1; wait_sent 'turn=3'
check "two follow-ups that open alike (one after a blank line) each get their own answer under a late echo: the tag makes them differ" \
  "$(has "$(cat "$work/state/delegate/$idt/answer-2.md")" '\[fleet:1\] continue')$(has "$(cat "$work/state/delegate/$idt/answer-3.md")" '\[fleet:2\] continue')$(has "$(cat "$work/state/delegate/$idt/answer-3.md")" '\[fleet:1\]')" "yesyesno"
jq -c '.turn = "0"' "$work/state/delegate/$idt/meta.json" >"$work/m.json" && cp "$work/m.json" "$work/state/delegate/$idt/meta.json"
: >"$work/sent.log"; bash "$delegate" msg "$idt" 'after a stall' >/dev/null 2>&1; wait_sent 'turn='
check "the tag counts sends, not answered turns: after a turn that did not count (a timeout) the next follow-up still gets a fresh tag" "$(jq -r .sends "$work/state/delegate/$idt/meta.json") $(has "$(cat "$work/state/delegate/$idt/answer-1.md")" '\[fleet:3\] after a stall')" "3 yes"
check "a follow-up over 700 bytes (counted in bytes, not characters) is refused" "$(bash "$delegate" msg "$idt" "$(printf 'é%.0s' $(seq 400))" >/dev/null 2>&1; echo $?)" "2"
check "a follow-up too long to echo whole is refused with the way out" "$(bash "$delegate" msg "$idt" "$(head -c 800 /dev/zero | tr '\0' z)" 2>&1 >/dev/null | grep -c 'task file')" "1"
sleep 3; bash "$delegate" stop "$idt" >/dev/null 2>&1; knobs_off
: >"$work/sent.log"; mode agy hang
out=$(FLEET_DELEGATE_TURN_TIMEOUT=3 dl --interactive --engine agy --kind research --notify %5 --dir "$repo" "$work/task.md"); idh=$(field "$out" id)
wait_sent 'status=timeout'
check "after a timeout the best-effort reply is saved, named in the notice, and read says so instead of showing a stale answer" \
  "$([[ -f $work/state/delegate/$idh/answer-unverified.md ]] && echo file) $(has "$(sent)" 'answer-unverified.md') $(has "$(bash "$delegate" read "$idh" 2>/dev/null)" 'timed out')" "file yes yes"
check "and that best-effort file is stamped an unverified lead, with its reason" "$(head -1 "$work/state/delegate/$idh/answer-unverified.md" | cut -c1-22)|$(has "$(cat "$work/state/delegate/$idh/answer-unverified.md")" 'Best effort after a timeout')" "> Unverified lead from|yes"
bash "$delegate" stop "$idh" >/dev/null 2>&1; mode agy ok

echo "review round 7: a wrapped echo (as agy draws it) is not the answer"
knobs_off; knob wrap 50; : >"$work/sent.log"
out=$(dl --interactive --engine agy --kind research --notify %5 --dir "$repo" "$work/task.md"); idw=$(field "$out" id)
wait_sent 'turn=1'; sleep 3; : >"$work/sent.log"
bash "$delegate" msg "$idw" "please check whether the service answers HTTP 429 to the second request and report wrapmarker-tail" >/dev/null 2>&1
wait_sent 'turn=2'
check "an echo wrapped onto indented lines is not part of the answer, and the HTTP 429 in it is no limit" \
  "$(has "$(cat "$work/state/delegate/$idw/answer-2.md")" 'STUB ANSWER') $(has "$(cat "$work/state/delegate/$idw/answer-2.md")" 'wrapmarker-tail') $(has "$(sent)" 'status=ok turn=2')" "yes no yes"
sleep 3; bash "$delegate" stop "$idw" >/dev/null 2>&1; knobs_off
knobs_off
echo "the shared policy"
check "the helper rules fit agy's 24000-byte limit" "$([[ $(stat -c %s "$root/hooks/klepsydra-engine-rules.md") -le 24000 ]] && echo fits)" "fits"
check "a person, course, team or account name appears in no shipped rule or policy" "$(cat "$root/hooks/klepsydra-engine-rules.md" "$root/hooks/klepsydra-agy-locked.json" | grep -cwE 'AJ|ajbar|RIT|CISC|Ben|makesense|Anthropic|Claude')" "0"

printf '\n%d passed, %d failed\n' "$pass" "$fail"
(( fail == 0 ))
