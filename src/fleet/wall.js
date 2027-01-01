// The card wall: a card per Claude Code session, in the reader's order, with
// a way back to its terminal.
import { PINNED_TRANSITION, RINGS, accountsDiffer, arrivalLine, arrivals, bothTones, branchPage, announcements, card, identity, needsFirst, plainText, roleHolder, shouldSlide, startedNeeding, transitionName, statuses, tally } from "./model.js";
import { ORCHESTRATOR_FACES } from "./cast.js";
import { NOTE_MS, OVERLAYS, announcer, createToast, focusLost, press, say, setOff, setWaiting, syncChildren, usable } from "./dom.js";
import { ARM_MS, confirmCopy, createEnder, endAllCopy, endingAnnouncement, endingText, withdrawnText } from "./end.js";
import { asking, isReady, readiness, wrapupAnnouncements, wrapupLines } from "./wrapup.js";
import { demoDayUrl, demoWhatsNew, inTauri, served, subscribe, subscribeTheme, todayLedger } from "./feed.js";
import { DEFAULT_THEME, THEME_LABELS, THEME_SAVE_MS, THEME_WAIT_MS, keeperOf, loadTheme, loadedTheme, themeFile, themeId } from "./theme.js";
import { createDrawer } from "./drawer.js";
import { createWorkDrawer } from "./workdrawer.js";
import { createQueueFile, followNeeds } from "./queuepanel.js";
import { DEFAULT_LAYOUT, createRooms, lanes, pageKey } from "./rooms.js";
import { createClock } from "./clock.js";
import { fillCaps, keyFor, keyRow, keysTo, typingIn, wearKeys } from "./keys.js";
import { createKeySheet } from "./keysheet.js";
import { at as dayAt, fleetDay, replayAt, shiftDay } from "./day.js";
import { safeHref } from "./queue.js";
import { TEXT_SIZES, createEdge } from "./sidepanel.js";
import { showFace } from "./face.js";
import { MAKER_ICONS } from "./icons.js";
import { mark } from "./chipview.js";
import { GOLD, SPEAK_FADE_MS, STILL, Speaker, WAVE, waves } from "./speaking.js";
import { shortLabels, wearAccounts } from "./accountfit.js";
import { idleLoops, loopKind, loopVideo, setFullLoop, setLoop, stillness } from "./idle.js";
import { shareRoom } from "./calm.js";
import { columnsFor, pickFit, stepsFor, leadBlock, placeWall } from "./cardfit.js";
import { autoWords, parseDensity } from "./density.js";
import { barTries, collide, pickBar, rowsOf, slimTries, withPool } from "./barfit.js";
import { createBarGlide } from "./barglide.js";
import { radioGroup } from "./radios.js";
import { createMenuButton, enterMenu, heldEnter, wireMenuKeys } from "./menu.js";
import { liftRows } from "./rowlift.js";
import { refit, STEPS as TIGHT_STEPS } from "./tight.js";
import { carryFit, tighten } from "./tight.js";
import { clearAll, clearLabel, endedIds, igniteNote, wallState } from "./empty.js";
import { wireSplit } from "./split.js";
import { createStillPool } from "./stillpool.js";
import { follow } from "../ipc.js";
import { wireCaption } from "./caption.js";
import { setTip, wireTips } from "./tips.js";
import { resting, setBehind, setCovered } from "./rest.js";
import { backlogView, ciView } from "./ci.js";
import { healthView } from "./health.js";
import { isOld, phoneCounts, taskNow, usageSplit } from "./phonebar.js";
import { createStatus, createUsage } from "./phonetop.js";
import { createWhatsNew, later } from "./whatsnew.js";
import { decoded, fillLeft, fillTold, growFrom, isWholeOf } from "./sessionview.js";
import { createViewSplit } from "./viewsplit.js";
import { createReplayer } from "./replay.js";
import { cutsText } from "./fulltext.js";
import { syncNameWidths } from "./namewidth.js";
import { WAITING, toRows, usageRows } from "../gauge.js";
import { createChat } from "./chatview.js";
import { hiddenRows, toChips } from "./chips.js";
import { wireOpacityPick } from "./opacitypick.js";
import { subscribeOpacity } from "../opacity.js";
import { createMeterHand } from "./meterhand.js";
import { readMode, readStops, syncEntries } from "../gaugeview.js";
import { createLog } from "../log.js";
import { buildEntries, choiceArgs, linesOf, roomWords, setupOf, valueWords } from "./newsession.js";
import { mountSettings, watchKeys } from "./settings.js";
import { engineRow } from "../settings/registry.js";
import { loginsDue, sessionsOn, withSignins } from "./signin.js";
import { WORKERS } from "./stage.js";
import { createLook, createLookSheet } from "./phonelook.js";
import { DEFAULT_PALETTE, hueOf, paletteFor, paletteId, paletteOf, subscribePalette, tokensOf, wear } from "./palette.js";

const FIRST_THEME_MS = 1500; // the longest the first paint waits for the app to name the theme
const TICK_MS = 15_000; // ages re-render between snapshots, as on the gauge
const FACE_PX = 62; // the comfortable --wall-face less twice its --face-inset
const SVG_NS = "http://www.w3.org/2000/svg";
const SEGMENT_FADE_MS = 200; // wall.css .seg.leave
const MARK_ARC = "M 4.5 16 A 11.5 11.5 0 0 1 27.5 16"; // a background-work mark's arc, in a 32 x 18 viewBox
const RESIZE_SETTLE_MS = 100; // Auto measures once a drag pauses, not every frame of it
// What each compact card's name was last measured at (namewidth.js), and a
// count of the fonts that loaded since, which can change every name's width.
const nameWidths = new WeakMap();
let fontsLoaded = 0;
// GitHub's mark (octicon mark-github, 16 px).
const GITHUB_ICON =
  '<svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z"/></svg>';
const BRANCH_ICON =
  '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><circle cx="4" cy="3.5" r="1.8"/><circle cx="4" cy="12.5" r="1.8"/><circle cx="12" cy="5" r="1.8"/><path d="M4 5.3v5.4M12 6.8c0 3-3.5 3-8 4.2"/></svg><span></span>';
// A head and shoulders: the account a session runs on, told apart from the branch beside it.
const ACCOUNT_ICON =
  '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><circle cx="8" cy="5.5" r="2.6"/><path d="M3 14c.6-2.8 2.6-4.2 5-4.2s4.4 1.4 5 4.2"/></svg><span class="visually-hidden">account </span><span></span>';
// A window frame: this session holds the shared Playwright browser open.
const BROWSER_ICON =
  '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><rect x="2" y="3" width="12" height="10" rx="1.5"/><path d="M2 6.5h12M4.5 4.8h.01M7 4.8h.01"/></svg><span>browser</span>';

const TALLY = [
  ["needs", "blocked"],
  ["working", "working"],
  ["done", "done"],
  ["error", "error"],
  ["idle", "idle or ended"],
];

const log = createLog("fleet/wall.js");
const wall = document.getElementById("wall");
const empty = document.getElementById("empty");
const live = document.getElementById("live");
const announce = announcer(live);
const tpl = document.getElementById("card-tpl");
// A note and the Undo window come and go with no paint of their card: it is fitted again in the same frame.
const noteSizes = new ResizeObserver((notes) => {
  tighten(wall, [...new Set(notes.map((n) => n.target.closest(".card")))].filter((c) => c?.parentElement === wall));
  seeAccounts();
});
const counts = document.querySelector(".tally");
const toast = createToast(document.getElementById("room-toast"));
const newButton = document.getElementById("new-session");
const newNote = toast.sink("new");
const bar = document.querySelector(".bar");
const barGlide = createBarGlide(bar);
const startButton = document.getElementById("start-session");
const clearNote = document.getElementById("clear-note");
const clearEnded = document.getElementById("clear-ended");
const emptyTitle = document.getElementById("empty-title");
const limits = document.querySelector(".limits");
const limitRows = limits.querySelector(".limit-rows");

const limitWait = limits.querySelector(".limit-wait");
const usageSheet = served ? createUsage({ limits }) : null;
// New session: the + opens a list of the engines, and one click on a line, or
// Enter on the first, starts a session there. What it lists is already held
// here: room from read_usage, read each minute through the gauge's own toRows
// (the desktop snapshot carries no readings), engines and accounts from the
// launcher, sign-ins from the last check, the default, the last used and each
// engine's model and effort from prefs.json. Opening it asks nobody anything.
let sessions = [];
// The settings page, once it has been opened; what it mirrors tells it of a change.
let settingsController = null;
let latestSnapshot = null; // its usage readings draw the limit gauges
const newMenu = document.getElementById("new-menu");
const newLine = document.getElementById("new-line-tpl");
const USAGE_MS = 60_000; // readings change only as sessions reply
const ns = {
  rows: [],
  engines: null,
  agy: { state: inTauri ? "waiting" : "missing", models: [] },
  prefs: { default: null, last: null, choices: {} },
  enginesError: null,
  signins: null, // the rows of the last sign-in check
  saved: !inTauri, // prefs were read: a line starts on what was saved for it
  ready: !inTauri, // the saved default can be judged: prefs, engines and (when it names agy) agy answered
};

const nsEntries = () => buildEntries({ rows: ns.rows, engines: ns.engines, enginesError: ns.enginesError, agy: ns.agy, signins: ns.signins ?? [], saved: [ns.prefs.default, ns.prefs.last], nowMs: Date.now() });

async function startSession(args) {
  setOff(startButton, true);
  try {
    await press(newButton, newNote, () => window.__TAURI__.core.invoke("launch_session", args ?? {}), "Starting…");
  } finally {
    setOff(startButton, false);
    loadPrefs(); // a launch that started is now the last used
  }
}

/** Fill one line of the list. Its words are its name for a screen reader: engine, what it starts on, room. */
function fillLine(item, line) {
  const mute = line.state === "wait" || line.state === "gone";
  const words = line.fix ? { bold: "", detail: line.fix } : mute ? { bold: "", detail: "" } : roomWords(line.room);
  const say = (part, text) => {
    const el = item.querySelector(part);
    if (el.textContent !== text) el.textContent = text;
  };
  item.dataset.state = line.state;
  say(".new-name", line.name);
  say(".new-on", line.why || line.on);
  say(".new-room b", words.bold);
  say(".new-room span", words.detail);
  setOff(item, mute || line.state === "out");
}

/** The list's lines now, by id: a click acts on what its line says. */
let newLines = new Map();
const readLines = () => {
  const lines = linesOf(nsEntries(), ns.prefs);
  newLines = new Map(lines.map((l) => [l.id, l]));
  return lines;
};
const newList = createMenuButton({
  button: newButton,
  menu: newMenu,
  draw: () => syncChildren(newMenu, readLines(), (l) => l.id, makeLine, fillLine),
  pick(item, close) {
    const line = newLines.get(item.dataset.key);
    if (line.state === "retry") {
      askAgain(line.engine === "agy" ? readAgy : readEngines);
      return;
    }
    close(true);
    if (line.state === "go") startSession(line.args);
    else openFix(line);
  },
});
function makeLine(line) {
  const item = newLine.content.firstElementChild.cloneNode(true);
  item.prepend(mark({ mark: { icon: line.engine } }));
  return item;
}

/** Settings, where the engine of `line` is put right: its account's row with the sign-in button, else its own row, which has the step in words. */
function openFix(line) {
  const account = line.state === "signin" && accountList().find((a) => a.signin && a.harness === line.engine && (line.engine !== "claude" || line.id === `claude:${a.signin.row.account}`));
  if (account) openSettings(`account-${account.id}`, ".si-acts button");
  else openSettings(engineRow(line).id);
}

/** Something the list or its rows in Settings show has changed. An open list keeps its lines where they are and takes new ones at its end, so a click never lands on another; a line whose engine went says so. */
function paintNewSession() {
  setWaiting(newButton, !ns.saved);
  if (newList.shown) {
    const items = [...newMenu.children];
    const fresh = readLines().filter((l) => !items.some((i) => i.dataset.key === l.id));
    for (const item of items) {
      const { key } = item.dataset;
      let line = newLines.get(key);
      // The line that stood for whichever accounts there are becomes the first of them. One that named an account becomes no other.
      if (!line && key === "claude" && (line = fresh.shift())) item.dataset.key = line.id;
      fillLine(item, line ?? { state: "gone", name: item.querySelector(".new-name").textContent, why: "No longer here" });
    }
    for (const line of fresh) {
      const item = makeLine(line);
      item.dataset.key = line.id;
      fillLine(item, line);
      newMenu.append(item);
    }
  }
  settingsController?.syncEngines();
}
newButton.hidden = !inTauri;
wearKeys(newButton, inTauri ? keysTo("new", "agents") : [], "New session");

async function readRows() {
  try {
    ns.rows = toRows(await window.__TAURI__.core.invoke("read_usage"), Date.now());
    accountsChanged();
  } catch (err) {
    log.warnRepeat("read_usage", "read_usage failed, so the + list shows no room", err);
  }
}
async function readEngines() {
  ns.enginesError = null;
  try {
    ns.engines = await window.__TAURI__.core.invoke("engines_status");
  } catch (err) {
    if (!ns.engines) ns.enginesError = `klepsydra could not ask which engines are here: ${err}`;
    log.warnRepeat("engines_status", "engines_status failed, so the + list has every engine as it last knew", err);
  }
}
// agy's models: "not found" alone means not installed; any other failure is
// an error to show, with a retry, never a sign-in.
let agyAsked = null; // the ask on its way, or the last one
const readAgy = () => (agyAsked = askAgy());
async function askAgy() {
  ns.agy = { state: "waiting", models: [] };
  try {
    const models = await window.__TAURI__.core.invoke("agy_models");
    ns.agy = Array.isArray(models) && models.length ? { state: "ok", models } : { state: "error", models: [], error: "Antigravity listed no models." };
  } catch (err) {
    const msg = String(err ?? "");
    ns.agy = /not found/i.test(msg)
      ? { state: "missing", models: [] }
      : /not (logged|signed) in|log ?in required|unauthori[sz]ed/i.test(msg)
        ? { state: "signedout", models: [] }
        : { state: "error", models: [], error: msg || "Antigravity did not list its models." };
  }
}
async function loadPrefs() {
  try {
    ns.prefs = await window.__TAURI__.core.invoke("new_session_prefs");
  } catch (err) {
    log.warnRepeat("new_session_prefs", "new_session_prefs failed, so the + list puts the first engine set up first", err);
  }
  ns.saved = true;
  paintNewSession();
}

/** Save `id` (null: the last used) as the first in the list, for the settings page. */
async function setDefault(id) {
  try {
    await window.__TAURI__.core.invoke("set_new_session_default", { id });
    ns.prefs = { ...ns.prefs, default: id };
  } finally {
    paintNewSession();
  }
}
/** Save `value` as what sessions of `entry` start on, for its row in Settings; the list says so at once. */
async function setChoice(entry, value) {
  const { id, model, effort } = choiceArgs(entry, value);
  try {
    await window.__TAURI__.core.invoke("set_new_session_choice", { id, model, effort });
    const { [id]: _, ...others } = ns.prefs.choices ?? {};
    ns.prefs = { ...ns.prefs, choices: model || effort ? { ...others, [id]: { model, effort } } : others };
  } finally {
    paintNewSession();
  }
}
/** Ask with `read` once more: the list says so meanwhile, never the last failure with its Try again. */
function askAgain(read) {
  const asked = read().then(paintNewSession);
  paintNewSession();
  return asked;
}
let signinStates = ""; // of the last check that had any: the app sends an empty one while the first is on its way
/** The sign-in check answered: an engine set up or signed in to since is asked for again. The first answer is no change, unless the engines could not be asked at the start. */
async function takeSignins(rows) {
  ns.signins = rows;
  paintNewSession();
  if (!rows.length) return;
  const was = signinStates;
  signinStates = JSON.stringify(rows.map((r) => [r.key, r.state, r.account]));
  if (was ? was === signinStates : !ns.enginesError) return;
  const agyIn = rows.some((r) => r.tool === "agy" && r.state === "in");
  // One on its way is waited for: a second would throw its models away.
  const agy = async () => {
    await agyAsked;
    if (ns.agy.state !== "ok") await askAgain(readAgy);
  };
  await Promise.all([askAgain(readEngines), agyIn ? agy() : null]);
}

if (inTauri) {
  const agyRead = readAgy();
  agyRead.then(paintNewSession);
  Promise.all([readRows(), readEngines(), loadPrefs()])
    .then(() => ([ns.prefs.default, ns.prefs.last].includes("agy") ? agyRead : null))
    .finally(() => {
      ns.ready = true;
      paintNewSession();
    });
  setInterval(() => readRows().then(paintNewSession), USAGE_MS);
}
paintNewSession();
startButton.hidden = !inTauri;
// Its answer goes to the bar's note, which stays in view once the empty state gives way.
startButton.addEventListener("click", ignite);

// Starting the orchestrator: fleet recover brings back what a restart stopped or
// starts a fresh orchestrator; the cards show each launch as it lands. It answers in
// the bar's note, which outlives the empty state.
async function ignite() {
  if (startButton.getAttribute("aria-disabled") === "true") return;
  setOff(newButton, true);
  try {
    await press(startButton, newNote, () => window.__TAURI__.core.invoke("recover_fleet").then(igniteNote), "Starting…");
  } finally {
    setOff(newButton, false);
  }
}
// A cleared id stays off the link until the snapshot that drops its card.
let cleared = new Set();
// The phone cards whose Full text is open, by id; a card that leaves drops out.
let openText = new Set();
const toClear = () => endedIds(sessions).filter((id) => !cleared.has(id));
clearEnded.addEventListener("click", () => {
  if (wallState(sessions) !== "ended") return;
  const ids = toClear();
  press(clearEnded, clearNote, () => clearAll(ids, tauri, (id) => cleared.add(id))).then(() => paintEmpty(!empty.hidden));
});
// On the phone (the page came from the phone wall server) only the look and
// the Remote Control link act: wall.css hides every other button there.
// scheme.js, in the head, marks the page `.served` before the first paint.
if (served) navigator.serviceWorker?.register("/sw.js").catch(() => {});
const linkNote = document.getElementById("link");
// The phone's stream is down: what the wall shows may be old, so it says so.
const showLink = (up) => {
  linkNote.hidden = up;
  linkNote.textContent = up ? "" : "Reconnecting: the cards may be out of date";
  status?.link(up);
};
// A phone, upright or on its side: its page scrolls, so nothing is fitted to it.
const phoneNarrow = () => served && matchMedia("(max-width: 600px), (max-height: 500px)").matches;

// The phone's own look, chosen there and saved there, over what the PC sends (phonelook.js).
const look = served ? createLook() : null;
let lookSheet = null;

// The character theme the wall wears: who each voice is and how they look.
let worn = DEFAULT_THEME;
let cast = loadedTheme(worn);
const wallBackdrop = document.getElementById("wall-backdrop");
function updateBackdrop(theme) {
  if (!wallBackdrop) return;
  const bd = theme?.backdrop;
  const motif = bd?.motif || "forge";
  wallBackdrop.dataset.motif = motif;
  // A tinted palette lights the backdrop itself (palette.js); the theme's light is for the two that do not.
  const lit = tokensOf(paletteWorn)["--bg-glow"];
  for (const [name, colour] of [["--bg-glow", bd?.glow], ["--bg-secondary", bd?.secondary]]) {
    if (colour && !lit) wallBackdrop.style.setProperty(name, colour);
    else wallBackdrop.style.removeProperty(name);
  }
}
// The palette every surface wears: the one chosen (the app's word, or a pick
// not saved yet), else the character theme's own.
let paletteChosen = !look || look.follows("palette") ? null : look.worn("palette");
let paletteWorn = DEFAULT_PALETTE;
function wearPalette() {
  paletteWorn = wear(document.documentElement, paletteFor(paletteChosen, cast));
  updateBackdrop(cast);
  clock.repaint();
  settingsController?.sync("palette");
}
let request = null; // the snapshot's wrap-up, while one is shown
let native = false; // the snapshot's flag for a native Linux app, which reaches tmux itself (launch.rs NATIVE)
// The side drawers share the right edge, one open at a time. Docked, one
// narrows the wall, and Auto measures again (its ResizeObserver).
const edge = createEdge({
  saveWidth: (width) => {
    if (inTauri) tauri("set_drawer_width", { width }).catch((err) => log.warnRepeat("drawer_width", "set_drawer_width failed", err));
  },
  onResized: () => showDensity(),
  onText: () => settingsController?.sync("drawer_text"),
  onFull: (on) => clock.cover(on),
  guests: [document.getElementById("room-toast")],
});
const moreButton = document.getElementById("more-open"); // in a narrow window it holds the bar's tools, and takes back the focus theirs would
const ledgerButton = document.getElementById("ledger-open");
const drawer = createDrawer({
  dialog: document.getElementById("ledger"),
  button: ledgerButton,
  standIn: moreButton,
  tab: document.getElementById("ledger-tab"),
  edge,
  sessions: () => sessions,
  cast: () => cast,
  fetchToday: todayLedger,
});
// Open work: the bar's GitHub mark and its drawer, on the same edge.
const work = createWorkDrawer({
  dialog: document.getElementById("work"),
  button: document.getElementById("work-open"),
  edge,
  open: inTauri ? (repo, list) => tauri("open_work_list", { repo, list }) : null,
});
let latest = { state: "empty", cards: [] }; // the last render's, which a deferred sync reads
// The queue file folds under the Agents wall; the phone has no queue file to show.
const queueSection = document.getElementById("queue-file");
// Its height counts in Auto's fit, so opening or showing it re-measures.
// The session that last held the orchestrator's role: the queue file's keeper keeps its name over the
// seconds of a handover when none runs.
let lastHolder = null;
const repaintKeeper = served
  ? null
  : createQueueFile({ section: queueSection, cast: () => cast, holder: () => lastHolder && identity(lastHolder, cast).name, onToggle: () => showDensity(), toast });
