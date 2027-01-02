# ULD-01C.2 evidence files

All shipment and operator records here were generated in disposable fixtures. The comparison uses upstream main `6cf2d2394c639dd006d243e9174c71f5c92d91b7`, the initial implementation `7f7d5ff8972d3c26417ec840b2d84380f28df5f9` for early measurements, and the final backend and benchmark harness `429a59ceca39533777a767b3e41f3aab3197f947`. The final presentation adjustment and packaged runtime are at `3a1ce48b63ea3e479aef8184beac9c0af836c05d`.

| Evidence | Contents |
|---|---|
| [Main catalogue](catalogue-main.json.gz) · [candidate catalogue](catalogue-candidate.json.gz) · [distribution CSV](catalogue-distribution.csv) | Every matched tender case, declared handling codes, per-unit codes, evidence category, generated profile, quantities and documentary charges |
| [Route and aircraft JSON](routes-and-aircraft.tar.gz) | Seven seeded routes, two extra VHHH cases, the frozen ULD-01C Taipei control, and all 13 supported aircraft. Includes selected and rejected AWBs, volume, position groups, aircraft limits, manual selection preservation and preliminary/final agreement |
| [Stocking and Treasury JSON](stocking-and-integrity.tar.gz) | Paired 48-window stock ledgers, source-specific evidence, protected records check and Treasury reconciliation |
| [Packing comparison CSV](packing-comparison.csv) · [packing samples and profiles](packing-and-profiles.tar.gz) | Per-repetition wall and CPU timings, phase-specific p95, p99, statement and packing attempt counts, quality metrics, peak memory and cProfile calls. Includes early candidate samples before the copy optimization |
| [Concurrent operations JSON](concurrent-operations.tar.gz) | Human, Otto, ACARS, local Bridge intake/handoff and stock. Includes raw request timings, worker results, SQLite acquisition/hold/commit, lock responses, retries and integrity counters |
| [Server artifact verification](server-artifact.txt) | Package checksums, isolated upgrade and health, service restart, failed-release recovery, guarded rollback and retained records |
| [Human](human-native-loadsheet.png) · [Otto loadsheet](otto-native-loadsheet.png) · [Otto warehouse](otto-native-warehouse.png) | Real Chromium views of generated native CRT freight, through the project UI |

The JSON archives open with standard gzip or tar tools. `tools/audit_native_cargo.py` can freeze the paired audit against either checkout. `tools/verify_native_cargo.py` can produce the route or packing inventory with `--freeze` and adds the mixed historical VHHH arm with `--baseline`. `tools/verify_native_stock_day.py` runs the bounded stock day for either checkout. `tools/benchmark_electronics_uld.py` accepts the resulting packing inventory with `--warehouse-fixture`. Release probes used `--release-probes-only --report-load-quality --repeats 12 --sizes 40 138 320 640`. The operational harness used two normal clocked windows per arm and no simulated flight network progression.
