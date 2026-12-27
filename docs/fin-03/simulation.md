# Matched simulation and operational replay

The comparison uses synthetic inventories, published schedules and no partner traffic, production treasury or private fleet snapshot. All money is simulated USD. The verified base is upstream `71f4e3754c64ac3b5e35b89e852f06f690a64dfc`. DC-04's published comparison was reproduced from its open PR head `851a743a4e0befddbb878d4e15e6ba266dbe2ab4`.

## DC-04 published comparison

Run the original `tools/compare_commodity_markets.py --start 2026-11-09 --days 3` at the verified DC-04 head. The original 5,261 route/type cases reproduce the published $62,470 versus $61,829 average revenue and 25.46% versus 24.69% margin. Native baseline issued 6,882 synthetic AWBs. Commodity-only and commodity plus tariff both issued 6,942. The warehouse trial measures admission and expiration. Carried loads are evaluated independently in the matched flight cases.

Run `python tools/fin03_dc04.py --scratch /path/to/isolated-workspace --output /path/to/fin03-dc04.json` in a disposable checkout containing DC-04 and FIN-03. Each paired row uses the same service, manifest weight, cube, route, aircraft, block time, $3.25 per US gallon, and recognized entitlement. The run asserts equal recognized revenue and chargeable weight under each ownership profile within a tariff state. The comparison retains the established DC-04 representative 55% of available payload assumption, capped by the existing route and cube rules. It weighs aircraft/route cases equally and excludes actual aircraft availability, capital and monthly liabilities.

| Economics | Tariff | Allocated margin | Loss-making Otto cases | Reported human losses after modeled pay | Allocated Otto-style result |
| --- | --- | ---: | ---: | ---: | ---: |
| Existing | Existing | 25.46% | 1,329 | 1,452 | $83.67m |
| Existing | DC-04 | 24.69% | 1,343 | 1,470 | $80.30m |
| Owned reference | Existing | 25.80% | 1,350 | 1,456 | $84.79m |
| Owned reference | DC-04 | 25.03% | 1,363 | 1,469 | $81.41m |
| Dry lease reference | Existing | 22.74% | 1,469 | 1,603 | $74.75m |
| Dry lease reference | DC-04 | 21.94% | 1,484 | 1,618 | $71.37m |

The rented aircraft scenario compares management allocation before company rent postings. The original existing series assumes the DC-04 model's standard owned benchmark. An inference about actual fleet tenure would require authorized records. The detailed [route and aircraft comparisons](dc04-matched-routes.csv) and [source totals, directional and commodity aggregates](dc04-evidence.json) are included. Approximately 72–75% of the illustrated cases are non-loss-making across these combinations. Scenario margins above the indicative network target reflect this selected fixed-load case mix. They do not establish realistic network load factors or frequency.

The scheduled DC-04 catalogue cases cover 11 types. B744F and A332F were exercised through separate unscheduled commercial release reviews carrying frozen, synthetic whole-AWB entitlements under the existing native tariff. This preserves published DC-04 eligibility while covering every shipped type.

## Recovered DC-03A-style comparison

The published dates and network rotations in the tracked `tools/cargo_calibrate.py` supplied an explicit substitute timetable and November 10, 2026 start. Seed 231 uses seven warm-up and seven measured days. The tracked source needed a local-only replay context fix for missing partner and handoff hooks. The replacement disables outward transport by those hooks and uses the production packing, movement and settlement paths.

The exact historical airport override file, enlarged demand inputs, original dated AWBs and releases were unavailable. The substitute comparison runs Balanced, Hong Kong/Japan/Korea/Taiwan origin multipliers of 150% at VHHH/RJAA/RKSI/RCTP, and a 125% global expanded scenario. These are sandbox settings and do not change application defaults. All three reproduced 246 measured flights including 52 Otto sectors. Their financial and stock outputs establish a new matched starting point.

