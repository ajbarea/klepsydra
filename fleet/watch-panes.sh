#!/usr/bin/env bash
# watch-panes.sh PANE...: exit with a reason once any pane sits at its prompt
# with no turn running for IDLE_S (default 300) after printing a "done" line,
# stops on a usage limit (a pane already limited when the watcher starts is
# watched once its limit clears), is gone, or is open with its agent dead
# (DEAD: the process ended, or a shell is in front), or once the CI watch logs a
# red run for the orchestrator (ci/alerts.jsonl: main, a branch no agent is on,
# or one still red 30 min after it was routed). Run it in the background so the
# orchestrator is woken when an agent finishes or CI needs him. Each pass also
# has the tmux server collect any exit it missed (#867).
set -u
FLEET_TARGET=fleet::watch
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
IDLE_S=${IDLE_S:-300}
declare -A since shell_seen
ALERTS=$FLEET_STATE/ci/alerts.jsonl SEEN=$FLEET_STATE/ci/alerts.seen
# The alert lines read so far, kept across watchers so none is missed between
# two; the first watcher starts at the end, so old alerts wake nobody.
# Written whole (temp file, then rename): a watcher killed mid-write must not
# leave an empty count that replays every old alert.
put_seen() { printf '%s\n' "$1" >"$SEEN.$$" && mv -f -- "$SEEN.$$" "$SEEN"; }
# A watcher stopped mid-write leaves no temp file behind.
trap 'rm -f -- "${SEEN:?}.$$"' EXIT
trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM
if [[ ! -e $SEEN ]]; then
  mkdir -p -- "${SEEN%/*}"
  put_seen "$({ wc -l <"$ALERTS"; } 2>/dev/null || echo 0)"
fi

