import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { VIEW_CHARS, decoded, factsOf, growFrom, isMessageCut, isWholeOf, messageSource } from "./fleet/sessionview.js";
import { KEPT_CHARS, card, plainText } from "./fleet/model.js";

const hook = readFileSync(new URL("../hooks/klepsydra-fleet.sh", import.meta.url), "utf8");

test("the view's limits are the hook's", () => {
  assert.equal(Number(hook.match(/^PROMPT_CHARS=(\d+)$/m)[1]), KEPT_CHARS + 1, "one more than a card shows says that there is more");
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
  assert.ok(isWholeOf({ message: "long" }, "long and whole"));
  const sent = `\uFEFF${"y".repeat(VIEW_CHARS - 1)}`;
  const card = { message: sent.slice(0, KEPT_CHARS + 1), messageCut: true };
  const got = decoded(new TextEncoder().encode(sent));
  assert.ok(got === sent && isWholeOf(card, got) && messageSource(card, got) === sent && isMessageCut(card, got), "a byte order mark comes through a fetch, so the cut is still counted right");
  for (const other of ["short", "a long", "", null, undefined]) assert.equal(isWholeOf({ message: "long" }, other), false, "another message is never shown as this one");
  assert.ok(isMessageCut({ message: "x", messageCut: true }, "y".repeat(VIEW_CHARS)), "the hook cut this one too");
});

const session = (over) => ({ session_id: "s", status: "working", status_at: 1, ...over });
const cast = { characters: {}, voices: {} };

test("a card says whether its message or prompt was cut at the hook", () => {
  const at = (n) => card(session({ reply: { text: "🙂".repeat(n), at: 1 }, prompt: { text: "p".repeat(n), at: 1 } }), cast, 2000);
  for (const n of [KEPT_CHARS - 1, KEPT_CHARS]) assert.deepEqual([at(n).messageCut, at(n).askedCut], [false, false]);
  assert.deepEqual([at(KEPT_CHARS + 1).messageCut, at(KEPT_CHARS + 1).askedCut], [true, true], "characters, not UTF-16 units");
});

/** What the hook's own program stores of `full`, and what of it a snapshot brings (session.rs). */
function kept(full) {
  const defs = hook.match(/^def (?:clip|told\(\$full\)): .*;$/gm).join("\n");
  const n = (name) => hook.match(new RegExp(`^${name}=(\\d+)$`, "m"))[1];
  const { text, whole } = JSON.parse(execFileSync("jq", ["--argjson", "now", "5", "--argjson", "chars", n("PROMPT_CHARS"), "--argjson", "whole", n("MESSAGE_CHARS"), `${defs}\ntold(.)`], { input: JSON.stringify(full), encoding: "utf8" }));
  return { said: { text, at: 5 }, whole };
}
const cardOf = (full) => {
  const { said, whole } = kept(full);
  return { c: card(session({ reply: said, prompt: said }), cast, 2000), whole };
};

test("a message the hook cut ends in an ellipsis on its card, and one it kept whole does not (#1307)", () => {
  const long = "The words of it go on. ".repeat(60);
  for (const [n, cut] of [[KEPT_CHARS - 1, false], [KEPT_CHARS, false], [KEPT_CHARS + 1, true], [long.length, true]]) {
    const { c, whole } = cardOf(long.slice(0, n).replace(/ $/, "."));
    assert.deepEqual([c.messageCut, c.askedCut, whole !== undefined], [cut, cut, cut], `${n} characters: the view asks for the rest of a cut one, which the record holds`);
    for (const shown of [c.reply, c.prompt]) assert.equal(shown.endsWith("\u2026"), cut, `${n} characters: ${shown.slice(-12)}`);
  }
  assert.equal(cardOf("Short.").c.reply, "Short.");
  assert.equal(card(session({}), cast, 2000).reply, null);
});

test("a cut card ends at the end of a word, whatever marks the message has, and holds nothing the message does not", () => {
  const family = "\u{1f468}\u200d\u{1f469}\u200d\u{1f467}\u200d\u{1f466}";
  const unit = `**Bold words** and [a link](https://example.org/a), \`code\` ${family} \u{1f1eb}\u{1f1f7} \u{1f44d}\u{1f3fd} then more. `;
  const words = new Set(plainText(unit).split(" "));
  for (let lead = 0; lead < [...unit].length; lead++) {
    const { c } = cardOf(`${"x".repeat(lead)} ${unit.repeat(20)}`);
    assert.match(c.reply, /[^\s\u2026]\u2026$/, "one mark, right after a word");
    const last = c.reply.slice(0, -1).split(" ").at(-1);
    assert.ok(words.has(last) || last === "[a", `ends in ${JSON.stringify(last)}`);
  }
});

test("one long word, an address or a big emoji is cut between whole signs, and nothing much is left out", () => {
  const shown = (full) => cardOf(full).c.reply;
  assert.equal(shown("y".repeat(900)), `${"y".repeat(KEPT_CHARS)}\u2026`);
  const address = `See https://example.org/${"a".repeat(900)}`;
  assert.equal(shown(address), `${address.slice(0, KEPT_CHARS)}\u2026`, "an address stays as far as it was kept");
  for (const sign of ["\u{1f468}\u200d\u{1f469}\u200d\u{1f467}\u200d\u{1f466}", "\u{1f1eb}\u{1f1f7}", "\u{1f44d}\u{1f3fd}", "e\u0301"]) {
    for (let lead = 0; lead < [...sign].length; lead++) {
      const got = shown(`${"y".repeat(lead)}${sign.repeat(KEPT_CHARS)}`).slice(lead, -1);
      assert.equal(got.replaceAll(sign, ""), "", `${JSON.stringify(sign)} after ${lead}`);
      assert.ok([...got].length > KEPT_CHARS - lead - [...sign].length, "the last whole one is there");
    }
  }
  assert.equal(shown("\u8a9e".repeat(900)), `${"\u8a9e".repeat(KEPT_CHARS)}\u2026`, "words with no spaces");
  assert.ok(shown(`${"word ".repeat(119)}wait\u2026 ${"word ".repeat(50)}`).endsWith("wait\u2026"), "never two marks");
});

test("a message an older hook cut shorter is a cut one: the reader says so", () => {
  const old = "The words of it go on. ".repeat(20).slice(0, 300);
  const c = card(session({ reply: { text: old, at: 1, cut: true } }), cast, 2000);
  assert.ok(c.messageCut && c.reply.endsWith("on.\u2026"), c.reply.slice(-20));
  assert.equal(card(session({ reply: { text: old, at: 1 } }), cast, 2000).messageCut, false);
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
