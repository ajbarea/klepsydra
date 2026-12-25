// The cards' two looks (cards.css, #968): what is written on a state's colour reads, on every palette, dark and light.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { contrast, mixOklab } from "./fleet/contrast.js";
import { card } from "./fleet/model.js";
import { LIGHTS, PALETTES, tokensOf } from "./fleet/palette.js";

const read = (f) => readFileSync(new URL(f, import.meta.url), "utf8");
const [wall, badge, cards] = ["./fleet/wall.css", "./fleet/badge.css", "./fleet/cards.css"].map(read);
const tokensIn = (block) => Object.fromEntries([...block.matchAll(/(--[\w-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
const root = (css, sel) => tokensIn(css.slice(css.indexOf(`${sel} {`), css.indexOf("\n}", css.indexOf(`${sel} {`))));
const BASE = { ...root(badge, ":root"), ...root(wall, ":root") };
const LIGHT = { ...BASE, ...root(badge, ':root[data-scheme="light"]'), ...root(wall, ':root[data-scheme="light"]') };
/** Every look: its name, whether light, and its tokens as hex. */
const LOOKS = [
  ...PALETTES.filter((p) => !p.light).map((p) => p.id).concat(Array.from({ length: 36 }, (_, i) => `hue:${i * 10}`)).map((id) => ({ id, light: false, t: { ...BASE, ...tokensOf(id) } })),
  ...LIGHTS.map((p) => p.id).concat(Array.from({ length: 36 }, (_, i) => `hue:${i * 10}:light`)).map((id) => ({ id, light: true, t: { ...LIGHT, ...tokensOf(id) } })),
];
const hex = (t, name) => {
  const v = t[name];
  return v?.startsWith("var(") ? hex(t, v.slice(4, -1)) : v;
};
const share = (re) => Number(cards.match(re)?.[1]) / 100;
const TINT = share(/--sign: color-mix\(in oklab, var\(--tone\) (\d+)%, var\(--card-bg\)\);/);
const LEAD = share(/--sign: color-mix\(in oklab, var\(--fill-needs\) (\d+)%, var\(--card-bg\)\);/);

test("a state's words read at 4.5:1 on its colour, in every palette and either light", () => {
  assert.equal(share(/--sign: color-mix\(in oklab, var\(--danger-bg\) (\d+)%, var\(--card-bg\)\);/), LEAD);
  assert.ok(LOOKS.length > 80 && TINT > 0 && LEAD > 0);
  const bad = [];
  for (const { id, light, t } of LOOKS) {
    const at = (what, fg, on) => {
      const r = contrast(fg, on);
      if (r < 4.5) bad.push(`${id}${light ? " light" : ""} ${what}: ${r.toFixed(2)}`);
    };
    at("needs you", hex(t, "--needs-ink"), hex(t, "--fill-needs"));
    at("error", hex(t, "--danger-ink"), hex(t, "--danger-bg"));
    const lead = mixOklab(hex(t, "--card-bg"), hex(t, "--fill-needs"), LEAD);
    const leadError = mixOklab(hex(t, "--card-bg"), hex(t, "--danger-bg"), LEAD);
    for (const ink of ["--text", "--text-dim"]) for (const on of [lead, leadError]) at(`the orchestrator's tint, ${ink}`, hex(t, ink), on);
    for (const tone of ["--tone-working", "--tone-done", "--tone-quiet"]) {
      const sign = mixOklab(hex(t, "--card-bg"), hex(t, tone), TINT);
      for (const ink of ["--text", "--text-dim", "--pill-age"]) at(`${tone}, ${ink}`, hex(t, ink), sign);
    }
  }
  assert.deepEqual(bad, []);
});

test("a character's name reads at 4.5:1 in its own colour on the card", () => {
  for (const id of ["kourai", "professions", "dicebear"]) {
    const cast = JSON.parse(read(`./fleet/themes/${id}.json`));
    for (const face of Object.keys(cast.characters)) {
      const c = card({ session_id: "s", status: "working", face }, cast, 0);
      for (const { id: worn, light, t } of LOOKS) {
        const r = contrast(light ? c.accentInkLight : c.accentInk, hex(t, "--card-bg"));
        assert.ok(r >= 4.5, `${c.name} on ${worn}: ${r.toFixed(2)}`);
      }
    }
  }
});

/** A selector list's parts at its top level: commas inside brackets part nothing. */
function parts(list) {
  let depth = 0;
  return [...list].reduce((out, ch) => {
    depth += ch === "(" ? 1 : ch === ")" ? -1 : 0;
    if (ch === "," && !depth) out.push("");
    else out[out.length - 1] += ch;
    return out;
  }, [""]);
}

/** Every selector a list stands for, each :is() and :where() written out: a guard on one of its branches guards no other. */
function each(list) {
  return parts(list).flatMap((sel) => {
    const found = /:(?:is|where)\(/.exec(sel);
    if (!found) return [sel];
    const at = found.index;
    const from = at + found[0].length;
    let end = from;
    for (let depth = 1; depth; end++) depth += sel[end] === "(" ? 1 : sel[end] === ")" ? -1 : 0;
    return parts(sel.slice(from, end - 1)).flatMap((branch) => each(sel.slice(0, at) + branch.trim() + sel.slice(end)));
  });
}

test("the phone's page keeps its own compact card", () => {
  assert.deepEqual(each(".a:is(.b, .c:is(.d, .e)) .f, .g"), [".a.b .f", ".a.c.d .f", ".a.c.e .f", " .g"]);
  assert.deepEqual(each(":where(.a, .b) .c"), [".a .c", ".b .c"]);
  for (const [, sel] of cards.matchAll(/\n([^\n@{}]*\[data-(?:density="compact"|fit="brief")\][^{]*)\{/g)) {
    if (!sel.includes(':not([data-density="compact"])')) assert.ok(sel.trim().startsWith(":root:not(.served) "), sel);
  }
  // A rule that names neither look reaches the phone's compact card too: it may only set tokens.
  const plain = cards.replace(/\/\*[\s\S]*?\*\//g, "");
  let seen = 0;
  for (const [, sels, body] of plain.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    const looks = (sel) => sel.includes(':not([data-density="compact"])') || sel.includes(":root:not(.served)");
    if (each(sels).every(looks)) continue;
    seen++;
    for (const line of body.split(";").map((x) => x.trim()).filter(Boolean)) assert.match(line, /^--/, `${sels.trim()} { ${line} }`);
  }
  assert.ok(seen >= 3, "the rules for both looks were read");
});
