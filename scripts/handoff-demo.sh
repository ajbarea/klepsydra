#!/usr/bin/env bash
# Run: DEMO_DIR=<scratch folder> fleet heavy bash scripts/handoff-demo.sh   (KEEP=1 leaves it running)
# Live proof of the orchestrator handoff on a scratch tmux server (tmux -L handoff-demo).
# A real Claude Code session (claude -p, haiku) starts as the new orchestrator: the
# worktree's orchestrator hook gives it the handoff state at SessionStart, it runs
# `fleet handoff --resume` itself, and the pane watcher runs as a real transient
# systemd unit that wakes the orchestrator pane on a CI alert and keeps watching.
# Nothing here touches the live fleet: its own server, state, cards and unit name.
set -u
WT=$(cd "$(dirname "$0")/.." && pwd) # the checkout under test
D=${DEMO_DIR:?set DEMO_DIR to a scratch folder}
# It starts a real claude, so it asks the live fleet's stop file, before the scratch state takes its name.
# shellcheck source=fleet/stopped.sh
. "$WT/fleet/stopped.sh"
! fleet_stopped || { echo "error: $STOPPED_SAID" >&2; exit 1; }
export FLEET_SOCK=handoff-demo FLEET_SESSION=fleet FLEET_STATE=$D/state KLEPSYDRA_DIR=$D/k
export FLEET_BRIEFING=$D/briefing FLEET_CAP_CONF=$D/state/cap.conf FLEET_LOG=$D/fleet.log
export FLEET_SYSTEMCTL=$D/systemctl FLEET_HANDOFF_PY=$WT/fleet/handoff.py
export FLEET_WATCH_IDLE_S=60 FLEET_WATCH_TICK_S=2
T() { tmux -L handoff-demo "$@"; }
step() { printf '\n=== %s\n' "$*"; }

mkdir -p "$FLEET_STATE/ci" "$KLEPSYDRA_DIR/fleet" "$FLEET_BRIEFING"
printf '# Needs you\n\n## Needs you\n\n- 🔴 demo: an ask for AJ\n' >"$FLEET_BRIEFING/needs-you.md"
printf 'order demo-worker\norder next-up\n' >"$FLEET_CAP_CONF"
# The systemctl the scripts call: the watcher unit is a transient unit of this demo's own name.
cat >"$FLEET_SYSTEMCTL" <<EOF
#!/usr/bin/env bash
u=handoff-demo-watch.service
case "\$*" in
  "--user cat fleet-watch.service") exit 0 ;;
  "--user is-active --quiet fleet-watch.service") exec systemctl --user is-active --quiet "\$u" ;;
  "--user is-active fleet-watch.service") exec systemctl --user is-active "\$u" ;;
  "--user enable --now fleet-watch.service")
    exec systemd-run --user --quiet --unit="\$u" -p Restart=always -E PATH="\$PATH" -E HOME="\$HOME" \
      -E FLEET_SOCK=$FLEET_SOCK -E FLEET_SESSION=$FLEET_SESSION -E FLEET_STATE=$FLEET_STATE -E KLEPSYDRA_DIR=$KLEPSYDRA_DIR \
      -E FLEET_LOG=$FLEET_LOG -E FLEET_WATCH_IDLE_S=$FLEET_WATCH_IDLE_S -E FLEET_WATCH_TICK_S=$FLEET_WATCH_TICK_S \
      /usr/bin/bash $WT/fleet/watch-loop.sh ;;
  *) exit 0 ;;
esac
EOF
chmod +x "$FLEET_SYSTEMCTL"

step "a scratch fleet: one worker pane, the last orchestrator gone (as after a move), its session crons and a cron-prompts file"
T new-session -d -s fleet -n worker "python3 -I $WT/fleet/tests/fake_pane.py $D/worker.json $D/worker.log"
printf '{"above":["⏺ working"],"busy":true}' >"$D/worker.json"
W=$(T list-panes -t fleet:worker -F '#{pane_id}')
printf '%s\tdemo-worker\t/b.src\n' "$W" >"$FLEET_STATE/panes.tsv"
OLD=aaaaaaaa-0000-4000-8000-00000000d0d0
printf '%%999\n' >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' "$OLD" >"$FLEET_STATE/orchestrator.session"
jq -cn --arg s "$OLD" '{session: $s, at: 1, crons: [{id: "Duet", schedule: "52 6,9,12 * * *", recurring: true, prompt: "Duet sync"}]}' >"$FLEET_STATE/orchestrator.crons"
printf '[{"cron": "18 7,10,13 * * *", "prompt": "VIP mail watch"}, {"cron": "41 9,13,19 * * *", "prompt": "SOCIAL pass"}]' >"$FLEET_STATE/cron-prompts-1205.json"

