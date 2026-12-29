// The Needs you room's model: the Needs you file read once into the
// items the room lists, the count the header shows and the next dated item,
// so every number on screen comes from one parse. Pure: no DOM. The item's
// words stay a node tree that queue.js builds as text; nothing here is markup.
import { asks, parse, sections, textOf, toTree } from "./queue.js";

const PENDING = "📋";
const MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];
const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const DAY_MS = 86_400_000;
/** A date with no year is the one within this many days of today. */
const HALF_YEAR_DAYS = 183;

const isEl = (n) => typeof n !== "string";
const isList = (n) => isEl(n) && (n.tag === "ul" || n.tag === "ol");

/** The longest link the app opens (needs.rs URL_MAX). */
const URL_MAX = 2048;
/** Whether the app opens `url` (needs.rs safe_url): https, a host, plain URL characters. */
export const opensInApp = (url) =>
  url.length <= URL_MAX && /^https:\/\/[^/?#]+/.test(url) && /^[A-Za-z0-9\-._~:/?#[\]@!$&()*+,;=%]+$/.test(url);

/** The links a tree holds, each once: `{label, url}`, safe ones only (queue.js keeps no other). */
export function linksOf(nodes) {
  const out = [];
  const seen = new Set();
  const walk = (list) => {
    for (const n of list ?? []) {
      if (!isEl(n)) continue;
      if (n.link && !seen.has(n.link)) {
        seen.add(n.link);
        out.push({ label: textOf(n).trim() || n.link, url: n.link });
      }
      walk(n.kids);
    }
  };
  walk(nodes);
  return out;
}

/** `kids` less a leading 📋 and the space after it. */
function unmarked(kids) {
  const out = [...kids];
  while (out.length && typeof out[0] === "string" && !out[0].trim()) out.shift();
  if (typeof out[0] === "string" && out[0].trimStart().startsWith(PENDING)) {
    const rest = out[0].trimStart().slice(PENDING.length).trimStart();
    if (rest) out[0] = rest;
    else out.shift();
  }
  return out;
}

/** A bold title's text, less the colon or full stop that ends it inside the bold. */
const titleText = (t) => t.trim().replace(/[:.]\s*$/, "").trim();

/**
 * An item's parts: its title (the leading bold, else its first line's text),
 * the rest of its first line as `detail` nodes, and what is nested under it
 * as `more` nodes. `line` is the whole first line's nodes.
 */
export function itemParts(li) {
  let kids = li.kids ?? [];
  // A loose list's item holds paragraphs: the first is its line.
  const first = kids.find(isEl);
  let more = [];
  if (first && first.tag === "p" && kids.filter((k) => !(typeof k === "string" && !k.trim()))[0] === first) {
    more = kids.slice(kids.indexOf(first) + 1);
    kids = first.kids ?? [];
  } else {
    more = kids.filter(isList);
    kids = kids.filter((k) => !isList(k));
  }
  const lead = unmarked(kids);
  const head = lead.find((k) => !(typeof k === "string" && !k.trim()));
  if (head && isEl(head) && head.tag === "strong") {
    const detail = lead.slice(lead.indexOf(head) + 1);
    if (typeof detail[0] === "string") {
      detail[0] = detail[0].replace(/^\s*[:.]?\s*/, "");
      if (!detail[0]) detail.shift();
    }
    return { title: titleText(textOf(head)), detail, more, line: lead };
  }
  return { title: textOf({ kids: lead }).replace(/\s+/g, " ").trim(), detail: [], more, line: lead };
}

const midnight = (date) => new Date(date.getFullYear(), date.getMonth(), date.getDate());

/** The date `month`/`day` names nearest `today`: within half a year of it. Null when no such day exists. */
function nearest(month, day, today, year) {
  if (month < 1 || month > 12 || day < 1 || day > 31) return null;
  const at = (y) => {
    const d = new Date(y, month - 1, day);
    return d.getMonth() === month - 1 ? d : null;
  };
  if (year) return at(year);
  const t = midnight(today);
  for (const y of [t.getFullYear(), t.getFullYear() + 1, t.getFullYear() - 1]) {
    const d = at(y);
    if (d && Math.abs(d - t) <= HALF_YEAR_DAYS * DAY_MS) return d;
  }
  return null;
}

// "Wed 11-25", "11-26", "2026-12-06", "Dec 6", "December 6": whole ones, and none that is part of a
// file's name or a path ("draft-2026-12-20.pdf", "notes/12-20.md").
const UNIT = String.raw`\s+(?:min|mins|minutes?|h|hrs?|hours?|days?|weeks?|months?|years?|pages?|words?|times|slides?|people|steps?|percent)\b|\s*%`;
/** After a date, what makes it part of a file's name or a path: "12-20.pdf", "12-20/notes.md", "12-20_v2". */
const NAMED = String.raw`[-_]|\/[a-z]|\.[a-z]|\.[A-Z]{2}`;
const DATES = [
  [new RegExp(String.raw`(?<![\w#./-])(\d{4})-(\d{1,2})-(\d{1,2})(?!\w|${NAMED})`, "g"), (m) => [Number(m[2]), Number(m[3]), Number(m[1])]],
  // After a weekday, any month-day: "Mon 1-4".
  [/\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*\.?,?\s+(\d{1,2})-(\d{1,2})(?![\d-]|:\d)/g, (m) => [Number(m[1]), Number(m[2]), null]],
  // Alone, two digits each ("11-26", "01-05"), so a count range ("2-3 paragraphs", "rounds 1-10") is
  // no date; not glued to a word (r1-10), a time range (9:30-10:00), a number range (1.5-2), an
  // issue (#12-3) or a range of units. A two-digit range ("pages 12-15") still reads as a date:
  // the file writes dates this way, so the rare range is the price.
  [new RegExp(String.raw`(?<![\w#./-]|\d:)(\d{2})-(\d{2})(?!\d|:\d|${NAMED}|${UNIT})`, "g"), (m) => [Number(m[1]), Number(m[2]), null]],
  // A month's name or its short form, capitalised: "Dec 6", "Sept. 9"; not "Decide 3" or "may 2",
  // nor the hour after a date written day first ("22 Dec 10 am"): the list writes history that way.
  [
    /\b(?<!\d\s{1,3}(?=\w+\.?\s+\d{1,2}\s*[ap]\.?m))(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\b\.?\s+(\d{1,2})(?!\d|:\d)/g,
    (m) => [MONTHS.indexOf(m[1].slice(0, 3).toLowerCase()) + 1, Number(m[2]), null],
  ],
];

const WEEKDAY = String.raw`(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*\.?,?\s+`;
/** What may stand between "by" and its date: "5:00 PM ET on", "tomorrow", "the end of", "next". */
const BETWEEN = String.raw`\d{1,2}(?::\d{2})?(?:\s*[ap]\.?m\b\.?)?|[ECMP][SD]?T|UTC|GMT|AoE|noon|midnight|EOD|COB|EOB|close of business|end|of|day|week|morning|afternoon|evening|night|today|tonight|tomorrow|is|at|on|the|this|next|(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*\.?`;
/** Words that make a date to come after them a deadline, whatever stands between: "deadline for the form: Fri 01-08". */
const AHEAD = /\b(?:due|deadlines?|by|before|no later than)\b/i;
/** Words that make a past date right after them a deadline: "by noon ET, Thu 12-24". */
const RIGHT_AFTER = new RegExp(String.raw`\b(?:(?:over)?due(?: date| since)?|by|before|deadlines?|no later than)\b(?:[\s:,()]+(?:${BETWEEN}))*[\s:,()]*$`, "i");
/** Words that make a past date in their clause one: "due back Thu 12-24", not "due any day, your form went out 12-22" or "late due to the storm of 12-22". */
const IN_CLAUSE = new RegExp(String.raw`\b(?:(?<!\b(?:late|closed|delayed|canceled|cancelled|postponed)\s)due|deadlines?|before)\b(?:(?!\band\s+(?:I|you|we|he|she|they|it)\b)(?:[^.,;:()]|\b(?:Dr|Prof|Mr|Mrs|Ms)\.))*(?:[\s:,()]+(?:${BETWEEN}))*[\s:,()]*$`, "i");
/** Talk about a deadline, which makes a past date right after it history: "you asked for a deadline extension on 12-22". */
const ABOUT = new RegExp(String.raw`\b(?:asked|emailed|wrote|sent)\b[^.,;:()]*\b(?:deadline|due date)(?:\s+extension(?:\s+on)?|\s+on)[\s(]+(?:${WEEKDAY})?$`, "i");
/** The same after it, in the same clause: "01-08 is the deadline". */
const AHEAD_OF = /^[^.,;]*\b(?:due|deadlines?)\b/i;
/** Words that make the past date before them a deadline: "the 12-24 abstract deadline", but not "replied 12-22 with deadline 01-08". */
const NAMES_IT = /^(?:\s+(?:is|was)\s+(?:the|our|my)|(?:\s+(?!(?:the|an?|with|about|for|on|of|to|and|but|no|if|that|when|whether|before|after|past|my|our|your|his|her|its|their)\b)[\w:-]+){0,3})\s+(?:deadlines?|due date)\b/i;
/** Words that make a past date right after them history, but in "get the form submitted Thu 12-24". */
const HISTORY = new RegExp(String.raw`^(?!.*\b(?:get|have|be|not)\b[^,;:(]*$).*\b(?:sent|asked|replied|emailed|wrote|submitted|posted|installed|merged|paid|since)\s+(?:again\s+)?(?:on\s+)?(?:${WEEKDAY})?$`, "is");
const LAST_WEEKDAY = new RegExp(`${WEEKDAY}$`);
/** Whether `text` holds a letter or a digit, not marks alone; an emoji may be one with a sign after it (1, i). */
const hasWords = (text) => /[\p{L}\p{N}]/u.test(text.replace(/[\p{L}\p{N}]\uFE0F\u20E3?/gu, ""));
/** How far around a date its words are looked for. */
const LEAD = 60;

/** Each date `text` names, in order: `{at, date, before, after, opens}`, `before` and `after` the text beside it, `opens` when `text` opens with it. */
function datesIn(text, today) {
  const out = [];
  for (const [re, parts] of DATES) {
    for (const m of text.matchAll(re)) {
      const [month, day, year] = parts(m);
      const date = nearest(month, day, today, year);
      if (date) out.push({ at: m.index, date, before: text.slice(Math.max(0, m.index - LEAD), m.index), after: text.slice(m.index + m[0].length, m.index + m[0].length + LEAD) });
    }
  }
  out.sort((a, b) => a.at - b.at);
  return out.map((d, i) => ({ ...d, opens: i === 0 && !hasWords(text.slice(0, d.at).replace(LAST_WEEKDAY, "")) }));
}

/** Whether the words around a date call it a deadline: "due 01-08", "the 01-08 deadline". `t` is today's midnight. */
function isDeadline({ date, before, after }, t) {
  if (date >= t) return AHEAD.test(before) || AHEAD_OF.test(after);
  if (NAMES_IT.test(after)) return true;
  return !ABOUT.test(before) && (RIGHT_AFTER.test(before) || (IN_CLAUSE.test(before) && !HISTORY.test(before)));
}

/** The first of `dates` that is a deadline, or null. */
const deadlineOf = (dates, t) => dates.find((d) => isDeadline(d, t))?.date ?? null;

/**
 * The date a title sets, as local midnight, or null: the first it names that
 * is not history ("sent 12-22"). One it calls a deadline goes before that one
 * when it is sooner, or when that one has passed and does not open the title
 * ("notes of 12-22, due 01-08").
 */
export function dueOf(title, today = new Date()) {
  const t = midnight(today);
  const dates = datesIn(title, today);
  const first = dates.find((d) => d.date >= t || !HISTORY.test(d.before));
  const deadline = deadlineOf(dates, t);
  return deadline && (!first || (first.date < t && !first.opens) || deadline < first.date) ? deadline : (first?.date ?? null);
}

/**
 * The text of `nodes` with each digit in a link or code as "#", so no date is
 * read there and the words still are. queue.js makes a span of links alone.
 */
function datedText(nodes) {
  const text = (n, off) => {
    if (typeof n === "string") return off ? n.replace(/\d/g, "#") : n;
    if (n.tag === "br") return "\n";
    const masked = off || n.tag === "span" || n.tag === "code";
    return text(n.text ?? "", masked) + (n.kids ?? []).map((k) => text(k, masked)).join("");
  };
  return nodes.map((n) => text(n, false)).join("");
}

/**
 * When an item is due, or null: the date in its bold title, else one its text
 * calls a deadline. A line that opens with no bold may open with its date instead.
 */
function itemDue(line, today) {
  const t = midnight(today);
  const at = line.findIndex((n) => isEl(n) && n.tag === "strong");
  if (at >= 0 && !hasWords(textOf({ kids: line.slice(0, at) }))) {
    // With no date of its own, the title's words still lead the text: "**Form due:** 01-08".
    return dueOf(datedText([line[at]]), today) ?? deadlineOf(datesIn(datedText(line), today), t);
  }
  const dates = datesIn(datedText(line), today);
  return dates[0]?.opens ? dates[0].date : deadlineOf(dates, t);
}

const pad = (n) => String(n).padStart(2, "0");

/** A due date as the room shows it: `{label, tone}`; tone is past, today, soon (a week) or later. */
export function dueLabel(date, today = new Date()) {
  const days = Math.round((midnight(date) - midnight(today)) / DAY_MS);
  const md = `${WEEKDAYS[date.getDay()]} ${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
  if (days === 0) return { label: "Today", tone: "today", days };
  if (days === 1) return { label: `Tomorrow, ${md}`, tone: "soon", days };
  if (days < 0) return { label: `${md}, passed`, tone: "past", days };
  return { label: md, tone: days <= 7 ? "soon" : "later", days };
}

/** `text`'s lines `[from, to)`, less trailing blank lines: an item's exact source. */
function blockOf(lines, [from, to]) {
  const out = lines.slice(from, to);
  while (out.length && !out.at(-1).trim()) out.pop();
  return out.join("\n");
}

/**
 * The Needs you file `text` as the room shows it: `items` in file order, each
 * `{key, section, title, detail, more, links, block, line, due}` (`line`: where
 * `block` starts, `links`: `{label, url, opens}`), and `next`, the
 * soonest item dated today or later. `count` is the header's number and
 * always `items.length`. `today` is injected for tests.
 */
export function needsModel(text, today = new Date()) {
  if (typeof text !== "string" || !text) return { items: [], count: 0, next: null };
  const nodes = sections(toTree(parse(text)));
  // Lines as markdown-it counts them (a lone CR ends one too), so `line` and `block` match the app's.
  const lines = text.split(/\r\n?|\n/);
  const seen = new Map();
  const items = (asks(nodes) ?? []).map(({ node, section }) => {
    const parts = itemParts(node);
    const block = node.lines ? blockOf(lines, node.lines) : "";
    // Two identical items get distinct keys, in file order.
    const n = (seen.get(block) ?? 0) + 1;
    seen.set(block, n);
    // Open only what the app opens: https, written in the item as it stands (markdown-it may re-encode the rest).
    const links = linksOf([node]).map((l) => ({ ...l, opens: opensInApp(l.url) && block.includes(l.url) }));
    return {
      key: n > 1 ? `${block}\u0000${n}` : block,
      section,
      title: parts.title || "(untitled item)",
      detail: parts.detail,
      more: parts.more,
      links,
      block,
      line: node.lines ? node.lines[0] : null,
      due: itemDue(parts.line, today),
    };
  });
  const t = midnight(today);
  const next = items.filter((i) => i.due && i.due >= t).sort((a, b) => a.due - b.due)[0] ?? null;
  return { items, count: items.length, next };
}

/** Whether an item is due today or has passed: the room's "now". */
export const dueNow = (item, today = new Date()) => Boolean(item.due) && item.due <= midnight(today);

/** A section title reads as today's. */
export const isTodaySection = (title) => /^today\b/i.test(String(title ?? "").trim());
