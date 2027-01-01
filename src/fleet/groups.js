// One live list in two groups, such as the meter's accounts with room and those
// that rest until their reset (#1274).
const GLIDE_MS = 280;
const GLIDE = { id: "glide", duration: GLIDE_MS, easing: "cubic-bezier(0.2, 0.8, 0.2, 1)" };

const still = () => matchMedia("(prefers-reduced-motion: reduce)").matches || "still" in document.documentElement.dataset;

/** Put `el` into `parent` before `next`. One that is on the page keeps its state, such as the focus on a face in it, where the browser can (Chrome 133): one row that leaves moves each row after it. */
function place(parent, el, next) {
  if (parent.moveBefore && parent.isConnected && el.isConnected) parent.moveBefore(el, next);
  else parent.insertBefore(el, next);
}

/**
 * Make each list's children its items, in order: `lists` is [parent, items]
 * pairs, and no key is in two of them. An element is reused by its key in
 * whichever list it was, then `update`d in place. When one changes lists, it
 * and the others glide from where they stood, or jump with reduced motion;
 * nothing is measured on any other draw. `glide: false` jumps too.
 * @part Groups of a live list: lists whose rows move from one to another. Not: a single list, which is a Live list.
 */
export function syncGroups(lists, key, make, update, { glide = true } = {}) {
  const was = new Map(lists.flatMap(([parent]) => [...parent.children].map((el) => [el.dataset.key, { el, parent }])));
  const crosses = lists.some(([parent, items]) => items.some((item) => (was.get(String(key(item)))?.parent ?? parent) !== parent));
  const from = glide && crosses && !still() ? new Map([...was.values()].map(({ el }) => [el, el.getBoundingClientRect()])) : null;
  const drawn = [];
  for (const [parent, items] of lists) {
    items.forEach((item, i) => {
      const k = String(key(item));
      const had = was.get(k);
      was.delete(k);
      let el = had?.el;
      if (!el) {
        el = make(item);
        el.dataset.key = k; // only once: at rest a draw writes nothing
      }
      if (parent.children[i] !== el) place(parent, el, parent.children[i] ?? null);
      drawn.push([el, item]);
    });
  }
  for (const { el } of was.values()) el.remove();
  for (const [el, item] of drawn) update(el, item);
  // A list that is itself a row of another slides first: its rows are then measured where it has carried them.
  if (from) for (const [el] of drawn) if (from.has(el)) slide(el, from.get(el));
}

/** Slide `el` from `was`, where it was drawn, to where it stands now. */
function slide(el, was) {
  for (const a of el.getAnimations()) if (a.id === GLIDE.id) a.cancel(); // one still under way: `was` is where it had got to
  const is = el.getBoundingClientRect();
  const [x, y] = [was.left - is.left, was.top - is.top];
  if (!was.width || !is.width || (Math.abs(x) < 1 && Math.abs(y) < 1)) return; // not drawn, as in a closed sheet, or not moved
  el.animate([{ transform: `translate(${x}px, ${y}px)` }, { transform: "none" }], GLIDE);
}
