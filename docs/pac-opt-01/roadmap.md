# PAC Roadmap entry

**PAC-OPT-01, 01A, 01B and 01C · Performance, database concurrency and recovery**

Status recommendation is **draft, NO-GO for merge pending owner release acceptance**. Draft PR #244 preserves Workstreams A–I and historical data requirements. The 01C correction restores usable Network Dashboard snapshots under synthetic growth load, preserves authorized metrics and reports freshness. Native ACARS start recovers safely from SQLite contention and a repeat keeps the same durable release and checkpoint. SQLite remains in use and WAL is an optional owner-authorized staging trial.

On the release runtime, both two- and four-core stress runs settled every due Otto flight with each completion audit, cargo arrival and maintenance movement present exactly once. Reporting and human booking still experience controlled saturation at stress scale. The one-core constraint run recovered all 20 due flights after traffic drained. The two-core 90-day growth run produced 93 fresh results, 21 timestamped fallback results and five retry responses, then produced a fresh snapshot after drain. Both human filings and all ten due Otto flights completed. Both journal modes passed synthetic same-host disaster recovery, and the rollback rehearsal preserved historical hashes.

Representative owner staging, actual website responsiveness, recovery from the approved off-host destination and owner sign-off are open. Start with the existing staging journal mode and size the representative normal and growth exercises as described in the release addendum.

[Draft PR #244](https://github.com/joemcf09/pac-acars/pull/244) · [Reporting and release evidence](01c-responsiveness.md) · [Owner staging and recovery](01c-staging.md) · [Historical retention](database-retention.md)

GitHub returned no private Roadmap to either available credential. This entry is ready to post.
