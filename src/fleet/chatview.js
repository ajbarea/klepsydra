// The conversation in the session view (#1172): older messages above the current one, read in pieces as they
// are scrolled to, in the PC's own window. chat.js keeps their order; wall.js says which card is open.

import { above, EMPTY, messagesIn, quiet, shows, withPage } from "./chat.js";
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
  let opening = 0; // which opening of the view it is: a read that ends after its own is dropped
  let id = null; // whose conversation it is
  let card = null; // its card, as last filled
  let talk = EMPTY;
  let asking = null; // the read under way, so that a piece is asked for once
  let again = false; // a newer message came during it
  let fresh = 0; // messages that came in since the current one was last on screen
  let entries = new Map(); // what is drawn, by key
  let prepended = 0; // how many entries came in above the first piece: a key counts from there, so that nothing renames the rest
  let carried = []; // messages the card showed that the file does not hold yet: they stand at the end until it does
  let place = null; // what is read: its first element in sight under the head, where that stands, and how high it is
  let laid = ""; // the shape the place was taken in

  const on = () => talk !== EMPTY;
  /** Whether the words are there to be read: the character can stand alone, with a question that waits. */
  const shown = () => !on() || list.checkVisibility();
  const firstNow = () => [...now.children].find((el) => el.checkVisibility()) ?? now;
  /** Tops from the pinned head's foot, in the page's own pixels: the view opens scaled, growing out of its card. */
  function tops() {
    const box = text.getBoundingClientRect();
    const [scale, from] = [box.width / text.offsetWidth || 1, box.top];
    return (el) => (el.getBoundingClientRect().top - from) / scale - head.offsetHeight;
  }
  /** Whether the current message is what is read, from its first line down to its last. */
  const atNow = () => tops()(firstNow()) < 40;
  const shape = () => [text.clientWidth, text.clientHeight, head.offsetHeight, shown()].join();

  /** Take down what is being read. */
  function note() {
    if (!shown()) return;
    const top = tops();
    const el = [...list.children, ...now.children].find((e) => e.checkVisibility() && top(e) + e.offsetHeight > 1);
    place = el ? { el, at: top(el), high: el.offsetHeight } : null;
  }

  /** Put it back where it stood; within a message whose lines now break elsewhere, as far down in it. */
  function keep() {
    if (!place?.el.isConnected || !place.el.checkVisibility() || !shown()) return;
    const { el, at, high } = place;
    text.scrollTop += tops()(el) - (at < 0 && high ? (at * el.offsetHeight) / high : at);
  }

  /** The view has another shape (the window, the line between the two sides, the words hidden or back): the place holds. */
  function settle() {
    fit();
    keep();
    laid = shape();
    mark();
    reach();
  }

  /** Run `change` and keep the place; `moved` says where an element's words went. */
  function held(change, moved = () => null) {
    if (shape() !== laid) settle();
    note();
    const [was, high] = [on(), head.offsetHeight];
    change();
    if (place) {
      if (!was && on()) place.at += high - head.offsetHeight; // the first piece pins the head: the words stay where they are on the screen
      place.el = moved(place.el) ?? place.el;
    }
    keep();
    laid = shape();
    note();
    mark();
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
    el.append(words, button);
    return el;
  }

  /** The current message fills the view's height, so that it opens at the top with the older ones out of sight above. */
  function fit() {
    text.style.setProperty("--now-h", on() && shown() ? `${Math.max(0, text.clientHeight - head.offsetHeight)}px` : "0px");
    text.style.setProperty("--head-h", on() ? `${head.offsetHeight}px` : "0px");
  }

  function draw() {
    const lastAgent = talk.said.findLastIndex((s) => s.kind === "agent");
    // The file has caught up once it holds the card's own message: what it still lacks then, it never had.
    const caughtUp = lastAgent >= 0 && shows(talk.said[lastAgent].text, card?.message);
    for (const c of carried) c.n = talk.said.findIndex((s, n) => n - prepended >= c.from && s.kind === "agent" && shows(s.text, c.raw));
    const became = new Map(carried.filter((c) => c.n >= 0).map((c) => [c.key, `agent${c.n - prepended}`]));
    carried = carried.filter((c) => c.n < 0 && !(caughtUp && lastAgent - prepended >= c.from));
    const items = [
      ...above(talk.said, { prompt: card?.prompt, message: card?.message }).map(({ item, n }) => ({ item, key: `${item.kind}${n - prepended}` })),
      ...carried.map((c) => ({ item: { kind: "agent", text: c.raw, words: c.words }, key: c.key })),
    ];
    entries = new Map(items.map((e) => [e.key, e.item]));
    syncChildren(list, items, (e) => e.key, (e) => entry(e.item), (el, { item }) => {
      const words = item.words ?? (item.kind === "tools" ? quiet(item.count) : item.kind === "you" ? item.text : readable(item.text));
      const line = item.kind === "tools" ? el : el.querySelector(".chat-words");
      if (line.textContent === words) return;
      line.textContent = words;
      el.querySelector(".chat-copy")?.setAttribute("aria-label", `Copy the answer: ${words.slice(0, 60)}`);
    });
    list.hidden = !on();
    view.toggleAttribute("data-chat", on());
    list.dataset.start = talk.start;
    fit(); // before the place is held: an observer would tell a frame late
    return became;
  }
  const drawn = (key) => (key ? list.querySelector(`[data-key="${key}"]`) : null);

  /** One button for both ways: up to the older messages from the current one, else back down to it. */
  function mark() {
    const here = !on() || atNow();
    if (here) fresh = 0;
    newest.hidden = !on() || (here && !list.children.length);
    const words = here ? "Earlier messages" : fresh ? `Jump to newest (${fresh} new)` : "Jump to newest";
    if (newest.textContent !== words) newest.textContent = words;
    // From the current message Tab goes on to the view's own buttons, not up into the history.
    for (const b of list.querySelectorAll(".chat-copy")) b.tabIndex = here ? -1 : 0;
  }

  async function ask(what) {
    if (asking) {
      again ||= what === "newer";
      return;
    }
    const mine = opening;
    asking = what;
    let got = false;
    try {
      const page = await read(id, { before: what === "older" ? talk.older : null, after: what === "newer" ? talk.newer : null });
      if (opening !== mine || !page) return; // shut since, or no file to read: the view stays as it is
      if (what === "newer" && !page.anew) fresh += messagesIn(page.said); // mark() forgets them where the current message is read
      let became;
      held(() => {
        const had = talk.said.length;
        talk = withPage(talk, page, what);
        if (page.anew) [prepended, carried] = [0, []];
        else if (what === "older") prepended += talk.said.length - had;
        became = draw();
      }, (el) => drawn(became.get(el.dataset.key)));
      again ||= page.more;
      got = true;
    } catch (err) {
      if (opening === mine) failed(err);
    } finally {
      if (opening === mine) {
        asking = null;
        if (again) {
          again = false;
          ask("newer");
        } else if (got) reach(); // after a read that failed, the next scroll asks again, never this
      }
    }
  }

  /** Ask for the next older piece once the top of what is read is near. */
  function reach() {
    if (on() && shown() && talk.older !== null && !asking && text.scrollTop < text.clientHeight * AHEAD) ask("older");
  }

  text.addEventListener("scroll", () => {
    if (shape() !== laid) { // the browser's own doing, as when the text got shorter
      settle();
      return;
    }
    note();
    mark();
    reach();
  }, { passive: true });
  text.addEventListener("wheel", reach, { passive: true }); // at the very top nothing scrolls: a piece that could not be read is asked for again
  newest.addEventListener("click", () => {
    const to = atNow() ? (text.clientHeight - head.offsetHeight) * 0.8 : 8; // up: some of the current one stays in sight; down: the gap it opens with
    text.scrollTop += tops()(firstNow()) - to;
    note();
    mark();
    text.focus({ preventScroll: true });
  });
  list.addEventListener("click", async (e) => {
    const el = e.target.closest(".chat-copy")?.closest("article");
    if (!el) return;
    const line = $(".view-acts .note");
    try {
      await copy(entries.get(el.dataset.key).text);
      say(line, "Copied.");
    } catch (err) {
      failed(err);
      say(line, "The answer was not copied.");
    }
  });
  const sized = new ResizeObserver(() => {
    if (on() && shape() !== laid) settle();
  });
  for (const el of [text, head, list]) sized.observe(el);

  function begin(c) {
    opening++;
    [id, card, talk, asking, again, fresh, prepended, carried, place] = [c?.id ?? null, c, EMPTY, null, false, 0, 0, [], null];
    list.replaceChildren();
    draw();
    laid = shape();
    mark();
  }

  return {
    /** The view opens on card `c`. */
    open(c) {
      begin(c);
      ask("newest");
    },
    /** The view shuts: nothing is read, and nothing kept. */
    close() {
      begin(null);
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
      const shownWas = now.querySelector(".view-message");
      let went = null; // the key its last message has in the conversation
      if (c.message !== was.message && was.message) {
        const n = talk.said.findLastIndex((s) => s.kind === "agent");
        if (n >= 0 && shows(talk.said[n].text, was.message)) went = `agent${n - prepended}`;
        else {
          went = `carried${talk.said.length - prepended}-${carried.length}-${was.messageAt}`;
          carried.push({ raw: was.message, words: shownWas.textContent, from: talk.said.length - prepended, key: went });
        }
      }
      held(() => {
        card = c;
        fill();
        draw();
      }, (el) => (el === shownWas ? drawn(went) : null));
      if (newer) ask("newer");
    },
  };
}
