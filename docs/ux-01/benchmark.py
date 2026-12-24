"""Compare the same synthetic Staff workflow on a selected PAC checkout in Chromium.

Run with the PAC Python environment and installed Playwright Chromium.
Pass an exact checkout path. Each run creates and removes its own database.
"""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
from statistics import median
import sys
import tempfile
from threading import Thread
from time import perf_counter

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import WSGIRequestHandler, make_server


PASSWORD = "Synthetic-UX-Benchmark-2026"


class QuietRequests(WSGIRequestHandler):
    def log(self, *_args):
        pass


def run(checkout, data, screenshots, samples):
    os.environ.update(PAC_DATA_DIR=str(data), PAC_STAGING="1")
    os.chdir(checkout)
    shutil.copy2(checkout / "data/runways.json", data / "runways.json")
    sys.path[:0] = [str(checkout), str(checkout / "docs/fin-00")]
    import app as pac
    from capture_ui import seed

    owner = pac.app.test_client()
    assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
    seed(pac, datetime.now(timezone.utc))
    with closing(pac.db()) as con, con:
        con.executemany("INSERT INTO pilots(id,name,status,hub,checkride) VALUES (?,?,'Active','KCVG','Passed')",
                        [(f"PAC{i:04}", f"Synthetic Pilot {i}",) for i in range(1000, 1050)])
        con.executemany("""INSERT INTO airframes(reg,type,location,status,hours,cycles)
                        VALUES (?, 'B738F','KCVG','Available',100,15)""", [(f"N9{i:03}",) for i in range(60)])

    sql = []
    original_connect = sqlite3.connect

    def traced_connect(*args, **kwargs):
        con = original_connect(*args, **kwargs)
        con.set_trace_callback(sql.append)
        return con

    sqlite3.connect = traced_connect
    server = make_server("127.0.0.1", 0, pac.app, threaded=True, request_handler=QuietRequests)
    Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    modern = (checkout / "staff_features.py").is_file()
    timings = {}

    def measure(name, run_step):
        sql.clear()
        requests.clear()
        start = perf_counter()
        run_step()
        timings.setdefault(name, []).append((1000 * (perf_counter() - start), len(requests), len(sql)))

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context(base_url=url, viewport={"width": 1440, "height": 920})
            context.add_init_script("localStorage.setItem('pac-consent','1')")
            context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
            assert context.request.post("/api/auth/login", data={"pilot_id": "PAC0001", "password": PASSWORD}).ok
            page = context.new_page()
            page.set_default_timeout(20000)
            requests = []
            page.on("request", lambda req: requests.append(req.url) if req.url.startswith(url + "/api/") else None)

            def shot(name):
                if screenshots:
                    screenshots.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=screenshots / (name + ("-after" if modern else "-before") + ".jpg"),
                                    type="jpeg", quality=86, animations="disabled")

            def choose(name, old_group):
                link = page.locator(f'[data-st="{name}"]')
                if modern:
                    if not link.is_visible():
                        link.locator("xpath=ancestor::section[1]").locator("[data-staff-group]").click()
                else:
                    page.locator(f'[data-sg="{old_group}"]').click()
                link.click()

            def open_staff():
                if index:
                    page.evaluate("history.replaceState(null, '', '/#staff" + ("/reviews" if modern else "") + "')")
                    page.reload()
                else:
                    page.goto("/#staff" + ("/reviews" if modern else ""))
                expect(page.locator("#staffBody .q-item").first).to_be_visible(timeout=30000)

            def open_shop():
                choose("shopadmin", "Settings")
                expect(page.locator(".shop-management table")).to_be_visible()

            def open_fleet():
                choose("airframes", "Fleet")
                expect(page.locator("[data-reg='N9000']")).to_be_visible()

            def open_soc():
                choose("schedules", "Operations")
                expect(page.locator(".soc")).to_contain_text("Timetable")

            def open_finance():
                choose("finance", "Company")
                expect(page.get_by_role("heading", name="Operating comparison")).to_be_visible(timeout=30000)

            def open_features():
                choose("features", "Settings")
                expect(page.get_by_role("heading", name="Feature Management")).to_be_visible()

            def change_shop():
                if modern:
                    button = page.get_by_role("button", name="Disable PAC Shop purchases")
                    button.click()
                    dialog = page.get_by_role("dialog", name="Disable PAC Shop purchases?")
                    dialog.get_by_label("Reason").fill("Synthetic performance comparison")
                    dialog.get_by_role("button", name="Confirm change").click()
                    expect(page.locator(".staff-feature-feedback")).to_contain_text("disabled")
                else:
                    toggle = page.locator('[data-rule="shop_enabled"]')
                    with page.expect_response(lambda reply: reply.url.endswith("/api/settings") and reply.ok):
                        toggle.uncheck()
                assert not pac.settings()["shop_enabled"]

            # Refresh the same page and optionally transition to the settings view each iteration.
            for index in range(samples + 1):
                measure("Workspace and PIREP queue", open_staff)
                if index == 0:
                    shot("staff")
                measure("Shop Management", open_shop)
                if index == 0:
                    shot("shop")
                measure("Fleet airframes", open_fleet)
                measure("Scheduled Operations Center", open_soc)
                measure("Financial Overview", open_finance)
                if modern:
                    measure("Feature Management", open_features)
                else:
                    choose("site", "Settings")
                    expect(page.locator('[data-rule="shop_enabled"]')).to_be_checked()
                measure("Disable Shop", change_shop)
                assert context.request.post("/api/settings", data={"shop_enabled": True}).ok
            browser.close()
    finally:
        server.shutdown()
        sqlite3.connect = original_connect

    return {name: {"median_ms": round(median(row[0] for row in values[1:])),
                   "median_api_requests": median(row[1] for row in values[1:]),
                   "median_sql_statements": median(row[2] for row in values[1:])}
            for name, values in timings.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument("--samples", type=int, default=5)
    args = parser.parse_args()
    assert args.samples >= 1
    with tempfile.TemporaryDirectory(prefix="pac-ux01-profile-") as temp:
        print(json.dumps(run(args.checkout.resolve(), Path(temp), args.screenshots and args.screenshots.resolve(),
                             args.samples), indent=2))
