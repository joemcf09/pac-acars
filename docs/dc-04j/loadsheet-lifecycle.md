# Final loadsheet, settlement and destination verification

## Position evidence

Human and Otto loadsheets report occupied positions separately from modeled constraints. A full deck with a potentially shareable ULD can show “All positions occupied — compatible space may remain.” Exact payload and cube ceilings retain their own messages. An unsuccessful manual packing request reports the existing reason and affected AWB. Otto labels the previous valid preview while the current selection is unresolved. Historical positions without a calibrated limit display the unknown margin as unavailable.

The position inspector shows the assigned position's gross limit and usable contour, net freight, equipment tare, loaded weight, cube, remaining margins, and utilization. Selecting or removing an AWB refreshes the open position from the returned manifest. The unload point is taken from the commercial sector or rotation, so Anchorage does not appear as the unload point on a through rotation. The individual AWBs still show their final destinations.

Desktop and mobile Chromium covered a one-position slice of the actual 747-400F M02 envelope. Three 2,000 lb AWBs occupied the only position. Net 6,000 lb plus 265 lb of tare left 8,735 lb in that position and 3.7 m³ of its 18.7 m³ usable cube. Removing an AWB refreshed the inspector to 4,265 lb loaded and 8.7 m³ remaining. Adding a fourth 5 m³ consignment to the original load failed whole-AWB fit with the engine's position-envelope reason even though unused aircraft weight and volume remained. The separate Otto dense fixture preserved the distinction between 99% utilization and an actual aircraft cube rejection.

## MD-11F ACARS, PIREP and settlement

The original Human manual selection path dropped the warehouse record's provenance before packing. That made the fixed 10-AWB MD-11F fixture use all 36 positions even with the combined packer. Manual selections now pass the same provenance as automatic selections. The packer's custody restrictions and compatibility checks continue to apply.

The RKSI–PANC fixture uses 83,220 lb of freight and 37,748.001923 kg of accepted chargeable weight. The consolidated load adds 3,445 lb of removable ULD tare and plans **86,665 lb** of loaded payload. Legacy packing plans 83,220 lb under its historical tare model. Human and Otto both rejected a net-only OFP for the new load. The Windows and Linux hello responses expose the same physical figures. Older cockpit loaders receive gross position weights in the existing fields on new manifests. The canonical release and historical manifest records keep their original weight semantics. Both packaged clients share the tested cockpit renderer and recorder. A simulated preflight ZFW difference corresponding to omitted tare produced an advisory. The matching gross ZFW cleared it.

| Direct RKSI–PANC case | Accepted AWB ledger | Posted flight revenue | Recorded operating cost | Contribution |
|---|---:|---:|---:|---:|
| Human, each of the matched legacy and consolidated flights | $128,101.60 | $128,102 | $108,416 | $19,686 |
| Otto, each of the matched legacy and consolidated flights | $128,101.60 | $128,102 | $120,747 | $7,355 |

Each Human flight credited $226.90 in flight pay, $984.30 in profit share and $140.00 in skill bonuses, for **$1,351.20**. Both pilot-career records used 83,220 lb as transported cargo. Staff cargo productivity and Otto flight history also used the freight weight rather than the equipment tare. ACARS and the PIREP load factor used gross payload for load control. The frozen AWB records retained their chargeable weight and price. Retry attempts produced no extra wallet or AWB charges. The equipment-only test incurred operating expenses and recognized $0 freight revenue.

The RKSI–PANC–KCVG test kept the same 13 physical ULDs aboard in their original positions across the technical stop. The first sector posted $0 in freight revenue. Upon final delivery, the second recognized $223,664.46 across the original AWBs. Its flight row reported $223,664 at the existing whole-dollar precision. The matched flights, the equipment-only movement and the technical rotation together moved the isolated treasury from $100,000,000.00 to $99,920,328.40. The bridge difference was $0.00. [Detailed ledger and cost evidence](uld-lifecycle.json).

## Destination-aware packing

Acceptance order and commercial unloading eligibility come from the existing release workflow. At each compatible open position the builder prefers an existing ULD that already contains the final destination, then a compatible mixed unit, then any other compatible open unit. It opens a position only if a current unit cannot take the group. If a destination choice leads to a later packing failure or a competing layout, the same builder can try the previous first-fit order. It preserves the first-fit load if grouping would need more positions or more tare. A tested cube-fragmentation case would have needed three ULDs with the preference alone and kept two after this check.

The paired releases each had four acceptable 700 lb AWBs. Domestic and point-to-point trials also offered a fifth AWB with an incompatible verified dimension. Both arms rejected it with the same position-envelope reason. Across every paired case, the two formerly mixed ULDs became two single-destination ULDs with the same AWBs, dispatch weights and estimated sector contribution.

| Route | Equipment | Onward market | Gross payload | Mean occupied weight / cube | First-fit / destination-aware Human preview CPU |
|---|---|---|---:|---:|---:|
| KCVG–KONT | B738F | KAFW | 3,800 lb | 26.50% / 85% | 86.71 / 92.55 ms |
| KCVG–KONT | B752F | KAFW | 3,308 lb | 20.68% / 85% | 102.16 / 106.95 ms |
| KCVG–KONT | B763F | KAFW | 3,308 lb | 13.78% / 85% | 97.89 / 104.34 ms |
| KCVG–KSDF | B738F | KDEN | 3,800 lb | 26.50% / 85% | 60.56 / 61.11 ms |
| KAFW–KONT | MD11F | KCVG | 3,330 lb | 12.81% / 85% | 53.35 / 55.26 ms |
| RKSI–PANC | MD11F | KCVG | 3,330 lb | 12.81% / 85% | 61.72 / 78.11 ms |
| PANC–VHHH | B77F | RKSI | 3,330 lb | 11.10% / 85% | 139.65 / 116.20 ms |

Times are medians of five end-to-end preview CPU samples, including local application and eligibility work. Human automatic allocation, Human manual selection and Otto dispatch returned the same positions and AWB contents. KCVG–KSDF was added only to the isolated fixture. The return market comparison used a real release preview on the modeled schedule.

Both VHHH–PANC–KCVG and VHHH–PANC–KLAX pairs also went from two mixed to two single-destination ULDs with 2,800 lb freight, 3,330 lb gross, and 11.10% weight and 85% cube use across occupied positions. The candidate completed both rotations and separate KCLT and KORD feeder flights. Each through load retained its exact position assignments, identities and contents at Anchorage. The technical sectors recognized $0. The commercial gateway unloaded the freight, local AWBs closed there, and two individual onward AWBs per rotation entered warehouse custody and went out on feeders under the same identities. The full AWB ledgers reconciled to $38,611.18 via KCVG and $35,526.61 via KLAX. Each commercially flown interval was recognized once. The light complete chains lost $245,855 and $261,509 on recorded flight figures. [Matched metrics and actual sector records](uld-destinations.json).

The [90-day network replay](network-replay.md) predates the final destination preference. The targeted cases found no material change in selected weight, occupied positions, costs, or contribution. No new 90-day comparison was run for this follow-up.

## Reproduce

```bash
PAC_ULD_LIFECYCLE_REPORT=/path/to/uld-lifecycle.json \
PAC_ULD_DESTINATION_REPORT=/path/to/uld-destinations.json \
python tools/run_tests.py --no-ui uld_lifecycle uld_destinations uld_buildup
python tools/run_tests.py --ui-only uld_buildup otto_loadsheet acars_app
```
