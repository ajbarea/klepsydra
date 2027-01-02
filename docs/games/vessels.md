# The twelve vessels of the year

<!-- budget: 900 words -->

Pour is a small puzzle in klepsydra: you pour liquids from jar to jar until each jar
holds only one ([how to open it](../../README.md#the-still-pool)). It has a board for
every day, and a calendar that keeps the ones you solve. Each month is a Greek vessel,
and every solved day fills that vessel a little, up to the brim on the last one. A year
is a shelf of twelve. All twelve are real shapes that Greek potters made, and this page
tells what each one was for.

![A full oinochoe beside the days of February, and the shelf of the year, partly filled. Demo data.](../../assets/games-calendar.webp)

## The shelf

Each line on a vessel's use is the one the calendar shows once you solve a day of its
month. What fills it is the game's own choice: wine, oil and milk sit beside nectar and
ambrosia, which the myths give to the gods.

| Month | Vessel | What it was for | Filled with |
|---|---|---|---|
| January | Krater | Wine and water were mixed in it, then ladled into the cups. | wine |
| February | Oinochoe | The wine jug, with a lip like a clover leaf. | honey |
| March | Kantharos | A cup for wine, with handles that rise high over its rim. | ambrosia |
| April | Hydria | The water jar: two handles to lift it, and a third to pour. | seawater |
| May | Lekythos | The oil jug. Its narrow neck lets the oil out slowly. | oil |
| June | Kylix | The drinking cup that the potters of Athens liked best. | nectar |
| July | Psykter | It held wine, and stood in snow or cold water to cool it. | dew |
| August | Aryballos | Athletes carried their oil in it, hung from the wrist. | honey |
| September | Stamnos | It held wine and water, mixed and ready to drink. | wine |
| October | Skyphos | A deep cup for drinking, on a flat foot. | ambrosia |
| November | Dinos | A great bowl for wine, set on a stand. | nectar |
| December | Loutrophoros | It brought the water for a bride's bath. | milk |

## Seen in use

The Greeks painted their vessels on their vessels, so the pots themselves show how
they were used. The Metropolitan Museum's handbook describes these scenes, and every one
has a shape from the shelf in it.

**A party of gods and satyrs.** On one amphora Dionysos, the god of wine, holds up his
large kantharos. The wine stands in a dinos, which the handbook calls a lebes. A satyr,
one of the wild companions of Dionysos, dips it out with an oinochoe, "without taking the trouble to use a ladle".

**A rest for Herakles.** On a kylix he sits on a rock, tired from his labors.
Athena pours him wine from an oinochoe into a kantharos, and the clover-leaf lip of
the jug can be seen plainly.

**At the fountain.** Two girls fill their hydriai (more than one hydria). One lifts hers onto her head. The
other lays a small cushion on her own head first, and holds her dress away from the
water.

**Before exercise.** A young man pours oil into his hand from an aryballos tied
to his wrist with a cord, to rub it over his body.

**Filling the cups.** Three women fill cups from a stamnos on a table. In it
is the everyday drink of the Greeks, wine already mixed with water.

**Before a wedding.** A maid fastens the bride's shoes while another brings her
jewelry. A loutrophoros stands nearby with branches or flowers in it.

**For the dead.** Lekythoi painted in several colors were made as offerings to the
dead. One of them shows a woman bringing wreaths to a gravestone, with lekythoi
standing on its steps.

## Why the days are holes in a tablet

Beside the vessel, each day is a small hole in a clay tablet, and a solved day has its
medal set into the hole. That is an old idea too.
A parapegma was a Greek way to keep track of the star year and the weather that came
with it. The best example on stone comes from Miletos. It survives in pieces, most
likely from two inscriptions, one from about 130 BC and one from about 109 BC. The
drilled holes can still be seen: a peg set into them marked the days.

## Sources

- The Metropolitan Museum of Art, [*Shapes of Greek Vases*](https://www.gutenberg.org/ebooks/59946),
  1922: the names, shapes, uses and painted scenes. It is an old handbook, and it is
  free to read.
- Reed College, [guide to Greek vases](https://www.reed.edu/glam/studyguides/vases/intro-types.html):
  the krater for mixing wine and water, and *psykter*, which means "cooler".
- Attalus, [SEG 55.1264bis](https://www.attalus.org/docs/seg/s55_1264bis.html): the
  parapegma.

The shapes, their names and the lines on their use live in `src/fleet/games/vessels.js`,
and the liquids in `liquids.js` beside it. A test keeps the table above and the app
saying the same thing.
