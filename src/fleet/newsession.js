// New session: the lines of the + button's list and Settings' row for each
// engine, from the gauge's own rows (toRows over read_usage), the launcher's
// engine list, agy's models and the sign-in check. Pure: wall.js draws the list,
// settings.js the rows.

import { HARNESS_ORDER } from "../gauge.js";
import { chipName, clockAt, numbersOf } from "./chips.js";
import { stateNow } from "./signin.js";

/** Claude Code's model aliases (`claude --model`), latest of each. */
export const CLAUDE_MODELS = [
  { id: "opus", label: "Opus" },
  { id: "sonnet", label: "Sonnet" },
  { id: "fable", label: "Fable" },
];

/** Claude Code's effort levels (`claude --effort`), lowest first; launch.rs and the launcher check against the same. */
export const EFFORTS = [
  { id: "low", label: "Low" },
  { id: "medium", label: "Medium" },
  { id: "high", label: "High" },
  { id: "xhigh", label: "XHigh" },
  { id: "max", label: "Max" },
];
const rank = (level) => EFFORTS.findIndex((e) => e.id === level);

// Claude Code's own default, which sends no flag. Every model an alias names takes all five levels, and
// Claude Code runs a level the model lacks at the nearest lower one.
// research(2026-12): https://code.claude.com/docs/en/model-config#adjust-effort-level
const OWN_DEFAULT = { id: "", label: "Default" };
const claudeModels = () => [OWN_DEFAULT, ...CLAUDE_MODELS].map((m) => ({ ...m, efforts: [OWN_DEFAULT, ...EFFORTS] }));

/**
 * agy's quota groups (the launcher's `models`, from agy's /quota) and the
 * windows the statusLine hook files each under: gemini-5h and gemini-weekly
 * as five_hour and seven_day, 3p-5h as claude_gpt.
 */
export const AGY_GROUPS = {
  gemini: { label: "Gemini", windows: ["five_hour", "seven_day"] },
  "3p": { label: "Claude & GPT", windows: ["claude_gpt"] },
};

const WINDOW_WORDS = { five_hour: "session", seven_day: "week", claude_gpt: "session", spend_limit: "spend", ai_credits: "credits" };

/** The one step that makes a missing engine usable, shown in its row in Settings. */
export const FIX_STEPS = {
  claude: { signin: "claude, then /login" },
  agy: { install: "curl -fsSL https://antigravity.google/cli/install.sh | bash", signin: "agy, then sign in with Google" },
  copilot: { install: "npm install -g @github/copilot", signin: "copilot login" },
};

// A word in any script: it starts on a letter or a digit, and may hold marks and the joiners some scripts write inside one.
const WORD = /[\p{L}\p{N}][\p{L}\p{M}\p{N}\u200c\u200d]*/u;
/** A short name for an account, its label's first word: "RIT-CS-DQL" gives "RIT". "" for a label with none. */
export function accountBadge(label) {
  const [word = ""] = WORD.exec(label ?? "") ?? [];
  return [...word].slice(0, 10).join("");
}

/** Room left in a row, a whole percent. */
const roomOf = (row) => Math.max(0, Math.floor(100 - row.pct));

/** The live rows of a window list: an ended window (state reset) binds nothing. */
const live = (rows) => rows.filter((r) => r.state === "live" && Number.isFinite(r.pct));

/**
 * What a set of rows leaves: the window with the least room binds (the week
 * when it is lower than the session), spent when any is at 100%.
 * `{ pct, word, back, spent }` or null with no live row.
 */
export function limitingRoom(rows, nowMs = Date.now()) {
  const ls = live(rows);
  if (ls.length === 0) return null;
  const spentRows = ls.filter((r) => r.pct >= 100);
  if (spentRows.length) {
    const at = Math.max(...spentRows.map((r) => r.resetsAt).filter(Number.isFinite));
    return { pct: 0, word: WINDOW_WORDS[spentRows[0].window] ?? spentRows[0].window, back: clockAt(at, nowMs) ?? "", spent: true };
  }
  const bind = ls.reduce((a, b) => (roomOf(b) < roomOf(a) || (roomOf(b) === roomOf(a) && b.resetsAt > a.resetsAt) ? b : a));
  return { pct: roomOf(bind), word: WINDOW_WORDS[bind.window] ?? bind.window, back: clockAt(bind.resetsAt, nowMs) ?? "", spent: false };
}

