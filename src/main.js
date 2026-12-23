import { toRows, formatPct, rampColor, WAITING } from "./gauge.js";
import { readMode, readStops } from "./gaugeview.js";
import { dockKey, primaryChip, shownChips, toChips } from "./fleet/chips.js";
import { dockSlots, syncChips } from "./fleet/chipview.js";
import { follow } from "./ipc.js";
import { createSampler } from "./meter.js";
import { paletteFor, subscribePalette, wear } from "./fleet/palette.js";
import { wheelPixels, wheelStep, clampLevel, scaleAt } from "./zoom.js";
import { createLog } from "./log.js";
import { REDUCED_TRANSPARENCY, applyOpacity, schemeOf, subscribeOpacity, wantsSolid } from "./opacity.js";

const log = createLog("main.js");

const POLL_MS = 5_000;   // how often we re-read the account files
const TICK_MS = 15_000;  // how often the countdown re-renders between reads
const ZOOM_SHOWN_MS = 800;   // how long the new size stays on screen
const ZOOM_SAVE_MS = 400;    // settle time before the size is written to disk
const LAYOUT_WAIT_MS = 500;  // longest the first draw waits for the saved layout
const FIRST_THEME_MS = 1500; // longest the strip's first draw waits for the app to name the theme

const inTauri = Boolean(window.__TAURI_INTERNALS__ ?? window.__TAURI__);

if (new URLSearchParams(location.search).has("still")) {
  document.documentElement.dataset.still = "";
}

/** Reading the files is the only thing that differs between app and browser. */
async function readUsage() {
  try {
    if (inTauri) return await window.__TAURI__.core.invoke("read_usage");
    // Browser dev: serve src/ with a dev-fixture.json holding the same shape.
    const res = await fetch("./dev-fixture.json", { cache: "no-store" });
    return res.ok ? await res.json() : null;
  } catch (err) {
    // Missing, unreadable or malformed all mean "no data"; the gauge says it waits.
    if (inTauri) log.warnRepeat("read_usage", "read_usage failed, so the gauge shows no reading", err);
    return null;
  }
}

const frame = document.getElementById("frame");
const panel = document.getElementById("panel");
const stripEl = document.getElementById("strip");
const chipsEl = document.getElementById("chips");
const emptyEl = document.getElementById("empty");
emptyEl.textContent = WAITING;
const stubEl = document.getElementById("stub");
const grip = document.getElementById("grip");
const zoomEl = document.getElementById("zoom");

let lastPayload = null;
let lastSize = "";
let lastGrip = "";
let lastTray = "";
let zoomLevel = 0;
let wheel = null;
let zoomShown = 0;
let zoomSave = 0;
let pendingZoom = null; // {level, layout} waiting out ZOOM_SAVE_MS
let fleetSessions = [];
let fleetSpeaking = null; // keryx's line, from the same snapshot
let drawStrip = null;
let fleetFresh = false; // a snapshot the strip has not drawn yet
let allChips = []; // every account's chip, the hidden ones too
let chips = []; // the chips last drawn, which the portraits dock beside
let hidden = []; // the ids of the accounts hidden in Settings or by a right-click
let layout = null; // "compact" or "full" once known
let layoutSeq = 0; // the latest layout change; an older one still loading gives way
let started = false; // the first draw waits for the layout
let meterOn = true; // Settings' "Show the meter": hidden, nothing is read or drawn

const compact = () => layout === "compact";

/** The chips' layout for Settings' choice: Compact is linear, Full is stacked. */
const chipLayout = () => (compact() ? "linear" : "stacked");

/**
 * "compact" draws the chips in one row; anything else is the full layout. Each
 * layout keeps its own zoom, read before the switch so it draws once.
 */
async function applyLayout(next) {
  const want = next === "compact" ? "compact" : "full";
  const seq = ++layoutSeq;
  if (want === layout) return;
  saveZoomNow();
  const level = await savedZoom(want);
  if (seq !== layoutSeq) return;
  layout = want;
  document.documentElement.dataset.layout = want;
  zoomLevel = level;
  applyZoom();
  if (started) render();
}

