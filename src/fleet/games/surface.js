// How the liquid in a jar is seen and how it moves (#1368, #1369), free of the DOM. A jar is round and is seen a little
// from above, so a level surface is a thin oval. Lengths are shares of the jar's height, as in amphora.js.
import { CAVITY } from "./amphora.js";
import { LIQUIDS } from "./liquids.js";

const mix = (a, b, t) => a + (b - a) * t;

/** How far from above: a circle around the jar is drawn this much as high as it is wide. Thin enough that one unit still shows its whole symbol. */
export const SEEN = 0.13;
/** What a lift gives the surface, and a put-down, a touch less. */
export const LIFT = 6.5;
export const DOWN = 5;
/** How far the walls are from the middle, for the two ways a surface moves. */
const WALL = 0.22;

const STEPS = 180;
const SIDE = CAVITY.slice(0, CAVITY.length / 2);
/** The cavity's half width at STEPS + 1 heights between its foot and its lip. */
const HALF = Array.from({ length: STEPS + 1 }, (_, i) => {
  const v = mix(SIDE[0][1], SIDE.at(-1)[1], i / STEPS);
  const k = Math.max(1, SIDE.findIndex((p) => p[1] >= v));
  const [[w0, v0], [w1, v1]] = [SIDE[k - 1], SIDE[k]];
  return mix(w0, w1, Math.min(1, (v - v0) / (v1 - v0)));
});
/** The cavity's half width at the height `v`; 0 under its foot and over its lip. */
export function half(v) {
  const at = ((v - SIDE[0][1]) / (SIDE.at(-1)[1] - SIDE[0][1])) * STEPS;
  if (at < 0 || at > STEPS) return 0;
  const i = Math.min(Math.floor(at), STEPS - 1);
  return mix(HALF[i], HALF[i + 1], at - i);
}
/** How far the round wall bows out towards the eye at the point `u`, `v` of the jar's middle plane, as it is drawn: half the height of the oval there. */
export const bow = (u, v) => SEEN * Math.sqrt(Math.max(0, half(v) ** 2 - u * u));

const WIDEST = Math.max(...HALF);
/** How much higher than its level the middle of an oval `wide` from its middle to its end is drawn: so its near edge, the line that is read, stands on average just at that level. */
export const face = (wide) => (Math.PI / 4) * SEEN * Math.min(wide, WIDEST);

/** How far a surface is from level at `u` from its middle, down the screen: `lean` rocks it, and `dip` sinks its middle while its rim climbs the wall. */
export const offset = ({ lean = 0, dip = 0 }, u) => (lean * 0.05 * u) / WALL + dip * 0.011 * (1 - 3 * (u / WALL) ** 2);

/** Give the surface of `layers`, bottom first, a push of `by`: along with the way it moves already, so that two quick ones never cancel out. */
export function nudge(layers, by) {
  const top = layers.at(-1);
  if (!top) return;
  const way = Math.abs(top.vel ?? 0) > 0.5 ? Math.sign(top.vel) : Math.sign(by);
  top.vel = Math.max(-9, Math.min(9, (top.vel ?? 0) + way * Math.abs(by)));
  top.fall = (top.fall ?? 0) + Math.abs(by) * 1.6;
}

/**
 * Move the surfaces of `layers` on by `dt`, each as two springs that settle. The top one feels `push`, the jar's own change of
 * speed, and `dent`, how hard a stream lands on it; each one under it follows the one above, later and less. How quick and how
 * long is the liquid's own. Returns whether anything still moves; when nothing does, every surface is level.
 */
export function flow(layers, push, dent, dt) {
  let above = null;
  let most = 0;
  for (const l of layers.toReversed()) {
    const { quick } = LIQUIDS[l.c];
    const pull = mix(80, 230, quick) * (above ? 0.55 : 1);
    const drag = mix(9, 4.2, quick);
    const to = above ? { lean: above.lean * 0.5, dip: above.dip * 0.35 } : { lean: 0, dip: dent };
    const now = { lean: l.lean ?? 0, vel: (l.vel ?? 0) - (above ? 0 : push), dip: l.dip ?? 0, fall: l.fall ?? 0 };
    now.vel += ((to.lean - now.lean) * pull - now.vel * drag) * dt;
    now.fall += ((to.dip - now.dip) * pull * 1.7 - now.fall * drag * 1.5) * dt;
    now.lean = Math.max(-1.1, Math.min(1.1, now.lean + now.vel * dt));
    now.dip = Math.max(-1.1, Math.min(1.1, now.dip + now.fall * dt));
    above = Object.assign(l, now);
    most = Math.max(most, Math.abs(now.lean) + Math.abs(now.vel) * 0.05, (Math.abs(now.dip) + Math.abs(now.fall) * 0.04) * 0.6);
  }
  if (most > 0.015) return true;
  level(layers);
  return false;
}
/** Every surface of `layers` level and at rest. */
export function level(layers) {
  for (const l of layers) Object.assign(l, { lean: 0, vel: 0, dip: 0, fall: 0 });
}
