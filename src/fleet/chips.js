// The gauge strip's chips: one per account and engine,
// built from toRows' rows so the readings and the route have one source.
// Pure: no DOM, no Tauri, so the floating strip, the wall header and the
// tests all share it.
import {
  ROUTE_ORDER,
  STALE_AFTER_MS,
  ageWords,
  backOf,
  formatAgeShort,
  formatCountdownShort,
  laneGroups,
  resetOf,
  restingLast,
  routeLane,
  unknownRoom,
  windowLabel,
} from "../gauge.js";

// Past this age a chip dims and names its age instead of looking live.
export { STALE_AFTER_MS };
// What the group of accounts that are out is called, to a screen reader.
export const REST_NAME = "Out until reset";
// From this age a reading's age is written out where there is room: the
// stacked layout and the hover. The linear row names it only once stale.
export const AGE_TEXT_AFTER_MS = 30 * 60 * 1000;

/** "50m old", "2h old" (agy: "ran 2h ago") from AGE_TEXT_AFTER_MS on, else null (also for an unknown age). */
export function ageText(ms, harness) {
  return Number.isFinite(ms) && ms >= AGE_TEXT_AFTER_MS ? ageWords(ms, harness) : null;
}

// A window's place in the fleet's free-first order (gauge.js ROUTE_ORDER).
const laneRank = (row) => ROUTE_ORDER.indexOf(routeLane(row));
const tightest = (rows) => rows.reduce((a, b) => ((b.pct ?? 0) > (a.pct ?? 0) ? b : a));

const HARNESS_ICON = { claude: "claude", agy: "agy", copilot: "copilot", api: "anthropic" };
export const HARNESS_NAME = { claude: "Claude", agy: "Antigravity", copilot: "Copilot", api: "API" };

// A Claude account's label that names no organisation: its own logo fits.
const PLAIN_CLAUDE = /^(personal|claude)$/i;

/**
 * An account's mark: its engine's logo, or for a Claude account that belongs
 * to an organisation, a short monogram of the organisation's name ("RIT"),
 * so it does not wear the same logo as the personal account. Two
 * organisations whose names start with the same word share a monogram; the
 * chip's name tells them apart. A real logo for such an account is a local
 * file (Settings), never committed.
 */
export function markOf(harness, label) {
  const text = String(label ?? "").trim();
  if (harness === "claude" && text && !PLAIN_CLAUDE.test(text)) {
    const mono = text.split(/[\s\-_·/.]+/).find(Boolean)?.slice(0, 4).toUpperCase();
    if (mono) return { mono };
  }
  return { icon: HARNESS_ICON[harness] ?? "anthropic" };
}

/** The name a chip is read by: "Claude · Personal", "Google AI Pro". */
export function chipName(harness, label) {
  const text = String(label ?? "").trim();
  if (harness === "claude") return text && !/^claude$/i.test(text) ? `Claude · ${text}` : "Claude";
  return text || HARNESS_NAME[harness] || harness;
}

// Built once: a formatter per call costs ~30x the format itself, and the
// strip formats every window's reset on every redraw.
const TIME = new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit" });
const HOUR = new Intl.DateTimeFormat("en-US", { hour: "numeric" });
const WEEKDAY = new Intl.DateTimeFormat("en-US", { weekday: "short" });
const DATE = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric" });
const sameDay = (a, b) => a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();

/**
 * A time of day: "3:32 PM" today, with its day this week, "Wed 10:15 AM", and
 * with its date from a week on, "Jan 28, 7:00 PM", where a day's name would
 * read as this week's. `brief` is for a small place: "Wed 10 AM" on the hour,
 * and the date alone. Null without a time.
 */
export function clockAt(sec, nowMs = Date.now(), { brief = false } = {}) {
  if (typeof sec !== "number") return null; // new Date(null * 1000) is 1970, not "no time"
  const at = new Date(sec * 1000);
  // Intl throws on a time past Date's range (a reset in microseconds, 1e13 s).
  if (!Number.isFinite(at.getTime())) return null;
  const now = new Date(nowMs);
  const time = (brief && at.getMinutes() === 0 ? HOUR : TIME).format(at);
  if (sameDay(at, now)) return time;
  if (at < new Date(now.getFullYear(), now.getMonth(), now.getDate() + 7)) return `${WEEKDAY.format(at)} ${time}`;
  return brief ? DATE.format(at) : `${DATE.format(at)}, ${time}`;
}

