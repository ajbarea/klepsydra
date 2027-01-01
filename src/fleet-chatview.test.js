import assert from "node:assert/strict";
import { test } from "node:test";
import { createChat } from "./fleet/chatview.js";
import { card } from "./fleet/model.js";
import { fillTold } from "./fleet/sessionview.js";

class MockNode {
  constructor(text) {
    this.text = String(text);
  }
  get textContent() {
    return this.text;
  }
}

class MockEl {
  constructor(tag, cls = "", id = "") {
    this.tagName = tag.toUpperCase();
    this.tag = tag.toLowerCase();
    this.className = cls;
    this.id = id;
    this.kids = [];
    this.attrs = {};
    this.dataset = {};
    this.listeners = {};
    this.style = { setProperty() {}, removeProperty() {} };
    this.hidden = false;
    this.scrollTop = 0;
    this.scrollLeft = 0;
    this.scrollWidth = 600;
    this.clientWidth = 600;
    this.clientHeight = 700;
    this.offsetWidth = 600;
    this.offsetHeight = 40;
    this.parent = null;
  }
  get isConnected() {
    return this._connected || Boolean(this.parent?.isConnected);
  }
  set tabIndex(v) {
    this.attrs.tabindex = String(v);
  }
  get tabIndex() {
    return this.attrs.tabindex === undefined ? -1 : Number(this.attrs.tabindex);
  }
  get ownerDocument() {
    return this._doc ?? globalThis.document;
  }
  get classList() {
    return { contains: (name) => String(this.className ?? "").split(/\s+/).includes(name) };
  }
  get children() {
    return this.kids.filter((k) => k instanceof MockEl);
  }
  set innerHTML(_) {
    throw new Error("innerHTML assigned");
  }
  set outerHTML(_) {
    throw new Error("outerHTML assigned");
  }
  insertAdjacentHTML() {
    throw new Error("insertAdjacentHTML called");
  }
  set textContent(t) {
    this.kids = t === "" ? [] : [new MockNode(t)];
  }
  get textContent() {
    return this.kids.map((k) => k.textContent).join("");
  }
  append(...nodes) {
    for (const n of nodes) {
      if (n instanceof MockEl) n.parent = this;
      this.kids.push(n instanceof MockEl || n instanceof MockNode ? n : new MockNode(n));
    }
  }
  replaceChildren(...nodes) {
    for (const k of this.kids) if (k instanceof MockEl) k.parent = null;
    this.kids = [];
    this.append(...nodes);
  }
  insertBefore(el, ref) {
    if (el.parent && el.parent !== this) el.remove();
    const cur = this.kids.indexOf(el);
    if (cur >= 0) this.kids.splice(cur, 1);
    el.parent = this;
    if (!ref) {
      this.kids.push(el);
      return el;
    }
    const at = this.kids.indexOf(ref);
    if (at < 0) this.kids.push(el);
    else this.kids.splice(at, 0, el);
    return el;
  }
  remove() {
    if (!this.parent) return;
    const i = this.parent.kids.indexOf(this);
    if (i >= 0) this.parent.kids.splice(i, 1);
    this.parent = null;
  }
  setAttribute(k, v) {
    this.attrs[k] = String(v);
  }
  getAttribute(k) {
    return this.attrs[k] ?? null;
  }
  removeAttribute(k) {
    delete this.attrs[k];
  }
  toggleAttribute(k, on) {
    if (on) this.attrs[k] = "";
    else delete this.attrs[k];
  }
  addEventListener(type, fn) {
    (this.listeners[type] ??= []).push(fn);
  }
  click() {
    for (const fn of this.listeners.click ?? []) fn({ target: this, stopPropagation() {} });
  }
  closest(sel) {
    for (let cur = this; cur; cur = cur.parent) {
      if (matches(cur, sel)) return cur;
    }
    return null;
  }
  querySelector(sel) {
    return this.querySelectorAll(sel)[0] ?? null;
  }
  querySelectorAll(sel) {
    const out = [];
    const parts = sel.split(",").map((s) => s.trim());
    const walk = (el) => {
      for (const k of el.children) {
        if (parts.some((p) => matches(k, p))) out.push(k);
        walk(k);
      }
    };
    walk(this);
    return out;
  }
  checkVisibility() {
    return !this.hidden;
  }
  getBoundingClientRect() {
    return { top: 0, bottom: 40, left: 0, right: 600, width: 600, height: 40 };
  }
  contains(other) {
    for (let cur = other; cur; cur = cur.parent) if (cur === this) return true;
    return false;
  }
  compareDocumentPosition() {
    return 0;
  }
  focus() {
    if (this._doc) this._doc.activeElement = this;
  }
}

