# ULD-01C · Network-wide special handling and evidence-based consolidation

The [restriction inventory and catalogue audit](restriction-inventory.json) cover the PAC catalogue, authored themes, shorthand and fallback descriptions, supported handling codes, and independent packing restrictions. [Policy and operations](policy.md) defines the versioned evidence and the read-only historical assessment.

## What blocked the Taipei fixture

Native orders store both structured handling codes and generated handling instructions. A stored `CRT` instruction such as “CONTROLLED ROOM TEMPERATURE +15 TO +25 C.” could be treated as an unknown handling code. That alone could produce the generic verification message. Resolving it still left a separate blanket CRT restriction. The new reader recognizes exact generated instructions when the corresponding structured code is present. Conflicting instructions, unresolved DG markings, contradictory battery records and unknown codes still require evidence review.

The supplied production example gives 11 selected AWBs, 98,106 lb net freight, 10,059 lb tare, 108,165 lb gross payload and 38 of 39 occupied positions. For M09 it gives 2,690 lb net freight and 12.46 m³ remaining, alongside a CRT and classification warning. An authorized raw export of the reported AWB was unavailable. The reported figures are context and the exact combination of stored blockers remains unverified. The isolated fixture exercises an ordinary qualifying CRT pair, an unresolved DG-review case and a CRT package without qualified sharing evidence. Existing aircraft, deck, compartment, and payload limits apply. Upstream's current PAC7002 schedule lists B777F and B747-8F. The B747-400F route comparison uses an isolated packing fixture. The browser scenario uses the published B747-8F option.

## Matched route fixtures

Both arms use the same synthetic orders. The upstream baseline is `a944e8c4941453eb2351a915d5d4b8899dfeb55e`, including the squash merge of #281 at `0125140d319e53a621aad9de0157ed15b88604c4`. The [upstream](evidence/routes-main.json) and [candidate](evidence/routes-candidate.json) files include eligible and selected AWBs, rejected trials, exact allocation positions and limits, main and lower counts, payload and cube utilization, usable compatible space, tare, and NOTOC. Manual preliminary and final position allocations agree in each fixture.

| Fixture | Aircraft | AWBs before and after | Occupied positions before → after | Tare before → after |
| --- | --- | ---: | ---: | ---: |
| RCTP–PANC | B747-400F | 5 | 5 → 4 | 1,314 → 1,049 lb |
| VHHH–PANC | B747-8F | 5 | 5 → 4 | 1,325 → 1,060 lb |
| ZSPD–PANC | B747-8F | 5 | 5 → 4 | 1,325 → 1,060 lb |
| RJAA–PANC | B777F | 4 | 3 → 2 | 795 → 530 lb |
| LIMC–KJFK | B777F | 5 | 5 → 3 | 1,325 → 1,198 lb |
| PHNL–KLAX | B777F | 6 | 6 → 4 | 1,590 → 1,060 lb |
| PANC–KORD | B747-400F | 5 | 5 → 4 | 1,314 → 1,049 lb |
| KCVG–KMIA | B737-800BCF | 4 | 4 → 3 | 2,000 → 1,500 lb |
| KJFK–KCVG | B767-300F | 4 | 4 → 2 | 1,016 → 508 lb |

The same two CRT orders share one position at the common unload point in the Taipei candidate. Review cargo and incompatible freight retain separate handling. New evidence is attached to eligible simulated stock after existing physical admission and commercial checks. The stock credit feasibility check preserves the upstream sizing and admission envelope.

| Browser inspector | Upstream | ULD-01C |
| --- | --- | --- |
| Human | [Before](evidence/human-rctp-before.png) | [After](evidence/human-rctp-after.png) |
| Otto desktop | [Before](evidence/otto-rctp-before.png) | [After](evidence/otto-rctp-after.png) |
| Otto mobile | [Before](evidence/otto-rctp-mobile-before.png) | [After](evidence/otto-rctp-mobile-after.png) |

[Targeted Chromium results](evidence/browser-targeted.txt) · [Final inspector retest](evidence/browser-final.txt)

## Inventory, custody and financial verification

The [synthetic network inventory output](evidence/inventory-synthetic.jsonl) contains a native legacy CRT correction candidate, an external DG shipment, unverified chilled produce and a protected reservation. The read-only exporter left the fixture database byte-for-byte unchanged. No historical correction is authorized by this assessment. An authorized production export and dry-run review remain necessary for an operational correction.

The targeted suites cover all 13 modeled aircraft with conditional packing trials, the existing 26-case allocator differential, and frozen loads and financial fields. The legacy frozen oracle permits only the new, explicitly checked Staff explanations. The [targeted lifecycle suite](evidence/targeted-lifecycle.txt) and [concurrent interline suite](evidence/targeted-interline-policy.txt) cover preliminary/final consistency, whole-AWB custody, protected transfer and release, retryable Bridge failures, and replay-safe settlement. The Human and Otto controlled-CRT settlement paths match the original baseline economics in the test fixture. In the technical-stop fixture the identical loaded ULDs stayed aboard, the first landing recognized zero freight, and final delivery recognized the outstanding cents once. The fixture Treasury bridge difference was **$0.00**. [Recorded settlement and Treasury results](evidence/treasury.json)

