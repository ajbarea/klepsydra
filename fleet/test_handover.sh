#!/usr/bin/env bash
# A message and a move of the session it is for (klepsydra#1303): none can cancel the
# move, none is lost, none arrives twice. The orchestrator's move, a worker's, the
# /clear in place, and every way a message waits, against fake panes on a tmux server
# of the suite's own.
#
#   bash fleet/test_handover.sh [PART]          every part side by side, or one
#   bash fleet/test_handover.sh --mutate        each guard broken in turn: its part must fail
#
# research(2026-12): flock(2), https://man7.org/linux/man-pages/man2/flock.2.html
set -u
here=$(cd "$(dirname "$0")" && pwd)

if [[ ${1:-} == --mutate ]]; then
  exec python3 -I -u - "$here" <<'PY'
import re
import os, shutil, subprocess, sys, tempfile
here = sys.argv[1]
M = [
    ("writers", "typer: takes no part in the move lock", '      move_share "$p" 0 || exit 75\n', "      :\n", "lib.sh"),
    ("writers", "typer: the mover's own typing refused", '    if [[ ${FLEET_MOVE_HELD:-} != "$p" && (', '    if [[ ! -v NOBODY && (', "lib.sh"),
    ("writers", "typer: when it typed is not noted", '    [[ ${FLEET_MOVE_HELD:-} == "$p" ]] || echo >"$FLEET_STATE/locks/move-${p#%}"\n', "", "lib.sh"),
    ("handover", "mover: holds nothing", '  if ! flock -w 10 "$gate" || ! flock -w "${FLEET_MOVE_LOCK_S:-100}" "$lk"; then', "  if false; then", "lib.sh"),
    ("writers", "mover: no gate, so typers one after another keep it out", '  if ! flock -w 10 "$gate" || ! flock', "  if ! flock", "lib.sh"),
    ("writers", "typer: past the gate with nothing held", 'flock -s -w "$(( left > 0 ? left : 0 ))" "$MOVE_FD" || rc=75', ":", "lib.sh"),
    ("writers", "typer: a send that takes part is stopped at the gate again", ' && ( -z ${TAKEN_FD:-} || ${TAKEN_PANE:-} != "$p" ) ]]; then', " ]]; then", "lib.sh"),
    ("writers", "mover: shares the lock", '! flock -w "${FLEET_MOVE_LOCK_S:-100}" "$lk"; then', '! flock -s -w "${FLEET_MOVE_LOCK_S:-100}" "$lk"; then', "lib.sh"),
    ("writers", "mover: no wait for a prompt typed a moment ago", '    (( age < 0 || age >= FLEET_MOVE_SETTLE_S )) || sleep', "    true || sleep", "lib.sh"),
    ("worker", "mover: what it starts keeps the lock", '  "$@" {lk}>&- {gate}>&-\n', '  "$@"\n', "lib.sh"),
    ("failed", "send: a pane still launching is taken", 'TAKEN_FD=$MOVE_FD && ! launching "$TAKEN_PANE" &&', 'TAKEN_FD=$MOVE_FD &&', "lib.sh"),
    ("handover", "send: not looked up again after the wait", ' && [[ $(pane_of "$1") == "$TAKEN_PANE" ]]; then', "; then", "lib.sh"),
    ("moved", "moved: another server's lines count", "'$1 == s && $2 == p { p = $3 }", "'$2 == p { p = $3 }", "lib.sh"),
    ("handover", "moved: the orchestrator's move not recorded", '  pane_moved "$p" "$new"\n  [[ -n $nsid ]]', '  [[ -n $nsid ]]', "resume-at-reset.sh"),
    ("worker", "moved: a worker's move not recorded", '  # From here its row names the new session: so does its old number.\n  pane_moved "$p" "$new"\n', "", "lib.sh"),
    ("worker", "moved: a worker's failed successor not pointed back", '    pane_moved "$1" "$2"\n    retire', '    retire', "lib.sh"),
    ("failed", "moved: the orchestrator's failed successor not pointed back", '  pane_moved "$1" "$2"\n  drop "$1"', '  drop "$1"', "resume-at-reset.sh"),
    ("writers", "heph: not judged again under the locks", '  if ! killable "$1" "$4" "$5"; then', "  if false; then", "resume-at-reset.sh"),
    ("writers", "fresh: not judged again under the lock", '  if ! killable "$p" "$carried" "$stamp"; then\n    flog INFO "fresh session put off', '  if false; then\n    flog INFO "fresh session put off', "lib.sh"),
    ("handover", "heph: moves without the pane", '    pane_hold "$1" heph_move_held', '    : "$1"; heph_move_held', "resume-at-reset.sh"),
    ("worker", "fresh: moves without the pane", '  pane_hold "$p" fresh_held', "  fresh_held", "lib.sh"),
    ("clear", "fresh-now: clears without the pane", '  pane_hold "$p" in_place', "  in_place", "fresh-now.sh"),
    ("writers", "resume: works on a pane that a move holds", '  pane_moving "$p" && return', "  :", "resume-at-reset.sh"),
    ("writers", "resume: the limit menu answered past the lock", '    pane_locked "$p" t send-keys -t "$p" Enter || return', '    t send-keys -t "$p" Enter', "resume-at-reset.sh"),
    ("kept", "keep: nothing written before the wait", "  (( ! $# )) || keep || flog", "  (( ! $# )) || true || flog", "send.sh"),
    ("kept", "keep: the sender does not hold its file", ' && flock -n "$keptfd" &&\n', ' &&\n', "send.sh"),
    ("kept", "keep: the caller is not told", '    [[ -z ${FLEET_SEND_MARK:-} ]] || : 2>/dev/null >"$FLEET_SEND_MARK" || :\n', "", "send.sh"),
    ("callers", "keep: a finished agent's row is not told", '[[ -z ${FLEET_SEND_REPORT:-} ]] ||', "true ||", "send.sh"),
    ("restart", "keep: the orchestrator by a record from an earlier server", '!= "$(pane_of orchestrator)" ]]', '!= "$(orchestrator)" ]]', "send.sh"),
    ("restart", "send: the orchestrator's record from an earlier server", "! orch_rec_here || orchestrator; return", "orchestrator; return", "lib.sh"),
    ("same_pane", "send: an old record never counts", "  (( at < se )) || return 0\n", "  (( at < se )); return\n", "lib.sh"),
    ("same_pane", "send: an old record that names a worker's session", '! grep -qxF -- "$sid" < <(cut', '! grep -qxF -- "no $sid" < <(cut', "lib.sh"),
    ("same_pane", "send: an old record and a session of the last server", 'pane_runs "$pane" "$sid" && on_this_server "$sid" && session_alive', 'pane_runs "$pane" "$sid" && session_alive', "lib.sh"),
    ("same_pane", "send: an old record and a claude that ended", ' && on_this_server "$sid" && session_alive "$sid"\n', ' && on_this_server "$sid"\n', "lib.sh"),
    ("files", "kept: no name is read as a name", '  [[ $who != - ]] || who=""\n', "", "send.sh"),
    ("files", "kept: a server not known passes for this one", '$server != "$now_server" ]]', '$server != "$now_server" && $server != - ]]', "send.sh"),
    ("files", "keep: an empty field in its line", '"${agent:--}" "$text"', '"$agent" "$text"', "send.sh"),
    ("files", "kept: one agent's holds back another's", '      target+=" $server"\n', "", "lib.sh"),
    ("files", "kept: a stopped sender's mark stays", '[[ -e ${f%.pasted} ]] || rm -f', '[[ -e ${f%.pasted} ]] || : rm -f', "lib.sh"),
    ("callers", "inbox: a row stays kept though it ended otherwise", '[[ -z $got ]] || with_registry dr_deliver_row "$at" "$name" kept "$rep" "$got" || :', ":", "inbox.sh"),
    ("worker", "launch: stopped, it leaves its mark", '( ${FLEET_KEEP_MARK:-0} != 1 || -z $told )', '( ${FLEET_KEEP_MARK:-0} != 1 )', "launch.sh"),
    ("tick", "mover: his pane's lock before the tick's", '  if ! flock -w 360 "$tl"; then\n', '  mkdir -p "$FLEET_STATE/locks"; exec {early}>>"$FLEET_STATE/locks/gate-${1#%}"; flock "$early"\n  if ! flock -w 360 "$tl"; then\n', "resume-at-reset.sh"),
    ("restart", "done: to the number on record", 'send.sh" orchestrator -', 'send.sh" "$orch" -', "done.sh"),
    ("files", "kept: an agent's row from an earlier server", '    elif ! pane_runs "$target" "$sid" || ! on_this_server "$sid"; then', "    elif false; then", "send.sh"),
    ("files", "kept: sent again though its paste showed late", 'if [[ $got == not-pasted && -n $kept', 'if [[ -n "" && -n $kept', "send.sh"),
    ("writers", "mover: waits where nobody typed", "  if [[ -s $f ]]; then", "  if [[ -e $f ]]; then", "lib.sh"),
    ("callers", "inbox: a kept report counted as lost", "$got == queued || $got == kept ]]; then", "$got == queued ]]; then", "inbox.sh"),
    ("callers", "watch: a kept wake sent again", "      sent | queued | kept)", "      sent | queued)", "watch-loop.sh"),
    ("callers", "orch_tell: kept is not told", "$TOLD == queued || $TOLD == kept ]]", "$TOLD == queued ]]", "lib.sh"),
    ("callers", "recover: a worker's move not recorded", '|| pane_moved "$p" "$new" # its old', '|| : # its old', "recover.sh"),
    ("callers", "recover: the orchestrator's not recorded", '{ orch_rec_here && pane_moved "$orch" "${new%% *}"; }', ":", "recover.sh"),
    ("callers", "recover: his record's old pane not recorded", '    orch_rec_here && pane_moved "$orch" "$heph_pane"\n', "", "recover.sh"),
    ("callers", "handoff: not recorded", '    [[ -z $got ]] || pane_moved "$got" "$me"', "    :", "handoff.sh"),
    ("unread", "handoff: a refused report not named", "  unread_reports\n", "", "handoff.sh"),
    ("unread", "handoff: a report's lines stand as steps", '[] | "    " + .', "[]", "handoff.sh"),
    ("unread", "handoff: a report with no name is not told how", "any(.[]; .name == \"\")", "false", "handoff.sh"),
    ("unread", "handoff: a record that does not read passes for none", 'RC=1; failed "the reports not delivered', ': "the reports not delivered', "handoff.sh"),
    ("kept", "keep: the orchestrator by number", '  [[ -n $TAKEN_PANE && $TAKEN_PANE != "$(pane_of orchestrator)" ]] || to=orchestrator\n', "", "send.sh"),
    ("handover", "kept: left after it arrived", '  *) unkeep; kept="" ;;', '  *) kept="" ;;', "send.sh"),
    ("user", "kept: dropped when it could not go in", '  not-pasted | limited) ;;', '  not-pasted | limited) unkeep; kept="" ;;', "send.sh"),
    ("files", "kept: sent again though its paste began", '  if [[ -e $kept.pasted ]]; then', "  if false; then", "send.sh"),
    ("files", "kept: its paste leaves no mark", '[[ -z $kept ]] || export FLEET_SEND_MARK=$kept.pasted\n', "", "send.sh"),
    ("files", "kept: tried while its sender still is", '  flock -n "$keptfd" || exit 1\n', "", "send.sh"),
    ("files", "kept: one whose pane is gone waits for ever", 'if (( take == 1 && again )) && ! orch_target "$target"; then', "if false; then", "send.sh"),
    ("files", "kept: another server's pane id used", '  if [[ $target == %* && $server != "$now_server" ]]; then', "  if false; then", "send.sh"),
    ("kept", "kept: not delivered as the move ends", '    kept_flush # what outwaited this move goes', "    : # what outwaited this move goes", "resume-at-reset.sh"),
    ("user", "kept: not delivered by the resume service", "  FLEET_SEND_WAIT=5 kept_flush\n", "", "resume-at-reset.sh"),
    ("files", "kept: a later one overtakes", '      [[ -z ${stuck[$target]:-} ]] || continue\n', "", "lib.sh"),
    ("handover", "done: a kept report counted as lost", "$got == queued || $got == kept ]]; then", "$got == queued ]]; then", "done.sh"),
    ("handover", "doctor: a kept report counted as undelivered", ' && $rresult != kept', "", "doctor.sh"),
    ("worker", "relaunch: the undecided successor open to senders", "FLEET_KEEP_MARK=$([[ -n $mark ]] && echo 1 || echo 0) MOVE_NEW=$mark fresh", "MOVE_NEW=$mark fresh", "relaunch-fresh.sh"),
]
bad = [(n, f) for _, n, a, _, f in M if open(os.path.join(here, f), encoding="utf-8").read().count(a) != 1]
for n, f in bad:
    print(f"  BAD       {n}: its text is not in {f} exactly once")
