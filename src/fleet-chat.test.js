// The conversation in a session's view (#1172): src/fleet/chat.js. Reading the file is chat.rs's, with tests there.
import assert from "node:assert/strict";
import { test } from "node:test";
import { above as placed, EMPTY, joined, messagesIn, quiet, withPage } from "./fleet/chat.js";
import { plainText } from "./fleet/model.js";

const above = (...args) => placed(...args).map(({ item }) => item);
const you = (text) => ({ kind: "you", text, at: null });
const it = (text) => ({ kind: "agent", text, at: null });
const ran = (count) => ({ kind: "tools", count });
const page = (said, older, newer, more = {}) => ({ said, older, newer, more: false, anew: false, ...more });

test("tool runs are one quiet line, across the seam of two pieces too", () => {
  assert.deepEqual([quiet(1), quiet(6)], ["ran 1 command", "ran 6 commands"]);
  assert.deepEqual(joined([you("a"), ran(2)], [ran(3), it("b")]), [you("a"), ran(5), it("b")]);
  assert.deepEqual(joined([ran(2)], [it("b")]), [ran(2), it("b")]);
  assert.deepEqual(joined([], []), []);
});

test("older pieces go before what is read, newer ones after, and the start is known", () => {
  let talk = withPage(EMPTY, page([ran(1), it("c")], 50, 90), "newest");
  assert.deepEqual([talk.older, talk.newer, talk.start], [50, 90, false]);
  talk = withPage(talk, page([you("a"), ran(2)], null, 50), "older");
  assert.deepEqual(talk, { said: [you("a"), ran(3), it("c")], older: null, newer: 90, start: true });
  talk = withPage(talk, page([you("d")], null, 120), "newer");
  assert.deepEqual([talk.said.at(-1), talk.newer, talk.older, talk.start], [you("d"), 120, null, true]);
});

test("a file that took the last one's place begins anew", () => {
  const talk = withPage({ said: [you("old")], older: null, newer: 900, start: true }, page([it("new")], 10, 40, { anew: true }), "newer");
  assert.deepEqual(talk, { said: [it("new")], older: 10, newer: 40, start: false });
});

test("the message and the prompt the view shows itself are not said twice", () => {
  const said = [you("Look at\n\nthis"), it("First."), ran(2), it("Done: **all** of it, and more")];
  assert.deepEqual(above(said, { prompt: "Look at this", message: "Done: **all** of it" }), [it("First."), ran(2)]);
  assert.deepEqual(above(said, { prompt: "", message: "" }), said, "a card with no words hides nothing");
  assert.deepEqual(above(said, { prompt: "Another", message: "Not it" }), said);
  assert.deepEqual(above([you("a"), it("same"), it("same")], { prompt: "a", message: "same" }), [it("same")], "only the last");
  assert.deepEqual(above([ran(1), it("m"), ran(2)], { prompt: "", message: "m" }), [ran(3)]);
});

test("a prompt is known by its words, whatever marks the card took off and wherever it was cut", () => {
  const typed = "Run `make lint` and **fix** it:\n\n- the [docs](https://example.org/a)\n- the _rest_ of it";
  for (const prompt of [plainText(typed), plainText(typed).slice(0, 25), "Run make lint and fix it: "]) assert.deepEqual(above([you(typed), it("a")], { prompt, message: "" }), [it("a")], prompt);
  assert.deepEqual(above([you("👍"), it("a")], { prompt: "👍", message: "" }), [it("a")]);
  assert.deepEqual(above([you("👍"), it("a")], { prompt: "🎉", message: "" }), [you("👍"), it("a")], "signs alone are compared as they are");
});

test("an entry keeps its place when one before it is shown again", () => {
  const said = [you("a"), ran(1), it("b"), ran(2), it("c")];
  const at = (card) => new Map(placed(said, card).map(({ item, n }) => [item.text ?? item.count, n]));
  const [before, after] = [at({ prompt: "a", message: "c" }), at({ prompt: "d", message: "c" })];
  assert.deepEqual([before.get("b"), before.has("a")], [2, false]);
  for (const [words, n] of before) assert.equal(after.get(words), n);
});

test("what is new counts messages, not tool runs", () => {
  assert.equal(messagesIn([ran(4), it("a"), you("b"), ran(1)]), 2);
});