/** "until 3:32 PM", or "until it resets" when the reading names no reset time. */
const untilReset = (row, nowMs) => {
  const at = clockAt(row.resetsAt, nowMs);
  return at ? `until ${at}` : "until it resets";
};

/**
 * What a chip leads with, by routing's groups. While a group is open the
 * chip shows it: the route's group when it is on this chip, else the first
 * open group in route order, the one with most room first, led by its
 * tightest window. A spent pool or week closes only its own group. With
 * every group closed the chip reads "out" until the group back first.
 * `hidden`: the windows a closed group cannot use until it is back.
 */
export function leadOf(rows) {
  if (!rows.length) return { lead: null, out: false, hidden: [] };
  const hidden = [...hiddenRows(rows)];
  const back = backOf(rows);
  if (back) return { lead: back, out: true, hidden };
  const open = laneGroups(rows).filter((g) => !g.back)
    .map((g) => ({ rows: g.rows, lead: tightest(g.rows), rank: laneRank(g.rows[0]) }))
    .sort((a, b) => a.rank - b.rank || (a.lead.pct ?? 0) - (b.lead.pct ?? 0));
  const route = open.find((g) => g.rows.some((r) => r.isBestRoute));
  return { lead: (route ?? open[0]).lead, out: false, hidden };
}

/** A window's time in a stacked cell: the countdown, or what its reset says. */
export function cellWhen(row, nowMs = Date.now()) {
  if (row.state !== "live") return row.short;
  return row.isCapped ? untilReset(row, nowMs) : (formatCountdownShort(row.resetsAt, nowMs) ?? row.short);
}

/** How old a window's own number is (ms); NaN when its reading names no time. */
export const rowAge = (row, nowMs) => nowMs - (row.readAt ?? row.observedAt) * 1000;

/**
 * The rows a closed group hides: its windows with room that reset
 * before the group is back, since they cannot be used until then, such as a
 * session under a spent week. Keyed to the window the group waits on.
 * Shared by the chips and the phone's limit rows, so both hide the same ones.
 */
function hiddenBy(rows) {
  const out = new Map();
  for (const g of laneGroups(rows)) {
    if (!g.back) continue;
    for (const r of g.rows) if (!r.isCapped && resetOf(r) < resetOf(g.back)) out.set(r, g.back);
  }
  return out;
}

/** The rows a closed group hides, as a Set (see hiddenBy). */
export function hiddenRows(rows) {
  return new Set(hiddenBy(rows).keys());
}

/**
 * One window as the hover reads it: "This week 45% · resets Mon 1:00 PM",
 * with its own age when it is older than the chip's lead ("· read 2d ago").
 */
function windowLine(row, chip, nowMs) {
  const name = windowLabel(row.window);
  if (row.state !== "live") return `${name}: ${row.short}`;
  const pct = `${Math.floor(row.pct)}%`;
  const at = clockAt(row.resetsAt, nowMs);
  const when = row.isCapped
    ? `out ${untilReset(row, nowMs)}`
    : at
      ? `resets ${at} (in ${formatCountdownShort(row.resetsAt, nowMs)})`
      : "resets at a time the reading does not give";
  const age = rowAge(row, nowMs);
  const own = row !== chip.lead && ageText(age) && !(age <= chip.ageMs) ? ` · read ${formatAgeShort(age)} ago` : "";
  return `${name} ${pct} · ${when}${own}`;
}

// What a hidden window waits for, as the hover says it.
const WAITS_ON = { seven_day: "the week", five_hour: "the session" };

/** The chip's hover lines: its name, every window, the lead reading's age and the route. */
function detailLines(chip, nowMs) {
  const age = Number.isFinite(chip.ageMs) ? formatAgeShort(chip.ageMs) : null;
  const waits = hiddenBy(chip.windows);
  const lines = [chip.name, ...chip.windows.map((r) => {
    const on = waits.get(r);
    return on ? `${windowLabel(r.window)}: hidden until ${WAITS_ON[on.window] ?? windowLabel(on.window)} resets` : windowLine(r, chip, nowMs);
  })];
  lines.push(age === null ? "read at an unknown time" : age === "now" ? "read just now" : `read ${age} ago`);
  if (chip.harness === "agy" && chip.stale) lines.push("Antigravity reports its usage only while it runs");
  if (chip.unknown) lines.push("Room unknown: too old to say; fleet accounts reads it again");
  if (chip.route) lines.push(`Route: the fleet's next pick (${windowLabel(chip.route.window)})`);
  return lines;
}

