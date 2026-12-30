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

## Matched measurements

Sizes are MiB. The *replay rewrite* is the isolated, bounded whitespace conversion. Live filing saves compact JSON on its normal write path. Physical before/after values cover the main file. WAL high water is the maximum observed at a batch boundary.

| Target | PIREPs | Main before → compacted | Active before → after | Reusable pages after rewrite | WAL high water | Inline detail before → after | Recorder payload |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 250 | 2,304 | 251.32 → 236.03 | 251.20 → 236.03 | 3,518 | 18.31 | 221.95 → 206.86 | 21.87 |
| 500 | 4,608 | 501.00 → 470.46 | 500.86 → 470.46 | 7,019 | 18.31 | 444.22 → 414.02 | 44.04 |
| 1,024 | 9,504 | 1,030.68 → 967.78 | 1,030.56 → 967.77 | 14,533 | 36.36 | 915.87 → 853.58 | 90.88 |
| 2,048 | 19,008 | 2,060.76 → 1,934.93 | 2,060.64 → 1,934.93 | 29,106 | 21.43 | 1,833.18 → 1,708.46 | 181.85 |

| Target | Inline savings | Rewrite / offline compaction | Verified ZIP before → after | ZIP build and verify before → after | CPU | Peak RSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 250 | 6.80% | 28.47 / 10.46 s | 54.50 → 53.35 | 11.70 → 7.93 s | 44.0% | 348.1 MiB |
| 500 | 6.80% | 47.40 / 14.71 s | 109.16 → 106.82 | 16.09 → 14.90 s | 49.6% | 608.9 MiB |
| 1,024 | 6.80% | 46.45 / 12.89 s | 225.05 → 220.17 | 30.53 → 13.64 s | 64.2% | 1166.4 MiB |
| 2,048 | 6.80% | 80.06 / 40.34 s | 450.14 → 440.32 | 33.96 → 29.59 s | 78.3% | 2256.0 MiB |

The shared runner produced variable read and write timings and occasional busy responses under the 80 ms probe. The largest complete replay reached 2,256 MiB peak RSS, including fixture generation, verification, and the existing offline compaction routine. This evidence supports the prospective serialization change. Use a staging replay to size memory and an outage before any future historical conversion.

### Latency and integrity

Timings are p50 / p95 milliseconds. Baseline and compacted reads use the same inputs and warm trials. Writer attempts are the controlled 80 ms stress probe during the historical replay. The other hosted regression jobs exercise the full operational application.

| Target | Detail read before → after | Finance Overview before → after | Filing serialization + SQLite write before → after | Rewrite writer lock | Competing writer elapsed | Busy / attempts |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 250 | 0.91 / 24.64 → 1.29 / 18.57 | 3.00 / 3.87 → 12.39 / 30.77 | 0.99 / 12.12 → 1.01 / 13.08 | 48.88 / 90.89 | 6.95 / 60.02 | 2 / 813 |
| 500 | 1.12 / 5.40 → 1.41 / 10.11 | 12.76 / 26.57 → 11.86 / 24.46 | 1.38 / 27.06 → 1.16 / 6.55 | 36.99 / 95.92 | 5.74 / 44.01 | 5 / 1,468 |
| 1,024 | 1.19 / 10.76 → 0.83 / 1.64 | 42.29 / 77.06 → 9.99 / 10.53 | 1.37 / 25.12 → 1.30 / 31.83 | 18.70 / 53.80 | 3.77 / 24.08 | 6 / 2,209 |
| 2,048 | 1.20 / 1.95 → 1.00 / 1.48 | 19.83 / 22.16 → 18.29 / 18.67 | 1.03 / 3.02 → 1.05 / 2.83 | 17.11 / 43.62 | 3.39 / 21.60 | 4 / 4,114 |

All four matched runs had identical PIREP IDs and semantic document tokens after compaction, a zero Treasury bridge difference, identical Finance outputs, and the same cargo and maintenance evidence. SQLite integrity verification passed, with zero foreign-key findings. The full website backup and restore test recovered both a compact PIREP and its separate recorder exactly. FIN-03A's existing restart, pause/resume, corrupted-payload and re-inline tests cover the retained versioned layout. The source code traces and regression suite cover the original workflows, including distinct automatic and manual filing, review and scoring, whole-piece ULD and Interline cargo, Otto and SOC, and desktop synchronization.

The concurrent integration test runs actual human ACARS filing and actual Otto arrival and settlement on the same WAL logbook, using each serializer in turn and holding the human writer for 35 ms once Otto requests it. Both paths filed one human report and posted exactly one Otto completion and maintenance movement, releasing the cargo reservation. The timing is a controlled contention observation, not a production throughput estimate.

| Writer layout | Human filing elapsed | Otto writer wait | Otto commit |
| --- | ---: | ---: | ---: |
| regular | 139.7 ms | 54 ms | 2 ms |
| compact | 119.4 ms | 54 ms | 2 ms |

