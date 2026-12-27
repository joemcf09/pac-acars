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

### PANC → VHHH → PANC, B77F

Five reported rotations have $1,416,358 revenue and $1,722,916 expense. The $306,558 loss requires a 17.79% cost reduction or $306,558 additional revenue. With ten 612-minute sectors as a proxy, the required savings are about $3,005/BH. Against the verified upstream hourly inputs, FIN-03 owned crew/maintenance/ownership saves only $83/BH, or $8,466 over 102 BH. Holding all other inputs to the quoted case yields a loss of $298,092. The FIN-03 dry reference raises the equivalent flight charge by $1,267/BH against that old owned basis. These sensitivities cannot recover the original ten flight manifests, fuel or any unpublished pricing override.

The independent DC-04 representative 55%-load case exposes a stronger export side. At the DC-04 tariff state, expected VHHH–PANC contribution is $158,605 existing, $159,452 owned and $145,682 dry. PANC–VHHH is $75,044 existing, $75,891 owned and $62,121 dry. Those results are the separate matched-load scenarios. They demonstrate how a stronger manifest could sustain a rotation while offering no evidence that the reported weak rotations can do so.

### Representative DC-04 matched routes

| Route and type | Existing | FIN-03 owned | FIN-03 dry |
| --- | ---: | ---: | ---: |
| PANC → PABE, B732F short feeder | −$1,520 | −$1,654 | −$1,816 |
| PAC1022, B738F narrowbody | $12,011 | $12,069 | $11,495 |
| PAC1001, B763F mainline | $38,832 | $40,384 | $37,281 |
| PAC2005, B77F alternative eligible type | $59,691 | $60,393 | $48,985 |
| PAC7001, B77F heavy long haul | $158,605 | $159,452 | $145,682 |
| Empty positioning | Revenue $0, direct operating expenses and any historical ownership line | Revenue $0, direct expenses plus management allocation | Revenue $0, direct expenses plus dry capacity allocation |
| External crew placement | Partner bears aircraft, airport, fuel and fees under current assignment | Existing placement fee and terms | Existing placement fee and terms |

## Full operational matrix

`tools/fin03_replay.py` extends the tracked calibration schedule: persistent tail positions and actual project settlement are exercised in operating mode. A leg lacking a ready compatible aircraft is skipped. Empty flown legs position aircraft with zero revenue. The model leaves tails subject to the existing due-state rules and logs those states. It starts with synthetic existing holdings and records lease payments via the actual treasury path using PAC market assumptions. Sparse human participation and elevated fuel/lower demand are explicitly isolated scenario settings. For discretionary comparisons the optional offline filter can defer a modeled automated sector based on its reviewed profit. It is not a production dispatch rule.

Examples:

```sh
python tools/fin03_replay.py --case A --mode operating --demand balanced --seed 231 --days 30 --output existing.json
python tools/fin03_replay.py --case D --mode operating --demand outstation --seed 487 --days 30 --output mixed-outstation.json
python tools/fin03_replay.py --case D --mode operating --demand balanced --seed 487 --days 90 --output mixed-90.json
```

An unrestricted matched mode repeats each departure regardless of synthetic tail continuity. Operating mode uses one existing synthetic tail per initially served station/type pair, readiness enforcement and sector-to-sector continuity. Case A uses existing owned flight economics. B uses owned reference rates. C is an all-dry synthetic fleet. D, E and F use a synthetic mixed fleet with leases on every fourth eligible seeded tail. This model can examine flight expense and recurring rental pressure, rather than actual PAC acquisition or refinancing needs. Opening capital is a synthetic $100m. A marked release separation is used for human runway/PIREP tests versus the accelerated human filing inside this replay.

## Acceptance recommendation

Do not merge while successor commercial dependency checks and exact-head verification remain outstanding. Owner staging acceptance should record actual designation completeness, the retained lease schedule, verified maintenance exposure, the relevant cash reserve and weak lanes. A production run needs an authorized and sufficiently complete fleet and finance snapshot. Thin markets with losses after the defensible cost reset should advance to targeted DC-05 assessment. The regional feeder and weak-direction long-haul examples show why a supply or yield question remains even when the aggregate selected cases are positive.
