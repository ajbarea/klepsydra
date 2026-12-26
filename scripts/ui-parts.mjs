// The interface's shared parts and its two bans, read from the code (#1125). src/ui-parts.test.js holds them; this
// file also writes what is generated: the lists in src/AGENTS.md, and today's counts of hand-made buttons and colours.
//
//   node scripts/ui-parts.mjs                   say what is wrong, and exit 1 if anything is
//   node scripts/ui-parts.mjs --write           write the lists; lower the counts to today's. It never raises one
//   node scripts/ui-parts.mjs --write --moved src/OLD src/NEW   code moved: NEW takes over what OLD's count lost
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { dirname, join, posix, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";

export const ROOT = fileURLToPath(new URL("..", import.meta.url));
export const GUIDE = "src/AGENTS.md";
export const COUNTS = "scripts/ui-raw-counts.json";
export const MAX_LINES = 150;

/** Modules that draw, and that two or more files import, but that hold no part. */
export const NO_PART = { "src/gaugeview.js": "two files share how it reads the ramp's colours; only the phone wall uses its rows" };

/** Where a colour gets its name: a custom property set in a `:root` rule of one of these. */
export const TOKEN_FILES = ["src/fleet/wall.css", "src/style.css", "src/fleet/badge.css"];

/** The pages' own scripts, styles and markup, by path: no tests, nothing vendored. */
export function sources(root = ROOT) {
  return new Map(readdirSync(join(root, "src"), { recursive: true })
    .map((f) => relative(root, join(root, "src", f)).split(sep).join("/"))
    .filter((f) => /\.(m?js|css|html)$/.test(f) && !/\.test\.m?js$/.test(f) && !f.startsWith("src/vendor/"))
    .sort()
    .map((f) => [f, readFileSync(join(root, f), "utf8")]));
}

const blank = (s) => s.replace(/[^\n]/g, " ");
/** A script without its comments, each of which stands on lines of its own or ends one after two spaces, or after a space and one of `;,{})]`. Every character keeps its place. */
export const code = (js) => js.replace(/^[ \t]*\/\*[\s\S]*?\*\//gm, blank).replace(/(^[ \t]*|[;,{})\]][ \t]+|[ \t]{2,})(\/\/.*)$/gm, (_, before, said) => before + blank(said));

/** The parts the scripts declare: `@part Name: what for. Not: what else.` in the comment over an export, and `@draws KIND` where the file makes that part's own. */
export function parts(files) {
  const found = [];
  const wrong = [];
  for (const [file, text] of files) {
    if (!/\.m?js$/.test(file)) continue;
    const marks = text.split("@part ").length - 1;
    const here = [...text.matchAll(/\/\*\*(?:(?!\*\/)[\s\S])*?@part (?:(?!\*\/)[\s\S])*\*\/\n(?:export (?:async )?(?:function|const) ([\w$]+))?/g)].map(([doc, symbol]) => {
      const [, name, use, not] = /@part ([^:\n]+): (\S.*?)\. Not: (\S.*?)\.?(?: \*\/)?$/m.exec(doc) ?? [];
      return { file, symbol, name, use, not, draws: /@draws (\w+)/.exec(doc)?.[1] ?? null };
    });
    if (here.length !== marks || here.some((p) => !p.symbol || !p.name)) wrong.push(`${file}: an @part that is not "@part Name: what for. Not: what else." in the comment right over an export`);
    found.push(...here.filter((p) => p.symbol && p.name));
  }
  const names = found.map((p) => p.name);
  for (const name of new Set(names)) if (names.indexOf(name) !== names.lastIndexOf(name)) wrong.push(`two parts are named ${name}`);
  return { parts: found.sort((a, b) => (a.name < b.name ? -1 : 1)), wrong };
}

const IMPORT = /import\s*\{([^}]*)\}\s*from\s*["'](\.[^"']+)["'];?/g;
/** Who imports what: each file's named imports as { from, name, as }. */
function imports(files) {
  return new Map([...files].filter(([f]) => /\.m?js$/.test(f)).map(([file, text]) => [file, [...text.matchAll(IMPORT)].flatMap(([, list, from]) =>
    list.split(",").map((s) => s.trim()).filter(Boolean).map((s) => {
      const [name, as = name] = s.split(/\s+as\s+/);
      return { from: posix.join(dirname(file), from), name, as };
    }))]));
}

const DRAWS = /\bcreateElement(NS)?\(|\.innerHTML\b|insertAdjacentHTML\(/;
/** What is wrong with the parts: one that fewer than two places use, or a module that draws for two files and declares none. */
export function unshared(files, list) {
  const wrong = [];
  const all = imports(files);
  const uses = (text, name) => [...text.replace(IMPORT, "").matchAll(new RegExp(`(?<![\\w$.-])${name.replace("$", "\\$")}(?![\\w$-])`, "g"))].length;
  for (const p of list) {
    const own = uses(code(files.get(p.file)), p.symbol) - 1; // less its declaration
    const others = [...all].flatMap(([f, got]) => got.filter((i) => i.from === p.file && i.name === p.symbol).map((i) => uses(code(files.get(f)), i.as)));
    if ([own, ...others].reduce((a, b) => a + b) < 2) wrong.push(`${p.file}: ${p.symbol} (${p.name}) is no shared part: fewer than two places use it`);
  }
  for (const [file, text] of files) {
    if (!/\.m?js$/.test(file) || !DRAWS.test(code(text)) || list.some((p) => p.file === file)) continue;
    const by = [...all].filter(([, got]) => got.some((i) => i.from === file)).map(([f]) => f);
    const shared = [...all].flatMap(([, got]) => [...new Set(got.filter((i) => i.from === file).map((i) => i.name))]).some((n, i, names) => names.indexOf(n) !== i);
    if (shared && !(file in NO_PART)) wrong.push(`${file}: ${by.length} files share it and it draws, so it holds a part: give it an @part, or a reason in NO_PART (scripts/ui-parts.mjs)`);
  }
  return wrong;
}

const HEX = "#(?:[0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3,4})(?![\\w-])";
/** A colour function given numbers of its own; `rgb(var(--x) / 0.5)` and `oklch(from var(--x) l c h)` only mix a token. */
const MIXED = "(?<![\\w-])(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\\(\\s*(?:(?:srgb|srgb-linear|display-p3|a98-rgb|prophoto-rgb|rec2020|xyz|xyz-d50|xyz-d65)\\s+)?(?:[-.\\d]|\\$\\{)";
const NAMED = "(?<![\\w-])(?:aliceblue|antiquewhite|aqua|aquamarine|azure|beige|bisque|black|blanchedalmond|blue|blueviolet|brown|burlywood|cadetblue|chartreuse|chocolate|coral|cornflowerblue|cornsilk|crimson|cyan|dark[a-z]+|deeppink|deepskyblue|dim[ge]r[ae]y|dodgerblue|firebrick|floralwhite|forestgreen|fuchsia|gainsboro|ghostwhite|gold|goldenrod|gr[ae]y|green|greenyellow|honeydew|hotpink|indianred|indigo|ivory|khaki|lavender|lavenderblush|lawngreen|lemonchiffon|light(?:blue|coral|cyan|goldenrodyellow|gr[ae]y|green|pink|salmon|seagreen|skyblue|slategr[ae]y|steelblue|yellow)|lime|limegreen|linen|magenta|maroon|medium[a-z]+|midnightblue|mintcream|mistyrose|moccasin|navajowhite|navy|oldlace|olive|olivedrab|orange|orangered|orchid|pale[a-z]+|papayawhip|peachpuff|peru|pink|plum|powderblue|purple|rebeccapurple|red|rosybrown|royalblue|saddlebrown|salmon|sandybrown|seagreen|seashell|sienna|silver|skyblue|slateblue|slategr[ae]y|snow|springgreen|steelblue|teal|thistle|tomato|turquoise|violet|wheat|white|whitesmoke|yellow|yellowgreen)(?![\\w(-])";
const COLOUR = new RegExp(`${HEX}|${MIXED}`, "gi");
const COLOUR_CSS = new RegExp(`${HEX}|${MIXED}|${NAMED}`, "gi");
const ASKS = new Set(["closest", "matches", "querySelector", "querySelectorAll", "is"]);

/** Where each match of `re` in `text` starts, moved by `by`. */
const at = (text, re, by = 0) => [...text.matchAll(re)].map((m) => m.index + by);

/** The colours of a stylesheet's declarations; a custom property set in a `:root` rule is a token when `tokens`. */
function cssColours(css, tokens, by = 0) {
  const text = css.replace(/\/\*[\s\S]*?\*\//g, blank);
  const out = [];
  let rule = "";
  // A rule's or a query's head, or one declaration: whichever `{`, `}` or `;` ends the run.
  for (const m of text.matchAll(/((?:"[^"]*"|'[^']*'|url\((?:"[^"]*"|'[^']*'|[^)"']*)\)|[^{};])*)([{};]|$)/g)) {
    if (m[2] === "{") rule = m[1].trim();
    const [head, prop] = /^\s*([\w-]+)\s*:/.exec(m[1]) ?? [];
    if (m[2] === "{" || !head || (tokens && prop.startsWith("--") && /^:root(\[[^\]]*\]|:not\([^)]*\))*$/.test(rule))) continue;
    const value = m[1].slice(head.length).replace(/"[^"]*"|'[^']*'|url\([^)]*\)/g, blank);
    out.push(...at(value, COLOUR_CSS, by + m.index + head.length));
  }
  return out;
}

