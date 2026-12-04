"""Retakes the screenshots in docs/img for the Plotter guide (docs/index.html).

    uv run --group mocks python mocks/plotter_server.py          # in another terminal
    uv run --with playwright --with pillow python scripts/guide_screenshots.py

Needs Google Chrome installed; no model call is made. Pictures are captured at
2x so the guide's viewer can zoom into them. The guide's numbered parts are
rectangles in the 1360 px wide layout of sheet 1 (`PARTS` in docs/index.html,
and the pin positions next to the picture). If sheet 1 is redrawn, the printed
boxes help to update them, and the `data-h` heights of the four sheets change.
"""

import argparse
import io
from pathlib import Path

from PIL import Image
from playwright.sync_api import Page, sync_playwright

OUT = Path(__file__).parent.parent / "docs" / "img"
BOXES = """() => Object.fromEntries(Object.entries({
    title: '#sheet h1', figures: '#sheet .piece', title_block: '#sheet .tb', index: '#index', pens: '.pens',
}).map(([name, selector]) => [name, [...document.querySelectorAll(selector)].map(e => {
    const b = e.getBoundingClientRect();
    return [b.left + scrollX, b.top + scrollY, b.width, b.height].map(Math.round);
})]))"""


def save(png: bytes, name: str) -> None:
    image = Image.open(io.BytesIO(png)).convert("RGB")
    image.save(OUT / f"{name}.webp", "WEBP", lossless=True, method=6)
    print(f"{name}.webp: {image.width // 2} x {image.height // 2} CSS px")


def hide_tray(page: Page, hidden: bool) -> None:
    page.evaluate("hidden => { document.querySelector('.tray').style.display = hidden ? 'none' : ''; "
                  "document.querySelector('#card').hidden = true; scrollTo(0, 0); }", hidden)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base", default="http://127.0.0.1:8767")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        page = browser.new_context(viewport={"width": 1360, "height": 900}, device_scale_factor=2).new_page()
        page.goto(args.base + "/plotter.html")
        page.wait_for_timeout(2500)
        sheet = page.locator("#index button")

        sheet.nth(1).click()
        page.wait_for_timeout(3200)
        save(page.locator(".tray-in").screenshot(), "tray")
        page.evaluate("document.querySelector('#sheet .piece p o-ref').scrollIntoView({block: 'center'})")
        page.locator("#sheet .piece p o-ref").first.click()
        page.wait_for_timeout(700)
        save(page.locator("#card").screenshot(), "card")
        page.keyboard.press("Escape")

        for number in (1, 2, 3, 4):
            sheet.nth(number).click()
            page.wait_for_timeout(3200)
            hide_tray(page, True)
            # A piece keeps its draw-in animation for about two seconds after it is shown.
            page.wait_for_timeout(2600)
            if number == 1:
                save(page.locator("#sheet .piece").nth(2).screenshot(), "prose1")
                print("boxes on sheet 1:", page.evaluate(BOXES))
            if number == 4:
                save(page.locator("#sheet .piece").nth(1).screenshot(), "prose4")
            bottom = page.evaluate("document.querySelector('#sheet').getBoundingClientRect().bottom + scrollY")
            clip = {"x": 0, "y": 0, "width": 1360, "height": int(bottom) + 22}
            save(page.screenshot(full_page=True, clip=clip), f"sheet-{number}")
            hide_tray(page, False)
        browser.close()


if __name__ == "__main__":
    main()