## Package, upgrade and rollback

The normal server ZIP builder compiled and packaged clean Git snapshots from upstream and the candidate implementation. The candidate package contains the versioned compatibility module. Nineteen loopback release checks passed. They exercised startup, upgrade, restart, automatic rollback and manual rollback. The logical digest of the seeded historical PIREP, booking, committed ULD, reservation, checkpoint, interline handoff and feature overrides matched through every transition. The targeted worker, queue, stocking and ACARS recovery suite also passed all six files. [Package hashes and lifecycle log](evidence/package-lifecycle.txt) · [Worker recovery](evidence/worker-recovery.txt) · [Upgrade and rollback procedure](policy.md#upgrade-and-guarded-rollback)

## Staff acceptance checklist

- Open the pilot or Otto preliminary loadsheet for PAC7002. In the controlled qualified fixture, both CRT AWBs appear in one ULD.
- Select the occupied position and confirm the room-temperature group, assigned equipment, remaining physical limits and usable compatible weight and volume.
- Select an independently restricted shipment. Check the specific evidence, handling, custody or equipment reason. Confirm that the sticky loadsheet summary remains visible where designed.
- Repeat shared Staff navigation on desktop, tablet and mobile. Selecting or scrolling loaded details should issue zero new loadsheet calls.
- In Cargo Integrity, run the station handling review and verify that protected records retain their declarations. Use a consistent, authorized SQLite snapshot for the network export.

## Release status

The PR remains a draft. The [ULD-01C.1 optimization addendum](optimization.md) records the follow-up decision and revised measurements. The [original packing and operational report](performance.md) records measured failures of both the 10% incremental latency margin and the 8.56 s absolute writer-hold gate. Both original arms completed the three 30-minute windows and reserved 47 reviewed Otto AWBs. Peak stock writer hold was 31.90 s on upstream and 36.37 s on the original ULD-01C. Durable checkpoints matched their bookings and both arms finished without duplicate AWBs or outstanding Human test bookings. The SQLite exception accepted for #281 applies to that historical decision. Shared SQLite remediation remains under [PAC-PERF and database modernization](https://github.com/joemcf09/pac-acars/issues/288). The PR description links the hosted checks on the exact final head.

| Acceptance area | Recommendation | Basis |
| --- | --- | --- |
| Commodity classification | GO | Prospective catalogue evidence and the parser are verified in controlled fixtures. |
| Special-handling compatibility | GO | Independent policy and equipment guards passed. |
| Packing efficiency | CONDITIONAL GO | All nine route fixtures preserve selected AWBs and save positions. The broad mixed runs have documented AWB and load-quality tradeoffs. |
| Aircraft limit compliance | GO | Calibrated constraints, frozen reference and all-aircraft differential checks passed. |
| Human and Otto consistency | GO | Manual, automatic, browser and authoritative loadsheets use the same policy. |
| Interline custody integrity | GO | Native handoff, protected custody, transfer and retry controls passed. |
| Financial reconciliation | GO | The controlled Treasury reconciliation difference was $0.00. |
| Historical inventory correction | NO-GO | Historical changes require primary evidence, a dry run and separate owner approval. |
| Incremental packing performance | NO-GO | Repeated temperature, special-handling and interline cases missed the 10% margin. |
| Concurrent operational performance | NO-GO | The normal, repeated overflow and sustained pairs show relative service regressions on the candidate. |
| Absolute production performance | NO-GO | Both arms exceeded the 8.56 s writer-hold ceiling in the 640-AWB overflow and sustained cases. |
| Technical merge readiness | NO-GO | Required performance gates remain unmet. |
| Owner staging | NO-GO | Review the measured tradeoffs, pending representative-host evidence and production Taipei export. |
| Production deployment | NO-GO | Owner approval and performance acceptance are outstanding. |

### PAC Roadmap entry

**ULD-01C · Draft with performance gates outstanding.** Adds a versioned shared policy for Human and Otto dispatch, prospective native AWB evidence, position-level explanations and a read-only network inventory assessment. The matched Taipei B747-400F fixture saves one position at unchanged accepted freight. Actual Taipei metadata still awaits an authorized export. Both arms completed the sustained workload and passed terminal inventory and checkpoint reconciliation. Packing and concurrent latency missed the incremental target, and both arms exceeded the absolute writer-hold ceiling. Continue shared contention work through #288 and keep the ULD-01C-specific packing and overlapping-request regression open in #292.