/**
 * The harness pins a layout with ?layout=; the app follows the saved layout. Resolves
 * once the first layout is in, or after LAYOUT_WAIT_MS, so a compact gauge
 * does not open tall for a moment.
 */
function followLayout() {
  const q = new URLSearchParams(location.search).get("layout");
  if (q !== null || !inTauri) return applyLayout(q);
  return new Promise((resolve) => {
    follow("layout_subscribe", (next) => applyLayout(next).then(resolve)).catch((err) => {
      log.warn("layout_subscribe failed, so the gauge keeps its first layout", err);
      resolve();
    });
    setTimeout(resolve, LAYOUT_WAIT_MS);
  });
}

const rectOf = (el) => {
  const r = el.getBoundingClientRect();
  return [r.left, r.top, r.width, r.height];
};
/** The grab handle's rectangle, in CSS pixels from the window's top-left. */
const gripRect = () => rectOf(grip);
/**
 * The part of the gauge that takes the mouse besides the grip: the chips
 * (their hover detail and docked portraits), the loose portraits beside
 * them and the stub, as one rectangle; null when none shows.
 */
function stripRect() {
  const parts = [chipsEl, stripEl, stubEl].filter((e) => !e.hidden && (e === stubEl || e.childElementCount > 0)).map((e) => e.getBoundingClientRect());
  if (parts.length === 0) return null;
  const left = Math.min(...parts.map((r) => r.left));
  const top = Math.min(...parts.map((r) => r.top));
  return [left, top, Math.max(...parts.map((r) => r.right)) - left, Math.max(...parts.map((r) => r.bottom)) - top];
}

/**
 * Tell the window how big the gauge and strip are, so it never clips or gaps.
 * `pin` marks a zoom, which keeps the point under the pointer still. The
 * grip's and strip's new rectangles travel with the size, so the pointer
 * watcher never pairs a new position with an old hit area; the zoom worn goes
 * with it to Settings' sliders.
 */
function syncSize(pin = false) {
  if (!inTauri) return;
  const r = frame.getBoundingClientRect();
  const w = Math.ceil(r.width);
  const h = Math.ceil(r.height);
  const size = `${w}x${h}`;
  if (w < 1 || h < 1 || (size === lastSize && !pin)) return;
  lastSize = size;
  const g = gripRect();
  const strip = stripRect();
  lastGrip = `${g.join(",")}|${strip ?? ""}`;
  window.__TAURI__.core
    .invoke("set_size", { width: w, height: h, pin, grip: g, strip, level: zoomLevel, layout })
    .catch((err) => {
      lastSize = ""; // not applied; the next render tries again
      log.warnRepeat("set_size", `set_size ${size} failed; the next render tries again`, err);
    });
}

/**
 * Mirror the primary reading onto the tray icon, so the level is readable when
 * the overlay is covered or a fullscreen app is in front.
 *
 * The ramp lives in CSS, so rather than reimplement it, read back the colour
 * the browser actually computed -- that resolves `color-mix` for free.
 */
// Outside #panel, so the tray wears the theme's own ramp whatever the
// gauge's opacity does to the ink inside it.
const trayProbe = document.createElement("i");
trayProbe.style.display = "none";
document.body.append(trayProbe);

// :root's ramp changes only with the palette, so it is read once per palette,
// and the probe only when the colour asked for changes.
let trayLook = null;
let trayColour = "";
let trayRgb = [110, 110, 110];

