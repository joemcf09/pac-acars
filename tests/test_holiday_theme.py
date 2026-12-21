"""Staff can schedule the public Christmas wordmark without changing pilot settings."""

import io
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main():
    import app as A
    import auth

    staff, guest, pilot = (A.app.test_client() for _ in range(3))
    password = "Holiday-Theme-Test-1"
    assert staff.post("/api/auth/setup", json={"password": password}).status_code == 200
    with A.db() as con:
        con.execute("""INSERT INTO pilots(id, name, email, hub, joined, status, checkride, staff)
                     VALUES ('PAC0002', 'Test Pilot', 'pilot@example.invalid', 'KCVG', 1767225600, 'Active', 'Passed', 0)""")
    auth._set_password("PAC0002", password)
    assert pilot.post("/api/auth/login", json={"pilot_id": "PAC0002", "password": password}).status_code == 200

    schedule = {"theme": "christmas", "start": "2026-12-24", "end": "2027-01-02"}
    christmas = A.HOLIDAY_WORDMARKS["christmas"]

    def save(client, value):
        return client.post("/api/settings", json={"holiday_theme": value})

    def check_header(day, expected):
        with patch.object(A, "datetime") as clock:
            clock.now.return_value = datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
            with guest.get("/") as result:
                assert result.status_code == 200
                assert f'id="siteBrandLogo" src="{expected}"' in result.get_data(as_text=True)
                assert result.cache_control.no_store or result.cache_control.no_cache or result.cache_control.max_age == 0

    check_header("2026-12-24", A.DEFAULT_WORDMARK)
    assert save(guest, schedule).status_code in (401, 403)
    assert save(pilot, schedule).status_code == 403
    for invalid in ({**schedule, "theme": "unknown"}, {**schedule, "theme": []},
                    {**schedule, "end": "2026-12-23"}, {**schedule, "start": "2026-02-30"},
                    {**schedule, "start": ""}):
        assert save(staff, invalid).status_code == 400

    saved = save(staff, schedule)
    assert saved.status_code == 200 and saved.get_json()["holiday_theme"] == schedule
    assert save(staff, {**schedule, "end": ""}).status_code == 400
    assert A.settings()["holiday_theme"] == schedule
    check_header("2026-12-23T23:59:59", A.DEFAULT_WORDMARK)
    check_header("2026-12-24", christmas)
    check_header("2027-01-02T23:59:59", christmas)
    check_header("2027-01-03", A.DEFAULT_WORDMARK)
    with guest.get(christmas) as result:
        assert result.status_code == 200 and result.mimetype == "image/png"
        with Image.open(io.BytesIO(result.data)) as logo:
            assert logo.convert("RGBA").getchannel("A").getextrema() == (0, 255)
    assert save(staff, None).get_json()["header_wordmark"] == A.DEFAULT_WORDMARK
    check_header("2026-12-24", A.DEFAULT_WORDMARK)
    print("ok  staff-only schedule, inclusive UTC dates, public logo and restore default")


if __name__ == "__main__":
    if os.environ.get("PAC_DATA_DIR"):
        main()
    else:
        with tempfile.TemporaryDirectory(prefix="pac-holiday-theme-") as temp:
            shutil.copy2(ROOT / "data" / "runways.json", Path(temp) / "runways.json")
            sys.exit(subprocess.run(
                [sys.executable, __file__], cwd=ROOT, env={**os.environ, "PAC_DATA_DIR": temp}
            ).returncode)
