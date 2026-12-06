#!/usr/bin/env bash
# Offline engine parity contract (#449): runs every contract row across a stub
# engine and every engine in ENGINES (fleet/engines.sh). Uses only real captured
# screens and outputs already in the repo (fleet/fixtures/, existing tests);
# rows without a real capture for an engine are recorded as known gaps with
# their reason and issue number, never as passes. Adding an engine to ENGINES
# without meeting or registering each row fails the suite.
#
# Run: make test-engine-contract
#      bash fleet/test_engine_contract.sh --table        print docs/engines.md table
#      bash fleet/test_engine_contract.sh --update-docs  update docs/engines.md table
set -uo pipefail
unset KERYX_VOICE FLEET_AGY_MODEL FLEET_AGY_MODELS FLEET_COPILOT_MODELS

here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/.." && pwd)
docs_file="$root/docs/engines.md"

action=run
case ${1:-} in
  "") ;;
  --table) action=table ;;
  --update-docs) action=update ;;
  *)
    printf 'usage: %s [--table|--update-docs]\n' "$0" >&2
    exit 2
    ;;
esac

work=$(mktemp -d)
cleanup() { rm -rf -- "${work:?}"; }
trap cleanup EXIT
trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM

mkdir -p "$work/bin" "$work/state" "$work/home" "$work/snap" "$work/copilot-home"
export FLEET_STATE="$work/state" FLEET_HOOK_DIR="$root/hooks" HOME="$work/home"

# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
# shellcheck source=fleet/engines.sh
. "$here/engines.sh"

# Interface from the header of fleet/engines.sh (lines 7-18).
INTERFACE_FNS=(
  eng_has
  eng_model
  eng_order
  eng_can
  eng_argv
  eng_settings
  eng_classify
  eng_state
  eng_answer
  eng_trust_key
  eng_models
)

# Wrap engine-dispatched functions so `stub` runs inside this test suite while
# every engine in ENGINES executes the exact fleet/engines.sh implementation.
_wrap_real() {
  local fn=$1 def
  def=$(declare -f "$fn") || return 1
  eval "_real_${def}"
}

for _fn in eng_bin eng_model eng_models_raw eng_order eng_can eng_argv eng_state eng_answer eng_trust_key; do
  _wrap_real "$_fn" || { printf 'missing %s in fleet/engines.sh\n' "$_fn" >&2; exit 1; }
done

eng_bin() {
  case $1 in
    stub) printf '%s' "${FLEET_STUB:-$work/bin/stub}" ;;
    *) _real_eng_bin "$@" ;;
  esac
}

eng_model() {
  case $1 in
    stub) printf 'stub-model-1' ;;
    *) _real_eng_model "$@" ;;
  esac
}

eng_models_raw() {
  case $1 in
    stub)
      if [[ -n ${FLEET_STUB_MODELS-} ]]; then
        printf '%s\n' "$FLEET_STUB_MODELS"
        return
      fi
      eng_has stub || return 1
      printf 'stub-model-2\nstub-model-1\n'
      ;;
    *) _real_eng_models_raw "$@" ;;
  esac
}

eng_order() {
  local out
  out=$(_real_eng_order "$@") || return 1
  printf '%s stub\n' "$out"
}

eng_can() {
  case $1:$2 in
    stub:print | stub:interactive) return 0 ;;
    *) _real_eng_can "$@" ;;
  esac
}

# shellcheck disable=SC2034 # ENG_ARGV is read by callers of eng_argv
eng_argv() {
  local bin
  case $1:$2 in
    stub:print)
      bin=$(eng_bin stub) || return 1
      ENG_ARGV=("$bin" -p "$6" --model "$3" --settings "$5")
      ;;
    stub:interactive)
      bin=$(eng_bin stub) || return 1
      ENG_ARGV=("$bin" --model "$3" --settings "$5")
      ;;
    *) _real_eng_argv "$@" ;;
  esac
}