function matches(el, sel) {
  const segs = sel.trim().split(/\s+/);
  const tail = segs.at(-1);
  const matchOne = (node, s) => {
    const tag = s.match(/^([a-z0-9]+)/i)?.[1];
    if (tag && node.tag !== tag.toLowerCase()) return false;
    for (const [, c] of s.matchAll(/\.([\w-]+)/g)) {
      if (!String(node.className ?? "").split(/\s+/).includes(c)) return false;
    }
    for (const [, k, v] of s.matchAll(/\[([^=\]]+)(?:="([^"]*)")?\]/g)) {
      if (k.startsWith("data-")) {
        const dk = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        if (v === undefined ? !(dk in node.dataset) : node.dataset[dk] !== v) return false;
      } else if (v === undefined ? !(k in node.attrs) : node.attrs[k] !== v) return false;
    }
    return true;
  };
  if (!matchOne(el, tail)) return false;
  if (segs.length === 1) return true;
  let cur = el.parent;
  for (let i = segs.length - 2; i >= 0; i--) {
    while (cur && !matchOne(cur, segs[i])) cur = cur.parent;
    if (!cur) return false;
    cur = cur.parent;
  }
  return true;
}

function setupHarness(said, currentCard, sound = null, read = null) {
  const doc = {
    createElement: (tag) => {
      const el = new MockEl(tag);
      el._doc = doc;
      return el;
    },
    createTextNode: (t) => new MockNode(t),
  };
  globalThis.document = doc;
  globalThis.Node ??= { DOCUMENT_POSITION_FOLLOWING: 4 };
  globalThis.ResizeObserver ??= class {
    observe() {}
    disconnect() {}
  };

  const view = new MockEl("dialog", "", "portrait");
  const text = new MockEl("div", "view-text");
  const head = new MockEl("div", "view-head");
  const list = new MockEl("section", "view-chat");
  const now = new MockEl("div", "view-now");
  const msg = new MockEl("div", "view-message");
  const cut = new MockEl("p", "view-cut");
  cut.textContent = "…";
  cut.hidden = true;
  const ask = new MockEl("p", "view-ask");
  const err = new MockEl("p", "view-error");
  const wrapup = new MockEl("p", "view-wrapup");
  const yours = new MockEl("section", "view-yours");
  const prompt = new MockEl("p", "view-prompt");
  const facts = new MockEl("dl", "view-facts");
  const state = new MockEl("p", "view-state");
  const mark = new MockEl("span", "mark");
  const words = new MockEl("span", "words");
  const task = new MockEl("h3", "view-task");
  const acts = new MockEl("div", "view-acts");
  const newest = new MockEl("button", "view-newest");
  const note = new MockEl("span", "note");
  for (const el of [view, text, head, list, now, msg, cut, ask, err, wrapup, yours, prompt, facts, state, mark, words, task, acts, newest, note]) {
    el._doc = doc;
  }
  view._connected = true;
  doc.body = new MockEl("body");
  doc.body._doc = doc;
  doc.activeElement = doc.body;
  mark.dataset.badge = "workingfalse";
  state.append(mark, words);
  head.append(state, task);
  yours.append(prompt);
  now.append(ask, err, msg, cut, wrapup, yours, facts);
  text.append(head, list, now);
  acts.append(newest, note);
  view.append(text, acts);

  const copied = [];
  const chat = createChat({
    view,
    read: read ?? (async () => ({ said, older: null, newer: said.length, more: false, anew: false })),
    copy: async (t) => copied.push(t),
    sound,
  });
  const c = {
    id: "s1",
    status: "working",
    quiet: false,
    tone: "working",
    badge: "",
    pill: { label: "working", age: "1m" },
    task: "Test",
    ask: null,
    error: null,
    message: currentCard.message,
    messageAt: 100,
    messageCut: Boolean(currentCard.messageCut),
    wrapup: null,
    prompt: currentCard.prompt ?? "",
    asked: currentCard.prompt ?? "",
    alsoIn: [],
    helpersIn: [],
    ...currentCard,
  };
  return { view, list, msg, cut, prompt, note, copied, chat, c };
}

async function openChat(said, current, sound = null) {
  const fullSaid = [...said, { kind: "you", text: current.prompt ?? "Current prompt", at: null }, { kind: "agent", text: current.message, at: null }];
  const h = setupHarness(fullSaid, current, sound);
  h.chat.open(h.c);
  await new Promise((r) => setTimeout(r, 0));
  h.chat.follow(h.c, (told) => fillTold(h.view, told, current.whole ?? null));
  return h;
}

const baseCard = { message: "Current reply", prompt: "Current prompt" };