if bad:
    sys.exit("mutant texts out of date")
if os.environ.get("HANDOVER_MUTANT_TEXTS_ONLY"):
    print(f"{len(M)} mutant texts current")
    sys.exit(0)

def run(m):
    part, name, a, b, f = m
    d = tempfile.mkdtemp()
    try:
        dst = os.path.join(d, "fleet")
        shutil.copytree(here, dst, ignore=shutil.ignore_patterns("shards", "__pycache__"))
        p = os.path.join(dst, f)
        src = open(p, encoding="utf-8").read()
        open(p, "w", encoding="utf-8").write(src.replace(a, b) if a else src)
        r = subprocess.run(["bash", os.path.join(dst, "test_handover.sh"), part], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           stdin=subprocess.DEVNULL, text=True, env={**os.environ, "HANDOVER_MUTATING": "1"})
        return name, r.returncode != 0, [x.strip()[5:] for x in r.stdout.splitlines() if x.startswith("  FAIL ")]
    finally:
        shutil.rmtree(d, ignore_errors=True)

only = os.environ.get("HANDOVER_MUTANTS")
if only:
    M = [m for m in M if re.search(only, m[1])]
    if not M:
        sys.exit(f"HANDOVER_MUTANTS={only!r} names no mutant: nothing was run")
from concurrent.futures import ThreadPoolExecutor
killed = survived = 0
with ThreadPoolExecutor(max_workers=int(os.environ.get("HANDOVER_MUTATE_JOBS", "5"))) as pool:
    # The unmutated copy first: a part red there would read every mutant of it killed.
    parts = sorted({m[0] for m in M})
    red = [f"{q}: {'; '.join(why)}" for q, (_, r, why) in zip(parts, pool.map(run, [(q, "baseline", "", "", "lib.sh") for q in parts])) if r]
    if red:
        sys.exit("the unmutated copy fails, so no mutant runs: " + " | ".join(red))
    for name, dead, why in pool.map(run, M):
        print(f"  {'killed   ' if dead else 'SURVIVED '} {name}" + (f"  [{len(why)}: {why[0][:90]}]" if why else ""))
        killed, survived = killed + dead, survived + (not dead)
print(f"{killed} killed, {survived} survived")
sys.exit(1 if survived else 0)
PY
fi

PARTS=(storm callers handover failed user kept files worker writers clear tick restart same_pane moved unread)
ONE=${1:-}
[[ -z $ONE || " ${PARTS[*]} " == *" $ONE "* ]] || { echo "test_handover: no part $ONE (${PARTS[*]})" >&2; exit 2; }
work=$(mktemp -d)
if [[ -z $ONE ]]; then
  # Each part has a folder and a tmux server of its own, and mostly waits, so they run side by side.
  out=$work rc=0
  trap 'rm -rf -- "${out:?}"' EXIT
  printf '%s\n' "${PARTS[@]}" | xargs -P "${HANDOVER_JOBS:-5}" -I{} bash -c 'bash "$1" "$2" >"$3/$2" 2>&1 || echo "$2" >>"$3/.failed-parts"' _ "$here/test_handover.sh" {} "$out"
  for one in "${PARTS[@]}"; do cat "$out/$one"; done
  got=$(HANDOVER_MUTANT_TEXTS_ONLY=1 bash "$here/test_handover.sh" --mutate 2>&1 | tail -1)
  [[ $got == *" mutant texts current" ]] || { echo "  FAIL every mutant's text is in its file once: $got"; rc=1; }
  [[ ! -s $out/.failed-parts ]] || { echo "failed: $(paste -sd' ' "$out/.failed-parts")"; rc=1; }
  exit "$rc"
fi

fake="$here/tests/fake_pane.py"
# shellcheck source=fleet/tests/isolate.sh
. "$here/tests/isolate.sh" && isolate "$work" HANDOVER_MUTATING || exit 2 # never this machine's own fleet
export TZ=America/New_York
export FLEET_SOCK="handover-test-$$" FLEET_STATE="$work/state" FLEET_SESSION=fleet
export FLEET_HOOK_DIR="$work/claude" KLEPSYDRA_DIR="$work/klepsydra" XDG_CONFIG_HOME="$work/xdg"
export FLEET_DIR="$work/fleet-dir" FLEET_PRS=0 FLEET_LIVE_CONF=0 FLEET_VOICES=0 FLEET_BROWSERS=0 FLEET_KERYX="$work/no-keryx"
export KLEPSYDRA_STATE="$work/klepsydra-state" FLEET_SYSTEMD_BOOTED="$work/no-systemd"
export FLEET_TICK=0.1 FLEET_START_WAIT=4 FLEET_TURN_WAIT=6 FLEET_RC_WAIT=12 FLEET_RETIRE_WAIT=4
export FLEET_QUEUE_MD="$work/queue.md" FLEET_BRIEFING="$work/briefing" FLEET_HEADLESS_CONFIG="$work/no-api"
export FLEET_DEFAULT_CONFIG="$work/cfg-a" FLEET_DEFAULT_JSON="$work/cfg-a.json" FLEET_ACCOUNTS="$work/cfg-a $work/cfg-b"
export FLEET_HEPH_ACCOUNTS="$work/cfg-a $work/cfg-b" FLEET_HEPH="$work/HEPH.md" FLEET_GH=false
export FLEET_SYSTEMCTL="$work/no-systemctl" FLEET_RCLONE="$work/no-rclone"
export FLEET_MAX_WORKERS=99 FLEET_CAP_CONF="$work/no-cap.conf"
export FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 FLEET_STAGGER_S=0
export FLEET_PROC="$work/proc" FLEET_BOOT_ID="$work/boot_id" # stand-ins, so a card can say its claude runs
export FLEET_MOVE_SETTLE_S=1 FLEET_MOVE_WAIT_S=30 FLEET_SEND_WAIT=10
mkdir -p "$FLEET_STATE/log" "$KLEPSYDRA_DIR/fleet" "$KLEPSYDRA_DIR/accounts/a" "$KLEPSYDRA_DIR/accounts/b" "$work/cfg-a" "$work/cfg-b"
printf 'MemTotal: 10186856 kB\nMemAvailable: 5151140 kB\n' >"$work/meminfo"
export FLEET_MEMINFO="$work/meminfo"
printf 'handoff\n' >"$FLEET_HEPH"
echo boot-1 >"$FLEET_BOOT_ID"
for i in 1 2; do # the claude of S1 and of S2
  mkdir -p "$FLEET_PROC/4000$i"
  echo "4000$i (claude) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 777$i" >"$FLEET_PROC/4000$i/stat"
