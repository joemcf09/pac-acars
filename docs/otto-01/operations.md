# OTTO-01 Staff cargo operations

Otto simulates scheduled cargo legs that Staff explicitly release. It runs on the PAC server without a flight simulator. The feature starts disabled. A first staging trial should use existing PAC freight and serviceable aircraft in an isolated copy of the logbook.

## Dispatch

1. In **Staff → Feature Management → Otto cargo flights**, a Site Administrator enables dispatch and chooses the maximum number of committed flights. The default is 10. The control accepts 1–100. A deployment's operating limit should be chosen after reviewing its staging load.
2. CEO and Site Administrator accounts can administer Otto directly. For delegated Staff, grant **Inspect Otto flights** and **Dispatch and recover Otto flights** through Roles & Permissions. Staff Observers can inspect status and history. Each change requires a signed-in browser, and release, recovery and policy changes use server-side authorization.
3. In **Staff → Flight Operations → Otto Cargo Flights**, open **Dispatch Flight**. Search by flight number, searchable airports and type. The destination list follows the selected origin. Ready aircraft and eligible freight filters start enabled. Clear the freight filter to find empty positioning sectors. SOC also supports a UTC departure date. Results cover the current schedule network and default to 25 per page. Choose a departure, aircraft and loading mode. Review the planned fuel, timing, capacity and itemized financial estimate, then confirm the release. **Back to scheduled flights** preserves your search.
4. Legacy dispatch accepts immediate or a future UTC departure. It creates an operation ID linked to the reusable route; another pilot can use the route with other eligible resources under normal booking rules. SOC dispatch holds the exact published sector and revision. It uses published timing and existing booking and expiration checks. Otto leaves the selected airline booking mode under the existing SOC control.
5. **Active Operations** opens by default. It shows current commitments, progress and recovery issues and refreshes every 20 seconds while open. Countdown advances locally. Open **Details** for planned and actual timing, the manifest, expenses and audit events. **Flight History** paginates completed and cancelled releases. A release needing recovery remains in Active Operations with its assets held. Wait for the first sector to settle before releasing the next one. Both sectors use the original AWB.

An airline in legacy mode can use eligible routes such as VHHH–PANC. SOC offers follow ordinary published availability and the existing Mainline and Feeder eligibility rules. For staging, verify VHHH–PANC–KCVG under the available mode and use an eligible Mainline or Feeder equivalent for SOC. Existing PAC Heavy types do not become eligible for SOC by enabling Otto. Interline-specific custody, managed ACMI departures, and routes requiring an airspace acknowledgement stay in their respective human workflows. A tail must have modeled fuel capacity and enough available payload at planned fuel. Time and fuel come from the PAC fleet planning model and published SOC block where applicable. The airborne estimate subtracts the same 25-minute taxi allowance used by PAC's planning model.

## Loading modes

- **Commercial cargo** requires one or more existing eligible AWBs. The manifest shows final delivery, onward air transfer and eligible ground transfer. The release checks both planned weight and usable volume under the configured rules.
- **Empty positioning** requires an explicit choice and confirmation. It earns zero commercial revenue and incurs the configured operating expenses. Otto moves the aircraft through the ordinary arrival process and records fuel consumption, cycles and maintenance utilization.

PAC1173 is a published KLAX–MMMY route in the checked-in legacy catalog, and PAC1118 connects KONT to KRFD. The shared Cargo Transfer rules therefore allow MMMY-bound freight to fly KCVG–KLAX and KRFD-bound freight to fly KCVG–KONT when the AWB is otherwise eligible. An onward leg is released separately. The examples exercise existing shared routing rules.

## Flight planning and fuel

Select **PAC Estimated Flight Plan** or **SimBrief Operational Flight Plan** after choosing a tail and load. PAC previews use the fleet planning model. If the estimated route crosses prohibited airspace, Otto names the affected areas and lets Staff import an alternative plan. Otto checks the actual OFP waypoints and both airports against PAC policy. Restricted routes and airports cannot be acknowledged away. Review and acknowledge caution areas when offered. The release records the acknowledgement.

