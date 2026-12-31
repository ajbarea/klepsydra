# shellcheck shell=bash
# Sourced by the shell suites, right after they make their folder: see isolate.py.
isolate() { # WORK [NAME...]: a variable of the caller's this suite needs
  local lines box=${BASH_SOURCE[0]%/*}/box.py name='' value='' ignored=0
  local -a box_argv=()
  [[ -d ${1:-} ]] || { echo "isolate: no test folder (${1:-})" >&2; exit 2; }
  # The suite starts again in a box (box.py), which ends and removes all it leaves.
  if [[ ${TEST_BOX:-} != /* || ! -f ${TEST_BOX:-}/.test-box ]]; then
    [[ $(python3 -I "$box" --ready) == box ]] || { echo "isolate: the suite's box could not be made" >&2; exit 2; }
    rmdir -- "$1" || { echo "isolate: call it before anything is written in $1" >&2; exit 2; }
    # The suite is read again from its first line, so not one that came down a pipe or on stdin.
    [[ $- != *s* && ( -n ${BASH_EXECUTION_STRING+x} || -f $0 ) ]] ||
      { echo "isolate: run the suite as a file, not from a pipe or stdin" >&2; exit 2; }
    while read -r name value; do [[ $name == SigIgn: ]] && ignored=$((16#$value >> 12 & 1)); done <"/proc/$$/status"
    (( ignored )) || box_argv=(--sigpipe=default)
    mapfile -d '' -O "${#box_argv[@]}" -t box_argv <"/proc/$$/cmdline"
    exec python3 -I "$box" "${box_argv[@]}"
  fi
  isolate_logs=${TEST_LOGS:-} isolate_work=$1 isolate_python=$(command -v python3) isolate_step=${BASH_SOURCE[0]%/*}/ci_step.py
  [[ $isolate_step == /* ]] || isolate_step=$PWD/$isolate_step
  lines=$(python3 -I "${BASH_SOURCE[0]%/*}/isolate.py" "$1" "$$" "${@:2}") && [[ -n $lines ]] ||
    { echo "isolate: the suite's own environment could not be made" >&2; exit 2; }
  eval "$lines"
  # isolate.py's tmux ends the suite this way; through exit, so the suite's cleanup still runs.
  trap 'exit 143' TERM
}
# In a suite's cleanup, before it removes its folder: in CI the logs in it are copied, for the case that it fails.
keep_logs() {
  [[ -z ${isolate_logs:-} ]] || "$isolate_python" -I "$isolate_step" --keep "$isolate_work" "$isolate_logs" "${0##*/}-$$" || :
}
