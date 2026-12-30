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

The daily 747 uses the tracked VHHH–PANC–KCVG–PANC–VHHH programme. Anchorage is a technical stop in both directions. The tracked PANC–KLAX and KLAX–PANC routes (`PAC7009` and `PAC1470`) exclude the B747-8F. The fixture keeps this eligibility, and the KLAX station column records the resulting absence of 747 activity for this duty.

## Measurement definitions

Commercial completions are economic arrival records in the period. Planned offers use the scheduled departure window and are reported separately because an operation can cross a period boundary. Empty commercial flights have zero net commercial weight. The network roster has no deliberate empty commercial requests. The controlled pilot fixture tests the explicit empty option, and the network audit reports positioning separately. Equipment tare is part of the gross payload equation. Dated and Basic sectors are classified against their actual timetable occurrences. Inventory age, on-hand freight and warehouse pressure are daily snapshots. The independent warehouse dwell measure uses completed stays from intake or unloading to the next physical departure. It excludes continued custody through a technical stop and still-open stays. Final freight weight and shipments count their first final event once. Warehouse transfer arrivals exclude retained same-aircraft technical custody. Beyond-deadline inventory awaiting onward lift is reported as stranded at the cutoff.

Recorded operating contribution is the finance report for the same UTC ledger window. Sector costs and fully allocated flight economics retain their own reconciliation basis. The fleet sensitivity shows modeled calendar ownership and dry-lease costs with embedded flight ownership removed. It also retains a separate road delivery cost estimate for existing road commitments. Each full period and each 30-day period gets its own treasury audit. The preceding 90-day combined-candidate and shorter corrective screening remain preserved as separate evidence.

## Controlled operational verification

The pilot fixture used the real loadsheet, booking, ACARS start and completion, PIREP, custody and settlement APIs. It exercised cold KSFO, stocked KLAX, thin KSEA, KMIA with an existing KFLL road commitment, a manual JFK selection, a CLT feeder, an EDDP international flight and a deliberate empty KSFO flight. Freight remained bounded, eligible existing cargo loaded first, and manual and empty choices were honored. A cold KSFO plan loaded 31,898 lb of freight and passed 35,200 lb of gross payload. The stocked KLAX plan loaded 62,400 lb with zero new award. Every chosen AWB moved once, re-filing was rejected, and all eight PIREPs settled on filing under an ordinary pilot account. Filing uses net freight for the commercial calculation. Loaded gross payload includes equipment tare, as checked by the Chromium SimBrief handoff test.

The initial telemetry fixture produced position discontinuities when it changed sampling cadence and joined the runway approach. Six candidate filings exercised the normal position-jump review and provisional settlement path. That evidence is retained. The pilot rerun used a continuous test track and end-of-step timestamps, with the application review gates enabled. All eight cases cleared review on filing with zero flags. This correction applies to the validation fixture.

All eight pilot cases were repeated on exact upstream and on the frozen candidate with the feature off. Selected AWB counts, net and gross payloads, accepted PIREP revenue, direct costs and pilot wallet pay matched in every case. Neither off arm generated any supplemental opportunities.

The Otto restart fixture examined the schedule and automatic option browser with zero AWB awards. It then loaded a genuine KCVG–KSFO plan, and a human preliminary loadsheet read the same four existing AWBs. Repeating the dispatch commitment returned the original operation. The feature was disabled while the flight was committed, before a different route was opened. No new award was created. A fresh worker process then ran departure, arrival and settlement, posted four AWB movements and four commercial effects, and found zero transitions on the final repeated poll.

The KCVG–KSFO regression holds two pilots and an Otto loadsheet on the same request barrier. It checks that the pilots see the same shipment IDs, one award is recorded, and capture creates no booking, reservation or financial effect. A fresh login recovers the abandoned loadsheet from the warehouse. The same test verifies aircraft reselection, booking cancellation and recreation, and migration from the legacy listing to SOC Basic without a second opportunity. The Chromium scenario repeats the same load after a browser refresh and checks the shipment IDs and gross payload.

The supplementary global ring completed all 25 sectors in both arms. Its five-sector duty exercised commercial stops with 120-minute minimum turns. [Machine-readable pilot, Otto and ring evidence](final-controlled-workflows.json.gz)

## Owner staging and rollback checklist

1. Record the reviewed commit, current release, feature audit revision and normal database backup. Confirm that the staging warehouse is isolated and that **Departure-backed cargo generation** is disabled.
2. Run the normal deployment to staging and check its production health gate. Run `systemd-analyze verify` on the actual target host. Confirm that existing freight, booked releases and financial history are readable. Open a Basic loadsheet, a dated flight and an Otto release with generation off.
3. After owner approval for a staged trial, keep the existing 45% target and enable **Departure-backed cargo generation** only in staging. Test a thin Basic flight, a stocked departure and a full rotation with technical custody. Follow each shipment through delivery or its normal storage lifecycle and reconcile the treasury.
4. During the trial, monitor missed and empty departures, on-time final delivery, expiry and stranded freight, warehouse dwell, pilot and Otto planning, background work and ACARS latency. Compare the same staging traffic before and after enabling the feature. Record concrete examples for any deterioration.
5. To stop new capture, disable **Departure-backed cargo generation** in Staff Feature Management. Immediately verify that a new eligible plan creates no award and that already committed flights still settle. Preserve AWBs and commercial history. If application rollback is needed, use the standard release rollback with the shared database intact. Verify health and reconcile custody and the treasury after recovery.

## Release verification

The isolated migration suite passed 34 checks. The synthetic deployment, broken-release recovery and explicit rollback suite passed all 19 checks after the isolated harness began polling the production health gate following a restart. The original fixed two-second harness probe had reported the server down before it finished starting under concurrent replay load. The same test's pilot-data query had succeeded. The correction changes only test readiness polling. The actual release scripts and service units are unchanged. The real-venv staging run reached its health gates and preserved the pilot-data sentinel through deployment and rollback. Its standalone `systemd-analyze verify` check could not create `/run/systemd` as the Cloud user. The static checks covering the actual systemd paths passed.

## Reproduce

Create detached worktrees at the two recorded commits. Use a separate output prefix and the repository's application dependency environment. The same runner selects A or B and either the Basic roster `catalogue-basic` or the mixed roster `catalogue`.

```sh
python tools/replay_dc06_validation.py --arm B --checkout /path/to/candidate \
  --roster catalogue-basic --seed 231 --scratch /path/to/scratch \
  --output /path/to/scratch/catalogue-basic-B-231.json.gz
python tools/summarize_dc06_validation.py /path/to/scratch/catalogue-*.json.gz
```

Keep each isolated SQLite snapshot beside its replay archive when reproducing the audit. The published archive contains synthetic replay and audit records. Raw SQLite snapshots contain test sessions and are kept outside Git. Run `tools/replay_dc06_pacific.py` with the relevant arm and pinned checkout, with `--reserve` to add one modeled reserve tail in that scenario. The 90 measured daily duties are attributed by their scheduled launch and followed beyond the measured ledger cutoff for complete rotation settlement. The recorded ledger audit stays at the measured cutoff.
