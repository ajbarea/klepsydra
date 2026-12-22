// The palettes: every one readable, the pages' and the app's lists the same,
// and what a palette sets gone again when the next one is worn.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { contrast, oklab } from "./fleet/contrast.js";
import { bandGrounds, card } from "./fleet/model.js";
import { CALLS, DEFAULT_PALETTE, PALETTES, faint, hueOf, leastContrast, nearCall, paletteFor, paletteId, subscribePalette, swatch, tokensOf, wear } from "./fleet/palette.js";

const read = (f) => readFileSync(new URL(`../${f}`, import.meta.url), "utf8");
const css = read("src/fleet/wall.css");
const token = (name) => css.match(new RegExp(`${name}:\\s*(#[0-9a-fA-F]{6})`))[1].toLowerCase();
const EVERY = [...PALETTES.map((p) => p.id), ...Array.from({ length: 360 }, (_, h) => `hue:${h}`)].filter((id) => Object.keys(tokensOf(id)).length);
const lch = (hex) => {
  const [L, a, b] = oklab(hex);
  return { L, C: Math.hypot(a, b), h: ((Math.atan2(b, a) * 180) / Math.PI + 360) % 360 };
};
const page = () => {
  const props = new Map();
  return {
    props,
    dataset: {},
    style: { setProperty: (k, v) => props.set(k, v), removeProperty: (k) => props.delete(k) },
  };
};

test("every named palette and every hue on the dial keeps its words and status colours readable", () => {
  assert.equal(EVERY.length, 366);
  for (const id of EVERY) assert.deepEqual(faint(tokensOf(id)), [], id);
});

test("the contrast check catches a faint word, a faint status colour and a faint accent", () => {
  const t = tokensOf("ocean");
  assert.deepEqual([...new Set(faint({ ...t, "--text-faint": "#555555" }).map((f) => f.what))], ["--text-faint"]);
  assert.ok(faint({ ...t, "--card-bg": "#8a5a30" }).some((f) => f.what === "--tone-error"));
  assert.ok(faint({ ...t, "--band-gold": "#333333" }).some((f) => f.what === "--band-gold"));
  assert.ok(faint({ ...t, "--heading": "#555555" }).some((f) => f.what === "--heading"));
  assert.deepEqual([...new Set(faint({ ...t, "--tone-quiet": "#555555" }).map((f) => f.what))], ["--tone-quiet"], "the edge a control is seen by");
  assert.deepEqual([...new Set(faint({ ...t, "--grip-dot": "#444444" }).map((f) => f.what))], ["--grip-dot"]);
  assert.equal(leastContrast({ ...t, "--text": t["--button-hover"] }), 1);
});

test("Streams draws no palette colour of its own: each comes from the page's tokens", () => {
  // Fixed on purpose: a state's own colour, and the accent of a session whose character has none.
  const clock = read("src/fleet/clock.js").replace(/const STATE_COLOR = \{[^}]+\};|const (COPILOT_ACC|GOLD) = "#[0-9a-f]{6}";/g, "");
  for (const name of Object.keys(tokensOf("ocean"))) {
    const house = css.match(new RegExp(`${name}: (#[0-9a-f]{6});`))?.[1];
    if (!house) continue;
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(house.slice(i, i + 2), 16));
    assert.ok(!clock.includes(house), `${name} ${house} is typed into clock.js`);
    assert.ok(!clock.includes(`rgba(${r},${g},${b},`), `${name} ${house} is typed into clock.js, see-through`);
  }
});

test("a token keeps the stylesheet's lightness in every palette, so only the tint changes", () => {
  for (const id of ["brown", "ocean", "hue:300"]) {
    const t = tokensOf(id);
    for (const name of ["--wall-bg", "--card-bg", "--card-line", "--button-bg", "--text-dim", "--text", "--plate-bg"]) {
      const [now, was] = [lch(t[name]).L, lch(token(name)).L];
      assert.ok(Math.abs(now - was) < 0.006, `${id} ${name}: ${now.toFixed(3)} for ${was.toFixed(3)}`);
    }
  }
});

test("the warm brown the wall wore before #615 is back, to the eye", () => {
  const t = tokensOf("brown");
  // a8155ff's card, quiet card, line, page and main text.
  for (const [name, was] of [["--card-bg", "#1f1912"], ["--card-quiet", "#19140e"], ["--card-line", "#3b3125"], ["--wall-bg", "#14100b"], ["--text", "#f2eadf"]]) {
    const [p, q] = [oklab(t[name]), oklab(was)];
    const far = Math.hypot(...p.map((v, i) => v - q[i]));
    assert.ok(far < 0.02, `${name} ${t[name]} is ${far.toFixed(3)} from ${was}`);
  }
});

