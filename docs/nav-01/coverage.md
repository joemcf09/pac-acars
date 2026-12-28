# Empirical coverage and performance

## Corpus and scoring

The assessment uses the same 300 distinct published FAA Preferred Routes Database route strings in all five configurations. The source snapshot was effective December 24, 2026 through February 18, 2027. The sample represents 299 airport pairs. It includes 298 North American and two North Atlantic feeder routings. Before resolution, the tool selects one string per pair and region in deterministic order, prioritizing PAC hubs such as KCVG, KLAX and KMIA. Location IDs are mapped to existing PAC airports where a valid mapping exists. The input held 13,366 rows, of which 4,504 were unusable as airport-to-airport routes with known PAC endpoints. Every published route element in the selected sample participates in scoring. Terminal procedures and unsupported tokens remain in the input.

This evaluates published routings useful as regional coverage evidence. The source combines service types, not observed PAC cargo releases. The PAC schedule supplies airports and corridors but no reusable enroute strings. PAC did not have a generated international route corpus available. The sample contains no complete oceanic, Date Line, polar, technical-stop or international long-haul itineraries. None of the named VHHH–PANC, PANC–KCVG, PANC–KLAX, EDDK–KCVG, LIMC–HAAB, OMDW–VHHH or VHHH–YSSY routes had an authorized string in the sample. Neither 30-degree geographic occupancy nor synthetic routing exercises can support those routes' coverage rates. [FAA route data source](https://www.fly.faa.gov/rmt/nfdc_preferred_routes_database) · [Local measurements](evidence/).

A named match means at least one enroute reference candidate. A resolved name means a candidate selected by the service without Staff intervention. We checked against a unique U.S. position from the FAA December 24, 2026 FIX/NAV tables where the identifier had one unique position within 0.1 NM. Agreement means within 1 NM of that comparison position. This checks historical and OurAirports matches independently. A selected FAA record from the same source is classified as same-source agreement. It is not independent ground truth. A mismatched coordinate may represent a moved fix, a collision or a historical definition. An unverified selection is plausible based on resolver inputs, with no independent coordinate confirmation. Airway metrics count the requested entry-to-exit expansions, rather than the number of intermediate links.

## Results

| Configuration | Enroute name match / 1,193 | Resolved / 1,193 | Ambiguous | Missing | Known navaids / 266 | Airway ID match / 390 | Complete airway expansion / 390 | Complete route / 300 | Manual review or correction / 300 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| FlightGear | 687 | 600 | 87 | 506 | 210 | 192 | 98 | 21 | 279 |
| FAA NASR | 1,158 | 1,158 | 0 | 35 | 266 | 390 | 387 | 45 | 255 |
| OurAirports | 265 | 190 | 75 | 928 | 190 | 0 | 0 | 1 | 299 |
| FlightGear + FAA | 1,175 | 1,071 | 104 | 18 | 178 | 390 | 364 | 31 | 269 |
| FlightGear + FAA + OurAirports | 1,175 | 1,070 | 105 | 18 | 177 | 390 | 364 | 31 | 269 |

| Coordinate comparison | Independently confirmed | Same-source FAA | Unverified resolved | Incorrect positions |
| --- | ---: | ---: | ---: | ---: |
| FlightGear | 562 | 0 | 13 | 25 |
| FAA NASR | 0 | 1,144 | 14 | 0 |
| OurAirports | 179 | 0 | 11 | 0 |
| FlightGear + FAA | 15 | 1,047 | 9 | 0 |
| FlightGear + FAA + OurAirports | 15 | 1,046 | 9 | 0 |

There were 1,177 named requests with a unique comparison position. The two North Atlantic feeder routes resolved 0/2 end to end for each source configuration. The FAA option resolved 45/298 North American routes, with 383/385 airway expansions. Across all 300 strings, the study saw 381 procedure-like unsupported tokens. Common FAA misses include ZEKUS and TRFWA. The three unresolved FAA airway requests used Q133, Q816 and J59. FlightGear frequently missed identifiers including ALYRA, DEBRL and DUCEN. Its most frequent absent or unexpanded designators included Q97, Q87 and Y309. The JSON includes identifiers, per-region denominators and representative mismatches.

