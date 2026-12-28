# VHHH 747-8F corridor replay

The verification after PAC-OPT-01 includes the latest controlled comparisons and sustained 747 runs. This page retains the earlier development measurements and the original DC-04H reference. [Reconciled verification](reconciled-verification.md).

These synthetic runs use the checked-in fleet and schedule catalogue, calibrated tariff and demand code, and isolated databases. Opening inventory is empty. An owner-authorized representative snapshot was unavailable. The 150,000 lb/day comparison allocates 100% to North America, matching PR #245's sensitivity. An airport-wide target of 150,000 lb/day at 80% North America corresponds to 120,000 lb/day in the region. Targets exceeding the Staff limit are available only in the runner.

The initial combined replays were collected before PRs #245 and #246 merged into upstream. They remain as development evidence. The draft incorporates both merged changes, including the conservative queue calculation and inference guard, and runs those checks against each rotation's commercial unloading point.

## Previous DC-04H results

| Original 150,000 lb/day case | VHHH NA admitted lb | VHHH NA final delivered lb | Dedicated contribution |
| --- | ---: | ---: | ---: |
| Two daily widebodies with commercial PANC unloading | 2,925,724 | 2,336,565 | −$6,797,179 |
| Two daily widebodies with a technical PANC stop | 1,596,993 | 685,701 | −$11,360,820 |

