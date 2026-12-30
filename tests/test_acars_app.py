"""PAC ACARS app stress test.

Runs the PAC website and the ACARS app, flies a demo flight, and presses every
button and feature in the app's window (in a real browser) while the weather
service is deliberately slow and failing. Fails if any action takes longer than
1.5 s to answer, if the window stops updating for more than 2.5 s, or if a
dispatch message doesn't get its reply.

Needs Playwright:  pip install playwright && playwright install chromium
Run from the ACARS folder:   python tests/test_acars_app.py
"""
import asyncio
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
failures = []


def check(name, cond, detail=""):
    print(f"  {'ok ' if cond else 'FAIL'} {name}{'' if cond else ' · ' + str(detail)}")
    if not cond:
        failures.append(f"{name}: {detail}")


import http.cookiejar  # noqa: E402
OPENER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def sign_in_and_key():
    """Fresh test site: set the founder's password, sign in, and give the ACARS app a key (in its config)."""
    def post(path, body):
        req = urllib.request.Request(f"http://127.0.0.1:5050{path}", method="POST", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        return json.loads(OPENER.open(req, timeout=10).read())
    try:
        post("/api/auth/setup", {"password": "test-password-123"})
    except urllib.error.HTTPError:
        post("/api/auth/login", {"pilot_id": "PAC0001", "password": "test-password-123"})
    key = post("/api/auth/token", {"pilot_id": "PAC0001", "password": "test-password-123", "label": "test"})["token"]
    cfg = Path("acars_client/config.json")
    c = json.loads(cfg.read_text()) if cfg.exists() else {}
    import re as _re  # the "What's new" dialog only shows after an update: mark this version as seen so it stays out of the way
    ver = _re.search(r'^VERSION = "([^"]+)"', Path("acars_client/client.py").read_text(), _re.M).group(1)
    c.update(token=key, pilot={"id": "PAC0001", "name": "Test"}, seen_version=ver)
    cfg.write_text(json.dumps(c))


def call(port, method, path, body=None, timeout=10, *, headers=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    t = time.time()
    try:
        with (OPENER.open(req, timeout=timeout) if port == 5050 else urllib.request.urlopen(req, timeout=timeout)) as r:
            return r.status, json.loads(r.read() or b"{}"), time.time() - t
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}"), time.time() - t


# the ACARS app with a weather service that takes 12 s and then fails
SLOW_APP = r'''
import sys, time, tempfile
from pathlib import Path
sys.path.insert(0, "acars_client"); sys.path.insert(0, ".")
import weather
def slow_metars(ids, *a, **k):
    time.sleep(12)
    raise weather.WeatherError("weather service timed out (test)")
weather.metars = slow_metars
import client
client.COMPANY_OUTBOX_PATH = Path(tempfile.gettempdir()) / "acars-app-test-outbox.json"
client.main()
'''


def wait_free(port, secs=15):
    """Wait until nothing listens on the port (a previous run may still be shutting down)."""
    import socket
    for _ in range(secs * 4):
        with socket.socket() as sk:
            if sk.connect_ex(("127.0.0.1", port)) != 0:
                return True
        time.sleep(0.25)
    return False


def wait_port(port, path="/"):
    for _ in range(60):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=1)
            return True
        except Exception:
            time.sleep(0.5)
    return False


