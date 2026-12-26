// One shell for every side drawer (#1072): sidepanel.js and sidepanel.css alone say how a drawer opens, shuts,
// is headed and how wide it is. The first test reads the app's sources; the second breaks each rule on purpose.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const SHELL = "src/fleet/sidepanel.js";
const LOOK = "src/fleet/sidepanel.css";
const PAGE = "src/wall.html";
/** The drawers of the right edge. A new one is named here, and in the browser suite's `every_drawer`. */
const DRAWERS = ["ledger", "needs", "whatsnew", "work"];
/** What else opens over the wall, and is no drawer: the menus under the bar's buttons, a face's picture, a question. */
const OTHERS = ["ci", "end-dialog", "health", "new-menu", "portrait"];
/** Files that build a dialog of their own in script: the phone's bottom sheets, and the questions Settings asks. */
const BUILDERS = ["src/fleet/phonetop.js", "src/fleet/settings.js", SHELL];

const sources = () => new Map(readdirSync(join(ROOT, "src"), { recursive: true })
  .map((f) => relative(ROOT, join(ROOT, "src", f)).split(sep).join("/"))
  .filter((f) => /\.(js|css|html)$/.test(f) && !f.endsWith(".test.js"))
  .map((f) => [f, readFileSync(join(ROOT, f), "utf8")]));

/** `s` split at each `at` that stands outside every bracket. */
function split(s, at) {
  const out = [""];
  let deep = 0;
  for (const c of s) {
    if (c === "(" || c === "[") deep++;
    else if (c === ")" || c === "]") deep--;
    if (!deep && at.includes(c)) out.push("");
    else out[out.length - 1] += c;
  }
  return out.map((p) => p.trim()).filter(Boolean);
}

/** What each selector of a rule styles, without what it only asks about: `.a > .b:has(.c)` is `.b`. */
const subjects = (selector) => split(selector, ",").map((s) => split(s, " >+~\n\t").at(-1) ?? "")
  .map((s) => s.replace(/:(has|not)\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)/g, ""));

