#!/usr/bin/env bash
# scripts/shellcheck.sh [OPTION...] FILE...: `make shellcheck`'s runner.
# ShellCheck's dataflow analysis of the big files peaks near 8 GB, past the room a
# worker has on WSL, where earlyoom (exit 143) or the kernel (137) kills it. Without that
# analysis each class takes about 350 MiB. Files over FLEET_SHELLCHECK_BIG_LINES run
# together and need FLEET_SHELLCHECK_NEED_MIB for the full check, the rest run together
# and need FLEET_SHELLCHECK_SMALL_NEED_MIB for it, and either class without it needs
# FLEET_SHELLCHECK_REDUCED_NEED_MIB.
# Each of the two runs takes its own slot of the fleet's heavy pool (fleet/heavy.sh,
# #841), so the pool sizes it by the mode it runs in, that mode's need the floor of
# its estimate (FLEET_HEAVY_MIN_MIB), so a first run is not admitted under its peak.
# The full check starts only if the pool admits it now (FLEET_HEAVY_TRY=1); a need
# over the least room in this process's cgroups and MemAvailable (or room that cannot
# be read), or a pool that refuses it (its reason in FLEET_HEAVY_TRY_FILE, so a
# checker's own exit 75 is not taken for one), runs it without dataflow
# (--extended-analysis=false) in a slot of its own. The two modes are separate
# targets in the pool's log, so each learns its own peak. An interrupt (INT, TERM,
# HUP) ends it once the run in progress stops: no run starts after one, and it exits
# 128 plus the signal's number.
# A note says when a run is reduced: every check but the dataflow ones (SC2030,
# SC2031 and the like) still runs, and CI runs them all. SC2086 is left out of those
# runs too: it reads values through dataflow (ShellCheck 0.9.0 changelog), and without
# it flags safe expansions in this tree that the full check clears. Under a caller that holds a slot already (FLEET_HEAVY_HELD=1: fleet heavy,
# a pool run) it takes none and runs reduced, since that slot was not sized for the
# full check. Full analysis always on CI (CI or GITHUB_ACTIONS set) or with
# FLEET_SHELLCHECK_ALL=1 (through the pool, waiting for it, unless a slot is held);
# in CI (unless -f/--format is passed), findings emit GitHub ::error annotations,
# read from json1 (columns count a tab as one, as GitHub does; json's tab stop is 8).
# The exit status is the checker's own: no file is skipped.
set -uo pipefail

# CI runs this same release, not its image's older one (Ubuntu 26.04: 0.11.0), which
# lacks SC2337: a pipe into grep -q under pipefail (#1019). research(2026-12)
read -r -a sc <<<"${SHELLCHECK_BIN:-uvx --from shellcheck-py==0.12.0.1 shellcheck}"
# The full check runs our own release with GHC's non-moving collector, which keeps no second
# copy of the live data: 672 to 465 MB on hooks/test_launch.sh (12-27), for more CPU time.
# On CI the big files filled the runner's 16 GB. A binary the caller names may refuse +RTS.
gc=()
[[ -z ${SHELLCHECK_BIN:-} ]] && gc=(+RTS --nonmoving-gc -RTS)
# The big files peaked at 8004 MiB in full (earlyoom's kill log, 12-14): that and a tenth.
need_mib=${FLEET_SHELLCHECK_NEED_MIB:-8800}
# Without dataflow the big files peaked at 348 MiB on their own (heavy-runs.tsv, 12-15),
# and the whole tree at 348 MiB in one run with neither class using it (12-09), so the
# rest take no more: that and a tenth serves both classes. An unlearned target is
# estimated at the pool's default (1024 MiB) when that is more.
reduced_need_mib=${FLEET_SHELLCHECK_REDUCED_NEED_MIB:-385}
# The rest of the tree peaked at 2588 MiB in full on its own (heavy-runs.tsv, 12-15),
# and at 2712 MiB in full in a whole-tree run with the big files reduced (12-14):
# 2588 and a tenth, above both.
small_need_mib=${FLEET_SHELLCHECK_SMALL_NEED_MIB:-2850}
big_lines=${FLEET_SHELLCHECK_BIG_LINES:-3000}

