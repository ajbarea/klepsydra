// The hidden box and its first game, Pour (#1000): the page around the picture. It is loaded when the box is first opened
// (stillpool.js), and takes no time while it is shut. The board is rules.js, its picture scene.js, and the boards and
// hints come from the app's engine (engine.js).

import { castAccent, castFiles } from "../cast.js";
import { announcer, focusLost, setOff } from "../dom.js";
import { showFace } from "../face.js";
import { keyRow, keysTo, wearKeys } from "../keys.js";
import { createMenuButton } from "../menu.js";
import { radioGroup } from "../radios.js";
import { setTip } from "../tips.js";
import { pourAnswer, pourBoard } from "./engine.js";
import { TABS, counted, dayNumber, readBox, writeBox } from "./keep.js";
import { LIQUIDS, symbolOf } from "./liquids.js";
import { Round, done, pours, solved, stuck } from "./rules.js";
import { createScene } from "./scene.js";
import { createSound } from "./sound.js";

const LABELS = { small: "Small", middle: "Middle", large: "Large", day: "Today" };
const LESSONS = 3;
/** The board has its moment before the word: ms from the last pour's end. */
const WORD_MS = 2600;
/** What a screen reader hears of a step that is no pour. */
const SET = { undo: "Undone.", restart: "From the start.", back: "Back to where it can be solved." };
const SLOW_MS = 700; // a board that takes longer is said to be on its way

const el = (tag, cls, ...kids) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  e.append(...kids);
  return e;
};
/** A button of the box. It changes nothing on the PC, so the phone wall shows it. */
function button(cls, words, act) {
  const b = el("button", cls, words); // raw-ok: the box's own words and jars, #1125 has no shared button yet
  b.type = "button";
  b.dataset.phone = "";
  if (act) b.addEventListener("click", () => b.getAttribute("aria-disabled") === "true" || act(b));
  return b;
}
const count = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;

/**
 * Build the box into `dialog`, a modal one. `cast()` is the character theme worn, `showAsk(id)` goes to a session that
 * asks, `openKeys()` shows the list of keys. Returns `open()`, `asks(list)` for who waits on the person now
 * (`[{ id, name, face, face2x, ask }]`) and `shown`.
 */
