# Activation and rollback

## Staff workflow

1. Open **Management → Fleet & maintenance → Airframes**. Filter **Ownership status** to **Unclassified**. Select one or more aircraft, choose **Classify selected**, record the reason and source, then review and confirm the changes. Each aircraft is audited by stable asset ID. Manual registrations require ownership.
2. In **Fleet types → Fleet economics**, filter by type and compare inherited reference values, older Staff settings and newer overrides. Select **Preview fleet reference**. Adjust distance, payload, fuel price and sample revenue and expand **Changed profiles** to review the transition for each type.
3. The airline owner enters a reason and applies the reviewed reference to future releases. The preview reports eligible, legacy and unresolved coverage. Zero eligible tails block activation. Partial coverage requires the owner to accept the disclosed impact explicitly.
4. **Review** on a type lets an authorized Fleet Types manager set owned/dry/maintenance/crew rates as a prospective revision. Blank fields inherit. **Use reference rates** stages the recommended values explicitly, including for a field with an existing older override. The older saved values are retained for rollback. An added type without published reference data needs both an owned and a dry rate to enter the new model.
5. In **Airframes**, use **Costs** for an existing owned or dry-leased aircraft. A blank contractual allocation restores inheritance. The per-airframe revision follows the immutable asset ID and applies when the type and ownership match. Monthly contract payments and terms retain their separate accounting.
6. Only the airline owner can register the billing details of an existing dry lease through classification or manual registration. Enter a unique agreement and tail reference, lessor, contractual monthly rent and the next unpaid due date in UTC. The existing Fleet Market scheduler posts the future monthly payments. Registration itself makes no cash posting. Use Fleet Market for a new lease or changes to an existing contract. Historical wet contracts retain their existing treatment.

Ownership and activation are independently audited. Restoring an expense revision does not undo an ownership decision or a signed contract. Review any such correction through the fleet contract workflow.

## Rollback

Choose a prior revision in **Restore revision**, preview it, enter a reason and apply. Revision 0 restores the existing calculation for future releases. Rollback creates a new audit row and retains the earlier snapshots. An already committed Otto release, booking or signed ferry quote keeps the applicable terms recorded when released. Do not restore a whole backup as a configuration rollback.

There is no destructive schema migration or database rewrite. The revision is stored and audited in the existing SQLite Staff audit table and therefore included in the existing database backup. Confirm restart persistence, a stale-preview conflict and ticket/quote retries on an isolated staging copy. Flight ledger and wallet accounting remain idempotent on settlement replay.

## Isolated acceptance

- Keep staging outbound Interline, Hoppie, Discord and email disconnected. Use synthetic records or a separately authorized sanitized staging copy. Capture the staging code revision and pre-activation ledger/report totals.
- Verify positive, losing and empty releases. Exercise owned, dry-leased, missing ownership and a legacy commitment. Verify release review, Dispatch Priorities and Staff Finance agree on any recorded direct and allocated figures.
- Complete one human booking and one Otto commercial sector using equivalent plans. Compare freight revenue, delivered payload, planned and actual fuel, direct cost, allocated result, payroll and treasury. Complete the existing ferry flow and retry its receipt. Confirm there is no new lease, ownership or uplift debit linked to an individual flight.
- Advance through a due monthly dry rent and an MRO approval or AOG overlap. Verify company ledger, aircraft availability and existing reconciliation. Publish a draft investor statement against staging only and verify the scope of any period spanning activation.
- Roll back and complete a previously committed release. Compare historical counts, stored financial records, issued statements and the retained term versions before and after.
- Validate the final draft head after #237 and #238 merge, including full backend and Chromium checks, Linux and Windows candidate packages and the owner's staging acceptance. Production activation is a separate owner action after reviewing the matched economic evidence.

## Chromium captures

| Fleet Types | Airframes |
| --- | --- |
| [Upstream view](screenshots/fleet-types-before.jpg) | [Upstream view](screenshots/airframes-before.jpg) |
| [Current comparison](screenshots/fleet-types-after.jpg) | [Effective dry-lease override](screenshots/airframes-after.jpg) |
| [Fleet reference preview](screenshots/fleet-reference-preview.jpg) | |

The captures use isolated databases with synthetic ownership and dry-lease terms. The corrective review also includes the [bulk classification preview](screenshots/airframe-ownership-review.jpg), the [pre-addendum Otto itinerary](screenshots/otto-itinerary-before.jpg) and the [revised Otto itinerary and release summary](screenshots/otto-itinerary-after.jpg). Both itinerary captures use the same Brisbane-to-Hong Kong positioning fixture.
