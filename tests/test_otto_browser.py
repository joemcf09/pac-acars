"""Staff Otto release on both ordinary staging HTTP and a secure browser origin."""
from contextlib import closing
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
import time
from uuid import UUID

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from otto_fixtures import stock

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "Synthetic-Otto-Workspace-2026"
DISPATCH = "/api/staff/otto/dispatch"
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-otto-browser-") as temp:
        shutil.copy2(ROOT / "data/runways.json", Path(temp) / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=temp, PAC_STAGING="1")).returncode)
sys.path.insert(0, str(ROOT))

import app as A


def exercise(browser, origin, *, secure, frame, freight, prior_count):
    context = browser.new_context(base_url=origin)
    try:
        context.add_init_script("localStorage.setItem('pac-consent','1')")
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
        page = context.new_page()
        page.goto("/up")
        assert page.evaluate("isSecureContext") is secure
        assert page.evaluate("typeof crypto.randomUUID") == ("function" if secure else "undefined")
        assert page.evaluate("typeof crypto.getRandomValues") == "function"
        assert page.evaluate("""async password => (await fetch('/api/auth/login', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({pilot_id: 'PAC0001', password})
        })).ok""", PASSWORD)
        page.goto("/#staff/features" if prior_count == 0 else "/#staff/otto")
        if prior_count == 0:
            page.get_by_text("Otto cargo flights", exact=True).click()
            page.get_by_label("Enable Otto dispatch").check()
            page.get_by_label("Maximum committed flights").fill("20")
            page.locator("#staffFeatureOtto").get_by_label("Reason").fill("Synthetic browser verification")
            page.get_by_role("button", name="Save Otto policy").click()
            expect(page.get_by_text("Otto policy saved.")).to_be_visible()
            page.goto("/#staff/otto")
        page.get_by_label("Flight or airport").fill("PAC1001")
        page.get_by_role("button", name="Find scheduled flights").click()
        page.get_by_role("button", name="Dispatch with Otto").click()
        page.locator("select[name=registration]").select_option(frame, timeout=10000)
        for _, _, awb in freight:
            page.get_by_role("checkbox", name=awb, exact=False).check()
        with page.expect_response(lambda response: response.url.endswith(DISPATCH)) as reviewed:
            page.get_by_role("button", name="Review release").click()
        assert reviewed.value.ok, reviewed.value.text()
        assert reviewed.value.json()["payload_lbs"] == 20400
        expect(page.get_by_text("20,400 lb selected", exact=False)).to_be_visible()
        with page.expect_response(lambda response: response.url.endswith(DISPATCH)) as committed:
            page.get_by_role("button", name="Confirm Otto dispatch").click()
        response = committed.value
        assert response.ok, response.text()
        flight = response.json()
        packet = response.request.post_data_json
        key = packet["request_key"]
        assert UUID(key).version == 4 and str(UUID(key)) == key
        assert packet["departure"] is None and packet["source_id"] == "PAC1001"
        assert set(packet["cargo_ids"]) == {row[1] for row in freight}
        expect(page.get_by_text(f"{prior_count + 1} of 20 committed", exact=False)).to_be_visible()
        expect(page.get_by_role("cell", name=frame, exact=False)).to_be_visible()

        # Replay from the same origin to exercise the same browser session and confirmation.
        # Identical keys preserve one release; an altered digest or missing confirmation is rejected.
        replay = page.evaluate("""async ([path, packet, confirmation]) => {
            const post = (body, headers) => fetch(path, {method:'POST', headers, body:JSON.stringify(body)});
            const basic = {'Content-Type':'application/json'};
            const authorized = {...basic, 'X-Otto-Confirmation':confirmation};
            const valid = await post(packet, authorized);
            const invalidReview = await post({...packet, review:'0'.repeat(64)}, authorized);
            const noConfirmation = await post(packet, basic);
            return [valid.status, await valid.json(), invalidReview.status, noConfirmation.status];
        }""", [DISPATCH, packet, response.request.header_value("X-Otto-Confirmation")])
        assert replay == [200, flight, 409, 403], replay
        with closing(A.db()) as con:
            row = con.execute("SELECT registration,payload_lbs FROM otto_flights WHERE id=?", (flight["id"],)).fetchone()
            assert tuple(row) == (frame, 20400)
            assert con.execute("SELECT COUNT(*) FROM otto_flights").fetchone()[0] == prior_count + 1
            cargo = con.execute("SELECT id FROM cargo_shipments WHERE reserved_booking_key=?",
                                ("OTTO:" + flight["id"],)).fetchall()
            assert {row[0] for row in cargo} == {row[1] for row in freight}
        return key
    finally:
        context.close()


staff = A.app.test_client()
assert staff.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
freight = stock(A, 4, now=time.time(), origin="KCVG", destination="KLAX", aircraft="B763F", weight_lbs=10200)
with closing(A.db()) as con, con:
    assert con.execute("UPDATE airframes SET location='KCVG',status='Available' WHERE reg='N764PC' AND type='B763F'").rowcount == 1
server = make_server("127.0.0.1", 0, A.app, threaded=True)
Thread(target=server.serve_forever, daemon=True).start()
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--host-resolver-rules=MAP pac-staging.test 127.0.0.1", "--no-proxy-server"])
        first = exercise(browser, f"http://pac-staging.test:{server.server_port}",
                         secure=False, frame="N764PC", freight=freight[:2], prior_count=0)
        second = exercise(browser, f"http://127.0.0.1:{server.server_port}",
                          secure=True, frame=freight[2][0], freight=freight[2:], prior_count=1)
        assert first != second
        browser.close()
finally:
    server.shutdown()
print("Otto review, dispatch and replay passed on ordinary HTTP and a secure browser origin")
