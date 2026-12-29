// The settings page's rows. Rows are data, not markup: a setting is added by
// adding a row here.
//
// A row either talks to the app itself (`read`, `write`, both through
// `invoke`) or is bound to state the wall holds (`bind`: the density, the
// layout, the cast, the meter, its background, what a new session starts on). A
// bound row has no commands of its own: the wall hands the page the one
// function that applies the change, so the two can never drift.
//
// What a row shows comes from what its command returned, through `view`
// (default: the value as it is): { value, label?, disabled?, note?,
// options? }. A read that fails hides the row; the app refuses the commands
// of a setting this system lacks (Ping off Windows).
//
// `fallback` is the app's own default: a row whose value differs is marked as
// changed and offers a way back. `stage` names the part of the live preview
// (fleet/stage.js) the row changes, lit while the row is in use. `works`
// marks a setting that changes how the app works, not how it looks: Reset all
// names those apart. `after` names the rows that move this one, so a reset of
// one of them reaches this one too, once they have their values; `undoAfter`,
// the rows an Undo puts back before it. `undoTo: "start"`: an Undo gives it what
// it held before the reset began, not what the others had made of it by its turn.
// `lands(invoke)`: what it will hold once those in `after` have their defaults.
// `settled(invoke, raw)`: for a write the app goes on with once it has answered `raw`, resolves true
// when that has ended: the page then reads the row again.
// `phone`: the phone wall's Settings offers the row too (fleet/phonelook.js), starting at `start`,
// else as the PC's, and `without` the choices a phone has no use for.

import { DARK, LIGHTS } from "../fleet/palette.js";
import { STEP as OPACITY_STEP } from "../opacity.js";
import { ZOOM_MAX_LEVEL, ZOOM_MIN_LEVEL, scaleAt } from "../zoom.js";

/** `why`: one line under the heading, what the section does for you or the agents. `words`: what else you might call it; each finds the whole section. */
export const SECTIONS = [
  { id: "appearance", title: "Appearance", words: "display look view screen", why: "How the wall lays out your agents. Nothing here changes how they work." },
  { id: "characters", title: "Characters", words: "avatars portraits art cast", why: "The cast your agents wear, so you know each one at a glance." },
  { id: "meter", title: "Meter", words: "limits quota gauge", why: "Your usage limits, floating over whatever you are doing." },
  { id: "accounts", title: "Accounts", words: "providers subscriptions plans login sign in out", why: "Who your tools are signed in as, and which accounts your meter shows. Your agents keep using a hidden one, and its limits still count." },
  { id: "voices", title: "Voices", words: "audio sounds speech speak mute notifications alerts", why: "Which agents you hear, and what calls you back when one needs you." },
  { id: "sessions", title: "Sessions", words: "launch engine", why: "What a new session starts on, and the folder it wakes up in. Higher effort thinks longer and uses more of your limit." },
  { id: "files", title: "Files", words: "documents tasks", why: "The two lists your agents keep for you, as markdown you own." },
  { id: "system", title: "System", words: "computer general", why: "When klepsydra runs, what changed in it, and where else you can see the wall." },
];

/** The mode ids and labels of src-tauri/fleet/src/voices.rs VOICES, in its order. */
export const VOICE_MODES = [
  { value: "heph", label: "Orchestrator only" },
  { value: "everyone", label: "Everyone" },
  { value: "off", label: "Off" },
];

/** The sizes of a view (fleet/density.js DENSITIES). */
const SIZES = [
  { value: "auto", label: "Auto" },
  { value: "comfortable", label: "Comfortable" },
  { value: "compact", label: "Compact" },
];

/** The wall's layouts (rooms.js LAYOUTS), each with a line for its card. */
export const NEEDS_LAYOUTS = [
  { value: "B", label: "Two rooms", hint: "One at a time" },
  { value: "D", label: "Inbox and Floor", hint: "Side by side" },
  { value: "E", label: "Amber Door", hint: "Slides over from the right" },
];

/** Palettes as the picker's cards; `words` tells a light twin from its dark one where no card does. */
const offer = (palettes) => palettes.map((p) => ({ value: p.id, label: p.name, ...(p.light && p.hue !== undefined && { words: `Light ${p.name.toLowerCase()}` }) }));

