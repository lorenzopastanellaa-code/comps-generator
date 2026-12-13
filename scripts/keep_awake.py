"""Visit the live Streamlit app with a real browser so Community Cloud never puts it to sleep.

Streamlit Community Cloud sleeps an app after a period without visitors, and only a real browser
session counts as a visit (a plain HTTP request does not). This script opens the app in headless
Chromium, presses the wake-up button if the sleep screen is showing, and waits for the app's own
heading to appear. It exits non-zero if the app is not up within the deadline, so the GitHub Action
fails and GitHub sends its usual failure email.

Usage:  python scripts/keep_awake.py [URL] [--timeout SECONDS] [--screenshot PATH]
"""
from __future__ import annotations

import argparse
import sys
import time

from playwright.sync_api import Page, sync_playwright

DEFAULT_URL = "https://comps-generator-dcvsxt5ndgczesaapppptt2j.streamlit.app/"
HEADING = "Global Trading Comps"          # the app's st.title, proof that the app itself has loaded
WAKE_BUTTON = "Yes, get this app back up"  # label of the button on Community Cloud's sleep screen


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def app_loaded(page: Page) -> bool:
    """True when the app heading is visible. The app runs inside an iframe, so check every frame."""
    for frame in page.frames:
        try:
            if frame.get_by_role("heading", name=HEADING).first.is_visible():
                return True
        except Exception:
            pass  # frame navigated or detached while we looked: just try again next poll
    return False


def click_wake_button(page: Page) -> bool:
    """Press the wake-up button if the sleep screen is showing. Returns True if it was clicked."""
    for frame in page.frames:
        try:
            button = frame.get_by_role("button", name=WAKE_BUTTON).first
            if button.is_visible():
                button.click()
                return True
        except Exception:
            pass
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("url", nargs="?", default=DEFAULT_URL)
    parser.add_argument("--timeout", type=int, default=180, help="seconds to wait for the app")
    parser.add_argument("--screenshot", default=None, help="save a screenshot here if it fails")
    args = parser.parse_args()

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        start = time.monotonic()
        log(f"Opening {args.url}")
        page.goto(args.url, wait_until="domcontentloaded", timeout=args.timeout * 1000)

        woke = False
        while time.monotonic() - start < args.timeout:
            if app_loaded(page):
                log(f"App is up ({'woken from sleep' if woke else 'was already awake'}) "
                    f"after {time.monotonic() - start:.0f}s.")
                browser.close()
                return 0
            if not woke and click_wake_button(page):
                woke = True
                log("Sleep screen found: pressed the wake-up button, waiting for the app to start.")
            page.wait_for_timeout(2000)

        log(f"FAILED: the app did not load within {args.timeout}s.")
        if args.screenshot:
            page.screenshot(path=args.screenshot, full_page=True)
            log(f"Screenshot saved to {args.screenshot}")
        browser.close()
        return 1


if __name__ == "__main__":
    sys.exit(main())
