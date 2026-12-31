// What the three mockups share: the controls, a real button over each jar, the
// keys, the words for a screen reader and a log of play. Each page hands in its
// own `make(stage)`, which returns { place(n, w, h), show(round), event(e), frame(t) }.
globalThis.play = function play(make) {
  const $ = (s) => document.querySelector(s);
  document.body.innerHTML = `<header><h1>Pour</h1><div class="boards" role="group" aria-label="Board"></div>
    <div class="acts"><button id="undo">Undo</button><button id="restart">Restart</button><button id="hint">Hint</button></div></header>
    <main id="stage"><canvas></canvas><div id="end"></div></main><p class="hide" aria-live="polite" id="live"></p>`;
  const stage = $("#stage"), canvas = $("canvas"), end = $("#end"), still = matchMedia("(prefers-reduced-motion: reduce)");
  const view = make(stage, canvas, () => still.matches);
  const log = (globalThis.LOG = []);
  const note = (what, more = {}) => log.push({ t: Math.round(performance.now()), what, ...more });
  let at = 0, round, jars = [], owed = null;

  const words = (i) => {
    const j = round.jars[i], runs = [];
    for (const c of j) { if (runs.at(-1)?.c === c) runs.at(-1).n++; else runs.push({ c, n: 1 }); }
    return `Jar ${i + 1}: ${runs.length ? runs.reverse().map((r) => `${r.n} ${LIQUIDS[r.c].name}`).join(", ") + (runs.length > 1 ? ", top first" : "") : "empty"}`;
  };
  function label() {
    jars.forEach((b, i) => { b.setAttribute("aria-label", words(i)); b.setAttribute("aria-pressed", String(round.picked === i)); });
    $("#undo").setAttribute("aria-disabled", String(!round.past.length));
    $("#restart").setAttribute("aria-disabled", String(!round.past.length));
  }
  const say = (t) => { $("#live").textContent = t; };
  function button(text, act, cls = "") { const b = document.createElement("button"); b.textContent = text; b.className = cls; b.onclick = act; return b; }
  function ending(kind) {
    end.replaceChildren();
    if (!kind) return;
    const row = Object.assign(document.createElement("div"), { className: "row" });
    if (kind === "solved") {
      const word = Object.assign(document.createElement("p"), { className: "word", textContent: "Solved" });
      const moves = button("Moves", () => { moves.replaceWith(Object.assign(document.createElement("p"), { className: "say", textContent: `${round.pours} pours, best ${round.board.best}` })); });
      if (at + 1 < BOARDS.length) row.append(button("Next board", () => open(at + 1), "go"));
      row.append(moves);
      end.append(word, row);
    } else {
      end.append(Object.assign(document.createElement("p"), { className: "say", textContent: kind === "stuck" ? "No pour is left." : "This board has no way out from here." }));
      row.append(button("Undo", () => round.undo(), "go"), button("Restart", () => round.restart()));
      end.append(row);
    }
  }
  function tell(e) {
    note(e.kind, { at: e.at, from: e.from, to: e.to, solved: e.solved, stuck: e.stuck });
    view.event(e);
    label();
    if (e.kind === "pour") say(`${e.n} ${LIQUIDS[e.c].name} into jar ${e.to + 1}.${e.full ? ` Jar ${e.to + 1} is full.` : ""}${e.solved ? " Solved." : e.stuck ? " No pour is left." : ""}`);
    if (e.kind === "no") say(e.from >= 0 ? `It does not fit in jar ${e.at + 1}.` : round.jars[e.at].length ? `Jar ${e.at + 1} is full.` : `Jar ${e.at + 1} is empty.`);
    owed = e.kind === "pour" && (e.solved ? "solved" : e.stuck && "stuck");
    if (owed) ending(null);
    else if (e.kind === "lost") ending("lost");
    else ending(null);
    kick();
  }
  function open(i) {
    at = i;
    round = new Pour.Round(BOARDS[i], tell);
    globalThis.ROUND = round;
    ending(null);
    for (const b of jars) b.remove();
    jars = round.jars.map((_, k) => { const b = document.createElement("button"); b.className = "jar"; b.onpointerdown = (e) => { if (e.button === 0) { round.tap(k); b.dataset.down = "1"; } }; b.onclick = () => { if (b.dataset.down) delete b.dataset.down; else round.tap(k); }; stage.append(b); return b; });
    [...$(".boards").children].forEach((b, k) => { b.setAttribute("aria-pressed", String(k === i)); });
    note("open", { board: BOARDS[i].name });
    size(); view.show(round); label(); kick();
  }
  function size() {
    const { width: w, height: h } = stage.getBoundingClientRect(), dpr = Math.min(devicePixelRatio || 1, 2);
    canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
    view.place(round.jars.length, w, h, dpr).forEach((r, i) => { Object.assign(jars[i].style, { left: `${r.x}px`, top: `${r.y}px`, width: `${r.w}px`, height: `${r.h}px` }); });
  }
  let raf = 0;
  const loop = (t) => {
    raf = 0;
    if (view.frame(t / 1000)) kick();
    if (!owed || view.busy()) return;
    const kind = owed, mine = round.past.length; // the last pour is over: the board has its moment, then the word
    owed = null;
    setTimeout(() => { if (round.past.length === mine) ending(kind); }, still.matches ? 0 : kind === "solved" ? 900 : 200);
  };
  const kick = () => { if (!raf && !document.hidden) raf = requestAnimationFrame(loop); };
  document.addEventListener("visibilitychange", kick);
  still.addEventListener("change", kick);
  addEventListener("resize", () => { size(); view.show(round); kick(); });

  BOARDS.forEach((b, i) => { $(".boards").append(button(b.name, () => open(i))); });
  $("#undo").onclick = () => round.undo();
  $("#restart").onclick = () => round.restart();
  $("#hint").onclick = () => round.hint();
  addEventListener("keydown", (e) => {
    if (e.ctrlKey && e.key === "z") { round.undo(); return; }
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    const k = e.key.toLowerCase(), n = round.jars.length;
    if (/^[0-9]$/.test(k)) { const i = (Number(k) + 9) % 10; if (i < n) { jars[i].focus(); round.tap(i); } return; }
    if (k === "u") round.undo();
    else if (k === "r") round.restart();
    else if (k === "h") round.hint();
    else if (k === "n" && round.solved && at + 1 < BOARDS.length) open(at + 1);
    else if (k === "escape" && round.picked >= 0) round.tap(round.picked);
    else if (k.startsWith("arrow")) {
      const i = jars.indexOf(document.activeElement), d = { arrowright: 1, arrowdown: view.down?.() ?? 1, arrowleft: -1, arrowup: -(view.down?.() ?? 1) }[k];
      jars[i < 0 ? 0 : Math.max(0, Math.min(n - 1, i + d))].focus();
      e.preventDefault();
    }
  });
  document.fonts.ready.then(() => open(Math.max(0, BOARDS.findIndex((b) => b.name.toLowerCase() === new URLSearchParams(location.search).get("board")))));
};
/** Shared by the pages: a pour waits for an earlier one that uses either of its jars, and hurries when more wait behind it. */
globalThis.Line = class Line {
  constructor() { this.all = []; }
  add(p) { this.all.push({ ...p, t: 0, on: false }); }
  /** Move time on by `dt`; `span(p)` is a pour's seconds, `end(p)` hears it finish. */
  step(dt, span, end) {
    const busy = new Set();
    for (const p of [...this.all]) {
      const free = !busy.has(p.from) && !busy.has(p.to);
      busy.add(p.from); busy.add(p.to);
      if (!free) continue;
      p.on = true;
      p.t += (dt / span(p)) * (1 + .7 * (this.all.length - 1));
      if (p.t >= 1) { this.all.splice(this.all.indexOf(p), 1); end(p); }
    }
  }
  get running() { return this.all.filter((p) => p.on); }
};