// Needs you and Agents: one room each, laid out as the settings pick.
// The water clock: the fleet's day from the app's day logs (history.rs)
// and the cards. The app pushes each change; the phone wall reads /day.json
// while the clock shows. ?at= (or a click on the hours) replays a moment.
const clockRoot = document.getElementById("water-clock");
const PAGE_LOADED_S = Math.floor(Date.now() / 1000);
let dayView = null;
let replay = null; // epoch seconds while replaying, else null
let askedAt = new URLSearchParams(location.search).get("at");
let clockDrawn = 0;
fillCaps(document); // before the rooms, which name the keys of the view they start in
const clock = createClock({
  root: clockRoot,
  log,
  controls: document.getElementById("day-ctl"),
  density: () => (served ? choice : streamsChoice),
  onDensity: () => {
    paintSizes();
    settingsController?.sync("streams_density"); // it names what Auto picked
  },
  bar: served ? null : Object.assign(barGlide, { slim: slimBar, spared: barSpared }),
  // Escape is any drawer's the focus is in, and Needs you's from beside it too.
  keyTaken: (e) => rooms.takesKey(e) || (e.key === "Escape" && Boolean(e.target.closest?.("dialog[open]"))),
  onEscape: () => rooms.paintKeys(),
  onAnswer: inTauri
    ? (id, button, note) => {
        const c = latest.cards.find((x) => x.id === id);
        return press(button, note, () => tauri("jump_to_terminal", { id, name: c?.session ?? "" }));
      }
    : null,
  onReplay: (t) => {
    replay = t;
    drawClock(true);
  },
});
/** The character a face from the day log is in the theme worn now. */
function wornFace(face, id) {
  const w = identity({ session_id: id, face }, cast);
  return { name: w.name, face: w.face, accent: w.accent };
}
/** Redraw the clock while it shows: at once when forced or when who is asking changed, else at most every CLOCK_EVERY_MS. */
const CLOCK_EVERY_MS = 5000;
let clockAsks = ""; // the sessions asking when it was last drawn
function drawClock(force = false) {
  if (!clock.shown) return;
  const asks = sessions.flatMap((s) => (s.status === "needs_you" ? [s.session_id] : [])).join();
  if (!force && asks === clockAsks && Date.now() - clockDrawn < CLOCK_EVERY_MS) return;
  clockAsks = asks;
  clockDrawn = Date.now();
  const nowS = Math.floor(clockDrawn / 1000);
  const fd = fleetDay(dayView, sessions, latest.cards, nowS, null, wornFace);
  // ?at= names a time of the day shown: resolved once that day has arrived.
  if (askedAt !== null && dayView) {
    replay = replayAt(askedAt, fd.window, undefined);
    askedAt = null;
  }
  // The log reaches back 24 h from now: a moment that has left it ends the replay.
  if (replay !== null && replay < fd.window.start) replay = null;
  clock.update(replay !== null ? dayAt(fd, replay) : fd, { replaying: replay !== null });
}
// Now moves on while nothing else changes.
setInterval(() => drawClock(), 60_000);
function readDay() {
  const url = served ? "/day.json" : demoDayUrl(inTauri, location.search);
  if (!url) return;
  fetch(url, { cache: "no-store" })
    .then((res) => (res.ok ? res.json() : null))
    .then((v) => {
      // The sample day moves up to the page's load, as the sample fleet does
      // (both samples end at the same second), so the two keep one clock.
      if (v) dayView = served ? v : shiftDay(v, PAGE_LOADED_S - v.end);
      drawClock(true);
    })
    .catch(() => {});
}
// The app's day feed is followed from the first time the Timeline opens: a wall that
// never shows it takes no day view at all.
let dayFollowed = false;
/** The Timeline drawn, or at rest: left, or under the settings page, where it has no size to lay itself out in. */
function showDay(on) {
  if (!on) {
    clock.hide();
    return;
  }
  clock.show();
  drawClock(true);
  if (inTauri) followDay();
  else readDay();
}
function followDay() {
  if (dayFollowed || !inTauri) return;
  dayFollowed = true;
  follow("day_subscribe", (v) => {
    dayView = v;
    drawClock(true);
  }).catch((err) => {
    dayFollowed = false;
    log.warn("the fleet's day did not follow", { why: String(err) });
  });
}
if (!inTauri && served) setInterval(() => clock.shown && readDay(), 30_000);

// The still pools, one in sight in each view, and the box of small games behind them.
const pool = createStillPool({
  // By the page's mark, as its styles go: one for both views, in the tabs' row, and in the header where the tabs are not, as the gear.
  places: document.documentElement.classList.contains("served") ? {
    tabs: (el) => document.querySelector(".phone-tabs .look-open").before(el),
    bar: (el) => document.querySelector(".lead").prepend(el),
  } : {
    day: (el) => document.getElementById("wc-stage").append(el),
    agents: (el) => document.querySelector(".lead").prepend(el),
    foot: (el) => document.getElementById("main").append(el), // Agents' where its bar has no room to spare (dressBar)
  },
  dialog: document.getElementById("box"),
  box: () => ({
    served,
    cast: () => cast,
    showAsk: bringCard,
    openKeys: () => keySheet.open(),
    onShown: setBehind,
  }),
  failed: (err) => {
    log.warn("the hidden box did not open", { why: String(err) });
    toast.show("The pool is only water right now. Try once more.", { key: "box", error: true });
  },
});

const rooms = createRooms({
  nodes: {
    needsPill: document.getElementById("needs-pill"),
    agentsPill: document.getElementById("agents-pill"),
    tabs: document.getElementById("phone-tabs"),
    room: document.getElementById("needs-room"),
    drawer: document.getElementById("needs"),
    tab: document.getElementById("needs-tab"),
    toast,
    dayPill: document.getElementById("day-pill"),
  },
  tips: wireTips(),
  edge,
  cards: () => latest.cards,
  makeFace: (c) => {
    if (!c.face) return null;
    const img = Object.assign(document.createElement("img"), { className: "ny-face", alt: "", decoding: "async" });
    showFace(img, c.face, c.face2x, 40);
    return img;
  },
  focusCard: bringCard,
  inSight: cardInSight,
  announce,
  showAccount: (id) => openSettings(`account-${id}`),
  invoke: inTauri ? (command, args) => tauri(command, args) : null,
  // The desktop webview opens no new window: the app opens a link the Needs you file holds.
  openLink: (url) => {
    if (inTauri) return tauri("needs_open", { url });
    if (!safeHref(url)?.startsWith("https:")) return Promise.reject(new Error("only an https link opens here"));
    window.open(url, "_blank", "noopener,noreferrer");
    return Promise.resolve();
  },
  savedLayout: (() => {
    // A browser page (not the app or the phone) may name one: ?layout=E, as ?theme= names a cast.
    const asked = !inTauri && !served ? new URLSearchParams(location.search).get("layout") : null;
    if (asked) return asked;
    try {
      return localStorage.getItem("klepsydra.needs.layout") ?? DEFAULT_LAYOUT;
    } catch {
      return DEFAULT_LAYOUT;
    }
  })(),
  saveLayout: (layout) => {
    try {
      localStorage.setItem("klepsydra.needs.layout", layout);
    } catch {
      // A viewer's convenience only; the app keeps it in prefs.json.
    }
    return inTauri ? tauri("set_needs_layout", { layout }) : Promise.resolve();
  },
  // The phone's tab counts the cards under it: none while a wall of ended sessions is folded away.
  countAll: served ? () => (wallState(sessions) === "ended" && !revealed ? 0 : sessions.length) : null,
  // A replay shows the asks of its own moment, not the new one.
  escapeHeld: () => clock.shown && clock.escapeHeld,
  poolShows: () => document.body.classList.contains("streams-calm") && replay == null,
  onLayout: () => {
    render();
    showDensity();
  },
  onView: (view) => {
    showDay(view === "day" && settingsEl.hidden); // a layout picked in Settings can bring it back: it draws on the way out
    showDensity(); // back on the wall: decided before it paints
  },
});

edge.start(); // a drawer left open in a wide window is open again

// The phone wall serves no file: its Needs you lists the sessions blocked on you.
if (served) rooms.updateNeeds({ text: null, calm: true, problem: "Your to-do list stays in the app on the PC; sessions blocked on you show here." });
else followNeeds((view) => rooms.updateNeeds(view));
let before;
let wrapupBefore; // each card's wrap-up line at the last render
let wasSafe = false;
let pending = null; // a card to show once it exists
const speaker = new Speaker();
// Whether the characters stand still: their setting (Settings, Animated characters) or the
// system's reduced motion. The app says the setting once; a page with no app behind it moves.
// The phone's comes with the first snapshot, unless this phone has its own.
const still = stillness(inTauri || look?.follows("character_motion") ? null : look?.worn("character_motion") ?? true);
const loops = idleLoops(document, still, (err, v) => log.warnRepeat("idle_loop", `an idle loop did not play: ${v.currentSrc || "no source"}`, err));
// The app says when other windows cover the wall: its motion rests, its page keeps painting.
if (document.documentElement.classList.contains("own-bar")) {
  const failed = (err) => log.warnRepeat("caption", "the window's own buttons did not reach the app", err);
  wireCaption({ box: document.querySelector(".caption-buttons"), follow, invoke: window.__TAURI__.core.invoke, failed }).catch(failed);
}
if (inTauri) follow("covered_subscribe", (m) => setCovered(m?.covered === true)).catch(() => {});
let speakingEl = null; // the card whose portrait shows the waves
let frameId = 0;
let stillTimer = 0;
let revealed = false; // a focus request named an ended card, so the ended cards show

// The empty state stands in for the wall while nothing runs. With only ended
// cards it still does, and offers to clear them, until a focus request asks
// for one of those cards. Read when a sync runs, never when it was asked for.
const showsCards = () => latest.state === "cards" || revealed;
const visibleCards = () => (showsCards() ? latest.cards : []);

function paintEmpty(quiet) {
  empty.hidden = !quiet;
  wall.hidden = quiet; // it holds no card then
  const n = latest.state === "ended" ? toClear().length : 0;
  clearEnded.hidden = n === 0 || !inTauri;
  setText(clearEnded, n ? clearLabel(n) : "");
}

// Everything session-derived goes in as text; the badge and branch icon are
// markup built from constants.
const setText = (el, text) => {
  el.textContent = text ?? "";
};
// A tool's name may break only after its own "_", "-" or "." (a <wbr>, no text of its own), never
// mid-word: one line keeps it whole or cut, and beside a figure it wraps there (wall.css).
const setBreakable = (el, text) => {
  const value = text ?? "";
  if (el.dataset.text === value) return;
  el.dataset.text = value;
  el.replaceChildren(...value.split(/(?<=[_.-])/).flatMap((part, i) => (i ? [document.createElement("wbr"), part] : [part])));
};
const show = (el, text) => {
  el.hidden = !text;
  setText(el, text);
};

function paint(el, c) {
  // A repaint must not cut the pulse or the arrival short.
  const playing = ["pulse", "arriving"].filter((cls) => el.classList.contains(cls)).map((cls) => ` ${cls}`).join("");
  el.className = `card${c.orchestrator ? " orchestrator" : c.dim ? " dim" : ""}${c.slim ? " slim" : ""} tone-${c.tone}${c.ask ? " asking" : ""}${c.figure ? " has-figure" : ""}${c.figure?.stand ? " has-stand" : ""}${c.loop ? " has-loop" : ""}${c.actions.menu ? " has-menu" : ""}${openText.has(c.id) ? " open-text" : ""}${playing}`;
  el.dataset.motif = c.motif || "burst";
  el.style.viewTransitionName = c.orchestrator ? PINNED_TRANSITION : transitionName(c.id);
  el.setAttribute("aria-label", c.label);
  paintRing(el, c);
  showFace(el.querySelector(".face"), c.face, c.face2x, FACE_PX);
  setText(el.querySelector(".name"), c.name);
  setText(el.querySelector(".task"), c.task);
  paintBand(el, c);

  const badgeKey = `${c.status}${c.quiet}`;
  if (el.dataset.badge !== badgeKey) {
    el.dataset.badge = badgeKey;
    for (const mark of el.querySelectorAll(".mark")) mark.innerHTML = c.badge;
  }
  const label = el.querySelector(".pill .label");
  if (label.textContent !== c.pill.label) {
    const [state, ...reason] = c.pill.label.split(" \u00b7 ");
    const why = document.createElement("span");
    why.className = "label-why"; // the smallest card shows the state alone
    why.textContent = reason.length ? ` \u00b7 ${reason.join(" \u00b7 ")}` : "";
    label.replaceChildren(state, why);
  }
  setText(el.querySelector(".pill .age"), c.pill.age);
  setText(el.querySelector(".pill .when"), c.pill.when);
  const crewLine = el.querySelector(".crew-line");
  crewLine.hidden = !c.crew && !c.delegate;
  setText(crewLine.querySelector(".count"), c.crew);
  const delChip = crewLine.querySelector(".delegate");
  if (delChip) {
    delChip.hidden = !c.delegate;
    delChip.textContent = c.delegate || "";
    setTip(delChip, c.delegate && `Delegated to ${c.delegate}`);
  }
  crewLine.querySelector(".free").hidden = !c.promptFree;
  const ask = el.querySelector(".ask");
  ask.hidden = !c.ask;
  // Cut short, the line loses its middle: the tool's own name stays in view (wall.css).
  setText(ask.querySelector(".ask-lead"), c.askParts?.[0]);
  setBreakable(ask.querySelector(".ask-keep"), c.askParts?.[1]);
  // Inbox and Floor: a blocked card links to its row in Needs you.
  const toNeeds = ask.querySelector(".to-needs");
  toNeeds.hidden = served || rooms.layout !== "D" || c.status !== "needs_you";
  toNeeds.setAttribute("aria-label", `${c.name} in Needs you`);

  const repo = el.querySelector(".repo");
  const worktree = c.place?.worktree ? [Object.assign(document.createElement("span"), { className: "wt", textContent: ` / ${c.place.worktree}` })] : [];
  repo.replaceChildren(c.place?.repo ?? "", ...worktree);
  // On the desktop the folder name opens the folder; on the phone, its GitHub page.
  const page = c.place?.github ?? null;
  const opens = inTauri && !served && c.place?.folder ? "button" : served && page ? "link" : null;
  if (opens) {
    repo.setAttribute("role", opens);
    repo.tabIndex = 0;
    repo.setAttribute("aria-label", opens === "button" ? `Open ${c.place.repo} folder` : `Open ${c.place.repo} on GitHub`);
  } else {
    for (const a of ["role", "tabindex", "aria-label"]) repo.removeAttribute(a);
  }
  const engineBadge = el.querySelector(".engine-badge");
  if (engineBadge) {
    if (c.engineInfo) {
      const iconSvg = MAKER_ICONS[c.engineInfo.maker] || MAKER_ICONS[c.engineInfo.engine] || "";
      engineBadge.innerHTML = iconSvg;
      engineBadge.hidden = !iconSvg;
      engineBadge.setAttribute("aria-label", c.engineInfo.ariaLabel);
      setTip(engineBadge, c.engineInfo.tooltip, { named: true });
    } else {
      engineBadge.hidden = true;
      engineBadge.innerHTML = "";
      setTip(engineBadge, null);
      engineBadge.removeAttribute("aria-label");
    }
  }
  const gh = el.querySelector(".gh");
  gh.hidden = !page;
  if (!gh.firstChild) gh.innerHTML = GITHUB_ICON;
  if (page) {
    gh.href = page;
    gh.setAttribute("aria-label", `Open ${c.place.repo} on GitHub`);
    setTip(gh, `${c.place.repo} on GitHub`, { named: true });
  } else gh.removeAttribute("href");
  const branch = el.querySelector(".branch");
  branch.hidden = !c.place?.branch;
  if (!branch.firstChild) branch.innerHTML = BRANCH_ICON;
  setText(branch.lastChild, c.place?.branch);
  const tree = branchPage(page, c.place?.branch);
  if (tree) {
    branch.href = tree;
    branch.setAttribute("aria-label", `Open branch ${c.place.branch} on GitHub`);
  } else {
    branch.removeAttribute("href");
    branch.removeAttribute("aria-label");
  }
  const acct = el.querySelector(".acct");
  acct.hidden = !c.showAccount;
  if (!acct.firstChild) acct.innerHTML = ACCOUNT_ICON;
  acct.dataset.full = c.showAccount ? c.account : ""; // accountfit.js picks how much of it shows
  acct.dataset.short = c.accountShort ?? "";
  setTip(acct, c.showAccount && `Account: ${c.account}`, { named: true });
  const browser = el.querySelector(".browser-chip");
  browser.hidden = !c.browser;
  if (c.browser && !browser.firstChild) browser.innerHTML = BROWSER_ICON;
  setTip(el.querySelector(".where"), [`${c.place?.repo ?? ""}${c.place?.worktree ? ` / ${c.place.worktree}` : ""}`, c.place?.branch, c.showAccount ? `on ${c.account}` : null, c.engineInfo?.tooltip, c.browser && !served ? "has the shared browser" : null].filter(Boolean).join(" \u00b7 "));
  const also = c.also.map((t) => Object.assign(document.createElement("li"), { textContent: t }));
  if (c.alsoRest) {
    // The repos past the named ones, as the compact chip names them; Full text names each instead.
    const chip = Object.assign(document.createElement("span"), { className: "also-rest", textContent: c.alsoRest.text });
    chip.setAttribute("role", "img");
    chip.setAttribute("aria-label", c.alsoRest.label);
    setTip(chip, c.alsoRest.label);
    const li = Object.assign(document.createElement("li"), { className: "rest" });
    li.append(chip);
    also.push(li, ...c.alsoPast.map((t) => Object.assign(document.createElement("li"), { className: "past", textContent: t })));
  }
  el.querySelector(".also").replaceChildren(...also);
  const more = el.querySelector(".also-more");
  show(more, c.alsoChip?.text);
  if (c.alsoChip) more.setAttribute("aria-label", c.alsoChip.label);
  else more.removeAttribute("aria-label");
  setTip(more, c.alsoChip?.label);

  show(el.querySelector(".error"), c.error);
  for (const [cls, text] of [["prompt", c.prompt], ["reply", c.reply]]) setText(el.querySelector(`.said .${cls}`), text);
  if (served) paintNamed(el, c);
  paintPlay(el, c);
  show(el.querySelector(".updated"), c.updated);
  paintLedger(el, c);
  const wrap = el.querySelector(".wrapup");
  show(wrap, c.wrapup?.text);
  wrap.dataset.state = c.wrapup?.state ?? "";

  const jump = el.querySelector(".jump");
  jump.dataset.name = c.session ?? "";
  jump.dataset.id = c.id;
  jump.setAttribute("aria-label", c.jumpLabel);
  setTip(jump, c.jump.why);
  show(el.querySelector(".why"), c.jump.why);
  setOff(jump, !c.jump.enabled);
  // Fill for needs-you, a left marker for a character, neither when off (wall.css).
  jump.dataset.kind = c.jumpKind;
  if (c.jumpMark) {
    jump.style.setProperty("--accent", c.jumpMark.color);
    jump.style.setProperty("--mark-w", `${c.jumpMark.width}px`);
  } else {
    jump.style.removeProperty("--accent");
    jump.style.removeProperty("--mark-w");
  }
  const clear = el.querySelector(".clear");
  clear.hidden = !c.clear;
  clear.dataset.id = c.id;
  setOff(clear, false);
  // A Remote Control link, on the phone only: the desktop has its terminal.
  const remote = el.querySelector(".remote");
  remote.hidden = !(served && c.remote);
  if (served && c.remote) {
    remote.href = c.remote;
    remote.setAttribute("aria-label", c.remoteLabel);
  } else remote.removeAttribute("href");
  el.classList.toggle("has-remote", served && Boolean(c.remote));
  const unfold = el.querySelector(".unfold");
  unfold.setAttribute("aria-expanded", String(openText.has(c.id)));
  unfold.setAttribute("aria-label", `Full text, ${c.name}`);
  const menuButton = el.querySelector(".menu");
  menuButton.hidden = !c.actions.menu;
  menuButton.setAttribute("aria-label", c.menuLabel);
  setTip(menuButton, c.menuLabel);
  setOff(menuButton, ender.pending(c.id)); // one pending end per card
}

// A card's play button for keryx's clip of the reply it shows, on the desktop
// and the phone alike: three dots, and off, while keryx makes the clip; Stop
// while one plays, though the card's words have moved on; else gone.
const replayer = createReplayer({
  audio: document.getElementById("reply-audio"),
  app: inTauri,
  invoke: (command, args) => window.__TAURI__.core.invoke(command, args),
  onChange: (id) => {
    const el = [...wall.children].find((n) => n.dataset.key === id);
    const c = cardOf.get(id);
    if (el && c) paintPlay(el, c);
    if (openedFrom === id) refillPortrait();
  },
});

/** What a card's play button is now: one rule for the card and the session's view. */
function playState(c) {
  const playing = replayer.playing(c.id);
  const coming = !playing && c.clipComing;
  return { playing, coming, hidden: !playing && !coming && c.clip === null, label: playing ? c.stopLabel : coming ? c.comingLabel : c.playLabel };
}

/** Show or hide a play button; one that goes with the focus on it hands that to the first of `next` that can take it. */
function showPlay(button, hidden, ...next) {
  const held = document.activeElement === button;
  button.hidden = hidden;
  if (held && !usable(button)) next.find(usable)?.focus({ preventScroll: true });
}

/** The look and the words of a round play button. */
function dressPlay(play, { playing, coming = false, label, tip = label }) {
  play.classList.toggle("playing", playing);
  play.classList.toggle("coming", coming);
  setOff(play, coming);
  play.setAttribute("aria-label", label);
  setTip(play, tip);
}