/** A place as a reset's question and its button say it; one that is not home, the meter's own words say (`placeSaid` in fleet/meterhand.js). */
const spotWords = (value) => (value === "home" ? "its home" : "where it is");

/**
 * The settings: a new one is a row here, and the page draws it, as the phone's sheet does where the row says `phone`.
 * @part Setting: anything a person sets and the app keeps. Not: what one view remembers for itself, such as a drawer's width.
 */
export const ROWS = [
  {
    id: "palette",
    section: "appearance",
    label: "Palette",
    description: "One colour tints every surface, dark or light. What calls you keeps its own.",
    words: "dark light mode colors colours themes hue tint",
    control: { type: "cards", art: "palette", dial: true, options: offer(DARK), lights: offer(LIGHTS) },
    bind: "palette",
    // None chosen: the character set's own palette, else warm gray.
    fallback: null,
    stage: "palette",
    phone: {},
  },
  {
    id: "card_density",
    section: "appearance",
    label: "Agents density",
    description: "How large the cards are. Auto shows the largest that fit.",
    words: "card size spacing comfortable compact",
    control: { type: "seg", options: SIZES },
    bind: "density",
    fallback: "auto",
    stage: "cards",
    phone: { label: "Density", start: "comfortable", without: ["auto"] }, // one for both views; a phone scrolls: nothing for Auto to fit
  },
  {
    id: "streams_density",
    section: "appearance",
    label: "Timeline density",
    description: "How tall the Timeline's streams are. Auto turns them compact once they would scroll.",
    words: "stream size today spacing comfortable compact",
    control: { type: "seg", options: SIZES },
    bind: "streams",
    fallback: "auto",
  },
  {
    id: "needs_layout",
    section: "appearance",
    label: "Needs you layout",
    description: "Where the asks waiting on you sit beside your agents.",
    control: { type: "cards", art: "layout", options: NEEDS_LAYOUTS },
    bind: "layout",
    fallback: "B",
    stage: "needs",
  },
  {
    id: "drawer_text",
    section: "appearance",
    label: "Side panel text",
    description: "One size for every panel that opens from the right. Ctrl + and Ctrl - change it there too.",
    words: "zoom font size bigger larger smaller drawer ledger open work needs you",
    control: { type: "select" },
    bind: "drawerText",
    fallback: "1",
  },
  {
    id: "character_theme",
    section: "characters",
    label: "Character set",
    description: "Every card, portrait and list changes with it. Voices stay the same.",
    control: { type: "cards", art: "cast" },
    bind: "theme",
    fallback: "kourai",
    stage: "cast",
    phone: {},
  },
  {
    id: "character_motion",
    section: "characters",
    label: "Animated characters",
    description: "The orchestrators breathe and look around. Off, everyone is a still portrait.",
    words: "animations motion moving video idle loop static",
    control: { type: "toggle" },
    bind: "motion",
    fallback: true,
    stage: "cast",
    phone: {},
  },
  {
    id: "meter_shown",
    section: "meter",
    label: "Show the meter",
    description: "Hidden, it stops reading your usage. The tray and M on the wall bring it back.",
    control: { type: "toggle" },
    bind: "meter",
    fallback: true,
    undoAfter: ["meter_size", "compact", "meter_spot"], // a hidden meter takes neither
    stage: "meter",
  },
  {
    id: "compact",
    section: "meter",
    label: "Compact",
    description: "One row, low enough to sit inside the taskbar.",
    control: { type: "toggle" },
    read: (invoke) => invoke("get_layout"),
    write: (invoke, compact) => invoke("set_layout_mode", { compact: Boolean(compact) }),
    fallback: false,
    undoAfter: ["meter_size"], // the size reset was the other layout's
    stage: "meter",
  },
  {
    id: "gauge_opacity",
    section: "meter",
    label: "Background",
    description: "At 0% only the text floats over your desktop.",
    control: { type: "range", min: 0, max: 100, step: OPACITY_STEP },
    bind: "opacity",
    fallback: 85,
    stage: "meter",
  },
  {
    id: "meter_size",
    section: "meter",
    label: "Size",
    description: "The meter grows and shrinks as you slide, just as when you scroll on its handle. Each layout keeps its own.",
    words: "scale zoom bigger smaller larger resize",
    control: { type: "range", min: ZOOM_MIN_LEVEL, max: ZOOM_MAX_LEVEL, step: 1, words: (level) => `${Math.round(scaleAt(level) * 100)}%` },
    bind: "meterSize",
    fallback: 0,
    after: ["meter_shown", "compact"],
    lands: (invoke) => invoke("get_zoom", { layout: "full" }),
    stage: "meter",
  },
  {
    id: "meter_spot",
    section: "meter",
    label: "Position",
    description: "Slide along an edge and the meter moves with you, on the screen it is on.",
    words: "move place location left right up down corner",
    control: { type: "spot", words: spotWords },
    bind: "meterSpot",
    fallback: "home",
    after: ["meter_shown", "compact", "meter_size"],
    undoAfter: ["meter_size", "compact"],
    undoTo: "start",
    stage: "meter",
  },
  {
    id: "voices_mode",
    section: "voices",
    label: "Who speaks",
    description: "Agents read out their updates through keryx.",
    control: { type: "seg", options: VOICE_MODES },
    read: (invoke) => invoke("get_voices_mode"),
    write: (invoke, mode) => invoke("set_voices_mode", { mode: String(mode) }),
    settled: async (invoke, raw) => Boolean(raw?.setting) && (await invoke("voices_settled"), true),
    // keryx's live state: no mode selected when none matches it, and why.
    view: (shown) => ({ value: shown?.tick ?? null, note: shown?.says ?? "" }),
    fallback: "heph",
    elsewhere: true, // null is an answer too: keryx set in some other way, which a reset leaves
    stage: "voices",
  },
  {
    id: "ping",
    section: "voices",
    label: "Ping",
    description: "A short chime when an agent needs you or finishes. Handy with voices off.",
    control: { type: "toggle" },
    read: (invoke) => invoke("get_ping"),
    optional: true, // refused where the system has no such thing: no row, not a fault
    write: (invoke, on) => invoke("set_ping", { on: Boolean(on) }),
    fallback: false,
    stage: "ping",
  },
  {
    id: "new_session_default",
    section: "sessions",
    label: "First in the + list",
    description: "It is selected when the list opens, so Enter starts it.",
    words: "default engine new button",
    control: { type: "select" },
    bind: "newSession",
    fallback: "",
    stage: "new",
  },
  {
    id: "launch_folder",
    works: true,
    section: "sessions",
    label: "Starts in",
    description: "A folder on the Linux side. Press Enter to save.",
    control: { type: "text", placeholder: "~" },
    read: (invoke) => invoke("get_launch_folder"),
    write: (invoke, folder) => invoke("set_launch_folder", { folder: String(folder) }),
    fallback: "~",
    stage: "new",
  },
  {
    id: "queue_file",
    section: "files",
    label: "Fleet queue",
    description: "What the agents are working on and what comes next.",
    control: { type: "path", buttonLabel: "Choose…" },
    read: (invoke) => invoke("get_fleet_files"),
    write: (invoke) => invoke("choose_queue_file"),
    // Both files come back from either pick: a new queue file moves the Needs you file beside it.
    shares: "fleet_files",
    view: (files) => ({ value: files?.queue ?? "", note: files?.queueError ?? "" }),
  },
  {
    id: "needs_file",
    section: "files",
    label: "Needs you",
    description: "What the agents are waiting on you for.",
    control: { type: "path", buttonLabel: "Choose…" },
    read: (invoke) => invoke("get_fleet_files"),
    write: (invoke) => invoke("choose_needs_file"),
    shares: "fleet_files",
    view: (files) => ({ value: files?.needs ?? "", note: files?.needsError ?? "" }),
    stage: "needs",
  },
  {
    id: "autostart",
    works: true,
    section: "system",
    label: "Start at login",
    description: "The meter and the wall are there when you sign in.",
    words: "startup boot autostart",
    control: { type: "toggle" },
    read: (invoke) => invoke("get_autostart"),
    write: (invoke, enabled) => invoke("set_autostart", { enabled: Boolean(enabled) }),
    // The app names the row for its system and says when it is held as it is.
    view: (a) => ({
      value: Boolean(a?.on),
      label: a?.label,
      disabled: Boolean(a?.held),
      note: a?.held ? "Held as it is: KLEPSYDRA_NO_AUTOSTART is set." : "",
    }),
    fallback: true,
  },
  {
    id: "whatsnew_mark",
    section: "system",
    label: "What's new",
    description: "A dot on its icon when an install brought changes. Off, they wait there without one.",
    words: "updates changelog release notes changes version",
    control: { type: "toggle", button: "Past updates" },
    bind: "whatsNew",
    fallback: true,
  },
  {
    id: "phone_wall",
    works: true,
    section: "system",
    label: "Phone wall",
    description: "Read the wall on your phone through Tailscale. Nothing can be changed from there.",
    words: "mobile",
    control: { type: "toggle" },
    read: (invoke) => invoke("get_phone_wall"),
    write: (invoke, on) => invoke("set_phone_wall", { on: Boolean(on) }),
    // On but not running (its port was taken) says why, and can still be switched off.
    view: (w) => ({ value: Boolean(w?.on), running: Boolean(w?.running), note: w?.why ?? "" }),
    fallback: false,
    stage: "phone",
  },
];

