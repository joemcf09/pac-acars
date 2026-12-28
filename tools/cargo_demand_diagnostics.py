"""Evaluate raw and portfolio commercial demand over the full PAC catalogue."""
from argparse import ArgumentParser
from collections import Counter
from contextlib import closing, redirect_stdout
from datetime import datetime
from functools import lru_cache
import json
import os
from pathlib import Path
import resource
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

from cargo_sustainability import INPUT, ROOT, UTC, cargo_demand_study as study, patch_replay
import cargo_management
import cargo_markets
import cargo_orders
import cargo_supply


def portfolio(graph, model, app, config, now, reusable, experiment, parameter, evidence, origins):
    telemetry = Counter()
    choices = study.alternative_choices(cargo_supply.tender_choices, experiment, parameter, reusable, telemetry)
    totals, trace = Counter(), {}
    for origin in origins:
        entries = choices(graph, model, origin, {}, {}, now, app.FLEET, evidence, {}, config, cargo_orders.HUBS)
        rates = cargo_supply.shared_frequencies(entries)
        by_destination = Counter()
        for (market, _, typical, _), rate in zip(entries, rates):
            by_destination[market.final] += rate * typical
        totals["origins_with_tenders"] += bool(by_destination)
        totals["markets"] += len(by_destination)
        totals["portfolio_lbs_day"] += sum(by_destination.values())
        for dep, arr in study.TRACE_LANES:
            if dep == origin:
                trace[f"{dep}>{arr}"] = round(by_destination[arr], 2)
    return {"totals": dict(totals), "trace_lbs_day": trace, "pool": dict(telemetry)}


def run(app, inputs):
    from contextlib import ExitStack
    from tools.cargo_calibrate import stage_timetable
    import random

    settings = dict(app.DEFAULT_SETTINGS, unified_persistent_cargo=True, volumetric_loading=True)
    defaults, _ = cargo_management.inherited(settings, cargo_orders.policy(settings))
    config = cargo_management.proposed(defaults, {"overrides": inputs["overrides"]}, app.AIRPORTS)
    at = datetime.fromisoformat(inputs["measured_start_utc"]).replace(tzinfo=UTC)
    all_routes = [*app.ROUTES.values()]
    clock = time.perf_counter()
    with closing(app.db()) as con, con:
        now = at.timestamp()
        stage_timetable(con, app, at, at, random.Random(231))
        rostered = app.commercial_connectivity(con, now)
    graph = cargo_supply.network(all_routes)
    raw = {tag: study.starvation_trace(app, all_routes, controls, at.date())
           for tag, controls in (("neutral_overrides", defaults), ("documented_overrides", config))}
    reusable = frozenset((dep, arr, None) for dep, arr in study.TRACE_LANES
                         if (arr, None) in graph.edges.get(dep, {}))
    model = cargo_markets.DemandModel(config["participation"], at.date(),
                                   season_factor=1+config["fields"]["season_pct"]/100)
    with ExitStack() as stack:
        patch_replay(app, all_routes, 231, stack)
        options = {"A": (1,), "B": study.THIN_BASELINES, "C": study.FREQUENCY_FLOORS,
                   "D": study.POOL_SCALES, "E": study.POOL_SCALES}
        variants = []
        local_origins = sorted({dep for dep, _ in study.TRACE_LANES} & set(graph.edges))
        for experiment, parameters in options.items():
            for parameter in parameters:
                scope = sorted(graph.edges) if (experiment, parameter) in (("A", 1), ("D", 1), ("E", 1)) else local_origins
                for departures in (0, 1, 3):
                    frequency = {lane:departures/7 for lane in reusable}
                    cpu, start = time.process_time(), time.perf_counter()
                    result = portfolio(graph, model, app, config, now, reusable, experiment, parameter, frequency, scope)
                    variants.append(dict(model=experiment, parameter=parameter, origins=len(scope),
                                         evidence_week=departures, wall_seconds=time.perf_counter()-start,
                                         cpu_seconds=time.process_time()-cpu, **result))
    return dict(raw_trace=raw, results=variants, full_network=dict(routes=len(all_routes), origins=len(graph.edges),
        sectors=sum(len(destinations) for destinations in graph.edges.values()),
        commercial_fixture_profiles=len(rostered)), wall_seconds=time.perf_counter()-clock,
        peak_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="cargo-diagnostics-",dir=args.output.resolve().parent) as directory:
        os.environ.update(PAC_DATA_DIR=directory,PAC_STAGING="1")
        with redirect_stdout(sys.stderr):
            import app
            data = run(app, json.loads(INPUT.read_text()))
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(data,file,indent=2,allow_nan=False)
        file.write("\n")


if __name__ == "__main__":
    main()
