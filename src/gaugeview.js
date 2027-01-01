// The phone wall's usage rows as DOM (fleet/wall.js), and the ramp's tokens,
// which the desktop gauge (main.js) reads too; it draws chips instead
// (fleet/chipview.js).
import { entryText, rampColor, ringCap, ringStyle } from "./gauge.js";
import { REST_NAME } from "./fleet/chips.js";
import { syncGroups } from "./fleet/groups.js";

const SVG_NS = "http://www.w3.org/2000/svg";

/** The ramp's stops, from the --ramp-* tokens on `root`. */
export function readStops(root = document.documentElement) {
  const s = getComputedStyle(root);
  return {
    low: s.getPropertyValue("--ramp-low"),
    mid: s.getPropertyValue("--ramp-mid"),
    high: s.getPropertyValue("--ramp-high"),
    midAt: parseFloat(s.getPropertyValue("--ramp-mid-at")),
    highAt: parseFloat(s.getPropertyValue("--ramp-high-at")),
  };
}

/** --ramp-mode on `root`, unless `query` names one. */
export function readMode(root = document.documentElement, query = null) {
  return query || getComputedStyle(root).getPropertyValue("--ramp-mode").trim();
}

/**
 * One row: a ring, the label, a bar, the percent, and the countdown under
 * them. `spoken` adds a sentence for screen readers and hides the rest from
 * them, which read "8m" as a word.
 */
export function makeEntry(key, spoken = false) {
  const el = (tag, cls) => Object.assign(document.createElement(tag), { className: cls });
  const entry = el(spoken ? "li" : "div", "entry");
  entry.dataset.key = key;
  const row = el("div", "row");
  const ring = document.createElementNS(SVG_NS, "svg");
  ring.setAttribute("class", "ring");
  ring.setAttribute("viewBox", "0 0 24 24");
  ring.setAttribute("aria-hidden", "true");
  for (const cls of ["ring-track", "ring-fill"]) {
    const c = document.createElementNS(SVG_NS, "circle");
    c.setAttribute("class", cls);
    for (const [k, v] of [["cx", 12], ["cy", 12], ["r", 9.5], ["pathLength", 100]]) c.setAttribute(k, v);
    ring.append(c);
  }
  const track = el("span", "track");
  track.append(el("span", "fill"));
  row.append(ring, el("span", "label"), track, el("span", "pct"));
  entry.append(row, el("span", "sub"));
  if (spoken) {
    row.setAttribute("aria-hidden", "true");
    entry.querySelector(".sub").setAttribute("aria-hidden", "true");
    entry.append(el("span", "spoken visually-hidden"));
  }
  return entry;
}

/** Draw `row` on `entry`: its words, the bar's and the ring's fill, the ramp's colour. */
export function paintEntry(entry, row, { compact, stops, mode, old }) {
  const text = entryText(row, compact);
  const label = entry.querySelector(".label");
  label.textContent = text.label;
  if (row.isBestRoute) {
    const route = Object.assign(document.createElement("span"), { className: "route-badge", textContent: "Route" });
    label.append(" ", route);
  }
  entry.querySelector(".pct").textContent = text.pct;
  entry.querySelector(".sub").textContent = text.sub;
  const spoken = entry.querySelector(".spoken");
  if (spoken) spoken.textContent = text.spoken;
  entry.dataset.state = row.state;
  entry.toggleAttribute("data-old", Boolean(old?.(row)));
  entry.toggleAttribute("data-next", Boolean(row.next));
  if (row.harness) entry.dataset.harness = row.harness;
  if (row.isCapped) entry.dataset.capped = "true";
  else delete entry.dataset.capped;

  const colour = rampColor(row.pct ?? 0, stops, mode);
  const fill = entry.querySelector(".fill");
  const clamped = Math.max(0, Math.min(100, row.pct ?? 0));
  fill.style.width = `${clamped}%`;
  // A nonzero reading stays visible as a dot instead of collapsing sub-pixel.
  fill.style.minWidth = clamped > 0 ? "calc(var(--bar-height) * var(--scale))" : "0";
  fill.style.backgroundColor = colour;

  const ring = entry.querySelector(".ring-fill");
  const style = ringStyle(row.pct, ringCap(parseFloat(getComputedStyle(ring).strokeWidth), ring.r.baseVal.value));
  ring.style.strokeDasharray = style.dasharray;
  ring.style.strokeDashoffset = style.dashoffset;
  ring.style.visibility = style.visible ? "visible" : "hidden";
  ring.style.stroke = colour;
}

/**
 * Make `list`'s entries `open`, in order, and after it a list of `resting`,
 * the rows of accounts that are out, there only while one is. An entry is
 * reused by its row's key in either list, so an unchanged one keeps its
 * transition state. Each is painted once in place: a detached ring has no
 * computed stroke width to measure. `opts.old` says whether a row's reading is old.
 */
export function syncEntries(list, { open, resting }, opts, spoken = false) {
  let rest = list.nextElementSibling;
  if (!rest?.classList.contains("resting")) rest = null;
  if (!rest && resting.length) {
    rest = Object.assign(document.createElement(list.localName), { className: `${list.className} resting` });
    rest.setAttribute("aria-label", REST_NAME);
    list.after(rest);
  }
  syncGroups(rest ? [[list, open], [rest, resting]] : [[list, open]], (row) => row.key, (row) => makeEntry(row.key, spoken), (entry, row) => paintEntry(entry, row, opts));
  if (!resting.length) rest?.remove();
}