const SESSIONS = { claude: "Claude Code", agy: "Antigravity", copilot: "Copilot", api: "API" };

/**
 * An account's row in Accounts. These rows come from the readings, not from
 * ROWS: `account` is { id, name, harness, meter }, and the page binds each by
 * its id. One with `meter` false has no reading to show, only its sign-in,
 * and `about` is what it is for where no tool's sessions are.
 */
export const accountRow = ({ id, name, harness, meter = true, about = null }) => ({
  id: `account-${id}`,
  section: "accounts",
  label: name,
  description: about ? about : harness === "github" ? "Used for your repos, pull requests and CI." : `Used by your ${SESSIONS[harness] ?? harness} sessions.`,
  words: "account login sign in out",
  bind: `account-${id}`,
  ...(meter
    ? { words: "show on the meter hide account login sign in out", control: { type: "toggle", says: "Show on the meter" }, fallback: true, stage: "meter" }
    : { control: { type: "none" } }),
});

/**
 * An engine's row in Sessions: the model and effort its sessions start on.
 * These rows come from the engines this PC has (fleet/newsession.js), one a
 * Claude account; Copilot picks its own model, so its row has nothing to set.
 */
export const engineRow = ({ id, engine, name, accountLabel = "", models = [] }) => ({
  id: `engine-${id.replace(":", "-")}`,
  section: "sessions",
  label: name,
  description: "",
  words: ["model effort thinking engine", accountLabel, ...models.flatMap((m) => [m.label, ...m.efforts.map((e) => e.label)])].join(" "),
  bind: `engine-${id}`,
  stage: "new",
  ...(engine === "copilot" ? { control: { type: "none" } } : { control: { type: "selects" }, fallback: "", works: true }),
});

