# What's new: how the wall knows

<!-- budget: 450 words -->
The **What's new** drawer lists the pull requests that reached this PC since you
last looked. klepsydra has two parts that are updated apart, so each says
for itself which commit of `main` it holds.

| Part | Updated by | Where it says what it holds |
|---|---|---|
| Fleet scripts | `fleet install` | `installed.json`, with the commit, its time, when it was installed and the commit before |
| App | `scripts/build-windows.sh` or `scripts/build-linux.sh` | The build itself: the commit and its time are compiled in |

A failed install and a dry run record nothing. An app built without the stamp
says so in the drawer, and its own changes are left out rather than guessed.

## The list

`fleet/whatsnew.py` writes `whatsnew.json` after an install and at a build. It
takes the last 30 days of merges from git, and each pull request's text from
GitHub with the `gh` login, 40 to a request, each only once. A line is the
**What** line at the top of the pull request; with none, the sentence of its opening that
says how things are now, or else its title. So
there is no second changelog to keep. The face is the fleet worker who made it,
from the wall's own day logs. Without GitHub the list keeps what it
has and uses commit titles for the rest.

The files a pull request changes decide which parts it touches. The app reads
the list and asks GitHub nothing.

## What counts as new

A change is **in** once every part it touches is at or past its commit. It is
**new** while it is past what you had seen of any of those parts. So running only
`fleet install`, or only an app build, never lists something you do not have
yet: it is counted in a line of the drawer instead.

Opening the drawer stores what each part held at that moment, in `prefs.json`
(`"whatsnew_seen"`); closing it stores what came in while it was open. A drawer
that opens with the app counts only once you close it.
The dot's switch is `"whatsnew_mark"`, on to begin with.

## The phone

The phone wall serves the list at `/whatsnew.json`, read-only. It cannot tell the
PC that you looked, so it remembers its own look in the browser and shows no
button for anything you already saw on either. The button is in the sheet the header's
status button opens, and a dot on that button says something is new.

## Logs

`log/whatsnew.log` in the fleet's state folder says what was recorded and why
anything was not.