/**
 * What tells accounts under one name apart (every personal Claude account is "Personal"): " 1", " 2" after it, by id, so
 * an account has the same number on the meter, in the + list and in Settings. `names` is a map from id to name; one
 * whose name is its own is not in the answer. A number that would make another's own name is passed over.
 */
export function numbersOf(names) {
  const alike = new Map();
  for (const id of [...names.keys()].sort()) alike.set(names.get(id), [...(alike.get(names.get(id)) ?? []), id]);
  const numbers = new Map();
  for (const [name, same] of alike) {
    let n = 0;
    if (same.length > 1)
      for (const id of same) {
        do n++;
        while (alike.has(`${name} ${n}`));
        numbers.set(id, ` ${n}`);
      }
  }
  return numbers;
}

/**
 * One chip per account, in route order (agy, Copilot, API credit, Claude),
 * then by name so chips never trade places between readings. `rows` is
 * toRows' output; `placeholders` adds a labelled chip for each engine in it
 * that has no reading yet.
 */
export function toChips(rows, nowMs = Date.now(), placeholders = ["copilot"]) {
  const byAccount = new Map();
  for (const row of Array.isArray(rows) ? rows : []) {
    if (!byAccount.has(row.account)) byAccount.set(row.account, []);
    byAccount.get(row.account).push(row);
  }

  const numbers = numbersOf(new Map([...byAccount].map(([id, [r]]) => [id, chipName(r.harness ?? "claude", r.accountLabel)])));

  const chips = [];
  for (const [account, windows] of byAccount) {
    const first = windows[0];
    const number = numbers.get(account) ?? "";
    const harness = first.harness ?? "claude";
    const { lead, out, hidden } = leadOf(windows);
    // The chip's number is its lead's, so its age is the lead's own reading.
    const ageMs = rowAge(lead, nowMs);
    const chip = {
      key: account,
      account,
      id: account,
      harness,
      label: `${String(first.accountLabel ?? "").trim()}${number}`.trim(),
      name: `${chipName(harness, first.accountLabel)}${number}`,
      mark: markOf(harness, first.accountLabel),
      numbered: number !== "",
      windows,
      lead,
      out,
      hidden,
      // The pips: the lead first, then the other windows still shown.
      pips: [lead, ...windows.filter((r) => r !== lead && !hidden.includes(r))],
      // A polled engine's stale reading is no number (#849): "?" until it is read again.
      unknown: !out && unknownRoom(lead, nowMs),
      value: out ? "out" : unknownRoom(lead, nowMs) ? "?" : `${Math.floor(lead.pct ?? 0)}%`,
      when: cellWhen(lead, nowMs),
      // While it is out: when it is back, as the resting group says it.
      back: out ? (clockAt(lead.resetsAt, nowMs, { brief: true }) ?? "no reset time") : null,
      route: windows.find((r) => r.isBestRoute) ?? null,
      ageMs,
      stale: Number.isFinite(ageMs) ? ageMs > STALE_AFTER_MS : true,
      observedAt: first.observedAt,
      placeholder: false,
    };
    // The linear row names the age once stale; stacked from AGE_TEXT_AFTER_MS.
    const named = Number.isFinite(ageMs) ? ageText(ageMs, harness) : "age unknown";
    chip.age = chip.stale ? named : null;
    chip.ageText = named;
    chip.detail = detailLines(chip, nowMs);
    chip.spoken = chip.detail.join(". ");
    chips.push(chip);
  }

  for (const harness of placeholders) {
    if (chips.some((c) => c.harness === harness)) continue;
    const name = chipName(harness, null);
    chips.push({
      // The account its first reading will name (fleet accounts), so one hidden before it stays hidden.
      key: `${harness}:placeholder`, account: null, id: `${harness}-primary`, harness, label: "", name, mark: markOf(harness, null),
      windows: [], pips: [], hidden: [], lead: null, out: false, back: null, value: "–", when: "no reading yet",
      route: null, ageMs: Number.NaN, stale: false, unknown: false, age: null, ageText: null, observedAt: Number.NaN, placeholder: true,
      detail: [name, "No reading yet"], spoken: `${name}: no reading yet`,
    });
  }

  // Route order by the chip's first lane; a placeholder ranks by its engine's.
  const rank = (c) => Math.min(...(c.windows.length ? c.windows : [{ harness: c.harness }]).map(laneRank));
  return chips.sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name) || String(a.key).localeCompare(String(b.key)));
}

const WHO_MAX = 18; // characters: an organisation's name is free text, and the window is as wide as the meter

