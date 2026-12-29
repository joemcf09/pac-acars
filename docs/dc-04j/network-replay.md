# DC-04J integrated 90-day replay

The network comparison uses the checked-in representative PAC schedules and fleet at upstream `31e0eb0`. The replay publishes two existing daily 747-8F duties via the PANC technical stop. The commercial destinations are KCVG and KLAX. Each duty returns via PANC, with costs included for the complete cycle. The fixture uses four synthetic 747-8Fs and adds B748F eligibility for PAC7009 and PAC1470 only in the isolated schedule. Those staged qualifications are part of the fixture and do not authorize changes to PAC's live timetable or fleet.

Each seed starts from empty inventory, uses the same planned roster, 150,000 lb/day VHHH North America target, checked-in calibrated tariffs, commercial distribution and dispatch defaults, $3.25/US gal synthetic fuel benchmark, and modeled financial terms. The worker may clear due A-checks at the staged home base after each catalogued downtime. The two-day runout completes settlements and still runs the background network. The 90-day VHHH cohort uses AWB creation dates, while background flight totals include that runout. A Basic-only pair tests the absence of dated schedule evidence. The broad background roster includes Human and Otto narrowbody and widebody operations and local synthetic bridge intake. It does not represent the owner’s live timetable or live external partner obligations.

Warehouse stock, service history and commercial deliveries can respond to dispatch across the coupled cases. The [fixed MD-11F comparison](md11-fixed-manifest.json) holds the AWB quantities constant and isolates the immediate effects of calibration and consolidation. No part of the replay treats a warehouse opportunity or an AWB offered twice as a final delivery. Freight weight flown on two sectors appears in both sector payload totals. It contributes only once to the final-delivery cohort, while recognized revenue follows the existing AWB coverage rules.

The figures report recorded operating contribution separately from fully allocated aircraft contribution and actual lease cash. Estimates of break-even payload use observed recognized revenue and handling per pound on comparable completed sectors. They extrapolate the observed mix and do not guarantee that additional eligible freight exists at that yield.

## Reproduce

Use a fresh scratch output file for each run.

```bash
python tools/otto_corridor_replay.py --scenario D --seed 231 --days 90 \
  --return-to-service --full-network --priority upstream --packing baseline \
  --output /tmp/dc04j-mixed-231-baseline.json
```

Repeat the command with `intra` and `combined` and seed 946. The Basic pair substitutes `--basic-only` for `--full-network`. The same runner also accepts `calibrated` and `consolidated` for studies holding one of those factors fixed. `python tools/summarize_uld_replay.py` accepts the resulting JSON files and verifies the treasury and dedicated AWB ledger totals.

## Baseline and maintenance evidence

The 90-day legacy baselines completed 2,940 background sectors and 126 dedicated VHHH departures per seed. Ninety Cincinnati duties and 34 Los Angeles duties completed the full cycle. Two Los Angeles duties reached PANC and were held on continuation when their assigned aircraft could not release the next leg. The other 54 intended Los Angeles duties had no available 747-8F at VHHH. All four recorded A-check returns to service were for the two Cincinnati-route tails at VHHH. The fixture has no equivalent recovery procedure at Anchorage. Compare payload and operating costs on actual flights, and count these holds separately from insufficient cargo demand.

| Seed | 747 net VHHH payload utilization | PANC–VHHH net payload utilization | VHHH NA final deliveries | Complete-cycle recorded contribution | Complete-cycle fully allocated contribution |
|---|---:|---:|---:|---:|---:|
| 231 | 39.40% | 2.10% | 10,041,161 lb | −$7,620,970 | −$24,002,582 |
| 946 | 38.69% | 2.12% | 9,740,178 lb | −$8,313,109 | −$24,694,721 |

The figures for complete cycles exclude the two held duties' already-flown sectors. The raw reports retain their costs and the combined treasury account.

## Packing comparison

The first 30 matched scheduled duty days are complete in both modes and seeds. Each cell is based on 240 completed dedicated sectors, including the returns, with the same roster across the pair. These are a subset of the ongoing 90-day replay.

| Seed | Packing policy | Net freight lifted from VHHH | PANC–VHHH net freight | Dedicated operating contribution | Fully allocated contribution |
|---|---|---:|---:|---:|---:|
| 231 | Legacy | 6,580,121 lb | 344,207 lb | −$6,191,956 | −$14,197,096 |
| 231 | Combined | 7,102,911 lb | 401,594 lb | −$4,126,997 | −$12,132,137 |
| 946 | Legacy | 6,377,263 lb | 384,868 lb | −$6,365,632 | −$14,370,772 |
| 946 | Combined | 7,075,436 lb | 341,226 lb | −$4,055,842 | −$12,060,982 |

Consolidation and calibration increased outbound freight in both early cohorts. The return effect differed by seed. The complete rotations still recorded operating losses despite carrying more outbound freight.
