// The shape of a jar and how high liquid stands in it, free of the DOM (#1000). Lengths are shares of the jar's height,
// from the middle of its foot, y up. A tilted jar's surface is level and every layer keeps its area.

import { CAP } from "./rules.js";

const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

// Half widths up the jar, foot to lip: the clay's outside, and the room inside.
const OUTSIDE = [[0, 0.125], [0.022, 0.13], [0.045, 0.1], [0.075, 0.085], [0.14, 0.148], [0.24, 0.2], [0.38, 0.232], [0.54, 0.24], [0.66, 0.232], [0.745, 0.2], [0.8, 0.145], [0.84, 0.098], [0.88, 0.083], [0.945, 0.083], [0.972, 0.115], [1, 0.118]];
const INSIDE = [[0.095, 0.05], [0.14, 0.12], [0.24, 0.18], [0.38, 0.213], [0.54, 0.221], [0.66, 0.213], [0.74, 0.183], [0.795, 0.13], [0.84, 0.08], [0.88, 0.066], [0.945, 0.066], [1, 0.09]];

/** A smooth outline (Catmull-Rom) through half widths `pts`, `n` steps between two of them: up the right side, down the left. */
export function outline(pts, n) {
  const at = (i) => pts[clamp(i, 0, pts.length - 1)];
  const side = [];
  for (let i = 0; i < pts.length - 1; i += 1) {
    for (let k = 0; k < n; k += 1) {
      const t = k / n;
      const along = (d) => {
        const [a, b, e, f] = [at(i - 1)[d], at(i)[d], at(i + 1)[d], at(i + 2)[d]];
        return 0.5 * (2 * b + (e - a) * t + (2 * a - 5 * b + 4 * e - f) * t * t + (3 * b - a - 3 * e + f) * t * t * t);
      };
      side.push([along(1), along(0)]);
    }
  }
  side.push([pts.at(-1)[1], pts.at(-1)[0]]);
  return [...side, ...side.map(([x, y]) => [-x, y]).reverse()];
}
export const SHAPE = outline(OUTSIDE, 5);
export const CAVITY = outline(INSIDE, 3);

/** The area of `poly` under the height `y`. */
export function under(poly, y) {
  let area = 0;
  let first = null;
  let last = null;
  const push = (p) => {
    if (last) area += last[0] * p[1] - p[0] * last[1];
    first ??= p;
    last = p;
  };
  for (let i = 0; i < poly.length; i += 1) {
    const [x0, y0] = poly[i];
    const [x1, y1] = poly[(i + 1) % poly.length];
    if (y0 <= y) push([x0, y0]);
    if (y0 <= y !== y1 <= y) push([x0 + ((x1 - x0) * (y - y0)) / (y1 - y0), y]);
  }
  return last ? Math.abs(area + last[0] * first[1] - first[0] * last[1]) / 2 : 0;
}
/** How high a full jar's liquid stands: under its shoulder. */
const BRIM = 0.765;
/** The area one unit takes. */
export const UNIT = under(CAVITY, BRIM) / CAP;

/** `poly` turned by `a`, clockwise for a > 0. */
export function turned(poly, a) {
  const [c, s] = [Math.cos(a), Math.sin(a)];
  return poly.map(([x, y]) => [x * c + y * s, y * c - x * s]);
}
function bisect(lo, hi, steps, below) {
  for (let i = 0; i < steps; i += 1) {
    const mid = (lo + hi) / 2;
    if (below(mid)) lo = mid;
    else hi = mid;
  }
  return (lo + hi) / 2;
}
/** How high the surface stands when `units` are in `poly`, a cavity turned as the jar is. */
export function level(poly, units) {
  const ys = poly.map((p) => p[1]);
  const low = Math.min(...ys);
  return units <= 0 ? low : bisect(low, Math.max(...ys), 18, (y) => under(poly, y) < units * UNIT);
}
/** One function's results kept by a number rounded to 1/`grain`. */
function keep(grain, make) {
  const kept = new Map();
  return (v) => {
    const k = Math.round(v * grain);
    if (!kept.has(k)) kept.set(k, make(k / grain));
    return kept.get(k);
  };
}
/** The same in a jar that stands: every frame asks it of every jar. */
export const standing = keep(200, (units) => level(CAVITY, units));

/** The corner of the lip a jar pours over. */
export const LIP = [INSIDE.at(-1)[1], 1];
const lipAt = (a) => LIP[1] * Math.cos(a) - LIP[0] * Math.sin(a);
/** The angle at which `units` just reach the lip: at less they stay in, at more they run out. */
export const tipFor = keep(40, (units) => bisect(0, 2.2, 16, (a) => level(turned(CAVITY, a), Math.max(units, 0.02)) < lipAt(a)));
/**
 * Where a jar stands that leans by `lean` over the one whose foot is at `at`, both `high` px: its foot, so that its lip is a
 * little above the other's `mouth`. `side`: 1 when it comes from the left.
 */
export function over(at, high, side, lean) {
  const mouth = { x: at.x - side * high * 0.03, y: at.y - high * 1.06 };
  const lip = [LIP[0] * Math.cos(lean) + LIP[1] * Math.sin(lean), LIP[1] * Math.cos(lean) - LIP[0] * Math.sin(lean)];
  return { mouth, x: mouth.x - lip[0] * side * high, y: mouth.y + lip[1] * high };
}