# Whether a short-option group (-x, -s, -xs) takes its value from the next word:
# its first value-taking letter is its last (-sbash carries its own value), and -C
# takes only an attached value (-Calways), so the rest of the group is that value.
short_takes_next() { # GROUP
  local g=${1#-} i
  for (( i = 0; i < ${#g}; i++ )); do
    case ${g:i:1} in
      C) return 1 ;;
      [iefoPsSW]) (( i == ${#g} - 1 )); return ;;
    esac
  done
  return 1
}

# Whether a long option takes its value from the next word, written whole or
# shortened as ShellCheck accepts it (--sev for --severity).
long_takes_next() { # OPTION
  local o
  for o in include exclude extended-analysis format rcfile enable source-path shell severity wiki-link-count; do
    [[ --$o == "$1"* ]] && return 0
  done
  return 1
}

# Whether a grouped short option includes -f before any value-taking option.
short_has_format() { # GROUP
  local g=${1#-} i
  for (( i = 0; i < ${#g}; i++ )); do
    case ${g:i:1} in
      f) return 0 ;;
      [CeioPsSW]) return 1 ;;
    esac
  done
  return 1
}

opts=() small=() big=() ends=0 user_format=0
while (( $# )); do
  f=$1; shift
  if (( !ends )) && [[ $f == -- ]]; then
    ends=1
  elif (( !ends )) && [[ $f == -?* ]]; then
    opts+=("$f")
    case $f in
      --*)
        [[ ${f%%=*} == --f* && --format == "${f%%=*}"* ]] && user_format=1
        long_takes_next "$f" && (( $# )) && { opts+=("$1"); shift; }
        ;;
      *)
        short_has_format "$f" && user_format=1
        short_takes_next "$f" && (( $# )) && { opts+=("$1"); shift; }
        ;;
    esac
  elif (( $( { wc -l <"$f"; } 2>/dev/null || echo 0) > big_lines )); then
    big+=("$f")
  else
    small+=("$f")
  fi
done

# The least memory this process may still take, in MiB: each cgroup from its own
# up to the root caps it (memory.max less memory.current), and so does the machine.
room_mib() {
  local root=${FLEET_CGROUP_ROOT:-/sys/fs/cgroup} cg d max cur least=""
  cg=$(awk -F: '$1 == "0" { print $3; exit }' "${FLEET_PROC:-/proc}/self/cgroup" 2>/dev/null)
  if [[ -n $cg ]]; then
    d=$root${cg%/}
    while [[ $d == "$root"* ]]; do
      max=$(cat -- "$d/memory.max" 2>/dev/null) cur=$(cat -- "$d/memory.current" 2>/dev/null)
      if [[ $max =~ ^[0-9]+$ ]]; then
        [[ $cur =~ ^[0-9]+$ ]] || cur=0
        (( max - cur < 0 )) && cur=$max
        (( ${#least} == 0 || (max - cur) / 1048576 < least )) && least=$(( (max - cur) / 1048576 ))
      elif [[ -e $d/memory.max && $max != max ]]; then
        printf unknown # a limit that cannot be read may be the tightest
        return
      fi
      [[ $d == "$root" ]] && break
      d=${d%/*}
    done
  fi
  local avail
  avail=$(awk '/^MemAvailable:/ { print int($2 / 1024); exit }' "${FLEET_MEMINFO:-/proc/meminfo}" 2>/dev/null)
  [[ $avail =~ ^[0-9]+$ ]] && (( ${#least} == 0 || avail < least )) && least=$avail
  printf '%s' "${least:-unknown}"
}

ci_mode=0 full=0 held=0
[[ -n ${CI:-} || -n ${GITHUB_ACTIONS:-} ]] && ci_mode=1
{ [[ ${FLEET_SHELLCHECK_ALL:-} == 1 ]] || (( ci_mode )); } && full=1
[[ ${FLEET_HEAVY_HELD:-} == 1 ]] && held=1
heavy=$(dirname -- "${BASH_SOURCE[0]}")/../fleet/heavy.sh

# shellcheck disable=SC2329 # run through start
run_sc() { # [FLAGS_AND_FILES...]
  if (( !ci_mode || user_format )); then
    "${sc[@]}" "$@"
    return
  fi
  if ! command -v jq >/dev/null 2>&1; then
    printf 'note: no jq, so findings print as gcc lines, without GitHub annotations\n' >&2
    "${sc[@]}" -f gcc "$@"
    return
  fi
  local out rc
  out=$("${sc[@]}" -f json1 "$@")
  rc=$?
  if [[ -n $out ]] && jq -e '.comments | type == "array"' <<<"$out" >/dev/null 2>&1; then
    jq -r '
      def esc_data: tostring | gsub("%"; "%25") | gsub("\r"; "%0D") | gsub("\n"; "%0A");
      def esc_prop: esc_data | gsub(":"; "%3A") | gsub(","; "%2C");
      .comments[] | "::error title=shellcheck (SC\(.code)),file=\(.file | esc_prop),line=\(.line),col=\(.column),endLine=\(.endLine),endColumn=\(.endColumn)::\("\(.file):\(.line):\(.column): \(.level): \(.message) [SC\(.code)]" | esc_data)"
    ' <<<"$out"
  elif [[ -n $out ]]; then
    printf '%s\n' "$out"
  fi
  return "$rc"
}

# A runner's four processors share a long list; ShellCheck reads each file on its own, so
# the findings are the same. One process took 6 minutes of CI's 7 (12-28, #547).
at_once=4
# shellcheck disable=SC2329 # run through start
side_by_side() { # FILE...
  local i k rc=0 out pids=() share
  out=$(mktemp -d) || return
  for (( k = 0; k < at_once; k++ )); do
    share=()
    for (( i = k + 1; i <= $#; i += at_once )); do share+=("${!i}"); done
    run_sc "${gc[@]}" "${opts[@]}" -- "${share[@]}" >"$out/$k" 2>&1 &
    pids+=("$!")
  done
  for k in "${!pids[@]}"; do
    wait "${pids[k]}" || { rc=$?; echo "shellcheck: share $((k + 1)) of $at_once: exit $rc" >&2; }
    cat -- "$out/$k"
  done
  rm -r -- "${out:?}"
  return "$rc"
}

# A slot held by the caller: run here, in full only when CI or FLEET_SHELLCHECK_ALL=1
# asks. FLEET_SHELLCHECK_WHY carries pooled's reason for a reduced run.
check() { # NEED REDUCED_NEED FILE...
  local need=$1 what; shift 2
  what=$*; (( $# > 3 )) && what="$# files"
  if (( full && ci_mode && $# > at_once * 4 )); then
    start side_by_side "$@"
    return
  elif (( full )); then
    start run_sc "${gc[@]}" "${opts[@]}" -- "$@"
    return
  fi
  stop_if_signalled # before the note, so an interrupted run is never announced
  printf 'note: %s checked without dataflow analysis or SC2086: %s; CI runs the full check (FLEET_SHELLCHECK_ALL=1 runs it here)\n' \
    "$what" "${FLEET_SHELLCHECK_WHY:-the heavy slot its caller holds was not sized for the $need MiB it needs}" >&2
  # Before the caller's options, so an explicit --extended-analysis of theirs wins.
  start run_sc --extended-analysis=false --exclude=SC2086 "${opts[@]}" -- "$@"
}

# An interrupt ends the runner once the run in progress stops: heavy.sh catches it
# too and exits like any command, so bash would otherwise go on to the next run.
sig=0 tf=""
trap 'sig=129' HUP
trap 'sig=130' INT
trap 'sig=143' TERM
trap '[[ -n $tf ]] && rm -f -- "$tf"' EXIT
stop_if_signalled() { (( sig )) && exit "$sig"; return 0; }
# Every run starts here, so none starts once an interrupt has come.
start() { stop_if_signalled; "$@"; }

# No slot held: this script again, in a slot of the pool, for one run. The full
# check's command carries FLEET_SHELLCHECK_ALL=1 in its words, so the pool's log
# keys the two modes apart. FLEET_HEAVY_TRY is passed every time, so a caller's
# exported one does not turn the reduced run into a try.
pooled() { # NEED REDUCED_NEED FILE...
  local need=$1 reduced=$2 room rc why refused; shift 2
  local -a cmd=(bash "${BASH_SOURCE[0]}" "${opts[@]}" -- "$@")
  if (( full )); then
    FLEET_HEAVY_MIN_MIB=$need FLEET_HEAVY_TRY=0 start bash "$heavy" env FLEET_SHELLCHECK_ALL=1 "${cmd[@]}"
    return
  fi
  room=$(room_mib)
  if [[ $room =~ ^[0-9]+$ ]] && (( room >= need )); then
    tf=$(mktemp "${TMPDIR:-/tmp}/shellcheck-try.XXXXXX" 2>/dev/null) || tf=""
    FLEET_HEAVY_MIN_MIB=$need FLEET_HEAVY_TRY=1 FLEET_HEAVY_TRY_FILE=$tf start bash "$heavy" env FLEET_SHELLCHECK_ALL=1 "${cmd[@]}"
    rc=$?
    # 75 with the pool's reason in the file: not run. Without a file, 75 alone says so.
    refused=0
    (( rc == 75 )) && { [[ -z $tf || -s $tf ]]; } && refused=1
    [[ -n $tf ]] && rm -f -- "$tf"
    tf=""
    (( refused )) || return "$rc"
    why="the heavy pool has no room now for the $need MiB it needs beside its other runs"
  elif [[ $room =~ ^[0-9]+$ ]]; then
    why="$room MiB of room, under the $need MiB it needs"
  else
    why="room unknown, under the $need MiB it needs"
  fi
  FLEET_HEAVY_MIN_MIB=$reduced FLEET_HEAVY_TRY=0 FLEET_SHELLCHECK_WHY=$why start bash "$heavy" "${cmd[@]}"
}

rc=0
(( ${#small[@]} + ${#big[@]} )) || { "${sc[@]}" "${opts[@]}"; exit; } # no file: the checker reports its own usage error
each() { # NEED REDUCED_NEED FILE...
  if (( held )); then check "$@"; else pooled "$@"; fi
}
(( ${#small[@]} )) && { each "$small_need_mib" "$reduced_need_mib" "${small[@]}" || rc=$?; }
(( ${#big[@]} )) && { each "$need_mib" "$reduced_need_mib" "${big[@]}" || rc=$?; }
stop_if_signalled # an interrupted last run: 128 plus the signal, not its own status
exit "$rc"
