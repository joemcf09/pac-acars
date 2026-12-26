# OTTO-01 Staff cargo operations

Otto simulates scheduled cargo, unscheduled cargo and empty positioning flights that Staff explicitly release. It runs on the PAC server without a flight simulator. The feature starts disabled. A first staging trial should use existing PAC freight and serviceable aircraft in an isolated copy of the logbook.

## Dispatch

1. In **Staff → Feature Management → Otto cargo flights**, a Site Administrator enables dispatch and chooses the maximum number of committed flights. The default is 10. The control accepts 1–100. A deployment's operating limit should be chosen after reviewing its staging load.
2. CEO and Site Administrator accounts can administer Otto directly. For delegated Staff, grant **Inspect Otto flights** and **Dispatch and recover Otto flights** through Roles & Permissions. Staff Observer grants inspection of status and history. A concurrent Observer assignment preserves authority held through another role. Each change requires a signed-in browser and server-side confirmation.
3. In **Staff → Flight Operations → Otto Cargo Flights**, open **Dispatch Flight**. Search by flight number, airport and type. The destination list follows the selected origin. Ready aircraft and route-compatible freight filters start enabled. Change **Freight scope** to **All station freight** to find consolidation opportunities, or clear the freight filter to find empty positioning sectors. The results distinguish route-compatible, additional consolidation and total available station weight. SOC also supports a UTC departure date. Choose a departure, aircraft and loading mode, then review and confirm the release. **Back to scheduled flights** preserves your search.
4. Legacy and SOC Basic dispatch accept an immediate or future UTC departure on an eligible reusable service. Another pilot can use a reusable route with other eligible resources under normal booking rules. SOC Advanced dispatch holds the exact published sector and revision and departs at its published time. The dispatch review distinguishes the published arrival from Otto's estimated arrival on the selected aircraft. Existing booking and expiration checks still apply.
5. **Active Operations** opens by default. It shows current commitments, progress and recovery issues and refreshes every 20 seconds while open. Countdown advances locally. Open **Details** for planned and actual timing, the manifest, expenses and audit events. **Flight History** paginates completed and cancelled releases. A release needing recovery remains in Active Operations with its assets held. Wait for the first sector to settle before releasing the next one. Both sectors use the original AWB.

Preferred aircraft appear first with a **Scheduled type** label. The aircraft type search also finds routes that can accept that type as an alternative. **Flexible** Basic and Advanced services offer eligible substitutes to Otto and human pilots without extra confirmation. **Restricted** services use the designated equipment. PAC Mainline and PAC Heavy share an eligibility group in ordinary SOC policies. Other configured division limits, mandatory equipment such as gravel kits, and contractual commitments still apply. Existing Advanced releases without an explicit policy retain their restricted eligibility.

Partner freight can be selected once local Interline custody is confirmed. Managed ACMI departures stay in their own workflow. The selected aircraft drives payload, volume, fuel, timing, expenses and utilization. Estimated plans use the 25-minute taxi allowance in the PAC planning model. Accepted SimBrief plans supply their own timing. If no aircraft is eligible, open the departure review to see why available tails were excluded. Clear **Ready aircraft at origin** if the departure is hidden by that filter.

## Unscheduled cargo and positioning

1. In **Dispatch Flight**, choose **Unscheduled Positioning / Cargo** and an available aircraft. Otto reads its departure airport from the fleet record. Choose a destination in the PAC airport reference data and either depart now or set a future UTC time.
2. For **Commercial Cargo**, select **Load available cargo**, choose existing station AWBs and plan the cargo itinerary. For **Empty Positioning**, use **Plan positioning route**. Otto checks runways, fuel and reserves, weights, payload, fleet commitments, maintenance and airspace. It uses PAC's bounded ferry search and configured technical-stop policy when the estimated direct leg is unsuitable.
3. Choose PAC estimated planning or generate or import a SimBrief plan for each sector. Otto validates the tail, selected payload, sector filing number, departure window, weight limits, reserves and route. OF-prefixed numbers identify unscheduled sectors in PAC.
4. Review every sector's planned times, fuel, expenses and commercial estimate. Confirm the empty load when applicable, then confirm the release. Caution acknowledgements apply to affected sectors. Replan when the itinerary expires or when the selected AWBs, tail or technical-stop policy changes.

