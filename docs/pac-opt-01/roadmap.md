# PAC Roadmap entry

**PAC-OPT-01 and PAC-OPT-01A · System performance, scalability, stabilization and recovery**

Status recommendation is **Draft, NO-GO for merge**. PR #244 retains Workstreams A–I, historical retention requirements and business rules. The correction reduces inventory SQL reads at 100,000 AWBs from 11,769 to five, improves retained-history reporting queries and separates Otto progression from stock scheduling. The 20-flight settlement and recovery regression passed. The complete private backup and restore rehearsal recovered historical, commercial and active commitments, Investor Relations publications, private support and uploaded assets.

The single-CPU comparison improved growth throughput from 8.06 to 10.48 requests per second with no HTTP errors. At stress, the short replay returned 79 controlled dashboard retries out of 551 requests, and sustained overload still delayed eligible Otto work. Close the capacity finding with representative peak measurements, including successful cold reporting and timely settlement. Complete the owner-approved off-host restore drill and staging acceptance. Historical retention and archive architecture remain owner decisions. [PR #244](https://github.com/joemcf09/pac-acars/pull/244), [Corrective evidence](01a-remediation.md), [Recovery and staging procedure](01a-recovery-and-staging.md), [Retention inventory and forecast](database-retention.md)

The private Roadmap returned `Resource not accessible by integration (user.projectV2)` for both available credentials. This entry is ready to post.
