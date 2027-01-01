// The conversation in the session view (#1172): older messages above the current one, read in pieces as they
// are scrolled to, in the PC's own window. chat.js keeps their order; wall.js says which card is open.

import { above, after, EMPTY, quiet, reached, shows, withPage } from "./chat.js";
import { say, syncChildren } from "./dom.js";
import { createCopier, renderMarkdown } from "./markdown.js";
import { shownCut, shownSource } from "./sessionview.js";

/** How near the top of what is read the next older piece is asked for, in heights of the view. */
const AHEAD = 1.5;

/** How far under the pinned head the current message opens. */
const GAP = 8;

/** How long after a reply's clip its kept copy may still be on its way (keryx encodes it, about 45 ms for each second), in ms. */
const KEPT_LATE = 5000;

const UNSEEN = { last: -1, told: [], at: -Infinity };

function previewOf(el) {
  const parts = [];
  const walk = (n) => {
    if (!n) return;
    if (n.text !== undefined && n.tag === undefined) { parts.push(n.text); return; }
    if (n.nodeType === 3) { parts.push(n.nodeValue); return; }
    if (n.className?.split?.(/\s+/).includes("q-copy")) return;
    const block = /^(?:P|H[1-6]|LI|PRE|BLOCKQUOTE|TR|DIV|TD|TH)$/.test(n.tagName ?? "");
    if (block && parts.length) parts.push(" ");
    for (const k of n.kids ?? n.childNodes ?? []) walk(k);
  };
  walk(el);
  return parts.join("").replace(/\s+/g, " ").trim().slice(0, 60);
}

/**
 * `view` is the dialog; `read(id, { before, after })` asks the app for a piece (null: the session has no file to
 * read, and the view stays as it was); `copy(text)` puts it on the clipboard; `failed(err, what)` logs, `what` being "kept" for the replies that were kept.
 * `sound` plays the replies that were spoken (#1284): `kept(id)` gives the marks of those keryx kept, `button()` a play button,
 * `playing(id, key)` whether message `key` plays, `paint(button, { playing, hidden, words })` shows it, `press(id, { mark, key })` plays or
 * stops it and says why it could not.
 */