async def ui_test():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 470, "height": 1000})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        # time every request the window makes, and every successful status update
        await pg.add_init_script("""
          window.__calls = []; window.__polls = [];
          const f = window.fetch;
          window.fetch = async (u, o) => { const t = performance.now(); try { const r = await f(u, o);
            const d = performance.now() - t; window.__calls.push([String(u), (o && o.method) || "GET", d, r.status]);
            if (String(u).includes('/api/state') && r.ok) window.__polls.push(Date.now()); return r; }
            catch (e) { window.__calls.push([String(u), (o && o.method) || "GET", performance.now() - t, 0]); throw e; } };
        """)
        await pg.goto("http://127.0.0.1:5070/")
        await pg.wait_for_timeout(2000)
        from tools.uld_packing_comparison import fixture, manifest

        dispatch = manifest(fixture())
        positions = dispatch["positions"]
        gross_payload = dispatch["totals"]["loaded_payload_lbs"]
        load_card = await pg.evaluate("""positions => {
          const card = document.createElement('details');
          card.innerHTML = loadCardHtml({dispatch: {positions}});
          return {summary:card.querySelector('summary').textContent,
                  weights:[...card.querySelectorAll('td.w')].map(cell => Number(cell.textContent.replaceAll(',', '')))};
        }""", positions)
        displayed_weights = sorted(int(unit["loaded_weight_lbs"] + .5) for unit in positions)
        check("cockpit loader uses gross MD-11F position weights", f"{gross_payload:,} lb" in load_card["summary"]
              and sorted(load_card["weights"]) == displayed_weights, load_card)
        old_weight = await pg.evaluate("""() => loadCardHtml({dispatch: {positions: [
          {pos:'M01', unit:'PMC', weight_lbs:83220}]}}).includes('83,220 lb')""")
        check("cockpit loader can still display a historical position weight", old_weight)

        print("\nStarting a demo flight from the window")
        await pg.select_option("#source", "Demo")
        await pg.click("#startBtn")
        await pg.wait_for_timeout(3000)
        check("tracking started", await pg.evaluate("S.status && S.status.tracking === true"))

        print("\nEvery control, while the weather service is slow")
        await pg.click("#wxBtn")                       # the weather service takes 12 s: the button must answer at once
        await pg.wait_for_timeout(300)
        for menu, tab, fill in (("Flight", "delay", {"#f1": "20"}), ("Flight", "divert", {"#f1": "KGSO"}),
                                ("Fuel & cargo", "fuel", {}), ("Flight", "eta", {}),
                                ("Messages", "fault", {"#f2": "APU slow to start"}), ("Messages", "text", {"#f1": "Request stand"})):
            await pg.click(f"[data-mg='{menu}']")
            await pg.click(f"[data-mt='{tab}']")
            for sel, val in fill.items():
                await pg.fill(sel, val)
            await pg.click("#mform button[type=submit]")
            await pg.wait_for_timeout(400)
        await pg.click("#wxBtn")                       # pressed again while the first request is still out
        await pg.click("#msgLight")                    # acknowledge messages
        await pg.click("#compactBtn")                  # compact strip and back
        await pg.wait_for_timeout(1500)
        check("compact mode on", await pg.evaluate("document.body.classList.contains('compact')"))
        await pg.click("#sExpand")
        await pg.wait_for_timeout(1500)
        check("compact mode off", await pg.evaluate("!document.body.classList.contains('compact')"))
        await pg.set_viewport_size({"width": 1280, "height": 800})   # 1.4: the Flight deck layout on a wide window
        await pg.wait_for_timeout(1500)
        deck = await pg.evaluate("""() => ({layout: document.documentElement.dataset.layout,
            cols: getComputedStyle(document.querySelector('#deckCols')).gridTemplateColumns.split(' ').length,
            scroll: document.scrollingElement.scrollHeight - innerHeight,
            strip: !document.querySelector('#deckStrip').classList.contains('hidden'),
            fuel: !document.querySelector('#fuelCard').classList.contains('hidden'),
            mapH: document.querySelector('#map').offsetHeight})""")
        check("the Flight deck is the default: three columns", deck["layout"] == "deck" and deck["cols"] == 3, deck)
        check("everything fits the window (no page scroll)", deck["scroll"] <= 1, deck)
        check("progress bar and fuel panel show while tracking", deck["strip"] and deck["fuel"], deck)
        check("the map grows to fill the middle column", deck["mapH"] > 300, deck)
        await pg.set_viewport_size({"width": 470, "height": 1000})
        await pg.wait_for_timeout(800)
        check("a narrow window falls back to one column", await pg.evaluate("getComputedStyle(document.querySelector('#deckCols')).display") == "contents")
        await pg.click("#settingsCard summary")        # Settings (1.3: in sections)
        await pg.click('.stabs [data-st="alerts"]')
        check("Settings opens one section at a time", await pg.is_visible("#testChime") and not await pg.is_visible("#cfgServer"))
        await pg.click("#testChime")
        await pg.click('.stabs [data-st="look"]')       # 1.3: a theme applies the moment it's picked, and is saved
        await pg.evaluate("document.addEventListener('change', () => window.themeOnChange = document.documentElement.dataset.theme, {once: true})")
        await pg.click('.theme-pick:has(input[value="light"])')
        check("the light theme applies at once", await pg.evaluate("window.themeOnChange") == "light")
        await pg.wait_for_function("document.documentElement.dataset.theme === 'light'")
        await pg.wait_for_timeout(2500)                # a state poll must not switch it back
        check("and stays after the next refresh", await pg.evaluate("document.documentElement.dataset.theme") == "light")
        await pg.click('.theme-pick:has(input[value="dark"])')
        await pg.wait_for_timeout(800)
        check("back to dark", await pg.evaluate("document.documentElement.dataset.theme") == "dark")
        await pg.click("#cfgSave")
        await pg.evaluate("document.querySelector('#ofpCard details summary')?.click()")  # Route, if there's an OFP
        ofp = await pg.query_selector("#ofpBtn")
        if ofp:                                        # the OFP can only change before pushback: disabled once under way
            phase = await pg.evaluate("S.status.phase")
            enabled = await ofp.is_enabled()
            check("Refresh OFP disabled once the flight is under way", enabled == (phase == "PREFLIGHT"), (phase, enabled))
            if enabled:
                await ofp.click()                      # SimBrief isn't configured here: it must fail cleanly and quickly

        print("\nRapid-fire presses: 20 at once")
        t = time.time()
        res = await pg.evaluate("""Promise.all(Array.from({length: 20}, (_, i) => fetch('/api/message', {method: 'POST',
            headers: {'Content-Type': 'application/json'}, body: JSON.stringify({type: i % 2 ? 'eta' : 'fuel'})}).then(r => r.status)))""")
        check("20 simultaneous messages all answered", all(r == 200 for r in res), res)
        check("…within 3 s in total", time.time() - t < 3, f"{time.time() - t:.1f} s")

        print("\nWaiting 16 s for replies and the slow weather to come back")
        await pg.wait_for_timeout(16000)
        log = await pg.evaluate("S.status.messages.map(m => m.text)")
        for word in ("DELAY 20 MIN", "DIVERSION TO KGSO", "FOB", "ETA", "MX CONTROL"):
            check(f"reply in the log: {word}", any(word in m for m in log if m.startswith("PAC OCC")), [m for m in log[-8:]])
        check("slow weather reported in the log, not hanging", any("WX" in m and ("FAILED" in m or "NOT AVAILABLE" in m) for m in log), log[-6:])
        code, attention, _ = call(5050, "GET", "/api/staff/hoppie/audit?source=inbox&attention=1")
        check("native free text reaches the OCC attention queue", code == 200 and any(
            "Request stand" in item["body"] for item in attention.get("rows", [])))

        calls = await pg.evaluate("window.__calls")
        polls = await pg.evaluate("window.__polls")
        slow = [c for c in calls if c[1] == "POST" and c[2] > 1500]
        check("every action answered within 1.5 s", not slow, [(c[0].split('/api/')[-1], round(c[2])) for c in slow])
        gaps = [b_ - a for a, b_ in zip(polls, polls[1:])]
        check("the window kept updating (longest gap under 2.5 s)", gaps and max(gaps) < 2500, f"longest gap {max(gaps) if gaps else None} ms")

        await pg.evaluate("ack()")
        await pg.evaluate("""() => {
            // Count chime requests for this delivery without concurrent recorder uplinks.
            window.__telexChimes = 0;
            chime = () => window.__telexChimes++;
            const paint = render;
            render = () => { seenUplinks = null; paint(); };
        }""")
        _, stations, _ = call(5050, "GET", "/api/staff/hoppie/stations")
        headers = {"X-Hoppie-CSRF": stations["csrf_token"]}
        draft = {"pilot_id": "PAC0001", "booking_at": await pg.evaluate("S.hello.booking.requested_at"),
                 "transport": "native", "message": "Ops telex: Ramp crew is on the way."}
        code, preview, _ = call(5050, "POST", "/api/staff/hoppie/preview", draft, headers=headers)
        assert code == 200, preview
        send = {**draft, "route": preview["route"], "request_id": uuid4().hex, "confirmed": True}
        code, sent, _ = call(5050, "POST", "/api/staff/hoppie/send", send, headers=headers)
        assert code == 200 and sent["status"] == "available", sent
        await pg.wait_for_function("S.printer?.company_unread === 1")
        await pg.wait_for_function("id => prItems.some(item => item.id === id)", arg=sent["id"])
        check("Staff TELEX requests a single chime", await pg.evaluate("window.__telexChimes") == 1,
              await pg.evaluate("window.__telexChimes"))
        check("Staff TELEX lights MSG in full and compact modes",
              await pg.evaluate("['#msgLight', '#sMsg'].every(id => document.querySelector(id).classList.contains('on'))"))
        await pg.evaluate("loadPrinter()")
        check("refetching the same Staff TELEX does not chime again", await pg.evaluate("window.__telexChimes") == 1)
        await pg.click("#msgLight")
        telex = pg.locator(f'#prList [data-id="{sent["id"]}"]')
        check("MSG opens the company printer to the new TELEX", await telex.is_visible()
              and await telex.locator(".pr-text").text_content() == draft["message"].upper())
        await telex.click()
        await pg.wait_for_function("S.printer?.company_unread === 0")
        check("reading the TELEX clears its MSG alert", await pg.evaluate(
            "document.querySelector('#msgLight').classList.contains('on') === Boolean(S.unread)"))
        await telex.get_by_role("button", name="Reply").click()
        await pg.select_option("#quick", "wilco")
        await pg.fill("#f1", "Ready when you are.")
        await pg.click("#mform button[type=submit]")
        await pg.wait_for_function("S.company?.last === 'Sent to OCC for review' && S.company?.queued === 0")
        for _ in range(30):
            code, conversation, _ = call(5050, "GET", "/api/staff/hoppie/audit?source=all&transport=native")
            assert code == 200, conversation
            rows = conversation["rows"]
            staff_item = next(row for row in rows if row["ref"] == sent["id"])
            if staff_item["read_at"]:
                break
            await pg.wait_for_timeout(300)
        pilot_reply = next(row for row in rows if row["reply_to"] == "native:" + sent["id"])
        check("native quick and free-text reply retains the staff message and booking reference",
              pilot_reply["body"] == "REPLY  WILCO Ready when you are." and pilot_reply["booking_at"] == staff_item["booking_at"])
        check("the staff journal records client receipt and pilot read separately from the reply and staff review",
              staff_item["received_at"] and staff_item["received_at"] <= staff_item["read_at"] and staff_item["reviewed_at"] is None)

        message = {"id": "FlightPrint-Ab12", "z": "1958Z", "from": "Pac Load Control", "title": "Weight check",
                   "text": "Weight check passed\nCargo <A12> & ULD tare", "kind": "ul", "read": True}
        await pg.route("**/api/printer", lambda route: route.fulfill(json={"items": [message]}))
        await pg.evaluate("loadPrinter()")
        printed = pg.locator('#prList [data-id="FlightPrint-Ab12"]')
        expected = "WEIGHT CHECK PASSED\nCARGO <A12> & ULD TARE"
        check("the printer displays uppercase sender, title and body with the original ID and line breaks",
              await printed.locator(".pr-head span").all_text_contents() == ["PAC LOAD CONTROL", "WEIGHT CHECK"]
              and await printed.locator(".pr-text").text_content() == expected)
        shown = await pg.evaluate("""message => {
            const status = S.status;
            S.status = {...status, messages: [message], msg_count: (status.msg_count ?? status.messages.length) + 1};
            render();
            return [document.querySelector('#log > div:last-child > span:last-child').textContent,
                    document.querySelector('#sLast').textContent];
        }""", message)
        check("the ACARS log and compact message also display uppercase text", shown == [expected, f"1958Z {expected}"], shown)
        check("no script errors in the window", not errs, errs)
        await b.close()


