# DC-05 Verification and readiness

The original implementation used upstream `fd3ec4a`. The draft incorporates upstream `9444cda`, including UX-04. The separate upstream comparisons were repeated on `9444cda`. The isolated tests and examples use synthetic inventory. The reported MD-11 fixture contains 19 incompatible AWBs totaling 266,640 lb and one route-compatible waybill of 625 lb. The tests check opt-in visibility, whole-AWB payload refusal, automatic exclusion, acknowledgement binding, competing reservations, disablement of new releases, physical station custody, and Staff Otto cancellation.

| Decision | Recommendation |
| --- | --- |
| Technical merge | Draft review. Confirm all checks on the actual merge candidate, with particular attention to UX-04 overlap and realistic fleet scenarios. |
| Owner staging | Use isolated staging with existing release and custody evidence. Keep both selection controls off during the baseline comparison. |
| Production activation | **NO-GO.** The modeled flows increase lift and, in some cases, unique deliveries, but the recovery cost and avoidable repositioning are material. Repeated transfers degrade final delivery while increasing work. |
| Initial configuration | Keep the master feature, human selection, Staff Otto selection and recommendations off in production. For staging advisories use two discretionary transfers, 48 hours of warehouse dwell and a 24-hour deadline warning. Treat these as starting values for review. |

A repeated movement alert at the second discretionary transfer detects early cycling while preserving custody. A 48-hour dwell warning leaves time for the regional replay's ordinary multiday service. A 24-hour deadline warning gives dispatch another planning window while keeping unknown deadlines distinct from overdue freight. The thresholds are advisories and do not drive freight expiry.

## Evidence files

- [Matched replay results](matched-replays.jsonl) record each seed, scenario and horizon.
- [Performance measurements](benchmark.jsonl) use a mix of 90% retained and 10% active AWBs. [All-active measurements](benchmark-all-active.jsonl) stress larger operational queues.
- Run the focused acceptance with `python tools/run_tests.py discretionary_cargo`. Use `PAC_DC05_SCREENSHOTS` to capture the Chromium workflow.

## Commercial results

The 72 runs cover 30 and 90 days with seeds 17, 41 and 83. The model uses a fixed regional demand stream, base roster, shared PAC order generation, whole-AWB packing, reservation, arrival and commercial settlement. Recovery availability, discretionary choices and the specified constrained-shed and reduced-service stress vary by scenario. The fixed roster includes base positioning assumptions. These figures are corridor evidence and are not a forecast for the full production network.

Cells are means across the three seeds. Contribution is revenue less recorded flight operating costs, before separate pilot payroll. Each run reconciled modeled flight revenue and cost to the Finance ledger's operation records. The replay also checked that active AWB recognition did not exceed frozen commercial terms. Six additional runs used the unchanged upstream checkout. Generated and final-delivered freight, transported weight, unique deliveries, revenue, operating costs and pilot pay matched the disabled candidate exactly in every paired run. [Upstream baseline results](upstream-replays.jsonl)

| Scenario | 30-day final AWBs | 90-day final AWBs | 90-day transported lb | 90-day final lb | 90-day stranded AWBs | 90-day recovery flights | 90-day contribution |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline decisions | 119.0 | 354.0 | 1,792,507 | 1,792,507 | 0.0 | 0.0 | -1,714,429 |
| Enabled, no discretionary selections | 119.0 | 354.0 | 1,792,507 | 1,792,507 | 0.0 | 0.0 | -1,714,429 |
| Reliable human onward | 181.3 | 536.3 | 3,358,287 | 2,693,893 | 0.0 | 96.0 | -7,736,675 |
| Abandoned human onward plans | 153.7 | 462.3 | 2,999,337 | 2,334,943 | 4.0 | 49.7 | -4,760,095 |
| Limited recovery fleet | 94.3 | 329.7 | 2,308,327 | 1,643,933 | 5.0 | 15.7 | -3,006,398 |
| Mixed human and Staff | 174.0 | 519.0 | 3,276,630 | 2,612,237 | 0.7 | 79.0 | -6,593,136 |
| Repeated unnecessary transfers | 97.0 | 326.7 | 8,793,993 | 1,612,033 | 70.7 | 11.7 | -7,164,547 |
| Constrained sheds and schedules | 134.7 | 405.3 | 2,830,237 | 2,029,330 | 5.0 | 34.7 | -3,309,981 |
| Otto-only recovery | 174.0 | 519.0 | 3,276,630 | 2,612,237 | 0.7 | 79.0 | -6,593,136 |
| Human-only recovery | 174.0 | 519.0 | 3,276,630 | 2,612,237 | 0.7 | 79.0 | -6,593,136 |
| Competing claims | 174.0 | 519.0 | 3,276,630 | 2,612,237 | 0.7 | 79.0 | -6,593,136 |
| Recovery of ordinary freight | 184.7 | 536.0 | 2,684,297 | 2,684,297 | 0.0 | 69.0 | -6,125,429 |

The enabled run with no discretionary selections matched baseline generation, lift, unique final delivery, recognition and cost for every seed and horizon. The repeated-transfer case showed why cumulative transported weight is insufficient. The limited-recovery case also illustrates the operational consequence of losing onward lift. The raw results retain per-run warehouse pressure, expiry, utilization, payroll, recovery costs and the duration of the modeled order and rollover stage.

## Database measurements

These are local SQLite query-pair measurements collected while other regression tests shared the Cloud machine for filtered inventory summaries and the first page. The Python peak measures allocations traced during the query harness, excluding the SQLite page cache and OS memory. All cases made four statements per pair with zero writer transactions. Index bytes are allocated SQLite pages. The all-active fixtures are deliberately more concentrated than the mixed cases.

| Retained plus active AWBs | Mixed active rows | Mixed median | All-active median | Mixed added history bytes |
| ---: | ---: | ---: | ---: | ---: |
| 10,000 | 1,000 | 139.95 ms | 783.33 ms | 32,768 |
| 50,000 | 5,000 | 458.93 ms | 3,423.97 ms | 131,072 |
| 100,000 | 10,000 | 716.65 ms | 7,475.17 ms | 266,240 |

The 100,000 all-active case took a median 7.48 seconds for the query pair on the shared machine. This is a staging performance risk. Review expected concurrent report use and realistic station distributions before raising stock limits. Recommendations have a bounded shortlist and use existing processing cadence.

The fixed roster uses synthetic demand and tail availability. Browser acceptance and complete platform checks remain separate from this model.

## Browser comparison

- [Pilot loadsheet with DC-05 disabled](screenshots/loadsheet-before.png)
- [Pilot loadsheet with discretionary freight selected](screenshots/loadsheet-discretionary.png)
- [Pilot Freight Opportunities with recovery](screenshots/freight-opportunities-recovery.png)
- [Staff recovery workspace](screenshots/staff-recovery.png)
