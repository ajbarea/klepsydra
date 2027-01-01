#!/usr/bin/env bash
# recover.sh [--dry-run] [--no-orchestrator] (`fleet recover`): bring the
# fleet back after a restart of the machine or the end of its tmux server. Each
# agent in panes.tsv whose session no longer runs (session_alive: not on this
# boot, or its process gone) is launched fresh from its brief, one at a time
# FLEET_STAGGER_S apart, with why it stopped as far as the fleet knows
# (session_stop) and a resume hint: its transcript's last two replies and a
# pointer to its newest IMPL.md. The orchestrator, when his session is gone too,
# is launched from a note naming his state file and holding AJ's messages to him since
# it was last written; with no session of his on record, or one that ended
# cleanly, he starts fresh, so a run always leaves one. A running agent is left alone, so
# a second run does nothing; a pane that still runs a live session gets its row
# repaired, not a second agent. One run at a time (a lock), so AJ and the orchestrator never
# both launch.
# Agents go in the worker cap's priority order; one over its account's
# cap is not launched: it prints "waiting: NAME", keeps its row, and a later
# recover starts it once a slot frees. The orchestrator is no worker.
# A launch whose login expired (launch.sh brief=login-expired: its pane closed,
# its folder marked) is tried once more on the folder picked then, which skips
# the marked one; failing that the agent is NOT STARTED and its row stays.
# "recovered" is said only of an agent whose brief started a turn (#1276), or met a
# usage limit (logged as that: the resume service goes on with it).
# With no turn seen, the agent is NOT STARTED if its session is gone too, and its
# records stay on the old session, so the next recover has its transcript; one
# whose session still stands keeps its pane (its brief may yet start) and prints
# "not recovered: NAME (PANE runs, ...)". Either way, and for every NOT STARTED,
# the exit code is 1.
set -u
FLEET_TARGET=fleet::recover
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
LAUNCH=${LAUNCH:-$here/launch.sh}
STAGGER=${FLEET_STAGGER_S:-60} # launches far apart: a burst of new sessions jams WSL's network
usage="usage: fleet recover [--dry-run] [--no-orchestrator]"
dry=0 orch_too=1
for a in "$@"; do
  case $a in
    --dry-run) dry=1 ;;
    --no-orchestrator) orch_too=0 ;;
    -h | --help) echo "$usage"; exit 0 ;;
    *) fleet_unknown_opt "$a" "$usage" ;;
  esac
done
if (( ! dry )); then
  ! stop_refuses "nothing recovered" || exit 1
  exec 9>"$FLEET_STATE/.recover.lock"
  flock -n 9 || { err "another fleet recover is running"; exit 1; }
  wait_runtime_dir # under the lock, so a second recover is refused at once
fi

# Every session alive before any launch, as "pane<TAB>session<TAB>in-fleet"
# lines: what recover decides from, so a launch never changes who is who.
# In-fleet: on the fleet's tmux server (a file without a socket counts, so a
# live orchestrator is never missed).
live_now=$(live_fleet_sessions)
agents=$(cut -f4 "$REGISTRY" 2>/dev/null | grep .)
# A row whose own session's process started after the running fleet tmux
# server did: a live session in its pane is its successor (a /clear). A row
# from an earlier server (a reboot, or the server closed and started again)
# names a pane id the new server reuses, so a session there is someone else's.
# Both starts are /proc clock ticks since boot (stat field 22), so a WSL clock
# step cannot skew them, and a resumed session carries its new process's start.
# With no server running, no row counts.
this_boot_row() { on_this_server "$1"; } # SID