eng_answer() {
  if [[ $1 != stub ]]; then
    _real_eng_answer "$@"
    return
  fi
  local screen=$2 prompt=${3:-}
  P=$prompt awk '
    BEGIN { p = ENVIRON["P"] }
    index($0, "────") == 1 { if (seen) ended = 1; next }
    index($0, "stub> ") == 1 {
      rest = substr($0, 7)
      if (p == "" || index(rest, p) == 1) { seen = 1; ended = 0; delete a; n = 0; next }
    }
    !seen || ended { next }
    /^\[stub:/ { next }
    { a[n++] = $0 }
    END { for (i = 0; i < n; i++) print a[i] }' <<<"$screen"
}

eng_state() {
  if [[ $1 != stub ]]; then
    _real_eng_state "$@"
    return
  fi
  local screen=$2 prompt=${3:-} foot footer=unknown reply
  foot=$(grep -v '^[[:space:]]*$' <<<"$screen" | tail -1)
  if [[ $foot == *"[stub:trust]"* ]]; then
    echo trust
    return
  elif [[ $foot == *"[stub:busy]"* ]]; then
    echo busy
    return
  elif [[ $foot == *"[stub:idle]"* ]]; then
    footer=idle
  fi
  if [[ $footer == idle ]]; then
    reply=$(eng_answer stub "$screen" "$prompt")
    if (( ${#reply} < 400 )); then
      if grep -Eqi -- "$ENG_LIMIT_RE" <<<"$reply"; then echo limit; return; fi
      if grep -Eqi -- "$ENG_AUTH_RE" <<<"$reply"; then echo auth; return; fi
    fi
  fi
  echo "$footer"
}

eng_trust_key() {
  case $1 in
    stub) echo Enter ;;
    *) _real_eng_trust_key "$@" ;;
  esac
}

# Create stub binaries and recorded fixture inputs in $work.
printf '%s\n' '#!/usr/bin/env bash' 'exit 0' >"$work/bin/stub"
# shellcheck disable=SC2016 # the stub script reads its own $1
printf '%s\n' '#!/usr/bin/env bash' \
  '[[ ${1:-} == models ]] || exit 2' \
  'printf "Fetching available models...\ngemini-3.8-flash-high\tGemini 3.8 Flash (High)\nbad;id\tEvil\nclaude-sonnet-4-6\tClaude Sonnet 4.6 (Thinking)\ngpt-oss-120b-medium\tGPT-OSS 120B (Medium)\n"' \
  >"$work/bin/agy"
printf '%s\n' '#!/usr/bin/env bash' 'exit 0' >"$work/bin/copilot"
chmod +x "$work/bin/stub" "$work/bin/agy" "$work/bin/copilot"

python3 -I -c 'import json, sqlite3, sys
c = sqlite3.connect(sys.argv[1])
c.execute("CREATE TABLE app_state (key TEXT PRIMARY KEY, value TEXT)")
c.execute("INSERT INTO app_state VALUES (?, ?)", (
    "copilot-available-models",
    json.dumps([{"id": "auto"}, {"id": "gpt-5.2", "name": "GPT-5.2"}, {"id": "claude-haiku-4.5"}]),
))
c.commit()' "$work/copilot-home/data.db"

# Contract rows and engine order.
ROWS=(
  interface
  classify_limit
  classify_auth
  classify_empty
  classify_denied
  state_busy
  state_idle
  state_limit
  state_auth
  state_trust
  trust_key
)

# shellcheck disable=SC2016 # literal Markdown backticks in table cells
declare -A ROW_DESC=(
  [interface]='`eng_*` functions defined and handle engine'
  [classify_limit]='`eng_classify` maps recorded limit output to `limit`'
  [classify_auth]='`eng_classify` maps recorded auth output to `auth`'
  [classify_empty]='`eng_classify` maps recorded empty output to `empty`'
  [classify_denied]='`eng_classify` maps recorded auto-deny output to `denied`'
  [state_busy]='`eng_state` classifies recorded busy screens as `busy`'
  [state_idle]='`eng_state` classifies recorded idle screens as `idle`'
  [state_limit]='`eng_state` classifies recorded limit screens as `limit`'
  [state_auth]='`eng_state` classifies recorded auth screens as `auth`'
  [state_trust]='`eng_state` classifies recorded trust dialog as `trust`'
  [trust_key]='`eng_trust_key` answers recorded trust dialog'
)

# Known gaps: only entries listed here may skip (never pass); any unlisted engine
# or missing real capture fails CI and names the row.
declare -A GAP_REASON=(
  [agy:classify_limit]='no real captured print-mode limit output in repo; docs/engines.md notes none seen live yet (#427, #449)'
  [agy:classify_auth]='no real captured print-mode auth output in repo (#427, #449)'
  [agy:classify_empty]='no real captured pure empty output in repo; #358 recorded empty-stdout+auto-deny shape maps to denied (#449)'
  [agy:state_limit]='no real captured limit screen in fleet/fixtures/; docs/engines.md quotes "Individual quota reached" in prose only (#427, #449)'
  [agy:state_auth]='no real captured auth screen in fleet/fixtures/ (#427, #449)'
  [agy:state_trust]='no real captured trust dialog in fleet/fixtures/ and eng_state does not detect agy trust (#448, #449)'
  [agy:trust_key]='no real captured trust dialog in fleet/fixtures/ to verify eng_trust_key (#448, #449)'
  [copilot:classify_limit]='no real captured print-mode limit output in repo; docs/engines.md notes none seen live yet (#323, #449)'
  [copilot:classify_auth]='no real captured print-mode auth output in repo (#323, #449)'
  [copilot:classify_empty]='no real captured print-mode empty output in repo (#323, #449)'
  [copilot:classify_denied]='no real captured print-mode auto-deny output in repo (#323, #449)'
  [copilot:state_busy]='no real captured busy screen in fleet/fixtures/; test_delegate.sh uses synthetic stub strings (#323, #449)'
  [copilot:state_idle]='no real captured idle screen in fleet/fixtures/; test_delegate.sh uses synthetic stub strings (#323, #449)'
  [copilot:state_limit]='no real captured limit screen in fleet/fixtures/; docs/engines.md notes none seen live yet (#323, #449)'
  [copilot:state_auth]='no real captured auth screen in fleet/fixtures/ (#323, #449)'
  [copilot:state_trust]='no real captured trust dialog in fleet/fixtures/; test_delegate.sh uses a synthetic 3-line string (#323, #449)'
  [copilot:trust_key]='no real captured trust dialog in fleet/fixtures/ to verify eng_trust_key (#323, #449)'
)

declare -A GAP_CELL=(
  [agy:classify_limit]='gap (no capture; #427, #449)'
  [agy:classify_auth]='gap (no capture; #427, #449)'
  [agy:classify_empty]='gap (no capture; #449)'
  [agy:state_limit]='gap (no capture; #427, #449)'
  [agy:state_auth]='gap (no capture; #427, #449)'
  [agy:state_trust]='gap (no capture; #448, #449)'
  [agy:trust_key]='gap (no capture; #448, #449)'
  [copilot:classify_limit]='gap (no capture; #323, #449)'
  [copilot:classify_auth]='gap (no capture; #323, #449)'
  [copilot:classify_empty]='gap (no capture; #323, #449)'
  [copilot:classify_denied]='gap (no capture; #323, #449)'
  [copilot:state_busy]='gap (no capture; #323, #449)'
  [copilot:state_idle]='gap (no capture; #323, #449)'
  [copilot:state_limit]='gap (no capture; #323, #449)'
  [copilot:state_auth]='gap (no capture; #323, #449)'
  [copilot:state_trust]='gap (no capture; #323, #449)'
  [copilot:trust_key]='gap (no capture; #323, #449)'
)

declare -A CELL=()
pass=0 gap=0 fail=0

record_pass() { # ROW ENGINE DETAIL
  CELL["$1:$2"]='pass'
  pass=$((pass + 1))
  [[ $action == run ]] && printf '  ok   [%s] %s: %s\n' "$2" "$1" "$3"
}

record_gap() { # ROW ENGINE
  local key="$2:$1"
  if [[ -n ${GAP_REASON[$key]-} ]]; then
    CELL["$1:$2"]=${GAP_CELL[$key]}
    gap=$((gap + 1))
    [[ $action == run ]] && printf '  GAP  [%s] %s: %s\n' "$2" "$1" "${GAP_REASON[$key]}"
  else
    CELL["$1:$2"]='FAIL'
    fail=$((fail + 1))
    [[ $action == run ]] && printf '  FAIL [%s] %s: missing real capture and not a registered known gap\n' "$2" "$1"
  fi
}

record_fail() { # ROW ENGINE WANT GOT
  CELL["$1:$2"]='FAIL'
  fail=$((fail + 1))
  [[ $action == run ]] && printf '  FAIL [%s] %s\n       want: %s\n       got:  %s\n' "$2" "$1" "$3" "$4"
}

check_eq() { # ROW ENGINE DETAIL GOT WANT
  if [[ $4 == "$5" ]]; then
    record_pass "$1" "$2" "$3"
  else
    record_fail "$1" "$2" "$5" "$4"
  fi
}

check_interface() { # ENGINE
  local e=$1 fn missing="" model kind in_order=0 modes="" settings_out="$work/settings-$1.json"
  for fn in "${INTERFACE_FNS[@]}"; do
    declare -F "$fn" >/dev/null || missing+="$fn "
  done
  if [[ -n $missing ]]; then
    record_fail interface "$e" "all interface functions defined" "missing: ${missing% }"
    return
  fi

  # eng_has: true with stub binary on PATH / env override, false when absent.
  if ! PATH="$work/bin:$PATH" FLEET_STUB="$work/bin/stub" FLEET_AGY="$work/bin/agy" FLEET_COPILOT="$work/bin/copilot" eng_has "$e"; then
    record_fail interface "$e" "eng_has $e true with binary available" "returned non-zero"
    return
  fi
  if PATH="$work/empty" FLEET_STUB=/nonexistent FLEET_AGY=/nonexistent FLEET_COPILOT=/nonexistent eng_has "$e"; then
    record_fail interface "$e" "eng_has $e false when binary missing" "returned 0"
    return
  fi

  # eng_model & eng_order
  model=$(FLEET_AGY="$work/bin/agy" COPILOT_HOME="$work/copilot-home" eng_model "$e" research)
  if [[ -z $model ]]; then
    record_fail interface "$e" "non-empty model from eng_model" "empty"
    return
  fi
  for kind in research draft review ci; do
    if [[ " $(eng_order "$kind") " == *" $e "* ]]; then in_order=1; break; fi
  done
  if (( !in_order )); then
    record_fail interface "$e" "$e listed by eng_order for at least one kind" "absent from all kinds"
    return
  fi

  # eng_can, eng_settings, eng_argv
  eng_can "$e" print && modes+="p"
  eng_can "$e" interactive && modes+="i"
  if [[ $modes != pi ]]; then
    record_fail interface "$e" "eng_can print and interactive (pi)" "$modes"
    return
  fi
  if ! eng_settings research "$work/snap" "$settings_out" || ! jq -e '.trustedWorkspaces[0]' "$settings_out" >/dev/null 2>&1; then
    record_fail interface "$e" "eng_settings writes valid settings JSON" "failed"
    return
  fi
  ENG_ARGV=()
  if ! FLEET_STUB="$work/bin/stub" FLEET_AGY="$work/bin/agy" FLEET_COPILOT="$work/bin/copilot" \
    eng_argv "$e" print "$model" research "$settings_out" "prompt" || (( ${#ENG_ARGV[@]} == 0 )); then
    record_fail interface "$e" "eng_argv print sets ENG_ARGV" "failed"
    return
  fi
  ENG_ARGV=()
  if ! FLEET_STUB="$work/bin/stub" FLEET_AGY="$work/bin/agy" FLEET_COPILOT="$work/bin/copilot" \
    eng_argv "$e" interactive "$model" research "$settings_out" "" || (( ${#ENG_ARGV[@]} == 0 )); then
    record_fail interface "$e" "eng_argv interactive sets ENG_ARGV" "failed"
    return
  fi

  # eng_classify baseline, eng_state unknown, eng_answer empty, eng_trust_key non-empty
  local cls st ans tkey mods want_mods
  cls="$(eng_classify 0 'ok answer' '')|$(eng_classify 2 '' 'boom')"
  if [[ $cls != "ok|error" ]]; then
    record_fail interface "$e" "ok|error" "$cls"
    return
  fi
  st=$(eng_state "$e" "unrecognized screen line")
  if [[ $st != unknown ]]; then
    record_fail interface "$e" "unknown" "$st"
    return
  fi
  ans=$(eng_answer "$e" "")
  if [[ -n $ans ]]; then
    record_fail interface "$e" "empty answer on empty screen" "$ans"
    return
  fi
  tkey=$(eng_trust_key "$e")
  if [[ -z $tkey ]]; then
    record_fail interface "$e" "non-empty trust key" "empty"
    return
  fi

  # eng_models on recorded shapes (fleet/test_fleet.sh:5684-5695)
  case $e in
    stub) want_mods=$'stub-model-1\nstub-model-2' ;;
    agy) want_mods=$'claude-sonnet-4-6\ngemini-3.8-flash-high\ngpt-oss-120b-medium' ;;
    copilot) want_mods=$'claude-haiku-4.5\ngpt-5.2' ;;
    *) want_mods="?" ;;
  esac
  mods=$(FLEET_STUB="$work/bin/stub" FLEET_AGY="$work/bin/agy" FLEET_COPILOT="$work/bin/copilot" \
    COPILOT_HOME="$work/copilot-home" eng_models "$e" 2>/dev/null)
  if [[ $want_mods != "?" && $mods != "$want_mods" ]]; then
    record_fail interface "$e" "$want_mods" "$mods"
    return
  elif [[ $want_mods == "?" && -z $mods ]]; then
    record_fail interface "$e" "non-empty eng_models output" "empty"
    return
  fi

  record_pass interface "$e" "all ${#INTERFACE_FNS[@]} interface functions defined and handle $e"
}

check_stub_row() { # ROW
  local r=$1
  local stub_busy=$'────\nstub> run task\n  working...\n────\n[stub:busy]'
  local stub_idle=$'────\nstub> run task\n  done\n────\n[stub:idle]'
  local stub_limit=$'────\nstub> run task\n  Error: quota exceeded\n────\n[stub:idle]'
  local stub_auth=$'────\nstub> run task\n  Error: not logged in\n────\n[stub:idle]'
  local stub_trust=$'Do you trust this folder?\n  1. Yes\n[stub:trust]'
  case $r in
    classify_limit) check_eq "$r" stub "stub limit output" "$(eng_classify 1 '' 'Error: quota exceeded')" limit ;;
    classify_auth) check_eq "$r" stub "stub auth output" "$(eng_classify 1 '' 'Error: not logged in')" auth ;;
    classify_empty) check_eq "$r" stub "stub empty output" "$(eng_classify 0 '' '')" empty ;;
    classify_denied) check_eq "$r" stub "stub auto-deny output" "$(eng_classify 1 '' 'auto-denied')" denied ;;
    state_busy) check_eq "$r" stub "stub busy screen" "$(eng_state stub "$stub_busy")" busy ;;
    state_idle) check_eq "$r" stub "stub idle screen" "$(eng_state stub "$stub_idle")" idle ;;
    state_limit) check_eq "$r" stub "stub limit screen" "$(eng_state stub "$stub_limit" "run task")" limit ;;
    state_auth) check_eq "$r" stub "stub auth screen" "$(eng_state stub "$stub_auth" "run task")" auth ;;
    state_trust) check_eq "$r" stub "stub trust dialog" "$(eng_state stub "$stub_trust")" trust ;;
    trust_key)
      local key after
      key=$(eng_trust_key stub)
      # Simulate answering the stub trust dialog with the key eng_trust_key returns.
      after=$([[ $key == Enter ]] && printf '%s' "$stub_idle" || printf '%s' "$stub_trust")
      check_eq "$r" stub "eng_trust_key ($key) moves stub trust dialog to idle" \
        "$(eng_state stub "$stub_trust")|$key|$(eng_state stub "$after")" "trust|Enter|idle"
      ;;
  esac
}