function paintPlay(el, c) {
  const play = el.querySelector(".play");
  const now = playState(c);
  dressPlay(play, now);
  showPlay(play, now.hidden, el.querySelector(".look"), wall); // last: a brief card shows it only while it plays
  el.querySelector(".reply-line").hidden = now.hidden && !c.reply;
}

// The receipt, the partial mark and the guardrail chip share one line, hidden when all are empty.
function paintLedger(el, c) {
  const line = el.querySelector(".ledger-line");
  line.hidden = !c.ledger;
  const receipt = el.querySelector(".receipt");
  receipt.hidden = !c.ledger?.full;
  receipt.classList.toggle("warn", Boolean(c.ledger?.warn));
  setText(receipt.querySelector(".r-full"), c.ledger?.full);
  setText(receipt.querySelector(".r-short"), c.ledger?.short);
  setTip(receipt, c.ledger?.why ? `${c.ledger.full}\n${c.ledger.why}` : c.ledger?.full);
  const partial = el.querySelector(".partial");
  show(partial, c.ledger?.partial?.text);
  if (c.ledger?.partial) partial.setAttribute("aria-label", c.ledger.partial.label);
  else partial.removeAttribute("aria-label");
  setTip(partial, c.ledger?.partial?.label);
  const chip = el.querySelector(".chip");
  chip.hidden = !c.ledger?.chip;
  chip.dataset.id = c.id;
  setText(chip.querySelector(".c-short"), c.ledger?.chip?.short);
  setText(chip.querySelector(".c-full"), c.ledger?.chip?.full);
}

// A character's ink for its epithet, in either scheme.
const inkOf = (c) => c.accentInk && `light-dark(${c.accentInkLight}, ${c.accentInk})`;

// The header band: the character's light and figure, epithet, and the crew
// marks (beside a full card's epithet, on a slim card's plinth). Colours ride on
// the card as custom properties.
function paintBand(el, c) {
  for (const [prop, value] of [["--accent", c.accent], ["--accent-ink", inkOf(c)], ["--accent-light", c.accentLight]]) {
    if (value) el.style.setProperty(prop, value);
    else el.style.removeProperty(prop);
  }
  const epithet = el.querySelector(".epithet");
  epithet.hidden = !c.epithet;
  setText(epithet.lastElementChild, c.epithet);
  setText(el.querySelector(".herald-name"), c.name);
  setText(el.querySelector(".herald-epithet"), c.epithet);
  const look = el.querySelector(".look");
  look.hidden = false; // the keyboard's way into the session view, on a card with no picture too
  look.dataset.id = c.id;
  look.setAttribute("aria-label", `Open ${c.name}'s session`);
  setTip(look, `Open ${c.name}'s session`);
  const figure = look.querySelector(".figure");
  // A full card shows the whole figure (its stand, by the display's scale); a slim one the half figure.
  const stand = c.figure?.stand ?? null;
  const whole = stand && !c.slim;
  const srcset = whole && !shownFit?.grown ? `${stand.src1x} 1x, ${stand.src} 2x` : null; // grown, a figure is larger than the small copy
  if (figure.getAttribute("srcset") !== srcset) {
    if (srcset) figure.srcset = srcset;
    else figure.removeAttribute("srcset");
  }
  const src = c.figure ? (whole ? stand.src : c.figure.src) : null;
  if (src && figure.getAttribute("src") !== src) figure.src = src;
  else if (!src) figure.removeAttribute("src");
  const heads = [
    ["--head-x", c.figure?.head[0]],
    ["--head-y", c.figure?.head[1]],
    ["--stand-a", stand?.aspect],
    ["--stand-hx", stand?.head[0]],
    ["--stand-hy", stand?.head[1]],
  ];
  for (const [prop, value] of heads) {
    if (value === undefined) el.style.removeProperty(prop);
    else if (el.style.getPropertyValue(prop) !== String(value)) el.style.setProperty(prop, value); // a repaint writes nothing unchanged
  }
  paintLoop(el, look, c);
  const marks = el.querySelector(".marks");
  const key = `${c.marks.kinds.join(" ")}|${c.marks.more}`;
  if (marks.dataset.key !== key) {
    marks.dataset.key = key;
    marks.replaceChildren(
      ...c.marks.kinds.map((kind) => {
        const svg = document.createElementNS(SVG_NS, "svg");
        svg.setAttribute("viewBox", "0 0 32 18");
        svg.innerHTML = `<path class="${kind}" d="${MARK_ARC}"/>`;
        return svg;
      }),
      ...(c.marks.more > 0 ? [Object.assign(document.createElement("b"), { textContent: `+${c.marks.more}` })] : []),
    );
  }
  if (c.ringColor) marks.style.setProperty("--crew", bothTones(c.ringColor));
  else marks.style.removeProperty("--crew");
}

// A character with an idle loop stands in its figure's place, at the
// same framing (its stand): a cut-out on a video with alpha, in the copy this browser draws.
const LOOP_KIND = loopKind();
function paintLoop(el, look, c) {
  let video = look.querySelector("video.loop");
  if (!c.loop) {
    if (video) {
      loops.drop(video);
      video.remove();
    }
    return;
  }
  video ??= look.appendChild(loopVideo());
  pointLoop(video, c.loop, Number(video.dataset.px) || 0); // the size showDensity last measured
}

// The one way a character's loop gets its copy: then the controller plays it or rests it (after
// the card's class: a card that just turned dim rests). A new copy loads, which pauses the video.
// Standing still it has no source, only its poster: Chromium loaded the preview's videos whole
// although none might play (measured 12-22), whatever `preload` says.
function pointLoop(video, loop, px) {
  const moves = LOOP_KIND !== null && !still.matches;
  setLoop(video, loop, moves ? LOOP_KIND : null, px);
  if (moves) loops.watch(video);
}

// One arc per piece of background work, drawn for the density on screen.
// Arcs past the new count fade out; new ones fade in; the rest take their new
// place at once.
function paintRing(el, c) {
  const ring = c.rings[shown] ?? c.rings.comfortable;
  const g = RINGS[shown] ?? RINGS.comfortable;
  const crew = el.querySelector(".ring .crew");
  const track = el.querySelector(".ring .track");
  track.setAttribute("r", g.r);
  track.setAttribute("stroke-width", g.shell);
  el.querySelector(".ring").classList.toggle("busy", ring.segments.length > 0);
  if (c.ringColor) crew.style.setProperty("--crew", bothTones(c.ringColor));
  else crew.style.removeProperty("--crew");
  const drawn = [...crew.children].filter((p) => !p.classList.contains("leave"));
  ring.segments.forEach((seg, i) => {
    let path = drawn[i];
    if (!path) {
      path = document.createElementNS(SVG_NS, "path");
      path.classList.add("seg", "enter");
      path.addEventListener("animationend", () => path.classList.remove("enter"), { once: true });
      crew.append(path);
    }
    path.classList.toggle("agent", seg.kind === "agent");
    path.classList.toggle("shell", seg.kind === "shell");
    path.setAttribute("d", seg.d);
    path.setAttribute("stroke-width", seg.width);
  });
  for (const path of drawn.slice(ring.segments.length)) {
    if (reducedMotion()) path.remove();
    else {
      path.classList.add("leave");
      setTimeout(() => path.remove(), SEGMENT_FADE_MS);
    }
  }
  show(el.querySelector(".more"), ring.more > 0 ? `+${ring.more}` : null);
}

// The usage-limit gauges: the desktop gauge's rows, drawn by its own code,
// for a snapshot that carries readings (the phone server's).
function paintLimits(now) {
  const all = usageRows(latestSnapshot, now);
  // An account hidden from the meter is hidden here too; with all of them hidden, so is the block.
  const kept = all?.filter((r) => !r.hidden);
  limits.hidden = all === null || (all.length > 0 && kept.length === 0);
  if (all === null) return;
  // A spent week hides its account's session row, as on the gauge strip.
  const hidden = hiddenRows(kept);
  const rows = kept.filter((r) => !hidden.has(r));
  limitWait.hidden = rows.length > 0;
  limitWait.textContent = WAITING;
  const look = { compact: true, stops: readStops(), mode: readMode() };
  if (!usageSheet) {
    syncEntries(limitRows, rows, look, true);
    return;
  }
  // The phone's page shows the account in use, and its sheet every one.
  const split = usageSplit(rows, roleHolder(sessions), now);
  for (const [list, some] of [[limitRows, split.now], [usageSheet.rows, split.all]]) {
    syncEntries(list, some, look, true);
    some.forEach((r, i) => list.children[i].toggleAttribute("data-old", isOld(r, now)));
  }
  usageSheet.paint(split.all.length > split.now.length);
}

/** A count that Compact's slim bar shows without its word says it in a tooltip. */
function tipTally() {
  for (const span of counts.children) setTip(span, isSlim() && (span.matches(".t-working") || bar.dataset.tuck !== "none") ? span.textContent : "");
}
function paintTally() {
  if (served && seenIds === null) return; // no snapshot yet: nothing is known, not even that it is calm
  const t = tally(sessions);
  const phone = served ? phoneCounts(t, sessions.filter((s) => s.status === "silent").length) : null;
  const shown = phone ? phone.counts.map((c) => [c.key, c.label]) : TALLY.filter(([key]) => key !== "error" || t.error > 0);
  counts.replaceChildren(
    ...(phone?.still ? [Object.assign(document.createElement("span"), { className: "t-still", textContent: "Still water" })] : []),
    ...shown.map(([key, label]) => {
      const n = phone ? phone.counts.find((c) => c.key === key).n : t[key];
      const span = Object.assign(document.createElement("span"), { className: `t-${key}` });
      span.classList.toggle("is-zero", !n);
      const word = Object.assign(document.createElement("span"), { className: "t-word", textContent: ` ${label}` });
      span.append(Object.assign(document.createElement("b"), { textContent: String(n) }), word);
      return span;
    }),
  );
  tipTally();
}

const reducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

// Arrivals: the ids seen so far (null until the first snapshot seeds
// them), those announced whose card is not built yet, and those built while
// the window was hidden, played once it is shown.
const ARRIVE_STAGGER_MS = 450;
let seenIds = null;
const arriving = new Set();
const heldArrivals = new Set();
// The slide needs the browser's view transitions and a reader who allows motion.
const canSlide = () =>
  typeof document.startViewTransition === "function" && !reducedMotion();
// A transition's pictures lie over the whole page, open dialogs and menus included (#1190). A docked drawer dragged out over the
// whole page is in the way too, while the edge is held.
const viewOpen = () => Boolean(document.querySelector(`${OVERLAYS}, dialog[data-snap='full']`));
/** End `slide` in the frame that a view opens in, before that frame is painted: a drawer that docks beside the wall too, for the
 *  cards were drawn on the whole width. */
function endUnderViews(slide) {
  let over = false;
  const dialogs = () => [...document.querySelectorAll("dialog[open]")];
  const before = new Set(dialogs());
  const look = () => {
    if (over) return;
    if (viewOpen() || dialogs().some((d) => !before.has(d))) slide.skipTransition();
    else requestAnimationFrame(look);
  };
  slide.ready.catch(() => {}); // one that ends before it has begun: nobody waits for it
  slide.finished.catch(() => {}).then(() => { over = true; });
  look();
}

let drawing = null; // resolves once a snapshot's slide has drawn its cards; null when they are drawn
/** Run `then` with the last snapshot's cards on the wall: at once, or when its slide has drawn them. */
const whenDrawn = (then) => (drawing ? drawing.then(then, then) : then());

/** The layout whose lanes the wall wears: the chosen one, none on the phone. */
const wallLayout = () => (served ? null : rooms.layout);

/** A status lane's head on the wall: its name and how many cards it holds. */
function laneHead() {
  const h = document.createElement("h2");
  h.className = "lane-head";
  h.append(Object.assign(document.createElement("span"), { className: "lane-name" }), Object.assign(document.createElement("span"), { className: "lane-count" }));
  return h;
}
function paintLane(el, x) {
  el.dataset.lane = x.lane;
  setText(el.querySelector(".lane-name"), x.label);
  setText(el.querySelector(".lane-count"), String(x.count));
}

// The phone's card titles say what each session is doing now (phonebar.js taskNow); a name that gives way
// to one stays under Full text (`named`).
function paintTasks(cards, holder) {
  cards.forEach((c, i) => {
    const task = plainText(taskNow(sessions[i], sessions[i] === holder));
    if (!task || task === plainText(c.session)) return;
    c.task = task;
    c.named = c.session;
  });
}
function paintNamed(el, c) {
  let line = el.querySelector(".said .named");
  if (!line) {
    line = Object.assign(document.createElement("p"), { className: "named" });
    el.querySelector(".said").prepend(line);
  }
  setText(line, c.named ? `Session: ${c.named}` : "");
}

// A snapshot (`snapshot` = ids that started needing) may slide and pulse; the 15 s tick passes nothing and does neither.
// Returns what the live region should say about the wrap-up since the last render.

function render(snapshot) {
  const started = snapshot ?? new Set();
  const now = Date.now();
  const state = wallState(sessions);
  if (state !== "ended") revealed = false;
  paintTally();
  paintLimits(now);
  const cards = sessions.map((s) => card(s, cast, now, request, native));
  pool.asks(cards.filter((c) => c.status === "needs_you"));
  const twoAccounts = accountsDiffer(cards);
  const holder = roleHolder(sessions);
  if (served) paintTasks(cards, holder);
  if (holder) {
    const passed = ["session_id", "face", "name"].some((k) => holder[k] !== lastHolder?.[k]);
    lastHolder = holder;
    if (passed) repaintKeeper?.();
  }
  const shorts = shortLabels(cards.map((c) => c.account).filter(Boolean));
  for (const c of cards) {
    c.showAccount = twoAccounts && Boolean(c.account);
    c.accountShort = shorts.get(c.account);
    c.orchestrator = c.id === holder?.session_id;
    // A done or resting card folds to a slim band; the orchestrator's keeps its size, whatever its state.
    c.slim = slims(c);
  }
  cardOf = new Map(cards.map((c) => [c.id, c]));
  replayer.keep(new Set(cardOf.keys()));
  latest = { state, cards };
  cleared = new Set([...cleared].filter((id) => cardOf.has(id)));
  openText = new Set([...openText].filter((id) => cardOf.has(id)));
  drawClock();
  const said = wrapupAnnouncements(wrapupBefore, cards);
  wrapupBefore = wrapupLines(cards);
  const r = readiness(sessions, request);
  const safe = Boolean(request) && r.safe;
  if (safe && !wasSafe) said.push(`${r.live ? "Every session is ready" : "Every session has ended"}. Safe to restart`);
  wasSafe = safe;
  const sync = () => {
    const focused = document.activeElement;
    const inside = wall.contains(focused) || empty.contains(focused);
    const visible = visibleCards();
    // A session's first appearance is an event (wall.css .arriving): its
    // figure steps in over the frame and its banner settles into the header.
    // Several at once arrive in turn; a hidden window keeps theirs until shown.
    // A handover is no arrival: the new holder crossfades into the pinned place.
    const pinned = wall.querySelector(":scope > .card.orchestrator")?.dataset.key;
    let turn = 0;
    const make = (c) => {
      const el = tpl.content.firstElementChild.cloneNode(true);
      el.dataset.motif = c.motif || "burst";
      for (const said of el.querySelectorAll(".actions :is(.note, .ending)")) noteSizes.observe(said);
      if (arriving.delete(c.id) && !(c.orchestrator && pinned)) {
        el.style.setProperty("--arrive-at", `${ARRIVE_STAGGER_MS * turn++}ms`);
        if (document.hidden) heldArrivals.add(c.id);
        else el.classList.add("arriving");
      }
      return el;
    };
    paintEmpty(!showsCards());
    // Status lanes: a head before each lane's cards, as the layout groups them;
    // the phone keeps its one column, the orchestrator then needs-you, with no heads to cost it height.
    const laid = lanes(visible, wallLayout());
    wall.toggleAttribute("data-lanes", laid.length !== visible.length && !shownFit?.packed);
    syncChildren(
      wall,
      laid,
      (x) => (x.lane ? `lane:${x.lane}` : x.id),
      (x) => (x.lane ? laneHead() : make(x)),
      (el, x) => (x.lane ? paintLane(el, x) : paint(el, x)),
    );
    for (const id of arriving) if (!cardOf.has(id)) arriving.delete(id); // left before it was ever shown
    const shown = new Set([...wall.children].map((el) => el.dataset.key));
    for (const id of heldArrivals) if (!shown.has(id)) heldArrivals.delete(id); // its card left while the window was hidden
    for (const el of wall.children) if (started.has(el.dataset.key) && !reducedMotion()) el.classList.add("pulse");
    // Moving a card in the DOM drops focus; give it back to what had it.
    if (focused !== document.body && focused?.isConnected && document.activeElement !== focused) focused.focus({ preventScroll: true });
    else if (focused && focused !== document.body && !focused.isConnected) wall.focus({ preventScroll: true }); // its card left
    // The wall gave way to the empty state, or the clear link left: its title takes focus.
    if (inside && focusLost()) [emptyTitle, wall].find(usable)?.focus({ preventScroll: true });
    reconcileActions();
    syncNames();
    loops.prune(); // the loops of cards that left
    syncFullText();
    // Auto looks again when a card arrives or leaves, the orchestrator's role passes, or a card with a loop wakes or rests, not when
    // one's text changes; that pass spaces the rows. Else the rows are spaced here, so a card that
    // changed kind (its row's figures with it) is spaced in this frame, not one late from the
    // wall's ResizeObserver.
    const heroes = [...wall.querySelectorAll(":scope > :is(.card.orchestrator, .card.has-loop:not(.slim))")].map((el) => el.dataset.key);
    const ids = `${visible.map((c) => c.id).join(" ")}|${heroes.join(" ")}|${holder?.session_id ?? ""}|${visible.filter(rests).map((c) => c.id).join(" ")}`;
    if (ids !== lastIds) {
      lastIds = ids;
      showDensity();
    } else {
      seeAccounts();
      liftRows(wall);
      seeAccounts();
      paintFold();
      if (shownFit?.grown && spilling()) showDensity({ settled: true }); // words no step of a card's could hold: they shrink a little
    }
  };
  const was = [...wall.children].map((el) => el.dataset.key).filter((k) => !k.startsWith("lane:"));
  const next = lanes(visibleCards(), wallLayout()).filter((x) => !x.lane).map((c) => c.id);
  // Over the Timeline the cards are out of sight, and a slide of the whole page would shut its open card and hide its glide.
  // Behind an open view they change places with no slide.
  if (shouldSlide(was, next, snapshot) && canSlide() && !clock.shown && !viewOpen()) {
    const slide = document.startViewTransition(() => sync());
    endUnderViews(slide);
    const done = slide.updateCallbackDone.finally(() => {
      if (drawing === done) drawing = null;
    });
    drawing = done;
  } else sync();
  const drawn = sessions;
  whenDrawn(() => rooms.updateSessions(drawn, { snapshot: Boolean(snapshot) })); // it asks which cards are in sight now
  paintWrapup(cards, now);
  return said;
}

// The pulse and the arrival play once; a later repaint must not replay them.
const arrived = (e) => {
  if (e.animationName !== "herald" && e.animationName !== "herald-calm") return;
  const el = e.target.closest(".card");
  if (el) endArrival(el);
};
function endArrival(el) {
  el.classList.remove("arriving");
  el.style.removeProperty("--arrive-at");
}
// The wall's motion rests or moves again, one rule for both events: the page
// hidden or shown, the wall covered or uncovered (rest.js).
const rest = () => {
  wallBackdrop?.classList.toggle("paused", resting());
  if (!resting() && !frameId) drawSpeaking(); // a reply still speaking moves again
};
document.addEventListener("restchange", rest);
document.addEventListener("visibilitychange", () => {
  rest();
  if (document.hidden || !heldArrivals.size) return;
  for (const el of wall.children) if (heldArrivals.has(el.dataset.key)) el.classList.add("arriving");
  heldArrivals.clear();
});
wall.addEventListener("animationend", (e) => {
  e.target.classList?.remove("pulse");
  arrived(e);
});
wall.addEventListener("animationcancel", arrived);

