// The app's palettes. One seed, a hue and how strongly it tints, makes every
// neutral surface and text and the accent, in OKLCH: a token keeps its
// lightness in every palette, so its contrast holds, and only the tint
// changes. Status colours (badge.css, --tone-*, the usage ramp) are fixed
// tokens and never come from a seed.
//
// Every palette has a light twin of the same hue, with lightnesses of its own
// (LIGHT_LADDER): "ocean" and "ocean:light", "hue:210" and "hue:210:light".
// "gray" and its light twin "paper" are the stylesheets' own sets and set
// nothing: wall.css and style.css hold them, Paper under data-scheme="light".

import { contrast, oklab } from "./contrast.js";

/** Each neutral token's lightness, and how far the seed's tint reaches it: most in the middle, where a tint is seen least. */
const LADDER = {
  "--plinth-bg": [0.156, 0.8],
  "--wall-bg": [0.175, 0.9],
  "--card-quiet": [0.193, 0.95],
  "--plate-bg": [0.197, 0.95],
  "--card-bg": [0.219, 1],
  "--button-bg": [0.266, 1.2],
  "--ring-track": [0.29, 1.3],
  "--button-hover": [0.307, 1.4],
  "--card-line": [0.318, 1.5],
  "--button-line": [0.369, 1.6],
  "--dim-light-with": [0.377, 1.6],
  "--grip-dot": [0.51, 1.6], // the gauge's
  "--tone-quiet": [0.648, 1.6],
  "--text-faint": [0.681, 1.6],
  "--text-quiet": [0.72, 1.6],
  "--text-dim": [0.759, 1.5],
  "--pill-age": [0.79, 1.4],
  "--text": [0.939, 0.7],
};
/** The light twins' ladder, in Paper's own lightnesses. Near white sRGB holds little tint, so the grounds take it whole and the lines carry more. */
const LIGHT_LADDER = {
  "--card-bg": [0.975, 0.4],
  "--card-quiet": [0.951, 0.7],
  "--button-bg": [0.932, 0.9],
  "--wall-bg": [0.929, 0.95],
  "--ring-track": [0.899, 1.1],
  "--button-hover": [0.893, 1.2],
  "--card-line": [0.847, 1.7],
  "--button-line": [0.794, 1.9],
  "--grip-dot": [0.6, 1.8],
  "--tone-quiet": [0.55, 1.9],
  "--text-faint": [0.485, 1.8],
  "--text-quiet": [0.462, 1.8],
  "--text-dim": [0.44, 1.8],
  "--pill-age": [0.421, 1.8],
  "--text": [0.253, 1.4],
};
/** What a light twin keeps from its dark one: the stage a figure is lit on. */
const STAGE = ["--plinth-bg", "--plate-bg", "--dim-light-with", "--band-gold", "--band-line"];
const GROUNDS = ["--wall-bg", "--card-bg", "--card-quiet", "--button-bg", "--button-hover", "--plate-bg"];
const WORDS = ["--text", "--text-dim", "--text-quiet", "--text-faint", "--pill-age"];
/** Where a status colour is worn (none sits on a hovered button), and the least contrast each needs there. */
const STATUS_GROUNDS = ["--wall-bg", "--card-bg", "--card-quiet", "--plate-bg"];
/** The same on a light page (wall.css data-scheme="light"), its words apart from its marks. */
const LIGHT_GROUNDS = ["--wall-bg", "--card-bg", "--card-quiet", "--button-bg", "--button-hover"];
const LIGHT_STATUS = [["--tone-needs", "#ac6700", 3], ["--text-needs", "#8a5200", 4.5], ["--tone-error", "#d55e00", 3], ["--text-error", "#a83a08", 4.5], ["--tone-working", "#6a5640", 4.5], ["--tone-done", "#00805c", 3], ["--text-done", "#006b4d", 4.5]];
const STATUS = [["--tone-needs", "#e69f00", 3], ["--tone-error", "#d55e00", 3], ["--text-error", "#e8743b", 4.5], ["--tone-working", "#d9c6a5", 4.5], ["--tone-done", "#009e73", 4.5]];
/** What a control is seen by, and the grounds it stands on (WCAG 1.4.11). */
const EDGES = [["--tone-quiet", GROUNDS], ["--grip-dot", ["--wall-bg"]]];

