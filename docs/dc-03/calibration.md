# Unified cargo calibration

The defaults use existing PAC network, schedule, fleet, warehouse and DC-02 market data. Airport weights describe relative commercial significance. Published airport freight totals provide source context for those weights. The absolute rates are simulation parameters.

## Initial operating settings

| Staff control | Initial value | Interpretation |
|---|---:|---|
| Unified Persistent Cargo | Off | Enable on isolated staging for owner acceptance. |
| Hub adjustment | 100% | The initial default corresponds to the old hub setting of 6. |
| Other-station adjustment | 100% | The initial default corresponds to the old other-station setting of 2. |
| Regional participation | Existing PAC profile | Keep Staff's configured values. The neutral test profile is 100% in all seven regions. Zero excludes the region as a commercial endpoint. |
| Onward cargo rollover | On | Verify after activation. Applies equally to orders issued in either mode. |

Use Balanced in an uncalibrated staging site. It keeps the 2.60 profiled tender multiplier with global, hub, and other-station adjustments at 100%. Legacy absolute counts remain independent. A zero multiplier pauses applicable new native tenders. Follow the [operations runbook](operations.md) for activation and rollback.

## How the runtime budgets cargo

- Thin and unproven markets retain a baseline of 1,200 lb/day per unit of directional DC-02 score. Established markets add a weekly tender budget using the existing catalogue payload profile and observed commercial service frequency. The endpoint weights, trade direction, PAC regional participation and season shape that budget. Flexible services without a catalogue payload use a conservative share of the smallest eligible aircraft as a reference for market size.
- Use the strongest service evidence across the previous 14 days of accepted scheduled human and completed commercial Otto flights and the next 14 days of published Advanced SOC departures. The model gives published frequency 55% confidence, decays observed frequency after two days without a completed sector and counts the strongest signal once. A flight with an empty load still provides service evidence. Cancelled departures, protected contract sectors and duplicate departures at the same time do not inflate published frequency. The commercial reputation score separately adjusts the expected tenders.
- A supported direct service takes precedence. A supported one-stop itinerary can serve an OD market with an infrequently operated direct option. The weaker sector determines the connecting service frequency. Air connections use 25% of the thin-market baseline and 60% of the established profile component. Short domestic mainland-US road feeders use 12%. One market produces one budget across routing alternatives and pooled or customer-owned service. Anchorage retains its Alaska distribution role, with a 0.35 adjustment on local markets beyond Alaska.
- Whole consignments must fit compatible equipment on each planned air leg. The generator applies the existing shipper profiles, promise windows and commercial consequences. Tenders taper when the next sector already has its commercial profile weight queued, counting locally originating and transfer AWBs together. Station-wide rates also taper as sheds fill and the admission guard retains the 85% limit. The worker visits up to 32 origins per 30-minute tick and draws up to 12 tenders per visit.

## Reproduce the warmed timetable comparison

The [calibration tool](../../tools/cargo_calibrate.py) uses a disposable PAC database. It publishes a synthetic weekly timetable on real PAC catalogue routes and validates its equipment using the same eligibility rules as production. The fixed departures include North American feeders, Alaska, transpacific and transatlantic trunks, Latin America, European and Asian regional work, and a staged DHL service on Cincinnati–Charlotte. Alaska's 737-200 uses flexible Basic services and establishes frequency from completed flights. An occasional Hong Kong–Seoul rotation and 80 other flexible catalogue services test the effect of weak or absent service. The seed selects those flexible alternatives.

The program warms the warehouse for 14 days before the seven-day measurement window. The default window is November 10–16, 2026 UTC. Every departure in the recurring fixture runs at its declared time regardless of advance cargo availability. Each scenario uses the same dates, route and equipment assumptions. Each tick uses runtime stocking, actual aircraft payload constraints, whole-AWB automatic selection, reservation, movement and DC-FIN-01 settlement. The simulator files synthetic accepted human PIREPs and completes every fifth declared flight through Otto. Assignment follows the timetable and stays fixed across matched scenarios. It uses PAC planning fuel burn and departure pricing, actual DC-FIN-01 recognition, the existing pay routine and the same aggregate calculations as Staff Finance. Isolated integration tests also exercise the public ACARS, PIREP and Otto endpoints.

