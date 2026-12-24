// Settings' hand on the real meter: a slider for its size and two for its place
// (#1030). The app tells where the meter is and which size it wears after every
// change, whoever made it, and the sliders show that; while one is held, or
// what it asked for is on its way, the hand wins.
//
// One call at a time each for the size and the place, at most one a frame, and
// the newest value wins, so a fast drag never queues up behind the window. The
// app saves the place, and the gauge its size, once the changes settle.

import { ZOOM_MAX_LEVEL, ZOOM_MIN_LEVEL, clampLevel } from "../zoom.js";

export const WORN_MS = 1500; // the longest a size asked for waits for the meter to wear it
export const PAGE_LEVELS = 3; // Page Up and Page Down, on the size
export const PAGE_SHARE = 0.1; // and on the place
const FRAME_MS = 100; // a window that draws no frames (minimised) still sends its last value
const BOX = [240, 150]; // the most room the drawing of the screen takes
const THUMB_PX = 18; // a thumb is never shorter, however small the meter

const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const why = (err) => (typeof err === "string" ? err : (err?.message ?? String(err)));

/** How far the meter can go across and down, in pixels: its screen less its size. */
export const travel = ({ screen, size }) => [Math.max(0, screen[0] - size[0]), Math.max(0, screen[1] - size[1])];

/** One key on a slider at `v`: where it goes, or null for a key that is not the slider's. `step` and `page` are its two steps; `down`: it grows downward, and so do its up and down keys. */
export function keyed(key, v, { step, page, min, max, down = false }) {
  const up = down ? -1 : 1;
  const by = { ArrowRight: step, ArrowLeft: -step, ArrowUp: up * step, ArrowDown: -up * step, PageUp: up * page, PageDown: -up * page }[key];
  if (by !== undefined) return clamp(v + by, min, max);
  return { Home: min, End: max }[key] ?? null;
}

const SIDES = { x: ["left", "right"], y: ["top", "bottom"] };
/** `share` of `room` pixels along `axis` ("x" or "y"), in words. */
export function placeWords(axis, share, room) {
  const [near, far] = SIDES[axis];
  const px = Math.round(share * room);
  if (px <= 0) return `At the ${near} edge`;
  if (px >= room) return `At the ${far} edge`;
  return `${percent(px, room)}% from the ${near}, ${px} pixel${px === 1 ? "" : "s"}`;
}
/** Only an edge itself is 0% or 100%. */
const percent = (px, room) => (px <= 0 ? 0 : px >= room ? 100 : clamp(Math.round((px / room) * 100), 1, 99));

/** A place as one value, for a reset and its Undo: "home", or its two shares ("" where it cannot move) and where its screen starts. */
const placeValue = ({ x, y, on, home }) => (home ? "home" : `${x ?? ""},${y ?? ""},${on}`);
const shareOf = (text) => (text === "" || text === undefined ? undefined : Number(text));

/** The next frame, or FRAME_MS where none is drawn. */
const nextFrame = (win) => () =>
  new Promise((done) => {
    const late = setTimeout(done, FRAME_MS);
    win.requestAnimationFrame(() => {
      clearTimeout(late);
      done();
    });
  });

/**
 * Sends what is asked, one call at a time and at most one a frame. Asks made
 * meanwhile are merged, the newest of each key winning. `send(ask)` never
 * rejects; `rest()` hears each time nothing is left to send.
 */
export function createLane({ send, frame, rest }) {
  let next = null;
  let running = null;
  const run = async () => {
    while (next) {
      await frame();
      if (!next) break; // dropped
      const ask = next;
      next = null;
      await send(ask);
    }
    running = null;
    rest();
  };
  return {
    /** Resolves once this ask, or a newer one in its place, was answered. */
    ask(more) {
      next = { ...next, ...more };
      running ??= run();
      return running;
    },
    drop() {
      next = null;
    },
    idle: () => running,
  };
}

/**
 * `invoke(command, args)`; `subscribe(onSpot)`: the meter as the app tells it
 * (spot.rs); `meterOn()`: whether it shows; `changed()`: a row turned on or off,
 * or its note changed. Returns { size, spot }: the two rows' bindings (settings.js
 * mountSettings), `look()`: the meter was shown or hidden, and `refresh()`: ask
 * the app afresh.
 */
