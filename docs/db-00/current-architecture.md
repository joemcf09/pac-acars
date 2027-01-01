# Current database architecture

```mermaid
flowchart LR
  Clients[Web, ACARS desktop, Planning API consumers] --> Web[Flask / Waitress]
  Discord[Discord bot] -->|HTTP| Web
  Web --> AppDB[app.db and injected connections]
  Web --> Bypass[Direct file and read-only connections]
  AppDB --> Logbook[(logbook.db)]
  Bypass --> Logbook
  Stock[Cargo supervisor or in-process stock] --> Logbook
  Otto[Otto progression and optional queue child] --> Logbook
  Mission[Mission timer or CLI] -->|SQLite backup and conditional publish| Logbook
  Web --> Support[(problem_reports.sqlite3)]
  Web --> Usage[(usage.db)]
  Web --> Nav[(Navigation catalogue and immutable references)]
  Maintenance[Staff, deploy and recovery] --> Logbook
  Maintenance --> Control[(Maintenance control.sqlite)]
  Maintenance --> Artifacts[Verified backups and projected diagnostics]
  Web --> Files[Settings, profile and fleet overrides, uploads, recorder files]
  Web -->|HTTP and provider polling| External[Bridge, Hoppie, SimBrief and others]
```

## Storage and connection ownership

