# Laboratory and historical verification

The [machine evidence](lab-evidence.json) holds all ordered result rows from the 15 matched projections, comparison digests for payloads, SQLite and MariaDB plans, query and serialization latency, connection creation and cleanup, failure checks, recovery timing and size. These are focused database projections. Their fields, order and predicates are the laboratory contracts described in [SQL portability](sql-portability.md). They do not switch any HTTP path to MariaDB. A successful MariaDB comparison includes identical planning and SOC rows at four offsets, null and empty values, distinct case, trailing whitespace, Unicode and valid and legacy invalid JSON. The snapshot test proves a committed update is visible to a new connection while an existing snapshot retains its established view.

| Area | Fixture and verification |
|---|---|
| Pilot dashboard and activity | Exact production filed-count predicate. Unicode name, a separate case-distinct identity, qualifying status and demo boundary. |
| Finance and treasury | Raw binary64 wallet and ledger amounts, balance, cargo effect and operational report totals. The compatible SQLite schema retains its amount values. |
| Planning and SOC | Published service/revision/sector relation, filtered date, JSON terms, ordered paging, window ordering and exact IDs. |
| Fleet and maintenance | Case-distinct registrations, original asset identity, active aircraft commitment, 64-bit cycles and maintenance quoted amount. |
| Cargo and ULD | AWB numbers, piece counts, warehouse/booked status, commercial effects and signed dispatch document with distinct net freight and tare. |
| Administration | Open and expired records, optional JSON and null-handling, read-only transaction and account enforcement. |

## Reconciliation

| Currency check | SQLite | MariaDB | Difference |
|---|---:|---:|---:|
| Pilot wallet balance | $122.40 | $122.40 | $0.00 |
| Treasury balance | $84.11 | $84.11 | $0.00 |
| Accepted flight revenue | $203.15 | $203.15 | $0.00 |
| Accepted flight operating expenses | $102.12 | $102.12 | $0.00 |
| Cargo revenue effects | $123.45 | $123.45 | $0.00 |
| Maintenance quote/liability fixture | $45.71 | $45.71 | $0.00 |
| Pending commercial obligation fixture | $20.01 | $20.01 | $0.00 |

Currency totals are compared as exact cents after applying the fixture report's decimal presentation rule. The verifier separately compares wallet and Treasury line IDs, order, posted amounts as binary64 hex, time, source references and PIREP associations before presentation rounding. No change to business rounding or production calculations is introduced. Inventory reconciles one AWB and two pieces at station plus one AWB and four pieces booked. The stored third shipment remains in the identity/evidence comparison. Signed dispatch JSON returns 101.125 lb net freight and 13.375 lb tare on both engines. Retained PIREP IDs, booking timestamps, checkpoint identity, AWB numbers and fleet/commitment references are checked in addition to report totals.

## Historical scope

The SQLite regression fixtures cover fresh setup, lower component versions and missing optional columns, preservation of additional tables and unknown inline JSON, an incomplete preparation transaction, and a version higher than the running application supports. Existing ACMI and operational programme fixtures exercise historical upgrades. The PIREP, checkpoint, cargo, schedule and recovery fixtures exercise inline and compressed payloads, mixed revisions, signed dispatch evidence, expired and active booking/checkpoint data, ULD history and financial history.

The paired engine fixture compares opaque retained texts and compressed/uncompressed payloads, including trailing spaces, byte digest, Unicode and fractional UTC epoch time. It validates required relationship checks, generated identities, active-only uniqueness, error classes, strict type length/integer ranges, idempotent startup and restart after injected failure immediately following real committed DDL. The laboratory raw-SQL fixture intentionally omits SQLite transition triggers to isolate column, type, index and FK contracts. Application tests exercise the original SQLite triggers and the package rehearsal checks unchanged existing schema and data.

No full sanitized owner backup was available. The diagnostic snapshot is a controlled projection with omitted stores/fields and cannot establish production length bounds, population distributions, sequence high-water marks, historical trigger state, original private payload recoverability or complete financial balances. Review those assumptions with an authorized full snapshot during DB-05. The laboratory fixtures do not perform migration of a real installation.

## Measurement method

The SQLite baseline is the unmodified SQLite catalog from upstream `6cf2d23`, loaded with the same declared fixture rows as MariaDB and read on the same Linux host. SQLite opens a local file with its standard-library driver. MariaDB uses a local Unix socket, optional PyMySQL, connection capability checks and a dedicated InnoDB server. There are 20 reads per projection on a warm open connection. Four readers each measured 20 planning queries after a barrier. Connection timing includes setup and closure. Serialization is measured separately on a materialized result. The server passed an actual interrupted migration resume and metadata checks. File length and allocated InnoDB data/index bytes have different storage accounting. This is a synthetic development run with other test workloads on the host. It does not establish a production throughput ranking. Existing writer-acquisition and request-latency evidence remains separate in the [DB-03 risk register](db-03-risks.md).

| Measurement | SQLite | MariaDB 11.8.9 |
|---|---:|---:|
| Physical fixture footprint | 2,215,936 bytes | 6,914,048 bytes allocated |
| Initial schema creation | 4.11 s including fixture load | 36.95 s including readiness checks |
| MariaDB fixture insert, after schema | Separate timing unavailable | 0.39 s |
| Repeat or resume initialization | Existing SQLite preparation and restart measured in the package rehearsal | 1.01 s unchanged; 22.31 s after the injected interruption |
| Pilot dashboard median / p95 | 0.015 / 0.112 ms | 2.145 / 4.868 ms |
| Planning median / p95 | 0.221 / 1.993 ms | 2.245 / 17.671 ms |
| Planning with four readers median / p95 | 0.045 / 5.049 ms | 2.136 / 28.698 ms |
| Connection open and close median / p95 | 0.134 / 3.918 ms | 171.697 / 266.035 ms |

MariaDB journal measurements include 17.06 s for table creation and 14.99 s for FK application. The Planning result's median canonical JSON serialization time was 0.008 ms. See [all 15 timings and plans](lab-evidence.json).

Three additional timed `app.db()` calls per case measured an empty SQLite store, revalidation of a copied current schema, and upgrade from a disposable pre-programme fixture made by removing programme tables and their generation trigger. The medians were 546.745 ms, 32.305 ms and 190.761 ms, respectively. Module import, fixture copying, the historical schema simulation and final integrity checks ran outside the timed region. Each result reached programme schema version 2 and passed SQLite integrity checking. These timings are recorded separately from full packaged service startup.

## Local backend regression

All 296 backend test files passed across the full run and targeted retries. The full parallel invocation reported 289 passes. The seven remaining files passed on a targeted rerun, after correcting the inert booking-expiry fixture seed and the two older-schema fixture constructors, or after rerunning the timing-sensitive Live Map, Otto queue, Planning API contract and stock diagnostics checks with fewer competing tasks. The exact final head is also subject to the hosted full backend check.
