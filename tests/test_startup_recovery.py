"""Startup on retained PIREP and wallet records."""
from contextlib import closing
import json


def test_backpay_uses_pirep_index_and_keeps_existing_pay(tmp_path, monkeypatch):
    import app
    import va

    monkeypatch.setattr(app, "DB_PATH", tmp_path / "backpay.sqlite")
    with closing(app.db()) as con, con:
        for review in ("Accepted", "Accepted", "Pending"):
            con.execute("""INSERT INTO pireps(pilot_id, demo, review_status, detail, block_min, flight_number, dep, arr, profit)
                VALUES('PAC0001', 0, ?, '{}', 90, 'PAC123', 'KCVG', 'KSEA', 0)""", (review,))
        con.execute("""INSERT INTO wallet(pilot_id, kind, amount, pirep_id)
            VALUES('PAC0001', 'flight_pay', 42, 1), ('PAC0001', 'per_diem', 8, 2)""")

    statements = []

    def traced_database():
        con = app.db()
        con.set_trace_callback(statements.append)
        return con

    monkeypatch.setitem(va.C, "db", traced_database)
    monkeypatch.setitem(va.C, "on_pirep_accepted", None)
    assert len(va.backpay()) == 1
    assert va.backpay() == []
    select = next(sql for sql in statements if sql.startswith("SELECT p.id FROM pireps p"))
    with closing(app.db()) as con:
        plan = [row[3] for row in con.execute("EXPLAIN QUERY PLAN " + select)]
        assert any("SEARCH w" in step and "idx_wallet_flight_pay_by_pirep" in step for step in plan), plan
        payments = con.execute("SELECT pirep_id,amount FROM wallet WHERE kind='flight_pay' ORDER BY pirep_id").fetchall()
        assert len(payments) == 2
        assert tuple(payments[0]) == (1, 42)
        assert payments[1]["pirep_id"] == 2 and payments[1]["amount"] > 0



def test_legacy_recorder_repair_skips_unusable_rows_but_repairs_valid_data(tmp_path, monkeypatch):
    import app

    monkeypatch.setattr(app, "DB_PATH", tmp_path / "repair.sqlite")
    malformed = (
        'invalid JSON', '{"v":"2","events":[]}', '{"v":null,"track":[]}',
        '{"v":1,"breakdown":null}', '{"v":1,"breakdown":[[]]}', '{"v":1,"events":[null]}',
    )
    valid = '{"v":1,"events":[],"breakdown":[],"landing":{"rate_fpm":-6000}}'
    with closing(app.db()) as con, con:
        con.executemany("INSERT INTO pireps(source, landing_rate, detail) VALUES('MSFS', -6000, ?)",
                        ((detail,) for detail in (*malformed, valid)))
    app.repair_logbook()
    with closing(app.db()) as con:
        rows = con.execute("SELECT landing_rate, detail FROM pireps ORDER BY id").fetchall()
    assert tuple(row["detail"] for row in rows[:-1]) == malformed
    assert all(row["landing_rate"] == -6000 for row in rows[:-1])
    repaired = json.loads(rows[-1]["detail"])
    assert rows[-1]["landing_rate"] == -100
    assert repaired["v"] == 2 and repaired["landing"]["rate_fpm"] == -100
