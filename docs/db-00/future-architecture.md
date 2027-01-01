# Recommended future database architecture

```mermaid
flowchart TD
  UI[Flask routes, desktop HTTP, Planning API] --> Context[Request and worker database context]
  Worker[Otto, cargo, missions and scheduler] --> Context
  Context --> Reads[Bound SQL and report snapshot services]
  Context --> Domain[Release, custody, settlement and queue repositories]
  Reads --> Provider[DB-API provider and explicit transactions]
  Domain --> Provider
  Provider --> SL[SQLite provider and dialect]
  Provider --> MY[MariaDB provider and dialect]
  SL --> S[(SQLite logbook)]
  MY --> M[(MariaDB InnoDB)]
  Init[Direct initializer and versioned migration runner] --> SL
  Init --> MY
  Theme[Reference packs, airline profile, founder setup] --> Init
  Staff[Staff migration and backup workspace] --> Control[Durable maintenance control and service fence]
  Control --> Ops[Snapshot transfer, reconciliation and engine-native recovery]
  Ops --> S
  Ops --> M
  Ops --> Files[Shared data and immutable references]
  Context --> Files
```

## Interfaces and PAC extension points

| Interface | Proposed contract | Existing integration hook |
|---|---|---|
| Backend settings and leases | Immutable backend generation and datasource identity for each request/job. Use request or explicit scope-based connection leasing, caller-owned nested repository calls, bound query execution, stable rows, rollback on failure, close/discard. Keep open distinct from bootstrap. | [`app.db`](../../app.py#L663) and injected `db` contexts. Convert direct logbook source-path calls incrementally. |
| Unit of work | Explicit read snapshot, mutation and administrative modes. Use transaction-level commit/rollback, named expected errors, operation IDs, retry at idempotent outer boundary, scoped read budgets. Provide lifecycle hooks to fence new work during admin cutover. | [Finance snapshot](../../finance_reporting.py#L117), [Planning read transaction](../../planning_snapshots.py#L137), [booking release](../../app.py#L5100), [Otto worker](../../otto_worker.py#L256). |
| Dialect | Small named SQL features such as exact-key insert, upsert, JSON array tables, deadlines/metadata and backend-specific index/query forms. Most application rules and simple SQL stay common. | SQL at owned module sites including cargo, schedules and finance. Avoid general SQL translation at runtime. |
| Transactional repositories | Shared writes for release/asset commitments, custody/ULD/load changes, idempotent filing and settlement, and queue ownership. Incorporate affected-row outcomes, lock order, idempotency keys and durable external intents. Keep report read models separate. | `commit_booking`, `require_current_booking`, `cargo_network.register_booking/record_arrival`, `cargo_revenue.settle`, `va.add_tx`, `otto_worker.claim` and ACMI/MX eligibility. |
| Schema and installation | Versioned baseline and numbered migrations per engine with a common logical schema contract. Single writer lease, expected version/checksum and statement-by-statement MariaDB DDL crash recovery. Separate reference/operational seeds and import. Shared logical version gates run before workers. | [Current prepare order](../../app.py#L555), module schema markers and [onboarding design](fresh-install.md). |
| Administrative services | Engine-specific backup/restore/diagnostics and cross-store snapshots. Persistent job/approval audit stays available through backend switch. For fresh MariaDB, choose a control journal with no SQLite bootstrap dependency. Provision required writable auxiliary tables through the configured MariaDB provider. Support job generation/fencing, metadata readers and independent read-only/backup roles. | [ADM-03 control](../../database_maintenance.py#L38), [diagnostics](../../diagnostic_backups.py), [deploy recovery](../../deploy/recovery.py). |
| Workers/config | Explicit job-scoped leases and operation leases, no database transactions during network/storage preparation, workload isolation and generation-aware restart. A proposed supervisor owns ingress maintenance and startup steps. | [`start_background_workers`](../../app.py#L10054), child supervisors, [mission timer runner](../../mission_worker.py) and the deployment units. |
| Test infrastructure | Existing SQLite suite, MariaDB unit/integration on pinned versions, same behavior fixtures, driver contract, multi-process races, recovery and equivalent fresh/legacy staging. Monitor plans, pool timeout, writer drain and report snapshot length independently. | [Test runner](../../tools/run_tests.py), [GitHub Actions](../../.github/workflows/tests.yml) and ACARS packages. |

Change path/inode checks into datasource-generation or domain-revision checks. Centralize migration execution, replace global writer assumptions and initialize via an explicit readiness gate. Pure cargo planning, geometry, simulation protocol framing and established business rules can remain in their current modules and use the same external contracts. Retire per-request schema initialization, active-database file replacement in MariaDB operation, and global context mutation used to swap a copied logbook into a worker. Confine SQLite file tooling to the SQLite runtime and import capability, existing SQLite maintenance installations and optional immutable navigation artifacts. Keep site files and provider identities independent of engine selection.

### How the mandatory administrator flow shapes the foundation

Connection abstraction needs named configs, readiness independent of production authority and a durable generation fence. Transactions need cross-process drains, observable write leases, durable idempotency and pre-/post-commit recovery. The schema runner must prepare a separate target without starting workers or reseeding historical data, and it must directly initialize an empty MariaDB for new tenants. Reporting needs common store metadata, typed canonical value contracts and consistent snapshots. These are phase dependencies even if the Staff workspace ships later. [Administrator flow](administrator-migration.md) · [Roadmap](roadmap.md)