// The session view: a native modal dialog, so focus stays inside it and
// Escape closes it. Focus goes back to the portrait that opened it, or to the
// wall when that card has left.
const portrait = document.getElementById("portrait");
const viewSplit = createViewSplit(portrait);
const chat = createChat({
  view: portrait,
  read: (id, { before, after }) => (inTauri && !served ? tauri("session_chat", { id, before, after }) : Promise.resolve(null)),
  failed: (err, what) => (what === "kept"
    ? log.warnRepeat("kept_replies", "which of a session's replies keryx kept was not read", err)
    : log.warnRepeat("session_chat", "a session's conversation was not read", err)),
  // The replies keryx kept (#1284): in the PC's own window alone, as the conversation is.
  sound: {
    kept: (id) => (inTauri && !served ? tauri("kept_replies", { id }) : Promise.resolve([])),
    button: () => tpl.content.querySelector(".play").cloneNode(true),
    playing: (id, key) => replayer.playing(id, key),
    paint(button, { playing, hidden, words }) {
      const tip = playing ? "Stop this reply" : "Play this reply";
      dressPlay(button, { playing, tip, label: `${tip}: ${words}` });
      showPlay(button, hidden, portrait.querySelector(".view-text"));
    },
    press: (id, kept) => playReply(id, portrait.querySelector(".view-acts .note"), kept),
  },
});
let openedFrom = null;
let pressedOn = null; // what the last press landed on: a click names only where it ended
document.addEventListener("pointerdown", (e) => { pressedOn = e.target; }, true);
// A double click is one click: only its first opens a session view, for it may have shut a dialog that lay over a card.
// And where the first opened or shut a view, the second, landing on what that brought under the pointer, does nothing.
// How fast a double click is, is the system's to say (`detail` counts it), but a key pressed between two clicks makes
// the later one a first again.
let viewAtFirst = null; // whether the view was open at the last first click; null once a key has been pressed since
let firstClick = true; // whether the click under way is a first one, or a key's
document.addEventListener("keydown", (e) => { // a held key's repeats and a bare modifier choose nothing
  if (!e.repeat && !["Alt", "Control", "Meta", "Shift"].includes(e.key)) viewAtFirst = null;
}, true);
document.addEventListener("click", (e) => {
  firstClick = e.detail < 2 || viewAtFirst === null;
  if (e.detail && firstClick) viewAtFirst = portrait.open;
  if (firstClick || viewAtFirst === portrait.open) return;
  e.preventDefault();
  e.stopImmediatePropagation();
}, true);
// Nor is the pair a double click on that: the view's handle would put its first split back.
document.addEventListener("dblclick", (e) => {
  if (!firstClick && viewAtFirst !== portrait.open) e.stopImmediatePropagation();
}, true);
// A character with an idle loop opens as its whole figure moving, muted and
// looping while the portrait is open and motion is allowed; else its first frame stands.
const portraitLoop = Object.assign(loopVideo(), { className: "full full-loop", hidden: true });
portraitLoop.removeAttribute("aria-hidden");
portraitLoop.setAttribute("role", "img");
portrait.querySelector("img.full").after(portraitLoop);
// The card loops' controller plays it while it shows (the portrait open), at rest otherwise,
// and says once of a loop that cannot play. Its sources attach only for a portrait that may
// move, also once motion is allowed or the wall uncovered while it is open.
const mayMove = () => !still.matches && !resting();
const portraitMoves = () => {
  if (!portraitLoop.hidden) refillPortrait();
};
still.addEventListener("change", portraitMoves);
document.addEventListener("restchange", portraitMoves);
function showPortrait(id) {
  const c = cardOf.get(id);
  if (!c || portrait.open || !firstClick) return;
  openedFrom = id;
  // The view gives focus back to what had it: a click on a card's words had put it nowhere.
  const card = cardEl(id);
  if (card && !card.contains(document.activeElement)) card.querySelector(".look").focus({ preventScroll: true });
  portrait.showModal();
  setText(portrait.querySelector(".view-acts .note"), ""); // the last session's
  fillPortrait(c);
  portrait.querySelector(".view-text").scrollTop = 0;
  replayer.shut(); // the last session's, whose close may be told of only now
  chat.open(c);
  const from = reducedMotion() ? null : card?.getBoundingClientRect();
  const first = from && growFrom(from, portrait.getBoundingClientRect());
  if (first) portrait.animate([first, { transform: "none", clipPath: "inset(0 round 14px)" }], { duration: 240, easing: "cubic-bezier(0.2, 0.8, 0.2, 1)" });
}
// The whole of the latest message, read when its card cuts it: once for each message, while its view is open.
// "" says the session's file holds no more of it. A read that failed is asked again by the next snapshot, one that
// brought another message by the next opening (that message's own snapshot is on its way).
let whole = { key: null, text: null };
const wholeKey = (c) => `${c.id}\n${c.messageAt}\n${c.message}`;
function readWhole(c) {
  const key = wholeKey(c);
  if (!c.messageCut || !portrait.open || whole.key === key) return;
  // The same words said anew, as after a prompt sent while the turn runs: they stay whole meanwhile.
  whole = { key, words: `${c.id}\n${c.message}`, text: whole.words === `${c.id}\n${c.message}` ? whole.text : null };
  const mine = whole;
  const asked = served
    ? fetch(`/message/${encodeURIComponent(c.id)}`, { cache: "no-store" }).then((r) => (r.ok ? r.arrayBuffer().then(decoded) : r.status === 404 ? null : Promise.reject(new Error(`HTTP ${r.status}`))))
    : inTauri ? tauri("session_message", { id: c.id }) : Promise.resolve(null);
  asked.then((text) => {
    mine.text = !text ? "" : isWholeOf(c, text) ? text : null;
    if (whole === mine) refillPortrait();
  }, (err) => {
    mine.key = null;
    log.warnRepeat("session_message", "a session's whole message was not read", err);
  });
}
const wholeOf = (c) => (whole.key === wholeKey(c) ? whole.text : null);
function fillPortrait(c) {
  chat.follow(c, (told, copy) => {
    readWhole(told);
    fillTold(portrait, told, wholeOf(told), copy);
  });
  portrait.toggleAttribute("data-bare", !c.full);
  viewSplit.show(Boolean(c.figure?.stand));
  const jump = portrait.querySelector(".view-jump");
  jump.hidden = served;
  jump.setAttribute("aria-label", c.jumpLabel);
  setTip(jump, c.jump.why);
  setOff(jump, !c.jump.enabled);
  const remote = portrait.querySelector(".view-remote");
  remote.hidden = !(served && c.remote);
  if (served && c.remote) {
    remote.href = c.remote;
    remote.setAttribute("aria-label", c.remoteLabel);
  } else remote.removeAttribute("href");
  const play = portrait.querySelector(".view-play");
  const now = playState(c);
  showPlay(play, now.hidden, portrait.querySelector(".view-text"), portrait.querySelector(".close"));
  setText(play, now.playing ? "Stop" : now.coming ? "Voice on its way" : "Play reply");
  setOff(play, now.coming);
  play.setAttribute("aria-label", now.label);
  const img = portrait.querySelector("img.full");
  const full = c.loop?.full ?? null;
  img.hidden = Boolean(full);
  portraitLoop.hidden = !full;
  if (full) {
    setFullLoop(portraitLoop, full, portrait.open && mayMove());
    if (portrait.open) loops.watch(portraitLoop);
    portraitLoop.setAttribute("aria-label", `${c.name}'s portrait`);
  } else {
    loops.drop(portraitLoop); // a theme with no loop for them rests it
  }
  if (!full && img.getAttribute("src") !== (c.full ?? null)) {
    img.removeAttribute("src"); // never the last portrait under this name while the new one loads
    if (c.full) img.src = c.full;
  }
  img.alt = `${c.name}'s portrait`;
  // Alone in a wide view (viewsplit.js), a picture that fills its square has its own colors around it: a scene's, or the one a face or an
  // emblem is drawn on. A cut-out figure stands on the backdrop.
  const scene = full?.poster ?? (c.figure?.stand ? null : c.full);
  if (scene) portrait.style.setProperty("--scene", `url("${new URL(scene, document.baseURI)}")`);
  else portrait.style.removeProperty("--scene");
  if (scene) portrait.dataset.scene = full ? "drawn" : "plain";
  else delete portrait.dataset.scene;
  setText(portrait.querySelector("#portrait-name"), c.name);
  const epithet = portrait.querySelector(".epithet");
  setText(epithet, c.epithet);
  if (c.accentInk) portrait.style.setProperty("--accent-ink", inkOf(c));
  else portrait.style.removeProperty("--accent-ink");
  setText(portrait.querySelector(".voice"), c.voiceTitle);
}
/** Play or stop the reply session `id`'s card shows, or the `kept` one of its conversation; `note` says why one did not play, and so does the promise. */
function playReply(id, note, kept = null) {
  const c = cardOf.get(id);
  if (!kept && (!c || playState(c).hidden)) return;
  if (!kept && playState(c).coming) {
    say(note, `${c.comingLabel}.`); // a finger gets no tooltip
    return;
  }
  return replayer.toggle(id, c?.clip, kept).then((why) => {
    if (!why) return null;
    say(note, why);
    log.warn(`a reply clip did not play: ${why}`, undefined, { session_id: id });
    return why;
  });
}

/** An open portrait shows its card as now painted: a theme switch renames and redraws it. */
function refillPortrait() {
  if (!portrait.open) return;
  if (cardOf.has(openedFrom)) {
    fillPortrait(cardOf.get(openedFrom));
    return;
  }
  // Its card has left: the last words stay to be read, and the conversation's kept replies to be heard.
  fillLeft(portrait);
  chat.paint();
  setOff(portrait.querySelector(".view-jump"), true);
  portrait.querySelector(".view-remote").hidden = true;
  showPlay(portrait.querySelector(".view-play"), true, portrait.querySelector(".view-text"), portrait.querySelector(".close"));
}
portrait.addEventListener("close", () => {
  if (portrait.open) return; // told of late: opened again since
  replayer.shut();
  chat.close();
  const card = [...wall.children].find((el) => el.dataset.key === openedFrom);
  openedFrom = null;
  if (whole.text === null) whole = { key: null, text: null }; // asked for again when next opened
  if (focusLost()) [card?.querySelector(".look"), wall, emptyTitle].find(usable)?.focus();
});
// A click on the backdrop lands on the dialog itself; its content fills the rest.
portrait.addEventListener("click", (e) => {
  if (e.target === portrait) {
    // A selection dragged out of the view ends on the backdrop too: only a press that began there shuts it.
    if (!e.detail || pressedOn === portrait) portrait.close();
    return;
  }
  const c = cardOf.get(openedFrom);
  const note = portrait.querySelector(".view-acts .note");
  if (c && inTauri && !served && e.target.closest(".view-jump")) press(e.target, note, () => tauri("jump_to_terminal", { id: c.id, name: c.session ?? "" }));
  if (c && e.target.closest(".view-play")) playReply(c.id, note);
});

/** Focus a card asked for by name, with nothing left over it: Settings goes before the panels, since it gives back those it shut. */
function bringCard(id, retry = false) {
  rooms.showWall();
  leaveSettings();
  dismissOverlays();
  edge.uncover();
  focusCard(id, retry);
}

/** Whether session `id`'s card is whole on the screen, under the bar: not folded, not scrolled away, the window not minimized. */
function cardInSight(id) {
  const el = cardEl(id);
  if (document.hidden || !el?.checkVisibility()) return false;
  const box = el.getBoundingClientRect();
  return box.top >= bar.getBoundingClientRect().bottom - 1 && box.bottom <= innerHeight + 1;
}

/** Dismiss each dialog, popover and menu open over the page as Escape would, never confirmed; the edge's panels are its own. */
function dismissOverlays() {
  for (const d of document.querySelectorAll("dialog[open]")) {
    if (edge.holds(d)) continue;
    d.close("cancel");
  }
  for (const p of document.querySelectorAll(":popover-open:not(.tip-box)")) p.hidePopover();
  closeMenus();
}

// A request for a card not drawn yet waits one snapshot, and no longer.
function focusCard(id, retry = false) {
  if (!revealed && wallState(sessions) === "ended" && sessions.some((s) => s.session_id === id)) {
    revealed = true;
    render();
  }
  const el = [...wall.children].find((c) => c.dataset.key === id);
  if (!el) {
    pending = retry ? null : id;
    return;
  }
  pending = null;
  if (el.closest("[data-fold]") && !el.checkVisibility()) { // folded with the finished ones: they open
    foldOpen = true;
    showDensity();
  }
  el.scrollIntoView({ block: "center" });
  el.focus({ preventScroll: true });
}


const circles = (svg, cls, n) => {
  if (svg.childElementCount !== n || !svg.firstElementChild?.classList.contains(cls)) {
    svg.replaceChildren(...Array.from({ length: n }, () => {
      const c = document.createElementNS(SVG_NS, "circle");
      c.classList.add(cls);
      c.setAttribute("cx", WAVE.cx);
      c.setAttribute("cy", WAVE.cy);
      return c;
    }));
  }
  return [...svg.children];
};

// Gold waves outside the crew ring of the card that is speaking, paced by the
// line's loudness. Frames run only while someone speaks; under reduced motion,
// or while the wall rests (rest.js), a still ring shows instead, and a timer
// takes it down.
function drawSpeaking() {
  frameId = 0;
  clearTimeout(stillTimer);
  const now = Date.now();
  const f = speaker.frame(now);
  const el = f ? [...wall.children].find((c) => c.dataset.key === f.id) ?? null : null;
  if (el !== speakingEl) {
    speakingEl?.querySelector(".waves")?.replaceChildren();
    speakingEl = el;
  }
  if (!f) return;
  const svg = el?.querySelector(".waves");
  if (svg && (reducedMotion() || resting())) {
    const [ring] = circles(svg, "still", 1);
    ring.setAttribute("r", STILL.r);
    ring.setAttribute("stroke", GOLD);
    ring.setAttribute("stroke-width", STILL.width);
    stillTimer = setTimeout(drawSpeaking, Math.max(0, speaker.endMs + SPEAK_FADE_MS - now) + 1);
    return;
  }
  if (svg) {
    waves(f.level, f.alpha, now).forEach((w, i) => {
      const c = circles(svg, "wave", WAVE.rings)[i];
      c.setAttribute("r", w.r);
      c.setAttribute("stroke", w.color);
      c.setAttribute("stroke-width", w.width);
      c.setAttribute("stroke-opacity", w.opacity);
    });
  }
  frameId = requestAnimationFrame(drawSpeaking);
}

// The phone wears the theme each snapshot names before painting it, so its
// first card is already in that theme, but waits at most THEME_WAIT_MS for
// the theme's file (wearSoon): past that it paints in the theme it wears and
// takes the new one when the file comes. Snapshots are taken in order.
let inbox = Promise.resolve();
function receive(message) {
  if (!served) {
    try {
      take(message);
    } catch (err) {
      notShown(message, err);
    }
    return;
  }
  const theme = Array.isArray(message?.sessions)
    ? () => {
        look.hear("card_density", message.density);
        look.hear("palette", message.palette ?? null);
        look.hear("character_theme", themeId(message.theme));
        look.hear("character_motion", message.motion !== false);
        for (const id of ["card_density", "palette", "character_motion"]) wearLook(id);
        lookSheet?.paint();
        return wearSoon(look.worn("character_theme"), false).then(wornNow);
      }
    : () => null;
  inbox = inbox
    .then(theme)
    .then(() => take(message))
    .catch((err) => notShown(message, err));
}

/** Every snapshot after a render bug fails the same way: its cause once, then a count. */
function notShown(message, err) {
  const n = Array.isArray(message?.sessions) ? message.sessions.length : "no";
  log.errorRepeat("snapshot", `a fleet snapshot (${n} sessions, theme ${message?.theme}) could not be shown`, err);
}

// A bar button hidden while its popover is open takes the popover with it
// (CI and Fleet hide while all is well): nothing stays open with no way back.
function showButton(button, panel, hidden) {
  button.hidden = hidden;
  if (hidden && panel.matches(":popover-open")) panel.hidePopover();
}

// CI watch: the bar's CI button and its popover (ci.js). The phone's view
// comes with each snapshot; the app's through ci_subscribe.
const ciButton = document.getElementById("ci-open");
const ciPanel = document.getElementById("ci");
const status = served
  ? createStatus({
      lead: document.querySelector(".lead"),
      panels: { ci: ciPanel, health: document.getElementById("health"), backlog: document.getElementById("backlog") },
      news: document.getElementById("whatsnew-mark"),
    })
  : null;
function showBacklog(backlog, stale, ageMinutes) {
  if (!status) {
    work.show(backlog, { stale, ageMinutes });
    return;
  }
  const v = backlogView(backlog, { stale, ageMinutes });
  if (!drawnAlready("backlog", [v, backlog?.repos, stale])) status.backlog(backlog, v, stale);
}
// The phone's CI and Fleet views come whole with every snapshot, each with its own time: a list whose words
// are the same is not drawn again, so a link in the sheet keeps the focus and a screen reader its place.
const drawnLists = new Map();
function drawnAlready(key, words) {
  const text = JSON.stringify(words ?? null);
  if (drawnLists.get(key) === text) return true;
  drawnLists.set(key, text);
  return false;
}
function showCi(view) {
  const v = ciView(view);
  showBacklog(view?.backlog, view?.stale, view?.age_minutes);
  showButton(ciButton, ciPanel, v.hidden);
  ciButton.textContent = v.label;
  setTip(ciButton, v.title);
  ciButton.dataset.tone = v.tone;
  ciPanel.querySelector(".ci-title").textContent = v.title;
  ciPanel.querySelector(".ci-note").textContent = v.note;
  const runs = ciPanel.querySelector(".ci-runs");
  const held = runs.contains(document.activeElement) ? document.activeElement.href : null;
  if (!served || !drawnAlready("ci", v.rows)) runs.replaceChildren(
    ...v.rows.map((r) => {
      const li = document.createElement("li");
      // A link on the phone; on the desktop a run's address is its tooltip (the app opens only a session's own GitHub pages).
      const link = r.url && served;
      const head = document.createElement(link ? "a" : "span");
      head.className = "ci-head";
      head.textContent = r.head;
      if (link) Object.assign(head, { href: r.url, target: "_blank", rel: "noopener noreferrer" });
      else setTip(head, r.url);
      const step = Object.assign(document.createElement("span"), { className: "ci-step", textContent: r.step });
      const cause = Object.assign(document.createElement("span"), { className: "ci-cause", textContent: r.cause });
      li.append(head, step, cause);
      return li;
    }),
  );
  if (held !== null && !runs.contains(document.activeElement)) {
    ([...runs.querySelectorAll("a")].find((a) => a.href === held) ?? document.querySelector("#status-sheet .sheet-close"))?.focus();
  }
  status?.ci(v);
}
if (inTauri) follow("ci_subscribe", showCi).catch(() => {});

// Fleet health: the bar's Fleet button and its popover of fleet doctor's checks
// (health.js). The phone's view comes with each snapshot; the app's through health_subscribe.
const healthButton = document.getElementById("health-open");
const healthPanel = document.getElementById("health");
function showHealth(view) {
  const v = healthView(view);
  if (served && drawnAlready("health", v)) return;
  showButton(healthButton, healthPanel, v.hidden);
  healthButton.textContent = v.label;
  setTip(healthButton, v.title);
  healthButton.dataset.tone = v.tone;
  healthPanel.querySelector(".health-title").textContent = v.title;
  healthPanel.querySelector(".health-note").textContent = v.note;
  healthPanel.querySelector(".health-checks").replaceChildren(
    ...v.rows.map((r) => {
      const li = document.createElement("li");
      li.dataset.status = r.status;
      li.append(
        Object.assign(document.createElement("span"), { className: "health-status", textContent: r.statusLabel }),
        Object.assign(document.createElement("span"), { className: "health-check", textContent: r.check }),
        Object.assign(document.createElement("span"), { className: "health-detail", textContent: r.detail }),
      );
      return li;
    }),
  );
  status?.health(v);
}
if (inTauri) follow("health_subscribe", showHealth).catch(() => {});

// What's new (whatsnew.js): the bar's icon and its drawer. The app's view comes
// through whatsnew_subscribe; the phone's snapshot says how much is new, and
// /whatsnew.json holds the list. The phone writes nothing back: that it was
// looked at there stays in its own storage, and hides only its own mark.
const WHATSNEW_SEEN = "klepsydra.whatsnew.seen";
const whatsNewPast = document.getElementById("whatsnew-past");
let whatsNewLook = null; // this page's own look, where no app keeps it
if (served) {
  try {
    whatsNewLook = JSON.parse(localStorage.getItem(WHATSNEW_SEEN));
  } catch {} // no storage, or not ours: the mark shows
}
const whatsNew = createWhatsNew({
  button: document.getElementById(served ? "whatsnew-mark" : "whatsnew-open"),
  dialog: document.getElementById("whatsnew"),
  edge,
  person: (face, id) => identity({ session_id: id, face }, cast),
  host: () => identity(roleHolder(sessions) ?? { session_id: "host", face: ORCHESTRATOR_FACES[0] }, cast),
  stand: (slot, who) => stageLoop(slot, who),
  phone: served,
  open: inTauri ? (pr) => tauri("whatsnew_open", { pr }) : null,
  read: served ? () => fetch("/whatsnew.json", { cache: "no-store" }).then((res) => (res.ok ? res.json() : null)) : null,
  seen: () => whatsNewLook,
  home: () => (served ? whatsNewPast : moreButton),
  looked: (held) => {
    if (inTauri) {
      return tauri("whatsnew_seen", { held }).catch((err) => {
        log.warn("the look at What's new was not kept", err);
        return false;
      });
    }
    whatsNewLook = later(whatsNewLook, held);
    if (!served) return;
    try {
      localStorage.setItem(WHATSNEW_SEEN, JSON.stringify(whatsNewLook));
    } catch {} // no storage: the mark shows again after a reload
  },
});
// Whether the mark is wanted, as the app keeps it: known before any list is, and the moment a choice is saved.
let whatsNewMark = null; // null until the app has said
const setWhatsNewMark = async (on) => {
  await tauri("set_whatsnew_mark", { on });
  whatsNewMark = on;
};
const showWhatsNew = (view) => {
  whatsNew.take(view);
  markMore();
  if (typeof view?.mark === "boolean") whatsNewMark = view.mark;
  whatsNewPast.hidden = !view;
  settingsController?.sync("whatsnew_mark");
};
whatsNewPast.addEventListener("click", () => whatsNew.open(whatsNewPast));
edge.start(); // the one drawer wired after the first call
if (inTauri) follow("whatsnew_subscribe", showWhatsNew).catch((err) => log.warn("whatsnew_subscribe failed, so no What's new shows", err));
else if (!served) demoWhatsNew().then((v) => v && showWhatsNew(v));

