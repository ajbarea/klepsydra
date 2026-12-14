#!/usr/bin/env bash
# The worker cap (#693): at most a set number of Claude workers run on each
# account (config folder) at once. Every path that starts a worker, or turns a
# waiting one into a running one, decides here and nowhere else: launch.sh
# (hand launches, fleet recover, the resume service's fresh sessions and moves,
# relaunch-fresh), the resume service before it resumes a pane parked at a
# limit, fresh-now and fleet send before they wake a parked pane. One lock
# serialises the decisions. Sourced by lib.sh, never run.
#
# A worker is a panes.tsv row whose session runs (row_state), on the row's
# config folder (column 6, else the default); the orchestrator is none, nor is
# a session another engine runs. It is waiting, not running, while the resume
# service has it parked at a usage limit (cap/parked/PANE names its session),
# and starting while a launch holds a reservation for it (cap/res/, with the
# launch's pid and start time, so a launch that died frees its slot).
#
# cap.conf, one setting a line, # starts a comment:
#   max FOLDER N   the cap on config folder FOLDER (~ allowed), 0 to 99
#   max * N        the cap on every folder no line names
#   order NAME     the next agent in priority order, highest first; agents no
#                  line names follow in panes.tsv order, then new names
# Precedence: a folder's own max line (the last), then max *, then
# FLEET_MAX_WORKERS, then 2.

CAP_CONF=${FLEET_CAP_CONF:-$FLEET_STATE/cap.conf}
CAP_DIR=${FLEET_CAP_DIR:-$FLEET_STATE/cap}
CAP_DEFAULT=2
CAP_RES_MAX_S=${FLEET_CAP_RES_MAX_S:-1800} # a reservation older than this is stale, its owner alive or not

# FOLDER as panes.tsv and FLEET_ACCOUNTS write it: ~ read as the home folder, no trailing slash.
cap_folder() { # FOLDER
  local d=$1
  # shellcheck disable=SC2088 # a literal ~ as cap.conf writes it
  [[ $d == "~" || $d == "~/"* ]] && d=$HOME${d#\~}
  nodir "$d"
}

# cap.conf's settings, one per line: "max<TAB>FOLDER<TAB>N" (FOLDER "*" for
# every folder), "order<TAB>NAME", or "bad<TAB>LINE-NUMBER<TAB>TEXT".
cap_conf() {
  local line n=0 k a b extra
  [[ -r $CAP_CONF ]] || return 0
  while IFS= read -r line || [[ -n $line ]]; do
    n=$((n + 1))
    line=${line%$'\r'} # saved on Windows
    line=${line%%#*}
    k="" a="" b="" extra=""
    read -r k a b extra <<<"$line"
    [[ -z $k ]] && continue
    case $k in
      max)
        if [[ -n $a && $b =~ ^(0|[1-9][0-9]?)$ && -z $extra ]]; then
          [[ $a == '*' ]] || a=$(cap_folder "$a")
          printf 'max\t%s\t%s\n' "$a" "$b"
          continue
        fi ;;
      order)
        if [[ -n $a && -z $b ]]; then printf 'order\t%s\n' "$a"; continue; fi ;;
    esac
    printf 'bad\t%s\t%s\n' "$n" "$(printf '%s' "$line" | tr -d '\t')"
  done <"$CAP_CONF"
}

# The cap on config folder FOLDER (see the precedence above).
cap_max() { # FOLDER
  local d k f v mine="" star=""
  d=$(cap_folder "$1")
  while IFS=$'\t' read -r k f v; do
    [[ $k == max ]] || continue
    [[ $f == "$d" ]] && mine=$v
    [[ $f == '*' ]] && star=$v
  done < <(cap_conf)
  if [[ -n $mine ]]; then printf '%s' "$mine"
  elif [[ -n $star ]]; then printf '%s' "$star"
  elif [[ ${FLEET_MAX_WORKERS:-} =~ ^(0|[1-9][0-9]?)$ ]]; then printf '%s' "$FLEET_MAX_WORKERS"
  else printf '%s' "$CAP_DEFAULT"; fi
}

