# ADM-03B verification

## Matched storage benchmark

The bench reuses the ADM-03A operational schema, fixture tooling, writer and archive path. Four independent synthetic datasets compare existing compact inline JSON against selective compressed evidence on the same rows. Each includes varied routes, NOTAMs, manifests, original/frozen paper, amended OFP variants, FIN-03A telemetry, historical reports and related ledger/custody rows. The compressed signed-snapshot sample includes an outlier of 1.82 MiB, close to the supplied 1.77 MiB production dispatch observation. The fixture models nested repetition and is more compressible than the production samples. The Cloud Linux workspace had a four-CPU quota and used Python 3.12.14, SQLite 3.53.1 and zlib 1.3.2. These results apply to the matched synthetic logbooks.

| Target | PIREPs | Initial inline detail, MiB | Signed snapshot, logical → payload MiB | OFP, logical → payload MiB | Net logical inline savings¹ |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 250 MiB | 608 | 232.66 | 144.28 → 20.37 | 82.31 → 12.05 | 83.44% |
| 500 MiB | 1,184 | 447.40 | 276.68 → 39.11 | 158.95 → 23.30 | 83.40% |
| 1 GiB | 2,432 | 921.17 | 570.08 → 80.57 | 326.90 → 47.92 | 83.41% |
| 2 GiB | 4,864 | 1,841.97 | 1,140.26 → 161.16 | 653.28 → 95.78 | 83.40% |

¹ Byte reduction after charging retained inline projections and the marker. Side-table schema, indexes, SQLite pages and existing FIN-03A payloads are accounted for in the physical comparison. The compressed signed snapshot portion shrank by **85.86–85.88%** and the OFP payload by **85.34–85.36%**. The original evidence exactly matched after reconstruction.

| Target | Actual baseline, MiB | After conversion, MiB | Reusable 4 KiB pages | After offline compaction, MiB | Physical reduction | Database MiB per 1,000 PIREPs² | PIREP/doc/recorder indexes, MiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 250 MiB | 244.07 | 245.02 | 50,184 | 48.72 | 80.04% | 401.43 → 80.13 | 0.35 → 0.36 |
| 500 MiB | 466.30 | 466.66 | 95,813 | 91.84 | 80.30% | 393.84 → 77.57 | 0.61 → 0.61 |
| 1 GiB | 954.26 | 955.62 | 196,527 | 186.63 | 80.44% | 392.38 → 76.74 | 1.16 → 1.16 |
| 2 GiB | 1,904.60 | 1,905.88 | 392,237 | 370.92 | 80.53% | 391.57 → 76.26 | 2.23 → 2.22 |

² Whole-file size normalized to 1,000 PIREPs, including other synthetic operational tables and fixed schema. This estimates the footprint on this mix of flights and measurements. An out-of-sample production growth rate requires a representative archive.

