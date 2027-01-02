"""Exercise exact, transactional FIN-04 settlement on an isolated logbook."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import sqlite3

import pytest

import enterprise_director as director
import enterprise_expenses as expenses


def db(path):
    con = sqlite3.connect(path, timeout=5)
    con.row_factory = sqlite3.Row
    return con


def at(ymd):
    return datetime.fromisoformat(ymd).replace(tzinfo=timezone.utc).timestamp()


def seed(con):
    con.execute("""CREATE TABLE company_ledger (id INTEGER PRIMARY KEY, time REAL, kind TEXT,
        amount REAL, description TEXT, ref TEXT, by_pilot TEXT)""")
    con.execute("CREATE TABLE soc_sector (dep REAL, origin TEXT, state TEXT)")
    expenses.migrate(con)
    director.migrate(con)
    # Re-initialization also runs on a normal PAC service restart.
    expenses.migrate(con)
    director.migrate(con)


def site(con, *, airport="", budget=50_000_000):
    return expenses.save_center(con, dict(name="Operations", description="Fixture", department="Operations",
        manager="CEO", region="US", model="hybrid" if airport else "contracted", airport=airport,
        monthly_budget=budget, annual_budget=budget*12), "owner", at("2027-01-01"))


def policy(con, mode, *, effective=None, suspended=False, authority=0):
    revision, _ = expenses.settings(con)
    body = dict(mode=mode, effective=effective, autonomy="managed" if authority else "advisory",
                suspended=suspended, revision=revision, monthly_budget=100_000_000,
                annual_budget=1_200_000_000, authority=authority)
    preview = expenses.preview(con, body, at("2027-01-01"))
    expenses.save_settings(con, {**body, "token": preview["token"]}, "owner", at("2027-01-01"))


def contract(con, center, **changes):
    body = dict(center=center, name="Corporate support", service="corporate_technology", cadence="monthly",
                rate_cents=190_001, units=3, effective="2027-02-01",
                coverage="Distinct system operations software subscription")
    return expenses.save_contract(con, {**body, **changes}, "owner", at("2027-01-01"))


def test_exact_activation_recovery_retries_and_reversal(tmp_path):
    path = tmp_path / "fin04.sqlite"
    with closing(db(path)) as con, con:
        seed(con)
        center_id = site(con)["id"]
        key = contract(con, center_id)
        assert expenses.settle(con, at("2027-04-01")) == 0
        policy(con, "shadow")
        assert expenses.settle(con, at("2027-04-01")) == 0
        policy(con, "active", effective="2027-02-17")
        assert expenses.settle(con, at("2027-02-17")) == 0
    def run(rollback=False):
        with closing(db(path)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            count = expenses.settle(con, at("2027-03-01"))
            if rollback:
                con.rollback()
            return count
    assert run(rollback=True) == 1
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(lambda _: run(), range(8))) == 1
    assert run() == 0
    with closing(db(path)) as con, con:
        assert con.execute("SELECT COUNT(*) FROM company_ledger").fetchone()[0] == 1
        assert con.execute("SELECT cents FROM enterprise_postings").fetchone()[0] == 570_003
        policy(con, "active", effective="2027-02-17", suspended=True)
        assert expenses.settle(con, at("2027-04-01")) == 0
        assert expenses.forecast(con, date(2027, 4, 1), 30) == {center_id: 570_003}
        expenses.reverse(con, f"{key}:2027-03-01", "Duplicate outside PAC fixture", "owner", at("2027-04-02"))
        with pytest.raises(expenses.Conflict):
            expenses.reverse(con, f"{key}:2027-03-01", "Retry", "owner", at("2027-04-02"))
        rows = con.execute("""SELECT COUNT(*),SUM(p.cents),SUM(p.cents+ROUND(l.amount*100))
            FROM enterprise_postings p JOIN company_ledger l ON l.id=p.ledger_id""").fetchone()
        assert tuple(rows) == (2, 0, 0)


def test_versioned_commitment_and_overlap(tmp_path):
    with closing(db(tmp_path / "fin04.sqlite")) as con, con:
        seed(con)
        center_id = site(con)["id"]
        key = contract(con, center_id)
        with pytest.raises(ValueError, match="overlapping"):
            contract(con, center_id)
        with pytest.raises(ValueError, match="distinct service"):
            contract(con, center_id, service="flight_handling")
        contract(con, center_id, id=key, revision=1, effective="2027-03-01", rate_cents=201)
        policy(con, "active", effective="2027-02-01")
        assert expenses.settle(con, at("2027-02-01")) == 1
        assert expenses.settle(con, at("2027-03-01")) == 1
        assert [tuple(row) for row in con.execute("SELECT revision,cents FROM enterprise_postings ORDER BY created")] == [
            (1, 570_003), (2, 603)]


def test_managed_aggregate_authority_and_missing_evidence(tmp_path):
    with closing(db(tmp_path / "fin04.sqlite")) as con, con:
        seed(con)
        for airport in ("KCVG", "PANC", "KMIA"):
            center_id = site(con, airport=airport)["id"]
            contract(con, center_id, name="Temperature handling specialists", service="specialist_staff",
                     basis="annual_salary", rate_cents=1_200_000, units=0)
            director.save_policy(con, dict(center=center_id, maximum=5, productive_hours=100),
                                 "owner", at("2027-01-01"))
        policy(con, "active", effective="2027-02-01", authority=100_000)
        today = date(2027, 5, 3)
        for i in range(1, 91):
            d = (today-timedelta(days=i)).isoformat()
            con.execute("INSERT INTO enterprise_observed_days VALUES (?)", (d,))
            for airport in ("KCVG", "PANC"):
                con.execute("INSERT INTO enterprise_activity VALUES (?,?,'human','B748F','arr',20)", (d, airport))
        assert director.assess(con, at("2027-05-03")) == 3
        outcomes = [tuple(row) for row in con.execute("SELECT status, data FROM enterprise_decisions")]
        assert [s for s, data in outcomes].count("implemented") == 1
        assert any("delegated" in data for s, data in outcomes if s == "deferred")
        assert any("Insufficient" in data for s, data in outcomes if s == "deferred")
        assert sum(row["units"] for row in expenses.commitments(con)) == 1
        assert expenses.settle(con, at("2027-05-03")) == 0


def test_usage_and_allocation_keep_their_evidence(tmp_path):
    with closing(db(tmp_path / "fin04.sqlite")) as con, con:
        seed(con)
        center_id = site(con, airport="KCVG")["id"]
        key = contract(con, center_id, service="temperature_control", basis="verified_usage",
                       units=10, rate_cents=101)
        policy(con, "active", effective="2027-02-01")
        assert expenses.settle(con, at("2027-02-01")) == 0
        confirmation = dict(id=key, billing_day="2027-02-01", units=3, evidence="Three reviewed service units")
        with pytest.raises(ValueError, match="after the billing period"):
            expenses.approve_usage(con, confirmation, "owner", at("2027-02-28"))
        expenses.approve_usage(con, confirmation, "owner", at("2027-03-01"))
        assert expenses.settle(con, at("2027-03-01")) == 1
        assert tuple(con.execute("SELECT cents,reason FROM enterprise_postings").fetchone()) == (
            303, "Three reviewed service units")
        assert expenses.settle(con, at("2027-03-01")) == 0
        start, end = date(2027, 3, 1), date(2027, 3, 2)
        assert director.allocate(con, 105, start, end)["unallocated_cents"] == 105
        con.execute("INSERT INTO enterprise_observed_days VALUES ('2027-03-01')")
        con.execute("INSERT INTO enterprise_activity VALUES ('2027-03-01','KCVG','human','B748F','arr',2)")
        con.execute("INSERT INTO enterprise_activity VALUES ('2027-03-01','PANC','human','B748F','arr',2)")
        assert director.allocate(con, 105, start, end)["stations"] == {"KCVG": 53, "PANC": 52}
        assert con.execute("SELECT COUNT(*) FROM company_ledger").fetchone()[0] == 1


def test_live_finance_ledger_and_staff_authority(tmp_path, monkeypatch):
    import app as pac
    import auth
    import company
    import finance_reporting as reporting
    from contextlib import closing
    from datetime import datetime
    from finance_periods import Period

    monkeypatch.setattr(pac, "DB_PATH", tmp_path / "finance.db")
    owner = pac.app.test_client()
    assert owner.post("/api/auth/setup", json={"password": "FIN04-Synthetic-Test-Owner"}).status_code == 200
    assert pac.app.test_client().get("/api/staff/finance/enterprise").status_code == 401
    with closing(pac.db()) as con, con:
        cost_center = site(con)["id"]
        contract(con, cost_center)
        policy(con, "active", effective="2027-02-01")
        assert expenses.settle(con, at("2027-02-01")) == 1
        company.post(con, "lease", -2500, "Synthetic lease", when=at("2027-02-01"))
        station = site(con, airport="PANC")["id"]
        con.execute("""INSERT INTO pilots(id,name,hub,status,checkride,staff)
            VALUES('PAC0002','Synthetic Hub Manager','PANC','Active','Passed',0)""")
        company.assign(con, "PAC0002", "hub_mgr", actor="PAC0001")
    with reporting.snapshot(pac.DB_PATH) as (con, _):
        closing_date = datetime(2027, 3, 1, tzinfo=timezone.utc)
        period = Period(datetime(2027, 2, 1, tzinfo=timezone.utc), closing_date, closing_date, "February fixture")
        report = reporting.summary(con, period, None, 1_000_000, at("2027-03-01"))
        assert report["metrics"]["enterprise_corporate"] == 5700.03
        assert report["metrics"]["fixed_fleet_expense"] == 2500
        assert report["treasury"]["bridge_difference"] == 0
        assert report["enterprise_activation"] == "2027-02-01"
        ledger = reporting.transaction_ledger(con, period, {"source": "company", "kind": "enterprise_corporate"})
        assert ledger["rows"][0]["class"] == "operating"
        assert ledger["rows"][0]["treasury_amount"] == -5700.03

    headers = {"X-PAC-Finance": "enterprise", "Origin": "https://unrelated.invalid"}
    assert owner.post("/api/staff/finance/enterprise/center", json={}, headers=headers).status_code == 403
    csrf = {"X-Role-CSRF": owner.get("/api/staff/roles").json["csrf_token"]}
    capability = owner.post("/api/staff/roles/catalogue", json={"operation": "create", "title": "Enterprise Station",
        "description": "Synthetic delegated review", "watch": "", "action": "", "stipend_cents": 0,
        "grants": ["finance.enterprise.station", "finance.enterprise.station.approve"]}, headers=csrf)
    assert capability.status_code == 200, capability.json
    assert owner.post("/api/staff/roles", json={"role": capability.json["role_id"], "pilot_id": "PAC0002"},
                      headers=csrf).status_code == 200
    auth._set_password("PAC0002", "FIN04-Synthetic-Test-Manager")
    manager = pac.app.test_client()
    assert manager.post("/api/auth/login", json={"pilot_id": "PAC0002",
        "password": "FIN04-Synthetic-Test-Manager"}).status_code == 200
    endpoint = "/api/staff/finance/enterprise"
    assert manager.get(endpoint).json["centers"] == []
    valid = {"X-PAC-Finance": "enterprise"}
    assert owner.post(endpoint+"/station-access", json={"center": station, "pilot_id": "PAC0002", "active": True},
                      headers=valid).status_code == 200
    scoped = manager.get(endpoint).json
    assert scoped["can_resolve"] and not scoped["manage"]
    assert [row["id"] for row in scoped["centers"]] == [station]
    assert scoped["posted_cents"] == 0
    assert manager.post(endpoint+"/decision", json={"id": "unassigned", "decision": "approve"},
                        headers=valid).status_code == 403
    assert manager.post(endpoint+"/center", json={}, headers=valid).status_code == 403
    assert owner.post(endpoint+"/station-access", json={"center": station, "pilot_id": "PAC0002", "active": False},
                      headers=valid).status_code == 200
    assert manager.get(endpoint).json["centers"] == []


def test_worker_observes_retained_cargo_and_retries_without_posting(tmp_path, monkeypatch):
    from logging import getLogger

    import app as pac

    monkeypatch.setattr(pac, "DB_PATH", tmp_path / "worker.db")
    date_now = at("2027-02-04")
    with closing(pac.db()) as con, con:
        policy(con, "shadow")
        con.execute("""INSERT INTO cargo_shipments(id,awb,booking_key,source_awb,origin,destination,
            current_station,status,shipper,consignee,commodity,pieces,gross_weight_lbs,handling,data,created_at,updated_at)
            VALUES('one','fixture','ROT:one','fixture','KCVG','RJAA','PANC','BOOKED','Fixture Sender',
                   'Fixture Receiver','General',1,1000,'{}','{}',?,?)""", (date_now-2000, date_now-1000))
        con.execute("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,from_station,
            to_station,status,details) VALUES('one','through','FLIGHT_ARRIVAL',?,'KCVG','PANC','AT_STATION',
            '{"retained_aboard":true}')""", (date_now-1000,))
        director.request_retry(con, "Recover the synthetic observation", "owner", date_now)
    result, delay = director.tick(pac.db, getLogger("test.enterprise"), date_now)
    assert result is None and delay == 900
    with closing(pac.db()) as con:
        row = con.execute("""SELECT custody_arrivals,through_shipments,retained_uld_arrivals
            FROM enterprise_cargo_activity WHERE airport='PANC'""").fetchone()
        assert tuple(row) == (0, 1, 0)
        assert con.execute("SELECT attempted FROM enterprise_worker_retries").fetchone()[0] == date_now
        assert con.execute("SELECT COUNT(*) FROM enterprise_postings").fetchone()[0] == 0


