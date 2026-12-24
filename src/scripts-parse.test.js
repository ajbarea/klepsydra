// Every script the pages load parses. The linter lets a name declared twice through, and no unit test
// imports a script that builds its page as it loads, so without this only a browser finds it.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { readdirSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

const run = promisify(execFile);
const root = fileURLToPath(new URL(".", import.meta.url));
const scripts = readdirSync(root, { recursive: true }).map((f) => f.replaceAll("\\", "/")).filter((f) => f.endsWith(".js") && !f.endsWith(".test.js"));

test("every script of the pages parses", async () => {
  assert.ok(scripts.includes("fleet/wall.js"), "the wall's own script is among them");
  const broken = [];
  const parse = (f) => run(process.execPath, ["--check", root + f]).catch((e) => broken.push(`${f}: ${/\w*Error: .*/.exec(e.stderr)?.[0] ?? e.message}`));
  for (let i = 0; i < scripts.length; i += 8) await Promise.all(scripts.slice(i, i + 8).map(parse));
  assert.deepEqual(broken, []);
});
