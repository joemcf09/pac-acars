# PAC ULD compatibility policy

Policy version `2026.12.1` applies to shared provisional warehouse packing and intact commercial transfers. The aircraft and equipment figures remain in the separate aircraft catalogue. Each release still applies the existing routing, custody, whole-AWB acceptance, structural, payload, balance and NOTOC checks.

| Shipment evidence | Within one PAC ULD | Conditions |
| --- | --- | --- |
| General, mail, courier, ordinary e-commerce and AOG priority | Compatible | Positive measured AWB volume and repackable PAC warehouse packaging are required. AOG describes priority. Heavy, verified dimensional, regulated and special-handling evidence still applies. |
| Same unloaded station with different final destinations | Conditionally compatible | One commercial unloading point and the same air or truck mode. Prefer an occupied ULD with the same final destination first. A mixed unit can travel only on an already eligible sector. |
| Valuable cargo, human remains, living organs | Dedicated handling | Keep the existing commercial custody and equipment controls. |
| Perishable, temperature-controlled, pharmaceuticals, foodstuffs and hatching eggs | Dedicated handling | PAC lacks verified compatible temperature, contamination and handling requirements. A common code is insufficient. |
| Live animals, wet or fragile cargo, heavy and oversized groups | Dedicated handling | Packaging, access, orientation and restraint requirements are independent of the SHC. Verified dimensions are checked against the available modeled position. |
| Declared DG, including historical ECC/RMD | Separate handling and NOTOC review | Do not share or break down DG groups. The new narrow-position retry only changes the position preference for ordinary freight. It uses no new DG, lower-deck carriage or adjacency permissions. |
| Lithium or dry-ice indicators without declaration, unknown or conflicting handling | Insufficient evidence | Keep separate. Shipment-level handling remains applicable to each group where the source record cannot establish a narrower scope. |
| Sealed, prebuilt, indivisible, protected equipment, external custody and partner handoff | Restricted | Preserve the recorded identity of prebuilt or sealed equipment. External custody continues through the existing workflow. |

Public standards describe operator responsibilities that PAC does not model, including cross-position dangerous-goods segregation, package condition and inspection, temperature capability by compartment, and aircraft or operator variations. Separate PAC positions do not establish actual carriage authorization. PAC uses generic simulation envelopes and preserves each catalogue's provisional labels. Controlled package-level evidence would be needed before permitting any additional kind of special-cargo consolidation.

## Source references

- IATA DGR public documentation and the 67th (2026) and 68th (2027) edition transition. The public guidance distinguishes declarations, packaging and operator checks. The battery document identifies further restrictions that cannot be inferred from a handling code. [DG documentation](https://www.iata.org/en/programs/cargo/dangerous-goods/download/) · [IATA battery guidance](https://www.iata.org/contentassets/05e6d8742b0047259bf3a700bc9d42b9/lithium-battery-guidance-document.pdf)
- ICAO Annex 18 and Doc 9284, 2025–2026 and 2027–2028 editions. The public edition notice and revisions describe the international framework. The detailed instructions and state and operator variations were outside this PAC implementation. [ICAO Technical Instructions](https://www.icao.int/dangerous-goods/Technical-Instructions)
- US 49 CFR Part 175, especially §175.75, §175.78 and §175.900. Compatibility depends on the material's actual hazards and loading conditions. The PAC matrix uses no copied regulatory tables. [Part 175](https://www.ecfr.gov/current/title-49/subtitle-B/chapter-I/subchapter-C/part-175)
- IATA ULD Regulations public statement, 14th (2026) and 15th (2027) editions, and the public serviceability guidance. Actual acceptance includes ULD condition and weight checks. [ULD Regulations](https://www.iata.org/en/publications/manuals/uld-regulations/) · [Serviceability checks](https://www.iata.org/en/publications/newsletters/iata-knowledge-hub/how-to-conduct-a-uld-serviceability-check/)
- Boeing 747-400/400ER airport planning characteristics, D6-58326-1 revision F, December 2024, shows configuration-specific cargo capacities. Manufacturer ULD families and carrier equipment options likewise differ. These sources support type-specific envelopes and do not change any PAC calibration. [Boeing plan manuals](https://www.boeing.com/commercial/airports/plan-manuals) · [Nordisk lower-deck units](https://www.nordisk-aviation.com/products/lower-deck-containers/) · [Lufthansa Cargo ULD and special equipment](https://www.lufthansa-cargo.com/en/fleet-ulds/ulds)

## Commercial handover

On a successful intermediate native arrival, the existing atomic cargo movement records the incoming ULD identities and allocations. Each physical definition is recorded once. AWBs refer to it from that same arrival. On an eligible onward release, PAC checks the whole connected set of AWBs and ULDs against current availability, recorded quantities, the common unload, receiving envelope, type, weight, tare and aircraft limits. A missing AWB or changed envelope falls back to the normal whole-piece buildup. Existing bookings still retain their saved manifest.

Technical stops continue to use the separate aboard-custody path. Cargo moved into external custody, locally delivered, parked after a diversion or requiring special handling stays outside automatic commercial ULD reuse.