**Generate SimBrief OFP** opens the existing SimBrief workflow with the selected airports, filing identity, tail, aircraft profile, cargo weight and UTC departure. Complete generation in your own SimBrief session. If the site has its authorized integration configured, return and select **Import generated OFP**. Otherwise generate in the opened SimBrief Dispatch page, then use **Import my latest OFP** or validate a pasted OFP ID, JSON or XML. The latest-plan lookup uses the signed-in dispatcher's saved SimBrief settings. Otto does not attach plans to a human booking. The request fields follow the [SimBrief integration guide](https://developers.navigraph.com/docs/simbrief/using-the-api).

The accepted plan has to match the tail, route, timing and selected payload. The release checks weights, fuel, range and capacity against PAC limits and uses the same Cargo Transfer and financial settlement services. If the planned load changes, import and review the OFP again. For a dated SOC sector, the scheduled departure and sector claim remain fixed. The reviewed OFP supplies the modeled arrival and duration. Committed operations retain their accepted plan through restart, normal settlement or expedited completion.

Fuel onboard and uplift display only when PAC has a trustworthy, continuous observation for the same owned aircraft at the current station. A new aircraft, invalidated observation or leased tail can leave these blank. A real zero is shown as zero. That planning information does not enable inventory accounting or change the configured fuel settlement policy.

## Expedite Arrival

The CEO and Site Administrators can expedite an eligible enroute flight even if new dispatch is disabled. Delegated dispatchers and Staff Observers cannot expedite. The Feature Management panel retains dispatch enablement and the commitment limit. Older expedited policy and audit records stay in the database.

Open **Details** for an eligible enroute flight, choose **Expedite Arrival**, enter an audit reason and confirm. The action queues Otto's standard arrival transaction at the original destination. The due worker retries settling failures with the aircraft, AWBs and published departure still held. A second request for the same arrival is rejected.

The release keeps its original planned UTC departure and arrival, actual departure, and modeled block time. History separately records the expedited arrival request, responsible staff member and reason, effective arrival and successful settlement time. Normal modeled fuel, labor, maintenance and commercial economics apply. Cargo custody moves at the effective arrival, and service deadline classification uses the original planned arrival. Expediting confers no human activity credit.

## Live Map

The **Automated flights** switch defaults on and saves its setting independently of live ACARS and parked fleet visibility. Charcoal aircraft and explicit Otto labels identify automated legs in the flat and globe views. The counts distinguish human and Otto flights.

The browser estimates locations from committed times and route geometry. For PAC estimated releases it interpolates between the airports. For SimBrief releases it holds at the airport during planned taxi, then positions along the accepted route by waypoint time or cumulative segment distance. Select the flight to see the planned route and fixes using the same map layers as human flight context. The shared refresh retrieves geometry in a batch as newly active OFPs appear and reuses it thereafter. Estimated locations are neither ACARS observations nor approved routes. Future departures remain off the airborne layer. An overdue or expedited leg stays at its destination with **Arrival pending** until settlement succeeds. The airborne marker then disappears and the parked fleet refresh follows the settled aircraft record. The public payload respects the existing Live Map toggle and carries no tail registration, cargo weight, AWBs, operator identities or finances.

## Recovery and disablement

A preview reserves nothing. Successful confirmation takes the aircraft, AWBs and exact dated sector when applicable in one SQLite transaction. A released tail remains protected while waiting for departure, traveling or awaiting successful settlement. Lowering the cap affects new commitments. Disabling Otto stops new dispatch and preserves existing releases through completion.

Before planned departure, an authorized dispatcher can cancel with a reason. Cancellation atomically returns the freight using Cargo Transfer and frees the tail and dated-sector claim. If a flight reaches due departure before the worker processes it, cancellation closes at the due time. Continued execution catches up after a restart or a booking-mode change using the original simulated UTC timestamps. The worker writes processing times separately.

An arrival failure leaves its phase and claims in place. The shared worker retries with increasing delay, up to six attempts. Inspect the recorded issue and address the underlying problem through the applicable Staff workflow. An authorized dispatcher can request a retry with a reason. For rollback, disable new dispatch and then drain or reconcile pending releases on the upgraded version. Back up the logbook and retain the additive schema and operation history. Keep the upgrade active while a SimBrief-based or queued expedited release is running. Older code will not show the accepted route or understand all newer transitions. Use a compatible forward fix if a release cannot be drained. Follow the site’s backup and recovery procedure for a database restore.

