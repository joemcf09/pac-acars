# DC-04I/J final investigation and staging decision

**NO-GO for merging or activating the combined production change.** The authorized production snapshot and matching configuration were unavailable. The representative simulation continues to show a dedicated Pacific operating loss with every loading policy. Draft #248 remains the review vehicle. The [DC-04K diagnostic export](../dc-04k/diagnostic-snapshots.md) gives an authorized owner a way to produce a cargo audit snapshot after the export itself has been accepted on an isolated staging instance.

## Custody and PAC1002 evidence

An isolated eight-AWB fixture exercised all seven stations. The four existing inventory, manifest, integrity and schema utilities ran on a read-only baseline. The baseline checksum matched before and after the repair trials. An exact retry of the signed approval replayed its recorded result. The expired LIMC hold and the proven cancelled HAAB transfer recovered successfully in the working copy. The current KONT hold, unmatched KSJC owner, pending EDDP arrival, EGKK partner obligation and YBBN retained aircraft load kept their recorded custody. No accounting or shipment quantities changed. These are synthetic outcomes and identify zero verified production repairs.

| Synthetic station | Physical lb | Available lb before → after | Admission used lb | Headroom lb |
| --- | ---: | ---: | ---: | ---: |
| LIMC | 82,598 | 82,598 → 82,598 | 82,598 | 427,402 |
| HAAB | 41,299 | 0 → 41,299 | 41,299 | 171,201 |
| KONT | 41,299 | 0 → 0 | 41,299 | 171,201 |
| KSJC | 41,299 | 0 → 0 | 41,299 | 171,201 |
| EDDP | 41,299 | 0 → 0 | 41,299 | 171,201 |
| EGKK | 41,299 | 0 → 0 | 41,299 | 171,201 |
| YBBN | 0 | 0 → 0 | 41,299 | 171,201 |

The LIMC claim was already expired for availability purposes. Clearing its stored marker did not create lift or headroom. YBBN conservatively protects shed capacity even though the freight is proven aboard at the technical stop. KSJC demonstrates why an unmatched owner is insufficient proof for a repair. Of eight sampled records the manifest audit reported five affected, comprising two repairable and three protected. The export also reproduced five affected records on the sanitized database.

The individually reported PAC1002 exclusions remain unresolved. The retained report described one 11,326 lb KAFW offer, 16 exclusions and approximately 111,000 lb of room. The checked-in route and parity fixture reproduce the inferred KCVG–KONT–KAFW detour failing the route-progress test. They cannot identify the actual 16 AWBs or attribute their rejections to that single rule. Ask for the preliminary offer list and reasons, release time and revision, matching booking or flight, and the then-effective connectivity snapshot. A later accepted manifest provides the carried subset. [PAC1002 and custody evidence](audit.md)

## Matched commercial replay with maintenance return

Five runs use the checked-in representative Basic and dated-service roster and the one-daily Scenario B trunk from VHHH via PANC to KCVG and back. This is a current-code test timetable with fixture availability. PAC's live timetable and crew roster were unavailable. Each arm runs 45 stocking days and two runout days with the same seed, configuration, cost assumptions and loading eligibility within its pair. Admissions respond to actual queue and custody changes, so matching seeds does not freeze the admitted shipment set. The comparison changes the automatic packing order and uses the same whole-AWB, performance, geometric loading and custody checks.

The replay exercised the existing A-check grounding and write-up clearance at VHHH, the modeled home base with line capability. Each of the two tails completed its first A-check after four modeled hours. The fixture cleared no aircraft at a technical stop or while an active rotation owned the tail. Every arm dispatched 45 departures and completed 180 sectors. These checks assume base maintenance capacity, approved completion when due and no unplanned findings. They retain the existing legacy maintenance accounting and test a staffing assumption rather than an actual maintenance work order or invoice.

| Seed and order | Admitted lb | Delivered lb | Late delivered lb | Expired lb | Expired before first VHHH uplift lb | Dedicated direct contribution |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 231 candidate | 7,112,447 | 3,188,920 | 41,497 | 3,503,521 | 2,964,411 | −$3,110,849 |
| 231 confirmed direct first | 7,344,768 | 3,905,719 | 510 | 2,985,476 | 2,970,932 | −$2,014,048 |
| 231 earliest due first | 5,614,728 | 2,881,923 | 2,400,139 | 2,502,091 | 1,832,793 | −$1,685,803 |
| 946 candidate | 6,820,263 | 3,190,034 | 23,885 | 3,232,417 | 2,761,292 | −$2,677,198 |
| 946 confirmed direct first | 7,209,321 | 3,928,964 | 700 | 2,836,836 | 2,836,096 | −$2,277,196 |