test("a table renders as a table in both chat history and current message", async () => {
  const md = "| Repo | Result |\n|---|---|\n| klepsydra | pass |";
  const h = await openChat(
    [{ kind: "agent", text: md, at: null }],
    { ...baseCard, message: md },
  );
  const agent = h.list.querySelector(".chat-agent .chat-words");
  for (const box of [agent, h.msg]) {
    assert.equal(box.querySelectorAll("table").length, 1);
    assert.deepEqual(box.querySelectorAll("th").map((e) => e.textContent), ["Repo", "Result"]);
    assert.deepEqual(box.querySelectorAll("td").map((e) => e.textContent), ["klepsydra", "pass"]);
    assert.ok(box.querySelector(".q-table"), "table is wrapped in scrollable .q-table");
  }
});

test("an escaped pipe inside a table cell stays inside that cell", async () => {
  const md = "| Left | Right |\n|---|---|\n| a\\|b | ok |";
  const h = await openChat([{ kind: "agent", text: md, at: null }], baseCard);
  const cells = h.list.querySelectorAll(".chat-agent td").map((e) => e.textContent);
  assert.deepEqual(cells, ["a|b", "ok"]);
});

test("a cut-off table draws without throwing", async () => {
  const partial = "| Repo | State |\n|---|---|\n| a | 1\n| b |";
  const h = await openChat([{ kind: "agent", text: partial, at: null }], { ...baseCard, message: partial, messageCut: true });
  assert.equal(h.msg.querySelectorAll("table").length, 1);
  for (const cut of ["| Repo | State |\n|---|--", "| Repo | State |\n|---|--…"]) {
    await assert.doesNotReject(() => openChat([{ kind: "agent", text: cut, at: null }], { ...baseCard, message: cut, messageCut: true }));
  }
});

test("a code block that holds pipes renders as code, never as a table", async () => {
  const md = "```sh\n| a | b |\n|---|---|\n```";
  const h = await openChat([{ kind: "agent", text: md, at: null }], baseCard);
  const agent = h.list.querySelector(".chat-agent .chat-words");
  assert.equal(agent.querySelectorAll("table").length, 0);
  assert.equal(agent.querySelectorAll("pre code").length, 1);
  assert.equal(agent.querySelector("pre code").textContent, "| a | b |\n|---|---|");
});

test("raw HTML and HTML comments in a reply show as text, never markup or hidden", async () => {
  const md = "before <b>bold</b> <!-- keep me -->\n\n<script>alert(1)</script>\n\n<!-- block comment -->";
  const h = await openChat([{ kind: "agent", text: md, at: null }], { ...baseCard, message: md });
  for (const box of [h.list.querySelector(".chat-agent .chat-words"), h.msg]) {
    assert.equal(box.querySelectorAll("b, script").length, 0);
    assert.ok(box.textContent.includes("<b>bold</b>"));
    assert.ok(box.textContent.includes("<!-- keep me -->"));
    assert.ok(box.textContent.includes("<script>alert(1)</script>"));
    assert.ok(box.textContent.includes("<!-- block comment -->"));
    assert.ok(box.querySelectorAll(".q-html").length >= 1);
  }
});

test("lists render as ul/ol items", async () => {
  const md = "- first\n  - nested\n3. third";
  const h = await openChat([{ kind: "agent", text: md, at: null }], { ...baseCard, message: md });
  for (const box of [h.list.querySelector(".chat-agent .chat-words"), h.msg]) {
    assert.equal(box.querySelectorAll("ul").length, 2);
    assert.equal(box.querySelectorAll("ol").length, 1);
    assert.equal(box.querySelector("ol").getAttribute("start"), "3");
    assert.deepEqual(box.querySelectorAll("li").map((e) => e.textContent), ["firstnested", "nested", "third"]);
  }
});

test("links are clickable spans that copy their URL, keep tooltip and screen-reader name, never href", async () => {
  const md = "See [the PR](https://github.com/ajbarea/klepsydra/pull/1) and [bad](javascript:alert(1)).";
  const h = await openChat([{ kind: "agent", text: md, at: null }], { ...baseCard, message: md });
  for (const box of [h.list.querySelector(".chat-agent .chat-words"), h.msg]) {
    assert.equal(box.querySelectorAll("a, [href]").length, 0);
    assert.equal(box.querySelectorAll("button.q-copy").filter((b) => b.textContent === "Copy link").length, 0, "no extra Copy link button");
    const links = box.querySelectorAll(".q-link");
    assert.equal(links.length, 1);
    assert.equal(links[0].textContent, "the PR");
    assert.equal(links[0].getAttribute("role"), "button");
    assert.equal(links[0].getAttribute("aria-label"), "Copy link: the PR");
    assert.equal(links[0].getAttribute("data-tip"), "https://github.com/ajbarea/klepsydra/pull/1");
  }
});

