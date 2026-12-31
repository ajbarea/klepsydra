#!/usr/bin/env bash
# Tests for fleet keepalive against fixtures: session files and a stand-in
# /proc for the orchestrator and workers, a fleet accounts --json answer, queue.md,
# needs-you.md, a ps listing, and stand-ins for fleet send, fleet recover, gh and
# systemctl. Starts no tmux server.
# Run: make test-keepalive
#      bash fleet/test_keepalive.sh --mutate   each guard mutated in turn must turn a case red
#      (KEEPALIVE_MUTATE_ONLY=REGEX: only the mutants whose name matches)
set -uo pipefail

here=$(cd "$(dirname "$0")" && pwd)
KA=${KEEPALIVE_SH:-$here/keepalive.sh}

# Each guard in keepalive.sh replaced in turn: the suite must fail on every one.
# "texts" only prints each guard whose text the code no longer holds once.
mutants() { # run|texts
  python3 -I -u - "$here" "$0" "$1" <<'PY'
import os, shutil, subprocess, sys, tempfile
here, test, todo = sys.argv[1:]
M = [
    ("nudge: open work is never enough", "if (( n == 0 )); then", "if true; then"),
    ("nudge: an idle worker counts as running", '"$WORKER_AT_WORK_JQ" "$KLEPSYDRA_DIR/fleet/$sid.json"', '"true" "$KLEPSYDRA_DIR/fleet/$sid.json"'),
    ("worker: an idle one counts (lib)", "' (.state | IN(\"error\", \"new\") | not) and ('\"$TURN_DONE_JQ\"' | not)", "' (.state | IN(\"error\", \"new\") | not)", "lib.sh"),
    ("worker: an errored session counts (lib)", "(.state | IN(\"error\", \"new\") | not) and ('\"$TURN_DONE_JQ\"' | not)", "('\"$TURN_DONE_JQ\"' | not)", "lib.sh"),
    ("worker: a stale one counts (lib)", "  and ('\"$FILE_AT_JQ\"' | fresh)'", "'", "lib.sh"),
    ("recover: a live orchestrator with no session file recovered", "  [[ $ORCH == dead ]] && orch_runs || return 1", "  return 1"),
    ("runs: any process in the pane counts", '  [[ ${claude_argv[0]-} == claude || ${claude_argv[0]-} == */claude ]] || return 1\n', "", "lib.sh"),
    ("runs: --resume ignored", "  argv_session --session-id --resume\n", "  argv_session --session-id\n", "lib.sh"),
    ("runs: a pane from an earlier server counts", "(( at >= se )) || return 1", "true", "lib.sh"),
    ("runs: another agent's session counts", '  ! grep -qxF -- "$RUN_SID" < <(cut -f4 "$REGISTRY" "$fin" 2>/dev/null | grep -vxF -- "$2")', "  true", "lib.sh"),
    ("runs: a cleared worker's launch id refused", '  [[ -z $RUN_SID || $RUN_SID == "$2" ]] && return 0\n  ! grep', '  [[ -z $RUN_SID || $RUN_SID == "$2" ]] && return 0\n  return 1\n  ! grep', "lib.sh"),
    ("recover: the hold-off logged every pass", '    [[ ${S[last_result]:-} == "orchestrator gone: held off by worker $w"* ]] ||\n      flog WARN "orchestrator gone, but worker', '    flog WARN "orchestrator gone, but worker'),
    ("runs: not nudged, only held", "  ORCH=alive OPANE=$(orchestrator) OSID=$RUN_SID FILE_GONE=1", "  save x; exit 0"),
    ("recover: a worker running unseen ignored", "  elif w=$(unseen_workers | head -n 1) && [[ -n $w ]]; then", "  elif false; then"),
    ("postponed: a prompt puts every step back", "(( nudges > 0 && $(num postponed) <= $(num nudged_at) ))", "(( nudges > 0 ))"),
    ("orchestrator: his subagent ignored (lib)", '\n  or any(.background[]?; .kind == "agent" and (.at | fresh)))', ")", "lib.sh"),
    ("orchestrator: any background counts (lib)", '.kind == "agent" and (.at | fresh)', "true", "lib.sh"),
    ("orchestrator: a hung turn counts (lib)", "' ('\"$FILE_AT_JQ\"' | fresh) and .state", "' .state", "lib.sh"),
    ("orchestrator: waiting on AJ counts as work (lib)", ' and .state != "needs_you" and (', " and (", "lib.sh"),
    ("orchestrator: background shells read as a turn (lib)", '(.state == "working" and .reason != "background")', '(.state == "working")', "lib.sh"),
    ("dead: the doctor's words missed (lib)", "ENGINE_DEAD_RE='not signed in|delegates fail'", "ENGINE_DEAD_RE='delegates fail'", "lib.sh"),
    ("re-nudge: no 20-minute wait", "if (( nudges <= 1 && $(num nudged_at) > 0 && since < WAIT_S )); then", "if false; then"),
    ("push: never after the second nudge", "if (( since >= WAIT_S )); then", "if false; then"),
    ("push: AJ told more than once", "if (( nudges >= 2 && $(num pushed) )); then", "if false; then"),
    ("recover: no gap between tries", "elif (( now - $(num recover_at) < RECOVER_GAP_S )); then", "elif false; then"),
    ("recover: tmux-watch's pending recover ignored", "  if [[ -s $PENDING && -n", "  if [[ -z x && -n"),
    ("recover: no room is no bar", "  room_on\n  if [[ -z $ROOM ]]; then", "  room_on\n  if false; then"),
    ("recover: never", "if [[ $ORCH == dead ]]; then", "if false; then"),
    ("needs-you: a missing file on drop is a failure (ci_watch)", "        missing_ok=True,\n        **fields,", "        missing_ok=False,\n        **fields,", "ci_watch.py"),
    ("recover: no interop is no bar", "    if ! fleet_interop; then", "    if false; then"),
    ("quiet: the all-spent quiet ignored", "if (( $(num quiet_until) > now )); then", "if false; then"),
    ("all spent: never detected", "room=$ROOM\nif [[ -z $room ]]; then", "room=$ROOM\nif false; then"),
    ("working: a running worker ignored", "if [[ -n $running ]]; then", "if false; then"),
    ("working: a headless job is no worker", '*"headless.sh --run "* | *"/delegate.sh "*)', '*"/delegate.sh "*)'),
    ("working: any process naming delegate.sh is a worker", '| *"/delegate.sh "*)', '| *"delegate.sh"*)'),
    ("off: the pause ignored", 'if [[ -e $OFF_F ]]; then save "paused"; exit 0; fi', ":"),
    ("span: every span logged", "  if (( end - since > SPAN_S )); then", "  if true; then"),
    ("limited: a limited send counts as a nudge", "  limited)", "  limited-never)"),
    ("room: a window at the edge counts as room", "room: (.five_hour_room > $thr and", "room: (.five_hour_room >= $thr and"),
    ("room: one of two same-named records with room is no room", "room: (if any(.[]; .room == true) then true", "room: (if all(.[]; .room == true) then true"),
    ("#849: an early exit reads no allowances", "the strip on an old one (#849). room_on reuses this read.\naccounts\n", "the strip on an old one (#849). room_on reuses this read.\n"),
    ("#849: a Copilot reading still gives room", 'and name != "Copilot" and (.windows', "and (.windows"),
    ("#849: an unknown Copilot room is room", '{name: name, room: ((.room_pct | type) == "number" and .room_pct > 0),', '{name: name, room: ((.room_pct | type) != "number" or .room_pct > 0),'),
    ("room: unread accounts read as spent", 'if [[ -z $ACC || -z $ENG ]]; then ROOM=unread; return; fi', ":"),
    ("work: labelled issues asked for always", "if (( q + r == 0 )); then", "if true; then"),
    ("#444: the nudge never waits for the tick lock", 'if ! tick_lock; then\n  save "miss: held while', 'if false; then\n  save "miss: held while'),
    ("#444: a recover never waits for the tick lock", '    if ! tick_lock; then\n      MOVING=1', '    if false; then\n      MOVING=1'),
    ("#444: a rotation waiting for quiet holds no nudge", "if rotation_hold; then", "if false; then"),
    ("#444: a move during the pass unseen", '!= "$OREC" ]]; then', '== x ]]; then'),
    ("#444: a mark for any session holds (lib)", '[[ -n $sid && $sid == "$osid" && $at', '[[ -n $sid && $at', "lib.sh"),
    ("#444 hold lifetime: a mark merely due, or given up, holds (lib)", '  [[ $hold == hold ]] || return 1\n', "", "lib.sh"),
    ("#444: a mark of any age holds (lib)", '(( d >= -60 && d + 10#$held < ROTATE_HOLD_S ))', '(( d < 999999999 ))', "lib.sh"),
    ("no orchestrator: a fleet-less machine is acted on", 'if [[ $ORCH == none ]]; then save "no orchestrator on record"; exit 0; fi', ":"),
    ("lock: two passes at once", 'if [[ ${KEEPALIVE_LOCKED:-} != "$FLEET_STATE" ]]; then', "if false; then"),
    ("postponed: his turn seen after the nudge ignored", '  (( $(num nudges) > 0 )) && postpone "a turn or a subagent of his"\n', ""),
    ("postponed: a prompt reaching him ignored", "(( $(orch_other_prompt_at) >= from )); then\n  postpone", "false; then\n  postpone"),
    ("postponed: the wait ignores it", "(( $(num postponed) > from )) && from=$(num postponed)", ":"),
    ("postponed: a prompt resets the count", '  postpone "a prompt reached him"', '  answered "a prompt"; nudges=0'),
    ("runs: phylax's shell-parent shape ignored", "  if [[ $SHELLS == *\" $a \"* ]]; then", "  if false; then", "lib.sh"),
    ("runs: a shell with any number of children counts", "    (( ${#pc_kids[@]} == 1 )) && [[", "    (( ${#pc_kids[@]} >= 1 )) && [[", "lib.sh"),
    ("runs: a record naming an agent kept", '  [[ -n $own ]] && grep -qxF -- "$own" < <(cut -f4 "$REGISTRY" "$fin" 2>/dev/null) && own=""\n', "", "lib.sh"),
    ("unseen: an ended worker's file ignored", "    [[ -e $KLEPSYDRA_DIR/fleet/$sid.json ]] && continue\n", ""),
    ("trouble: ends the moment he is seen after a recover", "  (( $(num orch_bad_since) && now - $(num recover_at) < 2 * RECOVER_GAP_S )) && { WATCH=1; orch_back; return 0; }\n", ""),
    ("doctor: warns on any pass while trouble is open", "  S[orch_down]=$TROUBLE #", "  S[orch_down]=1 #"),
    ("trouble: a second recover in the span never tells", '      (( $(num orch_recovers) >= 2 )) && orch_escalate', "      false && orch_escalate"),
    ("trouble: the first recover tells", "      (( $(num orch_recovers) >= 2 )) && orch_escalate", "      (( $(num orch_recovers) >= 1 )) && orch_escalate"),
    ("trouble: recovers not counted", "      S[orch_recovers]=$(( $(num orch_recovers) + 1 ))\n", ""),
    ("span: a new boot is continuous", '[[ ${S[boot]:-} != "$BOOT" ]] && ASLEEP=1 S[recover_at]=""', ':'),
    ("on: ends the span", "WATCH=${S[orch_watch]:-} TROUBLE=${S[orch_down]:-} KEEP_RUN=1 save", "save"),
    ("flags: --help changes things", "    -h | --help) printf '%s\\n' \"$USAGE\"; sed", "    -h | --help) : >\"$FLEET_STATE/keepalive.state\"; printf '%s\\n' \"$USAGE\"; sed"),
    ("span: a recover from before a reboot still counts", '[[ ${S[boot]:-} != "$BOOT" ]] && ASLEEP=1 S[recover_at]=""', '[[ ${S[boot]:-} != "$BOOT" ]] && ASLEEP=1'),
    ("idle: a span the PC slept through runs on", '[[ -n $ASLEEP ]] && close_span "$(num last_run)"', ":"),
    ("span: a night's gap is continuous", "(( now - $(num last_run) > TROUBLE_GAP_S )) && ASLEEP=1", ":"),
    ("span: the recover count outlives it", '  S[orch_bad_since]="" S[orch_recovers]=""\nfi', '  S[orch_bad_since]=""\nfi'),
    ("trouble: AJ never told", "  (( now - from >= 2 * WAIT_S )) || return 0", "  return 0"),
    ("trouble: told every pass", "  [[ ${S[orch_told]:-} != @(down|1) ]] || return 0\n", ""),
    ("trouble: the line kept once he is back", '  orch_unsay\n  S[orch_bad_since]', "  S[orch_bad_since]"),
    ("#1276: down stays said within the hour after a recover", '    orch_unsay\n    return 0', "    return 0"),
    ("#1276: alive with no turn, the line stays", "        S[orch_seen]=$now\n        orch_unsay\n", ""),
    ("#1276: a move seen only by the recover branch", "  [[ $ORCH != dead ]] || move_seen\n", ""),
    ("#1276: a move takes back away with no room", "orch_unback() { [[ -n $MOVING || ", "orch_unback() { [[ "),
    ("#1276: a move not looked for in a quiet", "    orch_look; orch_unfiled || :", "    orch_state; orch_unfiled || :"),
    ("#1276: a move that ended during the pass not seen", "(( ! $(num orch_bad_since) )) || move_seen\n", ""),
    ("#1276: a move looked for only once a line stands", "(( ! $(num orch_bad_since) )) || move_seen", "[[ ${S[orch_told]:-} != back ]] || move_seen"),
    ("#1276: a move that ended still counts", '    MOVING="" # the lock is ours', "    : # the lock is ours"),
    ("#1276: no look at him after a recover", "    orch_state\n    orch_unfiled\n", ""),
    ("#1276: a recover he is back from says nothing", "      orch_back again\n", ""),
    ("#1276: back, then down again: the line waits", "elif [[ ${2:-} == now || ${S[orch_told]:-} == back ]]; then", "elif [[ ${2:-} == now ]]; then"),
    ("#1276: an unclear reading takes back away", "if [[ $ORCH != dead || -n $MOVING ]]; then (( ", "if false; then (( "),
    ("#1276: a move under way takes back away", "$ORCH != dead || -n $MOVING ]]", "$ORCH != dead ]]"),
    ("#1276: when he was last seen not kept", "=$(num orch_recovers)\n  S[orch_seen]=$now\n", "=$(num orch_recovers)\n"),
    ("#1276: back kept while he is gone with no room", "    orch_unback\n    save", "    save"),
    ("#1276: a line not looked at in a quiet", "    case $ORCH in alive | outside) orch_fine ;; dead) orch_unback ;; esac\n", ""),
    ("#1276: back said again every pass", '  [[ ${S[orch_told]:-} != back || ${1:-} == again ]] || return 0\n', ""),
    ("#1276: a brief with no turn called recovered", "if grep -q '^not recovered: orchestrator (%' <<<\"$out\"; then", "if false; then"),
    ("#1276: a line that could not be taken away forgotten", 'needs_you drop "$ORCH_MARK" || return 1; fi', 'needs_you drop "$ORCH_MARK" || :; fi'),
    ("#1276: an old state's down not known as one", "!= @(down|1) ]]", "!= down ]]"),
    ("trouble: unclear never escalates", '    orch_trouble "orchestrator unclear: live sessions belong to no agent and none is on record as Heph"; exit 0 ;;', '    save "orchestrator unclear"; exit 0 ;;'),
    ("doctor: trouble shows ok", "    [[ $st == ok ]] && st=warn\n    d+=\"; orchestrator down since", "    d+=\"; orchestrator down since"),
    ("runs: a pane without --session-id (hand start, --resume) ignored", "    prev=$a\n  done\n  return 0", "    prev=$a\n  done\n  return 1", "lib.sh"),
    ("answered: AJ's line kept after an answer", "  (( $(num pushed) )) && needs_you drop && S[pushed]=\"\"\n}", "}"),
    ("work: a failed user lookup reads as none", '[[ $user =~ ^[A-Za-z0-9][A-Za-z0-9-]{0,38}$ ]] || { echo "? ?"; return; }', ":"),
    ("answered: labelled issues compared", "(( qr < $(num nudged_work) ))", "(( n < $(num nudged_work) ))"),

    ("dead: never read", "\nengine_events\n", "\n"),
    ("dead: an old report counts", "&& (( now - at <= 1800 ))", ""),
    ("dead: a fallback counts as dead", '| test($re))', '| true)'),
    ("dead: the reason of a put-off read as the trouble", '| sub("^put off until .*?\\\\): "; "") ', ""),
    ("dead: its room still counts", "$2 == 1 && !($1 in x)", "$2 == 1"),
    ("dead: told every pass", '    [[ $told == *" $name "* ]] && continue\n', ""),
    ("dead: never dropped", '    [[ $now_dead == *" $e "* ]] && continue\n', '    continue\n'),
    ("needs-you: a failed drop forgotten", "(( $(num pushed) )) && ! needs_you drop && return", "(( $(num pushed) )) && needs_you drop"),
    ("needs-you: under a later '## Needs you' ignored (ci_watch)", "    if m:\n        return m.end(), \"\"", "    if False:\n        return m.end(), \"\"", "ci_watch.py"),
    ("recover: NOT STARTED read as success", "if (( rc == 0 )) && ! grep -qE 'NOT STARTED|not recovered: orchestrator' <<<\"$out\"; then", "if (( rc == 0 )); then"),
    ("recover: another's lock read as a failure", "if (( rc != 0 )) && grep -q 'another fleet recover is running' <<<\"$out\"; then", "if false; then"),
    ("recover: tmux-watch running ignored", "== @(active|activating) ]]", "== @(active) ]]"),
    ("recover: a worker's lost brief read as a failure", "'NOT STARTED|not recovered: orchestrator' <<<\"$out\"; then", "'NOT STARTED|not recovered' <<<\"$out\"; then"),
    ("room: an unread Claude folder read as spent", '[[ -z $ROOM ]] && awk -F\'\\t\' \'$2 == "?" { f = 1 } END { exit !f }\' <<<"$ENG" && ROOM=unread', ":"),
    ("work: an unread review queue reads as none", '    echo "? ?"; return\n  fi\n  if (( q + r == 0 )); then', '    r=0\n  fi\n  if (( q + r == 0 )); then'),
    ("orchestrator: two sessions in his pane read as unknown", "else if (m != \"\") print m; else exit 1", "else exit 1"),
    ("lock: held by what the pass starts", "exec flock -n -E 0 -o", "exec flock -n -E 0"),
    ("worker: no time but written_at (lib)", "FILE_AT_JQ='(.written_at // .state_at // .started_at)'", "FILE_AT_JQ='(.written_at)'", "lib.sh"),
    ("recover: the old cycle carried over", "    # The recovered orchestrator starts a nudge cycle of its own.\n    reset_cycle\n", ""),
    ("orchestrator: decided as the caller's pane", "env -u CLAUDECODE -u TMUX -u TMUX_PANE -u KEEPALIVE_LOCKED bash", "env -u KEEPALIVE_LOCKED bash"),
    ("orchestrator: unsure read as alive", '    "not recovered: orchestrator "*) ORCH=unsure ;;\n', ""),
    ("orchestrator: outside read as dead", '    "running: orchestrator (session "*) ORCH=outside ;;\n', ""),
    ("orchestrator: a new one inherits the cycle", 'if [[ $ORCH == alive && -n ${S[nudged_sid]:-} && ${S[nudged_sid]} != "$OSID" ]]; then reset_cycle; fi', ":"),
    ("answered: never", "if (( nudges > 0 )) && [[ $qr =~ ^[0-9]+$ ]] && (( qr < $(num nudged_work) )); then", "if false; then"),
    ("answered: open work that grew counts", "(( qr < $(num nudged_work) ))", "(( qr != $(num nudged_work) ))"),
    ("answered: his own nudge counts", 'if (.prompt.text // "" | startswith("keepalive")) then 0 else', "if false then 0 else"),
    ("answered: a prompt from before the nudge counts", "(( $(orch_other_prompt_at) >= from ))", "(( $(orch_other_prompt_at) > 0 ))"),
    ("orchestrator: his own turn read as idle", "if orch_busy; then\n  (( $(num nudges)", "if false; then\n  (( $(num nudges)"),
    ("orchestrator: his own async subagent ignored", '    "$ORCH_AT_WORK_JQ" "$KLEPSYDRA_DIR/fleet/$OSID.json"', '    "$TURN_RUNNING_JQ" "$KLEPSYDRA_DIR/fleet/$OSID.json"'),
    ("dead: unknown read as well", "  if ! dead_engines; then", "  if ! dead_engines && false; then"),
    ("dead: a report cut short read as whole", " and .cut != true", ""),
    ("dead: a check that could not look read as well", 'startswith("unknown:")', 'startswith("no such")'),
    ("dead: an unknown report read as known", "[[ $at =~ ^[0-9]+$ ]] && (( now - at <= 1800 )) || return 1", "true"),
    ("dead: the file's clock, not the doctor's", "(.observed_at | numbers | floor)", "now | floor"),
    ("doctor: a forgotten pause shows ok", "(( now - $(stat -c %Y -- \"$OFF_F\") > 43200 )) && [[ $st == ok ]] && st=warn", ":"),
    ("recover: interop failure holds off the next try", "    fi\n    prev_recover=$(num recover_at)\n    S[recover_at]=$now", "    fi\n    prev_recover=$(num recover_at)"),
    ("all spent: dead engines unnamed", '  [[ -n $dead ]] && resets+="; dead: $dead"\n', ""),
    ("dead: a signed-out warning missed", '(.status != "ok" or', '(.status == "FAIL" or'),
    ("dead: one put off reads as well", ' or (.detail | startswith("put off until "))', ""),
    ("dead: reported with no fleet on record", 'if [[ $ORCH == none ]]; then save "no orchestrator on record"; exit 0; fi\nengine_events', 'engine_events\nif [[ $ORCH == none ]]; then save "no orchestrator on record"; exit 0; fi'),
    ("working: a finished agent counts", '    grep -qxF -- "$sid" <<<"$done_sids" && continue\n', ""),
    ("work: a failed search reads as none", '[[ $i =~ ^[0-9]+$ ]] || { echo "? ?"; return; }', '[[ $i =~ ^[0-9]+$ ]] || i=0'),
    ("recover: a stale pending file holds it off", '[[ -s $PENDING && -n $(find "$PENDING" -mmin -120 2>/dev/null) ]]', "[[ -s $PENDING ]]"),
    ("recover: its own lock ignored", 'elif ! flock -n "$FLEET_STATE/.recover.lock" true 2>/dev/null; then', "elif false; then"),
    ("quiet: no cap at an hour", "(( earliest > now && earliest < now + QUIET_UNKNOWN_S ))", "(( earliest > now ))"),
    ("quiet: on keeps it", '&& load && S[quiet_until]="" && WATCH=', '&& load && WATCH='),
    ("clock: continuous across passes that did not watch", "if [[ ${S[orch_watch]:-} != 1 || -n $ASLEEP ]]; then", "if [[ -n $ASLEEP ]]; then"),
    ("clock: the down branch does not watch", "  WATCH=1 # every branch below watches him down\n", ""),
    ("clock: up within the hour after a recover does not watch", "&& { WATCH=1; orch_back; return 0; }", "&& { orch_back; return 0; }"),
    ("clock: another's lock blanks our last recover", "S[recover_at]=$prev_recover #", "S[recover_at]=\"\" #"),
    ("doctor: a date of the day only", 'since $(when "$(num orch_bad_since)"); keepalive cannot', 'since $(hm "$(num orch_bad_since)"); keepalive cannot'),
    ("quiet: logged every read", '[[ $was == "no room" ]] || flog WARN "all usage spent"', 'flog WARN "all usage spent"'),
    ("room: nothing parsed read as spent", "if [[ -z $ACC || -z $ENG ]]; then ROOM=unread", "if [[ -z $ACC ]]; then ROOM=unread"),
]
# A fourth element names the file mutated (lib.sh's shared predicates); else keepalive.sh.
FILES = ("keepalive.sh", "lib.sh", "flog.jq", "cap.sh", "recover.sh", "doctor.sh", "ci_watch.py", "fleet_version.py", "applog.py", "tests/isolate.sh", "tests/isolate.py", "tests/box.py", "test_keepalive.sh")
src = {f: open(os.path.join(here, f), encoding="utf-8").read() for f in FILES}
M = [m if len(m) == 4 else (*m, "keepalive.sh") for m in M]
bad = [(name, f, src[f].count(a)) for name, a, _, f in M if src[f].count(a) != 1]
for name, f, n in bad:
    print(f"  BAD       {name}: its text is in {f} {n} times")
if todo == "texts":
    sys.exit()
if bad:
    sys.exit("mutant texts out of date: fix them before any mutant runs")
import re
# KEEPALIVE_MUTATE_ONLY=REGEX runs only the mutants whose name matches (a change's own guards).
only = os.environ.get("KEEPALIVE_MUTATE_ONLY")
if only:
    M = [m for m in M if re.search(only, m[0])]
    print(f"{len(M)} mutants match {only!r}")
    if not M:
        sys.exit(1)


# Each mutant in a folder of its own (the suite makes its own work dir and tmux
# socket name per run), KEEPALIVE_MUTATE_JOBS (4) at a time.
def run(m):
    name, a, b, f = m
    d = tempfile.mkdtemp()
    try:
        os.mkdir(os.path.join(d, "tests"))
        for g in FILES:
            open(os.path.join(d, g), "w", encoding="utf-8").write(src[g].replace(a, b) if g == f else src[g])
        r = subprocess.run(["bash", os.path.join(d, "test_keepalive.sh")],
                           env={**os.environ, "KEEPALIVE_SH": os.path.join(d, "keepalive.sh")},
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return name, r.returncode != 0
    finally:
        shutil.rmtree(d, ignore_errors=True)


# The unmutated copy first: red there, every mutant would read killed.
name, dead = run(("baseline", "", "", "keepalive.sh"))
if dead:
    sys.exit("the unmutated copy fails: fix the harness (FILES) before any mutant runs")
from concurrent.futures import ThreadPoolExecutor
killed = survived = 0
with ThreadPoolExecutor(max_workers=int(os.environ.get("KEEPALIVE_MUTATE_JOBS", "4"))) as pool:
    for name, dead in pool.map(run, M):
        print(f"  {'killed   ' if dead else 'SURVIVED '} {name}")
        killed, survived = killed + dead, survived + (not dead)
print(f"mutants: {killed} killed, {survived} survived")
sys.exit(1 if survived else 0)
PY
}
if [[ ${1:-} == --mutate ]]; then mutants run; exit; fi

work=$(mktemp -d)
# shellcheck source=fleet/tests/isolate.sh
. "$here/tests/isolate.sh" && isolate "$work" KEEPALIVE_SH || exit 2 # never this machine's own fleet
trap 'keep_logs; rm -rf -- "${work:?}"' EXIT
pass=0 fail=0
check() { # NAME GOT WANT
  if [[ "$2" == "$3" ]]; then pass=$((pass + 1)); printf '  ok   %s\n' "$1"
  else fail=$((fail + 1)); printf '  FAIL %s\n       want: %s\n       got:  %s\n' "$1" "$3" "$2"; fi
}
has() { grep -qF -- "$2" <<<"$1" && echo yes || echo no; } # TEXT NEEDLE
# apart COMMAND...: a scenario with no part in the ones around it, run beside them in a world of its own, one per
# processor at a time (KEEPALIVE_MUTATE_JOBS already fills them). together waits, then prints and counts them in order.
napart=0 nread=0 at_once=$(nproc)
[[ -n ${KEEPALIVE_SH:-} ]] && at_once=1
apart() {
  local d=$work/apart-$((napart += 1))
  while (( $(jobs -rp | wc -l) >= at_once )); do wait -n; done
  mkdir "$d"
  in_world "$d" "$@" >"$d.out" 2>&1 &
}
in_world() { # FOLDER COMMAND...: only ever in the background, where these are its own
  trap - EXIT
  work=$1 pass=0 fail=0; shift
  world; "$@"
  echo "$pass $fail" >"$work/counts"
}
together() {
  local i p f
  wait
  for (( i = nread + 1; i <= napart; i++ )); do
    cat "$work/apart-$i.out"
    read -r p f 2>/dev/null <"$work/apart-$i/counts" || p=0 f=0
    (( p + f )) || { f=1; printf '  FAIL scenario %s ended before its check\n' "$i"; }
    pass=$((pass + p)) fail=$((fail + f))
  done
  nread=$napart # a second batch has folders of its own
}

unset CLAUDECODE TMUX TMUX_PANE WSL_INTEROP FLEET_ROOM_PCT FLEET_WEEK_RESERVE_PCT FLEET_KEEPALIVE_WAIT_S FLEET_KEEPALIVE_SPAN_S FLEET_KEEPALIVE_LABEL
BOOT=44444444-4444-4444-8444-444444444444
# world: $work with the stand-ins in it, and every path the suite and keepalive.sh read set to it.
world() {
  mkdir -p "$work/bin" "$work/home"
  export HOME="$work/home" FLEET_STATE="$work/state" FLEET_LOG="$work/state/log/fleet.log" KLEPSYDRA_DIR="$work/k"
  # A tmux socket of its own: the live fleet's server (klepsydra) is never asked.
  export FLEET_PROC="$work/proc" FLEET_BOOT_ID="$work/boot" FLEET_SOCK="ka-test-$$" FLEET_QUEUE_MD="$work/queue.md"
  export FLEET_NEEDS_YOU="$work/needs-you.md" FLEET_KEEPALIVE_ACCOUNTS="$work/acc.json" FLEET_KEEPALIVE_PS="$work/ps"
  export FLEET_SEND_CMD="$work/bin/send" FLEET_RECOVER="$work/bin/recover" FLEET_GH="$work/bin/gh" FLEET_GITHUB_USER=aj
  export FLEET_SYSTEMCTL="$work/bin/systemctl" FLEET_INTEROP_PROBE=true WSL_DISTRO_NAME=Test FLEET_INIT_INTEROP="$work/no-socket"
  export FLEET_BRIEFING="$work/briefing" FLEET_HEALTH="$work/health.json"

  cat >"$work/bin/send" <<EOF
#!/usr/bin/env bash
# fleet send: records PANE|TEXT, answers \$SEND_RESULT (sent). A message taken
# (sent, queued) becomes that pane's session's prompt, as the fleet hook records it.
msg=\$(cat)
printf '%s|%s\n' "\$1" "\$msg" >>"$work/sent"
r=\${SEND_RESULT:-sent}
if [[ \$r == sent || \$r == queued ]]; then
  for f in "$work/k/fleet/"*.json; do
    [[ \$(jq -r '.tmux.pane' "\$f") == "\$1" ]] || continue
    jq -c --arg m "\$msg" --argjson at "\${FLEET_NOW:-0}" '.prompt = {text: \$m, at: \$at}' "\$f" >"\$f.new" && mv "\$f.new" "\$f"
  done
fi
[[ -n \${SEND_LINGER:-} ]] && { sleep "\$SEND_LINGER" </dev/null >/dev/null 2>&1 & echo "\$!" >>"$work/lingers"; }
echo "\$r"
EOF
  cat >"$work/bin/recover" <<EOF
#!/usr/bin/env bash
# fleet recover: counts its runs, prints \$RECOVER_OUT and exits \$RECOVER_RC. From run \$RECOVER_BACK on (never,
# if unset) he runs again after it: his session file is the one back_ready kept.
echo run >>"$work/recovered"
[[ -n \${RECOVER_BACK:-} ]] && (( \$(wc -l <"$work/recovered") >= RECOVER_BACK )) && cp "$work/back.json" "$work/k/fleet/$HEPH.json"
echo "\${RECOVER_OUT:-recovered: orchestrator -> %9 cccccccc-0000-4000-8000-000000000009}"
exit "\${RECOVER_RC:-0}"
EOF
  cat >"$work/bin/gh" <<EOF
#!/usr/bin/env bash
echo "\$*" >>"$work/gh-calls"
[[ \$1 == search ]] && echo "\${GH_ISSUES:-0}"
[[ \$1 == config ]] && echo "\${GH_USER-aj}"
EOF
  cat >"$work/bin/systemctl" <<EOF
#!/usr/bin/env bash
[[ \$* == *"is-active --quiet fleet-keepalive.timer"* && -e "$work/active" ]] && exit 0
# fleet-tmux-watch.service is a oneshot: is-active prints activating (exit 3) while it runs.
if [[ \$* == *"is-active fleet-tmux-watch.service"* ]]; then [[ -e "$work/tw-active" ]] && { echo activating; exit 3; }; echo inactive; exit 3; fi
exit 3
EOF
  # tmux, on the suite's own socket: no server unless $work/tmux/server names its
  # pid; a pane answers display-message from $work/tmux/pane-N ("PID"). The real
  # tmux is never run.
  cat >"$work/bin/tmux" <<EOF
#!/usr/bin/env bash
[[ -s "$work/tmux/server" ]] || exit 1
t="" prev=""
for a; do [[ \$prev == -t ]] && t=\$a; prev=\$a; done
case "\$*" in
  *"display-message -p #{pid}"* | *"display -p #{pid}"*) [[ -z \$t ]] && { cat "$work/tmux/server"; exit 0; } ;;
  *"display-message -p #{start_time}"*) cat "$work/tmux/start"; exit 0 ;;
