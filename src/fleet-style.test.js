import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { TONES, medallionSvg } from "./fleet/medallion.js";
import { contrast, mix, mixOklab, readableOn } from "./fleet/contrast.js";
import { BAND, RINGS, bandGrounds } from "./fleet/model.js";
// Every character in every theme (themes/*.json): a theme's accent meets each check the Kourai cast does.
const everyCharacter = () =>
  ["kourai", "professions", "dicebear"].flatMap((id) => Object.values(JSON.parse(read(`./fleet/themes/${id}.json`)).characters));

const read = (f) => readFileSync(new URL(f, import.meta.url), "utf8");
const badgeCss = read("./fleet/badge.css");
const WALL_CSS = read("./fleet/wall.css");
/** The body of the rule `sel {` that opens a line of `css` (indented in an at-rule or a nest), its nested rules included. */
const block = (sel, css = WALL_CSS) => {
  const at = css.match(new RegExp(`\\n\\s*${sel.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")} \\{`));
  if (!at) return "";
  const from = at.index + at[0].length;
  for (let i = from, depth = 1; i < css.length; i++) {
    if (css[i] === "{") depth++;
    else if (css[i] === "}" && --depth === 0) return css.slice(from, i);
  }
  return "";
};
const token = (css, name) => css.match(new RegExp(`${name}:\\s*([^;]+);`))?.[1].trim();

/** Columns that `repeat(auto-fill, minmax(min, 1fr))` makes in a viewport `width` wide. */
const columnsAt = (width, { min, gap, pad }) => Math.max(1, Math.floor((width - 2 * pad + gap) / (min + gap)));

/** `rgba(r, g, b, a)` laid over an opaque "#rrggbb", as "#rrggbb". */
function over(rgba, hex) {
  const [r, g, b, a] = rgba.match(/[\d.]+/g).map(Number);
  const base = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
  return `#${[r, g, b].map((c, i) => Math.round(c * a + base[i] * (1 - a)).toString(16).padStart(2, "0")).join("")}`;
}

/** Each tone's shape fill and stroke and its ink, resolved through badge.css's tokens. */
function tones(css) {
  const value = (decl, prop) => decl.match(new RegExp(`${prop}:\\s*var\\((--[\\w-]+)\\)`))?.[1];
  const ring = token(css, "--badge-ring");
  const out = {};
  for (const [, tone, part, decl] of css.matchAll(/\.tone-(\w+) \.(shape|ink) \{([^}]*)\}/g)) {
    out[tone] ??= { fill: null, stroke: ring, ink: null };
    if (part === "shape") {
      out[tone].fill = token(css, value(decl, "fill"));
      if (value(decl, "stroke")) out[tone].stroke = token(css, value(decl, "stroke"));
    } else out[tone].ink = token(css, value(decl, "fill"));
  }
  return { ring, tones: out };
}

test("every badge meets 3:1 against the strip's backdrop, and its symbol against the badge", () => {
  const { ring, tones: all } = tones(badgeCss);
  assert.deepEqual(Object.keys(all).sort(), ["done", "error", "needs", "quiet", "working"]);
  // The ring is the panel's own colour: what every badge sits on.
  // At the default opacity: the alpha is the setting's token.
  const style = read("./style.css");
  const panel = token(style, "--panel-bg").replace("var(--panel-rgb)", token(style, "--panel-rgb")).replace("var(--panel-alpha)", token(style, "--panel-alpha"));
  assert.equal(over(panel, ring), ring.toLowerCase(), "ring matches the panel over a dark desktop");
  const onWhite = over(panel, "#ffffff");
  for (const [tone, t] of Object.entries(all)) {
    const edge = tone === "quiet" ? t.stroke : t.fill;
    assert.ok(contrast(edge, ring) >= 3, `${tone} against the ring: ${contrast(edge, ring).toFixed(2)}`);
    if (tone === "quiet") {
      assert.ok(contrast(edge, onWhite) >= 3, `quiet outline over a light desktop: ${contrast(edge, onWhite).toFixed(2)}`);
    }
    assert.ok(contrast(t.ink, t.fill) >= 3, `${tone} symbol: ${contrast(t.ink, t.fill).toFixed(2)}`);
  }
});

test("the Okabe-Ito tones are the spec's", () => {
  assert.deepEqual(
    ["--badge-needs", "--badge-error", "--badge-working", "--badge-done"].map((t) => token(badgeCss, t)),
    ["#e69f00", "#d55e00", "#0072b2", "#009e73"],
  );
});

