"""Upgrade representative legacy tables without changing prior aircraft or flight records."""
from contextlib import closing
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import system_flights as sf

with closing(sqlite3.connect(":memory:")) as con:
    con.row_factory = sqlite3.Row
    con.executescript("""
        CREATE TABLE airframes (reg TEXT PRIMARY KEY, hours REAL);
        CREATE TABLE pireps (id INTEGER PRIMARY KEY, airframe TEXT, filed_at REAL);
        CREATE TABLE maint (id INTEGER PRIMARY KEY, pirep_id INTEGER, reg TEXT, status TEXT);
        INSERT INTO airframes VALUES ('N738PC', 50);
        INSERT INTO pireps VALUES (1, 'N738PC', 100);
        INSERT INTO maint VALUES (1, 1, 'N738PC', 'open');
    """)
    con.execute("ALTER TABLE airframes ADD COLUMN asset_id TEXT")  # a pre-fix upgrade stopped between the two ALTERs
    sf.migrate(con)
    asset = con.execute("SELECT asset_id FROM airframes").fetchone()[0]
    sf.migrate(con)
    assert tuple(con.execute("SELECT reg,hours,asset_id,legacy_history FROM airframes").fetchone()) == ("N738PC", 50, asset, 1)
    assert tuple(con.execute("SELECT * FROM pireps").fetchone()) == (1, "N738PC", 100, None)
    assert tuple(con.execute("SELECT * FROM maint").fetchone()) == (1, 1, 'N738PC', 'open', None, asset)
    assert not con.execute("SELECT 1 FROM system_flights").fetchone()

    terms = dict(asset_id=asset, registration="N738PC", aircraft="B738F", operator="PAC", requester="PAC0001",
                 request_key="quote-key", dep="KCVG", arr="KMIA", distance_nm=850, modeled_nm=892.5,
                 block_min=160, flight_min=115, fuel_used_lbs=14_000, cost=20_000, wallet_fee=270,
                 wallet_discount=0, requested_at=125, completed_at=130, method_version=1, detail={"basis": "fixture"})
    fid, number = sf.insert(con, terms)
    row = sf.detail_record(con.execute("SELECT * FROM system_flights WHERE id=?", (fid,)).fetchone())
    assert row["flight_number"] == number and row["profit"] == -20_000 and row["detail"] == {"basis": "fixture"}
    try:
        sf.insert(con, terms)
        raise AssertionError("A request key may fund only one flight")
    except sqlite3.IntegrityError:
        pass
    con.execute("UPDATE airframes SET reg='N739PC' WHERE reg='N738PC'")
    con.execute("INSERT INTO airframes(reg,hours) VALUES ('N738PC', 0)")
    assert con.execute("SELECT reg FROM airframes WHERE asset_id=?", (asset,)).fetchone()[0] == "N739PC"
    assert con.execute("SELECT asset_id FROM airframes WHERE reg='N738PC'").fetchone()[0] != asset
    con.execute("DELETE FROM airframes WHERE reg='N739PC'")
    assert con.execute("SELECT registration FROM system_flights WHERE asset_id=?", (asset,)).fetchone()[0] == "N738PC"
print("Legacy initialization, system flight identity, unique requests and retained registration history passed.")