/** A script without its comments, each of which stands on lines of its own or ends one after two spaces or a semicolon. */
const code = (js) => js.replace(/^[ \t]*\/\*[\s\S]*?\*\//gm, "").replace(/(^[ \t]*|[;,{})] )\/\/.*$/gm, "$1");

const rules = (css) => [...css.replace(/\/\*[\s\S]*?\*\//g, "").matchAll(/([^{}]+)\{([^{}]*)\}/g)]
  .map(([, selector, body]) => ({ selector: selector.trim(), body: body.split(";").map((d) => d.trim()).filter(Boolean) }));

/** Whether a rule's box is fixed to the right edge from top to bottom: a side panel's place. */
function edgewise(body) {
  const has = Object.fromEntries(body.map((d) => [d.slice(0, d.indexOf(":")).trim(), d.slice(d.indexOf(":") + 1).trim()]));
  if (has.position !== "fixed") return false;
  const inset = split(has.inset ?? "auto", " ");
  const [top, right = top, bottom = top, left = right] = inset;
  const at = { top, right, bottom, left, ...has };
  const tall = (at.top !== "auto" && at.bottom !== "auto") || /100d?vh/.test(has.height ?? "");
  return tall && at.right !== "auto" && at.left === "auto";
}

/** What of a drawer's shell stands outside the shell: "file: what", one each. */
function breaches(files) {
  const found = [];
  const page = files.get(PAGE);
  const named = [];
  for (const [file, raw] of files) {
    if (file.endsWith(".js")) {
      const text = code(raw);
      const calls = file === SHELL ? 0 : text.split("createSidePanel(").length - 1;
      const names = [...text.matchAll(/createSidePanel\(\{\s*name: "([\w-]+)"/g)].map((m) => m[1]);
      if (names.length !== calls) found.push(`${file}: a drawer without its name first`);
      named.push(...names);
      if (file === SHELL) continue;
      const own = (what, re) => re.test(text) && found.push(`${file}: ${what}`);
      own("builds a part of the shell", /side-(art|close|edge|expand|grip|head|line|panel|room|strip|tab|title|words)\b/);
      own("sets a drawer's width", /--(panel|dock)-w\b|col-resize/);
      own("keeps a width or text size of its own", new RegExp(`klepsydra\\.(${DRAWERS.join("|")}|side)\\.(width|text)\\b`));
      if (!BUILDERS.includes(file)) own("builds a dialog", /["'`]dialog["'`]\s*[,)]|<dialog[\s>]/);
      if (!calls) continue;
      own("opens or shuts a dialog itself", /\b(dialog|drawer)\??\.(show|showModal|close|requestClose)\(/);
      own("has its own × or header", /[×✕✖]|["'`](Close|header)["'`]|<header|side-?head/);
      own("shuts on a click outside by itself", /\.target === (dialog|drawer)\b/);
      if (!names.includes("needs")) own("hears Escape itself", /["'`]Escape["'`]|["'`]cancel["'`]/); // Needs you is a page too, which Escape leaves
    } else if (file.endsWith(".css") && file !== LOOK) {
      const ours = new RegExp(`\\.side-[\\w-]+|#(${DRAWERS.join("|")})(?![\\w-])|\\.(ledger|work)(?![\\w-])|^dialog(?![\\w-])`);
      for (const { selector, body } of rules(raw)) {
        if (subjects(selector).some((s) => ours.test(s)) && !body.every((d) => /^(display: none( !important)?|app-region: .*)$/.test(d))) found.push(`${file}: styles the shell: ${selector}`);
        if (edgewise(body)) found.push(`${file}: a side panel of its own: ${selector}`);
        if (body.some((d) => /^--(panel|dock)-w:/.test(d))) found.push(`${file}: sets a drawer's width: ${selector}`);
      }
    }
  }
  if (named.sort().join() !== DRAWERS.join()) found.push(`the drawers are ${named.join(", ")}`);
  const over = [...page.matchAll(/<(\w+)([^>]*)>/g)].filter(([, tag, rest]) => tag === "dialog" || /\spopover(=|\s|$)/.test(rest))
    .map(([, , rest]) => rest.match(/\bid="([\w-]+)"/)?.[1] ?? rest);
  for (const id of over) if (![...DRAWERS, ...OTHERS].includes(id)) found.push(`${PAGE}: ${id} opens over the wall and is no drawer`);
  for (const name of DRAWERS) if (!new RegExp(`<dialog id="${name}"[^>]*></dialog>`).test(page)) found.push(`${PAGE}: ${name} is not an empty dialog for the shell to fill`);
  const edges = [...files].flatMap(([f, text]) => (f === SHELL || !f.endsWith(".js") ? [] : [...code(text).matchAll(/^.*\bcreateEdge\(.*$/gm)].filter(([line]) => !/^\s*edge = createEdge\(\),$/.test(line)).map(() => f))); // that line is a default, for a test's page
  return found.concat(edges.length > 1 ? [`more than one edge: ${edges.join(", ")}`] : []);
}

test("no drawer has a close, a width or a header of its own", () => {
  const files = sources();
  assert.ok(files.has(SHELL) && files.has(LOOK) && files.has(PAGE) && files.size > 60, `${files.size} files read`);
  assert.deepEqual(breaches(files), []);
});

test("a drawer that brings its own is found", () => {
  const planted = [
    ["src/fleet/workdrawer.js", 'const x = make("button", "side-close");', "builds a part of the shell"],
    ["src/fleet/whatsnew.js", 'dialog.style.setProperty("--panel-w", "600px");', "sets a drawer's width"],
    ["src/fleet/drawer.js", 'localStorage.setItem("klepsydra.ledger.width", "600");', "keeps a width or text size of its own"],
    ["src/fleet/drawer.js", "dialog.showModal();", "opens or shuts a dialog itself"],
    ["src/fleet/whatsnew.js", "shut.addEventListener('click', () => dialog.close());", "opens or shuts a dialog itself"],
    ["src/fleet/workdrawer.js", 'shut.textContent = "×";', "has its own × or header"],
    ["src/fleet/workdrawer.js", 'shut.ariaLabel = "Close";', "has its own × or header"],
    ["src/fleet/whatsnew.js", 'const head = make("header", {});', "has its own × or header"],
    ["src/fleet/drawer.js", "if (e.target === dialog) shut();", "shuts on a click outside by itself"],
    ["src/fleet/workdrawer.js", 'if (e.key === "Escape") shut();', "hears Escape itself"],
    ["src/fleet/wall.js", 'const mine = document.createElement("dialog");', "builds a dialog"],
    ["src/fleet/wall.js", "const second = createEdge();", "more than one edge"],
    ["src/fleet/notes.js", 'createSidePanel({ name: "notes", title: "Notes" });', "the drawers are"],
    ["src/fleet/notes.js", 'createSidePanel({ title: "Notes" });', "a drawer without its name first"],
    ["src/fleet/whatsnew.css", "#whatsnew { width: min(520px, 100vw); }", "styles the shell"],
    ["src/fleet/wall.css", ".ledger { padding: 0 24px; }", "styles the shell"],
    ["src/fleet/wall.css", "body.wide #work .side-title { font-size: 30px; }", "styles the shell"],
    ["src/fleet/rooms.css", "@media (width < 900px) { .own-bar .side-panel:not(.x) { top: 0; } }", "styles the shell"],
    ["src/fleet/wall.css", ".notes { position: fixed; inset: 0 0 0 auto; width: 400px; }", "a side panel of its own"],
    ["src/fleet/wall.css", ".notes { position: fixed; top: 0; right: 0; bottom: 0; }", "a side panel of its own"],
    ["src/fleet/wall.css", ".notes { position: fixed; top: 0; right: 0; height: 100vh; }", "a side panel of its own"],
    ["src/fleet/wall.css", ":root { --panel-w: 600px; }", "sets a drawer's width"],
    [PAGE, '<dialog id="notes"></dialog>', "opens over the wall and is no drawer"],
    [PAGE, '<aside popover="manual" id="notes"></aside>', "opens over the wall and is no drawer"],
  ];
  const files = sources();
  for (const [file, text, what] of planted) {
    assert.ok(files.has(file) || file === "src/fleet/notes.js", file);
    const got = breaches(new Map(files).set(file, `${files.get(file) ?? ""}\n${text}\n`));
    assert.equal(got.length, 1, `${text}: ${got}`);
    assert.ok(got[0].includes(what), `${text}: ${got}`);
  }
  const headed = files.get(PAGE).replace('<dialog id="work" class="ledger work">', "$&<header>Open work</header>");
  assert.ok(breaches(new Map(files).set(PAGE, headed)).some((b) => b.includes("not an empty dialog")));
});
