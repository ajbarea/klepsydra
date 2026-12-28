// Shared markdown renderer: parses markdown with the vendored markdown-it,
// walks its tokens into a plain tree, and builds DOM elements with createElement
// and text nodes only. Nothing from the text is ever read as markup: raw HTML
// shows as text, a safe link (https, http, mailto) is its text with the address
// on hover and a Copy link button, and no link gets an href.
import markdownit from "../vendor/markdown-it/markdown-it.esm.min.mjs";
import { setTip } from "./tips.js";

const md = markdownit({ html: true, linkify: false, typographer: false });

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

export const parse = (text) => md.parse(text ?? "", {});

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
 * button, label)` runs for a Copy click; `label` is the button's own text.
 * `linkButtons` false leaves a link's Copy button out, for a list that
 * offers its links itself. Only tags from the tree and the attributes named
 * here are ever set.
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
    else for (const k of build(n.kids, doc, { copy, linkButtons })) el.append(k);
    if (n.link) setTip(el, n.link);
    if (n.tag === "table") {
      const wrap = doc.createElement("div");
      wrap.className = "q-table";
      wrap.append(el);
      out.push(wrap);
    } else {
      out.push(el);
    }
    if (n.copy !== undefined) el.append(copyButton(doc, "Copy", "Copy code", n.copy, copy));
    if (n.link && linkButtons) out.push(copyButton(doc, "Copy link", `Copy link: ${n.link}`, n.link, copy));
  }
  return out;
}

function copyButton(doc, label, name, text, copy) {
  const b = doc.createElement("button");
  b.type = "button";
  b.className = "q-copy";
  b.textContent = label;
  b.setAttribute("aria-label", name);
  if (name.endsWith(text)) setTip(b, text); // a link's address, for the keyboard
  b.addEventListener("click", () => copy(text, b, label));
  return b;
}

const syncTable = (wrap) => {
  const scrolls = (wrap.scrollWidth ?? 0) > (wrap.clientWidth ?? 0) + 1;
  if (scrolls) {
    wrap.dataset.scrolls = "true";
    wrap.setAttribute("role", "region");
    wrap.setAttribute("aria-label", "Table");
    wrap.tabIndex = wrap.closest?.("[data-chat-inert]") ? -1 : 0;
  } else {
    delete wrap.dataset.scrolls;
    wrap.removeAttribute("role");
    wrap.removeAttribute("aria-label");
    wrap.removeAttribute("tabindex");
  }
};

const observedRoots = new WeakSet();
let tableObserver = null;

/** Make any wide `.q-table` inside `root` reachable by keyboard when it overflows, and keep it in sync across resizes. */
export function watchTables(root) {
  if (!root?.querySelectorAll) return;
  for (const wrap of root.querySelectorAll(".q-table")) syncTable(wrap);
  if (typeof ResizeObserver !== "function" || observedRoots.has(root)) return;
  observedRoots.add(root);
  tableObserver ??= new ResizeObserver((entries) => {
    for (const entry of entries) {
      for (const wrap of entry.target.querySelectorAll(".q-table")) syncTable(wrap);
    }
  });
  tableObserver.observe(root);
}

const rendered = new WeakMap();

/**
 * Render markdown `text` into `target` as elements and text nodes only, never markup or href.
 * Skips redrawing when `text` and options match what `target` already shows; returns whether it redrew.
 * @part Markdown: renders markdown text as DOM elements using text nodes only. Not: one-line card previews, which use plainText.
 */
export function renderMarkdown(target, text, { copy = () => {}, linkButtons = true, comments = false, doc = target.ownerDocument } = {}) {
  const raw = text ?? "";
  const key = `${comments ? 1 : 0}\0${linkButtons ? 1 : 0}\0${raw}`;
  if (rendered.get(target) === key) return false;
  rendered.set(target, key);
  if (!raw) {
    target.replaceChildren();
    return true;
  }
  const nodes = toTree(parse(raw), { comments });
  target.replaceChildren(...build(nodes, doc, { copy, linkButtons }));
  watchTables(target);
  return true;
}