## Accounting and safety boundary

Otto and human bookings use the same freight terms and flight economics. The tariff continues to exclude transfer-marked AWBs from its chargeable calculation. Cost-plus continues to calculate the flight-level amount for the sector using the existing quote, carried load and explicitly prepaid recovery treatment. The resulting flight may be a company expense with zero revenue. Otto neither uses a shipment's document value as revenue nor changes the revenue rule according to the operator.

A controlled native transfer-only fixture retained the same AWB from VHHH through PANC to KCVG. The human tariff calculated $0 on both legs. The cost-plus configuration calculated positive flight-level amounts on both legs. These results show how current pricing distinguishes flight records. They do not establish whether a particular multi-leg shipment incurred distinct customer charges or whether a customer receivable was recognized more than once. The existing AWB moves and documentary amounts do not provide sufficient evidence of that recognition. Treat multi-sector shipment-level recognition as unresolved before any production use that requires that guarantee. Validate that the intended staging cargo and pricing scenario is allowed by the operator's commercial policy.

Only one completed operation is counted for each release. The arrival transaction writes cargo movement, location, maintenance, cycles, modeled fuel, and the company's flight result before completion becomes visible. A replay does not write another flight or financial transaction. The result contributes to company Finance and treasury once. Otto has no human PIREP, pilot wallet compensation, rank, public crew totals or company human flight hours. Modeled crew expense remains an operating cost where the human company cost model includes it.

## Operator acceptance

- In staging, use a signed-in Staff dispatcher to release an existing cargo load in legacy mode with SOC disabled, and repeat an equivalent case against an eligible dated SOC departure. Compare outcomes against the same human accounting inputs.
- Verify distinct ownership with a competing human booking, a held shipment, two releases targeting the same SOC sector, and separately eligible flights on the same legacy route. Change booking mode with a committed Otto flight and verify recovery.
- Move a freight order onward through PANC, preserving the AWB and holding it for the next leg. Reconcile attributable company operating results, fuel, maintenance and fleet location. Check human-facing metrics and compensation.
- After upgrading a staging copy, inspect existing releases in Active Operations or History. Compare each tail, reserved AWB and settlement with its pre-upgrade record.
- As a Site Administrator, expedite one commercial and one empty flight. Inspect the timestamps, aircraft, AWBs, fuel, maintenance and settlement. Repeat with new dispatch disabled and verify that a dispatch-only user cannot expedite.
- Run a representative 20-flight staging cohort with overlap, simultaneous arrivals and settlement retries before authorizing an operating limit. Perform production activation separately after review.

The automated and browser checks use isolated SQLite files and deterministic due times. They do not certify the production deployment or establish authoritative aircraft performance.

## Local verification and load measurement

Run `python tools/run_tests.py test_otto` for the isolated lifecycle and real-browser cases. The lifecycle test releases 20 simultaneous legacy flights, injects a fault after a freight delivery write, verifies rollback, and races two workers on the retry. It also moves a retained AWB on an exact SOC sector after booking-mode changes, checks human accounting parity, and tests cancellation and ownership protection.

Run `python tools/benchmark_otto.py` for a synthetic cohort of 20 flights. In one local run, the Live Map endpoint took a median of 25.20 ms while idle and 30.86 ms with 20 enroute flights. The enroute response was 6,355 bytes. A full-network search filtered by ready aircraft and eligible freight took a median of 86.96 ms. The worker processed 60 transitions in about 710 ms across bounded batches, with no failures. These timings include the normal endpoint overhead on this test host. The browser test displays 20 automated aircraft on both the flat map and globe, calculates an International Date Line crossing, and checks independent visibility and the aircraft's transition to parked after expedited settlement.

For waypoint workloads run `python tools/benchmark_otto.py --ofp`. In an isolated run with 20 OFPs and 39 intermediate fixes each, the normal refresh was 6.9 KB and took a median 24.0 ms. The one-time geometry batch was 35.9 KB and took a median 24.6 ms. All 60 worker transitions completed in about 584 ms without retries. SimBrief generation with an authorized account remains part of owner staging acceptance.
