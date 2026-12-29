import { test } from "node:test";
import assert from "node:assert/strict";

const { El, page } = await import("../scripts/fixtures/dom.mjs");
page();
const side = await import("./fleet/sidepanel.js");

test("one width and one text size for every drawer, carried over from the largest any kept", () => {
  const from = (kept) => (kind) => side.carried(kind, (k) => kept[k] ?? null);
  assert.equal(from({})("width"), null, "first run: the default");
  for (const name of ["needs", "ledger", "work"]) {
    const read = from({ [`klepsydra.${name}.width`]: "612", [`klepsydra.${name}.text`]: "1.25" });
    assert.deepEqual([read("width"), read("text")], [612, 1.25], name);
  }
  const all = { "klepsydra.needs.width": "520", "klepsydra.ledger.width": "700", "klepsydra.work.width": "junk", "klepsydra.ledger.text": "1.5", "klepsydra.needs.text": "0.9" };
  assert.deepEqual([from(all)("width"), from(all)("text")], [700, 1.5]);
  const own = { ...all, [side.STORE.width]: "400", [side.STORE.text]: "1" };
  assert.deepEqual([from(own)("width"), from(own)("text")], [400, 1], "its own, once it has one");
  assert.equal(side.STORE.view("ledger"), "klepsydra.ledger.view", "each keeps its own view, under the key it had");
});

/** A stand-in for a panel on the edge: its view, and what the edge asked of it. */
function fake(edge, name, view = "shut") {
  const p = {
    name,
    view,
    laid: 0,
    takes: 0,
    get isOpen() {
      return p.view !== "shut";
    },
    shuts: 0,
    shut() {
      p.shuts++;
      p.view = "shut";
    },
    layout() {
      p.laid++;
    },
    open(to = "docked") {
      edge.opening(p);
      p.view = to;
      edge.changed(p);
    },
  };
  edge.join(p);
  return p;
}

test("the edge holds one open panel: opening one shuts the other, docked or full", () => {
  for (const to of ["docked", "full"]) {
    const edge = side.createEdge();
    const ledger = fake(edge, "ledger");
    const q = fake(edge, "queue", "docked");
    ledger.open(to);
    assert.deepEqual([ledger.view, q.view], [to, "shut"], to);
    q.open(to);
    assert.deepEqual([ledger.view, q.view], ["shut", to], to);
  }
});

test("a shut panel's tab shows only while no other panel holds the edge", () => {
  const edge = side.createEdge();
  const ledger = fake(edge, "ledger");
  const q = fake(edge, "queue");
  assert.deepEqual([edge.othersOpen(ledger), edge.othersOpen(q)], [false, false], "both shut: both tabs");
  q.open();
  assert.deepEqual([edge.othersOpen(ledger), edge.othersOpen(q)], [true, false], "the Queue open: the Ledger's tab goes");
  assert.equal(ledger.laid, 1, "and the Ledger is laid out again to hide it");
  assert.equal(q.laid, 0, "the panel that changed lays itself out");
  q.shut();
  edge.changed(q);
  assert.deepEqual([edge.othersOpen(ledger), ledger.laid], [false, 2], "shut again: its tab is back");
});

test("an edge shuts nothing when the panel opening is the only one open", () => {
  const edge = side.createEdge();
  const q = fake(edge, "queue", "docked");
  const ledger = fake(edge, "ledger");
  q.open("full");
  assert.deepEqual([q.view, ledger.view], ["full", "shut"]);
  assert.deepEqual([q.shuts, ledger.shuts], [0, 0], "docked to full is no shut: the Ledger would lose its session");
});

test("the edge reports the docked panel's room and any drag, and knows its own dialogs", () => {
  const edge = side.createEdge();
  const panel = (width, resizing) => ({ dialog: {}, isOpen: width > 0, dockedWidth: () => width, resizing, layout() {}, shut() {} });
  const ledger = panel(0, false);
  const q = panel(480, false);
  edge.join(ledger);
  edge.join(q);
  assert.equal(edge.dockedWidth(), 480, "the wall gives up the docked panel's width");
  assert.equal(edge.resizing, false);
  ledger.resizing = true;
  assert.equal(edge.resizing, true, "a drag of either separator holds Auto's measure");
  assert.equal(edge.holds(q.dialog), true);
  assert.equal(edge.holds({}), false, "another dialog, such as the portrait, is not the edge's");
});

