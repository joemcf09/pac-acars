# DC-04H VHHH corridor economic sensitivity

This is an offline replay of VHHH–PANC–KCVG and VHHH–PANC–KLAX. Across six demand floors and four service patterns, dedicated capacity failed to break even. The published corridor lost **$11,965,109 in recorded operating contribution**. The exact reference rerun reproduced that result. The added widebody schedules accounted for $11,251,639 of the loss and the other corridor flights accounted for $713,470. FIN-03 aircraft allocation would increase the loss on the added widebodies to $14,867,459. This allocation is an economic expense alongside recorded flight costs.

## How the $11.97M loss arose

| Reference scope, 14 days | Recorded revenue | Operating cost | Operating contribution |
| --- | ---: | ---: | ---: |
| Dedicated through schedules, all completed sectors | $4,788,124 | $16,039,763 | −$11,251,639 |
| Other flights in the original corridor scope | $5,189,709 | $5,903,179 | −$713,470 |
| Original corridor scope | $9,977,833 | $21,942,942 | −$11,965,109 |

The dedicated costs included **$15,791,193 before weight-dependent handling** and $248,570 of handling. Fuel was $9,490,527, maintenance $3,394,170 and crew $1,626,561. Landing and navigation fees made up the remaining $1,279,935. The two domestic loops added a net $1,506,216 in operating losses. Both schedules used the same transpacific trunk, with departures 30 minutes apart. The 28 outbound aircraft had 8,201,200 lb of achievable payload and carried 644,086 lb, or 7.9%. The 26 completed transpacific returns carried 273,179 lb, or 3.6% of their achievable payload. The two return cycles still open at the exact reference cutoff are included through their last completed sector. The six-target study settles them using a separate runout.

| Cause | What the reference established |
| --- | --- |
| Generated supply | The regional floor was 120,000 lb/day, or 1.68M lb over 14 days. The worker tendered about 1.59M lb and admitted 1.57M lb of North American commercial freight, only 15,320 lb of which was separately tagged strategic supplement. Ordinary demand credited against the floor. The target and all admitted regional freight were small relative to 8.20M lb of offered trunk payload. |
| Destination distribution | The 28 trunk departures encountered and loaded 644,086 lb available under their endpoint-specific release rules. KCVG received 589,325 lb and KLAX 54,761 lb. That left 926,071 lb of admitted North American freight outside the dedicated through manifests. A regional weight target did not guarantee a KCVG/KLAX split or a ready origin bank. |
| Missed connections | All 644,086 lb collected by the dedicated through departures reached its final destination. Those shipments stayed aboard at PANC. The monitored North American cohort ended with 447,300 lb withdrawn and 478,771 lb open. Those amounts reflect freight outside the completed through manifests. They do not measure connections missed by freight that remained aboard. |
| Low utilization | Ten outbound and fourteen transpacific return sectors were empty. The outbound trunks and their returns together accounted for $9,745,423 of recorded operating loss before feeder legs. The transpacific return recorded just $419,843 of revenue against $4,885,217 of operating cost. |
| Aircraft allocation | The roster required four prepositioned B748Fs versus two available at the start of the fixture. The checked-in catalogue has no common aircraft type for the VHHH–PANC and PANC–KLAX sectors. PAC7009 and PAC1470 needed a temporary B748F route eligibility change inside the replay. Existing dispatch performance and loading checks still applied. The four-tail roster is a conditional cost and capacity case. |
| Financial recognition | AWB effects reconciled to the exact operation cents and the treasury bridge balanced. The broad corridor's underlying $9,977,828.31 of recognized AWB effects rounds by flight to $9,977,833 of recorded revenue. There were zero overlapping paid intervals and no frozen-term overpayments. One 2,500 lb Interline AWB had unresolved external entitlement on two domestic sectors. Its $4,665 and $5,765 document quotes were excluded from recognized revenue. Those quotes are estimates. Native through freight deferred recognition until the onward leg and arrived intact. The full network's treasury moved by −$5,673,087.05 in the same window. |

The categories interact. For example, insufficient endpoint-compatible cargo drives low utilization, and the same unused capacity appears in both measures. The financial bridge attributes dollars to sectors and booked costs. It cannot assign independent additive losses to every demand and capacity cause.