function syncTray(primary) {
  if (!inTauri) return;
  const pct = primary?.lead?.pct ?? 0;
  let rgb = [110, 110, 110];
  if (primary) {
    const root = document.documentElement;
    trayLook ??= {
      stops: readStops(root),
      mode: readMode(root, new URLSearchParams(location.search).get("mode")),
      dim: getComputedStyle(root).getPropertyValue("--text-dim"),
    };
    // A stale reading greys, as its pips do.
    const colour = primary.stale ? trayLook.dim : rampColor(pct, trayLook.stops, trayLook.mode);
    if (colour !== trayColour) {
      trayProbe.style.backgroundColor = colour;
      const m = getComputedStyle(trayProbe).backgroundColor.match(/\d+/g);
      trayRgb = m && m.length >= 3 ? m.slice(0, 3).map(Number) : [110, 110, 110];
      trayColour = colour;
    }
    rgb = trayRgb;
  }
  const signature = `${Math.round(pct)}|${rgb.join(",")}`;
  if (signature === lastTray) return; // redraw only when it would look different
  lastTray = signature;
  window.__TAURI__.core
    .invoke("set_tray_level", { pct, r: rgb[0], g: rgb[1], b: rgb[2] })
    .catch((err) => log.warnRepeat("set_tray_level", `set_tray_level ${Math.round(pct)}% failed`, err));
}

/**
 * Report where the grab handle and the strip sit. The backend cannot know the
 * layout, and hard-coding it here would silently desync the moment the CSS
 * changes.
 */
function syncGrip() {
  if (!inTauri) return;
  const [x, y, w, h] = gripRect();
  const strip = stripRect();
  const key = `${[x, y, w, h].join(",")}|${strip ?? ""}`;
  if (w < 1 || h < 1 || key === lastGrip) return;
  lastGrip = key;
  window.__TAURI__.core.invoke("set_grip", { x, y, w, h, strip }).catch((err) => {
    lastGrip = "";
    log.warnRepeat("set_grip", `set_grip ${key} failed; the next render tries again`, err);
  });
}

/** Every account is hidden: only the stub shows. */
const allHidden = () => allChips.length > 0 && chips.length === 0;

/** Whether a portrait leaves with its account's part; with every part gone, the resting keeper too. */
function facesHidden(item) {
  if (allHidden()) return true;
  const key = dockKey(item, allChips);
  return key !== null && !chips.some((c) => c.key === key);
}

function render(pin = false) {
  if (started && !meterOn) return;
  const now = Date.now();
  const rows = toRows(lastPayload, now);
  // With no reading at all the panel waits; the Copilot placeholder alone is not a reading.
  allChips = rows.length ? toChips(rows, now) : [];
  chips = shownChips(allChips, hidden);

  emptyEl.hidden = allChips.length > 0;
  stubEl.hidden = !allHidden();
  panel.dataset.state = allChips.length === 0 ? "waiting" : "live";

  syncChips(chipsEl, chips, {
    now,
    layout: chipLayout(),
    stops: readStops(panel), // the halo's brighter ramp lives on #panel
    mode: readMode(document.documentElement, new URLSearchParams(location.search).get("mode")),
  });

  const primary = primaryChip(chips);
  document.title = primary ? `klepsydra ${formatPct(primary.lead.pct)}` : "klepsydra";
  try {
    drawStrip?.(fleetSessions, Date.now(), fleetFresh, fleetSpeaking);
  } catch (err) {
    drawStrip = null; // the gauge carries on without the strip
    stripEl.hidden = true;
    log.error(`the fleet strip could not draw ${fleetSessions.length} sessions, so it is hidden`, err);
  }
  fleetFresh = false;
  syncTray(primary);
  syncSize(pin);
  syncGrip();
}

function applyZoom() {
  document.documentElement.style.setProperty("--scale", String(scaleAt(zoomLevel)));
}

/** The harness pins a level with ?zoom=; the app keeps each layout's on disk. */
async function savedZoom(forLayout) {
  const q = new URLSearchParams(location.search).get("zoom");
  if (q !== null) return clampLevel(Number(q));
  if (!inTauri) return 0;
  try {
    return clampLevel(await window.__TAURI__.core.invoke("get_zoom", { layout: forLayout }));
  } catch (err) {
    log.warn(`get_zoom for the ${forLayout} layout failed, so the gauge opens at 100%`, err);
    return 0;
  }
}

