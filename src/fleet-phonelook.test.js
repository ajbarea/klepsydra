import assert from "node:assert/strict";
import { test } from "node:test";
import { LOOK_KEY, LOOK_ROWS, createLook } from "./fleet/phonelook.js";
import { ROWS } from "./settings/registry.js";

/** A storage holding `text` under the look's key. */
function store(text = null) {
  const kept = new Map(text === null ? [] : [[LOOK_KEY, text]]);
  return { getItem: (k) => kept.get(k) ?? null, setItem: (k, v) => void kept.set(k, v), kept };
}
const fresh = (s) => createLook({ storage: () => s });
const worn = (look) => Object.fromEntries(LOOK_ROWS.map((r) => [r.id, look.worn(r.id)]));
const START = { palette: null, card_density: "comfortable", character_theme: "kourai", character_motion: true };

test("the phone offers the desktop's own rows, with its names and choices", () => {
  assert.deepEqual(LOOK_ROWS.map((r) => r.id), ["palette", "card_density", "character_theme", "character_motion"]);
  for (const r of LOOK_ROWS) assert.equal(r.label, r.id === "card_density" ? "Density" : ROWS.find((x) => x.id === r.id).label, "one size on a phone, for both views");
  const density = LOOK_ROWS.find((r) => r.id === "card_density");
  assert.deepEqual(density.control.options.map((o) => o.value), ["comfortable", "compact"], "a phone scrolls: no Auto");
  assert.equal(ROWS.find((r) => r.id === "card_density").control.options.length, 3, "the desktop's row keeps its three");
});

test("a new phone is Comfortable and wears the PC's palette, characters and motion", () => {
  const look = fresh(store());
  assert.deepEqual(worn(look), START);
  look.hear("card_density", "compact");
  look.hear("palette", "ocean");
  look.hear("character_theme", "dicebear");
  look.hear("character_motion", false);
  assert.deepEqual(worn(look), { palette: "ocean", card_density: "comfortable", character_theme: "dicebear", character_motion: false });
});

test("a choice wins over the PC, outlives the page, and Same as PC gives it back", () => {
  const s = store();
  const look = fresh(s);
  look.choose("palette", null); // the character set's own colours: a choice, not the PC's
  look.choose("card_density", "compact");
  look.choose("character_motion", false);
  look.hear("palette", "ocean");
  assert.equal(look.worn("palette"), null);
  assert.equal(look.follows("palette"), false);
  const next = fresh(s);
  next.hear("palette", "ocean");
  assert.deepEqual([next.worn("palette"), next.worn("card_density"), next.worn("character_motion")], [null, "compact", false]);
  next.follow("palette");
  assert.equal(next.worn("palette"), "ocean");
  assert.equal(fresh(s).follows("palette"), true);
});

test("Density as the PC's wears its choice, and Auto there is Comfortable here", () => {
  const look = fresh(store());
  assert.equal(look.follows("card_density"), false, "Comfortable is the phone's own start");
  look.follow("card_density");
  for (const [pc, phone] of [["compact", "compact"], ["comfortable", "comfortable"], ["auto", "comfortable"], [undefined, "comfortable"]]) {
    look.hear("card_density", pc);
    assert.equal(look.worn("card_density"), phone, String(pc));
  }
});

test("two pages open on one phone keep each other's choices", () => {
  const s = store();
  const [a, b] = [fresh(s), fresh(s)];
  a.choose("palette", "ocean");
  b.choose("character_motion", false);
  assert.deepEqual([fresh(s).worn("palette"), fresh(s).worn("character_motion")], ["ocean", false]);
});

test("storage that is blocked, cleared or damaged opens the starting look", () => {
  const blocked = createLook({ storage: () => { throw new Error("SecurityError"); } });
  assert.deepEqual(worn(blocked), START);
  blocked.choose("card_density", "compact");
  assert.equal(blocked.worn("card_density"), "compact", "a choice lasts as long as the page");
  const full = createLook({ storage: () => ({ getItem: () => null, setItem: () => { throw new Error("QuotaExceededError"); } }) });
  full.choose("palette", "ocean");
  assert.equal(full.worn("palette"), "ocean");
  for (const text of ["", "null", "3", "[]", "{", '"x"', '{"palette":"no such","card_density":"auto","character_theme":"__proto__","character_motion":"yes"}', '{"card_density":{},"palette":7,"character_theme":null}'])
    assert.deepEqual(worn(fresh(store(text))), START, text);
});
