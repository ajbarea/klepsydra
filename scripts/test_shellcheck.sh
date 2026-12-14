#!/usr/bin/env bash
# Tests for scripts/shellcheck.sh, make shellcheck's runner (#503), with a stub
# in place of ShellCheck and a fake cgroup tree: no tmux, no real ShellCheck run.
set -uo pipefail
unset CI GITHUB_ACTIONS FLEET_SHELLCHECK_ALL # the cases set what they need

here=$(cd "$(dirname "$0")" && pwd)
runner="$here/shellcheck.sh"
work=$(mktemp -d)
trap 'rm -rf -- "${work:?}"' EXIT

pass=0 fail=0
check() { # NAME GOT WANT
  if [[ "$2" == "$3" ]]; then
    pass=$((pass + 1)); printf '  ok   %s\n' "$1"
  else
    fail=$((fail + 1)); printf '  FAIL %s\n       want: %s\n       got:  %s\n' "$1" "$3" "$2"
  fi
}

# The stub prints its arguments; a file named *bad* makes it fail, as a finding would.
# shellcheck disable=SC2016 # the stub's own $a and $@
printf '%s\n' '#!/usr/bin/env bash' 'printf "checked:"; printf " %s" "$@"; echo' \
  'for a; do [[ $a == *bad* ]] && exit 1; done; exit 0' >"$work/fake-shellcheck"
chmod +x "$work/fake-shellcheck"
small="$work/small.sh" big="$work/big.sh"
printf 'echo hi\n' >"$small"
seq 1 3500 | sed 's/^/: /' >"$big"

# A cgroup tree as WSL has it: the scope allows 5 GiB, the slice above it 3.6 GiB
# of which 3 GiB is in use, so 556 MiB is really left.
cg="$work/cg" scope=user.slice/fleet.slice/fleet-workers.slice/w.scope
mkdir -p "$cg/$scope" "$work/proc/self"
echo "0::/$scope" >"$work/proc/self/cgroup"
echo 5368709120 >"$cg/$scope/memory.max"; echo 104857600 >"$cg/$scope/memory.current"
echo 3804233728 >"$cg/user.slice/fleet.slice/fleet-workers.slice/memory.max"
echo 3221225472 >"$cg/user.slice/fleet.slice/fleet-workers.slice/memory.current"
echo max >"$cg/user.slice/fleet.slice/memory.max"
printf 'MemTotal: 16000000 kB\nMemAvailable: 12000000 kB\n' >"$work/meminfo-roomy"
printf 'MemTotal: 16000000 kB\nMemAvailable: 2000000 kB\n' >"$work/meminfo-low"
run() { # [VAR=VALUE...] -- ARGS...: the runner's output (stdout and stderr), then rc=N
  local -a env=()
  while [[ $1 != -- ]]; do env+=("$1"); shift; done
  shift
  env SHELLCHECK_BIN="$work/fake-shellcheck" FLEET_PROC="$work/proc" FLEET_CGROUP_ROOT="$cg" \
    FLEET_MEMINFO="$work/meminfo-roomy" "${env[@]}" bash "$runner" "$@" 2>&1
  echo "rc=$?"
}
R='--extended-analysis=false --exclude=SC2086' # a reduced run's flags
open="$work/open" # a cgroup tree with no limit anywhere
mkdir -p "$open/$scope"; echo max >"$open/$scope/memory.max"

check "small files are checked together, in full, when the room covers their need" \
  "$(run FLEET_SHELLCHECK_SMALL_NEED_MIB=500 -- -x "$small" "$small")" "checked: -x -- $small $small
rc=0"
out=$(run FLEET_SHELLCHECK_SMALL_NEED_MIB=1000 -- -x "$small" "$small" "$small" "$small")
check "small files over the room are checked without dataflow too, and the note counts them" \
  "$(grep -c "^checked: $R -x -- " <<<"$out") $(grep -c '^note: 4 files checked without dataflow analysis or SC2086: 556 MiB of room, under the 1000 MiB it needs' <<<"$out")" "1 1"
