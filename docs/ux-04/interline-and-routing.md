# UX-04 Interline marketplace and cargo routing advisory

These additions are included in [draft PR #265](https://github.com/joemcf09/pac-acars/pull/265). The [expanded UX-04 verification and acceptance record](operations.md) covers the rest of the Fleet, Otto, Staff, Crew Room and Cargo Operations changes.

## Pilot workflow

| Existing functionality | Marketplace location |
| --- | --- |
| Inbound freight and recorded PAC custody, with AWB, commodity, pieces, weight, waiting airport, final destination, partner and giveback information | **Available Freight** defaults to available inbound cargo. Choose **All recorded inbound statuses** to check freight reserved, in transit, pending synchronization or delivered. |
| Recommended PAC flight with the AWB preselected on the load sheet, and the flight-board fallback when no direct option is known | **Plan PAC flight** uses the existing PAC Missions and booking workflow. The shipment dialog shows a suggested route when the current network supports one. |
| PAC freight after partner handoff, with flight, carrier, onward flight and recorded status | **History → All PAC handoffs** preserves the previous network view. **My shipment activity** uses the signed-in pilot's cargo movements and handoffs. A movement to an intermediate stop is labeled separately from final delivery. |
| Existing cargo hold, release, and PAC booking management | **Reserve · 24 h hold** and **Release hold** use the existing Cargo Operations claim handlers. Booked freight links to **My bids**. **My Reservations** lists holds and bookings belonging to the current pilot. |
| Bridge status, partner gateway directory, onward coverage and external Bridge link | The header shows the last successful sync when recorded and whether Bridge synchronization is interrupted. **How Interline Works** contains the existing planning, custody and handoff instructions and partner gateway information. |

Origin counts come from all matching local inventory before pagination, and partners come from the current inventory. The station shortcut reads the pilot's recorded location. A partner code still identifies a shipment if the partner has no cached name or logo. Delivery deadlines appear when the partner supplied one. The original place of dispatch appears only where PAC has it recorded. The inherited handoff view covers the existing six-week window. Personal inbound activity comes from recorded PAC movements within that window. A released or expired booking appears when the cargo ledger recorded the event.

The marketplace uses read-only projections of the existing PAC cache, reservations and cargo movement ledger. It fetches History when the tab is opened and requests shipment details when needed. The legacy PAC Interline payload and the external Bridge integration retain their existing contracts. Partner sync, settlement and custody run through their established workflows. The marketplace sends zero external requests.

## Routing advisory

**Freight not compatible with this route** is collapsed on the human load sheet and in the Otto route-compatible cargo view. The heading reports the total excluded AWBs and known weight. The expanded table displays up to ten AWBs per page with commodity, destination, weight and the recorded reason. Commercial routes, onward connections and detours are distinguished from custody, contractual, loading and manifest restrictions when those reasons are available. Existing dispatch and aircraft limit warnings retain their separate treatment.

The reported MD-11 example was reproduced on an isolated KCVG–KCLE fixture. The human load sheet showed **19 excluded AWBs · 266,640 lb**, with **625 lb** of eligible transfer freight. The same fixture exercises Otto's existing route-compatible and all-available views. The tests verify that the excluded advisory follows the selected view and that the all-available inventory still returns the same parcels under its existing eligibility rules.

## Performance and evidence

The server comparison used 603 eligible synthetic shipments, twelve warm reads and the same isolated Bridge cache. The original endpoint returned up to 500 records in its initial response. The marketplace returned 25 records with a full matching inventory count of 603.

| Initial Interline read | Prior UX-04 | Marketplace |
| --- | ---: | ---: |
| Median response time | 141.79 ms | 16.22 ms |
| JSON response body | 217,864 bytes | 14,009 bytes |
| Local SQL reads | 8 | 11 |
| External Bridge API calls | 0 | 0 |

The marketplace adds grouped counts and one bounded inventory page. Browser measurements use a smaller fixture and describe one Chromium run per version. [Prior browser measurement](screenshots/follow-ups/before/page-measurement.json) · [Marketplace browser measurement](screenshots/follow-ups/after/page-measurement.json)

| Screen | Prior UX-04 | Expanded UX-04 |
| --- | --- | --- |
| Available Interline freight | [Before](screenshots/follow-ups/before/available.jpg) | [After](screenshots/follow-ups/after/available.jpg) |
| Personal tabs | — | [Reservations](screenshots/follow-ups/after/reservations.jpg) · [History](screenshots/follow-ups/after/history.jpg) |
| Shipment details | — | [Modal](screenshots/follow-ups/after/shipment-details.jpg) |
| Responsive marketplace | — | [Mobile controls](screenshots/follow-ups/after/available-mobile.jpg) · [Mobile results](screenshots/follow-ups/after/available-mobile-results.jpg) · [Tablet](screenshots/follow-ups/after/available-768.jpg) · [Ultrawide](screenshots/follow-ups/after/available-3840.jpg) |
| MD-11 routing advisory | [Collapsed](screenshots/follow-ups/before/routing-advisory-collapsed.jpg) · [Expanded](screenshots/follow-ups/before/routing-advisory-expanded.jpg) | [Collapsed](screenshots/follow-ups/after/routing-advisory-collapsed.jpg) · [Expanded](screenshots/follow-ups/after/routing-advisory-expanded.jpg) |

Reproduce the server benchmark with `python tools/benchmark_interline_marketplace.py --repo <baseline-checkout> --legacy` and `python tools/benchmark_interline_marketplace.py` on the candidate. Focused suites include `ux_04_interline_marketplace`, `ux_04_interline_browser`, `ux_04_routing_advisory_browser`, `bridge`, `interline_network`, `otto_interline`, `unified_persistent_cargo_browser` and `otto_cargo_browser`.

## Owner staging checks

1. Open Interline as a pilot with a known recorded airport and as one without a recorded airport. Check origin counts, station filtering, partner filters, deadlines, search, sort and pagination. Open a shipment and confirm the page returns to the same filter and pagination state.
2. Use staging-only cargo to verify a 24-hour hold, competing pilot protection, authorized release and handoff to the same PAC booking workflow. Confirm that a flight to an intermediate station remains a movement in History and that the recorded final arrival or partner acknowledgment determines delivery.
3. Review both themes on desktop and mobile. Open How Interline Works and inspect the partner directory. Use staging cache fixtures for an unavailable Bridge and a partner that supplies limited metadata.
4. Reproduce the KCVG–KCLE MD-11 example in the controlled fixture. Check the collapsed advisory, the two pages of excluded AWBs and the eligible 625 lb. Compare the Otto route-compatible view and the existing all-available view.
