"""Keep the replay's alternatives isolated from normal release rules."""

from contextlib import closing

import cargo_network
from tools.otto_corridor_replay import Corridor, comparison_priority


def test_replay_priority_reserves_achievable_direct_promises_before_rescue():
    def awb(number, destination, deadline, claimed_by_me=False):
        return dict(awb=number, destination=destination, customer_deadline=deadline, claimed_by_me=claimed_by_me)

    direct = awb("A", "KCVG", 150)
    onward = awb("B", "KONT", 115)
    overdue = awb("C", "KCVG", 50)
    claimed = awb("D", "KCVG", 40, claimed_by_me=True)
    rows = [direct, onward, overdue, claimed]

    def order(mode):
        rank = comparison_priority(mode)
        return [row["awb"] for row in sorted(rows, key=lambda row: rank(row, "KCVG", 100))]

    assert comparison_priority("candidate") is cargo_network.release_priority
    assert order("candidate") == ["D", "B", "A", "C"]
    assert order("earliest-due") == ["D", "C", "B", "A"]
    assert order("confirmed-direct") == ["D", "A", "C", "B"]


def test_replay_returns_a_checked_tail_at_its_base_after_due_time(tmp_path, monkeypatch):
    import app as A

    monkeypatch.setattr(A, "DB_PATH", tmp_path / "replay-maintenance.sqlite")
    clock = [100_000]
    monkeypatch.setattr(A.time, "time", lambda: clock[0])
    trial = Corridor(A, "B", 45, 150_000, 100, 231, return_to_service=True)
    trial.tails = {"BASE": ("B748F", "VHHH"), "TECH": ("B748F", "PANC")}

    def before(at):
        trial.complete_base_checks(con, lambda at: clock.__setitem__(0, at), at)
        return dict(con.execute("SELECT reg,status FROM airframes WHERE reg IN ('BASE','TECH')"))

    with closing(A.db()) as con:
        with con:
            for reg, station in (("BASE", "VHHH"), ("TECH", "PANC")):
                con.execute("""INSERT INTO airframes(reg,type,location,status,hours_since_check)
                    VALUES (?,'B748F',?,'A-check due',501)""", (reg, station))
                A.va.create_item(con, reg, 5, "A-check due at 501 hours since last check", "grounding",
                                 source="system", when=100_000, system_flight_id="replay-" + reg)
        assert before(114_399) == {"BASE": "A-check due", "TECH": "A-check due"}
        assert before(114_400) == {"BASE": "Available", "TECH": "A-check due"}
        assert before(120_000) == {"BASE": "Available", "TECH": "A-check due"}
        assert con.execute("SELECT hours_since_check FROM airframes WHERE reg='BASE'").fetchone()[0] == 0
        assert trial.maintenance_returns == [
            dict(tail="BASE", started=100_000, completed=114_400, downtime_hours=4, status="Available")
        ]
