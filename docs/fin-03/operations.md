# Activation and rollback

## Staff workflow

1. Open **Management → Fleet & maintenance → Fleet types → Fleet economics**. Filter by type, sort by cost and compare effective rates with the proposed reference. The effective column distinguishes inherited reference values from pre-existing Staff settings and prospective overrides.
2. Select **Preview fleet reference**. Review the representative flight and expand **Changed profiles** to inspect every type's transition before activating. Distance, payload, fuel price and sample revenue are editable preview inputs. The preview is a straight comparison and does not reserve cargo or a tail.
3. The airline owner enters a reason and applies the reference to future releases. Before this step, an empty or migrated database remains on the existing model. Existing type values entered through the older editor take precedence where present. Review any deliberately high or low existing values before approval.
4. **Review** on a type lets an authorized Fleet Types manager set owned/dry/maintenance/crew rates as a prospective revision. Blank fields inherit. **Use reference rates** stages the recommended values explicitly, including for a field with an existing older override. The older saved values are retained for rollback. An added type without published reference data needs both an owned and a dry rate to enter the new model.
5. In **Airframes**, use **Costs** for an existing owned or dry-leased aircraft. A blank contractual allocation restores inheritance. The per-airframe revision follows the immutable asset ID and applies when the type and ownership match. Monthly contract payments and terms retain their separate accounting.
6. Look for **Ownership unresolved**. Missing or unrecognized values use the pre-existing calculation. Verify title/lease evidence with the owner before recording a recognized designation through the fleet's authorized records workflow. The preview and activation do not infer ownership from registrations, lease quotes, retirement, or inactivity. Legacy wet-contract compatibility remains separate from the new reference model.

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

The captures use an isolated database with synthetic ownership and dry-lease terms.
