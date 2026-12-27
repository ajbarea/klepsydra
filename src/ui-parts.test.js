// The rules of src/AGENTS.md (#1125), held by scripts/ui-parts.mjs: its lists are what the code says, and no button,
// colour or browser's tooltip is made by hand that was not there before. The first test reads the app; the others break each rule on
// purpose, then hold what must stay allowed.
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { code, COUNTS, drift, faults, GUIDE, guideFaults, lists, lowered, MAX_LINES, movesOf, NO_PART, parts, raw, reader, ROOT, sources, TOKEN_FILES, unshared, written } from "../scripts/ui-parts.mjs";

// Only the first two tests may lean on what the app holds today: the others must pass after any part is added, merged
// or renamed, and after any count goes down.
const FILES = sources();
const LIST = parts(FILES).parts;
const GUIDE_TEXT = readFileSync(join(ROOT, GUIDE), "utf8");
const [WALL, CSS, NEW] = ["src/wall.html", TOKEN_FILES[0], "src/fleet/notes.js"];

const amounts = (lines, file) => Object.fromEntries(Object.entries(lines).map(([kind, by]) => [kind, by[file]?.length ?? 0]));
/** What `text` put at the end of `file` adds to that file's counts, as "button 1", and what is wrong with its exceptions. */
function adds(file, text) {
  const was = FILES.get(file) ?? "";
  const [before, after] = [was, `${was}\n${text}\n`].map((t) => raw(new Map([[file, t]])));
  const [a, b] = [amounts(before.lines, file), amounts(after.lines, file)];
  return [...Object.keys(b).filter((k) => b[k] !== a[k]).map((k) => `${k} ${b[k] - a[k]}`), ...after.wrong.filter((w) => !before.wrong.includes(w))];
}

test("the guide says what the code says, and nothing new is made by hand", () => {
  assert.ok(FILES.size > 60 && FILES.has(WALL) && FILES.has("src/index.html"), `${FILES.size} files read`);
  assert.ok(![...FILES.keys()].some((f) => f.startsWith("src/vendor/") || f.includes(".test.")), "neither others' code nor tests");
  assert.ok(LIST.length > 4, "the parts are found");
  assert.deepEqual(faults(), []);
  const excused = Object.entries(NO_PART).flatMap(([file, names]) => Object.keys(names).map((name) => `${file} ${name}`));
  assert.deepEqual(unshared(FILES, LIST, {}).map((w) => w.replace(/: \d+ files share ([\w$]+):.*/, " $1")).sort(), excused.sort(), "each NO_PART entry is still needed");
});

test("the top AGENTS.md sends its reader to the guide", () => {
  assert.match(readFileSync(join(ROOT, "AGENTS.md"), "utf8"), /^- Before you change anything a person sees.*`src\/AGENTS\.md`/m);
});

