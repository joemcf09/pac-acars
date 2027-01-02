# Acceptance status and PAC Roadmap proposal

## Evidence available

- Local SQLite regression checks covered initialization and reopen, disabled and shadow behavior, prospective boundaries, restarts, an interrupted transaction, eight simultaneous settlement writers, an audited exact reversal, service overlap, verified usage and constrained managed decisions.
- The Staff Finance Chromium workflow created cost centers and a distinct commitment, applied a reviewed preset, previewed projected cost and entered shadow mode with zero posted expenditure. The browser suite includes this fixture and verifies the same workspace at a narrow viewport with dark theme.
- The three authorized archives were analyzed as sanitized diagnostic projections, and the source files stay outside Git. The projections omit several forms of physical workload and contractual configuration evidence.
- [Twenty-one synthetic replays](replays.json) cover ten matched scenarios over 30 and 90 days, including a 365-day downturn. They run the FIN-04 settlement code with matched synthetic flight, lease and insurance inputs. The annual downturn replay includes two implemented Director adjustments and one proposal requiring review. They record adverse low-utilization outcomes and zero cent discrepancies. The technical-stop case is a settlement cost sensitivity. Cargo behavior, live operational contention and a full-scale management simulation need additional checks.
- The [matched Finance sample](performance.json) used 5,000 synthetic Human flights, matched fleet and cash history, and 24 samples per reader per case. Ledger showed +54.7% p95 in the reader-only run, and Overview showed +50.5% with a concurrent writer. Concurrent writer failures were zero. The [upstream-versus-upstream control](performance-control.json) saw changes from −68.3% to +91.0% on identical code. This shared execution environment does not establish an isolated p95 result. The recorded thresholds are unmet. The replay output also includes a bounded settlement microbenchmark over 400 centers. Its in-memory timings exclude production storage, HTTP latency, mixed operational traffic and cross-process writer contention. It cannot establish the +10% p95 acceptance gate.

## Recommendations

| Gate | Recommendation |
|---|---|
| Technical merge | Keep the PR in draft while regression results and remaining functionality are reviewed |
| Database migration | Staging candidate on isolated SQLite. Verify a populated owner staging copy and recovery. The DB-02 v1 MariaDB laboratory baseline is frozen and does not validate FIN-04 writes |
| Financial integrity | Synthetic posting and reversal reconciliation passes. Require a representative owner-staging treasury bridge and configured overlap review |
| Performance | Pending the matched +10% p95 gate on concurrent operations and finance traffic |
| Owner staging | Pending owner review of actual service boundaries, cost center settings, assumptions and coverage |
| Production deployment | Pending technical, migration, financial and operator gates |
| Expense posting activation | Keep disabled until prospective obligations, ceilings and resumption exposure receive owner signoff |
| Managed activation | Keep advisory or manual in staging until representative workload, budgets, exception paths and competing changes are independently exercised |

## Remaining implementation work

- Expand monthly comparisons and audited bulk operations beyond atomic preset application. Validate finance category budgets and scoped approval walkthroughs in representative staging.
- Add complete workload inputs for ramp servicing intervals, warehouse throughput, AWB administration, ULD workload and sustained demand. Validate advisory GSE quantity assumptions and build full temporary workforce and surge service models.
- Extend the Operations Director with richer decision history filters and paging. Validate the station-scope approvals and audited retry against representative staffing exceptions.
- Establish a cost-center-specific migration for any future replacement of legacy hub charges. The current rollout supports additive coexistence.
- The initial draft passed the Linux and Windows ACARS package checks and the frozen MariaDB DB-02 lab. The current isolated server package test covers startup, SQLite backup and exact posting recovery. The guarded downgrade test preserves existing ledger evidence. The isolated rehearsal using actual upstream and candidate server archives passed upgrade, pre-activation rollback and redeploy. After a synthetic posting, the packaged downgrade guard blocked the old target and preserved the recognized expense. Full Chromium and backend checks and the mixed-workload performance gate remain separate.

## PAC Roadmap proposed update

**FIN-04 — Enterprise operating economics and virtual ground operations.** Draft implementation against current upstream main. Prospective cost centers, shadow previews, phased owner activation, bounded expense posting, distinct-service guardrails, staff visibility, station-scoped reads, and a deterministic specialist workforce Director are available for technical review. Sanitized project diagnostics and synthetic settlement evidence are available. Remaining inputs and acceptance gates are tracked above. Production and Managed activation remain pending.

The authenticated integration returned `Resource not accessible by integration` for the private PAC Roadmap. This is a proposed update. [PAC Roadmap](https://github.com/users/thunder175/projects/2)
