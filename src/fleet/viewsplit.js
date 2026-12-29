// The session view's line between the figure and the words (#1171): where it may stand, and the handle that slides it.
// The place is kept as the picture's share of the view, one for every character, so it fits any window; where a window or
// a picture allows less, that much is shown and the share stays kept. wall.css has the view's own first split.
// Let go well past a limit, the line goes all the way: the words alone, or the character alone (#1189). It never rests
// in between, so no face is half cut and no strip of words is too thin to read.
import { served } from "./feed.js";
import { createGrip } from "./grip.js";

/** Where the split is kept: the picture's share of the view's width, once someone has slid it. */
export const SPLIT = "klepsydra.session.split";
/** Where it is kept that the words stand alone. The character alone lasts only until the view closes: no click opens a view with nothing to read. */
export const WORDS = "klepsydra.session.words";
/** The words keep a line of about 45 characters, and the buttons at their foot one row. */
export const TEXT_MIN = 400;
/** The least a picture is cut to, as its width over its height, with the face still whole: a figure whose head is small in it, and a face or an emblem that fills it. */
const FACE = { figure: 0.3, close: 0.5 };
/** With less room than this to slide in, there is no handle. */
const ROOM_MIN = 48;
const STEPS = new Map([["ArrowRight", 16], ["ArrowLeft", -16], ["PageUp", 64], ["PageDown", -64]]);

/**
 * How wide the picture may be in a view of `width` by `height` px, and is at first: `{min, max, first}` in px, or null
 * where neither side can give way. `figure`: the picture is a whole figure (model.js standOf). It is drawn over all of
 * its column from the top, so no width leaves a band beside it; wider than high, a square scene would lose its foot.
 */
export function roomFor({ width, height, windowWidth, figure }) {
  const max = Math.floor(Math.min(width - TEXT_MIN, height));
  const min = Math.ceil(height * (figure ? FACE.figure : FACE.close));
  if (max - min < ROOM_MIN) return null;
  return { min, max, first: Math.round(Math.min(max, Math.max(min, Math.min((height * 9) / 16, windowWidth * 0.4)))) };
}

/** Where a key takes the picture's width, in px, or null for a key the handle leaves alone. */
export function splitKey(key, now, { min, max }) {
  if (STEPS.has(key)) return now + STEPS.get(key);
  return key === "Home" ? min : key === "End" ? max : null;
}

/** Which of the two stands alone when the picture is let go at `px` in a view `width` wide: "words" or "figure" past halfway from a limit to the edge, else null. */
export function aloneAt(px, { min, max }, width) {
  if (px < min / 2) return "words";
  return px > (max + width) / 2 ? "figure" : null;
}

/** What `name` holds in the page's own storage, or null; `store` writes it, or takes it out. Blocked storage forgets. */
function stored(name) {
  try {
    return localStorage.getItem(name);
  } catch {
    return null;
  }
}
function store(name, value) {
  try {
    if (value === null) localStorage.removeItem(name);
    else localStorage.setItem(name, String(value));
  } catch {
    // Blocked: the view forgets.
  }
}
function kept() {
  const share = Number.parseFloat(stored(SPLIT));
  return share > 0 && share < 1 ? share : null;
}

const SAYS = { words: "Words only", figure: "Character only" };
const BACK = { words: "Show character", figure: "Show words" }; // on the button that brings the other back
/** What the drag says past a limit: on the way to an end, and where letting go gets there. */
const HINT = {
  words: ["Further left for words only", "Let go for words only"],
  figure: ["Further right for the character only", "Let go for the character only"],
};

