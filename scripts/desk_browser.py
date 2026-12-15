"""Run from the root with python scripts/desk_browser.py (dev environment only)."""
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import urlopen
import os
os.environ["PYTHONPATH"] = str(Path.cwd())
sys.path.insert(0, str(Path.cwd()))

from openpyxl import load_workbook
from playwright.sync_api import sync_playwright, expect

URL = "http://127.0.0.1:8653"
OUT = Path("docs/screenshots")
DOWNLOAD = Path("output/desk-check")
DOWNLOAD.mkdir(parents=True, exist_ok=True)


def check(browser, engine, width):
    page = browser.new_page(viewport={"width": width, "height": 900 if width > 400 else 844},
                            reduced_motion="reduce" if width == 375 else "no-preference")
    page.set_default_timeout(18000)
    page.goto(URL)
    chart = page.locator(".st-key-ferrari .barlayer path").first
    quote = page.locator(".quote strong")
    expect(quote).to_have_text("€142.16", timeout=35000)
    chart.wait_for()
    manifest = page.locator('head link[rel="manifest"]')
    expect(manifest).to_have_count(1)
    assert page.evaluate("""async () => {
        const link = document.querySelector('link[rel=manifest]');
        const spec = await (await fetch(link.href)).json();
        const icons = spec.icons.concat([{src: document.querySelector('link[rel=apple-touch-icon]').href, sizes:'180x180'}]);
        for (const entry of icons) {
            const img = new Image();
            img.src = new URL(entry.src, link.href);
            await img.decode();
            if (img.naturalWidth+'x'+img.naturalHeight !== entry.sizes) return false;
        }
        return new URL(spec.start_url, link.href).pathname === '/';
    }""")
    if engine == "chromium":
        report = page.context.new_cdp_session(page).send("Page.getAppManifest")
        assert not report["errors"], report["errors"]
    def capture(name):
        page.wait_for_timeout(650)
        assert page.locator('[data-testid="stMain"]').evaluate('e=>e.scrollWidth<=e.clientWidth+1')
        published = (engine, width, name) in {
            ("chromium", 1440, "auto"), ("chromium", 1440, "luxury"),
            ("webkit", 390, "luxury"), ("chromium", 375, "stale"), ("chromium", 375, "auto")
        }
        page.screenshot(path=(OUT if published else DOWNLOAD) / f"desk-{engine}-{width}-{name}.png")
    capture("auto")
    assert page.get_by_text("Download demo Excel", exact=True).first.bounding_box()["y"] < 780
    assert page.locator(".source-date").filter(has_text="Recorded demo").evaluate(
        "e=>getComputedStyle(e).color") == "rgb(184, 194, 206)"
    if width == 375:
        assert chart.evaluate("e=>parseFloat(getComputedStyle(e).transitionDuration)") < .001
    before = chart.get_attribute("d")
    marker = page.locator(".st-key-ferrari .shapelayer path").first
    x = marker.bounding_box()["x"]
    toggle = page.get_by_text("Curated luxury", exact=True).first
    if width == 1440:
        page.keyboard.press("Tab")
        toggle.evaluate("e=>e.closest('button,[role=radio]').focus()")
        page.keyboard.press("Enter")
    else:
        toggle.click()
    expect(quote).to_have_text("€199.99")
    capture("luxury")
    assert chart.get_attribute("d") != before and abs(marker.bounding_box()["x"]-x) < 1
    print(engine, width, "demo OK", flush=True)
    def download(label, name, prefix=""):
        with page.expect_download() as event:
            page.get_by_text(label, exact=True).first.click()
        path = DOWNLOAD / (prefix + name + ".xlsx")
        event.value.save_as(path)
        wb = load_workbook(path)
        assert "Implied Valuation" in wb and wb["Comps"]["A1"].value.endswith(f"({name})" if name != "luxury" else "(RACE.MI)")
    if engine == "chromium" and width > 400:
        download("Download demo Excel", "luxury")
    def search(symbol):
        box = page.locator(".st-key-searchbox input[role=combobox]")
        box.fill(symbol)
        page.get_by_role("option").filter(has_text="("+symbol+")").first.click()
    for symbol in (["AAPL", "RACE.MI", "NESN.SW"] if width > 400 else ["AAPL"]):
        search(symbol)
        build = page.get_by_text("Build comps", exact=True).first
        expect(page.get_by_text("1 · Peers for", exact=False).first).to_be_visible()
        build.click()
        export = page.get_by_text("Download Excel", exact=True).first
        export.wait_for()
        export.scroll_into_view_if_needed()
        capture(symbol)
        if width > 400:
            download("Download Excel", symbol)
        page.goto(URL)
        quote.wait_for()
    page.goto(URL+"/?blocked=AAPL")
    quote.wait_for()
    search("AAPL")
    expect(page.get_by_text("1 · Peers for", exact=False).first).to_be_visible(timeout=15000)
    page.get_by_text("Data source and original workbook", exact=True).first.click()
    page.get_by_text("HTTP 403", exact=False).first.wait_for()
    page.get_by_text("Download AAPL snapshot (.xlsx)", exact=True).wait_for()
    capture("stale")
    page.get_by_text("Build comps", exact=True).first.click()
    page.get_by_text("Download Excel", exact=True).first.wait_for()
    if width == 1440:
        download("Download Excel", "AAPL", "recorded-")
    page.close()
    print(engine, width, "flow OK", flush=True)


server = subprocess.Popen([sys.executable, "-m", "tests.desk_app",
                           "--server.address=127.0.0.1", "--server.port=8653", "--server.headless=true",
                           "--server.fileWatcherType=none"])
try:
    for _ in range(60):
        try:
            urlopen(URL, timeout=1).close()
            break
        except OSError:
            time.sleep(.25)
    with sync_playwright() as pw:
        for engine in ("chromium", "webkit"):
            browser = getattr(pw, engine).launch()
            for width in (1440, 375, 390):
                check(browser, engine, width)
            browser.close()
finally:
    server.terminate()
    server.wait()
