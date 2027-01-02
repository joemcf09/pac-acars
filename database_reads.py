"""Owned PAC read projections with explicit SQLite and MariaDB dialect choices."""
from database_provider import select_rows

def filed_count(marker, *, named_column=False):
    field = "COUNT(*) AS flights_filed" if named_column else "COUNT(*)"
    return f"SELECT {field} FROM pireps WHERE pilot_id={marker} AND COALESCE(demo,0)=0"


PILOT_FILED_COUNT = filed_count("?")


def json_scalar(backend, column, path):
    # Each column and path here is a source-owned literal. The nested CASE
    # prevents evaluation on malformed legacy JSON on either engine.
    extraction = f"JSON_EXTRACT({column},'{path}')"
    if backend == "mariadb":
        extraction = f"CASE WHEN JSON_TYPE({extraction}) <> 'NULL' THEN JSON_UNQUOTE({extraction}) END"
    return f"CASE WHEN JSON_VALID({column}) THEN {extraction} END"


def statements(backend):
    if backend == "sqlite":
        bind = lambda key: ":" + key
        text_type = "TEXT"
        number_type = "REAL"
        whole_type = "INTEGER"
    elif backend == "mariadb":
        bind = lambda key: "%(" + key + ")s"
        text_type = "CHAR"
        number_type = "DOUBLE"
        whole_type = "SIGNED"
    else:
        raise ValueError("Unsupported read projection dialect")

    pilot, start, end = (bind(key) for key in ("pilot", "start", "end"))
    size, skip, now = (bind(key) for key in ("page_size", "offset", "now"))
    dispatch = lambda path: json_scalar(backend, "b.data", path)
    return {
        "pilot_dashboard": f"""
            SELECT p.id AS pilot_id,p.name,p.location,
                   (SELECT COUNT(*) FROM pireps f WHERE f.pilot_id=p.id AND COALESCE(f.demo,0)=0) AS flights_filed,
                   {dispatch('$.flight_number')} AS flight_number
            FROM pilots p LEFT JOIN bookings b ON b.pilot_id=p.id WHERE p.id={pilot}""",
        "pilot_filed_count": filed_count(pilot, named_column=True),
        "wallet": f"""
            SELECT pilot_id,kind,COUNT(*) AS entries,COALESCE(SUM(amount),0) AS amount
            FROM wallet WHERE time>={start} AND time<{end} AND pilot_id={pilot}
            GROUP BY pilot_id,kind ORDER BY pilot_id,kind""",
        "treasury": f"""
            SELECT kind,COUNT(*) AS entries,SUM(amount) AS amount
            FROM company_ledger WHERE time>={start} AND time<{end} GROUP BY kind ORDER BY kind""",
        "operating_finance": f"""
            SELECT source,COUNT(*) AS flights,SUM(revenue) AS revenue,SUM(cost) AS operating_expense,
                   SUM(revenue-COALESCE(cost,0)) AS contribution
            FROM flight_operations WHERE filed_at>={start} AND filed_at<{end}
               AND COALESCE(demo,0)=0 AND (source<>'human' OR review_status='Accepted')
            GROUP BY source ORDER BY source""",
        "flight_history": f"""
            SELECT source,CAST(id AS {text_type}) AS identity,asset_id,registration,filed_at,flight_number,dep,arr
            FROM flight_operations WHERE filed_at>={start} AND filed_at<{end} AND COALESCE(demo,0)=0
            ORDER BY filed_at,source,identity LIMIT {size} OFFSET {skip}""",
        "planning": f"""
            SELECT s.service AS service_id,s.id AS sector_id,s.origin,s.destination,s.dep,s.arr,
                   {json_scalar(backend,'r.terms','$.name')} AS service_name,
                   {json_scalar(backend,'r.terms','$.model')} AS schedule_model
            FROM soc_sector s JOIN soc_revision r ON r.service=s.service AND r.rev=s.rev
            WHERE r.state='published' AND s.state='planned' AND s.dep>={start} AND s.dep<{end}
            ORDER BY s.dep,s.id LIMIT {size} OFFSET {skip}""",
        "soc_board": f"""
            WITH departures AS (
                SELECT service,id,dep,arr,number,origin,destination,
                       ROW_NUMBER() OVER (PARTITION BY service ORDER BY dep,id) AS service_order
                FROM soc_sector WHERE state='planned' AND dep>={start} AND dep<{end}
            )
            SELECT service,id,dep,arr,number,origin,destination,service_order
            FROM departures ORDER BY dep,id LIMIT {size} OFFSET {skip}""",
        "fleet": """
            SELECT a.reg,a.asset_id,a.type,a.location,a.status,a.fuel_onboard_lbs,
                   CASE WHEN EXISTS (SELECT 1 FROM acmi_aircraft_commitments c
                       WHERE c.asset_id=a.asset_id AND c.released_at IS NULL) THEN 1 ELSE 0 END AS committed
            FROM airframes a ORDER BY a.reg""",
        "cargo": """
            SELECT current_station,status,COUNT(*) AS awbs,SUM(pieces) AS pieces,
                   SUM(gross_weight_lbs) AS gross_weight_lbs
            FROM cargo_shipments WHERE status IN ('AT_STATION','BOOKED')
            GROUP BY current_station,status ORDER BY current_station,status""",
        "manifest": f"""
            SELECT b.pilot_id,
                   CAST({dispatch('$.dispatch.totals.weight_lbs')} AS {number_type}) AS net_freight_lbs,
                   CAST({dispatch('$.dispatch.totals.uld_tare_lbs')} AS {number_type}) AS uld_tare_lbs
            FROM bookings b WHERE b.pilot_id={pilot}""",
        "commercial": """
            SELECT r.disposition,COUNT(*) AS shipments,SUM(r.eligible_cents) AS pending_cents
            FROM cargo_effective_commercial_reviews r
            JOIN cargo_shipments s ON s.id=r.shipment_id
            WHERE s.status IN ('AT_STATION','BOOKED') GROUP BY r.disposition ORDER BY r.disposition""",
        "cargo_revenue": f"""
            SELECT COUNT(*) AS effects,COALESCE(SUM(amount_cents),0) AS cargo_revenue_cents
            FROM cargo_commercial_effects WHERE recorded_at>={start} AND recorded_at<{end} AND voided_at IS NULL""",
        "maintenance": f"""
            SELECT state,COUNT(*) AS orders,
                   SUM(CAST({json_scalar(backend,'data','$.check_snapshot.cost_cents')} AS {whole_type})) AS quoted_cents
            FROM mx_orders WHERE state NOT IN ('completed','cancelled') GROUP BY state ORDER BY state""",
        "operations_health": f"""
            SELECT (SELECT COUNT(*) FROM live_missions WHERE status='open' AND expires>={now}) AS missions,
                   (SELECT COUNT(*) FROM urgent WHERE status='open' AND expires>={now}) AS urgent,
                   (SELECT COUNT(*) FROM jobs WHERE status='open' AND day={bind('day')} AND kind<>'contract'
                        AND (CAST({json_scalar(backend,'data','$.expires')} AS {number_type}) IS NULL
                             OR CAST({json_scalar(backend,'data','$.expires')} AS {number_type})>={now})) AS jobs""",
    }


SQLITE_READS = statements("sqlite")
MARIADB_READS = statements("mariadb")


def read_projection(connection, backend, name, parameters):
    if backend == "sqlite":
        queries = SQLITE_READS
    elif backend == "mariadb":
        queries = MARIADB_READS
    else:
        raise ValueError("Unsupported read projection dialect")
    return select_rows(connection, queries[name], parameters)
