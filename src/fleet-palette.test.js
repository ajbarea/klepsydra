// The palettes: every one readable, the pages' and the app's lists the same,
// and what a palette sets gone again when the next one is worn.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { contrast, oklab, mixOklab } from "./fleet/contrast.js";
import { accentLight, bandGrounds, bothTones, card } from "./fleet/model.js";
import { CALLS, COPPER, DARK, DEFAULT_PALETTE, LIGHTS, PALETTES, deepened, faint, hallHue, hallOf, hueOf, leastContrast, nearCall, paletteFor, paletteId, paletteOf, subscribePalette, swatch, tokensOf, twin, wear } from "./fleet/palette.js";

const read = (f) => readFileSync(new URL(`../${f}`, import.meta.url), "utf8");
const css = read("src/fleet/wall.css");
const token = (name) => css.match(new RegExp(`${name}:\\s*(#[0-9a-fA-F]{6})`))[1].toLowerCase();
const EVERY = [...PALETTES.map((p) => p.id), ...Array.from({ length: 360 }, (_, h) => `hue:${h}`)].filter((id) => Object.keys(tokensOf(id)).length);
/** Every light look, and what a light page's own block in `sheet` sets. */
const LIGHT_EVERY = [...LIGHTS.filter((p) => p.hue !== undefined).map((p) => p.id), ...Array.from({ length: 360 }, (_, h) => `hue:${h}:light`)];
const blockOf = (sheet, selector) => {
  const at = sheet.indexOf(`${selector} {\n`);
  assert.ok(at >= 0, selector);
  return Object.fromEntries([...sheet.slice(at, sheet.indexOf("}", at)).matchAll(/(--[\w-]+): ([^;]+);/g)].map((m) => [m[1], m[2]]));
};
const LIGHT_CSS = blockOf(css, ':root[data-scheme="light"]');
const cast = () => ["kourai", "professions", "dicebear"].flatMap((id) => Object.values(JSON.parse(read(`src/fleet/themes/${id}.json`)).characters));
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

