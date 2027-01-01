# Shared provider architecture and future contract

```mermaid
flowchart TD
  Workers[Web and existing worker callers] --> Facade[app.db]
  Facade --> Identity[Resolve file and check device and inode]
  Identity --> Native[SQLite provider opens the native connection]
  Native --> Prepare[Existing preparation and process-local cache]
  Prepare --> Owned[Caller-owned sqlite3.Connection]
  Dashboard[Authenticated pilot dashboard] --> ReadOnly[SQLite provider opens mode=ro]
  ReadOnly --> Owned
  Admin[Backup, diagnostics and maintenance] --> Specific[Existing engine-specific store access]
```

The boundary is two functions and a backend identifier. [`database_provider.py`](../../database_provider.py) opens a native connection and sets `sqlite3.Row`. Operational opens retain the runtime defaults. Read-only opens use a path-encoded SQLite URI, require an existing file and take the caller's timeout. [`app.db()`](../../app.py#L677) still resolves the current configured path at call time, handles replaced files, prepares each new file identity and performs failure cleanup. A caller can continue to use the native connection as a transaction context and explicitly close it. The provider does not lease, cache or share open connections. Keeping preparation and the restore cache in `app.py` avoids a change in migration ordering and allows the existing restore path to mark the just-prepared file.

Administrative operations retain their specialized connections. In particular, ADM-03's existing `mode=rw` opener has different creation and timeout semantics from the operational connection. Its control DB, SQLite backup API, diagnostics projection, progress callbacks, WAL/checkpoint/compaction and integrity operations remain engine-owned. The mission worker snapshot and navigation artefact readers also have distinct lifecycles. Future MariaDB backup/restore, diagnostics, storage metrics, snapshot collection and service readiness will need backend-native implementations. [ADM-03 connections](../../database_maintenance.py#L32) · [DB-00 administration assessment](../db-00/operations.md)

## Representative consumer

The [pilot dashboard](../../pilot_dashboard.py#L56) uses the provider for its formerly direct 2-second read-only connection. The handle reads the authenticated pilot's ratings, booking, PIREP count and the fleet data used to build suggestions. Pilot ID stays bound as a parameter sourced from the authenticated identity. Status codes, cache policy, visibility and response fields are unchanged. `contextlib.closing` still owns that handle. The existing separate authorization and SOC query paths retain their previous scope. This adapter exercises native rows, bound parameters and a short read without moving settlement or cargo and booking writes.

## Future provider contract

| Concern | What DB-01 establishes | Later design and acceptance |
|---|---|---|
| Backend selection and connection identity | `BACKEND = "sqlite"` identifies the compiled provider and does not read an engine selection from configuration. | An explicit selector must fail clearly when the requested backend is unknown or unavailable. Do not fall back to a different datasource. Choose how installation identity and generation are exposed without credentials. |
| Create and configure | Return the native configured connection, preserving caller-visible defaults. `app.db()` supplies the existing SQLite file path, preparation and error behavior. | Decide the smallest backend-agnostic lease boundary after characterizing callers. Establish startup readiness, version and driver feature checks before admitting work. |
| Read-only access | URI `mode=ro` is enforced by SQLite. The dashboard does not borrow a write connection for this read. | Separate write denial from snapshot consistency and report deadlines. Validate server roles and read-only transactions independently. |
| Transactions and close | Preserve native implicit transaction rules, explicit `BEGIN`, commits/rollbacks and caller-owned cleanup. There are no extra retries. | Inventory caller ownership and conversion paths before specifying common transaction modes. Keep logical locks, deadlock retries and idempotency in DB-03. |
| Rows, parameter binding and exceptions | Existing tuple/name/mapping rows, qmark/named placeholders, cursor behavior and SQLite error identity. | Characterize result label/type behavior, affected rows, generated IDs, named binds and driver exceptions. Map only contracts needed by migrated callers. |
| Capabilities and admin | Operational module boundary leaves page metrics, backup API, file identity, lock semantics, PRAGMAs and schema metadata with their original owners. | Add explicit capabilities when a real second implementation needs them. Keep administrative credentials and native maintenance operations independent of application traffic. |

There is no backend selector, interface inheritance hierarchy, pooling, general SQL translator or replacement cursor API in DB-01. Capability negotiation and the portable provider protocol should follow tested use cases. See the staged [DB-02 proposal](next.md#recommended-db-02-scope).
