// Escape, the second game of the hidden box (#1000): what it adds to the box's frame (box.js). The board is
// escape-rules.js, which finds the hints too, its picture escape-scene.js, and its boards come from the app's engine.

import { castFiles } from "../cast.js";
import { showFace } from "../face.js";
import { escapeBoard } from "./engine.js";
import { Escape, beside } from "./escape-rules.js";
import { MARKED, MEETS_S, createEscapeScene, drawSign } from "./escape-scene.js";
import { medalFor } from "./medals.js";

/** What a screen reader hears of a step that sends none off. */
const SET = { undo: "Undone.", restart: "From the start." };
/** A finger that rests this long on a stream only looks at it: ms, the usual long press. */
const LOOK_MS = 500;
const STORY = "Arethusa was a nymph whom a river would not let be. Artemis made her a stream: she ran under the sea and rose in Sicily, where her spring still flows.";
const POINTS = { "0,-1": "up", "1,0": "right", "0,1": "down", "-1,0": "left" };

/** Escape for the frame `box` (box.js), which says what it hands a game and what it asks of one. */
export function createEscape(box) {
  const { el, button, line, guests, stage, canvas, cast, still, sound, say, tell, now } = box;
  const scene = createEscapeScene(canvas, { still, marks: box.marks, beat: box.beat, light: () => document.documentElement.dataset.scheme === "light" });
  let round = null;
  let heads = []; // the button on each stream's head, for keys and screen readers; a pointer has the whole stream
  let names = []; // what each stream is called, whatever is in its way
  let hinted = -1; // the stream a hint shows
  let sign = null; // the marked stream's sign, for who waits for it
  const pressed = new Map(); // by finger, the stream it went down on, and when
  let keyed = -1; // the stream that is lit because the keys are on it: it goes with the focus, what a pointer lights does not
  let met = -1; // the one that was last stopped: what stopped it was paid for with a try, and shows until the next move

  /** Look at stream `i`. Only Small and the first boards show the way out before it is sent: on a larger one that would solve the board (#1325). */
  const look = (i) => scene.look(i, i >= 0 && ["lesson", "small"].includes(box.board.size));

  const nameOf = (i) => (i === round.board.marked ? "Arethusa" : `Stream ${names[i].n}`);
  /** One of the cast waits for the marked stream; who, goes by the board. */
  function seat() {
    const theme = cast();
    const all = Object.values(theme?.characters ?? {}).filter((c) => castFiles(c, theme));
    const who = all[box.board.number % all.length];
    const base = who && castFiles(who, theme);
    const img = el("img");
    img.alt = "";
    if (base) showFace(img, `${base}-96.webp`, `${base}-192.webp`, 96);
    if (!sign) {
      const c = Object.assign(document.createElement("canvas"), { width: 88, height: 88 });
      drawSign(c.getContext("2d"), 44, 44, 86);
      sign = `url(${c.toDataURL()})`;
    }
    const badge = el("span", "box-sign");
    badge.style.backgroundImage = sign;
    const name = el("span", "box-name", who?.name ?? "");
    name.setAttribute("aria-hidden", "true");
    const li = el("li", "box-guest", img, badge, name, el("span", "visually-hidden"));
    li.dataset.name = who?.name ?? "A guest";
    li.style.setProperty("--liquid", MARKED.color);
    guests.replaceChildren(li);
    greet(true);
  }
  /** Who waits lights up when the stream comes up beside them. */
  function greet(anyway = false) {
    const li = guests.firstElementChild;
    if (!li || (!anyway && li.classList.contains("is-served") === scene.arrived)) return;
    li.classList.toggle("is-served", scene.arrived);
    li.lastChild.textContent = scene.arrived ? `${li.dataset.name} has met Arethusa` : `${li.dataset.name} waits for Arethusa, the marked stream`;
  }
  function well() {
    const r = guests.querySelector("img")?.getBoundingClientRect();
    const all = canvas.getBoundingClientRect();
    scene.well(r?.width ? { x: r.left - all.left + r.width / 2, y: r.top - all.top + r.height / 2, r: r.width / 2 } : null);
  }

  // ------------------------------------------------------------ the words
  function label() {
    const gone = new Set(round.gone);
    const held = heads.indexOf(document.activeElement);
    const back = heads.flatMap((b, i) => (b.hidden && !gone.has(i) ? [i] : []));
    if (held >= 0 && gone.has(held)) (heads[round.after(held)] ?? stage.closest("dialog")).focus({ preventScroll: true });
    heads.forEach((b, i) => {
      b.hidden = gone.has(i);
      const by = round.blocks(i);
      b.setAttribute("aria-label", `${nameOf(i)}${i === round.board.marked ? ", the marked stream" : ""}: ${names[i].at}. ${by.length ? `In its way: ${by.map(nameOf).join(", ")}` : "Nothing in its way"}`);
    });
    if (held >= 0 && back.length === 1) heads[back[0]].focus({ preventScroll: true }); // the one that undo brought back
  }
  /** A hint counts as a stream. */
  const counted = () => round.moves + round.hints;
  const fewest = () => round.board.first + 1;
  const best = () => round.solved && counted() <= fewest();
  /** The picture of the player's own round, as it stands. */
  function settle() {
    scene.show(round, best());
    scene.mark(met);
    greet();
  }

  // ------------------------------------------------------------ the moves
  function heard(e) {
    scene.event(e.freed ? { ...e, best: best(), medal: box.graded() ? medalFor(counted(), fewest()) : null } : e);
    if (e.kind === "bump") {
      sound.clay("bump", still() ? 0 : MEETS_S);
      say(`${nameOf(e.by)} is in its way.`);
      met = e.at;
      scene.mark(met);
      look(met);
      box.stepped(true);
      return;
    }
    scene.ring(-1);
    met = -1;
    scene.mark(met);
    look(-1);
    hinted = -1;
    if (e.kind === "set") {
      scene.show(round, best());
      box.standing(SET[e.why]);
      onKeys(); // what the keys are on is lit still
    } else {
      if (e.freed || !round.solved) box.moved(); // once it is free the strip says so, whatever else goes
      sound.water(e.kind === "leave" ? Math.min(4, round.board.streams[e.at].length / 2) : 4);
      if (e.freed) box.won(4);
      else say(e.kind === "leave" ? `${nameOf(e.at)} runs off.` : "They all run off. All are free.");
    }
    box.stepped();
  }
  function hint() {
    const at = round.first();
    if (at < 0) return;
    round.hinted(at);
    hinted = at;
    met = -1; // what stopped another one is no more the point, and it may be the one that is ringed
    scene.mark(met);
    scene.ring(at);
    const words = at === round.board.marked ? "The way is clear for the marked one." : "The ringed one can go, and has to.";
    tell(line(words));
    box.pass();
    say(`${words} ${nameOf(at)}, ${names[at].at}.`);
    box.stepped(true);
  }

  /** A shortest way, for Show me: the streams that have to go, in a round of its own. */
  async function demo() {
    const shown = new Escape(round.board, (e) => {
      scene.event({ ...e, freed: false });
      sound.water(Math.min(4, round.board.streams[e.at].length / 2));
    });
    return {
      many: fewest(),
      get left() {
        return fewest() - shown.gone.length;
      },
      show: () => scene.show(shown, best()),
      step() {
        const at = shown.first();
        shown.tap(at);
        return `${nameOf(at)}, ${names[at].at}.`;
      },
    };
  }

  // ------------------------------------------------------------ the board
  /** Look at the stream the keys are on, if they are on one. */
  function onKeys() {
    keyed = heads.findIndex((b) => b.matches(":focus-visible"));
    return keyed >= 0 && look(keyed);
  }
  /** The bed over the board: a pointer has every square of a stream, not only its head. */
  function bed() {
    const all = el("div", "box-bed", ...heads.map((b, i) => [names[i].n, b]).sort(([a], [b]) => a - b).map(([, b]) => b));
    const under = (e) => {
      const r = canvas.getBoundingClientRect();
      return now() ? scene.at(e.clientX - r.left, e.clientY - r.top) : -1;
    };
    const point = (i) => {
      keyed = -1;
      all.classList.toggle("is-on", i >= 0);
      const other = look(i);
      if ((i < 0 && onKeys()) || other) box.kick(); // with nothing under the pointer, what the keys are on shows again
    };
    all.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return; // any finger: with two thumbs the second lands before the first is up
      const at = under(e);
      if (at < 0) return point(-1);
      all.setPointerCapture(e.pointerId);
      pressed.set(e.pointerId, { at, when: e.timeStamp });
      point(at);
    });
    all.addEventListener("pointermove", (e) => {
      const press = pressed.get(e.pointerId);
      const at = under(e);
      if (!press) {
        if (e.pointerType !== "touch") point(at); // a finger does not hover: one that came down beside the streams is let be
      } else if (at !== press.at) {
        press.at = -1; // off the stream it went down on: it is let be
        point(-1);
      }
    });
    all.addEventListener("pointerup", (e) => {
      const press = pressed.get(e.pointerId);
      if (!pressed.delete(e.pointerId) || press.at < 0 || !all.closest("dialog").open) return; // the box's end is told of a moment after it
      const mouse = e.pointerType === "mouse";
      if (mouse || e.timeStamp - press.when < LOOK_MS) now()?.tap(press.at);
      else point(-1);
      if (mouse && now() && !round.solved) point(under(e)); // what comes under a resting pointer at the end was not asked for
    });
    all.addEventListener("pointercancel", (e) => pressed.delete(e.pointerId) && point(-1));
    all.addEventListener("pointerleave", (e) => pressed.has(e.pointerId) || e.pointerType === "touch" || point(-1));
    return all;
  }
  function begin(made, saved) {
    hinted = met = -1;
    pressed.clear();
    round = new Escape(made, heard, saved);
    const { side, streams } = made;
    names = streams.map(([head, neck]) => {
      const [x, y] = [head % side, Math.floor(head / side)];
      return { head, at: `row ${y + 1}, column ${x + 1}, points ${POINTS[`${x - (neck % side)},${y - Math.floor(neck / side)}`]}` };
    });
    [...names].sort((a, b) => a.head - b.head).forEach((n, k) => {
      n.n = k + 1;
    });
    heads = streams.map((_, i) => {
      const b = button("box-head-of", "", () => {
        keyed = i; // only keys and a screen reader press it: what it marks goes with the focus
        now()?.tap(i);
      });
      b.addEventListener("focus", () => {
        if (!b.matches(":focus-visible")) return;
        scene.focus(i);
        onKeys();
        box.kick();
      });
      b.addEventListener("blur", () => {
        scene.focus(-1);
        if (keyed === i) look(-1); // a press takes the focus too, and what it shows stays
        box.kick();
      });
      return b;
    });
    heads[made.marked].dataset.first = "";
    stage.replaceChildren(bed());
    return round;
  }

  return {
    name: "escape",
    title: "Escape",
    does: "Free the marked stream",
    pieces: "Streams",
    word: "Free",
    get count() {
      return { moves: counted(), hints: round.hints, best: fewest(), one: "stream" };
    },
    /** Where the medal lands, over the board. */
    medalAt: scene.middle,
    /** What else can be asked for beside "Free": a button that folds words open, or one that acts for as long as it is not `spent`. */
    get more() {
      const clear = { label: "Clear the board", spent: () => round.empty, act: () => now()?.flood() };
      return [{ label: "Story", text: STORY }, ...(round.gone.at(-1) === round.board.marked && round.empty ? [] : [clear])]; // none if she was the last there
    },
    deal: escapeBoard,
    begin,
    place(space, dpr) {
      scene.place(round.board, space, dpr).forEach((r, i) => {
        Object.assign(heads[i].style, { left: `${r.x}px`, top: `${r.y}px`, width: `${r.w}px`, height: `${r.h}px` });
      });
      well();
      scene.show(round, best());
      scene.mark(met);
      onKeys();
      greet();
      scene.ring(hinted);
    },
    seat,
    label,
    hint,
    demo,
    settle,
    frame(t) {
      const more = scene.frame(t);
      greet();
      return more;
    },
    busy: scene.busy,
    repaint: scene.repaint,
    standing: () => false,
    get hinting() {
      return hinted >= 0;
    },
    get over() {
      return round.solved;
    },
    unsolved: (kept) => kept.freed !== true,
    letGo: () => false,
    /** Let every held press be: something came over the board, and a captured pointer would still tell of its end. */
    release() {
      const bed = stage.querySelector(".box-bed");
      for (const id of pressed.keys()) if (bed?.hasPointerCapture(id)) bed.releasePointerCapture(id);
      if (pressed.size) look(-1);
      pressed.clear();
      box.kick();
    },
    /** An arrow key goes to the stream beside this one that way. */
    arrow(key) {
      const [dx, dy] = { ArrowRight: [1, 0], ArrowLeft: [-1, 0], ArrowDown: [0, 1], ArrowUp: [0, -1] }[key];
      const at = heads.indexOf(document.activeElement);
      const to = at < 0 ? (round.solved ? round.after(round.board.marked) : round.board.marked) : beside(round.board, round.gone, at, dx, dy);
      heads[to]?.focus();
    },
    key: () => false,
  };
}
