// What the fleet strip and wall show for each session, kept free of the DOM
// so it can be unit tested. Sessions arrive from the reader already ordered.

import { MARKER_PX, mix, mixOklab, readableOn } from "./contrast.js";
import { deepened } from "./palette.js";
import { medallion } from "./medallion.js";
import { ORCHESTRATOR_FACES, castAccent, castCharacter, castFiles, voiceName } from "./cast.js";
import { ledgerLine } from "./ledger.js";

export { voiceName };
import { speakingNow } from "./speaking.js";
import { listWords, sessionActions, terminalKnown } from "./end.js";
import { wrapupLine, sessionRoute } from "./wrapup.js";

// Each status's badge: shape, symbol and tone carry it together with the
// label, so no one of them is needed alone.
export const STATUS = {
  needs_you: { label: "needs you", shape: "diamond", symbol: "!", tone: "needs" },
  error: { label: "error", shape: "square", symbol: "\u00d7", tone: "error" },
  working: { label: "working", shape: "circle", symbol: "\u2026", tone: "working" },
  done: { label: "done", shape: "circle", symbol: "\u2713", tone: "done" },
  new: { label: "not started", shape: "ring", symbol: "\u25cb", tone: "quiet" },
  silent: { label: "silent", shape: "ring", symbol: "?", tone: "quiet" },
  ended: { label: "ended", shape: "ring", symbol: "\u2013", tone: "quiet" },
};
const UNKNOWN = { label: "unknown", shape: "ring", symbol: "?", tone: "quiet" };
// A working session with no hook activity for a while (an interrupt runs no
// Stop hook), or one waiting on AJ with no word for half an hour: same badge, "?" symbol.
const QUIET = {
  working: { ...STATUS.working, label: "working?", symbol: "?" },
  needs_you: { ...STATUS.needs_you, label: "needs you?", symbol: "?" },
};
export const statusOf = (status, quiet = false) => (quiet && QUIET[status]) || STATUS[status] || UNKNOWN;
const isQuiet = (s) => s.status in QUIET && s.quiet_since != null;

// A card says when it last changed once that is older than this.
export const SHOW_UPDATED_AFTER_MS = 5 * 60 * 1000;

// NaN for a missing or unusable time, which the age formatters print as "unknown".
const ageMs = (atSec, nowMs) =>
  typeof atSec === "number" && Number.isFinite(atSec) ? nowMs - atSec * 1000 : NaN;

/** "2m", "1h", "3d"; "<1m" under a minute; "unknown" without a time. A time ahead of the clock is now. */
export function shortAge(ms) {
  if (!Number.isFinite(ms)) return "unknown";
  const mins = Math.floor(Math.max(0, ms) / 60000);
  if (mins < 1) return "<1m";
  if (mins < 60) return `${mins}m`;
  const h = Math.floor(mins / 60);
  if (h < 24) return `${h}h`;
  return `${Math.floor(h / 24)}d`;
}

/** The same age in words, for accessible names: "2 minutes". */
export function longAge(ms) {
  if (!Number.isFinite(ms)) return "unknown";
  const mins = Math.floor(Math.max(0, ms) / 60000);
  const unit = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
  if (mins < 1) return "under a minute";
  if (mins < 60) return unit(mins, "minute");
  const h = Math.floor(mins / 60);
  if (h < 24) return unit(h, "hour");
  return unit(Math.floor(h / 24), "day");
}

// A turn that ended with background work out: the prompt is free while it runs.
const PROMPT_FREE = "prompt free";
const reasonText = (s) => (s.status === "working" && s.reason === "background" ? PROMPT_FREE : s.reason);

/** Label, reason and age. A silent session says how long since any word, a quiet needs-you one keeps its reason too, and a quiet working one says how long since any activity. */
export function statusParts(s, nowMs, age = shortAge) {
  const a = age(ageMs(s.status_at, nowMs));
  if (s.status === "silent") return [statusOf(s.status).label, `no word for ${a}`];
  if (isQuiet(s)) {
    const since = age(ageMs(s.quiet_since, nowMs));
    if (s.status === "working") return [statusOf(s.status, true).label, `no activity for ${since}`];
    return [statusOf(s.status, true).label, s.reason, `no word for ${since}`].filter(Boolean);
  }
  return [statusOf(s.status).label, reasonText(s), a].filter(Boolean);
}

/** A GitHub repo page as the hook writes one, or null: the walls link only these. */
export const githubPage = (url) =>
  typeof url === "string" && /^https:\/\/github\.com\/[\w.-]{1,100}\/[\w.-]{1,100}$/.test(url) && !/\/\.{1,2}(\/|$)/.test(url) ? url : null;

/** The page of BRANCH in the repo at GITHUB, its slashes kept as GitHub's tree paths have them. */
export const branchPage = (github, branch) =>
  github && branch ? `${github}/tree/${branch.split("/").map(encodeURIComponent).join("/")}` : null;

const basename = (path) => (typeof path === "string" ? path.replace(/\/+$/, "").split("/").pop() : "");

/** A folder the app will open (folder.rs `plain_dir`): absolute, no empty, "." or ".." part, no control character. */
export function plainDir(dir) {
  return (
    typeof dir === "string" &&
    dir.length > 1 &&
    dir.length <= 1024 &&
    dir.startsWith("/") &&
    !/[\u0000-\u001f\u007f-\u009f]/.test(dir) &&
    dir
      .slice(1)
      .split("/")
      .every((part) => part !== "" && part !== "." && part !== "..")
  );
}