test("status colours never come from a seed, and an accent near one stays the house gold", () => {
  for (const id of EVERY) for (const name of Object.keys(tokensOf(id))) assert.doesNotMatch(name, /^--(tone-(needs|error|done|working)|ramp|text-error|badge-(needs|error|done))/, id);
  for (const [name, hue] of [["--badge-needs", CALLS.needs], ["--badge-error", CALLS.error]]) {
    const real = lch(read("src/fleet/badge.css").match(new RegExp(`${name}:\\s*(#[0-9a-f]{6})`))[1]).h;
    assert.ok(Math.abs(real - hue) < 1, `${name} is at ${real.toFixed(1)}, not ${hue}`);
  }
  assert.deepEqual([47, 77, 107, 108, 28, 27].map(nearCall), [true, true, true, false, true, false]);
  assert.equal(tokensOf("hue:77")["--band-gold"], undefined);
  assert.equal(tokensOf("hue:77")["--heading"], undefined);
  const light = css.slice(css.indexOf(':root[data-scheme="light"] {'));
  const of = (block, name) => block.match(new RegExp(`${name}: (#[0-9a-f]{6});`))[1];
  for (const [what, block] of [["dark", css], ["light", light]]) assert.ok(contrast(of(block, "--heading"), of(block, "--wall-bg")) >= 4.5, `the ${what} stylesheet's heading`);
  assert.ok(contrast(tokensOf("hue:210")["--band-gold"], token("--card-bg")) >= 4.5);
});

test("every character's edge holds 3:1 on the card and the wall in every named palette", () => {
  const cast = ["kourai", "professions", "dicebear"].flatMap((id) => Object.values(JSON.parse(read(`src/fleet/themes/${id}.json`)).characters));
  for (const { id } of PALETTES.filter((p) => p.hue !== undefined)) {
    const t = tokensOf(id);
    for (const c of cast) for (const on of ["--card-bg", "--wall-bg", "--plate-bg"]) assert.ok(contrast(c.accent, t[on]) >= 3, `${c.name} on ${id} ${on}: ${contrast(c.accent, t[on]).toFixed(2)}`);
  }
});

test("every character's epithet reads at 4.5:1 on its card's band, in each light, on every palette and hue", () => {
  for (const id of ["kourai", "professions", "dicebear"]) {
    const cast = JSON.parse(read(`src/fleet/themes/${id}.json`));
    for (const face of Object.keys(cast.characters)) {
      const { accent, accentInk, name } = card({ session_id: "s", status: "working", face }, cast, 0);
      for (const worn of EVERY) {
        const t = tokensOf(worn);
        const least = Math.min(...bandGrounds(accent, { plate: t["--plate-bg"], dimWith: t["--dim-light-with"] }).map((on) => contrast(accentInk, on)));
        assert.ok(least >= 4.5, `${name} on ${worn}: ${least.toFixed(3)}`);
      }
    }
  }
});

