// The character themes: each a data file under themes/, shaped like
// the others and keyed by the same keryx voice ids, so a switch changes how a
// session looks (name, face, epithet, colour) and never which voice it is.
// The app keeps the choice in prefs.json (theme_subscribe, set_theme); the
// phone wall gets it on each snapshot; a browser page takes ?theme= (feed.js).
// A page loads the default theme with itself and any other the first time it
// is worn, so opening the wall fetches one theme file, as it fetched one cast.
import kourai from "./themes/kourai.json" with { type: "json" };
import { ORCHESTRATOR_FACES, castCharacter, keeperBase, ownValue } from "./cast.js";

/** Every theme's id and name, the default first (the fleet crate's theme.rs THEMES). */
export const THEME_LABELS = { kourai: "Kourai", professions: "Professions", dicebear: "DiceBear" };
export const DEFAULT_THEME = "kourai";
/** How long the wall's picker rests on a theme before the app saves it. */
export const THEME_SAVE_MS = 600;
/** The longest a paint waits for a theme's file: past it, the page paints in the theme it wears and says the theme is still loading. */
export const THEME_WAIT_MS = 3000;

/** `id` when it names a theme; else the default. */
export const themeId = (id) => (ownValue(THEME_LABELS, id) ? id : DEFAULT_THEME);

const loaded = new Map([[DEFAULT_THEME, kourai]]);
const loading = new Map();
// Theme id -> how many loads of its file failed. Chromium before 156 keeps a
// failed import() in its module map and never fetches that URL again
// (whatwg/html#10327 lifted it in 2026), so a retry asks for a new URL.
const failures = new Map();
const retryQuery = (key) => (failures.has(key) ? `?retry=${failures.get(key)}` : "");

/** Theme `id`'s file, as the page fetches it, for a message that names it. */
export const themeFile = (id) => `fleet/themes/${themeId(id)}.json`;

/** Theme `id` (an unknown one is the default) if its file is loaded; else null. */
export const loadedTheme = (id) => loaded.get(themeId(id)) ?? null;

/** Theme `id`'s file, loaded once; an unknown id is the default. */
export function loadTheme(id) {
  const key = themeId(id);
  if (loaded.has(key)) return Promise.resolve(loaded.get(key));
  if (!loading.has(key)) {
    loading.set(
      key,
      import(`./themes/${key}.json${retryQuery(key)}`, { with: { type: "json" } }).then(
        (m) => {
          loaded.set(key, m.default);
          return m.default;
        },
        (err) => {
          loading.delete(key); // a later switch may try again, at a new URL
          failures.set(key, (failures.get(key) ?? 0) + 1);
          throw err;
        },
      ),
    );
  }
  return loading.get(key);
}

/** The empty wall's keeper: the full portrait of the theme's keeper voice, or null. */
export function keeperOf(theme) {
  const base = keeperBase(theme);
  return base && `${base}-full.webp`;
}

/** A keeper typed as a role, whoever fills it: "Heph (orchestrator)". */
const ROLE = /\(orchestrator\)\s*$/i;

/**
 * The Queue's keeper as `theme` names them: the character a recorded `voice`
 * is (the hook names the keeper itself only when none was typed); without
 * one, the name as typed, whatever it says. When the orchestrator keeps it
 * (one of its two voices, or a typed name ending "(orchestrator)"), `holder`,
 * the name of whoever holds the role now, stands in: the role passes between
 * two faces, and the record keeps the one that set the file (#951).
 */
export function keeperName(label, voice, theme, holder = null) {
  if (holder && (ORCHESTRATOR_FACES.includes(voice) || ROLE.test(label ?? ""))) return `${holder} (orchestrator)`;
  return castCharacter(voice, theme)?.name ?? label;
}
