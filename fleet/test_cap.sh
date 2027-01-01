#!/usr/bin/env bash
# Tests for the worker cap (fleet/cap.sh) on every path that starts a
# worker or wakes a waiting one: launch.sh (hand launches, --force, two at
# once), fresh(), the resume service at a reset (continue and fresh after a
# long idle, six waiting), a move to the other account, fleet recover (and an
# unpaused agent), fleet send, fresh-now and the doctor's lines. Session files
# and a stand-in /proc make workers live; a private tmux server holds fake
# Claude Code panes (tests/fake_pane.py) where a path reads a screen.
# Run: make test-cap
#      bash fleet/test_cap.sh --mutate   each guard mutated in turn must turn a case red
set -uo pipefail
unset KERYX_VOICE COPILOT_HOME CLAUDE_CONFIG_DIR KLEPSYDRA_BACKGROUND WSL_DISTRO_NAME FLEET_MAX_WORKERS

here=$(cd "$(dirname "$0")" && pwd)

if [[ ${1:-} == --mutate ]]; then
  exec python3 -I -u - "$here" <<'PY'
import os, shutil, subprocess, sys, tempfile
here = sys.argv[1]
M = [
    ("check: the last slot shared", "  (( CAP_N < CAP_MAX ))\n}", "  (( CAP_N <= CAP_MAX ))\n}", "cap.sh"),
    ("check: always yes", "  (( CAP_N < CAP_MAX ))\n}", "  true\n}", "cap.sh"),
    ("check: a running worker not counted", '      counted[$n]=1\n      CAP_N=$((CAP_N + 1)) CAP_WHO+="${CAP_WHO:+, }$n ($p)"', '      counted[$n]=1\n      CAP_N=$((CAP_N + 0)) CAP_WHO+="${CAP_WHO:+, }$n ($p)"', "cap.sh"),
    ("check: the queue's tail goes first", "(( $(cap_rank \"$n\") < mine ))", "(( $(cap_rank \"$n\") > mine ))", "cap.sh"),
    ("check: a due waiting worker ahead ignored", "    elif [[ -n $name ]] && (( due <= now ))", "    elif false", "cap.sh"),
    ("rows: a parked worker counts as running", '      if cap_parked "$p" "$sid"; then\n        mt=', '      if false; then\n        mt=', "cap.sh"),
    ("rows: the orchestrator counts", '    [[ $name == "$FLEET_ORCH_NAME" || ( -n $sid && $sid == "$osid" ) ]] && continue', "    :", "cap.sh"),
    ("rows: another engine counts", "    [[ -z $eng || $eng == claude ]] || continue", "    :", "cap.sh"),
    ("rows: a gone session counts", '      if [[ $(row_state "$p" "$sid") != running ]]; then', '      if false; then', "cap.sh"),
    ("rows: any folder counts", '    [[ $(cap_folder "${acct:-$FLEET_DEFAULT_CONFIG}") == "$d" ]] || continue', "    :", "cap.sh"),
    ("check: reservations ignored", '    CAP_N=$((CAP_N + 1)) CAP_WHO+="${CAP_WHO:+, }$n (starting)"', "    :", "cap.sh"),
    ("check: a replacement in place counted twice", '[[ $r == "$d" && $n != "$name" && -z ${counted[$n]:-} ]]', '[[ $r == "$d" && $n != "$name" ]]', "cap.sh"),
    ("check: a replacement needs a slot", "  (( CAP_REPLACES )) && return 0\n", "", "cap.sh"),
    ("res: a dead launch keeps its slot", '&& [[ $(FLEET_PROC=/proc proc_start "$pid") == "$start" ]]; then', "; then", "cap.sh"),
    ("max: the folder's own line ignored", '  if [[ -n $mine ]]; then printf', '  if false; then printf', "cap.sh"),
    ("max: FLEET_MAX_WORKERS ignored", "  elif [[ ${FLEET_MAX_WORKERS:-} =~", "  elif false && [[ ${FLEET_MAX_WORKERS:-} =~", "cap.sh"),
    ("pick: no fallback to the default folder", '  printf \'%s\' "${dir:-$FLEET_DEFAULT_CONFIG}"', "  printf '%s' \"$dir\"", "cap.sh"),
    ("lock: none", '  if ! flock -w "${FLEET_CAP_LOCK_WAIT:-30}" "$fd"; then', "  if false; then", "cap.sh"),
    ("reserve: no cap", '  if (( !ok )) && [[ ${5:-0} != 1 ]]; then CAP_WHY=full; return 1; fi', "  :", "cap.sh"),
    ("reserve: --force ignored", '  if (( !ok )) && [[ ${5:-0} != 1 ]]; then', '  if (( !ok )); then', "cap.sh"),
    ("launch: no cap", '  if ! cap_reserve "$account" "$name" $$ "$replaces" "$forced"; then', "  if false; then", "launch.sh"),
    ("taken: another's launch of one name ignored", "    grep -qxF -- \"$d\"$'\\t'\"$1\" < <(cap_reservations) && ! cap_mine \"$pid\"; then", "    false; then", "cap.sh"),
    ("taken: the reserving parent's own launch refused", "&& ! cap_mine \"$pid\"; then", "; then", "cap.sh"),
    ("rows: a launch with no row uncounted", '    session_alive "$sid" || continue\n    printf', '    continue\n    printf', "cap.sh"),
    ("check: the doctor counts the queue as running", "    elif [[ -n $name ]] && (( due <= now ))", "    elif (( due <= now ))", "cap.sh"),
    ("resume: idle fresh lands where no slot was held", '"$name" "$brief" "" "$to"', '"$name" "$brief"', "resume-at-reset.sh"),
    ("resume: a failed idle fresh resumes in place into no slot", '&& ! cap_take "$(pane_config "$p")" "$a" "$p"; then', '&& false; then', "resume-at-reset.sh"),
    ("send: a failed write keeps the slot", '  cap_repark # the worker woken for it waits again', "  :", "send.sh"),
    ("send: a failed send keeps the slot", "  cap_repark # nothing started: it waits again", "  :", "send.sh"),
    ("launch: --force unlogged", '&& flog WARN "launch over the worker cap: forced"', '&& : "launch over the worker cap: forced"', "launch.sh"),
    ("launch: --force with no reason", '[[ $force != *[![:space:]]* || $force == -* ]]', "false", "launch.sh"),
    ("taken: a second session under one name", '      [[ $n == "$1" && $p != "${2:-}" ]] || continue', "      continue", "cap.sh"),
    ("launch: the orchestrator capped", 'if [[ $name != "$FLEET_ORCH_NAME" ]]; then\n  if ! cap_reserve', 'if true; then\n  if ! cap_reserve', "launch.sh"),
    ("check: the orchestrator capped", '  [[ $name == "$FLEET_ORCH_NAME" ]] && return 0\n  # Who runs is unknown', '  # Who runs is unknown', "cap.sh"),
    ("fresh: a cap refusal read as a failure", '  if [[ $out == "CAP: "* ]]; then\n    flog INFO "fresh session waits', '  if false; then\n    flog INFO "fresh session waits', "lib.sh"),
    ("resume: a parked worker resumes into no slot", '    if [[ -n $reg ]] && ! cap_take "$cfg" "$name" "$p"; then', "    if false; then", "resume-at-reset.sh"),
    ("resume: a move or fresh start takes no slot", '  if [[ -n $name ]] && ! cap_reserve "$to" "$name" $$ "$p"; then', "  if false; then", "resume-at-reset.sh"),
    ("resume: never parked", '  [[ -n $reg ]] && cap_park "$p"', '  [[ -z $reg ]] && cap_park "$p"', "resume-at-reset.sh"),
    ("recover: no check before the launch", '  cap_check "$cap_to" "$name" || cap_said=$(cap_said "$cap_to")', "  :", "recover.sh"),
    ("recover: registry order, not priority", "done <\"$REGISTRY\" | sort -n -k1,1 -k2,2 | cut -f3-)", "done <\"$REGISTRY\" | cut -f3-)", "recover.sh"),
    ("send: a parked worker woken over the cap", '  cap_take "$1" "$2" "$3" || { CAP_WHY=full; return 1; }', '  :', "cap.sh"),
    ("wake: a worker still at its limit woken", '  if (( CAP_DUE > ${FLEET_NOW:-$(date +%s)} )); then CAP_WHY=limit; return 1; fi', '  :', "cap.sh"),
    ("fresh-now: a parked worker cleared over the cap", '  if ! cap_wake "$account" "$name" "$p"; then', '  if false; then', "fresh-now.sh"),
    ("resume: tmux's order, not priority", '  # shellcheck disable=SC2086 # one pane id a word\n  for p in $(by_priority $panes); do fleet_stopped && break; one "$p"; done', '  for p in $panes; do fleet_stopped && break; one "$p"; done', "resume-at-reset.sh"),
    ("back: asked into no slot", "&& ! back_held \"$pref_id\" && (( pref_slot )); then", "&& ! back_held \"$pref_id\"; then", "resume-at-reset.sh"),
    ("back: a stopped worker refused for a slot never carries on", "back_held \"$pref_id\" || (( !pref_slot )); }", "back_held \"$pref_id\"; }", "resume-at-reset.sh"),
    ("res: pruned outside the lock", "  cap_reservations prune >/dev/null\n", "", "cap.sh"),
    ("resume: auto-continue left armed short of FRESH_AFTER_S", '    pane_locked "$p" t send-keys -t "$p" Escape || return\n    if (( at - NOW >= FRESH_AFTER_S )); then', '    if (( at - NOW >= FRESH_AFTER_S )); then\n    t send-keys -t "$p" Escape', "resume-at-reset.sh"),
    ("rows: a nested claude -p counts", "    [[ $p == %* ]] || continue\n", "", "cap.sh"),
    ("check: an unreadable session folder counts nobody", "  if { [[ -e $fd ]] || [[ -s $REGISTRY ]]; } && ! [[ -d $fd && -r", "  if false && ! [[ -d $fd && -r", "cap.sh"),
    ("rows: a worker whose file is gone uncounted", '        [[ ! -e $f && $sid =~ $UUID_RE && $(pane_claude "$p") == "$sid" ]] || continue', "        continue", "cap.sh"),
    ("rows: a turn since the mark ignored", "if (( ${at:-0} <= mt )); then", "if true; then", "cap.sh"),
    ("park: the mark not touched while it stays parked", '{ touch -- "$f"; return 0; }', "return 0", "cap.sh"),
    ("taken: a leftover old session bars the replacement", '      [[ -n ${2:-} && $from == loose ]] && continue\n', "", "cap.sh"),
    ("doctor: the default cap from the environment as given", '"no $(tilde "$CAP_CONF"): default cap $(cap_max "")"', '"no $(tilde "$CAP_CONF"): default cap ${FLEET_MAX_WORKERS:-$CAP_DEFAULT}"', "cap.sh"),
    ("resume: a CI alert typed into a parked worker", "  if (( !orch )) && [[ -z $limit && -z ${due[$p]:-} ]] && inbox_name=$(reg_field \"$p\" 2) && [[ -n $inbox_name ]] &&\n    msg=", "  if (( !orch )) && [[ -z $limit ]] && inbox_name=$(reg_field \"$p\" 2) && [[ -n $inbox_name ]] &&\n    msg=", "resume-at-reset.sh"),
    ("rows: a /clear successor counted twice", '    [[ ${row_at[$p]:-} == "$name" ]] && continue\n', "", "cap.sh"),
    ("check: an unreadable session file counts nobody", '      [[ $rsid =~ $UUID_RE && -e $fd/$rsid.json && ! -r $fd/$rsid.json ]] || continue', "      continue", "cap.sh"),
    ("check: an unreadable folder with no rows counts nobody", '  if { [[ -e $fd ]] || [[ -s $REGISTRY ]]; } && ! [[', '  if [[ -s $REGISTRY ]] && ! [[', "cap.sh"),
    ("rows: a /clear successor's turn read from the old session", '      session_alive "$sid" || live=$(row_successor "$p" "$sid") || live=$sid\n', "", "cap.sh"),
    ("check: an unreadable file on another folder blocks this one", '      [[ $rname != "$FLEET_ORCH_NAME" && $(cap_folder "${racct:-$FLEET_DEFAULT_CONFIG}") == "$d" ]] || continue\n', "", "cap.sh"),
    ("filter: the orchestrator's unreadable file blocks", '      [[ $rname != "$FLEET_ORCH_NAME" && $(cap_folder', '      [[ $(cap_folder', "cap.sh"),
    ("filter: folders compared as written", '&& $(cap_folder "${racct:-$FLEET_DEFAULT_CONFIG}") == "$d" ]] || continue\n      [[ $rsid', '&& ${racct:-$FLEET_DEFAULT_CONFIG} == "$d" ]] || continue\n      [[ $rsid', "cap.sh"),
    ("filter: a row with no folder is no folder's", '&& $(cap_folder "${racct:-$FLEET_DEFAULT_CONFIG}") == "$d" ]] || continue\n      [[ $rsid', '&& $(cap_folder "$racct") == "$d" ]] || continue\n      [[ $rsid', "cap.sh"),
    ("doctor: over the cap reads ok", "elif (( CAP_N > CAP_MAX )); then st=warn; fi", "elif false; then st=warn; fi", "cap.sh"),
]
bad = [(n, f) for n, a, _, f in M if open(os.path.join(here, f), encoding="utf-8").read().count(a) != 1]
for n, f in bad:
    print(f"  BAD       {n}: its text is not in {f} exactly once")