export function createBox({ dialog, cast, showAsk, openKeys, served, onShown = () => {} }) {
  const state = readBox();
  state.lessons = Math.min(Math.max(Math.trunc(state.lessons), 0), LESSONS);
  const reduce = matchMedia("(prefers-reduced-motion: reduce)");
  const still = () => reduce.matches || !state.motion;
  const sound = createSound();
  sound.on = state.sound;

  const title = el("h2", "box-title", "Pour");
  title.id = "box-title";
  const tabs = el("div", "box-tabs");
  tabs.setAttribute("aria-label", "Board");
  const undo = button("box-act", "Undo", () => now()?.undo());
  const restart = button("box-act", "Restart", () => now()?.restart());
  const hint = button("box-act", "Hint", () => showHint());
  const asked = button("box-asked", "", () => leave(waiting[0]?.id));
  asked.hidden = true;
  const more = button("box-act box-more", "Menu");
  more.setAttribute("aria-haspopup", "menu");
  more.setAttribute("aria-expanded", "false");
  more.setAttribute("aria-controls", "box-menu");
  const shut = button("box-act box-shut", "Close", () => dialog.close());
  const menu = el("div", "session-menu box-menu");
  Object.assign(menu, { id: "box-menu", hidden: true });
  menu.setAttribute("role", "menu");
  menu.setAttribute("aria-label", "Menu");
  const guests = el("ul", "box-guests");
  guests.setAttribute("aria-label", "Guests");
  const canvas = el("canvas");
  canvas.setAttribute("aria-hidden", "true");
  const stage = el("div", "box-stage");
  stage.setAttribute("role", "group");
  stage.setAttribute("aria-label", "Jars");
  const foot = el("div", "box-foot");
  const live = el("p", "visually-hidden");
  live.setAttribute("aria-live", "polite");
  const say = announcer(live);
  const pause = el("div", "box-pause");
  pause.hidden = true;
  pause.tabIndex = -1;
  pause.setAttribute("role", "group");
  const play = el("div", "box-play", guests, stage, canvas, foot);
  dialog.tabIndex = -1;
  dialog.setAttribute("aria-labelledby", "box-title");
  const head = el("header", "box-head", title, tabs, asked, el("div", "box-acts", undo, restart, hint, more, shut), menu);
  dialog.replaceChildren(head, play, pause, live);

  const scene = createScene(canvas, { still, marks: () => state.symbols, light: () => document.documentElement.dataset.scheme === "light" });
  let round = null;
  let board = null; // { tab, size, number, length, jars }
  let jars = []; // the button over each jar
  let loading = false; // another board is on its way: the one on screen takes no more
  let hinted = null; // the jars a hint was last given for: asked again, it is the same hint
  let aim = -1; // the jar that hint points at
  let lost = null; // the jars a hint found no way for
  let passing = false; // the strip holds a hint or an error, which the next move takes away
  let owed = null; // what is said once the pours are over: "solved" or "stuck"
  let due = 0; // the timer until it is said
  let asking = 0; // the newest board or hint asked for: an older answer is dropped
  let waiting = []; // who waits on the person now
  const known = new Set(); // the asks that were there before, or that have paused the game once
  let stopped = null; // the id of who the pause names
  let raf = 0;
  const pressed = new Map(); // by finger, the jar it went down on and is not up from

  const now = () => (loading ? null : round);

  // ------------------------------------------------------------ the picture
  const loop = (t) => {
    raf = 0;
    const going = scene.frame(t / 1000);
    serve();
    if (going) kick();
    if (!owed || scene.busy()) return;
    const what = owed;
    owed = null;
    due = setTimeout(() => ending(what), what === "solved" && !still() ? WORD_MS : 0);
  };
  const kick = () => {
    if (!raf && dialog.open) raf = requestAnimationFrame(loop);
  };
  function size() {
    const { width: w, height: h, left, top } = stage.getBoundingClientRect();
    if (!round || !w || !h) return;
    const all = play.getBoundingClientRect();
    const dpr = Math.min(devicePixelRatio || 1, 2);
    canvas.width = Math.round(all.width * dpr);
    canvas.height = Math.round(all.height * dpr);
    scene.place(jars.length, { x: left - all.left, y: top - all.top, w, h }, dpr).forEach((r, i) => {
      Object.assign(jars[i].style, { left: `${r.x}px`, top: `${r.y}px`, width: `${r.w}px`, height: `${r.h}px` });
    });
    scene.show(round, best());
    if (hinted) scene.ring(aim);
    kick();
  }
  new ResizeObserver(size).observe(stage);
  const moves = () => {
    dialog.toggleAttribute("data-still", still());
    kick();
  };
  moves();
  reduce.addEventListener("change", moves);
  new MutationObserver(() => {
    scene.repaint();
    kick();
  }).observe(document.documentElement, { attributeFilter: ["data-scheme"] });

  /** One guest for each liquid, of the cast worn. A liquid has its own regulars, who take turns by the board. */
  function seat() {
    const theme = cast();
    const all = Object.values(theme?.characters ?? {}).filter((c) => castFiles(c, theme));
    const kinds = [...new Set(board.jars.flat())].sort((a, b) => a - b);
    const turns = Math.max(1, Math.floor(all.length / LIQUIDS.length));
    guests.replaceChildren(...kinds.map((c) => {
      const who = all[(c + LIQUIDS.length * (board.number % turns)) % all.length];
      const base = who && castFiles(who, theme);
      const img = el("img");
      img.alt = "";
      if (base) showFace(img, `${base}-96.webp`, `${base}-192.webp`, 96);
      const sign = el("span", "box-sign");
      sign.style.backgroundImage = `url(${symbolOf(c).toDataURL()})`;
      const name = el("span", "box-name", who?.name ?? "");
      name.setAttribute("aria-hidden", "true");
      const li = el("li", "box-guest", img, sign, name, el("span", "visually-hidden"));
      li.dataset.liquid = c;
      li.dataset.name = who?.name ?? "A guest";
      li.style.setProperty("--liquid", LIQUIDS[c].color);
      li.style.setProperty("--accent", castAccent(who) ?? LIQUIDS[c].color);
      return li;
    }));
    serve(true);
  }
  /** Each guest whose jar is full on the picture has their drink. */
  function serve(all = false) {
    for (const li of guests.children) {
      const c = Number(li.dataset.liquid);
      const has = scene.served(c);
      if (!all && li.classList.contains("is-served") === has) continue;
      li.classList.toggle("is-served", has);
      li.lastChild.textContent = has ? `${li.dataset.name} has the ${LIQUIDS[c].name}` : `${li.dataset.name} waits for the ${LIQUIDS[c].name}`;
    }
  }

  // ------------------------------------------------------------ the words
  function nameOf(i) {
    const runs = [];
    for (const c of round.jars[i].toReversed()) {
      if (runs.at(-1)?.c === c) runs.at(-1).n += 1;
      else runs.push({ c, n: 1 });
    }
    const words = runs.map((r) => `${r.n} ${LIQUIDS[r.c].name}`).join(", ");
    return `Jar ${i + 1}: ${words || "empty"}${runs.length > 1 ? ", top first" : ""}${done(round.jars[i]) ? ", full" : ""}`;
  }
  function label() {
    jars.forEach((b, i) => {
      b.setAttribute("aria-label", nameOf(i));
      b.setAttribute("aria-pressed", String(round.picked === i));
    });
    setOff(undo, !round.undoable);
    setOff(restart, !round.pours);
    setOff(hint, round.solved);
  }
  /** The strip under the board: `words`, then its buttons. Nothing covers a jar. */
  function tell(words = null, ...buttons) {
    passing = false;
    const held = foot.contains(document.activeElement);
    foot.replaceChildren(...(words ? [words] : []), ...(buttons.length ? [el("div", "box-row", ...buttons)] : []));
    if (held && focusLost()) (foot.querySelector("button") ?? jars[0])?.focus({ preventScroll: true });
  }
  const line = (text) => el("p", "box-say", text);
  /** `text` in the strip, and to a screen reader, whose focus is elsewhere. */
  const word = (text, ...buttons) => {
    tell(line(text), ...buttons);
    say(text);
  };

  /** Whether this round is solved in the fewest pours, with no hint. */
  const best = () => round.solved && round.pours <= board.length && !round.hints;
  function score() {
    const tally = state.tally[board.tab];
    const parts = [round.pours <= board.length ? `${count(round.pours, "pour")}, the fewest there can be${best() ? ", so the wreaths are gold" : ""}.` : `${count(round.pours, "pour")}, and the fewest is ${board.length}.`];
    if (round.hints) parts.push(`With ${count(round.hints, "hint")}.`);
    if (!best()) parts.push("Gold wreaths are for the fewest pours with no hint.");
    if (tally) parts.push(`${board.tab === "day" ? "Daily" : LABELS[board.tab]} boards solved: ${tally.solved}, with gold: ${tally.fewest}.`);
    return parts.join(" ");
  }
  function ending(what) {
    if (what === "stuck") {
      const words = pours(round.jars) ? "From here it can no longer be solved." : "Nothing is left to pour here.";
      tell(line(words), button("box-go", "Undo", () => now()?.undo()), button("box-act", "Back to where it can be solved", goBack), button("box-act", "Restart", () => now()?.restart()));
      say(`${words} Undo, or restart.`);
      return;
    }
    const today = board.tab === "day";
    const go = today ? button("box-go", "Close", () => dialog.close()) : button("box-go", "Next board", () => next());
    const p = line(score());
    p.id = "box-score";
    const open = button("box-act", "Score", () => {
      const on = p.classList.toggle("is-on");
      open.setAttribute("aria-expanded", String(on));
      if (on) say(p.textContent);
    });
    open.setAttribute("aria-expanded", "false");
    open.setAttribute("aria-controls", p.id);
    tell(el("p", "box-word", "Solved"), go, ...(today ? [button("box-act", "Another board", () => next("small"))] : []), open);
    foot.append(p); // under the row, its place kept while it is not seen: nothing moves for it
    say("Solved");
    if (jars.includes(document.activeElement) || focusLost()) go.focus({ preventScroll: true });
  }

  // ------------------------------------------------------------ a board
  function save() {
    if (board) state.boards[board.tab] = { number: board.number, mine: board.mine, ...round.state };
    writeBox(state);
  }
  function heard(e) {
    scene.event(e.solved ? { ...e, best: best() } : e);
    if (!e.shown) {
      scene.ring(-1);
      hinted = null;
    }
    if (e.kind === "set") {
      scene.show(round, best());
      standing(SET[e.why]);
    } else if (e.kind === "pour") {
      clearTimeout(due);
      owed = null;
      tell();
      sound.water(e.n);
      if (e.full) sound.full(round.jars.filter(done).length - 1);
      say(`${e.n} ${LIQUIDS[e.c].name} into jar ${e.to + 1}.${e.full ? ` Jar ${e.to + 1} is full.` : ""}`);
      if (e.solved) {
        sound.solved();
        delete state.left[board.tab];
        const clean = best();
        if (board.tab === "lesson") state.lessons = Math.max(state.lessons, board.number + 1);
        else state.tally = counted(state.tally, board.tab, clean, board.mine);
        board.mine = clean || board.mine === "clean" ? "clean" : "solved";
        owed = "solved";
      } else if (stuck(round.jars)) owed = "stuck";
    } else if (e.kind === "no") say(e.from >= 0 ? `It does not fit in jar ${e.at + 1}.` : done(round.jars[e.at]) ? `Jar ${e.at + 1} is full.` : `Jar ${e.at + 1} is empty.`);
    else sound.clay(e.kind === "pick" ? 1 : 0.8);
    if (passing && !e.shown) standing(); // what else the strip says is true still
    label();
    save();
    kick();
  }
  /**
   * Put into the strip what the board on screen has to say, whatever was there: that it is solved or stuck, or, until a
   * pour, the way back to one left half played for it. `words` are for a screen reader when there is none of these; null is to be quiet.
   */
  function standing(words = null) {
    clearTimeout(due);
    owed = null;
    const before = round.past.length ? null : state.left[board.tab];
    if (round.solved) ending("solved");
    else if (stuck(round.jars)) ending("stuck");
    else if (lost === round.jars) noWay();
    else {
      if (before) tell(line("A new board."), button("box-act", "Back to the one before", () => deal(board.tab, board.tab, before.number, before)));
      else tell();
      if (words) say(before ? `${words} The way back to the one before is under it.` : words);
    }
  }
  /** Lay `made` (the engine's board) out and play it on from `saved`. `behind` is the half-played one it takes the place of. */
  function lay(made, saved, behind) {
    if (behind) state.left[made.tab] = behind;
    if (made.tab !== "lesson") state.tab = made.tab; // one asked for again after it failed, too
    board = made;
    loading = false;
    hinted = null;
    clearTimeout(due);
    owed = null;
    round = new Round(made.jars, heard, saved);
    for (const b of jars) b.remove();
    jars = made.jars.map((_, i) => {
      const b = button("box-jar", "");
      // At the press, not at its end: the jar moves under the finger. The click that follows is the same tap; a key or a screen reader sends only the click.
      b.addEventListener("pointerdown", (e) => {
        if (e.button !== 0) return; // any finger: with two thumbs the second lands before the first is up
        pressed.set(e.pointerId, { b });
        now()?.tap(i);
      });
      b.addEventListener("click", (e) => {
        if (!e.detail || ![...pressed.values()].some((p) => p.b === b)) now()?.tap(i);
      });
      return b;
    });
    stage.append(...jars);
    pick.check(made.tab);
    if (!there(made.tab, state.left[made.tab]) || state.left[made.tab].number === made.number) delete state.left[made.tab];
    size();
    seat();
    label();
    standing(round.past.length ? "Your board, as you left it." : "A new board.");
    if (focusLost() || document.activeElement === dialog) jars[0].focus({ preventScroll: true });
    save();
    kick();
  }
  const noWay = () => word("From here it cannot be solved.", button("box-go", "Back to where it can", goBack), button("box-act", "Undo", () => now()?.undo()));
  /** Stay on the board on screen: whatever was asked for comes too late. */
  function stay() {
    asking += 1;
    loading = false;
    pick.check(board.tab);
    state.tab = board.tab;
    standing();
    save();
  }
  /** Open board `number` of `size` under `tab`. The one on screen gives way only once it is here. */
  async function deal(tab, size, number, saved = null, behind = null) {
    const mine = ++asking;
    loading = true;
    clearTimeout(due); // nor is the end of the old one said over the new one's name
    owed = null;
    pick.check(tab); // at once, so that the last of two quick taps is the one that counts
    const slow = setTimeout(() => mine === asking && word("The board is on its way."), SLOW_MS);
    try {
      const made = await pourBoard(size, number);
      if (mine === asking) lay({ ...made, tab, size, number, mine: saved?.mine ?? null }, saved, behind);
    } catch (err) {
      if (mine !== asking) return;
      loading = false;
      if (board) {
        pick.check(board.tab);
        state.tab = board.tab; // a reload opens the one on screen, whether or not the strip is answered
      }
      word(`No board came: ${err?.message ?? err}`, button("box-go", "Try again", () => deal(tab, size, number, saved, behind)), ...(board ? [button("box-act", "Keep this one", stay)] : []));
      passing = true;
    } finally {
      clearTimeout(slow);
    }
  }
  /** Whether `kept` names a board of `tab` that there is: what is kept may be of an older version. */
  const there = (tab, kept) => Number.isInteger(kept?.number) && kept.number >= 0 && kept.number < (tab === "lesson" ? LESSONS : 2 ** 32);
  /** A tab's board: the one left there, else a new one. */
  function turnTo(tab) {
    const kept = state.boards[tab];
    state.tab = tab;
    if (tab === "day") {
      const number = dayNumber();
      return deal(tab, "middle", number, kept?.number === number ? kept : null);
    }
    if (there(tab, kept)) return deal(tab, tab, kept.number, kept);
    return tab === "lesson" ? deal(tab, tab, Math.min(state.lessons, LESSONS - 1)) : fresh(tab);
  }
  const fresh = (tab, behind) => deal(tab, tab, crypto.getRandomValues(new Uint32Array(1))[0], null, behind);
  /** The next board: the lessons in their order, then another of the same size; `anew` for one never seen. */
  function next(size = null, anew = false) {
    const tab = size ?? (board.tab === "lesson" ? "small" : board.tab);
    if (!size && board.tab === "lesson" && board.number + 1 < LESSONS) return deal("lesson", "lesson", board.number + 1);
    const kept = state.boards[tab];
    const half = kept?.past?.length > 0 && Array.isArray(kept.jars) && !solved(kept.jars); // one restarted counts: undo brings its pours back
    if (half && tab !== board.tab && !anew) return turnTo(tab); // one half played there is the next one
    state.tab = tab;
    return fresh(tab, half ? kept : null); // one never poured on takes no other's place
  }
  const pick = radioGroup(tabs, (tab) => turnTo(tab), (b, o) => {
    b.className = "box-tab";
    b.dataset.phone = "";
    b.textContent = o.label;
  });
  pick.list(TABS.map((value) => ({ value, label: LABELS[value] })));

  // ------------------------------------------------------------ hints
  async function showHint() {
    if (!now() || round.solved) return;
    const mine = ++asking;
    const { jars: from } = round;
    const same = () => mine === asking && round.jars === from;
    try {
      const way = await pourAnswer(from);
      if (!same()) return;
      if (!way) {
        lost = from;
        noWay();
        return;
      }
      const [a, b] = way[0];
      const what = `Pour the ${LIQUIDS[from[a].at(-1)].name}`;
      if (hinted !== from) round.hints += 1;
      hinted = from;
      aim = b;
      round.pick(a);
      scene.ring(b);
      tell(line(`${what} where the arrow points.`));
      passing = true;
      say(`${what} from jar ${a + 1} into jar ${b + 1}.`);
      kick();
      save();
    } catch (err) {
      if (!same()) return;
      word(`No hint came: ${err?.message ?? err}`);
      passing = true;
    }
  }
  /** Back to the newest board of this round that can be solved, as one step that undo takes back. */
  async function goBack() {
    if (!now()) return;
    const mine = ++asking;
    const { past } = round;
    try {
      for (let i = past.length - 1; i >= 0; i -= 1) {
        const way = await pourAnswer(past[i].jars);
        if (mine !== asking || round.past !== past) return;
        if (way) {
          round.back(i);
          return;
        }
      }
    } catch (err) {
      if (mine !== asking || round.past !== past) return;
      word(`The way back did not come: ${err?.message ?? err}`, button("box-go", "Try again", goBack), button("box-act", "Undo", () => now()?.undo()));
      passing = true;
    }
  }

  // ------------------------------------------------------------ the menu and the keys
  const CHECKS = { sound: "Sound", motion: "Motion", symbols: "Symbols" };
  const drop = createMenuButton({
    button: more,
    menu,
    draw() {
      const item = (act, words, on = null) => {
        const b = button("", words);
        b.setAttribute("role", on === null ? "menuitem" : "menuitemcheckbox");
        b.tabIndex = -1;
        b.dataset.act = act;
        if (on !== null) b.setAttribute("aria-checked", String(on));
        return b;
      };
      const another = item("new", "New board");
      setOff(another, !board || board.tab === "day"); // the day has one board
      const rule = el("hr");
      menu.replaceChildren(
        another,
        item("lessons", "Play the first three boards"),
        rule,
        ...Object.entries(CHECKS).map(([act, words]) => item(act, words, state[act])),
        ...(served ? [] : [item("keys", "Keys")]),
      );
    },
    pick(chosen, close) {
      const { act } = chosen.dataset;
      if (!(act in CHECKS)) close(true); // a switch leaves the menu open, for the next one
      if (act === "new") next(board.tab === "lesson" ? "small" : board.tab, true);
      else if (act === "lessons") deal("lesson", "lesson", 0);
      else if (act === "keys") openKeys();
      else {
        state[act] = !state[act];
        chosen.setAttribute("aria-checked", String(state[act]));
        if (act === "sound") {
          sound.on = state.sound;
          sound.clay();
        }
        save();
        moves();
      }
    },
  });
  for (const [b, goes] of [[undo, "pour-undo"], [restart, "pour-restart"], [hint, "pour-hint"], [shut, "pour-shut"]]) wearKeys(b, served ? [] : keysTo(goes, "pour"), b.textContent);
  setTip(more, "New board, sound, motion, symbols");

  /** Escape folds the score or puts the picked jar down first; then it shuts the box, which keeps the board. */
  function escape(e) {
    if (!menu.hidden || !pause.hidden) return;
    const open = foot.querySelector("[aria-controls='box-score'][aria-expanded='true']");
    if (!open && !(round?.picked >= 0)) return;
    e.preventDefault();
    if (open) open.click();
    else round.down();
  }
  dialog.addEventListener("keydown", (e) => {
    if (e.defaultPrevented || !menu.hidden || !pause.hidden || !round) return;
    if (e.key === "Escape") { // at the key: a browser lets a page refuse only so many `cancel`s in a row
      if (e.repeat) e.preventDefault(); // held down, it is one press
      else escape(e);
      return;
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
      e.preventDefault();
      now()?.undo();
      return;
    }
    const at = jars.indexOf(document.activeElement);
    const step = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: scene.perRow, ArrowUp: -scene.perRow }[e.key];
    if (step && !tabs.contains(document.activeElement)) {
      e.preventDefault();
      const to = at < 0 ? 0 : at + step;
      if (jars[to]) jars[to].focus();
      return;
    }
    if (e.altKey || e.repeat) return;
    if (/^\d$/.test(e.key) && !e.ctrlKey && !e.metaKey) {
      const i = (Number(e.key) + 9) % 10;
      jars[i]?.focus();
      if (jars[i]) now()?.tap(i);
      return;
    }
    const act = keyRow(e, "pour", "pour")?.act;
    if (act === "undo") now()?.undo();
    else if (act === "restart") now()?.restart();
    else if (act === "hint") showHint();
    else if (act === "next" && now()?.solved && board.tab !== "day") next();
    else if (act === "keys" && !served) openKeys();
    else return;
    e.preventDefault();
    e.stopPropagation();
  });
  dialog.addEventListener("pointerdown", (e) => drop.has(e.target) || drop.close(false), true);
  // The click comes right after its finger is up, or not at all.
  for (const kind of ["pointerup", "pointercancel"]) addEventListener(kind, (e) => {
    const press = pressed.get(e.pointerId);
    if (press) setTimeout(() => pressed.get(e.pointerId) === press && pressed.delete(e.pointerId), 60); // a mouse's next press has the same id
  }, true);
  dialog.addEventListener("cancel", (e) => {
    if (e.target === dialog) escape(e); // a phone's Back
  });
  dialog.addEventListener("close", (e) => {
    if (e.target !== dialog) return;
    lift(); // who waits has been seen; opened again, the board is there and the count says how many
    clearTimeout(due);
    sound.rest();
    save();
    onShown(false);
  });

  // ------------------------------------------------------------ who waits on the person
  function leave(id) {
    dialog.close();
    if (id) showAsk(id);
  }
  const lift = () => {
    pause.hidden = true;
    stopped = null;
    head.inert = play.inert = false;
  };
  function resume() {
    if (pause.hidden) return;
    lift();
    if (focusLost()) (jars[0] ?? shut).focus({ preventScroll: true });
    kick();
  }
  function stop(who) {
    drop.close(false);
    stopped = who.id;
    const img = el("img");
    img.alt = "";
    if (who.face) showFace(img, who.face, who.face2x ?? who.face, 96);
    else img.hidden = true;
    const words = `${who.name} needs you`;
    pause.setAttribute("aria-label", words);
    pause.replaceChildren(el("div", "box-card", img, el("p", "box-who", words), ...(who.ask ? [el("p", "box-what", who.ask)] : []),
      el("p", "box-kept", "Your board is kept."), el("div", "box-row", button("box-go", `Go to ${who.name}`, () => leave(who.id)), button("box-act", "Keep playing", resume))));
    pause.hidden = false;
    head.inert = play.inert = true;
    pause.focus({ preventScroll: true });
  }

  return {
    get shown() {
      return dialog.open;
    },
    open() {
      if (dialog.open) return;
      for (const w of waiting) known.add(w.id);
      dialog.showModal();
      onShown(true);
      if (round && !(board.tab === "day" && board.number !== dayNumber())) {
        size();
        label();
      } else turnTo(state.tab ?? (state.lessons < LESSONS ? "lesson" : "small"));
      dialog.focus({ preventScroll: true }); // the first jar has it once a board is there
      if (!round) return;
      jars[0].focus({ preventScroll: true });
      if (!loading && !hinted) standing(); // a hint stands as it was
    },
    /** Who waits on the person now. A new one pauses the game; the board stays. */
    asks(list) {
      waiting = list;
      const ids = new Set(list.map((w) => w.id));
      for (const id of known) if (!ids.has(id)) known.delete(id);
      const came = list.find((w) => !known.has(w.id));
      for (const id of ids) known.add(id);
      asked.hidden = !list.length;
      asked.textContent = `${list.length} need${list.length === 1 ? "s" : ""} you`;
      if (!dialog.open) return;
      if (came) stop(came);
      else if (stopped !== null && !ids.has(stopped)) resume(); // answered elsewhere; who waited before has been seen
    },
  };
}
