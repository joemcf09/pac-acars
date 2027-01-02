# Owner acceptance and roadmap

| Acceptance area | Recommendation | Evidence or remaining gate |
|---|---|---|
| Existing SQLite compatibility | GO | Isolated startup, historical component upgrades, preserved API behavior and release rehearsal. |
| Logical schema contract | GO | v1 covers the reviewed logbook and maps MariaDB physical metadata. Deferred writer transitions are explicitly catalogued. |
| MariaDB laboratory initialization | GO | Direct socket-only MariaDB 11.8 initialization, repeated validation and interrupted real DDL recovery. |
| SQL read portability | GO | The 15 documented projections match controlled SQLite/MariaDB fixtures within their specified contract. |
| Historical data preservation | CONDITIONAL GO | SQLite fixtures and retained payloads pass. A full sanitized production backup was unavailable; the diagnostic snapshot does not provide full schema/data coverage. |
| Financial integrity | GO | Controlled binary64 and integer-cents fixtures reconcile exactly. Owner-wide reconciliation is a DB-05 prerequisite. |
| Existing deployment compatibility | GO | Isolated deployment from actual server ZIPs, with SQLite upgrade/rollback, restart, workers and restore. |
| Technical merge readiness | CONDITIONAL GO | Confirm successful required hosted jobs on the exact final head and complete owner review. |
| Owner staging | CONDITIONAL GO | Owner authorizes a candidate deployment and verifies staging recovery against the target installation. |
| DB-03 readiness | GO | Use the transaction risk register and retain the deferred rule mappings and acceptance thresholds. |
| MariaDB production activation | NO-GO — Out of scope | DB-04 scope, subject to operational writer and administration acceptance. |
| Production database migration | NO-GO — Out of scope | DB-05 scope, subject to protected backup, authorized migration and reconciliation. |

- [ ] Review the pinned upstream baseline, component compatibility rules and existing SQLite operational toggle settings.
- [ ] Review the complete logical catalog and sign off on each explicitly deferred MariaDB trigger rule before enabling its writer.
- [ ] Confirm backend, Chromium, Linux ACARS, Windows ACARS and new MariaDB laboratory checks on the final PR head.
- [ ] Confirm artifact hashes and replay the guarded upgrade, restart, restore and rollback on an isolated staging target if approved.
- [ ] Use a sanitized, owner-authorized full backup to assess production-only historical schema and exact reconciliation when one is available.
- [ ] Review DB-03 transaction ownership and Issue #288 performance boundaries. Keep production MariaDB and production migration separate.

## Proposed PAC Roadmap entry

**DB-02 — Database Schema, Initialization and SQL Portability**

**Status** · Draft implementation for owner review, with SQLite remaining authoritative.

**Scope** · Pin exact upstream baseline, establish versioned logical schema v1 and engine-specific physical definitions, retain historical SQLite upgrades, bootstrap an empty private MariaDB 11.8 lab directly, and compare 15 representative read projections and exact financial fixture totals.

**Acceptance** · Verify SQLite package startup, upgrade, separate workers, restart, isolated recovery and guarded rollback. Confirm all checks on the candidate head and review the absence of an owner full-snapshot test. MariaDB remains a laboratory tool.

**Next** · DB-03 modernizes transaction ownership and concurrency with the updated risk register. DB-04 binds operational MariaDB writers and administration. DB-05 designs production data migration, reconciliation, and rollback.