# The orchestrator is a session the records name: the one whose id is orchestrator.session,
# or the one in orchestrator.pane (a pane id counts only when the record ran on
# this boot, or there is no record yet). A Claude session that runs `fleet
# recover` in the fleet's tmux is the orchestrator unless the records name another live
# one. Any other live fleet session that is no agent's leaves the orchestrator unsure:
# never launched and the records untouched, since a second orchestrator is the
# worst outcome.
orch=$(orchestrator) rec=$(cat "$FLEET_STATE/orchestrator.session" 2>/dev/null)
grep -qxF -- "${rec:-x}" <<<"$agents" && rec="" # a record naming an agent is not the orchestrator's
# Nor is one finished.tsv names (`fleet done`, or a finish the doctor recorded).
fin=${FLEET_FINISHED:-$FLEET_STATE/finished.tsv}
[[ -n $rec ]] && awk -F'\t' -v r="$rec" '$4 == r { f = 1 } END { exit !f }' "$fin" 2>/dev/null && rec=""
heph_pane="" osid="" heph_unsure=0
unreg=$(awk -F'\t' 'NR == FNR { if ($0 != "") a[$0] = 1; next } $3 == 1 && !($2 in a)' <(printf '%s\n' "$agents") <(printf '%s\n' "$live_now"))
# A finished agent's pane stays open with its session (`fleet done`): it
# is no stranger, so it never leaves the orchestrator unsure, in whichever pane it runs now.
# (Only when it has rows: an empty first file would make awk read the second as it.)
if [[ -s $fin ]]; then
  unreg=$(awk -F'\t' 'NR == FNR { if ($4 != "") f[$4] = 1; next } $0 != "" && !($2 in f)' "$fin" <(printf '%s\n' "$unreg"))
fi
# A worker's new session after a /clear sits in its this-boot row's pane: not the orchestrator.
rows=$(while IFS=$'\t' read -r rp _ _ rsid _; do [[ -n $rp ]] && this_boot_row "$rsid" && printf '%s\n' "$rp"; done <"$REGISTRY" 2>/dev/null)
loose=$(awk -F'\t' 'NR == FNR { if ($0 != "") r[$0] = 1; next } $0 != "" && !($1 in r)' <(printf '%s\n' "$rows") <(printf '%s\n' "$unreg"))
onrec=""
[[ -n $rec ]] && onrec=$(awk -F'\t' -v r="$rec" '$2 == r' <<<"$unreg")
if [[ -z $onrec && -n $orch ]] && ! grep -qxF -- "$orch" <<<"$rows" && { [[ -z $rec ]] || this_boot_row "$rec"; }; then
  onrec=$(awk -F'\t' -v o="$orch" '$1 == o' <<<"$unreg")
fi
[[ $(grep -c . <<<"$onrec") == 1 ]] || onrec=""
caller=""
# The caller is the orchestrator only when its pane is no agent's: neither a row's nor a
# finished agent's (whose row `fleet done` took out).
if [[ -n ${CLAUDECODE:-} && -n ${TMUX_PANE:-} && ${TMUX:-} == *"/$FLEET_SOCK,"* ]] && ! grep -qxF -- "$TMUX_PANE" <<<"$rows" &&
  ! finished_here "$TMUX_PANE"; then
  caller=$TMUX_PANE
fi
if [[ -n $onrec ]]; then
  heph_pane=$(cut -f1 <<<"$onrec") osid=$(cut -f2 <<<"$onrec")
elif [[ -n $caller ]]; then
  heph_pane=$caller
  osid=$(awk -F'\t' -v p="$caller" '$1 == p && $3 == 1 { print $2; exit }' <<<"$live_now")
elif [[ -n $loose ]]; then
  heph_unsure=$(grep -c . <<<"$loose")
else
  # Gone: its recorded session (the resume service keeps it), else the newest
  # file naming its pane that is no agent's, for its transcript.
  osid=$rec
  [[ -z $osid && -n $orch ]] && osid=$(while IFS=$'\t' read -r f pane _ _ at _; do
    [[ $pane == "$orch" ]] && printf '%s %s\n' "$at" "${f%.json}"
  done < <(fleet_sessions_tsv) | sort -rn | while read -r _ id; do grep -qxF -- "$id" <<<"$agents" || { printf '%s' "$id"; break; }; done)
