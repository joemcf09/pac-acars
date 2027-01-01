"""Inventory tracked source and inspect the SQLite catalog in a disposable PAC directory."""
import argparse
import ast
from collections import Counter, defaultdict
from contextlib import closing
import csv
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
DDL = re.compile(r"\b(?:CREATE\s+(?:(?:TEMP(?:ORARY)?|UNIQUE|VIRTUAL)\s+)?(?:TABLE|INDEX|VIEW|TRIGGER)|ALTER\s+TABLE|DROP\s+(?:TABLE|INDEX|VIEW|TRIGGER))\s+(?:IF\s+(?:NOT\s+)?EXISTS\s+)?([\w.]+)", re.I)
PATTERNS = {
    "ignore": r"\bINSERT\s+OR\s+IGNORE\b",
    "replace": r"\b(?:INSERT\s+OR\s+REPLACE|REPLACE\s+INTO)\b",
    "upsert": r"\bON\s+CONFLICT\b",
    "autoincrement": r"\bAUTOINCREMENT\b|\bsqlite_sequence\b",
    "rowid": r"\b(?:rowid|_rowid_|oid)\b",
    "pragma": r"\bPRAGMA\s+\w+",
    "catalog": r"\b(?:sqlite_schema|sqlite_master|sqlite_temp_master|sqlite_temp_schema|sqlite_autoindex\w*|dbstat)\b",
    "immediate": r"\bBEGIN\s+IMMEDIATE\b",
    "exclusive": r"\bBEGIN\s+EXCLUSIVE\b",
    "date": r"\b(?:strftime|julianday|unixepoch|datetime|timediff|date|time)\s*\(|'unixepoch'",
    "concat": r"\|\|",
    "temporary": r"\bCREATE\s+TEMP(?:ORARY)?\b",
    "json": r"\bjson_\w+\s*\(|\bjson_each\b|->>",
    "blob": r"\bBLOB\b|\bzeroblob\s*\(",
    "cte": r"\bWITH\s+(?:RECURSIVE\s+)?\w+\s*(?:\([^)]*\)\s*)?AS\s*(?:NOT\s+MATERIALIZED\s*)?\(",
    "window": r"\bOVER\s*\(",
    "fts": r"\b(?:fts[345]|MATCH\s+AGAINST)\b",
    "generated": r"\bGENERATED\s+ALWAYS\b",
    "boolean": r"\b(?:BOOLEAN|BOOL)\b",
    "collation": r"\bCOLLATE\s+\w+",
    "affinity": r"\b(?:typeof\s*\(|CAST\s*\([\s\S]*?\bAS\s+TEXT\b)",
    "float": r"\b(?:REAL|FLOAT|DOUBLE)\b",
    "placeholder": r"\?",
    "partial-index": r"\bCREATE\s+(?:UNIQUE\s+)?INDEX\b[^;]*?\bWHERE\b",
    "index-hint": r"\b(?:INDEXED\s+BY|NOT\s+INDEXED)\b",
    "returning": r"\bRETURNING\b",
    "vacuum": r"\bVACUUM\b",
    "null-order": r"\bNULLS\s+(?:FIRST|LAST)\b",
    "operator/function": r"\b(?:GLOB|REGEXP|group_concat\s*\(|iif\s*\(|ifnull\s*\(|instr\s*\()",
}
RX = {key: re.compile(value, re.I) for key, value in PATTERNS.items()}
SQL = re.compile(r"\b(?:SELECT\s+(?:[\w*(']|\{)|UPDATE\s+[\w{]+\s|INSERT\s+(?:OR\s+\w+\s+)?INTO\b|DELETE\s+FROM\b|PRAGMA\s+\w+|BEGIN\s+(?:IMMEDIATE|EXCLUSIVE)\b|WITH\s+RECURSIVE\b|CREATE\s+(?:VIRTUAL\s+|TEMP(?:ORARY)?\s+|UNIQUE\s+)?(?:TABLE|INDEX|VIEW|TRIGGER)\b|ALTER\s+TABLE\b|VACUUM\b)", re.I)
ACTIONS = {"execute", "executemany", "executescript", "commit", "rollback", "cursor",
           "backup", "set_progress_handler", "set_trace_callback", "blobopen",
           "create_function", "create_aggregate", "create_collation", "interrupt"}