const TINT = 0.017; // the dial's: the warm brown's own strength
const ACCENT = [0.74, 0.115]; // the house gold's lightness and strength, at the seed's hue
const RULE = [0.48, 0.068];
const HEADING = [0.835, 0.1]; // the settings page's section names: the gold, lit
const LIGHT_HEADING = [0.44, 0.095];
const LIGHT_GOLD = [0.5, 0.115]; // the accent as ink on a light page
// The orchestrator's card: the seed's own hue as a deep ground, near the tones Material 3 gives
// its emphasized surface (primaryContainer: 30 dark, 90 light). research(2026-12)
const HALL = [0.32, 0.06];
const LIGHT_HALL = [0.86, 0.05];
/** The orchestrator's hue where the seed's own would read as a call: copper, clear of amber and of an error's red fill, and at
 *  this depth a brown, not the vermilion of the same hue. The stylesheets' own two wear it. */
export const COPPER = 48;
const RED = 29; // --danger-bg, an error's fill: a ground this near it reads as one

/** The OKLCH hues that mean something: amber needs you, vermilion failed. An accent near one would read as it. */
export const CALLS = { needs: 77, error: 48 };
const NEAR = { needs: 30, error: 20 };
const apart = (a, b) => Math.abs(((a - b + 540) % 360) - 180);

/** Whether an accent at `hue` could be read as a call for you; it then stays the house gold. */
export const nearCall = (hue) => Object.keys(CALLS).some((k) => apart(hue, CALLS[k]) <= NEAR[k]);

/** The orchestrator's hue on a palette of `hue`: its own, or copper where that would read as amber or red. */
export const hallHue = (hue) => (nearCall(hue) || apart(hue, RED) <= 11 ? COPPER : hue);

/** The orchestrator's ground on a palette of `hue`, dark or light. */
export const hallOf = (hue, light = false) => hex(...(light ? LIGHT_HALL : HALL), hallHue(hue));

/** The palettes in the picker's order, the default first. */
export const PALETTES = [
  { id: "gray", name: "Warm gray" },
  { id: "brown", name: "Warm brown", hue: 72, tint: TINT },
  { id: "rose", name: "Rose", hue: 8, tint: 0.016 },
  { id: "plum", name: "Plum", hue: 325, tint: 0.02 },
  { id: "iris", name: "Iris", hue: 285, tint: 0.022 },
  { id: "ocean", name: "Ocean", hue: 220, tint: 0.018 },
  { id: "forest", name: "Forest", hue: 155, tint: 0.016 },
  { id: "paper", name: "Paper", light: true },
];
export const DEFAULT_PALETTE = "gray";
const HUE = /^hue:(0|[1-9]\d{0,2})(?::light)?$/;
const LIGHT = ":light";

/** The hue of a palette of your own ("hue:210", "hue:210:light"), or null. */
export function hueOf(id) {
  const n = Number(HUE.exec(id)?.[1] ?? Number.NaN);
  return n < 360 ? n : null;
}

/** The palettes to pick from in one scheme, in order; each scheme starts with the stylesheets' own. */
export const DARK = PALETTES.filter((p) => !p.light);
export const LIGHTS = [PALETTES.find((p) => p.light), ...DARK.filter((p) => p.hue !== undefined).map((p) => ({ ...p, id: p.id + LIGHT, light: true }))];
const NAMED = new Map([...DARK, ...LIGHTS].map((p) => [p.id, p]));

/** `id` when it names a palette, named or your own; else the default. */
export const paletteId = (id) => (NAMED.has(id) || hueOf(id) !== null ? id : DEFAULT_PALETTE);

/** The palette `id` names, as { id, name, hue?, tint?, light? }. */
export function paletteOf(id) {
  const hue = hueOf(id);
  if (hue !== null) return { id, name: `Your own, ${likeName(hue)}`, hue, tint: TINT, ...(id.endsWith(LIGHT) && { light: true }) };
  return NAMED.get(id) ?? PALETTES[0];
}

/** Palette `id` in the scheme asked for: itself, or its twin of the same hue. */
export function twin(id, light) {
  const p = paletteOf(id);
  if (Boolean(p.light) === light) return p.id;
  if (p.hue === undefined) return light ? "paper" : DEFAULT_PALETTE;
  return light ? p.id + LIGHT : p.id.slice(0, -LIGHT.length);
}