If the aircraft has an unclaimed regular or Bring It Home ferry offer, the review identifies that mission and asks you to confirm its withdrawal. The offer stays on the job board while you plan and review. If a pilot books it first, the Otto release cannot proceed. Confirming a valid release withdraws the offer and reserves the aircraft together.

A turn at a technical stop reserves one hour. By default cargo remains aboard until the itinerary destination. Open **Plan intermediate cargo unloading** to choose a planned stop for individual AWBs. Review the sector where each AWB unloads and the resulting loads, plans and estimates. Eligible freight unloaded at a stop becomes available there after settlement, unless it qualifies for final air or ground delivery. For cargo staying aboard, the worker records the physical arrival and transfers the aircraft and AWB holds to the next sector in the same transaction. Cancelling the next sector releases its continuing cargo at that stop. An itinerary uses one concurrent commitment, including during recovery and after a restart. Expediting a sector preserves the later sectors and their reviewed schedule.

Unscheduled sectors display **Unscheduled Cargo** or **Empty Positioning** in the workspace, with corresponding labels in the Live Map, homepage flight boards and Finance. Each sector contributes its modeled operating costs. Empty positioning earns zero freight revenue. Commercial releases use the selected AWBs and the existing tariff or cost-plus rules. The itinerary retains per-sector financial estimates and the shared ledger caps shipment-level recognition at the frozen entitlement.

### Airport search

Use the airport fields in Scheduled Flight, Unscheduled Positioning, Active Operations or Flight History. Search by ICAO, IATA, airport or city, using any letter case. Exact ICAO and IATA results come first. Use the arrow keys and Enter, click a result, or submit a known ICAO directly. For Brisbane, try **YBBN**, **BNE** or **Brisbane Airport**. Results show ICAO, airport name and IATA where PAC has one. In Scheduled Flight, the destinations follow the selected origin.

## Airport clocks

Enter planned departures in UTC. The dispatch form shows each selected airport's current local time and its planned departure or estimated arrival. Each local time includes the calendar date and UTC offset for that instant. The airport clocks use the same IANA time-zone catalogue and staff clock settings as SOC. The form shows **Local time unavailable** when a station has no usable time zone. The release review includes UTC and local times for each planned sector, including technical stops.

The homepage boards use the same operational status badges for all airline flights. The Live Map, Otto workspace, Finance and audit history still identify automated operations.

## Loading modes

- **Commercial cargo** requires one or more existing eligible AWBs. The manifest shows final delivery, onward air transfer and eligible ground transfer. The release checks both planned weight and usable volume under the configured rules.
- **Empty positioning** requires an explicit choice and confirmation. It earns zero commercial revenue and incurs the configured operating expenses. Otto moves the aircraft through the ordinary arrival process and records fuel consumption, cycles and maintenance utilization.

### Cargo consolidation

**Route-compatible cargo** is the default view and uses the same routing rules as a human transfer. **All available cargo** also lists otherwise eligible station freight with an unconfirmed onward connection. Use the final destination, routing classification, overdue, deadline, weight and text controls to build the load. Changing views or filters keeps selected AWBs on the release. Cargo pages keep the same selections, and bulk selection covers all filtered pages. Bulk selection skips AWBs that would exceed the current weight, volume or 100-shipment limit. The server checks the exact manifested weight, loading positions and applicable usable volume during release review and confirmation.

Direct delivery, onward air transfer and eligible ground transfer appear alongside **Consolidation**. An unconfirmed onward connection or a move farther from the final destination is advisory. At a consolidation arrival, the original AWB, commercial origin and destination, delivery promise and entitlement travel with the shipment. After settlement, the AWB waits at the new station for applicable human or Otto service. A scheduled consolidation sector can earn eligible forward-progress tariff revenue or incur costs with zero shipment revenue. The release review retains the per-AWB estimate and the accounting reason. The existing flight-level cost-plus calculation applies when configured.

