"""Refresh and check what the README and GitHub Pages show of the demo: the three pictures, and the notice behind its PDF links.

Responsibilities:
  - `pictures`: open the demo page in headless Chromium and write `network-overview.png` (the whole map, cut to its
    content), `network-paper.png` (a selected paper, light theme) and `network-quotes.png` (its statements with their
    quotes) into `docs/images/`
  - `check`: follow every PDF link of the demo and four other missing paths, by default on a fake host that serves `docs/`
    as GitHub Pages does, with `--live` on the published site, and compare each notice with `docs/404.html`'s task: the
    place of the PDF, its page and the paper on arXiv, or the generic text

Design principles:
  - A page error or a failed expectation exits with status 1, so a broken page never becomes a picture
  - The cuts come from the pixels (content against the background, a card's border), not from fixed numbers
  - Without `--live` nothing leaves the machine: every request to the fake host is answered from the checkout

This module does NOT:
  - Build the demo or copy its outputs into `docs/demo/` (`docs/development.md`, section Demo)

Notes:
  Usage (from the checkout, with the development dependencies and playwright's Chromium):
    python scripts/demo_site.py pictures
    python scripts/demo_site.py check [--live]

"""

import argparse
import io
import re
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from playwright.sync_api import Browser, Page, Route, sync_playwright

DOCS = Path(__file__).resolve().parents[1] / "docs"
SITE = "/literature-evidence-map/"
LIVE, FAKE = f"https://rinovative.github.io{SITE}", f"https://pages.invalid{SITE}"
DEMO, PAPER = "demo/diffusion.html", "#paper=2020_Ho_Jain_etal_Denoising_Diffusion"
OTHERS = ("other/pdfs/x.pdf", "pdfs/x.pdf", "pdfs/toString", "nothing-here.html")  # missing paths that are no PDF of the demo
_SETTLE_MS = 3000  # the page lays out its map after loading
_MARGIN = 80  # pixels of background kept around the map


def _open(browser: Browser, errors: list[str], url: str, width: int, height: int) -> Page:
    """Return the page at 1.5 device pixels per pixel, its script errors collected."""
    page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1.5)
    page.on("pageerror", lambda error: errors.append(f"{url}: {error}"))
    page.goto(url, wait_until="load")
    page.wait_for_timeout(_SETTLE_MS)
    return page


