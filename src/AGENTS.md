# The interface: shared parts and rules

Read this before you change anything a person sees: the wall, the meter, the phone wall, Settings. The app should look and behave like one design, so each part is built once and used everywhere (#1125). `src/ui-parts.test.js` fails when a rule marked **checked** is broken.

## Before you build

1. Look in the list below. If a part fits, use it.
2. If it nearly fits, give the part an option, so every place that uses it gets better.
3. If it is under "Not one part yet", start from the version named there. Do not write one more.
4. If nothing fits, search the code for the behavior, not the name: `grep -rn 'role="menu"' src`. Someone may have built it inside a view.
5. Only then add a part.

## Shared parts (checked)

This list comes from the code. Each part's own comment says how to call it.

<!-- parts: written by node scripts/ui-parts.mjs --write -->
| Part | Where | Use it for | Not for |
| --- | --- | --- | --- |
| Account's mark | `mark` in `src/fleet/chipview.js` | the logo or letters that stand for an account | a session, which has a face |
| Bottom sheet | `createSheet` in `src/fleet/phonetop.js` | a panel on the phone wall | the desktop, which has the side drawer |
| Button off | `setOff` in `src/fleet/dom.js` | a button that cannot act now; it keeps the focus and can still say why | the `disabled` property, which drops the focus |
| Button's answer | `press` in `src/fleet/dom.js` | a button that calls the app, waits, and says what came of it | a switch that shows its new state at once |
| Face | `showFace` in `src/fleet/face.js` | a session's character in an `<img>`, sharp at any size | an account, which has a mark |
| Groups of a live list | `syncGroups` in `src/fleet/groups.js` | lists whose rows move from one to another | a single list, which is a Live list |
| Handle | `createGrip` in `src/fleet/grip.js` | the line between two panes, slid by a drag or the arrow keys | a slider that sets a value |
| Live list | `syncChildren` in `src/fleet/dom.js` | a list repainted as its data changes, so a row keeps its focus | a list drawn once |
| Maker's logo | `MAKER_ICONS` in `src/fleet/icons.js` | the logo of an engine, a model's maker or GitHub | an icon of the app's own |
| Markdown | `renderMarkdown` in `src/fleet/markdown.js` | renders markdown text as DOM elements using text nodes only | one-line card previews, which use plainText |
| Menu button | `createMenuButton` in `src/fleet/menu.js` | a button in the bar and the list of actions it opens | a card's own menu, which stays inside its card, or a drawer |
| Menu's keys | `wireMenuKeys` in `src/fleet/menu.js` | a `role="menu"` list of actions under a button; you write its `role="menuitem"` buttons | a choice that stays on screen |
| Note | `say` in `src/fleet/dom.js` | a line beside a button that says a result, then clears itself | a call from a button, whose answer writes its own note |
| Palette | `wear` in `src/fleet/palette.js` | the colors of every surface, text and accent, worn by a page as tokens | a status color, which no palette changes |
| Pick one | `radioGroup` in `src/fleet/radios.js` | a few choices side by side, one of them on | on or off, or a row on the settings page |
| Setting | `ROWS` in `src/settings/registry.js` | anything a person sets and the app keeps | what one view remembers for itself, such as a drawer's width |
| Setting's choices | `choices` in `src/settings/choices.js` | the choices of one setting, as a row or as cards with pictures | a choice outside the settings |
| Shortcut | `wearKeys` in `src/fleet/keys.js` | the key a button names, in its cap, its tooltip and for a screen reader | a key with no button, which the list in this file has for the "?" sheet |
| Side drawer | `createSidePanel` in `src/fleet/sidepanel.js` | a list or a detail beside the wall, opened from the bar | a question, a menu, or the phone's own sheets |
| Toast | `createToast` in `src/fleet/dom.js` | a short message over the page that leaves by itself, with one action at most | an answer that has a note beside its button |
| Tooltip | `setTip` in `src/fleet/tips.js` | what a button or an icon is or does, on hover and on focus | text that is cut off, which it says whole by itself; a status or an error, which must stand on the page; or Streams' card |
| Web link | `openInApp` in `src/fleet/dom.js` | a link to a page outside the app, such as a pull request | a button that changes something |

<!-- /parts -->

## Messages

Show a message (a toast, or a note beside a button) only when something failed, can be undone, needs the person, or happened where they cannot see it. What worked in plain sight says nothing: the control's own state tells it, to a screen reader too (`aria-pressed`, the focus on what came back). One source shows one message, its newest: give each its own `key`, a failure and an offer to undo above all, so that no other message takes them away; a full stack drops a session's news ("Show card") first, then the oldest that is no offer to undo. A Tauri command that answers a button in words needs its reason in `SAYS` in `src/commands.test.js` (**checked**).

## Not one part yet

These still exist in several versions. The issue decides which one stays.

| Kind | Issue | Start from |
| --- | --- | --- |
| Times, lengths, dates | #1126 | `clockAt` in `src/fleet/chips.js` for a time of day |
| Empty, failed and out-of-date states | #1128 | nothing chosen yet |
| Folding rows | #1073, #1076 | `wn-day` in `src/fleet/whatsnew.js` |
| Buttons, on/off switches, chips, dialogs, header pop-ups, spacing | #1125 | the nearest one in the same view |

## Not by hand (checked)

<!-- banned: written by node scripts/ui-parts.mjs --write -->
| By hand | Instead |
| --- | --- |
| a button: `<button>`, `createElement("button")`, `role="button"` | a part that makes it for you: Bottom sheet, Pick one, Side drawer, Toast |
| a color: `#c9a24a`, `rgb(0 0 0)`, `white` | a token, `var(--text)`: the `:root` rules of `src/fleet/wall.css`, `src/style.css`, `src/fleet/badge.css` |
| the browser's own tooltip: `title="Close"`, `b.title =` | the app's: `setTip` in `src/fleet/tips.js` |

<!-- /banned -->

This counts everywhere, the parts' own files too. `scripts/ui-raw-counts.json` holds how many each file has. It began with the counts of Dec 26, 2026, and a count may only go down.

- **You removed some, or added a part:** `node scripts/ui-parts.mjs --write` lowers the counts and updates the lists here. It never raises one.
- **You moved code to another file:** add `--moved src/OLD src/NEW`, once for each new file.
- **Git reports a conflict in the counts:** another branch lowered one too. Take main's file, then run `--write`, with your `--moved` again if you had one.
- **Never edit the counts by hand.** The test cannot tell. A reviewer checks that a number went up only for a move the pull request names.

## Colors and sizes

- Use a token by what it is for: `--text`, `--text-dim`, `--card-bg`, `--card-line`, `--tone-needs`. A palette or the light scheme then changes it for you.
- In new work, amber (`--tone-needs`) means "needs you" and nothing else.
- For a softer color, mix a token: `color-mix(in oklab, var(--text) 40%, transparent)`.
- A new token goes in a `:root` rule of `src/fleet/wall.css` for the wall, `src/style.css` for the meter, or `src/fleet/badge.css` for both. If the light scheme needs another value, set it in that file's `:root[data-scheme="light"]` rule, or add that rule if the file has none.
- For gaps, use the steps `--space-1` (4px) to `--space-9` (28px) in `src/fleet/wall.css`.

## Adding a part

A part is worth it when a second place needs the same thing.

1. Put it in a file of its own in `src/fleet/`, with its look in one stylesheet.
2. Write `@part Name: what for. Not: what else.` in the comment right over its export. Under it, each on a line of its own: `@draws button` if it makes buttons for its user, `@once why` if one call serves every place. Each button in its code needs an exception (below).
3. Move every place that had its own version over, in the same pull request.
4. Give it a test that fails when someone builds a second one. `src/fleet-drawers.test.js` shows how.
5. Delete its row under "Not one part yet", then run `node scripts/ui-parts.mjs --write`.

A part that fewer than two places use fails the test: it is not shared yet, unless `@once` says why one call is enough. So does a thing that two files share from a module that draws, until it is a part or `NO_PART` in `scripts/ui-parts.mjs` says why not.

## Exceptions

A button, color or `title` that no part covers needs a comment on its line, or alone on the line above, that says why:

- `// raw-ok: opens the replay, which no part does`
- `<!-- raw-ok: the row's own button, #1125 has no shared one yet -->`
- `/* raw-ok: a mask reads only the alpha */`

For a tag over several lines, put it above the first. A menu's or a pick-one's button that a script makes with `createElement` needs one too; in markup its `role` is enough.

A reviewer reads each reason. "Needed" is not one.

The phone wall hides every button without `data-phone`. Give it only to a button that changes nothing on the PC.

## What the test cannot see

Look for these yourself, in your own work and in review:

- a new part that copies an old one under another name
- one more call to a helper that makes the button inside, such as `viewButton` in `src/fleet/clock.js`
- a button whose tag or role arrives in a variable, set by an `if` or by its caller, or whose helper is a method, such as `ui.make("button")`
- one button or color taken out and another put in, in the same file
- a `role="menuitem"` or `role="radio"` button that never gets the keys of Menu's keys or Pick one
- a `div` that only acts like a button, with a click handler and no role
- a color a script names in words (`"red"`) or builds from pieces
- a new token that has no light value and needs one
- a time or shortcut written one more way
- a `title` that `Object.assign` gives an element already made, or that follows a function's body among its properties
- an icon button with no tooltip at all, in a place that `tooltips_wide` in `scripts/test_wall_browser.py` does not open

## Before you finish

1. `node --test src/ui-parts.test.js`, then the tests of the files you changed.
2. Reread your diff and name in the pull request which parts you reused and which exceptions you added.
