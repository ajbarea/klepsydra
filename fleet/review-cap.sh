#!/usr/bin/env bash
# review-cap.sh: the review-queue cap (#618), sourced after lib.sh by fleet
# delegate --kind draft and fleet prs --cap; the engines' hooks run `fleet prs --cap`
# before a free engine opens a PR (hooks/klepsydra-pr-gate.sh). Free engines open
# PRs faster than Opus reviews them; at FLEET_REVIEW_CAP (default 10) open agy
# and Copilot PRs across the active sisters, no new one is admitted until the
# queue drains. Read-only jobs never come here. When GitHub cannot be read the
# gate refuses: an unknown queue is treated as a full one.
REVIEW_QUEUE_PY=${REVIEW_QUEUE_PY:-$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/review_queue.py}

# review_cap_gate WHAT: 0 when a free-engine job that opens a PR may start;
# else 3 (the queue is at or over the cap) or 4 (GitHub cannot be read), with
# the count, the cap and the oldest PRs counted in the fleet log and on stderr.
# The reading it decided on stays in REVIEW_CAP_JSON for the caller.
review_cap_gate() { # WHAT (for the log: "delegate draft", "fleet prs --cap")
  local what=$1 out rc count cap list
  out=$(python3 -I "$REVIEW_QUEUE_PY" cap)
  rc=$?
  # shellcheck disable=SC2034 # read by prs.sh
  REVIEW_CAP_JSON=$out
  case $rc in
    0) return 0 ;;
    3)
      count=$(jq -r .count <<<"$out") cap=$(jq -r .cap <<<"$out")
      # The oldest five by name; `fleet prs` lists the rest.
      list=$(jq -r '.prs as $p | ([$p[:5][] | "\(.repo)#\(.number) (\(.engine), \(.age_days)d)"] | join(", "))
        + (if ($p | length) > 5 then " and \(($p | length) - 5) more" else "" end)' <<<"$out")
      flog WARN "review cap: free-engine job refused" job="$what" count="$count" cap="$cap" prs="$list" source="$(jq -r .source <<<"$out")"
      err "refused: $count free-engine PRs wait for review, at or over the cap of $cap (FLEET_REVIEW_CAP): $list."
      err "Review and merge or close some (fleet prs lists them per engine), or give this job to Opus; read-only jobs (delegate research, review, ci) still run."
      return 3 ;;
    *)
      local why
      why=$(jq -r '.error // empty' <<<"$out" 2>/dev/null)
      flog ERROR "review cap: free-engine job refused, the queue cannot be read" job="$what" reason="${why:-review_queue.py exit $rc}"
      err "refused: the review queue cannot be counted (${why:-review_queue.py exit $rc}), so no free-engine job that opens a PR starts (fail closed)."
      err "Check gh auth status and ~/.claude/techne.toml, then retry; read-only jobs still run."
      return 4 ;;
  esac
}