done
printf 'the brief body\n' >"$work/brief.src"
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
cleanup() {
  tmux -L "$FLEET_SOCK" kill-server 2>/dev/null
  keep_logs; rm -rf -- "${work:?}"
}
trap cleanup EXIT
trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM

pass=0 fail=0
check() {
  local name=$1 got=$2 want=$3
  if [[ "$got" == "$want" ]]; then
    pass=$((pass + 1)); printf '  ok   %s (%s s)\n' "$name" "$SECONDS"
  else
    fail=$((fail + 1)); printf '  FAIL %s\n       want: %s\n       got:  %s\n' "$name" "$want" "$got"
    [[ -n ${GITHUB_ACTIONS:-} ]] && printf '::error file=fleet/test_handover.sh,line=%s,title=handover test failed::%s\n' "${BASH_LINENO[0]}" "${name//%/%25}"
  fi
}
t new-session -d -s fleet -x 200 -y 50 "sleep 100000"
for d in a b; do
  : >"$work/cfg-$d/.credentials.json"
  jq -n --arg u "$d" '{oauthAccount: {accountUuid: $u}}' >"$work/cfg-$d/.claude.json"
  jq -n --argjson r "$(( $(date +%s) + 3600 ))" '{label: "x", windows: {five_hour: {used_percentage: 10, resets_at: $r}}}' >"$KLEPSYDRA_DIR/accounts/$d/s.json"
done
cp "$work/cfg-a/.claude.json" "$FLEET_DEFAULT_JSON"

# --- panes ---
IDLE='{"above":["⏺ Done. done 11:50 AM"],"rc":"on","exit_on_exit":true}'
pane() { # NAME STATE-JSON
  printf '%s' "$2" >"$work/$1.json"; : >"$work/$1.log"
  t new-window -d -P -F '#{pane_id}' -t fleet: "python3 -I $fake $work/$1.json $work/$1.log"
}
state() { # NAME STATE-JSON: and wait until it is drawn
  local mark=$BASHPID.$EPOCHREALTIME got="" end=$((SECONDS + 30))
  printf '{"mark":"%s",%s' "$mark" "${2#"{"}" >"$work/$1.json.new"
  mv -f -- "$work/$1.json.new" "$work/$1.json"
  until { read -r got <"$work/$1.json.drawn"; } 2>/dev/null; [[ $got == "$mark" ]]; do
    (( SECONDS < end )) || { check "state: $1 drew its new state" "not in 30 s" yes; return 0; }
    sleep 0.05
  done
}
up() { wait_for "$1" 20 has_input_box || check "pane $1 drew its box" no yes; } # PANE
subs() { grep -c -- "^SUBMIT.*$2" "$work/$1.log" 2>/dev/null || :; } # NAME TEXT: how often TEXT was submitted there
alive_pane() { fleet_panes | grep -cx -- "$1"; } # PANE
logged() { jq -r --arg e "$1" 'select(.event == $e) | .event' "$FLEET_LOG" 2>/dev/null | wc -l; } # EVENT
kept_n() { find "$FLEET_STATE/outbox" -maxdepth 1 -name '*.msg' 2>/dev/null | wc -l; }
until_ok() { # SECONDS COMMAND...
  local end=$((SECONDS + $1)); shift
  until "$@"; do (( SECONDS < end )) || return 1; sleep 0.1; done
}
fsend() { bash "$here/send.sh" "$@" 2>/dev/null; }

S1=11111111-0000-4000-8000-000000000001 S2=11111111-0000-4000-8000-000000000002
card() { # SID PANE: a session whose last exchange is an hour old
  : >"$work/$1.jsonl"; touch -d '-1 hour' "$work/$1.jsonl"
  jq -cn --arg s "$1" --arg p "$2" --argjson at "$(( $(date +%s) - 3600 ))" --arg tp "$work/$1.jsonl" \
    --argjson i "${1: -1}" --arg sock "/tmp/tmux-1/$FLEET_SOCK" \
    '{v: 1, session_id: $s, ended: null, engine: "claude", tmux: {pane: $p, socket: $sock}, claude: {pid: (40000 + $i), start: (7770 + $i)}, host: {boot: "boot-1"}, state: "done", reason: null, background: [], call_tokens: 1000,
      reply: {text: "ok", at: $at}, prompt: {at: ($at - 10)}, turn_at: ($at - 5), transcript_path: $tp}' >"$KLEPSYDRA_DIR/fleet/$1.json"
}
reset() {
  local q
  for q in $(t list-panes -a -F '#{pane_id} #{pane_start_command}' | grep fake_pane | cut -d' ' -f1); do t kill-pane -t "$q" 2>/dev/null; done
  rm -rf -- "${KLEPSYDRA_DIR:?}/fleet" "${FLEET_STATE:?}/outbox" "${FLEET_STATE:?}/launching" "${FLEET_STATE:?}/moves" "${FLEET_STATE:?}/locks"
  rm -f -- "$FLEET_STATE/moved.tsv" "$FLEET_STATE/resume-state" "$FLEET_STATE"/orchestrator.* "$FLEET_STATE/schedule.json" \
    "$FLEET_STATE/done-reports.tsv" "$FLEET_STATE/finished.tsv" "$work"/s[0-9].* "$work/during" "$work/brief-state"
  mkdir -p "$KLEPSYDRA_DIR/fleet"; : >"$FLEET_LOG"; : >"$REGISTRY"
}

# --- the launcher's stand-in ---
# As launch.sh: opens the successor's window, marks it as launching (the mover clears the
# mark), points the worker's row at it, says pane= brief=. $work/during runs meanwhile.
cat >"$work/launch.sh" <<EOF
#!/usr/bin/env bash
printf '%s' '$IDLE' >"$work/new.json"; : >"$work/new.log"
new=\$(tmux -L "$FLEET_SOCK" new-window -d -P -F '#{pane_id}' -t fleet: "python3 -I $fake $work/new.json $work/new.log")
echo "\$new" >"$work/new.pane"
mkdir -p "$FLEET_STATE/launching"; : >"$FLEET_STATE/launching/\$new"
sleep 0.5
[[ ! -e "$work/during" ]] || NEW=\$new bash "$work/during" >/dev/null 2>&1
brief=\$(cat "$work/brief-state" 2>/dev/null || echo started)
jq -cn --arg s $S2 --arg p "\$new" '{v: 1, session_id: \$s, ended: null, tmux: {pane: \$p, socket: "/tmp/tmux-1/$FLEET_SOCK"}, claude: {pid: 40002, start: 7772}, host: {boot: "boot-1"}, state: "done"}' >"$KLEPSYDRA_DIR/fleet/$S2.json"
awk -F'\t' -v OFS='\t' -v o="\${FLEET_REPLACES:-none}" -v n="\$new" '\$1 == o { \$1 = n; \$4 = "$S2" } { print }' "$REGISTRY" >"$work/reg" && cp "$work/reg" "$REGISTRY"
echo "\${FLEET_KEEP_MARK:-0}" >"$work/keep-mark"
[[ \${FLEET_KEEP_MARK:-0} == 1 ]] || rm -f -- "$FLEET_STATE/launching/\$new"
echo "pane=\$new session=$S2 account=\$FLEET_ACCOUNT avail=1MiB brief=\$brief"
EOF
export LAUNCH="$work/launch.sh"
# For $work/during. bg NAME COMMAND...: the sender in the background, its output and
# status in $work/NAME.out and .rc; it is awaited until it waits for the move, or is over.
cat >"$work/lib-during" <<EOF
bg() {
  local n=\$1; shift
  ( "\$@" >"$work/\$n.out" 2>"$work/\$n.err"; echo \$? >"$work/\$n.rc" ) &
  for _ in \$(seq 150); do
    [[ ! -e "$work/\$n.rc" ]] && ! grep -q '"fleet.send.waits"' "$FLEET_LOG" || break
    sleep 0.1
  done
  sleep 0.7
}
EOF
during() { { cat "$work/lib-during"; cat; } >"$work/during"; } # stdin: what happens while the successor launches
over() { until_ok 25 test -s "$work/$1.rc" && printf '%s %s' "$(tail -n 1 "$work/$1.out")" "$(cat "$work/$1.rc")"; } # NAME: what the sender said, and its status