The candidate protects promises that can still make the commercial unload window. For a forwarded AWB, unloading on time does not prove that the onward delivery can meet its promise. The confirmed-direct alternative prioritizes verifiably timely direct delivery, then considers other eligible freight by earliest due time with the same packing loop. It improved delivered weight by 716,799 and 738,930 lb and lowered late delivery in both pairs. Most of the expiry reduction came after origin uplift. Origin expiry was still slightly higher on seed 231 and rose by roughly 75,000 lb on seed 946. The earliest-due-only arm reduced origin expiry but delivered 2.40M lb late. It is unsuitable as the default service policy. Its lower total admitted weight also reflects the resulting change in warehouse and queue pressure.

Average outbound weight utilization was about 35–36% and volume utilization about 32–33%. At least 38 of 45 releases in every arm had both unselected eligible weight and at least 10,000 lb of nominal room. That combination identifies a packing and assortment question. It does not prove those AWBs would fit the remaining deck slots or hold volume. The existing packing loop tries remaining legal AWBs after the protected group. Next compare compatible position usage and onward opportunities before trying another scoring policy. The [original 32-day results](verification.md) establish that the previous candidate traded lower late delivery for higher origin expiry and lower total delivery on the old roster.

## Pacific reverse economics

| Seed and order | Average PANC–VHHH payload lb | Empty returns | Realized return revenue per lb | Additional lb per return required for direct rotation break-even |
| --- | ---: | ---: | ---: | ---: |
| 231 candidate | 11,955 | 8 | $2.16 | 31,964 |
| 231 confirmed direct first | 13,438 | 5 | $2.15 | 20,844 |
| 231 earliest due first | 13,167 | 14 | $2.15 | 17,440 |
| 946 candidate | 11,271 | 7 | $2.12 | 28,037 |
| 946 confirmed direct first | 12,120 | 11 | $2.15 | 23,491 |

The sensitivity applies the observed Pacific return yield only to the unmet contribution across the complete dedicated cycle, with other sector results and costs held fixed. It is a minimum payload sensitivity because incremental handling and a different cargo mix may add costs or change yield. No arm recovered its direct operating expenses. Fully allocated losses ranged from $7.56M to $8.98M, and each fixture recorded $4.56M of lease cash separately. All treasury bridges reconciled. Retained prior departure observations showed limited Hong Kong-final waiting supply, so there is no evidence of a hidden return queue large enough to support these requirements. [Prior reverse custody observations](evidence/reverse-scenario-B-231.json)

Run a pair from the same code and reference data by varying `--priority candidate` and `--priority confirmed-direct` with `--scenario B --seed 231 --days 45 --return-to-service --output <fresh-file>`. Repeat with seed 946. Seed 231 used one additional `--priority earliest-due` sensitivity. Reference data for the tested control and scenario are in the replay tools.

## Workers and activation

A real-clock local isolated process used the normal maintenance and Otto workers. At 132 seconds, the maintenance heartbeat age was 131.94 seconds and its state was still waiting. At 310 seconds, the maintenance worker had completed its second check and Otto its 21st. A separate process restart retained the persisted stock clock and resumed the two worker cadences. External worker routes were disabled. The regression suite also covers simulated SQLite contention, a concurrent ACARS checkpoint write, atomic rollback and no duplicate settlement. Production-sized staging intervals, contention and recovery remain to be observed on an authorized environment. [Worker assessment](../dc-04j/background-workers.md)

Current Feature Management exposes Unified Persistent Cargo, the schedule-independent demand revision, commodity assortment and calibrated tariffs independently. These controls do not isolate the DC-04I shared through uplift, new transit promise calculation and automatic release ordering. Those changes run through active Unified code, and turning Unified off would also change underlying cargo workflows and disable Otto's operational rotation use. Existing contract/custody protections and diagnostics have different responsibilities from load policy.

If the owner wants a staged split, review a dedicated default-off policy for shared uplift and newly issued transit promises and a separate default-off control for the automatic ordering alternative. Keep custody, manifest, authorization, station inventory and worker health protections independent. Treat stricter inferred routing and its operational effect as an explicit owner decision and test whichever policy is selected against existing legal routes. Freeze accepted promises and active manifests across the switch. Before recommending activation, prove the flag-off behavior on a production-shaped replay, validate release parity against retained PAC1002 records where available, and require production staging evidence. This PR does not activate those policies on a live instance.

Upstream main includes SOC-ROT-01 / OTTO-ROT-01 (#247) and OTTO-LOAD-01 (#250). The combined draft preserves the merged Otto loadsheet and packing checks and supplies the planned commercial arrival to the shared cargo ordering in both the estimate and release. The comparison above records the original five replay arms. The PR verification records the matched Scenario B check after the Otto loadsheet integration. In-scope work and evidence remain in draft PR #248. The private Roadmap is inaccessible from the connected account. Proposed status is staging acceptance pending for DC-04I/J, DC-04K export available for owner staging review, and production commercial activation held.
