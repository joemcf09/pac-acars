"""Outbound ACMI configuration only. All timestamps are UTC Unix seconds.

Each version runs from effective_at until the next version or the contract's
exclusive end. Write the tiers and entitlements in the same transaction as
the terms. Selecting (current_version, current_tier) seals that version.
"""
import re

DEFAULT_SETTINGS = {
    "acmi_enabled": False,
    "acmi_min_rate_cents": 900_000,
    "acmi_max_rate_cents": 1_050_000,
}
MAX_TIMESTAMP = 253402300799  # last second of year 9999 UTC
STATUSES = ("draft", "awarded", "positioning", "active", "suspended", "draining", "completed", "terminated")
SERVICE_MODELS = ("fixed_timetable", "flexible_frequency", "on_demand")
AIRCRAFT_COMMITMENTS = ("dedicated", "shared_fleet")
MODEL_DEFAULTS = {"service_model": SERVICE_MODELS[0], "aircraft_commitment": AIRCRAFT_COMMITMENTS[0],
                  "operating_divisions": (), "operating_restrictions": None}
_DEPENDENTS = ("tier_routes", "terms_models", "tiers", "routes", "contract_terms", "history", "draft_revisions")


def enabled(settings):
    """Only explicit JSON true opts in. The flag controls commercial administration."""
    return isinstance(settings, dict) and settings.get("acmi_enabled") is True


def _managed_id(contract_id):
    return bool(re.fullmatch(r"acmi-[0-9a-f]{32}", contract_id))


def managed_reference(con, contract_id):
    """Resolve a commercial contract ID independently of its customer label."""
    return bool(contract_id and (_managed_id(contract_id) or
                con.execute("SELECT 1 FROM acmi_contracts WHERE id=?", (contract_id,)).fetchone()))


def validate_soc_association(con, terms):
    key = terms.get("contract_id")
    if not key:
        return
    row = con.execute("""SELECT COALESCE(json_extract(d.proposal,'$.customer_id'),c.customer_id)
        FROM acmi_contracts c LEFT JOIN acmi_draft_revisions d
        ON c.status='draft' AND d.contract_id=c.id AND d.revision=c.revision WHERE c.id=?""", (key,)).fetchone()
    if not row and (_managed_id(key) or terms.get("scheduling_model") == "basic"):
        raise ValueError("Choose an existing registered contract.")
    if row and terms.get("customer_ref") != "acmi:" + row[0]:
        raise ValueError("The registered contract must belong to the selected registered customer.")