/**
 * Whether `value`, shown on `row`, is not the app's default; false where the row
 * has none, or no value is known. Voices set to a list of sessions outside this
 * app show none too: a reset leaves that list, which no Undo could bring back.
 */
export const changed = (row, value) => "fallback" in row && value !== null && value !== undefined && value !== row.fallback;

const wordsOf = (text) => text.toLowerCase().split(/[^\p{L}\p{N}]+/u).filter(Boolean);

/**
 * The rows that match `query`, ignoring case; all of them for an empty one.
 * Every word asked for must begin a word of the row's label (as shown now,
 * from `labels` by row id), its description, its choices or its `words`, or of
 * its section's title or `words`. So "art" finds the characters, not "Start".
 * Rows found by their label or their section's title come first, then those
 * found by `words`, then the rest.
 */
export function filterRows(rows, query, labels = new Map()) {
  if (typeof query !== "string" || !query.trim()) return rows;
  const asked = wordsOf(query);
  if (!asked.length) return [];
  const ranked = [];
  for (const r of rows) {
    const section = SECTIONS.find((s) => s.id === r.section);
    const has = wordsOf(`${labels.get(r.id) ?? r.label} ${section?.title ?? ""}`);
    const more = [`${r.words ?? ""} ${section?.words ?? ""}`, `${r.description} ${[...(r.control.options ?? []), ...(r.control.lights ?? [])].map((o) => o.label).join(" ")}`];
    const found = () => asked.every((q) => has.some((w) => w.startsWith(q)));
    let rank = 0;
    while (!found() && rank < more.length) has.push(...wordsOf(more[rank++]));
    if (found()) ranked.push({ r, rank });
  }
  return ranked.sort((a, b) => a.rank - b.rank).map(({ r }) => r);
}
