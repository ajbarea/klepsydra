// Needs you and Agents: the model behind every number, the keys, Done
// and Undo, the toasts' events, the lanes and the layout pref.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { execFileSync } from "node:child_process";

globalThis.window ??= {};
const { needsModel, dueOf, dueLabel, itemParts, dueNow } = await import("./fleet/needs.js");
const { asksCount, parse, sections, toTree } = await import("./fleet/queue.js");
const rooms = await import("./fleet/rooms.js");
const { LAYOUTS, DEFAULT_LAYOUT, parseLayout, keyAction, transitions, lanes, pinFirst, createDone, autoOpens, swipeDone, go, viewOf } = rooms;

const read = (p) => readFileSync(new URL(`../${p}`, import.meta.url), "utf8");
const TODAY = new Date(2026, 10, 25, 9, 30); // Wed 11-25

// The real file's shape, its words made up: a title line, sections, nested
// steps, links, done items and dates written as the agents write them.
const FILE = `# Needs you

Your list, soonest first.

## Today (Wed 11-25)

- 📋 **Alpha review (Wed 11-25):** read the brief, then [the PR](https://example.com/pr/1).
- ✅ **Bravo:** done already.

## Coming up

- 📋 **Thu 11-27, 9:30 am: cedar meeting.** Bring the notes [doc](https://example.com/doc?id=2&x=1).
  - 📋 nested step one [inner](https://example.com/inner)
  - ✅ nested done
- 📋 **Delta 12-06: ember deadline** (two pages).
- 📋 Plain item with no bold and no date
- ✅ **Echo:** old.

## When convenient

- 📋 **Fable:** [notes/plan.md](notes/plan.md) and \`code\`.
`;

test("one parse drives every number: the room lists exactly what the header counts", () => {
  const m = needsModel(FILE, TODAY);
  assert.equal(m.count, m.items.length);
  assert.equal(m.count, asksCount(sections(toTree(parse(FILE)))));
  assert.equal(m.count, 5, "done items and nested steps never count");
  assert.deepEqual(
    m.items.map((i) => i.title),
    ["Alpha review (Wed 11-25)", "Thu 11-27, 9:30 am: cedar meeting", "Delta 12-06: ember deadline", "Plain item with no bold and no date", "Fable"],
  );
  assert.deepEqual(
    m.items.map((i) => i.section),
    ["Today (Wed 11-25)", "Coming up", "Coming up", "Coming up", "When convenient"],
  );
  for (const shape of ["scripts/fixtures/needs-you-shape.md", "scripts/fixtures/needs-demo.md"]) {
    const text = read(shape);
    const n = needsModel(text, TODAY);
    assert.equal(n.count, asksCount(sections(toTree(parse(text)))) ?? 0, shape);
  }
});

test("an item's block is its exact source lines, nested lines too, which Done sends to the app", () => {
  const m = needsModel(FILE, TODAY);
  const cedar = m.items[1];
  assert.equal(
    cedar.block,
    "- 📋 **Thu 11-27, 9:30 am: cedar meeting.** Bring the notes [doc](https://example.com/doc?id=2&x=1).\n  - 📋 nested step one [inner](https://example.com/inner)\n  - ✅ nested done",
  );
  for (const item of m.items) assert.ok(FILE.includes(item.block), item.title);
  assert.deepEqual(
    cedar.links.map((l) => l.url),
    ["https://example.com/doc?id=2&x=1", "https://example.com/inner"],
  );
  assert.deepEqual(m.items[4].links, [], "a relative link is not offered");
  const crlf = needsModel(FILE.replace(/\n/g, "\r\n"), TODAY);
  assert.equal(crlf.items[1].block, cedar.block, "CRLF files give the same block");
});

test("a loose list's item ends at its last text line, not the blank line after it", () => {
  const m = needsModel("- 📋 a\n\n  more of a\n\n- 📋 b\n\n## Later\n", TODAY);
  assert.deepEqual(
    m.items.map((i) => i.block),
    ["- 📋 a\n\n  more of a", "- 📋 b"],
  );
});

test("an empty list item is an item with no title, never a crash", () => {
  for (const text of ["-\n", "- \n", "- 📋\n", "1.\n", "- a\n-\n- b\n"]) {
    const m = needsModel(text, TODAY);
    assert.ok(m.items.every((i) => typeof i.title === "string" && typeof i.block === "string"), JSON.stringify(text));
  }
  assert.deepEqual(needsModel("- a\n-\n- b\n", TODAY).items.map((i) => [i.title, i.line]), [["a", 0], ["(untitled item)", 1], ["b", 2]]);
});

