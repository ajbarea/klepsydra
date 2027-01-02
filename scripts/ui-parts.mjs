// The interface's shared parts and its three bans, read from the code (#1125). src/ui-parts.test.js holds them; this
// file also writes what is generated: the lists in src/AGENTS.md, and today's counts of hand-made buttons, colours and tooltips.
//
//   node scripts/ui-parts.mjs                   say what is wrong, and exit 1 if anything is
//   node scripts/ui-parts.mjs --write           write the lists; lower the counts to today's. It never raises one
//   node scripts/ui-parts.mjs --write --moved src/OLD src/NEW   code moved: NEW takes over what OLD's count lost;
//                                               give --moved again for each further file
import { createHash } from "node:crypto";
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { dirname, join, posix, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";

export const ROOT = fileURLToPath(new URL("..", import.meta.url));
export const GUIDE = "src/AGENTS.md";
export const COUNTS = "scripts/ui-raw-counts.json";
export const MAX_LINES = 150;

/** What two or more files share from a module that draws, and that is no part: a helper, with its reason. */
export const NO_PART = {
  "src/fleet/dom.js": { NOTE_MS: "how long a note stays", OVERLAYS: "what page-wide keys yield to", usable: "asks whether the focus can go there", focusLost: "asks whether the focus is lost", announcer: "says words in a live region; draws nothing" },
  "src/fleet/games/liquids.js": { LIQUIDS: "the eight liquids' names, colours and symbols, a table" },
  "src/fleet/games/medals.js": { medalFor: "says which medal a number of moves earns; draws nothing", NAMES: "the medals' names, a table", many: "a number and its word; draws nothing", leaf: "a laurel leaf on a canvas of the hidden box", medalIcon: "a medal as a picture of the hidden box, which has no place on the wall" },
  "src/fleet/markdown.js": { createCopier: "shared clipboard helper for markdown views; draws nothing" },
  "src/fleet/sidepanel.js": { createEdge: "the one edge the side drawers share; the page makes it once" },
  "src/gaugeview.js": { readMode: "reads the ramp's setting", readStops: "reads the ramp's colours" },
  "src/settings/choices.js": { make: "builds any element" },
};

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
/** A script without its comments: `/* … *\/` that starts a line or follows a space or a bracket, and `//` likewise. Every character keeps its place. */
export const code = (js) => js.replace(/(^|[\s;,(){}[\]])(\/\*[\s\S]*?\*\/)/g, (_, before, said) => before + blank(said)).replace(/(^|[\s;,(){}[\]])(\/\/.*)$/gm, (_, before, said) => before + blank(said));

/** The parts the scripts declare: `@part Name: what for. Not: what else.` in the comment over an export, `@draws button` where the part makes buttons for you, and `@once why` where one call serves every place. */
export function parts(files) {
  const found = [];
  const wrong = [];
  for (const [file, text] of files) {
    if (!/\.m?js$/.test(file)) continue;
    const marks = text.split("@part ").length - 1;
    const here = [...text.matchAll(/\/\*\*(?:(?!\*\/)[\s\S])*?@part (?:(?!\*\/)[\s\S])*\*\/\n(?:export (?:async )?(?:function|const) ([\w$]+))?/g)].map(([doc, symbol]) => {
      // It runs to the next tag, an empty line or the comment's end, over as many lines as it needs.
      const said = /@part ([\s\S]*?)\s*(?:\n[ \t]*\*[ \t]*\n|@(?:draws|once)\b|\n[ \t]*\*[ \t]*@|\*\/)/.exec(doc)[1].replace(/\s*\n\s*\*\s*/g, " ");
      const [, name, use, not] = /^([^:]+): (\S.*?)\. Not: (\S.*?)\.?$/.exec(said) ?? [];
      return { file, symbol, name, use, not, draws: /@draws button\b/.test(doc), once: /@once\b[ \t]*(.*)/.exec(doc)?.[1] };
    });
    if (here.length !== marks || here.some((p) => !p.symbol || !p.name)) wrong.push(`${file}: an @part that is not "@part Name: what for. Not: what else." in the comment right over an export`);
    found.push(...here.filter((p) => p.symbol && p.name));
  }
  const names = found.map((p) => p.name);
  for (const name of new Set(names)) if (names.indexOf(name) !== names.lastIndexOf(name)) wrong.push(`two parts are named ${name}`);
  return { parts: found.sort((a, b) => (a.name < b.name ? -1 : 1)), wrong };
}

const IMPORT = /(?:import|const|let)\s*\{([^}]*)\}\s*(?:from\s*|=\s*await import\(\s*)["'](\.[^"']+)["']\)?;?/g;
/** Who imports what: each file's named imports, `const { a: b } = await import(…)` too, as { from, name, as }. */
function imports(files) {
  return new Map([...files].filter(([f]) => /\.m?js$/.test(f)).map(([file, text]) => [file, [...text.matchAll(IMPORT)].flatMap(([, list, from]) =>
    list.split(",").map((s) => s.trim()).filter(Boolean).map((s) => {
      const [name, as = name] = s.split(/\s+as\s+|\s*:\s*/);
      return { from: posix.join(dirname(file), from), name, as };
    }))]));
}

