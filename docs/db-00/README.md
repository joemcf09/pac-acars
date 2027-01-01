# DB-00 · MariaDB migration feasibility

**Decision requested.** Approve a small SQLite-only database foundation PR after this assessment is reviewed. Hold MariaDB activation and production migration until the transaction, reconciliation, onboarding and operations gates are met.

PAC can run on MariaDB, but database files and SQLite transaction semantics are part of the application architecture. The highest-risk change is preserving one outcome when human dispatch, Otto, ACARS or a worker races for the same operation. The second is preserving all history and in-flight commitments through an administrator-controlled cutover. A driver swap alone would leave both problems unresolved.

| Decision | Recommendation |
|---|---|
| Technical feasibility | Proceed in phases. The schema, reporting and SQL are portable in principle. Explicit concurrency rules, data conversion contracts and recovery tools are prerequisites for operational use. |
| Application architecture | Use a small DB-API boundary with separate dialect and administration services. Move only shared, transaction-sensitive writes behind domain repositories. |
| Upstream PAC | Retain SQLite as the default and as a fully tested runtime and migration source. Keep the existing SQLite deployment and upgrade path functional through each phase. |
| Independent CPX fork | Offer MariaDB as the only operational database for new CPX sites once parity passes. Preserve a SQLite reader/importer for migration and recovery, and ship any approved local reference stores independently. Avoid a long-lived fork of every SQL caller while portability can be maintained upstream. |
| Fresh deployments | Fresh SQLite, fresh MariaDB and migrated SQLite must reach the same capability checklist. MariaDB must initialize directly using the selected airline's configuration. |
| Administrator-managed upgrade | Mandatory. Staff handles preflight, resumable online replication, validation and a distinct cutover confirmation. SQLite remains authoritative until the cutover fence. Require measured downtime and recovery drills. |
| Readiness | Ready to scope DB-01 after owner review. Production data compatibility, downtime, rollback after target writes and independent airline bootstrap remain unverified. |

**Smallest defensible DB-01 PR.** Extract the existing SQLite open/configure/close behavior behind a named provider and preserve `app.db()` as the facade. Migrate one closed, low-risk read entry point and test row semantics, close on error, busy behavior and file replacement. Leave existing SQLite preparation order and all write, worker, schema and deployment behavior intact. DB-01 needs its own authorization.

## Evidence and scope

Analysis base is upstream `main` commit [9783a4ab9e6f60eab8bc725f793c4274159f4b5a](https://github.com/joemcf09/pac-acars/commit/9783a4ab9e6f60eab8bc725f793c4274159f4b5a). No sanitized full application snapshot or production configuration was provided. The catalog comes from a fresh isolated SQLite bootstrap plus verified, source-derived lazy DDL. MariaDB designs and effort are estimates. Existing owner-reported storage observations are carried forward with attribution. No production or owner staging access is needed for this assessment.

| Review area | Deliverable |
|---|---|
| Current architecture and workers | [Current architecture](current-architecture.md) |
| Repository-wide dependencies | [Dependency inventory CSV](dependencies.csv), [indirect dependencies](indirect-dependencies.csv), [method and counts](inventory-method.md), [module domains](module-domains.csv) |
| Effective schema and provenance | [Schema inventory and diagrams](schema.md), [catalog JSON](schema-catalog.json), [DDL source sites](schema-source-sites.json), [bootstrap trace](schema-bootstrap-trace.json), [schema evolution](schema-evolution.csv) |
| SQL and runtime differences | [Compatibility matrix](compatibility.md) |
| Operational scope and transaction integrity | [Domain assessment](domains.md), [transaction risk register](transactions.md) |
| Deployment, backup and administration | [Deployment and operations](operations.md) |
| Alternatives and target design | [Architecture options](options.md), [future architecture](future-architecture.md) |
| Existing installations | [Data migration and reconciliation](reconciliation.md), [Staff migration workspace and cutover](administrator-migration.md) |
| New installations | [Fresh database and airline initialization](fresh-install.md), [identity literal inventory](identity-source-sites.csv) |
| Sequencing and staffing | [Roadmap](roadmap.md), [effort and risks](effort.md) |

## Decisions and evidence needed before implementation

1. Confirm upstream dual-backend intent, CPX ownership, supported MariaDB version, production Debian/Proxmox topology and authority to provision credentials and restart services.
2. Supply an approved representative full SQLite backup and matched private data-file manifest for a later isolated assessment. Include pre-upgrade variants, active cargo and bookings, old PIREPs, representative JSON/BLOBs, and operational settings. An ADM-02 projection cannot establish full migration compatibility.
3. Agree on financial source-of-truth calculations and scales, legacy data exception handling, acceptable maintenance window, recovery point and recovery time objectives.
4. Confirm the running PAC, Otto, cargo, mission timer, backup and integration processes. Confirm client versions in use and which providers explicitly retry maintenance responses.
5. Define independent airline identity, administrator approval, initial fleet/stations and reference packs. Agree which historical PAC-branded records remain unchanged in migrated installations.
6. Confirm MariaDB schemas and retention for fresh-site support and usage, and decide whether migrated auxiliary stores convert with the logbook or remain separately accessible under an approved parity plan. Navigation artifacts and migration control have separate availability and retention requirements.
