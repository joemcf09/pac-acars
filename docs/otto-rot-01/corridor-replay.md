# VHHH 747-8F corridor replay

These synthetic runs use the checked-in fleet and schedule catalogue, calibrated tariff and demand code, and isolated databases. Opening inventory is empty. An owner-authorized representative snapshot was unavailable. The 150,000 lb/day comparison allocates 100% to North America, matching PR #245's sensitivity. An airport-wide target of 150,000 lb/day at 80% North America corresponds to 120,000 lb/day in the region. Targets exceeding the Staff limit are available only in the runner.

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