function take(message) {
  if (served && "ci" in (message ?? {})) showCi(message.ci);
  if (served && "health" in (message ?? {})) showHealth(message.health);
  if (served && "whatsnew" in (message ?? {})) showWhatsNew(message.whatsnew);
  if (Array.isArray(message?.sessions)) {
    const fresh = message.sessions;
    const got = arrivals(seenIds, fresh);
    seenIds = got.seen;
    const came = new Set(got.arrived);
    for (const id of came) arriving.add(id);
    const said = [
      ...fresh.filter((s) => came.has(s.session_id)).map((s) => arrivalLine(s, cast)),
      ...announcements(before, fresh.filter((s) => !came.has(s.session_id)), cast, Date.now()),
    ];
    const speaking = speaker.update(message.speaking ?? null, Date.now());
    const who = speaking && fresh.find((s) => s.session_id === speaking);
    if (who) said.push(`${identity(who, cast).name} speaking`);
    const started = startedNeeding(before, fresh);
    before = statuses(fresh);
    sessions = served ? needsFirst(fresh) : fresh;
    request = message.wrapup ?? null;
    native = message.native === true;
    latestSnapshot = message;
    said.push(...render(started));
    if (said.length) announce(said.join(". "));
    refillPortrait();
    drawer.refresh();
    if (!frameId) drawSpeaking();
    if (pending) {
      // One snapshot, and no longer: a card that did not come clears nothing off the page.
      const id = pending;
      pending = null;
      if (sessions.some((s) => s.session_id === id)) whenDrawn(() => bringCard(id, true));
    }
  }
  if (typeof message?.focus === "string") {
    // A card asked for (a click on the gauge) shows on the wall, not behind the page;
    // the empty focus that comes with the tray's Settings... and Open wall leaves it be.
    if (message.focus) whenDrawn(() => bringCard(message.focus));
    else focusCard(message.focus);
  }
}

wall.addEventListener("click", (e) => {
  // The desktop webview opens no new window: the app opens the page it has on record.
  const ghLink = inTauri && !served ? e.target.closest(".gh[href], .branch[href]") : null;
  if (ghLink) {
    e.preventDefault();
    const card = ghLink.closest(".card");
    press(ghLink, card.querySelector(".note"), () => tauri("open_github", { id: card.dataset.key, branch: ghLink.classList.contains("branch") }));
    return;
  }
  const menuButton = e.target.closest(".menu");
  if (menuButton) {
    toggleMenu(menuButton);
    return;
  }
  const undo = e.target.closest(".undo");
  if (undo) {
    undoEnd(undo.closest(".card").dataset.key);
    return;
  }
  const toNeeds = e.target.closest(".to-needs");
  if (toNeeds) {
    rooms.showBlocked(toNeeds.closest(".card").dataset.key);
    return;
  }
  const chip = e.target.closest(".chip");
  if (chip) {
    drawer.open(chip.dataset.id, chip);
    return;
  }
  const look = e.target.closest(".look");
  if (look) {
    showPortrait(look.dataset.id);
    return;
  }
  const play = e.target.closest(".play");
  if (play) {
    const card = play.closest(".card");
    playReply(card.dataset.key, card.querySelector(".note"));
    return;
  }
  // Full text opens or shuts in place; nothing else.
  const unfold = e.target.closest(".unfold");
  if (unfold) {
    const card = unfold.closest(".card");
    const id = card.dataset.key;
    if (!openText.delete(id)) openText.add(id);
    card.classList.toggle("open-text", openText.has(id));
    unfold.setAttribute("aria-expanded", String(openText.has(id)));
    tighten(wall, [card]);
    syncFullText();
    return;
  }
  const repoName = e.target.closest(".repo[role]");
  if (repoName) {
    openRepo(repoName);
    return;
  }
  const button = e.target.closest(".jump, .clear");
  if (!button) {
    // Anywhere else on a card opens its session's view, unless the click ended a selection of its words,
    // or the press began on a control and was let go off it, which takes it back. A second quick click
    // selects the word under it by itself, and showPortrait says whether it may open anything.
    const card = e.target.closest(".card");
    const control = (el) => el?.closest?.("a, button, [role]:not(article, [role=img])");
    if (card && !control(e.target) && !(e.detail && control(pressedOn)) && (e.detail > 1 || getSelection()?.isCollapsed !== false)) showPortrait(card.dataset.key);
    return;
  }
  if (!inTauri) return;
  const note = button.closest(".card").querySelector(".note");
  const { invoke } = window.__TAURI__.core;
  if (button.classList.contains("clear")) press(button, note, () => invoke("clear_session", { id: button.dataset.id }));
  else press(button, note, () => invoke("jump_to_terminal", { id: button.dataset.id, name: button.dataset.name }));
});

// Session actions: a menu per card, a confirm step, then an undo window. Only
// the undo window's end (end.js) ends a session.
const tauri = (command, args) =>
  inTauri && window.__TAURI__?.core ? window.__TAURI__.core.invoke(command, args) : Promise.reject("Needs the klepsydra app");
const ender = createEnder({ invoke: tauri });
// Split mode: the wall left, the fleet terminal right (Windows only; split.js).
wireSplit({ button: document.getElementById("split"), note: toast.sink("split"), invoke: tauri, app: inTauri, follow });
const menu = document.getElementById("session-menu");
const dialog = document.getElementById("end-dialog");
const endCancel = dialog.querySelector(".end-cancel");
const endConfirm = dialog.querySelector(".end-confirm");
let menuFor = null; // { id, button } while the menu is open
let confirmFor = null; // { kind, ids, opener, holds } while the confirm dialog is open
let armTimer = 0;
let openedAt = 0;
// End takes a click only once its timer has run and the click came ARM_MS after the opening.
const armed = (e) => endConfirm.getAttribute("aria-disabled") !== "true" && e.timeStamp - openedAt >= ARM_MS;
const cardEl = (id) => [...wall.children].find((c) => c.dataset.key === id) ?? null;
// The What's new mark's switch, known before any list is.
if (inTauri)
  tauri("get_whatsnew_mark")
    .then((on) => {
      whatsNewMark ??= on !== false; // a click or a list that came first is newer
      settingsController?.sync("whatsnew_mark");
    })
    .catch((err) => log.warn("get_whatsnew_mark failed; the switch shows its default", err));

// An open menu keeps the items it opened with, each in its place, so a key or click aimed at one never lands on
// another: an Interrupt that no longer applies is off, and one that newly applies waits for the next opening.
const interruptItem = menu.querySelector('[data-act="interrupt"]');
const syncMenu = () => setOff(interruptItem, !cardOf.get(menuFor.id).actions.interrupt);

function closeMenu(refocus) {
  if (!menuFor) return;
  const { id, button } = menuFor;
  menuFor = null;
  menu.hidden = true;
  button.setAttribute("aria-expanded", "false");
  button.removeAttribute("aria-controls");
  paintFold(); // a finished card kept on the wall by its menu may fold now
  if (refocus && button.isConnected) settleFocus(id, button);
}

function openMenu(button, last = false) {
  const id = button.closest(".card").dataset.key;
  if (!cardOf.get(id)?.actions.menu || button.getAttribute("aria-disabled") === "true") return;
  closeMenu(false);
  menuFor = { id, button };
  interruptItem.hidden = menu.querySelector("hr").hidden = !cardOf.get(id).actions.interrupt;
  syncMenu();
  menu.setAttribute("aria-label", cardOf.get(id).menuLabel);
  menu.hidden = false;
  button.setAttribute("aria-expanded", "true");
  button.setAttribute("aria-controls", menu.id);
  // The list stays inside its own card, never over another card's buttons:
  // below the button where it fits, else above it (the compact corner).
  const at = button.getBoundingClientRect();
  const box = button.closest(".card").getBoundingClientRect();
  const [w, h] = [menu.offsetWidth, menu.offsetHeight];
  const left = Math.max(box.left + 4, Math.min(at.right - w, box.right - w - 4));
  const top = at.bottom + 4 + h <= box.bottom - 4 ? at.bottom + 4 : Math.max(box.top + 4, at.top - h - 4);
  Object.assign(menu.style, { left: `${left}px`, top: `${top}px` });
  enterMenu(menu, last);
}

const toggleMenu = (button) => (menuFor?.button === button ? closeMenu(true) : openMenu(button));

// A card's folder name: the folder in the file manager, or on the phone its GitHub page.
function openRepo(name) {
  const card = name.closest(".card");
  if (name.getAttribute("role") === "link") {
    card.querySelector(".gh[href]")?.click();
    return;
  }
  press(name, card.querySelector(".note"), () => tauri("open_folder", { id: card.dataset.key }));
}

wall.addEventListener("keydown", (e) => {
  const name = e.target.closest?.(".repo[role]");
  if (name && (e.key === "Enter" || e.key === " ")) {
    e.preventDefault();
    openRepo(name);
    return;
  }
  const button = e.target.closest?.(".menu");
  if (!button) return;
  if (heldEnter(e)) e.preventDefault();
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    // Already open (a right click left the focus here): into it as it stands, never opened afresh.
    if (menuFor?.button === button) enterMenu(menu, e.key === "ArrowUp");
    else openMenu(button, e.key === "ArrowUp");
  }
});

wireMenuKeys(menu, closeMenu);

menu.addEventListener("click", (e) => {
  const item = e.target.closest("[data-act]");
  if (!item || !menuFor || item.getAttribute("aria-disabled") === "true") return;
  const { id, button } = menuFor;
  closeMenu(false);
  if (item.dataset.act === "interrupt") {
    press(button, cardEl(id).querySelector(".note"), () => tauri("interrupt_session", { id }), "Interrupting…");
    button.focus({ preventScroll: true });
  } else openEnd(id, button);
});

document.addEventListener("pointerdown", (e) => {
  if (menuFor && !menu.contains(e.target) && !e.target.closest(".menu")) closeMenu(false);
  for (const drop of [more, newList]) if (!drop.has(e.target)) drop.close(false);
});
const closeMenus = () => { closeMenu(false); more.close(false); newList.close(false); };
addEventListener("resize", closeMenus);
addEventListener("scroll", (e) => newMenu.contains(e.target) || closeMenus(), true); // a list longer than its window scrolls itself
addEventListener("blur", closeMenus);

// More, in a window too narrow for the bar's tools: Split and Ledger press the bar's own buttons, and the density is the one setting, of the view on screen.
const moreMenu = document.getElementById("more-menu");
const more = createMenuButton({
  button: moreButton,
  menu: moreMenu,
  backs: () => [ledgerButton, clockRoot], // widened since, the button is gone: a tool it held takes the keyboard
  draw: drawMore,
  pick(item, close) {
    close(true);
    if (item.dataset.density) sizePicked(item.dataset.density);
    else document.getElementById(item.dataset.for).click();
  },
});
function drawMore() {
  for (const item of moreMenu.querySelectorAll("[data-for]")) {
    const tool = document.getElementById(item.dataset.for);
    item.hidden = Boolean(tool.closest("[hidden]")) || usable(tool); // of another view, or in the bar itself
    setOff(item, tool.getAttribute("aria-disabled") === "true");
    const on = tool.getAttribute("aria-pressed") ?? (item.getAttribute("role") === "menuitemcheckbox" && tool.getAttribute("aria-expanded"));
    if (on) item.setAttribute("aria-checked", on);
    if (tool.id === "split") item.textContent = tool.getAttribute("aria-label"); // "waiting" with it
  }
  const ranged = moreMenu.querySelector(".more-ranges");
  ranged.hidden = ![...ranged.children].some((item) => item.dataset.for && !item.hidden);
  const sized = !usable(sizeSwitch); // else the switch itself is in the bar
  for (const part of moreMenu.querySelectorAll("hr, .more-sizes")) part.hidden = !sized;
  for (const item of moreMenu.querySelectorAll("[data-density]")) {
    item.setAttribute("aria-checked", String(item.dataset.density === sizeWorn()));
    if (item.dataset.density === "auto") item.textContent = autoWords(sizeWorn(), sizeShown());
  }
}

// The one confirm dialog, for End on one card and End all ready sessions. `holds()` says whether what it names still stands; a snapshot
// that breaks it closes the dialog as Cancel would. `bulk`: End all ready,
// whose every end still needs its session ready when its window runs out.
function openConfirm(kind, ids, copy, opener, holds = () => true, bulk = false) {
  dialog.dataset.kind = kind;
  dialog.querySelector("#end-title").textContent = copy.title;
  dialog.querySelector(".end-what").textContent = copy.text;
  const list = dialog.querySelector(".end-list");
  const groups = copy.groups ?? [];
  list.hidden = groups.length === 0;
  list.replaceChildren(
    ...groups.flatMap((g) => [
      ...(g.heading ? [Object.assign(document.createElement("h3"), { textContent: g.heading })] : []),
      listOf(g.names),
    ]),
  );
  const warn = dialog.querySelector(".end-warn");
  warn.hidden = !copy.warn;
  warn.textContent = copy.warn ?? "";
  endCancel.textContent = copy.cancel;
  endConfirm.textContent = copy.confirm;
  confirmFor = { kind, ids, opener, holds, bulk };
  dialog.returnValue = "";
  setOff(endConfirm, true);
  clearTimeout(armTimer);
  armTimer = setTimeout(() => setOff(endConfirm, false), ARM_MS);
  openedAt = performance.now();
  dialog.showModal();
  endCancel.focus(); // Enter or Space right after opening cancels
}

const listOf = (names) => {
  const ul = document.createElement("ul");
  ul.append(...names.map((n) => Object.assign(document.createElement("li"), { textContent: n })));
  return ul;
};

const endable = (id) => Boolean(cardOf.get(id)?.actions.menu);

function openEnd(id, opener) {
  if (!endable(id) || ender.pending(id)) return;
  openConfirm("end", [id], confirmCopy(cardOf.get(id)), opener, () => endable(id));
}

// While every live card is ready: the ones klepsydra can end, none already
// ending, and how many ready ones it cannot.
function readyToEnd() {
  if (!request || !readiness(sessions, request).safe) return { ids: [], outside: 0 };
  const live = [...cardOf.values()].filter((c) => c.status !== "ended");
  const ids = live.filter((c) => c.actions.menu && !ender.pending(c.id)).map((c) => c.id);
  return { ids, outside: live.filter((c) => !c.actions.menu).length };
}

function openEndReady() {
  const { ids, outside } = readyToEnd();
  if (!ids.length) return;
  // Every live card still ready, not just the listed ones: a session that arrives unready closes it.
  const stillReady = () => Boolean(request) && readiness(sessions, request).safe && ids.every((id) => endable(id));
  openConfirm("end", ids, endAllCopy(ids.map((id) => cardOf.get(id)), outside), endReadyButton, stillReady, true);
}

endConfirm.addEventListener("click", (e) => {
  if (armed(e)) dialog.close("confirm");
});
endCancel.addEventListener("click", () => dialog.close("cancel"));
dialog.addEventListener("click", (e) => {
  // The backdrop (the body fills the rest), once a double-click's second click is over.
  if (e.target === dialog && armed(e)) dialog.close("cancel");
});
dialog.addEventListener("close", () => {
  if (dialog.open) return; // told of late: a question asked again since is not the one that closed
  clearTimeout(armTimer);
  const what = confirmFor;
  confirmFor = null;
  if (!what) return;
  // Else the reader has moved on since. The gear is where an opener that went away leaves the focus (paintWrapup).
  const free = focusLost() || [what.opener, gear].includes(document.activeElement);
  if (dialog.returnValue !== "confirm") {
    if (free) settleFocus(what.ids[0], what.opener);
    return;
  }
  if (what.kind === "end") for (const id of what.ids) beginEnd(id, what.bulk, free);
});

// Focus back to `first`, else the card (Enter or Space on it does nothing), else the wall or the empty state.
function settleFocus(id, first = null) {
  const card = cardEl(id);
  [first, card, card && foldLine, wall, ledgerButton, moreButton, emptyTitle].find(usable)?.focus({ preventScroll: true });
}

function hideEnding(el, menuOff = false) {
  el.querySelector(".ending").hidden = true;
  el.querySelector(".ending-live").textContent = "";
  setOff(el.querySelector(".menu"), menuOff);
  paintFold();
}

// Whether session `id` still counts as ready for the request shown.
const readyNow = (id) => Boolean(request) && isReady(sessions.find((s) => s.session_id === id), request);

function beginEnd(id, bulk, free) {
  const c = cardOf.get(id);
  const el = cardEl(id);
  if (!c?.actions.menu || !el) return;
  const note = el.querySelector(".note");
  const ending = el.querySelector(".ending");
  const started = ender.start(id, {
    // End all ready ends a session only while it is still ready.
    holds: bulk ? () => readyNow(id) : undefined,
    onSkip: () => {
      const now = cardEl(id);
      if (!now) return;
      hideEnding(now);
      say(now.querySelector(".note"), withdrawnText(c.name));
      paintEndReady();
    },
    onTick: (left) => {
      el.querySelector(".ending-text").textContent = endingText(c.name, left);
    },
    onSend: () => {
      const now = cardEl(id);
      if (!now) return;
      hideEnding(now, true); // the menu stays off until the end call answers
      say(now.querySelector(".note"), `Ending ${c.name}…`, 0);
    },
    onDone: ({ text }) => {
      const now = cardEl(id);
      if (!now) return;
      setOff(now.querySelector(".menu"), false);
      say(now.querySelector(".note"), text);
    },
  });
  if (!started) return;
  say(note, "", 0);
  ending.hidden = false;
  setOff(el.querySelector(".menu"), true);
  el.querySelector(".ending-live").textContent = endingAnnouncement(c.name);
  paintFold(); // out of the line, if it was in it: Undo is on the card
  if (free) el.querySelector(".undo").focus({ preventScroll: true }); // a stray Enter undoes
  paintEndReady();
}

function undoEnd(id) {
  const el = cardEl(id);
  if (!ender.cancel(id) || !el) return;
  hideEnding(el);
  paintEndReady();
  const menuButton = el.querySelector(".menu");
  if (usable(menuButton)) menuButton.focus({ preventScroll: true });
}

// A card that is gone, or whose session ended or left klepsydra's tmux, drops
// its pending end, its open menu and its open dialog; so does a bulk end
// whose session is no longer ready.
function reconcileActions() {
  for (const id of ender.ids()) {
    const endable = cardOf.get(id)?.actions.menu;
    if (endable && ender.holds(id)) continue;
    ender.cancel(id);
    const el = cardEl(id);
    if (!el) continue;
    const focused = el.querySelector(".ending").contains(document.activeElement);
    hideEnding(el);
    if (endable) say(el.querySelector(".note"), withdrawnText(cardOf.get(id).name));
    if (focused) settleFocus(id);
  }
  if (confirmFor && !confirmFor.holds()) dialog.close("cancel");
  if (menuFor) {
    if (cardOf.get(menuFor.id)?.actions.menu) syncMenu();
    else {
      const { id } = menuFor;
      const had = menu.contains(document.activeElement);
      closeMenu(false);
      if (had) settleFocus(id);
    }
  }
}

// While a wrap-up is shown: its count, Stop wrap-up, Safe to restart and End all ready sessions….
// The wall no longer starts one (#1090); the rest leaves with #1092.
const gear = document.getElementById("settings-open");
const wrapNote = toast.sink("wrapup");
const wrapBar = document.querySelector(".wrapup-bar");
const stopButton = document.getElementById("wrapup-stop");
const endReadyButton = document.getElementById("end-ready");
endReadyButton.addEventListener("click", openEndReady);
stopButton.addEventListener("click", () => press(stopButton, wrapNote, () => tauri("cancel_wrapup")));

// Offered in the app while every live card is ready and klepsydra can end
// at least one not already ending.
const paintEndReady = () => {
  endReadyButton.hidden = !inTauri || readyToEnd().ids.length === 0;
};

function paintWrapup(cards, now) {
  const focused = bar.contains(document.activeElement) ? document.activeElement : null;
  const r = readiness(sessions, request);
  wrapBar.hidden = !request;
  document.querySelector(".wrapup-count").textContent = r.text;
  document.querySelector(".wrapup-safe").hidden = !r.safe;
  stopButton.hidden = !inTauri || !asking(request, now);
  paintEndReady();
  // A button that just went away hands focus to the gear, never to the page.
  if (focused && !usable(focused)) gear.focus({ preventScroll: true });
}

// Density: the saved choice, and what is on screen. Auto measures an unseen copy of the wall at each
// size (cardfit.js), so what it picks rests on the real render and never scrolls (#968).
let choice = served ? look.worn("card_density") : "auto";
let streamsChoice = "auto"; // the streams' own (#1122); a phone has one size for both, `choice`
let shown = "comfortable";
let shownBar = -1; // the bar's height the last fit was made under
let shownRoom = ""; // the window's room the last fit was made for: its width less a docked panel, and its height
let measured = null; // the size Auto last measured for that room, for Settings to name; none before it has
let laidHeight = -1; // the wall's height as the last look left it
let laidWidth = -1; // and its width, all that a docked drawer changes where the cards fill the window
let laidUnder = -1; // and the height of what stands under it
const underWall = () => [foldLine, ...standing].reduce((sum, el) => sum + el.offsetHeight, 0);
let [barTall, barWide] = [0, 0]; // the bar's height at the last look, and the window's width then
let shownFit = null; // the last fit: { size, packed, fold, columns, fits }; none before the first look, or on a phone
let foldOpen = false; // the finished cards' line was opened: they show again
let lastIds = "";
let cardOf = new Map(); // the last painted card by id, to redraw rings for a new density
const foldLine = document.getElementById("done-strip");
const standing = [queueSection, document.querySelector('.still-pool[data-in="foot"]')].filter(Boolean); // under the cards, whatever has folded
const TIGHTEST = TIGHT_STEPS.map((_, i) => i + 1).join(" "); // data-tight with every row given up
const SPARE_LINES = 8; // the most lines of a message a card takes from the room to spare

/** A card at rest: done, idle or ended. Slim beside the others on a wall that scrolls; where the cards fill the window it is as large as they are. */
const rests = (c) => !c.orchestrator && (c.dim || c.tone === "done");
const slims = (c) => rests(c) && !shownFit?.grown;
/** Whether a card has more to say than it holds, every step it could give up given (tight.js). */
const spilling = (of = "") => Boolean(wall.querySelector(`:scope > .card[data-past]${of}`));

/** The width the wall has when shown: the window's, less the docked panel (Queue or Ledger). */
const probeWidth = () => innerWidth - edge.dockedWidth();

/** Whether `grid` holds the names of its groups, shown or not. */
const hasGroups = (grid) => Boolean(grid.querySelector(":scope > .lane-head"));

