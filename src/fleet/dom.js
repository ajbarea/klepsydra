import { setTip } from "./tips.js";

/**
 * Keep `parent`'s children in step with `items`, one element per item, matched
 * by key: elements are reused, moved only when out of place, and removed when
 * their item is gone. `make(item)` builds an element; `update(el, item)` fills it.
 * @part Live list: a list repainted as its data changes, so a row keeps its focus. Not: a list drawn once.
 */
export function syncChildren(parent, items, key, make, update) {
  const existing = new Map([...parent.children].map((el) => [el.dataset.key, el]));
  items.forEach((item, i) => {
    const k = String(key(item));
    let el = existing.get(k);
    if (el) existing.delete(k);
    else {
      el = make(item);
      el.dataset.key = k;
    }
    update(el, item);
    if (parent.children[i] !== el) parent.insertBefore(el, parent.children[i] ?? null);
  });
  for (const gone of existing.values()) gone.remove();
}

// A button's result or error stays in its note this long.
export const NOTE_MS = 8000;
const timers = new WeakMap();

/**
 * Show `text` in `note` for `ms`, or until replaced when `ms` is 0; a newer text restarts the clock. The note says `noted` as its words come and as they go.
 * @part Note: a line beside a button that says a result, then clears itself. Not: a call from a button, whose answer writes its own note.
 */
export function say(note, text, ms = NOTE_MS, opts = undefined) {
  if (!note) return;
  if (typeof note.say === "function") {
    note.say(text, ms, opts);
    return;
  }
  clearTimeout(timers.get(note));
  const write = (words) => {
    note.textContent = words;
    note.dispatchEvent?.(new Event("noted", { bubbles: true }));
  };
  write(text ?? "");
  if (text && ms) timers.set(note, setTimeout(() => write(""), ms));
}

// Off is aria-disabled, never the disabled property, so a focused button keeps focus.
const refresh = (button) => {
  if (button.dataset.busy || button.dataset.off || button.dataset.waiting) button.setAttribute("aria-disabled", "true");
  else button.removeAttribute("aria-disabled");
};

/** Mark `button` waiting on what it needs to know before it can act (+ New session's saved default); off meanwhile, apart from busy and off. */
export function setWaiting(button, waiting) {
  if (waiting) button.dataset.waiting = "1";
  else delete button.dataset.waiting;
  refresh(button);
}

/**
 * Mark `button` unavailable or not; it stays off while a call runs either way.
 * @part Button off: a button that cannot act now; it keeps the focus and can still say why. Not: the `disabled` property, which drops the focus.
 */
export function setOff(button, off) {
  if (off) button.dataset.off = "1";
  else delete button.dataset.off;
  refresh(button);
}

/**
 * Run `call` for `button`, one at a time, and show its error in `note`, or the words it answers with, if any.
 * @part Button's answer: a button that calls the app, waits, and says what came of it. Not: a switch that shows its new state at once.
 */
export async function press(button, note, call, pending) {
  if (button.getAttribute("aria-disabled") === "true") return;
  button.dataset.busy = "1";
  refresh(button);
  say(note, pending, 0);
  try {
    say(note, await call());
  } catch (err) {
    say(note, String(err), NOTE_MS, { error: true });
  } finally {
    delete button.dataset.busy;
    refresh(button);
  }
}

/**
 * A link the app opens (its window opens no other): a click or a middle click runs `open`, and `note` says why one did not open.
 * @part Web link: a link to a page outside the app, such as a pull request. Not: a button that changes something.
 */
export function openInApp(link, open, note) {
  const go = (e) => {
    e.preventDefault();
    if (e.type === "auxclick" && e.button !== 1) return;
    open().then(
      () => (note.textContent = ""),
      (err) => (note.textContent = `Not opened: ${typeof err === "string" ? err : (err?.message ?? err)}`),
    );
  };
  link.addEventListener("click", go);
  link.addEventListener("auxclick", go);
}

/** A live region's announcer. The same words twice in a row are announced again: cleared, then set. */
export function announcer(live) {
  let again = 0; // a repeat waiting to be set; a newer announcement cancels it
  return function announce(text) {
    clearTimeout(again);
    if (live.textContent !== text) live.textContent = text;
    else {
      live.textContent = "";
      again = setTimeout(() => { live.textContent = text; }, 100);
    }
  };
}

/** Open overlays that page-wide keys yield to (the rooms' and the Timeline's); a tooltip is none. */
export const OVERLAYS = "dialog[open]:modal, :popover-open:not(.tip-box), [role='menu']:not([hidden]), .settings-view:not([hidden])";
/** Whether `node` can take or keep the focus: in the page and drawn. */
export const usable = (node) =>
  Boolean(node?.isConnected) && (node.checkVisibility ? node.checkVisibility() : !node.closest("[hidden]"));

/**
 * Whether nothing in sight has the focus. A dialog's close event comes a task after it has shut, and by then the
 * reader may be in a menu or on another card: its handler hands the focus back only when this is true.
 */
export const focusLost = () => document.activeElement === document.body || !usable(document.activeElement);

/** A newer toast past this many drops the oldest that is no offer to undo; Show card is only a way to its card. */
export const MAX_TOASTS = 3;