The search indicators use eligible waiting stock and exclude reservations, pilot claims and cargo without local Interline custody. Route compatibility is assessed against the active scheduled network and existing ground feeder rules. The **All available cargo** view evaluates one station and caches routing by final destination. It leaves sorting and hub selection with Staff.

### Operations workspace

**Otto Operations** shows dispatch enablement, used and available slots, and flight counts by phase. The active list starts with recovery cases and then upcoming arrivals. Times use UTC. The table adds dates for different days and midnight crossings. Select the flight number or click its row to open details, including recovery and audit history. Filters, sorting and page selection persist across the active refresh. **Flight History** adds date, scheduled or unscheduled, load and completion filters.

The **Release summary** stays alongside the working form on wide screens and follows it at smaller sizes. Payload and cargo volume use separate indicators. The summary uses local selection totals and shows financial values only after the server reviews the current inputs. A cargo, aircraft, route, planning or unloading change clears the reviewed quote. Use **Review release** again before confirming. After confirmation, use **Plan another flight** to return to dispatch from Active Operations.

PAC1173 is a published KLAX–MMMY route in the checked-in legacy catalog, and PAC1118 connects KONT to KRFD. The shared Cargo Transfer rules therefore allow MMMY-bound freight to fly KCVG–KLAX and KRFD-bound freight to fly KCVG–KONT when the AWB is otherwise eligible. An onward leg is released separately. The examples exercise existing shared routing rules.

## Flight planning and fuel

Select **PAC Estimated Flight Plan** or **SimBrief Operational Flight Plan** after choosing a tail and load. PAC previews use the fleet planning model. If the estimated route crosses prohibited airspace, Otto names the affected areas and lets Staff import an alternative plan. Otto checks the actual OFP waypoints and both airports against PAC policy. Restricted routes and airports cannot be acknowledged away. Review and acknowledge caution areas when offered. The release records the acknowledgement.

**Generate SimBrief OFP** opens the existing SimBrief workflow with the selected airports, filing identity, tail, aircraft profile, cargo weight and UTC departure. Complete generation in your own SimBrief session. If the site has its authorized integration configured, return and select **Import generated OFP**. Otherwise generate in the opened SimBrief Dispatch page, then use **Import my latest OFP** or validate a pasted OFP ID, JSON or XML. The latest-plan lookup uses the signed-in dispatcher's saved SimBrief settings. Otto does not attach plans to a human booking. The request fields follow the [SimBrief integration guide](https://developers.navigraph.com/docs/simbrief/using-the-api).

The accepted plan has to match the tail, route, timing and selected payload. The release checks weights, fuel and capacity against PAC limits and uses the same Cargo Transfer and financial settlement services.

For any Otto sector above the configured nominal range, the planner shows the route distance and nominal range and recommends SimBrief. The advisory needs no acknowledgement. A PAC estimate is valid when it passes the existing operational checks. A validated SimBrief OFP supplies the release route, payload, weights, fuel and modeled duration. If the unscheduled planner cannot find a workable estimated itinerary, SimBrief mode may offer a direct draft for OFP validation. The draft cannot be released without passing the fuel, weights and the other release checks.

If the planned load changes, import and review the OFP again. For a dated SOC sector, the scheduled departure and sector claim remain fixed. The reviewed OFP supplies the modeled arrival and duration. Committed operations retain their accepted plan through restart, normal settlement or expedited completion.

Fuel onboard and uplift display only when PAC has a trustworthy, continuous observation for the same owned aircraft at the current station. A new aircraft, invalidated observation or leased tail can leave these blank. A real zero is shown as zero. That planning information does not enable inventory accounting or change the configured fuel settlement policy.

## Expedite Arrival

The CEO and Site Administrators can expedite an eligible enroute flight even if new dispatch is disabled. To delegate expedited arrival, grant **Inspect Otto flights** and **Expedite Otto arrivals** through Roles & Permissions. A dispatch or Observer assignment alone does not authorize expedited arrival. The Feature Management panel retains dispatch enablement and the commitment limit. Older expedited policy and audit records stay in the database.