```sh
python tools/cargo_calibrate.py --preset conservative --seed 231 --json /private/output/conservative-231.json
python tools/cargo_calibrate.py --preset balanced --seed 231 --json /private/output/balanced-231.json
python tools/cargo_calibrate.py --preset aggressive --seed 231 --json /private/output/aggressive-231.json
python tools/cargo_calibrate.py --global-pct 150 --seed 231 --json /private/output/150-231.json
python tools/cargo_calibrate.py --settings /private/input/airport-test.json --seed 231 --json /private/output/airport-231.json
```

Repeat with seed 946. For the airport sensitivity use this synthetic input:

```json
{
  "overrides": {
    "PANC": {"origin_pct": 60, "dest_pct": 50, "admission_pct": 78},
    "VHHH": {"origin_pct": 115},
    "KCVG": {"dest_pct": 110}
  }
}
```

The output reports unused lift, empty departures, lane and aircraft load factors, local and transfer backlog, expiry, delivery, pounds and cube, and the status of AWBs received during the measured week. The weekly delivery and expiry events also include older shipments reaching an outcome in that week. In-flight and waiting AWBs can still settle after the reporting cutoff.

Use the [PR measurement tables](https://github.com/joemcf09/pac-acars/pull/231) for the rates and assumptions. Historical PAC traffic was unavailable for this experiment. Review an authorized operating snapshot and compare its regular departures, warehouse turnover and shipment promises before production activation.

## Financial interpretation

Flight contribution is retained scheduled revenue less the existing flight operating cost, including modeled fuel, crew, handling, maintenance, ownership and airport/navigation charges. Pilot flight pay and bonuses are reported separately. Staff Finance applies its existing corporate payroll accounting, which includes profit share in the synthetic operating reconciliation. Adding all pilot pay on top of the modeled crew line would double count part of labor expense. Each connecting leg recognizes only its own DC-FIN-01 coverage. The simulator checks recognized cents against the operations ledger and the original AWB ceiling.

The utilization denominator includes all declared departures in the measurement window. Staff Finance closes on observed arrivals and accepted filings. Those financial records can include an arrival from warm-up and exclude freight still en route at the cutoff. Model break-even estimates use average retained revenue per pound and handling cost for the observed shipment mix on a lane. A change in commodity mix, delivery outcome, aircraft or service quality changes the yield. Non-flight expenses, investing, traffic history and approved production participation were unavailable. Synthetic financial outcomes cannot establish company-wide or production profitability.

## Initial preset selection

The first matched seed at 246 scheduled departures produced the following synthetic results. Each preset retains the same 2.60 established multiplier, region percentages, airport overrides and 85% admission maximum. Only global demand varies across the presets.

| Preset | Global demand | Payload utilization | Modeled operating margin | Expirations |
|---|---:|---:|---:|---:|
| Conservative | 75% | 48.7% | 19.5% | 146 |
| Balanced | 100% | 48.5% | 22.4% | 165 |
| Aggressive | 125% | 49.9% | 24.9% | 183 |

Balanced is the recommended starting profile. It recognized more freight revenue than Conservative with more expirations. Aggressive moved more freight and generated more operating contribution in this week, with more tendered freight, local backlog and withdrawals. Apply it where Staff can watch turnover and review weak flight economics. The full comparisons, including the second seed, 150% stress test and staged airport overrides, are recorded in [PR #231](https://github.com/joemcf09/pac-acars/pull/231).

On one isolated test with 1,078 catalogue routes, 12,000 synthetic AWBs, 9,600 movements and 1,500 retained PIREPs, median response times across five requests were 77 ms for settings, 393 ms for the seven-day report, 693 ms for the thirty-day report and 961 ms for a requested OD preview. Other tests and replay processes were running. These are local test measurements.
