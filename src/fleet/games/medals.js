// The medals of the hidden box (#1314), one set for every game: what each costs on a board, which one the player is on, the
// words for it, and its picture. A game gives the fewest moves of its board and how many were made; a hint counts as one.

/** From the best down. */
export const MEDALS = ["olympian", "gold", "silver", "bronze"];
export const NAMES = { olympian: "Olympian", gold: "Gold", silver: "Silver", bronze: "Bronze" };

/** A share of `best`, rounded, a half down, and never less than `least`. */
const share = (best, of, least) => Math.max(least, Math.ceil(best / of - 0.5));
/** The most moves each medal allows on a board that takes `best` at the least: gold up to a tenth over it, silver up to a quarter, bronze any solve. */
export const limits = (best) => ({ olympian: best, gold: best + share(best, 10, 1), silver: best + share(best, 4, 2), bronze: Infinity });
export const medalFor = (moves, best) => MEDALS.find((m) => moves <= limits(best)[m]);
/** The best medal still to be had after `moves`, `hints` of them hints: until the board is solved it takes one more at least, and every hint is one over the fewest. `left`: the moves there are for it. */
export function within({ moves, hints, best }, solved) {
  const medal = medalFor(solved ? moves : Math.max(moves + 1, best + hints), best);
  return { medal, left: limits(best)[medal] - moves };
}
/** What medal `m` costs, as Goals says it: "13", "up to 16", "any solve". */
export function price(m, best) {
  const most = limits(best)[m];
  if (most === Infinity) return "any solve";
  const before = m === "olympian" ? most - 1 : limits(best)[MEDALS[MEDALS.indexOf(m) - 1]];
  return most - before === 1 ? String(most) : `up to ${most}`;
}

const WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"];
export const many = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;
/** What the end of a board says: the medal's name, and how far from perfect it was. `hints` of the `moves` were hints; a move is called `one`. */
export function verdict({ moves, hints, best, one }) {
  const medal = medalFor(moves, best);
  const over = moves - best;
  const far = `${WORDS[over] ?? over} ${one}${over === 1 ? "" : "s"} from perfect${hints ? `, counting ${hints === 1 ? "the hint" : `${hints} hints`}` : ""}.`;
  return { medal, name: `${NAMES[medal]}!`, far: medal === "olympian" ? "Perfect. Nobody can do it in fewer." : far[0].toUpperCase() + far.slice(1) };
}