The engineering targets were at least 95% correctly resolved names, 90% fully expanded airway requests, 85% complete published routings and no silently wrong checked positions. FAA passed the airway threshold and gave 96% same-source position agreement across named requests. It reached only 15% complete routes as published, and independent U.S. accuracy remains unmeasured for FAA-selected points. FlightGear alone expanded 25% of airway requests and returned 25 changed or incorrect positions. The composites improved identifier presence and produced no measured mismatch on this sample, but more overlap required Staff confirmation and neither composite improved whole-route resolution over FAA alone. Recommend FAA alone for U.S. staging, with documented procedure trimming or intentional enroute-only input. Keep the original sample denominator when testing future parser changes. Defer worldwide production acceptance.

## Indexed reference inventory

| Configuration | Fix rows | Unique fix identifiers | Navaids | Airways | Indexed segments | Duplicate enroute identifiers | Occupied 30° cells |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| FlightGear | 119,713 | 115,442 | 11,588 | 7,147 | 71,426 | 5,683 | 69 |
| FAA NASR | 70,170 | 70,170 | 1,492 | 1,501 | 17,518 | 38 | 23 |
| OurAirports | 0 | 0 | 11,007 | 0 | 0 | 1,637 | 58 |
| FlightGear + FAA | 189,883 | 137,143 | 13,080 | 7,697 | 88,944 | 17,209 | 69 |
| FlightGear + FAA + OurAirports | 189,883 | 137,143 | 24,087 | 7,697 | 88,944 | 19,406 | 69 |

The inventory includes terminal fixes where present. Legacy airway rows may name multiple airways, so the indexed segment count can differ from the number of source rows even after excluding unlinked endpoints. Geographic cell counts show reference availability. They are not resolution metrics.

## Performance

Linux cloud checkout, Python 3.12, SQLite with R-tree. Figures are illustrative measured results on the pinned data. Raw bytes count the inputs presented to the importer. FlightGear's inputs were gzip, FAA and OurAirports inputs were extracted CSV. Peak RSS is the importing Python process high-water mark. Latencies are in-process SQLite/service timings and exclude network or browser rendering.

| Configuration | Raw bytes | Indexed bytes | Build s | Peak RSS KiB | Exact p95 ms | Autocomplete p95 ms | Batch p95 ms | Airway p95 ms | Complete-route p95 ms | Viewport p95 ms | Eight-reader p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| FlightGear | 3,945,246 | 29,933,568 | 5.76 | 92,156 | 0.010 | 0.080 | 0.041 | 0.130 | 0.104 | 0.843 | 55.0 |
| FAA NASR | 15,113,995 | 12,406,784 | 2.28 | 88,936 | 0.011 | 0.128 | 0.046 | 0.043 | 0.049 | 0.758 | 71.9 |
| OurAirports | 1,524,931 | 1,744,896 | 0.20 | 28,240 | 0.008 | 0.082 | 0.018 | — | 0.019 | 0.005 | 3.8 |
| FlightGear + FAA | 19,059,241 | 42,364,928 | 6.77 | 89,136 | 0.011 | 0.084 | 0.063 | 0.139 | 0.075 | 0.781 | 72.1 |
| FlightGear + FAA + OurAirports | 20,584,172 | 44,105,728 | 7.01 | 89,164 | 0.019 | 0.066 | 0.050 | 0.124 | 0.079 | 0.856 | 92.4 |

Eight local readers issued 160 resolutions with their own connections. The composite completed the run in 563 ms wall time. The timed complete route was the first successful resolution per configuration and can be short. The same evidence separately retains the common first route and longest sampled route timings. Readers do not write to the operational logbook. The backend and Chromium regressions exercise existing Otto and ACARS entry points. The microbenchmark does not quantify production worker contention or browser frame rate.

