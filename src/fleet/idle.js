// A character's idle loop on its card. The loop plays only while its
// card shows on screen, the window is shown, the reader allows motion and the
// card is not resting (dim); otherwise it holds its first frame, the poster.
// play() is called here, never by an `autoplay` attribute, so reduced motion
// never starts one (web.dev, "Lazy loading video").

import { resting } from "./rest.js";

/** Whether a loop may play: on screen, the page shown, motion allowed, its card awake. */
export const mayPlay = ({ onScreen, hidden, reduced, resting }) => Boolean(onScreen && !hidden && !reduced && !resting);

/**
 * Whether the characters stand still: when the system asks for reduced motion
 * (`reduce`, a media query), or their setting is off. Shaped like that query,
 * `matches` and a "change" event, so what listens to one listens to both.
 * `on` is the setting: null until it is known, and still until then, so a wall
 * whose setting is off never starts a loop only to stop it.
 */
export function stillness(on = null, reduce = matchMedia("(prefers-reduced-motion: reduce)")) {
  const still = new EventTarget();
  const now = () => reduce.matches || on !== true;
  let was = now();
  const look = () => {
    if (now() === was) return;
    was = !was;
    still.dispatchEvent(new Event("change"));
  };
  reduce.addEventListener("change", look);
  Object.defineProperties(still, { matches: { get: now }, on: { get: () => on } });
  still.set = (value) => {
    on = value;
    look();
  };
  return still;
}

/**
 * A muted, looping video with no controls or picture-in-picture, which never
 * loads before it is played: a copy the wall measures (wall.js
 * wallProbe) fetches and decodes nothing.
 */
export function loopVideo(doc = document) {
  const v = doc.createElement("video");
  v.className = "loop";
  v.muted = true;
  v.defaultMuted = true; // the attribute, which the autoplay policy reads
  v.loop = true;
  v.playsInline = true;
  v.preload = "none";
  v.disablePictureInPicture = true;
  v.disableRemotePlayback = true;
  v.setAttribute("aria-hidden", "true");
  return v;
}

/** The 1x copy's height in pixels (scripts/idle/character.py H1), which the slot test checks: the tall stand's css height (wall.css) fits within its stretch. */
export const LOOP_1X_HEIGHT = 292;
/** How far the 1x copy may be drawn past its size before the 2x plays: a 125% display keeps it. */
export const LOOP_1X_STRETCH = 1.25;

/**
 * Which copy of a cut-out loop this browser draws see-through: "vp9" in Chromium (the app, and a
 * phone in Chrome); "hevc" in WebKit on Apple's systems, so every browser on an iPhone, which draws
 * HEVC's alpha since iOS 13 and no VP9 alpha; null anywhere else (WebKitGTK, Firefox), whose
 * characters stand still.
 */
export function loopKind({ userAgentData, vendor = "", platform = "" } = navigator) {
  if (userAgentData) return "vp9";
  return vendor.startsWith("Apple") && /^(iPhone|iPad|iPod|Mac)/.test(platform) ? "hevc" : null;
}

/**
 * Point `v` at `loop` (model.js idleLoop): its poster always, its source by
 * `kind` (loopKind), none when null. HEVC has one copy, which Apple's chips
 * decode in hardware. A VP9 loop drawn `px` device pixels tall, up to
 * the 1x copy's height times LOOP_1X_STRETCH, gets the 1x copy: Chromium
 * decodes VP9's alpha in software, so a quarter of the pixels is a quarter of
 * that work. An unknown size (0) gets it too. Unchanged, it is left alone: a
 * repaint must not restart the loop.
 */
export function setLoop(v, loop, kind, px = 0) {
  const hevc = kind === "hevc";
  const src = hevc ? loop.hevc : px > LOOP_1X_HEIGHT * LOOP_1X_STRETCH ? loop.webm : loop.webm1x;
  const key = `${loop.poster}|${kind ? src : ""}`;
  if (v.dataset.key === key) return;
  v.dataset.key = key;
  v.poster = loop.poster;
  const doc = v.ownerDocument;
  v.replaceChildren(
    ...(kind
      ? [Object.assign(doc.createElement("source"), { src, type: hevc ? 'video/mp4; codecs="hvc1"' : 'video/webm; codecs="vp9"' })]
      : []),
  );
  v.load(); // new sources: back to the poster, nothing fetched until play()
}

/**
 * Play muted loop `v` when `play`, else rest it on its first frame, its
 * poster: a rest, never a frozen blink. A play() cut short by a pause rejects
 * with AbortError, which is no matter; any other rejection goes to `failed`.
 * The one place a loop is played.
 */
export function playOrRest(v, play, failed) {
  if (play) {
    if (v.paused && v.querySelector("source")) v.play().catch((e) => e?.name === "AbortError" || failed(e));
    return;
  }
  if (!v.paused) v.pause();
  if (v.currentTime !== 0 && v.readyState > 0) v.currentTime = 0;
}

/**
 * Point the portrait's video `v` at a character's whole-figure loop (model.js
 * idleLoop's `full`): its poster, the loop's first frame and the still that
 * reduced motion keeps, at once; its sources only when `play` is true, so a
 * portrait that never moves fetches no video (Chromium may load a video
 * whatever its preload says). Opaque, so every engine plays one source: VP9
 * first, H.264 for Safari. Unchanged, it is left alone.
 */
