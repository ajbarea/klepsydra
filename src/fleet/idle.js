// A character's idle loop on its card (#388). The loop plays only while its
// card shows on screen, the window is shown, the reader allows motion and the
// card is not resting (dim); otherwise it holds its first frame, the poster.
// play() is called here, never by an `autoplay` attribute, so reduced motion
// never starts one (web.dev, "Lazy loading video").

/** Whether a loop may play: on screen, the page shown, motion allowed, its card awake. */
export const mayPlay = ({ onScreen, hidden, reduced, resting }) => Boolean(onScreen && !hidden && !reduced && !resting);

/**
 * A muted, looping video with no controls or picture-in-picture, which never
 * loads before it is played: a copy the wall measures (wall.js
 * comfortableFits) fetches and decodes nothing.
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

/**
 * Point `v` at `loop` (model.js idleLoop): its poster always, its source only
 * when `sources`: an engine that may not draw VP9's alpha (WebKit: Safari,
 * WebKitGTK) shows the poster. A display at
 * `dpr` 1.25 or less gets the 1x copy: Chromium decodes VP9's alpha in
 * software, so a quarter of the pixels is a quarter of that work.
 * Unchanged, it is left alone: a repaint must not restart the loop.
 */
export function setLoop(v, loop, sources, dpr = globalThis.devicePixelRatio ?? 1) {
  const src = dpr > 1.25 ? loop.webm : loop.webm1x;
  const key = `${loop.poster}|${sources ? src : ""}`;
  if (v.dataset.key === key) return;
  v.dataset.key = key;
  v.poster = loop.poster;
  const doc = v.ownerDocument;
  v.replaceChildren(
    ...(sources
      ? [Object.assign(doc.createElement("source"), { src, type: 'video/webm; codecs="vp9"' })]
      : []),
  );
  v.load(); // new sources: back to the poster, nothing fetched until play()
}

/**
 * Plays and pauses every watched loop as its card, the page and the reader's
 * motion setting change. `watch` a loop after each repaint of its card (a
 * card that turns dim rests); `prune` drops loops whose cards have left the
 * page. `failed(error, video)` hears of a loop that could not start.
 * `covered()` says whether other windows cover the wall (rest.js), which
 * rests every loop as a hidden page does; its change fires "restchange".
 */
export function idleLoops(doc = document, reduce = matchMedia("(prefers-reduced-motion: reduce)"), failed = () => {}, covered = () => false) {
  const watched = new Set();
  const onScreen = new WeakSet();
  const heard = new WeakSet();
  // A loop that cannot play is said once and tried no more until its sources change (setLoop's key).
  const broken = (v) => v.dataset.broken !== undefined && v.dataset.broken === v.dataset.key;
  const fail = (v, err) => {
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
      mayPlay({ onScreen: onScreen.has(v), hidden: doc.hidden || covered(), reduced: reduce.matches, resting: Boolean(v.closest(".card.dim")) });
    if (play) {
      // A pause before it started rejects with AbortError: no matter. Any other rejection is a failure.
      if (v.paused && v.querySelector("source") && !broken(v)) v.play().catch((e) => e?.name === "AbortError" || fail(v, e));
      return;
    }
    if (!v.paused) v.pause();
    // Still, it shows the first frame, which is the poster: a rest, never a frozen blink.
    if (v.currentTime !== 0 && v.readyState > 0) v.currentTime = 0;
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
  doc.addEventListener("visibilitychange", all);
  doc.addEventListener("restchange", all);
  reduce.addEventListener("change", all);
  return {
    watch(v) {
      if (!heard.has(v)) {
        heard.add(v);
        v.addEventListener("error", sourceFailed, true);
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
}
