# Cargo density and charter reservation validation

Baseline `1264087`. The existing volumetric loading switch gates both changes.

## Cargo generation

Live missions eligible for volume-driven generation draw the scenario's target share of **usable** cargo volume and independently draw the density of each documented pack. Usable volume is 90% of **rated** volume. That aircraft-level allowance is applied once, outside the carton or loaded-pallet envelope. The planned weight is the target cube times the estimated mixture density, subject to the existing structural and scenario consignment caps. Fixed-size and specialist missions keep their authored generation rules. Booking still applies the existing fit checks.

The mission saves the mixture density and the goods, packaging and density of each pack in `cargo_density`. New preliminary load sheets, releases, and freight calculations use the same cube. Rounded AWB dimensions are illustrative. Pack profiles attach to newly planned, switched-on commercial freight on aircraft with volume data. For fixed and scheduled offers a representative pack midpoint keeps previews stable. Existing booking and PIREP records require no migration.

| Pack | Density in kg/m³ | Basis |
| --- | ---: | --- |
| Bottled water in PET shipping cases | 565–587 | Gross weight and external dimensions. [NHS Supply Chain](https://media.supplychain.nhs.uk/media/documents/AAR383/Marketing/49921_AAR383.pdf#page=3) · [Deeside](https://www.deesidewater.co.uk/trade-and-export/bottled-water-range/) |
| Explicit loaded PET water pallets | 477–482 | Gross pallet and external envelope. [Deeside](https://www.deesidewater.co.uk/trade-and-export/bottled-water-range/) |
| Identified boxed roses or carnations | 150–167 | Gross weight and two documented export carton formats. [Eagle-Link](https://eagle-linkflowers.com/customer-service/292-our-packaging/) |
| Chilled seafood in boxes | 300–340 | Simulation range around the approximately 326 kg/m³ salmon carton example. [Australian seafood air-transport guidance, FAO archive](https://www.fao.org/flw-in-fish-value-chains/resources/resources/australian-seafood-air-transport-regulations-2015/australian-seafood-air-transport-regulations-2015-pdf/en/#page=45) |

Aliases reuse PAC’s existing pack classes for frozen plasma, fire pumps and hoses, production equipment for semiconductors, and machinery spares. Rack systems and banknotes use their specific classifications when the cargo description identifies those forms. Other known pack densities get a ±10% simulation range. Genuinely unidentified cargo still uses the generic 167 kg/m³ prior. Mixed expedition kits, live tanks and other poorly specified equipment need measured pack data before further corrections.

## Commercial terms

Consolidated freight keeps the Phase 1 chargeable-weight tariff. A dedicated charter requires an explicit `charter.dedicated_aircraft: true` from the charter form or equivalent API request. For such a booking the price is the greater of the freight charge and the aircraft reservation minimum. Fixed-consignment and special-handling flags alone grant no minimum.

Staff can set `charter_reservation_factor` in site economics as a percentage. It defaults to 95% of the selected aircraft class’s modeled trip cost before cargo handling. A factor of zero disables the minimum. Booking JSON freezes the tariff, reservation amount and factor. Settlement uses the saved terms and existing delivery adjustments. A transfer-only, prepaid recovery or zero-delivery movement does not earn a second charter charge. Crew contracts, ACMI, ferries and switch-off commercial pricing use their existing paths.

## Matched live missions

The comparison replays 10,000 matched rows from the Phase 1 archive. It asserts the same scenario, route, lead aircraft, cargo and two scenario load draws, then reuses the same manifest seed. The sample contains 6,089 volume-driven missions and 3,911 excluded fixed consignments. It includes no explicitly booked dedicated charters. Currency rows are means per flight in USD.

| Metric | All 10,000 | Eligible 6,089 | Excluded 3,911 |
| --- | ---: | ---: | ---: |
| Weight load | 55.74% → 56.76% | 69.20% → 70.88% | 34.78% → 34.78% |
| Rated volume load | 40.58% → 38.58% | 47.98% → 45.85% | 29.07% → 27.26% |
| Usable volume load | 45.09% → 42.87% | 53.31% → 50.95% | 32.30% → 30.29% |
| Revenue | $163,417 → $161,311 | $167,682 → $167,660 | $156,778 → $151,425 |
| Operating cost | $131,830 → $131,940 | $116,371 → $116,550 | $155,899 → $155,899 |
| Operating profit | $31,587 → $29,371 | $51,312 → $51,110 | $879 → −$4,474 |
| Aggregate profit margin | 19.33% → 18.21% | 30.60% → 30.48% | 0.56% → −2.95% |
| Profitable flights | 58.32% → 57.51% | 68.62% → 67.93% | 42.29% → 41.29% |

Eligible physical payload rose in 1,313 pairs and fell in 789. The baseline had 15 manifests above rated volume. The refined replay had zero. Twenty-seven fixed consignments exceeded the modeled usable envelope while staying within rated capacity. Fixed consignments can still have small booking payload changes when pack-specific volume enters the existing fit check. The replay includes both structural and consignment caps and uses current tariff calibration. Actual operations, customer demand and dedicated charter uptake remain outside the sample.

Across all flights, median weight load rose from 59.54% to 61.47% and median rated volume load fell from 43.32% to 41.07%. The share of manifests closer to their rated volume limit than their weight limit fell from 12.89% to 6.31%. Using the usable envelope, that share fell from 37.84% to 32.87%. Among eligible flights, the mean target was 64.45% of usable volume. The generation limit counts changed from 3,095 to 2,962 for volume targets, from 1,840 to 1,976 for structural weight, and from 1,154 to 1,151 for scenario consignments.

The optional price sensitivity treats the same 1,558 provisional Phase 2 candidates as confirmed dedicated reservations for the calculation. The minimum binds on 852. Average candidate profit moves from −$1,065 to $37,868 at the same $165,890 average cost. The 675 profitable candidates and 883 losses remain the same. This sensitivity measures the contract rule for a fixed set of shipments. Production requires explicit booking confirmation.

## Aircraft payload distributions

The validation generates 200 matched draws on each of five aircraft for six cargo classes, using a common 45–95% usable-volume range. The output includes the mean, SD, P10, median and P90 for payload, pack density, and weight, rated-volume and usable-volume loading. These e-commerce examples show the middle 80% of draws.

| Aircraft | Payload, lb | Weight load | Rated volume load | Usable volume load |
| --- | ---: | ---: | ---: | ---: |
| 737-800BCF | 25,500–44,000 | 58–100% | 45–77% | 50–85% |
| 757-200F | 32,500–59,050 | 37–67% | 45–81% | 50–90% |
| 767-300F | 61,500–111,050 | 53–96% | 45–80% | 51–89% |
| 777F | 90,000–163,050 | 40–73% | 45–81% | 51–90% |
| 747-400F | 101,950–184,050 | 41–74% | 46–81% | 51–90% |

Roses and mail also exhibit spread in weight and cube. Water reaches the structural limit throughout this test range. Its cube still varies with pack density. This is an expected result for dense packs under the same volume draws.

## Reproduction

```sh
python tools/compare_cargo_refinement.py \
  --phase1 /path/to/mission_rows.csv.gz \
  --phase2-classification /path/to/commercial_scenario_classification.csv \
  --profiles 200 --output /path/to/results
python tools/run_tests.py
```

Both source files are existing Phase 1 and Phase 2 outputs. The optional classification adds a separate 95% price sensitivity for the audit’s provisional charter candidates. It leaves the sampled dispatches and production booking classification intact.

Both ACARS browser tests passed in the full suite. The non-browser rerun passed all 128 files. `test_cargo_folder` had two failed transfer assertions in the first full run and passed on its own on both the feature branch and the baseline, then passed in the non-browser rerun. The Phase 3 tests cover pack resolution, deterministic and independent draws, released AWB consistency, the explicit charter option, locked terms, service adjustments and prepaid recovery.