def _shot(page: Page, selector: str | None, clicks: tuple[str, ...] = ()) -> Image.Image:
    """Return the picture of an element, or of the window without one, after the clicks and without a focus or hover mark."""
    for target in clicks:
        page.click(target)
        page.evaluate("document.activeElement?.blur()")
    page.mouse.move(0, 0)
    page.wait_for_timeout(_SETTLE_MS // 2)
    data = page.locator(selector).screenshot() if selector else page.screenshot()
    return Image.open(io.BytesIO(data)).convert("RGB")


def _around_content(image: Image.Image) -> Image.Image:
    """Cut the map to what differs from its background, with a margin."""
    pixels = np.asarray(image).astype(int)
    content = np.abs(pixels - pixels[100, 100]).sum(axis=2) > 40  # noqa: PLR2004 - beyond the noise of the edges
    rows, columns = np.where(content.sum(axis=1) > 2)[0], np.where(content.sum(axis=0) > 2)[0]  # noqa: PLR2004 - thin captions count
    left, top, right, bottom = (int(edge) for edge in (columns.min(), rows.min(), columns.max(), rows.max()))
    return image.crop((max(left - _MARGIN, 0), max(top - _MARGIN, 0), min(right + _MARGIN, image.width), min(bottom + _MARGIN, image.height)))


def _first_card(image: Image.Image) -> Image.Image:
    """Cut the details below the first card, whose lower border is the first one in the picture's lower half."""
    column = np.asarray(image)[:, 10].astype(int).sum(axis=1)
    borders = np.where(np.abs(np.diff(column)) > 30)[0]  # noqa: PLR2004 - a border against the page's background
    return image.crop((0, 0, image.width, int(borders[borders > image.height // 2].min()) + 7))


def pictures() -> int:
    """Write the three pictures of the README; return 1 on a page error, before anything is written."""
    url, errors = (DOCS / DEMO).as_uri(), list[str]()
    result = '#info [data-check-item$="claims.result"] .moreLocators summary'
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        overview = _open(browser, errors, url, 2400, 1300)
        overview.add_style_tag(content=".mapCorner{display:none!important}")
        shots = {
            "network-overview.png": _around_content(_shot(overview, "#visual")),
            "network-paper.png": _shot(_open(browser, errors, url + PAPER, 1440, 1000), None, ("#themeToggle",)),
            "network-quotes.png": _first_card(
                _shot(_open(browser, errors, url + PAPER, 1100, 1000), "#info", ("#themeToggle", "#info [data-check-panel] > summary", result))
            ),
        }
        browser.close()
    if not errors:
        for name, image in shots.items():
            image.save(DOCS / "images" / name, optimize=True)
            print(f"{name}: {image.width} x {image.height}")
    return _end(errors)


def _serve(route: Route) -> None:
    """Answer a request to the fake host as GitHub Pages does: the file, or `404.html` with status 404."""
    file = DOCS / route.request.url.removeprefix(FAKE).split("#")[0].split("?")[0]
    if file.is_file():
        route.fulfill(path=str(file))
    else:
        route.fulfill(status=404, path=str(DOCS / "404.html"), content_type="text/html")


def check(*, live: bool) -> int:
    """Follow the links and print one line per case; return 1 when a notice is wrong or a page has a script error."""
    host, errors = LIVE if live else FAKE, list[str]()
    filed = sorted(set(re.findall(r"pdfs/([\w/]+\.pdf)", (DOCS / DEMO).read_text(encoding="utf-8"))))
    papers = dict(re.findall(r'"([\w/]+\.pdf)": "([\d.]+)"', (DOCS / "404.html").read_text(encoding="utf-8")))
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        if not live:
            page.route(FAKE + "**", _serve)
        page.goto(host + DEMO + PAPER, wait_until="load")
        page.wait_for_timeout(_SETTLE_MS)
        shown = {link.split("#")[0].removeprefix(f"{host}pdfs/") for link in page.eval_on_selector_all("a[href*='pdfs/']", "n => n.map(a => a.href)")}
        if not shown or not shown <= set(filed):
            errors.append(f"PDF links of the selected paper: {sorted(shown)}")
        for path in (*(f"pdfs/{name}" for name in filed), *OTHERS):
            page.goto(f"{host}{path}#page=3", wait_until="load")
            text = page.inner_text("main")
            links = page.eval_on_selector_all("main a", "n => n.map(a => a.href)")
            arxiv = [link for link in links if link.startswith("https://arxiv.org/")]
            expected = [f"https://arxiv.org/pdf/{papers.get(path.removeprefix('pdfs/'))}#page=3"]
            good = arxiv == expected and path in text and "page 3" in text if path not in OTHERS else "Page not found" in text and not arxiv
            print("ok  " if good else "FAIL", path)
            errors += [] if good else [f"{path}: {' '.join(text.split())}"]
        browser.close()
    return _end(errors)


def _end(errors: list[str]) -> int:
    for error in errors:
        print(f"error: {error}", file=sys.stderr)
    return 1 if errors else 0


def main() -> int:
    """Run the command the arguments name."""
    parser = argparse.ArgumentParser(description="Pictures and link check of the published demo.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("pictures", help="write the README's three pictures into docs/images/")
    commands.add_parser("check", help="follow the demo's PDF links").add_argument("--live", action="store_true", help="on the published site")
    args = parser.parse_args()
    return pictures() if args.command == "pictures" else check(live=args.live)


if __name__ == "__main__":
    raise SystemExit(main())
