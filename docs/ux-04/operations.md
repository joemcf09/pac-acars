# UX-04 fleet, flight operations and Staff modernization

This addendum accompanied [PR #265](https://github.com/joemcf09/pac-acars/pull/265). The original [Fleet verification and artwork inventory](verification.md) covers the 13 approved profiles, public catalogue, Fleet Locations access, delivery archive and contention checks. The [Interline and routing addenda](interline-and-routing.md) include additional verification and staging checks. The expanded review uses the initial UX-04 head `a63538c` as its UI baseline, with upstream `fd3ec4a` as the branch base.

The [Otto acceptance follow-up](otto-acceptance.md) documents the updated flight details and release planning work in PR #267, including the comparison screenshots and staging checklist.

## Staff and pilot workflows

- **Otto Active Operations** opens in ETA order with exceptions first. Switch between list and Board view. Use the result count and page size to inspect the whole page with normal document scrolling.
- **Otto Dispatch Flight** starts with the live origin picker. Select an airport to view the eligible scheduled departures. The flight row shows schedule-designated aircraft types and eligible tails at that origin. Open Plan Flight to check aircraft, cargo, routing and release details. The same origin remains selected after returning from planning. Unscheduled Positioning / Cargo keeps its separate destination picker and supported itinerary workflow.
- **Otto flight details** opens from active, history and released rotation sectors. Overview, Load & Fuel, Routing, Finance and History share a persistent flight heading. Modeled progress advances locally, with distinct labels for delayed departure, recovery, estimated arrival passed, pending settlement, recorded completion and cancellation. Existing role grants govern the Finance tab and release actions. Escape returns to the flight list or rotation.
- **Otto Routing** shows the filed route in a full-width read-only panel above the planning metadata. Copy Route copies the saved string, including spacing and line breaks. Where no route is saved, the panel states that explicitly. The persistent heading and technical-stop sectors show UTC and airport-local times on separate lines. The nominal range advisory and Save as Preferred Routing stay available under the existing rules.
- **Otto Settings** contains Navigation Data and retains the existing navigation bookmark. Feature Management contains ACMI configuration and accepts the former ACMI settings bookmark. ACMI Contracts remains the operational contract workspace.
- **Tours & Rotations** shows separate Tours and Legacy Rotations, with a link to SOC operational rotations in SOC mode. The programme and artwork actions use their existing permissions. **Airspace Management** retains geography, revision and impact review steps.
- **Site & Rules → Manage What’s New articles** is available to Site Administrators and the CEO. An administrator can preview plain text, save a draft, publish it or archive it. Existing articles retain their IDs and links. Edits use the existing news table with dedicated article kinds and publication states. Company news and NOTAMs retain their existing workflows.

## Crew Room consolidation inventory

| Previous destination | Retained functionality |
| --- | --- |
| **Pilots** | Signed-in directory with profile links, photos, insignia, Staff badges, base and position, inactive-pilot toggle, statistics, most recent flight, search and sorting. |
| **Roster & Flight Log** | Public roster with abbreviated names, ID, rank, hub, hours, flights and joined date. Public flight log with UTC date, flight number, pilot, route, aircraft, block and flight status. Callsign, aggregate flights and hours, and the VATSIM/IVAO filing example remain available in the Flight Log. |
| **Pilot profiles and flight details** | The `#pilots/PAC…` profile route and existing profile flight history remain accessible to members. A report filed by the signed-in pilot can open in the established logbook detail. Guests get the existing sign-in prompt on a profile bookmark. |
| **Staff Pilot Record, PIREP Audit and network compliance** | Staff Personnel routes retain their authorizations. The VATSIM/IVAO export continues to use `GET /api/staff/roster.csv` and the original CSV writer. |

**Pilots & Flight Log** defaults to Pilot Roster and opens the Flight Log directly with `#pilots/flight-log`. The former `#roster` bookmark opens the directory. Tab data is requested on demand. Search state survives moving between tabs and reloading in the same browser session. The Flight Log retains the latest 50 accepted non-demo PIREPs and displays up to 25 per page. The existing human reporting filter and totals exclude Otto's separate system-flight records.

## Retirement and freight station behavior

Airframes recorded as **Retired** are excluded by the server from the Live Map parked dataset and the Fleet Locations snapshot. Flat and globe markers, station lists, details, summary totals and fit points consume the resulting parked groups. Temporarily unavailable tails continue to follow each surface's filters. Catalogue retirement remains separate. Non-retired tails of a retired type remain visible where applicable, and ordinary scheduled and positioning dispatch retain their active-type eligibility rules. Staff Airframes and historical lookup still include retired records.

Freight Opportunities counts the matching rows by current station before slicing the selected page. The station list contains only positive counts, sorted by ICAO, with **All stations** first. It uses the existing inventory predicates for available and reserved freight, including transfers and Interline. If matching freight leaves a selected station, the unavailable selection remains visible with an empty-state message until the pilot chooses another option. Authorized Staff use **Inventory management station** to select any valid airport by ICAO, including an empty one, then use the existing Stock Station and Clear Station Inventory preview and confirmation.

## Performance and evidence

The benchmark was run against the initial UX-04 head and the expanded candidate using isolated data and 286 tails. The selected KCVG origin contained 44 matching scheduled services in both runs. Times are local medians.

| Interaction | Initial UX-04 | Expanded UX-04 |
| --- | ---: | ---: |
| Positioning origins, idle | 14 SELECTs · 14.46 ms | 14 SELECTs · 8.98 ms |
| Positioning origins with competing writes | 14 SELECTs · 26.45 ms | 14 SELECTs · 22.66 ms |
| Scheduled results at KCVG | 13,533 SELECTs · 175.66 ms | 25 SELECTs · 51.89 ms |
| Active Operations API, empty list | 9 SELECTs · 6.10 ms | 9 SELECTs · 5.89 ms |

The pilot won their contested tail, Otto's competing release returned HTTP 409, and the other Otto release succeeded in both benchmark runs. The original comparison against upstream recorded 3,394 positioning lookup reads.

The browser samples cover the same synthetic 16-flight board. Timings include browser action and rendering time. API counts are confined to Otto and are shown in parentheses.

| Browser interaction | Initial UX-04 | Expanded UX-04 |
| --- | ---: | ---: |
| Open Active Operations | 2,394.5 ms (1) | 1,553.0 ms (1) |
| Open active flight details | 306.5 ms (1) | 101.7 ms (1) |
| Open completed flight details | 134.9 ms (1) | 74.4 ms (1) |
| Show selected origin results | 140.4 ms (1) | 86.1 ms (1) |
| Collapse and expand Staff navigation | 296.8 ms (0) | 93.0 ms (0) |
| Switch through five detail tabs | Unavailable | 230.3 ms (0) |
| Run six modeled seconds | Unavailable | 0 API requests |

[Initial browser measurements](screenshots/operations/before/browser-metrics.json) · [Expanded browser measurements](screenshots/operations/after/browser-metrics.json)

| Screen | Initial UX-04 | Expanded UX-04 |
| --- | --- | --- |
| Active Operations | [Before](screenshots/operations/before/active.jpg) | [After](screenshots/operations/after/active.jpg) |
| Scheduled dispatch | [Before](screenshots/operations/before/dispatch.jpg) | [After](screenshots/operations/after/dispatch.jpg) |
| Origin airport picker | [Before](screenshots/operations/before/origins.jpg) | [After](screenshots/operations/after/origins.jpg) |
| Active details and modeled progress | [Before](screenshots/operations/before/active-detail.jpg) | [After](screenshots/operations/after/active-detail.jpg) |
| Load & Fuel | [Unified details before](screenshots/operations/before/active-detail.jpg) | [Tab after](screenshots/operations/after/load-and-fuel.jpg) |
| Completed flight details | [Before](screenshots/operations/before/completed-detail.jpg) | [After](screenshots/operations/after/completed-detail.jpg) |
| Dispatch release | [Before](screenshots/operations/before/dispatch-release.jpg) | [After](screenshots/operations/after/dispatch-release.jpg) |
| Rotation execution | [Before](screenshots/operations/before/rotation-ground-stop.jpg) | [After](screenshots/operations/after/rotation-ground-stop.jpg) |
| Tours & Rotations | [Before](screenshots/operations/before/programmes.jpg) | [After](screenshots/operations/after/programmes.jpg) |
| Airspace Management | [Before](screenshots/operations/before/airspace.jpg) | [After](screenshots/operations/after/airspace.jpg) |
| Otto Settings | [Before](screenshots/operations/before/settings.jpg) | [After](screenshots/operations/after/settings.jpg) |
| Feature Management | [Before](screenshots/operations/before/administration.jpg) | [After](screenshots/operations/after/administration.jpg) |
| Staff navigation | [Before](screenshots/operations/before/staff-navigation.jpg) | [After](screenshots/operations/after/staff-navigation.jpg) |

The shared modal was checked in both themes at [1280 × 720](screenshots/operations/after/modal-1280x720.jpg), [1440 × 900](screenshots/operations/after/modal-1440x900.jpg), [1920 × 1080](screenshots/operations/after/modal-1920x1080.jpg), [2560 × 1440](screenshots/operations/after/modal-2560x1440.jpg), [3840 × 1080](screenshots/operations/after/modal-3840x1080.jpg), [tablet 768 × 1024](screenshots/operations/after/modal-768x1024.jpg), and [mobile 390 × 844](screenshots/operations/after/modal-390x844.jpg). The case exercises persistent progress and an in-viewport close button. The Staff navigation check includes scrolling and collapse/expand.

Reproduce the fixture measurements with `python tools/benchmark_fleet_locations.py --repo <checkout>`. The browser coverage uses 16 active operations, two historical records and the normal release fixture. Run the following with isolated data through the test runner.

```sh
python tools/run_tests.py --no-ui
python tools/run_tests.py --ui-only
python tools/run_tests.py ux_04_ cargo_station_admin otto_flexible otto_rotations
```

The test inventory includes pilot and guest directory access, alias resolution, active-table pagination and modal focus, unknown/ground/airborne fleet positions, a retired-only KVCV with three tails, a mixed station with maintenance and catalogue-retired types, both Live Map projections, and Freight Opportunities inventory across multiple result pages. Backend regressions cover legacy and SOC routes, aircraft substitution, concurrent reservations, freight and ULD load and custody, operational settlement, navigation imports, Airspace publication, ACMI, and article authorization.

## Owner staging acceptance

Run the staging acceptance on the candidate intended for deployment. This PR remains a draft while owner sign-off is pending.

1. Open the Fleet catalogue and confirm the 13 aircraft artworks, type codes, responsive layouts, livery links and Pilot Fleet Locations. Compare the same registrations in Staff Fleet Locations and the positioning selector. Check that individually retired tails at KVCV appear only in authorized inventory and historical views.
2. Compare Live Map flat and globe markers, counts and Fit parked fleet with Available only on and off. Confirm a mixed station still shows non-retired tails under the established filters.
3. Open **Pilots & Flight Log** as a guest and a pilot. Use `#roster`, a pilot profile bookmark and `#pilots/flight-log`. Compare directory columns, keyboard navigation, search, 25-row paging and accepted flight totals. Verify that another pilot's review details are not available through Crew Room, and retrieve the Staff network audit CSV through the existing staff flow.
4. In Freight Opportunities, compare All stations with a known transfer, an Interline consignment and a reserved AWB. Confirm counts are independent of page size and an empty airport is absent. With staging-only inventory, stock a previously empty station using the authorized inventory selector and confirm it appears after stocking. Preview the clearing safeguards before confirming a staging withdrawal.
5. In Otto, compare the active table and Board view. Use a legacy or SOC departure and check scheduled versus eligible types. Review alternate equipment, runway advisory, cargo selection, ULD loadsheet, release and competing pilot booking behavior.
6. Inspect an enroute flight, a pending settlement, completed and cancelled flights and a rotation sector. Verify modeled progress, actual arrival and the Finance tab as the appropriate roles. Confirm an operational hold and technical-stop through cargo in a staging rotation.
7. Test the Staff navigation expanded and collapsed while scrolling. Confirm old Navigation Data and ACMI bookmarks, Airspace impact preview, Tours & Rotations controls and What's New draft, preview, publish and archive on a staging test article. Review the PR's backend, Chromium and packaging checks.
8. In Otto flight details, compare a domestic OFP, a long transoceanic route with coordinate waypoints, a technical-stop itinerary, and a flight without a stored route. Check desktop and mobile widths, paste the copied route into a plain-text editor, and verify progress and Close remain visible while the content scrolls. As a dispatcher, confirm Save as Preferred Routing still opens its authorized workflow.

## Roadmap

Proposed PAC Roadmap entry for **UX-04 — Fleet, Flight Operations, and Staff UI Modernization**. Link PR #265, the release artwork manifest, browser and performance evidence, and the owner acceptance checklist. Mark the work as ready for owner staging review after the exact-head checks pass. The connected GitHub account could not read the private [PAC Roadmap](https://github.com/users/thunder175/projects/2).

Dependency review covered upstream #263 and #261 for ULD handling and packaging, #260 for ULD system dispatch, #259 for finance, #257 for navigation import, #255 and #253 for Airspace, #254 for accessibility, and #251 for rotations. The open #264 ULD, #262 Administration and #177 identity workstreams were reviewed for interaction with the touched interfaces. They are outside this branch.
