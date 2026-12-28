# DC-04H schedule evidence and VHHH capacity

## What the demand engine uses

**Schedule-independent cargo demand** is a Site Administrator control in Staff → Feature Management. It defaults to disabled and requires Unified Persistent Cargo. Demand Explorer shows daily availability separately from the established service factor. Enabling the control changes how configured strategic sources credit ordinary demand against their export targets.

Daily Basic or legacy availability establishes access to an eligible directional market. It is counted once per sector and customer. Established-route freight profiles continue to use retained effective Advanced dates or decaying accepted human and Otto completions. Catalogue access contributes zero dated departures, zero historic completions, and zero confirmed aircraft capacity.

The replay-only bounded starter model adds 20% of the market’s existing thin-market baseline when a path is available throughout and at least one sector relies solely on daily flexible service. That allowance inherits the thin-market quantity, commodity and directional terms and the existing participation, reputation, shared market, queue, warehouse and worker limits. The selected access-only model uses the existing thin baseline. In both cases, daily access contributes zero to the established-service component and cannot move a path into the established-connector ranking. Active Basic and Advanced offers can support the same commercial market without duplicating estimates. Legacy mode uses the eligible legacy catalogue during migration. Retired and unmigrated services stay outside the operational SOC network.

Strategic exports score the true final airport. The feasibility check can use another public eligible equipment option for the same sector when deciding whether a path through PANC exists. Anchorage's local factor applies only to Anchorage as the endpoint. Origin capacity, intermediate shed and queue pressure, destination participation, and whole-AWB compatibility retain their separate effects.

With schedule-independent demand enabled, the outbound queue tapers against a conservative achievable load. PAC uses the smallest positive dispatch payload among eligible aircraft on the same commercial sector and applies the existing established service frequency once. Basic availability establishes access and permits one staging reference load. Published Advanced dates and accepted completed operations supply the existing frequency signals. The strategic tender ceiling uses the same load over a worker visit and counts a shared outbound sector once. Remaining regional and airport weight budgets constrain the calculation, and the existing per-origin worker ceiling bounds the number of attempts. The warehouse still checks the weight and compatibility of each whole AWB.

VHHH–PANC's authored profile is 135,000 lb. The dispatch calculation gives 224,900 lb for the B77F and 292,900 lb for the B748F in the replay. A lane open to both types stages against the B77F value. Future assignment-specific queue credit requires a single identity across a published sector and its aircraft commitment, with cargo room remaining after firm manifests and fuel. Verify that information before using committed domestic and through sectors to change the staging reference. [SOC-ROT-01 / OTTO-ROT-01](https://github.com/joemcf09/pac-acars/pull/247).

For a configured source, daily strategic floors credit actual same-day ordinary native admissions once by final destination. The remaining-day estimate is limited by the ordinary worker visit budget, remaining time, origin pressure and eligible equipment. The ordinary credit excludes manually stocked, dedicated, seasonal, equipment and already supplemental tenders. Completed or withdrawn AWBs keep their historical intake credit for the same day. This avoids extinguishing a strategic opportunity solely because an unpressured demand forecast looked large. The existing strategic regional shares and supplemental daily cap continue to apply. A modeled commercial opportunity remains distinct from admitted freight and actual flown capacity.

## Scenario and limitations

The replay uses the checked-in PAC catalogue and starter fleet with a constructed mix of Advanced and Basic services and human and Otto rotations. The owner-authorized live snapshot and operating log were unavailable. The activity proxy is an illustrative roster from the existing tariff study. The copy of the network started empty in each run. The 2,000,000 lb VHHH warehouse, 85% admission limit and 150,000 lb/day export target are the supplied scenario. The regional floor is 120,000 lb/day North America, 15,000 Europe, 7,500 Middle East and 7,500 South America.

