"""Interline Bridge, PAC's side: accepted Anchorage freight is handed to the Bridge and its status read back.
Uses a small stand-in for the Bridge (the real one is tested in the interline-bridge repo).
Run from the PAC folder: python tests/test_bridge.py"""
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
DATA = Path(__file__).resolve().parent.parent / "data"
for _f in ("logbook.db", "settings.json", "secret_key", "site.json", "profile.json"):
    (DATA / _f).unlink(missing_ok=True)

import app as A  # noqa: E402
import auth  # noqa: E402
import bridge  # noqa: E402
import dispatch  # noqa: E402
import group  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL ") + name + ("" if cond else f" · {detail}"))
    if not cond:
        failures.append(name)


# ---------------------------------------------------------------- a stand-in Bridge
KEY = "ib_pac_test-key-0123456789"
FAKE = {"shipments": {}, "calls": 0, "down": False}


class Bridge(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _ok(self):
        FAKE["calls"] += 1
        if FAKE["down"]:
            self._send(503, {"error": "Down for maintenance"})
            return False
        if self.headers.get("Authorization") != "Bearer " + KEY:
            self._send(401, {"error": "Wrong or missing member key"})
            return False
        return True

    def do_GET(self):
        if not self._ok():
            return
        if self.path == "/api/v1/me":
            return self._send(200, {"member": {"code": "PAC", "name": "Pagani Air Cargo"}})
        if self.path.startswith("/api/v1/shipments/sent"):
            return self._send(200, {"shipments": list(FAKE["shipments"].values())})
        self._send(404, {"error": "Not found"})

    def do_POST(self):
        if not self._ok():
            return
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        out = {"accepted": [], "unchanged": [], "rejected": []}
        for p in body.get("shipments", []):
            sid = "PAC-" + p["ref"]
            if sid in FAKE["shipments"]:
                out["unchanged"].append(sid)
            else:
                FAKE["shipments"][sid] = {**p, "id": sid, "status": "waiting", "carrier_va": "", "carrier_flight": "", "delivered_at": ""}
                out["accepted"].append(sid)
        self._send(200, out)


srv = ThreadingHTTPServer(("127.0.0.1", 0), Bridge)
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_address[1]}"

# ---------------------------------------------------------------- PAC with two accepted Anchorage flights
staff = A.app.test_client()
staff.post("/api/auth/setup", json={"password": "Founder-Pass-123"})
with A.db() as con:
    con.execute("INSERT INTO pilots (id,name,email,hub,joined,status,checkride,staff) VALUES "
                "('PAC0002','Bob Member','bob@example.com','PANC',1767225600,'Active','Passed',0)")
auth._set_password("PAC0002", "Member-Pass-123")
pilot = A.app.test_client()
pilot.post("/api/auth/login", json={"pilot_id": "PAC0002", "password": "Member-Pass-123"})

dest = {"icao": "PANC", "name": "Anchorage", "lat": 61.17, "lon": -149.99}
orig = {"icao": "KCVG", "name": "Cincinnati", "lat": 39.05, "lon": -84.66}
booking = {"mission": {"id": "M1", "title": "Cincinnati to Anchorage", "category": "General", "cargo": "General freight",
                       "payload_lbs": 60000, "origin": orig, "destination": dest},
           "aircraft": "B763F", "flight_number": "PAC9301", "requested_at": 1767225600}
d = dispatch.generate(booking, A.FLEET, {"name": "Bob", "id": "PAC0002", "rank": "First Officer"})
on = d["onward"]
old = {**d, "onward": [{**on[0], "ref": "PRA-11111-1", "dest": "PANO", "dest_name": "Nondalton"}]}   # booked before November 2026
now = time.time()
with A.db() as con:
    for i, (fl, status, det) in enumerate([("PAC9301", "Accepted", {"dispatch": d}), ("PAC9302", "Accepted", {"dispatch": old}),
                                           ("PAC9303", "Pending", {"dispatch": d}), ("PAC9304", "Accepted", {"dispatch": {**d, "ferry": True}})]):
        con.execute("""INSERT INTO pireps (filed_at, flight_number, aircraft, registration, dep, arr, block_min, landing_rate, score, demo,
                       pilot_id, review_status, detail) VALUES (?,?,?,?,?,?,?,?,?,0,'PAC0002',?,?)""",
                    (now - 3600 * (i + 1), fl, "B763F", "N100PC", "KCVG", "PANC", 300, -150, 90, status, json.dumps(det)))

