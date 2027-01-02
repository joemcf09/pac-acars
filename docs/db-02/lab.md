# MariaDB laboratory procedure

Use a disposable Debian 13 container, LXC guest or workstation sandbox. The reference run used MariaDB 11.8.9 from Debian 13, InnoDB, a 64 MiB InnoDB buffer pool, `utf8mb4`, binary no-pad collation `utf8mb4_nopad_bin` and a private Unix socket. The session uses UTC, REPEATABLE READ and `STRICT_ALL_TABLES,NO_ENGINE_SUBSTITUTION,ONLY_FULL_GROUP_BY,NO_AUTO_VALUE_ON_ZERO`. The lab checks the 11.8 version family, the database collation and `skip_networking` before any initialization. No Oracle MySQL compatibility is asserted.

## Repeatable verification

Inside the disposable guest, as an unprivileged user with the MariaDB server binaries and Python venv support installed, run the following from the repository root. The example uses passwordless local root only within the private disposable server and its owner-only socket directory. The GitHub job runs the same verifier on Debian 13 and uses its temporary mysql account to own the server process.

```bash
set -euo pipefail
lab_dir="$(mktemp -d)"
mariadb-install-db --no-defaults --datadir="$lab_dir/data" \
  --skip-test-db --auth-root-authentication-method=normal
mariadbd --no-defaults --datadir="$lab_dir/data" --skip-networking \
  --socket="$lab_dir/maria.sock" --pid-file="$lab_dir/maria.pid" \
  --log-error="$lab_dir/server.log" --innodb-buffer-pool-size=64M \
  --character-set-server=utf8mb4 --collation-server=utf8mb4_nopad_bin &
lab_pid=$!
trap 'kill "$lab_pid" 2>/dev/null || true' EXIT
for attempt in $(seq 1 30); do
  if mariadb-admin --no-defaults --socket="$lab_dir/maria.sock" -u root ping --silent; then
    break
  fi
  sleep 1
done
python3 -m venv "$lab_dir/venv"
"$lab_dir/venv/bin/pip" install 'PyMySQL>=1.1,<2'
"$lab_dir/venv/bin/python" -m tools.db02.verify \
  --socket "$lab_dir/maria.sock" --output-dir "$lab_dir/results"
```

The verifier provisions random `pac_db02_*` schemas and local test readers, creates both engine fixtures from explicit synthetic data, compares them, and drops the schemas and laboratory readers on normal completion or failure. Preserve `results/evidence.json` and stop the private server before removing its scratch directory. Keep the generated SQLite fixture and server data directory local. A direct verification run has administrative privileges to create and drop the scratch database and accounts. The normal fixture reader receives only schema-scoped `SELECT`. SQLite runtime installations continue to use the standard-library driver.

## Direct bootstrap and readiness

For a manually created database use the default character set and collation below. The initializer requires privileges on this disposable database for `CREATE`, `ALTER`, `INDEX`, `REFERENCES`, `CREATE VIEW`, `SHOW VIEW`, `TRIGGER`, `SELECT`, `INSERT` and `UPDATE`. MariaDB additionally needs privileges for the view sources and server settings appropriate to a disposable nonreplicated lab.

```bash
mariadb --no-defaults --socket="$lab_dir/maria.sock" -u root -e \
  'CREATE DATABASE pac_db02_manual CHARACTER SET utf8mb4 COLLATE utf8mb4_nopad_bin'
"$lab_dir/venv/bin/python" -m tools.db02.lab initialize \
  --socket "$lab_dir/maria.sock" --database pac_db02_manual --user root
"$lab_dir/venv/bin/python" -m tools.db02.lab ready \
  --socket "$lab_dir/maria.sock" --database pac_db02_manual --user root
```

A protected local account may use `--password-prompt`. Each initializer acquires a schema-scoped MariaDB advisory lock. It applies tables, foreign keys, views, supported cleanup triggers and inert seed controls in dependency order. It then validates actual columns, keys, checks, constraints, views and triggers against the catalog before the state is usable. Clean reinitialization validates the catalog and skips applied steps.

The local journal table `pac_db02_migrations` records version, phase name, digest of reviewed DDL or seed definitions, state, start and finish times, last acknowledged step and the failure class. The dependency graph is in the initializer. MariaDB DDL commits implicitly. After a crash a running journal row or a failed phase blocks readiness. Reopen the same disposable database with its original definitions after resolving the reported owner, disk, access or availability problem. A statement committed immediately before its checkpoint is recognized on retry without dropping anything. Baseline seed verification checks exact data for a retried row before completing the phase. An unsupported digest, version, dependency order, unknown object or mismatched catalog calls for operator inspection and a new disposable database if the schema cannot be recovered. The initializer refuses to coerce unknown schemas or replace existing records. Once the administrator has validated the full catalog, readers check version, completed journal and their visible table, column and index metadata before opening a read-only snapshot. Readiness and scripts stay separate from the production service.

Existing SQLite startup keeps its schema preparation transaction and migration order. Successful preparation publishes readiness for the specific logbook identity. The health endpoint opens the current file read-only and checks versioned markers and core schema before issuing HTTP 200. It returns its existing 503 response if database preparation fails. Packed release rollback remains a code rollback and uses SQLite throughout.

## Airline setup layers

| Layer | Fresh SQLite and existing PAC | MariaDB lab and future independently branded installation |
|---|---|---|
| Application schema | Existing feature migrations, with historical upgrades and lazy declarations | Direct v1 DDL; later operational setup must provide equivalent write invariants |
| Reference data | Existing bundles and navigation provider, separate from primary logbook | Retain the separate reference stores; import explicitly approved versioned catalogs as a separate step |
| Airline policy | Existing PAC configuration, settings and environment | Lab initializes inert singletons. The future onboarding contract must supply airline policy and validated identifiers |
| Operational data | Current production defaults and owner-configured workflows | Lab has no operational stock, aircraft, profiles or schedules from PAC; synthetic fixtures are optional |
| Historical data | Existing history stays in place | Direct fresh bootstrap starts empty. DB-05 owns independently authorized historical import and reconciliation |
| Branding | Existing application assets and configuration | Future onboarding may select independent assets/profile; no lab seed is tied to PAC artwork or branding |
| Founding administrator | Existing first-run signup/setup | Future operational onboarding needs explicit credential and authorization setup; the lab ships no starter administrator |

The three future paths remain independent: fresh SQLite, fresh MariaDB and a historical SQLite installation converted through DB-05. The database schema boundary must support equivalent application capabilities once operational dual support ships. DB-02 verifies schema and selected laboratory reads, with onboarding and theming scoped to future work.
