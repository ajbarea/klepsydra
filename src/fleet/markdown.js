// Shared markdown renderer: parses markdown with the vendored markdown-it,
// walks its tokens into a plain tree, and builds DOM elements with createElement
// and text nodes only. Nothing from the text is ever read as markup: raw HTML
// shows as text, a safe link (https, http, mailto) copies its address on click
// or keyboard activation with the address in its tooltip, and no link gets an href.
import markdownit from "../vendor/markdown-it/markdown-it.esm.min.mjs";
import { setTip } from "./tips.js";

const md = markdownit({ html: true, linkify: false, typographer: false });
const truncated = new WeakMap();
const blockTokenize = md.block.tokenize.bind(md.block);
md.block.tokenize = (state, startLine, endLine) => {
  // markdown-it drops lines once block nesting reaches maxNesting; record that so toTree can show plain source instead.
  if (state.level >= state.md.options.maxNesting && state.skipEmptyLines(startLine) < endLine) {
    state.env.truncated = true;
  }
  return blockTokenize(state, startLine, endLine);
};

/** The only link schemes the renderer offers to copy. */
export const SCHEMES = ["https:", "http:", "mailto:"];

/**
 * `href` when it is an absolute https, http or mailto address, else null.
 * The URL parser trims and lower-cases the scheme, so " JavaScript:" is
 * "javascript:", and a relative address has no base to resolve against.
 */
export function safeHref(href) {
  if (typeof href !== "string") return null;
  const h = href.trim();
  try {
    return SCHEMES.includes(new URL(h).protocol) ? h : null;
  } catch {
    return null;
  }
}

export const parse = (text) => {
  const src = text ?? "";
  const env = { truncated: false };
  const tokens = md.parse(src, env);
  if (env.truncated) truncated.set(tokens, src);
  return tokens;
};

export const node = (tag, props = {}) => ({ tag, kids: [], ...props });

/**
 * `html` less its comments, which the queue file omits. An unclosed one stays
 * as written. One pass, so a file of unclosed openers stays linear.
 */
function uncommented(html) {
  let out = "";
  let at = 0;
  for (;;) {
    const open = html.indexOf("<!--", at);
    const close = open < 0 ? -1 : html.indexOf("-->", open + 4);
    if (close < 0) return out + html.slice(at);
    out += html.slice(at, open);
    at = close + 3;
  }
}

/** Append each of `items` to `list`: a spread of a long paragraph would overflow the stack. */
const pushAll = (list, items) => {
  for (const item of items) list.push(item);
};

const BLOCK = {
  paragraph: "p",
  blockquote: "blockquote",
  bullet_list: "ul",
  ordered_list: "ol",
  list_item: "li",
  table: "table",
  thead: "thead",
  tbody: "tbody",
  tr: "tr",
  th: "th",
  td: "td",
};
const INLINE = { strong: "strong", em: "em", s: "s" };
const ALIGN = /^text-align:(left|center|right)$/;

function inline(children, comments) {
  const root = node("span");
  const stack = [root];
  for (const c of children ?? []) {
    const top = stack.at(-1);
    const kind = c.type.replace(/_(open|close)$/, "");
    if (c.nesting === 1) {
      const href = kind === "link" ? safeHref(c.attrGet("href")) : null;
      const n = kind === "link" ? node("span", href ? { cls: "q-link", link: href } : {}) : node(INLINE[kind] ?? "span");
      top.kids.push(n);
      stack.push(n);
    } else if (c.nesting === -1) {
      if (stack.length > 1) stack.pop();
    } else if (c.type === "text") top.kids.push(c.content);
    else if (c.type === "code_inline") top.kids.push(node("code", { text: c.content }));
    else if (c.type === "softbreak") top.kids.push("\n");
    else if (c.type === "hardbreak") top.kids.push(node("br"));
    else if (c.type === "image") top.kids.push(c.content);
    else if (c.type === "html_inline") {
      const shown = comments ? c.content : uncommented(c.content);
      if (shown) top.kids.push(shown);
    } else if (c.content) top.kids.push(c.content);
  }
  return root.kids;
}

/** All the text in `n`. */
export function textOf(n) {
  if (typeof n === "string") return n;
  return (n.text ?? "") + (n.kids ?? []).map(textOf).join("");
}

/**
 * The tokens as a tree of plain nodes: {tag, cls, kids, text, ...}; strings
 * are text. `comments` true keeps HTML comments in the shown text (for
 * replies); false leaves them out (for the queue file).
 */
