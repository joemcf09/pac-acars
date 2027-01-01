"""Measure an isolated PAC logbook without reading mutable application configuration."""

from array import array
from collections import Counter, defaultdict
from contextlib import closing
from hashlib import sha256
import heapq
from itertools import islice
import json
import math
from pathlib import Path
import re
import sqlite3
import time
import zlib

from backup_inventory import backup_inventory, size
import pirep_documents as documents
import pirep_telemetry as telemetry

MAX_ROWS = 100_000
MAX_FIELDS = 512
MAX_NESTED = 512
MAX_OBSERVATIONS = 4_000_000
MAX_FINGERPRINTS = 100_000
NESTED_THRESHOLD = 8192
DUPLICATE_THRESHOLD = 1024
SAMPLE = 32
COMPLETED = frozenset(("Delivered", "Delivered late", "Diverted"))
SHAPES = {
    "Flight recorder": telemetry.FIELDS | {"landing", "landing_analysis", "takeoff_analysis", "load_factors", "oooi", "debrief"},
    "SimBrief and route": {"ofp", "route", "navlog", "nav_plan"},
    "Dispatch and cargo": {"dispatch", "cargo_weights", "cargo_settlement", "cargo_manifest_exclusions",
                           "payload_room_lbs", "loaded_lbs", "mission_payload_lbs"},
    "Finance and pay": {"economics", "costs", "aircraft_allocation", "pay"},
    "Scoring and review": {"breakdown", "flags", "base_points", "bonuses", "training", "checkride",
                          "type_checkride", "bounces", "integrity", "flight_configuration", "time_checks", "engine_review"},
    "Operational snapshots": {"booking", "mission", "job", "urgent", "soc", "soc_basic", "soc_rotation",
                             "heritage", "manual", "occ_flight", "messages", "online", "conflict"},
}
CATEGORY = {key: label for label, keys in SHAPES.items() for key in keys}


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def readonly(path):
    con = sqlite3.connect(Path(path).resolve(strict=True).as_uri() + "?mode=ro", uri=True, timeout=.25)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA query_only=ON")
    con.execute("PRAGMA trusted_schema=OFF")
    return con


def file_sizes(path):
    result = {}
    for suffix, label in (("", "main"), ("-wal", "wal"), ("-shm", "shm"), ("-journal", "journal")):
        try:
            stat = path.with_name(path.name + suffix).stat()
        except FileNotFoundError:
            result[label] = {"bytes": 0, "physical": 0}
        else:
            result[label] = {"bytes": stat.st_size, "physical": stat.st_blocks * 512 if hasattr(stat, "st_blocks") else None}
    return result


def measure_pages(con):
    page_size = con.execute("PRAGMA page_size").fetchone()[0]
    pages = con.execute("PRAGMA page_count").fetchone()[0]
    free = con.execute("PRAGMA freelist_count").fetchone()[0]
    return dict(page_size=page_size, page_count=pages, active_pages=pages-free, reusable_pages=free,
                allocated_bytes=pages*page_size, active_bytes=(pages-free)*page_size, reusable_bytes=free*page_size)


def object_pages(con):
    objects = con.execute("""SELECT name,type,tbl_name FROM sqlite_schema
        WHERE tbl_name IN ('pireps','pirep_telemetry','pirep_documents') AND type IN ('table','index') ORDER BY name""").fetchall()
    if not objects:
        return None
    params = ",".join("?" for _ in objects)
    try:
        # Constrain dbstat to the relevant B-trees, including their overflow pages.
        allocation = {row[0]: (row[1], row[2]) for row in con.execute(f"""SELECT name,SUM(pgsize),
            SUM(CASE WHEN pagetype='overflow' THEN pgsize ELSE 0 END)
            FROM dbstat WHERE name IN ({params}) GROUP BY name""", tuple(row[0] for row in objects))}
    except sqlite3.OperationalError as exc:
        if "no such table: dbstat" in str(exc):
            return None
        raise
    return [dict(name=name, type=kind, table=table, allocated_bytes=allocation.get(name, (0, 0))[0],
                 overflow_bytes=allocation.get(name, (0, 0))[1]) for name, kind, table in objects]


