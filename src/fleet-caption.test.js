import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import { looks, wireCaption } from "./fleet/caption.js";

const read = (f) => readFileSync(new URL(`../${f}`, import.meta.url), "utf8");
const rust = read("src-tauri/src/caption.rs");
const css = read("src/fleet/caption.css");
const html = read("src/wall.html");

test("only the button under the pointer lights, and only while it is held is it down", () => {
  const plain = { over: false, down: false };
  assert.deepEqual(looks(), { minimize: plain, maximize: plain, close: plain, words: "Maximize", maximized: false });
  const got = looks({ over: "close", down: true, maximized: true });
  assert.deepEqual([got.close, got.maximize, got.words], [{ over: true, down: true }, plain, "Restore"]);
  assert.deepEqual(looks({ over: null, down: true }).close, plain);
});

test("the page draws the buttons where the app's window lies: same sizes, same names, same order", () => {
  const of = (name) => Number(rust.match(new RegExp(`const ${name}: f64 = ([\\d.]+);`))[1]);
  assert.equal(Number(css.match(/\.caption-buttons button \{[^}]*width: (\d+)px/)[1]), of("WIDTH"));
  assert.equal(Number(css.match(/--cap-h: (\d+)px/)[1]), of("HEIGHT"));
  assert.equal(Number(css.match(/--cap-w: (\d+)px/)[1]), 3 * of("WIDTH"));
  const drawn = [...html.matchAll(/data-caption="(\w+)"/g)].map((m) => m[1]);
  assert.deepEqual(drawn, [...rust.matchAll(/Button::\w+ => "(\w+)"/g)].map((m) => m[1]));
});

