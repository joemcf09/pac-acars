"""Staff Feature Management and Otto Cargo Transfer in a real browser."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
import time

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from otto_fixtures import stock

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "Synthetic-Otto-Workspace-2026"
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-otto-browser-") as temp:
        shutil.copy2(ROOT / "data/runways.json", Path(temp) / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=temp, PAC_STAGING="1")).returncode)
sys.path.insert(0, str(ROOT))

import app as A

staff = A.app.test_client()
assert staff.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
frame, shipment, awb = stock(A, 1, now=time.time())[0]
server = make_server("127.0.0.1", 0, A.app, threaded=True)
Thread(target=server.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{server.server_port}"
try:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(base_url=url)
        context.add_init_script("localStorage.setItem('pac-consent','1')")
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        assert context.request.post("/api/auth/login", data={"pilot_id": "PAC0001", "password": PASSWORD}).ok
        page = context.new_page()
        page.goto("/#staff/features")
        page.get_by_text("Otto cargo flights", exact=True).click()
        page.get_by_label("Enable Otto dispatch").check()
        page.get_by_label("Maximum committed flights").fill("20")
        page.locator("#staffFeatureOtto").get_by_label("Reason").fill("Synthetic browser verification")
        page.get_by_role("button", name="Save Otto policy").click()
        expect(page.get_by_text("Otto policy saved.")).to_be_visible()
        page.goto("/#staff/otto")
        page.get_by_label("Flight or airport").fill("PAC7001")
        page.get_by_role("button", name="Find scheduled flights").click()
        page.get_by_role("button", name="Dispatch with Otto").click()
        page.locator("select[name=registration]").select_option(frame, timeout=10000)
        page.get_by_role("checkbox", name=awb, exact=False).check()
        page.get_by_role("button", name="Review release").click()
        expect(page.get_by_text("4,000 lb selected", exact=False)).to_be_visible()
        page.get_by_role("button", name="Confirm Otto dispatch").click()
        expect(page.get_by_text("1 of 20 committed", exact=False)).to_be_visible()
        expect(page.get_by_role("cell", name=frame, exact=False)).to_be_visible()
        browser.close()
finally:
    server.shutdown()
print("Otto Feature Management and Cargo Transfer browser scenario passed")
