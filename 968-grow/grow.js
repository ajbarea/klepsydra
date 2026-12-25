([n, want, share = 0.7]) => {
  const wall = document.getElementById("wall");
  const was = [...wall.querySelectorAll(":scope > .card")];
  const at = wall.getBoundingClientRect().top;
  const top = Math.max(0, ...[...document.querySelectorAll("#main > *, body > *")].filter((e) => e !== wall && !e.contains(wall) && e.checkVisibility() && getComputedStyle(e).position !== "fixed").map((e) => e.getBoundingClientRect()).filter((r) => r.height && r.bottom <= at + 4).map((r) => r.bottom));
  const pad = parseFloat(getComputedStyle(wall).paddingLeft) || 20;
  const W = innerWidth - 2 * pad, H = innerHeight - Math.round(top) - 50;
  const text = (el, s) => el.querySelector(s)?.textContent.trim() ?? "";
  const lead = was.find((c) => c.classList.contains("orchestrator")), workers = was.filter((c) => c !== lead), count = was.length;
  const make = (tag, cls, txt) => { const e = document.createElement(tag); if (cls) e.className = cls; if (txt !== undefined) e.textContent = txt; return e; };

  // One worker's cell: the largest figure that reaches the base and leaves the words their room.
  const size = (w, h, over) => {
    const b = Math.min(1.35, Math.max(1, h / 330)), tall = h - 42 * b, reach = (tall + over) * 9 / 16;
    const high = h > w * 1.35; // a cell taller than wide: the words above, the figure under them
    if (high) { const fw = Math.min(w * 0.72, tall * 0.6 * 9 / 16); return { b, tall, high, fw, room: w, stand: true }; }
    const stand = reach > w * 0.46, fw = stand ? w * 0.46 : Math.max(reach, Math.min(w * 0.42, reach / 0.7));
    return { b, tall, high, fw, room: w - fw, stand };
  };
  // Every column count: no hole, since the orchestrator spans the spare cells. The best has the largest worker figure.
  const tries = [];
  const most = Math.max(1, Math.min(count, Math.floor((W + 22) / (420 + 22))));
  for (let c = Math.min(2, most); c <= most; c++) { // two columns wherever two cards fit
    const r = Math.ceil(count / c), span = 1 + c * r - count;
    const over = Math.min(64, Math.max(26, H / r * 0.15)), gx = 22, gy = over + 10;
    const h = (H - over - 12 - (r - 1) * gy) / r, w = (W - (c - 1) * gx) / c, z = size(w, h, over);
    tries.push({ c, r, span, over, gx, gy, w, h, z, ok: h >= 190 && z.room >= 210, score: z.fw });
  }
  let best = tries.filter((t) => t.ok).sort((a, b) => b.score - a.score)[0];
  const small = !best;
  if (small) best = tries.map((t) => { const gy = 10, h = (H - 26 - 12 - (t.r - 1) * gy) / t.r; return { ...t, over: 26, gy, gx: 12, h, w: (W - (t.c - 1) * 12) / t.c }; }).filter((t) => t.w >= 400).sort((a, b) => b.w * Math.min(b.h, 150) - a.w * Math.min(a.h, 150))[0];

  // Two in a wide window: he is the wider card, 3 to 2. Everywhere else every worker's cell is one size.
  const duo = count === 2 && !small && best.c === 2 && W > H * 1.4, leadW = duo ? (W - best.gx) * 0.6 : best.w;
  if (duo) { best.w = (W - best.gx) * 0.4; best.z = size(best.w, best.h, best.over); }
  const grow = make("div", `grow ${small ? "small" : ""}`);
  if (duo) grow.style.gridTemplateColumns = "3fr 2fr";
  for (const [k, v] of Object.entries({ "--H": `${H}px`, "--wall-pad": `${pad}px`, "--cols": best.c, "--span": best.span, "--over": `${Math.round(best.over)}px`, "--gx": `${best.gx}px`, "--gy": `${Math.round(best.gy)}px` })) grow.style.setProperty(k, v);

  function card(from, z, extra) {
    const m = make("article", `card m ${[...from.classList].filter((c) => /^tone-|^dim$/.test(c)).join(" ")} ${extra}`);
    m.style.cssText = from.style.cssText;
    for (const [k, v] of Object.entries({ "--fw": `${Math.round(z.fw)}px`, "--col": `${Math.round(z.fw * 0.95)}px`, "--b": z.b })) m.style.setProperty(k, v);
    const isLead = from === lead, tiny = small && !isLead;
    const words = make("div", "words"), who = isLead ? make("div", "who") : words;
    const jump = make("button", "jump", tiny ? "Open" : "Open terminal"), pill = from.querySelector(".pill").cloneNode(true);
    if (isLead) {
      const hall = make("div", "hall"); hall.append(make("i")); m.append(hall);
      const crest = make("p", "crest");
      crest.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 1.5 21 4.8v6.4c0 5.4-3.7 9.4-9 11.3-5.3-1.9-9-5.9-9-11.3V4.8z" fill="currentColor"/><path d="m12 5.6 1.75 3.9 4.25.45-3.2 2.85.95 4.2L12 14.85 8.25 17l.95-4.2L6 9.95l4.25-.45z" fill="var(--hall)"/></svg>Orchestrator';
      who.append(crest);
    }
    const name = make("h2", "name", text(from, ".name"));
    if (tiny) {
      const t = make("div", "sg-top"), f = make("img", "face"); f.src = from.querySelector(".face").src; pill.style.setProperty("--b", 1);
      t.append(f, name, pill, jump); m.append(t);
    } else who.append(name);
    who.append(make("p", "task", text(from, ".task")));
    if (!tiny) who.append(from.querySelector(".where").cloneNode(true));
    if (isLead) words.append(who);
    words.append(make("p", "news", text(from, ".error") || text(from, ".reply")));
    if (!tiny) {
      const art = make("div", `art ${z.stand ? "stand" : "cut"}`), img = make("img");
      const src = from.querySelector(".look .figure")?.getAttribute("src") ?? "";
      img.src = isLead ? "fleet/faces/kourai/hephaestus-idle.webp" : `fleet/faces/kourai/${(src.match(/([a-z]+)-(?:stand|figure|full|\d+)/) ?? [])[1]}-stand.webp`;
      art.append(img); m.append(art);
    }
    m.append(words);
    if (!tiny) {
      const base = make("div", "base"); base.append(pill);
      const ask = from.querySelector(".ask");
      if (ask && !ask.hidden) base.append(make("span", "asks", `${text(from, ".ask-lead")} ${text(from, ".ask-keep")}`));
      base.append(jump); m.append(base);
    }
    return m;
  }
  const a = 564 / 584;
  const block = (cols, rows) => {
    const lw = leadW * cols + best.gx * (cols - 1) - 18, lh = best.h * rows + best.gy * (rows - 1) - 18, lb = Math.min(1.35, Math.max(1, best.h / 330)), lt = lh - 42 * lb;
    if (duo) return { cols, rows, lw, lh, lb, high: false, wide: false, fh: Math.min(lt + best.over, lw * share / a) };
    const high = !small && lh > lw * (lw > 800 ? 0.6 : 0.9), wide = !high && lw > (small ? 700 : 1000);
    return { cols, rows, lw, lh, lb, high, wide, fh: high ? Math.min(lt * (lw > 800 ? 0.68 : 0.58), lw * (lw > 800 ? 0.5 : 0.94) / a) : Math.min(lt + best.over, (lw * (wide ? 0.42 : 0.44)) / a) };
  };
  const across = block(best.span, 1), down = best.span <= best.r ? block(1, best.span) : null;
  const wideWindow = W > H * 1.4; // a half-width window keeps him across the top, as drawn
  const his = want === "top" || !down || best.span === 1 ? across : want === "left" || (wideWindow && down.fh > across.fh) ? down : across;
  const { lw, lh, lb, high, wide, fh } = his;
  grow.style.setProperty("--span", his.cols); grow.style.setProperty("--fall", his.rows);
  const L = card(lead, { fw: fh * a, b: small ? 1 : lb, stand: true }, `chief ${wide ? "broad" : ""} ${high ? "upright" : ""} ${high && lw > 800 ? "pair" : ""} ${!high && !duo && !(wide && !small) ? "low" : ""} ${duo ? "beside" : ""}`);
  grow.append(L);
  const cards = workers.map((c) => card(c, small ? { fw: 0, b: 1 } : best.z, best.z.high && !small ? "upright" : ""));
  grow.append(...cards);
  wall.replaceWith(grow);
  for (const e of document.querySelectorAll("#queue-file, #done-strip, .lane, [class*=lane]")) if (!grow.contains(e)) e.style.display = "none";
  const q = make("div", "mock-queue"); q.innerHTML = "&#9656;&ensp;Fleet queue <span>4 waiting</span>"; grow.after(q);

  // The largest words at which every card of its kind holds all of them.
  const figure = (m) => (m === L ? fh : best.z.fw * 16 / 9);
  const over = (m) => {
    const w = m.querySelector(".words"), art = m.querySelector(".art"), news = m.querySelector(".news");
    if (m.matches(".pair")) return figure(m) > art.clientHeight || news.offsetHeight > art.clientHeight - 16 || news.scrollWidth > news.clientWidth + 1;
    return w.scrollHeight > w.clientHeight + 1 || w.scrollWidth > w.clientWidth + 1 || (m.matches(".upright") && figure(m) > art.clientHeight);
  };
  const fit = (set, from, least) => { let t = from; for (;; t -= 0.03) { for (const m of set) m.style.setProperty("--t", t); if (t - 0.03 < least || !set.some(over)) return +t.toFixed(2); } };
  // Never under 13.5 px: the branch leaves the cards first, then a message ends at a whole line.
  const least = 0.94, from = small ? 1.15 : Math.min(2.1, best.h / 175);
  const words = { workers: cards.length ? fit(cards, from, least) : null, lead: fit([L], small ? 1.2 : Math.min(high || wide ? 3 : 2.3, lh / (high ? 230 : 130)), least) };
  if (!small && cards.some(over)) { grow.classList.add("nobranch"); words.workers = fit(cards, from, least); }
  if (over(L)) { L.querySelector(".branch")?.remove(); words.lead = fit([L], small ? 1.2 : 2.3, least); }
  for (const m of [L, ...cards]) if (over(m)) { const p = m.querySelector(".news"); p.dataset.lines = ""; for (let n = 9; n >= 2 && over(m); n--) p.style.setProperty("--lines", n); }
  const box = (e) => { const r = e.getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)]; };
  return { top: Math.round(top), H, cols: best.c, rows: best.r, span: best.span, block: his === down ? 'left' : 'top', figures: { top: Math.round(across.fh), left: down && Math.round(down.fh) }, small, nobranch: grow.classList.contains('nobranch'), clamped: [L, ...cards].filter((m) => m.querySelector('[data-lines]')).map((m) => text(m, '.name')), words, leadCard: box(L), leadFig: [Math.round(fh * a), Math.round(fh)], card: cards[0] && box(cards[0]), fig: small ? null : [Math.round(best.z.fw), Math.round(best.z.fw * 16 / 9)],
    foot: Math.round(q.getBoundingClientRect().bottom), sideways: document.documentElement.scrollWidth - innerWidth, cut: [L, ...cards].filter(over).map((m) => text(m, ".name")), base: [L, ...cards].filter((m) => { const s = m.querySelector(".base"); return s && s.scrollWidth > s.clientWidth + 1; }).map((m) => text(m, ".name")) };
}