/** A room as a line of the list says it: { bold, detail }. */
export function roomWords(room) {
  if (!room) return { bold: "", detail: "no reading yet" };
  if (room.spent) return { bold: "Out", detail: room.back ? `until ${room.back}` : `${room.word} spent` };
  const when = room.word === "session" ? "back to full" : "resets";
  return { bold: `${room.pct}% left`, detail: room.back ? `${room.word} · ${when} ${room.back}` : room.word };
}

const FAMILY_ID = /^(.+)-(low|medium|high|xhigh|max)$/;
const FAMILY_LABEL = /^(.*\S) \(([^()]+)\)$/;

/**
 * agy's list with its levels gathered: "Gemini Helium (High)" and "(Low)" are
 * one model with two efforts, each naming the id agy listed. Only where the
 * id's ending and the label's bracket name the same level; any other model
 * keeps its own line and has no efforts, so a new naming hides nothing.
 */
export function agyFamilies(models) {
  const out = [];
  const byBase = new Map();
  for (const { id, label, group } of models) {
    const [, base, level] = FAMILY_ID.exec(id) ?? [];
    const [, name, word] = FAMILY_LABEL.exec(label) ?? [];
    if (level && word?.toLowerCase() === level) {
      let family = byBase.get(base);
      if (!family) {
        family = { id: `${base}-*`, label: name, group, efforts: [] }; // no id agy lists holds a *
        byBase.set(base, family);
        out.push(family);
      }
      if (family.label === name && family.group === group) {
        if (!family.efforts.some((e) => e.id === level)) family.efforts.push({ ...EFFORTS[rank(level)], model: id });
        continue;
      }
    }
    out.push({ id, label, group, efforts: [] });
  }
  for (const m of out) m.efforts.sort((a, b) => rank(a.id) - rank(b.id));
  return out;
}

/** agy's models in their quota groups, Gemini first: each group's room from its windows' rows, and in words what is `left` of it. */
export function agyGroups(models, agyRows, nowMs = Date.now()) {
  const keys = [...Object.keys(AGY_GROUPS), ""];
  const groups = [];
  for (const key of keys) {
    const ms = agyFamilies(models.filter((m) => (AGY_GROUPS[key] ? m.group === key : !AGY_GROUPS[m.group])));
    if (ms.length === 0) continue;
    const def = AGY_GROUPS[key];
    const rows = def ? agyRows.filter((r) => def.windows.includes(r.window)) : [];
    const room = limitingRoom(rows, nowMs);
    const label = def?.label ?? "Other models";
    const left = room?.spent
      ? `out${room.back ? ` until ${room.back}` : ""}`
      : live(rows).map((r) => `${roomOf(r)}% of the ${WINDOW_WORDS[r.window] ?? r.window}`).join(", ");
    groups.push({ key: key || "other", label, left, models: ms.map((m) => ({ id: m.id, label: m.label, efforts: m.efforts, group: label, room })) });
  }
  return groups;
}

/**
 * Every engine the + can start, one entry per Claude account.
 *
 * `rows`: toRows over read_usage. `engines`: the launcher's list
 * ({ claude: [account ids], agy, copilot }) or null before it answers;
 * `enginesError` why it did not.
 * `agy`: { state: "ok" | "missing" | "signedout" | "error" | "waiting",
 * models, error }. `signins`: the rows of the last sign-in check (signin.rs).
 * `saved`: the ids the list may start with; an account among them that has no
 * reading is listed before the launcher answers, so no other stands in for it.
 */
