"""Run locally after building the companion. Needs Playwright with Chromium."""
from pathlib import Path
from playwright.sync_api import sync_playwright

out = Path(__file__).resolve().parents[1] / "build"
with sync_playwright() as client:
    browser = client.chromium.launch()
    for width, height in [(1280, 800), (390, 844), (320, 568)]:
        page = browser.new_page(viewport={"width": width, "height": height}, offline=True)
        page.set_default_timeout(3000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto((out / "MelodyBridge-Preview.html").as_uri())

        def click(text):
            page.get_by_role("button", name=text).first.click()
            assert page.evaluate("document.body.scrollWidth <= innerWidth")

        page.screenshot(path=out / f"cover-{width}.png")
        click("Check my playlist")
        assert page.get_by_text("No exact title").count() == 2
        click("Try artist")
        page.screenshot(path=out / f"list-{width}.png", full_page=True)
        click("Moonlit Road")
        click("Paper Avenue")
        assert page.get_by_text("Different artist").is_visible()
        click("Return with aliases")
        click("Find the missing")
        click("Link “Window Seat”")
        assert page.get_by_role("alert").is_visible()
        click("Clear Skies")
        click("Link “Clear Skies”")
        click("After the Rain")
        assert page.get_by_text("Translated title").is_visible()
        assert page.locator(".choice.active").inner_text().strip().endswith("97")
        click("Return with aliases")
        click("See the restored playlist")
        click("How it works")
        click("Done")
        with page.expect_download() as event:
            click("Save track list")
        lines = event.value.path().read_text(encoding="utf-8").splitlines()
        assert len(lines) == 5 and "After the Rain → Clear Skies" in lines[-1]
        click("Start over")
        click("Check my playlist")
        click("With aliases")
        assert page.get_by_text("Review two candidates").is_visible()
        assert not errors, errors
        page.close()
        print("Offline browser journey passed", width, height)
    browser.close()