/** Drawer `name` on a fresh page; `at` gives page()'s fields, `edgeOpts` createEdge's, the rest createSidePanel's. */
function drawer({ at = {}, edge = null, edgeOpts = {}, name = "ledger", ...opts } = {}) {
  const p = edge ? null : page(at);
  const [dialog, button, tab] = [new El("dialog"), new El("button"), new El("button")];
  dialog.id = name;
  document.body.append(dialog, button, tab);
  edge ??= side.createEdge(edgeOpts);
  const panel = side.createSidePanel({ name, title: name, dialog, content: new El("div"), button, tab, edge, ...opts });
  const part = (cls) => dialog.querySelector(`.side-${cls}`);
  return { ...p, dialog, button, tab, edge, panel, part, on: (cls) => document.body.classList.contains(cls) };
}

test("the shell is built whole: a named dialog with its line, its edge, its close and its content", () => {
  const h = drawer({ name: "work" });
  assert.equal(h.dialog.getAttribute("aria-labelledby"), "work-title");
  assert.equal(h.dialog.getAttribute("aria-describedby"), "work-line");
  assert.equal(h.panel.title.id, "work-title");
  assert.equal(h.part("grip").getAttribute("aria-controls"), "work");
  assert.equal(h.part("close").getAttribute("aria-label"), "Close");
  assert.equal(h.part("expand").getAttribute("aria-label"), "Full screen");
  h.panel.line.textContent = "One line";
  assert.equal(h.part("head").textContent, "workOne line");
});

test("in a wide window it docks and the page gives up its room; in a narrow one it is a modal over the page", () => {
  const h = drawer();
  assert.deepEqual([h.tab.hidden, h.on("side-tabbed"), h.on("side-docked")], [false, true, false]);
  h.button.send("click");
  assert.deepEqual([h.dialog.dataset.mode, h.dialog.open, h.dialog.modal], ["docked", true, false]);
  assert.deepEqual([h.tab.hidden, h.on("side-tabbed"), h.on("side-docked")], [true, false, true]);
  assert.equal(document.documentElement.props.get("--dock-w"), "480px");
  assert.equal(h.edge.dockedWidth(), 480);
  h.resize(960);
  assert.deepEqual([h.dialog.dataset.mode, h.dialog.modal, h.edge.dockedWidth()], ["modal", true, 0]);
  assert.deepEqual([h.on("side-docked"), h.part("grip").hidden], [false, true], "nothing to drag a covering drawer against");
  h.resize(1920);
  assert.deepEqual([h.dialog.dataset.mode, h.dialog.modal, h.part("grip").hidden], ["docked", false, false]);
});

test("every way to close gives the focus back; a click outside closes only a drawer over the page", () => {
  const closes = {
    "its button": (h) => h.button.send("click"),
    "the cross": (h) => h.part("close").send("click"),
    Escape: (h) => h.panel.title.send("keydown", { key: "Escape" }) && h.dialog.send("keydown", { key: "Escape" }),
  };
  for (const [how, close] of Object.entries(closes)) {
    const h = drawer();
    h.button.send("click");
    assert.equal(document.activeElement, h.panel.title, `${how}: opened at its title`);
    close(h);
    assert.deepEqual([h.panel.view, document.activeElement === h.button], ["shut", true], how);
  }
  for (const [width, view] of [[1920, "docked"], [960, "shut"]]) {
    const h = drawer({ at: { width } });
    h.button.send("click");
    h.dialog.send("pointerdown");
    h.dialog.send("click");
    assert.equal(h.panel.view, view, `${width}: a click outside`);
  }
  const h = drawer({ at: { width: 960 } });
  h.button.send("click");
  h.dialog.send("click");
  assert.equal(h.panel.view, "docked", "a selection dragged out of it is no click outside");
});

