import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { apply, createTurns, readRow, valueWords, viewOf } from "./fleet/settings.js";
import { START, WORKERS, speaks, stageState } from "./fleet/stage.js";
import { NEEDS_LAYOUTS, ROWS, SECTIONS, VOICE_MODES, accountRow, changed, engineRow, filterRows } from "./settings/registry.js";

const read = (path) => readFileSync(new URL(`../${path}`, import.meta.url), "utf8");
const row = (id) => ROWS.find((r) => r.id === id);

/** An invoke that records each call and answers from `answers` by command. */
function recorder(answers = {}) {
  const calls = [];
  const invoke = async (cmd, args) => {
    calls.push([cmd, args]);
    if (!(cmd in answers)) throw new Error(`unexpected command ${cmd}`);
    const a = answers[cmd];
    return typeof a === "function" ? a(args) : a;
  };
  return { calls, invoke };
}

test("every row has a known section, a unique id, words, and either its own commands or a binding", () => {
  const sections = new Set(SECTIONS.map((s) => s.id));
  const ids = new Set();
  for (const r of ROWS) {
    assert.ok(!ids.has(r.id), `duplicate row ${r.id}`);
    ids.add(r.id);
    assert.ok(sections.has(r.section), `${r.id}: unknown section ${r.section}`);
    assert.ok(r.label && r.description, `${r.id}: label and description`);
    if (r.bind) {
      // A bound row has nothing of its own to drift from the wall's control.
      assert.equal(r.read, undefined, `${r.id} is bound, so it reads nothing itself`);
      assert.equal(r.write, undefined, `${r.id} is bound, so it writes nothing itself`);
    } else {
      assert.equal(typeof r.write, "function", `${r.id}: write`);
      assert.equal(typeof r.read, "function", `${r.id}: read`);
    }
  }
  // Accounts' rows come from the readings (accountRow).
  for (const s of SECTIONS) assert.equal(ROWS.some((r) => r.section === s.id), s.id !== "accounts", `section ${s.id} has rows`);
  for (const s of SECTIONS) assert.match(s.why, /\b(you|your|agents?)\b.*\.$/i, `${s.id} says what it does for you or the agents`);
});

test("search finds a section by everyday words, whole words from their start (#970)", () => {
  const of = (id) => ROWS.filter((r) => r.section === id).map((r) => r.id);
  const table = {
    audio: of("voices"), sound: of("voices"), mute: of("voices"), notification: of("voices"), alert: of("voices"),
    display: of("appearance"), avatar: of("characters"), art: of("characters"), limits: of("meter"),
    startup: ["autostart"], boot: ["autostart"], theme: ["palette"], color: ["palette"], animation: ["character_motion"],
    sounds: of("voices"), notifications: of("voices"), colours: ["palette"], themes: ["palette"],
    paper: ["palette"], forest: ["palette"],
    volume: [], "%": [],
  };
  for (const [query, ids] of Object.entries(table)) assert.deepEqual(filterRows(ROWS, query).map((r) => r.id), ids, query);
  assert.ok(SECTIONS.every((s) => s.words.trim()), "every section has a word of its own");
});

test("a match in a name ranks before one in a description", () => {
  const voice = filterRows(ROWS, "voice").map((r) => r.id);
  assert.deepEqual([voice[0], voice.at(-1)], ["voices_mode", "character_theme"]);
  assert.equal(filterRows(ROWS, "compact")[0].id, "compact");
});

test("search matches the label shown now and the description, ignoring case", () => {
  assert.equal(filterRows(ROWS, "").length, ROWS.length);
  assert.equal(filterRows(ROWS, "   ").length, ROWS.length);
  assert.equal(filterRows(ROWS, null).length, ROWS.length);
  assert.deepEqual(filterRows(ROWS, "PING").map((r) => r.id), ["ping"]);
  assert.deepEqual(filterRows(ROWS, "tailscale").map((r) => r.id), ["phone_wall"]);
  assert.deepEqual(filterRows(ROWS, "keryx").map((r) => r.id), ["voices_mode"]);
  assert.deepEqual(filterRows(ROWS, "amber door").map((r) => r.id), ["needs_layout"], "a choice's own name finds its row");
  assert.deepEqual(filterRows(ROWS, "meter compact").map((r) => r.id), ["compact"], "every word counts, the section's title too");
  assert.deepEqual(filterRows(ROWS, "nothing like this").length, 0);
  // The app names the autostart row for its system; search finds it by that name.
  assert.deepEqual(filterRows(ROWS, "windows").map((r) => r.id), []);
  assert.deepEqual(filterRows(ROWS, "windows", new Map([["autostart", "Start with Windows"]])).map((r) => r.id), ["autostart"]);
});

