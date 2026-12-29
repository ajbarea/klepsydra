# shellcheck shell=bash
# oom-tool.sh: rank this shell, and all it starts, first for the kernel's OOM
# killer, so a memory cap inside fleet.slice kills the growing job, not an agent.
# launch.sh sets it as BASH_ENV for every fleet claude (sourced by each
# non-interactive shell); delegate.sh runs it as a wrapper, `bash oom-tool.sh CMD...`.
# 1000 is OOM_SCORE_ADJ_MAX, so any process ranked here outscores every claude
# (left at 0). The group's redirect keeps a failed write, and bash -x's trace,
# off the caller's stderr; `|| :` keeps a `set -e` caller alive.
{ echo 1000 >/proc/self/oom_score_adj; } 2>/dev/null || :
if { [[ ${BASH_SOURCE[0]} == "$0" ]] && (( $# )); } 2>/dev/null; then exec "$@"; fi