export function createChat({ view, read, sound = null, copy = (text) => navigator.clipboard.writeText(text), failed = () => {} }) {
  const $ = (q) => view.querySelector(q);
  const [text, list, now, newest] = [$(".view-text"), $(".view-chat"), $(".view-now"), $(".view-newest")];
  const head = $(".view-head");
  let opening = 0; // which opening of the view it is: a read that ends after its own is dropped
  let id = null; // whose conversation it is
  let card = null; // its card, as last filled
  let talk = EMPTY;
  let asking = null; // the read under way, so that a piece is asked for once
  let again = false; // a newer message came during it
  let seen = UNSEEN; // what had been said when the current message was last on the screen
  let entries = new Map(); // what is drawn, by key
  let prepended = 0; // how many entries came in above the first piece: a key counts from there, so that nothing renames the rest
  let carried = []; // messages the card showed that the file did not hold yet: they stand where they were said until it does
  let place = null; // what is read: its first element in sight under the head, where that stands, and its size
  let unread = false; // whether the first piece could not be read: the next message asks for it again
  let due = false; // whether a message came while the words were hidden: it is read once they are back
  let laid = ""; // the shape the place was taken in
  let inert = null; // whether the history list is currently inert to Tab
  let drew = false; // whether entries in the list changed since inert tab stops were last synced
  let kept = new Set(); // the marks of its replies that can be heard again
  let [asked, told] = [0, 0]; // the last question for them, and the last one answered
  let later = null; // the timer that asks once more
  const plays = new WeakMap(); // by a drawn answer: its play button, the first words, and what the button was last painted as

  const on = () => talk !== EMPTY;
  /** Whether the words are there to be read: the character can stand alone, with a question that waits. */
  const shown = () => head.checkVisibility();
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

  const copyNote = createCopier({
    write: copy,
    onDone: (msg) => say($(".view-acts .note"), msg),
    onFail: (err, msg) => {
      failed(err);
      say($(".view-acts .note"), msg);
    },
  });

  /** Take down what is being read. */
  function note() {
    if (!shown()) return;
    const top = tops();
    const el = [...list.children, ...now.children].find((e) => e.checkVisibility() && top(e) + e.offsetHeight > 1);
    const words = el?.querySelector(".chat-words"); // a Copy button's height is no part of a message
    const what = words && top(words) + words.offsetHeight > 1 ? words : el;
    const spot = (e) => ({ at: top(e), high: e.offsetHeight, wide: e.offsetWidth });
    // The current message's own spot too: when the next one comes it goes up there, also from under a question, or while the words are hidden.
    // `first`: the current part is read from its first line. `free`: the head's height while it is not pinned yet.
    place = what ? { el: what, ...spot(what), first: what === firstNow() && top(what) >= 0, message: spot($(".view-message")), free: on() ? null : head.offsetHeight } : null;
  }

  /** Put it back where it stood; within a message whose lines now break elsewhere, as far down in it. */
  function keep() {
    if (!place || !shown()) return;
    if (on() && place.free !== null) { // the first piece pinned the head: the words stay where they are on the screen
      for (const p of [place, place.message]) p.at += place.free - head.offsetHeight;
      const under = place.first ? GAP - place.at : 0; // but clear of the head, which is a little higher once pinned
      if (under > 0) for (const p of [place, place.message]) p.at += under;
      place.free = null;
    }
    if (place.first) place.el = firstNow(); // so a question that came stands there, not out of sight above
    const { el, at, high, wide } = place;
    if (!el.isConnected || !el.checkVisibility()) return;
    const broken = at < 0 && high && el.offsetWidth !== wide; // its lines break elsewhere now
    text.scrollTop += tops()(el) - (broken ? (at * el.offsetHeight) / high : at);
  }

  /** The view has another shape (the window, the line between the two sides, the words hidden or back): the place holds. */
  function settle() {
    fit();
    keep();
    laid = shape();
    mark();
    if (due && shown()) {
      due = false;
      ask(unread ? "newest" : "newer");
    }
    reach();
  }

  /** Run `change` and keep the place; `moved` gives the place that holds instead, where an element's words went elsewhere. */
  function held(change, moved = () => null) {
    if (shape() !== laid) settle();
    note();
    const read = place?.el;
    change();
    if (place) place = moved(read) ?? place;
    keep();
    laid = shape();
    note();
    mark();
  }

  function entry(item) {
    const el = document.createElement(item.kind === "tools" ? "p" : "article");
    el.className = `chat-${item.kind}`;
    if (item.kind === "tools") return el;
    const words = Object.assign(document.createElement(item.kind === "agent" ? "div" : "p"), {
      className: item.kind === "agent" ? "chat-words md" : "chat-words",
    });
    if (item.kind === "you") {
      el.append(Object.assign(document.createElement("h4"), { textContent: "You" }), words);
      return el;
    }
    el.append(words);
    if (item.carried) {
      if (item.cut) {
        const cutEl = Object.assign(document.createElement("p"), { className: "chat-cut" });
        const glyph = Object.assign(document.createElement("span"), { textContent: "…" });
        glyph.setAttribute("aria-hidden", "true");
        const label = Object.assign(document.createElement("span"), { className: "visually-hidden", textContent: "Message truncated" });
        cutEl.append(glyph, label);
        el.append(cutEl);
      }
      return el; // its card may hold it cut: it can be copied once the file has it
    }
    const acts = Object.assign(document.createElement("div"), { className: "chat-acts" });
    acts.append(Object.assign(document.createElement("button"), { type: "button", className: "chat-copy", textContent: "Copy" })); // raw-ok: one part for every button is #1125's
    if (sound) {
      const play = sound.button();
      plays.set(el, { play, words: "", painted: null });
      acts.append(play);
    }
    el.append(acts);
    return el;
  }

  /** Which message one is, among those of its session: a mark is its words', and an agent says "Done." more than once. */
  const keyOf = (item) => `${item.mark} ${item.at}`;

  /** A play button beside each reply that can be heard again, and the one that plays shown as such. */
  function paintPlays() {
    if (!sound) return;
    for (const el of list.children) {
      const its = plays.get(el);
      if (!its) continue;
      const item = entries.get(el.dataset.key);
      const playing = sound.playing(id, keyOf(item));
      const hidden = !playing && !kept.has(item.mark);
      const now = hidden ? "" : `${playing} ${its.words}`;
      if (its.painted === now) continue;
      its.painted = now;
      sound.paint(its.play, { playing, hidden, words: its.words });
      el.toggleAttribute("data-playing", playing);
    }
  }

  /** Ask which of its replies were kept. */
  async function askKept() {
    const mine = ++asked;
    try {
      const marks = await sound.kept(id);
      if (mine < told) return; // a later question has its answer, or the view shut
      told = mine;
      kept = new Set(marks);
      paintPlays();
    } catch (err) {
      failed(err, "kept");
    }
  }

  /** Ask now, and once more when a reply just voiced is kept too: as the view opens, for each new message, and for each new clip. */
  function askSoon() {
    if (!sound) return;
    askKept();
    clearTimeout(later);
    later = setTimeout(askKept, KEPT_LATE);
  }

  /** The current message fills the view's height, so that it opens at the top with the older ones out of sight above. */
  function fit() {
    text.style.setProperty("--now-h", on() && shown() ? `${Math.max(0, text.clientHeight - head.offsetHeight)}px` : "0px");
    text.style.setProperty("--head-h", on() ? `${head.offsetHeight}px` : "0px");
  }

  function draw() {
    const { n: at, end } = reached(talk.said, card ?? {});
    const became = new Map();
    let taken = -1; // they were filed in the order they were said, each once
    carried = carried.filter((c) => {
      const inFile = (s, n) => n > taken && n - prepended > c.after && n < end && s.kind === "agent";
      let n = talk.said.findIndex((s, k) => inFile(s, k) && shows(s.text, c.raw, c.rawCut));
      // The file holds what the card said next, so it holds this one too: known by its time where its words do not tell.
      if (n < 0 && at >= 0 && c.at) n = talk.said.findLastIndex((s, k) => inFile(s, k) && s.at && !after(s, c.at));
      if (n < 0) {
        if (taken >= 0) c.after = Math.max(c.after, taken - prepended); // it was said after the one just filed
        return true;
      }
      taken = n;
      became.set(c.key, `agent${n - prepended}`);
      return false;
    });
    const items = above(talk.said, card ?? {}).map(({ item, n }) => ({ item, n: n - prepended, key: `${item.kind}${n - prepended}` }));
    for (const c of carried) {
      const next = items.findIndex((e) => e.n > c.after);
      items.splice(next < 0 ? items.length : next, 0, { item: { kind: "agent", md: c.md, cut: c.cut, carried: true }, n: c.after, key: c.key });
    }
    entries = new Map(items.map((e) => [e.key, e.item]));
    syncChildren(list, items, (e) => e.key, (e) => entry(e.item), (el, { item }) => {
      const line = item.kind === "tools" ? el : el.querySelector(".chat-words");
      if (item.kind === "agent") {
        const src = item.md ?? item.text ?? "";
        if (!renderMarkdown(line, src, { copy: copyNote, comments: true })) return;
        const preview = previewOf(line) || src.trim().slice(0, 60);
        el.querySelector(".chat-copy")?.setAttribute("aria-label", `Copy the answer: ${preview}`);
        if (plays.has(el)) plays.get(el).words = preview;
        return;
      }
      const words = item.kind === "tools" ? quiet(item.count) : item.text;
      if (line.textContent === words) return;
      line.textContent = words;
    });
    list.hidden = !on();
    view.toggleAttribute("data-chat", on());
    list.dataset.start = talk.start;
    if (inert) {
      for (const b of list.querySelectorAll(".chat-acts button, .q-copy, .q-table[data-scrolls], .q-link[role='button']")) {
        if (b.getAttribute("tabindex") !== "-1") b.setAttribute("tabindex", "-1");
      }
    } else drew = true;
    paintPlays();
    fit(); // before the place is held: an observer would tell a frame late
    return became;
  }
  const drawn = (key) => (key ? list.querySelector(`[data-key="${key}"] .chat-words`) : null);

  /** How many answers came since the current one was last on the screen, as far as the card has come: one's own words are no news. */
  function fresh() {
    const { n: at, end } = reached(talk.said, card);
    const known = [...seen.told]; // seen before the file had them: each stands for one entry
    let count = carried.filter((c) => c.at > seen.at).length + (at < 0 && card.message && card.messageAt > seen.at ? 1 : 0);
    for (const s of talk.said.slice(seen.last + 1 + prepended, at < 0 ? end : at + 1)) {
      if (s.kind !== "agent") continue;
      const k = known.findIndex((c) => shows(s.text, c.raw, c.rawCut));
      if (k < 0) count++;
      else known.splice(k, 1);
    }
    return count;
  }

  /** One button for both ways: up to the older messages from the current one, else back down to it. */
  function mark() {
    if (!shown()) return; // the character alone: what comes meanwhile is counted when the words are back
    const here = !on() || atNow();
    if (here && on()) {
      const { n: at, end } = reached(talk.said, card);
      seen = { last: (at < 0 ? end - 1 : at) - prepended, told: [...carried, ...(at < 0 && card.message ? [{ raw: card.message, rawCut: card.messageCut }] : [])], at: card.messageAt };
    }
    newest.hidden = !on() || (here && !list.children.length);
    const n = here ? 0 : fresh();
    const words = here ? "Earlier messages" : n ? `Jump to newest (${n} new)` : "Jump to newest";
    if (newest.textContent !== words) newest.textContent = words;
    // From the current message Tab goes on to the view's own buttons, not up into the history.
    if (here !== inert || drew) {
      inert = here;
      drew = false;
      list.toggleAttribute("data-chat-inert", here);
      const tab = here ? "-1" : "0";
      for (const b of list.querySelectorAll(".chat-acts button, .q-copy, .q-table[data-scrolls], .q-link[role='button']")) {
        if (b.getAttribute("tabindex") !== tab) b.setAttribute("tabindex", tab);
      }
    }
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
      if (opening !== mine || !Array.isArray(page?.said)) return; // shut since, or no file to read: the view stays as it is
      let became;
      held(() => {
        const had = talk.said.length;
        talk = withPage(talk, page, what);
        if (page.anew) [prepended, carried, seen] = [0, [], UNSEEN]; // another file: its entries are none of these
        else if (what === "older") prepended += talk.said.length - had;
        became = draw();
      }, (el) => {
        const to = drawn(became.get(el?.closest("[data-key]")?.dataset.key));
        return to && { ...place, el: to };
      });
      unread = false;
      if (what !== "older") askSoon();
      again ||= page.more;
      got = true;
    } catch (err) {
      if (opening !== mine) return;
      unread = what === "newest";
      failed(err);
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
    const to = atNow() ? (text.clientHeight - head.offsetHeight) * 0.8 : GAP; // up: some of the current one stays in sight; down: as it opens
    text.scrollTop += tops()(firstNow()) - to;
    note();
    mark();
    text.focus({ preventScroll: true });
  });
  list.addEventListener("click", async (e) => {
    const button = e.target.closest(".chat-acts button");
    if (!button) return;
    const item = entries.get(button.closest("article").dataset.key);
    if (!button.classList.contains("play")) {
      await copyNote(item.text);
      return;
    }
    const why = await sound.press(id, { mark: item.mark, key: keyOf(item) });
    if (why && on()) askKept(); // it may be gone
  });
  const sized = new ResizeObserver(() => {
    if ((on() || due) && shape() !== laid) settle();
  });
  for (const el of [text, head, list]) sized.observe(el);

  function begin(c) {
    opening++;
    told = ++asked; // what was asked before this is not answered here
    clearTimeout(later);
    [id, card, talk, asking, again, prepended, carried, place] = [c?.id ?? null, c, EMPTY, null, false, 0, [], null];
    [seen, unread, due, inert, drew, kept] = [UNSEEN, false, false, true, false, new Set()];
    list.setAttribute("data-chat-inert", "");
    list.replaceChildren();
    draw();
    laid = shape();
    note();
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
    /** Which reply plays, painted again. */
    paint: paintPlays,
    /** The open card as now painted; `fill` writes the current part. Its last message goes up into the conversation where it stood. */
    follow(c, fill) {
      const was = card;
      // A prompt sent while a turn runs takes its last words off the card, which shows an older answer then: what one has read stays.
      if (c.id === id && on() && was.message && c.messageAt < was.messageAt) c = { ...c, message: was.message, messageAt: was.messageAt, messageCut: was.messageCut };
      if (c.id === id && on() && c.clipAt !== was.clipAt) askSoon();
      const newer = c.id === id && (c.message !== was.message || c.messageAt !== was.messageAt || c.prompt !== was.prompt);
      if (c.id !== id || !on()) {
        card = c;
        fill(c, copyNote);
        if (newer && unread && shown()) ask("newest");
        else due ||= newer && unread;
        return;
      }
      const shownWas = now.querySelector(".view-message");
      let went = null; // the key its last message has in the conversation
      if (c.message !== was.message && was.message) {
        const { n, end } = reached(talk.said, was);
        if (n >= 0) went = `agent${n - prepended}`;
        else {
          went = `carried${end - prepended}-${carried.length}-${was.messageAt}`;
          const shown = shownSource(shownWas);
          const wasMd = shown || (was.message ?? "");
          const wasCut = shown ? shownCut(shownWas) : Boolean(was.messageCut);
          carried.push({ raw: was.message, rawCut: Boolean(was.messageCut), at: was.messageAt, md: wasMd, cut: wasCut, after: end - 1 - prepended, key: went });
        }
      }
      held(() => {
        card = c;
        fill(c, copyNote);
        draw();
      }, (el) => {
        const [to, over] = [drawn(went), now.contains(el) && el.compareDocumentPosition(shownWas) & Node.DOCUMENT_POSITION_FOLLOWING];
        return to && (el === shownWas || over) ? { el: to, ...place.message, message: place.message, free: place.free } : null; // the message is what is read, also with a question or an error over it
      });
      if (newer && shown()) ask("newer");
      else due ||= newer;
    },
  };
}
