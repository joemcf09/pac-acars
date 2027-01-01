"""Compare matched compact-inline and compressed PIREPs in disposable PAC logbooks."""

from argparse import ArgumentParser
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import random
import resource
import sys
import tempfile
import time
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import database_compaction as offline
import database_maintenance as maintenance
from maintenance_lock import hold
import pirep_documents as documents
import pirep_storage_audit as storage
import pirep_telemetry as telemetry
from tools import migrate_pirep_telemetry as engine
from tools.benchmark_database_maintenance import evidence
from tools.benchmark_finance_telemetry import emit, metrics, writer
from tools.benchmark_pirep_storage import document, initialize, snapshot


def extended_document(i):
    detail = document(i)
    ofp = detail["ofp"]
    if ofp is not None:
        rng = random.Random(807953 + i)
        entries = ofp["briefing"]["notams"]["entries"]
        # Long routing advisories exercise the large-document tail using structured
        # fields, varied positions and restrictions rather than padding tokens.
        count = 2650 if i % 79 == 3 else 150 + (i * 47) % 460
        for j in range(count):
            airport = rng.choice(("KCVG", "PANC", "KSEA", "RJAA", "PHNL", "KDFW"))
            taxiways = " ".join(rng.choices(("A1", "B7", "L2", "T4", "X", "N", "G2", "E5", "M", "S3"), k=12))
            entries.append(dict(notam_id=f"{i:05}-{j:05}/26", location_icao=airport,
                                part="1", date_effective=f"202606{1+j%30:02}",
                                notam_raw=f"{airport} TAXIWAY {taxiways} RESTRICTED BETWEEN "
                                f"{rng.randrange(100, 850)}M AND {rng.randrange(850, 2500)}M "
                                f"WHEN WINGSPAN EXCEEDS {rng.randrange(28, 83)}M. "
                                f"CONTACT GROUND {rng.uniform(118, 135):.3f} FOR ALTERNATE ROUTING; "
                                "VERIFY RUNWAY ENTRY CLEARANCE BEFORE USING INTERSECTION. "
                                f"REF AD CHART {rng.randrange(1000, 9000)} REV {j%12+1}."))
        signed = detail["dispatch"].get("signed_snapshot")
        if signed and i % 3 == 0:
            # A historical amendment leaves the signed and frozen versions intact.
            detail["ofp"] = dict(ofp, route=ofp["route"] + " AMENDED")
        if signed and i % 11 == 0:
            signed["paper"]["briefing"] = dict(ofp["briefing"], remarks="Frozen dispatch copy")
    return detail


def read_detail(con, key):
    row = con.execute(f"SELECT p.detail,{telemetry.COLUMNS} FROM pireps p {telemetry.JOIN} WHERE p.id=?", (key,)).fetchone()
    return documents.hydrate(con, key, telemetry.full_detail(row), row["detail"])


def equivalent(con):
    fingerprint = sha256()
    for row in con.execute(f"SELECT p.id,p.detail,{telemetry.COLUMNS} FROM pireps p {telemetry.JOIN} ORDER BY p.id"):
        fields = documents.restore_fields(telemetry.members(row["detail"]), documents.rows(con, row["id"]))
        if "dispatch" in fields:
            # Verify every nested value token, including exact signed snapshot.
            fields["dispatch"] = telemetry.document(dict(sorted(telemetry.members(fields["dispatch"]).items())))
        original = telemetry.document(dict(sorted(fields.items()))).encode()
        fingerprint.update(row["id"].to_bytes(8, "little") + sha256(original).digest())
        fingerprint.update(sha256(telemetry.unpack(row).encode()).digest())
    return fingerprint.hexdigest()


