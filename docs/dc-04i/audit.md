# DC-04I audit

The comparison starts from upstream `1a63c8a`, the merged PR #247. The retained evidence comes from the two corrected 32-day runs in [Scenario B](../otto-rot-01/scenario-b-commercial-correction.md). Receipts were matched to actual VHHH departures and KCVG `FLIGHT_ARRIVAL` events by AWB and flight ID.

| Retained observation | Seed 231 | Seed 946 |
| --- | ---: | ---: |
| KCVG-final receipts, lb | 2,964,592 | 3,076,339 |
| KCVG-final ordinary receipts, lb | 2,941,351 | 3,067,589 |
| KCVG-final delivered late, lb | 1,701,548 | 1,681,356 |
| Already overdue at VHHH departure, among late pounds | 1,585,021 | 1,468,957 |
| Median VHHH dwell before departure, late AWBs | 95 h | 93.5 h |
| VHHH block-out to KCVG arrival, including 90 min at PANC | 18 h 14 min | 18 h 14 min |
| PANC–VHHH payload with KCVG commercial origin and VHHH final, lb | 136,559 | 58,975 |
| PANC–VHHH payload with PANC commercial origin and Asian final, lb | 192,105 | 151,289 |
| PANC–VHHH payload with PABE commercial origin and VHHH final, lb | 9,818 | 11,535 |

## Backhaul and destination allocation

The merged history logic counts completed commercial spans in either direction. The scenario makes outbound PANC technical and return PANC commercial. A KCVG–VHHH customer shipment therefore needs two commercial loading decisions on the return. The retained through arrivals show the route can work. Most KCVG return cargo terminated in Alaska, while the Asia-bound manifests cited above contained ordinary cargo only. The DC-04 directional factor is 0.60 North America to Asia and 1.20 in reverse. Anchorage's 0.35 local factor applies when it is a final or origin market, and the replay sets VHHH final participation at 10%. The retained tariffs use legacy rates when a calibrated reverse proxy is unavailable. The [DC-04 calibration](../dc-04/calibration.md) does not establish route-specific reverse volume. The old trace retained VHHH receipts and AWBs that moved on a rotation. It cannot count the reverse candidates that never boarded.

KCVG's concentration is overwhelmingly ordinary demand. The rotation is Scenario B's only dedicated mainland commercial unload. `cargo_supply.tender_rate` scales a 135,000 lb nominal profile by observed frequency. The direct KCVG market and feeder markets can each reuse the same initial commercial span and its completed frequency. Warehouse and queue pressure cut demand after it builds up, but they do not apportion the same service uplift across the markets that depend on it. `ordinary_export_credit` then deducts expected ordinary intake from the shared regional floor. A strategic adjustment to destination weights alone would affect very few of these receipts. Existing market weights, gateway preferences, and regional caps still matter when additional bona fide alternatives exist.

## Delivery clocks and release priority

Every late KCVG arrival was also late by the original receipt deadline and actual flight arrival. All had recorded service windows of 72, 84 or 96 hours. Most late pounds had already missed the promise when the rotation left VHHH. The dispatch sort processes earliest deadlines ahead of later ones even if the former cannot make the current commercial arrival. Most departures had more eligible supply than would fit into whole AWBs and available loading positions. This is an origin dwell and service capacity problem. Separately, newly issued promises are computed from the commodity service class plus jitter and a fixed connection allowance, with no check against the physical route duration or rotation ground time.

## PAC1002

The reported live KCVG–KONT preliminary sheet showed 16 rejected AWBs and one 11,326 lb KAFW offer against 111,000 lb payload room. No owner-authorized staging snapshot was available in the workspace. The rejected AWB IDs, weights, routes and exact reasons remain unverified. `cargo_network.eligible_sector` preserves an existing viable path and has fallback logic for stale onward paths. The fallback currently checks reachability alone, while automatic loading then separately rejects inferred backtracking. The manual offers can therefore disagree with automatic selection. `app.py` returned all exclusions in a field rendered as manifest review, even for normal routing exclusions. Use a synthetic schedule-change fixture to test route viability, custody and release parity without attributing its outcome to the 16 actual records.