## Matched demand runs

Each run uses the same empty opening inventory, 2,000,000 lb VHHH warehouse and 85% native admission ceiling, Balanced access-only demand, the checked-in PAC catalogue, seed 231, 14 daily launch windows from 10 November 2026 UTC, and a two-day runout for remaining sectors. This is one simulated roster and one seed, without an owner-authorized snapshot of live inventory or flying activity. For runs with warehouse transfers, ordinary stocking and the background roster continued during runout. The final delivery and expiry columns track the native VHHH cohort admitted during the original launch window. The six floors were allocated 100% to North America for the supplement. Existing ordinary freight retained its own distribution and was eligible to satisfy the floor. Targets of 200,000 and 300,000 lb/day exceed the 150,000 lb/day Staff limit. They were tested by lifting the validation bound inside the isolated runner.

- **One daily Otto** runs the round trip VHHH–PANC–VHHH with two alternating B748Fs. It uses the existing background PANC feeder roster for connecting AWBs.
- **Two daily, unload** flies one B748F round trip via PANC to each of KCVG and KLAX. Freight unloads at Anchorage and can rebook onto the next eligible flight, including a background feeder. The downstream widebodies and their returns operate in both dedicated corridor cases.
- **Mixed Human/Otto** adds a human B77F VHHH–PANC round trip three times per week and a human MD11F PANC–KLAX round trip three times per week to the daily Otto roster.
- **Two daily, through** keeps compatible AWBs aboard during the outbound PANC technical stop. An empty outbound segment has no protected cargo manifest, so the existing replay may let the onward aircraft load ordinary PANC freight. The return sectors are commercial and the aircraft comes back to VHHH via PANC.

Payload allowance comes from the PAC dispatch performance and route/fuel calculation. The model applies actual whole-AWB and handling compatibility checks and effective deck volume. For example, the B748F can dispatch 292,900 lb on the outbound VHHH–PANC sector and 295,000 lb on PANC–KCVG, with 769.4 m³ of effective cargo volume per sector. Those figures are fixture limits before allowing for a particular commodity mix. Settlement used calibrated frozen rates on PAC chargeable weight. Demand, loading and delivery measures use gross physical weight. The same tariff, fuel, maintenance and crew assumptions apply to all runs. Fuel uses the PAC release estimate for each route, at the recorded fixture price of $3.25/gal, and target block times. The replay does not include actual winds, day-of-operation fuel use or irregular turnaround costs. The study includes returns and feeder sectors. Allocated contribution subtracts FIN-03 ownership/lease allocation from operating contribution. No lease cash payment fell due in this short fixture, which schedules the first due date 30 days after opening. The retained results include the network treasury record and scope-specific revenue reconciliation. [PAC fleet standards](../../data/fleet.json), [DC-04 tariff calibration](../../data/cargo_tariffs.json), [replay inputs](network-replay-inputs.json).

### Original loss by dedicated sector

| Sector | Flights | Payload / cube | Revenue $k | Operating cost $k | Operating contribution $k | Allocated contribution $k |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| VHHH–PANC | 28 | 7.9% / 7.4% | 0.0 | 5,280.0 | −5,280.0 | −6,472.4 |
| PANC–VHHH | 26 | 3.6% / 2.3% | 419.8 | 4,885.2 | −4,465.4 | −5,567.0 |
| PANC–KCVG | 14 | 17.0% / 15.4% | 2,713.9 | 1,680.1 | 1,033.8 | 677.1 |
| KCVG–PANC | 13 | 35.1% / 39.9% | 806.9 | 1,597.8 | −790.9 | −1,122.1 |
| PANC–KLAX | 14 | 20.8% / 21.0% | 653.2 | 1,347.9 | −694.7 | −1,024.9 |
| KLAX–PANC | 13 | 19.4% / 21.3% | 194.1 | 1,248.6 | −1,054.5 | −1,358.2 |

The Anchorage–Cincinnati sector recorded the deferred through revenue for those AWBs. Its positive sector contribution is part of the four-leg result.

### All demand and service cases

