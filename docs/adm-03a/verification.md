# ADM-03A verification

## Scope

All benchmarks use generated PAC flight and operational data in isolated SQLite files. The owner chose synthetic evidence only. The December 30 production aggregate is described in the [runbook](README.md). The synthetic size mix and compression ratios are not used to infer production values.

The replay populates the current operational schema with varied short- and long-haul recorder tracks, separate FIN-03A payloads, KG and LBS normalized OFP shapes, varied navlogs, NOTAMs and runway analysis, signed dispatch and paperwork, cargo effects, Otto and repositioning flights, wallet entries, company expenses and maintenance records. The fixture preserves realistic relationships and input shapes while using generated content. It does not sample the production distribution of fields, airframes, programme lengths or cargo activity.

For each target, the benchmark measures the same rows in the regular JSON layout and in the compact JSON layout. The isolated conversion measures an upper-bound historical rewrite experiment. It is not a deployed migration. The test verifies the compact JSON tokens and the original recorder digests over all matched PIREP IDs, SQLite integrity, unchanged foreign-key findings, equal reports and exact Treasury reconciliation. The established ADM-03 routine compacts the isolated database when it has reusable pages, with a fresh verified archive and rollback image.

The detail latency probe includes JSON parsing and recorder decompression. Finance times include the existing Overview SQL and treasury bridge. The filing microbenchmark measures serialization, recorder compression and the SQLite filing write under a rolled-back fixture transaction. A competing synthetic wallet/Otto transaction measures SQLite contention during the rewrite. End-to-end filing and settlement behavior is exercised by the operational regression suite. CPU, RSS and wall timings are from the shared test machine.

```bash
for size in 250 500 1024 2048; do
  python tools/benchmark_pirep_storage.py --workspace /path/to/disposable/scratch --mib "$size"
done
```

The backend, Chromium and desktop packaging results are linked from the draft PR. New regressions cover isolated capture and concurrent writes, source integrity, malformed and oversized-data classification, byte-exact token compaction, backup configuration equivalence, full restore of compact and separated data, and the expandable Staff breakdown.
