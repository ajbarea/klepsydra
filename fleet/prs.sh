#!/usr/bin/env bash
# prs.sh (`fleet prs`): the review queue across the active sisters (#618).
#   fleet prs [--json]    per engine (the PR's engine:<x> label): open PRs, median
#                         age and Opus review rounds, so routing follows evidence
#                         (docs/engines.md, "Review cost decides routing")
#   fleet prs --cap       before a free-engine job that opens a PR: exit 0 when it
#                         may start, 3 at or over FLEET_REVIEW_CAP (default 10)
#                         open agy and Copilot PRs, 4 when GitHub cannot be read
#   fleet prs --unlabelled  open fleet PRs with no engine label
#   fleet prs --labels    create the missing engine:<x> labels in every active sister
set -u
FLEET_TARGET=fleet::prs
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
# shellcheck source=fleet/review-cap.sh
. "$here/review-cap.sh"
usage() { sed -n '2,/^set -u/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'; }

# --help anywhere wins; one mode at most, and an unknown flag is named.
PRS_USAGE="usage: fleet prs [--json | --cap | --unlabelled | --labels]"
for a in "$@"; do [[ $a == -h || $a == --help ]] && { usage; exit 0; }; done
case ${1:-} in --cap | --labels | --unlabelled | --json | '') ;; *) fleet_unknown_opt "$1" "$PRS_USAGE" ;; esac
(( $# <= 1 )) || fleet_unknown_opt "$2" "$PRS_USAGE"

case ${1:-} in
  --cap)
    (( $# == 1 )) || { usage >&2; exit 2; }
    review_cap_gate "fleet prs --cap" || exit "$?"
    echo "ok: $(jq -r '"\(.count) free-engine PRs wait for review, under the cap of \(.cap)"' <<<"$REVIEW_CAP_JSON")"
    ;;
  --labels)
    (( $# == 1 )) || { usage >&2; exit 2; }
    out=$(python3 -I "$REVIEW_QUEUE_PY" labels)
    rc=$?
    flog INFO "engine labels ensured" event=fleet.prs.labels_ensured created="$(jq -r '.created | join(", ")' <<<"$out")" failed="$(jq -r '.failed | join(", ")' <<<"$out")"
    jq -r '"created: \(.created | length) labels; failed: \(if .failed == [] then "none" else (.failed | join(", ")) end)"' <<<"$out"
    exit "$rc"
    ;;
  --unlabelled)
    (( $# == 1 )) || { usage >&2; exit 2; }
    out=$(python3 -I "$REVIEW_QUEUE_PY" unlabelled) || { err "$(jq -r '.error // "the review queue cannot be read"' <<<"$out" 2>/dev/null)"; exit 4; }
    jq -r '.prs[] | "\(.repo)#\(.number)\t\(.age_days)d\t\(.title)"' <<<"$out"
    ;;
  "" | --json)
    (( $# <= 1 )) || { usage >&2; exit 2; }
    out=$(python3 -I "$REVIEW_QUEUE_PY" report) || { err "$(jq -r '.error // "the review queue cannot be read"' <<<"$out" 2>/dev/null)"; exit 4; }
    if [[ ${1:-} == --json ]]; then printf '%s\n' "$out"; exit 0; fi
    printf '%-11s %5s %11s %14s  %s\n' engine open "median age" "review rounds" prs
    jq -r '.engines[] | [.engine, .open, "\(.median_age_days)d", "\(.rounds_total) (\(.rounds_mean)/PR)", (.prs | join(" "))] | @tsv' <<<"$out" |
      while IFS=$'\t' read -r e n a r p; do printf '%-11s %5s %11s %14s  %s\n' "$e" "$n" "$a" "$r" "$p"; done
    jq -r 'if .skipped == [] then empty else "skipped (no GitHub repo): \(.skipped | join(", "))" end' <<<"$out"
    ;;
esac
