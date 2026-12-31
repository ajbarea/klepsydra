"""A film strip of each mockup: one tap, one pour and the solved moment, frame by frame on a stepped clock.

    fleet heavy uv run -q --no-project --with playwright --with pillow python -I strip.py OUT [a b c]
"""

import asyncio
import io
import pathlib
import sys

from PIL import Image, ImageDraw
from playwright.async_api import async_playwright

HERE = pathlib.Path(__file__).resolve().parent
OUT = pathlib.Path(sys.argv[1])
NEXT = "(() => Pour.solve(ROUND.jars, ROUND.cap, 6e4, 2)[0])()"


async def strip(browser, name):
    page = await browser.new_page(viewport={"width": 960, "height": 600})
    await page.clock.install()
    await page.goto((HERE / f"{name}.html").as_uri() + "?board=easy")
    await page.wait_for_timeout(200)
    frames, now = [], 0

    async def step(ms, say):
        nonlocal now
        await page.clock.run_for(ms)
        now += ms
        frames.append((f"{say}  {now} ms", Image.open(io.BytesIO(await page.screenshot())).convert("RGB")))

    await page.clock.run_for(400)
    a, b = await page.evaluate(NEXT)
    await step(0, "rest")
    await page.evaluate(f"ROUND.tap({a})")
    await step(90, "tap a jar")
    await page.evaluate(f"ROUND.tap({b})")
    for _ in range(9):
        await step(90, "tap another")
    while not await page.evaluate("ROUND.solved"):
        a, b = await page.evaluate(NEXT)
        await page.evaluate(f"ROUND.tap({a}); ROUND.tap({b})")
        await page.clock.run_for(3000 if not await page.evaluate("ROUND.solved") else 500)
    now = 0
    for _ in range(5):
        await step(600, "last pour")
    w, h = 480, 300
    sheet = Image.new("RGB", (w * 4, (h + 22) * 4), "#000")
    pen = ImageDraw.Draw(sheet)
    for i, (say, img) in enumerate(frames[:16]):
        x, y = (i % 4) * w, (i // 4) * (h + 22)
        sheet.paste(img.resize((w, h)), (x, y + 22))
        pen.text((x + 6, y + 5), say, fill="#fff")
    sheet.save(OUT / f"{name}-strip.png")
    await page.close()


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        await asyncio.gather(*(strip(browser, n) for n in sys.argv[2:] or ["a", "b", "c"]))
        await browser.close()


asyncio.run(main())