Open **Details** for an eligible enroute flight, choose **Expedite Arrival**, enter an audit reason and confirm. The action queues Otto's standard arrival transaction at the original destination. The due worker retries settling failures with the aircraft, AWBs and published departure still held. A second request for the same arrival is rejected.

The release keeps its original planned UTC departure and arrival, actual departure, and modeled block time. History separately records the expedited arrival request, responsible staff member and reason, effective arrival and successful settlement time. Normal modeled fuel, labor, maintenance and commercial economics apply. Cargo custody moves at the effective arrival, and service deadline classification uses the original planned arrival. Expediting confers no human activity credit.

## Live Map

The **Automated flights** switch defaults on and saves its setting independently of live ACARS and parked fleet visibility. Charcoal aircraft and explicit Otto labels identify automated legs in the flat and globe views. The counts distinguish human and Otto flights.

The browser estimates locations from committed times and route geometry. For PAC estimated releases it interpolates between the airports. For SimBrief releases it holds at the airport during planned taxi, then positions along the accepted route by waypoint time or cumulative segment distance. Select the flight to see the planned route and fixes using the same map layers as human flight context. The shared refresh retrieves geometry in a batch as newly active OFPs appear and reuses it thereafter. Estimated locations are neither ACARS observations nor approved routes. Future departures remain off the airborne layer. An overdue or expedited leg stays at its destination with **Arrival pending** until settlement succeeds. The airborne marker then disappears and the parked fleet refresh follows the settled aircraft record. The public payload respects the existing Live Map toggle and carries no tail registration, cargo weight, AWBs, operator identities or finances.

## Recovery and disablement

A preview reserves nothing. Successful confirmation takes the aircraft, AWBs and exact dated sector when applicable in one SQLite transaction. A released tail remains protected while waiting for departure, traveling or awaiting successful settlement. Lowering the cap affects new commitments. Disabling Otto stops new dispatch and preserves existing releases through completion.

Before planned departure, an authorized dispatcher can cancel with a reason. Cancellation atomically returns the freight using Cargo Transfer and frees the tail and dated-sector claim. If a flight reaches due departure before the worker processes it, cancellation closes at the due time. Continued execution catches up after a restart or a booking-mode change using the original simulated UTC timestamps. The worker writes processing times separately.

An arrival failure leaves its phase and claims in place. The shared worker retries with increasing delay, up to six attempts. Inspect the recorded issue and address the underlying problem through the applicable Staff workflow. An authorized dispatcher can request a retry with a reason. For rollback, disable new dispatch and then drain or reconcile pending releases on the upgraded version. Back up the logbook and retain the additive schema and operation history. Keep the upgrade active while a SimBrief-based or queued expedited release is running. Older code will not show the accepted route or understand all newer transitions. Finish or cancel all unscheduled positioning itineraries before reverting to a version that predates OTTO-01E. Use a compatible forward fix if a release cannot be drained. Follow the site’s backup and recovery procedure for a database restore.

## Commercial settlement and compatibility

New commercial releases use the same frozen tariff or cost-plus terms, eligibility, chargeable weights and AWB allocation as human bookings. The commercial quote uses the same airport-to-airport basis regardless of how the aircraft is routed. An OFP's distance, fuel and duration inform modeled operating expenses. Existing shipper terms, supported partner charges, prepaid recovery exclusions and recorded recognition remain authoritative. Choose only the intended physical AWBs or already-issued split fragments. Other stock remains available. A zero estimate can reflect an ineligible charge, credited interval, or a sector that adds no commercial progress.

After writing the arrival and road delivery or onward custody evidence, the shared commercial service rechecks current coverage using the committed operation ID. It credits only newly served intervals and preserves the frozen obligation. Fuel, cargo custody, recognition, airframe movement and the completed flight record commit together. A failed settlement preserves the claims and rolls back both arrival evidence and financial effects. Finance shows AWB cents as supporting detail for the settled whole-dollar flight totals. They do not post a second treasury entry. See [the shared commercial accounting guide](../dc-fin-01/settlement.md).

