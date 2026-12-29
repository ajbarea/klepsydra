// One shared markdown renderer (#1224): only markdown.js parses markdown-it tokens into DOM
// elements, and no view rolls a second markdown-to-DOM renderer or table style of its own.
import assert from "node:assert/strict";
import { test } from "node:test";
import { code, sources } from "../scripts/ui-parts.mjs";
import { node, renderMarkdown, sameNode } from "./fleet/markdown.js";

const RENDERER = "src/fleet/markdown.js";
const LOOK = "src/fleet/markdown.css";

class Text {
  constructor(text) {
    this.text = String(text);
    this.parent = null;
  }
}

class El {
  constructor(tag, doc) {
    this.tag = tag.toLowerCase();
    this.tagName = tag.toUpperCase();
    this._doc = doc;
    this.kids = [];
    this.attrs = {};
    this.dataset = {};
    this.listeners = {};
    this.className = "";
    this.open = false;
    this.hidden = false;
    this.scrollLeft = 0;
    this.scrollWidth = 600;
    this.clientWidth = 600;
    this.parent = null;
  }
  get ownerDocument() { return this._doc; }
  get isConnected() { return this._root || Boolean(this.parent?.isConnected); }
  get children() { return this.kids.filter((k) => k instanceof El); }
  set textContent(t) {
    for (const k of this.kids) k.parent = null;
    this.kids = t === "" ? [] : [Object.assign(new Text(t), { parent: this })];
  }
  get textContent() { return this.kids.map((k) => (k instanceof El ? k.textContent : k.text)).join(""); }
  append(...nodes) {
    for (const n of nodes) {
      const node = typeof n === "string" ? new Text(n) : n;
      if (node.parent && node.parent !== this) node.remove?.();
      node.parent = this;
      this.kids.push(node);
    }
  }
  replaceChildren(...nodes) {
    for (const k of this.kids) k.parent = null;
    this.kids = [];
    this.append(...nodes);
  }
  remove() {
    if (!this.parent) return;
    const i = this.parent.kids.indexOf(this);
    if (i >= 0) this.parent.kids.splice(i, 1);
    this.parent = null;
  }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return this.attrs[k] ?? null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(type, fn) { (this.listeners[type] ??= []).push(fn); }
  dispatch(type, ev = {}) {
    const event = { target: this, defaultPrevented: false, prevented: false, stopped: false, preventDefault() { this.defaultPrevented = true; }, stopPropagation() { this.stopped = true; }, ...ev };
    for (const fn of this.listeners[type] ?? []) fn(event);
    return event;
  }
  click() { return this.dispatch("click"); }
  closest() { return null; }
  contains(other) {
    for (let cur = other; cur; cur = cur.parent) if (cur === this) return true;
    return false;
  }
  querySelectorAll(sel) {
    const out = [];
    const wantClass = sel.startsWith(".") ? sel.slice(1).split("[")[0] : null;
    const walk = (el) => {
      for (const k of el.children) {
        if (wantClass ? k.className.split(/\s+/).includes(wantClass) : k.tag === sel) out.push(k);
        walk(k);
      }
    };
    walk(this);
    return out;
  }
}

function makeDoc() {
  const doc = {
    createElement: (tag) => new El(tag, doc),
    createTextNode: (t) => new Text(t),
  };
  return doc;
}

function serialize(el) {
  if (el instanceof Text) return JSON.stringify(el.text);
  const attrs = Object.entries(el.attrs).sort(([a], [b]) => a.localeCompare(b));
  if (el.className) attrs.unshift(["class", el.className]);
  if (el.tag === "details" && el.open) attrs.push(["open", "true"]);
  const head = attrs.map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(" ");
  return `<${el.tag}${head ? " " + head : ""}>${el.kids.map(serialize).join("")}</${el.tag}>`;
}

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