test("a guide that has drifted is found", () => {
  const wrong = (guide, list = LIST) => guideFaults(guide, list, reader()).join("\n");
  assert.equal(wrong(GUIDE_TEXT), "");
  const [first] = LIST;
  const row = GUIDE_TEXT.split("\n").find((l) => l.startsWith(`| ${first.name} |`));
  assert.match(wrong(GUIDE_TEXT.replace(`${row}\n`, "")), /its parts list is not/, "a part left out");
  assert.match(wrong(GUIDE_TEXT.replace(row, `${row}\n| Table | \`table\` in \`src/fleet/dom.js\` | rows | text |`)), /its parts list is not/, "a part that is not there");
  assert.match(wrong(GUIDE_TEXT, LIST.slice(1)), /its parts list is not/, "a part gone from the code");
  assert.match(wrong(GUIDE_TEXT, LIST.filter((p) => !p.draws)), /its banned list is not/, "nor what makes a button");
  assert.match(wrong(GUIDE_TEXT.replace("<!-- /parts -->", "")), /the parts list has lost a marker: put back/, "a list without its end");
  assert.match(wrong(GUIDE_TEXT.replace("| a color:", "| any color:")), /its banned list is not/);
  assert.match(wrong(`${GUIDE_TEXT}\nSee \`src/fleet/gone.js\`.\n`), /no src\/fleet\/gone\.js/);
  assert.match(wrong(`${GUIDE_TEXT}\nSee \`clockWas\` in \`src/fleet/chips.js\`.\n`), /no clockWas in src\/fleet\/chips\.js/);
  assert.match(wrong(`${GUIDE_TEXT}\nSee \`log\` in \`${GUIDE}\` and \`src/fleet/\`.\n`.replace("`log`", "`shared`")), /^$/, "a name that is there, and a folder");
  const read = (text) => guideFaults(`${GUIDE_TEXT}\nSee \`wireTips\` in \`src/x.js\`.\n`, LIST, (path) => (path === "src/x.js" ? text : reader()(path))).join();
  assert.equal(read("export function wireTips() {}"), "");
  assert.match(read('import { wireTips } from "./tips.js";\nwireTips();'), /wireTips has moved out of src\/x\.js/, "a name that moved to a part");
  const early = GUIDE_TEXT.replace("## Not one part yet\n", `## Not one part yet\n\n| Old | #1 | \`${first.symbol}\` in \`${first.file}\` |`);
  assert.match(wrong(early), new RegExp(`${first.name} is a part now: delete its row`));
  const spare = MAX_LINES - GUIDE_TEXT.trimEnd().split("\n").length;
  assert.equal(wrong(`${GUIDE_TEXT.trimEnd()}${"\nx".repeat(spare)}\n`), "", `${MAX_LINES} lines are allowed`);
  assert.match(wrong(`${GUIDE_TEXT.trimEnd()}${"\nx".repeat(spare + 1)}\n`), /151 lines, 150 at most/);
  assert.equal(written(GUIDE_TEXT.replace(row, "| Old | old |"), LIST), GUIDE_TEXT, "--write puts it right");
});

test("a part that is not one is found", () => {
  const part = "/**\n * Notes.\n * @part Notes: words kept. Not: a list.\n */\nexport function keepNote() {}\n";
  const check = (files) => {
    const { parts: list, wrong } = parts(files);
    return [...wrong, ...unshared(files, list)].join("\n");
  };
  const use = (n) => ["src/fleet/wall.js", "src/fleet/rooms.js"].slice(0, n).reduce((files, f) => files.set(f, `import { keepNote } from "./notes.js";\n${FILES.get(f)}\nkeepNote();\n`), new Map(FILES));
  assert.equal(check(FILES), "");
  assert.match(check(use(0).set(NEW, part)), /keepNote \(Notes\) is no shared part/, "nobody uses it");
  for (const wrapped of ["Notes: words\n * kept. Not: a list.", "Notes: words kept.\n * Not: a list.", "Notes: words kept. Not: a\n * list.", "Notes: words kept. Not: a list.\n * @draws button", "Notes: words kept. Not: a list.\n *\n * It moves rows.", "Notes: words kept. Not: a list. @once one call wires them all"]) {
    const [got] = parts(new Map([[NEW, part.replace("Notes: words kept. Not: a list.", wrapped)]])).parts;
    assert.deepEqual([got.name, got.use, got.not], ["Notes", "words kept", "a list"], wrapped);
  }
  assert.match(check(use(1).set(NEW, part)), /keepNote \(Notes\) is no shared part/, "one place uses it");
  assert.equal(check(use(2).set(NEW, part)), "", "two do");
  const once = (why) => part.replace("a list.", `a list.\n * @once ${why}`);
  assert.equal(check(use(1).set(NEW, once("one call serves every note"))), "", "one call for the whole page");
  assert.match(check(use(1).set(NEW, once("yes"))), /@once needs its reason in words/, "it needs its reason");
  assert.match(check(use(1).set(NEW, part)), /If one call serves every place, say so/);
  assert.match(check(use(0).set(NEW, once("one call serves every note"))), /nothing uses it/);
  assert.match(lists(parts(new Map([[NEW, part.replace("words kept", "a | b")]])).parts).parts, /\| a \\\| b \| a list \|/, "a bar stays inside its cell");
  assert.match(check(use(1).set(NEW, `// notes\n${part}// keepNote() is good\n`)), /is no shared part/, "a comment is no use");
  const twice = use(2).set(NEW, part);
  const other = twice.get("src/fleet/rooms.js");
  assert.match(check(twice.set("src/fleet/rooms.js", other.replace("\nkeepNote();", "\n// keepNote();"))), /is no shared part/, "nor where it is imported");
  assert.equal(check(twice.set("src/fleet/rooms.js", other.replace("{ keepNote }", "{ keepNote as keep }").replace("\nkeepNote();", "\nkeep();"))), "", "under another name");
  assert.equal(check(twice.set("src/fleet/rooms.js", other.replace('import { keepNote } from "./notes.js";', 'const { keepNote: keep } = await import("./notes.js");').replace("\nkeepNote();", "\nkeep();"))), "", "loaded later");
  assert.match(check(use(2).set(NEW, part.replace(" Not: a list.", ""))), /an @part that is not/, "what it is not for");
  assert.match(check(use(2).set(NEW, part.replace("export ", ""))), /an @part that is not/, "over an export");
  assert.match(check(use(2).set(NEW, part.replace("/**\n * Notes.\n * ", "// ").replace("\n */", ""))), /an @part that is not/, "in the export's own comment");
  assert.match(check(use(2).set(NEW, part.replace("Notes: words", `${LIST[0].name}: words`))), new RegExp(`two parts are named ${LIST[0].name}`));
  const draws = "export function keepNote() {\n  return document.createElement(\"p\");\n}\n";
  assert.match(check(use(2).set(NEW, draws)), /notes\.js: 2 files share keepNote: give it an @part/, "a shared module that draws and says nothing");
  assert.equal(check(use(1).set(NEW, draws)), "", "one view's own module");
  assert.equal(check(use(2).set(NEW, "export const keepNote = () => 1;\n")), "", "a module that draws nothing");
  assert.match(check(use(2).set(NEW, `${part.replace("keepNote", "other")}${draws}`)), /2 files share keepNote/, "beside a part in the same file");
});

