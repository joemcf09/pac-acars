# Release, backup, restore and rollback acceptance

## Actual archive and install

The rehearsal built both upstream and candidate archives through the production `tools/deploy.py --dry-run` compilation and packaging path. It verified ZIP integrity, checked that the provider shipped only in the candidate and confirmed the archive did not carry a logbook. New release directories received their own virtualenv and dependencies through the real updater. The unchanged `deploy/update.sh`, `deploy/backup.sh`, `deploy/rollback.sh` and health gate ran with the project's isolated service harness and loopback-only Waitress. The harness substitutes only service control for systemd and applies the production wrapper's normal execute-bit fix after unpacking. It does not contact an owner host. [Production archiver](../../tools/deploy.py#L144) · [Deployment rehearsals](../../tests/deploy/README.md) · [DB-01 rehearsal](rehearse.py)

The archive was tested in a fresh installation with a working first-time sign-in and observed dedicated cargo and Otto worker heartbeats. The existing-install path started the preceding release against the generated data, installed the candidate, restarted it, then switched back through the real rollback script. The same pilot session remained valid across the release switch. Every phase verified `/up`, the signed-in pilot dashboard and Staff Operations Health. Prior-code rollback required no schema repair, SQL conversion or database restore. The candidate server archive was 40,504,829 bytes. App launch to observed health was 2.112 s on initial installation, 2.119 s on upgrade, 1.244 s on restart and 2.070 s after rollback, against the 30-second gate. The initial preceding release was healthy in 2.094 s. These are isolated environment measurements. [Measured evidence](evidence.json)

## Backup and recovery

- The updater created and verified two pre-upgrade archives from the seeded sandbox, one before each staged release installation. A separate run executed the unchanged nightly backup and verified its archive.
- The installed candidate created a verified backup through the authenticated Staff backup endpoint.
- A quiescent deployment recovery archive restored into an empty separate directory. All three captured stores, schema definitions, row counts, content digests and settings agreed with the pre-upgrade state.
- The isolated [staging refresher](../../deploy/refresh_staging_data.sh) used SQLite online backup on the fixture and scrubbed the resulting test copy. The only logbook row difference was the expected reset of Planning API configuration. No staging service was restarted.
- The standard regression suites cover diagnostic snapshots, authorized maintenance, portable backups, offline SQLite compaction with verified restore and an interrupted maintenance recovery. Scope remains confined to disposable fixtures. [Diagnostics](../../tests/test_diagnostic_backups.py) · [Maintenance and compaction](../../tests/test_database_maintenance.py) · [Deployment restore, WAL and rollback](../../tests/test_pac_opt_01b.py)

## Hosted and owner acceptance

GitHub runs the backend suite, real Chromium suite and both ACARS package jobs from the actual PR head. Results and the exact workflow run are recorded in the PR verification section after the checks finish. [Workflow](../../.github/workflows/tests.yml)

This rehearsal establishes technical artifact compatibility on representative synthetic installations. It did not use production or owner staging data. The [owner checklist](next.md) remains required for the current site, independent of technical review of the PR.