/**
 * Who a session is, never its state: the character the theme (`cast`) casts for
 * the face its record names (`face`, docs/faces.md), whose voice keryx speaks
 * in. A session with no face, or one this theme cannot draw, is a medallion:
 * the initial of its name, else of its folder, in a metal its id picks.
 */
export function identity(s, cast) {
  const character = castCharacter(s.face, cast);
  const base = character && castFiles(character, cast);
  if (base) {
    const accent = castAccent(character);
    const head = character.head;
    const placed = Array.isArray(head) && head.length === 3 && head.every((v) => typeof v === "number" && v > 0 && v < 1);
    const loop = placed ? idleLoop(base, character.idle) : null; // the figure stands in for it in compact density
    return {
      name: character.name,
      voice: voiceName(s.face),
      face: `${base}-96.webp`,
      face2x: `${base}-192.webp`,
      full: `${base}-full.webp`,
      accent,
      epithet: typeof character.epithet === "string" ? character.epithet : null,
      figure: placed ? { src: `${base}-figure.webp`, head, stand: standOf(base, character.stand, loop) } : null,
      loop,
      motif: typeof character.motif === "string" ? character.motif : (ORCHESTRATOR_FACES.includes(s.face) ? "burst" : "fade"),
    };
  }
  const name = s.name || basename(s.launch_dir) || s.session_id.slice(0, 8);
  const face = medallion(name, s.session_id);
  return { name, voice: null, face, face2x: face, full: null, accent: null, epithet: null, figure: null, loop: null, motif: "burst" };
}

/**
 * A character's whole figure on a full card, from its theme entry's
 * `stand`: [aspect (width / height), head x, head y], the head as fractions of
 * the frame. The files sit beside its face files: "-stand.webp" at twice the
 * card's column and "-stand-1x.webp" at it; a character with an idle loop
 * stands as the loop's first frame, the same framing. Null without a
 * well-formed `stand`.
 */
export function standOf(base, stand, loop = null) {
  const ok =
    Array.isArray(stand) &&
    stand.length === 3 &&
    stand.every((v) => typeof v === "number" && Number.isFinite(v)) &&
    stand[0] >= 0.25 &&
    stand[0] <= 4 &&
    stand.slice(1).every((v) => v > 0 && v < 1);
  if (!ok) return null;
  const [aspect, ...head] = stand;
  return loop
    ? { src: loop.poster, src1x: loop.poster, aspect, head }
    : { src: `${base}-stand.webp`, src1x: `${base}-stand-1x.webp`, aspect, head };
}

/**
 * A character's idle loop, from its theme entry's `idle` ([x, y], each a
 * fraction: a well-formed one marks the loop). The files sit beside its face
 * files: "-idle.webm" (VP9 with alpha: the character cut out whole, at its
 * `stand` framing) at twice the card's column, "-idle-1x.webm" for a 1x display,
 * "-idle.mp4" (HEVC with alpha, twice the column, for Safari, which draws no VP9 alpha),
 * and "-idle.webp", the loop's first frame; and the whole figure that opens from
 * it, "-idle-full.webm" (VP9) with "-idle-full.mp4" (H.264, for Safari) and
 * "-idle-full.webp", its first frame. Null without a well-formed `idle`.
 */
export function idleLoop(base, idle) {
  const placed = Array.isArray(idle) && idle.length === 2 && idle.every((v) => typeof v === "number" && v > 0 && v < 1);
  return placed
    ? {
        webm: `${base}-idle.webm`,
        webm1x: `${base}-idle-1x.webm`,
        hevc: `${base}-idle.mp4`,
        poster: `${base}-idle.webp`,
        full: { webm: `${base}-idle-full.webm`, mp4: `${base}-idle-full.mp4`, poster: `${base}-idle-full.webp` },
      }
    : null;
}

/**
 * The Ledger's character per session: each card on the wall, then each session
 * gone from it by the face today's file keeps (`day.faces`). `character` is
 * false for a medallion.
 */
export function drawerCharacters(sessions, cast, day) {
  const map = new Map();
  const add = (s) => {
    const who = identity(s, cast);
    map.set(s.session_id, { name: who.name, accent: who.accent, character: Boolean(who.full) });
  };
  for (const s of sessions) add(s);
  for (const [sid, face] of Object.entries(day?.faces ?? {})) {
    if (!map.has(sid) && castFiles(castCharacter(face, cast), cast)) add({ session_id: sid, face });
  }
  return map;
}

/**
 * The session that holds the orchestrator's role: of the live ones flagged with it, the newest
 * started. During a handover the old holder and the new one (or a warm backup) both carry the
 * flag (view.rs `one_orchestrator_a_face`), and the Timeline's row picks its holder the same way
 * (orch.js). A tie goes to the larger id, as in view.rs. Null when none runs.
 */
export function roleHolder(sessions) {
  let best = null;
  for (const s of sessions) {
    if (s.orchestrator !== true || s.status === "ended") continue;
    const newer = best && ((s.started_at ?? 0) - (best.started_at ?? 0) || (s.session_id > best.session_id ? 1 : -1));
    if (!best || newer > 0) best = s;
  }
  return best;
}

