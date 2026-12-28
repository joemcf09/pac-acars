# PAC-OPT-01A recovery and owner staging

## Choose the recovery path

The website's portable export and the nightly or pre-deploy tar serve different purposes. The portable export has an explicit compatibility and authorization contract. It omits server-private support data and independently stored Investor Relations publications. The current deploy tar snapshots `logbook.db` and selected files from an allowlist. Its allowlist omits the publication directory and the support and usage databases. Neither is a complete disaster-recovery backup. Existing export permissions, nightly jobs and backup retention continue to operate as configured.

Use `deploy/recovery.py` for a complete **quiesced** snapshot. It covers the persistent PAC data directory, including these records and their original identifiers.

| Store | Recovery coverage |
| --- | --- |
| `logbook.db` | Human and Otto flights and accepted PIREPs, effects and achievements, treasury and wallet entries, settlement and audit, AWB stock and movements, local Interline receipts and custody, aircraft and maintenance, SOC schedules and revisions, ACMI contracts and commitments, active bookings and reservations |
| `problem_reports.sqlite3`, `usage.db`, and additional SQLite files in the tree | Private support records and attachments, diagnostics, SQLite snapshot and integrity checks per database |
| `investor_relations/` | Published reports, immutable revisions and the publication manifest |
| Other regular files in `PAC_DATA_DIR` | Operational settings, local signing material, artwork, fleet photos, gallery and downloads, custom fleet and other overrides, retained file-backed state |

The procedure skips the top-level `backups/` generation directory and snapshots each SQLite database using SQLite's backup API, including committed content in any journal. Unresolved links and special files stop the capture with an error. Inventory persistent files mounted or stored outside `PAC_DATA_DIR` separately. Independently protect the exact release and dependency requirements, service units, timers, DNS/proxy configuration, environment, and any secrets stored by the service manager or owner outside this tree. PAC's remote Cloudflare Interline Bridge database and partner-side state have their own recovery boundary. Keep recovery archives in private, access-controlled storage. The ZIP contains credentials and support data if they are present locally. Its SHA-256 manifest detects corruption, and an independently recorded archive digest checks the transferred copy. Store copies and the digest through the owner's approved encrypted backup and key-management process.

## Capture and verify on staging

1. Schedule maintenance on the owner-authorized **local staging server**. Work with staging's separate release tree and data directory, typically `/home/pac/pac-staging/shared/data`. Identify the release revision and record the current staging feature settings, representative reporting windows and retention inventory. Use `PAC_STAGING=1` and block outbound integration traffic at the host or sandbox boundary. Check that the test copy has separate service credentials and logins.
2. Stop `pac-staging` and confirm it is inactive. Pause any other process that writes to that staging directory, including staging refresh, scheduled mission jobs, and uploads. Run the following commands as a trusted account with access to staging data. Use Python 3.11 or newer, an owner-private backup directory with enough free space for a full scratch copy and the compressed ZIP, and a new restore directory on an isolated system. The utility requires explicit confirmation that writers are stopped.

   ```sh
   python3 deploy/recovery.py capture /home/pac/pac-staging/shared/data /private/backups/pac-staging-before.zip \
       --writers-stopped --revision STAGING_BEFORE_REVISION
   sha256sum /private/backups/pac-staging-before.zip
   python3 deploy/recovery.py restore /private/backups/pac-staging-before.zip /private/drills/pac-staging-restored
   ```

3. Record capture size and time, archive digest, restore time, the database list, file counts and foreign-key check results. Restore verifies archive membership, every file hash, `PRAGMA integrity_check`, all SQLite table counts and declared foreign-key check results. Investigate any pre-existing foreign-key violations and additionally reconcile logical links for PIREP effects, AWB events and custody, Otto audits and maintenance asset IDs. Use the approved off-host receiver, record and verify the same digest after transfer, restore there into a separate empty path and time the same checks. Verify disk permissions and that an unauthorized account cannot download the archive or view the restored support files.
4. Boot the recorded release into the restored directory on a private address and separate port. Set `PAC_DATA_DIR` to that directory and keep outbound egress blocked. Time the first successful `/up`. Compare original record IDs and representative amounts, published statement revision and artifact, support records and attachment checksums, artwork, feature controls, active reservations and ACMI assignments. Start or resume a worker with a due flight, inspect resulting maintenance, treasury and AWB movements, and replay the same completion to verify one posting. Record which files outside the data tree were recovered and who holds the separate restore credentials.
5. Restart staging with its original directory. Update staging using the approved staging-only release flow in [DEPLOY](../../deploy/DEPLOY.md), using the candidate commit and confirming `/up`, logs and additive index creation. Compare record identifiers, held cargo and balances with the pre-update copy. For a read-only SQL inventory use `python tools/pac_db_inventory.py /private/drills/pac-staging-restored`.
6. Measure cold and warm large Otto inventory and Staff reporting under representative peak concurrency. Include the homepage, Personnel, Network Dashboard, Finance, Fleet and Maintenance. Record p50/p95/p99, HTTP status counts, SQLite busy events, request throughput, CPU/RSS and workload shape. Before merge, require a successful cold Network Dashboard refresh at the agreed peak and no unhandled lock errors in the owner workload. Agree acceptable latency, retry, backlog age, and recovery targets with the owner and record the values used.
7. Run a human booking and accepted ACARS PIREP concurrently with multiple eligible Otto flights, a SOC operation and ACMI activity. Track human reservations through dispatch, dynamic and Interline custody, immutable entitlements, treasury and ledger, maintenance cycles, aircraft positioning and audit counts. Confirm that operational flags and existing dispatch limits have the intended values. Restart while Otto has a pending or interrupted transaction and confirm the worker resumes without duplicate cargo, maintenance or financial effects.
8. Rehearse code rollback on staging. Use the staging environment from `deploy/update_staging.sh`, including an empty Discord restart command. Verify the paths, list the installed releases, then substitute the known previous staging release stamp for `--list` to roll back. Keep and recheck the shared data directory and both snapshots. If a data restore is required, first capture the post-change state, verify a candidate restore in a fresh path, and have the owner approve the recovery point and treatment of records written since it. Code rollback and data restore are separate decisions.

   ```sh
   PAC_DEPLOY_ROOT=/home/pac/pac-staging \
   PAC_HEALTH_URL=http://127.0.0.1:5055/up \
   PAC_SVC_RESTART='sudo systemctl restart pac-staging' \
   PAC_SVC_ISACTIVE='systemctl is-active --quiet pac-staging' \
   PAC_SVC_DISCORD_RESTART='' \
   /home/pac/pac-staging/current/deploy/rollback.sh --list
   ```
9. Record final-head hosted backend, Chromium, Linux and Windows checks, the representative load results, and the off-host restore evidence in PR #244. The owner authorizes merge and deployment.

PAC-OPT-01A rehearsed the copy and isolated restore with synthetic records in separate private directories on one host. That verified the application-level path. A transfer to a separate approved host, its recovery timings and the use of representative staging data remain owner acceptance items.
