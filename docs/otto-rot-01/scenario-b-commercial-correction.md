# Scenario B commercial cargo correction

The demand worker now credits each completed rotation between its commercial endpoints. A technical PANC arrival or departure contributes no VHHH–PANC or PANC–KCVG commercial service on the VHHH–KCVG itinerary. Independently published and flown commercial services still earn their own credit. Financial settlements, physical flight records and aircraft utilization retain the physical legs.

Ordinary tenders, strategic planning, forecasting and paperwork generation use the same capacity filter. The VHHH–PANC–KCVG payload is limited by the lower feasible sector payload on one compatible aircraft. The Otto release also uses this downstream payload estimate, then checks current aircraft, fuel and loading constraints for each individual sector. The commercial AWB points to KCVG and the same-tail custody path carries it through PANC. An otherwise equivalent PANC warehouse connection is available as a fallback when a same-tail path is unavailable. The forecast excludes unreachable merchandise from credit against the strategic target. Existing tariff and once-only recognition rules apply at the commercial delivery.

## Deterministic verification

The regression reproduces Scenario B's demand inputs and publishes the 747-8F rotation in an isolated database. It demonstrates that the synthetic catalogued VHHH–KCVG market has feasible lift on both physical legs even though the previous paperwork estimate rejects the combined distance as one sector.

A separately published VHHH–PANC service still has its own commercial market and receives a PANC-final ordinary AWB. Ordinary and strategic selection favor the through path over an equivalent offered warehouse path and retain the latter as a feasible alternative. The independent local service can release the PANC-final AWB while the KCVG AWB remains eligible for the same-tail rotation. An infeasible through market receives zero forecast credit.

The real Otto worker flies both outbound sectors. At PANC the KCVG AWB is aboard, with zero recognized revenue and zero technical-market service credit. Its commercial arrival at KCVG produces exactly one recognition effect and one VHHH–KCVG service credit. A separately recorded accepted commercial VHHH–PANC movement earns one local credit. Both credits remain available after switching the timetable to legacy mode. [Deterministic regression](../../tests/test_otto_rotation_demand.py)

## Matched 32 operating days

Both implementations used seeds 231 and 946, 32 daily releases and two runout days. Each run completed 32 departures, 128 dedicated sectors and the same physical and background flight schedule for its seed. The configured regional target was 150,000 lb/day, or 4.8M lb across the cohort. Starting cargo inventory was empty. The runs used the same fleet, tariffs, costs, maintenance and warehouse settings.

| VHHH-origin North American cohort or dedicated result | Seed 231 baseline | Seed 231 corrected | Seed 946 baseline | Seed 946 corrected |
| --- | ---: | ---: | ---: | ---: |
| North American ordinary intake, lb | 2,267,461 | 4,234,984 | 2,337,513 | 4,571,497 |
| North American strategic supplement, lb | 181,131 | 139,083 | 127,173 | 80,090 |
| North American total admitted, lb | 2,448,592 | 4,374,067 | 2,464,686 | 4,651,587 |
| PANC-final admitted, lb | 2,083,033 | 329,860 | 2,076,032 | 388,768 |
| KCVG-final admitted, lb | 15,709 | 2,964,592 | 51,468 | 3,076,339 |
| Other North American finals admitted, lb | 349,850 | 1,079,615 | 337,186 | 1,186,480 |
| North American freight transited PANC aboard, lb | 24,389 | 2,723,285 | 52,508 | 2,785,126 |
| North American freight used PANC warehouse transit, lb | 0 | 0 | 0 | 0 |
| Collected by the dedicated outbound, lb | 24,389 | 2,723,285 | 52,508 | 2,785,126 |
| Delivered at final destination, lb | 24,389 | 2,177,134 | 52,508 | 2,257,861 |
| Expired and withdrawn, lb | 2,259,552 | 1,853,623 | 2,139,505 | 2,081,696 |
| Remaining at cutoff, lb | 164,651 | 343,310 | 272,673 | 312,030 |
| Configured target minus admissions, lb | 2,351,408 | 425,933 | 2,335,314 | 148,413 |
| Dedicated operating revenue | $9,545,970 | $18,581,764 | $8,919,804 | $17,962,328 |
| Dedicated operating cost | $19,756,779 | $19,993,333 | $19,734,265 | $19,972,284 |
| Dedicated operating contribution | −$10,210,809 | −$1,411,569 | −$10,814,461 | −$2,009,956 |
| Average contribution per complete rotation | −$319,088 | −$44,112 | −$337,952 | −$62,811 |

Admissions equal delivered, expired and remaining freight in all four runs. Collected is an intermediate milestone and may include cargo subsequently expired or still open. PANC transit fields measure physical movements of North American consignments that had another final destination. The daily target gap compares an admission target with receipts. The expired and remaining lines count real unserved shipments.