/** `name` with its middle left out past WHO_MAX. */
const cutName = (name) => {
  const at = [...name];
  return at.length > WHO_MAX ? `${at.slice(0, 9).join("").trimEnd()}…${at.slice(-8).join("").trimStart()}` : name;
};

/** `names` ([id, name] each) cut to fit with no two the same: Map id -> name. */
function cutApart(names) {
  const met = (cut) => {
    const by = new Map();
    for (const [id, name] of cut) by.set(name, [...(by.get(name) ?? []), id]);
    return [...by.values()].filter((ids) => ids.length > 1);
  };
  const cut = new Map(names.map(([id, name]) => [id, cutName(name)]));
  // Cut to the same: they differ in the middle, so the words they all start with go instead.
  for (const ids of met(cut)) {
    const words = ids.map((id) => names.find(([i]) => i === id)[1].split(/\s+/));
    let same = 0;
    while (words.every((w) => same < w.length - 1 && w[same] === words[0][same])) same++;
    ids.forEach((id, i) => cut.set(id, cutName(words[i].slice(same).join(" "))));
  }
  // Still the same: numbered by id, so neither number moves as the readings do, past a number another name has.
  const taken = new Set(cut.values());
  for (const ids of met(cut)) {
    let n = 0;
    for (const id of ids.sort()) {
      const name = cut.get(id);
      do n++;
      while (taken.has(`${name} ${n}`));
      cut.set(id, `${name} ${n}`);
    }
  }
  return cut;
}

/**
 * The chips the meter shows: `chips` less the accounts whose id is in
 * `hidden`, in the same order but for the accounts that are out, which rest
 * last (gauge.js restingLast), marked `resting`. The route was worked out before, on every
 * account, so hiding one never moves it to another chip. Two Claude chips
 * side by side each wear the Claude mark and a name (`who`): the
 * organisation's first word, or its whole name when two start alike or it has
 * a number. The names are worked out on every Claude chip too, so none changes
 * as another is hidden. A long one is cut; the chip's hover has it whole. A
 * resting chip wears its own mark, and a name only when two of them share one.
 */
export function shownChips(chips, hidden = []) {
  const off = new Set(hidden);
  const { open, resting } = restingLast(chips.filter((c) => !off.has(c.id)), (c) => c.windows);
  const who = claudeNames(chips, [...open, ...resting.map((r) => r.item)]);
  const named = open.map((c) => (who.has(c.id) ? { ...c, mark: { icon: HARNESS_ICON.claude }, who: who.get(c.id) } : c));
  const markKey = (c) => c.mark.mono ?? `icon:${c.mark.icon}`;
  const alike = resting.map((r) => r.item).filter((c, _, all) => all.some((o) => o !== c && markKey(o) === markKey(c)));
  const others = cutApart(alike.filter((c) => !who.has(c.id)).map((c) => [c.id, c.label || c.name]));
  return [...named, ...resting.map(({ item: c, next }) => ({ ...c, resting: true, next, ...(alike.includes(c) && { who: who.get(c.id) ?? others.get(c.id) }) }))];
}

/** The short name of each Claude account, by id, while two or more of `chips` are among `shown`; else none. */
function claudeNames(chips, shown) {
  if (shown.filter((c) => c.harness === "claude").length < 2) return new Map();
  const claude = chips.filter((c) => c.harness === "claude");
  const first = (c) => c.label.split(/[\s\-_·/.]+/).find(Boolean) ?? "Claude";
  const firsts = claude.map(first);
  return cutApart(claude.map((c, i) => [c.id, (c.numbered || firsts.indexOf(firsts[i]) !== firsts.lastIndexOf(firsts[i])) && c.label ? c.label : firsts[i]]));
}

/**
 * The chip the tray icon and the window title mirror: the account read most
 * recently, the one in use now (as toRows' first row was before chips).
 */
export function primaryChip(chips) {
  const live = chips.filter((c) => !c.placeholder && Number.isFinite(c.observedAt));
  return live.reduce((a, b) => (b.observedAt > a.observedAt ? b : a), live[0] ?? null);
}

/**
 * Which chip a session's portrait docks beside: its account's, else the
 * first chip of its engine (agy and Copilot sessions name no account), else
 * none, and it sits after the last chip.
 */
export function dockKey(session, chips) {
  const id = session?.account?.id;
  if (id) {
    const own = chips.find((c) => c.account === id);
    if (own) return own.key;
  }
  const engine = String(session?.engine ?? "").trim().toLowerCase();
  if (engine && engine !== "claude") {
    const same = chips.find((c) => c.harness === engine);
    if (same) return same.key;
  }
  return null;
}
