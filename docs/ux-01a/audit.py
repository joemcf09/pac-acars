"""Capture a synthetic Staff layout, destination and performance audit for a selected checkout."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import resource
import shutil
import sqlite3
from statistics import median
import subprocess
import sys
import tempfile
from threading import Thread
from time import perf_counter

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import WSGIRequestHandler, make_server


PASSWORD = "Synthetic-Staff-UX01A-Audit"
VIEWPORTS = ((1280, 720), (1440, 900), (1920, 1080), (2560, 1440),
             (3840, 1080), (3840, 2160), (768, 1024), (390, 844))
PAGES = {
    "features": ".staff-features", "site": "#siteForm", "reviews": ".q-item",
    "programmes": ".programme-table-wrap", "airframes": ".airframe-table-wrap",
    "shopadmin": ".shop-management", "schedules": ".soc", "finance": ".finance-center",
}
SCOPED = ("creative", "commercial", "dir_ops", "fleet_mgr", "livery_mgr", "academy_director")
expect.set_options(timeout=30000)


class QuietRequests(WSGIRequestHandler):
    def log(self, *_args):
        pass


def run(checkout, data, output, sample_count, performance_only=False):
    os.environ.update(PAC_DATA_DIR=str(data), PAC_STAGING="1")
    os.chdir(checkout)
    shutil.copy2(checkout / "data/runways.json", data)
    sys.path[:0] = [str(checkout), str(checkout / "docs/fin-00")]
    import app as pac
    import auth
    import company
    import relief
    import weather
    from flask import has_request_context
    from capture_ui import seed

    relief.fetch_gdacs = lambda *_: []
    weather.metars = lambda *_, **__: {}
    owner = pac.app.test_client()
    assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
    seed(pac, datetime.now(timezone.utc))
    with closing(pac.db()) as con, con:
        con.execute("UPDATE pilots SET name='Synthetic PAC Operator' WHERE id='PAC0001'")
        con.execute("UPDATE pireps SET review_status='Pending' WHERE id=(SELECT id FROM pireps ORDER BY filed_at DESC LIMIT 1)")
        con.executemany("INSERT INTO pilots(id,name,status,hub,checkride) VALUES (?,?,'Active','KCVG','Passed')",
                        [(f"PAC{i:04}", f"Synthetic Pilot {i}") for i in range(1000, 1050)])
        con.executemany("""INSERT INTO airframes(reg,type,location,status,hours,cycles)
                        VALUES (?, 'B738F','KCVG','Available',100,15)""", [(f"N9{i:03}",) for i in range(60)])
        con.execute("INSERT INTO pilots(id,name,status) VALUES ('PAC0002','Synthetic Scoped Staff','Active')")
        con.execute("INSERT INTO pilots(id,name,status) VALUES ('PAC0003','Synthetic Site Administrator','Active')")
        for role in SCOPED:
            company.assign(con, "PAC0002", role)
    auth._set_password("PAC0002", PASSWORD)
    auth._set_password("PAC0003", PASSWORD)
    headers = {"X-Role-CSRF": owner.get("/api/staff/roles").json["csrf_token"]}
    revision = owner.get("/api/staff/roles/access/PAC0003").json["authority_revision"]
    assert owner.post("/api/staff/roles/authority", headers=headers,
                      json={"pilot_id": "PAC0003", "staff": True, "revision": revision,
                            "confirmed": True, "reason": "Synthetic layout audit"}).status_code == 200

    statements = []
    connect = sqlite3.connect

    def traced_connect(*args, **kwargs):
        con = connect(*args, **kwargs)
        con.set_trace_callback(lambda sql: statements.append(sql) if has_request_context() else None)
        return con

    sqlite3.connect = traced_connect
    server = make_server("127.0.0.1", 0, pac.app, threaded=True, request_handler=QuietRequests)
    Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    findings = {"base": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                "destinations": [], "viewports": [], "performance": {}}
    samples = {}

    def summarize():
        findings["performance"] = {entry: {key: median(row[key] for row in rows) for key in rows[0]}
                                   for entry, rows in samples.items()}
        findings["app_process_peak_rss_mib"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
        findings["browser_errors"] = sorted(set(errors))
        findings["http_errors"] = sorted(set(failed))
        return findings

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()

            def sign_in(pilot):
                context = browser.new_context(base_url=url, viewport={"width": 1440, "height": 900}, device_scale_factor=1)
                context.add_init_script("localStorage.setItem('pac-consent','1')")
                context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
                assert context.request.post("/api/auth/login", data={"pilot_id": pilot, "password": PASSWORD}).ok
                return context

            context = sign_in("PAC0001")
            page = context.new_page()
            page.set_default_timeout(12000)
            api, errors, failed = [], [], []
            page.on("request", lambda req: api.append(req.url.removeprefix(url)) if req.url.startswith(url + "/api/") else None)
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("response", lambda response: failed.append((response.status, response.url.removeprefix(url)))
                    if response.status >= 400 and response.url.startswith(url + "/api/") else None)
            cdp = context.new_cdp_session(page)
            cdp.send("Performance.enable")

            def ready(entry):
                expect(page.locator("#staffNav [aria-current=page]")).to_have_attribute("data-st", entry)
                expect(page.locator(PAGES.get(entry, "#staffBody > :visible")).first).to_be_visible()
                page.wait_for_function(r"!/^Loading[^\n]*…$/.test(document.querySelector('#staffBody').innerText.trim())")

            def open_page(entry, initial=False):
                if initial:
                    if page.url == url + "/#staff/" + entry:
                        page.reload()
                    else:
                        page.goto("/#staff/" + entry)
                elif page.url.split("#")[-1] != "staff/" + entry:
                    page.evaluate("entry => location.hash = 'staff/' + entry", entry)
                ready(entry)

            def toggle(opened):
                button = page.locator(".staff-menu-toggle")
                if (button.get_attribute("aria-expanded") == "true") != opened:
                    button.click()
                (expect(page.locator("#staffNav")).to_be_visible() if opened else
                 expect(page.locator("#staffNav")).to_be_hidden())

            def measure(entry, initial=False):
                page.wait_for_load_state("networkidle")
                statements.clear()
                api.clear()
                start = perf_counter()
                open_page(entry, initial)
                visible_ms = (perf_counter() - start) * 1000
                page.wait_for_load_state("networkidle")
                cdp.send("HeapProfiler.collectGarbage")
                resources = {item["name"]: item["value"] for item in cdp.send("Performance.getMetrics")["metrics"]}
                return {"visible_ms": round(visible_ms), "api": len(api), "sql": len(statements),
                        "dom_nodes": resources.get("Nodes"), "js_heap_mib": round(resources.get("JSHeapUsedSize", 0) / 2**20, 2)}

            for i in range(sample_count + 1):
                initial = measure("reviews", initial=True)
                if i:
                    samples.setdefault("Initial Staff and PIREP Review", []).append(initial)
                for entry in ("features", "site", "programmes", "airframes", "finance", "reviews"):
                    measurements = measure(entry)
                    if i:
                        samples.setdefault(entry, []).append(measurements)
            if performance_only:
                browser.close()
                return summarize()

            def metrics(root="#staffBody"):
                return page.evaluate(r"""selector => {
                    const body = document.querySelector(selector);
                    const right = body.getBoundingClientRect().right;
                    const spill = [...body.querySelectorAll('*')].filter(element => {
                        const bounds = element.getBoundingClientRect();
                        if (!bounds.width || bounds.right <= right + 2 || getComputedStyle(element).position === 'fixed') return false;
                        for (let parent = element.parentElement; parent && parent !== body; parent = parent.parentElement) {
                            if (['auto','scroll','hidden','clip'].includes(getComputedStyle(parent).overflowX)) return false;
                        }
                        return true;
                    }).slice(0, 6).map(node => node.tagName.toLowerCase() + (node.id ? '#' + node.id : '') +
                        (typeof node.className === 'string' && node.className ? '.' + node.className.trim().replace(/\s+/g,'.') : ''));
                    return {width: body.clientWidth, overflow: body.scrollWidth - body.clientWidth,
                        documentOverflow: document.documentElement.scrollWidth - innerWidth, spill};
                }""", root)

            def capture(entry, width, height, mode):
                if entry == "site":
                    page.locator("#siteForm").evaluate("""form => {
                        const top = form.getBoundingClientRect().top;
                        if (top > innerHeight / 2) window.scrollBy(0, top - 155);
                    }""")
                else:
                    page.evaluate("window.scrollTo(0, 0)")
                page.screenshot(path=output / f"{entry}-{width}x{height}-{mode}.jpg", type="jpeg",
                                quality=79, animations="disabled")

            for width, height in VIEWPORTS:
                page.set_viewport_size({"width": width, "height": height})
                for entry in PAGES:
                    open_page(entry)
                    for expanded in (True, False):
                        toggle(expanded)
                        report = {"entry": entry, "viewport": [width, height], "expanded": expanded, **metrics()}
                        if entry == "site":
                            report["formWidth"] = page.locator("#siteForm").evaluate("form => form.clientWidth")
                        if entry == "programmes":
                            report["routeVisible"] = page.locator(".programme-table-wrap tbody tr").first.locator("td").nth(2).is_visible()
                        findings["viewports"].append(report)
                        if (width, height) in ((1440, 900), (390, 844)) or (entry == "reviews" and width == 3840):
                            capture(entry, width, height, "expanded" if expanded else "collapsed")

            page.set_viewport_size({"width": 1440, "height": 900})
            for pilot, label in (("PAC0001", "CEO and Site Administrator"), ("PAC0002", "Scoped Staff")):
                if pilot == "PAC0002":
                    context.close()
                    context = sign_in(pilot)
                    page = context.new_page()
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.goto("/#staff")
                    expect(page.locator("#staffBody > :visible").first).to_be_visible()
                else:
                    open_page("features")
                entries = page.evaluate("staffWorkspaceEntries().filter(item => item.visible()).map(({id,label,target}) => ({id,label,target}))")
                for entry in entries:
                    if pilot == "PAC0002" and not entry.get("target") and entry["id"] != "recs":
                        continue
                    try:
                        if entry.get("target"):
                            open_page("reviews" if pilot == "PAC0001" else "recs", initial=True)
                            toggle(True)
                            link = page.locator(f"#staffNav [data-st={entry['id']}]")
                            if not link.is_visible():
                                link.locator("xpath=ancestor::section[1]").locator("[data-staff-group]").click()
                            link.click()
                            target = "#view-" + entry["target"]
                            expect(page.locator(target)).to_be_visible()
                            page.wait_for_load_state("networkidle")
                            expanded = metrics(target)
                            page.go_back()
                            ready("reviews" if pilot == "PAC0001" else "recs")
                            toggle(False)
                            page.go_forward()
                            expect(page.locator(target)).to_be_visible()
                            page.wait_for_load_state("networkidle")
                            collapsed = metrics(target)
                        else:
                            open_page(entry["id"])
                            page.wait_for_load_state("networkidle")
                            toggle(True)
                            expanded = metrics()
                            toggle(False)
                            collapsed = metrics()
                        findings["destinations"].append({**entry, "account": label, "expanded": expanded, "collapsed": collapsed})
                    except Exception as error:
                        findings["destinations"].append({**entry, "account": label, "error": str(error).splitlines()[:6]})
                        page.goto("/#staff")
            context.close()

            context = sign_in("PAC0003")
            page = context.new_page()
            open_page("features", initial=True)
            acmi = page.get_by_role("heading", name="ACMI contract administration", exact=True)
            acmi.evaluate("heading => heading.parentElement.parentElement.scrollIntoView({block:'center'})")
            page.screenshot(path=output / "acmi-site-administrator-1440x900.jpg", type="jpeg", quality=85)
            review = page.get_by_role("button", name="Disable administration", exact=True)
            if review.count():
                review.click()
                expect(page.get_by_role("dialog")).to_be_visible()
                page.screenshot(path=output / "acmi-confirmation-1440x900.jpg", type="jpeg", quality=85)
                page.get_by_role("button", name="Cancel", exact=True).click()
            page.evaluate("localStorage.setItem('pac-theme', 'dark'); applyTheme()")
            open_page("programmes")
            capture("programmes", 1440, 900, "dark")
            context.close()
            browser.close()
    finally:
        server.shutdown()
        sqlite3.connect = connect

    return summarize()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--samples", type=int, default=3)
    parser.add_argument("--performance-only", action="store_true")
    args = parser.parse_args()
    assert args.samples > 0
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pac-ux01a-audit-") as directory:
        result = run(args.checkout.resolve(), Path(directory), output, args.samples, args.performance_only)
        (output / "audit.json").write_text(json.dumps(result, indent=2) + "\n")
