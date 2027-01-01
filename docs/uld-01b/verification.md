# ULD-01B verification and owner decisions

Draft PR #264 incorporates upstream main through DC-07B, including the owner-controlled warehouse capacity and shared sticky dispatch summary, the SimBrief and ACARS physical weight fixes, and the existing queued planning and scoped revalidation paths.

## Packing and custody

- The controlled B744F envelope case puts nine small groups ahead of 30 main-deck-only groups. Main-deck-first rejects the full selection. The bounded position retry accepts 39 of 39 whole AWBs and occupies 30 main and nine lower positions. Total cargo is 135,000 lb and 501.3 m³. The test checks physical margins, exact pieces, and deterministic allocation. This controlled case is separate from the owner-reported PAC7005 loadsheet.
- The fleet check uses all 13 PAC types on controlled domestic, transpacific, European and South American fixtures. It includes high density, low density, an individual heavy piece, a common unloading point, and temperature-controlled freight. The existing ULD-01A suite provides both limiting-resource cases for each aircraft.
- The commercial transfer test uses the normal persistent cargo arrival transaction and the Human and Otto cargo selectors. A three-AWB unit keeps its identity and tare at both PANC and KCVG before delivery at EDDP. A missing AWB, different unloading point, or unsupported receiver requires ordinary rebuild. Delivered shipments end with exactly one arrival movement per sector per AWB.
- Technical-stop continuation, SimBrief and ACARS gross weight, signed release revision, proprietary-aircraft limits, and Treasury recognition remain covered by the existing rotation, ULD lifecycle, and weight suites.
- The historical classification and exact PAC7005 owner gate is documented alongside the diagnostic snapshot review. [PAC7005 capture evidence](capture-evidence.md)

## Matched measurements

The comparison used current main `e069860` and the reconciled implementation `33ad29b` in the same Cloud workspace. The initial profile found repeated provisional builds and open-position scans in allocation. The candidate prepares source weights, cube and handling once per build and reuses that evidence in the bounded alternatives. The measurements use controlled inventory and normal Flask and queue entry points with no production data. The full run uses 12 automatic and 36 incremental samples per inventory size.

| Warehouse candidates | Incremental p50 / p95 / p99 before → after, ms | Automatic p50 / p95 / p99 before → after, ms | Accepted AWBs | Net / tare / gross, lb | Positions | Cube used |
| ---: | --- | --- | ---: | --- | ---: | ---: |
| 25 | 39.7 / 41.5 / 107.2 → 40.8 / 86.1 / 120.9 | 158.4 / 209.9 / 209.9 → 150.0 / 162.6 / 162.6 | 26 | 61,771 / 2,915 / 64,686 | 11 | 90.84 m³ |
| 100 | 44.1 / 56.3 / 104.4 → 43.7 / 88.0 / 91.5 | 1,281 / 1,373 / 1,373 → 1,146 / 1,218 / 1,218 | 84 | 178,554 / 9,805 / 188,359 | 37 | 249.68 m³ |
| 250 | 50.1 / 114.0 / 162.8 → 51.3 / 90.7 / 105.1 | 2,024 / 2,087 / 2,087 → 1,841 / 1,900 / 1,900 | 117 | 181,615 / 9,805 / 191,420 | 37 | 251.40 m³ |
| 640 | 65.8 / 123.2 / 123.8 → 71.5 / 126.8 / 144.9 | 3,265 / 3,626 / 3,626 → 3,085 / 3,242 / 3,242 | 151 | 179,108 / 9,805 / 188,913 | 37 | 250.07 m³ |
| 1,000 | 82.7 / 146.4 / 152.3 → 92.0 / 175.6 / 185.7 | 3,383 / 3,651 / 3,651 → 3,184 / 3,286 / 3,286 | 152 | 179,758 / 9,805 / 189,563 | 37 | 250.64 m³ |

The fixture also contains one frame's native stock AWB, accounting for the 26 available at the smallest size. These single-destination loads were 100% destination-homogeneous. Airframe limits and accepted net weight were the same across each pair. The 1,000-candidate case used 42.7% of the aircraft's usable volume. The three-sector test separately verifies intact and rebuild counts.

| Concurrent operation | Full run p95 before → after, ms | Mixed-only repeat p95 before → after, ms |
| --- | ---: | ---: |
| Human preview | 409.8 → 452.2 | 285.2 → 231.8 |
| ACARS live update | 61.7 → 41.3 | 31.6 → 33.5 |
| ACARS checkpoint write | 133.5 → 112.0 | 91.3 → 97.4 |
| Live-position read | 47.4 → 43.4 | 31.5 → 35.3 |
| Otto planning | 156.1 → 299.1 | 313.4 → 212.3 |
| Otto queued release | 165.8 → 137.4 | 144.0 → 97.4 |

