# ACMI commercial administration

ACMI PR2 adds **Staff → Company → ACMI Contracts**. The private server setting `acmi_enabled` defaults to false and requires a Boolean true. PAC ships an empty customer catalogue. The commercial limits are `acmi_min_rate_cents` and `acmi_max_rate_cents`, with defaults of 900,000 and 1,050,000 cents per block hour. Both settings apply to new proposals and awards. Established terms retain their agreed rates.

## Staff workflow

1. Full Staff creates a customer with an identity code, display name and optional plain-text brand label. The ID and code are permanent. Disabling availability stops new proposals and awards for the customer. Existing commercial records keep their references.
2. Staff prepares a proposal with a UTC effective period, base, eligible fleet types, one or two aircraft and a payer for each operating cost. A contract can reference an existing PAC livery. The optional route payload-profile value is a commercial reference for later freight integration.
3. Staff defines commercial routes with planned block minutes, then configures each ordered tier's authorized routes, frequency per selected weekday and UTC operating windows. Each tier has a monthly target and an hourly USD rate. Planned weekly departures are the sum of each frequency multiplied by its selected weekday count. Planned weekly hours use those departures and route block estimates. The contractual performance target is monthly.
4. Staff validates the current revision. Full Staff confirms award with a reason. Award sets the initial version and tier and records the actor, reason and UTC time. The award has commercial status only.
5. Full Staff can select a different tier from the same established version and record the reason. A tier change preserves every term of that version. Awards and tier changes leave existing schedules, bookings, fleet inventory and financial records untouched.

The CEO can delegate `company.acmi.view` and `company.acmi.drafts.manage` through Staff Roles. Draft management requires the view grant and covers creation, editing, duplication and validation. Staff Observer can inspect customers, drafts, established terms, current tiers and proposal history. Observer alone receives no mutation token. Independently granted draft access uses the same role and current-session checks as any other delegate. Existing roles receive no automatic grants. Customer changes, award, draft deletion and established tier changes require Full Staff.

## Storage and migration

PAC prepares the schema in its existing SQLite startup transaction. The route table is rebuilt once on PR1 databases to make `flight_number` nullable. It keeps the same primary key and references, copies all route rows with historical values intact, and reinstalls the route guards. The migration adds defaulted revision numbers and an append-only draft proposal table. Established terms, tier entitlements, and audit records retain their integrity checks. Repeated startup has no further data conversion.

PR1 drafts are readable even when some setup fields are missing. Editing appends a complete proposal to the draft and retains the original rows until award. Award reconstitutes draft-only data under the original ID in one transaction, preserving the previous proposal revisions and audit rows. Any earlier normalized PR1 draft configuration is archived in the award audit record. The finalized terms begin at version 1. A draft can still be discarded through the original transactional cleanup, which now includes proposal revisions. Established contracts are permanent. Contract revisions and SQLite's write lock prevent competing edits, awards and disposals from taking effect together.

UTC Unix seconds represent effective periods with exclusive ends. Rates use whole US cents. Contract targets, route estimates and weekday windows use whole minutes. No operational flight number is required. Numbers retained from PR1 serve as historical route references only.

## SOC integration

ACMI owns customers, commercial contract identity, dates, eligible types and capacity, authorized routes and frequencies, tiers, targets, rates and cost responsibilities. SOC owns operational service definitions, flight-number policies, rotations, scheduled times, revisions, conflict checking and dated sectors. Existing PAC systems retain authority for actual aircraft assignment, movement, booking, dispatch, communications, PIREPs, maintenance, cargo and accounts.

SOC retains `acmi:<customer_id>` as its typed customer reference and `contract_id` as the reference to the commercial agreement. Previously selected customer references continue to resolve for copy, revision and CSV workflows after customer availability changes. SOC's restricted projections continue to omit customer and contract associations. A typed customer reference or unrelated planning label alone leaves a service eligible for ordinary publication. SOC's central publication validation and commit reject an exact managed contract ID or a reserved managed contract identifier. The check applies with ACMI administration disabled as well. Archived releases and their dated operations retain their existing identities.

### PR3 and PR4

- **PR3** needs dedicated aircraft assignment, eligibility and capacity checks, substitution and release, actual availability and movement safeguards, and protection of existing fleet and booking commitments.
- **PR4** needs a traceable link from contract ID, terms version, tier and route requirement to SOC service ID, publication revision and dated sector ID. Use SOC to propose times, numbers and rotations for staff review. Reuse existing number blocks and policies and allow one or more blocks per contract. Propose weekday-specific numbers within assigned blocks, check conflicts and reserved ranges, and protect identities already published or booked. Changes to awarded capacity or tiers should produce reviewable proposals for future flying and preserve booked, in-progress and historical sectors. Compare eligible published departures and indicative hours against the commercial requirements. Dedicated fleet, freight, booking and settlement protections remain prerequisites for operational use.

## Economic integration

The representative A306F profile models 11,400 lb of fuel burn per block hour, $3,000/BH maintenance, $636/BH owned-aircraft capital allocation and $1,250/BH crew. The existing crew model adds $425/BH when modeled block time exceeds eight hours. PAC's dry-lease treatment carries recurring rent separately and retains crew and maintenance costs. Landing, navigation, handling and recognized fuel are separate cost lines. These values are PAC model inputs. Fleet overrides and the existing cost snapshot govern individual operations. [Economic model and calibration](economic-cost-calibration.md)

Persistent aircraft fuel tracks remaining fuel and acquisition value against aircraft identity. Where enabled and eligible, current fuel settlement uses observed OUT/IN fuel and weighted-average acquisition cost. The existing eligibility gates and departure-price fallback still apply. Future ACMI settlement must carry the ownership or lease basis, crew, maintenance, actual uplift and retained fuel inventory, accepted eligible block minutes, and the agreed payer for fuel, landing, handling and navigation. Reconcile only eligible PIREPs through PAC's existing accounting and avoid duplicate ordinary freight revenue. PR2 creates no financial entries or commitments. The Lite policy uses manual tier decisions and has no minimum revenue guarantee. [Aircraft fuel inventory](aircraft-fuel-inventory.md)

Design references [Issue #171](https://github.com/joemcf09/pac-acars/issues/171), [PR #174](https://github.com/joemcf09/pac-acars/pull/174) and [SOC responsibility boundary](https://github.com/joemcf09/pac-acars/issues/171#issuecomment-7918197579).
