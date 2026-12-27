# Warehouse infrastructure and technical-stop custody

The [DC-03A reconciliation](warehouse.md) established why comparing the waiting shelf with physical custody can produce different percentages. Both figures can be correct for their own custody scope. The original paired observations still need a timestamped source snapshot. Capacity overrides are an operator choice after reconciliation. An overcapacity shed still reports more than 100%.

## Airport overrides

Open **Staff → Cargo & Commercial → Cargo Demand Management → Airport overrides**. Add or edit an ICAO override, mix inherited and explicit values, and save the draft through the existing audited confirmation workflow.

- **Physical warehouse capacity** is the modeled storage allocation at that station. Enter a whole number from 1 to 20,000,000 lb or choose **Inherit capacity**. This preserves the original hub defaults of 900,000 lb at KCVG, 600,000 lb at each other original PAC hub and 250,000 lb at ordinary stations. The existing hub catalogue continues to supply its fallback for additional hubs. Capacity changes affect both cargo modes.
- **Native admission ceiling** is a percentage of effective capacity. In Unified cargo, the lower of the saved network ceiling and the airport ceiling applies. Legacy keeps its 85% shelf embargo. With an explicit capacity override, a new whole Legacy order must also fit below that effective embargo. Legacy inherited stocking retains its existing shipment-count behavior.
- **Intermediate warehouse pressure influence** ranges from 0% to 100%. Inherit is 100%. The adjusted factor equals 1 minus the configured influence fraction times the gap between 1 and the original factor. The original factor uses conservative admission inventory, effective capacity and the Unified admission ceiling. Influence applies only to air-connection tender rates. Origin-pressure taper, origin admission, regional participation, commercial endpoint factors, routing, equipment, whole-AWB packing and the worker’s tender portfolio remain in force.
- A reduction can trigger a server-calculated confirmation warning showing current weight, projected occupancy and the prospective native ceiling. The reduction leaves existing cargo, reservations, tariffs, deadlines and inbound commitments intact. Existing cargo can exceed a reduced capacity.

The airport editor shows inherited, saved and draft capacity. Demand Explorer compares saved and draft capacity and admission inventory, raw and adjusted intermediate pressure, queue taper, baseline and established rates, published and completed service, portfolio inclusion, compatible lift and the worker limit. Use the same date and fixture for both sides. The preview is a rate estimate. Actual admitted AWBs still depend on the worker’s draw, available headroom and final fit checks.

### Isolated operator evaluation

These figures are proposed simulated PAC allocations for staging. They do not describe actual airport storage totals.

| Airport | Current inherited lb | Proposed evaluation lb | Intermediate influence to evaluate |
| --- | ---: | ---: | --- |
| KCVG | 900,000 | 1,500,000 | Inherit |
| PANC | 600,000 | 1,500,000 | 25% |
| VHHH | 600,000 | 1,200,000 | Inherit |
| LIMC | 600,000 | 1,000,000 | Inherit |
| OMDW | 600,000 | 1,000,000 | Inherit |
| KMIA | 600,000 | 900,000 | Inherit |
| EDDP | 250,000 | 750,000 | Inherit |
| KLAX | 250,000 | 600,000 | Inherit |
| EBLG | 250,000 | 600,000 | Inherit |
| PHNL | 250,000 | 500,000 | 25% |

Start the combined comparison with PANC, PHNL and VHHH and inherited native ceilings everywhere. Leave the other proposed amounts for individual evaluation. Evaluate differences against a verified inventory snapshot and available services before making an operational choice.

### Capacity consumers

| Consumer | Quantity and configuration |
| --- | --- |
| Pilot Cargo Operations, Staff warehouse and financial views | Physical custody and configured modeled storage, with separate conservative admission, onboard and projected inbound quantities. |
| Mission shed badges and legacy overview | The badges use the existing mode-specific reporting path. Unified displays physical occupancy. Legacy badges reflect the Legacy shelf embargo. Both use the effective capacity. |
| Native stocking and Legacy route and season top-ups | Effective capacity under the existing mode-specific admission rules. The worker reads one saved configuration within its transaction. |
| Unified pressure, Demand Explorer and recommendations | The same configured capacity and conservative inventory. Draft comparisons are isolated in memory. |
| Otto Dispatch, Priorities, and commercial planning | The configured physical capacity, existing native ceiling and retained freight appear as operational context and preserve aircraft, custody and settlement checks. |
| Calibration and offline diagnostic tools | Calibration uses its scenario configuration. The separate historical capacity baseline and replay tools keep explicit inherited-capacity assumptions for like-for-like offline comparison. |

## Through cargo

A released Otto commercial itinerary assigns an unload sector to each whole AWB. A technical arrival with onward retention records the AWB’s movement and atomically transfers its reservation to a contiguous continuation on the same aircraft. During turnaround, the stock view requires both that AWB’s recorded technical arrival and the continuation’s predecessor audit link, same airframe asset, station and current reservation. During settlement it uses the modeled arrival and reviewed next-sector manifest and asset. This proof also works for existing Otto records that contain these events.

Verified onboard weight remains booked, appears separately in tracking and is excluded from physical storage. On the ground, the same weight remains part of conservative Unified admission. When an aircraft departs, the destination inbound bucket remains distinct. A technical-stop projection represents a planning commitment. Bookings on unrelated aircraft never qualify as custody continuity. Where the aircraft identity or location cannot be reconciled, physical reporting falls back to recorded custody.

A terminal AWB delivery leaves warehouse inventory. Unloaded intermediate AWBs remain tracked at the station. Partial loads work by assigning whole AWBs or already supported split consignments to their respective unload sectors. A cancelled committed continuation uses the existing release and movement audit to return freight to the shelf, which can legitimately leave the airport over capacity. A failed onward reservation rolls back together with the previous settlement, and a recoverable queued operation keeps its reservation.

Human Legacy or SOC bookings and separate scheduled Otto releases retain their existing conservative custody rules. ACARS corroborates airborne cargo but does not verify a same-aircraft ground transfer. A bounded follow-on for human and partner through cargo would need a verifiable unload or retain event linked to the exact asset, AWB or supported split, and next operation. Interline contract, movement and tariff recognition continue to use the existing ledger.
