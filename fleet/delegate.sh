#!/usr/bin/env bash
# delegate.sh (`fleet delegate`): hand read-only research, drafts, a first-pass
# PR review or CI triage to another engine (Antigravity's agy, GitHub's
# Copilot) so the orchestrator's Claude quota goes to orchestration, final
# review and anything entering a paper or a team repo.
#
#   fleet delegate [--engine auto|agy|copilot] [--kind research|draft|review|ci]
#                  [--model M] [--dir REPO] [--timeout S] [--notify PANE]
#                  [--name TEXT] [--interactive] TASK-FILE
#   (--kind draft is refused while FLEET_REVIEW_CAP free-engine PRs wait for review: fleet prs)
#   fleet delegate msg ID TEXT     a follow-up to an interactive lane (TEXT - reads stdin)
#   fleet delegate read ID         the lane's latest answer
#   fleet delegate stop ID         end the lane, remove its snapshot
#   fleet delegate ls              the lanes, their state and their names
#
# --name is what the job is called on its card, in the Timeline and in ls;
# without it, the first line of the task that holds words. Plain text, cut at
# about 60 characters.
# Print mode (default) runs one locked, timed, memory-capped one-shot and prints
# one line: engine, model, status, path. `auto` falls back to the other engine
# on a quota, limit or auth failure, or when the engine denied itself a tool, and
# never to Claude: with both out the line
# says so and the orchestrator decides. A Copilot run refused with "exceeded your
# monthly quota" marks Copilot spent until the 1st (lib.sh spent_mark): auto
# skips it till then, --engine copilot still tries, and an answer clears it.
# --interactive opens a locked window of tmux session "engines" on the fleet's
# server, sends the task, and a watcher outside the model detects each turn's
# end (or a limit, timeout, or the window gone), saves the answer and tells the orchestrator through `fleet send`, so a
# locked engine never needs write or shell access to report back.
# The engine gets a read-only snapshot of the repo's committed files with
# secret-looking files removed, never the working tree. Every answer is stamped
# an unverified lead. Docs: docs/engines.md.
set -u
FLEET_TARGET=fleet::delegate
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
# shellcheck source=fleet/engines.sh
. "$here/engines.sh"

DEL_ROOT=$FLEET_STATE/delegate
ENG_SESSION=engines
SEND=${FLEET_SEND_CMD:-$here/send.sh}
TASK_MAX=${FLEET_DELEGATE_TASK_MAX:-65536}  # bytes of task text
SNAP_MAX_MB=${FLEET_DELEGATE_SNAP_MB:-300}  # a snapshot over this is refused
PRINT_TIMEOUT=${FLEET_DELEGATE_TIMEOUT:-600}
TURN_TIMEOUT=${FLEET_DELEGATE_TURN_TIMEOUT:-900}
POLL=${FLEET_DELEGATE_POLL:-2}
# Files that look like secrets never reach an engine, tracked or not.
SECRET_FILES=(-iname '.env' -o -iname '.env.*' -o -iname '*.env' -o -iname '.envrc' -o -iname '*.pem' -o -iname '*.key' -o -iname '*.p12' -o -iname '*.pfx' -o -iname '*.p8'
  -o -iname '*.jks' -o -iname '*.keystore' -o -iname '*.ppk' -o -iname 'id_rsa*' -o -iname 'id_dsa*' -o -iname 'id_ecdsa*' -o -iname 'id_ed25519*'
  -o -iname '.netrc' -o -iname '.npmrc' -o -iname '.pypirc' -o -iname '.pgpass' -o -iname '.htpasswd' -o -iname 'kubeconfig*' -o -iname '.kube' -o -iname '.git-credentials'
  -o -iname 'credentials*' -o -iname '*.kdbx' -o -iname 'secrets*' -o -iname '*secret*.json' -o -iname 'token.json' -o -iname '*.tfvars' -o -iname '*.tfstate'
  -o -iname 'service-account*.json' -o -iname '.aws' -o -iname '.ssh' -o -iname '.gnupg')
SECRET_KEEP=(! -iname '.env.example' ! -iname '.env.sample' ! -iname '.env.template')
# Engine configuration a folder trust would load (hooks run commands, MCP servers reach out):
# never in the snapshot, or a trusted interactive lane could run what the repo ships.
ENGINE_CONFIG=(.github/hooks .github/copilot .github/skills .github/agents .github/extensions .github/mcp.json .mcp.json .vscode/mcp.json .copilot .agents .agent _agents _agent .gemini .claude .codex .cursor mcp_config.json)

# Text on its way to another vendor's service that looks like a credential (stdin).
# sk- needs a digit among its first characters, so a kebab-case word (sk-learn-...) is no key.
SECRET_RE='(AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|glpat-[A-Za-z0-9_-]{20,}|xox[abpr]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{35}|hf_[A-Za-z0-9]{30,}|npm_[A-Za-z0-9]{30,}|GOCSPX-[A-Za-z0-9_-]{20,}|ya29\.[A-Za-z0-9_-]{20,}|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.|(^|[^A-Za-z0-9])sk-[A-Za-z0-9_-]{0,12}[0-9][A-Za-z0-9_-]{12,}|-----BEGIN [A-Z ]*PRIVATE KEY( BLOCK)?-----|aws_secret_access_key[[:space:]]*[=:])'
# grep's 1 is "no match"; its 2 (an error) counts as a match: fail closed.
looks_secret() { grep -Eq -- "$SECRET_RE"; (( $? != 1 )); }

