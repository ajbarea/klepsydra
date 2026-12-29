// Sign-in on Settings' Accounts rows (#972): what each row says and offers, and
// the part of the row that draws it. The app runs the tool's own login and sends
// one state for all rows (signin.rs `view`); a page's address, a one-time code
// and a name asked for live on this page only while they are shown, and are
// never logged.

import { NOTE_MS, press, say, setOff, syncChildren } from "./dom.js";
import { setTip } from "./tips.js";

const DAY_S = 86_400;
/**
 * A login that ends within this many days is ending soon: Claude Code's own
 * warning starts there (code.claude.com/docs/en/authentication, "Check when a stored login ends").
 */
export const SOON_DAYS = 10;
/** A click with no hold behind it (a screen reader's, voice control's) shows a name this long. */
export const PEEK_MS = 5000;

/** Each tool: what its button signs in to, what stops without it, and what its name on the account is called. */
const TOOLS = {
  claude: { name: "Claude", to: "Claude Code", harness: "claude", who: "email" },
  agy: { name: "Google", to: "Antigravity", harness: "agy", who: null },
  gh: { name: "GitHub", to: "GitHub", harness: null, who: "account name" },
  copilot: { name: "GitHub Copilot", to: "GitHub Copilot", harness: "copilot", who: "account name" },
  // The one row left when the check itself failed: which logins there are is not known.
  all: { name: "Sign-ins", to: "The launcher", harness: null, who: null },
};
const PLANS = { pro: "Pro", max: "Max", team: "Team", enterprise: "Enterprise", free: "Free" };

/** How a sign-in that is over went, for the ones that have something to say. */
const ENDED = {
  other: "You signed in to a different account than before. Keep it, or sign in again with the first one.",
  twin: "This account is signed in to Claude Code twice, in two folders. Keep it, or sign in again with another one.",
  unchecked: "The sign-in finished.",
  failed: "The sign-in did not finish.",
  timeout: "The sign-in waited too long for your browser and was given up.",
  cancelled: "The sign-in was cancelled.",
  missing: "It is not installed.",
};

const DAY = new Intl.DateTimeFormat("en-US", { weekday: "short", month: "short", day: "numeric" });
const dayOf = (at) => DAY.format(new Date(at * 1000));

/** `row`'s state at `nowMs`: a login the last check found, whose end has come since, is over. */
export const stateNow = (row, nowMs) => (row.state === "in" && row.ends && row.ends <= nowMs / 1000 ? "expired" : row.state);

/** "in 3 days", "tomorrow", "today": whole days on the clock from `nowMs` to `at` (s). */
function inDays(at, nowMs) {
  const day = (ms) => new Date(ms).setHours(0, 0, 0, 0);
  const n = Math.round((day(at * 1000) - day(nowMs)) / (DAY_S * 1000));
  return n <= 0 ? "today" : n === 1 ? "tomorrow" : `in ${n} days`;
}

/**
 * What row `row` (signin.rs) says at `nowMs` and what can be done about it:
 * { tone, state, more, code, url, acts }. `tone` picks the icon beside the
 * words: ok, soon, bad, wait, ask (could not check) or none. `going` is its
 * sign-in on its way, `ended` how its last one went, `failed` why the last
 * check did.
 */
