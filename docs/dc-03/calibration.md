# Unified cargo calibration

The defaults use existing PAC network, schedule, fleet, warehouse and DC-02 market data. Airport weights describe relative commercial significance. Published airport freight totals provide source context for those weights. The absolute rates are simulation parameters.

## Initial operating settings

| Staff control | Initial value | Interpretation |
|---|---:|---|
| Unified Persistent Cargo | Off | Enable on isolated staging for owner acceptance. |
| Hub demand setting | 6 | Standard hub demand. The unified rate is multiplied by the setting divided by six. |
| Other station demand setting | 2 | Standard other-station demand. The unified rate is multiplied by the setting divided by two. |
| Regional participation | Existing PAC profile | Keep Staff's configured values. The neutral test profile is 100% in all seven regions. Zero excludes the region as a commercial endpoint. |
| Onward cargo rollover | On | Verify after activation. Applies equally to orders issued in either mode. |

Use 6 and 2 as the initial settings on an uncalibrated staging site. A zero setting pauses new native tenders in that station group. In legacy mode the same controls retain their previous shipment-count interpretation. Follow the [operations runbook](operations.md) for activation and rollback.

## Model assumptions

- An initial market rate of 6,000 lb/day per unit of directional DC-02 score combines commercial significance, trade, participation and season before applying service and warehouse conditions. A charter catalogue association carries its own commodity profile and shares the endpoint pair's tender budget with pooled service.
- The model inspects the live schedule for a direct flight, one connection through a hub, or one road feeder. An air connection has a 0.30 demand factor and a road feeder a 0.18 factor. The maximum path is 1.45 times the direct distance. Road tenders use short continental US corridors within PAC's existing radius. Each origin considers up to 24 competitive air-connection markets per visit.
- Anchorage keeps the DC-02 weight for Alaska distribution. Its non-Alaska local endpoints use a 0.35 factor. An AWB passing through Anchorage carries the original endpoints through allocation and settlement.
- Completed scheduled movements in the last 14 days, including empty sectors, establish service availability. The default service factor is 0.30 and increases as repeated service becomes observable. The existing cargo outcome score adjusts the factor. Withdrawal and delivery outcomes continue to affect the shipper account.
- Existing fleet limits and packing rules determine tender size and whether individual AWBs can fit both legs. Demand declines with occupancy and the worker stops native admission before 85% of warehouse capacity. The shared worker rotates through at most 32 origins per 30-minute tick and draws up to three whole tenders per visit.

## Reproduce the seven-day measurements

The verification command uses an empty, disposable PAC database. Start it from the checkout with PAC's Python dependencies. The default measurement window is November 10–16 UTC, which covers the holiday parcel peak and the Peruvian produce season in the existing reference.

```sh
python tools/cargo_calibrate.py normal --seed 231 --json /private/new/normal-231.json
python tools/cargo_calibrate.py normal --seed 946 --json /private/new/normal-946.json
python tools/cargo_calibrate.py reduced --seed 231 --json /private/new/reduced-231.json
python tools/cargo_calibrate.py idle --seed 231 --json /private/new/idle-231.json
python tools/cargo_calibrate.py recovery --seed 231 --json /private/new/recovery-231.json
python tools/cargo_calibrate.py recovery --seed 946 --json /private/new/recovery-946.json
python tools/cargo_calibrate.py high --seed 231 --json /private/new/high-231.json
python tools/cargo_calibrate.py excluded --seed 231 --json /private/new/excluded-231.json
python tools/cargo_calibrate.py legacy --seed 231 --json /private/new/legacy-231.json
```

All cases run the actual stock tick every 30 virtual minutes on the eligible PAC catalogue. The fixed bank covers Asia, Anchorage, Cincinnati, transatlantic routes, Miami–Lima, and regional feeder service. The seed selects additional sectors from the real route catalogue. Normal offers 56 sectors per day, reduced 22, idle zero, recovery zero for four days then 92 per day, and high 112 per day. The simulator also offers one staged DHL-associated service on the existing Cincinnati–Charlotte lane on busier days. Each case holds a fixed route graph over the week. The service plans are experimental capacity assumptions.

The simulator uses PAC's allocation, manifest, reservation, arrival and DC-FIN-01 settlement code. Flights still en route at the cutoff remain committed. This experiment uses synthetic traffic and completed human-style records. The separate operational acceptance tests exercise the actual human and Otto endpoints. The legacy comparison measures persistent stock under the same transportation assumptions and excludes per-booking cargo.

The JSON includes weekly and daily receipts, pounds and cube, per-origin daily averages, representative OD scores and commodities, lane availability and actual load factors, local and transfer stock, expiry, and modeled forfeited quotes. See the [PR measurement tables and merge recommendation](https://github.com/joemcf09/pac-acars/pull/231). Review an authorized historical backup and PAC's actual departure pattern at owner staging acceptance before extrapolating these rates to production.