export function toTree(tokens, { comments = false } = {}) {
  if (truncated.has(tokens)) return [node("p", { cls: "q-plain", text: truncated.get(tokens) })];
  const root = node("div");
  const stack = [root];
  for (const t of tokens) {
    const top = stack.at(-1);
    if (t.nesting === 1) {
      // A tight list's paragraph is no element: its text sits in the item.
      if (t.hidden) {
        stack.push(top);
        continue;
      }
      let n;
      if (t.type === "heading_open") {
        const level = Number(t.tag.slice(1));
        n = node(`h${Math.min(6, level + 2)}`, { level });
      } else {
        n = node(BLOCK[t.type.replace(/_open$/, "")] ?? "div");
      }
      // A list item's source lines, [first, past last): what Done removes from the file.
      if (t.type === "list_item_open" && Array.isArray(t.map)) n.lines = [t.map[0], t.map[1]];
      const start = t.type === "ordered_list_open" ? Number(t.attrGet("start") ?? 1) : 1;
      if (Number.isInteger(start) && start !== 1) n.start = start;
      const align = ALIGN.exec(t.attrGet?.("style") ?? "");
      if (align) n.cls = `q-align-${align[1]}`;
      top.kids.push(n);
      stack.push(n);
    } else if (t.nesting === -1) {
      if (stack.length > 1) stack.pop();
    } else if (t.type === "inline") {
      pushAll(top.kids, inline(t.children, comments));
    } else if (t.type === "fence" || t.type === "code_block") {
      const code = t.content.replace(/\n$/, "");
      top.kids.push(node("div", { cls: "q-code", copy: code, kids: [node("pre", { kids: [node("code", { text: code })] })] }));
    } else if (t.type === "html_block") {
      const shown = (comments ? t.content : uncommented(t.content)).trim();
      if (shown) top.kids.push(node("pre", { cls: "q-html", text: shown }));
    } else if (t.type === "hr") {
      top.kids.push(node("hr"));
    } else if (t.content) {
      top.kids.push(node("p", { text: t.content }));
    }
  }
  return root.kids;
}

/**
 * Build the tree with `doc`'s createElement and text nodes. `copy(text,
 * button, label)` runs for a Copy click; `label` is the button's own text
 * (null for inline links, whose text stays part of the sentence).
 * `linkButtons` false leaves links as plain spans with tooltips, for a list
 * that offers its links itself. Only tags from the tree and the attributes
 * named here are ever set.
 */
export function build(nodes, doc, { copy, linkButtons = true }) {
  const out = [];
  for (const n of nodes) {
    if (typeof n === "string") {
      out.push(doc.createTextNode(n));
      continue;
    }
    const el = doc.createElement(n.tag);
    if (n.cls) el.className = n.cls;
    if (n.start !== undefined) el.setAttribute("start", String(n.start));
    if (n.key !== undefined) el.dataset.key = n.key;
    if (n.tag === "details") el.open = Boolean(n.open);
    if (n.text !== undefined) el.textContent = n.text;
    else {
      if (n.copy !== undefined) el.append(copyButton(doc, "Copy", "Copy code", n.copy, copy));
      for (const k of build(n.kids, doc, { copy, linkButtons })) el.append(k);
    }
    if (n.link) {
      if (linkButtons) {
        const label = textOf(n).trim();
        el.setAttribute("aria-label", `Copy link: ${label || n.link}`);
        el.setAttribute("role", "button"); // raw-ok: inline link that copies its URL; <button> cannot wrap across lines
        el.setAttribute("tabindex", "0");
        el.addEventListener("click", (e) => {
          e?.preventDefault?.();
          e?.stopPropagation?.();
          copy(n.link, el, null);
        });
        el.addEventListener("keydown", (e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            e.stopPropagation?.();
            if (e.key === "Enter") el.click();
          }
        });
        el.addEventListener("keyup", (e) => {
          if (e.key === " ") {
            e.preventDefault();
            e.stopPropagation?.();
            el.click();
          }
        });
      }
      setTip(el, n.link);
    }
    if (n.tag === "table") {
      const wrap = doc.createElement("div");
      wrap.className = "q-table";
      wrap.append(el);
      out.push(wrap);
    } else {
      out.push(el);
    }
  }
  return out;
}

function copyButton(doc, label, name, text, copy) {
  const b = doc.createElement("button");
  b.type = "button";
  b.className = "q-copy";
  b.textContent = label;
  b.setAttribute("aria-label", name);
  b.addEventListener("click", () => copy(text, b, label));
  return b;
}

const COPIED_MS = 2000;
const relabel = new WeakMap();

/**
 * One clipboard copy handler shared across markdown views (chat, session view,
 * and Queue panel). Updates `.q-copy` buttons in place for `COPIED_MS`, leaves
 * inline `.q-link` text intact, selects failed `.q-code` blocks for Ctrl+C,
 * and calls `onDone(msg, label)` / `onFail(err, msg, label)`.
 */
