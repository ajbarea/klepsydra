#!/usr/bin/env bash
# Tests for scripts/shellcheck.sh, make shellcheck's runner, with a stub
# in place of ShellCheck and a fake cgroup tree: no tmux, no real ShellCheck run.
# Its runs go through fleet/heavy.sh on a private pool (#841), never the machine's.
set -uo pipefail
# The cases set what they need; a caller's slot or pool settings must not reach them.
unset CI GITHUB_ACTIONS FLEET_SHELLCHECK_ALL FLEET_SHELLCHECK_WHY FLEET_HEAVY_HELD FLEET_HEAVY_MIN_MIB FLEET_HEAVY_TRY \
  FLEET_HEAVY_TRY_FILE FLEET_HEAVY_SLOTS FLEET_HEAVY_DEFAULT_MIB FLEET_HEAVY_TIMEOUT \
  FLEET_SHELLCHECK_NEED_MIB FLEET_SHELLCHECK_REDUCED_NEED_MIB FLEET_SHELLCHECK_SMALL_NEED_MIB FLEET_SHELLCHECK_BIG_LINES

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
# The heavy pool the runner's runs take slots in: private files, one slot unless a
# case says more, plenty of memory, no cgroup over it and no pressure.
mkdir -p "$work/pool" "$work/psi"
printf 'some avg10=0.00 avg60=0.00 avg300=0.00 total=0\n' | tee "$work/psi/memory" >"$work/psi/cpu"
pool=(FLEET_HEAVY_LOCK="$work/pool/heavy.lock" FLEET_HEAVY_LOG="$work/runs.tsv" FLEET_HEAVY_MEMINFO="$work/meminfo-roomy"
  FLEET_HEAVY_CGROUP=/none FLEET_HEAVY_PSI_DIR="$work/psi" FLEET_HEAVY_CPUS=8 FLEET_HEAVY_SLOTS=1 FLEET_HEAVY_POLL_S=1
  FLEET_HEAVY_SAMPLE_S=1 KLEPSYDRA_DIR="$work/kd")
