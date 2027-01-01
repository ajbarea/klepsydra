// The way into the hidden box (#1000): a small still pool, one in sight in each view of the fleet (#1318) and one box behind them all.
// On the PC it stands in the corner of the Timeline, where the hours meet the names, and first in the bar over Agents, or last on
// the page in a narrow window whose bar is full (barfit.js withPool). The phone has one for both, in the tabs' row beside the gear,
// and first in the header where there are no tabs. It does not move, and nothing of it runs while the box is shut; the game
// behind it is loaded when it is first opened.
import { setTip } from "./tips.js";

/**
 * `places` has for each place a function that puts its pool there. `box()` is what the box needs from the
 * wall (games/box.js createBox), `failed(err)` hears that it did not load. Returns `asks(list)`
 * for who waits on the person now, `shown` and `game`.
 */
export function createStillPool({ places, dialog, box, failed }) {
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
  const open = async () => {
    try {
      if (!made) await load();
      made.open();
    } catch (err) {
      failed(err);
    }
  };
  const pools = [];
  // Shut in another window than it was opened in, its pool may have given way to the other.
  dialog.addEventListener("close", (e) => {
    const at = document.activeElement; // still in the dialog, where nothing took the focus back
    if (e.target === dialog && (at === document.body || dialog.contains(at))) pools.find((p) => p.checkVisibility())?.focus({ preventScroll: true });
  });
  for (const [where, place] of Object.entries(places)) {
    const pool = document.createElement("button"); // raw-ok: a pool to look into, not a control of the wall
    pool.type = "button";
    pool.className = "still-pool";
    Object.assign(pool.dataset, { phone: "", in: where });
    pool.setAttribute("aria-label", "A still pool");
    pool.setAttribute("aria-haspopup", "dialog");
    setTip(pool, "A still pool");
    pool.addEventListener("click", open);
    place(pool);
    pools.push(pool);
  }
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
