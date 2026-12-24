# ACMI commercial agreements and operational roadmap

ACMI-02A extends the commercial administration in [draft PR #202](https://github.com/joemcf09/pac-acars/pull/202) for the [ACMI Lite programme](https://github.com/joemcf09/pac-acars/issues/171). Use **Staff → Company → ACMI Contracts** with the private Boolean `acmi_enabled` setting. Commercial award establishes immutable agreed terms, a tier and an audit entry. Operational activation remains a separate decision.

## Customer relationship

One permanent `customer_id` and unique customer code can support simultaneous or historical agreements with independent routes, capacity, dates, rates and performance. Display names and brand labels can change while associations and history stay tied to the ID. The registry warns on identical names after Unicode normalization, case folding and whitespace normalization. Full Staff can confirm a distinct organization with its own code. Deactivation removes the customer from new selections and blocks new proposals and awards while retaining inspection and existing relationships.

SOC uses `acmi:<customer_id>` for a registered customer and the actual contract ID for a registered agreement. The planner displays the customer name and code. Contract catalogue lookup requires Full Staff or an explicit ACMI inspection grant. An actual contract must belong to the selected customer, including the current customer on a draft. Copy, edit and CSV round trips retain the typed references, including references to deactivated customers. An ordinary free-text planning label stays informational, even when it matches a registered name. Existing charter catalogue references and ordinary contract labels remain supported. SOC Observer views retain commercial redaction.

Future **contract performance** measures individual agreed commitments, eligible sectors, accepted block minutes, cancellations and delivery outcomes. Future **customer satisfaction** aggregates qualifying results by permanent customer ID with an agreed weighting for volume and significance. Each eligible operation should contribute once through its frozen contract and customer IDs, with corrections reversing or replacing the original contribution. Keep historical attribution when a customer is renamed and retain independent performance histories for separate agreements. The weighting, customer progression and renewal policies require separate approval.

## Service and fleet commitments

| Model | Commercial configuration | Future operational authority |
|---|---|---|
| Fixed Timetable | Directed routes, planned minutes, days, departures per selected day and UTC operating windows per tier. One-way, reciprocal and multi-sector services can use those authorized routes. | SOC defines the service and sequence, numbers, times, conflict checks, publication revisions, dated sector identity and cancellation lifecycle. |
| Flexible Frequency | One or more ordered commitments per tier, each with a stable ID, fulfillment unit, count and UTC period. A one-way sector contains one route, a round trip contains reciprocal routes, and a multi-sector sequence contains connected routes in order. | Bounded period obligations, each with its own identities and eligible constituent sectors. SOC may inform advisory rotation planning without creating scheduled alternatives for the obligation. |
| On Demand | Authorized routes per tier, commercial validity, eligible aircraft and compensation. | Explicit Staff release creates an individually identified assignment against frozen commercial terms and approved transportation. |

Each service model can use either fleet commitment. **Dedicated Aircraft** carries an approved quantity of one or two and eligible types. **Shared Fleet** carries eligible types and optional PAC fleet divisions. Existing aircraft availability, maintenance, location, ownership, pilot qualification and reservation systems remain authoritative. Shared commitments carry no permanent aircraft quantity or period-long hold. They may resemble recurring contract charters commercially and use the same ACMI registry and compensation framework.

The existing block-hour limits, monthly performance target, per-tier rate, UTC validity, livery reference and cost responsibilities apply across the models. PR2's fixed weekly projection remains an estimate. Flexible counts describe obligations for their configured period. On-demand routes carry an authorization to prepare assignments. The commercial model uses hourly compensation and manual tier decisions.

PR3 applies commercial commitments to PAC asset identities while flight operations continue through PAC's existing authorities. [Aircraft commitment and fleet protection](acmi-03-aircraft-commitments.md)

### Storage and API

The migration adds `acmi_terms_models`, keyed to an existing terms version. It contains the service and aircraft models, optional operating divisions and restrictions, and tier requirements for Flexible Frequency and On Demand. Triggers protect model records with the existing terms and tier sealing rules. Fixed Timetable continues to use the PR1 route-entitlement rows and requires planned block minutes. The route table accepts null planned minutes for flexible and on-demand routes without an estimate. Migration copies historical duration and number values verbatim. Existing awarded terms receive no backfill. Missing model metadata projects Fixed Timetable and Dedicated Aircraft. Historic draft JSON remains readable. New drafts carry the models in their existing revision documents, and award writes terms, models, the initial tier and the audit event atomically.

Existing columns, route identities, and endpoint paths stay compatible. Shared Fleet projects a null approved dedicated quantity. The legacy contract header retains its required physical column value for compatibility, with no dedicated capacity meaning for a shared agreement. The catalogue and history support bounded pages. Customer lookup, filtering, model fields and duplicate-name confirmation are additive. SQLite backup includes the new table automatically.

### Activation and operational overlap

| Model | Legacy scheduling mode | SOC dated scheduling mode |
|---|---|---|
| Fixed Timetable | Commercial preparation and SOC drafting are available. Operational integration will use SOC's dated lifecycle when authorized. | Future operational release uses an approved SOC publication against a linked eligible contract. |
| Flexible Frequency | Future eligible period obligations can appear alongside legacy scheduled and dynamic routes. | The same obligations can appear alongside dated SOC offers. Ordinary sectors keep separate booking and cancellation identities. |
| On Demand | Future Staff-released assignments can appear independently of dated scheduling. | The same releases can be offered alongside dated SOC sectors. A chosen fixed service uses SOC planning and publication. |

Award leaves the existing mode in place. The central publication guard checks genuine managed contract IDs in both modes and with ACMI administrative access disabled. Overlapping city pairs may be legitimate capacity. Future conflict and deduplication boundaries are operational identities, reservations, and entitlement consumption. Matching a route pair alone does not consume an ordinary scheduled occurrence, job, or contract obligation.

## Downstream implementation

| Phase | Dependency and ownership |
|---|---|
| PR3 · Aircraft commitment | Use actual fleet asset identities and the existing reservation, maintenance and movement rules. Hold dedicated capacity against valid commitments, exclude exclusively committed tails from shared eligibility and reconcile substitutions, grounding, recovery, suspension and expiration. Preserve existing booked and in-progress operations when commitments change. |
| PR4 · Operational generation | Fixed services use SOC service and publication revision IDs plus dated sector IDs. Flexible obligations use contract ID, terms version, tier, commitment ID, period start and fulfillment ordinal. Generate exactly the agreed count, each with its ordered sector identities. Staff releases on-demand assignments by explicit idempotent command. Use the shared number checks for every model. |
| PR5 · Discovery and booking | Present eligible opportunities in Today's Ops as simple pilot-facing cards. Use one transaction for sector or entitlement claim and the existing aircraft reservation. Check location, maintenance, type and qualifications. Avoid offering two claim paths for the same operation. |
| PR6 · Dispatch and cargo | Reuse SimBrief, dispatch, load planning, ACARS and Hoppie. Freeze the commercial, flight and cargo references into booking and release. Keep contract cargo attribution through rebooking, diversion, offload and recovery. Preserve compatibility with #154. |
| PR7 · Performance | Use accepted eligible PIREPs and credited block minutes. Record each sector once, then complete a trip or sequence only after every applicable sector is accepted in order. Separate pilots may fly approved sectors. Preserve in-progress and partial fulfillment history, and expose contract-level inputs for future customer aggregates. |
| PR8 · Settlement | Use the agreed block-hour rate, accepted eligible minutes, actual ownership or lease treatment, crew and maintenance, fuel inventory and agreed cost responsibilities. Reconcile reversals or corrections with existing PIREP reviews and accounting. Track one financial effect per approved settlement identity and exclude overlapping ordinary freight revenue. |

Future staff-authorized aircraft rotations can plan or position eligible tails for a connected sequence through normal fleet and schedule authorities. Execution and claims stay subject to the human booking, release and movement policies.

PR4 adds reserved contract flight-number blocks and staff-only operational preparation using audited SOC drafts. [ACMI operational planning and combined staging acceptance](acmi-04-operational-planning.md)

### Period boundaries and reporting

Daily periods start at 0000Z, weekly periods start Monday at 0000Z, and monthly periods start at 0000Z on the first calendar day. Use half-open intervals. A weekly requirement for one round trip creates one obligation with two ordered sectors. It does not create seven alternative trips.

Proposed downstream policy anchors accepted credit to the original obligation when flights cross a boundary or a PIREP is pending. Period close records unfulfilled, partial and pending states without carrying automatic debt into a new period. In-progress flights keep their booking and operational protections after close, suspension or expiration. Accepted late reviews may reconcile the original obligation. Before PR4, confirm the assignment cutoff for partial first or last periods and the permitted completion window for partly flown trips. Define how staff approve cancellations and handle a pending or rejected PIREP before any replacement sector is made available.

### Number allocation assessment

The shipped scheduled-route catalogue contains 1,078 PAC IDs between PAC1001 and PAC7037. Live and seasonal missions draw from PAC6000–8999. AOG recovery uses PAC8800–8899 and relief uses PAC8900–8999. Urgent requests use PAC9410–9499, and board jobs including ordinary ferries use PAC9600–9999. Automated ferry receipts use an `AF-` identifier. Tour and rotation series reserve individual legs and the current suggestion search starts at 8000. Staff-configured SOC allowed and reserved blocks apply independently by namespace, customer policy and parity alongside route, mission, programme and publication conflict checks.

PAC8400–8499 intersects the live mission and programme allocation space even though the static route catalogue has no entries there. The example blocks require a reviewed allocation, including deployed SOC policy, current missions, programmes and historical releases. This review used checked-in definitions and isolated databases. PR4 should migrate or bind customer-specific number policies to stable customer or contract IDs before using them commercially. A flight number is a display and operational policy value, while stable entity IDs carry linkage. Lease expiry or tier change must preserve published or booked identities.

### Owner decisions before PR3

- Confirm whether dedicated approval always means one or two tails and how staff authorize substitutions, temporary maintenance recovery and safe return to the ordinary fleet.
- Confirm which ownership and aircraft lease classes can satisfy dedicated or shared commitments, including eligibility when multiple commitments compete.
- Confirm which actor authorizes suspension, extension or early release while flights are booked or active. PR4 needs separate agreement on number blocks and period edge cases before offering flights.
