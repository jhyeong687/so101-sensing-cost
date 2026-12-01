"""Check the public viewer with Playwright's Chromium and WebKit browsers."""
import argparse
import asyncio

from playwright.async_api import async_playwright


async def check_skillbook(page, base):
    await page.goto(base + "/", wait_until="networkidle")
    assert not await page.evaluate("""performance.getEntriesByType('resource').some(
        entry => entry.name.endsWith('/media/monitor/can.mp4')
    )""")
    await page.locator('.hero-actions a[href="#observatory"]').click()
    await page.wait_for_function("""() => {
        const heading = document.querySelector("#observatory h2").getBoundingClientRect();
        return heading.top >= 0 && heading.bottom <= innerHeight;
    }""")
    await page.wait_for_selector("#play:enabled")
    assert await page.locator("#console").get_attribute("data-workspace") == "all"
    assert await page.locator("#aligned-camera").is_visible()
    assert await page.locator("#view-id").inner_text() == await page.locator("#thermal-time").inner_text() == "5.50 s"
    camera_menu = page.locator("#sensor-camera-select")
    if await camera_menu.is_visible():
        await camera_menu.select_option("close")
    else:
        await page.locator('[data-view="close"]').click()
    assert await page.locator("#view-id").inner_text() == "GRIP / CLOSE"
    assert not await page.locator("#aligned-camera").is_visible()
    await page.locator('button[data-workspace="book"]').click()
    assert await page.locator('[data-skill="feel_contact"]').get_attribute("aria-pressed") == "true"
    assert await page.locator('[data-pad-mode="oblique"]').get_attribute("aria-pressed") == "true"
    assert await page.locator("#yaw").input_value() == "25"
    assert await page.locator("#pad-t").inner_text() == "5.50 s"
    assert await page.locator("#thermal-time").inner_text() == "5.50 s"
    assert await page.locator("#pad-orientation").input_value() == "surface"
    coordinates = """() => ["pad-l","pad-r"].map(id =>
        [...document.getElementById(id).querySelectorAll(".taxel")].map(dot =>
        [dot.getAttribute("cx"), dot.getAttribute("cy")] ))"""
    surface = await page.evaluate(coordinates)
    assert len(surface[0]) == 77 and surface[0] == surface[1]
    for side in ("l", "r"):
        assert await page.locator(f'#pad-{side} [data-force-arrow]:not([d=""])').count() > 0
    await page.select_option("#pad-orientation", "mounted")
    mounted = await page.evaluate(coordinates)
    assert mounted[0] == surface[0] and mounted[1] != surface[1]
    await page.select_option("#pad-orientation", "surface")
    assert await page.evaluate(coordinates) == surface


async def check_grasp(page, base):
    await page.goto(base + "/bench.html?embedded=1")
    await page.wait_for_selector("#play:enabled")
    field = page.locator("#force-field")
    assert await field.is_visible()
    assert await page.locator("#trial").input_value() == "can"
    assert await page.locator("#bench-orientation").input_value() == "surface"
    labels = page.locator("#sum-left, #sum-right")
    assert await labels.all_text_contents() == ["1.32 N", "1.32 N"]
    for side, count in enumerate((8, 8)):
        paths = field.locator(f'[data-pad="{side}"] g:not([display="none"]) path[d]')
        assert await paths.count() == count
        assert await paths.evaluate_all("(paths) => paths.some(p => p.getTotalLength() > 20)")
    await page.select_option("#bench-orientation", "mounted")
    assert await labels.all_text_contents() == ["1.32 N", "1.32 N"]
    for axis in ("0","1","all","2"):
        await page.select_option("#history-axis",axis)
        assert await page.locator("#history-lines circle").count()==(3 if axis=="all" else 1)
    assert await page.locator("#history-value-left").inner_text()=="1.32 N"
    await page.select_option("#tactile-view", "solver")
    assert await field.locator('[data-taxel^="contact-"]:not([display="none"])').count() > 1

    await page.locator("#play").click()
    await page.wait_for_function('document.querySelector("#motion").currentTime > .3')
    # Compare pixels from the moving camera tile. Browser playback counters differ between engines.
    unique = await page.evaluate("""async () => {
      const video = document.querySelector("#motion"), tile = document.createElement("canvas");
      tile.width = 48; tile.height = 36;
      const ctx = tile.getContext("2d", {willReadFrequently:true}), hashes = new Set();
      for (let i=0; i<32; i++) {
        await new Promise(requestAnimationFrame);
        ctx.drawImage(video,0,0,480,360,0,0,48,36);
        let hash=0;
        for (const byte of ctx.getImageData(0,0,48,36).data) hash=(Math.imul(hash,31)+byte)|0;
        hashes.add(hash);
      }
      return hashes.size;
    }""")
    assert unique > 5
    await page.locator("#scrub").evaluate("""e => {
        e.value=e.max; e.dispatchEvent(new Event("input"));
    }""")
    assert await labels.all_text_contents() == ["0.00 N", "0.00 N"]
    assert await field.locator('[data-taxel]:not([display="none"])').count() == 0
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")


async def main(base):
    async with async_playwright() as playwright:
        for engine in ("chromium", "webkit"):
            browser = await getattr(playwright, engine).launch()
            for width in (390, 1400):
                page = await browser.new_page(viewport={"width": width, "height": 900})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                await check_skillbook(page, base)
                await check_grasp(page, base)
                assert not errors, errors
                await page.close()
                print(f"{engine} at {width}px: tactile views and playback passed", flush=True)
            await browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url", help="GitHub Pages URL or a static HTTP server serving docs/")
    asyncio.run(main(parser.parse_args().base_url.rstrip("/")))
