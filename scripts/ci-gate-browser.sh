#!/usr/bin/env bash
# scripts/ci-gate-browser.sh [--plan | --install | SUITE]: the wall, phone and rooms pages in a
# real browser (#659), as CI's Browser suites workflow runs them.
#   (none)      every suite, one after another, when the change reaches them
#   --plan      the suites as a JSON list, for CI's job matrix: all of them, or none when
#               CI_GATE_CHANGED_FILE (the list `ci_gate.py changed` prints) reaches no file they
#               read; with no list, all of them
#   --install   Playwright's headless Chromium, the system packages it needs and the pages' font
#   SUITE       one entry of that list: "wall 2/6", "rooms 1/2" or phone
set -euo pipefail
cd "$(dirname "$0")/.."
# Pinned, so a new release turns no pull request red on its own.
playwright=playwright==1.66.1
wall_parts=6 rooms_parts=2
# A wall or rooms job runs this many parts side by side: the pages mostly wait, on timers and
# animations, so two took a fifth longer than one and half the runners (measured 12-28, #547).
at_once=2
suites=()
for i in $(seq "$wall_parts"); do suites+=("wall $i/$wall_parts"); done
for i in $(seq "$rooms_parts"); do suites+=("rooms $i/$rooms_parts"); done
suites+=(phone)

# What the suites read: the pages, their fixtures and themselves, and the phone server's crate; the
# two scripts src-tauri compiles into its unit tests; and what runs them: the workflows, and ci_gate.py, which lists
# the changed files. test_browser_suite.py looks each file up in the suites and the crate.
reach='^(src/|scripts/|src-tauri/|fleet/(voices\.sh|ci_gate\.py)$|hooks/klepsydra-launch\.sh$|\.github/workflows/(ci|browser)\.yml$)'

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

# Job K of N of a suite: its parts at once, each one's whole output in turn, red if either is.
job() { # SUITE K N
  local i part out rc=0 parts=() pids=()
  out=$(mktemp -d)
  for (( i = ($2 - 1) * at_once + 1; i <= $2 * at_once; i++ )); do
    part=$i/$(($3 * at_once))
    parts+=("$part")
    KLEPSYDRA_FAIL_SHOTS=${KLEPSYDRA_FAIL_SHOTS:+$KLEPSYDRA_FAIL_SHOTS/part-$i} \
      py "scripts/test_$1_browser.py" --part "$part" >"$out/$i.log" 2>&1 &
    pids+=("$!")
  done
  for i in "${!pids[@]}"; do
    wait "${pids[i]}" || rc=$?
    echo "== $1, part ${parts[i]}"
    cat "$out/${parts[i]%/*}.log"
  done
  rm -r -- "${out:?}"
  return "$rc"
}

py() { uv run -q --no-project --with "$playwright" python -u -I "$@"; }

case ${1:-} in
  "")
    if ! reached; then echo "no browser suite reads what this change touches"; exit 0; fi
    rc=0
    for suite in wall rooms phone; do py "scripts/test_${suite}_browser.py" || rc=1; done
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
    # A slow Ubuntu mirror once made these packages take 18 minutes instead of 20 s, so each try
    # has a limit. timeout runs as root, so a stopped try's apt-get goes with it; its dpkg, a session
    # of its own, ends a moment later, so the next try waits for dpkg's lock.
    # apt leaves a mirror that fails, never one that is slow, so a second try on the same one was as
    # slow (#1217): it takes the runner's first mirror out of the list and asks the next.
    # research(2026-12): man apt-transport-mirror; actions/runner-images configure-apt-sources.sh.
    mirrors=${APT_MIRRORS:-/etc/apt/apt-mirrors.txt}
    limits=(60 120 120)
    for try in 1 2 3; do
      limit=${limits[try - 1]}
      if sudo env "PATH=$PATH" timeout -k 15 "$limit" bash -c 'until dpkg --configure -a; do sleep 1; done; "$@" && apt-get install -y fonts-inter' \
        install-deps uv run -q --no-project --with "$playwright" python -I -m playwright install-deps chromium; then
        break
      fi
      echo "::warning::the browser's system packages: try $try of 3 failed or took over $limit s"
      if [ "$try" = 3 ]; then exit 1; fi
      if grep -qs 'priority:2' "$mirrors"; then sudo sed -i '/priority:1$/d' "$mirrors"; fi
    done
    py -m playwright install --only-shell chromium
    ;;
  "wall "[1-9]/[1-9] | "rooms "[1-9]/[1-9]) k=${1#* }; job "${1%% *}" "${k%/*}" "${k#*/}" ;;
  phone) py scripts/test_phone_browser.py ;;
  *) echo "ci-gate-browser: no suite ${1@Q}" >&2; exit 2 ;;
esac