run() { # [VAR=VALUE...] -- ARGS...: the runner's output (stdout and stderr), then rc=N
  local -a env=()
  while [[ $1 != -- ]]; do env+=("$1"); shift; done
  shift
  env "${pool[@]}" SHELLCHECK_BIN="$work/fake-shellcheck" FLEET_PROC="$work/proc" FLEET_CGROUP_ROOT="$cg" \
    FLEET_MEMINFO="$work/meminfo-roomy" "${env[@]}" timeout 60 bash "$runner" "$@" 2>&1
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
mkdir -p "$work/uv" && printf '%s\n' '#!/usr/bin/env bash' 'echo "uvx: $*"' >"$work/uv/uvx" && chmod +x "$work/uv/uvx"
ours='uvx: --from shellcheck-py==0.12.0.1 shellcheck'
check "our own release runs the full check with the collector that needs less memory" \
  "$(run PATH="$work/uv:$PATH" SHELLCHECK_BIN= FLEET_SHELLCHECK_ALL=1 -- -x "$big")" "$ours +RTS --nonmoving-gc -RTS -x -- $big
rc=0"
out=$(run PATH="$work/uv:$PATH" SHELLCHECK_BIN= -- -x "$big")
check "and the reduced check without it" "$(grep -c "^$ours $R -x -- " <<<"$out")" "1"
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
# A long list is shared by four checkers on CI: every file is read once, and a finding in any share is red.
many=()
for i in {01..18}; do many+=("$work/m$i.sh"); printf 'echo hi\n' >"$work/m$i.sh"; done
out=$(run CI=true FLEET_HEAVY_HELD=1 -- -x "${many[@]}")
check "CI shares a long list between four checkers" "$(grep -c '^checked: -f json1 -x -- ' <<<"$out") $(tail -1 <<<"$out")" "4 rc=0"
check "and each file is in one share" "$(grep -oE 'm[0-9]+\.sh' <<<"$out" | sort | tr '\n' ' ')" "$(printf 'm%s.sh ' {01..18})"
got=""
for i in 0 1 2 3 17; do
  bad=("${many[@]}"); bad[i]=$work/bad$i.sh; printf 'echo hi\n' >"$work/bad$i.sh"
  got+="$(run CI=true FLEET_HEAVY_HELD=1 -- -x "${bad[@]}" | tail -1) "
done
check "a finding in any share is red" "$got" "rc=1 rc=1 rc=1 rc=1 rc=1 "
# shellcheck disable=SC2016 # the stub's own $a and $$
printf '%s\n' '#!/usr/bin/env bash' 'for a; do [[ $a == *bad2.sh ]] && kill -9 $$; done; exit 0' >"$work/killed-shellcheck"; chmod +x "$work/killed-shellcheck"
bad=("${many[@]}"); bad[2]=$work/bad2.sh
check "a share that is killed without a word is named" "$(run SHELLCHECK_BIN="$work/killed-shellcheck" CI=true FLEET_HEAVY_HELD=1 -- -x "${bad[@]}" | grep -v Killed)" "shellcheck: share 3 of 4: exit 137
rc=137"
check "off CI a long list is one run" "$(run FLEET_HEAVY_HELD=1 FLEET_SHELLCHECK_ALL=1 -- -x "${many[@]}" | grep -c '^checked: ')" "1"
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
  # Only commands: a file that is not executable (uv's ~/.local/bin/env) would hide a later one.
  for f in "$d"/*; do [[ ${f##*/} == jq || ! -x $f || -d $f || -e $work/nojq/${f##*/} || -L $work/nojq/${f##*/} ]] || ln -s -- "$f" "$work/nojq/"; done
done
check "CI without jq asks for gcc and says why" "$(run PATH="$work/nojq" CI=true -- -x "$small")" "note: no jq, so findings print as gcc lines, without GitHub annotations
checked: -f gcc -x -- $small
rc=0"

# The heavy pool (#841): the full check is admitted by the pool at its need, or not run.
# A stub that prints the estimate its slot was admitted at, from the pool's run ticket.
# shellcheck disable=SC2016 # the stub's own variables
printf '%s\n' '#!/usr/bin/env bash' \
  'e=-; for t in "$POOL_D"/run.*; do read -r _ x _ _ _ k <"$t" 2>/dev/null && [[ $k == *shellcheck* ]] && { e=$x; break; }; done' \
  'printf "checked (est %s):" "$e"; printf " %s" "$@"; echo' >"$work/est-shellcheck"
chmod +x "$work/est-shellcheck"
pe=(SHELLCHECK_BIN="$work/est-shellcheck" POOL_D="$work/pool/heavy.lock.d" FLEET_CGROUP_ROOT="$open" FLEET_HEAVY_DEFAULT_MIB=1)
log=$work/runs-841.tsv
out=$(run "${pe[@]}" FLEET_HEAVY_LOG="$log" -- -x "$big")
check "an empty pool admits the full check, at the need as its estimate's floor" "$out" "checked (est 8800): -x -- $big
rc=0"
check "and the pool logs it as the full check's own target" \
  "$(awk -F'\t' 'END { print $7, ($9 ~ /: env FLEET_SHELLCHECK_ALL=1 bash .*shellcheck[.]sh -x -- .*big[.]sh$/) }' "$log")" "0 1"
# A run in the pool, estimated at 9000 MiB of the 10156 MiB of room (it keeps slot 1
# too, the rest too small for a bare flock): the full check no longer fits beside
# it, so it is not run, and the check runs without dataflow in slot 3.
# shellcheck disable=SC2016 # expanded by the command's shell
env "${pool[@]}" FLEET_HEAVY_SLOTS=3 FLEET_HEAVY_DEFAULT_MIB=9000 bash "$here/../fleet/heavy.sh" bash -c 'touch "$1"; sleep 4' _ "$work/holder.up" 2>/dev/null &
holder=$!
for _ in $(seq 100); do [[ -e $work/holder.up ]] && break; sleep 0.05; done
out=$(run "${pe[@]}" FLEET_HEAVY_LOG="$log" FLEET_HEAVY_SLOTS=3 -- -x "$big")
check "a pool with no room for it beside a run: the full check is not run, and says why" \
  "$(grep -c "^checked (est [0-9]*): -x -- " <<<"$out") $(grep -c '^heavy.sh: not run (FLEET_HEAVY_TRY=1): memory: this run needs ~8800 MiB' <<<"$out")" "0 1"
check "the check runs without dataflow in a slot of its own, at its reduced floor (unlearned), with the note, and the checker's exit status" \
  "$(grep -c "^checked (est 385): $R -x -- .*big.sh\$" <<<"$out") $(grep -c '^note: .*big.sh checked without dataflow analysis or SC2086: the heavy pool has no room now for the 8800 MiB it needs beside its other runs; CI runs the full check (FLEET_SHELLCHECK_ALL=1 runs it here)$' <<<"$out") $(tail -1 <<<"$out")" "1 1 rc=0"
wait "$holder"
check "the two modes are two targets in the pool's log, the refused try none" \
  "$(awk -F'\t' '$9 ~ /big[.]sh$/ { print $9 }' "$log" | sort -u | wc -l) $(wc -l <"$log")" "2 2"
# Each mode learns its own peak: a lean peak does not move the full check's estimate.
fkey=$(awk -F'\t' 'NR == 1 { print $9 }' "$log") lkey=$(awk -F'\t' 'NR == 2 { print $9 }' "$log")
printf '1\t1\t0\t1\t9500\t3\t0\t-\t%s\n1\t1\t0\t1\t2600\t3\t0\t-\t%s\n' "$fkey" "$lkey" >>"$log"
out=$(run "${pe[@]}" FLEET_HEAVY_LOG="$log" -- -x "$big")
check "each mode learns its own peak: a higher learned full peak wins over the floor" "$(head -1 <<<"$out")" "checked (est 9500): -x -- $big"
out=$(run "${pe[@]}" FLEET_HEAVY_LOG="$log" FLEET_MEMINFO="$work/meminfo-low" -- -x "$big")
check "and the reduced run is estimated at its own" "$(grep '^checked' <<<"$out")" "checked (est 2600): $R -x -- $big"
check "room under the need runs it reduced without a try, the note naming the room" \
  "$(grep -c 'not run' <<<"$out") $(grep -c '^note: .*: 1953 MiB of room, under the 8800 MiB it needs;' <<<"$out")" "0 1"
out=$(run "${pe[@]}" FLEET_HEAVY_LOG="$log" FLEET_SHELLCHECK_ALL=1 FLEET_MEMINFO="$work/meminfo-low" -- -x "$big")
check "FLEET_SHELLCHECK_ALL=1 takes the full check's slot, waiting for it rather than trying" \
  "$(head -1 <<<"$out") $(grep -c 'not run' <<<"$out")" "checked (est 9500): -x -- $big 0"
# A target the log has not learned is admitted at its mode's need, not the pool's default (1 MiB here).
out=$(run "${pe[@]}" FLEET_HEAVY_LOG="$work/runs-new1.tsv" FLEET_MEMINFO="$work/meminfo-low" -- -x "$small")
check "an unlearned reduced run of the small files is admitted at the reduced floor, not their full need" \
  "$(grep '^checked' <<<"$out")" "checked (est 385): $R -x -- $small"
out=$(run "${pe[@]}" FLEET_HEAVY_LOG="$work/runs-new2.tsv" FLEET_SHELLCHECK_ALL=1 -- -x "$small" "$big")
check "FLEET_SHELLCHECK_ALL=1 on unlearned targets: each class is admitted at its full need" \
  "$(grep '^checked' <<<"$out" | tr '\n' '|')" "checked (est 2850): -x -- $small|checked (est 8800): -x -- $big|"
# A checker that itself exits 75 is not a refusal: the pool's reason file stays empty.
printf '%s\n' '#!/usr/bin/env bash' 'printf "checked:"; printf " %s" "$@"; echo' 'exit 75' >"$work/ex75-shellcheck"
chmod +x "$work/ex75-shellcheck"
check "a checker's own exit 75 is its status, with no reduced rerun and no note" \
  "$(run SHELLCHECK_BIN="$work/ex75-shellcheck" FLEET_CGROUP_ROOT="$open" -- -x "$big")" "checked: -x -- $big
rc=75"
# An exported FLEET_HEAVY_TRY=1 does not reach the reduced run: it waits for the busy slot, then runs.
# shellcheck disable=SC2016 # expanded by the command's shell
env "${pool[@]}" bash "$here/../fleet/heavy.sh" bash -c 'touch "$1"; sleep 3' _ "$work/holder2.up" 2>/dev/null &
holder=$!
for _ in $(seq 100); do [[ -e $work/holder2.up ]] && break; sleep 0.05; done
out=$(run "${pe[@]}" FLEET_HEAVY_LOG="$log" FLEET_HEAVY_TRY=1 FLEET_MEMINFO="$work/meminfo-low" -- -x "$big")
wait "$holder"
check "an exported FLEET_HEAVY_TRY=1 still gets a reduced check, waited for, not refused" \
  "$(grep -c "^checked (est [0-9]*): $R -x -- " <<<"$out") $(grep -c 'not run' <<<"$out") $(tail -1 <<<"$out")" "1 0 rc=0"
# Nor does it reach the full check FLEET_SHELLCHECK_ALL=1 asks for: that waits for the busy slot too.
# shellcheck disable=SC2016 # expanded by the command's shell
env "${pool[@]}" bash "$here/../fleet/heavy.sh" bash -c 'touch "$1"; sleep 3' _ "$work/holder3.up" 2>/dev/null &
holder=$!
for _ in $(seq 100); do [[ -e $work/holder3.up ]] && break; sleep 0.05; done
out=$(run "${pe[@]}" FLEET_HEAVY_LOG="$log" FLEET_HEAVY_TRY=1 FLEET_SHELLCHECK_ALL=1 -- -x "$big")
wait "$holder"
check "an exported FLEET_HEAVY_TRY=1 with FLEET_SHELLCHECK_ALL=1 still gets the full check, waited for, not refused" \
  "$(grep -c "^checked (est [0-9]*): -x -- " <<<"$out") $(grep -c 'not run' <<<"$out") $(tail -1 <<<"$out")" "1 0 rc=0"

# An interrupt (Ctrl-C: INT to the runner's process group) mid-class stops the
# runner once that run stops: the big files' run never starts. The stub marks
# which class started; INT is reset to default, as a terminal's foreground job has it.
# shellcheck disable=SC2016 # the stub's own variables
printf '%s\n' '#!/usr/bin/env bash' 'for a; do [[ $a == *big.sh ]] && { : >"$MARK.big"; exit 0; }; done' \
  ': >"$MARK.small"' 'exec sleep 20' >"$work/slow-shellcheck"
chmod +x "$work/slow-shellcheck"
started() { # MARK RC: which classes started, and the runner's exit status
  echo "$([[ -e $1.small ]] && echo small-started) $([[ -e $1.big ]] && echo big-started) rc=$2"
}
# Waits up to 60 s for the runner started under setsid as PG, then kills its whole
# group (a read blocked on the FIFO included), so a mistimed run never hangs the suite.
reap() { # PG
  for _ in $(seq 1200); do kill -0 "$1" 2>/dev/null || break; sleep 0.05; done
  kill -0 "$1" 2>/dev/null && kill -KILL -- "-$1"
  wait "$1"
}
interrupted() { # MARK [VAR=VALUE...] [-- FILE...]: INT to the runner's group once the small files' run starts
  local mark=$1 pg; shift
  local -a env=() files=("$small" "$big")
  while (( $# )) && [[ $1 != -- ]]; do env+=("$1"); shift; done
  (( $# )) && { shift; files=("$@"); }
  setsid env --default-signal=INT "${pool[@]}" SHELLCHECK_BIN="$work/slow-shellcheck" MARK="$mark" FLEET_PROC="$work/proc" \
    FLEET_CGROUP_ROOT="$open" FLEET_MEMINFO="$work/meminfo-roomy" "${env[@]}" bash "$runner" -x "${files[@]}" >"$mark.out" 2>&1 &
  pg=$!
  for _ in $(seq 200); do [[ -e $mark.small ]] && break; sleep 0.05; done
  [[ -e $mark.small && $pg =~ ^[1-9][0-9]*$ ]] && kill -INT -- "-$pg"
  reap "$pg"
  started "$mark" $?
}
check "an interrupt mid-class ends the runner with 130, and the next class never starts" \
  "$(interrupted "$work/int")" "small-started  rc=130"
check "so does one under a held slot, where each class runs here, not in the pool" \
  "$(interrupted "$work/int-held" FLEET_HEAVY_HELD=1)" "small-started  rc=130"
check "an interrupted last run exits 130 too, not with its own status" \
  "$(interrupted "$work/int-last" -- "$small")" "small-started  rc=130"
# An interrupt between runs, while the big files' room is read, still stops them
# before they start. The room is read from a FIFO, so the test knows the runner is
# there: opening it to write returns only once that read has it open.
# shellcheck disable=SC2016 # the stub's own variables
printf '%s\n' '#!/usr/bin/env bash' 'for a; do [[ $a == *big.sh ]] && { : >"$MARK.big"; exit 0; }; done' \
  ': >"$MARK.small"' >"$work/mark-shellcheck"
chmod +x "$work/mark-shellcheck"
mkfifo "$work/meminfo.fifo"
between() { # MARK group|runner [ROOM_FILE]: INT to the runner's group, or to it alone, while the big files' room is read
  local mark=$1 pg t; shift
  setsid env --default-signal=INT "${pool[@]}" SHELLCHECK_BIN="$work/mark-shellcheck" MARK="$mark" FLEET_PROC="$work/proc" \
    FLEET_CGROUP_ROOT="$open" FLEET_MEMINFO="$work/meminfo.fifo" bash "$runner" -x "$small" "$big" >"$mark.out" 2>&1 &
  pg=$! t=$!
  [[ $1 == group ]] && t=-$pg
  # shellcheck disable=SC2016 # expanded by the helper's shell
  timeout 20 bash -c 'cat -- "$1" >"$2"' _ "$work/meminfo-roomy" "$work/meminfo.fifo" # the small files' room
  # shellcheck disable=SC2016 # expanded by the helper's shell
  timeout 20 bash -c 'exec 3>"$1"; kill -INT -- "$2"; [[ -z $3 ]] || cat -- "$3" >&3' _ "$work/meminfo.fifo" "$t" "${2:-}"
  reap "$pg"
  started "$mark" $?
}
check "an interrupt to the group as the next class reads its room: that read fails, and its reduced run never starts" \
  "$(between "$work/btw-group" group)" "small-started  rc=130"
check "an interrupt to the runner alone as the next class reads its room: that read ends, and its full try never starts" \
  "$(between "$work/btw-runner" runner "$work/meminfo-roomy")" "small-started  rc=130"

# A caller holding a slot (FLEET_HEAVY_HELD=1: fleet heavy, a pool run, CI): no slot
# taken, so none refused or waited for; reduced, since its slot was not sized for the full check.
n0=$(wc -l <"$log")
out=$(run "${pe[@]}" FLEET_HEAVY_LOG="$log" FLEET_HEAVY_HELD=1 -- -x "$big")
check "under a held slot: reduced, the note naming the caller's slot, nothing in the pool's log" \
  "$(grep -c "^checked (est -): $R -x -- " <<<"$out") $(grep -c '^note: .*: the heavy slot its caller holds was not sized for the 8800 MiB it needs;' <<<"$out") $(( $(wc -l <"$log") - n0 ))" "1 1 0"
inside() { # [VAR=VALUE...] -- ARGS...: run, inside the caller's own flock on the pool's slot 1
  flock -o "$work/pool/heavy.lock" bash -c "$(declare -p pool work runner cg); $(declare -f run); run \"\$@\"" _ "$@"
}
check "inside the caller's flock with FLEET_HEAVY_HELD=1: run there in full when asked, not refused" \
  "$(inside FLEET_CGROUP_ROOT="$open" FLEET_HEAVY_HELD=1 FLEET_SHELLCHECK_ALL=1 -- -x "$big")" "checked: -x -- $big
rc=0"
out=$(inside FLEET_CGROUP_ROOT="$open" -- -x "$big")
check "without FLEET_HEAVY_HELD=1 the pool refuses a caller's own flock, as for any heavy run" \
  "$(grep -c 'already holds' <<<"$out") $(grep -c '^checked' <<<"$out") $(tail -1 <<<"$out")" "1 0 rc=2"

printf '\n%d passed, %d failed\n' "$pass" "$fail"
(( fail == 0 ))