if bad:
    # All in the last line, the one a failed check shows.
    sys.exit("mutant texts out of date: " + "; ".join(f"{n} (in {f})" for n, f in bad))
if os.environ.get("CAP_MUTANT_TEXTS_ONLY"):
    print(f"{len(M)} mutant texts current")
    sys.exit(0)

def run(m):
    name, a, b, f = m
    d = tempfile.mkdtemp()
    try:
        dst = os.path.join(d, "fleet")
        shutil.copytree(here, dst, ignore=shutil.ignore_patterns("shards", "__pycache__"))
        p = os.path.join(dst, f)
        src = open(p, encoding="utf-8").read()
        open(p, "w", encoding="utf-8").write(src.replace(a, b))
        r = subprocess.run(["bash", os.path.join(dst, "test_cap.sh")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           env={**os.environ, "CAP_MUTATING": "1"})
        return name, r.returncode != 0
    finally:
        shutil.rmtree(d, ignore_errors=True)

# The unmutated copy first: red there, every mutant would read killed.
if run(("baseline", "", "", "cap.sh"))[1]:
    sys.exit("the unmutated copy fails: fix the harness before any mutant runs")
from concurrent.futures import ThreadPoolExecutor
killed = survived = 0
with ThreadPoolExecutor(max_workers=int(os.environ.get("CAP_MUTATE_JOBS", "4"))) as pool:
    for name, dead in pool.map(run, M):
        print(f"  {'killed   ' if dead else 'SURVIVED '} {name}")
        killed, survived = killed + dead, survived + (not dead)
print(f"{killed} killed, {survived} survived")
sys.exit(1 if survived else 0)
PY
fi

fake="$here/tests/fake_pane.py"
work=$(mktemp -d)
# shellcheck source=fleet/tests/isolate.sh
. "$here/tests/isolate.sh" && isolate "$work" CAP_MUTATING || exit 2 # never this machine's own fleet
export TZ=America/New_York
export FLEET_SOCK="cap-test-$$" FLEET_STATE="$work/state" FLEET_SESSION=fleet
export FLEET_HOOK_DIR="$work/claude" KLEPSYDRA_DIR="$work/klepsydra" XDG_CONFIG_HOME="$work/xdg"
export FLEET_DIR="$work/fleet-dir" FLEET_PRS=0 FLEET_LIVE_CONF=0 FLEET_VOICES=0 FLEET_BROWSERS=0 FLEET_KERYX="$work/no-keryx"
export KLEPSYDRA_STATE="$work/klepsydra-state" FLEET_SYSTEMD_BOOTED="$work/no-systemd"
export FLEET_TICK=0.1 FLEET_START_WAIT=4 FLEET_TURN_WAIT=6 FLEET_RC_WAIT=12
export FLEET_QUEUE_MD="$work/queue.md" FLEET_BRIEFING="$work/briefing" FLEET_HEADLESS_CONFIG="$work/no-api"
export FLEET_DEFAULT_CONFIG="$work/cfg-a" FLEET_DEFAULT_JSON="$work/cfg-a.json" FLEET_ACCOUNTS="$work/cfg-a $work/cfg-b"
export FLEET_SYSTEMCTL="$work/no-systemctl" FLEET_RCLONE="$work/no-rclone"
export FLEET_PROC="$work/proc" FLEET_BOOT_ID="$work/boot_id" FLEET_CAP_CONF="$work/state/cap.conf"
export FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/bin/launcher" FLEET_STAGGER_S=0
mkdir -p "$FLEET_STATE/log" "$KLEPSYDRA_DIR/fleet" "$KLEPSYDRA_DIR/accounts/a" "$KLEPSYDRA_DIR/accounts/b" "$FLEET_PROC" "$work/bin" "$work/cfg-a" "$work/cfg-b"
echo boot-1 >"$FLEET_BOOT_ID"
printf 'MemTotal: 10186856 kB\nMemAvailable: 5151140 kB\n' >"$work/meminfo"
export FLEET_MEMINFO="$work/meminfo"
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
cleanup() {
  tmux -L "$FLEET_SOCK" kill-server 2>/dev/null
  keep_logs; rm -rf -- "${work:?}"
}
trap cleanup EXIT
trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM
for fd in "/proc/$$/fd"/*; do n=${fd##*/}; (( n > 2 && n < 255 )) && eval "exec $n>&-"; done

