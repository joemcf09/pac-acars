# DC-06 replay and verification

## Staged sensitivity

The first matched screen used seed 231, a one-day warm-up and a three-day measured window. It used the tracked catalogue and the existing representative roster, including published SOC technical-span examples. The starting databases were empty and initialized the same way. Each warm-up used its own model, so the measured window includes any resulting inventory differences. The tariff, operating cost, times, random seed and pilot and Otto activity were matched. These are controlled simulations, with no production operational snapshot.

| Case | Commercial flights | Empty commercial | Net freight ÷ gross allowance | Final AWBs delivered | AWBs expired | Recorded freight | Operating expenses | Contribution |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Upstream main | 57 | 4 | 41.76% | 283 | 3 | $3,901,409 | $3,954,080 | −$52,671 |
| 35% | 57 | 3 | 43.28% | 303 | 2 | $4,165,636 | $3,959,976 | $205,660 |
| 45% | 57 | 2 | 43.76% | 346 | 1 | $4,246,905 | $3,961,829 | $285,076 |
| 55% | 57 | 2 | 44.42% | 354 | 1 | $4,327,291 | $3,964,407 | $362,884 |

The denominator in this table is the replay's gross allowable payload. The numerator excludes tare. The [machine-readable replay](screening-replays.json.gz) records gross loaded payload, ULD tare, position and volume utilization independently. Contributions include completed positioning sectors. Average daily waiting inventory was 291.3 AWBs upstream and 295.3 at 45%. In the 45% run, the replay admitted 32 departure-backed AWBs totaling 107,822 lb and observed all 32 reach final delivery by the end of the measured window. The candidate generated those AWBs before loading and used the standard arrival and commercial settlement paths.

45% is the recommended starting point for owner-approved staging. In this screen it removed as many empty commercial departures as 55% while admitting 24,432 lb less departure-backed freight. One short seed cannot establish long-run expiry, warehouse growth, treasury reconciliation or fleet-wide profitability. The preliminary sensitivity was run before the final onward and performance refinements.

## Performance and operational checks

The 100,000-active-AWB fixture distributes inventory across the tracked network. KCVG holds 155 AWBs, or 372,000 lb, with 2,400 lb of primary KSFO freight and 2,400 lb eligible for the KLAX road feeder. The benchmark uses the real preliminary-loadsheet and booking APIs from an upstream worktree and the candidate. The reusable benchmark also exercises concurrent human and Otto requests. The results report wall and thread CPU time, p50 and p95, and approximate process peak RSS. Timing includes application work and SQLite access.

The isolated acceptance checks exercise pilot and Otto competition for one opportunity, AWB identity, aircraft changes, refreshes, automatic versus manual and empty loading, cancellation and recreation, read-only Staff estimates, feature disablement, gross SimBrief payload, and protection of existing bookings. The browser captures are from an isolated fixture with a tracked KCVG–KSFO route. The local Linux package was installed, launched, upgraded and uninstalled. The deployment harness passed real virtual-environment deployment, health and rollback checks, with failures in systemd verification and the first migrated health poll. Native Windows packaging was unavailable in this Linux workspace.

## Remaining activation evidence

- The 14-day warm-up and 90-day full-network comparison requires three complete matched seeds. Any incomplete run is excluded from the conclusions above.
- The representative SOC rotation cases exercise through cargo. They do not prove a sustained daily VHHH 747-8F operation with real tail continuity, reserve and maintenance costs.
- Confirm route-level and regional findings, unique on-time delivery, warehouse dwell and expiry, final commercial and treasury reconciliation, and app and worker tail latency with the owner-authorized inputs.
- The private PAC Roadmap was inaccessible to the connected account. This report and the PR contain the activation status and evidence for the owner.

**Production decision: NO-GO.** The sensitivity screen warrants a controlled staging trial at 45% after owner approval. The short sample, unavailable Windows check, and open full-network and maintenance evidence do not support commercial activation.