/** What `hue` looks like, in the words of the nearest named palette. */
export function likeName(hue) {
  const seeds = PALETTES.filter((p) => p.hue !== undefined);
  const near = seeds.reduce((a, b) => (apart(hue, b.hue) < apart(hue, a.hue) ? b : a));
  return `${near.name.toLowerCase()}-like`;
}

const toSrgb = (c) => (c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055);
function rgb(L, C, h) {
  const a = C * Math.cos((h * Math.PI) / 180);
  const b = C * Math.sin((h * Math.PI) / 180);
  const l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3;
  const m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3;
  const s = (L - 0.0894841775 * a - 1.291485548 * b) ** 3;
  return [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ].map(toSrgb);
}
/** An OKLCH colour as #rrggbb, its chroma lowered until sRGB holds it, so the lightness stays. */
export function hex(L, C, h) {
  let c = C;
  let v = rgb(L, c, h);
  while (c > 0 && v.some((x) => x < -0.0005 || x > 1.0005)) {
    c = Math.max(0, c - 0.002);
    v = rgb(L, c, h);
  }
  return `#${v.map((x) => Math.round(Math.min(1, Math.max(0, x)) * 255).toString(16).padStart(2, "0")).join("")}`;
}

/** `colour` with its hue and strength kept, its lightness lowered until it holds `min` on every one of `grounds`. */
export function deepened(colour, grounds, min) {
  const [L, a, b] = oklab(colour);
  const [C, h] = [Math.hypot(a, b), (Math.atan2(b, a) * 180) / Math.PI];
  let l = L;
  let out = colour;
  while (l > 0 && !grounds.every((on) => contrast(out, on) >= min)) out = hex((l -= 0.01), C, h);
  return out;
}

/** The custom properties palette `id` sets, by name; empty for the stylesheets' own two. */
export function tokensOf(id) {
  const { hue, tint, light } = paletteOf(id);
  if (hue === undefined) return {};
  if (light) return lightTokens(id, hue, tint);
  const out = {};
  for (const [name, [L, k]] of Object.entries(LADDER)) out[name] = hex(L, tint * k, hue);
  if (!nearCall(hue)) {
    out["--band-gold"] = hex(...ACCENT, hue);
    out["--band-line"] = hex(...RULE, hue);
    out["--heading"] = hex(...HEADING, hue);
  }
  out["--hall"] = hallOf(hue);
  // The backdrop's light takes the seed's colour, as faint as ever (--bg-orb*-alpha).
  out["--bg-glow"] = hex(0.7, 0.1, hue);
  out["--bg-secondary"] = hex(0.6, 0.08, (hue + 40) % 360);
  return out;
}

function lightTokens(id, hue, tint) {
  const dark = tokensOf(twin(id, false));
  const out = Object.fromEntries(STAGE.filter((n) => dark[n]).map((n) => [n, dark[n]]));
  for (const [name, [L, k]] of Object.entries(LIGHT_LADDER)) out[name] = hex(L, tint * k, hue);
  if (!nearCall(hue)) {
    out["--heading"] = hex(...LIGHT_HEADING, hue);
    out["--gold-ink"] = hex(...LIGHT_GOLD, hue);
  }
  out["--hall"] = hallOf(hue, true);
  out["--bg-glow"] = dark["--bg-glow"];
  out["--bg-secondary"] = dark["--bg-secondary"];
  return out;
}

