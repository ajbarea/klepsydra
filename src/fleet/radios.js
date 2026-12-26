// A group of radio buttons as the WAI-ARIA APG has it (https://www.w3.org/WAI/ARIA/apg/patterns/radio/):
// one tab stop, and the arrows, Home and End move and choose. Settings' rows and the bar's size switch are both one.

/**
 * Wire `group`: `choose(value)` is a pick of another, `draw(button, option)` fills a radio `list` makes.
 * @part Pick one: a few choices side by side, one of them on. Not: on or off, or a row on the settings page.
 * @draws button
 */
export function radioGroup(group, choose, draw = () => {}) {
  const doc = group.ownerDocument;
  group.setAttribute("role", "radiogroup");
  let radios = [];
  let listed = "";
  let moved = false; // the list was rebuilt under the focus, which goes to the one checked next
  const check = (value) => {
    for (const b of radios) b.setAttribute("aria-checked", String(b.dataset.value === value));
    const on = radios.find((b) => b.getAttribute("aria-checked") === "true") ?? radios[0];
    for (const b of radios) b.tabIndex = b === on ? 0 : -1;
    if (moved) on?.focus();
    moved = false;
  };
  /** Take `buttons`, each with its `data-value`, as the group's radios. */
  const take = (buttons) => {
    radios = [...buttons];
    for (const b of radios) {
      b.setAttribute("role", "radio");
      b.addEventListener("click", () => b.getAttribute("aria-checked") === "true" || choose(b.dataset.value));
    }
    check(null);
  };
  group.addEventListener("keydown", (ev) => {
    if (ev.ctrlKey || ev.altKey || ev.metaKey) return;
    const at = radios.indexOf(doc.activeElement);
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[ev.key];
    const to = step ? (at + step + radios.length) % radios.length : { Home: 0, End: radios.length - 1 }[ev.key];
    if (to === undefined || at < 0) return;
    ev.preventDefault();
    radios[to].focus();
    radios[to].click();
  });
  return {
    check,
    take,
    list(options) {
      const key = JSON.stringify(options);
      if (key === listed) return;
      listed = key;
      const held = group.contains(doc.activeElement);
      const buttons = options.map((o) => {
        const b = doc.createElement("button");
        b.type = "button";
        b.dataset.value = o.value;
        draw(b, o);
        return b;
      });
      group.replaceChildren(...buttons);
      take(buttons);
      if (held) radios[0]?.focus();
      moved = held;
    },
  };
}
