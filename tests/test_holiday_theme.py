"""Staff can schedule the public holiday wordmarks without changing pilot settings."""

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

    winter = {"theme": "christmas", "start": "2026-12-24", "end": "2027-01-02"}
    new_year = {"theme": "new-year", "start": "2027-01-01", "end": None}
    schedule = [winter, new_year]
    christmas = A.HOLIDAY_THEMES["christmas"][1]
    celebration = A.HOLIDAY_THEMES["new-year"][1]

    def save(client, value):
        return client.post("/api/settings", json={"holiday_themes": value})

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
    for invalid in ({**winter, "theme": "unknown"}, {**winter, "theme": []},
                    {**winter, "end": "2026-12-23"}, {**winter, "start": "2026-02-30"},
                    {**winter, "start": ""}, {**winter, "end": 0}):
        assert save(staff, [invalid]).status_code == 400
    assert save(staff, winter).status_code == 400
    assert save(staff, [new_year, {**new_year, "theme": "christmas", "end": new_year["start"]}]).status_code == 400

    A.save_json(A.SETTINGS_PATH, {"holiday_theme": winter})
    check_header("2026-12-24", christmas)

    saved = save(staff, [winter, {**new_year, "end": ""}])
    assert saved.status_code == 200 and saved.get_json()["holiday_themes"] == schedule
    assert set(saved.get_json()["holiday_theme_options"]) == {"christmas", "new-year"}
    assert save(staff, [{**winter, "end": "2026-12-23"}]).status_code == 400
    assert A.settings()["holiday_themes"] == schedule
    check_header("2026-12-23T23:59:59", A.DEFAULT_WORDMARK)
    check_header("2026-12-24", christmas)
    check_header("2026-12-31T23:59:59", christmas)
    check_header("2027-01-01", celebration)
    check_header("2027-01-01T23:59:59", celebration)
    check_header("2027-01-02T23:59:59", christmas)
    check_header("2027-01-03", A.DEFAULT_WORDMARK)
    assert save(staff, [new_year, {**winter, "start": new_year["start"]}]).status_code == 200
    check_header("2027-01-01", celebration)
    check_header("2027-01-02", christmas)
    for path in (christmas, celebration):
        with guest.get(path) as result:
            assert result.status_code == 200 and result.mimetype == "image/png"
            with Image.open(io.BytesIO(result.data)) as logo:
                assert logo.convert("RGBA").getchannel("A").getextrema() == (0, 255)
    assert save(staff, []).get_json()["header_wordmark"] == A.DEFAULT_WORDMARK
    check_header("2026-12-24", A.DEFAULT_WORDMARK)
    print("ok  staff-only schedule, legacy range, inclusive UTC dates, one-day override and restore default")


if __name__ == "__main__":
    if os.environ.get("PAC_DATA_DIR"):
        main()
    else:
        with tempfile.TemporaryDirectory(prefix="pac-holiday-theme-") as temp:
            shutil.copy2(ROOT / "data" / "runways.json", Path(temp) / "runways.json")
            sys.exit(subprocess.run(
                [sys.executable, __file__], cwd=ROOT, env={**os.environ, "PAC_DATA_DIR": temp}
            ).returncode)
