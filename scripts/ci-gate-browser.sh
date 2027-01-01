#!/usr/bin/env bash
# scripts/ci-gate-browser.sh [--plan | --install | SUITE]: the wall, phone, rooms and games pages in a
# real browser (#659), as CI's Browser suites workflow runs them.
#   (none)      every suite, one after another, when the change reaches them
#   --plan      the suites as a JSON list, for CI's job matrix: all of them, or none when
#               CI_GATE_CHANGED_FILE (the list `ci_gate.py changed` prints) reaches no file they
#               read; with no list, all of them
#   --install   Playwright's headless Chromium, the system packages it needs and the pages' font
#   SUITE       one entry of that list: "wall 2/8", "rooms 1/2", "games 1/4" or phone
set -euo pipefail
cd "$(dirname "$0")/.."
# Pinned, so a new release turns no pull request red on its own.
playwright=playwright==1.66.1
wall_parts=8 rooms_parts=2 games_parts=4
# A job runs this many parts of its suite side by side. The wall's and the rooms' pages mostly wait, on timers and
# animations, so two took a fifth longer than one and half the runners (measured 12-28, #547). The games draw without
# a graphics card, so one part keeps the runner's four processors half to three quarters busy: with two at once the
# median case took 1.5 times as long and one job of four went red, with one alone none of eight (measured 01-01, #1341).
declare -A at_once=([wall]=2 [rooms]=2 [games]=1)
# A part that hangs is stopped in time to print every part's log. The job's own limit (30 min, up to 7 of
# them the install) prints none: GitHub signals the step's first process only, then kills them all.
# research(2026-12): docs.github.com/en/actions/reference/workflows-and-actions/workflow-cancellation
part_limit=${KLEPSYDRA_PART_LIMIT:-20m}
suites=()
for i in $(seq "$wall_parts"); do suites+=("wall $i/$wall_parts"); done
for i in $(seq "$rooms_parts"); do suites+=("rooms $i/$rooms_parts"); done
for i in $(seq "$games_parts"); do suites+=("games $i/$games_parts"); done
suites+=(phone)

# What the suites read: the pages, their fixtures and themselves, and the phone server's crate; the
# two scripts src-tauri compiles into its unit tests; and what runs them: the workflows, box.py, and ci_gate.py,
# which lists the changed files. test_browser_suite.py looks each file up in the suites and the crate.
reach='^(src/|scripts/|src-tauri/|fleet/(voices\.sh|ci_gate\.py|tests/box\.py)$|hooks/klepsydra-launch\.sh$|\.github/workflows/(ci|browser)\.yml$)'

reached() {
  local rc=0
  . scripts/ci-gate-changed.sh
  grep -qE -- "$reach" "$CI_GATE_CHANGED_FILE" || rc=$?
  if [ "$rc" -gt 1 ]; then
    echo "ci-gate-browser: grep could not read the changed files (exit $rc)" >&2
    exit 2
  fi
  return "$rc"
}

# On a PC the wall and rooms pages load over a network of their own, with nothing in it but this
# machine: Chromium drops every file it is loading when any link changes (ERR_NETWORK_CHANGED), and
# under WSL the Wi-Fi's does, many times an hour (#1233). uv fills its cache first, since it has no
# network in there. A runner's network holds still, and a kernel that allows no such network keeps this one.
net=()
own_network() {
  [[ -z ${CI:-} ]] || return 0
  if ! unshare -rn ip link set lo up 2>/dev/null || ! py -c "import playwright" >/dev/null 2>&1; then
    echo "ci-gate-browser: no network of its own here, so a change of this PC's links can drop a page's files" >&2
    return 0
  fi
  # shellcheck disable=SC2016 # the inner shell's own $@
  net=(env UV_OFFLINE=1 unshare -rn bash -c 'ip link set lo up && exec "$@"' own-network)
}

# Job K of N of a suite: its parts at once, each one's whole output in turn, red if any is.
job() { # SUITE K N
  local i part out r rc=0 n=${at_once[$1]} parts=() pids=() within=(timeout -k 10 "$part_limit")
  (( $2 <= $3 )) || { echo "ci-gate-browser: no job $2 of $3" >&2; return 2; }
  out=$(mktemp -d)
  for (( i = ($2 - 1) * n + 1; i <= $2 * n; i++ )); do
    part=$i/$(($3 * n))
    parts+=("$part")
    KLEPSYDRA_FAIL_SHOTS=${KLEPSYDRA_FAIL_SHOTS:+$KLEPSYDRA_FAIL_SHOTS/part-$i} \
      py "scripts/test_$1_browser.py" --part "$part" >"$out/$i.log" 2>&1 &
    pids+=("$!")
  done
  for i in "${!pids[@]}"; do
    r=0; wait "${pids[i]}" || r=$?
    echo "== $1, part ${parts[i]}"
    cat "$out/${parts[i]%/*}.log"
    (( r == 0 )) || rc=$r
    case $r in
      0 | 1) ;; # 1: its failed checks are named above
      124 | 137) echo "::error::$1, part ${parts[i]}: still running after $part_limit, so it was stopped; the last case that begins above is the one it was in" ;;
      *) echo "::error::$1, part ${parts[i]}: exit $r" ;;
    esac
  done
  rm -r -- "${out:?}"
  return "$rc"
}

within=() # what a job's parts run under
py() { "${within[@]}" "${net[@]}" uv run -q --no-project --with "$playwright" python -u -I "$@"; }

case ${1:-} in
  "")
    if ! reached; then echo "no browser suite reads what this change touches"; exit 0; fi
    rc=0
    own_network
    for suite in wall rooms; do py "scripts/test_${suite}_browser.py" || rc=1; done
    net=() # these two may build their server, which can need the internet
    for suite in phone games; do py "scripts/test_${suite}_browser.py" || rc=1; done
    exit "$rc"
    ;;
  --plan)
    if [[ -z ${CI_GATE_CHANGED_FILE:-} ]] || reached; then
      jq -cn '$ARGS.positional' --args "${suites[@]}"
    else
      echo '[]'
    fi
    ;;
  --install)
    # The pages' type is Segoe UI, then Inter: without either, a runner lays them out in a wider
    # face no wall is measured in.
    # shellcheck disable=SC2016 # the inner shell's own $@
    bash scripts/ci-apt.sh bash -c '"$@" && apt-get install -y fonts-inter' \
      install-deps uv run -q --no-project --with "$playwright" python -I -m playwright install-deps chromium
    py -m playwright install --only-shell chromium
    ;;
  "wall "[1-9]/[1-9] | "rooms "[1-9]/[1-9]) own_network; k=${1#* }; job "${1%% *}" "${k%/*}" "${k#*/}" ;;
  "games "[1-9]/[1-9]) k=${1#* }; job games "${k%/*}" "${k#*/}" ;; # the network there is: a part may build its server
  phone) py scripts/test_phone_browser.py ;;
  *) echo "ci-gate-browser: no suite ${1@Q}" >&2; exit 2 ;;
esac
