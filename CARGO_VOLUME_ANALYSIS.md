# Volume-driven cargo generation and freight pricing

PAC's existing `volumetric_loading` setting remains off by default. With it on, eligible live-board scenarios use their existing load ranges as fractions of effective cargo volume. PAC selects the route, lead aircraft and commodity first, then estimates the consignment density from the dispatch commodity pool. Effective volume is 90% of rated volume. Target volume multiplied by density gives the planned physical payload. PAC applies the structural payload and sampled scenario shipment limits, rounds down to a 500 lb increment, and recommends aircraft that fit the resulting weight and estimated volume. The mission records its target volume fraction, realized volume and weight fractions, and binding constraint.

Ferry and training scenarios, specified live-animal, outsize and dedicated consignments, and aircraft with missing volume data retain weight-based generation. The existing booking-time load caps and dispatch checks still apply. Published mission, booking and PIREP records require no data migration.

## Pricing and settlement

New eligible bookings save their USD-per-chargeable-kg rate. Draft estimates build the same seeded manifest as the release, including selected transfers and omitted units. The quote and PIREP settlement use the same calculation. For each manifested own shipment, take the greater of physical kilograms or AWB cubic metres multiplied by 166.67. Sum those shipment-level charges at the booking's rate. Where measurements are missing, PAC uses the shipment commodity density or, for an unmanifested quote, the mission's estimated density.

The consolidated tariff uses PAC's existing AWB service class and its rate midpoint. The service factor is the square root of the ratio of that midpoint to the general freight midpoint. Multiply it by `1.20 + 0.00057 × distance_nm + 0.00040 × max(0, distance_nm − 2500)` for the tariff in USD per chargeable kg. This uses a single service rate for a consignment and excludes retail AWB surcharges. The calibration is isolated in `economics.freight_rate()`.

The operating cost calculation uses physical payload, block time and fuel. Service credits and delivery penalties still apply. Transfers, including prepaid recovery AWBs, contribute weight and handling costs. Their freight revenue is excluded from the receiving flight's tariff. Existing bookings use their original pricing path, including when the switch is enabled after booking. Crew placements, wet leases and ferry flights keep their existing financial treatment. Turning the switch off prevents new tariff bookings and preserves any rate already agreed on a booking.

## Statistical method

Run from the PAC checkout with Python dependencies installed.

```sh
python tools/compare_cargo_generation.py --missions 10000 --seed 72026 --by-commodity
```

Each pair uses the same scenario, commodity, route and lead aircraft. Scenarios are sampled across the year using their board weights and seasonal availability. Both sides keep the existing booking volume cap. The existing side uses weight-based generation and the pre-feature cost-plus model with the volume setting enabled. The proposed side uses volume-driven generation where eligible and the calibrated tariff. Each side builds and measures its own dispatch and AWBs. Load factors in the tables use rated fleet volume and structural payload so both sides share the same denominators. Generation constraints refer to the sampled target volume and the two weight caps. Margin is profit divided by revenue. Weighted margin is total profit divided by total revenue.

The calculations model a fully delivered dispatch with planned fuel and block time. They exclude service penalties, incidents, transfers and ferry flights. The AWB comparator is the freight line from the same proposed manifests, excluding surcharges.

## Results

10,000 paired missions per model with seed 72026 (13 rejected draws with no feasible legacy leg).

| Metric | Existing | Proposed |
| --- | ---: | ---: |
| Published weight load %, mean / median | 49.8 / 54.9 | 55.8 / 59.3 |
| Published volume load %, mean / median | 37.9 / 35.4 | 40.3 / 43.8 |
| Manifested weight load %, mean / median | 49.3 / 54.6 | 55.7 / 59.0 |
| Manifested volume load %, mean / median | 37.5 / 35.5 | 40.6 / 43.4 |
| Manifest closer to volume capacity | 13.0% | 13.0% |
| Manifest closer to weight capacity | 87.0% | 87.0% |
| Booking volume caps | 4.0% | 0.5% |
| Projected profitable flights | 100.0% | 58.7% |
| Mean revenue | 162,544 | 163,482 |
| Mean cost | 131,281 | 131,833 |
| Mean profit | 31,262 | 31,649 |
| Mean margin | 20.8 | -30.8 |
| Weighted margin | 19.2% | 19.4% |
| Mean proposed AWB retail freight | — | 236,050 |

Of 6,089 volume-generated missions, the sampled volume target bound 3,112 (51.1%), structural weight bound 1,820 (29.9%), and the scenario shipment cap bound 1,157 (19.0%). Another 3,911 missions used weight-based generation. The share of manifested loads closer to rated volume than structural weight stayed at 13.0%. The dense cargo and fixed-consignment mix explains why higher average volume occupancy did not translate into more volume-limited manifests. Booking-time volume caps fell from 4.0% to 0.5%.

The raw retail AWB freight lines averaged $236,050, about 79% above new modeled operating cost. The calibrated tariff produced an aggregate 19.4% margin, close to the previous 19.2%. Individual results spread much wider. Low-revenue flights drove the unweighted mean margin below zero even though 58.7% of flights were profitable. Several smaller freighters averaged small losses, while the 747-8F and long-haul high-density sectors generated substantial profits.

### Aircraft payload distributions and economics

