# DB-02 · Database schema, initialization and SQL portability

DB-02 adds logical schema v1, direct MariaDB laboratory initialization, and matched read projections while keeping SQLite as PAC's sole operational database. The live application keeps its existing schema preparation order, auth, query shape, writes, settings and protocol. `/up` now requires successful SQLite preparation for the current file as well as a bounded, read-only schema check. It retains its existing response format.

| Evidence | Deliverable |
|---|---|
| Upstream change review and dependency ownership | [Inventory summary](inventory.md), [machine-readable dependencies](dependencies.csv), [counts and scope](inventory-evidence.json) |
| Tables, stable identities, constraints and physical mappings | [Schema specification](schema.md), [logical v1](logical-v1.json), [SQLite catalog](sqlite-v1.json), [MariaDB DDL](../../tools/db02/mariadb-v1.json), [validated catalog fingerprints](../../tools/db02/mariadb-v1-catalog.json) |
| Source and initialization order | [SQLite call and DDL trace](sqlite-bootstrap-trace.json), [schema source sites](sqlite-ddl-sites.json) |
| SQL compatibility and remaining differences | [Portability matrix](sql-portability.md) |
| Initialization, readiness, failure recovery and lab | [Laboratory procedure](lab.md) |
| Matched queries, reconciliation, historical fixtures and performance | [Verification and limitations](verification.md), [laboratory evidence](lab-evidence.json) |
| Packaged SQLite upgrade, restart, restore and rollback | [Release evidence](release.md), [measured deployment](release-evidence.json) |
| Contention work and owner sign-off | [DB-03 risk register](db-03-risks.md), [acceptance and proposed Roadmap entry](acceptance.md) |

The implementation baseline is upstream [`6cf2d2394c639dd006d243e9174c71f5c92d91b7`](https://github.com/joemcf09/pac-acars/commit/6cf2d2394c639dd006d243e9174c71f5c92d91b7). No full representative owner backup was supplied. A diagnostic projection has redacted fields and omitted tables, so it cannot establish full production migration or historical validation. The laboratory is for development and continuous verification. SQLite remains the production authority. [DB-00](https://github.com/joemcf09/pac-acars/pull/283) · [DB-01](https://github.com/joemcf09/pac-acars/pull/285) · [Issue #288](https://github.com/joemcf09/pac-acars/issues/288)