/** "Hermes, 2 agents and 1 shell running in background, working, prompt free, 2 minutes" */
export function accessibleName(s, cast, nowMs) {
  const crew = crewWords(crewOf(s), " and ");
  return [identity(s, cast).name, crew && `${crew} running in background`, ...statusParts(s, nowMs, longAge)]
    .filter(Boolean)
    .join(", ");
}

/** Each session's status by id (a quiet session keyed "working?" or "needs_you?"), to compare the next snapshot against. */
export const statuses = (sessions) =>
  new Map(sessions.map((s) => [s.session_id, isQuiet(s) ? `${s.status}?` : s.status]));

/** Sessions that started needing AJ since `before`; none on the first look. */
export function startedNeeding(before, sessions) {
  if (!before) return new Set();
  return new Set(
    sessions
      .filter((s) => s.status === "needs_you" && !String(before.get(s.session_id)).startsWith("needs_you"))
      .map((s) => s.session_id),
  );
}

/** True when `after` is not the same ids in the same order as `before`. */
export const orderChanged = (before, after) =>
  before.length !== after.length || before.some((id, i) => id !== after[i]);

/** Slide only a snapshot that reorders cards already on the wall; never the first paint or a tick. */
export const shouldSlide = (was, next, snapshot) => Boolean(snapshot) && was.length > 0 && orderChanged(was, next);

/** The pinned card's view-transition name: one for whoever holds the role, so a handover crossfades in place. */
export const PINNED_TRANSITION = "card-orchestrator";

/** The card's view-transition name, or "" unless the id is uuid-shaped. */
export const transitionName = (id) => (/^[0-9a-f-]{36}$/i.test(id) ? `card-${id}` : "");

/** A status as the live region says it: its label and, unless silent, its reason. */
const statusWords = (s) => [statusOf(s.status).label, s.status === "silent" ? null : reasonText(s)];

/** What the wall's live region says about changes since `before`; nothing on the first look. */
export function announcements(before, sessions, cast, nowMs = Date.now()) {
  if (!before) return [];
  const key = statuses(sessions);
  return sessions
    .filter((s) => before.get(s.session_id) !== key.get(s.session_id))
    .map((s) => (isQuiet(s) ? accessibleName(s, cast, nowMs) : [identity(s, cast).name, ...statusWords(s)].filter(Boolean).join(", ")));
}

/** How many session ids a page remembers as already arrived; past it, the longest unseen go first. */
export const ARRIVALS_KEPT = 500;
/**
 * A session's first appearance is an event, once per session and never
 * on a reload: the first snapshot a page takes only seeds `seen` (null until
 * then). Returns the ids new since, in snapshot order, and the set to keep.
 * An ended or quiet session is remembered but never arrives: a focus request
 * that brings sixteen ended cards back is not sixteen arrivals.
 */
export function arrivals(seen, sessions, keep = ARRIVALS_KEPT) {
  const ids = sessions.map((s) => s.session_id);
  if (!seen) return { seen: new Set(ids.slice(-keep)), arrived: [] };
  const arrived = [];
  for (const s of sessions) {
    // Re-added, so an id still on the wall stays the newest and is never the one let go.
    const known = seen.delete(s.session_id);
    seen.add(s.session_id);
    if (!known && s.status !== "ended" && !isQuiet(s)) arrived.push(s.session_id);
  }
  for (const id of seen) {
    if (seen.size <= keep) break;
    seen.delete(id);
  }
  return { seen, arrived };
}

/**
 * What the live region says when a session arrives: "Hephaestus has arrived,
 * Master of the Forge". One that arrives in any state but working or not
 * started says that state too, as a status change would: "…, needs you,
 * approve Bash(rm -rf build)".
 */
export function arrivalLine(s, cast) {
  const who = identity(s, cast);
  const usual = !s.status || s.status === "working" || s.status === "new";
  return [`${who.name} has arrived`, who.epithet, ...(usual ? [] : statusWords(s))].filter(Boolean).join(", ");
}

/** The compact card's "+2" for the repos a session or its subagents touched besides its own, named in full for hover and its accessible name; null with none. */
export function alsoChip(repos, helpers = []) {
  if (!repos.length && !helpers.length) return null;
  const parts = [repos.length && `Also in ${listWords(repos)}`, helpers.length && `Helpers in ${listWords(helpers)}`].filter(Boolean);
  return { text: `+${repos.length + helpers.length}`, label: parts.join(". ") };
}

/**
 * The compact card's pill time, which takes in "updated Nm ago" since that card
 * has no line for it: the status age alone, or "30m · 7m ago" when the newest
 * field is newer than the status and over five minutes old. An ended card's
 * pill already says how long; a quiet one's says "12m quiet", short for the
 * full card's "no activity for 12m".
 */
export function pillWhen(s, nowMs) {
  if (isQuiet(s)) return `${shortAge(ageMs(s.quiet_since, nowMs))} quiet`; // the full card's "no activity for 12m"
  if (s.status === "silent") return shortAge(ageMs(s.status_at, nowMs)); // "silent 2h": the full card's "no word for 2h"
  const age = statusParts(s, nowMs).at(-1);
  if (s.status === "ended" || !updatedText(s, nowMs)) return age;
  const since = shortAge(ageMs(s.updated_at, nowMs));
  return since === "unknown" || since === age ? age : `${age} \u00b7 ${since} ago`;
}