## Reproduce

Use the pinned [source files](sources.md), the published FAA RMT CSV and the dated NASR CSV directory. The RMT file SHA-256 was eb0969a1d2c80c0687d4568b4b5f9d7322974f733410ae90b1176e0c3bc71e9e. The 300 selected input rows hash was faa969f5e8c12a937d34e8cf7668dd530713480a9b7352958c17f4c7fe82d012. Save the raw file separately when reproducing the run because RMT rotates the published CSV.

Run each source combination with a new local output file and its own declaration JSON. Optionally pass a separate CSV of authorized PAC routes using the origin,destination,region,route headings.

~~~sh
python tools/nav_coverage.py --sources sources.json --database /local/nav-study.db \
  --report report.json --rmt prefroutes.csv --faa-verification /local/nasr-csv
~~~

An isolated Staff API exercise imported the pinned FlightGear ZIP, activated it, expanded V388 in a published KPSP–KLAX route, and saved 104.44 NM of validated geometry. It then activated the dated FAA reference and rolled back to the FlightGear generation. The saved route and provenance were unchanged. Separate synthetic browser and rotation tests exercise manual selections, map controls, SimBrief review handoff, immutable released geometry, continuation and settlement. Their coverage is functional evidence.

## FSBuild and NAV-01A follow-up

The supplied AIRAC 2613 package was inspected for structure only. [File counts, rights and format limits](fsbuild.md). No licensed FSBuild records were indexed or activated. The earlier FAA result above applies to the original enroute-only resolver and published U.S. sample. Terminal support and FSBuild's newer publication do not establish any new real-world coverage.

The synthetic exercise resolved coordinate-only strings on ten PAC airport pairs, including VHHH–PANC, ZSPD–PANC, PANC–KCVG, VHHH–EDDP, LIMC–HAAB, KMIA–SCEL, EDDP–KCVG, OMDW–VHHH, VHHH–YSSY and a PANC–EDDP polar path. All ten resolved with coordinate tokens and all ten failed completion when a nonexistent named token was added. These validate parsing and missing-token accounting. A separate synthetic FSBuild fixture verifies a duplicate waypoint, one connected forward airway, an invalid reverse expansion, SID and STAR selection, and explicit partial terminal resolution. No current published airway or procedure assignments are inferred for any of those ten corridors.

A synthetic FSBuild-scale test expanded that fixture with 312,000 evenly distributed generated fixes and 384,000 approach legs across 16,000 test identifiers. It built a 76.3 MB index from 54.6 MB of text in 9.88 s. Import process peak RSS was 182,328 KiB. Measured in-process p95 for 200 calls each was 0.007 ms exact, 0.070 ms autocomplete, 0.021 ms four-point batch, 0.023 ms for the small fixture airway, 0.085 ms terminal-route resolution and 0.998 ms for a Date Line viewport. Eight parallel readers each ran 25 terminal-route queries and had p95 times between 7.77 and 12.68 ms. This measures a large point and terminal index with a sparse fixture airway graph. It does not measure full FSBuild airway graph build and query costs.

In an isolated Chromium exercise with the authorized FlightGear reference (131,301 indexed points), enabling high airways, low airways, navaids and nearby fixes reached the DOM in 451, 255, 299 and 267 ms respectively at zoom 8. The requests returned 122, 150, 37 and 150 features and used the bounded reference endpoints. Basemap network requests were disabled during measurement. The timing includes debounce and browser rendering. The terminal map and airport inspector use the synthetic import shown in the [Staff guide screenshots](staff-guide.md).

To reproduce the synthetic corridor and format checks run `python -m pytest -q tests/test_nav_fsbuild.py`. Before a licensed production decision, repeat import and measured route coverage with a rights-cleared full release and contemporary representative authorized route strings, including each of the seven continental regions and oceanic and polar operations. The absence of that corpus leaves complete-route, ambiguous-fix, connected-airway and terminal readiness unmeasured outside the regional baseline.
