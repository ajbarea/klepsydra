// The twelve vessels of a year (#1313), one for each month: their names, what each was for, their shapes, and the picture of
// one filled as far as its month is solved. Names, forms and uses are from The Metropolitan Museum of Art, Shapes of Greek
// Vases, 1922 (https://www.gutenberg.org/ebooks/59946). Lengths are shares of a vessel's height, from the middle of its foot, y up.

import { outline } from "./amphora.js";
import { clay } from "./clay.js";
import { LIQUIDS } from "./liquids.js";
import { leaf as laurel } from "./medals.js";

const [WINE, OIL, HONEY, SEA, NECTAR, MILK, AMBROSIA, DEW] = LIQUIDS.keys();

/**
 * By month. `out` and `in`: half widths up the clay and up the room in it, foot to lip. `stand`: what it stands on. `handles`: each
 * a curve, its start and then three points a stretch, drawn on both sides, or on the right alone with `one`. `bands`: what is
 * painted on it, [pattern, from, to].
 */
export const VESSELS = [
  {
    name: "Krater", use: "Wine and water were mixed in it, then ladled into the cups.", liquid: WINE,
    out: [[0, 0.27], [0.03, 0.28], [0.06, 0.26], [0.085, 0.16], [0.12, 0.125], [0.16, 0.15], [0.21, 0.27], [0.27, 0.335], [0.33, 0.35], [0.37, 0.338], [0.5, 0.35], [0.7, 0.388], [0.86, 0.432], [0.95, 0.478], [1, 0.5]],
    in: [[0.2, 0.05], [0.23, 0.24], [0.29, 0.305], [0.37, 0.312], [0.5, 0.325], [0.7, 0.362], [0.86, 0.405], [1, 0.465]],
    handles: [[[0.33, 0.25], [0.47, 0.24], [0.54, 0.4], [0.53, 0.56], [0.53, 0.6], [0.48, 0.61], [0.47, 0.57]]],
    bands: [["rays", 0.1, 0.19], ["key", 0.24, 0.32], ["laurel", 0.84, 0.94]],
  },
  {
    name: "Oinochoe", use: "The wine jug, with a lip like a clover leaf.", liquid: HONEY,
    out: [[0, 0.19], [0.03, 0.2], [0.06, 0.16], [0.12, 0.2], [0.25, 0.29], [0.4, 0.33], [0.53, 0.31], [0.65, 0.235], [0.74, 0.16], [0.81, 0.13], [0.88, 0.145], [0.93, 0.19]],
    in: [[0.1, 0.05], [0.14, 0.18], [0.25, 0.262], [0.4, 0.302], [0.53, 0.282], [0.65, 0.208], [0.74, 0.134], [0.81, 0.104], [0.88, 0.118], [0.93, 0.16]],
    lip: [[-0.185, 0.925], [-0.25, 0.975], [-0.22, 1.03], [-0.13, 1.01], [-0.085, 0.965], [-0.05, 1], [0, 1.015], [0.05, 1], [0.085, 0.965], [0.13, 1.01], [0.22, 1.03], [0.25, 0.975], [0.185, 0.925]],
    handles: [[[0.17, 0.96], [0.33, 1.1], [0.5, 0.85], [0.31, 0.5]]], one: true,
    bands: [["rays", 0.06, 0.15], ["key", 0.52, 0.59], ["tongues", 0.63, 0.72]],
  },
  {
    name: "Kantharos", use: "A cup for wine, with handles that rise high over its rim.", liquid: AMBROSIA,
    out: [[0, 0.25], [0.035, 0.26], [0.06, 0.2], [0.1, 0.07], [0.2, 0.045], [0.26, 0.07], [0.3, 0.22], [0.36, 0.325], [0.41, 0.35], [0.435, 0.315], [0.6, 0.325], [0.74, 0.36], [0.82, 0.4]],
    in: [[0.3, 0.05], [0.33, 0.2], [0.38, 0.287], [0.435, 0.288], [0.6, 0.297], [0.74, 0.332], [0.82, 0.37]],
    handles: [[[0.33, 0.36], [0.66, 0.36], [0.66, 1.06], [0.49, 1.0], [0.42, 0.97], [0.41, 0.88], [0.385, 0.8]]],
    bands: [["rays", 0.27, 0.36], ["ivy", 0.55, 0.68]],
  },
  {
    name: "Hydria", use: "The water jar: two handles to lift it, and a third to pour.", liquid: SEA,
    out: [[0, 0.17], [0.03, 0.178], [0.05, 0.13], [0.08, 0.11], [0.14, 0.2], [0.3, 0.325], [0.45, 0.37], [0.58, 0.365], [0.68, 0.3], [0.735, 0.19], [0.78, 0.13], [0.82, 0.112], [0.9, 0.112], [0.95, 0.15], [0.98, 0.2], [1, 0.2]],
    in: [[0.11, 0.05], [0.16, 0.19], [0.3, 0.296], [0.45, 0.34], [0.58, 0.335], [0.68, 0.27], [0.735, 0.162], [0.78, 0.104], [0.82, 0.086], [0.9, 0.086], [1, 0.165]],
    handles: [[[0.36, 0.44], [0.5, 0.44], [0.53, 0.6], [0.47, 0.61], [0.43, 0.615], [0.43, 0.55], [0.365, 0.55]]],
    back: [[0.17, 0.985], [0.36, 1.06], [0.42, 0.8], [0.295, 0.685]],
    bands: [["rays", 0.08, 0.18], ["key", 0.36, 0.43], ["tongues", 0.64, 0.73], ["lines", 0.83, 0.89]],
  },
  {
    name: "Lekythos", use: "The oil jug. Its narrow neck lets the oil out slowly.", liquid: OIL,
    out: [[0, 0.125], [0.035, 0.13], [0.05, 0.09], [0.065, 0.05], [0.1, 0.085], [0.18, 0.14], [0.3, 0.157], [0.5, 0.166], [0.6, 0.166], [0.645, 0.14], [0.667, 0.075], [0.7, 0.045], [0.78, 0.04], [0.82, 0.052], [0.845, 0.08], [0.9, 0.097], [0.975, 0.102], [1, 0.107]],
    in: [[0.09, 0.03], [0.12, 0.08], [0.18, 0.12], [0.3, 0.138], [0.5, 0.147], [0.6, 0.147], [0.635, 0.12], [0.66, 0.055], [0.7, 0.026], [0.79, 0.024], [0.83, 0.04], [0.86, 0.07], [0.975, 0.084], [1, 0.088]],
    handles: [[[0.042, 0.79], [0.17, 0.85], [0.23, 0.72], [0.145, 0.632]]], one: true,
    bands: [["rays", 0.07, 0.16], ["key", 0.53, 0.59], ["tongues", 0.61, 0.66]],
  },
  {
    name: "Kylix", use: "The drinking cup that the potters of Athens liked best.", liquid: NECTAR,
    out: [[0, 0.42], [0.05, 0.43], [0.09, 0.32], [0.16, 0.11], [0.3, 0.075], [0.43, 0.1], [0.5, 0.3], [0.58, 0.62], [0.7, 0.92], [0.85, 1.08], [1, 1.14]],
    in: [[0.53, 0.08], [0.56, 0.35], [0.63, 0.62], [0.73, 0.86], [0.86, 1.01], [1, 1.08]],
    handles: [[[1.0, 0.76], [1.36, 0.72], [1.62, 1.1], [1.4, 1.08], [1.27, 1.06], [1.24, 0.92], [1.08, 0.88]]],
    bands: [["rays", 0.5, 0.62], ["laurel", 0.78, 0.92]],
  },
  {
    name: "Psykter", use: "It held wine, and stood in snow or cold water to cool it.", liquid: DEW,
    out: [[0, 0.2], [0.03, 0.205], [0.055, 0.165], [0.2, 0.142], [0.32, 0.15], [0.38, 0.2], [0.46, 0.3], [0.57, 0.365], [0.69, 0.372], [0.79, 0.325], [0.865, 0.22], [0.9, 0.165], [0.95, 0.155], [1, 0.178]],
    in: [[0.07, 0.04], [0.09, 0.12], [0.2, 0.113], [0.32, 0.122], [0.39, 0.18], [0.46, 0.272], [0.57, 0.337], [0.69, 0.344], [0.79, 0.297], [0.865, 0.192], [0.9, 0.138], [1, 0.148]],
    handles: [],
    bands: [["lines", 0.07, 0.11], ["wave", 0.5, 0.58], ["tongues", 0.78, 0.87]],
  },
  {
    name: "Aryballos", use: "Athletes carried their oil in it, hung from the wrist.", liquid: HONEY,
    out: [[0, 0.14], [0.02, 0.18], [0.08, 0.275], [0.25, 0.405], [0.42, 0.435], [0.58, 0.395], [0.69, 0.28], [0.755, 0.15], [0.8, 0.1], [0.86, 0.1], [0.895, 0.17], [0.94, 0.24], [1, 0.25]],
    in: [[0.05, 0.08], [0.1, 0.25], [0.25, 0.372], [0.42, 0.402], [0.58, 0.362], [0.69, 0.248], [0.755, 0.118], [0.8, 0.068], [0.87, 0.068], [0.93, 0.15], [1, 0.19]],
    handles: [[[0.235, 0.95], [0.39, 0.95], [0.4, 0.78], [0.27, 0.7]]], one: true,
    bands: [["rays", 0.02, 0.14], ["wave", 0.37, 0.47], ["tongues", 0.62, 0.73]],
  },
  {
    name: "Stamnos", use: "It held wine and water, mixed and ready to drink.", liquid: WINE,
    out: [[0, 0.2], [0.03, 0.21], [0.055, 0.165], [0.1, 0.175], [0.25, 0.29], [0.45, 0.385], [0.62, 0.41], [0.74, 0.375], [0.815, 0.28], [0.86, 0.205], [0.9, 0.19], [0.95, 0.205], [1, 0.24]],
    in: [[0.09, 0.05], [0.13, 0.17], [0.25, 0.262], [0.45, 0.355], [0.62, 0.38], [0.74, 0.345], [0.815, 0.25], [0.86, 0.176], [0.9, 0.16], [1, 0.205]],
    handles: [[[0.405, 0.56], [0.53, 0.56], [0.57, 0.74], [0.5, 0.75], [0.46, 0.755], [0.46, 0.68], [0.4, 0.68]]],
    bands: [["rays", 0.08, 0.18], ["key", 0.44, 0.51], ["tongues", 0.74, 0.84]],
  },
  {
    name: "Skyphos", use: "A deep cup for drinking, on a flat foot.", liquid: AMBROSIA,
    out: [[0, 0.42], [0.05, 0.43], [0.08, 0.39], [0.13, 0.44], [0.3, 0.58], [0.5, 0.67], [0.75, 0.715], [1, 0.73]],
    in: [[0.13, 0.12], [0.16, 0.4], [0.3, 0.53], [0.5, 0.62], [0.75, 0.668], [1, 0.682]],
    handles: [[[0.7, 0.72], [0.96, 0.66], [1.16, 0.86], [1.0, 0.94], [0.9, 0.97], [0.82, 0.9], [0.72, 0.9]]],
    bands: [["rays", 0.1, 0.26], ["ivy", 0.5, 0.68], ["lines", 0.88, 0.94]],
  },
  {
    name: "Dinos", use: "A great bowl for wine, set on a stand.", liquid: NECTAR,
    out: [[0.38, 0.06], [0.4, 0.16], [0.46, 0.28], [0.55, 0.37], [0.66, 0.43], [0.78, 0.43], [0.88, 0.365], [0.93, 0.3], [0.96, 0.305], [1, 0.365]],
    in: [[0.415, 0.06], [0.47, 0.235], [0.55, 0.34], [0.66, 0.4], [0.78, 0.4], [0.88, 0.336], [0.93, 0.27], [1, 0.32]],
    stand: [[0, 0.3], [0.04, 0.305], [0.08, 0.23], [0.17, 0.14], [0.27, 0.12], [0.34, 0.16], [0.4, 0.25], [0.43, 0.27]],
    handles: [],
    bands: [["wave", 0.62, 0.71], ["tongues", 0.81, 0.91]],
  },
  {
    name: "Loutrophoros", use: "It brought the water for a bride's bath.", liquid: MILK,
    out: [[0, 0.115], [0.03, 0.12], [0.05, 0.075], [0.09, 0.08], [0.2, 0.13], [0.33, 0.162], [0.43, 0.155], [0.5, 0.11], [0.55, 0.068], [0.6, 0.052], [0.75, 0.047], [0.88, 0.057], [0.94, 0.09], [0.98, 0.14], [1, 0.145]],
    in: [[0.07, 0.03], [0.11, 0.07], [0.2, 0.11], [0.33, 0.142], [0.43, 0.135], [0.5, 0.09], [0.55, 0.048], [0.6, 0.033], [0.75, 0.029], [0.88, 0.038], [0.94, 0.066], [1, 0.12]],
    handles: [[[0.145, 0.46], [0.25, 0.55], [0.08, 0.72], [0.15, 0.85], [0.18, 0.9], [0.13, 0.95], [0.09, 0.93]]],
    bands: [["rays", 0.07, 0.15], ["key", 0.31, 0.37], ["tongues", 0.45, 0.53], ["lines", 0.62, 0.7]],
  },
];
/** What is won with all twelve: the amphora that victors at Athens took home full of oil (https://www.metmuseum.org/art/collection/search/254864). Its number is one past December's. */
export const PRIZE = VESSELS.length;
export const ALL = [...VESSELS, {
  name: "Prize amphora", liquid: HONEY,
  out: [[0, 0.085], [0.02, 0.092], [0.04, 0.066], [0.07, 0.07], [0.16, 0.125], [0.3, 0.205], [0.45, 0.262], [0.57, 0.28], [0.66, 0.265], [0.73, 0.205], [0.775, 0.125], [0.81, 0.088], [0.87, 0.08], [0.93, 0.094], [0.965, 0.128], [1, 0.135]],
  in: [[0.07, 0.03], [0.1, 0.068], [0.16, 0.105], [0.3, 0.184], [0.45, 0.24], [0.57, 0.258], [0.66, 0.243], [0.73, 0.183], [0.775, 0.104], [0.81, 0.068], [0.87, 0.06], [0.93, 0.072], [1, 0.11]],
  handles: [[[0.085, 0.9], [0.17, 0.94], [0.215, 0.88], [0.205, 0.8], [0.2, 0.755], [0.19, 0.735], [0.175, 0.72]]],
  bands: [["rays", 0.05, 0.15], ["lines", 0.2, 0.215], ["tongues", 0.69, 0.765]],
}];
/** Points along the curves of a handle. */
function along(pts) {
  const all = [];
  for (let i = 1; i < pts.length; i += 3) {
    const four = pts.slice(i - 1, i + 3);
    for (let t = 0; t <= 1; t += 0.1) all.push([0, 1].map((k) => [1, 3, 3, 1].reduce((sum, c, j) => sum + c * four[j][k] * t ** j * (1 - t) ** (3 - j), 0)));
  }
  return all;
}
const THICK = 0.036; // a handle, as a share of how far the vessel reaches
/** What is worked out of each once: its outlines, and how far it reaches to a side. */
const made = ALL.map((v) => {
  const side = [...v.handles, v.back ?? []].flatMap(along);
  const body = Math.max(...v.out.map((p) => p[1]), ...(v.stand ?? []).map((p) => p[1]), ...(v.lip ?? []).map((p) => p[0]));
  const arm = Math.max(body, ...side.map((p) => p[0] * (1 + THICK)));
  return {
    shape: outline(v.out, 6), room: outline(v.in, 6), stand: v.stand && outline(v.stand, 6),
    left: v.one ? body : arm, right: arm, top: Math.max(1, ...side.map((p) => p[1] + THICK), ...(v.lip ?? []).map((p) => p[1])),
    low: v.in[0][0], brim: v.in.at(-1)[0],
  };
});

