// The rules of src/AGENTS.md (#1125), held by scripts/ui-parts.mjs: its lists are what the code says, and no button
// or colour is made by hand that was not there before. The first test reads the app; the others break each rule on
// purpose, then hold what must stay allowed.
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { cpSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { code, COUNTS, drift, faults, GUIDE, guideFaults, lowered, MAX_LINES, parts, raw, reader, ROOT, sources, unshared, written } from "../scripts/ui-parts.mjs";

const FILES = sources();
const LIST = parts(FILES).parts;
const COUNTED = JSON.parse(readFileSync(join(ROOT, COUNTS), "utf8"));
const GUIDE_TEXT = readFileSync(join(ROOT, GUIDE), "utf8");
const [WALL, CSS, TOAST, NEW] = ["src/wall.html", "src/fleet/wall.css", "src/fleet/dom.js", "src/fleet/notes.js"];

/** What `text` put at the end of `file` adds to that file's counts, and what is wrong with its exceptions. */
function adds(file, text) {
  const { lines, wrong } = raw(new Map([[file, `${FILES.get(file) ?? ""}\n${text}\n`]]), LIST);
  const { more, fewer } = drift(lines, Object.fromEntries(Object.entries(COUNTED).map(([kind, by]) => [kind, { [file]: by[file] ?? 0 }])));
  assert.deepEqual(fewer, [], text);
  return [...more, ...wrong];
}

test("the guide says what the code says, and nothing new is made by hand", () => {
  assert.ok(FILES.size > 60 && FILES.has(WALL) && FILES.has("src/index.html"), `${FILES.size} files read`);
  assert.ok(![...FILES.keys()].some((f) => f.startsWith("src/vendor/") || f.includes(".test.")), "neither others' code nor tests");
  assert.ok(LIST.length >= 14 && LIST.some((p) => p.symbol === "createSidePanel"), "the parts are found");
  assert.deepEqual(faults(), []);
});

test("the top AGENTS.md sends its reader to the guide", () => {
  assert.match(readFileSync(join(ROOT, "AGENTS.md"), "utf8"), /^- Before you change anything a person sees.*`src\/AGENTS\.md`/m);
});

test("a guide that has drifted is found", () => {
  const wrong = (guide, list = LIST) => guideFaults(guide, list, reader()).join("\n");
  assert.equal(wrong(GUIDE_TEXT), "");
  const row = GUIDE_TEXT.split("\n").find((l) => l.startsWith("| Toast |"));
  assert.match(wrong(GUIDE_TEXT.replace(`${row}\n`, "")), /its parts list is not/, "a part left out");
  assert.match(wrong(GUIDE_TEXT.replace(row, `${row}\n| Table | \`table\` in \`src/fleet/dom.js\` | rows | text |`)), /its parts list is not/, "a part that is not there");
  assert.match(wrong(GUIDE_TEXT, LIST.filter((p) => p.name !== "Toast")), /its parts list is not[\s\S]*its banned list is not/, "a part gone from the code");
  assert.match(wrong(GUIDE_TEXT.replace("<!-- /parts -->", "")), /its parts list is not/, "a list without its end");
  assert.match(wrong(GUIDE_TEXT.replace("| a color:", "| any color:")), /its banned list is not/);
  assert.match(wrong(`${GUIDE_TEXT}\nSee \`src/fleet/gone.js\`.\n`), /no src\/fleet\/gone\.js/);
  assert.match(wrong(GUIDE_TEXT.replace("`clockAt` in", "`clockWas` in")), /no clockWas in src\/fleet\/chips\.js/);
  const spare = MAX_LINES - GUIDE_TEXT.trimEnd().split("\n").length;
  assert.equal(wrong(`${GUIDE_TEXT.trimEnd()}${"\nx".repeat(spare)}\n`), "", `${MAX_LINES} lines are allowed`);
  assert.match(wrong(`${GUIDE_TEXT.trimEnd()}${"\nx".repeat(spare + 1)}\n`), /151 lines, 150 at most/);
  assert.equal(written(GUIDE_TEXT.replace(row, "| Toast | old |"), LIST), GUIDE_TEXT, "--write puts it right");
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
  assert.match(check(use(1).set(NEW, part)), /keepNote \(Notes\) is no shared part/, "one place uses it");
  assert.equal(check(use(2).set(NEW, part)), "", "two do");
  assert.match(check(use(1).set(NEW, `// notes\n${part}// keepNote() is good\n`)), /is no shared part/, "a comment is no use");
  const twice = use(2).set(NEW, part);
  const other = twice.get("src/fleet/rooms.js");
  assert.match(check(twice.set("src/fleet/rooms.js", other.replace("\nkeepNote();", "\n// keepNote();"))), /is no shared part/, "nor where it is imported");
  assert.equal(check(twice.set("src/fleet/rooms.js", other.replace("{ keepNote }", "{ keepNote as keep }").replace("\nkeepNote();", "\nkeep();"))), "", "under another name");
  assert.match(check(use(2).set(NEW, part.replace(" Not: a list.", ""))), /an @part that is not/, "what it is not for");
  assert.match(check(use(2).set(NEW, part.replace("export ", ""))), /an @part that is not/, "over an export");
  assert.match(check(use(2).set(NEW, part.replace("/**\n * Notes.\n * ", "// ").replace("\n */", ""))), /an @part that is not/, "in the export's own comment");
  assert.match(check(use(2).set(NEW, part.replace("Notes: words", "Toast: words"))), /two parts are named Toast/);
  const draws = "export function keepNote() {\n  return document.createElement(\"p\");\n}\n";
  assert.match(check(use(2).set(NEW, draws)), /notes\.js: 2 files share it and it draws/, "a shared module that draws and says nothing");
  assert.equal(check(use(1).set(NEW, draws)), "", "one view's own module");
});

test("a button or a colour made by hand is found, however it is written", () => {
  const button = [
    [WALL, '<button type="button">Go</button>'], [WALL, '<button\n  type="button">Go</button>'], [WALL, '<input type="submit" value="Go">'], [WALL, '<span role="button" tabindex="0">Go</span>'], ["src/index.html", "<button>Go</button>"],
    [NEW, 'const b = document.createElement("button");'], [NEW, "const b = doc.createElement('button');"], [NEW, "const b = document.createElement(\n  \"button\"\n);"], [NEW, 'const b = make("button", { type: "button" });'], [NEW, 'const b = el(doc, "button", "go");'],
    [NEW, "box.innerHTML = `<button>${name}</button>`;"], [NEW, 'el.setAttribute("role", "button");'], [NEW, 'el.role = "button";'], ["src/fleet/menu.js", 'const b = document.createElement("button");'],
    [WALL, '<button type="button" class="x" aria-label="menuitem">Go</button>'],
  ];
  for (const [file, text] of button) assert.match(adds(file, text).join(), new RegExp(`^${file}: buttons made by hand`), text);
  assert.match(adds(NEW, "box.innerHTML = '<b role=\"button\">x</b>';").join(), /by hand: 1,/, "one button counts once");
  const color = [
    ...["color: #c9a24a", "color: #fff", "color: #fff8", "color: #C9A24AFF", "background: rgb(0 0 0 / 40%)", "color: rgba(0,0,0,.5)", "color: hsl(40 50% 50%)", "color: oklch(0.7 0.1 70)", "color: color(display-p3 1 0 0)", "color: white", "border: 1px solid Red",
      "color: var(--text, #edeae7)", "background: color-mix(in oklab, var(--text) 40%, black)", "--mine: #c9a24a", "background: url(\"a;b.png\") #123456"].map((d) => [CSS, `.notes { ${d}; }`]),
    [CSS, "@media (width < 600px) { .notes { color: #fff } }"], [CSS, ":root[data-x] .notes { --mine: #fff; }"], [CSS, ":root { color: #fff; }"], ["src/fleet/clock.css", ":root { --mine: #c9a24a; }"],
    [WALL, '<path fill="#c9a24a"/>'], [WALL, '<p style="color: red">x</p>'], [WALL, "<style>.notes { color: #fff }</style>"],
    [NEW, 'el.style.color = "#c9a24a";'], [NEW, "ctx.fillStyle = `rgb(${r} 0 0)`;"], [NEW, 'const ink = "rgba(140,108,52,.55)";'], [NEW, "box.innerHTML = '<path fill=\"#fff\"/>';"], [TOAST, 'el.style.color = "#c9a24a";'],
  ];
  for (const [file, text] of color) assert.match(adds(file, text).join(), new RegExp(`^${file}: colors made by hand`), text);
});

test("what names no colour and makes no button is let through", () => {
  const fine = [
    [WALL, '<!-- <button>Go</button> #1125 -->'], [WALL, '<button type="button" role="menuitem">Go</button>'], [WALL, '<button type="button" role="menuitemradio">Go</button>'], [WALL, '<button type="button" role="radio">Go</button>'],
    [WALL, '<a href="#add">x</a>'], [WALL, '<use href="#fade"/>'], [WALL, '<path fill="var(--text)" stroke="currentColor"/>'], [WALL, "<p>The red one, #1125</p>"], [WALL, '<input type="range">'],
    [NEW, 'if (e.target.closest("button")) go();'], [NEW, 'const all = root.querySelectorAll("button");'], [NEW, 'el.closest("[role=\'button\']");'], [NEW, "// a <button> in #fff, #1125"], [NEW, "go();  // #1125"], [NEW, "/** `<button>` #1125 */"],
    [NEW, 'const c = "var(--text)";'], [NEW, "const l = oklab(hex);"], [NEW, 'const id = "gray";'], [NEW, "const s = `#${n}`;"],
    [TOAST, 'const b = doc.createElement("button");'], ["src/fleet/palette.js", 'const ink = "#c9a24a";'],
    ...["color: var(--text)", "color: rgb(var(--panel-rgb) / 0.5)", "color: oklch(from var(--text) l c h / 50%)", "color: color-mix(in oklab, var(--text) 40%, transparent)", "color: currentColor", "animation: red-alert 1s", "background: url(\"data:image/svg+xml;%23fff\")", "content: \"#fff red\"", "white-space: nowrap", "width: calc(1px * tan(4deg))"].map((d) => [CSS, `.notes { ${d}; }`]),
    [CSS, "/* #fff, #1125 */"], [CSS, "#fade:hover { color: var(--text); }"], [CSS, "a:hover #add { color: var(--text); }"], [CSS, ':root { --mine: #c9a24a; }'], [CSS, ':root[data-scheme="light"] { --mine: #c9a24a; }'], [CSS, "@media print { :root { --mine: #fff } }"],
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
  assert.match(adds(NEW, `// raw-ok: ${why}\n\n${made}`).join(), /buttons made by hand: 1.*raw-ok excuses nothing here/, "one line further is not covered");
  assert.match(adds(NEW, `${made} // raw-ok: ${why}\n${made}`).join(), /buttons made by hand: 1/, "nor is the line after a covered one");
});

test("a count only goes down, and moves only when told", () => {
  const { lines } = raw(FILES, LIST);
  assert.deepEqual(lowered(lines, COUNTED), COUNTED, "nothing changed");
  const [first, ...rest] = lines.button[WALL];
  const less = { ...lines, button: { ...lines.button, [WALL]: rest } };
  assert.match(drift(less, COUNTED).fewer.join(), /src\/wall\.html: buttons made by hand: 53, and 54 counted/, "a count that is too high would let a new one in");
  assert.equal(lowered(less, COUNTED).button[WALL], COUNTED.button[WALL] - 1);
  const swapped = { ...less, button: { ...less.button, [NEW]: [first] } };
  assert.throws(() => lowered(swapped, COUNTED), /notes\.js: buttons made by hand: 1, and 0 allowed/, "one less there buys none here");
  assert.equal(lowered(swapped, COUNTED, [WALL, NEW]).button[NEW], 1, "a move");
  assert.throws(() => lowered({ ...less, button: { ...less.button, [NEW]: [first, first] } }, COUNTED, [WALL, NEW]), /2, and 1 allowed/, "a move brings no more than it took");
  const gone = Object.fromEntries(Object.entries(lines.button).filter(([f]) => f !== WALL));
  assert.match(drift({ ...lines, button: gone }, COUNTED).fewer.join(), /src\/wall\.html: buttons made by hand: 0/, "a file that is gone keeps no count");
});

test("the command writes the lists, lowers a count and never raises one", () => {
  const root = mkdtempSync(join(tmpdir(), "ui-parts-"));
  try {
    for (const f of ["src", "scripts/ui-parts.mjs", COUNTS]) cpSync(join(ROOT, f), join(root, f), { recursive: true, filter: (p) => !/[/\\](faces|fonts|vendor)$/.test(p) });
    const run = (...args) => {
      try {
        execFileSync(process.execPath, [join(root, "scripts/ui-parts.mjs"), ...args], { stdio: "pipe" });
        return { ok: true };
      } catch (e) {
        return { ok: false, said: String(e.stderr) };
      }
    };
    const [page, counts, guide] = [WALL, COUNTS, GUIDE].map((f) => ({ get: () => readFileSync(join(root, f), "utf8"), set: (t) => writeFileSync(join(root, f), t) }));
    assert.deepEqual(run(), { ok: true });
    const before = page.get();
    page.set(`${before}<button>Go</button>\n`);
    const up = run("--write");
    assert.ok(!up.ok && /buttons made by hand: 55, and 54 allowed/.test(up.said), up.said);
    assert.equal(counts.get(), JSON.stringify(COUNTED, null, 1) + "\n", "never raised");
    const script = { get: () => readFileSync(join(root, "src/fleet/split.js"), "utf8"), set: (t) => writeFileSync(join(root, "src/fleet/split.js"), t) };
    const plain = script.get();
    script.set(`${plain}\n// @part Half\n/** @part Alone: one use. Not: two. */\nexport const alone = 1; // raw-ok: nothing is made here\n`);
    page.set(before.replace("<button", "<b"));
    const all = run().said;
    for (const fault of [/split\.js: an @part that is not/, /alone \(Alone\) is no shared part/, /its parts list is not/, /raw-ok excuses nothing/, /by hand: 53, and 54 counted/]) assert.match(all, fault, "every kind of fault is said at once");
    script.set(plain);
    page.set(before.replace(/<button type="button" id="ci-open".*<\/button>/, ""));
    guide.set(GUIDE_TEXT.replace(/\| Toast \|.*\n/, ""));
    assert.ok(!run().ok, "two faults");
    assert.deepEqual(run("--write"), { ok: true });
    assert.equal(JSON.parse(counts.get()).button[WALL], 53);
    assert.equal(guide.get(), GUIDE_TEXT);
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