print("Off by default")
check("nothing is sent until staff switch it on", bridge.sync() == {"skipped": True} and FAKE["calls"] == 0)
check("pilots can't see or change the Bridge settings",
      pilot.get("/api/staff/bridge").status_code == 403 and pilot.post("/api/staff/bridge", json={"enabled": True}).status_code == 403)
r = staff.post("/api/staff/bridge", json={"enabled": True})
check("it won't switch on without an address and key", r.status_code == 400, r.get_json())
check("the address must be https", staff.post("/api/staff/bridge", json={"url": "http://bridge.example"}).status_code == 400)
g = staff.post("/api/staff/bridge", json={"url": URL + "/", "key": KEY}).get_json()
check("address and key are saved", g["url"] == URL and g["has_key"] and g["enabled"] is False)
check("the key is never sent back whole", KEY not in json.dumps(g) and KEY not in json.dumps(staff.get("/api/staff/bridge").get_json()))
check("the key is never in ordinary settings", KEY not in json.dumps(staff.get("/api/bootstrap").get_json()))
check("sync now refuses while off", staff.post("/api/staff/bridge/sync", json={}).status_code == 400)

print("Handing freight over")
staff.post("/api/staff/bridge", json={"enabled": True})
r = staff.post("/api/staff/bridge/sync", json={})
res = r.get_json()
check("sync now checks the key and hands the pieces over", r.status_code == 200 and res["member"]["code"] == "PAC"
      and res["result"]["sent"] == len(on), res.get("result"))
check("only pieces from accepted, non-ferry flights go", {s["arrived_flight"] for s in FAKE["shipments"].values()} == {"PAC9301"})
check("pieces bound for strips PRA no longer flies to stay behind", "PAC-PRA-11111-1" not in FAKE["shipments"])
first = FAKE["shipments"][f"PAC-{on[0]['ref']}"]
check("each piece carries the gateway, the strip and its handling", first["gateway"] == "PANC" and first["dest"] == on[0]["dest"]
      and first["dest_name"] == group.PRA_STRIPS[on[0]["dest"]] and first["shc"] == on[0]["shc"] and first["note"] == on[0]["why"])
check("a second sync sends nothing new", bridge.sync() == {"sent": 0})
check("PAC remembers what it handed over", len(staff.get("/api/staff/bridge").get_json()["recent"]) == len(on))

print("Reading the status back")
FAKE["shipments"][f"PAC-{on[0]['ref']}"].update(status="delivered", carrier_va="PRA", carrier_flight="PRA112", delivered_at="2027-01-02T10:00:00Z")
bridge.sync()
g = staff.get("/api/staff/bridge").get_json()
row = next(x for x in g["recent"] if x["id"] == f"PAC-{on[0]['ref']}")
check("a delivery by PRA shows up at PAC", row["status"] == "delivered" and row["carrier_va"] == "PRA" and row["carrier_flight"] == "PRA112", row)
check("counts are kept", g["counts"].get("delivered") == 1 and g["counts"].get("waiting") == len(on) - 1, g["counts"])
with A.db() as con:
    pid = con.execute("SELECT id FROM pireps WHERE flight_number='PAC9301'").fetchone()[0]
    ps = bridge.piece_status(con, pid)
check("each PIREP can show where its pieces are", len(ps) == len(on) and any(p["status"] == "delivered" for p in ps))

print("When the Bridge is down")
FAKE["down"] = True
res = bridge.sync()
check("an outage is recorded, not raised", "error" in res and "503" in res["error"], res)
g = staff.get("/api/staff/bridge").get_json()
check("staff see the last error", "503" in (g["status"]["last_error"] or ""))
check("PAC itself carries on", staff.get("/api/bootstrap").status_code == 200)
FAKE["down"] = False
bridge.sync()
check("the error clears once it's back", staff.get("/api/staff/bridge").get_json()["status"]["last_error"] is None)
staff.post("/api/staff/bridge", json={"key": "ib_pac_wrong-key-000000"})
check("a wrong key is reported plainly", staff.post("/api/staff/bridge/sync", json={}).status_code == 502)
staff.post("/api/staff/bridge", json={"enabled": False})
check("switching off stops it", bridge.sync() == {"skipped": True})

srv.shutdown()
print("\nBRIDGE TESTS PASSED" if not failures else f"\n{len(failures)} FAILED: {failures}")
sys.exit(1 if failures else 0)
