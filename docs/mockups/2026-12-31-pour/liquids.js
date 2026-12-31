// The eight liquids: a name, a color, the ink its symbol is drawn in, and the
// symbol itself in a 24 by 24 box around 0,0. Each symbol has its own outline,
// so no liquid is known by its color alone.
(function () {
  const TAU = Math.PI * 2;
  const disc = (c, x, y, r) => { c.moveTo(x + r, y); c.arc(x, y, r, 0, TAU); };
  const LIQUIDS = [
    { name: "wine", color: "#a62a52", deep: "#5d1230", lit: "#d9587f", ink: "#ffe7ee", draw(c) { // a bunch of grapes
      for (const [x, y] of [[-6, -3], [0, -3], [6, -3], [-3, 2.6], [3, 2.6], [0, 8.2]]) disc(c, x, y, 3.1);
      c.fill(); c.beginPath(); c.moveTo(0, -5.5); c.quadraticCurveTo(0, -10, 4.5, -11); c.lineWidth = 2.2; c.stroke(); } },
    { name: "oil", color: "#94ad38", deep: "#4d5c14", lit: "#c3d96a", ink: "#1b2205", draw(c) { // an olive leaf
      c.moveTo(-9, 9); c.bezierCurveTo(-11, -4, -1, -11, 10, -10); c.bezierCurveTo(11, 1, 4, 11, -9, 9); c.fill();
      c.globalCompositeOperation = "destination-out"; c.beginPath(); c.moveTo(-7, 7); c.lineTo(5.5, -5.5); c.lineWidth = 2; c.stroke(); } },
    { name: "honey", color: "#f2c758", deep: "#a87a1c", lit: "#ffe7a1", ink: "#3a2500", draw(c) { // a cell of the comb
      const hex = (r) => { for (let i = 0; i < 6; i++) c[i ? "lineTo" : "moveTo"](r * Math.sin((i * TAU) / 6), -r * Math.cos((i * TAU) / 6)); c.closePath(); };
      hex(9.6); c.lineWidth = 2.6; c.stroke(); c.beginPath(); hex(4.6); c.fill(); } },
    { name: "seawater", color: "#4b8fe0", deep: "#1d4a86", lit: "#8fc0ff", ink: "#031226", draw(c) { // two waves
      c.lineWidth = 3; for (const y of [-4, 4.5]) { c.moveTo(-10, y); c.bezierCurveTo(-6.5, y - 6.5, -3.5, y - 6.5, 0, y); c.bezierCurveTo(3.5, y + 6.5, 6.5, y + 6.5, 10, y); } c.stroke(); } },
    { name: "nectar", color: "#f08ba2", deep: "#a1415a", lit: "#ffc0cd", ink: "#3b0715", draw(c) { // a blossom
      for (let i = 0; i < 5; i++) disc(c, 6 * Math.sin((i * TAU) / 5), -6 * Math.cos((i * TAU) / 5), 4.3);
      c.fill(); c.globalCompositeOperation = "destination-out"; c.beginPath(); disc(c, 0, 0, 2.7); c.fill(); } },
    { name: "milk", color: "#f1ebde", deep: "#a59d8b", lit: "#ffffff", ink: "#2b2822", draw(c) { // a star of the Milky Way
      for (let i = 0; i < 8; i++) { const r = i % 2 ? 3.4 : 11; c[i ? "lineTo" : "moveTo"](r * Math.sin((i * TAU) / 8), -r * Math.cos((i * TAU) / 8)); } c.closePath(); c.fill(); } },
    { name: "ambrosia", color: "#7f5ad8", deep: "#41278a", lit: "#b59bff", ink: "#f7f1ff", draw(c) { // a cup with two handles
      c.moveTo(-7, -8); c.lineTo(7, -8); c.bezierCurveTo(7, 0, 4, 3, 1.6, 3.6); c.lineTo(1.6, 7); c.lineTo(5.5, 9.6); c.lineTo(-5.5, 9.6); c.lineTo(-1.6, 7); c.lineTo(-1.6, 3.6); c.bezierCurveTo(-4, 3, -7, 0, -7, -8); c.fill();
      c.beginPath(); c.lineWidth = 2; c.moveTo(-7, -6); c.bezierCurveTo(-12, -7, -11, 0, -5.5, -.5); c.moveTo(7, -6); c.bezierCurveTo(12, -7, 11, 0, 5.5, -.5); c.stroke(); } },
    { name: "dew", color: "#45c1ad", deep: "#17695d", lit: "#93efdf", ink: "#03211c", draw(c) { // a drop
      c.moveTo(0, -11); c.bezierCurveTo(3, -5, 7.5, -1, 7.5, 3.6); c.arc(0, 3.6, 7.5, 0, Math.PI); c.bezierCurveTo(-7.5, -1, -3, -5, 0, -11); c.fill(); } },
  ];
  const kept = new Map();
  /** Draw liquid `i`'s symbol `size` px wide at x,y, in its ink or in `ink`. */
  function symbol(ctx, i, x, y, size, { alpha = 1, ink = null } = {}) {
    if (size < 1 || alpha <= 0) return;
    const color = ink ?? LIQUIDS[i].ink, px = 160, key = `${i}${color}`;
    let img = kept.get(key);
    if (!img) {
      img = document.createElement("canvas"); img.width = img.height = px;
      const c = img.getContext("2d");
      c.translate(px / 2, px / 2); c.scale(px / 26, px / 26);
      c.fillStyle = c.strokeStyle = color; c.lineCap = c.lineJoin = "round"; c.beginPath();
      LIQUIDS[i].draw(c);
      kept.set(key, img);
    }
    ctx.globalAlpha *= alpha;
    ctx.drawImage(img, x - size / 2, y - size / 2, size, size);
    ctx.globalAlpha /= alpha;
  }
  globalThis.LIQUIDS = LIQUIDS;
  globalThis.symbol = symbol;
})();
