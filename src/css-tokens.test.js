import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";

// A var() naming a custom property no stylesheet of its page defines (and no
// script sets) resolves to nothing, or silently to its fallback: a toggle
// whose knob is transparent passes every other test. Each page's stylesheets
// and scripts must define every property they use.
const SRC = new URL("./", import.meta.url).pathname;
const read = (rel) => readFileSync(join(SRC, rel), "utf8");
const strip = (css) => css.replace(/\/\*[\s\S]*?\*\//g, "");

function files(dir, ext, out = []) {
  for (const e of readdirSync(join(SRC, dir), { withFileTypes: true })) {
    const rel = join(dir, e.name);
    if (e.isDirectory()) files(rel, ext, out);
    else if (e.name.endsWith(ext) && !e.name.endsWith(`.test${ext}`)) out.push(rel);
  }
  return out;
}

/** The custom properties `css` uses in a var(), each with whether it gave a fallback. */
export function used(css) {
  return [...strip(css).matchAll(/var\(\s*(--[\w-]+)\s*(,?)/g)].map((m) => ({ name: m[1], fallback: m[2] === "," }));
}

/** The custom properties `css` declares. */
export function declared(css) {
  return new Set([...strip(css).matchAll(/(?:^|[{;\s])(--[\w-]+)\s*:/g)].map((m) => m[1]));
}

/** The custom properties `js` may write: a string naming one that it does not only read, or a style="" in its markup. */
export function written(js) {
  return [...js.matchAll(/(?<!getPropertyValue\(\s*)["'`](--[\w-]+)["'`]|style="[^"]*?(--[\w-]+)\s*:/g)].map((m) => m[1] ?? m[2]);
}

/** The scripts `page` loads: its script tags' files and what they import, in turn. */
function scriptsOf(page) {
  const seen = new Set();
  const load = (f) => {
    if (seen.has(f) || !f.endsWith(".js")) return;
    seen.add(f);
    for (const m of read(f).matchAll(/(?:from|import)\s*\(?\s*["'`](\.[^"'`$]+)["'`]/g)) load(join(dirname(f), m[1]));
  };
  for (const m of read(page).matchAll(/<script[^>]*src="([^"]+)"/g)) load(join(".", m[1]));
  return [...seen];
}

/** The stylesheets `page` loads: its own links, and those a script of it adds later (stillpool.js). */
const sheetsOf = (page) => [
  ...[...read(page).matchAll(/<link[^>]*rel="stylesheet"[^>]*href="([^"]+)"/g)].map((m) => m[1]),
  ...scriptsOf(page).flatMap((f) => [...read(f).matchAll(/rel: "stylesheet", href: "([^"]+)"/g)].map((m) => m[1])),
].filter((h) => !/^https?:/.test(h)).map((h) => join(".", h));

const PAGES = readdirSync(SRC).filter((f) => f.endsWith(".html"));

test("the token check catches an undefined property, with or without a fallback", () => {
  const css = ":root { --text: #fff; } .a { color: var(--text); background: var(--ink); border-color: var(--gold, #c9a24a); }";
  const missing = used(css).filter((u) => !declared(css).has(u.name)).map((u) => u.name);
  assert.deepEqual(missing, ["--ink", "--gold"]);
  assert.deepEqual(written(`el.style.setProperty("--a", 1); el.innerHTML = '<i style="--b:2">'; root.getPropertyValue("--c");`), ["--a", "--b"], "reading a property does not set it");
  assert.ok(scriptsOf("wall.html").includes("fleet/stage.js") && !scriptsOf("wall.html").includes("main.js"), "a page's own scripts, imports followed");
});

for (const page of PAGES) {
  test(`${page}: every custom property its stylesheets use is defined for it`, () => {
    const html = read(page);
    const css = sheetsOf(page).map(read).join("\n") + [...html.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map((m) => m[1]).join("\n");
    const defined = new Set([...declared(css), ...written(html), ...scriptsOf(page).flatMap((f) => written(read(f)))]);
    const missing = [...new Set(used(css).filter((u) => !defined.has(u.name)).map((u) => u.name))];
    assert.deepEqual(missing, [], `${page} uses properties nothing defines`);
  });
}

test("every stylesheet is loaded by a page, so the check above reads it", () => {
  const loaded = new Set(PAGES.flatMap(sheetsOf));
  assert.ok(sheetsOf("wall.html").includes("fleet/games/games.css"), "one that a script adds is read too");
  for (const sheet of files(".", ".css")) assert.ok(loaded.has(sheet), `${sheet} is loaded by no page`);
});