/** Lay `grid` out at fit `f`: its cards' size, columns, whether its groups are named and what has folded; null is the phone's own column. */
function wearFit(grid, f) {
  const set = (name, value) => (value === null ? grid.removeAttribute(name) : grid.getAttribute(name) !== value && grid.setAttribute(name, value));
  grid.dataset.density = f?.size === "comfortable" ? "comfortable" : "compact";
  set("data-fit", f?.size === "brief" ? "brief" : null);
  set("data-fold", f?.fold ? String(Math.min(f.fold, 4)) : null);
  grid.toggleAttribute("data-own-rows", f?.fold >= 5);
  set("data-cols", f?.columns ? String(f.columns) : null); // a phone says a size alone: its columns are the CSS's
  grid.toggleAttribute("data-lanes", !f?.packed && hasGroups(grid));
  if (f?.columns) grid.style.setProperty("--cols", f.columns);
  else grid.style.removeProperty("--cols");
  grid.toggleAttribute("data-fold-open", Boolean(f?.fold) && foldOpen);
  // The app's wall fills its window (cardfit.js); the phone server's page keeps its own.
  set("data-placed", served || !f?.columns ? null : f.grown ? "grown" : f.size === "comfortable" ? null : "filled");
  spareCells(grid);
}

const LEAD_NARROW = 330; // under it his smallest card has no room for his name beside the crest
/** The first card in sight takes the cells to spare, so the grid has no hole: again whenever one folds or comes back. */
function spareCells(grid) {
  const cards = [...grid.children].filter((el) => el.classList.contains("card"));
  const placed = grid.dataset.placed;
  const seen = placed === "filled" ? cards.filter((el) => el.offsetParent !== null || getComputedStyle(el).display !== "none") : cards;
  for (const el of cards) if (el.hasAttribute("data-spare") !== (Boolean(placed) && el === seen[0])) el.toggleAttribute("data-spare");
  if (placed !== "filled") return;
  const cols = Number(grid.dataset.cols);
  const span = leadBlock(seen.length, cols);
  if (grid.style.getPropertyValue("--spare-cols") !== String(span)) grid.style.setProperty("--spare-cols", span);
  grid.toggleAttribute("data-lead-narrow", (probeWidth() / cols) * span < LEAD_NARROW);
}

/** The room the cards have as the wall is dressed, in px of the window: under the bar, over what sits below the wall, less the docked panel. */
function wallRoom(under = [foldLine, ...standing]) {
  const style = getComputedStyle(wall);
  const top = wall.getBoundingClientRect().top + scrollY;
  let below = parseFloat(getComputedStyle(document.body).paddingBottom) || 0; // the narrow page's tabs
  for (const el of under) {
    const box = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    if (box.height) below += box.height + parseFloat(s.marginTop) + parseFloat(s.marginBottom);
  }
  const outside = Math.ceil(top + below);
  return { width: probeWidth() - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight), height: innerHeight - outside, outside };
}

/** Write the placing `p` on the wall for grow.css; `cut` shrinks the words of the first card and of the rest where they need it. */
function wearPlacing(p, outside, cut) {
  const words = (cell, by) => Math.max(1, cell.words * by).toFixed(3);
  const values = {
    "--rows": p.rows, "--gx": `${p.gx}px`, "--gy": `${p.gy}px`, "--over": `${p.over}px`, "--over-n": p.over, "--head": `${p.head}px`, "--foot": `${p.foot}px`, "--outside": `${outside}px`,
    "--spare-cols": p.block[0], "--spare-rows": p.block[1], "--bar-t": p.cell.bar.toFixed(3),
    "--cell-t": words(p.cell, cut.cell), "--cell-fig": p.cell.fig.toFixed(2), "--cell-tall": p.cell.h.toFixed(2),
    "--first-t": words(p.first, cut.first), "--first-fig": p.first.fig.toFixed(2), "--first-art": p.first.art.toFixed(2), "--first-out": p.first.out.toFixed(2), "--first-high": p.first.high.toFixed(2), "--first-line": p.first.past ? 0 : 1, "--first-tall": p.first.h.toFixed(2), "--first-wide": p.first.w.toFixed(2),
  };
  for (const [name, value] of Object.entries(values)) if (wall.style.getPropertyValue(name) !== String(value)) wall.style.setProperty(name, value);
  wall.dataset.cell = p.cell.form;
  wall.dataset.first = p.first.form;
  wall.toggleAttribute("data-split", p.split);
  wall.toggleAttribute("data-low", p.low);
}

/** What placeWall needs to know of the wall: how many cards, and whose picture leads. */
function wallCards() {
  const lead = wall.querySelector(":scope > .card.orchestrator");
  const stand = (prop) => (lead?.matches(".has-stand") && parseFloat(lead.style.getPropertyValue(prop))) || 0;
  return { n: wall.querySelectorAll(":scope > .card").length, lead: Boolean(lead), aspect: stand("--stand-a") || 1, face: stand("--stand-hx") };
}

/**
 * The first card's words, grown past their own size, shrink a little, three steps at most, before its labels lose a line or its place
 * goes (tight.js, steps 2 and 3), and stay as large as they were where that does not bring the row back.
 */
function keepLabels(p, cut, lay) {
  const gone = () => wall.querySelector(':scope > .card[data-spare][data-tight~="2"]');
  const was = cut.first;
  for (let step = 0; step < 3 && gone() && p.first.words * cut.first > 1; step++) {
    cut.first -= 0.08;
    lay();
  }
  if (cut.first === was || !gone()) return;
  cut.first = was;
  lay();
}

/**
 * The full cards grown to fill the window, worn at once, or null where they would not read. Where the cards go and how large they are
 * is reckoned (placeWall); only whether each card holds its words is measured, on the wall itself: a card gives up its steps
 * (tight.js), then the words of its kind shrink together, to their own size at least.
 */
function growWall(held, settled) {
  if (held && !held.grown && settled) return null; // a message never brings the large cards back: a card that leaves does, or the window
  const was = shownFit;
  bar.dataset.density = wall.dataset.density = "comfortable"; // the room is read in the size it is for: each has its own edges
  dressBar();
  const { outside, ...room } = wallRoom(standing); // nothing folds here
  const p = placeWall({ ...wallCards(), ...room });
  if (!p) return null;
  const same = Boolean(held?.grown && held.columns === p.cols && settled); // a message came: the words keep the size they have
  const cut = same ? { ...held.cut } : { cell: 1, first: 1 };
  shownFit = { size: "comfortable", packed: true, fold: 0, columns: p.cols, fits: true, grown: p, cut };
  if (!was?.grown) repaintRest();
  shown = "comfortable";
  wearFit(wall, shownFit);
  wall.dataset.hero = "short";
  const lay = () => {
    wearPlacing(p, outside, cut);
    seeAccounts();
    liftRows(wall);
  };
  for (;;) {
    lay();
    const small = [["cell", ":not([data-spare])"], ["first", "[data-spare]"]].filter(([, of]) => spilling(of));
    if (!small.length) {
      if (!same) keepLabels(p, cut, lay);
      return shownFit;
    }
    const able = small.filter(([kind]) => p[kind].words * cut[kind] > 1);
    if (able.length < small.length) break; // at their own size already
    for (const [kind] of able) cut[kind] -= 0.08;
  }
  shownFit = was?.grown ? null : was;
  repaintRest();
  return null;
}

/** The cards at rest, painted again for a wall that shows them slim, or as large as the rest. */
function repaintRest() {
  for (const el of wall.querySelectorAll(":scope > .card")) {
    const c = cardOf.get(el.dataset.key);
    if (!c) continue;
    c.slim = slims(c);
    paint(el, c);
  }
}

/**
 * While an edge is dragged the cards keep their places and follow it; the shape is looked at once the drag pauses. A window that
 * jumps (a snap) may leave no room for the shape: the full cards are looked at now, and the smaller ones take the columns the
 * width holds until they are, so the page never runs wide.
 */
function followEdge() {
  if (!wall.dataset.placed || !shownFit || !wall.offsetWidth) return;
  if (!shownFit.grown) {
    const { width } = wallRoom();
    const top = columnsFor(shownFit.size, wall.querySelectorAll(":scope > .card").length, width, parseFloat(getComputedStyle(wall).columnGap) || 0).at(-1);
    if (top < shownFit.columns) wearFit(wall, (shownFit = { ...shownFit, columns: top }));
    fillWall();
    laidHeight = wall.offsetHeight; // the edge's own doing
    if (shownFit.fits && document.documentElement.scrollHeight > innerHeight) showDensity(); // these cards no longer hold
    return;
  }
  const { outside, ...room } = wallRoom(standing);
  const { cols, rows, block } = shownFit.grown;
  const p = placeWall({ ...wallCards(), ...room, shape: { cols, rows, block } });
  if (p) wearPlacing(p, outside, shownFit.cut);
  else showDensity();
}

/** The smaller sizes fill what the window has left, their rows even; under a hand-picked Compact a few cards stop at a card's height. */
const ROW_MOST = 240;
function fillWall() {
  if (wall.dataset.placed !== "filled" || !shownFit?.fits) return void wall.style.removeProperty("--fill");
  const { height } = wallRoom();
  const rows = Math.ceil([...wall.querySelectorAll(":scope > .card")].filter((el) => el.offsetHeight).length / shownFit.columns);
  wall.style.setProperty("--fill", `${Math.floor(choice === "compact" ? Math.min(height, rows * ROW_MOST) : height)}px`);
}

/**
 * An unseen copy of the bar, the wall and what sits under it, to measure fits on: one copy for the
 * whole look, laid out again for each. Call `done` to take it away.
 */
function wallProbe() {
  const probe = document.createElement("div");
  probe.inert = true;
  probe.setAttribute("aria-hidden", "true");
  // The window's whole width: a wall that fits shows no scrollbar to take any of it.
  // Less the docked panel (Queue or Ledger), which the wall gives up its room to.
  Object.assign(probe.style, { position: "absolute", top: "0", left: "0", width: `${probeWidth()}px`, visibility: "hidden" });
  const copy = (el) => {
    const c = el.cloneNode(true);
    // A copied radio would join the real control's group and take its check.
    for (const input of c.querySelectorAll("input[name]")) input.removeAttribute("name");
    return c;
  };
  const top = copy(bar);
  if (edge.dockedWidth()) Object.assign(top.style, { boxSizing: "border-box", width: `${bar.offsetWidth}px` }); // it runs over the panel, where the wall does not
  const grid = copy(wall);
  [...wall.children].forEach((el, i) => carryFit(el, grid.children[i]));
  // Judged every card shut and at its least: an open Full text or a longer message never changes the size.
  for (const card of grid.querySelectorAll(":scope > .card")) {
    card.style.viewTransitionName = "";
    card.style.removeProperty("--more");
    card.classList.remove("open-text", "arriving", "pulse");
  }
  wearAccounts(grid, false); // measured whole, or a short form would hide that the row is short of room
  grid.style.removeProperty("--fill"); // as high as its cards, not as the window
  grid.removeAttribute("id"); // without it, wall.css's #wall .open-text rules miss the copy
  const line = foldLine.cloneNode(true);
  line.removeAttribute("id");
  probe.append(top, grid, line);
  // What stands under the cards, as it shows: Auto keeps the whole Agents room in one screen.
  for (const el of standing) if (!el.hidden && getComputedStyle(el).display !== "none") probe.append(el.cloneNode(true));
  document.body.append(probe);
  const seen = () => [...grid.children].filter((el) => el.classList.contains("card") && el.offsetHeight);
  const lay = (f, hero) => {
    wearFit(grid, f);
    top.dataset.density = grid.dataset.density;
    grid.dataset.hero = hero;
    line.hidden = !f.fold;
  };
  // Fractional heights round up: a wall 0.4 px over still scrolls. The narrow page keeps its foot clear for its tabs.
  const foot = parseFloat(getComputedStyle(document.body).paddingBottom) || 0;
  const height = () => Math.ceil(probe.getBoundingClientRect().height + foot);
  /**
   * Whether full cards run past the window even at their very least, read in one layout where the true fit takes up to seven: every row
   * given up that a card can give (tight.js), and the least space rowlift.js ever leaves over a card and a lane's name. Asked only as
   * smaller cards show, whose full size nobody has fitted yet. Never more than the true height, or a wall that fits would be passed
   * over: the line an ask's Play may add on a tight card is left as doubt, once a row, and each lane starts a row of its own.
   */
  const farOver = (f) => {
    if (f.size !== "comfortable" || wall.dataset.density !== "compact") return false;
    pare(true);
    return height() > innerHeight + 24 * (Math.ceil(grid.querySelectorAll(":scope > .card").length / f.columns) + grid.querySelectorAll(":scope > .lane-head").length);
  };
  // The copy at its very least, or as it was: written once for the full sizes in a row, since each writing restyles every card.
  let kept = null; // while pared, the cards whose repo line holds the focus
  const pare = (on) => {
    if (on === (kept !== null)) return;
    const cards = [...grid.querySelectorAll(":scope > .card")];
    const names = [...grid.querySelectorAll(":scope > .lane-head")];
    if (!on) {
      for (const el of cards) {
        delete el.dataset.tight;
        el.style.removeProperty("--row-lift");
      }
      for (const el of names) el.style.removeProperty("--lane-above");
      for (const el of kept) el.setAttribute("data-keeps-where", "");
      kept = null;
      return;
    }
    kept = cards.filter((el) => el.hasAttribute("data-keeps-where"));
    const style = getComputedStyle(grid);
    const lift = Math.min(0, parseFloat(style.getPropertyValue("--space-6")) - parseFloat(style.rowGap));
    for (const el of cards) {
      el.dataset.tight = TIGHTEST;
      el.removeAttribute("data-keeps-where");
      el.style.removeProperty("--worker-h");
      el.style.setProperty("--row-lift", `${lift}px`);
    }
    for (const el of names) el.style.setProperty("--lane-above", el === grid.firstElementChild ? "0px" : "var(--space-5)");
  };
  return {
    /** Whether fit `f` holds with `extra` more cards, as tall as its tallest worker's: one role, one card, so the next to come is a worker. */
    fits(f, extra = 0, hero = "short") {
      lay(f, hero);
      if (farOver(f)) return false;
      pare(false);
      const spare = [];
      if (extra) {
        const cards = seen();
        const workers = cards.filter((el) => !el.classList.contains("orchestrator"));
        const tallest = (workers.length ? workers : cards).reduce((a, b) => (b.offsetHeight > (a?.offsetHeight ?? -1) ? b : a), null);
        for (let i = 0; i < extra && tallest; i++) {
          spare.push(tallest.cloneNode(true));
          carryFit(tallest, spare[i]);
        }
        grid.append(...spare);
      }
      if (grid.dataset.placed) spareCells(grid);
      liftRows(grid); // its rows as the wall would space them, the clones' included
      const ok = height() <= innerHeight;
      for (const el of spare) el.remove();
      return ok;
    },
    /** The column counts to try at `size` for `n` cards. */
    columns(size, n) {
      const bare = grid.cloneNode(false); // the wall without its cards: the same width and gaps, and next to nothing to lay out
      wearFit(bare, { size, packed: true, fold: 0, columns: 1 });
      probe.append(bare);
      const style = getComputedStyle(bare);
      const all = columnsFor(size, n, bare.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight), parseFloat(style.columnGap));
      bare.remove();
      return all;
    },
    /** The lines each card's message may add at fit `f`, by key: the room left over, shared among the rows that have more to say. */
    lines(f, hero) {
      lay(f, hero);
      pare(false);
      liftRows(grid);
      const cards = seen();
      const spare = innerHeight - height();
      const read = () => cards.map((el) => ({ top: el.offsetTop, h: el.offsetHeight }));
      const least = read();
      for (const el of cards) el.style.setProperty("--more", SPARE_LINES);
      const most = read();
      const rows = new Map();
      cards.forEach((_, i) => {
        const row = rows.get(least[i].top) ?? rows.set(least[i].top, { h: 0, min: 0, max: 0 }).get(least[i].top);
        row.h = row.min = Math.max(row.min, least[i].h);
        row.max = Math.max(row.max, most[i].h);
      });
      shareRoom([...rows.values()], [...rows.values()].reduce((a, r) => a + r.min, 0) + Math.max(0, spare));
      const more = cards.map((el, i) => {
        const row = rows.get(least[i].top);
        const line = parseFloat(getComputedStyle(el.querySelector(".said .reply")).lineHeight);
        return Math.min(SPARE_LINES, Math.floor((row.h - row.min) / line));
      });
      // One row's height can raise another's (the orchestrator's card is never shorter than a worker's),
      // so the shares are laid out as they will show, and the longest give lines back until the wall holds.
      const holds = (cap) => {
        cards.forEach((el, i) => el.style.setProperty("--more", Math.min(more[i], cap)));
        liftRows(grid);
        return height() <= innerHeight;
      };
      let [cap, over] = [0, Math.max(...more)];
      if (over > 0 && holds(over)) cap = over;
      else while (over - cap > 1) {
        const mid = (cap + over) >> 1;
        if (holds(mid)) cap = mid;
        else over = mid;
      }
      return new Map(cards.map((el, i) => [el.dataset.key, Math.min(more[i], cap)]));
    },
    done: () => probe.remove(),
  };
}

// Decided on the Agents wall, never on a copy of a room that hides it (Needs you and the Timeline
// hide the wall, the limits and the queue file): there Auto's measure and the hero wait, the
// last decision standing, and the way back decides again before it paints (onView). A chosen
// density shows at once, the bar's included. The empty state's wall (hidden, no cards) still
// decides, so the bar follows it.
// `settled`: only the wall's own height changed (a message came in). The lines shared out stay as
// they are while the wall still holds, so a card's words never resize its neighbours.
// `afresh`: as if nothing were shown, for the finished cards' line opened or shut by hand.
/** Each full card says its account as fully as its row allows; a phone's row wraps, and a compact card's cuts short under its title. */
const seeAccounts = (afresh) => wearAccounts(wall, shown === "comfortable" && !served, afresh);
function showDensity({ settled = false, afresh = false } = {}) {
  fitBar(); // the cards take the room it leaves
  [barTall, barWide] = [bar.offsetHeight, innerWidth];
  const was = shown;
  const phone = phoneNarrow();
  const away = !wall.hidden && !wall.offsetWidth;
  const room = `${probeWidth()} ${innerHeight}`;
  if (away && room !== shownRoom && measured) {
    measured = null; // another window than the one it measured
    settingsController?.sync("card_density");
  }
  if (away && !phone && choice === "auto") {
    paintSizes(); // the view on screen has its own size
    return;
  }
  if (away || phone) {
    const grown = shownFit?.grown;
    shownFit = null;
    if (grown) repaintRest();
    shown = choice;
    wearFit(wall, phone ? { size: choice } : null);
    if (phone) wall.dataset.hero = "short"; // his size there is the phone's own (cards.css)
    for (const el of wall.children) el.style.removeProperty("--more");
  } else {
    // No card, nothing to fit: the hidden wall has no width to measure, and the bar takes the largest size.
    const before = shownFit;
    const n = wall.querySelectorAll(":scope > .card").length;
    // Room for one card more is asked while sessions come and go in the same room. The window's own
    // size decides afresh, so a panel opened and shut leaves the cards as large as it found them.
    const held = room === shownRoom && barTall === shownBar && !afresh ? shownFit : null;
    [shownRoom, shownBar] = [room, barTall];
    const grown = n && !served && choice !== "compact" ? growWall(held, settled) : null;
    if (grown) {
      if (choice === "auto") measured = shown;
      foldOpen = false;
      for (const el of wall.children) el.style.removeProperty("--more");
    }
    if (was === "comfortable" && before?.grown && !grown) wall.style.removeProperty("--fill");
    const steps = stepsFor(choice, hasGroups(wall), !served && n > 0);
    if (n && !grown && !served) { // the bar the small sizes stand under, not the one the full cards were tried with: the copy is made of it
      bar.dataset.density = steps[0].size === "comfortable" ? "comfortable" : "compact";
      dressBar();
    }
    const probe = n && !grown ? wallProbe() : null;
    if (!grown) try {
      const columns = new Map(); // by size: the width does not change under one look
      const at = (size) => columns.get(size) ?? columns.set(size, probe.columns(size, n)).get(size);
      shownFit = probe ? pickFit(steps, at, held, (f, extra) => probe.fits(f, extra), settled) : { ...steps[0], columns: 1, fits: true };
      shown = shownFit.size === "comfortable" ? "comfortable" : "compact";
      if (choice === "auto") measured = shown;
      if (!shownFit.fold) foldOpen = false;
      // Then the hero, the orchestrator's card, stands tall (wall.css: 350 px wide, across two columns where
      // there are three or more) when the comfortable wall still fits so; first on the wall, he leaves no cell
      // empty. Neither reads the hero on screen, so one call decides what the next would. Under a 500 px wall
      // (its content box) he stays short: no probe.
      const style = getComputedStyle(wall);
      const inner = probeWidth() - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
      const tallMayShow = shown === "comfortable" && inner >= 500 && wall.querySelector(":scope > .card.orchestrator.has-stand");
      wall.dataset.hero = tallMayShow && probe.fits(shownFit, 0, "tall") ? "tall" : "short";
      const same = before && ["size", "packed", "fold", "columns"].every((k) => before[k] === shownFit[k]);
      wearFit(wall, shownFit);
      if (!(settled && same && document.documentElement.scrollHeight <= innerHeight)) {
        const more = served && n && shown === "compact" && shownFit.fits ? probe.lines(shownFit, "short") : new Map();
        for (const el of wall.children) {
          const lines = more.get(el.dataset.key);
          if (lines) el.style.setProperty("--more", lines);
          else el.style.removeProperty("--more");
        }
      }
    } finally {
      probe?.done(); // never left on the page
    }
  }
  if (shown !== was) for (const el of wall.children) if (cardOf.has(el.dataset.key)) paintRing(el, cardOf.get(el.dataset.key));
  wall.dataset.density = shown;
  bar.dataset.density = shown;
  seeAccounts(); // may take a few px off a card, so before its row is spaced
  liftRows(wall);
  seeAccounts(); // and after: a card made to give its second line up has less room (tight.js)
  if (shown !== was) settingsController?.sync("card_density"); // Settings names what Auto picked
  paintSizes();
  fitBar(); // the size worn may not be the last one tried
  document.documentElement.toggleAttribute("data-wall-fits", Boolean(shownFit?.fits));
  paintFold();
  fillWall();
  dropBar();
  syncNames();
  syncFullText();
  sizeLoops();
  [laidHeight, laidWidth, laidUnder] = [wall.offsetHeight, wall.offsetWidth, underWall()];
}

