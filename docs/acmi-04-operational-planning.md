# ACMI operational planning

PR4 is stacked on verified PR3 `c5419154382e137d76bf04b0e34631b7a52c6d87` while #211 is open. The upstream baseline is `9377c561f085569399db8166d490bf2ce4538998`. After a squash merge of #211, fetch and merge the new upstream main into the PR4 review branch. This advances the review's merge base even though the original PR3 commits and the upstream squash have different IDs. Verify `git diff upstream/main...HEAD` against the PR4-only changes and run the upgrade from the merged PR3 schema. Reconcile any changed PR3 behavior under PR4 without replaying the PR3 migrations.

## Integration design

SOC drafts own fixed timetable dates, times, numbers, through-flight order, calendar exceptions and time zone rules. PR4 binds exact draft versions and retains the projected staff-only sectors with the SOC service/day/leg identity. PAC's published SOC revisions and dated sector table feed executable views and booking. Keeping PR4 records outside those tables preserves the publication guard through ordinary publish, restore, CSV, copy, reverse and timetable extension. PR5 can explicitly validate approved records and map them to canonical SOC release revisions without creating duplicate occurrences.

The registration binds an exclusive flight-number block to stable customer and contract identifiers. SOC uses the block as a reserved range in ordinary validation and suggestions. Existing ordinary policy remains authoritative for allowed namespaces and parity. PAC's live generator uses PAC6000–8999, AOG uses 8800–8899, relief uses 8900–8999, urgent requests use 9410–9499 and job and ferry numbers use 9600–9999. The allocation check rejects these ranges and existing concrete uses. Programme reservations, existing SOC revisions and ordinary booking claims share the SQLite writer boundary. The illustrative PAC8400 block therefore conflicts. No generator gets a fallback range. Actual private staging allocation policy must be checked on staging.

The preparation service stores immutable plan input, sealed terms and tier references, ordered occurrence identities and approval facts. A preview binds the exact draft revisions, fleet readiness, number authority and overlapping prepared coverage. A signed staff-scoped token carries that result to preparation. Approval independently validates it inside the SQLite writer lock. Explicit supersession preserves previous identities and removes prior active coverage atomically. No preparation writes aircraft status, cargo, accounting, booking or executable SOC rows.

## Data and lifecycle

- `soc_acmi_block` stores a stable SOC reservation ID, contract and customer, range, parity, actor, UTC timestamp and amendment lineage. A release is explicit. An allocation referenced by any retained sector stays held for reconciliation. This protects historical identities across flag changes and supersession. Ordinary SOC and programme writers share the database writer lock. A SimBrief-derived ordinary booking number is checked when persisted.
- `acmi_operational_plan` freezes the plan ID, customer, contract, version, tier, fleet model, selected SOC versions or commercial request, review reason, fingerprint and predecessor. `acmi_prepared_sector` stores ordered sector IDs, window timestamps, block references and reviewed context. `acmi_plan_approval` makes a preparation current and supersedes its selected predecessor in the same transaction. Approvals, predecessor links and sector records are durable history. Repeat initialization adds no plans and SQLite backup retains all records and integrity guards.
- Fixed proposals expand through the SOC calendar for up to 30 dates using the same zone and DST rules. Each expanded departure uses the agreement's UTC operating day, half-open authorized window and daily frequency. Counts include other current preparations for the same contract. A through-service keeps one number across its ordered legs. Separate seasonal preparations can reuse a number through the existing SOC collision checks. An optional preferred committed airframe and an existing SOC rotation are advisory.
- Flexible preparation generates one stable obligation per fulfillment ordinal for the selected period. The key derives from contract, version, tier, commercial commitment, UTC boundary and ordinal. Constituent sector identities derive from that obligation and sector ordinal. Each group has one operating window, with optional advisory times. Daily periods start at 0000Z, weekly periods start Monday, and monthly periods start on the first. A partial period requires an explicit count and reason within the commercial maximum. An approved plan from a different tier in an overlapping period must be reconciled explicitly. No demand carries forward automatically.
- On Demand takes a selected tier route, UTC date or inclusive range, operational number, estimated block minutes and optional customer reference and notes. The client request identity makes a retry return the original preparation. Overlapping approved use of that number requires reconciliation. Staff can use a distinct request identity and a free number for an intentional additional assignment.
- Positioning retains the PR3 contract and commitment IDs, asset ID, actual origin, contract base, requested window and purpose. It checks route suitability and lease coverage and carries maintenance or reservation warnings through approval. It contributes zero to commercial sector coverage or credited hours. This phase neither moves the aircraft nor creates a Shop quote. Later execution must resolve actual aircraft movement, contract association and reservation together.
- Tier, status, fleet or SOC draft changes invalidate mismatched previews. Contract inspection highlights proposals affected by commercial revisions. Staff can revise an eligible preparation and approve the new plan with a reason while retaining the earlier record. This workflow leaves ordinary SOC revisions, active bookings, DC-01 cargo custody and FIN-01 reporting sources untouched.

## Staff access and activation