def migrate(con):
    """Add empty tables inside the caller's preparation transaction."""
    con.execute("""CREATE TABLE IF NOT EXISTS acmi_customers (
        id TEXT PRIMARY KEY NOT NULL CHECK(length(trim(id)) > 0),
        code TEXT NOT NULL UNIQUE CHECK(length(code) > 0 AND code NOT GLOB '*[^A-Z0-9_-]*'),
        name TEXT NOT NULL CHECK(length(trim(name)) > 0),
        branding TEXT,
        active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1))
    ) WITHOUT ROWID""")
    con.execute(f"""CREATE TABLE IF NOT EXISTS acmi_contracts (
        id TEXT PRIMARY KEY NOT NULL CHECK(length(trim(id)) > 0),
        customer_id TEXT NOT NULL REFERENCES acmi_customers(id),
        name TEXT NOT NULL CHECK(length(trim(name)) > 0),
        status TEXT NOT NULL DEFAULT 'draft' CHECK(status IN {STATUSES}),
        starts_at INTEGER NOT NULL CHECK(typeof(starts_at)='integer' AND starts_at > 0),
        ends_at INTEGER NOT NULL CHECK(typeof(ends_at)='integer' AND ends_at <= {MAX_TIMESTAMP}),
        base TEXT NOT NULL CHECK(base GLOB '[A-Z][A-Z][A-Z][A-Z]'),
        approved_aircraft_count INTEGER NOT NULL DEFAULT 1 CHECK(approved_aircraft_count IN (1,2)),
        current_version INTEGER, current_tier INTEGER,
        CHECK(starts_at < ends_at),
        CHECK((status='draft' AND current_version IS NULL AND current_tier IS NULL)
              OR (current_version IS NOT NULL AND current_tier IS NOT NULL)),
        FOREIGN KEY(id,current_version,current_tier) REFERENCES acmi_tiers(contract_id,version,ordinal)
    ) WITHOUT ROWID""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_acmi_contract_customer ON acmi_contracts(customer_id,status)")
    con.execute("""CREATE TABLE IF NOT EXISTS acmi_contract_terms (
        contract_id TEXT NOT NULL REFERENCES acmi_contracts(id),
        version INTEGER NOT NULL CHECK(typeof(version)='integer' AND version > 0),
        effective_at INTEGER NOT NULL CHECK(typeof(effective_at)='integer'),
        eligible_types TEXT NOT NULL CHECK(json_valid(eligible_types) AND json_array_length(eligible_types) > 0),
        cost_policy TEXT NOT NULL CHECK(json_valid(cost_policy) AND json_type(cost_policy)='object'),
        livery TEXT,
        PRIMARY KEY(contract_id,version),
        UNIQUE(contract_id,effective_at)
    ) WITHOUT ROWID""")
    _migrate_tiers(con)
    _migrate_routes(con)
    # Day mask bit 0 is Monday. Frequency is departures per selected day.
    con.execute("""CREATE TABLE IF NOT EXISTS acmi_tier_routes (
        contract_id TEXT NOT NULL, version INTEGER NOT NULL, ordinal INTEGER NOT NULL,
        route_id TEXT NOT NULL,
        frequency INTEGER NOT NULL CHECK(typeof(frequency)='integer' AND frequency > 0),
        operating_days INTEGER NOT NULL CHECK(typeof(operating_days)='integer' AND operating_days BETWEEN 1 AND 127),
        start_minute INTEGER NOT NULL DEFAULT 0 CHECK(typeof(start_minute)='integer' AND start_minute >= 0),
        end_minute INTEGER NOT NULL DEFAULT 1440 CHECK(typeof(end_minute)='integer' AND end_minute <= 1440),
        CHECK(start_minute < end_minute),
        PRIMARY KEY(contract_id,version,ordinal,route_id),
        FOREIGN KEY(contract_id,version,ordinal) REFERENCES acmi_tiers(contract_id,version,ordinal),
        FOREIGN KEY(contract_id,route_id) REFERENCES acmi_routes(contract_id,route_id)
    ) WITHOUT ROWID""")
    con.execute(f"""CREATE TABLE IF NOT EXISTS acmi_history (
        id TEXT PRIMARY KEY NOT NULL CHECK(length(trim(id)) > 0),
        contract_id TEXT NOT NULL REFERENCES acmi_contracts(id),
        action TEXT NOT NULL CHECK(length(trim(action)) > 0),
        old_state TEXT, new_state TEXT,
        actor TEXT NOT NULL CHECK(length(trim(actor)) > 0),
        reason TEXT NOT NULL CHECK(length(trim(reason)) > 0),
        at INTEGER NOT NULL DEFAULT (CAST(strftime('%s','now') AS INTEGER))
            CHECK(typeof(at)='integer' AND at BETWEEN 1 AND {MAX_TIMESTAMP})
    ) WITHOUT ROWID""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_acmi_history_contract ON acmi_history(contract_id,at)")
    _admin_schema(con)
    _integrity(con)


def _migrate_routes(con):
    legacy = con.execute("""SELECT 1 FROM sqlite_master WHERE type='table' AND name='acmi_routes'
                            AND (sql LIKE '%flight_number TEXT NOT NULL%' OR sql LIKE '%planned_minutes INTEGER NOT NULL%')""").fetchone()
    if legacy:
        if not con.in_transaction:
            raise RuntimeError("Upgrade ACMI routes inside database preparation")
        deferred = con.execute("PRAGMA defer_foreign_keys").fetchone()[0]
        con.execute("PRAGMA defer_foreign_keys=ON")
        con.execute("CREATE TEMP TABLE acmi_old_routes AS SELECT * FROM acmi_routes")
        con.execute("DROP TABLE acmi_routes")
    con.execute("""CREATE TABLE IF NOT EXISTS acmi_routes (
        contract_id TEXT NOT NULL REFERENCES acmi_contracts(id),
        route_id TEXT NOT NULL CHECK(length(trim(route_id)) > 0),
        origin TEXT NOT NULL CHECK(origin GLOB '[A-Z][A-Z][A-Z][A-Z]'),
        destination TEXT NOT NULL CHECK(destination GLOB '[A-Z][A-Z][A-Z][A-Z]' AND destination <> origin),
        flight_number TEXT CHECK(length(trim(flight_number)) > 0),
        planned_minutes INTEGER CHECK(planned_minutes IS NULL OR
                                      (typeof(planned_minutes)='integer' AND planned_minutes > 0)),
        payload_profile TEXT,
        PRIMARY KEY(contract_id,route_id)
    ) WITHOUT ROWID""")
    if legacy:
        con.execute("INSERT INTO acmi_routes SELECT * FROM temp.acmi_old_routes")
        con.execute("DROP TABLE temp.acmi_old_routes")
        if not deferred:
            con.execute("PRAGMA defer_foreign_keys=OFF")


def _admin_schema(con):
    for table in ("contracts", "customers"):
        if "revision" not in {row[1] for row in con.execute(f"PRAGMA table_info(acmi_{table})")}:
            con.execute(f"ALTER TABLE acmi_{table} ADD COLUMN revision INTEGER NOT NULL DEFAULT 0")

    customer_columns = {row[1] for row in con.execute("PRAGMA table_info(acmi_customers)")}
    if "number_namespace" not in customer_columns:
        con.execute("ALTER TABLE acmi_customers ADD COLUMN number_namespace TEXT")
        con.execute("ALTER TABLE acmi_customers ADD COLUMN number_start INTEGER")
    con.execute("""CREATE TABLE IF NOT EXISTS acmi_draft_revisions (
        contract_id TEXT NOT NULL REFERENCES acmi_contracts(id),
        revision INTEGER NOT NULL CHECK(revision > 0),
        proposal TEXT NOT NULL CHECK(json_valid(proposal) AND json_type(proposal)='object'),
        PRIMARY KEY(contract_id,revision)
    ) WITHOUT ROWID""")
    con.execute(f"""CREATE TABLE IF NOT EXISTS acmi_terms_models (
        contract_id TEXT NOT NULL,
        version INTEGER NOT NULL,
        service_model TEXT NOT NULL CHECK(service_model IN {SERVICE_MODELS}),
        aircraft_commitment TEXT NOT NULL CHECK(aircraft_commitment IN {AIRCRAFT_COMMITMENTS}),
        operating_divisions TEXT NOT NULL CHECK(json_valid(operating_divisions)
                                               AND json_type(operating_divisions)='array'),
        operating_restrictions TEXT,
        requirements TEXT NOT NULL CHECK(json_valid(requirements) AND json_type(requirements)='object'),
        PRIMARY KEY(contract_id,version),
        FOREIGN KEY(contract_id,version) REFERENCES acmi_contract_terms(contract_id,version)
    ) WITHOUT ROWID""")
    # Replace older triggers once, after the additive table exists.
    for name, marker in (("discard_draft", "acmi_terms_models"), ("current_tier", "acmi_terms_models")):
        trigger = con.execute("SELECT sql FROM sqlite_master WHERE name=?", ("acmi_" + name,)).fetchone()
        if trigger and marker not in trigger[0]:
            con.execute(f"DROP TRIGGER acmi_{name}")


def _migrate_tiers(con):
    # Only pre-review development logbooks have the original commercial CHECK.
    # SQLite cannot remove it in place. Keep the same table name for both
    # inbound references, and restore sealed tiers before installing triggers.
    legacy = con.execute("""SELECT 1 FROM sqlite_master WHERE type='table' AND name='acmi_tiers'
                            AND sql LIKE '%rate_cents BETWEEN%'""").fetchone()
    if legacy:
        if not con.in_transaction:
            raise RuntimeError("Upgrade the original ACMI schema inside database preparation")
        deferred = con.execute("PRAGMA defer_foreign_keys").fetchone()[0]
        con.execute("PRAGMA defer_foreign_keys=ON")
        con.execute("CREATE TEMP TABLE acmi_old_tiers AS SELECT * FROM acmi_tiers")
        con.execute("DROP TABLE acmi_tiers")
        for table in ("contracts", *_DEPENDENTS):
            con.execute(f"DROP TRIGGER IF EXISTS acmi_{table}_retain")
    con.execute("""CREATE TABLE IF NOT EXISTS acmi_tiers (
        contract_id TEXT NOT NULL, version INTEGER NOT NULL,
        ordinal INTEGER NOT NULL CHECK(typeof(ordinal)='integer' AND ordinal > 0),
        name TEXT NOT NULL CHECK(length(trim(name)) > 0),
        target_minutes INTEGER NOT NULL CHECK(typeof(target_minutes)='integer' AND target_minutes > 0),
        rate_cents INTEGER NOT NULL CHECK(typeof(rate_cents)='integer' AND rate_cents > 0),
        PRIMARY KEY(contract_id,version,ordinal),
        FOREIGN KEY(contract_id,version) REFERENCES acmi_contract_terms(contract_id,version)
    ) WITHOUT ROWID""")
    if legacy:
        con.execute("INSERT INTO acmi_tiers SELECT * FROM temp.acmi_old_tiers")
        con.execute("DROP TABLE temp.acmi_old_tiers")
        if not deferred:
            con.execute("PRAGMA defer_foreign_keys=OFF")


def _integrity(con):
    # PAC connections do not enable foreign_keys. Enforce these references
    # locally without changing delete/update behaviour on unrelated tables.
    # Keep identities stable and block REPLACE, which can bypass delete triggers.
    identities = {
        "customers": "id=NEW.id OR code=NEW.code",
        "terms_models": "contract_id=NEW.contract_id AND version=NEW.version",
        "contracts": "id=NEW.id",
        "routes": "contract_id=NEW.contract_id AND route_id=NEW.route_id",
        "history": "id=NEW.id",
        "tiers": "contract_id=NEW.contract_id AND version=NEW.version AND ordinal=NEW.ordinal",
        "tier_routes": "contract_id=NEW.contract_id AND version=NEW.version AND ordinal=NEW.ordinal AND route_id=NEW.route_id",
    }
    for table in (*identities, "contract_terms", "draft_revisions"):
        fields = {"customers": " OF id,code", "contracts": " OF id,customer_id"}.get(table, "")
        con.execute(f"""CREATE TRIGGER IF NOT EXISTS acmi_{table}_immutable BEFORE UPDATE{fields} ON acmi_{table}
            BEGIN SELECT RAISE(ABORT,'Immutable ACMI record or identity'); END""")
    for table, match in identities.items():
        con.execute(f"""CREATE TRIGGER IF NOT EXISTS acmi_{table}_duplicate BEFORE INSERT ON acmi_{table}
            WHEN EXISTS (SELECT 1 FROM acmi_{table} WHERE {match})
            BEGIN SELECT RAISE(ABORT,'Duplicate ACMI identity'); END""")

    con.execute("""CREATE TRIGGER IF NOT EXISTS acmi_customers_retain BEFORE DELETE ON acmi_customers
        BEGIN SELECT RAISE(ABORT,'Retain ACMI customers'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS acmi_no_return_to_draft BEFORE UPDATE OF status ON acmi_contracts
        WHEN OLD.status <> 'draft' AND NEW.status = 'draft'
        BEGIN SELECT RAISE(ABORT,'Cannot return an established contract to draft'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS acmi_contracts_retain BEFORE DELETE ON acmi_contracts
        WHEN OLD.status <> 'draft'
        BEGIN SELECT RAISE(ABORT,'Only draft contracts can be deleted'); END""")
    # Delete dependents only after the draft parent is gone, in the same SQL
    # statement. Even draft history cannot be edited or removed separately.
    for table in _DEPENDENTS:
        con.execute(f"""CREATE TRIGGER IF NOT EXISTS acmi_{table}_retain BEFORE DELETE ON acmi_{table}
            WHEN EXISTS (SELECT 1 FROM acmi_contracts WHERE id=OLD.contract_id)
            BEGIN SELECT RAISE(ABORT,'Retain ACMI records'); END""")
    cleanup = "\n".join(f"DELETE FROM acmi_{table} WHERE contract_id=OLD.id;" for table in _DEPENDENTS)
    con.execute(f"""CREATE TRIGGER IF NOT EXISTS acmi_discard_draft AFTER DELETE ON acmi_contracts
        BEGIN {cleanup} END""")

    con.execute("""CREATE TRIGGER IF NOT EXISTS acmi_contract_parent BEFORE INSERT ON acmi_contracts
        WHEN NEW.current_version IS NOT NULL OR NOT EXISTS (SELECT 1 FROM acmi_customers WHERE id=NEW.customer_id)
        BEGIN SELECT RAISE(ABORT,'Start with a draft for an existing customer'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS acmi_contract_header BEFORE UPDATE OF
        name,base,approved_aircraft_count,starts_at,ends_at ON acmi_contracts
        WHEN OLD.status <> 'draft'
        BEGIN SELECT RAISE(ABORT,'Immutable established contract header'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS acmi_draft_revision_insert BEFORE INSERT ON acmi_draft_revisions
        WHEN NOT EXISTS (SELECT 1 FROM acmi_contracts WHERE id=NEW.contract_id
                          AND status='draft' AND revision>=NEW.revision)
          OR EXISTS (SELECT 1 FROM acmi_draft_revisions WHERE contract_id=NEW.contract_id AND revision=NEW.revision)
        BEGIN SELECT RAISE(ABORT,'Invalid or duplicate ACMI draft revision'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS acmi_contract_dates BEFORE UPDATE OF starts_at,ends_at ON acmi_contracts
        WHEN EXISTS (SELECT 1 FROM acmi_contract_terms WHERE contract_id=OLD.id)
        BEGIN SELECT RAISE(ABORT,'Contract dates already have terms'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS acmi_terms_models_parent BEFORE INSERT ON acmi_terms_models
        WHEN NOT EXISTS (SELECT 1 FROM acmi_contract_terms WHERE contract_id=NEW.contract_id AND version=NEW.version)
        BEGIN SELECT RAISE(ABORT,'Missing ACMI terms'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS acmi_current_tier BEFORE UPDATE OF current_version,current_tier ON acmi_contracts
        WHEN COALESCE(NEW.current_version,0) < OLD.current_version OR
             (NEW.current_version IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM acmi_tiers t
                LEFT JOIN acmi_terms_models m ON m.contract_id=t.contract_id AND m.version=t.version
                WHERE t.contract_id=NEW.id AND t.version=NEW.current_version AND t.ordinal=NEW.current_tier
                  AND (CASE WHEN m.service_model IS NULL OR m.service_model='fixed_timetable'
                      THEN EXISTS (SELECT 1 FROM acmi_tier_routes r WHERE
                          r.contract_id=t.contract_id AND r.version=t.version AND r.ordinal=t.ordinal)
                      ELSE json_array_length(m.requirements, '$."' || t.ordinal || '"') > 0 END)))
        BEGIN SELECT RAISE(ABORT,'Select a configured tier without reverting terms'); END""")
    for table in ("history", "routes"):
        con.execute(f"""CREATE TRIGGER IF NOT EXISTS acmi_{table}_parent BEFORE INSERT ON acmi_{table}
            WHEN NOT EXISTS (SELECT 1 FROM acmi_contracts WHERE id=NEW.contract_id)
            BEGIN SELECT RAISE(ABORT,'Unknown ACMI contract'); END""")

    con.execute("""CREATE TRIGGER IF NOT EXISTS acmi_next_terms BEFORE INSERT ON acmi_contract_terms
        WHEN NOT EXISTS (SELECT 1 FROM acmi_contracts WHERE id=NEW.contract_id
            AND NEW.effective_at >= starts_at AND NEW.effective_at < ends_at
            AND (NEW.version > 1 OR NEW.effective_at=starts_at))
          OR NEW.version <> (SELECT COALESCE(MAX(version),0)+1 FROM acmi_contract_terms WHERE contract_id=NEW.contract_id)
          OR NEW.effective_at <= (SELECT MAX(effective_at) FROM acmi_contract_terms WHERE contract_id=NEW.contract_id)
        BEGIN SELECT RAISE(ABORT,'Invalid ACMI terms version or effective date'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS acmi_tier_parent BEFORE INSERT ON acmi_tiers
        WHEN NOT EXISTS (SELECT 1 FROM acmi_contract_terms WHERE contract_id=NEW.contract_id AND version=NEW.version)
        BEGIN SELECT RAISE(ABORT,'Missing ACMI terms'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS acmi_entitlement_parents BEFORE INSERT ON acmi_tier_routes
        WHEN NOT EXISTS (SELECT 1 FROM acmi_tiers WHERE contract_id=NEW.contract_id
                        AND version=NEW.version AND ordinal=NEW.ordinal)
          OR NOT EXISTS (SELECT 1 FROM acmi_routes WHERE contract_id=NEW.contract_id AND route_id=NEW.route_id)
        BEGIN SELECT RAISE(ABORT,'Missing ACMI tier or route'); END""")
    for table in ("tiers", "tier_routes", "terms_models"):
        con.execute(f"""CREATE TRIGGER IF NOT EXISTS acmi_{table}_sealed BEFORE INSERT ON acmi_{table}
            WHEN NEW.version <= (SELECT current_version FROM acmi_contracts WHERE id=NEW.contract_id)
            BEGIN SELECT RAISE(ABORT,'Create a new terms version'); END""")


def delete_draft(con, contract_id):
    """Discard a never-awarded draft with its configuration and draft-only history.

    A savepoint also rolls back partial trigger work on SQLite RAISE(FAIL).
    An enclosing transaction, if present, remains owned by the caller.
    """
    con.execute("SAVEPOINT acmi_delete_draft")
    try:
        deleted = con.execute("DELETE FROM acmi_contracts WHERE id=? AND status='draft'", (contract_id,))
        if deleted.rowcount != 1:
            raise ValueError("No such draft contract")
    except BaseException:
        if con.in_transaction:  # A SQLite transaction rollback also removes the savepoint.
            con.execute("ROLLBACK TO acmi_delete_draft")
            con.execute("RELEASE acmi_delete_draft")
        raise
    con.execute("RELEASE acmi_delete_draft")


def _text(row, key):
    value = row.get(key)
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError(f"Invalid {key}")
    return value


def _whole(value, key, minimum=1, maximum=2**63 - 1):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"Invalid {key}")
    return value