test("Copy gives the original markdown text, and code/link controls copy their own text", async () => {
  const md = "See [docs](https://example.com/a)\n\n```js\nconst x = 1;\n```";
  const h = await openChat([{ kind: "agent", text: md, at: null }], baseCard);
  const copyBtn = h.list.querySelector(".chat-copy");
  // Simulate click bubbling up to list listener
  for (const fn of h.list.listeners.click ?? []) await fn({ target: copyBtn });
  assert.deepEqual(h.copied, [md]);

  // Code block Copy button and inline link inside the reply
  const codeCopy = h.list.querySelector(".q-code .q-copy");
  assert.ok(codeCopy);
  codeCopy.click();
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(h.copied.at(-1), "const x = 1;");

  const linkEl = h.list.querySelector(".q-link");
  assert.ok(linkEl);
  assert.equal(linkEl.tabIndex, -1, "history link is inert while at current message");
  linkEl.click();
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(h.copied.at(-1), "https://example.com/a");
  assert.equal(linkEl.textContent, "docs", "link keeps its sentence text after copying");
});

test("a reply keryx kept has a play button; it says which reply, and which of them plays", async () => {
  const said = [
    { kind: "agent", text: "Done.", at: 10, mark: "aa" },
    { kind: "agent", text: "Never spoken.", at: 20, mark: "bb" },
    { kind: "agent", text: "Done.", at: 30, mark: "aa" },
    { kind: "you", text: "Thanks", at: 35 },
    { kind: "agent", text: "No mark.", at: 40 },
  ];
  let marks = ["aa"];
  const asked = [];
  const pressed = [];
  const now = { key: null };
  const sound = {
    kept: async (id) => (asked.push(id), marks),
    button: () => Object.assign(new MockEl("button", "play"), { hidden: true }),
    playing: (id, key) => id === "s1" && key === now.key,
    paint: (b, { playing, hidden, words }) => Object.assign(b, { hidden, playing, words }),
    press: (id, kept) => pressed.push([id, kept]),
  };
  const h = await openChat(said, baseCard, sound);
  const plays = () => h.list.querySelectorAll(".play").slice(0, 4).map((b) => [!b.hidden, Boolean(b.playing)]);
  assert.deepEqual(asked, ["s1"], "asked for once as the view opens");
  assert.deepEqual(plays(), [[true, false], [false, false], [true, false], [false, false]]);
  const second = h.list.querySelectorAll(".play")[2];
  assert.equal(second.words, "Done.");
  assert.equal(second.getAttribute("tabindex"), "-1", "out of the Tab order with the rest of the history");
  for (const fn of h.list.listeners.click) await fn({ target: second });
  assert.deepEqual(pressed, [["s1", { mark: "aa", key: "aa 30" }]]);
  assert.deepEqual(h.copied, [], "a play is no copy");
  now.key = "aa 30";
  h.chat.follow(h.c, () => {});
  assert.deepEqual(plays(), [[true, false], [false, false], [true, true], [false, false]], "the same words said earlier do not play");
  assert.deepEqual(h.list.querySelectorAll(".chat-agent").map((el) => "data-playing" in el.attrs), [false, false, true, false]);
  now.key = null;
  h.chat.follow(h.c, () => {});
  assert.ok(!plays().some(([, playing]) => playing));
  marks = [];
  h.chat.close();
  h.chat.open(h.c);
  await new Promise((r) => setTimeout(r, 0));
  assert.ok(!plays().some(([shown]) => shown), "none kept, none offered");
  h.chat.close();
});

test("which replies were kept: the last question's answer counts, never one of a conversation that shut", async () => {
  const turn = () => new Promise((r) => setTimeout(r, 0));
  const waits = [];
  const sound = {
    kept: (id) => new Promise((answer, fail) => waits.push({ id, answer, fail })),
    button: () => Object.assign(new MockEl("button", "play"), { hidden: true }),
    playing: () => false,
    paint: (b, { hidden }) => { b.hidden = hidden; b.painted = (b.painted ?? 0) + 1; },
    press: async () => "it is gone",
  };
  const said = [{ kind: "agent", text: "One.", at: 10, mark: "aa" }, { kind: "agent", text: "Two.", at: 20, mark: "bb" }];
  const h = await openChat(said, { ...baseCard, clipAt: null }, sound);
  const shown = () => h.list.querySelectorAll(".play").slice(0, 2).map((b) => !b.hidden);
  assert.equal(waits.length, 1);
  h.chat.follow({ ...h.c, clipAt: 7 }, () => {});
  assert.equal(waits.length, 2, "a new clip: asked again with no new message");
  h.chat.follow({ ...h.c, clipAt: 7 }, () => {});
  assert.equal(waits.length, 2, "once");
  waits[1].answer(["aa", "bb"]);
  await turn();
  waits[0].answer(["aa"]);
  await turn();
  assert.deepEqual(shown(), [true, true], "the earlier question's late answer changes nothing");
  const first = h.list.querySelectorAll(".play")[0];
  const painted = first.painted;
  h.chat.paint();
  assert.equal(first.painted, painted, "nothing new to show, nothing painted");
  for (const fn of h.list.listeners.click) await fn({ target: first });
  assert.equal(waits.length, 3, "one that could not be played: asked again");
  waits[2].answer(["bb"]);
  await turn();
  assert.deepEqual(shown(), [false, true]);
  h.chat.follow({ ...h.c, clipAt: 8 }, () => {});
  h.chat.close();
  h.chat.open(h.c);
  await turn();
  assert.deepEqual(shown(), [false, false], "nothing is known yet as it opens");
  waits[3].answer(["aa", "bb"]);
  await turn();
  assert.deepEqual(shown(), [false, false], "nor from before it opened");
  h.chat.close();
});

