// One shell for every side drawer (#1072): sidepanel.js and sidepanel.css alone say how a drawer opens, shuts,
// is headed and how wide it is. The first test reads the app's sources; the second breaks each rule on purpose, in the
// spellings a hand would reach for; the third holds what must stay allowed. A source read cannot know every spelling:
// the browser suite's `every_drawer` looks at what the page then shows.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { code } from "../scripts/ui-parts.mjs";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const SHELL = "src/fleet/sidepanel.js";
const LOOK = "src/fleet/sidepanel.css";
/** The handle that every drawer's edge and the session view share (#1171); src/fleet-grip.test.js holds that there is one. */
const HANDLE = "src/fleet/grip.css";
const PAGE = "src/wall.html";
/** The drawers of the right edge. A new one is named here, and in the browser suite's `every_drawer`. */
const DRAWERS = ["ledger", "needs", "whatsnew", "work"];
/** What else opens over the wall, and is no drawer: the menus under the bar's buttons, a face's picture, the list of keys, a question, the still pool's box over the whole window. */
const OTHERS = ["box", "ci", "end-dialog", "health", "keys-sheet", "portrait"];
/** Files that build a dialog of their own in script: the phone's bottom sheets, the questions Settings asks, and the page in the still pool's box that lies over its shelf. */
const BUILDERS = ["src/fleet/games/scroll.js", "src/fleet/phonetop.js", "src/fleet/settings.js", SHELL];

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