| Service pattern | Floor lb/day | NA admitted klb | NA final delivered klb | NA expired klb | NA open klb | Trunk payload / volume | Added flights revenue $k | Operating cost $k | Operating contribution $k | Allocated contribution $k |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Daily Otto | 15,000 | 1,091.0 | 640.8 | 282.7 | 167.4 | 36.2% / 30.3% | 3,081.4 | 5,357.5 | −2,276.1 | −3,390.0 |
| Daily Otto | 50,000 | 1,091.0 | 640.8 | 282.7 | 167.4 | 36.2% / 30.3% | 3,081.4 | 5,357.5 | −2,276.1 | −3,390.0 |
| Daily Otto | 100,000 | 1,164.7 | 668.8 | 359.6 | 136.3 | 35.6% / 29.5% | 3,294.7 | 5,357.9 | −2,063.2 | −3,177.0 |
| Daily Otto | 150,000 | 1,076.4 | 569.5 | 357.8 | 149.1 | 35.9% / 29.6% | 3,193.8 | 5,358.2 | −2,164.4 | −3,278.2 |
| Daily Otto | 200,000 | 1,092.6 | 596.6 | 324.2 | 171.9 | 35.6% / 29.5% | 3,085.3 | 5,356.0 | −2,270.7 | −3,384.6 |
| Daily Otto | 300,000 | 1,184.5 | 475.5 | 562.9 | 146.1 | 36.8% / 32.1% | 3,277.8 | 5,357.1 | −2,079.3 | −3,193.1 |
| Two daily, unload | 15,000 | 2,925.7 | 2,336.6 | 94.2 | 494.9 | 35.6% / 30.8% | 10,059.3 | 16,856.5 | −6,797.2 | −10,555.8 |
| Two daily, unload | 50,000 | 2,925.7 | 2,336.6 | 94.2 | 494.9 | 35.6% / 30.8% | 10,059.3 | 16,856.5 | −6,797.2 | −10,555.8 |
| Two daily, unload | 100,000 | 2,925.7 | 2,336.6 | 94.2 | 494.9 | 35.6% / 30.8% | 10,059.3 | 16,856.5 | −6,797.2 | −10,555.8 |
| Two daily, unload | 150,000 | 2,925.7 | 2,336.6 | 94.2 | 494.9 | 35.6% / 30.8% | 10,059.3 | 16,856.5 | −6,797.2 | −10,555.8 |
| Two daily, unload | 200,000 | 2,928.1 | 2,337.3 | 98.7 | 492.0 | 35.5% / 30.8% | 10,315.0 | 16,856.6 | −6,541.6 | −10,300.2 |
| Two daily, unload | 300,000 | 2,891.4 | 2,132.8 | 249.4 | 509.2 | 35.0% / 30.3% | 9,903.7 | 16,849.0 | −6,945.3 | −10,703.9 |
| Mixed Human/Otto | 15,000 | 1,652.7 | 803.0 | 541.5 | 308.2 | 37.6% / 30.9% | 4,727.2 | 8,197.1 | −3,469.9 | −5,099.7 |
| Mixed Human/Otto | 50,000 | 1,652.7 | 803.0 | 541.5 | 308.2 | 37.6% / 30.9% | 4,727.2 | 8,197.1 | −3,469.9 | −5,099.7 |
| Mixed Human/Otto | 100,000 | 1,652.7 | 803.0 | 541.5 | 308.2 | 37.6% / 30.9% | 4,727.2 | 8,197.1 | −3,469.9 | −5,099.7 |
| Mixed Human/Otto | 150,000 | 1,618.5 | 819.3 | 544.4 | 254.7 | 37.5% / 30.9% | 4,747.6 | 8,195.5 | −3,448.0 | −5,077.7 |
| Mixed Human/Otto | 200,000 | 1,650.0 | 798.2 | 599.0 | 252.7 | 37.7% / 31.0% | 4,709.1 | 8,196.7 | −3,487.6 | −5,117.3 |
| Mixed Human/Otto | 300,000 | 1,831.4 | 861.5 | 639.2 | 330.6 | 37.2% / 31.7% | 4,905.2 | 8,185.1 | −3,280.0 | −4,909.7 |
| Two daily, through | 15,000 | 1,599.2 | 704.2 | 634.3 | 260.7 | 8.6% / 8.2% | 4,884.9 | 16,628.8 | −11,743.8 | −15,502.4 |
| Two daily, through | 50,000 | 1,599.2 | 704.2 | 634.3 | 260.7 | 8.6% / 8.2% | 4,884.9 | 16,628.8 | −11,743.8 | −15,502.4 |
| Two daily, through | 100,000 | 1,597.0 | 685.7 | 636.4 | 274.9 | 8.4% / 8.0% | 5,284.6 | 16,645.4 | −11,360.8 | −15,119.4 |
| Two daily, through | 150,000 | 1,597.0 | 685.7 | 636.4 | 274.9 | 8.4% / 8.0% | 5,284.6 | 16,645.4 | −11,360.8 | −15,119.4 |
| Two daily, through | 200,000 | 1,695.9 | 685.6 | 719.9 | 290.4 | 8.4% / 7.8% | 5,021.7 | 16,615.1 | −11,593.4 | −15,352.0 |
| Two daily, through | 300,000 | 1,713.0 | 681.6 | 770.4 | 261.0 | 8.3% / 7.7% | 5,082.3 | 16,639.2 | −11,556.9 | −15,315.5 |

