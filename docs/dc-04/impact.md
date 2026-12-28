# DC-04 quantitative impact

The matched-load assessment covers 5,261 viable route and aircraft scenarios across the 1,078 public scheduled profiles, with 1,061 eligible service edges and 335 origin stations. Each scenario uses observed PAC configuration, the same payload and cube before and after, an illustrative 55% of usable payload room, applicable aircraft cube limits, a $3.25/gal fuel assumption and an on-time outcome. Costs and captain pay use the existing economics and pay calculations. The runs are sensitivity cases across supported aircraft, with no weighting for actual scheduled frequency, company commitments or private treasury data. Hypothetical human compensation includes modeled hourly pay plus existing positive-profit share.

| Metric | Existing tariff | Calibrated tariff |
| --- | ---: | ---: |
| USD per chargeable kg | 2.6527 | 2.6254 |
| USD per physical freight tonne-km | 0.7971 | 0.7889 |
| Average modeled flight revenue | $62,470 | $61,829 |
| Operating margin before pilot wallet postings | 25.46% | 24.69% |
| Average human captain pay | $1,607.99 | $1,582.58 |
| Loss-making Otto cases | 1,329 | 1,343 |
| Loss-making human cases including modeled pilot pay | 1,452 | 1,470 |
| Total Otto contribution across scenarios | $83.67M | $80.30M |
| Total human contribution after modeled flight pay | $75.21M | $71.97M |

| Direction | Cases | Average flight revenue, existing → calibrated | Operating margin, existing → calibrated |
| --- | ---: | ---: | ---: |
| Asia to North America | 34 | $289,002 → $279,426 | 38.52% → 36.41% |
| Asia to Europe | 42 | $203,897 → $200,389 | 33.03% → 31.86% |
| Europe to Asia | 42 | $162,274 → $138,427 | 15.63% → 1.10% |
| Europe to North America | 106 | $223,344 → $205,432 | 32.01% → 26.08% |
| North America to Europe | 106 | $198,452 → $198,452 | 23.47% → 23.47% |
| South America to North America | 98 | $105,769 → $105,769 | 22.48% → 22.48% |

The Asia aggregates include flights outside the proxy's covered countries. Europe-to-Asia loss cases increased from 13 to 19 after limiting the backhaul proxy to China and Hong Kong. On the modeled Milan–Shanghai 777F general cargo case, flight revenue falls from $279,913 to $104,926 and Otto contribution from $73,042 to a $101,945 loss. Milan–Dhaka retains its existing price. Hong Kong–Anchorage 777F high-value revenue falls from $379,139 to $345,525, with contribution still positive at $158,605. Lima–Miami 767 perishable freight retains $75,427 revenue and $8,010 contribution. Anchorage–Bethel 737 mail retains its $1,520 operating loss.

| Aircraft | Cases | Average flight revenue, existing → calibrated |
| --- | ---: | ---: |
| 737-800BCF | 700 | $20,919 → $20,916 |
| A300-600F | 570 | $49,921 → $49,895 |
| 767-300F | 476 | $66,136 → $66,032 |
| MD-11F | 219 | $151,489 → $150,094 |
| 777F | 281 | $218,469 → $212,435 |
| 747-8F | 229 | $259,410 → $255,161 |

The comparison includes an illustrative mixed PAC and agreed Interline load. Its agreed partner amount stays fixed as the native charge changes. Existing Interline agreements, ACMI terms and recognized legacy charges retain their own settlement paths. Tests cover zero customer revenue for physical equipment and preservation of pre-existing native terms.

The pooled margin stays positive under these assumptions. A 0.77-point margin decline and 1.03% lower modeled flight revenue warrant separate pricing acceptance. The selected backhaul widebody cases can lose money even at a meaningful load. These figures have no fleet utilization forecast, fixed treasury overhead allocation, customer behavioral response or annual cashflow assumptions.

## Reproduce

```sh
python tools/compare_commodity_markets.py --start 2026-11-09 --days 3 > dc04-replay.json
```

The replay uses isolated synthetic inventory and seeds the 30-minute stock worker from the UTC tick. It covers the full eligible public network and offers one illustrative published service per day on all eligible sectors. It holds freight until rollover so the admission and occupancy paths see a conservative accumulating backlog. The comparison produces separate baseline, commodity-only and dual-control output. The flight scenario section holds the manifest basis constant so it isolates tariff effects.
