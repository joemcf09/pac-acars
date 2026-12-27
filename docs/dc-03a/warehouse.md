# Warehouse inventory reconciliation

Legacy stock admission measures `AT_STATION` and `HELD_AT_STATION` at the recorded station, including reserved stock in those states. It uses the fixed 85% embargo. Unified admission calls `warehouses.admission_inventory`, which also counts `BOOKED` cargo until carriage is known from Otto's durable state. It uses the configured native admission ceiling. Staff financial reporting used physical custody with one decimal place. Staff Cargo Stock and the pilot shed cards both selected waiting or physical inventory according to the feature switch, then used whole percentages. Staff Stock covered configured stock stations. The pilot cards showed at most eight and an overview request could initiate the existing stock cycle before reading, with some data read in separate transactions.

The paired observations alone cannot establish a single cause. The same snapshot and mode on upstream main produced the same underlying occupancy for the two shared shed readers. A comparison of waiting-only and physical custody, across modes or endpoints, reproduced the scale and direction of all five reported pairs with booked stock. Different timestamps, station lists, thresholds and rounding can also affect comparisons. No timestamped source snapshot or cache trace was available. The source review found neither a duplicated movement join nor a kg-to-lb conversion in the occupancy calculations. A movement row never contributes additional warehouse weight. Browser tab snapshots refresh on request, so readings taken at different times can still change as custody changes.

| Airport | Reported Staff / pilot | Physical capacity | Fixture waiting-only / physical | Same-snapshot Staff / pilot after |
| --- | ---: | ---: | ---: | ---: |
| PANC | 18% / 364% | 600,000 lb | 18% / 364% | 364.5% / 364.5% |
| LIMC | 33% / 291% | 600,000 lb | 33% / 291% | 291% / 291% |
| KLAX | 39% / 225% | 250,000 lb | 39% / 225% | 225% / 225% |
| HAAB | 31% / 181% | 250,000 lb | 31% / 181% | 181% / 181% |
| EDDP | 81% / 118% | 250,000 lb | 81% / 118% | 118% / 118% |

The isolated fixture deliberately adds 3,000 lb at PANC after seeding the ratio, including a claimed AWB and a diverted transfer. It adds another 5,000 lb committed inbound and moves it through Otto departure and arrival. It inserts a withdrawn AWB at each station and a second movement observation for the transfer. The fixture weights illustrate custody rules and do not estimate production inventory.

## Reading the snapshot

| Measure | Source and interpretation |
| --- | --- |
| Physical custody | One gross-weight sum over AWB rows with `AT_STATION`, `HELD_AT_STATION` or `BOOKED` custody, including locally recorded Interline freight. Otto `Enroute` cargo is inbound only. Otto `Settling` cargo is physically at its arrival airport. Human cargo without a durable custody change remains at its last recorded station for stock planning. Shipment Tracking also identifies manifests with current airborne ACARS evidence. |
| Waiting / unclaimed freight | Unreserved shelf freight, including intermediate and held cargo. The unclaimed subset also excludes live pilot claims. It is a station-level measure. Service, security, custody, aircraft fit and other booking eligibility still decide pickup. |
| Reserved, transfer and overdue | Reserved cargo and freight awaiting settlement occupy physical space. Transfer freight is part of waiting stock where the current airport differs from the original origin. Overdue waiting AWBs use the retained customer deadline, prioritizing the original order event over metadata. These are overlapping operational labels, so the table does not add them to waiting or physical inventory. |
| Committed and airborne inbound | Current human or Otto destination commitments from the retained AWBs, plus modeled Otto enroute custody. Same-station commitments and cargo already at the arrival shed do not increase projected occupancy. An AWB can be on hand at its origin and inbound to another airport. Only physical custody is additive across the network. |
| Capacity, occupancy and projected occupancy | Physical capacity is the existing hub or station capacity. Occupancy is physical pounds divided by that capacity. Projected occupancy adds destination inbound pounds. Present and projected figures can exceed 100%. |
| Native ceiling and headroom | Headroom is the configured Unified native ceiling minus the authoritative Unified admission occupancy, or the Legacy embargo threshold minus the exact Legacy admission quantity. Negative headroom displays as zero. Outstanding inbound is shown separately from admission. Inherited limits, active reservations and stock generation are preserved. The addendum permits prospective capacity overrides. |

Native generation, recommendations and Demand Explorer still use the existing admission and demand services. The Staff snapshot and Otto Priorities now obtain destination inbound pounds from retained AWBs, correcting the prior Priorities use of a flight payload sum for enroute freight. No stock or allocation mutation was needed for the display discrepancy. Actual Otto and human allocation still use existing manifest, reservation, customer, Interline, deadline, aircraft and maintenance checks. Cargo economics and the company ledger do not consume displayed warehouse percentages.

Repeat the comparison on any authorized sanitized snapshot with a fixed feature mode and worker paused. Export the full station dataset from both readers, preserving timestamps and station filters, then compare physical pounds, capacity, occupancy, waiting pounds and inbound pounds by ICAO. Review unmatched or changed custody in the AWB and movement ledgers before drawing conclusions from UI percentages.

The [infrastructure addendum](infrastructure.md) separates verified retained onboard weight from physical occupancy and documents the authoritative capacity consumers.