test("a button or a colour made by hand is found, however it is written", () => {
  const button = [
    [WALL, '<button type="button">Go</button>'], [WALL, '<button\n  type="button">Go</button>'], [WALL, '<input type="submit" value="Go">'], [WALL, '<span role="button" tabindex="0">Go</span>'], ["src/index.html", "<button>Go</button>"],
    [NEW, 'const b = document.createElement("button");'], [NEW, "const b = doc.createElement('button');"], [NEW, "const b = document.createElement(\n  \"button\"\n);"], [NEW, 'const b = make("button", { type: "button" });'], [NEW, 'const b = el(doc, "button", "go");'],
    [NEW, "box.innerHTML = `<button>${name}</button>`;"], [NEW, 'el.setAttribute("role", "button");'], [NEW, 'el.role = "button";'], ["src/fleet/dom.js", 'const b = document.createElement("button");'],
    [NEW, "box.innerHTML = '<b role=\"button\">x</b>';"], [NEW, 'const b = document.createElement(link ? "a" : "button");'], [NEW, 'const b = make(link ? "button" : "a");'], [NEW, 'const b = ui.doc.createElement("button");'],
    [NEW, 'const b = make(link(row) ? "a" : "button");'], [NEW, 'const opens = here ? "button" : null;'], [NEW, 'const tag = row.kind === "x" ? "a" : "button";'], [NEW, 'b.setAttribute("role", on ? "button" : "link");'], [NEW, 'b.setAttribute("role", on ? undefined : "button");'], [NEW, 'make(link ? null : "button");'], [NEW, 'make(tag ?? "button");'], [NEW, 'make(row.type === "link" ? "a" : "button");'],
    [NEW, 'if (a < b) return;\nel.role = "button";'], [NEW, 'for (let i = 0; i < n; i++) { d.setAttribute("role", "button"); }'],
    [WALL, '<button type="button" class="x" aria-label="menuitem">Go</button>'],
  ];
  for (const [file, text] of button) assert.deepEqual(adds(file, text), ["button 1"], text);
  const color = [
    ...["color: #c9a24a", "color: #fff", "color: #fff8", "color: #C9A24AFF", "background: rgb(0 0 0 / 40%)", "color: rgba(0,0,0,.5)", "color: hsl(40 50% 50%)", "color: oklch(0.7 0.1 70)", "color: color(display-p3 1 0 0)", "color: white", "color: tan", "color: hsl(var(--h) 40% 50%)", "color: rgb(none 0 0)", "border: 1px solid Red",
      "color: var(--text, #edeae7)", "background: color-mix(in oklab, var(--text) 40%, black)", "--mine: #c9a24a", "background: url(\"a;b.png\") #123456"].map((d) => [CSS, `.notes { ${d}; }`]),
    [CSS, "@media (width < 600px) { .notes { color: #fff } }"], [CSS, ":root[data-x] .notes { --mine: #fff; }"], [CSS, ":root { color: #fff; }"], ["src/fleet/clock.css", ":root { --mine: #c9a24a; }"],
    [WALL, '<path fill="#c9a24a"/>'], [WALL, '<p style="color: red">x</p>'], [WALL, "<style>.notes { color: #fff }</style>"],
    [NEW, 'el.style.color = "#c9a24a";'], [NEW, "ctx.fillStyle = `rgb(${r} 0 0)`;"], [NEW, 'const ink = "rgba(140,108,52,.55)";'], [NEW, "box.innerHTML = '<path fill=\"#fff\"/>';"], ["src/fleet/palette.js", 'const ink = "#c9a24a";'], [NEW, 'const c = "#000";'], [NEW, 'const c = "#1a2b";'],
    [CSS, ":root { --mine: 1px; .notes { --mine: #fff; } }"],
  ];
  for (const [file, text] of color) assert.match(adds(file, text).join(), /^color \d+$/, `${file}: ${text}`);
});

