import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { SPLIT_LABEL, wireSplit } from "./fleet/split.js";

const read = (f) => readFileSync(new URL(f, import.meta.url), "utf8");
const settle = () => new Promise((r) => setImmediate(r));

// The toggle and its note: just what split.js touches.
function control() {
  const listeners = [];
  return {
    hidden: false,
    textContent: SPLIT_LABEL,
    dataset: {},
    attrs: { "aria-pressed": "false" },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k] ?? null; },
    removeAttribute(k) { delete this.attrs[k]; },
    addEventListener(type, f) { if (type === "click") listeners.push(f); },
    click() { for (const f of listeners) f({}); },
  };
}
const pressed = (b) => b.getAttribute("aria-pressed") === "true";

/**
 * An app stand-in. `saved` answers get_split_mode; set_split_mode runs `answer(on)`, and says what Split is as the app
 * does: chosen and tried again where it threw. `says(mode)` is the app's own news. Every call is recorded.
 */
function app({ saved = Promise.resolve(null), first = "off", answer = async () => "" } = {}) {
  const calls = [];
  const subs = [];
  const says = (split) => subs.at(-1)({ split });
  const invoke = async (cmd, args) => {
    calls.push([cmd, args]);
    if (cmd === "get_split_mode") return saved;
    if (cmd !== "set_split_mode") throw new Error(`unexpected ${cmd}`);
    try {
      const said = await answer(args.on);
      says(args.on ? "on" : "off");
      return said;
    } catch (err) {
      says("trying");
      throw err;
    }
  };
  const follow = async (cmd, onMessage) => {
    assert.equal(cmd, "split_subscribe");
    subs.push(onMessage);
    says(first);
  };
  return { calls, subs, says, invoke, follow };
}
const wired = async (options) => {
  const a = app(options);
  const button = control();
  const note = { textContent: "", title: "" };
  await wireSplit({ button, note, invoke: a.invoke, app: true, follow: a.follow });
  await settle();
  return { ...a, button, note };
};
const HUNG = "The fleet terminal is not responding, so nothing moved.";

test("the toggle is a labelled toggle button, off and hidden until the saved choice loads", async () => {
  const html = read("./wall.html");
  const split = html.match(/<button type="button" id="split" class="bar-icon" aria-label="([^"]+)" aria-pressed="false" data-tip="([^"]+)" hidden>/);
  assert.ok(split, "a toggle button, off and hidden in the markup");
  assert.equal(split[1], SPLIT_LABEL, "an icon with its name for a screen reader");
  assert.equal(split[2], SPLIT_LABEL, "and the same words in its tooltip");
  assert.match(html, /<div id="room-toast" class="room-toast" role="status" aria-live="polite"><\/div>/);
  assert.doesNotMatch(html, /id="split-note"/);
  assert.equal(SPLIT_LABEL, "Split with terminal");

  const button = control();
  const note = { textContent: "", title: "" };
  let load;
  const { calls, invoke, follow } = app({ saved: new Promise((r) => { load = r; }) });
  const ready = wireSplit({ button, note, invoke, app: true, follow });
  assert.ok(button.hidden, "hidden until the app says split mode is available");
  assert.ok(!pressed(button), "off by default");
  load(null);
  await ready;
  assert.ok(!button.hidden);
  assert.ok(!pressed(button), "a saved off stays off");
  assert.deepEqual(calls, [["get_split_mode", undefined]], "the page asks for no split: a saved one is the app's to make");
});

test("a click turns split on, a second click turns it off, each through the command", async () => {
  const { button, calls, note } = await wired();
  button.click();
  await settle();
  assert.ok(pressed(button));
  assert.equal(note.textContent, "", "the windows moved: that says it (#1177)");
  button.click();
  await settle();
  assert.ok(!pressed(button));
  assert.deepEqual(calls.slice(1), [["set_split_mode", { on: true }], ["set_split_mode", { on: false }]]);
});

test("#1249: a saved split that is not made yet shows as chosen, not made, with no message, until it lands", async () => {
  const { button, calls, note, says } = await wired({ first: "trying" });
  assert.ok(!pressed(button), "the toggle never shows a split that did not happen");
  assert.equal(button.dataset.split, "trying");
  assert.match(button.getAttribute("data-tip"), /^Split is on, .*Click to turn it off\.$/);
  assert.equal(button.getAttribute("aria-label"), SPLIT_LABEL);
  says("on");
  assert.ok(pressed(button));
  assert.equal(button.getAttribute("data-tip"), SPLIT_LABEL);
  assert.equal(note.textContent, "");
  assert.equal(calls.length, 1, "the app tries by itself; the page asks for nothing");
});

test("#1249: a click while the app tries turns it off; a click while it waits tries again", async () => {
  const { button, calls, says } = await wired({ first: "trying" });
  button.click();
  await settle();
  assert.deepEqual(calls.at(-1), ["set_split_mode", { on: false }]);
  assert.equal(button.dataset.split, "off");
  says("waiting");
  assert.ok(!pressed(button));
  assert.equal(button.getAttribute("aria-label"), `${SPLIT_LABEL}, waiting`, "the word it shows is in its name");
  assert.match(button.getAttribute("data-tip"), /^Split is on, .*Click to try again\.$/);
  button.click();
  await settle();
  assert.deepEqual(calls.at(-1), ["set_split_mode", { on: true }]);
  assert.ok(pressed(button));
  assert.equal(button.getAttribute("aria-label"), SPLIT_LABEL);
});

