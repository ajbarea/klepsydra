// The calendar of the daily boards (#1313): a month as a tablet of clay with a hole for each day, as a Greek parapegma had
// them (https://www.attalus.org/docs/seg/s55_1264bis.html), beside the vessel that its solves fill, and the year's twelve
// vessels on a shelf. What is solved it asks of days.js; the vessels are vessels.js's. It takes no time while it is not shown.
import { setOff } from "../dom.js";
import { setTip } from "../tips.js";
import { FIRST, dayAfter, daysIn, monthAfter, monthOf, newestOpen, partsOf, weekdayOf } from "./days.js";
import { LIQUIDS } from "./liquids.js";
import { createFestival } from "./festival.js";
import { NAMES, many, medalFor, medalIcon } from "./medals.js";
import { createScroll } from "./scroll.js";
import { PRIZE, VESSELS, drawVessel, heightOf } from "./vessels.js";

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const WEEK = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
export const monthName = (month) => MONTHS[(month % 100) - 1];
const yearOf = (month) => Math.floor(month / 100);
/** "January 5". */
export const nameOf = (day) => `${monthName(monthOf(day))} ${day % 100}`;
/** "Jan 5": what the tab says of a board that is not today's. */
export const shortName = (day) => `${monthName(monthOf(day)).slice(0, 3)} ${day % 100}`;
/** In the place of what is said of a day, while the database gives nothing. */
const UNREAD = "The days kept here could not be read. klepsydra looks for them again each time you come back.";
const FIRST_DROP = "Each day you solve fills it a little."; // in the place of what an empty vessel was for
const EAGER = 500; // ms: a second press this soon after the one that opened the calendar was meant for that one
const SWIPE = 48; // px to the side that turn the page
/** Seconds: a solved day's drop falls, the liquid rises, and its surface comes to rest. */
const FALL = 0.42;
const RISE = 0.7;
const REST = 1.9;

/**
 * The calendar for the frame `box` (its `el`, `button`, `say`, `still`, `sound`, `beat`, `cast`): `days` has the solves, `today()` is the day now, `begun(day)` whether
 * a board of it is half played, `graded()` whether medals are shown, `light()` the scheme, `open(day, how)` opens a board: "play", "see" or "anew".
 */
