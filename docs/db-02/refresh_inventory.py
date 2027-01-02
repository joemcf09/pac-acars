"""Refresh DB-00's scanner and add DB-02 store, risk and phase ownership."""
import argparse
import ast
from collections import Counter
import csv
import json
from pathlib import Path
import re
import runpy
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[2]
SECTION = Path(__file__).resolve().parent
DEFAULT_STORE = "primary logbook or its application consumer"
STORES = {
    "nav_import": "reference navigation",
    "nav_reference": "reference navigation",
    "nav_store": "reference navigation catalogue and immutable files",
    "nav_terminal": "reference navigation",
    "usage": "usage database",
    "problem_reports": "support database",
    "diagnostic_backups": "SQLite diagnostic projection and backup files",
    "diagnostic_projection": "SQLite diagnostic projection",
    "database_maintenance": "maintenance control and primary logbook",
    "database_compaction": "SQLite logbook and maintenance files",
    "database_maintenance_api": "SQLite logbook and maintenance files",
    "backup_inventory": "file-based backup",
    "mission_worker": "primary logbook and temporary planning snapshot",
    "pirep_storage_audit": "primary logbook read-only administration",
    "database_schema": "primary SQLite preparation",
}
PHASES = {
    "Connection": "DB-04",
    "Database context": "DB-04",
    "Provider use": "DB-02 / DB-04",
    "Import": "DB-04",
    "DDL": "DB-02",
    "Transaction": "DB-03",
    "Database file": "DB-04 / DB-05",
    "SQLite API": "DB-04",
    "HTTP dependency": "DB-04",
}
MARKERS = re.compile(r"\b(?:ATTACH|DETACH)\s+(?:DATABASE\s+)?(?:file:|\?|:memory:|[\x27\x22{])", re.I)
FIELDS = ("file", "symbol", "line", "scope", "domain", "operation", "store",
          "engine_dependency", "risk", "modernization_phase", "evidence")
DB02_DELTAS = (
    ("app.py", "prepare_database / database_prepared", "SQLite preparation markers and file identity",
     "primary logbook", "SQLite", "Medium", "DB-02"),
    ("database_schema.py", "component_versions / require_ready_sqlite", "Version and anchor validation",
     "primary logbook", "SQLite", "Medium", "DB-02"),
    ("operations_health.py", "up", "Read-only readiness and file identity checks",
     "primary logbook", "SQLite", "Medium", "DB-02"),
    ("pilot_dashboard.py", "register", "Reuse the existing PIREP count statement",
     "primary logbook", "SQLite", "Low", "DB-02"),
    ("database_provider.py", "select_rows", "DB-API read cursor and row ownership",
     "primary logbook and laboratory", "SQLite / PyMySQL", "Low", "DB-02"),
    ("database_reads.py", "read_projection", "Explicit matched projections",
     "primary logbook and laboratory", "SQLite / MariaDB 11.8", "Medium", "DB-02 / DB-04"),
    ("tools/db02/compile_schema.py", "build", "Compile reviewed MariaDB physical plan from the SQLite catalog",
     "laboratory", "SQLite catalog / InnoDB", "High", "DB-02 / DB-04"),
    ("tools/db02/lab.py", "connect / initialize / read_snapshot", "Private socket, journal, DDL and SELECT-only snapshots",
     "laboratory", "MariaDB 11.8 / PyMySQL", "High", "DB-02 / DB-04"),
    ("tools/db02/fixtures.py", "load_fixture / create_sqlite", "Typed fixture insert and frozen schema",
     "isolated synthetic fixtures", "SQLite / MariaDB 11.8", "Medium", "DB-02"),
    ("tools/db02/verify.py", "benchmark / readiness_experiments", "Disposable schemas and matched comparison",
     "isolated synthetic fixtures", "SQLite / MariaDB 11.8", "Low", "DB-02"),
)