test("what names no colour and makes no button is let through", () => {
  const fine = [
    [WALL, '<!-- <button>Go</button> #1125 -->'], [WALL, '<button type="button" role="menuitem">Go</button>'], [WALL, '<button type="button" role="menuitemradio">Go</button>'], [WALL, '<button type="button" role="radio">Go</button>'],
    [WALL, '<a href="#add">x</a>'], [WALL, '<use href="#fade"/>'], [WALL, '<path fill="var(--text)" stroke="currentColor"/>'], [WALL, "<p>The red one, #1125</p>"], [WALL, '<input type="range">'],
    [NEW, 'if (e.target.closest("button")) go();'], [NEW, 'const all = root.querySelectorAll("button");'], [NEW, 'el.closest("[role=\'button\']");'], [NEW, "// a <button> in #fff, #1125"], [NEW, "go();  // #1125"], [NEW, "/** `<button>` #1125 */"],
    [NEW, 'const c = "var(--text)";'], [NEW, "const l = oklab(hex);"], [NEW, 'const id = "gray";'], [NEW, "const s = `#${n}`;"],
    [NEW, "go(); /* <button> #fff */"], [NEW, "const c = a + b // #fff"], [NEW, 'const s = "See #1125";'], [NEW, 'const box = $("#feed");'], [NEW, 'root.querySelector("#add");'], [NEW, "this.#feed = 1;"],
    [NEW, 'log.warn("button", id);'], [NEW, 'if (opens === "button") go();'], [NEW, 'b.type = submit ? "submit" : "button";'], [NEW, 'b.type = o.type ?? "button";'], [NEW, 'const o = { type: on ? "button" : "submit" };'], [NEW, 'el.closest?.("#feed");'], [CSS, ".notes { animation: snow 2s; view-transition-name: gold; }"], [NEW, 'const has = names.includes("button");'], [NEW, 'doc.getElementsByTagName("button");'], [NEW, 'const u = "https://x.y/#fade-in";'],
    ...["color: var(--text)", "color: rgb(var(--panel-rgb) / 0.5)", "color: rgb(var(--panel-rgb)  /  var(--a))", "color: rgb(var(--panel-rgb))", "color: oklch(from var(--text) l c h / 50%)", "color: color-mix(in oklab, var(--text) 40%, transparent)", "color: currentColor", "animation: red-alert 1s", "background: url(\"data:image/svg+xml;%23fff\")", "content: \"#fff red\"", "white-space: nowrap", "width: calc(1px * tan(4deg))"].map((d) => [CSS, `.notes { ${d}; }`]),
    [CSS, "/* #fff, #1125 */"], [CSS, "#fade:hover { color: var(--text); }"], [CSS, "a:hover #add { color: var(--text); }"], [CSS, ':root { --mine: #c9a24a; }'], [CSS, ':root[data-scheme="light"] { --mine: #c9a24a; }'], [CSS, "@media print { :root { --mine: #fff } }"], [CSS, ":root { @media print { --mine: #fff; } }"], [CSS, ":root { .notes { top: 0; } --mine: #fff; }"], [CSS, ":root, .served { --mine: #fff; }"], [CSS, ":root:not(.served) { --mine: #fff; }"], [CSS, ":root.served { --mine: #fff; }"],
    [CSS, '@property --mine { syntax: "<color>"; inherits: true; initial-value: #fff; }'],
  ];
  for (const [file, text] of fine) assert.deepEqual(adds(file, text), [], text);
});

