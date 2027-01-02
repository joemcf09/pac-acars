"""Deterministic matched enterprise settlement replays and isolated worker timings."""
from contextlib import closing
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3
import statistics
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import enterprise_expenses as e
import enterprise_director as director

START = date(2027, 1, 1)
CASES = {
    "mixed": (12, 2, "hybrid", False),
    "human_dominant": (9, 1, "hybrid", False),
    "low_utilization": (1, 2, "hybrid", False),
    "high_utilization": (25, 4, "hybrid", False),
    "hub_concentration": (16, 3, "self_handled", False),
    "hub_expansion": (16, 3, "hybrid", True),
    "demand_downturn": (8, 3, "hybrid", False),
    "technical_stop": (13, 2, "hybrid", False),
    "contracted": (12, 0, "contracted", False),
    "restart_recovery": (12, 2, "hybrid", False),
}


def isolated():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("""CREATE TABLE company_ledger (id INTEGER PRIMARY KEY, time REAL, kind TEXT,
        amount REAL, description TEXT, ref TEXT, by_pilot TEXT)""")
    con.execute("CREATE TABLE soc_sector(dep REAL, origin TEXT, state TEXT)")
    e.migrate(con)
    director.migrate(con)
    return con


def center(con, code, model, index):
    return e.save_center(con, dict(name=f"Replay center {index}", airport=code, model=model, region="US",
                                   description="Synthetic fixture", department="Operations", manager="CEO",
                                   monthly_budget=50_000_000, annual_budget=600_000_000),
                         "fixture", e.stamp(START-timedelta(days=2)))["id"]


def obligation(con, site, service, cents, units, cadence="monthly", begin=START, basis="quantity"):
    return e.save_contract(con, dict(center=site, name=service, coverage="Synthetic distinct cost",
                                    service=service, effective=begin.isoformat(), cadence=cadence,
                                    rate_cents=cents, units=units, basis=basis),
                           "fixture", e.stamp(START-timedelta(days=2)))


def start(con, managed=False):
    body = dict(revision=0, mode="active", autonomy="managed" if managed else "advisory",
                effective=START.isoformat(), authority=1_500_000 if managed else 0,
                monthly_budget=100_000_000, annual_budget=1_200_000_000)
    earlier = e.stamp(START-timedelta(days=1))
    p = e.preview(con, body, earlier)
    e.save_settings(con, {**body, "token": p["token"]}, "fixture", earlier)