function showZoom() {
  zoomEl.textContent = `${Math.round(scaleAt(zoomLevel) * 100)}%`;
  zoomEl.classList.add("on");
  clearTimeout(zoomShown);
  zoomShown = setTimeout(() => zoomEl.classList.remove("on"), ZOOM_SHOWN_MS);
}

// Scrolling on the grip resizes the whole gauge. The grip is the one part of
// the window that takes the mouse, so the wheel elsewhere still reaches
// whatever is underneath.
/** Write a zoom still waiting out its settle time, before anything reads it. */
function saveZoomNow() {
  clearTimeout(zoomSave);
  if (pendingZoom && inTauri) {
    const asked = pendingZoom;
    window.__TAURI__.core
      .invoke("set_zoom", asked)
      .catch((err) => log.error(`set_zoom ${JSON.stringify(asked)} was not saved`, err));
  }
  pendingZoom = null;
}

/**
 * Wear zoom `next`, from a scroll on the grip (`pin`: the point under the pointer
 * stays still) or Settings' slider (it grows away from the edges it sits nearest).
 */
function zoomTo(next, pin) {
  const level = clampLevel(next);
  if (level === zoomLevel) return;
  zoomLevel = level;
  applyZoom();
  showZoom();
  lastSize = ""; // sent even at the same size: Settings waits to hear the level
  render(pin);
  // Saved under the layout it was set in; a layout switch saves it at once.
  pendingZoom = { level: zoomLevel, layout };
  clearTimeout(zoomSave);
  zoomSave = setTimeout(saveZoomNow, ZOOM_SAVE_MS);
}

grip.addEventListener("wheel", (e) => {
  e.preventDefault();
  if (layout === null) return; // a zoom is saved per layout, so wait for it
  const r = wheelStep(wheel, wheelPixels(e.deltaY, e.deltaMode), performance.now());
  wheel = r.state;
  zoomTo(zoomLevel + r.steps, true);
}, { passive: false });
// A size from Settings' slider, for the layout it was asked in: each keeps its own.
if (inTauri)
  follow("meter_level_subscribe", (asked) => {
    if (asked?.layout === layout) zoomTo(asked.level, false);
  }).catch((err) => log.warn("meter_level_subscribe failed, so Settings cannot size the gauge", err));

// A right-click on an account's part offers to hide it; the app draws the menu,
// since this window is only as big as the meter.
chipsEl.addEventListener("contextmenu", (e) => {
  const key = e.target.closest(".chip")?.dataset.key;
  const chip = chips.find((c) => c.key === key);
  if (!chip) return;
  e.preventDefault();
  if (inTauri) window.__TAURI__.core.invoke("account_menu", { account: chip.id, name: chip.name }).catch((err) => log.error("account_menu did not open", err));
});
stubEl.addEventListener("click", () => {
  if (inTauri) window.__TAURI__.core.invoke("choose_accounts").catch((err) => log.error("choose_accounts did not open Settings", err));
});

async function poll() {
  const payload = await readUsage();
  if (!sampler.shown) return; // hidden while it was read
  lastPayload = payload;
  render();
}
const sampler = createSampler({ read: poll, readMs: POLL_MS, draw: () => render(), drawMs: TICK_MS });

/** A snapshot from the fleet reader; it alone sets the strip's pulse baseline. */
function receiveFleet(message) {
  if (!Array.isArray(message?.sessions)) return;
  fleetSessions = message.sessions;
  fleetSpeaking = message.speaking ?? null;
  fleetFresh = true;
  render();
}

/**
 * Load the strip and follow the fleet. The strip is a module of its own, so a
 * failure there leaves the gauge as it was.
 */
