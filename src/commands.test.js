// The pages and the app agree on every command's name and arguments. Tauri
// reads an argument of another name as none given: a required one fails, an
// Option is quietly None. The browser suites answer for the app, so neither
// they nor the compiler can see it. Names only, never a value's type; a call
// whose arguments are not one plain object fails here unless BY_HAND holds it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { launchArgs } from "./fleet/newsession.js";

const root = new URL("../", import.meta.url);
const files = (dir, ends) =>
  readdirSync(new URL(dir, root), { recursive: true })
    .filter((f) => f.endsWith(ends) && !f.endsWith(".test.js"))
    .map((f) => [f, readFileSync(new URL(`${dir}/${f}`, root), "utf8")]);
/** `list` cut at its own commas, not those inside brackets. */
const cut = (list) => {
  const out = [""];
  let deep = 0;
  for (const c of list) {
    if ("([{<".includes(c)) deep += 1;
    if (")]}>".includes(c)) deep -= 1;
    if (c === "," && deep === 0) out.push("");
    else out[out.length - 1] += c;
  }
  return out.map((s) => s.trim()).filter(Boolean);
};
const camel = (name) => name.replace(/_(\w)/g, (_, c) => c.toUpperCase());

/** Each command: its arguments as a page names them, with their types; what Tauri hands over itself is left out. */
const COMMANDS = new Map();
for (const [, src] of files("src-tauri/src", ".rs")) {
  for (const [, name, list] of src.matchAll(/#\[tauri::command[^\]]*\]\s*(?:#\[[^\]]*\]\s*)*(?:pub(?:\([^)]*\))? )?(?:async )?fn (\w+)\(([\s\S]*?)\)\s*(?:->|\{)/g)) {
    const args = cut(list)
      .map((a) => [camel(a.slice(0, a.indexOf(":")).trim()), a.slice(a.indexOf(":") + 1).trim()])
      .filter(([, type]) => !/^(tauri::)?(AppHandle|State<|Webview|Window)/.test(type));
    COMMANDS.set(name, new Map(args));
  }
}
const PAGES = files("src", ".js");
/** The calls that hand over an object made elsewhere, each with the file and the most it sends. */
const BY_HAND = {
  set_zoom: ["main.js", (src) => src.match(/pendingZoom = (\{ level: zoomLevel, layout \});/)[1]],
  launch_session: ["fleet/wall.js", () => JSON.stringify(launchArgs({ engine: "claude", account: "a" }, { model: "m", effort: "e" })).replaceAll('"', "")],
};

test("every command a page asks for exists and takes the arguments it sends", () => {
  let read = 0;
  const registered = readFileSync(new URL("src-tauri/src/main.rs", root), "utf8").match(/generate_handler!\[([\s\S]*?)\]/)[1];
  assert.deepEqual(cut(registered).map((c) => c.split("::").at(-1)).sort(), [...COMMANDS.keys()].sort(), "every command is registered");
  for (const [file, src] of PAGES) {
    for (const [, how, name, more, object] of src.matchAll(/\b(invoke|tauri|follow)\(\s*"([a-z_]+)"\s*(,\s*(\{[^{}]*\})?)?/g)) {
      const args = COMMANDS.get(name);
      assert.ok(args, `${file} asks for ${name}, which the app does not have`);
      const at = `${name}, asked for in ${file}`;
      if (how === "follow") {
        assert.deepEqual([...args.keys()], ["onMessage"], at);
        continue;
      }
      const [from, made] = more && !object ? (BY_HAND[name] ?? []) : [];
      assert.ok(!more || object || from === file, `${at}: its arguments cannot be read here`);
      read += 1;
      const sent = cut((object ?? made?.(src) ?? "{}").slice(1, -1)).map((a) => a.split(":")[0].trim());
      for (const key of sent) assert.ok(args.has(key), `${at}: takes ${[...args.keys()].join(", ")}, not ${key}`);
      for (const [key, type] of args) assert.ok(sent.includes(key) || type.startsWith("Option<"), `${at}: ${key} is not sent`);
    }
  }
  assert.ok(COMMANDS.size > 40 && read > 25, `${COMMANDS.size} commands, ${read} calls read: the patterns still find them`);
});

test("every channel is asked for by a page, with the one argument ipc.js sends", () => {
  assert.match(readFileSync(new URL("src/ipc.js", root), "utf8"), /return invoke\(command, \{ onMessage: channel \}\);/);
  const pages = PAGES.map(([, src]) => src).join("\n");
  const channels = [...COMMANDS].filter(([name]) => name.endsWith("_subscribe"));
  assert.ok(channels.length >= 12, String(channels.length));
  for (const [name, args] of channels) {
    assert.deepEqual([...args.keys()], ["onMessage"], name);
    assert.match(args.get("onMessage"), /^(tauri::ipc::)?Channel<.+>$/, name);
    assert.ok(pages.includes(`"${name}"`), `no page asks for ${name}`);
  }
});

/**
 * The commands that answer in words, and why a person needs them (src/AGENTS.md, Messages; #1177). `press` shows a
 * button's answer as it comes: one that worked in plain sight returns `()`, or no words.
 */
const SAYS = {
  get_launch_folder: "a value: the folder in Settings",
  set_launch_folder: "a value: the folder as saved",
  signin_name: "a value: the name, while its button is held",
  needs_undo: "a value: the file as written",
  session_message: "a value: a session's latest message, whole",
  jump_to_terminal: "only when the terminal did not come forward",
  set_split_mode: "only when the choice was not saved; why no split could be made is an error",
  launch_session: "only when the terminal tab has not opened yet",
  sign_out: "only when another account is still signed in there",
  signin_terminal: "the person finishes it in the terminal",
  recover_fleet: "the work goes on where nobody sees it",
  interrupt_session: "the card changes only once the session reports",
};

test("#1177: a command answers in words only for a reason", () => {
  const words = files("src-tauri/src", ".rs").flatMap(([, src]) =>
    [...src.matchAll(/#\[tauri::command[^\]]*\]\s*(?:pub )?(?:async )?fn (\w+)\([^{]*?\)\s*->\s*Result<(?:Option<)?String\b[^{]*\{/g)].map((m) => m[1]),
  );
  assert.deepEqual(words.sort(), Object.keys(SAYS).sort(), "return () instead, or say here what a person needs the words for");
});
