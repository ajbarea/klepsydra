// The way into the hidden box (#1000): a small still pool in the corner of the Timeline, where the hours meet the names;
// on the phone, where that corner is too low for a finger, last on the page.
// It does not move and costs the wall nothing; the game behind it is loaded when it is first opened.
import { setTip } from "./tips.js";

/**
 * `place(pool)` puts the pool where it belongs. `box()` is what the box needs from the wall (games/box.js createBox), `failed(err)` hears
 * that it did not load. Returns `asks(list)` for who waits on the person now, `shown` and `game`.
 */
export function createStillPool({ place, dialog, box, failed }) {
  const pool = document.createElement("button"); // raw-ok: a pool to look into, not a control of the wall
  pool.type = "button";
  pool.className = "still-pool";
  pool.dataset.phone = "";
  pool.setAttribute("aria-label", "A still pool");
  pool.setAttribute("aria-haspopup", "dialog");
  setTip(pool, "A still pool");
  place(pool);
  let made = null; // the box, once it is loaded
  let waiting = [];
  const load = async () => {
    if (!document.getElementById("box-look")) {
      const look = Object.assign(document.createElement("link"), { id: "box-look", rel: "stylesheet", href: "fleet/games/games.css" });
      const there = new Promise((ok, no) => Object.assign(look, { onload: ok, onerror: () => no(new Error("its style did not load")) }));
      document.head.append(look);
      await there.catch((err) => {
        look.remove(); // the next press asks again
        throw err;
      });
    }
    const { createBox } = await import("./games/box.js");
    made ??= createBox({ dialog, ...box() });
    made.asks(waiting);
  };
  pool.addEventListener("click", async () => {
    try {
      if (!made) await load();
      made.open();
    } catch (err) {
      failed(err);
    }
  });
  return {
    get shown() {
      return made?.shown ?? false;
    },
    /** The game on screen in the box. */
    get game() {
      return made?.game;
    },
    asks(list) {
      waiting = list;
      made?.asks(list);
    },
  };
}