test("a reply's kept copy may come seconds after its clip: asked for once more, and not once the view has shut", async (t) => {
  let asked = 0;
  const sound = { kept: async () => (asked++, []), button: () => new MockEl("button", "play"), playing: () => false, paint: () => {}, press: async () => null };
  const h = await openChat([{ kind: "agent", text: "One.", at: 10, mark: "aa" }], { ...baseCard, clipAt: 1 }, sound);
  h.chat.close();
  t.mock.timers.enable({ apis: ["setTimeout"] });
  asked = 0;
  h.chat.open(h.c);
  for (let n = 0; n < 20; n++) await null;
  assert.equal(asked, 1);
  t.mock.timers.tick(5000);
  assert.equal(asked, 2);
  t.mock.timers.tick(60_000);
  assert.equal(asked, 2, "no timer goes on");
  h.chat.follow({ ...h.c, clipAt: 2 }, () => {});
  assert.equal(asked, 3);
  t.mock.timers.tick(3000);
  h.chat.follow({ ...h.c, clipAt: 3 }, () => {});
  assert.equal(asked, 4);
  t.mock.timers.tick(4999);
  assert.equal(asked, 4, "one more time after the last, not after each");
  t.mock.timers.tick(1);
  assert.equal(asked, 5);
  h.chat.follow({ ...h.c, clipAt: 4 }, () => {});
  assert.equal(asked, 6);
  h.chat.close();
  t.mock.timers.tick(60_000);
  assert.equal(asked, 6);
});

test("what a person typed stays as typed, never rendered as markdown", async () => {
  const typed = "| a | b |\n|---|---|\n| **1** | `2` |";
  const h = await openChat([{ kind: "you", text: typed, at: null }], { ...baseCard, prompt: typed });
  const you = h.list.querySelector(".chat-you .chat-words");
  assert.equal(you.querySelectorAll("table, strong, code").length, 0);
  assert.equal(you.textContent, typed);
  assert.equal(h.prompt.querySelectorAll("table, strong, code").length, 0);
  assert.equal(h.prompt.textContent, typed);
});

test("headings inside a reply stay small (h1 -> h3, h2 -> h4)", async () => {
  const md = "# Top\n\n## Next";
  const h = await openChat([{ kind: "agent", text: md, at: null }], { ...baseCard, message: md });
  const agent = h.list.querySelector(".chat-agent .chat-words");
  assert.equal(agent.querySelectorAll("h1, h2").length, 0);
  assert.equal(agent.querySelector("h3")?.textContent, "Top");
  assert.equal(agent.querySelector("h4")?.textContent, "Next");
});

test("unchanged messages are not redrawn", async () => {
  const md = "| A | B |\n|---|---|\n| 1 | 2 |";
  const h = await openChat([{ kind: "agent", text: md, at: null }], { ...baseCard, message: md });
  const agentTable = h.list.querySelector(".chat-agent table");
  const msgTable = h.msg.querySelector("table");
  assert.ok(agentTable && msgTable);
  h.chat.follow(h.c, (told) => fillTold(h.view, told, null));
  assert.equal(h.list.querySelector(".chat-agent table"), agentTable);
  assert.equal(h.msg.querySelector("table"), msgTable);
});

test("a growing reply keeps unchanged blocks, table scrollLeft, and keyboard focus", async () => {
  const headMd = "Paragraph zero.\n\n```sh\nmake test\n```\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n";
  const h = await openChat([], { ...baseCard, message: `${headMd}Tail one.` });
  const firstP = h.msg.children[0];
  const codeCopy = h.msg.querySelector(".q-code .q-copy");
  const wrap = h.msg.querySelector(".q-table");
  wrap.scrollLeft = 60;
  codeCopy.focus();
  assert.equal(h.msg.ownerDocument.activeElement, codeCopy);

  h.chat.follow({ ...h.c, message: `${headMd}Tail one.\n\nTail two.` }, (told) => fillTold(h.view, told, null));
  assert.equal(h.msg.children[0], firstP, "unchanged leading paragraph element is kept");
  assert.equal(h.msg.querySelector(".q-code .q-copy"), codeCopy, "unchanged code Copy button is kept");
  assert.equal(h.msg.querySelector(".q-table"), wrap, "unchanged table wrapper is kept");
  assert.equal(wrap.scrollLeft, 60, "table sideways scroll survives");
  assert.equal(h.msg.ownerDocument.activeElement, codeCopy, "focus survives");
});