esac
if [[ "\$*" == *"display-message -p -t "* && -s "$work/tmux/pane-\${t#%}" ]]; then echo "\$t 0 \$(cat "$work/tmux/pane-\${t#%}")"; exit 0; fi
exit 1
EOF
  chmod +x "$work/bin/"*
  export PATH="$work/bin:$PATH"
}
HEPH=aaaaaaaa-0000-4000-8000-000000000001
world
SOCKET=/tmp/tmux-1000/$FLEET_SOCK

T0=1796100000
ka() { FLEET_NOW=$1 bash "$KA" "${@:2}" 2>&1; } # NOW [ARG...]
wait_file() { local i; for i in $(seq 50); do [[ -e $1 ]] && return 0; sleep 0.1; done; return 1; } # PATH: up to 5 s
sent() { [[ -f $work/sent ]] && grep -c . "$work/sent" || echo 0; }
recovered() { [[ -f $work/recovered ]] && grep -c . "$work/recovered" || echo 0; }
logged() { jq -r --arg m "$1" 'select(.message == $m) | .reason // .resets // .pane // "-"' "$FLEET_LOG" 2>/dev/null | paste -sd'|'; } # MESSAGE
state() { grep "^$1=" "$FLEET_STATE/keepalive.state" 2>/dev/null | cut -d= -f2-; } # KEY
nlogged() { jq -r --arg m "$1" 'select(.message == $m) | .ts' "$FLEET_LOG" 2>/dev/null | grep -c .; } # MESSAGE: how many records