/**
 * One overlaid toast stack inside `root` (a persistent `role="status"` live
 * region): one per source (`key`), its newest, newest on top, at most
 * MAX_TOASTS stacked, error toasts marked
 * `role="alert"`, timers paused on hover and focus, each with a close button,
 * and Escape dismissing when no overlay is open.
 * @part Toast: a short message over the page that leaves by itself, with one action at most. Not: an answer that has a note beside its button.
 * @draws button
 */
export function createToast(root, doc = root?.ownerDocument) {
  const active = [];
  let onCount = () => {};
  let hovered = false;
  const focused = () => Boolean(doc?.activeElement && root.contains(doc.activeElement));
  const paused = () => hovered || focused();

  function remove(item, { immediate = false, runExpire = false } = {}) {
    const idx = active.indexOf(item);
    if (idx === -1) return;
    active.splice(idx, 1);
    clearTimeout(item.timer);
    item.timer = 0;
    const onExpire = item.onExpire;
    item.onExpire = null;
    if (immediate) {
      item.el.remove();
    } else {
      item.el.setAttribute("aria-hidden", "true");
      item.el.classList.add("is-leaving");
      let done = false;
      const finish = () => {
        if (done) return;
        done = true;
        clearTimeout(fallback);
        item.el.remove();
      };
      const fallback = setTimeout(finish, 200);
      item.el.addEventListener("animationend", finish, { once: true });
    }
    onCount();
    if (runExpire) onExpire?.();
  }

  function arm(item, ms) {
    clearTimeout(item.timer);
    item.left = ms;
    item.started = Date.now();
    if (!ms || paused()) {
      item.timer = 0;
      return;
    }
    item.timer = setTimeout(() => remove(item, { immediate: false, runExpire: true }), ms);
  }

  function pauseAll() {
    for (const item of active) {
      if (!item.ms || !item.timer) continue;
      clearTimeout(item.timer);
      item.timer = 0;
      item.left = Math.max(1000, item.left - (Date.now() - item.started));
    }
  }

  function resumeAll() {
    if (paused()) return;
    for (const item of [...active]) {
      if (!item.ms || item.timer) continue;
      arm(item, item.left);
    }
  }

  root.addEventListener("pointerenter", () => {
    hovered = true;
    pauseAll();
  });
  root.addEventListener("pointerleave", () => {
    hovered = false;
    resumeAll();
  });
  root.addEventListener("focusin", pauseAll);
  root.addEventListener("focusout", () => setTimeout(() => { if (!focused()) resumeAll(); }, 0));

  doc?.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || e.defaultPrevented || active.length === 0) return;
    if (doc.querySelector?.(OVERLAYS)) return;
    e.preventDefault();
    const target = active.find((it) => it.el.contains(doc.activeElement)) ?? active[0];
    remove(target, { immediate: false, runExpire: true });
  });

  function show(text, { action = null, onAction = null, ms = 4000, jump = null, onExpire = null, error = false, key = "page" } = {}) {
    const older = active.find((it) => it.key === key);
    const held = Boolean(doc?.activeElement && older?.el.contains(doc.activeElement));
    if (older) remove(older, { immediate: true, runExpire: true });
    if (!text) return null;
    while (active.length >= MAX_TOASTS) {
      // A session's news goes first, its card has it too: it takes the place of no failure and no Undo.
      const out = active.findLast((it) => it.jump) ?? (jump ? null : (active.findLast((it) => !it.action) ?? active.at(-1)));
      if (!out) return null;
      remove(out, { immediate: true, runExpire: true });
    }
    const el = doc.createElement("div");
    el.className = error ? "rt-item is-error" : "rt-item";
    if (error) el.setAttribute("role", "alert");
    const msg = doc.createElement("span");
    msg.className = "rt-text";
    msg.textContent = text;
    el.append(msg);
    const item = { el, timer: 0, left: ms, started: 0, ms, onExpire, action, jump, key };
    if (action) {
      const b = doc.createElement("button");
      b.type = "button";
      b.className = "rt-action";
      b.textContent = action;
      b.addEventListener("click", () => {
        remove(item, { immediate: true, runExpire: false });
        onAction?.();
      });
      el.append(b);
    }
    const close = doc.createElement("button");
    close.type = "button";
    close.className = "rt-close";
    close.setAttribute("aria-label", "Dismiss");
    setTip(close, "Dismiss");
    close.textContent = "×";
    close.addEventListener("click", () => remove(item, { immediate: false, runExpire: true }));
    el.append(close);
    active.unshift(item);
    root.prepend(el);
    if (held) close.focus(); // it was in the message this one replaced
    arm(item, ms);
    onCount();
    return item;
  }

  return {
    show,
    dismiss: (item, opts) => item && remove(item, opts),
    jumpId: () => active.find((it) => it.jump)?.jump ?? null,
    count: () => active.length,
    /** `fn()` after a message came or went: Escape is a message's first while one is up. */
    watch: (fn) => { onCount = fn; },
    sink: (key) => ({
      say(text, ms = NOTE_MS, opts = undefined) {
        show(text, { ...opts, ms, key });
      },
    }),
  };
}
