# SQLite schema inventory

The [catalog](schema-catalog.json) is the column-by-column inventory. Each object includes its complete effective SQL, and each table includes column ordinal, declared type, nullability, default, PK ordinal, hidden/generated flag, foreign key target and actions, and index uniqueness/column order/collation/partial flag. The DDL records CHECK clauses, trigger bodies, view definitions and expression index terms. `sqlite_sequence` is present where SQLite created it and excluded from table counts. R-tree shadow tables are included in the navigation counts. Files were opened read-only for the final catalog pass.

| Synthetic store | Tables | Indexes, explicit / total | Views | Triggers | FK groups |
|---|---:|---:|---:|---:|---:|
| Operational logbook at bootstrap | 190 | — / 273 | 3 | 124 | — |
| Operational logbook with lazy DDL | 204 | 147 / 283 | 3 | 124 | 54 |
| Usage | 6 | 0 / 6 | 0 | 0 | 0 |
| Support | 1 | 2 / 3 | 0 | 0 | 0 |
| Maintenance control | 2 | 0 / 1 | 0 | 0 | 0 |
| Navigation catalogue | 2 | 0 / 0 | 0 | 0 | 0 |
| Navigation reference v2 | 24 | 7 / 12 | 0 | 0 | 7 |

All six captured catalogs passed SQLite integrity check. The FK check is evidence about the synthetic catalog, including seeded rows. Logbook has 48 partial indexes. The views are `cargo_effective_commercial_reviews`, `flight_operations` and `relief_qualifying_flights`. The logbook uses epoch seconds and SQLite REAL heavily, BLOB for compressed telemetry and other binary objects, TEXT for heterogeneous JSON and identifiers, and some expression indexes and trigger-enforced transitions. Engine-owned navigation shadow tables should travel with the reference artifact or be rebuilt using its supported importer.

The 14 lazy tables cover ACARS aborts, AWB sequence, stock state, route and season clocks, insurance, engagement, crew rest, monthly reports, payroll and trips. Their source entries and actual capture mode are in the [DDL sites](schema-source-sites.json) and [generator](inventory.py). The synthetic catalog cannot establish deployed schema drift. For authorized future profiling, compare normalized columns, bounds, triggers, index predicates and FK targets from one full backup to both the baseline and all relevant lazy/legacy definitions. Record difference and row count even for unrecognized tables. ADM-02 exports a newly constructed selected-column projection with separate indexes and redactions.

## Migration provenance and competing definitions

