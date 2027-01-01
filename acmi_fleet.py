"""Exclusive commercial commitments over PAC's existing fleet assets."""
import json

import aircraft_turnaround
import time
from uuid import uuid4

RESTRICTED = "This aircraft is commercially committed and unavailable for ordinary operations."
OPEN_STATES = ("awarded", "positioning", "active")


def ordinary_sql(asset):
    """SQL predicate for discovery queries. The caller supplies a trusted column expression."""
    return f"""NOT EXISTS (SELECT 1 FROM acmi_aircraft_commitments c
                            WHERE c.asset_id={asset} AND c.released_at IS NULL)"""


def committed(con, asset_id):
    return not con.execute(f"SELECT {ordinary_sql('?')}", (asset_id,)).fetchone()[0]


def type_committed(con, aircraft):
    return con.execute("""SELECT 1 FROM acmi_aircraft_commitments c
        JOIN airframes f USING(asset_id) WHERE c.released_at IS NULL AND f.type=? LIMIT 1""",
                       (aircraft,)).fetchone() is not None


def booking_identity(booking):
    mission = booking.get("mission") or {}
    reg = booking.get("airframe")
    external = bool(mission.get("contract") or mission.get("training"))
    ofp = booking.get("ofp")
    filed_reg = str(ofp.get("registration") or "").strip().upper() if not reg and isinstance(ofp, dict) else None
    aircraft = (booking.get("heritage") or {}).get("tail_type") or booking.get("aircraft")
    return booking.get("asset_id"), reg, mission.get("fixed_airframe"), filed_reg, aircraft, external


def require_ordinary_booking(con, booking):
    asset, reg, fixed, filed_reg, aircraft, external = booking_identity(booking)
    if ((asset and committed(con, asset)) or ((reg or fixed or filed_reg) and con.execute(f"""
            SELECT 1 FROM airframes WHERE reg IN (?,?,?) AND NOT ({ordinary_sql('airframes.asset_id')})
            LIMIT 1""", (reg, fixed, filed_reg)).fetchone())):
        raise ValueError(RESTRICTED)
    if not reg and not external and type_committed(con, aircraft):
        raise ValueError("Choose an uncommitted PAC airframe for this aircraft type.")


