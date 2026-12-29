// The settings page's live preview: a small copy of the desktop, the wall
// with its orchestrators and three workers over the meter, that answers each
// setting as it changes. It is decoration for the eye (aria-hidden): the row
// itself says what a screen reader needs. Everything moves by CSS transform
// and opacity (settings.css), and holds still under reduced motion; the
// characters' loops play by the wall's own rules (idle.js).

import { ORCHESTRATOR_FACES } from "./cast.js";
import { bothTones, identity } from "./model.js";
import { mark } from "./chipview.js";
import { showFace } from "./face.js";
import { hueOf } from "./palette.js";

/** The preview's workers: a keryx voice each, so a theme dresses them as it does a card. */
export const WORKERS = [
  { voice: "bf_alice", status: "working" },
  { voice: "am_puck", status: "needs" },
  { voice: "af_heart", status: "done" },
];
/** The Timeline in small: a river for each of the preview's characters, as Streams draws a day. */
const RIVERS = [
  [ORCHESTRATOR_FACES[0], "M4 14C40 4 60 24 100 14S170 6 210 15 260 10 282 14"],
  [ORCHESTRATOR_FACES[1], "M52 28C80 20 104 36 140 28S200 22 282 28"],
  ["bf_alice", "M92 41C120 33 150 50 190 41S250 36 282 41"],
  ["am_puck", "M24 53C50 46 74 60 112 53"],
  ["af_heart", "M150 58C176 50 200 66 236 58S262 54 282 58"],
];
const STATUS_WORD = { working: "Working", needs: "Needs you", done: "Done" };

/** What the preview shows before any row has been read: the app's defaults. */
export const START = {
  density: "comfortable",
  layout: "B",
  meter: true,
  compact: false,
  opacity: 85,
  voices: null,
  ping: false,
  phone: false,
  engine: "",
  chips: {}, // each account's part of the meter, by its row's id; none known: two made-up ones
};

/** Row id -> how its view changes the preview's state. A view with no value yet changes nothing. */
const READS = {
  // Auto shows full cards: three fit, as they would on the wall.
  card_density: (v) => ({ density: v === "compact" ? "compact" : "comfortable" }),
  needs_layout: (v) => ({ layout: v }),
  meter_shown: (v) => ({ meter: Boolean(v) }),
  compact: (v) => ({ compact: Boolean(v) }),
  gauge_opacity: (v) => ({ opacity: Number(v) }),
  voices_mode: (v) => ({ voices: v }),
  ping: (v) => ({ ping: Boolean(v) }),
  phone_wall: (_, view) => ({ phone: Boolean(view.running) }), // on but not running lights no phone
};

/** `state` after row `id` showed `view`; the same object when the row is not in the preview. */
export function stageState(state, id, view) {
  if (id === "new_session_default") {
    const picked = view.options?.find((o) => o.value === (view.value ?? ""));
    return picked ? { ...state, engine: view.value ? picked.label : (view.starts ?? "") } : state;
  }
  if ("chip" in view) {
    const { [id]: _, ...rest } = state.chips;
    return { ...state, chips: view.chip ? { ...state.chips, [id]: { ...view.chip, shown: Boolean(view.value) } } : rest };
  }
  const read = READS[id];
  // A mode no choice matches is a real answer (null: nobody can be told); other rows wait for a value.
  if (!read || view.value === undefined || (view.value === null && id !== "voices_mode")) return state;
  return { ...state, ...read(view.value, view) };
}

/** Whether the character of keryx voice `voice` speaks in `mode`. */
export const speaks = (mode, voice) => mode === "everyone" || (mode === "heph" && voice === ORCHESTRATOR_FACES[0]);

/**
 * Build the preview in `root`. `cast()` is the theme worn; `loop(slot, who, px)`
 * puts a character's idle loop in `slot` (the wall's own player) and says
 * whether it did. Returns { show(rowId, view), dress(), light(part) }.
 */
