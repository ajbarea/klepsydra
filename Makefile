.PHONY: pre-push install-hooks install-fleet test-fleet fleet-ask test-launch test-delegate test-engine test-headless test-accounts test-review-cap test-push-guard test-keepalive test-cap test-handover test-guard test-heavy-lock test-slice test-forks lint shellcheck shell-files test-shellcheck

# The push gate (#739): the fast tier of the CI checks this change reaches (ci-gate.toml), then
# a stamp on the tree; git's pre-push hook (fleet ci-gate install) refuses a branch push without
# one. It takes one heavy slot, so gates of several sessions wait for the pool instead of
# all running at once; CI's required checks run the rest (#906). FULL=1 runs every check as CI does,
# but for what may run only there (about two hours): its heavy ones take a slot themselves unless FLEET_HEAVY_HELD=1 says the
# caller holds one.
pre-push:
	$(if $(filter-out 0,$(FULL)),python3 -I fleet/ci_gate.py run --full,$(HEAVY) python3 -I fleet/ci_gate.py run)

# Copy the hooks, status line, launcher and cast into ~/.claude (fleet/install.sh --hooks).
install-hooks:
	bash fleet/install.sh --hooks

# Those copies, then link the fleet scripts and user units into place (fleet/install.sh).
install-fleet:
	bash fleet/install.sh

# The heavy pool (#289, #423): the suite starts tmux servers, and shellcheck over the
# tree took 1.7 GB on 11-03, when a worker's scope filled its task cap with both running.
# These targets take a slot themselves, so run them bare: inside fleet heavy they
# share its slot, inside a bare flock the inner heavy.sh refuses. shellcheck's runner
# takes its own, one per run, sized by the mode it picks (#841). FLEET_HEAVY_HELD=1 says the caller holds
# one already (or, in CI, that there is none to take); any other value takes one.
# fleet/heavy.sh waits for a slot and its target's memory, says why it waits, logs
# the run, and ends every process the run started at its limit or on Ctrl-C.
HEAVY = $(if $(filter 1,$(FLEET_HEAVY_HELD)),,FLEET_HEAVY_HELD=1 bash fleet/heavy.sh)
# One temporary folder for a run, removed at its end, with the processes it left
# (fleet/tests/box.py). The suites that source isolate.sh start themselves in one.
BOX = python3 -I fleet/tests/box.py
# The files and flags CI's shell lint uses. The runner checks a file too big for
# the room left without dataflow analysis, rather than be killed (#503), and takes
# its heavy slots itself (#841), so the recipe has no $(HEAVY).
SHELLCHECK ?= bash scripts/shellcheck.sh
SHELL_FILES = hooks/*.sh statusline/*.sh scripts/*.sh scripts/idle/*.sh fleet/*.sh fleet/tests/*.sh fleet/guard/*.sh fleet/root/*.sh fleet/root/wsl-defrag fleet/fleet

# make test-fleet FLEET_SHARD=<area> runs one shard of it, as CI runs a pull request (#547);
# a FLEET_SHARD exported in the shell is ignored. The shards a change reaches:
# git diff --name-only main... | bash scripts/split-fleet-suite.sh --select
FLEET_PICK = $(if $(filter command line,$(origin FLEET_SHARD)),$(FLEET_SHARD))
ifneq ($(filter environment%,$(origin FLEET_SHARD)),)
ifneq ($(filter test-fleet,$(MAKECMDGOALS)),)
$(warning FLEET_SHARD from the environment is ignored; for one shard run make test-fleet FLEET_SHARD=$(FLEET_SHARD))
endif
endif
# The whole suite cannot finish in a slot's hour on a busy PC (#1013), so outside CI it
# runs only with FLEET_ALL=1.
fleet-ask:
	@echo 'make test-fleet: not run. CI runs the whole suite in shards on every pull request. One shard: make test-fleet FLEET_SHARD=AREA (areas: bash scripts/split-fleet-suite.sh --list). All of it here: make test-fleet FLEET_ALL=1' >&2; exit 2
test-fleet: $(if $(or $(FLEET_PICK),$(CI),$(GITHUB_ACTIONS),$(filter 1,$(FLEET_ALL))),,fleet-ask)
	$(HEAVY) bash $(if $(FLEET_PICK),-c 'bash scripts/split-fleet-suite.sh && exec bash fleet/tests/shards/$(FLEET_PICK).sh',fleet/test_fleet.sh)

test-launch:
	$(HEAVY) bash hooks/test_launch.sh

test-delegate:
	$(HEAVY) bash fleet/test_delegate.sh

test-engine:
	bash hooks/test_engine.sh

# fleet headless (#260): starts no tmux server, so it runs without the lock.
test-headless:
	bash fleet/test_headless.sh

# fleet accounts (#588): stub gh, ant and curl, no tmux server, so no lock.
test-accounts:
	bash fleet/test_accounts.sh

# The review-queue cap (#618): stub gh, no tmux server, so no lock.
test-review-cap:
	bash fleet/test_review_cap.sh
# fleet push-guard (#596): real git on temp repos, a stub gh, no tmux, so no lock.
test-push-guard:
	bash fleet/test_push_guard.sh

# The keepalive (#661): fixtures only, no tmux server. --mutate also checks each guard.
test-keepalive:
	bash fleet/test_keepalive.sh

# The worker cap (#693): fake panes on a private tmux server, so it takes the lock.
# bash fleet/test_cap.sh --mutate also checks each guard.
test-cap:
	$(HEAVY) bash fleet/test_cap.sh

# Messages and moves (#1303): fake panes on tmux servers of its own, its parts side by side.
# bash fleet/test_handover.sh PART runs one; --mutate also checks each guard.
test-handover:
	$(HEAVY) bash fleet/test_handover.sh

# The fleet guard (#709, #705): its case table through the module and the bash
# entry, a differential against bash, and each guard condition mutated in turn.
# The guard's whole suite (fleet/guard/test_all.sh): its mutants run four checks
# at a time for most of half an hour, so it takes one heavy slot.
test-guard:
	$(HEAVY) $(BOX) bash fleet/guard/test_all.sh

test-heavy-lock:
	$(HEAVY) bash fleet/test_heavy_lock.sh

# Fork budgets (#492): each fleet/test_forks_*.sh counts the processes a hot
# path starts (strace) and checks a rewrite against the code it replaced.
# No tmux server: runs without the lock.
test-forks:
	@for t in fleet/test_forks_*.sh; do echo "== $$t"; bash "$$t" || exit 1; done

# The memory slices and OOM ranks (#353); its live part needs a user manager, skips
# without one, and reads WSL's free memory, so it takes the lock.
test-slice:
	$(HEAVY) bash fleet/test_slice.sh

# CI's lints that take no heavy slot, each as CI runs it; `make shellcheck` is the other one.
# The last two hold the log lines to techne's logging standard: every call names its event, and
# techne's own logcheck.py finds nothing (it is fetched at a pinned commit).
lint:
	npm run lint
	uvx ruff@0.17.3 check
	python3 -I scripts/check_log_events.py
	bash scripts/logcheck.sh

shellcheck:
	$(SHELLCHECK) -x $(SHELL_FILES)

# The files above, one a line (scripts/ci-gate-shellcheck.sh picks the changed ones and what sources them).
shell-files:
	@printf '%s\n' $(SHELL_FILES)

# The runner's own tests: stubs only, no tmux, so no lock.
test-shellcheck:
	$(BOX) bash scripts/test_shellcheck.sh