The study exercises the native stocking worker, whole-AWB dispatch, fleet release and movement, Otto through-cargo custody, expiration, financial settlement and FIN-03 expense logic. The release fixtures stand in for the actual pilot actions and dated departures; aircraft and flight movement use PAC code. The roster is a capacity experiment. A technical stop counts as a physical sector, and each AWB counts once at first collection and once at final delivery. Generation in the daily file counts commercial candidates that reached the admission callback. It therefore includes rejected candidate weight and excludes pre-admission account declines. The target measures commercial opportunity across strategic and ordinary demand. Subtracting realized delivery measures the scenario shortfall, including the timing effects of open consignments at day 14.

A B748F has a calculated 292,900 lb allowance on VHHH–PANC and 295,000 lb on PANC–KCVG in the fixture. PANC–KLAX and its reverse exclude it in the unmodified catalogue. The concurrent through-service case explicitly adds the type to those two routes in the isolated fixture and still runs existing runway, fuel, aircraft and release checks. Rotation assumptions include 150 minutes of ground time and staggered tail assignments. Planned tail counts and starter equipment inventory are reported separately. The scenario supplies prepositioned tails for its roster, and the fleet movement code can withhold a tail for condition or maintenance during the replay. An owner snapshot is needed to verify which actual tails and crew can be assigned.

## Preliminary failure and financial reconciliation

The rejected model put a 0.20 flexible-service floor into the established-route formula and made Basic access count as recurring when ranking connecting paths. The floor multiplied the existing aircraft-profile freight component across each flexible lane, including thin routes with no operated flights. The worker then shared limited station and sector queues across the expanded route portfolio. The extra stock frequently had a different final destination or a whole-AWB packing requirement that the actual roster could not serve. More stock translated into fewer loaded pounds on the same flights.

The diagnostic uses the original offline continuation lookup to reproduce the preliminary finding exactly. Its 494 matched flights have the same route, departure, operator and tail in both arms. The corrected capacity replay matches an Otto continuation to its retained audit record. The old lookup used an unsuffixed release ID and could leave a Basic continuation booked at PANC. This was a replay observation error. It affected both arms of the original diagnostic and is kept separate from the corrected service cases.

| Preliminary diagnostic, 14 days | DC-04G baseline | Rejected full-profile uplift |
| --- | ---: | ---: |
| Retained AWBs | 4,009 | 18,657 |
| Network gross freight admitted, lb | 33,790,973 | 155,824,293 |
| Network gross freight finally delivered, lb | 19,294,825 | 9,781,232 |
| Expired AWBs | 940 | 12,301 |
| Closing physical inventory, lb | 6,665,912 | 40,982,667 |
| Loaded weight utilization | 46.4% | 29.3% |
| Loaded volume utilization | 39.7% | 24.8% |
| Empty flights | 10 | 56 |
| Recorded flight revenue | $31,463,933 | $17,527,475 |
| Handling | $1,460,072 | $921,376 |
| Crew, fuel, landing, navigation and maintenance combined | $25,640,941 | $25,640,941 |
| Operating contribution | $4,362,920 | −$9,034,842 |
| Treasury movement, including posted pilot payouts | $4,076,093.15 | −$9,126,779.30 |

Recorded revenue fell by $13,936,458 and operation costs fell by $538,696, all in handling. The contribution decreased by $13,397,762. Recognized AWB receipts fell by $13,936,451.21. Per-flight rounding accounts for the $6.79 difference between the revenue change and the exact AWB-effect change. North American and European final markets accounted for $7.21M and $3.95M of lost recognition. Distribution lost $5.68M, industrial $3.08M, life sciences $1.26M, perishables $1.20M and technology $1.14M. These are changes at the existing rates on the freight that actually flew.

The higher inventory carried $6.58M of unrecognized frozen balances on 462 open AWBs, versus $3.20M on 173. Those balances did not enter recorded revenue. Expired AWBs kept any already-earned sector revenue. Both arms reconciled operation amounts to the retained AWB effects and respected each AWB’s frozen maximum. The treasury bridge reconciled to zero. Lower posted pilot payouts offset $194,889.55 of the flight contribution loss, leaving a $13,202,872.45 deterioration in treasury movement. Company-ledger postings were empty during the 14-day diagnostic, which ended before its modeled lease due dates. Tariffs, fuel inputs and expense rules were identical.

