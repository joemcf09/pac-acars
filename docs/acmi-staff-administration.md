# ACMI commercial administration

See [ACMI-04A Staff workflows](acmi-04a/implementation.md#staff-operating-instructions) for current branding, lifecycle, coverage, readiness, number policy and SOC preparation.

ACMI PR2 adds **Staff → Company → ACMI Contracts**. The private server setting `acmi_enabled` defaults to false and requires a Boolean true. PAC ships an empty customer catalogue. [ACMI-02A commercial models, activation and phased roadmap](acmi-02a-commercial-model.md) The commercial limits are `acmi_min_rate_cents` and `acmi_max_rate_cents`, with defaults of 900,000 and 1,050,000 cents per block hour. Both settings apply to new proposals and awards. Established terms retain their agreed rates.

## Staff workflow

1. Staff with **Manage ACMI customers** create a customer with an identity code, display name and optional plain-text brand label. The ID and code are permanent. Disabling availability stops new proposals and awards for the customer. Existing commercial records keep their references.
2. Staff prepares a proposal with a UTC effective period, base, eligible fleet types, service and aircraft commitment models, and a payer for each operating cost. A contract can reference an existing PAC livery. The optional route payload-profile value is a commercial reference for later freight integration.
3. Staff defines commercial routes with planned block minutes, then configures each ordered tier for fixed weekday frequencies, flexible ordered commitments or on-demand route authorizations. Enter each tier’s monthly target in whole hours and its rate in USD per block hour. Existing targets with partial hours carry forward unless staff enter a new target. Planned weekly departures are the sum of each frequency multiplied by its selected weekday count. Planned weekly hours use those departures and route block estimates. The contractual performance target is monthly.
4. Staff validate the current revision. Staff with **Award ACMI contracts** confirm the award with a reason. Award sets the initial version and tier and records the actor, reason and UTC time. The award has commercial status only.
5. Staff with **Manage ACMI service tiers** can select a different tier from the same established version and record the reason. A tier change preserves every term of that version. Awards and tier changes leave existing schedules, bookings, fleet inventory and financial records untouched.

### Staff role grants

A CEO with Site Administrator authority can edit positions in **Staff → Company → Roles**. Enable **Inspect ACMI contracts** for read access and select any additional actions the position needs. Each mutation grant requires the inspection grant.

| Grant | Access |
|---|---|
| `company.acmi.view` | Inspect registered customers, contracts, routes, terms and history |
| `company.acmi.drafts.manage` | Create, edit, duplicate and validate drafts |
| `company.acmi.customers.manage` | Create customers and edit metadata and availability |
| `company.acmi.drafts.discard` | Permanently delete unawarded drafts |
| `company.acmi.contracts.award` | Commercially award a draft |
| `company.acmi.tiers.manage` | Change an established contract's service tier |

The default Scheduler position includes ACMI inspection, draft preparation and SOC inspection. On upgrade PAC adds that position when the stable Scheduler ID and the Scheduler title are both available. Existing definitions, including a custom Scheduler position or an intentionally removed Scheduler definition, retain their configured permissions. To give an existing custom Scheduler the ACMI defaults, add **Inspect ACMI contracts** and **Prepare ACMI contract drafts** to that position in Roles. Assign the newly seeded position from Roles where it is needed.

When ACMI is enabled, authorized staff can open **Staff → Company → ACMI Contracts**. Staff whose only management access is ACMI can open **ACMI Contracts** directly from the menu. Schedulers with ACMI inspection can also open it from the Scheduled Operations Center in Ops desk. The Permissions Matrix and effective-access preview list each grant separately. Observer alone has read access. An Observer with independent mutation grants can exercise only the granted actions. Site Administrators have all ACMI capabilities. SOC editing and publication grants are assigned separately.


## Storage and migration

PAC prepares the schema in its existing SQLite startup transaction. The route table is rebuilt once on PR1 databases to make `flight_number` nullable. It keeps the same primary key and references, copies all route rows with historical values intact, and reinstalls the route guards. The migration adds defaulted revision numbers and an append-only draft proposal table. Established terms, tier entitlements, and audit records retain their integrity checks. Repeated startup has no further data conversion.

PR1 drafts are readable even when some setup fields are missing. Editing appends a complete proposal to the draft and retains the original rows until award. Award reconstitutes draft-only data under the original ID in one transaction, preserving the previous proposal revisions and audit rows. Any earlier normalized PR1 draft configuration is archived in the award audit record. The finalized terms begin at version 1. A draft can still be discarded through the original transactional cleanup, which now includes proposal revisions. Established contracts are permanent. Contract revisions and SQLite's write lock prevent competing edits, awards and disposals from taking effect together.

UTC Unix seconds represent effective periods with exclusive ends. Rates use whole US cents. Contract targets, route estimates and weekday windows use whole minutes. No operational flight number is required. Numbers retained from PR1 serve as historical route references only.

## SOC integration

ACMI owns customers, commercial contract identity, dates, eligible types and capacity, authorized routes and frequencies, tiers, targets, rates and cost responsibilities. PR3 adds commercial aircraft commitments. [Aircraft Commitments](acmi-03-aircraft-commitments.md) SOC owns operational service definitions, flight-number policies, rotations, scheduled times, revisions, conflict checking and dated sectors. Existing PAC systems retain authority for operational tail selection, movement, booking, dispatch, communications, PIREPs, maintenance, cargo and accounts.

SOC retains `acmi:<customer_id>` as its typed customer reference and `contract_id` as the reference to the commercial agreement. Previously selected customer references continue to resolve for copy, revision and CSV workflows after customer availability changes. SOC's restricted projections continue to omit customer and contract associations. A typed customer reference or unrelated planning label alone leaves a service eligible for ordinary publication. SOC's central publication validation and commit reject an exact managed contract ID or a reserved managed contract identifier. The check applies with ACMI administration disabled as well. Archived releases and their dated operations retain their existing identities.

### PR3 and PR4

- **PR3** records dedicated commitments against stable asset IDs and exposes indicative Shared Fleet eligibility. Assignment, substitution and release share a writer transaction with the contract revision and audit event. [Fleet protection and staging procedure](acmi-03-aircraft-commitments.md)
- **PR4** needs a traceable link from contract ID, terms version, tier and route requirement to SOC service ID, publication revision and dated sector ID. Use SOC to propose times, numbers and rotations for staff review. Reuse existing number blocks and policies and allow one or more blocks per contract. Propose weekday-specific numbers within assigned blocks, check conflicts and reserved ranges, and protect identities already published or booked. Changes to awarded capacity or tiers should produce reviewable proposals for future flying and preserve booked, in-progress and historical sectors. Compare eligible published departures and indicative hours against the commercial requirements. Dedicated fleet, freight, booking and settlement protections remain prerequisites for operational use.

PR4 adds reserved contract flight-number blocks and staff-only operational preparation using audited SOC drafts. [ACMI operational planning and combined staging acceptance](acmi-04-operational-planning.md)

## Economic integration

The representative A306F profile models 11,400 lb of fuel burn per block hour, $3,000/BH maintenance, $636/BH owned-aircraft capital allocation and $1,250/BH crew. The existing crew model adds $425/BH when modeled block time exceeds eight hours. PAC's dry-lease treatment carries recurring rent separately and retains crew and maintenance costs. Landing, navigation, handling and recognized fuel are separate cost lines. These values are PAC model inputs. Fleet overrides and the existing cost snapshot govern individual operations. [Economic model and calibration](economic-cost-calibration.md)

Persistent aircraft fuel tracks remaining fuel and acquisition value against aircraft identity. Where enabled and eligible, current fuel settlement uses observed OUT/IN fuel and weighted-average acquisition cost. The existing eligibility gates and departure-price fallback still apply. Future ACMI settlement must carry the ownership or lease basis, crew, maintenance, actual uplift and retained fuel inventory, accepted eligible block minutes, and the agreed payer for fuel, landing, handling and navigation. Reconcile only eligible PIREPs through PAC's existing accounting and avoid duplicate ordinary freight revenue. PR2 creates no financial entries or commitments. The Lite policy uses manual tier decisions and has no minimum revenue guarantee. [Aircraft fuel inventory](aircraft-fuel-inventory.md)

Design references [Issue #171](https://github.com/joemcf09/pac-acars/issues/171), [PR #174](https://github.com/joemcf09/pac-acars/pull/174) and [SOC responsibility boundary](https://github.com/joemcf09/pac-acars/issues/171#issuecomment-7918197579).

## Site Administrator feature control

In **Staff → Settings → Site and rules → ACMI Contract Administration**, review the current state
and confirm the requested change. The control is available to active website
sessions with Site Administrator authority. The general settings API and
functional Staff roles give no access to this control. The mutation requires a
same-origin request and a signed token scoped to the current website session.
If another administrator changes the setting first, refresh and confirm the
current state.

The existing private `acmi_enabled` setting defaults to false, including on
installations where the key is absent. This control applies to administration.
Disabling it preserves existing commercial records, bookings, active flights,
cargo and financial records. Where the aircraft commitment and operational
preparation phases are installed, dedicated aircraft, reserved flight numbers,
and approved plans remain protected.

The **Roles → Audit history** records each transition with the acting pilot,
UTC timestamp, and previous and new values. The server prepares the audit entry
in a SQLite write transaction and publishes the settings file with an atomic
replacement. If the audit insert or file save fails, the request reports an error
and the transaction rolls back. If audit commit fails after publication, the
server attempts to restore the previous settings before releasing the write lock
and reports the error. A process interruption between file publication and audit
commit, or a failed restore, can leave the two stores out of sync. If this occurs,
review the current setting, audit history, and server log before retrying.
