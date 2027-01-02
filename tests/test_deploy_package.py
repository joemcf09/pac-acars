"""What tools/deploy.py puts in the package. Running the ACARS client from source leaves a 900+ MB Edge profile and
local flight state next to the code; none of it may ship, or the deploy trips its size guard (or worse, uploads it)."""
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import deploy  # noqa: E402


def _wanted(rel):
    return deploy.wanted(deploy.ROOT / rel)


def test_local_acars_runtime_files_are_not_packaged():
    for rel in ("acars_client/window-profile/Default/Cache/data_1",
                "acars_client/window-profile/component_crx_cache/x.crx",
                "acars_client/flight_state.pkl", "acars_client/acars.log", "acars_client/pac-acars.pid",
                "acars_client/config.json", "acars_client/build/dist/PAC ACARS.exe"):
        assert not _wanted(rel), rel


def test_venv_folders_are_not_packaged():
    assert not _wanted(".venv/Lib/site-packages/x.py")
    assert not _wanted("venv/Lib/site-packages/x.py")


def test_program_files_and_reference_data_still_ship():
    for rel in ("app.py", "analysis.py", "static/app/01-core.js", "app_bundle.py", "acars_client/client.py", "acars_client/ui.html",
                "cargo_daily.py", "cargo_departures.py", "cargo_retention.py", "deploy/update.sh", "data/routes.json", "data/runways.json", "data/cargo_demand.json", "data/cargo_markets.json"):
        assert _wanted(rel), rel


def test_documentation_evidence_is_excluded_but_fleet_artwork_ships():
    assert not _wanted("docs/ux-04/screenshots/catalogue-desktop.jpg")
    assert _wanted("static/fleet/profiles/manifest.json")
    assert _wanted("static/fleet/profiles/A306F.png")
    assert _wanted("fleet_profiles.py")
    assert _wanted("fleet_profile_admin.py")
    assert _wanted("static/app/09r-fleet-artwork.js")
    assert not _wanted("data/fleet_artwork/local-revision/master.png")


