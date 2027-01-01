# PAC-PERF-01A

## Planned stock

The dedicated worker projects stocking work against a read snapshot. It checks the rows and derived values that inform each ordinary origin, plus the shared supply, receipt and downstream queue inputs used by strategic exports. Physical occupancy follows the existing reservation, in-flight, settling and retained-onboard rules. A relevant dependency change causes the affected origin or coupled group to replan. Unaffected work can commit in the same pass.

The SQLite data version is a fast path for reusing a verified projection. Changed versions trigger comparison of relevant results. Ordinary checks cover current market-ledger rows, eligible cargo, scoped airport overrides and origin occupancy. The strategic group includes all sources and possible transfer and queue stations used by the existing planner. It checks ordinary credits, regional receipts, committed and carry-over freight, and the retention rates of shippers consulted by that plan. Schedule, airspace, fleet, learned dry weight and applicable generation settings remain inputs. Schedule and fleet changes may affect more than one origin.

A short read snapshot normally performs the dependency comparison ahead of writer acquisition. When another transaction commits between that comparison and acquisition, the writer rechecks the affected projections itself. The existing warehouse, whole-AWB, market allowance, custody and tariff logic applies within the authoritative transaction.

Ordinary batches have target limits of 160 tenders and 100 markets. A single origin stays together to preserve its opening pressure and market order. Strategic freight and ordinary work sharing its resources commit together to preserve proportional admission and existing floor and additional rules. The existing 7.5-second writer budget bounds each transaction. The dedicated worker reports planning, admission, batch completion, retry and final checkpoint. The result includes maximum writer hold, total writer time, acquisition wait, commit time and counts for scoped replans and reused input.

Each batch commits its stock intake, allowance consumption, permanent AWB numbering and durable progress together. On interruption, the next worker resumes the pending generation window within the same UTC day and skips completed origins. The final checkpoint records the full window result and clears its batch markers. A new UTC day uses that day's ledger and retains previous receipts and custody. The journal has a supporting migration in the normal app startup path.

For a rollback to a build that predates this journal, stop the staging service and inspect the restored logbook. An in-progress row requires the corrected worker to finish its window before switching builds. Keep the existing queue seal and drain procedure when the rollback also crosses the Addendum 11 boundary.

```sql
SELECT cycle, COUNT(*) AS committed_batches
FROM cargo_stock_batches
GROUP BY cycle
ORDER BY cycle;
```

[Planned stock and allocation](deterministic-admission.md) · [Queue and rollback](otto-execution.md)

## Live positions and operations

The Human live map selects currently reporting sessions first, then uses one indexed batch for their current bookings and permitted names. Otto live and ground-turn queries use partial indexes matching their active-state predicates and display ordering. The ACARS submission and checkpoint cadence, position expiry, visibility, geometry and historical payloads retain their existing behavior.

The validation configuration uses one Otto planner and one authoritative worker with the existing aircraft limit. The validation harness uses a disposable soft-warehouse restore, disabled departure-backed generation and distinct fixed-clock conflict and real-cadence runs. The retained 100,000-active/50,000-terminal fixture pins the compare. Owner staging, package deployment and production activation have their own acceptance gates.

Relevant regression tests run with the established backend test runner.

```sh
python tools/run_tests.py --no-ui planned_admission daily_cargo live_map stock_performance_equivalence otto_queue accounts
```