export function buildEntries({ rows = [], engines = null, enginesError = null, agy = { state: "waiting", models: [] }, signins = [], saved = [], nowMs = Date.now() } = {}) {
  const byHarness = (h) => rows.filter((r) => r.harness === h);
  const entries = [];
  // What the last check says of a login that is over; null while one of `its` still stands, or none is known to be over.
  const over = (its) => {
    const states = signins.filter(its).map((r) => stateNow(r, nowMs));
    if (!states.length || !states.every((s) => s === "out" || s === "expired")) return null;
    return states.includes("expired") ? "Login expired" : "Not signed in";
  };

  // Claude: an account per reading, and any login with no reading yet.
  const claudeRows = byHarness("claude");
  const accounts = new Map();
  for (const r of claudeRows) if (!accounts.has(r.account)) accounts.set(r.account, r.accountLabel ?? null);
  const logins = engines?.claude ?? saved.filter((id) => id?.startsWith("claude:")).map((id) => id.slice("claude:".length));
  for (const id of logins) if (!accounts.has(id)) accounts.set(id, null);
  const asking = "Checking which accounts are here…";
  // With more than one, each line has a name of its own: the short form of its label, the whole label where another's
  // short form is the same, its folder before its first reading, and the meter's number where even that is shared.
  const multi = accounts.size > 1;
  const folders = new Map(signins.filter((r) => r.tool === "claude" && r.folder).map((r) => [r.account, r.folder]));
  const numbers = numbersOf(new Map([...accounts].map(([id, label]) => [id, chipName("claude", label?.trim() || folders.get(id))])));
  const nameOf = (id, given) => {
    if (!multi) return "Claude";
    const label = given?.trim();
    const short = accountBadge(label);
    const shared = [...accounts.values()].some((l) => l?.trim() && l.trim() !== label && accountBadge(l) === short);
    const on = label ? (shared || !short ? label : short) : folders.get(id);
    return `Claude${on ? ` on ${on}` : ""}${numbers.get(id) ?? ""}`;
  };
  // By label, then id: the gauge lists the account used last first, which would move the default.
  const sorted = [...accounts].sort(([a, la], [b, lb]) => (la ?? "Claude").localeCompare(lb ?? "Claude") || a.localeCompare(b));
  for (const [account, label] of sorted) {
    const mine = claudeRows.filter((r) => r.account === account);
    const here = engines === null || engines.claude.includes(account);
    entries.push({
      id: `claude:${account}`,
      engine: "claude",
      account,
      name: nameOf(account, label),
      accountLabel: label ? `${label} account` : "An account with no reading yet",
      room: limitingRoom(mine, nowMs),
      installed: true,
      signedOut: here ? over((r) => r.tool === "claude" && r.account === account) : "Not signed in",
      // Known only as a saved choice: whether it is still here, the launcher's list says.
      failed: engines || mine.length ? null : enginesError,
      waiting: engines || mine.length || enginesError ? null : asking,
      models: claudeModels(),
    });
  }
  if (accounts.size === 0) {
    entries.push({
      id: "claude", engine: "claude", account: null, name: "Claude",
      accountLabel: "Claude Code's own account", room: null, installed: true, signedOut: null,
      waiting: !engines && !enginesError ? asking : null,
      models: [], // the launch takes a model only with an account
    });
  }

  // Antigravity: one Google account; its models in quota groups.
  const agyRows = byHarness("agy");
  const groups = agy.state === "ok" ? agyGroups(agy.models ?? [], agyRows, nowMs) : [];
  const gemini = agyRows.filter((r) => AGY_GROUPS.gemini.windows.includes(r.window));
  entries.push({
    id: "agy",
    engine: "agy",
    account: null,
    name: "Antigravity",
    accountLabel: agyRows[0]?.accountLabel ?? "Google AI Pro",
    room: limitingRoom(gemini.length ? gemini : agyRows, nowMs),
    installed: engines ? engines.agy : agy.state !== "missing",
    signedOut: agy.state === "signedout" ? "Not signed in" : over((r) => r.tool === "agy"),
    // The launcher found it after its models were asked for: asked again, never "not installed".
    failed: agy.state === "error" || agy.state === "missing" ? agy.error || "Antigravity did not list its models." : null,
    waiting: agy.state === "waiting" ? "Asking Antigravity for its models…" : null,
    models: groups.flatMap((g) => g.models),
    groups,
  });

  // Copilot: one GitHub account, one pool of AI credits. No models and so no efforts: it starts on
  // Auto, which picks a model for each task and ignores an effort.
  // research(2026-12): https://github.com/github/copilot-cli/blob/main/changelog.md (1.0.122)
  const copilotRows = byHarness("copilot");
  entries.push({
    id: "copilot",
    engine: "copilot",
    account: null,
    name: "Copilot",
    accountLabel: "GitHub, one pool of AI credits",
    room: limitingRoom(copilotRows, nowMs),
    // Unknown until the launcher's list answers: never "not installed" on a failed ask.
    installed: engines ? engines.copilot : true,
    signedOut: over((r) => r.tool === "copilot"),
    failed: engines ? null : enginesError,
    waiting: !engines && !enginesError ? "Checking whether Copilot is installed…" : null,
    models: [],
  });

  return entries;
}