export function createMeterHand({ invoke, subscribe, meterOn, changed = () => {}, log, win = globalThis, frame = nextFrame(win), wait = WORN_MS }) {
  let heard = null; // the latest the app told
  const hand = {}; // level, x and y as asked for by hand, until the app has answered
  const held = new Set(); // the sliders under a finger or a mouse button
  const drawn = { size: null, spot: null }; // what draws each row, once it is on the page
  const waiting = new Set(); // { test, done }
  let looks = "";
  let wasOn = meterOn();
  let shownAt = Number.NEGATIVE_INFINITY; // when it was last shown: one hidden since the app started is first told of soon after

  const now = (key) => hand[key] ?? heard?.[key] ?? null;
  /** Resolves true once `test()` holds, false after `wait`. */
  const until = (test) =>
    new Promise((done) => {
      if (test()) return done(true);
      const w = { test, done: (ok) => (clearTimeout(late), waiting.delete(w), done(ok)) };
      const late = setTimeout(w.done, wait, false);
      waiting.add(w);
    });

  function hear(spot) {
    if (!Number.isFinite(spot?.n) || (heard && spot.n < heard.n)) return; // nothing told, or an older word that came late
    if (heard && heard.layout !== spot.layout) {
      // Each layout has its own size: one asked for the other is not this one's.
      sizes.drop();
      delete hand.level;
    }
    heard = spot;
    draw();
    wake();
  }
  const wake = () => [...waiting].forEach((w) => w.test() && w.done(true));

  const sizes = createLane({
    frame,
    rest: letGo,
    async send({ level }) {
      const { layout } = heard;
      try {
        await invoke("set_meter_level", { level, layout });
        // The gauge's page wears it and sizes its window; the app then tells of it.
        if (!(await until(() => !meterOn() || heard.layout !== layout || heard.level === level))) throw new Error("the meter did not answer.");
        drawn.size?.note("");
      } catch (err) {
        log.error("settings: the meter did not take a size", err, { event: "klepsydra.meter.size_failed", level, layout });
        drawn.size?.note(`Not changed: ${why(err)}`);
      }
    },
  });
  const places = createLane({
    frame,
    rest: letGo,
    async send({ home, x, y, on }) {
      try {
        if (home) hear(await invoke("reset_meter_spot"));
        if (x !== undefined || y !== undefined) hear(await invoke("move_meter", { x: x ?? null, y: y ?? null, on: on ?? null }));
        drawn.spot?.note("");
      } catch (err) {
        log.error("settings: the meter did not move", err, { event: "klepsydra.meter.move_failed" });
        drawn.spot?.note(`Not moved: ${why(err)}`);
      }
    },
  });
  const laneOf = (key) => (key === "level" ? sizes : places);

  /** A slider let go, its last ask answered, shows what the app told. */
  function letGo() {
    for (const key of Object.keys(hand)) if (!held.has(key) && !laneOf(key).idle()) delete hand[key];
    draw();
  }

  function steer(key, value) {
    hand[key] = value;
    laneOf(key).ask({ [key]: value });
    draw();
  }

  /** Wire `input` to `key`. `read()` is its value, `steps()` its key steps (`keyed`). */
  function wire(input, key, read, steps) {
    const release = () => {
      win.removeEventListener("pointerup", release, true);
      win.removeEventListener("pointercancel", release, true);
      win.removeEventListener("blur", release);
      if (held.delete(key)) letGo();
    };
    input.addEventListener("pointerdown", () => {
      if (now(key) === null) return;
      held.add(key);
      hand[key] = now(key);
      // On the window: the button may come up anywhere.
      win.addEventListener("pointerup", release, true);
      win.addEventListener("pointercancel", release, true);
      win.addEventListener("blur", release);
    });
    input.addEventListener("input", () => heard && steer(key, read()));
    input.addEventListener("keydown", (e) => {
      if (e.ctrlKey || e.altKey || e.metaKey || now(key) === null) return;
      const to = keyed(e.key, now(key), steps());
      if (to === null) return;
      e.preventDefault(); // a browser's own steps differ from one direction to the other
      if (to !== now(key)) steer(key, to);
    });
  }

  function draw() {
    if (meterOn() && !wasOn) shownAt = performance.now();
    wasOn = meterOn();
    if (!meterOn() || !heard) {
      held.clear();
      for (const key of Object.keys(hand)) delete hand[key];
      sizes.drop();
      places.drop();
    }
    drawn.size?.draw();
    drawn.spot?.draw();
    const next = JSON.stringify([size.view(), spot.view()].map(({ disabled, note }) => [disabled, note]));
    if (next === looks) return;
    looks = next;
    changed();
  }

  /** Why neither row can be used now; "" when they can. */
  const off = (what) => (!meterOn() ? `The meter is hidden. Turn on Show the meter to ${what} it.` : heard ? "" : "The meter is still starting.");

  /** Resolves once nothing asked for is on its way and the meter wears the layout last chosen. */
  async function idle() {
    await Promise.all([sizes.idle(), places.idle()]);
    if (!heard && performance.now() - shownAt < wait) await until(() => heard || !meterOn());
    if (!heard || !meterOn()) return;
    const compact = await invoke("get_layout").catch(() => null);
    if (typeof compact === "boolean") await until(() => !meterOn() || (heard.layout === "compact") === compact);
  }

  const size = {
    view: () => ({ ...(heard && { value: now("level") }), disabled: Boolean(off("size")), note: off("size") }),
    idle,
    /** The size row's slider; returns what picks a level. */
    wire({ input, value, note, shown, words }) {
      wire(input, "level", () => clampLevel(Number(input.value)), () => ({ step: 1, page: PAGE_LEVELS, min: ZOOM_MIN_LEVEL, max: ZOOM_MAX_LEVEL }));
      let last = null;
      drawn.size = {
        note,
        draw() {
          const level = now("level");
          if (level === null || level === last) return;
          last = level;
          input.value = String(level);
          value.textContent = words(level);
          input.setAttribute("aria-valuetext", words(level));
          shown(level);
        },
      };
      drawn.size.draw();
      return (level) => {
        hand.level = level;
        const asked = sizes.ask({ level });
        draw();
        return asked;
      };
    },
  };

  const spot = {
    view: () => {
      const [across, down] = heard ? travel(heard) : [1, 1];
      const stuck = !across && !down ? "The meter fills its screen, so it cannot move." : !across ? "The meter is as wide as its screen, so it moves only up and down." : !down ? "The meter is as tall as its screen, so it moves only left and right." : "";
      return { ...(heard && { value: placeValue(heard) }), disabled: Boolean(off("move")), note: off("move") || stuck };
    },
    idle,
    /** The place row's two sliders and the drawing between them; returns what picks a place. */
    wire({ box, x, y, says, note, shown }) {
      const inputs = { x, y };
      const room = (axis) => (heard ? travel(heard)[axis === "x" ? 0 : 1] : 0);
      for (const axis of ["x", "y"]) {
        wire(inputs[axis], axis, () => clamp(Number(inputs[axis].value) / 100, 0, 1), () => ({ step: 1 / room(axis), page: PAGE_SHARE, min: 0, max: 1, down: axis === "y" }));
      }
      let last = "";
      drawn.spot = {
        note,
        draw() {
          if (!heard) {
            for (const input of [x, y]) input.disabled = true;
            return;
          }
          const at = { x: now("x"), y: now("y") };
          const key = JSON.stringify([at, heard, meterOn()]);
          if (key === last) return;
          last = key;
          const [w, h] = heard.screen;
          const scale = Math.min(BOX[0] / w, BOX[1] / h);
          const long = (i) => Math.min(heard.size[i], heard.screen[i]) * scale; // the meter's side in the drawing
          const px = (v) => `${Math.round(v * 10) / 10}px`;
          const look = (name, v) => box.style.setProperty(name, v);
          look("--sw", px(w * scale));
          look("--sh", px(h * scale));
          look("--w", px(Math.max(4, long(0))));
          look("--h", px(Math.max(4, long(1))));
          look("--x", String(at.x ?? 0));
          look("--y", String(at.y ?? 0));
          // As long as the meter is there, so each runs along beside it.
          look("--thumb-x", px(Math.max(THUMB_PX, long(0))));
          look("--thumb-y", px(Math.max(THUMB_PX, long(1))));
          for (const axis of ["x", "y"]) {
            const input = inputs[axis];
            input.disabled = !meterOn() || at[axis] === null;
            input.value = String((at[axis] ?? 0) * 100);
            input.setAttribute("aria-valuetext", at[axis] === null ? "It cannot move this way" : placeWords(axis, at[axis], room(axis)));
          }
          const part = (axis, word) => (at[axis] === null ? `full ${axis === "x" ? "width" : "height"}` : `${percent(Math.round(at[axis] * room(axis)), room(axis))}% ${word}, ${Math.round(at[axis] * room(axis))} px`);
          says.replaceChildren(...[part("x", "across"), part("y", "down")].map((t) => Object.assign(box.ownerDocument.createElement("span"), { textContent: t })));
          shown(placeValue({ ...at, on: heard.on, home: heard.home && hand.x === undefined && hand.y === undefined }));
        },
      };
      drawn.spot.draw();
      return (value) => {
        if (value === "home") {
          // Newer than any place still on its way.
          places.drop();
          delete hand.x;
          delete hand.y;
          return places.ask({ home: true });
        }
        const [sx, sy, ...on] = String(value).split(",").map(shareOf);
        return places.ask({ x: sx, y: sy, on });
      };
    },
  };

  const refresh = () => invoke("meter_spot").then(hear, (err) => log.warnRepeat("meter_spot", "the meter's place could not be read", err));
  subscribe(hear);
  // The screen may have changed while the window was behind.
  win.addEventListener("focus", refresh);
  const look = () => {
    draw();
    wake();
  };
  return { size, spot, refresh, look };
}