def main():
    for f in ("data/logbook.db", "data/booking.json", "data/flight_state.pkl", "data/flight_checkpoint.json",
              "acars_client/config.json", "acars_client/flight_state.pkl", "acars_client/pac-acars.pid"):
        Path(f).unlink(missing_ok=True)
    for port in (5050, 5070):
        if not wait_free(port):
            print(f"Port {port} is still in use. Close the PAC website and PAC ACARS first."); sys.exit(1)
    web = subprocess.Popen([sys.executable, "app.py"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    app = None
    try:
        if not wait_port(5050):
            print("The website didn't start."); sys.exit(1)
        sign_in_and_key()
        call(5050, "POST", "/api/settings", {"enforce_pilot_location": False})
        code, bk, _ = call(5050, "POST", "/api/booking", {"mission_id": "PAC1022", "aircraft": "B733F", "airframe": "N010PC"})
        check("flight booked", code == 200, bk)
        _, d, _ = call(5050, "GET", "/api/dispatch")       # the captain signs the release before ACARS may start
        code, sg, _ = call(5050, "POST", "/api/dispatch/sign", {"requested_at": d.get("requested_at"), "revision": d.get("revision"),
                                                               "reviewed": True, "notoc": True})
        check("release signed", code == 200, sg)
        import socket
        with socket.socket() as sk:
            if sk.connect_ex(("127.0.0.1", 5070)) == 0:
                print("Port 5070 is in use: close any running PAC ACARS first."); sys.exit(1)
        app = subprocess.Popen([sys.executable, "-c", SLOW_APP, "--no-browser"], stdout=open("/tmp/acars_app_test.log", "w"), stderr=subprocess.STDOUT)
        if not wait_port(5070, "/api/ping"):
            print("The ACARS app didn't start."); sys.exit(1)
        call(5070, "POST", "/api/config", {"demo_speedup": 20, "source": "Demo"})
        asyncio.run(ui_test())
    finally:
        for proc in (app, web):
            if proc:
                proc.kill()
    print("\nACARS APP TEST", "PASSED" if not failures else f"FAILED ({len(failures)})")
    for f in failures:
        print(" -", f)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