// What each row sends, and what the app answers: always something other than
// what was asked, so a row that shows its ask instead of the answer fails.
const CASES = [
  { id: "compact", ask: true, cmd: "set_layout_mode", args: { compact: true }, answer: false, shown: { value: false } },
  { id: "ping", ask: true, cmd: "set_ping", args: { on: true }, answer: false, shown: { value: false } },
  { id: "phone_wall", ask: false, cmd: "set_phone_wall", args: { on: false }, answer: { on: true, running: false, why: "Not running: busy." }, shown: { value: true, running: false, note: "Not running: busy." } },
  {
    id: "autostart",
    ask: true,
    cmd: "set_autostart",
    args: { enabled: true },
    answer: { on: false, held: true, label: "Start with Windows" },
    shown: { value: false, label: "Start with Windows", disabled: true, note: "Held as it is: KLEPSYDRA_NO_AUTOSTART is set." },
  },
  {
    id: "voices_mode",
    ask: "everyone",
    cmd: "set_voices_mode",
    args: { mode: "everyone" },
    answer: { tick: "heph", says: "Not saved: the mode is still Orchestrator only." },
    shown: { value: "heph", note: "Not saved: the mode is still Orchestrator only." },
  },
  { id: "queue_file", cmd: "choose_queue_file", args: undefined, answer: { queue: "C:\\q.md", needs: "C:\\n.md" }, shown: { value: "C:\\q.md", note: "" } },
  {
    id: "needs_file",
    cmd: "choose_needs_file",
    args: undefined,
    answer: { queue: "C:\\q.md", needs: "", needsError: "the Needs you file cannot be the queue file" },
    shown: { value: "", note: "the Needs you file cannot be the queue file" },
  },
  { id: "launch_folder", ask: "~/x/", cmd: "set_launch_folder", args: { folder: "~/x/" }, answer: "~/x", shown: { value: "~/x" } },
];

test("each row the app answers sends its command once and shows the answer, not the ask", async () => {
  const own = ROWS.filter((r) => !r.bind).map((r) => r.id);
  assert.deepEqual(CASES.map((c) => c.id).sort(), own.sort(), "every row with its own commands has a case");
  for (const c of CASES) {
    const { calls, invoke } = recorder({ [c.cmd]: c.answer });
    const shown = await apply(row(c.id), invoke, c.ask);
    assert.deepEqual(calls, [[c.cmd, c.args]], `${c.id} sends ${c.cmd}`);
    assert.deepEqual(shown, c.shown, `${c.id} shows what ${c.cmd} answered`);
  }
});

test("a refused command rejects, so the page keeps what it showed and says why", async () => {
  const { invoke } = recorder({ set_ping: () => Promise.reject("Ping plays on Windows only.") });
  await assert.rejects(apply(row("ping"), invoke, true), /Windows only/);
});

test("each row reads its state from the app's answer", async () => {
  const answers = {
    get_layout: true,
    get_ping: true,
    get_phone_wall: { on: true, running: true, why: null },
    get_autostart: { on: true, held: false, label: "Start at login" },
    get_voices_mode: { tick: null, says: "keryx now: on for 1 other session only" },
    get_fleet_files: { queue: "/q.md", needs: "/n.md" },
    get_launch_folder: "~/code",
  };
  const { invoke } = recorder(answers);
  const got = {};
  for (const r of ROWS.filter((x) => x.read)) got[r.id] = await readRow(r, invoke);
  assert.deepEqual(got, {
    compact: { value: true },
    ping: { value: true },
    phone_wall: { value: true, running: true, note: "" },
    autostart: { value: true, label: "Start at login", disabled: false, note: "" },
    voices_mode: { value: null, note: "keryx now: on for 1 other session only" },
    queue_file: { value: "/q.md", note: "" },
    needs_file: { value: "/n.md", note: "" },
    launch_folder: { value: "~/code" },
  });
  const { invoke: refuses } = recorder({ get_ping: () => Promise.reject("Ping plays on Windows only.") });
  await assert.rejects(readRow(row("ping"), refuses), /Windows only/, "a read the app refuses hides the row");
});

test("a bound row goes through the wall's function and shows the wall's state after it", async () => {
  const { calls, invoke } = recorder({});
  for (const r of ROWS.filter((x) => x.bind)) {
    const seen = [];
    let state = "before";
    const bindings = {
      [r.bind]: {
        view: () => ({ value: state }),
        write: async (v) => {
          seen.push(v);
          state = "the wall's own";
        },
      },
    };
    assert.deepEqual(await readRow(r, invoke, bindings), { value: "before" });
    const shown = await apply(r, invoke, "asked", bindings);
    assert.deepEqual(seen, ["asked"], `${r.id} calls its binding once`);
    assert.deepEqual(shown, { value: "the wall's own" }, `${r.id} shows the wall's state`);
  }
  assert.deepEqual(calls, [], "a bound row sends no command of its own");
  await assert.rejects(readRow(row("card_density"), invoke, {}), /no density control/);
});

