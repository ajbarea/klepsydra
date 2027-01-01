// The hidden box (#1000): the frame around a game. It has the bar, the sizes, the menu, the strip under the board, the pause
// for who waits on the person, and what is kept. It is loaded when the box is first opened (stillpool.js), and takes no
// time while it is shut. What is a game's own (its board, picture, words and hints) is in the game's file: pour.js, escape.js.

import { announcer, focusLost, setOff } from "../dom.js";
import { showFace } from "../face.js";
import { keyRow, keysTo, wearKeys } from "../keys.js";
import { createMenuButton } from "../menu.js";
import { radioGroup } from "../radios.js";
import { setTip } from "../tips.js";
import { createEscape } from "./escape.js";
import { TABS, counted, dayNumber, ownOf, readBox, writeBox } from "./keep.js";
import { createPour } from "./pour.js";
import { createSound } from "./sound.js";

const LABELS = { small: "Small", middle: "Middle", large: "Large", day: "Today" };
const LESSONS = 3;
/** The board has its moment before the word: ms from the end of the last move. */
const WORD_MS = 2600;
const SLOW_MS = 700; // a board that takes longer is said to be on its way
const LOCKED = "Opens once the first three boards are solved"; // no way past them (#1331)

const el = (tag, cls, ...kids) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  e.append(...kids);
  return e;
};
/** A button of the box. It changes nothing on the PC, so the phone wall shows it. */
function button(cls, words, act) {
  const b = el("button", cls, words); // raw-ok: the box's own words and boards, #1125 has no shared button yet
  b.type = "button";
  b.dataset.phone = "";
  if (act) b.addEventListener("click", () => b.getAttribute("aria-disabled") === "true" || act(b));
  return b;
}
const line = (text) => el("p", "box-say", text);

/**
 * Build the box into `dialog`, a modal one. `cast()` is the character theme worn, `showAsk(id)` goes to a session that
 * asks, `openKeys()` shows the list of keys. Returns `open()`, `asks(list)` for who waits on the person now
 * (`[{ id, name, face, face2x, ask }]`) and `shown`.
 */