/** "updated 7m ago" once the newest field is over five minutes old. */
export function updatedText(s, nowMs) {
  const age = ageMs(s.updated_at, nowMs);
  if (Number.isNaN(age)) return "updated unknown";
  return age > SHOW_UPDATED_AFTER_MS ? `updated ${shortAge(age)} ago` : null;
}

const SHAPES = {
  diamond: '<path class="shape" d="M8 1.2 14.8 8 8 14.8 1.2 8Z"/>',
  square: '<rect class="shape" x="2" y="2" width="12" height="12" rx="1.5"/>',
  circle: '<circle class="shape" cx="8" cy="8" r="6.6"/>',
  ring: '<circle class="shape" cx="8" cy="8" r="6"/>',
};

/** The badge for a status, as SVG markup; its words are in the owner's accessible name. */
export function badgeSvg(status, quiet = false) {
  const st = statusOf(status, quiet);
  return `<svg class="badge tone-${st.tone} shape-${st.shape}" viewBox="0 0 16 16" aria-hidden="true">`
    + `${SHAPES[st.shape]}<text class="ink" x="8" y="8.5" font-size="10">${st.symbol}</text></svg>`;
}

/**
 * The strip's portraits, in the reader's order. `before` comes from `statuses`
 * of the last render; `speaking` is the snapshot's line, whose session's
 * portrait is marked while it plays.
 */
export function stripItems(sessions, cast, nowMs, before, speaking = null) {
  const pulse = startedNeeding(before, sessions);
  const speaker = speakingNow(speaking, nowMs) ? speaking.session_id : null;
  return sessions.map((s) => {
    const who = identity(s, cast);
    const talking = s.session_id === speaker;
    return {
      id: s.session_id,
      status: s.status,
      quiet: isQuiet(s),
      badge: badgeSvg(s.status, isQuiet(s)),
      label: accessibleName(s, cast, nowMs) + (talking ? ", speaking" : ""),
      face: who.face,
      face2x: who.face2x,
      pulse: pulse.has(s.session_id),
      speaking: talking,
      // Where the portrait docks on the gauge strip (chips.js dockKey).
      account: s.account ?? null,
      engine: s.engine ?? null,
    };
  });
}

/** Whether the card can jump to the session's terminal, and why not: by its name, or by its tmux pane and Claude process. */
function jumpable(s, native) {
  if (s.status === "ended") return { enabled: false, why: "session ended" };
  if (!terminalKnown(s, native)) return { enabled: false, why: s.name ? "no terminal is known for it" : "no session name yet" };
  return { enabled: true, why: null };
}

/** The Open terminal button's resting and hover backgrounds (wall.css --button-bg, --button-hover); a style test keeps them equal. */
export const BUTTON_BGS = ["#272523", "#312f2d"];
/** The light scheme's card, wall and button surfaces (wall.css, data-scheme="light"); a style test keeps them equal. */
export const LIGHT_SURFACES = ["#f9f6f3", "#f1eeeb", "#eae7e4", "#ebe8e5", "#dedbd8"];
/**
 * The comfortable card's header band (wall.css): its plate, its light (a glow
 * and rays, each at most this strong), the mask that lets only `underText` of
 * it past the figure to the text, the needs-you amber that replaces a
 * character's light, and a quiet card's dim light. A style test keeps these
 * equal to the stylesheet's.
 */
export const BAND = { plate: "#171513", glow: 0.62, rays: 0.16, underText: 0.15, needs: "#e69f00", dimWith: "#43413f", dimShare: 0.3 };
const LIGHT_AT_TEXT = (1 - (1 - BAND.glow) * (1 - BAND.rays)) * BAND.underText;

/** The brightest the band gets under its text, in each light a character's card can wear: its own, needs-you, quiet. */
export const bandGrounds = (accent, { plate, dimWith } = BAND) =>
  [accent, BAND.needs, mixOklab(dimWith, accent, BAND.dimShare)].map((light) => mix(plate, light, LIGHT_AT_TEXT));

// An accent's epithet ink depends on the accent alone, so each is worked out once. It is
// measured on the default palette's band, a little over 4.5:1, so it holds that on every other's.
const INK_AT = 4.6;
const inks = new Map();
const accentInk = (accent) => {
  if (!inks.has(accent)) inks.set(accent, readableOn(accent, bandGrounds(accent), INK_AT));
  return inks.get(accent);
};
// On the light scheme the same character keeps its hue and its strength: only its lightness falls, just until
// its edge, chips and marker hold 3:1 on Paper, with the margin the tinted light grounds need.
const EDGE_AT = 3.1;
const lightEdges = new Map();
export const accentLight = (accent) => {
  if (!lightEdges.has(accent)) lightEdges.set(accent, deepened(accent, LIGHT_SURFACES, EDGE_AT));
  return lightEdges.get(accent);
};

/** An accent as CSS draws it in either scheme: as it is, and on a light page deepened. */
export const bothTones = (accent) => `light-dark(${accentLight(accent)}, ${accent})`;

/** An accent's epithet on a light band: words, so deepened to 4.5:1 with room for the light behind them. */
const lightInks = new Map();
const accentInkLight = (accent) => {
  if (!lightInks.has(accent)) lightInks.set(accent, deepened(accent, LIGHT_SURFACES, 4.8));
  return lightInks.get(accent);
};