/** The last day alone fills a vessel to its brim: before it the liquid stands this share of the way up at the most. */
const SHORT = 0.85;
/** How high the liquid stands in month `m`'s vessel when `solved` of its `days` are, `solved` any number between: 0 at the bottom of the room, 1 at the brim. */
export function heightOf(solved, days) {
  const last = Math.max(0, solved - (days - 1)); // how much of the last day is in
  return (SHORT * (Math.min(solved, days - 1) / (days - 1))) + (1 - SHORT) * last;
}

const TAU = Math.PI * 2;
/** How a band is painted between the heights `a` and `b`, `w` half the room's width there: strokes and fills in `g`, whose ink is set. */
const PATTERNS = {
  lines(g, w, a, b) {
    for (const y of [a, b]) {
      g.moveTo(-w, y);
      g.lineTo(w, y);
    }
    g.stroke();
  },
  rays(g, w, a, b) {
    const n = Math.max(5, Math.round(w / (b - a) / 0.38) * 2 + 1);
    const step = (2 * w) / n;
    for (let i = 0; i < n; i += 1) {
      const x = -w + step * (i + 0.5);
      g.moveTo(x - step * 0.42, a);
      g.lineTo(x, b);
      g.lineTo(x + step * 0.42, a);
    }
    g.fill();
  },
  key(g, w, a, b) {
    const s = (b - a) * 1.02;
    const n = Math.ceil(w / s);
    for (const y of [a - s * 0.18, b + s * 0.18]) {
      g.moveTo(-w, y);
      g.lineTo(w, y);
    }
    for (let i = -n; i <= n; i += 1) {
      const x = (i - 0.5) * s;
      g.moveTo(x, a);
      for (const [u, v] of [[0, 1], [0.78, 1], [0.78, 0.28], [0.36, 0.28], [0.36, 0.62]]) g.lineTo(x + u * s, a + v * (b - a));
      g.moveTo(x, a);
      g.lineTo(x + s, a);
    }
    g.stroke();
  },
  tongues(g, w, a, b) {
    const s = (b - a) * 0.42;
    const n = Math.ceil(w / s);
    for (let i = -n; i <= n; i += 1) {
      g.moveTo(i * s - s * 0.3, b);
      g.lineTo(i * s - s * 0.3, a + s * 0.4);
      g.arc(i * s, a + s * 0.4, s * 0.3, Math.PI, TAU);
      g.lineTo(i * s + s * 0.3, b);
    }
    g.moveTo(-w, b);
    g.lineTo(w, b);
    g.stroke();
  },
  wave(g, w, a, b) {
    const s = (b - a) * 1.25;
    const n = Math.ceil(w / s);
    for (let i = -n; i <= n; i += 1) {
      const x = i * s;
      g.moveTo(x - s * 0.5, a);
      g.bezierCurveTo(x - s * 0.1, a, x - s * 0.25, b, x + s * 0.14, b);
      g.bezierCurveTo(x + s * 0.42, b, x + s * 0.4, a + (b - a) * 0.35, x + s * 0.12, a + (b - a) * 0.42);
    }
    g.moveTo(-w, a);
    g.lineTo(w, a);
    g.stroke();
  },
  laurel(g, w, a, b) {
    const [mid, s] = [(a + b) / 2, (b - a) * 0.72];
    g.moveTo(-w, mid);
    g.lineTo(w, mid);
    g.stroke();
    g.beginPath();
    for (let x = s * 0.5; x < w; x += s) for (const m of [1, -1]) for (const up of [1, -1]) leaf(g, m * x, mid, m * 0.62 * up, (b - a) * 0.62, m);
    g.fill();
  },
  ivy(g, w, a, b) {
    const [mid, s] = [(a + b) / 2, (b - a) * 1.1];
    const n = Math.ceil(w / s);
    g.moveTo(-n * s, mid);
    for (let i = -n; i < n; i += 1) g.quadraticCurveTo((i + 0.5) * s, mid + (i % 2 ? 1 : -1) * (b - a) * 0.3, (i + 1) * s, mid);
    g.stroke();
    g.beginPath();
    for (let i = -n; i < n; i += 1) heart(g, (i + 0.5) * s, mid + (i % 2 ? -1 : 1) * (b - a) * 0.12, (b - a) * 0.34, i % 2 ? -1 : 1);
    g.fill();
  },
};
function leaf(g, x, y, a, long, m) {
  const [c, s] = [Math.cos(a) * m * long, Math.sin(a) * m * long];
  g.moveTo(x, y);
  g.quadraticCurveTo(x + c * 0.45 - s * 0.3, y + s * 0.45 + c * 0.3, x + c, y + s);
  g.quadraticCurveTo(x + c * 0.45 + s * 0.3, y + s * 0.45 - c * 0.3, x, y);
}
function heart(g, x, y, r, up) {
  g.moveTo(x, y + up * r * 1.15);
  g.bezierCurveTo(x - r * 1.3, y + up * r * 0.2, x - r * 0.8, y - up * r * 0.9, x, y - up * r * 0.2);
  g.bezierCurveTo(x + r * 0.8, y - up * r * 0.9, x + r * 1.3, y + up * r * 0.2, x, y + up * r * 1.15);
}