test("a lone carriage return ends a line for the blocks as it does for the parser", () => {
  const m = needsModel("- 📋 a\rb\n- 📋 c\n- 📋 d\n", TODAY);
  assert.deepEqual(
    m.items.map((i) => [i.title, i.block, i.line]),
    [
      ["a b", "- 📋 a\nb", 0],
      ["c", "- 📋 c", 2],
      ["d", "- 📋 d", 3],
    ],
  );
});

test("each item's block is the source lines from its line on, whatever the line endings and shapes", () => {
  // Shapes where an item ends at something other than a sibling: a rule, a fence, a quote, HTML,
  // a blank line then an indented paragraph, an indented heading, an empty item, an ordered list's sub-items.
  const SHAPES = "- 📋 a\n---\n- b\n***\n* c\n  # inside\n- d\n\n  more of d\n- e\n```\ncode\n```\n- f\n> quote\n- g\n<div>x</div>\n\n -  h\n   - i\n1. j\n  - k\n-\n- l\n";
  for (const eol of ["\n", "\r\n", "\r"]) for (const base of [FILE, SHAPES]) {
    const text = base.replaceAll("\n", eol);
    const lines = text.split(/\r\n?|\n/);
    for (const i of needsModel(text, TODAY).items) {
      assert.equal(lines.slice(i.line, i.line + i.block.split("\n").length).join("\n"), i.block, JSON.stringify([eol, i.title]));
    }
  }
});

test("an item opens only links the app will open: https and written in its block as it stands", () => {
  const m = needsModel("- 📋 **A:** [x](https://ex.com/Café) [y](http://ex.com/) [z](https://ex.com/ok?a=1&b=2) <mailto:a@b.c>\n", TODAY);
  assert.deepEqual(
    m.items[0].links.map((l) => [l.url, l.opens]),
    [
      ["https://ex.com/Caf%C3%A9", false],
      ["http://ex.com/", false],
      ["https://ex.com/ok?a=1&b=2", true],
      ["mailto:a@b.c", false],
    ],
  );
});

test("two identical items keep distinct keys", () => {
  const m = needsModel("- 📋 same\n- 📋 same\n", TODAY);
  assert.equal(m.count, 2);
  assert.notEqual(m.items[0].key, m.items[1].key);
  assert.equal(m.items[0].block, m.items[1].block);
});

test("details render the item's markdown, never its raw link syntax", () => {
  const li = toTree(parse("- 📋 **T:** see [x](https://example.com/a)"))[0].kids[0];
  const { title, detail } = itemParts(li);
  assert.equal(title, "T");
  const flat = JSON.stringify(detail);
  assert.ok(!flat.includes("](https://"), flat);
  assert.ok(flat.includes('"link":"https://example.com/a"'), flat);
});

