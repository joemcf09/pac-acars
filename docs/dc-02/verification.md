# DC-02 verification and feasibility

## Model scenarios

Values below use June 1, 2027 UTC and neutral participation. They are relative weights. Replay uses the bundled reference and the existing directional matrix.

| Pair | Forward | Reverse | Observation |
| --- | ---: | ---: | --- |
| VHHH–KCVG | 0.780 | 0.390 | Explicit market comparison. The legacy catalogue has no direct sector in either direction. |
| RJAA–PANC | 0.264 | 0.132 | Anchorage's transit discount applies in both directions. |
| SCEL–KMIA | 0.342 | 0.306 | December and January add cherries to the northbound scenario. |
| EDDF–KJFK | 0.323 | 0.340 | Small difference inherited from the Europe/North America matrix. |
| PANC–PABE | 0.066 | 0.066 | Thin resupply market with neutral within-region trade. The inbound catalogue description identifies resupply. |
| EDDP–LIMC | 0.358 | 0.358 | Intra-Europe trade is neutral. |
| KCVG–KCLT | 0.260 | 0.260 | Classified domestic fallback at Charlotte. Directional catalogue commodity context is available. |
| ZSPD–LIMC | 0.648 | 0.587 | The aggregate Asia/Europe correction narrows the imbalance. |

At illustrative PAC participation, VHHH→KCVG and its reverse are 0.214 and 0.107. Under the Europe-focused example they are 0.191 and 0.096, while intra-European EDDP→LIMC rises from 0.072 in the PAC example to 0.286. The two transpacific directions retain the same 2:1 ratio outside seasonal windows.

The deterministic replay covers SCEL→KMIA cherries on December 4, 2026 and January 10, 2027, ENGM→VHHH salmon on December 4 in two successive years, VHHH→EDDP holiday e-commerce and phone launch, and SKBO→KMIA Valentine flowers. June counterparts are neutral, and simultaneous matches use a single multiplier. Individual and all-region zeros, invalid values, unauthorized access, read-only use, settings audit and backup/restore are checked in [focused backend tests](../../tests/test_cargo_market_demand.py). The [Chromium test](../../tests/test_directional_board_cargo_market.py) checks lazy loading, save/reset, and Observer comparisons. The protected scheduled lane logic, existing cargo generators, and cargo/settlement paths are outside the changed runtime entry points and covered by their existing regressions.

## Isolated stocking experiment

Run `python tests/cargo_market_cohort.py` with the existing Python environment. This test harness creates a disposable SQLite data directory and rolls back each cycle. The live application and the demand calculator have no route-weighting hook.

The harness ran 80 pairs of stocking cycles at each of four legacy hubs, 320 cycles per arm. Each pair started with the same empty station, time seed, seeded synthetic identifiers, default six-AWB waiting target and default lane reputation. The first arm used existing selection. The other multiplied the existing route weights by the illustrative PAC model outside a seasonal window. Candidate routes, manifest packing, warehouse checks and AWB inserts used the real generator. Three additional deterministic comparisons per hub proved identical output rows and route choices with an all-zero profile saved but outside generation.

| Origin | Legacy AWBs | Shadow AWBs | Legacy lb | Shadow lb | Mass change |
| --- | ---: | ---: | ---: | ---: | ---: |
| PANC | 497 | 496 | 8,389,229 | 9,019,933 | +7.52% |
| KCVG | 493 | 494 | 5,016,039 | 5,069,709 | +1.07% |
| KMIA | 495 | 495 | 6,975,504 | 5,846,447 | −16.19% |
| VHHH | 500 | 499 | 8,255,991 | 8,442,555 | +2.26% |
| Total | 1,985 | 1,984 | 28,636,763 | 28,378,644 | −0.90% |

Anchorage's selected lanes shifted from a diffuse mix led by CYVR (20 picks) to KMIA (37). Miami's pound change is visible despite identical counts. The legacy target caps waiting shipment count approximately, while eligible routes expose different aircraft and packing sizes. Its pre-order warehouse embargo checks mass already on the floor and does not reserve a comparable increment of physical cargo for the next selected route. A network-wide total can mask local concentration. Existing served-lane opportunities can also disappear with a legitimate zero profile. The experiment uses fresh synthetic stations and does not estimate steady-state production backlog or capacity.

**Optional legacy integration decision: defer to DC-03.** A route-weight multiplier alone cannot bound station or lane pounds. A hard admission budget would need to account for actual packed weight, committed capacity and backlog under simultaneous stocking. No activation switch or generation entry point ships in DC-02. DC-01 operator acceptance and an authorized inventory/capacity baseline are prerequisites for any future producer change.

## Performance

Local Linux/Python 3.11 observations, measured on the development host. Timing comparisons are indicative and depend on host and load.

| Operation | Observation |
| --- | ---: |
| Legacy generation path when deployed | No additional calls, random draws, file reads or request/background work in the generator |
| Real legacy stock cycle in paired harness | ~117 ms per station cycle |
| Hypothetically weighted stock cycle in paired harness | ~115 ms per station cycle with precomputed demand; packing and route mix dominate this end-to-end comparison |
| Warm single-lane scoring | ~23 µs |
| Bidirectional breakdown with a fresh model | ~1.1 ms |
| Bounded rank from 1,078 catalogue rows, top 20 | ~76 ms |
| Warm Staff pair request through Flask test client including authorization | ~11 ms median |
| Parse and validate the bundled reference | ~0.31 ms with airport data warmed |
| Bundled reference memory | ~3.9 KB on disk, ~11.5 KB retained and ~17 KB peak traced during parse with the airport map already loaded |

The Staff explorer computes only the requested pair. Rankings are offline and limited to listed markets. The optional weighting experiment bounds route work to the legacy station candidate pool. There is no live weighted or disabled-mode toggle overhead to time because the production generator is identical to baseline. Compare regressions and hosted checks for the exact submitted head in the draft PR.
