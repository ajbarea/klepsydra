// The sounds of the hidden box (#1000), made here and not recorded: clay and water (samples.js), and chimes that climb as the
// jars fill. Off until switched on; nothing is made before that, and the browser's audio is let go when the box shuts.
// They go wherever the system sends sound (#1319). A speaker may come or go at any time: the game neither stops nor asks, the
// next sound plays on what is there then, and one that had nowhere to go is not played later.
import { createLog } from "../../log.js";
import { CAP } from "./rules.js";
import { clay, drum, krotala, organ, pour, song } from "./samples.js";

/** The chimes, D major from deep to the top: a board with n jars to fill takes the last n, so its last jar always lands on the top note (#1316). */
const CLIMB = [110, 146.83, 185, 220, 293.66, 369.99, 440, 587.33];
const FINISH = 4; // notes at the end of a board, at least: a first board has one, two or three jars to fill, and its finish is the whole chord all the same
const CHIME = 0.128; // how high a chime goes, of 1; the others are set under it, by what was measured (scripts/test_games_browser.py loudness)
/** What is made of samples, by name: how, at how many a second, and how high it goes. Pours are "units what-the-jar-held". */
const MADE = Object.fromEntries([
  ...Object.entries({ lift: 0.06, down: 0.1, bump: 0.1 }).map(([kind, peak]) => [kind, { peak, rate: 48000, take: () => clay({ kind, rate: 48000 }) }]),
  // A pour has next to nothing over 12,000 Hz: made at 24,000 a second it is half the work.
  ...Array.from({ length: CAP }, (_, from) => Array.from({ length: CAP - from }, (_, i) => [`${i + 1} ${from}`, { peak: 0.1, rate: 24000, take: () => pour({ n: i + 1, from, cap: CAP, rate: 24000 }) }])).flat(),
  // The beats at the end of a board (#1314): under the chimes, which have the tune.
  ["krotala", { peak: 0.07, rate: 48000, take: () => krotala() }],
  ["drum", { peak: 0.16, rate: 24000, take: () => drum() }],
  ["organ", { peak: 0.06, rate: 24000, take: () => organ() }],
  // The finish of a month has the first line of the song, that of a year all of it (#1313).
  ["line", { peak: 0.1, rate: 24000, rare: true, take: () => song({ lines: 1 }) }],
  ["song", { peak: 0.1, rate: 24000, rare: true, take: () => song() }],
]);
/** What is made ahead, whoever plays: not what is heard once a month. */
const KINDS = Object.keys(MADE).filter((k) => !MADE[k].rare);
/** Once the page has nothing to do; WebKit cannot say when that is. */
const idle = (f) => (globalThis.requestIdleCallback ?? ((g) => setTimeout(g, 200)))(f);
/** Once what has just changed is on the screen: a timer alone may come before the frame. */
const shown = (f) => (globalThis.requestAnimationFrame ?? ((g) => g()))(() => setTimeout(f, 0));
const LATE = 0.5; // s: a sound that could not begin by then is left out
/** A context that does not run this many ms after a sound was asked of it will not. */
export const SOON = 400;
/** One speaker that comes is told of several times: the last telling counts. */
export const SETTLE = 500;
/** Longer than this for the list of outputs, and the sound goes ahead without it. */
export const LOOK = 150;
/** While the box is open and its sound has no way out, one is looked for this often. */
export const BEAT = 2000;
/** An output that fails does so a second after it was taken: one that lasts this much longer than `SOON` is there. */
export const HOLDS = 1500;

/**
 * `listed`: the browser says whether there is an output at all. Chromium does, without a permission; WebKit, the app's on Linux, and a phone name none.
 * `changed()` hears that `lack` is another.
 *
 * Measured in Chromium on Linux, with a sound server of its own (2026-12-31): a context made while there is no output says
 * `running` and stays silent for good, and after an output was lost, the contexts made before it is back keep later ones
 * silent too. So once an output was seen, there is no context without one. The first context after an output is back may fail
 * a second after it was made, so a fresh one is ready before the next sound asks for it. No `devicechange` came there either,
 * so the list is looked at too.
 */