def tag(row):
    path = Path(row["file"])
    operation = row["operation"]
    store = STORES.get(path.stem, DEFAULT_STORE)
    if path.parts[0] == "deploy":
        store = "file-based deployment, recovery or backup"
    deps = row["sqlite_features"] or row["dependency"]
    if row["scope"] == "tests":
        store = "isolated regression fixture"
    risk = row["complexity"]
    phase = PHASES.get(operation, "DB-02 / DB-04")
    if operation in {"commit", "rollback"} or "immediate" in deps.split(", "):
        phase = "DB-03"
    if operation in {"Corpus validation", "Attachment syntax"}:
        phase = "DB-02 / DB-04"
    if store in ("reference navigation", "reference navigation catalogue and immutable files",
                 "usage database", "support database"):
        phase = "retain separate SQLite store; reconsider DB-04"
    return [row[key] for key in FIELDS[:6]] + [store, deps, risk, phase, row["evidence"]]


def additional(root, scan):
    paths = subprocess.check_output(["git", "ls-files", "-z"], cwd=root).decode().split("\0")
    for name in sorted(filter(None, paths)):
        path = Path(name)
        if path.suffix != ".py" or path.parts[:2] == ("docs", "db-02"):
            continue
        source = (root / path).read_text(encoding="utf-8-sig", errors="replace")
        try:
            tree = ast.parse(source)
        except SyntaxError:
            continue
        scopes = [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
        for node in ast.walk(tree):
            operation = None
            if (isinstance(node, ast.ImportFrom) and node.module in {"sqlite3", "database_provider"}
                    or isinstance(node, ast.Import)
                    and any(alias.name in {"sqlite3", "database_provider"} for alias in node.names)):
                operation = "Provider use" if "database_provider" in ast.unparse(node) else "Import"
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                  and isinstance(node.func.value, ast.Name) and node.func.value.id == "database_provider"):
                operation = "Provider use"
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and MARKERS.search(node.value):
                operation = "Attachment syntax"
            if not operation:
                continue
            owners = [n for n in scopes if n.lineno <= node.lineno <= n.end_lineno]
            owner = min(owners, key=lambda n: n.end_lineno - n.lineno).name if owners else "<module>"
            scope = scan["area"](path)
            yield dict(file=name, symbol=owner, line=node.lineno, scope=scope, domain="database provenance",
                       operation=operation, sqlite_features="", dependency="SQLite or existing connection provider",
                       complexity="Medium" if scope == "server" else "Low", evidence=source.splitlines()[node.lineno-1].strip())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path, help="clean upstream checkout to inventory")
    parser.add_argument("scratch", type=Path, help="new directory for scanner intermediates")
    args = parser.parse_args()
    root = args.checkout.resolve()
    work = args.scratch.resolve()
    work.mkdir(parents=True, exist_ok=False)
    scan = runpy.run_path(str(root / "docs/db-00/inventory.py"))
    scan["scan"].__globals__.update(ROOT=root, OUT=work)
    shutil.copyfile(root / "docs/db-00/module-domains.csv", work / "module-domains.csv")
    scan["scan"]()
    counts = Counter()
    old = work / "dependencies.csv"
    with old.open(encoding="utf-8", newline="") as infile, (SECTION / "dependencies.csv").open(
            "w", encoding="utf-8", newline="") as outfile:
        from itertools import chain

        writer = csv.writer(outfile, lineterminator="\n")
        writer.writerow(FIELDS)
        for row in chain(csv.DictReader(infile), additional(root, scan)):
            writer.writerow(tag(row))
            counts[(row["scope"], row["operation"])] += 1
    measurements = json.loads((work / "source-measurements.json").read_text(encoding="utf-8"))
    measurements["classified_rows"] = sum(counts.values())
    measurements["classified_counts"] = {f"{scope}/{operation}": count for (scope, operation), count in counts.items()}
    fields = ("file", "symbol", "operation", "store", "engine_dependency", "risk", "modernization_phase")
    measurements["db02_candidate_dependencies"] = [dict(zip(fields, row, strict=True)) for row in DB02_DELTAS]
    (SECTION / "inventory-evidence.json").write_text(json.dumps(measurements, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