export function signinOf({ row: said, going = null, ended = null, failed = null }, nowMs) {
  const row = { ...said, state: stateNow(said, nowMs) };
  const tool = TOOLS[row.tool];
  const again = { id: "signin", label: "Sign in again" };
  const first = { id: "signin", label: `Sign in to ${tool.to}`, main: true };
  const name = tool.who && { id: "name", label: `Show ${tool.who}` };
  const out = { id: "signout", label: "Sign out" };
  const view = (tone, state, more, acts, extra = {}) => ({ tone, state, more, code: null, url: null, acts: acts.filter(Boolean), ...extra });

  if (going?.finished) return view("wait", "Checking the sign-in", `Asking ${tool.to} who is signed in now.`, []);
  if (going) {
    const link = going.url ? [{ id: "open", label: "Open the page" }, { id: "copylink", label: "Copy link" }] : [];
    const more = going.cancelled ? "" : going.code ? "Type this code on GitHub's page:" : going.opened ? `Finish on ${tool.name}'s page. This row changes by itself.` : `Starting ${tool.to}'s own sign-in.`;
    return view("wait", going.cancelled ? "Cancelling" : "Waiting for your browser", more, going.cancelled ? [] : [...link, { id: "terminal", label: "Use a terminal instead" }, { id: "cancel", label: "Cancel" }], { code: going.cancelled ? null : (going.code ?? null), url: going.url ?? null });
  }
  const came = ended === "other" || ended === "twin";
  // Which account came back matters while it is signed in; after that the row says what became of it.
  const past = (came && row.state !== "in") || (ended === "unchecked" && row.state !== "unknown");
  if (ended && ended !== "in" && ENDED[ended] && !past) {
    if (came) return view("soon", "Check this account", ENDED[ended], [{ id: "keep", label: "Keep it", main: true }, again, name]);
    const now = signinOf({ row, failed }, nowMs);
    const retry = row.state === "out" || row.state === "expired";
    const terminal = ended === "failed" && retry && { id: "terminal", label: "Use a terminal instead" };
    return { ...now, more: [ENDED[ended], now.more].filter(Boolean).join(" "), acts: [...now.acts, terminal].filter(Boolean) };
  }
  switch (row.state) {
    case "in": {
      const plan = PLANS[row.plan] ? ` · ${PLANS[row.plan]}` : "";
      if (row.via === "gh") return view("ok", "Signed in", "Through your GitHub sign-in, not one of its own.", [name]);
      if (row.old) return view("ok", "Signed in", "This version of gh does not say who is signed in. Update it to see that, or to sign out here.", []);
      if (row.tool === "copilot") return view("ok", "Signed in", "To sign out, type /logout in a Copilot session.", [name]);
      if (row.ends && row.ends - nowMs / 1000 < SOON_DAYS * DAY_S)
        return view("soon", `Signed in${plan}`, `This login ends ${inDays(row.ends, nowMs)}, on ${dayOf(row.ends)}. Using it does not extend it.`, [{ ...again, main: true }, name, out]);
      return view("ok", `Signed in${plan}`, row.ends ? `This login ends on ${dayOf(row.ends)}.` : "", [name, out]);
    }
    case "expired":
      return view("bad", "Login expired", "This is not a usage limit: sign in again to go on.", [{ ...again, main: true }]);
    case "out":
      return view("none", "Not signed in", "", [first]);
    case "missing":
      return view("none", "Not installed", "", []);
    case "other":
      return view("ok", "Uses a token or API key", `${tool.to} finds it in your shell or its settings, so there is no account to sign in here.`, []);
    default:
      return view("ask", "Could not check", failed || `${tool.to} did not say whether it is signed in.`, [{ id: "check", label: "Check again" }]);
  }
}

/**
 * The logins that need you: expired, or ending soon. A row that could not be
 * checked is none of them, and neither is one signed out, which may be meant.
 */
export const loginsDue = (list, nowMs) =>
  list
    .filter((a) => a.signin && !a.signin.going)
    .map((a) => ({ a, row: { ...a.signin.row, state: stateNow(a.signin.row, nowMs) } }))
    .filter(({ row }) => row.state === "expired" || (row.state === "in" && row.ends && row.ends - nowMs / 1000 < SOON_DAYS * DAY_S))
    .map(({ a, row }) => ({
      key: `login:${row.key}`,
      account: a.id,
      name: a.name,
      mark: a.mark,
      detail: row.state === "expired" ? "Its login expired, so its sessions cannot go on." : `Its login ends ${inDays(row.ends, nowMs)}, on ${dayOf(row.ends)}.`,
    }));

/**
 * The accounts Settings lists: `chips` (the meter's, wall.js accountList), each
 * with the sign-in row that is its own, then a row for every sign-in the meter
 * has no reading of. `book` is signin.rs's state, null before the app sent it.
 * A check that failed with no row to say it on gets one of its own.
 */
export function withSignins(chips, book) {
  if (!book) return chips;
  const left = book.rows?.length || !book.failed ? [...(book.rows ?? [])] : [{ key: "all", tool: "all", state: "unknown" }];
  const part = (row) => ({ row, going: book.going?.[row.key] ?? null, ended: book.ended?.[row.key] ?? null, failed: book.failed ?? null, at: book.at ?? null });
  const take = (test) => {
    const i = left.findIndex(test);
    return i < 0 ? null : part(left.splice(i, 1)[0]);
  };
  const own = chips.map((c) => {
    const its = (r) => r.tool === "claude" && r.account === c.id;
    // The folder it is signed in to, before one it was signed out of.
    const signin = c.harness === "claude" ? (take((r) => its(r) && r.state !== "out") ?? take(its)) : take((r) => TOOLS[r.tool]?.harness === c.harness);
    return signin ? { ...c, signin } : c;
  });
  const rest = left
    .filter((r) => TOOLS[r.tool])
    .map((r, i) => ({ r, i, harness: r.tool === "all" ? null : (TOOLS[r.tool].harness ?? "github") }))
    .map(({ r, i, harness }) => ({
      id: `signin-${r.key}`,
      at: chips.length + i,
      about: r.tool === "all" ? "Whether Claude Code, Antigravity, GitHub and Copilot are signed in." : null,
      name: r.tool === "claude" && r.folder ? `Claude · ${r.folder}` : TOOLS[r.tool].name,
      harness,
      mark: { icon: harness },
      meter: false,
      signin: part(r),
    }));
  return [...own, ...rest];
}

