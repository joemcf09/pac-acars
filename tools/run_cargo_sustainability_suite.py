"""Run or resume the predefined offline primary, organic and sensitivity grids."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path
import subprocess
import sys

REPLAY = Path(__file__).resolve().with_name("cargo_sustainability.py")
MODEL_PARAMETERS = (("A","1"),("B","3600"),("C","0.05"),("D","1"),("E","1"))


def jobs(study, roster):
    prefix = "" if roster=="broad" else "-representative"
    if study=="primary":
        for demand, seed, control in product(("balanced","outstation150","expanded_proxy","sparse"),
                                             (231,946),"ABCD"):
            yield f"primary{prefix}-{demand}-{seed}-{control}", [
                "--demand",demand,"--seed",str(seed),"--control",control]
    elif study in ("organic","cold-screen"):
        environments = ("cold","mixed") if study=="organic" else ("cold",)
        for seed, (model,parameter), environment in product((231,946,1619),MODEL_PARAMETERS,environments):
            phase = "cold3" if study=="cold-screen" else environment
            args = ["--seed",str(seed),"--experiment",model,"--parameter",parameter,"--environment",environment]
            yield f"organic{prefix}-{phase}-{seed}-{model}", args+(["--measured-days","3"] if study=="cold-screen" else [])
    elif study=="floors":
        for demand, floor, seed in product(("sparse","outstation200"),("0","0.5","1"),(231,946)):
            yield f"sensitivity{prefix}-{demand}-{seed}-{floor}",["--demand",demand,"--seed",str(seed),"--floor",floor]


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("study", choices=("primary","organic","cold-screen","floors"))
    parser.add_argument("--roster", choices=("broad","representative"),default="broad")
    parser.add_argument("--scratch",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--jobs",type=int,default=2)
    parser.add_argument("--only",help="Run cases whose filename contains this text.")
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    def run(spec):
        name, flags = spec
        target = args.output / (name+".json")
        if target.exists():
            return name, "retained", 0
        with (args.output / (name+".log")).open("a",encoding="utf-8") as log:
            result=subprocess.run([sys.executable,str(REPLAY),"--output",str(target),"--roster",args.roster,
                                   "--scratch",str(args.scratch),*flags],stdout=log,stderr=log,check=False)
        return name,"finished" if result.returncode==0 else "failed",result.returncode
    queue = [case for case in jobs(args.study,args.roster) if not args.only or args.only in case[0]]
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        errors = []
        for name,status,code in pool.map(run,queue):
            print(f"{name}: {status}",flush=True)
            if code:
                errors.append(name)
    if errors:
        raise SystemExit("See replay logs for " + ", ".join(errors))


if __name__=="__main__":
    main()