def test_preset_versioned_preview_and_atomic_application(tmp_path):
    with closing(db(tmp_path / "fin04.sqlite")) as con:
        with con:
            seed(con)
            corporate = site(con)["id"]
            station = site(con, airport="KCVG")["id"]
        body = dict(preset="balanced", corporate=corporate, station=station, effective="2027-02-01",
                    evidence="Synthetic separately approved specialist services")
        now = at("2027-01-01")
        before = expenses.preset_preview(con, body, now)
        assert before["monthly"] == 1_450_500 and before["annual"] == 17_406_000
        assert not expenses.commitments(con)
        with con:
            expenses.apply_preset(con, {**body, "token": before["token"]}, "owner", now)
        assert len(expenses.commitments(con)) == 3
        assert expenses.settings(con)[1]["mode"] == "disabled"
        assert con.execute("SELECT COUNT(*) FROM enterprise_postings").fetchone()[0] == 0
        with pytest.raises(expenses.Conflict):
            expenses.apply_preset(con, {**body, "token": before["token"]}, "owner", now)
        revised = {**body, "preset": "detailed"}
        later = expenses.preset_preview(con, revised, now)
        with pytest.raises(ValueError, match="overlapping"), con:
            expenses.apply_preset(con, {**revised, "token": later["token"]}, "owner", now)
        assert len(expenses.commitments(con)) == 3
        assert con.execute("SELECT COUNT(*) FROM enterprise_preset_applications").fetchone()[0] == 1