test("the expand button fills the window and steps back, as a drag of the edge does; Escape steps back once, then closes", () => {
  const fills = [];
  const h = drawer({ edgeOpts: { onFull: (on) => fills.push(on) } });
  h.button.send("click");
  h.part("expand").send("click");
  assert.deepEqual([h.panel.view, h.dialog.modal, h.part("expand").getAttribute("aria-pressed")], ["full", true, "true"]);
  assert.equal(document.activeElement, h.part("expand"), "the focus stays on it");
  h.part("expand").send("click");
  assert.deepEqual([h.panel.view, h.dialog.modal], ["docked", false]);
  h.part("expand").send("click");
  assert.equal(h.dialog.send("keydown", { key: "Escape" }).defaultPrevented, true, "the modal's own close is spent");
  assert.equal(h.panel.view, "docked");
  h.dialog.send("keydown", { key: "Escape" });
  assert.equal(h.panel.view, "shut");
  assert.deepEqual(fills, [true, false, true, false]);
  // As wide as the window already, full screen looks no different: one Escape is the dialog's own.
  const n = drawer({ at: { width: 450 } });
  n.button.send("click");
  n.part("expand").send("click");
  assert.equal(n.dialog.send("keydown", { key: "Escape" }).defaultPrevented, false);
});

test("a width set on one drawer is every drawer's, saved once and read back", () => {
  const saved = [];
  let settled = 0;
  const a = drawer({ edgeOpts: { saveWidth: (w) => saved.push(w), onResized: () => settled++ } });
  const b = drawer({ edge: a.edge, name: "work" });
  a.button.send("click");
  a.part("grip").send("keydown", { key: "ArrowLeft" });
  b.button.send("click");
  assert.equal(a.edge.dockedWidth(), 496);
  assert.deepEqual([a.dialog.props.get("--panel-w"), b.dialog.props.get("--panel-w")], ["496px", "496px"]);
  b.part("grip").send("dblclick");
  assert.deepEqual([a.edge.dockedWidth(), saved, settled], [480, [496, 480], 1]);
  assert.equal(a.kept[side.STORE.width], "480");
  a.edge.setWidth(620); // from prefs.json, after the page
  assert.deepEqual([a.edge.dockedWidth(), saved.length], [620, 2], "applied, not saved again");
  a.edge.setWidth("ok");
  assert.equal(a.edge.dockedWidth(), 620, "no number changes nothing");
});

test("Ctrl with +, - and 0 set the one text size while a drawer is open", () => {
  const heard = [];
  const a = drawer({ at: { kept: { "klepsydra.work.text": "1.1" } }, edgeOpts: { onText: (s) => heard.push(s) } });
  const b = drawer({ edge: a.edge, name: "work" });
  const zooms = () => [a, b].map((h) => h.part("content").style.zoom);
  assert.deepEqual(zooms(), ["1.1", "1.1"], "carried over");
  a.key({ key: "=", ctrlKey: true });
  assert.deepEqual(zooms(), ["1.1", "1.1"], "shut, the keys are the browser's");
  b.button.send("click");
  assert.equal(a.key({ key: "=", ctrlKey: true }).defaultPrevented, true);
  assert.deepEqual([zooms(), a.kept[side.STORE.text]], [["1.25", "1.25"], "1.25"]);
  a.key({ key: "0", ctrlKey: true });
  assert.deepEqual([zooms(), heard], [["1", "1"], [1.25, 1]]);
  a.edge.setText("1.5"); // Settings
  assert.deepEqual(zooms(), ["1.5", "1.5"]);
});

test("Ctrl with the wheel sets it over the whole drawer, header too, and not over the page it dims", () => {
  const h = drawer({ at: { width: 960 } });
  h.button.send("click");
  const turn = (target) => {
    const e = Object.assign(new Event("wheel", { cancelable: true }), { ctrlKey: true, deltaY: -100, deltaMode: 0 });
    Object.defineProperty(e, "target", { value: target });
    h.dialog.dispatchEvent(e);
    return [e.defaultPrevented, h.edge.textSize];
  };
  assert.deepEqual(turn(h.dialog), [false, 1]);
  assert.deepEqual(turn(h.part("head")), [true, 1.1]);
});