| Metric | Balanced | Four Asian origins at 150% | Expanded |
| --- | ---: | ---: | ---: |
| Measured departures payload utilization | 48.62% | 48.81% | 48.99% |
| Otto flight contribution | $743,706 | $979,077 | $863,070 |
| Company operating margin | 21.69% | 22.36% | 22.04% |
| Company operating result | $3,977,827 | $4,135,730 | $4,062,476 |
| AWBs delivered | 1,294 | 1,305 | 1,329 |
| AWBs withdrawn | 130 | 138 | 148 |

## Benchmark operations

### PAC2005: SCEL → KMIA, B744F

Reported weight utilization is **47.0%** (111,150 / 236,400 lb) and reported loss is **$22,786**. The upstream PAC2005 catalogue has a 507-minute target and currently lists other widebody types. A current B744F release on that exact scheduled source is therefore not established. Without the historical release, dated tail, block time and fuel lines, the original costs can only be reconstructed as a sensitivity using the published route timing. At 8.45 BH the supplied rates account for about $106,994 of the $216,704. The recovered $109,710 balance is an aggregate of all other expenses.

| Basis on equal revenue, cargo and other costs | Expense | Flight result |
| --- | ---: | ---: |
| Reported $8,473 owned + $4,189 maintenance/BH | $216,704 | −$22,786 |
| Earlier candidate $1,800 owned + $4,800 maintenance/BH | $165,480 | +$28,438 |
| FIN-03 owned $1,450 + $4,400 maintenance/BH | $159,143 | +$34,775 |
| FIN-03 dry leased $2,450 + $4,400 maintenance/BH | $167,593 | +$26,325 |

The reference's $100/BH crew increase relative to the current shipped B744F band would subtract $845 at 8.45 hours if that same crew basis was used in the historical quote. The known time and expense assumptions are enough for the sensitivity. They do not recover missing historical fuel, route choice or entitlement.

A new unscheduled Otto release carried the same 111,150 lb in 15 documented synthetic AWBs. The current B744F planning path modeled 249,100 lb available and 507 block minutes, with $185,892 of attributable revenue. Under identical planning and revenue, its old result was +$11,003, the owned reference result was +$16,496 and the dry reference result was +$8,046. The owned break-even subset included 14 of 15 AWBs, totaling 103,740 lb. The current payload ceiling, synthetic entitlement and fuel plan differ from the reported historical release.

### PANC → VHHH → PANC, B77F

Five reported rotations have $1,416,358 revenue and $1,722,916 expense. The $306,558 loss requires a 17.79% cost reduction or $306,558 additional revenue. With ten 612-minute sectors as a proxy, the required savings are about $3,005/BH. Against the verified upstream hourly inputs, FIN-03 owned crew/maintenance/ownership saves only $83/BH, or $8,466 over 102 BH. Holding all other inputs to the quoted case yields a loss of $298,092. The FIN-03 dry reference raises the equivalent flight charge by $1,267/BH against that old owned basis. These sensitivities cannot recover the original ten flight manifests, fuel or any unpublished pricing override.

The independent DC-04 representative 55%-load case exposes a stronger export side. At the DC-04 tariff state, expected VHHH–PANC contribution is $158,605 existing, $159,452 owned and $145,682 dry. PANC–VHHH is $75,044 existing, $75,891 owned and $62,121 dry. Those results are the separate matched-load scenarios. They demonstrate how a stronger manifest could sustain a rotation while offering no evidence that the reported weak rotations can do so.

Five comparable PANC–VHHH–PANC scheduled round trips from the Balanced seed-231 replay earned $2,044,246. Their aggregate contribution was $305,709 existing, $309,944 owned plus fallback, and $241,094 dry plus fallback. Each return followed arrival within 48 hours. Two of these five schedules used the same tail on both legs. The network rotation measure separately requires consecutive operation by the same tail. Across the 21-sector directional sample in the owned run, PANC exports lost $824,216 at 29.36% utilization while VHHH exports earned $2,106,307 at 40.63%.

### Representative DC-04 matched routes