# Each agent's place in priority order, in CAP_RANK (lower goes first): its
# order line's, else 10000 plus its panes.tsv line; a name in neither is 99999.
declare -gA CAP_RANK=()
cap_ranks() {
  local k a i=0 name
  CAP_RANK=()
  while IFS=$'\t' read -r k a _; do
    [[ $k == order && -z ${CAP_RANK[$a]:-} ]] && CAP_RANK[$a]=$((i++))
  done < <(cap_conf)
  i=10000
  [[ -r $REGISTRY ]] || return 0
  while IFS=$'\t' read -r _ name _; do
    [[ -n $name && -z ${CAP_RANK[$name]:-} ]] && CAP_RANK[$name]=$i
    i=$((i + 1))
  done <"$REGISTRY"
  return 0
}
cap_rank() { if [[ -n $1 ]]; then printf "%s" "${CAP_RANK[$1]:-99999}"; else printf 99999; fi; } # NAME

# The parked mark of PANE: "SID<TAB>DUE" when the resume service parked it at
# a limit (its session, and when the limit's reset makes it due).
cap_mark() { printf '%s/parked/%s' "$CAP_DIR" "${1#%}"; } # PANE
cap_park() { # PANE SID DUE
  local f tmp
  [[ $1 =~ ^%[0-9]+$ && $2 =~ ^[0-9a-f-]{36}$ && $3 =~ ^[0-9]+$ ]] || return 1
  f=$(cap_mark "$1")
  # Touched each pass it is still parked, so a turn since the last one shows.
  [[ $(cat "$f" 2>/dev/null) == "$2"$'\t'"$3" ]] && { touch -- "$f"; return 0; }
  mkdir -p -- "$CAP_DIR/parked"
  tmp=$(mktemp "$f.XXXXXX") || return 1
  printf '%s\t%s\n' "$2" "$3" >"$tmp" && mv -f -- "$tmp" "$f"
}
cap_unpark() { [[ $1 =~ ^%[0-9]+$ ]] && rm -f -- "$(cap_mark "$1")"; return 0; } # PANE
# Whether PANE is parked for session SID; sets CAP_DUE to its due time.
cap_parked() { # PANE SID
  local s d
  CAP_DUE=0
  [[ $1 =~ ^%[0-9]+$ ]] || return 1
  IFS=$'\t' read -r s d 2>/dev/null <"$(cap_mark "$1")" || return 1
  [[ -n $2 && $s == "$2" && $d =~ ^[0-9]+$ ]] || return 1
  CAP_DUE=$d
}

# A reservation: one file per agent name, "FOLDER<TAB>PID<TAB>START<TAB>SINCE<TAB>NAME".
cap_res_file() { printf '%s/res/%s' "$CAP_DIR" "$(printf '%s' "$1" | sha1sum | cut -c1-16)"; } # NAME
cap_release() { # NAME [PID]: only PID's reservation when PID is given
  local f pid
  f=$(cap_res_file "$1")
  [[ -f $f ]] || return 0
  if [[ -n ${2:-} ]]; then
    IFS=$'\t' read -r _ pid _ <"$f" 2>/dev/null
    [[ $pid == "$2" ]] || return 0
  fi
  rm -f -- "$f"
}
cap_write_res() { # FOLDER NAME PID
  local f tmp start
  # Owners are real processes, whatever stand-in /proc FLEET_PROC names.
  start=$(FLEET_PROC=/proc proc_start "$3") || return 1
  f=$(cap_res_file "$2")
  mkdir -p -- "$CAP_DIR/res"
  tmp=$(mktemp "$f.XXXXXX") || return 1
  printf '%s\t%s\t%s\t%s\t%s\n' "$(cap_folder "$1")" "$3" "$start" "$(date +%s)" "${2//[$'\t\n']/ }" >"$tmp" && mv -f -- "$tmp" "$f"
}
# The live reservations, "FOLDER<TAB>NAME" each. With "prune" (only under
# the cap's lock, so no new reservation that replaced a dead one is lost)
# stale ones are removed.
cap_reservations() { # [prune]
  local f d pid start since name now
  now=$(date +%s)
  for f in "$CAP_DIR"/res/*; do
    [[ -f $f && ${f##*/} != *.* ]] || continue # a temp file (NAME.XXXXXX) is half written
    IFS=$'\t' read -r d pid start since name 2>/dev/null <"$f" || { [[ ${1:-} == prune ]] && rm -f -- "$f"; continue; }
    if [[ $pid =~ ^[0-9]+$ && $since =~ ^[0-9]+$ ]] && (( now - since < CAP_RES_MAX_S )) && [[ $(FLEET_PROC=/proc proc_start "$pid") == "$start" ]]; then
      printf '%s\t%s\n' "$d" "$name"
    elif [[ ${1:-} == prune ]]; then
      rm -f -- "$f"
    fi
  done
}