# session SID PANE STATE [alive|dead] [EXTRA-JSON]: a session file, and its
# process in the stand-in /proc when alive.
npid=4000
session() {
  local pid=$((npid += 1))
  mkdir -p "$KLEPSYDRA_DIR/fleet"
  jq -cn --arg p "$2" --arg st "$3" --arg s "$SOCKET" --arg b "$BOOT" --argjson pid "$pid" --argjson x "${5:-{\}}" \
    --argjson w "$((T0 + 86400))" \
    '{v: 1, tmux: {pane: $p, socket: $s}, claude: {pid: $pid, start: 777}, host: {boot: $b}, state: $st, background: [], written_at: $w} + $x' \
    >"$KLEPSYDRA_DIR/fleet/$1.json"
  if [[ ${4:-alive} == alive ]]; then
    mkdir -p "$FLEET_PROC/$pid"
    printf '%s (claude) S %s 777 1 2 3\n' "$pid" "$(seq -s ' ' 1 18)" >"$FLEET_PROC/$pid/stat"
  fi
}
W1=bbbbbbbb-0000-4000-8000-000000000001
W2=bbbbbbbb-0000-4000-8000-000000000002

# Room on Personal, agy and Copilot, three PRs waiting for review.
acc_room() {
  jq -n --argjson rv "${1:-3}" '[
    {source: "claude", dir: "/h/.claude", label: "RIT-CS-DQL", five_hour_room: 100, weekly_room: 0, five_hour_resets_at: null, weekly_resets_at: 1796234400},
    {source: "claude", dir: "/h/.claude-rit", label: "Personal", five_hour_room: 55, weekly_room: 62, five_hour_resets_at: 1796172000, weekly_resets_at: 1796666400},
    {source: "reading", account: "agy-primary", label: "Google AI Pro", windows: {five_hour: 99, seven_day: 73}, resets_at: {five_hour: 1796166040, seven_day: 1796718740}},
    {source: "copilot", user: "aj", room_pct: 80, room_source: "copilot_internal", resets_at: "2027-01-01T00:00:00Z"},
    {source: "api", org: "LDQIS", credit: {unknown: "no endpoint"}},
    {source: "review", count: $rv, cap: 10}]' >"$work/acc.json"
}
# Every engine spent, each with its reset: the earliest is Personal's five-hour.
acc_spent() {
  jq -n --argjson t0 "$T0" '[
    {source: "claude", label: "RIT-CS-DQL", five_hour_room: 100, weekly_room: 0, five_hour_resets_at: null, weekly_resets_at: ($t0 + 90000)},
    {source: "claude", label: "Personal", five_hour_room: 3, weekly_room: 40, five_hour_resets_at: ($t0 + 7200), weekly_resets_at: ($t0 + 500000)},
    {source: "reading", account: "agy-primary", label: "Google AI Pro", windows: {five_hour: 99, seven_day: 0}, resets_at: {five_hour: ($t0 + 100), seven_day: ($t0 + 300000)}},
    {source: "copilot", user: "aj", room_pct: 0, room_source: "refusal", resets_at: ($t0 + 2000000 | todate)},
    {source: "review", count: 3, cap: 10}]' >"$work/acc.json"
}
queue() { # N: N pending items under Next, one under Waiting (never counted)
  { echo "# Fleet queue"; echo; echo "## Running now"; echo "- 🔄 running thing 📋 sub-step"; echo; echo "## Next"
    for ((i = 1; i <= $1; i++)); do echo "- 📋 **item $i**"; done
    echo "- ✅ done thing"; echo; echo "## Waiting"; echo "- 📋 waiting on someone"; } >"$FLEET_QUEUE_MD"
}
needs() {
  printf '%s\n' "<!-- budget -->" "# Needs you" "" "Your only to-do list." "" "## Done today" "- ✅ x" "" "## Coming up" "- 📋 y" >"$FLEET_NEEDS_YOU"
}
# A fresh fleet: Heph alive and idle in %1, an idle finished worker in %2, room,
# two queue items and three PRs waiting for review, no process, the timer active.
fresh() {
  rm -rf -- "${FLEET_STATE:?}" "${KLEPSYDRA_DIR:?}" "${FLEET_PROC:?}" "$work/sent" "$work/recovered" "$work/gh-calls" "$work/active" "$work/tw-active" "$work/tmux"
  mkdir -p "$FLEET_STATE/log" "$FLEET_PROC"
  echo "$BOOT" >"$FLEET_BOOT_ID"
  echo %1 >"$FLEET_STATE/orchestrator.pane"
  session "$HEPH" %1 "done"
  session "$W1" %2 "done"
  register w1 %2 "$W1"
  acc_room 3; queue 2; needs; : >"$work/ps"; touch "$work/active"
  unset SEND_RESULT GH_ISSUES GH_USER RECOVER_OUT RECOVER_RC RECOVER_BACK
  export FLEET_GITHUB_USER=aj; rm -f "$work/health.json"
}
gone() { rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; }
# fresh, then he is gone, and the stand-in recover can bring him back (RECOVER_BACK).
back_ready() { fresh; mv "$KLEPSYDRA_DIR/fleet/$HEPH.json" "$work/back.json"; }
register() { printf '%s\t%s\t%s\t%s\n' "$2" "$1" "$FLEET_STATE/task-$1.src" "$3" >>"$FLEET_STATE/panes.tsv"; } # NAME PANE SID
heph_prompt() { jq -c --argjson a "$1" --arg m "${2:-AJ: how is it going}" '.prompt = {text: $m, at: $a}' "$KLEPSYDRA_DIR/fleet/$HEPH.json" >"$work/h" && mv "$work/h" "$KLEPSYDRA_DIR/fleet/$HEPH.json"; } # EPOCH [TEXT]
# tmux_up: the suite's tmux server runs (pid 5000, started at btime + 1 s).
tmux_up() {
  mkdir -p "$work/tmux" "$FLEET_PROC/5000"; echo 5000 >"$work/tmux/server"; echo "$((T0 - 86400 + 1))" >"$work/tmux/start"
  printf '5000 (tmux: server) S %s 100 1 2 3\n' "$(seq -s ' ' 1 18)" >"$FLEET_PROC/5000/stat"
  echo "btime $((T0 - 86400))" >"$FLEET_PROC/stat"
}
# pane_shell PANE PID CHILD-PID ARGV...: PANE's process is a login shell (phylax's
# respawn) whose only child CHILD-PID has that command line.
pane_shell() {
  local pane=$1 pid=$2 kid=$3; shift 3
  mkdir -p "$work/tmux" "$FLEET_PROC/$pid/task/$pid" "$FLEET_PROC/$kid"; echo "$pid" >"$work/tmux/pane-${pane#%}"
  printf '%s\0' bash -lic "claude --resume X; exec \"\$0\" -l" >"$FLEET_PROC/$pid/cmdline"
  echo "$kid " >"$FLEET_PROC/$pid/task/$pid/children"
  printf '%s\0' "$@" >"$FLEET_PROC/$kid/cmdline"
}
# pane_runs PANE PID ARGV...: PANE's process is PID with that command line.
pane_runs() {
  local pane=$1 pid=$2; shift 2
  mkdir -p "$work/tmux" "$FLEET_PROC/$pid"; echo "$pid" >"$work/tmux/pane-${pane#%}"
  printf '%s\0' "$@" >"$FLEET_PROC/$pid/cmdline"
}
heph_state() { jq -c --arg s "$1" '.state = $s' "$KLEPSYDRA_DIR/fleet/$HEPH.json" >"$work/h" && mv "$work/h" "$KLEPSYDRA_DIR/fleet/$HEPH.json"; } # STATE

echo "the nudge waits for a move and a due rotation (#444)"
fresh
# The nudge is decided under fleet schedule's tick lock, which a move holds throughout.
( exec 8>>"$FLEET_STATE/.schedule-tick.lock"; flock 8; : >"$work/lock-held"; sleep 4 ) &
lockp=$!
wait_file "$work/lock-held"
FLEET_KEEPALIVE_LOCK_S=1 ka $T0 >/dev/null
wait "$lockp" 2>/dev/null; rm -f -- "$work/lock-held"
check "#444 review 4: while a move or a fleet schedule send holds the tick lock, no nudge goes" \
  "$(sent) $(state last_result)" "0 miss: held while fleet schedule sends or the orchestrator moves"
rm -f -- "$FLEET_STATE/keepalive.state"
# A move that finishes while the nudge waits for the lock wrote new records: no nudge to the old pane.
( exec 8>>"$FLEET_STATE/.schedule-tick.lock"; flock 8; : >"$work/lock-held"; sleep 2
  echo aaaaaaaa-0000-4000-8000-0000000000ca >"$FLEET_STATE/orchestrator.session" ) &
lockp=$!
wait_file "$work/lock-held"
FLEET_KEEPALIVE_LOCK_S=10 ka $T0 >/dev/null
wait "$lockp" 2>/dev/null; rm -f -- "$work/lock-held" "$FLEET_STATE/orchestrator.session"
check "#444 review 4: a move that finished while the nudge waited for the lock: no nudge to the old pane" \
  "$(sent) $(state last_result)" "0 miss: the orchestrator moved during this pass; the next one nudges him"
rm -f -- "$FLEET_STATE/keepalive.state"
# A rotation waiting for quiet holds the nudge, so it never keeps his quiet from elapsing.
echo "$HEPH" >"$FLEET_STATE/orchestrator.session"
printf '%s\tcompaction (auto)\t%s\thold\n' "$HEPH" "$((T0 - 60))" >"$FLEET_STATE/orchestrator.rotate"
ka $T0 >/dev/null
check "#444 review 4: while his rotation waits for quiet, no nudge goes" "$(sent) $(state last_result)" "0 miss: held while his rotation waits for quiet"
rm -f -- "$FLEET_STATE/keepalive.state"
# The hold lives only while the move waits for quiet. A rotation
# merely due (the hook's mark), or one whose move gave up, holds nothing.
for st in "" gave-up; do
  printf '%s\tcompaction (auto)\t%s\t%s\n' "$HEPH" "$((T0 - 60))" "$st" >"$FLEET_STATE/orchestrator.rotate"
  ka $T0 >/dev/null
  check "#444 hold lifetime: a rotation with hold '${st:-none}' holds no nudge" "$(sent)" "1"
  rm -f -- "$work/sent" "$FLEET_STATE/keepalive.state"
done
printf '%s\tcompaction (auto)\t%s\n' "$HEPH" "$((T0 - 60))" >"$FLEET_STATE/orchestrator.rotate"
ka $T0 >/dev/null
check "#444 hold lifetime: nor the hook's three-field mark" "$(sent)" "1"
rm -f -- "$work/sent" "$FLEET_STATE/keepalive.state"
printf '%s\tcompaction (auto)\t%s\thold\n' "aaaaaaaa-0000-4000-8000-0000000000ee" "$((T0 - 60))" >"$FLEET_STATE/orchestrator.rotate"
ka $T0 >/dev/null
check "#444 review 4: a mark for an older session holds nothing" "$(sent)" "1"
rm -f -- "$work/sent"; rm -f -- "$FLEET_STATE/keepalive.state"
printf '%s\tcompaction (auto)\t%s\thold\n' "$HEPH" "$((T0 - 3600))" >"$FLEET_STATE/orchestrator.rotate"
ka $T0 >/dev/null
check "#444 review 4: nor one an hour old (a service that stopped mid-hold)" "$(sent)" "1"
rm -f -- "$work/sent" "$FLEET_STATE/keepalive.state"
printf '%s\tcompaction (auto)\t%s\thold\n' "$HEPH" "$((T0 + 3600))" >"$FLEET_STATE/orchestrator.rotate"
ka $T0 >/dev/null
check "#444 review 5: nor one dated an hour ahead (a clock stepped back)" "$(sent)" "1"
rm -f -- "$work/sent" "$FLEET_STATE/keepalive.state" "$FLEET_STATE/orchestrator.rotate" "$FLEET_STATE/orchestrator.session"
out=$(FLEET_KEEPALIVE_WAIT_S=20m ka $T0); rc=$?
check "#444 review 4: a setting it cannot read is refused with the reason, nothing sent" "$(head -1 <<<"$out") rc=$rc $(sent)" \
  "error: FLEET_KEEPALIVE_WAIT_S=20m refused: it takes a whole number from 60 to 86400 (unset, it is 1200) rc=2 0"
check "#444 review 5: fleet doctor's line names a refused setting, and off still works" \
  "$(FLEET_KEEPALIVE_WAIT_S=20m ka $T0 --doctor) | $(FLEET_ROOM_PCT=0090x FLEET_NOW=$T0 bash "$KA" off 2>/dev/null)" \
  "FAIL	keepalive: FLEET_KEEPALIVE_WAIT_S=20m refused: it takes a whole number from 60 to 86400 (unset, it is 1200) | keepalive paused: fleet keepalive on resumes it"
rm -f -- "$FLEET_STATE/keepalive.off"

echo "nudge, re-nudge, then AJ once"
fresh; cp "$FLEET_NEEDS_YOU" "$work/needs-before"
ka $T0 >/dev/null
check "room, open work and nothing running: one nudge to the orchestrator's pane, naming the items and the engines" \
  "$(cat "$work/sent")" "%1|keepalive: 5 items open, room on Copilot, Personal, agy, nothing running: pick up next"
check "the nudge is logged and recorded" "$(logged "keepalive nudge") $(state nudges)" "%1 1"
ka $((T0 + 600)) >/dev/null
check "10 minutes on, still unanswered: no second nudge yet" "$(sent)" "1"
ka $((T0 + 1200)) >/dev/null
check "20 minutes unanswered: the second nudge, which says so" "$(sent) $(has "$(tail -1 "$work/sent")" "again, 20 min unanswered")" "2 yes"
check "no needs-you line yet" "$(grep -c keepalive "$FLEET_NEEDS_YOU")" "0"
ka $((T0 + 1800)) >/dev/null
check "10 minutes after the second: nothing more" "$(sent) $(grep -c keepalive "$FLEET_NEEDS_YOU")" "2 0"
ka $((T0 + 2400)) >/dev/null
check "20 minutes after the second: one needs-you line at the top of the list, no third nudge" \
  "$(sent) $(sed -n 6p "$FLEET_NEEDS_YOU" | grep -c '^- 🔴 \*\*Fleet idle\*\*.*%1.*<!-- keepalive -->$') $(sed -n 5p "$FLEET_NEEDS_YOU" | grep -c .) $(sed -n 8p "$FLEET_NEEDS_YOU")" "2 1 0 ## Done today"
check "AJ's push is logged as an error" "$(logged "keepalive: two nudges unanswered; telling AJ")" "%1"
ka $((T0 + 3000)) >/dev/null; ka $((T0 + 3600)) >/dev/null
check "AJ is told once: one line, one log, no more nudges" \
  "$(grep -c keepalive "$FLEET_NEEDS_YOU") $(logged "keepalive: two nudges unanswered; telling AJ") $(sent)" "1 %1 2"