export function setFullLoop(v, full, play) {
  const key = `${full.webm}|${play ? "src" : ""}`;
  // Sources once attached stay: a rest later is the controller's to keep.
  if (v.dataset.key === key || (!play && v.dataset.key === `${full.webm}|src`)) return;
  v.dataset.key = key;
  v.poster = full.poster;
  const doc = v.ownerDocument;
  v.replaceChildren(
    ...(play
      ? [
          Object.assign(doc.createElement("source"), { src: full.webm, type: 'video/webm; codecs="vp9"' }),
          Object.assign(doc.createElement("source"), { src: full.mp4, type: "video/mp4" }),
        ]
      : []),
  );
  v.load();
}

/**
 * Plays and pauses every watched loop as its card, the page and the reader's
 * motion setting (`reduce`: a media query, or stillness()) change. `watch` a loop after each repaint of its card (a
 * card that turns dim rests); `prune` drops loops whose cards have left the
 * page. `failed(error, video)` hears of a loop that could not start.
 * A wall covered by other windows (rest.js) rests every loop as a hidden
 * page does; its change fires "restchange".
 */
export function idleLoops(doc = document, reduce = matchMedia("(prefers-reduced-motion: reduce)"), failed = () => {}) {
  const watched = new Set();
  const onScreen = new WeakSet();
  const heard = new WeakSet();
  const played = new WeakSet(); // has played, and was not refused since
  // A loop that cannot play is said once and tried no more until its sources change (setLoop's key).
  const broken = (v) => v.dataset.broken !== undefined && v.dataset.broken === v.dataset.key;
  const refused = (v) => v.dataset.refused !== undefined && v.dataset.refused === v.dataset.key;
  const fail = (v, err) => {
    // Refused, not broken: an iPhone in Low Power Mode starts no video, but for a moment after a tap. The still stays, and it is said once.
    if (err?.name === "NotAllowedError") {
      if (!refused(v)) failed(err, v);
      v.dataset.refused = v.dataset.key;
      played.delete(v);
      return;
    }
    v.dataset.broken = v.dataset.key;
    v.pause();
    failed(err, v);
  };
  // When every <source> fails (a missing file, no codec) play() neither starts nor rejects:
  // the last source's error event, which does not bubble, is the only word of it. A frame that
  // will not decode mid-play fires on the video itself.
  const sourceFailed = (e) => {
    const v = e.currentTarget;
    if (e.target === v) fail(v, new Error(`the loop stopped: ${v.error?.message || `media error ${v.error?.code ?? "unknown"}`}`));
    else if (e.target === v.lastElementChild) fail(v, new Error(`no playable source: ${[...v.querySelectorAll("source")].map((s) => s.src.split("/").pop()).join(", ")}`));
  };
  const update = (v) => {
    const play =
      v.isConnected &&
      mayPlay({ onScreen: onScreen.has(v), hidden: resting(doc), reduced: reduce.matches, resting: Boolean(v.closest(".card.dim")) });
    if (play && broken(v)) return; // said once; left as it stopped
    playOrRest(v, play, (e) => fail(v, e));
  };
  const seen = new IntersectionObserver((entries) => {
    for (const e of entries) {
      if (e.isIntersecting) onScreen.add(e.target);
      else onScreen.delete(e.target);
      update(e.target);
    }
  });
  const all = () => {
    for (const v of watched) update(v);
  };
  // WebKit settles that refusal as it makes the element, until a tap plays it (its initializeMediaSession).
  // So back on the page, once one card's loop was refused, each that has not played gets a new element: one further
  // down was made under the same rule and never asked, though it may have loaded. The portrait opens by a tap, which is leave enough.
  const renew = (v) => {
    const next = Object.assign(loopVideo(v.ownerDocument), { poster: v.poster });
    Object.assign(next.dataset, v.dataset);
    next.append(...v.children);
    v.replaceWith(next);
    loops.drop(v);
    loops.watch(next);
  };
  doc.addEventListener("visibilitychange", () => {
    const cards = doc.hidden ? [] : [...watched].filter((v) => v.className === "loop");
    if (cards.some(refused)) for (const v of cards) if (!played.has(v)) renew(v);
    all();
  });
  doc.addEventListener("restchange", all);
  reduce.addEventListener("change", all);
  const loops = {
    watch(v) {
      if (!heard.has(v)) {
        heard.add(v);
        v.addEventListener("error", sourceFailed, true);
        v.addEventListener("playing", () => {
          played.add(v); // it may, so it is kept
          delete v.dataset.refused;
        });
      }
      watched.add(v);
      seen.observe(v); // a no-op for one already observed
      update(v);
    },
    drop(v) {
      if (!watched.delete(v)) return;
      seen.unobserve(v);
      onScreen.delete(v);
      v.pause();
    },
    prune() {
      for (const v of watched) if (!v.isConnected) this.drop(v);
    },
    get size() {
      return watched.size;
    },
  };
  return loops;
}