/**
 * The account a sign-out of row `row` is about, "-" where none is known. It is
 * read before the question, and only that one is signed out: another may have
 * come in its place by the yes. `name()` asks GitHub's tool who is signed in.
 */
export const signedInAs = async (row, name) => (row.tool === "gh" ? name() : (row.account ?? "-"));

/**
 * The names of the running sessions (`cards`) that work through account `a`'s
 * sign-in, which signing out would stop: a Claude account's own, every session
 * of another tool, and Copilot's for the GitHub sign-in it borrows (`rows`).
 */
export function sessionsOn(a, cards, rows = []) {
  const { row } = a.signin;
  // Copilot that could not be checked may be borrowing it: said once too often rather than not at all.
  const borrowed = row.tool === "gh" && rows.some((r) => r.tool === "copilot" && (r.via === "gh" || r.state === "unknown"));
  const engine = borrowed ? "copilot" : TOOLS[row.tool].harness;
  return cards
    .filter((c) => c.status !== "ended" && (c.engine ?? "claude") === engine && (row.tool !== "claude" || !c.accountId || c.accountId === row.account))
    .map((c) => c.name);
}

const ICONS = {
  ok: '<circle cx="12" cy="12" r="9"/><path d="m8 12.5 2.7 2.7L16 9.5"/>',
  soon: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.2 2"/>',
  bad: '<path d="M12 3.5 21.5 20h-19Z"/><path d="M12 10v4.5M12 17.2v.1"/>',
  wait: '<path d="M7 3h10M7 21h10M8 3c0 5 8 6 8 9s-8 4-8 9M16 3c0 5-8 6-8 9s8 4 8 9"/>',
  ask: '<circle cx="12" cy="12" r="9"/><path d="M9.6 9.5a2.5 2.5 0 1 1 3.6 2.2c-.8.4-1.2.9-1.2 1.8M12 16.6v.1"/>',
  none: '<circle cx="12" cy="12" r="9"/>',
};

/**
 * The sign-in part of account row `label`, in `doc`. `act(id, account)` does
 * what a button says and resolves with words to show, or none. A name shows
 * only while its button is held (#1028). Returns { el, update(account),
 * forget() }: `forget` puts a shown name away.
 */
