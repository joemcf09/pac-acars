#!/usr/bin/env bash
# Backup of everything that matters, kept for 30 days. Runs nightly, and also at
# the start of every deploy. Reads the pilot-data directory, so it works with the
# release layout (shared/data) and the old flat layout alike.
#   Install nightly:  sudo cp deploy/backup.sh /etc/cron.daily/pac-backup && sudo chmod +x /etc/cron.daily/pac-backup
set -euo pipefail

# Where pilot data lives. After migrate_to_releases.sh this is shared/data; the
# service already exports PAC_DATA_DIR. Overridable for testing.
DATA="${PAC_DATA_DIR:-/home/pac/pac-acars/shared/data}"
OUT="${PAC_BACKUP_DIR:-/home/pac/backups}"
KEEP_DAYS="${PAC_BACKUP_KEEP_DAYS:-30}"

[ -d "$DATA" ] || { echo "No data dir at $DATA; nothing to back up."; exit 0; }
mkdir -p "$OUT"
umask 077
STAMP=$(date -u +%Y%m%d-%H%M%S)
DB="$DATA/logbook.db"
WORK=$(mktemp -d "$OUT/.pac-backup-$STAMP.XXXXXX")
trap 'rm -rf -- "$WORK"' EXIT
SNAP="$WORK/pac-logbook-$STAMP.db"

# Serialize with application maintenance on the same logbook.
if [ -f "$DB" ]; then
  LOCK_DIR="$DATA/.maintenance-logbook.db"
  mkdir -p "$LOCK_DIR"
  if [ "$(id -u)" -eq 0 ]; then chown --reference="$DB" "$LOCK_DIR"; fi
  touch "$LOCK_DIR/job.lock"
  if [ "$(id -u)" -eq 0 ]; then chown --reference="$DB" "$LOCK_DIR/job.lock"; fi
  exec 9<>"$LOCK_DIR/job.lock"
  flock -n 9 || { echo "FAILED: Database maintenance is already running"; exit 1; }
  python3 - "$DB" "$SNAP" <<'PYTHON_SQLITE'
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
import sys
import time

db, snap = map(Path, sys.argv[1:])
reserve = 64 * 1024 * 1024
deadline = time.monotonic() + 600

def check(*args):
    if time.monotonic() >= deadline or shutil.disk_usage(snap.parent).free < reserve:
        raise OSError("Backup timed out or reached its filesystem reserve.")

with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as source:
    size = source.execute("PRAGMA page_count").fetchone()[0] * source.execute("PRAGMA page_size").fetchone()[0]
    if shutil.disk_usage(snap.parent).free < 2 * size + reserve:
        sys.exit("Insufficient space for the database snapshot and compressed archive.")
    with closing(sqlite3.connect(snap)) as copy:
        source.backup(copy, pages=256, progress=check, sleep=.025)
        if copy.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
            sys.exit("Could not prepare a standalone database backup.")
        if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            sys.exit("SQLite integrity check failed.")
PYTHON_SQLITE
fi

# Archive the db snapshot plus the irreplaceable pilot files that exist.
FILES=()
[ -f "$SNAP" ] && FILES+=("-C" "$WORK" "pac-logbook-$STAMP.db")
for rel in settings.json profile.json site.json fleet_custom.json secret_key \
           stand_positions.json gallery fleet_photos downloads shop_assets; do
  [ -e "$DATA/$rel" ] && FILES+=("-C" "$DATA" "$rel")
done
# Use the logbook snapshot to select only complete, referenced profile bundles.
if [ -f "$SNAP" ] && [ -d "$DATA/fleet_artwork" ]; then
  python3 - "$SNAP" "$DATA" >"$WORK/fleet-profile-members" <<'PYTHON_FLEET'
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import sys

snapshot, data = map(Path, sys.argv[1:])
variants = {"master": "master.png", "medium": "medium.webp", "small": "small.webp"}
with closing(sqlite3.connect(snapshot)) as con:
    if con.execute("SELECT 1 FROM sqlite_schema WHERE name='fleet_profile_artwork'").fetchone():
        for asset, raw in con.execute("SELECT DISTINCT asset,hashes FROM fleet_profile_artwork WHERE asset IS NOT NULL"):
            hashes = json.loads(raw)
            if not re.fullmatch(r"[0-9a-f]{64}", asset) or variants.keys() != hashes.keys():
                continue
            if sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest() != asset:
                continue
            relative = Path("fleet_artwork") / asset
            folder = data / relative
            if folder.is_symlink():
                continue
            for variant, name in variants.items():
                file = folder / name
                if (file.is_symlink() or not file.is_file() or not 0 < file.stat().st_size <= 8 * 1024 * 1024
                        or sha256(file.read_bytes()).hexdigest() != hashes[variant]):
                    break
            else:
                for name in variants.values():
                    print(relative / name)
