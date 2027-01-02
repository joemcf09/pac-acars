# Matched packing and operational performance

The comparison uses upstream `a944e8c4941453eb2351a915d5d4b8899dfeb55e` and candidate implementation `a4689f411aca3a0716c2dbf6e3481449d821e409`. It uses the same [frozen simulated consignments](evidence/matched-warehouse.json.gz), route, aircraft, database settings and workload recipe in each arm. The packing tools record wall and CPU p50, p95 and p99, SQL statements, packing trial counts, process peak RSS and load quality. The immutable measurements and interpretation remain separate from prior acceptance decisions.

The initial packing measurements showed latency misses. Profiling identified allocations rejected at the gross-payload gate after duplicating provisional layouts. The candidate now applies the same gross rejection before copying the unpublished layout. It still compares the applicable packing strategies, preserves the existing request-local prefixes and applies authoritative final release checks. The frozen differential and an overweight regression test passed after this change.

## Isolated allocator comparison

Each cell is upstream → candidate automatic allocation wall p95 in seconds from 24 samples per size. Both arms used the same pinned CPU and matching B747-8F limits. A higher feasible carry count can require more successful allocation trials. The paired 10% p95 target still applies.

| Inventory | 40 AWBs | 160 AWBs | 320 AWBs | 640 AWBs |
| --- | ---: | ---: | ---: | ---: |
| Electronics | 0.76 → 0.68 | 1.47 → 0.71 | 2.73 → 1.84 | 3.06 → 2.04 |
| Temperature-controlled | 0.37 → 0.38 | 0.38 → 1.23 | 0.96 → 1.32 | 1.18 → 2.32 |
| Mixed special handling | 0.40 → 0.55 | 0.80 → 1.06 | 0.90 → 2.00 | 0.93 → 2.81 |
| Mixed native and interline | 0.31 → 0.52 | 0.66 → 0.82 | 0.74 → 1.56 | 1.73 → 4.16 |

Electronics met the margin at all four sizes, with unchanged accepted freight at 640. The other mixes repeatedly missed the margin in selected cases. In the 640-AWB temperature comparison the candidate evaluated 640 trials versus 222, accepted 31 AWBs versus 29, carried 29,552 lb more net freight and used two fewer positions. In mixed special handling it carried 350 lb more net freight with one fewer selected AWB and three fewer positions. In mixed native/interline it carried 232 lb less net freight with one fewer selected AWB and seven fewer positions. AWB identities and measured net and tare are retained in the archives. Preview, repacking and final validation show variable tails and also include misses.

[Final measured packing samples](evidence/packing-v1.tar.gz) · [Initial and reverse-order runs](evidence/packing-earlier.tar.gz)

The checkout-verified CPU profiles show why the mixed cases differ. At 640 temperature AWBs, the candidate performed 1,688 prefix forks versus 875 in upstream. In the interline mix, the number of candidate builds stayed at 571, but prefix forks rose from 718 to 1,776. Upstream rejected 537 candidates on position envelopes. The candidate progressed further through placement and rejected 482 on the gross-weight check. The allocator still reuses accepted prefixes. Compatibility makes more placement strategies and candidate AWBs viable before later limits reject them. These costs remain material for acceptance even after the earlier gross rejection.

The first stand-alone profile wrapper resolved its upstream import to the candidate. Those profiles were discarded. The retained profiles assert the application checkout and use the same aircraft payload ceiling as the timed comparison. The operational harness also verifies its application checkout before each run. [Verified CPU profiles](evidence/packing-profiles.tar.gz)

## Five-user ordinary and planned-stock comparisons

Each arm used the same 160 lane AWBs, roughly 10,000 ambient active records, WAL, two stock windows and the existing queue worker. The planned control enabled the existing dedicated worker and planned admission in both disposable databases. The legacy control used the existing shared stock writer.

| Control and measurement | Upstream | Candidate |
| --- | ---: | ---: |
| Legacy stock writer peak | 3.36 s | 3.67 s |
| Legacy Human automatic p95 | 5.76 s | 9.22 s |
| Legacy Human manual p95 | 2.46 s | 2.50 s |
| Legacy ACARS checkpoint p95 | 3.35 s | 3.76 s |
| Legacy Otto planning p95 | 5.86 s | 8.53 s |
| Dedicated planned stock writer peak | 0.171 s | 0.153 s |
| Dedicated Human automatic p95 | 10.81 s | 9.55 s |
| Dedicated ACARS checkpoint p95 | 0.918 s | 0.612 s |
| Dedicated Otto planning p95 | 9.59 s | 9.32 s |

Both controls completed both windows and reserved 47 reviewed Otto AWBs in each arm. The per-window mix differed by one AWB. Both ended without duplicate AWBs, outstanding Human test bookings or unresolved queue items. The normal legacy pair exceeded the 10% paired margin for automatic allocation, planning, checkpoint, live update and position reads. The dedicated comparison reduced the writer hold and several latency tails. Its live update and Otto queue tails exceeded the paired margin.

The dedicated run matched the full market ledger digest and all 1,078 market rows. Both arms produced 50,711,375 lb of targets, 50,469,430 lb of allowances, 26,689,542 lb generated and 4,524 AWBs. This is an isolated matched stocking comparison. It makes no claim about live warehouse outcomes.

[Ordinary and dedicated raw workloads](evidence/operational-controls.tar.gz)

## Sustained comparison

The targeted overflow comparison uses 100,000 ambient active and 50,000 terminal records. The 20-user sustained workload uses three 30-minute windows with the usual stock schedule and repeated foreground traffic. The separate 640-lane overflow burst exercises near-term contention. Compare the observed writer hold against the historical 8.56 s ceiling and keep the paired 10% responsiveness objective distinct from that ceiling. [Existing PAC-PERF and database work](https://github.com/joemcf09/pac-acars/issues/288)

The first final-head 640-AWB overflow pair held the legacy stock writer for 33.84 s on upstream and 49.87 s on ULD-01C. Both failed the 8.56 s absolute gate. Both admitted 27 new AWBs, retained all 640 fixture AWBs and had zero duplicates. Each arm exhausted six Otto admission retries before booking work reached the queue and left one Human test booking outstanding at the observation cutoff. All recorded checkpoint and booking failures were retryable HTTP 503s. The candidate reported seven request failures versus six on upstream.

The longest stock transaction issued 258 SQL statements in each arm. Stock thread CPU moved from 2.98 s to 3.13 s, while time holding the writer outside traced SQL rose from 26.60 s to 41.47 s. Human automatic p95 moved from 34.57 s to 73.24 s, with median thread CPU from 1.13 s to 2.90 s. This pair shows an inherited contention limit and a relative workload regression on the candidate. The SQL and CPU split identifies overlap with foreground work as a factor. It does not establish the entire attribution from a single pair.

The candidate-first repeat again exceeded the writer ceiling on both arms, at 30.31 s upstream and 42.39 s on ULD-01C. Human automatic p95 was 29.84 s and 66.37 s respectively. Both arms had six request assertions and exhausted Otto queue admission. The repeat ended with zero outstanding test bookings, zero duplicate AWBs and the same 27 admissions. A two-window stock-only control on identical overflow inventory peaked at 2.51 s upstream and 2.25 s on the candidate. Both admitted 27 then 16 AWBs. This control and the repeat isolate the relative problem to the mixed foreground workload. The observed single-writer constraint and its timing under co-load remain separate performance findings.

[640-AWB overflow, repeat and stocking controls](evidence/overflow-controls.tar.gz)
