# ROADMAP

A Claude Code usage gauge that is always on screen, so the limit is readable at
a glance instead of by running `/usage` in whichever terminal is in front, and
a wall of every Claude Code session, the ones waiting on you first.

## Design constraint

The gauge must never show a confident wrong number. A reading more than 15
minutes old says how old it is, an ended window says when it reset, and the
panel dims only while it has nothing to show. Dimming was dropped because
the account you are not on is always hours old, and it has to stay legible.
The fleet strip holds to the same rule: every status shows its age, and a
session that stops answering reads as silent, never as working.

## Next
- Take the fleet's 8-hour memory reading (README, Releasing).

## Later
- Optional: flash or notify when crossing a threshold.
- A product version of the fleet strip (heuresis verdict `later`, 2026-10-18).
- Clear a card's state on an interrupted turn (Esc on a need, an interrupt)
  once Claude Code fires a hook for it; until then the card keeps its state
  until the next prompt, or reads "working?" at 10 minutes. #754 covers the
  card's own Interrupt.
- Name a session that keeps Claude Code's default display name (`my-app-3f`),
  which reaches no hook; it is named by its folder for now.

## Ruled out
- Polling `claude agents --json` for the sessions: 0.38 to 0.57 s and about
  170 MB per call (measured 2026-10-18). The hooks write a file per session
  instead.
- Xbox Game Bar and the Windows 11 Widgets Board (checked 2026-09-16). Game Bar
  widgets are UWP apps that ship through the Microsoft Store, and the Widgets
  Board shows only Adaptive Cards, which cannot draw a custom bar.
- Registering autostart from a build folder: the next rebuild breaks it, so the
  installed app registers itself.