check "the idle span is logged once it passes 15 minutes, as a miss" "$(logged "idle span over 15 min")" "miss"
session "$W2" %3 working
ka $((T0 + 4200)) >/dev/null
check "a worker starts: the needs-you line goes and the span ends, logged as a miss" \
  "$(grep -c keepalive "$FLEET_NEEDS_YOU") $(logged "idle span ended") $(state nudges)" "0 miss "
check "the file is as it was before the line" "$(if cmp -s "$FLEET_NEEDS_YOU" "$work/needs-before"; then echo same; else diff "$work/needs-before" "$FLEET_NEEDS_YOU"; fi)" "same"
check "the span ended is the doctor's last idle span" "$(state span_reason) $(( $(state span_end) - $(state span_start) ))" "miss 4200"
rm -f "$KLEPSYDRA_DIR/fleet/$W2.json"
ka $((T0 + 4800)) >/dev/null
check "idle again: a new cycle starts with a first nudge" "$(sent) $(state nudges) $(has "$(tail -1 "$work/sent")" again)" "3 1 no"

fresh; ka $T0 >/dev/null; session "$W2" %3 working; ka $((T0 + 600)) >/dev/null
check "a miss that ends within 15 minutes is no idle span to log" "$(logged "idle span ended")$(state span_reason)" ""

echo "what counts as running"
fresh; session "$W2" %3 working; ka $T0 >/dev/null
check "a worker mid-turn: no nudge" "$(sent) $(state last_result)" "0 working: 1 running"
fresh; session "$W2" %3 needs_you; ka $T0 >/dev/null
check "a worker waiting on AJ is still assigned: no nudge" "$(sent)" "0"
fresh; session "$W2" %3 "done" alive '{"background": [{"kind": "shell"}]}'; ka $T0 >/dev/null
check "a finished turn with background work left: no nudge" "$(sent)" "0"
fresh; session "$W2" %3 "done" alive '{"engine": "agy", "shells_live": 2}'; ka $T0 >/dev/null
check "an agy worker with live shells: no nudge" "$(sent)" "0"
fresh; session "$W2" %3 working alive "{\"written_at\": null, \"state_at\": $((T0 - 25200))}"; ka $T0 >/dev/null
check "a worker file with no written_at is aged by its state's time: 7 h old, no worker" "$(sent)" "1"
fresh; session "$W2" %3 working alive "{\"written_at\": null, \"started_at\": $((T0 - 60))}"; ka $T0 >/dev/null
check "or by when it started: a minute old, a worker" "$(sent)" "0"
fresh; session "$W2" %3 working alive "{\"written_at\": $((T0 - 25200))}"; ka $T0 >/dev/null
check "a worker 'working' but not written for 7 h is hung, no worker: nudge" "$(sent)" "1"
fresh; session "$W2" %3 "done" alive "{\"written_at\": $((T0 - 25200)), \"background\": [{\"id\": \"s\", \"kind\": \"shell\", \"at\": $((T0 - 25200))}]}"; ka $T0 >/dev/null
check "a worker whose turn ended 7 h ago with only a forgotten shell left: nudge" "$(sent)" "1"
fresh; session "$W2" %3 "done" alive "{\"written_at\": $((T0 - 60)), \"background\": [{\"id\": \"s\", \"kind\": \"shell\", \"at\": $((T0 - 60))}]}"; ka $T0 >/dev/null
check "a worker watching a job its shell still writes: still a worker" "$(sent)" "0"
fresh; session "$W2" %3 "done" alive '{"background": [{"kind": "shell"}]}'; printf '%%3\tw2\tb\t%s\t-\t-\t2026-12-01T10:00:00-05:00\n' "$W2" >"$FLEET_STATE/finished.tsv"
ka $T0 >/dev/null
check "a finished agent (fleet done) with a dev server left behind is no worker: nudge" "$(sent)" "1"
fresh; session "$W2" %3 error; ka $T0 >/dev/null
check "a worker stopped on an error (a usage limit, an API error) is no worker: nudge" "$(sent)" "1"
fresh; session "$W2" %3 new; ka $T0 >/dev/null
check "a session that never took a prompt is no worker: nudge" "$(sent)" "1"
fresh; heph_state working; jq -c '.reason = "background" | .background = [{"kind": "shell"}]' "$KLEPSYDRA_DIR/fleet/$HEPH.json" >"$work/h" && mv "$work/h" "$KLEPSYDRA_DIR/fleet/$HEPH.json"
ka $T0 >/dev/null
check "the orchestrator idle at his prompt with background shells (11-30's shape) is nudged" "$(sent)" "1"
fresh; session "$W2" %3 working dead; ka $T0 >/dev/null
check "a working session whose process is gone is no worker: nudge" "$(sent)" "1"
fresh; session "$W2" %3 working alive '{"tmux": {"pane": "%3", "socket": "/tmp/tmux-1000/other"}}'; ka $T0 >/dev/null
check "a session on another tmux server is no fleet worker: nudge" "$(sent)" "1"
fresh; echo "  4321 bash /s/headless.sh --run fix-394 " >"$work/ps"; ka $T0 >/dev/null
check "a headless job running: no nudge" "$(sent)" "0"
fresh; echo "  4322 bash /s/fleet/delegate.sh --engine agy task.md" >"$work/ps"; ka $T0 >/dev/null
check "a delegate run: no nudge" "$(sent)" "0"
fresh; echo "  4323 vim notes-about-delegate.sh.txt" >"$work/ps"; ka $T0 >/dev/null
check "a process that only names delegate.sh is no worker: nudge" "$(sent)" "1"
fresh; jq -c '.state = "working"' "$KLEPSYDRA_DIR/fleet/$HEPH.json" >"$work/h" && mv "$work/h" "$KLEPSYDRA_DIR/fleet/$HEPH.json"
ka $T0 >/dev/null
check "the orchestrator mid-turn: the nudge waits, nothing recorded as sent" "$(sent) $(state nudges) $(has "$(state last_result)" "at work")" "0  yes"
jq -c '.state = "done"' "$KLEPSYDRA_DIR/fleet/$HEPH.json" >"$work/h" && mv "$work/h" "$KLEPSYDRA_DIR/fleet/$HEPH.json"
ka $((T0 + 600)) >/dev/null
check "and goes at the next pass once the turn ends" "$(sent)" "1"
fresh; jq -c '.state = "needs_you"' "$KLEPSYDRA_DIR/fleet/$HEPH.json" >"$work/h" && mv "$work/h" "$KLEPSYDRA_DIR/fleet/$HEPH.json"
SEND_RESULT=held ka $T0 >/dev/null
check "an orchestrator stuck on a prompt is nudged, and a held nudge still counts toward telling AJ" "$(sent) $(state nudges)" "1 1"

fresh; ka $T0 >/dev/null; ka $((T0 + 1200)) >/dev/null; heph_state working; ka $((T0 + 2400)) >/dev/null
check "a turn of his that a pass sees after the nudges puts AJ's line back, without resetting the count" \
  "$(grep -c keepalive "$FLEET_NEEDS_YOU") $(state nudges) $(logged "keepalive nudge postponed")" "0 2 %1"
heph_state "done"; ka $((T0 + 3000)) >/dev/null
check "idle again: the line still waits its 20 min from the turn" "$(grep -c keepalive "$FLEET_NEEDS_YOU")" "0"
ka $((T0 + 3700)) >/dev/null
check "then AJ's line, naming the two nudges' times" "$(grep -c "at $(date -d "@$T0" +%H:%M) and $(date -d "@$((T0 + 1200))" +%H:%M)" "$FLEET_NEEDS_YOU")" "1"
heph_prompt $((T0 + 3800)); ka $((T0 + 4300)) >/dev/null
check "a prompt after AJ's line answers nothing: the line stays" "$(grep -c keepalive "$FLEET_NEEDS_YOU")" "1"
queue 1; ka $((T0 + 4900)) >/dev/null
check "open work falling (he merged or closed something) answers it and takes the line off AJ's list" "$(grep -c keepalive "$FLEET_NEEDS_YOU") $(state pushed) $(logged "keepalive nudge answered")" "0  %1"
fresh; heph_state working; jq -c --argjson w "$((T0 - 7200))" '.written_at = $w' "$KLEPSYDRA_DIR/fleet/$HEPH.json" >"$work/h" && mv "$work/h" "$KLEPSYDRA_DIR/fleet/$HEPH.json"
ka $T0 >/dev/null
check "a turn not written for two hours is hung, not running: nudged" "$(sent)" "1"
fresh; ka $T0 >/dev/null; ka $((T0 + 1200)) >/dev/null; ka $((T0 + 2400)) >/dev/null
check "(the line is on record first)" "$(state pushed) $(grep -c keepalive "$FLEET_NEEDS_YOU")" "1 1"
mv "$FLEET_NEEDS_YOU" "$work/ny-away"; session "$W2" %3 working; ka $((T0 + 3000)) >/dev/null
check "no file at the drop: no line to drop, nothing kept on record, nothing logged" "$(state pushed) $(nlogged "needs-you line not dropped")" " 0"
mv "$work/ny-away" "$FLEET_NEEDS_YOU"

fresh; ka $T0 >/dev/null
check "a nudge he takes is his prompt, as the hook records it, yet answers nothing" "$(jq -r '.prompt.text[0:9]' "$KLEPSYDRA_DIR/fleet/$HEPH.json") $(state nudges)" "keepalive 1"
queue 1; ka $((T0 + 600)) >/dev/null
check "open work fell after the nudge (he merged or closed something): answered" "$(logged "keepalive nudge answered") $(state nudges)" "%1 "
ka $((T0 + 1200)) >/dev/null
check "the next nudge waits 20 min from the answer" "$(sent)" "1"
ka $((T0 + 1800)) >/dev/null
check "then comes as a first, not 'again'" "$(sent) $(tail -1 "$work/sent" | grep -c again)" "2 0"
fresh; ka $T0 >/dev/null; queue 4; ka $((T0 + 600)) >/dev/null; ka $((T0 + 1200)) >/dev/null
check "open work that grew is no answer: the second nudge" "$(sent) $(tail -1 "$work/sent" | grep -c again)" "2 1"
fresh; ka $T0 >/dev/null; heph_prompt $((T0 + 300)); ka $((T0 + 600)) >/dev/null
check "someone else's prompt after the nudge (AJ's, a report's, his own cron's) puts the next one back, the count kept" "$(logged "keepalive nudge postponed") $(state nudges)" "%1 1"
ka $((T0 + 1200)) >/dev/null
check "no second nudge 20 min after the first, since the prompt came later" "$(sent)" "1"
ka $((T0 + 1800)) >/dev/null
check "20 min after the pass that saw the prompt: the second, 'again'" "$(sent) $(tail -1 "$work/sent" | grep -c again)" "2 1"
fresh; ka $T0 >/dev/null; heph_prompt $((T0 - 60)) "AJ: earlier"; ka $((T0 + 1200)) >/dev/null
check "one from before the nudge answers nothing" "$(sent) $(tail -1 "$work/sent" | grep -c again)" "2 1"
fresh; ka $T0 >/dev/null; ka $((T0 + 1200)) >/dev/null
rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; HEPH2=aaaaaaaa-0000-4000-8000-000000000002
session "$HEPH2" %4 "done"; echo %4 >"$FLEET_STATE/orchestrator.pane"; echo "$HEPH2" >"$FLEET_STATE/orchestrator.session"
ka $((T0 + 2400)) >/dev/null
check "a new orchestrator recovered by someone else gets a first nudge, AJ no line" \
  "$(tail -1 "$work/sent") $(grep -c keepalive "$FLEET_NEEDS_YOU")" "%4|keepalive: 5 items open, room on Copilot, Personal, agy, nothing running: pick up next 0"
fresh; { cat "$FLEET_NEEDS_YOU"; for i in $(seq 200); do echo "- 📋 item $i of AJ's list, long enough to fill a few kilobytes"; done; } >"$work/big" && mv "$work/big" "$FLEET_NEEDS_YOU"
ka $T0 >/dev/null; ka $((T0 + 1200)) >/dev/null; ka $((T0 + 2400)) >/dev/null; cp "$FLEET_NEEDS_YOU" "$work/with-line"
session "$W2" %3 working
( ulimit -f 4; ka $((T0 + 3000)) >/dev/null )
check "a drop whose copy cannot be written (a full disk) leaves AJ's file whole, line still on record" \
  "$(cmp -s "$FLEET_NEEDS_YOU" "$work/with-line" && echo whole || echo CHANGED) $(state pushed)" "whole 1"
ka $((T0 + 3600)) >/dev/null
check "and is dropped at the next pass that can write" "$(grep -c keepalive "$FLEET_NEEDS_YOU") $(state pushed)" "0 "

echo "the orchestrator's states"
# heph_as STATE REASON BACKGROUND-JSON [WRITTEN-AGO]: his fleet file as the hook writes it.
heph_as() {
  jq -c --arg s "$1" --arg r "$2" --argjson bg "$3" --argjson w "$((T0 - ${4:-0}))" \
    '.state = $s | .reason = (if $r == "" then null else $r end) | .background = $bg | .written_at = $w' \
    "$KLEPSYDRA_DIR/fleet/$HEPH.json" >"$work/h" && mv "$work/h" "$KLEPSYDRA_DIR/fleet/$HEPH.json"
}
agent() { printf '[{"id": "a1", "kind": "agent", "async": true, "at": %s}]' "$((T0 - $1))"; } # AGE
for row in "working||[]|0|busy" "working|background|$(agent 60)|0|busy" "working|background|$(agent 7200)|0|idle" \
  'working|background|[{"id":"s1","kind":"shell","at":'"$T0"'}]|0|idle' "done||[]|0|idle" "working||[]|7200|idle" "needs_you||[]|0|idle" "needs_you||$(agent 60)|0|idle"; do
  IFS='|' read -r st rs bg ago want <<<"$row"
  fresh; heph_as "$st" "$rs" "$bg" "$ago"; ka $T0 >/dev/null
  got=$( (( $(sent) == 0 )) && echo busy || echo idle)
  check "orchestrator $st/${rs:-none}, background $(jq -r 'map(.kind + (if .at < '"$T0"' - 3600 then " (stale)" else "" end)) | join(",") | if . == "" then "none" else . end' <<<"$bg"), written ${ago}s ago: $want" "$got" "$want"
done
fresh; ka $T0 >/dev/null; heph_as working background "$(agent 0)"; ka $((T0 + 1200)) >/dev/null
check "a review he starts as an async subagent after the nudge puts the next one back" \
  "$(sent) $(logged "keepalive nudge postponed") $(state nudges)" "1 %1 1"

echo "his crons"
# A cron prompt every P seconds from T0 + P; passes every 10 min. AJ's line must
# land within nudged_first + 4 x WAIT_S + one pass, whatever the period.
for P in 300 600 900 1140 1200 1800; do
  fresh; told=""
  for (( at = 0; at <= 14400; at += 600 )); do
    (( at >= P )) && heph_prompt $(( T0 + at / P * P )) "Heph VIP mail watch: epistole"
    ka $((T0 + at)) >/dev/null
    grep -q '<!-- keepalive -->' "$FLEET_NEEDS_YOU" && { told=$at; break; }
  done
  check "a cron prompt every $((P / 60)) min: AJ is still told, by $((4 * 1200 + 600)) s" "$( [[ -n $told ]] && (( told <= 5400 )) && echo yes || echo "no (${told:-never})")" "yes"
done

echo "send results"
fresh; SEND_RESULT=limited ka $T0 >/dev/null
check "the orchestrator at a usage limit: the nudge does not count, and is tried again next pass" "$(sent) $(state nudges)" "1 "
SEND_RESULT=limited ka $((T0 + 600)) >/dev/null
check "next pass: tried again" "$(sent)" "2"

