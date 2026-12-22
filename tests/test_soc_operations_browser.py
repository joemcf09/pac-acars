"""Chromium owner workflows for the operational board and published timetable."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import tempfile
from threading import Thread
import time
from unittest.mock import Mock, patch

from playwright.sync_api import Error, expect, sync_playwright
from werkzeug.serving import make_server

from test_soc_operations import PASSWORD, publish, setup
from test_staff_schedules import URL, json_ok


def exercise(app, url):
    staff, *_ = setup(app, enforce_ranks=True, require_type_ratings=True,
                      enforce_pilot_location=True, enforce_airframes=True)
    midnight = datetime.now(timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0)
    yesterday = midnight.date()-timedelta(days=1)
    operational = midnight+timedelta(hours=1)
    clock = Mock(wraps=time)
    clock.time.return_value = (midnight-timedelta(hours=12)).timestamp()
    with closing(app.db()) as con, con:
        con.execute("UPDATE pilots SET checkride='Waived',location='KCVG' WHERE id='PAC0001'")
        con.execute("""UPDATE airframes SET location='KCVG',status='Available'
                       WHERE reg=(SELECT reg FROM airframes WHERE type='B763F' LIMIT 1)""")
        live = dict(app.ROUTES["PAC1022"], id="SOC-UX-DYNAMIC", title="Through cargo dynamic fixture",
                    category="Express", live=True, expires=(midnight+timedelta(days=2)).timestamp())
        con.execute("""INSERT INTO live_missions(id,data,scenario_key,created,expires,status)
                      VALUES(?,?,?,?,?,'open')""",(live["id"],json.dumps(live),"soc_ux",time.time(),live["expires"]))
    with patch.object(app.schedule_admin,"time",clock):
        _, headers = publish(staff, midnight.date(), aircraft="B763F")
        one_time = dict(name="Through cargo rollover", namespace="SOC", basis="utc", start=yesterday.isoformat(),
            validity="once", numbers={str(yesterday.weekday()):1703},
            legs=[dict(origin="KCVG",destination="KCLT",departure="23:55",block=90,types=["B763F"])])
        draft = json_ok(staff.post(URL+"/drafts",json=dict(terms=one_time),headers=headers),201)
        payload = dict(selection=[draft],effective=yesterday.isoformat())
        preview = json_ok(staff.post(URL+"/publication-preview",json=payload,headers=headers))
        json_ok(staff.post(URL+"/publish",json=dict(payload,token=preview["token"]),headers=headers))
    clock.time.return_value = operational.timestamp()
    assert app.schedules.maintain_timetable(app.db,clock.time)
    screenshots = os.environ.get("PAC_SOC02_UX_SCREENSHOTS")
    with patch.object(app,"time",clock), sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(base_url=url,viewport={"width":1366,"height":950},timezone_id="Pacific/Honolulu")
        ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        assert ctx.request.post("/api/auth/login", data=dict(pilot_id="PAC0001",password=PASSWORD)).ok
        page = ctx.new_page()
        page.clock.install(time=operational)

        def picture(name, root=None):
            if screenshots:
                path = str(Path(screenshots)/f"{name}.png")
                if root:
                    root.screenshot(path=path,animations="disabled")
                else:
                    page.screenshot(path=path,animations="disabled")

        def tab(name):
            return page.get_by_role("tab",name=name,exact=True)

        page.goto("/#staff")
        page.locator("#consentOk").click()
        tab("Settings").click()
        activate = page.get_by_role("button",name="Activate dated booking")
        expect(activate).to_be_enabled()
        page.once("dialog",lambda dialog: dialog.accept())
        activate.click()
        expect(page.get_by_role("button",name="Restore legacy booking")).to_be_visible()

        with page.expect_response(lambda r:"operational=1" in r.url and "/api/scheduled-network?" in r.url) as default_ops:
            page.goto("/#missions")
        assert default_ops.value.ok, default_ops.value.text()
        assert {m["soc"]["number"] for m in default_ops.value.json()["flights"]} == {"SOC1702","SOC1703"}
        expect(tab("Today's Ops")).to_have_attribute("aria-selected","true")
        assert page.locator("[data-board]").evaluate_all("tabs => tabs.map(t=>t.dataset.board)") == [
            "all","network","missions","training","urgent","trips","jobs","partners","rotations","events","charter"]
        expect(page.get_by_label("Flights per page")).to_have_value("12")
        with page.expect_response(lambda r:"q=Through+cargo" in r.url and "operational=1" in r.url) as mixed:
            page.locator("#boardSearch").fill("Through cargo")
        payload = mixed.value.json()
        assert {m["soc"]["number"] for m in payload["flights"]} == {"SOC1702","SOC1703"}, payload
        today = page.locator("#manifest [data-id]",has_text="SOC1702").first
        expect(today).to_be_visible()
        expect(page.locator("#manifest")).to_contain_text("Through cargo dynamic fixture")
        expect(page.locator("#manifest")).to_contain_text("Overdue departure")
        page.get_by_role("tablist",name="Flight type").evaluate("tabs => tabs.scrollIntoView({block:'start'})")
        picture("todays-ops")
        picture("flight-card",today)
        page.locator("#browseDetails").locator("summary").click()
        page.locator("#sortSel").select_option("pay")
        page.get_by_label("Flights per page").select_option("9")

        tab("Schedule Network").click()
        form = page.locator("#datedNetworkSearch")
        expect(form).to_be_visible()
        expect(page.get_by_role("radio",name="Today",exact=True)).to_be_checked()
        expect(page.get_by_label("Start date (UTC)")).to_be_hidden()
        expect(page.locator("#sortSel")).to_have_value("earliest")
        expect(page.get_by_label("Flights per page")).to_have_value("9")
        expect(page.locator("#manifest")).to_contain_text("SOC1702")
        expect(page.locator("#manifest")).not_to_contain_text("SOC1703")
        page.locator("#datedNetworkControls").scroll_into_view_if_needed()
        picture("schedule-today")

        with page.expect_response(lambda r:"/api/scheduled-network?" in r.url and "range=tomorrow" in r.url) as tomorrow:
            page.get_by_text("Tomorrow",exact=True).click()
        tomorrow_flights = tomorrow.value.json()["flights"]
        assert {m["soc"]["service_day"] for m in tomorrow_flights} == {(midnight.date()+timedelta(days=1)).isoformat()}
        for name, param, count in (("Next 3 days","next3",6),("Next 7 days","next7",14)):
            with page.expect_response(lambda r:"/api/scheduled-network?" in r.url and f"range={param}" in r.url) as period:
                page.get_by_text(name,exact=True).click()
            assert period.value.json()["total"] == count
        cards = page.locator("#manifest [data-id]")
        page.locator("#acFilter").select_option("B763F")
        page.locator("#divFilter").select_option("PAC Mainline")
        expect(cards).to_have_count(9)
        first_page = cards.evaluate_all("nodes => nodes.map(node=>node.dataset.id)")
        with page.expect_response(lambda r:"after=" in r.url and "range=next7" in r.url):
            page.locator("#boardNext").click()
        expect(page.locator("#boardPagination")).to_contain_text("10–14 of 14 matching flights")
        second_page = cards.evaluate_all("nodes => nodes.map(node=>node.dataset.id)")
        assert len(set(first_page + second_page)) == 14
        page.get_by_label("Flights per page").select_option("6")
        expect(page.locator("#boardPagination")).to_contain_text("1–6 of 14 matching flights")
        assert cards.evaluate_all("nodes => nodes.map(node=>node.dataset.id)") == first_page[:6]
        expect(page.get_by_role("radio",name="Next 7 days")).to_be_checked()
        expect(page.locator("#boardSearch")).to_have_value("Through cargo")
        expect(page.locator("#acFilter")).to_have_value("B763F")
        expect(page.locator("#divFilter")).to_have_value("PAC Mainline")
        expect(page.locator("#sortSel")).to_have_value("earliest")
        page.get_by_label("Flights per page").select_option("9")
        # Hold an older fetch while a newer preset completes.
        pending = []
        def hold_tomorrow(route):
            if "range=tomorrow" in route.request.url:
                pending.append(route)
            else:
                route.fallback()
        page.route("**/api/scheduled-network?*",hold_tomorrow)
        with page.expect_request(lambda r:"range=tomorrow" in r.url and "/api/scheduled-network?" in r.url):
            page.get_by_text("Tomorrow",exact=True).click()
        with page.expect_response(lambda r:"range=today" in r.url and "/api/scheduled-network?" in r.url):
            page.get_by_text("Today",exact=True).click()
        for request in pending:
            try:
                request.fulfill(json=tomorrow.value.json())
            except Error:
                pass  # The browser can discard the cancelled request before fulfillment.
        expect(page.locator("#datedRange")).to_contain_text(str(midnight.day))
        expect(page.locator("#manifest [data-id]",has_text="SOC1702").first).to_be_visible()
        page.unroute("**/api/scheduled-network?*",hold_tomorrow)

        page.get_by_text("Custom",exact=True).click()
        first = form.get_by_label("Start date (UTC)")
        last = form.get_by_label("End date (UTC)")
        custom = midnight.date()+timedelta(days=2)
        first.fill(custom.isoformat())
        last.fill(midnight.date().isoformat())
        form.get_by_role("button",name="Find flights").click()
        expect(last).to_have_js_property("validationMessage","End date must be on or after the start date.")
        last.fill(custom.isoformat())
        with page.expect_response(lambda r:f"start={custom}" in r.url and "/api/scheduled-network?" in r.url) as edited:
            form.get_by_role("button",name="Find flights").click()
        assert edited.value.json()["total"] == 2
        page.locator("#datedNetworkControls").scroll_into_view_if_needed()
        picture("schedule-custom")

        tab("Today's Ops").click()
        expect(page.locator("#sortSel")).to_have_value("pay")
        expect(page.locator("#manifest")).to_contain_text("Overdue departure")
        tab("Schedule Network").click()
        expect(page.get_by_role("radio",name="Custom")).to_be_checked()
        expect(first).to_have_value(custom.isoformat())
        expect(page.locator("#sortSel")).to_have_value("earliest")
        page.locator("#datedReset").click()
        expect(page.get_by_role("radio",name="Today",exact=True)).to_be_checked()
        expect(first).to_be_hidden()
        expect(page.get_by_label("Flights per page")).to_have_value("9")
        expect(page.locator("#boardPagination")).to_contain_text("1–2 of 2 matching flights")

        card = page.locator("#manifest [data-id]",has_text="SOC1702").first
        expect(card).to_contain_text("Review rank or type-rating requirements")
        expect(card).to_contain_text("1200Z")
        expect(card).not_to_contain_text("America/")
        expect(card).to_contain_text("1h 30m")
        for name,param in (("Qualified recommended types","qualified=1"),("Ready from my station","ready=1")):
            toggle = page.get_by_role("button",name=name,exact=True)
            with page.expect_response(lambda r:param in r.url and "/api/scheduled-network?" in r.url) as filtered:
                toggle.click()
            assert filtered.value.json()["total"] == 0
            expect(card).to_have_count(0)
            toggle.click()
            expect(card).to_be_visible()
        page.set_viewport_size({"width":390,"height":844})
        card.scroll_into_view_if_needed()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        picture("mobile-discovery")
        card.click()
        expect(page.locator("#dossier")).to_contain_text("B757/767")
        expect(page.locator("#dossier")).to_contain_text("SOC1702")
        assert page.evaluate("S.selected.soc.rev === 1 && S.selected.id.startsWith('SOC:')")

        page.reload()
        expect(page.locator("#dossier")).to_contain_text("SOC1702")
        page.get_by_role("button",name="Back to flights").click()
        expect(page.get_by_label("Flights per page")).to_have_value("9")
        expect(page.get_by_role("radio",name="Today",exact=True)).to_be_checked()
        clock.time.return_value = (operational+timedelta(days=1)).timestamp()
        with page.expect_response(lambda r:"range=today" in r.url and "/api/scheduled-network?" in r.url) as rollover:
            page.clock.fast_forward(24*60*60*1000)
        assert rollover.value.json()["start"] == (midnight.date()+timedelta(days=1)).isoformat()

        page.set_viewport_size({"width":1366,"height":950})
        page.goto("/#staff")
        tab("Operations").click()
        tab("Scheduled Operations Center").click()
        page.get_by_role("button",name="New schedule",exact=True).click()
        expect(page.get_by_label("Block time (HH:MM)")).to_be_visible()
        picture("staff-schedule-editor")
        browser.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-soc02-web-") as folder:
        path = Path(folder)
        os.environ["PAC_DATA_DIR"] = folder
        shutil.copy2(Path(__file__).resolve().parents[1]/"data/runways.json",path)
        import app

        server = make_server("127.0.0.1",0,app.app,threaded=True)
        thread = Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            exercise(app,f"http://127.0.0.1:{server.server_port}")
            print("ok UTC Today’s Ops, schedule filters, stale requests, sorting, page size, planning and mobile Chromium")
        finally:
            server.shutdown()
            thread.join()
