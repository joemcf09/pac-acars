# DC-04J ULD buildup, fleet calibration and dispatch review

The [final loadsheet, accounting and destination verification](loadsheet-lifecycle.md) includes desktop and mobile position inspections, matched MD-11F ACARS and settlement, and domestic and Pacific destination-aware packing.

## What changed

A warehouse order used to present every simulated source grouping as a position consuming unit. `dispatch.attach_transfers` consumed one slot per source grouping and `app.automatic_cargo` filtered some AWBs by their old grouping count before asking the packer. On a lightly filled shelf this could use all aircraft positions while most of the underlying weight and volume remained available.

PAC now builds physical ULDs from eligible whole warehouse AWBs when creating an uncommitted unified cargo release. Position fit uses the selected aircraft, equipment footprint, contour, cube and gross weight. The deterministic packer first fills an already-open compatible ULD, then looks for a new position. It can divide repackable groupings by whole pieces and allocates every pound and cubic metre to an AWB. Final releases freeze the positions and ULD allocations. The same builder serves Human and Otto preliminary and final releases. Ground handling remains automatic. The handling timeline records retention at technical arrival and a custody check before onward departure.

The allocator respects existing candidate order, reservation ownership, commercial endpoints and delivery deadlines. Automated buildup separates partner, claimed, dangerous, secure, temperature-controlled, indivisible and other special freight. Verified shipper-built and sealed units keep their identity and equipment code. PAC preserves the original unit history stored on the warehouse AWB. On a technical leg the existing atomic arrival record captures physical ULD identity, position, AWB allocations and NOTOC evidence. Continuation restores that evidence, including through holds and worker restart. Accepted manifests from before buildup continue under their stored data and legacy continuation logic. Existing unscheduled positioning itineraries and releases with proprietary wet-lease cargo stay on the legacy packing path.

Commercial gross freight means the shipment and its own packaging. It excludes the transport ULD. The flight loadsheet includes movable ULD equipment in loaded payload once, while the equipment and structure limits apply to the gross ULD. Fixed locks and installed equipment stay in dry weight. PAC's release preparation and weight-and-balance path use the loaded figure. ACARS and settlement continue to carry freight and chargeable figures under the original AWB terms. The ULD count does not create a commercial transaction. No tariff, operating-cost policy or revenue recognition rule changed.

### Lifecycle audit

| Stage | Existing ownership and the packing boundary |
|---|---|
| Stocking and routing | [`cargo_supply.py`](../../cargo_supply.py) resolves eligible markets. [`cargo_orders.make_order`](../../cargo_orders.py) generates plausible freight using an eligible reference aircraft. The current storage format includes the generated source groupings for physical evidence. New unified inventory identifies them as repackable or as equipment. Admission and the frozen tariff still use the original consignment. |
| Warehouse validation | [`cargo_manifest.inspect`](../../cargo_manifest.py) validates quantities, packaging records and AWB identity before the same item reaches loading. [`shipments.py`](../../shipments.py) maintains commercial endpoints and tracked handling. Established Interline and ACMI workflows retain their ownership and contract restrictions. Unknown, sealed and specialized freight gets conservative handling. |
| Release selection | [`app.automatic_cargo`](../../app.py) formerly stopped when old position counts were exhausted. Now it can try whole AWBs against remaining space in compatible built units. [`dispatch.attach_transfers`](../../dispatch.py) still owns dispatch attachment, and [`uld_load.py`](../../uld_load.py) calculates physical buildup where supported. [`otto_cargo.py`](../../otto_cargo.py) and [`otto_load.py`](../../otto_load.py) apply the shared packing result with their existing release and custody checks. |
| Load control and consumer data | [`volume.py`](../../volume.py) retains shipment cube and chargeable-weight calculations. [`wb.py`](../../wb.py) retains the aircraft's actual balance model. New physical positions carry additive allocation records. Each AWB still exposes its own quantities and position shares to the existing release documents and cockpit consumers. |
| Custody and settlement | [`cargo_network.record_arrival`](../../cargo_network.py) reuses the existing commercial-arrival event. A technical arrival stores the full physical position in the same write as retained-aircraft custody. The commercial arrival can release the AWBs separately for their onward movements. AWB recognition remains independent of equipment count and position changes. |