test("Escape during a drag of the edge takes the drag back and closes nothing; so does a window that stops docking it", () => {
  let settled = 0;
  const h = drawer({ edgeOpts: { onResized: () => settled++ } });
  h.button.send("click");
  const grip = h.part("grip");
  grip.setPointerCapture = () => {};
  let frame = null;
  globalThis.requestAnimationFrame = (fn) => ((frame = fn), 1);
  const start = () => (grip.send("pointerdown", { button: 0, clientX: 1440, pointerId: 1 }), grip.send("pointermove", { pointerId: 1, clientX: 1200 }));
  start();
  frame();
  assert.deepEqual([h.dialog.dataset.snap, h.dialog.props.get("--panel-w"), settled], ["docked", "720px", 0], "it shows where it would land");
  const e = h.key({ key: "Escape" });
  assert.deepEqual([h.dialog.dataset.snap, h.dialog.props.get("--panel-w"), settled], [undefined, "480px", 1], "and no more, the wall told once");
  grip.send("pointerup", { pointerId: 1, clientX: 1200 });
  assert.deepEqual([e.defaultPrevented, h.panel.view, h.edge.width, h.panel.resizing], [true, "docked", 480, false]);
  assert.equal(h.key({ key: "Escape" }).defaultPrevented, false, "only during the drag");
  start();
  h.resize(960);
  grip.send("pointerup", { pointerId: 1, clientX: 100 });
  assert.deepEqual([h.panel.view, h.dialog.modal, h.panel.resizing], ["docked", true, false], "what was let go lands nowhere");
});

test("the edge keeps the distance it was taken hold of at, and a press that does not move changes nothing", () => {
  const h = drawer();
  h.button.send("click");
  const grip = h.part("grip");
  grip.setPointerCapture = () => {};
  const drag = (from, to) => {
    grip.send("pointerdown", { button: 0, clientX: from, pointerId: 1 });
    if (to !== from) grip.send("pointermove", { pointerId: 1, clientX: to });
    grip.send("pointerup", { pointerId: 1, clientX: to });
    return h.edge.width;
  };
  assert.deepEqual([drag(1430, 1430), drag(1451, 1451)], [480, 480]);
  assert.deepEqual([drag(1430, 1330), drag(1351, 1451)], [580, 480]);
  // In a window too narrow for the width saved, a press keeps what is saved, not what fits.
  h.edge.setWidth(900);
  h.resize(1280);
  const edge = 1280 - side.clampWidth(900, 1280);
  assert.ok(edge > 1280 - 900);
  assert.equal(drag(edge, edge), 900);
});

test("a drawer replaced while its edge is held lets go of it: the release brings nothing back", () => {
  const h = drawer();
  h.button.send("click");
  const grip = h.part("grip");
  grip.setPointerCapture = () => {};
  grip.send("pointerdown", { button: 0, clientX: 1440, pointerId: 1 });
  grip.send("pointermove", { pointerId: 1, clientX: 1200 });
  h.edge.opening({});
  assert.deepEqual([h.panel.view, h.panel.resizing], ["shut", false]);
  grip.send("pointerup", { pointerId: 1, clientX: 1200 });
  assert.deepEqual([h.panel.view, h.edge.width], ["shut", 480]);
});

test("asked for while Settings shows, it opens after it and is left open for the next start", () => {
  const h = drawer({ name: "needs" });
  h.edge.hold();
  h.panel.open();
  assert.equal(h.panel.isOpen, false);
  h.edge.release();
  assert.deepEqual([h.panel.view, h.kept["klepsydra.needs.view"]], ["docked", "docked"]);
});

test("a figure stands in the header where a drawer has one", () => {
  const art = new El("span");
  const h = drawer({ name: "whatsnew", art });
  assert.deepEqual([h.part("art").contains(art), h.part("art").getAttribute("aria-hidden")], [true, "true"]);
  assert.equal(drawer({ name: "work" }).part("art"), null, "the others have none");
});

test("a page that starts on Settings: the drawer left open waits for it, as it was", () => {
  let on = false;
  const h = drawer({ name: "needs", at: { kept: { "klepsydra.needs.view": "full" } }, active: () => on });
  h.edge.start();
  h.edge.hold();
  on = true; // its layout is known only now
  h.panel.sync();
  h.edge.start();
  assert.equal(h.panel.view, "shut", "not over Settings");
  h.edge.release();
  assert.equal(h.panel.view, "full");

  const other = drawer({ name: "work", tab: null, at: { kept: { "klepsydra.work.view": "docked" } } });
  const asked = drawer({ edge: other.edge });
  other.edge.hold();
  asked.panel.open();
  other.edge.start();
  other.edge.release();
  assert.deepEqual([asked.panel.view, other.panel.view], ["docked", "shut"], "one asked for since comes first");
});