test("so does every light twin, and Paper, with the status colours a light page wears", () => {
  assert.equal(LIGHT_EVERY.length, 366);
  for (const id of LIGHT_EVERY) assert.deepEqual(faint(tokensOf(id), { light: true }), [], id);
  assert.deepEqual(faint({ ...LIGHT_CSS, "--grip-dot": "#74716e" }, { light: true }), [], "Paper");
  // The colours the check measures are the stylesheet's.
  const mine = [...read("src/fleet/palette.js").match(/const LIGHT_STATUS = (.+);/)[1].matchAll(/\["(--[\w-]+)", "(#[0-9a-f]{6})"/g)];
  assert.equal(mine.length, 7);
  for (const [, name, colour] of mine) assert.equal(LIGHT_CSS[name] ?? read("src/fleet/badge.css").match(/--badge-error: (#[0-9a-f]{6});/)[1], colour, name);
  const t = tokensOf("ocean:light");
  for (const name of ["--text-faint", "--heading", "--gold-ink", "--tone-quiet", "--grip-dot"]) assert.ok(faint({ ...t, [name]: t["--card-line"] }, { light: true }).some((f) => f.what === name), `a faint ${name} is caught`);
});

test("on every light look Streams' words hold 4.5:1 and its marks 3:1, on the page and on a label's plate", () => {
  const dark = blockOf(read("src/fleet/clock.css"), "#water-clock");
  const light = blockOf(read("src/fleet/clock.css"), ':root[data-scheme="light"] #water-clock');
  assert.match(read("src/fleet/clock.css"), /\.pool :is\(\.what, \.more-ask\) \{[^}]*color: light-dark\(var\(--text-dim\), var\(--text-faint\)\);/);
  for (const id of ["paper", ...LIGHT_EVERY]) {
    const page = { ...LIGHT_CSS, ...tokensOf(id) };
    const of = (name) => {
      const v = light[name] ?? page[name];
      return v.startsWith("var(") ? page[v.slice(4, -1)] : v;
    };
    for (const on of ["--wall-bg", "--plinth-bg"]) {
      for (const word of ["--ivory", "--mark", "--ask", "--tone-needs", "--done-text", "--band-gold", "--text", "--text-dim", "--text-quiet", "--text-faint"]) {
        const is = contrast(of(word), of(on));
        assert.ok(is >= 4.5, `${id}: ${word} on ${on} is ${is.toFixed(2)}`);
      }
      for (const mark of ["--stone", "--red", "--stone-joint"]) {
        const is = contrast(of(mark), of(on));
        assert.ok(is >= 3, `${id}: ${mark} on ${on} is ${is.toFixed(2)}`);
      }
    }
    const asking = mixOklab(of("--card-quiet"), of("--tone-needs"), 0.14); // clock.css's wash on an asking pool
    assert.ok(contrast(of("--text-dim"), asking) >= 4.5, `${id}: the small words of an asking pool`);
    assert.ok(contrast(of("--on-gold"), of("--band-gold")) >= 4.5, `${id}: the now label`);
    assert.ok(contrast(of("--on-ivory"), of("--ivory")) >= 4.5, `${id}: the hour under the pointer`);
  }
  // Each colour a light page changes has its dark one, so no dark palette goes without. A swatch of the legend keeps its own in the page.
  for (const name of Object.keys(light)) assert.ok(name in dark || name.startsWith("--lg-") || css.includes(`  ${name}: `), `${name} has a dark value`);
});

test("on every light look a character's edge holds 3:1, its hue kept", () => {
  for (const id of ["paper", ...LIGHT_EVERY]) {
    const page = { ...LIGHT_CSS, ...tokensOf(id) };
    for (const { accent, name } of cast()) for (const on of ["--wall-bg", "--card-bg", "--card-quiet"]) assert.ok(contrast(accentLight(accent), page[on]) >= 3, `${name} on ${id} ${on}`);
  }
  for (const { accent, name } of cast()) {
    const [was, now] = [lch(accent), lch(accentLight(accent))];
    if (was.C > 0.03) assert.ok(Math.abs(((was.h - now.h + 540) % 360) - 180) < 4, `${name}: hue ${was.h.toFixed(0)} is now ${now.h.toFixed(0)}`);
  }
  assert.equal(deepened("#000000", ["#ffffff"], 3), "#000000", "what holds already is left alone");
});

test("an accent for both schemes gives the light page the deep one", () => {
  for (const { accent, name } of cast()) assert.equal(bothTones(accent), `light-dark(${accentLight(accent)}, ${accent})`, name);
  assert.ok(contrast(accentLight("#f0e442"), "#eae7e4") >= 3 && contrast("#f0e442", "#eae7e4") < 3, "they are not the same");
});

test("no small word wears a status mark's colour: a light page's marks hold only 3:1", () => {
  const big = [/\.tally \.t-(needs|done|error) b/, /#water-clock/]; // the header's large numbers; Streams sets its own word colours
  for (const f of ["wall", "rooms", "settings", "clock"]) for (const [, rule] of read(`src/fleet/${f}.css`).matchAll(/([^{}]+\{[^{}]*[\s;{]color: var\(--tone-(?:needs|done|error)\)[^{}]*\})/g)) assert.ok(big.some((ok) => ok.test(rule)), `${f}.css: ${rule.trim()}`);
});

test("on every light look a light band's name, epithet and task hold 4.5:1 over its wash, in each light", () => {
  const WASH = 0.06; // fleet-accent.test.js holds it to wall.css
  const dimWith = css.match(/--dim-light-with: (#[0-9a-f]{6});/)[1];
  let epithets = 0;
  for (const theme of ["kourai", "professions", "dicebear"]) {
    const people = JSON.parse(read(`src/fleet/themes/${theme}.json`));
    for (const face of Object.keys(people.characters)) {
      const { accent, accentInkLight, name } = card({ session_id: "s", status: "working", face }, people, 0);
      epithets += Boolean(accentInkLight);
      for (const id of ["paper", ...LIGHT_EVERY]) {
        const page = { ...LIGHT_CSS, ...tokensOf(id) };
        for (const on of bandGrounds(accent, { plate: mixOklab(page["--card-bg"], accent, WASH), dimWith: page["--dim-light-with"] ?? dimWith })) {
          for (const [what, ink] of [["name", page["--text"]], ["epithet", accentInkLight], ["task", page["--text-dim"]]]) assert.ok(contrast(ink, on) >= 4.5, `${name}'s ${what} on ${id}: ${contrast(ink, on).toFixed(2)}`);
        }
      }
    }
  }
  assert.equal(epithets, cast().length, "every character has its light ink");
});

test("every palette has a twin of the same hue in the other scheme", () => {
  assert.equal(DARK.length, LIGHTS.length);
  DARK.forEach((p, i) => {
    assert.deepEqual([twin(p.id, true), twin(LIGHTS[i].id, false)], [LIGHTS[i].id, p.id]);
    assert.deepEqual([twin(p.id, false), twin(LIGHTS[i].id, true)], [p.id, LIGHTS[i].id], "asked for the scheme it is in, it stays");
    assert.equal(paletteOf(LIGHTS[i].id).hue, p.hue);
  });
  assert.deepEqual([twin("hue:210", true), twin("hue:210:light", false), hueOf("hue:210:light")], ["hue:210:light", "hue:210", 210]);
  assert.deepEqual(["gray:light", "paper:light", "ocean:light:light", "hue:360:light"].map(paletteId), Array(4).fill("gray"));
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

test("the orchestrator's ground is the palette's own hue, copper where that would read as amber or red", () => {
  assert.deepEqual([token("--hall"), LIGHT_CSS["--hall"]], [hallOf(COPPER), hallOf(COPPER, true)], "the stylesheets' own two");
  for (let hue = 0; hue < 360; hue++) for (const light of [false, true]) {
    const h = lch(tokensOf(`hue:${hue}${light ? ":light" : ""}`)["--hall"]).h;
    const off = Math.abs(((h - hallHue(hue) + 540) % 360) - 180);
    // A deep blue-green at this strength is past what a screen shows, so its hue moves a little.
    assert.ok(off < 12, `hue ${hue}${light ? " light" : ""} gives ${h.toFixed(0)}`);
  }
  const red = lch(token("--danger-bg")).h;
  for (let hue = 0; hue < 360; hue++) {
    if (nearCall(hue)) assert.equal(hallHue(hue), COPPER, `${hue}: a call's own hue`);
    if (Math.abs(hue - red) <= 10) assert.equal(hallHue(hue), COPPER, `${hue}: an error's red fill`);
  }
  assert.deepEqual([8, 325, 285, 220, 155].map(hallHue), [8, 325, 285, 220, 155], "the named palettes keep theirs");
});

test("on the orchestrator's ground every word holds 4.5:1, rays or not, and it stands apart from a worker's card", () => {
  const his = blockOf(read("src/fleet/grow.css"), ":root:not(.served) .wall > .card.orchestrator");
  const needs = read("src/fleet/badge.css").match(/--badge-needs: (#[0-9a-f]{6});/)[1];
  const house = Object.fromEntries(["--text", "--card-bg", "--hall", "--danger-bg", "--tone-done"].map((n) => [n, token(n)]));
  const parts = (v, page) => {
    const m = v.match(/^color-mix\(in oklab, var\((--[\w-]+)\) (\d+)%, var\((--[\w-]+)\)\)$/);
    return m ? mixOklab(page[m[3]], page[m[1]], m[2] / 100) : v;
  };
  // A see-through color is laid over in sRGB, as the browser does it, not mixed in OKLab.
  const over = (under, top, a) => `#${[1, 3, 5].map((i) => Math.round(Number.parseInt(under.slice(i, i + 2), 16) * (1 - a) + Number.parseInt(top.slice(i, i + 2), 16) * a).toString(16).padStart(2, "0")).join("")}`;
  const rays = Number(read("src/fleet/grow.css").match(/repeating-conic-gradient\([^;]*var\(--text\) (\d+)%, transparent\)/)[1]) / 100;
  for (const id of ["gray", ...EVERY, "paper", ...LIGHT_EVERY]) {
    const { light } = paletteOf(id);
    const page = { ...house, ...(light ? { "--danger-bg": house["--danger-bg"], ...LIGHT_CSS } : {}), ...tokensOf(id), "--fill-needs": needs };
    const words = {
      text: page["--text"],
      dim: parts(his["--text-dim"], page),
      error: parts(his["--text-error"], page),
      done: parts(his["--text-done"], page),
      ask: parts(light ? LIGHT_CSS["--hall-needs"] : css.match(/--hall-needs: ([^;]+);/)[1], page),
    };
    const hall = page["--hall"];
    for (const [on, ground] of [["ground", hall], ["ray", over(hall, page["--text"], rays)]]) for (const [what, colour] of Object.entries(words)) {
      assert.ok(contrast(colour, ground) >= 4.5, `${id} ${what} on his ${on}: ${contrast(colour, ground).toFixed(2)}`);
    }
    assert.ok(contrast(parts(his["--frame"], page), hall) >= 3, `${id} frame`);
    const [p, q] = [oklab(hall), oklab(page["--card-bg"])];
    assert.ok(Math.hypot(...p.map((v, i) => v - q[i])) >= 0.1, `${id}: his card looks like a worker's`);
  }
});

test("wearing a palette takes the last one off, and a light one says so", () => {
  const root = page();
  assert.equal(wear(root, "ocean"), "ocean");
  assert.equal(root.props.get("--wall-bg"), tokensOf("ocean")["--wall-bg"]);
  assert.match(root.props.get("--panel-rgb"), /^\d+ \d+ \d+$/);
  assert.equal(root.props.get("--hall"), hallOf(220), "the orchestrator's ground reaches the page");
  assert.equal(root.props.get("--badge-ring"), root.props.get("--wall-bg"));
  wear(root, "hue:77");
  assert.ok(!root.props.has("--band-gold"), "ocean's accent is gone, the house gold back");
  wear(root, "paper");
  assert.deepEqual([root.props.size, root.dataset.scheme, root.dataset.palette], [0, "light", "paper"]);
  wear(root, "gray");
  assert.deepEqual([root.props.size, "scheme" in root.dataset], [0, false], "the stylesheets' own set");
  assert.equal(wear(root, "ocean:light"), "ocean:light");
  assert.deepEqual([root.dataset.scheme, root.props.get("--wall-bg")], ["light", tokensOf("ocean:light")["--wall-bg"]]);
  wear(root, "gray");
  assert.deepEqual([root.props.size, "scheme" in root.dataset], [0, false], "and off again");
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

test("an account that is out is dimmed by ink, which holds 4.5:1 for its words and 3:1 for its mark in every palette (#1274)", () => {
  const bodies = (file, sel) => [...read(file).replace(/\/\*[\s\S]*?\*\//g, "").matchAll(/([^{}]+)\{([^}]*)\}/g)].filter(([, s]) => s.includes(sel)).map(([, , b]) => b);
  const house = Object.fromEntries(["--text-dim", "--card-bg", "--wall-bg", "--ring-track"].map((n) => [n, token(n)]));
  const chip = bodies("src/style.css", ".resting");
  const rows = bodies("src/fleet/wall.css", ".resting");
  assert.ok(chip.some((b) => /(?<![-\w])color: var\(--text-dim\)/.test(b)) && rows.some((b) => /stroke: var\(--text-dim\)/.test(b)));
  for (const b of [...chip, ...rows]) assert.doesNotMatch(b, /opacity|filter/, "never faded");
  const faintOn = (id, ink, grounds) => { for (const [on, g, min] of grounds) assert.ok(contrast(ink, g) >= min, `${id} on ${on}: ${contrast(ink, g).toFixed(2)}`); };
  for (const id of ["gray", ...EVERY, "paper", ...LIGHT_EVERY]) {
    const root = { dataset: {}, style: { setProperty: (k, v) => set.set(k, v), removeProperty: (k) => set.delete(k) } };
    const set = new Map();
    wear(root, id);
    const { light } = paletteOf(id);
    const page = { ...house, ...(light ? LIGHT_CSS : {}), ...tokensOf(id) };
    faintOn(id, page["--text-dim"], [["the sheet", page["--card-bg"], 4.5], ["the phone's page", page["--wall-bg"], 4.5], ["the ring's track", page["--ring-track"], 3]]);
    const meter = Object.fromEntries([...read("src/style.css").matchAll(light ? /:root\[data-scheme="light"\] \{([^}]*)\}/g : /^:root \{([^}]*)\}/gm)].flatMap(([, b]) => [...b.matchAll(/(--[\w-]+):\s*([^;]+);/g)].map(([, k, v]) => [k, v])));
    const panel = `#${(set.get("--panel-rgb") ?? meter["--panel-rgb"]).split(" ").map((n) => Number(n).toString(16).padStart(2, "0")).join("")}`;
    faintOn(id, set.get("--text-dim") ?? meter["--text-dim"], [["the meter", panel, 4.5]]);
  }
});
