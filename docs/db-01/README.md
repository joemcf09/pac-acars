# DB-01 · Shared database connection foundation

DB-01 puts a lightweight SQLite provider behind the existing `app.db()` facade. It keeps the standard-library connection and cursor types, path and inode handling, preparation cache, SQL, transactions, errors and caller-owned cleanup. The pilot dashboard uses the provider for its existing read-only handle. SQLite remains the implicit and sole operational engine, and operators keep their current configuration and deployment workflow.

| Deliverable | Review material |
|---|---|
| Implementation and architectural decisions | [Provider and future contract](architecture.md) |
| Pre-change SQLite behavior | [Baseline](baseline.md) |
| Representative consumer | [Pilot dashboard integration](architecture.md#representative-consumer) |
| Dependency delta and development guideline | [Direct-open inventory and enforcement](dependencies.md) |
| Data preservation, transactions, performance | [Verification](verification.md) |
| Backup, restore, release artifact and hosted CI | [Release acceptance](release.md) |
| Owner staging acceptance and DB-02 | [Owner checklist and next scope](next.md) |

DB-00 [PR #283](https://github.com/joemcf09/pac-acars/pull/283) merged before work began. This PR starts from its upstream merge, `0658264`, and includes the intervening OPS-01 behavior in its baseline. The owner has not provided a representative full logbook or authorized staging execution, so verification uses generated and isolated fixtures. MariaDB support, engine configuration, data migration and SQL conversion are later work.