const rules = (css) => [...css.replace(/\/\*[\s\S]*?\*\//g, "").matchAll(/([^{}]+)\{([^{}]*)\}/g)]
  .map(([, selector, body]) => ({ selector: selector.trim(), body: body.split(";").map((d) => d.trim()).filter(Boolean) }));

const LONG = { "inset-block-start": "top", "inset-block-end": "bottom", "inset-inline-start": "left", "inset-inline-end": "right", "block-size": "height", "min-block-size": "min-height", "margin-inline-start": "margin-left" };
/** Whether a rule's box is fixed to the right edge from top to bottom, and leaves room at its left: a side panel's place. */
function edgewise(body) {
  const at = { top: "auto", right: "auto", bottom: "auto", left: "auto" };
  for (const d of body) {
    const [prop, value] = [d.slice(0, d.indexOf(":")).trim(), d.slice(d.indexOf(":") + 1).replace("!important", "").trim()];
    const v = split(value, " ");
    if (prop === "inset") [at.top, at.right = at.top, at.bottom = at.top, at.left = at.right] = [v[0], v[1] ?? v[0], v[2] ?? v[0], v[3] ?? v[1] ?? v[0]];
    else if (prop === "inset-block") [at.top, at.bottom] = [v[0], v[1] ?? v[0]];
    else if (prop === "inset-inline") [at.left, at.right] = [v[0], v[1] ?? v[0]];
    else at[LONG[prop] ?? prop] = value;
  }
  if (at.position !== "fixed" || at["pointer-events"] === "none" || at.right === "auto") return false;
  const tall = (at.top !== "auto" && at.bottom !== "auto") || [at.height, at["min-height"]].some((h) => /\b100(%|[dls]?v(h|b)\b)/.test(h ?? ""));
  return tall && (at.left === "auto" || at["margin-left"] === "auto" || (at.left !== at.right && !/^0(px)?$/.test(at.left)));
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
      const own = (what, ...res) => res.some((re) => re.test(text)) && found.push(`${file}: ${what}`);
      own("builds a part of the shell", /side-(art|close|edge|expand|grip|head|line|panel|room|strip|tab|title|words)\b/);
      own("sets a drawer's width", /setProperty\(\s*["'`]--(panel|dock)-w\b|(col|ew)-resize/, /\.dialog\??\.style\b/, new RegExp(`["'\`#](${DRAWERS.join("|")})["'\`]\\)\\??\\.style\\b`));
      own("places a box over the page by itself", /cssText|\bposition["'`]?\s*[:=,]\s*["'`]?fixed\b/);
      own("keeps a width or text size of its own", new RegExp(`(?<!removeItem\\(["'\`])klepsydra\\.(${DRAWERS.join("|")}|side)\\.(width|text)\\b`));
      if (!BUILDERS.includes(file)) own("builds a dialog", /\b(createElement|make|el)\(\s*(\w+,\s*)?["'`]dialog["'`]|<dialog[\s>]/, /["'`]?role["'`]?\s*[:,=]\s*["'`](alert)?dialog["'`]/);
      own("opens or shuts a drawer's dialog itself", /\.dialog\??\.(show|showModal|close|requestClose)\(/);
      if (!calls) continue;
      own("sizes the dialog itself", /(?<!\.)\b(dialog|drawer)\??\.style\b/);
      own("opens or shuts a dialog itself", /(?<!\.)\b(dialog|drawer)\??\.(show|showModal|close|requestClose)\(/);
      if (!names.includes("needs")) own("shuts itself", /\bpanel\.(close|shut)\(/); // Needs you is a page too, which its last item leaves
      own("has its own × or header", /["'`>]\s*([×✕✖✗]|\\u00d7|&times;)\s*["'`<]|["'`]header["'`]|<header/i, /(aria-?label|title)["'`]?\s*[:=,]\s*["'`](Close|Hide|Dismiss)( (the )?(panel|drawer))?["'`]/i);
      own("puts something of its own in the shell", /\b(dialog|drawer)\.(append|prepend|replaceChildren|insertAdjacent\w+|insertBefore)\(|\bpanel\.(title|line)\.(after|before|append|prepend)\(/);
      own("shuts on a click outside by itself", /\.target === (dialog|drawer)\b|!(\w+\.)?(dialog|drawer)\.contains\(\w+\.target\)/);
      own("hears the dialog's keys itself", /\b(dialog|drawer)\.addEventListener\(\s*["'`](keydown|cancel|close)["'`]/);
    }
    const css = file.endsWith(".css") ? raw : file === PAGE ? [...raw.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map((m) => m[1]).join("\n") : "";
    if (file === LOOK || !css) continue;
    const drawer = `#(${DRAWERS.join("|")})(?![\\w-])|\\[id=["']?(${DRAWERS.join("|")})\\b|\\.(ledger|work)(?![\\w-])`;
    const ours = new RegExp(`\\.side-[\\w-]+|${drawer}|^dialog(?![\\w.#-])`);
    const reaches = (part) => new RegExp(`${drawer}|(^|\\s)dialog(?![\\w.#-])`).test(part) && /[\s>](header|h1|h2)(?![\w-])[^\s>]*$/.test(part);
    for (const { selector, body } of rules(css)) {
      if ((subjects(selector).some((p) => ours.test(p)) || split(selector, ",").some(reaches)) && !body.every((d) => /^(display: none( !important)?|app-region: .*)$/.test(d))) found.push(`${file}: styles the shell: ${selector}`);
      if (edgewise(body)) found.push(`${file}: a side panel of its own: ${selector}`);
      if (body.some((d) => /^--(panel|dock)-w:/.test(d))) found.push(`${file}: sets a drawer's width: ${selector}`);
      if (file !== HANDLE && body.some((d) => /^cursor: (col|ew)-resize/.test(d))) found.push(`${file}: an edge to drag of its own: ${selector}`);
    }
  }
  if (named.sort().join() !== DRAWERS.join()) found.push(`the drawers are ${named.join(", ")}`);
  const over = [...page.matchAll(/<(\w+)([^>]*)>/g)].filter(([, tag, rest]) => tag === "dialog" || /\spopover(=|\s|$)|\srole="(alert)?dialog"/.test(rest))
    .map(([, , rest]) => rest.match(/\bid="([\w-]+)"/)?.[1] ?? rest);
  for (const id of over) if (![...DRAWERS, ...OTHERS].includes(id)) found.push(`${PAGE}: ${id} opens over the wall and is no drawer`);
  for (const [, style] of page.matchAll(/<\w+[^>]*\sstyle="([^"]*)"/g)) if (edgewise(split(style, ";"))) found.push(`${PAGE}: a side panel of its own: ${style}`);
  for (const name of DRAWERS) if (!new RegExp(`<dialog id="${name}"[^>]*></dialog>`).test(page)) found.push(`${PAGE}: ${name} is not an empty dialog for the shell to fill`);
  const edges = [...files].flatMap(([f, text]) => (f === SHELL || !f.endsWith(".js") ? [] : [...code(text).matchAll(/^.*\bcreateEdge\(.*$/gm)].filter(([line]) => !/(^\s*|[({,]\s*)edge = createEdge\(\)/.test(line)).map(() => f))); // that line is a default, for a test's page
  return found.concat(edges.length > 1 ? [`more than one edge: ${edges.join(", ")}`] : []);
}

test("no drawer has a close, a width or a header of its own", () => {
  const files = sources();
  assert.ok(files.has(SHELL) && files.has(LOOK) && files.has(PAGE) && files.size > 60, `${files.size} files read`);
  assert.deepEqual(breaches(files), []);
});

test("a drawer that brings its own is found", () => {
  const [WALL, WORK, NEWS, LEDGER, CSS, NEW] = ["wall.js", "workdrawer.js", "whatsnew.js", "drawer.js", "wall.css", "notes.js"].map((f) => `src/fleet/${f}`);
  const planted = {
    "builds a part of the shell": [[WORK, 'const x = make("button", "side-close");']],
    "sets a drawer's width": [
      [NEWS, 'dialog.style.setProperty("--panel-w", "600px");'], [WALL, 'work.dialog.style.width = "700px";'], [WALL, 'document.getElementById("work").style.width = "700px";'],
      [WORK, 'grip.style.cursor = "ew-resize";'], [CSS, ":root { --panel-w: 600px; }"],
    ],
    "sizes the dialog itself": [[WORK, 'dialog.style.width = "700px";'], [WORK, 'dialog.style.setProperty("width", "700px");'], [LEDGER, "grip.onpointermove = (e) => { dialog.style.inlineSize = `${innerWidth - e.clientX}px`; };"]],
    "an edge to drag of its own": [[CSS, ".work-grip { cursor: col-resize; }"], [CSS, ".work-grip { cursor: ew-resize; position: absolute; left: 0; }"]],
    "keeps a width or text size of its own": [[LEDGER, 'localStorage.setItem("klepsydra.ledger.width", "600");']],
    "opens or shuts a dialog itself": [[LEDGER, "dialog.showModal();"], [NEWS, "shut.addEventListener('click', () => dialog.close());"]],
    "opens or shuts a drawer's dialog itself": [[WALL, "work.dialog.close();"], [WORK, "panel.dialog.showModal();"]],
    "shuts itself": [[WORK, 'x.append(icon("M6 6l12 12M18 6 6 18")); x.addEventListener("click", () => panel.close());'], [WORK, 'if (e.key === "Escape") panel.close();'], [NEWS, "x.onclick = () => panel.shut();"]],
    "has its own × or header": [
      [WORK, 'shut.textContent = "×";'], [WORK, 'shut.textContent = "\\u00d7";'], [WORK, 'shut.ariaLabel = "Close";'], [WORK, 'x.setAttribute("aria-label", "Close panel");'], [WORK, 'make("button", "x", { title: "Hide" });'],
      [NEWS, 'const head = make("header", {});'], [NEWS, 'box.innerHTML = "<header>Mine</header>";'],
    ],
    "puts something of its own in the shell": [[WORK, "dialog.prepend(h);"], [LEDGER, "dialog.append(shut);"], [WORK, "panel.title.after(hide);"]],
    "shuts on a click outside by itself": [[LEDGER, "if (e.target === dialog) shut();"], [WORK, "if (!dialog.contains(e.target)) shut();"]],
    "hears the dialog's keys itself": [[WORK, 'dialog.addEventListener("keydown", (e) => e.key === "Escape" && shut());'], [NEWS, 'dialog.addEventListener("cancel", shut);']],
    "builds a dialog": [
      [WALL, 'const mine = document.createElement("dialog");'], [NEW, 'const d = document.createElement(\n  "dialog"\n);'], [NEW, 'const d = el("dialog", { id: "notes" });'], [NEW, 'box.innerHTML = "<dialog>x</dialog>";'],
      [NEW, 'd.setAttribute("role", "dialog");'],
    ],
    "places a box over the page by itself": [[NEW, 'd.style.cssText = "position:fixed;top:0;right:0;bottom:0;width:400px";'], [NEW, 'Object.assign(d.style, { position: "fixed", top: 0, right: 0, bottom: 0 });']],
    "more than one edge": [[WALL, "const second = createEdge();"], [WALL, "const second =\n  createEdge({ guests: [] });"]],
    "the drawers are": [[NEW, 'createSidePanel({ name: "notes", title: "Notes" });'], [NEW, 'createSidePanel({\n  name: "notes", title: "Notes" });']],
    "a drawer without its name first": [[NEW, 'createSidePanel({ title: "Notes" });'], [NEW, "createSidePanel({ title, name });"]],
    "styles the shell": [
      ["src/fleet/whatsnew.css", "#whatsnew { width: min(520px, 100vw); }"], [CSS, ".ledger { padding: 0 24px; }"], [CSS, "body.wide #work .side-title { font-size: 30px; }"], [CSS, "[id=work] { width: 700px; }"],
      ["src/fleet/rooms.css", "@media (width < 900px) { .own-bar .side-panel:not(.x) { top: 0; } }"], [CSS, "#work header { padding-left: 4px; }"], [CSS, "#work > div > header { padding: 0; }"], [CSS, "#work h2 { font-size: 40px; }"],
      [CSS, "dialog h2 { font-size: 40px; }"], [CSS, "body.wide dialog { width: 700px; }"], [CSS, "#work::backdrop { background: red; }"], [CSS, ":is(#work, #ledger) { width: 700px; }"], [PAGE, "<style>#work { width: 700px }</style>"],
    ],
    "a side panel of its own": [
      ...["inset: 0 0 0 auto", "top: 0; right: 0; bottom: 0", "top: 0; right: 0; height: 100vh", "top: 0; right: 0; height: 100%", "top: 0; right: 0; height: 100dvh", "top: 0; right: 0; min-height: 100vh", "inset-block: 0; inset-inline-end: 0",
        "inset: 0; margin-left: auto", "inset: 0 0 0 40%", "inset: 0; left: calc(100vw - 400px)", "top: var(--bar-foot); right: 0; bottom: 0"].map((at) => [CSS, `.notes { position: fixed; ${at}; width: 400px; }`]),
      [CSS, "@layer x { .notes { position: fixed; inset: 0 0 0 auto; } }"],
      [PAGE, "<style>.notes { position: fixed; inset: 0 0 0 auto }</style>"],
      [PAGE, '<aside style="position: fixed; inset: 0 0 0 auto; width: 400px"></aside>'],
    ],
    "opens over the wall and is no drawer": [[PAGE, '<dialog id="notes"></dialog>'], [PAGE, '<dialog\n  id="notes"></dialog>'], [PAGE, '<aside popover="manual" id="notes"></aside>'], [PAGE, '<div role="dialog" id="notes"></div>']],
  };
  const files = sources();
  for (const [what, list] of Object.entries(planted)) {
    for (const [file, text] of list) {
      assert.ok(files.has(file) || file === NEW, file);
      const got = breaches(new Map(files).set(file, `${files.get(file) ?? ""}\n${text}\n`));
      assert.ok(got.some((g) => g.includes(what)), `${text}: ${what}, not ${got.join("; ") || "nothing"}`);
    }
  }
  const headed = files.get(PAGE).replace('<dialog id="work" class="ledger work">', "$&<header>Open work</header>");
  assert.ok(breaches(new Map(files).set(PAGE, headed)).some((b) => b.includes("not an empty dialog")));
});

test("what a drawer may hold, and what the rest of the app does, is no breach", () => {
  const files = sources();
  const fine = [
    ["wall.css", "#work .work-row { color: red; }"], ["wall.css", ".wall:has(#work[open]) .card { color: red; }"], ["wall.css", "#ledger-tab { color: red; }"], ["wall.css", "dialog.portrait-x { padding: 0; }"],
    ["wall.css", ".curtain { position: fixed; top: 0; right: 0; bottom: 0; pointer-events: none; }"], ["wall.css", ".veil { position: fixed; inset: 0; }"], ["wall.css", ".veil { position: fixed; inset: 8px; }"],
    ["wall.css", ".toasts { position: fixed; right: 0; bottom: 20px; }"], ["wall.css", ".foot { position: fixed; inset: auto 0 0; height: 40px; }"],
    ["workdrawer.js", "// the × in the header shuts it"], ["workdrawer.js", "const label = `3 × 4`;"], ["workdrawer.js", 'filter.addEventListener("keydown", (e) => { if (e.key === "Escape") filter.value = ""; });'],
    ["workdrawer.js", 'row.textContent = "Close";'], ["whatsnew.js", 'const says = pr.state === "closed" ? "Close" : "";'],
    ["wall.js", 'button.setAttribute("aria-haspopup", "dialog");'], ["wall.js", 'el.closest("dialog, [popover]");'], ["wall.js", 'const kinds = ["menu", "dialog"];'],
    ["wall.js", 'getComputedStyle(d).getPropertyValue("--dock-w");'], ["wall.js", 'localStorage.removeItem("klepsydra.ledger.width");'],
    ["notes.js", "export function notes(dialog, edge = createEdge()) {}"],
  ];
  for (const [name, text] of fine) {
    const file = `src/fleet/${name}`;
    assert.deepEqual(breaches(new Map(files).set(file, `${files.get(file) ?? ""}\n${text}\n`)), [], text);
  }
});
