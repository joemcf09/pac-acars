# Owner staging checklist and recommended DB-02 scope

## Owner staging acceptance

1. Confirm the approved candidate SHA and its GitHub checks. Build from the same production archive pipeline used by the isolated rehearsal.
2. Make a verified backup of the owner-approved existing SQLite installation, including the logbook, required shared data, settings and relevant separate stores. Secure the resulting private archive and test its restore to an isolated directory.
3. Refresh an isolated staging copy. Confirm staging identity, data paths, credential scrub, egress isolation and disabled production integrations before enabling workers. Preserve a pristine pre-upgrade comparator.
4. Record logbook integrity, full schema and table/row comparison points. Reconcile exact pilot wallet and treasury figures, AWB custody and ULD/load relationships, fleet and maintenance state, live bookings and OPS-01 eligibility, PIREP/recorder and queue identities.
5. Deploy the candidate archive, verify `/up` within the existing gate, confirm authenticated pilot and Staff roles and dashboard output, then exercise worker readiness, ACARS, Otto and booking expiry with owned fixtures. Keep two independent sessions for a reservation collision test.
6. Restart and repeat the core checks. Verify manual and automated backup, diagnostics, and isolated restore. Rehearse application rollback to the prior release with the same SQLite data and verify the same checks and persisted operational records.
7. Record the timing, exceptions, review evidence and owner's decision. Require production authorization and a fresh protected recovery point before any live rollout.

## Recommended DB-02 scope

Inventory distinct bootstrap and upgrade schema variants on an approved sanitized full snapshot. Document profile coverage, legacy table and trigger shapes, key collations and precision, SQLite-generated and filtered index invariants, and schemas that are administrative or stores that remain separate. Specify a versioned logical schema contract and direct initialization boundaries. Implement an initial dialect/schema design against representative non-mutating reads and an isolated target schema, preserving SQLite's existing production path. Keep transaction-lock redesign, owner migrations, pooling, operations activation, onboarding UI and permanent configuration choices in separately authorized phases. [DB-00 roadmap](../db-00/roadmap.md)

**Proposed private roadmap changes.** Add or update `DB-01 — Shared Database Connection Foundation`, associate the standalone DB-01 PR, record the provider and pilot dashboard integration, and set the review state to technical review complete after all release gates pass. Keep owner staging acceptance and production deployment pending, with exact wallet/custody and restore/rollback sign-off required. Set `DB-02 — Schema and SQL Portability` to scoped and awaiting owner authorization. GitHub Projects denied read access through both available credentials, so no private board change was made. [PAC Roadmap](https://github.com/users/thunder175/projects/2)