test("when a focused wide table itself grows, repaint restores its scrollLeft and focus", async () => {
  const tableMd = "| A | B |\n|---|---|\n| 1 | 2 |";
  const h = await openChat([], { ...baseCard, message: tableMd });
  const wrap = h.msg.querySelector(".q-table");
  wrap.scrollWidth = 900;
  wrap.clientWidth = 300;
  const { watchTables } = await import("./fleet/markdown.js");
  watchTables(h.msg);
  wrap.scrollLeft = 75;
  wrap.focus();
  assert.equal(h.msg.ownerDocument.activeElement, wrap);

  // Simulate another row appended to the same table, keeping overflow after redraw
  const origAppend = h.msg.append.bind(h.msg);
  const origReplace = h.msg.replaceChildren.bind(h.msg);
  const widen = () => {
    const w = h.msg.querySelector(".q-table");
    if (w) { w.scrollWidth = 900; w.clientWidth = 300; }
  };
  h.msg.replaceChildren = (...n) => { origReplace(...n); widen(); };
  h.msg.append = (...n) => { origAppend(...n); widen(); };

  h.chat.follow({ ...h.c, message: `${tableMd}\n| 3 | 4 |` }, (told) => fillTold(h.view, told, null));
  const nextWrap = h.msg.querySelector(".q-table");
  assert.equal(nextWrap.scrollLeft, 75, "table sideways scroll restored across redraw");
  assert.equal(h.msg.ownerDocument.activeElement, nextWrap, "focus restored to redrawn table");
});

test("focused link inside a table keeps focus when that table starts to overflow", async () => {
  const md = "See [one](https://example.org/1).\n\n| A | B |\n|---|---|\n| short | [cell](https://example.org/cell) |\n| a | b |";
  const h = await openChat([], { ...baseCard, message: md });
  const cellLink = h.msg.querySelectorAll(".q-link")[1];
  assert.equal(cellLink.textContent, "cell");
  cellLink.focus();
  assert.equal(h.msg.ownerDocument.activeElement, cellLink);

  const origAppend = h.msg.append.bind(h.msg);
  const origReplace = h.msg.replaceChildren.bind(h.msg);
  const widen = () => {
    const w = h.msg.querySelector(".q-table");
    if (w) { w.scrollWidth = 900; w.clientWidth = 300; }
  };
  h.msg.replaceChildren = (...n) => { origReplace(...n); widen(); };
  h.msg.append = (...n) => { origAppend(...n); widen(); };

  h.chat.follow({ ...h.c, message: `${md}\n| wide | row |` }, (told) => fillTold(h.view, told, null));
  const active = h.msg.ownerDocument.activeElement;
  assert.equal(active.className, "q-link", "focus stays on the link rather than moving to the newly overflowing table wrapper");
  assert.equal(active.textContent, "cell");
});

test("a redraw gives focus back to the same control, wherever it now stands", async () => {
  const { renderMarkdown } = await import("./fleet/markdown.js");
  const h = await openChat([], { ...baseCard, message: "x" });
  const code = (...lines) => ["```sh", ...lines, "```"].join("\n");
  const [docs, more] = ["[guide](https://example.org/a)", "[more](https://example.org/b)"];
  // Focused (nth of a kind) before, the text after it, and what holds focus then.
  const cases = [
    ["Copy, a block added above", code("mine"), [".q-copy", 0], `${code("other")}\n\n${code("mine")}`, [".q-copy", 1]],
    ["Copy just pressed, a block added above", code("mine"), [".q-copy", 0], `${code("other")}\n\n${code("mine")}`, [".q-copy", 1], "Copied"],
    ["Copy, its own code grown", `${code("one")}\n\n${code("two")}`, [".q-copy", 1], `Intro ${docs}\n\n${code("one")}\n\n${code("two", "three")}`, [".q-copy", 1]],
    ["the second of two like links", `${docs} and ${docs}`, [".q-link", 1], `${more} first.\n\n${docs} and ${docs}`, [".q-link", 2]],
    ["a link whose words grew", `${docs} ${more}`, [".q-link", 1], `${docs} [more of it](https://example.org/b) end`, [".q-link", 1]],
    ["a link that is gone", `${docs}`, [".q-link", 0], "No link here.", null],
  ];
  for (const [name, before, [kind, n], after, want, says] of cases) {
    renderMarkdown(h.msg, before);
    const was = h.msg.querySelectorAll(kind)[n];
    if (says) was.textContent = says;
    was.focus();
    renderMarkdown(h.msg, after);
    const active = h.msg.ownerDocument.activeElement;
    if (want) assert.ok(active === h.msg.querySelectorAll(want[0])[want[1]], name);
    else assert.ok(active === h.msg.closest(".view-text"), `${name}: the box takes it`);
  }
});