test("every command a row sends is registered with the app", async () => {
  const sent = new Set();
  const invoke = async (cmd) => {
    sent.add(cmd);
    return null;
  };
  for (const r of ROWS.filter((x) => !x.bind)) {
    await r.write(invoke, true);
    if (r.read) await r.read(invoke);
  }
  const registered = new Set(handlers().map((h) => h.split("::").pop()));
  for (const cmd of sent) assert.ok(registered.has(cmd), `${cmd} is in generate_handler!`);
});

/** The commands main.rs registers, as written there (`module::name` or `name`). */
function handlers() {
  const list = read("src-tauri/src/main.rs").match(/tauri::generate_handler!\[([\s\S]*?)\]/)[1];
  return list.split(",").map((s) => s.trim()).filter(Boolean);
}

/**
 * Rust source with comments removed and string and char contents blanked, so neither a
 * comment nor a string can hide or fake an attribute or its brackets.
 */
function rustCode(src) {
  let out = "";
  let i = 0;
  while (i < src.length) {
    const c = src[i];
    const next = src[i + 1];
    if (c === "/" && next === "/") {
      while (i < src.length && src[i] !== "\n") i++;
    } else if (c === "/" && next === "*") {
      let depth = 0;
      do {
        if (src.startsWith("/*", i)) (depth++, (i += 2));
        else if (src.startsWith("*/", i)) (depth--, (i += 2));
        else i++;
      } while (depth > 0 && i < src.length);
      out += " ";
    } else if (/^[bc]?r#*"/.test(src.slice(i, i + 260)) && !/\w/.test(src[i - 1] ?? "")) {
      const start = src.indexOf("r", i) + 1; // raw, byte raw (br) or C raw (cr)
      const hashes = src.slice(start).match(/^#*/)[0];
      const close = src.indexOf(`"${hashes}`, start + hashes.length + 1);
      out += '""';
      i = close < 0 ? src.length : close + 1 + hashes.length;
    } else if (c === '"') {
      i++;
      while (i < src.length && src[i] !== '"') i += src[i] === "\\" ? 2 : 1;
      out += '""';
      i++;
    } else if (c === "'" && (next === "\\" || src[i + 2] === "'")) {
      const close = src.indexOf("'", next === "\\" ? i + 3 : i + 2);
      out += "' '";
      i = close < 0 ? src.length : close + 1;
    } else {
      out += c;
      i++;
    }
  }
  return out;
}

/** The outer attributes (`#[...]`, nearest last) written right before index `at` of `code` (from rustCode). */
function attrsBefore(code, at) {
  const attrs = [];
  let s = code.slice(0, at).trimEnd();
  while (s.endsWith("]")) {
    let depth = 0;
    let j = s.length - 1;
    for (; j >= 0; j--) {
      if (s[j] === "]") depth++;
      else if (s[j] === "[" && --depth === 0) break;
    }
    if (j < 1 || s[j - 1] !== "#") break;
    attrs.unshift(s.slice(j - 1));
    s = s.slice(0, j - 1).trimEnd();
  }
  return attrs;
}

/** Whether an attribute can switch its item off on some system: cfg, or cfg_attr naming a cfg. */
const gates = (attr) => /\bcfg\s*\(/.test(attr);

/** The inner attributes (`#![...]`) that open `code` (from rustCode) and apply to the whole file. */
function innerAttrs(code) {
  const attrs = [];
  let s = code.trimStart();
  while (s.startsWith("#![")) {
    let depth = 0;
    let j = 2;
    for (; j < s.length; j++) {
      if (s[j] === "[") depth++;
      else if (s[j] === "]" && --depth === 0) break;
    }
    attrs.push(s.slice(0, j + 1));
    s = s.slice(j + 1).trimStart();
  }
  return attrs;
}

/** How many blocks are open at index `at` of `code` (from rustCode). */
const depthAt = (code, at) => [...code.slice(0, at)].reduce((d, ch) => d + (ch === "{") - (ch === "}"), 0);

/**
 * Why `fn name` in `src` is not a command every system builds, or null: its attributes must
 * hold #[tauri::command] and none may gate it.
 */
function commandProblem(src, name) {
  const code = rustCode(src);
  const m = new RegExp(`(?<!\\w)(?:pub(?:\\s*\\([^)]*\\))?\\s+)?(?:async\\s+)?fn\\s+${name}\\b`).exec(code);
  if (!m) return `no fn ${name}`;
  if (innerAttrs(code).some(gates)) return `fn ${name} is cfg-gated (its file is)`;
  if (depthAt(code, m.index) !== 0) return `fn ${name} is inside a block, which may be gated`;
  const attrs = attrsBefore(code, m.index);
  if (!attrs.some((a) => /^#\[\s*tauri\s*::\s*command\s*[\]\(]/.test(a))) return `fn ${name} is not a #[tauri::command]`;
  if (attrs.some(gates)) return `fn ${name} is cfg-gated`;
  return null;
}

/** The modules main.rs declares under a cfg, which some systems never build. */
function gatedModules(main) {
  const code = rustCode(main);
  return [...code.matchAll(/(?<!\w)(?:pub(?:\s*\([^)]*\))?\s+)?mod\s+(\w+)\s*;/g)]
    .filter((m) => attrsBefore(code, m.index).some(gates))
    .map((m) => m[1]);
}

test("the command check catches a missing, unmarked or gated fn, whatever sits between, and a gated module", () => {
  const ok = "/// Says hi.\n#[tauri::command]\npub async fn hi() {}\n";
  assert.equal(commandProblem(ok, "hi"), null);
  assert.equal(commandProblem("#[tauri::command]\n#[allow(unused)]\nfn hi() {}\n", "hi"), null);
  assert.equal(commandProblem('#[doc = "cfg(x) [y]"]\n#[tauri::command(rename_all = "snake_case")]\npub(crate) fn hi() {}\n', "hi"), null);
  assert.match(commandProblem(ok, "bye"), /no fn bye/);
  assert.match(commandProblem("/// Says hi.\npub fn hi() {}\n", "hi"), /not a #\[tauri::command\]/);
  assert.match(commandProblem("// #[tauri::command]\nfn hi() {}\n", "hi"), /not a #\[tauri::command\]/);
  assert.match(commandProblem('#[tauri::command]\nfn x() {}\nconst S: &str = "fn hi";\nfn hi() {}\n', "hi"), /not a #\[tauri::command\]/);
  for (const gated of [
    "#[cfg(windows)]\n#[tauri::command]\nfn hi() {}\n",
    "#[tauri::command]\n#[cfg(windows)]\nfn hi() {}\n",
    "#[cfg(windows)]\n/// Says hi.\n#[tauri::command]\nfn hi() {}\n",
    "#[cfg(windows)]\n// a note\n#[tauri::command]\nfn hi() {}\n",
    "#[cfg(windows)]\n/* a note */\n/** Says hi. */\n#[tauri::command]\nfn hi() {}\n",
    '#[cfg(windows)]\n#[doc = "see [x]"]\n#[tauri::command]\nfn hi() {}\n',
    "#[cfg_attr(not(windows), cfg(any()))]\n#[tauri::command]\nfn hi() {}\n",
    "#[cfg(any(\n    windows,\n    target_os = \"macos\",\n))]\n#[tauri::command]\npub async fn hi() {}\n",
    "//! A Windows-only module.\n#![cfg(windows)]\n#![allow(x)]\n#[tauri::command]\nfn hi() {}\n",
  ])
    assert.match(commandProblem(gated, "hi"), /cfg-gated/, gated);
  assert.match(commandProblem("#[cfg(windows)]\nmod win32 {\n    #[tauri::command]\n    pub fn hi() {}\n}\n", "hi"), /inside a block/);
  // Raw strings with a b or c prefix and an escaped quote char are strings, not code.
  for (const lit of ['br"C:\\"', 'cr#"a"b"#', "'\\''", "['\\'','\"']"])
    assert.equal(commandProblem(`const S: () = ${lit};\n#[tauri::command]\nfn hi() {}\n`, "hi"), null, lit);
  const main = 'mod a;\n#[cfg(windows)]\nmod ping;\n#[cfg(test)] pub mod t;\n#[cfg(windows)]\n/// Docs.\n#[allow(x)]\nmod w;\n#[doc = "cfg(x)"]\nmod d;\n';
  assert.deepEqual(gatedModules(main), ["ping", "t", "w"]);
});

test("every command main.rs registers is a #[tauri::command] fn that every system builds", () => {
  // A handler naming a deleted fn breaks the app's build, which this WSL cannot run.
  const gated = gatedModules(read("src-tauri/src/main.rs"));
  for (const h of handlers()) {
    const parts = h.split("::");
    const name = parts.pop();
    assert.ok(!parts.length || !gated.includes(parts[0]), `${h}: mod ${parts[0]} is cfg-gated`);
    const file = parts.length ? `src-tauri/src/${parts.join("/")}.rs` : "src-tauri/src/main.rs";
    assert.equal(commandProblem(read(file), name), null, `${h} in ${file}`);
  }
});

test("each bound row's binding is the wall's own function, and the wall tells the page of a change made elsewhere", () => {
  const wall = read("src/fleet/wall.js");
  const bindings = wall.match(/bindings: \{([\s\S]*?)\n {2}\},\n {2}preview/)[1];
  for (const { bind } of ROWS.filter((r) => r.bind)) assert.match(bindings, new RegExp(`\\n {4}${bind}: \\{`), `the wall binds ${bind}`);
  assert.match(bindings, /density: \{ view: \(\) => \(\{ value: choice, labels: \{ auto: autoWords\(choice, measured\) \} \}\), write: pickDensity \}/);
  assert.match(bindings, /layout: \{ view: \(\) => \(\{ value: rooms\.layout \}\), write: rooms\.pickLayout \}/);
  assert.match(bindings, /write: chooseTheme,\s*latest: true,\s*flush: \(\) => \{\s*flushTheme\(\);\s*return themeKept;\s*\},/);
  assert.match(wall, /function chooseTheme\(id\) \{[\s\S]*?saving = setTimeout\(saveTheme, THEME_SAVE_MS\);/);
  assert.match(bindings, /newSession: \{ view: inApp\(nsView\), write: \(id\) => setDefault\(id \|\| null\) \}/);
  assert.match(wall, /async function setDefault\(id\) \{[\s\S]*?ns\.prefs = \{ \.\.\.ns\.prefs, default: id \};/);
  assert.match(wall, /function paintNewSession\(\) \{[\s\S]*?\n {2}settingsController\?\.syncEngines\(\);\n\}/, "the wall tells Sessions' rows of what the + list shows");
  for (const id of ["card_density", "streams_density", "needs_layout", "character_theme", "meter_shown", "character_motion"]) {
    assert.match(wall, new RegExp(`settingsController\\?\\.sync\\("${id}"\\)`), `the wall syncs ${id}`);
  }
});

test("every setting has one home: the old controls and menu items are gone", () => {
  const html = read("src/wall.html");
  for (const gone of ['id="theme"', 'name="density"', 'id="needs-layout"', 'id="gauge-opacity"', 'details class="gear"', "eng-default", "eng-reset", 'id="gear-settings-open"', "density-note", "opacity-note"]) {
    assert.ok(!html.includes(gone), `${gone} left the wall`);
  }
  assert.match(html, /<button type="button" id="settings-open" class="gear" aria-label="Settings"/, "the gear opens the page");
  // The tray keeps actions; it holds no setting but the two windows' own Show and Hide (tray.rs tests its entries).
  const tray = read("src-tauri/src/tray.rs").split("#[cfg(test)]")[0];
  assert.doesNotMatch(tray, /CheckMenuItem|Compact|Voices|Characters|Ping|Phone wall|Start with|Choose/, "no setting is left in the tray");
  assert.doesNotMatch(read("src-tauri/src/main.rs"), /CheckMenuItem|fn build_tray_menu/);
});

test("a reset drops what the wall's page keeps in the browser, once a window", () => {
  const script = read("src-tauri/fleet/src/start.rs").match(/RESET_PAGES: &str = r#"([\s\S]+?)"#;/)[1];
  // As a browser's storage: the values are its own properties.
  const storage = (held) =>
    Object.assign(Object.create({
      getItem(k) { return Object.hasOwn(this, k) ? this[k] : null; },
      setItem(k, v) { this[k] = v; },
      removeItem(k) { delete this[k]; },
    }), held);
  const run = new Function("localStorage", "sessionStorage", script);
  const session = storage({});
  const local = storage({ "klepsydra.ledger.width": "800", "klepsydra.queue.text": "1.2", "klepsydra.debug": "1", other: "x" });
  run(local, session);
  assert.deepEqual({ ...local }, { "klepsydra.debug": "1", other: "x" }, "the debug switch, set by hand, stays");
  local.setItem("klepsydra.ledger.width", "600");
  run(local, session);
  assert.equal(local.getItem("klepsydra.ledger.width"), "600", "a reload keeps what was chosen since");
});

test("the tray's repairs call what they name", () => {
  const tray = read("src-tauri/src/tray.rs").split("#[cfg(test)]\nmod ")[0];
  for (const arm of ["Reload => reload(app)", "Gpu(on) => crate::early::set_gpu(app, on)", "AskReset => ask_reset(app)", "ResetApp => crate::early::reset_and_restart(app)"]) {
    assert.ok(tray.includes(`Action::${arm},`), arm);
  }
  assert.equal(tray.match(/reset_and_restart/g).length, 1, "the reset is reached one way");
  assert.match(tray, /\.show\(move \|yes\| \{\s+if let Some\(what\) = answered\(yes\) \{\s+act\(&handle, what\);/);
  assert.equal(tray.match(/answered\(/g).length, 2, "defined, and asked by the question alone");
});

// What a start decides is tested in the crate (start.rs). Here: the app hands it what
// it asks for, and does what it answers.
test("the app gives a start its facts before any window, and does what it settles", () => {
  const code = (f) => read(`src-tauri/src/${f}.rs`).split(/#\[cfg\((?:all\()?test/)[0].replace(/\s*\/\/.*/g, "").replace(/\s+/g, " ");
  const [early, main, fleet, tray] = ["early", "main", "fleet", "tray"].map(code);
  const has = (text, ...parts) => { for (const p of parts) assert.ok(text.includes(p), p); };
  const inMain = main.slice(main.indexOf("fn main() {"));
  assert.match(inMain.match(/\.plugin\(.{40}/)[0], /^\.plugin\(early::plugin\(\)\)/, "the first plugin but one_copy's (guards.test.js)");
  has(main, "early::report(app.handle());", ".with_filename(start::places_file( own_dir().as_deref(), tauri_plugin_window_state::DEFAULT_FILENAME, ))", "fn second_copy() -> bool { own_dir().is_some() && autostart_held() }");
  has(early,
    "let at = start::At { dir: crate::klepsydra_dir(app), own: crate::own_dir(), config: app.path().app_config_dir().ok(), places: tauri_plugin_window_state::DEFAULT_FILENAME, old: crate::legacy_dir(app), second: crate::second_copy(), webview2: cfg!(windows), keys: &APP_KEYS, };",
    "start::begin(&at, var, |pid| ended(pid, BROWSER_WAIT_MS)); for (name, value) in &start.env { set_or_remove(name, value.as_deref()); } app.manage(start);",
    "Some(v) => std::env::set_var(name, v), None => std::env::remove_var(name),",
    'for (level, event, text) in &start.says { log::log!(*level, event = *event; "{text}"); } if start.tell_voices { crate::launch::apply_voices(); }',
    "app.try_state::<Start>().and_then(|s| s.gpu)",
    "if crate::write_pref(app, start::GPU_KEY, Value::Bool(on)) {",
    "Ok(()) => std::env::set_var(start::BROWSER_ENV, pid.to_string()),");
  assert.match(early, /match start::ask_reset\(&dir\) \{ Ok\(\(\)\) => \{ log::info!\([^)]*\); restart\(app\);/);
  assert.equal(early.match(/request_restart\(\)/g).length, 1, "every restart leaves the browser's id");
  assert.equal(early.match(/ restart\(app\);/g).length, 2, "the switch and the reset restart that way");
  has(fleet, "start::make_wall(dir.as_deref(), |script| match script { Some(s) => made.initialization_script(s).build(), None => made.build(), })");
  has(tray, "gpu: crate::early::gpu(app),", "match window.reload() {");
});

test("a reset clears every key the app saves, and only those", () => {
  const dir = (d) => readdirSync(new URL(`../${d}/`, import.meta.url)).filter((f) => f.endsWith(".rs")).map((f) => `${d}/${f}`);
  const files = [...dir("src-tauri/src"), ...dir("src-tauri/fleet/src")];
  const code = Object.fromEntries(files.map((f) => [f, read(f).split("#[cfg(test)]\nmod ")[0]]));
  const all = Object.values(code).join("\n");
  // A key's text: a literal, or the constant it names, in the module it names or the file itself.
  const text = (key, file) => {
    if (key.startsWith('"')) return [JSON.parse(key)];
    const parts = key.split("::");
    const name = parts.at(-1);
    const from = parts.length > 1 ? [`src-tauri/src/${parts.at(-2)}.rs`, `src-tauri/fleet/src/${parts.at(-2)}.rs`] : [file];
    const crate = key.startsWith("klepsydra_fleet::") ? from.slice(1) : from;
    const found = crate.map((f) => code[f]?.match(new RegExp(`const ${name}: &str = "([^"]+)"`))?.[1]).find(Boolean);
    assert.ok(found, `${key} in ${file} names a key`);
    return [found];
  };
  const list = code["src-tauri/src/early.rs"].match(/const APP_KEYS: \[&str; \d+\] = \[([^\]]+)\]/)[1];
  const cleared = list.split(",").map((k) => k.trim()).filter(Boolean).flatMap((k) => text(k, "src-tauri/src/early.rs"));
  // The one whose key is worked out from an argument.
  const worked = { "zoom_key(layout.as_deref())": ["zoom", "zoom_compact"] };
  // Written by older builds, and still read: a reset must clear them, or their widths come back.
  const old = [...code["src-tauri/src/fleet.rs"].match(/const OLD_DRAWER_KEYS: [^=]*= \[([^\]]+)\]/)[1].matchAll(/"(\w+)"/g)].map((m) => m[1]);
  assert.equal(old.length, 3, "the width each drawer kept before they shared one");
  const saved = files.flatMap((f) =>
    [...code[f].matchAll(/(?<!fn )\b(?:(?:write|change)_pref\(\s*&?(?:app|window\.app_handle\(\))|crate::(?:write|change)_pref_at\(\s*path),\s*((?:[^,()]|\([^()]*(?:\([^()]*\))*[^()]*\))+),/g)].flatMap(([, k]) => worked[k] ?? text(k, f)),
  );
  assert.equal(saved.length, [...all.matchAll(/(?<!fn )\b(?:write|change)_pref\(|crate::(?:write|change)_pref_at\(/g)].length + Object.values(worked).reduce((n, keys) => n + keys.length - 1, 0), "every write_pref and change_pref call was read, and each made at a path");
  assert.deepEqual([...new Set(cleared)].sort(), [...new Set([...saved, ...old])].sort());
});

test("a hidden account's save that was refused changes nothing anywhere (#555)", () => {
  const rust = read("src-tauri/src/accounts.rs");
  const body = rust.match(/pub fn set_account_shown\([\s\S]*?\n\}/)[0];
  // An unreadable prefs.json reads as nobody hidden, so what it holds is sent only once it took the change.
  assert.match(body, /if !crate::change_pref\([^{]*\{\s*return Err\([\s\S]*?\n {4}\}\s*publish\(&app\);\s*Ok\(\(\)\)/);
  assert.equal(body.match(/publish\(/g).length, 1);
  assert.match(read("src-tauri/src/phone.rs"), /hidden::mark\(&mut readings, &crate::accounts::now\(&of\)\)/, "the phone hides what the windows were last told");
});

test("a row's default marks it changed only while its value differs", () => {
  assert.equal(changed(row("ping"), false), false);
  assert.equal(changed(row("ping"), true), true);
  assert.equal(changed(row("voices_mode"), null), false, "no mode matches: not a choice of AJ's to undo");
  assert.equal(changed(row("ping"), undefined), false, "not read yet");
  assert.equal(changed(row("queue_file"), "/q.md"), false, "a file has no default to go back to");
  for (const r of ROWS.filter((x) => "fallback" in x && x.control.options && x.fallback !== null)) assert.ok(r.control.options.some((o) => o.value === r.fallback), `${r.id} offers its default`);
  assert.equal(valueWords(row("card_density"), "auto"), "Auto");
  assert.equal(valueWords(row("gauge_opacity"), 85), "85%");
  assert.equal(valueWords(row("meter_shown"), true), "on");
});

test("the defaults are the app's own", () => {
  const rust = (f) => read(`src-tauri/${f}`);
  assert.deepEqual(NEEDS_LAYOUTS.map((l) => l.value), JSON.parse(read("src/fleet/rooms.js").match(/export const LAYOUTS = (\[[^\]]*\]);/)[1]));
  assert.match(rust("src/meter.rs"), /and_then\(\|p\| p\.get\(KEY\)\?\.as_bool\(\)\)\.unwrap_or\(true\)/);
  assert.equal(row("meter_shown").fallback, true);
  assert.match(rust("src/fleet.rs"), /p\.get\(MOTION_KEY\)\?\.as_bool\(\)\)\s*\.unwrap_or\(true\)/);
  assert.equal(row("character_motion").fallback, true);
  assert.equal(row("character_theme").fallback, read("src/fleet/theme.js").match(/DEFAULT_THEME = "(\w+)"/)[1]);
  assert.equal(row("needs_layout").fallback, read("src/fleet/rooms.js").match(/DEFAULT_LAYOUT = "(\w+)"/)[1]);
});

test("a read that began before a choice never undoes it, nor does one that lands during it", () => {
  const turns = createTurns();
  const early = turns.read();
  assert.equal(early(), true);
  const slow = turns.read();
  assert.equal(early(), false, "a newer read counts, not the older");
  const landed = turns.write();
  assert.equal(slow(), false, "it began before the choice");
  const during = turns.read();
  assert.equal(during(), false, "the choice has not landed");
  landed();
  assert.equal(during(), false, "it may have read the state from before");
  assert.equal(turns.read()(), true, "a read after the choice counts");
});

test("the preview follows each row, and only by a value the row has", () => {
  const s = (id, view, from = START) => stageState(from, id, view);
  assert.equal(s("phone_wall", { value: true, running: true, note: "Not saved: it is off again after a restart." }).phone, true);
  assert.equal(s("phone_wall", { value: true, running: false, note: "Not running: busy." }).phone, false, "on but not running lights no phone");
  assert.equal(s("card_density", { value: "compact" }).density, "compact");
  assert.equal(s("card_density", { value: "auto" }).density, "comfortable");
  assert.equal(s("needs_layout", { value: "E" }).layout, "E");
  assert.equal(s("meter_shown", { value: false }).meter, false);
  assert.equal(s("gauge_opacity", { value: 0 }).opacity, 0);
  assert.equal(s("voices_mode", { value: null, note: "keryx is off" }).voices, null, "no mode matches: nobody is drawn speaking");
  assert.equal(s("ping", { available: false }), START, "a hidden row changes nothing");
  assert.equal(s("autostart", { value: true }), START, "nor does a row the preview does not show");
  const options = [{ value: "", label: "Last used" }, { value: "agy", label: "agy" }];
  assert.equal(s("new_session_default", { value: "agy", options }).engine, "agy");
  assert.equal(s("new_session_default", { value: "", options, starts: "Claude" }).engine, "Claude", "last used names what it starts");
});

test("who speaks in the preview is who keryx lets speak", () => {
  const [heph, athena] = ["am_michael", "bf_emma"];
  assert.deepEqual([heph, athena, WORKERS[0].voice].map((v) => speaks("heph", v)), [true, false, false]);
  assert.deepEqual([heph, athena, WORKERS[0].voice].map((v) => speaks("everyone", v)), [true, true, true]);
  assert.equal([heph, athena].some((v) => speaks("off", v) || speaks(null, v)), false);
});

test("Settings' rows for the + list read what the list reads, by the engines' real ids", () => {
  const wall = read("src/fleet/wall.js");
  assert.match(wall, /const nsView = \(\) => \{\s*const entries = nsEntries\(\);[^\n]*\n\s*const lines = linesOf\(entries, ns\.prefs\);/, "the same lines in the same order");
  assert.match(wall, /const readLines = \(\) => \{\s*const lines = linesOf\(nsEntries\(\), ns\.prefs\);/);
  assert.match(wall, /view: \(entry\) => setupOf\(entry, ns\.prefs\.choices\?\.\[entry\.id\]\)/);
  assert.doesNotMatch(read("src/settings/registry.js"), /claude:default/);
});

test("an engine's row is found by what it sets, resets to its own default, and Copilot's sets nothing", () => {
  const rows = [
    engineRow({ id: "claude:6f5f-1", engine: "claude", name: "Claude on Personal" }),
    engineRow({ id: "agy", engine: "agy", name: "Antigravity" }),
    engineRow({ id: "copilot", engine: "copilot", name: "Copilot" }),
  ];
  assert.deepEqual(rows.map((r) => r.id), ["engine-claude-6f5f-1", "engine-agy", "engine-copilot"], "ids a selector can name");
  assert.deepEqual(rows.map((r) => r.bind), ["engine-claude:6f5f-1", "engine-agy", "engine-copilot"]);
  const all = [...ROWS, ...rows];
  for (const word of ["effort", "model"]) assert.deepEqual(filterRows(all, word).filter((r) => r.id.startsWith("engine-")).length, 3, word);
  assert.deepEqual(rows.map((r) => [changed(r, ""), changed(r, "opus max")]), [[false, true], [false, true], [false, false]]);
  assert.ok(rows.every((r) => r.section === "sessions"));
});

test("the Voices row offers keryx's modes as the app names them", () => {
  const rust = read("src-tauri/fleet/src/voices.rs");
  const table = rust.match(/pub const VOICES: \[\(&str, &str\); 3\] = \[([\s\S]*?)\];/)[1];
  const modes = [...table.matchAll(/\("([^"]+)", "([^"]+)"\)/g)].map((m) => ({ value: m[1], label: m[2] }));
  assert.deepEqual(VOICE_MODES, modes);
});

test("the tray opens the settings page by its hash, which the wall reads at start and on change", () => {
  const fleet = read("src-tauri/src/fleet.rs");
  assert.match(fleet, /Page::Settings => "wall\.html#settings",\s*Page::Accounts => "wall\.html#settings\/accounts",/, "a wall made now loads the page");
  assert.match(fleet, /"location\.hash = '#settings'"/, "a wall already open is sent the hash");
  assert.match(fleet, /"location\.hash = '#settings\/accounts'"/, "and the section's, from the meter");
  assert.match(fleet, /"if \(location\.hash\.startsWith\('#settings'\)\) location\.hash = ''"/, "and Open wall or a card click takes it back to the cards");
  assert.doesNotMatch(fleet, /emit\("open-settings"/, "no event a wall still loading would miss");
  const wall = read("src/fleet/wall.js");
  assert.match(wall, /addEventListener\("hashchange", showView\);[\s\S]*\nshowView\(\);\n$/);
});

test("an account's row is found by what people call it, is changed only when hidden, and says what its switch does", () => {
  const rows = [
    accountRow({ id: "p", name: "Claude · Personal", harness: "claude" }),
    accountRow({ id: "g", name: "Google AI Pro", harness: "agy" }),
    accountRow({ id: "c", name: "GitHub Copilot", harness: "copilot" }),
  ];
  const all = [...ROWS, ...rows];
  assert.deepEqual(filterRows(all, "account").filter((r) => r.section === "accounts").length, 3);
  assert.deepEqual(filterRows(all, "antigravity").map((r) => r.id).filter((id) => id.startsWith("account-")), ["account-g"]);
  for (const r of rows) {
    assert.equal(changed(r, true), false, "shown is how an account starts");
    assert.equal(changed(r, false), true);
    assert.equal(r.control.says, "Show on the meter");
    assert.ok(SECTIONS.some((s) => s.id === r.section));
  }
  assert.equal(new Set(all.map((r) => r.id)).size, all.length);
});

test("the preview's meter holds a part per account, leaves out one switched off, and drops one that is gone", () => {
  const chip = { name: "Google AI Pro", mark: { icon: "agy" }, value: "18%", bars: [18] };
  const on = stageState(START, "account-g", { value: true, chip });
  assert.equal(on.chips["account-g"].shown, true);
  assert.equal(stageState(on, "account-g", { value: false, chip }).chips["account-g"].shown, false);
  assert.deepEqual(stageState(on, "account-g", { chip: null }).chips, {});
  assert.deepEqual(START.chips, {}, "the start is never written to");
});

test("viewOf passes a row's answer through its view, or as the value", () => {
  assert.deepEqual(viewOf({}, 3), { value: 3 });
  assert.deepEqual(viewOf({ view: (x) => ({ value: x + 1 }) }, 3), { value: 4 });
});