BRAND = re.compile(
    r"pagani(?:[ ._-]+(?:air[ ._-]+cargo|remote[ ._-]+aviation))?|(?:[\w.-]+\.)?pac-va\.com|"
    r"\b(?:PAC\d{2,}|PACLD|PACOPS|PGI\d*|KCVG|LIMC|PRA\d{2,})\b|"
    r"pac[_-](?:wordmark|logo|session|acars|banner|stage|ops)|pacacars:|901-(?=[\d{])",
    re.I,
)
ADAPTER = {"Row", "Error", "DatabaseError", "OperationalError", "IntegrityError",
           "Connection", "sqlite_version_info", "sqlite_version"}
SHELL = re.compile(r"sqlite3|logbook\.db\b|usage\.db\b|\.sqlite3?\b|PAC_DATA_DIR|database_compaction\.py|run_tests\.py", re.I)
ROUTES = re.compile(r"/api/(?:site\b|login\b|logout\b|login/|staff\b|va\b|acars\b|dispatch\b|logbook\b|pirep\b|booking\b|book\b|planning\b|fleets?\b|cargo\b|communications\b|hoppie\b|finance\b|stats\b|problem-reports\b|wallet\b|career\b|awards\b|mx\b|schedule\b|interline\b|otto\b|tablet\b|stock\b|missions?\b|trips\b|liveries\b|usage\b|pilot\b|loadplan\b|groups?\b|network\b|backup\b)", re.I)
ADMIN = set("backup_inventory database_compaction database_maintenance database_maintenance_api diagnostic_backups diagnostic_projection pirep_storage_audit stock_diagnostics".split())
REBUILD = set("app mission_worker finance_reporting planning_snapshots operations_health network_dashboard otto_worker cargo_worker acmi acmi_fleet va schedules schedule_admin diagnostic_backups database_maintenance_api database_maintenance database_compaction cargo_integrity_api problem_reports planning_api".split())
DIRECT_OWNER = re.compile(r"\b(?:con|conn|connection|db|cur|cursor|control|live|source|snap(?:shot)?|target|output|writer|probe|read(?:er|only)?|copy|stage|cloned?|c|d|s|a|b|dst|dest|src|sql|inmem|mem|report)\w*\b", re.I)


def area(path):
    if path.parts[0] in {"tests", "docs", "tools", "deploy", "acars_client", ".github", "static", "templates"}:
        return path.parts[0]
    return "server" if path.suffix == ".py" else "launcher"


def domains():
    result = {}
    with (OUT / "module-domains.csv").open(newline="") as file:
        for row in csv.DictReader(file):
            for module in row["modules"].split():
                result[module] = row["domain"]
    return result


