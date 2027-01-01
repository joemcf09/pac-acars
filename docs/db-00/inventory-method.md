# Repository-wide dependency inventory

The [CSV](dependencies.csv) is searchable by file, symbol, line, scope, domain, operation and migration category. The evidence field shows a short expression or literal. Where SQL is built across statements, the call site is indexed separately from the literal and f-string fragments. Review the call site's assignments, callers and injected context as one contract. [Module domains](module-domains.csv) identifies the manually reviewed operational groups and [domain assessment](domains.md) and [transaction register](transactions.md) supply workflow-level judgments. In the CSV, routine rows use a review category and test template. The [indirect dependency supplement](indirect-dependencies.csv) identifies additional pure planners, provider wrappers, filesystem locks and projections by reviewed symbol. A database-independent caller may produce only a context/HTTP row, and a single symbol can produce several rows.

| Area | Candidate files | Direct connection call sites |
|---|---:|---:|
| Runtime Python at repository root | 163 | 38 |
| Deployment | 12 | 11 |
| Launch scripts outside deploy | 2 | 0 |
| Runtime static/client HTTP candidates | 46 | 0 |
| Tests | 309 | 100 |
| Tools | 64 | 30 |
| Historical executable documentation probes | 7 | 5 |
| CI workflow | 1 | 0 |
| Total | 604 | 184 |

The scan reviewed 1,800 tracked paths and emitted 18,142 evidence rows. There were no Python parse errors. These are source-site counts, with embedded shell calls and tests included as separate areas. [Measured breakdown](source-measurements.json)

**Factory scope.** Five reusable web write factories open the logbook independently (`app.db`, Crew Planning, Cargo Programmes, Cargo Experience, and Group Flight's opener), plus Rotation Planner's opener. Three independent engine-neutral service seams currently still open SQLite (`database_maintenance.connect`, Finance's snapshot opener and diagnostics' readonly opener). This makes nine named recurring logbook provider entry points in the assessment definition. One-off readers and maintenance callers still count at their actual connect sites. The complete per-symbol open-site list is in the measurements JSON.

**Schema initialization scope.** Six physical catalog families were captured, covering operational logbook, usage, support, maintenance control, navigation control and navigation reference. Their primary constructors are `app.prepare_database`, `usage.init`, `problem_reports.register`, `database_maintenance.control`, `nav_store.Store.control` and `nav_import.build`. There are additional module-owned migration groups and request/worker initializers within those families. Projected diagnostics is a seventh constructor family with a profile-selected derivative schema. Historical tests create many additional disposable schemas. [Observed call order](schema-bootstrap-trace.json)

**Review boundaries.** Static matching favors recall. It indexes tracked executable/config source, plain and formatted SQL, direct calls, injected contexts, paths, transaction/row APIs, and known HTTP prefixes. Patterns are not a complete Python call graph or SQL parser. They can include comments, classify an HTTP route with no database access, miss dynamically resolved symbols, or undercount a split SQL feature. Paths to annotations or route templates that have no matching evidence are not asserted independent. Manual review followed registration, injected providers, transaction owners and filesystem boundaries across the domains in the report. Validate runtime-only hooks and deploy-specific scripts with the owner. The assessment assigns 20 named files to high-scope architectural review, not 20 proven rewrites. See the `REBUILD` roster in [inventory.py](inventory.py).

To regenerate static artifacts from the assessment base, run `python docs/db-00/inventory.py`. The optional `--synthetic-scratch <existing-workspace-directory>` adds effective SQLite catalog capture. Use the existing Python application dependencies. The capture creates and removes its own directory, blocks socket connects, child processes and SQLite opens outside it, and calls no workers or cargo/network replay. Reproducibility depends on Python/SQLite versions and the reviewed Git tree. `source-measurements.json` records the running Git HEAD, so regenerate on a worktree checked out at the assessed code or compare its revision intentionally.