export function createCalendar({ el, button, say, still, sound, beat, cast, days, today, begun, graded, light, open }) {
  let month = monthOf(FIRST);
  let day = FIRST; // the one picked
  let moved = false; // the player has picked it
  let looked = 0; // the day it was opened last
  let told = null; // { day, text, holds }: said in the place of what there is to say of that day, or of the next one seen
  let drawn = ""; // what the month on screen was made from, and the shelf
  let shelved = "";
  let fresh = null; // a day just solved, whose drop is still to fall
  let fall = null; // the one on screen: { day, t0 }
  let held = null; // the month whose last drop waits for its finish to begin
  let on = 0; // the month whose vessel has the Tab key on the shelf
  let comes = 0; // until when a press still belongs to what opened the calendar: a finish is about to begin
  let asking = false; // whether a finish waits for the database to say that it may begin
  let acts = 0; // counts what the player turns to
  let skipping = false; // the press that skipped a show is not over: its click opens nothing
  let raf = 0;
  let clock = 0;
  let pressed = null;
  let swiped = false;

  // ------------------------------------------------------------ the parts
  const arrow = (to, words, act) => {
    const b = button(`box-turn is-${to}`, "", act);
    b.setAttribute("aria-label", words);
    setTip(b, words);
    return b;
  };
  const before = arrow("before", "Month before", () => leaf(-1));
  const after = arrow("after", "Month after", () => leaf(1));
  const title = el("h3", "box-month");
  title.id = "box-month";
  const count = el("span", "box-count");
  const body = el("tbody");
  const names = WEEK.map((w) => {
    const th = el("th", "", w[0]);
    th.scope = "col";
    th.abbr = w;
    return th;
  });
  const grid = el("table", "box-grid", el("thead", "", el("tr", "", ...names)), body);
  grid.setAttribute("role", "grid");
  grid.setAttribute("aria-labelledby", title.id);
  const tablet = el("div", "box-tablet", el("div", "box-page", before, title, count, after), grid);
  const picture = el("canvas");
  const holder = el("div", "box-pot", picture);
  holder.setAttribute("role", "img");
  const pot = el("h4", "box-pot-name");
  const use = el("p", "box-use");
  const date = el("strong");
  const detail = el("span");
  detail.id = "box-detail";
  const year = button("box-act", "The year", () => shelf());
  const anew = button("box-act", "", () => start("anew"));
  const go = button("box-go", "", () => start());
  const row = el("div", "box-pick", el("p", "box-date", date, detail), el("div", "box-row", year, anew, go));
  const one = el("div", "box-one", el("div", "box-vase", holder, el("div", "", pot, use)), tablet, row);

  const earlier = arrow("before", "Year before", () => shelf(yearOf(month) - 1));
  const later = arrow("after", "Year after", () => shelf(yearOf(month) + 1));
  const number = el("h3", "box-month");
  const twelve = el("ol", "box-twelve");
  const all = el("div", "box-shelf", el("div", "box-page", earlier, number, later), twelve);
  all.hidden = true;
  const festival = createFestival({ el, button, say, still, sound, beat, light, cast });
  const page = el("div", "box-days", one, all, festival.page);
  page.hidden = true;
  const scroll = createScroll({ el, button, still, host: page });

  // ------------------------------------------------------------ what there is
  const may = (d) => d <= today() || days.solved(d);
  /** The last month to turn to: the present one, or a later one that has a solve, for who has flown west. */
  const last = () => monthOf(Math.max(today(), days.last));
  /** The months from the first one to the last are all there is. */
  const within = (m) => Math.min(Math.max(m, monthOf(FIRST)), last());
  function medalOf(d) {
    const { moves, fewest } = days.get(d) ?? {};
    return graded() && moves && fewest ? medalFor(moves, fewest) : null;
  }
  const solvedIn = (m) => `${days.count(m)} of ${daysIn(m)}`;
  /** What the strip says of the picked day. */
  function wordsOf(d) {
    const r = days.get(d);
    if (!r && days.lost) return UNREAD;
    if (!r) return d > today() ? "Opens on its day." : begun(d) ? "Half played." : d === today() ? "Today" : "";
    const medal = medalOf(d);
    const hints = r.hints ? `, ${r.hints === 1 ? "a hint" : `${r.hints} hints`} among them` : "";
    const then = r.on && r.on !== d;
    const how = r.moves ? `${medal ? `${NAMES[medal]}: ` : then ? "" : "Solved in "}${many(r.moves, "pour")}${hints}.` : "Solved.";
    const perfect = r.moves > r.fewest && r.fewest ? ` ${r.fewest} is perfect.` : "";
    const on = begun(d) ? " Half played anew." : d === today() && newestOpen(days, d, monthOf(d) * 100 + 1) === null && newestOpen(days, d) !== null ? " Earlier months are open, too." : then ? ` Solved ${nameOf(r.on).replace(" ", "\u00a0")}${partsOf(r.on)[0] === partsOf(d)[0] ? "" : `, ${partsOf(r.on)[0]}`}.` : "";
    return how + perfect + on + (days.owes(d, "solve") ? " Not saved yet." : "");
  }

  // ------------------------------------------------------------ the month
  function cell(d) {
    const solved = days.solved(d);
    const medal = medalOf(d);
    const b = button("box-date-of", "", () => {
      if (swiped) return;
      if (d === day) start();
      else {
        choose(d);
        say(detail.textContent);
      }
    });
    const mark = medal ? medalIcon(medal, 30) : el("span", `box-hole${solved ? " is-full" : begun(d) ? " is-half" : ""}`);
    b.append(el("span", "", String(d % 100)), mark);
    b.dataset.day = d;
    b.setAttribute("aria-label", `${nameOf(d)}${d === today() ? ", today" : ""}${solved ? `, solved${medal ? `, ${NAMES[medal]}` : ""}${begun(d) ? ", half played anew" : ""}` : d > today() ? ", not open yet" : begun(d) ? ", half played" : ""}`);
    if (d === today()) b.setAttribute("aria-current", "date");
    b.classList.toggle("is-later", !may(d));
    const td = el("td", "", b);
    td.setAttribute("role", "gridcell");
    return td;
  }
  /** Draw the month as it stands now. */
  function draw() {
    const focus = body.contains(document.activeElement);
    const n = daysIn(month);
    const { name, use: what } = VESSELS[(month % 100) - 1];
    title.textContent = `${monthName(month)} ${yearOf(month)}`;
    count.textContent = solvedIn(month);
    pot.textContent = name;
    use.textContent = days.count(month) ? what : FIRST_DROP;
    holder.setAttribute("aria-label", `${name}, ${solvedIn(month)} days in it`);
    setOff(before, month <= monthOf(FIRST));
    setOff(after, month >= last());
    const cells = Array.from({ length: weekdayOf(month * 100 + 1) }, () => el("td"));
    for (let d = 1; d <= n; d += 1) cells.push(cell(month * 100 + d));
    while (cells.length % 7) cells.push(el("td"));
    const from = [month, ...cells.map((td) => `${td.firstChild?.ariaLabel}${td.firstChild?.className}`)].join();
    if (from !== drawn) { // else the days stay: one may be under a press, which brings the window back and has it look again
      drawn = from;
      body.replaceChildren(...Array.from({ length: cells.length / 7 }, (_, i) => el("tr", "", ...cells.slice(i * 7, i * 7 + 7))));
      grid.style.setProperty("--weeks", cells.length / 7);
    }
    for (const b of body.querySelectorAll("button")) b.classList.toggle("is-new", fall?.day === Number(b.dataset.day));
    mark();
    if (focus) body.querySelector("[tabindex='0']")?.focus();
    paint();
  }
  /** Show which day is picked, and what can be done with it. */
  function mark() {
    for (const b of body.querySelectorAll("button")) {
      const on = Number(b.dataset.day) === day;
      b.parentNode.setAttribute("aria-selected", String(on));
      b.tabIndex = on ? 0 : -1;
      if (on) b.setAttribute("aria-describedby", detail.id);
      else b.removeAttribute("aria-describedby");
    }
    if (told && !told.holds()) told = null;
    if (told) told.day ??= day;
    const r = days.get(day);
    const half = begun(day);
    date.textContent = nameOf(day);
    detail.textContent = told?.day === day ? told.text : wordsOf(day);
    go.textContent = r?.way ? "See it again" : half ? "Go on" : r ? "Play anew" : "Play";
    anew.textContent = half ? "Go on" : "Play anew";
    anew.hidden = !r?.way;
    setOff(go, !may(day));
  }
  function choose(d) {
    acts += 1;
    moved = true;
    told = null;
    day = d;
    if (monthOf(d) !== month) {
      fall = null;
      month = monthOf(d);
      draw();
    } else mark();
  }
  /** Turn `by` months, to the same day of that one, or to its last. */
  function turn(by) {
    const to = within(monthAfter(month, by));
    if (to === month) return;
    const same = to * 100 + Math.min(day % 100, daysIn(to));
    choose(may(same) ? same : dayFor(to));
    say(`${title.textContent}, ${count.textContent}.`);
  }
  /** Turn `by` months with a finger or the pointer, to the day to play there. */
  function leaf(by) {
    const to = within(monthAfter(month, by));
    if (to === month) return;
    choose(dayFor(to));
    say(`${title.textContent}, ${count.textContent}. ${nameOf(day)}.`);
  }
  function start(how = null) {
    if (!may(day)) {
      say(`${nameOf(day)} opens on its day.`);
      return;
    }
    const r = days.get(day);
    open(day, begun(day) && (how || !r?.way) ? "play" : how ?? (r?.way ? "see" : r ? "anew" : "play"));
  }

  // ------------------------------------------------------------ the year
  /** Put the shelf up, at `y`, and say so; or draw it `again`. */
  function shelf(y = yearOf(month), again = false) {
    const at = y === yearOf(month) ? month : within(y * 100 + (month % 100));
    if (yearOf(at) !== y) return;
    month = at;
    moved = true;
    acts += !again;
    if (monthOf(day) !== month) day = month * 100 + Math.min(day % 100, daysIn(month));
    fall = null;
    const focus = all.hidden || twelve.contains(document.activeElement);
    one.hidden = true;
    all.hidden = false;
    number.textContent = String(y);
    setOff(earlier, y <= yearOf(monthOf(FIRST)));
    setOff(later, y >= yearOf(last()));
    const from = [y, last(), ...VESSELS.map((_, i) => [days.count(y * 100 + i + 1), days.begunWith(y * 100 + i + 1)]), days.begunWith(y)].join();
    if (from !== shelved) twelve.replaceChildren(...[...VESSELS.map((v, i) => {
      const m = y * 100 + i + 1;
      const n = m <= last() ? days.count(m) : 0;
      const b = button("box-vessel", "", () => swiped || fromShelf(m));
      const whole = n > 0 && days.full(m);
      b.append(el("canvas"), el("strong", "", MONTHS[i]), el("span", "", whole ? "" : n ? solvedIn(m) : v.name));
      b.dataset.month = m;
      b.setAttribute("aria-label", `${MONTHS[i]}, ${v.name}${n ? `, ${solvedIn(m)}` : ""}`);
      setOff(b, m > last());
      return el("li", "", b, ...(whole ? [replay(m, "See it brim")] : []));
    }), prizeOf(y)]);
    shelved = from; // as the days of a month, they stay while nothing of them has changed
    on = month;
    rove();
    paintShelf();
    if (focus && shown === null) twelve.querySelector("[data-month][tabindex='0']").focus({ preventScroll: true });
    if (!again) say(`The vessels of ${y}.`);
  }
  /** The button that sees the finish of `of` again: a month's under its vessel, a year's under the amphora. `words` say what there is to see; "See it again" is what a day of the calendar says. */
  function replay(of, words) {
    const b = button("box-again", words, () => swiped || celebrate(of, true));
    b.dataset.of = of;
    b.setAttribute("aria-label", `${words}${days.begunWith(of) ? " again" : ""}: ${of < 10_000 ? of : monthName(of)}`);
    return b;
  }
  /** The prize amphora of `y`, among the twelve: empty until all of them are full. */
  function prizeOf(y) {
    const won = days.full(y);
    const inside = [el("canvas"), el("strong", "", "Prize amphora"), el("span", "", won ? "" : "For all twelve")];
    if (!won) {
      const li = el("li", "box-prize", el("div", "", ...inside));
      li.firstChild.dataset.year = y;
      return li;
    }
    const b = button("", "", () => swiped || unroll());
    b.append(...inside);
    b.dataset.year = y;
    b.setAttribute("aria-label", `Prize amphora of ${y}`);
    return el("li", "box-prize is-won", b, replay(y, "See them pour"));
  }
  /** One vessel has the Tab key, and the button under it. */
  function rove() {
    for (const b of twelve.querySelectorAll("[data-month], [data-of]")) b.tabIndex = Number(b.dataset.month ?? b.dataset.of) === on || b.dataset.of < 10_000 ? 0 : -1;
  }
  const potOf = (b) => b.querySelector("canvas");
  function paintShelf() {
    for (const b of twelve.querySelectorAll("[data-month], [data-year]")) {
      const m = Number(b.dataset.month);
      const c = potOf(b);
      const { width: w, height: h } = c.getBoundingClientRect();
      if (!w) continue;
      const g = ready(c, w, h);
      if (away(m || PRIZE)) continue; // it is in the show
      if (m) drawVessel(g, (m % 100) - 1, { x: 3, y: 3, w: w - 6, h: h - 6 }, { up: m <= last() ? heightOf(days.count(m), daysIn(m)) : 0, light: light() });
      else {
        const y = Number(b.dataset.year);
        const won = days.full(y) && days.due(y) !== y; // as long as its finish is to come, there is nothing in it yet
        drawVessel(g, PRIZE, { x: 3, y: 3, w: w - 6, h: h - 6 }, { up: Number(won), light: light(), gold: won, sign: b.dataset.year });
      }
    }
  }
  function fromShelf(m) {
    all.hidden = true;
    one.hidden = false;
    if (m !== month || monthOf(day) !== m) day = dayFor(m);
    month = m;
    draw();
    go.focus({ preventScroll: true });
    say(`${title.textContent}, ${count.textContent}.`);
  }

  // ------------------------------------------------------------ the finishes
  let shown = null; // the month or the year whose finish is on
  /** Whether vessel `m` of the shelf (202701, or `PRIZE`) is in the show, and not on it. */
  const away = (m) => shown !== null && (shown < 10_000 || shown === m);
  /** Where the picture in `c` has its vessel, on the page. */
  const spotOf = (c, over = 3, edge = 3) => {
    const { x, y, width, height } = c.getBoundingClientRect();
    return { x: x + edge, y: y + over, w: width - 2 * edge, h: height - over - edge };
  };
  /** Whether the player would see a finish: no other one is on, no scroll and no list of keys lies over it, nobody waits on them, and the window is not hidden. */
  const clear = () => shown === null && !scroll.shown && !page.inert && page.checkVisibility() && !document.hidden && [...document.querySelectorAll("dialog:modal")].every((d) => d.contains(page));
  /** Begin the finish that is owed, if one is. */
  function more() {
    const owed = days.due();
    if (owed !== null && clear()) celebrate(owed);
  }
  /** Begin the finish `of` a month or a year: one that is owed, which only one window may, or one that is seen `again`, or asked for the first time. */
  async function celebrate(of, again = false) {
    if (!clear() || (asking && !again)) return;
    acts += 1;
    if (!again) {
      if (of >= 10_000) held = of;
      asking = true;
      const ours = await days.begin(of, more); // it may take seconds: whatever the player turned to meanwhile, it begins there
      asking = false;
      if (!ours || !clear()) {
        if (ours) days.release(of);
        held = null;
        repaint();
        if (days.due() !== of) setTimeout(more, 1000); // seen elsewhere: if its year is owed, the window that showed the month goes on to it first
        return;
      }
    }
    const y = of < 10_000 ? of : yearOf(of);
    const pot = !again && of >= 10_000 && !one.hidden; // it begins where the calendar has it
    if (of >= 10_000) [month, day] = [of, monthOf(day) === of ? day : dayFor(of)];
    fall = null;
    shown = of;
    shelf(y, true);
    one.hidden = !pot;
    page.classList.add("is-feast");
    page.classList.remove("is-home");
    const places = () => [...twelve.querySelectorAll("[data-month], [data-year]")].map((b) => spotOf(potOf(b)));
    const own = () => spotOf(potOf(twelve.querySelector(`[data-month='${of}']`)));
    const n = of < 10_000 ? 0 : daysIn(of);
    const { name } = VESSELS[(of % 100) - 1] ?? {};
    festival.begin({
      of, again, days: n,
      title: n ? `${monthName(of)} ${y}` : String(of),
      line: n ? `${name}, full to the brim, all ${n} days.` : "Twelve vessels, one prize.",
      from: n ? (pot ? () => spotOf(picture, headroom(picture.getBoundingClientRect().height), 4) : own) : places,
      to: n ? own : places,
      onShown: () => again || days.shown(of),
      onTold: () => days.seen(of),
      onHome: () => page.classList.add("is-home"),
      done() {
        days.seen(of);
        days.release(of);
        acts += 1;
        const now = acts;
        quiet();
        shelf(y, true);
        const at = n ? twelve.querySelector(`[data-month='${of}']`) : twelve.querySelector("[data-year]");
        at.focus({ preventScroll: true });
        setTimeout(() => acts === now && more(), 500); // and with its month, the year
      },
    });
    say(n ? `${monthName(of)} ${y} is full, all ${n} days. The ${name.toLowerCase()} brims over, and goes to its place on the shelf.` : `All twelve vessels of ${y} are full. They pour together into the prize amphora, and it runs over with gold.`);
  }
  /** The show is over, or is taken away: the shelf is what is there. */
  function quiet() {
    shown = held = null;
    page.classList.remove("is-feast", "is-home");
    one.hidden = true;
    all.hidden = false;
  }
  /** Take the show away, if one is on. One that had shown little is owed once more. */
  function halt() {
    if (!festival.on) return;
    days.release(shown);
    festival.stop();
    quiet();
  }
  function unroll() {
    const b = twelve.querySelector("[data-year]");
    all.inert = true;
    scroll.open(spotOf(potOf(b)), (left) => {
      all.inert = false;
      if (left) return;
      b.focus({ preventScroll: true });
      more(); // a second press may have opened it before the year began
    });
  }
  /** The day to begin with in `m`: the newest that is not solved, else the last there is. */
  const dayFor = (m) => newestOpen(days, Math.min(today(), m * 100 + daysIn(m)), m * 100 + 1) ?? Math.min(Math.max(today(), days.last), m * 100 + daysIn(m));

  /** The day after `d` in its month that is not solved yet, else the nearest one before it; `d` itself when its month has none. */
  function nextTo(d) {
    const m = monthOf(d);
    const end = Math.min(today(), m * 100 + daysIn(m));
    for (let n = d + 1; n <= end; n += 1) if (!days.solved(n)) return n;
    return newestOpen(days, Math.min(d, end), m * 100 + 1) ?? d;
  }

  // ------------------------------------------------------------ the picture
  function ready(c, w, h) {
    const dpr = Math.min(devicePixelRatio || 1, 2);
    c.width = Math.round(w * dpr);
    c.height = Math.round(h * dpr);
    const g = c.getContext("2d");
    g.scale(dpr, dpr);
    return g;
  }
  const headroom = (h) => Math.min(46, h * 0.14); // for the drop over the mouth
  function paint() {
    cancelAnimationFrame(raf);
    const { width: w, height: h } = holder.getBoundingClientRect();
    if (!w || !h) return;
    const g = ready(picture, w, h);
    const n = daysIn(month);
    const s = fall ? (performance.now() - fall.t0) / 1000 : REST;
    const rise = Math.min(1, Math.max(0, (s - FALL) / RISE));
    const at = days.count(month) - (held === month ? 1 : fall ? 1 - rise * (2 - rise) : 0);
    const wave = s < FALL ? 0 : Math.max(0, 1 - (s - FALL) / (REST - FALL)) ** 2;
    const top = headroom(h);
    const { surface } = drawVessel(g, (month % 100) - 1, { x: 4, y: top, w: w - 8, h: h - top - 4 }, { up: heightOf(at, n), days: n, light: light(), wave, t: s });
    if (s < FALL) drop(g, surface.x, 8 + (surface.y - 8) * (s / FALL) ** 2, Math.max(5, h * 0.016));
    if (s < REST) raf = requestAnimationFrame(paint);
    else fall = null;
  }
  function drop(g, x, y, r) {
    const { color, lit } = LIQUIDS[VESSELS[(month % 100) - 1].liquid];
    g.beginPath();
    g.moveTo(x, y - r * 2.4);
    g.bezierCurveTo(x + r * 0.3, y - r * 1.3, x + r, y - r * 0.7, x + r, y);
    g.arc(x, y, r, 0, Math.PI);
    g.bezierCurveTo(x - r, y - r * 0.7, x - r * 0.3, y - r * 1.3, x, y - r * 2.4);
    g.fillStyle = color;
    g.fill();
    g.strokeStyle = lit;
    g.lineWidth = Math.max(1, r * 0.22);
    g.stroke();
  }
  /** Draw again what is on screen. */
  function repaint() {
    if (page.hidden) return;
    festival.repaint();
    if (!all.hidden) paintShelf();
    if (!one.hidden) paint();
  }
  new ResizeObserver(repaint).observe(holder);
  new ResizeObserver(repaint).observe(twelve);

  // ------------------------------------------------------------ the day changes
  /** Look at the date and the solves again, now and at the next midnight. A page that slept through it looks when it is back (`look`). */
  function refresh() {
    clearTimeout(clock);
    if (!page.checkVisibility()) return; // the box may be shut over it
    const now = new Date();
    clock = setTimeout(refresh, Math.max(1000, new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1) - now + 200));
    if (shown !== null) return; // it looks when the show is over
    if (!moved) aim();
    month = within(month);
    if (monthOf(day) !== month) day = dayFor(month);
    if (!one.hidden) draw();
    else shelf(yearOf(month), true);
  }
  function look() {
    if (page.checkVisibility() && !document.hidden) days.read().then(refresh).then(more);
  }
  document.addEventListener("visibilitychange", look);
  document.addEventListener("close", () => more(), true); // what lay over it is gone: the event does not bubble
  /** A window that is left lets go of a finish that had not shown its name. One that is closed or reloaded does so by itself. */
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) more();
    else if (festival.on && days.lent(shown)) halt();
  });
  window.addEventListener("focus", look);
  /** Nothing of it runs on: it was put away, or the box was shut on it. */
  function rest() {
    acts += 1;
    halt();
    scroll.close(true);
    cancelAnimationFrame(raf);
    clearTimeout(clock);
    fall = null;
  }
  /** Pick the day to begin with, in this month: a solved today is seen where it was won, and the other months are one tap away. */
  function aim() {
    month = monthOf(today());
    day = dayFor(month);
    moved = false;
  }

  // ------------------------------------------------------------ the keys and the finger
  const STEPS = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 };
  /** The keys of a date grid (https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/examples/datepicker-dialog/), from the way on, too. Returns whether `e` is one. */
  function key(e) {
    if (e.ctrlKey || e.altKey || e.metaKey || festival.on || scroll.shown) return false;
    const months = { PageUp: -1, PageDown: 1 }[e.key];
    if (one.hidden) return months ? (shelf(yearOf(month) + months), true) : along(e.key);
    const at = weekdayOf(day);
    const by = STEPS[e.key] ?? { Home: -at, End: 6 - at }[e.key];
    if (by === undefined && !months) return false;
    if (months) turn(months * (e.shiftKey ? 12 : 1));
    else {
      const to = dayAfter(day, by);
      if (to >= FIRST && monthOf(to) <= last()) choose(to);
    }
    body.querySelector("[tabindex='0']").focus();
    return true;
  }
  /** An arrow key on the shelf goes to the next vessel, or the one under it. */
  function along(to) {
    const list = [...twelve.querySelectorAll("[data-month]")];
    const at = list.findIndex((b) => Number(b.dataset.month) === on);
    const top = (b) => b.getBoundingClientRect().top;
    const wide = list.filter((b) => top(b) === top(list[0])).length;
    const by = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -wide, ArrowDown: wide }[to];
    if (!by) return false;
    const next = list[at + by];
    if (next) on = Number(next.dataset.month);
    rove();
    (next ?? list[at]).focus();
    return true;
  }
  page.addEventListener("click", (e) => {
    const eager = performance.now() < comes;
    if (!eager && (!skipping || !e.detail)) return; // a key's has no count
    if (!eager) skipping = false;
    e.stopPropagation();
  }, true);
  page.addEventListener("pointerdown", (e) => {
    swiped = false;
    if (e.isPrimary) pressed = { x: e.clientX, y: e.clientY };
  });
  page.addEventListener("pointerup", (e) => {
    if (!pressed || !e.isPrimary || skipping || scroll.shown || festival.on) return;
    const [x, y] = [e.clientX - pressed.x, e.clientY - pressed.y];
    pressed = null;
    if (e.pointerType === "mouse" || Math.abs(x) < SWIPE || Math.abs(x) < 1.5 * Math.abs(y)) return;
    swiped = true; // the click of this touch, if one comes, picks nothing
    setTimeout(() => (swiped = false), 60);
    const by = x < 0 ? 1 : -1;
    if (one.hidden) shelf(yearOf(month) + by);
    else leaf(by);
  });
  page.addEventListener("pointercancel", () => (pressed = null));

  return {
    page,
    get shown() {
      return !page.hidden;
    },
    /** Where the keys begin: the way on. */
    get home() {
      return festival.on ? festival.home : scroll.shown ? scroll.home : one.hidden ? twelve.querySelector("[data-month][tabindex='0']") : go;
    },
    /** `d` was just solved for the first time: its drop falls when the calendar is next seen. */
    filled(d) {
      fresh = d;
    },
    /** Show the month of `at`, with that day picked; or of the day just solved, with the next one to play; or the month that was looked at last today; or this one. */
    show(at = null) {
      page.hidden = false;
      one.hidden = false;
      all.hidden = true;
      const from = at !== null && may(at) ? at : fresh;
      const owed = clear() ? days.due(from === null ? null : monthOf(from)) : null;
      if (owed >= 10_000) {
        month = owed;
        day = monthOf(from ?? 0) === owed ? nextTo(from) : dayFor(owed);
        moved = true;
      } else if (from !== null) {
        month = monthOf(from);
        day = fresh === from ? nextTo(from) : from;
        moved = true;
      } else if (!moved || looked !== today()) aim();
      looked = today();
      if (page.checkVisibility()) { // else the box was shut meanwhile, and the drop waits for it to open
        if (fresh !== null && monthOf(fresh) === month && !still() && owed !== month) {
          fall = { day: fresh, t0: performance.now() };
          sound.full(Math.ceil((days.count(month) / daysIn(month)) * 5), 5);
        }
        fresh = null;
      }
      held = owed >= 10_000 ? owed : null;
      refresh();
      say(`${title.textContent}, ${count.textContent}. ${nameOf(day)}. ${detail.textContent}`);
      if (owed !== null) {
        comes = performance.now() + EAGER;
        celebrate(owed);
      }
      const was = acts;
      days.read().then(() => { // another window may have had the days that were missing
        if (held === null && acts === was) more();
      });
    },
    /** Back to this month, from wherever it is. */
    now() {
      if (performance.now() < comes) return;
      festival.hurry();
      if (festival.on) return; // the press belonged to what opened it
      scroll.close(true);
      acts += 1;
      fall = null;
      one.hidden = false;
      all.hidden = true;
      aim();
      refresh();
      say(`${title.textContent}, ${count.textContent}. ${nameOf(day)}. ${detail.textContent}`);
      more();
    },
    hide() {
      page.hidden = true;
      told = null;
      rest();
    },
    rest,
    /** A finish is on: every key and every press skips it. */
    get busy() {
      return festival.on;
    },
    /** A press or a key. One that is a press has its click swallowed, if it skipped something. */
    hurry(press = false) {
      skipping = false;
      if (!festival.on) return;
      festival.hurry();
      skipping = press && !festival.on;
      if (skipping) for (const end of ["pointerup", "pointercancel"]) page.addEventListener(end, () => setTimeout(() => (skipping = false), 60), { once: true });
    },
    /** It is looked at again, after a pause: what was taken away begins anew. */
    wake() {
      refresh();
      more();
    },
    refresh,
    repaint,
    key,
    /** From the shelf back to the month; false when the month is what is shown. */
    back() {
      if (festival.on) festival.skip();
      else if (scroll.shown) scroll.close();
      else if (one.hidden) fromShelf(month);
      else return false;
      return true;
    },
    /** `text` in the place of what is said of the day, until another one is picked. */
    tell(text, holds = () => true) {
      told = { day: one.hidden ? null : day, text, holds }; // over the year, it waits for the month
      if (!one.hidden) detail.textContent = text;
      say(text);
    },
  };
}
