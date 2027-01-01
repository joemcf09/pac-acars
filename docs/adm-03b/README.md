# ADM-03B — PIREP document storage

PAC can store large signed dispatch snapshots and operational flight plans as versioned, losslessly compressed records in the existing logbook. Both new filing compression and historical conversion require separate owner action. Installing the release prepares the additive schema and leaves filings inline by default.

- [Forensic findings, production measurements and architecture](forensics.md)
- [Matched storage, performance and reconciliation evidence](verification.md)
- [Conversion, recovery and deployment rollback](operations.md)

## Staff evidence

Staff → Administration → Backups shows compressed document totals, separate recorder storage, logical size, SQLite allocation and reusable pages. The field analysis runs only when requested. The screenshot uses a synthetic mixed-format logbook.

![PIREP evidence and storage analysis on Staff Backups](screenshots/storage-analysis.png)

[Field-level breakdown screenshot](screenshots/field-breakdown.png)

## Owner staging acceptance

- [ ] Install the real server archive on an isolated existing staging logbook. Check `/up`, pilot dashboard, Operations Health, startup and scheduled backup, and both dedicated workers after a restart.
- [ ] With compression disabled, file and review one report. Compare logbook, API, route, replay, profile, landing and takeoff analysis, score, communications, and the signed release as displayed by the site and tablet.
- [ ] Restore a verified staging backup in isolation. With an owner-approved staging switch, file a report with current and earlier signed OFP revisions. Check the same readers, the desktop client, preliminary and frozen paperwork, and the original signed data.
- [ ] Compare wallet postings, exact treasury bridge, cargo manifest and AWB/ULD custody, fuel settlement, maintenance movements and awards. Confirm repeated filing does not duplicate effects.
- [ ] Preview a bounded historical batch on staging. Take a verified backup, pause, restart, resume and verify. Compare the original signed and OFP tokens and review every skipped record. Restore the mixed backup on a separate copy.
- [ ] Rehearse downgrade before and after re-inlining. Assess actual reusable storage and backup/restore time before proposing a separate compaction window.

## Release recommendations

| Decision | Recommendation | Acceptance boundary |
| --- | --- | --- |
| Technical merge readiness | **GO after green hosted checks** | Review the draft and keep owner sign-off on the merge. |
| Existing PAC deployment compatibility | **GO with compression disabled**, subject to owner staging acceptance | Additive upgrade, restart and downgrade were rehearsed with the release archives on localhost. |
| Activate compression for new production filings | **NO-GO pending owner acceptance** | Start after staging equivalence, a verified backup and a successful re-inline rehearsal. Review representative signed evidence and filing latency first. |
| Historical production conversion | **NO-GO** | Require a private full-logbook audit, verified recovery copy, owner-approved window and a successful staging pilot batch. |
| Offline production compaction | **NO-GO** | Measure post-conversion reusable pages and approve a separate outage with ADM-03 recovery controls. |

## PAC Roadmap

GitHub Projects denied access through both available credentials. Proposed update for [PAC Roadmap](https://github.com/users/thunder175/projects/2), under **Administration and Infrastructure**:

> **ADM-03B — PIREP Document Compression, Deduplication and Storage Optimization**
>
> **Status** · Draft · awaiting owner staging acceptance
>
> Versioned, lossless compression for signed dispatch snapshots and OFPs. Storage analysis reports logical evidence, payload bytes and SQLite allocation separately. Includes a verified backup, bounded historical conversion and tested re-inline recovery.
>
> Link the standalone ADM-03B PR and its synthetic benchmark and release rehearsal. Keep incremental deduplication deferred.
>
> Compression is off by default. Owner approval is required for staging acceptance, production activation, historical conversion and any separate offline compaction.
