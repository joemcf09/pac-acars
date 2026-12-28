"""Deadline-based health and suppression of needless writer acquisition."""

from contextlib import closing
from types import SimpleNamespace
from unittest.mock import Mock

import worker_health


def test_healthy_scheduled_sleep_and_clock_changes():
    clock = SimpleNamespace(wall=1_800_000_000, tick=5.0)
    worker = worker_health.Worker("fixture-idle", "Maintenance fixture",
                                  monotonic=lambda: clock.tick, wall=lambda: clock.wall)
    worker.schedule("Timetable", 5, budget=300)
    worker.begin("Timetable")
    clock.tick += 1
    worker.finish("Timetable", None, deadline=306)
    before = worker.snapshot()["tasks"]["Timetable"]
    clock.tick += 290
    clock.wall -= 3600
    health = worker.snapshot()
    assert health["state"] == "waiting"
    assert health["heartbeat_age_seconds"] == 290
    assert health["tasks"]["Timetable"]["last_success_at"] == before["last_success_at"]
    assert health["tasks"]["Timetable"]["next_at"] == clock.wall + 10
    clock.wall += 48 * 3600
    assert worker.snapshot()["state"] == "waiting"
    clock.tick = 337
    assert worker.snapshot()["state"] == "delayed"


def test_blocked_task_retry_recovery_and_stopped():
    clock = SimpleNamespace(now=1000.0)
    worker = worker_health.Worker("fixture-blocked", "Maintenance fixture",
                                  monotonic=lambda: clock.now, wall=lambda: clock.now)
    worker.schedule("Timetable", 1000, budget=300)
    worker.schedule("Cargo", 1000, budget=300)
    worker.begin("Timetable")
    clock.now += 121
    status = worker.snapshot()
    assert status["state"] == "running"
    assert status["tasks"]["Timetable"]["state"] == "running"
    assert status["tasks"]["Cargo"]["state"] == "delayed"
    clock.now += 190
    status = worker.snapshot()
    assert status["tasks"]["Timetable"]["state"] == "delayed"
    assert status["heartbeat_age_seconds"] == 311
    worker.finish("Timetable", worker_health.Outcome("retry", "Database busy"), deadline=1371)
    status = worker.snapshot()
    assert status["tasks"]["Timetable"]["state"] == "retry"
    assert status["tasks"]["Timetable"]["next_at"] == 1371
    assert "last_success_at" not in status["tasks"]["Timetable"]
    worker.begin("Cargo")
    worker.finish("Cargo", worker_health.IDLE, deadline=1600)
    clock.now = 1371
    worker.begin("Timetable")
    clock.now += 2
    worker.finish("Timetable", None, deadline=1673)
    status = worker.snapshot()
    assert status["tasks"]["Timetable"]["last_success_at"] == 1373
    assert status["tasks"]["Timetable"]["failures"] == 1
    assert status["tasks"]["Timetable"]["duration_seconds"] == 2
    assert status["tasks"]["Cargo"]["idle_checks"] == 1
    assert status["tasks"]["Cargo"]["schedule_delay_seconds"] == 311
    worker.stop()
    assert worker_health.snapshot("fixture-blocked")["state"] == "stopped"
    assert worker.snapshot()["tasks"]["Timetable"]["next_at"] is None
    assert worker_health.snapshot("never-started")["state"] == "unavailable"


def test_hoppie_poll_gate_skips_writer_and_revalidates(tmp_path, monkeypatch):
    import app as A

    monkeypatch.setattr(A, "DB_PATH", tmp_path / "hoppie.sqlite")
    station = A.hoppie.STATION
    with closing(A.db()) as con, con:
        con.execute("UPDATE hoppie_station_policy SET enabled=1 WHERE station=?", (station,))
        con.execute("UPDATE hoppie_station SET next_poll_at=? WHERE station=?", (A.time.time()+300, station))
    original = A.db
    statements = []
    def observed_db():
        con = original()
        con.set_trace_callback(statements.append)
        return con

    poll = Mock(side_effect=AssertionError("An ineligible poll must make no network request"))
    monkeypatch.setattr(A, "db", observed_db)
    monkeypatch.setattr(A.hoppie, "poll", poll)
    monkeypatch.setattr(A.hoppie, "logon", lambda _: "fixture")
    monkeypatch.setattr(A, "_hoppie_prune", lambda *args: 0)
    assert A._hoppie_claim(station) is None
    monkeypatch.setattr(A, "_hoppie_drain", lambda *args: None)
    assert A._hoppie_poll_cycle("fixture", station) == worker_health.IDLE
    assert not any(stmt.startswith("BEGIN IMMEDIATE") for stmt in statements)
    eligibility = Mock(side_effect=[True, False])
    monkeypatch.setattr(A, "_hoppie_poll_eligible", eligibility)
    assert A._hoppie_poll_cycle("fixture", station) == worker_health.IDLE
    assert eligibility.call_count == 2 and poll.call_count == 0


def test_periodic_failure_recovers_on_existing_cadence():
    class Stop(BaseException):
        pass

    elapsed = 0
    checks = []
    def sleep(seconds):
        nonlocal elapsed
        checks.append((seconds, worker_health.snapshot("fixture-periodic")))
        if len(checks) == 3:
            raise Stop()
        elapsed += seconds

    log = Mock()
    event = Mock(side_effect=[RuntimeError("private provider content"), worker_health.IDLE, None])
    clock = SimpleNamespace(monotonic=lambda: elapsed, time=lambda: 1_800_000_000+elapsed)
    try:
        worker_health.periodic("fixture-periodic", "External check", event, 60, 20, log, clock=clock, sleep=sleep)
    except Stop:
        pass
    assert [delay for delay, _ in checks] == [60, 60, 60]
    assert [inspection["state"] for _, inspection in checks] == ["retry", "idle", "waiting"]
    first = checks[0][1]["tasks"]["External check"]
    assert first["last_error"] == "RuntimeError" and first["failures"] == 1
    assert checks[2][1]["tasks"]["External check"]["last_success_at"] == 1_800_000_120
    assert worker_health.snapshot("fixture-periodic")["state"] == "stopped"