echo "recover"
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"
ka $T0 >/dev/null
check "the orchestrator's session gone, with room: fleet recover once, no nudge" "$(recovered) $(sent) $(nlogged "fleet recover finished")" "1 0 1"
ka $((T0 + 600)) >/dev/null
check "10 minutes later and still gone: not again within 30 minutes" "$(recovered)" "1"
ka $((T0 + 1800)) >/dev/null
check "30 minutes on: tried again" "$(recovered)" "2"
fresh; session "$HEPH" %1 working dead; ka $T0 >/dev/null
check "a session file whose process is gone counts as gone: recover" "$(recovered)" "1"
fresh; echo %7 >"$FLEET_STATE/orchestrator.pane"; ka $T0 >/dev/null
check "a recorded pane with no session in it, and a live session no agent owns: unclear (as recover reads it), so nobody is launched" \
  "$(recovered) $(sent) $(has "$(state last_result)" "orchestrator unclear")" "0 0 yes"
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; echo "4242 1" >"$FLEET_STATE/tmux-recover.pending"; ka $T0 >/dev/null
check "tmux-watch's recover pending: left to it" "$(recovered) $(has "$(logged "orchestrator gone; tmux-watch's recover is pending, so it is left to that")" "%1")" "0 yes"
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; echo "4242 1" >"$FLEET_STATE/tmux-recover.pending"; touch -d '3 hours ago' "$FLEET_STATE/tmux-recover.pending"; ka $T0 >/dev/null
check "a pending file three hours old (tmux-watch gone) holds nothing off: recover" "$(recovered)" "1"
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; acc_spent; ka $T0 >/dev/null
check "gone, but no engine has room: no recover" "$(recovered)" "0"
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; echo "not json" >"$work/acc.json"; ka $T0 >/dev/null
check "gone, with accounts unread: recover (unread is never spent)" "$(recovered)" "1"
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"
FLEET_INTEROP_PROBE=false ka $T0 >/dev/null
check "gone, with no Windows interop for the tabs: no recover, the reason logged" \
  "$(recovered) $(jq -r 'select(.message | startswith("orchestrator gone; fleet recover needs")) | .why' "$FLEET_LOG")" "0 Windows interop did not answer (WSL_INTEROP=none)"
FLEET_INTEROP_PROBE=true ka $((T0 + 600)) >/dev/null
check "interop back at the next pass: the recover runs then, not 30 min later" "$(recovered)" "1"
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; RECOVER_OUT="recovered: orchestrator -> NOT STARTED" ka $T0 >/dev/null
check "a recover that exits 0 but leaves the orchestrator NOT STARTED is logged as a failure" \
  "$(nlogged "fleet recover did not bring everyone back") $(nlogged "fleet recover finished") $(has "$(state last_result)" "not everyone back")" "1 0 yes"
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; RECOVER_OUT="not recovered: orchestrator (2 live sessions belong to no agent)" ka $T0 >/dev/null
check "one that says the orchestrator was not recovered is too" "$(nlogged "fleet recover did not bring everyone back")" "1"
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; RECOVER_OUT=$'recovered: orchestrator -> %9\nnot recovered: w3 (brief /x/task-w3.src is gone)' ka $T0 >/dev/null
check "a worker whose brief is gone is no failed recover once the orchestrator is back" "$(nlogged "fleet recover finished") $(nlogged "fleet recover did not bring everyone back")" "1 0"
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; RECOVER_OUT="error: another fleet recover is running" RECOVER_RC=1 ka $T0 >/dev/null
check "another recover holding the lock: no error, our last recover time kept, tried again at the next pass" \
  "$(nlogged "fleet recover did not bring everyone back") $(state recover_at)" "0 0"
RECOVER_OUT="error: another fleet recover is running" RECOVER_RC=1 ka $((T0 + 600)) >/dev/null
check "next pass: tried again" "$(recovered)" "2"
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; touch "$work/tw-active"; ka $T0 >/dev/null
check "tmux-watch running (its recover in flight): left to it" "$(recovered)" "0"
fresh; ka $T0 >/dev/null; ka $((T0 + 1200)) >/dev/null; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; ka $((T0 + 1800)) >/dev/null
check "a recover starts the nudge cycle again: the new orchestrator gets a first nudge, not AJ's line" "$(recovered) $(state nudges)" "1 "
session "$HEPH" %1 "done"; ka $((T0 + 2400)) >/dev/null
check "the recovered orchestrator gets a first nudge, AJ no line" "$(tail -1 "$work/sent" | grep -c again) $(grep -c keepalive "$FLEET_NEEDS_YOU")" "0 0"

echo "who the orchestrator is: one predicate, every shape"
# role | pane process | want (held = no recover; recovered)
id_case() { # NAME WANT SETUP...
  local name=$1 want=$2; shift 2
  fresh; tmux_up; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; echo "$HEPH" >"$FLEET_STATE/orchestrator.session"
  "$@"; ka $T0 >/dev/null
  check "$name" "$( (( $(recovered) )) && echo recovered || echo held)" "$want"
}
id_case "Heph respawned by phylax (a login shell, claude --resume as its only child), file gone: held" held pane_shell %1 6001 6101 claude --resume "$HEPH"
id_case "Heph started by hand (claude, no id on its command line), file gone: held" held pane_runs %1 6001 claude
id_case "a login shell with no claude child in his pane: recovered" recovered pane_shell %1 6001 6101 vim notes
two_kids() { pane_shell %1 6001 6101 claude --resume "$HEPH"; echo "6101 6102" >"$FLEET_PROC/6001/task/6001/children"; }
id_case "a shell with two children in his pane (not phylax's shape): recovered" recovered two_kids
w1_shell() { rm -f "$KLEPSYDRA_DIR/fleet/$W1.json"; pane_shell %2 6002 6102 claude --resume "$W1"; }
id_case "a worker respawned by phylax with its file gone holds off the recover" held w1_shell
w1_ended() { jq -c '.ended = {at: 1}' "$KLEPSYDRA_DIR/fleet/$W1.json" >"$work/h" && mv "$work/h" "$KLEPSYDRA_DIR/fleet/$W1.json"; pane_runs %2 6002 claude; }
id_case "a worker whose file says it ended (a stranger in its old pane id) holds nothing off" recovered w1_ended
rec_worker() { echo "$W1" >"$FLEET_STATE/orchestrator.session"; echo %2 >"$FLEET_STATE/orchestrator.pane"; rm -f "$KLEPSYDRA_DIR/fleet/$W1.json"; pane_runs %2 6002 claude --session-id "$W1"; }
fresh; tmux_up; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; rec_worker; ka $T0 >/dev/null
check "records naming a registered worker: he is not taken for the orchestrator, nor nudged; the worker still holds off a recover" "$(sent) $(recovered)" "0 0"

echo "the orchestrator down, AJ told"
fresh; tmux_up; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json" "$KLEPSYDRA_DIR/fleet/$W1.json"; pane_runs %2 6002 claude --session-id "$W1"
ka $T0 >/dev/null; ka $((T0 + 1200)) >/dev/null
check "held off 20 min: no line yet, the doctor warns" "$(grep -c 'keepalive:orchestrator' "$FLEET_NEEDS_YOU") $(ka $((T0 + 1260)) --doctor | cut -f1)" "0 warn"
ka $((T0 + 2400)) >/dev/null; ka $((T0 + 3000)) >/dev/null
check "held off 40 min: one line under Needs you naming why, once" "$(grep -c 'Fleet orchestrator down.*held off by worker w1.*<!-- keepalive:orchestrator -->' "$FLEET_NEEDS_YOU") $(nlogged "keepalive: the orchestrator stays down; AJ told")" "1 1"
check "the line dates its start in full (a day, the date, the time)" "$(grep -cE 'since [A-Z][a-z]{2} [0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2};' "$FLEET_NEEDS_YOU")" "1"
check "the hold-off WARN logged once over all those passes" "$(jq -r 'select(.message | startswith("orchestrator gone, but worker")) | .message' "$FLEET_LOG" | grep -c .)" "1"
session "$HEPH" %1 "done"; ka $((T0 + 3600)) >/dev/null
check "he is back: the line goes, the doctor is ok again" "$(grep -c 'keepalive:orchestrator' "$FLEET_NEEDS_YOU") $(state orch_bad_since)" "0 "
fresh; register stranger %5 dddddddd-0000-4000-8000-000000000005; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"
session cccccccc-0000-4000-8000-000000000003 %1 "done"; echo "$HEPH" >"$FLEET_STATE/orchestrator.session"
ka $T0 >/dev/null; ka $((T0 + 2400)) >/dev/null
check "unclear for 40 min: AJ told too" "$(grep -c 'Fleet orchestrator down.*unclear' "$FLEET_NEEDS_YOU")" "1"
back_ready; RECOVER_BACK=1 ka $T0 >/dev/null
check "a recover that brought him back: the doctor is ok, not warned" "$(state last_result | cut -c1-22) $(ka $((T0 + 60)) --doctor | cut -f1)" "orchestrator recovered ok"
fresh; gone; ka $T0 >/dev/null
check "#1276: a recover that says so, but he is gone right after: not called recovered, and the doctor warns" \
  "$(state last_result) | $(ka $((T0 + 60)) --doctor | cut -f1)" "orchestrator gone again right after fleet recover | warn"
for (( at = 600; at <= 3600; at += 600 )); do ka $((T0 + at)) >/dev/null; done
check "every recover 'succeeds' but he never comes back (dies at start): AJ is told once within the hour" \
  "$(grep -c 'keepalive:orchestrator' "$FLEET_NEEDS_YOU") $(nlogged "keepalive: the orchestrator stays down; AJ told")" "1 1"
# A 30-min loop: recovered, seen alive 10 min later, dead at 20, recovered again.
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"
for (( c = 0; c < 4; c++ )); do
  base=$((T0 + c * 1800)); ka $base >/dev/null
  session "$HEPH" %1 "done"; ka $((base + 600)) >/dev/null
  rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; ka $((base + 1200)) >/dev/null
done
check "he goes down again 20 min after every recover: AJ is told once" "$(grep -c 'keepalive:orchestrator' "$FLEET_NEEDS_YOU")" "1"
# He stays up U seconds after each recover, then dies; 6 hours of passes.
stays_up() { # U
  local U=$1 last at r want
  fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; last=-1
  for (( at = 0; at <= 21600; at += 600 )); do
    if (( last >= 0 && at > last && at - last <= U )); then session "$HEPH" %1 "done"; else rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; fi
    r=$(recovered); ka $((T0 + at)) >/dev/null; (( $(recovered) > r )) && last=$at
  done
  want=1; (( U >= 3600 )) && want=0
  check "up $((U / 60)) min after each recover: $( (( want )) && echo "AJ told once" || echo "no line (he stays up the hour)")" "$(grep -c 'keepalive:orchestrator' "$FLEET_NEEDS_YOU")" "$want"
}
for U in 0 600 1200 1800 2400 3000 3600 4200; do apart stays_up "$U"; done
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; ka $T0 >/dev/null; acc_spent; ka $((T0 + 600)) >/dev/null
check "gone right after a recover with no room left: the doctor does not call it trouble" "$(ka $((T0 + 660)) --doctor | grep -c 'orchestrator down')" "0"
# A: recovered, alive, every engine spent; he dies once in the quiet; room back 5 h on.
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; ka $T0 >/dev/null; session "$HEPH" %1 "done"; acc_spent; ka $((T0 + 600)) >/dev/null
rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"
for (( at = 4200; at <= 18000; at += 3600 )); do ka $((T0 + at)) >/dev/null; done
acc_room 3; ka $((T0 + 18600)) >/dev/null
check "one death after an all-spent quiet, then a recover: no 'keeps going down' line" "$(recovered) $(grep -c 'keepalive:orchestrator' "$FLEET_NEEDS_YOU")" "2 0"
# B: recovered, paused 10 min later, Heph stopped on purpose; resumed the next day.
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; ka $T0 >/dev/null; session "$HEPH" %1 "done"; ka $((T0 + 600)) off >/dev/null
rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; ka $((T0 + 86400)) on >/dev/null; ka $((T0 + 86400)) >/dev/null
check "paused, stopped on purpose, resumed next day: recovered, no line" "$(recovered) $(grep -c 'keepalive:orchestrator' "$FLEET_NEEDS_YOU")" "2 0"
held() { tmux_up; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json" "$KLEPSYDRA_DIR/fleet/$W1.json"; pane_runs %2 6002 claude --session-id "$W1"; }
fresh; held; ka $T0 >/dev/null; ka $((T0 + 600)) off >/dev/null; ka $((T0 + 86400)) on >/dev/null; ka $((T0 + 86400)) >/dev/null
check "held off, paused, resumed the next day still held off: the clock starts again, no line at once" "$(grep -c 'keepalive:orchestrator' "$FLEET_NEEDS_YOU")" "0"
fresh; held; ka $T0 >/dev/null; ka $((T0 + 600)) >/dev/null; ka $((T0 + 1200)) >/dev/null
rm -f "$work/tmux/pane-2"; ka $((T0 + 1800)) >/dev/null; ka $((T0 + 2400)) >/dev/null
check "held off from the start, then a recover he dies right after: AJ told at 40 min, dated from the first down pass" \
  "$(recovered) $(grep -c "since $(date -d "@$T0" '+%a %m-%d %H:%M');" "$FLEET_NEEDS_YOU")" "1 1"
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; ka $T0 >/dev/null; ka $((T0 + 600)) >/dev/null; ka $((T0 + 1200)) >/dev/null
RECOVER_OUT="error: another fleet recover is running" RECOVER_RC=1 ka $((T0 + 1800)) >/dev/null; ka $((T0 + 2400)) >/dev/null
check "a crash loop where one recover meets another's lock: AJ still told at 40 min" "$(grep -c 'keepalive:orchestrator' "$FLEET_NEEDS_YOU")" "1"
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; ka $T0 >/dev/null; session "$HEPH" %1 "done"; acc_spent; ka $((T0 + 600)) >/dev/null
rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; ka $((T0 + 1800)) >/dev/null; acc_room 3; RECOVER_RC=1 ka $((T0 + 18000)) >/dev/null
check "a failed recover after a quiet he died in: trouble dated from now, no line at once" \
  "$(grep -c 'keepalive:orchestrator' "$FLEET_NEEDS_YOU") $(( $(state orch_bad_since) == T0 + 18000 ))" "0 1"
# Before the first recover: held off 30 min by a worker, by tmux-watch's pending
# file, or nothing; then the recover's outcome: he stays up, dies 10 min after
# each recover, or recover fails. AJ's line exactly when keepalive cannot keep
# him up, never for a first recover that works.
before_recover() { # BEFORE OUTCOME
  local before=$1 outcome=$2 at last r want
  fresh; tmux_up; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; at=0
  case $before in
    worker) rm -f "$KLEPSYDRA_DIR/fleet/$W1.json"; pane_runs %2 6002 claude --session-id "$W1"
      for at in 0 600 1200; do ka $((T0 + at)) >/dev/null; done; rm -f "$work/tmux/pane-2"; at=1800 ;;
    pending) echo "4242 1" >"$FLEET_STATE/tmux-recover.pending"
      for at in 0 600 1200; do ka $((T0 + at)) >/dev/null; done; rm -f "$FLEET_STATE/tmux-recover.pending"; at=1800 ;;
  esac
  last=-1
  for (( ; at <= 10800; at += 600 )); do
    if [[ $outcome != fails ]] && (( last >= 0 && at > last )) && { [[ $outcome == up ]] || (( at - last <= 600 )); }; then
      session "$HEPH" %1 "done"; else rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; fi
    r=$(recovered); if [[ $outcome == fails ]]; then RECOVER_RC=1 ka $((T0 + at)) >/dev/null; else ka $((T0 + at)) >/dev/null; fi
    (( $(recovered) > r )) && last=$at
  done
  want=1; [[ $outcome == up ]] && want=0
  check "held off by $before, then he $outcome after the recover: $( (( want )) && echo "AJ told once" || echo "no line")" "$(grep -c 'keepalive:orchestrator' "$FLEET_NEEDS_YOU")" "$want"
}
for before in none worker pending; do
  for outcome in up dies fails; do apart before_recover "$before" "$outcome"; done
