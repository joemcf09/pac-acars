"""'Fly for PRA': current PAC pilots get a short-lived pass, signed with a secret PAC and PRA share, that signs them
in to PRA without applying. Run from the PAC folder: python tests/test_pra_pass.py"""
import base64
import hashlib
import hmac
import json
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
DATA = Path(__file__).resolve().parent.parent / "data"
for _f in ("logbook.db", "settings.json", "secret_key", "site.json", "profile.json"):
    (DATA / _f).unlink(missing_ok=True)

import app as A  # noqa: E402
import auth  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL ") + name + ("" if cond else f" · {detail}"))
    if not cond:
        failures.append(name)


def unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def verify(token, secret):
    """What PRA will do (handoff step 2): check the signature and the expiry."""
    payload, sig = token.split(".")
    good = base64.urlsafe_b64encode(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest()).rstrip(b"=").decode()
    body = json.loads(unb64(payload))
    return hmac.compare_digest(good, sig) and body["exp"] > time.time(), body


staff = A.app.test_client()
staff.post("/api/auth/setup", json={"password": "Founder-Pass-123"})
with A.db() as con:
    for pid, name, status, ride in (("PAC0002", "Bob Member", "Active", "Passed"), ("PAC0003", "New Pilot", "Active", "Pending"),
                                    ("PAC0004", "Gone Pilot", "Inactive", "Passed")):
        con.execute("INSERT INTO pilots (id,name,email,hub,joined,status,checkride,staff) VALUES (?,?,?,?,?,?,?,0)",
                    (pid, name, f"{pid}@example.com", "PANC", 1767225600, status, ride))
clients = {}
for pid in ("PAC0002", "PAC0003", "PAC0004"):
    auth._set_password(pid, "Member-Pass-123")
    c = A.app.test_client()
    c.post("/api/auth/login", json={"pilot_id": pid, "password": "Member-Pass-123"})
    clients[pid] = c
bob, new, gone = clients["PAC0002"], clients["PAC0003"], clients["PAC0004"]
guest = A.app.test_client()

print("Closed until staff open it")
check("the card stays hidden", bob.get("/api/pra/pass").get_json() == {"enabled": False})
check("no pass is issued", bob.post("/api/pra/pass", json={}).status_code == 404)
check("pilots can't read the pass secret", bob.get("/api/staff/pra-pass").status_code == 403)
g = staff.get("/api/staff/pra-pass").get_json()
check("staff get a secret to give PRA and PRA's address", len(g["secret"]) >= 32 and g["pra_url"] == "https://pra.pac-va.com", g)
check("the secret is never in ordinary settings", g["secret"] not in json.dumps(staff.get("/api/bootstrap").get_json()))
check("PRA's address must be https", staff.post("/api/staff/pra-pass", json={"pra_url": "http://pra.example"}).status_code == 400)
staff.post("/api/staff/pra-pass", json={"enabled": True})

print("Who gets one")
info = bob.get("/api/pra/pass").get_json()
check("a current pilot sees the button", info["enabled"] and info["eligible"], info)
n = new.get("/api/pra/pass").get_json()
check("someone before their checkride is told why", not n["eligible"] and "checkride" in n["why"], n)
check("and gets no pass", new.post("/api/pra/pass", json={}).status_code == 403)
check("a former pilot gets none", gone.post("/api/pra/pass", json={}).status_code in (401, 403))
check("signed out, nothing", guest.post("/api/pra/pass", json={}).status_code == 401)

print("The pass")
r = bob.post("/api/pra/pass", json={}).get_json()
check("it's a link to PRA's join page, pass in the #fragment", r["link"].startswith("https://pra.pac-va.com/join#pass="), r["link"])
token = r["link"].split("#pass=", 1)[1]
ok, body = verify(token, g["secret"])
check("PRA can check it with the shared secret", ok)
check("it says who the pilot is", body["sub"] == "PAC0002" and body["name"] == "Bob Member" and body["iss"] == "PAC" and body["rank"], body)
check("it's short-lived", 0 < body["exp"] - body["iat"] <= 600)
check("each pass is different (PRA can refuse a reused one)", bob.post("/api/pra/pass", json={}).get_json()["link"] != r["link"])
check("nothing private is in it", not any(k in body for k in ("email", "discord", "password")))
p, s = token.split(".")
forged = base64.urlsafe_b64encode(json.dumps({**body, "sub": "PAC0001"}).encode()).rstrip(b"=").decode() + "." + s
check("a changed pass fails the check", not verify(forged, g["secret"])[0])
g2 = staff.post("/api/staff/pra-pass", json={"new_secret": True}).get_json()
check("a new secret makes old passes fail", g2["secret"] != g["secret"] and not verify(token, g2["secret"])[0])

print("\nPRA PASS TESTS PASSED" if not failures else f"\n{len(failures)} FAILED: {failures}")
sys.exit(1 if failures else 0)