export function createSignin({ doc = document, act, copy = (text) => navigator.clipboard.writeText(text) }) {
  const make = (tag, className, text) => Object.assign(doc.createElement(tag), { className }, text === undefined ? {} : { textContent: text });
  const el = make("div", "signin");
  const line = make("p", "si-line");
  const icon = make("span", "si-icon");
  const state = make("b", "si-state");
  const more = make("span", "si-more");
  const who = make("span", "si-who");
  who.hidden = true;
  const side = make("span", "si-side"); // a name stands in for the rest of the line: only one long enough to wrap moves its button
  side.append(who, more);
  line.append(icon, state, side);
  line.setAttribute("role", "status");
  const code = make("p", "si-code");
  const digits = make("output", "si-digits");
  const copyCode = make("button", "si-act", "Copy code");
  copyCode.type = "button";
  code.append(digits, copyCode);
  const acts = make("div", "si-acts");
  const note = make("p", "si-note");
  note.setAttribute("role", "status");
  el.append(line, code, acts, note);

  let account = null;
  let shown = null;
  let named = false; // a name is shown
  let asks = 0; // an answer that comes after its row changed or was left is not shown
  let dropped = ""; // why an answer on its way is not shown
  let hold = null; // the hold in progress: aborting it drops its listeners and its timer
  let pending = null; // the lookup on its way, which a second press waits for too
  const forget = (why = "") => {
    hold?.abort();
    hold = null;
    asks++;
    dropped = why;
    named = false;
    who.textContent = "";
    who.hidden = true;
  };
  /** Let go: the name goes. One that had not come yet leaves a word on how to see it. */
  const release = () => {
    if (!hold) return;
    const early = !named;
    forget();
    if (early) say(note, "Keep holding to see it.");
  };
  /**
   * Show the name until button `b` is let go or left: pressed by `pointer`, or
   * by a key without one. With `ms`, for that long once it is there.
   */
  const reveal = async (b, { pointer = null, ms = 0 } = {}) => {
    forget();
    hold = new AbortController();
    const { signal } = hold;
    if (pointer !== null) {
      // On the document: a row redrawn or moved under a finger never hears it lift.
      for (const end of ["pointerup", "pointercancel", "lostpointercapture"]) doc.addEventListener(end, (e) => { if (e.pointerId === pointer) release(); }, { signal });
      // With another mouse button down too, the pointer is not up yet, but this one is.
      doc.addEventListener("mouseup", (e) => { if (e.button === 0) release(); }, { signal });
    }
    b.addEventListener("blur", () => forget(), { signal });
    doc.defaultView.addEventListener("blur", () => forget(), { signal });
    doc.addEventListener("visibilitychange", () => forget(), { signal });
    say(note, "");
    who.textContent = "Asking\u2026";
    who.hidden = false;
    const ask = asks;
    try {
      if (!pending) {
        const mine = Promise.resolve(act("name", account)).finally(() => { if (pending === mine) pending = null; });
        pending = mine;
      }
      const text = await pending;
      if (ask !== asks) {
        if (dropped) say(note, dropped);
        return;
      }
      named = true;
      who.textContent = text;
      if (ms) {
        const timer = setTimeout(forget, ms);
        signal.addEventListener("abort", () => clearTimeout(timer));
      }
    } catch (err) {
      if (ask !== asks) return;
      forget();
      say(note, String(err), NOTE_MS, { error: true });
    }
  };
  const holds = (b) => {
    const key = (e) => e.key === " " || e.key === "Enter";
    setTip(b, "Hold to show, let go to hide");
    b.addEventListener("pointerdown", (e) => {
      if (e.button !== 0 || !e.isPrimary) return;
      reveal(b, { pointer: e.pointerId });
      b.setPointerCapture(e.pointerId); // let go outside the window, it is still heard
    });
    b.addEventListener("keydown", (e) => {
      if (!key(e)) return;
      e.preventDefault(); // no click from a key: it is a hold
      if (!e.repeat) reveal(b);
    });
    b.addEventListener("keyup", (e) => {
      if (!key(e)) return;
      e.preventDefault();
      release();
    });
    b.addEventListener("contextmenu", (e) => e.preventDefault()); // Windows opens one after a long touch lifts
    b.addEventListener("click", (e) => { if (e.detail === 0) reveal(b, { ms: PEEK_MS }); });
  };
  const run = async (id) => {
    if (id === "copylink") {
      await copy(shown.url);
      return "Link copied.";
    }
    const said = (await act(id, account)) ?? "";
    if (id === "signout") { // the row may stay signed in, as someone else
      pending = null;
      forget();
    }
    return said;
  };
  copyCode.addEventListener("click", () => press(copyCode, note, async () => {
    await copy(digits.textContent);
    return "Code copied.";
  }));

  function paint() {
    shown = signinOf(account.signin, Date.now());
    el.dataset.tone = shown.tone;
    if (icon.dataset.tone !== shown.tone) {
      icon.dataset.tone = shown.tone;
      icon.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${ICONS[shown.tone]}</svg>`;
    }
    // Written only when they change: a status is read out each time it is.
    if (state.textContent !== shown.state) state.textContent = shown.state;
    if (more.textContent !== shown.more) more.textContent = shown.more;
    code.hidden = !shown.code;
    digits.textContent = shown.code ?? "";
    const held = el.contains(doc.activeElement);
    syncChildren(
      acts,
      shown.acts,
      (a) => a.id,
      (a) => {
        const b = make("button", "si-act");
        b.type = "button";
        if (a.id === "name") holds(b);
        else b.addEventListener("click", () => press(b, note, () => run(a.id)));
        return b;
      },
      (b, a) => {
        if (b.textContent !== a.label) b.textContent = a.label;
        b.classList.toggle("main", a.main === true);
        b.setAttribute("aria-label", `${a.label}, ${account.name}`);
      },
    );
    // The button used may go with its state: the focus stays in the row.
    if (held && !el.contains(doc.activeElement)) (acts.querySelector("button") ?? el).focus?.();
  }

  return {
    el,
    update(next) {
      const was = account?.signin.row;
      const asked = account?.signin.at;
      account = next;
      const now = next.signin.row;
      if (was && (now.account !== was.account || now.state !== was.state || next.signin.at !== asked)) pending = null; // it may name another account
      // Another account in the row never wears the first one's name. Where no account is known, each check may
      // have found another: a name shown goes, and one just being asked for is as new as the check.
      if (was && named && !now.account && next.signin.at !== asked) forget();
      if (was && (now.account !== was.account || now.state !== was.state || next.signin.going)) forget(now.account !== was.account ? "The account changed. Try again." : "");
      const before = shown?.state;
      paint();
      // "Code copied." is over once the row says something else.
      if (was && note.textContent && (next.signin.going || shown.state !== before)) say(note, "");
      for (const b of acts.children) setOff(b, false);
    },
    forget: () => forget(),
  };
}