step "the outgoing orchestrator writes the state (fleet handoff)"
bash "$WT/fleet/handoff.sh" --note "Demo: AJ asleep; the VIP watch matters most." && bash "$WT/fleet/handoff.sh" --check

step "the new orchestrator starts: a real Claude Code session (claude -p, haiku) in the scratch server"
cat >"$D/settings.json" <<EOF
{"hooks": {"SessionStart": [{"matcher": "startup|clear|compact", "hooks": [{"type": "command", "command": "$WT/hooks/klepsydra-orchestrator.sh", "timeout": 10}]}]}}
EOF
cat >"$D/orch.sh" <<EOF
#!/usr/bin/env bash
export PATH=$WT/fleet:\$PATH KLEPSYDRA_AGENT=heph
claude -p --model haiku --permission-mode bypassPermissions --settings $D/settings.json \
  "You are starting as the fleet's orchestrator. Do the first step your session context names, with the Bash tool, exactly as it is written. Then reply with: its ok/failed lines verbatim, then the Workers line of the handoff state you were given." >$D/orch.out 2>&1
echo "claude exited \$?" >>$D/orch.out
exec python3 -I $WT/fleet/tests/fake_pane.py $D/orch.json $D/orch.log
EOF
chmod +x "$D/orch.sh"
printf '{"above":["⏺ Done. done 11:50 AM"],"on_submit":"none","rc":"on"}' >"$D/orch.json"
T new-window -d -t fleet: -n orch "bash $D/orch.sh"
for _ in $(seq 180); do grep -q 'claude exited' "$D/orch.out" 2>/dev/null && break; sleep 1; done
cat "$D/orch.out"

step "what the session was given at its start (the hook's additionalContext, from its transcript)"
sid=$(cat "$FLEET_STATE/orchestrator.session")
tp=$(find "$HOME/.claude/projects" "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/projects" -name "$sid.jsonl" 2>/dev/null | head -1)
[[ -n $tp ]] && jq -r '(.attachment.content // .content // .message.content // empty) | tostring' "$tp" 2>/dev/null |
  grep -o 'Fleet handoff state (klepsydra#582).\{0,1500\}' | head -1 | sed 's/\\n/\n/g'

step "after its resume: records, fleet schedule, watcher unit"
cat "$FLEET_STATE/orchestrator.pane" "$FLEET_STATE/orchestrator.session"
python3 -I "$WT/fleet/schedule.py" list
systemctl --user is-active handoff-demo-watch.service

step "a CI alert: the watcher wakes the orchestrator pane by fleet send, and keeps watching"
echo "orchestrator on record: $(cat "$FLEET_STATE/orchestrator.pane")"
sleep 4
printf '%s\n' '{"wake": true, "kind": "red", "repo": "klepsydra", "branch": "main", "text": "demo red", "run_id": 1}' >>"$FLEET_STATE/ci/alerts.jsonl"
for _ in $(seq 60); do grep -q 'SUBMIT fleet-watch: CI RED' "$D/orch.log" 2>/dev/null && break; sleep 1; done
grep 'SUBMIT fleet-watch' "$D/orch.log"
sleep 6
echo "watcher after the wake: $(systemctl --user is-active handoff-demo-watch.service)"
printf '{"above":["⏺ Done. done 11:50 AM"],"on_submit":"none","rc":"on"}' >"$D/orch.json"
printf '%s\n' '{"wake": true, "kind": "red", "repo": "techne", "branch": "main", "text": "second red", "run_id": 2}' >>"$FLEET_STATE/ci/alerts.jsonl"
for _ in $(seq 60); do grep -q 'SUBMIT fleet-watch: CI RED techne' "$D/orch.log" 2>/dev/null && break; sleep 1; done
grep 'SUBMIT fleet-watch: CI RED techne' "$D/orch.log"
jq -r 'select(.event | tostring | startswith("fleet.watch") or startswith("fleet.handoff")) | "\(.ts // .time // "") \(.event) \(.result // .kind // .rc // "")"' "$FLEET_LOG" 2>/dev/null | tail -12

step "teardown (pass KEEP=1 to keep it running)"
if [[ -z ${KEEP:-} ]]; then
  systemctl --user stop handoff-demo-watch.service 2>/dev/null
  T kill-server
fi
