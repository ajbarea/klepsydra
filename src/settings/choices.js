// The controls that offer a row's choices: a segmented row, or a card each. The settings page
// (fleet/settings.js) and the phone's Settings sheet (fleet/phonelook.js) draw the same ones.
import { dialTrack, hueOf, leastContrast, likeName, nearCall, paletteOf, swatch, tokensOf, twin } from "../fleet/palette.js";
import { radioGroup } from "../fleet/radios.js";
import { createLog } from "../log.js";

const log = createLog("fleet/settings");

export const make = (tag, props = {}, ...children) => {
  const el = Object.assign(document.createElement(tag), props);
  el.append(...children);
  return el;
};

const LAYOUT_ART = {
  B: '<rect x="1" y="1" width="62" height="38" rx="4"/><path class="floor" d="M7 12h22v9H7zM35 12h22v9H35zM7 25h22v9H7zM35 25h22v9H35z"/><path class="door" d="M7 5h14v3H7z"/>',
  D: '<rect x="1" y="1" width="62" height="38" rx="4"/><path class="door" d="M5 5h20v30H5z"/><path class="floor" d="M30 7h28v12H30zM30 22h28v12H30z"/>',
  E: '<rect x="1" y="1" width="62" height="38" rx="4"/><path class="floor" d="M7 7h20v12H7zM7 22h20v12H7zM31 7h10v12H31zM31 22h10v12H31z"/><path class="door" d="M43 1h16a4 4 0 0 1 4 4v30a4 4 0 0 1-4 4H43z"/>',
};

/**
 * The control for `row`, of type "seg" or "cards". `run(value, busy)` applies a pick, `labelled(el)` names
 * a group after its row, `flush` saves a pick still waiting as the group lets go of the focus, and
 * `faces(id)` resolves with a cast's faces. Returns its elements (`parts`), `pick(value)` and `show(view)`.
 * @part Setting's choices: the choices of one setting, as a row or as cards with pictures. Not: a choice outside the settings.
 */
export function choices({ row, labelled, run, flush, faces }) {
  const { type } = row.control;
  const parts = [];
  const group = labelled(make("div", { className: type === "seg" ? "seg" : "choice-cards" }));
  const { list, check } = radioGroup(group, (value) => pick(lights ? twin(value, Boolean(paletteOf(worn).light)) : value), (b, o) => {
    b.dataset.phone = ""; // the phone wall hides a button without it (wall.css)
    if (type === "seg") b.textContent = o.label;
    else b.append(art(row.control.art, o.value, faces), make("span", { className: "choice-name", textContent: o.label }), ...(o.hint ? [make("span", { className: "choice-hint", textContent: o.hint })] : []));
  });
  const { options: dark, lights } = row.control;
  let worn = null; // the palette shown, or picked and on its way
  const pick = (value) => {
    // Checked as chosen while the app answers; its answer then shows.
    check(value);
    worn = value;
    return run(value, group);
  };
  // The palette's two schemes: a switch between them keeps the hue.
  const schemes = lights ? make("div", { className: "seg palette-schemes" }) : null;
  const scheme = schemes && radioGroup(schemes, (value) => {
    scheme.check(value);
    worn = twin(worn, value === "light");
    return run(worn, schemes);
  }, (b, o) => {
    b.dataset.phone = "";
    b.textContent = o.label;
  });
  if (schemes) {
    schemes.setAttribute("aria-label", `${row.label}: dark or light`);
    scheme.list([{ value: "dark", label: "Dark" }, { value: "light", label: "Light" }]);
    parts.push(schemes);
  }
  // A choice still waiting to be saved (the cast's) is saved as the group lets go of the focus.
  group.addEventListener("focusout", (ev) => group.contains(ev.relatedTarget) || flush?.());
  if (dark) list(dark);
  parts.push(group);
  const dial = row.control.dial ? hueDial(row.id, parts, (value) => {
    worn = twin(value, Boolean(paletteOf(worn).light));
    return run(worn, group);
  }) : null;
  return {
    parts,
    pick,
    show(view) {
      if (view.options && !dark) list(view.options);
      // A choice's words can say more as the wall changes (Auto, what it picked): the same button, new words.
      for (const b of group.children) if (view.labels?.[b.dataset.value] && b.textContent !== view.labels[b.dataset.value]) b.textContent = view.labels[b.dataset.value];
      if (!("value" in view)) return;
      const now = String(view.shows ?? view.value);
      if (scheme) {
        const light = Boolean(paletteOf(now).light);
        worn = now;
        list(light ? lights : dark);
        scheme.check(light ? "light" : "dark");
      }
      check(now);
      dial?.(now);
    },
  };
}

/** The palette's hue dial, for one of your own; returns the function that shows palette `id` on it. */
function hueDial(rowId, parts, pick) {
  const input = make("input", { type: "range", min: "0", max: "359", step: "1", className: "hue-dial" });
  input.setAttribute("aria-label", "Your own hue");
  input.setAttribute("aria-describedby", `hue-says-${rowId}`);
  const says = make("span", { className: "hue-says", id: `hue-says-${rowId}` });
  parts.push(make("div", { className: "hue-row" }, make("span", { className: "hue-label", textContent: "Your own" }), input), says);
  input.addEventListener("input", () => pick(`hue:${input.value}`));
  return (id) => {
    const { hue, light } = paletteOf(id);
    const own = hueOf(id) !== null;
    input.style.setProperty("--track-hues", dialTrack(light));
    if (hue !== undefined) input.value = String(hue);
    input.classList.toggle("own", own);
    input.setAttribute("aria-valuetext", hue === undefined ? "No hue of your own" : `${hue} degrees, ${likeName(hue)}`);
    const tokens = tokensOf(id);
    const least = tokens["--text"] ? `The faintest words keep ${leastContrast(tokens, light).toFixed(1)}:1 contrast; 4.5:1 is the bar.` : "";
    says.textContent = own && nearCall(hue) ? `This hue is close to the amber and red that call you, so accents stay gold. ${least}` : least;
  };
}

/** The picture on a choice's card: a layout's plan, a palette's colours, or three of a cast's faces. */
function art(kind, value, faces) {
  const box = make("span", { className: `choice-art art-${kind}` });
  box.setAttribute("aria-hidden", "true");
  if (kind === "layout") box.innerHTML = `<svg viewBox="0 0 64 40">${LAYOUT_ART[value] ?? ""}</svg>`;
  else if (kind === "palette") {
    const { ground, card, word, accent } = swatch(value);
    box.innerHTML = `<svg viewBox="0 0 64 34" preserveAspectRatio="none"><rect width="64" height="34" fill="${ground}"/><path fill="none" stroke="${accent}" stroke-width="4" stroke-linecap="round" d="M-3 27q9-6 18 0t18 0 18 0 18 0"/><rect x="7" y="6" width="36" height="12" rx="3" fill="${card}"/><rect x="11" y="10.5" width="20" height="3" rx="1.5" fill="${word}"/></svg>`;
  } else
    faces?.(value).then(
      (srcs) => box.replaceChildren(...srcs.map((src) => make("img", { src, alt: "", decoding: "async" }))),
      (err) => log.warn(`settings: the ${value} faces could not be shown`, err),
    );
  return box;
}