check_real_row() { # ROW ENGINE
  local r=$1 e=$2 fx=$here/fixtures/progress-agy-1.5.17
  case $e:$r in
    agy:classify_denied)
      # Real #358 capture recorded in fleet/test_delegate.sh:198.
      local err='jetski: no output produced — a tool required the "read_file" permission that headless mode cannot prompt for, so it was auto-denied.'
      check_eq "$r" "$e" "#358 live auto-deny stderr" "$(eng_classify 0 '' "$err")" denied
      ;;
    agy:state_busy)
      local got="" f
      for f in busy-3s busy-9s task-wait task-wait-later; do
        got+="$f:$(eng_state agy "$(plain <"$fx-$f.txt")") "
      done
      check_eq "$r" "$e" "4 real captures in fleet/fixtures/progress-agy-1.5.17-*.txt" \
        "${got% }" "busy-3s:busy busy-9s:busy task-wait:busy task-wait-later:busy"
      ;;
    agy:state_idle)
      check_eq "$r" "$e" "real capture fleet/fixtures/progress-agy-1.5.17-done.txt" \
        "$(eng_state agy "$(plain <"$fx-done.txt")")" idle
      ;;
    *)
      record_gap "$r" "$e"
      ;;
  esac
}

ALL_ENGINES=(stub "${ENGINES[@]}")
[[ $action == run ]] && printf 'engine parity contract (%s)\n' "${ALL_ENGINES[*]}"

