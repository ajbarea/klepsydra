# Pour: three playable mockups (#1000)

Three ideas of how a liquid-sorting game looks and moves, on the same rules and the same six boards. Open a page in a browser: `a.html`, `b.html` or `c.html` (`?board=middle` opens one board).

| | Idea | Moves like |
|---|---|---|
| A | Amphorae on a ledge | A jar lifts, travels and tips; its surface stays level |
| B | The Timeline's own streams, joined by a canal | A length of water runs through the canal into another stream |
| C | Bowls on the still pool, seen from above | A drop flies over and lands with ripples |

## What was picked, and why

**A, the amphorae.** Two fresh readers, who did not build them and did not see each other's scores, played all three through pictures alone, under neutral names and in different orders. Both put A first.

| Score of 10 (reader 1, reader 2) | A | B | C |
|---|---|---|---|
| Delight | 8, 8 | 6, 7 | 7, 6 |
| Clear in the first ten seconds | 9, 9 | 7, 7 | 5, 5 |
| Readable without color | 8, 8 | 8, 6 | 5, 5 |
| Fits the Streams view | 6, 5 | 9, 9 | 5, 3 |

A jar explains the rule by itself: what is on top leaves first. In C nothing says that the middle is the top. B belongs in the app the most, but moving bars is less fun than pouring.

A's weak side is the fit, so it takes these from the other two:

- **From B:** the cast's faces beside the game, and the end: every stream breaks out and runs off to the sea, to the right, as the Timeline flows.
- **From C:** the still pool's dark water with its ripples, which grow as jars are finished.

## What the readers stumbled on, for the real page

- The last streams ran across the jars above them. They run in a channel under their own row instead, and the jars empty into it.
- "Solved" covered the bottom row at its best moment. It gets a place of its own.
- Hint made the move. It should show it.
- A lost board said so only when Hint was pressed.
- A symbol floated above the liquid while it poured, and the stream began outside the lip.
- After a win by keyboard, the focus was lost.
- "1 pours".

Nobody lost a tap: bursts of ten clicks, clicks during a pour, and restart followed by undo all held.

**Not known:** whether it is fun. The readers are agents, they judged motion from still pictures, and the boards were the same on every table, so only the first one played was new to them.

## Files

- `rules.js`, `shell.js`, `shell.css`, `liquids.js`: the rules, the page around the board, the liquids and their symbols, shared by all three.
- `make-boards.mjs` wrote `boards.js`: dealt at random from a fixed number, then solved.
- `table.py` lets a player play through pictures only; `shoot.py` takes the stills and `strip.py` the film strips.