/**
 * A classic scrollbar narrows the wall, which can then be too tall for want of the bar's own width, and so keeps the bar: a wall that
 * fits lays out once without it. Last, on the lines and the rows' spacing it will show: what the earlier size left would bring the bar back.
 */
function dropBar() {
  const root = document.documentElement;
  if (!shownFit?.fits || root.clientWidth === innerWidth) return;
  root.style.overflow = "hidden";
  liftRows(wall);
  seeAccounts();
  void root.scrollHeight;
  root.style.overflow = "";
}

/** The finished cards' line, and the grid closed over the ones it took. */
function paintFold() {
  paintFoldLine();
  if (wall.dataset.placed === "filled") spareCells(wall);
}

/** The line the finished cards fold into, and past the last size the resting ones too: how many, and who. A card folded with focus in it hands that to the line. */
function paintFoldLine() {
  const all = [...cardOf.values()].filter((c) => !c.orchestrator);
  const done = all.filter((c) => c.tone === "done");
  const idle = shownFit?.fold >= 4 ? all.filter((c) => c.dim) : [];
  const out = (c) => foldOpen || !cardEl(c.id)?.checkVisibility(); // one in the middle of something stays on the wall
  const [ends, rests] = [done.filter(out), idle.filter(out)];
  const cards = [...ends, ...rests];
  const folded = Boolean(shownFit?.fold) && cards.length > 0;
  if (!folded && foldLine.contains(document.activeElement)) wall.focus({ preventScroll: true });
  foldLine.hidden = !folded;
  // An arrival ends with its banner's animation, which a card out of sight never plays to its end.
  for (const el of wall.querySelectorAll(":scope > .card.arriving")) if (getComputedStyle(el).display === "none") endArrival(el);
  // Focus on what a smaller or folded card no longer shows goes to the card, else to the line, never to the page.
  const at = document.activeElement?.closest?.("#wall > .card");
  if (at && !document.activeElement.checkVisibility()) [at, foldLine, wall].find(usable)?.focus({ preventScroll: true });
  if (!folded) return;
  const mark = foldLine.querySelector(".mark");
  if (mark.dataset.tone !== cards[0].tone) {
    mark.dataset.tone = cards[0].tone; // done's badge, or the resting ones' when none is done
    mark.innerHTML = cards[0].badge;
  }
  setText(foldLine.querySelector(".fold-count"), [ends.length && `${ends.length} done`, rests.length && `${rests.length} quiet`].filter(Boolean).join(", "));
  setText(foldLine.querySelector(".fold-names"), cards.map((c) => c.name).join(", "));
  foldLine.setAttribute("aria-expanded", String(foldOpen));
}
// A finished card stays on the wall while its note has words, and joins the line once they go.
wall.addEventListener("noted", () => shownFit?.fold && paintFold());
foldLine.addEventListener("click", () => {
  foldOpen = !foldOpen;
  showDensity({ afresh: true });
});

// Each card loop plays the copy for the size it is drawn at, measured once the hero and
// density are set. A loop not drawn (a resting card) keeps the copy it has.
function sizeLoops() {
  for (const video of wall.querySelectorAll(":scope > .card video.loop")) {
    const px = Math.round(video.offsetHeight * (video.currentCSSZoom ?? 1) * devicePixelRatio); // its layout box: no arrival scale
    const loop = cardOf.get(video.closest(".card").dataset.key)?.loop;
    if (!px || !loop) continue;
    video.dataset.px = px;
    pointLoop(video, loop, px);
  }
}
// A window moved to a display of another scale, at the same size, fires no resize.
(function onScaleChange() {
  const rescale = () => {
    sizeLoops();
    onScaleChange();
  };
  matchMedia(`(resolution: ${devicePixelRatio}dppx)`).addEventListener("change", rescale, { once: true });
})();

// A compact card's name floors its column at its own width, up to 90 px.
function syncNames() {
  if (wall.dataset.density !== "compact") return;
  syncNameWidths([...wall.children].filter((el) => cardOf.has(el.dataset.key)), fontsLoaded, nameWidths);
}
document.fonts?.addEventListener("loadingdone", () => {
  fontsLoaded++;
  refit();
  if (!served) showDensity({ afresh: true }); // words measured in a stand-in font may have ruled the full cards out
  syncNames();
  seeAccounts(true);
  syncFullText();
});

// The phone's Full text shows on a card that cuts text short or keeps its session's name there, and stays on
// one already open. A pointer has each cut line's title; touch has no hover.
function syncFullText() {
  if (!served) return;
  const cards = [...wall.children].filter((el) => cardOf.has(el.dataset.key));
  const want = cards.map((el) => openText.has(el.dataset.key) || cardOf.get(el.dataset.key).named || cutsText(el, usable));
  cards.forEach((el, i) => {
    const button = el.querySelector(".unfold");
    if (!want[i] && document.activeElement === button) el.focus({ preventScroll: true });
    button.hidden = !want[i];
  });
}
if (served) document.fonts?.ready.then(syncFullText);

function choose(value) {
  choice = parseDensity(value);
  showDensity({ afresh: true }); // picked by hand: nothing shown before it counts
  if (served) clock.resize(); // a phone's streams wear it too
  settingsController?.sync("card_density");
  paintSizes();
}

/** The streams wear density `value`; the cards keep theirs. */
function chooseStreams(value) {
  streamsChoice = parseDensity(value);
  clock.resize();
  settingsController?.sync("streams_density");
  paintSizes();
}

/** A character set that is on the page now has nothing left to say of one that failed. */
const wornNow = (done) => void (done === true && themeNote.textContent && sayTheme(""));
/** Put row `id` of the phone's look on the page. */
function wearLook(id) {
  const value = look.worn(id);
  if (id === "card_density") {
    if (value !== choice) choose(value);
  } else if (id === "palette") {
    paletteChosen = value;
    wearPalette();
  } else if (id === "character_theme") {
    themeShown = value; // until it is worn, or its file fails
    wearTheme(value).then(wornNow);
  } else still.set(value);
}

/** Wear and save density `value`, for the settings page. */
function pickDensity(value) {
  choose(value);
  return inTauri ? tauri("set_wall_density", { density: choice }) : Promise.resolve();
}

/** The same for the streams. */
function pickStreams(value) {
  chooseStreams(value);
  return inTauri ? tauri("set_streams_density", { density: streamsChoice }) : Promise.resolve();
}

// The size switch beside the views (#1090): the choice of the view on screen, each keeping its own (#1122).
// Needs you over a view, or beside it, leaves that view the one on screen.
const onStreams = () => rooms.base === "day" && !served;
const sizeWorn = () => (onStreams() ? streamsChoice : choice);
const sizePicked = (value) => (onStreams() ? pickStreams : pickDensity)(value).catch((err) => toast.show(`The density was not saved: ${err}`, { key: "density" }));
const sizeSwitch = document.getElementById("size-switch");
const sizes = radioGroup(sizeSwitch, sizePicked);
sizes.take(sizeSwitch.querySelectorAll(".ss-seg"));
let streamsAuto = { size: null, room: "" }; // the size Auto last picked for the streams, and the window it was for
const windowRoom = () => `${innerWidth} ${innerHeight}`;
/** What Auto shows of the streams, or last showed in this window: Settings and Needs you name it with the streams away. None before it has. */
const streamsMeasured = () => (streamsAuto.room === windowRoom() ? streamsAuto.size : null);
/** The size Auto shows in the view on screen: the streams pick their own. */
const sizeShown = () => (onStreams() ? streamsMeasured() : served && clock.shown ? clock.density : measured);
function paintSizes() {
  if (clock.shown && streamsChoice === "auto") streamsAuto = { size: clock.density, room: windowRoom() };
  sizes.check(sizeWorn());
  const auto = sizeSwitch.querySelector("[data-value=auto]");
  const says = autoWords(sizeWorn(), sizeShown(), "now ");
  if (auto.getAttribute("aria-label") === says) return;
  auto.setAttribute("aria-label", says);
  setTip(auto, says);
}

// What the bar has room for: laid out each way in turn until one fits (barfit.js), before anything is painted.
const barFits = new Map(); // by density, and apart for Compact's slim one: what the bar was last fitted to, and how
const poolOut = new Map(); // by size too: the window's width at which the pool had no room in the bar
const isSlim = () => document.body.classList.contains("streams-slim");
/** The bar as Compact's streams have it (#1244), or not: the clock says so as it lays them out, and the bar is fitted before it goes on. */
function slimBar(on) {
  if (isSlim() === on) return;
  document.body.classList.toggle("streams-slim", on);
  fitBar();
}
/** How much lower the bar is than Comfortable's would be in this window: tried on, and off again before anything is painted. */
function barSpared() {
  if (!isSlim()) return 0;
  const slim = bar.offsetHeight;
  document.body.classList.remove("streams-slim");
  dressBar();
  const usual = bar.offsetHeight;
  document.body.classList.add("streams-slim");
  dressBar();
  return usual - slim;
}
/** More says something is new while it holds What's new. */
function markMore() {
  const news = !usable(document.getElementById("whatsnew-open")) && !document.querySelector("#whatsnew-open > .bi-dot").hidden;
  moreButton.querySelector(".bi-dot").hidden = !news;
  moreButton.setAttribute("aria-label", news ? "More. Something new" : "More");
}
let tuckSeen = ""; // what More held when the bar was last fitted for good
/** Fit the bar, and see to what it held: a menu whose tools moved shuts, and the focus goes to a button in sight. */
function fitBar() {
  if (served || !bar.offsetWidth) return;
  const held = document.activeElement?.matches(".bar *, .still-pool") ? document.activeElement : null;
  dressBar();
  if (bar.dataset.tuck !== tuckSeen) more.close(false);
  tuckSeen = bar.dataset.tuck;
  markMore();
  tipTally();
  if (held && !usable(held)) ([...document.querySelectorAll(".still-pool")].find((p) => held.matches(".still-pool") && usable(p)) ?? (moreButton.checkVisibility() ? moreButton : ledgerButton)).focus({ preventScroll: true });
}
/** The bar as the size it wears needs it, and no more: a look may only be trying that size. */
function dressBar() {
  if (served || !bar.offsetWidth) return;
  const parts = (end) => [...bar.querySelectorAll(end)].flatMap((box) => [...box.querySelectorAll("button, a, .tally > *, .wrapup-bar > span, #link")]).filter((el) => el.checkVisibility()).map((el) => el.getBoundingClientRect());
  const shown = [...document.querySelectorAll(".tools > button:not([hidden])")];
  const tools = shown.length;
  const slim = isSlim();
  const key = [bar.clientWidth, tools, ...shown.map((b) => b.getAttribute("aria-label")), newButton.hidden, document.body.className, fontsLoaded, document.body.dataset.view, ...[...bar.querySelectorAll(".lead *, .day-ctl, .day-ctl *")].filter((el) => !el.childElementCount || el.hidden).map((el) => (el.hidden ? 0 : el.textContent))].join("|");
  const wear = (t) => Object.assign(bar.dataset, { rows: t.rows, tuck: t.tuck, pool: t.pool ?? "none" }); // none while it is measured: one at the foot may bring a scrollbar, which narrows the bar
  const density = `${bar.dataset.density}${slim ? " slim" : ""}`; // each has its own sizes, and a look may try both
  const same = barFits.get(density)?.key === key;
  if (same && ["rows", "tuck", "pool"].every((k) => bar.dataset[k] === String(barFits.get(density).fit[k]))) return;
  // The slim one never wraps to keep off the window's buttons: it is measured to where they start.
  if (!same) barGlide.step(0); // something came or went on its way to another size: measured where it stands
  const end = () => bar.getBoundingClientRect().right - (slim ? parseFloat(getComputedStyle(bar).paddingRight) : 0);
  const lay = (t) => {
    wear(t);
    const [lead, tail] = [parts(".lead"), parts(".bar-right")];
    const boxes = [...lead, ...tail], right = end();
    return { rows: rowsOf(boxes), tall: bar.offsetHeight, clear: !collide(lead, tail) && boxes.every((r) => r.right <= right && r.left >= 0) };
  };
  const laid = new Map();
  const pick = () => pickBar(slim ? slimTries(tools) : barTries(bar.clientWidth, tools), (t) => laid.set(t, lay(t)).get(t));
  // Put out once, it stays out till the window has another width: bar and pool would take turns for ever where either brings the scrollbar
  // the other goes by, and no count that comes and goes moves it. Outside Agents there is none to measure.
  const pooled = (t) => {
    for (const [size, width] of poolOut) if (width !== innerWidth) poolOut.delete(size); // back at that width later, it is measured again
    const out = document.body.dataset.view !== "agents" || poolOut.get(density) === innerWidth;
    const fit = out ? { ...t, pool: "away" } : withPool(t, laid.get(t), lay);
    if (!out && fontsLoaded && fit.pool === "away") poolOut.set(density, innerWidth);
    return fit;
  };
  const fit = same ? barFits.get(density).fit : pooled(pick());
  barFits.set(density, { key, fit });
  wear(fit);
}
// A branch its card's one line leaves out can still be tabbed to, and the line scrolls to show it: back to the repo as the focus goes.
wall.addEventListener("focusout", (e) => {
  const where = e.target.closest(".where");
  if (where && document.activeElement !== e.target) where.scrollTop = 0; // still the active one: only the window lost the focus
});
let densityFrame = 0;
/** Look at the cards' sizes again, once a frame. */
function lookAgain() {
  cancelAnimationFrame(densityFrame);
  densityFrame = requestAnimationFrame(() => showDensity({ settled: true }));
}
const barSizes = new ResizeObserver(() => {
  fitBar();
  // A chip that came or went, a longer word: a bar of another height leaves the cards another room. A resize asks for its own look.
  if (served || edge.resizing || innerWidth !== barWide || bar.offsetHeight === barTall) return;
  lookAgain();
});
// Each part too: one may come or go and leave its half of the bar as large as it was.
for (const el of [bar, ...bar.querySelectorAll(":is(.lead, .bar-right), :is(.lead, .bar-right) > *")]) barSizes.observe(el);
let resizeTimer = 0;
addEventListener("resize", () => {
  followEdge();
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => {
    showDensity();
    settingsController?.sync("streams_density"); // what Auto picked for the streams was for the window as it was
  }, RESIZE_SETTLE_MS);
});
// A card that grows or shrinks (a needs-you line, a longer error) changes the
// wall's height without a card arriving: Auto looks again, once a frame. A
// switch it makes changes the height too, and the hysteresis holds it there.
new ResizeObserver(() => {
  const wider = Boolean(shownFit && wall.dataset.placed) && wall.offsetWidth !== laidWidth;
  if (wider) followEdge(); // a drawer beside them docks, shuts or is dragged
  if (wider && innerWidth !== barWide) return; // the window's own edge: a resize asks for its own look
  if (edge.resizing) return; // a drag of a panel's separator measures once, on release
  if (wall.offsetHeight === laidHeight && !wider) return; // the last look's own doing
  lookAgain();
}).observe(wall);
// What stands under the wall takes room from it: the queue file's problem line, a queue edited while it is open, a finished line that wraps.
const underSizes = new ResizeObserver(() => {
  if (underWall() !== laidUnder && innerWidth === barWide) lookAgain();
});
if (!served) for (const el of [foldLine, ...standing]) underSizes.observe(el);
if (inTauri) window.__TAURI__.core.invoke("get_wall_density").then(choose, () => {});
if (inTauri) window.__TAURI__.core.invoke("get_streams_density").then(chooseStreams, () => {});
if (inTauri) tauri("get_needs_layout").then((l) => {
  rooms.setLayout(l);
  edge.start(); // Needs you may be a drawer only now that its layout is known
  settingsController?.sync("needs_layout");
}, () => {});
if (inTauri) tauri("get_drawer_width").then((w) => edge.setWidth(w), () => {});

// Amber Door's panel stands beside the wall, under the bar (a standard side sheet):
// its top follows the bar's foot as the bar wraps or scrolls away. An observer and
// a scroll both run once a frame, before its paint: waiting for a frame would show
// the panel over a bar that wraps as it opens.
const placeDoor = () => document.documentElement.style.setProperty("--bar-foot", `${Math.max(0, Math.round(bar.getBoundingClientRect().bottom))}px`);
new ResizeObserver(placeDoor).observe(bar, { box: "border-box" }); // Streams' bar may differ from Agents' in its padding alone
addEventListener("scroll", placeDoor, { passive: true });

// Characters: the settings page's row, the wall and the phone all wear one
// theme. html[data-theme] names it, as a CSS colour theme
// does, and a switch repaints every name, face, epithet and accent from the
// data already held: the wall and its compact cards, the empty wall's keeper,
// an open portrait, the Ledger and the Queue's keeper, with nothing read again.
let themeShown = DEFAULT_THEME; // the theme the settings page's row shows: the one worn, or a pick still loading
const keeper = empty.querySelector(".keeper");

let wanted = DEFAULT_THEME; // the theme last asked for: a slower load must not undo a later one
const asked = new Map(); // theme id -> when a paint first waited for its file; cleared when it fails
const themeNote = document.getElementById("theme-note");
/** Say `text` about the theme, in the bar and on the settings page. */
function sayTheme(text) {
  setText(themeNote, text);
  settingsController?.sync("character_theme");
  lookSheet?.paint();
}
/**
 * Wear theme `id` (an unknown one is the default), repainting unless `paint`
 * is false. A theme not loaded yet is worn once its file arrives. Resolves
 * true once worn; false when another theme was asked for meanwhile (the last
 * ask wins) or its file could not be loaded, which leaves the theme worn as
 * it was, the picker on it, and says why.
 */
function wearTheme(id, paint = true) {
  const next = themeId(id);
  wanted = next;
  const theme = loadedTheme(next);
  if (theme) {
    put(next, theme, paint);
    return Promise.resolve(true);
  }
  return loadTheme(next).then(
    (loaded) => {
      if (wanted !== next) return null;
      put(next, loaded, paint);
      if (themeNote.textContent.startsWith("Loading")) sayTheme("");
      return true;
    },
    (err) => {
      // Each snapshot asks for its theme again: the cause once, then a count.
      log.warnRepeat(`theme:${next}`, `theme ${next} could not be loaded from ${themeFile(next)}`, err);
      asked.delete(next); // a retry waits its own THEME_WAIT_MS before saying "Loading…"
      if (wanted === next) {
        wanted = worn;
        themeShown = worn;
        settingsController?.sync("character_theme");
        sayTheme(`Not switched: the ${THEME_LABELS[next]} theme could not be loaded.`);
      }
      return false;
    },
  );
}
/**
 * Wear theme `id` for a paint, repainting at once unless `paint` is false
 * (a snapshot about to paint): at once when its file is in; else resolves
 * when it is worn or fails, or THEME_WAIT_MS after a paint first waited for
 * it, whichever is first. Past that the page paints in the theme it wears,
 * the note says the theme is still loading, and the theme is worn, painted
 * again, when its file comes.
 */
function wearSoon(id, paint = true) {
  const next = themeId(id);
  if (loadedTheme(next)) return wearTheme(next, paint);
  if (!asked.has(next)) asked.set(next, performance.now());
  let late = false;
  // Worn in time, the paint waiting on it draws it; worn late, it paints itself.
  const wear = wearTheme(next, paint).then((done) => {
    if (done === true && late && !paint) repaintTheme();
    return done;
  });
  return Promise.race([wear, deadline(next)]).finally(() => {
    late = true;
  });
}
/** Resolves THEME_WAIT_MS after a paint first waited for `next`'s file, saying it is still loading if it is. */
function deadline(next) {
  if (!asked.has(next)) asked.set(next, performance.now());
  const since = asked.get(next);
  const left = Math.max(0, since + THEME_WAIT_MS - performance.now());
  return new Promise((late) =>
    setTimeout(() => {
      // A wait whose load failed since is over: a retry has its own.
      if (asked.get(next) === since && wanted === next && worn !== next) sayTheme(`Loading the ${THEME_LABELS[next]} theme…`);
      late(null);
    }, left),
  );
}
function put(next, theme, paint) {
  const was = worn;
  worn = next;
  cast = theme;
  whatsNew.dress();
  document.documentElement.dataset.theme = next;
  themeShown = next;
  settingsController?.sync("character_theme");
  settingsController?.dress();
  wearPalette();
  lookSheet?.paint(); // after the palette, which it shows too
  const src = keeperOf(cast);
  if (src && keeper.getAttribute("src") !== src) keeper.src = src;
  if (!paint || next === was) return;
  repaintTheme();
}
/** Paint every surface again in the theme worn: the cards, an open portrait, the Ledger, the Queue's keeper. */
function repaintTheme() {
  if (latestSnapshot) {
    const said = render();
    if (said.length) announce(said.join(". "));
  }
  refillPortrait();
  drawer.repaint();
  repaintKeeper?.();
}
put(DEFAULT_THEME, loadedTheme(DEFAULT_THEME), false);
if (look && !look.follows("character_theme")) wearSoon(look.worn("character_theme")); // this phone's own needs no word from the PC
// The picker wears each step once its file is in, and only then is the step
// a choice: the app saves where the picker rests, so an arrow key held over
// the closed picker writes prefs.json and reaches every window and the phone
// once, not once a step, and never for a theme the wall could not wear.
let saving = 0;
let themeKept = Promise.resolve(true); // whether the last save was taken
let picking = false; // a choice not saved yet, over which the app's word is older
let flushNow = false; // the picker let go while its theme was still loading: save once worn
/** Save the theme worn now. A save prefs.json refused says so; the app sends back the theme it kept. */
function saveTheme() {
  clearTimeout(saving);
  saving = 0;
  picking = false;
  const asked = worn;
  themeKept = window.__TAURI__.core.invoke("set_theme", { theme: asked }).then(
    () => {
      sayTheme("");
      return true;
    },
    (err) => {
      log.error(`set_theme refused theme ${asked}`, err);
      sayTheme(`Not saved: ${err}`);
      return false;
    },
  );
}
/**
 * Pick theme `id`: wear it, then save it once worn, THEME_SAVE_MS after the
 * last pick, so a held arrow key saves once and a theme that failed to load
 * is never saved.
 */
