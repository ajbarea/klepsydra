// What the shows at the end of a board have in common (#1314): when the medal lands, how much more each medal gets, and the
// beats that are heard with what is seen. Each game's own show is in its picture (scene.js, escape-scene.js).

/** Seconds from the show's first moment until the word and the medal land. */
export const LANDS_S = 0.3;
/** How much there is of what a finish throws up, by medal: it grows with how well it went, never by chance. A board without one has the least. */
const MUCH = { bronze: 1, silver: 1.3, gold: 1.7, olympian: 2.3 };
export const much = (medal) => MUCH[medal] ?? MUCH.bronze;

/** Plays the beats of `list`, `[second, name]` in order, as `pass(t)` comes by them. With `still`, where a show is over at once, only those that are no roll of clicks. */
export function beats(list, play, still) {
  const left = still ? list.filter(([, name]) => name !== "krotala") : [...list];
  return (t) => {
    while (left.length && left[0][0] <= t) play(left.shift()[1]);
  };
}