# Every worker on config folder FOLDER: "PANE<TAB>NAME<TAB>SID<TAB>STATE<TAB>DUE<TAB>FROM"
# (STATE running or waiting; FROM row or loose), in panes.tsv order, then the
# live sessions launch.sh started that no row names (a launch that could not
# register its row, or the old session of a row since repointed), which run.
# A row whose session file is gone (the wall's Clear, an unreadable /mnt/c)
# still runs while its pane's Claude Code names its session. A parked worker
# is waiting while no turn ran since its mark (the service touches the mark
# each pass it stays parked). One with background work out could wake itself
# when that work ends after its reset; it still queues by priority like any
# other (the queue's head goes first), and a self-wake shows as over the cap
# in the doctor (#706 makes the broker hold it).
cap_rows() { # FOLDER
  local d p name sid acct osid="" eng st at f id regs fin=${FLEET_FINISHED:-$FLEET_STATE/finished.tsv}
  local sock orch ended mt live
  local -A row_at=() # PANE -> NAME of each row counted, so its /clear successor is not counted again
  d=$(cap_folder "$1")
  { read -r osid <"$FLEET_STATE/orchestrator.session"; } 2>/dev/null
  if [[ -r $REGISTRY ]]; then
    while IFS=$'\t' read -r -u 4 p name _ sid _ acct; do
      [[ -n $p && -n $name ]] || continue
      [[ $name == "$FLEET_ORCH_NAME" || ( -n $sid && $sid == "$osid" ) ]] && continue
      [[ $(cap_folder "${acct:-$FLEET_DEFAULT_CONFIG}") == "$d" ]] || continue
      f=$KLEPSYDRA_DIR/fleet/$sid.json
      if [[ $(row_state "$p" "$sid") != running ]]; then
        [[ ! -e $f && $sid =~ $UUID_RE && $(pane_claude "$p") == "$sid" ]] || continue
        row_at[$p]=$name
        printf '%s\t%s\t%s\trunning\t0\trow\n' "$p" "$name" "$sid"
        continue
      fi
      row_at[$p]=$name
      # The session that runs: the row's, or its successor's after a /clear the
      # row has not followed yet. The mark names the row's session (as the
      # resume service writes it); the turn it is weighed against is this one's.
      live=$sid
      session_alive "$sid" || live=$(row_successor "$p" "$sid") || live=$sid
      eng="" st="" at=0
      IFS=$'\t' read -r eng st at < <(jq -r '[.engine // "claude", .state // "", (.state_at // 0 | floor)] | @tsv' "$KLEPSYDRA_DIR/fleet/$live.json" 2>/dev/null)
      [[ -z $eng || $eng == claude ]] || continue
      if cap_parked "$p" "$sid"; then
        mt=$(stat -c %Y -- "$(cap_mark "$p")" 2>/dev/null || echo 0)
        if (( ${at:-0} <= mt )); then
          printf '%s\t%s\t%s\twaiting\t%s\trow\n' "$p" "$name" "$sid" "$CAP_DUE"
          continue
        fi
      fi
      printf '%s\t%s\t%s\trunning\t0\trow\n' "$p" "$name" "$sid"
    done 4<"$REGISTRY"
  fi
  id=$(account_id_of "$d") || return 0
  regs=$(cut -f4 "$REGISTRY" "$fin" 2>/dev/null)
  while IFS=$'\t' read -r f p sock name acct orch eng ended; do
    sid=${f%.json}
    [[ $ended == 0 && $orch != true && $name != "?" && $name != "$FLEET_ORCH_NAME" && $acct == "$id" ]] || continue
    # launch.sh always starts one in a pane; one with none is a claude a
    # session ran from its own shell (claude -p), which inherits the name.
    [[ $p == %* ]] || continue
    # A row's own pane: its session after a /clear, already counted with the row.
    [[ ${row_at[$p]:-} == "$name" ]] && continue
    [[ $eng == "?" || $eng == claude ]] || continue
    [[ $sock == "?" || $sock == */"$FLEET_SOCK" ]] || continue
    [[ -n $osid && $sid == "$osid" ]] && continue
    grep -qxF -- "$sid" <<<"$regs" && continue
    session_alive "$sid" || continue
    printf '%s\t%s\t%s\trunning\t0\tloose\n' "$p" "$name" "$sid"
  done < <(fleet_rows "$KLEPSYDRA_DIR/fleet" '[(.tmux.pane | or_q), (.tmux.socket | or_q), (.fleet_name | or_q), (.account.id | or_q), (.orchestrator == true | tostring), (.engine | or_q), (if .ended == null then 0 else 1 end)]')
}