def judgment(path, operation, flags, scope):
    if scope in {"tests", "docs", "tools", ".github"}:
        return ("Verification and tooling", "Review per case", "Use a backend fixture or retain as SQLite-only tooling",
                "Low–medium", "Run selected baseline and cross-backend coverage")
    if operation == "HTTP dependency":
        return ("Indirect dependency", "Preserve endpoint contracts and retry semantics", "Keep API contract and run parity checks",
                "Low", "Exercise endpoint and response parity")
    if path.stem in ADMIN or scope == "deploy" or {"vacuum", "exclusive"} & flags:
        return ("SQLite administration", "Filesystem and snapshot/maintenance boundaries", "Dispatch through engine maintenance services",
                "High", "Restore, interruption, integrity and authorization")
    if path.stem in REBUILD and (operation in {"Connection", "Database context"} or flags & {"catalog", "pragma", "immediate"}):
        return ("Architectural redesign", "Connection, transaction or snapshot contract crosses layers",
                "Introduce explicit capability and caller-owned transaction", "High", "Multi-process snapshot/transaction and failure parity")
    if operation in {"commit", "rollback", "Transaction"} or "immediate" in flags:
        return ("Concurrency-dependent", "Review enclosing transaction, lock order and retry unit",
                "Lock authoritative rows, enforce invariants and retry complete transaction", "High",
                "Two-connection interleaving, crash and duplicate delivery")
    if flags - {"placeholder", "cte", "window", "blob", "float"} or operation in {"Connection", "SQLite API", "Database file", "executescript"}:
        return ("Dialect or driver", "Inspect implicit transactions, result types and failure handling",
                "Translate schema/SQL or use the driver adapter", "Medium", "Values, collations, constraint failures and result shape")
    if operation == "Database context":
        return ("Indirect dependency", "Inherits caller/provider transaction or read snapshot", "Retain dependency through typed context",
                "Low–medium", "Exercise entry point with both connection providers")
    return ("Potentially portable access", "Confirm statement scope, ordering and row handling", "Keep SQL after semantic fixture tests",
            "Low–medium", "Compare committed outcomes and returned values")


class Scan(ast.NodeVisitor):
    def __init__(self, path, source, emit):
        self.path = path
        self.source = source
        self.emit = emit
        self.stack = []
        self.sqlite = {"sqlite3"}
        self.connect = set()
        self.lines = source.splitlines()

    def visit_Import(self, node):
        for name in node.names:
            if name.name == "sqlite3":
                self.sqlite.add(name.asname or name.name)

    def visit_ImportFrom(self, node):
        if node.module == "sqlite3":
            self.connect.update(name.asname or name.name for name in node.names if name.name == "connect")

    def add(self, node, operation, evidence, flags=()):
        self.emit(".".join(self.stack) or "<module>", node.lineno, operation, evidence, set(flags))

    def scoped(self, node):
        self.stack.append(node.name)
        self.generic_visit(node)
        self.stack.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = scoped

    def visit_Call(self, node):
        func = node.func
        bound = func.attr if isinstance(func, ast.Attribute) else ""
        receiver = ast.unparse(func.value) if bound else ""
        if (bound == "connect" and receiver in self.sqlite
                or isinstance(func, ast.Name) and func.id in self.connect):
            self.add(node, "Connection", ast.unparse(node))
        elif bound in ACTIONS and (
            DIRECT_OWNER.search(receiver)
            or bound in {"executescript", "executemany", "set_progress_handler", "blobopen"}
            or (node.args and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str) and SQL.search(node.args[0].value))
        ):
            self.add(node, bound, ast.unparse(node))
        elif (
            isinstance(func, ast.Name) and func.id in {"db", "connect", "_db", "_con", "prepare_database"}
            or bound == "db"
            or (isinstance(func, ast.Subscript) and isinstance(func.slice, ast.Constant)
                and func.slice.value in {"db", "DB_PATH"})
        ):
            self.add(node, "Database context", ast.unparse(func))
        self.generic_visit(node)

    def visit_Attribute(self, node):
        if isinstance(node.value, ast.Name) and node.value.id in self.sqlite and node.attr in ADAPTER:
            self.add(node, "SQLite API", ast.unparse(node))
        if node.attr in {"lastrowid", "row_factory", "in_transaction", "total_changes"}:
            self.add(node, "SQLite API", ast.unparse(node))
        self.generic_visit(node)

    def visit_Subscript(self, node):
        if isinstance(node.slice, ast.Constant) and node.slice.value in {"DB_PATH", "db"}:
            self.add(node, "Database context", ast.unparse(node))
        self.generic_visit(node)

    def visit_JoinedStr(self, node):
        value = "".join(part.value if isinstance(part, ast.Constant) else "{" + ast.unparse(part.value) + "}"
                        for part in node.values)
        self.visit_Constant(ast.copy_location(ast.Constant(value=value), node))

    def visit_Constant(self, node):
        if not isinstance(node.value, str):
            return
        value = node.value.strip()
        if SQL.search(value) and not (
            node.col_offset < len(self.lines[node.lineno - 1])
            and re.match(r'\s*[rRuU]?(?:"""|\x27\x27\x27)', self.lines[node.lineno - 1])
            and (not self.stack or node.lineno > 1 and self.lines[node.lineno - 2].lstrip().startswith(("def ", "class ")))
        ):
            flags = [key for key, rx in RX.items() if rx.search(value)]
            operation = "DDL" if DDL.search(value) else "Transaction" if value.startswith(("BEGIN", "SAVEPOINT")) else "SQL text"
            self.add(node, operation, value, flags)
        elif re.search(r"logbook\.db\b|usage\.db\b|\.sqlite3?\b|mode=ro|db-wal|db-shm", value):
            self.add(node, "Database file", value)
        for match in ROUTES.finditer(value):
            self.add(node, "HTTP dependency", match.group())