/**
 * How the Open terminal button is styled. "off" (disabled): quiet, nothing else.
 * "needs": the only filled button, on a needs_you card (quiet or not), no marker.
 * "accent": neutral with a left marker in the character's colour. "plain": neutral, no marker.
 */
function jumpStyle(jump, s, accent) {
  const kind = !jump.enabled ? "off" : s.status === "needs_you" ? "needs" : accent ? "accent" : "plain";
  return { jumpKind: kind, jumpMark: kind === "accent" ? { color: accent, width: MARKER_PX } : null };
}

/** A session's background crew: its subagents, background shells and other background tasks still running, as the reader counts them. */
export function crewOf(s) {
  const n = (v) => (Number.isInteger(v) && v > 0 ? v : 0);
  return { agents: n(s.background?.agents), shells: n(s.background?.shells), tasks: n(s.background?.tasks) };
}
const crewSize = ({ agents = 0, shells = 0, tasks = 0 }) => agents + shells + tasks;

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const crewWords = ({ agents, shells, tasks = 0 }, join) =>
  [agents && plural(agents, "agent"), shells && plural(shells, "shell"), tasks && plural(tasks, "task")]
    .filter(Boolean)
    .join(join);

/** "2 agents, 1 shell, 1 task"; null with none out. */
export const crewText = (crew) => crewWords(crew, ", ") || null;

// The ring: one solid arc per piece of background work, from 12 o'clock
// clockwise, agents first. An agent's arc is thick and a shell's thin, in the
// same colour, so the kind rests on width alone. Widths and the gap between
// arcs are set in screen pixels for each density's portrait and drawn in the
// portrait's 80-unit viewBox, so a gap is the same length on the page at
// either size. The thick arc's outer edge is the portrait's edge.
const ringFor = (facePx, agentPx, shellPx, gapPx) => {
  const unit = 80 / facePx;
  const agent = agentPx * unit;
  const r = 40 - agent / 2;
  return { cx: 40, cy: 40, r, agent, shell: shellPx * unit, gapDeg: ((gapPx * unit) / r) * (180 / Math.PI), gapPx };
};
export const RINGS = {
  comfortable: ringFor(80, 7, 3, 14),
  compact: ringFor(64, 5.5, 2.5, 11),
};
// Five at most: a glance counts about four without counting, and more arcs
// stop reading apart; "+N" says the rest, and the crew line the exact counts.
export const RING_MAX = 5;

const round2 = (v) => Number(v.toFixed(2));
const point = (g, deg) => {
  const rad = (deg * Math.PI) / 180;
  return `${round2(g.cx + g.r * Math.cos(rad))} ${round2(g.cy + g.r * Math.sin(rad))}`;
};
const arc = (g, from, to) =>
  `M ${point(g, from)} A ${round2(g.r)} ${round2(g.r)} 0 ${to - from > 180 ? 1 : 0} 1 ${point(g, to)}`;

/**
 * What the crew shows: a mark per piece of work, agents first, at most
 * RING_MAX, and how many more are out. Other tasks show as shells (thin); the
 * crew line names them. Past RING_MAX the thin kind keeps one mark, so it is
 * never hidden. The ring lays these around a portrait; a figure's plinth
 * lays them in a row.
 */
export function crewMarks(crew) {
  const thin = (crew.shells ?? 0) + (crew.tasks ?? 0);
  const shells = thin && Math.min(thin, Math.max(1, RING_MAX - crew.agents));
  const agents = Math.min(crew.agents, RING_MAX - shells);
  const kinds = [...Array(agents).fill("agent"), ...Array(shells).fill("shell")];
  return { kinds, more: crewSize(crew) - kinds.length };
}

/**
 * The ring's arcs for one density's geometry, each {kind, d, width}, and how
 * many more are out than drawn: `crewMarks` laid around the portrait.
 */
export function crewRing(crew, g = RINGS.comfortable, marks = crewMarks(crew)) {
  const { kinds, more } = marks;
  const step = 360 / Math.max(kinds.length, 1);
  // Every count keeps its gaps, a lone item too, so an arc never reads as a closed ring.
  const segments = kinds.map((kind, i) => {
    const from = -90 + i * step + g.gapDeg / 2;
    return { kind, d: arc(g, from, from + step - g.gapDeg), width: round2(g[kind]) };
  });
  return { segments, more };
}

/** The ring in each density. */
export const crewRings = (crew, marks = crewMarks(crew)) =>
  Object.fromEntries(Object.entries(RINGS).map(([density, g]) => [density, crewRing(crew, g, marks)]));


/**
 * The needs-you line as [lead, keep]: `keep` is the end a card holds in view
 * when the line is cut short, the tool a permission asks for. An MCP tool
 * keeps its own name past the server prefix ("mcp__server__tool" keeps
 * "tool"); the cut falls in the lead, so the line is cut in the middle.
 */
export function askParts(reason) {
  if (reason === "question") return ["Waiting for your answer", ""];
  if (reason === "approve plan") return ["Waiting for you to approve the plan", ""];
  if (!reason) return ["Waiting for you", ""];
  if (!reason.startsWith("approve ")) return [`Waiting for you to ${reason}`, ""];
  const tool = reason.slice("approve ".length);
  const cut = tool.lastIndexOf("__");
  const keep = cut > 0 && cut + 2 < tool.length ? tool.slice(cut + 2) : tool;
  return [`Waiting for you to approve ${tool.slice(0, tool.length - keep.length)}`, keep];
}