# Whether one more worker NAME may run on FOLDER now. PANE, when given, is the
# pane NAME runs in now: a running one there is replaced, which adds nothing.
# Counted against the cap: every other running worker on FOLDER, every other
# agent's live reservation for it, and every waiting worker on it whose turn
# has come (due) and who comes before NAME in priority order, so a reset
# starts the queue from its head. Sets CAP_N (that count), CAP_MAX, CAP_WHO
# (who counted, as "name (pane)", comma-separated) and CAP_WAITING (the other
# waiting workers on FOLDER). An empty NAME only looks (the doctor): no one is
# waiting ahead of it, so CAP_N is who runs and who is starting.
cap_check() { # FOLDER NAME [PANE]
  local d=$1 name=$2 pane=${3:-} p n s st due mine now r
  local -A counted=()
  CAP_N=0 CAP_WHO="" CAP_WAITING="" CAP_REPLACES=0
  d=$(cap_folder "$d")
  CAP_MAX=$(cap_max "$d")
  [[ $name == "$FLEET_ORCH_NAME" ]] && return 0
  # Who runs is unknown while the session folder cannot be read (/mnt/c gone),
  # or is missing with rows on record, or a row's session file cannot be read:
  # no start then, rather than count nobody.
  local fd=$KLEPSYDRA_DIR/fleet rsid
  if { [[ -e $fd ]] || [[ -s $REGISTRY ]]; } && ! [[ -d $fd && -r $fd && -x $fd ]]; then
    CAP_N='?' CAP_WHO="the session folder $(tilde "$fd") cannot be read, so who runs is unknown"
    return 1
  fi
  if [[ -r $REGISTRY ]]; then
    local rname racct
    while IFS=$'\t' read -r _ rname _ rsid _ racct; do
      [[ $rname != "$FLEET_ORCH_NAME" && $(cap_folder "${racct:-$FLEET_DEFAULT_CONFIG}") == "$d" ]] || continue
      [[ $rsid =~ $UUID_RE && -e $fd/$rsid.json && ! -r $fd/$rsid.json ]] || continue
      CAP_N='?' CAP_WHO="a session file in $(tilde "$fd") cannot be read, so who runs is unknown"
      return 1
    done <"$REGISTRY"
  fi
  cap_ranks
  mine=$(cap_rank "$name")
  now=${FLEET_NOW:-$(date +%s)}
  while IFS=$'\t' read -r p n s st due _; do
    if [[ $n == "$name" ]]; then
      [[ -n $pane && $p == "$pane" && $st == running ]] && CAP_REPLACES=1
      continue
    fi
    if [[ $st == running ]]; then
      counted[$n]=1
      CAP_N=$((CAP_N + 1)) CAP_WHO+="${CAP_WHO:+, }$n ($p)"
    elif [[ -n $name ]] && (( due <= now )) && (( $(cap_rank "$n") < mine )); then
      counted[$n]=1
      CAP_N=$((CAP_N + 1)) CAP_WHO+="${CAP_WHO:+, }$n ($p, waiting ahead)"
    else
      CAP_WAITING+="${CAP_WAITING:+, }$n ($p)"
    fi
  done < <(cap_rows "$d")
  while IFS=$'\t' read -r r n; do
    # One already counted here (running, or waiting ahead) is that worker's
    # fresh session or move starting: counted once.
    [[ $r == "$d" && $n != "$name" && -z ${counted[$n]:-} ]] || continue
    CAP_N=$((CAP_N + 1)) CAP_WHO+="${CAP_WHO:+, }$n (starting)"
  done < <(cap_reservations)
  (( CAP_REPLACES )) && return 0
  (( CAP_N < CAP_MAX ))
}