test("the one bar is the app's on Windows alone: not a browser, a phone, or the app elsewhere", () => {
  const src = read("src/fleet/scheme.js");
  const own = (app, userAgent) => {
    const classes = new Set();
    const window = { navigator: { userAgent }, ...(app ? { __TAURI_INTERNALS__: {} } : {}) };
    const document = { documentElement: { classList: { toggle: (c, on) => (on ? classes.add(c) : classes.delete(c)) } } };
    vm.runInNewContext(src, { window, document, location: { search: "", pathname: "/wall.html" }, URLSearchParams });
    return classes.has("own-bar");
  };
  const windows = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36 Edg/152.0.0.0";
  const linux = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/605.1.15 (KHTML, like Gecko)";
  assert.deepEqual([own(true, windows), own(true, linux), own(false, windows)], [true, false, false]);
  assert.match(read("src-tauri/src/fleet.rs"), /#\[cfg\(windows\)\]\s*let made = made\.decorations\(false\)/, "and the window has no other there");
});

/** A stand-in for the page: enough of an element for wireCaption. */
function page() {
  const el = (dataset = {}) => {
    const set = new Set();
    const heard = {};
    return {
      dataset,
      heard,
      attrs: {},
      classList: { toggle: (c, on) => (on ? set.add(c) : set.delete(c)), contains: (c) => set.has(c) },
      getAttribute(k) {
        return this.attrs[k] ?? null;
      },
      setAttribute(k, v) {
        this.attrs[k] = v;
      },
      removeAttribute(k) {
        delete this.attrs[k];
      },
      addEventListener: (type, f) => (heard[type] = f),
      closest() {
        return dataset.caption ? this : null;
      },
    };
  };
  const buttons = ["minimize", "maximize", "close"].map((caption) => el({ caption }));
  const box = Object.assign(el(), { offsetHeight: 32, querySelectorAll: () => buttons });
  const root = { clientWidth: 1280 };
  const win = Object.assign(el(), {
    devicePixelRatio: 1.5,
    innerWidth: 1280,
    document: { hasFocus: () => win.lit, documentElement: root },
    lit: true,
    watched: [],
    ResizeObserver: class {
      constructor(f) {
        this.f = f;
      }
      observe(what) {
        win.watched.push(what === root ? "page" : what === box ? "buttons" : "?");
        win.reflow = this.f;
      }
    },
  });
  return { box, win, buttons };
}

test("a press is sent by name, the buttons' place once for each change, and a window in the background says so", async () => {
  const { box, win, buttons } = page();
  const calls = [];
  let hear;
  const invoke = (...a) => {
    calls.push(a);
    return Promise.resolve();
  };
  const follow = (command, f) => {
    calls.push([command]);
    hear = f;
    return Promise.resolve();
  };
  await wireCaption({ box, win, invoke, follow, failed: assert.fail });
  assert.deepEqual(calls, [["caption_subscribe"], ["caption_place", { scale: 1.5, height: 32, right: 0 }]], "their place after the app has the buttons");
  win.heard.resize();
  win.devicePixelRatio = 2;
  win.heard.resize();
  assert.deepEqual(win.watched, ["page", "buttons"], "a bar that gets lower in the same window takes them along");
  box.offsetHeight = 46;
  win.reflow();
  win.reflow();
  win.document.documentElement.clientWidth = 1265;
  win.reflow();
  box.heard.click({ target: buttons[2] });
  box.heard.click({ target: { closest: () => null } });
  assert.deepEqual(calls.slice(2), [
    ["caption_place", { scale: 2, height: 32, right: 0 }],
    ["caption_place", { scale: 2, height: 46, right: 0 }],
    ["caption_place", { scale: 2, height: 46, right: 15 }], // a scrollbar came, and they moved in beside it
    ["caption_press", { button: "close" }],
  ]);
  hear({ over: "maximize", down: false, maximized: true });
  assert.deepEqual([buttons[1].classList.contains("over"), buttons[1].attrs["aria-label"], buttons[1].attrs["data-tip"], box.classList.contains("maximized")], [true, "Restore", "Restore", true]);
  hear({ over: "close", down: true });
  assert.deepEqual([buttons[2].classList.contains("down"), buttons[1].classList.contains("over")], [true, false]);
  assert.ok(!box.classList.contains("asleep"));
  win.lit = false;
  win.heard.blur();
  assert.ok(box.classList.contains("asleep"));
  win.lit = true;
  win.heard.focus();
  assert.ok(!box.classList.contains("asleep"));
});

test("a window opened in the background says so, and an app that cannot be followed still hears where the buttons are", async () => {
  const { box, win } = page();
  win.lit = false;
  const calls = [];
  const invoke = (...a) => {
    calls.push(a);
    return Promise.resolve();
  };
  await assert.rejects(wireCaption({ box, win, invoke, follow: () => Promise.reject(new Error("no feed")), failed: assert.fail }), /no feed/);
  assert.ok(box.classList.contains("asleep"));
  assert.deepEqual(calls, [["caption_place", { scale: 1.5, height: 32, right: 0 }]]);
});

test("a place the app did not take is said again with the next resize", async () => {
  const { box, win } = page();
  const said = [];
  let refuse = true;
  const invoke = (cmd, args) => {
    said.push(args);
    return refuse ? Promise.reject(new Error("no place")) : Promise.resolve();
  };
  const errors = [];
  await wireCaption({ box, win, invoke, follow: () => Promise.resolve(), failed: (e) => errors.push(e.message) });
  await new Promise((r) => setTimeout(r, 0));
  refuse = false;
  win.heard.resize();
  await new Promise((r) => setTimeout(r, 0));
  win.heard.resize();
  assert.deepEqual([said.length, errors], [2, ["no place"]], "again once, and no more once it is taken");
});

test("the app lays its window over the buttons as the wall opens, follows its size, and starts again with each page", () => {
  const fleet = read("src-tauri/src/fleet.rs");
  assert.match(fleet, /WindowEvent::Resized\(size\) => \{\s*#\[cfg\(windows\)\]\s*crate::caption::resized\(\);/);
  assert.match(fleet, /ScaleFactorChanged \{ \.\. \} => crate::caption::resized\(\)/);
  assert.match(fleet, /\}\);\s*#\[cfg\(windows\)\]\s*crate::caption::attach\(&wall\);/);
  assert.match(fleet, /PageLoadEvent::Started \{\s*crate::caption::page_starts\(&wall\);/);
  // A page whose process ended says nothing more: the strip is the whole top again, and moves the window.
  const [attach, watch] = ["pub fn attach", "fn watch"].map((from) => rust.slice(rust.indexOf(from)).split(/\n    \}\n/)[0]);
  assert.match(attach, /^ {8}watch\(wall\);$/m);
  assert.match(watch, /BROWSER_PROCESS_EXITED\s*\|\| kind == COREWEBVIEW2_PROCESS_FAILED_KIND_RENDER_PROCESS_EXITED\s*\{[^}]*\{\}[^}]*PAGE\.set\(None\);[^\n]*\n\s*place\(\);/);
  assert.match(watch, /add_ProcessFailed\(&handler/);
  assert.match(rust, /WM_NCLBUTTONUP if [\s\S]*?look\.over = if pressed \{ None \} else \{ look\.over \};/, "a button that took the window away is not left lit");
  assert.doesNotMatch(rust, /RENDER_PROCESS_UNRESPONSIVE/, "a page that only hangs may answer again, and keeps its strip");
  assert.equal((rust.match(/window\.label\(\) != crate::fleet::WALL/g) ?? []).length, 2, "both commands are the wall's alone");
});