test("badges take their size from where they sit", () => {
  assert.doesNotMatch(badgeCss.replace(/\/\*[\s\S]*?\*\//g, ""), /\d+(\.\d+)?px/);
});

/** wall.css's tokens for a density, var() references resolved to px. */
function densityPx(css, density) {
  const block = (sel) => css.match(new RegExp(`(?:^|\\n)${sel.replace(/[[\]"=]/g, "\\$&")} \\{([^}]*)\\}`))?.[1] ?? "";
  const tokens = (b) => Object.fromEntries([...b.matchAll(/(--[\w-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
  const set = { ...tokens(block(":root")), ...(density === "compact" ? tokens(block('[data-density="compact"]')) : {}) };
  const px = (v) => v.replace(/var\((--[\w-]+)\)/g, (_, n) => px(set[n])).trim();
  return (name) => px(set[name]).split(/\s+/).map(parseFloat);
}

test("the wall fits four columns at 1920 px and reflows below, in either density", () => {
  const wallCss = read("./fleet/wall.css");
  const SCROLLBAR = 17;
  for (const density of ["comfortable", "compact"]) {
    const px = densityPx(wallCss, density);
    const tokens = { min: px("--card-min")[0], gap: px("--card-gap")[0], pad: px("--wall-pad")[0] };
    assert.equal(columnsAt(1920 - SCROLLBAR, tokens), 4, density);
    assert.equal(columnsAt(1920, tokens), 4, `${density}, no scrollbar`);
    assert.equal(columnsAt(960, tokens), 2, `${density}, half the screen`);
    assert.equal(columnsAt(800 - SCROLLBAR, tokens), 1, density);
  }
  assert.equal(columnsAt(1280 - SCROLLBAR, { min: 420, gap: 16, pad: 28 }), 2);
});

test("both densities step on one spacing scale, and compact is the 12 px grid the issue asks for", () => {
  const css = read("./fleet/wall.css");
  const scale = [...css.matchAll(/--space-\d+:\s*([\d.]+)px;/g)].map((m) => Number(m[1]));
  assert.ok(scale.length >= 6 && scale.every((v, i) => i === 0 || v > scale[i - 1]), "an ascending scale");
  const compact = css.match(/\n\[data-density="compact"\] \{([^}]*)\}/)[1];
  for (const [, name, value] of compact.matchAll(/(--[\w-]+):\s*([^;]+);/g)) {
    if (["--wall-face", "--face-inset", "--band-h"].includes(name)) continue; // portrait and band geometry, not spacing
    assert.match(value, /^(var\(--space-\d+\)\s*)+$/, `${name} steps on the scale`);
  }
  const comfortable = densityPx(css, "comfortable");
  const tight = densityPx(css, "compact");
  assert.deepEqual([comfortable("--card-gap")[0], comfortable("--wall-pad")[0]], [16, 28], "comfortable is unchanged");
  assert.deepEqual([tight("--card-gap")[0], tight("--wall-pad")[0]], [12, 12]);
  assert.deepEqual(comfortable("--card-pad"), [0, 18, 12], "comfortable's band takes the top");
  assert.equal(comfortable("--wall-face")[0], 80);
  assert.equal(tight("--wall-face")[0], 64, "the compact face grew for #44");
});

test("both densities keep Open terminal and Clear at 24x24 px or more", () => {
  const css = read("./fleet/wall.css");
  const rule = (sel) => css.match(new RegExp(`${sel.replace(/[.[\]"=]/g, "\\$&")} \\{([^}]*)\\}`))?.[1] ?? "";
  const px = (decl, prop) => parseFloat(decl.match(new RegExp(`(?:^|[\\s;])${prop}:\\s*([\\d.]+)px`))?.[1] ?? "NaN");
  const buttons = rule('[data-density="compact"] .jump,\n[data-density="compact"] .clear');
  assert.ok(px(buttons, "min-height") >= 24 && px(buttons, "min-width") >= 24, "Open terminal and Clear");
  assert.ok(px(rule(".actions .jump, .actions .clear, .actions .undo"), "min-height") >= 24, "comfortable Open terminal, Clear and Undo");
  // The needs fill and the accent marker are the base rules', untouched by compact.
  assert.doesNotMatch(buttons, /background|box-shadow|border/);
  assert.doesNotMatch(css, /(?<!:not\()\[data-density="compact"\][^{]*\.jump\[data-kind/);
});

test("the wall's text meets 4.5:1 on live and quiet cards", () => {
  const css = read("./fleet/wall.css");
  for (const bg of ["--card-bg", "--card-quiet"]) {
    for (const fg of ["--text", "--text-dim", "--text-error", "--text-quiet", "--text-faint", "--pill-age"]) {
      const r = contrast(token(css, fg), token(css, bg));
      assert.ok(r >= 4.5, `${fg} on ${bg}: ${r.toFixed(2)}`);
    }
  }
  for (const bg of ["--wall-bg", "--button-bg"]) {
    for (const fg of ["--text", "--text-dim", "--text-quiet", "--text-faint", "--pill-age"]) {
      const r = contrast(token(css, fg), token(css, bg));
      assert.ok(r >= 4.5, `${fg} on ${bg}: ${r.toFixed(2)}`);
    }
  }
  assert.ok(contrast(token(css, "--tone-working"), token(css, "--card-bg")) >= 3, "working edge");
  // Fades are entrances (the empty state, an arrival's banner) that end at full opacity; nothing settles dimmed.
  const settled = css.replace(/\/\*[\s\S]*?\*\//g, "").replace(/@keyframes [\w-]+ \{[\s\S]*?\}\s*\}/g, "");
  assert.doesNotMatch(settled, /opacity:/, "dimming is by colour, so dimmed text keeps its contrast");
});

test("the ring's fades and the dimming respect reduced motion and keep the face visible", () => {
  const css = read("./fleet/wall.css");
  assert.match(css, /@media \(prefers-reduced-motion: reduce\) \{\s*\* \{ transition: none !important; animation: none !important; \}/);
  assert.match(css, /\.card\.dim \.face \{[^}]*filter:/);
  assert.match(read("./fleet/wall.js"), /if \(reducedMotion\(\)\) path\.remove\(\)/, "a leaving segment goes at once");
});

test("an agent's arc differs from a shell's by width alone: solid, one colour, no dash", () => {
  const css = read("./fleet/wall.css");
  const rule = (sel) => css.match(new RegExp(`${sel.replace(/\./g, "\\.")} \\{([^}]*)\\}`))?.[1] ?? "";
  assert.doesNotMatch(css, /stroke-dasharray/, "no dashes anywhere on the wall");
  assert.match(rule(".ring .seg"), /stroke: var\(--crew\)/, "one colour for both kinds");
  assert.doesNotMatch(css, /\.ring \.seg\.(agent|shell)/, "no rule tells the kinds apart but their width");
});

test("an agent with no character is gold, not the needs-you amber, and reads on the card", () => {
  const css = read("./fleet/wall.css");
  const gold = token(css, "--crew-gold");
  assert.notEqual(gold.toLowerCase(), token(badgeCss, "--badge-needs").toLowerCase(), "amber means needs you");
  assert.ok(contrast(gold, token(css, "--card-bg")) >= 3);
  assert.ok(contrast(token(css, "--ring-track"), token(css, "--card-bg")) < 1.5, "an empty ring stays quiet");
});

test("a badge on the wall is ringed in its card's colour", () => {
  const css = read("./fleet/wall.css");
  assert.match(css, /\.card \{[^}]*--badge-ring: var\(--card-bg\)/);
  assert.match(css, /\.card\.dim \{[^}]*--badge-ring: var\(--card-quiet\)/);
});

test("the wall's error text is readable on its card at 14 px", () => {
  const wallCss = read("./fleet/wall.css");
  const ratio = contrast(token(wallCss, "--text-error"), token(wallCss, "--card-bg"));
  assert.ok(ratio >= 4.5, `error text on the card: ${ratio.toFixed(2)}`);
  assert.match(wallCss, /\.error \{ color: var\(--text-error\)/);
});

test("a portrait is 28 px at 100%, and the strip's rules are in the zoomed stylesheet", () => {
  const css = read("./style.css");
  assert.equal(token(css, "--face-size"), "28px");
  for (const rule of ["#frame {", "#strip {", ".face {", ".face .badge {"]) assert.ok(css.includes(rule), rule);
});

test("the strip starts hidden, so the gauge looks as before until a fleet arrives", () => {
  assert.match(read("./index.html"), /<div id="strip"[^>]*\shidden>/);
  assert.match(read("./main.js"), /try\s*\{[\s\S]{0,80}?import\(\s*["']\.\/fleet\/strip\.js["']\s*\)/);
  assert.match(read("./index.html"), /href="fleet\/badge\.css"/);
});

test("every set_size and set_grip call carries the strip", () => {
  const calls = [...read("./main.js").matchAll(/invoke\(\s*"(set_size|set_grip)"\s*,\s*\{([^}]*)\}/g)];
  assert.equal(calls.length, 2);
  for (const [, name, args] of calls) assert.match(args, /\bstrip\b/, name);
});

test("the focus ring is neutral, not the needs tone, and meets 3:1 on the wall and the card", () => {
  const css = read("./fleet/wall.css");
  const ring = token(css, "--card-focus");
  assert.match(ring, /^#[0-9a-f]{6}$/i);
  assert.notEqual(ring.toLowerCase(), token(badgeCss, "--badge-needs").toLowerCase(), "amber means needs you");
  assert.ok(contrast(ring, token(css, "--wall-bg")) >= 3);
  assert.ok(contrast(ring, token(css, "--card-bg")) >= 3);
  assert.match(css, /button:focus-visible \{ outline: 2px solid var\(--card-focus\); outline-offset: 2px; \}/);
});

test("the needs pulse plays only where motion is allowed, once", () => {
  const css = read("./fleet/wall.css");
  const block = css.match(/@media \(prefers-reduced-motion: no-preference\) \{([\s\S]*?)\n\}/)?.[1] ?? "";
  assert.match(block, /@keyframes card-pulse/);
  assert.match(block, /\.card\.pulse \{[^}]*animation: card-pulse 1200ms ease-out 1;/);
  assert.ok(!/@keyframes card-pulse/.test(css.replace(block, "")), "keyframes only inside no-preference");
  assert.match(css, /prefers-reduced-motion: reduce\) \{[^}]*animation: none/);
});

test("the reorder slide is bounded, and cards keep their own transition names", () => {
  const css = read("./fleet/wall.css");
  assert.match(css, /::view-transition-group\(\*\)\s*\{[^}]*animation-duration:\s*\d+ms/);
});

test("a disabled button reads as off: no fill, a quieter border, a label still at 4.5:1", () => {
  const css = read("./fleet/wall.css");
  const rule = css.match(/^button\[aria-disabled="true"\] \{([^}]*)\}/m)?.[1] ?? "";
  // button.primary ties with button[aria-disabled] (1 type, 1 class or attr), so the off rule must come later,
  // and no id rule may paint a filled button, as an id would outrank both.
  assert.ok(css.search(/^button\[aria-disabled="true"\] \{/m) > css.search(/^button\.primary \{/m));
  for (const [, body] of css.matchAll(/#(?:new|start)-session[^{]*\{([^}]*)\}/g)) assert.doesNotMatch(body, /background|(?:^|[\s;])color:|border-color/);
  assert.match(rule, /background: transparent/);
  assert.match(rule, /border-color: var\(--card-line\)/);
  assert.ok(contrast(token(css, "--text-dim"), token(css, "--card-bg")) >= 4.5);
});

test("each medallion metal's initial meets 4.5:1 against every colour of its disc", () => {
  assert.equal(TONES.length, 6);
  for (let t = 0; t < TONES.length; t++) {
    const svg = medallionSvg("W", t);
    const stops = (id) =>
      [...(svg.match(new RegExp(`<(?:radial|linear)Gradient id="${id}"[^>]*>(.*?)</(?:radial|linear)Gradient>`))?.[1] ?? "")
        .matchAll(/stop-color="(#[0-9a-f]{6}|#000)"/g)].map((m) => m[1]);
    const disc = stops("disc");
    const ink = stops("ink");
    assert.deepEqual([disc, ink], [TONES[t].disc, TONES[t].ink], TONES[t].name);
    assert.match(svg, /<text[^>]*fill="url\(#ink\)"[^>]*>W<\/text>/, "the letter is painted with the ink gradient");
    // The one layer over the disc is a black vignette, which only darkens it.
    assert.deepEqual(stops("glow"), ["#000", "#000"]);
    for (const fg of ink) {
      for (const bg of disc) assert.ok(contrast(fg, bg) >= 4.5, `${TONES[t].name}: ${fg} on ${bg}: ${contrast(fg, bg).toFixed(2)}`);
    }
  }
});

test("the focus ring never sits on the marker or the needs fill", () => {
  const css = read("./fleet/wall.css");
  // The ring is offset 2px, on the card's colour, so it need not contrast with either; it does contrast with the card.
  assert.match(css, /button:focus-visible \{[^}]*outline-offset: 2px/);
  assert.ok(contrast(token(css, "--card-focus"), token(css, "--card-bg")) >= 3);
});

test("hover keeps 4.5:1 text on the neutral button", () => {
  const css = read("./fleet/wall.css");
  assert.ok(contrast(token(css, "--text"), token(css, "--button-hover")) >= 4.5);
  assert.ok(contrast(token(css, "--text"), token(css, "--button-bg")) >= 4.5);
});

test("the compact ledger line takes the foot slot without growing it, and its chip keeps a 24 px target", () => {
  const css = read("./fleet/wall.css");
  const rule = (sel) => css.match(new RegExp(`${sel.replace(/[.[\]"=]/g, "\\$&")} \\{([^}]*)\\}`))?.[1] ?? "";
  const line = rule('[data-density="compact"] .ledger-line');
  const slot = rule('[data-density="compact"] .note,\n[data-density="compact"] .why');
  assert.ok(line && slot, "both rules found");
  for (const prop of ["grid-area", "margin", "font-size", "line-height"]) {
    const of = (decl) => decl.match(new RegExp(`(?:^|[\\s;])${prop}:\\s*([^;]+);`))?.[1].trim();
    assert.ok(of(line), `${prop} is set`);
    assert.equal(of(line), of(slot), `${prop} matches the slot a note uses`);
  }
  // The chip is 17 px tall in the slot; its hit area reaches 4 px past each side, 25 px in all.
  assert.match(rule(".chip::after"), /inset:\s*-4px 0/);
  assert.match(css, /\.card:has\(\.note:not\(:empty\)\) \.ledger-line/, "a note takes the slot");
  assert.match(css, /\.card:has\(\.why:not\(\[hidden\]\)\) \.ledger-line/, "so does Open terminal's reason");
});

test("the drawer's text wears text colours on the card's own surface, and a bar clears 3:1", () => {
  const css = read("./fleet/wall.css");
  const surface = token(css, "--card-bg");
  for (const fg of ["--text", "--text-dim", "--text-quiet"]) {
    assert.ok(contrast(token(css, fg), surface) >= 4.5, `${fg} on the drawer`);
  }
  assert.equal(token(css, "--card-bg"), token(css, "--card-bg"));
  assert.match(read("./fleet/sidepanel.css"), /\.side-panel \{[^}]*background: var\(--card-bg\)/, "the drawer sits on the card surface");
  for (const c of everyCharacter()) {
    assert.ok(contrast(c.accent, surface) >= 3, `${c.name}'s bar on the drawer: ${contrast(c.accent, surface).toFixed(2)}`);
  }
  // The series colour reaches only the bar's fill, never a word.
  const uses = [...css.matchAll(/([^{}]+)\{([^{}]*var\(--accent[^{}]*)\}/g)].map((m) => m[1].trim());
  assert.ok(uses.every((sel) => !/(^|,)\s*\.ledger[^{,]*(td|th|dd|dt|p|h3|button)\b/.test(sel)), uses.join(" | "));
  assert.match(css.match(/\.ledger \.fill \{([^}]*)\}/)[1], /background: var\(--accent/);
  assert.match(css.match(/\.ledger \.fill \{([^}]*)\}/)[1], /border-radius: 0 4px 4px 0/, "4px rounded data end, square at the baseline");
  assert.match(css.match(/\.ledger \.fill \{([^}]*)\}/)[1], /height: 8px/, "a thin mark");
});

// ---- The header band ----
const wallCss = () => read("./fleet/wall.css");
const bandTokens = () => {
  const css = wallCss();
  const pct = (name) => parseFloat(token(css, name)) / 100;
  return {
    plate: token(css, "--plate-bg"),
    glow: pct("--glow-alpha"),
    rays: pct("--rays-alpha"),
    underText: pct("--under-text"),
    dimWith: token(css, "--dim-light-with"),
    dimShare: pct("--dim-light-share"),
  };
};

test("the band's constants in the model are the stylesheet's", () => {
  const t = bandTokens();
  assert.deepEqual(
    { plate: BAND.plate, glow: BAND.glow, rays: BAND.rays, underText: BAND.underText, dimWith: BAND.dimWith, dimShare: BAND.dimShare },
    t,
  );
  assert.equal(BAND.needs, token(badgeCss, "--badge-needs"), "a needs-you band is lit amber");
});

test("text on the band reads at 4.5:1 under every light that can reach it", () => {
  const css = wallCss();
  const ivory = token(css, "--ivory");
  const dim = token(css, "--text-dim");
  for (const c of everyCharacter()) {
    const ink = readableOn(c.accent, bandGrounds(c.accent));
    for (const ground of bandGrounds(c.accent)) {
      for (const [what, fg] of [["name", ivory], ["task", dim], ["epithet", ink]]) {
        const r = contrast(fg, ground);
        assert.ok(r >= 4.5, `${c.name} ${what} on ${ground}: ${r.toFixed(2)}`);
      }
      // The pill: its tone at 16% over the band, its label the tone mixed 70% with white (wall.css .pill).
      const age = token(css, "--pill-age");
      for (const tone of ["--tone-needs", "--tone-working", "--tone-done", "--tone-error", "--tone-quiet"]) {
        const hex = token(css, tone).startsWith("var(") ? token(badgeCss, token(css, tone).slice(4, -1)) : token(css, tone);
        const pill = mix(ground, hex, 0.16);
        const label = mixOklab("#ffffff", hex, 0.7);
        assert.ok(contrast(label, pill) >= 4.5, `${c.name} ${tone} pill: ${contrast(label, pill).toFixed(2)}`);
        assert.ok(contrast(age, pill) >= 4.5, `${c.name} ${tone} pill age: ${contrast(age, pill).toFixed(2)}`);
      }
    }
  }
});

test("the band caps its light under text with the mask, and lights needs-you amber and a quiet card dim", () => {
  const css = wallCss();
  const stage = css.match(/\n\.stage \{([^}]*)\}/)?.[1] ?? "";
  assert.match(stage, /mask-image: linear-gradient\(90deg, #000 var\(--fade-from\), rgb\(0 0 0 \/ var\(--under-text\)\) var\(--fade-to\)\)/);
  assert.match(css, /\.card\.tone-needs \{[^}]*--light: var\(--tone-needs\)/);
  assert.match(css, /\.card\.dim \{[^}]*--light: color-mix\(in oklab, var\(--accent, var\(--band-gold\)\) var\(--dim-light-share\), var\(--dim-light-with\)\)/);
});

test("crew marks on the plinth are 3:1 against it for every character", () => {
  const plinth = token(wallCss(), "--plinth-bg");
  for (const c of everyCharacter()) {
    assert.ok(contrast(c.accent, plinth) >= 3, `${c.name}: ${contrast(c.accent, plinth).toFixed(2)}`);
  }
});

test("on a figure the crew rides the plinth and the ring steps aside; the waves stay behind the figure", () => {
  const css = wallCss();
  assert.match(css, /\.has-figure \.portrait \.ring,\s*\.has-figure \.portrait \.face \{ display: none; \}/);
  assert.match(css, /\[data-density="compact"\] \.has-figure \.portrait \.ring,\s*\[data-density="compact"\] \.has-figure \.portrait \.face \{ display: block; \}/);
  assert.match(css, /\.marks \{[^}]*display: none;/, "no marks unless a figure shows");
  assert.match(css, /\[data-density="compact"\] \.has-figure \.marks:not\(:empty\),[^{]*\{ display: none; \}/, "nor on a compact card, whose ring shows them");
  const figure = css.match(/\n\.has-figure \.look \{([^}]*)\}/)?.[1] ?? "";
  const portrait = css.match(/\n\.has-figure \.aura \{([^}]*)\}/)?.[1] ?? "";
  assert.ok(Number(figure.match(/z-index: (-?\d+)/)[1]) > Number(portrait.match(/z-index: (-?\d+)/)[1]), "waves behind the figure");
});

test("#373: the arrival moves only where motion is allowed, crossfades where it is not, and animates nothing but transform and opacity", () => {
  const css = wallCss().replace(/\/\*[\s\S]*?\*\//g, "");
  const moving = css.match(/@media \(prefers-reduced-motion: no-preference\) \{[\s\S]*?\n\}/g).join("\n");
  const calm = css.match(/@media \(prefers-reduced-motion: reduce\) \{[\s\S]*?\n\}/g).join("\n");
  const frames = (block) => Object.fromEntries([...block.matchAll(/@keyframes ([\w-]+) \{([\s\S]*?\})\s*\}/g)].map((m) => [m[1], m[2]]));
  const props = (body) => [...body.matchAll(/([a-z-]+):/g)].map((m) => m[1]);
  const move = frames(moving);
  for (const name of ["figure-arrive", "face-arrive", "light-rise", "burst", "ring-out", "slam", "herald", "who-wait", "flare"]) {
    assert.ok(move[name], `${name} plays where motion is allowed`);
    assert.equal(css.split(`@keyframes ${name} `).length, 2, `${name} is defined once`);
    for (const p of props(move[name])) assert.ok(["transform", "opacity"].includes(p), `${name} animates ${p}: compositor properties only`);
  }
  const still = frames(calm);
  for (const name of ["herald-calm", "who-calm", "flare-calm"]) {
    assert.ok(still[name], `${name} plays under reduced motion`);
    assert.deepEqual([...new Set(props(still[name]))], ["opacity"], `${name} only fades`);
  }
  assert.match(calm, /\.card\.arriving \.herald \{[^}]*herald-calm[^}]*!important/, "the calm banner beats the blanket animation: none");
  assert.doesNotMatch(calm, /figure-arrive|burst|slam/, "nothing moves under reduced motion");
  const outside = css.replace(moving, "").replace(calm, "");
  assert.doesNotMatch(outside, /\.arriving[^{]*\{[^}]*animation/, "no arrival animation outside the two motion blocks");
});

test("the nameplate's face is bundled, with its licence", () => {
  const css = wallCss();
  assert.match(css, /@font-face \{[^}]*font-family: "Cinzel";[^}]*src: url\("fonts\/cinzel-latin-wght-normal\.woff2"\)/);
  assert.match(read("./fleet/fonts/OFL.txt"), /SIL Open Font License, Version 1\.1/);
});

test("the edge stripe wears the character (#247) and follows the card's rounded corners", () => {
  const css = wallCss();
  const stripe = css.match(/\n\.card::before \{([^}]*)\}/)?.[1] ?? "";
  assert.match(stripe, /border-left: 3px solid var\(--edge\)/, "a border on the card-shaped box curves with the corner");
  assert.match(css, /\n\.card \{[^}]*--on-card: var\(--accent\);[^}]*--edge: var\(--on-card, var\(--card-line\)\)/, "the character's colour, else the card's line");
  assert.match(css, /\.card\.tone-needs \{[^}]*--edge: var\(--tone-needs\)/, "needs you takes the edge");
  assert.match(css, /\.card\.tone-error \{[^}]*--edge: var\(--tone-error\)/, "and so does an error");
  assert.match(stripe, /border-radius: 0 0 13px 13px/);
  assert.match(stripe, /pointer-events: none/);
  assert.match(css, /\[data-density="compact"\] \.card::before \{ border-radius: 13px; \}/);
  assert.doesNotMatch(css.replace(/\/\*[\s\S]*?\*\//g, ""), /\.card::before \{[^}]*\bwidth: 3px/);
});

test("the wall, focused only as a fallback, draws no outline of its own", () => {
  assert.match(wallCss(), /\.wall:focus \{ outline: none; \}/);
});

test("End <Character> meets 4.5:1 at rest and on hover, and its text wears a text colour", () => {
  const css = read("./fleet/wall.css");
  for (const bg of ["--danger-bg", "--danger-hover"]) {
    assert.ok(contrast(token(css, "--danger-ink"), token(css, bg)) >= 4.5, `${bg}: ${contrast(token(css, "--danger-ink"), token(css, bg)).toFixed(2)}`);
  }
  // The danger fill is not the dialog's default: Cancel is first and focused (guards.test.js).
  assert.ok(contrast(token(css, "--text"), token(css, "--card-bg")) >= 4.5, "dialog heading");
  assert.ok(contrast(token(css, "--text-dim"), token(css, "--card-bg")) >= 4.5, "dialog text");
  assert.ok(contrast(token(css, "--text-dim"), token(css, "--card-bg")) >= 3, "the three dots");
});

test("the queue file's text meets 4.5:1 on the wall it sits on, and its marks 3:1", () => {
  const css = read("./fleet/wall.css");
  const md = read("./fleet/markdown.css");
  const rooms = read("./fleet/rooms.css");
  const t = (name) => token(css, name);
  assert.doesNotMatch(rooms.match(/\.queue-file \{([^}]*)\}/)[1], /background/, "the queue file sits on the wall itself");
  assert.match(css, /\.queue-content \.q-done \{ color: var\(--text-dim\); \}/, "done reads quieter in a text colour");
  assert.match(md, /\.md pre \{[^}]*background: var\(--wall-bg\)/);
  assert.match(md, /\.md code \{[^}]*background: var\(--card-quiet\)/);
  for (const [fg, bg, what] of [
    ["--text", "--wall-bg", "body text"],
    ["--text-dim", "--wall-bg", "done lines, the path, table heads"],
    ["--text", "--wall-bg", "code blocks"],
    ["--text-dim", "--wall-bg", "an HTML block shown as text"],
    ["--text", "--card-quiet", "inline code and the problem line"],
    ["--text", "--button-bg", "Copy buttons"],
  ]) {
    assert.ok(contrast(t(fg), t(bg)) >= 4.5, `${what}: ${contrast(t(fg), t(bg)).toFixed(2)}`);
  }
  assert.ok(contrast(t("--tone-working"), t("--wall-bg")) >= 3, "the pending mark");
  assert.ok(contrast(t("--card-focus"), t("--wall-bg")) >= 3, "the focus ring on the summaries");
});

test("#505: wall grid uses intrinsically responsive column sizing to prevent overflow on narrow desktop windows", () => {
  const css = read("./fleet/wall.css");
  assert.match(
    css,
    /\.wall\s*\{[^}]*grid-template-columns:\s*repeat\(auto-fill,\s*minmax\(min\(var\(--card-min\),\s*100%\),\s*1fr\)\)/,
    "wall grid uses minmax(min(var(--card-min), 100%), 1fr)"
  );
});


test("#388: a character stands whole over its full card's top and left edges, never cut by it; a loop at its stand's own aspect, never masked", () => {
  const css = read("./fleet/wall.css");
  const html = read("./wall.html");
  const standCss = css.slice(css.indexOf("/* Character art overwhelms its card (#388"), css.indexOf("/* The ring: the session's background crew"));
  assert.ok(standCss.length > 100, "the stand's rules sit in one place");
  assert.match(css, /\nvideo\.loop \{ display: none; \}/, "no video unless a full comfortable loop card shows it");
  const FULL = '.wall:not([data-density="compact"]) .card.has-stand:not(.slim)';
  const px = (text, name) => Number(text.match(new RegExp(`${name}: (\\d+)px;`))?.[1]);
  const vars = block('.wall:not([data-density="compact"]) > *');
  // Over the top edge 8 px short of the row gap above, past the left border 4 px short of the gap between columns.
  const orchestrator = block('.wall:not([data-density="compact"]) > .card.orchestrator');
  assert.equal(px(orchestrator, "--stand-over") + 8, px(css, "--fig-over"), "8 px clear of the row above");
  // #824: every worker's size comes from the wall's width alone, as a length worked out on the card, and its rise with it.
  const [, most, share, text] = vars.match(/--stand-w: min\((\d+)px, (\d+)cqi, 100cqi - (\d+)px\);/).map(Number);
  assert.deepEqual([most, share, text], [220, 53, 186]);
  assert.match(vars, /--stand-over: calc\(var\(--stand-w\) \* 13 \/ 55\);/);
  assert.equal((most * 13) / 55, 52, "a full worker rises as far as the orchestrator");
  assert.match(css, /@property --stand-w \{ syntax: "<length>"; inherits: true;/, "its cqi is the wall's wherever it is read");
  assert.equal(px(vars, "--stand-out") + 2 + 4, px(css, "--space-7"), "past a 2 px border, 4 px clear of the next card (--card-gap is --space-7)");
  assert.match(css, /--card-gap: var\(--space-7\);/);
  // The art: the figure or the loop, in the stand's box, a target for nothing.
  const art = block(`${FULL} :is(.figure, video.loop)`);
  for (const decl of ["position: absolute;", "left: calc(-1 * var(--stand-out));", "top: calc(-1 * var(--stand-over));", "width: var(--stand-w);", "height: var(--stand-h);", "pointer-events: none;"]) assert.ok(art.includes(decl), decl);
  assert.match(vars, /--stand-h: calc\(var\(--stand-w\) \/ var\(--stand-a, 1\)\);/, "its height from the stand's own aspect");
  // The button covers only what the figure takes inside the card.
  const look = block(`${FULL} .look`);
  for (const decl of ["left: 0;", "top: 0;", "width: var(--stand-in);", "height: calc(var(--stand-h) - var(--stand-over));"]) assert.ok(look.includes(decl), decl);
  // The card holds the figure's part inside it, and its text starts past it (a cast card's text then wraps the figure, #821).
  const card = block('.wall:not([data-density="compact"]) > .card.has-stand:not(.slim)');
  assert.doesNotMatch(card, /min-height/, "the whole figure never sets a worker's card's height (#824): the least one, to its waist, is cards.css's (#1188)");
  const whole = block('.wall:not([data-density="compact"]) > .card.has-stand:is(.orchestrator, .has-loop):not(.slim)');
  assert.match(whole, /min-height: max\(var\(--stand-h\) - var\(--stand-over\) \+ 4px, var\(--least-h, 0px\)\);/, "and its widest borders: min-height is the border box");
  assert.match(card, /padding-left: var\(--text-from\);/);
  assert.match(block(`${FULL} header`), /margin-left: calc\(-1 \* var\(--text-from\)\);\s*padding-left: var\(--text-from\);/, "the band spans the card, its nameplate past the figure");
  assert.match(block(`${FULL} .marks:not(:empty)`), /position: static;[\s\S]*grid-area: marks;/, "the crew marks off the portrait, at the epithet's end");
  // A worker's art hangs from the card's top, and the card's foot cuts it.
  const worker = block('.wall:not([data-density="compact"]) .card.has-stand:not(.slim, .orchestrator, .has-loop) .look');
  assert.match(worker, /bottom: 0;\s*height: auto;\s*clip-path: inset\(-140px -40px 0\);/);
  assert.match(worker, /clip-path: shape\([^;]*arc to 0 calc\(100% - 13px\) of 13px cw/, "and round the card's own corner where the engine can");
  // The loop's box keeps its stand's aspect: the poster's canvas (VP8X, 24-bit width-1 and height-1 at 24 and 27).
  const kourai = JSON.parse(read("./fleet/themes/kourai.json"));
  const moving = Object.values(kourai.characters).filter((c) => c.idle);
  assert.ok(moving.length >= 2, "Hephaestus and Athena move (#831)");
  for (const c of moving) {
    const webp = readFileSync(new URL(`./fleet/faces/kourai/${c.face}-idle.webp`, import.meta.url));
    const [w, h] = [24, 27].map((at) => 1 + webp.readUIntLE(at, 3));
    assert.ok(Math.abs(w / h - c.stand[0]) < 0.002, `${c.name}'s poster, ${w} x ${h}, keeps the stand's aspect`);
  }
  assert.match(block(`.wall:not([data-density="compact"]) .card.has-stand.has-loop:not(.slim) .figure`), /display: none;/, "the still gives way, on a full card only");
  const rules = [...standCss.replace(/\/\*[\s\S]*?\*\//g, "").matchAll(/([^{}]*)\{([^{}]*)\}/g)];
  // A still on a card taller than itself fades at its foot; nothing masks a loop.
  for (const [, sel, body] of rules) if (/video|figure/.test(sel) && !/:not\(\.slim, \.orchestrator, \.has-loop\) \.figure/.test(sel)) assert.doesNotMatch(body, /mask|clip-path|filter/, `${sel.trim()}: alpha in the frames, not a mask or a per-frame filter`);
  // Every stand and loop rule is for a full comfortable card (or the lane name or row beside one).
  for (const [, sel] of rules) {
    if (!/has-(stand|loop)/.test(sel)) continue;
    assert.match(sel, /^\s*(:root:not\(\.served\) )?\.wall(\[data-hero="tall"\]|:is\(\[data-lanes\], \[data-hero="tall"\]\))?:not\(\[data-density="compact"\](, \[data-(lanes|placed)\])?\)[\s\S]*:not\(\.slim[),]/, sel.trim());
  }
  // The waves ride the stand's head, in a box that is the figure's.
  assert.match(block(`${FULL} .portrait`), /left: calc\(var\(--stand-hx\) \* var\(--stand-w\) - var\(--wall-face\) \/ 2\);\s*top: calc\(var\(--stand-hy\) \* var\(--stand-h\) - var\(--wall-face\) \/ 2\);/);
  assert.match(block(`${FULL} .aura`), /left: calc\(-1 \* var\(--stand-out\)\);\s*top: calc\(-1 \* var\(--stand-over\)\);\s*width: var\(--stand-w\);\s*height: calc\(var\(--stand-hy\) \* var\(--stand-h\) \+ var\(--wall-face\)\);/);
  // The hero, the orchestrator's card, when the wall has room: 350 px wide, across two columns where there are three.
  const TALL = String.raw`\.wall\[data-hero="tall"\]:not\(\[data-density="compact"\]\) > \.card\.orchestrator\.has-stand:not\(\.slim\)`;
  assert.match(standCss, new RegExp(`${TALL} \\{ --stand-w: 350px; \\}`));
  const three = standCss.slice(standCss.indexOf("@container wall (min-width: 1292px)"));
  assert.match(three, /^[^}]*\.card\.orchestrator\.has-stand:not\(\.slim\) \{ grid-column: span 2; \}/);
  assert.equal(3 * px(css, "--card-min") + 2 * px(css, "--space-7"), 1292, "three columns from 1292 px");
  // Two columns, the split view: a row of its own in either density (#951).
  const split = standCss.slice(standCss.indexOf("@container wall (min-width: 856px) and (max-width: 1291.98px)"));
  assert.match(split, /^[^}]*\.wall:not\(\[data-density="compact"\]\) > \.card\.orchestrator \{ grid-column: 1 \/ -1; --least-h: var\(--worker-h, 0px\); min-height: var\(--least-h\); \}/);
  assert.match(split, /^[^}]*\}\s*\.wall:not\(\[data-density="compact"\]\) > \.card\.orchestrator\.has-stand:not\(\.slim\) \{ --stand-w: 350px; \}/, "one size, whatever the workers do");
  const compactGap = densityPx(css, "compact")("--card-gap")[0];
  const min = px(css, "--card-min");
  assert.ok(standCss.includes(`@container wall (min-width: ${2 * min + compactGap}px) and (max-width: ${3 * min + 2 * compactGap - 0.02}px)`), "Compact's two columns, by its own gap");
  assert.equal(2 * px(css, "--card-min") + px(css, "--space-7"), 856, "two columns from 856 px: two 420 px cards and the gap");
  // play() alone starts a loop, so reduced motion never does (idle.js).
  assert.doesNotMatch(`${html}${read("./fleet/idle.js")}${read("./fleet/wall.js")}`, /autoplay\s*=|["']autoplay["']|<video[^>]*\bautoplay/);
  assert.match(css, /\n {2}\.card\.arriving video\.loop \{ transform-origin: 50% 100%; animation: figure-arrive/, "the loop arrives as a figure does, in the motion-allowed block");
});

test("#821, #877: every comfortable card keeps its own height, and a cast card's text keeps its column", () => {
  assert.match(block('.wall:not([data-density="compact"]) > .card'), /align-self: start;/, "none stretched to a taller row-mate, at any width");
  // #877 undid #821's wrap: no float under the figure, every row in the column past it.
  assert.doesNotMatch(WALL_CSS, /\.meta::before|float:|display: flow-root/, "no row wraps under the figure's feet");
  const card = block('.wall:not([data-density="compact"]) > .card.has-stand:not(.slim)');
  assert.match(card, /padding-left: var\(--text-from\);/, "one left edge for every row, the footer's too");
});

test("#877: the blocked chip rides the footer, left of Open terminal, and costs no row", () => {
  const html = read("./wall.html");
  const footer = html.slice(html.indexOf('<footer class="actions">'), html.indexOf("</footer>"));
  assert.ok(footer.includes('<p class="ledger-line" hidden>'), "the exception marks sit in the footer");
  assert.ok(footer.indexOf('class="ledger-line"') < footer.indexOf('class="jump"'), "before Open terminal: left of it, and first in reading order");
  assert.equal(html.match(/class="ledger-line"/g).length, 1);
  const comfy = '.wall:not([data-density="compact"]) .actions';
  assert.match(block(`${comfy} .ledger-line`), /flex-wrap: wrap;/, "short of room the marks stack on the left");
  assert.match(block(`${comfy}:has(.note:not(:empty), .ending:not([hidden])) .ledger-line`), /display: none;/, "a note or Undo takes the slot while it speaks");
  assert.match(block(`${comfy} :is(.chip, .partial)`), /min-width: 0;/, "a mark too wide cuts its word, never covers the button");
  assert.match(block(`${comfy} :is(.chip .c-short, .partial)`), /text-overflow: ellipsis;/);
  assert.match(block(`${comfy} .why`), /text-overflow: ellipsis;/, "Open terminal's reason keeps one line");
});

test("#877: each comfortable row leaves the room its own figures take, a standing figure's until measured", () => {
  const wallRule = block('.wall:not([data-density="compact"])');
  assert.match(wallRule, /row-gap: var\(--card-gap\);/, "the least any row leaves");
  const rooms = read("./fleet/rooms.css");
  assert.match(block('.wall:not([data-density="compact"]) > .lane-head', rooms), /margin: var\(--lane-above, calc\(var\(--space-5\) \+ var\(--fig-over\) - var\(--card-gap\)\)\) 0 0;/, "a lane's name its measured room above, none below");
  assert.match(block('.wall:not([data-density="compact"]) > .lane-head:first-child', rooms), /margin-top: var\(--lane-above, calc\(var\(--fig-over\) - var\(--card-gap\)\)\);/, "the wall's first name under the wall's padding");
  assert.doesNotMatch(rooms, /lane-head[^{]*\{[^}]*margin-bottom/, "no negative margin stretches the name's box in its grid row");
  assert.equal(block('.wall:not([data-density="compact"]) > :not(.card)'), "", "no fixed standing figure's room above every name");
  assert.match(block('.wall:not([data-density="compact"]) > .card'), /margin-top: var\(--row-lift, calc\(var\(--fig-over\) - var\(--card-gap\)\)\);/, "a card its row's measured lift");
  assert.match(read("./fleet/wall.js"), /wall\.dataset\.density = shown;\n {2}bar\.dataset\.density = shown;\n {2}seeAccounts\(\);[^\n]*\n {2}liftRows\(wall\);/, "measured after every density pass");
});

test("#817: the light comes from behind every figure's middle, and is down to --under-text before the text", () => {
  const css = read("./fleet/wall.css");
  const decls = (body) => Object.fromEntries([...body.matchAll(/(--[\w-]+|(?<![\w-])left|width|padding-left):\s*([^;]+);/g)].map(([, k, v]) => [k, v.trim()]));
  /** A declared length in px: var()s from `env`, calc() and min() evaluated, cqi against a wall `cqi` px wide. */
  const px = (expr, env, cqi = 1920) => {
    const js = expr
      .replace(/var\((--[\w-]+)\)/g, (_, n) => `(${px(env[n] ?? token(css, n) ?? assert.fail(`${n} is not declared`), env, cqi)})`)
      .replace(/calc\(/g, "(")
      .replace(/(min|max)\(/g, "Math.$1(")
      .replace(/(-?[\d.]+)px/g, "$1")
      .replace(/([\d.]+)cqi/g, `($1 * ${cqi} / 100)`);
    assert.match(js.replace(/Math\.(min|max)/g, ""), /^[\d\s.+\-*/(),]*$/, `${expr}: only px, cqi, calc(), min() and max() are evaluated`);
    return Function(`return ${js}`)();
  };
  const FULL = '.wall:not([data-density="compact"]) .card.has-stand:not(.slim)';
  const stage = block(".stage");
  // The rays, the glow and both masks hang off --rays-x and the fade tokens; nothing else places the light.
  assert.match(stage, /repeating-conic-gradient\(from 180deg at var\(--rays-x\) 120%,/);
  assert.doesNotMatch(stage, /\d+px 120%/, "no fixed ray origin");
  const [, glowAt, glowW] = stage.match(/transparent\) (calc\(var\(--rays-x\) [^)]*\)) 0 \/ (\d+px) \d+px no-repeat,/) ?? assert.fail("the glow is placed from --rays-x");
  for (const prop of ["-webkit-mask-image", "mask-image"]) {
    assert.match(stage, new RegExp(`\\n\\s*${prop}: linear-gradient\\(90deg, #000 var\\(--fade-from\\), rgb\\(0 0 0 \\/ var\\(--under-text\\)\\) var\\(--fade-to\\)\\);`), `${prop} fades on the tokens`);
  }
  const seatedBody = block(".card header");
  const seated = { ...Object.fromEntries(Object.entries(decls(block(".card"))).filter(([k]) => k.startsWith("--fig"))), ...decls(seatedBody) };
  const header = { ...seated, "padding-left": seatedBody.match(/\n\s*padding: \S+ \S+ \S+ ([^;]+);/)[1] };
  const glowMiddle = (env, cqi) => px(glowAt, env, cqi) + px(glowW, env, cqi) / 2;
  // The seated figure: the rays 2 px right of its middle, as before; the glow's middle 18 px right of the rays.
  assert.equal(px("var(--rays-x)", header), 82);
  assert.ok(Math.abs(px("var(--rays-x)", header) - px("calc(var(--fig-left) + var(--fig) / 2)", header)) <= 2, "seated: rays behind the figure");
  assert.equal(glowMiddle(header), 100, "the glow's middle where it always was");
  assert.equal(px("var(--fade-from)", header), 115);
  assert.equal(px("var(--fade-to)", header), 155);
  assert.equal(px(header["padding-left"], header) - px("var(--fade-to)", header), 21, "seated: light down 21 px before the text");
  // A standing figure, in each width it takes: the cast, Heph's tall hero, and both in a one-column wall.
  const vars = decls(block('.wall:not([data-density="compact"]) > *'));
  const card = decls(block('.wall:not([data-density="compact"]) > .card.has-stand:not(.slim)'));
  const stand = decls(block(`${FULL} header`));
  const art = decls(block(`${FULL} :is(.figure, video.loop)`));
  const narrow = css.slice(css.indexOf("@container wall (max-width: 855.98px)"));
  const hero = css.match(/\.wall\[data-hero="tall"\][^{]*\{ --stand-w: (\d+px); \}/)[1];
  const cast = vars["--stand-w"];
  const narrowHero = narrow.match(/orchestrator\.has-stand:not\(\.slim\) \{ --stand-w: ([^;]+); \}/)[1];
  const cases = [
    ["cast", cast, 1920, 100],
    ["Heph, the tall hero, at 1920 or in the split view", hero, 1920, 165],
    ["cast, one column at 600", cast, 600, 100],
    ["hero, one column at 500", narrowHero, 500, 140],
    ["cast, the app's narrowest wall (396 px)", cast, 396, 94.94],
    ["cast, a 360 px wall", cast, 360, 77],
  ];
  for (const [what, w, cqi, middle, own = {}] of cases) {
    const env = { ...vars, ...card, ...seated, ...stand, ...own, "--stand-w": w }; // inherited first, the header's own rules last
    const figMiddle = px(art.left, env, cqi) + px(art.width, env, cqi) / 2;
    const rays = px("var(--rays-x)", env, cqi);
    assert.ok(Math.abs(figMiddle - middle) < 1e-6, `${what}: the figure's middle (${figMiddle})`);
    assert.equal(rays, figMiddle, `${what}: rays from the figure's middle (${rays} px)`);
    assert.ok(Math.abs(glowMiddle(env, cqi) - rays - 18) < 1e-6, `${what}: the glow keeps its place beside the rays`);
    const from = px("var(--fade-from)", env, cqi), to = px("var(--fade-to)", env, cqi), text = px(card["padding-left"], env, cqi);
    assert.ok(from >= rays, `${what}: full light at the rays' origin (fade from ${from} px)`);
    assert.ok(text - Math.max(from, to) >= 21, `${what}: light down to --under-text ${text - Math.max(from, to)} px before the text at ${text} px`);
  }
  // Done and dim cards draw no light, and Compact no stage: neither needs an anchor.
  assert.match(css, /\.card\.slim \.stage \{ background: var\(--grain\); \}/);
  assert.match(css, /\[data-density="compact"\] \.stage,[^{]*\{[^}]*display: none/);
});