test("a browser's own tooltip is found, however it is written, and no other title is", () => {
  const set = [
    [WALL, '<b title="Close">x</b>'], [WALL, '<svg\n  title="Close"></svg>'], ["src/index.html", '<i class="x" title="Close"></i>'],
    [NEW, 'b.title = "Close";'], [NEW, "note.textContent = note.title = words;"], [NEW, 'row.querySelector(".x").title = c.why ?? "";'], [NEW, 'b.setAttribute("title", "Close");'], [NEW, "box.innerHTML = `<i class=\"x\" title=\"${words}\"></i>`;"],
    [NEW, 'const b = make("b", { className: "x", title: words });'], [NEW, 'const b = Object.assign(document.createElement("b"), { textContent: "x", title: words });'], [NEW, 'const b = el("b", null, name, { title: words, "aria-hidden": "true" });'], [NEW, 'const b = node("b", href ? { cls: "x", title: href } : {});'], [NEW, "const b = make(`b`, { id: `${x}`, title: words });"],
    [NEW, 'b["title"] = "Close";'], [NEW, 'b.title ||= "Close";'], [NEW, 'const b = make("b", { title });'], [NEW, 'const b = make("b", { title, id: "x" });'],
    [NEW, 'const b = button({ className: "x", title: words });'], [WALL, '<b title = "Close">x</b>'],
  ];
  for (const [file, text] of set) assert.deepEqual(adds(file, text), ["title 1"], text);
  const fine = [
    [WALL, '<!-- title="x" --><b data-title="x" data-tip="Close">x</b>'], [WALL, "<title>klepsydra</title>"], [NEW, 'document.title = "klepsydra";'], [NEW, 'const p = createSidePanel({ name: "x", title: "Notes" });'], [NEW, 'if (a.title === "x") go();'], [NEW, 'b.removeAttribute("title");'],
    [NEW, 'h.textContent = view.title;'], [NEW, 'setTip(b, view.title);'], [NEW, 'return { hidden: true, title: "" };'], [NEW, 'const h = make("h2", { textContent: view.title });'], [NEW, 'Object.assign(lane, { role: "run", title: j.name });'], [NEW, 'const b = make("details", { key: title, open: true });'], [NEW, 'const { title } = view;'], [NEW, 'h.append(el("b", null, "x"));\nconst v = { title: "x" };'],
  ];
  for (const [file, text] of fine) assert.deepEqual(adds(file, text), [], text);
});

test("an exception covers one line, says why, and has something to cover", () => {
  const [made, why] = ['const b = document.createElement("button");', "opens the replay, which no part does"];
  for (const [file, text] of [
    [NEW, `${made} // raw-ok: ${why}`], [NEW, `// raw-ok: ${why}\n${made}`], [NEW, `/* raw-ok: ${why} */\n${made}`], [WALL, `<!-- raw-ok: ${why} -->\n<button>Go</button>`], [WALL, `<button>Go</button> <!-- raw-ok: ${why} -->`],
    [CSS, `.notes { mask: linear-gradient(#000, transparent); } /* raw-ok: a mask reads only the alpha */`],
  ]) assert.deepEqual(adds(file, text), [], text);
  assert.match(adds(NEW, `${made} // raw-ok:`).join(), /raw-ok needs its reason in words/);
  assert.match(adds(NEW, `${made} // raw-ok: needed`).join(), /raw-ok needs its reason in words/);
  assert.match(adds(NEW, `// raw-ok: ${why}\nconst b = 1;`).join(), /raw-ok excuses nothing here/);
  assert.match(adds(NEW, `// raw-ok: ${why}\n\n${made}`).join(), /button 1.*raw-ok excuses nothing here/, "one line further is not covered");
  assert.match(adds(NEW, `${made} // raw-ok: ${why}\n${made}`).join(), /button 1/, "nor is the line after a covered one");
});

