"""Matched synthetic inputs, deliberately independent of the production import path."""
from contextlib import closing
import json
from math import isfinite
from pathlib import Path
import sqlite3

import pirep_telemetry
from .compile_schema import cols, ident
from .lab import load_plan

ROOT = Path(__file__).resolve().parents[2]
START = 1_800_000_000
PILOT = "LAB0001"
PARAMETERS = {"pilot": PILOT, "start": START, "end": START + 3600, "now": START,
              "day": "2027-01-15", "page_size": 2, "offset": 0}


def document(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def dataset():
    dispatch = {"totals": {"weight_lbs": 101.125, "uld_tare_lbs": 13.375},
                "signed_snapshot": {"retained": "π✈️", "manifest": ["LAB-AWB-1"]}}
    report_evidence = pirep_telemetry.encode(document(dispatch))
    telemetry = pirep_telemetry.encode(document({"track": [[46.125, 2.5, 10]]}))
    yield "pilots", dict(id=PILOT, name="Élodie 航空 ✈️", location="KCVG", prefs="{}")
    yield "pilots", dict(id="lab0001", name="", location=None)
    yield "pilots", dict(id="Max", name="trailing", location=None)
    yield "pilots", dict(id="Max ", name="trailing preserved", location=None)
    yield "pilots", dict(id="x" * 160, name="identifier length boundary")
    yield "airframes", dict(reg="N-DB02", type="B738F", asset_id="asset/02",
                            location="KCVG", status="Available", fuel_onboard_lbs=321.125, cycles=2**63 - 1)
    yield "airframes", dict(reg="n-db02", type="B738F", asset_id="case-distinct",
                            location=None, status="Available", fuel_onboard_lbs=None)
    yield "bookings", dict(pilot_id=PILOT, requested_at=START + .125,
                           data=document({"flight_number": "LAB010", "dispatch": dispatch,
                                          "mission": {"soc": {"id": "sector-a", "dep": START + 10,
                                                             "route_key": "Route:1"}}}))
    yield "bookings", dict(pilot_id="lab0001", requested_at=START, data="legacy unparsed")
    yield "acars_checkpoints", dict(pilot_id=PILOT, booking_at=START + .125,
                                    data=document({"phase": "CLIMB", "source": "X-Plane"}))
    yield "pireps", dict(id=41, pilot_id=PILOT, asset_id="asset/02", airframe="N-DB02",
                         flight_number="LAB010", dep="KCVG", arr="KLAX", filed_at=START + .25,
                         review_status="Accepted", demo=0, revenue=203.15, cost=102.12, profit=101.03,
                         detail=document({"v": 2, "historic": {"retained": True}}), booking_key="booking/41")
    yield "pireps", dict(id=42, pilot_id=PILOT, flight_number="LAB011", filed_at=START + 1,
                         review_status="Pending", demo=None, detail=document({"v": 2, "dispatch": dispatch}))
    yield "pireps", dict(id=43, pilot_id=PILOT, filed_at=START + 3600, demo=1, detail=None)
    yield "pirep_telemetry", dict(zip(("pirep_id", "version", "encoding", "raw_bytes", "digest", "payload"),
                                      (41, *telemetry)))
    version, encoding, raw_bytes, digest, payload = report_evidence
    yield "pirep_documents", dict(pirep_id=41, component="dispatch", version=version, encoding=encoding,
                                 raw_bytes=raw_bytes, compressed_bytes=len(payload), digest=digest, payload=payload)
    for id_, kind, amount in ((1, "flight_pay", 112.42), (2, "flight_pay", 10.01), (3, "adjustment", -.03)):
        yield "wallet", dict(id=id_, pilot_id=PILOT, time=START + id_, kind=kind, amount=amount, pirep_id=41)
    for id_, kind, amount in ((1, "cargo", 232.15), (2, "aog_repair", -98.01), (3, "lease", -50.03)):
        yield "company_ledger", dict(id=id_, time=START + id_, kind=kind, amount=amount, ref=f"ref:{id_}")
    yield "soc_service", dict(id="svc-a", version=1, updated_at=START, updated_by=PILOT)
    yield "soc_revision", dict(service="svc-a", rev=1, effective=PARAMETERS["day"], end_day=PARAMETERS["day"],
                               state="published", terms=document({"name": "Öresund", "model": "advanced"}),
                               release="{}", actor=PILOT, at=START, reason="Synthetic checked revision")
    for n in range(3):
        yield "soc_sector", dict(id=f"sector-{chr(97+n)}", service="svc-a", service_day=PARAMETERS["day"],
                                 leg=n+1, rev=1, namespace="LAB", number=10+n, origin="KCVG",
                                 destination="KLAX", dep=START + 10+n, arr=START + 200+n,
                                 types='["B738F"]', state="planned")
    for n, status in enumerate(("AT_STATION", "BOOKED", "DELIVERED"), 1):
        yield "cargo_shipments", dict(id=f"shipment-{n}", awb=f"LAB-AWB-{n}", booking_key="OP",
                                      source_awb=f"LAB-AWB-{n}", origin="KCVG", destination="KLAX",
                                      current_station="KCVG", status=status, shipper="Échantillon",
                                      consignee="", commodity="Fixture", pieces=n*2, gross_weight_lbs=50.125*n,
                                      handling="[]", data="{}", created_at=START, updated_at=START)
    yield "cargo_commercial_reviews", dict(shipment_id="shipment-1", disposition="pending", eligible_cents=2001,
                                            reference="cost", reviewer=PILOT, recorded_at=START)
    yield "cargo_commercial_effects", dict(id=1, operation="proof", shipment_id="shipment-1", lower_bound=0,
                                           upper_bound=1000, amount_cents=12345, recorded_at=START + 15)
    yield "mx_orders", dict(id="maintenance-order", asset_id="asset/02", check_code="A",
                            facility_id="fixture", state="in_maintenance", updated=START,
                            data=document({"check_snapshot": {"cost_cents": 4571}}))
    yield "live_missions", dict(id="m-1", status="open", expires=START + 1)
    yield "urgent", dict(id="u-1", status="open", expires=START)
    yield "jobs", dict(id="j-1", status="open", day=PARAMETERS["day"], kind="line", data="{}")
    yield "jobs", dict(id="j-2", status="open", day=PARAMETERS["day"], kind="line",
                       data=document({"expires": START - 1}))
    yield "jobs", dict(id="j-3", status="open", day=PARAMETERS["day"], kind="contract", data="{}")
    yield "acmi_customers", dict(id="cust", code="LAB", name="Commercial laboratory")
    yield "acmi_contracts", dict(id="contract", customer_id="cust", name="Retained agreement",
                                 starts_at=START, ends_at=START+3600, base="KCVG")
    yield "acmi_contract_terms", dict(contract_id="contract", version=1, effective_at=START,
                                      eligible_types='["B738F"]', cost_policy="{}")
    yield "acmi_aircraft_identities", dict(asset_id="asset/02")
    yield "acmi_aircraft_commitments", dict(id="assignment", contract_id="contract", version=1,
                                            asset_id="asset/02", registration="N-DB02", assigned_at=START,
                                            assigned_by=PILOT, assignment_reason="Laboratory fixture")


def insert(cursor, table, values, marker):
    markers = ",".join(marker for _ in values)
    cursor.execute(f"INSERT INTO {ident(table)} ({cols(values)}) VALUES ({markers})", tuple(values.values()))


def require_fixture_value(value, column):
    """Check inputs before the driver can coerce values in the synthetic loader."""
    if value is None:
        if column["notnull"] or column["pk"]:
            raise ValueError("Required fixture field is null")
        return
    kind = column["logical_type"]
    if kind == "integer":
        if type(value) is not int or not -(2**63) <= value < 2**63:
            raise ValueError("Fixture integer must fit exactly in signed 64-bit")
    elif kind == "binary64":
        if type(value) not in (int, float) or not isfinite(value) or float(value) != value:
            raise ValueError("Fixture value cannot be stored exactly as binary64")
    elif kind == "unicode-text":
        if not isinstance(value, str):
            raise ValueError("Fixture text must be Unicode")
        value.encode("utf-8", errors="strict")
        physical = column["mariadb_type"]
        if physical.startswith("VARCHAR(") and len(value) > int(physical[8:-1]):
            raise ValueError("Fixture text exceeds its reviewed character limit")
    elif kind == "binary" and not isinstance(value, bytes):
        raise ValueError("Fixture BLOB must be bytes")


def load_fixture(connection, backend):
    contract = json.loads((ROOT / "docs/db-02/logical-v1.json").read_text(encoding="utf-8"))
    marker = "?" if backend == "sqlite" else "%s"
    with closing(connection.cursor()) as cursor:
        cursor.execute("BEGIN")
        try:
            for table, values in dataset():
                columns = {c["name"]: c for c in contract["tables"][table]["columns"]}
                for name, value in values.items():
                    require_fixture_value(value, columns[name])
                insert(cursor, table, values, marker)
            connection.commit()
        except BaseException:
            connection.rollback()
            raise


def create_sqlite(path):
    snapshot = json.loads((ROOT / "docs/db-02/sqlite-v1.json").read_text(encoding="utf-8"))
    objects = snapshot["catalogs"]["logbook.db"]["objects"]
    with closing(sqlite3.connect(path)) as con:
        con.execute("PRAGMA foreign_keys=ON")
        for kind in ("table", "index", "view"):
            with con:
                for obj in objects:
                    if obj["type"] == kind and obj["sql"] is not None and not obj["name"].startswith("sqlite_"):
                        con.execute(obj["sql"])
        # Equivalent rows only. Production SQLite startup and its trigger
        # behaviour are covered separately using app.prepare_database.
        with con, closing(con.cursor()) as cur:
            for name, data in load_plan()["seed"].items():
                insert(cur, name, data, "?")
        load_fixture(con, "sqlite")
        if con.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise RuntimeError("SQLite fixture has a broken relationship")
