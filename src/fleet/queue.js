// The Queue panel's renderer: builds on the shared markdown renderer
// (markdown.js) with queue-specific ✅/📋 status marks, collapsible ## sections,
// and Needs you open-ask counting.
import { build, node, parse, repaint, safeHref, textOf, toTree as toMarkdownTree, watchTables } from "./markdown.js";

export { build, parse, repaint, safeHref, textOf, watchTables };

const DONE = "✅";
const PENDING = "📋";

/** The first text in `n`, depth first. */
function leadText(n) {
  for (const k of n.kids ?? []) {
    if (typeof k === "string") {
      if (k.trim()) return k.trimStart();
    } else {
      const t = leadText(k);
      if (t) return t;
    }
  }
  return n.text ?? "";
}

/** ✅ items and lines read as done, 📋 as pending. */
function mark(n) {
  for (const k of n.kids ?? []) {
    if (typeof k === "string") continue;
    if (k.tag === "li" || k.tag === "p") {
      const lead = leadText(k);
      if (lead.startsWith(DONE)) k.cls = "q-done";
      else if (lead.startsWith(PENDING)) k.cls = "q-pending";
    }
    mark(k);
  }
}

/** The tokens as a tree of plain nodes with ✅/📋 status marks and comments stripped. */
export function toTree(tokens) {
  const kids = toMarkdownTree(tokens, { comments: false });
  mark({ kids });
  return kids;
}

/** Whether a heading's text names the Needs you section. */
export const isNeedsYou = (title) => /^needs you\b/i.test(title.trim());

/**
 * The top-level nodes with each `##` heading and what follows it, up to the
 * next, folded into a <details>. `opened(title)` says whether a section is
 * open: the caller's memory, else open for Needs you alone.
 */
export function sections(nodes, opened = () => undefined) {
  const out = [];
  let current = null;
  for (const n of nodes) {
    if (typeof n !== "string" && n.level !== undefined && n.level <= 2) {
      current = null;
      if (n.level === 2) {
        const title = textOf(n).trim();
        current = node("details", { key: title, open: opened(title) ?? isNeedsYou(title) });
        if (isNeedsYou(title)) current.cls = "q-needs";
        current.kids.push(node("summary", { kids: [n] }));
        out.push(current);
        continue;
      }
    }
    (current ? current.kids : out).push(n);
  }
  return out;
}

const isList = (n) => typeof n !== "string" && (n.tag === "ol" || n.tag === "ul");

/** The items of the lists among `kids` that do not read as done; null when none is a list. */
function openItemNodes(kids) {
  let items = null;
  for (const list of kids) {
    if (!isList(list)) continue;
    items ??= [];
    for (const item of list.kids) if (typeof item !== "string" && item.tag === "li" && item.cls !== "q-done") items.push(item);
  }
  return items;
}

/**
 * The Needs you file's open asks, in file order, each `{node, section}`
 * (the section's title, null above the first): its Needs you section's
 * items, else the top-level items, less those done, of every list at the top
 * or directly in a section, as under "# Needs you" then "## Today". Null
 * when it has neither. The header count is their number.
 */
export function asks(nodes) {
  const needs = nodes.find((n) => typeof n !== "string" && n.tag === "details" && n.cls === "q-needs");
  if (needs) return (openItemNodes(needs.kids) ?? []).map((n) => ({ node: n, section: needs.key }));
  let out = null;
  for (const n of nodes) {
    if (typeof n === "string") continue;
    const inIt = isList(n) ? openItemNodes([n]) : n.tag === "details" ? openItemNodes(n.kids) : null;
    if (inIt === null) continue;
    out ??= [];
    for (const item of inIt) out.push({ node: item, section: n.tag === "details" ? n.key : null });
  }
  return out;
}

/** The number of `asks`, null when the file has no list to ask from. */
export const asksCount = (nodes) => asks(nodes)?.length ?? null;

/**
 * The visible top-level items of the first Needs you section that do not
 * read as done. Null when the file has no such section.
 */
export function needsYouCount(nodes) {
  const needs = nodes.find((n) => typeof n !== "string" && n.tag === "details" && n.cls === "q-needs");
  if (!needs) return null;
  return openItemNodes(needs.kids)?.length ?? 0;
}

/** The queue file's markdown as the panel shows it: its nodes and the Needs you count. */
export function render(text, opened) {
  const nodes = sections(toTree(parse(text)), opened);
  return { nodes, count: needsYouCount(nodes) };
}

/** The empty state's line: a path with no file yet is not a fault. */
export const EMPTY = "No queue yet. It shows here once this file is written.";

/**
 * What the panel shows for `view`: its elements, the count, and the problem
 * or empty-state line (`empty` true for the latter). A file that cannot be
 * shown says so rather than leaving the last one up.
 */
export function present(view, opened, doc, copy, renderWith = render, { empty = EMPTY, what = "queue file" } = {}) {
  if (view.missing === true) return { children: [], count: null, problem: empty, empty: true };
  if (view.text === null || view.text === undefined) return { children: [], count: null, problem: view.problem ?? null };
  try {
    const { nodes, count } = renderWith(view.text, opened);
    return { children: build(nodes, doc, { copy }), count, problem: view.problem ?? null };
  } catch (err) {
    return { children: [], count: null, problem: `The ${what} could not be shown: ${err?.message ?? err}` };
  }
}
