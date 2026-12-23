# DC-01 operator handoff

This change uses the existing production deploy procedure after an approved merge. There is no historical reconciliation job. Back up the shared PAC data using the established backup workflow before deployment. Stage with the same build and configuration on an approved copy or sanitized database. Capture the backup timestamp and the old and new application revisions.

## Overdue freight and historical boundary

Previously eligible origin orders still use their original customer promise and one-day grace on the regular stock tick. When present, the original `ORDER_RECEIVED` promise takes precedence over current paperwork. Invalid or missing deadlines are reported and excluded from disposition. A fallback age statistic does not act as a withdrawal deadline.

A newly eligible intermediate order needs a location-changing arrival written under DC-01, a final accepted non-demo PIREP, matching current station, PAC custody and no reservation, new manifest assignment or live claim. The new arrival records its evidence in the existing movement details, with no deployment-time timestamp heuristic or backfill. General, express and priority freight with compatible handling can qualify. Contract, special handling, external, recovery, held or otherwise ambiguous cargo remains subject to its existing rules. A protected historical consignment can enter the corrected path if it later makes a real accepted onward movement. Re-opening a bid, updating a claim or releasing the same warehouse cargo does not qualify as movement. At most 12 new intermediate dispositions may run per existing stock tick. Origin behavior keeps its existing cadence and rules.

Staff → Cargo stock shows protected historical, awaiting flight confirmation and eligible intermediate totals. The **Allow competing-carrier transfers after a verified onward arrival** switch defaults on for future qualifying movements. Turning it off pauses that path and leaves legacy origin handling controlled by the existing customer orders switch. It cannot authorize historical processing. Keep any repair decision and disposition approval separate from deployment.

Inventory still displays at most 300 AWBs, with full matching row count and total pounds. The existing overdue counter remains available to older clients. New display fields separate recorded station dwell, SLA lateness and missing deadline evidence. Observed airborne rows require fresh desktop ACARS telemetry matched to an exact booking and manifest. Local or disconnected sessions may need operator confirmation. External dispositions include locally recorded competing-carrier withdrawal and partner returns. They exclude flight-specific booking cancellations and do not imply confirmation of remote or onward delivery.

## Backup reconciliation

The focused tool reuses the DC-00 procedure of a consistent SQLite read transaction over a supplied backup and shares DC-01's runtime deadline and overdue predicates for its advisory findings. It works independently of the assessment PR.

```sh
python3 tools/cargo_integrity.py /approved/backup/logbook.db \
  --snapshot-at 2026-12-23T12:00:00Z \
  --json /private/new-cargo-integrity-report.json
```

Use the backup's actual capture time. Prefer an operator-created SQLite backup over copying a live WAL database file. The optional JSON path must be new and should stay in operator-controlled storage. Console output contains counts. The JSON contains exact flagged AWBs and station/issue codes, without account contacts, pilot identities, configurations or credentials. It distinguishes confirmed issues, operator review, active commitment protection, external coordination and historical or financial discrepancies. Completed reports, duplicate wallet references, incompatible ownership, recorded native deadlines and the historical cutoff are evidence for triage. The report cannot determine real-time aircraft liveness or independently verify partner acknowledgments, physical quantities never recorded, or a historical authorization to release a bid.

Use the report to classify each affected record. Verify current ownership against an exact bid and manifest, tracking and PIREP/effects evidence, and the partner mirror where applicable. Capture source-state and revision for any proposed correction. Exclude active, externally controlled, terminal and ambiguous cargo from local repair. The package includes no repair apply mode. A separate approved repair, if proposed, must carry precise IDs, compare-and-set predicates, bounded write transactions, audit entries, rollback and before/after reconciliation. Prior settlement discrepancies require a separate accounting decision.

## Upgrade, acceptance and rollback

1. On staging, reconcile the backup before the upgrade. Retain bid/flight/manifest identities, cargo quantities, ledger totals and current arrival/confirmation state.
2. Verify schema preparation preserves protected cargo and historic station records. DC-01 adds only lookup indexes and uses additive movement metadata and existing status values. There is no mass disposition or correction at startup.
3. Verify legacy booking, a dated bid if SOC is configured, an ACMI assignment if available, already-loaded transfer cargo, checkpoint recovery, public AWB views, staff permissions and locally mirrored interline custody. Check new eligible stock after an accepted onward arrival and compare report counts with the candidate AWBs before approving operations.
4. To pause future onward processing, disable the Cargo stock switch. For application rollback use the previous compatible release and retain the SQLite database and event history. Older versions retain new events and statuses, with fewer lifecycle labels and no onward eligibility. A downgrade reintroduces old reservation-release behavior for new cancellations. Do not restore older live data over legitimate activity. Restore in staging, reconcile, and forward-correct only through a separately approved repair.

Production deployment, an operator backup analysis, partner checks and a live simulator trial require owner acceptance. Existing historical backlog is intentionally untouched by this change.