test("the app hands the saved palette to every surface: both windows at start, a phone wall as it starts, all on a change", () => {
  const at = (src, needle) => {
    assert.equal(src.split(needle).length, 2, `once: ${needle}`);
    return src.indexOf(needle);
  };
  const main = read("src-tauri/src/main.rs");
  assert.ok(at(main, "palette::publish(app.handle());") < at(main, "meter::start(app.handle());"), "at start, before the windows");
  const phone = read("src-tauri/src/phone.rs");
  assert.ok(at(phone, "Ok(server) => {") < at(phone, "server.set_palette(crate::palette::saved(app));"));
  assert.match(phone, /pub fn set_palette\(app: &AppHandle, id: serde_json::Value\) \{[^}]*server\.set_palette\(id\);/);
  const palette = read("src-tauri/src/palette.rs");
  assert.match(palette, /pub fn publish\(app: &AppHandle\) \{\s*let now = saved\(app\);\s*app\.state::<Palettes>\(\)\.0\.publish\(now\.clone\(\)\);\s*crate::phone::set_palette\(app, now\);\s*\}/);
  assert.match(palette, /pub fn saved\(app: &AppHandle\) -> Value \{\s*Value::from\(palette::of\(crate::read_prefs\(app\)\.as_ref\(\)\)\)\s*\}/);
  assert.match(palette, /\.subscribe\(window\.label\(\), crate::fleet::Webview\(on_message\)\);/);
  at(main, ".manage(palette::Palettes::default())");
  // Whole: Tauri reads an argument of another name as none given, and every pick would save null.
  assert.match(palette, /pub fn set_palette\(app: AppHandle, palette: Option<String>\) -> Result<\(\), String> \{\s*let value = palette::value\(palette\.as_deref\(\)\)\?;\s*let kept = crate::write_pref\(&app, palette::KEY, value\);\s*publish\(&app\);\s*if kept \{\s*Ok\(\(\)\)\s*\} else \{\s*Err\(/);
  assert.match(read("src/fleet/wall.js"), /tauri\("set_palette", \{ palette: asked \}\)/);
  const gauge = read("src/main.js");
  assert.match(gauge, /subscribePalette\(\(id\) => \{\s*palette = id;\s*wearPalette\(\);\s*\}, \{ inTauri, follow, log, search: location\.search \}\);/, "the gauge (gauge_palette in the browser suite watches it change)");
  assert.match(gauge, /trayLook = null;\s*wearOpacity\(\);/);
});

test("the app may save exactly the palettes the page offers", () => {
  const rust = read("src-tauri/fleet/src/palette.rs").match(/NAMED: \[&str; \d+\] = \[([^\]]+)\]/)[1];
  assert.deepEqual([...rust.matchAll(/"(\w+)"/g)].map((m) => m[1]), PALETTES.map((p) => p.id));
  assert.equal(PALETTES[0].id, DEFAULT_PALETTE);
  assert.deepEqual(["hue:0", "hue:359", "hue:360", "hue:07", "hue:", "210", "Ocean", null, undefined].map(hueOf), [0, 359, null, null, null, null, null, null, null]);
  assert.equal(paletteId("hue:999"), "gray");
});

test("a choice outranks the character set's palette, which outranks the default", () => {
  assert.equal(paletteFor("rose", { palette: "ocean" }), "rose");
  assert.equal(paletteFor(null, { palette: "ocean" }), "ocean");
  assert.equal(paletteFor(null, {}), "gray");
  assert.equal(paletteFor("nonsense", null), "gray");
});

test("wearing a palette takes the last one off, and Paper is light everywhere but on a phone", () => {
  const root = page();
  assert.equal(wear(root, "ocean"), "ocean");
  assert.equal(root.props.get("--wall-bg"), tokensOf("ocean")["--wall-bg"]);
  assert.match(root.props.get("--panel-rgb"), /^\d+ \d+ \d+$/);
  assert.equal(root.props.get("--badge-ring"), root.props.get("--wall-bg"));
  wear(root, "hue:77");
  assert.ok(!root.props.has("--band-gold"), "ocean's accent is gone, the house gold back");
  wear(root, "paper");
  assert.deepEqual([root.props.size, root.dataset.scheme, root.dataset.palette], [0, "light", "paper"]);
  wear(root, "gray");
  assert.deepEqual([root.props.size, "scheme" in root.dataset], [0, false], "the stylesheets' own set");
  assert.equal(wear(root, "paper", { served: true }), "gray");
  assert.ok(!("scheme" in root.dataset), "the phone stays dark");
  // The browser's own bar takes the wall's colour, a phone's too.
  assert.match(read("src/wall.html"), /<meta name="theme-color"/);
  const bar = {};
  root.ownerDocument = { querySelector: (sel) => (sel === 'meta[name="theme-color"]' ? { setAttribute: (k, v) => (bar[k] = v) } : null) };
  const bars = ["ocean", "paper", "gray"].map((id) => (wear(root, id), bar.content));
  assert.deepEqual(bars, [tokensOf("ocean")["--wall-bg"], swatch("paper").ground, token("--wall-bg")]);
});

test("no stylesheet or script follows the system's light mode: light is a palette", () => {
  for (const f of ["src/style.css", "src/fleet/wall.css", "src/fleet/clock.css", "src/fleet/rooms.css", "src/fleet/settings.css", "src/main.js", "src/opacity.js", "src/fleet/scheme.js", "src/fleet/wall.js", "src/wall.html"]) assert.doesNotMatch(read(f), /prefers-color-scheme/, f);
});

test("a swatch shows the colours its palette wears", () => {
  assert.equal(swatch("gray").ground, token("--wall-bg"));
  assert.equal(swatch("ocean").accent, tokensOf("ocean")["--band-gold"]);
  const light = css.slice(css.indexOf('data-scheme="light"] {\n'));
  assert.equal(swatch("paper").ground, light.match(/--wall-bg: (#[0-9a-f]{6})/)[1]);
});

test("a window the app sends no palette wears the default, and the log says why", async () => {
  const got = [];
  const said = [];
  const log = { warn: (...a) => said.push(a) };
  subscribePalette((id) => got.push(id), { inTauri: true, follow: () => Promise.reject("no such command"), log });
  await new Promise((done) => setTimeout(done));
  assert.deepEqual([got, said.length, said[0]?.[1]], [[null], 1, "no such command"]);
});