fi

# The one session that was alive in PANE before any launch, is not the orchestrator's and
# no other row's: what a row whose own session is gone may be repaired to.
repair_to() { successor_in "$1" "$osid" "$live_now" "$agents"; } # PANE

# Its last two replies, each cut to 500 characters, as quoted lines.
last_replies() { # TRANSCRIPT
  jq -r 'select(.type == "assistant") | [.message.content[]? | select(.type == "text") | .text] | join(" ") | select(length > 0)' "$1" 2>/dev/null |
    tail -2 | cut -c1-500 | sed 's/^/> /'
}

# When the running fleet server started, and what is known of the end of the one before it: read
# before any launch, which starts a server and changes the rows that say who ran.
srv_start=""
if (( ! dry )); then
  srv_start=$(fleet_server_start)
  { read -r was_pid was_start was_boot was_epoch <"$FLEET_STATE/tmux-server"; } 2>/dev/null
  if [[ -n ${was_start:-} && $was_boot == "$(cat "${FLEET_BOOT_ID:-/proc/sys/kernel/random/boot_id}" 2>/dev/null)" && $(proc_start "$was_pid") != "$was_start" ]]; then
    server_crash "$was_pid" "${was_epoch:-0}" "$was_boot"
    server_ended "$was_pid" "$was_start" "$was_boot" "${was_epoch:-0}" "$CRASH_HOW"
  fi
fi

