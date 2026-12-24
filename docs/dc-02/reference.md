# Airport and trade reference

[`cargo_markets.json`](../../data/cargo_markets.json) version `dc-02.1` contains independently chosen simulation priors and links to the published evidence. It carries 13 airport overrides and four directional trade overrides. The bundled file contains no copied traffic tables or commercial extracts. An airport weight is relative commercial potential. It can differ substantially from the airport's position in a public traffic ranking.

| Case | Weight | Basis |
| --- | ---: | --- |
| HKG / VHHH, PVG / ZSPD | 1.00, 0.95 | Global gateways with about 5.07m and 4.09m metric tonnes in the ACI CY 2025 table. These are aggregate airport throughput figures. [ACI](https://aci.aero/2026/07/15/worlds-busiest-airports-atlanta-holds-asia-climbs-strong-demand-while-asia-pacific-growth-reshape-the-rankings/) |
| ANC / PANC | 0.55 | ACI reports about 3.85m tonnes including transit. Anchorage is also a regional distribution center. The prior discounts transit throughput. [ACI](https://aci.aero/2026/07/15/worlds-busiest-airports-atlanta-holds-asia-climbs-strong-demand-while-asia-pacific-growth-reshape-the-rankings/) |
| MIA / KMIA | 0.90 | Local CY 2025 throughput is about 3.449m US short tons of freight and mail, with domestic/international and arrival/departure splits. Those splits identify handling activity and cannot resolve the original waybill origin or final destination. [Miami-Dade Aviation](https://www.miami-airport.com/library/pdfdoc/Traffic%20Reports/Year-End%202025%20Traffic%20Report.pdf) |
| SDF / KSDF, MEM / KMEM, CVG / KCVG | 0.50, 0.50, 0.65 | The FAA lists 19.67bn, 16.27bn and 8.55bn pounds of qualifying all-cargo **aircraft landed weight**, which includes the aircraft. The accessible-market discount for captive integrator cargo and the higher prior at a PAC network hub are simulation judgments. [FAA](https://www.faa.gov/airports/planning_capacity/passenger_allcargo_stats/passenger/arp-CY2025-all-cargo-airports.pdf) |
| FRA / EDDF, LEJ / EDDP, MXP / LIMC | 0.85, 0.55, 0.65 | About 2.027m, 1.391m and 0.763m metric tonnes of loaded/unloaded freight and mail in CY 2025. Leipzig's cargo-only flight count measures movements. Its hub weight discounts integrator concentration. [Eurostat](https://ec.europa.eu/eurostat/statistics-explained/index.php?title=Air_freight_transport_statistics) |
| BET / PABE | 0.12 | The Alaska freight plan describes Bethel's role in regional distribution. Its absence from the FAA qualifying 2025 summary is a coverage gap. This prior recognizes thin, essential freight and avoids attributing Anchorage transit traffic to Bethel. [Alaska DOT freight plan](https://dot.alaska.gov/alaskamoves2050/docs/25697_Alaska_Strategic_Freight_Plan_REDUCED_122222.pdf#page=42) |
| HNL / PHNL, MKK / PHMK | 0.55, 0.10 | Hawai‘i reports enplaned and deplaned freight and mail in US short tons excluding transit, with about 623,151 and 3,605 short tons respectively in CY 2025. [Hawai‘i DOT](https://hidot.hawaii.gov/airports/files/2026/02/DOT-Air-Statistics-CY-2021-through-Dec-2025.pdf) |

ACI's public figures include reported freight and mail, with transit treatment varying by airport. FAA's denominator is aircraft weight. Eurostat and airport authorities report handled freight and mail with differing transit and market coverage. Separate airport records for Dubai DXB and DWC, or nearby airport systems, must retain their own ICAO/IATA mapping. Throughput includes transfer and captive operations where applicable. Treat a reported dash, suppression or omitted row as missing. An explicit measured zero would describe the source's period and scope. It would still require context before choosing a simulation prior. [DC-00A source inventory and limitations](../dc-00/airport-demand.md)

BTS T-100 supplies a useful follow-on cross-check of reported freight and mail in pounds for US-related travel. Segment records describe an aircraft leg and On-Flight Market records describe traffic between points of the same flight, with no end-to-end AWB or commodity profile. The first version uses no T-100 raw extracts or directional airport point estimates. It also uses no restricted ACI full datasets, aircraft movement dumps or licensing-dependent runtime service. [BTS table definitions](https://www.transtats.bts.gov/DatabaseInfo.asp?QO_VQ=EED) · [Eurostat reuse notice](https://ec.europa.eu/eurostat/help/copyright-notice)

## Fallback and maintenance

The fallback for a known non-reference airport uses its existing PAC airport data. A PAC network hub starts at 0.45, large airports with at least 7,500 ft of runway at 0.40, other large or medium airports at 0.22, and small or limited-infrastructure airports at 0.08. An unclassified catalogue airport also uses 0.08 and explicitly reports missing airport data. The fallback requires no completed PAC flights. Network role and runway class inform the prior and never certify a route or aircraft.

For a release update, collect the public facts for a small representative set, recording source, reporting period, exact unit and coverage. Resolve IATA to the existing ICAO identity. Annotate transit, aircraft-weight and captive activity, then choose a documented role and a relative coefficient independently of any raw scale. Add or amend the small curated JSON entry, increase the reference version, and run `python tools/cargo_market_demand.py validate --reference path/to/candidate.json`. The validator checks duplicate keys, the reference shape, source identifiers, ICAO/IATA crosswalk, and legal factor ranges. Replay `scenarios` after placing the candidate in a test release, compare ranks and directional ratios, and review the changes with the maintainer. Use published aggregates and cite their origin. Check rights before using or distributing additional data. No periodic update or data expiry is required.

## Ordered trade calibration

DC-02 uses the seven existing region identifiers. Same-region and unavailable directions receive a neutral trade factor. If the scheduled matrix cannot be loaded, unaffected modeled directions use a neutral fallback and disclose the missing policy. Overrides use Boeing's historical regional comparison as a calibration guide.

| Direction | Existing scheduled factor | DC-02 persistent market prior |
| --- | ---: | ---: |
| AS → NA | 1.25 | 1.20 |
| NA → AS | 0.45 | 0.60 |
| AS → EU | 1.25 | 1.05 |
| EU → AS | 0.55 | 0.95 |
| SA → NA | 0.95 | 0.95 |
| NA → SA | 0.85 | 0.85 |

The 2023 East Asia–North America freight comparison is close to 2:1 and Europe–East Asia more balanced. The first four values express those broad patterns as simulation priors. The South America pair keeps the legacy 1.12 ratio pending trade-specific flow evidence. Miami airport-wide arrival/departure totals are too broad to calibrate individual produce corridors. The model reports separate directional commodity descriptions wherever the existing catalogue provides them. [Boeing historical market comparisons](https://www.boeing.com/content/dam/boeing/boeingdotcom/market/assets/downloads/Boeing-WACF-2024.pdf) · [Legacy regional matrix](../../data/cargo_demand.json)
