"""Render the same platform picker used on ACARS and Downloads in Chromium."""
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
script = ROOT / "static/app/06-pilot-tools.js"

windows = {"kind": "installer", "version": "1.4.6", "url": "/windows.exe", "release_date": "2026-12-01",
           "size_mb": 2, "size_bytes": 2_097_152, "sha256": "a" * 64}
linux = {**windows, "kind": "linux", "version": "1.4.5", "url": "/linux.tar.gz", "sha256": "b" * 64}
with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.set_content('<main id="downloads"></main>')
    page.evaluate("""() => {
        window.esc = String; window.verLabel = String;
        Object.defineProperty(navigator, "platform", {value: "Linux x86_64", configurable: true});
        Object.defineProperty(navigator, "userAgentData", {value: undefined});
    }""")
    page.add_script_tag(path=str(script))
    render = "(data) => renderAcarsDownloads(document.querySelector('#downloads'), data)"
    page.evaluate(render, {"installer": windows, "linux": linux})
    assert page.get_by_role("button", name="Linux x86-64 · Recommended").get_attribute("aria-pressed") == "true"
    assert page.get_by_role("link", name="Download Linux archive").get_attribute("href") == "/linux.tar.gz"
    page.get_by_text("SHA-256 checksum").click()
    assert page.get_by_text("b" * 64).is_visible()
    page.get_by_role("button", name="Windows x86-64").click()
    assert page.get_by_role("link", name="Download Installer").get_attribute("href") == "/windows.exe"
    page.evaluate(render, {"installer": windows})
    page.get_by_role("button", name="Linux x86-64").click()
    assert page.get_by_text("No Linux package is available.").is_visible() and page.locator("a[download]").count() == 0
    page.evaluate('Object.defineProperty(navigator, "platform", {value: "Win32"})')
    page.evaluate(render, {"installer": windows, "linux": linux})
    assert page.get_by_role("button", name="Windows x86-64 · Recommended").get_attribute("aria-pressed") == "true"
    browser.close()

print("ok  Windows and Linux recommendation, manual selection, checksum and unavailable-package state")
