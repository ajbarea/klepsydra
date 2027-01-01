// The sounds of the hidden box (#1000), made here and not recorded: clay, water and a soft chord. Off until switched on;
// nothing is made before that, and the browser's audio is let go when the box shuts.
// They go wherever the system sends sound (#1319). A speaker may come or go at any time: the game neither stops nor asks, the
// next sound plays on what is there then, and one that had nowhere to go is not played later.
import { createLog } from "../../log.js";

const CHORD = [293.66, 369.99, 440, 587.33]; // D major
const LOUD = 0.16;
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
  let noise = null;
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
    audio = null;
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
  /** A gain that rises to `peak` in `rise` s and is gone after `long` s, from `at`. */
  function swell(at, peak, rise, long) {
    const gain = audio.createGain();
    gain.gain.setValueAtTime(0, at);
    gain.gain.linearRampToValueAtTime(peak * LOUD, at + rise);
    gain.gain.exponentialRampToValueAtTime(0.0001, at + long);
    gain.connect(audio.destination);
    return gain;
  }
  function tone(freq, at, peak, rise, long, type = "sine") {
    const osc = audio.createOscillator();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, at);
    osc.connect(swell(at, peak, rise, long));
    osc.start(at);
    osc.stop(at + long + 0.05);
    return osc;
  }

  return {
    set on(v) {
      if (v === on) return;
      on = v;
      turn += 1;
      forget("switched on");
      prepare();
    },
    /** Why nothing is heard, though it is on: "no speaker", "did not start", or null. */
    get lack() {
      return lack;
    },
    /** A jar is lifted or put down: a tap on clay. */
    clay: (high = 1) => play(() => {
      const at = audio.currentTime;
      tone(420 * high, at, 0.7, 0.002, 0.07, "triangle");
      tone(1130 * high, at, 0.25, 0.002, 0.04);
    }),
    /** `n` units run: noise through a filter that rises as the jar fills. */
    water: (n) => play(() => {
      const at = audio.currentTime + 0.18;
      const long = 0.2 + 0.13 * n;
      if (!noise) {
        noise = audio.createBuffer(1, audio.sampleRate, audio.sampleRate);
        const data = noise.getChannelData(0);
        for (let i = 0; i < data.length; i += 1) data[i] = Math.random() * 2 - 1;
      }
      const src = audio.createBufferSource();
      src.buffer = noise;
      src.loop = true;
      const band = audio.createBiquadFilter();
      band.type = "bandpass";
      band.Q.value = 5;
      band.frequency.setValueAtTime(480, at);
      band.frequency.linearRampToValueAtTime(1150, at + long);
      src.connect(band).connect(swell(at, 2.2, 0.05, long));
      src.start(at);
      src.stop(at + long + 0.05);
    }),
    /** A jar is full: one note, a step higher for each. */
    full: (nth) => play(() => tone(CHORD[nth % CHORD.length], audio.currentTime + 0.35, 0.8, 0.02, 0.9)),
    solved: () => play(() => CHORD.forEach((f, i) => tone(f, audio.currentTime + 0.5 + i * 0.09, 0.8, 0.04, 2.4))),
    /** The box is open. */
    wake() {
      awake = true;
      prepare();
    },
    /** The box is shut. */
    rest() {
      awake = false;
      turn += 1;
      forget("the box opened");
    },
  };
}