Freight columns track VHHH-origin commercial freight from the first 14 days, including freight flown by the background network. Added flight financials relate to dedicated aircraft sectors, including return and onward payload unrelated to the native cohort. Gross-payload and cube percentages use dispatched allowance and effective hold volume. Open includes freight still in the custody chain after runout.

### Per-sector economics at the 150,000 lb/day North American floor

| Service and aircraft | Sector | Flights | Revenue $k/flight | Operating cost $k/flight | Operating contribution $k/flight | Final delivered klb/flight | Payload / cube | Allocated break-even klb | Achievable weight / observed mix klb |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Daily Otto B748F | VHHH–PANC | 14 | 201.5 | 193.0 | 8.5 | 39.3 | 35.9% / 29.6% | 122.0 | 292.9 / 292.9 |
| Daily Otto B748F | PANC–VHHH | 14 | 26.6 | 189.7 | −163.1 | 3.4 | 14.7% / 10.8% | 405.8 | 295.0 / 295.0 |
| Two daily, unload B748F | VHHH–PANC | 28 | 260.5 | 193.0 | 67.5 | 57.9 | 35.6% / 30.8% | 94.0 | 292.9 / 292.9 |
| Two daily, unload B748F | PANC–VHHH | 28 | 12.3 | 187.9 | −175.6 | 2.0 | 3.7% / 2.7% | 213.7 | 295.0 / 295.0 |
| Two daily, unload B748F | PANC–KCVG | 14 | 69.1 | 123.3 | −54.1 | 58.9 | 37.2% / 37.4% | 248.1† | 295.0 / 293.1 |
| Two daily, unload B748F | KCVG–PANC | 14 | 34.5 | 122.7 | −88.2 | 20.5 | 33.6% / 38.3% | 486.3† | 295.0 / 258.7 |
| Two daily, unload B748F | PANC–KLAX | 14 | 53.2 | 98.4 | −45.2 | 23.8 | 34.0% / 30.4% | 244.6 | 295.0 / 295.0 |
| Two daily, unload B748F | KLAX–PANC | 14 | 16.0 | 97.9 | −81.9 | 9.7 | 30.9% / 28.5% | 958.5 | 295.0 / 295.0 |
| Mixed Human/Otto B77F | VHHH–PANC | 6 | 234.0 | 152.2 | 81.8 | 47.4 | 43.4% / 37.5% | 79.3 | 224.9 / 224.9 |
| Mixed Human/Otto B77F | PANC–VHHH | 6 | 6.0 | 147.7 | −141.7 | 1.0 | 6.6% / 5.5% | 531.6 | 224.9 / 224.9 |
| Mixed Human/Otto MD11F | PANC–KLAX | 6 | 50.6 | 86.5 | −35.9 | 21.5 | 37.9% / 35.7% | 139.2 | 197.5 / 197.5 |
| Mixed Human/Otto MD11F | KLAX–PANC | 6 | 19.2 | 86.1 | −66.9 | 6.2 | 33.7% / 32.0% | 369.9 | 197.5 / 197.5 |
| Mixed Human/Otto B748F | VHHH–PANC | 14 | 180.1 | 193.0 | −12.9 | 41.6 | 35.6% / 28.7% | 135.9 | 292.9 / 292.9 |
| Mixed Human/Otto B748F | PANC–VHHH | 14 | 26.3 | 189.9 | −163.6 | 3.8 | 16.3% / 11.5% | 461.9 | 295.0 / 295.0 |
| Two daily, through B748F | VHHH–PANC | 28 | 0.0 | 188.7 | −188.7 | 0.0 | 8.4% / 8.0% | — | 292.9 / 292.9 |
| Two daily, through B748F | PANC–VHHH | 28 | 14.6 | 187.9 | −173.3 | 2.5 | 3.8% / 2.6% | 185.7 | 295.0 / 295.0 |
| Two daily, through B748F | PANC–KCVG | 14 | 206.8 | 120.6 | 86.3 | 55.2 | 20.4% / 18.9% | 42.2 | 295.0 / 295.0 |
| Two daily, through B748F | KCVG–PANC | 14 | 67.4 | 123.0 | −55.6 | 37.3 | 35.6% / 40.9% | 243.5† | 295.0 / 256.8 |
| Two daily, through B748F | PANC–KLAX | 14 | 48.2 | 95.9 | −47.8 | 27.7 | 18.6% / 18.8% | 141.6† | 295.0 / 292.2 |
| Two daily, through B748F | KLAX–PANC | 14 | 25.8 | 96.3 | −70.5 | 17.8 | 20.9% / 22.2% | 319.6 | 295.0 / 276.8 |

