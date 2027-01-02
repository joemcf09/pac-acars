"""Run only a 15-airport stocking exercise with matched copied SQLite fixtures.

Run with the checkout's test virtualenv:
  python stocking_check.py BASELINE CANDIDATE OUTPUT_DIRECTORY
"""
from collections import Counter, defaultdict
from contextlib import closing
import csv
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

START = datetime(2027, 1, 2, tzinfo=timezone.utc).timestamp()
# Published routes and opening occupancy, selected to span the tested pressure range.
AIRPORTS = {
    "VHHH": (125, "PAC7001 PAC6005 PAC6007"),
    "ZSPD": (150, "PAC7005 PAC6015 PAC6039"),
    "PANC": (85, "PAC7008 PAC7007 PAC1057 PAC7018"),
    "KCVG": (50, "PAC1001 PAC1004 PAC1010 PAC1014"),
    "RJAA": (100, "PAC7004 PAC6060 PAC6061"),
    "RCTP": (60, "PAC7002 PAC1379"),
    "LIMC": (70, "PAC3003 PAC4001 PAC4002 PAC4003"),
    "PHNL": (175, "PAC7031 PAC1055"),
    "EDDP": (225, "PAC3022 PAC4023"),
    "EBLG": (200, "PAC3010 PAC4024"),
    "EDDF": (260, "PAC3006 PAC1234"),
    "KIAH": (0, "PAC1040 PAC3008"),
    "KSEA": (100, "PAC1038 PAC1056"),
    "KORD": (250, "PAC1041 PAC7013"),
    "MPTO": (50, "PAC1146 PAC2046"),
}


def profiles(arm):
    config = {"default": None, "groups": {}, "airports": {}, "custom": {}}
    if arm in ("B", "C"):
        config["default"] = {"B": "balanced_hub", "C": "controlled_outstation"}[arm]
    elif arm == "D":
        config["groups"] = {"hub": "balanced_hub", "outstation": "controlled_outstation"}
        config["airports"] = {"ZSPD": "balanced_hub", "RJAA": "balanced_hub"}
    return config


