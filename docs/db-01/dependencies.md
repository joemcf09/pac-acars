# Database dependency inventory delta

DB-00 compared the repository at `9783a4a`. The DB-01 baseline at `0658264` includes [OPS-01](https://github.com/joemcf09/pac-acars/pull/282). The intervening assessment merge adds documentation and analysis tooling. OPS-01 adds `booking_expiry`, `booking_expiry_policy`, `booking_expiry_run` and `booking_expiry_discord`, plus intervention detail and booking/PIREP lookup indexes. Its expiry decisions are wired into schema preparation and the timetable watcher and rely on SQLite JSON, UPSERT, filtered indexes and the existing writer reservation. It also adds policy/operation reads and auth, Staff, manual PIREP and Discord state checks. It adds no runtime root-level direct SQLite connection factory. DB-01's baseline and regressions therefore include the expiry and rolling restart paths. [OPS-01 source](../../booking_expiration.py) · [OPS-01 verification](../ops-01/verification.md)

| Area | DB-00 | DB-01 baseline | Candidate |
|---|---:|---:|---:|
| Runtime top-level Python direct SQLite opens | 38 | 38 | 38 |
| Application facade's own direct opens | 2 | 2 | 1 |
| Pilot dashboard's direct opens | 1 | 1 | 0 |
| Operational provider's direct opens | 0 | 0 | 2 |

The one direct `app.py` call left is the portable backup destination. Test calls grow intentionally to verify existing driver behavior. The [boundary test](../../tests/test_database_provider_boundary.py) counts explicitly imported `sqlite3.connect` calls in top-level Python source by file. It permits existing counts, does not compare line numbers, and leaves test, deploy, documentation and tooling directories outside its scope. It is not a complete Python call graph. A new module or an increase in a root file needs a review through the existing test runner.

**Development guideline.** Use `app.db()` or a caller-injected `db` for new ordinary logbook access, or pass the caller-owned connection when the work belongs in the same transaction. Use the provider's read-only factory only when the caller deliberately reads an already initialized logbook and owns the time limit and close. Do not open a second connection for a write inside somebody else's transaction. For a legitimate engine-specific direct opener, document the store and required behavior, explain why the operational provider is unsuitable, and describe the portability path in the relevant architecture notes. Then update the reviewed allowance when this guard covers the file.

| Existing exception | Root modules | Portability approach |
|---|---|---|
| Native backup, maintenance, projection and analysis | `app` backup, `database_maintenance`, `diagnostic_backups`, `cargo_integrity_api`, `pirep_storage_audit` | Keep local SQLite tooling. Add backend-native equivalents for features offered against MariaDB. |
| Reused read models and diagnostics | `finance_reporting`, `network_dashboard`, `operations_health`, `va` metric readers | Preserve existing timeout, progress and snapshot assumptions until read capabilities and revisions are proven. |
| Legacy independent product opens | `crew_planning`, `cargo_experience`, `cargo_programs`, `group_flight`, `rotation_planner`, `seed_board` | Replace individual access through the provider when their ownership, bootstrap and lock assumptions are tested. |
| Worker snapshot | `mission_worker` | Give snapshot planning a bounded read projection and an explicit publish guard before changing engines. |
| Other stores | `usage`, `problem_reports`, `nav_import`, `nav_reference`, `nav_store` | Preserve separate usage/support retention and navigation artifact semantics. Decide managed auxiliary storage under DB-02. |

See the [DB-00 inventory](../db-00/dependencies.csv) for individual direct and indirect sites.