Final deliveries are credited where the AWB reached its commercial destination. A sector may earn a partial fee without delivering the AWB. Settlement defers native through recognition at the technical stop until verified onward progress, so the first sector has no independent break-even payload. A dash means the relevant yield or observed mix could not be established. The † figures use recorded revenue and leave unresolved external amounts unpaid.

### Complete rotations at the 150,000 lb/day North American floor

| Service and return path | Closed | Revenue $k/rotation | Operating cost $k/rotation | Operating contribution $k/rotation | Allocated contribution $k/rotation | Final delivered klb/rotation | Payload / cube | Launch break-even klb | Launch mix capacity klb |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Daily Otto · PANC trunk B748F | 14 | 228.1 | 382.7 | −154.6 | −234.2 | 42.7 | 25.3% / 20.2% | 151.1 (13/14) | 246.8 |
| Two daily, unload · KCVG via PANC | 14 | 351.0 | 626.3 | −275.2 | −405.8 | 143.8 | 26.6% / 26.4% | 230.3–241.0† (13/14) | 262.5 |
| Two daily, unload · KLAX via PANC | 14 | 367.5 | 577.8 | −210.3 | −348.2 | 88.9 | 26.9% / 24.0% | 225.9 (13/14) | 275.0 |
| Mixed Human/Otto · PANC trunk B748F | 14 | 206.4 | 382.9 | −176.6 | −256.1 | 45.3 | 25.9% / 20.1% | 150.1 (13/14) | 242.6 |
| Mixed Human/Otto · PANC trunk B77F | 6 | 240.0 | 299.8 | −59.8 | −137.9 | 48.4 | 25.0% / 21.5% | 133.1 (6/6) | 213.1 |
| Mixed Human/Otto · KLAX feeder MD11F | 6 | 69.8 | 172.6 | −102.8 | −110.7 | 27.7 | 35.8% / 33.8% | — | — |
| Two daily, through · KCVG via PANC | 14 | 274.2 | 620.6 | −346.3 | −476.9 | 92.5 | 17.7% / 18.5% | 161.1 (12/14) | 292.9 |
| Two daily, through · KLAX via PANC | 14 | 103.3 | 568.4 | −465.1 | −603.1 | 50.6 | 12.3% / 12.0% | 169.0 (6/14) | 292.9 |