check "a big file with room is checked in full" "$(run FLEET_CGROUP_ROOT="$open" -- -x "$big")" "checked: -x -- $big
rc=0"
out=$(run -- -x "$big")
check "the slice above the scope sets the room: a big file is checked without dataflow, not skipped" \
  "$(grep -c "^checked: $R -x -- .*big.sh\$" <<<"$out") $(tail -1 <<<"$out")" "1 rc=0"
check "and a note says so, with the room it found and how to run it all" \
  "$(grep -c '^note: .*big.sh checked without dataflow analysis or SC2086: 556 MiB of room, under the 8800 MiB it needs; CI runs the full check (FLEET_SHELLCHECK_ALL=1 runs it here)$' <<<"$out")" "1"
out=$(run FLEET_CGROUP_ROOT="$open" FLEET_MEMINFO="$work/meminfo-low" -- -x "$big")
check "with no cgroup limit, a machine short of memory does the same" \
  "$(grep -c 'extended-analysis=false' <<<"$out") $(grep -c '1953 MiB of room' <<<"$out")" "1 1"
check "FLEET_SHELLCHECK_ALL=1 runs it in full regardless" "$(run FLEET_SHELLCHECK_ALL=1 -- -x "$big")" "checked: -x -- $big
rc=0"
check "so does CI (and requests json1 for GitHub annotations)" "$(run CI=true -- -x "$big")" "checked: -f json1 -x -- $big
rc=0"
check "small and big files each go to their own run" "$(run -- -x "$small" "$big" | grep -c '^checked:')" "2"
cp "$small" "$work/bad.sh"
check "a finding fails the run, whichever file has it" "$(run -- -x "$work/bad.sh" "$big" | tail -1)" "rc=1"
seq 1 3500 | sed 's/^/: /' >"$work/bad-big.sh"
check "including a big file checked without dataflow" "$(run -- -x "$small" "$work/bad-big.sh" | tail -1)" "rc=1"

check "a run without dataflow leaves out SC2086, which reads values through it" \
  "$(run -- -x "$big" | grep -c "^checked: $R -x -- ")" "1"
check "an option's value word stays with it, not read as a file" \
  "$(run FLEET_CGROUP_ROOT="$open" -- -x -s bash -e SC2034 "$big")" "checked: -x -s bash -e SC2034 -- $big
rc=0"
odd="$work/odd" # a limit partway up that cannot be read as a number
mkdir -p "$odd/$scope"; echo max >"$odd/$scope/memory.max"; echo '?' >"$odd/user.slice/memory.max"
out=$(run FLEET_CGROUP_ROOT="$odd" FLEET_SHELLCHECK_SMALL_NEED_MIB=1 -- -x "$small")
check "an unreadable limit is unknown room: checked without dataflow, not in full" \
  "$(grep -c 'extended-analysis=false' <<<"$out") $(grep -c 'room unknown, under' <<<"$out")" "1 1"
check "a grouped short option takes its value word too (-xs bash)" \
  "$(run FLEET_CGROUP_ROOT="$open" -- -xs bash "$big")" "checked: -xs bash -- $big
rc=0"
check "a long option's value word stays with it (--rcfile)" \
  "$(run FLEET_CGROUP_ROOT="$open" -- --rcfile my.rc "$big")" "checked: --rcfile my.rc -- $big
rc=0"
check "-C takes only an attached value, so the next word is a file" \
  "$(run FLEET_CGROUP_ROOT="$open" -- -Calways "$big")" "checked: -Calways -- $big
rc=0"
check "a shortened long option takes its value word (--sev error)" \
  "$(run FLEET_CGROUP_ROOT="$open" -- --sev error "$big")" "checked: --sev error -- $big
rc=0"
check "a long option written with = carries its value, so the next word is a file" \
  "$(run FLEET_CGROUP_ROOT="$open" -- --sev=error "$big")" "checked: --sev=error -- $big
rc=0"
check "a missing file is quiet: no shell error before the checker's own" "$(run -- -x "$work/no-such.sh" | grep -c 'No such file')" "0"
check "after --, every word is a file, and the reduced flags stay before it" \
  "$(run -- -x -- "$big" | grep -c "^checked: $R -x -- $big\$")" "1"
check "no file at all goes to shellcheck, which reports it" "$(run -- -x)" "checked: -x
rc=0"