/** The needs-you line: what the session waits for. */
export const askText = (reason) => askParts(reason).join("");

const DIM = new Set(["new", "silent", "ended"]);
// A pill that names its reason: "ended · gone", "error · rate limit".
const PILL_REASON = new Set(["ended", "error"]);

/** Counts for the summary bar. */
export function tally(sessions) {
  const t = { needs: 0, working: 0, done: 0, error: 0, idle: 0 };
  for (const s of sessions) {
    if (s.status === "needs_you") t.needs++;
    else if (s.status === "working") t.working++;
    else if (s.status === "done") t.done++;
    else if (s.status === "error") t.error++;
    else t.idle++;
  }
  return t;
}

/** The most of a message a card shows. The hook keeps one character more (PROMPT_CHARS in klepsydra-fleet.sh): where that one is, the message goes on. */
export const KEPT_CHARS = 600;
/** A word longer than this, such as an address, is cut inside: a card that left it out would hide most of what it holds. */
const LONG_WORD = 40;
const graphemes = new Intl.Segmenter(undefined, { granularity: "grapheme" });

/** Whether the message in `said`, as a snapshot has it, goes on past its text. The reader says so (`cut`) of one that an older hook cut shorter. */
const goesOn = (said) => said?.cut === true || (said?.text?.length > KEPT_CHARS && [...said.text].length > KEPT_CHARS);

/**
 * `text`, which the hook cut, up to the end of its last whole word. Its last sign only says that more follows, and may itself be
 * half of one (an emoji is several characters), so it goes first; the space after a word stays, for plainText to read a mark by.
 */
export function wholeWords(text) {
  const end = graphemes.segment(text).containing(text.length - 1)?.index ?? 0;
  const kept = text.slice(0, end);
  return /^\s/.test(text.slice(end)) ? kept : kept.replace(new RegExp(`(?<=\\s)\\S{1,${LONG_WORD}}$`, "u"), "");
}

/** What a card shows of a message: its words, and "\u2026" after them where it goes on. */
function preview(said) {
  if (!goesOn(said)) return plainText(said?.text ?? null);
  return `${plainText(wholeWords(said.text), true).replace(/[\s\u2026]+$/, "")}\u2026`;
}

/** Whether `line` is the row under a table's headings, all dashes (GFM), `cut` when the text may end inside it. */
function isRule(line, cut) {
  const cells = line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
  if (cut && /^:?$/.test(cells.at(-1))) cells.pop();
  return cells.every((c) => /^:?-+:?$/.test(c));
}

/** The words of a table's row, its first cell naming the rest: "main: 9 failed, 3 passed". */
function rowText(line) {
  const cells = line.trim().replace(/^\|/, "").split(/(?<!\\)\|/).map((c) => c.replace(/\\\|/g, "|").trim());
  const said = cells.slice(1).filter(Boolean).join(", ");
  return cells[0] && said ? `${cells[0]}: ${said}` : cells[0] || said;
}

