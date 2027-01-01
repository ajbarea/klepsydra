import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { CARD_CHARS, VIEW_CHARS, decoded, factsOf, growFrom, isMessageCut, isWholeOf, messageSource } from "./fleet/sessionview.js";
import { card, previewText, KEPT_CHARS } from "./fleet/model.js";

const hook = readFileSync(new URL("../hooks/klepsydra-fleet.sh", import.meta.url), "utf8");

test("the view's limits are the hook's", () => {
  assert.equal(Number(hook.match(/^PROMPT_CHARS=(\d+)$/m)[1]), CARD_CHARS + 1);
  assert.equal(Number(hook.match(/^MESSAGE_CHARS=(\d+)$/m)[1]), VIEW_CHARS);
});

test("a cut message says so until the whole one is read", () => {
  assert.equal(messageSource({ message: "short", messageCut: false }, null), "short");
  assert.equal(isMessageCut({ message: "short", messageCut: false }, null), false);
  assert.equal(messageSource({ message: "long", messageCut: true }, null), "long");
  assert.equal(isMessageCut({ message: "long", messageCut: true }, null), true);
  assert.equal(messageSource({ message: "long", messageCut: true }, "long and whole"), "long and whole");
  assert.equal(isMessageCut({ message: "long", messageCut: true }, "long and whole"), false);
  assert.equal(messageSource({ message: "just 300", messageCut: true }, ""), "just 300");
  assert.equal(isMessageCut({ message: "just 300", messageCut: true }, ""), true, "a file with no more to give may hold a cut message, so the mark stays");
  assert.ok(isWholeOf({ message: "long", messageCut: true }, "long and whole"));
  const sent = `\uFEFF${"y".repeat(VIEW_CHARS - 1)}`;
  const card = { message: sent.slice(0, CARD_CHARS), messageCut: true };
  const got = decoded(new TextEncoder().encode(sent));
  assert.ok(got === sent && isWholeOf(card, got) && messageSource(card, got) === sent && !isMessageCut(card, got), "a byte order mark comes through a fetch, a whole read removes the cut");
  for (const other of ["short", "a long", "", null, undefined]) assert.equal(isWholeOf({ message: "long", messageCut: true }, other), false, "another message is never shown as this one");
  assert.ok(isMessageCut({ message: "x", messageCut: true }, "y".repeat(VIEW_CHARS)), "the hook cut this one too");
});

const session = (over) => ({ session_id: "s", status: "working", status_at: 1, ...over });
const cast = { characters: {}, voices: {} };

test("a card says whether its message or prompt was cut at the hook", () => {
  const at = (n) => card(session({ reply: { text: "🙂".repeat(n), at: 1 }, prompt: { text: "p".repeat(n), at: 1 } }), cast, 2000);
  assert.deepEqual([at(CARD_CHARS - 1).messageCut, at(CARD_CHARS - 1).promptCut], [false, false]);
  assert.deepEqual([at(CARD_CHARS).messageCut, at(CARD_CHARS).promptCut], [false, false], "exactly the limit is complete");
  assert.deepEqual([at(CARD_CHARS + 1).messageCut, at(CARD_CHARS + 1).promptCut], [true, true], "characters, not UTF-16 units");
});

test("card text cuts at words and never inside a grapheme", () => {
  assert.equal(previewText("short message", false), "short message");
  assert.equal(previewText("x".repeat(KEPT_CHARS), true), `${"x".repeat(KEPT_CHARS)}…`);

  const sentence = `word ${"x".repeat(KEPT_CHARS)} tail`;
  const shown = previewText(sentence, true);
  assert.match(shown, /…$/);
  assert.equal(shown.includes("tail"), false);

  const family = "👨‍👩‍👧‍👦";
  const flag = "🇺🇸";
  const skin = "👍🏽";
  for (const cluster of [family, flag, skin]) {
    const text = `${"a".repeat(KEPT_CHARS - 1)}${cluster}more`;
    const got = previewText(text, true);
    assert.equal(got.endsWith("…"), true);
    assert.equal(got.includes(cluster), true);
  }
});

test("the facts name every repo and leave out what the card does not have", () => {
  const touched = ["a", "b", "c", "d", "e"].map((repo) => ({ repo, at: 1 }));
  const helper_places = ["f", "a", "f"].map((repo) => ({ repo, at: 1 }));
  const c = card(session({ where: { repo: "klepsydra", worktree: "wt", branch: "b1" }, touched, helper_places }), cast, 2000);
  const facts = Object.fromEntries(factsOf(c));
  assert.equal(facts.Repo, "klepsydra / wt");
  assert.equal(facts.Branch, "b1");
  assert.equal(facts["Also in"], "a, b, c, d, e");
  assert.equal(facts["Helpers in"], "f");
  assert.equal("Account" in facts, false, "only while the cards differ in it, as on the wall");
  const all = { place: { repo: "r" }, alsoIn: [], helpersIn: [], account: "work", showAccount: true, crew: "2 agents", delegate: "agy", ledger: { full: "12 calls" } };
  assert.deepEqual(factsOf(all), [["Repo", "r"], ["Account", "work"], ["Helpers", "2 agents, delegated to agy"], ["Today", "12 calls"]]);
  assert.deepEqual(Object.keys(Object.fromEntries(factsOf(card(session(), cast, 2000)))).includes("Repo"), false);
});

test("the view grows out of its card: same corner, same width, cut to the card's height", () => {
  const got = growFrom({ left: 100, top: 50, width: 400, height: 200 }, { left: 300, top: 100, width: 1200, height: 800 });
  assert.equal(got.transform, `translate(-200px, -50px) scale(${400 / 1200})`);
  assert.equal(got.clipPath, "inset(0 0 25.00% 0 round 14px)");
  assert.equal(growFrom({ left: 0, top: 0, width: 0, height: 0 }, { left: 0, top: 0, width: 5, height: 5 }), null, "a card not drawn");
});

test("the view's cut mark uses visually hidden text, not aria-label on <p>", () => {
  const html = readFileSync(new URL("./wall.html", import.meta.url), "utf8");
  const line = html.match(/<p class="view-cut"[^>]*>.*?<\/p>/)?.[0];
  assert.ok(line, "view-cut element present in wall.html");
  assert.doesNotMatch(line, /aria-label=/);
  assert.match(line, /<span aria-hidden="true">…<\/span><span class="visually-hidden">Message truncated<\/span>/);
});