export function createStage({ root, cast, loop = () => false }) {
  let state = { ...START };
  let lit = null;
  let shades = null; // the palette last shown
  const doc = root.ownerDocument;
  root.setAttribute("aria-hidden", "true");
  root.innerHTML = `
    <div class="st-wall">
      <div class="st-bar"><span class="st-pill" data-part="needs">Needs you <b>1</b></span><span class="st-new" data-part="new">+<span class="st-list"><span class="st-engine"></span><i></i><i></i></span></span></div>
      <div class="st-heroes" data-part="cast voices">
        ${ORCHESTRATOR_FACES.map((v) => `<div class="st-hero" data-voice="${v}"><span class="st-body"><span class="st-waves"><i></i><i></i><i></i></span><span class="st-stand"></span></span><span class="st-name"></span></div>`).join("")}
      </div>
      <div class="st-cards" data-part="cards cast voices">
        ${WORKERS.map(({ voice, status }) => `<div class="st-card" data-voice="${voice}" data-status="${status}"><span class="st-face"><span class="st-waves"><i></i><i></i><i></i></span><img alt="" /></span><span class="st-who"><span class="st-name"></span><span class="st-line"></span></span><span class="st-tag">${STATUS_WORD[status]}</span></div>`).join("")}
      </div>
      <div class="st-needs" data-part="needs"><span class="st-needs-head">Needs you</span><span class="st-ask"></span><span class="st-ask short"></span><span class="st-ask"></span></div>
      <span class="st-ping" data-part="ping"><svg viewBox="0 0 24 24"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg></span>
    </div>
    <div class="st-streams" data-part="palette">
      <svg viewBox="0 0 300 70" preserveAspectRatio="none">
        <path class="st-hours" d="M60 0V70M120 0V70M180 0V70M240 0V70"/>
        ${RIVERS.map(([voice, d]) => `<path class="st-river" data-river="${voice}" pathLength="1" d="${d}"/>`).join("")}
        <path class="st-now" d="M282 0V70"/>
      </svg>
    </div>
    <div class="st-desk">
      <div class="st-meter" data-part="meter">
        <span class="st-chip"><b>C</b><span class="st-bars"><i data-fill="0.42"></i><i data-fill="0.18"></i></span><span class="st-pct">42%</span></span>
        <span class="st-chip"><b>W</b><span class="st-bars"><i class="high" data-fill="0.71"></i><i data-fill="0.33"></i></span><span class="st-pct">71%</span></span>
      </div>
      <div class="st-phone" data-part="phone"><i></i><i></i><i></i></div>
    </div>`;
  const $ = (s, el = root) => el.querySelector(s);

  function paint() {
    root.dataset.density = state.density;
    root.dataset.layout = state.layout;
    root.dataset.meter = state.meter ? "on" : "off";
    root.dataset.compact = state.compact ? "on" : "off";
    root.dataset.ping = state.ping ? "on" : "off";
    root.dataset.phone = state.phone ? "on" : "off";
    paintMeter();
    root.style.setProperty("--st-panel", `${state.opacity}%`);
    root.dataset.halo = state.opacity < 65 ? "on" : "off";
    $(".st-engine").textContent = state.engine;
    for (const el of root.querySelectorAll("[data-voice]")) el.classList.toggle("speaks", speaks(state.voices, el.dataset.voice));
  }

  /** The meter's parts as the accounts are now: one switched off leaves, and the rest close up. */
  function paintMeter() {
    const known = Object.entries(state.chips).sort(([, a], [, b]) => a.at - b.at);
    const meter = $(".st-meter");
    if (!known.length && !meter.querySelector("[data-account]")) return;
    if (!meter.querySelector("[data-account], .st-stub")) meter.replaceChildren(Object.assign(doc.createElement("span"), { className: "st-stub", textContent: "Accounts" }));
    const drawn = new Map([...meter.querySelectorAll("[data-account]")].map((el) => [el.dataset.account, el]));
    known.forEach(([id, chip], i) => {
      const el = drawn.get(id) ?? doc.createElement("span");
      drawn.delete(id);
      if (!el.isConnected) {
        el.className = "st-chip";
        el.dataset.account = id;
        const bars = doc.createElement("span");
        bars.className = "st-bars";
        el.append(mark(chip), bars, Object.assign(doc.createElement("span"), { className: "st-pct" }));
      }
      const look = JSON.stringify(chip.mark);
      if (el.dataset.look !== look) {
        el.dataset.look = look;
        $(".mark", el).replaceWith(mark(chip));
      }
      // After the stub, in the meter's order; moved only when out of place, so nothing comes in twice.
      if (meter.children[i + 1] !== el) meter.insertBefore(el, meter.children[i + 1] ?? null);
      $(".st-pct", el).textContent = chip.value;
      $(".st-bars", el).replaceChildren(...chip.bars.map((pct) => {
        const bar = doc.createElement("i");
        bar.classList.toggle("high", pct >= 60);
        bar.style.setProperty("--fill", String(Math.min(1, pct / 100)));
        return bar;
      }));
      el.classList.toggle("off", !chip.shown);
    });
    for (const gone of drawn.values()) gone.remove();
    $(".st-stub", meter).classList.toggle("off", !known.length || known.some(([, chip]) => chip.shown));
  }

  /** The Timeline's rivers run in again from the left, in the palette now worn. */
  function flow() {
    root.classList.remove("flowing");
    void root.offsetWidth;
    root.classList.add("flowing");
  }

  /** The speaking rings leave each speaker again, from the start. */
  function call() {
    root.classList.remove("calling");
    void root.offsetWidth; // a class put back in the same frame restarts nothing
    root.classList.add("calling");
  }

  /** Put the theme worn on every character. */
  function dress() {
    const theme = cast();
    for (const el of root.querySelectorAll("[data-river]")) {
      const { accent } = identity({ session_id: `stage-${el.dataset.river}`, face: el.dataset.river, name: "Agent" }, theme);
      el.style.setProperty("--who", accent ? bothTones(accent) : "var(--text-dim)");
    }
    for (const el of root.querySelectorAll("[data-voice]")) {
      const who = identity({ session_id: `stage-${el.dataset.voice}`, face: el.dataset.voice, name: "Agent" }, theme);
      $(".st-name", el).textContent = who.name;
      el.style.setProperty("--who", who.accent ? bothTones(who.accent) : "var(--text-dim)");
      const face = $("img", el);
      if (el.classList.contains("st-card")) {
        showFace(face, who.face, who.face2x, 40);
        continue;
      }
      const slot = $(".st-stand", el);
      // The rings leave the head: where the figure's art puts it, or the middle of a round face.
      const [x, y] = who.figure?.stand?.head ?? [0.5, 0.5];
      el.style.setProperty("--head-x", x);
      el.style.setProperty("--head-y", y);
      el.classList.toggle("round", !who.figure?.stand);
      if (loop(slot, who)) continue;
      const img = slot.querySelector("img") ?? doc.createElement("img");
      img.alt = "";
      const stand = who.figure?.stand;
      if (stand) {
        img.removeAttribute("srcset");
        img.src = stand.src;
      } else showFace(img, who.face, who.face2x, 96);
      slot.replaceChildren(img);
    }
  }

  for (const bar of root.querySelectorAll("[data-fill]")) bar.style.setProperty("--fill", bar.dataset.fill);
  paint();
  return {
    show(id, view) {
      if (id === "palette" && view.shows !== shades) {
        shades = view.shows;
        // Not on the dial: a turn is many hues, and each would start the rivers from nothing.
        if (hueOf(shades) === null) flow();
      }
      const next = stageState(state, id, view);
      if (next === state) return;
      const said = next.voices !== state.voices;
      state = next;
      paint();
      if (said) call();
    },
    dress,
    /** Outline the part a row changes while it is in use; null lights none. */
    light(part) {
      if (part === lit) return;
      lit = part;
      if (part === "voices") call();
      for (const el of root.querySelectorAll("[data-part]")) el.classList.toggle("lit", Boolean(part) && el.dataset.part.split(" ").includes(part));
    },
  };
}
