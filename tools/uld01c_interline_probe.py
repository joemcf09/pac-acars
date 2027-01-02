"""Disposable Bridge intake and gateway handoff for the mixed ULD workload."""
from contextlib import closing

import interline_handoffs


class InterlineProbe:
    def __init__(self, app, frames, now):
        self.app = app
        self.frames = frames
        self.window = 0
        self.intakes = []
        self.handoffs = []
        with closing(app.db()) as con, con:
            report = con.execute("""SELECT id FROM pireps
                WHERE review_status='Accepted' AND demo=0 ORDER BY id LIMIT 1""").fetchone()
            if report is None:
                raise ValueError("The Bridge workload needs a synthetic accepted arrival in its ambient fixture.")
            for _, shipment_id, awb in frames:
                arrival = f"bridge-probe-arrival:{awb}"
                con.execute("""INSERT INTO cargo_movements
                    (shipment_id,event_key,event_type,event_time,from_station,to_station,pirep_id,status,details)
                    VALUES (?,?,'FLIGHT_ARRIVAL',?,'VHHH','PANC',?,'AWAITING_PARTNER','{}')""",
                            (shipment_id, arrival, now, report[0]))
                row = con.execute("SELECT * FROM cargo_shipments WHERE id=?", (shipment_id,)).fetchone()
                interline_handoffs.enqueue(
                    con, row, {"shipment_id": shipment_id}, "PANC", "PRA", "PAC-PROBE", arrival, now, report[0], None)

    def start(self, index):
        self.window = index
        with closing(self.app.db()) as con, con:
            con.execute("UPDATE cargo_shipments SET status='AWAITING_PARTNER' WHERE id=?", (self.frames[index][1],))

    def relay(self, method, path, body=None):
        if method == "GET" and path.endswith("/waiting"):
            return {"shipments": [{"id": f"ULD01C1-{self.window}", "gateway": "VHHH", "dest": "PANC",
                                   "from_va": "PROBE", "lb": 4000, "pcs": 3,
                                   "description": "Synthetic accepted partner freight"}]}
        if method == "POST" and path.endswith("/claim"):
            return {"ok": True}
        if method == "POST" and path == "/api/v1/shipments":
            return {"accepted": ["PAC-" + item["ref"] for item in body["shipments"]]}
        raise AssertionError((method, path))

    def intake(self):
        with closing(self.app.db()) as con:
            taken = self.app.bridge.take_inbound(con)
            self.intakes.append(taken)
            return taken

    def handoff(self):
        with closing(self.app.db()) as con:
            sent = self.app.bridge.send_handoffs(con)
            self.handoffs.append(sent)
            return sent

    def terminal(self, con):
        received = con.execute("""SELECT count(*) FROM bridge_inbound
            WHERE bridge_id LIKE 'ULD01C1-%' AND status='taken'""").fetchone()[0]
        published = con.execute("""SELECT count(*) FROM bridge_handoffs
            WHERE arrival_key LIKE 'bridge-probe-arrival:%' AND state='published'""").fetchone()[0]
        return dict(intakes=self.intakes, handoffs=self.handoffs, received=received, published=published,
                    fixture_windows=len(self.frames))