| Area | Current migration behavior and potential drift |
|---|---|
| Logbook / PIREP | [`app.prepare_database`](../../app.py#L555) creates `pireps` and calls module migrations. [`va.migrate`](../../va.py#L226) adds pilot, review, economics and booking references. `pirep_telemetry` splits recorder payloads with cursor/skip tables. Existing installs can contain inline, split and skipped/invalid records simultaneously. Duplicate-looking PIREP mission indexes have prior Finance review and require plans and usage evidence before retirement. [FIN-03](../fin-03/reporting-reliability.md) |
| SOC / ACMI | `soc_schema` plus generation, legacy marker and retained revision tables coexist with explicit migration functions. [SOC](../../schedules.py#L58) conditionally adds/rebuilds structures, [rotations](../../schedule_rotations.py#L16) moves earlier source definitions, and [ACMI](../../acmi.py#L82) rebuilds legacy tables with trigger/FK dependencies and deferred checks. Enumerate supported original releases and test old→current and fresh→current parity. |
| Cargo and awards | Old cargo mode, stock rows, financial correction records and historic manifest/booking JSON coexist with dynamic cargo, campaigns, custody and dated departures. Some operational data is materialized only when workers or requests run. Keep old and unknown tables until owners approve mapping. The candidate legacy references are not evidence of disuse. [Cargo reconciliation](../../cargo_reconciliation.py) · [Prior retirement assessment](../dc-04j/legacy-retirement.md) |
| Auth and Staff | Ad hoc `PRAGMA table_info` guards add auth columns. Trigger cleanup protects reused pilot IDs. Staff role policies and shop schema use their own version markers and retained references. [Auth](../../auth.py#L52) · [Staff roles](../../staff_roles.py#L23) · [Shop schema](../../shop_catalogue.py#L25) |
| Other stores | Support and usage bootstrap at route registration. Control catalogs bootstrap separately. Navigation v1/v2 is artifact-versioned. Diagnostics introspects and projects per profile, so field sets differ from the logbook. [Projection implementation](../../diagnostic_backups.py#L151) |

The [schema evolution index](schema-evolution.csv) records 151 upstream first-parent commit/file pairs where the diff matched DDL syntax in inventoried Python files. It is version-control evidence, not a deployment timeline. There is no single mandatory ordered migration ledger across the operational schema. Compare the [bootstrap call and DDL trace](schema-bootstrap-trace.json) with [static DDL sites](schema-source-sites.json) for repeated paths, conditionally obsolete objects and generated names. Missing check constraints and nullable legacy values are opportunities to document integrity gaps before adding constraints. Typical implicit edges include booking pilot and JSON aircraft reference, PIREP pilot/booking, wallet PIREP/pilot, gallery file/PIREP, cargo booking key and partner references. `shop_unresolved` has no declared primary key, so reconciliation must compare a row multiset or define a proven stable identity. Wallet and treasury maintain separately defined ledgers. Raw floating sums, old IDs and orphans require data profiling.

## Operational entity relationships

Each diagram labels relationships as logical examples. Use the catalog FK records for enforcement and actions. Several operational relationships run through retained JSON or an application-level effect identity.

```mermaid
erDiagram
  PILOTS ||--o| BOOKINGS : "pilot ID"
  PILOTS ||--o{ PIREPS : "pilot ID"
  PILOTS ||--o{ WALLET : "pilot ID"
  PILOTS ||--o{ TYPE_RATINGS : "pilot ID"
  PILOTS ||--o{ ROLES : "pilot assignment"
  PIREPS ||--o| PIREP_TELEMETRY : "PIREP ID"
  PIREPS ||--o| PIREP_EFFECTS : "accepted effects"
  BOOKINGS ||--o{ ACARS_CHECKPOINTS : "booking identity"
  BOOKINGS }o--o| AIRFRAMES : "release state"
  AIRFRAMES ||--o{ MX_ORDERS : "asset identity"
  AIRFRAMES ||--o{ MX_MOVEMENTS : "asset identity"
```

```mermaid
erDiagram
  SOC_SERVICE ||--o{ SOC_REVISION : "dated rules"
  SOC_REVISION ||--o{ SOC_SECTOR : "materialized sectors"
  SOC_ROTATION ||--o{ SOC_ROTATION_INSTANCE : "dated execution"
  SOC_SECTOR ||--o{ CARGO_DEPARTURE_OPPORTUNITIES : "opportunity"
  BOOKINGS ||--o{ CARGO_SHIPMENTS : "current booking custody"
  CARGO_SHIPMENTS ||--o{ CARGO_MOVEMENTS : "shipment history"
  CARGO_SHIPMENTS ||--o{ CARGO_COMMERCIAL_TERMS : "shipment terms"
  CARGO_COMMERCIAL_OPERATIONS ||--o{ CARGO_COMMERCIAL_EFFECTS : "operation identity"
  CARGO_CAMPAIGNS ||--o{ CARGO_CAMPAIGN_DELIVERIES : "credited delivery"
  ACMI_CONTRACTS ||--o{ ACMI_CONTRACT_TERMS : "retained terms"
  ACMI_CONTRACTS ||--o{ ACMI_AIRCRAFT_COMMITMENTS : "asset commitment"
  OTTO_DISPATCH_QUEUE ||--o| OTTO_FLIGHTS : "dispatch result"
  BRIDGE_INBOUND ||--o{ BRIDGE_PIECES : "external consignment"
```

PIREP recorder payloads, cargo manifest documents, and historical backups have disproportionate storage or transfer cost. The owner-reported ADM-03A baseline was 264.36 MiB for the logbook and 219.80 MiB attributed to `pireps`. This assessment did not measure production bytes or growth. [ADM-03A owner baseline](../adm-03a/README.md#L5)