/** `pts` its corners cut, twice over: a smooth line through what was angular. */
const rounded = (pts) => [0, 1].reduce((now) => [now[0], ...now.slice(1).flatMap(([x1, y1], i) => {
  const [x0, y0] = now[i];
  return [[x0 * 0.75 + x1 * 0.25, y0 * 0.75 + y1 * 0.25], [x0 * 0.25 + x1 * 0.75, y0 * 0.25 + y1 * 0.75]];
}), now.at(-1)], pts);
/** Half the width of the outline `pts` at the height `y`. */
function widthAt(pts, y) {
  const i = Math.max(1, pts.findIndex((p) => p[0] >= y));
  const [[y0, w0], [y1, w1]] = [pts[i - 1], pts[i]];
  return w0 + (w1 - w0) * Math.min(1, Math.max(0, (y - y0) / (y1 - y0 || 1)));
}

/** Whether vessel `m` has a handle on one side alone, and looks another way round when it turns. */
export const lopsided = (m) => Boolean(ALL[m].one || ALL[m].back);
/** How high vessel `m`, a month's or the prize, may stand in `w` by `h` px. */
export const sizeIn = (m, w, h) => Math.min(h / made[m].top, w / (made[m].left + made[m].right));

/**
 * Draw month `m`'s vessel, its foot in the middle of `box` ({ x, y, w, h }) at the bottom. `up`: how high the liquid stands (heightOf).
 * `days` marks the room's side as a water clock's, one line a day; `wave` the height of its surface's swell, `t` its time, in seconds.
 * `lean`: how far the whole picture is turned, clockwise, so that the liquid stays level. `gold`: the clay is. `over`: the liquid stands this much
 * of the vessel's height over the brim. `sign`: what stands in a wreath on its side.
 * `strong`: what is painted on it is as plain at any size as on a large one. Returns where things are, in the same px: `mouth` (with `half` its width) and `surface`, each { x, y }, and `high`.
 */