pass=0 fail=0
check() {
  local name=$1 got=$2 want=$3
  if [[ "$got" == "$want" ]]; then
    pass=$((pass + 1)); printf '  ok   %s\n' "$name"
  else
    fail=$((fail + 1)); printf '  FAIL %s\n       want: %s\n       got:  %s\n' "$name" "$want" "$got"
    [[ -n ${GITHUB_ACTIONS:-} ]] && printf '::error file=fleet/test_cap.sh,line=%s,title=cap test failed::%s\n' "${BASH_LINENO[0]}" "${name//%/%25}"
  fi
}
has() { grep -qF -- "$2" <<<"$1" && echo yes || echo no; } # TEXT NEEDLE
nfiles() { find "$1" -mindepth 1 -maxdepth 1 -type f 2>/dev/null | wc -l; } # DIR

login() { # a|b
  local j=$work/cfg-$1/.claude.json
  [[ $1 == a ]] && j=$FLEET_DEFAULT_JSON
  : >"$work/cfg-$1/.credentials.json"
  jq -n --arg u "$1" '{oauthAccount: {accountUuid: $u}}' >"$j"
}
reading() { # ID LABEL FIVE_HOUR_PCT
  rm -f -- "$FLEET_STATE/limited/$1".*
  jq -n --arg l "$2" --argjson u "$3" --argjson r "$(( $(date +%s) + 3600 ))" \
    '{label: $l, windows: {five_hour: {used_percentage: $u, resets_at: $r}}}' >"$KLEPSYDRA_DIR/accounts/$1/s.json"
}