## Fleet continuity

Both original long runs used two B747-8Fs alternating on a 38 h 58 min cycle. Both tails reached the 500-hour A-check requirement after 16 turns each. The fixture stopped assigning aircraft after day 32 rather than simulating authorized maintenance return. Two tails cover the planned cadence before checks. Sustained daily operations also require maintenance clearance or another serviceable aircraft to cover outages. The cycle and measured ground time provide a scheduling requirement, not evidence of a particular available live fleet.

## Warehouse reconciliation

LIMC, HAAB, KONT, KSJC, EGKK and YBBN require a consistent, authorized database snapshot for a live finding. The retained Scenario B archive does not contain their row-level inventory or the running worker heartbeat. A gap between reported physical pounds and available pounds can include forwarder-owned freight awaiting pickup, valid manifests, pilot claims and arrived but unsettled cargo. The admission figure can also retain a conservative allowance for verified aboard freight. Terminal delivered and withdrawn rows are historical and consume no warehouse capacity. An unmatched booking is a review item. Its absence from the current manifest is insufficient evidence to release the freight.

Two accounting mismatches are reproducible in isolated fixtures. A native or contracted AWB awaiting its Interline partner remains physically at the gateway until the partner accepts custody. The warehouse aggregation omitted it. The technical-stop custody join recognized a human flight report, but Otto arrival movements have an operation ID and no human report ID. It therefore counted some verified retained freight as physical shelf occupancy. The correction uses the original completed operation and custody event. The conservative admission policy still protects the shed if the rotation is interrupted. The partner correction can reduce valid headroom by the physically present weight. Neither correction alters a booking, freezes a new commercial term or moves an AWB.

On an authorized isolated snapshot, use `python tools/cargo_inventory_audit.py /path/to/logbook.db --as-of 2026-12-29T00:00:00Z --settings /path/to/sanitized-settings.json`. The utility opens SQLite read-only. It groups custody states, reports discrepancies, shows durable worker status and inventories the overdue candidates that already qualify under the existing rollover rule. The running Staff Cargo Demand Management status supplies process-local heartbeat and last attempt. The existing worker visits up to 32 origins per half-hour cycle and rotates by slot over eligible published origin markets. Receipt and withdrawal activity measures observed work. Zero events at a station can also mean no stock was eligible during that window. If a matching authorized snapshot becomes available, compare the physical and admission figures to the exclusive states, examine unmatched bookings against active manifests, and verify terminal AWBs have left the admission balance before considering lifecycle changes.

## Staff staging and roadmap

Stage the draft in an isolated copy. Existing feature controls and saved airport strategies apply. Verify a Basic, dated and mixed rotation, and verify that the technical PANC sector earns no local service credit. Compare the KCVG and KLAX final markets in Demand Explorer, select the same cargo for human and Otto release, and check the expandable route exclusions in the preliminary loadsheet. Review KCVG final delivery, expiry, current overdue stock and reserved weight in separate fields. Copy the same warehouse snapshot before running a matched read at the six named airports. The deployment decision remains with the owner.

The connected GitHub account returned no accessible projects under `joemcf09`. Proposed PAC Roadmap entry: **DC-04I — Commercial network balance and cargo delivery performance**. Acceptance evidence should link the demand and routing regressions, the two matched 32-day runs, the 90-day coverage matrix, the settlement reconciliation, and the outstanding authorized staging checks for PAC1002 and station inventory. Record maintenance continuity and return-market economics as operational limitations. Mark staging verification and owner release decisions separately from implementation.

The checked-in PAC1002 route is approximately 1,607 nm. PAC1087 provides KONT–KAFW commercial reachability, approximately 1,016 nm. KCVG–KAFW is approximately 713 nm, so that particular diversion is 3.68 times the direct distance and moves freight farther from its final airport on the first flight. An unassigned, inferred detour fails the shared detour check. The live offer could differ if its recorded path, contractual ownership or custody differs. The synthetic stale-route test gives both operators the same unreserved AWB and current routes, verifies both reject the detour and then verifies both accept an eligible forward replacement without changing the AWB data. A Chromium fixture verifies grouping and individual destinations on the preliminary loadsheet.

