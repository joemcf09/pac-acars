#!/usr/bin/env bash
# Shared helpers for PAC's versioned-release deploy and rollback.
# Sourced by update.sh and rollback.sh. Every setting is overridable by an
# environment variable so the same scripts run unchanged in production and can
# be exercised end to end by the test harness in an isolated directory.
#
# Production layout this assumes (created once by migrate_to_releases.sh):
#
#   $PAC_DEPLOY_ROOT/                 (default /home/pac/pac-acars)
#     releases/<stamp>/               a full program tree + its own .venv  (read-only at runtime)
#     current  -> releases/<stamp>    the symlink the systemd service runs from
#     previous -> releases/<stamp>    the last-good release, for an instant rollback
#     shared/data/                    ALL pilot data (PAC_DATA_DIR) -- the only writable state
#
# Why this is safe: the app reads reference data (routes, airports, fleet,
# missions, partners, runways) from its own code tree, and reads AND writes
# pilot data (logbook.db, settings, bookings, flight_state, uploads) only under
# PAC_DATA_DIR. So a release directory is read-only at runtime, pilot data lives
# outside every release, and deploy and rollback are a single atomic symlink
# flip that never copies or deletes pilot data.

set -euo pipefail

# ---- configuration (env-overridable) ---------------------------------------
ROOT="${PAC_DEPLOY_ROOT:-/home/pac/pac-acars}"
RELEASES_DIR="${PAC_RELEASES_DIR:-$ROOT/releases}"
SHARED_DATA="${PAC_SHARED_DATA:-$ROOT/shared/data}"
CURRENT_LINK="$ROOT/current"
PREVIOUS_LINK="$ROOT/previous"
KEEP_RELEASES="${PAC_KEEP_RELEASES:-5}"

HEALTH_URL="${PAC_HEALTH_URL:-http://127.0.0.1:5050/up}"
HEALTH_TIMEOUT="${PAC_HEALTH_TIMEOUT:-30}"

# Service control. Defaults drive systemd; the test harness overrides these to
# start/stop a throwaway app instance instead. Each is a full command line.
SVC_RESTART="${PAC_SVC_RESTART:-sudo systemctl restart pac}"
SVC_STOP="${PAC_SVC_STOP:-sudo systemctl stop pac}"
SVC_ISACTIVE="${PAC_SVC_ISACTIVE:-systemctl is-active --quiet pac}"
SVC_DISCORD_RESTART="${PAC_SVC_DISCORD_RESTART-sudo systemctl try-restart pac-discord}"   # explicit empty = skip in isolated tests

# How a release builds its own virtual environment. Overridable so the harness
# can exercise the "dependency install failed" path deterministically.
VENV_BUILD="${PAC_VENV_BUILD:-}"   # empty = use build_venv() below

# ---- logging ---------------------------------------------------------------
log()  { printf '  %s\n' "$*"; }
step() { printf '\n[%s] %s\n' "$1" "$2"; }
die()  { printf '\n  FAILED: %s\n\n' "$*" >&2; exit 1; }

# ---- symlink helpers (atomic) ----------------------------------------------
# Resolve the release a symlink points at, as an absolute path, or "" if none.
link_target() {
  local link="$1"
  [ -L "$link" ] || { echo ""; return 0; }
  readlink -f "$link"
}

current_target()  { link_target "$CURRENT_LINK"; }
previous_target() { link_target "$PREVIOUS_LINK"; }

# Point a symlink at a target atomically (create-temp-then-rename). mv -T over an
# existing symlink is a single atomic rename on Linux, so readers never see a
# missing or half-written link.
set_link() {
  local link="$1" target="$2" tmp
  tmp="$(dirname "$link")/.$(basename "$link").tmp.$$"
  ln -sfn "$target" "$tmp"
  mv -Tf "$tmp" "$link"
}

# ---- health gate -----------------------------------------------------------
# A release is healthy only when the web app answers /up with 200 AND the
# service reports active. /up is a shallow liveness check: it is 200 only if the
# app is serving and the database reads, and it ignores background subsystems,
# so it never false-fails on a routine restart.
http_ok() {
  if command -v curl >/dev/null 2>&1; then
    curl -fsS -o /dev/null --max-time 5 "$HEALTH_URL"
  else
    wget -q -O /dev/null --timeout=5 "$HEALTH_URL"
  fi
}

