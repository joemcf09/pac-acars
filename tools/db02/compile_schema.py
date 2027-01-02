"""Publish the DB-02 lab schema from the reviewed SQLite catalog.

This is offline DDL construction from metadata and explicit mappings. It does
not translate application statements, read production data, or run migrations.
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z_0-9]*$")
TOKEN = re.compile(r"'(?:''|[^'])*'|[A-Za-z_][A-Za-z_0-9]*|[^A-Za-z_']")
KINDS = {"INTEGER": "integer", "REAL": "binary64", "TEXT": "unicode-text", "BLOB": "binary"}
TEXT_KEY = "VARCHAR(160)"
COLLATION = "utf8mb4_nopad_bin"
VERSION = 1

# Partial unique predicates are part of the identity, unlike partial
# nonunique indexes whose predicates only affect performance.
PARTIAL_UNIQUE = {
    "idx_acmi_active_asset": ("live_asset_id",),
    "cargo_bulk_active_shipment": ("status='queued'",),
    "mx_orders_occupied": ("state IN ('in_maintenance','awaiting_approval')",),
    "mx_orders_open_check": ("state NOT IN ('completed','cancelled')",),
    "otto_queue_occurrence": ("state IN ('queued','planning','ready','committing','retry')",),
    "otto_held_sector": ("network='soc' AND status!='Cancelled'",),
    "otto_held_tail": ("status IN ('Committed','Enroute','Settling')",),
    "idx_pireps_booking_key": ("pilot_id", "booking_key"),
    "soc_rotation_live_asset": ("status IN ('active','review')",),
}
JSON_KEYS = {
    "soc_held_departure": ("data", "$.mission.soc.dep", "BIGINT"),
    "soc_held_route": ("data", "$.mission.soc.route_key", TEXT_KEY),
    "soc_held_sector": ("data", "$.mission.soc.id", TEXT_KEY),
    "soc_booked_history": ("soc", "$.id", TEXT_KEY),
    "shop_asset_ref_artwork": ("terms", "$.artwork", TEXT_KEY),
    "shop_asset_ref_badge_overlay": ("terms", "$.badge_overlay", TEXT_KEY),
    "shop_asset_ref_portrait_overlay": ("terms", "$.portrait_overlay", TEXT_KEY),
    "legacy_rotation_instance_source": ("plan", "$.legacy_source.id", TEXT_KEY),
    "idx_soc_draft_contract": ("draft", "$.contract_id", TEXT_KEY),
    "pending_manual_booking_pirep": ("detail", "$.manual.booking_at", "DOUBLE"),
}

# These have row-local semantics. SQLite's two PIREP child-cleanup
# triggers are covered by ON DELETE CASCADE on this engine.
COPY_TRIGGERS = {
    "acars_checkpoint_booking_deleted":
        "AFTER DELETE ON bookings FOR EACH ROW DELETE FROM acars_checkpoints WHERE pilot_id=OLD.pilot_id",
    "acars_checkpoint_booking_replaced":
        "AFTER UPDATE ON bookings FOR EACH ROW BEGIN IF NOT (OLD.requested_at <=> NEW.requested_at) "
        "THEN DELETE FROM acars_checkpoints WHERE pilot_id=OLD.pilot_id; END IF; END",
    "acars_checkpoint_pilot_deleted":
        "AFTER DELETE ON pilots FOR EACH ROW DELETE FROM acars_checkpoints WHERE pilot_id=OLD.id",
    "auth_revoke_badges_on_pilot_delete":
        "AFTER DELETE ON pilots FOR EACH ROW DELETE FROM badge_tokens WHERE pilot_id=OLD.id",
    "auth_revoke_invites_on_pilot_delete":
        "AFTER DELETE ON pilots FOR EACH ROW DELETE FROM invites WHERE pilot_id=OLD.id",
    "auth_revoke_api_keys_on_pilot_delete":
        "AFTER DELETE ON pilots FOR EACH ROW DELETE FROM api_keys WHERE pilot_id=OLD.id",
}
FK_CLEANUP = {"pirep_documents_cleanup", "pirep_telemetry_cleanup"}

SEEDS = {
    "shop_schema": {"version": 1},
    "operational_programme_schema": {"version": 2},
    "soc_schema": {"version": 6},
    "soc_generation": {"id": 1, "epoch": 0},
    "soc_draft_generation": {"id": 1, "epoch": 0},
    "soc_operating_mode": {"id": 1, "mode": "legacy", "changed_at": 0, "actor": "db02-lab", "lifecycle_since": 0},
    "soc_model_policy": {"id": 1, "default_model": "basic", "allow_advanced": 0},
    "booking_expiry_policy": {"id": 1, "config": '{"enabled":false}', "revision": 0},
    "mx_control": {"id": 1, "enabled": 0, "revision": 0, "initialized": 0},
    "aircraft_turnaround_policy": {"id": 1, "revision": 0, "data": "{}"},
    "otto_policy": {"id": 1, "enabled": 0, "maximum": 1, "revision": 0},
    "otto_queue_control": {"id": 1, "sealed": 1},
    "pirep_document_control": {"id": 1, "enabled": 0},
    "planning_api_config": {"id": 1, "installation_id": "db02-lab", "enabled": 0, "generation": 0},
}


def ident(name):
    if not IDENTIFIER.fullmatch(name) or len(name) > 64:
        raise ValueError(f"Invalid schema identifier {name!r}")
    return "`" + name + "`"


def cols(names):
    return ",".join(map(ident, names))


def text_literal(value):
    return "'" + value.replace("'", "''") + "'"


def checks(sql):
    """Extract balanced CHECK bodies, skipping parentheses inside SQL literals."""
    for match in re.finditer(r"\bCHECK\s*\(", sql, re.I):
        start = match.end()
        depth = 1
        for token in re.finditer(r"'(?:''|[^'])*'|[()]", sql[start:]):
            if token[0] == "(":
                depth += 1
            elif token[0] == ")":
                depth -= 1
            if depth == 0:
                yield sql[start:start + token.start()]
                break
        else:
            raise ValueError(f"Unbalanced CHECK in {sql}")


def check_sql(expression, columns):
    def integer_type(match):
        if columns[match[1]] != "INTEGER":
            raise ValueError(f"Unreviewed typeof check {expression}")
        return "TRUE"

    sql = re.sub(r"typeof\((\w+)\)='integer'", integer_type, expression)
    sql = re.sub(r"(\w+) GLOB '\[A-Z\]\[A-Z\]\[A-Z\]\[A-Z\]'", r"\1 REGEXP '^[A-Z]{4}$'", sql)
    sql = re.sub(r"(\w+) NOT GLOB '\*\[\^([A-Z0-9_-]+)\]\*'", r"\1 NOT REGEXP '[^\2]'", sql)
    sql = re.sub(r"json_type\((\w+)(,[^)]*)?\)\s*(?:=|IS)\s*'(object|array|text)'",
                 lambda m: f"JSON_TYPE({m[1] if m[2] is None else 'JSON_EXTRACT(' + m[1] + m[2] + ')'})"
                           f" <=> '{'STRING' if m[3] == 'text' else m[3].upper()}'", sql)
    sql = re.sub(r"json_array_length\((\w+)\)", r"CASE WHEN JSON_TYPE(\1)='ARRAY' THEN JSON_LENGTH(\1) ELSE 0 END", sql)
    if re.search(r"\b(?:typeof|glob)\b", sql, re.I) or "json_type(" in sql:
        raise ValueError(f"Unmapped CHECK {expression}")
    return "".join(ident(t[0]) if t[0] in columns else t[0] for t in TOKEN.finditer(sql))


def default_sql(raw):
    if raw is None:
        return ""
    if raw == "CAST(strftime('%s','now') AS INTEGER)":
        return " DEFAULT (UNIX_TIMESTAMP())"
    if re.fullmatch(r"(?:-?\d+(?:\.\d+)?|'(?:''|[^'])*'|NULL)", raw, re.I):
        return " DEFAULT " + raw
    raise ValueError(f"Unreviewed column default {raw}")


def key_columns(tables):
    result = defaultdict(set)
    for table, metadata in tables.items():
        for index in metadata["indexes"]:
            result[table].update(item["name"] for item in index["columns"] if item["key"] and item["name"])
        for col in metadata["columns"]:
            if col["pk"] or col["hidden"]:
                result[table].add(col["name"])
        for edge in metadata["foreign_keys"]:
            result[table].add(edge["from"])
            if edge["to"]:
                result[edge["table"]].add(edge["to"])
    return result


def sqlite_pk(metadata):
    return [c["name"] for c in sorted(metadata["columns"], key=lambda c: c["pk"]) if c["pk"]]


def relationships(metadata, tables):
    grouped = defaultdict(list)
    for edge in metadata["foreign_keys"]:
        grouped[edge["id"]].append(edge)
    for number, edges in grouped.items():
        edges.sort(key=lambda e: e["seq"])
        ref = edges[0]["table"]
        target = [e["to"] for e in edges]
        if None in target:
            target = sqlite_pk(tables[ref])
        yield number, [e["from"] for e in edges], ref, target, edges[0]["on_delete"], edges[0]["on_update"]


def build_index(table, index, types):
    name = index["name"]
    terms = [c for c in index["columns"] if c["key"]]
    keys = [c["name"] for c in terms]
    columns = []
    generated = []
    mapping = "ordinary"
    for n, term in enumerate(terms):
        key = term["name"]
        generated_key = f"db02_{name}_{n}"
        if key is None:
            if name in JSON_KEYS:
                field, path, kind = JSON_KEYS[name]
                value = f"JSON_EXTRACT({ident(field)},'{path}')"
                expression = (f"CASE WHEN JSON_VALID({ident(field)}) AND JSON_TYPE({value}) <> 'NULL' "
                              f"THEN JSON_UNQUOTE({value}) END")
            elif name == "idx_acmi_pirep_flight":
                kind, expression = TEXT_KEY, "UPPER(flight_number)"
            elif name == "otto_history_period":
                kind, expression = "DOUBLE", "COALESCE(completed_at,committed_at)"
            elif name == "idx_pireps_finance_summary" and not index["unique"]:
                mapping = "leading keys only; covering JSON array deferred"
                continue
            else:
                raise ValueError(f"Unreviewed expression index {name}")
            key = generated_key
            generated.append((key, kind, expression))
            mapping = "generated expression"
        elif term["coll"] == "NOCASE":
            if name != "sqlite_autoindex_holiday_logos_2":
                raise ValueError(f"Unreviewed collation on {name}")
            expression = ident(key)
            for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
                expression = f"REPLACE({expression},'{letter}','{letter.lower()}')"
            generated.append((generated_key, TEXT_KEY, expression))
            key = generated_key
            mapping = "ASCII case fold"
        elif term["coll"] != "BINARY":
            raise ValueError(f"Unreviewed collation on {name}: {term['coll']}")
        elif index["partial"] and index["unique"]:
            spec = PARTIAL_UNIQUE[name]
            if len(spec) == 1 and spec[0] not in types:
                generated.append((generated_key, types[key], f"CASE WHEN {spec[0]} THEN {ident(key)} END"))
                key = generated_key
                mapping = "nullable generated uniqueness guard"
        columns.append(ident(key) + (" DESC" if term["desc"] else ""))
    if index["partial"] and index["unique"]:
        spec = PARTIAL_UNIQUE[name]
        if all(key in types for key in spec):
            columns = [ident(key) for key in spec]
            mapping = "equivalent null-aware unique key"
    if index["partial"] and not index["unique"]:
        mapping += "; predicate omitted from lookup index"
    physical = name.replace("sqlite_autoindex_", "uq_", 1)
    unique = "UNIQUE " if index["unique"] else ""
    return generated, f"{unique}KEY {ident(physical)} ({','.join(columns)})", mapping


def build(catalog, provenance):
    objects = catalog["catalogs"]["logbook.db"]["objects"]
    tables = {o["name"]: o for o in objects if o["type"] == "table" and o["name"] != "sqlite_sequence"}
    lookup_columns = key_columns(tables)
    plan = {"version": VERSION, "table": {}, "foreign_key": {}, "view": {}, "trigger": {}, "seed": SEEDS}
    logical = {
        "version": VERSION, "tables": {}, "views": {}, "triggers": {},
        "timestamp_convention": "UTC Unix epoch in numeric time columns; service days and station local representations are retained text.",
        "financial_convention": "Signed integer cents where declared; existing REAL monetary values retain IEEE-754 binary64 and application rounding.",
        "document_convention": "Retain exact Unicode JSON text, legacy unparsed text and compressed bytes. Preserve validation where specified.",
        "historical_compatibility": "SQLite owner migrations remain authoritative; unknown rows are retained.",
    }
    for name, table in tables.items():
        pk = sqlite_pk(table)
        declared = {c["name"]: c["type"] for c in table["columns"]}
        types = {col: {"INTEGER": "BIGINT", "REAL": "DOUBLE", "BLOB": "LONGBLOB",
                       "TEXT": TEXT_KEY if col in lookup_columns[name] else "LONGTEXT"}[kind]
                 for col, kind in declared.items()}
        if name == "cargo_unused_native_daily":
            # Composite identity uses airport/day/category rather than free text.
            for col in lookup_columns[name]:
                if declared[col] == "TEXT":
                    types[col] = "VARCHAR(96)"
        generated = {}
        definitions = []
        source_checks = list(checks(table["sql"]))
        identities = []
        for column in table["columns"]:
            col = column["name"]
            rowid = pk == [col] and declared[col] == "INTEGER" and "WITHOUT ROWID" not in table["sql"].upper()
            if rowid and any(re.search(rf"\b{col}\b", expression) for expression in source_checks):
                rowid = False
            if column["hidden"]:
                if (name, col) != ("acmi_aircraft_commitments", "live_asset_id"):
                    raise ValueError(f"Unexpected source generated column {name}.{col}")
                generated[col] = "CASE WHEN released_at IS NULL THEN asset_id END"
                # InnoDB can enforce this source FK with a PERSISTENT column.
                definitions.append(f"{ident(col)} {types[col]} AS ({generated[col]}) PERSISTENT")
            else:
                notnull = " NOT NULL" if column["notnull"] or column["pk"] else ""
                auto = " AUTO_INCREMENT" if rowid else ""
                definitions.append(f"{ident(col)} {types[col]}{notnull}{default_sql(column['dflt_value'])}{auto}")
        if pk:
            definitions.append(f"PRIMARY KEY ({cols(pk)})")
        for expression in source_checks:
            definitions.append("CHECK (" + check_sql(expression, declared) + ")")
        for index in table["indexes"]:
            if index["origin"] == "pk":
                continue
            columns, clause, mapping = build_index(name, index, types)
            for col, kind, expression in columns:
                generated[col] = expression
                definitions.append(f"{ident(col)} {kind} AS ({expression}) PERSISTENT")
            definitions.append(clause)
            identities.append({"source": index["name"], "unique": bool(index["unique"]),
                               "terms": [c for c in index["columns"] if c["key"]], "mapping": mapping})
        for n, src, ref, dest, delete, update in relationships(table, tables):
            key = f"fk_{name}_{n}"
            plan["foreign_key"][key] = {
                "table": name, "sql": f"ALTER TABLE {ident(name)} ADD CONSTRAINT {ident(key)} "
                f"FOREIGN KEY ({cols(src)}) REFERENCES {ident(ref)} ({cols(dest)}) "
                f"ON DELETE {delete} ON UPDATE {update}",
            }
        sql = ",\n  ".join(definitions)
        plan["table"][name] = (f"CREATE TABLE IF NOT EXISTS {ident(name)} (\n  {sql}\n)"
                               f" ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE={COLLATION}")
        logical["tables"][name] = {
            "owner": provenance.get(name, []), "primary_key": pk,
            "columns": [{**c, "logical_type": KINDS[c["type"]], "mariadb_type": types[c["name"]]}
                        for c in table["columns"]],
            "indexes": identities, "foreign_keys": table["foreign_keys"], "checks": source_checks,
            "generated": generated, "sqlite_ddl": table["sql"],
        }
    for item in objects:
        name = item["name"]
        if item["type"] == "view":
            sql = item["sql"]
            if name == "relief_qualifying_flights":
                sql = sql.replace("MAX(0, COALESCE(payload_lbs, 0))", "GREATEST(0, COALESCE(payload_lbs, 0))")
            if name == "cargo_effective_commercial_reviews":
                sql = sql.replace("AS operation", "AS `operation`").replace(",operation,reason", ",`operation`,reason")
            if name == "flight_operations":
                sql = sql.replace("p.id,", "CAST(p.id AS CHAR) AS id,")
            plan["view"][name] = sql.replace("CREATE VIEW ", "CREATE VIEW IF NOT EXISTS ", 1)
            logical["views"][name] = item["sql"]
        elif item["type"] == "trigger":
            if name in COPY_TRIGGERS:
                plan["trigger"][name] = f"CREATE TRIGGER IF NOT EXISTS {ident(name)} {COPY_TRIGGERS[name]}"
            logical["triggers"][name] = {
                "table": item["tbl_name"], "sqlite_ddl": item["sql"],
                "mariadb": ("verified translation" if name in COPY_TRIGGERS else
                            "foreign-key cascade" if name in FK_CLEANUP else "deferred to DB-03/DB-04"),
            }
    return logical, plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog", type=Path)
    parser.add_argument("sites", type=Path)
    args = parser.parse_args()
    source = defaultdict(list)
    for row in json.loads(args.sites.read_text(encoding="utf-8")):
        if "/" not in row["file"] and "table" in row["operation"].lower():
            source[row["name"]].append([row["file"], row["symbol"], row["line"]])
    logical, plan = build(json.loads(args.catalog.read_text(encoding="utf-8")), source)
    (ROOT / "docs/db-02/logical-v1.json").write_text(json.dumps(logical, indent=2) + "\n", encoding="utf-8")
    (ROOT / "tools/db02/mariadb-v1.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