test("renderMarkdown matches a full draw across character growth, shrinking, options, and DOM mutation", () => {
  const doc = makeDoc();
  const box = (text, opts) => {
    const el = doc.createElement("div");
    el._root = true;
    renderMarkdown(el, text, opts);
    return el;
  };
  const cmp = (inc, text, opts, label) => {
    const full = box(text, opts);
    assert.equal(serialize(inc), serialize(full), label);
  };

  const texts = [
    "- one\n- two\n  - in\n3. a\n4. b",
    "See [g][r] and [b](https://e.org/2).\n\n[r]: https://e.org/1",
    "| A | B |\n|:-|:-:|\n| 1 | 2 |\n\n```sh\necho 1\n```",
    "> q1\n>\n> q2\n\n<!-- hid -->\n\n<b>raw</b>",
    `${">".repeat(110)} deep\n\nafter`,
  ];

  const inc = doc.createElement("div");
  inc._root = true;
  for (const s of texts) {
    const opts = { comments: true, linkButtons: true };
    for (let i = 0; i <= s.length; i++) {
      const slice = s.slice(0, i);
      renderMarkdown(inc, slice, opts);
      cmp(inc, slice, opts, `grow at ${i}: ${JSON.stringify(slice)}`);
    }
    for (let i = s.length; i >= 0; i -= 3) {
      const slice = s.slice(0, i);
      renderMarkdown(inc, slice, opts);
      cmp(inc, slice, opts, `shrink at ${i}`);
    }
  }

  // Changing link, cls, and start on a kept leading block must redraw it.
  for (const [before, after, what] of [
    ["[go](https://e.org/1)", "[go](https://e.org/2)", "link"],
    ["| A |\n|:-|\n| x |", "| A |\n|-:|\n| x |", "cls"],
    ["2. a\n3. b", "3. a\n4. b", "start"],
  ]) {
    renderMarkdown(inc, before, { comments: true });
    renderMarkdown(inc, after, { comments: true });
    cmp(inc, after, { comments: true }, `changed ${what}`);
  }

  // Changing options on the same text (including linkButtons, which leaves AST nodes equal) must redraw.
  const withOpts = "See <!-- note --> [go](https://e.org/1)";
  for (const o of [
    { comments: false, linkButtons: true },
    { comments: false, linkButtons: false },
    { comments: true, linkButtons: false },
    { comments: true, linkButtons: true },
  ]) {
    renderMarkdown(inc, withOpts, o);
    cmp(inc, withOpts, o, `options ${JSON.stringify(o)}`);
  }

  // External DOM changes invalidate cached elements and force a full redraw.
  renderMarkdown(inc, "First\n\nSecond", { comments: true });
  inc.children[0].remove();
  renderMarkdown(inc, "First\n\nSecond\n\nThird", { comments: true });
  cmp(inc, "First\n\nSecond\n\nThird", { comments: true }, "after external child removal");

  assert.equal(sameNode(node("div", { copy: "a" }), node("div", { copy: "b" })), false, "sameNode compares copy payload");
});

test("inline links copy on Space and Enter without scrolling or copying on keydown", () => {
  const doc = makeDoc();
  const root = doc.createElement("div");
  const copied = [];
  renderMarkdown(root, "See [docs](https://e.org/docs).", { copy: (t) => copied.push(t) });
  const [link] = root.querySelectorAll(".q-link");

  const downSpace = link.dispatch("keydown", { key: " " });
  assert.equal(downSpace.defaultPrevented, true, "Space keydown prevents page scroll");
  assert.deepEqual(copied, [], "Space copies on keyup, not keydown");

  const upSpace = link.dispatch("keyup", { key: " " });
  assert.equal(upSpace.defaultPrevented, true, "Space keyup prevents default");
  assert.deepEqual(copied, ["https://e.org/docs"]);

  const downEnter = link.dispatch("keydown", { key: "Enter" });
  assert.equal(downEnter.defaultPrevented, true);
  assert.deepEqual(copied, ["https://e.org/docs", "https://e.org/docs"]);

  const click = link.dispatch("click");
  assert.equal(click.defaultPrevented, true);
  assert.equal(click.stopped, true);
  assert.deepEqual(copied, ["https://e.org/docs", "https://e.org/docs", "https://e.org/docs"]);
});
