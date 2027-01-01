# ULD-01B.5 — consolidated integration and acceptance

[Addendum 01 closeout and latest evidence](closeout.md)

ULD-01B.2 through ULD-01B.5 are complete in [PR #281](https://github.com/joemcf09/pac-acars/pull/281). This integration originally used upstream `06582643d1cf9ec208a9e6d4c06361baf3479d1c`, ULD-01B.4 `f5596d0bb8c22370b1cf6177ec2b605c3739a305` and ULD-01B.2 `4afac8604a0ae463da346915a09e5f65572d90b2`. ULD-01B.3's restricted native-custody consolidation rule is implemented here. PR #279 remains closed and superseded. The final upstream baseline is recorded in the closeout report.

## Reconciliation

- Single shared ULD packer: incremental allocation trials, authoritative full packing fallback and early gross-weight rejection; retain all aircraft limits, actual DG declarations, dedicated equipment and position-level capacity reasons. No change to calibrated configuration.
- Preserve ULD-01B.4 catalogue handling audit, top-aligned Staff layout, route-compatible freight descending opportunities and consolidated sticky Human/Otto summary. Preserve the ULD-01B.2 electronic battery evidence checks; conflicting evidence stays restricted.
- A future partner handoff does not automatically imply external custody. Only available native PAC orders with documented repackable packaging, known security, no competing claim and a valid planned partner route may enter the existing sharing group. The common physical unload point still governs sharing. Actual external/ACMI custody, sealed packaging, unknown security/handling and verified DG remain restricted. This does not authorize a new onward service or alter transfer/settlement policy.
- Preserve the ULD-01B.2 additive fleet-history lookup index, checkpoint rollback handling and transaction-tracing tools. A Human booking or cancellation blocked at acquisition, DML or COMMIT now returns retryable 503 only after the transaction unwinds. No increased SQLite timeout, blind client replay or booking override. The existing dedicated worker and planned admission settings remain unchanged; no implicit deployment topology change.
- No changes to ordinary demand generation, warehouse capacity/admission policy, tariff or revenue policy, flight schedules, or production settings. No historical AWB rewrite or economic replay.

## Local functional evidence

On isolated Windows Python 3.13 fixtures, the ULD-01B, 01B.1, 01B.2, 01B.4 and 01B.5 files passed. The new tests include one shared native/partner packing case, ten protected-custody cases, conflicting electronics evidence, and SQLite acquisition/commit rollback with a successful subsequent transaction. All 26 incremental-versus-full aircraft/seed cases passed. A separate frozen capture compared the complete ULD-01B.2 oracle with the integrated result: the **only** difference was 435 newly present, empty per-position `capacity_reasons` lists from 01B.4. No old evidence was rewritten. The regression normalizes only that field and explicitly requires it to be empty for these fixtures. All original packing, selection, tare, DG, load, validation and estimated financial values were identical.

See #281 for the exact-head hosted backend, Chromium and packaging checks. The local Windows fixtures cover functional behavior. The matched workloads and remaining representative-host work are recorded in the closeout report.

## Performance and operational disposition

**Owner acceptance for #281.** The owner accepted the documented SQLite concurrency and writer-hold risks for merge once the required hosted checks and mergeability are confirmed. The measured performance gates remain failed. Previous ULD-01B.2 measurements showed a 2.14 s isolated dedicated-worker hold and a 13.33 s legacy shared-worker peak against the 8.56 s ceiling. [Original measurements](../uld-01b2/sqlite-contention.md)

PAC-PERF and database modernization own the shared SQLite follow-up. On an isolated production-equivalent Linux host, run matched baseline and candidate tests at ordinary and overflow inventories with concurrent Human selection, booking and cancellation, Otto planning and release, live ACARS and checkpoint writes, and scheduled stocking. Record writer acquisition and hold separately, stock checkpoints, queue recovery, request p95/p99, accepted and rejected counts, and inventory, custody and Treasury reconciliation. Run legacy and dedicated topology controls separately with the same baseline settings. Verify backlog drainage and recovery over consecutive 30-minute stock windows. The targets remain the 10% paired p95 margin and 8.56 s writer ceiling. [Follow-up issue #288](https://github.com/joemcf09/pac-acars/issues/288)

The owner retains merge, staging and production deployment. For any owner-authorized isolated restore, use the exact CI-verified artifact and pre-change database backups. The [closeout report](closeout.md#pac-roadmap-entry) includes the Roadmap entry and preserves the limits of the isolated verification.