done
together
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; ka $T0 >/dev/null; session "$HEPH" %1 "done"; ka $((T0 + 600)) >/dev/null
rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; ka $((T0 + 36000)) >/dev/null
check "recovered, seen up, the PC off overnight, gone at boot, recovered: one death, no line" "$(recovered) $(grep -c 'keepalive:orchestrator' "$FLEET_NEEDS_YOU")" "2 0"
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; ka $T0 >/dev/null; session "$HEPH" %1 "done"; ka $((T0 + 600)) >/dev/null; ka $((T0 + 1800)) >/dev/null
echo 55555555-5555-4555-8555-555555555555 >"$FLEET_BOOT_ID"; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; ka $((T0 + 2520)) >/dev/null
check "recovered, up 30 min, a quick reboot, gone at boot, recovered: a new boot ends the span, no line" "$(recovered) $(grep -c 'keepalive:orchestrator' "$FLEET_NEEDS_YOU")" "2 0"
echo "$BOOT" >"$FLEET_BOOT_ID"
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; ka $T0 >/dev/null
echo 55555555-5555-4555-8555-555555555555 >"$FLEET_BOOT_ID"; ka $((T0 + 1200)) >/dev/null; echo "$BOOT" >"$FLEET_BOOT_ID"
check "a recover before a reboot does not hold off the next one after it" "$(recovered)" "2"
fresh; ka $T0 >/dev/null; ka $((T0 + 1200)) >/dev/null; session "$W2" %3 working; ka $((T0 + 36000)) >/dev/null
check "a miss span the PC slept through ends at the last pass, not the next morning" "$(state span_reason) $(( $(state span_end) - $(state span_start) ))" "miss 1200"
fresh; ka $T0 >/dev/null; ka $((T0 + 1200)) >/dev/null; ka $((T0 + 1300)) off >/dev/null; ka $((T0 + 36000)) >/dev/null
ka $((T0 + 36060)) on >/dev/null; ka $((T0 + 36600)) >/dev/null; session "$W2" %3 working; ka $((T0 + 37200)) >/dev/null
check "paused, the PC asleep, a paused pass first at the wake: the slept span still ends at the last pass" "$(state span_reason) $(( $(state span_end) - $(state span_start) ))" "miss 1200"
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; ka $T0 >/dev/null; ka $((T0 + 600)) >/dev/null; ka $((T0 + 900)) on >/dev/null; ka $((T0 + 1200)) >/dev/null; ka $((T0 + 1800)) >/dev/null
check "fleet keepalive on mid-trouble (not paused) keeps the span: the second recover still tells" "$(recovered) $(grep -c 'keepalive:orchestrator' "$FLEET_NEEDS_YOU")" "2 1"
fresh; held; ka $T0 >/dev/null; ka $((T0 + 600)) >/dev/null; ka $((T0 + 36000)) >/dev/null; ka $((T0 + 36600)) >/dev/null
check "held off across a night with the PC off: the clock starts again at the wake" "$(grep -c 'keepalive:orchestrator' "$FLEET_NEEDS_YOU") $(( $(state orch_bad_since) == T0 + 36000 ))" "0 1"
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; ka $T0 >/dev/null; session "$HEPH" %1 "done"
for (( at = 600; at <= 4200; at += 600 )); do ka $((T0 + at)) >/dev/null; done
check "one recover after which he stays up: no line, the trouble ends after the hour, the doctor ok throughout" \
  "$(grep -c 'keepalive:orchestrator' "$FLEET_NEEDS_YOU") $(state orch_bad_since) $(ka $((T0 + 4260)) --doctor | cut -f1)" "0  ok"
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; ka $T0 >/dev/null; session "$HEPH" %1 "done"; ka $((T0 + 600)) >/dev/null; ka $((T0 + 700)) off >/dev/null
check "paused right after a recover while he is up: the doctor does not say he is down" "$(ka $((T0 + 800)) --doctor | grep -c 'orchestrator down')" "0"
fresh; tmux_up; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json" "$KLEPSYDRA_DIR/fleet/$W1.json"; pane_runs %2 6002 claude --session-id "$W1"; acc_spent
ka $T0 >/dev/null; acc_room 3; ka $((T0 + 3600)) >/dev/null
check "a no-room pass, then a held-off one: the hold-off is still logged (each branch saves its own result)" "$(jq -r 'select(.message | startswith("orchestrator gone, but worker")) | .message' "$FLEET_LOG" | grep -c .)" "1"

echo "what AJ's line says of him is true (#1276)"
line() { grep 'keepalive:orchestrator' "$FLEET_NEEDS_YOU" | sed 's/^- //; s/ <!--.*//'; }
DOWN_LOG="keepalive: the orchestrator stays down; AJ told" BACK_LOG="keepalive: the orchestrator is back, after going down more than once; AJ told"
UNDELIVERED="recovered: orchestrator -> NOT STARTED (his brief was not delivered, and his session is gone)"
ends_apart() { # his brief is not delivered, then it is
  back_ready
  RECOVER_OUT=$UNDELIVERED RECOVER_RC=1 ka $T0 >/dev/null
  check "his brief was not delivered: a failed recover, never 'recovered'" \
    "$(nlogged "fleet recover did not bring everyone back") $(nlogged "fleet recover finished") $(has "$(state last_result)" recovered)" "1 0 no"
  ka $((T0 + 600)) >/dev/null; ka $((T0 + 1200)) >/dev/null
  RECOVER_BACK=2 ka $((T0 + 1800)) >/dev/null
  check "delivered on the second try: recovered, no line, never said to stay down" \
    "$(recovered) $(state last_result | cut -c1-22) $(line | grep -c .) $(nlogged "$DOWN_LOG")" "2 orchestrator recovered 0 0"
}
twice() { # 12-30: both recovers said "recovered", he was gone after the first and is back after the second
  back_ready
  ka $T0 >/dev/null; ka $((T0 + 600)) >/dev/null; ka $((T0 + 1200)) >/dev/null
  RECOVER_BACK=2 ka $((T0 + 1800)) >/dev/null
  check "gone after the first recover, back after the second: the line says so, not that he is down" \
    "$(line)" "🟡 **Fleet orchestrator went down twice, now back**: in trouble since $(date -d "@$T0" '+%a %m-%d %H:%M'), last recovered at $(date -d "@$((T0 + 1800))" +%H:%M). This line goes once he has stayed up for 60 min."
  for (( at = 2400; at < 5400; at += 600 )); do ka $((T0 + at)) >/dev/null; done
  check "while he stays up it is said once, and never that he stays down" "$(line | grep -c .) $(nlogged "$BACK_LOG") $(nlogged "$DOWN_LOG")" "1 1 0"
  ka $((T0 + 5400)) >/dev/null
  check "up for the hour: the line goes" "$(line | grep -c .) $(state orch_told) $(state orch_bad_since)" "0  "
}
flips() { # back, then down again, then back
  back_ready
  ka $T0 >/dev/null; RECOVER_BACK=2 ka $((T0 + 1800)) >/dev/null
  gone; ka $((T0 + 2400)) >/dev/null
  check "back, then gone again: the line says down at the next pass" "$(line | cut -d: -f1) $(nlogged "$DOWN_LOG")" "🔴 **Fleet orchestrator down** 1"
  cp "$work/back.json" "$KLEPSYDRA_DIR/fleet/$HEPH.json"; ka $((T0 + 3000)) >/dev/null
  check "seen alive again: the line says back" "$(line | cut -d: -f1)" "🟡 **Fleet orchestrator went down twice, now back**"
}
flips_soon() { # the same inside the first 40 min: a "back" that is wrong does not wait for them
  back_ready
  ka $T0 >/dev/null
  sed -i "s/^orch_recovers=.*/orch_recovers=2/; s/^orch_told=.*/orch_told=back/" "$FLEET_STATE/keepalive.state"
  ka $((T0 + 600)) >/dev/null
  check "a line that says back while he is gone, 10 min in: down at once" "$(line | cut -d: -f1)" "🔴 **Fleet orchestrator down**"
}
back_at_30() { back_ready; ka $T0 >/dev/null; RECOVER_BACK=2 ka $((T0 + 1800)) >/dev/null; } # gone, back at the second recover
unclear_after() { # one pass that cannot tell says nothing of him; 40 min of them do
  back_at_30
  ka $((T0 + 2400)) >/dev/null; gone; echo "$HEPH" >"$FLEET_STATE/orchestrator.session"
  register stranger %5 dddddddd-0000-4000-8000-000000000005; session cccccccc-0000-4000-8000-000000000003 %1 "done"
  ka $((T0 + 3000)) >/dev/null
  check "back, then one unclear pass: the line still says back" "$(state last_result | cut -c1-20) $(line | cut -d: -f1)" "orchestrator unclear 🟡 **Fleet orchestrator went down twice, now back**"
  for at in 3600 4200 4800; do ka $((T0 + at)) >/dev/null; done
  check "unclear for 40 min since he was seen: down" "$(line | cut -d: -f1)" "🔴 **Fleet orchestrator down**"
}
moving_after() {
  back_at_30
  ka $((T0 + 3000)) >/dev/null; gone; move_now
  FLEET_KEEPALIVE_LOCK_S=1 ka $((T0 + 3600)) >/dev/null
  check "back, then his pane gone while a move holds the tick lock: the line still says back" \
    "$(has "$(state last_result)" "tick lock") $(line | cut -d: -f1)" "yes 🟡 **Fleet orchestrator went down twice, now back**"
}
no_room_after() { # and in the quiet that follows a pass with no room
  back_at_30; acc_spent; gone; ka $((T0 + 2400)) >/dev/null
  check "back, then gone with no engine free: nothing says he is back" "$(has "$(state last_result)" "no engine has room") $(line | grep -c .)" "yes 0"
  back_at_30; acc_spent; ka $((T0 + 2400)) >/dev/null
  check "back, every engine spent while he is up: a quiet, and the line stays" "$(( $(state quiet_until) > T0 + 2400 )) $(line | grep -c .)" "1 1"
  gone; ka $((T0 + 3000)) >/dev/null
  check "gone in the quiet: nothing says he is back" "$(state last_result | cut -c1-5) $(line | grep -c .)" "quiet 0"
  fresh; mv "$KLEPSYDRA_DIR/fleet/$HEPH.json" "$work/back.json"
  for (( at = 0; at <= 2400; at += 600 )); do RECOVER_OUT=$UNDELIVERED RECOVER_RC=1 ka $((T0 + at)) >/dev/null; done
  sed -i "s/^quiet_until=.*/quiet_until=$((T0 + 9000))/" "$FLEET_STATE/keepalive.state"
  cp "$work/back.json" "$KLEPSYDRA_DIR/fleet/$HEPH.json"; ka $((T0 + 3000)) >/dev/null
  check "down, then alive in a quiet: the down line goes at that pass" "$(state last_result | cut -c1-5) $(line | grep -c .)" "quiet 0"
}
move_now() { # a move holds the tick lock through the next pass
  ( exec 8>>"$FLEET_STATE/.schedule-tick.lock"; flock 8; : >"$work/lock-held"; sleep 6 ) &
  wait_file "$work/lock-held"
}
moving_no_room() { # MODE: a move while no engine has room, or in the quiet after that
  back_at_30; acc_spent
  [[ $1 == quiet ]] && ka $((T0 + 2400)) >/dev/null
  gone; move_now; ka $((T0 + 3000)) >/dev/null
  check "back, then his pane gone in a move ($1): the line still says back" \
    "$(has "$(state last_result)" "$1") $(line | cut -d: -f1)" "yes 🟡 **Fleet orchestrator went down twice, now back**"
}
for_good() { # down for good
  fresh; gone
  for (( at = 0; at <= 7200; at += 600 )); do RECOVER_OUT=$UNDELIVERED RECOVER_RC=1 ka $((T0 + at)) >/dev/null; done
  check "down for good: one line says down, told once, and it stays" "$(line | cut -d: -f1) $(nlogged "$DOWN_LOG") $(nlogged "$BACK_LOG")" "🔴 **Fleet orchestrator down** 1 0"
}
clears() { # TOLD: a down line, then he is seen alive 20 min after the last recover
  back_ready
  for (( at = 0; at <= 2400; at += 600 )); do RECOVER_OUT=$UNDELIVERED RECOVER_RC=1 ka $((T0 + at)) >/dev/null; done
  local before; before=$(line | cut -d: -f1)
  [[ $1 == down ]] || sed -i "s/^orch_told=.*/orch_told=$1/" "$FLEET_STATE/keepalive.state"
  cp "$work/back.json" "$KLEPSYDRA_DIR/fleet/$HEPH.json"
  FLEET_NEEDS_YOU=$work ka $((T0 + 3000)) >/dev/null
  check "a down line (orch_told=$1) that cannot be taken away stays on record" "$before $(state orch_told)" "🔴 **Fleet orchestrator down** $1"
  ka $((T0 + 3600)) >/dev/null
  check "a down line (orch_told=$1) goes at the first pass that sees him alive, within the hour after a recover" \
    "$(line | grep -c .) $(state orch_told) $(( $(state orch_bad_since) == T0 ))" "0  1"
}
old_down() { # a down line an older keepalive wrote: not written again
  fresh; gone; ka $T0 >/dev/null
  sed -i "s/^orch_told=.*/orch_told=1/" "$FLEET_STATE/keepalive.state"
  for at in 600 1200 1800 2400 3000; do ka $((T0 + at)) >/dev/null; done
  check "a down line from before this change counts as told" "$(nlogged "$DOWN_LOG")" "0"
}
turnless() {
  back_ready
  RECOVER_OUT="not recovered: orchestrator (%1 runs, but his brief has started no turn)" RECOVER_RC=1 RECOVER_BACK=1 ka $T0 >/dev/null
  check "he runs, but his brief started no turn: said so, not recovered" "$(state last_result) $(nlogged "fleet recover finished")" "orchestrator runs, but his brief has started no turn 0"
}
turnless_line() { # TOLD: a line stands when a recover leaves him running with no turn
  back_ready
  for (( at = 0; at <= 2400; at += 600 )); do RECOVER_OUT=$UNDELIVERED RECOVER_RC=1 ka $((T0 + at)) >/dev/null; done
  local before; before=$(line | grep -c .)
  sed -i "s/^orch_told=.*/orch_told=$1/; s/^orch_recovers=.*/orch_recovers=2/" "$FLEET_STATE/keepalive.state"
  # A line that says back is wrong once he is gone; here it stands until this pass, which finds him gone, then alive.
  RECOVER_OUT="not recovered: orchestrator (%1 runs, but his brief has started no turn)" RECOVER_RC=1 RECOVER_BACK=3 ka $((T0 + 3600)) >/dev/null
  check "a line stands (orch_told=$1) when he runs with no turn yet: it goes at that pass" \
    "$before $(state last_result | cut -c1-17) $(line | grep -c .) $(state orch_told)" "1 orchestrator runs 0 "
  ka $((T0 + 4200)) >/dev/null
  check "and the next pass counts every recover (orch_told was $1)" "$(line | cut -d, -f1)" "🟡 **Fleet orchestrator went down 3 times"
}
moving_soon() { # the same inside the half hour after a recover, when no recover is due
  back_at_30; gone; move_now
  ka $((T0 + 2400)) >/dev/null
  check "back, then his pane gone during a move 10 min after the recover: the line still says back" "$(line | cut -d: -f1)" "🟡 **Fleet orchestrator went down twice, now back**"
}
# The pass opens orchestrator.session first thing when it reads him: as a pipe, it says when that is.
session_pipe() { gone; rm -f "$FLEET_STATE/orchestrator.session"; mkfifo "$FLEET_STATE/orchestrator.session"; }
move_until_read() { # a move that holds the tick lock now and ends as he is read
  session_pipe
  ( exec 8>>"$FLEET_STATE/.schedule-tick.lock"; flock 8; : >"$work/lock-held"
    exec 7>"$FLEET_STATE/orchestrator.session"; rm -f "$FLEET_STATE/orchestrator.session"; flock -u 8 ) &
  wait_file "$work/lock-held"
}
moving_ends_once() { # the same with one recover behind him, so no line stands yet
  back_ready; RECOVER_BACK=1 ka $T0 >/dev/null
  for at in 600 1200 1800 2400; do ka $((T0 + at)) >/dev/null; done
  sed -i "s/^recover_at=.*/recover_at=$((T0 + 1200))/" "$FLEET_STATE/keepalive.state" # held off, so no second recover runs
  local before; before="$(state orch_recovers) $(line | grep -c .)"
  move_until_read; ka $((T0 + 2700)) >/dev/null
  check "recovered once, then his pane gone in a move that ends during the pass: nothing says he is down" \
    "$before $(has "$(state last_result)" "still gone") $(line | grep -c .)" "1 0 yes 0"
}
moving_starts() { # the move starts after the first look at the lock
  back_at_30; session_pipe
  ( exec 7>"$FLEET_STATE/orchestrator.session"; rm -f "$FLEET_STATE/orchestrator.session"
    exec 8>>"$FLEET_STATE/.schedule-tick.lock"; flock 8; exec 7>&-; sleep 6 ) &
  ka $((T0 + 2400)) >/dev/null
  check "back, then his pane gone in a move that starts during the pass: the line still says back" \
    "$(has "$(state last_result)" "still gone") $(line | cut -d: -f1)" "yes 🟡 **Fleet orchestrator went down twice, now back**"
}
moving_ends() { # the move ends between the look at him and the look at its lock
  back_at_30; move_until_read
  ka $((T0 + 2400)) >/dev/null
  check "back, then his pane gone in a move that ends during the pass: the line still says back" \
    "$(has "$(state last_result)" "still gone") $(line | cut -d: -f1)" "yes 🟡 **Fleet orchestrator went down twice, now back**"
}
lock_let_go() { # a send holds the lock as the pass starts, then lets it go: his second death is still told at once
  back_ready; ka $T0 >/dev/null
  ( exec 8>>"$FLEET_STATE/.schedule-tick.lock"; flock 8; : >"$work/lock-held"; sleep 4 ) &
  wait_file "$work/lock-held"
  FLEET_KEEPALIVE_LOCK_S=20 ka $((T0 + 1800)) >/dev/null
  check "the tick lock let go before the recover: gone again after the second is told at once" "$(recovered) $(line | cut -d: -f1)" "2 🔴 **Fleet orchestrator down**"
}
worker_lost() {
  back_ready
  RECOVER_OUT=$'recovered: w3 -> NOT STARTED\nrecovered: orchestrator -> %1' RECOVER_RC=1 RECOVER_BACK=1 ka $T0 >/dev/null
  check "a worker not started while he is back: no trouble of his" \
    "$(state last_result) | $(line | grep -c .) $(ka $((T0 + 60)) --doctor | cut -f1)" "orchestrator recovered (fleet recover ran; not everyone back, see fleet log) | 0 ok"
}
unfiled_back() { # he runs after the recover, but no hook has written his file yet
  fresh; tmux_up; gone; echo "$HEPH" >"$FLEET_STATE/orchestrator.session"; pane_runs %1 6001 claude --session-id 99999999-0000-4000-8000-000000000001
  printf '%s\n' '#!/usr/bin/env bash' "echo run >>'$work/recovered'" "printf '%s\\0' claude --session-id $HEPH >'$FLEET_PROC/6001/cmdline'" "echo 'recovered: orchestrator -> %1'" >"$work/bin/recover"
  register w9 %8 99999999-0000-4000-8000-000000000001; session 99999999-0000-4000-8000-000000000001 %8 "done"
  ka $T0 >/dev/null
  check "back after a recover with no session file yet: recovered, not gone again" "$(recovered) $(state last_result | cut -c1-22)" "1 orchestrator recovered"
}
apart ends_apart; apart twice; apart unclear_after; apart moving_after; apart no_room_after; apart flips; apart flips_soon; apart for_good; apart clears down; apart clears 1
apart turnless_line down; apart turnless_line 1; apart turnless_line back; apart moving_soon; apart moving_ends; apart moving_ends_once; apart moving_no_room "no engine has room"; apart moving_no_room quiet; apart moving_starts; apart lock_let_go; apart old_down; apart turnless; apart worker_lost; apart unfiled_back
together

