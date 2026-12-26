"""Byte-for-byte VATSIM and IVAO audit download from the upstream fixture."""
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    import tempfile

    with tempfile.TemporaryDirectory(prefix="pac-personnel-csv-") as data:
        shutil.copy2(ROOT / "data/runways.json", data)
        return subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                              env=dict(os.environ, PAC_DATA_DIR=data, PAC_STAGING="1")).returncode


if len(sys.argv) == 1:
    sys.exit(main())
sys.path.insert(0, str(ROOT))

import app as A
import auth
import company

password = "UX-01D-Baseline-Synthetic"
owner = A.app.test_client()
assert owner.post("/api/auth/setup", json={"password":password}).status_code == 200
with closing(A.db()) as con, con:
    con.execute("UPDATE pilots SET name='Synthetic, Founder',joined=1704067200,prefs=? WHERE id='PAC0001'",
                ('{"vatsim_cid":"1234567","ivao_vid":"654321"}',))
    con.executemany("INSERT INTO pilots(id,name,joined,status,hub,prefs) VALUES(?,?,?,?,'KCVG',?)", [
        ("PAC0002", 'Renée "R", Jr.', 1717200000, "Active", '{"ivao_vid":"473929"}'),
        ("PAC0003", "Synthetic Inactive", 0, "Inactive", "{}"),
        ("PAC0004", "Synthetic Leave", 1722470400, "On leave", '{"vatsim_cid":"2345678"}'),
    ])
    company.assign(con, "PAC0002", "staff_observer")

evidence = ROOT / "docs" / "ux-01d"
response = owner.get("/api/staff/roster.csv")
assert response.status_code == 200
assert response.data == (evidence / "audit-roster-baseline.csv").read_bytes()
expected = json.loads((evidence / "audit-roster-headers.json").read_text())
headers = dict(response.headers)
signed = headers.pop("Set-Cookie")
headers["Session cookie attributes"] = [part.strip() for part in signed.split(";")[1:] if not part.lstrip().startswith("Expires=")]
assert headers == expected
assert owner.get("/api/staff/roster.csv?search=unlikely&hub=KORD&sort=rank&page=2").data == response.data
auth._set_password("PAC0002", password)
observer = A.app.test_client()
assert observer.post("/api/auth/login", json={"pilot_id":"PAC0002","password":password}).status_code == 200
assert observer.get("/api/staff/roster.csv").status_code == 403
assert A.app.test_client().get("/api/staff/roster.csv").status_code == 401
print("ok  audit CSV bytes, headers, filename, ordering, and authorization match upstream")