export function createBox({ dialog, cast, showAsk, openKeys, served, onShown = () => {} }) {
  const state = readBox();
  let game = null; // the one on screen
  let own = null; // what is kept of it: its boards, tab, lessons and tally
  const reduce = matchMedia("(prefers-reduced-motion: reduce)");
  const still = () => reduce.matches || !state.motion;
  const sound = createSound({ listed: !served && Boolean(navigator.userAgentData), changed: () => heard() });
  sound.on = state.sound;

  const which = button("box-which", "");
  which.setAttribute("aria-haspopup", "menu");
  which.setAttribute("aria-expanded", "false");
  which.setAttribute("aria-controls", "box-games");
  const list = el("div", "session-menu box-menu box-games");
  Object.assign(list, { id: "box-games", hidden: true });
  list.setAttribute("role", "menu");
  list.setAttribute("aria-label", "Games");
  const title = el("h2", "box-title", which);
  title.id = "box-title";
  const tabs = el("div", "box-tabs");
  tabs.setAttribute("aria-label", "Board");
  const undo = button("box-act", "Undo", () => now()?.undo());
  const restart = button("box-act", "Restart", () => now()?.restart());
  const hint = button("box-act", "Hint", () => now() && game.hint());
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
  const head = el("header", "box-head", title, tabs, asked, el("div", "box-acts", undo, restart, hint, more, shut), menu, list);
  dialog.replaceChildren(head, play, pause, live);

  let round = null;
  let board = null; // the engine's, with { tab, size, number, mine }
  let loading = false; // another board is on its way: the one on screen takes no more
  let passing = false; // the strip holds a hint or an error, which the next move takes away
  let tidy = () => {}; // takes the button that has nothing left to do out of the strip
  let owed = null; // what is said once the picture is there: "solved", or a word of the game's
  let due = 0; // the timer until it is said
  let asking = 0; // the newest board or hint asked for: an older answer is dropped
  let waiting = []; // who waits on the person now
  const known = new Set(); // the asks that were there before, or that have paused the game once
  let stopped = null; // the id of who the pause names
  let raf = 0;
  const now = () => (loading ? null : round);
  /** Until a game's first three boards are solved it has no others. Every way to a board asks this, and nothing else. */
  const locked = () => own.lessons < LESSONS;

  // ------------------------------------------------------------ the picture
  const loop = (t) => {
    raf = 0;
    if (!round) return; // another game, whose board is on its way
    if (game.frame(t / 1000)) kick();
    if (!owed || game.busy()) return;
    const what = owed;
    owed = null;
    due = setTimeout(() => ending(what), what === "solved" && !still() ? (game.wait ?? WORD_MS) : 0);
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
    game.place({ x: left - all.left, y: top - all.top, w, h }, dpr);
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
    game?.repaint();
    kick();
  }).observe(document.documentElement, { attributeFilter: ["data-scheme"] });

  // ------------------------------------------------------------ the words
  function label() {
    game.label();
    setOff(undo, !round.undoable);
    setOff(restart, !round.begun);
    setOff(hint, game.over);
    tidy();
  }
  /** The board's button the keys begin at. */
  const first = () => stage.querySelector("[data-first]:not([hidden])") ?? stage.querySelector("button:not([hidden])");
  /** How far along the first three are. */
  const step = () => `Board ${board.number + 1} of ${LESSONS}`;
  /** The strip under the board: `words`, then its buttons. Nothing covers the board. With nothing to say, one of the first three says which it is. */
  function tell(words = null, ...buttons) {
    passing = false;
    if (!words && board?.tab === "lesson") words = el("p", "box-say box-step", step());
    const held = foot.contains(document.activeElement);
    foot.replaceChildren(...(words ? [words] : []), ...(buttons.length ? [el("div", "box-row", ...buttons)] : []));
    if (held && focusLost()) (foot.querySelector("button") ?? first())?.focus({ preventScroll: true });
  }
  /** `text` in the strip, and to a screen reader, whose focus is elsewhere. */
  const word = (text, ...buttons) => {
    tell(line(text), ...buttons);
    say(text);
  };

  /** How many boards like this one were solved, and how many with gold. */
  function tallied() {
    const tally = own.tally[board.tab];
    return tally ? `${board.tab === "day" ? "Daily" : LABELS[board.tab]} boards solved: ${tally.solved}, with gold: ${tally.fewest}.` : "";
  }
  function ending(what) {
    if (what !== "solved") {
      game.ending(what);
      return;
    }
    const today = board.tab === "day";
    const go = today ? button("box-go box-end", "Close", () => dialog.close()) : button("box-go", "Next board", () => next());
    const on = today ? button("box-act", "Another board", () => next("small")) : go; // a finger used to "Next board" finds a board there, and never the way out
    const score = [...game.score(), tallied()].filter(Boolean).join(" ");
    const p = line(score);
    p.id = "box-score";
    const onward = () => (go.checkVisibility() ? go : shut).focus({ preventScroll: true }); // a phone may have room for the bar's Close alone
    tidy = () => {};
    const folds = [{ label: "Score", text: score }, ...(game.more ?? [])].map(({ label: words, text, act, spent }) => {
      if (act) {
        const b = button("box-act", words, act);
        tidy = () => {
          const held = b === document.activeElement;
          b.classList.toggle("is-spent", spent()); // its place is kept: no other button moves under a finger
          if (held && spent()) onward();
        };
        return b;
      }
      const open = button("box-act", words, () => {
        const on = open.getAttribute("aria-expanded") !== "true";
        for (const b of folds) if (b.hasAttribute("aria-expanded")) b.setAttribute("aria-expanded", String(on && b === open));
        p.classList.toggle("is-on", on);
        if (!on) return;
        p.textContent = text;
        say(text);
      });
      open.setAttribute("aria-expanded", "false");
      open.setAttribute("aria-controls", p.id);
      return open;
    });
    tell(el("p", "box-word", game.word), on, ...folds, ...(today ? [go] : []));
    foot.append(p); // under the row, its place kept while it is not seen: nothing moves for it
    tidy();
    say(game.word);
    if (stage.contains(document.activeElement) || document.activeElement === dialog || focusLost()) onward();
  }

  // ------------------------------------------------------------ a board
  function save() {
    if (board) own.boards[board.tab] = { number: board.number, mine: board.mine, ...round.state };
    writeBox(state);
  }
  /** A move changes the board: what was said of it, or is still to be said, goes. */
  function moved() {
    clearTimeout(due);
    owed = null;
    tell();
  }
  /** The board is solved, `clean` if in the fewest moves with no hint; the word comes once the picture is there. The chimes play `notes` of their climb. */
  function won(clean, notes) {
    sound.solved(notes);
    delete own.left[board.tab];
    if (board.tab === "lesson") {
      own.lessons = Math.max(own.lessons, board.number + 1);
      locks();
    } else own.tally = counted(own.tally, board.tab, clean, board.mine);
    board.mine = clean || board.mine === "clean" ? "clean" : "solved";
    owed = "solved";
  }
  /** After every step of a round; `shown` is one a hint made, whose words stay. */
  function stepped(shown = false) {
    if (passing && !shown) standing(); // what else the strip says is true still
    label();
    save();
    kick();
  }
  /**
   * Put into the strip what the board on screen has to say, whatever was there: that it is solved, what the game says of it, or, until a
   * move, the way back to one left half played for it. `words` are for a screen reader when there is none of these; null is to be quiet.
   */
  function standing(words = null) {
    clearTimeout(due);
    owed = null;
    const before = round.past.length || board.tab === "lesson" ? null : own.left[board.tab]; // the first three are in their order
    if (round.solved) ending("solved");
    else if (!game.standing()) {
      if (before) tell(line("A new board."), button("box-act", "Back to the one before", () => deal(board.tab, board.tab, before.number, before)));
      else tell();
      if (words) say(before ? `${words} The way back to the one before is under it.` : words);
    }
  }
  /** Lay `made` (the engine's board) out and play it on from `saved`. `behind` is the half-played one it takes the place of. */
  function lay(made, saved, behind) {
    if (behind) own.left[made.tab] = behind;
    if (made.tab !== "lesson") own.tab = made.tab; // one asked for again after it failed, too
    board = made;
    loading = false;
    clearTimeout(due);
    owed = null;
    round = game.begin(made, saved);
    pick.check(made.tab);
    if (!there(made.tab, own.left[made.tab]) || own.left[made.tab].number === made.number) delete own.left[made.tab];
    game.seat(); // before the board has its place: a row of guests takes room from it
    size();
    label();
    standing(round.past.length ? "Your board, as you left it." : made.tab === "lesson" ? `${step()}.` : "A new board.");
    if (focusLost() || document.activeElement === dialog) first()?.focus({ preventScroll: true });
    save();
    kick();
  }
  /** Stay on the board on screen: whatever was asked for comes too late. */
  function stay() {
    asking += 1;
    loading = false;
    pick.check(board.tab);
    standing();
    save();
  }
  /** Something is asked for: returns whether it is still the newest that was. */
  function ask() {
    const mine = ++asking;
    return () => mine === asking;
  }
  /** Open board `number` of `size` under `tab`. The one on screen gives way only once it is here; until then a reload opens the size last played. */
  async function deal(tab, size, number, saved = null, behind = null) {
    if (tab !== "lesson" && locked()) return refuse();
    const newest = ask();
    loading = true;
    clearTimeout(due); // nor is the end of the old one said over the new one's name
    owed = null;
    pick.check(tab); // at once, so that the last of two quick taps is the one that counts
    const slow = setTimeout(() => newest() && word("The board is on its way."), SLOW_MS);
    try {
      const made = await game.deal(size, number);
      if (newest()) lay({ ...made, tab, size, number, mine: saved?.mine ?? null }, saved, behind);
    } catch (err) {
      if (!newest()) return;
      loading = false;
      if (board) pick.check(board.tab);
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
    if (!board && tab !== "lesson" && !locked()) own.tab = tab; // with none on screen, the one asked for is the one to open next, whether it comes or not
    const kept = own.boards[tab];
    if (tab === "day") {
      const number = dayNumber();
      return deal(tab, "middle", number, kept?.number === number ? kept : null);
    }
    if (there(tab, kept) && !(tab === "lesson" && locked() && kept.number !== own.lessons)) return deal(tab, tab, kept.number, kept);
    return tab === "lesson" ? deal(tab, tab, Math.min(own.lessons, LESSONS - 1)) : fresh(tab);
  }
  /** Say what opens the other boards. What can be done on the board on screen stays beside it. The next move takes the words away, but at the end of a board what unfolds next does. */
  function refuse() {
    const text = `The other boards open once the first three are solved.${board ? ` This is ${step().toLowerCase()}.` : ""}`;
    const unfolds = foot.querySelector("#box-score");
    if (unfolds) { // a solved board: where its score unfolds there is room on every screen
      for (const b of foot.querySelectorAll("[aria-expanded]")) b.setAttribute("aria-expanded", "false");
      unfolds.textContent = text;
      unfolds.classList.add("is-on");
      say(text);
      return;
    }
    word(text, ...foot.querySelectorAll("button"));
    passing = true;
  }
  /** Show on the tabs whether there is a way to them yet. */
  function locks() {
    for (const b of tabs.children) {
      setOff(b, locked());
      setTip(b, locked() ? LOCKED : "");
    }
  }
  const fresh = (tab, behind) => deal(tab, tab, crypto.getRandomValues(new Uint32Array(1))[0], null, behind);
  /** The next board: the lessons in their order, then another of the same size; `anew` for one never seen. */
  function next(size = null, anew = false) {
    const tab = size ?? (board.tab === "lesson" ? "small" : board.tab);
    if (!size && board.tab === "lesson" && board.number + 1 < LESSONS) return deal("lesson", "lesson", board.number + 1);
    const kept = own.boards[tab];
    const half = kept?.past?.length > 0 && game.unsolved(kept); // one restarted counts: undo brings its pours back
    if (half && tab !== board.tab && !anew) return turnTo(tab); // one half played there is the next one
    return fresh(tab, half ? kept : null); // one never played on takes no other's place
  }
  const pick = radioGroup(tabs, (tab) => turnTo(tab), (b, o) => {
    b.className = "box-tab";
    b.dataset.phone = "";
    b.textContent = o.label;
  });
  pick.list(TABS.map((value) => ({ value, label: LABELS[value] })));

  // ------------------------------------------------------------ the menu and the keys
  const CHECKS = { sound: "Sound", motion: "Motion", symbols: "Symbols" };
  const SILENT = { "no speaker": "Sound: no speaker yet", "did not start": "Sound: none yet" };
  const soundWords = () => (state.sound && SILENT[sound.lack]) || CHECKS.sound;
  /** The sound found its way out, or lost it: the switch says so, aloud too while the menu is open. */
  function heard() {
    const b = menu.querySelector("[data-act='sound']");
    if (menu.hidden || !b) return;
    b.textContent = soundWords();
    if (sound.lack) say("There is no sound yet.");
  }
  const drop = createMenuButton({
    button: more,
    menu,
    end: true,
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
      setOff(another, !board || board.tab === "day" || locked()); // the day has one board
      setTip(another, locked() ? LOCKED : "");
      const rule = el("hr");
      menu.replaceChildren(
        another,
        item("lessons", "Play the first three boards"),
        rule,
        ...Object.keys(CHECKS).map((act) => item(act, act === "sound" ? soundWords() : CHECKS[act], state[act])),
        ...(served ? [] : [item("keys", "Keys")]),
      );
    },
    pick(chosen, close) {
      const { act } = chosen.dataset;
      if (!(act in CHECKS)) close(true); // a switch leaves the menu open, for the next one
      if (act === "new") next(board.tab === "lesson" ? "small" : board.tab, true);
      else if (act === "lessons") deal("lesson", "lesson", 0);
      else if (act === "keys") sheet();
      else {
        state[act] = !state[act];
        chosen.setAttribute("aria-checked", String(state[act]));
        if (act === "symbols") game.repaint(); // what lies still is kept drawn
        if (act === "sound") {
          sound.on = state.sound;
          chosen.textContent = soundWords();
          sound.clay("down");
        }
        save();
        moves();
      }
    },
  });
  setTip(more, "New board, sound, motion, symbols");
  const choice = createMenuButton({
    button: which,
    menu: list,
    draw() {
      list.replaceChildren(...Object.values(games).map((g) => {
        const b = button("", "");
        b.append(el("strong", "", g.title), el("span", "", g.does));
        b.setAttribute("role", "menuitemradio");
        b.setAttribute("aria-checked", String(g === game));
        b.tabIndex = -1;
        b.dataset.game = g.name;
        return b;
      }));
    },
    pick(chosen, close) {
      close(true);
      if (chosen.dataset.game !== game.name) turnGame(chosen.dataset.game);
    },
  });
  setTip(which, "Another game");
  /** Put the game `name` into the frame, with no board yet. */
  function wear(name) {
    game = games[name];
    own = ownOf(state, name);
    own.lessons = Math.min(Math.max(Math.trunc(own.lessons), 0), LESSONS);
    state.game = name;
    which.textContent = game.title;
    stage.setAttribute("aria-label", game.pieces);
    dialog.dataset.game = name;
    locks();
    for (const [b, goes] of [[undo, "box-undo"], [restart, "box-restart"], [hint, "box-hint"], [shut, "box-shut"]]) wearKeys(b, served ? [] : keysTo(goes, name), b.textContent);
  }
  /** Turn to another game: the board on screen is kept, and its own comes back as it was left. */
  function turnGame(name) {
    save();
    ask(); // whatever was on its way for the other one comes too late
    clearTimeout(due);
    owed = round = board = null;
    loading = false;
    stage.replaceChildren();
    guests.replaceChildren();
    tell();
    canvas.width = 0;
    wear(name);
    dialog.focus({ preventScroll: true }); // the board has it once it is there
    begin();
  }
  /** The board to open with: the first of the three that is not solved, and after them the one left. */
  const begin = () => turnTo(locked() ? "lesson" : own.tab ?? "small");

  /** The list of keys, over the board: as at the pause, a press that is still held does nothing under it. */
  function sheet() {
    game.release?.();
    openKeys();
  }
  /** Escape folds the score or lets go of what is picked first; then it shuts the box, which keeps the board. */
  function escape(e) {
    if (!menu.hidden || !list.hidden || !pause.hidden) return;
    const open = foot.querySelector("[aria-controls='box-score'][aria-expanded='true']");
    if (open) open.click();
    else if (!round || !game.letGo()) return;
    e.preventDefault();
  }
  dialog.addEventListener("keydown", (e) => {
    if (e.defaultPrevented || !menu.hidden || !list.hidden || !pause.hidden || !round) return;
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
    if (e.key.startsWith("Arrow") && !tabs.contains(document.activeElement)) {
      e.preventDefault();
      game.arrow(e.key);
      return;
    }
    if (e.altKey || e.repeat || game.key(e)) return;
    const act = keyRow(e, "box", game.name)?.act;
    if (act === "undo") now()?.undo();
    else if (act === "restart") now()?.restart();
    else if (act === "hint") now() && game.hint();
    else if (act === "next" && now()?.solved && board.tab !== "day") next();
    else if (act === "keys" && !served) sheet();
    else return;
    e.preventDefault();
    e.stopPropagation();
  });
  dialog.addEventListener("pointerdown", (e) => {
    for (const m of [drop, choice]) if (!m.has(e.target)) m.close(false);
  }, true);
  dialog.addEventListener("cancel", (e) => {
    if (e.target === dialog) escape(e); // a phone's Back
  });
  dialog.addEventListener("close", (e) => {
    if (e.target !== dialog) return;
    game.release?.(); // one still held is over, though the box opens again before it ends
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
    if (focusLost()) (first() ?? shut).focus({ preventScroll: true });
    kick();
  }
  function stop(who) {
    drop.close(false);
    choice.close(false);
    game.release?.();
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

  const parts = {
    el, button, line, guests, stage, canvas, cast, still, sound, say, tell, word, now, moved, won, stepped, standing, ask, kick,
    marks: () => state.symbols,
    get board() {
      return board;
    },
    /** What is to be said once the picture is there. */
    owe(what) {
      owed = what;
    },
    /** The strip holds words the next move takes away. */
    pass() {
      passing = true;
    },
  };
  const games = { pour: createPour(parts), escape: createEscape(parts) };
  wear(state.game);

  return {
    get shown() {
      return dialog.open;
    },
    /** The game on screen: its keys act. */
    get game() {
      return game.name;
    },
    open() {
      if (dialog.open) return;
      for (const w of waiting) known.add(w.id);
      dialog.showModal();
      onShown(true);
      sound.wake();
      if (round && !(board.tab === "day" && board.number !== dayNumber()) && !(locked() && round.solved)) {
        size();
        label();
      } else begin();
      dialog.focus({ preventScroll: true }); // the board has it once a board is there
      if (!round) return;
      first()?.focus({ preventScroll: true });
      if (!loading && !game.hinting) standing(); // a hint stands as it was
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