test("#1249: a waiting split says so in words on its control, and in More, which holds it in a narrow window", () => {
  assert.match(read("./wall.html"), /<button type="button" id="split"[^>]*>.*<span class="bi-word">Waiting<\/span><\/button>/);
  const css = read("./fleet/wall.css");
  assert.match(css, /\.bi-word \{ display: none;/);
  assert.match(css, /#split\[data-split="waiting"\] > \.bi-word \{ display: inline; \}/);
  assert.match(read("./fleet/wall.js"), /if \(tool\.id === "split"\) item\.textContent = tool\.getAttribute\("aria-label"\);/);
});

test("a click with the fleet terminal not open says so, and the split stays chosen", async () => {
  const notOpen = "The fleet terminal is not open, so nothing moved. Open it with + (New session): Split tries again for a minute.";
  const { button, note } = await wired({ answer: async () => { throw notOpen; } });
  button.click();
  await settle();
  assert.ok(!pressed(button), "the toggle never shows a split that did not happen");
  assert.equal(button.dataset.split, "trying");
  assert.equal(note.textContent, notOpen);
  assert.match(read("../src-tauri/src/split.rs"), new RegExp(`pub const NOT_OPEN: &str =\\s*"${notOpen.replace(/[.+()]/g, "\\$&")}";`), "the note is the app's own sentence");
});

test("a click while a call runs is ignored, so one press is one move", async () => {
  let finish;
  const { button, calls } = await wired({ answer: () => new Promise((r) => { finish = r; }) });
  button.click();
  button.click();
  finish("");
  await settle();
  assert.equal(calls.filter(([c]) => c === "set_split_mode").length, 1);
  assert.ok(pressed(button));
});

test("off Windows, and outside the app, the toggle stays hidden and nothing listens", async () => {
  const { button, calls, subs } = await wired({ saved: Promise.reject("Split mode works on Windows only.") });
  assert.ok(button.hidden);
  assert.deepEqual([calls.length, subs.length], [1, 0]);
  const browser = control();
  const none = app();
  await wireSplit({ button: browser, note: { textContent: "" }, invoke: none.invoke, app: false, follow: none.follow });
  assert.ok(browser.hidden);
  assert.deepEqual(none.calls, [], "a browser asks the app nothing");
});

test("the wall wires the toggle, and the app registers both commands", () => {
  const wall = read("./fleet/wall.js");
  assert.match(wall, /wireSplit\(\{ button: document\.getElementById\("split"\), note: toast\.sink\("split"\), invoke: tauri, app: inTauri, follow \}\)/);
  assert.match(wall, /import \{ follow \} from "\.\.\/ipc\.js";/);
  const main = read("../src-tauri/src/main.rs");
  assert.match(main, /split::get_split_mode,\s*split::set_split_mode,\s*split::split_subscribe,/);
  assert.match(main, /\.manage\(split::Follow::default\(\)\)/);
  const rs = read("../src-tauri/src/split.rs");
  assert.match(rs, /pub const SPLIT_KEY: &str = "wall_split";/);
  assert.match(rs, /crate::read_prefs\(&app\)/);
});

test("when a window leaves the split, or both are snapped into it, the toggle follows with no message and nothing called", async () => {
  const { button, calls, note, says, subs } = await wired({ first: "on" });
  assert.equal(subs.length, 1, "subscribed once");
  assert.ok(pressed(button));
  says("off");
  assert.equal(button.getAttribute("aria-pressed"), "false", "a screen reader hears it from the button's own state");
  says("on");
  assert.equal(button.getAttribute("aria-pressed"), "true", "#182: snapped by hand");
  assert.equal(note.textContent, "");
  assert.deepEqual(calls.map(([c]) => c), ["get_split_mode"], "nothing moves");
  for (const m of [null, {}, { split: true }, { split: "toString" }, { split: "gone" }, "off"]) subs[0](m);
  assert.ok(pressed(button), "a word the app does not use changes nothing");
});

test("#1249: only an act of the user can write the saved choice, in one place", () => {
  const sources = readdirSync(new URL("../src-tauri/src/", import.meta.url)).filter((f) => f.endsWith(".rs"));
  const writes = sources.flatMap((f) => {
    const src = code(read(`../src-tauri/src/${f}`)).replace(/mod tests \{[\s\S]*/, "");
    return [...src.matchAll(/(?:write|change)_pref(?:_at)?\([^;]*?(?:SPLIT_KEY|"wall_split")[^;}]*/g)].map((m) => `${f}: ${m[0].trim()}`);
  });
  assert.deepEqual(writes, ["split.rs: write_pref(app, SPLIT_KEY, Value::Bool(act.on()))"]);
  const keep = code(read("../src-tauri/fleet/src/splitkeep.rs")).replace(/#\[cfg\(test\)\][\s\S]*/, "");
  assert.deepEqual(keep.match(/host\.save\([^;]*?\)\)?/g), ["host.save(Act::Toggled(on))", "host.save(Act::Snapped)", "host.save(Act::MovedOut)"]);
});

test("the app watches from each split, stops at each unsplit and at exit, and wires what it sees to the keeper", () => {
  const rs = code(read("../src-tauri/src/split.rs"));
  const fn = (name) => rs.slice(rs.indexOf(`fn ${name}(`), rs.indexOf("\n    }\n", rs.indexOf(`fn ${name}(`)));
  assert.match(fn("split"), /^fn split\(wall: isize\) -> Result<\(\), String> \{\s*let generation = watch::disarm\(\);/, "a split ends the last watch before it moves anything");
  assert.match(fn("place_both"), /watch::arm\(generation, wall, terminal\);\s*Ok\(\(\)\)/, "and watches only once it has landed");
  assert.match(fn("unsplit"), /^fn unsplit\(wall: isize\) \{\s*watch::disarm\(\);\s*restore\(take\(\), wall\);/, "an unsplit stops watching before it puts anything back");
  assert.match(rs, /win::Event::Left \{ by_user \} => keep_trying\(keeper\(&to\)\.left\(by_user\)\)/);
  assert.match(rs, /win::Event::Snapped\(pair\) => keeper\(&to\)\.snapped\(pair\)/, "#182");
  assert.match(rs, /win::Event::Back => keep_trying\(keeper\(&to\)\.back\(\)\)/);
  const main = code(read("../src-tauri/src/main.rs"));
  assert.match(main, /if let tauri::RunEvent::Exit = event \{[^}]*\bsplit::quitting\(\);\s*logging::stop\(\);\s*\}/, "quitting stops the watch before Tauri hides the windows, and the run's last line is the log's (doctor.sh)");
  const doctor = read("../fleet/doctor.sh");
  assert.ok(doctor.includes('select(.target == "klepsydra" and (.message | startswith("klepsydra quitting")))'), "the line logging.rs's test pins");
  const quitting = rs.slice(rs.indexOf("pub fn quitting()"), rs.indexOf("\n}\n", rs.indexOf("pub fn quitting()")));
  assert.match(quitting, /keeper\.stop\(\);\s*\}\s*win::stop_watching\(\);\s*\}\s*went\(false, "quitting", None\);/);
  assert.match(rs, /crate::jump::fleet_window_quiet\(\)/, "the watch finds the terminal without selecting its tab");
});

/** Rust source with its comments removed. */
const code = (src) => src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");
/** What on the Jump path moves, sizes or re-places a window. */
const PLACES = [/SetWindowPos/, /SetWindowPlacement/, /MoveWindow/, /DeferWindowPos/, /\bset_position\b/, /\bset_size\b/, /\bsplit::/, /\bgeometry::/, /\bmove_resize\b/];
export const placesWindows = (src) => PLACES.filter((re) => re.test(code(src))).map(String);

test("Jump never moves or re-places a window, so split mode survives it", () => {
  for (const f of ["../src-tauri/src/jump.rs", "../src-tauri/src/launch.rs"]) assert.deepEqual(placesWindows(read(f)), [], f);
});

test("the placement check catches each way to move a window, and ignores a comment", () => {
  for (const planted of [
    "unsafe { SetWindowPos(hwnd, None, 0, 0, 1, 1, f) }",
    "let _ = SetWindowPlacement(h, &wp);",
    "MoveWindow(h, 0, 0, 9, 9, true);",
    "BeginDeferWindowPos(2); DeferWindowPos(..)",
    "window.set_position(p)?;",
    "w.set_size(s)",
    "crate::split::place(h)",
    "crate::geometry::halves(work)",
    "move_resize(&w, r)",
  ]) assert.notDeepEqual(placesWindows(planted), [], planted);
  assert.deepEqual(placesWindows("// never SetWindowPos here\n/* MoveWindow */ fn ok() {}"), []);
});

test("split's lookup selects the fleet tab in the window it places", () => {
  const jump = code(read("../src-tauri/src/jump.rs"));
  assert.match(jump, /pub\(crate\) fn fleet_window\(\) -> Result<isize, JumpError> \{\s*uia::window\(Lookup::Exact\(crate::launch::FLEET_TAB\)\)\s*\}/);
  const window = jump.slice(jump.indexOf("pub fn window("), jump.indexOf("pub fn jump("));
  assert.ok(window.length > 0, "uia::window is found");
  assert.match(window, /select\(tab\)\?/, "the tab is selected, so the right half shows the fleet");
  assert.deepEqual(placesWindows(window), [], "selecting moves no window");
});

test("split places each window as `moves` plans it, the terminal under the wall", () => {
  const rs = code(read("../src-tauri/src/split.rs"));
  assert.match(rs, /moves\(wall, terminal, work\)\s*\.into_iter\(\)\s*\.try_for_each\(\|\(h, r, under\)\| place\(hwnd\(h\), r, under\.map\(hwnd\)\)\)/);
});
