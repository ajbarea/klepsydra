// A session's conversation in its view (#1172), the logic with no page: the entries read so far, in order,
// and what of them stands above the message the view shows. The app reads a piece when asked
// (src-tauri/fleet/src/chat.rs); nothing here keeps one past the view.

import { plainText, wholeWords } from "./model.js";

/** The quiet line for the tools an agent ran between two messages. */
export const quiet = (count) => `ran ${count} ${count === 1 ? "command" : "commands"}`;

/** `a`, then `b`; tool runs on both sides of the seam are one line. */
export function joined(a, b) {
  const [last, first] = [a.at(-1), b[0]];
  if (last?.kind !== "tools" || first?.kind !== "tools") return [...a, ...b];
  return [...a.slice(0, -1), { kind: "tools", count: last.count + first.count }, ...b.slice(1)];
}

/** A conversation with nothing read yet: `older` and `newer` are where to read on, `start` says the first message is in. */
export const EMPTY = { said: [], older: null, newer: null, start: false };

/** `talk` with the piece `page` that was read for `asked`: "newest", "older" or "newer". */
export function withPage(talk, page, asked) {
  if (asked === "newest" || page.anew) return { said: page.said, older: page.older, newer: page.newer, start: page.older === null };
  if (asked === "older") return { ...talk, said: joined(page.said, talk.said), older: page.older, start: page.older === null };
  return { ...talk, said: joined(talk.said, page.said), newer: page.newer };
}

/** The letters and digits of `text` as a card shows it: the marks go, a link's address cut with the text too, the tags round a paste, and what a space changed. */
const bare = (text) => (plainText(String(text ?? "").replace(/<\/?pasted_content\b[^>]*(>|$)/g, "").replace(/\]\([^)\s]*$/, "")) ?? "").replace(/[^\p{L}\p{N}]+/gu, "");
/** Whether `text` is the message a card holds as `card`, with its marks or without; of one that was `cut` the card holds only the start. */
export function shows(text, card, cut = false) {
  if (cut && card.trim() && String(text ?? "").trimStart().startsWith(card.trimStart())) return true; // the file trims what it gives
  const [all, words] = [bare(text), bare(cut ? wholeWords(card) : card)]; // half a tag or half an address is in no other text
  if (!words) return Boolean(card?.trim()) && String(text).trim() === card.trim();
  return all === words || (cut && all.startsWith(words));
}

const second = (entry) => (entry.at ? Math.floor(Date.parse(entry.at) / 1000) : null);
/** Whether `entry` was said after the second `at`; one with no time of its own was not. */
export const after = (entry, at) => Boolean(at) && second(entry) !== null && second(entry) > at;

/**
 * How far the card (`message`, said at `messageAt`) has come in `said`: `n` is its message's place, -1 where `said` does
 * not hold it, and what stands from `end` on is newer than it. The file runs ahead of the card while a tool runs, and the
 * card of the file for a moment after each message; the view follows the card.
 */
export function reached(said, { message, messageAt, messageCut }) {
  if (!message?.trim()) return { n: -1, end: said.length };
  let end = said.length;
  for (let n = said.length - 1; n >= 0; n--) {
    const s = said[n];
    if (s.kind === "tools") continue;
    if (s.kind === "agent" && shows(s.text, message, messageCut)) return { n, end: n };
    if (after(s, messageAt)) end = n;
    else if (s.kind === "agent" && !(messageAt && second(s) === messageAt)) break; // an older one with the same words is another message
  }
  return { n: -1, end };
}

/**
 * What stands above the view's own message: `said` as far as the card has come, but for the prompt and the message the
 * view shows itself, each entry with its place `n` in `said`, which nothing that is hidden moves.
 */
export function above(said, card) {
  const { end } = reached(said, card);
  const you = said.findLastIndex((s, n) => n < end && s.kind === "you");
  const out = [];
  for (const [n, item] of said.slice(0, end).entries()) {
    if (n === you && shows(item.text, card.asked, card.askedCut)) continue;
    const last = out.at(-1);
    if (item.kind === "tools" && last?.item.kind === "tools") out[out.length - 1] = { ...last, item: { kind: "tools", count: last.item.count + item.count } };
    else out.push({ item, n });
  }
  return out;
}