## Calibration comparison with the continuation workflow corrected

Each row uses 14 UTC days, seed 231 and the same physical roster within its scheduling-mode pair. The native orders rely on market baselines and actual completions where dated service is absent. The Basic-only test uses the same physical flying roster as the mixed test and removes the Advanced publication prior.

| Replay schedule | Model | Retained AWBs | Delivered lb | Expired AWBs | Closing warehouse lb | Weight / volume used | Operating contribution |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Mixed | DC-04G baseline | 4,010 | 19,314,064 | 988 | 6,711,608 | 45.6% / 39.3% | $4,456,171 |
| Mixed | Access-only | 4,007 | 19,155,338 | 988 | 6,599,125 | 45.3% / 39.0% | $4,380,681 |
| Mixed | Bounded starter | 4,181 | 19,497,520 | 1,067 | 7,193,096 | 45.9% / 39.4% | $4,714,872 |
| Basic only | DC-04G baseline | 3,807 | 16,426,274 | 1,029 | 7,370,635 | 38.2% / 33.3% | −$664,860 |
| Basic only | Access-only | 3,777 | 16,648,561 | 1,001 | 7,329,338 | 39.0% / 33.9% | −$94,595 |
| Basic only | Bounded starter | 3,911 | 15,993,014 | 1,133 | 7,773,399 | 38.8% / 33.5% | −$723,948 |

Use **access-only** for the first owner-authorized staging trial. The bounded starter improved mixed-roster contribution by $258,701 over the mixed baseline. Its Basic-only run delivered 655,547 lb less than access-only, expired 132 more AWBs and lost another $629,353 in contribution. The access-only Basic run delivered more than its matched baseline while admitting fewer AWBs and carrying less closing inventory. Its remaining $94,595 loss still requires operating changes before scaling. Single-seed results establish this comparison for the supplied scenario.

## VHHH transport results with the access-only model

The [corridor economic sensitivity](corridor-sensitivity.md) reproduces the concurrent through-service loss and compares complete return cycles at six North American export targets.

The corridor financial scope includes rotations with a VHHH departure and the modeled PANC–KCVG and PANC–KLAX feeder sectors in both directions. The model charges outbound and return sectors and uses the existing FIN-03 cost and settlement rules. The activity proxy is a roster assumption. It is separate from observed live activity.

| 14-day service case | Human / Otto network sectors | VHHH collected / final delivered, lb | North American final lb | Final beyond PANC, lb | VHHH expired lb | Corridor contribution |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Activity proxy | 380 / 121 | 2,116,732 / 1,645,930 | 537,236 | 210,780 | 885,195 | −$1,517,057 |
| Daily Otto B748F | 380 / 122 | 2,381,965 / 1,849,814 | 656,880 | 281,586 | 849,638 | −$2,406,052 |
| Daily Otto plus human departures and feeders | 404 / 122 | 2,561,003 / 1,995,027 | 802,938 | 248,385 | 876,811 | −$4,234,590 |
| Concurrent KCVG and KLAX through rotations | 380 / 202 | 2,052,139 / 1,870,810 | 644,086 | 644,086 | 995,557 | −$11,965,109 |

The daily B748F case flew 14 outbound VHHH–PANC sectors with 4,100,600 lb of dispatch payload allowance and 1,492,538 lb loaded. That is 36.4% weight utilization for those trunks. Two alternating B748Fs covered the daily round trip with a minimum scheduled station turn of 168 minutes. The supplemental case added six human B77F outbound legs and an MD11F Los Angeles feeder pattern. It delivered more freight overall, much of it locally to PANC. KCVG received 208,553 lb and KLAX received 11,207 lb, compared with 241,068 lb and zero in the daily Otto-only case.