def timing(con, samples, compressed):
    details, listings, filings = [], [], []
    for key, item in samples:
        start = time.perf_counter()
        read_detail(con, key)
        details.append((time.perf_counter()-start)*1000)
        start = time.perf_counter()
        con.execute("""SELECT id,dep,arr,score,review_status FROM pireps
            WHERE pilot_id='PAC0001' ORDER BY id DESC LIMIT 30""").fetchall()
        listings.append((time.perf_counter()-start)*1000)
        start = time.perf_counter()
        update, payloads = documents.prepare_filing(item) if compressed else ({}, {})
        raw = telemetry.serialize_detail(item | update)
        with con:
            key = con.execute("INSERT INTO pireps(detail,pilot_id) VALUES(?,'PAC0001')", (raw,)).lastrowid
            documents.store(con, key, payloads)
        filings.append((time.perf_counter()-start)*1000)
        with con:
            con.execute("DELETE FROM pireps WHERE id=?", (key,))
    return dict(detail_ms=metrics(details[1:]), listing_ms=metrics(listings[1:]), file_ms=metrics(filings[1:]))


def layout(con, db):
    return dict(pages=storage.measure_pages(con), objects=storage.object_pages(con),
                physical=storage.file_sizes(db)["main"]["physical"])


def compare_codecs(samples):
    timings = {level: [] for level in (1, 3, 6, 9)}
    stored = dict.fromkeys(timings, 0)
    raw = alias_saved = within = cross = largest = exact_ofp = alias_candidates = 0
    seen = {}
    for _, item in samples:
        _, selected = documents.pack(telemetry.members(telemetry.serialize_detail(item)))
        for component, encoded in selected.items():
            exact = telemetry.decode(*encoded).encode()
            largest = max(largest, len(exact)) if component == "dispatch" else largest
            raw += len(exact)
            for level in timings:
                start = time.perf_counter()
                candidate = zlib.compress(exact, level)
                timings[level].append((time.perf_counter()-start)*1000)
                assert zlib.decompress(candidate) == exact
                stored[level] += len(candidate)
            fingerprint = encoded[3]
            if seen.get(fingerprint) == exact:
                cross += len(encoded[-1])
            seen[fingerprint] = exact
        signed = item["dispatch"].get("signed_snapshot")
        if signed and "dispatch" in selected and signed.get("ofp"):
            # Model only byte-identical members using explicit same-record paths.
            original = telemetry.serialize_detail(signed)
            clone = json.loads(original)
            active = item["ofp"]
            ofp_token = telemetry.serialize_detail(signed["ofp"])
            same_ofp = "ofp" in selected and ofp_token == telemetry.serialize_detail(active)
            paper_token = telemetry.serialize_detail(signed["paper"].get("briefing"))
            same_briefing = signed["paper"].get("briefing") is not None and paper_token == telemetry.serialize_detail(signed["ofp"]["briefing"])
            if not (same_ofp or same_briefing):
                continue
            alias_candidates += 1
            if same_ofp:
                exact_ofp += 1
                within += len(ofp_token.encode())
                clone["ofp"] = {"$same_record": "ofp"}
            if same_briefing:
                within += len(paper_token.encode())
                clone["paper"]["briefing"] = {"$same_record": "signed_snapshot.ofp.briefing"}
            stored_size = len(zlib.compress(telemetry.serialize_detail({"signed_snapshot": clone}).encode(), 3))
            if same_ofp:
                clone["ofp"] = active
            if same_briefing:
                clone["paper"]["briefing"] = clone["ofp"]["briefing"]
            assert telemetry.serialize_detail(clone) == original
            alias_saved += max(0, len(selected["dispatch"][-1])-stored_size)
    return dict(raw_bytes=raw, largest_signed_dispatch_bytes=largest,
                same_record_repeated_raw_bytes=within, estimated_extra_alias_bytes=alias_saved,
                aliased_reports=alias_candidates, identical_signed_current_ofp=exact_ofp,
                duplicate_complete_payload_bytes=cross,
                levels={level: {"stored": stored[level], "compress_ms": metrics(times)} for level, times in timings.items()})


