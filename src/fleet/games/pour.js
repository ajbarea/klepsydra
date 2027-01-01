// Pour, the first game of the hidden box (#1000): what it adds to the box's frame (box.js). The board is rules.js, its
// picture scene.js, and the boards and hints come from the app's engine (engine.js).

import { castAccent, castFiles } from "../cast.js";
import { showFace } from "../face.js";
import { pourAnswer, pourBoard } from "./engine.js";
import { LIQUIDS, symbolOf } from "./liquids.js";
import { medalFor } from "./medals.js";
import { Round, done, played, pours, solved, stuck, wayOf } from "./rules.js";
import { createScene } from "./scene.js";

/** The pours of a solve as they are kept: two figures each. */
const written = (way) => way?.map((p) => p.join("")).join("") ?? null;
const read = (way) => way.match(/../g).map((p) => [...p].map(Number));

/** What a screen reader hears of a step that is no pour. */
const SET = { undo: "Undone.", restart: "From the start.", back: "Back at a good spot: from here it can be solved." };

/**
 * Pour for the frame `box`, which hands it its parts (`stage` for the board's buttons, `canvas`, `guests`) and what a move
 * sets off (`moved`, `won`, `stepped`, `standing`). Returns what the frame asks of a game.
 */
export function createPour(box) {
  const { el, button, line, guests, stage, cast, still, sound, say, tell, word, now } = box;
  const scene = createScene(box.canvas, { still, marks: box.marks, beat: box.beat, light: () => document.documentElement.dataset.scheme === "light" });
  let round = null;
  let jars = []; // the button over each jar
  let toFill = 0; // how many jars are full in the end: one for each liquid
  let hinted = null; // the jars the hint on the board is for
  let aim = -1; // the jar that hint points at
  const lost = new WeakSet(); // the jars no way was found for: undo comes back to the same ones
  const pressed = new Map(); // by finger, the jar it went down on and is not up from

  /** One guest for each liquid, of the cast worn. A liquid has its own regulars, who take turns by the board. */
  function seat() {
    const theme = cast();
    const all = Object.values(theme?.characters ?? {}).filter((c) => castFiles(c, theme));
    const kinds = [...new Set(box.board.jars.flat())].sort((a, b) => a - b);
    const turns = Math.max(1, Math.floor(all.length / LIQUIDS.length));
    guests.replaceChildren(...kinds.map((c) => {
      const who = all[(c + LIQUIDS.length * (box.board.number % turns)) % all.length];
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
  }
  /** A hint counts as a pour. */
  const counted = () => round.pours + round.hints;
  /** Whether this round is solved in the fewest pours, with no hint. */
  const best = () => round.solved && counted() <= box.board.length;
  /** The picture of the player's own round, as it stands. */
  function settle() {
    scene.show(round, best());
    serve();
  }
  const again = () => button("box-act", "Restart", () => now()?.restart());
  /** The board is lost: it says so, and offers what leads out of it for sure. One step back often does not, so Undo stays in the bar (#1315). */
  function atEnd() {
    const words = pours(round.jars) ? "From here it can no longer be solved." : "Nothing is left to pour here.";
    tell(line(words), button("box-go", "Back to a good spot", goBack), again());
    say(`${words} Go back to a good spot, or restart.`);
  }

  // ------------------------------------------------------------ the moves
  function heard(e) {
    scene.event(e.solved ? { ...e, best: best(), medal: box.graded() ? medalFor(counted(), box.board.length) : null } : e);
    if (!e.shown) {
      scene.ring(-1);
      hinted = null;
    }
    if (e.kind === "set") {
      scene.show(round, best());
      box.standing(SET[e.why]);
    } else if (e.kind === "pour") {
      box.moved();
      sound.water(e.n, round.jars[e.to].length - e.n);
      if (e.full) sound.full(round.jars.filter(done).length, toFill);
      say(`${e.n} ${LIQUIDS[e.c].name} into jar ${e.to + 1}.${e.full ? ` Jar ${e.to + 1} is full.` : ""}`);
      if (e.solved) box.won(toFill);
      else if (stuck(round.jars)) box.owe("stuck");
    } else if (e.kind === "no") say(e.from >= 0 ? `It does not fit in jar ${e.at + 1}.` : done(round.jars[e.at]) ? `Jar ${e.at + 1} is full.` : `Jar ${e.at + 1} is empty.`);
    else sound.clay(e.kind === "pick" ? "lift" : "down");
    box.stepped(e.shown);
  }
  /** Lay `made` out and play it on from `saved`: a button over each jar. */
  function begin(made, saved) {
    hinted = null;
    round = new Round(made.jars, heard, saved);
    toFill = new Set(made.jars.flat()).size;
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
    stage.replaceChildren(...jars);
    return round;
  }
  async function showHint() {
    if (round.solved) return;
    const newest = box.ask();
    const { jars: from } = round;
    const same = () => newest() && round.jars === from;
    try {
      const way = await pourAnswer(from);
      if (!same()) return;
      if (!way) {
        lost.add(from);
        atEnd();
        return;
      }
      const [a, b] = way[0];
      const what = `Pour the ${LIQUIDS[from[a].at(-1)].name}`;
      hinted = from;
      aim = b;
      round.pick(a);
      scene.ring(b);
      tell(line(`${what} where the arrow points.`));
      box.pass();
      say(`${what} from jar ${a + 1} into jar ${b + 1}.`);
      round.hinted(); // after the words: what it costs is said behind them
      box.stepped(true);
    } catch (err) {
      if (!same()) return;
      word(`No hint came: ${err?.message ?? err}`);
      box.pass();
    }
  }
  /** The player's own pours that led to `kept`, a board saved by the box; null when its steps do not say. */
  const wayTo = ({ jars, pours: n, past }) => ([past, jars].every(Array.isArray) && jars.every(Array.isArray) && past.every((p) => Array.isArray(p?.jars) && p.jars.length === jars.length && p.jars.every(Array.isArray)) ? written(wayOf({ jars, pours: n, past })) : null);
  /** A way from the board's start, played by a round of its own and not the player's: the pours `kept` of a solve, or the shortest. */
  async function demo(kept = null) {
    const { jars: start } = box.board;
    const way = kept ? read(kept) : await pourAnswer(start);
    let at = 0;
    const shown = new Round(start, (e) => {
      scene.event({ ...e, solved: false });
      if (e.kind === "pour") sound.water(e.n, shown.jars[e.to].length - e.n);
      else sound.clay("lift");
    });
    return {
      many: way.length,
      get left() {
        return way.length - at;
      },
      show() {
        scene.show(shown);
        serve();
      },
      step() {
        const [a, b] = way[at];
        const what = LIQUIDS[shown.jars[a].at(-1)].name;
        at += 1;
        shown.tap(a);
        shown.tap(b);
        return `the ${what} from jar ${a + 1} into jar ${b + 1}.`;
      },
    };
  }
  /** Back to the newest board of this round that can be solved, as one step that undo takes back: the first one, if none is kept that can. */
  async function goBack() {
    if (!now()) return;
    const newest = box.ask();
    const { past } = round;
    try {
      for (let i = past.length - 1; i >= 0; i -= 1) {
        const way = await pourAnswer(past[i].jars);
        if (!newest() || round.past !== past) return;
        if (way) {
          round.back(i);
          return;
        }
        lost.add(past[i].jars);
      }
      round.restart();
    } catch (err) {
      if (!newest() || round.past !== past) return;
      word(`The way back did not come: ${err?.message ?? err}`, button("box-go", "Try again", goBack), again());
      box.pass();
    }
  }

  // The click comes right after its finger is up, or not at all.
  for (const kind of ["pointerup", "pointercancel"]) addEventListener(kind, (e) => {
    const press = pressed.get(e.pointerId);
    if (press) setTimeout(() => pressed.get(e.pointerId) === press && pressed.delete(e.pointerId), 60); // a mouse's next press has the same id
  }, true);

  return {
    name: "pour",
    title: "Pour",
    does: "Sort the liquids",
    pieces: "Jars",
    word: "Solved",
    /** Board `number` of `size`, from the engine. */
    deal: pourBoard,
    begin,
    /** The jars' places in `space`, and over them their buttons. */
    place(space, dpr) {
      const beside = getComputedStyle(guests).position === "absolute"; // games.css says where there is room for the guests beside the jars
      scene.place(jars.length, space, dpr, beside).forEach((r, i) => {
        Object.assign(jars[i].style, { left: `${r.x}px`, top: `${r.y}px`, width: `${r.w}px`, height: `${r.h}px` });
      });
      if (beside) for (const [k, v] of Object.entries(scene.block)) guests.style.setProperty(`--jars-${k}`, `${v}px`);
      scene.show(round, best());
      serve();
      if (hinted) scene.ring(aim);
    },
    seat,
    label,
    /** What the medals go by: the moves so far, the hints among them, the fewest there can be, and what one is called. */
    get count() {
      return { moves: counted(), hints: round.hints, best: box.board.length, one: "pour" };
    },
    hint: showHint,
    demo,
    settle,
    /** Draw the moment `t`, in seconds; returns whether something still moves. */
    frame(t) {
      const more = scene.frame(t);
      serve();
      return more;
    },
    busy: scene.busy,
    repaint: scene.repaint,
    /** Say what is owed (`owe`) and is not that the board is solved. */
    ending: atEnd,
    /** Put into the strip what stands of an unsolved board; false when there is nothing. */
    standing() {
      if (!stuck(round.jars) && !lost.has(round.jars)) return false;
      atEnd();
      return true;
    },
    /** A hint is on the board: its words stand. */
    get hinting() {
      return hinted !== null;
    },
    /** Nothing is left to do: no hint. */
    get over() {
      return round.solved;
    },
    /** What the calendar keeps of this round's solve (days.js). */
    get solve() {
      return { moves: counted(), hints: round.hints, fewest: box.board.length, way: written(wayOf(round.state)) };
    },
    /** The same of `kept`, a board saved by the box; null if it was never solved. One solved and begun again has its count alone. */
    solveOf(kept) {
      if (!Array.isArray(kept?.jars) || !kept.jars.every(Array.isArray) || !Array.isArray(kept.past)) return kept?.mine ? { moves: kept.won } : null;
      if (!solved(kept.jars)) return kept.mine ? { moves: kept.won } : null;
      const { pours: n, hints = 0 } = kept;
      return kept.won < n + hints ? { moves: kept.won } : { moves: n + hints, hints, way: wayTo(kept) };
    },
    wayTo,
    /** The board `start` as the solve `kept` left it, to lay out again; null when its pours are not known or do not solve it. */
    replayed({ jars: start }, { way, hints }) {
      const state = way && played(start, read(way));
      return state && { ...state, hints };
    },
    /** Whether what is kept of a board is one not solved yet. */
    unsolved: (kept) => Array.isArray(kept.jars) && kept.jars.every(Array.isArray) && !solved(kept.jars),
    /** Put the picked jar down; false when none is. */
    letGo() {
      if (round.picked < 0) return false;
      round.down();
      return true;
    },
    /** An arrow key goes to the next jar, or the one under it. */
    arrow(key) {
      const at = jars.indexOf(document.activeElement);
      const to = at < 0 ? 0 : at + { ArrowRight: 1, ArrowLeft: -1, ArrowDown: scene.perRow, ArrowUp: -scene.perRow }[key];
      jars[to]?.focus();
    },
    /** A jar's number taps it; returns whether `e` is such a key. */
    key(e) {
      if (!/^\d$/.test(e.key) || e.ctrlKey || e.metaKey) return false;
      const i = (Number(e.key) + 9) % 10;
      jars[i]?.focus();
      if (jars[i]) now()?.tap(i);
      return true;
    },
  };
}
