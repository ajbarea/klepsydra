// The engines the boards come from (src-tauri/fleet/src/pour.rs, escape.rs): asked through the app, or on the phone wall by GET,
// which changes nothing on the PC.
import { inTauri } from "../feed.js";

async function get(path) {
  const res = await fetch(path, { signal: AbortSignal.timeout(10_000) });
  if (!res.ok) throw new Error(`${path}: ${res.status}`);
  return res.json();
}

/** Board `number` of `size` ("small", "middle", "large", or "lesson" from 0): `{ jars, length }`, `length` the fewest pours; null past the last lesson. */
export const pourBoard = (size, number) => (inTauri ? window.__TAURI__.core.invoke("pour_board", { size, number }) : get(`/pour/${size}/${number}`));

/** Board `number` of Escape, as for Pour: `{ side, streams, marked, first, chain }`, each stream's squares head first; `first` how many must go before the marked one. */
export const escapeBoard = (size, number) => (inTauri ? window.__TAURI__.core.invoke("escape_board", { size, number }) : get(`/escape/${size}/${number}`));

/** A shortest way to solve `jars`, [[from, to]]; null when there is none. */
export const pourAnswer = (jars) => {
  const asked = jars.map((j) => j.join("")).join("-");
  return inTauri ? window.__TAURI__.core.invoke("pour_answer", { jars: asked }) : get(`/pour/answer/${asked}`);
};