echo "who the orchestrator is"
fresh; tmux_up; echo "$HEPH" >"$FLEET_STATE/orchestrator.session"; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"
pane_runs %1 6001 claude --session-id "$HEPH" --remote-control heph; ka $T0 >/dev/null
check "his session file gone (the wall's Clear) while he runs in his pane: no recover, and nudged like any idle orchestrator" \
  "$(recovered) $(cut -d'|' -f1 "$work/sent") $(has "$(state last_result)" "his session file gone")" "0 %1 yes"
fresh; tmux_up; rm -rf "$KLEPSYDRA_DIR/fleet"; mkdir -p "$KLEPSYDRA_DIR/fleet"; echo "$HEPH" >"$FLEET_STATE/orchestrator.session"
pane_runs %1 6001 claude --session-id "$HEPH"; ka $T0 >/dev/null
check "the whole session store unreadable while he runs: no recover" "$(recovered)" "0"
fresh; tmux_up; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; pane_runs %1 6001 claude --resume "$HEPH"; ka $T0 >/dev/null
check "a Heph started by hand or respawned with --resume (no --session-id) still runs: no recover, nudged" "$(recovered) $(cut -d'|' -f1 "$work/sent")" "0 %1"
fresh; tmux_up; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; pane_runs %1 6001 claude --model opus --resume "$W1"; ka $T0 >/dev/null
check "his pane resuming a registered worker's session (--resume) is not him: recovered" "$(recovered)" "1"
fresh; tmux_up; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; echo "$HEPH" >"$FLEET_STATE/orchestrator.session"
mkdir -p "$FLEET_PROC/5000"; printf '%s\0' tmux -L "$FLEET_SOCK" new-session -d -s fleet claude --session-id "$HEPH" >"$FLEET_PROC/5000/cmdline"
ka $T0 >/dev/null
check "the tmux server's own command line naming his id is not him: his pane is gone, so he is recovered" "$(recovered)" "1"
fresh; tmux_up; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; pane_runs %1 6001 grep -- --session-id "$HEPH"; ka $T0 >/dev/null
check "a process in his pane that only names his id (no claude) is not him: recovered" "$(recovered)" "1"
fresh; tmux_up; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; pane_runs %1 6001 claude --session-id "$HEPH"
touch -d "@$((T0 - 86400 - 60))" "$FLEET_STATE/orchestrator.pane"; ka $T0 >/dev/null
check "a recorded pane from before this tmux server started (the id handed out again): not him, recovered" "$(recovered)" "1"
fresh; tmux_up; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; pane_runs %1 6001 claude --session-id "$W1"; ka $T0 >/dev/null
check "his recorded pane running a registered worker's session: not him, recovered" "$(recovered)" "1"
fresh; tmux_up; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json" "$KLEPSYDRA_DIR/fleet/$W1.json"; pane_runs %2 6002 claude --session-id "$W1"; ka $T0 >/dev/null
check "a worker still running in its pane with its file gone holds off the recover: no second copy" \
  "$(recovered) $(jq -r 'select(.message | startswith("orchestrator gone, but worker")) | .message' "$FLEET_LOG" | grep -c w1)" "0 1"
fresh; tmux_up; rm -f "$KLEPSYDRA_DIR/fleet/$W1.json"; pane_runs %2 6002 claude --session-id "$W1"; ka $T0 >/dev/null; ka $((T0 + 86400)) >/dev/null
check "a worker with its file gone (hung, then Cleared) is no running worker: Heph is nudged, never silenced for a day" "$(sent)" "2"
fresh; tmux_up; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json" "$KLEPSYDRA_DIR/fleet/$W1.json"; : >"$FLEET_STATE/panes.tsv"; register w2 %2 "$W2"
pane_runs %2 6002 claude --session-id "$W1"; ka $T0 >/dev/null
check "a worker after a /clear (its row on a new id, its command line on the launch id) still holds off the recover" "$(recovered)" "0"
ka $((T0 + 600)) >/dev/null
check "the held-off recover is logged once, and the doctor line warns while he stays gone" \
  "$(jq -r 'select(.message | startswith("orchestrator gone, but worker")) | .message' "$FLEET_LOG" | grep -c .) $(ka $((T0 + 660)) --doctor | cut -f1)" "1 warn"
fresh; tmux_up; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json" "$KLEPSYDRA_DIR/fleet/$W1.json"; register w2 %3 "$W2"
pane_runs %2 6002 claude --session-id "$W2"; ka $T0 >/dev/null
check "a worker's pane running another registered agent's session holds nothing off: recovered" "$(recovered)" "1"
fresh; register stranger %5 dddddddd-0000-4000-8000-000000000005; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"
session cccccccc-0000-4000-8000-000000000003 %1 "done"; echo "$HEPH" >"$FLEET_STATE/orchestrator.session"
ka $T0 >/dev/null
check "a dead recorded session and a stranger in the recorded pane: unclear, as fleet recover reads it, so neither nudged nor recovered" \
  "$(sent) $(recovered) $(has "$(state last_result)" "orchestrator unclear")" "0 0 yes"
fresh; jq -c '.tmux.socket = "/tmp/tmux-1000/other"' "$KLEPSYDRA_DIR/fleet/$HEPH.json" >"$work/h" && mv "$work/h" "$KLEPSYDRA_DIR/fleet/$HEPH.json"
echo "$HEPH" >"$FLEET_STATE/orchestrator.session"; ka $T0 >/dev/null
check "the orchestrator alive outside the fleet's tmux: never recovered, never nudged" "$(recovered) $(sent) $(has "$(state last_result)" "outside the fleet's tmux")" "0 0 yes"
fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; exec 6>"$FLEET_STATE/.recover.lock"; flock -n 6; ka $T0 >/dev/null; exec 6>&-
check "gone while a fleet recover holds its lock: left to it, and tried at the next pass" "$(recovered) $(state recover_at)" "0 "
fresh; echo %2 >"$FLEET_STATE/orchestrator.pane"; ka $T0 >/dev/null
check "a recorded pane that now holds a registered worker is no orchestrator: no nudge to the worker" "$(sent) $(has "$(state last_result)" "orchestrator unclear")" "0 yes"
fresh; echo %2 >"$FLEET_STATE/orchestrator.pane"; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"; ka $T0 >/dev/null
check "and with no other live session, the orchestrator is gone: recover" "$(recovered) $(sent)" "1 0"
# A move holds the tick lock from before his old pane closes until his new
# records are written: a recover decided meanwhile waits, and is decided again under it.
fresh; echo %2 >"$FLEET_STATE/orchestrator.pane"; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"
( exec 8>>"$FLEET_STATE/.schedule-tick.lock"; flock 8; : >"$work/lock-held"; sleep 3 ) &
lockp=$!
wait_file "$work/lock-held"
FLEET_KEEPALIVE_LOCK_S=1 ka $T0 >/dev/null
wait "$lockp" 2>/dev/null; rm -f -- "$work/lock-held"
check "#444 review 5: the orchestrator gone while a move holds the tick lock: no recover yet" \
  "$(recovered) $(has "$(state last_result)" "held the tick lock")" "0 yes"
fresh; echo %9 >"$FLEET_STATE/orchestrator.pane"; echo "$HEPH" >"$FLEET_STATE/orchestrator.session"; ka $T0 >/dev/null
check "the recorded session wherever its pane is now: the nudge goes to that pane" "$(cut -d'|' -f1 "$work/sent") $(recovered)" "%1 0"
fresh; echo "$HEPH" >"$FLEET_STATE/orchestrator.session"; session aaaaaaaa-0000-4000-8000-0000000000ff %1 "done"; ka $T0 >/dev/null
check "two live sessions in his pane after a /clear: the recorded one is him, nudged" "$(cut -d'|' -f1 "$work/sent") $(has "$(state last_result)" "unknown")" "%1 no"
fresh; echo "$W1" >"$FLEET_STATE/orchestrator.session"; ka $T0 >/dev/null
check "a recorded session that is an agent's is no orchestrator's: the recorded pane decides" "$(cut -d'|' -f1 "$work/sent")" "%1"

fresh; rm -f "$KLEPSYDRA_DIR/fleet/$HEPH.json"
CLAUDECODE=1 TMUX="$SOCKET,4242,0" TMUX_PANE=%7 ka $T0 >/dev/null
check "run by hand from a Claude pane in the fleet's tmux: that pane is not taken for the orchestrator, so the gone one is recovered" "$(recovered)" "1"

fresh; rm -f "$FLEET_STATE/orchestrator.pane"; ka $T0 >/dev/null
check "no orchestrator on record (a machine with no fleet): no recover, no nudge, no idle span" "$(recovered) $(sent) $(state idle_reason)" "0 0 "

echo "all usage spent"
fresh; acc_spent; ka $T0 >/dev/null
check "no room anywhere: no nudge, and the log names each engine's reset" \
  "$(sent) $(logged "all usage spent" | grep -o 'Copilot resets\|Personal resets\|RIT-CS-DQL resets\|agy resets' | paste -sd,)" "0 Copilot resets,Personal resets,RIT-CS-DQL resets,agy resets"
check "quiet for an hour at most, though the earliest reset is two hours away: room can come back sooner" "$(state quiet_until)" "$((T0 + 3600))"
rm -f "$work/acc.json"
ka $((T0 + 3599)) >/dev/null
check "quiet: a pass before then sends nothing" "$(sent) $(has "$(state last_result)" "quiet: all usage spent")" "0 yes"
# #849: the allowances are read on a pass that exits early, so fleet accounts
# rewrites Copilot's gauge reading: a writer into a FIFO finishes only when read.
mkfifo "$work/acc.fifo"
# shellcheck disable=SC2016 # $1 is the inner shell's argument
( timeout 20 bash -c 'printf "[]" >"$1"' _ "$work/acc.fifo"; echo $? >"$work/acc.fifo.rc" ) &
w849=$!; FLEET_KEEPALIVE_ACCOUNTS="$work/acc.fifo" ka $((T0 + 3599)) >/dev/null; wait "$w849"
check "#849: a quiet pass still reads the allowances (Copilot's reading stays fresh)" "$(cat "$work/acc.fifo.rc") $(has "$(state last_result)" "quiet: all usage spent")" "0 yes"
rm -f "$work/acc.fifo" "$work/acc.fifo.rc"
acc_spent; ka $((T0 + 3600)) >/dev/null
check "read again after the hour, still spent: quiet until the reset, 'all usage spent' not logged twice" \
  "$(state quiet_until) $(jq -r 'select(.message == "all usage spent") | .ts' "$FLEET_LOG" | grep -c .)" "$((T0 + 7200)) 1"
acc_room 3
ka $((T0 + 7200)) >/dev/null
check "at the reset, with room back: the nudge" "$(sent)" "1"
check "the no-room span ended over 15 minutes is logged with its reason" "$(logged "idle span ended")" "no room"
fresh
jq -n '[{source: "claude", label: "Personal", five_hour_room: 0, weekly_room: 50, five_hour_resets_at: null, weekly_resets_at: null}]' >"$work/acc.json"
ka $T0 >/dev/null
check "spent with no reset known: quiet for an hour" "$(state quiet_until) $(has "$(logged "all usage spent")" "Personal reset unknown")" "$((T0 + 3600)) yes"

fresh; acc_spent; heph_state working; ka $T0 >/dev/null
check "all spent while he works: no quiet starts, no 'no room' span" "$(state quiet_until) $(state idle_reason)" " "

echo "where room is"
room_case() { # ACCOUNTS-JSON
  fresh; printf '%s' "$1" >"$work/acc.json"; ka $T0 >/dev/null
  if [[ $(sent) == 1 ]]; then sed -E 's/.*room on (.*), nothing running.*/\1/' "$work/sent"; else echo none; fi
}
check "a five-hour window at FLEET_ROOM_PCT used has no room" \
  "$(room_case '[{"source":"claude","label":"P","five_hour_room":10,"weekly_room":50}]')" "none"
check "one point under it has room" "$(room_case '[{"source":"claude","label":"P","five_hour_room":11,"weekly_room":50}]')" "P"
check "a week at the reserve has no room" "$(room_case '[{"source":"claude","label":"P","five_hour_room":80,"weekly_room":5}]')" "none"
check "an agy reading needs room in every window" \
  "$(room_case '[{"source":"reading","account":"agy-primary","label":"G","windows":{"five_hour":99,"seven_day":10}}]')" "none"
check "two records with one name: either with room is room" \
  "$(room_case '[{"source":"claude","label":"P","five_hour_room":5,"weekly_room":50},{"source":"claude","label":"P","five_hour_room":80,"weekly_room":50}]')" "P"
check "#849: Copilot with room by its own record is room" \
  "$(room_case '[{"source":"copilot","room_pct":40,"room_source":"copilot_internal","resets_at":"2027-01-01T00:00:00Z"}]')" "Copilot"
check "#849: a refusal (0% room) is no room, whatever an old reading says" \
  "$(room_case '[{"source":"reading","account":"copilot-primary","label":"C","windows":{"ai_credits":80}},{"source":"copilot","room_pct":0,"room_source":"refusal","resets_at":"2027-01-01T00:00:00Z"}]')" "none"
check "#849: a Copilot room nobody can read is no room, never unread" \
  "$(room_case '[{"source":"copilot","room_pct":null,"resets_at":"2027-01-01T00:00:00Z"},{"source":"claude","label":"P","five_hour_room":5,"weekly_room":50}]')" "none"
check "#849: an unreadable Copilot is no room beside an engine with room" \
  "$(room_case '[{"source":"copilot","unknown":"no answer from GitHub in time"},{"source":"claude","label":"P","five_hour_room":80,"weekly_room":50}]')" "P"
check "a source with no known room (the API credit) is neither room nor spent" \
  "$(room_case '[{"source":"api","credit":{"unknown":"x"}},{"source":"claude","label":"P","five_hour_room":80,"weekly_room":50}]')" "P"
check "accounts that cannot be read are never all spent: nudge with room unread" "$(room_case 'garbage')" "unread"
check "accounts with no engine that reads (an empty list) are unread too, not spent" "$(room_case '[]')" "unread"
check "a Claude folder whose room is unknown, the rest spent: unread, never all spent" \
  "$(room_case '[{"source":"claude","label":"P","five_hour_room":"unknown: timeout","weekly_room":"unknown: timeout"},{"source":"reading","account":"agy-primary","label":"G","windows":{"five_hour":0}}]')" "unread"