# Restart the service. IMPORTANT: this must never abort the caller under `set -e`.
# A restart that reports failure has to fall through to the health gate so the
# automatic rollback runs, rather than exiting the script early. Callers invoke
# this as `svc_restart || true` and let the health gate judge the outcome; the
# function itself also swallows its own non-zero so a bare call is safe too.
svc_restart()  { eval "$SVC_RESTART" 8>&- || return 1; }
svc_stop()     { eval "$SVC_STOP" || return 1; }
svc_isactive() { eval "$SVC_ISACTIVE"; }

# Poll until healthy or the timeout elapses. Returns 0 healthy, 1 not.
health_gate() {
  local deadline=$(( $(date +%s) + HEALTH_TIMEOUT ))
  while [ "$(date +%s)" -lt "$deadline" ]; do
    if svc_isactive && http_ok; then
      return 0
    fi
    sleep 1
  done
  return 1
}

# ---- venv ------------------------------------------------------------------
# Build a release's own virtual environment and install its pinned deps. A
# failure here must abort the deploy BEFORE the symlink is flipped, so the old
# release keeps serving untouched.
build_venv() {
  local rel="$1"
  if [ -n "$VENV_BUILD" ]; then
    PAC_RELEASE="$rel" eval "$VENV_BUILD"
    return $?
  fi
  python3 -m venv "$rel/.venv"
  "$rel/.venv/bin/pip" install -q --upgrade pip
  "$rel/.venv/bin/pip" install -q -r "$rel/requirements.txt"
}

# ---- releases --------------------------------------------------------------
# Newest-first list of release directory names.
list_releases() {
  [ -d "$RELEASES_DIR" ] || return 0
  ls -1 "$RELEASES_DIR" 2>/dev/null | sort -r
}

# Remove old releases, but never the current or previous target.
prune_releases() {
  local keep="$KEEP_RELEASES" cur prev n=0 name path
  cur="$(current_target)"; prev="$(previous_target)"
  while read -r name; do
    [ -n "$name" ] || continue
    path="$RELEASES_DIR/$name"
    if [ "$path" = "$cur" ] || [ "$path" = "$prev" ]; then continue; fi
    n=$((n + 1))
    if [ "$n" -ge "$keep" ]; then
      rm -rf "$path" && log "pruned old release $name"
    fi
  done < <(list_releases)
}

# Serialize service interruptions and release switches for the same installation.
deploy_lock() {
  mkdir -p "$ROOT"
  [ -e "$ROOT/.deploy.lock" ] || (umask 022; : > "$ROOT/.deploy.lock")
  exec 8<"$ROOT/.deploy.lock"
  flock -n 8 || die "Another deployment or offline maintenance operation is active."
}

deploy_database_ready() {
  if [ -f "$CURRENT_LINK/database_compaction.py" ] && [ -f "$SHARED_DATA/.maintenance-logbook.db/control.sqlite" ]; then
    python3 "$CURRENT_LINK/database_compaction.py" "$SHARED_DATA/logbook.db" boot-check ||
      die "Resolve offline database recovery first."
  fi
}

# Releases predating ADM-03B can read inline evidence only. Check the durable
# switch as well as the payloads so a live filing cannot race this decision.
require_pirep_document_reader() {
  local target="$1"
  [ -f "$target/pirep_documents.py" ] && return 0
  [ -f "$SHARED_DATA/logbook.db" ] || return 0
  python3 - "$SHARED_DATA/logbook.db" <<'PYTHON_PIREP_DOCUMENTS'
from contextlib import closing
from pathlib import Path
import sqlite3
import sys

try:
    with closing(sqlite3.connect(Path(sys.argv[1]).resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as con:
        con.execute("BEGIN")
        tables = {row[0] for row in con.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        enabled = ("pirep_document_control" in tables and
                   con.execute("SELECT enabled FROM pirep_document_control WHERE id=1").fetchone())
        payload = "pirep_documents" in tables and con.execute("SELECT 1 FROM pirep_documents LIMIT 1").fetchone()
        marker = "pirep_documents" in tables and con.execute("""SELECT 1 FROM pireps
            WHERE CASE WHEN instr(detail, '"_pac_document_components"') THEN
            CASE WHEN json_valid(detail) THEN json_type(detail,'$._pac_document_components') IS NOT NULL ELSE 1 END
            ELSE 0 END LIMIT 1""").fetchone()
        if (enabled and enabled[0]) or payload or marker:
            sys.exit("Disable PIREP document compression and re-inline documents before using this release.")
except sqlite3.Error:
    sys.exit("Could not verify PIREP document compatibility.")
PYTHON_PIREP_DOCUMENTS
}