def run(work, target):
    os.environ.update(PAC_DATA_DIR=str(work), SQLITE_TMPDIR=str(work))
    import app

    calibration = work / "calibrate.sqlite"
    initialize(app, calibration, 160, document_factory=extended_document, compact=True)
    with closing(storage.readonly(calibration)) as con:
        per_report = storage.measure_pages(con)["allocated_bytes"] / 160
    count = max(96, round(target * 1024**2 / per_report / 32) * 32)
    db = work / "logbook.db"
    cpu, started = time.process_time(), time.perf_counter()
    initialize(app, db, count, document_factory=extended_document, compact=True)
    samples = [(i+1, extended_document(i)) for i in range(1, 98)]
    codec = compare_codecs(samples)
    actor = "PAC0001"
    with hold(db), closing(maintenance.control(db)) as control, closing(maintenance.connect(db)) as con:
        original = equivalent(con)
        reconciled = evidence(con, app)[1:]
        before = layout(con, db)
        lengths = con.execute("SELECT SUM(length(CAST(detail AS BLOB))) FROM pireps").fetchone()[0]
        backup, backup_time = snapshot(con, db)
        emit(target_mib=target, stage="baseline", rows=count, physical=before["physical"],
             backup_bytes=backup["bytes"], backup_seconds=backup_time)
        base_timing = timing(con, samples, False)
        with control:
            maintenance.record(control, "verified_backup", "complete", actor, backup)
        engine.begin(con, False, document_mode=True)
        wal = 0
        start = time.perf_counter()
        with writer(db) as (waits, errors):
            while engine.step(con, 4, document_mode=True):
                wal = max(wal, storage.file_sizes(db)["wal"]["bytes"])
        conversion_seconds = time.perf_counter()-start
        active = documents.progress(con)
        separated = documents.metrics(con)
        assert active["state"] == "complete" and active["skipped"] == 0
        assert equivalent(con) == original
        assert evidence(con, app)[1:] == reconciled
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        before_compaction = layout(con, db)
        with control:
            maintenance.record(control, "compaction", "approved", actor, dict(
                starts=time.time()-1, ends=time.time()+1800, identity=maintenance.identity(db)))
        start = time.perf_counter()
        offline.compact(control, con, db)
        compact_seconds = time.perf_counter()-start
    with hold(db), closing(maintenance.connect(db)) as con:
        after = layout(con, db)
        optimized_backup, optimized_time = snapshot(con, db)
        assert equivalent(con) == original
        assert evidence(con, app)[1:] == reconciled
        assert documents.verify(con) == active["moved"]
        assert con.execute("SELECT COUNT(*) FROM pragma_foreign_key_check").fetchone()[0] == 0
        optimized_timing = timing(con, samples, True)
    emit(target_mib=target, stage="passed", rows=count, baseline=before, before_compaction=before_compaction,
         after_compaction=after, inline_bytes=lengths, compression=separated, state=active, sample_codecs=codec,
         backup_bytes=backup["bytes"], backup_seconds=backup_time, optimized_backup_bytes=optimized_backup["bytes"],
         optimized_backup_seconds=optimized_time, conversion_seconds=round(conversion_seconds, 2),
         compact_seconds=round(compact_seconds, 2), peak_wal_bytes=wal, writer_ms=metrics(waits),
         writer_calls=len(waits), writer_errors=errors, inline_timing=base_timing, optimized_timing=optimized_timing,
         cpu_seconds=round(time.process_time()-cpu, 2), wall_seconds=round(time.perf_counter()-started, 2),
         peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, reconciliation="exact")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--mib", type=int)
    parser.add_argument("--codec-sample", action="store_true", help="Measure compression levels and a hypothetical alias layout only")
    options = parser.parse_args()
    if options.codec_sample:
        emit(**compare_codecs([(i+1, extended_document(i)) for i in range(1, 98)]))
    else:
        if options.workspace is None or options.mib is None or options.mib < 4:
            parser.error("Provide a disposable --workspace and a --mib target of at least 4.")
        with tempfile.TemporaryDirectory(prefix="adm03b-", dir=options.workspace.resolve()) as temporary:
            run(Path(temporary), options.mib)
