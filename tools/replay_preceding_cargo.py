"""Replay the preceding PAC 7+7-day study from its original Git worktree."""
from argparse import ArgumentParser
from contextlib import contextmanager, redirect_stdout
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

INPUT = Path(__file__).resolve().parents[1] / "docs/dc-04/sustainability-inputs.json"


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path,help="A Git worktree at the documented upstream revision.")
    parser.add_argument("demand",choices=("balanced","outstation150","expanded_proxy"))
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    inputs=json.loads(INPUT.read_text(encoding="utf-8"))
    base=args.source.resolve()
    head=subprocess.check_output(["git","rev-parse","HEAD"],cwd=base,text=True).strip()
    if head!=inputs["published_baseline_revision"] or subprocess.check_output(
            ["git","status","--porcelain","--untracked-files=no"],cwd=base,text=True).strip():
        parser.error("Use a clean source worktree at the documented upstream revision.")
    sys.path.insert(0,str(base))
    from tools import cargo_calibrate as original

    @contextmanager
    def local_packing(source, seed):
        with packing(source,seed), patch.dict(original.cargo_network._ctx,partner=None,handoff=None):
            yield

    packing=original.packing_context
    edits=dict(overrides=inputs["overrides"],fields=inputs["demand"][args.demand])
    with TemporaryDirectory(prefix="cargo-preceding-",dir=args.output.resolve().parent) as directory:
        os.environ.update(PAC_DATA_DIR=directory,PAC_STAGING="1")
        with redirect_stdout(sys.stderr):
            import app
            start=original.datetime.fromisoformat(original.START).replace(tzinfo=original.timezone.utc).timestamp()
            default=original.Inputs.load(None,base/"data")
            land=original.land
            otto=[]

            def record_arrival(con, app, flight):
                identity, economics = land(con,app,flight)
                if flight[6] and start<=app.time.time()<start+original.DAY*original.MEASURE_DAYS:
                    otto.append(economics["profit"])
                return identity,economics

            with patch.object(original,"packing_context",local_packing), patch.object(original,"WARMUP_DAYS",7), \
                    patch.object(original,"land",record_arrival):
                result=original.simulate(app,edits,"balanced",231,start,default)
            result["otto_by_flight"]=dict(flights=len(otto),profitable=sum(value>0 for value in otto),
                                          contribution_usd=round(sum(otto),2))
    with args.output.open("x",encoding="utf-8") as file:
        json.dump(result,file,indent=2,allow_nan=False)
        file.write("\n")


if __name__=="__main__":
    main()
