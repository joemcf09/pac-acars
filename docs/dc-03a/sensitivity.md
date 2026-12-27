# Warehouse and demand sensitivity

Isolated evaluation used 255,000 lb at VHHH and moved the PANC queue between three stock conditions. The first nine rows remove established-service evidence while retaining incidental baseline demand. Combined rows use the proposed PANC, PHNL and VHHH capacities and inherit admission percentages. Recent human PANC–KCVG and completed commercial Otto VHHH–PANC service were seeded for the combined, reverse and local comparisons. The dated-lift row supplies synthetic dated confidence to the same calculation used by the SOC projection. The no-fit row simulates unavailable compatible onward payload. The separate SOC publication and materialization suites exercise dated timetable persistence.

PHNL had eight outbound edges in the verified catalogue and did not qualify as an intermediate gateway there. Four additional synthetic eligible edges satisfy the existing gateway criterion for that one fixture. PHNL is never special-cased. EDDP is an ordinary inherited gateway.

Matched rows with a trial use 48 half-hour worker opportunities on matched starting inventory for each case. The real worker selection, packing, admission and receipt insertion ran inside a rollback boundary. The worker's system visits and random draws can produce zero admissions even when the expected tender rate is positive.

| Scenario and commercial path | Intermediate physical capacity | Physical occupancy / conservative admission headroom at stop | Influence | Raw → adjusted factor | Baseline / established lb/day | Expected lb/day | Portfolio | Trial admitted |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| uncongested · VHHH → PANC → KCVG | 600,000 lb | 16.7% / 410,000 lb | 100% | 0.926 → 0.926 | 234 / 0 | 40.7 | Included | — |
| uncongested · VHHH → PANC → KCVG | 600,000 lb | 16.7% / 410,000 lb | 25% | 0.926 → 0.982 | 234 / 0 | 43.1 | Included | — |
| uncongested · VHHH → PANC → KCVG | 600,000 lb | 16.7% / 410,000 lb | 0% | 0.926 → 1.000 | 234 / 0 | 43.9 | Included | — |
| near ceiling · VHHH → PANC → KCVG | 600,000 lb | 83.3% / 10,000 lb | 100% | 0.031 → 0.031 | 234 / 0 | 0.0 | Excluded | — |
| near ceiling · VHHH → PANC → KCVG | 600,000 lb | 83.3% / 10,000 lb | 25% | 0.031 → 0.758 | 234 / 0 | 33.3 | Included | — |
| near ceiling · VHHH → PANC → KCVG | 600,000 lb | 83.3% / 10,000 lb | 0% | 0.031 → 1.000 | 234 / 0 | 43.9 | Included | — |
| over capacity · VHHH → PANC → KCVG | 600,000 lb | 103.3% / 0 lb | 100% | 0.000 → 0.000 | 234 / 0 | 0.0 | Excluded | 0 AWBs / 0 lb |
| over capacity · VHHH → PANC → KCVG | 600,000 lb | 103.3% / 0 lb | 25% | 0.000 → 0.750 | 234 / 0 | 33.0 | Included | 0 AWBs / 0 lb |
| over capacity · VHHH → PANC → KCVG | 600,000 lb | 103.3% / 0 lb | 0% | 0.000 → 1.000 | 234 / 0 | 43.9 | Included | 0 AWBs / 0 lb |
| Combined proposed · VHHH → PANC → KCVG | 1,500,000 lb | 41.3% / 655,000 lb | 25% | 0.684 → 0.921 | 234 / 21695 | 5045.4 | Included | 1 AWBs / 9,790 lb |
| Combined with dated lift evidence · VHHH → PANC → KCVG | 1,500,000 lb | 41.3% / 655,000 lb | 25% | 0.684 → 0.921 | 234 / 300694 | 69236.3 | Included | — |
| Combined without onward fit · VHHH → PANC → KCVG | 1,500,000 lb | 41.3% / 655,000 lb | 25% | 0.684 → 0.921 | 234 / 21695 | 0.0 | Included | — |
| Reverse · KCVG → PANC → VHHH | 1,500,000 lb | 41.3% / 655,000 lb | 25% | 0.684 → 0.921 | 117 / 0 | 107.8 | Included | — |
| Synthetic PHNL gateway · KLAX → PHNL → NZAA | 500,000 lb | 76.0% / 45,000 lb | 25% | 0.164 → 0.791 | 34 / 0 | 0.0 | Excluded | — |
| Local Anchorage origin · PANC → KCVG | — | — | — | — | 429 / 28637 | 542.2 | Included | — |
| Local Anchorage destination · VHHH → PANC | — | — | — | — | 792 / 33261 | 3317.2 | Included | — |
| Ordinary inherited stop · KCVG → EDDP → EETN | 250,000 lb | 68.0% / 42,500 lb | 100% | 0.300 → 0.300 | 78 / 0 | 0.0 | Excluded | — |

Intermediate pressure affects commercial demand only. Local Anchorage endpoints use the existing local endpoint and origin controls. The no-fit preview yields zero admissible tender rate even when the market remains in the proposed portfolio. The existing stock held aboard, awaiting processing, or committed inbound remains protected. None of these trials changes settlement or any existing cargo record.
