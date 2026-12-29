# ADM-03 database maintenance

Staff → Administration → Backups → Database Maintenance is available to an active CEO or Site Administrator in a website session. Full backup export and web restore still require both roles on the same account. Operations and their outcomes appear in the maintenance audit history.

## Historical telemetry

1. Analyze historical PIREPs to count inline records and detail bytes.
2. Preview the migration. The preview uses the FIN-03A codec on the eligible records and measures the original and projected document sizes.
3. Create and verify a maintenance backup. The archive contains a standalone `logbook.db`, verified by SQLite and read back byte for byte from the ZIP.
4. Start migration, or resume it if the FIN-03A cursor already exists. Pause waits for the current batch to commit. After an application restart, use Resume. If the backup has expired, verify a new one.
5. Review the moved and skipped counts, individual skipped PIREP IDs and reasons, and measured logical savings. Malformed and oversized legacy records remain available with their original detail. Physical storage becomes recoverable after compaction.

The existing FIN-03A engine commits each batch and its cursor, skip records, and byte counts together. The web worker prepares records ahead of the write transaction, limits document memory and row count, and yields between batches. Concurrent writes can cause a batch to stop and be retried from the last committed cursor. The existing [FIN-03A re-inline procedure](../fin-03/telemetry-operations.md) remains available for a downgrade. The command-line migration and the website use the same admission lock and live cursor.

## Offline compaction on systemd

Review the estimated reusable space and verify a maintenance backup less than 24 hours old. Approve a window in the website and coordinate it with active pilots and operators. The estimate reflects reusable pages. The exact main file allocation depends on the SQLite rebuild and filesystem.

If the verified backup will be more than 24 hours old during the window, create a fresh one before stopping the service. When the approved window opens, use the deployed release's wrapper as the deployment operator.

```bash
sudo bash /home/pac/pac-staging/current/deploy/compact.sh staging
sudo bash /home/pac/pac-acars/current/deploy/compact.sh production
```

The wrapper checks the current approval, backup and free space, serializes with release changes, stops the selected service, and checks that systemd reports it inactive. Stop any separately launched writer for this database ahead of the window. The Discord bot uses the website API and does not open the logbook. The compaction runner requires exclusive PAC and SQLite locks, checks the backup again, records an offline recovery barrier and verifies a fresh rollback copy of the quiescent logbook. It runs SQLite's transactional compaction in place, verifies integrity, restores the original journal mode and records physical main-file allocation. The wrapper starts the service and checks `/up`.

The website can schedule and cancel an approval. Execution requires the deployment operator on the host. For a supported manual setup with all readers and writers stopped, use `database_compaction.py` with the absolute logbook path, `compact`, and `--writers-stopped`. Verify the service after restarting.

### Interrupted compaction

If the server reports recovery is required, keep it stopped. Run the wrapper for that installation with `recover` appended.

```bash
sudo bash /home/pac/pac-staging/current/deploy/compact.sh staging recover
```

Recovery uses the exact offline copy, including writes committed between the website backup and the outage. It restores with SQLite's backup API under exclusive access, verifies integrity, restores the journal mode and restarts the service through the same health gate. If the interruption preceded publication of the rollback copy, it verifies the existing database and restores its journal mode. The deployment operator can review `journalctl -u pac-staging` or `journalctl -u pac` if recovery or startup fails. Preserve the logbook and recovery files for review.

## Backup storage

- Website maintenance ZIPs and pre-compaction SQLite recovery images are private server files in `PAC_DATA_DIR/.maintenance-logbook.db`. These are database recovery points. Full recovery also needs the settings and other files in the existing PAC backups. A maintenance ZIP can be extracted into an isolated directory to open its verified `logbook.db`.
- Existing startup and manual backup directories retain their layout. Set `PAC_APP_BACKUP_KEEP` to keep 1 to 100 rotating copies, with 14 by default. Pre-restore directories and ADM-03 recovery files are protected from automatic rotation. The operator can review and move aged protected copies to off-host storage.
- The nightly archive retains every capture in the recent daily period, then picks the latest available archive per ISO week and calendar month. Set `PAC_BACKUP_KEEP_DAYS`, `PAC_BACKUP_KEEP_WEEKS` and `PAC_BACKUP_KEEP_MONTHS` on the backup job. Defaults are 30 days, 8 weekly points and 12 monthly points. Deploys make verified `pac-pre-upgrade-*.tar.gz` copies outside this rotation. Existing nightly installations that copied the script into cron.daily need the updated script.
- The website reports its latest successful verification and required volume headroom. Compaction reserves room for the offline copy, SQLite rebuild and rollback journal. Preserve the existing [disaster recovery procedure](../../deploy/DEPLOY.md) and off-host backups.

## Verification

Run the backend and Chromium suites with `python tools/run_tests.py --no-ui` and `python tools/run_tests.py --ui-only`. The isolated ADM-03 tests cover independent authority, same-origin confirmation, conflicts, pause and resume, per-record skips, writer exclusion, WAL preservation, and a forced post-compaction failure followed by exact recovery. The repository's deploy-archive and Linux and Windows ACARS packaging checks apply.

Run the sizing replay with `python tools/benchmark_database_maintenance.py --workspace /path/to/disposable/scratch --mb 250`. Repeat at 500, 1000 and 2000 MB. The replay creates a fresh operational schema populated with synthetic FIN-03A flight tracks and operational rows. It compares historical map and scoring details, pilot statistics, cargo reconciliation and settlement effects, maintenance history, Finance report outputs and exact Treasury reconciliation before migration, after migration and after compaction. It measures writer latency while migration runs. The [draft PR](https://github.com/joemcf09/pac-acars/pull/262) records the measured results and hosted checks.

## PAC Roadmap

**ADM-03 · Administrative database maintenance.** Draft pending owner staging acceptance. Review role access, pause and resume, isolated storage measurements, and an approved staging compaction with an interruption and recovery drill. The GitHub credentials available to this task could not access the private project. [PAC Roadmap](https://github.com/users/thunder175/projects/2)