# An absolute path outside every snapshot: /home, /mnt, /tmp, /root, ~, $HOME.
# A path under the repo root is rewritten before this runs, so it never matches.
# shellcheck disable=SC2016 # $HOME is the literal spelling a task file may use, not an expansion
OUTSIDE_PATH_RE='(^|[[:space:]"'\''`])(/home/|/mnt/|/tmp/|/root/|~/|\$HOME/|\$\{HOME\}/)'

usage() { sed -n '2,/^set -u/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'; }
# A refusal before any engine starts, on stderr for the caller. One that names
# its test (test=..., after the options parsed) also goes in the fleet log with
# what it compared; a usage error stays on stderr and leaves no trace behind.
die() { # MESSAGE [test=NAME KEY=VALUE...]
  local msg=$1
  shift
  err "$msg"
  (( $# )) && flog WARN "delegate refused: $msg" event=fleet.delegate.refused kind="${KIND:-}" engine="${ENGINE:-}" task="${TASK:-}" "$@" 2>/dev/null # err said it once
  exit 2
}
# snapshot's refusals: SNAP_TEST names the check, SNAP_INPUT what it read.
snap_refuse() { SNAP_TEST=$1 SNAP_INPUT=${3:-}; err "$2"; }

# A scope with a memory and task cap around a command, in the workers' slice as
# launch.sh gives a worker, with the command ranked first for the OOM killer
# (oom-tool.sh), so a cap kills the engine, not an agent;
# FLEET_SYSTEMD_RUN=none runs it bare (the suite, a box with no user manager).
# SCOPE_ARGV is the prefix (empty when bare), so the interactive window's command takes the same caps.
scope_prefix() { # NAME
  local run=${FLEET_SYSTEMD_RUN:-systemd-run}
  SCOPE_ARGV=() SCOPE_UNIT=""
  if [[ $run == none ]] || ! command -v "$run" >/dev/null 2>&1; then return; fi
  local -a slice rank=()
  read -ra slice <<<"$(fleet_slice_opts worker)"
  # Without the file (a checkout mid-switch) the engine runs unranked, not at all.
  [[ -r $FLEET_OOM_TOOL ]] && rank=(bash "$FLEET_OOM_TOOL")
  SCOPE_UNIT=fleet-delegate-$1-$(date +%s)
  SCOPE_ARGV=("$run" --user --scope --collect -q --unit="$SCOPE_UNIT" "${slice[@]}"
    -p MemoryMax="${FLEET_DELEGATE_MEM_MAX:-3G}" -p MemorySwapMax=0 -p TasksMax=256 "${rank[@]}")
}

new_id() { printf '%s-%s' "$(date +%m%d-%H%M%S)" "$(od -An -N2 -tx1 /dev/urandom | tr -d ' \n')"; }

valid_id() { [[ $1 =~ ^[0-9]{4}-[0-9]{6}-[0-9a-f]{4}$ && -d $DEL_ROOT/$1 ]]; }

meta_set() { # ID KEY=VALUE...: merge string fields into meta.json
  local id=$1 kv f=$DEL_ROOT/$1/meta.json
  shift
  local -a a=()
  for kv in "$@"; do a+=(--arg "${kv%%=*}" "${kv#*=}"); done
  [[ -f $f ]] || echo '{}' >"$f"
  jq -c "${a[@]}" '. + $ARGS.named' "$f" >"$f.tmp" && mv -f -- "$f.tmp" "$f"
}
# A job's name from stdin, as one plain line: the whole text, or with `task` the
# first line that holds a letter or a digit, without its Markdown marks, past any
# front matter, comment and code fence (a line is read to 500 characters). Control
# characters, and the marks that turn a line's direction, are taken out; past 60
# characters it is cut at a word. Nothing when it holds no word.
NAME_MAX=60
plain_name() { # [task]
  jq -Rsr --arg from "${1:-}" --argjson max "$NAME_MAX" '
    def plain: gsub("[\\p{Cc}\\s\u2028\u2029]+"; " ")
      | gsub("[\u061c\u200b\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]"; "") | gsub("^ +| +$"; "");
    def unmarked: plain | select(test("^(```|~~~)") | not)
      | sub("^((#{1,6}|>|[-*+]( \\[[ xX]\\])?) +)+"; "") | sub("^Task: +"; "") | gsub("(?<a>^|[ (])\\*\\*(?<w>[^* ]([^*]*[^* ])?)\\*\\*"; .a + .w) | gsub("`"; "");
    def cut: if length <= $max then . else
      (if .[$max:$max + 1] == " " then .[:$max] else .[:$max] | sub(" [^ ]*$"; "") end) + "…" end;
    # The task past its front matter and its comments; one left open hides nothing.
    def body: .[:8000] | sub("^[\\s\ufeff]+"; "")
      | (split("\n") | (map(sub("\\s+$"; ""))) as $l | ($l[1:] | index($l[0])) as $end
          | if ($l[0] | IN("---", "+++")) and $end != null then .[$end + 2:] else . end | join("\n"))
      | split("<!--") | .[0], (.[1:][] | index("-->") as $end | if $end then .[$end + 3:] else . end);
    first((if $from == "task" then [body] | join("") | split("\n")[] | .[:500] | unmarked else .[:500] | plain end) | select(test("[\\p{L}\\p{N}]")) | cut) // empty'
}
# What a job is called, from its record: its name, else (a job from before names,
# or a task with no words) its kind and engine. hooks/klepsydra-engine.sh says the
# same on the card; test_delegate.sh holds the two together.
CALLED_JQ='def called: (.name | strings | select(. != "")) // ([
    {research: "Research", draft: "Draft", review: "Review", ci: "CI triage"}[.kind | strings // ""],
    {agy: "Antigravity", copilot: "Copilot"}[.engine | strings // ""]] | map(strings) | join(", "));'
# The pid of lane ID's live watcher, or fails. A watcher exits after each turn, so
# the recorded pid may be stale and reused: it counts only while its command line
# still is this lane's `__watch`.
watcher_pid() { # ID
  local p
  p=$(cat "$DEL_ROOT/$1/watch.pid" 2>/dev/null)
  [[ $p =~ ^[0-9]+$ ]] || return 1
  { tr '\0' ' ' <"/proc/$p/cmdline"; } 2>/dev/null | grep -q -- "__watch $1 " || return 1
  printf '%s' "$p"
}
meta_get() { jq -r --arg k "$2" '.[$k] // empty' "$DEL_ROOT/$1/meta.json" 2>/dev/null; } # ID KEY

# A read-only copy of REPO's committed files without anything secret-looking, in
# SNAP, with TASK-FILE as TASK.md and the helper rules in AGENTS.md. The working
# tree is never exposed: .env files are usually untracked, and a tracked one
# is filtered out anyway.
SNAP_DROPPED=0 SNAP_BINARY=0
snapshot() { # REPO SNAP (sets SNAP_DROPPED); TASK_TEXT is the task
  local repo=$1 snap=$2 top mb
  SNAP_DROPPED=0 SNAP_BINARY=0
  top=$(git -C "$repo" rev-parse --show-toplevel 2>/dev/null) || { snap_refuse git_repo "$repo is not inside a git repository" "$repo"; return 1; }
  [[ $top != "$HOME" && $top != / ]] || { snap_refuse not_home_or_root "refusing to snapshot $top" "$top"; return 1; }
  mkdir -p -- "$snap" || return 1
  timeout 120 git -C "$top" archive --format=tar HEAD | tar -x -C "$snap" 2>/dev/null || { snap_refuse git_archive "git archive of $top failed" "$top"; return 1; }
  # A tracked symlink can point at a file outside the snapshot, which a read tool follows.
  find "$snap" -type l -delete 2>/dev/null
  local c
  for c in "${ENGINE_CONFIG[@]}"; do rm -rf -- "${snap:?}/${c:?}"; done
  # agy reads hooks, plugin and MCP lists from plugin folders too: those files by name, wherever they sit.
  find "$snap" -type f \( -iname hooks.json -o -iname plugins.json -o -iname skills.json -o -iname mcp_config.json \) -delete 2>/dev/null
  # Whole directories too (secrets/, credentials/, .env/): pruned, not walked, then checked.
  find "$snap" -mindepth 1 \( "${SECRET_FILES[@]}" \) "${SECRET_KEEP[@]}" -prune -exec rm -rf -- {} + || { snap_refuse secret_filter "the secret filter failed"; return 1; }
  [[ -z $(find "$snap" -mindepth 1 \( "${SECRET_FILES[@]}" \) "${SECRET_KEEP[@]}" -print -quit) ]] || { snap_refuse secret_filter_complete "the secret filter left a file behind"; return 1; }
  # Files with a NUL byte anywhere (UTF-16, compiled, archives) hold what a text scan cannot see and no
  # text engine reads them: withheld first (grep -l stops at the first match, but a file with no newline is
  # held whole while it is read, which is why the size cap below runs before it).
  local list=$snap.dropped dropped=0 rc nul big
  # A file this large is no source a review needs, and the scans would hold it whole in memory.
  big=$(find "$snap" -type f -size +"${FLEET_DELEGATE_FILE_MB:-25}"M -print -delete 2>/dev/null | wc -l)
  LC_ALL=C grep -rlaZP --exclude-dir=.git '\x00' "$snap" >"$list.bin" 2>/dev/null
  rc=$?
  (( rc <= 1 )) || { rm -f -- "${list:?}" "${list:?}.bin"; snap_refuse binary_scan "the binary scan failed"; return 1; }
  nul=$(tr -cd '\0' <"$list.bin" | wc -c)
  xargs -0 -r rm -f -- <"$list.bin"
  rm -f -- "${list:?}.bin"
  # Then by content: a text file that holds what looks like a credential does not go either.
  grep -rlaZE --exclude-dir=.git -e "$SECRET_RE" "$snap" >"$list" 2>/dev/null
  rc=$?
  (( rc <= 1 )) || { rm -f -- "${list:?}"; snap_refuse content_scan "the content scan failed"; return 1; }
  dropped=$(tr -cd '\0' <"$list" | wc -c)
  xargs -0 -r rm -f -- <"$list"
  SNAP_BINARY=$(( nul + big ))
  if (( dropped )); then
    flog INFO "snapshot: files withheld for looking like a credential" event=fleet.delegate.files_withheld count="$dropped" files="$(tr '\0' ' ' <"$list" | sed "s|$snap/||g" | cut -c1-300)"
    SNAP_DROPPED=$dropped
  fi
  (( SNAP_BINARY )) && flog INFO "snapshot: binary or oversized files withheld" event=fleet.delegate.files_withheld count="$SNAP_BINARY"
  rm -f -- "${list:?}"
  mb=$(du -sm -- "$snap" | cut -f1)
  (( mb <= SNAP_MAX_MB )) || { snap_refuse snapshot_size "the snapshot of $top is ${mb} MB, over the ${SNAP_MAX_MB} MB limit" "${mb} MB > ${SNAP_MAX_MB} MB"; return 1; }
  if ! { { if [[ -f $snap/AGENTS.md ]]; then cat -- "$snap/AGENTS.md"; printf '\n\n'; fi
           cat -- "${FLEET_ENGINE_RULES:-$FLEET_HOOK_DIR/klepsydra-engine-rules.md}"; } >"$snap/AGENTS.md.new" 2>/dev/null &&
         mv -f -- "$snap/AGENTS.md.new" "$snap/AGENTS.md"; }; then
    snap_refuse rules_readable "the helper rules cannot be read" "${FLEET_ENGINE_RULES:-$FLEET_HOOK_DIR/klepsydra-engine-rules.md}"; return 1
  fi
  # The engine is told, so a review does not read a missing file as an absent one.
  if (( SNAP_DROPPED )); then printf '\n\n%s file(s) were withheld from this copy because they looked like they hold a credential.\n' "$SNAP_DROPPED" >>"$snap/AGENTS.md"; fi
  if (( SNAP_BINARY )); then printf '\n\n%s binary or very large file(s) were left out of this copy.\n' "$SNAP_BINARY" >>"$snap/AGENTS.md"; fi
  # The repo root, each way bash would spell it: as git names it, as the
  # caller's folder does through a link, and from ~, $HOME or ${HOME}; each a
  # literal (a dot or bar in a folder name is no pattern), the longest first.
  local roots=("$top") logical cdup r outside
  r=${REPO_SPELLED:-$repo}
  cdup=$(git -C "$r" rev-parse --show-cdup 2>/dev/null) && logical=$(cd -- "$r/${cdup:-.}" 2>/dev/null && pwd -L) &&
    [[ $logical != "$top" ]] && roots+=("$logical")
  for r in "${roots[@]}"; do
    # shellcheck disable=SC2088 # ~ is the literal spelling a task file may use
    [[ $r == "$HOME"/* ]] && roots+=("~/${r#"$HOME"/}" "\$HOME/${r#"$HOME"/}" "\${HOME}/${r#"$HOME"/}")
  done
  awk 'NR == FNR { tops[++n] = $0; next }
    { for (k = 1; k <= n; k++) { out = ""; while ((i = index($0, tops[k])) > 0) { out = out substr($0, 1, i - 1); $0 = substr($0, i + length(tops[k])) } $0 = out $0 } print }' \
    <(printf '%s/\n' "${roots[@]}" | awk '{ print length($0) "\t" $0 }' | sort -rn | cut -f2-) <(printf '%s' "$TASK_TEXT") >"$snap/TASK.md" || return 1
  outside=$(grep -Eom1 -- "${OUTSIDE_PATH_RE}[^[:space:]\"'\`]*" "$snap/TASK.md" 2>/dev/null || true)
  if [[ -n $outside ]]; then
    outside=${outside#[[:space:]\"\'\`]}
    r=$outside
    # shellcheck disable=SC2088 # matches the literal ~/ spelling found in the task
    case $r in "~/"*) r=$HOME/${r#"~/"} ;; "\$HOME/"*) r=$HOME/${r#"\$HOME/"} ;; "\${HOME}/"*) r=$HOME/${r#"\${HOME}/"} ;; esac
    snap_refuse no_outside_path "TASK.md names $outside ($r), outside the snapshot of $top: inline the file or use a path relative to $top" "$outside"
    return 1
  fi
  chmod -R a-w -- "$snap"
}
drop_snapshot() { # DIR (a snapshot is read-only; it is made writable only to be removed)
  [[ -n ${1:-} && $1 == "$DEL_ROOT"/*/work && $1 != *..* ]] || return 0
  chmod -R u+w -- "$1" 2>/dev/null
  rm -rf -- "${1:?}"
}

stamp() { # ENGINE MODEL: the header of every answer
  printf '> Unverified lead from %s (%s) on %s. Read-only helper: check what you use against the source.\n\n' "$1" "$2" "$(date '+%F %T')"
}

# The one line a caller reads.
report() { # ID ENGINE MODEL STATUS PATH [NOTE]
  printf 'engine=%s model=%s status=%s path=%s id=%s%s\n' "$2" "$3" "$4" "$5" "$1" "${6:+ note=$6}"
}

notify() { # ID TEXT: tell the orchestrator (or the pane that asked) through fleet send
  local id=$1 pane got
  pane=$(meta_get "$id" notify)
  [[ -n $pane ]] || return 0
  got=$("$SEND" "$pane" - <<<"$2" 2>/dev/null) || true
  meta_set "$id" notified="${got:-failed}"
  flog INFO "delegate notified" event=fleet.delegate.notified id="$id" pane="$pane" result="${got:-failed}"
}

# Where a notification goes: the pane that asked if it is on the fleet's tmux
# server, else the orchestrator's.
notify_target() { # EXPLICIT
  if [[ -n $1 ]]; then printf '%s' "$1"; return; fi
  if [[ -n ${TMUX:-} && -n ${TMUX_PANE:-} ]] && fleet_socket "${TMUX%%,*}"; then printf '%s' "$TMUX_PANE"; return; fi
  [[ -z $(orchestrator) ]] || echo orchestrator # whoever that is when it ends
}

# --- print mode ---

run_print() { # ID ENGINE MODEL KIND SNAP TIMEOUT  -> sets RUN_STATUS, RUN_TEXT
  local id=$1 engine=$2 model=$3 kind=$4 snap=$5 timeout=$6 dir=$DEL_ROOT/$1 settings="" rc
  local prompt="Read TASK.md in the working folder and carry it out. Follow AGENTS.md."
  if [[ $engine == agy ]]; then
    settings=$dir/agy-settings.json
    eng_settings "$kind" "$snap" "$settings" || { RUN_STATUS=error RUN_TEXT="the lock policy ($ENG_LOCK) cannot be read; nothing was started"; return; }
  fi
  eng_argv "$engine" print "$model" "$kind" "$settings" "$prompt" || { RUN_STATUS=error RUN_TEXT="no print lane for $engine"; return; }
  # On record before the stop file is asked, so fleet stop --all sees the job or the job sees the file.
  scope_prefix "$id"
  meta_set "$id" unit="$SCOPE_UNIT"
  if stop_refuses "delegate $id not started"; then RUN_STATUS=stopped RUN_TEXT=$STOPPED_SAID; return; fi
  (cd "$snap" && engine_env "$FLEET_DEFAULT_CONFIG" "${SCOPE_ARGV[@]}" timeout -k 10 "$timeout" "${ENG_ARGV[@]}" </dev/null >"$dir/$engine.out" 2>"$dir/$engine.err")
  rc=$?
  RUN_TEXT=$(head -c "${FLEET_DELEGATE_OUT_MAX:-1048576}" "$dir/$engine.out" 2>/dev/null)
  if (( rc == 124 || rc == 137 )); then RUN_STATUS="timeout"; return; fi
  RUN_STATUS=$(eng_classify "$rc" "$RUN_TEXT" "$(head -c 4000 "$dir/$engine.err" 2>/dev/null)")
  [[ $engine == copilot ]] || return 0
  # Copilot's monthly refusal (a failed run's own line; live, exit 1) marks it
  # spent until the 1st; a run that answers shows it has credits again (#849).
  if [[ $RUN_STATUS == limit ]] && (( rc != 0 )) && copilot_refused "$RUN_TEXT"$'\n'"$(head -c 4000 "$dir/$engine.err" 2>/dev/null)" delegate; then
    flog WARN "delegate: Copilot's monthly quota is spent; marked until its reset" event=fleet.delegate.spent id="$id" engine=copilot
  elif [[ $RUN_STATUS == ok ]]; then
    spent_clear copilot
  fi
}

# auto's ORDER for KIND, less each engine marked spent until its reset (#849),
# which SKIPPED names ("copilot:spent,"). No subshell: both are globals.
ORDER="" SKIPPED=""
auto_order() { # KIND
  local e now
  now=${FLEET_NOW:-}
  [[ $now =~ ^[0-9]+$ ]] || printf -v now '%(%s)T' -1
  ORDER="" SKIPPED=""
  for e in $(eng_order "$1"); do
    if spent_until "$e" "$now" >/dev/null; then SKIPPED+="$e:spent,"; else ORDER+="$e "; fi
  done
}

# Who runs job ID: this process, for fleet stop --all (a pid is another process's later, its start is not).
runner_mark() { meta_set "$1" runner="$$" runner_start="$(proc_start "$$")"; } # ID

cmd_print() { # args after option parsing
  local id dir snap engine model kind order e t0 status="" text="" used="" note="" prior=""
  id=$(new_id) kind=$KIND
  dir=$DEL_ROOT/$id snap=$DEL_ROOT/$id/work
  mkdir -p -- "$dir" || die "cannot write in $DEL_ROOT"
  runner_mark "$id"
  meta_set "$id" name="$NAME" kind="$kind" mode=print dir="$REPO" notify="$NOTIFY" caller_session="${CLAUDE_CODE_SESSION_ID:-}" trace_id="$FLEET_TRACE_ID" parent_trace="${FLEET_CALLER_TRACE:-}"
  snapshot "$REPO" "$snap" || { flog WARN "delegate refused" event=fleet.delegate.refused id="$id" why="snapshot" test="${SNAP_TEST:-snapshot}" input="${SNAP_INPUT:-}" 2>/dev/null; drop_snapshot "$snap"; report "$id" - - refused "$dir" "snapshot"; return 1; }
  if [[ $ENGINE == auto ]]; then auto_order "$kind"; order=$ORDER note=$SKIPPED; else order=$ENGINE; fi
  t0=$SECONDS
  for e in $order; do
    eng_can "$e" print || continue
    eng_has "$e" || { note+="$e:missing,"; continue; }
    model=${MODEL:-$(eng_model "$e" "$kind")}
    run_print "$id" "$e" "$model" "$kind" "$snap" "$TIMEOUT"
    status=$RUN_STATUS text=$RUN_TEXT used=$e
    note+="$e:$status,"
    if [[ $ENGINE == auto && ( $status == limit || $status == auth || $status == denied ) ]]; then
      # What it said may be an answer that mentions a limit: kept below the next engine's.
      [[ -n $text ]] && prior+=$'\n'"Earlier output of $e (read as $status):"$'\n```\n'"$(printf '%s' "$text" | head -c 2000)"$'\n```\n'
      continue
    fi
    break
  done
  drop_snapshot "$snap"
  if [[ -z $used ]]; then
    flog WARN "delegate: no engine available" event=fleet.delegate.no_engine id="$id" kind="$kind" note="$note"
    report "$id" - - unavailable "$dir" "${note:-none}"
    return 3
  fi
  local out=$dir/answer.md
  if [[ $status == ok ]]; then
    { stamp "$used" "$model"; printf '%s\n' "$text"; printf '%s' "$prior"; } >"$out"
  else
    { stamp "$used" "$model"; printf 'No answer: %s.\n' "$status"
      if [[ -s $dir/$used.err ]]; then printf '\nstderr:\n```\n'; head -c 2000 "$dir/$used.err"; printf '\n```\n'; fi
      # A reply that read as a limit may be an answer that mentions one: keep it.
      if [[ -n $text ]]; then printf '\nstdout:\n```\n'; printf '%s' "$text" | head -c 2000; printf '\n```\n'; fi
      printf '%s' "$prior"; } >"$out"
  fi
  # Both engines out: say so, never fall to Claude.
  if [[ $ENGINE == auto && ( $status == limit || $status == auth || $status == denied ) ]]; then status="both-out"; fi
  meta_set "$id" engine="$used" model="$model" status="$status" secs="$((SECONDS - t0))" tried="${note%,}"
  flog INFO "delegate call" event=fleet.delegate.called id="$id" engine="$used" model="$model" kind="$kind" mode=print status="$status" secs="$((SECONDS - t0))" path="$out"
  # An engine that could not do the task answers, and says so in its first lines
  # (a lane that could not open a URL would otherwise read as ok).
  local blocked
  blocked=$(head -n 12 -- "$out" 2>/dev/null | grep -m1 -iE '^[[:space:]]*(\*\*)?blocked\b' | cut -c1-300)
  if [[ $status == ok && -n $blocked ]]; then
    meta_set "$id" outcome=blocked
    flog WARN "delegate answer says it was blocked" event=fleet.delegate.blocked id="$id" engine="$used" model="$model" kind="$kind" said="$blocked"
  fi
  report "$id" "$used" "$model" "$status" "$out" "${note%,}"
  [[ -n $NOTIFY ]] && notify "$id" "[fleet delegate] $id engine=$used status=$status answer=$out (an unverified lead: read it, verify what you use)"
  [[ $status == ok ]]
}

# --- interactive lanes ---

# A lane's screen without agy's Remote Control lines (#448): their link opens the session, so it is
# kept out of screen.txt and answer.md. Only agy's own block goes, by its indent: an answer may name such a link.
pane_screen() { # PANE
  t capture-pane -p -J -S -3000 -t "$1" 2>/dev/null | no_remote_lines
}
no_remote_lines() {
  awk '
    /^> \/remote-control *$/ { next }
    /^ *⎿ +Remote control o(n|ff)/ || /^     Open https:\/\/antigravity\.google\.com\/r\// { on = 1; next }
    on && /^     / { next }
    { on = 0; print }'
}
# Lane ID's pane, only while that pane id still names the lane's own window: after a tmux
# server restart the same %N can be another session's pane, which must get no keys and no kill;
# a pane the fleet's pane-died hook brought back keeps its id and name, so its process counts too.
lane_pane() { # ID
  local pane win pid
  pane=$(meta_get "$1" pane) win=$(meta_get "$1" window) pid=$(meta_get "$1" pid)
  [[ -n $pane && -n $win && -n $pid && $(t display-message -p -t "$pane" '#{pane_id} #{window_name} #{pane_pid}' 2>/dev/null) == "$pane $win $pid" ]] || return 1
  printf '%s' "$pane"
}

# Paste TEXT into PANE as a bracketed paste, then Enter, and confirm the engine
# started a turn; one more Enter if it did not. Only into an idle prompt.
deliver() { # ENGINE PANE TEXT
  local engine=$1 pane=$2 text=$3 st
  st=$(eng_state "$engine" "$(pane_screen "$pane")")
  [[ $st == idle || $st == limit || $st == auth ]] || { echo "not-idle:$st"; return 1; }
  pane_paste "$pane" < <(printf '%s' "$text") || { echo not-delivered; return 1; }
  sleep 0.5
  local pre now
  for _ in 1 2; do
    pre=$(pane_screen "$pane")
    t send-keys -t "$pane" Enter
    for _ in $(seq 20); do
      sleep 0.5
      now=$(pane_screen "$pane")
      st=$(eng_state "$engine" "$now")
      # Sent: the turn shows busy, or a reply so quick it never did has changed the screen.
      if [[ $st == busy ]] || { [[ $st == idle || $st == limit ]] && [[ $now != "$pre" ]]; }; then echo sent; return 0; fi
    done
  done
  echo not-delivered
  return 1
}

cmd_interactive() {
  local id dir snap engine model kind order e pane name settings st=""
  id=$(new_id) kind=$KIND
  dir=$DEL_ROOT/$id snap=$DEL_ROOT/$id/work
  mkdir -p -- "$dir" || die "cannot write in $DEL_ROOT"
  local skipped=""
  if [[ $ENGINE == auto ]]; then auto_order "$kind"; order=$ORDER skipped=$SKIPPED; else order=$ENGINE; fi
  engine=""
  for e in $order; do eng_can "$e" interactive && eng_has "$e" && { engine=$e; break; }; done
  [[ -n $engine ]] || { report "$id" - - unavailable "$dir" "no interactive lane for: ${order:-none}${skipped:+ (${skipped%,})}"; return 3; }
  model=${MODEL:-$(eng_model "$engine" "$kind")}
  runner_mark "$id"
  meta_set "$id" name="$NAME" kind="$kind" mode=interactive dir="$REPO" engine="$engine" model="$model" status=starting notify="$(notify_target "$NOTIFY")" caller_session="${CLAUDE_CODE_SESSION_ID:-}" trace_id="$FLEET_TRACE_ID" parent_trace="${FLEET_CALLER_TRACE:-}"
  snapshot "$REPO" "$snap" || { flog WARN "delegate refused" event=fleet.delegate.refused id="$id" why="snapshot" test="${SNAP_TEST:-snapshot}" input="${SNAP_INPUT:-}" 2>/dev/null; drop_snapshot "$snap"; report "$id" - - refused "$dir" snapshot; return 1; }
  settings=$dir/agy-settings.json
  eng_settings "$kind" "$snap" "$settings" || { flog WARN "delegate refused" event=fleet.delegate.refused id="$id" why="lock policy unreadable" engine="$engine"; drop_snapshot "$snap"; report "$id" "$engine" "$model" refused "$dir" "lock policy unreadable"; return 1; }
  eng_argv "$engine" interactive "$model" "$kind" "$settings" "" || { drop_snapshot "$snap"; return 1; }
  name=eng-$engine-$id
  local cmd
  scope_prefix "$id"
  # Its own session, not the caller's helper: no agent's names in its window (t keeps
  # them out of a server it starts; docs/faces.md).
  # The pane reads the settings itself (__engine), so what they keep is in no command.
  printf -v cmd '%q ' env -u KLEPSYDRA_AGENT -u KLEPSYDRA_SESSION -u KLEPSYDRA_SUCCEEDS -u KERYX_VOICE \
    FLEET_DEFAULT_CONFIG="$FLEET_DEFAULT_CONFIG" FLEET_ENGINE_PASS="$(engine_pass "$FLEET_DEFAULT_CONFIG")" bash "$here/delegate.sh" __engine "${SCOPE_ARGV[@]}" "${ENG_ARGV[@]}"
  if stop_refuses "delegate $id not started"; then
    meta_set "$id" status=stopped; drop_snapshot "$snap"
    report "$id" "$engine" "$model" stopped "$dir"
    return 1
  fi
  if t has-session -t "=$ENG_SESSION" 2>/dev/null; then
    pane=$(t new-window -d -P -F '#{pane_id}' -t "=$ENG_SESSION:" -n "$name" -c "$snap" "$cmd")
  else
    pane=$(t new-session -d -P -F '#{pane_id}' -s "$ENG_SESSION" -n "$name" -c "$snap" "$cmd")
  fi
  t resize-window -t "$pane" -x 200 -y 50 2>/dev/null
  [[ $pane =~ ^%[0-9]+$ ]] || { drop_snapshot "$snap"; report "$id" "$engine" "$model" error "$dir" "tmux could not open a window"; return 1; }
  # The window keeps its machine name, which lane_pane finds it by; the readable one is the pane's title.
  # tmux expands a title as a format, where #(...) is a shell command: a doubled # is a plain one. A ; at its end would part two commands.
  local called
  called=$(jq -r "$CALLED_JQ called" "$dir/meta.json")
  called=${called//\#/\#\#}
  [[ $called != *\; ]] || called="${called%;}\\;"
  t select-pane -t "$pane" -T "$called"
  meta_set "$id" pane="$pane" window="$name" pid="$(t display-message -p -t "$pane" '#{pane_pid}')" prompt="Read TASK.md in the working folder and carry it out. Follow AGENTS.md."
  # The engine's prompt must show before the task goes in.
  local trusted=0
  for _ in $(seq 60); do
    st=$(eng_state "$engine" "$(pane_screen "$pane")")
    if [[ $st == trust ]] && (( ! trusted )); then t send-keys -t "$pane" "$(eng_trust_key "$engine")"; trusted=1; fi
    [[ $st == idle || $st == limit || $st == auth ]] && break
    sleep 1
  done
  if [[ $st != idle ]]; then
    meta_set "$id" status="$st"
    pane_screen "$pane" >"$dir/screen.txt"
    flog WARN "delegate: lane did not reach its prompt" event=fleet.delegate.lane_not_ready id="$id" engine="$engine" state="$st"
    t kill-window -t "$pane" 2>/dev/null; drop_snapshot "$snap"
    report "$id" "$engine" "$model" "${st/unknown/error}" "$dir/screen.txt"
    return 1
  fi
  deliver "$engine" "$pane" "Read TASK.md in the working folder and carry it out. Follow AGENTS.md." >"$dir/deliver.txt" || {
    meta_set "$id" status=not-delivered; t kill-window -t "$pane" 2>/dev/null; drop_snapshot "$snap"
    report "$id" "$engine" "$model" not-delivered "$dir"; return 1; }
  meta_set "$id" status=working turn=0
  flog INFO "delegate lane started" event=fleet.delegate.lane_started id="$id" engine="$engine" model="$model" kind="$kind" pane="$pane" window="$name"
  start_watcher "$id"
  report "$id" "$engine" "$model" working "$dir/answer.md" "pane=$pane window=$name"
}

start_watcher() { # ID
  local id=$1
  # The watcher outlives this call: its own session. It inherits the lane's lock fd on purpose (a second follow-up is refused until it ends).
  setsid nohup bash "$here/delegate.sh" __watch "$id" </dev/null >>"$DEL_ROOT/$id/watch.log" 2>&1 &
  echo $! >"$DEL_ROOT/$id/watch.pid"
}

# The watcher: one pass every POLL seconds until the lane ends. A turn ends when
# the engine is idle again after a busy spell; a limit, a timeout or a closed
# window ends the watch (the lane stays for the orchestrator to read or stop).
cmd_watch() { # ID
  # Started right after a prompt went in (deliver saw the turn begin), so a reply
  # that finished before the first poll is still a turn end: seen_busy starts at 1.
  local id=$1 pane engine st seen_busy=1 turn started screen ans dir=$DEL_ROOT/$1
  pane=$(meta_get "$id" pane) engine=$(meta_get "$id" engine)
  turn=$(meta_get "$id" turn); turn=${turn:-0}
  started=$SECONDS
  FLEET_TARGET=fleet::delegate-watch
  while :; do
    sleep "$POLL"
    if ! lane_pane "$id" >/dev/null; then
      meta_set "$id" status=gone
      flog WARN "delegate lane gone" event=fleet.delegate.lane_gone id="$id" engine="$engine"
      notify "$id" "[fleet delegate] $id engine=$engine status=gone: the window closed (answer so far: $dir/answer.md)"
      return 0
    fi
    screen=$(pane_screen "$pane")
    st=$(eng_state "$engine" "$screen" "$(meta_get "$id" prompt)")
    case $st in
      busy) seen_busy=1 ;;
      limit | auth)
        printf '%s\n' "$screen" >"$dir/screen.txt"
        [[ $engine == copilot && $st == limit ]] && copilot_refused "$(eng_answer "$engine" "$screen" "$(meta_get "$id" prompt)")" delegate &&
          flog WARN "delegate: Copilot's monthly quota is spent; marked until its reset" event=fleet.delegate.spent id="$id" engine=copilot
        { stamp "$engine" "$(meta_get "$id" model)"; eng_answer "$engine" "$screen" "$(meta_get "$id" prompt)"; } >"$dir/answer.md"
        meta_set "$id" status="$st"
        flog WARN "delegate lane stopped on a limit" event=fleet.delegate.lane_limited id="$id" engine="$engine" state="$st"
        notify "$id" "[fleet delegate] $id engine=$engine status=$st: the lane stopped (screen: $dir/screen.txt; the reply is in $dir/answer.md in case it is an answer that mentions a limit). Re-run with the other engine."
        return 0 ;;
      idle)
        # Idle with no echo of the prompt sent, or no reply under it, is the gap before the engine's busy footer shows: not a turn end.
        if (( seen_busy )) && [[ -n $(eng_answer "$engine" "$screen" "$(meta_get "$id" prompt)") ]]; then
          turn=$((turn + 1))
          ans=$(eng_answer "$engine" "$screen" "$(meta_get "$id" prompt)")
          { stamp "$engine" "$(meta_get "$id" model)"; printf '%s\n' "$ans"; } >"$dir/answer-$turn.md"
          # An answer shows Copilot has credits again, as in print mode (#849).
          [[ $engine == copilot ]] && spent_clear copilot
          cp -f -- "$dir/answer-$turn.md" "$dir/answer.md"
          printf '%s\n' "$screen" >"$dir/screen.txt"
          meta_set "$id" status=idle turn="$turn"
          flog INFO "delegate turn done" event=fleet.delegate.turn_done id="$id" engine="$engine" turn="$turn" path="$dir/answer.md"
          notify "$id" "[fleet delegate] $id engine=$engine status=ok turn=$turn answer=$dir/answer.md (an unverified lead: read it, verify what you use; follow up: fleet delegate msg $id TEXT)"
          return 0
        fi ;;
    esac
    if (( SECONDS - started > TURN_TIMEOUT )); then
      t send-keys -t "$pane" Escape 2>/dev/null
      printf '%s\n' "$screen" >"$dir/screen.txt"
      meta_set "$id" status=timeout
      # The last reply on screen, whatever turn it belongs to, labeled: the prompt's echo never matched.
      { stamp "$engine" "$(meta_get "$id" model)"; echo "Best effort after a timeout (no echo of the prompt sent was matched): the last reply on screen, perhaps an earlier turn's."; echo; eng_answer "$engine" "$screen"; } >"$dir/answer-unverified.md"
      flog WARN "delegate lane timed out" event=fleet.delegate.lane_timed_out id="$id" engine="$engine" secs="$((SECONDS - started))"
      notify "$id" "[fleet delegate] $id engine=$engine status=timeout after ${TURN_TIMEOUT}s (screen: $dir/screen.txt; best effort: $dir/answer-unverified.md)"
      return 0
    fi
  done
}