const DRAWS = /\bcreateElement(NS)?\(|\.innerHTML\b|insertAdjacentHTML\(/;
/** What is wrong with the parts: one that fewer than two places use, or a thing two files share from a module that draws, and that is neither a part nor in NO_PART. */
export function unshared(files, list, noPart = NO_PART) {
  const wrong = [];
  const all = imports(files);
  const uses = (text, name) => [...text.replace(IMPORT, "").matchAll(new RegExp(`(?<![\\w$.-])${name.replace("$", "\\$")}(?![\\w$-])`, "g"))].length;
  for (const p of list) {
    if (p.once !== undefined && p.once.length < 12) wrong.push(`${p.file}: @once needs its reason in words, on the same line`);
    const own = uses(code(files.get(p.file)), p.symbol) - 1; // less its declaration
    const others = [...all].flatMap(([f, got]) => got.filter((i) => i.from === p.file && i.name === p.symbol).map((i) => uses(code(files.get(f)), i.as)));
    if ([own, ...others].reduce((a, b) => a + b) < (p.once === undefined ? 2 : 1)) wrong.push(`${p.file}: ${p.symbol} (${p.name}) is no shared part: ${p.once === undefined ? "fewer than two places use it. If one call serves every place, say so under its @part: @once why" : "nothing uses it"}`);
  }
  const shared = new Map();
  for (const [f, got] of all) for (const i of got) if (DRAWS.test(code(files.get(i.from) ?? ""))) shared.set(`${i.from} ${i.name}`, (shared.get(`${i.from} ${i.name}`) ?? new Set()).add(f));
  for (const [key, by] of shared) {
    const [file, name] = key.split(" ");
    if (by.size > 1 && !noPart[file]?.[name] && !list.some((p) => p.file === file && p.symbol === name)) wrong.push(`${file}: ${by.size} files share ${name}: give it an @part, or a reason in NO_PART (scripts/ui-parts.mjs)`);
  }
  return wrong;
}

/** `#1125` is an issue, not a colour; `#feed` after a dot is a private field, and in a call such as `$("#feed")` an id. */
const HEX = "(?<![.\\w]|(?:\\$|closest|matches|querySelector(?:All)?)(?:\\?\\.)?\\(\\s*[\"'`])#(?![1-9]\\d{3}(?![\\w-]))(?:[0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3,4})(?![\\w-])";
/** A colour function given numbers of its own; `rgb(var(--x) / 0.5)` and `oklch(from var(--x) l c h)` only mix a token. */
const MIXED = "(?<![\\w-])(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\\(\\s*(?:(?:srgb|srgb-linear|display-p3|a98-rgb|prophoto-rgb|rec2020|xyz|xyz-d50|xyz-d65)\\s+)?(?:[-.\\d]|\\$\\{|none\\b|var\\([^()]*\\)\\s+[-.\\dvn])";
const NAMED = "(?<![\\w-])(?:aliceblue|antiquewhite|aqua|aquamarine|azure|beige|bisque|black|blanchedalmond|blue|blueviolet|brown|burlywood|cadetblue|chartreuse|chocolate|coral|cornflowerblue|cornsilk|crimson|cyan|dark[a-z]+|deeppink|deepskyblue|dim[ge]r[ae]y|dodgerblue|firebrick|floralwhite|forestgreen|fuchsia|gainsboro|ghostwhite|gold|goldenrod|gr[ae]y|green|greenyellow|honeydew|hotpink|indianred|indigo|ivory|khaki|lavender|lavenderblush|lawngreen|lemonchiffon|light(?:blue|coral|cyan|goldenrodyellow|gr[ae]y|green|pink|salmon|seagreen|skyblue|slategr[ae]y|steelblue|yellow)|lime|limegreen|linen|magenta|maroon|medium[a-z]+|midnightblue|mintcream|mistyrose|moccasin|navajowhite|navy|oldlace|olive|olivedrab|orange|orangered|orchid|pale[a-z]+|papayawhip|peachpuff|peru|pink|plum|powderblue|purple|rebeccapurple|red|rosybrown|royalblue|saddlebrown|salmon|sandybrown|seagreen|seashell|sienna|silver|skyblue|slateblue|slategr[ae]y|snow|springgreen|steelblue|tan|teal|thistle|tomato|turquoise|violet|wheat|white|whitesmoke|yellow|yellowgreen)(?![\\w(-])";
const COLOUR = new RegExp(`${HEX}|${MIXED}`, "gi");
const COLOUR_CSS = new RegExp(`${HEX}|${MIXED}|${NAMED}`, "gi");

/** Where each match of `re` in `text` starts, moved by `by`. */
const at = (text, re, by = 0) => [...text.matchAll(re)].map((m) => m.index + by);

/** Properties whose words are names, not colours: `animation: snow 2s`. */
const NAMES = /^(?:animation|view-transition|container|font|grid)(?:-[\w-]+)?$/;

/** The page itself, whatever it wears: `:root`, `:root[data-scheme="light"]`, `:root:not(.served)`. */
const ROOT_RULE = /^:root(\[[^\]]*\]|:[\w-]+(\([^)]*\))?|\.[\w-]+)*$/;