# A live worker: its session file (alive by the stand-in /proc) and its row.
n_sid=0
sid_for() { printf 'cccccccc-0000-4000-8000-%012d' "$1"; }
alive() { # SID PANE [ENGINE]: a live session file
  local pid=$((40000 + ${#1} + RANDOM % 9000))
  while [[ -e $FLEET_PROC/$pid ]]; do pid=$((pid + 1)); done
  mkdir -p "$FLEET_PROC/$pid"
  echo "$pid (claude) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 777$pid" >"$FLEET_PROC/$pid/stat"
  jq -cn --arg s "$1" --arg p "$2" --arg sock "/tmp/tmux-1/$FLEET_SOCK" --argjson pid "$pid" --argjson st "777$pid" --arg e "${3:-claude}" \
    '{v: 1, session_id: $s, ended: null, engine: $e, state: "working", tmux: {pane: $p, socket: $sock}, claude: {pid: $pid, start: $st}, host: {boot: "boot-1"}}' \
    >"$KLEPSYDRA_DIR/fleet/$1.json"
}
worker() { # NAME PANE FOLDER [ENGINE]: its session id in WSID
  n_sid=$((n_sid + 1)); WSID=$(sid_for "$n_sid")
  alive "$WSID" "$2" "${4:-claude}"
  printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$2" "$1" "$work/brief.src" "$WSID" "$work" "$3" >>"$REGISTRY"
}
# cap_check FOLDER NAME [PANE] as "yes|no COUNT", or with V_WHO=1 "yes|no WHO".
verdict() { local r=no; cap_check "$@" && r=yes; if [[ -n ${V_WHO:-} ]]; then echo "$r $CAP_WHO"; else echo "$r $CAP_N"; fi; }
reset_fleet() {
  : >"$REGISTRY"; rm -rf -- "${KLEPSYDRA_DIR:?}/fleet" "${FLEET_STATE:?}/cap" "$FLEET_CAP_CONF" "$FLEET_STATE/resume-state" "$FLEET_STATE/moves"
  mkdir -p "$KLEPSYDRA_DIR/fleet"; : >"$FLEET_LOG"
  local _
  tmux -L "$FLEET_SOCK" kill-server 2>/dev/null
  for _ in $(seq 50); do tmux -L "$FLEET_SOCK" has-session 2>/dev/null || break; sleep 0.1; done
  for _ in $(seq 5); do
    t new-session -d -s fleet -x 200 -y 50 "sleep 100000" 2>/dev/null
    t has-session -t fleet 2>/dev/null && return 0
    sleep 0.3
  done
  echo "reset_fleet: no tmux server" >&2
}
printf 'the brief body\n' >"$work/brief.src"
A=$work/cfg-a B=$work/cfg-b
logline() { jq -r --arg m "$1" "select(.message == \$m) | ${2:-.name}" "$FLEET_LOG" 2>/dev/null | sort | paste -sd' '; } # MESSAGE [JQ]

echo "cap.conf: the cap per folder"
reset_fleet
check "no cap.conf: 2" "$(cap_max "$A")" "2"
check "FLEET_MAX_WORKERS when cap.conf says nothing" "$(FLEET_MAX_WORKERS=4 cap_max "$A")" "4"
printf 'max * 1\nmax %s 3 # RIT, Heph 12-03\n' "${B/#$HOME/\~}" >"$FLEET_CAP_CONF"
check "max * beats FLEET_MAX_WORKERS" "$(FLEET_MAX_WORKERS=4 cap_max "$A")" "1"
check "a folder's own line beats max *, ~ read as home" "$(cap_max "$B/")" "3"
printf 'max * 0\nmax\nmax %s two\norder w1\norder\nlimit 4\n' "$A" >"$FLEET_CAP_CONF"
check "0 is a cap (no worker there)" "$(cap_max "$A")" "0"
check "bad lines are named, the good ones read" "$(cap_conf | cut -f1,2 | paste -sd' ')" "max	* bad	2 bad	3 order	w1 bad	5 bad	6"
check "the doctor warns about them" "$(cap_doctor | awk -F'\t' '$2 == "worker cap order" { print $1 }')" "warn"

printf 'max * 1\r\nmax %s 3\r\n' "$A" >"$FLEET_CAP_CONF"
check "a cap.conf saved on Windows (CRLF) reads the same" "$(cap_max "$A") $(cap_conf | grep -c '^bad')" "3 0"
mv "$REGISTRY" "$REGISTRY.away" 2>/dev/null
check "no panes.tsv: nobody runs, and nothing is said on stderr" "$(cap_check "$A" w 2>&1 && echo "yes $CAP_N")" "yes 0"
mv "$REGISTRY.away" "$REGISTRY" 2>/dev/null

echo "who counts"
reset_fleet
worker w1 %9001 "$A"; worker w2 %9002 "$A"; s2=$WSID
check "two running on a folder with cap 2: a third is refused" "$(verdict "$A" w3) $(cap_max "$A")" "no 2 2"
check "the refusal names who runs" "$(cap_check "$A" w3; cap_said "$A")" "$(tilde "$A") runs 2 of its cap of 2 workers: w1 (%9001), w2 (%9002)"
check "another folder is not counted" "$(verdict "$B" w3)" "yes 0"
worker heph %9010 "$A"
worker orch-row %9011 "$A"; echo "$WSID" >"$FLEET_STATE/orchestrator.session"
worker agy-w %9012 "$A" agy
printf '%s\tgone-w\t%s\tdddddddd-0000-4000-8000-000000000001\t%s\t%s\n' %9013 "$work/brief.src" "$work" "$A" >>"$REGISTRY"
check "the orchestrator (by name or record), another engine and a gone session do not count" "$(cap_check "$A" w3 || :; echo "$CAP_N")" "2"
rm -f -- "$FLEET_STATE/orchestrator.session"
check "a row with no folder is on the default" "$(printf '%s\tw4\t%s\t%s\t%s\n' %9014 "$work/brief.src" "$(sid_for 99)" "$work" >>"$REGISTRY"; alive "$(sid_for 99)" %9014; cap_check "$A" x || :; echo "$CAP_N")" "4"
reset_fleet
worker w1 %9001 "$A"; worker w2 %9002 "$A"; s2=$WSID
check "w1 replaced in its own pane adds nothing" "$(cap_check "$A" w1 %9001 && echo yes)" "yes"
check "a replacement in place adds nothing even over the cap" "$(worker w9 %9009 "$A"; verdict "$A" w1 %9001; awk -F'\t' '$2 != "w9"' "$REGISTRY" >"$REGISTRY.n"; mv "$REGISTRY.n" "$REGISTRY")" "yes 2"
check "the orchestrator is never capped" "$(verdict "$A" heph | cut -d' ' -f1)" "yes"
check "w1 started again elsewhere counts the other only" "$(verdict "$A" w1 %9999)" "yes 1"
cap_park %9002 "$s2" 100
check "a parked worker is waiting, not running" "$(FLEET_NOW=50 verdict "$A" w3) $(FLEET_NOW=50 cap_check "$A" w3; echo "waiting=$CAP_WAITING")" "yes 1 waiting=w2 (%9002)"
check "a park mark of another session means nothing" "$(cap_park %9001 "$s2" 100; FLEET_NOW=50 cap_check "$A" w3 || :; echo "$CAP_N")" "1"
cap_unpark %9001
printf 'order w2\norder w3\n' >"$FLEET_CAP_CONF"
check "a waiting worker whose turn came and who comes first is counted ahead" "$(FLEET_NOW=200 V_WHO=1 verdict "$A" w3)" "no w1 (%9001), w2 (%9002, waiting ahead)"
check "one that comes after is not" "$(printf 'order w3\norder w2\n' >"$FLEET_CAP_CONF"; FLEET_NOW=200 cap_check "$A" w3 && echo yes)" "yes"
check "nor one whose turn has not come" "$(printf 'order w2\n' >"$FLEET_CAP_CONF"; FLEET_NOW=50 cap_check "$A" w3 && echo yes)" "yes"
rm -f -- "$FLEET_CAP_CONF"; cap_unpark %9002

login a
jq -cn --arg s "$(sid_for 501)" '{fleet_name: "adhoc", account: {id: "a"}}' >"$work/extra.json"
alive "$(sid_for 501)" %9020
jq -cs '.[0] + .[1]' "$KLEPSYDRA_DIR/fleet/$(sid_for 501).json" "$work/extra.json" >"$work/s.json" && mv "$work/s.json" "$KLEPSYDRA_DIR/fleet/$(sid_for 501).json"
check "a session launch.sh started that no row names still counts (its agent name, its account)" "$(V_WHO=1 verdict "$A" w3)" "no w1 (%9001), w2 (%9002), adhoc (%9020)"
check "but not on another account" "$(login b; verdict "$B" w3)" "yes 0"
alive "$(sid_for 502)" "?"
jq -cs '.[0] + .[1] | .tmux = null' "$KLEPSYDRA_DIR/fleet/$(sid_for 502).json" "$work/extra.json" >"$work/s.json" && mv "$work/s.json" "$KLEPSYDRA_DIR/fleet/$(sid_for 502).json"
check "a claude -p a worker ran from its shell (no pane, its name inherited) is no second worker" "$(verdict "$A" w3)" "no 3"
rm -f -- "$KLEPSYDRA_DIR/fleet/$(sid_for 502).json"
printf '%s\t%s\t%s\t%s\n' %9020 adhoc x "$(sid_for 501)" >"$FLEET_STATE/finished.tsv"
check "nor once it is finished (fleet done)" "$(verdict "$A" w3)" "no 2"
rm -f -- "$FLEET_STATE/finished.tsv" "$KLEPSYDRA_DIR/fleet/$(sid_for 501).json" "$work"/cfg-?/.credentials.json
cap_park %9002 "$s2" 100
jq -c '.state = "working" | .state_at = (now + 60 | floor)' "$KLEPSYDRA_DIR/fleet/$s2.json" >"$work/s.json" && mv "$work/s.json" "$KLEPSYDRA_DIR/fleet/$s2.json"
check "a park mark the session outran (resumed by hand, service down) no longer parks it" "$(FLEET_NOW=50 verdict "$A" w3)" "no 2"
cap_unpark %9002
cap_park %9002 "$s2" 100; tnow=$(date +%s); touch -d "@$((tnow - 100))" "$(cap_mark %9002)"
jq -c --argjson at "$tnow" '.state = "error" | .state_at = $at' "$KLEPSYDRA_DIR/fleet/$s2.json" >"$work/s.json" && mv "$work/s.json" "$KLEPSYDRA_DIR/fleet/$s2.json"
check "a turn since the mark (one that failed at the limit) counts it as running until the next pass" "$(FLEET_NOW=50 verdict "$A" w3)" "no 2"
cap_park %9002 "$s2" 100
check "which parks it again: the mark is touched each pass it stays parked" "$(FLEET_NOW=50 verdict "$A" w3)" "yes 1"
cap_unpark %9002
chmod 000 "$KLEPSYDRA_DIR/fleet"
check "the session folder unreadable (/mnt/c gone): no start, and it says why" "$(V_WHO=1 verdict "$A" w3)" "no the session folder $(tilde "$KLEPSYDRA_DIR/fleet") cannot be read, so who runs is unknown"
check "and the doctor warns" "$(cap_doctor | awk -F'\t' 'NR == 1 { print $1 }')" "warn"
chmod 755 "$KLEPSYDRA_DIR/fleet"
mv "$REGISTRY" "$REGISTRY.keep"; : >"$REGISTRY"; chmod 000 "$KLEPSYDRA_DIR/fleet"
check "nor with no rows on record (launch.sh sessions no row names may run)" "$(verdict "$A" w3 | cut -d' ' -f1)" "no"
chmod 755 "$KLEPSYDRA_DIR/fleet"; mv "$REGISTRY.keep" "$REGISTRY"
chmod 000 "$KLEPSYDRA_DIR/fleet/$s2.json"
check "nor when a row's session file cannot be read" "$(V_WHO=1 verdict "$A" w3)" "no a session file in $(tilde "$KLEPSYDRA_DIR/fleet") cannot be read, so who runs is unknown"
check "an unreadable file of another folder's row does not block this one" "$(verdict "$B" w3)" "yes 0"
chmod 644 "$KLEPSYDRA_DIR/fleet/$s2.json"
printf '%s\theph\t%s\t%s\t%s\t%s\n' %9070 "$work/brief.src" "$(sid_for 507)" "$work" "$A" >>"$REGISTRY"; alive "$(sid_for 507)" %9070; chmod 000 "$KLEPSYDRA_DIR/fleet/$(sid_for 507).json"
unreadable() { V_WHO=1 verdict "$@" | grep -c 'cannot be read'; } # FOLDER NAME: 1 when refused for an unreadable file
check "nor does the orchestrator row's" "$(unreadable "$A" w3)" "0"
awk -F'\t' '$2 != "heph"' "$REGISTRY" >"$REGISTRY.n" && mv "$REGISTRY.n" "$REGISTRY"; rm -f -- "$KLEPSYDRA_DIR/fleet/$(sid_for 507).json"
printf '%s\tw7\t%s\t%s\t%s\t\n' %9071 "$work/brief.src" "$(sid_for 508)" "$work" >>"$REGISTRY"; alive "$(sid_for 508)" %9071; chmod 000 "$KLEPSYDRA_DIR/fleet/$(sid_for 508).json"
check "a row with no folder column is the default folder's: its unreadable file blocks it" "$(unreadable "$A" w3)" "1"
awk -F'\t' '$2 != "w7"' "$REGISTRY" >"$REGISTRY.n" && mv "$REGISTRY.n" "$REGISTRY"; rm -f -- "$KLEPSYDRA_DIR/fleet/$(sid_for 508).json"
printf '%s\tw8\t%s\t%s\t%s\t%s/\n' %9072 "$work/brief.src" "$(sid_for 509)" "$work" "$A" >>"$REGISTRY"; alive "$(sid_for 509)" %9072; chmod 000 "$KLEPSYDRA_DIR/fleet/$(sid_for 509).json"
check "and one written with a trailing slash is the same folder" "$(unreadable "$A" w3)" "1"
awk -F'\t' '$2 != "w8"' "$REGISTRY" >"$REGISTRY.n" && mv "$REGISTRY.n" "$REGISTRY"; rm -f -- "$KLEPSYDRA_DIR/fleet/$(sid_for 509).json"
chmod 000 "$KLEPSYDRA_DIR/fleet/$s2.json"
chmod 644 "$KLEPSYDRA_DIR/fleet/$s2.json"
pp=$(t new-window -d -P -F '#{pane_id} #{pane_pid}' -t fleet: "sleep 600")
printf '%s\tgone-file\t%s\t%s\t%s\t%s\n' "${pp% *}" "$work/brief.src" "$(sid_for 503)" "$work" "$A" >>"$REGISTRY"
mkdir -p "$FLEET_PROC/${pp#* }"; printf 'claude\0--session-id\0%s\0' "$(sid_for 503)" >"$FLEET_PROC/${pp#* }/cmdline"
check "a worker whose session file is gone still counts while its pane's claude names its session" "$(verdict "$A" w3)" "no 3"
printf 'claude\0--session-id\0%s\0' "$(sid_for 504)" >"$FLEET_PROC/${pp#* }/cmdline"
check "not when the pane runs another session" "$(verdict "$A" w3)" "no 2"
awk -F'\t' '$2 != "gone-file"' "$REGISTRY" >"$REGISTRY.n" && mv "$REGISTRY.n" "$REGISTRY"; t kill-pane -t "${pp% *}"
cap_park %9002 "$s2" 100
jq -c '.state = "error" | .state_at = 1 | .background = [{id: "b1", kind: "bash"}]' "$KLEPSYDRA_DIR/fleet/$s2.json" >"$work/s.json" && mv "$work/s.json" "$KLEPSYDRA_DIR/fleet/$s2.json"
check "a parked worker with background work waits while its limit holds" "$(FLEET_NOW=50 verdict "$A" w3)" "yes 1"
check "once due it queues by priority like any other: ahead of a lower one" "$(FLEET_NOW=200 verdict "$A" w3)" "no 2"
check "and not ahead of a higher one" "$(printf 'order w3\n' >"$FLEET_CAP_CONF"; FLEET_NOW=200 verdict "$A" w3; rm -f "$FLEET_CAP_CONF")" "yes 1"
check "nor exempt as a replacement of its own pane: it needs a slot" "$(printf 'max * 1\n' >"$FLEET_CAP_CONF"; FLEET_NOW=200 verdict "$A" w2 %9002; rm -f "$FLEET_CAP_CONF")" "no 1"
jq -c '.background = []' "$KLEPSYDRA_DIR/fleet/$s2.json" >"$work/s.json" && mv "$work/s.json" "$KLEPSYDRA_DIR/fleet/$s2.json"
cap_unpark %9002
spid=$(t display -p '#{pid}'); mkdir -p "$FLEET_PROC/$spid"; echo "$spid (tmux) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 100" >"$FLEET_PROC/$spid/stat"
login a
s1=$(awk -F'\t' '$2 == "w1" { print $4 }' "$REGISTRY")
jq -c --arg y "$(sid_for 506)" '.session_id = $y | .fleet_name = "w1" | .account = {id: "a"}' "$KLEPSYDRA_DIR/fleet/$s1.json" >"$KLEPSYDRA_DIR/fleet/$(sid_for 506).json"
cp "$KLEPSYDRA_DIR/fleet/$s1.json" "$work/s1.keep"
jq -c '.ended = {reason: "clear", at: 1000} | .fleet_name = "w1" | .account = {id: "a"}' "$work/s1.keep" >"$KLEPSYDRA_DIR/fleet/$s1.json"
check "a worker after /clear (its launch id ended, its new session in its pane) counts once" "$(verdict "$A" w3)" "no 2"
cap_park %9001 "$s1" 100
check "parked after the /clear (the mark names the row's session), it waits" "$(FLEET_NOW=50 verdict "$A" w3)" "yes 1"
check "and at its reset, a full account refuses its wake" "$(printf 'max * 2\n' >"$FLEET_CAP_CONF"; worker w9 %9019 "$A"; FLEET_NOW=200 cap_take "$A" w1 %9001 && echo woke || echo held; awk -F'\t' '$2 != "w9"' "$REGISTRY" >"$REGISTRY.n"; mv "$REGISTRY.n" "$REGISTRY"; rm -f "$FLEET_CAP_CONF")" "held"
jq -c '.state_at = (now + 60 | floor)' "$KLEPSYDRA_DIR/fleet/$(sid_for 506).json" >"$work/s.json" && mv "$work/s.json" "$KLEPSYDRA_DIR/fleet/$(sid_for 506).json"
check "a turn of the new session since the mark: it runs" "$(FLEET_NOW=50 verdict "$A" w3)" "no 2"
cap_unpark %9001
cp "$work/s1.keep" "$KLEPSYDRA_DIR/fleet/$s1.json"; rm -f -- "$KLEPSYDRA_DIR/fleet/$(sid_for 506).json" "$work"/cfg-?/.credentials.json
sleep 30 & owner=$!
alive "$(sid_for 505)" %9030
jq -cs '.[0] + .[1] | .fleet_name = "w1"' "$KLEPSYDRA_DIR/fleet/$(sid_for 505).json" "$work/extra.json" >"$work/s.json" && mv "$work/s.json" "$KLEPSYDRA_DIR/fleet/$(sid_for 505).json"
login a
check "an old session left beside a row (a failed retire) does not bar the row's own replacement" "$(cap_reserve "$A" w1 "$owner" %9001 && echo yes; cap_release w1 "$owner")" "yes"
check "but bars a second hand launch of that name" "$(cap_reserve "$A" w1 "$owner" || echo "no $CAP_WHY")" "no running"
rm -f -- "$KLEPSYDRA_DIR/fleet/$(sid_for 505).json" "$work"/cfg-?/.credentials.json; kill "$owner"; wait "$owner" 2>/dev/null

echo "reservations"
reset_fleet
worker w1 %9001 "$A"
sleep 30 & owner=$!
check "a reservation takes the last slot" "$(cap_reserve "$A" r1 "$owner" && echo yes) $(V_WHO=1 verdict "$A" r2)" "yes no w1 (%9001), r1 (starting)"
check "its own name's reservation is not counted against it" "$(cap_check "$A" r1 && echo yes)" "yes"
kill "$owner"; wait "$owner" 2>/dev/null
check "a launch that died frees its slot" "$(verdict "$A" r2)" "yes 1"
check "its file goes at the next reservation, under the lock" "$(nfiles "$FLEET_STATE/cap/res") $(cap_reserve "$A" r3 $$; nfiles "$FLEET_STATE/cap/res")" "1 1"
cap_release r3 $$
sleep 30 & owner=$!
cap_reserve "$A" w1 "$owner" %9001 >/dev/null
check "a running worker replaced in place is counted once" "$(verdict "$A" r2)" "yes 1"
cap_release w1 999999
check "a release names its owner" "$(nfiles "$FLEET_STATE/cap/res")" "1"
cap_release w1 "$owner"; kill "$owner"; wait "$owner" 2>/dev/null
check "and goes" "$(nfiles "$FLEET_STATE/cap/res")" "0"

echo "launch.sh: the hand launch"
reset_fleet
cat >"$work/bin/launcher" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$KLEPSYDRA_CLAUDE" >>"$work/launched"
sleep "\${LAUNCHER_SLEEP:-0}"
exit 1
EOF
chmod +x "$work/bin/launcher"
launch() { bash "$here/launch.sh" "$@" 2>"$work/launch.err"; }
worker w1 %9001 "$A"; worker w2 %9002 "$A"
: >"$work/launched"
out=$(FLEET_ACCOUNT=$A launch w3 "$work/brief.src"); rc=$?
check "a third launch on a full account is refused (exit 2), naming who runs" "$rc $out" "2 CAP: $(tilde "$A") runs 2 of its cap of 2 workers: w1 (%9001), w2 (%9002)"
check "and says so on stderr with the way out" "$(has "$(cat "$work/launch.err")" "pass --force REASON first")" "yes"
check "nothing was launched, and no reservation is left" "$(wc -l <"$work/launched") $(nfiles "$FLEET_STATE/cap/res")" "0 0"
check "the refusal is logged with the names" "$(logline "launch refused: the worker cap" '[.name, .running, .cap, .who] | join("|")')" "w3|2|2|w1 (%9001), w2 (%9002)"
out=$(FLEET_ACCOUNT=$A launch --force "AJ asked for a third" w3 "$work/brief.src"); rc=$?
check "--force REASON launches anyway" "$(wc -l <"$work/launched")" "1"
check "and logs the reason and who ran" "$(logline "launch over the worker cap: forced" '[.reason, .running] | join("|")')" "AJ asked for a third|2"
check "--force with no reason is refused" "$(FLEET_ACCOUNT=$A launch --force w3 "$work/brief.src"; echo $?) $(FLEET_ACCOUNT=$A launch --force= w3 "$work/brief.src"; echo $?) $(wc -l <"$work/launched")" "2 2 1"
( FLEET_ACCOUNT=$A FLEET_SETTINGS='' LAUNCHER_SLEEP=3 launch heph "$work/brief.src" >/dev/null ) &
heph_launch=$!
# Once the launcher runs, the launch is past the point a worker's reserves its slot.
for _ in $(seq 100); do (( $(wc -l <"$work/launched") >= 2 )) && break; sleep 0.1; done
awk -F'\t' '$2 != "w2"' "$REGISTRY" >"$REGISTRY.n" && mv "$REGISTRY.n" "$REGISTRY"
check "while the orchestrator launches he holds no slot" "$(verdict "$A" w3)" "yes 1"
wait "$heph_launch"
worker w2 %9002 "$A"
check "the orchestrator is no worker: his launch is not capped" "$(wc -l <"$work/launched")" "2"
out=$(FLEET_ACCOUNT=$B launch w1 "$work/brief.src"); rc=$?
check "a name already running is refused, so its old session is never left uncounted" "$rc $out" "2 launch refused: w1 already runs in %9001"
sleep 30 & other=$!
cap_locked cap_write_res "$B" r9 "$other"
out=$(FLEET_ACCOUNT=$B launch r9 "$work/brief.src"); rc=$?
check "a name another process is starting is refused too" "$rc $out" "2 launch refused: r9 already is being started (pid $other)"
: >"$work/launched"
( cap_reserve "$B" pz "$BASHPID"; FLEET_ACCOUNT=$B launch pz "$work/brief.src" >/dev/null )
check "but the launch its own parent reserved for (the resume service's move) takes the slot over" "$(wc -l <"$work/launched")" "1"
kill "$other"; wait "$other" 2>/dev/null
printf '%s\t1\t%s\t%s\t%s\t%s\n' %9050 "$work/brief.src" "$(sid_for 50)" "$work" "$B" >>"$REGISTRY"; alive "$(sid_for 50)" %9050
out=$(FLEET_ACCOUNT=$B launch 01 "$work/brief.src"); rc=$?
check "names are compared as text: 01 is not 1" "$(has "$out" "already runs")" "no"
awk -F'\t' '$2 "" != "1"' "$REGISTRY" >"$REGISTRY.n" && mv "$REGISTRY.n" "$REGISTRY"
login a; login b; reading a Personal 10; reading b RIT 10
out=$(launch w3 "$work/brief.src")
check "with no account named, a full account is skipped for one with a slot" "$(has "$(tail -1 "$work/launched")" "CLAUDE_CONFIG_DIR=$B")" "yes"
rm -f -- "$work"/cfg-?/.credentials.json
: >"$work/launched"; worker w3 %9003 "$B"
( FLEET_ACCOUNT=$B LAUNCHER_SLEEP=6 launch r1 "$work/brief.src" >"$work/race1" ) &
( FLEET_ACCOUNT=$B LAUNCHER_SLEEP=6 launch r2 "$work/brief.src" >"$work/race2" ) &
wait
check "two launches at once for the last slot: one starts, one is refused" "$(wc -l <"$work/launched") $(cat "$work/race1" "$work/race2" | grep -c '^CAP: ')" "1 1"

echo "fresh(): a replacement over the cap"
reset_fleet
p=$(t new-window -d -P -F '#{pane_id}' -t fleet: "python3 -I $fake $work/fr.json $work/fr.log"); printf '{"above":["work"]}' >"$work/fr.json"; sleep 0.6
worker fr "$p" "$A"
printf '#!/usr/bin/env bash\necho "CAP: full up"\nexit 2\n' >"$work/launch-cap.sh"
rc=$(LAUNCH=$work/launch-cap.sh bash -c '. "'"$here"'/lib.sh"; fresh "$1" fr "'"$work"'/brief.src" why "'"$B"'" >/dev/null 2>&1; echo $?' _ "$p")
check "a launch the cap refused is rc 6 (it waits), never a failure that resumes in place" "$rc" "6"
check "and the old pane is kept" "$(fleet_panes | grep -c -- "$p")" "1"

echo "the resume service at a reset: six waiting, cap 2"
LIMIT='  ⎿  You'"'"'ve hit your session limit · resets 1:10pm (America/New_York)'
noon=$(date -d '2026-10-28 12:00' +%s)
six() { # FOLDER
  local i p
  for i in 1 2 3 4 5 6; do
    printf '{"above":["%s","%s"],"on_submit":"busy"}' "${SIX_TOP:-work}" "$LIMIT" >"$work/w$i.json"; : >"$work/w$i.log"
    p=$(t new-window -d -P -F '#{pane_id}' -t fleet: "python3 -I $fake $work/w$i.json $work/w$i.log")
    eval "P$i=$p"
    worker "w$i" "$p" "$1"
  done
  sleep 0.8
}
resumed() { local i out=""; for i in 1 2 3 4 5 6; do grep -q 'SUBMIT The usage limit has reset' "$work/w$i.log" && out+="w$i "; done; printf '%s' "${out% }"; }
resume() { FLEET_NOW=$1 FRESH_AFTER_S=${FRESH_S:-999999} MOVE_MIN_S=${MOVE_S:-900} FLEET_MAX_MOVES=10 bash "$here/resume-at-reset.sh" --once 2>/dev/null; }
reset_fleet; six "$A"
printf 'max * 2\norder w5\norder w2\norder w6\n' >"$FLEET_CAP_CONF"
resume "$noon"
check "each limited worker is parked, so none counts as running before its reset" "$(nfiles "$FLEET_STATE/cap/parked") $(FLEET_NOW=$noon verdict "$A" x)" "6 yes 0"
resume $((noon + 4330))
check "at the reset only two resume, highest priority first (order lines, then panes.tsv)" "$(resumed)" "w2 w5"
check "the other four wait their turn, logged" "$(logline "waits its turn under the worker cap")" "w1 w3 w4 w6"
check "and stay parked" "$(nfiles "$FLEET_STATE/cap/parked")" "4"
awk -F'\t' '$2 != "w5"' "$REGISTRY" >"$REGISTRY.n" && mv "$REGISTRY.n" "$REGISTRY"; t kill-pane -t "$P5"
resume $((noon + 4400))
check "when one finishes, the next in order takes its slot" "$(resumed)" "w2 w5 w6"
resume $((noon + 4500))
check "and no more" "$(resumed)" "w2 w5 w6"
printf '{"above":["work"],"on_submit":"busy"}' >"$work/w1.json"; sleep 0.4
mkdir -p "$FLEET_STATE/inbox/w1"; printf 'ci-red: fix the branch\n' >"$FLEET_STATE/inbox/w1/1.txt"
resume $((noon + 4600))
check "a CI alert never wakes a worker the cap holds, its banner cleared at the reset" "$(grep -c 'ci-red' "$work/w1.log") $(nfiles "$FLEET_STATE/inbox/w1")" "0 1"

echo "the resume service: the queue's head goes first though later ones have background work"
reset_fleet; six "$A"
printf 'max * 2\norder w1\norder w2\norder w3\norder w4\n' >"$FLEET_CAP_CONF"
resume "$noon"
for i in 3 4; do f=$KLEPSYDRA_DIR/fleet/$(awk -F'\t' -v n="w$i" '$2 == n { print $4 }' "$REGISTRY").json
  jq -c '.background = [{id: "b", kind: "bash"}]' "$f" >"$work/s.json" && mv "$work/s.json" "$f"; done
resume $((noon + 4330))
check "w3 and w4 with background work out: w1 and w2 still resume first" "$(resumed)" "w1 w2"

echo "the resume service: Claude Code's own auto-continue is cancelled"
reset_fleet
acnow=$(date +%s)
printf '{"above":["work","%s"],"below":["Continuing automatically at %s · esc to cancel"]}' "$LIMIT" "$(date -d "@$((acnow + 1800))" '+%-I:%M%P')" >"$work/ac.json"; : >"$work/ac.log"
p=$(t new-window -d -P -F '#{pane_id}' -t fleet: "python3 -I $fake $work/ac.json $work/ac.log"); sleep 0.6
worker ac "$p" "$A"; worker a1 %9901 "$A"; worker a2 %9902 "$A"
FRESH_S=3300 resume "$acnow"
check "armed 30 min out on a full account: cancelled, so the reset's resume goes through the cap" "$(grep -c '^ESC' "$work/ac.log") $(logline "cancelled the built-in auto-continue: the resume at the reset waits for a slot under the worker cap" .pane)" "1 $p"

echo "the resume service: fresh sessions after a long idle"
reset_fleet; SIX_TOP="⏺ Done. done 11:50 AM" six "$A"
printf 'max * 2\norder w4\norder w3\n' >"$FLEET_CAP_CONF"
# shellcheck disable=SC2016 # the stub's $1 is its own
printf '#!/usr/bin/env bash\necho "$1" >>%q\necho "$FLEET_ACCOUNT" >>%q\n' "$work/idle-launched" "$work/idle-accounts" >"$work/launch-idle.sh"; : >"$work/idle-launched"; : >"$work/idle-accounts"
FRESH_S=60 LAUNCH=$work/launch-idle.sh resume "$noon"
FRESH_S=60 LAUNCH=$work/launch-idle.sh resume $((noon + 4330))
check "six idle past an hour at a reset: two fresh launches, the queue's head" "$(sort "$work/idle-launched" | paste -sd' ')" "w3 w4"
check "each lands on the folder its slot was reserved on" "$(sort -u "$work/idle-accounts")" "$A"
check "and four wait" "$(logline "waits its turn under the worker cap" '.what' | tr ' ' '\n' | sort -u | paste -sd' ') $(logline "waits its turn under the worker cap" | wc -w)" "idle 4"
check "no reservation outlives its move" "$(nfiles "$FLEET_STATE/cap/res")" "0"

echo "the resume service: a spill to the other account keeps the priority order"
reset_fleet; SIX_TOP="⏺ Done. done 11:50 AM" six "$A"
login a; login b; reading a Personal 10; reading b RIT 10
printf 'max * 2\norder w5\norder w2\norder w6\n' >"$FLEET_CAP_CONF"
: >"$work/idle-launched"; : >"$work/idle-accounts"
MOVE_S=999999 FRESH_S=60 LAUNCH=$work/launch-idle.sh resume "$noon"
MOVE_S=999999 FRESH_S=60 LAUNCH=$work/launch-idle.sh resume $((noon + 4330))
check "A full, two spill to B: the next in order (w6), then panes.tsv's first (w1), never a later one" "$(sort "$work/idle-launched" | paste -sd' ')" "w1 w2 w5 w6"
check "two land on each account" "$(sort "$work/idle-accounts" | uniq -c | awk '{ print $1 }' | paste -sd' ')" "2 2"

echo "the resume service: a failed spill never resumes in place over the cap"
reset_fleet
reading a Personal 10; reading b RIT 10
printf '{"above":["⏺ Done. done 11:50 AM","%s"],"on_submit":"busy"}' "$LIMIT" >"$work/sp.json"; : >"$work/sp.log"
p=$(t new-window -d -P -F '#{pane_id}' -t fleet: "python3 -I $fake $work/sp.json $work/sp.log"); sleep 0.6
worker sp "$p" "$A"; worker a1 %9601 "$A"; worker a2 %9602 "$A"
printf 'max * 2\n' >"$FLEET_CAP_CONF"
# shellcheck disable=SC2016 # the stub's variable is its own
printf '#!/usr/bin/env bash\necho "$FLEET_ACCOUNT" >>%q\n' "$work/sp-launched" >"$work/launch-fail.sh"; : >"$work/sp-launched"
MOVE_S=999999 FRESH_S=60 LAUNCH=$work/launch-fail.sh resume "$noon"
MOVE_S=999999 FRESH_S=60 LAUNCH=$work/launch-fail.sh resume $((noon + 4330))
check "its fresh session tried on B, the folder with a slot" "$(cat "$work/sp-launched")" "$B"
check "that launch failing, it is not resumed in place on full A" "$(grep -c 'SUBMIT The usage limit has reset' "$work/sp.log")" "0"
check "it waits, logged" "$(logline "waits its turn under the worker cap" '[.name, .what] | join(" ")')" "sp resume"

echo "the resume service: back to the preferred account only into a slot"
# shellcheck disable=SC2016 # the stub's variables are its own
printf '#!/usr/bin/env bash\necho "$FLEET_ACCOUNT $1" >>%q\n' "$work/moved" >"$work/launch-move.sh"; : >"$work/moved"
reset_fleet
reading a Personal 10; reading b RIT 10
printf '{"above":["⏺ Done. done 11:50 AM"],"on_submit":"none"}' >"$work/bk.json"; : >"$work/bk.log"
p=$(t new-window -d -P -F '#{pane_id}' -t fleet: "python3 -I $fake $work/bk.json $work/bk.log"); sleep 0.6
worker bk "$p" "$B"; bsid=$WSID
jq -c '.state = "done" | .reason = null | .background = []' "$KLEPSYDRA_DIR/fleet/$bsid.json" >"$work/s.json" && mv "$work/s.json" "$KLEPSYDRA_DIR/fleet/$bsid.json"
worker a1 %9701 "$A"; worker a2 %9702 "$A"
: >"$work/moved"
LAUNCH=$work/launch-move.sh resume "$noon"; LAUNCH=$work/launch-move.sh resume $((noon + 60))
check "A has room but no slot: the worker on B is neither moved nor asked" "$(wc -l <"$work/moved") $(grep -c '^SUBMIT' "$work/bk.log")" "0 0"
awk -F'\t' '$2 != "a2"' "$REGISTRY" >"$REGISTRY.n" && mv "$REGISTRY.n" "$REGISTRY"
LAUNCH=$work/launch-move.sh resume $((noon + 120))
check "with a slot there it moves back" "$(cat "$work/moved")" "$A bk"
reset_fleet; rm -f -- "$FLEET_STATE/back-room-since"
reading a Personal 10; reading b RIT 10
printf '{"above":["⏺ Done. done 11:50 AM"],"on_submit":"none"}' >"$work/bk.json"; : >"$work/bk.log"
p=$(t new-window -d -P -F '#{pane_id}' -t fleet: "python3 -I $fake $work/bk.json $work/bk.log"); sleep 0.6
worker bk "$p" "$B"; bsid=$WSID
said() { # REPLY AT: the worker's turn ended with a background shell left and REPLY at AT
  jq -c --arg r "$1" --argjson at "$2" '.state = "working" | .reason = "background" | .background = [{id: "w1", kind: "bash"}]
    | .reply = {text: $r, at: $at} | .prompt = {at: 1} | .turn_at = ($at - 5)' "$KLEPSYDRA_DIR/fleet/$bsid.json" >"$work/s.json" && mv "$work/s.json" "$KLEPSYDRA_DIR/fleet/$bsid.json"
}
said "Watching the job." "$noon"
: >"$work/moved"
LAUNCH=$work/launch-move.sh resume "$noon"; LAUNCH=$work/launch-move.sh resume $((noon + 300))
check "with a slot on A, a worker with background work is asked to stop and answer READY-TO-MOVE" "$(grep -c '^SUBMIT Your preferred account' "$work/bk.log")" "1"
worker a1 %9801 "$A"; worker a2 %9802 "$A"
said "READY-TO-MOVE" $((noon + 330))
LAUNCH=$work/launch-move.sh resume $((noon + 360))
check "A filling up meanwhile, the stopped worker is told to carry on, not left idle" "$(grep -c '^SUBMIT The move back to .* the worker cap holds it' "$work/bk.log") $(wc -l <"$work/moved")" "1 0"
rm -f -- "$work"/cfg-?/.credentials.json

echo "the resume service: a move to the other account"
reset_fleet
login a; login b; reading a Personal 100; reading b RIT 10
printf '{"above":["⏺ Done. done 11:50 AM","%s"]}' "$LIMIT" >"$work/mv.json"; : >"$work/mv.log"
p=$(t new-window -d -P -F '#{pane_id}' -t fleet: "python3 -I $fake $work/mv.json $work/mv.log"); sleep 0.6
worker mv "$p" "$A"; worker b1 %9101 "$B"; worker b2 %9102 "$B"
LAUNCH=$work/launch-move.sh resume "$noon"
check "no move onto an account at its cap" "$(wc -l <"$work/moved")" "0"
check "the pane waits for its own reset instead, logged" "$(logline "waits its turn under the worker cap" '[.name, .what] | join(" ")')" "mv limit"
awk -F'\t' '$2 != "b2"' "$REGISTRY" >"$REGISTRY.n" && mv "$REGISTRY.n" "$REGISTRY"
LAUNCH=$work/launch-move.sh resume $((noon + 60))
check "with a slot there, it moves" "$(cat "$work/moved")" "$B mv"
rm -f -- "$work"/cfg-?/.credentials.json

echo "fleet recover and fleet unpause"
reset_fleet
worker r1 %9201 "$A"
for g in g1 g2 g3; do printf -- '-\t%s\t%s\t\t%s\t%s\n' "$g" "$work/brief.src" "$work" "$A" >>"$REGISTRY"; done
printf 'max * 2\norder g3\n' >"$FLEET_CAP_CONF"
cat >"$work/launch-rec.sh" <<EOF
#!/usr/bin/env bash
. "$here/lib.sh"
sid=\$(cat /proc/sys/kernel/random/uuid)
pane=%98\$RANDOM
FLEET_PROC=$work/proc
$(declare -f alive)
alive "\$sid" "\$pane"
awk -F'\t' -v OFS='\t' -v n="\$1" -v p="\$pane" -v s="\$sid" '\$2 == n { \$1 = p; \$4 = s } { print }' "\$REGISTRY" >"\$REGISTRY.n" && mv "\$REGISTRY.n" "\$REGISTRY"
echo "\$1" >>"$work/recovered"
echo "pane=\$pane session=\$sid account=$A avail=1MiB brief=started"
EOF
: >"$work/recovered"
out=$(LAUNCH=$work/launch-rec.sh bash "$here/recover.sh" --no-orchestrator 2>/dev/null)
check "recover starts the gone agents up to the cap, in priority order" "$(paste -sd' ' "$work/recovered")" "g3"
check "the rest wait, said and logged, never NOT STARTED" "$(grep -c '^waiting: g[12] ' <<<"$out") $(grep -c 'NOT STARTED' <<<"$out") $(logline "recovery waits its turn under the worker cap")" "2 0 g1 g2"
check "their rows stay for a later recover" "$(awk -F'\t' '$1 == "-"' "$REGISTRY" | cut -f2 | paste -sd' ')" "g1 g2"
awk -F'\t' '$2 != "g1"' "$REGISTRY" >"$REGISTRY.n" && mv "$REGISTRY.n" "$REGISTRY"
printf 'g1\tPAUSED 12-03 00:43: for the cap\t%s\tg1\t%s\t%s\t%s\t%s\n' %9 "$work/brief.src" "$(sid_for 77)" "$work" "$A" >"$FLEET_STATE/paused.tsv"
check "unpause says it waits for a slot" "$(bash "$here/fleet" unpause g1 2>/dev/null | grep -c 'once its account has a slot')" "1"
out=$(LAUNCH=$work/launch-rec.sh bash "$here/recover.sh" --no-orchestrator 2>/dev/null)
check "and the next recover leaves it waiting while the account is full" "$(grep -c '^waiting: g1 ' <<<"$out") $(wc -l <"$work/recovered")" "1 1"

echo "fleet send and fresh-now wake a parked worker only into a slot"
reset_fleet
printf '{"above":["work","%s"]}' "$LIMIT" >"$work/pk.json"; : >"$work/pk.log"
p=$(t new-window -d -P -F '#{pane_id}' -t fleet: "python3 -I $fake $work/pk.json $work/pk.log"); sleep 0.6
worker pk "$p" "$A"; s=$WSID; worker w1 %9301 "$A"; worker w2 %9302 "$A"
cap_park "$p" "$s" 1
cap_park "$p" "$s" $(( $(date +%s) + 3600 ))
out=$(bash "$here/send.sh" "$p" "carry on" 2>/dev/null)
check "send to a worker still inside its limit: limited, and it stays parked" "$out $(cap_parked "$p" "$s" && echo parked)" "limited parked"
cap_park "$p" "$s" 1
printf '{"above":["work"]}' >"$work/pk.json"; sleep 0.4
out=$(bash "$here/send.sh" "$p" "carry on" 2>"$work/send.err"); rc=$?
check "send to a parked worker on a full account: waiting, nothing typed" "$out $rc $(grep -c SUBMIT "$work/pk.log")" "waiting 1 0"
check "the refusal names who runs" "$(has "$(cat "$work/send.err")" "w1 (%9301), w2 (%9302)")" "yes"
out=$(bash "$here/fresh-now.sh" "$p" 2>/dev/null)
check "fresh-now skips it too" "$(has "$out" "waits its turn")" "yes"
awk -F'\t' '$2 != "w2"' "$REGISTRY" >"$REGISTRY.n" && mv "$REGISTRY.n" "$REGISTRY"
printf '{"above":["work"],"input":"half a line"}' >"$work/pk.json"; sleep 0.4
out=$(bash "$here/send.sh" "$p" "carry on" 2>/dev/null)
check "a send that fails after the wake (AJ's text in the box) parks it again" "$out $(cap_parked "$p" "$s" && echo parked)" "not-pasted parked"
# As on a full disk: no file grows past 8 KiB, and a write that would fails.
long=$(printf 'x%.0s' {1..9003})
out=$(trap '' XFSZ; ulimit -f 8; bash "$here/send.sh" "$p" "$long" 2>/dev/null); rc=$?
check "a message that cannot be written whole parks it again too, and leaves no file" "$out $rc $(cap_parked "$p" "$s" && echo parked) $(ls "$FLEET_STATE/send")" " 1 parked "
printf '{"above":["work"],"clear":true}' >"$work/pk.json"; sleep 0.4
out=$(bash "$here/send.sh" "$p" "carry on" 2>/dev/null)
check "with a slot it is sent, and the worker counts as running" "$out $(cap_parked "$p" "$s" && echo parked || echo running)" "sent running"

echo "fleet doctor"
reset_fleet
worker w1 %9401 "$A"; worker w2 %9402 "$A"; worker w3 %9403 "$A"
printf 'max %s 2\norder w2\n' "$A" >"$FLEET_CAP_CONF"
worker w4 %9404 "$A"; cap_park %9404 "$WSID" 1
d=$(cap_doctor)
check "a line per account: running N of cap M with names, warn over the cap" "$(awk -F'\t' 'NR == 1 { print $1 "|" $3 }' <<<"$d")" "warn|running 3 of cap 2: w1 (%9401), w2 (%9402), w3 (%9403); waiting: w4 (%9404)"
check "an account under it reads ok" "$(awk -F'\t' 'NR == 2 { print $1 "|" $3 }' <<<"$d")" "ok|running 0 of cap 2"
check "a FLEET_MAX_WORKERS out of range is shown as the cap it falls back to" "$(rm -f "$FLEET_CAP_CONF"; FLEET_MAX_WORKERS=100 cap_doctor | awk -F'\t' 'END { print $3 }' | grep -o 'default cap [0-9]*')" "default cap 2"
printf 'max %s 2\norder w2\n' "$A" >"$FLEET_CAP_CONF"
check "and the order line" "$(awk -F'\t' 'NR == 3 { print $1 "|" $3 }' <<<"$d")" "ok|w2 ($(tilde "$FLEET_CAP_CONF"))"
# The doctor's own lines, run here: each row as it stands, and as one problem however many run.
# shellcheck disable=SC2329 # the lines it evaluates call it
shown=$(report() { printf '%s\t%s\t%s\t%s\n' "$@"; }
  eval "$(sed -n '/^while .* cap_d; do$/,/^done < <(cap_doctor)$/p' "$here/doctor.sh")")
check "fleet doctor prints them" "$shown" \
  "$(awk -F'\t' -v OFS='\t' '{ print $0, "about=" ($2 == "worker cap order" ? "" : "its count") }' <<<"$d")"

echo "no start path left uncapped"
# Every fleet script that runs launch.sh, and every claude it starts by hand.
code() { grep -vE '^[[:space:]]*#' "$1"; } # FILE: its lines that are not comments
launchers="" starters=""
for f in "$here"/*.sh; do
  b=${f##*/}
  [[ $b == test_* ]] && continue
  # shellcheck disable=SC2016 # the pattern names a variable literally
  code "$f" | grep -E '"\$LAUNCH"|bash [^|]*launch\.sh"? ' >/dev/null && launchers+="$b "
  code "$f" | grep -E '(^|[ "(])(exec )?claude( |$)[^|]*--(session-id|resume|continue)' >/dev/null && starters+="$b "
done
check "launch.sh runs only through fresh(), recover and the orchestrator's move" "$launchers" "lib.sh recover.sh resume-at-reset.sh "
# shellcheck disable=SC2016 # the patterns name variables literally
check "the move's launch is the orchestrator's, which no cap counts" "$(code "$here/resume-at-reset.sh" | grep -E '"\$LAUNCH"' | grep -c '"$FLEET_ORCH_NAME"')" "1"
check "and no script but launch.sh and headless (claude -p) starts a claude" "$starters" ""
# Every place a fleet script types into a pane, by function (the helpers that
# type, raw send-keys of literal text or Enter, a paste): each one is a
# helper's own body, behind the cap (cap_take, cap_wake, cap_spawn), gated off
# parked panes (-z due and limit), the Escape that ends auto-continue, aimed at no worker (the orchestrator, agy
# or Copilot), an /exit or a usage string, or the limit menu's Enter.
# retire_into's pane_locked holds the lock for a kill, which types nothing;
# close.sh's close_claude_pane runs close_now (/exit), and close_session_file
# holds the lock only to close an agy or Copilot pane (types nothing).
# The rotation types only to the orchestrator: rotate_orch's ask,
# rotate_give_up's word to him when the move gives up (after the hour, and
# for the first two failed moves),
# the one message orch_crons_import sends the new face, and retire_step's Enter on the
# exit dialog of a pane already leaving; close's exit_step gives the same Enter
# to a former orchestrator's pane (fleet close %N), already leaving after /exit.
# A new one fails here until someone decides which.
typers=$(for f in "$here"/*.sh; do b=${f##*/}; [[ $b == test_* ]] && continue
  awk -v b="$b" '/^[A-Za-z_][A-Za-z0-9_]*\(\) *\{/ { fn = $1; sub(/\(\).*/, "", fn); next } /^\}/ { fn = ""; next } /^[[:space:]]*#/ { next }
    /(^|[^A-Za-z_])(pane_locked|inbox_deliver|resume_typed|type_enter|type_exactly|remote_control|deliver|submit|pane_paste) |send-keys( -t [^ ]+)? -l|send-keys .*(Enter|C-m)|paste-buffer/ { print b ":" (fn == "" ? "main" : fn) }' "$f"; done | sort | uniq -c | awk '{ print $2 "=" $1 }' | paste -sd' ')
check "every pane typer is a known one (see the comment above)" "$typers" \
  "attack_live.sh:main=1 close.sh:close_claude_pane=1 close.sh:close_now=2 close.sh:close_session_file=1 close.sh:exit_step=1 delegate.sh:cmd_interactive=1 delegate.sh:cmd_msg=1 delegate.sh:deliver=2 fresh-now.sh:in_place=3 inbox.sh:main=4 lib.sh:deliver_brief=2 lib.sh:deliver_now=2 lib.sh:inbox_deliver=1 lib.sh:orch_crons_import=1 lib.sh:pane_paste=1 lib.sh:remote_control_now=3 lib.sh:retire=1 lib.sh:retire_into=1 lib.sh:retire_step=1 lib.sh:type_exactly=1 resume-at-reset.sh:ask_back=1 resume-at-reset.sh:carry_on=1 resume-at-reset.sh:done_move=1 resume-at-reset.sh:one=8 resume-at-reset.sh:resume_typed=2 resume-at-reset.sh:rotate_give_up=1 resume-at-reset.sh:rotate_orch=1 resume-at-reset.sh:submit=1 send.sh:main=1"
check "keepalive's restarts are fleet recover's" "$(grep -c 'RECOVER=' "$here/keepalive.sh") $(grep -c 'LAUNCH' "$here/keepalive.sh")" "1 0"

# Not inside a mutant's run: there the mutated text is gone by design, and
# this check would kill every mutant whatever the cases above do.
[[ -n ${CAP_MUTATING:-} ]] ||
  check "every mutant's text is in its file once (the --mutate harness runs)" "$(CAP_MUTANT_TEXTS_ONLY=1 bash "$here/test_cap.sh" --mutate 2>&1 | tail -1)" "$(grep -c '^    ("' "$here/test_cap.sh") mutant texts current"

printf '\n%s passed, %s failed\n' "$pass" "$fail"
(( fail == 0 ))
