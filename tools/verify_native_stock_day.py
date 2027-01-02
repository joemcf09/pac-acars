"""Exercise a bounded warehouse network for 48 normal simulated stock windows."""

import argparse
from collections import Counter
from contextlib import closing, redirect_stdout
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch
from uuid import UUID


ROOT = Path(__file__).resolve().parents[1]
NOW = 1798633800
ROUTES = ("PAC7001", "PAC6003", "PAC1419", "PAC1022")


def exercise(app):
    import cargo_admission
    import cargo_integrity_api
    import cargo_markets
    import cargo_station_admin
    from otto_fixtures import dispatch_body, policy, stock, submit
    from test_cargo_station_admin import Staff
    from test_staff_schedules import PASSWORD, json_ok

    app.SETTINGS_PATH.write_text(json.dumps(dict(
        app.DEFAULT_SETTINGS, unified_persistent_cargo=True, simplified_daily_cargo=True,
        calibrated_commodity_mix=True, warehouse_tariffs=True, volumetric_loading=True,
        enforce_airframes=True, enforce_pilot_location=False, enforce_ranks=False,
        require_type_ratings=False, require_release_signature=False,
    )))
    owner = Staff(app.app.test_client())
    clock = [NOW]
    with patch.object(time, "time", side_effect=lambda: clock[0]):
        json_ok(owner.client.post("/api/auth/setup", json={"password": PASSWORD}))
        owner.save({"VHHH": {"capacity_lbs": 800_000, "organic_export_enabled": True,
                   "organic_export_lbs_day": 150_000, "organic_export_additional": True,
                   "organic_export_distribution": dict.fromkeys(cargo_markets.REGION_NAMES, 0) | {"NA": 100},
                   "organic_export_gateways": ["PANC"], "organic_export_justification": "Isolated stock day"}})
        protected_frame, partner_frame = stock(app, 2, now=NOW, weight_lbs=2000)
        with closing(app.db()) as con, con:
            con.execute("""UPDATE cargo_shipments SET status='BOOKED', reserved_booking_key='fixture-protection'
                WHERE id=?""", (protected_frame[1],))
            con.execute("""UPDATE cargo_shipments SET booking_key='INTERLINE:fixture',
                data=json_set(data,'$.interline',json('{"from_va":"SYNTH"}')) WHERE id=?""", (partner_frame[1],))

        def protected(con):
            return [dict(row) for row in con.execute("""SELECT awb,status,reserved_booking_key,data FROM cargo_shipments
                WHERE id IN (?,?) ORDER BY awb""", (protected_frame[1], partner_frame[1]))]

        with closing(app.db()) as con:
            before = protected(con)
        app.ROUTES = {key: app.ROUTES[key] for key in ROUTES}
        with patch.object(cargo_station_admin, "uuid4", return_value=UUID(int=1)):
            preview = owner.preview("VHHH", action="stock", mode="pounds", target=25_000)
            manual = json_ok(owner.execute("VHHH", preview))
            assert json_ok(owner.execute("VHHH", preview))["replayed"]
        assert manual["result"]["awbs"] > 0
        windows = []
        for index in range(48):
            clock[0] = NOW + (index + 1) * app.cargo_orders.TICK_S
            result = cargo_admission.stock(app)
            assert result.get("cycle") == clock[0], (index, result)
            windows.append(dict(cycle=result["cycle"], created=result["created"], writer_ms=result["writer_ms"],
                                markets=result["daily_markets_visited"]))
        with closing(app.db()) as con:
            markets = [dict(row) for row in con.execute("""SELECT period,origin,destination,reference_lbs,roll,
                directional,seasonal,target_lbs,allowance_lbs,generated_lbs,generated_awbs
                FROM cargo_daily_markets ORDER BY period,origin,destination""")]
            rows = list(con.execute("""SELECT id,awb,booking_key,status,data FROM cargo_shipments
                ORDER BY created_at,awb"""))
            assert protected(con) == before
            assert len({row["awb"] for row in rows}) == len(rows)
            assert con.execute("SELECT COUNT(*) FROM cargo_stock_batches").fetchone()[0] == 0
            definitions = {row["awb"]: row for row in cargo_integrity_api.classification_rows(con)}
        output = []
        id_by_source = {}
        for row in rows:
            if row["id"] in (protected_frame[1], partner_frame[1]):
                continue
            data = json.loads(row["data"])
            definition = definitions.get(row["awb"], {})
            source = data.get("generation_source") or ("manual" if data.get("manual_stock") else "ordinary")
            if row["status"] == "AT_STATION" and data["destination"]["icao"] == "PANC":
                id_by_source.setdefault(source, []).append(row["id"])
            output.append(dict(source=source, commodity=data["contents"], pounds=data["weight_lbs"],
                               pieces=data["pieces"], chg_kg=data["awb_doc"]["chg_kg"], shc=data["shc"],
                               classification=definition.get("classification"), reasons=definition.get("reason_codes", [])))
        # Use the generated stock in both real preview paths. Preserve distinct
        # picks when the day produces more than one shipment for this sector.
        choices = list(dict.fromkeys(i for ids in id_by_source.values() for i in ids))
        assert len(choices) >= 2
        assert {"manual", "daily_scheduled", "strategic_export"} <= {row["source"] for row in output}, Counter(
            row["source"] for row in output)
        frame, _, _ = stock(app, 1, now=clock[0], weight_lbs=300)[0]
        human_ids = choices[:2]
        human = json_ok(owner.client.post("/api/plan/loadsheet", json=dict(
            mission_id="PAC7001", aircraft="B77F", airframe=frame, cargo_transfer_ids=human_ids)))
        nonce = policy(owner.client, True, 5)
        _, reviewed = submit(owner.client, nonce, dispatch_body("PAC7001", (frame, choices[-1], "")), commit=False)
        assert {row["shipment_id"] for row in human["shipments"]} == set(human_ids)
        assert {row["shipment_id"] for row in reviewed["shipments"]} == {choices[-1]}
    return dict(manual_awbs=manual["result"]["awbs"], manual_lbs=manual["result"]["lbs"], windows=windows,
                markets=markets, sources=Counter(row["source"] for row in output), orders=output,
                protected_awbs_preserved=len(before), duplicate_awbs=0,
                human_load=human["totals"], otto_awbs=len(reviewed["shipments"]))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--checkout", type=Path, default=ROOT)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    root = args.checkout.resolve()
    sys.path[:0] = [str(root), str(root / "tests")]
    with TemporaryDirectory(dir=args.output.parent, prefix="uld01c2-stock-") as folder, redirect_stdout(sys.stderr):
        os.environ.update(PAC_DATA_DIR=folder, PAC_STAGING="1", PAC_PUBLIC="0", PAC_CARGO_ADMISSION="planned")
        shutil.copy2(root / "data/runways.json", Path(folder, "runways.json"))
        import app
        assert Path(app.__file__).parent == root
        report = exercise(app)
    report["revision"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
