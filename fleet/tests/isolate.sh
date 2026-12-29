# shellcheck shell=bash
# Sourced by the shell suites, right after they make their folder: see isolate.py.
isolate() { # WORK [NAME...]: a variable of the caller's this suite needs
  local lines
  [[ -d ${1:-} ]] || { echo "isolate: no test folder (${1:-})" >&2; exit 2; }
  lines=$(python3 -I "${BASH_SOURCE[0]%/*}/isolate.py" "$1" "$$" "${@:2}") && [[ -n $lines ]] ||
    { echo "isolate: the suite's own environment could not be made" >&2; exit 2; }
  eval "$lines"
  # isolate.py's tmux ends the suite this way; through exit, so the suite's cleanup still runs.
  trap 'exit 143' TERM
}