/** The level a model runs `want` at: that one, else the nearest lower it has, else its first; null with none. */
function levelOf(efforts, want) {
  const have = efforts.find((e) => e.id === want) ?? efforts.findLast((e) => rank(e.id) < rank(want));
  return (have ?? efforts[0])?.id ?? null;
}

/**
 * What an entry starts on, `{ model, effort }`, from `want`: what Settings
 * saved for it, where agy's model is a whole id that holds its level. A model
 * that is gone gives way to the first one, and so does one whose quota is
 * spent, unless `spent` lets it stand. With nothing wanted, agy starts on High
 * and Claude on its own default.
 */
export function choiceOf(entry, want = null, { spent = false } = {}) {
  const on = entry.models.filter((m) => spent || !m.room?.spent);
  const agy = entry.engine === "agy";
  const [, base, level] = (agy && FAMILY_ID.exec(want?.model ?? "")) || [];
  const model = on.find((m) => m.id === want?.model) ?? on.find((m) => base && m.id === `${base}-*`) ?? on[0];
  if (!model) return { model: null, effort: null };
  return { model: model.id, effort: levelOf(model.efforts, (level ?? want?.effort) || (agy ? "high" : "")) };
}

/** The picked model of `entry`, and its picked effort. */
function pickedOf(entry, choice) {
  const model = entry.models.find((m) => m.id === choice?.model);
  return { model, effort: model?.efforts.find((e) => e.id === choice.effort) };
}

/** launch_session's arguments for an entry and its choice (choiceOf); null is plain `claude`. */
export function launchArgs(entry, choice = null) {
  if (entry.engine === "claude") {
    if (!entry.account) return null;
    const args = { engine: "claude", account: entry.account };
    if (choice?.model) args.model = choice.model;
    if (choice?.effort) args.effort = choice.effort;
    return args;
  }
  // agy's id names the level too, so no effort goes beside it.
  if (entry.engine === "agy") return { engine: "agy", model: pickedOf(entry, choice).effort?.model ?? choice?.model ?? null };
  return { engine: "copilot" };
}

/** A choice in words: "Opus, Max effort". */
function choiceWords(entry, choice) {
  if (entry.engine === "copilot") return "Auto model";
  const { model, effort } = pickedOf(entry, choice);
  if (!model && choice.model) return choice.model; // saved, and its engine has not listed its models
  if (!model?.id && !effort?.id) return "Default model and effort";
  const level = effort && (effort.id ? `${effort.label} effort` : "default effort");
  return [model.id ? model.label : "Default model", level].filter(Boolean).join(", ");
}

/** What a line offers in place of a start, by its state. */
const FIXES = { install: "How to install", signin: "Sign in", retry: "Try again" };

/** Why `entry` cannot start whatever its room, as { state, why }; null when it can. */
function blocked(entry) {
  if (!entry.installed) return { state: "install", why: "Not installed on this PC" };
  if (entry.signedOut) return { state: "signin", why: entry.signedOut };
  if (entry.waiting) return { state: "wait", why: entry.waiting };
  if (entry.failed) return { state: "retry", why: entry.failed };
  return null;
}

/**
 * `entry`'s line in the list, on the choice saved for it (`want`): { id, engine,
 * name, state, on, why, fix, room, args }. `state` is "go" (a click starts `args`),
 * "out" (no room), "wait", or what puts it right: "install", "signin", "retry".
 */
export function lineOf(entry, want = null) {
  const { id, engine, name } = entry;
  const line = { id, engine, name, why: "", fix: "", args: null };
  const stop = blocked(entry);
  if (stop) return { ...line, ...stop, on: "", fix: FIXES[stop.state] ?? "", room: null };
  const choice = choiceOf(entry, want);
  const { model } = pickedOf(entry, choice);
  // agy's room is that of the model's own quota group; every other engine has one pool.
  const room = engine === "agy" && model ? model.room : entry.room;
  const out = room?.spent || (engine === "agy" && !model);
  return { ...line, state: out ? "out" : "go", on: choiceWords(entry, out && engine === "agy" ? choiceOf(entry, want, { spent: true }) : choice), room, args: out ? null : launchArgs(entry, choice) };
}

