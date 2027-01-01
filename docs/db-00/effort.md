# Implementation effort and risk

## Estimate

The roadmap totals **30–50 engineer-weeks** for the hybrid dual-engine implementation. This is cumulative work, not elapsed time or a production approval. Prerequisites include at least one engineer familiar with PAC flight/cargo settlement and an owner/DBA to confirm representative data and recovery policies. Teams can parallelize schema/report discovery, driver harness, and authorization/recovery design before joined transaction acceptance. Calendar time depends heavily on availability of a private backup, version choices, an independently branded seed specification, cross-process test results and owner staging windows.

A MariaDB-only CPX runtime saves an estimated **4–8 initial engineer-weeks** if runtime SQLite parity beyond the importer is out of scope. The existing-install importer, source and target reconciliation, native administrative workflows, and adaptation to MariaDB concurrency remain. A fork that carries unrelated upstream changes will have rebase and repeated validation costs. Once dual-engine support ships, budget roughly **15–30% additional database-facing change and CI effort**, compared with one backend, until dialect/fixture practices stabilize. These are planning estimates, not measured productivity. Treat a full ORM rewrite as a distinctly larger scope and estimate only after sampling several paths. No optional theming-engine implementation effort is included.

## Highest uncertainty

| Risk | Likelihood / impact before mitigation | Evidence or decision that reduces it |
|---|---|---|
| Concurrent double ownership or lost effect | High / critical | Explicit lock contract for each [risk entry](transactions.md), deterministic multi-process tests against both engines, no bypass writer. |
| Collision or unexplained drift in legacy data | Unknown / critical | Full representative approved backup and variant catalogue, read-only per-field and relationship profiling, mapping exceptions signed by owner. |
| Exact financial parity under REAL/Decimal | High / critical | Trace wallet/treasury/PIREP/cargo rounding conventions end-to-end, produce entry and aggregate reconciliation. Treat any unexplained difference as a blocker. |
| Active clients cannot retry or safe buffer is incomplete | Unknown / critical | Inventory deployed versions/providers, prove only acknowledged events are replayable, wait for unsupported workflows to clear before cutover. |
| Unexpected final scan outage or target restore/PITR time | Unknown / high | Track row bytes and changed fraction per snapshot, read and write throughput, rollback landings, file catch-up, backup speed and health acceptance. Use measured cutover windows. |
| Restart creates writes before rollback boundary | High / critical | Fenced readiness and restart tests including startup backpay, repair, timers and administrative controls. Record production authority before opening any live writer. |
| Brand and founding administrator scope underestimated | High / high | Independent fixture for non-PAC identity and repeatable secure founder setup. Review seed and asset/licensing, domain/URL/callsign and external profiles with operator. |
| Dual-backend report latency or Linux/Windows packaging | Medium / high | Select bounded real data queries and latency budgets on both DBs, verify pinned driver/wheels/native builds and package unchanged desktop protocol. |

## Verification evidence

The assessment used a source inventory and guarded SQLite schema capture on the upstream revision. The standard backend suite passed all 283 test files in the isolated worktree, with its alternate ACARS loopback address excluded from the Cloud HTTP proxy. An isolated two-connection SQLite WAL probe verified concurrent reads with one writer reservation, a stable baseline backup, a later snapshot with correct inserts, updates and deletes, and exact BLOB round trips. This establishes source mechanics on a small fixture. No full cargo-network or economic replay was run. No MariaDB engine, live migration, production measurement or owner staging change is represented in this evidence.
