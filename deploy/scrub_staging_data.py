"""Removes the live site's secrets from a copy of its data, for the test copy.

    python3 scrub_staging_data.py /home/pac/pac-staging/shared/data

The test copy already refuses to send anything (PAC_STAGING=1); this is the second lock, so the copy doesn't even hold
the keys. Pilots, flights, bookings and settings stay as they are, so the test copy behaves like the live site."""
from contextlib import closing
import json
import sqlite3
import sys
from pathlib import Path
from uuid import uuid4

SECRET_SETTINGS = ("discord_webhook", "smtp_pass", "si_va_key", "discord_bot_token", "group_feed_key", "smtp_user", "bridge_key", "pra_pass_secret")
SECRET_FILES = ("bot_secret", "hoppie_logon", "secret_key")


def scrub(data_dir):
    data = Path(data_dir)
    removed = []
    st_path = data / "settings.json"
    if st_path.exists():
        st = json.loads(st_path.read_text(encoding="utf-8") or "{}")
        for k in SECRET_SETTINGS:
            if st.get(k):
                st[k] = ""
                removed.append(k)
        st["si_enabled"] = False
        st["bridge_enabled"] = False   # staging never hands freight to the real Interline Bridge
        st_path.write_text(json.dumps(st, indent=2), encoding="utf-8")
    for name in SECRET_FILES:
        f = data / name
        if f.exists():
            f.unlink()
            removed.append(name)
    logbook = data / "logbook.db"
    if logbook.is_file():
        with closing(sqlite3.connect(logbook)) as con, con:
            if con.execute("SELECT 1 FROM sqlite_master WHERE name='planning_api_config' AND type='table'").fetchone():
                con.execute("DELETE FROM planning_api_keys")
                con.execute("DELETE FROM planning_api_audit")
                con.execute("UPDATE planning_api_config SET installation_id=?,enabled=0,generation=generation+1",
                            (uuid4().hex,))
                removed.append("Planning API credentials and audit records")
    return removed


if __name__ == "__main__":
    gone = scrub(sys.argv[1])
    print("Removed from the copy: " + (", ".join(gone) if gone else "nothing (no secrets found)"))