test("deeply nested input that throws RangeError falls back to plain text and keeps chat history", async () => {
  const deep = "*a ".repeat(8000) + "b* ".repeat(8000);
  const h = await openChat(
    [{ kind: "agent", text: "Earlier reply.", at: null }, { kind: "agent", text: deep, at: null }],
    { ...baseCard, message: deep },
  );
  const agents = h.list.querySelectorAll(".chat-agent");
  assert.equal(agents.length, 2, "chat history is not left empty when one reply throws");
  assert.equal(agents[0].querySelector(".chat-words").textContent, "Earlier reply.");
  assert.equal(agents[1].querySelector(".chat-words").textContent, deep);
  assert.equal(h.msg.textContent, deep);

  // If a draw fails before the DOM updates (e.g. target throws), source is not remembered as drawn
  const { renderMarkdown } = await import("./fleet/markdown.js");
  const target = h.msg.ownerDocument.createElement("div");
  let failReplace = true;
  const origReplace = target.replaceChildren.bind(target);
  target.replaceChildren = (...nodes) => {
    if (failReplace) throw new RangeError("boom");
    origReplace(...nodes);
  };
  assert.throws(() => renderMarkdown(target, "Hello **world**"));
  failReplace = false;
  assert.equal(renderMarkdown(target, "Hello **world**"), true, "failed draw was not cached");
  assert.equal(target.querySelector("strong")?.textContent, "world");
});

test("cut mark shows outside markdown at every cut point, and vanishes once whole", async () => {
  const doc = "Intro words.\n\n| File | Note |\n|---|---|\n| a.js | ok |\n| b.js | done |\n\n```sh\nls\n```\nSee [guide](https://example.org/docs) end.";
  const h = setupHarness([], baseCard);
  h.chat.open(h.c);
  await new Promise((r) => setTimeout(r, 0));
  for (let i = 1; i < doc.length; i++) {
    const partial = { ...h.c, message: doc.slice(0, i), messageCut: true };
    h.chat.follow(partial, (told) => fillTold(h.view, told, null));
    assert.equal(h.cut.hidden, false, `cut mark visible at cut ${i}: ${JSON.stringify(doc.slice(Math.max(0, i - 8), i))}`);
    assert.equal(h.cut.textContent, "…");
    assert.ok(!h.msg.textContent.includes("…"), `cut mark is outside markdown at cut ${i}`);
  }
  h.chat.follow({ ...h.c, message: doc, messageCut: true }, (told) => fillTold(h.view, told, doc));
  assert.equal(h.cut.hidden, true, "cut mark hides when whole message arrives");

  // Carried cut message in history also keeps its cut mark outside markdown
  h.chat.follow({ ...h.c, message: doc.slice(0, 40), messageCut: true, messageAt: 101 }, (told) => fillTold(h.view, told, null));
  h.chat.follow({ ...h.c, message: "Next reply.", messageCut: false, messageAt: 102 }, (told) => fillTold(h.view, told, null));
  const carriedCut = h.list.querySelector(".chat-agent .chat-cut");
  assert.ok(carriedCut && !carriedCut.hidden);
  assert.equal(carriedCut.getAttribute("aria-label"), null, "cut mark uses visually hidden text instead of aria-label on <p>");
  assert.equal(carriedCut.children[0]?.getAttribute("aria-hidden"), "true");
  assert.equal(carriedCut.children[0]?.textContent, "…");
  assert.equal(carriedCut.children[1]?.className, "visually-hidden");
  assert.equal(carriedCut.children[1]?.textContent, "Message truncated");
  assert.ok(!h.list.querySelector(".chat-agent .chat-words").textContent.includes("…"));
});

test("a reply read whole (>300 chars) keeps no cut mark when carried into history", async () => {
  const whole = `${"More words to read here. ".repeat(20)}THE END.`;
  const h = setupHarness([], { ...baseCard, message: whole.slice(0, 300), messageCut: true, messageAt: 101 });
  h.chat.open(h.c);
  await new Promise((r) => setTimeout(r, 0));
  h.chat.follow(h.c, (told) => fillTold(h.view, told, whole));
  assert.equal(h.cut.hidden, true);
  assert.ok(h.msg.textContent.endsWith("THE END."));

  h.chat.follow({ ...h.c, message: "Next reply.", messageCut: false, messageAt: 102 }, (told) => fillTold(h.view, told, null));
  const agents = h.list.querySelectorAll(".chat-agent");
  const carried = agents.find((a) => a.querySelector(".chat-words").textContent.endsWith("THE END."));
  assert.ok(carried, "whole reply carried into history");
  assert.equal(carried.querySelector(".chat-cut"), null, "complete carried reply has no cut mark");
});