launched=0 failed=0
# Wait out the stagger before every launch but the first.
# Stopped meanwhile (fleet stop --all), it ends here: the rest keep their rows for the next recover.
stagger() {
  (( launched++ )) && sleep "$STAGGER"
  ! stop_refuses "recover ended early" || exit 1
  return 0
}
# The recovered orchestrator comes forward only when recover started the fleet's
# session itself and the window in view is still the one its first launch
# opened: a session already running, or a move since, means AJ is working in
# another agent, and launches never take him away from it.
in_view_pane() { t display-message -p -t "$FLEET_SESSION:" '#{pane_id}' 2>/dev/null; }
cold=1 first_view=""
t has-session -t "$FLEET_SESSION" 2>/dev/null && cold=0
# Whether session SID, just launched in PANE, still runs: by its own file or, before a hook has written
# one, by the command line of the claude in the pane (a server started since hands the same pane ids out again).
stands() { # PANE SID
  local runs
  session_alive "$2" || { [[ -n $2 ]] && runs=$(pane_claude "$1") && [[ $runs == "$2" ]]; }
}
# Whether PANE is still the one launch.sh opened for SID: tmux keeps the command a pane was started with, and that
# one names the session. A crashed pane that the pane-died hook started again shows only its saved screen: it counts.
opened_for() { # PANE SID
  local is
  is=$(t display-message -p -t "$1" '#{pane_id} #{?#{m:#{pane_pid} *,#{@klepsydra_dead}},viewer,-} #{pane_start_command}' 2>/dev/null)
  [[ -n $2 && ( $is == "$1 viewer "* || $is == "$1 - "*"$2"* ) ]]
}
# One launch. Prints "PANE SESSION" once its brief started a turn, or met a usage limit (the resume service
# goes on with it then); "UNSAID PANE SESSION" when no turn was seen and the session stands, "LOST PANE
# SESSION" when it is gone; "LOGIN FOLDER" when its login expired; nothing when no pane opened.
launch() { # NAME TEXTFILE [env...]
  local name=$1 txt=$2 out pane sid brief
  shift 2
  # No stdin and no fd 3: the registry loop reads fd 3, and wt.exe drains
  # whatever it is handed. No fd 9: the launch may start the fleet's
  # tmux server, which would keep the recover lock forever.
  out=$(env "$@" bash "$LAUNCH" "$name" "$txt" </dev/null 3<&- 9>&- 2>/dev/null | head -1)
  if [[ $out == "CAP: "* ]]; then
    printf 'CAP %s' "${out#CAP: }"
    return 0
  fi
  # Another start of the same agent got there first (a hand launch).
  if [[ $out == "launch refused: "*" already "* ]]; then
    printf 'TAKEN %s' "${out#launch refused: }"
    return 0
  fi
  if [[ $out == *" brief=login-expired"* ]]; then
    printf 'LOGIN %s' "$(grep -o 'account=[^ ]*' <<<"$out" | cut -d= -f2)"
    return 0
  fi
  pane=$(grep -o 'pane=%[0-9]*' <<<"$out" | cut -d= -f2) sid=$(grep -o 'session=[^ ]*' <<<"$out" | cut -d= -f2)
  brief=$(grep -o ' brief=[A-Za-z-]*' <<<"$out" | cut -d= -f2)
  if [[ -z $pane ]]; then
    flog ERROR "recovery launch failed" event=fleet.recover.launch_failed name="$name" brief="$txt" result="$out"
    return 0
  fi
  case $brief in
    started) flog INFO "recovered" event=fleet.recover.recovered name="$name" result="$out" ;;
    blocked-by-limit) flog WARN "relaunched with its brief, at a usage limit: the resume service goes on with it" event=fleet.recover.at_limit name="$name" result="$out" ;;
    *) # NOT-DELIVERED, or a word this script does not know: never called recovered.
      if stands "$pane" "$sid"; then
        flog ERROR "not recovered: its session runs, but its brief started no turn" event=fleet.recover.brief_not_delivered name="$name" brief="$txt" result="$out" session_gone=no
        printf 'UNSAID '
      else
        # Its pane may stay open on the crash, or still be starting its claude: closed, so that none comes up
        # later with no record naming it. Never one that runs another session, or that this launch did not open.
        DEAD_WHY=""
        pane_dead_why "$pane" >/dev/null || :
        if opened_for "$pane" "$sid" && ! pane_claude "$pane" >/dev/null && [[ -z $(running_sessions "$pane") ]]; then
          DEAD_WHY=${DEAD_WHY:-its pane had not started its claude yet, and was closed}
          kill_pane_reaped "$pane" || flog WARN "the lost session's pane would not close" event=fleet.recover.pane_not_closed name="$name" pane="$pane"
        fi
        flog ERROR "not recovered: its brief was not delivered and its session is gone" event=fleet.recover.brief_not_delivered name="$name" brief="$txt" result="$out" session_gone=yes dead="${DEAD_WHY:-its pane is gone or runs something else}"
        printf 'LOST '
      fi ;;
  esac
  printf '%s %s' "$pane" "$sid"
}