/** The pairs of `tokens` too faint to read, each { what, on, is, needs }; empty when every one holds. `light`: a light twin's. */
export function faint(tokens, { light = false } = {}) {
  const out = [];
  const check = (what, fg, on, needs) => {
    const is = contrast(fg, tokens[on]);
    if (is < needs) out.push({ what, on, is, needs });
  };
  const grounds = light ? LIGHT_GROUNDS : GROUNDS;
  for (const on of grounds) for (const w of WORDS) check(w, tokens[w], on, 4.5);
  for (const on of light ? LIGHT_GROUNDS.slice(0, 3) : STATUS_GROUNDS) for (const [name, colour, needs] of light ? LIGHT_STATUS : STATUS) check(name, colour, on, needs);
  if (light) {
    for (const on of grounds) check("--tone-quiet", tokens["--tone-quiet"], on, 3);
    check("--grip-dot", tokens["--grip-dot"], "--wall-bg", 3);
    for (const name of ["--heading", "--gold-ink"]) if (tokens[name]) check(name, tokens[name], "--wall-bg", 4.5);
    return out;
  }
  for (const [name, grounds] of EDGES) for (const on of grounds) check(name, tokens[name], on, 3);
  if (tokens["--band-gold"]) check("--band-gold", tokens["--band-gold"], "--card-bg", 4.5);
  if (tokens["--heading"]) check("--heading", tokens["--heading"], "--wall-bg", 4.5);
  return out;
}

/** What palette `id` looks like in small: its ground, a card, a word and an accent. */
export function swatch(id) {
  const t = tokensOf(id);
  if (paletteOf(id).light) return { ground: t["--wall-bg"] ?? "#eae7e4", card: t["--card-bg"] ?? "#f9f6f3", word: t["--text"] ?? "#242220", accent: t["--gold-ink"] ?? "#7d5a00" };
  return { ground: t["--wall-bg"] ?? "#12100e", card: t["--button-hover"] ?? "#312f2d", word: t["--text"] ?? "#edeae7", accent: t["--band-gold"] ?? "#c9a24a" };
}

/** The dial's track: every hue it offers, in the accent's own strength in that scheme. */
export const dialTrack = (light = false) => `linear-gradient(to right, ${Array.from({ length: 13 }, (_, i) => hex(...(light ? [0.62, 0.115] : ACCENT), (i * 30) % 360)).join(", ")})`;

/** The least contrast any word has on any ground of `tokens`: what the picker shows. */
export const leastContrast = (tokens, light = false) => Math.min(...(light ? LIGHT_GROUNDS : GROUNDS).flatMap((on) => WORDS.map((w) => contrast(tokens[w], tokens[on]))));

const channels = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16)).join(" ");

/** Every custom property a palette may set on the page, so the next one starts clean. */
const NAMES = [...Object.keys(LADDER), "--band-gold", "--band-line", "--heading", "--gold-ink", "--hall", "--bg-glow", "--bg-secondary", "--track", "--panel-rgb", "--badge-ring"];

/**
 * Wear palette `id` on `root` (the page's html element); returns the id worn.
 * @part Palette: the colors of every surface, text and accent, worn by a page as tokens. Not: a status color, which no palette changes.
 */
export function wear(root, id) {
  const next = paletteId(id);
  const { light } = paletteOf(next);
  const tokens = tokensOf(next);
  if (tokens["--wall-bg"]) {
    // The gauge's own names (style.css) for two of them.
    tokens["--track"] = tokens["--ring-track"];
    tokens["--panel-rgb"] = channels(tokens[light ? "--card-bg" : "--wall-bg"]);
    if (!light) tokens["--badge-ring"] = tokens["--wall-bg"]; // badge.css: the panel a badge sits on
  }
  for (const name of NAMES) {
    if (tokens[name]) root.style.setProperty(name, tokens[name]);
    else root.style.removeProperty(name);
  }
  root.dataset.palette = next;
  if (light) root.dataset.scheme = "light";
  else delete root.dataset.scheme;
  // The browser's own bar, on a phone or an installed page, takes the wall's colour.
  root.ownerDocument?.querySelector('meta[name="theme-color"]')?.setAttribute("content", tokens["--wall-bg"] ?? (light ? "#eae7e4" : "#12100e"));
  return next;
}

/** The palette to wear: the one chosen, else the character theme's own, else the default. */
export const paletteFor = (chosen, theme) => paletteId(chosen ?? theme?.palette);

/**
 * Follow the palette chosen, null for none: the app's saved one, then each
 * change; in a browser the page's `?palette=`, once. The phone's comes on
 * each snapshot instead.
 */
export function subscribePalette(onPalette, { inTauri, follow, log, search = "" }) {
  if (inTauri)
    follow("palette_subscribe", onPalette).catch((err) => {
      log.warn("palette_subscribe failed, so this window wears the default palette", err);
      onPalette(null);
    });
  else onPalette(new URLSearchParams(search).get("palette"));
}