| Route and type | Existing | FIN-03 owned | FIN-03 dry |
| --- | ---: | ---: | ---: |
| PANC → PABE, B732F short feeder | −$1,520 | −$1,654 | −$1,816 |
| PAC1022, B738F narrowbody | $12,011 | $12,069 | $11,495 |
| PAC1001, B763F mainline | $38,832 | $40,384 | $37,281 |
| PAC2005, B77F alternative eligible type | $59,691 | $60,393 | $48,985 |
| PAC7001, B77F heavy long haul | $158,605 | $159,452 | $145,682 |
| KLAX → KCVG, A332F unscheduled synthetic 59,280 lb | −$193 | −$1,341 | −$4,666 |
| Empty positioning | Revenue $0, direct operating expenses and any historical ownership line | Revenue $0, direct expenses plus management allocation | Revenue $0, direct expenses plus dry capacity allocation |
| External crew placement | Partner bears aircraft, airport, fuel and fees under current assignment | Existing placement fee and terms | Existing placement fee and terms |

## Full operational matrix

`tools/fin03_replay.py` extends the tracked calibration schedule: persistent tail positions and actual project settlement are exercised in operating mode. A leg lacking a ready compatible aircraft is skipped. Empty flown legs position aircraft with zero revenue. The model leaves tails subject to the existing due-state rules and logs those states. It starts with synthetic existing holdings and records lease payments via the actual treasury path using PAC market assumptions. Sparse human participation and elevated fuel/lower demand are explicitly isolated scenario settings. For discretionary comparisons the optional offline filter can defer a modeled automated sector based on its reviewed profit. It is not a production dispatch rule.

Examples:

```sh
python tools/fin03_replay.py --case A --mode operating --demand balanced --seed 231 --days 30 --legacy-seeded-tenure --output existing.json
python tools/fin03_replay.py --case D --mode operating --demand outstation --seed 487 --days 30 --output mixed-outstation.json
python tools/fin03_replay.py --case D --mode operating --demand balanced --schedule core --seed 487 --days 90 --legacy-seeded-tenure --output mixed-90.json
```

An unrestricted matched mode repeats each departure regardless of synthetic tail continuity. Operating mode uses one existing synthetic tail per initially served station/type pair, readiness enforcement and sector-to-sector continuity. Case A uses existing owned flight economics. B uses owned reference rates. C is an all-dry synthetic fleet. D, E and F use a synthetic mixed fleet with leases on every fourth eligible seeded tail. This model can examine flight expense and recurring rental pressure, rather than actual PAC acquisition or refinancing needs. Opening capital is a synthetic $100m. A marked release separation is used for human runway/PIREP tests versus the accelerated human filing inside this replay.

### Matched manifests actually transported

The existing-economics Balanced replay delivered 5,364 AWBs and withdrew 636. A fixed-manifest reprice holds all 1,008 settled flight outcomes, recognized revenue, fuel, fees, timing and payload constant. This case includes 43 empty positioning flights. Applying the reference across every row gives:

| Measure | Existing | Fully allocated owned | Fully allocated dry |
| --- | ---: | ---: | ---: |
| Recognized revenue | $78.34m | $78.34m | $78.34m |
| Flight result | $18.40m | $18.90m | $15.35m |
| Flight margin | 23.49% | 24.13% | 19.59% |
| Profitable flights, including positioning in the denominator | 814 / 1,008 | 818 / 1,008 | 792 / 1,008 |
| Positioning expense | $651,827 | $652,191 | $672,856 |

The new direct contribution is $25.94m under either ownership mix. The $3.55m fully allocated owned-to-dry difference is the value of the chosen capacity basis. This repricing has no lease payment schedule. [Matched transported sectors](transported-manifests.csv)

### Completed operating comparisons

The first set of 30-day runs used the original seeded PAC registrations alongside the named synthetic tails. The 279 operations assigned to original fixture tails lacked a designation and retained the old basis. The C operating results are a 729-sector dry sensitivity with 279 fallback sectors. The matched-manifest table above applies the dry assumption to every sector. The replay assigns the scenario's intended tenure to both groups by default. Use `--legacy-seeded-tenure` to reproduce the initial operating results with fallback.