export function createCopier({ write = (t) => navigator.clipboard.writeText(t), onDone = () => {}, onFail = () => {} } = {}) {
  return async (value, button = null, label = null) => {
    try {
      await write(value);
      if (button && label) button.textContent = "Copied";
      onDone("Copied.", label);
    } catch (err) {
      const pre = button?.closest?.(".q-code")?.querySelector?.("pre");
      if (pre) globalThis.getSelection?.()?.selectAllChildren(pre);
      if (button && label) button.textContent = "Not copied";
      const isLink = button?.className?.split?.(/\s+/).includes("q-link");
      const msg = pre
        ? "Could not copy. The code is selected: press Ctrl+C."
        : isLink
          ? `Could not copy. The link is ${value}`
          : "The answer was not copied.";
      onFail(err, msg, label);
    }
    if (button && label) {
      clearTimeout(relabel.get(button));
      relabel.set(button, setTimeout(() => { button.textContent = label; }, COPIED_MS));
    }
  };
}

const tableRegionName = (wrap) => {
  const heads = [...wrap.querySelectorAll("th")].map((th) => th.textContent.trim()).filter(Boolean).slice(0, 3);
  return heads.length ? `Table: ${heads.join(", ").slice(0, 60)}` : "Table";
};

const syncTable = (wrap) => {
  if (wrap.isConnected === false && typeof ResizeObserver === "function") return;
  const scrolls = (wrap.scrollWidth ?? 0) > (wrap.clientWidth ?? 0) + 1;
  if (scrolls) {
    const tab = wrap.closest?.("[data-chat-inert]") ? -1 : 0;
    const name = tableRegionName(wrap);
    if (wrap.dataset.scrolls !== "true") wrap.dataset.scrolls = "true";
    if (wrap.getAttribute("role") !== "region") wrap.setAttribute("role", "region");
    if (wrap.getAttribute("aria-label") !== name) wrap.setAttribute("aria-label", name);
    if (wrap.getAttribute("tabindex") !== String(tab)) wrap.setAttribute("tabindex", String(tab));
  } else if (wrap.dataset.scrolls !== undefined) {
    delete wrap.dataset.scrolls;
    wrap.removeAttribute("role");
    wrap.removeAttribute("aria-label");
    wrap.removeAttribute("tabindex");
  }
};

const observedTables = new WeakSet();
let tableObserver = null;

/** Make any wide `.q-table` inside `root` reachable by keyboard when it overflows, and keep it in sync across resizes. */
export function watchTables(root) {
  if (!root?.querySelectorAll) return;
  const wraps = root.querySelectorAll(".q-table");
  if (!wraps.length) return;
  for (const wrap of wraps) {
    syncTable(wrap);
    if (typeof ResizeObserver === "function" && !observedTables.has(wrap)) {
      observedTables.add(wrap);
      tableObserver ??= new ResizeObserver((entries) => {
        for (const entry of entries) syncTable(entry.target);
      });
      tableObserver.observe(wrap);
    }
  }
}

const FOCUSABLE = "summary, button, .q-table[data-scrolls], .q-link[tabindex]";

export function sameNode(a, b) {
  if (a === b) return true;
  if (typeof a !== typeof b || !a || !b || typeof a === "string") return false;
  if (a.tag !== b.tag || a.cls !== b.cls || a.text !== b.text || a.link !== b.link || a.copy !== b.copy || a.start !== b.start || a.key !== b.key || a.open !== b.open) return false;
  const ak = a.kids ?? [];
  const bk = b.kids ?? [];
  if (ak.length !== bk.length) return false;
  for (let i = 0; i < ak.length; i++) if (!sameNode(ak[i], bk[i])) return false;
  return true;
}

const hasClass = (el, cls) => el.className?.split?.(/\s+/).includes(cls);
const focusKind = (el) => {
  if (hasClass(el, "q-table")) return "table";
  if (hasClass(el, "q-link")) return "link";
  return el.tagName === "SUMMARY" ? "summary" : "control";
};
const focusKey = (el, tables) => {
  const kind = focusKind(el);
  if (kind === "table") return `table:${tables.indexOf(el)}`;
  if (kind === "summary") return `summary:${el.closest?.("details")?.dataset?.key ?? el.textContent}`;
  if (kind === "link") return `link:${el.getAttribute("data-tip") ?? ""}\0${el.textContent}`;
  const code = el.closest?.(".q-code");
  if (code) return `code:${code.querySelector("pre")?.textContent}`; // every Copy has the same name, and says Copied once pressed
  return `control:${el.getAttribute("aria-label") ?? ""}\0${el.textContent}`;
};