test("a cut message that went up before the file held it stands once when the file does, and is no news", async () => {
  const whole = "More words to read here. ".repeat(40);
  const pages = [[{ kind: "you", text: "Go", at: null }], [{ kind: "agent", text: whole, at: null }, { kind: "agent", text: "Next reply.", at: null }]];
  const read = async () => ({ said: pages.shift() ?? [], older: null, newer: 1, more: false, anew: false });
  const h = setupHarness([], { ...baseCard, prompt: "Go", message: whole.slice(0, 601), messageCut: true, messageAt: 101 }, null, read);
  const tick = () => new Promise((r) => setTimeout(r, 0));
  const show = (c) => h.chat.follow({ ...h.c, ...c }, (told) => fillTold(h.view, told, null));
  h.chat.open(h.c);
  await tick();
  show({}); // seen: the card's message, which the file does not hold yet
  const now = h.view.querySelector(".view-now");
  for (const el of [now, ...now.children]) el.getBoundingClientRect = () => ({ top: 500, bottom: 600, left: 0, right: 100, width: 100, height: 100 }); // one reads further up
  show({ message: "Next reply.", messageCut: false, messageAt: 102 });
  assert.equal(h.list.querySelectorAll(".chat-agent").length, 1, "carried");
  await tick();
  await tick();
  assert.equal(pages.length, 0, "the file was read again");
  assert.deepEqual(h.list.querySelectorAll(".chat-agent .chat-words").map((e) => e.textContent.trim()), [whole.trim()], "once, and whole now");
  assert.equal(h.view.querySelector(".view-newest").textContent, "Jump to newest (1 new)", "only the next one is new");
});

test("a cut prompt says so once in the view", () => {
  const c = card({ session_id: "s", status: "working", status_at: 1, prompt: { text: "Go on with it. ".repeat(60).slice(0, 601), at: 1 } }, { characters: {}, voices: {} }, 2000);
  const h = setupHarness([], baseCard);
  fillTold(h.view, c, null);
  assert.match(h.prompt.textContent, /[^\u2026]\u2026$/);
});

test("deep blockquotes and nested lists past parser limit render as plain text without dropping text", async () => {
  const quote = `${">".repeat(120)} deep`;
  const list = Array.from({ length: 300 }, (_, i) => `${"  ".repeat(i)}- L${i}`).join("\n");
  const h = await openChat([{ kind: "agent", text: list, at: null }], { ...baseCard, message: quote });
  assert.ok(h.msg.textContent.includes("deep"), "text under 120 > marks is not dropped");
  assert.equal(h.msg.textContent, quote);
  const histText = h.list.querySelector(".chat-agent .chat-words").textContent;
  assert.ok(histText.includes("L299"), "list items past nesting limit are not dropped");
  assert.equal(histText, list);
});

test("chat Copy button label excludes code Copy buttons and separates blocks", async () => {
  const md = "## Done\n\nMerged [#1](https://example.org/1) and [#2](https://example.org/2).\n\n```sh\nls\n```";
  const h = await openChat([{ kind: "agent", text: md, at: null }], baseCard);
  const label = h.list.querySelector(".chat-copy").getAttribute("aria-label");
  assert.equal(label, "Copy the answer: Done Merged #1 and #2. ls");
  assert.ok(!label.includes("Copy link") && !label.includes("DoneMerged"));
});

test("refused link copy names the link in note; wide table region is named by its first headings", async () => {
  const md = "| Repo | Metric | Before | After |\n|---|---|---|---|\n| klepsydra | Render | 165 | 163 |\n\nSee [guide](https://example.org/docs).";
  const h = setupHarness([], { ...baseCard, message: md });
  const failChat = createChat({
    view: h.msg.parent.parent.parent,
    read: async () => ({ said: [{ kind: "you", text: "q", at: null }, { kind: "agent", text: md, at: null }], older: null, newer: 2, more: false, anew: false }),
    copy: async () => { throw new Error("denied"); },
  });
  failChat.open(h.c);
  await new Promise((r) => setTimeout(r, 0));
  failChat.follow(h.c, (told, copy) => fillTold(h.msg.parent.parent.parent, told, null, copy));

  const link = h.msg.querySelector(".q-link");
  link.click();
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(h.note.textContent, "Could not copy. The link is https://example.org/docs");

  const wrap = h.msg.querySelector(".q-table");
  wrap.scrollWidth = 900;
  wrap.clientWidth = 300;
  const { watchTables } = await import("./fleet/markdown.js");
  watchTables(h.msg);
  assert.equal(wrap.getAttribute("aria-label"), "Table: Repo, Metric, Before");
});
