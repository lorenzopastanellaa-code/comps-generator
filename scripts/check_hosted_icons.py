"""Check the manifest Chromium selects on the public Streamlit wrapper."""
from urllib.parse import urljoin

from playwright.sync_api import expect, sync_playwright

from keep_awake import DEFAULT_URL, click_wake_button


def main():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.goto(DEFAULT_URL, wait_until="domcontentloaded")
        for _ in range(60):
            if page.locator('head link[rel="manifest"][href$="desk.webmanifest"]').count():
                break
            click_wake_button(page)
            page.wait_for_timeout(1000)
        expect(page.locator('head link[rel="manifest"]')).to_have_count(1)
        report = page.context.new_cdp_session(page).send("Page.getAppManifest")
        assert report["url"].endswith("/app/static/desk.webmanifest"), report["url"]
        assert not report["errors"], report["errors"]
        spec = page.request.get(report["url"]).json()
        assert spec["name"] == "Global Trading Comps"
        assert urljoin(report["url"], spec["start_url"]) == DEFAULT_URL
        touch = page.locator('head link[rel="apple-touch-icon"]')
        expect(touch).to_have_count(1)
        icons = {icon["sizes"]: urljoin(report["url"], icon["src"]) for icon in spec["icons"]}
        icons["180x180"] = touch.get_attribute("href")
        assert set(icons) == {"180x180", "192x192", "512x512"}
        for size, url in icons.items():
            actual = page.evaluate("""async url => {
                const image = new Image();
                image.src = url;
                await image.decode();
                return image.naturalWidth + 'x' + image.naturalHeight;
            }""", url)
            assert actual == size, (url, actual)
            print(size, url)
        browser.close()


if __name__ == "__main__":
    main()
