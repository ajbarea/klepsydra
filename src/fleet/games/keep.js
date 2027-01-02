// What the hidden box remembers on this device (#1000), as other views keep their own small choices: in the page's own
// storage, never on the PC's disk by the app. Read with care: a board from an older version is dropped, not trusted.

export const NAME = "klepsydra.box";
/** What is kept of one game; `calendar` is whether that stood in the place of the board. */
const OWN = { lessons: 0, tab: null, calendar: false, boards: {}, left: {}, tally: {} };
/** The whole entry. Pour's own stands at its top, as it did when Pour was the only game. */
const FIRST = { ...OWN, escape: OWN, game: "pour", sound: false, motion: true, symbols: true, medals: true, goals: "first" };
const GAMES = ["pour", "escape"];
/** Goals is open on a player's first board with medals, until that is solved; after it, as they leave it. */
const AIMS = ["first", "open", "shut"];

/** The boards one can turn to: three sizes and the day's. */
export const TABS = ["small", "middle", "large", "day"];

const plain = (v) => v !== null && typeof v === "object" && !Array.isArray(v);

/** The saved state, whole: whatever is missing or of another kind has its first value. */
export function readBox(storage) {
  let was = {};
  try {
    was = JSON.parse((storage ?? globalThis.localStorage).getItem(NAME)) ?? {}; // to name the storage throws where it is denied
  } catch {
    // Blocked, empty or broken: the box begins anew.
  }
  const all = whole(was, FIRST);
  return { ...all, escape: whole(all.escape, OWN) };
}
const kind = (v) => (v === null ? "string" : typeof v);
const known = { tab: TABS, game: GAMES, goals: AIMS };
/** `was` with the keys of `first`, each its own if it is of the same kind. */
function whole(was, first) {
  const good = (k, v) => plain(was) && Object.hasOwn(was, k) && kind(was[k]) === kind(v) && plain(was[k]) === plain(v) && (!known[k] || known[k].includes(was[k]));
  return Object.fromEntries(Object.entries(first).map(([k, v]) => [k, good(k, v) ? was[k] : structuredClone(v)]));
}
/** The part of `state` that is the game `name`'s own. */
export const ownOf = (state, name) => (name === "pour" ? state : state[name]);
/** Write `state`; returns its text, or null when it was not taken: this visit still has it. */
export function writeBox(state, storage) {
  try {
    const text = JSON.stringify(state);
    (storage ?? globalThis.localStorage).setItem(NAME, text);
    return text;
  } catch {
    return null; // blocked or full
  }
}
/** The entry as it stands, or null. */
export function boxText(storage) {
  try {
    return (storage ?? globalThis.localStorage).getItem(NAME);
  } catch {
    return null;
  }
}

/** The board of the day's number: the date where the player is, 20261231. */
export const dayNumber = (d = new Date()) => d.getFullYear() * 10_000 + (d.getMonth() + 1) * 100 + d.getDate();

/**
 * `tally` after a board of `size` is solved, `clean` when in the fewest moves and with no hint. A board counts once, however
 * often it is solved: `mine` says how it was solved before ("solved", "clean" or null).
 */
export function counted(tally, size, clean, mine) {
  const { solved = 0, fewest = 0 } = tally[size] ?? {};
  return { ...tally, [size]: { solved: solved + (mine ? 0 : 1), fewest: fewest + (clean && mine !== "clean" ? 1 : 0) } };
}
