# ADM-03A · PIREP storage forensics

## Findings and decision

The owner’s December 30 production baseline reported a 264.36 MiB database, with 219.80 MiB in the `pireps` table, 176 KiB attributed to the PIREP telemetry area, and 4.14 GiB across 14 application backups. The historical FIN-03A run moved 353 PIREPs, left zero skipped, and saved 16.49 MiB of logical document bytes. These are owner-reported totals. The owner chose synthetic verification for ADM-03A. The production field distribution, 176 KiB attribution, backup contents and reclaimable physical space have not been independently measured.

FIN-03A extracts `track`, `profile`, `timeline` and `events`. At filing, saved reports also carry parsed OFP data, briefing and runway evidence, operational records, and a dispatch package. The current signature code copies the dispatch and OFP into the signed snapshot. The frozen paperwork separately captures the OFP briefing. The audit can measure exact token equality at these paths and show other large fields that the source review did not anticipate. Stored copies may diverge after a signature, amendment or data import, and the frozen packet has consumers of its own. Exact duplication in the synthetic replay identifies a candidate for production investigation.

ADM-03A uses compact JSON for new and routinely updated PIREP detail at the established write sites. The JSON encoder keeps the prior value, number, escaping and non-finite-value behavior. Retried filings also avoid rewriting the report when its stored debrief account value already equals the recomputed value. Existing historical records are not bulk rewritten. These changes require no schema or desktop protocol update.

The forensic tooling and four matched replay sizes are described in [measured evidence](verification.md). The operational surfaces and data dependencies are in [architecture](architecture.md).

## Run the Staff analysis

1. Open **Staff → Administration → Backups → Database Maintenance → PIREP Storage Analysis** as an active CEO or Site Administrator.
2. Select **Analyze PIREP storage**. Optionally enter the UTC deployment dates for FIN-03A and ULD consolidation. Enter the dates for this installation. File timestamps can identify pre- and post-deployment cohorts. FIN-03A v1 does not independently record migration provenance for each separated row.
3. Review the dated snapshot after the analysis completes. Compare object allocation, inline and compressed document sizes, per-flight distributions, and backup group totals. Expand the field breakdown for nested fields and repeated paths. Re-run explicitly for a newer capture.

The server copies the logbook with the existing ADM-02 online snapshot mechanism, then performs JSON scans on that private copy. It uses the ADM-03 job lock and authenticated session confirmation. Page loads read the last recorded report. In-progress jobs display capture or scan progress. The copy is removed when the analysis finishes. Recovery files and the existing dual authorization for full backup export and restore remain in their established workflows.

The snapshot table and page counts are measured together. Source main, WAL, SHM and journal file sizes are sampled beside the copy and carry their own timestamp. Database page allocation, logical JSON tokens and recorded compressed bytes answer different questions. Free pages can be reused by SQLite. Compaction recoverability is an estimate. The existing offline ADM-03 compaction records its physical before/after result. New FIN-03A runs through the website also record main-file length, active and reusable pages before and after the run, or at a pause.

| Measure | What it includes |
| --- | --- |
| Inline document bytes | Complete original `detail` text, including keys, separators, whitespace and malformed rows |
| Field value bytes | UTF-8 bytes of serialized JSON value tokens, including quotes and escape sequences |
| Estimated stored bytes per record | SQLite scalar lengths using `CAST AS BLOB` plus recorder payload bytes, excluding page, record-header and index overhead |
| Allocated and overflow | SQLite `dbstat` page sizes by B-tree, including overflow pages and indexes |
| Reusable space | Freelist pages multiplied by page size |
| Filesystem allocation | OS physical allocation when available, sampled separately for the main SQLite file and each sidecar |

Top-field shares use inline plus successfully decoded document bytes as the denominator. Nested parents and children can overlap. Sampled zlib values use up to the first 32 occurrences per measured path. The duplicate inventory counts exact value or document tokens of at least 1 KiB, with separate nested-path matches. It does not estimate physical recoverable space or choose items to delete. It reports malformed, oversized, non-text, ambiguous and unreadable data and indicates bounded coverage. An audit checks at most 100,000 records and has a 240-second Staff budget. Use the offline tool for a longer run.