The concurrent variant used four prepositioned B748Fs against two available in the starter fixture. Minimum scheduled turns were 162–168 minutes. With the two PANC–KLAX route assignments changed only in the fixture, the verified 28 VHHH–PANC departures used 644,086 lb of 8,201,200 lb of allowance. Their 85 retained-through AWBs delivered 589,325 lb to KCVG and 54,761 lb to KLAX. No AWB was counted as delivered at its technical stop. The run recorded zero overlapping recognition intervals and ended with a $5.67M network treasury decrease. Physical eligibility and successful delivery did not make that roster sustainable.

The 120,000 lb/day North America opportunity would fit structurally on even one 292,900 lb VHHH–PANC departure per day. Final delivery fell short on both the aircraft and the ground chain. The daily case delivered about 46,920 lb/day in North America, including 26,807 lb/day with PANC as the final destination. The activity proxy delivered about 15,056 lb/day beyond PANC. Europe received about 2,482 lb/day against a 15,000 lb/day allocation. Middle East deliveries exceeded the 7,500 lb/day floor from ordinary demand. No modeled case delivered to South America, so the 7,500 lb/day allocation requires verified onward service before use.

For the first staging trial, use **up to 15,000 lb/day in eligible North American export opportunity**, concentrating on final markets with demonstrated onward carriage. Use shared lift on an existing eligible VHHH–PANC service roughly every 48 hours with at least 30,000 lb of compatible spare room per outbound and a verified onward connection within the AWBs’ deadlines. Confirm the plan with actual tails and manifests. Time-sensitive consignments need faster, separately verified capacity. This staging size is based on final deliveries beyond PANC in the activity proxy. The evidence does not support adding a dedicated daily widebody or activating the supplied 150,000 lb/day distribution. Track expiry, rolling warehouse growth, final delivery and closed-rotation contribution before raising the target.

## Reproduce

Run from the repository root using a new output path for each command.

```sh
git show 16ee235:cargo_supply.py > /tmp/dc04g-baseline-supply.py
python tools/cargo_network_replay.py --mode activity-proxy \
  --baseline-supply /tmp/dc04g-baseline-supply.py --output /tmp/dc04h-baseline.json
python tools/cargo_network_replay.py --mode activity-proxy --output /tmp/dc04h-activity.json
python tools/cargo_network_replay.py --mode daily-otto --output /tmp/dc04h-daily.json
python tools/cargo_network_replay.py --mode daily-otto-human --output /tmp/dc04h-human.json
python tools/cargo_network_replay.py --mode concurrent-through --output /tmp/dc04h-through.json
```

Use `--preliminary --diagnostic-original` and a baseline with `--diagnostic-original` to reproduce the original financial discrepancy. The default runs access-only. Add `--bounded-starter` to test a 20% starter. Use `--basic-only` to omit dated departures while retaining the matched physical roster. Run the daily Otto, daily Otto plus human and concurrent through-service modes for the capacity comparisons. The [replay inputs](network-replay-inputs.json) fix the 14-day window, opening condition, seed and target. The controls use the same stock and settlement machinery. Commodity and tariff flags, fuel, ownership, roster and input date are matched within a case and are held fixed in the financial comparison.

Combine the per-run outputs with `--combine /tmp/dc04h-*.json --output /tmp/dc04h-results.json`. The [retained results](network-replay-results.json) include daily inventory and operating evidence, final airport and commodity results, flight reconciliation, and AWB and treasury bridges.

## Owner staging

Confirm the eligible SOC catalogue, aircraft condition and location, available crew, and actual VHHH and PANC inventories on an owner-authorized isolated snapshot. Compare a VHHH–KCVG and VHHH–KLAX market in Demand Explorer, including the dated, historical and daily signals on both sectors. Review final destinations in Cargo Financial Performance alongside recognition and warehouse dwell. Keep the existing DC-04G stock and clear controls restricted to the CEO and Site Administrator. Verify the real PANC feeder plan and a viable Asian return before approving any strategic target.
