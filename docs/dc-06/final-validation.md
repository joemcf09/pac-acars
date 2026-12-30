# DC-06 final validation

## Frozen comparison

| Item | Validation input |
| --- | --- |
| Upstream A | `35b7c43132968253a05f2667192aef1ad59b3480` |
| Candidate B | `a9e9be2eb1d9a422b98acc610c114884320401a1` |
| Validation fixture | `dc06-final-v1` |
| Measured network window | 10 November 2026 UTC through 7 February 2027 UTC, 14 warm-up days and 90 measured days |
| Replications | Seeds 231, 947 and 1619, paired in the Basic and mixed rosters |
| Demand | Shared upstream balanced background policy, existing directional model and strategic export configuration |
| Dispatch | Unified Persistent Cargo and ULD volume loading on, B uses the existing 45% spot target, both arms use existing routing |
| Economics | The existing DC-04 commodity and tariff controls are enabled in both arms, with common $3.25/gal network fixture fuel and tracked fleet cost profiles |
| Starting stock | Fresh isolated database and empty commercial inventory, followed by matched warm-up and the runner's fixed weekly synthetic Bridge intake |
| Aircraft | Tracked aircraft types on matched tail duties, deterministic initial maintenance counters, expanded enforcement and native facilities |

GitHub `main` was checked against the A commit before launching. The application code comes from separate pinned worktrees. The same offline instrumentation records both arms. No owner-authorized operating snapshot was available, so the catalogue and synthetic schedules define the workload. FAF and T-100 remain offline. [Corrective screening](corrective-ablation.md)

The two network rosters publish the tracked catalogue and fly the existing paired, regional, domestic trunk and international duties. The Basic roster publishes flexible services, including infrequently flown sectors. The mixed roster also publishes dated departures. A seeded whole-duty pilot attendance sample removes a share of closed human outbound and backhaul duties symmetrically. The tail choices, clocks and remaining complete duty intentions are matched within each pair. Stocking retains PAC's actual clock-based demand streams. The seed changes the pilot attendance, operating assignments and initial maintenance histories. The replay drives application packing, reservation, movement, settlement and maintenance services directly. Separate acceptance fixtures exercise the HTTP pilot and Otto paths.

Expanded maintenance stays enabled. The replay applies the existing dispatch checks before accepting a sector, forecasts remaining access to eligible facilities, and uses native initiation, reservation, induction and release transitions for local visits. Calendar and flight-hour limits, facility capacities and visit durations come from the tracked default program. A tail without a valid local recovery path is recorded with its actual availability and dispatch reason. The fixed network roster preserves tail continuity on the planned duty and does not model an independent staff ferry scheduler. The daily Pacific fixture separately exercises reserve-tail selection and native Otto hold recovery. These fixtures model no random accident or damage process.

## Measurement definitions

Commercial completions are economic arrival records in the period. Planned offers use the scheduled departure window and are reported separately because an operation can cross a period boundary. Empty commercial flights have zero net commercial weight. Equipment tare is part of the gross payload equation. Dated and Basic sectors are classified against their actual timetable occurrences. Inventory age, on-hand freight and warehouse pressure are daily snapshots. Final freight weight and shipments count their first final event once. Warehouse transfer arrivals exclude retained same-aircraft technical custody. Beyond-deadline inventory awaiting onward lift is reported as stranded at the cutoff.

Recorded operating contribution is the finance report for the same UTC ledger window. Sector costs and fully allocated flight economics retain their own reconciliation basis. The fleet sensitivity shows modeled calendar ownership and dry-lease costs with embedded flight ownership removed. It also retains a separate road delivery cost estimate for existing road commitments. Each full period and each 30-day period gets its own treasury audit. The preceding 90-day combined-candidate and shorter corrective screening remain preserved as separate evidence.

## Reproduce

Create detached worktrees at the two recorded commits. Use a separate output prefix and the repository's application dependency environment. The same runner selects A or B and either the Basic roster `catalogue-basic` or the mixed roster `catalogue`.

```sh
python tools/replay_dc06_validation.py --arm B --checkout /path/to/candidate \
  --roster catalogue-basic --seed 231 --scratch /path/to/scratch \
  --output /path/to/scratch/catalogue-basic-B-231.json.gz
python tools/summarize_dc06_validation.py /path/to/scratch/catalogue-*.json.gz
```

Keep each isolated SQLite snapshot beside its replay archive when reproducing the audit. The published archive contains synthetic replay and audit records. Raw SQLite snapshots contain test sessions and are kept outside Git. Run `tools/replay_dc06_pacific.py` with the relevant arm and pinned checkout, with `--reserve` to add one modeled reserve tail in that scenario. The 90 measured daily duties are attributed by their scheduled launch and followed beyond the measured ledger cutoff for complete rotation settlement. The recorded ledger audit stays at the measured cutoff.
