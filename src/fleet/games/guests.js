// The guests of the hidden box: the cast that is worn. Each has a liquid, and its color when they are served (#1000).
import { castAccent, castFiles } from "../cast.js";
import { showFace } from "../face.js";
import { LIQUIDS } from "./liquids.js";

/** Those of the cast `theme` who have a face. */
export const regulars = (theme) => Object.values(theme?.characters ?? {}).filter((c) => castFiles(c, theme));
/** A list item with the face of `who`, served with liquid `c` once it is `is-served` (games.css). */
export function guestOf(el, who, theme, c) {
  const base = who && castFiles(who, theme);
  const img = el("img");
  img.alt = "";
  if (base) showFace(img, `${base}-96.webp`, `${base}-192.webp`, 96);
  const li = el("li", "box-guest", img);
  li.dataset.liquid = c;
  li.style.setProperty("--liquid", LIQUIDS[c].color);
  li.style.setProperty("--accent", castAccent(who) ?? LIQUIDS[c].color);
  return li;
}
