// A session's conversation in its view (#1172), the logic with no page: the entries read so far, in order,
// and what of them stands above the message the view shows. The app reads a piece when asked
// (src-tauri/fleet/src/chat.rs); nothing here keeps one past the view.

import { plainText } from "./model.js";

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

/** The letters and digits of `text` as a card shows it: the marks go, and so does what a cut or a space changed. */
const bare = (text) => (plainText(String(text ?? "")) ?? "").replace(/[^\p{L}\p{N}]+/gu, "");
/** Whether `text` is what the card shows as `card`: its words may be cut there, and its marks gone. */
export function shows(text, card) {
  const words = bare(card);
  return words ? bare(text).startsWith(words) : Boolean(card?.trim()) && String(text).trim() === card.trim();
}

/**
 * What stands above the view's own message: all of `said` but the prompt and the message the view shows itself
 * (`prompt`, `message`: as the card has them), each with its place `n` in `said`, which nothing that is hidden moves.
 */
export function above(said, { prompt, message }) {
  const lastOf = (kind) => said.findLastIndex((s) => s.kind === kind);
  const [you, agent] = [lastOf("you"), lastOf("agent")];
  const hidden = new Set();
  if (agent >= 0 && shows(said[agent].text, message)) hidden.add(agent);
  if (you >= 0 && shows(said[you].text, prompt)) hidden.add(you);
  const out = [];
  said.forEach((item, n) => {
    if (hidden.has(n)) return;
    const last = out.at(-1);
    if (item.kind === "tools" && last?.item.kind === "tools") out[out.length - 1] = { ...last, item: { kind: "tools", count: last.item.count + item.count } };
    else out.push({ item, n });
  });
  return out;
}

/** How many of the agent's and the person's messages `said` holds: what "new" counts. */
export const messagesIn = (said) => said.filter((s) => s.kind !== "tools").length;