## Offline catalogue

The versioned [catalogue](../../data/uld_configurations.json) lists equipment and the selected position groups for all 13 PAC fleet codes. Every equipment or aircraft row identifies the public planning reference, document revision where available, original units and conservative PAC assumptions. Manufacturer planning capacity describes a representative layout. Weight limits represent the lower of documented limits and existing PAC limits when both exist. Other individual caps remain provisional.

| Configuration | Changes from the previous PAC position layout |
|---|---|
| 737-200C, 737-300SF, 737-800SF | Keep the 7, 9 and 10 plus compact main layouts. The 737-300SF uses the lower AEI or PAC P1–P9 weight limits. The 737-800 retains the simulator's 34,960 lb main-deck budget, 4,156 and 5,189 lb bulk holds and 44,000 lb fleet cap. |
| 727-200AF and 757-200PF | Keep 12 and 15 main positions, respectively. The lower holds are loose bulk. Keep the 757 factory freighter distinct from other conversions. |
| A300-600F | 20 to 22 main positions. Use the UPS 88-inch pallet layout with five forward and three aft lower positions. |
| 767-300F | Keep 24 main positions. Replace eight generic LD3 placeholders with seven pallet positions and one separate bulk position. |
| A330-300P2F | Keep PAC fleet code `A332F` and 26 main positions. Replace 12 generic lower positions with EFW's nine wide plus two narrow pallet positions. |
| MD-11F | Keep 26 main and 10 lower positions. Lower pallets replace generic LD3 placeholders for the representative optional wide-door configuration. Preserve the PAC 197,500 lb simulator payload limit and route-specific performance limits. |
| 777F | Keep 27 main and 10 lower positions. Lower pallet envelopes reuse the existing PMDG forward and aft weight-and-balance groups. |
| 747-200F and 747-400F | Retain existing counts. For the -400F use one narrower nose position and 29 wide main positions. For the -200F the exact lower installation remains provisional. |
| 747-8F | Keep 34 main positions. Model Boeing's 27 high positions and seven shorter contours. Replace ten generic lower containers with 12 lower pallets and two LD1 positions. |