def migrate(con):
    # Retain an identity reference after authorized disposal. Only currently held
    # assets also reference live inventory. No operational state is copied here.
    con.execute("""CREATE TABLE IF NOT EXISTS acmi_aircraft_identities (
        asset_id TEXT PRIMARY KEY NOT NULL
    ) WITHOUT ROWID""")
    con.execute("""CREATE TABLE IF NOT EXISTS acmi_aircraft_commitments (
        id TEXT PRIMARY KEY NOT NULL,
        contract_id TEXT NOT NULL,
        version INTEGER NOT NULL,
        asset_id TEXT NOT NULL REFERENCES acmi_aircraft_identities(asset_id),
        registration TEXT NOT NULL,
        assigned_at INTEGER NOT NULL,
        assigned_by TEXT NOT NULL,
        assignment_reason TEXT NOT NULL CHECK(length(trim(assignment_reason)) > 0),
        released_at INTEGER,
        released_by TEXT,
        release_reason TEXT,
        replaces_id TEXT UNIQUE,
        live_asset_id TEXT GENERATED ALWAYS AS
            (CASE WHEN released_at IS NULL THEN asset_id END) VIRTUAL REFERENCES airframes(asset_id),
        CHECK((released_at IS NULL AND released_by IS NULL AND release_reason IS NULL)
           OR (released_at IS NOT NULL AND released_at >= assigned_at AND released_by IS NOT NULL
               AND release_reason IS NOT NULL AND length(trim(release_reason)) > 0)),
        UNIQUE(contract_id, id),
        FOREIGN KEY(contract_id, version) REFERENCES acmi_contract_terms(contract_id, version),
        FOREIGN KEY(contract_id, replaces_id) REFERENCES acmi_aircraft_commitments(contract_id, id)
    ) WITHOUT ROWID""")
    con.execute("""CREATE UNIQUE INDEX IF NOT EXISTS idx_acmi_active_asset
        ON acmi_aircraft_commitments(asset_id) WHERE released_at IS NULL""")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_acmi_commitments_contract
        ON acmi_aircraft_commitments(contract_id, assigned_at DESC, id DESC)""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_acmi_live_asset_fk ON acmi_aircraft_commitments(live_asset_id)")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_acmi_pending_manual_asset ON pireps(asset_id,registration)
        WHERE source='Manual' AND review_status='Pending' AND COALESCE(demo,0)=0""")

    # PAC supports connections both with and without PRAGMA foreign_keys.
    con.execute("""CREATE TRIGGER IF NOT EXISTS acmi_commitment_validate BEFORE INSERT ON acmi_aircraft_commitments
        WHEN NEW.released_at IS NOT NULL
          OR EXISTS (SELECT 1 FROM acmi_aircraft_commitments WHERE id=NEW.id OR replaces_id=NEW.replaces_id)
          OR NOT EXISTS (SELECT 1 FROM acmi_aircraft_identities WHERE asset_id=NEW.asset_id)
          OR NOT EXISTS (SELECT 1 FROM airframes WHERE asset_id=NEW.asset_id AND reg=NEW.registration)
          OR NOT EXISTS (SELECT 1 FROM acmi_contracts c JOIN acmi_contract_terms t ON t.contract_id=c.id
                          WHERE c.id=NEW.contract_id AND t.version=NEW.version AND c.current_version=NEW.version)
          OR (NEW.replaces_id IS NOT NULL AND NOT EXISTS (
              SELECT 1 FROM acmi_aircraft_commitments WHERE id=NEW.replaces_id AND contract_id=NEW.contract_id
                  AND version=NEW.version AND released_at=NEW.assigned_at AND asset_id<>NEW.asset_id))
        BEGIN SELECT RAISE(ABORT,'Invalid ACMI aircraft commitment'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS acmi_commitment_close_only BEFORE UPDATE ON acmi_aircraft_commitments
        WHEN OLD.released_at IS NOT NULL OR NEW.released_at IS NULL
          OR NEW.id IS NOT OLD.id OR NEW.contract_id IS NOT OLD.contract_id OR NEW.version IS NOT OLD.version
          OR NEW.asset_id IS NOT OLD.asset_id OR NEW.registration IS NOT OLD.registration
          OR NEW.assigned_at IS NOT OLD.assigned_at OR NEW.assigned_by IS NOT OLD.assigned_by
          OR NEW.assignment_reason IS NOT OLD.assignment_reason OR NEW.replaces_id IS NOT OLD.replaces_id
        BEGIN SELECT RAISE(ABORT,'ACMI aircraft commitment history is permanent'); END""")
    for table in ("commitments", "identities"):
        con.execute(f"""CREATE TRIGGER IF NOT EXISTS acmi_aircraft_{table}_no_delete
            BEFORE DELETE ON acmi_aircraft_{table}
            BEGIN SELECT RAISE(ABORT,'ACMI aircraft commitment history is permanent'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS acmi_aircraft_identity_no_update BEFORE UPDATE ON acmi_aircraft_identities
        BEGIN SELECT RAISE(ABORT,'ACMI aircraft identity is permanent'); END""")
    con.execute(f"""CREATE TRIGGER IF NOT EXISTS acmi_airframe_no_disposal BEFORE DELETE ON airframes
        WHEN NOT ({ordinary_sql('OLD.asset_id')})
        BEGIN SELECT RAISE(ABORT,'{RESTRICTED}'); END""")
    con.execute(f"""CREATE TRIGGER IF NOT EXISTS acmi_airframe_no_replacement BEFORE INSERT ON airframes
        WHEN EXISTS (SELECT 1 FROM acmi_aircraft_identities WHERE asset_id=NEW.asset_id)
          OR EXISTS (SELECT 1 FROM airframes WHERE reg=NEW.reg AND NOT ({ordinary_sql('airframes.asset_id')}))
        BEGIN SELECT RAISE(ABORT,'{RESTRICTED}'); END""")
    con.execute(f"""CREATE TRIGGER IF NOT EXISTS acmi_airframe_no_retype BEFORE UPDATE OF asset_id,type,ownership,status ON airframes
        WHEN (NEW.asset_id IS NOT OLD.asset_id AND EXISTS (
              SELECT 1 FROM acmi_aircraft_identities WHERE asset_id IN (OLD.asset_id,NEW.asset_id)))
          OR ((NEW.type IS NOT OLD.type OR NEW.ownership IS NOT OLD.ownership
                OR (NEW.status IS NOT OLD.status AND NEW.status IN ('Retired','Booked')))
              AND NOT ({ordinary_sql('OLD.asset_id')}))
        BEGIN SELECT RAISE(ABORT,'{RESTRICTED}'); END""")


def fleet_projection(con, *, staff):
    """Bulk labels for fleet views. Pilot projections carry only a restriction bit."""
    sql = """SELECT a.asset_id, c.id AS contract_id, c.name, c.base, c.status, c.ends_at
             FROM acmi_aircraft_commitments a JOIN acmi_contracts c ON c.id=a.contract_id
             WHERE a.released_at IS NULL"""
    rows = con.execute(sql if staff else
                       "SELECT asset_id FROM acmi_aircraft_commitments WHERE released_at IS NULL")
    return {r["asset_id"]: dict(r) if staff else True for r in rows}


def _dependencies(con, now):
    """Collect operational conflicts once per inspection or mutation."""
    booked_assets, booked_regs, booked_types = set(), set(), set()
    for (data,) in con.execute("SELECT data FROM bookings WHERE json_valid(data)"):
        booking = json.loads(data)
        asset, reg, fixed, filed_reg, aircraft, external = booking_identity(booking)
        for key in (reg, fixed, filed_reg):
            if key:
                booked_regs.add(key)
        if asset:
            booked_assets.add(asset)
        if not reg and not external:
            booked_types.add(aircraft)
    booked_assets.update(row[0] for row in con.execute(
        "SELECT asset FROM soc_rotation_instance WHERE status IN ('active','review')"))
    pending = {(r[0], r[1]) for r in con.execute("""SELECT asset_id,registration FROM pireps
        WHERE source='Manual' AND review_status='Pending' AND COALESCE(demo,0)=0""")}
    pending_assets = {asset for asset, _ in pending if asset}
    pending_regs = {reg for asset, reg in pending if not asset}
    offers = set()
    for table, expires in (("jobs", "json_extract(data,'$.expires')"), ("urgent", "expires"),
                           ("live_missions", "expires")):
        offers.update(r[0] for r in con.execute(f"""SELECT json_extract(data,'$.fixed_airframe') FROM {table}
            WHERE status IN ('open','booked') AND json_valid(data)
              AND json_extract(data,'$.fixed_airframe') IS NOT NULL
              AND (status='booked' OR {expires} IS NULL OR {expires}>?)""", (now,)))
    return booked_assets | pending_assets, booked_regs | pending_regs, booked_types, offers


def _operation_problem(frame, dependencies, *, acquiring):
    assets, regs, types, offers = dependencies
    if frame["status"] == "Booked" or frame["asset_id"] in assets or frame["reg"] in regs:
        return "An aircraft booking, reservation, or unresolved flight report is holding this aircraft."
    if acquiring and frame["type"] in types:
        return "A current type-only booking must close before this type can be dedicated."
    if acquiring and frame["reg"] in offers:
        return "An existing aircraft-specific offer must close or expire first."
    return None


def _terms(con, contract):
    row = con.execute("""SELECT t.eligible_types, m.aircraft_commitment, m.operating_divisions,
                                m.operating_restrictions
        FROM acmi_contract_terms t LEFT JOIN acmi_terms_models m USING (contract_id,version)
        WHERE t.contract_id=? AND t.version=?""", (contract["id"], contract["current_version"])).fetchone()
    return dict(types=json.loads(row["eligible_types"]), model=row["aircraft_commitment"] or "dedicated",
                divisions=json.loads(row["operating_divisions"] or "[]"), restrictions=row["operating_restrictions"])


def _lifecycle_problem(contract, now):
    if contract["status"] not in OPEN_STATES:
        return "The contract is not open for new aircraft commitments."
    if contract["ends_at"] <= now:
        return "The contract has expired."
    return None


def _fleet(con, terms, now, asset=None):
    return con.execute(f"""SELECT f.asset_id,f.reg,f.type,f.location,f.status,f.lease_until,
        COALESCE(f.ownership,'owned') AS ownership,
        EXISTS (SELECT 1 FROM maint m WHERE m.asset_id=f.asset_id AND m.status='open'
          AND (m.severity='grounding' OR m.due<?)) AS grounding,
        EXISTS (SELECT 1 FROM aog_cases g WHERE g.reg=f.reg AND g.status IN ('awaiting_parts','repairing')) AS aog,
        f.hours, f.cycles, f.hours_since_check, f.hours_since_heavy, {ordinary_sql('f.asset_id')} AS ordinary
        FROM airframes f WHERE {"f.asset_id=?" if asset else "f.type IN (SELECT value FROM json_each(?))"}
        ORDER BY type,reg""", (now, asset or json.dumps(terms["types"])))


def _lease_problem(frame, contract, now, *, shared):
    if frame["ownership"] not in ("owned", "leased"):
        return "Only PAC-owned or dry-leased aircraft are eligible."
    if frame["ownership"] == "leased" and frame["lease_until"] is not None:
        if frame["lease_until"] <= now:
            return "The dry lease has expired."
        if not shared and frame["lease_until"] < contract["ends_at"]:
            return "The dry lease ends before the agreement ends."
    return None


def _readiness(con, frame, now):
    import maintenance as mx
    if frame["aog"]:
        return "Open AOG case."
    if frame["grounding"]:
        return "Grounding or overdue maintenance write-up."
    if frame["status"] != "Available":
        return frame["status"] + "."
    reasons = mx.restrictions(con, frame, now, legacy_limits=("A", "C"))
    if reasons:
        return reasons[0]
    return aircraft_turnaround.problem(con, frame["asset_id"], frame["reg"], now)


def _candidate(con, frame, contract, terms, fleet, dependencies, now):
    frame = dict(frame)
    shared = terms["model"] == "shared_fleet"
    aircraft = fleet.get(frame["type"])
    readiness = _readiness(con, frame, now)
    reason = _lifecycle_problem(contract, now)
    if not reason:
        if not frame["ordinary"]:
            reason = RESTRICTED
        elif not aircraft or aircraft.get("retired") or frame["type"] not in terms["types"]:
            reason = "Aircraft type is retired or outside the approved types."
        elif terms["divisions"] and aircraft.get("division") not in terms["divisions"]:
            reason = "Aircraft is outside the approved fleet divisions."
        else:
            reason = (_lease_problem(frame, contract, now, shared=shared)
                      or _operation_problem(frame, dependencies, acquiring=not shared) or readiness)
    frame.update(division=(aircraft or {}).get("division"), eligible=reason is None, restriction=reason,
                 readiness=readiness, positioning=frame["location"] != contract["base"])
    return frame


def shared_eligibility(con, contract, fleet, now):
    """Indicative candidates. Booking must still validate pilots, location, and live availability."""
    if contract["current_version"] is None:
        return []
    terms = _terms(con, contract)
    if terms["model"] != "shared_fleet":
        return []
    dependencies = _dependencies(con, now)
    return [_candidate(con, f, contract, terms, fleet, dependencies, now) for f in _fleet(con, terms, now)]


def inspect(con, contract, fleet, now, *, history_offset=0, page_size=25):
    if contract["current_version"] is None:
        return None
    terms = _terms(con, contract)
    base = dict(terms, base=contract["base"], lifecycle_problem=_lifecycle_problem(contract, now))
    if terms["model"] == "shared_fleet":
        counts = dict.fromkeys(terms["types"], 0)
        restrictions = {}
        for frame in shared_eligibility(con, contract, fleet, now):
            if frame["eligible"]:
                counts[frame["type"]] += 1
            else:
                why = frame["restriction"]
                restrictions[why] = restrictions.get(why, 0) + 1
        return dict(base, counts=counts, exclusions=restrictions)
    dependencies = _dependencies(con, now)
    active = {r["asset_id"]: dict(r) for r in con.execute("""SELECT * FROM acmi_aircraft_commitments
        WHERE contract_id=? AND released_at IS NULL ORDER BY assigned_at,id""", (contract["id"],))}
    frames = {f["asset_id"]: _candidate(con, f, contract, terms, fleet, dependencies, now)
              for f in _fleet(con, terms, now)}
    # An established commitment remains visible even if later fleet or terms
    # metadata makes the type ineligible.
    for asset, assignment in active.items():
        frame = frames.get(asset)
        if frame is None:
            raw = next(iter(_fleet(con, terms, now, asset)), None)
            frame = _candidate(con, raw, contract, terms, fleet, dependencies, now) if raw else None
        if frame:
            frame = dict(frame, restriction=_operation_problem(frame, dependencies, acquiring=False)
                         or _lease_problem(frame, contract, now, shared=False))
        assignment["aircraft"] = frame
    rows = [dict(r) for r in con.execute("""SELECT * FROM acmi_aircraft_commitments
        WHERE contract_id=? ORDER BY assigned_at DESC,id DESC LIMIT ? OFFSET ?""",
        (contract["id"], page_size + 1, history_offset))]
    approved = contract["approved_aircraft_count"]
    return dict(base, approved=approved, assigned=len(active), remaining=max(0, approved - len(active)),
                current=list(active.values()), candidates=[f for key, f in frames.items() if key not in active],
                history=rows[:page_size], history_more=len(rows) > page_size)


def change(con, contract, action, asset, assignment_id, reason, actor, now, fleet):
    """Caller holds PAC's writer lock and has checked permissions and contract revision."""
    terms = _terms(con, contract) if contract["current_version"] is not None else None
    if not terms or terms["model"] != "dedicated":
        raise ValueError("Choose an awarded Dedicated Aircraft contract.")
    key = contract["id"]
    previous = None
    dependencies = _dependencies(con, now)
    if action in ("release", "substitute"):
        previous = con.execute("""SELECT a.*,f.reg,f.status,f.type FROM acmi_aircraft_commitments a
            JOIN airframes f USING(asset_id) WHERE a.id=? AND a.contract_id=? AND a.released_at IS NULL""",
            (assignment_id, key)).fetchone()
        if not previous:
            raise ValueError("The current assignment could not be found on this contract.")
        if action == "substitute" and previous["version"] != contract["current_version"]:
            raise ValueError("The assigned terms version differs from the current agreement. Review before replacing.")
        if issue := _operation_problem(previous, dependencies, acquiring=False):
            raise ValueError(issue)
    if action != "release":
        if issue := _lifecycle_problem(contract, now):
            raise ValueError(issue)
        assigned = con.execute("""SELECT COUNT(*) FROM acmi_aircraft_commitments
            WHERE contract_id=? AND released_at IS NULL""", (key,)).fetchone()[0]
        if assigned - int(previous is not None) >= contract["approved_aircraft_count"]:
            raise ValueError("The approved dedicated aircraft quantity has already been reached.")
        frame = next(iter(_fleet(con, terms, now, asset)), None)
        if not frame:
            raise ValueError("Choose an aircraft from the PAC fleet.")
        candidate = _candidate(con, frame, contract, terms, fleet, dependencies, now)
        if not candidate["eligible"]:
            raise ValueError(candidate["restriction"])
    old_id = previous["id"] if previous else None
    if previous:
        con.execute("""UPDATE acmi_aircraft_commitments SET released_at=?,released_by=?,release_reason=? WHERE id=?""",
                    (now, actor, reason, old_id))
    new_id = None
    if action != "release":
        new_id = uuid4().hex
        con.execute("INSERT OR IGNORE INTO acmi_aircraft_identities VALUES (?)", (asset,))
        con.execute("""INSERT INTO acmi_aircraft_commitments
            (id,contract_id,version,asset_id,registration,assigned_at,assigned_by,assignment_reason,replaces_id)
            VALUES (?,?,?,?,?,?,?,?,?)""",
            (new_id, key, contract["current_version"], asset, frame["reg"], now, actor, reason, old_id))
    return old_id, new_id