### Recorder codec comparison

The same 36 diverse recorder documents were compressed and decoded at each level. Level 3 remains the existing production codec. Lower levels spend less CPU and can grow the payload. Higher levels cost more encode time in the filing path. This PR adds no codec work to routine filing and preserves the existing format.

| zlib level | Input MiB | Compressed MiB | Encode p50 / p95 ms | Decode p50 / p95 ms |
| --- | ---: | ---: | ---: | ---: |
| 1 | 0.91 | 0.29 | 0.10 / 2.42 | 0.04 / 0.16 |
| 3 | 0.91 | 0.28 | 0.15 / 4.70 | 0.04 / 0.15 |
| 6 | 0.91 | 0.25 | 0.27 / 5.74 | 0.04 / 0.83 |
| 9 | 0.91 | 0.25 | 0.45 / 19.11 | 0.05 / 3.70 |

## Field forensics

This is the 250 MiB synthetic seed with both core detail and already-separated recorder fields. The field totals below are logical value bytes. The separate recorder can represent substantially more logical data than the bytes occupied by its compressed table.

| Top-level field | Occurrences | Total MiB | Average KiB | Median KiB | p95 KiB | Max KiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `dispatch` | 2,304 | 152.05 | 67.58 | 73.85 | 128.97 | 152.06 |
| `ofp` | 2,304 | 68.94 | 30.64 | 30.41 | 59.75 | 66.39 |
| `track` | 2,304 | 62.87 | 27.94 | 13.71 | 69.25 | 74.03 |
| `profile` | 2,304 | 7.31 | 3.25 | 3.25 | 3.32 | 3.33 |
| `economics` | 2,304 | 0.60 | 0.27 | 0.27 | 0.27 | 0.27 |
| `events` | 2,304 | 0.09 | 0.04 | 0.04 | 0.04 | 0.04 |
| `oooi` | 2,304 | 0.08 | 0.04 | 0.04 | 0.04 | 0.04 |
| `timeline` | 2,304 | 0.07 | 0.03 | 0.03 | 0.03 | 0.03 |
| `soc` | 2,304 | 0.06 | 0.02 | 0.03 | 0.03 | 0.03 |
| `breakdown` | 2,304 | 0.05 | 0.02 | 0.02 | 0.02 | 0.02 |

| Nested value path | Total MiB | p95 KiB |
| --- | ---: | ---: |
| `dispatch.signed_snapshot` | 127.99 | 117.98 |
| `dispatch.signed_snapshot.ofp` | 59.01 | 59.85 |
| `ofp.briefing` | 56.30 | 47.05 |
| `dispatch.signed_snapshot.paper` | 48.33 | 46.83 |
| `dispatch.signed_snapshot.ofp.briefing` | 48.19 | 47.08 |
| `dispatch.signed_snapshot.paper.briefing` | 48.19 | 47.08 |
| `track.[]` | 47.22 | 0.05 |
| `ofp.briefing.navlog` | 26.94 | 29.60 |
| `ofp.briefing.navlog.[]` | 23.87 | 0.17 |
| `dispatch.signed_snapshot.ofp.briefing.navlog` | 23.07 | 29.62 |
| `dispatch.signed_snapshot.paper.briefing.navlog` | 23.07 | 29.62 |

The audit found exact same-record tokens at the following paths. Values with common parents overlap. Counting each nested match as an independent saving would overstate the potential.

| Matching paths | Repeated MiB |
| --- | ---: |
| `dispatch.signed_snapshot.ofp` and `ofp` | 59.01 |
| `dispatch.signed_snapshot.paper.briefing` and `ofp.briefing` | 48.19 |
| `dispatch.signed_snapshot.ofp.briefing` and `dispatch.signed_snapshot.paper.briefing` | 48.19 |
| `dispatch.signed_snapshot.paper.briefing.navlog` and `ofp.briefing.navlog` | 23.07 |
| `dispatch.signed_snapshot.ofp.briefing.navlog` and `dispatch.signed_snapshot.paper.briefing.navlog` | 23.07 |
| `dispatch.signed_snapshot.paper.briefing.notams` and `ofp.briefing.notams` | 17.85 |
| `dispatch.signed_snapshot.ofp.briefing.notams` and `dispatch.signed_snapshot.paper.briefing.notams` | 17.85 |

The synthetic signed-release fixtures reproduce the extra copies written by the current source. Matching the archived OFP against its signed copy suggests a material layout candidate on these inputs. A production decision needs prevalence and sizes from an authorized capture, and a verified reader and downgrade plan. Larger zip savings from the synthetic data already reflect repeated strings compressing within an archive.