An acknowledged inbound Interline shipment follows the existing local Cargo Transfer and Bridge reconciliation workflow. An unverified shipment stays outside Otto. Partner freight earns a PAC charge only with supported terms under the shared accounting procedure. No live Bridge or third-party settlement was exercised during local validation.

Pre-upgrade Otto releases complete under their original saved commercial terms. Completed records stay unchanged. Empty positioning earns no freight revenue. Otto contributes operating revenue, expenses, profit, treasury movements and fleet utilization through the operating flight record. Modeled crew expense remains in company costs. Otto generates no human PIREP, pilot wages, profit share, rank, achievement credit or human flight hours. Historical financial remediation is outside the scope of this upgrade.

## Operator acceptance

- In staging, use a signed-in Staff dispatcher to release an existing cargo load in legacy mode with SOC disabled, and repeat an equivalent case against an eligible dated SOC departure. Compare outcomes against the same human accounting inputs.
- Verify distinct ownership with a competing human booking, a held shipment, two releases targeting the same SOC sector, and separately eligible flights on the same legacy route. Change booking mode with a committed Otto flight and verify recovery.
- Move a native freight order onward through PANC, preserving its AWB. Compare release estimates, Finance drilldown and final settled totals. Confirm the AWB allocations reconcile to the frozen entitlement. Check fuel, fleet location and maintenance. Inspect a prepaid, previously recognized or partner shipment only with authorized staging data.
- After upgrading a staging copy, inspect existing releases in Active Operations or History. Compare each tail, reserved AWB and settlement with its pre-upgrade record.
- As a Site Administrator, expedite one commercial and one empty flight. Inspect the timestamps, aircraft, AWBs, fuel, maintenance and settlement. Repeat with new dispatch disabled and verify that a dispatch-only user cannot expedite.
- For OTTO-01E, select the staging MD-11F at YBBN using an authorized dispatcher. Search by **ybbn**, **BNE** and **Brisbane Airport**. Review the approved destination, technical stops, fuel and total expenses. Check the aircraft commitment and positioning labels on the boards and map before and after departure. At a stop, confirm that the tail is unavailable for pilot booking. Verify the remaining sectors, movement history, residual fuel, maintenance, zero revenue and treasury entries after settlement. Include a future departure, a live SimBrief import and an expedited sector on an isolated staging copy.
- For OTTO-01F, verify that a preferred Mainline type appears first and that an eligible MD-11F can be selected on Legacy and Flexible Basic and Advanced services. Book the same type as a qualified pilot, cancel that booking, then release the tail with Otto. Confirm that Restricted, Feeder-only and gravel-kit services enforce their equipment rules. Compare the selected tail's payload, planned fuel, arrival estimate and costs with the preferred type. Import a live SimBrief OFP for the substitute, dispatch it, and verify fuel, maintenance, freight and treasury after normal and expedited arrivals. Confirm that the published equipment preferences and dated departure remain as recorded.
- For OTTO-01G, choose a KCLT-bound AWB at VHHH that has no onward connection from PANC. Compare both cargo views, then release VHHH–PANC and PANC–KCVG. Check the same AWB and delivery promise at both hubs and select it on a human KCVG–KCLT booking. Match the release estimates and Finance entries, including a backward leg with zero shipment revenue.
- Select an available MD-11F for VHHH–PANC. Check that the nominal range advisory leaves the aircraft and AWBs selectable. Confirm a feasible PAC-estimated or SimBrief release and check the modeled plan, aircraft reservation, AWB delivery and settlement.
- Release an **Unscheduled Cargo** itinerary with a technical stop. Confirm the AWB stays reserved at the stop and that the aircraft, public boards, Live Map and Finance show the appropriate operation. Verify a normal or expedited final arrival and cancellation of a different, still-queued onward sector on isolated staging. Import a live SimBrief OFP carrying the selected AWBs. Repeat an empty positioning release to verify zero freight revenue.
- Run a representative 20-flight staging cohort with overlap, simultaneous arrivals and settlement retries before authorizing an operating limit. Perform production activation separately after review.