test("due dates: the first date the item names, nearest today, shown as a date", () => {
  assert.equal(dueOf("Wed 11-25 review", TODAY)?.toDateString(), new Date(2026, 10, 25).toDateString());
  assert.equal(dueOf("by 12-06", TODAY)?.toDateString(), new Date(2026, 11, 6).toDateString());
  assert.equal(dueOf("Jan 3 kickoff", TODAY)?.getFullYear(), 2027, "a date past New Year is next year's");
  assert.equal(dueOf("2026-12-10 due", TODAY)?.getDate(), 10);
  assert.equal(dueOf("Dec 6", TODAY)?.getMonth(), 11);
  assert.equal(dueOf("Delta 12-06: deadline", TODAY)?.getDate(), 6, "a colon after the date");
  assert.equal(dueOf("Thu 11-27, 9:30-10:00 am", TODAY)?.getDate(), 27, "the date, not the time range");
  for (const none of ["9:30-10:00 slot", "#12-3", "55-03", "1.5-2 hours", "no date at all", "13-40"]) assert.equal(dueOf(none, TODAY), null, none);
  // Words and counts that only look like dates.
  for (const none of ["Review the deck 2 times", "Decide 3 options", "Write 2-3 paragraphs", "a 10-20 minutes read", "Marching 4 abreast", "you may 2 of them", "Junior 5"]) {
    assert.equal(dueOf(none, TODAY), null, none);
  }
  assert.equal(dueOf("December 6 deadline", TODAY)?.getDate(), 6);
  assert.equal(dueOf("Sept. 9", TODAY)?.getMonth(), 8);
  assert.equal(dueOf("Mon 1-4 kickoff", TODAY)?.getDate(), 4, "a weekday before it makes a short date a date");
  assert.equal(dueOf("by 01-05", TODAY)?.getMonth(), 0);
  for (const none of ["rounds 1-10", "between 3-10 items", "techne#189 r1-10", "A6 4-11pm", "Python 3-12", "by 1-05"]) assert.equal(dueOf(none, TODAY), null, none);
  assert.deepEqual(dueLabel(new Date(2026, 10, 25), TODAY), { label: "Today", tone: "today", days: 0 });
  assert.equal(dueLabel(new Date(2026, 10, 26), TODAY).label, "Tomorrow, Thu 11-26");
  assert.equal(dueLabel(new Date(2026, 10, 27), TODAY).tone, "soon");
  assert.equal(dueLabel(new Date(2026, 11, 6), TODAY).label, "Sun 12-06");
  assert.equal(dueLabel(new Date(2026, 11, 6), TODAY).tone, "later");
  assert.equal(dueLabel(new Date(2026, 10, 20), TODAY).tone, "past");
});

test("the next dated item is the soonest from today on; past dates are not next", () => {
  const m = needsModel(FILE, TODAY);
  assert.equal(m.next.title, "Alpha review (Wed 11-25)");
  const later = needsModel(FILE, new Date(2026, 10, 28));
  assert.equal(later.next.title, "Delta 12-06: ember deadline");
  assert.ok(dueNow(m.items[0], TODAY) && !dueNow(m.items[2], TODAY));
  assert.equal(needsModel("", TODAY).next, null);
});

test("Done sends the item's block to the app and Undo puts back that block alone, once", async () => {
  const calls = [];
  const invoke = async (cmd, args) => {
    calls.push([cmd, args]);
    if (cmd === "needs_done") return { undo: { block: args.block, after: "above", at: 3 }, text: "after done" };
    return "after undo";
  };
  const writer = createDone(invoke);
  const item = needsModel(FILE, TODAY).items[1];
  assert.equal(item.line, 11, "the line the item starts on, as the app counts lines");
  assert.deepEqual(await writer.done(item, FILE), { ok: true, text: "after done" });
  assert.ok(writer.undoable);
  assert.deepEqual(await writer.undo(), { ok: true, text: "after undo" });
  assert.deepEqual(await writer.undo(), { ok: false, why: null }, "a second Undo does nothing");
  assert.deepEqual(calls, [
    ["needs_done", { seen: FILE, block: item.block, line: 11 }],
    ["needs_undo", { undo: { block: item.block, after: "above", at: 3 } }],
  ]);
});

test("an Undo window ends only its own Done, never a later one's", async () => {
  let n = 0;
  const writer = createDone(async (cmd) => (cmd === "needs_done" ? { undo: { block: "- x", after: null, at: n++ }, text: "" } : ""));
  const [a, b] = needsModel(FILE, TODAY).items;
  await writer.done(a);
  const endsA = writer.expiry();
  await writer.done(b);
  endsA();
  assert.equal(writer.undoable, true, "the second Done can still be undone");
  writer.expiry()();
  assert.equal(writer.undoable, false);
});

test("Done runs one at a time, so a held key cannot remove several rows", { timeout: 5000 }, async () => {
  let release;
  const calls = [];
  const writer = createDone((cmd, args) => {
    calls.push(cmd);
    return new Promise((r) => {
      release = () => r({ undo: { block: args.block, after: null, at: 0 }, text: "" });
    });
  });
  const [a, b] = needsModel(FILE, TODAY).items;
  const first = writer.done(a);
  assert.deepEqual(await writer.done(b), { ok: false, why: null });
  release();
  await first;
  assert.deepEqual(calls, ["needs_done"]);
});

test("a refused Done says why and leaves nothing to undo", async () => {
  const writer = createDone(async () => {
    throw "That item is no longer in the Needs you file";
  });
  const r = await writer.done(needsModel(FILE, TODAY).items[0]);
  assert.equal(r.ok, false);
  assert.match(r.why, /no longer/);
  assert.equal(writer.undoable, false);
});