PYTHON_FLEET
  while IFS= read -r rel; do FILES+=("-C" "$DATA" "$rel"); done <"$WORK/fleet-profile-members"
fi
# The navigation catalogue points at immutable SQLite databases. Copy only
# the versions its online snapshot references and omit unpublished uploads.
NAV="$DATA/navigation"
if [ -f "$NAV/catalogue.db" ]; then
  NAV_SNAPSHOT="$WORK/nav"
  mkdir "$NAV_SNAPSHOT"
  if ! python3 - "$NAV" "$NAV_SNAPSHOT" <<'PYTHON_NAV'
from contextlib import closing
from pathlib import Path
import re
import shutil
import sqlite3
import sys

source, tmp = map(Path, sys.argv[1:])
destination = tmp / "navigation"
destination.mkdir()
catalogue = (source / "catalogue.db").resolve()
with closing(sqlite3.connect(catalogue.as_uri()+"?mode=ro", uri=True)) as live, \
        closing(sqlite3.connect(destination / "catalogue.db")) as backup:
    live.backup(backup)
    versions = backup.execute("SELECT active,previous,staged FROM state").fetchone()
for version in set(versions) - {None}:
    if not re.fullmatch(r"[a-f0-9]{32}",version):
        raise ValueError("Invalid navigation reference version in backup.")
    name = version + ".db"
    shutil.copyfile(source / name, destination / name)
PYTHON_NAV
  then
    echo "FAILED: navigation reference backup"; exit 1
  fi
  FILES+=("-C" "$NAV_SNAPSHOT" "navigation")
fi
if [ "${#FILES[@]}" -eq 0 ]; then
  echo "Nothing to archive (no pilot files yet)."
  exit 0
fi
case "${PAC_BACKUP_REASON:-nightly}" in
  nightly) NAME="pac-$STAMP.tar.gz" ;;
  pre-upgrade) NAME="pac-pre-upgrade-$STAMP.tar.gz" ;;
  *) echo "Unknown backup reason" >&2; exit 2 ;;
esac
ARCHIVE="$OUT/$NAME"
tar -czf "$WORK/archive.tar.gz" "${FILES[@]}"
gzip -t "$WORK/archive.tar.gz"
tar -tzf "$WORK/archive.tar.gz" >/dev/null
# Publish a complete archive and rotate verified recovery points. The protected
# pre-upgrade series is deliberately excluded from rotation.
ln "$WORK/archive.tar.gz" "$ARCHIVE"
if [ -s "$SNAP" ]; then
  RECEIPT=$(mktemp "$DATA/.backup-verified.XXXXXX")
  date -u +%s > "$RECEIPT"
  chmod 644 "$RECEIPT"
  mv -f "$RECEIPT" "$DATA/.backup-verified"
fi
python3 - "$OUT" "$KEEP_DAYS" "${PAC_BACKUP_KEEP_WEEKS:-8}" "${PAC_BACKUP_KEEP_MONTHS:-12}" <<'PYTHON_RETENTION'
from datetime import datetime, timezone
from pathlib import Path
import re
import sys

folder = Path(sys.argv[1])
days, weeks, months = (max(0, int(value)) for value in sys.argv[2:])
now = datetime.now(timezone.utc)
points = []
for path in folder.iterdir():
    match = re.fullmatch(r"pac-(\d{8}-\d{4}(?:\d{2})?)\.tar\.gz", path.name)
    if match and path.is_file() and not path.is_symlink():
        stamp = match[1]
        try:
            when = datetime.strptime(stamp, "%Y%m%d-%H%M%S" if len(stamp) == 15 else "%Y%m%d-%H%M")
        except ValueError:
            continue
        points.append((when.replace(tzinfo=timezone.utc), path))
keep, picked_weeks, picked_months = set(), set(), set()
for when, path in sorted(points, reverse=True):
    week, month = when.isocalendar()[:2], (when.year, when.month)
    if (now.date() - when.date()).days < days:
        keep.add(path)
    if week not in picked_weeks and len(picked_weeks) < weeks:
        picked_weeks.add(week)
        keep.add(path)
    if month not in picked_months and len(picked_months) < months:
        picked_months.add(month)
        keep.add(path)
if points:
    keep.add(max(points)[1])
for _, path in points:
    if path not in keep:
        path.unlink()
PYTHON_RETENTION
echo "Backed up and verified: $ARCHIVE"

# Off-site copy (strongly recommended). Configure rclone, then uncomment:
# rclone copy "$OUT/pac-$STAMP.tar.gz" pacbackup:pac-backups/
