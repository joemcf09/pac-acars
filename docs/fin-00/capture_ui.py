"""Capture Finance screenshots from an isolated, synthetic PAC test site."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[2]
SECTIONS = ("overview", "statements", "fleet", "network", "commercial", "costs", "trends", "scenario", "ledger")
PASSWORD = "Synthetic-Finance-Capture-2026"


def seed(a, now):
    a.save_json(a.SETTINGS_PATH, {**a.settings(), "starting_capital": 96845000, "acmi_enabled": True})
    with closing(a.db()) as con, con:
        con.execute("UPDATE pilots SET name=? WHERE id='PAC0001'", ("Finance Demo",))
        tails = (
            ("N761PA", "B763F", "KCVG", "KSEA", 289000, 174000),
            ("N772PA", "B77F", "KORD", "PANC", 387000, 227000),
            ("N843PA", "B748F", "KLAX", "PHNL", 298000, 322000),
            ("N624PA", "MD11F", "KMIA", "KJFK", 233000, 201000),
            ("N305PA", "A306F", "KCVG", "KDEN", 153000, 181000),
            ("N796PA", "B738F", "KSEA", "KPDX", 97000, 78500),
        )
        for i, (reg, model, origin, destination, revenue, cost) in enumerate(tails, 1):
            asset = f"synthetic-asset-{i}"
            if i != 5:
                con.execute("""INSERT INTO airframes(reg,type,location,status,asset_id,fuel_onboard_lbs,
                    fuel_value_usd,fuel_continuity,fuel_updated_at) VALUES(?,?,?, ?,?,5200,2650,1,?)""",
                            (reg, model, origin, "Maintenance" if i == 3 else "Available", asset, now.timestamp()))
            for n in range(42):
                filed = (now - timedelta(days=n * 13 + i * 0.18, hours=n % 9)).timestamp()
                earned = 0 if i == 3 and n % 6 == 0 else revenue + n % 4 * 4200
                expense = cost + n % 3 * 8250
                detail = json.dumps({"economics": {
                    "operating_terms": {"ownership": "leased" if i in (3, 5) else "owned",
                                        "aircraft": {"max_payload_lbs": 175000 - i * 16000}},
                    "costs": {"fuel": int(expense * .37), "crew": int(expense * .17),
                              "maintenance": int(expense * .21), "ownership": int(expense * .10),
                              "landing_fees": int(expense * .065), "handling": int(expense * .065),
                              "navigation": int(expense * .02)}}})
                con.execute("""INSERT INTO pireps(filed_at,pilot_id,asset_id,airframe,aircraft,dep,arr,category,
                    mission_id,block_min,distance_nm,fuel_used_lbs,payload_lbs,revenue,cost,profit,status,review_status,
                    demo,detail,score,flight_number)
                    VALUES(?,'PAC0001',?,?,?,?,?,?,?, ?,?,?,?,?,?,?,'Delivered','Accepted',0,?,93,?)""",
                            (filed, asset, reg, model, origin, destination, "Charter" if i == 5 else "Scheduled",
                             f"synthetic-{i}-{n}", 75 + i * 28 + n % 25, 390 + i * 330, 9200 + i * 2400,
                             115000 - i * 14800 - (n % 4) * 1800, earned, expense, earned - expense,
                             detail, f"PAC{n + 1:03}"))
        kinds = (("lease", -18250.50), ("insurance_settlement", 12499.25), ("aog_repair", -9440),
                 ("aircraft_purchase", -3800000), ("aircraft_sale", 792000), ("hub_station", -32500))
        for n in range(62):
            kind, amount = kinds[n % len(kinds)] if n < 8 else kinds[n % 3]
            con.execute("INSERT INTO company_ledger(time,kind,amount) VALUES(?,?,?)",
                        ((now - timedelta(hours=n * 4)).timestamp(), kind, amount))
        for i, (code, name, target, rate) in enumerate((
                ("NSE", "NorthStar Express", 13500, 1175000), ("PAF", "Pacific Air Freight", 7200, 925000),
                ("HOC", "Horizon Oceanic Cargo", 9600, 1128500)), 1):
            cid, key = f"capture-customer-{i}", f"capture-contract-{i}"
            start, stop = int((now - timedelta(days=160)).timestamp()), int((now + timedelta(days=i * 56)).timestamp())
            con.execute("INSERT INTO acmi_customers(id,code,name) VALUES(?,?,?)", (cid, code, name))
            con.execute("""INSERT INTO acmi_contracts(id,customer_id,name,starts_at,ends_at,base)
                VALUES(?,?,?,?,?,'KCVG')""", (key, cid, ("Overnight parcel network", "Pacific linehaul",
                                                       "Transcontinental capacity")[i-1], start, stop))
            con.execute("""INSERT INTO acmi_contract_terms(contract_id,version,effective_at,eligible_types,cost_policy)
                VALUES(?,1,?,'["B763F"]','{"fuel":"customer","crew":"pac"}')""", (key, start))
            con.execute("INSERT INTO acmi_tiers VALUES (?,1,1,'Core',?,?)", (key, target, rate))
            con.execute("INSERT INTO acmi_routes VALUES (?,'east','KCVG','KSEA','EX1',90,NULL)", (key,))
            con.execute("INSERT INTO acmi_tier_routes VALUES (?,1,1,'east',1,31,0,1440)", (key,))
            con.execute("UPDATE acmi_contracts SET status='awarded',current_version=1,current_tier=1 WHERE id=?", (key,))


def check_layout(page, section, width, height, theme):
    """Reflow the loaded report in both themes without requesting any new data."""
    for palette in ("light", "dark"):
        page.evaluate("(value) => {localStorage.setItem('pac-theme', value); applyTheme();}", palette)
        for candidate in (2560, 1440, 1100, 820, 390):
            page.set_viewport_size({"width": candidate, "height": height})
            metrics = page.evaluate("""() => {
                const root = document.querySelector('.finance-center');
                return {page: document.documentElement.scrollWidth,
                        overflow: root.scrollWidth - root.clientWidth,
                        cramped: Array.from(root.querySelectorAll('.finance-kpi strong'))
                          .some(value => value.clientWidth && value.scrollWidth > value.clientWidth + 1)};
            }""")
            assert metrics["page"] <= candidate + 1 and metrics["overflow"] <= 1 and not metrics["cramped"], (
                section, palette, candidate, metrics)
    page.set_viewport_size({"width": width, "height": height})
    page.evaluate("(value) => {localStorage.setItem('pac-theme', value); applyTheme();}", theme)


def capture(target, width, height, theme, verify_layout):
    sys.path.insert(0, str(ROOT))
    import app as a

    now = datetime.now(timezone.utc)
    client = a.app.test_client()
    assert client.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
    a.save_json(a.PROFILE_PATH, {**a.load_profile("PAC0001"), "name": "Finance Demo",
                                 "photo": "/static/pilot-photo-default.svg"})
    seed(a, now)
    server = make_server("127.0.0.1", 0, a.app, threaded=True)
    Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    counts = []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(base_url=url, viewport={"width": width, "height": height},
                                          color_scheme=theme, device_scale_factor=1)
            context.add_init_script(f"localStorage.setItem('pac-theme', '{theme}');")
            context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
            assert context.request.post("/api/auth/login", data={"pilot_id": "PAC0001", "password": PASSWORD}).ok
            page = context.new_page()
            errors = []
            page.on("pageerror", errors.append)
            page.on("response", lambda res: counts.append(res) if "/api/staff/finance/" in res.url else None)
            page.goto("/#staff", wait_until="load")
            expect(page.locator("#staffRoot h1")).to_have_text("Staff", timeout=30000)
            if page.locator("#consentOk").is_visible():
                page.locator("#consentOk").click()
            page.locator('[data-sg="Company"]').click()
            for section in SECTIONS:
                button = page.locator(f'[data-fin-report="{section}"]')
                if section == "overview":
                    button = page.locator('[data-st="finance"]')
                if section == "scenario":
                    button.click()
                    page.locator('select[name="mode"]').select_option("fleet")
                    page.locator('input[name="capital_outlay"]').fill("1500000")
                    page.locator('input[name="lease_cost"]').fill("180000")
                    button = page.get_by_role("button", name="Calculate", exact=True)
                with page.expect_response(lambda response: f"/api/staff/finance/{section}?" in response.url) as pending:
                    button.click()
                assert pending.value.ok, (section, pending.value.status, pending.value.text())
                if section == "scenario":
                    expect(page.locator("[data-scenario-result] table").first).to_be_visible()
                else:
                    expect(page.locator("[data-fin-interval]")).to_contain_text(str(now.year))
                if verify_layout:
                    check_layout(page, section, width, height, theme)
                page.evaluate("window.scrollTo(0,0)")
                page.evaluate("document.fonts.ready")
                page.screenshot(path=str(target / f"{section}.jpg"), quality=75, animations="disabled")
                render = None
                if section != "scenario":
                    render = page.evaluate("""({section, report, url}) => {
                        const query = new URL(url).searchParams;
                        const samples = Array.from({length: 31}, () => {
                            const start = performance.now();
                            const template = document.createElement('template');
                            template.innerHTML = financeBody(section, report, query);
                            return performance.now() - start;
                        }).slice(1).sort((a, b) => a - b);
                        return {p50_ms: samples[14], p95_ms: samples[28]};
                    }""", {"section": section, "report": pending.value.json(), "url": pending.value.url})
                print(json.dumps({"report": section, "payload_bytes": len(pending.value.body()), "render": render}), flush=True)
            assert not errors, errors
            assert len(counts) == len(SECTIONS), [item.url for item in counts]
            browser.close()
    finally:
        server.shutdown()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--width", type=int, default=1440)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--theme", choices=("light", "dark"), default="light")
    parser.add_argument("--staging-banner", action="store_true")
    parser.add_argument("--verify-layout", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pac-finance-capture-") as temp:
        shutil.copy2(ROOT / "data" / "runways.json", temp)
        os.environ["PAC_DATA_DIR"] = temp
        os.environ["PAC_STAGING"] = "1" if args.staging_banner else "0"
        capture(args.output, args.width, args.height, args.theme, args.verify_layout)


if __name__ == "__main__":
    main()