function focusTarget(root, active, tables) {
  const list = [...root.querySelectorAll(FOCUSABLE)];
  const at = list.indexOf(active);
  if (at < 0) return null;
  const kind = focusKind(active);
  const key = focusKey(active, tables);
  let occ = 0;
  let kindAt = 0;
  for (let i = 0; i < at; i++) {
    if (focusKey(list[i], tables) === key) occ++;
    if (focusKind(list[i]) === kind) kindAt++;
  }
  return { kind, key, occ, kindAt };
}

function findFocused(root, saved, tables) {
  const list = [...root.querySelectorAll(FOCUSABLE)];
  let seenKey = 0;
  for (const el of list) {
    if (focusKey(el, tables) === saved.key && seenKey++ === saved.occ) return el;
  }
  if (saved.kind === "table" || saved.kind === "summary") return null;
  let seenKind = 0;
  for (const el of list) {
    if (focusKind(el) === saved.kind && seenKind++ === saved.kindAt) return el;
  }
  return null;
}

/**
 * Run `draw()` inside `root` while preserving sideways scroll on `.q-table`
 * wrappers and keyboard focus inside `root` (falling back to `fallback` if
 * the focused control disappears). Keeps wide-table observers synced after redraw.
 */
export function repaint(root, draw, { doc = root.ownerDocument, fallback = null } = {}) {
  const active = doc?.activeElement;
  const inside = Boolean(active && root.contains?.(active));
  const oldTables = [...root.querySelectorAll(".q-table")];
  const saved = inside ? focusTarget(root, active, oldTables) : null;
  const scrolls = oldTables.map((w) => w.scrollLeft ?? 0);
  draw();
  watchTables(root);
  const tables = [...root.querySelectorAll(".q-table")];
  for (let i = 0; i < tables.length && i < scrolls.length; i++) {
    if (scrolls[i] > 0 && tables[i].scrollLeft !== scrolls[i]) tables[i].scrollLeft = scrolls[i];
  }
  if (inside && (!active.isConnected || doc?.activeElement !== active)) {
    ((saved && findFocused(root, saved, tables)) ?? fallback)?.focus?.({ preventScroll: true });
  }
}

function showPlain(target, raw, doc, fallback) {
  const p = doc.createElement("p");
  p.className = "q-plain";
  p.textContent = raw;
  repaint(target, () => target.replaceChildren(p), { doc, fallback });
}

const rendered = new WeakMap();

/**
 * Render markdown `text` into `target` as elements and text nodes only, never markup or href.
 * Skips redrawing when `text` and options match what `target` already shows; keeps unchanged
 * leading blocks in place, falls back to plain text on draw failure, and remembers the source
 * only after a draw succeeds. Returns whether it redrew.
 * @part Markdown: renders markdown text as DOM elements using text nodes only. Not: one-line card previews, which use plainText.
 */
export function renderMarkdown(target, text, { copy = () => {}, linkButtons = true, comments = false, doc = target.ownerDocument } = {}) {
  const raw = text ?? "";
  const optsKey = `${comments ? 1 : 0}\0${linkButtons ? 1 : 0}`;
  const key = `${optsKey}\0${raw}`;
  const prev = rendered.get(target);
  if (prev?.key === key) return false;
  const fallback = target.closest?.(".view-text");
  if (!raw) {
    repaint(target, () => target.replaceChildren(), { doc, fallback });
    rendered.set(target, { key, optsKey, nodes: [], els: [] });
    return true;
  }
  try {
    const nodes = toTree(parse(raw), { comments });
    let same = 0;
    if (prev && prev.optsKey === optsKey && !prev.plain) {
      const kids = target.children;
      if (kids.length === prev.els.length && prev.els.every((el, i) => kids[i] === el)) {
        while (same < prev.nodes.length && same < nodes.length && sameNode(prev.nodes[same], nodes[same])) same++;
      }
    }
    const tail = build(nodes.slice(same), doc, { copy, linkButtons });
    let els;
    repaint(target, () => {
      if (same > 0) {
        for (const el of [...target.children].slice(same)) el.remove();
        target.append(...tail);
        els = [...prev.els.slice(0, same), ...tail];
      } else {
        target.replaceChildren(...tail);
        els = tail;
      }
    }, { doc, fallback });
    rendered.set(target, { key, optsKey, nodes, els });
  } catch {
    showPlain(target, raw, doc, fallback);
    rendered.set(target, { key, optsKey, plain: true, nodes: [], els: [] });
  }
  return true;
}