# The account's name for FOLDER, as the gauge shows it, else the folder.
cap_label() { # FOLDER
  local id
  if id=$(account_id_of "$1") && [[ -n $id ]]; then account_label "$id"; else tilde "$1"; fi
}
# The last cap_check's verdict in words, for refusals and logs.
cap_said() { # FOLDER
  printf '%s runs %s of its cap of %s workers%s' "$(cap_label "$1")" "$CAP_N" "$CAP_MAX" "${CAP_WHO:+: $CAP_WHO}"
}

# The decisions that change state run under one lock, so two launches never
# both take the last slot.
cap_locked() { # CMD ARGS...
  local fd rc
  mkdir -p -- "$CAP_DIR"
  exec {fd}>>"$FLEET_STATE/.cap.lock"
  if ! flock -w "${FLEET_CAP_LOCK_WAIT:-30}" "$fd"; then
    exec {fd}>&-
    CAP_N='?' CAP_MAX='?' CAP_WHO="the cap's lock was held for ${FLEET_CAP_LOCK_WAIT:-30} s"
    return 1
  fi
  "$@"
  rc=$?
  exec {fd}>&-
  return "$rc"
}

# Whether PID is this process or one of its parents (the resume service that
# reserved a slot for the launch it then runs).
cap_mine() { # PID
  local p=$$ ppid _k
  while [[ $p =~ ^[0-9]+$ ]] && (( p > 1 )); do
    [[ $p == "$1" ]] && return 0
    ppid=""
    while read -r _k ppid; do [[ $_k == PPid: ]] && break; ppid=""; done 2>/dev/null </proc/"$p"/status
    p=$ppid
  done
  return 1
}
# Whether NAME already runs (in a pane other than PANE) or is being started
# by another process; sets CAP_WHY (running or starting) and CAP_WHERE.
cap_taken() { # NAME [PANE]
  local dir p n f d pid start since nm from
  for dir in $FLEET_ACCOUNTS; do
    while IFS=$'\t' read -r p n _ _ _ from; do
      [[ $n == "$1" && $p != "${2:-}" ]] || continue
      # A replacement of the row's own pane goes on beside an old session left
      # running (a retire that failed): that one is counted, not a bar.
      [[ -n ${2:-} && $from == loose ]] && continue
      CAP_WHY=running CAP_WHERE=$p
      return 0
    done < <(cap_rows "$dir")
  done
  f=$(cap_res_file "$1")
  if IFS=$'\t' read -r d pid start since nm 2>/dev/null <"$f" && [[ $nm == "$1" ]] &&
    cap_reservations | grep -qxF -- "$d"$'\t'"$1" && ! cap_mine "$pid"; then
    CAP_WHY=starting CAP_WHERE=$pid
    return 0
  fi
  return 1
}
# Admit NAME onto FOLDER for process PID (a launch, or the resume service
# before it starts a move): on yes, a reservation counts it until PID exits.
# FORCE 1 admits over the cap (the verdict is still worked out, for the log);
# a NAME already running or starting is refused either way. CAP_WHY says why:
# running, starting or full.
_cap_reserve() { # FOLDER NAME PID [PANE] [FORCE]
  local ok=0
  cap_reservations prune >/dev/null
  # shellcheck disable=SC2034 # read by launch.sh
  CAP_WHY="" CAP_WHERE=""
  if [[ $2 != "$FLEET_ORCH_NAME" ]] && cap_taken "$2" "${4:-}"; then
    cap_check "$1" "$2" "${4:-}" || :
    return 1
  fi
  cap_check "$1" "$2" "${4:-}" && ok=1
  if (( !ok )) && [[ ${5:-0} != 1 ]]; then CAP_WHY=full; return 1; fi
  cap_write_res "$1" "$2" "$3"
}
cap_reserve() { cap_locked _cap_reserve "$@"; } # FOLDER NAME PID [PANE] [FORCE]

