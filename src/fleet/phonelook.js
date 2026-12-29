// How the phone wall looks, chosen on that phone (#1061). The rows are the settings page's own
// (settings/registry.js `phone`): each starts as the PC's unless `phone.start` says otherwise, and can
// follow the PC again. A choice stays in this browser; the page sends nothing back.
import { choices, make } from "../settings/choices.js";
import { ROWS } from "../settings/registry.js";
import { paletteId } from "./palette.js";
import { createSheet } from "./phonetop.js";
import { themeId } from "./theme.js";

export const LOOK_KEY = "klepsydra.phone.look";
const PC = "pc"; // a row that follows the PC

/** The rows a phone offers, with the choices it has. */
export const LOOK_ROWS = ROWS.filter((r) => r.phone).map((r) => {
  const { options } = r.control;
  const row = { ...r, label: r.phone.label ?? r.label };
  return r.phone.without ? { ...row, control: { ...r.control, options: options.filter((o) => !r.phone.without.includes(o.value)) } } : row;
});

// A saved value is worn only while it is still a choice: an update can take one away.
const KNOWN = {
  card_density: (v) => LOOK_ROWS.some((r) => r.id === "card_density" && r.control.options.some((o) => o.value === v)),
  palette: (v) => v === null || paletteId(v) === v,
  character_theme: (v) => themeId(v) === v,
  character_motion: (v) => typeof v === "boolean",
};

/**
 * This phone's choices over what the PC sends. `storage()` may throw or hold anything: the look then
 * starts afresh and a choice lasts as long as the page.
 */
export function createLook({ storage = () => localStorage } = {}) {
  const read = () => {
    try {
      const kept = JSON.parse(storage().getItem(LOOK_KEY));
      if (kept && typeof kept === "object" && !Array.isArray(kept)) return kept;
    } catch { /* the starting look */ }
    return {};
  };
  const saved = read();
  const mine = new Map(LOOK_ROWS.map((r) => {
    const own = Object.hasOwn(saved, r.id) && (saved[r.id] === PC || KNOWN[r.id](saved[r.id]));
    return [r.id, own ? saved[r.id] : r.phone.start ?? PC];
  }));
  const pc = new Map(LOOK_ROWS.map((r) => [r.id, r.fallback]));
  // One row at a time, over what is there now: another tab may have changed the others.
  const keep = (id) => {
    try {
      storage().setItem(LOOK_KEY, JSON.stringify({ ...read(), [id]: mine.get(id) }));
    } catch { /* this page only */ }
  };
  return {
    /** What row `id` wears. A PC choice this phone does not offer (Auto) is its starting one. */
    worn(id) {
      const value = mine.get(id) === PC ? pc.get(id) : mine.get(id);
      return KNOWN[id](value) ? value : LOOK_ROWS.find((r) => r.id === id).phone.start ?? null;
    },
    follows: (id) => mine.get(id) === PC,
    /** The PC says row `id` is `value`. */
    hear: (id, value) => void pc.set(id, value),
    choose(id, value) {
      mine.set(id, value);
      keep(id);
    },
    follow(id) {
      mine.set(id, PC);
      keep(id);
    },
  };
}

/**
 * The Settings sheet: low enough that the cards show their change above it. `look` holds the choices,
 * `wear(id)` puts row `id`'s on the page, `views[id]()` is what its control shows ({ value, options?,
 * shows?, note? }), `faces(id)` a cast's faces.
 */
export function createLookSheet({ look, wear, views, faces, openers }) {
  const sheet = createSheet({ id: "look-sheet", title: "Settings" });
  sheet.body.classList.add("look-body"); // settings.css draws its controls
  let rows = null;

  function addRow(row) {
    const label = make("h3", { className: "look-label", id: `look-${row.id}`, textContent: row.label });
    const same = make("button", { type: "button", className: "look-same", textContent: "Same as PC" });
    same.dataset.phone = "";
    same.setAttribute("aria-label", `${row.label}: same as PC`);
    const note = make("p", { className: "look-note", id: `look-note-${row.id}` });
    note.setAttribute("role", "status");
    const labelled = (el) => {
      el.setAttribute("aria-labelledby", label.id);
      el.setAttribute("aria-describedby", note.id);
      return el;
    };
    const put = (value) => {
      look.choose(row.id, value);
      wear(row.id);
      paint();
    };
    same.addEventListener("click", () => {
      if (look.follows(row.id)) return;
      look.follow(row.id);
      wear(row.id);
      paint();
    });
    let control;
    if (row.control.type === "toggle") {
      const tog = labelled(make("button", { type: "button", className: "tog" }, make("i")));
      tog.dataset.phone = "";
      tog.setAttribute("role", "switch");
      tog.addEventListener("click", () => put(tog.getAttribute("aria-checked") !== "true"));
      control = { parts: [tog], show: (v) => tog.setAttribute("aria-checked", String(v.value)) };
    } else control = choices({ row, labelled, run: put, faces });
    const el = make("section", { className: `look-row type-${row.control.type}` }, make("div", { className: "look-head" }, label, same), ...control.parts, note);
    el.dataset.row = row.id;
    // The choice already checked is the PC's, or stands in for one that failed: a tap makes it this phone's own.
    el.addEventListener("click", (e) => {
      const b = e.target.closest('[role="radio"][aria-checked="true"]');
      if (b && (look.follows(row.id) || (!b.closest(".palette-schemes") && b.dataset.value !== String(look.worn(row.id))))) put(b.closest(".palette-schemes") ? look.worn(row.id) : b.dataset.value);
    });
    sheet.body.append(el);
    return () => {
      const view = views[row.id]();
      control.show(view);
      same.setAttribute("aria-pressed", String(look.follows(row.id)));
      if (note.textContent !== (view.note ?? "")) note.textContent = view.note ?? "";
    };
  }

  function paint() {
    if (!rows || !sheet.dialog.open) return;
    for (const show of rows) show();
    sheet.more();
  }

  for (const b of openers) {
    b.hidden = false;
    b.addEventListener("click", () => {
      rows ??= LOOK_ROWS.map(addRow); // made on the first tap: a wall never restyled fetches no faces
      sheet.open(b);
      paint();
      // Each swiped row opens on its choice.
      for (const on of sheet.body.querySelectorAll('.choice-cards [aria-checked="true"]')) on.parentElement.scrollLeft = on.offsetLeft - (on.parentElement.clientWidth - on.offsetWidth) / 2;
    });
  }
  return { paint, dialog: sheet.dialog };
}
