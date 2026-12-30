#!/usr/bin/env bash
# accounts-sync.sh [--check] [--headless] [DIR...]: make each second Claude Code config
# folder (default: every folder in FLEET_ACCOUNTS but the source and ~/.claude) behave like
# ~/.claude while keeping its own login. Claude Code keeps one login per
# folder (.credentials.json, and the account in its .claude.json), so both
# folders stay logged in at once; this script never reads or writes a login.
#   settings.json      ~/.claude's: hooks, statusLine, env and OTel, plugins and
#                      their config, autoMemoryDirectory; only its model is
#                      the second folder's own, and the fleet guard's hook is
#                      added where its login's organization sends settings that
#                      replace the managed entry (#988). A link would be read as
#                      project settings when run from $HOME.
#   plugins/*.json     copies of the installed and known lists, which point at
#                      ~/.claude's plugin cache, so both run the same plugins;
#                      plugins/data links to ~/.claude's (plugin state shared)
#   .claude.json       only the keys in SHARED_KEYS (MCP servers, each
#                      folder's trust and tools, onboarding done), so a fleet
#                      launch never stops at a first-run screen
#   links              CLAUDE.md, agents, commands, rules, output-styles,
#                      keybindings.json, techne.toml, hooks, projects (one
#                      session history, so a session resumes on either
#                      account) and each skill folder but claude.ai's synced ones
# --headless keeps the folder `fleet headless` jobs run on (FLEET_HEADLESS_CONFIG, or each DIR) to
# ~/.claude's rules, and nothing more (#1255): its CLAUDE.md is a link, and its permissions.deny holds
# at least ~/.claude's rules. The whole list goes, since no pattern tells which rule guards a
# credential, and a rule too many only refuses; but a rule that opens a path (!) is left out, as one
# put last would open what the folder's own rules refuse. With no such folder it says nothing.
# --check prints what differs and fails if anything does; nothing is written
# or logged (fleet doctor reports it).
set -u
FLEET_TARGET=fleet::accounts
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
usage="usage: fleet accounts sync [--check] [--headless] [DIR...]"
check=0 headless=0
# Options anywhere, before any folder is touched: a flag after a DIR is never a folder.
dsts=()
while (( $# )); do
  case $1 in
    -h | --help) echo "$usage"; exit 0 ;;
    --check) check=1; shift ;;
    --headless) headless=1; shift ;;
    -*) fleet_unknown_opt "$1" "$usage" ;;
    *) dsts+=("$1"); shift ;;
  esac
done
SRC=${FLEET_CLAUDE_SRC:-$FLEET_DEFAULT_CONFIG}
SRC_JSON=$(config_json "$SRC")
LINKS=(CLAUDE.md agents commands rules output-styles keybindings.json techne.toml hooks projects)
# What of .claude.json both folders share: SHARED_KEYS, and of each projects entry its trust and tool grants.
# shellcheck disable=SC2016 # a jq program
SHARED='with_entries(select(.key as $x | $k | index($x)))
  | if (.projects | type) == "object" then .projects |= map_values(with_entries(select(.key | IN("hasTrustDialogAccepted", "allowedTools", "hasClaudeMdExternalIncludesApproved")))) else . end'
