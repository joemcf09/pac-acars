# PAC Roadmap entry

**PAC-OPT-01 — System Performance, Scalability and Stabilization**

Status recommendation is **Draft for owner staging review**. Base includes #237–#243. Workstreams A–I cover SQLite, workers, cargo, backend, frontend, technical debt, constrained scaling, diagnostics, and long-term retention. The PR consolidates Otto deadline reads and Staff maintenance reads, skips duplicate map rendering, adds optional slow API timing and includes synthetic performance and recovery evidence.

Verification links are the PR, the [benchmarks](performance.md), [retention analysis and forecast](database-retention.md), and [staging acceptance](verification.md). Owner actions are to validate peak traffic and report behavior with representative data, verify coverage and recovery of the publication and private support stores, confirm hosted packaging and browser jobs, and approve any future archival or retention change separately.

The private Roadmap returned `Resource not accessible by integration (user.projectV2)` for both the checkout integration and the configured Roadmap credential. This entry is ready to post with [PR #244](https://github.com/joemcf09/pac-acars/pull/244).
