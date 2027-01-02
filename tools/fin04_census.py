"""Produce an aggregate station census from the three sanitized diagnostic archives."""
import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack, closing
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from enterprise_director import WIDEBODY, movements
from enterprise_expenses import stamp
from hubs import CORE


def connect(stack, root, archive, profile):
    with ZipFile(archive) as source:
        manifest = json.loads(source.read("diagnostic-manifest.json"))
        if manifest.get("profile") != profile:
            raise ValueError(f"Expected a {profile} diagnostic profile.")
        target = root / f"{profile}.sqlite"
        target.write_bytes(source.read("diagnostic.sqlite"))
    return stack.enter_context(closing(sqlite3.connect(target.as_uri()+"?mode=ro", uri=True))), manifest


def actual_window(finance, cargo, start, end):
    stations = defaultdict(lambda: dict(movements=Counter(), aircraft=Counter(), custody_arrivals=0,
                                        custody_transfers=0, retained_aboard_events=0, custody_arrival_weight_proxy_lbs=0))
    for airport, source, aircraft, direction, count in movements(finance, start, end):
        stations[airport]["movements"][source+"_"+direction] += count
        stations[airport]["aircraft"][aircraft or "unknown"] += count
    for airport, status, events, lbs, retained in cargo.execute("""SELECT m.to_station,m.status,COUNT(*),SUM(CASE WHEN json_valid(m.details) AND json_extract(m.details,'$.retained_aboard')=1
            THEN 0 ELSE s.gross_weight_lbs END),
          SUM(CASE WHEN json_valid(m.details) AND json_extract(m.details,'$.retained_aboard')=1 THEN 1 ELSE 0 END)
        FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
        WHERE m.event_time>=? AND m.event_time<? AND m.event_type='FLIGHT_ARRIVAL'
          AND m.from_station IS NOT NULL AND m.to_station IS NOT NULL AND m.from_station<>m.to_station
          AND m.status IN ('AT_STATION','AWAITING_PARTNER','DELIVERED','DELIVERED_LATE')
        GROUP BY m.to_station,m.status""", (stamp(start), stamp(end))):
        data = stations[airport]
        data["custody_arrivals"] += events - retained
        data["retained_aboard_events"] += retained
        data["custody_transfers"] += events - retained if status == "AT_STATION" else 0
        data["custody_arrival_weight_proxy_lbs"] += round(lbs or 0)
    return stations


def census(paths, end):
    with ExitStack() as stack:
        root = Path(stack.enter_context(TemporaryDirectory(dir=paths[3])))
        inputs = [connect(stack, root, p, profile) for p, profile in
                  zip(paths[:3], ("finance", "cargo", "system"))]
        if len({m["source_version"] for _, m in inputs}) != 1:
            raise ValueError("Use projections captured from the same PAC source revision.")
        (finance, _), (cargo, _), (system, _) = inputs
        windows = {days: actual_window(finance, cargo, end-timedelta(days=days), end) for days in (30, 90)}
        inventory = dict(cargo.execute("""SELECT current_station,SUM(gross_weight_lbs)
            FROM cargo_shipments WHERE status='AT_STATION' AND current_station IS NOT NULL
              AND reserved_booking_key IS NULL GROUP BY current_station"""))
        forecast = Counter()
        for dep, arr in system.execute("""SELECT origin,destination FROM soc_sector
            WHERE dep>=? AND dep<? AND state='planned'""", (stamp(end), stamp(end+timedelta(days=90)))):
            forecast.update(code for code in (dep, arr) if code)
        codes = sorted(set(CORE) | set(inventory) | set(windows[90]) | set(forecast))
        ledger = {kind: dict(entries=count, simulated_usd=round(amount, 2)) for kind, count, amount in finance.execute("""
            SELECT kind,COUNT(*),SUM(amount) FROM company_ledger GROUP BY kind""")}
        output = {}
        for airport in codes:
            observed = windows[90].get(airport, {})
            count = sum(observed.get("movements", {}).values())
            model = ("self_handled" if airport == "KCVG" else "hybrid") if airport in CORE else (
                "contracted" if count >= 24 else "ad_hoc" if count else "inactive")
            # Process planning assumption only. Distinct workload and costs still need local validation.
            hours = sum(n * (4 if code in WIDEBODY else 2)
                        for code, n in observed.get("aircraft", {}).items()) / 3
            output[airport] = dict(windows={days: data.get(airport, {}) for days, data in windows.items()},
                                   founding_hub=airport in CORE, free_virtual_stock_lbs=round(inventory.get(airport, 0)),
                                   forecast_sector_movements_90=forecast[airport], suggested_model=model,
                                   estimated_ramp_person_hours_month=round(hours, 2),
                                   senior_ramp_fte_scenario=round(hours/130, 2),
                                   ramp_labor_cost_proxy_month_usd=round(hours/130*46500*1.42/12, 2))
        return {"period_end_utc_exclusive": end.isoformat(), "source_version": inputs[0][1]["source_version"],
                "projection": "sanitized, read-only", "stations": output, "company_ledger_by_kind": ledger,
                "unavailable": ["verified physical load/unload weight", "through-cargo retained on board",
                    "full AWB administration", "timestamped ULD handling", "historical warehouse utilization",
                    "peak overlap from actual ground intervals", "expanded hub roster and per-airport legacy costs"],
                "notes": ["Cargo values are custody-event proxies. Current gross weight can differ from handled weight.",
                          "Stock is a capture-time observation. No warehouse stock-generation events count as handling.",
                          "Human movement dates are UTC filing dates. Otto and system dates are completion dates.",
                          "Schedule counts cover retained dated sectors. Mission and charter demand are excluded.",
                          "Ramp cost is illustrative. It is excluded from additive expense estimates due to legacy coverage."]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("finance", "cargo", "system"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--scratch", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(census((args.finance, args.cargo, args.system, args.scratch), args.end), indent=2, sort_keys=True))