const PLACE = { go: 0, out: 1 };

/**
 * The list, from the wall's saved `prefs` ({ default, last, choices }): first
 * the default, which is your choice in Settings, else the engine last started,
 * else the first that can start; then what can start, what is out and what is
 * not set up, each in the gauge's engine order. A default that cannot start
 * is passed over, so Enter starts something whenever anything can; one still
 * being asked about keeps its place, so Enter never starts another for it.
 */
export function linesOf(entries, prefs = {}) {
  const order = (l) => HARNESS_ORDER.indexOf(l.engine);
  const place = (l) => PLACE[l.state] ?? 2;
  const lines = entries.map((e) => lineOf(e, prefs.choices?.[e.id])).sort((a, b) => place(a) - place(b) || order(a) - order(b));
  const first = [prefs.default, prefs.last].map((id) => lines.find((l) => l.id === id && (l.state === "go" || l.state === "wait"))).find(Boolean);
  return first ? [first, ...lines.filter((l) => l !== first)] : lines;
}

/** A model and an effort as Settings' row holds them, one value: "opus max"; no id holds a space. */
export const valueOf = (model, effort) => `${model ?? ""} ${effort ?? ""}`;
/** The choice `value` stands for on `entry`; "" is what the engine starts on by itself. */
const readValue = (entry, value) => {
  const [model, effort] = value ? value.split(" ") : [];
  if (!entry.models.length) return { model: model || null, effort: effort || null }; // as saved: nothing to hold it against
  return choiceOf(entry, value ? { model, effort } : null, { spent: true });
};
/** `choice` as `entry`'s row holds it: "" when the engine starts on it by itself. */
const heldOf = (entry, choice) => {
  const value = valueOf(choice.model, choice.effort);
  const own = choiceOf(entry, null, { spent: true });
  return value === valueOf(own.model, own.effort) ? "" : value;
};

/** `value` on `entry`'s row in words, for a reset. */
export const valueWords = (entry, value) => choiceWords(entry, readValue(entry, value));

/** set_new_session_choice's arguments for `value` on `entry`'s row: nulls keep nothing. */
export function choiceArgs(entry, value) {
  const choice = readValue(entry, value);
  const { model = null, effort = null } = heldOf(entry, choice) ? launchArgs(entry, choice) : {};
  return { id: entry.id, model, effort };
}

const HOW = {
  install: (step) => `. To install it, run in a terminal: ${step}`,
  signin: (step) => `. Sign in under Accounts, or in a terminal: ${step}`,
};

/** `entry`'s row in Settings, on the choice saved for it: the page's view, its lists in `parts`. */
export function setupOf(entry, want = null) {
  const choice = choiceOf(entry, want, { spent: true });
  const { model } = pickedOf(entry, choice);
  const stop = blocked(entry);
  const step = FIX_STEPS[entry.engine]?.[stop?.state];
  const left = (entry.groups ?? []).filter((g) => g.left).map((g) => `${g.label} ${g.left}.`).join(" ");
  const lists = [
    { id: "model", label: "Model", value: choice.model, options: entry.models.map((m) => ({ value: m.id, label: m.label, group: m.group })) },
    { id: "effort", label: "Effort", value: choice.effort, options: (model?.efforts ?? []).map((e) => ({ value: e.id, label: e.label })) },
  ];
  // With no models listed the saved choice still counts as a change, so a reset reaches it.
  const kept = want?.model || want?.effort ? valueOf(want.model, want.effort) : "";
  const value = model ? heldOf(entry, choice) : kept;
  return {
    label: entry.name,
    description: `${entry.accountLabel}.${left && ` Left now: ${left}`}${entry.engine === "copilot" ? " Auto picks a model for each task, so there is nothing to set." : ""}`,
    note: stop ? `${stop.why}${step ? HOW[stop.state](step) : ""}` : "",
    value,
    disabled: !model && !value,
    parts: lists.filter((p) => p.options.length),
  };
}