| Cohort | Reports | Average KiB | Median KiB | p95 KiB | MiB per flight hour |
| --- | ---: | ---: | ---: | ---: | ---: |
| Aircraft B763F | 2,304 | 108.51 | 115.25 | 192.78 | 0.03 |
| All reports | 2,304 | 108.51 | 115.25 | 192.78 | 0.03 |
| Before fixture midpoint | 893 | 108.27 | 115.83 | 191.67 | 0.03 |
| Completed flights | 2,141 | 108.71 | 115.43 | 193.62 | 0.03 |
| Long-haul (6 h or more) | 768 | 102.00 | 118.86 | 146.87 | 0.01 |
| Separated recorder | 2,304 | 108.51 | 115.25 | 192.78 | 0.03 |
| Shorter flight (under 6 h) | 1,536 | 111.76 | 112.17 | 197.30 | 0.05 |
| Since fixture midpoint | 1,411 | 108.66 | 114.50 | 193.18 | 0.03 |
| With OFP | 1,843 | 128.05 | 124.50 | 194.91 | 0.03 |
| With recorder | 2,304 | 108.51 | 115.25 | 192.78 | 0.03 |
| Without OFP | 461 | 30.37 | 29.40 | 51.17 | 0.01 |

Largest synthetic snapshot reference 1,948 occupied an estimated 224.51 KiB of stored column/payload values, including 218.79 KiB inline. There were 0 input-integrity findings in this replay. The schema did not provide historical migration provenance. The fixture midpoint is only a date-cutoff example.

### SQLite objects and overflow

The 2 GiB replay measured allocations for the core table, separate recorder and their indexes. Database pages also include the rest of the operational schema. Main file bytes, used pages, backup compression and recorded payload bytes remain separate metrics.

| Object | Before MiB | After MiB | Before overflow MiB | After overflow MiB |
| --- | ---: | ---: | ---: | ---: |
| pireps | 1,851.26 | 1,726.43 | 1,801.39 | 1,677.29 |
| pirep_telemetry | 192.76 | 192.76 | 152.14 | 152.14 |
| PIREP and recorder indexes | 8.54 | 7.86 | 0.00 | 0.00 |

## Synthetic growth projections

The model uses per-flight object ratios from the largest measured database. It holds 2 MiB fixed for base SQLite structures and scales the remaining non-PIREP allocation with this test’s operational mix. The upper scenario multiplies core and recorder growth by the synthetic completed-flight p95-to-mean ratio. Indexes and non-PIREP operational growth use their measured mean ratios in both scenarios. The archive estimate assumes 14 raw logbook copies of the optimized size, excluding configuration, off-host archives and protected recovery images. The figures are extrapolations, not additional measured databases.

| PIREPs | Scenario | Baseline MiB | Optimized MiB | Core MiB | Recorder table MiB | PIREP indexes MiB | Other MiB | Optimized KiB per PIREP | Fourteen raw copies GiB |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 500 | Average | 56.15 | 52.85 | 45.41 | 5.07 | 0.21 | 2.15 | 108.23 | 0.72 |
| 500 | Upper | 98.15 | 92.28 | 80.88 | 9.03 | 0.21 | 2.15 | 188.98 | 1.26 |
| 1,000 | Average | 110.30 | 103.69 | 90.83 | 10.14 | 0.41 | 2.31 | 106.18 | 1.42 |
| 1,000 | Upper | 194.30 | 182.55 | 161.77 | 18.06 | 0.41 | 2.31 | 186.93 | 2.50 |
| 2,500 | Average | 272.76 | 256.23 | 227.07 | 25.35 | 1.03 | 2.77 | 104.95 | 3.50 |
| 2,500 | Upper | 482.74 | 453.38 | 404.42 | 45.15 | 1.03 | 2.77 | 185.71 | 6.20 |
| 5,000 | Average | 543.52 | 510.45 | 454.13 | 50.70 | 2.07 | 3.54 | 104.54 | 6.98 |
| 5,000 | Upper | 963.48 | 904.77 | 808.85 | 90.31 | 2.07 | 3.54 | 185.30 | 12.37 |
| 10,000 | Average | 1,085.04 | 1,018.90 | 908.27 | 101.41 | 4.14 | 5.09 | 104.34 | 13.93 |
| 10,000 | Upper | 1,924.97 | 1,807.54 | 1,617.69 | 180.62 | 4.14 | 5.09 | 185.09 | 24.71 |
| 25,000 | Average | 2,709.59 | 2,544.25 | 2,270.67 | 253.52 | 10.34 | 9.72 | 104.21 | 34.78 |
| 25,000 | Upper | 4,809.41 | 4,515.84 | 4,044.23 | 451.54 | 10.34 | 9.72 | 184.97 | 61.74 |

The synthetic upper multiplier is 1.78×. Recorder table allocation includes its row and page overhead. The measured compressed payload totals appear in the replay table above. Verify a real production distribution before using either line for capacity planning.
