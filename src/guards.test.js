// Guards for the fleet visualizer's rejected ideas. Each one scans the whole
// app, not only fleet files, so a guard cannot pass by finding nothing to read.
import { after, test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { extname, join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { CLAUDE_MODELS, EFFORTS } from "./fleet/newsession.js";

const ROOT = fileURLToPath(new URL("..", import.meta.url));

const made = [];
after(() => made.forEach((dir) => rmSync(dir, { recursive: true, force: true })));
/** A new temporary folder, removed when this file's tests end. */
const folder = (prefix) => {
  made.push(mkdtempSync(join(tmpdir(), prefix)));
  return made.at(-1);
};

/** Repo-relative paths of the files under `dir` with one of `exts`; none when `dir` is absent. */
export function filesUnder(dir, exts, root = ROOT) {
  const abs = join(root, dir);
  if (!existsSync(abs)) return [];
  return readdirSync(abs, { recursive: true })
    .map((f) => join(abs, f))
    .filter((f) => statSync(f).isFile() && exts.includes(extname(f)))
    .map((f) => relative(root, f).split(sep).join("/"));
}

const read = (f) => readFileSync(join(ROOT, f), "utf8");
const stripCssComments = (css) => css.replace(/\/\*[\s\S]*?\*\//g, "");

const RUST = [
  ...filesUnder("src-tauri/src", [".rs"]),
  ...filesUnder("src-tauri/fleet/src", [".rs"]),
  ...filesUnder("src-tauri/fleet/examples", [".rs"]),
];
const FRONTEND = filesUnder("src", [".js", ".mjs", ".html"]).filter((f) => !f.endsWith(".test.js"));
const CSS = filesUnder("src", [".css"]);
const SHELL = [...filesUnder("hooks", [".sh", ".conf"]), ...filesUnder("statusline", [".sh"])];
const MANIFESTS = ["src-tauri/Cargo.toml", "src-tauri/fleet/Cargo.toml", "package.json"].filter((f) =>
  existsSync(join(ROOT, f)),
);
// Build script, capability grants and the Tauri config also decide what the app may start.
const CONFIG = [
  "src-tauri/build.rs",
  "src-tauri/tauri.conf.json",
  ...filesUnder("src-tauri/capabilities", [".json"]),
].filter((f) => existsSync(join(ROOT, f)));
const CARGO = MANIFESTS.filter((f) => f.endsWith("Cargo.toml"));

// Starting a process, from Rust or from the webview.
const SPAWN = [
  /Command::new/,
  /std::process/,
  /process::Command/,
  /tauri[-_]plugin[-_]shell/,
  /plugin[-:]shell/,
  /__TAURI__\.shell/,
  /child_process/,
  /CreateProcess/,
  /ShellExecute/,
  /["']shell:/,
  /["']opener:/,
  /tauri[-_]plugin[-_]opener/,
];

/** Shell or opener plugins configured in a Tauri config; [] for text that is not JSON. */
export function processPlugins(text) {
  try {
    return Object.keys(JSON.parse(text).plugins ?? {}).filter((k) => /^(shell|opener)$/.test(k));
  } catch {
    return [];
  }
}
export const spawns = (text) => SPAWN.filter((re) => re.test(text)).map(String);

export const mentionsWsl = (text) => /wsl/i.test(text);

const SOUND = [
  /\bAudio\b/,
  /AudioContext/,
  /speechSynthesis/i,
  /<audio\b/i,
  /createElement\(\s*["']audio["']\s*\)/,
  /\.play\(/,
  /\bnew\s+Howl\b/,
  /\bnew\s+Notification\s*\(/,
  /HTMLMediaElement/,
];
export const makesSound = (text) => SOUND.filter((re) => re.test(text)).map(String);

// Native audio from Rust sources and Cargo manifests.
const NATIVE_SOUND = [
  /\b(rodio|cpal|kira|(snd)?PlaySound[AW]?|MessageBeep|Beep)\b/,
  /\b(waveOut\w*|mciSendString\w*|XAudio2\w*|IAudioClient\w*|IXAudio2\w*)\b/,
  /Media::(Audio|Playback|Core)\b|Win32_Media_Audio\b/,
];
export const makesNativeSound = (text) => NATIVE_SOUND.filter((re) => re.test(text)).map(String);

export const loopsForever = (css) => /\binfinite\b|iterations\s*:\s*Infinity/.test(stripCssComments(css));

const REDUCE = /@media(?![^{]*\bnot\b)[^{]*\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)[^{]*\{/g;

/** Splits css into the bodies of its reduced-motion blocks and the rest. */
function splitReduce(css) {
  const bodies = [];
  let rest = "";
  let at = 0;
  for (const m of css.matchAll(REDUCE)) {
    if (m.index < at) continue;
    let depth = 1;
    let i = m.index + m[0].length;
    while (i < css.length && depth > 0) depth += css[i] === "{" ? 1 : css[i] === "}" ? -1 : 0, i++;
    bodies.push(css.slice(m.index + m[0].length, i - 1));
    rest += css.slice(at, m.index);
    at = i;
  }
  return { bodies, rest: rest + css.slice(at) };
}

// A selector starts after the last character that ends non-CSS text or a previous rule.
const rules = (css) =>
  [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map((m) => ({ sel: m[1].split(/[;>`'"]/).pop().trim(), decl: m[2] }));
const ANIMATES = /animation(-name)?\s*:\s*(?!none\b)[\w-]/;
const DISABLES = /animation(-name)?\s*:\s*none\b|animation-duration\s*:\s*0s\b|animation\s*:[^;}]*\b0s\b/;

/** CSS that animates must turn every animated selector off in a reduced-motion block. */
export function animatesWithoutReducedMotion(css) {
  const { bodies, rest } = splitReduce(stripCssComments(css));
  const animated = rules(rest).filter((r) => ANIMATES.test(r.decl));
  if (!animated.length) return /@keyframes\b/.test(rest) && !bodies.some((b) => DISABLES.test(b));
  const off = new Set(
    bodies.flatMap((b) => rules(b).filter((r) => DISABLES.test(r.decl)).flatMap((r) => r.sel.split(",").map((x) => x.trim()))),
  );
  return !animated.every((r) => r.sel.split(",").every((x) => off.has(x.trim()) || off.has("*")));
}

/** Files under a faces dir with no LICENSES.json entry naming a source and a license, and entries with no file. */
export function unlicensed(dir) {
  const licenses = JSON.parse(readFileSync(join(dir, "LICENSES.json"), "utf8"));
  const files = readdirSync(dir, { recursive: true })
    .filter((f) => statSync(join(dir, f)).isFile())
    .map((f) => f.split(sep).join("/"))
    .filter((f) => f !== "LICENSES.json");
  const named = (e) => typeof e?.source === "string" && e.source.trim() && typeof e?.license === "string" && e.license.trim();
  return {
    missing: files.filter((f) => !named(licenses[f])).sort(),
    stale: Object.keys(licenses).filter((k) => !files.includes(k)).sort(),
  };
}

/** Labels of every window beyond "main": config entries, Rust builders and JS constructors ("?" when not literal). */
export function extraWindows({ conf = {}, rust = [], js = [] }) {
  const labels = (conf.app?.windows ?? []).map((w) => w.label).filter((l) => l !== "main");
  const site = "(?:WebviewWindowBuilder::(?:new|from_config)|WebviewWindow::builder|\\bWindowBuilder::new)\\b";
  for (const t of rust) {
    labels.push(...[...t.matchAll(new RegExp(site + '\\(\\s*[^,]+,\\s*"([^"]+)"', "g"))].map((m) => m[1]));
    const sites = (t.match(new RegExp(site, "g")) ?? []).length;
    const literal = (t.match(new RegExp(site + '\\(\\s*[^,]+,\\s*"', "g")) ?? []).length;
    labels.push(...Array(sites - literal).fill("?"));
  }
  for (const t of js) {
    labels.push(...[...t.matchAll(/new\s+WebviewWindow\(\s*["']([^"']+)["']/g)].map((m) => m[1]));
    const sites = (t.match(/new\s+WebviewWindow\(/g) ?? []).length;
    const literal = (t.match(/new\s+WebviewWindow\(\s*["']/g) ?? []).length;
    labels.push(...Array(sites - literal).fill("?"));
  }
  return labels;
}

/** True when more than one extra window exists, or the one extra is not the wall. */
export const tooManyWindows = (inputs) => {
  const extra = extraWindows(inputs);
  return extra.length > 1 || (extra.length === 1 && extra[0] !== "wall");
};

/** Calls or config that put a window other than the configured "main" always on top. */
export function alwaysOnTopOutsideMain({ conf = {}, code = [] }) {
  const hits = (conf.app?.windows ?? []).filter((w) => w.label !== "main" && w.alwaysOnTop === true).map((w) => w.label);
  for (const t of code) {
    hits.push(...(t.match(/(set_)?always_on_top\(\s*true\s*\)/g) ?? []));
    hits.push(...(t.match(/setAlwaysOnTop\(\s*(?!false\s*\))[^)]*\)/g) ?? []));
  }
  return hits;
}

test("the guards read real sources", () => {
  assert.ok(RUST.includes("src-tauri/src/main.rs"), "Rust sources not found");
  assert.ok(FRONTEND.includes("src/main.js"), "frontend sources not found");
  assert.ok(CSS.includes("src/style.css"), "CSS not found");
});

// The launcher is the one file allowed to start a process and name wsl.
const LAUNCHER = "src-tauri/src/launch.rs";

/** Ways the launcher could hand wsl.exe a shell, or hide which program it starts. */
const launcherHazards = (text) =>
  [/"--"/, /"-c"/, /^\s*use\b[^;]*\bas\s+\w+\s*;/m].filter((re) => re.test(text)).map(String);

// A dev-only binary that is never linked into the app. It may name the exit
// code type, which is the one thing here that is not starting a process.
const EXIT_CODE_BINARIES = ["src-tauri/fleet/src/bin/ledger-verify.rs"];
const withoutExitCode = (text) => text.replaceAll("std::process::ExitCode", "");

test("only the launcher starts a process", () => {
  assert.ok(RUST.includes(LAUNCHER), `${LAUNCHER} not found`);
  for (const f of [...RUST, ...FRONTEND, ...MANIFESTS, ...CONFIG].filter((f) => f !== LAUNCHER)) {
    const text = read(f);
    assert.deepEqual(spawns(EXIT_CODE_BINARIES.includes(f) ? withoutExitCode(text) : text), [], f);
  }
  for (const f of EXIT_CODE_BINARIES) assert.ok(RUST.includes(f), `${f} not found`);
});

test("the exit-code allowance covers nothing else that starts a process", () => {
  assert.deepEqual(spawns(withoutExitCode("use std::process::ExitCode;")), []);
  for (const planted of ["std::process::Command::new(x)", "use std::process::{Command, ExitCode};", "std::process::exit(1)"]) {
    assert.notDeepEqual(spawns(withoutExitCode(planted)), [], planted);
  }
});

test("the launcher starts only wsl.exe or linux bash, from fixed paths, without a window", () => {
  const src = read(LAUNCHER);
  assert.deepEqual([...src.matchAll(/Command::new\(([^)]*)\)/g)].map((m) => m[1].trim()), ["WSL_EXE", "LINUX_EXE"]);
  assert.match(src, /pub const WSL_EXE: &str = r"C:\\Windows\\System32\\wsl\.exe";/);
  assert.match(src, /pub const LINUX_EXE: &str = "\/bin\/bash";/);
  assert.match(src, /creation_flags\(CREATE_NO_WINDOW\)/);
  assert.deepEqual(launcherHazards(src), []);
});

test("the script and the app name the fleet tab alike", () => {
  const rust = read(LAUNCHER).match(/pub const FLEET_TAB: &str = "([^"]+)";/);
  const sh = read("hooks/klepsydra-launch.sh").match(/^TAB_TITLE="([^"]+)"/m);
  assert.ok(rust && sh, "tab title constants not found");
  assert.equal(rust[1], sh[1]);
});

test("the script, the app and the wall name the fleet socket alike", () => {
  const rust = read(LAUNCHER).match(/pub const FLEET_SOCKET: &str = "([^"]+)";/);
  const sh = read("hooks/klepsydra-launch.sh").match(/^SOCKET_NAME=\$\{KLEPSYDRA_TMUX_SOCKET:-([^}]+)\}/m);
  const js = read("src/fleet/end.js").match(/export const FLEET_SOCKET = "([^"]+)";/);
  assert.ok(rust && sh && js, "socket name constants not found");
  assert.equal(rust[1], sh[1]);
  assert.equal(js[1], rust[1], "end.js's FLEET_SOCKET decides who gets a menu, so it must match launch.rs");
});

test("Settings, the app and the script take the same Claude models and effort levels", () => {
  const quoted = (s) => [...s.matchAll(/"([^"]+)"/g)].map((m) => m[1]);
  const [rust, sh] = [read(LAUNCHER), read("hooks/klepsydra-launch.sh")];
  for (const [ids, constant, name] of [[CLAUDE_MODELS, "CLAUDE_MODELS", "CLAUDE_MODEL_RE"], [EFFORTS, "EFFORTS", "EFFORT_RE"]]) {
    const want = ids.map((x) => x.id);
    assert.ok(want.length >= 3 && want.every((id) => /^[a-z]+$/.test(id)), `${constant}: plain words only`);
    assert.deepEqual(quoted(rust.match(new RegExp(`const ${constant}: [^=]+= &?\\[([^\\]]+)\\];`))[1]), want, `launch.rs ${constant}`);
    assert.deepEqual(sh.match(new RegExp(`^${name}='\\^\\(([a-z|]+)\\)\\$'`, "m"))[1].split("|"), want, `the script's ${name}`);
  }
});

test("Wrap up refuses a busy pane in its own words, the same from the app and the script", () => {
  const rust = read(LAUNCHER).match(/const WRAPUP_BUSY: &str =\s*"([^"]+)";/);
  const sh = read("hooks/klepsydra-launch.sh").match(/^wrapup\(\) \{[\s\S]*?local busy="([^"]+)"/m);
  assert.ok(rust && sh, "busy texts not found");
  assert.equal(rust[1], sh[1]);
  assert.doesNotMatch(rust[1], /ended|interrupted/);
});

test("the launcher check catches a shell hop or an aliased Command", () => {
  for (const planted of ['.args(["-c", cmd])', "use std::process::Command as C;", 'a = ["--", "sh"];']) {
    assert.notDeepEqual(launcherHazards(planted), [], planted);
  }
  assert.deepEqual(launcherHazards('a = ["-e", "bash"]; use std::process::Command;'), []);
});

test("the spawn check catches each way of starting one", () => {
  for (const planted of [
    'std::process::Command::new("wsl.exe")',
    "use std::process;",
    'tauri-plugin-shell = "2"',
    "window.__TAURI__.shell.open(url)",
    'import { exec } from "node:child_process";',
    '{ "permissions": ["shell:allow-open"] }',
    'tauri-plugin-opener = "2"',
  ]) {
    assert.notDeepEqual(spawns(planted), [], planted);
  }
});

test("nothing but the launcher names wsl", () => {
  for (const f of [...RUST, ...FRONTEND, ...CONFIG].filter((f) => f !== LAUNCHER)) {
    assert.equal(mentionsWsl(read(f)), false, f);
  }
  assert.equal(mentionsWsl('let x = "C:\\\\Windows\\\\System32\\\\wsl.exe";'), true);
});

// A chat can hold more than a card does: only the PC's own window reads one (#1172). A page the phone serves asks for nothing.
const CHAT = "src-tauri/fleet/src/chat.rs";
const CHAT_COMMAND = "src-tauri/src/fleet.rs";
const readsChat = (text) => /\bchat::|\buse\s[^;]*\bchat\b/.test(text);

test("a session's conversation is read by the app's own command alone, never by the phone's server", () => {
  assert.ok(RUST.includes(CHAT) && RUST.includes(CHAT_COMMAND));
  assert.deepEqual(RUST.filter((f) => f !== CHAT && readsChat(read(f))), [CHAT_COMMAND]);
  for (const planted of ["crate::chat::piece(dir, id)", "use crate::{chat, reply};", "use klepsydra_fleet::chat::Page;"]) assert.equal(readsChat(planted), true, planted);
  assert.match(read("src/fleet/wall.js"), /inTauri && !served \? tauri\("session_chat"/);
});

test("no shell or opener plugin is configured", () => {
  for (const f of CONFIG.filter((c) => c.endsWith("tauri.conf.json"))) assert.deepEqual(processPlugins(read(f)), [], f);
  assert.deepEqual(processPlugins('{"plugins":{"x":{"a":1},"shell":{}}}'), ["shell"]);
  assert.deepEqual(processPlugins('{"plugins":{"opener":null}}'), ["opener"]);
  assert.deepEqual(processPlugins('{"plugins":{"window-state":{}}}'), []);
});

// Ping plays only the chimes built into the binary; a card's reply button plays
// keryx's clip for that session on a press. The hidden box makes its own water and
// clay (#1000), and none until its switch is turned on.
const PING = "src-tauri/src/ping.rs";
const REPLAY = "src/fleet/replay.js";
const IDLE = "src/fleet/idle.js";
const BOX = "src/fleet/games/sound.js";
const REPLY_AUDIO = '<audio id="reply-audio" preload="none" hidden></audio>';

test("only Ping, a card's reply button and the hidden box make a sound", () => {
  assert.ok(RUST.includes(PING), `${PING} not found`);
  for (const f of FRONTEND.filter((f) => f !== REPLAY && f !== IDLE && f !== BOX)) {
    const text = f === "src/wall.html" ? read(f).replace(REPLY_AUDIO, "") : read(f);
    assert.deepEqual(makesSound(text), [], f);
  }
  // The box's sounds are made of tones and noise, never fetched or recorded, and each asks first whether they are on.
  const box = read(BOX);
  assert.doesNotMatch(box, /\bfetch\(|decodeAudioData|createElement|\.src\b|\bnew Audio\(|getUserMedia|https?:/, "nothing but what it makes itself");
  assert.match(box, /const ready = \(\) => \{\n\s*if \(!on\) return null;\n\s*audio \?\?= make\(\);/, "off, there is no audio at all");
  assert.match(box, /function make\(\) \{\n\s*const ctx = fresh\(\);/);
  assert.match(box, /function fresh\(\) \{\n\s*try \{\n\s*return new AudioContext\(\);/);
  assert.equal(box.match(/\bfresh\(\)/g).length, 2, "and asked for there alone");
  assert.equal(box.match(/\bmake\(\)/g).length, 2, "made there alone");
  assert.match(box, /async function play\(sound\) \{\n\s*if \(!on\) return;/, "off, nothing is even looked for");
  assert.match(box, /\n {4}if \(ready\(\)\) sound\(\);\n {2}\}/);
  assert.equal(box.match(/\bsound\(\)/g).length, 1, "and played there alone");
  assert.equal(box.match(/new AudioContext\(/g).length, 1);
  assert.match(box, /let on = false;/);
  const sounds = box.slice(box.indexOf("  return {\n    set on("), box.indexOf("    /** The box is open. */")).split(/^ {4}(?=\w+: )/m).slice(1);
  assert.deepEqual(sounds.map((f) => f.slice(0, f.indexOf(":"))), ["clay", "water", "full", "solved", "beat"]);
  for (const f of sounds) assert.match(f, /^\w+: \([^)]*\) => play\(\(\) => /, "each asks first");
  assert.match(read("src/fleet/games/keep.js"), /^const FIRST = \{.*, sound: false,/m, "off until it is switched on");
  // A card's idle loop plays a video it made muted, and nothing else in its module sounds.
  const idle = read(IDLE);
  assert.equal(idle.match(/\.play\(/g).length, 1, "one play call, the loop's");
  assert.deepEqual([...new Set([...idle.matchAll(/createElement\(\s*"([^"]+)"/g)].map((m) => m[1]))].sort(), ["source", "video"], "only loop videos and their sources");
  assert.equal(idle.match(/createElement\(/g).length, [...idle.matchAll(/createElement\(\s*"(?:video|source)"/g)].length, "no element of another kind");
  assert.match(idle, /const v = doc\.createElement\("video"\);\n.*\n\s*v\.muted = true;\n\s*v\.defaultMuted = true;/);
  assert.deepEqual(makesSound(idle.replace(/\.play\(/, "")), [], `${IDLE}, its play call aside`);
  assert.doesNotMatch(read("src/fleet/wall.js"), /createElement\(\s*["']video["']/, "the wall's videos are idle.js's loopVideo");
  assert.equal(read("src/wall.html").split(REPLY_AUDIO).length, 2, "one audio element, for the reply button");
  const replay = read(REPLAY);
  assert.equal(replay.match(/\.play\(/g).length, 1, "one play call");
  const sources = [...replay.matchAll(/audio\.src = ([^;]+);/g)].map((m) => m[1]);
  assert.deepEqual(sources, ["mine.url", "clipUrl(id, at)"], "it plays the clip reply_clip read, or the phone server's");
  assert.ok(!/setAttribute\(\s*["']src/.test(replay) && !/\.srcObject\b/.test(replay), "no other way to a source");
  assert.match(replay, /mine\.url = objectUrl\(new Blob\(\[sound\.bytes\], \{ type: sound\.type \}\)\);/);
  assert.match(replay, /soundOf\(await \(kept \? invoke\("kept_reply", \{ id, mark: kept\.mark \}\) : invoke\("reply_clip", \{ id, at \}\)\)\)/);
  assert.equal(replay.match(/\binvoke\("[^"]+", \{ id, [^}]+\}\)/g).length, 2, "it reads a session's latest clip and its kept ones, nothing else");
  const phone = replay.slice(replay.indexOf("} else {"), replay.indexOf("await audio.play()"));
  assert.ok(phone.includes("audio.src = clipUrl(id, at);") && !/\bawait\b/.test(phone.replace(/\/\/.*$/gm, "")), "on the phone play() runs inside the press, no await before it");
  const wall = read("src/fleet/wall.js");
  assert.equal(wall.match(/replayer\.toggle\(/g).length, 1, "it plays only from a press of a play button");
  assert.match(wall, /const play = e\.target\.closest\("\.play"\);\n\s*if \(play\) \{\n[^}]*playReply\(/);
  assert.match(wall, /if \(c && e\.target\.closest\("\.view-play"\)\) playReply\(/, "and the session view's own button");
  assert.match(wall, /press: \(id, kept\) => playReply\(/, "and one beside a reply in its conversation");
  assert.deepEqual(read("src/fleet/chatview.js").match(/.*sound\.press\(.*/g)?.map((l) => l.trim()), ["const why = await sound.press(id, { mark: item.mark, key: keyOf(item) });"], "from a press too");
  assert.match(read("src/fleet/chatview.js"), /list\.addEventListener\("click", async \(e\) => \{(?:(?!\n  \}\);)[^])*sound\.press\(/, "a click in the conversation");
  assert.equal(wall.match(/\bplayReply\(/g).length, 4, "the function and its three presses");
  for (const f of RUST.filter((f) => f !== PING)) assert.deepEqual(makesNativeSound(read(f)), [], f);
  // The one audio feature Ping needs, and no audio crate.
  for (const f of CARGO) {
    const text = read(f).replace(/^\s*"Win32_Media_Audio",\s*$/m, "");
    assert.deepEqual(makesNativeSound(text), [], f);
  }
  for (const planted of [
    "new Audio(src)",
    "speechSynthesis.speak(u)",
    "<audio src=x>",
    "ctx = new AudioContext()",
    'document.createElement("audio")',
    "document.createElement('audio')",
    "clip.play()",
    "clip.play(0)",
    "new Howl({ src })",
    'new Notification("hi")',
    "el instanceof HTMLMediaElement",
  ]) {
    assert.notDeepEqual(makesSound(planted), [], planted);
  }
  for (const planted of ['rodio = "0.19"', "use cpal::traits::*;", "PlaySound(p, 0, 0)", "PlaySoundW(p, None, f)", "sndPlaySoundA(p, 0)", "MessageBeep(0)", "Beep(440, 100)",
    "waveOutOpen(&mut h)", "mciSendStringW(c)", "XAudio2Create(&mut x)", "use windows::Win32::Media::Audio::*;",
    "use windows::Media::Playback::MediaPlayer;", '"Win32_Media_Audio",']) {
    assert.notDeepEqual(makesNativeSound(planted), [], planted);
  }
});

/** Rust source with its comments removed, so a comment cannot satisfy a guard. */
const stripRustComments = (src) => src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");

test("Ping plays only its embedded chimes, and only turning it on previews past the quiet check", () => {
  const code = stripRustComments(read(PING)).replace(/\s+/g, "");
  const calls = code.match(/(snd)?PlaySound[AW]?\(/g) ?? [];
  assert.deepEqual(calls, ["PlaySoundW("]);
  assert.ok(code.includes("PlaySoundW(PCWSTR(wav.as_ptr().cast()),None,SND_MEMORY|SND_ASYNC|SND_NODEFAULT,)"));
  assert.doesNotMatch(code, /SND_(FILENAME|ALIAS|RESOURCE|SYSTEM|LOOP|APPLICATION)|SND_FLAGS\(/);
  // Past that one call and its import, no other sound API.
  const rest = stripRustComments(read(PING)).replace(/\bPlaySoundW\b/g, "").replace(/Media::Audio\b/g, "");
  assert.deepEqual(makesNativeSound(rest), []);
  assert.deepEqual([...code.matchAll(/include_bytes!\("([^"]+)"\)/g)].map((m) => m[1]), [
    "../sounds/needs-you.wav",
    "../sounds/done.wav",
  ]);
  const previews = RUST.flatMap((f) => (stripRustComments(read(f)).match(/\bping::preview\(/g) ?? []).map(() => f));
  assert.deepEqual(previews, ["src-tauri/src/main.rs"]);
});

test("no animation runs forever, and every animation stops under reduced motion", () => {
  for (const f of [...CSS, ...FRONTEND]) {
    assert.equal(loopsForever(read(f)), false, f);
    assert.equal(animatesWithoutReducedMotion(read(f)), false, f);
  }
  assert.equal(loopsForever(".x { animation: pulse 1s infinite; }"), true);
  assert.equal(loopsForever("el.animate(k, { iterations: Infinity })"), true);
  assert.equal(loopsForever("/* infinite */ .x { color: red; }"), false);
  const off = "@media (prefers-reduced-motion: reduce) { .x { animation: none; } }";
  assert.equal(animatesWithoutReducedMotion(".x { animation: pulse 1s 1; }"), true);
  assert.equal(animatesWithoutReducedMotion(`.x { animation: pulse 1s 1; } ${off}`), false);
  assert.equal(animatesWithoutReducedMotion(`.x { animation: pulse 1s 1; } @media screen and (prefers-reduced-motion: reduce) { .x { animation-duration: 0s; } }`), false);
  assert.equal(animatesWithoutReducedMotion(`.x { animation: pulse 1s 1; } @media (prefers-reduced-motion: reduce) { .x { color: red; } }`), true);
  assert.equal(animatesWithoutReducedMotion(`.x { animation: pulse 1s 1; } @media (prefers-reduced-motion: reduce) { .y { animation: none; } }`), true);
  assert.equal(animatesWithoutReducedMotion(`@keyframes p { to { opacity: 0; } } ${off}`), false);
  assert.equal(animatesWithoutReducedMotion(`<style>.x { animation: pulse 1s 1; }</style>`), true);
  assert.equal(animatesWithoutReducedMotion(`<html><head><style>.x{animation:p 1s 1} @media (prefers-reduced-motion: reduce){.x{animation:none}}</style>`), false);
  assert.equal(animatesWithoutReducedMotion("const css = `.x{animation:p 1s 1} @media (prefers-reduced-motion: reduce){.x{animation:none}}`;"), false);
  assert.equal(animatesWithoutReducedMotion(`@media (prefers-reduced-motion: reduce){.x{animation:none}} .x{animation:p 1s 1}`), false);
  assert.equal(animatesWithoutReducedMotion(`.x{animation:p 1s 1} @media (not (prefers-reduced-motion: reduce)){.x{animation:none}}`), true);
});

test("every face has a license entry, and every entry a face", () => {
  assert.deepEqual(unlicensed(join(ROOT, "src/fleet/faces")), { missing: [], stale: [] });
});

test("the license check catches an unlisted face and a stale entry", () => {
  const dir = folder("faces-");
  mkdirSync(join(dir, "kourai"));
  writeFileSync(join(dir, "kourai", "puck-96.webp"), "");
  writeFileSync(join(dir, "gone.svg"), "");
  writeFileSync(
    join(dir, "LICENSES.json"),
    JSON.stringify({ "gone.svg": { source: "x", license: "" }, "old.svg": { source: "x", license: "MIT" } }),
  );
  assert.deepEqual(unlicensed(dir), { missing: ["gone.svg", "kourai/puck-96.webp"].sort(), stale: ["old.svg"] });
});

const MAIN = { label: "main", alwaysOnTop: true };
const confWith = (...extra) => ({ app: { windows: [MAIN, ...extra] } });

test("at most one extra window exists, and it is the wall", () => {
  const conf = JSON.parse(read("src-tauri/tauri.conf.json"));
  const inputs = { conf, rust: RUST.map(read), js: FRONTEND.map(read) };
  assert.deepEqual(extraWindows(inputs), ["wall"]);
  assert.equal(tooManyWindows(inputs), false);

  const wall = 'WebviewWindowBuilder::new(&app, "wall", url)';
  const other = 'WebviewWindowBuilder::new(&app, "other", url)';
  assert.equal(tooManyWindows({ conf: confWith(), rust: [wall] }), false);
  assert.equal(tooManyWindows({ conf: confWith({ label: "wall" }) }), false);
  assert.equal(tooManyWindows({ conf: confWith(), js: ['new WebviewWindow("wall", {})'] }), false);
  assert.equal(tooManyWindows({ conf: confWith(), rust: [other] }), true);
  assert.equal(tooManyWindows({ conf: confWith(), rust: [wall, wall] }), true);
  assert.equal(tooManyWindows({ conf: confWith({ label: "wall" }), rust: [wall] }), true);
  assert.equal(tooManyWindows({ conf: confWith({ label: "second" }) }), true);
  assert.equal(tooManyWindows({ conf: confWith(), rust: ["WebviewWindowBuilder::from_config(&app, cfg)"] }), true);
  assert.equal(tooManyWindows({ conf: confWith(), js: ["new WebviewWindow(label, {})"] }), true);
  assert.equal(tooManyWindows({ conf: confWith(), rust: ['WebviewWindow::builder(&app, "wall", url)'] }), false);
  assert.equal(tooManyWindows({ conf: confWith(), rust: ['WebviewWindow::builder(&app, "other", url)'] }), true);
  assert.equal(tooManyWindows({ conf: confWith(), rust: ['WindowBuilder::new(&app, "other")'] }), true);
  assert.equal(tooManyWindows({ conf: confWith(), rust: [wall, 'WindowBuilder::new(&app, "wall")'] }), true);
  assert.equal(tooManyWindows({ conf: confWith(), js: ['new WebviewWindow("x", {})'] }), true);
});

test("nothing but the configured main window is always on top", () => {
  const conf = JSON.parse(read("src-tauri/tauri.conf.json"));
  assert.deepEqual(alwaysOnTopOutsideMain({ conf, code: [...RUST, ...FRONTEND].map(read) }), []);
  assert.deepEqual(alwaysOnTopOutsideMain({ conf: confWith({ label: "wall" }), code: [] }), []);
  for (const code of [
    "w.setAlwaysOnTop(true)",
    "w.setAlwaysOnTop( true )",
    "w.setAlwaysOnTop(flag)",
    "b.always_on_top(true)",
    "w.set_always_on_top( true )",
    'WebviewWindowBuilder::new(&app, "wall", url)\n  .always_on_top(true)',
  ]) {
    assert.notDeepEqual(alwaysOnTopOutsideMain({ conf: confWith(), code: [code] }), [], code);
  }
  assert.notDeepEqual(alwaysOnTopOutsideMain({ conf: confWith({ label: "wall", alwaysOnTop: true }) }), []);
  assert.deepEqual(alwaysOnTopOutsideMain({ conf: confWith(), code: ["w.setAlwaysOnTop(false)"] }), []);
  assert.deepEqual(JSON.parse(read("src-tauri/tauri.conf.json")).app.windows.map((w) => w.label), ["main"]);
});

test("harness input never ships", async () => {
  const gitignore = read(".gitignore");
  const windows = read("scripts/build-windows.sh");
  const linux = read("scripts/build-linux.sh");
  for (const f of ["src/dev-fixture.json", "src/dev-fleet.json"]) {
    assert.match(gitignore, new RegExp(`^${f}$`, "m"), `.gitignore: ${f}`);
    assert.ok(windows.includes(`--exclude '${f}'`), `build-windows.sh: ${f}`);
    assert.ok(linux.includes(f), `build-linux.sh: ${f}`);
  }
  // The ?demo sample lives outside frontendDist, so neither build can bundle it.
  globalThis.window ??= {};
  const dist = join(ROOT, "src-tauri", JSON.parse(read("src-tauri/tauri.conf.json")).build.frontendDist);
  const demo = (await import("./fleet/feed.js")).devSnapshotUrl(false, "?demo");
  const onDisk = join(ROOT, "src", demo);
  assert.ok(existsSync(onDisk), `${demo} exists`);
  assert.ok(relative(dist, onDisk).startsWith(".."), `${demo} is outside ${dist}`);
  assert.deepEqual(filesUnder("src", [".json"]).filter((f) => /demo/.test(f)), [], "no demo snapshot under src/");
});

test("the hooks make no sound", () => {
  for (const f of SHELL) assert.doesNotMatch(read(f), /\b(paplay|aplay|afplay|espeak|ffplay|mpv|speaker-test|beep)\b/, f);
});

/** Files the guards need not read, each with its reason; a prefix ending in "/" covers a folder. */
const NOT_SCANNED = {
  "hooks/fixtures/": "recorded hook payloads, data",
  "statusline/fixtures/": "recorded status line payloads, data",
  "src-tauri/fleet/tests/fixtures/": "recorded OTLP exports, transcripts and ledger days, data",
  "src-tauri/fleet/tests/ledger_verify.rs": "runs the dev-only ledger-verify binary; a test, never in the app",
  "src-tauri/fleet/tests/voices_rules.rs": "runs keryx's own config code to compare with; a test, never in the app",
  "src/fleet/faces/": "generated portraits and their license table, data",
  "src/fleet/fonts/": "the nameplate's bundled typeface and its licence, data",
  "src/fleet/themes/": "character themes, each a voice to name and face table, data",
  "src-tauri/fleet/Cargo.toml": "scanned as a manifest",
  "hooks/test_kept.py": "the kept events' cases; a test, never installed",
  "hooks/klepsydra-wrapup.md": "the wrap-up skill's instructions, prose installed as a skill",
  "hooks/klepsydra-agy-locked.json": "agy's lock policy, data the launcher and fleet delegate pass to --settings",
  "hooks/klepsydra-agy.json": "agy's settings, data the launcher passes to --settings",
  "hooks/klepsydra-copilot.json": "Copilot's preToolUse registration for the review cap and the guards, data fleet install writes to ~/.copilot/hooks",
  "hooks/klepsydra-agent-card.md": "the agent card's text, prose built and tested by fleet/guard/agent_card.py",
  "hooks/klepsydra-engine-rules.md": "the helper rules for agy and Copilot sessions, prose",
};

/** Every file (any extension) a fleet change can add, found without the guards' own walks. */
function fleetFiles(root) {
  const all = (dir, skip = []) => {
    const abs = join(root, dir);
    if (!existsSync(abs)) return [];
    return readdirSync(abs, { recursive: true })
      .map((f) => f.split(sep).join("/"))
      .filter((f) => !skip.some((d) => f === d || f.startsWith(`${d}/`)))
      .filter((f) => statSync(join(abs, f)).isFile())
      .map((f) => `${dir}/${f}`);
  };
  const named = ["src-tauri/src/fleet.rs", "src-tauri/src/jump.rs"].filter((f) => existsSync(join(root, f)));
  const pages = all("src").filter((f) => /^src\/[^/]+\.html$/.test(f));
  return [
    ...all("src-tauri/fleet", ["target"]),
    ...all("src/fleet"),
    ...all("hooks"),
    ...all("statusline"),
    ...named,
    ...pages,
  ];
}

/** Fleet files outside `scanned` that no rule or allowlist entry excuses. */
export function unreached(root, scanned) {
  const seen = new Set(scanned);
  return fleetFiles(root).filter(
    (f) =>
      !seen.has(f) &&
      !f.endsWith(".test.js") &&
      !Object.keys(NOT_SCANNED).some((k) => (k.endsWith("/") ? f.startsWith(k) : f === k)),
  );
}

test("the guards reach every fleet source", () => {
  assert.deepEqual(unreached(ROOT, [...RUST, ...FRONTEND, ...CSS, ...SHELL, ...CARGO]), []);
  const files = fleetFiles(ROOT);
  for (const f of ["src-tauri/fleet/src/hub.rs", "src-tauri/src/fleet.rs", "src-tauri/src/jump.rs", "src/fleet/strip.js", "src/wall.html", "hooks/klepsydra-fleet.sh"]) {
    assert.ok(files.includes(f), `${f} is not enumerated`);
  }
});

test("the reach check reports a planted unscanned file and excuses a test file", () => {
  const root = folder("reach-");
  const put = (f) => {
    mkdirSync(join(root, f, ".."), { recursive: true });
    writeFileSync(join(root, f), "x\n");
  };
  const scanned = () =>
    [
      ...filesUnder("src-tauri/src", [".rs"], root),
      ...filesUnder("src-tauri/fleet/src", [".rs"], root),
      ...filesUnder("src", [".js", ".mjs", ".html"], root).filter((f) => !f.endsWith(".test.js")),
      ...filesUnder("src", [".css"], root),
      ...filesUnder("hooks", [".sh", ".conf"], root),
      ...filesUnder("statusline", [".sh"], root),
    ];
  put("src-tauri/fleet/src/ok.rs");
  put("src/fleet/zz.test.js");
  put("src-tauri/fleet/target/debug/junk.rs");
  put("hooks/fixtures/a.json");
  assert.deepEqual(unreached(root, scanned()), []);
  for (const f of ["src-tauri/fleet/src/zz.rs", "src/fleet/zz.mjs", "src/zz.html", "src/fleet/zz.ts", "hooks/zz.bash", "src-tauri/fleet/build.rs"]) put(f);
  assert.deepEqual(unreached(root, scanned()).sort(), ["hooks/zz.bash", "src-tauri/fleet/build.rs", "src/fleet/zz.ts"]);
  // Nothing scanned: every planted file is reported, the test file and fixtures are not.
  const none = unreached(root, []);
  for (const f of ["src-tauri/fleet/src/zz.rs", "src/fleet/zz.mjs", "src/zz.html", "src-tauri/fleet/src/ok.rs"]) assert.ok(none.includes(f), f);
  assert.ok(!none.some((f) => f.endsWith(".test.js") || f.includes("/target/") || f.includes("fixtures/")));
});

test("the wall's Jump passes the session id along with its name", () => {
  const src = read("src/fleet/wall.js");
  assert.match(src, /invoke\("jump_to_terminal", \{ id: button\.dataset\.id, name: button\.dataset\.name \}\)/);
});

test("the wall has a New session button that calls the launcher", () => {
  assert.match(read("src/wall.html"), /<button type="button" id="new-session" class="bar-icon primary" aria-label="New session" aria-haspopup="menu" aria-expanded="false" aria-controls="new-menu"/);
  assert.match(read("src/wall.html"), /<div id="room-toast" class="room-toast" role="status" aria-live="polite"><\/div>/);
  assert.match(read("src/fleet/wall.js"), /invoke\("launch_session"/);
  assert.match(read("src/fleet/wall.js"), /newButton\.hidden = !inTauri/);
  const html = read("src/wall.html");
  assert.ok(html.indexOf("</header>", html.indexOf('<header class="bar"')) < html.indexOf('<section id="wall"'));

  assert.match(html, /<div class="tally" role="group" aria-label="Session counts">/);
  assert.match(html, />Open terminal</);
});

/** What is wrong with how `files` ([name, text]) open the menus that `html`'s bar has. */
function menusByHand(html, files) {
  const bar = html.slice(html.indexOf('<header class="bar"'), html.indexOf("</header>", html.indexOf('<header class="bar"')));
  const menus = [...bar.matchAll(/<button[^>]*aria-haspopup="menu"[^>]*>/g)].map(([b]) => b.match(/aria-controls="([^"]+)"/)?.[1]);
  const js = files.map(([, text]) => text).join("\n");
  const wrong = menus.filter((id) => {
    const name = js.match(new RegExp(`const (\\w+) = document\\.getElementById\\("${id}"\\)`))?.[1];
    return !name || !new RegExp(`createMenuButton\\(\\{[^}]*?menu: ${name},`).test(js) || new RegExp(`\\b${name}\\.hidden = `).test(js);
  });
  return { menus, wrong, placers: files.filter(([, text]) => /\bwireMenuKeys\(/.test(text)).map(([name]) => name) };
}

test("a menu under one of the bar's buttons is opened by the one shared part (menu.js)", () => {
  const files = FRONTEND.filter((f) => f.endsWith(".js") && !f.endsWith(".test.js")).map((f) => [f, read(f)]);
  const html = read("src/wall.html");
  assert.deepEqual(menusByHand(html, files), { menus: ["more-menu", "new-menu"], wrong: [], placers: ["src/fleet/menu.js", "src/fleet/wall.js"] }, "More and the +; the wall's own call is a card's menu");
  const one = '<button id="x" aria-haspopup="menu" aria-controls="x-menu"></button></header>';
  const second = html.replace("</header>", one);
  assert.deepEqual(menusByHand(second, files).wrong, ["x-menu"], "a second one, opened by nobody");
  const hand = [...files, ["src/fleet/x.js", 'const xMenu = document.getElementById("x-menu");\nxMenu.hidden = false;']];
  assert.deepEqual(menusByHand(second, hand).wrong, ["x-menu"], "or by hand");
});

test("no code path ends a session except the undo window's expiry", () => {
  const files = FRONTEND.filter((f) => !f.endsWith(".test.js"));
  const hits = files.filter((f) => /end_session/.test(read(f)));
  assert.deepEqual(hits, ["src/fleet/end.js"], "the one command name sits in one module");
  const end = read("src/fleet/end.js");
  assert.equal((end.match(/end_session/g) ?? []).length, 1);
  // It sits inside expire(), and expire() is called from exactly one place: the timer's last tick.
  const expire = end.slice(end.indexOf("function expire("), end.indexOf("return {\n    pending"));
  assert.match(expire, /invoke\("end_session", \{ id \}\)/);
  assert.equal((end.match(/expire\(id/g) ?? []).length, 2, "its definition and its one call");
  assert.match(end, /setTimeout\(\(\) => expire\(id, \{ onSend, onDone \}\), UNDO_MS\)/, "the call is the timer that runs UNDO_MS out");
  // The wall never names the command or calls the launcher's end itself; its clicks reach only start and cancel.
  const wall = read("src/fleet/wall.js");
  assert.doesNotMatch(wall, /end_session/);
  assert.match(wall, /ender\.start\(/);
  assert.equal((wall.match(/ender\.start\(/g) ?? []).length, 1, "one place begins an end, and only the dialog's confirm reaches it");
  assert.match(wall, /function beginEnd\(id, bulk, free\) \{[^}]*ender\.start\(id,/, "inside beginEnd");
  assert.match(wall, /holds: bulk \? \(\) => readyNow\(id\) : undefined,/, "End all ready's ends each wait on their session staying ready");
  assert.match(wall, /const readyNow = \(id\) => Boolean\(request\) && isReady\(sessions\.find\(\(s\) => s\.session_id === id\), request\);/);
  assert.equal((wall.match(/beginEnd\(/g) ?? []).length, 2, "its definition and the confirm");
  // The one call sits in the dialog's close handler, past the return that anything but confirm takes.
  const close = wall.slice(wall.indexOf('dialog.addEventListener("close"'), wall.indexOf("\n});", wall.indexOf('dialog.addEventListener("close"')));
  assert.match(close, /if \(dialog\.returnValue !== "confirm"\) \{\n\s*if \(free\) settleFocus\(what\.ids\[0\], what\.opener\);\n\s*return;\n\s*\}\n\s*if \(what\.kind === "end"\) for \(const id of what\.ids\) beginEnd\(id, what\.bulk, free\);/);
  assert.equal((wall.match(/dialog\.close\("confirm"\)/g) ?? []).length, 1, "only the armed button's click closes with confirm");
  assert.doesNotMatch(wall, /returnValue = "confirm"|close\("end"\)/);
  // Two dialogs end sessions, End session… and End all ready sessions…, each from its own opener only.
  assert.equal((wall.match(/openConfirm\("end"/g) ?? []).length, 2);
  assert.match(wall, /function openEnd\(id, opener\) \{[^}]*openConfirm\("end", \[id\]/);
  assert.match(wall, /function openEndReady\(\) \{[\s\S]*?openConfirm\("end", ids,[\s\S]*?\n\}/);
  assert.equal((wall.match(/openEnd\(id, button\)/g) ?? []).length, 1, "the menu's End session… item");
  assert.equal((wall.match(/openEndReady\b/g) ?? []).length, 2, "its definition and its button's click");
  assert.match(wall, /endReadyButton\.addEventListener\("click", openEndReady\)/);
  assert.equal((wall.match(/confirmFor = \{/g) ?? []).length, 1, "the dialog's target is set in openConfirm alone");
  assert.doesNotMatch(wall, /\bautofocus\b/);
  const endDialog = read("src/wall.html").match(/<dialog id="end-dialog"[\s\S]*?<\/dialog>/)[0];
  assert.doesNotMatch(endDialog, /autofocus/, "the ledger heading may take focus; the end dialog's buttons never");
});

test("the actions menu button and the confirm dialog follow their ARIA patterns", () => {
  const html = read("src/wall.html");
  assert.match(html, /<button type="button" class="menu" aria-haspopup="menu" aria-expanded="false" hidden>/);
  assert.match(html, /<div id="session-menu" class="session-menu" role="menu" hidden>/);
  assert.match(html, /<dialog id="end-dialog" class="end-dialog" role="alertdialog" aria-labelledby="end-title" aria-describedby="end-text">/);
  const order = html.indexOf('class="end-cancel"') < html.indexOf('class="end-confirm"');
  assert.ok(order, "Cancel comes first");
  assert.match(read("src/fleet/wall.js"), /dialog\.showModal\(\);\n\s*endCancel\.focus\(\)/, "Cancel takes focus when it opens");
  assert.ok(!/\u2014/.test(html), "no em-dash in the page's copy");
});

test("the CSP lets images, and nothing else, come from a data URL", () => {
  const csp = JSON.parse(read("src-tauri/tauri.conf.json")).app.security.csp;
  const directives = Object.fromEntries(csp.split(";").map((d) => d.trim().split(/\s+/)).map(([k, ...v]) => [k, v]));
  assert.deepEqual(directives["default-src"], ["'self'"]);
  assert.deepEqual(directives["img-src"], ["'self'", "data:"], "the medallion faces are data URLs");
  for (const [k, v] of Object.entries(directives)) if (k !== "img-src") assert.ok(!v.includes("data:"), k);
  assert.deepEqual(directives["media-src"], ["'self'", "blob:"], "a reply clip plays from an object URL");
  for (const [k, v] of Object.entries(directives)) if (k !== "media-src") assert.ok(!v.includes("blob:"), k);
  // Without these, Tauri's IPC falls back to postMessage and reply_clip's bytes arrive as numbers.
  assert.deepEqual(directives["connect-src"], ["'self'", "ipc:", "http://ipc.localhost"], "Tauri's IPC endpoints, from its CSP docs");
});

test("the demo feed is never reachable inside the app", async () => {
  globalThis.window ??= {};
  const { devSnapshotUrl } = await import("./fleet/feed.js");
  for (const search of ["?demo", "?demo=1&focus=x", ""]) assert.equal(devSnapshotUrl(true, search), null, search);
  assert.equal(devSnapshotUrl(false, "?demo"), "../scripts/fixtures/fleet-demo.json");
  assert.equal(devSnapshotUrl(false, "?focus=x"), "./dev-fleet.json");
  const feed = read("src/fleet/feed.js");
  assert.equal(feed.match(/fleet-demo\.json/g).length, 1, "one way to the demo");
  const { demoCount } = await import("./fleet/feed.js");
  assert.equal(demoCount("?demo=8"), 8);
  for (const search of ["?demo", "?demo=0", "?demo=-2", "?demo=x", "?demo=2.5", ""]) assert.equal(demoCount(search), Infinity, search);
  assert.match(feed, /devSnapshotUrl\(inTauri, location\.search\)/);
});

test("wall buttons disable by aria-disabled, never by the disabled property, and paint leaves the note alone", () => {
  const src = read("src/fleet/wall.js");
  assert.deepEqual(src.match(/^.*\.disabled\s*=.*$/gm) ?? [], []);
  const paint = src.slice(src.indexOf("function paint("), src.indexOf("\nfunction render("));
  assert.ok(paint.length > 100, "paint found");
  assert.doesNotMatch(paint, /note/);
});

test("Open terminal's disabled reason shows as text in the footer, apart from the note", () => {
  const html = read("src/wall.html");
  const footer = html.slice(html.indexOf('<footer class="actions">'), html.indexOf("</footer>"));
  assert.match(footer, /<span class="why"( [^>]*)?><\/span>/, "a footer element of its own");
  assert.doesNotMatch(footer, /class="note why"|class="why note"/);
  const src = read("src/fleet/wall.js");
  const paint = src.slice(src.indexOf("function paint("), src.indexOf("\nfunction render("));
  assert.match(paint, /show\(el\.querySelector\("\.why"\), c\.jump\.why\)/, "painted as text from the card");
  assert.match(paint, /setTip\(jump, c\.jump\.why\)/, "its tooltip says it too");
  assert.match(read("src/fleet/wall.css"), /\.actions \.why \{[^}]*font-size/);
});

test("the wall slides a reorder inside a feature-detected view transition, else updates directly", () => {
  const src = read("src/fleet/wall.js");
  assert.match(src, /matchMedia\("\(prefers-reduced-motion: reduce\)"\)\.matches/);
  assert.match(src, /typeof document\.startViewTransition === "function"/);
  assert.match(src, /document\.startViewTransition\(\(\) => sync\(\)\)/);
  assert.match(src, /shouldSlide\(was,/);
  assert.match(src, /style\.viewTransitionName = c\.orchestrator \? PINNED_TRANSITION : transitionName\(c\.id\)/, "whoever holds the role is one box, so a handover crossfades in it");
  assert.match(src, /started\.has\(el\.dataset\.key\) && !reducedMotion\(\)/, "no pulse class under reduced motion");
  assert.match(src, /startedNeeding\(/);
});

test("the compact card's +N chip names its repos in its accessible name and on hover", () => {
  assert.match(read("src/wall.html"), /<span class="also-more" role="img" hidden><\/span>/);
  const src = read("src/fleet/wall.js");
  assert.match(src, /show\(more, c\.alsoChip\?\.text\)/);
  assert.match(src, /setTip\(more, c\.alsoChip\?\.label\)/);
  assert.match(src, /more\.setAttribute\("aria-label", c\.alsoChip\.label\)/);
});

test("with no ring key on the bar, the ring explains its arcs on hover and the crew line counts them for screen readers (#248)", () => {
  const html = read("src/wall.html");
  assert.doesNotMatch(html, /class="ring-key"/);
  assert.match(html, /<svg class="ring"[^>]* data-tip="Background work: one arc per subagent \(thick\) or shell \(thin\)">/);
  assert.match(read("src/fleet/wall.css"), /\.card:not\(\.open-text\) \.crew-line \{ position: absolute;[^}]*clip-path: inset\(50%\)/, "visually hidden, still read");
});

test("the ledger sample is never reachable inside the app, and the drawer reads the ledger through one command", async () => {
  globalThis.window ??= {};
  const feed = await import("./fleet/feed.js");
  for (const search of ["?demo", "?demo=1", ""]) assert.equal(feed.demoLedgerUrl(true, search), null, search);
  assert.equal(feed.demoLedgerUrl(false, "?demo"), "../scripts/fixtures/ledger-demo.json");
  assert.equal(feed.demoLedgerUrl(false, "?focus=x"), null, "only with ?demo");
  const src = read("src/fleet/feed.js");
  assert.equal(src.match(/ledger-demo\.json/g).length, 1, "one way to the ledger sample");
  assert.match(src, /invoke\("ledger_today", \{ session \}\)/);
  assert.ok(existsSync(join(ROOT, "scripts/fixtures/ledger-demo.json")));
});

test("each side drawer is an empty dialog that sidepanel.js draws, opened from its icon or its tab", () => {
  const html = read("src/wall.html");
  // Its header, close, edge and body are the module's alone: the page writes none of them.
  for (const [id, cls] of [["needs", ""], ["ledger", ' class="ledger"'], ["work", ' class="ledger work"']]) assert.ok(html.includes(`<dialog id="${id}"${cls}></dialog>`), id);
  assert.match(html, /<button type="button" id="ledger-open" class="bar-icon" aria-label="Ledger" aria-controls="ledger" aria-expanded="false" data-tip="Ledger"><svg /);
  for (const [id, name] of [["needs", "Needs you"], ["ledger", "Ledger"]]) {
    assert.match(html, new RegExp(`</dialog>\\s*<button type="button" id="${id}-tab" class="side-tab" aria-label="Open ${name}" aria-controls="${id}"[^>]*>${name}</button>`), `${name}'s tab, outside its dialog`);
  }
  assert.equal(html.match(/class="side-tab"/g).length, 2, "the others open from the bar, where their icon always is");
  const drawer = read("src/fleet/drawer.js");
  assert.match(drawer, /createSidePanel\(\{\s*name: "ledger"/, "the shared side panel, not a copy");
  assert.match(drawer, /returnTo: \(\) => \[opener, button, standIn\]\.find\(usable\) \?\? button/, "focus returns to the opener, else the button, else what holds it (Today's More)");
  assert.match(read("src/fleet/sidepanel.js"), /dialog\.showModal\(\)/, "modal below the dock width and in full, so the wall behind it is inert");
  assert.doesNotMatch(drawer, /innerHTML|insertAdjacentHTML|href|<a\b|https?:/, "text nodes only, and no link to follow");
});

test("the side panel module writes no markup, and the Ledger runs on it", () => {
  const side = "src/fleet/sidepanel.js";
  assert.ok(FRONTEND.includes(side), `${side} is scanned`);
  assert.deepEqual(writesMarkup(read(side)), [], side);
  // One implementation: the snap and text-size code lives in sidepanel.js alone, the handle's in grip.js.
  for (const f of ["src/fleet/queuepanel.js", "src/fleet/drawer.js", "src/fleet/wall.js"]) {
    assert.doesNotMatch(read(f), /setPointerCapture|function separatorKey|function snap\(|TEXT_SIZES\s*=|matchMedia\(`\(min-width/, f);
  }
});

test("the dialog's End is off for ARM_MS after every opening, and an off End closes nothing", () => {
  const wall = read("src/fleet/wall.js");
  const open = wall.slice(wall.indexOf("function openConfirm("), wall.indexOf("const listOf"));
  assert.equal((wall.match(/\.showModal\(\)/g) ?? []).length, 2, "the confirm's and the portrait's: every confirm opens through openConfirm");
  assert.equal((wall.match(/portrait\.showModal\(\)/g) ?? []).length, 1);
  assert.match(open, /setOff\(endConfirm, true\);\s*clearTimeout\(armTimer\);\s*armTimer = setTimeout\(\(\) => setOff\(endConfirm, false\), ARM_MS\);\s*openedAt = performance\.now\(\);\s*dialog\.showModal\(\)/);
  assert.match(wall, /const armed = \(e\) => endConfirm\.getAttribute\("aria-disabled"\) !== "true" && e\.timeStamp - openedAt >= ARM_MS;/);
  assert.match(wall, /endConfirm\.addEventListener\("click", \(e\) => \{\s*if \(armed\(e\)\) dialog\.close\("confirm"\);/);
});

// wrapup.rs route() as data: {table: status -> [in_fleet, outside] route,
// afterTurn: the same pair for a working session whose turn is over}.
function rustRoutes(wrapupRs = read("src-tauri/fleet/src/wrapup.rs")) {
  const variants = read("src-tauri/fleet/src/view.rs").match(/pub enum Status \{([^}]*)\}/)[1].match(/\w+/g);
  const body = wrapupRs.match(
    /pub fn route\(status: Status, reason: Option<&str>, in_fleet: bool\) -> Option<Route> \{\s*let after_turn = status == Status::Working && reason == Some\(AFTER_TURN\);\s*match status \{([^}]*)\}/,
  )[1];
  const lines = body.split("\n").map((l) => l.trim()).filter(Boolean);
  const arms = lines.map((l) => {
    const m = l.match(/^((?:Status::\w+)(?: \| Status::\w+)*)(?: if (after_turn && in_fleet|after_turn|in_fleet))? => (None|Some\(Route::(\w+)\)),$/);
    assert.ok(m, `an arm the guard cannot read: ${l}`);
    const guard = m[2] ?? "";
    return { statuses: m[1].match(/Status::(\w+)/g).map((v) => v.slice(8)), afterTurn: guard.includes("after_turn"), fleetOnly: guard.includes("in_fleet"), route: m[4] ?? null };
  });
  const snake = (v) => v.replace(/[A-Z]/g, (c, i) => (i ? "_" : "") + c.toLowerCase());
  const pick = (v, afterTurn) =>
    [true, false].map((fleet) => {
      const arm = arms.find((a) => a.statuses.includes(v) && (!a.afterTurn || afterTurn) && (!a.fleetOnly || fleet));
      assert.ok(arm, `${v} has no arm`);
      return arm.route && snake(arm.route);
    });
  const table = {};
  for (const v of variants) table[snake(v)] = pick(v, false);
  return { table, afterTurn: pick("Working", true) };
}

test("the wall's route preview is wrapup.rs route(), arm for arm", async () => {
  const { AFTER_TURN, AFTER_TURN_ROUTES, ROUTES, route } = await import("./fleet/wrapup.js");
  const rust = rustRoutes();
  assert.deepEqual(Object.keys(ROUTES).sort(), Object.keys(rust.table).sort(), "one entry per Status");
  assert.deepEqual(ROUTES, rust.table);
  assert.deepEqual(AFTER_TURN_ROUTES, rust.afterTurn, "a working session idle at its prompt");
  for (const [status, [inside, outside]] of Object.entries(rust.table)) {
    assert.equal(route(status, true), inside, status);
    assert.equal(route(status, false), outside, status);
    // Only a working session's reason changes its route.
    const bg = status === "working" ? rust.afterTurn : [inside, outside];
    assert.deepEqual([route(status, true, AFTER_TURN), route(status, false, AFTER_TURN)], bg, `${status} with work out`);
  }
  const rs = read("src-tauri/fleet/src/wrapup.rs");
  assert.equal(rs.match(/pub const AFTER_TURN: &str = "([^"]+)";/)[1], AFTER_TURN);
  assert.match(read("hooks/klepsydra-fleet.sh"), new RegExp(`\\{state: "working", reason: "${AFTER_TURN}"\\}`), "the reason the fleet hook writes");
  assert.match(read("src-tauri/fleet/src/view.rs"), new RegExp(`f\\.reason\\.as_deref\\(\\) == Some\\("${AFTER_TURN}"\\)`), "and the reader keeps");
  const window = rs.match(/pub const WINDOW: i64 = (\d+);/);
  assert.equal((await import("./fleet/wrapup.js")).WINDOW_S, Number(window[1]), "the confirm's minutes are the reader's window");
  const shown = rs.match(/pub const SHOWN_AFTER: i64 = (\d+);/);
  assert.match(read("hooks/klepsydra-wrapup.sh"), new RegExp(`^SHOWN_AFTER=${shown[1]} `, "m"), "the script takes late reports as long as the wall shows the request");
});

test("the route guard sees a changed arm, and refuses one it cannot read", async () => {
  const { AFTER_TURN_ROUTES, ROUTES } = await import("./fleet/wrapup.js");
  const rs = read("src-tauri/fleet/src/wrapup.rs");
  const typed = "Status::Done | Status::New | Status::Error if in_fleet => Some(Route::Type),";
  const idle = "Status::Working if after_turn && in_fleet => Some(Route::Type),";
  assert.ok(rs.includes(typed) && rs.includes(idle), "the arms to plant against");
  const same = (r) => JSON.stringify(r.table) === JSON.stringify(ROUTES) && JSON.stringify(r.afterTurn) === JSON.stringify(AFTER_TURN_ROUTES);
  for (const [arm, planted] of [
    [typed, typed.replace(" | Status::Error", "")],
    [typed, typed.replace(" if in_fleet", "")],
    [typed, typed.replace("Route::Type", "Route::ByHand")],
    [idle, idle.replace("Route::Type", "Route::TurnEnd")],
    [idle, idle.replace(" && in_fleet", "")],
    [idle, ""],
  ]) {
    assert.ok(!same(rustRoutes(rs.replace(arm, planted))), planted || `${arm} removed`);
  }
  assert.throws(() => rustRoutes(rs.replace("Status::Ended => None,", "_ => None,")), /cannot read/);
});

test("the wrap-up line and the confirm's lists go in as text", () => {
  const wall = read("src/fleet/wall.js");
  const paint = wall.slice(wall.indexOf("function paint("), wall.indexOf("\nfunction render("));
  assert.match(paint, /show\(wrap, c\.wrapup\?\.text\)/, "the reason is session-written: textContent only");
  assert.doesNotMatch(read("src/fleet/wrapup.js"), /innerHTML|insertAdjacentHTML/);
  const open = wall.slice(wall.indexOf("function openConfirm("), wall.indexOf("const endable"));
  assert.doesNotMatch(open, /innerHTML|insertAdjacentHTML/);
  assert.match(read("src/wall.html"), /<div id="room-toast" class="room-toast" role="status" aria-live="polite"><\/div>/);
  assert.doesNotMatch(wall + read("src/wall.html"), /start_wrapup|wrapup-open/, "nothing on the wall starts a wrap-up (#1090)");
});

test("the wrap-up sample is never reachable inside the app, and only with ?demo", async () => {
  globalThis.window ??= {};
  const feed = await import("./fleet/feed.js");
  for (const search of ["?demo&wrapup", "?demo=8&wrapup", "?wrapup", ""]) assert.equal(feed.demoWrapupUrl(true, search), null, search);
  assert.equal(feed.demoWrapupUrl(false, "?demo&wrapup"), "../scripts/fixtures/wrapup-demo.json");
  for (const search of ["?wrapup", "?demo", "?focus=x"]) assert.equal(feed.demoWrapupUrl(false, search), null, search);
  assert.equal(read("src/fleet/feed.js").match(/wrapup-demo\.json/g).length, 1, "one way to the sample");
  const sample = JSON.parse(read("scripts/fixtures/wrapup-demo.json"));
  const merged = feed.withWrapup({ sessions: [{ session_id: "demo-2-af_bella" }, { session_id: "x" }] }, sample);
  assert.deepEqual(merged.wrapup, sample.request);
  assert.deepEqual(merged.sessions, [{ session_id: "demo-2-af_bella", wrapup: sample.answers["demo-2-af_bella"] }, { session_id: "x" }]);
  assert.deepEqual(feed.withWrapup({ sessions: [] }, null), { sessions: [] }, "no sample, no change");
  const ids = new Set(JSON.parse(read("scripts/fixtures/fleet-demo.json")).sessions.map((s) => s.session_id));
  for (const id of Object.keys(sample.answers)) assert.ok(ids.has(id), `${id} is a demo session`);
});

// Windows Firewall prompts once per executable path that listens beyond loopback,
// and every staged test build is a new path. Every listen goes through
// receiver.rs's bind, which refuses an address beyond loopback first.
const LISTENS = /\blisten\s*\(|\bTcpListener::bind\b|\bUdpSocket\b|\bTcpSocket\b|\bTcpListener\s+as\b/;

/** The text of `fn name(` up to its matching brace; null when absent. */
function fnBody(text, name) {
  const start = text.indexOf(`fn ${name}(`);
  if (start < 0) return null;
  let depth = 0;
  for (let i = text.indexOf("{", start); i < text.length; i++) {
    if (text[i] === "{") depth++;
    else if (text[i] === "}" && --depth === 0) return [start, i + 1];
  }
  return null;
}

/** `file:line` of each way to listen outside receiver.rs's bind, or a bind that listens before its loopback check. */
export function strayListeners(files) {
  const bad = [];
  for (const [file, raw] of files) {
    const text = raw.replace(/\r\n/g, "\n");
    const body = file.endsWith("fleet/src/receiver.rs") ? fnBody(text, "bind") : null;
    if (file.endsWith("fleet/src/receiver.rs")) {
      const code = body ? text.slice(...body) : "";
      const check = code.indexOf("is_loopback()");
      const listens = [...code.matchAll(/\b(\w+)\s*\.listen\s*\(/g)];
      const bound = code.match(/\b(\w+)\.bind\(&addr\b/)?.[1];
      const one = listens.length === 1 && listens[0][1] === bound && code.match(/\blisten\s*\(/g).length === 1;
      if (check < 0 || !one || check > listens[0].index) bad.push(`${file}:bind`);
    }
    let offset = 0;
    for (const [i, line] of text.split("\n").entries()) {
      const inside = body && offset >= body[0] && offset < body[1];
      if (LISTENS.test(line) && !inside) bad.push(`${file}:${i + 1}`);
      offset += line.length + 1;
    }
  }
  return bad;
}

test("a sign-in's log quotes nothing a tool says: its one starter asks for that, and every sign-in goes through it (#972)", () => {
  const rust = read(LAUNCHER);
  const body = (name) => rust.match(new RegExp(`\\nfn ${name}\\(|\\npub fn ${name}\\(`)) && rust.split(new RegExp(`\\n(?:pub )?fn ${name}\\(`))[1].split("\n}\n")[0];
  assert.match(body("signin_process"), /^[^\n]*\{\n    started\(cmd, false\)$/);
  for (const name of ["signin_started", "signin_of"]) {
    assert.match(body(name), /signin_process\(cmd\)/, name);
    assert.doesNotMatch(body(name), /[^_]started\(/, name);
  }
  assert.match(body("signin_call"), /signin_word\(&said\)/, "what a verb answered reaches the log only as a word");
});

test("a row that waits for a check gets one: after every sign-in, and after a sign-out, again where that did not answer (#972)", () => {
  const rust = read("src-tauri/src/signin.rs");
  const body = (name) => rust.split(new RegExp(`\\n(?:pub )?(?:async )?fn ${name}\\(`))[1].split("\n}\n")[0];
  assert.match(body("follow"), /\n    check\(app\);$/);
  assert.match(body("sign_out"), /b\.left\(&key\)\);\n    if said\.is_err\(\) \{[^}]*sleep\(LATE\);\n\s+check\(&app\);[\s\S]*\|\| check\(&app\)\)\.await;\n    said$/);
  assert.match(body("signin_start"), /b\.not_started\(&key, run\)/);
});

test("nothing under src-tauri listens except through the loopback-only bind", () => {
  const rust = filesUnder("src-tauri", [".rs"]).filter((f) => !f.startsWith("src-tauri/target/"));
  assert.ok(rust.includes("src-tauri/fleet/src/receiver.rs"), "the receiver is scanned");
  assert.ok(rust.includes("src-tauri/build.rs") && rust.some((f) => f.startsWith("src-tauri/fleet/tests/")));
  assert.deepEqual(strayListeners(rust.map((f) => [f, read(f)])), []);
});

test("the listen check catches each way to listen elsewhere, and a bind that skips the loopback check", () => {
  const recv = "src-tauri/fleet/src/receiver.rs";
  const bind = "fn bind(addr: A) -> R {\n    if !addr.ip().is_loopback() {\n        return e;\n    }\n    let probe = socket()?;\n    bind_wildcard(&probe, 1)?;\n    s.bind(&addr.into())?;\n    s.listen(128)?;\n}\n";
  const check = (file, text) => strayListeners([[file, text]]);
  assert.deepEqual(check(recv, bind), []);
  assert.deepEqual(check(recv, bind.replace(/\r?\n/g, "\r\n")), [], "a CRLF checkout reads alike");
  assert.deepEqual(check(recv, bind.replace("is_loopback", "is_private")), [`${recv}:bind`]);
  assert.deepEqual(check(recv, bind.replace("    s.listen", "    probe.listen(1)?;\n    s.listen")), [`${recv}:bind`], "the wildcard probe never listens");
  assert.deepEqual(check(recv, bind.replace("s.listen", "probe.listen")), [`${recv}:bind`], "only the socket bound to addr listens");
  assert.deepEqual(check(recv, `${bind}fn other() {\n    probe.listen(1)?;\n}\n`), [`${recv}:11`]);
  assert.deepEqual(check("x.rs", "use std::net::TcpListener as Tl;"), ["x.rs:1"]);
  assert.deepEqual(check("x.rs", "unsafe { WinSock::listen(sock, 1) };"), ["x.rs:1"]);
  assert.deepEqual(check("x.rs", 'let l = TcpListener::bind("0.0.0.0:0")?;'), ["x.rs:1"]);
  assert.deepEqual(check("x.rs", "let u = UdpSocket::bind(addr)?;"), ["x.rs:1"]);
  assert.deepEqual(check("x.rs", "let t = TcpSocket::new_v4()?;"), ["x.rs:1"]);
  assert.deepEqual(check("x.rs", "Socket::listen(&probe, 1)?;"), ["x.rs:1"]);
  assert.deepEqual(check("x.rs", "probe\n    .listen(1)?;"), ["x.rs:2"]);
});

// The Queue panel renders a file other programs write. Its modules build
// elements and text nodes only: no markup, no address to follow, no script.
const QUEUE_RENDER = [
  "src/fleet/markdown.js",
  "src/fleet/queue.js",
  "src/fleet/queuepanel.js",
  "src/fleet/needs.js",
  "src/fleet/rooms.js",
  "src/fleet/chatview.js",
  "src/fleet/sessionview.js",
];
const MARKUP = [
  /\binnerHTML\b/,
  /\bouterHTML\b/,
  /insertAdjacentHTML/,
  /document\.write/,
  /createContextualFragment/,
  /\bDOMParser\b/,
  /\.href\s*=/,
  /\.src\s*=/,
  /setAttribute\(\s*["'`](href|src|srcdoc|style|on\w*)["'`]/i,
  /createElement\(\s*["'`](a|img|script|iframe|object|embed|link|style)["'`]/i,
  /\bwindow\.open\(|\blocation\s*=|location\.(assign|replace)\(/,
  /\.render\(\s*tokens|md\.render(Inline)?\(/,
];
export const writesMarkup = (text) => MARKUP.filter((re) => re.test(text)).map(String);

test("the queue renderer never writes markup, follows an address or uses markdown-it's HTML renderer", () => {
  for (const f of QUEUE_RENDER) {
    assert.ok(FRONTEND.includes(f), `${f} is scanned`);
    const text = f === "src/fleet/sessionview.js" ? read(f).replace("mark.innerHTML = c.badge;", "") : read(f);
    assert.deepEqual(writesMarkup(text), [], f);
  }
  assert.equal(read("src/fleet/sessionview.js").match(/innerHTML/g).length, 1, "only the constant status badge");
  for (const planted of [
    "el.innerHTML = text",
    "el.outerHTML = x",
    'el.insertAdjacentHTML("beforeend", x)',
    "document.write(x)",
    "range.createContextualFragment(x)",
    "new DOMParser()",
    "a.href = url",
    "img.src = url",
    'el.setAttribute("href", url)',
    "el.setAttribute('onclick', x)",
    'el.setAttribute("style", x)',
    'document.createElement("a")',
    "document.createElement('script')",
    "window.open(url)",
    "location = url",
    "location.assign(url)",
    "md.render(text)",
  ]) {
    assert.notDeepEqual(writesMarkup(planted), [], planted);
  }
  assert.deepEqual(writesMarkup('b.setAttribute("aria-label", name); el.textContent = t; doc.createElement("pre")'), []);
  const html = read("src/wall.html");
  // The queue file folds under the Agents wall; the Needs you room is its own section.
  const file = html.slice(html.indexOf('<section id="queue-file"'), html.indexOf("</section>", html.indexOf('<section id="queue-file"')));
  assert.match(file, /^<section id="queue-file" class="queue-file" aria-labelledby="queue-file-title" hidden>/);
  assert.equal(file.match(/class="queue-content\b/g).length, 1);
  const room = html.slice(html.indexOf('<section id="needs-room"'), html.indexOf("</section>", html.indexOf('<section id="needs-room"')));
  assert.match(room, /aria-labelledby="needs-page-title"/);
  for (const part of [file, room]) assert.doesNotMatch(part, /<a\b|href|\u2014/);
});

test("the queue sample is never reachable inside the app, and the panel reads the file through one command", async () => {
  globalThis.window ??= {};
  const { demoQueueUrl } = await import("./fleet/queuepanel.js");
  for (const search of ["?demo", "?demo=1", ""]) assert.equal(demoQueueUrl(true, search), null, search);
  assert.equal(demoQueueUrl(false, "?demo"), "../scripts/fixtures/queue-demo.md");
  assert.equal(demoQueueUrl(false, "?focus=x"), null, "only with ?demo");
  const { LISTS } = await import("./fleet/queuepanel.js");
  assert.equal(LISTS.needs.sample(false, "?demo"), "../scripts/fixtures/needs-demo.md");
  for (const [app, search] of [[true, "?demo"], [false, ""]]) assert.equal(LISTS.needs.sample(app, search), null, `${app} ${search}`);
  const src = read("src/fleet/queuepanel.js");
  assert.match(src, /const url = sample\(inTauri, location\.search\);/);
  assert.equal(src.match(/queue-demo\.md/g).length, 1, "one way to the sample");
  assert.equal(src.match(/needs-demo\.md/g).length, 1, "one way to the Needs you sample");
  assert.match(src, /follow\(command, onMessage\)/);
  for (const cmd of ["queue_subscribe", "needs_subscribe"]) {
    const hits = FRONTEND.filter((f) => new RegExp(cmd).test(read(f)));
    assert.deepEqual(hits, ["src/fleet/queuepanel.js"], cmd);
  }
  const dist = join(ROOT, "src-tauri", JSON.parse(read("src-tauri/tauri.conf.json")).build.frontendDist);
  for (const f of ["queue-demo.md", "needs-demo.md"]) {
    assert.ok(relative(dist, join(ROOT, "scripts/fixtures", f)).startsWith(".."), `${f} outside the bundle`);
  }
});

/** Files under a vendor dir that differ from its VENDOR.json: unlisted, missing, or a hash that drifted. */
export function vendorDrift(dir) {
  const manifest = JSON.parse(readFileSync(join(dir, "VENDOR.json"), "utf8"));
  const listed = manifest.files ?? {};
  const onDisk = readdirSync(dir).filter((f) => f !== "VENDOR.json");
  const sha = (f) => createHash("sha256").update(readFileSync(join(dir, f))).digest("hex");
  return {
    unlisted: onDisk.filter((f) => !(f in listed)).sort(),
    missing: Object.keys(listed).filter((f) => !onDisk.includes(f)).sort(),
    drifted: Object.keys(listed).filter((f) => onDisk.includes(f) && sha(f) !== listed[f].sha256).sort(),
  };
}

test("every vendored file is the pinned upstream file, byte for byte, with its licence", () => {
  const vendor = join(ROOT, "src/vendor");
  const libs = readdirSync(vendor);
  assert.deepEqual(libs, ["markdown-it"]);
  for (const lib of libs) {
    const dir = join(vendor, lib);
    assert.deepEqual(vendorDrift(dir), { unlisted: [], missing: [], drifted: [] }, lib);
    const m = JSON.parse(readFileSync(join(dir, "VENDOR.json"), "utf8"));
    assert.match(m.version, /^\d+\.\d+\.\d+$/, "an exact version");
    assert.ok(m.source.endsWith(`-${m.version}.tgz`), "the source is that version's tarball");
    assert.match(m.integrity, /^sha512-/);
    assert.ok("LICENSE" in m.files, "its licence ships with it");
  }
  const banner = read("src/vendor/markdown-it/markdown-it.esm.min.mjs").split("\n")[0];
  assert.equal(banner, "/*! markdown-it 15.0.3 https://github.com/markdown-it/markdown-it @license MIT */");
  assert.match(read("src/fleet/markdown.js"), /from "\.\.\/vendor\/markdown-it\/markdown-it\.esm\.min\.mjs";/);
});

test("the vendor check catches an edited, an added and a removed file", () => {
  const dir = folder("vendor-");
  writeFileSync(join(dir, "lib.mjs"), "export default 1;\n");
  writeFileSync(join(dir, "LICENSE"), "MIT\n");
  const sha = (t) => createHash("sha256").update(t).digest("hex");
  const manifest = { files: { "lib.mjs": { sha256: sha("export default 1;\n") }, LICENSE: { sha256: sha("MIT\n") } } };
  writeFileSync(join(dir, "VENDOR.json"), JSON.stringify(manifest));
  assert.deepEqual(vendorDrift(dir), { unlisted: [], missing: [], drifted: [] });
  writeFileSync(join(dir, "lib.mjs"), "export default 2;\n");
  writeFileSync(join(dir, "extra.mjs"), "");
  assert.deepEqual(vendorDrift(dir), { unlisted: ["extra.mjs"], missing: [], drifted: ["lib.mjs"] });
  manifest.files["gone.mjs"] = { sha256: sha("") };
  writeFileSync(join(dir, "VENDOR.json"), JSON.stringify(manifest));
  assert.deepEqual(vendorDrift(dir).missing, ["gone.mjs"]);
});

test("the water clock's private extraction is ignored wherever it is written", async () => {
  const { execFileSync } = await import("node:child_process");
  const paths = [
    "fleet-day.local.json",
    "docs/mockups/2026-12-01-water-clock/fleet-day.local.json",
    "docs/mockups/2026-12-01-water-clock/data/fleet-day.local.json",
    "docs/mockups/2026-12-01-water-clock/streams/data/fleet-day.local.json",
    "docs/mockups/2026-12-01-water-clock/data/.fleet-day.k3j9x_q.local.json",
  ];
  const out = execFileSync("git", ["check-ignore", "--no-index", ...paths], { cwd: ROOT, encoding: "utf8" });
  assert.deepEqual(out.trim().split("\n"), paths);
});

test("the water clock's extraction refuses to write where git would track it, and writes where git ignores it", async () => {
  const { spawnSync } = await import("node:child_process");
  const { rmSync } = await import("node:fs");
  const dir = join(ROOT, "docs/mockups/2026-12-01-water-clock/data");
  const write = (out) =>
    spawnSync("python3", ["-I", "-c", "import importlib.util,sys;s=importlib.util.spec_from_file_location('x',sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);m.write_private(sys.argv[2],{'v':1})", join(dir, "extract.py"), out], { encoding: "utf8" });
  const leak = join(dir, `leak-${process.pid}.json`);
  const r = write(leak);
  assert.notEqual(r.status, 0, "a tracked name is refused");
  assert.match(r.stderr, /refusing to write/);
  assert.equal(existsSync(leak), false, "and nothing is left behind");
  const ok = join(dir, `guard-${process.pid}.local.json`);
  try {
    assert.equal(write(ok).status, 0);
    assert.equal(readFileSync(ok, "utf8"), '{"v":1}');
    assert.deepEqual(readdirSync(dir).filter((f) => f.startsWith(".fleet-day.")), [], "no temp file stays");
  } finally {
    rmSync(ok, { force: true });
  }
  // A tracked file is refused even under a name the ignore rules match (git add -f).
  const repo = mkdtempSync(join(tmpdir(), "klepsydra-forced-"));
  try {
    const git = (...args) => spawnSync("git", ["-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.com", ...args], { encoding: "utf8" });
    git("init", "-q");
    writeFileSync(join(repo, ".gitignore"), "*.local.json\n");
    writeFileSync(join(repo, "forced.local.json"), "{}");
    git("add", "-f", "forced.local.json", ".gitignore");
    const forced = write(join(repo, "forced.local.json"));
    assert.notEqual(forced.status, 0, "a force-added *.local.json is still tracked");
    assert.equal(readFileSync(join(repo, "forced.local.json"), "utf8"), "{}", "and is left as it was");
    assert.equal(write(join(repo, "fresh.local.json")).status, 0, "an ignored, untracked name is written");
    // git's own variables cannot point the check elsewhere.
    const env = (extra) => ({ ...process.env, ...extra });
    const withEnv = (out, extra) =>
      spawnSync("python3", ["-I", "-c", "import importlib.util,sys;s=importlib.util.spec_from_file_location('x',sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);m.write_private(sys.argv[2],{'v':1})", join(dir, "extract.py"), out], { encoding: "utf8", env: env(extra) });
    const viaDir = withEnv(join(repo, "plain.json"), { GIT_DIR: "/nonexistent" });
    assert.notEqual(viaDir.status, 0, "GIT_DIR does not make a repo look like no repo");
    assert.match(viaDir.stderr, /git would track it/);
    const viaIndex = withEnv(join(repo, "forced.local.json"), { GIT_INDEX_FILE: join(repo, "no-index") });
    assert.notEqual(viaIndex.status, 0, "GIT_INDEX_FILE does not untrack a file");
    assert.match(viaIndex.stderr, /git would track it/);
    // Git that cannot answer refuses: a junk .git, or no git at all.
    const junk = mkdtempSync(join(tmpdir(), "klepsydra-junk-"));
    try {
      writeFileSync(join(junk, ".git"), "not a gitdir\n");
      const r1 = write(join(junk, "x.local.json"));
      assert.notEqual(r1.status, 0);
      assert.match(r1.stderr, /could not check/);
      const { symlinkSync } = await import("node:fs");
      const py = spawnSync("sh", ["-c", "command -v python3"], { encoding: "utf8" }).stdout.trim();
      mkdirSync(join(junk, "bin"));
      symlinkSync(py, join(junk, "bin", "python3"));
      const r2 = withEnv(join(repo, "fresh2.local.json"), { PATH: join(junk, "bin") });
      assert.notEqual(r2.status, 0, "no git on PATH refuses");
      assert.match(r2.stderr, /could not check/);
    } finally {
      rmSync(junk, { recursive: true, force: true });
    }
    // The command refuses before it extracts anything (its first act after the
    // check reads the clock, stubbed here to stop the run), and says why.
    const cli = spawnSync(
      "python3",
      ["-I", "-c", "import importlib.util,sys;s=importlib.util.spec_from_file_location('x',sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);m.time=type('T',(),{'time':staticmethod(lambda:sys.exit('extraction ran'))});sys.argv=['extract.py','--out',sys.argv[2],'--no-gh'];m.main()", join(dir, "extract.py"), join(repo, "plain.json")],
      { encoding: "utf8" },
    );
    assert.notEqual(cli.status, 0);
    assert.match(cli.stderr, /refusing to write .*git would track it/);
    assert.doesNotMatch(cli.stderr, /extraction ran/, "refused before the extraction ran");
    // A repo git cannot read (a corrupt index) refuses with git's own reason.
    const broken = mkdtempSync(join(tmpdir(), "klepsydra-broken-"));
    try {
      spawnSync("git", ["-C", broken, "init", "-q"]);
      writeFileSync(join(broken, ".git", "index"), "junk");
      const r3 = write(join(broken, "x.local.json"));
      assert.notEqual(r3.status, 0);
      assert.match(r3.stderr, /could not check it: fatal: .*index/);
      assert.equal(existsSync(join(broken, "x.local.json")), false);
    } finally {
      rmSync(broken, { recursive: true, force: true });
    }
  } finally {
    rmSync(repo, { recursive: true, force: true });
  }
});

test("the water clock's demo day is what demo.py writes, and its open-PR count follows its PR events", async () => {
  const { spawnSync } = await import("node:child_process");
  const dir = join(ROOT, "docs/mockups/2026-12-01-water-clock/data");
  const { rmSync } = await import("node:fs");
  const tmp = mkdtempSync(join(tmpdir(), "klepsydra-demo-"));
  const out = join(tmp, "demo.json");
  let made;
  try {
    assert.equal(spawnSync("python3", ["-I", join(dir, "demo.py"), "--out", out]).status, 0);
    made = readFileSync(out, "utf8");
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
  const committed = readFileSync(join(dir, "fleet-day.demo.json"), "utf8");
  assert.equal(made, committed, "regenerated byte for byte");
  const d = JSON.parse(committed);
  const n = (kind) => d.agents.reduce((k, a) => k + a.events.filter((e) => e.kind === kind).length, 0);
  assert.equal(d.reviews.at(-1)[1] - d.reviews[0][1], n("pr_open") - n("pr_merge"));
  assert.equal(d.reviews.length - 1, n("pr_open") + n("pr_merge"), "one step per PR event");
});

test("one copy at a time: the plugin that says so is the first registered, and a test copy goes without it (#978)", () => {
  const main = readFileSync(new URL("../src-tauri/src/main.rs", import.meta.url), "utf8");
  assert.match(main, /fn main\(\) \{\s*let builder = one_copy\(tauri::Builder::default\(\), second_copy\(\)\)/, "before every other plugin");
  assert.match(main, /fn one_copy\([^)]*\)[^{]*\{\s*if test_copy \{\s*return builder;\s*\}\s*builder\.plugin\(tauri_plugin_single_instance::init/);
  const version = readFileSync(new URL("../src-tauri/Cargo.lock", import.meta.url), "utf8").match(/name = "tauri-plugin-single-instance"\nversion = "(\d+)\.(\d+)\.(\d+)"/);
  const [major, minor, patch] = version.slice(1).map(Number);
  assert.ok(major * 1e6 + minor * 1e3 + patch >= 2_005_005, "2.5.5 is the first to give the lock up before a restart starts the new process");
});
