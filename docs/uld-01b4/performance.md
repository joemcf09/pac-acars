# Performance measurements

## Scheduled Otto opportunities

The fixture uses 150 synthetic warehouse AWBs per origin and the published PAC schedules. It makes authenticated requests to the actual scheduled opportunity endpoint on the legacy network. The upstream and candidate runs repeat each phase three times per origin. The upstream code for the route endpoint at `1a2590e` is unchanged by the visual load-planner update in `9783a4a`. The candidate run used `52f7df6`. CPU is process CPU time. Wall time includes other work on the shared Cloud executor.

| Origin | Initial median CPU, upstream → candidate | Initial median wall time, upstream → candidate | Opportunities |
| --- | ---: | ---: | ---: |
| PHNL | 2,357 → 103 ms | 8,950 → 400 ms | 9 |
| PANC | 6,483 → 467 ms | 16,198 → 1,527 ms | 35 |
| KCVG | 3,839 → 653 ms | 9,147 → 1,251 ms | 44 |
| VHHH | 3,577 → 205 ms | 13,682 → 265 ms | 19 |
| ZSPD | 1,935 → 82 ms | 8,880 → 98 ms | 8 |
| LIMC | 8,380 → 391 ms | 13,381 → 851 ms | 61 |

For the aggregated initial samples, median CPU dropped from 3,677 to 243 ms and median wall time dropped from 9,939 to 436 ms. The SQL trace recorded a mean of 25 SELECTs per initial request on each checkout. Normalization now occurs once per station and the existing published-connection index is reused for the opportunity evaluation. Larger initial responses include the complete bounded result set. The median initial response grew from 6,718 to 10,800 bytes, supporting interaction without more network traffic.

The server-side fallback for explicit sort and page requests also improved. Median CPU declined from 3,891 to 219 ms for sort and from 3,840 to 230 ms for page changes. The browser test issued zero additional schedule requests while sorting, changing page and returning from planning within the active snapshot. It fetched fresh results on explicit refresh and when changing the origin. The browser test also asserted zero extra cargo or loadsheet API calls during the tested loadsheet scroll.

A single browser probe measured about 1.62 seconds from selecting PHNL to the rendered board, including approximately 0.88 seconds between the response finishing and the Playwright visibility assertion. Cached sort, return from planning and PANC pagination took approximately 294, 203 and 485 ms including browser automation. These measurements represent one run, with fixture startup and host load left in the wall times. The response identities and order matched the upstream response prefixes at all six origins. The backend sorting tests also cover SOC result order and place unavailable values after known zero.

For PHNL–PHTO (PAC1075), the schedule lists B733F, B738F, B732F and B722F. A controlled fixture offered a scheduled B738F and eligible B752F and B77F substitutions. The authoritative planning options independently returned the same three ready types and marked the two substitutions as outside the scheduled type list. The board now shows those two sets separately.

- [Upstream endpoint samples](evidence/routes-upstream.json)
- [Candidate endpoint samples](evidence/routes-candidate.json)
- [Browser interaction samples](evidence/opportunities-browser.json)

## Packing and gross-payload early rejection

The initial four-size sweep covered 50, 100, 250 and 640 AWBs across six mixes, with three timed samples per size and mix. It measured automatic allocation, manual preview, final load construction, placement attempts and process CPU. The peak RSS was 133,456 KiB upstream and 135,016 KiB for the candidate before the early rejection change. Twenty-two of the 24 initial combinations met the provisional 110% wall p95 threshold relative to main in the sampled environment. The two mixed-stock misses were 7.25 s versus 5.10 s at 250 AWBs and 12.57 s versus 7.84 s at 640 AWBs.

A focused 640-AWB comparison reproduced the slowdown with classification changes alone. Classification reopened more compatible space and changed which AWBs fit earlier in the unchanged priority order. Many additional attempted layouts then fit their physical ULD envelopes but exceeded gross payload once tare was included. Profiling found 435,581 calls to the balance cost function, with balance planning accounting for 12.90 s of the 27.03 s profiled automatic allocation. That profile was instrumented and is useful for attribution.

The allocation-only early rejection tests the same gross payload before paperwork and rebalance. The fallback layout also checks known gross payload before balance when the payload result already rules it out. Manual and authoritative release checks remain in place. The fix is independent of the incremental packing work in ULD-01B.2.

| Focused case | Upstream p95 / candidate before guard | Candidate with guard |
| --- | ---: | ---: |
| Mixed 250, main sweep and focused repeat | 5.10 s / 7.25 s | 4.84 s |
| Mixed 640, quiet matched main after guard | 5.33 s / 11.97 s in the preceding candidate probe | 4.79 s |