test("full under Settings, a drawer is full after it, whatever its content did meanwhile", () => {
  let on = true;
  const h = drawer({ name: "needs", active: () => on });
  const turn = (to) => {
    on = to;
    h.panel.sync();
  };
  h.button.send("click");
  h.part("expand").send("click");
  h.edge.hold();
  turn(false);
  turn(true);
  h.panel.open(false);
  h.edge.release();
  assert.deepEqual([h.panel.view, h.kept["klepsydra.needs.view"]], ["full", "full"], "a page and back while Settings showed");
  h.edge.hold();
  turn(false);
  h.edge.release();
  assert.equal(h.dialog.open, false, "a page as Settings leaves");
  turn(true);
  h.panel.open(false);
  assert.equal(h.panel.view, "full", "and a drawer again later");
});

test("a page before Settings and a drawer under it: asked for there, it comes back full", () => {
  let on = true;
  const h = drawer({ name: "needs", active: () => on });
  h.button.send("click");
  h.part("expand").send("click");
  on = false;
  h.panel.sync();
  h.edge.hold();
  on = true;
  h.panel.sync();
  h.panel.open(false);
  h.edge.release();
  assert.equal(h.panel.view, "full");
});

test("of two asked for under Settings, the last one opens", () => {
  const a = drawer();
  const b = drawer({ edge: a.edge, name: "work", tab: null });
  a.edge.hold();
  a.panel.open();
  b.panel.open();
  a.panel.open();
  a.edge.release();
  assert.deepEqual([a.panel.view, b.panel.view], ["docked", "shut"]);
});

test("shut by its reader, or closed as a page, a drawer that was full opens docked", () => {
  let on = true;
  const h = drawer({ name: "needs", active: () => on });
  const page = (then) => {
    h.panel.open();
    if (h.panel.view !== "full") h.part("expand").send("click");
    on = false;
    h.panel.sync();
    then?.();
    on = true;
    h.panel.sync();
    h.panel.open();
    return h.panel.view;
  };
  assert.equal(page(), "full");
  h.part("close").send("click");
  h.panel.open();
  assert.equal(h.panel.view, "docked", "shut since");
  assert.equal(page(() => h.panel.forget()), "docked", "closed as a page");
});

test("the focus leaves the edge before the edge goes, for the title", () => {
  for (const [part, from, to] of [["grip", 1300, 960], ["expand", 960, 600], ["expand", 1300, 600]]) {
    const h = drawer({ at: { width: from } });
    h.button.send("click");
    h.part(part).focus();
    h.resize(to);
    assert.equal(document.activeElement, h.part("title"), `${part}, ${from} to ${to}`);
    assert.equal(h.part(part).hidden, true);
  }
});

test("closed as a page, its drawer starts shut next time", () => {
  const h = drawer({ name: "needs" });
  h.button.send("click");
  assert.equal(h.kept["klepsydra.needs.view"], "docked");
  h.panel.forget();
  assert.equal(h.kept["klepsydra.needs.view"], "shut");
});

test("opening one drawer replaces the other, and Settings gives back the one it shut", () => {
  const a = drawer();
  const b = drawer({ edge: a.edge, name: "work", tab: null });
  a.button.send("click");
  assert.equal(a.dialog.classList.contains("side-arrives"), true, "it slides in from the edge");
  b.button.send("click");
  assert.deepEqual([a.panel.view, b.panel.view], ["shut", "docked"]);
  assert.equal(b.dialog.classList.contains("side-arrives"), false, "in the place of another it stands at once: no gap between the two");
  assert.equal(a.tab.hidden, true, "no tab beside an open drawer");
  a.edge.hold();
  assert.equal(b.panel.view, "shut");
  assert.equal(a.kept["klepsydra.work.view"], "docked", "shut for a while, it is still the one left open");
  a.edge.release();
  assert.equal(b.panel.view, "docked");
  b.panel.close();
  assert.equal(a.tab.hidden, false);
});

