"""Pictures of a mockup at rest, picked, mid-pour and solved, at 1920 wide and on a phone, all at once.

    fleet heavy uv run -q --no-project --with playwright python -I shoot.py OUT [a b c]
"""

import asyncio
import pathlib
import sys

from playwright.async_api import async_playwright

HERE = pathlib.Path(__file__).resolve().parent
OUT = pathlib.Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)
NEXT = "(() => { const w = Pour.solve(ROUND.jars, ROUND.cap, 6e4, 2); return w && w[0]; })()"
FINISH = """(() => { for (let i = 0; i < 60 && !ROUND.solved; i++) {
  const [a, b] = Pour.solve(ROUND.jars, ROUND.cap, 6e4, 2)[0]; ROUND.tap(a); ROUND.tap(b); } })()"""


async def shoot(browser, name, w, h, tag):
    page = await browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=1 if w > 900 else 2)
    page.on("pageerror", lambda e: print("ERROR", name, tag, e))
    await page.goto((HERE / f"{name}.html").as_uri() + "?board=middle")

    async def shot(step):
        await page.screenshot(path=OUT / f"{name}-{tag}-{step}.png")

    await page.wait_for_timeout(600)
    await shot("1-rest")
    a, b = await page.evaluate(NEXT)
    await page.locator(".jar").nth(a).click()
    await page.wait_for_timeout(160)
    await shot("2-picked")
    await page.locator(".jar").nth(b).click()
    await page.wait_for_timeout(330)
    await shot("3-pour")
    await page.evaluate(FINISH)
    await page.wait_for_selector(".word", timeout=40000)
    await page.wait_for_timeout(700)
    await shot("4-solved")
    await page.close()


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        await asyncio.gather(*(shoot(browser, n, *size) for n in sys.argv[2:] or ["a", "b", "c"] for size in [(1920, 1080, "1920"), (390, 844, "phone")]))
        await browser.close()


asyncio.run(main())