[Synthetic workspace screenshot](screenshots/storage-analysis.png) · [Nested field breakdown](screenshots/field-breakdown.png)

## Run a private offline audit

Extract the `logbook.db` from a verified ADM-03 archive or use an authorized isolated full logbook. Keep the source and reports outside the Git checkout. The CLI uses read-only SQLite and can run with the Python standard library. A sanitized ADM-02 archive is unsuitable because its projection removes tracks, rewrites PIREP fields, and excludes the original large documents.

```bash
python tools/audit_pirep_storage.py /private/capture/logbook.db
python tools/audit_pirep_storage.py /private/capture/logbook.db \
  --format json --seconds 1200 --fin-03a-date 2026-12-01 --uld-date 2026-12-15 \
  > /private/reports/pirep-sizes.json
python tools/audit_pirep_storage.py /private/capture/logbook.db --format csv \
  > /private/reports/pirep-fields.csv
python tools/audit_pirep_storage.py /private/capture/logbook.db --format json \
  --app-backups /private/application-backups --maintenance-backups /private/maintenance \
  --deploy-backups /private/deployment-backups --compare-application-backups \
  > /private/reports/pirep-and-backup-sizes.json
```

The dates are examples. JSON includes the full aggregate report, CSV includes the field rows, and the default is a readable summary. Largest reports use snapshot row ordinals. Add `--private-ids` only for a private JSON report that must be correlated with a specific PIREP. The audit never emits document bodies or backup contents. Keep production-derived reports private because field names, distributions and optional identifiers can still carry operational information. An aggregate export is available through the offline tool. The ADM-02 export profiles retain their existing scope.

## Backup and compaction decisions

Application backups use the existing startup and manual copy format and default 14-copy coverage. Classify those copies separately from verified maintenance archives, protected pre-restore copies, compaction rollback images, and deployment or nightly archives. Off-host totals require an actual off-host inventory. The offline comparator fingerprints complete application recovery sets, including SQLite and auxiliary files, with the generated receipt time excluded. Identical database contents alone cannot establish that the settings and uploaded assets match. Near-identical sets are retained, and the comparator never removes files.

The owner’s 59.03 MiB verified maintenance ZIP is evidence for lossless archive compression of that database capture. It is not a measurement of the bytes saved by converting all 14 full application recovery directories. The existing compressed nightly, pre-upgrade and maintenance formats already cover specific recovery cases. Keep owner-controlled retention and protected copies. A format or retention change needs an inventory of complete recovery sets, an off-host restore rehearsal and owner approval.

Historical re-encoding is deferred. Current JSON remains readable across ADM-03A rollback to the FIN-03A-capable release. If downgrading further, use the existing verified [FIN-03A re-inline procedure](../fin-03/telemetry-operations.md). Compacting PIREP JSON does not schedule an outage. For a separately approved compaction, use the [ADM-03 offline workflow](../adm-03/README.md). Verify integrity, exclusive access, the exact recovery copy, and restart health on staging.

## Acceptance and Roadmap

| Decision | Recommendation |
| --- | --- |
| Technical merge readiness | Review hosted backend, Chromium, Linux, installer and portable ZIP evidence on the final draft. |
| Owner staging acceptance | Run one Staff audit and a fresh filing on isolated staging. Compare historical map and signed release output, a Staff review, cargo custody and exact Finance reconciliation. |
| Historical activation | Wait for a private production field audit and a verified backup. There is no ADM-03A historical conversion command. |
| Production compaction | Use measured reusable pages and validated recovery costs to decide whether a separate outage is justified. |
| Backup policy | Review complete recovery sets and test an off-host restore before changing coverage. |
| Future ADM-04 | Revisit separate storage only if a measured, documented requirement remains after safe in-database improvements. |

**PAC Roadmap · Administration and Infrastructure · ADM-03A**. Draft for owner review. Add read-only PIREP forensics and compatible new-write improvements. Record the synthetic replay, final hosted checks, and production audit as a prerequisite for further storage changes. GitHub denied access to the private project through both configured credentials. [PAC Roadmap](https://github.com/users/thunder175/projects/2)
