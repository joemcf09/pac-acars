# Database dependency inventory

The [machine inventory](dependencies.csv) classifies 19,344 source locations at upstream `6cf2d23`. It includes source line, owner symbol, store, engine specificity, implementation risk and phase. It covers Python, deployment scripts, test harnesses and HTTP consumers traced by the existing DB-00 scanner, plus explicit SQLite imports, provider uses and attachment syntax. Direct top-level Python sites total 38 opens and 55 import statements. Syntax-based matches are leads for review. Indirect joins, dynamically constructed identifiers, Python-side filters and file effects still need owner review. [Counts and parser results](inventory-evidence.json)

| Store | Ownership and modernization |
|---|---|
| Primary logbook | `app.prepare_database` owns order and transaction boundaries. Feature modules own schema, historical upgrades, lazy data and transaction logic. Read access is addressed in DB-02 and DB-04. Writer boundaries are DB-03. |
| Temporary operational data copies | The mission worker schedules an isolated planning copy. Cargo Integrity and reporting also create scoped read snapshots and database projections. Keep them scoped until the database-specific replacement has an equivalent visibility and publish contract. |
| Navigation and reference | `navigation/catalogue.db`, immutable versioned R-tree reference DBs and JSON geography/fleet data remain separate. No assumption of MariaDB migration. |
| Usage and private support | `usage.db` and `problem_reports.sqlite3` keep their stores, retention and backups. Resolve independently in DB-04 based on the required deployment profile. |
| Administration and recovery | Maintenance control SQLite, diagnostics, staging refresh, backup manifests, JSON settings/profiles and recorder or media files retain their contracts. DB-04 needs native operational MariaDB backup/restore/inspection. DB-05 must explicitly reconcile associated files and legacy metadata. |

The capture found 202 normally initialized logbook tables and 216 after exercising known lazy table declarations. It inventories 294 indexes, 127 triggers, 3 views, 56 FK groups and an existing generated column in the expanded SQLite logbook. SQLite `sqlite_sequence` is internal and excluded from table counts. The nav catalogue, nav reference, usage, support and maintenance control databases have separate catalogs. The source scan found SQLite temporary tables in migrations and diagnostics. The tracked runtime scan found no operational connection that attaches another database. DDL and dynamic trigger sites are separately catalogued. [SQLite catalog](sqlite-v1.json) · [DDL sources](sqlite-ddl-sites.json) · [Executed preparation](sqlite-bootstrap-trace.json)

## Since DB-01

| Merged work | Database impact reviewed |
|---|---|
| [#281 ULD-01B.5](https://github.com/joemcf09/pac-acars/pull/281) | Retained manifests, custody, load and warehouse queries, stock admission, control and queue timing. Covered by the new baseline and DB-03 risk register. |
| [#286 PIREP document compression](https://github.com/joemcf09/pac-acars/pull/286) | Adds PIREP document/control/migration/skip tables, component uniqueness, cascade/delete cleanup and versioned compressed BLOBs. |
| [#287 Otto turnaround](https://github.com/joemcf09/pac-acars/pull/287) | Adds turnaround policy and per-flight records. Retains absolute ready times, asset/flight identities and existing claims. |
| [#289 Fleet artwork](https://github.com/joemcf09/pac-acars/pull/289) | Adds artwork registry/audit and extends staging/deployment/recovery receipts for associated files, digests and aliases. |
| [#291 Live map wrapping](https://github.com/joemcf09/pac-acars/pull/291) | Rendering change. No new primary-store schema or connection. |
| [#292 ULD-01C](https://github.com/joemcf09/pac-acars/pull/292) | Adds retained compatibility evidence within manifests and changes packing-related computation, but DB-02 adopts the merged code as-is. Uses recorded performance evidence only. |

DB-02 adds a readiness use of the DB-01 read-only provider, removing one independent operational-health open. The only reused pilot dashboard SQL is its exact existing count predicate. No MariaDB driver is imported on the production application path. To regenerate the inventory, use `python docs/db-02/refresh_inventory.py <baseline-worktree> <new-scratch-directory>` from the candidate worktree. The source inventory describes the pinned baseline. The evidence JSON separately inventories candidate dependencies.