# The first new alert that wakes the orchestrator, as one line in WAKE, and the
# count of lines read through it in WAKE_SEEN. Lines read with no wake are
# marked read here; the caller marks a wake read as its last act before exit,
# after logging and printing it (at least once: a watcher killed before that
# leaves the alert for the next one, which may print it again). Fails when
# there is none. It runs in the watcher's own shell, never a $( ) subshell: a
# subshell outlives a killed watcher.
ci_wake() {
  local seen n out
  [[ -e $ALERTS ]] || return 1
  seen=$(cat "$SEEN" 2>/dev/null)
  [[ $seen =~ ^[0-9]+$ ]] || seen=0
  n=$({ wc -l <"$ALERTS"; } 2>/dev/null || echo 0)
  (( n < seen )) && seen=0 # the log started over
  (( n > seen )) || return 1
  # One jq pass over the unread whole lines: the first wake line that no later
  # "withdrawn" line for its run cancelled (a red let go while it waited unread is
  # never replayed), as "INDEX<TAB>TEXT"; "-" when there is none.
  # A line jq cannot read wakes nobody.
  out=$(tail -n +"$((seen + 1))" "$ALERTS" 2>/dev/null | head -n "$((n - seen))" | jq -nrR '
    [inputs | (fromjson? // {}) | if type == "object" then . else {} end] as $l
    | (reduce range(0; $l | length) as $i ({};
        if $l[$i].kind == "withdrawn" then .["\($l[$i].repo) \($l[$i].run_id)"] = $i else . end)) as $wd
    | first(range(0; $l | length) as $i | $l[$i]
        | select(.wake == true and ($wd["\(.repo) \(.run_id)"] // -1) < $i)
        | "\($i + 1)\t" + "CI \(.kind // "alert" | tostring | if . == "heph" then "orchestrator" else . end | ascii_upcase) \(.repo) \(.branch): \(.text)"
          + (if .taken_by then " Taken by \(.taken_by | if . == "heph" then "the orchestrator" else . end)." else "" end)
          + (if .ask then " Next: \(.ask)." else "" end)) // "-"' 2>/dev/null)
  [[ -n $out ]] || return 1 # jq failed: nothing is marked read
  if [[ $out == - ]]; then
    put_seen "$n"
    return 1
  fi
  WAKE=${out#*$'\t'} WAKE_SEEN=$((seen + ${out%%$'\t'*}))
  return 0
}
# Panes already waiting out a usage limit when the watcher starts are held
# until it clears, so a watcher started during a shared limit does not
# wake the orchestrator at once on each of them.
declare -A held
DONE_RE='done [0-9]{1,2}:[0-9][0-9] [AP]M' BG_RE='still running|Waiting for [0-9]+ background'
resets=""
for p in "$@"; do
  s=$(screen "$p")
  if l=$(pane_limited "$p" "$s"); then
    held[$p]=1
    r=$(reset_label "${l%%$'\t'*}" "${l#*$'\t'}")
    [[ -n $r && $resets != *"${r#resets }"* ]] && resets+="${r#resets }, "
  fi
done
# WATCH_SINCE_FILE (the watcher service): each pane's idle start, read at
# the start and written when it changes, so a restart of the watch on a new set
# of panes keeps how long each has sat idle. "PANE EPOCH" a line.
SINCE_F=${WATCH_SINCE_FILE:-} since_was=""
if [[ -n $SINCE_F ]]; then
  while read -r _p _t; do
    [[ $_p =~ ^%[0-9]+$ && $_t =~ ^[0-9]{1,12}$ ]] || continue
    for p in "$@"; do [[ $p == "$_p" ]] && since[$p]=$_t; done
  done <"$SINCE_F" 2>/dev/null
fi
save_since() {
  local k out=""
  [[ -n $SINCE_F ]] || return 0
  for k in "${!since[@]}"; do out+="$k ${since[$k]}"$'\n'; done
  [[ $out == "$since_was" ]] && return 0
  since_was=$out
  printf '%s' "$out" >"$SINCE_F.$$" && mv -f -- "$SINCE_F.$$" "$SINCE_F"
}
flog INFO "watching" event=fleet.watch.started panes="$*" idle_s="$IDLE_S" limited_at_start="${!held[*]}" resets="${resets%, }"
while :; do
  now=${FLEET_NOW:-$(date +%s)}
  if ci_wake; then
    flog INFO "CI alert for the orchestrator" event=fleet.watch.ci_alert alert="$WAKE"
    echo "$WAKE"
    put_seen "$WAKE_SEEN"
    exit 0
  fi
  # tmux before 3.6 discards SIGCHLD while its utempter helper runs, as a pane's
  # terminal closes, so it can miss that the process ended: the pane stays dead,
  # its pane-died hook not run, until another child of the server exits (#867). A
  # SIGCHLD makes the server collect every ended child, as tmux 3.6 sends itself;
  # with none it does nothing.
  srv=$(t display-message -p '#{pid}' 2>/dev/null)
  [[ $srv =~ ^[1-9][0-9]*$ ]] && kill -s CHLD "$srv" 2>/dev/null
  panes_info=$(t list-panes -s -t "$FLEET_SESSION" -F "#{pane_id}"$'\t'"$PANE_DEAD_FMT" 2>/dev/null)
  declare -A pane_lines=()
  while IFS= read -r _line; do
    [[ -n $_line ]] && pane_lines[${_line%%$'\t'*}]=$_line
  done <<<"$panes_info"
  for p in "$@"; do
    if [[ -z ${pane_lines[$p]+set} ]]; then
      flog INFO "watched pane gone" event=fleet.watch.pane_gone pane="$p"; echo "GONE $p"; exit 0
    fi
    # Open but with no agent in it: a crash at once, a shell in front on
    # the second look in a row (a starting command shows one for a moment).
    if [[ ${pane_lines[$p]} == *$'\t'* ]]; then
      IFS=$'\t' read -r _ dead st sig pid cmd mark <<<"${pane_lines[$p]}"
      if pane_dead_reason "$dead" "$st" "$sig" "$pid" "$cmd" "$mark"; then
        if [[ $DEAD_WHY == *prompt* && -z ${shell_seen[$p]:-} ]]; then
          shell_seen[$p]=1
          flog INFO "watched pane shows a shell in front; looking again next tick" event=fleet.watch.pane_shell pane="$p" reason="$DEAD_WHY"
          continue
        fi
        flog WARN "watched pane's agent is dead: the pane is open with nothing running" event=fleet.watch.pane_dead pane="$p" reason="$DEAD_WHY"
        echo "DEAD $p ($DEAD_WHY)"; exit 0
      fi
    fi
    unset "shell_seen[$p]"
    s=$(screen "$p")
    screen_parse "$s"
    ps=$SCR_PLAIN
    if [[ -n ${held[$p]:-} ]]; then
      if pane_limited "$p" "$s" >/dev/null; then continue; fi
      unset "held[$p]"
      flog INFO "watched pane's limit cleared: watching it now" event=fleet.watch.pane_back pane="$p"
    fi
    # A usage limit wakes the orchestrator too; the resume service restarts the
    # pane, unless its agent ran `fleet done`.
    if limit=$(pane_limited "$p" "$s"); then
      limit_line=${limit#*$'\t'}
      flog INFO "watched pane limited" event=fleet.watch.pane_limited pane="$p" reason="limit" message="$limit_line" reset_at="${limit%%$'\t'*}" screen="$limit_line"
      echo "LIMIT $p $(reset_label "${limit%%$'\t'*}" "$limit_line")"; exit 0
    fi
    if busy "$s" || ! [[ $ps =~ $DONE_RE ]]; then
      unset "since[$p]"; continue
    fi
    if [[ $ps =~ $BG_RE ]] || pane_background "$p" "$now"; then
      unset "since[$p]"; continue
    fi
    : "${since[$p]:=$now}"
    if (( now - since[$p] >= IDLE_S )); then
      done_at=$(grep -o 'done [0-9:]* [AP]M' <<<"$ps" | tail -1)
      done_line=$(grep 'done [0-9]\{1,2\}:[0-9][0-9] [AP]M' <<<"$ps" | tail -1)
      bg_summary=$(pane_background_summary "$p" "$now")
      decided=$(printf '%s\n%s' "$done_line" "session=$bg_summary" | paste -sd '~' -)
      flog INFO "watched pane idle" event=fleet.watch.pane_idle pane="$p" reason="idle" since="$done_at" screen="$decided" session="$bg_summary"
      echo "IDLE $p $done_at"; exit 0
    fi
  done
  save_since
  # In the background, so a TERM is acted on at once, not after the tick.
  sleep "${WATCH_TICK:-30}" &
  wait $!
done
