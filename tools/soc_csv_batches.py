"""Split an owner-reviewed legacy SOC CSV into bounded draft and publication groups."""
import argparse
from collections import defaultdict
import csv
from io import StringIO
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import schedule_calendar as cal
import schedule_csv as template


def encoded(fields, rows):
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(fields)
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")


def batches(source):
    reader = csv.reader(source, strict=True)
    fields = tuple(next(reader, ()))
    if fields not in (template.LEGACY_FIELDS, template.CONTRACT_FIELDS, template.ADVANCED_FIELDS, template.FIELDS):
        raise ValueError("Use a version 1 SOC export with its original header.")
    groups = defaultdict(list)
    for line, row in enumerate(reader, 2):
        if len(row) != len(fields) or row[0] != "1" or not row[1]:
            raise ValueError(f"Line {line} needs a version 1 service key and every column.")
        groups[row[1]].append(row)
    if not groups:
        raise ValueError("The file contains no services.")
    # Allow for service dates whose later sectors fall beyond the UTC anchor window.
    cost = cal.HORIZON_DAYS + cal.MAX_OFFSET + 4
    row_limit = min(cal.MAX_CSV, cal.MAX_DELTA // cost)
    output, services = [], 0
    for key, rows in groups.items():
        if len(rows) > cal.MAX_LEGS:
            raise ValueError(f"{key} has too many sectors.")
        if len(encoded(fields, rows)) > template.MAX_BYTES:
            raise ValueError(f"{key} alone exceeds the import byte limit.")
        combined = output + rows
        if services >= cal.MAX_BATCH or len(combined) > row_limit or len(encoded(fields, combined)) > template.MAX_BYTES:
            yield encoded(fields, output)
            output, services = [], 0
        output.extend(rows)
        services += 1
    if output:
        yield encoded(fields, output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path, help="New directory for the grouped CSV files")
    args = parser.parse_args()
    try:
        with args.source.open(encoding="utf-8-sig", newline="") as source:
            groups = list(batches(source))
        args.output.mkdir()
        for i, group in enumerate(groups, 1):
            (args.output / f"soc-{i:03d}.csv").write_bytes(group)
    except (OSError, ValueError, csv.Error) as exc:
        parser.error(str(exc))
    print(f"Wrote {len(groups)} groups. Import and preview each group in Staff.")


if __name__ == "__main__":
    main()