function chooseTheme(id) {
  picking = true;
  clearTimeout(saving);
  saving = 0;
  themeShown = themeId(id);
  // Picked before the app names a theme, a file that never answers holds the first paint no longer than any other.
  if (!loadedTheme(themeShown)) deadline(themeShown).then(firstReady);
  return wearTheme(themeShown).then((worn) => {
    firstReady();
    if (worn === null) return; // a later choice took over: this one changes nothing
    const now = flushNow;
    flushNow = false;
    if (!worn) {
      picking = false;
      return;
    }
    sayTheme("");
    if (!inTauri) {
      picking = false;
      return;
    }
    clearTimeout(saving);
    saving = setTimeout(saveTheme, THEME_SAVE_MS);
    if (now) saveTheme();
  });
}
// The palette: worn at once as it is picked, saved once the pick rests, so a
// drag round the dial or a held arrow key writes prefs.json once. The app
// sends back what it kept, which a newer pick outranks.
const PALETTE_SAVE_MS = 400;
let paletteSaving = 0;
let paletteKept = Promise.resolve(true); // whether the last save was taken
let paletteNote = "";
function savePalette() {
  clearTimeout(paletteSaving);
  paletteSaving = 0;
  if (!inTauri) return;
  const asked = paletteChosen;
  paletteKept = tauri("set_palette", { palette: asked }).then(
    () => {
      sayPalette("");
      return true;
    },
    (err) => {
      log.error(`set_palette refused palette ${asked}`, err);
      sayPalette(`Not saved: ${err}`);
      return false;
    },
  );
}
function sayPalette(text) {
  paletteNote = text;
  settingsController?.sync("palette");
}
/** Wear palette `id`, null for the character theme's own, and save it once it rests. */
function choosePalette(id) {
  paletteChosen = id === null ? null : paletteId(id);
  paletteNote = "";
  wearPalette();
  clearTimeout(paletteSaving);
  paletteSaving = setTimeout(savePalette, PALETTE_SAVE_MS);
}
/** Run `change` as one fade over the whole page when `fade` and the reader allows it; at once otherwise (a drag round the dial). */
const turnTo = (change, fade) => (fade && canSlide() ? document.startViewTransition(change).updateCallbackDone : change());
if (!served)
  subscribePalette((id) => {
    if (paletteSaving) return;
    paletteChosen = id;
    wearPalette();
  }, { inTauri, follow, log, search: location.search });
// A choice still waiting is saved before the picker, the window or the page
// lets go of it: a click on the tray's Quit first takes the focus away.
const flushTheme = () => {
  if (paletteSaving) savePalette();
  if (saving) saveTheme();
  else if (picking) flushNow = true;
};
addEventListener("blur", flushTheme);
addEventListener("pagehide", flushTheme);
document.addEventListener("visibilitychange", () => {
  if (document.hidden) flushTheme();
});
// The first paint waits for the theme worn, so no card shows another theme
// first: for the app to name it, at most FIRST_THEME_MS (else Kourai), then
// for its file, at most THEME_WAIT_MS (wearSoon). A theme picked before the
// app names one lets the paint go as soon as it is worn or fails. The
// phone's theme comes with each snapshot (receive).
let firstReady = () => {};
const firstTheme = new Promise((ready) => {
  firstReady = ready;
  if (served) {
    ready();
    return;
  }
  const noWord = setTimeout(ready, FIRST_THEME_MS);
  subscribeTheme((id) => {
    clearTimeout(noWord);
    if (picking) return;
    wearSoon(id).then(ready);
  });
});
firstTheme.then(() => subscribe(receive, showLink));
setInterval(() => {
  const said = render();
  if (said.length) announce(said.join(". "));
  refillPortrait(); // its age too
  drawer.checkDay();
  whatsNew.checkDay();
}, TICK_MS);
document.addEventListener("visibilitychange", () => {
  if (document.hidden) return;
  drawer.checkDay();
  whatsNew.checkDay();
});

// The settings page: a view of the wall window, opened from the gear, Ctrl+,
// the tray's "Settings..." (wall.html#settings, or that hash set on a wall
// already open) or the URL. The hash is the one switch: open sets it, Back
// clears it. A row bound to the wall's state changes it through the wall's
// own function.
const mainEl = document.getElementById("main");
const settingsEl = document.getElementById("settings");
const settingsButton = document.getElementById("settings-open");
// The engines the list can start now; a saved one that cannot start now stays
// listed, with what comes first instead.
const nsView = () => {
  const entries = nsEntries(); // in an order of their own, which a pick here does not move
  const lines = linesOf(entries, ns.prefs);
  const saved = ns.prefs.default ?? "";
  const offered = new Set([saved, ...lines.filter((l) => l.state === "go" || l.state === "out").map((l) => l.id)]);
  const off = saved && !lines.some((l) => l.id === saved && l.state === "go");
  const here = lines.find((l) => l.id === saved);
  const name = here?.name ?? "The engine picked before";
  return {
    value: saved,
    options: [{ value: "", label: "Last used" }, ...entries.filter((e) => offered.has(e.id) && e.id !== "claude").map((e) => ({ value: e.id, label: e.name })), ...(saved && !here ? [{ value: saved, label: "No longer here" }] : [])],
    disabled: !ns.ready,
    note: off && ns.ready ? `${name} cannot start now${lines[0].state === "go" ? `, so ${lines[0].name} comes first` : ""}.` : "",
    starts: lines[0].name,
  };
};
/** The engines Settings has a row for, and what each row shows and saves. */
const engineRows = {
  list: () => nsEntries().filter((e) => e.engine !== "claude" || e.account),
  view: (entry) => setupOf(entry, ns.prefs.choices?.[entry.id]),
  write: setChoice,
  said: valueWords,
};
// The meter: shown or hidden from here, the tray or M; the app says which.
let meterShown = true;
let meterHand = null; // Settings' sliders for its size and place, made with the page
const setMeter = async (on) => {
  meterShown = await tauri("set_meter_shown", { on });
  meterHand?.look();
};
if (inTauri)
  follow("meter_subscribe", (on) => {
    meterShown = Boolean(on);
    settingsController?.sync("meter_shown");
    meterHand?.look();
  }).catch((err) => log.warn("meter_subscribe failed, so Settings may show the meter's old state", err));
// The accounts the meter hides (ids): changed on the settings page or by a right-click on the meter.
let hiddenAccounts = [];
if (inTauri)
  follow("hidden_accounts_subscribe", (ids) => {
    hiddenAccounts = Array.isArray(ids) ? ids : [];
    settingsController?.syncAccounts();
  }).catch((err) => log.warn("hidden_accounts_subscribe failed, so Settings may show an account's old switch", err));
// Which tools are signed in (signin.rs), and each sign-in on its way. Never on the phone: it asks the app nothing.
let signins = null;
const SIGNINS_EVERY_MS = 3_600_000;
const SIGNINS_FRESH_S = 60; // Settings opened again this soon asks no tool again
const TERMINAL_MS = 900_000; // as long as a one-time code lives
let atTerminal = null; // { key, was, until }: a sign-in went on in a terminal, which tells the app nothing: asked on the way back
const signinRow = (key) => signins?.rows?.find((r) => r.key === key);
const checkSignins = () => tauri("signins_check").catch((err) => log.warnRepeat("signins_check", "signins_check failed, so sign-ins may be old", err));
/** The accounts, or who is signed in to them, changed: Settings and Needs you show it. */
function accountsChanged() {
  settingsController?.syncAccounts();
  rooms.updateLogins(loginsDue(accountList(), Date.now()));
}
if (inTauri) {
  follow("signins_subscribe", (state) => {
    signins = state;
    takeSignins(state?.rows ?? []);
    if (atTerminal) {
      const now = signinRow(atTerminal.key);
      if (now?.state === "in" && JSON.stringify(now) !== atTerminal.was) atTerminal = null; // it came through
    }
    accountsChanged();
  }).catch((err) => log.warn("signins_subscribe failed, so Settings shows no sign-ins", err));
  checkSignins();
  setInterval(checkSignins, SIGNINS_EVERY_MS);
  window.addEventListener("focus", () => {
    if (atTerminal && Date.now() > atTerminal.until) atTerminal = null;
    if (atTerminal) checkSignins();
  });
}
const SIGNIN_CALLS = {
  signin: (key) => tauri("signin_start", { key }),
  cancel: (key) => tauri("signin_cancel", { key }),
  open: (key) => tauri("signin_open", { key }),
  keep: (key) => tauri("signin_keep", { key }),
  name: (key) => tauri("signin_name", { key }),
  signout: (key, who) => tauri("sign_out", { key, who }),
};
/** Do what button `id` on account `a`'s sign-in part says (`who`: the account a sign-out is about); resolves with the words to show. */
async function signinAct(id, a, who) {
  const { key } = a.signin.row;
  if (id === "check") {
    atTerminal = null;
    return void (await checkSignins());
  }
  if (id === "terminal") {
    if (a.signin.going) await tauri("signin_cancel", { key });
    const said = await tauri("signin_terminal", { key });
    atTerminal = { key, was: JSON.stringify(signinRow(key)), until: Date.now() + TERMINAL_MS };
    return said;
  }
  return SIGNIN_CALLS[id](key, who);
}
/** Every account the meter knows, shown or not, in its order, then the sign-ins it has no reading of. */
const accountList = () => withSignins(meterAccounts(), signins);
const meterAccounts = () =>
  (ns.rows.length ? toChips(ns.rows) : []).map((c, at) => ({
    id: c.id, at, name: c.name, harness: c.harness, mark: c.mark, shown: !hiddenAccounts.includes(c.id), value: c.value, bars: c.pips.slice(0, 2).map((r) => r.pct ?? 0),
  }));
const showAccount = async (account, on) => {
  await tauri("set_account_shown", { account, on });
  // The app's own word may come after this answer: the row shows what was saved either way.
  hiddenAccounts = [...hiddenAccounts.filter((id) => id !== account), ...(on ? [] : [account])];
};
const inApp = (view) => () => (inTauri ? view() : { available: false });
/** The sliders' hand on the meter. Outside the app there is no meter: nothing is asked, and its rows are not shown. */
const handOnMeter = () => (meterHand ??= createMeterHand({
  invoke: tauri,
  subscribe: (fn) => follow("meter_spot_subscribe", fn).catch((err) => log.warn("meter_spot_subscribe failed, so Settings cannot size or move the meter", err)),
  meterOn: () => meterShown,
  changed: () => {
    settingsController?.sync("meter_size");
    settingsController?.sync("meter_spot");
  },
  log,
}));
/** The faces that stand for cast `id` on its choice. */
async function castFaces(id) {
  const theme = await loadTheme(id);
  return [...ORCHESTRATOR_FACES, WORKERS[0].voice].map((face) => identity({ session_id: face, face }, theme).face2x);
}
const castOptions = Object.entries(THEME_LABELS).map(([value, label]) => ({ value, label }));
const motionNote = (whose) => (reducedMotion() ? `Your ${whose} asks for reduced motion, so they stand still either way.` : "");
const meterRow = (part) => (inTauri ? handOnMeter()[part] : { view: () => ({ available: false }) });
watchKeys();
/** The page, built the first time it opens: a wall that never shows it loads no cast for it. */
const settingsPage = () => (settingsController ??= mountSettings({
  container: settingsEl,
  invoke: tauri,
  inApp: inTauri,
  accounts: {
    list: accountList,
    write: showAccount,
    act: signinAct,
    check: () => void (inTauri && !(signins?.at && Date.now() / 1000 - signins.at < SIGNINS_FRESH_S) && checkSignins()),
    using: (a) => sessionsOn(a, latest.cards, signins?.rows ?? []),
  },
  engines: inTauri ? engineRows : null,
  bindings: {
    density: { view: () => ({ value: choice, labels: { auto: autoWords(choice, measured) } }), write: pickDensity },
    streams: { view: () => ({ value: streamsChoice, labels: { auto: autoWords(streamsChoice, streamsMeasured()) } }), write: pickStreams },
    layout: { view: () => ({ value: rooms.layout }), write: rooms.pickLayout },
    drawerText: { view: () => ({ value: String(edge.textSize), options: TEXT_SIZES.map((s) => ({ value: String(s), label: `${Math.round(s * 100)}%` })) }), write: (size) => edge.setText(size) },
    theme: {
      view: () => ({
        value: themeShown,
        options: castOptions,
        note: themeNote.textContent,
      }),
      write: chooseTheme,
      latest: true,
      flush: () => {
        flushTheme();
        return themeKept;
      },
    },
    motion: {
      view: () => ({
        value: still.on !== false,
        note: motionNote("system"),
      }),
      write: pickMotion,
    },
    palette: {
      view: () => {
        const own = paletteFor(null, cast); // what is worn with none chosen
        // Choosing that one is no change from the default to mark.
        return { value: paletteChosen === own ? null : paletteChosen, shows: paletteWorn, options: [{ value: null, label: paletteOf(own).name }], note: paletteNote };
      },
      write: (id) => turnTo(() => choosePalette(id), id === null || hueOf(id) === null || Boolean(paletteOf(id).light) !== Boolean(paletteOf(paletteWorn).light)),
      flush: () => {
        if (paletteSaving) savePalette();
        return paletteKept;
      },
    },
    meter: { view: inApp(() => ({ value: meterShown })), write: setMeter },
    opacity: {
      view: inApp(() => ({})),
      wire: (row) => wireOpacityPick({ ...row, invoke: tauri, subscribe: (fn) => subscribeOpacity(fn, { inTauri, follow }), log }),
    },
    meterSize: { ...meterRow("size") },
    meterSpot: { ...meterRow("spot") },
    whatsNew: {
      view: inApp(() => ({ value: whatsNewMark ?? true })),
      write: setWhatsNewMark,
      press: () => {
        leaveSettings(); // the list is a drawer beside the wall
        whatsNew.open();
      },
    },
    newSession: { view: inApp(nsView), write: (id) => setDefault(id || null) },
  },
  preview: {
    cast: () => cast,
    loop: stageLoop,
    faces: castFaces,
  },
  onBack: leaveSettings,
}));

/**
 * Stand `who`'s idle loop in the preview's `slot`, played by the rules of a card's; false when
 * they have none.
 */
function stageLoop(slot, who) {
  let video = slot.querySelector("video.loop");
  if (!who.loop) {
    if (video) loops.drop(video);
    return false;
  }
  if (!video) {
    video = loopVideo();
    slot.replaceChildren(video);
  }
  pointLoop(video, who.loop, 0);
  return true;
}

// Every character starts or stops at once, on the cards and in the preview; the row says why
// they stand when the system asked for it.
still.addEventListener("change", () => {
  for (const video of wall.querySelectorAll(":scope > .card video.loop")) {
    const loop = cardOf.get(video.closest(".card").dataset.key)?.loop;
    if (loop) pointLoop(video, loop, Number(video.dataset.px) || 0);
  }
  settingsController?.dress();
});
matchMedia("(prefers-reduced-motion: reduce)").addEventListener("change", () => {
  settingsController?.sync("character_motion");
  lookSheet?.paint();
});
if (served) {
  const openers = document.querySelectorAll(".look-open");
  for (const b of openers) b.append(document.querySelector("#settings-open svg").cloneNode(true));
  lookSheet = createLookSheet({
    look,
    wear: wearLook,
    faces: castFaces,
    openers,
    views: {
      card_density: () => ({ value: look.worn("card_density") }),
      palette: () => ({ value: look.worn("palette"), shows: paletteWorn }),
      character_theme: () => ({ value: look.worn("character_theme"), shows: themeShown, options: castOptions, note: themeNote.textContent }),
      character_motion: () => ({ value: look.worn("character_motion"), note: motionNote("phone") }),
    },
  });
}
/** Let the characters move, or stand them still, and save it, for the settings page. */
function pickMotion(on) {
  still.set(on);
  return inTauri ? tauri("set_character_motion", { on }) : Promise.resolve();
}
if (inTauri) {
  const known = (on) => {
    if (still.on !== null) return; // a click that came first is newer
    still.set(on !== false);
    settingsController?.sync("character_motion");
  };
  tauri("get_character_motion").then(known, () => known(true));
}

/** Whether the hash names the settings page: #settings, or #settings/accounts for a section of it. */
const atSettings = () => /^#settings(\/|$)/.test(location.hash);

/** Open the settings page, on row `row` when one is named, with the focus on its `part` where it has that, else on its control. */
function openSettings(row = null, part = undefined) {
  if (served) return;
  if (!atSettings()) history.pushState(null, "", "#settings");
  showView();
  if (row) settingsPage().reveal(row, part);
}

/**
 * Back to the cards now, without waiting for a hashchange: keyed on the page shown, not
 * the hash, since the app may clear the hash before a card is asked for (its hashchange
 * then finds the cards already shown and does nothing).
 */
function leaveSettings() {
  if (settingsEl.hidden) return;
  if (atSettings()) history.replaceState(null, "", location.pathname + location.search);
  showView();
}

let wallScroll = 0; // where the cards were scrolled to, to come back to
/**
 * Run `act` once the page has loaded: a wall made at #settings is moved to the
 * fragment by the browser after this script, which takes the scroll and focus.
 */
const afterLoad = (act) => (document.readyState === "complete" ? act() : addEventListener("load", () => setTimeout(act), { once: true }));

/** Show the page the hash names: the settings page for #settings, at the section it names, else the wall. */
function showView() {
  const settings = atSettings() && !served;
  const section = settings && location.hash.split("/")[1];
  if (section) {
    // Read once, so the same link works again.
    history.replaceState(null, "", "#settings");
    showView();
    afterLoad(() => settingsPage().goTo(section));
    return;
  }
  if (settings === !settingsEl.hidden) return;
  if (settings) {
    wallScroll = scrollY;
    // A docked or modal panel would stand over the page or hold the focus: shut while it shows.
    edge.hold();
    // The tray's Settings... can come while a portrait, an End confirmation or a menu is open over the cards.
    dismissOverlays();
  }
  settingsEl.hidden = !settings;
  bar.hidden = settings;
  mainEl.hidden = settings;
  document.documentElement.classList.toggle("settings-open", settings);
  if (settings) {
    showDay(false);
    scrollTo(0, 0);
    settingsPage().dress();
    settingsPage().refresh();
    meterHand?.refresh();
    if (inTauri) readRows(); // the accounts as they are now
    afterLoad(() => settingsEl.querySelector("#settings-search-input").focus({ preventScroll: true }));
  } else {
    settingsPage().left();
    // A card asked for from outside while Reset all still asks: the answer is no.
    for (const d of settingsEl.querySelectorAll("dialog[open]")) d.close("cancel");
    if (rooms.view === "day") showDay(true);
    showDensity(); // measured again: the cards had no size while hidden
    scrollTo(0, wallScroll);
    settingsButton.focus({ preventScroll: true });
    placeDoor(); // the bar is back: a drawer given back too tall would lose its place at the foot
    edge.release();
  }
}
settingsButton.addEventListener("click", () => openSettings());
addEventListener("hashchange", showView);
wearKeys(settingsButton, served ? [] : keysTo("settings", "agents"), "Settings");
/** Where the keys act now, for the "?" sheet: the open box, the settings page, or the wall's view. */
const keysNow = () => ({
  ...(pool.shown ? { view: pool.game } : settingsEl.hidden ? rooms.keysAt() : { view: "settings", layout: rooms.layout }),
  has: (where) => (where === "app" ? inTauri : where === "box" ? pool.shown : !served),
});
const keySheet = createKeySheet({ dialog: document.getElementById("keys-sheet"), now: keysNow });
addEventListener("keydown", (e) => {
  const act = keyRow(e, "wall", "agents")?.act; // the wall's own keys are the same on every view
  if (act === "settings" && !e.altKey && !e.shiftKey && !served) {
    e.preventDefault();
    openSettings();
    return;
  }
  // Needs you's keys work over the page as beside it, and the sheet opens over the settings page too.
  const modal = [...document.querySelectorAll(OVERLAYS)].some((o) => o.id !== "needs" && (o !== settingsEl || act !== "keys"));
  if (e.repeat || !pageKey(e, { typing: typingIn(document.activeElement), modal })) return;
  if (act === "keys" && !served) {
    e.preventDefault();
    keySheet.open();
    return;
  }
  if (act === "new" && usable(newButton)) {
    e.preventDefault();
    newList.open();
    return;
  }
  if (act !== "meter" || !inTauri) return;
  e.preventDefault();
  setMeter(!meterShown).then(
    () => {
      const held = document.getElementById("room-toast").contains(document.activeElement);
      toast.show(meterShown ? "" : `The meter is hidden. Press ${keyFor("meter")} to bring it back.`, { key: "meter" });
      if (meterShown) announce("The meter is back"); // no button here has its state
      if (held && focusLost()) [wall, document.getElementById("day-pill")].find(usable)?.focus({ preventScroll: true });
    },
    (err) => toast.show(`The meter did not change: ${err}`, { key: "meter" }),
  );
});
showView();
