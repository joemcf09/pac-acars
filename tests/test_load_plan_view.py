"""The load plan for a phone or the ACARS app: every unit position by position (main deck front to back, then the lower
holds), on a read-only signed link that changes with every booking, and in the ACARS app's hello.
Run from the PAC folder: python tests/test_load_plan_view.py"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-lpv-") as temp:
        data = Path(temp) / "data"; data.mkdir()
        shutil.copy2(ROOT / "data" / "runways.json", data / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT, env=dict(os.environ, PAC_DATA_DIR=str(data))).returncode)
sys.path.insert(0, str(ROOT))
import app as A  # noqa: E402
import load_planner  # noqa: E402

failures = []
def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL ") + name + ("" if cond else f" · {detail}"))
    if not cond: failures.append(name)

c = A.app.test_client()
c.post("/api/auth/setup", json={"password": "Load-Plan-1"})
pid = A.founder_pid()
route = next(r for r in A.ROUTES.values() if r.get("category") == "Scheduled" and "B738F" in r["aircraft"])
units = [{"pos": p, "uld": "AAY" if p.startswith("M") else "BULK", "unit": f"AAY{i:05}PC", "awb": "901-1", "contents": f"Freight {p}",
          "shc": ["GEN"] if i % 2 else ["PER"], "pieces": 3, "weight_lbs": 1000 + i * 10, "dg": None}
         for i, p in enumerate(["AFT", "M10", "M02", "FWD", "M01"])]
units[1]["contents"] = "<script>alert(1)</script>"
booking = {"mission": route, "aircraft": "B738F", "flight_number": route["id"], "requested_at": time.time(),
           "dispatch": {"positions": units, "aircraft_name": "Boeing 737-800BCF", "dg": [{"un": "UN3480", "name": "Lithium ion batteries", "cls": "9", "pos": "M02"}]}}
A.save_booking(booking, pid, notify=False)

order = [u["pos"] for u in load_planner.ordered_positions(A.load_booking(pid))]
check("positions read main deck front to back, then forward and aft holds", order == ["M01", "M02", "M10", "FWD", "AFT"], order)

link = c.get("/api/loadplan/link")
url = (link.json or {}).get("url") or ""
check("a signed-in pilot gets the link for the booked flight", link.status_code == 200 and f"/loadplan/{pid}/" in url, link.json)
path = url[url.index("/loadplan/"):] if "/loadplan/" in url else "/loadplan/x/y"
page = A.app.test_client().get(path)          # a phone: not signed in
html = page.get_data(as_text=True)
check("the page opens on a phone without signing in", page.status_code == 200 and "text/html" in page.content_type, page.status_code)
check("it lists every position with its weight, in loading order",
      all(f">{u['pos']}<" in html for u in units) and html.index(">M01<") < html.index(">M02<") < html.index(">M10<") < html.index(">FWD<") < html.index(">AFT<"))
check("weights and the payload total are shown", "1,040" in html and f"{sum(u['weight_lbs'] for u in units):,}" in html)
check("special handling codes show (not GEN) and dangerous goods are listed", "PER" in html and " GEN" not in html and "UN3480" in html)
check("it carries a QR code of its own address for a phone", "qrcode.js" in html and "location.href" in html)
check("it isn't cached or indexed", page.headers.get("Cache-Control") == "no-store" and "noindex" in page.headers.get("X-Robots-Tag", ""))
check("a wrong token gets nothing", A.app.test_client().get(f"/loadplan/{pid}/{'0' * 24}").status_code == 404)
check("names and contents are escaped", "<script>alert" not in html and "&lt;script&gt;alert(1)" in html)

print("Company ACARS printer")
check("before the flight starts the printer says so", "Nothing yet" in html)
b3 = {"mission": route, "aircraft": "B738F", "flight_number": route["id"], "requested_at": time.time() + 2}
b3["dispatch"] = A.build_dispatch_with_transfers(b3, [])
A.save_booking(b3, pid, notify=False)
url = c.get("/api/loadplan/link").json["url"]
path = url[url.index("/loadplan/"):]
with A.app.test_request_context():
    why, edno, text = A.uplink_loadsheet(A.load_booking(pid), "PGI1234", pid, send_hoppie=False)
check("a loadsheet edition is issued to the printer without Hoppie", why is None and edno == 1 and "LOADSHEET" in text)
bk = A.load_booking(pid)
check("it's kept with the booking, marked important, with no Hoppie result", bk["uplinks"][-1]["title"] == "LOADSHEET FINAL EDNO 1"
      and bk["uplinks"][-1]["important"] and bk["uplinks"][-1]["hoppie"] is None and bk.get("hoppie_edno") == 1)
A.session(pid)["remote"] = {"requested_at": bk["requested_at"]}
A.session(pid)["remote_status"] = {"flight": bk["flight_number"], "messages": [
    {"t": time.time(), "text": "PAC OCC  ARRIVAL KORD CARGO RAMP, STAND C12. HANDLING READY.", "kind": "ul"},
    {"t": time.time(), "text": "TAKEOFF ROLL FOB 9,000LB", "kind": "info"}]}
pj = A.app.test_client().get(path + "/printer.json")
items = (pj.json or {}).get("items") or []
check("the printer feed lists the loadsheet and company messages, not the flight log", pj.status_code == 200
      and any(i["title"] == "LOADSHEET FINAL EDNO 1" for i in items) and any("STAND C12" in i["text"] for i in items)
      and not any("TAKEOFF ROLL" in i["text"] for i in items), items)
check("a stand message is important, for the in-sim banner", next(i for i in items if "STAND C12" in i["text"])["important"])
page2 = A.app.test_client().get(path).get_data(as_text=True)
check("the phone page prints the loadsheet telex", "LOADSHEET FINAL EDNO 1" in page2 and "<pre>" in page2 and "printer.json" in page2)
check("the printer feed needs the right link", A.app.test_client().get(f"/loadplan/{pid}/{'0' * 24}/printer.json").status_code == 404)

hello = c.get("/api/acars/app/hello").json
check("PAC ACARS gets the link with the booking", (hello.get("load_plan_url") or "").endswith(path), hello.get("load_plan_url"))
check("PAC ACARS gets the printer items with the booking", (hello.get("booking") or {}).get("uplinks", [{}])[-1].get("title") == "LOADSHEET FINAL EDNO 1")
A.SESSIONS[pid]["remote"] = {"source": "Demo", "flight": bk["flight_number"], "requested_at": bk["requested_at"]}
live = c.post("/api/acars/app/live", json={"status": {"flight": bk["flight_number"], "messages": []}}).json or {}
check("each live update tells PAC ACARS the newest printer item, so it fetches new ones", live.get("ok") and
      live.get("uplinks_last") == A.load_booking(pid)["uplinks"][-1]["id"], live)
A.SESSIONS[pid].pop("remote", None)

print("Once per flight, across a site restart")
A.SESSIONS[pid]["remote"] = {"source": "MSFS", "flight": bk["flight_number"]}
st = {"oooi": {"out": time.time() - 900, "off": time.time() - 600}}
with A.app.test_request_context():
    real_session, A.session = A.session, (lambda: A.SESSIONS[pid])   # the request's session, as a signed-in pilot's would be
    A.hoppie_oooi(st)
    n1 = sum(u["kind"] == "oooi" for u in A.load_booking(pid)["uplinks"])
    for k in ("hoppie_off_for", "hoppie_in_for"):
        A.SESSIONS[pid].pop(k, None)         # a deploy restarts the site: the memory of what was sent is gone
    A.hoppie_oooi(st); A.hoppie_oooi(st)
    n2 = sum(u["kind"] == "oooi" for u in A.load_booking(pid)["uplinks"])
check("the departure report goes out once, even after a site restart", (n1, n2) == (1, 1), (n1, n2))
with A.app.test_request_context():
    A.hoppie_oooi({"oooi": dict(st["oooi"], on=time.time() - 60, **{"in": time.time()})})
A.session = real_session
check("the arrival report still follows", sum(u["kind"] == "oooi" for u in A.load_booking(pid)["uplinks"]) == 2)
A.SESSIONS[pid].pop("remote", None)
ed = A.load_booking(pid).get("hoppie_edno")
sent = []
real_auto, A.hoppie_auto_send = A.hoppie_auto_send, lambda b, *a, **k: sent.append(b.get("requested_at"))
with A.app.test_request_context():
    sb = A.load_booking(pid); A.releases.mark_started(sb); A.save_booking(sb, pid, notify=False)
    rs = c.post("/api/acars/app/start", json={"source": "MSFS", "resume": True})
A.hoppie_auto_send = real_auto
check("resuming a started flight doesn't issue an identical new loadsheet edition", rs.status_code == 200 and ed and not sent, (rs.status_code, rs.json, ed, sent))

booking2 = {"mission": route, "aircraft": "B738F", "flight_number": route["id"], "requested_at": time.time() + 5}
booking2["dispatch"] = A.build_dispatch_with_transfers(booking2, [])
try:
    A.save_booking(booking2, pid, notify=False)
    check("an active booking cannot be replaced", False)
except A.BookingConflict:
    check("an active booking cannot be replaced", A.app.test_client().get(path).status_code == 200)
check("tracking can be explicitly closed before replacing the booking",
      c.post("/api/acars/app/abort", json={"requested_at": bk["requested_at"]}).status_code == 200)
A.save_booking(booking2, pid, notify=False)
check("a new booking makes the old link expire", A.app.test_client().get(path).status_code == 404)

ferry = dict(booking2, dispatch={"ferry": True, "positions": []})
A.save_booking(ferry, pid, notify=False)
check("a flight with no cargo has no load plan link", c.get("/api/loadplan/link").status_code == 404 and c.get("/api/acars/app/hello").json.get("load_plan_url") is None)

ui = (ROOT / "acars_client" / "ui.html").read_text(encoding="utf-8")
check("PAC ACARS has the Load plan panel", 'id="loadCard"' in ui and "function loadCardHtml" in ui and "load_plan_url" in ui)
check("the load plan panel is in the changelog (1.4.1)", "\n1.4.1 (" in (ROOT / "acars_client" / "CHANGELOG.txt").read_text(encoding="utf-8"))

print("\nLOAD PLAN VIEW TESTS " + ("PASSED" if not failures else f"FAILED: {len(failures)}"))
sys.exit(1 if failures else 0)
