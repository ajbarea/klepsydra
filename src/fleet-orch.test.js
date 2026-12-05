import { test } from "node:test";
import assert from "node:assert/strict";
import { holderAt, liveSpans, orchestratorDay } from "./fleet/orch.js";

const END = 100_000;
const H = 3600;
const faceOf = (m) => ({ name: m.character, accent: m.character === "Athena" ? "#7A8B3C" : "#E69F00", portrait: `${m.character}.webp`, id: m.id });
// A session from [[t, state], ...]: each state runs to the next, the last to END.
const session = (id, character, states) => ({
  id,
  character,
  events: [],
  segments: states.map(([t, state], i) => ({ start: t, end: i + 1 < states.length ? states[i + 1][0] : END, state })),
});
const asks = (day) => day.segs.filter((s) => s.state === "waiting_you").map((s) => [s.start, s.end]);
const names = (day) => day.holders.map((h) => h.name);

test("live spans: a resumed session has two, an ended one stops at its end", () => {
  const s = session("a", "Hephaestus", [[0, "working"], [H, "ended"], [2 * H, "working"]]);
  assert.deepEqual(liveSpans(s, END), [[0, H], [2 * H, END]]);
  assert.deepEqual(liveSpans(session("b", "Athena", [[0, "working"], [H, "ended"]]), END), [[0, H]]);
});

// The input matrix (#764 review): the older or the newer session, each
// asking, working, ended, never ended or resumed while the other runs.
// Wherever an ask falls, it shows on the row; the role always goes to the
// session that most recently started or resumed.
const OLD = 0, NEW = 10 * H, OVERLAP_END = 10.5 * H;
const shapes = {
  asking: (t0) => [[t0, "working"], [NEW + 600, "waiting_you"], [NEW + 1200, "working"], [OVERLAP_END + H, "ended"]],
  working: (t0) => [[t0, "working"], [OVERLAP_END + H, "ended"]],
  ended: (t0) => [[t0, "working"], [OVERLAP_END, "ended"]],
  unended: (t0) => [[t0, "working"]],
  resumed: (t0) => [[t0, "working"], [NEW + 300, "ended"], [OVERLAP_END + 2 * H, "working"]],
};
for (const [older, olderShape] of Object.entries(shapes)) {
  for (const [newer, newerShape] of Object.entries(shapes)) {
    test(`orchestrator row: older ${older}, newer ${newer}`, () => {
      const heph = session("h", "Hephaestus", olderShape(OLD));
      const athena = session("a", "Athena", newerShape(NEW));
      const day = orchestratorDay([athena, heph], END, faceOf);
      // Every ask either session made, inside the window, shows on the row.
      for (const s of [heph, athena]) {
        for (const sg of s.segments.filter((x) => x.state === "waiting_you")) {
          assert.ok(asks(day).some(([a, b]) => a <= sg.start && b >= sg.end), `${s.character}'s ask at ${sg.start} shows`);
        }
      }
      // At each moment the holder is the live session that most recently started or resumed.
      for (let t = 0; t < END; t += 600) {
        // Ties go to the session that started later (Athena here).
        const live = [heph, athena]
          .map((s, i) => ({ s, i, spans: liveSpans(s, END).filter(([a, b]) => a <= t && b > t) }))
          .filter((x) => x.spans.length)
          .sort((x, y) => y.spans[0][0] - x.spans[0][0] || y.i - x.i);
        const want = live[0]?.s.character ?? null;
        assert.equal(holderAt(day, t)?.name ?? null, want, `holder at ${t}`);
      }
      // The label's holder is the stretch that reaches now, and only that.
      const nowHolder = holderAt(day, END - 1)?.name ?? null;
      assert.equal(day.now?.name ?? null, nowHolder);
      // The one session the row stands for now: the holder at the end, else the last that held it.
      const lastHeld = (() => { for (let t = END - 1; t >= 0; t -= 60) { const h = holderAt(day, t); if (h) return h.id; } return null; })();
      assert.equal(day.current?.id ?? null, lastHeld, "current is the holder now, else the last holder");
      // The water covers each holder's stretch, and nothing it shows lies outside the window.
      for (const s of day.segs) assert.ok(s.start >= 0 && s.end <= END && s.end > s.start);
    });
  }
}

test("a restart under the same face is no handover; a change of face is one, with the incoming face", () => {
  const day = orchestratorDay(
    [
      session("h1", "Hephaestus", [[0, "working"], [2 * H, "ended"]]),
      session("h2", "Hephaestus", [[2 * H, "working"], [4 * H, "ended"]]),
      session("a", "Athena", [[4 * H, "working"]]),
    ],
    END,
    faceOf,
  );
  assert.deepEqual(names(day), ["Hephaestus", "Athena"]);
  assert.deepEqual(day.handovers.map((h) => [h.from, h.to, h.at, h.portrait]), [["Hephaestus", "Athena", 4 * H, "Athena.webp"]]);
  assert.equal(day.now.name, "Athena");
});

test("nobody holding at the end: a dry bed, and the last holder named as last", () => {
  const day = orchestratorDay([session("h", "Hephaestus", [[0, "working"], [H, "ended"]])], END, faceOf);
  assert.equal(day.now, null);
  assert.equal(day.holders.at(-1).name, "Hephaestus");
  assert.equal(day.segs.at(-1).state, "ended");
  assert.equal(day.segs.at(-1).end, END);
});

test("two sessions starting the same second: the same one holds, whatever the input order", () => {
  const a = session("a", "Athena", [[0, "working"]]);
  const h = session("h", "Hephaestus", [[0, "working"]]);
  assert.equal(orchestratorDay([a, h], END, faceOf).now.name, orchestratorDay([h, a], END, faceOf).now.name);
});