# Wake NAME's parked PANE on FOLDER in place (a continue message, a send): on
# yes its parked mark goes, so it counts as running from then on.
_cap_take() {
  cap_parked "$3" "$(reg_field "$3" 4)" || { cap_check "$1" "$2" "$3"; return 0; }
  cap_check "$1" "$2" "$3" && cap_unpark "$3"
}
cap_take() { cap_locked _cap_take "$@"; } # FOLDER NAME PANE

# Before a send or fresh-now wakes PANE (NAME's, on FOLDER): fine when it is
# not parked; a parked one wakes only once its turn has come (its reset is
# due; before that it is still at its limit, CAP_WHY=limit) and into a free
# slot (CAP_WHY=full). A woken one is noted, so cap_repark puts the mark back
# when the wake then fails.
CAP_WOKE=""
cap_wake() { # FOLDER NAME PANE
  local sid
  CAP_WOKE="" CAP_WHY=""
  sid=$(reg_field "$3" 4)
  cap_parked "$3" "$sid" || return 0
  if (( CAP_DUE > ${FLEET_NOW:-$(date +%s)} )); then CAP_WHY=limit; return 1; fi
  # shellcheck disable=SC2034 # read by send.sh and fresh-now.sh
  cap_take "$1" "$2" "$3" || { CAP_WHY=full; return 1; }
  CAP_WOKE="$3"$'\t'"$sid"$'\t'"$CAP_DUE"
}
cap_repark() { # put back the mark cap_wake took, when its wake failed
  local p s d
  [[ -n $CAP_WOKE ]] || return 0
  IFS=$'\t' read -r p s d <<<"$CAP_WOKE"
  cap_park "$p" "$s" "$d"
  CAP_WOKE=""
}

# The config folder a new worker NAME starts on at NOW: the first in
# FLEET_ACCOUNTS with room and a free slot, else best_account's pick (whose
# launch the cap then refuses, naming who runs), else the default folder.
cap_best_account() { # NOW NAME [PANE]
  local dir id
  for dir in $FLEET_ACCOUNTS; do
    id=$(account_of "$dir") || continue
    id_has_room "$id" "$1" && cap_check "$dir" "$2" "${3:-}" && { printf '%s' "$dir"; return; }
  done
  # None logged in: the default, as launch.sh falls back to.
  dir=$(best_account "$1")
  printf '%s' "${dir:-$FLEET_DEFAULT_CONFIG}"
}

# fleet doctor's lines (#693), one per account then one for cap.conf, as
# "STATUS<TAB>CHECK<TAB>DETAIL": warn while an account runs over its cap.
cap_doctor() {
  local dir d k a b bad="" st order=""
  for dir in $FLEET_ACCOUNTS; do
    d=$(cap_folder "$dir")
    cap_check "$d" "" || :
    st=ok
    if [[ $CAP_N == '?' ]]; then st=warn; elif (( CAP_N > CAP_MAX )); then st=warn; fi
    printf '%s\tworker cap %s\trunning %s of cap %s%s%s\n' "$st" "$(cap_label "$d")" "$CAP_N" "$CAP_MAX" \
      "${CAP_WHO:+: $CAP_WHO}" "${CAP_WAITING:+; waiting: $CAP_WAITING}"
  done
  while IFS=$'\t' read -r k a b; do
    case $k in
      order) order+="${order:+ > }$a" ;;
      bad) bad+="${bad:+; }line $a: $b" ;;
    esac
  done < <(cap_conf)
  if [[ -n $bad ]]; then
    printf 'warn\tworker cap order\t%s is not read in part (%s); %s\n' "$(tilde "$CAP_CONF")" "$bad" "${order:-panes.tsv order}"
  else
    printf 'ok\tworker cap order\t%s (%s)\n' "${order:-panes.tsv order}" "$( [[ -r $CAP_CONF ]] && tilde "$CAP_CONF" || echo "no $(tilde "$CAP_CONF"): default cap $(cap_max "")")"
  fi
}
