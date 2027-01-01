// The session view (#968): what a click on a card opens. The figure stands at the left; at the right is
// everything the card holds, uncut, repainted with each snapshot while it is open. The words come from
// model.js's card; wall.js owns the dialog, its figure and its buttons.

import { say } from "./dom.js";
import { createCopier, renderMarkdown } from "./markdown.js";
import { KEPT_CHARS } from "./model.js";

/** The hook keeps this much of a prompt or message on the card, and this much for the view (klepsydra-fleet.sh). */
export const CARD_CHARS = KEPT_CHARS;
export const VIEW_CHARS = 8000;

/** Whether the view's message is a truncated prefix of the full reply. */
export const isMessageCut = (c, read) =>
  read ? !isWholeOf(c, read) : Boolean(c.messageCut && c.message);

/** The raw markdown source the view shows: the whole one once it is `read`, else the card's. */
export const messageSource = (c, read) => (read && isWholeOf(c, read) ? read : (c.message ?? ""));

/** A fetched message as it was sent: a response's own text() drops a byte order mark that the snapshot keeps. */
export const decoded = (bytes) => new TextDecoder("utf-8", { ignoreBOM: true }).decode(bytes);

/** Whether `read` is the whole of the message card `c` shows, and not one before or after it. */
export const isWholeOf = (c, read) =>
  typeof read === "string" && (c.messageCut
    ? read.startsWith(c.message ?? "") || (typeof c.message === "string" && c.message.startsWith("\uFEFF") && read.startsWith(c.message.slice(1)))
    : read === c.message);

/** The card's facts as rows of a name and a value; one with nothing to say is left out. */
export function factsOf(c) {
  return [
    ["Repo", [c.place?.repo, c.place?.worktree].filter(Boolean).join(" / ")],
    ["Branch", c.place?.branch],
    ["Also in", c.alsoIn.join(", ")],
    ["Helpers in", c.helpersIn.join(", ")],
    ["Model", c.engineInfo?.tooltip],
    ["Account", c.showAccount ? c.account : null],
    ["Helpers", [c.crew, c.delegate && `delegated to ${c.delegate}`].filter(Boolean).join(", ")],
    ["Today", c.ledger?.full],
  ].filter(([, value]) => value);
}

const put = (el, text) => {
  if (el.textContent !== (text ?? "")) el.textContent = text ?? ""; // an unchanged line keeps a reader's selection
  el.hidden = !text;
};

const shownSources = new WeakMap();
const shownCuts = new WeakMap();
/** The raw markdown source last rendered in `el` by `fillTold`. */
export const shownSource = (el) => shownSources.get(el) ?? "";
/** Whether the source last rendered in `el` by `fillTold` was cut. */
export const shownCut = (el) => Boolean(shownCuts.get(el));

/** Fill the view's right side with card `c`; `read` is its whole message once read. */
export function fillTold(view, c, read, copy) {
  const $ = (q) => view.querySelector(q);
  view.dataset.tone = c.tone;
  const mark = $(".view-state .mark");
  if (mark.dataset.badge !== `${c.status}${c.quiet}`) {
    mark.dataset.badge = `${c.status}${c.quiet}`;
    mark.innerHTML = c.badge; // markup built from constants (model.js badgeSvg)
  }
  put($(".view-state .words"), [c.pill.label, c.pill.age].filter(Boolean).join(" "));
  put($(".view-task"), c.task);
  put($(".view-ask"), c.ask);
  put($(".view-error"), c.error);
  const msg = $(".view-message");
  const src = messageSource(c, read);
  const cut = Boolean(src) && isMessageCut(c, read);
  shownSources.set(msg, src);
  shownCuts.set(msg, cut);
  msg.hidden = !src;
  const cutEl = $(".view-cut");
  if (cutEl) cutEl.hidden = !cut;
  const fallbackCopy = copy ?? createCopier({
    onDone: (text) => say($(".view-acts .note"), text),
    onFail: (_err, text) => say($(".view-acts .note"), text),
  });
  renderMarkdown(msg, src, { copy: fallbackCopy, comments: true });
  put($(".view-wrapup"), c.wrapup?.text);
  put($(".view-prompt"), c.prompt);
  $(".view-yours").hidden = !c.prompt;
  const facts = factsOf(c);
  const list = $(".view-facts");
  const now = JSON.stringify(facts);
  if (list.dataset.facts === now) return;
  list.dataset.facts = now;
  list.replaceChildren(...facts.flatMap(([name, value]) => [
    Object.assign(document.createElement("dt"), { textContent: name }),
    Object.assign(document.createElement("dd"), { textContent: value }),
  ]));
}

/** The session has left the wall: the view keeps its last words, and says so. */
export function fillLeft(view) {
  view.dataset.tone = "idle";
  put(view.querySelector(".view-state .words"), "left the wall");
}

/** The opening's first frame: the view drawn over its card, as wide as the card and cut to the card's height. */
export function growFrom(card, view) {
  if (!card?.width || !card.height || !view.width || !view.height) return null;
  const scale = card.width / view.width;
  const below = Math.max(0, 1 - card.height / (view.height * scale));
  return {
    transform: `translate(${card.left - view.left}px, ${card.top - view.top}px) scale(${scale})`,
    clipPath: `inset(0 0 ${(below * 100).toFixed(2)}% 0 round 14px)`,
  };
}
