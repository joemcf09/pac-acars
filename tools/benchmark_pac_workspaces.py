"""Measure actual PAC workspace interactions in Chromium on matched synthetic data."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from threading import Event
import time
from unittest.mock import patch

from playwright.sync_api import Error, expect, sync_playwright

from benchmark_pac_browser import website
from pac_opt_operations import check
import pac_opt_fixture

PASSWORD = "PAC synthetic browser benchmark 243"
ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def background(app, otto, arrival, enabled):
    """Run ordinary PAC worker calls alongside paced reads by synthetic signed-in users."""
    stop = Event()
    counts = Counter()
    if not enabled:
        yield counts
        return

    report_paths = ("/api/live", "/api/pilot/dashboard", "/api/staff/cargo-stock", "/api/public/roster")

    def viewer(index):
        client = app.app.test_client()
        with client.session_transaction() as session:
            session["pid"] = "PAC0001"
        iteration = index
        while not stop.is_set():
            response = client.get(report_paths[iteration % len(report_paths)])
            counts[f"report_http_{response.status_code}"] += 1
            iteration += 1
            stop.wait(1)

    def workers():
        import schedules

        while not stop.is_set():
            try:
                moved, failed = otto.advance(app.db, app.app.logger, clock=lambda: arrival)
                counts["otto_transitions"] += moved
                counts["otto_retry_failures"] += failed
                schedules.maintain_timetable(app.db, logger=app.app.logger)
                app.maintain_dated_bookings()
                stock = app.stock_cargo_orders(background=True)
                counts["stock_created"] += (stock or {}).get("created", 0)
                counts["worker_cycles"] += 1
            except sqlite3.OperationalError as exc:
                if ((getattr(exc, "sqlite_errorcode", 0) or 0) & 255) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    raise
                counts["worker_sqlite_busy"] += 1
            stop.wait(15)

    with ThreadPoolExecutor(7) as pool:
        running = [pool.submit(viewer, i) for i in range(6)] + [pool.submit(workers)]
        try:
            yield counts
        finally:
            stop.set()
            for task in running:
                task.result()


def install_fixture(app, checkout, epoch):
    import sys
    sys.path.insert(0, str(checkout / "tests"))
    import otto
    from otto_fixtures import dispatch_body, policy, stock, submit

    pac_opt_fixture.EPOCH = epoch
    pac_opt_fixture.seed(app, 20000, 5000)
    with closing(app.db()) as con, con:
        con.execute("UPDATE pireps SET pilot_id='PAC0001' WHERE id%64=1")
    site = app.app.test_client()
    check(site.post("/api/auth/login", json={"pilot_id": "PAC0001", "password": PASSWORD}))
    check(site.post("/api/settings", json={"enforce_ranks": False, "enforce_pilot_location": False,
                                          "require_type_ratings": False, "require_release_signature": False}))
    now = int(time.time())
    frames = stock(app, 5, now=now)
    booking = stock(app, 1, now=now, origin="KCVG", destination="KCLT", aircraft="B738F")[0]
    picker = stock(app, 1, now=now, origin="YPAD", destination="YSCB", aircraft="MD11F")[0]
    confirmation = policy(site, True, 5)
    departure = datetime.fromtimestamp(now+900, timezone.utc).isoformat()
    for frame in frames:
        submit(site, confirmation, dispatch_body("PAC7001", frame, departure=departure))
    with closing(app.db()) as con:
        due = con.execute("SELECT MAX(out_at) FROM otto_flights WHERE status='Committed'").fetchone()[0] + 1
    progressed = otto.advance(app.db, app.app.logger, clock=lambda: due)
    assert progressed == (5, 0), progressed
    with closing(app.db()) as con:
        arrival = con.execute("SELECT MAX(in_at) FROM otto_flights WHERE status='Enroute'").fetchone()[0] + 120
    return otto, arrival, booking, picker


def measure(page, act, ready, *, new_document=False):
    if not new_document:
        page.evaluate("performance.clearResourceTimings()")
    started = time.perf_counter()
    result = {}
    try:
        act()
        ready()
        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        result["usable_ms"] = round((time.perf_counter()-started)*1000, 2)
    except (Error, AssertionError) as exc:
        result["error"] = str(exc).splitlines()[0]
    return result | page.evaluate("""() => {
      const resources = performance.getEntriesByType('resource').filter(r => r.name.startsWith(location.origin + '/'));
      const apis = resources.filter(r => new URL(r.name).pathname.startsWith('/api/'));
      const navigation = performance.getEntriesByType('navigation')[0];
      return {local_requests: resources.length, transfer_bytes: resources.reduce((n,r) => n+r.transferSize,0),
              api: apis.map(r => [new URL(r.name).pathname, Math.round(r.duration*100)/100, r.responseStatus]),
              document_dcl_ms: navigation ? Math.round(navigation.domContentLoadedEventEnd*100)/100 : null,
              document_bytes: navigation?.transferSize ?? null};
    }""")


def exercise(browser, origin, frame, cargo_frame, take_booking, *, spot_check=False):
    with browser.new_context(base_url=origin, viewport={"width": 1366, "height": 900}, timezone_id="UTC") as context:
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin + "/") else route.abort())
        context.add_init_script("localStorage.setItem('pac-consent','1')")
        response = context.request.post("/api/auth/login", data={"pilot_id": "PAC0001", "password": PASSWORD})
        assert response.ok
        page = context.new_page()
        page.set_default_timeout(9000)
        errors = []
        console_errors = Counter()
        page.on("pageerror", lambda error: errors.append(str(error).splitlines()[0]))
        page.on("console", lambda message: console_errors.update([message.text]) if message.type == "error"
                and message.location.get("url", "").startswith(origin + "/") else None)
        results = {}

        def visible(selector):
            return lambda: page.locator(selector).first.wait_for(state="visible", timeout=9000)

        def go(name, route, ready, *, cold=False):
            if cold:
                results[name] = measure(page, lambda: page.goto(f"/?workspace_benchmark={name}#{route}",
                                                                 wait_until="domcontentloaded"),
                                        ready, new_document=True)
            else:
                results[name] = measure(page, lambda: page.evaluate("hash => location.hash=hash", route), ready)

        def dashboard_ready():
            expect(page.locator("#nmdStatus")).to_have_text("Snapshot ready.", timeout=9000)
            visible("#nmdResults .nmd-section")()

        go("home_cold_document", "home", visible("#homeRoot .hero"), cold=True)
        go("live_map", "live", lambda: page.wait_for_function("S.live?.parkedAt && !S.live.parkedBusy", timeout=9000))
        if spot_check:
            go("cargo_operations", "cargo", visible("#cargoList tr"))
            go("staff_finance", "staff/finance", visible("[data-fin-results] .fin-table, [data-fin-results] .finance-kpi"))
            go("network_dashboard", "staff/networkdashboard", dashboard_ready)
            return {"steps": results, "javascript_errors": errors, "local_console_errors": dict(console_errors)}
        go("pilot_dashboard", "dashboard", visible(".brief-overview"))
        results["pilot_manual_refresh"] = measure(page, lambda: page.locator("[data-brief-refresh]").click(), visible(".brief-overview"))
        started = time.perf_counter()
        booking = take_booking(context.request, frame)
        results["booking_submit"] = {"usable_ms": round((time.perf_counter()-started)*1000, 2)}
        try:
            # The normal bootstrap reload observes the booking made just above.
            go("my_bids", "bids", visible("#bidsRoot .bid-card"), cold=True)
            go("network_dashboard", "staff/networkdashboard", dashboard_ready)
            results["network_manual_refresh"] = measure(page, lambda: page.locator("#nmdRefresh").click(), dashboard_ready)
            results["network_90_day_filter"] = measure(page, lambda: page.locator("#nmdPeriod").select_option("90"), dashboard_ready)
            go("soc_schedules", "staff/schedules", visible("[data-soc-panel]:not([aria-busy]) > *"))
            results["soc_network_health"] = measure(page, lambda: page.get_by_role("button", name="Network Health", exact=True).click(),
                                                    visible("[data-network-report] table, [data-network-report] .soc-network-metrics"))
            go("fleet_airframes", "staff/airframes", visible("#staffBody tr[data-reg]"))
            results["fleet_search"] = measure(page, lambda: page.get_by_role("searchbox", name="Search aircraft").fill(frame[0]),
                                              visible(f"#staffBody tr[data-reg='{frame[0]}']"))
            go("maintenance", "staff/mx", visible("#staffBody .fleet-guidance"))
            go("cargo_operations", "cargo", visible("#cargoList tr"))
            results["cargo_pagination"] = measure(page, lambda: page.get_by_role("button", name="Next", exact=True).click(),
                                                 lambda: expect(page.locator("#cargoPages")).to_contain_text("Page 2 of"))
            go("cargo_demand", "staff/cargostock", visible(".cargo-management .cargo-panel > *"))
            page.get_by_role("button", name="Demand Explorer", exact=True).click()
            results["cargo_demand_compare"] = measure(page, lambda: page.get_by_role("button", name="Compare demand").click(),
                                                       visible("#cargoDemandResult h4"))
            go("otto_workspace", "staff/otto", lambda: page.get_by_role("button", name="Dispatch Flight").wait_for())
            page.get_by_role("button", name="Dispatch Flight").click()
            page.get_by_label("Dispatch mode").select_option("positioning")
            page.get_by_label("Aircraft", exact=True).select_option(cargo_frame[0])
            page.get_by_label("Loading mode").select_option("commercial")
            page.get_by_label("Destination airport").fill("YSCB")
            results["otto_cargo_selection"] = measure(page, lambda: page.get_by_role("button", name="Load available cargo").click(),
                                                       lambda: page.get_by_label(f"Select AWB {cargo_frame[2]}").wait_for())
        finally:
            response = context.request.delete("/api/booking", data={"requested_at": booking["requested_at"]})
            assert response.ok, response.text()
        go("staff_finance", "staff/finance", visible("[data-fin-results] .fin-table, [data-fin-results] .finance-kpi"))
        go("public_roster", "roster", visible("#rosterRoot table tbody tr"))
        go("pirep_history", "logbook", visible("#view-logbook table tbody tr"))
        go("home_warm_navigation", "home", visible("#homeRoot .hero"))
        return {"steps": results, "javascript_errors": errors, "local_console_errors": dict(console_errors)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--epoch", type=int, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--loaded", action="store_true")
    parser.add_argument("--spot-check", action="store_true", help="Repeat the loaded landing, map, cargo and report entry points")
    options = parser.parse_args()
    checkout = options.checkout.resolve()
    for key in tuple(os.environ):
        if key.startswith("PAC_"):
            del os.environ[key]
    def local_only(connect):
        def guarded(sock, address):
            if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1"):
                raise OSError("PAC browser benchmark uses loopback only")
            return connect(sock, address)
        return guarded

    def take_booking(client, frame):
        response = client.post("/api/booking", data={"mission_id": "PAC1022", "aircraft": "B738F",
                               "airframe": frame[0], "cargo_transfer_ids": [frame[1]], "ofp": {"payload_lbs": 4000}})
        assert response.ok, response.text()
        return response.json()

    with (TemporaryDirectory(prefix="pac-opt-workspace-") as data,
          patch.object(socket.socket, "connect", local_only(socket.socket.connect)),
          patch.object(socket.socket, "connect_ex", local_only(socket.socket.connect_ex)),
          website(checkout, data) as origin):
        import app
        otto, arrival, booking, picker = install_fixture(app, checkout, options.epoch)
        with (sync_playwright() as pw, pw.chromium.launch() as browser,
              background(app, otto, arrival, options.loaded) as counts):
            samples = []
            for index in range(options.repeats):
                sample = exercise(browser, origin, booking, picker, take_booking, spot_check=options.spot_check)
                samples.append(sample)
                print(index + 1, [(key, value.get("usable_ms", value.get("error")))
                                  for key, value in sample["steps"].items()], flush=True)
        result = {"revision": subprocess.check_output(["git", "-C", str(checkout), "rev-parse", "HEAD"], text=True).strip(),
                  "chromium": browser.version, "loaded": options.loaded, "epoch": options.epoch,
                  "viewport": [1366, 900], "cpu_affinity": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
                  "background": dict(counts), "samples": samples}
    options.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