export function createSound({ listed = false, changed = () => {}, log = createLog("fleet/games/sound.js") } = {}) {
  let audio = null;
  let on = false;
  let awake = false; // the box is open
  const takes = new Map(); // samples made before one asks for them, one of each name: a move never waits for its sound
  let filling = false;
  let there = !listed; // an output is known to be there: no need to look before a sound
  let seen = false; // the list has shown one, so that an empty list means none
  let why = "the box opened"; // what the next context is made for
  let lack = null; // why nothing is heard: "no speaker", "did not start", or null
  let told = ""; // the last state the log was told
  let settling = 0;
  let beat = 0;
  let checking = null; // the context whose start is being watched
  let asking = null; // the question to the browser that has no answer yet
  let slow = false; // someone stopped waiting for it
  let tune = null; // what the song goes through
  let turn = 0; // counts the times the box let go of its audio: a look from before plays nothing

  const ready = () => {
    if (!on) return null;
    audio ??= make();
    if (!audio) return null;
    if (audio.state === "interrupted") return null; // the system took it, and gives it back
    if (audio.state !== "running") {
      audio.resume().catch(() => {}); // `check` sees what came of it
      watch(audio);
    }
    return audio;
  };
  function make() {
    const ctx = fresh();
    if (!ctx) return null;
    ctx.onerror = () => {
      if (audio !== ctx) return;
      log.warnRepeat("lost", "the box's sound lost its output", undefined, { event: "box_sound_lost" });
      told = "";
      forget("an error");
    };
    watch(ctx);
    navigator.mediaDevices?.addEventListener?.("devicechange", settle);
    return ctx;
  }
  function fresh() {
    try {
      return new AudioContext();
    } catch (err) { // none to be had: said as one that does not start
      tell("did not start", { state: err?.name ?? "error" });
      forget("it did not start");
      return null;
    }
  }
  function watch(ctx) {
    if (checking === ctx) return;
    checking = ctx;
    setTimeout(check, SOON, ctx);
  }
  function check(ctx) {
    if (checking === ctx) checking = null;
    if (audio !== ctx || ctx.state === "interrupted") return;
    if (ctx.state !== "running") {
      tell("did not start", { state: ctx.state });
      forget("it did not start");
    } else if (there) {
      lacks(null);
      setTimeout(() => audio === ctx && ctx.state === "running" && tell(null, { state: ctx.state, rate: ctx.sampleRate, output: "default" }), HOLDS);
    }
  }
  /** The log hears of each change once, and of no sound. */
  function tell(now, fields) {
    const line = JSON.stringify([now, fields]);
    const more = { event: "box_sound", ...fields, made: why };
    if (line !== told) {
      if (now === "did not start") log.warn("the box's sound did not start", undefined, more);
      else log.info(now ? "the box's sound has no speaker" : "the box's sound is on", more);
    }
    told = line;
    lacks(now);
  }
  function lacks(now) {
    if (now === lack) return;
    lack = now;
    changed();
  }
  /** Let go of the audio: the next sound looks where it can go and makes its own. */
  function forget(reason) {
    clearTimeout(settling);
    navigator.mediaDevices?.removeEventListener?.("devicechange", settle);
    audio?.close().catch(() => {});
    audio = tune = null;
    there = !listed;
    why = reason;
    again();
  }
  function again() {
    clearTimeout(beat);
    if (on && awake && listed) beat = setTimeout(prepare, BEAT);
  }
  /** Have a context ready for the next sound, if there is an output; if not, look again in a while. */
  async function prepare() {
    clearTimeout(beat);
    if (!on || !awake || !listed) return;
    const mine = turn;
    if (!there) await find();
    if (mine !== turn || !on) return;
    if (there) ready();
  }
  function settle() {
    clearTimeout(settling);
    settling = setTimeout(() => {
      if (audio?.state === "interrupted") audio.addEventListener("statechange", settle, { once: true });
      else {
        told = "";
        forget("the outputs changed");
      }
    }, SETTLE);
  }
  /** Is there an output? Null when the list cannot say. One question at a time, whoever asks; names and numbers are neither given nor asked for. */
  const ask = () => (asking ??= (async () => (await navigator.mediaDevices?.enumerateDevices())?.some((d) => d.kind === "audiooutput") ?? null)()
    .catch(() => null)
    .then((said) => {
      asking = null;
      if (slow && on && awake) late(said);
      slow = false;
      return said;
    }));
  /** The same, or "late" when it takes too long: the sound goes on, and `late` hears what it says then. */
  const look = () => {
    const mine = ask();
    return Promise.race([mine, new Promise((ok) => setTimeout(() => {
      if (asking === mine) slow = true;
      ok("late");
    }, LOOK))]);
  };
  function late(said) {
    if (said === false) none();
    else if (said && lack === "no speaker") {
      came();
      ready();
    } else if (said) seen = true; // what plays may play on
  }
  /** There is an output. A context made while there was none is deaf. */
  function came() {
    if (audio || lack === "no speaker") forget("a speaker came");
    return (there = seen = true);
  }
  /** There is none: let go of a context that lost it, and look again in a while. False when that is sure. */
  function none() {
    there = false;
    if (audio && seen) forget("no speaker");
    tell("no speaker");
    again();
    return !seen;
  }
  /** Look for an output, and let go of a context that cannot reach it. False when there is none for sure. */
  async function find() {
    const mine = turn;
    const found = await look();
    if (!on || mine !== turn) return false;
    if (found === false) return none();
    if (there) return true;
    return found === true ? came() : (there = true); // not known: as if there were one, and no more looking
  }
  /** Play `sound` now, or not at all. */
  async function play(sound) {
    if (!on) return;
    if (!there && !(await find())) return;
    if (ready()) sound();
  }
  /** One pitch that rises to `peak` in `rise` s and is gone after `long` s, from `at`. */
  function tone(freq, at, peak, rise, long) {
    const gain = audio.createGain();
    gain.gain.setValueAtTime(0, at);
    gain.gain.linearRampToValueAtTime(peak, at + rise);
    gain.gain.exponentialRampToValueAtTime(0.0001, at + long);
    gain.connect(audio.destination);
    const osc = audio.createOscillator();
    osc.frequency.setValueAtTime(freq, at);
    osc.connect(gain);
    osc.start(at);
    osc.stop(at + long + 0.05);
  }
  /** A chime. One under the four of a small board has a little of its octave, more the deeper it is: a small speaker carries that. */
  function note(freq, at, rise, long) {
    tone(freq, at, CHIME, rise, long);
    if (freq < 290) tone(2 * freq, at, CHIME * 0.45 * Math.min(1, (330 - freq) / 220), rise, long * 0.7);
  }
  /** Play a take of `name`, `wait` s from now. Each is heard once; one that is not ready is made after the move is on the screen. */
  function sampled(name, wait) {
    const [ctx, at] = [audio, audio.currentTime + wait];
    const take = takes.get(name);
    takes.delete(name);
    if (take) start(name, take, at);
    else shown(() => audio === ctx && ctx.currentTime < at + LATE && start(name, MADE[name].take(), Math.max(at, ctx.currentTime)));
  }
  function start(name, samples, at) {
    const buffer = audio.createBuffer(1, samples.length, MADE[name].rate);
    buffer.getChannelData(0).set(samples);
    const src = audio.createBufferSource();
    src.buffer = buffer;
    const gain = audio.createGain();
    gain.gain.value = MADE[name].peak;
    src.connect(gain).connect(audio.destination);
    src.start(at);
    if (MADE[name].rare) tune = gain;
    fill();
  }
  /** Have one take of each ready, made one at a time. Begun by the first sound that is heard. */
  function fill() {
    if (filling || KINDS.every((k) => takes.has(k))) return;
    filling = true;
    const ctx = audio;
    idle(() => {
      filling = false;
      if (audio !== ctx) return; // switched off, shut, or another speaker: the next sound begins it again
      const name = KINDS.find((k) => !takes.has(k));
      if (!name) return;
      takes.set(name, MADE[name].take());
      fill();
    });
  }

  return {
    set on(v) {
      if (v === on) return;
      on = v;
      turn += 1;
      takes.clear();
      forget("switched on");
      prepare();
    },
    /** Why nothing is heard, though it is on: "no speaker", "did not start", or null. */
    get lack() {
      return lack;
    },
    /** A jar is lifted ("lift") or put down ("down"), or something is stopped ("bump"), `wait` s from now. */
    clay: (kind, wait = 0) => play(() => sampled(kind, wait)),
    /** `n` units run into what holds `from` of `CAP`. */
    water: (n, from = 0) => play(() => sampled(`${Math.min(CAP - from, Math.max(1, Math.round(n)))} ${from}`, 0.18)),
    /** `full` of the `all` jars there are to fill are full: one note, a step higher for each. */
    full: (full, all) => play(() => note(CLIMB[Math.max(0, CLIMB.length - all + full - 1)], audio.currentTime + 0.35, 0.02, 0.9)),
    /** The end of a board: every note of its climb, and never fewer than `FINISH`. */
    solved: (all) => play(() => CLIMB.slice(-Math.max(FINISH, all)).forEach((f, i) => note(f, audio.currentTime + 0.5 + i * 0.09, 0.04, 2.4))),
    /** A beat of the show at the end: "krotala", "drum", or "organ", which is for an Olympian and a month; and the song of a month ("line") or a year ("song"). */
    beat: (name) => play(() => sampled(name, 0)),
    /** Have `name` made before it is asked for: a song takes longer than what is made in between. */
    ready(name) {
      const mine = turn;
      if (on) idle(() => mine === turn && !takes.has(name) && takes.set(name, MADE[name].take()));
    },
    /** The song ends here. */
    hush() {
      if (!tune || !audio) return;
      tune.gain.setValueAtTime(tune.gain.value, audio.currentTime);
      tune.gain.linearRampToValueAtTime(0, audio.currentTime + 0.35);
      tune = null;
    },
    /** The box is open. */
    wake() {
      awake = true;
      prepare();
    },
    /** The box is shut. */
    rest() {
      awake = false;
      turn += 1;
      takes.clear();
      forget("the box opened");
    },
  };
}