async function startFleet() {
  try {
    const { mountStrip } = await import("./fleet/strip.js");
    const { subscribe, subscribeTheme } = await import("./fleet/feed.js");
    const { THEME_WAIT_MS, loadTheme, loadedTheme, themeFile } = await import("./fleet/theme.js");
    let theme = loadedTheme(null);
    let wanted = null;
    // The strip first draws in the theme worn, never another first: it waits
    // for the app to name it, at most FIRST_THEME_MS (else Kourai), then for
    // its file, at most THEME_WAIT_MS, after which it draws in Kourai and
    // turns when the file comes.
    let ready;
    let noWord = 0;
    const first = new Promise((r) => {
      ready = r;
      noWord = setTimeout(r, FIRST_THEME_MS);
    });
    subscribeTheme((id) => {
      clearTimeout(noWord);
      setTimeout(ready, THEME_WAIT_MS); // a file that never answers holds the first draw no longer
      wanted = id;
      loadTheme(id)
        .then((next) => {
          if (wanted !== id || next === theme) return;
          theme = next;
          castWorn = next;
          wearPalette();
          render();
        }, (err) => log.warn(`the strip's theme ${id} could not be loaded from ${themeFile(id)}`, err))
        .finally(ready);
    });
    await first;
    drawStrip = mountStrip(stripEl, {
      open: (id) =>
        inTauri && window.__TAURI__.core.invoke("open_wall", { focus: id ?? "" }).catch((err) => log.error(`open_wall for ${id ? `session ${id}` : "the keeper"} failed`, err, { session_id: id ?? null })),
      cast: () => theme,
      // Each portrait docks beside its account's chip; the clicks reach them there.
      dock: { slots: () => dockSlots(chipsEl), of: (item) => dockKey(item, chips), hides: facesHidden },
      root: panel,
    });
    subscribe(receiveFleet);
  } catch (err) {
    drawStrip = null;
    stripEl.hidden = true;
    log.error("the fleet strip could not start, so the gauge runs without it", err);
  }
}

// Exposed so the visual-check harness can drive states without live files.
window.__klepsydra = {
  set(p) { lastPayload = p; render(); },
  fleet: receiveFleet,
};

// The background opacity: live from the app, and again when the palette
// changes, or when the system asks for less transparency, which draws the
// panel solid.
let opacity = null;
let ink; // the ink last worn, so a step that keeps it costs no redraw
function wearOpacity() {
  if (opacity === null) return;
  const next = applyOpacity(document.documentElement, opacity, schemeOf(window), wantsSolid(window));
  if (next !== ink && started) render(); // the pips' colours follow the ink's ramp
  ink = next;
}
subscribeOpacity((v) => {
  opacity = v;
  wearOpacity();
}, { inTauri, follow, search: location.search });
// The palette chosen on the wall's settings page, else the theme's own.
let palette = null;
let castWorn = null; // the character theme the strip wears
function wearPalette() {
  wear(document.documentElement, paletteFor(palette, castWorn));
  trayLook = null;
  wearOpacity(); // the halo starts lower on a light panel
  if (started) render(); // the pips and the tray take the palette's ramp now, not at the next tick
}
subscribePalette((id) => {
  palette = id;
  wearPalette();
}, { inTauri, follow, log, search: location.search });
window.matchMedia(REDUCED_TRANSPARENCY).addEventListener("change", wearOpacity);

if (inTauri)
  follow("meter_subscribe", (on) => {
    meterOn = Boolean(on);
    lastTray = ""; // hiding put the plain icon in the tray: the next reading draws its level again
    if (started) sampler.set(meterOn);
  }).catch((err) => log.warn("meter_subscribe failed, so the gauge runs whether or not it shows", err));

if (inTauri)
  follow("hidden_accounts_subscribe", (ids) => {
    hidden = Array.isArray(ids) ? ids : [];
    if (started) render();
  }).catch((err) => log.warn("hidden_accounts_subscribe failed, so the gauge shows every account", err));
else hidden = (new URLSearchParams(location.search).get("hide") ?? "").split(",");

await followLayout();
// No word from the app in time: draw the full layout; a late word still applies.
if (layoutSeq === 0) await applyLayout("full");
started = true;
startFleet();
sampler.set(meterOn);