The earlier 80% allocation reference lost $11.97M across the corridor. Dedicated widebodies represented $11.25M, with 7.9% outbound and 3.6% transpacific return payload utilization. The study attributed the prior 4.7× AWB admission uplift and roughly $13.40M of contribution deterioration to treating Basic availability as completed lift. The combined work preserves the access-only formulas and calibrated tariffs. [DC-04H study](https://github.com/thunder175/pac-acars/blob/bc8e9380d762aeab3b8bc1f9785299307e07eab8/docs/dc-04/corridor-sensitivity.md), [original machine-readable runs](https://github.com/thunder175/pac-acars/blob/bc8e9380d762aeab3b8bc1f9785299307e07eab8/docs/dc-04/corridor-sensitivity-results.json).

## Matched AWB comparison

For each seed, the commercial-stop arm used the normal stock worker and captured its issued AWB receipts. The paired technical arm received the same AWBs at identical times with their original chargeable weight, commercial terms, deadlines and handling. This removes demand and admission feedback from the controlled arm. Release, packing, custody, expiry, transport and settlement remained on the existing paths. Both seeds completed 28 rotations and 112 identical dedicated movements per arm, with two days of runout.

| Seed and PANC stop | Identical VHHH NA intake per seed | VHHH NA final delivered | Dedicated contribution | VHHH outbound payload use | Through retained and delivered |
| --- | ---: | ---: | ---: | ---: | ---: |
| 231 · commercial | 3,059,185 lb | 2,482,217 lb | −$5,983,517 | 33.87% | — |
| 231 · technical | 3,059,185 lb | 1,393,964 lb | −$8,809,233 | 20.86% | 1,393,964 lb |
| 946 · commercial | 3,094,286 lb | 2,517,516 lb | −$5,601,990 | 34.41% | — |
| 946 · technical | 3,094,286 lb | 1,405,834 lb | −$8,420,296 | 21.39% | 1,405,834 lb |

- PANC was the actual final destination for 1,053,434 lb and 1,066,372 lb delivered only in the commercial arm. A technical stop does not serve that market. No tail, movement, timing or nominal capacity difference explains this part of the gap.
- Exclusive commercial-arm deliveries used PANC warehouse connections for 74,580 lb and 104,129 lb. This included 23,602 lb and 18,858 lb for PABE, outside either principal through endpoint. The commercial case also transported 368,762 lb and 375,431 lb more unique freight from other origins. These are separate from the VHHH-origin final delivery figures.
- The through arm delivered 39,761 lb and 58,819 lb that the commercial arm did not, mostly for KLAX. Every VHHH-origin North America AWB that boarded the dedicated through trunk stayed on the assigned tail and reached final delivery in both seeds.
- In the commercial arm, 19,754 lb and 19,180 lb at PANC had no documented timely direct window to final. Another 15,457 lb and 14,685 lb had a timed direct opportunity without final delivery by cutoff. A timed opportunity alone does not establish loadability, space or an actual reservation.
- Both arms needed four prepositioned synthetic tails. The checked-in fixture showed two available B748Fs, at KCVG and VHHH. PAC7009 and PAC1470 required temporary B748F eligibility for KLAX in the isolated trials. Both rotations shared one Basic VHHH–PANC service.
- The through arms used 6.4% and 7.5% of PANC–VHHH payload allowance. The unload arms used 1.1% and 1.7%. The return sectors lost about $5M per arm over 14 days, before ownership allocation.

A verified commercial final airport now supersedes a suggested PANC transit path for a compatible rotation. The same-tail continuation posts the remaining frozen tariff from the verified commercial origin. Completed multi-sector through spans now count as actual completed activity under the existing access-only demand setting. The isolated runs preserve the frequency formulas, handling expenses and tariff inputs.

The prior SOC seed-231 network recorded 2,768,154 North America-bound pounds delivered against 2,988,445 lb, a 220,291 lb shortfall. That comparison changed advertised commercial connectivity and included limited dedicated lift. The matched cohort shows how endpoint distribution can change delivery at equal movements and verifies actual same-tail delivery after the eligibility correction. It does not establish a unique causal decomposition for the prior 220,291 lb. [SOC checkpoint replay](../soc-rot-01/README.md).

## Reproduce

Create an output folder outside the checkout. Each run uses its own temporary database.

    python tools/otto_corridor_replay.py --scenario unload --seed 231 --days 14 --capture-admissions /tmp/otto-intake-231.json.gz --output /tmp/otto/paired-unload-231.json
    python tools/otto_corridor_replay.py --scenario D --seed 231 --days 14 --matched-admissions /tmp/otto-intake-231.json.gz --output /tmp/otto/paired-D-231.json
    python tools/otto_corridor_replay.py --scenario B --seed 231 --days 90 --output /tmp/otto/B-231-90-150000-representative.json
    python tools/otto_corridor_report.py /tmp/otto /tmp/otto-report.json

Repeat the controlled pair with seed 946. Use the full-network switch for the broader background roster and the target switch for demand sensitivity. Raw results retain AWB identity, eligibility, origin and final, reservation and arrival events, route, tail, payload and settlement detail. The summary compares identical movement sets, individual AWB outcomes and closed-cycle finances.

## Retained evidence

- [Seed 231 commercial AWB and flight trace](evidence/paired-unload-231.json.gz) and [seed 231 technical trace](evidence/paired-D-231.json.gz).
- [Seed 946 commercial AWB and flight trace](evidence/paired-unload-946.json.gz) and [seed 946 technical trace](evidence/paired-D-946.json.gz).

## Development checkpoint · 30-day coupled network runs

The coupled runs let generation, admission, expiry and observed service respond to the published network. The broader background fixture uses the scheduled catalogue's fixed synthetic roster and 80 sampled Basic offers. Scenario A represents background human and Otto activity without the dedicated 747 duties. In the fixed-AWB pair the background roster completed the same 272 sectors in both arms. In the coupled comparison the baseline retains its VHHH service, while the dedicated cases replace the background trunk roster. Adding widebody movements and changing commercial destinations are distinct from the execution comparison above.

| Seed | Scenario | Actual dedicated VHHH B748F departures | VHHH NA final delivered | Dedicated operating contribution |
| --- | --- | ---: | ---: | ---: |
| 231 | A · existing human/Otto | 0 | 1,021,539 lb | — |
| 946 | A · existing human/Otto | 0 | 1,259,470 lb | — |
| 231 | Two commercial PANC rotations | 60 | 5,070,512 lb | −$11,491,450 |
| 946 | Two commercial PANC rotations | 60 | 5,598,629 lb | −$10,846,342 |
| 231 | D · two through rotations with completed-span evidence | 60 | 2,987,345 lb | −$14,174,117 |
| 946 | D · two through rotations with completed-span evidence | 60 | 3,065,565 lb | −$14,152,044 |
| 231 | C · one through 747 with human widebody support | 30 | 1,989,464 lb | −$9,772,916 |
| 231 | F · mixed Basic and Advanced duties with human support | 60 | 4,951,774 lb | −$14,148,558 |

The C and F cases include different human rosters and timing from the two-arm controls. F closed all 60 duties, using a dated PANC–KCVG leg after a reusable Basic trunk, and the treasury bridge balanced.

The preliminary through-market runs before adding observed commercial span history completed all 240 dedicated sectors per seed. They delivered 1,386,537 lb and 1,523,923 lb and recorded −$25,855,326 and −$25,084,971 in dedicated contribution. With executed span history, both seeds still completed the same 240 sectors, admitted 5.63M and 5.75M NA pounds, and achieved 34.5% and 34.9% outbound payload utilization. Both treasury bridges balanced. The fixed-AWB comparison isolates handling and destination matching by holding receipts constant.

## Performance and reconciliation

In the isolated microbenchmark, preferred route lookup took 0.020 ms median across 500 calls. The indexed idle rotation query took 0.002 ms median. The empty live descriptor database query took 0.007 ms median, excluding HTTP and rendering. The cleared VHHH–PANC restricted-airspace detour took 867 ms median across five runs with concurrent workload. PAC calculates the path for release and reuses the stored route in the live views.

The fixed-admission trial processed 224 due-worker calls per arm. Median wall time ranged from about 45 to 68 ms across the runs. Through and commercial trial databases ended at roughly 35 to 40 MB, including all background manifests, movements and financial rows. This is total scratch database size. Each scenario retains its distinct physical cycle and tail counts. The machine summaries include recorded contribution, cohort custody by day, payload and sector costs, and an observed-mix break-even estimate where revenue covers handling.

Automated settlement checks reconcile independently recorded AWB effects against the stored flight settlement. The tested financial bridge balances against the existing PAC treasury reporting. The application upgrade and rollback probe preserved the old timetable, history, bookings, frozen AWB terms and treasury rows.

## Development checkpoint · Complete-cycle alternatives

Scenario E tested the published VHHH–PANC–KCVG–EGSS–KJFK–LIMC–VGHS–VHHH itinerary. It used catalogue-eligible sectors and three prepositioned synthetic aircraft. Each duty took about 65 hours from first departure to return arrival, before turnaround for the next duty. It completed 30 VHHH departures and 210 sectors with no missed duty. It earned $36,043,846 against $30,173,937 in recorded operating costs, leaving $5,869,909 before aircraft ownership and lease allocation. Fully allocated contribution was −$356,441. The treasury cash bridge balanced and recorded $4,560,000 of fixture-wide lease cash during the reporting window. Lease cash is a separate measure from expenses allocated to this itinerary.

The cycle carried 14,540,900 unique pounds from origins other than VHHH. Only 15,040 lb of VHHH-origin North America freight reached its destination. The extra commercial stops can improve use of the aircraft while leaving the VHHH export objective almost entirely unmet. The checked-in fleet has two available 747-8Fs at the opening locations, so this three-tail case also requires an additional aircraft or equivalent released lift.

## Development checkpoint · Demand sensitivity

Each 14-day sensitivity case used seed 231 and a two-day runout, with two daily technical PANC duties. All cases completed 28 actual VHHH 747-8F departures and 112 dedicated sectors. The replay used a 100% North America regional allocation to vary the effective North American floor directly. Treasury bridge differences were zero in all seven cases.

| North America target | VHHH NA admitted lb | VHHH NA final delivered lb | VHHH outbound payload use | Dedicated operating contribution |
| ---: | ---: | ---: | ---: | ---: |
| 15,000 lb/day | 2,764,435 | 1,396,283 | 28.52% | −$7,873,818 |
| 50,000 lb/day | 2,764,435 | 1,396,283 | 28.52% | −$7,873,818 |
| 100,000 lb/day | 2,789,292 | 1,402,860 | 28.38% | −$7,832,949 |
| 120,000 lb/day | 2,795,238 | 1,439,103 | 28.84% | −$7,463,319 |
| 150,000 lb/day | 2,867,419 | 1,453,411 | 29.58% | −$7,487,623 |
| 200,000 lb/day | 2,891,047 | 1,471,733 | 29.66% | −$7,592,270 |
| 300,000 lb/day | 2,881,231 | 1,457,591 | 29.33% | −$7,840,729 |

Ordinary freight satisfied the low configured floors. Across all seven cases, increasing the target produced at most 75,450 more final-delivered pounds than the 15,000 lb/day case and did not create a break-even case. The two dedicated widebodies remained under 30% outbound payload utilization. The commercial-stop comparison and the long onward cycle offer distinct ways to serve additional markets. Neither justifies increasing the VHHH strategic floor by itself.


## Development checkpoint · 90-day daily VHHH assessment

Scenario B authorized one actual outbound B748F duty per UTC day, with a technical PANC stop, commercial KCVG arrival, and a commercial return via PANC. Two synthetic tails were prepositioned at VHHH. The route uses approximately 38 hours 58 minutes from departure to return arrival, including 5 hours 30 minutes of intermediate ground time. The tails alternated every 48 hours.

The fixture completed **32 actual VHHH departures in the first 32 days**, with all 128 sectors settled. Both tails reached 508.8 airborne hours on their 16th return to VHHH. Replaying those recorded flight times through PAC's 500-hour A-check rule reproduced both groundings. The next 58 intended departures reported that no eligible company aircraft was available at origin. The fixture did not authorize maintenance completion or supply a spare. The replay establishes sustainable cadence between checks and a controlled interruption when maintenance capacity is absent.

| Measure | Recorded result |
| --- | ---: |
| VHHH outbound payload use | 11.83% by weight, 10.51% by cube |
| Transpacific return payload use | 4.40% by weight |
| VHHH NA commercially admitted | 4,322,749 lb |
| VHHH NA retained at technical PANC stop | 38,689 lb |
| VHHH NA final delivered | 38,689 lb, including 30,009 lb finalized by dedicated sectors |
| VHHH NA withdrawn / open | 4,179,029 lb / 105,031 lb |
| Dedicated operating revenue / cost | $8,617,426 / $19,788,985 |
| Dedicated operating contribution | −$11,171,559 |
| Dedicated fully allocated contribution | −$15,348,199 |
| Operating margin | −129.6% |
| Whole network treasury movement | +$12,935,888.15, with zero bridge difference |

The dedicated settled AWB effects totaled 861,742,518 cents before per-flight accounting rounding. The modeled transpacific returns lost $5,381,394, including $749,288 across empty return sectors. At the observed mix, modeled break-even would require about 395,968 gross sector pounds per four-leg duty, 2.34 times the carried weight. This sensitivity holds realized yield and variable handling constant. It does not assume equivalent westbound demand. The scratch database ended at 132 MB with background history and commercial records. The Otto worker processed 256 due calls with a 45.3 ms median.

**Owner staging recommendation.** Start with up to 15,000 lb/day on verified spare lift and timely onward connections. A daily dedicated departure requires at least two eligible, prepositioned tails for the tested cycle plus timely A-check coverage or a spare. Keep supplemental human lift and alternate commercial onward paths tied to observed destinations and full-cycle cost. The present results support the execution safeguards and the conclusion that the dedicated daily proposal is commercially weak. Representative staging still needs an authorized PAC snapshot, actual fleet availability and maintenance turnaround, and owner approval for any production activation.

## Machine-readable results

- [All scenario summaries, cycles, airframes and daily custody](evidence/replay-summary.json).
- [Sustained daily 747 sectors, AWBs and treasury](evidence/B-231-90-150000-representative.json.gz).
- [Coupled 30-day runs and seven demand sensitivities](evidence/coupled-network-runs.tar.gz).

## Matched-AWB verification on merged upstream b7bd54b

The merged-base recheck fed the archived synthetic receipts to both execution arms. Within each seed, the issued AWBs, admission timestamps, frozen charges, dedicated aircraft, 112 dedicated movements and 240 completed background sectors matched. The merged scheduled-cargo progress guard and the revised fixture eligibility rules apply uniformly. These runs measure handling and selection with the same receipt stream.

| Seed | VHHH NA intake | Commercial PANC final delivered | Technical PANC final delivered | Commercial contribution | Technical contribution |
| --- | ---: | ---: | ---: | ---: | ---: |
| 231 | 3,059,185 lb | 2,392,288 lb | 1,544,503 lb | −$3,564,155 | −$7,389,995 |
| 946 | 3,094,286 lb | 2,347,365 lb | 1,603,174 lb | −$3,263,983 | −$7,048,919 |

PANC was the actual final destination for 1,053,434 lb and 1,066,372 lb delivered exclusively in the commercial arm. An additional 23,602 lb and 18,858 lb bound for PABE used PANC warehouse pooling and delivered exclusively in the commercial arm. The technical arm delivered 229,251 lb and 341,039 lb that did not reach final in the commercial arm. Each arm's treasury bridge balanced, and all 1,544,503 lb and 1,603,174 lb of native through freight reached final delivery after remaining aboard.

In the merged-base comparison, the commercial arm collected 1,154,211 lb and 1,262,763 lb more unique freight from other origins. On its PANC connections, 19,754 lb and 19,180 lb had no documented timely direct onward window. Another 105,386 lb and 184,836 lb had a timed opportunity without completed delivery. Those figures capture different connection outcomes. They do not measure a loss on the sealed technical manifest, where each boarded VHHH North American AWB reached final delivery.

For example, the seed-231 AWB 901-10000266 contained 9,140 lb from VHHH to KCVG. It was admitted at 01:30 UTC on 10 November. Both arms reserved it for ORT01 from VHHH at 00:00 UTC on 11 November. It arrived at PANC at 10:12 UTC. The technical arm kept it aboard ORT01, while the commercial arm released it into station custody. Both arms recorded its subsequent reservation at 11:42 UTC and final delivery at KCVG at 18:14 UTC. In the technical arm the onward reservation transferred ownership of the protected manifest. The first arrival did not create a delivery or a second charge. [Technical event trace](evidence/merged-paired-D-231.json.gz), [commercial event trace](evidence/merged-paired-unload-231.json.gz).

The raw merged-base comparisons are also available for [seed 946 technical service](evidence/merged-paired-D-946.json.gz) and [seed 946 commercial service](evidence/merged-paired-unload-946.json.gz).

The 30-day through cases on this development base are retained for [seed 231](evidence/merged-D-231-30.json.gz) and [seed 946](evidence/merged-D-946-30.json.gz).

## Demand sensitivity on merged upstream

All seven 14-day cases used seed 231, the merged access-only credit and conservative queue model, and the same two published through rotations. Each case completed 28 actual VHHH departures and 112 sectors. Every treasury bridge balanced.

| North American target | Admitted lb | Final delivered lb | VHHH outbound payload use | Dedicated operating contribution |
| ---: | ---: | ---: | ---: | ---: |
| 15,000 lb/day | 3,295,891 | 1,513,574 | 24.21% | −$7,188,713 |
| 50,000 lb/day | 3,342,641 | 1,498,287 | 23.44% | −$7,458,058 |
| 100,000 lb/day | 3,372,427 | 1,515,634 | 24.05% | −$7,203,018 |
| 120,000 lb/day | 3,446,761 | 1,502,032 | 23.81% | −$7,363,673 |
| 150,000 lb/day | 3,445,404 | 1,503,811 | 23.83% | −$7,356,862 |
| 200,000 lb/day | 3,538,378 | 1,594,653 | 24.32% | −$7,184,153 |
| 300,000 lb/day | 3,470,118 | 1,576,217 | 24.46% | −$7,148,348 |

The best delivery case added 81,079 lb over the 15,000 lb/day case. No target put outbound utilization above 25% or produced an operating profit.

## Additional routes on merged upstream

The scheduled human/Otto baseline delivered 619,568 lb and 846,167 lb in seeds 231 and 946. Scenario C completed 30 daily widebody duties, including 120 dedicated sectors, alongside human widebody support. It delivered 2,112,927 VHHH-origin NA pounds and recorded −$8,409,478 in dedicated contribution. Scenario F completed 60 departures and all 240 dedicated sectors with the mixed Basic/Advanced plan and human support. It delivered 5,508,483 lb and recorded −$12,991,453. Both treasury bridges balanced.

Scenario E repeated the seven-sector onward itinerary with three prepositioned aircraft. It completed 30 VHHH departures and 210 sectors. It earned $3,325,226 in operating contribution and lost $2,901,124 after aircraft allocation. It delivered 15,040 lb of VHHH-origin North American freight and carried 13,403,116 unique pounds from other origins. The long-cycle option still depends on other commercial markets and an additional aircraft.