pass_once() { bash "$here/resume-at-reset.sh" --once >"$work/pass.out" 2>&1; }
orch() { # an idle orchestrator whose rotation is due; his pane in $o
  o=$(pane orch "${1:-$IDLE}"); up "$o"
  card "$S1" "$o"
  printf '%s\n' "$o" >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' "$S1" >"$FLEET_STATE/orchestrator.session"
  printf '%s\n' "$work/cfg-a" >"$FLEET_STATE/orchestrator.config"
  pass_once # turns Remote Control on, which is all a first pass does with him
  : >"$FLEET_LOG"; : >"$work/orch.log"
  printf '%s\tasked for with fleet rotate --now\t%s\n' "$S1" "$(( $(date +%s) - 1200 ))" >"$FLEET_STATE/orchestrator.rotate"
}
leads() { cat "$FLEET_STATE/orchestrator.pane"; }
worker() { # an idle worker w1; its pane in $w
  w=$(pane w1 "$IDLE"); up "$w"
  card "$S1" "$w"
  printf '%s\tw1\t%s\t%s\t%s\t%s\n' "$w" "$work/brief.src" "$S1" "$work" "$work/cfg-a" >"$REGISTRY"
}
relaunch() { RELAUNCH_WAIT_S=2 bash "$here/relaunch-fresh.sh" "$w" w1 "$work/brief.src" "hint" >"$work/rel.out" 2>&1; }

hold_pane() { # PANE COMMAND...: run COMMAND while another process holds PANE as a mover does
  local fd rc
  local gate
  mkdir -p "$FLEET_STATE/locks"; exec {gate}>>"$FLEET_STATE/locks/gate-${1#%}" {fd}>>"$FLEET_STATE/locks/move-${1#%}"
  flock "$gate"; flock "$fd"; "${@:2}" {fd}>&- {gate}>&-; rc=$?
  exec {fd}>&- {gate}>&-
  return "$rc"
}
server_card() { # [START]: the stand-in for this tmux server's process: on_this_server reads when it started
  local pid; pid=$(t display-message -p '#{pid}')
  mkdir -p "$FLEET_PROC/$pid"
  echo "$pid (tmux: server) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 ${1:-100}" >"$FLEET_PROC/$pid/stat"
}
cat >"$work/launcher" <<EOF
#!/usr/bin/env bash
sleep 2 # Claude Code takes a while to start
tmux -L "\$KLEPSYDRA_TMUX_SOCKET" new-window -d -t fleet: -c "\$3" "\$KLEPSYDRA_CLAUDE"
EOF
no_rotation() { rm -f -- "$FLEET_STATE/orchestrator.rotate"; }

part_storm() {
echo "a real move (launch.sh, the resume service) with senders that write all through it"
reset; orch '{"above":["⏺ Done. done 11:50 AM"],"rc":"on","exit_on_exit":true,"on_submit":"none"}'
printf '%s' '{"above":["Claude Code"],"rc":"on","on_submit":"reply"}' >"$work/new.json"; : >"$work/new.log"
rm -f -- "$work/stop"
writer() { # NAME TARGET WAIT: numbered messages one after another until told to stop
  local i=0 got
  while [[ ! -e $work/stop ]]; do
    i=$((i + 1)); got=$(FLEET_MOVE_WAIT_S=$3 timeout 90 bash "$here/send.sh" "$2" "storm $1-$i." 2>/dev/null)
    printf '%s-%s %s\n' "$1" "$i" "$got" >>"$work/storm"
    sleep 0.5
  done
}
: >"$work/storm"
writer number "$o" 60 & writer name orchestrator 60 & writer hasty "$o" 1 & writer hastier orchestrator 1 &
sleep 2
# As the service does: pass after pass until one finds him idle, with no message on its way in.
passes=0 end=$((SECONDS + 90))
while [[ $(leads) == "$o" && $(logged fleet.orchestrator.move.failed) == 0 ]] && (( SECONDS < end )); do
  passes=$((passes + 1))
  LAUNCH="$here/launch.sh" FLEET_LAUNCHER="$work/launcher" FLEET_CLAUDE="python3 -I $fake $work/new.json $work/new.log" pass_once
done
sleep 3; : >"$work/stop"; wait
until_ok 20 test "$(kept_n)" = 0 || pass_once
cut -d' ' -f1 "$work/storm" | sort >"$work/told"
sed -n 's/^SUBMIT storm \(.*\)\.$/\1/p' "$work/orch.log" "$work/new.log" | sort >"$work/came"
check "the move goes through" "$([[ $(leads) != "$o" ]] && echo moved) $(alive_pane "$o") $(logged fleet.orchestrator.move.failed)" "moved 0 0"
check "every message was taken: sent, queued or kept" "$(cut -d' ' -f2- "$work/storm" | grep -cvxE 'sent|queued|kept')" "0"
check "each one arrived, and once (lost, then twice)" "$(comm -23 "$work/told" <(uniq "$work/came") | paste -sd,) $(uniq -d "$work/came" | paste -sd,)" " "
check "messages came before the move, during it and after it" \
  "$(( $(subs orch storm) > 0 )) $(( $(grep -c ' kept$' "$work/storm") > 0 )) $(( $(subs new storm) > 3 ))" "1 1 1"
echo "  $(wc -l <"$work/told") messages: $(subs orch storm) to the old session, $(subs new storm) to the new, $(grep -c ' kept$' "$work/storm") of them kept a while; pass $passes moved him"
}

part_handover() {
echo "the orchestrator's handover and a report sent while it runs"
reset; orch
during <<EOF
bg s1 bash "$here/send.sh" "$o" "report one"
EOF
pass_once; n=$(cat "$work/new.pane")
check "a report to the old number waits, and the handover goes through" "$(leads) $(alive_pane "$o")" "$n 0"
check "...and reaches the new session, once" "$(over s1) new=$(subs new 'report one') old=$(subs orch 'report one') kept=$(kept_n)" "sent 0 new=1 old=0 kept=0"
check "a sender that still holds the old number reaches who leads now" "$(fsend "$o" "report two") $(subs new 'report two')" "sent 1"
check "...and one that says orchestrator, or a face's name" "$(fsend orchestrator "report three") $(state new "$IDLE")$(fsend Heph "report four") $(subs new 'report three')$(subs new 'report four')" "sent sent 11"

reset; orch
during <<EOF
bg s1 bash "$here/send.sh" orchestrator "by name"
EOF
pass_once; n=$(cat "$work/new.pane")
check "one sent to 'orchestrator' during the handover: the same" "$(leads) $(over s1) new=$(subs new 'by name') old=$(subs orch 'by name')" "$n sent 0 new=1 old=0"

reset; orch
echo "%77	w9	$work/brief.src	$S1-x	$work	$work/cfg-a" >"$REGISTRY"
during <<EOF
bg s1 bash "$here/done.sh" w9 "work finished"
EOF
pass_once; n=$(cat "$work/new.pane")
over s1 >/dev/null
check "a worker's fleet done during the handover: moved, and the new session has the report, once" \
  "$(leads) new=$(subs new 'work finished') old=$(subs orch 'work finished')" "$n new=1 old=0"

reset; orch; printf '## Running now\n\n## Next\n' >"$FLEET_QUEUE_MD"
echo "%77	w9	$work/brief.src	$S1-x	$work	$work/cfg-a" >"$REGISTRY"
during <<EOF
bg s1 env FLEET_MOVE_WAIT_S=1 bash "$here/done.sh" w9 "finished and kept"
sleep 1.5
EOF
pass_once; over s1 >/dev/null; until_ok 20 test "$(kept_n)" = 0
check "...and one that outwaits the limit is the fleet's to deliver: not written down as lost" \
  "$(subs new 'finished and kept') $(cut -f4 "$FLEET_STATE/done-reports.tsv") $(grep -c 'finished and kept' "$FLEET_QUEUE_MD")" "1 kept 0"
doctor=$(bash "$here/doctor.sh" 2>/dev/null)
check "...nor does the doctor call it so, or name a message that waits" "$(grep -c "no finished agent's report waits" <<<"$doctor") $(grep -c 'no message waits for a pane' <<<"$doctor")" "1 1"
mkdir -p "$FLEET_STATE/outbox"; : >"$FLEET_STATE/outbox/1.msg"; touch -d '-20 min' "$FLEET_STATE/outbox/1.msg"
check "...while one kept for 20 min is named" "$(bash "$here/doctor.sh" 2>/dev/null | grep -c '1 waited over 10 min for a pane that takes them')" "1"
}

part_failed() {
echo "a handover that fails"
reset; orch; echo NOT-DELIVERED >"$work/brief-state"
during <<EOF
bg s1 bash "$here/send.sh" "$o" "to the old one"
bg s2 bash "$here/send.sh" "\$NEW" "to the one that went"
EOF
pass_once
check "the old session stays and gets the report, once" "$(leads) $(over s1) $(subs orch 'to the old one') $(alive_pane "$(cat "$work/new.pane")")" "$o sent 0 1 0"
check "...and so does one sent to the successor that never took over" "$(over s2 | tr -d '\n' | sed 's/queued/sent/') $(subs orch 'to the one that went') $(subs new 'to the one that went')" "sent 0 1 0"
check "...then or later: its number means the session that stayed" "$(state orch "$IDLE"; fsend "$(cat "$work/new.pane")" "later still") $(subs orch 'later still')" "sent 1"
}

