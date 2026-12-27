"""Optional real-browser check. Run against a local demo server."""

import os
import sys

from playwright.sync_api import expect, sync_playwright


def main(base):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
        errors = []

        def page(url, width=1390):
            p = browser.new_page(viewport={"width": width, "height": 890})
            p.on("pageerror", lambda e: errors.append(str(e)))
            p.goto(url)
            p.wait_for_selector("#picks button")
            assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
            return p

        host = page(base)
        host.locator("#picks button").first.click()
        host.locator("[data-option]").first.click()
        host.wait_for_selector("[data-ticket]")
        host.wait_for_selector("#send:enabled")
        assert "₹" in host.locator(".ticket").first.inner_text()
        host.locator("[data-ask='Clear cart']").click()
        host.wait_for_selector("#send:enabled")
        host.locator('[data-page="browse"]').first.click()
        host.fill("#search input", "R001")
        host.locator("#search button").click()
        host.locator('[data-add="D0009"]').first.click()
        host.locator('[data-ask="Review cart"]').click()
        host.wait_for_selector("[data-ticket]:enabled")
        host.wait_for_selector("#send:enabled")
        host.click("[data-share]")
        invite = host.locator("#content input").input_value()
        host.click("#close")
        friend = page(invite, 390)
        friend.click('[data-group="D0009"]')
        expect(friend.locator("#toast")).to_contain_text("Added", timeout=10000)
        expect(host.locator(".count")).to_have_text("2", timeout=15000)
        host.click("[data-ticket]:enabled")
        host.wait_for_selector("#send:enabled")
        assert host.locator(".status").count() == 0
        host.click('[data-ask="Review cart"]')
        host.wait_for_selector("#send:enabled")
        host.click("[data-ticket]:enabled")
        host.wait_for_selector(".status")
        expect(host.locator(".status")).to_contain_text("₹456")
        expect(host.locator(".status")).to_contain_text("Preparing", timeout=15000)
        assert not errors, errors
        print(
            "Desktop ordering, mobile group join, stale approval, new checkout and live tracking passed."
        )
        browser.close()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000")
