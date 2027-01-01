"""Review new direct SQLite opens in top-level runtime Python modules."""

import ast
from pathlib import Path


# Keep the existing provider, legacy callers and specialized stores within their
# current allowance. See docs/db-01/dependencies.md for the exceptions by purpose.
DIRECT_OPENS = {
    "app.py": 1,
    "cargo_experience.py": 1,
    "cargo_integrity_api.py": 1,
    "cargo_programs.py": 1,
    "crew_planning.py": 1,
    "database_maintenance.py": 2,
    "database_provider.py": 2,
    "diagnostic_backups.py": 3,
    "finance_reporting.py": 1,
    "group_flight.py": 1,
    "mission_worker.py": 5,
    "nav_import.py": 1,
    "nav_reference.py": 1,
    "nav_store.py": 1,
    "network_dashboard.py": 3,
    "operations_health.py": 4,
    "pirep_storage_audit.py": 1,
    "problem_reports.py": 2,
    "rotation_planner.py": 1,
    "seed_board.py": 2,
    "usage.py": 1,
    "va.py": 2,
}


def direct_calls(path):
    nodes = list(ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))))
    modules = {alias.asname or alias.name
               for node in nodes if isinstance(node, ast.Import)
               for alias in node.names if alias.name == "sqlite3"}
    aliases = {alias.asname or alias.name
               for node in nodes if isinstance(node, ast.ImportFrom) and node.module == "sqlite3"
               for alias in node.names if alias.name == "connect"}
    calls = []
    for node in nodes:
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        module_connect = (isinstance(func, ast.Attribute) and func.attr == "connect"
                          and isinstance(func.value, ast.Name) and func.value.id in modules)
        if module_connect or isinstance(func, ast.Name) and func.id in aliases:
            calls.append(node.lineno)
    return sorted(calls)


def test_new_direct_sqlite_opens_require_review():
    root = Path(__file__).resolve().parents[1]
    excess = []
    for path in sorted(root.glob("*.py")):
        lines = direct_calls(path)
        allowed = DIRECT_OPENS.get(path.name, 0)
        if len(lines) > allowed:
            excess.append(f"{path.name}: {len(lines)} calls, {allowed} reviewed, lines {lines}")
    assert not excess, ("Use app.db() or document the engine-specific exception in docs/db-01/dependencies.md "
                        "and update the reviewed allowance.\n" + "\n".join(excess))