The rotation break-even column is the median across rotations with an estimable result, followed by the number estimable. Its denominator is the observed net incremental revenue on originating North American AWBs aboard at VHHH, at the same recognized yield, mix and path. It holds other revenue, backhaul and planned costs fixed and includes modeled handling and FIN-03 allocation. Launch capacity uses weight and cube along the carriage path of those AWBs. At PANC, rebooked AWBs can settle on another tail. The break-even of a particular tail includes only the revenue actually recognized on that rotation. Sector break-even uses its own observed revenue and handling and also includes FIN-03 allocation. Where † marks a range, unresolved external amounts remain unpaid and the calculation brackets attributing zero to all observed handling cost to the launch freight. Both ends use the same booked tariffs, revenue, and expenses. These estimates depend on observed yields and carriage. A required payload above the corresponding dispatch or mix capacity is physically infeasible in that case.

The MD11F feeder starts at Anchorage. Using both legs of the six feeder rotations and holding the recorded return economics fixed, it would need an average of 253,267 lb departing Anchorage at the observed outbound yield and handling rate. The achieved average was 74,933 lb against a dispatch allowance of 197,500 lb.

### PANC transfer evidence at the 150,000 lb/day North American floor

| Service pattern | Endpoint | Unloaded klb | Timely direct boarding klb | Late direct boarding klb | Other path klb | Time window without boarding klb | No timely direct window observed klb |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Daily Otto | KCVG | 399.5 | 34.1 | 144.6 | 0.0 | 80.0 | 140.8 |
| Daily Otto | KLAX | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |
| Two daily, unload | KCVG | 864.1 | 327.4 | 510.6 | 11.8 | 14.4 | 0.0 |
| Two daily, unload | KLAX | 49.2 | 18.7 | 0.9 | 0.0 | 29.7 | 0.0 |
| Mixed Human/Otto | KCVG | 487.8 | 111.9 | 88.0 | 0.0 | 236.6 | 51.4 |
| Mixed Human/Otto | KLAX | 13.6 | 7.0 | 4.6 | 0.0 | 2.0 | 0.0 |
| Two daily, through | KCVG | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |
| Two daily, through | KLAX | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |

This diagnostic starts at verified intermediate warehouse unload and considers the direct feeder flights that actually operated in the replay. A flight must depart after unloading and arrive by the frozen deadline. An open time window establishes timing only. It gives no assurance of weight, cube, handling compatibility, release or priority. A deadline extending past the runout can hide a later opportunity. Through AWBs still aboard at PANC are excluded from this table. The retained results also record any unclassified deadline weight.


## Scheduling dependencies and decision

The daily Otto B748F lost $2.06M–$2.28M in operating contribution across the tested floors over 14 launch days and runout. Its best observed delivery was 668,765 lb at 100,000 lb/day. At 300,000 lb/day, the worker added 271,163 lb of strategic freight, yet total final delivery fell to 475,472 lb and expiry reached 562,920 lb. At 150,000 lb/day it moved 399,549 lb of KCVG-bound freight into PANC. About 141,000 lb had no observed direct flight that could meet the deadline and about 80,000 lb had a time window but did not board. Another 144,624 lb boarded late. The trunk recorded an operating profit before allocation at this floor. The round trip averaged an allocated loss of $234,158.

Two through departures at the same 150,000 lb/day floor averaged just 43,317 lb of North American launch freight toward KCVG and 5,662 lb toward KLAX. Estimated median fully allocated break-even launch payloads were 161,132 lb and 169,018 lb respectively on the rotations with a measurable yield. Through custody got all the freight it boarded to its final airport. At 300,000 lb/day it delivered 4,097 lb less than at 150,000 lb/day while expiry rose by 133,997 lb. Both floors left trunk utilization below 9%. Cargo availability by flight and final market limited these runs well before the weight or cube limit.