for engine in "${ALL_ENGINES[@]}"; do
  check_interface "$engine"
  for row in "${ROWS[@]}"; do
    [[ $row == interface ]] && continue
    if [[ $engine == stub ]]; then
      check_stub_row "$row"
    else
      check_real_row "$row" "$engine"
    fi
  done
done

render_table() {
  local e r line
  printf '| Row | Check |'
  for e in "${ALL_ENGINES[@]}"; do printf ' %s |' "$e"; done
  printf '\n|---|---|'
  for _ in "${ALL_ENGINES[@]}"; do printf -- '---|'; done
  printf '\n'
  for r in "${ROWS[@]}"; do
    line="| \`$r\` | ${ROW_DESC[$r]} |"
    for e in "${ALL_ENGINES[@]}"; do
      line+=" ${CELL[$r:$e]} |"
    done
    printf '%s\n' "$line"
  done
}

generated=$(render_table)

if [[ $action == table ]]; then
  printf '%s\n' "$generated"
  exit 0
fi

if [[ $action == update ]]; then
  python3 -I - "$docs_file" "$generated" <<'PY'
import pathlib, re, sys
path = pathlib.Path(sys.argv[1])
table = sys.argv[2].rstrip("\n")
text = path.read_text(encoding="utf-8")
pat = re.compile(r"(<!-- BEGIN ENGINE CONTRACT TABLE -->\n).*?(<!-- END ENGINE CONTRACT TABLE -->)", re.S)
new, n = pat.subn(lambda m: m.group(1) + table + "\n" + m.group(2), text)
if n != 1:
    sys.stderr.write(f"expected 1 ENGINE CONTRACT TABLE block in {path}, found {n}\n")
    sys.exit(1)
path.write_text(new, encoding="utf-8")
PY
  exit 0
fi

# Verify docs/engines.md matches the table generated from these rows so the doc cannot drift.
doc_table=$(awk '
  /<!-- BEGIN ENGINE CONTRACT TABLE -->/ { in_tbl = 1; next }
  /<!-- END ENGINE CONTRACT TABLE -->/ { in_tbl = 0; exit }
  in_tbl { print }' "$docs_file" 2>/dev/null)

if [[ $doc_table == "$generated" ]]; then
  pass=$((pass + 1))
  printf '  ok   docs/engines.md table matches generated contract rows\n'
else
  fail=$((fail + 1))
  printf '  FAIL docs/engines.md table drifted from test_engine_contract.sh\n'
  printf '       run: bash fleet/test_engine_contract.sh --update-docs\n'
fi

printf '\n%d passed, %d known gaps, %d failed\n' "$pass" "$gap" "$fail"
(( fail == 0 ))
