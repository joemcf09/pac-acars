"""Isolated feasibility experiment for multiplying legacy native-order route weights.

Run with python tests/cargo_market_cohort.py. Uses the real generator in a new
temporary test database, rolls every paired cycle back, and reports aggregates.
"""
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import random
import shutil
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

ROOT = Path(__file__).resolve().parent.parent
ORIGINS = ("PANC", "KCVG", "KMIA", "VHHH")
CYCLES = 80
START = datetime(2027, 6, 1, tzinfo=timezone.utc)


def compare():
    sys.path.insert(0, str(ROOT))
    import app as A
    import cargo_markets as M
    import cargo_orders as O

    model = M.DemandModel(M.PAC_EXAMPLE, START.date())
    routes = list(A.ROUTES.values())
    candidates = M.candidate_routes(routes)
    market = {pair: model.lane(*pair).weight for pair in candidates}
    pilot = {"id": "PAC-OPS", "name": "Synthetic Dispatch", "rank": "Captain"}
    modes = ("legacy", "shadow")
    zero_profile = dict.fromkeys(M.REGION_NAMES, 0)
    counts = {(mode, code): Counter() for mode in modes for code in ORIGINS}
    selection = {(mode, code): Counter() for mode in modes for code in ORIGINS}

    class ShadowRandom(random.Random):
        def choices(self, population, weights):
            scores = [m * market.get((r["origin"]["icao"], r["destination"]["icao"]), 0)
                      for r, m in zip(population, weights)]
            return super().choices(population, scores)

    make_order = O.make_order

    def cycle(con, number, mode, station, profile=None):
        deterministic_uuid = random.Random(f"dc-02-cohort-{number}-{station}")
        rng = ShadowRandom if mode == "shadow" else random.Random
        picked = Counter()

        def capture(con, route, *args, **kwargs):
            picked[route["destination"]["icao"]] += 1
            return make_order(con, route, *args, **kwargs)

        con.execute("SAVEPOINT sample")
        try:
            with (patch.object(O, "random", SimpleNamespace(Random=rng)),
                  patch.object(O, "uuid", SimpleNamespace(uuid4=lambda: UUID(int=deterministic_uuid.getrandbits(128)))),
                  patch.object(O, "stations", return_value=[station]),
                  patch.object(O, "make_order", capture)):
                now = START.timestamp() + number * O.TICK_S
                rules = {} if profile is None else {M.SETTING: profile}
                result = O.tick(con, routes, A.FLEET, pilot, rules, now=now)
            rows = con.execute("SELECT * FROM cargo_shipments ORDER BY awb").fetchall()
            assert 6 <= len(rows) <= 7 and result["created"] == len(rows) and not result["season"], result
            assert len({r["awb"] for r in rows}) == len(rows)
            return rows, picked
        finally:
            con.execute("ROLLBACK TO sample")
            con.execute("RELEASE sample")

    with closing(A.db()) as con:
        for station in ORIGINS:
            for number in range(CYCLES):
                for mode in modes:
                    t = time.perf_counter()
                    rows, picked = cycle(con, number, mode, station)
                    agg = counts[mode, station]
                    agg["seconds"] += time.perf_counter() - t
                    agg["awbs"] += len(rows)
                    agg["lbs"] += sum(r["gross_weight_lbs"] for r in rows)
                    selection[mode, station].update(picked)
                    if mode == "legacy" and number < 3:
                        unchanged, same_picks = cycle(con, number, "legacy", station, zero_profile)
                        assert unchanged == rows and same_picks == picked, (station, number)
    summary = {}
    for station in ORIGINS:
        row = {}
        for mode in modes:
            agg, picks = counts[mode, station], selection[mode, station]
            row[mode] = {"awbs": agg["awbs"], "lbs": round(agg["lbs"]), "runtime_s": round(agg["seconds"], 2),
                         "route_picks": picks.total(), "most_selected": picks.most_common(3)}
        row["mass_change_pct"] = round((row["shadow"]["lbs"] / row["legacy"]["lbs"] - 1) * 100, 2)
        summary[station] = row
    total = {mode: {key: sum(row[mode][key] for row in summary.values()) for key in ("awbs", "lbs")} for mode in modes}
    print(json.dumps({"cycles_per_origin_per_mode": CYCLES, "per_station": summary, "total": total}, indent=2))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-market-cohort-") as directory:
        shutil.copy2(ROOT / "data" / "runways.json", directory)
        os.environ["PAC_DATA_DIR"] = directory
        compare()
