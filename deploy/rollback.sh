#!/usr/bin/env bash
# Roll PAC back to a previous release. An atomic symlink flip and a restart; your
# pilot data is never touched (it lives outside every release, under shared/data).
#
#   rollback.sh --list            show the releases on the server and which is live
#   rollback.sh                   roll back to the previous release
#   rollback.sh <stamp>           roll back to a specific release (from --list)
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
. "$HERE/lib.sh"

cmd="${1:-}"

if [ "$cmd" = "--list" ] || [ "$cmd" = "-l" ]; then
  cur="$(current_target)"; prev="$(previous_target)"
  printf 'Releases (newest first):\n'
  while read -r name; do
    [ -n "$name" ] || continue
    path="$RELEASES_DIR/$name"
    mark=""
    [ "$path" = "$cur" ]  && mark="  <- current"
    [ "$path" = "$prev" ] && mark="$mark  <- previous"
    printf '  %s%s\n' "$name" "$mark"
  done < <(list_releases)
  exit 0
fi

deploy_lock
deploy_database_ready
# Pick the target: an explicit stamp, or the previous release.
if [ -n "$cmd" ]; then
  TARGET="$RELEASES_DIR/$cmd"
  [ -d "$TARGET" ] || die "no such release: $cmd  (try: rollback.sh --list)"
  TARGET="$(readlink -f "$TARGET")"
else
  TARGET="$(previous_target)"
  [ -n "$TARGET" ] || die "no previous release recorded. Pick one explicitly: rollback.sh --list"
fi

CUR="$(current_target)"
if [ "$TARGET" = "$CUR" ]; then
  die "that release is already live ($(basename "$TARGET")). Nothing to do."
fi

# An older executable cannot resume the new durable queue. Require a sealed,
# empty queue so an HTTP request cannot race the downgrade check.
if [ ! -f "$TARGET/otto_queue.py" ] && [ -f "$SHARED_DATA/logbook.db" ]; then
  if ! python3 - "$SHARED_DATA/logbook.db" <<'PYTHON_OTTO_QUEUE'
from contextlib import closing
from pathlib import Path
import sqlite3
import sys

database = Path(sys.argv[1]).resolve().as_uri()
try:
    with closing(sqlite3.connect(database + "?mode=ro", uri=True, timeout=2)) as con, con:
        con.execute("BEGIN")
        if con.execute("SELECT 1 FROM sqlite_schema WHERE name='otto_dispatch_queue'").fetchone():
            if con.execute("""SELECT 1 FROM otto_dispatch_queue
                WHERE state IN ('queued','planning','ready','committing','retry') LIMIT 1""").fetchone():
                sys.exit("Otto has uncommitted work. Drain or explicitly cancel every pending release.")
            if not con.execute("SELECT sealed FROM otto_queue_control WHERE id=1").fetchone()[0]:
                sys.exit("Seal the Otto queue with otto_worker.py --seal before downgrading.")
except sqlite3.Error:
    sys.exit("Could not verify Otto dispatch queue compatibility.")
PYTHON_OTTO_QUEUE
  then
    die "rollback blocked before changing the release links. See docs/dc-07a/otto-execution.md."
  fi
fi

# Releases from before recorder separation only read inline PIREP detail.
# Resolve that compatibility requirement before changing either release link.
if [ ! -f "$TARGET/pirep_telemetry.py" ] && [ -f "$SHARED_DATA/logbook.db" ]; then
  if ! python3 - "$SHARED_DATA/logbook.db" <<'PYTHON_TELEMETRY'
from contextlib import closing
from pathlib import Path
import sqlite3
import sys

database = Path(sys.argv[1]).resolve().as_uri()
try:
    with closing(sqlite3.connect(database + "?mode=ro", uri=True, timeout=2)) as con, con:
        con.execute("BEGIN")
        table = con.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='pirep_telemetry'").fetchone()
        if table and con.execute("SELECT 1 FROM pirep_telemetry LIMIT 1").fetchone():
            sys.exit("The target cannot read separated PIREP recorder data. Re-inline it before downgrading.")
except sqlite3.Error as exc:
    sys.exit("Could not verify PIREP recorder compatibility (" + getattr(exc, "sqlite_errorname", "SQLite error") + ").")
PYTHON_TELEMETRY
  then
    die "rollback blocked before changing the release links. See docs/fin-03/telemetry-operations.md."
  fi
fi

# Older releases do not recognize enterprise ledger categories or approved commitments.
if [ ! -f "$TARGET/enterprise_expenses.py" ] && [ -f "$SHARED_DATA/logbook.db" ]; then
  if ! python3 - "$SHARED_DATA/logbook.db" <<'PYTHON_ENTERPRISE'
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys

try:
    with closing(sqlite3.connect(Path(sys.argv[1]).resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as con:
        con.execute("BEGIN")
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        if "enterprise_postings" in tables and con.execute("SELECT 1 FROM enterprise_postings LIMIT 1").fetchone():
            sys.exit("Rollback target cannot classify existing enterprise expense postings.")
        if "enterprise_settings" in tables:
            row = con.execute("SELECT data FROM enterprise_settings ORDER BY revision DESC LIMIT 1").fetchone()
            if row and json.loads(row[0]).get("mode") == "active":
                sys.exit("Rollback target cannot service active enterprise commitments.")
except (sqlite3.Error, ValueError):
    sys.exit("Could not verify enterprise expense rollback compatibility.")
PYTHON_ENTERPRISE
  then
    die "enterprise expense rollback blocked before changing the release links. Use a FIN-04-compatible release."
  fi
fi

require_pirep_document_reader "$TARGET" || die "PIREP document downgrade blocked. See docs/adm-03b/README.md."

step 1 "Rolling back to $(basename "$TARGET")"
# the release we are leaving becomes the new 'previous', so a rollback is itself undoable
if [ -n "$CUR" ]; then set_link "$PREVIOUS_LINK" "$CUR"; fi
set_link "$CURRENT_LINK" "$TARGET"
log "current -> $(basename "$TARGET")"
svc_restart || log "the restart command reported failure; verifying health anyway"
if [ -n "$SVC_DISCORD_RESTART" ]; then eval "$SVC_DISCORD_RESTART" || true; fi

step 2 "Checking it is healthy"
if health_gate; then
  printf '\nDone. Rolled back to %s and running.\n\n' "$(basename "$TARGET")"
  exit 0
fi

# Finding 6: the target is not healthy. A rollback must be transactional, so
# automatically restore the release we were on and verify it is healthy again,
# rather than leaving the site on a broken target.
printf '\n  %s did not come up healthy. Restoring the previous working release...\n' "$(basename "$TARGET")" >&2
if [ -z "$CUR" ]; then
  die "the rollback target is unhealthy and there was no prior release to restore.
  Pilot data is untouched at $SHARED_DATA. Pick another release: $HERE/rollback.sh --list"
fi
set_link "$CURRENT_LINK" "$CUR"
log "current -> $(basename "$CUR") (restored)"
svc_restart || log "the restart command reported failure; verifying health anyway"
if health_gate; then
  die "rollback to $(basename "$TARGET") failed its health check; restored $(basename "$CUR"), which is healthy.
  The site is up on the release it was on before. Pilot data is untouched."
else
  die "rollback to $(basename "$TARGET") failed AND restoring $(basename "$CUR") did not come up healthy.
  Manual attention needed. Pilot data is untouched at $SHARED_DATA. See: $HERE/rollback.sh --list"
fi