const rows = (n, from = 0) => Array.from({ length: n }, (_, i) => `<button>${from + i}</button>`);
/** A small app: files by path, with `page` as its wall. */
const app = (page, more = {}) => new Map([[WALL, page.join("\n")], ...Object.entries(more)]);
const counted = (files, was = { button: { [WALL]: "9" }, color: {} }, moves = []) => lowered(files, raw(files).lines, was, moves);

test("a count only goes down, and moves only when told", () => {
  const three = app(rows(3));
  const was = counted(three);
  assert.match(was.button[WALL], /^3 [0-9a-f]{8}$/);
  const differs = (files, kind) => drift(raw(files).lines, was)[kind].join();
  assert.equal(differs(three, "more") + differs(three, "fewer"), "");
  assert.match(differs(app(rows(4)), "more"), /wall\.html: buttons made by hand: 4, and 3 allowed.*on lines 1, 2, 3, 4$/);
  assert.match(differs(app(rows(13)), "more"), /shows the new one$/, "a long list of lines helps nobody");
  assert.match(differs(app(rows(2)), "fewer"), /wall\.html: buttons made by hand: 2, and 3 counted/, "a count that is too high would let a new one in");
  assert.match(differs(new Map(), "fewer"), /by hand: 0, and 3 counted/, "a file that is gone keeps no count");
  assert.deepEqual(counted(app(["", ...rows(3)]), was), was, "a line that only moved changes nothing");
  assert.deepEqual(counted(app(rows(3, 5)), was), was, "nor does another button's text");
  // Two branches that each remove a button of their own must conflict in git, not merge into a count that is one too high.
  const [a, b] = [app(rows(2)), app(rows(2, 1))].map((f) => counted(f, was).button[WALL]);
  assert.ok(a.startsWith("2 ") && b.startsWith("2 ") && a !== b, `${a}, ${b}`);

  const [A, B] = ["src/a.js", "src/b.js"];
  const made = (n) => 'make("button");\n'.repeat(n);
  assert.throws(() => counted(app(rows(2), { [A]: made(1) }), was), /a\.js: buttons made by hand: 1, and 0 allowed/, "one less there buys none here");
  assert.match(counted(app(rows(2), { [A]: made(1) }), was, [[WALL, A]]).button[A], /^1 /, "a move");
  assert.throws(() => counted(app(rows(2), { [A]: made(2) }), was, [[WALL, A]]), /a\.js: buttons made by hand: 2, and 1 allowed/, "a move brings no more than it took");
  const two = counted(app(rows(0), { [A]: made(1), [B]: made(2) }), was, [[WALL, A], [WALL, B]]).button;
  assert.deepEqual([two[WALL], Number.parseInt(two[A], 10), Number.parseInt(two[B], 10)], [undefined, 1, 2], "one file split into two");
  assert.throws(() => counted(app(rows(0), { [A]: made(2), [B]: made(2) }), was, [[WALL, A], [WALL, B]]), /b\.js: buttons made by hand: 2, and 1 allowed/, "nor do two moves together");

  const files = app(rows(3), { [A]: "" });
  assert.deepEqual(movesOf(["--write", "--moved", WALL, A, "--moved", WALL, A], files, was), [[WALL, A], [WALL, A]]);
  assert.throws(() => movesOf(["--moved", WALL], files, was), /there is no NEW/);
  assert.throws(() => movesOf(["--moved"], files, was), /OLD has no count/);
  assert.throws(() => movesOf(["--moved", WALL, "src/gone.js"], files, was), /there is no src\/gone\.js/);
  assert.throws(() => movesOf(["--moved", "src/gone.js", A], files, was), /src\/gone\.js has no count\. If --write has run/);
});