def _rows(row, key):
    values = row.get(key)
    if not isinstance(values, list) or not values or not all(isinstance(v, dict) for v in values):
        raise ValueError(f"Expected a nonempty list of {key}")
    return values


def rate_limits(settings):
    """Validate PAC's current rate policy for new and amended terms only."""
    if not isinstance(settings, dict):
        raise ValueError("Expected ACMI rate settings")
    low, high = "acmi_min_rate_cents", "acmi_max_rate_cents"
    minimum = _whole(settings.get(low, DEFAULT_SETTINGS[low]), low)
    maximum = _whole(settings.get(high, DEFAULT_SETTINGS[high]), high, minimum)
    return minimum, maximum


def validate_contract(con, terms, *, fleet, airports, settings, divisions=()):
    """Check a complete proposed configuration without writing to the logbook.

    Supply PAC's fleet, airport mappings and current server settings. Validate
    only proposed versions, never reprice stored terms. Tier routes are entitlements
    referencing the top-level route definitions by route_id. Rates are US cents
    per block hour and targets are monthly block minutes.
    """
    if not isinstance(terms, dict):
        raise ValueError("Expected contract configuration")
    customer = _text(terms, "customer_id")
    if not con.execute("SELECT 1 FROM acmi_customers WHERE id=? AND active=1", (customer,)).fetchone():
        raise ValueError("Unknown or inactive customer")
    _text(terms, "name")
    start = _whole(terms.get("starts_at"), "starts_at", 1, MAX_TIMESTAMP)
    end = _whole(terms.get("ends_at"), "ends_at", start + 1, MAX_TIMESTAMP)
    if terms.get("status", "draft") not in STATUSES:
        raise ValueError("Invalid contract status")
    version = _whole(terms.get("version", 1), "version")
    if version == 1:
        _whole(terms.get("effective_at", start), "effective_at", start, start)
    else:
        _whole(terms.get("effective_at"), "effective_at", start + 1, end - 1)
    service_model = terms.get("service_model", "fixed_timetable")
    aircraft_commitment = terms.get("aircraft_commitment", "dedicated")
    if service_model not in SERVICE_MODELS or aircraft_commitment not in AIRCRAFT_COMMITMENTS:
        raise ValueError("Choose valid service and aircraft commitment models.")
    selected_divisions = terms.get("operating_divisions", [])
    if (not isinstance(selected_divisions, list) or
            any(not isinstance(d, str) or d not in divisions for d in selected_divisions) or
            len(set(selected_divisions)) != len(selected_divisions)):
        raise ValueError("Choose valid operating divisions.")
    if aircraft_commitment == "dedicated":
        _whole(terms.get("approved_aircraft_count", 1), "approved_aircraft_count", 1, 2)
        if selected_divisions:
            raise ValueError("Operating divisions apply to Shared Fleet.")
    elif terms.get("approved_aircraft_count") is not None:
        raise ValueError("Shared Fleet does not specify a dedicated aircraft quantity.")
    if terms.get("operating_restrictions") is not None:
        _text(terms, "operating_restrictions")
    types = terms.get("eligible_types")
    if (not isinstance(types, list) or not types
            or any(not isinstance(code, str) or code not in fleet for code in types)
            or len(set(types)) != len(types)):
        raise ValueError("Invalid eligible aircraft types")
    if selected_divisions and any(fleet[code].get("division") not in selected_divisions for code in types):
        raise ValueError("Eligible aircraft must belong to the selected divisions.")
    policy = terms.get("cost_policy")
    costs = ("fuel", "landing_fees", "handling", "navigation")
    if not isinstance(policy, dict) or any(key not in costs or payer not in ("pac", "customer")
                                           for key, payer in policy.items()):
        raise ValueError("Invalid operating cost policy")
    if terms.get("livery") is not None:
        _text(terms, "livery")

    def airport(row, key):
        code = _text(row, key)
        if not re.fullmatch("[A-Z]{4}", code) or code not in airports:
            raise ValueError(f"Invalid {key} airport")
        return code

    airport(terms, "base")
    routes = {}
    for route in _rows(terms, "routes"):
        route_id = _text(route, "route_id")
        if route_id in routes or airport(route, "origin") == airport(route, "destination"):
            raise ValueError("Duplicate route ID or identical endpoints")
        routes[route_id] = (route["origin"], route["destination"])
        if route.get("flight_number") is not None:
            _text(route, "flight_number")
        if route.get("payload_profile") is not None:
            _text(route, "payload_profile")
        if service_model == "fixed_timetable" or route.get("planned_minutes") is not None:
            _whole(route.get("planned_minutes"), "planned_minutes")

    minimum, maximum = rate_limits(settings)
    tiers = _rows(terms, "tiers")
    _whole(terms.get("current_tier"), "current_tier", 1, len(tiers))
    for ordinal, tier in enumerate(tiers, 1):
        _whole(tier.get("ordinal"), "ordinal", ordinal, ordinal)
        _text(tier, "name")
        _whole(tier.get("target_minutes"), "target_minutes")
        _whole(tier.get("rate_cents"), "rate_cents", minimum, maximum)
        if service_model == "flexible_frequency":
            if tier.get("routes"):
                raise ValueError("Configure flexible routes within ordered fulfillment commitments.")
            _validate_commitments(tier, routes)
            continue
        if tier.get("commitments"):
            raise ValueError("Fulfillment commitments apply to Flexible Frequency.")
        entitled = set()
        for item in _rows(tier, "routes"):
            route_id = _text(item, "route_id")
            if route_id not in routes or route_id in entitled:
                raise ValueError("Unknown or duplicate tier route")
            entitled.add(route_id)
            if service_model == "on_demand":
                if set(item) - {"route_id"}:
                    raise ValueError("On-demand routes do not have a recurring timetable.")
                continue
            _whole(item.get("frequency"), "frequency")
            _whole(item.get("operating_days"), "operating_days", 1, 127)
            first = _whole(item.get("start_minute", 0), "start_minute", 0, 1439)
            _whole(item.get("end_minute", 1440), "end_minute", first + 1, 1440)