test("a blocked row answers through the wall's jump, with the card's id and session name", () => {
  const src = read("src/fleet/rooms.js");
  assert.match(src, /invoke\("jump_to_terminal", \{ id: c\.id, name: c\.session \?\? "" \}\)/);
  assert.doesNotMatch(read("src/fleet/wall.js"), /\brequest\(/, "the wrap-up request is a value, not a function");
});

test("block and finish events are keyed by session_id, blocks first, none on the first look", () => {
  const s = (session_id, status) => ({ session_id, status });
  assert.deepEqual(transitions(null, [s("a", "needs_you")]), []);
  const before = new Map([
    ["a", "working"],
    ["b", "working"],
    ["c", "needs_you"],
  ]);
  assert.deepEqual(transitions(before, [s("a", "done"), s("b", "needs_you"), s("c", "needs_you")]), [
    { id: "b", kind: "blocked" },
    { id: "a", kind: "finished" },
  ]);
  assert.deepEqual(transitions(new Map([["a", "needs_you?"]]), [s("a", "needs_you")]), [], "a quiet needs-you is not a new block");
});

test("E opens its panel on a block only when nobody is typing and no dialog is open", () => {
  assert.equal(autoOpens({ layout: "E", typing: false, modal: false }), true);
  assert.equal(autoOpens({ layout: "E", typing: true, modal: false }), false);
  assert.equal(autoOpens({ layout: "E", typing: false, modal: true }), false);
  for (const l of ["B", "D"]) assert.equal(autoOpens({ layout: l, typing: false, modal: false }), false);
});

test("keys: N, A, Esc and the room's letters; never with a modifier, a repeat, a dialog, typing, or Enter on a control", () => {
  const k = (key, more = {}) => ({ key, ctrlKey: false, metaKey: false, altKey: false, repeat: false, defaultPrevented: false, ...more });
  const needs = { view: "needs", typing: false, modal: false, control: false, jump: false };
  const agents = { ...needs, view: "agents" };
  assert.equal(keyAction(k("n"), agents), "needs");
  assert.equal(keyAction(k("N"), agents), "needs");
  assert.equal(keyAction(k("a"), needs), "agents");
  assert.equal(keyAction(k("Escape"), needs), "back");
  assert.equal(keyAction(k("Escape"), agents), null);
  for (const [key, act] of [["j", "down"], ["ArrowDown", "down"], ["k", "up"], ["o", "open"], ["Enter", "open"], ["e", "done"], ["u", "undo"], ["c", "copy"]])
    assert.equal(keyAction(k(key), needs), act, key);
  for (const key of ["j", "o", "e", "u", "c"]) assert.equal(keyAction(k(key), agents), null, `${key} outside the room`);
  for (const mod of ["ctrlKey", "metaKey", "altKey"]) {
    assert.equal(keyAction(k("c", { [mod]: true }), needs), null, `${mod}+C copies the selection`);
    assert.equal(keyAction(k("n", { [mod]: true }), agents), null);
  }
  for (const key of ["e", "n", "a", "u", "c", "o", "Enter", "Escape"]) assert.equal(keyAction(k(key, { repeat: true }), needs), null, `held ${key}`);
  assert.equal(keyAction(k("j", { repeat: true }), needs), "down", "holding j moves on");
  for (const key of ["n", "a", "Escape", "e"]) {
    assert.equal(keyAction(k(key), { ...needs, modal: true }), null, `${key} behind a dialog`);
    assert.equal(keyAction(k(key), { ...needs, typing: true }), null, `${key} while typing`);
  }
  assert.equal(keyAction(k("Enter"), { ...needs, control: true }), null, "Enter on a focused button is the button's");
  assert.equal(keyAction(k("Enter"), { ...needs, control: true, jump: true }), null);
  assert.equal(keyAction(k("Enter"), { ...agents, jump: true }), "jump");
  assert.equal(keyAction(k("Enter"), agents), null, "no Undo by Enter: Enter after E is not Undo");
  assert.equal(keyAction(k("e", { defaultPrevented: true }), needs), null);
});

test("keys: T opens Today and Esc leaves it; W A S D are the clock's there, not the wall's (#656)", () => {
  const k = (key, more = {}) => ({ key, ctrlKey: false, metaKey: false, altKey: false, repeat: false, defaultPrevented: false, ...more });
  const day = { view: "day", typing: false, modal: false, control: false, jump: false };
  const agents = { ...day, view: "agents" };
  assert.equal(keyAction(k("t"), agents), "day");
  assert.equal(keyAction(k("T"), { ...day, view: "needs" }), "day");
  assert.equal(keyAction(k("t"), day), "day", "T again goes back (the wall toggles)");
  assert.equal(keyAction(k("Escape"), day), "back");
  // The clock takes W A S D, and Esc while a river is pinned, in the capture phase.
  assert.equal(keyAction(k("a", { defaultPrevented: true }), day), null);
  assert.equal(keyAction(k("Escape", { defaultPrevented: true }), day), null);
  for (const key of ["o", "e", "u", "c", "j"]) assert.equal(keyAction(k(key), day), null, `${key} is the Needs room's alone`);
  assert.equal(keyAction(k("t", { repeat: true }), agents), null);
  assert.equal(keyAction(k("t"), { ...agents, typing: true }), null);
});

test("#1067: Needs you is an on/off state beside the view it was opened from, in the wall's place or as a drawer", () => {
  const walk = (covers, ...steps) => {
    let at = { base: "agents", open: false };
    return steps.map((to) => {
      at = go(at, to, covers);
      return `${viewOf(at, covers)}${at.open && !covers ? "+drawer" : ""}`;
    });
  };
  // Amber Door on a desktop: a drawer beside either view.
  assert.deepEqual(walk(false, "day", "needs", "back", "back"), ["day", "day+drawer", "day", "agents"], "Escape shuts the drawer, then leaves Streams");
  assert.deepEqual(walk(false, "needs", "day", "agents", "back"), ["agents+drawer", "day+drawer", "agents+drawer", "agents"], "switching views leaves the drawer open");
  assert.deepEqual(walk(false, "day", "needs", "needs"), ["day", "day+drawer", "day+drawer"], "opened again, nothing moves");
  // Two rooms, Inbox and Floor, and every layout on a phone-width page: a view of its own.
  assert.deepEqual(walk(true, "day", "needs", "back", "back"), ["day", "needs", "day", "agents"], "closing it goes back to the view it came from");
  assert.deepEqual(walk(true, "day", "needs", "agents"), ["day", "needs", "agents"], "picking a view shuts it");
  assert.deepEqual(walk(true, "needs", "day", "back"), ["needs", "day", "agents"]);
  // The layout or the width changes while it is open: the same state, shown the other way.
  const open = go(go({ base: "agents", open: false }, "day", false), "needs", false);
  assert.equal(viewOf(open, true), "needs");
  assert.equal(viewOf(open, false), "day");
});

test("a Done swipe is rightward, long and level; a diagonal scroll is not one", () => {
  assert.equal(swipeDone(120, 4), true);
  assert.equal(swipeDone(120, 30), false);
  assert.equal(swipeDone(90, 50), false, "diagonal");
  assert.equal(swipeDone(60, 0), false, "short");
  assert.equal(swipeDone(-120, 0), false, "leftward");
});

test("lanes: B is blocked, errors, working, finished, idle; D puts Working first; E keeps the wall", () => {
  const c = (id, status) => ({ id, status });
  const cards = [c("w1", "working"), c("n1", "needs_you"), c("d1", "done"), c("e1", "error"), c("i1", "ended"), c("w2", "working"), c("s1", "silent")];
  const shape = (out) => out.map((x) => (x.lane ? `[${x.label} ${x.count}]` : x.id)).join(" ");
  // Blocked means needs_you everywhere (pill, tally, room, lane): an error has its own lane.
  assert.equal(shape(lanes(cards, "B")), "[Blocked 1] n1 [Errors 1] e1 [Working 2] w1 w2 [Finished 1] d1 [Idle 2] i1 s1");
  assert.equal(shape(lanes(cards, "D")), "[Working 2] w1 w2 [Needs you 1] n1 [Errors 1] e1 [Finished 1] d1 [Idle 2] i1 s1");
  assert.equal(lanes(cards, "E"), cards);
  assert.deepEqual(lanes([], "B"), []);
});

test("#951: the orchestrator's card is first in every layout, whatever its state or its place in the sort", () => {
  const worker = (id, status) => ({ id, status });
  const shape = (list) => list.map((x) => (x.lane ? `[${x.label} ${x.count}]` : x.id)).join(" ");
  const workers = [worker("n1", "needs_you"), worker("w1", "working"), worker("w2", "working"), worker("d1", "done")];
  for (const [status, at] of [["done", 4], ["done", 3], ["working", 1], ["working", 3], ["needs_you", 0], ["new", 4], ["silent", 4]]) {
    const cards = [...workers.slice(0, at), { id: "O", status, orchestrator: true }, ...workers.slice(at)];
    const where = `${status}, sorted ${at + 1} of 5`;
    assert.equal(shape(lanes(cards, "E")), "O n1 w1 w2 d1", where);
    assert.equal(shape(lanes(cards, "B")), "O [Blocked 1] n1 [Working 2] w1 w2 [Finished 1] d1", `B, ${where}: above the lanes, in none`);
    assert.equal(shape(lanes(cards, "D")), "O [Working 2] w1 w2 [Needs you 1] n1 [Finished 1] d1", `D, ${where}`);
  }
  assert.equal(pinFirst(workers), workers, "no orchestrator: the sort's own order");
  assert.deepEqual(lanes([{ id: "O", status: "working", orchestrator: true }], "B").map((c) => c.id), ["O"], "alone: no empty lane");
});

test("the layout pref: B by default, D and E kept, anything else B; the app keeps it in prefs.json", () => {
  assert.equal(DEFAULT_LAYOUT, "B");
  assert.deepEqual(LAYOUTS, ["B", "D", "E"]);
  for (const v of ["B", "D", "E"]) assert.equal(parseLayout(v), v);
  for (const v of ["b", "A", "", null, undefined, "C"]) assert.equal(parseLayout(v), "B");
  const fleet = read("src-tauri/src/fleet.rs");
  assert.match(fleet, /const LAYOUTS: \[&str; 3\] = \["B", "D", "E"\];/, "the app's list matches rooms.js");
  const wall = read("src/fleet/wall.js");
  assert.match(wall, /tauri\("get_needs_layout"\)\.then\(\(l\) => \{\s*rooms\.setLayout\(l\);/);
  assert.match(wall, /tauri\("set_needs_layout", \{ layout \}\)/);
});

test("the old stacked drawer is gone: no Queue button, edge tab or Ctrl+Alt+B", () => {
  const html = read("src/wall.html");
  for (const gone of ['id="queue-open"', 'id="queue-tab"', '<dialog id="queue"', "Control+Alt+B"]) assert.ok(!html.includes(gone), gone);
  assert.doesNotMatch(read("src/fleet/queuepanel.js"), /toggleKey|createQueuePanel/);
  assert.match(html, /id="needs-pill"[^>]*aria-keyshortcuts="N"/);
  assert.match(html, /id="agents-pill"[^>]*aria-keyshortcuts="A"/);
});

test("#600: Amber Door wires the Needs you panel through sidepanel.js with resize handle, close button, and edge tab", () => {
  const html = read("src/wall.html");
  const start = html.indexOf('<section id="needs-room"');
  const room = html.slice(start, html.indexOf("</section>", start));
  assert.match(room, /role="separator" aria-orientation="vertical" aria-label="Needs you panel width" aria-controls="needs-room"/);
  assert.match(room, /class="needs-body"/);
  assert.match(room, /<button type="button" class="needs-close" hidden>Close<\/button>/);
  assert.match(room, /class="needs-live /);
  assert.match(html, /<\/section>\s*<button type="button" id="needs-tab" class="needs-tab" aria-label="Open Needs you" aria-controls="needs-room"[^>]*>Needs you<\/button>/);
  const roomsSrc = read("src/fleet/rooms.js");
  assert.match(roomsSrc, /createSidePanel\(\{\s*name: "needs"/);
  assert.match(roomsSrc, /room\.setAttribute\("role", "complementary"\)/);
  assert.match(read("src/fleet/wall.js"), /get_panel_width/);
  assert.match(read("src/fleet/wall.js"), /set_panel_width/);
});

test("no worker's private spec file is tracked", () => {
  const tracked = execFileSync("git", ["ls-files"], { cwd: new URL("..", import.meta.url), encoding: "utf8" }).split("\n");
  assert.deepEqual(tracked.filter((f) => /(^|\/)IMPL-[^/]*\.md$/.test(f)), []);
  assert.match(read(".gitignore"), /^IMPL-agy\.md$/m);
});
