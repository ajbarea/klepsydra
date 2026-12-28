# shellcheck shell=bash
# scripts/ci-gate-changed.sh, sourced from the repo's top by the ci-gate-*.sh scripts: makes
# CI_GATE_CHANGED_FILE name the list of changed files `ci_gate.py changed` prints. The gate and
# CI pass one; run by hand (the rerun command a failed check prints), the script lists them now.
if [[ -z ${CI_GATE_CHANGED_FILE:-} ]]; then
  CI_GATE_CHANGED_FILE=$(mktemp)
  export CI_GATE_CHANGED_FILE
  trap 'rm -f -- "${CI_GATE_CHANGED_FILE:?}"' EXIT
  python3 -I fleet/ci_gate.py changed >"$CI_GATE_CHANGED_FILE" || exit 2
fi
[[ -r $CI_GATE_CHANGED_FILE && ! -d $CI_GATE_CHANGED_FILE ]] || { echo "ci-gate: cannot read the changed-file list $CI_GATE_CHANGED_FILE" >&2; exit 2; }