Public sources include the [IATA ULD Regulations overview](https://www.iata.org/en/publications/manuals/uld-regulations/), [Vietnam Airlines ULD specifications](https://cargo.vietnamairlines.com/us/en/shipping-guide/uld-specification), [VRR AAY specification](https://vrr.aero/products/aay-container/), [Air India ULD tables](https://cargo.airindia.com/in/en/about-us/fleet-ulds.html) and [Korean Air ULD tables](https://cargo.koreanair.com/en/node/723).

Aircraft layouts use the [Boeing 737-200C planning manual](https://www.boeing.com/content/dam/boeing/v2/airports/acaps/737_RevA.pdf#page=73), [AEI 737-300SF specification](https://www.american-friendship.com/pdf/B737-300-9PalletSpecSheet.pdf), [UPS freighter layouts](https://aircargo.ups.com/en-us/aircraft), [EFW A330P2F layouts](https://www.elbeflugzeugwerke.com/fileadmin/user_upload/pdf/solutions/freighter-conversion/EFW-DoubleBrochure-01-English.pdf#page=5), [Boeing MD-11F planning guide](https://www.boeing.com/content/dam/boeing/boeingdotcom/company/about_bca/startup/pdf/freighters/MD11f.pdf) and [Boeing 747-8F planning guide](https://www.boeing.com/content/dam/boeing/boeingdotcom/company/about_bca/startup/pdf/freighters/747-8F-freighter.pdf).

PMC and PAG use Vietnam Airlines' representative combined pallet and net tare of 120 and 115 kg. Boeing's 747-8F example uses approximately 300 lb for main pallets, 290 lb for lower pallets and 200 lb for LD1. Those Boeing options are retained as comparison data. Normal automatic dispatch uses the single configured reference tare. The profiles add removable transport equipment to PAC planned weight. A simulator profile with a documented preloaded equipment allowance needs a known dry-weight basis before substituting that profile for the PAC calculation.

Alternate choices for the A330-300P2F, MD-11F, 767-300F, 747-400F and 747-8F can be expanded individually for offline study. The alternate replaces its modeled deck footprint. PAC dispatch has one active layout per fleet type. The catalogue documents specialized or oversize equipment without automatically approving any unknown giant-pallet, temperature-system, door or floor installation. Cargo cube is an effective contour envelope. The model does not certify placement, package stacking, point loads, tie-down geometry or real-world dangerous-goods segregation.

The [machine-readable envelope comparison](fleet-position-capacity.json) reports position weight, cube, and known fleet-level limits before route fuel, payload distribution, or commercial selection. Full fitted equipment tare illustrates a loaded configuration. The net allowance for an actual flight uses the installed units, actual load and remaining route allowance.

## Freight Dispatch Companion design review

Reviewed all nine components at the owner-specified revision. The README declares MIT. GitHub reports no detected license. The reviewed revision puts the declaration in the README instead of a standalone license file or package field. MIT requires copies or substantial portions to carry the applicable copyright and permission notices. PAC uses independently written code and credits the Companion for its design influence. [Companion at the reviewed revision](https://github.com/joemcf09/freight-dispatch-companion/tree/61fe592c51a3f72dbdf68bacc58c1f396df7c3bb) · [README license declaration](https://github.com/joemcf09/freight-dispatch-companion/blob/61fe592c51a3f72dbdf68bacc58c1f396df7c3bb/README.md#L280-L282) · [MIT terms](https://opensource.org/license/mit).

| Companion component | PAC treatment |
|---|---|
| `AircraftData.ts` | Adopted clear compartment and equipment definitions. Reconciled actual aircraft layouts separately. Its 777F has 20 main and 16 lower positions, versus the Boeing 27 and 10 pallet layout. It gives the 747-8F 24 main positions, versus Boeing's 34. Its A330-300F label and 70,000 kg are distinct from EFW's A330-300P2F 62 t. The Companion's generic LD1, AAA and DQF entries do not identify interchangeable equipment, and its PGA tare of 140 kg is much lower than the selected Qantas example. |
| `CargoGenerator.ts` | Reused the design idea of a per-ULD summary. PAC fills whole AWBs from actual persistent stock and calculates available weight from a selected flight. The Companion partitions a requested payload using random content, shuffled positions and fixed section fractions. |
| `CargoCategories.ts` | Used the existing PAC catalogue, actual handling codes and frozen AWB. Temperature and custody remarks refer to the shipper's instructions. |
| `ValidationEngine.ts` | Report separate fit constraints and structured, position-linked handling remarks. Keep PAC's aircraft W&B, structural limits, and NOTOC validation. Same-compartment live animals and DG, or DG in bulk, prompts review of the applicable record. A proximity heuristic cannot establish real segregation rules. |
| `AircraftDiagram.tsx` and `PayloadUtilization.tsx` | Add compartment occupancy, gross loaded weight and cubic volume to the current Human and Otto deck views. Show existing W&B and use the actual documented cap when available. Approximate hold limits remain labeled as modeled. |
| `ManifestDocument.tsx` | Preserve a physical ULD line and show each AWB allocation, pieces, cargo pounds and cube. Both printable release layouts resolve all underlying AWBs. |
| `DispatcherRemarks.tsx` | Generate remarks from the committed positions, SHC, actual NOTOC and modeled compartment margins. Notes carry a finding code, severity and position references. |
| `NOTOCDocument.tsx` | Keep PAC's NOTOC and AWB linkage. A generated remark points to the existing NOTOC when indicated by the release. DG details remain sourced from the shipment. |

## Controlled packing verification

The RKSI–PANC flight could not be located in the available diagnostic database. The [reproducible controlled fixture](md11-fixed-manifest.json) uses 10 fixed AWBs, 144 pieces, 83,220 lb and the reported 36 prior occupied positions. Its 178.198 m³ is 31% of the published PAC total cube and 34.4% of PAC's effective usable volume. The controlled calculation assumes the specified 197,500 lb payload allowance. A flight-specific fuel and landing plan can lower that allowance.

| Fixed manifest | Positions | Positions freed | Loaded payload | ULD tare | Payload room |
|---|---:|---:|---:|---:|---:|
| Existing packing and positions | 36 | 0 | 83,220 lb | — | 114,280 lb |
| Existing unit grouping with calibrated profiles | 36 | 0 | 92,760 lb | 9,540 lb | 104,740 lb |
| Intra-AWB consolidation with prior profiles | 10 | 26 | 83,220 lb | — | 114,280 lb |
| Multi-AWB consolidation with prior profiles | 8 | 28 | 83,220 lb | — | 114,280 lb |
| Multi-AWB consolidation with calibrated profiles | 13 | 23 | 86,665 lb | 3,445 lb | 110,835 lb |

Consolidation plus calibration freed 23 positions and reduced simulated equipment tare by 6,095 lb against the calibration-only case. The calibrated consolidated case used about 82.4% of cube in occupied positions. The packer using the legacy profile filled eight positions because that profile did not enforce calibrated local cube. Identity, frozen chargeable weight, net freight, cube and piece counts reconciled on all five runs. MD-11 balance remains a documented simulator estimate. The fixture shows capacity independent of demand and cannot establish additional realized deliveries or profit.

Reproduce with `python tools/uld_packing_comparison.py`. The existing `tools/otto_corridor_replay.py` supports `--packing baseline|calibrated|intra|consolidated|combined`. Use the same seed, scenario, pricing and scheduling inputs for all comparisons.

Before-and-after Chromium captures use identical synthetic freight for [Human legacy](screenshots/human-legacy.png), [Human calibrated](screenshots/human-calibrated.png), [Otto legacy](screenshots/otto-legacy.png) and [Otto calibrated](screenshots/otto-calibrated.png).

## Release performance

The 747-8F VHHH–PANC benchmark uses the real automatic selection and shared release builder with an achievable 292,900 lb dispatch allowance. Each measurement is the median CPU time over nine repeats of the same already-eligible synthetic inventory. The measured interval excludes initial database setup, route discovery and HTTP delivery.

| Eligible AWBs | Legacy selection / release build | Combined selection / release build | Selected freight with combined packing |
|---|---:|---:|---:|
| 48 | 73 ms / 4.9 ms | 269 ms / 9.8 ms | 48 AWBs, 230,142 lb net |
| 640 | 124 ms / 5.2 ms | 722 ms / 13.7 ms | 92 AWBs, 214,197 lb net |

The first 640-AWB combined benchmark took 9.3 CPU seconds because the selector repeatedly rebuilt a full deck for impossible candidates. When all positions are occupied, the selector now checks the same buildable groups and vacant weight and cube in the existing ULDs before rebuilding. The guarded and exhaustive selectors returned the same ordered AWB identities in the 640-AWB benchmark. Timings still reflect the more capable packing process and its larger accepted load.

[Release measurements](release-benchmark.json) · [Matched network replay](network-replay.md) · [Machine-readable replay results](network-replay-results.json.gz).

## Staging and rollback

1. Start from a consistent SQLite backup in an isolated environment. Compare a known saved release with a new release from matching cargo. Verify that the previous records and tariffs agree with their backup.
2. Compare Human and Otto preliminary loadsheets from the same station inventory and check the commercial AWB totals against the loaded payload and ULD tare. Import a matching SimBrief OFP through each normal path.
3. Exercise a shared-ULD technical stop and restart the worker before onward departure. The ULD, AWB contents, compartment, custody and deferred revenue must follow the actual aircraft through the stop.
4. Exercise one timely final delivery and audit ledger effects and frozen AWB charges. Repeat using a temperature-sensitive or regulated shipment to inspect the remarks and NOTOC.
5. To pause buildup immediately, disable its entry point in a rollback patch while preserving the new reader and technical-stop continuation until all active allocations finish. For an earlier code checkout without the new reader, drain active buildup releases first. No schema or historical data conversion is required.

**Proposed PAC Roadmap update** — DC-04J / K / L, automatic ULD buildup, offline aircraft and equipment calibration, and release presentation review. Link this draft and attach the matched economics evidence before owner acceptance.
