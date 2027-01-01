# Operational data, transaction and performance verification

## Logical preservation

A single generated PAC data directory was prepared by the upstream release and used for the isolated before/candidate/rollback comparison. It contains signed-in Staff/pilot identity, historical PIREPs and wallet entries, an active human booking, an active Otto release, timed SOC rows, cargo inventory with linked movements and an Interline handoff, ACMI and fleet commitments, support evidence and Planning API settings. The fresh/legacy upgrades and operational tests add coverage for layouts and states not present in the end-to-end fixture.

The verifier opens each SQLite source read-only in a transaction. It compares exact ordered schema definitions and physical SQLite objects as logical metadata, then per-table row counts and a stable multiset digest preserving values, including raw BLOB bytes and `sqlite_sequence` IDs. It includes the logbook, usage, support and settings. This catches changed or missing rows, duplicates, sequence changes and any new orphan over the same data. It also runs integrity and FK checks. The archive fixture contained 196 physical catalog tables, 278 indexes, 126 triggers and 3 views in the logbook. Its 4,757 rows included 70 pilots, 38 airframes, 519 PIREPs, one separated recorder payload and one active ACARS checkpoint. Exact wallet and company ledger sums were 139,069.85 and −1,478.00 synthetic dollars. The 676 AWBs retained the same 161 at station, 2 booked and 513 delivered states, together with 1,192 unchanged movement records. The logbook and both auxiliary stores passed integrity and FK checks before, after and after rollback. Actual restart behaviors are tested separately from a no-background comparison. [Fixture and analyzer](verify.py) · [Deployment rehearsal](rehearse.py) · [Release evidence](release.md)

No owner operational data was available. Table-level equality establishes exact preservation of rows that are populated in the fixture. Empty categories and other real variants depend on the targeted regression and owner staging checklist. One early synthetic-generation attempt omitted the recorder version marker, which sent generated contemporary tracks through legacy v1 repair. The upstream control hit SQLite contention on that shape. The verified seed marks the generated tracks with their current version. Existing legacy migration/repair tests remain intact, and the upstream repair concern is outside DB-01.

## Transaction and concurrency coverage

The standard backend run passed **286 of 286 test files**. The new provider tests exercise native row and cursor behavior, positional/named parameters, default transaction settings, commit and rollback, close semantics, cross-thread enforcement, read-only errors, WAL observation, relative data path startup, inode replacement and cleanup on preparation error. Existing workflow tests exercise the live route and caller transactions without changing SQL, SQLite locking or retry behavior.

| Required workflow | Existing regression evidence on the candidate |
|---|---|
| Competing human reservations and availability | [Human booking concurrency](../../tests/test_booking_concurrency.py), [reservation](../../tests/test_booking_reserve.py), [writer failure and separate process lock](../../tests/test_pac_opt_01b.py) |
| Human vs Otto and worker claims | [Otto queue](../../tests/test_otto_queue.py), [failed commit and retry](../../tests/test_pac_opt_01b.py), [worker health](../../tests/test_background_worker_health.py) |
| Cargo reserve, AWB custody, manifest loading and release | [Cargo integrity](../../tests/test_cargo_integrity.py), [scheduled departure commit](../../tests/test_departure_cargo_commit.py), [cargo reconciliation](../../tests/test_cargo_bulk_reconciliation.py), [ULD lifecycle](../../tests/test_uld_lifecycle.py) |
| Finance, wallet and duplicate PIREP prevention | [Acceptance and settlement replay](../../tests/test_pirep_retry.py), [commercial cargo effects](../../tests/test_cargo_revenue_settlement.py), [Finance reads](../../tests/test_finance_reporting.py), [wallet concurrency](../../tests/test_booking_concurrency.py) |
| Aircraft grounding and committed capacity | [Maintenance programme](../../tests/test_maintenance_program.py), [ACMI aircraft](../../tests/test_acmi_aircraft.py), [ACMI operations](../../tests/test_acmi_operations.py) |
| Interline and scheduled operations | [Interline intake and network](../../tests/test_interline_network.py), [Otto Interline](../../tests/test_otto_interline.py), [SOC dated operations](../../tests/test_soc_operations.py) |
| OPS-01 automatic booking expiration | [Expiry versus tracking, retained releases and worker claims](../../tests/test_booking_expiration.py) |
| Historical layouts and startup | [ACMI legacy schema](../../tests/test_acmi_schema.py), [programme legacy migration](../../tests/test_programme_legacy_migration.py), [startup recovery](../../tests/test_startup_recovery.py), [ACARS checkpoints](../../tests/test_acars_checkpoints.py), [PIREP telemetry](../../tests/test_pirep_telemetry.py) |

DB-00's transaction-dependent MariaDB work is deferred. There were no new SQLite contention errors in the passed backend suite. The dedicated no-conversion contention probe acquired one writer reservation, observed `SQLITE_BUSY` for a 25 ms competing write and then successfully retried after release. The short timeout is a probe setting only. Dashboard anonymous requests continued to return 401, and the signed-in pilot could not select a different pilot by adding a query parameter. Bound values are passed unchanged.

## Paired timings

Use the same Python 3.12.14 and SQLite 3.53.1 binaries, fixture copies, staging isolation and app test client for both revisions. Take three pre/post pairs with order varied. Table values are the median of the three per-run medians and of the three p95s, in milliseconds. Startup is a separate process import and `/up` measurement. These short samples share a Cloud host with other verification work, so differences across runs include scheduling noise. The production pack test uses real HTTP and measures the actual gate independently.

| Probe | Samples per revision per run | Baseline median / p95 ms | Candidate median / p95 ms |
|---|---:|---:|---:|
| Open and close | 800 | 0.042 / 0.086 | 0.031 / 0.080 |
| Bound pilot query including open/close | 400 | 1.902 / 2.849 | 2.052 / 3.294 |
| Writer acquire, update and rollback | 180 | 1.961 / 2.412 | 2.058 / 3.291 |
| Pilot dashboard | 20 | 17.083 / 37.514 | 20.405 / 27.917 |
| Staff Operations Health | 15 | 14.765 / 17.716 | 16.136 / 17.903 |
| Idle booking-expiration worker tick | 30 | 2.042 / 2.602 | 2.114 / 2.497 |

Startup import plus `/up` median was 577 ms before and 772 ms after under overlapping synthetic work. Individual runs ranged from 416–1,043 ms before and 551–794 ms after. Actual packaged launch times and restart were under the existing 30-second health gate. Both variants kept one existing process-level SQLite descriptor before and after repeated openings in each run. Neither added a descriptor to that baseline. Competing writer wait ranged 25.438–25.605 ms before and 25.451–25.668 ms after. The measured dashboard payload and private cache header were identical on every matched copy.

Under a separate interleaved, same-process dashboard check against the legacy opener, the 80 sampled pairs had a median paired difference of −0.394 ms. Both paths returned the same response. The higher dashboard median in the multi-process samples did not recur with the opener isolated. No material regression was identified within this fixture and workload. [Measured evidence](evidence.json)
