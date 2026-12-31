// The sounds of the hidden box (#1000), made here and not recorded: clay, water and a soft chord. Off until switched on;
// nothing is made before that, and the browser's audio rests again when the box shuts.

const CHORD = [293.66, 369.99, 440, 587.33]; // D major
const LOUD = 0.16;

export function createSound() {
  let audio = null;
  let on = false;
  let noise = null;

  const ready = () => {
    if (!on) return null;
    audio ??= new AudioContext();
    if (audio.state === "suspended") audio.resume();
    return audio;
  };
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
      on = v;
    },
    /** A jar is lifted or put down: a tap on clay. */
    clay(high = 1) {
      if (!ready()) return;
      const at = audio.currentTime;
      tone(420 * high, at, 0.7, 0.002, 0.07, "triangle");
      tone(1130 * high, at, 0.25, 0.002, 0.04);
    },
    /** `n` units run: noise through a filter that rises as the jar fills. */
    water(n) {
      if (!ready()) return;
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
    },
    /** A jar is full: one note, a step higher for each. */
    full(nth) {
      if (ready()) tone(CHORD[nth % CHORD.length], audio.currentTime + 0.35, 0.8, 0.02, 0.9);
    },
    solved() {
      if (ready()) CHORD.forEach((f, i) => tone(f, audio.currentTime + 0.5 + i * 0.09, 0.8, 0.04, 2.4));
    },
    rest() {
      audio?.suspend();
    },
  };
}