def write_json(name, obj):
    (OUT / name).write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def scan():
    files = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    mapping = domains()
    counts = defaultdict(Counter)
    files_by_scope = defaultdict(set)
    direct_owners = defaultdict(set)
    sql_sites = defaultdict(set)
    schema_sites = []
    unresolved = []
    branding = []
    with (OUT / "dependencies.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(("file", "symbol", "line", "scope", "domain", "operation", "dependency", "operational_purpose",
                         "sqlite_features", "transaction_concurrency", "mariadb_approach", "complexity", "tests", "evidence"))
        for name in sorted(files):
            if not name or name.startswith("docs/db-00/"):
                continue
            path = Path(name)
            if path.parts[0] not in {"tests", "docs", "tools"} and path.suffix in {
                ".py", ".html", ".js", ".json", ".css", ".sh", ".bat", ".ps1", ".iss", ".service", ".conf", ".svg"
            }:
                for number, line in enumerate((ROOT / path).read_text(encoding="utf-8-sig", errors="replace").splitlines(), 1):
                    markers = sorted(set(match.group() for match in BRAND.finditer(line)))
                    if markers:
                        branding.append((name, number, " | ".join(markers)))
            if path.suffix not in {".py", ".sh", ".bat", ".ps1", ".conf", ".service", ".timer", ".yml", ".yaml",
                                  ".js", ".html", ".sql", ".lua", ".spec"}:
                continue
            scope = area(path)
            source = (ROOT / path).read_text(encoding="utf-8-sig", errors="replace")
            found = set()

            def emit(symbol, line, operation, raw, flags):
                evidence = " ".join(raw.split())
                found.add((line, symbol, operation, evidence[:300].rstrip(), tuple(sorted(flags))))
                if operation == "DDL":
                    for match in DDL.finditer(raw):
                        schema_sites.append({"name": match.group(1), "file": name, "symbol": symbol,
                                             "line": line + raw[:match.start()].count("\n"), "operation": match.group(0)})
                if scope in {"server", "deploy", "launcher"} and operation in {"DDL", "SQL text", "Transaction"}:
                    for flag in flags:
                        sql_sites[flag].add((name, line))

            if path.suffix == ".py":
                try:
                    Scan(path, source, emit).visit(ast.parse(source))
                except SyntaxError as error:
                    unresolved.append(f"{name}:{error.lineno}: {error.msg}")
            else:
                symbol = "<script>"
                for line, raw in enumerate(source.splitlines(), 1):
                    declaration = re.match(r"^\s*(?:async\s+)?(?:function|def)\s+(\w+)", raw)
                    if declaration:
                        symbol = declaration.group(1)
                    if path.suffix in {".js", ".html", ".lua"}:
                        for match in ROUTES.finditer(raw):
                            emit(symbol, line, "HTTP dependency", match.group(), set())
                    elif SHELL.search(raw) or (path.suffix == ".sql" and SQL.search(raw)):
                        flags = {key for key, rx in RX.items() if rx.search(raw) and SQL.search(raw)}
                        emit(symbol, line, "Embedded SQL" if SQL.search(raw) else "Database file", raw, flags)
                        if re.search(r"sqlite3\.connect\(", raw):
                            emit(symbol, line, "Connection", raw, flags)
            for line, symbol, operation, evidence, flags in sorted(found):
                kind, implications, approach, effort, tests = judgment(path, operation, set(flags), scope)
                domain = mapping.get(path.stem, scope)
                purpose = f"{domain}: {symbol}" if symbol not in {"<module>", "<script>"} else domain
                writer.writerow((name, symbol, line, scope, domain, operation, kind, purpose,
                                 ", ".join(flags), implications, approach, effort, tests, evidence))
                counts[scope][operation] += 1
                files_by_scope[scope].add(name)
                if operation == "Connection":
                    direct_owners[scope].add((name, symbol))
    with (OUT / "identity-source-sites.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(("file", "line", "identity_or_geography_marker"))
        writer.writerows(branding)
    write_json("source-measurements.json", {
        "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "identity_or_geography_literal_lines": len(branding),
        "tracked_paths": sum(bool(path) for path in files),
        "candidate_files_by_area": {key: len(value) for key, value in sorted(files_by_scope.items())},
        "operations_by_area": counts,
        "direct_connect_symbols_by_area": {key: sorted(value) for key, value in sorted(direct_owners.items())},
        "sql_feature_literal_sites_server_deploy_launcher_python_only": {key: len(sql_sites[key]) for key in RX},
        "python_parse_errors": unresolved,
    })
    write_json("schema-source-sites.json", sorted(schema_sites, key=lambda row: (row["file"], row["line"], row["name"])))


def query(con, statement, values=()):
    return [dict(row) for row in con.execute(statement, values)]


def schema(con):
    con.row_factory = sqlite3.Row
    objects = query(con, "SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name")
    for obj in objects:
        name = obj["name"]
        if obj["type"] in {"table", "view"}:
            obj["columns"] = query(con, "SELECT * FROM pragma_table_xinfo(?)", (name,))
        if obj["type"] == "table":
            obj["foreign_keys"] = query(con, "SELECT * FROM pragma_foreign_key_list(?)", (name,))
            obj["indexes"] = query(con, "SELECT * FROM pragma_index_list(?) ORDER BY name", (name,))
            for idx in obj["indexes"]:
                idx["columns"] = query(con, "SELECT * FROM pragma_index_xinfo(?)", (idx["name"],))
    return {
        "counts": Counter(obj["type"] for obj in objects if obj["name"] != "sqlite_sequence"),
        "explicit_indexes": sum(obj["type"] == "index" and obj["sql"] is not None for obj in objects),
        "formal_fk_groups": sum(len({row["id"] for row in obj.get("foreign_keys", [])}) for obj in objects),
        "foreign_key_violations_synthetic": query(con, "PRAGMA foreign_key_check"),
        "integrity": [row[0] for row in con.execute("PRAGMA integrity_check")],
        "settings": {name: con.execute("PRAGMA " + name).fetchone()[0] for name in (
            "journal_mode", "foreign_keys", "busy_timeout", "user_version", "encoding",
            "page_size", "page_count", "freelist_count")},
        "objects": objects,
    }


def capture(scratch):
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory(prefix="db00-schema-", dir=scratch) as directory:
        root = Path(directory).resolve()
        os.environ.update(PAC_DATA_DIR=str(root), PAC_STAGING="1", PAC_PUBLIC="0")
        history = []
        create_events = []

        def guard(event, args):
            if event in {"socket.connect", "socket.getaddrinfo", "subprocess.Popen"}:
                raise RuntimeError(f"Unavailable during schema capture: {event}")
            if event == "sqlite3.connect":
                path = os.fsdecode(args[0])
                if path == ":memory:":
                    return
                if path.startswith("file:"):
                    path = unquote(urlsplit(path).path)
                if not Path(path).resolve().is_relative_to(root):
                    raise RuntimeError("Database path outside the synthetic workspace")

        def track(frame, event, arg):
            if event != "call":
                return
            code = frame.f_code
            if (code.co_name.startswith(("migrate", "prepare_database"))
                    or code.co_filename.endswith(("usage.py", "shop.py", "aog.py", "app.py"))
                    and code.co_name in {"init", "init_db", "_hoppie_inbox_init"}):
                path = Path(code.co_filename)
                if path.is_absolute() and path.is_relative_to(ROOT):
                    history.append({"file": str(path.relative_to(ROOT)), "symbol": code.co_name, "line": code.co_firstlineno})

        original = sqlite3.connect

        def trace(sql):
            if not DDL.search(sql):
                return
            frame = sys._getframe(1)
            while frame:
                path = Path(frame.f_code.co_filename)
                if path.is_absolute() and path.is_relative_to(ROOT) and path != Path(__file__):
                    create_events.append({"file": str(path.relative_to(ROOT)), "symbol": frame.f_code.co_name,
                                          "line": frame.f_lineno, "ddl": sql.strip()})
                    return
                frame = frame.f_back

        def connect(*args, **kwargs):
            con = original(*args, **kwargs)
            con.set_trace_callback(trace)
            return con

        sqlite3.connect = connect
        sys.addaudithook(guard)
        sys.setprofile(track)
        try:
            import app
            import nav_import
            import nav_store
            import nav_terminal
            from database_maintenance import control
            import engagement
            import hotels
            import monthly_report
            import payroll
            import trips

            with closing(app.db()) as con:
                baseline = schema(con)
                lazy = {
                    "app.py": {"acars_aborts"},
                    "cargo_network.py": {"cargo_awb_sequence"},
                    "cargo_orders.py": {"cargo_orders_state", "cargo_orders_route", "cargo_seasons_announced"},
                    "insurance.py": {"insurance_bills", "insurance_checked"},
                }
                with con:
                    for source, names in lazy.items():
                        # Execute only the exact CREATE literals, never the request,
                        # worker, external call or settlement that normally owns them.
                        tree = ast.parse((ROOT / source).read_text())
                        statements = {}
                        for node in ast.walk(tree):
                            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                                match = DDL.match(node.value.strip())
                                if match and match.group(1) in names:
                                    statements.setdefault(match.group(1), node.value)
                        assert set(statements) == names, (source, names - statements.keys())
                        for statement in statements.values():
                            con.execute(statement)
                    for module in (engagement, hotels, monthly_report, payroll, trips):
                        module.migrate(con)
            with closing(control(app.DB_PATH)):
                pass
            store = nav_store.Store(root / "navigation")
            with store.control(create=True):
                pass
            with closing(sqlite3.connect(root / "nav-reference.db")) as con:
                con.executescript(nav_import.SCHEMA + nav_terminal.SCHEMA)
                con.execute(f"PRAGMA user_version={nav_import.SCHEMA_VERSION}")
            catalog = {}
            for path in sorted(root.rglob("*")):
                if not path.is_file() or path.read_bytes()[:16] != b"SQLite format 3\x00":
                    continue
                with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as con:
                    catalog[str(path.relative_to(root))] = schema(con)
        finally:
            sys.setprofile(None)
            sqlite3.connect = original
    write_json("schema-catalog.json", {"sqlite_version": sqlite3.sqlite_version,
                                      "logbook_before_lazy_counts": baseline["counts"], "catalogs": catalog})
    write_json("schema-bootstrap-trace.json", {"entry_calls": history, "ddl_execution_events": create_events})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synthetic-scratch", type=Path, help="also capture effective schema using a fresh disposable SQLite directory")
    args = parser.parse_args()
    scan()
    if args.synthetic_scratch:
        capture(args.synthetic_scratch)