The checked-in widebody catalogue permits a common 747-8F type across VHHH–PANC–KCVG and VHHH–PANC–KONT. PANC–KLAX and KLAX–PANC currently list A300, 757, 767 and MD-11 variants and have no aircraft type in common with the checked-in VHHH–PANC 777F and 747-8F choices. An isolated KLAX sensitivity explicitly records that equipment qualification change. Only the KONT counterpart represents an eligible second 747-8F rotation in this catalogue.

## Cargo Operations counts and expanded custody review

The compatibility endpoint `/api/cargo/stations` reports non-withdrawn shipment records. It includes live holds and historical deliveries, so it cannot answer how many AWBs the currently filtered table contains. The workspace requests a station count grouped from the same shipment predicates and database snapshot as its table. Availability, destination, search, tracking status and the older-deliveries option apply the same way to both. A selected station constrains the table, not the other station options. Empty catalogue airports are available to authorized administrators when Unified Persistent Cargo is enabled. The existing management action still verifies the same owner role, confirmation token, protected-custody checks and audit receipt.

The expandable station inventory shows available warehouse cargo, pilot claims, booked stock, retained aircraft loads, in-transit AWBs, unsettled arrivals, partner handoffs, unresolved records and historical shipments. Lists count AWBs and show each original commercial origin and destination. Staff can inspect the original AWB. Aged manifest-owned freight remains booked. Freight without a current matching manifest is visible for review and keeps its existing protections. A confirmed, currently observed airborne human flight is excluded from physical station occupancy. Its recorded reservation still contributes to conservative admission pressure until the normal lifecycle releases custody. SOC technical-stop custody follows the exact same-tail retained arrival even after the next booking takes ownership. A pending Otto settlement remains held at the arrival station and unavailable for selection, and a completed settlement cannot retain a phantom occupied origin record.

The production figures supplied for these stations establish gaps only. Without an authorized synchronized snapshot, those gaps cannot be assigned to individual AWBs or classified as stale bookings.

| Station | Reported waiting lb | Reported physical lb | Difference lb |
| --- | ---: | ---: | ---: |
| LIMC | 96,512 | 1,608,288 | 1,511,776 |
| HAAB | 73,780 | 453,280 | 379,500 |
| KONT | 182,720 | 331,680 | 148,960 |
| KSJC | 0 | 317,000 | 317,000 |
| EDDP | 202,770 | 295,390 | 92,620 |

For staging acceptance, compare every category's physical-pounds subtotal against the same station's physical total. Compare conservative admission separately, including any verified deck cargo or active reservation. Inspect unmatched records against the original manifest, arrival, partner handoff and recognition history. Repeat while changing availability, tracking view and page size. A 23-record HAAB regression fixture returns exactly two available AWBs totalling 73,780 lb, regardless of extra receipt or movement events. It verifies older-delivery counting and pagination. The Chromium workflow covers the empty-station, authorization and protected-cargo cases.

Add **Cargo Operations inventory controls and station count accuracy** to the same DC-04I Roadmap entry. Acceptance requires exact result/selector reconciliation and a read-only authorized snapshot for the five reported production gaps, together with closure of outstanding stale-booking and partner-custody observations. Fixture and production verification should be recorded independently.

A second isolated read exercises the exact paginated inventory categories, including EDDP. The [AWB-level reconciliation](evidence/warehouse-awbs-isolated.json) records 34 currently available AWBs at LIMC, four at HAAB and 32 at EDDP. KONT, KSJC, EGKK and YBBN were empty at that checkpoint. Each station's active category weights add to its physical inventory exactly. The reservation, pending settlement, partner custody and technical-stop cases are covered by targeted regressions. These AWBs belong to a simulated staging fixture. No production AWB identifiers were published.
