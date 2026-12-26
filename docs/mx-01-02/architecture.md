# MX-01 and MX-02 architecture

## Upstream assessment

The baseline is upstream main at `f2881fe`. Human ACARS PIREPs, Otto arrivals and paid system ferries call `va.apply_airframe_movement` within their settlement transaction. ACARS has a PIREP-effects marker and persisted checkpoints. Otto and system flights have durable flight identities and transactional settlement. A separate optional Staff manual-PIREP completion path can move the aircraft without incrementing legacy counters. The new shared movement path includes these explicitly completed reports, using an estimated airborne duration. The movement helper adds measured airborne minutes for ACARS and modeled airborne minutes for system flights. Block time includes ground time. PAC models one cycle per settled movement, including each leg of a multi-leg ferry.

Legacy A-checks use ATA 05 grounding write-ups at 500 airborne hours. Heavy checks use 6,000 airborne hours, a timer and ferries to KCVG, LIMC or VHHH. Used aircraft can have synthetic C-check progress. Legacy heavy completion resets both counters. Clearing a write-up, releasing a booking, returning from AOG or a Staff status edit can otherwise make an aircraft appear available while a separate restriction remains. Booking, Otto, SOC, ACMI and shop ferry checks contain overlapping eligibility rules.

Write-ups use the durable airframe asset ID. AOG cases use registration and follow a rename through the existing cascade. AOG recovery uses parts missions, local repairs and a contractor fallback. Its repair charges and flight-cost overlap reconciliation remain with AOG. Acquisition and delivery initialize new assets, leases have separate eligibility and expiry rules, and disposal can remove a roster entry. A maintenance history must therefore retain its own registration and type snapshots.

SOC protects assigned bookings and Otto flights. Dedicated ACMI assignments additionally protect the asset independently of the booking table. The schedule network can show future services without a tail assignment. Only concrete commitments can exclude a maintenance induction. Work orders can display those conflicts without changing the underlying services. Open PRs #226 and #232 touch schedules or Otto, respectively. This branch uses the merged SOC and Otto contracts on main and has no dependency on those PRs.

Fleet Manager already manages types, airframes and write-ups through Staff Roles. New capability grants use the same server-side catalogue. Maintenance estimates are operational planning data. Flight-level expenses, AOG charges, wet-lease responsibility and treasury accounting stay with their existing settlement services.

## Implementation

The SQLite maintenance ledger stores program definitions, per-check utilization baselines and audit events. Aircraft retain their existing lifetime counters. A check derives elapsed utilization by subtracting its baseline. Legacy A/C hours remain the live compatibility counters so rollback and legacy completion reflect the same actual work. A movement journal keyed by the existing PIREP or system flight ID makes movement application idempotent at the shared boundary.

The provider and facility registry and work orders share the same database. Reservations count against a facility's capacity over an interval. Inducted visits hold their bay until return-to-service approval. Program and facility changes, reservation transitions and return to service serialize through SQLite write transactions. Work orders retain the agreed program revision, scope, facility and provider snapshots. Asset history survives registration transfers and roster removal.

An opt-in database switch selects scheduled maintenance enforcement. Existing legacy A/C cases remain in their original workflow. The new workflow stores estimates alongside orders and records actual work at return to service.

### SQLite records

| Table | Purpose |
| --- | --- |
| `mx_control` | Enforcement switch, initialization date and review revision. |
| `mx_programs` | Default, type and family assignments with revisioned check definitions. Configuration audit events retain the superseded definitions. |
| `mx_baselines` | Stable asset/check keys with elapsed-utilization baselines, calendar anchor, explicit provenance and last completion event. |
| `mx_movements` | Unique settlement identities, actual or modeled airborne hours and arrival times. Indexed by asset and arrival for forecasts. |
| `mx_events` | Maintenance completion, work-order transitions, configuration changes, legacy ferry authorizations and protected adjustments. Historical registration and type are snapshots. |
| `mx_providers` and `mx_facilities` | Provider identity and individual stations with supported capability codes, equipment, capacity and pricing assumptions. |
| `mx_orders` | Stable visit identifier, asset, check, facility, reservation times and lifecycle state. The snapshot retains scope, program revision, provider, estimates, approvals and notes. |

Reservations use half-open time windows. The slot index supports comparisons within a facility and the asset index supports conflict checks and history. An occupied bay is held through approval, including after the scheduled return date has passed.