The mixed workload ran Human previews and bookings, Otto planning and queued commits, ACARS live and checkpoint requests, and two consecutive normal stocking windows. Both arms visited 32 stations per window and created two then one AWB. Neither arm recorded a busy or locked SQLite response. The full run recorded 1,981 → 1,940 SELECT/WITH statements, maximum writer hold 262.8 → 335.7 ms, maximum writer acquisition 198.2 → 103.9 ms, peak RSS 215.2 → 220.3 MiB, and process CPU 101.8% → 101.8% of one core. SQLite timings and all request distributions are emitted by `tools/benchmark_uld01b.py`.

The mixed-only repeat used 24 rounds in the reverse order, after the small final transport and response changes. Human preview and the two ACARS write paths met the 10% p95 target in that repeat. The first mixed Human result was 10.4% slower, the repeat live-position read was 12.2% slower, and quiet manual tail latency regressed on several populations despite similar medians on smaller inventories. The threshold is therefore open for owner acceptance. A bounded follow-up is to isolate large-station transfer-option projection and JSON serialization from the packing timing, then rerun repeated matched comparisons with database tracing and the same normalized inventory.

Run the comparison with `python tools/benchmark_uld01b.py --checkout <revision-worktree> --output <new-json-file>`. Pass `--mixed-only --repeats 24` for the focused repeat. [Full baseline](evidence/full-before.json) · [Full candidate](evidence/full-after.json) · [Mixed baseline](evidence/mixed-before.json) · [Mixed candidate](evidence/mixed-after.json)

### Final application revision

On application revision `4ae3271`, a 72-sample quiet repeat of incremental previews at 1,000 AWBs measured p50 / p95 / p99 of 79.2 / 120.5 / 137.9 ms upstream and 90.5 / 130.0 / 151.1 ms on the draft. In eight separately profiled previews, source handling eligibility for all displayed transfer options accounted for the added work. The time spent building the provisional ULD load decreased slightly. [Manual baseline profile](evidence/manual-profile-before.json) · [Manual candidate profile](evidence/manual-profile-after.json)

The final two-window repeat measured Human preview p95 at 239.7 → 205.4 ms, ACARS live update at 27.9 → 31.7 ms, checkpoint at 95.0 → 89.2 ms, and live-position read at 34.5 → 32.7 ms. The ACARS live update issued 576 SELECTs in each arm and logged no database-busy response. Its slowest individual read grew while query counts held steady. A paced staging run should correlate those outliers with stock and release activity before accepting the remaining tail-latency difference. [Final mixed baseline](evidence/final-mixed-before.json) · [Final mixed candidate](evidence/final-mixed-after.json)

The local full backend run passed all 281 test files. The server archive compiled and imported successfully, and the disposable versioned deployment harness passed all 19 rollout and rollback checks. The host and its shared data were outside those dry runs.

## Browser evidence

| Workflow | Current main | PR #264 |
| --- | --- | --- |
| Human warehouse selection | [Before](screenshots/human-selection-before.png) | [After](screenshots/human-selection-after.png) |
| Otto sticky load summary and ULD inspector | [Before](screenshots/otto-load-before.png) | [After](screenshots/otto-load-after.png) |

## Owner rollout and rollback

1. Check the PR's backend, Chromium, Linux and Windows jobs before considering a merge.
2. On an approved staging copy, use the existing versioned deployment procedure. Export Cargo Integrity v2 and repeat PAC7005 using the original seven AWBs if available. Compare accepted freight, deck assignment, net freight, tare, and payload in both dispatch workflows.
3. Before approving a production deployment, verify the Human loadsheet and Otto release against the same cargo and aircraft, including custody after cancellation and expiry. Exercise one commercial transfer, one warehouse rebuild and one technical stop. Verify recognized freight revenue and the SimBrief and ACARS gross payload.
4. If a staging acceptance check fails, use the existing versioned rollback to select the previous working release. Keep shared SQLite files and committed manifests. This change adds fields to existing arrival movement JSON and requires no table migration. The older release can continue packing the original AWBs using its existing source records.

[Versioned release and rollback procedure](../../deploy/DEPLOY.md#versioned-releases-and-rollback)

## Owner decision matrix

| Decision | Review evidence | Gate |
| --- | --- | --- |
| Technical merge | Required checks on the draft and the local server artifact and rollback verification | Owner merge approval |
| Packing correctness | All-fleet controlled cases, the PAC7005 projected replay, and matched regression results | Exact operational replay awaits a restricted staging capture |
| Compatibility | Conservative PAC handling matrix and public source references | No new DG approval. Review updated warehouse classifications when evidence is available |
| Financial and custody integrity | Whole-AWB reconciliation, commercial and technical stops, and existing Treasury checks | Staging spot-check of a live-shaped release and settlement |
| Performance | Matched candidate populations and two consecutive stocking windows with zero busy responses | The target was mixed across repeats. Review manual preview and live-position tails before operational acceptance |
| Deployment | Existing staging and rollback workflows | Owner approval. Historical inventory correction needs its own documented dry run and approval |

## Proposed PAC Roadmap entry

ULD-01B remains in draft #264. Record the bounded packing and intact native ULD handover checks, the compatibility policy, and the exact PAC7005 classification and release acceptance still requiring owner staging. Projects access was denied for the private PAC Roadmap.
