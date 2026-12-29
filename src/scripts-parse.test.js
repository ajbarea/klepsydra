// Every script the pages load parses, as the page loads it. The linter lets a name declared twice through, and no unit
// test imports a script that builds its page as it loads, so without this only a browser finds it.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { Script } from "node:vm";

const run = promisify(execFile);
const root = fileURLToPath(new URL(".", import.meta.url));
const files = readdirSync(root, { recursive: true }).map((f) => f.replaceAll("\\", "/"));
const scripts = files.filter((f) => /\.m?js$/.test(f) && !f.endsWith(".test.js"));

// What a page loads with a plain <script>, and the service worker, registered without a type: no import, export or await at their top.
const pages = files.filter((f) => f.endsWith(".html"));
const plain = pages.flatMap((page) => [...readFileSync(root + page, "utf8").matchAll(/<script(?![^>]*type="module")[^>]*src="([^"]+)"/g)].map((m) => m[1]));
const classic = new Set([...plain, "sw.js"]);

test("every script of the pages parses", async () => {
  for (const f of ["fleet/wall.js", ...classic]) assert.ok(scripts.includes(f), `${f} is among them`);
  assert.ok(classic.has("fleet/scheme.js") && scripts.some((f) => f.endsWith(".mjs")), "the kinds of script are told apart");
  assert.match(readFileSync(`${root}fleet/wall.js`, "utf8"), /serviceWorker\?\.register\("\/sw\.js"\)/, "the service worker is a classic script");
  const broken = [];
  for (const f of classic) {
    try {
      new Script(readFileSync(root + f, "utf8"), { filename: f });
    } catch (e) {
      broken.push(`${f}: ${e}`);
    }
  }
  const parse = (f) => run(process.execPath, ["--check", root + f]).catch((e) => broken.push(`${f}: ${/\w*Error: .*/.exec(e.stderr)?.[0] ?? e.message}`));
  const modules = scripts.filter((f) => !classic.has(f));
  for (let i = 0; i < modules.length; i += 8) await Promise.all(modules.slice(i, i + 8).map(parse));
  assert.deepEqual(broken, []);
});