| Operating run | Flights | Payload | Alloc. margin | Positive commercial Otto | Positive rotations | Period treasury movement |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A · existing · Balanced · 30d | 1,008 | 48.16% | 23.49% | 171 / 195 | 177 / 215 | +$17.46m |
| B · owned + fallback · Balanced · 30d | 1,008 | 48.16% | 23.97% | 172 / 195 | 176 / 215 | +$22.85m |
| C · dry + fallback · Balanced · 30d | 1,008 | 48.16% | 20.68% | 169 / 195 | 174 / 215 | +$4.50m |
| D · mixed + fallback · Balanced · 30d | 1,008 | 48.16% | 23.20% | 172 / 195 | 176 / 215 | +$18.47m |
| E · sparse-service mixed · Balanced · 30d | 371 | 50.12% | 26.84% | 147 / 168 | 49 / 54 | +$5.04m |
| F · elevated fuel and weaker demand · Balanced · 30d | 1,008 | 47.20% | −2.60% | 131 / 196 | 144 / 215 | −$1.18m |
| A · outstation · seed 487 · 30d | 1,008 | 47.92% | 23.67% | 168 / 194 | 168 / 215 | +$17.63m |
| D · mixed · outstation · seed 487 · 30d | 1,008 | 47.92% | 23.08% | 166 / 194 | 167 / 215 | +$17.03m |
| A · DC-04 both switches · core outstation · seed 487 · 7d | 99 | 48.07% | 27.87% | 13 / 16 | 23 / 26 | +$2.60m |
| D · DC-04 both switches · core outstation · seed 487 · 7d | 99 | 48.07% | 27.26% | 13 / 16 | 23 / 26 | +$3.57m |
| A · DC-04 both switches · core outstation · seed 487 · 30d | 410 | 49.66% | 30.60% | 73 / 73 | 81 / 98 | +$12.44m |
| D · DC-04 both switches · core outstation · seed 487 · 30d | 410 | 49.66% | 29.88% | 73 / 73 | 81 / 98 | +$10.81m |
| D · mixed + fallback · core Balanced · seed 487 · 90d | 1,236 | 49.50% | 27.81% | 218 / 228 | 327 / 382 | +$32.63m |

The 30-day C case incurred $18.43m of recurring rent. The higher treasury result for B reflects the separate management treatment of hourly capital, the modeled expense differences and changes in the positive-profit share. A replacement acquisition could consume multiple months of cash flow. The seven-day DC-04 comparison finishes before the first synthetic monthly lease payment. It cannot establish liquidity. It moved 613 AWBs in each case, with 89 withdrawals. The identical freight result isolates the expense policy for the flown sectors.

The allocated flight and rotation measures serve different purposes. On the full 30-day sample the near-48% network load is below the 55–70% objective. Commercial Otto positive-flight frequency falls inside the 80–90% objective, while about 81–82% positive rotations fall short of the 85–95% objective. Established lanes ranged from 65.09% at KCVG–KLAX to 82.44% at LIMC–EDDP, within the indicative 65–85% band. The sparse run retained stable rates while operating about 37% of the reference flight count, with $4.40m rent, 136 ready-aircraft skips and 2,016 withdrawals versus 1,978 deliveries. Its higher margin coexisted with much lower absolute cash generation.

The adverse case uses $4.89 per US gallon, 25% lower global demand and reduced origin participation in Anchorage and Cincinnati. There were 5,088 delivered AWBs, down from 5,364. The fleet earned $5.69m of direct contribution, while the allocated flight result was a $1.95m loss and the company treasury lost $1.18m after rent and payroll. The $14.13m modeled routine-maintenance expenditure in the mixed and adverse cases is included in direct contribution. This design exposes capital, utilization and treasury risk without changing the base rates under stress.