test("a drawer opens again as it was left in a wide window, and a narrow start stays shut without forgetting it", () => {
  const kept = { "klepsydra.ledger.view": "full" };
  const wide = drawer({ at: { kept } });
  assert.equal(wide.panel.view, "shut", "not before every drawer is wired");
  wide.edge.start();
  assert.deepEqual([wide.panel.view, document.activeElement === wide.panel.title], ["full", true], "over the whole page, it takes the focus");
  const beside = drawer({ at: { kept: { "klepsydra.ledger.view": "docked" } } });
  beside.edge.start();
  assert.deepEqual([beside.panel.view, beside.dialog.contains(document.activeElement)], ["docked", false], "beside the page, it leaves the focus there");
  const narrow = drawer({ at: { kept, width: 960 } });
  narrow.edge.start();
  assert.deepEqual([narrow.panel.view, kept["klepsydra.ledger.view"]], ["shut", "full"]);
  const off = drawer({ at: { kept }, active: () => false });
  off.edge.start();
  assert.equal(off.panel.view, "shut", "a page now, not a drawer");
});

test("a drawer that is a page now has no tab and does not open; back, it does", () => {
  let on = false;
  const h = drawer({ name: "needs", active: () => on, wireButton: false });
  assert.deepEqual([h.tab.hidden, h.on("side-tabbed"), h.button.getAttribute("aria-expanded")], [true, false, null]);
  h.panel.open();
  assert.equal(h.panel.isOpen, false);
  on = true;
  h.panel.sync();
  assert.deepEqual([h.tab.hidden, h.on("side-tabbed"), h.button.getAttribute("aria-expanded")], [false, true, "false"]);
  h.panel.open();
  on = false;
  h.panel.sync();
  assert.deepEqual([h.dialog.open, h.on("side-docked"), h.on("side-tabbed")], [false, false, false]);
});

test("the messages stay in reach: inside a drawer that makes the page inert, else on the page", () => {
  const p = page({ width: 960 });
  const toast = new El("div");
  p.body.append(toast);
  const edge = side.createEdge({ guests: [toast] });
  const h = drawer({ edge });
  h.button.send("click");
  assert.equal(toast.parent, h.dialog);
  p.resize(1920);
  assert.equal(toast.parent, p.body, "docked, the page is live beside it");
  h.part("expand").send("click");
  assert.equal(toast.parent, h.dialog);
  h.panel.close();
  assert.equal(toast.parent, p.body);
  // A shut drawer wired after the open one has no say in it, as the window narrows under both.
  drawer({ edge, name: "work", tab: null });
  h.button.send("click");
  p.resize(960);
  assert.deepEqual([h.dialog.modal, toast.parent === h.dialog], [true, true]);
});

test("#777: a drawer without an edge tab works the same, and its shut leaves the focus on its button", () => {
  const h = drawer({ name: "work", tab: null });
  assert.equal(h.on("side-tabbed"), false, "no tab, so the wall keeps no room for one");
  h.panel.open();
  h.part("grip").focus();
  h.part("grip").send("keydown", { key: "Enter" });
  assert.deepEqual([h.panel.view, document.activeElement === h.button], ["shut", true], "Enter on the edge");
});

test("#809: the drawer's default width keeps chip, title and Done in one row; its minimum stacks them", async () => {
  const { readFile } = await import("node:fs/promises");
  const rooms = await readFile(new URL("./fleet/rooms.css", import.meta.url), "utf8");
  const wall = await readFile(new URL("./fleet/wall.css", import.meta.url), "utf8");
  const narrow = Number(rooms.match(/@container needs \(max-width: ([\d.]+)px\)/)?.[1]);
  const pad = Number(wall.match(/--space-8: (\d+)px/)?.[1]);
  const shell = await readFile(new URL("./fleet/sidepanel.css", import.meta.url), "utf8");
  assert.match(rooms, /\.side-panel \.needs-room \{[^}]*padding: 0 0 64px;[^}]*container: needs \/ inline-size;/, "the container is the room");
  assert.match(shell, /--side-pad: var\(--space-8\);/);
  assert.match(shell, /\.side-room \{[^}]*padding: var\(--space-3\) var\(--space-8\) calc\([^;]*\) var\(--side-pad\);/, "inside the padded body");
  assert.ok(narrow > 0 && pad > 0, `${narrow} ${pad}`);
  assert.ok(side.WIDTH.initial - 2 * pad > narrow, `default content ${side.WIDTH.initial - 2 * pad}px stays one row above ${narrow}px`);
  assert.ok(side.WIDTH.min - 2 * pad <= narrow, `the ${side.WIDTH.min}px minimum stacks`);
});