part_user() {
echo "the user always wins"
reset; orch
during <<EOF
bg s1 bash "$here/send.sh" "$o" "under his words"
printf '%s' '{"above":["⏺ Done."],"rc":"on","input":"AJ types this","exit_on_exit":true}' >"$work/orch.json"; sleep 0.8
EOF
pass_once
check "what he types while the successor launches stops the handover, and stays" \
  "$(leads) $(input_text "$(screen "$o")") $(subs orch .) $(over s1) $(kept_n)" "$o AJ types this 0 kept 0 1"
state orch '{"above":["⏺ Done."],"rc":"on","clear":true}'
rm -f -- "$FLEET_STATE/orchestrator.rotate" "$work/during"; pass_once
check "...and the report that waited goes in at the next pass, once" "$(subs orch 'under his words') $(kept_n)" "1 0"
reset; orch
during <<EOF
jq -c '.prompt.at += 3000' "$KLEPSYDRA_DIR/fleet/$S1.json" >"$work/c" && cp "$work/c" "$KLEPSYDRA_DIR/fleet/$S1.json"
EOF
pass_once
check "a message of his from the phone meanwhile keeps the old session" "$(leads) $(alive_pane "$(cat "$work/new.pane")")" "$o 0"
check "...and the pane is free again after it" "$(fsend "$o" "free") $(subs orch free)" "sent 1"
}

