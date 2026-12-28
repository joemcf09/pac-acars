# ACMI-04A commercial administration and planning

This phase extends the outbound ACMI Staff Workspace. It builds on [Issue #171](https://github.com/joemcf09/pac-acars/issues/171), [#174](https://github.com/joemcf09/pac-acars/pull/174), [#202](https://github.com/joemcf09/pac-acars/pull/202), [#205](https://github.com/joemcf09/pac-acars/pull/205), [#211](https://github.com/joemcf09/pac-acars/pull/211), [#212](https://github.com/joemcf09/pac-acars/pull/212), [#214](https://github.com/joemcf09/pac-acars/pull/214) and [SOC-03 #223](https://github.com/joemcf09/pac-acars/pull/223). The comparison base includes SOC-03A/B/C, Maintenance and MRO, DC-03/DC-03A and the intervening Otto and Staff changes.

| Requirement | Workflow and authority | Verification |
| --- | --- | --- |
| Customer branding | Customer managers upload or remove a logo in the registry. Shared artwork validation, content-addressed variants and backup support serve the same customer ID. | Logo upload, replacement, removal, access, image proportions and historical ID |
| Legacy crew retirement | An audited startup transaction withdraws unclaimed offers. Discovery, feed generation, Discord promotion and staff photo controls are retired. | Populated migration, rollback, repeat startup, restore, stale claim, cancellation and filing |
| Coverage | Contract inspection projects the selected UTC month, route obligations, flexible evaluation periods, estimated block minutes, approvals and excluded plans. | Synthetic timed, flexible and on-demand preparation |
| Flight numbers | SOC policy governs namespace, parity, reserved ranges and exclusive allocations. Customer preferences seed advisory searches. | Three-digit policy, overlap, confirmed allocation, protected retention and PAC8400–8499 |
| Repeatable planning | Staff can select multiple Advanced drafts, extend an approved window or copy approved flexible inputs into the next period. Each new proposal still requires approval. | Stable sector IDs, duplicate request replay, overlapping preparation, revision and tier review |
| Lifecycle | Staff can suspend, resume, record expiration, terminate and close. Commercial changes use linked drafts and the existing award authority. | Immutable predecessor terms and separately reviewed successor terms |
| Readiness | Contract inspection assesses commercial terms, fleet and maintenance, livery, SOC, preparation and approvals. | Read-only checks under both defaults and with activation unavailable |
| Liveries | Search the existing catalogue by name, variant, simulator, registration or painter. Terms can retain one catalogue ID per eligible type. | Duplicate display names, eligibility and preserved IDs |
| Unified SOC | Fixed plans consume Advanced dated sectors. Flexible plans may reference ordered Basic drafts while retaining fulfillment identities. On Demand may reference a one-time Advanced sector. | All six service and fleet combinations under both defaults, with ordinary publication rejected |

## Staff operating instructions

1. Open **Staff → ACMI Contracts**. Create or inspect a registered customer. Upload a PNG, WebP or JPEG logo. Save once to apply the text and logo changes together. Confirm a distinct organization if the customer name already exists. Set a preferred namespace and first number if the customer has a numbering convention.
2. Choose the commercial service and fleet models. In **Aircraft liveries**, search and select a specific catalogue item for each authorized type. Clear obsolete selections explicitly. The livery library remains the catalogue authority.
3. Award terms using the existing approval workflow. **Operational coverage** distinguishes prepared sectors, approved sectors, published sectors and completed performance. Select another UTC month to review its coverage. Fixed frequency is counted on authorized UTC operating days. Flexible obligations use their daily, weekly or monthly period and ordered sectors. The monthly block-hour target is shown without proration. A partial month or unestimated approved block time has no computed block-hour gap.
4. Use **Allocate number block → Find available blocks**. Select a proposed block, review it, enter a reason and confirm. Suggestions are limited to the searched windows and revalidated in the reservation transaction.
5. For Fixed Timetable, prepare an Advanced draft in SOC. Authorized Staff can open a prepopulated draft with the customer, contract, first route and eligible types. Complete its times, other sectors and numbers in SOC. Select a reciprocal service or several Advanced services in the contract planning form. For Flexible Frequency, prepare the obligation and optionally select its ordered Basic SOC routes. For On Demand, enter the requested window and optionally link an Advanced one-time draft within it.
6. Preview, save and approve plans explicitly. Select **Extend rolling window** on an approved fixed plan or **Use for next period** on an approved flexible plan. Review current draft versions, new dates and capacity. A changed SOC source requires a reviewed proposal or replacement. Before changing tiers, inspect newly eligible routes, stable identities to reprepare, sectors to revise and sectors removed from the tier.
7. Use **Manage lifecycle** for administrative actions. Suspension blocks new preparations and preserves approvals for review. Expiration records a draining status after the exclusive end. Termination retains aircraft and numbers until authorized Staff clear them. Withdraw obsolete plans with a reason and clear their unused SOC drafts and reservations. Operational holders and pending reports can block changes.
8. Propose an extension for contiguous dates, a renewal for a new follow-on term or an amendment for revised terms during the original validity. Award the linked draft separately. Suspend the predecessor before awarding an amendment and reconcile its retained commitments and reservations. The predecessor retains its original terms.

## Legacy partner retirement inventory

| Area | Disposition |
| --- | --- |
| Mission tabs, cards, home links, pilot guides and health counters | Removed crew offer discovery. My Bids, tracking, dispatch and logbook retain the historical crew identity. |
| Job worker, synthetic airline networks, shortage offers, cargo templates and jumpseats | Removed their originating catalogue and generation paths. The worker continues creating ordinary jobs, ferries, live missions and urgent work. |
| Discord and staff settings | Removed crew offer distribution and photo management. Historical landing and takeoff cards can still show locally cached, attributed images. |
| Open offer rows | The startup transaction moves the rows to `retired`. The withdrawal ledger records offer ID, UTC timestamp, previous state and reason. |
| Accepted and recoverable operation | Retains the booking snapshot, operator identity, registration, checkpoint and dispatch data. Cancellation retires the source offer. Filing completes it. A demo filing cannot reopen it. |
| Pending and historical reports, awards, payroll and finance | Existing report-based interpretation remains. The original crew pay, shortage bonus and placement-fee treatment settle retained operations. |
| Interline Bridge, PAC wet leases and other missions | Their offers, permissions, custody and operational paths are retained. |

### PAC8400–8499

The legacy crew generator used the external operator's namespace. PAC8400–8499 remains in the inclusive PAC6000–8999 band used by `va._new_live_id` for ordinary dynamic missions and guarded by SOC. The upstream fixture contains no exact static mission or route ID in PAC8400–8499. The ordinary generator and SOC policy keep the range unavailable independently of private staging assignments. AOG and relief retain their separate bands within the wider PAC range. Staff can use shorter ranges, including three-digit blocks, when SOC policy and retained occupancy allow them.

## Migration and rollback

Startup installs the additive schema and withdraws open offers under the existing SQLite writer lock. The schema records plan withdrawals and links commercial successors. Existing terms, approvals, livery IDs and prepared sectors retain their keys. Shared artwork backup and restore verify normalized files against stored hashes.

For owner staging, take a full SQLite and data backup, stop the staging mission worker and upgrade the isolated copy. Start twice and check the withdrawal ledger against protected bookings, flight reports, wallet, ledger, AWBs and Interline counts. Restart the worker and verify ordinary jobs and scheduled operations.

A software rollback should carry forward the retirement guard and queued-flight compatibility while the old generator stays disabled. Stop the worker during the rollback. Keep the current database and avoid copying whole tables over later activity. Older code may try to recreate or reopen retired offers and is rejected by the database guards. Keep a pre-change backup for isolated validation and recovery. Replacing the current database with it after independent writes would lose those writes. Preserve the new commercial, preparation and artwork records for forward recovery.

## Owner staging acceptance

- Check full Staff, delegated Staff, Observer and ordinary pilot permissions with ACMI administration enabled and disabled.
- Walk through synthetic DHL Express, Polar Air Cargo and USTRANSCOM agreements at desktop and narrow widths. Compare projected coverage with awarded terms and retained preparation.
- Compare the withdrawal ledger against source open offers. Confirm stale offers fail and protected legacy operations can be filed or cancelled.
- Verify numbers against actual staging policy. Exercise the managed publication guard under both SOC defaults and the existing cutover controls.
- Verify restored records, cargo custody and aircraft restrictions before making a merge or deployment decision.

## Subsequent work

ACMI-05 and later phases own pilot-facing sector discovery and booking, dispatch release and ACARS activation, protected aircraft execution and positioning, customer freight allocation, accepted-PIREP contribution accounting and recognized settlement. Revenue guarantees, automatic tier decisions, satisfaction scoring, tender automation and Otto execution require separate design and approval.
