// One shared markdown renderer (#1224): only markdown.js parses markdown-it tokens into DOM
// elements, and no view rolls a second markdown-to-DOM renderer or table style of its own.
import assert from "node:assert/strict";
import { test } from "node:test";
import { code, sources } from "../scripts/ui-parts.mjs";

const RENDERER = "src/fleet/markdown.js";
const LOOK = "src/fleet/markdown.css";

test("only markdown.js imports markdown-it, and queue.js does not build a second renderer", () => {
  const files = sources();
  const importers = [];
  for (const [file, raw] of files) {
    if (!file.endsWith(".js")) continue;
    if (/markdown-it/.test(code(raw))) importers.push(file);
  }
  assert.deepEqual(importers, [RENDERER]);
  assert.ok(files.has(LOOK), `${LOOK} exists`);
  assert.match(files.get("src/wall.html"), /href="fleet\/markdown\.css"/);
  for (const f of ["src/fleet/chatview.js", "src/fleet/sessionview.js"]) {
    assert.match(code(files.get(f)), /from "\.\/markdown\.js"/, f);
  }
  assert.doesNotMatch(code(files.get("src/fleet/queue.js")), /\bcreateElement\b/, "queue.js delegates DOM building to markdown.js");
});