At seed 487 under the legacy tariffs, both 30-day outstation scenarios delivered 5,422 AWBs and withdrew 678. All 1,008 measured sectors in D used the proposed policy. The mixed fleet paid $8.15m in actual simulated rent, producing $17.03m of treasury movement. In the combined DC-04 core cases, trial staff rules in both scenarios deferred three planned discretionary Otto releases and logged 53 no-ready-aircraft skips. Each run delivered 2,598 AWBs with 401 withdrawals. The allocated result declined from $12.99m to $12.68m with the mixed rates, even as modeled direct contribution rose from $16.82m to $16.99m. The $5.65m calendar rent in D explains how the seven-day cash ordering reverses when the run includes recurring obligations. The discretionary rule is used only for the replay. The high Otto profitable fraction reflects the selected core schedule, readiness and the trial rule. These cases use `--market both --schedule core --discretionary` with outstation demand on the isolated DC-04 checkout.

The 90-day core replay covers ten recurring route pairs and retained feeder services. It delivered 7,890 AWBs with 1,109 withdrawals. Of 1,236 completed sectors, 759 carried a reference allocation and the remainder retained the designation fallback in that earlier fixture. Cash moved from $102.54m after warm-up to $135.18m. The company booked $9.15m in 15 rent payments, and flight costs included $20.64m of routine-maintenance allowance. The recorded tail states were 54 Available and two Booked at the cutoff. The run did not generate a representative real maintenance invoice history. Its higher operating margin and 95.6% profitable commercial Otto flights should be read in the context of the smaller core timetable.

[Operating results by aircraft, route, direction and operation](operating-breakdown.csv) · [Operating evidence and treasury activity](operating-evidence.json)

An isolated acquisition exercise used the actual PAC market order, due-delivery worker and company ledger. A second-hand B744F posted $28.00m to purchases, a B763F conversion posted $28.80m to conversion, and an example B77F lease posted its $1.164m first rental. Each tail delivered under the selected tenure. Holding the replay's flights fixed, the B744F purchase alone changes D's 30-day movement from +$18.47m to −$9.53m or F's from −$1.18m to −$29.18m. These are capital sensitivities and assume no subsequent revenue or asset sale. The exercise gives no estimate of PAC's current capex plans, available financing or real cash reserve.

### DC-05 assessment

- Route economics and local supply still differ materially by direction. For PANC–VHHH, the Balanced replay offered an average 71,369 eligible lb against approximately 224,900 lb of modeled room per departure. It carried about 66,500 lb. On the reverse sector, 164,489 lb were offered and about 91,400 lb flew. On the weak PANC export direction, the observed volume of eligible freight is a greater constraint than the roughly 7% gap between offered and carried weights. The stronger return warrants a separate look at volume, whole-AWB fit, onward service and the usable weight of the offered freight.
- PANC–Bethel recorded zero eligible cargo on 22 departures despite 653,400 lb of aggregate physical lift. The reverse filled 74.73%. Reducing costs on an already small feeder cannot solve the outbound direction with no eligible cargo. Keep the required reposition expense visible. Bethel in the smaller second-seed DC-04 timetable produced no loaded sectors in either direction, so observed lane service and availability need review before assuming an across-the-board demand increase.
- KMIA–SBKP, KCVG–PANC and KJFK–EDDF combined weak utilization and negative contribution. Equipment choice and rotation economics merit a review before changing commercial terms. Congestion can be material, with sampled daily maximum occupancy at 84.97% on a network using an 85% native admission ceiling. A network maximum does not establish congestion on any specific lane.

Recommend a targeted DC-05 experiment on thin directional markets with recurring service, verified spare lift and persistently low eligible intake. Measure end-to-end delivered AWBs, withdrawals, shed headroom and return economics against matched controls before proposing any production demand floor.

## Acceptance recommendation

Do not merge while successor commercial dependency checks and exact-head verification remain outstanding. Owner staging acceptance should record actual designation completeness, the retained lease schedule, verified maintenance exposure, the relevant cash reserve and weak lanes. A production run needs an authorized and sufficiently complete fleet and finance snapshot. Thin markets with losses after the defensible cost reset should advance to targeted DC-05 assessment. The regional feeder and weak-direction long-haul examples show why a supply or yield question remains even when the aggregate selected cases are positive.