The early check preserved the candidate’s accepted AWB identities, whole pieces, net and gross pounds, ULD occupancy, tare and NOTOC in the repeated cases. In the controlled 640-AWB case, prospectively corrected freight moved the last accepted AWB earlier in the existing priority order. The resulting load carries 467 lb less net freight using four fewer ULD positions. The raw files retain the shipment identities, cargo and equipment trade-off for review. The first-restriction microprobe median was 3.72 → 4.00 ms of CPU per 640 AWBs. Full diagnostic generation was 5.38 → 7.26 ms with independent reason reporting.

The focus retests pass the sampled provisional threshold. A full post-guard repetition at `afd4292` covered all 24 size and mix combinations using the same fixed physical inputs. Against main at `9783a4a`, 23 of 24 cases met the 110% wall p95 threshold. The 50-AWB special-handling case rose from 769 to 1,008 ms while loading 4,197 lb more net freight. The 640-AWB mixed case went from 6.04 to 4.53 s. Peak RSS was 135,240 KiB on main and 133,324 KiB on the candidate.

A separate comparison with ULD-01B.2 draft head `ad2075c` met the 110% wall p95 threshold in 16 of 24 cases. For 640 AWBs the electronics case took 4.28 s versus 2.28 s on ULD-01B.2, with the same accepted AWBs and net pounds. The special-handling and mixed cases took 3.17 s versus 2.19 s and 4.53 s versus 3.10 s, respectively, and selected different sets of AWBs. The standalone branch lacks the accepted incremental implementation. Functional and performance checks against a combined integration remain a release gate.

- [Upstream four-size sweep](evidence/packing-upstream.json)
- [Candidate four-size sweep before the guard](evidence/packing-candidate-before-guard.json)
- [Packing with original markings](evidence/packing-mixed-before.json), [classification only](evidence/packing-mixed-classification.json), and [classification plus compatibility before the guard](evidence/packing-mixed-after.json)
- [Guard at 250 AWBs](evidence/packing-mixed-250-guard.json) and quiet guard comparison at 640 AWBs ([upstream](evidence/packing-mixed-640-quiet-upstream.json), [candidate](evidence/packing-mixed-640-quiet-candidate.json))
- Full post-guard comparison against [main](evidence/packing-main-matched.json) and the [ULD-01B.2 standalone reference](evidence/packing-uld01b2-reference.json) ([candidate samples](evidence/packing-final-head.json))
- [Restriction microprobe](evidence/policy-micro.jsonl)

## Concurrent workload

The mixed probe uses the existing queued Otto worker fixture, brief ACARS activity and two scheduled stocking windows. For one concurrent Human user, the WAL run encountered a checkpoint lock on upstream and checkpoint and competing-booking lock failures on the candidate. The candidate recorded three unsuccessful tasks, the upstream one. Both stock windows completed on each checkout. Two samples per path identify a failure mode but leave its frequency and candidate attribution unresolved.

Median automatic Human allocation under that mixed workload was 68.75 s upstream and 65.57 s on the candidate. The corresponding Otto automatic tails were 16.16 s upstream and 56.85 s on the candidate. This run alone cannot separate host contention, read improvements on the opportunity path and incremental allocator integration. The concurrent acceptance gate remains open. The five-user candidate probe also recorded two checkpoint lock errors and a booking writer rejection. The ten-user candidate probe recorded one checkpoint lock error. All six candidate stocking windows completed. These workload samples were taken before the gross-payload early rejection change. In the one-user trial the longest measured stocking writer transaction was 9.71 s on upstream and 13.44 s on the candidate. The five-user maximum was 11.71 s. The detailed traces include writer acquisition, write transaction times, busy errors and operation counts.

- [Upstream one-user WAL sample](evidence/concurrent-wal-upstream-1.json)
- [Candidate one-user WAL sample](evidence/concurrent-wal-1.json)
- [Candidate five-user WAL sample](evidence/concurrent-wal-5.json)
- [Candidate ten-user WAL sample](evidence/concurrent-wal-10.json)
- [PAC-PERF workload driver](../../tools/benchmark_uld01b.py)

## Reproducibility

Run the targeted route and packing workloads separately from regression suites when collecting merge-gate timings. The `measure.py` fixture exposes `fixtures`, `routes` and `packing` workloads against a named checkout. The packing workload uses 50, 100, 250 and 640 AWBs across general, electronics, special-handling, native partner, external custody and mixed stock. For concurrent operations, run the workload with the same checkout, `--wal --mixed-only --operational-mix` and Human counts of 1, 5 and 10. The definitive comparison requires the integrated ULD-01B.2 optimization on the reference branch.
