// The conversation in a session's view (#1172): src/fleet/chat.js. Reading the file is chat.rs's, with tests there.
import assert from "node:assert/strict";
import { test } from "node:test";
import { above as placed, EMPTY, joined, quiet, reached, shows, withPage } from "./fleet/chat.js";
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
  assert.deepEqual(above(said, { prompt: "Look at this", message: "Done: **all** of it, and more" }), [it("First."), ran(2)]);
  assert.deepEqual(above(said, { prompt: "", message: "" }), said, "a card with no words hides nothing");
  assert.deepEqual(above(said, { prompt: "Another", message: "Not it" }), said);
  assert.deepEqual(above([you("a"), it("same"), it("same")], { prompt: "a", message: "same" }), [it("same")], "only the last");
  assert.deepEqual(above([ran(1), it("m"), ran(2)], { prompt: "", message: "m" }), [ran(1)], "what ran after it comes with the next");
});

test("a prompt is known by its words, whatever marks the card took off", () => {
  const typed = "Run `make lint` and **fix** it:\n\n- the [docs](https://example.org/a)\n- the _rest_ of it";
  for (const prompt of [plainText(typed), "Run make lint and fix it: the docs the rest of it"]) assert.deepEqual(above([you(typed), it("a")], { prompt, message: "" }), [it("a")], prompt);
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

const T = 1_800_000_000;
const timed = (kind, text, sec) => ({ kind, text, at: new Date((T + sec) * 1000 + 700).toISOString() });
const heard = (message, sec) => ({ prompt: "", message, messageAt: T + sec });

test("the chat goes no further than the card: what the file holds beyond it waits", () => {
  const said = [timed("you", "go", 0), timed("agent", "Done.", 5), timed("you", "more", 9), ran(1), timed("agent", "Looking.", 12), ran(2), timed("you", "and this", 30)];
  assert.deepEqual(reached(said, heard("Done.", 5)), { n: 1, end: 1 });
  assert.deepEqual(reached(said, heard("Looking.", 12)), { n: 4, end: 4 });
  assert.deepEqual(reached(said, heard("Not filed yet", 14)), { n: -1, end: 6 }, "what is newer than the card waits though the file lacks its message");
  assert.deepEqual(reached(said, heard("Done.", 40)), { n: -1, end: 7 }, "a new message in the words of an old one is not the old one");
  const close = [timed("agent", "Step one.", 12), timed("agent", "Step two.", 20)];
  assert.deepEqual(reached(close, heard("Step one.", 20)), { n: 0, end: 0 }, "also what was said in the very second of the card");
  assert.deepEqual(reached(said, { message: "" }), { n: -1, end: 7 }, "a card with no message holds nothing back");
  assert.deepEqual(reached(said.map((s) => ({ ...s, at: null })), heard("Looking.", 12)), { n: 4, end: 4 }, "with no times the last message is compared");
  assert.deepEqual(above(said, { ...heard("Looking.", 12), prompt: "more" }).map((s) => s.text ?? s.count), ["go", "Done.", 1]);
});

test("a long message is known by its beginning, a short one only whole", () => {
  const long = `See [the guide](https://example.org/${"a".repeat(30)}) and ${"words of it ".repeat(40)}`;
  const link = `${"Many words before. ".repeat(14)}[here](https://example.org/a/long/address/that/is/cut) and after`;
  assert.ok(shows(long, long.slice(0, 600), true) && shows(link, link.slice(0, 600), true), "also where the cut is in a link");
  assert.ok(shows("Look: this and that", "Look: <pasted_content id=\"0f\"> this </pasted_content id=\"0f\"> and that"), "the tags round a paste are no words");
  assert.ok(!shows("Go on with the second one", "Go"));
  assert.ok(!shows("Go", "Go on with the second one"));
  const address = `https://example.org/${"a".repeat(800)}`;
  assert.ok(shows(address, address.slice(0, 600), true), "a long address is matched by its stored prefix");
  assert.ok(!shows(address.slice(0, 600), address, true), "the stored side is never the drawn side");
  assert.ok(!shows("x".repeat(800), "x".repeat(600)), "a guessed cut length is not used when the cut flag is absent");
});