def distribution(values):
    if not values:
        return dict(count=0, bytes=0, average=None, median=None, p95=None, max=None)
    order = sorted(values)
    n = len(order)
    total = sum(order)
    return dict(count=n, bytes=total, average=round(total/n, 1),
                median=(order[(n-1)//2]+order[n//2])/2, p95=order[math.ceil(.95*n)-1], max=order[-1])


def compact_tokens(document):
    """Remove JSON whitespace outside strings while preserving every other character."""
    return JSON_TOKEN.sub(lambda match: "" if match[0][0] in " \r\n\t" else match[0], document)


JSON_TOKEN = re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"|[ \t\r\n]+', re.DOTALL)


def nested_values(document):
    """Return child value tokens. Arrays use a shared path for all elements."""
    if document.startswith("{"):
        yield from telemetry.members(document).items()
    elif document.startswith("["):
        offset = telemetry.SPACE.match(document, 1).end()
        while offset < len(document) and document[offset] != "]":
            _, end = telemetry.DECODER.raw_decode(document, offset)
            yield "[]", document[offset:end]
            end = telemetry.SPACE.match(document, end).end()
            if document[end:end+1] != ",":
                break
            offset = telemetry.SPACE.match(document, end+1).end()


def key_label(key):
    # Dynamic map keys can be identifiers. Keep only ordinary field names in reports.
    return key if key == "[]" or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,59}", key) else "(dynamic key)"


class Fields:
    def __init__(self, limit):
        self.limit = limit
        self.sizes = {}
        self.samples = defaultdict(lambda: [0, 0, 0])
        self.observations = 0
        self.unclassified = Counter()

    def add(self, label, raw):
        if self.observations >= MAX_OBSERVATIONS or (label not in self.sizes and len(self.sizes) >= self.limit):
            self.unclassified.update(count=1, bytes=len(raw))
            return
        if label not in self.sizes:
            self.sizes[label] = array("I")
        self.sizes[label].append(len(raw))
        self.observations += 1
        sample = self.samples[label]
        if sample[0] < SAMPLE:
            sample[0] += 1
            sample[1] += len(raw)
            sample[2] += len(zlib.compress(raw, 3))

    def rows(self, denominator):
        rows = []
        for label, values in self.sizes.items():
            row = distribution(values)
            n, raw, compressed = self.samples[label]
            rows.append(dict(field=label, **row, share=round(100*row["bytes"]/max(1, denominator), 3),
                             sample_count=n, sample_raw=raw, sample_zlib=compressed))
        return sorted(rows, key=lambda row: (-row["bytes"], row["field"]))


class Duplicates:
    def __init__(self):
        self.seen = {}
        self.repeats = Counter()
        self.pairs = Counter()
        self.untracked = 0

    def add(self, raw, namespace, record, path=None):
        if len(raw) < DUPLICATE_THRESHOLD:
            return
        key = (namespace, sha256(raw).digest())
        if key in self.seen:
            self.repeats[namespace + "_occurrences"] += 1
            self.repeats[namespace + "_bytes"] += len(raw)
            previous, named_path = self.seen[key]
            if previous == record:
                self.repeats[namespace + "_within_record"] += 1
                if path and named_path and path != named_path:
                    pair = tuple(sorted((path, named_path)))
                    if pair in self.pairs or len(self.pairs) < 128:
                        self.pairs[pair] += len(raw)
            self.seen[key] = (record, path)
        elif len(self.seen) < MAX_FINGERPRINTS:
            self.seen[key] = (record, path)
        else:
            self.untracked += 1


def backup_groups(app_backups=None, maintenance_dir=None, deployment_dir=None):
    # Read aggregate metadata only. Hosts can inventory a copy of an off-host
    # folder separately with the CLI, keeping the recovery artifacts private.
    groups = defaultdict(lambda: {"count": 0, "bytes": 0})
    def add(label, total):
        groups[label]["count"] += 1
        groups[label]["bytes"] += total

    if app_backups:
        for item in backup_inventory(Path(app_backups)):
            match = re.fullmatch(r"\d{8}-\d{6}-(startup|manual|before-restore)(?:-[a-f0-9]{8})?", item["name"])
            add(match[1] if match else "other_application", item["bytes"])
    for folder, pattern, labels in (
        (maintenance_dir, r"(backup)-[a-f0-9]{32}\.zip|(rollback)-[a-f0-9]{32}\.sqlite",
         ("verified_maintenance", "protected_compaction")),
        (deployment_dir, r"pac-(\d{8}-\d{4}(?:\d{2})?)\.tar\.gz|pac-pre-upgrade-(\d{8}-\d{6})\.tar\.gz",
         ("nightly", "protected_pre_upgrade")),
    ):
        if folder and Path(folder).is_dir():
            entries = list(islice(Path(folder).iterdir(), 501))
            if len(entries) > 500:
                raise TimeoutError("Backup inventory exceeded its entry limit.")
            for path in entries:
                match = re.fullmatch(pattern, path.name)
                if match and not path.is_symlink() and path.is_file():
                    add(labels[0 if match[1] else 1], size(path)["bytes"])
    return dict(groups)


def audit(path, *, cuts=None, deadline=None, progress=lambda done, total: None, max_rows=MAX_ROWS, private_ids=False):
    """Stream bounded documents from a consistent, isolated SQLite read view."""
    path = Path(path)
    cuts = cuts or {}
    deadline = time.monotonic() + 600 if deadline is None else deadline
    top, nested = Fields(MAX_FIELDS), Fields(MAX_NESTED)
    duplicates = Duplicates()
    totals, errors, categories = Counter(), Counter(), Counter()
    evidence = defaultdict(Counter)
    cohort_sizes = defaultdict(lambda: array("Q"))
    cohort_hours = Counter()
    largest = []
    captured = time.time()
    with closing(readonly(path)) as con:
        con.set_progress_handler(lambda: time.monotonic() >= deadline, 10_000)
        con.execute("BEGIN")
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        if "diagnostic_snapshot" in tables:
            raise ValueError("ADM-02 diagnostic snapshots omit or rewrite PIREP documents. Use a full isolated logbook.")
        columns = [r[1] for r in con.execute("PRAGMA table_info(pireps)")]
        if not {"id", "detail"} <= set(columns):
            raise ValueError("Expected a PAC PIREP table.")
        if con.execute("PRAGMA encoding").fetchone()[0] != "UTF-8":
            raise ValueError("This audit expects the UTF-8 SQLite encoding used by PAC logbooks.")
        total = con.execute("SELECT COUNT(*) FROM pireps").fetchone()[0]
        pages = measure_pages(con)
        objects = object_pages(con)
        files = file_sizes(path)
        column_bytes = dict.fromkeys(columns, 0)
        column_sizes = ",".join(f"COALESCE(length(CAST(p.{quote(name)} AS BLOB)),0)" for name in columns)
        metadata = ",".join(f"p.{name}" if name in columns else f"NULL AS {name}"
                            for name in ("filed_at","demo","status","review_status","block_min","source","aircraft"))
        join = telemetry.JOIN if "pirep_telemetry" in tables else ""
        encoded = ("t.version,t.encoding,t.raw_bytes,t.digest,CASE WHEN length(t.payload)<=? THEN t.payload END,length(t.payload)"
                   if join else "NULL,NULL,NULL,NULL,NULL,0")
        bound = (telemetry.MAX_BYTES + 65536,) if join else ()
        cursor = con.execute(f"""SELECT p.id,CASE WHEN length(CAST(p.detail AS BLOB))<=? THEN p.detail END,
            {metadata},{encoded},{column_sizes} FROM pireps p {join} ORDER BY p.id LIMIT ?""",
            (telemetry.MAX_BYTES, *bound, max_rows))
        next_report = 0
        detail_index = 15 + columns.index("detail")
        for row in cursor:
            if time.monotonic() >= deadline:
                raise TimeoutError("PIREP audit exceeded its time budget.")
            number, detail, filed, demo, status, review, block, source, aircraft, version, codec, raw_length, digest, payload, payload_size = row[:15]
            record = totals["scanned"] = totals["scanned"] + 1
            inline_size = row[detail_index]
            totals["inline_bytes"] += inline_size
            for name, length in zip(columns, row[15:]):
                column_bytes[name] += length
            documents_for_row = documents.rows(con, number) if "pirep_documents" in tables else []
            document_bytes = 0
            for evidence_row in documents_for_row:
                component = evidence_row["component"]
                kind = evidence[component if component in documents.COMPONENTS else "other"]
                kind.update(documents=1, logical_bytes=evidence_row["raw_bytes"],
                            compressed_bytes=evidence_row["stored_bytes"])
                document_bytes += evidence_row["stored_bytes"]
            compressed = (payload_size or 0) + document_bytes
            stored = sum(row[15:]) + compressed
            totals["compressed_bytes"] += payload_size or 0
            totals["separated"] += version is not None
            entry = (stored, record, inline_size, compressed, number if private_ids else record)
            if len(largest) < 20:
                heapq.heappush(largest, entry)
            elif entry > largest[0]:
                heapq.heapreplace(largest, entry)
            parts = []
            members = {}
            if detail is None and inline_size:
                errors["oversized_inline"] += 1
                totals["unclassified_bytes"] += inline_size
            elif detail:
                parts.append(("inline", detail))
            if version is not None:
                try:
                    if payload is None:
                        raise ValueError("Payload out of range")
                    decoded = telemetry.decode(version, codec, raw_length, digest, payload)
                    totals["decoded_bytes"] += len(decoded.encode())
                    parts.append(("recorder", decoded))
                except (ValueError, TypeError):
                    errors["unreadable_recorder"] += 1
            budget = 1024
            for label, document in parts:
                if not isinstance(document, str):
                    errors["non_text_detail"] += 1
                    totals["unclassified_bytes"] += inline_size
                    continue
                raw = document.encode()
                duplicates.add(raw, label + "_document", record)
                try:
                    fields = telemetry.members(document)
                except (ValueError, RecursionError):
                    errors["malformed_" + label] += 1
                    totals["unclassified_bytes"] += len(raw)
                    continue
                if label == "inline":
                    totals["compact_savings"] += len(raw) - len(compact_tokens(document).encode())
                    if documents_for_row or documents.MARKER in fields:
                        try:
                            fields = documents.restore_fields(fields, documents_for_row)
                        except documents.Unreadable:
                            errors["unreadable_documents"] += 1
                            fields.pop(documents.MARKER, None)
                        else:
                            raw = telemetry.document(fields).encode()
                    totals["logical_inline_bytes"] += len(raw)
                members.update(fields)
                for key, token in fields.items():
                    value = token.encode()
                    field = key_label(key)
                    top.add(field, value)
                    categories[CATEGORY.get(key, "Other detail fields")] += len(value)
                    duplicates.add(value, "field", record, field)
                    duplicates.add(value, "including_nested", record, field)
                    if not budget and len(value) >= NESTED_THRESHOLD:
                        totals["nested_limited"] += 1
                    stack = [(field, token, len(value), 1)]
                    while stack and budget:
                        parent, fragment, length, depth = stack.pop()
                        if length < NESTED_THRESHOLD or depth > 6:
                            continue
                        try:
                            for child, value_token in nested_values(fragment):
                                if not budget:
                                    totals["nested_limited"] += 1
                                    break
                                budget -= 1
                                field_path = f"{parent}.{key_label(child)}"
                                encoded_child = value_token.encode()
                                nested.add(field_path, encoded_child)
                                duplicates.add(encoded_child, "including_nested", record, field_path)
                                if len(encoded_child) >= NESTED_THRESHOLD:
                                    stack.append((field_path, value_token, len(encoded_child), depth + 1))
                        except (ValueError, RecursionError):
                            errors["ambiguous_nested"] += 1
            labels = ["All reports", "With OFP" if members.get("ofp") not in (None, "null", "{}") else "Without OFP",
                      "Separated recorder" if version is not None else "Inline or no recorder"]
            if source == "Manual" or "manual" in members:
                labels.append("Manual")
            if version is not None or telemetry.FIELDS & members.keys():
                labels.append("With recorder")
                recorder_size = max(raw_length or 0, sum(
                    len(members[key].encode()) for key in telemetry.FIELDS & members.keys()))
                if recorder_size >= 128 * 1024:
                    labels.append("Extensive recorder (128 KiB or more)")
            if type(block) in (float, int) and math.isfinite(block) and block > 0:
                labels.append("Long-haul (6 h or more)" if block >= 360 else "Shorter flight (under 6 h)")
            if isinstance(aircraft, str) and re.fullmatch(r"[A-Z0-9]{2,8}", aircraft):
                labels.append("Aircraft " + aircraft)
            if isinstance(source, str) and source.upper() in ("MSFS", "X-PLANE", "XPLANE", "FSX", "P3D", "DCS", "DEMO"):
                labels.append("Simulator " + source.upper())
            for label, cut in cuts.items():
                if type(filed) in (int, float):
                    labels.append(("Before " if filed < cut else "Since ") + label)
                    if label == "FIN-03A" and filed < cut and version is not None:
                        labels.append("Before FIN-03A with separated recorder")
            if not demo and status in COMPLETED and (review == "Accepted" or "review_status" not in columns):
                labels.append("Completed flights")
            for label in labels:
                cohort_sizes[label].append(stored)
                if type(block) in (float, int) and math.isfinite(block) and block > 0:
                    cohort_hours[label] += block / 60
            if time.monotonic() >= next_report:
                progress(record, total)
                next_report = time.monotonic() + 1
        if "pirep_telemetry" in tables:
            errors["orphan_recorder"] = con.execute("""SELECT COUNT(*) FROM pirep_telemetry t
                WHERE NOT EXISTS(SELECT 1 FROM pireps p WHERE p.id=t.pirep_id)""").fetchone()[0]
        if "pirep_documents" in tables:
            errors["orphan_documents"] = con.execute("""SELECT COUNT(*) FROM pirep_documents d
                WHERE NOT EXISTS(SELECT 1 FROM pireps p WHERE p.id=d.pirep_id)""").fetchone()[0]
    progress(totals["scanned"], total)
    denominator = totals["logical_inline_bytes"] + totals["decoded_bytes"]
    cohorts = {}
    for label, values in sorted(cohort_sizes.items()):
        row = distribution(values)
        hours = cohort_hours[label]
        cohorts[label] = dict(**row, hours=round(hours, 2),
                              bytes_per_hour=round(row["bytes"]/hours) if hours else None)
    return dict(captured_at=captured, total=total, complete=totals["scanned"] == total, cuts=cuts,
                files=files, pages=pages, objects=objects, totals=dict(totals), columns=column_bytes,
                errors=dict(+errors), categories=dict(categories.most_common()), top=top.rows(denominator),
                evidence={kind: dict(counts) for kind, counts in evidence.items()},
                nested=nested.rows(denominator), field_limits={"top": dict(top.unclassified), "nested": dict(nested.unclassified)},
                duplicate_estimate=dict(duplicates.repeats) | {
                    "untracked": duplicates.untracked,
                    "within_record_paths": [{"fields": paths, "bytes": total} for paths, total in duplicates.pairs.most_common(20)],
                },
                cohorts=cohorts, largest=[dict(reference=ref, stored_bytes=stored, inline_bytes=inline, compressed_bytes=compressed)
                                        for stored, _, inline, compressed, ref in sorted(largest, reverse=True)],
                private_ids=private_ids)
