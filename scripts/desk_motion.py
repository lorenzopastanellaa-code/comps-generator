"""Measure visible motion with the same offline app used in desk_browser.py."""
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import sync_playwright, expect

URL = "http://127.0.0.1:8654"
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output" / "desk-check"
OUT.mkdir(parents=True, exist_ok=True)

SAMPLE = """() => {
  const selector = '.st-key-ferrari ';
  const frames = window.framesSeen = [];
  const start = performance.now();
  function sample(now) {
    const rect = s => document.querySelector(selector+s)?.getBoundingClientRect();
    const bar = rect('.barlayer path'), tick = rect('.scatterlayer .point'), market = rect('.shapelayer path');
    if(bar?.width && tick?.height && market?.height) frames.push([Math.round(now-start),bar.x,bar.width,tick.x,market.x,market.y]);
    if(now-start < 950) requestAnimationFrame(sample);
  }
  requestAnimationFrame(sample);
}"""


def check(browser, engine, width, reduced=False):
    page = browser.new_page(viewport={"width": width, "height": 900 if width > 500 else 844},
                            has_touch=width <= 500,
                            reduced_motion="reduce" if reduced else "no-preference")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(URL)
    chart = page.locator(".st-key-ferrari .barlayer path").first
    chart.wait_for()
    page.wait_for_timeout(650)
    assert page.evaluate("window.__fieldMotion")
    if not reduced:
        page.screenshot(path=OUT / f"iter-{engine}-{width}.png")
    quote = page.locator(".quote strong")
    for label, price in (("Curated luxury", "€199.99"), ("Auto-selected", "€142.16")):
        page.evaluate(SAMPLE)
        page.get_by_text(label, exact=True).first.click()
        expect(quote).to_have_text(price)
        page.wait_for_timeout(1000)
        frames = page.evaluate("window.framesSeen")
        counts = [len(set(round(row[i], 1) for row in frames)) for i in range(1, 4)]
        movement = [max(r[i] for r in frames)-min(r[i] for r in frames) for i in (4, 5)]
        print(engine, width, label, "reduced" if reduced else "motion", counts, "marker", movement, flush=True)
        assert max(movement) < 1, movement
        if reduced:
            assert counts == [2, 2, 2], counts
        else:
            assert min(counts) >= 4, counts

    select = page.locator(".compare select")
    bars = page.locator(".st-key-ferrari .barlayer path")

    def inspect(index):
        box = bars.nth(index).bounding_box()
        if width <= 500:
            page.touchscreen.tap(box["x"] + 5, box["y"] + 5)
        else:
            page.mouse.move(box["x"] + 5, box["y"] + 5)
        expect(select).to_have_value(str(index))

    if not reduced:
        inspect(3)
        page.wait_for_timeout(350)
        page.screenshot(path=OUT / f"hover-{engine}-{width}.png")
        page.mouse.move(0, 0)
    select.focus()
    select.select_option("5")
    expect(page.locator(".compare .pair").nth(5)).to_be_visible()
    expect(page.locator(".st-key-ferrari .has-guide")).to_have_count(1)
    luxury = page.get_by_text("Curated luxury", exact=True).first
    auto = page.get_by_text("Auto-selected", exact=True).first
    original = chart.bounding_box()
    luxury.click()
    expect(quote).to_have_text("€199.99")
    page.wait_for_timeout(70)
    auto.click()
    expect(quote).to_have_text("€142.16")
    page.wait_for_timeout(500)
    expect(select).to_have_value("5")
    expect(page.locator(".compare .pair").nth(5)).to_be_visible()
    select.select_option("0")
    final = chart.bounding_box()
    assert abs(final["x"] - original["x"]) < 1
    assert abs(final["width"] - original["width"]) < 1
    if engine == "chromium" and width == 1440 and os.getenv("DESK_RECORD"):
        page.mouse.move(0, 0)
        page.screencast.start(path=OUT / "ferrari-motion.webm", fps=25,
                              size={"width": 1440, "height": 900})
        try:
            page.wait_for_timeout(700)
            luxury.click()
            page.wait_for_timeout(1150)
            for i in (3, 5):
                inspect(i)
                page.wait_for_timeout(850)
            auto.click()
            page.wait_for_timeout(1250)
        finally:
            page.screencast.stop()
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    server = subprocess.Popen([sys.executable,"-m","tests.desk_app","--server.address=127.0.0.1",
                               "--server.port=8654","--server.headless=true","--server.fileWatcherType=none"],
                              cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT)})
    try:
        for _ in range(60):
            try:
                urlopen(URL, timeout=1).close()
                break
            except OSError:
                time.sleep(.25)
        with sync_playwright() as pw:
            for engine in ("chromium", "webkit"):
                browser = getattr(pw,engine).launch()
                check(browser, engine, 1440)
                check(browser, engine, 390)
                check(browser, engine, 375, reduced=True)
                browser.close()
    finally:
        server.terminate()
        server.wait()