def test_public_app_imports_from_the_actual_deploy_archive(tmp_path):
    archive = tmp_path / "deploy.zip"
    deploy.package(archive)
    with ZipFile(archive) as package:
        for rel in ("database_provider.py", "database_schema.py", "database_reads.py",
                    "tools/db02/mariadb-v1.json", "tools/db02/mariadb-v1-catalog.json", "planning_api.py", "planning_data.py", "planning_credentials.py", "planning_history.py",
                    "planning_projection.py", "planning_snapshots.py", "static/app/09-planning-api.js",
                    "contracts/pac-planning/v1/openapi.json", "pirep_documents.py", "tools/migrate_pirep_telemetry.py",
                    "static/app/09-pirep-storage.js", "deploy/rollback.sh", "enterprise_expenses.py",
                    "enterprise_director.py", "enterprise_api.py", "enterprise_expense_presets.json"):
            assert "pac-acars/" + rel in package.namelist()
        package.extractall(tmp_path)
    release = tmp_path / "pac-acars"
    shared_data = tmp_path / "shared"
    shared_data.mkdir()
    environment = dict(os.environ, PAC_DATA_DIR=str(shared_data), PAC_PUBLIC="1", PAC_STAGING="1", PYTHONPATH="")
    result = subprocess.run(
        [sys.executable, "-c", """
import hashlib
import app, uld_load
assert app.PUBLIC_MODE and uld_load.profile('MD11F')
assert app.database_provider.BACKEND == 'sqlite'
with app.db() as con:
    assert not app.pirep_documents.enabled(con) and app.pirep_documents.verify(con) == 0
    assert app.enterprise_expenses.settings(con)[1]['mode'] == 'disabled'
    assert app.enterprise_api.overview(con, 1800000000, True)['presets']['version'] == 1
assert app.app.test_client().get('/up', base_url='https://pac.invalid').status_code == 200
from contextlib import closing
from datetime import date, timedelta
import sqlite3
from pathlib import Path

e = app.enterprise_expenses
now = e.stamp(date(2026, 3, 1))
tomorrow = (date(2026, 3, 1) + timedelta(days=1)).isoformat()
with closing(app.db()) as con, con:
    site = e.save_center(con, dict(name='Engineering', description='Fixture', department='Corporate',
        manager='CEO', region='US', model='contracted'), 'owner', now)['id']
    e.save_contract(con, dict(center=site, cadence='daily', service='corporate_technology',
        name='Technology', coverage='Distinct synthetic technology', effective=tomorrow, rate_cents=7500), 'owner', now)
    settings = dict(mode='active', autonomy='manual', effective=tomorrow)
    preview = e.preview(con, settings, now)
    e.save_settings(con, {**settings, 'token': preview['token']}, 'owner', now)
    assert e.settle(con, now+86400) == 1
with closing(app.db()) as con, closing(sqlite3.connect(Path(app.DATA) / 'verified-copy.sqlite')) as restored:
    con.backup(restored)
    assert restored.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    assert restored.execute('SELECT COUNT(*) FROM enterprise_postings p JOIN company_ledger l ON l.id=p.ledger_id WHERE ROUND(-l.amount*100)=p.cents').fetchone()[0] == 1

assert hashlib.sha256(app.planning_api.CONTRACT_FILE.read_bytes()).hexdigest() == app.planning_api.CONTRACT_SHA256
assert app.app.test_client().get('/api/planning/v1/manifest', base_url='https://pac.invalid').status_code == 401
client = app.app.test_client()
prefix = '/static/fleet/profiles/'
manifest = client.get(prefix + 'manifest.json').get_json()['profiles']
assert set(manifest) == set(app.FLEET)
assert all(manifest.values())
for code, entry in manifest.items():
    assert entry['master'] == f'{code}.png'
    master = client.get(prefix + entry['master'])
    assert master.status_code == 200 and master.mimetype == 'image/png'
    assert hashlib.sha256(master.data).hexdigest() == entry['sha256']
    for variant in entry['webp']:
        image = client.get(prefix + variant)
        assert image.status_code == 200 and image.mimetype == 'image/webp'
catalogue = client.get('/api/fleet').json
assert catalogue['artwork'] == {code: entry['master'] for code, entry in manifest.items()}
art = catalogue['profile_artwork']
assert set(art) == set(manifest)
assert all(art[code]['master'] == prefix + entry['master'] for code, entry in manifest.items())
"""],
        cwd=release, env=environment, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_pilot_data_still_never_ships():
    for rel in ("data/logbook.db", "data/bot_secret", "data/settings.json", "data/secret_key"):
        assert not _wanted(rel), rel


def test_packaging_migration_and_deploy_fixtures_share_reference_inventory():
    migration = (ROOT / "deploy/migrate_to_releases.sh").read_text()
    fixtures = (ROOT / "tests/deploy/common.sh").read_text()
    migration_files = re.search(r"^REFERENCE_FILES=\(([^)]*)\)", migration, re.M).group(1)
    fixture_files = re.search(r'^REF_FILES="([^"]*)"', fixtures, re.M).group(1)
    assert set(migration_files.split()) == set(fixture_files.split()) == deploy.DATA_REFERENCE


def test_first_deploy_of_bot_restart_fix_passes_override_to_live_updater():
    # The live updater is from the previous release and may still default to
    # skipping the bot. The client must pass the restart on this deploy too.
    assert "PAC_SVC_DISCORD_RESTART='sudo systemctl try-restart pac-discord'" in deploy.remote_update_script()


@pytest.mark.skipif(shutil.which("bash") is None or os.name != "posix", reason="rollback is a Linux shell workflow")
def test_legacy_rollback_keeps_release_links_until_pirep_telemetry_is_reinlined(tmp_path):
    current = tmp_path / "releases" / "ready"
    legacy = tmp_path / "releases" / "legacy"
    shared = tmp_path / "shared" / "data"
    for path in (current, legacy, shared):
        path.mkdir(parents=True)
    (tmp_path / "current").symlink_to(current)
    (tmp_path / "previous").symlink_to(legacy)
    with sqlite3.connect(shared / "logbook.db") as con:
        con.execute("CREATE TABLE pirep_telemetry(pirep_id PRIMARY KEY)")
        con.execute("INSERT INTO pirep_telemetry VALUES (17)")

    environment = dict(os.environ, PAC_DEPLOY_ROOT=str(tmp_path), PAC_SHARED_DATA=str(shared),
                       PAC_RELEASES_DIR=str(legacy.parent), PAC_SVC_DISCORD_RESTART="",
                       PAC_SVC_RESTART="false", PAC_HEALTH_TIMEOUT="0")
    result = subprocess.run(["bash", str(ROOT / "deploy" / "rollback.sh"), "legacy"],
                            env=environment, capture_output=True, text=True, timeout=10)
    assert result.returncode != 0
    assert "Re-inline it before downgrading" in result.stderr
    assert (tmp_path / "current").resolve() == current
    assert (tmp_path / "previous").resolve() == legacy
    with sqlite3.connect(shared / "logbook.db") as con:
        assert con.execute("SELECT pirep_id FROM pirep_telemetry").fetchall() == [(17,)]


def test_rollback_preserves_recognized_enterprise_expenses(tmp_path):
    import sqlite3

    releases = tmp_path / "releases"
    current = releases / "current-fin04"
    older = releases / "older"
    shared = tmp_path / "shared"
    for path in (current, older, shared):
        path.mkdir(parents=True)
    (current / "enterprise_expenses.py").touch()
    # Retain earlier feature support so only the FIN-04 rollback guard applies.
    for filename in ("otto_queue.py", "pirep_telemetry.py", "pirep_documents.py"):
        (older / filename).touch()
    (tmp_path / "current").symlink_to(current)
    (tmp_path / "previous").symlink_to(older)
    with sqlite3.connect(shared / "logbook.db") as con:
        con.execute("CREATE TABLE enterprise_postings (id TEXT PRIMARY KEY)")
        con.execute("INSERT INTO enterprise_postings VALUES ('retained')")
    environment = dict(os.environ, PAC_DEPLOY_ROOT=str(tmp_path), PAC_SHARED_DATA=str(shared),
                       PAC_RELEASES_DIR=str(releases), PAC_SVC_DISCORD_RESTART="",
                       PAC_SVC_RESTART="false", PAC_HEALTH_TIMEOUT="0")
    result = subprocess.run(["bash", str(ROOT / "deploy" / "rollback.sh"), "older"],
                            env=environment, capture_output=True, text=True, timeout=10)
    assert result.returncode != 0
    assert "cannot classify existing enterprise expense postings" in result.stderr
    assert (tmp_path / "current").resolve() == current
    assert (tmp_path / "previous").resolve() == older
    with sqlite3.connect(shared / "logbook.db") as con:
        assert con.execute("SELECT id FROM enterprise_postings").fetchone() == ("retained",)
