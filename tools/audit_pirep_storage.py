"""Read a private, isolated PAC logbook and report PIREP storage by field and cohort."""

from argparse import ArgumentParser
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backup_inventory import compare_application_backups
from pirep_storage_audit import MAX_ROWS, audit, backup_groups


def cutoff(value):
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.replace(tzinfo=timezone.utc).timestamp() if parsed.tzinfo is None else parsed.timestamp()
    except (ValueError, OverflowError) as exc:
        from argparse import ArgumentTypeError
        raise ArgumentTypeError("Use an ISO date or timestamp.") from exc


def print_csv(report):
    columns = ("field", "count", "bytes", "average", "median", "p95", "max", "share",
               "sample_count", "sample_raw", "sample_zlib")
    output = csv.writer(sys.stdout)
    output.writerow(("scope", *columns))
    for scope in ("top", "nested"):
        for row in report[scope]:
            output.writerow((scope, *(row[key] for key in columns)))


def summary(report):
    totals, pages = report["totals"], report["pages"]
    print(datetime.fromtimestamp(report["captured_at"], timezone.utc).isoformat())
    print(f'{totals.get("scanned", 0):,} of {report["total"]:,} PIREPs scanned')
    print(f'{pages["allocated_bytes"]:,} allocated bytes, {pages["reusable_bytes"]:,} reusable bytes')
    print(f'{totals.get("inline_bytes", 0):,} inline bytes, {totals.get("compressed_bytes", 0):,} compressed recorder bytes')
    for component, data in sorted(report["evidence"].items()):
        print(f'{component}: {data["documents"]:,} documents, {data["logical_bytes"]:,} logical bytes, '
              f'{data["compressed_bytes"]:,} compressed payload bytes')
    print(f'{totals.get("compact_savings", 0):,} inline JSON whitespace bytes removable losslessly')
    for scope in ("top", "nested"):
        print(f"\n{scope.capitalize()} fields by logical value bytes")
        for row in report[scope][:20]:
            print(f'{row["bytes"]:>14,}  {row["field"]}  ({row["count"]:,} occurrences, p95 {row["p95"]:,} bytes)')
    if report["errors"]:
        print("\nRecords or data requiring review")
        for kind, count in report["errors"].items():
            print(f"{count:>14,}  {kind}")
    if report.get("backup_inventory"):
        print("\nBackup inventory")
        for label, item in report["backup_inventory"].items():
            print(f'{item["bytes"]:>14,}  {label}  ({item["count"]:,} copies)')
    if comparison := report.get("application_backup_comparison"):
        print(f'{comparison["identical_copies"]:,} identical recovery sets among {comparison["compared"]:,} compared')
    print("\nSee JSON output for cohorts, object sizes, duplicates, coverage limits and largest records.")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="Isolated logbook.db, extracted from a verified archive if necessary")
    parser.add_argument("--format", choices=("summary", "json", "csv"), default="summary")
    parser.add_argument("--fin-03a-date", type=cutoff, help="Effective FIN-03A deployment date or timestamp")
    parser.add_argument("--uld-date", type=cutoff, help="Effective ULD consolidation deployment date or timestamp")
    parser.add_argument("--max-rows", type=int, default=MAX_ROWS)
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--private-ids", action="store_true", help="Include actual PIREP IDs in private JSON output")
    parser.add_argument("--app-backups", type=Path)
    parser.add_argument("--compare-application-backups", action="store_true",
                        help="Compare exact private recovery sets under --app-backups")
    parser.add_argument("--maintenance-backups", type=Path)
    parser.add_argument("--deploy-backups", type=Path, help="Local copy of deployment or off-host archive directory")
    args = parser.parse_args()
    if not 1 <= args.max_rows <= MAX_ROWS or not 1 <= args.seconds <= 3600:
        parser.error(f"Use 1–{MAX_ROWS} rows and 1–3600 seconds.")
    if args.compare_application_backups and not args.app_backups:
        parser.error("--compare-application-backups requires --app-backups.")
    deadline = time.monotonic() + args.seconds
    cuts = {name: stamp for name, stamp in (("FIN-03A", args.fin_03a_date), ("ULD consolidation", args.uld_date))
            if stamp is not None}
    try:
        report = audit(args.database, cuts=cuts, deadline=deadline, max_rows=args.max_rows,
                       private_ids=args.private_ids)
        report["backup_inventory"] = backup_groups(args.app_backups, args.maintenance_backups, args.deploy_backups)
        if args.compare_application_backups:
            report["application_backup_comparison"] = compare_application_backups(args.app_backups, deadline)
    except (OSError, TimeoutError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"PIREP audit stopped. {exc}\n")
    if args.format == "json":
        print(json.dumps(report, ensure_ascii=True, indent=2))
    elif args.format == "csv":
        print_csv(report)
    else:
        summary(report)


if __name__ == "__main__":
    main()
