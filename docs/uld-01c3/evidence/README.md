# ULD-01C.3 evidence

The records below come from disposable fixtures. [The acceptance report](../acceptance.md) identifies the revisions and test controls.

| Evidence | Contents |
|---|---|
| [Latency CSV](packing-comparison.csv) · [latency samples](latency-samples.tar.gz) · [fixed controls CSV](fixed-manifest-comparison.csv) | Repeated automatic, manual, incremental, repacking and final validation measurements, exact accepted cargo and comparison gates |
| [Allocation chart](allocation-p95.png) | Automatic allocation p95 for the four offered inventory mixes, with the matched upstream +10% line |
| [CPU profiles](cpu-profiles.tar.gz) | Initial and reconciled call tables, exclusive and cumulative time, process CPU, RSS, SQLite statements, selected AWBs and rejection counts |
| [Frozen integrity](frozen-integrity.tar.gz) | Exact oracle and optimized layouts, 13-aircraft results, Taipei control, 679-case audit, stock ledger, Treasury and focused regression output |
| [Operational traces](operational-traces.tar.gz) | Five and twenty user requests, planned stock and queue, ACARS, Bridge handoff, SQLite wait, hold, commit and integrity |
| [Isolated package checks](server-artifact.txt) | Package checksums, upgrade, restart and rollback checks with preserved shipment and checkpoint records |

The three packing repetitions run the arms in A–B–C, B–C–A and C–A–B order with eight samples each, using the release-probe mode in `tools/benchmark_electronics_uld.py`. The evidence includes the fixture SHA-256 and the commands used with the original project benchmark inputs.
