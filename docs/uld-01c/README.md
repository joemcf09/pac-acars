# ULD-01C · Network-wide special handling and evidence-based consolidation

The [restriction inventory and catalogue audit](restriction-inventory.json) cover the PAC catalogue, authored themes, shorthand and fallback descriptions, supported handling codes, and independent packing restrictions. [Policy and operations](policy.md) defines the versioned evidence and the read-only historical assessment.

## What blocked the Taipei fixture

Native orders store both structured handling codes and generated handling instructions. A stored `CRT` instruction such as “CONTROLLED ROOM TEMPERATURE +15 TO +25 C.” could be treated as an unknown handling code. That alone could produce the generic verification message. Resolving it still left a separate blanket CRT restriction. The new reader recognizes exact generated instructions when the corresponding structured code is present. Conflicting instructions, unresolved DG markings, contradictory battery records and unknown codes still require evidence review.

The supplied production example gives 11 selected AWBs, 98,106 lb net freight, 10,059 lb tare, 108,165 lb gross payload and 38 of 39 occupied positions. For M09 it gives 2,690 lb net freight and 12.46 m³ remaining, alongside a CRT and classification warning. An authorized raw export of AWB 901-10114845 was unavailable. The reported figures are context and the exact combination of stored blockers remains unverified. The isolated fixture exercises an ordinary qualifying CRT pair, an unresolved DG-review case and a CRT package without qualified sharing evidence. Existing aircraft, deck, compartment, and payload limits apply. Upstream's current PAC7002 schedule lists B777F and B747-8F. The B747-400F route comparison uses an isolated packing fixture. The browser scenario uses the published B747-8F option.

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

[Targeted Chromium results](evidence/browser-targeted.txt)

## Staff acceptance checklist

- Open the pilot or Otto preliminary loadsheet for PAC7002. In the controlled qualified fixture, both CRT AWBs appear in one ULD.
- Select the occupied position and confirm the room-temperature group, assigned equipment, remaining physical limits and usable compatible weight and volume.
- Select an independently restricted shipment. Check the specific evidence, handling, custody or equipment reason. Confirm that the sticky loadsheet summary remains visible where designed.
- Repeat shared Staff navigation on desktop, tablet and mobile. Selecting or scrolling loaded details should issue zero new loadsheet calls.
- In Cargo Integrity, run the station handling review and verify that protected records retain their declarations. Use a consistent, authorized SQLite snapshot for the network export.

## Release status

The PR is a draft pending exact-head verification and matched operational acceptance. The SQLite exception accepted for #281 continues to apply to that historical decision. Compare ULD-01C on current upstream and record absolute and incremental outcomes separately. Shared SQLite remediation remains under [PAC-PERF and database modernization](https://github.com/joemcf09/pac-acars/issues/288).

### PAC Roadmap entry

**ULD-01C · Evidence-based special-handling compatibility.** Adds a versioned shared policy for Human and Otto dispatch, prospective native AWB evidence, position-level explanations, and a read-only network inventory assessment. The matched Taipei B747-400F fixture saves one position at unchanged accepted freight. Actual Taipei metadata still awaits an authorized export. Packing performance and operational acceptance are reported separately from the prior ULD-01B SQLite exception.
