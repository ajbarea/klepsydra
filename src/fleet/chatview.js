// The conversation in the session view (#1172): older messages above the current one, read in pieces as they
// are scrolled to, in the PC's own window. chat.js keeps their order; wall.js says which card is open.

import { above, EMPTY, messagesIn, quiet, withPage } from "./chat.js";
import { say, syncChildren } from "./dom.js";
import { readable } from "./sessionview.js";

/** How near the top of what is read the next older piece is asked for, in heights of the view. */
const AHEAD = 1.5;

/**
 * `view` is the dialog; `read(id, { before, after })` asks the app for a piece (null: the session has no file to
 * read, and the view stays as it was); `copy(text)` puts it on the clipboard; `failed(err)` logs.
 */
export function createChat({ view, read, copy = (text) => navigator.clipboard.writeText(text), failed = () => {} }) {
  const $ = (q) => view.querySelector(q);
  const [text, list, now, newest] = [$(".view-text"), $(".view-chat"), $(".view-now"), $(".view-newest")];
  const head = $(".view-head");
  let id = null; // whose conversation it is
  let card = null; // its card, as last filled
  let talk = EMPTY;
  let asking = null; // the read under way, so that a piece is asked for once
  let again = false; // a newer message came during it
  let fresh = 0; // messages that came in since the current one was last on screen
  let keys = [];

  const on = () => talk !== EMPTY;
  const top = (el) => el.getBoundingClientRect().top - text.getBoundingClientRect().top;
  /** Whether the current message is where the view opens: nothing of it is hidden above. */
  const atNow = () => top(now) >= head.offsetHeight - 2 && top(now) < text.clientHeight - 40;

  /** Run `change`, and keep what is being read where it is on the screen: the line at the top of the text. */
  function held(change, moved = () => null) {
    const from = head.offsetHeight;
    const reading = [...list.children, ...now.children].find((el) => el.checkVisibility() && top(el) + el.offsetHeight > from + 1);
    const was = reading && top(reading);
    change();
    const same = (reading && moved(reading)) || reading;
    if (same?.isConnected && same.checkVisibility()) text.scrollTop += top(same) - was;
  }

  function entry(item) {
    const el = document.createElement(item.kind === "tools" ? "p" : "article");
    el.className = `chat-${item.kind}`;
    if (item.kind === "tools") return el;
    const words = Object.assign(document.createElement("p"), { className: "chat-words" });
    if (item.kind === "you") {
      el.append(Object.assign(document.createElement("h4"), { textContent: "You" }), words);
      return el;
    }
    const button = Object.assign(document.createElement("button"), { type: "button", className: "chat-copy", textContent: "Copy" }); // raw-ok: one part for every button is #1125's
    button.setAttribute("aria-label", "Copy this answer");
    el.append(words, button);
    return el;
  }

  function draw() {
    const items = above(talk.said, { prompt: card?.prompt, message: card?.message });
    // Counted from the end, so that an older piece leaves the rest their elements.
    keys = items.map((item, i) => ({ item, key: `${item.kind}${items.length - i}` }));
    syncChildren(list, keys, (k) => k.key, (k) => entry(k.item), (el, { item }) => {
      const words = item.kind === "tools" ? quiet(item.count) : item.kind === "you" ? item.text : readable(item.text);
      const line = item.kind === "tools" ? el : el.querySelector(".chat-words");
      if (line.textContent !== words) line.textContent = words;
    });
    list.hidden = !on();
    view.toggleAttribute("data-chat", on());
    list.dataset.start = talk.start;
    mark();
  }

  function mark() {
    const here = !on() || atNow();
    if (here) fresh = 0;
    newest.hidden = here;
    newest.textContent = fresh ? `Jump to newest (${fresh} new)` : "Jump to newest";
  }

  async function ask(what) {
    if (asking) {
      again ||= what === "newer";
      return;
    }
    const mine = id;
    asking = what;
    try {
      const page = await read(mine, { before: what === "older" ? talk.older : null, after: what === "newer" ? talk.newer : null });
      if (id !== mine) return;
      if (!page) return; // no file to read: the view stays as it is
      const came = what === "newer" && !page.anew ? messagesIn(page.said) : 0;
      if (came && !atNow()) fresh += came;
      held(() => {
        talk = withPage(talk, page, what);
        draw();
      });
      again ||= page.more;
    } catch (err) {
      if (id === mine) failed(err);
    } finally {
      if (id === mine) {
        asking = null;
        if (again) {
          again = false;
          ask("newer");
        } else reach();
      }
    }
  }

  /** Ask for the next older piece once the top of what is read is near. */
  function reach() {
    if (on() && talk.older !== null && !asking && text.scrollTop < text.clientHeight * AHEAD) ask("older");
  }

  text.addEventListener("scroll", () => {
    mark();
    reach();
  }, { passive: true });
  newest.addEventListener("click", () => {
    text.scrollTop += top(now) - head.offsetHeight;
    mark();
    text.focus({ preventScroll: true });
  });
  list.addEventListener("click", async (e) => {
    const el = e.target.closest(".chat-copy")?.closest("article");
    if (!el) return;
    const at = [...list.children].indexOf(el);
    const note = $(".view-acts .note");
    try {
      await copy(keys[at].item.text);
      say(note, "Copied.");
    } catch (err) {
      failed(err);
      say(note, "The answer was not copied.");
    }
  });
  // The current message fills the view's height, so that it opens at the top with the older ones out of sight above.
  new ResizeObserver(() => text.style.setProperty("--now-h", `${Math.max(0, text.clientHeight - head.offsetHeight)}px`)).observe(text);

  return {
    /** The view opens on card `c`. */
    open(c) {
      [id, card, talk, asking, again, fresh] = [c.id, c, EMPTY, null, false, 0];
      draw();
      ask("newest");
    },
    /** The view shuts: nothing is read, and nothing kept. */
    close() {
      [id, card, talk, asking, again, fresh] = [null, null, EMPTY, null, false, 0];
      list.replaceChildren();
      draw();
    },
    /** The open card as now painted; `fill` writes the current part. Its last message goes up into the conversation where it stood. */
    follow(c, fill) {
      const was = card;
      if (c.id !== id || !on()) {
        card = c;
        fill();
        return;
      }
      const newer = c.message !== was.message || c.messageAt !== was.messageAt || c.prompt !== was.prompt;
      const read = now.querySelector(".view-message");
      held(() => {
        card = c;
        fill();
        draw();
      }, (el) => (c.message !== was.message && el === read ? [...list.querySelectorAll(".chat-agent")].at(-1) : null));
      if (newer) ask("newer");
    },
  };
}