/** The colours of a stylesheet's declarations; a custom property set in a `:root` rule is a token when `tokens`. */
function cssColours(css, tokens, by = 0) {
  const text = css.replace(/\/\*[\s\S]*?\*\//g, blank);
  const out = [];
  const open = []; // the rules and queries around the declaration
  // A rule's or a query's head, or one declaration: whichever `{`, `}` or `;` ends the run.
  for (const m of text.matchAll(/((?:"[^"]*"|'[^']*'|url\((?:"[^"]*"|'[^']*'|[^)"']*)\)|[^{};])*)([{};]|$)/g)) {
    const rule = open.findLast((h) => !/^@(?!property\b)/.test(h)) ?? "";
    if (m[2] === "{") open.push(m[1].trim());
    const [head, prop] = /^\s*([\w-]+)\s*:/.exec(m[1]) ?? [];
    const token = tokens && (rule.startsWith("@property") || (prop?.startsWith("--") && rule.split(",").some((s) => ROOT_RULE.test(s.trim()))));
    if (m[2] !== "{" && head && !token && !NAMES.test(prop)) {
      const value = m[1].slice(head.length).replace(/"[^"]*"|'[^']*'|url\([^)]*\)/g, blank);
      out.push(...at(value, COLOUR_CSS, by + m.index + head.length));
    }
    if (m[2] === "}") open.pop();
  }
  return out;
}