The automated and browser checks use isolated SQLite files and deterministic due times. They do not certify the production deployment or establish authoritative aircraft performance.

## Local verification and load measurement

Run `python tools/run_tests.py test_otto cargo_revenue` for commercial and operational cases. This covers a shared AWB across all four human/Otto sequences, zero recognition on a reverse and repeated sector, direct and road delivery, mixed commercial freight, frozen split fragments, a shared settled breakdown, 20 overlapping operations and rollback after interrupted arrival. It also exercises SOC, OFPs, and HTTP and HTTPS browser dispatch.

Unscheduled planning searches on demand and uses the same ferry search limits and worker slots as the Shop planner. A commit revalidates a signed, bounded itinerary without repeating the search under SQLite's write lock. Airport suggestions use the packaged airport catalogue, with local filtering in the scheduled workspace and debounced, cached internal lookups elsewhere. No additional workers, third-party airport requests or database migrations are needed.

In an isolated matched B738F fixture, each KCVG–KCLT flight carried 30,000 lb, modeled 86 block and 61 airborne minutes, and burned 6,059 lb. Human and Otto each recorded $26,670 tariff revenue or $17,086 cost-plus revenue against $10,552 operating expense. Only the human received pilot pay. All four VHHH–PANC–KCVG operator sequences recognized the same $11,713.11 and $7,376.08 AWB allocations, exactly matching the $19,089.19 frozen entitlement.

Use `python tools/benchmark_otto.py --ofp --tariff` to measure 20 concurrent commercial releases. The benchmark records the ordinary Live Map refresh, the batched route geometry response and worker catch-up. Verify throughput with the staging host's database and load before selecting the production concurrency limit.

A one-CPU fixture with 20 concurrent OFPs and tariff releases measured these results before and after adding shared commercial settlement.

| Measurement | Before | Integrated |
| --- | ---: | ---: |
| Median review with 20 commitments | 26.7 ms | 29.3 ms |
| Median Live Map refresh with 20 enroute flights | 23.9 ms | 23.6 ms |
| Median first route geometry batch | 21.8 ms | 24.2 ms |
| Catch-up for 60 due transitions | 571 ms | 568 ms |

The integrated run posted 20 AWB allocation effects. The regular map response stayed about 6.9 KB. The results are from isolated data on one host.

The OTTO-01G Chromium benchmark used 1,200 waiting AWBs, including 301 route-compatible shipments, and 20 committed flights in isolated SQLite. Responses were measured over local HTTP while other suites were running. Body sizes are uncompressed.

| Measurement | Median | 95th percentile | Response size |
| --- | ---: | ---: | ---: |
| Active Operations refresh | 64 ms | 153 ms | 9.4 KB |
| Schedule search with freight totals | 145 ms | 228 ms | 0.3 KB |
| Route-compatible inventory | 181 ms | 301 ms | 94 KB |
| All available inventory | 358 ms | 517 ms | 378 KB |
| Chromium filter and repaint | 193 ms | 380 ms | — |

The inventory request and first browser render took 1.67 s. The unpaginated prototype took 2.12 s to load and had a 1.34 s filter tail in an earlier run. The picker now renders up to 40 rows at a time. Selection and filters still cover all waiting cargo. The worker processed 44 due transitions in 1.49 s with zero failures. The release summary stayed visible at 2560, 1440, 1024 and 390 px, pinned on the wider two layouts and stacked on the others. These measurements describe the isolated fixture under shared load. Check timings with real station volumes during staged acceptance.

## Interline freight

The same Otto release handles PAC and accepted partner cargo. Use **Cargo source** in Cargo Transfer to filter Native PAC or Interline freight. Review the partner, the current-leg estimate and any onward partner gateway. Selected AWBs remain on the release when hidden by filters. The existing confirmation, aircraft limits and freight reservations apply.

Arrivals use settled movement evidence for Bridge delivery and native PAC handoffs. A technical stop without unloading preserves the onward commitment. The release and settlement show internal Interline revenue where applicable. See [Interline operations and staging checks](../interline/operations.md).