check "nor a list of logged-out folders" "$(room_case '[{"source":"claude","dir":"/x","logged_in":false}]')" "unread"
check "#836: a folder whose login expired is no room, beside one that has some" \
  "$(room_case '[{"source":"claude","dir":"/x","logged_in":false,"login_expired":true},{"source":"claude","label":"P","five_hour_room":80,"weekly_room":50}]') $(room_case '[{"source":"claude","dir":"/x","logged_in":false,"login_expired":true}]')" "P none"

echo "open work"
fresh; queue 0; acc_room 0; ka $T0 >/dev/null
check "no queue item, no PR waiting and no labelled issue: no nudge, idle for no work" "$(sent) $(state idle_reason)" "0 no work"
check "the labelled issues are asked for only then, with the label" "$(has "$(cat "$work/gh-calls")" "search issues --owner aj --label fleet --state open")" "yes"
ka $((T0 + 600)) >/dev/null
check "a no-work span under 15 minutes is not logged" "$(logged "idle span over 15 min")" ""
ka $((T0 + 1200)) >/dev/null
check "past 15 minutes it is, as no work" "$(logged "idle span over 15 min")" "no work"
fresh; queue 0; acc_room 0; ka $T0 >/dev/null; ka $((T0 + 1200)) >/dev/null; GH_ISSUES=x ka $((T0 + 1800)) >/dev/null
check "a labelled-issue search that fails is unknown work: the no-work span goes on, nothing reset" "$(state idle_reason) $(has "$(state last_result)" "open work unknown")" "no work yes"
fresh; queue 0; acc_room 0; ka $T0 >/dev/null; ka $((T0 + 1200)) >/dev/null; unset FLEET_GITHUB_USER; GH_USER="" ka $((T0 + 1800)) >/dev/null
check "no GitHub user to search (gh's lookup failed) is unknown work too, nothing reset" "$(state idle_reason) $(has "$(state last_result)" "open work unknown")" "no work yes"
export FLEET_GITHUB_USER=aj
fresh; queue 0; jq -n '[{source: "claude", label: "P", five_hour_room: 80, weekly_room: 80}, {source: "review", unknown: "no reading within 10 s"}]' >"$work/acc.json"
ka $T0 >/dev/null
check "no queue item and the review queue unread: unknown work, nothing changed" "$(sent) $(has "$(state last_result)" "open work unknown")" "0 yes"
fresh; jq -n '[{source: "claude", label: "P", five_hour_room: 80, weekly_room: 80}, {source: "review", count: 3}]' >"$work/acc.json"; ka $T0 >/dev/null
jq -n '[{source: "claude", label: "P", five_hour_room: 80, weekly_room: 80}, {source: "review", unknown: "no reading within 10 s"}]' >"$work/acc.json"; ka $((T0 + 1200)) >/dev/null
check "queue items with the review queue unread: still work, and its count falling is no answer" "$(sent) $(tail -1 "$work/sent" | grep -c again)" "2 1"
fresh; queue 0; acc_room 3; ka $T0 >/dev/null; acc_room 0; GH_ISSUES=7 ka $((T0 + 600)) >/dev/null
check "reviews merged, labelled issues now counted: queue and review work fell, so answered" "$(logged "keepalive nudge answered")" "%1"
fresh; queue 0; acc_room 0; GH_ISSUES=4 ka $T0 >/dev/null
check "four open fleet-labelled issues are work" "$(has "$(cat "$work/sent")" "4 items open")" "yes"
fresh; queue 0; acc_room 2; ka $T0 >/dev/null
check "PRs waiting for review are work, and gh is not asked then" "$(has "$(cat "$work/sent")" "2 items open") $(test -e "$work/gh-calls" && echo asked || echo not-asked)" "yes not-asked"
for head in "## Next (3)" "## next" "## Running now (two, today) " $'## Now (2)\r'; do
  fresh; printf '%s\n' "$head" "- 📋 **a**" "- 📋 **b**" "## Later (3)" "- 📋 **c**" "## Next steps" "- 📋 **d**" >"$FLEET_QUEUE_MD"; acc_room 0; ka $T0 >/dev/null
  check "#1174: the items under '${head%$'\r'}' are work, as on the board, and no other section's" "$(has "$(cat "$work/sent")" "2 items open")" "yes"
done
fresh; rm -f "$FLEET_QUEUE_MD"; acc_room 1; ka $T0 >/dev/null
check "no queue file: the review count alone" "$(has "$(cat "$work/sent")" "1 items open")" "yes"

echo "needs-you headings"
fresh; printf '%s\n' "# To-do" "## Needs you" "- 📋 a" "## Later" >"$FLEET_NEEDS_YOU"
ka $T0 >/dev/null; ka $((T0 + 1200)) >/dev/null; ka $((T0 + 2400)) >/dev/null
check "a '## Needs you' heading: the line goes right under it" "$(sed -n 3p "$FLEET_NEEDS_YOU" | grep -c 'keepalive')" "1"
fresh; printf '%s\n' "# Needs you" "" "## Waiting" "- a" "## Needs you" "- b" >"$FLEET_NEEDS_YOU"
ka $T0 >/dev/null; ka $((T0 + 1200)) >/dev/null; ka $((T0 + 2400)) >/dev/null
check "a '## Needs you' heading below other sections still wins, as ci_watch places its lines" "$(sed -n 6p "$FLEET_NEEDS_YOU" | grep -c keepalive)" "1"
fresh; printf '%s\n' "# Something else" "## Later" >"$FLEET_NEEDS_YOU"
ka $T0 >/dev/null; ka $((T0 + 1200)) >/dev/null; ka $((T0 + 2400)) >/dev/null
check "no Needs you heading: the file is left alone and the miss logged" \
  "$(grep -c keepalive "$FLEET_NEEDS_YOU") $(jq -r 'select(.message == "keepalive: two nudges unanswered; telling AJ") | .written' "$FLEET_LOG")" "0 no"

echo "dead engines"
health() { jq -n --arg d "$1" --arg s "${2:-warn}" --argjson at "${3:-$T0}" '{v: 1, observed_at: $at, checks: [{status: "ok", check: "engine agy", detail: "signed in"}, {status: $s, check: "model agy", detail: $d}]}' >"$work/health.json"; } # DETAIL [STATUS]
fresh; health "gemini-x (fleet/engines.sh) is gone and no Gemini -high replaces it: agy delegates fail"; ka $T0 >/dev/null
check "an engine the doctor finds dead: one line under Needs you, and its room is no room" \
  "$(grep -c 'agy is dead.*<!-- keepalive:agy -->' "$FLEET_NEEDS_YOU") $(has "$(cat "$work/sent")" "room on Copilot, Personal, nothing")" "1 yes"
ka $((T0 + 600)) >/dev/null
check "told once" "$(grep -c 'keepalive:agy' "$FLEET_NEEDS_YOU") $(jq -r 'select(.message == "keepalive: an engine is dead; AJ told") | .engine' "$FLEET_LOG" | grep -c .)" "1 1"
health "put off until 2027-01-04 (after the talk): gemini-x is gone: agy delegates fail" ok; ka $((T0 + 900)) >/dev/null
check "its warning put off is no recovery: the line stays" "$(grep -c 'keepalive:agy' "$FLEET_NEEDS_YOU") $(state dead_told)" "1 agy"
health "put off until 2027-01-04 (AJ is not signed in): gemini-x is gone: delegates run on gemini-y, unmeasured" ok; ka $((T0 + 1200)) >/dev/null
check "well again: the line goes, the engine is room again" "$(grep -c 'keepalive:agy' "$FLEET_NEEDS_YOU") $(state dead_told)" "0 "
fresh; health "gemini-x is gone: delegates run on gemini-y, unmeasured" ; ka $T0 >/dev/null
check "a model gone with a fallback is no dead engine" "$(grep -c 'keepalive:agy' "$FLEET_NEEDS_YOU")" "0"
fresh; health "agy delegates fail" warn $((T0 - 7200)); ka $T0 >/dev/null
check "a doctor report two hours old says nothing" "$(grep -c 'keepalive:agy' "$FLEET_NEEDS_YOU")" "0"
fresh; health 'its model C:\Users\aj\models gone \n: agy delegates fail'; ka $T0 >/dev/null
check "AJ's line keeps a backslash as written (a Windows path, a literal \\n)" "$(grep -cF 'C:\Users\aj\models gone \n: agy delegates fail' "$FLEET_NEEDS_YOU")" "1"
fresh; jq -n --argjson at "$T0" '{v: 1, observed_at: $at, checks: [{status: "warn", check: "engine copilot", detail: "not signed in (copilot login); lanes: print interactive"}]}' >"$work/health.json"; ka $T0 >/dev/null
check "an engine signed out (the doctor's own warning) is dead too, under its own mark" "$(grep -c 'Copilot is dead.*<!-- keepalive:Copilot -->' "$FLEET_NEEDS_YOU")" "1"
# The doctor's words for a dead engine are the ones keepalive reads (lib.sh's ENGINE_DEAD_RE).
re=$(bash -c ". '$here/lib.sh'; printf '%s' \"\$ENGINE_DEAD_RE\"" 2>/dev/null)
words=$(grep -oE 'not signed in \([^)]*\)|agy delegates fail|delegates run on [^,]*, unmeasured' "$here/doctor.sh" | sort -u)
check "the doctor's dead-engine words match ENGINE_DEAD_RE, and its fallback words do not" \
  "$(while IFS= read -r w; do jq -rn --arg w "$w" --arg re "$re" '"\($w | test($re))"'; done <<<"$words" | paste -sd' ')" "true false true true"
fresh; health "agy delegates fail"; ka $T0 >/dev/null
health "agy delegates fail" warn $((T0 - 7200)); ka $((T0 + 600)) >/dev/null
check "a stale report while an engine is told dead changes nothing: its line stays, its room is still none" \
  "$(grep -c 'keepalive:agy' "$FLEET_NEEDS_YOU") $(state dead_told) $(has "$(tail -1 "$work/sent")" "agy")" "1 agy no"
rm -f "$work/health.json"; ka $((T0 + 1200)) >/dev/null
echo garbage >"$work/health.json"; ka $((T0 + 1800)) >/dev/null
check "a missing or unreadable one too, and nothing logged as well again" \
  "$(grep -c 'keepalive:agy' "$FLEET_NEEDS_YOU") $(state dead_told) $(nlogged "keepalive: an engine is well again")" "1 agy 0"
# A run of the doctor's that was cut short, or a check of it that could not look (#1158).
jq -n --argjson at "$((T0 + 2000))" '{v: 1, observed_at: $at, cut: true, checks: [{status: "ok", check: "resume service", detail: "active"}]}' >"$work/health.json"; ka $((T0 + 2000)) >/dev/null
check "a report cut short, with no line for the engine, is no recovery" \
  "$(grep -c 'keepalive:agy' "$FLEET_NEEDS_YOU") $(state dead_told) $(nlogged "keepalive: an engine is well again")" "1 agy 0"
health "unknown: its check ended without an answer" warn $((T0 + 2100)); ka $((T0 + 2100)) >/dev/null
check "nor is a check that could not look, and its room is still none" \
  "$(grep -c 'keepalive:agy' "$FLEET_NEEDS_YOU") $(state dead_told) $(nlogged "keepalive: an engine is well again") $(has "$(tail -1 "$work/sent")" "agy")" "1 agy 0 no"
health "agy delegates fail"; ka $((T0 + 2400)) >/dev/null
check "fresh again and still dead: AJ is not told a second time" "$(jq -r 'select(.message == "keepalive: an engine is dead; AJ told") | .engine' "$FLEET_LOG" | grep -c .)" "1"
fresh; jq -n '[{source: "reading", account: "agy-primary", label: "G", windows: {five_hour: 90, seven_day: 90}}, {source: "review", count: 3}]' >"$work/acc.json"
health "agy delegates fail"; ka $T0 >/dev/null
check "the only engine with room is dead: all spent, and the dead engine is named" "$(sent) $(has "$(state last_result)" "dead: agy")" "0 yes"
fresh; rm -f "$FLEET_STATE/orchestrator.pane"; health "agy delegates fail"; ka $T0 >/dev/null
check "a machine with no orchestrator on record reports no engine" "$(grep -c 'keepalive:agy' "$FLEET_NEEDS_YOU")" "0"

echo "off, on, status"
fresh; ka $T0 off >/dev/null; ka $T0 >/dev/null
check "paused: no nudge" "$(sent) $(state last_result)" "0 paused"
check "status says paused" "$(ka $T0 status | head -1)" "paused (fleet keepalive on resumes it)"
acc_spent; ka $T0 on >/dev/null; ka $T0 >/dev/null; acc_room 3; ka $T0 off >/dev/null
ka $T0 on >/dev/null
check "on ends an all-spent quiet: room may just have come back" "$(state quiet_until)" ""
ka $((T0 + 600)) >/dev/null
check "resumed: the nudge" "$(sent)" "1"
check "an unknown word: usage, exit 2" "$(ka $T0 bogus >/dev/null; echo $?)" "2"
fresh; check "--help: usage on stdout, exit 0, nothing changed (#617)" "$(ka $T0 --help | head -1 | cut -c1-22) $? $(test -e "$FLEET_STATE/keepalive.state" && echo state || echo none)" "usage: fleet keepalive 0 none"
check "on --help changes nothing either" "$(ka $T0 on --help >/dev/null; echo $?) $(test -e "$FLEET_STATE/keepalive.state" && echo state || echo none)" "0 none"
check "--bogus: exit 2, naming it, nothing changed" "$(ka $T0 --bogus | grep -c -- '--bogus') $(ka $T0 --bogus >/dev/null 2>&1; echo $?) $(test -e "$FLEET_STATE/keepalive.state" && echo state || echo none)" "1 2 none"

echo "fleet doctor's line"
fresh; ka $T0 >/dev/null
check "timer active, run just now: ok with its result" \
  "$(ka $((T0 + 60)) --doctor | cut -f1) $(has "$(ka $((T0 + 60)) --doctor)" "last run 1 min ago: miss: nudge 1 (sent)")" "ok yes"
check "a run over 25 minutes old warns" "$(ka $((T0 + 1600)) --doctor | cut -f1)" "warn"
rm -f "$work/active"
check "the timer not active fails" "$(ka $((T0 + 60)) --doctor | cut -f1)" "FAIL"
touch "$work/active"; rm -f "$FLEET_STATE/keepalive.state"
check "never run yet: ok" "$(ka $T0 --doctor)" "$(printf 'ok\ttimer active; no run yet')"
: >"$FLEET_STATE/keepalive.off"; touch -d "@$((T0 - 3600))" "$FLEET_STATE/keepalive.off"
check "paused an hour: ok" "$(ka $T0 --doctor | cut -f1)" "ok"
touch -d "@$((T0 - 46800))" "$FLEET_STATE/keepalive.off"
check "paused 13 hours: a warning, so a forgotten pause shows on the wall" "$(ka $T0 --doctor | cut -f1)" "warn"
rm -f "$FLEET_STATE/keepalive.off"
fresh; ka $T0 >/dev/null; session "$W2" %3 working; ka $((T0 + 1200)) >/dev/null
check "the last idle span shows with its times and reason" "$(ka $((T0 + 1260)) --doctor | grep -o 'last idle span [0-9:]*-[0-9:]* (20 min, miss)' | grep -c .)" "1"
fresh; mkdir -p "$KLEPSYDRA_DIR/fleet"
check "the doctor's line runs no accounts read and no send" "$(ka $T0 --doctor >/dev/null; sent; test -e "$work/gh-calls" && echo asked || echo none)" "0
none"

echo "what a pass leaves behind"
fresh; SEND_LINGER=20 ka $T0 >/dev/null; ka $((T0 + 1200)) >/dev/null
check "a child the pass left running (a reader past its timeout) holds no lock: the next pass runs" "$(state last_run)" "$((T0 + 1200))"
# Each is ended by its number only while that is still the child, which also shows it ran until here.
ended=""
while read -r pid; do
  [[ $(tr '\0' ' ' <"/proc/$pid/cmdline") == "sleep 20 " ]] && kill "$pid" && ended+=y || ended+=n
done <"$work/lingers"
check "and the child was running all that time" "${ended//y/}${ended:0:1}" "y"

echo "one pass at a time"
fresh; exec 7>"$FLEET_STATE/.keepalive.lock"; flock -n 7
ka $T0 >/dev/null
check "a pass while another holds the lock does nothing" "$(sent) $(state last_run)" "0 "
exec 7>&-

# Not inside a mutant, whose text is changed on purpose: every one would read as killed.
[[ -n ${KEEPALIVE_SH:-} ]] ||
  check "every mutant's text is in the code, once (--mutate)" "$(mutants texts 2>&1; echo "exit $?")" "exit 0"

echo
echo "$pass passed, $fail failed"
(( fail == 0 ))