Grant **Inspect ACMI contracts** plus the independent preparation or approval capability. Number allocation additionally requires **Manage scheduling policy** and **Allocate ACMI flight-number blocks**. Fixed timetable source creation or editing still uses normal SOC grants. Scheduler defaults and existing customized roles retain their former grants. Observer can inspect within the existing scope. The current session and exact action grants are checked inside the mutation transaction.

ACMI administration remains disabled by default. A disabled session cannot prepare or approve plans, while recorded number and aircraft restrictions remain active. The ordinary SOC managed-contract guard continues to block executable publication in either mode. PR5 needs the plan ID, sector ID, approved revision, terms version, tier, window, entitlement and current asset authority when it introduces a transactional pilot claim. Frozen planning records are operational inputs, with no dispatch, credit or settlement implications during PR4.

## Private combined staging acceptance

Take a consistent staging backup before updating. On the owner's workstation, from the PAC checkout, use a clean worktree and the existing staging-only deploy command:

```bat
git fetch https://github.com/thunder175/pac-acars feature/acmi-pr4-operational-generation
git worktree add --detach ..\pac-acars-pr4-stage FETCH_HEAD
cd ..\pac-acars-pr4-stage
git rev-parse HEAD
deploy-staging.bat
```

Compare the printed SHA with the reviewed PR head. Use the private staging URL and synthetic contracts, aircraft, and cargo fixture records. [Existing staging deployment procedure](../deploy/DEPLOY.md#the-test-copy-stagingpac-vacom)

1. Award or inspect the synthetic UPS RFD Fixed Timetable agreement and assign one eligible 757 using PR3. In Operational Planning, validate a number block. Verify that PAC8400–8499 is refused. Use an uncontested approved range. In SOC, save reciprocal drafts linked to the awarded registered contract. Choose the UTC or local times explicitly. Preview and approve their prepared sectors from Inspect. Confirm these customer flights are absent from both pilot scheduling modes.
2. Prepare one complete weekly period for three reciprocal KRFD–KSDF round trips. Inspect three obligations and six constituent sectors. Retry the same request and confirm the same identity. Inspect a boundary period and enter an explicit reason and count before preparing a partial allocation.
3. Prepare and approve an On Demand request against a current tier route using a valid number and window. Repeat the original request. Confirm one assignment and unchanged bookings, cargo and ledger state.
4. Use a dedicated aircraft away from base to prepare positioning. Record the originating airport before approval and confirm that the actual location, fuel and commitment are still the same afterward. Exercise PR3 substitution and release separately.
5. Change a tier using its commercial role. Review the affected preparations, choose an explicit revision and confirm preserved prior identities and a single current coverage set. Check that a revoked planning capability cannot approve or write by direct API. Disable ACMI administration, then verify ordinary operations and persistent number and tail restrictions.
6. Re-enable administration for test cleanup. Release the synthetic dedicated commitments explicitly. Unused number blocks can be released through the existing command. Preserve referenced blocks and prepared history in the staging backup. For code rollback with retained restrictions, keep the combined database and compatible guards in place, or restore a separately verified pre-install staging snapshot with owner approval. Older code does not enforce the PR4 number allocation authority at every entry point. Use the established staging rollback workflow with writes paused and retain the latest backup before restoring any snapshot.

Production number policies, real aircraft availability and owner acceptance on the private server require separate review. PAC ranges that overlap legacy generators have no PR4 carve-out. Prepared coverage is a planning bound and excludes future booking completion, late PIREPs and compensation.

## Performance verification

A warmed Flask test client against isolated SQLite fixtures measured 20 samples per ordinary endpoint and 12 preparation samples per model except 6 separate full weeks for Flexible Frequency. Results are milliseconds, shown as median / p95. Bootstrap, mission availability and SOC timetable requests remain independent of prepared records.

| Operation | Integrated PR3 | PR4 |
|---|---:|---:|
| Pilot bootstrap | 49.13 / 56.39 | 52.87 / 62.73 |
| Ordinary board jobs | 18.93 / 20.55 | 20.90 / 23.94 |
| SOC timetable query | 13.44 / 14.92 | 15.06 / 18.94 |
| Ordinary booking and cancellation | 117.10 / 140.13 | 127.10 / 149.53 |
| Number allocation preview | — | 19.70 / 20.28 |
| Fixed preview and preparation | — | 44.11 / 47.48 |
| Flexible preview and preparation | — | 41.88 / 43.95 |
| On Demand preview and preparation | — | 39.33 / 44.21 |
| Concurrent booking/cancellation and staff work | 163.75 / 188.06 | 229.13 / 242.16 |

The concurrent PR3 run paired a booking cycle with a staff timetable read. The PR4 run paired it with an actual proposal write and revalidation. The two workloads show representative concurrency and are not a like-for-like throughput comparison. These short runs did not isolate scheduler and host variation from query overhead. No background generation, polling or pilot-side aggregation was added.

The exact integrated PR3 application database with a dedicated assignment passed additive upgrade, rollback, repeat initialization and SQLite backup verification with foreign keys on and off. Local Chromium screenshots use the isolated staging mode and synthetic records. [Staging-mode screenshots](acmi-04-screenshots)
