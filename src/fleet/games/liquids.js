// The liquids of the hidden box (#1000): a name, its colors, the ink of its symbol, and the symbol itself in a 24 by 24
// box around 0,0. Every symbol has an outline of its own, so no liquid is known by its color alone.
const TAU = Math.PI * 2;
const disc = (c, x, y, r) => {
  c.moveTo(x + r, y);
  c.arc(x, y, r, 0, TAU);
};
const hexagon = (c, r) => {
  for (let i = 0; i < 6; i += 1) c[i ? "lineTo" : "moveTo"](r * Math.sin((i * TAU) / 6), -r * Math.cos((i * TAU) / 6));
  c.closePath();
};

function grapes(c) {
  for (const [x, y] of [[-6, -3], [0, -3], [6, -3], [-3, 2.6], [3, 2.6], [0, 8.2]]) disc(c, x, y, 3.1);
  c.fill();
  c.beginPath();
  c.moveTo(0, -5.5);
  c.quadraticCurveTo(0, -10, 4.5, -11);
  c.lineWidth = 2.2;
  c.stroke();
}
function oliveLeaf(c) {
  c.moveTo(-9, 9);
  c.bezierCurveTo(-11, -4, -1, -11, 10, -10);
  c.bezierCurveTo(11, 1, 4, 11, -9, 9);
  c.fill();
  c.globalCompositeOperation = "destination-out";
  c.beginPath();
  c.moveTo(-7, 7);
  c.lineTo(5.5, -5.5);
  c.lineWidth = 2;
  c.stroke();
}
function comb(c) {
  hexagon(c, 9.6);
  c.lineWidth = 2.6;
  c.stroke();
  c.beginPath();
  hexagon(c, 4.6);
  c.fill();
}
function waves(c) {
  c.lineWidth = 3;
  for (const y of [-4, 4.5]) {
    c.moveTo(-10, y);
    c.bezierCurveTo(-6.5, y - 6.5, -3.5, y - 6.5, 0, y);
    c.bezierCurveTo(3.5, y + 6.5, 6.5, y + 6.5, 10, y);
  }
  c.stroke();
}
function blossom(c) {
  for (let i = 0; i < 5; i += 1) disc(c, 6 * Math.sin((i * TAU) / 5), -6 * Math.cos((i * TAU) / 5), 4.3);
  c.fill();
  c.globalCompositeOperation = "destination-out";
  c.beginPath();
  disc(c, 0, 0, 2.7);
  c.fill();
}
/** A star of the Milky Way, which Hera spilled. */
function star(c) {
  for (let i = 0; i < 8; i += 1) {
    const r = i % 2 ? 3.4 : 11;
    c[i ? "lineTo" : "moveTo"](r * Math.sin((i * TAU) / 8), -r * Math.cos((i * TAU) / 8));
  }
  c.closePath();
  c.fill();
}
function cup(c) {
  c.moveTo(-7, -8);
  c.lineTo(7, -8);
  c.bezierCurveTo(7, 0, 4, 3, 1.6, 3.6);
  c.lineTo(1.6, 7);
  c.lineTo(5.5, 9.6);
  c.lineTo(-5.5, 9.6);
  c.lineTo(-1.6, 7);
  c.lineTo(-1.6, 3.6);
  c.bezierCurveTo(-4, 3, -7, 0, -7, -8);
  c.fill();
  c.beginPath();
  c.lineWidth = 2;
  c.moveTo(-7, -6);
  c.bezierCurveTo(-12, -7, -11, 0, -5.5, -0.5);
  c.moveTo(7, -6);
  c.bezierCurveTo(12, -7, 11, 0, 5.5, -0.5);
  c.stroke();
}
function drop(c) {
  c.moveTo(0, -11);
  c.bezierCurveTo(3, -5, 7.5, -1, 7.5, 3.6);
  c.arc(0, 3.6, 7.5, 0, Math.PI);
  c.bezierCurveTo(-7.5, -1, -3, -5, 0, -11);
  c.fill();
}

/** By the engine's number: `color` the liquid, `deep` its lower edge, `lit` its surface, `ink` its symbol; `quick`, 0 to 1, how fast it moves, and `gloss` how much it shines. */
export const LIQUIDS = [
  { name: "wine", color: "#a62a52", deep: "#5d1230", lit: "#d9587f", ink: "#ffe7ee", quick: 1, gloss: 0.9, draw: grapes }, // raw-ok: a liquid's own colors, in every palette
  { name: "oil", color: "#94ad38", deep: "#4d5c14", lit: "#c3d96a", ink: "#1b2205", quick: 0.5, gloss: 1, draw: oliveLeaf }, // raw-ok: a liquid's own colors, in every palette
  { name: "honey", color: "#f2c758", deep: "#a87a1c", lit: "#ffe7a1", ink: "#3a2500", quick: 0, gloss: 1, draw: comb }, // raw-ok: a liquid's own colors, in every palette
  { name: "seawater", color: "#4b8fe0", deep: "#1d4a86", lit: "#8fc0ff", ink: "#031226", quick: 0.9, gloss: 0.8, draw: waves }, // raw-ok: a liquid's own colors, in every palette
  { name: "nectar", color: "#f08ba2", deep: "#a1415a", lit: "#ffc0cd", ink: "#3b0715", quick: 0.45, gloss: 0.8, draw: blossom }, // raw-ok: a liquid's own colors, in every palette
  { name: "milk", color: "#f1ebde", deep: "#a59d8b", lit: "#ffffff", ink: "#2b2822", quick: 0.6, gloss: 0.12, draw: star }, // raw-ok: a liquid's own colors, in every palette
  { name: "ambrosia", color: "#7f5ad8", deep: "#41278a", lit: "#b59bff", ink: "#f7f1ff", quick: 0.7, gloss: 0.9, draw: cup }, // raw-ok: a liquid's own colors, in every palette
  { name: "dew", color: "#45c1ad", deep: "#17695d", lit: "#93efdf", ink: "#03211c", quick: 1, gloss: 1, draw: drop }, // raw-ok: a liquid's own colors, in every palette
];

/** The sizes, in px of the screen, a symbol is drawn at: one much larger than it is shown would come out jagged. */
const SIZES = [16, 20, 26, 34, 44, 58, 76, 100, 130, 170];
const kept = new Map();
/** Liquid `i`'s symbol as a picture, in `ink`, for `px` px of the screen. */
export function symbolOf(i, ink = LIQUIDS[i].ink, px = 76) {
  const PX = SIZES.find((s) => s >= px) ?? SIZES.at(-1);
  const key = `${i} ${ink} ${PX}`;
  let img = kept.get(key);
  if (!img) {
    img = document.createElement("canvas");
    img.width = img.height = PX;
    const c = img.getContext("2d");
    c.translate(PX / 2, PX / 2);
    c.scale(PX / 26, PX / 26);
    c.fillStyle = c.strokeStyle = ink;
    c.lineCap = c.lineJoin = "round";
    c.beginPath();
    LIQUIDS[i].draw(c);
    kept.set(key, img);
  }
  return img;
}
/** Draw liquid `i`'s symbol on `ctx`, `size` px wide around x,y. */
export function drawSymbol(ctx, i, x, y, size, ink) {
  if (size >= 1) ctx.drawImage(symbolOf(i, ink, size * ctx.getTransform().a), x - size / 2, y - size / 2, size, size);
}