lost=0
# The registry comes in on fd 3, so nothing in the loop can read its rows away.
while IFS=$'\t' read -r -u 3 p name brief sid _; do
  [[ -n $p && -n $name && -n $brief ]] || continue
  # The row's finish and unpause records follow its session's own file.
  (( dry )) || forget_resumed "$sid" "$name"
  if session_alive "$sid"; then
    echo "running: $name ($p)"
    continue
  fi
  # The pane still runs a live session the row does not name (a /clear whose
  # new id was never recorded): repair the row, never start a second agent.
  if this_boot_row "$sid" && now=$(repair_to "$p") && [[ -n $now ]]; then
    echo "running: $name ($p, now session $now)"
    if (( !dry )); then
      if set_session "$p" "$sid" "$now"; then
        flog INFO "registry repaired" event=fleet.registry.repaired pane="$p" name="$name" session="$now"
      else
        flog INFO "registry already names another session for the row; left as it is" event=fleet.registry.row_kept pane="$p" name="$name" session="$now"
      fi
    fi
    continue
  fi
  # It ended cleanly before the shutdown: its work is done, not lost.
  # An unpaused agent is launched again, whatever its old session's end said.
  was_paused=0
  unpaused "$sid" && was_paused=1
  if (( ! was_paused )) && session_finished "$sid"; then
    echo "finished: $name ($p): not relaunched (fleet doctor --prune drops its row)"
    (( dry )) || with_registry record_finished "$(awk -F'\t' -v p="$p" -v s="$sid" '$1 == p && $4 == s { print; exit }' "$REGISTRY")"
    continue
  fi
  if [[ ! -r $brief ]]; then
    echo "not recovered: $name (brief $brief is gone)"
    flog ERROR "recovery skipped: brief missing" event=fleet.recover.brief_missing name="$name" brief="$brief"
    continue
  fi
  lost=$((lost + 1))
  tp=$(transcript "$sid")
  replies="" impl=""
  # A dry run prints no replies, so it never reads a whole transcript for them.
  [[ -n $tp ]] && { (( dry )) || replies=$(last_replies "$tp"); } && impl=$(newest_impl "$tp")
  if (( dry )); then
    # Each against who runs now: the dry run starts no one.
    cap_to=$(cap_best_account "$(date +%s)" "$name")
    if cap_check "$cap_to" "$name"; then
      echo "would recover: $name (session ${sid:-unknown}, transcript ${tp:-none}, IMPL.md ${impl:-none})"
    else
      echo "would wait: $name ($(cap_said "$cap_to"))"
    fi
    continue
  fi
  # Over the cap: no brief written, no launch, so no stagger either.
  cap_said="" cap_to=$(cap_best_account "$(date +%s)" "$name")
  cap_check "$cap_to" "$name" || cap_said=$(cap_said "$cap_to")
  # The pick is a marked folder only when no logged-in folder is left: no brief, no launch.
  marked=""
  [[ -z $cap_said ]] && login_expired "$cap_to" && marked=$cap_to
  txt="$FLEET_STATE/fresh-$name-$(date +%Y%m%d-%H%M)-recover.src"
  session_stop "$sid" "$srv_start"
  why=$STOP_WHY facts=$STOP_FACTS cut=""
  (( was_paused )) && why="was set aside with fleet pause and is now back" facts=""
  [[ -n $cap_said$marked ]] || {
    fresh_preamble "$why" &&
      { [[ -z $facts ]] || printf '\n\n%s If your own work started or ended tmux servers, look at that before you start it again.' "$facts"; } &&
      printf '\n\nWhere it was, its last replies:\n%s\n' "${replies:-> (no transcript found)}" &&
      { [[ -z $impl ]] || printf '\nIts newest IMPL.md: %s\n' "$impl"; } &&
      printf '\n' && cat "$brief"
  } >"$txt" || cut=1
  got="" was_on=$(awk -F'\t' -v p="$p" -v s="$sid" '$1 == p && $4 == s { print $6; exit }' "$REGISTRY")
  if [[ -n $cut ]]; then flog ERROR "recovery not launched: the brief could not be written whole" event=fleet.recover.brief_not_written name="$name" brief="$txt"
  elif [[ -n $cap_said ]]; then got="CAP $cap_said"
  elif [[ -n $marked ]]; then got="LOGIN $marked"
  else
    stagger
    # On the folder the check found a slot on: one decision, not two.
    got=$(launch "$name" "$txt" FLEET_ACCOUNT="$cap_to")
    if [[ $got == "LOGIN "* ]] && again=$(cap_best_account "$(date +%s)" "$name") && [[ -n $again ]] && ! login_expired "$again"; then
      if cap_check "$again" "$name"; then
        flog WARN "recovery tries another config folder: the login expired" event=fleet.recover.folder_changed name="$name" from="${got#LOGIN }" to="$again"
        stagger
        got=$(launch "$name" "$txt" FLEET_ACCOUNT="$again")
      else
        got="CAP $(cap_said "$again")"
      fi
    fi
  fi
  if [[ $got == "LOGIN "* ]]; then
    failed=$((failed + 1))
    echo "recovered: $name -> NOT STARTED (the login on ${got#LOGIN } expired: $(login_cmd "${got#LOGIN }"))"
    if [[ -n $marked ]]; then
      flog INFO "recovery not launched: the login expired on every logged-in config folder" event=fleet.recover.login_expired name="$name" account="$marked"
    else
      flog ERROR "recovery launch failed: the login expired" event=fleet.recover.login_expired name="$name" account="${got#LOGIN }" brief="$txt"
    fi
    continue
  fi
  if [[ $got == "CAP "* ]]; then
    echo "waiting: $name (${got#CAP }); a later fleet recover starts it when a slot frees"
    flog WARN "recovery waits its turn under the worker cap" event=fleet.recover.waiting name="$name" said="${got#CAP }"
    continue
  fi
  if [[ $got == "TAKEN "* ]]; then
    echo "not recovered: ${got#TAKEN }"
    flog WARN "recovery not needed: the agent was started meanwhile" event=fleet.recover.not_needed name="$name" said="${got#TAKEN }"
    continue
  fi
  if [[ $got == "LOST "* ]]; then
    failed=$((failed + 1))
    echo "recovered: $name -> NOT STARTED (its brief was not delivered, and its session is gone)"
    # The launch moved the row to that session: back on the one with the transcript.
    lost_pane=${got#LOST } lost_pane=${lost_pane%% *}
    with_registry set_pane "$lost_pane" "$p" "$sid" "$was_on" "$name" ||
      flog ERROR "the row could not be put back on the old session; the next recover has no transcript for it" event=fleet.registry.row_not_restored pane="$p" new_pane="$lost_pane" name="$name"
    continue
  fi
  unsaid=""
  [[ $got == "UNSAID "* ]] && unsaid=1 got=${got#UNSAID }
  new=${got%% *}
  (( cold )) && [[ -z $first_view ]] && first_view=$(in_view_pane)
  if [[ -n $unsaid ]]; then
    failed=$((failed + 1))
    echo "not recovered: $name ($new runs, but its brief has started no turn)"
  else
    [[ -n $new ]] || failed=$((failed + 1))
    echo "recovered: $name -> ${new:-NOT STARTED}"
  fi
  # The unpause is done once panes.tsv names the new session for the agent
  # (a launch that could not update the row leaves it to be recovered again).
  if (( was_paused )) && [[ -n $new && $got == *" "?* ]] &&
    awk -F'\t' -v n="$name" -v s="${got#* }" '$2 "" == n "" && $4 == s { f = 1 } END { exit !f }' "$REGISTRY" 2>/dev/null; then
    with_registry drop_unpaused "$sid" || flog WARN "recover: could not clear the unpause record" event=fleet.registry.unpause_not_dropped name="$name" session="$sid"
  fi
  (( cold )) || ! on_this_server "$sid" || pane_moved "$p" "$new" # its old number means the new one
done 3< <(cap_ranks; i=0; [[ -r $REGISTRY ]] && while IFS= read -r row; do
  IFS=$'\t' read -r _ rname _ <<<"$row"
  printf '%s\t%s\t%s\n' "$(cap_rank "$rname")" "$((i++))" "$row"
done <"$REGISTRY" | sort -n -k1,1 -k2,2 | cut -f3-)

# The orchestrator, by what was alive before the launches.
if (( orch_too && heph_unsure )); then
  echo "not recovered: orchestrator ($heph_unsure live sessions in the fleet belong to no agent and none is on record as the orchestrator; write its pane to orchestrator.pane)"
  flog WARN "orchestrator not relaunched: which session is the orchestrator is unclear" event=fleet.recover.orchestrator_unclear candidates="$heph_unsure"
elif (( orch_too )) && [[ -n $heph_pane ]]; then
  echo "running: orchestrator ($heph_pane)"
  if (( ! dry )) && [[ $heph_pane != "$orch" || -n $osid && $osid != "$(cat "$FLEET_STATE/orchestrator.session" 2>/dev/null)" ]]; then
    orch_rec_here && pane_moved "$orch" "$heph_pane"
    printf '%s\n' "$heph_pane" >"$FLEET_STATE/orchestrator.pane"
    [[ -n $osid ]] && printf '%s\n' "$osid" >"$FLEET_STATE/orchestrator.session"
    flog INFO "orchestrator record follows the live session" event=fleet.orchestrator.recorded pane="$heph_pane" session="$osid"
  fi
elif (( orch_too )) && [[ -n $osid ]] && session_alive "$osid" &&
  ! awk -F'\t' -v s="$osid" '$2 == s && $3 == 1 { f = 1 } END { exit !f }' <<<"$live_now"; then
  # Alive, but not where the fleet's tmux shows him (another server, or no
  # pane): he runs, so a second orchestrator is never started. A session live
  # in the fleet's tmux is another's (a worker's /clear in a reused pane id).
  echo "running: orchestrator (session $osid, outside the fleet's tmux)"
elif (( orch_too && ! dry )) && orch_runs; then
  # His session file is not there (no hook has written it yet, or the wall's Clear dropped it), but his pane runs
  # him: launch.sh refuses a second worker by its pane, never a second orchestrator. A dry run still says what the
  # files say: keepalive reads it, and asks orch_runs itself.
  echo "running: orchestrator ($(orchestrator), with no session file)"
  flog WARN "orchestrator not relaunched: he runs with no session file" event=fleet.recover.orchestrator_unfiled pane="$(orchestrator)" session="$RUN_SID"
elif (( orch_too )); then
    # No orchestrator runs, so recover always leaves one: one cut off with work
    # on record is recovered; with no session on record, or one that ended
    # cleanly, he starts fresh.
    fresh=""
    if [[ -z $orch$osid ]] || { [[ -n $osid ]] && session_finished "$osid"; }; then fresh=1; fi
    lost=$((lost + 1))
    if (( dry )); then
      if [[ -n $fresh ]]; then echo "would start: orchestrator (a new session)"
      else
        mapfile -t files < <(orch_files)
        echo "would recover: orchestrator (session ${osid:-unknown}, $(heph_asks "$osid" "${files[@]}" | grep -c .) messages since $(orch_file_name))"
      fi
    else
      heph_on=$(as_heph best_account "$(date +%s)")
      heph_on=${heph_on:-$FLEET_DEFAULT_CONFIG}
      # A marked pick: no logged-in folder is left, so no note and no launch.
      heph_marked="" new="" cut=""
      login_expired "$heph_on" && heph_marked=$heph_on
      txt="$FLEET_STATE/orchestrator-recover-$(date +%Y%m%d-%H%M).md"
      # shellcheck disable=SC2016 # `fleet recover` is a command named in the text
      if [[ -n $heph_marked ]]; then
        new="LOGIN $heph_marked"
      elif [[ -n $fresh ]]; then
        heph_note "is you, in a new session" "$osid" '`fleet recover` found no orchestrator to bring back and relaunched the agents in panes.tsv.' fresh >"$txt" || cut=1
      else
        session_stop "$osid" "$srv_start"
        heph_note "$STOP_WHY" "$osid" '`fleet recover` has relaunched the agents in panes.tsv.'"${STOP_FACTS:+ $STOP_FACTS Find out what ended it before the same work starts again.}" >"$txt" || cut=1
      fi
      if [[ -n $cut ]]; then
        flog ERROR "recovery not launched: the note could not be written whole" event=fleet.recover.brief_not_written name=orchestrator brief="$txt"
      elif [[ -z $heph_marked ]]; then
        stagger
        new=$(launch "$FLEET_ORCH_NAME" "$txt" FLEET_SETTINGS= FLEET_ACCOUNT="$heph_on")
      fi
      if [[ -z $heph_marked && $new == "LOGIN "* ]] && again=$(as_heph best_account "$(date +%s)") && [[ -n $again ]] && ! login_expired "$again"; then
        flog WARN "recovery tries another config folder: the login expired" event=fleet.recover.folder_changed name=orchestrator from="${new#LOGIN }" to="$again"
        stagger
        heph_on=$again
        new=$(launch "$FLEET_ORCH_NAME" "$txt" FLEET_SETTINGS= FLEET_ACCOUNT="$heph_on")
      fi
      unsaid=""
      [[ $new == "UNSAID "* ]] && unsaid=1 new=${new#UNSAID }
      [[ -z $new || -n $unsaid || $new == "LOGIN "* || $new == "LOST "* ]] && failed=$((failed + 1))
      if [[ -n $heph_marked ]]; then
        flog INFO "recovery not launched: the login expired on every logged-in config folder" event=fleet.recover.login_expired name=orchestrator account="$heph_marked"
        echo "recovered: orchestrator -> NOT STARTED (the login on $heph_marked expired: $(login_cmd "$heph_marked"))"
      elif [[ $new == "LOGIN "* ]]; then
        flog ERROR "recovery launch failed: the login expired" event=fleet.recover.login_expired name=orchestrator account="${new#LOGIN }" brief="$txt"
        echo "recovered: orchestrator -> NOT STARTED (the login on ${new#LOGIN } expired: $(login_cmd "${new#LOGIN }"))"
      elif [[ $new == "LOST "* ]]; then
        # His records stay on the session that worked: its transcript has AJ's messages for the next try.
        echo "recovered: orchestrator -> NOT STARTED (his brief was not delivered, and his session is gone)"
      elif [[ -n $new ]]; then
        (( cold )) || { orch_rec_here && pane_moved "$orch" "${new%% *}"; } # its old number means the new one
        printf '%s\n' "${new%% *}" >"$FLEET_STATE/orchestrator.pane"
        # A client still on the lost orchestrator's pane follows him: only on
        # a server that kept its pane ids (not cold), and only off a pane that is no
        # agent's row and runs no live session, since a stale record may name a
        # worker AJ is watching.
        if (( ! cold )) && [[ $orch =~ ^%[0-9]+$ ]] &&
          ! awk -F'\t' -v o="$orch" '$1 == o { f = 1 } END { exit !f }' "$REGISTRY" 2>/dev/null &&
          ! awk -F'\t' -v o="$orch" '$1 == o && $3 == 1 { f = 1 } END { exit !f }' <<<"$live_now"; then
          view_follow "$orch" "${new%% *}" "fleet recover" >/dev/null
        fi
        # The session crons the lost one held join fleet schedule before his records move on.
        [[ -n $osid ]] && orch_crons_import "$osid" "${new%% *}"
        [[ $new == *" "?* ]] && printf '%s\n' "${new#* }" >"$FLEET_STATE/orchestrator.session"
        printf '%s\n' "$heph_on" >"$FLEET_STATE/orchestrator.config"
        if (( cold )) && [[ -n $first_view && $(in_view_pane) == "$first_view" ]]; then
          t select-window -t "${new%% *}" 2>/dev/null # he opened behind (#216)
        fi
        if [[ -n $unsaid ]]; then echo "not recovered: orchestrator (${new%% *} runs, but his brief has started no turn)"
        elif [[ -n $fresh ]]; then echo "started: orchestrator -> ${new%% *}"
        else echo "recovered: orchestrator -> ${new%% *}"; fi
      else
        echo "recovered: orchestrator -> NOT STARTED"
      fi
    fi
fi
(( lost )) || echo "nothing to recover"
flog INFO "recover ran" event=fleet.recover.ran lost="$lost" failed="$failed" dry="$dry"
(( ! failed ))
