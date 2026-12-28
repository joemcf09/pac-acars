# PAC Roadmap entry

**PAC-OPT-01, 01A and 01B · Performance, database concurrency and recovery**

Status recommendation is **draft, NO-GO for merge**. PR #244 preserves Workstreams A–I and historical data requirements. The 01B correction removes idle writer acquisitions, shortens the warehouse and learned-aircraft-weight reads, and distinguishes SQLite commit failures from writer acquisition pressure. It adds deliberate, offline WAL staging and rollback with complete standalone recovery snapshots. The existing operational intervals and defaults continue to apply.

In the original workload, rollback-journal readers prevented due Otto transitions from committing. WAL protected settlement from those readers and completed all 20 in the candidate's two- and four-core stress runs. Staff reporting remains a separate capacity gate. In the final growth runs, every Network Dashboard request received a controlled retry or refresh response at one, two and four cores. The four-core arm served 19.6 requests per second and still produced no successful dashboard refreshes. Representative owner staging and recovery at an authorized off-host destination are still open.

[Draft PR #244](https://github.com/joemcf09/pac-acars/pull/244) · [Concurrency and capacity evidence](01b-concurrency.md) · [Owner staging and rollback](01b-staging.md) · [Historical retention](database-retention.md)

The private Roadmap denied access for both available credentials. This entry is ready to post.