| Aircraft | Pairs | Existing payload lb P10 / median / P90 | Proposed payload lb P10 / median / P90 | Existing mean revenue/cost/profit | Proposed mean revenue/cost/profit | Proposed raw AWB freight mean |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A306F | 332 | 18,000 / 55,250 / 83,000 | 18,000 / 65,750 / 106,000 | 62,615/50,966/11,649 | 70,646/51,586/19,060 | 163,330 |
| A332F | 558 | 17,850 / 53,000 / 107,150 | 17,850 / 54,750 / 136,500 | 110,789/92,652/18,136 | 88,997/93,324/-4,327 | 170,259 |
| B722F | 240 | 7,400 / 31,000 / 42,550 | 7,400 / 32,000 / 47,550 | 37,567/31,394/6,172 | 27,950/31,493/-3,543 | 69,962 |
| B732F | 746 | 10,500 / 16,500 / 21,500 | 12,500 / 20,500 / 28,000 | 22,446/15,585/6,861 | 15,649/15,797/-149 | 42,967 |
| B733F | 332 | 5,500 / 18,500 / 23,950 | 5,500 / 23,500 / 35,450 | 26,313/18,038/8,275 | 18,139/18,307/-168 | 47,699 |
| B738F | 294 | 5,500 / 20,500 / 29,500 | 5,500 / 30,250 / 44,000 | 38,356/26,552/11,804 | 25,846/26,984/-1,137 | 62,175 |
| B742F | 898 | 25,500 / 142,500 / 204,500 | 25,500 / 141,250 / 242,000 | 158,188/132,825/25,363 | 160,880/133,408/27,471 | 280,889 |
| B744F | 1,089 | 32,400 / 155,500 / 209,000 | 32,500 / 156,000 / 249,000 | 187,989/150,307/37,683 | 198,125/151,057/47,068 | 296,256 |
| B748F | 2,402 | 33,500 / 185,500 / 249,000 | 33,500 / 184,000 / 295,000 | 274,674/228,680/45,994 | 309,586/229,512/80,073 | 372,632 |
| B752F | 460 | 13,500 / 48,000 / 66,500 | 13,500 / 46,750 / 81,500 | 68,047/46,114/21,934 | 51,546/46,233/5,314 | 106,113 |
| B763F | 432 | 14,000 / 53,500 / 92,450 | 14,000 / 58,500 / 116,000 | 87,024/62,384/24,640 | 71,888/63,035/8,853 | 154,575 |
| B77F | 1,593 | 23,500 / 123,500 / 185,500 | 23,500 / 124,000 / 224,500 | 208,897/171,230/37,667 | 193,077/171,622/21,455 | 260,857 |
| MD11F | 624 | 20,000 / 52,000 / 157,500 | 19,500 / 52,500 / 197,500 | 142,381/93,034/49,347 | 101,787/93,422/8,366 | 203,930 |

### Distance bands

| Distance band | Pairs | Existing payload lb P10 / median / P90 | Proposed payload lb P10 / median / P90 | Existing mean revenue/cost/profit | Proposed mean revenue/cost/profit | Proposed raw AWB freight mean |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 750–2,499 nm | 3,973 | 18,000 / 70,000 / 204,500 | 21,000 / 86,000 / 242,000 | 103,281/82,607/20,673 | 116,023/83,208/32,815 | 219,986 |
| < 750 nm | 1,747 | 11,000 / 23,500 / 179,500 | 12,500 / 29,500 / 195,500 | 33,863/25,961/7,902 | 50,810/26,357/24,453 | 141,437 |
| ≥ 2,500 nm | 4,280 | 22,500 / 76,000 / 227,000 | 22,500 / 81,500 / 279,050 | 270,080/219,453/50,627 | 253,528/220,024/33,504 | 289,581 |

### Representative commodities

| Commodity | Pairs | Existing payload lb P10 / median / P90 | Proposed payload lb P10 / median / P90 |
| --- | ---: | ---: | ---: |
| Cross-border e-commerce parcels | 42 | 181,000 / 227,750 / 237,000 | 147,550 / 186,250 / 218,900 |
| Fresh-cut roses and carnations | 62 | 155,000 / 175,500 / 203,500 | 134,050 / 151,750 / 172,700 |
| Just-in-time automotive parts | 98 | 63,350 / 91,500 / 176,900 | 87,500 / 136,500 / 249,000 |
| Oil-field chemicals (Class 8 corrosives) | 36 | 53,750 / 91,250 / 150,500 | 111,000 / 197,500 / 295,000 |
| Medical isotopes in shielded containers | 106 | 4,000 / 4,500 / 5,500 | 4,000 / 4,500 / 5,500 |
| Thoroughbred racehorses in jet stalls, with grooms | 87 | 25,500 / 31,500 / 38,000 | 25,500 / 31,500 / 38,000 |

The e-commerce and flower samples lost payload weight after switching to a volume target. Dense automotive parts
and chemicals gained weight until the structural cap intervened. The two fixed-consignment samples retained their
payload distributions. The harness reports all sampled commodities with `--by-commodity`.

## Verification and follow-on work

The 22 relevant regression files passed, including live scenario generation, dispatch, volumes, offload, transfers,
recovery, finance and the eight new targeted tests. The full non-UI run covered 127 files. All passed across the
initial sandboxed run and the local-socket retries.

- Densities and fleet volumes are typical estimates. A packing check by ULD, contour and deck could refine
  manifests and assess the remaining space for mixed or transfer cargo.
- The calibration preserves aggregate profitability in this sample. A staged review of narrowbody, thin long-haul
  and specialized consignments could identify where lane rates or a separate capacity-reservation charge make sense.
- Shipment-level dimensions price own cargo individually. A single lane rate applies to the whole booking, and a
  partial delivery prorates the manifested mix when delivered AWBs are unknown.
- Recovery and other transfer freight keep their existing warehouse treatment. A future through-rate allocation
  could explicitly recognize the portions earned on connecting flights and the cost of offloaded prepaid freight.
