<p align="center">
  <img src="assets/wall-comfortable.png" alt="The fleet wall at 1920 px: nine session cards in three rows, each with a character's figure, a task, a repo and a status strip with Open terminal; Hephaestus has just arrived and waits for approval, two more wait on you, the fourth shows an API error" width="900">
</p>

<h1 align="center">klepsydra</h1>

<p align="center">Your Claude Code usage limit always on screen, and every session on one wall.</p>

<p align="center">
  <a href="https://github.com/ajbarea/klepsydra/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/ajbarea/klepsydra/ci.yml?branch=main&label=CI" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux-0078D4" alt="Platform: Windows | Linux">
</p>

<!-- budget: 160 words -->
klepsydra is a thin always-on-top bar for Windows and Linux that shows how
much of your Claude Code session and weekly limits you have used, so you see
it without running `/usage` in whichever terminal is in front. Each account
gets one chip: its logo, the tightest window's percent and reset, and a small
pip per window that turns yellow, then red, as it fills.

Beside each chip sit the portraits of the sessions running on that account,
one per Claude Code or Antigravity session. Click one to open the fleet wall: a card per session with its
status, where it works and its last exchange, and buttons to jump to its
terminal or end it. From the wall you can open the
[ledger](#the-ledger) of tokens and refused calls, work your to-do list in
[Needs you](#needs-you-and-agents),
[split](#split-mode) the screen with the fleet terminal (Windows),
and follow the wall [from your phone](#fleet-on-your-phone).

## Why "klepsydra"

A *klepsydra* is the Athenian water clock: a vessel that drains to time a
speech in court. A visible, depleting allotment.

## How it gets the number

Claude Code pipes a JSON blob to your `statusLine` command on every render.
That blob carries the same rate-limit figures `/usage` displays:

```json
"rate_limits": {
  "five_hour": { "used_percentage": 73, "resets_at": 1746540000 },
  "seven_day": { "used_percentage": 12, "resets_at": 1746799200 }
}
```

So the status line does double duty: it prints a compact readout to your
terminal, and publishes the figures to a small JSON file. The overlay polls
those files. No API calls, no credentials, no second background process for
the readings.

```
Claude Code (every session)
  │ statusLine JSON on stdin
  ▼
klepsydra-statusline.sh ──► <app data dir>/accounts/<account>/<session>.json
  │                                          │
  └─► "Opus 5 · ctx 21% · 5h 73% · 7d 12%"   └──► klepsydra overlay
```

The app data dir is `%LOCALAPPDATA%\dev.ajsoftworks.klepsydra` on Windows and
`$XDG_DATA_HOME/dev.ajsoftworks.klepsydra` on Linux (`~/.local/share` when
`XDG_DATA_HOME` is unset or relative).

### Reconciling several terminals

Each session holds whatever *its own* last API response said, and Claude Code
re-runs the status line with that same response on `refreshInterval`, at a
window's reset time and on mode changes. So the hook publishes a session's
reading only for a new response (the session's API time or its windows
changed), each session to its own file, stamped `observed_at`. The overlay
reconciles them per account and window:

- the reading observed last is current, because it came from the latest API
  response;
- readings observed in the same second fall back to the later `resets_at`,
  then the higher number.

Files without `observed_at` come from an older hook, which restamped every
session on every re-render. Observed readings newer than all of them make
them obsolete, and they are ignored. Until then, or while one is newer than
every observed reading (an old hook still writing), the overlay takes the
newest window and its highest reading, as before. Upgrade the hook with the
overlay.

Taking the highest reading is not safe even within one window: a reset granted
mid-week or a plan upgrade lowers usage under the same `resets_at`.

### Old readings

A reading whose every window has ended is never published, since a real
response always reports the window it counts against. Once an hour, in the
background, the hook deletes readings the overlay can never draw again: a
session's file whose every window ended over a day ago, unless it is its
account's newest, and that one too once the overlay drops the account after
30 days without a reading. An account with an older hook's files keeps every
reading until it is dropped, since the overlay weighs all of them there.
Anything it cannot read stays. A reading rewritten while the prune decides
stays too, and one rewritten in the instant before the delete comes back on
its session's next render. An account takes its name from its newest
reading.

The gauge shows one chip per account, in the fleet's free-first order
(`ROUTE_ORDER` in `src/gauge.js`): Antigravity, Copilot (a labelled placeholder
until its readings land), API keys, then Claude Code. An Antigravity reading
comes from the status line's `quota` input, as the account `agy-primary`.
Copilot's comes from `fleet accounts`, which keepalive runs every 10 minutes: a
refused run, the allowance, or GitHub's quota API (docs/engines.md, Copilot's room).

| A chip shows | When |
|---|---|
| the percent and countdown of its usable lane's tightest window, the rest as pips | while any lane has room |
| an underline and **route** | the account the fleet would use next |
| only its mark and when it is back ("Wed 7 PM"), in a small group at the end; a name too when two there share a mark | every lane has a window at 100%: the account is **out** |
| dimmed, with its age ("10h old") | the reading behind its number is over 3 hours old |
| **?**, dimmed, never the route | Copilot's reading is over 3 hours old: its runs write none, so an old one says nothing of the room |
| its age ("50m old") beside its name | stacked, from 30 minutes |

A chip reads its windows the way routing does (`routeGroup` in `src/gauge.js`):
the windows that must all have room for one lane go together, such as a Claude
account's session and week, Antigravity's Gemini session and week, or one pool
like Claude & GPT. A spent window closes only its own lane, so with Antigravity's
week at 100% the chip still shows Claude & GPT, and the Gemini session hides until
the week resets. While one Claude account shows, one named for an organisation
wears a monogram of it ("RIT") and a personal one the Claude mark; with two or
more, each wears the Claude mark and its name. Hover a chip for every
window with its reset time and the reading's age; a window kept from an older
reading names its own age there, and its pip greys once that age passes 3 hours.
On the phone page, the same rule hides those rings (a session under a spent week).

So the accounts that can take work now stand together, and the ones that are out rest
after a thin line, the first back first. Nothing is lost: the hover keeps every window,
and the faces of its agents move with the account. It glides there when it runs out and
back to its place at its reset, with no new reading needed, and jumps with reduced motion.
An account with no reading, an old one with room or an expired sign-in is not out and
stays where it is. With every account out, the first back reads at full strength. The
phone's Usage sheet rests them in the same order, in a list of their own (`restingLast`
in `src/gauge.js` is the one rule).

## Two accounts at once

The statusLine payload carries no account identity, so the hook reads it from
the global config, which `CLAUDE_CONFIG_DIR` relocates per login:

```bash
CLAUDE_CONFIG_DIR=~/.claude-rit claude        # one account
claude                                         # the other
```

Each account publishes to its own file, so terminals on different logins never
overwrite each other, and the overlay shows each account on its own chip:

<p align="center">
  <img src="assets/two-accounts.png" alt="The gauge with a line per account: Google AI Pro 7% of its session and 4% of its week, Copilot with no reading yet, Claude Personal 57% and 27%, Claude Team 12% of its session, each with the time to its reset" width="640">
</p>

A separate config dir is a separate *everything* though: settings,
plugins, skills and session history. `fleet accounts sync` makes the second
folder behave like `~/.claude` and never touches either login; the installed
fleet (`make install-fleet`) re-runs it whenever `~/.claude`'s settings or
plugin lists change, and hourly. It copies `settings.json` (all but its model) and the plugin
lists, links `CLAUDE.md`, agents, commands, rules, output-styles,
`keybindings.json`, `techne.toml`, hooks, `plugins/data`, `projects/` (so a
session resumes on either account) and each skill folder except the ones synced
from claude.ai, and copies only the shared keys of
`.claude.json` (MCP servers, folder trust, onboarding), never its account.

Log the second account in once, from a shell:

```bash
CLAUDE_CONFIG_DIR=~/.claude-rit claude auth login
```

The order of `FLEET_ACCOUNTS` is the workers' preference: the fleet starts each
agent on the first account with room (RIT, `~/.claude-rit`, by default; the
orchestrator starts on the last, Personal, `~/.claude`) and, when an
agent hits a limit with over 15 minutes to wait, moves it to a fresh session on
the other account if that one has room, carrying anything typed at the limited
pane. Once the preferred account has half its five-hour window free again, each
moved agent goes back at its next finished turn, never mid-turn. A worker that
keeps background work past its turns (a job watcher, a CI monitor) is asked,
once that account has had room for 5 minutes, to save, stop it and reply with
`READY-TO-MOVE` alone on the first line, and moves on that reply; a turn after
that reply (a task notification) voids it, and it is asked again each hour.
The orchestrator is never asked. A worker whose
account has used 95% of a window (`FLEET_PREMOVE_PCT`) moves at its next
finished turn too, before the limit can stop it mid-turn. Moves run side by
side (two at a time), each launch has 120 seconds, and a failed move at a limit
or before it is tried again at the next pass, then every 15 minutes. `fleet accounts` shows
each folder's account and room; `fleet doctor` checks both are logged in and in
step. The orchestrator is looked after too: at a limit he is resumed at
the reset, or moved to the other account as a fresh session from `ORCHESTRATOR.md` when
that one has room. His own account order is the workers' reversed
(`FLEET_HEPH_ACCOUNTS`, Personal first), so worker load never stalls him; he
moves back to it the same way. The last 5% of each account's week
(`FLEET_WEEK_RESERVE_PCT`) is kept for him: with no account in room, a worker
waits on a spent account rather than start in that reserve, unless every
account is inside it.

## Install

**1. Publish the numbers and the sessions.** Copy the hooks, the launcher and
its tmux settings, the cast (the face-to-colour table the hook reads until
the overlay writes the theme worn to its data dir), and
point Claude Code at the hooks. Starting sessions from
the wall needs tmux 3.3 or later (`remain-on-exit failed`); Ubuntu 24.04's 3.4
is the tested version.

```bash
make install-hooks   # from the main checkout
```

It copies the files `HOOK_COPIES` lists into `~/.claude`: the status line, the fleet, engine,
wrap-up, pane-died, pane-opened, browser, orchestrator, agent card, PR gate, engine guards and Copilot error hooks, the
card itself, the sign-in script, the reader of the fleet's stop file, the launcher and its tmux settings, the agy settings (two files) and rules, the
wrap-up skill and the cast (as
`klepsydra-cast.json`), and archives a copy it replaces. When `~/.gemini`
exists, it also merges `klepsydra-agy.json` into `~/.gemini/config/hooks.json`,
so agy sessions reach the wall and meet the same guards. `make install-fleet` (see [Fleet engine](#fleet-engine)) does
the same on every deploy, so a fleet never runs an old hook, and `fleet doctor`
fails while a copy differs from the checkout. The list is `HOOK_COPIES` in
`fleet/lib.sh`.

Then merge this into `~/.claude/settings.json` (into each config dir's
`settings.json` if you run two logins):

<!-- fleet-settings:start -->
```json
{
  "statusLine": {
    "type": "command",
    "command": "~/.claude/klepsydra-statusline.sh",
    "refreshInterval": 30
  },
  "hooks": {
    "SessionStart": [{ "hooks": [{ "type": "command", "command": "~/.claude/klepsydra-fleet.sh", "async": true }] }],
    "UserPromptSubmit": [{ "hooks": [{ "type": "command", "command": "~/.claude/klepsydra-fleet.sh", "async": true }] }],
    "PermissionRequest": [{ "hooks": [{ "type": "command", "command": "~/.claude/klepsydra-fleet.sh", "async": true }] }],
    "PreToolUse": [{ "matcher": "AskUserQuestion|ExitPlanMode", "hooks": [{ "type": "command", "command": "~/.claude/klepsydra-fleet.sh", "async": true }] }],
    "Notification": [{ "matcher": "elicitation_dialog|elicitation_url_dialog|idle_prompt", "hooks": [{ "type": "command", "command": "~/.claude/klepsydra-fleet.sh", "async": true }] }],
    "PostToolUse": [{ "hooks": [{ "type": "command", "command": "~/.claude/klepsydra-fleet.sh", "async": true }] }],
    "PostToolUseFailure": [{ "hooks": [{ "type": "command", "command": "~/.claude/klepsydra-fleet.sh", "async": true }] }],
    "SubagentStart": [{ "hooks": [{ "type": "command", "command": "~/.claude/klepsydra-fleet.sh", "async": true }] }],
    "SubagentStop": [{ "hooks": [{ "type": "command", "command": "~/.claude/klepsydra-fleet.sh", "async": true }] }],
    "Stop": [{ "hooks": [{ "type": "command", "command": "~/.claude/klepsydra-fleet.sh", "async": true }] }],
    "StopFailure": [{ "hooks": [{ "type": "command", "command": "~/.claude/klepsydra-fleet.sh", "async": true }] }],
    "SessionEnd": [{ "hooks": [{ "type": "command", "command": "~/.claude/klepsydra-fleet.sh", "async": true }] }]
  }
}
```
<!-- fleet-settings:end -->

Every fleet hook is `async`, so Claude Code never waits for it, and none
prints anything, so the permission hook never answers a prompt. The
`Notification` matcher catches an MCP server's request for input (a dialog or
a URL) and the idle notice that corrects a session still marked as working
after its turn ended. `PostToolUseFailure` ends a wait whose approved command
then failed. `SubagentStart` and `SubagentStop`, with background `Bash` calls
seen at `PostToolUse` (started in the background, or moved there at their
timeout or by hand), keep each session's background work: a turn that ends
with subagents or background shells still running stays working. A subagent
whose start was missed is picked up from its own tool events.
For the gauge alone, keep `statusLine` and leave out `hooks`.

The hook also keeps the fleet's day for the wall's water clock: one JSON line
per state change, per tool call of 2 minutes or longer, and per commit or push,
in `history/hook-<UTC date>.jsonl` in the app data dir. A tool call is named by
a word from a fixed list (`make`, `flock`, `gh`...), never by its command.
Commits and pushes come from git's own reflog after a Bash call that ran git: a
commit in the worktree's HEAD log, and a push of the current branch in its
remote-tracking log, in the repo of the session's folder (a push under another
branch name, or a commit made through `git -C` or `cd` in another repo, is not
read). The CI
watch adds each red run it routes and each PR opened or merged, from GitHub's
open-PR list, by repo and branch, to `history/ci-<UTC date>.jsonl`; the heavy
lock's runs and waits go to `history/<UTC date>.jsonl` (`fleet/heavy.sh`,
#423). The app itself writes who each session is to
`history/wall-<UTC date>.jsonl`: its name, the face it wore, its engine, repo
and branch, whether it ran in a pane and whether it was the orchestrator, when
it first shows or that changes, and again each UTC day. So a session keeps its
river, character and portrait on the Timeline all day after it leaves the wall (#678).
agy and Copilot report no tool durations, so their long calls are not
logged. The hook's hourly prune keeps today and the 90 days before, and a file past
16 MiB takes no more lines.

For Wrap up (see [Wrapping up](#wrapping-up)), step 1 installs its script and
skill; register the script as a second `Stop` hook. Unlike the fleet
hook it is not `async`: Claude Code reads what it prints, which is nothing
unless the wall has asked for a wrap-up and this session has not yet been
asked.

A second Claude Code config folder (another `CLAUDE_CONFIG_DIR`) needs the
skill too, at `skills/klepsydra-wrapup/SKILL.md` inside it: a typed
`/klepsydra-wrapup` and the Stop hook both read it from the session's own
config folder. `fleet accounts sync` links it there. The script stays in `~/.claude`.

<!-- wrapup-settings:start -->
```json
{
  "hooks": {
    "Stop": [{ "hooks": [{ "type": "command", "command": "~/.claude/klepsydra-wrapup.sh", "timeout": 10 }] }]
  }
}
```
<!-- wrapup-settings:end -->

Merging it adds a second entry to the `Stop` list above; keep both.

To close the Playwright MCP browser when a session ends (#379), register
`klepsydra-browser.sh` as a second `SessionEnd` hook (step 1 installs it). It
closes only the Chrome that this session's Playwright MCP server opened (an
`mcp-*` profile in Playwright's own cache folders, never your own Chrome or Edge): TERM,
then KILL after 1 s. It is not `async`, and its `timeout` raises the 1.5 s that
Claude Code otherwise gives every SessionEnd hook together. A browser left
behind by a server that was killed outright is closed by the resume service,
and `fleet doctor` lists the open ones.

The same script shows when an agent holds the shared browser (#533). After one
of the Playwright browser tools succeeds, the fleet hook marks the session's
file `"browser": "used"` and its card shows a **browser** chip; `browser_close`
and the session's end clear it. The script confirms the mark `"open"` once it
sees that session's own MCP Chrome, at the session's next browser step or the
resume service's next pass (`klepsydra-browser.sh --sync`), which also drops a
mark it cannot confirm and marks `"closed"` a confirmed window that went.
Registered as a `PreToolUse` hook on those tools, `--pre-tool` adds a note for
Claude when its confirmed window was closed, so it tells you. It never blocks a call: it always exits 0, and
`|| true` keeps a call going even if an older copy of the script is installed.
`fleet install` registers it, once the script's copy is in place.

An agent that ends its turn with its browser window still open is sent back once
(#1273). Registered as a `Stop` hook, `--stop` asks it to call `browser_close`,
or to keep the window for you (a sign-in, a CAPTCHA, a page to look at) with
`klepsydra-browser.sh --waiting SESSION`. That mark holds for the windows open
then, until the session's next prompt (a scheduled one too, as a hook cannot
tell it from yours). The hook asks at most once a turn, only the session whose
own Playwright window is open, and not while a subagent or another background
task may be using it, nor a headless run. A window you open by hand on a
Playwright profile, to sign in, is never meant or closed. On any error the turn
ends. `fleet install` registers this one too.

For a window nobody comes back to, the Playwright MCP server has a limit of its
own (`--idle-timeout`, off for a visible window unless set). Put it in `env` in
each account's `settings.json`, in milliseconds; 2 hours leaves time to fill in
a form by hand. `fleet doctor` says when an account has none.

<!-- browser-settings:start -->
```json
{
  "env": { "PLAYWRIGHT_MCP_IDLE_TIMEOUT": "7200000" },
  "hooks": {
    "Stop": [{ "hooks": [{ "type": "command", "command": "~/.claude/klepsydra-browser.sh --stop || true", "timeout": 10 }] }],
    "PreToolUse": [{ "matcher": "mcp__.*playwright.*__browser_.*", "hooks": [{ "type": "command", "command": "~/.claude/klepsydra-browser.sh --pre-tool || true", "timeout": 10 }] }],
    "SessionEnd": [{ "hooks": [{ "type": "command", "command": "~/.claude/klepsydra-browser.sh", "timeout": 5 }] }]
  }
}
```
<!-- browser-settings:end -->

For the ledger (see [The ledger](#the-ledger)), also merge this `env` block
into the user-scope `~/.claude/settings.json`. Claude Code reads these
settings only from user scope, not from a repository's settings:

```json
{
  "env": {
    "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
    "OTEL_METRICS_EXPORTER": "otlp",
    "OTEL_LOGS_EXPORTER": "otlp",
    "OTEL_EXPORTER_OTLP_PROTOCOL": "http/json",
    "OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:4318",
    "OTEL_METRIC_EXPORT_INTERVAL": "15000",
    "OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE": "cumulative"
  }
}
```

Cumulative temporality makes each export carry the session's running total.
The first export after the overlay reopens then restores what the session sent
while it was closed; only a session that starts and ends while the overlay is
closed is lost. Tokens restored after a gap are counted on the day they
arrive. Claude Code reads these settings at startup, so a session started
before the change keeps its delta exports until it restarts
([Grafana](https://grafana.com/docs/grafana-cloud/monitor-infrastructure/integrations/integration-reference/integration-claude-code),
[Last9](https://last9.io/docs/integrations/claude-code/)).

Leave `OTEL_LOG_USER_PROMPTS` and `OTEL_LOG_TOOL_DETAILS` unset, so prompts and
tool arguments stay redacted.

The hook picks the overlay's data dir for the platform it runs on: on Linux,
the XDG data dir; under WSL, the Windows side, since the overlay there is a
Windows app.

Set `KLEPSYDRA_DIR` if your Windows user differs from your WSL user. It
configures the status line and the fleet, wrap-up and browser hooks, and the scripts
in `fleet/` need it whenever your Windows user is not `ajbar`. These want a WSL
path (`/mnt/c/...`); the overlay
reads the same setting as a Windows path (`C:\...`), so exporting one value
to both sides gives the overlay a path it cannot resolve. The hooks prune
their old files and trace refused locks only when the last folder of that path
is `dev.ajsoftworks.klepsydra`; any other name writes no trace and leaves old
files in place.

A second copy of the overlay, run to test a build beside the installed one,
takes its own `KLEPSYDRA_DIR` and `KLEPSYDRA_NO_AUTOSTART` set to any
value but empty (`1`, say; `0` holds it too). The login entry
is one per app name, so without the second setting the copy re-registers it
with its own path, and the next login starts the copy. With it set, the copy
leaves the entry alone and its start-at-login row in Settings is greyed out.
Both settings together also let it start beside the installed app: without
them a second start only brings the running app's wall forward. Its window
places and, on Windows, its browser folder are in its `KLEPSYDRA_DIR` too, so
it can switch GPU rendering or reset its settings without touching the
installed one.

**2. Build the overlay.** Windows and Linux differ here; see the Linux
section below. On Windows it requires Rust (MSVC toolchain), Node, and the
Microsoft C++ Build Tools:

```powershell
winget install Rustlang.Rustup OpenJS.NodeJS
winget install Microsoft.VisualStudio.2022.BuildTools --override `
  "--quiet --wait --norestart --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
```

```bash
bash scripts/build-windows.sh
```

`KLEPSYDRA_STAGE=klepsydra-build-<name>` builds in a staging folder of its own,
so a branch can build beside the main one.

**3. Start it with Windows.** Run `klepsydra.exe` once. It registers itself to
start at login; **Start with Windows** in Settings turns that off.

Published readings live in `%LOCALAPPDATA%\dev.ajsoftworks.klepsydra`, so
uninstalling with *Delete application data* ticked takes them with it. Leaving
it unticked keeps them for a reinstall; they are rewritten within seconds of
the next Claude Code render by any terminal signed into that account.

### Linux

Tested on Debian 13 with XFCE on X11. Install Rust with
[rustup](https://rustup.rs), then the WebKitGTK, tray and build packages:

```bash
sudo apt install libwebkit2gtk-4.1-dev build-essential curl wget file libxdo-dev \
  libssl-dev libayatana-appindicator3-dev librsvg2-dev nodejs npm
bash scripts/build-linux.sh
sudo apt install ./src-tauri/target/release/bundle/deb/klepsydra_0.1.0_amd64.deb
```

Run `klepsydra` once. It registers itself in `~/.config/autostart`, so it starts
with every later login.

The wall's buttons need tmux, `xdotool` and `xdg-open`, and `xprop` to restore
a minimized terminal (`sudo apt install tmux xdotool xdg-utils x11-utils`).
**+** (New session) opens the first of xfce4-terminal, gnome-terminal, konsole,
kitty, alacritty, x-terminal-emulator and xterm on PATH, or only the one
`KLEPSYDRA_TERMINAL` names. **Open terminal** selects the session's tmux
window, then raises the terminal that shows it, restoring it when minimized
(without `xprop`, only a terminal already on screen). Folder and GitHub open
through `xdg-open`.

The tray icon needs a StatusNotifierItem host. On XFCE that is the Status Tray
panel plugin (`xfce4-panel --add=systray`). Stock GNOME has none and needs an
AppIndicator extension. Without a host the gauge still runs, but the tray menu,
and with it Quit, is unreachable: `pkill klepsydra` stops it. Settings stays
reachable from the wall's gear, and with the meter hidden klepsydra opens the wall as it
starts, so there is always a way back.

Tauri's X11 click-through leaves one input pixel at the window's top-left
corner, which sits in the panel's transparent rounded corner.

The gauge needs an X11 session. A Wayland compositor shows clients no global
pointer, so under Wayland the drag handle stays inert.

`sudo apt remove klepsydra` leaves the published readings in the data dir; they
are small, and rewritten on the next render.

**Upgrading from a build older than this one:** step 1 again. The hook is a
copy in your `~/.claude`, so an upgraded overlay meets a hook still publishing
to the previous location, `%LOCALAPPDATA%\klepsydra`. The overlay reads both, so
the gauge keeps working either way; once the hook is re-copied, that folder
holds nothing current and can be deleted. Step 1 re-copies `klepsydra-cast.json` too: a
cast from before the character colours has no accents, so the buttons would
lack markers while their tmux windows stay plain. The same holds whenever the cast
grows: a face missing from the installed copy gets no window colour. Install the
hooks with every app update: the hook gives each session its face, and an app
newer than the hook shows medallions until the hook is copied. A fleet
hook from before Ping counts no turns, so its sessions get the done chime by
an older rule that can also chime when a session is resumed or a turn is
interrupted.

## Using it

Grab the dotted handle on the left edge to drag the gauge anywhere; it
remembers where you put it. Everything except that handle, the account chips
(or the word in their place when all are hidden) and the portraits is
click-through, so the gauge never intercepts a click meant for the window
underneath.

Scroll on the handle to resize the whole gauge, text and bars together, from
75% to 236% in 10% steps; the new size shows briefly and is remembered,
for each layout apart. The point under the pointer stays put, so the handle
stays under it. When rows come or go, the gauge grows away from the screen
edges it sits nearest: parked over the taskbar, it grows upward. Either way it
stays on its monitor; one you put a little past an edge stays as far past it, up
to a quarter of its size. Scrolling relies on Windows' "Scroll inactive
windows when I hover over them", which is on by default.

Settings has sliders for both, for when you would rather not aim at the handle:
see [Size and position](#size-and-position).

Dragging is handled in the backend rather than by `data-tauri-drag-region`,
which needs a focused window -- this one is deliberately unfocused and
click-through, so webview drag events never arrive. The pointer watcher reads
the mouse button straight from the OS instead, and a drag only begins on a
press that starts on the handle.

Neither Windows nor Tauri's X11 backend offers per-region hit testing for a
click-through window -- ignoring cursor events is all or nothing. So a
background thread watches the pointer and makes the window interactive only
while it is over the handle or the chips and portraits. The frontend reports both
rectangles rather than the backend hard-coding them, so restyling cannot
desync the two.

The tray icon is itself a miniature of the bar, redrawn as the reading changes,
so the level stays readable when the overlay is covered or a fullscreen app is
in front. Its menu holds actions, no settings: **Show** or **Hide the wall** and
**the meter** (each names what it will do now), **Settings...**, a
**Troubleshooting** submenu and **Quit**. The icon may start in the
notification-area overflow.

Under Troubleshooting, **Set the meter's home here** saves where the gauge sits
now, and **Reset the meter's position** returns it there, keeping the corner
nearest the screen edges: a gauge homed on the taskbar returns to the taskbar at
any size, and one homed a little past an edge returns past it, a quarter of its
size at most. Its monitor is found by position, then by name, then by nearness, and a
changed resolution moves home to the same relative spot. With no home saved, it
goes over the primary monitor's taskbar, 220px in from the right. **Reload** loads
both windows' pages again and keeps every setting. On Windows, **Turn GPU
rendering off and restart** helps when a window turns black or garbled; the item
then reads **on**. **Open logs folder** shows the [logs](#logs). **Reset app
settings and restart** asks first, then puts the app's own choices and window
places back to their defaults, side panels too, and keeps the old settings in
`prefs.json.before-reset` (`-2` and on for the next ones). It never touches sessions,
records, the queue or the two files chosen under [Which files](#settings).

### Settings

Every setting lives on one page of the wall window: the wall's gear, **Ctrl+,**
or **Settings...** in the tray opens it. A choice applies at once, with no Save
button, and each row shows what the app answered, so a choice it could not make
(a held login entry, a phone wall whose port is in use) shows as it is, with the
reason under the row. Beside the rows a small copy of your desktop, with
Hephaestus, Athena and three workers, answers each choice as you make it. A dot
marks a setting you changed from its default, and **Reset** puts the default back.
A section with changes has a reset of its own (**Reset Voices**), and the page ends
with **Reset all settings…**, which first lists each change, from what to what. Both
then offer **Undo**. Either puts a meter that was moved or resized back at its home and
100%; neither moves the wall or restarts anything: the tray's **Reset app settings and
restart** also clears the window places. None of them touches the
queue or Needs you files. The page's resets leave a list of speakers set in keryx
itself alone; the tray's puts keryx back to **Orchestrator only**.
[Watch it for 16 seconds](assets/settings.mp4).

<p align="center">
  <img src="assets/settings.png" alt="The Settings page at 1920 px: the palette, the density of the cards and of the Timeline, and the Needs you layout, and beside them a small desktop showing Hephaestus, Athena and a list of agents" width="800">
</p>

Press `/` to search by name, description, choice or an everyday word (`audio` finds
**Voices**, `startup` finds **Start with Windows**, on Linux **Start at login**), the best match first; Escape clears the search, then
returns to the wall where you left it. The page is not on the phone wall, which
only reads.

**Palette** tints the whole app: seven palettes (**Warm gray** to start, and
the **Warm brown** the wall wore before) and **Your own**, a dial of every hue,
each **Dark** or **Light** at one switch that keeps the hue; Warm gray's light twin is
**Paper**. One hue makes every surface, word and accent, each at a
fixed lightness, so contrast stays the same all the way round; in a tinted palette
the row says how much the faintest words keep. The colours that mean something (needs you, failed,
done) never change, and a hue close to the amber or the red leaves the accents gold.
The orchestrator's card is that hue too, deeper, and copper where it would read as amber or red.
Light no longer follows the system. The choice is kept in `prefs.json` (`"palette"`),
the gauge and the phone wall wear it too, and a character set may name a palette of its own, which your choice
overrides.

**Animated characters** off stands everyone still, on the cards and in the large
portrait, at once and with no restart. It is on to begin with; when the system asks
for reduced motion they stand still either way, and the row says so. A phone
follows this too until it has a choice of its own, and its own reduced motion setting always wins. Kept in `prefs.json` (`"character_motion"`).

**Accounts** shows who your tools are signed in as and what your meter shows. Each account the meter knows has one switch, **Show on
the meter**. A hidden account's part and its portraits leave, the rest close up in the same
order, and the window shrinks from its free end; a new account starts shown. Right-click a
part of the meter for **Hide** and its name. With every account hidden the meter is one word,
**Accounts**, which opens this section. When two Claude accounts show, each wears its name; two
under one name, as two personal ones are, are numbered.
Hiding is for the eye only: the fleet's routing, its limit alerts and the launcher still read
a hidden account, so when the route's next pick is hidden, no other part takes its mark. The phone wall leaves
the same accounts out. Kept in `prefs.json` (`"meter_hidden"`, a list of account ids).
[Watch it](assets/meter-accounts.mp4).

<p align="center">
  <img src="assets/meter-accounts.png" alt="The compact meter five times: as it was, with both Claude accounts named, with one account hidden, with two hidden, and with all hidden, when only the word Accounts is left" width="800">
</p>

The same rows sign your tools in: Claude Code (one row per config folder), Antigravity, GitHub and GitHub Copilot.
**Sign in** starts the tool's own login and opens the company's own page in your browser; the row changes by itself when
it is done. GitHub's one-time code shows large, with **Copy code**. **Use a terminal instead** runs the same login in a
terminal tab, for a login that asks for something there. **Sign out** asks first and names the running sessions it would stop;
Copilot signs out only with `/logout` in a session. A login that expired, or ends within 10 days, is also in **Needs you**.
A tool that did not answer says **Could not check**, never signed out. Emails and account names show only while
you hold **Show** down, and none of this reaches the phone wall.

klepsydra never sees a password or token: the browser and the tool do the login between them, and the
app asks each tool for its own status (`claude auth status`, `agy login --status`, `gh auth status`, Copilot's `auth.getStatus`).
Its log says which tool, how it ended and how long it took. The rules are in `hooks/klepsydra-signin.sh` and `src-tauri/fleet/src/signin.rs`.

**Show the meter** hides this gauge entirely; so do the tray and **M** on the wall,
which also bring it back. While it is hidden it reads no usage, and the tray icon
goes back to the plain one.

### Compact

**Compact** in Settings puts the chips in one row, each a logo, a bold
percent, a countdown ("4h 58m", "3d 11h") and its pips, with a thin bar between
accounts. Off, the gauge stacks them: a line per account with every
window's percent and countdown.

<p align="center">
  <img src="assets/compact-taskbar.png" alt="The compact gauge at taskbar height, a chip per account: Google AI Pro 7% with 1h 51m to reset, Copilot with no reading yet, Personal 57% with 7m, Team 12% with 2h 29m, each chip with the portraits of its sessions and their status badges" width="720">
</p>

Each layout keeps its own size from the handle, since compact is sized to the
taskbar and the stack to the desk. Compact opens at 100%, where four chips stand
42px tall, and it fits inside a 48px taskbar up to 110%. The choice is remembered, and switching keeps the gauge on the
screen edges it sits nearest, so a gauge on the taskbar stays there.

### Size and position

Under **Meter** in Settings, three sliders size and move the real meter as you
drag them:

| Slider | What it does |
|---|---|
| Size | the same steps as a scroll on the handle, 75% to 236%; each layout keeps its own |
| Left and right | 0% is flush with the left edge of the screen, 100% with the right; -10% and 110% are a little past them |
| Up and down | 0% is flush with the top, 100% with the bottom; -10% and 110% are a little past them |

The two position sliders run along the edges of a small drawing of the screen the
meter is on, with the meter in it. 0% and 100% are flush at any size, and a slider
dragged close to one rests on it. Past an edge the slider counts the meter's own size:
at -10% and 110% a quarter of its width or height is off the screen, and never more. A
resize or a restart keeps it as far past the edge. A meter left past an
edge by a larger display scale, or by a screen that shrank or was unplugged, comes back
wholly on at its next resize, move or start, unless it hung past that edge before. A
smaller display scale can draw one past the right or bottom edge back in. The dotted handle is at the meter's
left end, so far past the left edge it is off the screen too: move the meter back with
the slider or a reset. Drag it by its handle to take it to another screen. Move or
scroll the meter itself and the sliders follow. The arrow keys move it one pixel, or
one size, at a time, through an edge too; Page Up and Page Down go a tenth of the way,
stopping at an edge, or three sizes; Home and End go to the sliders' ends.
**Reset** puts the size back to 100% and the meter back at its home, past an edge if
you set it there (**Set the meter's home here**, in the tray). With the meter
hidden the sliders are off, and say so.

### Background opacity

**Background** in Settings is a slider, 0 to 100% in steps of 5 (85% to
start). The gauge wears it once the slider rests (a quarter second,
or at once on release) and it is saved in `prefs.json` (`gauge_opacity`). As the
panel thins, its text takes stronger ink, so small text keeps 4.5:1 contrast
(WCAG 1.4.3) over the lightest or darkest desktop:

| Opacity | Text |
|---|---|
| 85% and up | the theme's own |
| below 85% | the faint words (resets, labels) take the full ink |
| below 65% (dark scheme) or 50% (light) | light ink with a dark halo, in either scheme |

At 0% the panel is clear: the text, the pips and the portraits stand on the
desktop with their halo. The tray icon keeps the theme's own colours. With
Windows' Transparency effects off (or High Contrast on) the panel is solid,
whatever the slider says.

### Staying in front of the taskbar

The taskbar is itself a topmost window, and within that band z-order goes to
whichever window was raised last -- so clicking the taskbar buries a gauge
sitting over it, and takes the drag handle out of reach. Tauri's
`set_always_on_top` diffs against the flag it already holds and does nothing,
so klepsydra calls `SetWindowPos` with `HWND_TOPMOST` twice a second instead.
`NOMOVE`/`NOSIZE` preserve your position and `NOACTIVATE` keeps focus where it
was.

On Linux the gauge sets `_NET_WM_STATE_ABOVE` and the window manager keeps it
there, so no re-assert runs. On XFCE it stays above the panel when the panel
is revealed.

## The fleet strip

<p align="center">
  <img src="assets/fleet-strip.png" alt="The gauge's line per account (Google AI Pro, Copilot, Claude Personal and Claude Team, each with its use and time to reset), and at the end of each line the portraits of its sessions, sixteen in all, each with a badge for its status" width="760">
</p>

With several Claude Code sessions open, klepsydra shows a portrait for each
beside its account's chip, with a badge for its status; a session whose
account has no reading sits after the last chip. Antigravity sessions get a portrait and a card too.
Each badge has its own
shape, symbol and colour, from the Okabe-Ito palette:

| Badge | Status | Means |
|---|---|---|
| orange diamond `!` | needs you | a permission, a question, a plan or an MCP server's request is waiting |
| vermillion square `×` | error | the last turn ended on an API error |
| blue circle `…` | working | a prompt is being answered, or the turn ended with subagents or background shells still running (the prompt is free meanwhile) |
| blue circle `?` | working? | working, but nothing has happened for 10 minutes; the turn may have been interrupted |
| orange diamond `?` | needs you? | waiting on you with no word for 30 minutes; the session may be gone |
| green circle `✓` | done | the last turn finished |
| grey ring `○` | not started | no prompt yet |
| grey ring `?` | silent | no heartbeat and no event for 90 seconds; the session may be gone (never shown for a session waiting on you, since an open prompt hides the status line and stops the heartbeat) |
| grey ring `–` | ended | the session ended; it leaves after 10 minutes |
| grey ring `–` | ended · gone | the session's Claude process is gone (a reboot or `wsl --shutdown`); it leaves after 10 minutes |

No hook fires when you answer a permission prompt, so for a session in tmux
the hook starts a watcher on its pane at each prompt. Within a few seconds of
the dialog closing (Yes or No, typed or from Remote Control) the card is
working again; a denied turn then settles to done at its idle prompt. A
subagent's ask also ends when that subagent stops.

On a card, an ended or error pill names its reason: "ended · exited",
"ended · gone", "error · rate limit".

A piece of background work stops counting once the hook has not heard of it
for an hour: each tool call a subagent makes renews it, while a background
shell's only word is its start. A session whose turn ended with nothing but
such stale work out reads done, so a forgotten dev server cannot keep a card
working forever.
A subagent that runs in the foreground dies with an interrupted turn, which
runs neither Stop nor SubagentStop; the idle notice that follows drops every
subagent not seen to launch in the background, so such a turn still reads done.

Sessions that need you come first, the longest wait leading, then errors,
work in progress, finished work, and the rest. A session that starts needing
you pulses once, unless the system asks for reduced motion. Every status
shows its age, in the portrait's tooltip and on its card. A ring around each
badge keeps it at 3:1 contrast against the strip's backdrop.

Click a portrait to open the card wall at that session. It is an ordinary
window, made on the first click and only hidden after that. The bar keeps
status on the left: the counts of sessions that need you, work, are done, and
are idle or ended (an error count only when one exists), then **CI** and
**Fleet** only while something there needs a look. Beside the Agents and Timeline switch
three icons set the cards' size ([density](#density)). Split and Ledger, as icons,
**+** (New session), with its list of the engines, and the gear that opens
[Settings](#settings) sit on the right. Each card shows:

- the session's face in a ring showing its background crew (a Comfortable card
  with a figure shows the same arcs in a row beside the name): one solid arc per
  piece of work, agents first, clockwise from 12 o'clock, in the character's
  colour (gold for a medallion). A subagent's arc is thick and a background
  shell's or other task's thin, so the kind rests on width, not colour. Arcs
  are kept apart by a fixed 14 px gap (11 px on a compact card), a lone arc
  keeps its gap at 12 o'clock, at most five show with "+N" beside the ring for
  the rest (a shell keeps at least one), and the ring is plain with none out.
  The ring's tooltip names the two kinds;
- its state: a badge, a label and an age, with the reason on an ended or error card. In Comfortable
  they stand at the left of the card's base; in Compact, beside the name;
- what is out ("2 agents, 1 shell, 1 task") and, once the turn has ended with
  that work still running, "prompt free": the session takes a new prompt
  meanwhile. Screen readers hear it; **Full text** shows it;
- the session's name, where it works now (repo, worktree, branch chip: the
  repo of its own last edit, else its folder's, and its folder's again once that
  worktree is removed; a subagent's edit never moves it; two lines at most on a full card, one on a compact
  one, with all of it on hover, wrapped instead on the phone wall), and under **Full text** the other repos it
  touched ("also in") and those only its subagents worked in ("helpers in"): up to four by name, then a "+N" chip naming the rest on hover. The repo
  name opens its folder; a GitHub icon and the branch chip open them on GitHub;
- for a session that needs you, a line saying what it waits for, on one
  line with all of it on hover; cut short, it loses its middle, so the tool's
  own name stays in view ("approve mcp__plugin_pl…browser_navigate");
- one line of what it is doing: while a turn runs, the latest thing the session
  said (#410); once it ends, the reply on two lines, one while the card
  asks or shows an error (hover for all of it), with the last prompt above it
  in a quoted block under **Full text**; an error takes two lines, with all of
  it on hover; a play
  button beside a reply whose audio keryx kept (keryx's `reply_clips`, on by
  default). It plays the reply the card shows, on this
  machine, one card at a time; press it again to stop. Three dots there mean
  its voice is on its way. New words leave a clip that plays to reach its end.
  keryx writes the clip to `replies/<session id>.wav` beside the fleet folder,
  and, when newer than 0.15.0, which reply it holds to `<session id>.json`; without
  that, a clip counts as the reply's when it is no older than the reply, so a
  reply that waited long to be spoken can still sound like the one before it;
- an icon for the model's maker, with the engine and model on hover, and an
  account chip while live cards run on more than one account (on a narrow card its
  first word, or its icon alone with the name on hover, in the maker's place where the line is full);
- a chip counting the tool calls a guardrail turned down, when there are any.

Click a card anywhere outside its own buttons and links, or its figure from the keyboard, to open the
whole session (#968): the character standing on the left, and on the right everything the card holds
with its lines uncut: its latest message in full (up to 8,000 characters), your last prompt (its first
600 characters, as the card keeps it), where it works, its model and what it did today. It follows the session while it is open. Drag the line between the two,
or reach it with Tab and use Left, Right, Home and End, for a bigger picture or more of the words (#1171): a scene shows more of itself, a tall figure grows until it shows to the waist. It stops where a face would
be cut or the words would get too narrow, is kept for every character, and a double click puts it back. Let it go well past where it stops, or press
Home or End once more, and one side stands alone (#1189): the words over the whole width, which the next view keeps, or the whole character, until the view
closes. A question that waits and the buttons stay. The tab on the edge, Enter on the line or a drag back brings the other side again. A narrow window stacks the
two, with no line to drag, and the phone's page has none either. Escape, **Close** or a click outside shuts it, and focus goes back to the card. The view grows out of its card in a quarter
of a second, or opens at once when the system asks for reduced motion. The hook keeps a message longer
than the card's 600 characters in the session's own file, and the wall reads it only when a view opens. A card ends in "…" where its message goes on.

Scroll up in that view, or press **Earlier messages**, to read back through the conversation (#1172): what you typed and what the agent answered, each run of tools as one quiet line
("ran 6 commands"). Older messages come in a piece at a time, so a session of hundreds of megabytes opens as fast as a new one. A new message never moves what
you are reading: **Jump to newest** counts what came in and takes you there. **Copy** under an answer copies it. It is for reading only: you answer
in the terminal, one click away. The app reads the session's own transcript when you open the view and nothing while it is shut, copies it nowhere, and never serves it
to the phone. Claude Code and Antigravity sessions have it; for one whose engine names no transcript, such as Copilot, the view is as before.

A play button stands beside each reply there that keryx spoke and still keeps (#1284): it plays that reply on this PC, press it again
to stop, and shutting the view stops it too. Replies said more than once each have their own. A keryx newer than 0.15.0 keeps them, up to
500 MB of the newest (keryx's `reply_history_mb`), so an old conversation may have none. The phone has no
conversation view, so it plays only a card's latest reply.

Each card wears its character's colour: in Comfortable its edge (until it asks or errs), the light behind
the figure and its name; in both looks its chips (#247). Status is the card's base in Comfortable, and the whole card in Compact
([Density](#density)). Only the exceptions are loud: amber when a card needs you, red on an error. A done, not-started, silent
or ended card shrinks to a slim row (its name, where it worked, its latest
reply on one line and its buttons), and ended, silent and not-started ones are
dimmer. The grid uses
columns at least 420 px wide: four at 1920 px, two at 1280, one at 800.

The orchestrator's card stays put (#951): it is always the first card, whatever
the sort, above every status lane, and it keeps its full size when its turn is
done. At two columns (the split view) it takes a row of its own, never smaller
than a worker's card, with a larger figure and its epithet, chips and summary
whole. With three columns or more it stands across two while the wall has room,
and workers fill the rest of its row; above status lanes the row is its own. During a handover two sessions carry the
role: the one started last holds the place, and it crossfades in (reduced motion:
no fade).

While keryx plays a line, the speaking session's portrait shows it. keryx
writes `speaking.json` into the fleet folder for each sentence (its
`docs/speaking-signal.md` is the contract), and the overlay gives it to the
card whose Claude process (pid and start time) is keryx's; failing that, the
card with keryx's session id; failing that, the one live card wearing its
voice. Gold waves ripple outside the crew ring, paced by the line's loudness.
A gap between sentences shorter than 600 ms keeps them up, and a line cut off
stops them at once. The wall's live region says "Hermes speaking" once per
line, not per sentence; under reduced motion a still gold ring shows instead,
and on the strip the portrait wears a gold ring. A file whose line has ended,
whose version is not 1, or that starts more than 5 seconds ahead shows
nothing, so a crashed keryx leaves no waves behind. A read that fails or
catches a half-written file keeps the line it replaces until that line's end
and the 600 ms hold; only a removed file stops the waves early.

**Open terminal** (Jump) brings the session's terminal to the front. For a
session started with **+** (New session), it finds the session's tmux window by
pane id and checks the Claude process is still in that pane, selects the
window, then selects the Windows Terminal tab titled exactly "klepsydra
sessions", the fixed title of the fleet tab; a hand-opened session of that name,
whose title starts with a status glyph, is not it. If the pane now holds
another session, or a Jump of that card is still running, the card says so
and no tab is selected. A terminal that came to the front needs no words. If no
tab matches, the window is still selected and the card
says "Selected the session's tmux window."; hidden tabs, two matching tabs and
a UI Automation failure are reported as they are. If Windows keeps the focus,
the tab's taskbar button flashes instead. A session in tmux opens this way
before it has a name.

When Open terminal is off, its reason ("session ended", "no session name
yet") shows as small text beside it.

For a tab opened by hand, Jump selects the tab whose title, after its status
glyph, is exactly the session's name. With no such tab, or more than one, it
says so and does nothing. When Windows Terminal hides its tabs (full screen or
focus mode), it says that instead. A tab renamed in Windows Terminal (Rename
tab) keeps that name and ignores Claude Code's title, so Jump cannot find it.
Rename the tab by hand to exactly the session's name (right-click the tab,
Rename tab), or start the session from **+** (New session), which needs no tab
title.

**Clear** on an ended or silent card takes it off the wall now. Its record
stays, so its face is still counted as shown today, and a session that is still
running brings its card back at its next event, an ended one when it is resumed.

With no session running, the keeper holds the wall in place of the cards:
"All quiet.", a line on what will appear, and one large **Start the
orchestrator** button. It runs `fleet recover`, which brings back what a restart
stopped or, with nothing to bring back, starts a fresh orchestrator, and says
which in the note beside **+**. **+** stays the way to open a plain
session. While one runs, the other is off. When only ended cards remain, the same view shows with **Clear N
ended sessions** beside the button. Clicking a strip portrait of an ended
session shows the ended cards instead, until a session starts or they are all
cleared. It fades in, and appears at once under reduced motion.

### Ending a session

A session that runs in klepsydra's tmux (the socket `klepsydra`) and has a
known `claude` shows a three-dot button, named "Session actions for" the
character, away from Open terminal and Clear: at the top right of a
comfortable card, in the bottom-left corner of a compact one. Its menu opens
inside the card. The menu offers **Interrupt**, while the
card reads working, and **End session…**. Interrupt sends Esc to the session's pane
and asks nothing. **End session…** opens a dialog that names the character
and the repo, with Cancel focused, so Enter right after it opens cancels.
Its **End** button wakes a second after the dialog opens, so a double-click
cannot reach it. **End** the character, and the card reads "Ending Hephaestus
in 5 s" with an **Undo** button. Only when the five seconds run out does klepsydra type
`/exit` into the pane. A click or a key never ends a session on its own, and a
card that disappears, or leaves klepsydra's tmux, cancels its pending end.

One known limit: with Claude Code's vim editor mode on, the prompt may not
read `/exit` the way klepsydra expects, so Enter is not pressed and the card
says so; end such a session from its own terminal.

The card refuses, with the reason, whenever Jump would (no pane recorded, a
pane that is gone or now hosts another process), and in these cases too. The
session is outside klepsydra's tmux, so its pane is not ours to type into.
Another End or Interrupt of it is still running. The prompt did not read
exactly `/exit`, so Enter was not pressed and the line was cleared. Or the
session is still running 10 seconds after `/exit` was sent.

### Wrapping up

The wall no longer has a **Wrap up…** button: after a restart the keepalive brings the fleet
back by itself. To have one session checkpoint, record what still runs and commit its
handoff, type `/klepsydra-wrapup` in its terminal. The code behind the button is on its way out
([#1092](https://github.com/ajbarea/klepsydra/issues/1092)).

### Density

**Density** is **Auto** (the default), **Comfortable** and **Compact**, for the cards and for
[the Timeline's streams](#timeline-the-water-clock): three icons in the bar, for the view on screen, and a row for each view in Settings. Auto says what it picked: "Auto (Compact)". For the cards, Comfortable is the wall at the top of this page:
the orchestrator's row and two workers fit the wall in split mode (about 945 to 958x1000 of
content), four cards while no orchestrator runs, and eight fit it maximised (three columns, or four when what the cards ask needs the height, about 1920x1000) with no scrollbar, as the
browser test measures them: every card waiting on you to approve a long
MCP tool, or every card ending on a long API error, each with a long session
name, place and branch, twelve other repos, a crew, a long prompt and reply,
and a guardrail chip. A wrap-up line or a long note under a
button can still make a forced Comfortable wall scroll; Auto takes a smaller
card then.
Both give way as Auto does while the wall would scroll: Comfortable drops the names of the status lanes, and Compact goes on
to the brief card and the line of finished ones described below.
In Compact the card itself is the state: a card that needs you is amber all over, one that stopped on an error is red,
a working one is tinted with a lit edge, and a finished or resting one is dark with only its edge. The task is
the largest line, beside a 64 px portrait (crew ring and speaking waves included, in black or white on amber and red) and the smaller name;
then one line for where it works, the crew and a "+N" chip
for the other repos it or its subagents touched (hover it for their names); and the exchange,
the reply on two lines. The orchestrator's card, the widest, is only tinted, and its figure moves there as it does in Comfortable.
"updated 7m ago" joins the state's time ("30m · 7m
ago"), and Clear sits beside Open terminal and takes
its place when it is off. A line at the foot of each compact card is kept for
a button's note, or the reason Open terminal is off, so neither covers the
card's text; a note cut short shows in full on hover. An off button's name
carries its reason for screen readers too.
Seven compact cards, the orchestrator's row among them, fit the wall snapped to half a
1920x1080 screen (about 945x1000 of content) and sixteen fit it maximised (about 1920x1000).

In Auto the wall never scrolls. It tries the largest card first, at every number of columns the window has
room for, on an unseen copy of the wall and its bar, and keeps the first that fits: Comfortable, then Compact,
then a brief card with the name, the state, the task and one line of the message. Before it takes a smaller
card it drops the names of the status lanes and packs the cards, still in the lanes' order: each lane starts a
row of its own, which costs more room than a card does. Room left over goes to the messages, as more lines. When even brief cards do not fit, the finished ones fold into one line under the wall
("6 done", with their names), which opens on a click; then the resting ones keep only their name and state;
then the working ones leave their message out, and at last the resting ones join the line. A card that is working, asks you something or stopped on an error never folds,
so a small window with more of those than it has room for still scrolls.
It measures again when a card arrives, leaves or grows and when the window or a docked panel is resized. In a
window that keeps its size it turns to a larger card only once one more would still fit, so a session ending and
another starting at the boundary leaves the wall as it is. A window too small for the last step, or text enlarged past it, scrolls. The phone's page
keeps one column and scrolls. The choice is saved as `wall_density` in `prefs.json`.
The streams' own is `streams_density`; a phone has one size for both views, its own.

<p align="center">
  <img src="assets/wall-compact.png" alt="The wall in Compact at 1920 px: sixteen smaller cards in four rows, each with its round portrait and status, and most with a place and the last exchange cut short" width="900">
</p>

### The window's bar

On Windows the fleet window has one bar: its counts and buttons, with
Minimize, Maximize and Close at the right end. Drag any empty part of it to
move the window, double-click it to maximize or restore, and right-click it
for the system menu (Alt+Space opens it too). Hovering over Maximize offers
Windows 11's snap layouts. The bar stays at the top as the cards scroll. In
the background only its three window buttons fade, since the counts are often
read from the terminal beside it. In a window too narrow for all of it, **More** (three dots) holds
what does not fit: Split and Ledger first, then the sizes, and What's new last (the Timeline's *Compact* bar goes [further](#timeline-the-water-clock)). On Linux the window keeps the desktop's own
title bar.

### Split mode

<p align="center">
  <img src="assets/wall-split.png" alt="The wall at split width, 958 px: the orchestrator's Comfortable card across the full row, workers in two columns under it, with the counts, Needs you, the view switch, the … menu and the + above" width="480">
</p>

On Windows, **Split with terminal** (the icon beside **Ledger**'s) puts the wall on the
left half of its monitor and the `fleet` Windows Terminal window (the one
holding the "klepsydra sessions" tab) on the right half. The halves are of
the work area, so the taskbar stays clear. The windows' visible edges meet
on the split line, and the terminal is stacked right under the wall so no
other window covers its half. Pressing it also selects the fleet tab there. A maximized
or minimized window is first shown at its normal size without taking the
focus; a terminal maximized and then minimized comes back at its normal size
on the right, not maximized.
Pressing it again turns split off and puts both windows back where they were,
maximized if they were; a window closed meanwhile is skipped. The toggle is
pressed only while the split stands.

Split stays on until you turn it off: by the toggle, or by moving either
window out of its half (dragged or resized by more than 4 px, maximized or
minimized). Both windows then stay where you put them, one press on **Split**
snaps them back, and the [log](#logs) names the window and how it left. Nothing
else changes the saved choice:

| What happens | What Split does |
| --- | --- |
| The terminal is not open, or does not answer, as after a start | tries again every 3 seconds for a minute, then shows **Waiting** |
| You are moving or typing in one of the two windows | holds off until you have paused for 2 seconds |
| Either window closes | the same, and again when that window comes back |
| You minimize or maximize a window that it has yet to put in its half | leaves that window so until you restore it |
| A screen comes, goes or changes size, and Windows moves the windows | splits them again once the screens have been the same for 8 seconds; until then only dragging a window out of a split that stands counts as yours |

While it tries, the toggle has a dashed edge, and a click turns it off. While
it shows **Waiting** nothing moves by itself: a click tries again, and so does
the next start. A click that cannot split says why. The split's own moves, and
half a second of settling after them, never count as yours. The watcher is a
`SetWinEventHook` on the two windows' threads, served by a thread of its
own, so the wall's UI thread does not wake for it.

The other way round, while split is off: snap the wall into the left half
and the fleet terminal into the right half of one monitor yourself (Windows
11 snapping, Snap Layouts or dragging, within 8 px), or restore the one you
minimized or maximized out of the split, and once both have sat
still for a second Split checks itself and saves on, moving nothing. A
reversed or uneven snap does not count, nor a layout already in place when
split went off. Turning it off then leaves both windows where they are.

Split is off by default. Your choice is `wall_split` in `prefs.json`,
and the wall splits again the first time it opens after klepsydra starts. Where the windows sat before is
kept in memory only: after klepsydra restarts, turning split off leaves both
windows where they are. Jump in split mode switches the tmux window on the
right and moves neither window. The toggle is hidden on Linux. A Windows
Terminal window set to stay on top loses that when split, and turning split
off does not set it again.

### Starting sessions

**+** (New session), in the wall's summary bar, opens a list of your engines: each
Claude account (found by its login, whatever its folder is called), Antigravity
(agy) and Copilot. One click on a line starts a session there. The first line is
already selected, so **+** and **Enter** start it from the keyboard. Each line has the
engine, the model and effort it starts on, and the room left from the gauge's
readings: the window with the least room, or when a spent one comes back.
Two accounts whose names start alike show them whole, and two with the same name
get the numbers they have on the gauge.

First stands the engine you set in Settings (**First in the + list**), else the one
you last started from the wall, else the first that can start. An engine that is
out stays listed, greyed, with the time it comes back. One still being asked about,
as Antigravity is at a start, keeps its place and holds up no other. One that is
not set up says why, and a click leads to what puts it right: its sign-in button,
or its row in Settings with the one command to run.

**Model** and **Effort** are in Settings, under **Sessions**, one row per engine, in
Claude Code's words and lowest first. Changing the model keeps the effort, or takes
the nearest lower one it has.

| Engine | Model | Effort | What is sent |
| --- | --- | --- | --- |
| Claude Code, each account | Default, Opus, Sonnet, Fable | Default, Low, Medium, High, XHigh, Max | `--model` and `--effort`; Default sends neither |
| Antigravity | what `agy models` lists, one line a model, under its quota group as `/quota` names it | the levels listed for that model; High until you pick one | `--model` with the id agy lists, which names the level (`gemini-helium-high`) |
| Copilot | none: it starts on Auto | none: Auto ignores one | `--model auto` |

An agy model whose id and label do not name the same level keeps a line of its
own and shows no Effort. While a saved agy model's quota group is spent, the list
starts the first model that has room, and says which. An effort picked for Claude
also drops `CLAUDE_CODE_EFFORT_LEVEL` from that session, which would outrank it.
prefs.json keeps the first line (`new_session_default`, `new_session_last`) and each
engine's model and effort (`new_session_choices`).

A session starts in `launch_dir` as a window of the tmux session `fleet` on the
socket `klepsydra`. The first opens a Windows Terminal window named `fleet` with one
tab, and each later one adds a tmux window to that tab. Closing the tab leaves the
sessions running, and the next session or Jump reattaches. The tab attaches to the
tmux server by its socket path. When that server ends, its tab on Windows closes too, so
the next start opens the only one; a tab that could not attach stays open and says why.

agy and Copilot start locked: read-only, no shell, in
`launch_dir`. agy starts with Remote Control on, so Google's Antigravity app
or site can open the session. A spent Claude account (the app, from its readings) or agy quota
group (the launcher, from agy's `/quota`) is refused even from a list drawn
before it ran out. A wall launch of Claude runs on your subscription only: it drops
the variables that sign its requests or send them elsewhere, a proxy's included
([how to keep a proxy](docs/headless.md#a-pc-that-needs-a-proxy)), and refuses
to start when a settings file sets an API key or key helper.

On a cold WSL the tab can take longer than the 5 seconds the launcher waits
for it. The note then says "Started a session in DIR. The terminal tab has not
attached yet.", and for 30 seconds another **+** or Jump opens no second tab.
A click waits up to 45 seconds for WSL. Past that the note says "WSL did not
answer within 45 seconds. The session may still be starting; check the
terminal before clicking again." A Jump waits 15 seconds, past the 10 seconds a
failing WSL interop call takes to report, then says "WSL did not answer within
15 seconds. The window may still come forward; if it does not, try again." On
Linux both say "The launcher" in place of "WSL". A
slow Jump holds only its own card: other cards' Jumps and **+** (New session)
still run. A Jump that has to open the terminal tab waits up to 10 seconds for
another click opening one, then says so. Each `wsl.exe` call adds a line to
the [log](#logs) with its verb, its session, how long it took and its outcome.

`launch_dir` and `launch_distro` are keys in `prefs.json`, in the app data dir.
`launch_dir` defaults to `~`. `launch_distro` defaults to WSL's default
distro. tmux loads `~/.claude/klepsydra-tmux.conf`, which turns on focus
events so Claude Code can track terminal focus, then `~/.tmux.conf`, which can
turn them back off. The klepsydra file then names each window after its Claude
session. When a pane's process ends with an error, its `pane-died` hook
(`klepsydra-pane-died.sh`) starts the pane again on its saved last screen until
Enter closes it, since tmux 3.4 crashes on a focus event to a dead pane (#290);
`fleet install` has a running server read the conf, so it takes the hook at
once. Another hook (`klepsydra-pane-opened.sh`) notes each pane the server opens in the
fleet's `tmux-panes`: its folder, the name of its program and any file its command names. No other word
is kept, since one may be a password. When the server ends, the log names the last ones. The `fleet-tmux-watch.timer` runs `fleet recover` (which also starts a
fresh one when none is on record) when the fleet's server dies with a crash record (WSL's crash dump or journal line), also on the next
boot when WSL shut down after the crash (the watchdog is a systemd timer, not
the overlay). At a boot, `fleet recover` first waits up to `FLEET_RUNTIME_WAIT` seconds (180)
for `XDG_RUNTIME_DIR` and, where systemd booted, the user manager's socket,
which WSL names before logind makes them, timed by `/proc/uptime`, which a WSL
clock step does not move.
The overlay itself starts a process only as `wsl.exe`: one launch at a time,
and one Jump, End or Interrupt per card at a time. Each comes from a click,
except one call that lists agy's models when the wall first opens. A Jump goes
through a helper (#717): the first Jump starts one `wsl.exe` per distro running
the launcher's `serve`, and later Jumps go down its stdin, since a new
`wsl.exe` session can hang for 15 s under load while one already open keeps
answering. The helper takes a Jump at once or the Jump starts its own
`wsl.exe`; it ends when no listed session in its distro has a tmux pane, and
while it runs it keeps that distro running. Those locks,
and the hooks' and status line's, live in `~/.local/state/klepsydra/run-<host>-<boot id>`
(mode 0700), a folder no caller waits for. When it cannot be used (a symlink,
another user's, writable by others, a read-only or full disk), the launcher says
why, the fleet hook records no session and writes the reason to
`lock-refused` in the overlay's data folder, and `fleet doctor` names it.

A hook that finds the lock busy writes its event to `kept` in that folder, then
waits 5 seconds. If the lock is still busy the hook ends, and the next hook of
any session, or the resume service's next pass, puts the event on its card with
the time it happened. An event that a newer one has overtaken never changes the
state, whether it waited for the lock or its hook was slow; only a request to
you that nothing has answered since still shows. A kept event holds
no more of a prompt or a reply than the card can, and nothing a tool was given or
gave back. The fleet log says which event waited (`fleet.hook.kept`), when it was
applied (`fleet.hook.applied_late`), and if one could not be kept
(`fleet.hook.lost`).

Each kourai character's own colour marks its session twice: its window in
the tmux status bar and a 4 px left marker on its card's **Open terminal**
button, so the gold marker leads to the gold window. The fleet hook sets the
window's colours (`window-status-style`, and `window-status-current-style` with black or white
text, whichever reads better) at the session's start and at its first event
after a theme switch, only on the
`klepsydra` socket, from the theme worn (`<app data dir>/cast.json`, else
`~/.claude/klepsydra-cast.json`). The button is neutral by default, so emphasis
follows urgency and not whichever character a session got. The one filled
button is on a card that needs you (also the quiet "needs you?"): amber, black
text at 9:1, no marker. A session with no character gets the plain
neutral button and tmux's default colour; a disabled button has neither fill
nor marker. The status tones (card edge, pill, badges) stay status-only.
Windows Terminal tabs opened by hand are not coloured.

To see the wall without sessions, serve the repo root (for example
`python3 -m http.server`) and open `/src/wall.html?demo`; `?demo=8` shows
its first eight sessions, `?demo&empty` the empty wall, `?demo&ended` the
wall with only an ended card, and `&theme=professions` or `&theme=dicebear`
another character theme.

Each session gets one face when it starts and keeps it for life, whatever repo
it moves to and whatever ends or starts beside it. The fleet hook gives it, in
the session's record, and the wall, the Timeline, the Ledger, the strip, the phone
wall and keryx all read it there, so a session also speaks in its face's voice.
A worker takes a face no session has shown in the last 24 hours; once all
thirteen workers' faces are taken, the least shown. The keeper of the empty wall
(Hesychia in Kourai) is given to no session. Hephaestus and Athena are
the orchestrator's alone: a new orchestrator takes the one no running session
wears, else the one seen longest ago, and a `/clear` passes it on. A record from
before faces were kept shows a forge medallion until the session's next event: a
laurel ring on a dark disc around the initial of its name, in one of six kourai
metals. [docs/faces.md](docs/faces.md) has the rules and why.

The sixteen faces are keyed by keryx voice ids: all fourteen voices in keryx's
rotation pool, `af_nicole` and `bf_alice` (Techne's). Ten portraits come from
kourai-khryseai and six (Chronos, Argos, Hermes, Elpis, Hesychia, Athena) were
painted for this app. Portraits are drawn to one canon: the gods who run the
forge (Hephaestus, Athena) are drawn in flesh, the golden maidens Hephaestus
forged (Techne, Metis, Mneme, Kallos, Dokimasia, Aidos) in gold or metal, and
the visitors (Hermes, Chronos, Argos, Elpis, Hesychia, Aletheia, Cupid, Puck) as
themselves. `docs/characters/portrait-briefs.md` holds a paste-ready kit for
each painted character.

On a Comfortable card the character stands at the left, over the card's top edge, lit from behind in their
colour, which fades out before the words. The whole base of the card is its state: amber when it needs you, red
on an error, a quiet tint otherwise, with the state and its time at the left and **Open terminal** at the right.
The base cuts the figure in a straight line. Beside the figure
sit the name in classical capitals (Cinzel, bundled under the
SIL Open Font License) in the character's colour, the task at the same size on up to four lines, where it works, and the
last message. The orchestrator's card also shows its epithet ("Master of the Forge"); a worker's is in the
whole session, one click away. Tests check that every name, and the ink on each state's colour, keeps 4.5:1 on every
palette, and measure the words on nine kinds of card against the pixels under them, dark and light. A resting card is slim: a
half-figure in a short band, dimmed and grey when it is quiet or ended. On a figure the crew ring would
cross the face, so its arcs ride a small plinth beside the name instead (a slim card leaves them out), the
same thick and thin arcs in the same order, and the speaking waves rise behind
the head. A medallion keeps its round portrait and ring. A new
card's figure steps in and its light rises, once, unless the system asks for
reduced motion, and a line ("NAME has arrived!", on the smallest cards the name alone) announces it once. Compact keeps the round portrait and its ring; the
orchestrator's figure has the row of arcs at its foot there, and the waves behind his head.

A character with an idle loop (Hephaestus, and Athena, the orchestrator's other
face) breathes in their figure's place: a muted cut-out video of 2.6 s (his) or
3.2 s (hers), VP9 with alpha, that rises over the card's top edge and leans past
its left border (his forge's smoke and embers drift up over the band and the wall;
her threads shimmer between her floating plans) and returns to its first frame. It plays only
while the card is on screen, the wall is shown and not minimized, and the card
is not dimmed (the orchestrator's never is); otherwise it holds its first frame, as it does under reduced
motion or with **Animated characters** off, where it never loads. A slim (done or dim) card and a wall under 500 px
(one column) keep the still figure, but a phone in Comfortable plays the loop. Safari draws no VP9 alpha,
so an iPhone, an iPad or a Mac gets its own copy, HEVC with alpha; an engine that draws neither shows the first frame. A loop
is four files beside the character's faces (`-idle.webm` at twice the
figure's size, `-idle-1x.webm` at its size for a 1x display, `-idle.mp4` for Safari, and `-idle.webp`,
its first frame), rebuilt with the portrait's `-idle-full` copies by
`scripts/idle/build.sh NAME TAKE` from the take and the character's
`scripts/idle/NAME/character.toml` (its backdrop grey, the loop's frames in the take,
its crop and any embers; it keys the backdrop once for the whole loop and runs
`scripts/idle/check_backdrop.py`, which CI runs too; `scripts/idle/hevc.py` makes Safari's copy and needs an ffmpeg
whose x265 has alpha, named by `IDLE_HEVC_FFMPEG`), and an `"idle": [x, y]` in its theme entry, where its head sits in the loop's
frame, for the speaking waves.

Click a character's figure (in Compact, their face), or press Enter or Space
on it, to open their portrait large, with their name, epithet and voice.
Escape, Close or a click outside closes it, and focus goes back to the figure,
or to the wall if the card has left.

The portraits are files in `src/fleet/faces`, each with its licence in
`LICENSES.json`. The fourteen workers stand on one shared canvas at one scale: their
pictures, prompts and marks are in `assets/portraits/workers/`, and
`uv run scripts/cut_workers.py` cuts them and refuses one whose face is off the
shared lines or whose body stops short of the bottom edge (CI runs its check).
`scripts/cut-portraits.py` cuts the two orchestrators, Hephaestus from
kourai-khryseai and Athena from `assets/portraits/`. Each character has a round
face at 96 and 192 px, a half-figure (`-figure.webp`) and the whole portrait
(`-full.webp`). Athena's figure is cut from its painted backdrop by
`scripts/cutout-portraits.py`, run once; its output is committed. The medallion is
an SVG drawn in `src/fleet/medallion.js`. The overlay loads no library and
fetches nothing.

### Voices

**Who speaks** in Settings says who speaks through keryx: **Orchestrator only** (the
default), **Everyone** or **Off**. It is kept in `prefs.json` (`"voices"`), and
a change runs `fleet voices` at once, which sets keryx itself, so it reaches
running sessions too, including ones started before it: Orchestrator only
sets keryx's `speak_only` to `orchestrator.session` (keryx 0.12.0 or later), so
only the orchestrator's session speaks and every other session's hook stops
before keryx's daemon; Everyone lets every session speak; Off runs `keryx off`,
which stops its daemon and frees the GPU. The resume service applies a changed
mode within a pass (`fleet voices --if-changed`), so a `keryx off` of your own
between changes stays, and `fleet doctor` warns while the saved mode is not
applied, naming why (a keryx without `speak_only` on either account, or what
keryx said when it stayed off). `fleet voices` asks keryx (`keryx status`) what
it holds before a change and after it, so a mode counts as applied only once
keryx says so. A `config.json` keryx cannot read (bad JSON, a setting of the
wrong type) turns speech off since keryx 0.14.0: turning voices on starts a new
one, with the old one kept beside it, or says which setting to fix.
The row shows what keryx does, not only what was saved: each time Settings
opens or its window comes back to the front, it reads keryx's own `config.json`
by keryx's rules, found through `keryx-paths.json`, which `fleet voices`
keeps in the data folder, and selects the mode that config matches. A line under
the row always says what keryx does, and names the saved mode when it differs
(`keryx now: Off; saved: Orchestrator only` after a `/keryx off`). A state no
mode matches (a bare `keryx speak-only` for other sessions, a config this side
could not open) selects nothing; one keryx cannot read is Off, and the line says
why; no config file is keryx's defaults, Everyone. A choice made while a slow read is on its way wins over it.
A choice shows as saved, with keryx being set, until `fleet voices` ends; then the row shows what keryx does. An Off that failed or was
cut short selects nothing: the line says why keryx may still speak. With no keryx installed it says that.
A choice saves through `fleet
voices`. Sessions are started with no `KERYX_ENABLED`: `false` there keeps a
session silent whatever keryx's own setting is; a worker launched before 11-02 still carries `KERYX_ENABLED=false`
until its next launch.

### Character themes

The cast wears one of three themes, all full and equal, chosen as **Character
set** in Settings, which shows three faces of each.
The choice is kept in `prefs.json` (`"theme"`) and applies at once, without a
restart: every card's name, epithet, face and colour (Comfortable and
Compact), the strip beside the gauge, an open portrait, the Ledger's
names, the Queue's keeper, the empty wall's keeper and the phone
wall. The wall names the theme on `<html data-theme="...">`, as a CSS
colour theme does; each card's colour is its own `--accent`.

- **Kourai** (the default): the kourai portraits above.
- **Professions**: plain roles a newcomer reads at once (Foreman, Engineer,
  Architect, Inspector, Reviewer, Archivist, Researcher, Librarian, and so
  on), each a role glyph on a disc in its colour, with a line of what they
  do ("Writes the Code").
- **DiceBear**: the Lorelei avatars klepsydra wore before the portraits, as a
  cast of their own (Max, "Runs the Show"; Ivy, "Ships the Code"; Luna,
  "Keeps the Peace").

Each theme is one data file, `src/fleet/themes/<id>.json`, shaped like the
others and keyed by the same keryx voice ids; a page loads Kourai's with
itself and another the first time it is worn, so a face key is one character in
every theme and no session changes face key with the theme. A test holds every
theme to every key. Only Kourai has
half-figures and idle loops, so in the other two a card keeps its round face on the band
and the portrait button opens the session. The empty wall's keeper
is each theme's `af_nicole` (Hesychia, the Librarian, Luna). Picking with
the arrow keys wears each theme at once and saves only where the picker
rests.

Each theme has its own colour per voice; Kourai keeps kourai's canon, but for
Aletheia's green. The
Professions and DiceBear colours are 15 OKLCH hues 24 degrees apart over
three lightness steps (0.66, 0.78, 0.90), so neighbours differ in lightness
as well as hue, which a colour-blind eye still sees; the orchestrator's second
face has one more of its own. Tests hold each colour
to 3:1 or more on the card, the plinth and the button at rest and on hover
(WCAG 2.2, 1.4.11), each name, task and epithet on the band to 4.5:1 under
every light (1.4.3), every pair apart in OKLab by 0.08 or more, and by
0.015 or more as seen with protanopia, deuteranopia or tritanopia (Machado,
Oliveira and Fernandes 2009); the closest is DiceBear's 0.016 under
deuteranopia. Kourai's canon colours are kept as they are, though the theme's
nearest pair is 0.035 (under the 0.08 bar) and 0.014 under tritanopia (under the
0.015 bar). The tests hold Professions and DiceBear to these bars, and
of Kourai only Aletheia's green, to 0.07 and 0.015. A colour never
carries a character alone: the name and face do (1.4.1).

The tmux windows take the theme's colours too. The overlay writes the theme
worn to `<app data dir>/cast.json` at start and on every switch; the fleet
hook reads it before `~/.claude/klepsydra-cast.json`, and a session's window
takes the new colour at its next hook event.

The Professions and DiceBear faces are WebP files rendered once by
`scripts/render-themes.sh` and committed, each with its `LICENSES.json`
entry; the app calls no avatar service. The script installs
`lucide-static@1.55.0`, `@dicebear/core@9.4.3` and `@dicebear/lorelei@9.4.3`,
and everything they pull in, from the lockfile in `scripts/render-themes/`.

Credits: the Professions glyphs are from [Lucide](https://lucide.dev)
(ISC licence, Copyright (c) Lucide Icons and Contributors), except the
Guide's compass, the Researcher's magnifier and the Timekeeper's clock,
which Lucide derives from [Feather](https://feathericons.com) (MIT licence,
Copyright (c) 2013-present Cole Bemis). The wall header draws
Lucide's `users`, `waves`, `expand`, `book-open`, `ellipsis` and `gift` glyphs (ISC) from the same
`lucide-static@1.55.0`, and GitHub's mark from [Simple Icons](https://simpleicons.org) (CC0 1.0), the one the cards have. Both licences ship beside the faces
in `src/fleet/faces/professions/LICENSE-lucide.txt`. The DiceBear
faces are [DiceBear](https://www.dicebear.com)'s Lorelei style, a remix of
[Lorelei](https://www.dicebear.com/styles/lorelei/) by Lisa Wischofsky,
released under CC0 1.0 (no attribution required; credited here anyway);
the DiceBear library is MIT. Licences per style:
[dicebear.com/licenses](https://www.dicebear.com/licenses/).

The fleet hook writes `<app data dir>/fleet/<session>.json`: the state, where
the session works, the start of your last prompt and of the last reply (600
characters, and one more where it goes on), how many turns have ended, and the error text of a failed turn. It
records no tool input beyond the tool's name and an edited file's path. The status line adds
`<session>.beat`, the session's name, at most once per 10 seconds. At a
session start, at most once an hour, the hook deletes a session's file when
its Claude Code process is gone and its newest time field (including
`written_at`) is more than a day old, along with the session's beat file. A
session with a fresh heartbeat survives, whatever its file says. A
beat file with no session file, and leftover temp files, go when their own
modification time is more than a day old.

To read the sessions the overlay starts no process and asks WSL for nothing: it
watches the folder and looks at it every 5 seconds, opening only the files that changed. A file it
cannot read is skipped and logged once to the [log](#logs), and the rest of the fleet still shows.

### Ping

With **Ping** on in Settings, klepsydra plays a short chime when a
session needs you or finishes its turn: two notes at one pitch when it needs
you (a prompt, a question or an error), two rising notes when a turn ends.
Ping is off until you turn it on, and turning it on plays the needs-you chime once.
Several sessions changing together make one chime, needs-you first. Within 2
seconds of a chime only a needs-you after a done plays, so a burst makes one
sound and a prompt still gets its own. A chime answers a hook event, as the
hook wrote it: nothing plays for what was already on the strip when
klepsydra started, a session coming back from silence, or a resume. Done
plays at each Stop, so a turn that another Stop hook sends back to work
chimes at each of its Stops.

The chime stays silent while Do Not Disturb or a Focus session is on, or
while a full-screen app, a game or presentation mode is in front. Windows
reports Do Not Disturb only through an undocumented setting, so if klepsydra
cannot read it, the chime plays. Ping is Windows only; on Linux
Settings has no Ping row.

The chimes are built by `scripts/make-sounds.mjs`, which writes
`src-tauri/sounds/`; the tests fail if the files and the script disagree.

### Fleet on your phone

<!-- budget: 560 words -->
With **Phone wall** on in Settings, klepsydra serves a read-only copy
of the wall on `127.0.0.1:8318`, and Tailscale Serve carries it to your phone
over your tailnet. Off (the default), nothing listens.

1. Turn on **Phone wall** in klepsydra's Settings. It stays on across
   restarts; if another program holds the port, the row says so and
   the wall starts once you turn it off and on.
2. Install Tailscale on the PC and on the iPhone, signed in to the same
   tailnet.
3. In the Tailscale admin console, under DNS, enable **HTTPS certificates**
   (MagicDNS too, if it is off).
4. On the PC, in a terminal: `tailscale serve --bg 8318`. To stop serving:
   `tailscale serve --https=443 off`.
5. On the iPhone, open `https://<device>.<tailnet>.ts.net` in Safari, then
   Share, **Add to Home Screen**. It opens as an app from then on.

Never use `tailscale funnel` for this: Funnel puts the wall on the open
internet. The server refuses any request Funnel forwards, and any request
whose Host is not loopback or a `*.ts.net` name.

On the phone the wall is one column of cards, the orchestrator's first
and then needs-you. It opens in Comfortable: each character's whole figure stands down the left of
their card, every worker's at one size, the orchestrator's larger. His moves, in Chrome
and in Safari. The cards sit under a one-row header that stays at the top; on its side the cards stand in
two columns where they fit and the header scrolls away. It updates as the desktop's does, over one
event stream.

The header has the counts, the most urgent first, and one button. While CI and the fleet are well
the button is a check mark; when something needs a look it says what, as in **CI 1 red** or
**Fleet 2 warnings**, with **+1** when both do. It opens a sheet with the red runs, the checks that
fail or warn, open issues and PRs per repo with each one's change over a day, and What's new. Close
it with its button, a tap outside, Escape or a pull down. A card's title is the heading of the
last brief its session was given, else the session's name.

The gear beside the tabs opens this phone's own **Settings**: Palette, Density (Comfortable or
Compact), Character set and Animated characters, with the desktop's names and choices. The sheet is
low, so each change shows on the cards above it. All but Density start as the PC's, and **Same as
PC** gives any row back. The choices stay in that phone's browser; the page tells the PC nothing.

Nothing on it acts on a session: every session action and the
ledger stay on the desktop, though a wrap-up's answers and readiness count
show. Touch has no hover, so a Compact card that cuts text short shows **Full text**,
which unfolds it in place and asks the server nothing; a Comfortable card on a phone has no such button, as a tap opens the whole session. A card's play button
plays its latest spoken reply on the phone. A session with Remote Control on
(`/remote-control` in its terminal) shows **Open in Claude**, on its card and
in the view a tap on the card opens, which opens that session on claude.ai or in the Claude app. The link appears at
the session's next hook event after Remote Control connects, survives
`/clear`, and goes when it disconnects or the session ends. When the stream
drops, the wall says the cards may be out of date until it reconnects, and
keeps trying while klepsydra restarts.

The usage of the account in use opens the page (the orchestrator's, or the one read last): a ring
per window with its percent, time to reset and label (`57% 8m Personal · session`). A tap opens every
account's, except a session whose week is spent, which waits for the week to reset. A reading over
3 hours old is faded, with a clock mark and its age. They are drawn by
the gauge's own code from the same readings, read every 5 seconds. They
scroll away under the header, and say so while no reading exists. The wall
stays dark when the phone is in light mode.
[Watch the header and its two sheets for 13 seconds](assets/phone-header.mp4).

<p align="center">
  <img src="assets/phone-wall.png" alt="The phone wall at iPhone width: a one-row header with the counts (3 blocked, 1 error, 8 working) and a red button, CI 1 red +1, then rings for the Personal account's session and week, then the orchestrator's card and a needs-you card in Comfortable, the orchestrator with his words over his picture, the other with its figure down the left side, each with its task, repo and branch and what it asks, then the tabs, Agents and Timeline, with a gear for this phone's Settings" width="300">
</p>

The server answers only GET and HEAD, serves only the wall's own files, its
snapshot at `/fleet.json`, the stream at `/events`, the day at `/day.json`,
What's new at `/whatsnew.json`, the game's boards and hints under `/pour/`, and the reply clips and the whole latest message (at `/message/<id>`) of the cards it shows. It sends each session without its tmux pane, process or full
folder path, and each usage reading with only its label, times and session,
week and spend windows, its account as `a1`, `a2`. Card previews (prompts
and replies), each card's whole latest message (up to 8,000 characters), the spoken replies, errors and the cost estimate are visible to any tailnet device your Tailscale ACLs
let reach this PC. The page's service worker keeps only the page and its
files, never the fleet or a clip.

The Home Screen icons are drawn by `scripts/make-phone-icons.py` from the
mark in `src-tauri/icons/`.

### The ledger

<p align="center">
  <img src="assets/ledger.png" alt="The Ledger docked beside the wall, its title, one plain line and Close at the top: totals for today (tokens, input, output, cache, lines, commits, pull requests, active time), tokens by character as bars, and the start of tokens by model" width="420">
</p>

With the `env` block above, every Claude Code session sends its
OpenTelemetry metrics and events to klepsydra, which counts them per session:
tokens by type, lines added and removed, commits and pull requests, active
time (yours and the CLI's), edit accepts and rejects, tool results and
failures, API errors and refusals, and the tool calls a hook or a permission
rule turned down. Each of those turn-downs is also logged with its time,
session, tool and source. Rejections you make yourself are counted
separately.

- **Local only.** The receiver listens on `127.0.0.1:4318` and nowhere else.
  Under WSL with mirrored networking, WSL's `127.0.0.1` is the Windows host,
  so sessions in WSL reach the Windows overlay. Nothing leaves the machine.
  It answers only requests addressed to `127.0.0.1:4318` or `localhost:4318`
  that carry no `Origin` header, so a web page cannot post to it by
  rebinding a domain name to `127.0.0.1`. Claude Code's exporter sends no
  `Origin`.
- **Content stays redacted.** Claude Code replaces prompt and response text
  with `<REDACTED>` unless `OTEL_LOG_USER_PROMPTS` is set, and sends no tool
  arguments unless `OTEL_LOG_TOOL_DETAILS` is set. The exports still carry
  your account email and organization ID as attributes; klepsydra does not
  store them.
- **Cost is an estimate.** Claude Code's `cost.usage` is its local list-price
  estimate: it works the figure out on your machine from token counts at
  standard list rates, so it can differ from your bill. On a Pro or Max plan
  it is not money spent. The ledger stores it as `cost_usd_estimate_micros`,
  and the Console usage page or claude.ai usage settings are the billing
  record ([Claude Code costs](https://code.claude.com/docs/en/costs)).
- **Tokens by model.** Each day file keeps, per session, the four token types
  and the cost estimate for every `model` the session used (`models`), at most
  16 per session; the rest are added under `(other)`. The drawer's "Tokens by
  model" table sums them over the sessions it shows.
- **Where it is kept.** One file per local calendar day in `ledger/` under
  the app data dir, such as `ledger/2026-10-20.json`, written whole each time.
  Files more than 30 local days old are deleted. `ledger/state.json` holds each session's running
  totals and what stops a retried export from counting twice. An unreadable
  `state.json` is set aside as `state.json.bad`, new baselines start, and the
  time before is recorded as a gap. A session already in a day file only sets
  its baseline with its next cumulative export, so its running total does not
  count twice. Its new series (a resumed process, a new model) also count only
  from their next export, so that session can read low; it reads partial.
- **When the overlay is off.** Claude Code's exports fail quietly and the
  session carries on; that stretch is not counted. If something else holds
  port 4318, klepsydra logs it to the [log](#logs) and exposes it in the fleet
  view as `receiver`, and the drawer shows it. It runs without
  the ledger and tries the port again every 30 seconds.
- **Partial sessions.** While the receiver listens, the overlay stamps
  `ledger/alive` with the time every 60 seconds. When the receiver next starts
  listening, the time since the last stamp (everything before it, on the first
  run ever) is recorded as a gap in `ledger/state.json` (at most 64, kept 30
  days). A session that was alive during a gap wears a dashed "partial" mark
  on its receipt: some of its telemetry was not received because klepsydra was
  not running for part of it. A session whose running total moved on in a
  cumulative export received after the gap ended, with the setting above, was
  restored and wears no mark; a retried export from before the gap does not
  count. The mark says nothing about a session that was merely idle. It also
  misses one case: a session resumed in a new process (the same session id)
  after its earlier process ended while klepsydra was closed. The new process
  restores only its own total, so the earlier process's last tokens are lost
  and the session does not read partial.
- **Checking the ledger against the transcripts.** `ledger-verify` sets a
  day's ledger against the usage Claude Code writes to its own transcripts
  (`~/.claude*/projects/*/<session>.jsonl` and `<session>/subagents/*.jsonl`;
  the largest `message.usage` per message id, counted on the local day of its
  timestamp). It prints, per session, the ledger and transcript counts of each
  token type with the percent difference, and exits 1 when a session the
  ledger has is more than 2% lower on `cache_read` or `cache_creation`, which
  means exports were lost ("lost exports", reason "ledger lower"). A session
  with transcript usage and no ledger entry whose every message lies within
  two minutes of a gap in `state.json` lost every export: it is listed under
  "lost exports" with the reason "receiver down" and also exits 1. One with
  no ledger entry and a message outside every gap never exported, as when it
  started without the telemetry settings; it is listed under "sent no
  telemetry (started without the telemetry settings)" and does not set the
  exit code. The last line gives
  both counts, and an unreadable `state.json` exits 2. A ledger that is
  higher is expected (it also sees calls that never reach a transcript, such
  as side calls on smaller models) and is only reported. Restored tokens count
  on the day they arrive, so after a gap that crosses midnight the earlier day
  can read low, and exit 1, with nothing lost. From WSL:

  ```bash
  cd src-tauri && cargo run -q -p klepsydra-fleet --bin ledger-verify -- \
    --ledger /mnt/c/Users/$USER/AppData/Local/dev.ajsoftworks.klepsydra/ledger \
    --day 2026-10-21
  ```

  `--projects DIR` (repeatable) replaces the default of every
  `~/.claude*/projects`, and `--tz ZONE` the machine's time zone. It runs on a
  recorded fixture in `cargo test -p klepsydra-fleet`.

On the wall, each card with something to count has a receipt line, such as
`+312 −40 lines · 2 commits · 1 PR · 1.2M tokens (86% cached)`, which is
hidden while everything is zero; a compact card shows its three most telling
parts. A chip such as "3 refused" counts the tool calls a hook or a
permission rule turned down in that session, and opens the drawer for it. The
**Ledger** button in the header opens the drawer for every session: today's
totals, tokens per character (one row a character, by each session's face,
which the day file keeps so its tokens stay with it after its card is gone;
sessions with no character are one "Other sessions" row, whose tooltip counts
them), tokens by skill, plugin and MCP server, the
tokens by model, the list of refused tool calls (each named by the same
character), API errors and refusals, and
one dim line with the cost as Claude Code's local list-price estimate. Every chart has a table beside it. Claude
Code redacts third-party plugin and skill names, and MCP servers you
configured, so the drawer labels those "third-party" and "custom". The
drawer is local and reads only today's file.

A chip opens the drawer on that card's session, a chip pressed while it is
open turns it to that session, and Close or Esc gives focus back to the chip,
while the **Ledger** button that shuts it keeps the focus. While it is open,
new snapshots from the fleet make it read the ledger again, at most once every
5 seconds.

### Side panels

**Needs you** (in Amber Door), the **Ledger**, **Open work** and **What's new**
open from the right edge in one shared drawer (`src/fleet/sidepanel.js` and
`sidepanel.css`), so all of them behave alike:

| | At 1200 px wide and more | Narrower |
|---|---|---|
| Opens | beside the page, which makes room | over the page, which is dimmed |
| Shuts | **×**, Esc or its button in the bar | the same, or a click outside it |
| Its width | drag the edge: one width for all | 600 px at most |
| After a restart | as you left it | shut, the choice kept |

- **One at a time.** Opening one shuts the other. None of them changes the
  view behind it or moves the bar's buttons.
- **The tab.** Shut in a wide window, Needs you and the Ledger leave a small
  tab at the middle of the right edge, which opens them again. Open work and
  What's new open from their icons alone.
- **The edge.** Drag it, or focus it and use the arrow keys (Home and End for
  the narrowest and widest); a double-click goes back to 480 px. Drag it right
  past half the narrowest width (160 px from the window's edge) and the drawer
  shuts; drag it left to within 350 px of the window's left edge (half the
  700 px it leaves the cards) and it fills the window. Either snap shows while
  you hold the drag, and dragging back over the line undoes it, as VS Code's
  panels and macOS split views do.
- **Full screen.** Point at the edge, or Tab to it, and a small button appears
  that fills the window without a drag. Esc, the same button, or a drag of the
  edge back to the right returns it to where it was.
- **Esc beside the page.** It shuts a drawer the focus is in. Pressed in the page it
  leaves the drawer open, except Needs you, which is also one of the wall's views.
- **From the keyboard.** On the focused edge, Enter shuts the drawer and moves
  focus to its tab, where Enter or Space opens it again. Home at the
  narrowest width shuts it, End at the widest fills the window. In full,
  Enter docks it at its width, Home at the narrowest, and the Right arrow or
  Page Down at the widest.
- **Text size.** One size for all of them, 75% to 200%: **Side panel text** in
  [Settings](#settings), or Ctrl+= and Ctrl+- while one is open, Ctrl+0 for
  100%, and Ctrl with the mouse wheel over it. The cards never change.

On a phone-width window Needs you is a page of its own, with the tabs at the
bottom.

### Needs you and Agents

The wall has two rooms. **Needs you** is what waits on you: sessions blocked
on a question, then your own to-do file. **Agents** is what the fleet is
doing: the session cards, with the queue file folded below them. In the
header, **Needs you · N** (amber while N is above zero, neutral at zero) opens
and shuts its room, or its drawer in Amber Door; beside it a view switch of
two icons picks **Agents** (people) or **Timeline** (waves), the shown one
filled, each named on hover and on keyboard focus. The tally already counts
who is working, so the switch carries no number. Press **N** to open or shut
Needs you, **A** for Agents, **T** for the Timeline; **Esc** shuts Needs you, back to
the view it was opened from, then leaves the Timeline. There **A** moves the
streams, so there the Agents button names **Esc**, or **T** while Esc has
something nearer to shut. On a phone-width window they become tabs at the
bottom.

**Every shortcut.** Press **?** on the wall or in Settings for the whole list,
the keys of the view you are in first. In a text field, Settings' search too,
it types, and it rests while a menu, a dialog or a drawer over the page is open
(Needs you excepted). **Esc**, **?** again or a press outside
shuts it. A button names a key only while that key does what a click on it
does; both read one list, `src/fleet/keys.js`. The phone wall has no such list.

| Room | Shows | From |
|---|---|---|
| **Needs you** | blocked sessions first, then the file's sections in order (Today, Coming up, When convenient) | the fleet snapshot and `needs-you.md` beside the queue file |
| **Agents** | the cards in status lanes, then the queue file, its Running now section open | the fleet snapshot and `claude-queue.md` on your Desktop |

N counts the open asks (top-level 📋 items; done ✅ items and nested steps
never count) plus the blocked sessions. The pill, the phone tab, the room's
subtitle and its list all come from one reading of the file, so they always
agree. The tally above the cards says **blocked** for sessions waiting on an
answer.

**Working the list.** **J** and **K** move, **O** opens the item's first link
(so does **Enter**, but in Amber Door that shows or hides the details), **C**
copies it, **E** marks it done, and **U** undoes the
last Done while its toast shows. A blocked session's row has **Answer**,
which brings up its terminal as the card's **Open terminal** does, and
**Show card**. A due chip shows an item's deadline, amber when due today: the
date in its bold title, such as "Thu 11-26", or one after "due", "deadline",
"by", "before" or "no later than", or before "due" or "deadline" in the same
clause. A past one must stand closer to the word, so that history is not called
late. An item with no bold title may open with its date. Any other date is
history and gets no chip, nor does one in a link or code. When nothing is due
today and no session is blocked, a line names the next dated item. On a phone,
swipe an item right to mark it done.

**Done writes the file.** The app removes the item's exact lines, nested
steps included, and replaces the file atomically. It reads the file again
just before the rename, so an agent's edit made in between is kept and the
Done is applied to the new text. An item that changed since the wall read it
is left alone, and the toast says so. Undo puts back only those lines, after
the line that stood above them. Links open in your browser only when they are
https and written in the file. The phone wall only reads, so it lists blocked
sessions and points to the app for the to-do file.

**Three layouts.** Settings (the gear) has **Needs you layout**, kept in
`prefs.json`:

| Layout | Needs you | Agents |
|---|---|---|
| **Two rooms** (default) | a full-page list, every row with its detail and links | lanes Blocked, Errors, Working, Finished, Idle |
| **Inbox and Floor** | one line a row; the focused row opens to its detail | lanes Working, Needs you, Errors, Finished, Idle; a blocked card links to its row |
| **Amber Door** | a [side panel](#side-panels) that opens beside Agents or Timeline, stays as you switch between them, and docks from full screen when you pick a view; each title in full, its due chip and Done on the title's first line (above it in a narrow panel), and a title that opens its row's detail and links in place | the wall as it is, reflowing into the space left |

When a session blocks or finishes while you are in Needs you, a toast names
it, and **Enter** shows its card; one that finishes with its card in sight gets none. The view never switches itself, except in
Amber Door, which opens its panel on a newly blocked session once, and never
while you are typing, a dialog is open, you are dragging a panel's edge, or the Timeline's
streams are showing now with no panel over them, where the amber pool rises with **Answer** instead.

**Which files.** Pick other files under **Files** in Settings, or let a session own one: an orchestrator that
keeps the queue runs

```bash
bash ~/.claude/klepsydra-fleet.sh queue set ~/fleet/queue.md --by "Hermes (orchestrator)"
```

and the queue file names who keeps it ("Kept by Hermes (orchestrator)"). A name
that ends in "(orchestrator)" follows the role: once a session holds it, the line
names that session, so a handover needs no second `queue set`.
`queue show` prints the current choice and `queue clear` goes back to the
default. Both write `queue.json` in klepsydra's data folder, the newest choice
wins, and it applies within five seconds. `--by` takes a name of 1 to 80
characters. Without `--by`, from a session with a face, the hook
names the keeper itself in the theme worn. `needs set`, `needs show` and
`needs clear` do the same for the Needs you file, in `needs.json`; without
one, it is `needs-you.md` in the queue file's folder. A Needs you file that is
the queue file itself is refused, naming the two commands that fix it.

- **Live.** klepsydra watches each file's folder and re-reads it a quarter
  second after a burst of writes ends. Every five seconds it also looks at the
  file's time and length, and reads it if they changed. A file
  inside WSL (`\\wsl.localhost\...`) sends Windows no change notices, so its
  edits show at the next of those looks.
- **Text only.** Both files are parsed with a pinned copy of markdown-it and
  built into the page as text. Raw HTML shows as text, and only `https:`,
  `http:` and `mailto:` links are offered (to open or copy); any other link is
  plain text.
- **One line when it cannot.** A folder, link or pipe at the path, a file
  over 256 KB, or one that is not UTF-8 text is not read, and the room says
  which. A path with no file yet is an empty list, not an error.

### Timeline: the water clock

<p align="center">
  <img src="assets/today.png" alt="The Timeline at 1920 px: the fleet's last 24 hours as rivers flowing left to right into now, one per agent, each with the agent's face at the left and its name above the water. The heavy test lock is a slim canal across the top, the orchestrator's river is under it and the headless runs are at the bottom. An amber pool over the rivers says who is asking you and for how long; small tags at the right edge mark an ask, an error or a long queue" width="900">
</p>

The **Timeline** (the waves in the view switch, or **T**) shows the fleet's last 24 hours as a
water clock: one river per agent, flowing left to right into now, with the
heavy test lock as a sluice across the top. A river runs wider and faster
with more turns, slows during a long tool call, lies still while idle, pools
amber while it asks you something and dams while it queues for the lock (an
ask stays one pool, whatever its background runs queue for meanwhile). The lock's
card (hover or focus its row) says how many of its slots are in use and how many runs wait, or "No run
logged": it cannot see a plain `flock`, so it never says free. While an
older `fleet/heavy.sh`, which logs a run only once it ends, wrote in the last 24
hours (a worktree not yet rebased), it says "1 or more in use" or "Unknown".
Commits, PRs opened and merged, and red CI runs sit on the rivers; headless
and delegated runs share one river at the bottom, which unfolds into lanes. Point
at a run, or click the river, for each run's name, engine and result.

The streams take the window. Each one shows a face, a name above its water and, only when
there is something to say, a small tag at the now edge: an ask, an API error, a queue over
30 minutes, or a gap in the lock's record. Hover a stream or reach it with **Tab** for its card: the
task, the state and for how long (**Esc** shuts it). A finished stream is thin, and the lock's canal rises only
while runs queue; its card also draws the day's queue behind the streams.

When someone asks, an amber pool appears over the streams with that agent's
portrait, how long it has waited and an **Answer** button that opens its terminal
(in the app; the phone shows its river). It goes when nobody waits.

**Details** opens the rest under the streams, and stays as you left it: time lost to the lock, to long
tool calls and to waiting on you, what shipped, **Gone still** (the agents on the wall
quiet for an hour or more), the button that unfolds the headless runs, and what each shape means. The bar's
[size icons](#density) size the streams too. *Compact* is one line a stream: the face and the name, and for a live one
the task and how it is. A finished one says its task and how it ended ("PR merged 2 h ago") while the pointer or the keyboard is on
its row (**Esc** puts it away) or once you tap it. Its bar is one row of 32 px, as high as Windows' own title bar, with every
option of the larger one: "working" is its number alone, as every count is where they do not all fit (its tooltip has the word, but in the narrowest bar), and in a window too narrow for the rest, Split, Ledger, the sizes, What's new and at last the range and **Details** go under **More**. Only an evening's wrap-up can take more rows.
Compact is never stretched: 56 px for the orchestrator, 40 for a
live stream and 24 for a finished one, so eight streams take a third of the height they have in Comfortable, and the
room left stays at the foot. What the line has no room for (each ask, each long tool call, who handed over) is in the
stream's card, under the pointer, on **Tab** or with a tap, and in the panel of a stream you pin. *Comfortable* has taller
streams, with the task beside each live name and its state and time at the now edge. There a live stream's row is as high as its
water and no higher: all of them stand by one scale, the room of a tall window makes the water larger up to a point, and what is left stays at the foot.
A long ask, a queue or a short spike rises towards the edges of its row and never makes it taller. *Auto* is comfortable while every
stream has room that way, and compact before they would scroll; past that the streams scroll under the hours and the lock.
The bar leaves out a count of none, the idle count and a chip that is all well while the Timeline shows.

On the [phone wall](#fleet-on-your-phone) the streams are the same (in *Compact* a finished one keeps its words there, with no pointer to ask for them), under the range and **Details**, in one page
that scrolls. Every agent's row is at least 44 px tall, for a finger. On its side the phone shows an ask beside the range. Tap a stream for its sheet: the task, the state, how the
day was spent and, tapped on the past, a button that replays that moment. The streams wear the
Density chosen on that phone.

**Ctrl** + wheel, a touchpad pinch or **W** / **S** zoom (a plain wheel
scrolls the page), drag or **A** / **D** pan, a click pins a river,
**0** shows the whole day. At whole-day zoom, spans shorter than a few minutes
fold into 5-minute strata (an ask always shows). A click on the hours, or
`?at=HH:MM` in a browser, replays the day as it stood then. With reduced
motion the water is drawn still. Otherwise it flows at up to 30 frames a second.

The day comes from the hook's day log (`history/` in the app data dir, see
the hook's section under Install). Before a session's first logged change,
its river shows the card's own state since that state began; agy's and
Copilot's runs on the heavy lock show without a name. Headless API jobs write
their own start, spend and end lines there (their config folder runs no hooks),
so each shows on the Headless runs row by name with its spend
([docs/headless.md](docs/headless.md#where-the-spend-shows)). A session the wall no
longer lists (10 minutes after it ends) shows in the headless lane without its
character (#678).

### What's new

The gift in the bar is **What's new**. After an update it gets a small dot, and
its tip says how many changes came in and who made them. It opens nothing by
itself. A click opens the [side drawer](#side-panels) with
one plain line per change since you last looked, newest first, each linking its
pull request; dependency updates share one line, and the days before, up to 30, are folded
below. Opening it counts as looking, so the dot then goes until the next
update. An update that lands while it is open joins the list. For no dot at all, turn off **What's new** in Settings;
**Past updates** there goes back to the wall and opens the list. The phone wall shows the same list, behind a dot on its status button,
and keeps its own note of what you have seen. [Watch it for 15 seconds](assets/whats-new.mp4).

<p align="center">
  <img src="assets/whats-new.png" alt="The What's new drawer beside the wall: Hephaestus beside the title and the line '17 changes came in since you last looked', then one line per change, each with the face of the worker who made it on a river running down the left" width="800">
</p>

klepsydra has two parts, the app and the fleet scripts, and they are updated
separately. A change is listed once every part it touches has it;
until then the drawer says how many wait for the next app build or
`fleet install`. [How it knows](docs/whats-new.md).

### The still pool

The small pool at the top left, in Agents and in the Timeline (beside the gear on the phone, and at the foot of the page where a narrow window's bar is full),
opens a box of quiet games, for a break while the agents work. The name at the top left changes the game.

| Game | What you do |
| --- | --- |
| **Pour** | Tap a jar, then the jar to pour into, until each holds one liquid. When your board can no longer be solved, a hint says so, and one button leads back to the newest spot from which it can. |
| **Escape** | Tap a stream and it runs out the way it points, if nothing is in its way. Free the gold one, the nymph Arethusa. On a Small board, rest on a stream to see its way out. |

After the first three boards every solve earns a medal. The bar counts your moves beside the medal you are still on; press it for
**Goals**, which shows what each one costs on this board. A hint counts as one move, and undo takes a move back.

| Medal | Moves over the fewest there can be |
| --- | --- |
| **Olympian** | none: nobody can do it in fewer |
| **Gold** | up to a tenth, at least 1 |
| **Silver** | up to a quarter, at least 2 |
| **Bronze** | any solve |

At the end **Try again** opens the same board from its start and keeps the solve you have, and **Show me** plays a shortest way.
The show never holds you up: every button works from its first moment, and a tap skips it. The menu can hide the medals and the count.

Undo and restart are free, and there is no clock. Every board can be solved. Each game begins with three short boards; once they are solved, boards come in three sizes, and there is one for each day. When an agent
needs you the game stops and keeps your board. Nothing of it loads until you open it,
and your boards and records stay in this browser.

In Pour, **Today** opens a calendar of the daily boards, back to January 1, 2026. Each day you solve adds to the month's
vessel, a Greek shape with its own use, and the last day fills it to the brim; **The year** shows all twelve ([what each one was for](docs/games/vessels.md)). Play any day in any order:
nothing counts the ones you leave out, and a day to come opens on its date. A solved day keeps your pours, so **See it again** and
**My pours** play them back, and **Play anew** keeps the better solve. Each solve is saved the moment it is made.

Sound is off until you turn it on in the menu. It plays wherever your system sends sound: connect or unplug a
speaker during a game, and the next sound follows. With no speaker the game goes on in silence, and on Windows the menu says so.
The log has one `box_sound` line for each change, with no device names.

## How often it refreshes

The status line is event-driven: Claude Code runs it as you work, and the hook
publishes whenever a render carries a new reading. `refreshInterval: 30` also
re-runs it every 30 seconds, idle or not. The usage reading ignores those
re-runs, since each repeats the session's last API response, but each writes
the session's heartbeat for the fleet strip, at most once per 10 seconds. The
overlay looks for changed files every 5 seconds (the phone wall's server too), and
the countdown ticks every 15 seconds off `resets_at`, so it stays right even
when nothing is publishing.

## Switching accounts

A running session moves to a new login at its next request, so its next reading
publishes under the new account. A re-render before then repeats the old
account's reading, which stays filed under the old account.

The account you switched away from keeps its rows, since they tell you whether
switching back would help. A window that has reset reads `0% used` with when it
reset. An account's rows go only after 30 days without a reading.

Rows are ordered by when each account last published, so the account you are
signed into now leads and the one you switched away from sits under it. The
tray icon follows the same order, and so tracks the account you are on, among those the meter shows; with all of
them hidden it is the plain grey bar.

## Restyling

Every visual token lives at the top of `src/style.css`: bar height (10px, read
from across a desk) and radius, the three ramp colours and their thresholds,
panel background, padding and width, fonts and sizes. Each size is multiplied
by the zoom set from the handle. `--ramp-mode` picks between `blend` (continuous
interpolation) and `bands` (flat colours that switch at thresholds). Edit,
rebuild, done.

The fleet strip's sizes and those of a chip's mark and pips sit in the same
block; the few tokens the compact layout changes are further down. The strip's badge colours are in
`src/fleet/badge.css`, where a test holds each to 3:1 contrast, and the card
wall's tokens open `src/fleet/wall.css` (surfaces and text in near-neutral warm
gray, with gold and bronze kept for accents and status), with a copy of the
ramp for the phone's gauges that a test holds equal to this one.

## When it does not know

A gauge showing a confident wrong number is worse than one admitting
ignorance, so every reading says how old it is once that matters:

| Condition | Shown |
|---|---|
| No file yet | `waiting for Claude Code`, panel dimmed |
| Reading older than 15 minutes | number kept, `updated 2 hr ago` after the countdown |
| The window's own reset time has passed | `0% used`, `Reset 2 hr ago` |
| Unreadable or malformed file | skipped; the account's other sessions still count |

Readings are per machine. Usage on another machine, or since a window reset,
shows up here only once a terminal on this machine makes a request.

`rate_limits` is absent before the first API response of a session and when no
window is active. The hook treats that as "nothing to say" and leaves the
previous file alone rather than overwriting it with blanks.

## CI watch

<!-- budget: 300 words -->
`fleet/ci_watch.py` watches GitHub Actions on every active repo in
`~/.claude/techne.toml`. It polls every 2 minutes with conditional requests,
so an unchanged answer is a 304 that costs no rate limit. A run counts when it
is on the repo's default branch or at the head of an open pull request. The
newest completed run per workflow and branch decides: `failure`, `timed_out`
or `startup_failure` is red, and a later green run clears it.

Each new red run gets one unattended, read-only triage by techne ci-audit's
report mode: the failing step, its cause and its file:line. The red is then
routed once it has its cause or has waited 30 minutes. A live fleet agent on
that PR's branch (itself, else through a subagent that worked there) gets it in its inbox; otherwise the orchestrator gets a line in
`ci/alerts.jsonl`. A run still red 30 minutes later gets one line under "Needs
you" in the file `FLEET_QUEUE` names. The watcher pushes, merges and re-runs
nothing.

It writes `ci.json` to the app data folder. The wall and the phone show it as
a **CI** button in the bar: hidden while every repo is green, `CI ok` with
Dependabot runs kept for the morning, red with a count when a run is red, and
`CI ?` after 15 minutes without a report. The button lists each red run with its
failing step, triaged cause and GitHub address (a link on the phone, a tooltip on
the desktop). The
app reads the file capped, cuts a longer text at its last word before 300 characters
(ending it in "…") and keeps a link
only when it is a GitHub Actions run, so a local path never reaches the phone.
The same watcher counts what is left to clear: the bar's GitHub mark opens **Open work**, a [side panel](#side-panels) with every
active repo's open issues and PRs, the biggest backlog first and a total under them, each number a link to that list
on GitHub, with what was opened, closed and merged in the last 24 hours beside it (docs/ci-watch.md). On the phone all of this is in one sheet ([Fleet on your phone](#fleet-on-your-phone)).

`make install-fleet` installs the watcher as the `fleet-ci-watch.service` user
unit, and `fleet cutover` starts it. It logs one JSON line per decision to
`log/ci.log`. Triage order, retries, the daily sweep and the inbox route are in
[docs/ci-watch.md](docs/ci-watch.md).

## Logs

<!-- budget: 340 words -->
The Rust shell and the pages (the gauge and the wall) write to one file,
`logs/klepsydra.log` in the app data dir: on Windows
`%LOCALAPPDATA%\dev.ajsoftworks.klepsydra\logs`, on Linux
`~/.local/share/dev.ajsoftworks.klepsydra/logs`, and under `KLEPSYDRA_DIR` when
that is set. Each line is one JSON object in the
[log schema the fleet's repos share](src-tauri/fleet/tests/fixtures/log/log_schema.json):
when, how bad, which module (`webview::<file>` for a page), `event` (a name that
stays when the message is reworded, `null` where none is given), the message,
the app's version with its commit, and `run_id`, one per start. The event's own
fields follow with their real types:

```json
{"ts":"2026-12-23T15:04:05.123Z","level":"ERROR","target":"klepsydra::launch","event":"klepsydra.jump.finished","message":"wsl jump: failed in 10.21 s: The operation timed out.","service":"klepsydra","version":"0.1.0+0123456789ab","run_id":"c41f7be20d95","outcome":"failure","duration_ms":10210.4,"session_id":"0b1e5b4e-6f0e-4bbd-9d3c-2a7a1c0f9e11","exit_code":-1,"error_code":"Wsl/Service/0x8007274c","reason":"error","error":"The operation timed out."}
```

- `jq 'select(.level == "ERROR")' klepsydra.log` lists the failures.
- A run starts with `process.start`, whose `last_run` says whether the run before
  it closed, and ends with `process.stop`. Both are written at any level.
- A value under a name that looks secret (`token`, `password`) reads `[masked]`,
  also inside a field that holds JSON. Messages are not searched.
- Past 1 MiB the file is renamed `klepsydra_<UTC time>.log`; the four newest are
  kept, so the logs stay under 5 MiB. While another program holds the file open
  without delete sharing, new lines wait in memory until the rename succeeds.
- A page failure that repeats is logged the 1st, 10th, 100th and 1000th time.
- A run from a terminal also prints each event as a plain line on stderr.

The level is info. Set `KLEPSYDRA_LOG` to `error`, `warn`, `info`, `debug` or
`trace` before starting the app to change it; in a page, debug lines also need
localStorage's `klepsydra.debug` set to `1`.

## Fleet engine

<!-- budget: 450 words -->
[The Forge](https://ajbarea.github.io/techne/forge/) shows how the fleet works with the techne plugins, step by step.

`fleet/` holds the scripts that run an orchestrated fleet of Claude Code
sessions in the `fleet` tmux session: they start agents, resume them after a
usage limit, and check the fleet's health. `make install-fleet` links each one
from the main checkout into the fleet's state folder
(`~/.local/state/fleet-orchestrator`, or `FLEET_STATE`), links the `fleet`
command into `~/.local/bin`, writes the services as user units in
`~/.config/systemd/user`, and copies the hooks into `~/.claude`. From a git
worktree it refuses unless given `--force`. Runtime state (`panes.tsv`, briefs,
logs) stays in the state folder. Every shell script logs each decision as one
JSON line in `log/fleet.log`, in the app log's shape.

| Command | What it does |
|---|---|
| `fleet doctor` | One line per check, one verdict per agent; exits non-zero on a failure. `--json FILE` writes a report, which the wall and phone show as a **Fleet** button. `--prune` drops finished agents' rows. Its timer tells the orchestrator of each new problem once; `put-off CHECK DAY WHY` keeps a warning quiet until that day. |
| `fleet log [N]` | The last N decisions (default 30). |
| `fleet trace` | One timeline from every fleet log, for a session, agent, pull request or run; `--failures` lists what went wrong. |
| `fleet prs [--json]` | The review queue per engine label: open PRs, median age, Opus review rounds. `--cap` is the free-engine PR cap (#618): agy's and Copilot's hooks deny a free engine's `gh pr create` and `fleet delegate --kind draft` refuses at 10 open agy and Copilot PRs. |
| `fleet pr-wait N --repo OWNER/REPO` | Waits for a pull request's CI, a required check that is not listed yet included. One line; exit 0 ready, 1 a check failed (required or not), 3 cannot finish, 8 time limit. |
| `fleet accounts [--json]` | Every allowance the fleet routes on: each config folder's account and room, agy, Copilot's AI credits and room (spent after a refused run until the 1st), Duet's promo credit as last read, and the API credit: whether it answers a one-token request, and its spend per workspace cap. `accounts sync` makes the second folder behave like `~/.claude`; with `--headless` it gives the headless jobs' folder its rules. |
| `fleet stop --all [WHY]` | One command stops every agent the fleet started and keeps them stopped: nothing starts or wakes one until `fleet start`. Your own Claude windows stay. `--dry-run` lists what would end. |
| `fleet start` | Ends the stop, in a terminal of your own. `fleet recover` then brings the agents back. |
| `fleet recover` | Relaunches every agent whose session is gone, and the orchestrator: recovered, or fresh when none is on record. The wall's **Start the orchestrator** runs it. |
| `fleet pause NAME WHY` / `unpause NAME` | Sets an agent aside, or puts it back. |
| `fleet brief NAME BODY-FILE` | Writes `task-NAME.src`: BODY-FILE's text alone. Workers receive `fleet/brief-tail.md` via `--append-system-prompt-file` at launch; `--check` and `--refresh` flag and strip old rules. |
| `fleet send [--task] PANE\|orchestrator [TEXT]` | Sends a message so it is submitted (`-` reads stdin). While the fleet moves that session to another pane it waits, and goes to whoever has the pane after (#1303). `--task` puts a finished worker back in `panes.tsv` (alone with no `TEXT`, updates the registry). Control and invisible characters are written out, so it arrives as text. Prints `sent`, `queued`, `kept` (delivered later by the fleet), `retasked`, `not-finished`, `limited`, `not-pasted`, `mixed` or `held`. |
| `fleet done [NAME] "REPORT"` | Marks an agent finished; reports to the orchestrator. |
| `fleet close NAME` | Closes a finished agent's pane at rest; never kills it. |
| `fleet delegate TASK-FILE` | Hands read-only work to a locked agy or Copilot lane. See [docs/engines.md](docs/engines.md). |
| `fleet headless NAME BRIEF` | Runs a job as `claude -p` on the API credit, capped. See [docs/headless.md](docs/headless.md). |
| `fleet voices [MODE]` | Sets keryx to Settings' Voices mode now. |
| `fleet tidy report` | Which worktrees and branches are finished, and which look finished but are kept, with the reason. Then which Windows build folders can go and how much room they take, and what in the briefing folder is done or has no end date. It moves nothing. `--save` keeps it, as a timer does each day. Each report names what a saved one called finished and a later one keeps. |
| `fleet tidy held`, `fleet tidy undo ID...` | What cleanup moved to the holding folder, and the command that puts it back where it was. |
| `fleet shots [--apply]` | Prunes the briefing's decided and old screenshots; a dry run without `--apply`. |
| `fleet install` / `fleet cutover` | Install the scripts and units; move the twelve units (thirteen with `wsl-mem-watch.service` when installed) onto the installed files. |

`fleet/launch.sh NAME BRIEF` starts an agent in a memory-capped scope, and
`fleet/resume-at-reset.sh` is the resume service: it resumes a limited pane at
its reset, moves workers between accounts, and starts an idle registered pane
fresh after 55 minutes. Each command's flags, the timers (`fleet-doctor`,
`fleet-sync-briefing`, `fleet-tmux-watch`, `fleet-keepalive`, `fleet-memfrag-log`,
`fleet-accounts-sync`, `fleet-schedule`, `fleet-tidy`) and the log files are in
[docs/fleet.md](docs/fleet.md); it and `fleet --help` cover the commands this table
leaves out.

## Tests

Ten `make` targets (`test-launch`, `test-delegate`, `test-fleet`, `test-cap`, `test-handover`,
`test-guard`, `test-heavy-lock`, `test-slice`, `shellcheck`, `pre-push`) start tmux servers, run
for long or lint the whole tree, so each takes a slot of the fleet's heavy pool (`/tmp/fleet-heavy.lock` and its siblings) itself:
run them bare. Any other heavy command runs as `fleet heavy <command>`.
`make test-headless` and `make test-accounts` start no tmux server and take no lock.
[ci-gate.toml](ci-gate.toml) names every step CI runs. To run by hand:

```bash
bash statusline/test_statusline.sh       # usage hook and heartbeat, against recorded payloads
bash hooks/test_fleet.sh                 # fleet hook: states, where, identity, pruning, gone, settings, window colours
make test-launch                         # launcher: new, jump, tab reuse, against a private tmux socket
make test-delegate                       # fleet delegate: locked agy and Copilot lanes against stub engines
make test-headless                       # fleet headless: budget, login, record, scope, resume, reaper and doctor's lock holder; interactive launches never get a key
make test-accounts                       # fleet accounts: every allowance, against stub gh, ant and curl and saved responses
make test-fleet FLEET_SHARD=doctor       # one shard of the fleet engine's suite (CI runs them all; FLEET_ALL=1 does here): limits, resets, typed lines, launch delivery, doctor, against fake panes
make test-cap                            # the worker cap: every start path held to N per account, against fake panes
make test-handover                       # messages and moves: none cancels a move, none is lost, none arrives twice
make test-guard                          # the fleet guard: its case table, differential tests and mutants
make test-heavy-lock                     # a stopped suite keeps no lock; heavy.sh waits, refuses and limits
make test-slice                          # memory slices: sizes, OOM ranks, and a live OOM in a capped slice (skips with no user manager)
make shellcheck                          # CI's shell lint, with -x
python3 -I hooks/test_kept.py            # an event that finds the fleet lock busy: kept, then on its card; --mutate breaks each part
make test-engine                         # agy and Copilot hook events mapped onto the fleet hook
bash hooks/test_wrapup.sh                # wrap-up Stop hook and its reporter
bash hooks/test_browser.sh               # Playwright MCP browser closer, against a fake /proc
python3 -I fleet/test_plain_text.py      # what a pane is given for a message, byte for byte; no script pastes past the cleaning
python3 -I fleet/test_worker_env.py      # which variables each start of a worker drops, and how a proxy is kept
bash hooks/test_signin.sh                # signing in from Settings, against fake claude, agy, gh and copilot
bash scripts/test_measure_memory.sh      # the release memory check
bash scripts/test_build_windows.sh       # the Windows build's stage-name check
python3 -I scripts/perf/test_fixture.py  # the perf harness's demo fleet
python3 -I fleet/test_prune_shots.py     # fleet shots, against a fake gh
python3 -I fleet/test_pr_wait.py         # fleet pr-wait, against a fake GitHub and clock; --mutate breaks each decision
python3 -I fleet/test_briefing.py        # what fleet tidy report says of the briefing, against a fake gh; --mutate breaks each rule
python3 -I fleet/test_stages.py          # which Windows build folders can go, against a small repo; --mutate breaks each rule
python3 -I fleet/test_week.py            # the saved reports and doctor's line about them; --mutate breaks each rule
python3 -I fleet/test_holding.py         # the holding folder and undo, killed at every step; --mutate breaks each guard
bash scripts/ci-gate-finished.sh         # every kind of unfinished work, planted: cleanup keeps all of it (CI only: never beside real repos)
python3 -I fleet/test_whatsnew.py        # What's new: the record of an install and the list, against a fake gh
bash fleet/test_sync_mirror.sh          # the briefing Drive mirror refusals
python3 -I fleet/test_ci_watch.py        # CI watch: which runs count, triage once, Dependabot, 304s
node --test src/*.test.js                # ramp, countdown, reconciliation, fleet model, faces, guards, logger
npm run lint                             # Biome: no console.log, info or debug; pages log through src/log.js
uvx ruff check                           # the Python scripts, logging rules included
make lint                                # those two, an event name on every log call, and techne's logging standard
(cd src-tauri && cargo test -p klepsydra-fleet)   # fleet reader, OTLP receiver, phone wall server and ledger
bash scripts/build-windows.sh --check    # clippy and every Rust test, on Windows
bash scripts/visual-check.sh             # screenshots every state, the strip and wall included
(cd src-tauri && cargo fmt --all --check && cargo clippy --workspace --all-targets -- -D warnings)
uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py CASE # the wall in Chromium, one case; CI runs them all
uv run -q --no-project --with playwright python -I scripts/test_phone_browser.py   # the phone wall server in Chromium (CI runs it too)
uv run -q --no-project --with playwright python -I scripts/test_games_browser.py CASE # the still pool's games, in the app's wall and on the phone server, one case; CI runs them all
uv run -q --no-project --with playwright python -I scripts/test_rooms_browser.py   # Needs you and Agents in Chromium (CI runs it too)
python3 -I scripts/test_browser_suite.py # how CI cuts those four suites into jobs
uv run -q --no-project --with playwright python -I scripts/test_whatsnew_browser.py # What's new in both (local only)
uv run -q --no-project --with playwright python -I scripts/test_accounts_browser.py # which accounts the meter shows (local only)
uv run -q --no-project --with playwright python -I scripts/test_signin_browser.py  # signing in from Settings (local only)
uv run -q --no-project --with playwright python -I scripts/test_meter_sliders_browser.py # Settings' size and position sliders (local only)
```

The app crate needs WebKitGTK headers to compile on Linux. Without them, only the
fleet crate's tests run in WSL; `--check` and CI cover the rest.

## Releasing

A release ships only when all three hold:

1. Every command under Tests passes, and CI is green on both platforms.
2. The live check, in order:
   1. Back up your Claude Code settings:
      `cp ~/.claude/settings.json ~/.claude/settings.json.bak-fleet`
   2. Merge the fleet settings block from Install, the JSON between the
      `<!-- fleet-settings:start -->` and `<!-- fleet-settings:end -->`
      markers, into `~/.claude/settings.json`. It registers the fleet hooks
      with `async: true` and sets `statusLine.refreshInterval` to 30.
   3. With the new build running, open eight Claude Code sessions in Windows
      Terminal tabs, a few at a time (eleven opened at once cut every session off
      from Anthropic's API), and bring each to one state:
      - **not started:** start `claude` and type nothing.
      - **working:** ask for something long, such as running `sleep 300` in
        Bash.
      - **needs you, approve Bash:** in the default permission mode, ask for a
        command that prompts, and leave the prompt open.
      - **needs you, question:** ask Claude to ask you a multiple-choice
        question, and leave it open.
      - **done:** a prompt that finishes, such as "say hi".
      - **error:** a turn that ends on an API error, such as a prompt in a
        session started with `--model` naming a model the account cannot use.
      - **silent:** `kill -STOP <pid>` on one session's Claude Code process
        (the `claude.pid` in its session file). `kill -CONT <pid>` brings it
        back.
      - **ended:** `/exit` in one session. It leaves after 10 minutes.
   4. Exercise what the status rests on:
      - **Held prompts:** leave a permission prompt and a multiple-choice
        question open for 3 minutes each. Each stays needs you with its age
        growing, never silent and never done (the status line hides while a
        dialog is open, so no heartbeat arrives, and `idle_prompt` must not
        fire).
      - **Failed command:** approve a command that fails, such as
        `grep nomatch /etc/hostname`. The need clears, back to working then
        done.
      - **Subagent ask:** have a subagent ask for a permission and answer it.
        The need clears after the answer.
      - **Exits:** close one tab with its X and `/exit` another. Both read
        ended within 10 minutes, not silent.
   5. Read `bash scripts/fleet-status.sh` against the strip and the wall, one
      line per session. Its `state` column is the portrait's badge and the
      card's status; `reason` is the card's text under it (the tool for
      approve Bash, the question for a question); `beat age` over 90 seconds
      is silent, which the card shows with its age, except for a session that
      needs you: it keeps needing you while its prompt is open (step 4) and
      reads "needs you?" after 30 minutes with no word.
   6. Click each portrait: the wall opens on that session's card. Press
      **Open terminal** on the approve-Bash card: its tab comes to the
      front, or its taskbar button flashes. Rename a hand-opened session to
      another session's name and press Jump again: it says two tabs match and
      does nothing. Move the wall, quit klepsydra from the tray, start it again and
      open the wall: it opens where you left it.
   7. Starting sessions, with `klepsydra-launch.sh` and `klepsydra-tmux.conf`
      in `~/.claude/`:
      - Press **+**, then **Enter**, three times: one tab, three windows.
      - Press **Open terminal** on each card: each hops to its own window.
      - Close the tab, then press **+**: the tab reattaches and adds a window.
      - Press **Clear** on an ended card: it goes.
      - With every session ended, the wall reads "All quiet." with **Clear N
        ended sessions**; press it, then **Start the orchestrator**: the orchestrator starts
        (or `fleet recover` brings back what was running).
      - Run `wsl --shutdown` and start klepsydra and a session again: the old
        cards read "ended · gone".
   8. Restore your settings:
      `mv ~/.claude/settings.json.bak-fleet ~/.claude/settings.json`
3. Memory. Right after starting klepsydra, run
   `bash scripts/measure-memory.sh run /tmp/klepsydra-memory.log` in a WSL
   terminal and leave both running for 8 hours with the fleet in use. It
   samples klepsydra's working set in MiB, WebView2 processes included, at 5
   minutes and at 8 hours. It refuses to run with more than one klepsydra.exe,
   and the check fails if klepsydra restarted between the readings. The release
   is blocked if the second reading is more than 10% above the first. Record
   both readings in the release's pull request.