test("the command says every fault, writes the lists, lowers a count and never raises one", () => {
  const root = mkdtempSync(join(tmpdir(), "ui-parts-"));
  const put = (f, text) => {
    mkdirSync(dirname(join(root, f)), { recursive: true });
    writeFileSync(join(root, f), text);
  };
  const get = (f) => readFileSync(join(root, f), "utf8");
  const run = (...args) => {
    try {
      execFileSync(process.execPath, [join(root, "scripts/ui-parts.mjs"), ...args], { stdio: "pipe" });
      return "";
    } catch (e) {
      return String(e.stderr);
    }
  };
  try {
    put("scripts/ui-parts.mjs", "");
    cpSync(join(ROOT, "scripts/ui-parts.mjs"), join(root, "scripts/ui-parts.mjs"));
    for (const f of TOKEN_FILES) put(f, ":root { --text: #fff; }\n");
    put("src/fleet/tips.js", "export const setTip = 1;\n"); // the guide's own list names it
    put(WALL, rows(3).join("\n"));
    const part = "/** @part Pin: a thing kept. Not: a note. */\nexport const pin = () => 1;\n";
    put("src/pin.js", part);
    for (const f of ["src/a.js", "src/b.js"]) put(f, 'import { pin } from "./pin.js";\npin();\n');
    put(COUNTS, JSON.stringify({ button: { [WALL]: "3 0" }, color: {} }));
    const blank = { parts: "<!-- parts: -->\n<!-- /parts -->", banned: "<!-- banned: -->\n<!-- /banned -->" };
    put(GUIDE, `# Parts\n\n${blank.parts}\n\n${blank.banned}\n`);
    assert.match(run(), /its parts list is not[\s\S]*its banned list is not/);
    assert.equal(run("--write"), "");
    assert.ok(get(GUIDE).includes(lists(parts(sources(root)).parts).parts) && get(GUIDE).includes("| Pin | `pin` in `src/pin.js` | a thing kept | a note |"));
    const [guide, counts] = [get(GUIDE), get(COUNTS)];

    put(WALL, rows(4).join("\n"));
    assert.match(run("--write"), /The counts stay as they were\. .*by hand: 4, and 3 allowed/);
    assert.equal(get(COUNTS), counts, "never raised");

    put(WALL, rows(2).join("\n"));
    put("src/c.js", "// @part Half\n/** @part Alone: one use. Not: two. */\nexport const alone = 1; // raw-ok: nothing is made here\nconst c = '#fff';\n");
    rmSync(join(root, TOKEN_FILES[1]));
    const all = run();
    for (const fault of [/style\.css is gone: name the file/, /c\.js: an @part that is not/, /alone \(Alone\) is no shared part/, /its parts list is not/, /raw-ok excuses nothing/, /colors made by hand: 1, and 0 allowed/, /by hand: 2, and 3 counted/]) assert.match(all, fault, "every kind of fault is said at once");
    rmSync(join(root, "src/c.js"));
    put(TOKEN_FILES[1], ":root {}\n");
    assert.equal(run("--write"), "");
    assert.match(get(COUNTS), /"2 [0-9a-f]{8}"/);
    assert.equal(get(GUIDE), guide);

    put(WALL, rows(1).join("\n"));
    put("src/c.html", rows(1, 1).join("\n"));
    assert.match(run("--write"), /c\.html: buttons made by hand: 1, and 0 allowed/);
    assert.equal(run("--write", "--moved", WALL, "src/c.html"), "", "moved");
    assert.match(get(COUNTS), /c\.html": "1 [\s\S]*wall\.html": "1 /);

    put(COUNTS, `<<<<<<< HEAD\n${get(COUNTS)}=======\n${counts}>>>>>>> other\n`);
    for (const args of [["--wrte"], ["--moved", WALL, "src/a.js"], ["--write", WALL]]) assert.match(run(...args), /Not a command: /, args.join(" "));
    for (const args of [[], ["--write"]]) assert.match(run(...args), /conflict marks.*Take main's file/, "a conflict says what to do");
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("a script's comments are blanked in place, and its code is kept", () => {
  for (const [js, want] of [
    ["go(); // a\nx", "go();     \nx"], ["/* a\n b */\nx", "    \n     \nx"], ['const u = "https://x.y";', 'const u = "https://x.y";'], ["  // a", "      "], ["go();  // a", "go();      "], ["a = b  // c", "a = b      "],
  ]) assert.equal(code(js), want, js);
  for (const [file, text] of FILES) if (file.endsWith(".js")) assert.equal(code(text).length, text.length, file);
});