| Store | Source and lifecycle |
|---|---|
| Operational logbook | [`app.py`](../../app.py#L126) resolves `PAC_DATA_DIR` or bundled `data` and fixes the basename `logbook.db`. [`db()`](../../app.py#L663) opens a fresh SQLite connection with named and positional row access, checks device/inode after opening, and uses a process-local path/inode cache. [`prepare_database`](../../app.py#L555) acquires the writer reservation before DDL and commits before readiness. Multiple processes can prepare the same file in sequence. |
| Other logbook writers | Nested factories in [Crew Planning](../../crew_planning.py#L6), [Cargo Programmes](../../cargo_programs.py#L385) and [Cargo Experience](../../cargo_experience.py#L64), plus [Rotation Planner](../../rotation_planner.py#L151) and [Group Flight](../../group_flight.py#L35), open by path with independent timeouts. The mission worker, tools and deploy scripts bypass the common provider. |
| Read-side isolation | [Finance](../../finance_reporting.py#L117) pins a read transaction, checks schema and inode, uses a progress deadline and closes. [Planning](../../planning_snapshots.py#L137) pairs a bounded read transaction with pre/post stamps for relevant files. [Network Dashboard](../../network_dashboard.py#L350) uses separate short-wait read/probe connections. [Pilot Dashboard](../../pilot_dashboard.py#L68), [Operations Health](../../operations_health.py#L46) and [VA metrics](../../va.py#L4895) open their own readers. |
| Auxiliary stores | [Usage](../../usage.py#L36) holds usage/error aggregates and per-day visitor keys, with separate retention and a process-local rate limiter. [Problem Reports](../../problem_reports.py#L28) stores private support records and screenshot BLOBs separately. [Database Maintenance](../../database_maintenance.py#L31) keeps job and audit state in a separate control DB, including during logbook exclusion. |
| Navigation | [Catalogue](../../nav_store.py#L59) holds a revision and audit for staged/active reference artifacts. [Builder](../../nav_import.py#L416) creates versioned R-tree SQLite reference files. The [reader](../../nav_reference.py#L73) opens them immutable read-only. Airspace policy revisions live in the operational DB. Geometry and airports also use shipped files. |
| Temporary and analytical | [Mission snapshot](../../mission_worker.py#L59), [Cargo Integrity memory snapshot](../../cargo_integrity_api.py#L167), [diagnostic raw and projected databases](../../diagnostic_backups.py#L128), recovery copies, and Finance/benchmark fixtures. Their schemas and retention differ from a restorable logbook. |

`with con` commits or rolls back Python's SQLite transaction and leaves the handle open. `with closing(db()) as con, con` makes ownership explicit. PAC uses both idioms and also passes a caller-owned connection into helpers so filing, stock, ledger or booking changes can share one commit. Examples are [`commit_booking`](../../app.py#L5100), [`file_pirep`](../../app.py#L7998) and [`cargo_revenue.settle`](../../cargo_revenue.py#L547). Some paths rely on default connection timeout and implicit DML transactions. Others set a bounded busy timeout or translate busy exceptions into a retry, pause or degraded view. Connections and in-memory caches are process-local. Waitress uses 12 threads, and Flask standalone mode is threaded. Changes must preserve cursor iteration, mapping and positional rows, transaction ownership, last inserted ID and affected-row meaning.

Fresh SQLite in the assessment used rollback journal, foreign keys off and a 5-second default wait. The app factory sets no general journal-mode or foreign-key policy. Existing installations can use persistent WAL. Deployment recovery, portable app backup and compaction explicitly inspect or preserve journal mode. Compaction switches to rollback journal before exclusive access and restores the prior mode. A full file move or copy while SQLite is open is different from a consistent SQLite backup. SQLite normally checkpoints WAL automatically at its configured threshold. The audit found no central application checkpoint scheduler. Benchmark code explicitly truncates test WAL. Open report snapshots can delay checkpoint progress. [Compaction code](../../database_compaction.py#L54) · [SQLite WAL behavior](https://sqlite.org/wal.html)

Useful seams are `app.db`, the injected `db` or `context['db']` callable, existing caller-owned domain functions, the report snapshot helpers and the maintenance control/store separation. Path/stat cache stamps, ad hoc factories, global context dictionaries, SQLite exception and row coupling, and SQLite DDL inside request/workers limit these seams. Track separate health for connectivity, migration version, running backend/config generation and worker readiness. The existing endpoint and startup path do not establish all four.

## Workers and recurring access

| Process | Current DB, cadence and recovery | Future adaptation |
|---|---|---|
| Timetable, dated bookings, campaigns and in-process cargo | [`timetable_watcher`](../../schedules.py#L1151) schedules tasks independently, begins immediately, and uses a 300-second normal interval and retries after 60 seconds. [Extension](../../schedules.py#L1126) plans outside the writer, rechecks an epoch and publishes in bounded batches. Booking and cargo work can affect the same aircraft and AWBs as web requests. Campaign settlement records wrapups. | Give each task its own short connection lease and durable fencing token where it can publish. Preserve catch-up and reject stale plans. |
| Dedicated cargo | [`cargo_worker.serve`](../../cargo_worker.py#L53) polls every 15 seconds, publishes a health file and uses a local supervisor. [`stock_cargo_orders`](../../app.py#L8949) reads a plan, compares file identity and SQLite data version, then applies bounded writer work. Settings select dedicated/in-process and planned/admission behavior. | Replace file and data-version decisions with explicit stock generation/relevant input revisions. Reclaim abandoned leases and commit each stock batch with its provenance. |
| Otto progression | [`otto_watcher`](../../schedules.py#L1197) runs every 15 seconds and calls [`otto.advance`](../../otto.py#L932). Due flights/rotations are rechecked, advanced and settled in bounded transitions. A failed operation can remain inspectable for retry or review. | Lock parent operation and effect identity, share asset lock ordering with human release, and retry whole idempotent transitions. |
| Queued Otto | [`otto_queue`](../../otto_queue.py#L15) polls every 0.5 seconds. [`otto_worker`](../../otto_worker.py#L107) has stale recovery/reclaim, connection ownership per runner, query/commit budgets, captured readbacks and a later authoritative transaction. The example uses one planner and one committer. Supervisor restarts the child. | Use a fenced claim lease, bounded candidate query with row locks, body revision checks and the same asset/cargo release protocol as web requests. Count each process pool separately. |
| Missions | [`mission_worker`](../../mission_worker.py#L17) is a Linux one-shot worker, timer frequency is host-configured. Local file lock excludes overlap, 45-second alarm bounds the run, private backup produces a writable planning sandbox, and a live writer compares six input sets before applying board deltas. A stale result retries next run. | Read a consistent projection plus a revision vector, plan outside the live connection, publish under a generation and domain-version check. A private scratch database can remain a tooling artifact if inputs/outputs are explicit. |
| Communications | [Hoppie claim, persist and drain](../../app.py#L4653), 45–75 second station polling with an initial stagger, live/filing events, and [SimBrief watcher](../../app.py#L6923) at 45 seconds. Interline watcher interval is 300 seconds. The fuel watcher checks every 60 seconds with a 24-hour fetch interval. Provider I/O and local ack states have separate failure modes. | Keep provider calls outside retried DB transactions. Add durable ownership and cutover pause acknowledgements, reconcile in-flight acknowledgements, and carry external request IDs through replay. |
| Other recurring writers | Page/bootstrap side effects include payroll, hotel and insurance checks, engagement and monthly reports. [Discord](../../discord_bot.py#L780) polls bot endpoints and can indirectly cause writes. Startup runs backup, legacy booking import, PIREP repair/backpay and flight-state recovery. Deploy and recovery run outside Flask. | Include authenticated traffic, startup work, scripts and timers in the same writer registry and fence. Preserve idempotency and peer-service ordering. |

Environment and settings inventory begins with `PAC_DATA_DIR`, `PAC_PUBLIC`, `PAC_STAGING`, `PAC_HOST`, `PAC_PORT`, `PAC_CARGO_WORKER`, `PAC_CARGO_ADMISSION`, `PAC_OTTO_EXECUTION`, `PAC_OTTO_QUEUE_LIMIT`, `PAC_OTTO_PLANNERS`, `PAC_OTTO_COMMITTERS`, `PAC_APP_BACKUP_KEEP` and deployment backup/staging variables. Settings files also select fuel, cargo, operations, communications and external providers. MariaDB connection settings are future configuration. See [deploy units](../../deploy) and [deployment assessment](operations.md).
