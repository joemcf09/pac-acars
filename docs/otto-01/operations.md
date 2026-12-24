# OTTO-01 Staff cargo operations

Otto simulates scheduled cargo legs that Staff explicitly release. It runs on the PAC server without a flight simulator. The feature starts disabled. A first staging trial should use existing PAC freight and serviceable aircraft in an isolated copy of the logbook.

## Dispatch

1. In **Staff → Feature Management → Otto cargo flights**, a Site Administrator enables dispatch and chooses the maximum number of committed flights. The default is 10. The control accepts 1–100. A deployment's operating limit should be chosen after reviewing its staging load.
2. Grant **Inspect Otto flights** and **Dispatch and recover Otto flights** to the appropriate Staff role. Staff Observers can inspect status and history. Each change requires a signed-in browser, and release, recovery and policy changes use server-side authorization.
3. In **Staff → Operations → Otto Cargo Flights**, search by flight number or airport. Select the departure, an eligible aircraft already at the origin, and freight from Cargo Transfer. Preview the load, estimated block fuel, timing, capacity, expenses and revenue. Confirm the exact preview to commit.
4. Legacy dispatch accepts immediate or a future UTC departure. It creates an operation ID linked to the reusable route; another pilot can use the route with other eligible resources under normal booking rules. SOC dispatch holds the exact published sector and revision. It uses published timing and existing booking and expiration checks. Otto leaves the selected airline booking mode under the existing SOC control.
5. Refresh the Staff list to inspect phases, ETA, the freight manifest and audit events. To make the next leg, wait for the first to settle, then select a new eligible departure and release it separately. Both direct and onward cargo use the original AWB. Check current fleet location, serviceability and restrictions again on every leg.

An airline in legacy mode can use eligible routes such as VHHH–PANC. SOC offers follow ordinary published availability and the existing Mainline and Feeder eligibility rules. For staging, verify VHHH–PANC–KCVG under the available mode and use an eligible Mainline or Feeder equivalent for SOC. Existing PAC Heavy types do not become eligible for SOC by enabling Otto. Interline-specific custody, managed ACMI departures, and routes requiring an airspace acknowledgement stay in their respective human workflows. A tail must have modeled fuel capacity and enough available payload at planned fuel. Time and fuel come from the PAC fleet planning model and published SOC block where applicable. The airborne estimate subtracts the same 25-minute taxi allowance used by PAC's planning model.

## Recovery and disablement

A preview reserves nothing. Successful confirmation takes the aircraft, AWBs and exact dated sector when applicable in one SQLite transaction. A released tail remains protected while waiting for departure, traveling or awaiting successful settlement. Lowering the cap affects new commitments. Disabling Otto stops new dispatch and preserves existing releases through completion.

Before planned departure, an authorized dispatcher can cancel with a reason. Cancellation atomically returns the freight using Cargo Transfer and frees the tail and dated-sector claim. If a flight reaches due departure before the worker processes it, cancellation closes at the due time. Continued execution catches up after a restart or a booking-mode change using the original simulated UTC timestamps. The worker writes processing times separately.

An arrival failure leaves its phase and claims in place. The shared worker retries with increasing delay, up to six attempts. Inspect the recorded issue and address the underlying problem through the applicable Staff workflow. An authorized dispatcher can request a retry with a reason. In-flight releases do not offer cancellation or a forced completion control. Allow the worker to reconcile committed releases before rolling back application code. Preserve all Otto tables and history in the logbook backup. Use a database restore only under the site's existing backup and recovery procedure.

## Accounting and safety boundary

Otto and human bookings use the same freight terms and flight economics. The tariff continues to exclude transfer-marked AWBs from its chargeable calculation. Cost-plus continues to calculate the flight-level amount for the sector using the existing quote, carried load and explicitly prepaid recovery treatment. The resulting flight may be a company expense with zero revenue. Otto neither uses a shipment's document value as revenue nor changes the revenue rule according to the operator.

A controlled native transfer-only fixture retained the same AWB from VHHH through PANC to KCVG. The human tariff calculated $0 on both legs. The cost-plus configuration calculated positive flight-level amounts on both legs. These results show how current pricing distinguishes flight records. They do not establish whether a particular multi-leg shipment incurred distinct customer charges or whether a customer receivable was recognized more than once. The existing AWB moves and documentary amounts do not provide sufficient evidence of that recognition. Treat multi-sector shipment-level recognition as unresolved before any production use that requires that guarantee. Validate that the intended staging cargo and pricing scenario is allowed by the operator's commercial policy.

Only one completed operation is counted for each release. The arrival transaction writes cargo movement, location, maintenance, cycles, modeled fuel, and the company's flight result before completion becomes visible. A replay does not write another flight or financial transaction. The result contributes to company Finance and treasury once. Otto has no human PIREP, pilot wallet compensation, rank, public crew totals or company human flight hours. Modeled crew expense remains an operating cost where the human company cost model includes it.

## Operator acceptance

- In staging, use a signed-in Staff dispatcher to release an existing cargo load in legacy mode with SOC disabled, and repeat an equivalent case against an eligible dated SOC departure. Compare outcomes against the same human accounting inputs.
- Verify distinct ownership with a competing human booking, a held shipment, two releases targeting the same SOC sector, and separately eligible flights on the same legacy route. Change booking mode with a committed Otto flight and verify recovery.
- Move a freight order onward through PANC, preserving the AWB and holding it for the next leg. Reconcile attributable company operating results, fuel, maintenance and fleet location. Check human-facing metrics and compensation.
- Run a representative 20-flight staging cohort with overlap, simultaneous arrivals and settlement retries before authorizing an operating limit. Perform production activation separately after review.

The automated and browser checks use isolated SQLite files and deterministic due times. They do not certify the production deployment or establish authoritative aircraft performance.

## Local verification and load measurement

Run `python tools/run_tests.py test_otto` for the isolated lifecycle and real-browser cases. The lifecycle test releases 20 simultaneous legacy flights, injects a fault after a freight delivery write, verifies rollback, and races two workers on the retry. It also moves a retained AWB on an exact SOC sector after booking-mode changes, checks human accounting parity, and tests cancellation and ownership protection.

Run `python tools/benchmark_otto.py` for representative endpoint and catch-up measurements. One local run compared the warmed median of 12 calls per endpoint, using the same isolated database and fixtures, with Otto disabled and with 20 committed releases:

| Endpoint or operation | Disabled or idle | 20 commitments |
| --- | ---: | ---: |
| Bootstrap | 70.69 ms | 40.55 ms |
| Staff Otto history | 24.48 ms | 23.68 ms |
| ACARS app hello | 125.32 ms | 64.58 ms |
| Communications Center | 20.35 ms | 11.25 ms |
| Live Map | 30.67 ms | 20.97 ms |
| Human load sheet | 514.69 ms | 437.87 ms |
| Cargo review with Otto enabled | 59.71 ms | 58.12 ms |

The idle worker check took 10.48 ms median. Catch-up processed 60 transitions for the 20 one-AWB flights in 738.89 ms over three bounded batches, with no recorded failures. The SQLite trace counted 180 UPDATE and 80 INSERT callbacks, including trigger callbacks. The 15-second shared scheduler tick reads the due index while idle. Progress and ETA are calculated from stored times without telemetry writes. The timings reflect a single local run, including ordinary runtime and cache noise. Use representative owner staging traffic to measure contention and select an operational cap.