def seed(app):
    import hubs
    from otto_fixtures import stock

    app.save_json(app.SETTINGS_PATH, app.settings() | {
        "unified_persistent_cargo": True, "simplified_daily_cargo": True, "soft_warehouse_capacity": True,
        "departure_backed_cargo": False, "unused_native_cargo_retention": False,
        "volumetric_loading": True, "cargo_revised_allocation_enabled": True, "cargo_revised_dispatch_enabled": True,
        "cargo_schedule_availability_enabled": False, "cargo_orders_enabled": True,
        "conflict_zones_enabled": False,
    })
    with closing(app.db()) as con, con:
        hubs.migrate(con)
        rules = app.settings()
        base = app.cargo_management.current(con, rules, app.cargo_orders.policy(rules))[0]
        regions = dict(zip(app.cargo_management.EXPORT_REGIONS, (60, 25, 0, 15, 0, 0, 0)))
        overrides = {code: {"organic_export_enabled": True, "organic_export_lbs_day": amount,
                            "organic_export_distribution": regions, "organic_export_additional": True,
                            "reason": "Matched synthetic DC-07D validation"}
                     for code, amount in (("VHHH", 150_000), ("ZSPD", 125_000))}
        config = app.cargo_management.proposed(base, {"overrides": overrides}, app.AIRPORTS)
        app.cargo_management.persist(con, "PAC0001", base, config, "save", "Matched synthetic stock fixture")
    for code, (percent, names) in AIRPORTS.items():
        total = app.warehouses.capacity(code, config) * percent // 100
        if not total:
            continue
        lanes = names.split()
        destination = app.ROUTES[lanes[0]]["destination"]["icao"]
        additional = app.ROUTES[lanes[1]]["destination"]["icao"]
        count = max(6, total//20_000)
        opening = []
        for index in range(count):
            pounds = total//count if index < count-1 else total - (count-1)*(total//count)
            # Most opening freight is for an unrelated destination. Three
            # pieces of the opening stock exercise committed and protected custody.
            final = additional if index == 3 else destination if index % 4 == 0 else "NZAA"
            _, sid, _ = stock(app, 1, now=START-600, origin=code, destination=final, weight_lbs=pounds)[0]
            opening.append(sid)
        with closing(app.db()) as con, con:
            for index, sid in enumerate(opening[:6]):
                if index == 0:
                    con.execute("UPDATE cargo_shipments SET status='BOOKED',reserved_booking_key=? WHERE id=?",
                                ("fixture-reservation:" + code, sid))
                elif index == 1:
                    con.execute("UPDATE cargo_shipments SET data=json_set(data,'$.contract_id','DC07D') WHERE id=?", (sid,))
                elif index == 2:
                    con.execute("UPDATE cargo_shipments SET booking_key='INTERLINE:'||id,"
                                "data=json_set(data,'$.interline',json(?)) WHERE id=?",
                                ('{"from_va":"FIXTURE"}', sid))
                elif index == 3:
                    con.execute("UPDATE cargo_shipments SET origin='EGLL',"
                                "data=json_set(data,'$.origin.icao','EGLL','$.unified_persistent_cargo',json('true')) WHERE id=?", (sid,))
                elif index == 4 and code in ("VHHH", "ZSPD"):
                    con.execute("UPDATE cargo_shipments SET data=json_set(data,'$.generation_source','strategic_export',"
                                "'$.organic_export_path',json_array(destination)) WHERE id=?", (sid,))
                elif index == 5:
                    con.execute("UPDATE cargo_shipments SET data=json_set(data,'$.deadline',?,"
                                "'$.unified_persistent_cargo',json('true')) WHERE id=?", (START+3600, sid))
                    con.execute("UPDATE cargo_movements SET details=json_set(details,'$.deadline',?) WHERE shipment_id=?",
                                (START+3600, sid))


def write_profiles(app, arm, *, lower=False):
    if arm == "A":
        return
    assignments = profiles(arm)
    if lower:
        assignments["custom"]["custom-eddf"] = {"name": "EDDF 180% ceiling", "curve": [[0, 1], [60, 1], [100, .5], [180, 0]]}
        assignments["airports"]["EDDF"] = "custom-eddf"
    with closing(app.db()) as con, con:
        settings = app.settings()
        prior = app.cargo_management.current(con, settings, app.cargo_orders.policy(settings))[0]
        next_config = app.cargo_management.proposed(prior, {"warehouse_pressure_profiles": assignments}, app.AIRPORTS)
        app.cargo_management.persist(con, "PAC0001", prior, next_config, "save", "Synthetic profile comparison")


def drain(app, now):
    """Move a bounded slice through the real booking and arrival custody methods."""
    import cargo_network

    with closing(app.db()) as con, con:
        for code in ("KCVG", "PANC", "VHHH", "ZSPD", "PHNL", "EDDF", "EBLG", "MPTO", "RCTP"):
            rows = con.execute("""SELECT id,awb,data,destination FROM cargo_shipments
                                  WHERE current_station=? AND status='AT_STATION' AND reserved_booking_key IS NULL
                                  AND booking_key LIKE 'ORDER:%' AND json_extract(data,'$.contract_id') IS NULL
                                  AND (destination='NZAA' OR ? IN ('MPTO','RCTP'))
                                  ORDER BY created_at,awb LIMIT ?""", (code, code, 6 if code in ("PHNL", "EDDF", "EBLG") else 2))
            for row in rows.fetchall():
                line = json.loads(row["data"]) | dict(transfer=True)
                origin, destination = {"icao": code}, {"icao": row["destination"]}
                key = f"fixture-movement:{int(now)}:{row['id']}"
                booking = dict(dispatch=dict(shipments=[line], origin=origin, destination=destination),
                               mission=dict(origin=origin, destination=destination), cargo_transfer_ids=[row["id"]])
                cargo_network.register_booking(con, booking, "PAC0001", owner_key=key, now=now)
                cargo_network.record_arrival(con, booking, [line], {"arr": row["destination"], "status": "Delivered"},
                                             key, key, now, pilot_id="PAC0001")


def protected(con):
    return list(map(tuple, con.execute("""SELECT id,awb,gross_weight_lbs,booking_key,reserved_booking_key,
        current_station,status FROM cargo_shipments WHERE reserved_booking_key LIKE 'fixture-reservation:%'
        OR booking_key LIKE 'INTERLINE:%' OR json_extract(data,'$.contract_id')='DC07D' ORDER BY id""")))


def checkpoint(app, arm, hour, now, initial_custody):
    import cargo_network
    import warehouse_pressure as pressure

    rules = app.settings()
    with closing(app.db()) as con, con:
        config = app.cargo_management.runtime(con, rules, app.cargo_orders.policy(rules))[0]
        routes = app.daily_stock_routes(con, now, rules, app.database_identity(app.DB_PATH))
        conservative = app.warehouses.admission_inventory(con)
        physical = app.warehouses.physical_inventory(con, conservative=conservative)
        movements = defaultdict(Counter)
        for row in con.execute("""SELECT s.origin,s.destination,m.event_type,
                COALESCE(json_extract(m.details,'$.generation_source'),json_extract(s.data,'$.generation_source')) source,
                COUNT(*) awbs,SUM(s.gross_weight_lbs) pounds
            FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
            WHERE m.event_time>=? AND m.event_time<=? GROUP BY 1,2,3,4""", (START, now)):
            ledger = movements[row["origin"], row["destination"]]
            if row["event_type"] == "ORDER_RECEIVED" and row["source"] in ("daily_scheduled", "strategic_export"):
                kind = "ordinary" if row["source"] == "daily_scheduled" else "strategic"
                ledger[f"{kind}_admitted_lbs"] += row["pounds"]
                ledger[f"{kind}_admitted_awbs"] += row["awbs"]
            elif row["event_type"] in ("ORDER_WITHDRAWN", "ORDER_ADMIN_WITHDRAWN"):
                ledger["withdrawn_awbs"] += row["awbs"]
                if row["event_type"] == "ORDER_WITHDRAWN":
                    ledger["expired_awbs"] += row["awbs"]
        markets = []
        station_rows = []
        distribution = Counter()
        for code, (opening, _) in AIRPORTS.items():
            _, occupied = conservative.get(code, (0, 0))
            _, on_hand = physical.get(code, (0, 0))
            view = app.warehouses.station_capacity(code, config, on_hand, occupied, unified=True)
            factor = view["warehouse_pressure_factor"]
            period = int((now - 1 if hour else now) // app.cargo_daily.DAY)
            daily = {row["destination"]: dict(row) for row in con.execute("""SELECT * FROM cargo_daily_markets
                    WHERE origin=? AND period=? ORDER BY destination""", (code, period))}
            fields = ("ordinary_admitted_lbs", "ordinary_admitted_awbs", "strategic_admitted_lbs",
                      "strategic_admitted_awbs", "expired_awbs", "withdrawn_awbs")
            totals = Counter(dict.fromkeys((*fields, "markets_zero_awbs", "whole_awb_rounding_markets"), 0))
            for destination in sorted({r["destination"]["icao"] for r in routes if r["origin"]["icao"] == code}
                                      | daily.keys() | {d for origin, d in movements if origin == code}):
                row = daily.get(destination, {})
                market = movements[code, destination]
                route = next((r for r in routes if r["origin"]["icao"] == code and r["destination"]["icao"] == destination), None)
                transfer = cargo_network.transfer_options(con, code, destination, routes, now=now,
                                                           mission=route) if route else []
                ledger = row.get("allowance_lbs", 0)
                generated = row.get("generated_lbs", 0)
                diagnostic = json.loads(row.get("diagnostics", "{}"))
                totals["target_lbs"] += row.get("target_lbs", 0)
                withheld = diagnostic.get("warehouse_withheld_lbs", 0)
                totals["warehouse_withheld_lbs"] += withheld
                totals["whole_awb_fit_rejections"] += diagnostic.get("rejection_reasons", {}).get("Aircraft packing incompatibility", 0)
                totals["whole_awb_rounding_markets"] += row.get("reason") == "Whole-AWB rounding"
                totals.update(market)
                if route and not transfer:
                    totals["markets_zero_awbs"] += 1
                markets.append(dict(arm=arm, hour=hour, origin=code, destination=destination,
                    aircraft="/".join(route["aircraft"]) if route else "",
                    target_lbs=row.get("target_lbs"), daily_allowance_lbs=ledger, daily_generated_lbs=generated,
                    remaining_before_pressure_lbs=max(0, ledger-generated),
                    warehouse_withheld_lbs=round(withheld, 2),
                    estimated_taper_only_remaining_lbs=round(pressure.daily_remaining(ledger, generated, factor), 2),
                    compatible_awbs=len(transfer), compatible_lbs=sum(t["gross_weight_lbs"] for t in transfer),
                    direct_awbs=sum(t["destination"] == destination and t["origin"] == code for t in transfer),
                    transfer_awbs=sum(t["destination"] != destination or t["origin"] != code for t in transfer),
                    last_reason=row.get("reason"), **{key: market[key] for key in fields}))
            percent = 100 * on_hand / view["capacity_lbs"]
            band = ("above_ceiling" if percent > view["soft_admission_pct"] else
                    next(name for boundary, name in ((60, "<60"), (100, "60–100"), (150, "100–150"),
                        (200, "150–200"), (251, "200–250")) if percent < boundary))
            distribution[band] += 1
            station_rows.append(dict(arm=arm, hour=hour, airport=code, opening_pct=opening,
                pressure_profile=view.get("pressure_profile", {}).get("name", "Legacy soft capacity"),
                capacity_lbs=view["capacity_lbs"], physical_lbs=on_hand, physical_pct=round(percent, 2),
                native_used_lbs=occupied, native_pct=round(100*occupied/view["capacity_lbs"], 2),
                factor=factor, ceiling_pct=view["soft_admission_pct"], headroom_lbs=view["soft_admission_headroom_lbs"],
                band=band, **dict(totals)))
        awbs, distinct = con.execute("SELECT COUNT(*),COUNT(DISTINCT awb) FROM cargo_shipments").fetchone()
        reconciliation = dict(hour=hour, distribution=dict(distribution), duplicate_awbs=awbs-distinct,
            protected_intact=protected(con) == initial_custody,
            allowance_overruns=con.execute("SELECT COUNT(*) FROM cargo_daily_markets WHERE generated_lbs>allowance_lbs").fetchone()[0],
            treasury_net=con.execute("SELECT COALESCE(SUM(amount),0) FROM company_ledger").fetchone()[0],
            unaccounted_awbs=con.execute("""SELECT COUNT(*) FROM cargo_shipments s WHERE NOT EXISTS
                (SELECT 1 FROM cargo_movements m WHERE m.shipment_id=s.id AND m.event_type='ORDER_RECEIVED')""").fetchone()[0])
    return station_rows, markets, reconciliation


def run(app, arm):
    import cargo_admission

    original_db = app.db
    sql_count = None

    def db():
        con = original_db()
        if sql_count is not None:
            def count(_):
                sql_count[0] += 1
            con.set_trace_callback(count)
        return con

    app.db = db
    write_profiles(app, arm)
    with closing(app.db()) as con:
        initial_custody = protected(con)
    statuses, stations, markets, reconciliations = [], [], [], []
    interruption = None
    with patch.object(time, "time", return_value=START) as clock:
        opening = checkpoint(app, arm, 0, START, initial_custody)
        stations.extend(opening[0])
        markets.extend(opening[1])
        reconciliations.append(opening[2])
        for window in range(145):
            now = START + window*1800
            clock.return_value = now
            if window in (48, 96, 144):
                slice_result = checkpoint(app, arm, window//2, now-1, initial_custody)
                stations.extend(slice_result[0])
                markets.extend(slice_result[1])
                reconciliations.append(slice_result[2])
            if window == 144:
                break
            if window and window % 24 == 0:
                drain(app, now)
            if window == 48 and arm == "D":
                write_profiles(app, arm, lower=True)
            if window == 1:
                slice_result = checkpoint(app, arm, .5, now-1, initial_custody)
                stations.extend(slice_result[0])
                markets.extend(slice_result[1])
                reconciliations.append(slice_result[2])

            def stop(stage, cycle):
                if stage == "batch_committed":
                    raise InterruptedError(f"fixture interrupted cycle {cycle}")

            sql_count = [0]
            began = time.perf_counter()
            if window == 97:
                try:
                    cargo_admission.stock(app, stop)
                except InterruptedError:
                    with closing(app.db()) as con:
                        interruption = dict(con.execute("""SELECT COUNT(*) batches, SUM(ordinary_awbs+strategic_awbs) awbs
                                                            FROM cargo_stock_batches""").fetchone())
                assert interruption and interruption["batches"] > 0
            result = cargo_admission.stock(app)
            assert result["cycle"] == now
            shared = result.get("proportional_allowances", {})
            for bound in shared.values():
                assert bound["ordinary_initial_lbs"] + bound["strategic_initial_lbs"] <= bound["capacity_lbs"]
                assert bound["ordinary_admitted_lbs"] + bound["strategic_admitted_lbs"] <= bound["capacity_lbs"]
            statuses.append(dict(window=window, sql_statements=sql_count[0], elapsed_ms=(time.perf_counter()-began)*1000,
                **{k: result[k] for k in ("cycle", "created", "withdrawn", "committed_batches", "writer_ms",
                    "writer_wait_ms", "worker_ms", "worker_cpu_ms", "ordinary_admitted_lbs", "strategic_admitted_lbs")},
                shared_allowances=shared))
            sql_count = None
    assert len(statuses) == 144
    assert all(row["protected_intact"] and row["duplicate_awbs"] == row["allowance_overruns"] == row["unaccounted_awbs"] == 0
               for row in reconciliations)
    return dict(stations=stations, markets=markets, reconciliation=reconciliations, windows=statuses, interruption=interruption)


def write_csv(path, rows):
    columns = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, columns)
        writer.writeheader()
        writer.writerows(rows)


def orchestrate(baseline, candidate, output):
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output, prefix="isolated-") as tmp:
        root = Path(tmp)
        seed_data = root/"seed"
        seed_data.mkdir()
        script = Path(__file__).resolve()
        environment = dict(os.environ, PAC_CARGO_ADMISSION="planned", PAC_OTTO_EXECUTION="inline")
        for name in ("PAC_STAGING", "PAC_WAREHOUSE_EXPERIMENT", "PAC_PUBLIC"):
            environment.pop(name, None)

        def invoke(checkout, arm, data):
            subprocess.run([sys.executable, str(script), "--child", str(checkout), arm, str(output)],
                           env=environment | {"PAC_DATA_DIR": str(data)}, cwd=checkout, check=True)

        invoke(baseline, "seed", seed_data)
        digest = sha256((seed_data/"logbook.db").read_bytes()).hexdigest()
        for arm, checkout in (("A", baseline), ("A-candidate", candidate), ("B", candidate),
                              ("C", candidate), ("D", candidate)):
            data = root/arm
            shutil.copytree(seed_data, data)
            assert sha256((data/"logbook.db").read_bytes()).hexdigest() == digest
            invoke(checkout, arm, data)
    results = {arm: json.loads((output/f"{arm}.json").read_text()) for arm in ("A", "A-candidate", "B", "C", "D")}
    before, after = results["A"], results["A-candidate"]
    for key in ("stations", "markets"):
        # Descriptive profile names are added by the candidate. Compare the underlying behavior.
        assert [{k: v for k, v in row.items() if k not in ("arm", "pressure_profile")} for row in before[key]] == [
            {k: v for k, v in row.items() if k not in ("arm", "pressure_profile")} for row in after[key]], key
        write_csv(output/f"{key}.csv", [row for arm in results.values() for row in arm[key]])
    target = lambda data: {(r["hour"], r["origin"], r["destination"]): r["target_lbs"]
                           for r in data["markets"] if r["target_lbs"] is not None}
    assert all(target(data) == target(before) for data in results.values())
    (output/"windows.json").write_text(json.dumps({
        "matched_database_sha256": digest, "arms": {arm: {k: v for k, v in result.items() if k not in ("stations", "markets")}
                                                   for arm, result in results.items()}}, indent=2))


if __name__ == "__main__":
    if sys.argv[1] == "--child":
        checkout, arm, output = sys.argv[2:]
        sys.path[:0] = [checkout, str(Path(checkout)/"tests")]
        import app
        app.ROUTES = {name: app.ROUTES[name] for _, lanes in AIRPORTS.values() for name in lanes.split()}
        if arm == "seed":
            seed(app)
        else:
            data = run(app, arm)
            (Path(output)/f"{arm}.json").write_text(json.dumps(data, indent=2))
        print(f"Finished {arm}", flush=True)
    else:
        orchestrate(*(Path(value).resolve() for value in sys.argv[1:]))
