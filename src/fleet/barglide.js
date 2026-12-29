// The bar's part in a change of the streams' size (#1244): between two rows and the slim one, each control goes from
// where it stood to where it stands. The clock moves its rows by steps of its own, and calls these with the same ones,
// so the bar and the streams are one move. Where nothing should move the clock takes no steps, and the bar is there at once.

const PARTS = ".tally > *, .room-pill, .view-switch, .size-switch, #ci-open, #health-open, .wrapup-bar, .day-ctl button, .bar-icon, .gear";

export function createBarGlide(bar) {
  let moves = []; // { el, dx, dy }, or { el, fresh } for one that was not there
  let lead = 0; // how far the bar's foot has to go
  let left = 0; // the share of the way that is left
  const parts = () => [...bar.querySelectorAll(PARTS)].filter((el) => el.checkVisibility());
  const at = (el) => { const r = el.getBoundingClientRect(); return { x: r.left, y: r.top }; };
  /** Everything with the share `k` of its way still to go: 1 where it stood, 0 where it stands. */
  function step(k) {
    left = moves.length || lead ? k : 0; // the rows may be on a glide the bar has no part in
    for (const { el, dx, dy, fresh } of moves) {
      if (fresh) el.style.opacity = k ? String(1 - k) : "";
      else el.style.translate = k ? `${dx * k}px ${dy * k}px` : "";
    }
    bar.style.clipPath = k && lead < 0 ? `inset(0 0 ${-lead * k}px)` : ""; // growing, it shows no more than the streams have left it
    if (!k) { moves = []; lead = 0; }
  }
  return {
    step,
    /** Where everything is now, on its way or not. */
    hold: () => ({ tall: bar.offsetHeight + lead * left, moving: left > 0, slim: document.body.classList.contains("streams-slim"), at: new Map(parts().map((el) => [el, at(el)])) }),
    /** The bar is laid out anew: go there from `was` (hold). Says how much lower its foot stood. None of it moves for less than another size. */
    from(was) {
      step(0);
      if (was.slim === document.body.classList.contains("streams-slim") && !was.moving) return 0;
      moves = parts().flatMap((el) => {
        const [a, b] = [was.at.get(el), at(el)];
        if (!a) return [{ el, fresh: true }];
        return Math.abs(a.x - b.x) + Math.abs(a.y - b.y) > .5 ? [{ el, dx: a.x - b.x, dy: a.y - b.y }] : [];
      });
      lead = was.tall - bar.offsetHeight;
      if (moves.length || lead) step(1);
      return lead;
    },
    get moving() { return left > 0; },
  };
}