## Dedicated aircraft by sector

Each row covers 32 flights of that sector. Eligible pounds are measured at release, and repeat across flights when the same waiting AWB remains eligible. Each weight load factor divides actual payload by achievable sector payload.

| Seed / implementation | Sector | Mean eligible lb | Mean payload lb | Weight load | Mean revenue | Mean operating cost | Empty sectors |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 231 baseline | VHHH–PANC | 36,082 | 36,082 | 12.32% | $0 | $189,286 | 6 |
| 231 baseline | PANC–KCVG | 36,082 | 36,082 | 12.23% | $169,007 | $119,244 | 6 |
| 231 baseline | KCVG–PANC | 70,251 | 65,473 | 22.19% | $101,393 | $120,844 | 0 |
| 231 baseline | PANC–VHHH | 12,927 | 12,927 | 4.38% | $27,912 | $188,026 | 8 |
| 231 corrected | VHHH–PANC | 565,718 | 107,537 | 36.71% | $0 | $193,175 | 1 |
| 231 corrected | PANC–KCVG | 107,537 | 107,537 | 36.45% | $462,781 | $123,133 | 1 |
| 231 corrected | KCVG–PANC | 64,319 | 60,720 | 20.58% | $95,169 | $120,585 | 0 |
| 231 corrected | PANC–VHHH | 10,578 | 10,578 | 3.59% | $22,730 | $187,898 | 11 |
| 946 baseline | VHHH–PANC | 35,301 | 35,301 | 12.05% | $0 | $189,243 | 7 |
| 946 baseline | PANC–KCVG | 35,301 | 35,301 | 11.97% | $165,810 | $119,201 | 7 |
| 946 baseline | KCVG–PANC | 58,724 | 56,461 | 19.14% | $90,363 | $120,353 | 0 |
| 946 baseline | PANC–VHHH | 10,575 | 10,575 | 3.58% | $22,571 | $187,898 | 8 |
| 946 corrected | VHHH–PANC | 571,036 | 109,126 | 37.26% | $0 | $193,262 | 1 |
| 946 corrected | PANC–KCVG | 109,126 | 109,126 | 36.99% | $466,731 | $123,220 | 1 |
| 946 corrected | KCVG–PANC | 50,816 | 49,103 | 16.65% | $79,913 | $119,953 | 1 |
| 946 corrected | PANC–VHHH | 6,931 | 6,931 | 2.35% | $14,678 | $187,699 | 11 |

The raw evidence includes ordered eligibility and exclusion reasons for each VHHH departure, payload and reconciliation per physical sector, AWB custody chronology, and the treasury bridge. The daily CSV reports ordinary and strategic AWBs and pounds for every final destination admitted in each run.

[Daily intake CSV](evidence/scenario-b-commercial-daily.csv) · [Raw matched runs](evidence/scenario-b-commercial-replay.tar.gz).

## Remaining operational limits

PANC represented about 84–85% of North American admissions in the baseline and 7.5–8.4% after the correction. The independent commercial offer remained in the catalogue, but the retained Scenario B roster flew no dedicated commercial VHHH–PANC departure. The matched test checks the independent service separately. The corrected runs concentrated 67.8% and 66.1% of admissions at KCVG, the dedicated rotation's only North American commercial unload on the outbound. Of the through freight loaded for KCVG itself, 2,100,563 and 2,152,328 lb reached KCVG. That included 1,701,548 and 1,681,356 lb delivered late. About 546,000 and 527,000 lb carried through Anchorage for other finals expired after onward availability or fulfillment fell short. The ledger distinguishes those outcomes from uncollected stock.

Each corrected outbound pair earned a positive operating contribution. The PANC–VHHH backhaul alone lost $5.29M and $5.54M and flew empty 11 times in each seed. Backhaul performance and late delivery remain material barriers to a commercial release. The regional allocation policy stays at its previous settings for owner review.

## Reproduction and scope

The baseline application was `188a971`. The comparison uses the same reporting code for both builds. Run `python tools/otto_corridor_replay.py --scenario B --seed 231 --days 32 --output /tmp/scenario-b-231.json` in an isolated checkout. Repeat with seed 946 and a different output path. Apply the same replay reporting changes to the baseline to reproduce the daily intake and destination balances. Use the original 90-day assessment separately for the A-check and fleet-continuity finding. [Retained 90-day assessment](reconciled-verification.md#daily-vhhh-747-8f-over-90-days)

Both the original and corrected comparisons use synthetic starting inventories and fleet positioning. No tariff, aircraft operating cost, warehouse limit, maintenance threshold, destination allocation policy or strategic export target was adjusted for this comparison. The owner can use the data to review the corrected operation before making any activation decision.