# In CI (CI or GITHUB_ACTIONS set), JSON findings become GitHub ::error annotations;
# an explicit -f/--format keeps the caller's format.
cat >"$work/json-shellcheck" <<'STUB'
#!/usr/bin/env bash
for a; do
  if [[ $a == *bad* ]]; then
    printf '{"comments":[{"file":"%s","line":2,"endLine":2,"column":6,"endColumn":10,"level":"warning","code":2154,"message":"100%% bad: a, b\\nline2"}]}\n' "$a"
    exit 1
  fi
done
printf '{"comments":[]}\n'
STUB
chmod +x "$work/json-shellcheck"
weird="$work/a,b:c.sh"
printf 'echo hi\n' >"$weird"
bad_weird="$work/bad,a:b.sh"
printf 'echo hi\n' >"$bad_weird"
esc_bad_weird=${bad_weird//,/\%2C}
esc_bad_weird=${esc_bad_weird//:/\%3A}
out=$(run SHELLCHECK_BIN="$work/json-shellcheck" CI=true -- -x "$bad_weird")
check "CI turns JSON findings into escaped ::error annotations and keeps exit code" "$out" \
  "::error title=shellcheck (SC2154),file=${esc_bad_weird},line=2,col=6,endLine=2,endColumn=10::${bad_weird}:2:6: warning: 100%25 bad: a, b%0Aline2 [SC2154]
rc=1"
out=$(run SHELLCHECK_BIN="$work/json-shellcheck" GITHUB_ACTIONS=true -- -x "$weird")
check "GITHUB_ACTIONS with clean JSON emits nothing and exits 0" "$out" "rc=0"
check "CI respects explicit -f gcc" "$(run CI=true -- -x -f gcc "$small")" "checked: -x -f gcc -- $small
rc=0"
check "CI respects grouped -xf gcc" "$(run CI=true -- -xf gcc "$small")" "checked: -xf gcc -- $small
rc=0"
check "CI respects --format=tty" "$(run CI=true -- --format=tty "$small")" "checked: --format=tty -- $small
rc=0"
check "CI respects -P/tmp/f (f in value, not format)" "$(run CI=true -- -P/tmp/f "$small")" "checked: -f json1 -P/tmp/f -- $small
rc=0"

check "CI respects --format gcc as two words, and an abbreviated --form=gcc" \
  "$(run CI=true -- --format gcc "$small" | head -1) $(run CI=true -- --form=gcc "$small" | head -1)" "checked: --format gcc -- $small checked: --form=gcc -- $small"
# Output that is not JSON (a crash) is printed as it came, with the checker's exit status.
printf '%s\n' '#!/usr/bin/env bash' 'echo "shellcheck: internal error"' 'exit 137' >"$work/crash-shellcheck"
chmod +x "$work/crash-shellcheck"
check "CI prints output that is not JSON as it is, and keeps its exit status" \
  "$(run SHELLCHECK_BIN="$work/crash-shellcheck" CI=true -- -x "$small")" "shellcheck: internal error
rc=137"
# JSON of another shape (an object with no comments list) is printed as it came.
printf '%s\n' '#!/usr/bin/env bash' "echo '{\"line\":1}'" 'exit 1' >"$work/array-shellcheck"
chmod +x "$work/array-shellcheck"
check "CI prints JSON without a comments list as it is" \
  "$(run SHELLCHECK_BIN="$work/array-shellcheck" CI=true -- -x "$small")" '{"line":1}
rc=1'
# Without jq: gcc lines, said once on stderr.
mkdir -p "$work/nojq"
IFS=: read -r -a pathdirs <<<"$PATH"
for d in "${pathdirs[@]}"; do
  for f in "$d"/*; do [[ ${f##*/} == jq || -e $work/nojq/${f##*/} || -L $work/nojq/${f##*/} ]] || ln -s -- "$f" "$work/nojq/"; done
done
check "CI without jq asks for gcc and says why" "$(run PATH="$work/nojq" CI=true -- -x "$small")" "note: no jq, so findings print as gcc lines, without GitHub annotations
checked: -f gcc -x -- $small
rc=0"

printf '\n%d passed, %d failed\n' "$pass" "$fail"
(( fail == 0 ))
