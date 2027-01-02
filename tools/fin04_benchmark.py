"""Compare Finance readers on one matched synthetic database with an overlapping writer."""
from argparse import ArgumentParser
from contextlib import closing, nullcontext, redirect_stdout
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import benchmark_finance_telemetry as fixture
import finance_reporting as candidate


def stats(samples):
    ordered = sorted(samples)
    return dict(samples=len(samples), p50_ms=round(median(samples), 3),
                p95_ms=round(ordered[min(len(ordered)-1, int(len(ordered)*0.95))], 3))


def measure(path, baseline, rounds, control=False):
    readers = {"upstream": baseline, "candidate": baseline if control else candidate}
    actions = (("overview", "quarter"), ("statements", "quarter"), ("ledger", "annual"), ("fleet", "quarter"))
    result = {}
    for with_writer in (False, True):
        context = fixture.writer(path) if with_writer else nullcontext(([], []))
        with context as (writes, failures):
            timings = {}
            for name, period in actions:
                samples = {key: [] for key in readers}
                for i in range(rounds+2):
                    pair = list(readers.items())
                    if i % 2:
                        pair.reverse()
                    for key, reader in pair:
                        start = perf_counter()
                        with reader.snapshot(path) as (connection, _):
                            data = fixture.report(reader, connection, name, fixture.PERIODS[period])
                        if data is None:
                            raise RuntimeError(f"Missing {name} benchmark response.")
                        if i >= 2:
                            samples[key].append((perf_counter()-start)*1000)
                measurements = {key: stats(values) for key, values in samples.items()}
                base_p95 = measurements["upstream"]["p95_ms"]
                change = (measurements["candidate"]["p95_ms"]-base_p95)*100/base_p95
                timings[name] = {**measurements, "p95_change_pct": round(change, 1)}
        result["overlapping_writer" if with_writer else "readers_only"] = dict(
            reports=timings, writer=stats(writes) if writes else None, writer_failures=len(failures))
    return result


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--upstream", required=True)
    parser.add_argument("--flights", type=int, default=5000)
    parser.add_argument("--rounds", type=int, default=24)
    parser.add_argument("--control", action="store_true", help="Use the upstream reader for both arms.")
    args = parser.parse_args()
    baseline = ModuleType("baseline_fin04")
    source = subprocess.check_output(["git", "show", f"{args.upstream}:finance_reporting.py"], cwd=ROOT)
    exec(compile(source, "upstream/finance_reporting.py", "exec"), baseline.__dict__)
    with TemporaryDirectory(dir=args.scratch) as directory:
        os.environ["PAC_DATA_DIR"] = directory
        with redirect_stdout(sys.stderr):
            import app

            with closing(app.db()) as con:
                fixture.populate(con, args.flights, tuple(fixture.fixture_documents()))
                with con:
                    candidate.migrate(con)
        result = measure(app.DB_PATH, baseline, args.rounds, args.control)
        print(json.dumps(dict(upstream=args.upstream, human_rows=args.flights, control=args.control,
            fixture="matched FIN-03 synthetic logbook, enterprise disabled", cases=result), indent=2))


if __name__ == "__main__":
    main()