part_kept() {
echo "the wait runs out, or the sender is stopped"
reset; orch
during <<EOF
bg s1 env FLEET_MOVE_WAIT_S=2 bash "$here/send.sh" "$o" "kept one"
f=\$(echo "$FLEET_STATE"/outbox/*.msg); { flock -n "\$f" true && echo free || echo held; head -n 1 "\$f" | cut -f1; } | paste -sd' ' >"$work/s1.file"
bg s2 env FLEET_MOVE_WAIT_S=1 bash "$here/send.sh" "$o" "kept two"
sleep 2; cp "$work/s1.out" "$work/s1.early"
EOF
pass_once; n=$(cat "$work/new.pane")
check "a message that waits is written down, for the orchestrator by name, and its sender holds the file" "$(cat "$work/s1.file")" "held orchestrator"
check "the sender is told kept, in time, and may go" "$(cat "$work/s1.early") $(over s1) $(over s2)" "kept kept 0 kept 0"
until_ok 20 test "$(kept_n)" = 0
check "...the reports go to the new session as the handover ends, once each, in order" \
  "$(leads) $(grep -o 'kept [a-z]*' "$work/new.log" | paste -sd, ) old=$(subs orch 'kept') $(kept_n)" "$n kept one,kept two old=0 0"

reset; orch
during <<EOF
setsid bash "$here/send.sh" "$o" "from a stopped sender" >/dev/null 2>&1 & pid=\$!
for _ in \$(seq 100); do grep -q '"fleet.send.waits"' "$FLEET_LOG" && break; sleep 0.1; done
if ! grep -q '"fleet.send.waits"' "$FLEET_LOG"; then
  echo sender-exited-before-wait >"$work/stopped-sender-state"
elif kill -0 -- "-\$pid" 2>/dev/null; then
  echo sender-waiting >"$work/stopped-sender-state"
  kill -KILL -- "-\$pid"
else
  echo sender-exited-before-stop >"$work/stopped-sender-state"
fi
EOF
pass_once; n=$(cat "$work/new.pane")
until_ok 20 test "$(kept_n)" = 0
check "a sender killed while it waits: its report still arrives, once" "$(leads) new=$(subs new 'stopped sender') old=$(subs orch 'stopped sender')" "$n new=1 old=0"
check "stopped sender setup reached its wait before the stop" "$(cat "$work/stopped-sender-state" 2>/dev/null)" "sender-waiting"

reset; orch
during <<EOF
export FLEET_SEND_MARK=$work/caller.mark
rm -f "$work/caller.mark"
bg s1 bash "$here/send.sh" "$o" "from fleet schedule"
[[ -e "$work/caller.mark" ]] && echo yes >"$work/s1.marked"
EOF
pass_once
check "a caller that times a send out learns that the fleet has the message, so it does not repeat it" "$(cat "$work/s1.marked" 2>/dev/null) $(over s1)" "yes sent 0"
}

part_files() {
echo "the files of kept messages"
reset; orch; rm -f -- "$FLEET_STATE/orchestrator.rotate"; mkdir -p "$FLEET_STATE/outbox"
keepfile() { printf '%s\t0\t%s\t%s\n%s' "$2" "${4:-$(fleet_server)}" "${5:-}" "$3" >"$FLEET_STATE/outbox/$1.msg"; } # ID TARGET TEXT [SERVER] [NAME]
keepfile 1 orchestrator "half pasted"; : >"$FLEET_STATE/outbox/1.msg.pasted"
pass_once
check "one whose sender was stopped in its paste is not sent twice: set aside, with an ERROR" \
  "$(subs orch 'half pasted') $(kept_n) $(find "$FLEET_STATE/outbox/unsure" -name '*.msg' | wc -l) $(logged fleet.send.unsure)" "0 0 1 1"
state orch '{"above":["⏺ Done."],"rc":"on","enter_ignore":99}'
keepfile 7 orchestrator "stopped in its paste"
setsid bash "$here/send.sh" --kept "$FLEET_STATE/outbox/7.msg" >/dev/null 2>&1 & pid=$!
if until_ok 15 grep -q '^PASTE' "$work/orch.log"; then
  if kill -0 -- "-$pid" 2>/dev/null; then
    kill -KILL -- "-$pid"
  else
    check "stopped paste setup was alive at PASTE" "process already exited" "process alive"
  fi
else
  check "stopped paste setup reached PASTE before the stop" "did not reach PASTE" "reached PASTE"
fi
wait "$pid" 2>/dev/null
state orch '{"above":["⏺ Done."],"rc":"on","clear":true}'; pass_once
check "...as is one stopped so just now" "$(subs orch 'stopped in its paste') $(kept_n) $(logged fleet.send.unsure)" "0 0 2"
keepfile 2 orchestrator "still being sent"; keepfile 2b orchestrator "sent after it"
( exec 9<"$FLEET_STATE/outbox/2.msg"; flock 9; pass_once )
check "one whose sender is still at it is left to that sender" "$(subs orch 'still being sent') $(kept_n)" "0 2"
check "...and a later one to the same session does not overtake it" "$(subs orch 'sent after it')" "0"
rm -f -- "$FLEET_STATE/outbox/2.msg" "$FLEET_STATE/outbox/2b.msg"
keepfile 3 %99999 "for one who left" "" gone1; pass_once; pass_once
check "one whose pane has gone goes to the orchestrator, saying for whom it was" "$(subs orch 'kept for gone1, whose pane has gone. for one who left') $(kept_n)" "1 0"
keepfile 3b %99999 "with no name" "" -; pass_once; pass_once
check "...or its pane's number, where no name is known" "$(subs orch 'kept for %99999, whose pane has gone. with no name') $(kept_n)" "1 0"
w=$(pane w1 "$IDLE"); up "$w"; server_card
printf '%s\tw1\t%s\t%s\t%s\t%s\n' "$w" "$work/brief.src" "$S2" "$work" "$work/cfg-a" >"$REGISTRY"
state orch "$IDLE"
card "$S2" "$w"; jq -c '.claude.start = 5' "$KLEPSYDRA_DIR/fleet/$S2.json" >"$work/c" && cp "$work/c" "$KLEPSYDRA_DIR/fleet/$S2.json"
keepfile 4 "$o" "from before the restart" 1.1 w1; pass_once
check "one from an earlier tmux server waits while the agent's row is as old: that number is another's now" \
  "$(subs w1 'before the restart') $(subs orch 'before the restart') $(kept_n)" "0 0 1"
card "$S2" "$w"; pass_once
check "one from an earlier tmux server goes by the agent's name, never by the number" "$(subs w1 'before the restart') $(subs orch 'before the restart')" "1 0"
keepfile 4b "$o" "server not known" - w1; pass_once
check "...as does one whose tmux server is not known" "$(subs w1 'server not known') $(subs orch 'server not known') $(kept_n)" "1 0 0"
state orch '{"above":["⏺ Done."],"rc":"on","input":"AJ types"}'
keepfile 5 orchestrator "first"; keepfile 6 orchestrator "second"
pass_once
state orch '{"above":["⏺ Done."],"rc":"on","clear":true,"on_submit":"none"}'
pass_once
state w1 "$IDLE"; : >"$work/w1.log"
printf '%%5\tghost\t%s\t%s\t%s\t%s\n' "$work/brief.src" "$S1" "$work" "$work/cfg-a" >>"$REGISTRY"
keepfile 90 "$w" "for one who never comes back" 1.1 ghost; keepfile 91 "$w" "for w1 himself" "" w1; pass_once
check "one that cannot go in holds back only those to the same agent, not who has that number now" "$(subs w1 'for w1 himself') $(kept_n)" "1 1"
rm -f -- "$FLEET_STATE/outbox/90.msg"
touch -d '-3 days' "$FLEET_STATE/outbox/unsure/"*
check "the doctor names those set aside until someone has read them" "$(bash "$here/doctor.sh" 2>/dev/null | grep -c 'may or may not have arrived')" "1"
: >"$FLEET_STATE/outbox/gone.msg.pasted"; : >"$FLEET_STATE/outbox/.new-x"; : >"$FLEET_STATE/outbox/.new-now"
touch -d '-3 days' "$FLEET_STATE/outbox/.new-x"; touch -d '-40 days' "$FLEET_STATE/outbox/unsure/1.msg"; pass_once
check "what stopped senders left is cleared away, and what was set aside a month ago" \
  "$(cd "$FLEET_STATE/outbox" && find . -name '.new-*' -o -name '*.pasted' | paste -sd,) $(find "$FLEET_STATE/outbox/unsure" -type f | wc -l)" "./.new-now 1"
late='{"above":["⏺ Done."],"rc":"on","echo_delay":7}'
w=$(pane w2 "$late"); up "$w"
rm -f -- "$FLEET_STATE/outbox/unsure/"*
keepfile 8 "$w" "shows late" "" w2
bash "$here/send.sh" --kept "$FLEET_STATE/outbox/8.msg" >"$work/s8.out" 2>/dev/null
check "one whose paste shows too late is not sent twice: set aside" "$(cat "$work/s8.out") $(kept_n) $(cd "$FLEET_STATE/outbox/unsure" && echo *)" "held 0 8.msg"
hold_pane "$w" env FLEET_MOVE_WAIT_S=1 bash "$here/send.sh" "$w" "to a pane with no agent" >/dev/null 2>&1
check "a kept message's line has no empty field, which would shift those after it" "$(head -qn 1 "$FLEET_STATE"/outbox/*.msg | tr '\t' ' ')" "$w 0 $(fleet_server) -"
rm -f -- "$FLEET_STATE/outbox/"*.msg
check "kept messages go in the order they were sent" "$(grep -oE 'first|second' "$work/orch.log" | paste -sd,)" "first,second"
}

part_worker() {
echo "a worker's move (fresh)"
reset; orch; rm -f -- "$FLEET_STATE/orchestrator.rotate"; : >"$work/w1.log"
rm -f -- "$KLEPSYDRA_DIR/fleet/$S1.json" "$FLEET_STATE/orchestrator.session"; worker
during <<EOF
bg s1 bash "$here/send.sh" "$w" "a word to the worker"
bg s2 bash "$here/send.sh" "\$NEW" "to its new number already"
EOF
relaunch; n=$(cat "$work/new.pane")
check "a message to a worker waits, and the move goes through" "$(cut -f1 "$REGISTRY") $(alive_pane "$w")" "$n 0"
check "...and reaches its new session, once" "$(over s1) new=$(subs new 'word to the worker') old=$(subs w1 'word to the worker')" "sent 0 new=1 old=0"
check "...as does one to the new number, which waits for the same" "$(over s2 | sed 's/queued/sent/') $(subs new 'new number already')" "sent 0 1"
state new "$IDLE"
check "a message to the number it had finds it" "$(fsend "$w" "a second word") $(subs new 'second word')" "sent 1"
check "its new pane is marked until the move is decided, and not after" "$(cat "$work/keep-mark") $(find "$FLEET_STATE/launching" -type f | wc -l)" "1 0"
check "what the move started does not keep the lock" "$(pane_moving "$w" && echo held || echo free) $(pane_moving "$n" && echo held || echo free)" "free free"

printf '%s' '{"above":["Waiting for the handover stop"],"rc":"on","on_submit":"none","exit_on_exit":false}' >"$work/new.json"
FLEET_KEEP_MARK=1 FLEET_READY_WAIT=60 FLEET_LAUNCHER="$work/launcher" FLEET_CLAUDE="python3 -I $fake $work/new.json $work/new.log" setsid bash "$here/launch.sh" w5 "$work/brief.src" >/dev/null 2>&1 & pid=$!
until_ok 20 compgen -G "$FLEET_STATE/launching/%*" >/dev/null; had=$(find "$FLEET_STATE/launching" -type f | wc -l)
if kill -0 -- "$pid" 2>/dev/null; then
  kill -TERM -- "-$pid"; wait "$pid" 2>/dev/null
  check "a launch that is stopped before it names its pane leaves no mark on it" "$had $(find "$FLEET_STATE/launching" -type f | wc -l)" "1 0"
else
  check "a launch that is stopped before it names its pane is still running for the stop" "launch already ended before stop" "launch still running"
fi

reset; worker; echo NOT-DELIVERED >"$work/brief-state"
during <<EOF
bg s1 bash "$here/send.sh" "$w" "the move failed"
bg s2 bash "$here/send.sh" "\$NEW" "to the lost one"
EOF
relaunch
check "a worker's move that fails: the old session has both messages, once each" \
  "$(cut -f1 "$REGISTRY") $(over s1) $(subs w1 'the move failed') $(over s2 | sed 's/queued/sent/') $(subs w1 'to the lost one')" "$w sent 0 1 sent 0 1"

reset; worker
printf 'printf %%s %q >"%s"; sleep 0.8\n' '{"above":["⏺ Done."],"rc":"on","input":"AJ types this"}' "$work/w1.json" >"$work/during"
relaunch
check "what the user types into a worker meanwhile stops its move" "$(cut -f1 "$REGISTRY") $(input_text "$(screen "$w")") $(alive_pane "$(cat "$work/new.pane")")" "$w AJ types this 0"
}

part_writers() {
echo "who else writes into a pane"
reset; worker; printf 'x' >"$work/msg"
check "no fleet typer gets into a pane that a move holds" "$(hold_pane "$w" inbox_deliver "$w" "$work/msg" any) $(subs w1 x)" "not-pasted 0"
check "...nor into one whose lock alone is held" "$( ( exec 8>>"$FLEET_STATE/locks/move-${w#%}"; flock 8; pane_locked "$w" echo typed ); echo $?)" "75"
check "...but the mover itself" "$(pane_hold "$w" pane_locked "$w" echo typed)" "typed"
: >"$FLEET_LOG"; state w1 '{"above":["x"]}'
hold_pane "$w" pass_once
check "the resume service does not even try such a pane" "$(jq -r --arg p "$w" 'select(.pane == $p) | .event' "$FLEET_LOG" | paste -sd,)" ""
: >"$work/w1.log"; state w1 '{"above":["x"],"menu":"limit","rc":"on"}'
hold_pane "$w" pass_once
( exec 8>>"$FLEET_STATE/locks/send-${w#%}"; flock 8; FLEET_SEND_WAIT=1 pass_once )
check "its limit menu gets no Enter then, nor while another typer is at the pane" "$(grep -c 'KEY\|MENU\|SUBMIT\|LIMIT' "$work/w1.log")" "0"
state w1 "$IDLE"

mkdir -p "$FLEET_STATE/locks"
( for _ in $(seq 30); do ( move_share "$w" 0 && sleep 0.4 ) & sleep 0.2; done; wait ) & tp=$!
sleep 0.5
check "typers one after another, never one moment without, do not keep a mover out" "$(FLEET_MOVE_LOCK_S=3 pane_hold "$w" echo moved)" "moved"
wait "$tp"
reset; worker; printf 'x' >"$work/msg"
( pane_take "$w" 5 && : >"$work/s2.in" && until_ok 5 pane_moving "$w" && inbox_deliver "$w" "$work/msg" any >"$work/s2.got" ) &
until_ok 10 test -e "$work/s2.in"; pane_hold "$w" true; wait
check "a send that is in when a mover comes is let finish" "$(cat "$work/s2.got") $(subs w1 x)" "sent 1"

reset; worker
( pane_take "$w" 1; printf 'x' >"$work/msg" ) # took part, typed nothing
before=$(date +%s%N); FLEET_MOVE_SETTLE_S=3 pane_hold "$w" true
check "a mover does not wait for a prompt that nobody typed" "$(( ($(date +%s%N) - before) / 1000000 < 1500 ))" "1"
fsend "$w" "just before it" >/dev/null; before=$(date +%s%N)
FLEET_MOVE_SETTLE_S=5 pane_hold "$w" true
check "a mover waits until what was just typed must show" "$(( ($(date +%s%N) - before) / 1000000 >= 1000 ))" "1"
reset; worker
card "$S1" "$w"; stamp=$(prompt_stamp "$w")
jq -c '.prompt.at += 3000' "$KLEPSYDRA_DIR/fleet/$S1.json" >"$work/c" && cp "$work/c" "$KLEPSYDRA_DIR/fleet/$S1.json"
rm -f -- "$work/new.pane"
fresh "$w" w1 "$work/brief.src" why "$work/cfg-a" "" "$stamp" >/dev/null; rc=$?
check "a worker whose pane changed while its move waited is not moved: nothing launched" "$rc $([[ -e $work/new.pane ]] && echo launched) $(logged fleet.fresh.put_off)" "1  1"
reset; orch
printf '%s' "$(prompt_stamp "$o")" >"$work/stamp0"
mkdir -p "$FLEET_STATE/locks"; rm -f -- "$work/new.pane"
( exec 8>>"$FLEET_STATE/locks/move-${o#%}"; flock -s 8; : >"$work/s1.has"; until_ok 40 grep -q '"fleet.move.started"' "$FLEET_LOG"
  sleep 1.5; jq -c '.prompt.at += 3000' "$KLEPSYDRA_DIR/fleet/$S1.json" >"$work/c" && cp "$work/c" "$KLEPSYDRA_DIR/fleet/$S1.json" ) &
until_ok 10 test -e "$work/s1.has"; pass_once; wait
check "nor is the orchestrator: a message that was on its way in put his move off" "$(leads) $([[ -e $work/new.pane ]] && echo launched) $(logged fleet.orchestrator.move.put_off)" "$o  1"
}

part_clear() {
echo "the /clear in place (fleet fresh-now)"
reset; worker
state w1 '{"above":["⏺ Done."],"rc":"on","rc_delay":1,"submit_delay":1,"on_submit":"none"}'
bash "$here/fresh-now.sh" "$w" >"$work/fn.out" 2>&1 & fp=$!
until_ok 20 grep -q "^SUBMIT /clear" "$work/w1.log"; got=$(FLEET_MOVE_WAIT_S=60 fsend "$w" "between clear and brief"); wait "$fp"
order=$(grep -oE '^SUBMIT (/clear|between|You|Fresh)' "$work/w1.log" | cut -d' ' -f2 | sed -E 's/^(You|Fresh)$/brief/' | uniq | paste -sd,)
check "a message meanwhile waits for the brief: never between /clear and it" "$got $order" "sent /clear,brief,between"
}

part_tick() {
echo "no deadlock with fleet schedule"
reset; orch '{"above":["⏺ Done. done 11:50 AM"],"rc":"on","exit_on_exit":true,"submit_delay":2}'
python3 -I "$here/schedule.py" add tick1 --in 1m --prompt "the schedule speaks" >/dev/null
jq --argjson n "$(( $(date +%s) - 5 ))" '(.. | objects | select(has("next")) | .next) = $n' "$FLEET_STATE/schedule.json" >"$work/sj" && cp "$work/sj" "$FLEET_STATE/schedule.json"
mv -- "$FLEET_STATE/orchestrator.rotate" "$work/rot"
# The tick asks for his pane after it saw no rotation due and before it sends: the move begins right there.
cat >"$work/orch-pane" <<EOF
#!/usr/bin/env bash
mv -- "$work/rot" "$FLEET_STATE/orchestrator.rotate"; sleep 2
cat "$FLEET_STATE/orchestrator.pane"
EOF
chmod +x "$work/orch-pane"
t0=$SECONDS
FLEET_ORCH_PANE_CMD="$work/orch-pane" python3 -I "$here/schedule.py" tick >"$work/tick.out" 2>&1 & tp=$!
until_ok 30 test -e "$FLEET_STATE/orchestrator.rotate"
timeout 60 bash "$here/resume-at-reset.sh" --once >"$work/pass.out" 2>&1; wait "$tp"
cat "$work/orch.log" "$work/new.log" 2>/dev/null >"$work/both.log"
check "a tick that sends while it holds its lock, and a handover at the same time: both end, the message in once" \
  "$(( SECONDS - t0 < 45 )) $(grep -c '^SUBMIT.*the schedule speaks' "$work/both.log")" "1 1"
}

part_restart() {
echo "after a tmux restart: the orchestrator's record is as old as the last server"
reset; worker; server_card
printf '%s\n' "$w" >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' "$S2" >"$FLEET_STATE/orchestrator.session"
touch -d '-1 hour' "$FLEET_STATE/orchestrator.pane"
printf '## Running now\n\n## Next\n' >"$FLEET_QUEUE_MD"
check "a message to 'orchestrator' never goes to the worker who has that number now" "$(fsend orchestrator "for him alone"; echo $?) $(subs w1 'for him alone')" "2 0"
mkdir -p "$FLEET_STATE/outbox"; printf 'orchestrator\t0\t%s\t\nkept for him' "$(fleet_server)" >"$FLEET_STATE/outbox/1.msg"
pass_once
check "...nor one that was kept: it waits for him" "$(subs w1 'kept for him') $(kept_n)" "0 1"
rm -f -- "$FLEET_STATE/outbox/1.msg"
echo "%77	w9	$work/brief.src	$S1-x	$work	$work/cfg-a" >>"$REGISTRY"
bash "$here/done.sh" w9 "a finish meanwhile" >/dev/null 2>&1
check "...nor a finished agent's report: the queue file has it" "$(subs w1 'a finish meanwhile') $(grep -c 'a finish meanwhile' "$FLEET_QUEUE_MD")" "0 1"
hold_pane "$w" env FLEET_MOVE_WAIT_S=1 bash "$here/send.sh" "$w" "for the worker" >/dev/null 2>&1
check "and one that waits for that worker is kept as the worker's" "$(head -n 1 "$FLEET_STATE"/outbox/*.msg | cut -f1)" "$w"
}

part_same_pane() {
echo "after a tmux restart he resumed in a pane of the same number: his record is old, and right"
reset; orch; no_rotation; server_card; touch -d '-1 hour' "$FLEET_STATE/orchestrator.pane"
check "a message to 'orchestrator' reaches him" "$(fsend orchestrator "still him") $(subs orch 'still him')" "sent 1"
printf '%s\tw1\t%s\t%s\t%s\t%s\n' "$o" "$work/brief.src" "$S1" "$work" "$work/cfg-a" >"$REGISTRY"
check "...but not a worker whose session the record names" "$(fsend orchestrator "not him"; echo $?) $(subs orch 'not him')" "2 0"
: >"$REGISTRY"; printf '%s' "$S1" >"$FLEET_STATE/orchestrator.session"
check "...a record written by hand, with no end of line, is as good" "$(orch_rec_here; echo $?)" "0"
server_card 9000
check "...nor who is there when his session is one of the last server's" "$(orch_rec_here; echo $?)" "1"
server_card; mv -- "$FLEET_PROC/40001" "$FLEET_PROC/gone-40001"
check "...nor when his claude has ended" "$(orch_rec_here; echo $?)" "1"
mv -- "$FLEET_PROC/gone-40001" "$FLEET_PROC/40001"
}

part_callers() {
echo "who takes 'kept' for an answer, and who records a move"
reset; orch; no_rotation
dr_append "$(( $(date +%s) - 900 ))" w8 %77 not-sent "a late report"
hold_pane "$o" env FLEET_MOVE_WAIT_S=1 bash "$here/inbox.sh" deliver w8 >"$work/in.out" 2>/dev/null
check "fleet inbox: a report kept during a move counts as delivered" "$(cat "$work/in.out") $(cut -f4 "$FLEET_STATE/done-reports.tsv")" "delivered: w8 (kept) kept"
pass_once; bash "$here/inbox.sh" deliver --all >"$work/in.out" 2>&1
check "...and arrives once" "$(subs orch 'a late report') $(cat "$work/in.out")" "1 no unread reports"
state orch "$IDLE"

state orch '{"above":["⏺ Done."],"rc":"on","enter_ignore":99}'
: >"$FLEET_STATE/done-reports.tsv"; dr_append "$(( $(date +%s) - 900 ))" w7 %77 not-sent "stays in his box"
cat >"$work/waits.sh" <<EOF
FLEET_MOVE_WAIT_S=20 bash "$here/inbox.sh" deliver w7 >"$work/in.out" 2>/dev/null &
for _ in \$(seq 100); do grep -q kept "$FLEET_STATE/done-reports.tsv" && break; sleep 0.1; done
EOF
hold_pane "$o" bash "$work/waits.sh"; until_ok 25 grep -q 'held' "$FLEET_STATE/done-reports.tsv"
check "one that waited and then stayed in his box is no kept one" "$(cut -f4 "$FLEET_STATE/done-reports.tsv")" "held"
reset; orch; no_rotation

echo "%77	w9	$work/brief.src	$S1-x	$work	$work/cfg-a" >"$REGISTRY"
cat >"$work/killed.sh" <<EOF
setsid bash "$here/done.sh" w9 "its sender was stopped" >/dev/null 2>&1 & pid=\$!
for _ in \$(seq 100); do grep -q '"fleet.send.waits"' "$FLEET_LOG" && break; sleep 0.1; done
if ! grep -q '"fleet.send.waits"' "$FLEET_LOG"; then
  echo sender-exited-before-wait >"$work/done-sender-state"
elif kill -0 -- "-\$pid" 2>/dev/null; then
  echo sender-waiting >"$work/done-sender-state"
  kill -KILL -- "-\$pid"
else
  echo sender-exited-before-stop >"$work/done-sender-state"
fi
EOF
: >"$FLEET_LOG"; hold_pane "$o" bash "$work/killed.sh" 2>/dev/null
check "stopped done sender setup reached its wait before the stop" "$(cat "$work/done-sender-state" 2>/dev/null)" "sender-waiting"
awk -F'\t' -v OFS='\t' '{ $1 -= 900 } { print }' "$FLEET_STATE/done-reports.tsv" >"$work/dr" && cp "$work/dr" "$FLEET_STATE/done-reports.tsv"
pass_once; bash "$here/inbox.sh" deliver --all >"$work/in.out" 2>&1
check "a fleet done that is stopped while it waits: its report arrives, and is not offered again" "$(subs orch 'its sender was stopped') $(cat "$work/in.out")" "1 no unread reports"
state orch "$IDLE"

printf '#!/usr/bin/env bash\necho kept\n' >"$work/says-kept"; chmod +x "$work/says-kept"
check "a watcher's word to him that is kept counts as told" "$(orch_runs() { :; }; FLEET_SEND_CMD="$work/says-kept" orch_tell "a word"; echo "$? $TOLD")" "0 kept"

mkdir -p "$FLEET_STATE/ci"; : >"$FLEET_STATE/ci/alerts.jsonl"; : >"$FLEET_LOG"
cat >"$work/watch.sh" <<EOF
FLEET_MOVE_WAIT_S=1 FLEET_WATCH_IDLE_S=0 FLEET_WATCH_TICK_S=1 bash "$here/watch-loop.sh" >/dev/null 2>&1 & pid=\$!
sleep 1
printf '%s\n' '{"wake": true, "kind": "red", "repo": "klepsydra", "branch": "main", "text": "kept red", "run_id": 1}' >>"$FLEET_STATE/ci/alerts.jsonl"
for _ in \$(seq 200); do grep -q '"fleet.watch.wake"' "$FLEET_LOG" && break; sleep 0.1; done
sleep 3; kill "\$pid"
EOF
hold_pane "$o" bash "$work/watch.sh"
check "the pane watcher: a wake that is kept is done with" "$(jq -r 'select(.event == "fleet.watch.wake") | .result' "$FLEET_LOG") $(kept_n)" "kept 1"
pass_once
check "...and wakes him once" "$(subs orch 'kept red')" "1"

server_card
reset; worker; jq -c '.claude.pid = 49999' "$KLEPSYDRA_DIR/fleet/$S1.json" >"$work/c" && cp "$work/c" "$KLEPSYDRA_DIR/fleet/$S1.json"
t kill-pane -t "$w"; bash "$here/recover.sh" --no-orchestrator >"$work/rec.out" 2>&1; n=$(cat "$work/new.pane")
check "fleet recover: a message to a worker's old number finds the new one" "$(fsend "$w" "after recover") $(subs new 'after recover')" "sent 1"

reset; orch; no_rotation; jq -c '.claude.pid = 49999' "$KLEPSYDRA_DIR/fleet/$S1.json" >"$work/c" && cp "$work/c" "$KLEPSYDRA_DIR/fleet/$S1.json"
t kill-pane -t "$o"; bash "$here/recover.sh" >"$work/rec.out" 2>&1
check "...and to the orchestrator's" "$(leads) $(fsend "$o" "after his recover") $(subs new 'after his recover')" "$(cat "$work/new.pane") sent 1"

reset; orch; no_rotation; old=$(t new-window -d -P -F '#{pane_id}' -t fleet: "sleep 1000"); t kill-pane -t "$old"
printf '%s\n' "$old" >"$FLEET_STATE/orchestrator.pane"; bash "$here/recover.sh" >"$work/rec.out" 2>&1
check "...and when he runs in another pane than his record said" "$(leads) $(fsend "$old" "to the pane on record") $(subs orch 'to the pane on record')" "$o sent 1"

reset; orch; no_rotation; n=$(pane new "$IDLE"); up "$n"; card "$S2" "$n"; t kill-pane -t "$o"
jq -c '.orchestrator = true' "$KLEPSYDRA_DIR/fleet/$S2.json" >"$work/c" && cp "$work/c" "$KLEPSYDRA_DIR/fleet/$S2.json"
TMUX="/tmp/tmux-1/$FLEET_SOCK,1,0" TMUX_PANE=$n CLAUDE_CODE_SESSION_ID=$S2 bash "$here/handoff.sh" --resume >"$work/ho.out" 2>&1
check "a handover by hand (fleet handoff --resume): the same" "$(leads) $(fsend "$o" "after a hand-made one") $(subs new 'after a hand-made one')" "$n sent 1"
}

part_moved() {
echo "moved.tsv: whom an old number means"
reset; o=$(pane orch "$IDLE"); up "$o"; srv=$(fleet_server)
printf '%s\t%%501\t%%502\t1\n%s\t%%502\t%%503\t2\n9.9\t%%503\t%%504\t3\n%s\t%%505\t%%501\t4\n%s\t%%503\t%%501\t5\n' "$srv" "$srv" "$srv" "$srv" >"$FLEET_STATE/moved.tsv"
check "a chain is followed to its end, one that comes back ends too, another server's line is not this one's" \
  "$(pane_of %501) $(pane_of %502) $(pane_of %503) $(pane_of %504) $(pane_of %505) $(pane_of %506)" "%501 %501 %501 %504 %501 %506"
for i in $(seq 520); do printf '%s\t%%9\t%%8\t1\n' "$srv"; done >"$FLEET_STATE/moved.tsv"
pane_moved %1000 %1001
check "it does not grow without end, and other servers' lines go" "$(wc -l <"$FLEET_STATE/moved.tsv") $(pane_of %1000)" "500 %1001"
check "a pane that is gone, with nobody after it, is refused as before" "$(fsend %99999 "x"; echo $?) $(fsend fleet:1 "x"; echo $?)" "2 2"
}

part_unread() {
echo "a report the old pane refused is named to the successor (#1317)"
by_hand() { TMUX="/tmp/tmux-1/$FLEET_SOCK,1,0" TMUX_PANE=$n CLAUDE_CODE_SESSION_ID=$S2 bash "$here/handoff.sh" --resume >"$work/ho.out" 2>"$work/ho.err"; }
# What resume said of the reports: from its line to the next step, each time cut to WHEN.
named() { awk '/^unread: / { on = 1; print; next } /^[a-z]+: / { on = 0 } on' "$work/ho.out" | sed -E 's/, [0-9]{4}-[0-9-]+T[0-9:]+[+-][0-9]{4}, /, WHEN, /'; }
reset; orch; no_rotation
printf '%%77\tw9\t%s\t%s-x\t%s\t%s\n' "$work/brief.src" "$S1" "$work" "$work/cfg-a" >"$REGISTRY"
# shellcheck disable=SC2329 # until_ok calls it
typed() { [[ $(screen "$o") == *"half a line"* ]]; }
t send-keys -t "$o" -l "half a line of his"; until_ok 10 typed
bash "$here/done.sh" w9 "PR #9 open, CI green" >/dev/null 2>&1
check "the old pane refuses it" "$(cut -f2,4 "$FLEET_STATE/done-reports.tsv")" "w9	not-pasted"
n=$(pane new "$IDLE"); up "$n"; card "$S2" "$n"; t kill-pane -t "$o"
jq -c '.orchestrator = true' "$KLEPSYDRA_DIR/fleet/$S2.json" >"$work/c" && cp "$work/c" "$KLEPSYDRA_DIR/fleet/$S2.json"
by_hand
one="unread: 1 report never reached an orchestrator. Read it, then mark it read: fleet inbox ack NAME
  w9 (%77, WHEN, not-pasted):
    PR #9 open, CI green"
check "its successor's resume names it, with its text and how to mark it read" "$(named)" "$one"
by_hand
check "...and again until it is marked" "$(named)" "$one"
check "...and sends nothing" "$(subs new 'PR #9 open')" "0"
at=$(( $(date +%s) - 900 ))
dr_append "$at" w8 %78 limited $'first line\n\tindented, C:\\new\nfailed: no step of resume'
dr_append "$at" w7 %79 sent "arrived"; dr_append "$at" w6 %80 acked "read"; dr_append "$at" w5 %81 kept "on its way"; dr_append "$(date +%s)" w4 %82 pending "being sent"
printf '%s\tw3\t%%83\tnot-pasted\n' "$at" >>"$FLEET_STATE/done-reports.tsv"
bash "$here/inbox.sh" ack w9 >/dev/null
by_hand
check "one with line breaks and a tab stays whole; one marked, delivered or on its way is not named" "$(named)" "unread: 2 reports never reached an orchestrator. Read each, then mark it read: fleet inbox ack NAME
  w8 (%78, WHEN, limited):
    first line
    	indented, C:\\new
    failed: no step of resume
  w3 (%83, WHEN, not-pasted):
    (no text was kept: see $FLEET_QUEUE_MD)"
bash "$here/inbox.sh" ack --all >/dev/null
dr_append "$at" "" %84 refused "no name"; by_hand
check "one with no name says what marks it" "$(named)" "unread: 1 report never reached an orchestrator. Read it, then mark it read: fleet inbox ack NAME (with no name: ack --all, which marks every one)
  %84 (%84, WHEN, refused):
    no name"
bash "$here/inbox.sh" ack --all >/dev/null; by_hand
check "with none left it says nothing of reports" "$(grep -cE '^unread|never reached' "$work/ho.out") $(grep -c '^ok: records already name' "$work/ho.out")" "0 1"
rm -f -- "${FLEET_STATE:?}/done-reports.tsv"; mkdir "$FLEET_STATE/done-reports.tsv"; : >"$FLEET_STATE/done-reports.tsv/x"; by_hand
check "a record that does not read is a failed step, never no report" "$(grep -c '^failed: the reports not delivered could not be read' "$work/ho.out")" "1"
rm -r -- "${FLEET_STATE:?}/done-reports.tsv"
}

[[ -n $ONE ]] || { echo "test_handover: no part named" >&2; exit 2; }
"part_$ONE"
[[ $fail == 0 || -n ${HANDOVER_MUTATING:-} ]] || { echo "the fleet log of its last case:"; jq -r '[.level, .event, .pane, .message[:140]] | map(. // "") | join(" ")' "$FLEET_LOG" | tail -n 25; }
printf '\n%s passed, %s failed\n' "$pass" "$fail"
(( fail == 0 ))
