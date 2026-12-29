# ULD-01A · ULD consolidation and packing efficiency

## Findings

PR #260 tried a source grouping as a single block in occupied ULDs. It considered splitting the grouping only when choosing empty positions. A release could run out of positions even when existing compatible ULDs had enough combined capacity for the remaining pieces. The same behavior was present in the shared packer used by Otto and human dispatch. Automatic selection also used the prior layout as a rejection bound after all positions were occupied. That bound is unsafe when a new trial can split or rearrange the previous load.

The shared packer now places whole pieces into compatible occupied ULDs before opening another position. It prefers same-destination positions, then existing mixed positions, then other compatible positions. It can compare up to three deterministic layouts of the same preliminary AWBs. The alternative packs the tightest suitable space first. A fallback maintains acceptance when that or destination preference would worsen the load. The packer conserves the net weight, measured cube, and piece totals of each source grouping, with the final part receiving the exact remainder. The AWB, its commercial destination, chargeable weight, movement history and settlement remain associated with the original shipment.

Documented PAC legacy orders with measured cube and ordinary handling now qualify on the same basis as newer warehouse stock. Unknown legacy handling stays separate. With unified warehouse dispatch enabled, single-sector unscheduled commercial releases use the shared packer. Empty positioning and the existing multi-sector positioning custody flow retain their handling. Frozen human bookings keep their physical loads on OFP changes. Technical continuations restore the recorded ULDs and NOTOC evidence.

## E-commerce and DG exposure

The legacy keyword catalogue assigned the ID8000 template to plain e-commerce descriptions, online orders and any matched use of “cross-border.” The generator created an RMD code and NOTOC line on every unit for which it chose that template. The profile-based e-commerce generator already used ECC without a DG template. The keyword generator now does the same for ordinary e-commerce and leaves other commodity-specific DG rules intact. ID8000 and RMD remain supported for recorded freight. A shipment-wide special-handling marking remains controlling when the records lack evidence that would justify releasing part of the shipment as ordinary freight.

An offline scan of the 1,078 tracked scheduled route descriptions at upstream `ef75663` found 46 pools (4.27%) that could generate ID8000. All 46 exposed the same generated commodity, E-commerce parcels. The updated keyword catalogue yields zero ID8000 matches on those route descriptions. These counts measure generation exposure by route origin. They do not measure shipment prevalence.

| Origin region | Before / scheduled routes | Origins with prior exposure |
| --- | ---: | --- |
| North America | 22 / 364 | PANC 3, KJFK 2, plus one each at KBOS, KDFW, KDEN, KEWR, KIAH, KLAX, KMIA, KOAK, KONT, KORD, KPHX, KRFD, KSEA, KAFW, KATL, CYHM, CYVR |
| Europe | 14 / 223 | EBLG 7, EDDP 2, plus one each at EDDK, EGSS, EGNX, EPKT, LFPG |
| Asia | 8 / 157 | VHHH 2, plus one each at UAAA, ZGGG, ZGSZ, ZHEC, ZSHC, ZSPD |
| Middle East | 2 / 71 | LTFM 1, OMDW 1 |
| Oceania, South America, Africa | 0 / 263 | — |

No authorized production diagnostic copy was available. `python tools/audit_uld_classification.py /path/to/authorized-copy.sqlite` reports recorded ID8000 and RMD counts by commodity, origin, current station, origin and commodity, and origin region. It counts ECC without recorded DG and other recorded DG separately. Its results establish prevalence of saved markings. Commodity labels and markings alone do not establish which historic shipments were misclassified.

## Isolated verification

### PAC7005 · ZSPD to PANC · N107PC, B744F

A production-shaped reconstruction matches the supplied load aggregates of 10 AWBs, 465 pieces, 94,849 lb net freight, 304.5 m³, and an allowance of 237,800 lb. The initial load also matches 39 positions and 10,324 lb tare. M10 is a PMC with 19 ECC/RMD parcels, 3,260 lb net freight, 11,475 lb weight margin, and 7.17 m³ free. The reconstruction includes synthetic historical e-commerce bookings generated under the prior rule, ordinary general cargo, documented consumer commodity DG and flammable paint. The known production inputs are the supplied aggregates and M10 details. All other source-group and commercial inputs are synthetic.

| Replay | AWBs | Positions | Tare, lb | Loaded, lb | Payload used | Aircraft cube used | Estimated operating contribution |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Historical markings, complete-group first fit | 10 | 39 | 10,324 | 105,173 | 44.23% | 45.87% | $14,044 |
| Historical markings, partial fill | 10 | 37 | 9,794 | 104,643 | 44.00% | 45.87% | $14,044 |
| Corrected generation, complete-group first fit | 10 | 25 | 6,614 | 101,463 | 42.67% | 45.87% | $14,044 |
| Corrected generation and partial fill | 10 | 23 | 6,084 | 100,933 | 42.44% | 45.87% | $14,044 |
| Corrected generation and bounded best fit | 10 | 23 | 6,084 | 100,933 | 42.44% | 45.87% | $14,044 |

Mean occupied-position cube utilization increased from 47.74% to 71.91%. Mean occupied-position gross weight utilization increased from 24.12% to 29.26%. The estimate uses the same accepted AWBs, planned burn and rates in each trial. No contribution uplift was modeled. In one local run the median preliminary API time across three requests per case ranged from about 14 to 28 ms.

In a separate 640-candidate B748F warehouse replay, the original calibrated packer accepted 92 AWBs and 214,197 lb. The updated packer accepted 94 AWBs and 220,133 lb. Both used 48 positions. Median automatic-allocation CPU time on the same machine increased from about 0.60 to 1.55 seconds. Checking all feasible prefix layouts cut the initial partial-fill implementation's 13.43 seconds and selected exactly the same AWBs as exhaustive trials.

### KLAX fixture and fleet checks

The controlled KJFK–KLAX lane used five general cargo AWBs including two native legacy records. Manual first-fit position counts as AWBs were selected were 1, 2, 3, 3, 3. Partial filling and bounded best fit used 1, 2, 2, 2, 2. Human automatic, human manual, Otto automatic, Otto manual and the direct unscheduled commercial release agreed on the physical allocation. The preview, reviewed Otto release and stored release agreed. The human booking kept the preliminary ULD identities and positions and retained them on an OFP amendment. A separate mixed-destination B763F case used five positions with either first fit or partial fill and four with the bounded comparison.

Weight-limited and volume-limited cases run on all 13 configured types. They verify whole-piece splits, exact commercial quantities, compartment and equipment caps, and protection of DG. Existing rotation and lifecycle tests cover technical stops, NOTOC evidence, booking custody, commercial arrival and settlement.

Run the isolated comparisons with `PAC_ULD_01A_REPORT=/path/to/report.json python tools/run_tests.py --no-ui uld_01a`. The report contains the six matched Shanghai replay cases and KLAX position counts.

## PAC Roadmap

**ULD-01A · ULD Consolidation and Packing Efficiency.** Shared whole-piece packing, prospective parcel classification correction, and Otto position visibility implemented. Attach the ULD-01A PR and the matched replay evidence. Production snapshot prevalence and matched departure verification are pending an authorized diagnostic copy. Both available GitHub credentials returned a Projects permission error when querying the [private PAC Roadmap](https://github.com/users/thunder175/projects/2).