/** Put the handle in the session view, the dialog `view`. */
export function createViewSplit(view) {
  const stands = view.querySelector(".stands");
  const told = view.querySelector(".told");
  const text = view.querySelector(".view-text");
  const stacked = matchMedia("(max-width: 760px)"); // wall.css puts the picture over the words there
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  // raw-ok: a tab on the view's edge; a drawer's own tab belongs to the page's edge and opens a drawer
  const back = Object.assign(document.createElement("button"), { type: "button", className: "view-back", hidden: true });
  const hint = Object.assign(document.createElement("p"), { className: "view-hint", hidden: true });
  hint.setAttribute("aria-hidden", "true"); // for the eye on a drag; the handle's own value says the rest
  let share = kept();
  let alone = stored(WORDS) ? "words" : null;
  let figure = true;
  let held = null; // the width a drag shows, before it is anyone's to keep
  let room = null;
  let width = 0;
  let place = 0; // how far the words were read when the character took their room

  const to = (px) => Math.round(Math.min(room.max, Math.max(room.min, px)));
  function lay() {
    if (!view.open) return;
    const had = document.activeElement;
    room = served || stacked.matches || view.hasAttribute("data-bare")
      ? null
      : roomFor({ width: view.clientWidth, height: view.offsetHeight, windowWidth: innerWidth, figure });
    const only = room && held === null ? alone : null;
    const before = view.getAttribute("data-only");
    if (only === "figure" && before !== only) place = text.scrollTop;
    if (only) view.setAttribute("data-only", only);
    else view.removeAttribute("data-only");
    if (!room) {
      grip.letGo();
      view.style.removeProperty("--figure-w");
    } else {
      width = to(held ?? (share === null ? room.first : share * view.clientWidth));
      view.style.setProperty("--figure-w", `${width}px`);
      const percent = (px) => Math.round((100 * px) / view.clientWidth);
      const [min, max] = [only === "words" ? 0 : percent(room.min), only === "figure" ? 100 : percent(room.max)];
      grip.set({ min, max, now: only ? (only === "words" ? min : max) : percent(width), text: only ? SAYS[only] : "" });
    }
    if (before === "figure" && only !== before) text.scrollTop = place;
    grip.el.hidden = !room;
    back.hidden = !only;
    if (only) back.textContent = BACK[only];
    // What had the focus may be out of sight now: the other side's own takes it. A question that waits keeps the words' side in sight.
    if (only === "figure" ? had === text && !text.checkVisibility() : (had === back && !only) || (had === grip.el && !room)) (only ? back : text).focus({ preventScroll: true });
  }
  /** One of the two alone, or both again at the split they had. */
  function turn(next) {
    const was = alone;
    alone = next;
    store(WORDS, next === "words" ? 1 : null);
    lay();
    if (was !== next && !still.matches) for (const el of [stands, told]) el.animate([{ opacity: 0.2 }, { opacity: 1 }], { duration: 160, easing: "ease-out" });
  }
  /** Slide it to `px`; against a limit where the kept split stands already, that stays. */
  function slideTo(px) {
    lay();
    const at = to(px);
    if (at !== width) store(SPLIT, (share = at / view.clientWidth));
    if (alone) turn(null);
    else lay();
  }

  const grip = createGrip({
    label: "Picture width",
    controls: stands.id,
    className: "view-grip",
    tip: "Drag to resize, or all the way for one side alone. Double-click for the first split.",
    key(name, repeat) {
      if (!room) return false;
      if (name === "Enter") {
        if (!repeat) turn(alone ? null : "words");
        return true;
      }
      const from = { words: room.min, figure: room.max }[alone] ?? width;
      const px = splitKey(name, from, room);
      if (px === null) return false;
      if (alone) {
        if (alone === "words" ? px > from : px < from) slideTo(px);
      } else if (px === width && (name === "Home" || name === "End")) {
        if (!repeat) turn(name === "Home" ? "words" : "figure"); // at the limit: once more goes to the end
      } else slideTo(px);
      return true;
    },
    reset() {
      share = null;
      store(SPLIT, null);
      if (alone) turn(null);
      else lay();
    },
    grab(from) {
      const was = { words: 0, figure: view.clientWidth }[alone] ?? width;
      let away = !alone; // a side that stood alone does until the pointer has left its end
      const show = (px) => {
        const next = px === null ? null : aloneAt(px, room, view.clientWidth);
        away ||= next !== alone;
        held = away ? px : null;
        lay();
        const past = !room || held === null ? null : px < room.min ? "words" : px > room.max ? "figure" : null;
        hint.hidden = !past;
        if (past) hint.textContent = HINT[past][next ? 1 : 0];
        for (const [k, v] of [["data-past", past], ["data-going", past && next]]) if (v) view.setAttribute(k, v);
        else view.removeAttribute(k);
      };
      return {
        move: (x) => show(was + x - from),
        land(x) {
          const px = was + x - from;
          show(px);
          const next = room && aloneAt(px, room, view.clientWidth);
          const stays = !room || !away;
          show(null);
          if (stays) return;
          if (next) turn(next);
          else slideTo(px);
        },
        undo: () => show(null),
      };
    },
  });
  back.addEventListener("click", () => turn(null));
  told.before(grip.el, back, hint);
  addEventListener("resize", lay);
  view.addEventListener("close", () => {
    grip.letGo();
    if (alone !== "figure") return;
    alone = null;
    view.removeAttribute("data-only"); // it opens on its words: they take the focus only if in sight
    lay(); // told of late, it may be open again
  });

  return {
    /** The view shows a picture: a whole `figure`, or a face that fills it. */
    show(isFigure) {
      figure = isFigure;
      lay();
    },
  };
}
