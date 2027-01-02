# SQLite release rehearsal

DB-02 uses the existing production server archive builder and the existing staged upgrade/rollback scripts. The isolated rehearsal installs pinned upstream and the candidate in separate temporary releases, using loopback HTTP and synthetic shared data. It reuses the earlier DB-01 test service harness and selects the new `database_schema.py` module as the archive smoke marker. The candidate archive includes the production Python modules and the isolated lab files. The production requirements, deployment defaults and SQLite operational settings remain as before.

The rehearsal covers fresh setup and founding administrator, the service readiness endpoint and authenticated pilot dashboard and Operations Health, the independent cargo and Otto worker heartbeats, existing SQLite upgrade, service restart, manual backup, guarded application rollback, and offline capture and isolated restore. It compares schema, application state and retained data across the installed previous version, candidate and rollback. Archive hashes, live timings and integrity results are in the [machine release evidence](release-evidence.json). The laboratory initialization and SQLite restore use disposable stores and do not touch an owner environment.

The exact candidate PR head must pass `All tests`, the full `ACARS app (real browser)` Chromium suite, both ACARS package checks and the DB-02 MariaDB job. The PR check rollup is the source of truth for hosted timing and result. The local server ZIP and its hashes are separate from the ACARS packaging checks. The tool only runs upgrade and rollback locally. Owner staging, production deployment and production database migration require their own authorization.

## Reproduce locally

Use a clean detached upstream worktree at the pinned baseline, the candidate worktree and an installed requirements environment. From the baseline root, create a disposable fixture using the DB-01 seeder. From the candidate root, run the rehearsal with an unused absolute output path.

```bash
# Run from the detached baseline worktree.
python docs/db-01/verify.py seed /tmp/pac-db02-fixture /tmp/pac-db02-fixture.json

# Run from the candidate worktree.
python docs/db-01/rehearse.py /path/to/baseline "$PWD" \
  /tmp/pac-db02-fixture /tmp/pac-db02-rehearsal \
  --introduced-file database_schema.py
```

The updater retains its 30-second health gate. The local test harness gives independently started cargo and Otto processes the same bounded interval to publish health after the application becomes ready. Run the rehearsal with CPU capacity reserved for the service and workers. A concurrent full regression saturated the development host and caused earlier attempts to exceed a timing limit. The isolated task used CPU affinity to keep the full regression and packaged service from competing for the same cores.

## Recorded rehearsal

| Step | Application launch to readiness |
|---|---:|
| Fresh candidate with worker supervision enabled | 14.143 s |
| Pinned upstream installed on the populated fixture | 2.654 s |
| Candidate upgrade | 12.610 s |
| Candidate service restart | 11.072 s |
| Guarded rollback to pinned upstream | 11.377 s |

All five stages returned HTTP 200 for `/up`, the authenticated pilot dashboard and Operations Health. Fresh setup published independent cargo and Otto worker heartbeats. Both pre-upgrade backup archives verified, manual backup returned HTTP 200, schema and logical state matched through upgrade and rollback, and the isolated offline restore matched that state and returned SQLite integrity `ok`. Wall-clock archive installation includes dependency creation and is reported separately. The startup timings are observations from one development host run with a separate regression workload. They do not provide a statistically controlled upstream-versus-candidate latency comparison.

The final dry-run archive passed ZIP integrity and member-by-member comparison with the installed candidate. Two test members differ. Their setup deliberately constructs pre-catalogue and pre-SOC fixtures, which now explicitly bypass the readiness check while constructing those older schemas. Their actual upgrade and rollback checks still run with normal validation. The final archive matches all other installed members byte for byte.
