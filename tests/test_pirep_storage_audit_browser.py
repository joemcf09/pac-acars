from contextlib import closing
import json
import os
from pathlib import Path
import re
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

import pirep_documents as documents
import pirep_telemetry as telemetry
from test_diagnostic_backups import clients
from test_staff_schedules import PASSWORD
from tools.benchmark_pirep_storage import document, recorder


def test_pirep_storage_analysis_in_existing_backups_workspace(tmp_path, monkeypatch):
    import app as A

    clients(A, tmp_path, monkeypatch)
    with closing(A.db()) as con, con:
        con.execute("UPDATE pilots SET name='Storage Review Administrator' WHERE id='PAC0102'")
        for sequence in range(12):
            detail = document(sequence) | recorder(sequence)
            detail.update({f"fixture_field_{n}": n for n in range(20)})
            if sequence == 1:
                detail["messages"] = [{"z": "1200Z", "text": "Synthetic dispatcher acknowledged"}]
                detail["ofp"].update(origin={"icao":"KCVG", "lat":39.048, "lon":-84.667},
                                     destination={"icao":"KSEA", "lat":47.449, "lon":-122.309})
                detail["profile"] = [[i*60, 39+i*.1, -85-i*.35, i*3600, 0, 210+i, 240+i] for i in range(10)]
            encoded = telemetry.split_filing(detail) if sequence < 8 else None
            projected, payloads = documents.prepare_filing(detail) if sequence % 2 else ({}, {})
            detail.update(projected)
            key = con.execute("""INSERT INTO pireps(detail,score,pilot_id,demo,filed_at,block_min,review_status,status,
                aircraft,flight_number,dep,arr) VALUES(?,98,?,0,?,120,'Accepted','Delivered','B763F',?,'KCVG','KSEA')""",
                        (json.dumps(detail), "PAC0102" if sequence == 1 else "PAC0001",
                         1762000000 + sequence * 120000, f"PAC{8302+sequence}")).lastrowid
            telemetry.store(con, key, encoded)
            documents.store(con, key, payloads)
    server = make_server("127.0.0.1", 0, A.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright, playwright.chromium.launch() as browser:
            context = browser.new_context(base_url=url, color_scheme="dark", viewport={"width": 1510, "height": 1050})
            context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
            context.add_init_script("localStorage.setItem('pac-consent','1')")
            assert context.request.post("/api/auth/login", data={"pilot_id": "PAC0102", "password": PASSWORD}).ok
            page = context.new_page()
            page.goto("/#staff/backups")
            section = page.get_by_role("region", name="PIREP Storage Analysis")
            expect(page.get_by_role("heading", name="PIREP evidence documents")).to_be_visible()
            expect(page.get_by_text("Signed dispatch snapshot", exact=True)).to_be_visible()
            expect(page.get_by_text("Compression for new filings is disabled.", exact=False)).to_be_visible()
            expect(section.get_by_text("Inline detail documents")).to_have_count(0)
            section.get_by_role("button", name="Analyze PIREP storage").click()
            dialog = page.get_by_role("dialog", name="Confirm database maintenance")
            dialog.get_by_label("FIN-03A deployed").fill("2026-05-01")
            dialog.get_by_label("ULD consolidation deployed").fill("2026-06-01")
            dialog.get_by_role("button", name="Confirm", exact=True).click()
            expect(section.get_by_text("12 of 12 PIREPs analyzed", exact=False)).to_be_visible(timeout=15000)
            expect(section.get_by_text("Estimated lossless whitespace savings")).to_be_visible()
            expect(section.get_by_text("PIREP evidence table allocation")).to_be_visible()
            expect(section.get_by_text("Stored payload bytes", exact=True)).to_be_visible()
            output = os.environ.get("PAC_ADM03B_SCREENSHOTS") or os.environ.get("PAC_ADM03A_SCREENSHOTS")
            if output:
                Path(output).mkdir(parents=True, exist_ok=True)
                page.get_by_role("heading", name="PIREP evidence documents").evaluate("e => e.scrollIntoView()")
                page.screenshot(path=Path(output) / "storage-analysis.png")
            section.get_by_text("Historical and newly filed report sizes").click()
            expect(section.get_by_text("Before FIN-03A", exact=True)).to_be_visible()
            section.get_by_text("Historical and newly filed report sizes").click()
            details = section.locator("details").filter(has_text="Field-level storage breakdown")
            details.locator("summary").click()
            expect(details.get_by_text("Dispatch and cargo", exact=True)).to_be_visible()
            details.get_by_role("button", name="Next").click()
            expect(details.get_by_text("13–", exact=False)).to_be_visible()
            details.get_by_label("Field level").select_option("nested")
            expect(details.get_by_text("dispatch", exact=False).first).to_be_visible()
            if output:
                details.screenshot(path=Path(output) / "field-breakdown.png")
            page.reload()
            expect(section.get_by_text("12 of 12 PIREPs analyzed", exact=False)).to_be_visible()
            assert page.get_by_role("link", name="Download a full backup").count() == 0
            page.goto("/#logbook")
            page.get_by_role("cell", name="PAC8303").click()
            report = page.get_by_role("dialog").filter(has_text="PAC8303")
            expect(report.get_by_role("heading", name="Flight profile")).to_be_visible()
            expect(report.get_by_role("link", name="Dispatch paperwork")).to_have_attribute("href", re.compile(r"/dispatch\?pirep=\d+"))
            expect(report.locator("#detailMap .leaflet-tooltip").filter(has_text="KCVG")).to_have_count(1)
            report.get_by_text("ACARS message log (1)").click()
            expect(report.get_by_text("Synthetic dispatcher acknowledged")).to_be_visible()
            context.close()
    finally:
        server.shutdown()
        thread.join(timeout=5)
