// Playing a session's spoken replies (keryx's reply clips, keryx
// docs/reply-clips.md): the latest from its card, and in the app any that
// keryx kept from the conversation. One plays at a time, on this device: the
// app reads it through reply_clip or kept_reply and plays an object URL; the phone plays
// its server's /audio/<id> directly, its source set and play() called in the
// press itself, since Safari allows play() only there (WebKit bug 259925).

/**
 * A command's answer as sound, `{ bytes, type }`, or null when it is neither WAV nor Ogg. Through Tauri's
 * custom-protocol IPC it arrives as an ArrayBuffer; through its postMessage
 * fallback, as an array of numbers, which a Blob would turn into text.
 */
export function soundOf(answer) {
  let bytes = null;
  if (answer instanceof ArrayBuffer) bytes = new Uint8Array(answer);
  else if (ArrayBuffer.isView(answer)) bytes = new Uint8Array(answer.buffer, answer.byteOffset, answer.byteLength);
  else if (Array.isArray(answer) && answer.every((b) => Number.isInteger(b) && b >= 0 && b < 256)) bytes = Uint8Array.from(answer);
  const tag = (from) => (bytes ? String.fromCharCode(...bytes.subarray(from, from + 4)) : "");
  if (tag(0) === "OggS") return { bytes, type: "audio/ogg" };
  return tag(0) === "RIFF" && tag(8) === "WAVE" ? { bytes, type: "audio/wav" } : null;
}

/** The phone server's address for session `id`'s clip, `at` (its reply_at) keeping a newer clip from an older copy. */
export const clipUrl = (id, at) => `/audio/${encodeURIComponent(id)}?at=${encodeURIComponent(String(at))}`;

/**
 * A player for `audio` (an HTMLAudioElement). `app`: read clips with
 * `reply_clip` and `kept_reply` through `invoke`; else play them from `clipUrl`. `onChange(id)`
 * runs whenever `id` starts or stops playing, so its card can repaint.
 */
export function createReplayer({ audio, app, invoke, onChange, objectUrl = URL.createObjectURL, revoke = URL.revokeObjectURL }) {
  let current = null; // { id, key, url }; `key` is null for the card's own clip

  function finish() {
    if (!current) return;
    const was = current;
    current = null;
    audio.pause();
    audio.removeAttribute("src");
    if (was.url) revoke(was.url);
    onChange(was.id);
  }
  audio.addEventListener("ended", finish);
  // A clip that fails once playing; before that, play()'s rejection says why.
  // An error from a source already replaced is not this one's.
  audio.addEventListener("error", () => {
    if (current?.started && audio.src === current.src) finish();
  });

  const playing = (id, key = null) => current?.id === id && current.key === key;

  /**
   * Play `id`'s clip of time `at`, or stop it when it is the one playing: a newer reply leaves it to its end. Given `kept`,
   * the kept reply `kept.mark` instead, as the message `kept.key`: two messages can share a mark. Resolves to a note, or null.
   */
  async function toggle(id, at, kept = null) {
    if (playing(id, kept?.key)) {
      finish();
      return null;
    }
    finish();
    const mine = { id, key: kept?.key ?? null, url: null, src: null, started: false };
    current = mine;
    onChange(id);
    try {
      if (app) {
        const sound = soundOf(await (kept ? invoke("kept_reply", { id, mark: kept.mark }) : invoke("reply_clip", { id, at })));
        if (current !== mine) return null; // another press came first
        if (!sound) throw new Error("the clip is not a sound file.");
        mine.url = objectUrl(new Blob([sound.bytes], { type: sound.type }));
        audio.src = mine.url;
      } else {
        // No await before play(): it must run inside the press.
        audio.src = clipUrl(id, at);
      }
      mine.src = audio.src;
      await audio.play();
      mine.started = true;
      return null;
    } catch (err) {
      if (current !== mine) return null;
      finish();
      return `Could not play the reply: ${err?.message ?? err}`;
    }
  }

  return {
    toggle,
    playing,
    /** Stop a card's clip when the card is gone from `ids`. */
    keep(ids) {
      if (current?.key === null && !ids.has(current.id)) finish();
    },
    /** Stop a kept reply: the conversation that holds its Stop button shuts. */
    shut() {
      if (current && current.key !== null) finish();
    },
  };
}
