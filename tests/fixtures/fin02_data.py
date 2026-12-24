"""Synthetic Finance data shared by the FIN-02 integration, browser and timing checks."""
from datetime import datetime, timezone
import json


def timestamp(date):
    return datetime.fromisoformat(date).replace(tzinfo=timezone.utc).timestamp()


def flight(con, when, *, pid="PAC0002", revenue=10000, cost=6000, profit=4000,
           status="Accepted", demo=0, minutes=120):
    detail = json.dumps({"economics": {"operating_terms": {"aircraft": {"max_payload_lbs": 50000}, "ownership": "owned"},
                                      "costs": {"fuel": cost / 2, "maintenance": cost / 2}},
                         "track": ["PRIVATE_TRACK_MARKER"]})
    return con.execute("""INSERT INTO pireps(filed_at,pilot_id,asset_id,airframe,aircraft,dep,arr,category,mission_id,
        block_min,distance_nm,fuel_used_lbs,payload_lbs,revenue,cost,profit,status,review_status,demo,detail,score,flight_number)
        VALUES(?,?,'PRIVATE_ASSET','PRIVATE_TAIL','B763F','KCVG','KSEA','Scheduled','PRIVATE_MISSION',
        ?,1200,12000,25000,?,?,?,'Delivered',?,?,?,93,'PRIVATE_FLIGHT_NUMBER')""",
        (timestamp(when) if when else None, pid, minutes, revenue, cost, profit, status, demo, detail)).lastrowid


def seed(con, *, invalid_dates=False):
    for i in range(2, 7):
        con.execute("INSERT INTO pilots(id,name,hub,status,checkride,staff) VALUES(?,?, 'KCVG','Active','Passed',?)",
                    (f"PAC{i:04}", f"Synthetic participant {i}", int(i == 4)))
    flight(con, "2024-01-01T00:00:00")
    q1 = flight(con, "2025-01-01T00:00:00")
    flight(con, "2025-03-31T23:59:59", pid="PAC0003", revenue=8000, cost=5000, profit=3000)
    flight(con, "2025-04-01T00:00:00", revenue=0, cost=2000, profit=-2000)
    flight(con, "2025-07-07", revenue=12500, cost=5500, profit=7000)
    flight(con, "2025-08-05", revenue=90000, status="Rejected")
    flight(con, "2025-08-05", revenue=90000, demo=1)
    stamp = timestamp("2025-02-06")
    from system_flights import insert
    insert(con, dict(asset_id="PRIVATE_ASSET", request_key="private-ferry", registration="PRIVATE_TAIL",
        aircraft="B763F", operator="system", requester="PAC0002", dep="KSEA", arr="KCVG", distance_nm=100,
        modeled_nm=100, block_min=60, flight_min=50, fuel_used_lbs=80, cost=300, wallet_fee=0, wallet_discount=0,
        completed_at=stamp, requested_at=stamp, method_version=1, detail={"costs": {"fuel": 300}}))
    con.executemany("INSERT INTO wallet(time,kind,amount,pilot_id,pirep_id) VALUES(?,?,?,?,?)",
                    [(stamp, "profit_share", 200.27, "PAC0002", q1), (stamp, "profit_share", 150, "PAC0003", None),
                     (stamp, "profit_share", -25, "PAC0003", None), (stamp, "role_stipend", 500, "PAC0004", None),
                     (stamp, "base_pay", 310, "PAC0002", None), (stamp, "campaign", 60, "PAC0002", None),
                     (stamp, "per_diem", 80, "PAC0002", None)])
    con.executemany("INSERT INTO company_ledger(time,kind,amount,description,ref) VALUES(?,?,?,'PRIVATE_POSTING','PRIVATE_REF')",
                    [(stamp, "lease", -700), (stamp, "aircraft_purchase", -1780), (stamp, "aircraft_sale", 1400),
                     (stamp, "aog_repair", -600), (stamp, "aog_overlap", 125), (stamp, "insurance_settlement", 77)])
    if invalid_dates:
        flight(con, None, revenue=165, cost=70, profit=95)
        con.executemany("INSERT INTO company_ledger(time,kind,amount) VALUES(?,'insurance',?)",
                        [(None, -4), ("invalid-date", 103), (timestamp("2088-01-01"), 140)])
    return q1