// Markdown to clean one-line text for a preview. The wall sets it with
// textContent, so this only removes markers; it never produces markup.
// Emphasis needs a word boundary outside (snake_case, a*b, 2 * 3 stay); a
// double marker is stripped even with a space inside, as `** x**` is still noise
// in a preview. A "- " after "label: " is a list item the agent's reply had
// flattened onto one line, so it goes too; a spaced dash elsewhere is prose.
// A table keeps its words, "; " between its rows. A text that is `cut` may have lost
// a marker's other half: an opening `**` left alone goes as well, and a link's `[` or half its address.
export function plainText(md, cut = false) {
  if (md == null) return md;
  const codes = [];
  const hold = (t) => `\u0000${codes.push(t) - 1}\u0000`;
  let fenced = false;
  const lines = [];
  let table = null; // the rows of the table being read
  let blank = false; // whether the last line was
  const endTable = (more) => {
    if (!table) return;
    const words = table.filter(Boolean).join("; ");
    lines.push(more && words && !/[.!?:;][*_`]*$/.test(words) ? `${words}.` : words);
    table = null;
  };
  const all = String(md).split(/\r?\n/);
  for (const [i, raw] of all.entries()) {
    if (!fenced && raw.includes("|") && !/^\s*(```|~~~)/.test(raw)) {
      if (table && !blank) { table.push(rowText(raw)); continue; }
      endTable(true); // a blank line ends a table
      // Headings: the rule is the next line, or a cut message ends before it could be.
      const next = all[i + 1];
      const last = cut && i + 2 >= all.length;
      if (last && !next?.trim() ? /^\s*\|(?!\|).*\|/.test(raw) : next?.includes("|") && isRule(next, last)) {
        table = [rowText(raw)];
        blank = false;
        all[i + 1] = "|"; // the rule says nothing
        continue;
      }
    }
    blank = !raw.trim();
    if (!blank) endTable(true);
    if (/^\s*(```|~~~)/.test(raw)) { fenced = !fenced; continue; }
    if (fenced) { lines.push(hold(raw)); continue; }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(raw)) continue;
    lines.push(
      raw.replace(/^\s*(>\s?)+/, "").replace(/^\s*#{1,6}\s+/, "").replace(/^\s*(?:[-*+]|\d+[.)])\s+/, ""),
    );
  }
  endTable(false);
  let t = lines.join(" ")
    .replace(/`+([^`]+?)`+/g, (_, c) => hold(c))
    .replace(/!?\[([^\]]*)\]\([^)\s]*\)/g, "$1")
    .replace(/<(https?:\/\/[^>\s]+)>/g, "$1")
    .replace(/(?<=[:;.!?] )[-*+] (?=\S)/g, "")
    .replace(/(\*\*\*|___)(?=\S)(.+?)\1/g, "$2")
    .replace(/\*\*(.+?)\*\*/g, "$1")
    .replace(/(?<![\w_])__(?=\S)(.+?)(?<=\S)__(?![\w_])/g, "$1")
    .replace(/~~(.+?)~~/g, "$1")
    .replace(/(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])/g, "$1")
    .replace(/(?<![\w_])_(?=[^\s_])(.+?)(?<=[^\s_])_(?![\w_])/g, "$1");
  if (cut) t = t.replace(/(^|\s)\*\*(?=[^\s*/])(?!.*\*\*)/, "$1").replace(/!?\[([^[\]]*)\]\([^)\s]*$/, "$1").replace(/(?<=^|[\s("])!?\[([^[\])]*)$/, "$1");
  return t.replace(/\u0000(\d+)\u0000/g, (_, i) => codes[i]).replace(/\s+/g, " ").trim();
}

/** A Remote Control session link (session.rs REMOTE_PREFIX), else null: nothing else becomes a link. */
export function remoteLink(url) {
  return typeof url === "string" && /^https:\/\/claude\.ai\/code\/[A-Za-z0-9_-]{1,128}$/.test(url) ? url : null;
}

/** The sessions with every needs-you one first, each group in the reader's order. */
export const needsFirst = (sessions) => [
  ...sessions.filter((s) => s.status === "needs_you"),
  ...sessions.filter((s) => s.status !== "needs_you"),
];

/** How many other repos the full card names before a "+N" chip takes the rest. */
export const ALSO_NAMED = 4;

/** Whether the live cards run on more than one account: only then is a card's account worth a chip. */
export function accountsDiffer(cards) {
  return new Set(cards.filter((c) => c.accountId && c.status !== "ended").map((c) => c.accountId)).size > 1;
}

/**
 * Deduce the model maker, harness display label, and badge tooltip.
 * Returns { engine, harness, model, maker, makerLabel, tooltip, ariaLabel } or null if neither engine nor model is known.
 */
export function engineInfo(engine, model) {
  if (!engine && !model) return null;
  const eng = (engine || "claude").trim().toLowerCase();
  const m = typeof model === "object" && model !== null
    ? (model.display_name || model.id || "")
    : (typeof model === "string" ? model : "");

  const lowerM = m.toLowerCase();
  let maker = null;
  let makerLabel = null;
  if (lowerM.includes("gemini") || lowerM.includes("google")) {
    maker = "gemini";
    makerLabel = "Google Gemini";
  } else if (lowerM.includes("claude") || lowerM.includes("opus") || lowerM.includes("sonnet") || lowerM.includes("haiku") || lowerM.includes("anthropic")) {
    maker = "anthropic";
    makerLabel = "Anthropic";
  } else if (lowerM.includes("gpt") || lowerM.includes("openai") || lowerM.includes("o1") || lowerM.includes("o3") || lowerM.includes("o4")) {
    maker = "openai";
    makerLabel = "OpenAI";
  } else if (lowerM.includes("llama") || lowerM.includes("meta")) {
    maker = "meta";
    makerLabel = "Meta";
  } else if (lowerM.includes("copilot")) {
    maker = "copilot";
    makerLabel = "GitHub Copilot";
  } else if (eng === "claude") {
    maker = "anthropic";
    makerLabel = "Anthropic";
  } else if (eng === "agy") {
    maker = "gemini";
    makerLabel = "Google Gemini";
  } else if (eng === "copilot") {
    maker = "copilot";
    makerLabel = "GitHub Copilot";
  }

  const harness = eng === "agy" ? "agy" : (eng === "copilot" ? "Copilot" : (eng === "claude" ? "Claude" : eng));
  const tooltip = m ? `${harness} \u00b7 ${m}` : harness;
  const ariaLabel = m ? `${harness} running ${m}` : harness;

  return {
    engine: eng,
    harness,
    model: m || null,
    maker,
    makerLabel,
    tooltip,
    ariaLabel,
  };
}

/** One card on the wall; `request` is the snapshot's wrap-up, when one is shown, and `native` its flag for a native Linux app, which reaches tmux itself. */
export function card(s, cast, nowMs, request = null, native = false) {
  const who = identity(s, cast);
  const wrapup = wrapupLine(s, request, nowMs, native);
  const st = statusOf(s.status, isQuiet(s));
  const crew = crewOf(s);
  const others = (places) => [...new Set((places ?? []).map((t) => t.repo))].filter((r) => r && r !== s.where?.repo);
  const alsoIn = others(s.touched);
  // Its subagents' repos, one the session was in itself only as its own.
  const helpersIn = others(s.helper_places).filter((r) => !alsoIn.includes(r));
  const also = [...alsoIn.map((r) => `also in ${r}`), ...helpersIn.map((r) => `helpers in ${r}`)];
  const jump = jumpable(s, native);
  const marks = crewMarks(crew);
  const eng = s.engine ? s.engine.trim().toLowerCase() : (s.session_id ? "claude" : null);
  const rawModel = s.model?.display_name || s.model?.id || (typeof s.model === "string" ? s.model : null) || s.statusline?.model?.display_name || s.statusline?.model?.id || null;
  const engInfo = engineInfo(eng, rawModel);
  const delegate = s.delegate?.engine || s.delegate || s.background?.delegate?.engine || s.background?.delegate || null;
  const saidAt = typeof s.said?.at === "number" ? s.said.at : -Infinity;
  const replyAt = typeof s.reply?.at === "number" ? s.reply.at : -Infinity;
  const nowReply = s.said?.text && saidAt > replyAt ? s.said : (s.reply?.text != null ? s.reply : s.said);
  // keryx speaks replies, never what is said on the way: the button is the reply's, so it goes with its words.
  const showsReply = Boolean(s.reply?.text) && !(s.said?.text && saidAt > replyAt);
  const clip = showsReply && Number.isInteger(s.reply_at) ? s.reply_at : null;
  return {
    id: s.session_id,
    task: s.name || "No session name yet",
    tone: st.tone,
    pill: {
      label: PILL_REASON.has(s.status) && s.reason ? `${st.label} \u00b7 ${s.reason}` : st.label,
      age: statusParts(s, nowMs).at(-1),
      when: pillWhen(s, nowMs),
    },
    ask: s.status === "needs_you" ? askText(s.reason) : null,
    askParts: s.status === "needs_you" ? askParts(s.reason) : null,
    rings: crewRings(crew, marks),
    marks,
    // An agent's segment wears the character's colour; a medallion's, the wall's gold.
    ringColor: who.accent,
    crew: crewText(crew),
    // Only once Stop fired with work out (the hook's reason "background"), never mid-turn.
    promptFree: reasonText(s) === PROMPT_FREE && crewSize(crew) > 0,
    dim: DIM.has(s.status),
    place: s.where
      ? {
          repo: s.where.repo,
          worktree: s.where.worktree ?? null,
          branch: s.where.branch ?? null,
          folder: plainDir(s.where.dir),
          github: githubPage(s.where.github),
        }
      : null,
    alsoIn,
    helpersIn,
    also: also.slice(0, ALSO_NAMED),
    alsoRest: alsoChip(alsoIn.slice(ALSO_NAMED), helpersIn.slice(Math.max(0, ALSO_NAMED - alsoIn.length))),
    alsoPast: also.slice(ALSO_NAMED), // named only while a phone card shows its full text
    alsoChip: alsoChip(alsoIn, helpersIn),
    voiceTitle: who.voice ? `Voice: ${who.voice}` : null,
    name: who.name,
    session: s.name ?? null,
    face: who.face,
    face2x: who.face2x,
    full: who.full,
    accent: who.accent,
    accentInk: who.accent ? accentInk(who.accent) : null,
    accentLight: who.accent ? accentLight(who.accent) : null,
    accentInkLight: who.accent ? accentInkLight(who.accent) : null,
    epithet: who.epithet,
    figure: who.figure,
    loop: who.loop,
    motif: who.motif || "burst",
    ...jumpStyle(jump, s, who.accent),
    status: s.status,
    quiet: isQuiet(s),
    badge: badgeSvg(s.status, isQuiet(s)),
    prompt: preview(s.prompt),
    reply: preview(nowReply),
    said: plainText(s.said?.text ?? null),
    message: nowReply?.text ?? null, // as the hook sent it, for the session view (sessionview.js)
    messageAt: Math.max(saidAt, replyAt),
    messageCut: goesOn(nowReply),
    asked: s.prompt?.text ?? null, // the prompt as the hook sent it, for the conversation (chat.js)
    askedCut: goesOn(s.prompt),
    error: s.status === "error" ? s.error ?? null : null,
    ledger: ledgerLine(s.ledger, s.ledger_partial === true, s.call_tokens),
    updated: s.status === "ended" ? null : updatedText(s, nowMs), // the pill's age says it
    jump,
    clear: s.status === "ended" || s.status === "silent",
    actions: sessionActions(s, native),
    wrapupRoute: sessionRoute(s, native),
    wrapup,
    remote: remoteLink(s.remote_url),
    // The account it runs on; the wall shows it only while cards differ in it (accountsDiffer).
    account: s.account?.label ?? null,
    accountId: s.account?.id ?? null,
    remoteLabel: `Open ${who.name}'s session in Claude`,
    // keryx's clip of the reply shown here (replay.js), or whether it is making one.
    clip,
    clipAt: s.reply_at ?? null, // of its last reply, also while the card shows something else
    clipComing: showsReply && clip === null && s.reply_coming === true,
    playLabel: `Play ${who.name}'s last reply`,
    comingLabel: `${who.name}'s voice is on its way`,
    stopLabel: `Stop ${who.name}'s reply`,
    menuLabel: `Session actions for ${who.name}`,
    // An off button says why in its name too, not only in its tooltip.
    jumpLabel: `Open terminal, ${who.name}${jump.why ? `, unavailable: ${jump.why}` : ""}`,
    engine: engInfo ? engInfo.engine : null,
    model: engInfo ? engInfo.model : null,
    maker: engInfo ? engInfo.maker : null,
    engineInfo: engInfo,
    browser: s.browser === true,
    delegate: typeof delegate === "string" ? delegate : null,
    label: [accessibleName(s, cast, nowMs), wrapup?.text].filter(Boolean).join(", "),
  };
}
