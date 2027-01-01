# ULD-01B.1 Narita warehouse and loading audit

## Evidence and disposition

The RJAA–PANC comparison uses a deterministic, mixed warehouse fixture on PAC7004 with the B777F model and the upstream ULD-01B packer. The owner-authorized archive provided for PAC7005 is a Cargo Integrity version 1 export. An authorized version 2 export covering the Narita event was unavailable. RJAA warehouse prevalence, the reported flight's actual AWBs, custody, source groups, equipment and rejection reasons remain unverified. The fixture results below apply only to the fixture.

Three generation defects were confirmed from the source templates. Their corrections apply anywhere PAC uses those templates.

| Generated cargo | Upstream rule | Revised rule |
| --- | --- | --- |
| Generic automotive components, wiring harnesses and control units | Added UN2794 and RCM for wet acid batteries | Ordinary GEN. Explicit wet acid battery cargo still generates UN2794 and RCM. Ambiguous automotive batteries require DG review. |
| Themed ordinary e-commerce parcels in poly bags and cartons | Added ID8000 and RMD to the carton group | Ordinary ECC. The ID8000 template and recorded declarations remain available for genuinely declared consumer commodities. |
| Generic power-bank descriptions in the legacy pool | Used UN3481 batteries contained in equipment, with both ELI and RLI | DGR review and VAL precautions. The simulation keeps dedicated positions and prompts for classification and declaration before departure. IATA identifies lithium-ion power banks as standalone batteries, with additional conditions that the generic description does not supply. |