export function drawVessel(g, m, box, { up = 0, days = 0, light = false, wave = 0, t = 0, lean = 0, gold = false, over = 0, sign = null, strong = false } = {}) {
  const v = ALL[m];
  const { shape, room, stand, left, right, low, brim } = made[m];
  const high = sizeIn(m, box.w, box.h);
  const [x, y] = [box.x + box.w / 2 + ((left - right) / 2) * high, box.y + box.h];
  const { glaze, inside, ...ink } = clay(light);
  const line = gold ? ink.metal : ink.line;
  const L = LIQUIDS[v.liquid];
  const px = 1 / high; // one px, in the vessel's own lengths
  const trace = (pts) => {
    g.beginPath();
    for (const [a, b] of pts) g.lineTo(a, b);
    g.closePath();
  };
  g.save();
  g.translate(x, y);
  g.scale(high, -high);
  g.lineCap = g.lineJoin = "round";
  const edge = Math.max(1.2, Math.min(box.w, box.h) * 0.0075) * px;
  const handle = (pts, side) => {
    g.beginPath();
    g.moveTo(side * pts[0][0], pts[0][1]);
    for (let i = 1; i < pts.length; i += 3) g.bezierCurveTo(...pts.slice(i, i + 3).flatMap(([a, b]) => [side * a, b]));
    const thick = Math.max(THICK, (left + right) * THICK);
    for (const [ink, wide] of [[line, thick], [glaze, Math.max(thick * 0.3, thick - 2 * edge)]]) {
      g.strokeStyle = ink;
      g.lineWidth = wide;
      g.stroke();
    }
  };
  if (v.back) handle(v.back, 1);
  for (const h of v.handles) for (const side of v.one ? [1] : [1, -1]) handle(h, side);
  const solid = (pts) => {
    trace(pts);
    g.fillStyle = glaze;
    g.fill();
    g.strokeStyle = line;
    g.lineWidth = edge;
    g.stroke();
  };
  if (stand) {
    solid(stand);
    g.save();
    trace(stand);
    g.clip();
    paint(g, [["rays", 0.05, 0.13], ["lines", 0.34, 0.37]], v.stand, line, edge, 0.8);
    g.restore();
  }
  solid(shape);
  if (v.lip) solid(rounded(v.lip));

  const half = widthAt(v.in, brim);
  const slope = Math.tan(lean);
  const at = Math.min(low + (brim - low) * up, brim - half * Math.abs(slope)); // it runs out over the lower lip
  if (over > 0) { // more than it can hold, for a moment
    g.beginPath();
    g.moveTo(-half, brim);
    g.bezierCurveTo(-half * 0.7, brim + over * 1.33, half * 0.7, brim + over * 1.33, half, brim);
    g.fillStyle = L.color;
    g.fill();
    g.strokeStyle = L.lit;
    g.lineWidth = Math.max(0.011, 1.5 * px);
    g.stroke();
  }
  g.save();
  trace(room);
  g.fillStyle = inside;
  g.fill();
  g.clip();
  const reach = Math.max(left, right);
  if (up > 0) {
    const swell = (u) => at + u * slope + wave * 0.014 * Math.sin(u * 16 + t * 9) + wave * 0.008 * Math.sin(u * 29 - t * 13);
    g.beginPath();
    g.moveTo(-reach, low - 0.1);
    for (let i = 0; i <= 24; i += 1) g.lineTo(-reach + (i / 12) * reach, swell(-reach + (i / 12) * reach));
    g.lineTo(reach, low - 0.1);
    g.closePath();
    const deep = g.createLinearGradient(0, low, 0, Math.max(at, low + 0.05));
    deep.addColorStop(0, L.deep);
    deep.addColorStop(0.55, L.color);
    deep.addColorStop(1, L.color);
    g.fillStyle = deep;
    g.fill();
    g.beginPath();
    for (let i = 0; i <= 24; i += 1) g.lineTo(-reach + (i / 12) * reach, swell(-reach + (i / 12) * reach) - edge * 0.5);
    g.strokeStyle = L.lit;
    g.lineWidth = Math.max(0.011, 1.5 * px);
    g.stroke();
  }
  if (days && high > 120) { // a water clock's scale: every fifth line is longer
    g.strokeStyle = line;
    g.lineWidth = Math.max(0.8 * px, 0.004);
    g.globalAlpha = 0.75;
    for (let d = 1; d <= days; d += 1) {
      const s = low + (brim - low) * heightOf(d, days);
      const w = widthAt(v.in, s);
      g.beginPath();
      g.moveTo(w, s);
      g.lineTo(w - Math.min(w * 0.5, d === days ? 0.075 : d % 5 ? 0.028 : 0.055), s);
      g.stroke();
    }
    g.globalAlpha = 1;
  }
  const shade = g.createLinearGradient(-reach * 0.8, 0, reach * 0.8, 0);
  for (const [a, ink] of [[0, "#0006"], [0.2, "#fff0"], [0.3, "#fff3"], [0.4, "#fff0"], [0.75, "#0000"], [1, "#0007"]]) shade.addColorStop(a, ink); // raw-ok: light and shadow on round clay
  g.fillStyle = shade;
  g.fillRect(-reach, 0, reach * 2, 1.1);
  g.restore();
  g.save(); // what is painted on the clay goes over the liquid, fainter, as if it shone through
  trace(shape);
  g.clip();
  paint(g, v.bands, v.out, line, edge, strong ? 1 : high > 120 ? 0.8 : 0.6);
  g.restore();
  trace(shape);
  g.strokeStyle = line;
  g.lineWidth = edge;
  g.stroke();
  g.restore();
  if (sign) wreath(g, String(sign), x, y - high * 0.47, high * 0.15, line, glaze);
  return { mouth: mouthOf(m, box), surface: { x, y: y - at * high }, high };
}
/** What is painted on vessel `m` once more, in full strength, where its liquid is seen: in that one's own ink, `much` of it (0 to 1). Its `box` is the one it was drawn in. */
export function drawPattern(g, m, box, much = 1) {
  const v = ALL[m];
  const { room, left, right } = made[m];
  const high = sizeIn(m, box.w, box.h);
  g.save();
  g.translate(box.x + box.w / 2 + ((left - right) / 2) * high, box.y + box.h);
  g.scale(high, -high);
  g.lineCap = g.lineJoin = "round";
  g.beginPath();
  for (const [a, b] of room) g.lineTo(a, b);
  g.closePath();
  g.clip();
  paint(g, v.bands, v.out, LIQUIDS[v.liquid].ink, Math.max(1.6, Math.min(box.w, box.h) * 0.009) / high, 0.9 * much);
  g.restore();
}
/** The side of vessel `m`'s clay from its lip down to the ground, in `n` steps: each its height and half its width. What runs over follows it. */
export function sideOf(m, n) {
  const { out, stand = [] } = ALL[m];
  const top = out.at(-1)[0];
  const wide = (pts, y) => (pts.length && y >= pts[0][0] && y <= pts.at(-1)[0] ? widthAt(pts, y) : 0);
  return Array.from({ length: n + 1 }, (_, i) => top * (1 - i / n)).map((y) => [y, Math.max(wide(out, y), wide(stand, y))]);
}
/** Where the mouth of vessel `m` is when it is drawn in `box`, and half its width. */
export function mouthOf(m, box) {
  const { left, right, brim } = made[m];
  const high = sizeIn(m, box.w, box.h);
  return { x: box.x + box.w / 2 + ((left - right) / 2) * high, y: box.y + box.h - brim * high, half: widthAt(ALL[m].in, brim) * high };
}
/** A round field on the clay at x,y, `r` px wide: `text` in a wreath of laurel. */
function wreath(g, text, x, y, r, ink, field) {
  g.save();
  g.translate(x, y);
  g.fillStyle = field;
  g.beginPath();
  g.arc(0, 0, r * 1.14, 0, TAU);
  g.fill();
  g.strokeStyle = g.fillStyle = ink;
  g.lineWidth = Math.max(0.75, r * 0.03);
  g.stroke();
  for (const side of [1, -1]) for (let i = 0; i < 8; i += 1) { // as on the medal: two branches that meet at the foot and leave the top open
    const a = Math.PI / 2 - side * (0.14 + i * 0.33);
    for (const lean of [0.42, -0.34]) laurel(g, Math.cos(a) * r * 0.88, Math.sin(a) * r * 0.88, a - side * (Math.PI / 2 - lean), r * 0.3);
  }
  g.font = `600 ${r * 0.56}px Cinzel, Georgia, serif`;
  g.textAlign = "center";
  g.textBaseline = "middle";
  g.fillText(text, 0, r * 0.04);
  g.restore();
}
function paint(g, bands, pts, ink, edge, alpha) {
  g.globalAlpha = alpha;
  g.strokeStyle = g.fillStyle = ink;
  g.lineWidth = edge * 0.72;
  for (const [pattern, a, b] of bands) {
    g.beginPath();
    PATTERNS[pattern](g, Math.max(widthAt(pts, a), widthAt(pts, b)), a, b);
  }
  g.globalAlpha = 1;
}
