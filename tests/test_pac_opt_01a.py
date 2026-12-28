"""Focused resilience, custody and recovery verification for PAC-OPT-01A."""

from contextlib import closing
import hashlib
import sqlite3
from unittest.mock import patch
from zipfile import ZipFile

import pytest


def test_complete_recovery_is_private_and_validates_all_files(tmp_path):
    from deploy import recovery

    source = tmp_path / "data"
    source.mkdir()
    for name, content in {
        "settings.json": '{"fixture":true}',
        "investor_relations/artifacts/statement.json": '{"synthetic":"published statement"}',
        "investor_relations/manifest.json": '{"synthetic":"publication identity"}',
        "shop_assets/fixture.png": "synthetic uploaded artwork",
        "flights/resume.pkl": "synthetic in-progress flight file",
        "backups/prior.zip": "previous backup generation",
    }.items():
        path = source / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(content)
    for name in ("logbook.db", "problem_reports.sqlite3", "usage.db"):
        with closing(sqlite3.connect(source / name)) as con, con:
            con.executescript("CREATE TABLE retained (id INTEGER PRIMARY KEY, note); INSERT INTO retained VALUES (7,'synthetic');")

    archive = tmp_path / "complete.zip"
    created = recovery.capture(source, archive, revision="fixture")
    assert sorted(created["database_files"]) == ["logbook.db", "problem_reports.sqlite3", "usage.db"]
    with archive.open("rb") as stream:
        original = hashlib.file_digest(stream, "sha256").hexdigest()
    with pytest.raises(FileExistsError):
        recovery.capture(source, archive)
    with archive.open("rb") as stream:
        assert original == hashlib.file_digest(stream, "sha256").hexdigest()

    restored = tmp_path / "verified"
    summary = recovery.restore(archive, restored)
    assert summary["files"] == created["files"]
    assert not (restored / "backups").exists()
    assert (restored / "investor_relations/artifacts/statement.json").read_bytes() == (
        source / "investor_relations/artifacts/statement.json").read_bytes()
    assert (restored / "shop_assets/fixture.png").read_bytes() == (source / "shop_assets/fixture.png").read_bytes()
    for name in created["database_files"]:
        with closing(recovery.sqlite_ro(restored / name)) as con:
            assert con.execute("SELECT id,note FROM retained").fetchone() == (7, "synthetic")
    with pytest.raises(FileExistsError):
        recovery.restore(archive, restored)

    corrupt = tmp_path / "corrupt.zip"
    with ZipFile(archive) as good, ZipFile(corrupt, "w") as bad:
        for name in good.namelist():
            payload = good.read(name)
            bad.writestr(name, b"x" * len(payload) if name == "data/settings.json" else payload)
    with pytest.raises(ValueError, match="recorded digest"):
        recovery.restore(corrupt, tmp_path / "rejected")
    assert not (tmp_path / "rejected").exists()
    malformed = tmp_path / "malformed.zip"
    with ZipFile(malformed, "w") as bad:
        bad.writestr(recovery.MANIFEST, "[]")
    with pytest.raises(ValueError, match="manifest and payload"):
        recovery.restore(malformed, tmp_path / "unused")
    assert not (tmp_path / "unused").exists()


def test_inventory_batch_custody_matches_released_selection():
    import app
    import cargo_network
    import otto_cargo
    from otto_fixtures import stock

    now = 1819368000
    frames = stock(app, 3, now=now)
    with closing(app.db()) as con, con:
        for _, sid, awb in frames:
            con.execute("UPDATE cargo_shipments SET booking_key=? WHERE id=?", ("INTERLINE:" + sid, sid))
        for state, (_, sid, awb) in zip(("taken", "waiting", "taken"), frames):
            con.execute("""INSERT INTO bridge_inbound(bridge_id,shipment_id,awb,gateway,dest,lb,status)
                VALUES (?,?,?,'VHHH','PANC',4000,?)""", (sid, sid, awb, state))
        _, duplicate, awb = frames[2]
        con.execute("""INSERT INTO bridge_inbound(bridge_id,shipment_id,awb,gateway,dest,lb,status)
            VALUES ('duplicate',?,?,'VHHH','PANC',4000,'taken')""", (duplicate, awb))
        confirmed = frames[0][1]
        assert cargo_network.station_bridge_custody(con, "VHHH") == {confirmed}
        args = (con, "VHHH", "PANC", [], now, otto_cargo.ROUTE_COMPATIBLE)
        assert otto_cargo.shipments(*args) == otto_cargo.shipments(*args, shipment_ids=[confirmed])
        for _, sid, _ in frames[1:]:
            with pytest.raises(ValueError, match="confirmed local Interline custody"):
                otto_cargo.shipments(*args, shipment_ids=[sid])


def test_read_snapshot_is_recomputed_when_concurrent_writer_changes_stock_basis():
    import app
    import cargo_orders

    with closing(app.db()) as con, con:
        con.execute("CREATE TABLE IF NOT EXISTS opt_01a_version_probe(value INTEGER)")
    seen = []

    def reputation(con, now, unified, config, *, rotation_history=False):
        seen.append(con.execute("SELECT COUNT(*) FROM opt_01a_version_probe").fetchone()[0])
        # Change committed data through another connection immediately after the read
        # snapshot has released its shared lock. The writer must recompute reputation.
        return {}

    original = app.db

    class Connection(sqlite3.Connection):
        changed = False

        def rollback(self):
            super().rollback()
            if not self.changed:
                self.changed = True
                with closing(original()) as writer, writer:
                    writer.execute("INSERT INTO opt_01a_version_probe VALUES (1)")

    def observed():
        new = sqlite3.connect(app.DB_PATH, factory=Connection)
        new.row_factory = sqlite3.Row
        return new

    with patch.object(app, "db", observed), patch.object(cargo_orders, "lane_reputation", side_effect=reputation), \
            patch.object(app, "scheduled_connectivity", return_value=[]):
        result = app.stock_cargo_orders(background=True, force=True, release_reservations=False)
    assert result is not None and seen == [0, 1]