SHARED_KEYS='["mcpServers","projects","githubRepoPaths","hasCompletedOnboarding","lastOnboardingVersion","lastReleaseNotesSeen","installMethod","autoUpdates","autoUpdatesProtectedForNative","shiftEnterKeyBindingInstalled","remoteDialogSeen","hasUsedRemoteControl","effortCalloutV2Dismissed","hasSeenAutoModeEntryWarning"]'
if (( headless && ! ${#dsts[@]} )); then
  [[ -d $FLEET_HEADLESS_CONFIG && ! $FLEET_HEADLESS_CONFIG -ef $SRC ]] || exit 0
  dsts=("$FLEET_HEADLESS_CONFIG")
fi
# Default targets: every listed folder but the source and ~/.claude, compared as
# written, so a second name for either (a link) still meets the refusal below.
if (( ! ${#dsts[@]} )); then
  read -ra all <<<"$FLEET_ACCOUNTS"
  for d in "${all[@]}"; do [[ $d == "$(nodir "$SRC")" || $d == "$FLEET_DEFAULT_CONFIG" ]] || dsts+=("$d"); done
  if (( ! ${#dsts[@]} )); then echo "nothing to sync: FLEET_ACCOUNTS lists no folder but $SRC"; exit 0; fi
fi
drift=0

differs() { drift=1; printf 'differs: %s\n' "$1"; }
SRC_REAL=$(readlink -f -- "$SRC")

# Whether DST/NAME's folder resolves into the source (a link the second
# folder holds into ~/.claude): writing there would change the source account's
# own files, so nothing is written and the sync fails.
inside_src() { # NAME
  local dir
  dir=$(readlink -f -- "$DST/$(dirname -- "$1")") || return 1
  if [[ $dir == "$SRC_REAL" || $dir == "$SRC_REAL"/* ]]; then
    err "$DST/$1 resolves into $SRC; not written"
    drift=1
    return 0
  fi
  return 1
}

# Make DST/NAME a link to TARGET (when TARGET exists); a file or folder in the
# way is moved aside to DST/.sync-bak/, never deleted (inside skills/ it would
# load as a second skill). A headless folder's is kept beside the link, and said.
# There a link that ends at TARGET by another road is as good, and a TARGET that is
# itself a link to DST/NAME would become a loop.
link() { # TARGET NAME
  local target=$1 name=$2 kept
  [[ -e $target ]] || return 0
  [[ $(readlink -- "$DST/$name") == "$target" ]] && return 0
  if (( headless )) && [[ $DST/$name -ef $target ]]; then return 0; fi
  if (( check )); then differs "$DST/$name is not a link to $target"; return 0; fi
  inside_src "$name" && return 0
  if [[ -e $DST/$name || -L $DST/$name ]]; then
    kept=$DST/.sync-bak/${name//\//_}.$(date +%Y%m%d%H%M%S)
    if (( headless )); then kept=$DST/$name.$(date +%Y%m%d%H%M%S).$$; else mkdir -p -- "$DST/.sync-bak"; fi
    mv -- "$DST/$name" "$kept" || { drift=1; return 0; }
    (( ! headless )) || echo "kept the old $DST/$name as $kept"
  fi
  ln -s -- "$target" "$DST/$name" || drift=1
}

# Make DST/NAME a copy of SRC-FILE's content.
copy() { # SRC-FILE NAME
  [[ -r $1 ]] || return 0
  cmp -s -- "$1" "$DST/$2" && return 0
  if (( check )); then differs "$DST/$2 is not a copy of $1"; return 0; fi
  mkdir -p -- "$(dirname -- "$DST/$2")"
  inside_src "$2" && return 0
  cp -- "$1" "$DST/$2.tmp.$$" && mv -f -- "$DST/$2.tmp.$$" "$DST/$2"
}

# The settings cannot be written: --check lists that as a difference, a sync says why.
unusable() { # WHY
  if (( check )); then differs "$DST/settings.json cannot be compared: $1"; else err "$1; $DST/settings.json is left as it is"; fi
  drift=1
}

# settings.json: ~/.claude's, except the second folder's own model, which
# Claude Code rewrites per account when it starts (opus to opus[1m]), and the
# fleet guard's hook, held only while the managed entry is skipped there and the
# guard is installed (a hook whose script is missing refuses every call).
settings() {
  local src=$SRC/settings.json dst=$DST/settings.json own want tmp guard=null
  [[ -r $src ]] || return 0
  own=$(jq -c '{model} | with_entries(select(.value != null))' "$dst" 2>/dev/null) || own='{}'
  if guard_installed && managed_file_skipped "$DST"; then
    guard=$(guard_hook_entry) || { unusable "no guard entry in $here/guard/50-fleet-guard.json"; return 0; }
  fi
  # A guard hook the source holds is taken out by itself, never its neighbours in the same group.
  want=$(jq -S --argjson own "${own:-{\}}" --argjson guard "$guard" '
    # Its script as an argument, or as the last word of a single command: one among other commands is kept.
    def is_guard: type == "object" and (any(.args[]?; . == "/usr/local/lib/fleet-guard/fleet-guard.sh")
      or (.command | type == "string" and test("^([^;&|]* )?/usr/local/lib/fleet-guard/fleet-guard[.]sh *$")));
    . + $own
    | if (.hooks | type) == "object" and (.hooks.PreToolUse | type) == "array" then
        .hooks.PreToolUse |= map(if type == "object" and (.hooks | type) == "array" and any(.hooks[]; is_guard)
          then .hooks |= map(select(is_guard | not)) | select(.hooks != []) else . end)
      else . end
    | if $guard == null then . else .hooks.PreToolUse += [$guard] end' "$src" 2>/dev/null) && [[ -n $want ]] || {
    unusable "$src does not parse, or the guard's hook cannot be added to it"
    return 0
  }
  [[ $want == "$(jq -S . "$dst" 2>/dev/null)" ]] && return 0
  if (( check )); then differs "$dst is not ~/.claude's settings"; return 0; fi
  inside_src settings.json && return 0
  tmp=$(mktemp "$dst.XXXXXX") && printf '%s\n' "$want" >"$tmp" && mv -f -- "$tmp" "$dst"
}

# A path rule with ! opens what the rules before it in its list refuse, and reaches none after it
# (https://code.claude.com/docs/en/permissions). A jq test.
OPENS='test("^\\s*(Read|Edit|Write|NotebookEdit|Cd)\\s*[(]\\s*!")'
# permissions.deny holds each of the source's rules, after the folder's own last rule with !: the missing
# ones go last, and nothing else in the file changes. No message shows a setting, since one can name a key helper.
deny_rules() {
  local src=$SRC/settings.json dst=$DST/settings.json have=$DST/settings.json all rules missing want real tmp n
  [[ -e $src && ! $dst -ef $src ]] || return 0
  all=$(jq -cse 'if length == 1 then .[0].permissions.deny // [] | arrays | map(strings) else empty end' "$src" 2>/dev/null) || { unusable "the deny rules of $src cannot be read"; return 0; }
  # A path after one slash is under the settings' own folder: it goes by its whole path (// in a rule).
  rules=$(jq -c --arg src "$SRC" "map(select($OPENS | not)"' | sub("^(?<tool>Read|Edit|Write|NotebookEdit|Cd)[(]/(?!/)"; "\(.tool)(/\($src)/"))' <<<"$all")
  n=$(jq "map(select($OPENS)) | length" <<<"$all")
  (( check || ! n )) || echo "left out $n deny rules of $src that open a path (!): put last, they would open what $dst refuses"
  [[ -e $dst || -L $dst ]] || have=/dev/null
  missing=$(jq -cse --argjson rules "$rules" --arg file "$have" '
    if $file == "/dev/null" then {} elif length == 1 then .[0] | objects else empty end
    | .permissions.deny // [] | arrays
    | .[(map(strings // "" | '"$OPENS"') | rindex(true) // -1) + 1:] as $has
    | $rules | map(select(. as $rule | any($has[]; . == $rule) | not))' "$have" 2>/dev/null) ||
    { unusable "it holds no settings that rules can be added to"; return 0; }
  [[ $missing != '[]' ]] || return 0
  real=$(readlink -f -- "$dst") || { drift=1; return 0; }
  if [[ $real == "$SRC_REAL"/* ]]; then unusable "it links into $SRC"; return 0; fi
  n=$(jq length <<<"$missing")
  if (( check )); then differs "$dst lacks $n of $src's deny rules"; return 0; fi
  # At the path it resolves to, so a link stays one; with its own mode, or its owner's alone when new.
  tmp=$(mktemp -- "$real.XXXXXX") || { drift=1; return 0; }
  want=$(if [[ $have == /dev/null ]]; then echo '{}'; else cat -- "$have"; fi | jq --argjson missing "$missing" '.permissions.deny += $missing')
  if [[ -n $want ]] && { [[ ! -e $real ]] || chmod --reference="$real" -- "$tmp"; } && printf '%s\n' "$want" >"$tmp" && mv -f -- "$tmp" "$real"; then
    echo "added $n deny rules of $src to $dst"
  else
    rm -f -- "${tmp:?}"
    err "could not write $dst"
    drift=1
  fi
}

[[ -d $SRC ]] || { err "no Claude Code config at $SRC"; exit 2; }
for DST in "${dsts[@]}"; do
  d=$(readlink -f -- "$DST")
  if [[ $d == / || $d == "$SRC_REAL" || $d == "$SRC_REAL"/* || $SRC_REAL == "$d"/* ]]; then
    err "the target folder is, holds or sits in the source: $DST"
    exit 2
  fi
  if (( headless )); then
    [[ -d $DST ]] || { err "no folder $DST"; exit 2; }
    link "$SRC/CLAUDE.md" CLAUDE.md
    deny_rules
    (( check || drift )) || flog INFO "headless config folder synced" event=fleet.accounts.headless_synced folder="$DST" from="$SRC"
    continue
  fi
  (( check )) || mkdir -p -- "$DST/plugins" "$DST/skills"
  settings
  copy "$SRC/plugins/installed_plugins.json" plugins/installed_plugins.json
  copy "$SRC/plugins/known_marketplaces.json" plugins/known_marketplaces.json
  link "$SRC/plugins/data" plugins/data
  for n in "${LINKS[@]}"; do link "$SRC/$n" "$n"; done
  for d in "$SRC"/skills/*/; do
    [[ -d $d && ${d%/} != */synced ]] || continue # skills synced from claude.ai differ per account
    d=${d%/}
    link "$d" "skills/${d##*/}"
  done

  # The shared keys of .claude.json, which also holds the account; the rest of
  # it is left as it is. Of each folder's entry in projects only its trust and
  # tool grants are shared (the rest is per session), merged into the second
  # folder's own. A second .claude.json that does not parse is one Claude Code
  # is rewriting: it is left alone and the sync fails.
  if [[ -r $SRC_JSON ]]; then
    want=$(jq -cS --argjson k "$SHARED_KEYS" "$SHARED" "$SRC_JSON" 2>/dev/null)
    # shellcheck disable=SC2016 # jq's own variables
    MERGE='(. * $w) + ($w | del(.projects))'
    if [[ -e $DST/.claude.json ]] && ! jq -e 'type == "object"' "$DST/.claude.json" >/dev/null 2>&1; then
      if (( check )); then differs "$DST/.claude.json does not parse"; else err "$DST/.claude.json does not parse; left as it is"; fi
      drift=1
    elif [[ -n $want ]]; then
      # Drift is a merge that would change the file: keys only the second
      # folder holds (its own trust, its own Remote Control flags) are kept.
      if [[ -e $DST/.claude.json ]]; then
        have=$(jq -cS . "$DST/.claude.json") merged=$(jq -cS --argjson w "$want" "$MERGE" "$DST/.claude.json")
      else
        have="" merged=$want
      fi
      if [[ $merged == "$have" ]]; then
        :
      elif (( check )); then
        differs "$DST/.claude.json's shared keys"
      else
        tmp=$(mktemp "$DST/.claude.json.XXXXXX")
        # shellcheck disable=SC2016 # jq's own variable
        if [[ -e $DST/.claude.json ]]; then merge=("$MERGE" "$DST/.claude.json"); else merge=(-n '$w'); fi
        if jq --argjson w "$want" "${merge[@]}" >"$tmp" && [[ -s $tmp ]] && chmod 600 "$tmp"; then
          mv -f -- "$tmp" "$DST/.claude.json"
        else
          rm -f -- "${tmp:?}"
          err "could not write $DST/.claude.json"
          drift=1
        fi
      fi
    fi
  fi
  (( check )) || flog INFO "second config folder synced" event=fleet.accounts.synced folder="$DST" from="$SRC"
done

(( check )) && exit "$drift"
if (( drift )); then
  flog ERROR "config folder sync failed" event=fleet.accounts.sync_failed folders="${dsts[*]}"
  exit 1
fi
echo "synced ${dsts[*]} from $SRC"