def _validate_commitments(tier, routes):
    ids, sequences = set(), set()
    for item in _rows(tier, "commitments"):
        key = _text(item, "commitment_id")
        unit, period = item.get("unit"), item.get("period")
        if key in ids or period not in ("daily", "weekly", "monthly"):
            raise ValueError("Use distinct commitments with a daily, weekly or monthly period.")
        ids.add(key)
        _whole(item.get("required_count"), "required fulfillment count")
        sequence = item.get("route_ids")
        if (not isinstance(sequence, list) or
                any(not isinstance(r, str) or r not in routes for r in sequence)):
            raise ValueError("Choose an approved route for each ordered sector.")
        if not ((unit == "sector" and len(sequence) == 1) or
                (unit == "round_trip" and len(sequence) == 2) or
                (unit == "sequence" and len(sequence) >= 2)):
            raise ValueError("Choose the required number of sectors for the fulfillment unit.")
        legs = [routes[r] for r in sequence]
        if any(left[1] != right[0] for left, right in zip(legs, legs[1:])):
            raise ValueError("Each sector must depart where the preceding sector arrives.")
        if unit == "round_trip" and legs[-1][1] != legs[0][0]:
            raise ValueError("A round trip must return to its origin.")
        if tuple(legs) in sequences:
            raise ValueError("Combine duplicate commitments for the same route sequence.")
        sequences.add(tuple(legs))