At 150,000 lb/day the two-daily unload pattern delivered 2,336,565 lb in North America compared with 685,701 lb on the two through departures. Anchorage itself accounted for 1,371,908 lb of that unload delivery. The two patterns had the same $16.38M of fixed operating cost across 112 flown sectors. Unloading raised recognized revenue by $4.77M and handling by $0.21M, reducing the operating loss by $4.56M. The unloaded cases at floors of 15,000 through 150,000 lb/day had identical native intake and deliveries because ordinary demand covered the floor. At 300,000 lb/day, the same unloaded network accepted 160,361 lb of tagged strategic freight, while total North American delivery fell to 2.13M lb and expiry rose to 249,377 lb. The comparison captures both different eligible manifests and the ordinary demand response to verified commercial arrivals. It measures the performance of each whole system under that roster. Of the 864,117 lb of KCVG freight unloaded at PANC, 327,359 lb caught a direct flight on time and 510,628 lb caught a direct flight late. The 40 unresolved Interline flight legs in the unloaded case account for $208,623 of document estimates held out of recognized revenue. The sensitivity leaves those amounts unresolved under existing settlement rules.

At the 150,000 lb/day floor, mixed Human/Otto service delivered 819,344 lb in North America against 569,486 lb with daily Otto, but increased operating losses by $1.28M. Anchorage final deliveries increased by 255,438 lb. KCVG gained 21,083 lb and KLAX gained just 11,608 lb. Closing PANC inventory on day 14 was 224,000 lb with one daily Otto departure, 331,000 lb with mixed service, 346,000 lb with two daily unload services and 409,000 lb with the through roster. These snapshots include the whole station inventory and background routes. Through custody can protect individual connections while excess freight still accumulates in the network.

**Keep dedicated daily widebody expansion out of the activation recommendation.** All 24 measured configurations lost money across their dedicated sectors after returns and onward legs. All 576 planned dedicated rotations closed and every one lost money even before FIN-03 allocation. Cargo missed feeder deadlines despite the aircraft schedule completing. One daily Otto departure had the smallest loss. The unload banks delivered the most freight, yet even their best operating contribution was a loss of $6.54M. The initial staging recommendation remains up to 15,000 lb/day on verified spare lift and onward capacity, subject to owner acceptance. Raise the floor only after recorded final deliveries within deadline, return loading, and closed-rotation results show room to do so.

**SOC-ROT-01** should verify the two published rotations against the same Basic and Advanced timetable, including the shared VHHH–PANC sector, correct through eligibility, aircraft qualification for the KLAX legs, approved terminals, connection timing and return feasibility. Recheck the apparent difference in KCVG and KLAX supply when shippers can see a reliable, explicitly published itinerary. Confirm tail and crew availability and time at each stop using operational snapshots. [SOC-ROT-01 draft PR](https://github.com/joemcf09/pac-acars/pull/247).

**OTTO-ROT-01** should retest competing capacity on the shared trunk with whole-rotation commitments, tail continuity, real reservation and protection windows, missed connections, recovery after delay or cancellation, and complete aircraft repositioning and backhaul. Reconcile booked and delivered AWBs to unique frozen-term recognition and compare closed rotations with treasury cash over at least one actual rent cycle. The study preassigns tails and timings and provides no evidence that the current dispatcher can routinely make those commitments. The weak return loads, fuel and crew costs, achieved tariffs, and endpoint-specific cargo shortages are economic findings for this replay and should be remeasured once the rotations run under the operational scheduler.

## Reproduce and inspect

Run from the repository root. Use a new temporary directory for outputs.

```sh
results=$(mktemp -d)
python tools/cargo_corridor_sensitivity.py --reference --mode concurrent-through \
  --target 150000 --output "$results/reference.json"
for mode in daily-otto concurrent-unload daily-otto-human concurrent-through; do
  for target in 15000 50000 100000 150000 200000 300000; do
    python tools/cargo_corridor_sensitivity.py --mode "$mode" \
      --target "$target" --output "$results/$mode-$target.json"
  done
done
```

The [retained results](corridor-sensitivity-results.json) contain each scenario's sector and individual rotation revenue, cost, delivered weight, utilization, contribution and break-even payload, as well as destination flows, warehouse connection outcomes and reconciliation. The replay verifies operation-level amounts against the AWB ledger, tests for overlapping paid intervals, checks the frozen AWB ceiling, and reconciles the native export cohort's admitted weight to final delivery, expiry and open inventory. The earlier results and their original scope are in the [DC-04H network study](network-capacity.md). The sensitivity changes only the offline replay and its evidence.
