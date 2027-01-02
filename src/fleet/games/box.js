// The hidden box (#1000): the frame around a game. It has the bar, the sizes, the menu, the strip under the board, the pause
// for who waits on the person, and what is kept. It is loaded when the box is first opened (stillpool.js), and takes no
// time while it is shut. What is a game's own (its board, picture, words and hints) is in the game's file: pour.js, escape.js.

import { announcer, focusLost, setOff } from "../dom.js";
import { showFace } from "../face.js";
import { keyRow, keysTo, wearKeys } from "../keys.js";
import { createMenuButton, heldEnter } from "../menu.js";
import { radioGroup } from "../radios.js";
import { setTip } from "../tips.js";
import { createCalendar, monthName, nameOf, shortName } from "./calendar.js";
import { FIRST, createDays, isDay, monthOf } from "./days.js";
import { createEscape } from "./escape.js";
import { LANDS_S } from "./finish.js";
import { NAME, TABS, boxText, counted, dayNumber, ownOf, readBox, writeBox } from "./keep.js";
import { MEDALS, NAMES, many, medalIcon, price, verdict, within } from "./medals.js";
import { createPour } from "./pour.js";
import { createSound } from "./sound.js";

const LABELS = { small: "Small", middle: "Middle", large: "Large", day: "Today" };
const LESSONS = 3;
/** ms: a press this soon after the show began still belongs to the last move. A later one skips the show. */
const GRACE = 300;
/** ms Show me rests between two moves; a move that is simply there, with no motion, stays longer to be seen. */
const REST = { moving: 160, still: 900 };
const SLOW_MS = 700; // a board that takes longer is said to be on its way
/** Each said once, when neither store of the browser takes a solve, or a board half played. */
const UNKEPT = (day) => `${nameOf(day)} is solved but not saved: the browser refused it. It stays here until klepsydra closes, and saving is tried again until then.`;
const UNLEFT = (day) => `${nameOf(day)}, half played, is not saved: the browser refused it. It stays here until klepsydra closes, and saving is tried again until then.`;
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
  let ours = boxText(); // the entry as this window read it, or wrote it, last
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
  const undo = button("box-act", "Undo", () => back());
  const restart = button("box-act", "Restart", () => mine()?.restart());
  const hint = button("box-act", "Hint", () => now() && game.hint());
  const goal = button("box-act box-goal", "", () => aims());
  goal.hidden = true; // until a board is there to count
  goal.setAttribute("aria-controls", "box-goals");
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
  const goals = el("div", "box-goals"); // in the strip's place: it covers nothing of the board
  goals.id = "box-goals";
  goals.hidden = true;
  goals.setAttribute("role", "group");
  goals.setAttribute("aria-label", "Goals");
  const live = el("p", "visually-hidden");
  live.setAttribute("aria-live", "polite");
  const announce = announcer(live);
  let spoken = ""; // what a screen reader was told last
  const say = (text) => announce((spoken = text));
  const pause = el("div", "box-pause");
  pause.hidden = true;
  pause.tabIndex = -1;
  pause.setAttribute("role", "group");
  const play = el("div", "box-play", guests, stage, canvas, foot, goals);
  dialog.tabIndex = -1;
  dialog.setAttribute("aria-labelledby", "box-title");
  const head = el("header", "box-head", title, tabs, goal, asked, el("div", "box-acts", undo, restart, hint, more, shut), menu, list);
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
  let began = -1; // when the show at the end of a board began; -1 with none on
  let showing = null; // the way that Show me plays
  let watching = null; // the timer of Show me until its next move; null while nothing is shown
  let on = null; // the medal the player was on a move ago
  let behind = null; // what Goals took the place of in the strip, the button that had the keys, and whether the next move takes it away
  let unsaid = []; // what is still to be said of boards that were not saved: { words, day }, with UNKEPT or UNLEFT
  const told = new Set(); // which of the two was
  let shows = 0; // the newest Show me asked for: one whose way comes after the box was shut is let be
  const now = () => (loading || watching !== null || calendar.shown ? null : round);
  /** The round, for what acts on it whatever is on the screen: Show me gives way. */
  const mine = () => {
    if (unwatch()) standing();
    return now();
  };
  /** Undo: while Show me is on, that is what it takes back, and no move of the player's own. */
  const back = () => {
    if (unwatch()) standing();
    else now()?.undo();
  };
  /** Until a game's first three boards are solved it has no others. Every way to a board asks this, and nothing else. */
  const locked = () => own.lessons < LESSONS;
  /** Whether the game's daily boards have a calendar behind them: Pour's, so far. */
  const yearly = () => game.name === "pour";
  const today = () => Math.max(FIRST, dayNumber()); // a clock that is years behind shuts nobody out
  /** Whether `kept` is a board half played. */
  const begun = (kept, of = game) => (kept?.past?.length > 0 || kept?.pours > 0) && of.unsolved(kept);
  /** The board of `day` that is the day's last one played, if it is half played. */
  const halfOf = (day) => (own.boards.day?.number === day && begun(own.boards.day) ? own.boards.day : null);

  // ------------------------------------------------------------ the picture
  const loop = (t) => {
    raf = 0;
    if (!round || !dialog.open) return; // another game, whose board is on its way; or shut meanwhile, which let go of the pictures
    if (game.frame(t / 1000)) kick();
    if (!owed || game.busy()) return;
    const what = owed;
    owed = null;
    if (what === "solved") ending(what, !still());
    else due = setTimeout(() => ending(what), 0);
  };
  const kick = () => {
    if (!raf && dialog.open) raf = requestAnimationFrame(loop);
  };
  function size() {
    const { width: w, height: h, left, top } = stage.getBoundingClientRect();
    if (!round || !w || !h) return;
    skip();
    const all = play.getBoundingClientRect();
    const dpr = Math.min(devicePixelRatio || 1, 2);
    canvas.width = Math.round(all.width * dpr);
    canvas.height = Math.round(all.height * dpr);
    game.place({ x: left - all.left, y: top - all.top, w, h }, dpr);
    showing?.show(); // a phone that is turned goes on with Show me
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
    calendar.repaint();
    kick();
  }).observe(document.documentElement, { attributeFilter: ["data-scheme"] });

  // ------------------------------------------------------------ the medals
  /** Whether this board has one. The first three teach the game and have none; the menu can hide it all. */
  const graded = () => state.medals && board.tab !== "lesson";
  /** The bar's medal and count, and Goals. Both go by the marks the end goes by (medals.js). */
  function measure() {
    const has = Boolean(round && board) && !calendar.shown && graded();
    goal.hidden = !has;
    goals.hidden = !has || state.goals === "shut" || foot.childElementCount > 0;
    if (!has) return null;
    const { moves, best, one } = game.count;
    const { medal, left } = within(game.count, round.solved);
    const at = MEDALS.indexOf(medal);
    if (goal.dataset.medal !== medal) goal.replaceChildren(medalIcon(medal, 22), el("span"));
    goal.dataset.medal = medal;
    goal.lastChild.replaceChildren(String(moves), el("span", "box-kind", ` ${many(moves, one).split(" ")[1]}`));
    goal.setAttribute("aria-label", `${many(moves, one)}, ${NAMES[medal]}. Goals`);
    goal.setAttribute("aria-expanded", String(!goals.hidden));
    if (goals.hidden) return medal;
    const marks = MEDALS.map((m, i) => {
      const li = el("li", "", medalIcon(m, 30), el("span", "box-mark", el("strong", "", NAMES[m]), el("span", "", price(m, best))));
      if (i === at) li.setAttribute("aria-current", "true");
      if (i < at) {
        li.className = "is-gone";
        li.append(el("span", "visually-hidden", "out of reach"));
      }
      return li;
    });
    const room = round.solved ? "" : left === Infinity ? "Every solve earns Bronze. " : `${many(left, one)} left for ${NAMES[medal]}. `;
    goals.replaceChildren(el("ol", "", ...marks), line(`${room}A hint counts as one.${board.won ? ` Your best here: ${board.won}.` : ""}`));
    return medal;
  }
  /** Say that the medal is another one now, after what the move itself had said. */
  function heed(medal) {
    const [was, is] = [MEDALS.indexOf(on), MEDALS.indexOf(medal)];
    if (on && medal && was !== is) say(`${spoken} ${is > was ? `Now ${NAMES[medal]}.` : `${NAMES[medal]} is within reach again.`}`);
    on = medal;
  }
  /** Put back into the strip what Goals took the place of. Returns whether there was something. */
  function uncover() {
    if (!behind) return false;
    const { kids, at } = behind;
    ({ passing } = behind);
    behind = null;
    foot.replaceChildren(...kids);
    foot.firstChild.classList.remove("is-new"); // it has come down already
    measure();
    if (at && (stage.contains(document.activeElement) || adrift())) at.focus({ preventScroll: true });
    if (waits() || (round.solved && adrift())) seat(); // the button that had them may be spent by now; and at the end the way on has them, as it did
    return true;
  }
  /** Open Goals, or shut it. It stays as the player left it; what the strip said comes back after it. */
  function aims() {
    if (unwatch()) standing();
    const opens = goals.hidden;
    state.goals = opens ? "open" : "shut";
    if (opens) {
      const was = foot.childElementCount ? { kids: [...foot.childNodes], passing, at: foot.contains(document.activeElement) ? document.activeElement : null } : null;
      tell();
      behind = was;
    } else if (owed) measure(); // the end is on its way, and comes with its show
    else if (!uncover()) standing();
    if (opens) say(`${MEDALS.map((m) => `${NAMES[m]}: ${price(m, game.count.best)}`).join(", ")}. ${goals.lastChild.textContent}`);
    save();
  }

  // ------------------------------------------------------------ the words
  function label() {
    named();
    relabel();
    heed(measure());
    setOff(undo, !round.undoable);
    setOff(restart, !round.begun);
    setOff(hint, game.over);
    tidy();
  }
  /**
   * Where the keys begin: the way on at the end of a board (a phone may have room for the bar's Close alone), else the board's own button. With
   * neither, the count under Goals has them, or the box itself, and what comes next takes them from it. `strip`: they were in the strip,
   * and stay there if it has a button.
   */
  function home(strip = false) {
    if (calendar.shown) return calendar.home;
    const go = strip ? foot.querySelector(".box-go") ?? foot.querySelector("button") : round?.solved && foot.querySelector(".box-go");
    if (go) return go.checkVisibility() ? go : shut;
    if (round?.solved && !goals.hidden) return goal; // Goals has the strip, and this shuts it
    return stage.querySelector("[data-first]:not([hidden])") ?? stage.querySelector("button:not([hidden])") ?? dialog;
  }
  let parked = null; // what has the keys for want of a better place. The box has them after a press beside a button, too, and then the player uses none
  function seat(strip = false) {
    const to = home(strip);
    to.focus({ preventScroll: true });
    parked = to === dialog || to === goal ? to : null;
  }
  /** Whether keys that were in use wait for a button to go to. */
  const waits = () => focusLost() || document.activeElement === parked;
  /** Whether nobody would miss the keys where they are: these, and those on the box itself. */
  const adrift = () => waits() || document.activeElement === dialog;
  /** The board's buttons as the round stands. The last one that goes gives the keys back. */
  function relabel() {
    const held = stage.contains(document.activeElement);
    game.label();
    if (held && adrift()) seat();
  }
  /** How far along the first three are. */
  const step = () => `Board ${board.number + 1} of ${LESSONS}`;
  /** The strip under the board: `words`, then its buttons. Nothing covers the board. With nothing to say, one of the first three says which it is. */
  function tell(words = null, ...buttons) {
    passing = false;
    behind = null;
    if (!words && board?.tab === "lesson") words = el("p", "box-say box-step", step());
    const held = foot.contains(document.activeElement);
    foot.replaceChildren(...(words ? [words] : []), ...(buttons.length ? [el("div", "box-row", ...buttons)] : []));
    measure();
    if (held && focusLost()) seat(true);
  }
  /** `text` in the strip, and to a screen reader, whose focus is elsewhere. */
  const word = (text, ...buttons) => {
    tell(line(text), ...buttons);
    say(text);
  };

  /** How far from perfect, the hints in a part of its own: a small phone leaves them out (games.css). */
  const sized = (far) => {
    const [way, hints] = far.split(/(?=, counting)/);
    return hints ? [way, el("span", "box-counting", hints.slice(0, -1)), "."] : [way];
  };
  /** Put into the strip what `what` stands for: the end of a board, its own show beginning with `show`, or a word of the game's. */
  function ending(what, show = false) {
    if (what !== "solved") {
      game.ending(what);
      return;
    }
    began = -1;
    const daily = board.tab === "day";
    const dated = daily && yearly(); // the way on is the calendar
    const taught = board.tab === "lesson";
    const { medal, name, far } = graded() ? verdict(game.count) : { name: `${game.word}!` };
    const keyed = (b, goes, tip) => {
      if (!served) wearKeys(b, keysTo(goes, game.name), tip);
      return b;
    };
    const closes = daily && !dated;
    const go = closes ? button("box-go box-end", "Close", () => dialog.close()) : dated ? keyed(button("box-go", "Calendar", openCalendar), "box-calendar", "See the day in its month") : button("box-go", "Next board", () => next());
    const onto = closes ? button("box-act", "Another board", () => next("small")) : go; // a finger used to "Next board" finds a board there, and never the way out
    const theirs = board.seen ? days.get(board.number)?.way : null;
    const again = theirs ? [button("box-act", "My pours", () => showMe(theirs))] : medal === "olympian" || taught ? [] : [keyed(button("box-act", "Try again", () => mine()?.restart()), "box-restart", "The same board from its start")];
    const way = taught ? [] : [keyed(button("box-act", "Show me", () => showMe()), "box-show", "See a shortest way")];
    const p = line("");
    p.id = "box-line";
    tidy = () => {};
    const folds = (game.more ?? []).map(({ label: words, text, act, spent }) => {
      if (act) {
        const b = button("box-act", words, act);
        tidy = () => {
          const held = b === document.activeElement;
          b.classList.toggle("is-spent", spent()); // its place is kept: no other button moves under a finger
          if (held && spent()) seat();
        };
        return b;
      }
      const open = button("box-act", words, () => (open.getAttribute("aria-expanded") === "true" ? fold() : unfold(text, open)));
      open.setAttribute("aria-expanded", "false");
      open.setAttribute("aria-controls", p.id);
      return open;
    });
    const icon = medal ? [medalIcon(medal, 64, game.medalAt ? 256 : 128)] : [];
    tell(el("div", "box-lead", ...icon, el("div", "", el("p", "box-word", name), ...(far ? [el("p", "box-far", ...sized(far))] : []))), onto, ...again, ...way, ...folds, ...(closes ? [go] : []));
    foot.append(p); // under the row, its place kept while it is not seen: nothing moves for it
    tidy();
    const best = dated && medal ? days.get(board.number)?.moves : null;
    const safe = best && best < game.count.moves ? `Your ${many(best, game.count.one)} are still this day's best.` : "";
    const whole = dated && days.due(monthOf(board.number)) === monthOf(board.number) ? `${monthName(monthOf(board.number))} is full. See it brim over in the calendar.` : "";
    if (safe || whole) put(p, safe || whole);
    say([name, far, safe || whole].filter(Boolean).join(" "));
    warn();
    if (stage.contains(document.activeElement) || adrift()) seat();
    if (!show) return;
    began = performance.now();
    foot.firstChild.classList.add("is-new");
    if (medal) land(...icon);
  }
  /** Say once that a solve was not saved, where the player is looking: under the end of the board, or in the calendar. */
  function warn() {
    unsaid = unsaid.filter((u) => days.owes(u.day)); // the others were saved meanwhile
    const { words, day } = unsaid.find((u) => u.words === UNKEPT) ?? unsaid[0] ?? {};
    if (!words || !dialog.open || !yearly()) return; // it waits for who can read it
    if (calendar.shown) calendar.tell(words(day), () => days.owes(day));
    else if (foot.querySelector("#box-line")) unfold(words(day));
    else return;
    unsaid = unsaid.filter((u) => u.words !== words);
    told.add(words);
  }
  /** Show `text` in the line under the end's buttons; `by` is the one that unfolds it. */
  function unfold(text, by = null) {
    const p = foot.querySelector("#box-line");
    for (const b of foot.querySelectorAll("[aria-expanded]")) b.setAttribute("aria-expanded", String(b === by));
    put(p, text);
    say(text);
  }
  function put(p, text) {
    p.textContent = text;
    p.classList.add("is-on");
  }
  function fold() {
    foot.querySelector("#box-line").classList.remove("is-on");
    for (const b of foot.querySelectorAll("[aria-expanded]")) b.setAttribute("aria-expanded", "false");
  }
  /** The medal comes down: over the board, where the game has a place for it (`medalAt`), and from there to its own beside the word. */
  function land(icon) {
    const to = icon.getBoundingClientRect();
    const all = play.getBoundingClientRect();
    const at = game.medalAt?.();
    const k = at ? at.size / to.width : 1;
    const [x, y] = at ? [all.left + at.x - to.left - to.width / 2, all.top + at.y - to.top - to.height / 2] : [0, 0];
    const over = (scale) => `translate(${x}px, ${y}px) scale(${k * scale})`;
    const falls = [{ transform: over(1.9), opacity: 0, easing: "cubic-bezier(.5, 0, .9, .5)" }, { transform: over(0.93), opacity: 1, easing: "ease-out" }, { transform: over(1) }];
    const long = at ? 2100 : 620;
    const offsets = [0, (LANDS_S * 1000) / long, (LANDS_S * 1000 + 130) / long];
    const stays = at ? [{ transform: over(1), offset: 0.68, easing: "cubic-bezier(.6, 0, .2, 1)" }, { transform: "none", offset: 1 }] : [{ transform: "none", offset: 1 }];
    icon.animate([...falls.map((f, i) => ({ ...f, offset: offsets[i] })), ...stays], { duration: long, fill: "backwards" });
  }
  /** Go to the last picture of the show at once. */
  function skip() {
    if (began < 0) return;
    began = -1;
    game.settle();
    for (const a of play.getAnimations({ subtree: true })) a.finish();
    kick();
  }
  /** A press or a key while the show is on. */
  const hurry = () => began >= 0 && performance.now() - began > GRACE && skip();

  // ------------------------------------------------------------ Show me
  /** Play a shortest way on this board from its start, or the one the player `took`. Their solve stays as it is, and comes back after it. */
  async function showMe(took = null) {
    if (!now()?.solved || board.tab === "lesson" || owed) return; // the last move is on its way still: its own end comes first
    skip();
    const newest = ask();
    const shown = ++shows;
    const solved = round.state;
    const here = () => newest() && shown === shows && dialog.open && now()?.solved && pause.hidden;
    let demo = null;
    try {
      demo = await game.demo(took);
    } catch (err) {
      if (here() && foot.querySelector("#box-line")) unfold(`The shortest way did not come: ${err?.message ?? err}`);
      return;
    }
    if (!here() || round.state.past !== solved.past) return;
    const { one } = game.count;
    const words = line("");
    const later = (f, ms) => {
      watching = setTimeout(f, ms);
    };
    const wait = () => (game.busy() ? later(wait, 50) : later(step, still() ? REST.still : REST.moving));
    const step = () => {
      if (!demo.left) {
        later(() => {
          unwatch();
          standing();
          say(`That was ${took ? "your way" : "a shortest way"}: ${many(demo.many, one)}.`);
        }, 900);
        return;
      }
      const at = `${one[0].toUpperCase()}${one.slice(1)} ${demo.many - demo.left + 1} of ${demo.many}`;
      words.textContent = at;
      say(`${at}: ${demo.step()}`);
      kick();
      later(wait, 50);
    };
    showing = demo;
    demo.show();
    words.textContent = `${took ? "Your way" : "The shortest way"}: ${many(demo.many, one)}`;
    later(step, 700);
    tell(words, button("box-go", "Stop", mine));
    foot.querySelector("button").focus({ preventScroll: true });
    say(words.textContent);
    kick();
  }
  /** End Show me: the picture is the player's own board again. Returns whether it was on. */
  function unwatch() {
    if (watching === null) return false;
    clearTimeout(watching);
    watching = showing = null;
    game.settle();
    kick();
    return true;
  }

  // ------------------------------------------------------------ a board
  function save() {
    if (board) own.boards[board.tab] = { number: board.number, mine: board.mine, won: board.won, from: board.from, ...round.state };
    const there = boxText();
    if (there !== ours) spare(there);
    ours = writeBox(state) ?? there;
  }
  /** Another window wrote `text` into the entry, and this one is about to write over it: its day, solved or half played, is kept first. */
  function spare(text) {
    const other = readBox({ getItem: () => text });
    take(other);
    const day = other.boards.day;
    if (begun(day, games.pour)) sure(days.leave(day.number, day), UNLEFT, day.number);
  }
  /** A move changes the board: what was said of it, or is still to be said, goes. */
  function moved() {
    clearTimeout(due);
    owed = null;
    began = -1;
    board.seen = false;
    tell();
  }
  /** The board is solved; the word comes once the picture is there. The chimes play `notes` of their climb. */
  function won(notes) {
    sound.solved(notes);
    const { moves, best } = game.count;
    const clean = moves <= best; // a hint is a move: with one it is more than the fewest
    board.won = Math.min(board.won ?? Infinity, moves);
    if (state.goals === "first" && graded()) state.goals = "shut";
    delete own.left[board.tab];
    if (board.tab === "lesson") {
      own.lessons = Math.max(own.lessons, board.number + 1);
      locks();
    } else own.tally = counted(own.tally, board.tab, clean, board.mine);
    board.mine = clean || board.mine === "clean" ? "clean" : "solved";
    owed = "solved";
    if (board.tab === "day" && yearly()) keepDay(board.number);
  }
  /** Keep the solve of `day`, at once: whatever comes after it, it is not lost. */
  function keepDay(day) {
    if (!days.solved(day)) calendar.filled(day);
    const again = days.retraces(day, round.state); // the solve that is kept, taken back and made once more: a try of another kind still waits
    sure(days.keep(day, { ...game.solve, on: dayNumber() }), UNKEPT, day);
    days.finish(day, again);
  }
  /** Wait for the solve of `day`, or its board half played, to be `kept`; if no store took it, `words` say so, once. */
  async function sure(kept, words, day) {
    if ((await kept) || told.has(words)) return;
    unsaid.push({ words, day });
    warn();
  }
  /** After every step of a round; `shown` is one a hint made, whose words stay. */
  function stepped(shown = false) {
    if (behind?.passing && !shown) behind = null;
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
    began = -1;
    relabel(); // the streams that undo or a restart brought back can have the keys
    const before = round.past.length || board.tab === "lesson" ? null : own.left[board.tab]; // the first three are in their order
    if (round.solved) ending("solved");
    else if (!game.standing()) {
      if (before) tell(line("A new board."), button("box-act", "Back to the one before", () => deal(board.tab, board.tab, before.number, before)));
      else tell();
      if (words) say(before ? `${words} The way back to the one before is under it.` : words);
    }
    if (words && waits()) seat(); // undo or a restart may have brought back a button for them
  }
  /** Lay `made` (the engine's board) out and play it on from `saved`. `half` is the half-played one it takes the place of. */
  function lay(made, saved, half) {
    if (half) own.left[made.tab] = half;
    shutCalendar();
    const last = own.boards.day;
    if (made.tab === "day" && yearly() && begun(last) && saved?.past !== last.past) sure(days.leave(last.number, last), UNLEFT, last.number); // half played, it waits for its day to be opened again
    if (made.tab !== "lesson") own.tab = made.tab; // one asked for again after it failed, too
    board = made;
    loading = false;
    clearTimeout(due);
    owed = null;
    began = -1;
    on = null;
    round = game.begin(made, saved);
    pick.check(made.tab);
    if (!there(made.tab, own.left[made.tab]) || own.left[made.tab].number === made.number) delete own.left[made.tab];
    game.seat(); // before the board has its place: a row of guests takes room from it
    size();
    label();
    standing(round.past.length ? "Your board, as you left it." : made.tab === "lesson" ? `${step()}.` : "A new board.");
    if (adrift()) seat();
    save();
    kick();
  }
  /** The day's tab says which day is on screen, when it is another than today. */
  function named() {
    const day = yearly() && !calendar.shown && board?.tab === "day" && board.number !== today() ? board.number : null;
    tabs.lastChild.textContent = day ? shortName(day) : LABELS.day;
  }
  /** Stay on the board on screen: whatever was asked for comes too late. */
  function stay() {
    asking += 1;
    loading = false;
    pick.check(board.tab);
    named();
    standing();
    save();
  }
  /** Something is asked for: returns whether it is still the newest that was. */
  function ask() {
    const mine = ++asking;
    return () => mine === asking;
  }
  /** Open board `number` of `size` under `tab`, as `saved` has it, or what `saved(made)` finds. The one on screen gives way only once it is here; until then a reload opens the size last played. */
  async function deal(tab, size, number, saved = null, behind = null) {
    if (tab !== "lesson" && locked()) return refuse();
    if (unwatch()) standing();
    const newest = ask();
    loading = true;
    clearTimeout(due); // nor is the end of the old one said over the new one's name
    owed = null;
    pick.check(tab); // at once, so that the last of two quick taps is the one that counts
    const slow = setTimeout(() => {
      if (!newest()) return;
      shutCalendar();
      word("The board is on its way.");
      if (adrift()) seat(true);
    }, SLOW_MS);
    try {
      const made = await game.deal(size, number);
      const kept = typeof saved === "function" ? await saved(made) : saved;
      if (newest()) lay({ ...made, tab, size, number, mine: kept?.mine ?? null, won: Number.isInteger(kept?.won) ? kept.won : undefined, seen: Boolean(kept?.seen), from: kept?.at ?? kept?.from }, kept, behind);
    } catch (err) {
      if (!newest()) return;
      loading = false;
      shutCalendar();
      if (board) pick.check(board.tab);
      word(`No board came: ${err?.message ?? err}`, button("box-go", "Try again", () => deal(tab, size, number, saved, behind)), ...(tab === "day" && yearly() ? [button("box-act", "Calendar", openCalendar)] : board ? [button("box-act", "Keep this one", stay)] : []));
      if (adrift()) seat(true); // the calendar went, and its button with it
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
    if (tab === "day" && yearly()) return openCalendar();
    if (tab === "day") {
      const number = dayNumber();
      return deal(tab, "middle", number, kept?.number === number ? kept : null);
    }
    if (there(tab, kept) && !(tab === "lesson" && locked() && kept.number !== own.lessons)) return deal(tab, tab, kept.number, kept);
    return tab === "lesson" ? deal(tab, tab, Math.min(own.lessons, LESSONS - 1)) : fresh(tab);
  }
  // ------------------------------------------------------------ the calendar
  const days = createDays("pour", { changed: () => calendar.refresh(), wayTo: (kept) => games.pour.wayTo(kept) });
  /** In place of the board, once what is kept is there: it never shows a month as empty that is not. What was on its way is let be, and the board under it stays as it is. */
  async function openCalendar() {
    if (locked()) return refuse();
    if (calendar.shown) return undefined;
    if (unwatch()) standing();
    skip();
    const newest = ask();
    if (!days.known) {
      loading = true;
      pick.check("day");
      const slow = setTimeout(() => {
        if (!newest()) return;
        word("The calendar is on its way.");
        if (adrift()) seat(true);
      }, SLOW_MS);
      await days.read();
      clearTimeout(slow);
      if (!newest()) return undefined;
    }
    loading = false;
    clearTimeout(due);
    owed = null;
    began = -1;
    const at = board?.tab === "day" && (round.solved || begun(round.state)) ? board.number : null; // from one that was only looked at, the calendar goes on where it was
    own.tab = "day";
    own.calendar = true;
    pick.check("day");
    play.hidden = true;
    for (const b of [undo, restart, hint, goal]) b.hidden = true;
    dialog.dataset.page = "days";
    calendar.show(at);
    named();
    warn();
    save();
    if (adrift()) seat();
    return undefined;
  }
  function shutCalendar() {
    if (!calendar.shown) return;
    calendar.hide();
    own.calendar = false;
    delete dialog.dataset.page;
    play.hidden = false;
    for (const b of [undo, restart, hint]) b.hidden = false;
    measure();
  }
  /** Open the board of `day`: to "play" it, from where it was left; to "see" it as it was solved; or to play it "anew". */
  function openDay(day, how) {
    const solve = days.get(day);
    const was = solve && { won: solve.moves, mine: solve.moves && solve.moves === solve.fewest ? "clean" : "solved" };
    const saved = {
      play: async () => (await days.further(day, halfOf(day))) ?? was,
      see(made) {
        const state = game.replayed(made, solve);
        return state ? { ...was, ...state, seen: true } : was; // its pours do not solve it: it is played anew
      },
      anew: () => was,
    }[how];
    return deal("day", "middle", day, saved);
  }
  const calendar = createCalendar({
    el, button, say, still, sound, beat, cast, days, today,
    begun: (day) => Boolean(halfOf(day)) || days.begun(day),
    graded: () => state.medals,
    light: () => document.documentElement.dataset.scheme === "light",
    open: openDay,
  });
  play.after(calendar.page);
  /** Keep the board of the day that `from`, a saved state, has solved. */
  async function take(from) {
    const kept = from.boards.day;
    const solve = isDay(kept?.number) ? games.pour.solveOf(kept) : null;
    if (solve) await sure(days.keep(kept.number, solve), UNKEPT, kept.number);
  }
  /** Read what is kept, and take over the board of the day that an older klepsydra, or a page that was stopped, had solved. */
  async function takeOver() {
    await Promise.all([take(state), days.read()]);
    for (const day of days.unmeasured) {
      const made = await games.pour.deal("middle", day).catch(() => null); // the next time, then
      if (made) await days.keep(day, { ...days.get(day), fewest: made.length });
    }
    calendar.refresh();
  }
  // Another window wrote, and this one's next write takes the place of it: the solve of a window with an older klepsydra, which keeps it nowhere
  // else, and one of the first three, which must not lock the boards again.
  window.addEventListener("storage", (e) => {
    if (e.key !== NAME) return;
    const other = readBox({ getItem: () => e.newValue });
    take(other).then(calendar.refresh);
    for (const name of Object.keys(games)) ownOf(state, name).lessons = Math.max(ownOf(state, name).lessons, ownOf(other, name).lessons);
    locks();
  });

  /** Say what opens the other boards. What can be done on the board on screen stays beside it. The next move takes the words away, but at the end of a board what unfolds next does. */
  function refuse() {
    const text = `The other boards open once the first three are solved.${board ? ` This is ${step().toLowerCase()}.` : ""}`;
    if (foot.querySelector("#box-line")) { // a solved board: its line has room on every screen
      unfold(text);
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
    const half = begun(kept); // one restarted counts: undo brings its pours back
    if (half && tab !== board.tab && !anew) return turnTo(tab); // one half played there is the next one
    return fresh(tab, half ? kept : null); // one never played on takes no other's place
  }
  const pick = radioGroup(tabs, (tab) => turnTo(tab), (b, o) => {
    b.className = "box-tab";
    b.dataset.phone = "";
    b.textContent = o.label;
  });
  pick.list(TABS.map((value) => ({ value, label: LABELS[value] })));
  tabs.addEventListener("click", (e) => { // heard before the tab itself: from another month or the year back to this one, and a board on its way is let be
    if (!tabs.lastChild.contains(e.target) || !calendar.shown) return;
    ask();
    loading = false;
    own.tab = "day";
    pick.check("day");
    calendar.now();
  }, true);
  tabs.lastChild.addEventListener("click", () => (!board || board.tab === "day") && yearly() && !locked() && openCalendar()); // it is the chosen one already, and leads back to the calendar

  // ------------------------------------------------------------ the menu and the keys
  const CHECKS = { sound: "Sound", motion: "Motion", symbols: "Symbols", medals: "Medals and count" };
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
      setOff(another, !board || board.tab === "day" || calendar.shown || locked()); // the day has one board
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
        calendar.refresh();
        if (act === "medals" && round && board && !calendar.shown) {
          if (round.solved && watching === null && !owed) standing();
          else if (state.medals || !uncover()) measure();
          on = null;
        }
        save();
        moves();
      }
    },
  });
  setTip(more, "New board, sound, motion, symbols, medals");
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
    for (const [b, goes] of [[undo, "box-undo"], [restart, "box-restart"], [hint, "box-hint"], [goal, "box-goal"], [shut, "box-shut"]]) wearKeys(b, served ? [] : keysTo(goes, name), b === goal ? "What each medal costs on this board" : b.textContent);
  }
  /** Turn to another game: the board on screen is kept, and its own comes back as it was left. */
  function turnGame(name) {
    unwatch();
    skip();
    shutCalendar();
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
    named();
    dialog.focus({ preventScroll: true }); // the board has it once it is there
    begin();
  }
  /** What to open with: the first of the three that is not solved, and after them the board left, or the calendar. */
  function begin() {
    const tab = locked() ? "lesson" : own.tab ?? "small";
    const kept = own.boards.day;
    if (tab === "day" && yearly() && !own.calendar && isDay(kept?.number) && begun(kept)) return deal(tab, "middle", kept.number, kept); // half played, it goes on, unless the calendar was over it
    return turnTo(tab);
  }

  /** The list of keys, over the board: as at the pause, a press that is still held does nothing under it. */
  function sheet() {
    game.release?.();
    openKeys();
  }
  /** Escape goes from the year's shelf back to the month; or ends Show me, folds the line under the end or lets go of what is picked first; then it shuts the box, which keeps the board. */
  function escape(e) {
    if (!menu.hidden || !list.hidden || !pause.hidden) return;
    if (calendar.shown) {
      if (calendar.back()) e.preventDefault();
      return;
    }
    if (watching !== null) mine();
    else if (foot.querySelector("[aria-expanded='true']")) fold();
    else if (!round || !game.letGo()) return;
    e.preventDefault();
  }
  let down = null; // where the newest key went down, outside the box too: the Enter that opened it may still be held
  window.addEventListener("keydown", (e) => {
    if (!e.repeat) down = e.target;
  }, true);
  dialog.addEventListener("keydown", (e) => {
    if (e.defaultPrevented || !menu.hidden || !list.hidden || !pause.hidden) return;
    if (!round && !calendar.shown) { // no board came: the calendar needs none
      if (e.altKey || e.repeat || keyRow(e, "box", game.name)?.act !== "calendar") return;
      openCalendar();
      e.preventDefault();
      e.stopPropagation();
      return;
    }
    if (e.key === "Escape") { // at the key: a browser lets a page refuse only so many `cancel`s in a row
      if (e.repeat) e.preventDefault(); // held down, it is one press
      else escape(e);
      return;
    }
    if (calendar.shown) {
      if (calendar.busy && !head.contains(document.activeElement)) {
        if (["Shift", "Control", "Alt", "Meta", "Tab"].includes(e.key)) return;
        e.preventDefault();
        if (!e.repeat) calendar.hurry();
        return;
      }
      if (e.repeat && ["Enter", " "].includes(e.key)) e.preventDefault(); // one press opens one thing, and the one that skipped a finish none
      if (!tabs.contains(document.activeElement) && calendar.key(e)) {
        e.preventDefault();
        return;
      }
      if (e.altKey || e.repeat || served || keyRow(e, "box", game.name)?.act !== "keys") return;
      sheet();
      e.preventDefault();
      e.stopPropagation();
      return;
    }
    if (heldEnter(e) && (e.target !== down || foot.contains(e.target) || e.target === goal)) e.preventDefault(); // held, it acts where it went down alone: the one that sent the last stream is not one for Next board. In the strip and on the count it is one press
    if (!["Shift", "Control", "Alt", "Meta", "Tab"].includes(e.key)) hurry();
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
      e.preventDefault();
      back();
      return;
    }
    if (e.key.startsWith("Arrow") && !tabs.contains(document.activeElement)) {
      e.preventDefault();
      game.arrow(e.key);
      return;
    }
    if (e.altKey || e.repeat || game.key(e)) return;
    const act = keyRow(e, "box", game.name)?.act;
    if (act === "undo") back();
    else if (act === "restart") mine()?.restart();
    else if (act === "hint") now() && game.hint();
    else if (act === "calendar") openCalendar();
    else if (act === "next" && board.tab !== "day" && mine()?.solved) next();
    else if (act === "next" && yearly() && mine()?.solved) openCalendar();
    else if (act === "goals" && !goal.hidden) aims();
    else if (act === "show") showMe();
    else if (act === "keys" && !served) sheet();
    else return;
    e.preventDefault();
    e.stopPropagation();
  });
  dialog.addEventListener("focusin", (e) => {
    if (e.target !== parked) parked = null; // the keys have left: who comes back there does so on purpose
  });
  dialog.addEventListener("pointerdown", (e) => {
    parked = null;
    for (const m of [drop, choice]) if (!m.has(e.target)) m.close(false);
    hurry();
    if (calendar.page.contains(e.target)) calendar.hurry(true); // Close shuts it in the middle, and Menu lies over it
  }, true);
  dialog.addEventListener("cancel", (e) => {
    if (e.target === dialog) escape(e); // a phone's Back
  });
  dialog.addEventListener("close", (e) => {
    if (e.target !== dialog) return;
    game.release?.(); // one still held is over, though the box opens again before it ends
    lift(); // who waits has been seen; opened again, the board is there and the count says how many
    skip();
    unwatch();
    calendar.rest();
    shows += 1;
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
    head.inert = play.inert = calendar.page.inert = false;
  };
  function resume() {
    if (pause.hidden) return;
    lift();
    if (calendar.shown) calendar.wake();
    if (adrift()) seat();
    kick();
  }
  function stop(who) {
    drop.close(false);
    choice.close(false);
    game.release?.();
    if (unwatch()) standing();
    calendar.rest();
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
    head.inert = play.inert = calendar.page.inert = true;
    pause.focus({ preventScroll: true });
  }

  /** One beat of the show: heard, and the deep one felt where the browser can. */
  function beat(name) {
    sound.beat(name);
    if (name === "drum" && !still()) navigator.vibrate?.(35);
  }

  const parts = {
    el, button, beat, line, guests, stage, canvas, cast, still, sound, say, tell, word, now, moved, won, stepped, standing, ask, kick,
    marks: () => state.symbols,
    graded,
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
  takeOver();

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
      const over = round && board.tab === "day" && (yearly() ? !begun(round.state) : board.number !== dayNumber());
      if (calendar.shown) calendar.show();
      else if (round && !over && !(locked() && round.solved)) {
        size();
        label();
      } else begin();
      dialog.focus({ preventScroll: true }); // the board has it once a board is there
      if (calendar.shown) {
        seat();
        warn();
      }
      if (!round || calendar.shown) return;
      if (!loading && !game.hinting) standing(); // a hint stands as it was
      if (adrift()) seat();
      warn();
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
