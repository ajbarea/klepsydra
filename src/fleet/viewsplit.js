// The session view's line between the figure and the words (#1171): where it may stand, and the handle that slides it.
// The place is kept as the picture's share of the view, one for every character, so it fits any window; where a window or
// a picture allows less, that much is shown and the share stays kept. wall.css has the view's own first split.
import { served } from "./feed.js";
import { createGrip } from "./grip.js";

/** Where the split is kept: the picture's share of the view's width, once someone has slid it. */
export const SPLIT = "klepsydra.session.split";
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

function kept() {
  try {
    const share = Number.parseFloat(localStorage.getItem(SPLIT));
    return share > 0 && share < 1 ? share : null;
  } catch {
    return null;
  }
}
function keep(share) {
  try {
    if (share === null) localStorage.removeItem(SPLIT);
    else localStorage.setItem(SPLIT, String(share));
  } catch {
    // Blocked storage: the view forgets.
  }
}

/** Put the handle in the session view, the dialog `view`. */
export function createViewSplit(view) {
  const stands = view.querySelector(".stands");
  const told = view.querySelector(".told");
  const stacked = matchMedia("(max-width: 760px)"); // wall.css puts the picture over the words there
  let share = kept();
  let figure = true;
  let held = null; // the width a drag shows, before it is anyone's to keep
  let room = null;
  let width = 0;

  const to = (px) => Math.round(Math.min(room.max, Math.max(room.min, px)));
  function lay() {
    if (!view.open) return;
    room = served || stacked.matches || view.hasAttribute("data-bare")
      ? null
      : roomFor({ width: view.clientWidth, height: view.offsetHeight, windowWidth: innerWidth, figure });
    if (!room) {
      grip.letGo();
      if (document.activeElement === grip.el) view.querySelector(".view-text").focus({ preventScroll: true });
      view.style.removeProperty("--figure-w");
    } else {
      width = to(held ?? (share === null ? room.first : share * view.clientWidth));
      view.style.setProperty("--figure-w", `${width}px`);
      const percent = (px) => Math.round((100 * px) / view.clientWidth);
      grip.set({ min: percent(room.min), max: percent(room.max), now: percent(width) });
    }
    grip.el.hidden = !room;
  }
  /** Slide it to `px`; against a limit where the kept split stands already, that stays. */
  function slideTo(px) {
    lay();
    if (to(px) === width) return;
    keep((share = to(px) / view.clientWidth));
    lay();
  }

  const grip = createGrip({
    label: "Picture width",
    controls: stands.id,
    className: "view-grip",
    tip: "Drag to resize. Double-click for the first split.",
    key(name) {
      const px = room && splitKey(name, width, room);
      if (px === null) return false;
      slideTo(px);
      return true;
    },
    reset() {
      share = null;
      keep(null);
      lay();
    },
    grab(from) {
      const was = width;
      const show = (px) => {
        held = px;
        lay();
      };
      return {
        move: (x) => show(was + x - from),
        land(x) {
          held = null;
          slideTo(was + x - from);
        },
        undo: () => show(null),
      };
    },
  });
  told.before(grip.el);
  addEventListener("resize", lay);
  view.addEventListener("close", () => grip.letGo());

  return {
    /** The view shows a picture: a whole `figure`, or a face that fills it. */
    show(isFigure) {
      figure = isFigure;
      lay();
    },
  };
}