def replay(name, days):
    daily_legs, fte, model, expansion = CASES[name]
    with closing(isolated()) as con:
        station = center(con, "KCVG", model, 1)
        corporate = center(con, "", "contracted", 2)
        obligation(con, corporate, "corporate_technology", 150_000, 1)
        obligation(con, corporate, "corporate_professional", 480_000, 1, cadence="annual")
        obligation(con, station, "specialist_staff", 6_603_000, fte, basis="annual_salary")
        obligation(con, station, "temperature_control", 200_000 if model != "contracted" else 575_000, 1)
        if name == "high_utilization":
            obligation(con, station, "overflow_storage", 400_000, 1, begin=date(2027, 2, 1))
        if expansion:
            second = center(con, "PANC", "hybrid", 3)
            obligation(con, second, "temperature_control", 270_000, 1, begin=date(2027, 2, 1))
        manage = days == 365
        if manage:
            director.save_policy(con, {"center": station}, "fixture", e.stamp(START-timedelta(days=1)))
        start(con, managed=manage)
        legs = 0
        with con:
            for offset in range(days):
                today = START+timedelta(days=offset)
                now = e.stamp(today)
                flown = daily_legs if name != "demand_downturn" or offset < 30 else max(1, daily_legs-offset//30)
                legs += flown
                if manage and offset in (90, 150, 210, 270, 330):
                    director.assess(con, now)
                if manage:
                    con.execute("INSERT INTO enterprise_observed_days VALUES (?)", (today.isoformat(),))
                    con.execute("INSERT INTO enterprise_activity VALUES (?,'KCVG','otto','B748F','arr',?)",
                                (today.isoformat(), flown))
                if name == "restart_recovery" and offset == 0:
                    con.execute("SAVEPOINT interrupted")
                    e.settle(con, now)
                    con.execute("ROLLBACK TO interrupted")
                    con.execute("RELEASE interrupted")
                if name != "restart_recovery" or not 28 <= offset < 32:
                    e.settle(con, now)
                    e.settle(con, now)
        revenue = legs * (6_900_000 if name == "low_utilization" else 8_000_000)
        direct = legs * (7_650_000 if name == "technical_stop" else 6_100_000)
        months = con.execute("SELECT COUNT(*) FROM enterprise_postings p JOIN enterprise_contracts c "
                             "ON c.id=p.contract WHERE c.service='corporate_technology'").fetchone()[0]
        lease, insurance = months * 32_000_000, months * 4_500_000
        baseline = revenue-direct-lease-insurance
        posted = dict(con.execute("""SELECT c.service,SUM(p.cents) FROM enterprise_postings p
            JOIN enterprise_contracts c ON c.id=p.contract GROUP BY c.service"""))
        ledger_cents = con.execute("SELECT COALESCE(SUM(ROUND(-amount*100)),0) FROM company_ledger").fetchone()[0]
        total = sum(posted.values())
        outcome = dict(con.execute("SELECT status,COUNT(*) FROM enterprise_decisions GROUP BY status"))
        approved_fte = sum(c["units"] for c in e.commitments(con) if c["basis"] == "annual_salary")
        human = legs * (86 if name == "human_dominant" else 34) // 100
        system = legs // 20
        return dict(scenario=name, days=days, legs=legs, legs_by_source=dict(human=human, system=system, otto=legs-human-system), revenue_cents=revenue, direct_cost_cents=direct,
                    direct_contribution_cents=revenue-direct, lease_cents=lease, insurance_cents=insurance,
                    baseline_result_cents=baseline, enterprise_result_cents=baseline-total,
                    operating_margin_percent=round((baseline-total)*100/revenue, 3),
                    treasury_movement_cents=baseline-int(ledger_cents), reconciliation_cents=int(ledger_cents)-total,
                    new_expenses_cents=posted, initial_specialist_fte=fte, approved_specialist_fte=approved_fte,
                    autonomous_changes=outcome.get("implemented", 0), decisions=outcome,
                    basis="synthetic matched settlement inputs and decision replay" if manage else "synthetic matched settlement-only")


def timings():
    with closing(isolated()) as con:
        for index in range(400):
            key = center(con, f"K{index:03}", "hybrid", index)
            obligation(con, key, "temperature_control", 100_000, 1)
        start(con)
        con.commit()
        current = e.stamp(START)
        samples = []
        query_counts = []
        con.set_trace_callback(lambda _: query_counts.append(1))
        for _ in range(10):
            before = perf_counter()
            with con:
                con.execute("BEGIN IMMEDIATE")
                e.settle(con, current)
            samples.append((perf_counter()-before)*1000)
        con.set_trace_callback(None)
        return dict(scope="in-memory SQLite, 400 cost centers, 40 charges per transaction",
                    serialized_batches=len(samples), posted=con.execute("SELECT COUNT(*) FROM enterprise_postings").fetchone()[0],
                    sql_statements=sum(query_counts), p50_batch_ms=round(statistics.median(samples), 3),
                    max_batch_ms=round(max(samples), 3),
                    page_bytes=con.execute("PRAGMA page_count").fetchone()[0]*con.execute("PRAGMA page_size").fetchone()[0])


if __name__ == "__main__":
    rows = [replay(name, days) for name in CASES for days in (30, 90)]
    rows.append(replay("demand_downturn", 365))
    print(json.dumps(dict(replays=rows, worker_microbenchmark=timings()), sort_keys=True, indent=2))
