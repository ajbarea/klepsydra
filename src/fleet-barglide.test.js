import assert from "node:assert/strict";
import test from "node:test";
import { createBarGlide } from "./fleet/barglide.js";

/** A stand-in for the page's bar: `lay({ name: [x, y] }, tall, slim)` lays its parts out, one it does not name is out of sight. */
function page() {
  const parts = {};
  let slim = false;
  const bar = { offsetHeight: 82, style: {}, querySelectorAll: () => Object.values(parts) };
  globalThis.document = { body: { classList: { contains: (c) => c === "streams-slim" && slim } } };
  const lay = (at, tall, isSlim) => {
    slim = isSlim;
    bar.offsetHeight = tall;
    for (const name of Object.keys(at)) parts[name] ??= { style: {} };
    for (const [name, el] of Object.entries(parts)) {
      el.checkVisibility = () => name in at;
      el.getBoundingClientRect = () => {
        const [dx, dy] = (el.style.translate || "0px 0px").split(" ").map(parseFloat);
        return { left: at[name][0] + dx, top: at[name][1] + dy };
      };
    }
  };
  return { bar, parts, lay, glide: createBarGlide(bar) };
}

test("#1244: each control goes from where it stood to where it stands, and is left as it was found", () => {
  const { bar, parts, lay, glide } = page();
  lay({ pill: [90, 6], day: [12, 48], gear: [400, 48] }, 82, false);
  const was = glide.hold();
  lay({ pill: [34, 3], day: [418, 3], more: [360, 3] }, 32, true);
  assert.equal(glide.from(was), 50, "its foot stood 50 px lower");
  assert.deepEqual([parts.pill.style.translate, parts.day.style.translate], ["56px 3px", "-406px 45px"], "at first each is drawn where it was");
  assert.equal(parts.more.style.opacity, "0", "one that was not there comes up");
  assert.ok(!parts.gear.style.translate && glide.moving);
  glide.step(.5);
  assert.equal(parts.day.style.translate, "-203px 22.5px");
  glide.step(0);
  assert.deepEqual([parts.pill, parts.day, parts.more].map((el) => [el.style.translate || "", el.style.opacity || ""]), [["", ""], ["", ""], ["", ""]]);
  assert.ok(!glide.moving && !bar.style.clipPath);
  glide.step(.5); // the rows on a glide of their own
  assert.ok(!parts.day.style.translate && !parts.more.style.opacity && !bar.style.clipPath, "a move that is over is not made again");
  assert.ok(!glide.moving, "and the bar is not on its way for it");
});

test("a change back halfway goes on from where each is drawn", () => {
  const { bar, parts, lay, glide } = page();
  const [wide, slim] = [{ day: [12, 48] }, { day: [418, 3] }];
  lay(wide, 82, false);
  let was = glide.hold();
  lay(slim, 32, true);
  glide.from(was);
  glide.step(.5);
  was = glide.hold();
  assert.equal(was.tall, 57);
  glide.step(0); // the clock lays its rows out anew
  lay(wide, 82, false);
  assert.equal(glide.from(was), -25);
  assert.equal(parts.day.style.translate, "203px -22.5px");
  assert.equal(bar.style.clipPath, "inset(0 0 25px)", "growing, it covers none of the streams");
});

test("a bar that keeps its size stays put: a new count or chip is no move", () => {
  const { parts, lay, glide } = page();
  lay({ day: [12, 48] }, 82, false);
  const was = glide.hold();
  lay({ day: [40, 48], chip: [12, 6] }, 82, false);
  assert.equal(glide.from(was), 0);
  assert.ok(!glide.moving && !parts.day.style.translate && !parts.chip.style.opacity);
});
