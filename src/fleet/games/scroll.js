// What is in a finished year's amphora (#1313).

/** From the makers, to whoever filled a year. These words are final: AJ has approved each one, and they stand nowhere else. */
const NOTE = [
  "You did it. A whole year, every single board.",
  "We made this game for small breaks between big things, and you spent a year of them here with us. Thank you.",
  "The oil is yours. Winners in Athens got about forty quarts of it, so please bring a cart.",
];
const FROM = "AJ and the agents";
/** ms: it comes up out of the amphora, and opens. */
const COMES = 620;
const OPENS = 760;

/** Over the shelf, with the box's `el`, `button`, `say` and `still`. Returns `page`, `open(spot, done)` from the amphora at `spot` on the page, and `close()`. */
export function createScroll({ el, button, still }) {
  const roll = button("box-act", "Roll it up", () => close());
  const sheet = el("div", "box-sheet", ...NOTE.map((text) => el("p", "", text)), el("p", "box-from", FROM));
  sheet.id = "box-note";
  const paper = el("div", "box-paper", el("span", "box-rod"), el("div", "box-sheets", sheet), el("span", "box-rod"));
  const page = el("div", "box-scroll", paper, el("div", "box-row", roll));
  page.setAttribute("role", "dialog");
  page.setAttribute("aria-label", "A scroll");
  page.setAttribute("aria-describedby", sheet.id);
  page.hidden = true;
  let after = null;

  function close() {
    if (page.hidden) return;
    page.hidden = true;
    after();
  }
  page.addEventListener("click", (e) => e.target === page && close());
  page.addEventListener("keydown", (e) => { // it is all there is: the keys stay with it
    if (e.key === "Tab") e.preventDefault();
  });

  return {
    page,
    home: roll,
    get shown() {
      return !page.hidden;
    },
    open({ x, y, w }, done) {
      after = done;
      page.hidden = false;
      roll.focus({ preventScroll: true });
      if (still()) return;
      const to = paper.getBoundingClientRect();
      const rolled = `${Math.round(to.height / 2 - 12)}px`;
      const shut = `inset(${rolled} -40px)`;
      const small = Math.min(1, (w * 0.5) / to.width);
      const [dx, dy] = [x + w / 2 - to.x - to.width / 2, y - to.y - to.height / 2];
      const all = COMES + OPENS;
      paper.animate([
        { transform: `translate(${dx}px, ${dy + 60 * small}px) rotate(90deg) scale(${small})`, opacity: 0, easing: "ease-out" },
        { transform: `translate(${dx}px, ${dy - 70}px) rotate(90deg) scale(${small})`, opacity: 1, offset: 0.24, easing: "ease-in-out" },
        { transform: "none", opacity: 1, offset: COMES / all },
        { transform: "none", opacity: 1 },
      ], { duration: all });
      const open = { duration: OPENS, delay: COMES, fill: "backwards", easing: "cubic-bezier(.3, 0, .2, 1)" };
      paper.querySelector(".box-sheets").animate([{ clipPath: shut }, { clipPath: "inset(0 -40px)" }], open);
      const [upper, lower] = paper.querySelectorAll(".box-rod");
      upper.animate([{ translate: `0 ${rolled}` }, { translate: "0 0" }], open);
      lower.animate([{ translate: `0 -${rolled}` }, { translate: "0 0" }], open);
    },
    close,
  };
}
