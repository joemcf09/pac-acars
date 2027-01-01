# Handling and equipment policy

PAC models cargo for a virtual airline. Decisions below apply to the simulation. Exact operator variations, acceptance tables, segregation distances and compartment ventilation limits require the licensed references and aircraft/operator evidence.

## Classification references

- ICAO Doc 9284 covers the international transport of dangerous goods by air. The 2025–2026 edition applies to the earlier observations. The 2027–2028 edition applies from 1 January 2027 through 31 December 2028. IATA DGR 68 applies from 1 January 2027. The full licensed instructions and operator variations were unavailable. [ICAO Technical Instructions](https://www.icao.int/dangerous-goods/Technical-Instructions) · [IATA 2027 regulatory changes](https://www.iata.org/en/publications/newsletters/iata-knowledge-hub/cargo-ground-ops-regulations-manuals-2027-significant-changes/) · [IATA DGR](https://www.iata.org/dgr)
- U.S. dry-ice documentation, gas release and carriage requirements apply where 49 CFR governs. A frozen commodity and a separately occupied position each leave refrigerant quantity and aircraft ventilation unverified. [49 CFR 173.217](https://www.phmsa.dot.gov/regulations/title49/section/173217) · [49 CFR 175.900](https://www.law.cornell.edu/cfr/text/49/175.900)
- IATA TCR 15 and PCR 26 are the 2027 references. Exact temperature ranges, packaging qualification, approved equipment, dwell limits and co-load exclusions depend on the shipment and operator. The public guidance describes dry ice as one refrigeration option. [IATA TCR](https://www.iata.org/en/publications/manuals/temperature-control-regulations) · [IATA PCR](https://www.iata.org/en/publications/manuals/perishable-cargo-regulations/) · [IATA temperature guidance](https://www.iata.org/en/publications/newsletters/iata-knowledge-hub/tips-on-how-to-handle-temperature-controlled-goods-to-maintain-product-integrity) · [Lufthansa Cargo Perishables](https://www.lufthansa-cargo.com/en/perishables)
- Lufthansa Cargo’s April 2025 Conditions of Carriage specify handling arrangements for declared valuables and temperature-sensitive goods. PAC can model distinct commercial value and declared security service without introducing a monetary threshold. [Lufthansa Cargo Conditions of Carriage](https://www.lufthansa-cargo.com/documents/d/guest/conditions-of-carriage-general-terms-april-2025)
- The published SHGM air-cargo guide §3.7.7 defines HEA at 150 kg or more for a single piece. This release applies that threshold only to new generated industrial-machinery groups with proportional piece weights. Verified dimensions, restraint, floor loads, structural limits and operator-specific rules remain independent. [SHGM Kargo Hizmetleri](https://web.shgm.gov.tr/documents/sivilhavacilik/files/pdf/kurumsal/yayinlar/Kargo_Hizmetleri.pdf#page=77)
- The 2027 ULDR 15 distinguishes aircraft ULDs from the packing inside them. PAC reads the current equipment identifiers, tare and position limits from its aircraft and ULD reference. Manufacturer approvals for new temperature-control or protected equipment remain an evidence gap. [IATA ULD Regulations](https://www.iata.org/en/publications/manuals/uld-regulations/) · [IATA ULD overview](https://www.iata.org/ULD)

## Special handling codes

The groups below cover the union of PAC’s display registry, shared compatibility code sets and structured DG templates. An imported unrecognized code remains review-required.

| Code | Verified PAC interpretation | Disposition |
| --- | --- | --- |
| GEN, ECC | General cargo and e-commerce. Product-specific DG remains independent. | Ordinary when no independent restriction applies. Preserve ULD-01B.1 parcel rules. |
| COU, MAL, AOG | Courier, postal and aircraft-on-ground service. | Priority alone permits compatible handling. Recognize genuine holds, seals and heavy pieces independently. |
| VAL | Declared valuable handling identifies security service, including controlled access, escort or seal. | Retain historical declarations and protected service. Remove prospective ordinary luxury-carton default. |
| HEA, BIG, FRA | Heavy piece, outsize, and fragile handling. | Apply independent fit and restraint rules. Review protected geometry and packing. |
| PIL, COL, CRT | Pharma, cool-goods and controlled-room-temperature instructions. | Verify product range and packaging. Separate active or unverified equipment and retain recorded controls. |
| PER, PEF, PES, EAT | Perishables, flowers, fish/seafood and food. | Preserve cold chain and product restrictions. The new evidenced shelf-stable food cohort may share by common unload. |
| ICE | Dry ice, including declared UN1845. | Keep genuine declarations, quantity and NOTOC. Render product-specific review for the legacy inferred template in new stock. |
| ELI, ELM, RLI | Lithium battery handling, including fully regulated RLI. | Preserve structured declarations and review unresolved pack configurations. ULD-01B.2 owns generic electronics integration. |
| RMD, RCM, RFL, RNG | Miscellaneous, corrosive, flammable liquid and nonflammable gas. | Preserve declared DG and independent handling. Retain IDs, subsidiary risks and NOTOC. |
| RXG, RRY | Explosives and radioactive material. | Preserve the simulated declared class and dedicated handling. Operator acceptance and segregation evidence remain required. |
| CAO, DGR | Cargo Aircraft Only or unresolved dangerous goods. | Retain the aircraft limitation or classification review. |
| AVI, HEG | Live animals and hatching eggs. | Retain specialized ventilation, temperature, access and stacking restrictions. |
| HUM, LHO, WET | Human remains, living organs and wet cargo. | Retain specialized handling, controlled custody where recorded, and separation review. |
| Other imported security codes, vulnerable cargo and unknown codes | PAC has no generic policy that resolves vulnerability or escort eligibility from value, product identity or a free-text code. | Keep independent documented security and hold restrictions. Review any unknown marking. |

## Packaging and equipment

| Model | Behavior and evidence |
| --- | --- |
| Cartons, master cartons, retail boxes, poly bags and ordinary pallet packs | Share intact whole package pieces where repacking authority and measured cube are retained. The aircraft ULD has a separate identity and tare. |
| Ordinary crates, skidded crates, tooling packs, drums and protective cases | Apply the same piece checks with additional evidence for verified geometry, restraint, leakage, hazardous contents or protection where recorded. |
| Insulated boxes and passive pallet covers | Acknowledge insulation and any published product range. Packaging text alone leaves temperature duration, contamination and co-load clearance unresolved. |
| Active temperature-controlled containers | Preserve equipment, placement and custody requirements. Treat generic pharmaceutical packaging claims as review-required when unsupported by the actual modeled equipment. |
| Sealed and prebuilt aircraft ULDs | Preserve the intact unit, equipment type, unit identifier and tare. A closed retail carton is a shipping package. |
| Repositioned empty ULDs, company equipment and certified stands | Preserve noncommercial or protected status and physical treatment. Require independently identified equipment for an intact transfer. |
| DG packaging and verified indivisible or outsize pieces | Preserve loaded-piece integrity, NOTOC, geometry and applicable restrictions. A separate package or position does not prove a compartment can accept the load. |

The [commodity matrix](commodity-audit.csv) enumerates versioned profiles, legacy matches and packaging entries, retained fallbacks and authored themes. It records explicit evidence gaps where cargo-specific facts could not be verified. The [compatibility matrix](compatibility-audit.json) records the controlling rules and remaining evidence limits.