const TAG = /<button\b[^>]*|<input\b[^>]*\btype=["']?(?:button|submit|reset)\b[^>]*|<[\w-]+\b[^>]*\brole=["']button["'][^>]*/g;
/** Buttons written as markup; an item of a menu (menu.js) or of a pick-one group (radios.js) belongs to that part. */
const tags = (text) => [...text.matchAll(TAG)].filter(([t]) => !/\brole=["'](?:menuitem(?:radio|checkbox)?|radio)["']/.test(t)).map((m) => m.index);

// The browser's own tooltip in a script: `x.title =` or `x["title"] ||=`, `setAttribute("title", …)`, an attribute in markup, or a `title:` given to what makes an element. A page's own title is none.
const TITLE_JS = /(?<!\bdocument)(?:\.title|\[\s*["'`]title["'`]\s*\])\s*(?:\|\||&&|\?\?)?=(?!=)|\bsetAttribute\(\s*["'`]title["'`]|<[a-z][\w-]*\s(?:[^<>]*\s)?title=|(?:(?<![\w$.])(?:make|el|node|button)|\bObject\.assign\(\s*[\w$.]*\bcreateElement)\((?:[^;{}]|\$?\{[^{};]*\})*?\{(?:[^{};]|\$\{[^{}]*\})*?(?<![\w$."'`-])(?:["']?title["']?\s*:|(?<=[{,]\s*)title\s*[,}])/g;
/** Where `file` makes a button, names a colour or sets a browser's tooltip by hand: { button: [index], color: [index], title: [index] }. */
function found(file, raw) {
  if (file.endsWith(".css")) return { button: [], color: cssColours(raw, TOKEN_FILES.includes(file)), title: [] };
  if (file.endsWith(".html")) {
    const text = raw.replace(/<!--[\s\S]*?-->/g, blank);
    const styles = [...text.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].flatMap((m) => cssColours(m[1], false, m.index + m[0].indexOf(">") + 1));
    const attrs = [...text.matchAll(/\s(?:style|content|(?:[\w-]+-)?color|fill|stroke)=("[^"]*"|'[^']*')/g)].flatMap((m) => at(m[1], COLOUR_CSS, m.index + m[0].length - m[1].length));
    return { button: tags(text), color: [...styles, ...attrs], title: at(text, /<[a-z][\w-]*\s(?:[^<>]*\s)?title\s*=/g) };
  }
  const text = code(raw);
  // A bare helper given the tag, `make("button")` or `el(doc, "button")`, or any createElement; then a tag or a role chosen by `? "a" : "button"`.
  const made = at(text, /(?:(?<![\w$.])[\w$]+|\bcreateElement)\(\s*(?:[\w$.]+\s*,\s*)?["'`]button["'`]/g);
  const chosen = at(text, /(?<!\btype["'`]?\s*[:=](?!=)[^,;\n]*)\?\s*(?:(?:["'`][\w-]*["'`]|[\w$.]+)\s*:\s*)?["'`]button["'`]/g);
  const roles = at(text, /(?<!<[a-z][^<>;]*|\[)\brole["'`]?\s*[:=,]\s*["'`]button["'`]/g);
  return { button: [...made, ...chosen, ...roles, ...tags(text)], color: at(text, COLOUR), title: at(text, TITLE_JS) };
}

const WAIVER = /(?:\/\/|\/\*|<!--).*?\braw-ok:[ \t]*(.*?)[ \t]*(?:\*\/|-->|$)/;
/**
 * What is made by hand, in the parts' own files too: { button: { file: [line] }, color: …, title: … }, and what is wrong with
 * the exceptions. A comment `raw-ok: why` excuses its own line, or the next one where it stands alone.
 */
export function raw(files) {
  const lines = { button: {}, color: {}, title: {} };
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
      const here = starts.sort((a, b) => a - b).map((i) => text.slice(0, i).split("\n").length).filter((n) => {
        if (excused.has(n)) used.add(n);
        return !excused.has(n);
      });
      if (here.length) lines[kind][file] = here;
    }
    for (const [n, said] of excused) if (!used.has(n)) wrong.push(`${file}:${said}: raw-ok excuses nothing here`);
  }
  return { lines, wrong };
}

/** A count as it is kept: the number, and a mark of the lines behind it. Nothing checks the mark: it makes two branches that each lower one count conflict in git, instead of merging into a number that is wrong. */
const kept = (rows, lines) => `${lines.length} ${createHash("sha256").update(lines.map((n) => rows[n - 1].trim()).join("\n")).digest("hex").slice(0, 8)}`;
const count = (said) => Number.parseInt(said ?? 0, 10);
/** How today's `lines` differ from the kept `counts`: more is a new one, fewer lowers the count. */
export function drift(lines, counts) {
  const [more, fewer] = [[], []];
  for (const kind of Object.keys(lines)) {
    for (const file of new Set([...Object.keys(lines[kind]), ...Object.keys(counts[kind] ?? {})])) {
      const [now, was] = [lines[kind][file]?.length ?? 0, count(counts[kind]?.[file])];
      const said = `${file}: ${kind}s made by hand: ${now}, and ${was}`;
      if (now > was) more.push(`${said} allowed. Use a shared part or a token, or say why not: ${GUIDE}. Your diff shows the new one${now > 12 ? "" : `; they are on lines ${lines[kind][file].join(", ")}`}`);
      if (now < was) fewer.push(`${said} counted. Lower it: node scripts/ui-parts.mjs --write`);
    }
  }
  return { more, fewer };
}

const block = (id, body) => `<!-- ${id}: written by node scripts/ui-parts.mjs --write -->\n${body}\n\n<!-- /${id} -->`; // Claude Code drops the comments, so the blank line is what ends the table
/** The two lists `src/AGENTS.md` takes from the code. */
export function lists(list) {
  const where = (p) => `\`${p.symbol}\` in \`${p.file}\``;
  const drawn = list.filter((p) => p.draws).map((p) => p.name);
  return {
    parts: block("parts", ["| Part | Where | Use it for | Not for |", "| --- | --- | --- | --- |", ...list.map((p) => `| ${p.name} | ${where(p)} | ${[p.use, p.not].map((s) => s.replaceAll("|", "\\|")).join(" | ")} |`)].join("\n")),
    banned: block("banned", ["| By hand | Instead |", "| --- | --- |",
      `| a button: \`<button>\`, \`createElement("button")\`, \`role="button"\` | a part that makes it for you: ${drawn.join(", ")} |`,
      `| a color: \`#c9a24a\`, \`rgb(0 0 0)\`, \`white\` | a token, \`var(--text)\`: the \`:root\` rules of ${TOKEN_FILES.map((f) => `\`${f}\``).join(", ")} |`,
      `| the browser's own tooltip: \`title="Close"\`, \`b.title =\` | the app's: \`setTip\` in \`src/fleet/tips.js\` |`].join("\n")),
  };
}

const BLOCK = (id) => new RegExp(`<!-- ${id}:[^\\n]*-->[\\s\\S]*?<!-- /${id} -->`);
/** `guide` with its lists as the code has them. */
export const written = (guide, list) => Object.entries(lists(list)).reduce((text, [id, body]) => text.replace(BLOCK(id), () => body), guide);

/** What is wrong with the guide: a list that differs from the code, a path or a name in it that is not there, or too many lines. `read(path)` is a file's text, " " for a folder, null for neither. */
export function guideFaults(guide, list, read) {
  const wrong = [];
  for (const [id, body] of Object.entries(lists(list))) {
    const has = BLOCK(id).exec(guide)?.[0];
    if (!has) wrong.push(`${GUIDE}: the ${id} list has lost a marker: put back <!-- ${id}: --> above it and <!-- /${id} --> below, then node scripts/ui-parts.mjs --write`);
    else if (has !== body) wrong.push(`${GUIDE}: its ${id} list is not what the code says: node scripts/ui-parts.mjs --write`);
  }
  for (const path of new Set([...guide.matchAll(/`((?:src|scripts|docs|fleet)\/[\w./-]+)`/g)].map((m) => m[1]))) if (read(path) === null) wrong.push(`${GUIDE}: no ${path}`);
  for (const [, symbol, path] of guide.matchAll(/`([\w$-]+)` in `((?:src|scripts)\/[\w./-]+)`/g)) {
    const text = read(path);
    if (text === null) continue;
    const named = new RegExp(`(?<![\\w$-])${symbol.replaceAll("$", "\\$")}(?![\\w$-])`);
    if (!named.test(text)) wrong.push(`${GUIDE}: no ${symbol} in ${path}`);
    else if ([...text.matchAll(IMPORT)].some(([, names]) => named.test(names))) wrong.push(`${GUIDE}: ${symbol} has moved out of ${path}, which only imports it now`);
  }
  for (const row of (/^## Not one part yet\n([\s\S]*?)(?=^## |(?![\s\S]))/m.exec(guide)?.[1] ?? "").split("\n")) {
    const p = list.find((it) => row.includes(`\`${it.symbol}\` in \`${it.file}\``));
    if (p) wrong.push(`${GUIDE}: ${p.name} is a part now: delete its row under "Not one part yet"`);
  }
  const length = guide.trimEnd().split("\n").length;
  if (length > MAX_LINES) wrong.push(`${GUIDE}: ${length} lines, ${MAX_LINES} at most`);
  return wrong;
}

/**
 * The counts to keep: today's where they are lower, else as they were. Each of `moves` ([old, new]) hands on what the
 * old file lost, as far as the new one needs it. Throws on a rise.
 */
export function lowered(files, lines, counts, moves = []) {
  const next = {};
  for (const kind of Object.keys(lines)) {
    const today = (f) => lines[kind][f]?.length ?? 0;
    const room = Object.fromEntries(Object.entries(counts[kind] ?? {}).map(([f, said]) => [f, count(said)]));
    for (const [from, to] of moves) {
      const goes = Math.max(0, Math.min((room[from] ?? 0) - today(from), today(to) - (room[to] ?? 0)));
      room[from] = (room[from] ?? 0) - goes;
      room[to] = (room[to] ?? 0) + goes;
    }
    const { more } = drift({ [kind]: lines[kind] }, { [kind]: room });
    if (more.length) throw new Error(more.join("\n"));
    next[kind] = Object.fromEntries(Object.entries(lines[kind]).map(([f, l]) => [f, l.length === count(counts[kind]?.[f]) ? counts[kind][f] : kept(files.get(f).split("\n"), l)]));
  }
  return next;
}

/** The moves a command names. Throws where one lacks a file, or names one that never had a count or is not there. */
export function movesOf(args, files, counts) {
  return args.flatMap((a, i) => (a === "--moved" ? [args.slice(i + 1, i + 3)] : [])).map(([from, to]) => {
    if (!Object.values(counts).some((by) => from in by)) throw new Error(`--moved OLD NEW: ${from ?? "OLD"} has no count. If --write has run since the move, take main's counts first: git checkout origin/main -- ${COUNTS}`);
    if (!files.has(to)) throw new Error(`--moved OLD NEW: there is no ${to ?? "NEW"}`);
    return [from, to];
  });
}

/** The kept counts of the tree at `root`. */
export function countsOf(root = ROOT) {
  const said = readFileSync(join(root, COUNTS), "utf8");
  if (/^<<<<<<< /m.test(said)) throw new Error(`${COUNTS} has git's conflict marks: another branch lowered a count too. Take main's file (git checkout origin/main -- ${COUNTS}), then node scripts/ui-parts.mjs --write, with your --moved again if you had one`);
  try {
    return JSON.parse(said);
  } catch (e) {
    throw new Error(`${COUNTS}: ${e.message}`);
  }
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
  const { lines, wrong: excuses } = raw(files);
  const { more, fewer } = drift(lines, countsOf(root));
  const gone = TOKEN_FILES.filter((f) => !files.has(f)).map((f) => `${f} is gone: name the file that has its :root rules now in TOKEN_FILES (scripts/ui-parts.mjs)`);
  return [...gone, ...wrong, ...unshared(files, list), ...guideFaults(readFileSync(join(root, GUIDE), "utf8"), list, reader(root)), ...excuses, ...more, ...fewer];
}

/** What the command does with `args`; returns what is wrong after it. */
function main(args) {
  const known = (a, i) => (i === 0 ? a === "--write" : a === "--moved" || args[i - 1] === "--moved" || args[i - 2] === "--moved");
  if (!args.every(known)) return [`Not a command: ${args.join(" ")}. It is: node scripts/ui-parts.mjs [--write [--moved src/OLD src/NEW]...]`];
  if (args.includes("--write")) {
    const files = sources();
    const was = countsOf();
    writeFileSync(join(ROOT, GUIDE), written(readFileSync(join(ROOT, GUIDE), "utf8"), parts(files).parts));
    try {
      writeFileSync(join(ROOT, COUNTS), `${JSON.stringify(lowered(files, raw(files).lines, was, movesOf(args, files, was)), null, 1)}\n`);
    } catch (e) {
      return [`The counts stay as they were. ${e.message}`];
    }
  }
  return faults();
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  let wrong;
  try {
    wrong = main(process.argv.slice(2));
  } catch (e) {
    wrong = [e.message];
  }
  if (wrong.length) console.error(wrong.join("\n"));
  process.exitCode = wrong.length ? 1 : 0;
}
