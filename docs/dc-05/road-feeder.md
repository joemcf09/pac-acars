# DC-05 automatic road feeders

Staff can set **Maximum road feeder distance** in **Cargo Demand Management → Advanced**. The default is 300 nautical miles and the permitted range is 0–500. **Road-feeder demand** remains an independent tender-volume control, with its existing 12% default. Zero removes new feeder paths and tenders from the next planning or stocking calculation. The distance is part of the demand graph cache key. Existing road instructions, released bookings and freight retained aboard at a technical stop keep their authorizations.

## Dispatch and settlement

- Human Unified Persistent Cargo planning proposes a packed load automatically. Pilots can edit the whole-AWB selection. An intentionally empty request with eligible freight requires confirmation. Otto uses the same route and physical-loading rules in automatic, manual and rotation planning. The Otto schedule list reuses station stock to show route-compatible weight. Both load planners use a compact badge such as **KLAX via KSFO — Road feeder, 293 nm**. Freight Opportunities carries the same routing into its recovery and flight-selection links.
- A dated departure in the booking window with eligible equipment, available lift and delivery no later than the feeder protects the direct or onward air option. A reusable or published lane alone has no such authority. The check uses current aircraft readiness, compatible customer service and a payload estimate. Lift can change after release. Existing planned air connections, export paths, explicit road instructions, partner custody and signed manifests are protected.
- New feeders must satisfy progress and the existing 1.45 total-distance detour limit. PAC uses contiguous-US airport geography, excludes known offshore facilities without a supported road connection, and screens for standard handling and local custody. The PAC airport data puts KSFO and KLAX approximately 293 nm apart. The I‑5 and connecting highway network makes this a plausible example. The application uses airport-to-airport distance, supported geography and an estimated allowance. Individual road mileage, traffic, ferry service and highway restrictions are outside the model. [Caltrans Interregional Transportation Strategic Plan](https://dot.ca.gov/-/media/dot-media/programs/transportation-planning/documents/itspaddendum_final-a11y.pdf#page=51).
- The shared packer verifies whole AWBs, position limits, equipment, loaded weight and volume. With many candidates, planning first checks a priority-ordered group and then tests the remaining candidates against the available space. Pilot-held and achievable commitments retain priority, followed by direct delivery, onward air and road eligibility. DC-05 discretionary moves still require the original manual acknowledgement.
- On release, PAC retains the authorized road leg with the manifest. A qualifying arrival records the accepted air movement, estimated ground journey, and final commercial delivery once under the original AWB. New inferred feeders use the existing 12-hour ground allowance for the delivery estimate and deadline. A diversion returns the freight to the normal exception workflow. The worker has no independent truck dispatch or proof-of-delivery event. The simulation settles the air and road movement atomically and applies the modeled allowance to lateness.
- Freight revenue remains tied to the original commercial entitlement and its unreconciled portion. PAC accounts for existing operating and handling expenses and has no separate trucking tariff, distance-based trucking expense or fuel estimate. Replay contribution excludes ground costs the model cannot recognize.

## Staging and production decision

Start isolated staging with **0 nm**, retain a copy of the initialized database, and compare direct loads and in-progress receipts before enabling new feeders. Exercise the owner scenario with an available KCVG–KLAX AWB, a KCVG–KSFO flight, and the same stock under 0 nm, 280 nm, 300 nm and 400 nm. Check the selected airway bill, estimated deadline, original terms, ULD tare, and route evidence at planning and release. Lower the setting to zero after release and verify the booked feeder still settles once. Test a confirmed earlier direct flight, a speculative direct flight, competing human and Otto releases, and the same workflows through ACARS.

Use **300 nm and 12% only in staging** for the initial trial. Keep new feeders at **0 nm** if deploying before a separate production activation decision. The current schema inherits 300 nm when no saved value exists, so save 0 nm before opening commercial dispatch on a newly upgraded instance. The 25% demand setting and 400 nm radius did not establish a basis for production use.

## Matched replay

The same 43 departures over 30 days and 128 over 90 days operated under three matched demand seeds. The simulated roster includes fixed tail repositioning. Scenario A runs the existing DC-05 draft at commit 6a4986f. B enables the improved allocation with 300 nm and 12% tender demand. C raises the tender share to 25%. D uses 400 nm at 12%. Additional road tenders in C come from the same seeded set of potential tenders. These are corridor fixtures with intermittent reusable direct services. The separate acceptance tests exercise confirmed dated lift. Averages below summarize the complete [replay records](road-feeder-replays.jsonl).

| Days | Scenario | Empty | Weight load | Volume load | Direct | Road | Final AWBs | Late | Expired | Air transfers | Contribution | Dispatch p95 per run |
| ---: | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 30 | A | 9.3 | 8.47% | 8.98% | 75.0 | 26.7 | 101.7 | 3.7 | 0 | 0 | −$2.271m | 196 ms |
| 30 | B | 5.3 | 8.69% | 9.23% | 27.0 | 76.7 | 103.7 | 0 | 0 | 0 | −$2.252m | 49 ms |
| 30 | C | 2.7 | 9.81% | 10.43% | 27.0 | 98.3 | 125.3 | 0 | 0 | 0 | −$2.158m | 110 ms |
| 30 | D | 6.0 | 8.69% | 9.23% | 24.7 | 79.0 | 103.7 | 0 | 0 | 0 | −$2.252m | 84 ms |
| 90 | A | 32.0 | 8.02% | 8.53% | 222.3 | 75.3 | 297.7 | 14.0 | 0 | 0 | −$6.872m | 144 ms |
| 90 | B | 18.7 | 8.07% | 8.58% | 77.7 | 223.0 | 300.7 | 0 | 0 | 0 | −$6.860m | 59 ms |
| 90 | C | 10.3 | 9.25% | 9.84% | 77.7 | 293.0 | 370.7 | 0 | 0 | 0 | −$6.565m | 62 ms |
| 90 | D | 20.0 | 8.07% | 8.58% | 73.3 | 227.3 | 300.7 | 0 | 0 | 0 | −$6.860m | 68 ms |

The treasury flight ledger reconciled to the cent in all 24 runs. B completed three additional AWBs per seed over 90 days and eliminated 14 late deliveries per seed. It also moved roughly 145 deliveries from direct air to road, so the original direct-delivery mix did not hold. C added 70 completed AWBs over B from the higher tender volume. D shifted more shipments to road and ended with the same final delivery count as B. All cases lost money on the modeled roster before truck expenses. The results support staging the owner scenario and leave the direct-delivery and sustainable-profit acceptance criteria open.

## Concurrent performance

The concurrent fixture ran two signed-in human load planners, Staff Otto options and commit, the Otto transition worker, and ACARS hello against the same SQLite database. It sampled 20 calls per worker against 59 AWBs in a reusable schedule. Shared-host contention affects the wall-clock numbers. The active profile lets planners pack substantially more eligible freight.

| Request | 0 nm p95 wall | 300 nm p95 wall | 0 / 300 nm median SQL statements | 0 / 300 nm median thread CPU |
| --- | ---: | ---: | ---: | ---: |
| Human load sheet, session 1 | 695 ms | 928 ms | 35 / 39 | 88 / 126 ms |
| Human load sheet, session 2 | 670 ms | 962 ms | 35 / 39 | 99 / 118 ms |
| Otto options and release | 387 ms | 392 ms | 1,035 / 1,036 | 38 / 43 ms |
| Otto worker | 129 ms | 213 ms | 3 / 3 | 6 / 7 ms |
| ACARS hello | 552 ms | 784 ms | 28 / 28 | 61 / 57 ms |

The worker completed three transitions per profile. The sample recorded no SQLite busy interruptions or HTTP 503s. The human and ACARS p95 increases warrant an isolated staging latency comparison against PAC traffic. Dated schedule lookups are scoped to relevant airports and a seven-day window. The reusable fixture had zero dated departure queries in both profiles. See [raw concurrency results](road-feeder-performance.jsonl).

Reproduce with [the replay runner](../../tools/replay_road_feeder.py) and [the concurrent benchmark](../../tools/benchmark_road_feeder.py). Run scenario A with PAC_ROAD_BASELINE_ROOT pointing at a clean checkout of 6a4986f. B, C and D run from the current checkout.