References for the classifications are [49 CFR 172.101](https://www.ecfr.gov/current/title-49/subtitle-B/chapter-I/subchapter-C/part-172/subpart-B/section-172.101), [IATA ID8000 examples](https://www.iata.org/contentassets/b08040a138dc4442a4f066e6fb99fe2a/dgr-66-addendum-1---en.pdf#page=12) and [IATA Battery Guidance, question D.02](https://www.iata.org/contentassets/05e6d8742b0047259bf3a700bc9d42b9/lithium-battery-guidance-document.pdf#page=21).

The audit also found broad electronics descriptions and some authored battery themes that can carry both ELI and RLI. Those combinations need specific equipment, packing instruction and source evidence. No compatibility expansion is justified by that combination. The existing historical stock, declared goods, NOTOCs, committed manifests and settlement records are outside the scope of these prospective template changes.

## Reading station evidence

Run [the read-only audit](../../tools/audit_station_uld.py) on the owner-authorized diagnostic ZIP in a private workspace. Its output includes AWBs.

```sh
umask 077
python tools/audit_station_uld.py /private/cargo-integrity.zip --station RJAA --destination PANC > rjaa-inventory.json
```

The report reconciles AWB rows with the station ledger and counts confirmed on-hand cargo separately using booking, tracking and warehouse custody evidence. It includes reservations, active holds, transfers, Interline custody, protected equipment, empty equipment, and records whose station or custody remains unresolved. The route screen shows direct, onward and alternate recorded export paths. Confirm live road, partner, booking and dispatch acceptance separately. Per-AWB evidence includes commodity and catalogue, pieces, net weight, chargeable weight, cube, documentary and verified dimensions, packaging, security, onward movement, and each source group's handling marks, structured DG and first controlling consolidation restriction. The report counts on-hand SHC combinations, including missing values. It treats historical RCM and ECC/RMD template matches as candidates for review, pending independent provenance.

New v2 exports can retain exact, allowlisted PAC commodity and shipper packaging labels plus numeric documentary dimensions. Customer text stays redacted. Existing exports can have incomplete fields, even at version 2.

### Packaging and handling

| Evidence | Consolidation treatment |
| --- | --- |
| Cartons, crates, stillages, ordinary shipper pallets or a sealed mail bag described on the AWB | Assess actual warehouse repackability, measured cube and custody. Shipper packaging labels alone confer no equipment protection. |
| Repackable groups carrying GEN, ECC, MAL, COU, or AOG as a priority | Eligible subject to commercial unload, onward custody, piece fit and residual limits. Compatible groups can have different codes. |
| Prebuilt or sealed ULDs, dedicated and active-temperature equipment | Keep equipment identity and custody. Identical SHCs provide no permission to break down protected equipment. |
| HEA, BIG, temperature, valuable and special cargo | Dedicated under existing policy. The fixture includes PIL/CRT and VAL/CRT, a sealed mail ULD and BIG tooling. Product labels alone cannot establish compatibility. |
| Declared DG, DG marks or uncertain combinations | Preserve declarations and segregation controls. The fixture includes UN2794/RCM, genuine ID8000/ECC/RMD, DGR/VAL and ECC/ELI requiring review. |
| Individually verified piece geometry and indivisible freight | Perform an individual fit check in a separate ULD. A small measured part can fit a lower-deck envelope while remaining dedicated. Shared verified pieces would require reliable arrangement, clearance and stacking evidence. |
| Empty repositioning equipment | New simulated lots record one dedicated handling unit with the existing weight and cube allowance. Historical lot records preserve their piece counts. The documentation no longer describes the packing as a verified stack, and the model gives no nesting capacity credit. |

A generic carton or stillage can be tendered on warehouse packaging. Aircraft ULDs are separate equipment with handling and restraint requirements. References include [IATA ULD operations](https://www.iata.org/en/programs/cargo/cargo-operations/unit-load-devices/), [IATA shipper-built ULD guidance](https://www.iata.org/contentassets/5db7bd93f76a45ae9ce5a47650f2a500/compliance-sbu.pdf) and [IATA ground handling guidance](https://www.iata.org/contentassets/094560b4bd9844fda520e9058a0fbe2e/ground_handling_guideline_covid.pdf#page=13).

## Aircraft calibration

The [replay tool](../../tools/rjaa_uld_comparison.py) prints the position matrix for every type on the authored RJAA schedule, plus the B747-400F comparator. It includes variant groups, supported alternatives, height, contour, model gross, equipment tare, usable cube, simulator station limits and compartment limits. The scheduled type list is A306F, B722F, B732F, B733F, B738F, B742F, B748F, B752F, B763F, B77F and MD11F. The per-equipment dimensions and ratings are stored in the [ULD catalogue](../../data/uld_configurations.json).

| Type | Main-deck PAC profile | Lower-deck PAC profile |
| --- | --- | --- |
| B77F | 27 × 118 in. PMC/PAG, 15,000 lb gross per position, modeled 19.19/17.59 m³. | 5 forward and 5 aft, 64 in. PMC/AMP/ALF/AKE, 3,500 lb gross per position. 17,500 lb modeled per hold. |
| B744F | 1 × 96 in nose PAG, 29 × 118 in PMC/PAG. 15,000 lb gross per position. | 5 forward and 4 aft, 64 in. PMC/AMP/ALF gross capped at 6,000 lb and AKE at 3,500 lb. |
| B748F | 7 × 96 in plus 27 × 118 in. PMC/PAG, 15,000 lb gross per position. | 12 × 64 in PMC/AMP/ALF/AKE plus 2 × AKC. 3,500 lb gross per position. |
| MD11F | 26 × 96 in. PMC/PAG, 13,000 lb gross per position. First two contours have a smaller cube. | 6 forward and 4 centre × 64 in, PMC/AMP/ALF/AKE, 3,500 lb gross per position. The wide-door option is modeled. |

The B777F 3,500 lb limit comes from PAC's legacy lower-position configuration. PAC's [owner-supplied PMDG MSFS 2024 station data](../../wb_data/B77F.json) supports group limits of 46,025 lb forward and 44,903 lb aft. Those limits cover multiple positions. The public Boeing layout and Lufthansa example show six forward and four aft pallet locations in a representative installation. PAC retains its five-plus-five simulator mapping because the available references do not establish revised individual station weights for that simulation. The AKE catalogue gross rating independently matches 3,500 lb. For a PAC PMC at 265 lb tare the lower position permits 3,235 lb net. The modeled ALF and AMP tares are 337 and 668 lb, with 7.235 and 11.5 m³ respectively. The 143 lb AKE has 3.56 m³ of modeled usable cube. Manufacturer and airline equipment ratings are separate from aircraft structural, restraint and station limits. Sources are [Boeing 777 Airport Planning Rev G](https://www.boeing.com/resources/boeingdotcom/commercial/airports/acaps/777-200LR-300ER-F_Rev_G.pdf#page=30), [Lufthansa Cargo fleet data](https://www.lufthansa-cargo.com/en/ci/fleet-infrastructure), [PMDG 777F](https://pmdg.com/pmdg-777f-for-msfs-2020-2024/) and [Vietnam Airlines ULD specifications](https://cargo.vietnamairlines.com/us/en/shipping-guide/uld-specification).

The Boeing layouts support the B744F's 30 main, B748F's 34 main and 12 lower pallets plus two small containers, and MD11F's 26 main for these profiles. PAC applies its existing simulator, gross, volume and contour caps separately. The other RJAA aircraft and their alternates are covered in the machine-readable matrix and the [calibration dossier](../dc-04j/loading-calibration.md). No revised envelope met the evidence threshold. References include [Boeing Airport Planning manuals](https://www.boeing.com/commercial/airports/plan-manuals), [Boeing 747-8F cargo configuration](https://www.boeing.com/content/dam/boeing/boeingdotcom/company/about_bca/startup/pdf/freighters/747-8F-freighter.pdf#page=10), [Boeing MD-11F loading configurations](https://www.boeing.com/content/dam/boeing/boeingdotcom/company/about_bca/startup/pdf/freighters/MD11f.pdf#page=5) and [FAA cargo safety](https://www.faa.gov/aircraft/safety/cargosafety/cargo_hazards).

The focused simulator-model regression fills the main deck and tries three verified cargo groups. The 3,175 lb group measuring 125 × 100 × 95 cm fits below deck. A 3,360 lb group of the same size exceeds the compatible lower-position gross limit including tare. A 3,175 lb group measuring 185 cm high exceeds the 64 in envelope. These tests validate the model behavior and do not establish the true airframe station limits.

## PAC7004 B777F comparison

All scenarios have 46 station rows (116,870 lb), 44 available to the facility's dispatcher (114,320 lb) and 42 eligible for this leg (108,820 lb). Two are physically in the fixture but held or committed. The room after the fixture's release calculation is 224,900 lb with 587.46 m³ usable aircraft cube. Times are the median of five full incremental selection passes on a local Cloud worker.

| Scenario | Accepted | Net lb | Tare lb | Gross lb | Main / lower | Weight / cube | Multi-AWB / same final / dedicated | Compatible spare lb / m³ | Pack ms |
| --- | ---: | ---: | ---: | ---: | --- | --- | --- | --- | ---: |
| A. Upstream rules | 40 | 103,470 | 9,805 | 113,275 | 27/27 · 10/10 | 50.37% · 67.98% (399.38 m³) | 4 / 0 / 16 | 111,625 / 54.20 | 281 |
| B. Automotive only | 41 | 107,120 | 9,010 | 116,130 | 27/27 · 7/10 | 51.64% · 68.97% (405.18 m³) | 12 / 8 / 13 | 108,770 / 34.60 | 417 |
| C. All confirmed catalogue rules | 41 | 107,120 | 8,215 | 115,335 | 27/27 · 4/10 | 51.28% · 68.97% (405.18 m³) | 19 / 16 / 9 | 109,565 / 22.90 | 421 |
| D. Catalogue and envelope review | 41 | 107,120 | 8,215 | 115,335 | 27/27 · 4/10 | 51.28% · 68.97% (405.18 m³) | 19 / 16 / 9 | 109,565 / 22.90 | 420 |

“Dedicated” counts ULDs with a recorded consolidation restriction. Multi-AWB counts can include mixed final destinations at a common unloading point. Compatible space is separate weight and cube slack in shareable occupied ULDs subject to aircraft caps. A candidate still needs both and must fit whole pieces. Values exclude free positions.

- A accepts every fixture AWB except the six below. B–D accept the same 40 plus `901-10000270`. The replay lists every accepted AWB in deterministic order.
- `901-10000270` is rejected only in A. “AWB 901-10000270 does not fit the remaining ULD position envelopes. Dangerous goods require separate handling and NOTOC review.”
- `901-10000410` is rejected in A–D. “AWB 901-10000410 does not fit the remaining ULD position envelopes. Special-handling cargo requires its own position.” A has no positions left. In B–D the free lower positions cannot take the tooling's verified geometry.
- `901-10000421` is route-excluded in every case. “The commercial unloading point cannot serve this destination under the current route and cargo rules.”
- `901-10000432` is custody-excluded in every case. “AWB 901-10000432 needs confirmed local Interline custody.”
- `901-10000443` has a committed reservation. `901-10000454` is held for another pilot.

B takes an additional 3,650 lb while using three fewer positions and 795 lb less tare. C saves another three positions and 795 lb with the same accepted freight. The e-commerce change contributes the position gain. The power-bank correction changes the recorded evidence and review reason while retaining a dedicated position. Empty equipment remains dedicated and newly generated lots record one handling unit with the same modeled space. D has zero loading change. The automotive and e-commerce rules increase exploration of compatible partial fills, and these fixture passes take longer. All four produce matching preliminary and final positions, freight, DG, totals and utilization.

Run the controlled comparison with `python tools/rjaa_uld_comparison.py --rounds 5`. It uses a temporary SQLite warehouse and the dispatch release builder. The station regressions exercise VHHH, ZSPD, RKSI, PANC, KCVG and KLAX, including domestic flows. The independent station export audit verifies recorded evidence without editing the original archive or inventory.