cmd_msg() { # ID TEXT
  local id=$1 text engine pane got
  shift
  ! stop_refuses "message to delegate $id not sent" || { echo stopped; return 1; }
  valid_id "$id" || die "no lane $id" test=lane_exists asked="$id" # not id=: no such lane, no unit
  fleet_start_unit "$(meta_get "$id" trace_id)" # a follow-up is part of its lane's unit
  # Cleaned here too: the checks below, and the echo the turn's end is read from, are of what goes in.
  local whose
  whose=pane=$(meta_get "$id" pane)
  plain_text "$whose" < <(if [[ ${1:-} == - && $# -eq 1 ]]; then cat; else printf '%s' "$*"; fi) || die "the message could not be cleaned" test=msg_plain id="$id"
  text=$PLAIN
  plain_said "$whose"
  [[ -n ${text//[[:space:]]/} ]] || die "nothing to send" test=msg_nonempty id="$id"
  # One short line: both engines fold a long or multi-line paste into a placeholder, and the turn end is read from the echo.
  text=$(tr -s '[:space:]' ' ' <<<"$text" | sed 's/^ //; s/ $//')
  local bytes
  bytes=$(printf '%s' "$text" | wc -c)
  (( bytes <= ${FLEET_DELEGATE_MSG_MAX:-700} )) || die "the message is over ${FLEET_DELEGATE_MSG_MAX:-700} bytes: its echo would fold into a paste marker and the turn could not be read; put long text in a task file and start a lane on it" test=msg_size id="$id" bytes="$bytes" max="${FLEET_DELEGATE_MSG_MAX:-700}"
  if looks_secret <<<"$text"; then die "the message holds what looks like a secret; nothing was sent" test=no_secret id="$id"; fi
  # Two follow-ups at once would start two watchers: one holds the lane's lock (the watcher it starts keeps it until it ends).
  local lfd
  exec {lfd}>"$DEL_ROOT/$id/msg.lock"
  flock -n "$lfd" || { echo "not-idle:turn-pending"; return 1; }
  engine=$(meta_get "$id" engine)
  if ! pane=$(lane_pane "$id"); then echo gone; return 1; fi
  # The watcher is still collecting the last turn (its poll has not come round): a second
  # one would overwrite that answer and notify twice. Wait for its notice, then send.
  if watcher_pid "$id" >/dev/null; then echo "not-idle:turn-pending"; return 1; fi
  # A tag unique to this turn leads the message: two follow-ups that open alike, or a blank first line, cannot be told apart by their text.
  # The tag counts sends, not answered turns: a timed-out or limited turn does not advance the answer count, and its
  # follow-up must not reuse the tag.
  local sends
  sends=$(( $(meta_get "$id" sends) + 1 ))
  meta_set "$id" sends="$sends"
  text="[fleet:$sends] $text"
  got=$(deliver "$engine" "$pane" "$text") || { echo "$got"; return 1; }
  meta_set "$id" status=working prompt="$text"
  start_watcher "$id"
  echo sent
}

cmd_read() { # ID
  valid_id "$1" || die "no lane $1"
  if [[ $(meta_get "$1" status) == timeout && -f $DEL_ROOT/$1/answer-unverified.md ]]; then
    echo "[the last turn timed out: its echo never matched.$([[ -f $DEL_ROOT/$1/answer.md ]] && echo " The earlier answer is $DEL_ROOT/$1/answer.md;") this is the best-effort reply on screen]"
    cat -- "$DEL_ROOT/$1/answer-unverified.md"
  elif [[ -f $DEL_ROOT/$1/answer.md ]]; then cat -- "$DEL_ROOT/$1/answer.md"; else echo "no answer yet ($(meta_get "$1" status))"; return 1; fi
}

cmd_stop() { # ID
  local id=$1 pane wpid
  valid_id "$id" || die "no lane $id"
  fleet_start_unit "$(meta_get "$id" trace_id)"
  wpid=$(watcher_pid "$id") && kill "$wpid" 2>/dev/null
  rm -f -- "${DEL_ROOT:?}/${id:?}/watch.pid"
  if pane=$(lane_pane "$id"); then t kill-window -t "$pane" 2>/dev/null; fi
  drop_snapshot "$DEL_ROOT/$id/work"
  meta_set "$id" status=stopped
  flog INFO "delegate lane stopped by request" event=fleet.delegate.lane_stopped id="$id"
  echo stopped
}

cmd_ls() {
  local m id
  for m in "$DEL_ROOT"/*/meta.json; do
    [[ -f $m ]] || continue
    id=${m%/meta.json}; id=${id##*/}
    jq -r --arg id "$id" "$CALLED_JQ"'"\($id) \(.mode // "?") \(.engine // "-") \(.model // "-") \(.status // "?") turn=\(.turn // 0) \(called)"' "$m"
  done
}

# --- entry ---

sub=${1:-}
case $sub in
  msg)
    shift
    msg_usage="usage: fleet delegate msg ID TEXT"
    if (( $# == 1 )); then
      fleet_guard_positional "$msg_usage" 0 "$1"
    elif (( $# == 2 )); then
      fleet_guard_positional "$msg_usage" 0 "$1"
      fleet_guard_positional "$msg_usage" 1 "$2"
    elif (( $# > 2 )); then
      fleet_guard_positional "$msg_usage" 0 "$1" "$2"
    fi
    (( $# >= 2 )) || die "$msg_usage"
    cmd_msg "$@"
    exit
    ;;
  read)
    shift
    read_usage="usage: fleet delegate read ID"
    fleet_guard_positional "$read_usage" 0 "$@"
    (( $# == 1 )) || die "$read_usage"
    cmd_read "$1"
    exit
    ;;
  stop)
    shift
    stop_usage="usage: fleet delegate stop ID"
    fleet_guard_positional "$stop_usage" 0 "$@"
    (( $# == 1 )) || die "$stop_usage"
    cmd_stop "$1"
    exit
    ;;
  ls)
    shift
    ls_usage="usage: fleet delegate ls"
    fleet_guard_positional "$ls_usage" 0 "$@"
    (( $# == 0 )) || die "$ls_usage"
    cmd_ls
    exit
    ;;
  __engine) # CMD...: a lane's engine, in its pane; this script's own trace stays behind
    shift
    export -n TRACEPARENT
    engine_env "$FLEET_DEFAULT_CONFIG" "$@"
    ;;
  __watch) shift; valid_id "${1:-}" || exit 2; cmd_watch "$1"; exit ;;
  -h | --help | help) usage; exit 0 ;;
esac

fleet_start_unit # a new delegate is a unit of work: its own trace, its caller's as parent_trace
ENGINE=auto KIND=research MODEL="" REPO=$PWD TIMEOUT=$PRINT_TIMEOUT NOTIFY="" INTERACTIVE=0 TASK="" NAME="" NAMED=0
while (( $# )); do
  case $1 in
    --engine) ENGINE=${2:-}; shift 2 || die "--engine needs a value" ;;
    --kind) KIND=${2:-}; shift 2 || die "--kind needs a value" ;;
    --model) MODEL=${2:-}; shift 2 || die "--model needs a value" ;;
    --dir) REPO=${2:-}; shift 2 || die "--dir needs a value" ;;
    --timeout) TIMEOUT=${2:-}; shift 2 || die "--timeout needs a value" ;;
    --notify) NOTIFY=${2:-}; shift 2 || die "--notify needs a value" ;;
    --name) NAME=${2:-} NAMED=1; shift 2 || die "--name needs a value" ;;
    --interactive) INTERACTIVE=1; shift ;;
    -h | --help) usage; exit 0 ;;
    -*) die "unknown option $1 (fleet delegate --help)" ;;
    *) [[ -z $TASK ]] || die "one task file only"; TASK=$1; shift ;;
  esac
done
[[ $ENGINE == auto || $ENGINE == agy || $ENGINE == copilot ]] || die "--engine is auto, agy or copilot"
[[ $KIND =~ ^(research|draft|review|ci)$ ]] || die "--kind is research, draft, review or ci"
[[ -z $MODEL || $MODEL =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$ ]] || die "that is not a model id: $MODEL"
[[ $TIMEOUT =~ ^[1-9][0-9]{0,4}$ ]] || die "--timeout is seconds"
[[ -z $NOTIFY || $NOTIFY =~ ^%[0-9]+$ ]] || die "--notify is a pane (%N)"
[[ -n $TASK ]] || { usage >&2; exit 2; }
! stop_refuses "delegate refused" || exit 2
[[ -f $TASK && -r $TASK ]] || die "no task file $TASK" test=task_readable
task_bytes=$(stat -c %s -- "$TASK")
(( task_bytes <= TASK_MAX )) || die "the task file is over $TASK_MAX bytes" test=task_size bytes="$task_bytes" max="$TASK_MAX"
[[ -d $REPO ]] || die "no folder $REPO" test=dir_exists dir="$REPO"
REPO_SPELLED=$(cd "$REPO" && pwd -L) # as the caller spells it (a link): its TASK.md paths may too
REPO=$(cd "$REPO" && pwd -P)
# The task goes to another vendor's service: a file that looks like a secret is refused.
# It is cleaned first, as a message is: what is checked is what goes.
plain_text "task=$TASK" <"$TASK" || die "the task could not be cleaned; nothing was sent" test=task_plain
TASK_TEXT=$PLAIN
plain_said "task=$TASK"
if looks_secret <<<"$TASK_TEXT"; then
  die "the task file holds what looks like a secret; nothing was sent" test=no_secret
fi
if (( NAMED )); then
  if looks_secret <<<"$NAME"; then die "--name holds what looks like a secret; nothing was sent" test=no_secret; fi
  NAME=$(printf '%s' "$NAME" | plain_name)
  [[ -n $NAME ]] || die "--name needs a letter or a digit"
else
  NAME=$(plain_name task <"$TASK")
fi
# Again: a mark that a name drops, inside a token, hid it from the first look.
if looks_secret <<<"$NAME"; then die "the job's name holds what looks like a secret; nothing was sent" test=no_secret; fi
# A draft is new code that becomes a PR someone reviews: refused while the
# review queue is full.
# Research, review and ci are read-only and drain the queue, so they never ask.
if [[ $KIND == draft ]]; then
  # shellcheck source=fleet/review-cap.sh
  . "$here/review-cap.sh"
  review_cap_gate "delegate draft" || exit "$?"
fi

avail=$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)
if (( avail < ${FLEET_MIN_AVAIL_MB:-3000} )); then
  flog WARN "delegate held: too little memory" event=fleet.delegate.held avail_mb="$avail"
  echo "HOLD: only ${avail} MiB available" # logcheck: ignore[stderr-for-errors] # the result line callers read; flog has it on stderr
  exit 2
fi

if (( INTERACTIVE )); then cmd_interactive; else cmd_print; fi