const TAG = /<button\b[^>]*|<input\b[^>]*\btype=["']?(?:button|submit|reset)\b[^>]*|<[\w-]+\b[^>]*\brole=["']button["'][^>]*/g;
/** Buttons written as markup; an item of a menu (menu.js) or of a pick-one group (radios.js) belongs to that part. */
const tags = (text) => [...text.matchAll(TAG)].filter(([t]) => !/\brole=["'](?:menuitem(?:radio|checkbox)?|radio)["']/.test(t)).map((m) => m.index);

/** Where `file` makes a button or names a colour by hand: { button: [index], color: [index] }. */
function found(file, raw) {
  if (file.endsWith(".css")) return { button: [], color: cssColours(raw, TOKEN_FILES.includes(file)) };
  if (file.endsWith(".html")) {
    const text = raw.replace(/<!--[\s\S]*?-->/g, blank);
    const styles = [...text.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].flatMap((m) => cssColours(m[1], false, m.index + m[0].indexOf(">") + 1));
    const attrs = [...text.matchAll(/\s(?:style|content|(?:[\w-]+-)?color|fill|stroke)=("[^"]*"|'[^']*')/g)].flatMap((m) => at(m[1], COLOUR_CSS, m.index + m[0].length - m[1].length));
    return { button: tags(text), color: [...styles, ...attrs] };
  }
  const text = code(raw);
  const made = [...text.matchAll(/([\w$]+)\(\s*(?:[\w$.]+\s*,\s*)?["'`]button["'`]/g)].filter(([, f]) => !ASKS.has(f)).map((m) => m.index);
  const roles = at(text, /(?<!<[^>]*|\[)\brole["'`]?\s*[:=,]\s*["'`]button["'`]/g);
  return { button: [...made, ...roles, ...tags(text)], color: at(text, COLOUR) };
}

const WAIVER = /(?:\/\/|\/\*|<!--).*?\braw-ok:[ \t]*(.*?)[ \t]*(?:\*\/|-->|$)/;
/**
 * What is made by hand outside the parts that draw it: { button: { file: [line] }, color: … }, and what is wrong with
 * the exceptions. A comment `raw-ok: why` excuses its own line, or the next one where it stands alone.
 */
export function raw(files, list) {
  const lines = { button: {}, color: {} };
  const wrong = [];
  for (const [file, text] of files) {
    const rows = text.split("\n");
    const excused = new Map();
    rows.forEach((row, i) => {
      const why = WAIVER.exec(row);
      if (!why) return;
      const alone = /^\s*(\/\/.*|\/\*.*\*\/|<!--.*-->)\s*$/.test(row);
      excused.set(alone ? i + 2 : i + 1, i + 1);
      if (why[1].length < 12) wrong.push(`${file}:${i + 1}: raw-ok needs its reason in words`);
    });
    const used = new Set();
    for (const [kind, starts] of Object.entries(found(file, text))) {
      const drawn = list.some((p) => p.file === file && p.draws === kind);
      const here = starts.sort((a, b) => a - b).map((i) => text.slice(0, i).split("\n").length).filter((n) => {
        if (excused.has(n)) used.add(n);
        return !excused.has(n);
      });
      if (here.length && !drawn) lines[kind][file] = here;
    }
    for (const [n, said] of excused) if (!used.has(n)) wrong.push(`${file}:${said}: raw-ok excuses nothing here`);
  }
  return { lines, wrong };
}

const tally = (lines) => Object.fromEntries(Object.entries(lines).map(([kind, by]) => [kind, Object.fromEntries(Object.entries(by).map(([f, l]) => [f, l.length]))]));
/** How today's `lines` differ from the kept `counts`: more is a new one, fewer lowers the count. */
export function drift(lines, counts) {
  const [more, fewer] = [[], []];
  for (const kind of Object.keys(lines)) {
    for (const file of new Set([...Object.keys(lines[kind]), ...Object.keys(counts[kind] ?? {})])) {
      const [now, was] = [lines[kind][file]?.length ?? 0, counts[kind]?.[file] ?? 0];
      if (now > was) more.push(`${file}: ${kind}s made by hand: ${now}, and ${was} allowed (lines ${[...new Set(lines[kind][file])].join(", ")}). Use a shared part or a token: ${GUIDE}`);
      if (now < was) fewer.push(`${file}: ${kind}s made by hand: ${now}, and ${was} counted. Lower it: node scripts/ui-parts.mjs --write`);
    }
  }
  return { more, fewer };
}

const block = (id, body) => `<!-- ${id}: written by node scripts/ui-parts.mjs --write -->\n${body}\n\n<!-- /${id} -->`; // Claude Code drops the comments, so the blank line is what ends the table
/** The two lists `src/AGENTS.md` takes from the code. */
export function lists(list) {
  const where = (p) => `\`${p.symbol}\` in \`${p.file}\``;
  const drawn = list.filter((p) => p.draws === "button").map((p) => p.name);
  return {
    parts: block("parts", ["| Part | Where | Use it for | Not for |", "| --- | --- | --- | --- |", ...list.map((p) => `| ${p.name} | ${where(p)} | ${p.use} | ${p.not} |`)].join("\n")),
    banned: block("banned", ["| By hand | Instead |", "| --- | --- |",
      `| a button: \`<button>\`, \`createElement("button")\`, \`role="button"\` | a part that draws its own: ${drawn.join(", ")} |`,
      `| a color: \`#c9a24a\`, \`rgb(0 0 0)\`, \`white\` | a token, \`var(--text)\`: the \`:root\` rules of ${TOKEN_FILES.map((f) => `\`${f}\``).join(", ")} |`].join("\n")),
  };
}

const BLOCK = (id) => new RegExp(`<!-- ${id}:[^\\n]*-->[\\s\\S]*?<!-- /${id} -->`);
/** `guide` with its lists as the code has them. */
export const written = (guide, list) => Object.entries(lists(list)).reduce((text, [id, body]) => text.replace(BLOCK(id), () => body), guide);

/** What is wrong with the guide: a list that differs from the code, a path or a name in it that is not there, or too many lines. `read(path)` is a file's text, " " for a folder, null for neither. */
export function guideFaults(guide, list, read) {
  const wrong = [];
  for (const [id, body] of Object.entries(lists(list))) if (BLOCK(id).exec(guide)?.[0] !== body) wrong.push(`${GUIDE}: its ${id} list is not what the code says: node scripts/ui-parts.mjs --write`);
  for (const path of new Set([...guide.matchAll(/`((?:src|scripts|docs|fleet)\/[\w./-]+)`/g)].map((m) => m[1]))) if (read(path) === null) wrong.push(`${GUIDE}: no ${path}`);
  for (const [, symbol, path] of guide.matchAll(/`([\w$-]+)` in `((?:src|scripts)\/[\w./-]+)`/g)) if (read(path) !== null && !new RegExp(`(?<![\\w$-])${symbol.replaceAll("$", "\\$")}(?![\\w$-])`).test(read(path))) wrong.push(`${GUIDE}: no ${symbol} in ${path}`);
  const length = guide.trimEnd().split("\n").length;
  if (length > MAX_LINES) wrong.push(`${GUIDE}: ${length} lines, ${MAX_LINES} at most`);
  return wrong;
}

/** The counts to keep: today's where they are lower, else as they were; `moved` ([old, new]) hands on what the old file lost. Throws on a rise. */
export function lowered(lines, counts, moved = null) {
  const now = tally(lines);
  const next = {};
  for (const kind of Object.keys(now)) {
    const room = { ...counts[kind] };
    if (moved) {
      const [from, to] = moved;
      const lost = (room[from] ?? 0) - (now[kind][from] ?? 0);
      if (lost > 0) room[to] = (room[to] ?? 0) + lost;
    }
    const { more } = drift({ [kind]: lines[kind] }, { [kind]: room });
    if (more.length) throw new Error(more.join("\n"));
    next[kind] = now[kind];
  }
  return next;
}

/** What `guideFaults` reads files with. */
export const reader = (root = ROOT) => (path) => {
  try {
    return readFileSync(join(root, path), "utf8");
  } catch (e) {
    return e.code === "EISDIR" ? " " : null;
  }
};

/** Everything wrong with the tree at `root`. */
export function faults(root = ROOT) {
  const files = sources(root);
  const { parts: list, wrong } = parts(files);
  const { lines, wrong: excuses } = raw(files, list);
  const { more, fewer } = drift(lines, JSON.parse(readFileSync(join(root, COUNTS), "utf8")));
  return [...wrong, ...unshared(files, list), ...guideFaults(readFileSync(join(root, GUIDE), "utf8"), list, reader(root)), ...excuses, ...more, ...fewer];
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2);
  if (args.includes("--write")) {
    const files = sources();
    const { parts: list } = parts(files);
    const { lines } = raw(files, list);
    const i = args.indexOf("--moved");
    try {
      const counts = lowered(lines, JSON.parse(readFileSync(join(ROOT, COUNTS), "utf8")), i < 0 ? null : args.slice(i + 1, i + 3));
      writeFileSync(join(ROOT, COUNTS), `${JSON.stringify(counts, null, 1)}\n`);
    } catch (e) {
      console.error(`The counts stay as they were:\n${e.message}`);
    }
    writeFileSync(join(ROOT, GUIDE), written(readFileSync(join(ROOT, GUIDE), "utf8"), list));
  }
  const wrong = faults();
  if (wrong.length) console.error(wrong.join("\n"));
  process.exitCode = wrong.length ? 1 : 0;
}
