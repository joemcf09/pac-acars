# DC-07D configurable warehouse pressure

[Draft PR #293](https://github.com/joemcf09/pac-acars/pull/293) · [Staff and owner guide](operations.md) · [Validation and acceptance](validation.md) · [Proposed PAC Roadmap entry](roadmap.md)

Production reported that several warehouses reached the 250% native admission ceiling after DC-07A and DC-07B. Staff can now preview and assign stronger tapers while holding commercial demand and custody rules constant. **Legacy soft capacity remains the fallback after upgrade.** Deployment itself changes no profile assignment or Feature Management setting.

## Architecture

Staff changes use the existing versioned Cargo Demand Management audit and its explicit Save and Discard actions. The active audit snapshot stores custom profiles and assignments separately from the airport capacity overrides. The existing roles and confirmation token control writes. Concurrent edits use the same configuration revision checks. No schema migration is required.

Resolution follows the explicit airport override, its existing PAC hub or other-station classification, the network default, and the legacy fallback. The runtime reads opened-hub membership once per configuration snapshot when group profiles are assigned. The stocking loop resolves the curve once for each ordinary origin. Planned stocking checks the resolved configuration through its existing revalidation and retries. Committed batches and their receipts remain durable if a profile changes mid-window.

Production still requires Unified Persistent Cargo, simplified daily scheduled demand, and the explicit **Soft warehouse capacity** control. Hard mode retains saved profiles and uses the established hard admission limits. When Feature Management has no saved choice, the old experiment is available only with both existing staging flags. An explicit feature choice takes precedence in staging and production. Production profiles and staging experiment curves occupy separate keys.

## Pressure curves

All values below are percentages of otherwise eligible generation.

| Occupancy | Legacy soft capacity | Balanced hub | Controlled outstation |
|---:|---:|---:|---:|
| 0 | 100 | 100 | 100 |
| 50 | 100 | 100 | 100 |
| 60 | 100 | 100 | 100 |
| 70 | 100 | 100 | 95 |
| 85 | 90 | 90 | 75 |
| 100 | 75 | 75 | 50 |
| 125 | 55 | 30 | 20 |
| 150 | 35 | 12 | 8 |
| 175 | 20 | 4.8 | 3 |
| 200 | 10 | 1.92 | 1 |
| 225 | 5 | 0.77 | 0.25 |
| 250 | 0 | 0 | 0 |

The legacy evaluator keeps its original knots and exact interpolation, including the values interpolated at 60% and 225%. All profiles interpolate linearly. These are proposed simulation values. The profile editor shows the start of taper, the 100% modeled-capacity marker, and the final ceiling.

![Legacy and proposed generation factors by warehouse occupancy](pressure-curves.png)

## Admission and accounting

1. PAC calculates the ordinary market target using the published opportunities, saved deterministic daily roll and existing demand multipliers.
2. Existing eligible ready and committed freight establishes the initial daily inventory credit. The base daily allowance and amounts already generated stay in the ledger.
3. At the next eligible window, the existing calculation applies the curve to the base allowance and subtracts the recorded daily consumption. Current eligible inventory can further limit the amount. The origin warehouse also has shared headroom up to the curve's total ceiling.
4. Existing strategic targets and region shares remain the starting point of strategic planning. The established queue and downstream transfer factors still apply. The source warehouse factor restricts how much eligible strategic freight enters the shed.
5. The existing proportional ordinary and strategic allocation and whole-AWB fit checks determine which tenders actually fit. A displayed estimate cannot guarantee space for a particular AWB.

A tighter curve cannot reset the day's credit. With the same target and inventory, a later window may admit more if stock leaves and the factor increases. Above the selected ceiling, existing shipments keep their identity, deadlines, reservations and custody. Departures, legitimate inbound commitments and established expiration and rollover continue. Warehouse fees, transfers, packing, tariffs, settlement and departure-backed generation follow their established rules.

## Visibility and preview

Warehouse stock and Demand Explorer show modeled capacity, recorded physical stock, projected occupancy, weight counted for native admission, profile and assignment source, total ceiling, additional overflow and remaining native headroom. Demand Explorer shows the unchanged market target, ordinary allowance before and after pressure, prior admissions, and separate current pressure and headroom restrictions. The last stocking result identifies strategic allocation, source pressure, transfer pressure and queue pressure. Tender evidence shows recorded packing and whole-AWB limitations.

The preview takes one read-only snapshot, resolves inventory per origin, and returns 25 airports per page. It estimates remaining ordinary admission for markets the worker has visited in the current UTC day. Airports with no saved daily ledger show their generation factor and ceiling without an allowance estimate. Proposed totals assume production soft admission is enabled and use existing modeled capacity. A profile save may only affect later, uncommitted work. Previewing leaves freight, reservations and saved profiles alone.
