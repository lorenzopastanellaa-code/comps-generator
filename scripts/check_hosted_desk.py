"""Small production smoke check. One browser at a time, no fixture or provider override."""
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from keep_awake import DEFAULT_URL, click_wake_button


def check(page, engine, width, folder):
    page.set_default_timeout(30000)
    page.goto(DEFAULT_URL, wait_until="domcontentloaded", timeout=60000)
    for _ in range(90):
        frame = next((f for f in page.frames if f.locator(".quote strong").count()), None)
        if frame:
            break
        click_wake_button(page)
        page.wait_for_timeout(1000)
    assert frame, "Ferrari demo missing from the public site"
    expect(frame.locator(".st-key-venues")).to_be_visible()
    marker = frame.locator(".st-key-ferrari .shapelayer path").first
    marker.wait_for(state="attached")
    page.wait_for_timeout(700)
    original = marker.bounding_box()
    select = frame.locator(".compare select")
    download = frame.get_by_text("Download demo Excel", exact=True).first
    scale = frame.locator(".price-scale")
    scale.wait_for()
    needle = scale.locator(".needle")
    market = scale.locator(".scale-market")
    start = needle.bounding_box()["x"]
    anchor = market.bounding_box()["x"]
    if width == 1440:
        frame.get_by_text("Curated luxury", exact=True).first.hover()
        expect(scale.locator(".alternative")).to_have_css("opacity", "1")
        expect(frame.locator(".quote strong")).to_have_text("€142.16")
        page.mouse.move(0, 0)
    for mode, price in (("auto", "€142.16"), ("luxury", "€199.99")):
        if mode == "luxury":
            frame.evaluate("""() => {
              const samples = window.scaleSamples = [];
              const begin = performance.now();
              function read() {
                const el = document.querySelector('.price-scale .needle');
                if (el) samples.push(el.getBoundingClientRect().x);
                if (performance.now() - begin < 2000) requestAnimationFrame(read);
              }
              read();
            }""")
            frame.get_by_text("Curated luxury", exact=True).first.click()
            if width == 1440:
                page.mouse.move(0, 0)
        expect(frame.locator(".quote strong")).to_have_text(price)
        page.wait_for_timeout(700)
        page.screenshot(path=folder / f"desk-{engine}-{width}-{mode}.png")
        assert frame.locator('[data-testid="stMain"]').evaluate("e => e.scrollWidth <= e.clientWidth+1")
        assert download.bounding_box()["y"] < 780
        assert abs(marker.bounding_box()["x"] - original["x"]) < 1

    samples = frame.evaluate("window.scaleSamples")
    count = len(set(round(x, 1) for x in samples))
    end = needle.bounding_box()["x"]
    print(engine, width, "positions", count, "shift", round(end-start, 1), flush=True)
    assert end > start and abs(market.bounding_box()["x"]-anchor) < 1
    assert count <= 2 if width == 375 else count >= 4
    if engine == "chromium" and width == 1440:
        with page.expect_download() as ev:
            download.click()
        ev.value.save_as(folder / "luxury.xlsx")
    select.select_option("3")
    expect(frame.locator(".st-key-ferrari .has-guide")).to_have_count(1)
    frame.get_by_text("Auto-selected", exact=True).first.click()
    expect(frame.locator(".quote strong")).to_have_text("€142.16")
    expect(frame.locator(".compare.auto select")).to_have_value("3")
    if engine == "chromium" and width == 1440:
        frame.locator(".st-key-venues").get_by_role("button", name="TSMC", exact=True).click()
        frame.get_by_text("Implied prices", exact=False).first.wait_for(timeout=45000)
        with page.expect_download() as ev:
            frame.get_by_text("Download Excel", exact=True).first.click()
        ev.value.save_as(folder / "2330.TW.xlsx")
    print(engine, width, "OK", flush=True)


def main():
    folder = Path("output/hosted")
    folder.mkdir(exist_ok=True, parents=True)
    with sync_playwright() as pw:
        for engine, mobile in (("chromium", 375), ("webkit", 390)):
            browser = getattr(pw, engine).launch()
            try:
                for width in (1440, mobile):
                    page = browser.new_page(viewport={"width": width, "height": 900 if width == 1440 else 844},
                                            reduced_motion="reduce" if width == 375 else "no-preference")
                    check(page, engine, width, folder)
                    page.close()
            finally:
                browser.close()


if __name__ == "__main__":
    main()