Offline runs used ADM-03 maintenance admission, a verified archive, the existing exclusive journal check, a verified rollback image and SQLite integrity checks. File sizes use allocated filesystem blocks for the main database. WAL size is measured separately, and a checkpoint preceded the offline measurements. Conversion released reusable pages while the main file grew slightly on every dataset. The physical reduction followed an isolated offline rebuild. [SQLite VACUUM documentation](https://sqlite.org/lang_vacuum.html).

| Target | Verified archive size, MiB | Archive time, s | Conversion rows / s³ | Offline compaction, s | Peak WAL, MiB | Process CPU / wall, s | Peak process RSS, MiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 250 MiB | 39.94 → 38.67 | 3.89 → 1.75 | 590 / 6.73 | 2.40 | 5.92 | 43.40 / 44.37 | 197.8 |
| 500 MiB | 76.82 → 74.50 | 7.22 → 3.02 | 1,150 / 14.12 | 3.15 | 5.97 | 72.58 / 73.89 | 252.6 |
| 1 GiB | 157.60 → 153.29 | 15.74 → 6.64 | 2,362 / 27.92 | 6.10 | 5.92 | 143.84 / 150.46 | 394.6 |
| 2 GiB | 315.00 → 306.55 | 40.21 → 12.06 | 4,725 / 68.64 | 15.24 | 5.92 | 340.11 / 356.59 | 671.3 |

³ Changed reports / elapsed seconds in batches of four. The corresponding rates were roughly 88, 81, 85 and 69 conversions/s. RSS and CPU cover the benchmark process, including generation, full fingerprints, and report reconciliation. They are not a per-request memory figure. The baseline archive already compressed the database. Its reduction was much smaller than the reduction in the SQLite file.

## Runtime and throughput

| Target | Filing p50 / p95 ms, baseline → packed | Detail p50 / p95 ms, baseline → packed | Indexed listing p50 / p95 ms, baseline → packed | Concurrent writer calls / failures | Concurrent writer p50 / p95 ms |
| ---: | --- | --- | --- | ---: | ---: |
| 250 MiB | 3.52 / 8.60 → 11.85 / 25.48 | 2.73 / 7.45 → 7.84 / 16.44 | 0.03 / 0.08 → 0.08 / 0.18 | 412 / 0 | 1.01 / 9.35 |
| 500 MiB | 3.13 / 7.64 → 9.37 / 17.90 | 2.55 / 4.80 → 6.36 / 12.72 | 0.03 / 0.09 → 0.06 / 0.14 | 820 / 0 | 1.05 / 11.02 |
| 1 GiB | 3.77 / 18.51 → 10.89 / 20.08 | 3.27 / 6.85 → 7.60 / 13.06 | 0.06 / 0.26 → 0.10 / 0.16 | 1,637 / 0 | 0.89 / 9.23 |
| 2 GiB | 4.64 / 11.15 → 17.32 / 46.73 | 3.89 / 8.09 → 9.62 / 40.17 | 0.12 / 0.28 → 0.16 / 0.42 | 3,707 / 1 | 1.18 / 12.91 |

Filing times measure serialization, compression and a committed database write, excluding the web request and business settlement. Detail times include SQL, decoding and reconstruction. Listing was a limited pilot index query. The competing writer used an 80 ms timeout and updated a wallet row and an Otto fixture. One attempt hit `SQLITE_BUSY` in the largest run, which overlapped with local test and release processes. Confirm the contention envelope in staging before enabling a production conversion. The operational test additionally used the real human filing and Otto settlement routes under contention and checked a concurrent retry and single application of the effects.

## Compression and exact duplicate candidates

The level sample reused 97 representative fixture reports with 39.64 MiB of eligible evidence. Codec-only timings below are per component, from the 250 MiB run. Retained historical compression includes serialization, digest and verification in addition to this step.

| ZLIB level | Payload MiB | p50 / p95 compression, ms |
| ---: | ---: | ---: |
| 1 | 6.36 | 0.94 / 2.30 |
| 3 | 5.62 | 1.36 / 3.40 |
| 6 | 4.89 | 3.74 / 8.64 |
| 9 | 4.64 | 7.25 / 17.53 |

Level 3 saved more than level 1 while keeping its sampled tail materially below the higher levels. It matches the existing FIN-03A default.

The separate alias experiment compared exact serialized values and reconstructed the original bytes from each hypothetical alias. It found 65 eligible same-report matches, including 45 reports where the signed OFP was byte-identical to the current OFP. The model referenced a signed OFP from the frozen briefing only when those exact briefing values matched. It preserved amended versions. Compression alone saved **85.81%** of sample evidence. The modeled aliases saved a further **2.62 MiB**, equivalent to **6.60 percentage points of the original sample** or about **46.5% of the remaining compressed payload**. This is a logical projection. It excludes alias schema, index, resolver and recovery costs. No byte-identical complete payload was seen across the sampled reports. The per-flight synthetic NOTAM series, payload relationships and document sizes cannot establish production alias prevalence. The implementation uses compression alone. Revisit aliases only after measuring exact matches and incremental benefit on representative private data.

## Logical and operational reconciliation

- Across each matched run, the ordered PIREP identities, original JSON value tokens (including the signed snapshot and OFP), and decoded FIN-03A recorder digests matched before conversion, after conversion and after compaction. The fixture compares pilot statistics and financial report outputs, checks the treasury bridge is exactly zero, reconciles the retained AWB inventory and commercial effects, compares maintenance events, and checks for foreign-key findings.
- Targeted backend scenarios check failed-filing atomicity, retry idempotency and single wallet posting and aircraft cycle, human/Otto concurrency, a concurrent detail edit during conversion, process interruption with pause and fresh CLI resume, exact numeric and signed string preservation, missing or corrupt payloads, backup admission, partial restoration, diagnostic privacy, re-inline and unchanged wallet, campaign and award records.
- Website and tablet checks compare archived signed paperwork, loadsheet and units. The Staff Personnel audit returns the same plan and allowed operational fields before and after compression. Chromium exercises the Staff storage report and cross-checks the historical logbook, flight profile, map OFP markers, dispatch link and ACARS communications with packed fixture reports. Scoring, manual filing, operational reporting, AWB custody, maintenance, and fuel and financial settlement also retain their normal regression checks.
- The evidence comes from synthetic fixtures and targeted reconciliations. No full cargo-network or economic replay or production activation was performed.

## Release archive and recovery

The disposable loopback rehearsal built the real baseline and candidate server archives with `tools/deploy.py --dry-run`. It verified archive integrity and inclusion of the codec, schema preparation, CLI, Staff JavaScript, and the deploy guards. Fresh install published both cargo and Otto worker heartbeats, and `/up`, pilot dashboard, and Operations Health responded successfully after upgrade and rollback. Existing installation data stayed inline on the first upgrade. An owner-confirmed synthetic exercise verified both downgrade barriers, a compressed application restart, a nightly compressed backup recovered on a separate database, a successful re-inline, and the actual deploy rollback back to the baseline application. The targeted full-restore test exercises the existing website backup format and confirms that an invalid payload digest stops publication. [SQLite Online Backup API](https://sqlite.org/backup.html).

This rehearsal used the same archive and shell release switches as deployment with loopback service control. Owner staging acceptance of the actual systemd host and representative data remains pending. Exact benchmark bytes, environment timings, backup sizes, and package digests are in [results.json](results.json).

```bash
python tools/benchmark_pirep_documents.py --workspace "$SCRATCH" --mib 250
python tools/benchmark_pirep_documents.py --codec-sample
python docs/adm-03b/rehearse.py --baseline "$BASELINE_CHECKOUT" --workspace "$SCRATCH"
```

Repeat the matched benchmark with `--mib 500`, `--mib 1024` and `--mib 2048`. Tests use private temporary directories and never deploy to a remote host.
