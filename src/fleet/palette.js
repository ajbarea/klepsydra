// The app's palettes. One seed, a hue and how strongly it tints, makes every
// neutral surface and text and the accent, in OKLCH: a token keeps its
// lightness in every palette, so its contrast holds, and only the tint
// changes. Status colours (badge.css, --tone-*, the usage ramp) are fixed
// tokens and never come from a seed.
//
// "gray" is the stylesheets' own set and sets nothing. "paper" is the one
// light palette: wall.css and style.css hold it, under data-scheme="light".

import { contrast } from "./contrast.js";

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
const GROUNDS = ["--wall-bg", "--card-bg", "--card-quiet", "--button-bg", "--button-hover", "--plate-bg"];
const WORDS = ["--text", "--text-dim", "--text-quiet", "--text-faint", "--pill-age"];
/** Where a status colour is worn (none sits on a hovered button), and the least contrast each needs there. */
const STATUS_GROUNDS = ["--wall-bg", "--card-bg", "--card-quiet", "--plate-bg"];
const STATUS = [["--tone-needs", "#e69f00", 3], ["--tone-error", "#d55e00", 3], ["--text-error", "#e8743b", 4.5], ["--tone-working", "#d9c6a5", 4.5], ["--tone-done", "#009e73", 4.5]];
/** What a control is seen by, and the grounds it stands on (WCAG 1.4.11). */
const EDGES = [["--tone-quiet", GROUNDS], ["--grip-dot", ["--wall-bg"]]];

const TINT = 0.017; // the dial's: the warm brown's own strength
const ACCENT = [0.74, 0.115]; // the house gold's lightness and strength, at the seed's hue
const RULE = [0.48, 0.068];
const HEADING = [0.835, 0.1]; // the settings page's section names: the gold, lit

/** The OKLCH hues that mean something: amber needs you, vermilion failed. An accent near one would read as it. */
export const CALLS = { needs: 77, error: 48 };
const NEAR = { needs: 30, error: 20 };
const apart = (a, b) => Math.abs(((a - b + 540) % 360) - 180);

/** Whether an accent at `hue` could be read as a call for you; it then stays the house gold. */
export const nearCall = (hue) => Object.keys(CALLS).some((k) => apart(hue, CALLS[k]) <= NEAR[k]);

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
const HUE = /^hue:(0|[1-9]\d{0,2})$/;

/** The hue of a palette of your own ("hue:210"), or null. */
export function hueOf(id) {
  const n = Number(HUE.exec(id)?.[1] ?? Number.NaN);
  return n < 360 ? n : null;
}

/** `id` when it names a palette, named or your own; else the default. */
export const paletteId = (id) => (PALETTES.some((p) => p.id === id) || hueOf(id) !== null ? id : DEFAULT_PALETTE);

/** The palette `id` names, as { id, name, hue?, tint?, light? }. */
export function paletteOf(id) {
  const hue = hueOf(id);
  if (hue !== null) return { id, name: `Your own, ${likeName(hue)}`, hue, tint: TINT };
  return PALETTES.find((p) => p.id === id) ?? PALETTES[0];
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

/** The custom properties palette `id` sets, by name; empty for the stylesheets' own two. */
export function tokensOf(id) {
  const { hue, tint } = paletteOf(id);
  if (hue === undefined) return {};
  const out = {};
  for (const [name, [L, k]] of Object.entries(LADDER)) out[name] = hex(L, tint * k, hue);
  if (!nearCall(hue)) {
    out["--band-gold"] = hex(...ACCENT, hue);
    out["--band-line"] = hex(...RULE, hue);
    out["--heading"] = hex(...HEADING, hue);
  }
  // The backdrop's light takes the seed's colour, as faint as ever (--bg-orb*-alpha).
  out["--bg-glow"] = hex(0.7, 0.1, hue);
  out["--bg-secondary"] = hex(0.6, 0.08, (hue + 40) % 360);
  return out;
}

/** The pairs of `tokens` too faint to read, each { what, on, is, needs }; empty when every one holds. */
export function faint(tokens) {
  const out = [];
  const check = (what, fg, on, needs) => {
    const is = contrast(fg, tokens[on]);
    if (is < needs) out.push({ what, on, is, needs });
  };
  for (const on of GROUNDS) for (const w of WORDS) check(w, tokens[w], on, 4.5);
  for (const on of STATUS_GROUNDS) for (const [name, colour, needs] of STATUS) check(name, colour, on, needs);
  for (const [name, grounds] of EDGES) for (const on of grounds) check(name, tokens[name], on, 3);
  if (tokens["--band-gold"]) check("--band-gold", tokens["--band-gold"], "--card-bg", 4.5);
  if (tokens["--heading"]) check("--heading", tokens["--heading"], "--wall-bg", 4.5);
  return out;
}

/** What palette `id` looks like in small: its ground, a card, a word and an accent. */
export function swatch(id) {
  const t = tokensOf(id);
  if (paletteOf(id).light) return { ground: "#eae7e4", card: "#f9f6f3", word: "#242220", accent: "#6f5a2c" };
  return { ground: t["--wall-bg"] ?? "#12100e", card: t["--button-hover"] ?? "#312f2d", word: t["--text"] ?? "#edeae7", accent: t["--band-gold"] ?? "#c9a24a" };
}

/** The dial's track: every hue it offers, in the accent's own strength. */
export const dialTrack = () => `linear-gradient(to right, ${Array.from({ length: 13 }, (_, i) => hex(...ACCENT, (i * 30) % 360)).join(", ")})`;

/** The least contrast any word has on any ground of `tokens`: what the picker shows. */
export const leastContrast = (tokens) => Math.min(...GROUNDS.flatMap((on) => WORDS.map((w) => contrast(tokens[w], tokens[on]))));

const channels = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16)).join(" ");

/** Every custom property a palette may set on the page, so the next one starts clean. */
const NAMES = [...Object.keys(LADDER), "--band-gold", "--band-line", "--heading", "--bg-glow", "--bg-secondary", "--track", "--panel-rgb", "--badge-ring"];

/**
 * Wear palette `id` on `root` (the page's html element). `served`: the phone
 * wall, which stays dark, so Paper reads there as the default. Returns the
 * id worn.
 */
export function wear(root, id, { served = false } = {}) {
  let next = paletteId(id);
  if (served && paletteOf(next).light) next = DEFAULT_PALETTE;
  const tokens = tokensOf(next);
  if (tokens["--wall-bg"]) {
    // The gauge's own names (style.css) for two of them.
    tokens["--track"] = tokens["--ring-track"];
    tokens["--panel-rgb"] = channels(tokens["--wall-bg"]);
    tokens["--badge-ring"] = tokens["--wall-bg"]; // badge.css: the panel a badge sits on
  }
  for (const name of NAMES) {
    if (tokens[name]) root.style.setProperty(name, tokens[name]);
    else root.style.removeProperty(name);
  }
  root.dataset.palette = next;
  if (paletteOf(next).light) root.dataset.scheme = "light";
  else delete root.dataset.scheme;
  // The browser's own bar, on a phone or an installed page, takes the wall's colour.
  root.ownerDocument?.querySelector('meta[name="theme-color"]')?.setAttribute("content", tokens["--wall-bg"] ?? (paletteOf(next).light ? "#eae7e4" : "#12100e"));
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