const TAU = Math.PI * 2;
/** Each medal's metal: its light, itself, its shade, and the sign struck into it. */
const METAL = {
  olympian: { lit: "#fff8e2", base: "#ffd76a", deep: "#a8741a", ink: "#fff8e2", field: "#1d4f8f" }, // raw-ok: gold with a field of blue enamel, a picture and not a surface of the app
  gold: { lit: "#fff0bd", base: "#f2c758", deep: "#9a6a16", ink: "#4a2f00" }, // raw-ok: painted metal, in every palette
  silver: { lit: "#ffffff", base: "#c3d0da", deep: "#64757f", ink: "#22303a" }, // raw-ok: painted metal, in every palette
  bronze: { lit: "#ffd3ab", base: "#c8834e", deep: "#713c17", ink: "#321500" }, // raw-ok: painted metal, in every palette
};
/** A laurel leaf `long` px, its stem at x,y, that points `a`; `edged` with the line that is set. */
export function leaf(g, x, y, a, long, edged = false) {
  g.save();
  g.translate(x, y);
  g.rotate(a);
  g.beginPath();
  g.moveTo(0, 0);
  g.quadraticCurveTo(long * 0.45, -long * 0.34, long, 0);
  g.quadraticCurveTo(long * 0.45, long * 0.34, 0, 0);
  if (edged) g.stroke();
  g.fill();
  g.restore();
}
/** Two branches of laurel round 0,0 that meet at the foot and leave the top open: each leaf lies along the ring, tip up, one outside it and one inside. */
function branches(g, r, long) {
  for (const side of [1, -1]) {
    for (let i = 0; i < 7; i += 1) {
      const a = Math.PI / 2 - side * (0.16 + i * 0.36);
      for (const lean of [0.42, -0.34]) leaf(g, Math.cos(a) * r, Math.sin(a) * r, a - side * (Math.PI / 2 - lean), long, true);
    }
  }
}
/** The outline of each, so that none is known by its color alone: a plain round coin, a coin with a scalloped edge, a coin in a wreath of laurel, the sun. */
const EDGE = {
  bronze: (g, r) => g.arc(0, 0, r * 0.84, 0, TAU),
  silver(g, r) {
    for (let i = 0; i < 10; i += 1) {
      const a = (i / 10) * TAU;
      g.arc(Math.cos(a) * r * 0.74, Math.sin(a) * r * 0.74, r * 0.245, a - 1.2, a + 1.2);
    }
  },
  gold: (g, r) => g.arc(0, 0, r * 0.56, 0, TAU),
  olympian: (g, r) => g.arc(0, 0, r * 0.56, 0, TAU),
};
/** What is struck into each, `r` the room it has: one leaf, a sprig of two, a sprig of three, and the flame of Olympia. */
const SIGN = {
  bronze(g, r) { // leaning, on its stalk: upright and alone it is an eye
    leaf(g, -r * 0.42, r * 0.42, -Math.PI / 4, r * 1.3);
    g.lineWidth = r * 0.13;
    g.lineCap = "round";
    g.strokeStyle = g.fillStyle;
    g.beginPath();
    g.moveTo(-r * 0.68, r * 0.68);
    g.lineTo(-r * 0.3, r * 0.3);
    g.stroke();
  },
  silver(g, r) {
    for (const s of [1, -1]) leaf(g, 0, r * 0.66, -Math.PI / 2 + s * 0.5, r * 1.4);
  },
  gold(g, r) {
    for (const s of [-0.85, 0, 0.85]) leaf(g, 0, r * 0.68, -Math.PI / 2 + s, r * (s ? 1.15 : 1.45));
  },
  olympian(g, r) {
    g.beginPath();
    g.moveTo(r * 0.06, -r * 0.86);
    g.bezierCurveTo(r * 0.14, -r * 0.36, r * 0.66, -r * 0.14, r * 0.52, r * 0.36);
    g.bezierCurveTo(r * 0.4, r * 0.84, -r * 0.4, r * 0.84, -r * 0.52, r * 0.36);
    g.bezierCurveTo(-r * 0.6, 0, -r * 0.3, -r * 0.1, -r * 0.26, -r * 0.44);
    g.bezierCurveTo(-r * 0.1, -r * 0.3, r * 0.06, -r * 0.5, r * 0.06, -r * 0.86);
    g.fill();
  },
};
/** Draw medal `m`, `size` px across, round x,y. */
export function drawMedal(g, m, x, y, size) {
  const { lit, base, deep, ink, field } = METAL[m];
  const r = size / 2;
  g.save();
  g.translate(x, y);
  const metal = g.createLinearGradient(-r * 0.6, -r * 0.8, r * 0.6, r * 0.8);
  for (const [at, color] of [[0, lit], [0.45, base], [1, deep]]) metal.addColorStop(at, color);
  g.strokeStyle = deep;
  g.lineWidth = r * 0.045;
  g.lineJoin = "round";
  if (m === "olympian") { // the sun's rays
    g.fillStyle = base;
    g.beginPath();
    for (let i = 0; i < 24; i += 1) {
      const [a, far] = [(i / 24) * TAU - TAU / 4, i % 2 ? 0.68 : 1];
      g.lineTo(Math.cos(a) * r * 0.96 * far, Math.sin(a) * r * 0.96 * far);
    }
    g.closePath();
    g.stroke();
    g.fill();
  }
  if (m === "gold") {
    g.fillStyle = base;
    branches(g, r * 0.77, r * 0.36);
  }
  g.beginPath();
  EDGE[m](g, r);
  g.closePath();
  g.fillStyle = metal;
  g.fill();
  g.strokeStyle = deep;
  g.lineWidth = Math.max(0.75, r * 0.05);
  g.stroke();
  const inner = { olympian: 0.45, gold: 0.46, silver: 0.68, bronze: 0.68 }[m] * r;
  g.beginPath();
  g.arc(0, 0, inner, 0, TAU);
  if (field) {
    g.fillStyle = field;
    g.fill();
  }
  g.strokeStyle = field ? lit : deep;
  g.lineWidth = Math.max(0.5, r * 0.035);
  g.stroke();
  g.fillStyle = ink;
  SIGN[m](g, inner * 0.86);
  g.restore();
}
/** Medal `m` as a picture of its own, `px` across (games.css may say otherwise), sharp up to `most`. */
export function medalIcon(m, px, most = px) {
  const all = Math.round(most * Math.min(globalThis.devicePixelRatio || 1, 2));
  const c = Object.assign(document.createElement("canvas"), { width: all, height: all, className: "box-medal" });
  c.setAttribute("aria-hidden", "true");
  c.dataset.medal = m;
  c.style.setProperty("--px", `${px}px`);
  drawMedal(c.getContext("2d"), m, all / 2, all / 2, all);
  return c;
}
