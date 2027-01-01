# ULD-01B.2 · Electronics classification and consolidation

[Addendum 01 packing performance](packing-performance.md) · [Addendum 02 SQLite contention and operational acceptance](sqlite-contention.md)

## Root cause and production evidence

PAC's legacy electronics entry assigned ELI and VAL to a broad category. Both dispatch-generated batches and individually tendered warehouse AWBs then appended RLI and UN3481 from the `rli` template. The resulting codes and declaration were stored on the source groups and carried into dispatch. ULD-01B correctly required separate positions for those records. Some job-board and short-haul themes copied the same combination. Independently, the calibrated electronics and server profiles applied VAL while retaining a high-value service tier.

An already selected calibrated commodity ID controls its pool entry. Authored item selection takes precedence over legacy search, and can intentionally combine multiple commodity groups. The fix operates on each newly selected item before constructing its dispatch handling and paperwork. It leaves the parent commodity ID, tariff, value and packing profile in place. An explicit modeled declaration takes precedence. Authored product evidence and specific device or battery wording take precedence over the generated assortment for broad electronics. The assortment uses an isolated seed derived from the existing manifest seed, after the normal family selection. It does not draw from the market roll or alter the family weight. Product evidence is retained separately from the commercial commodity label.

The owner reported a valid Narita re-stock release after PR #277 with 29 AWBs, 213,548 lb freight and 223,353 lb gross against 224,900 lb, occupying 37/37 positions at 68% cube. The reported Hong Kong PAC7001 release had 82 route-compatible AWBs, more than 700,000 lb offered, and carried 20 AWBs totaling 110,284 lb net and 122,856 lb gross. All 48 positions were occupied, with 32% cube and zero compatible spare space. These figures are the owner's observations. The available older diagnostic archive does not cover the reported Hong Kong release. The controlled fixtures use their own measured piece, cube, routing and source-group records, and provide no counts for the live inventory.

## Catalogue and handling policy

| Product family | Upstream treatment | Prospective simulation evidence and treatment |
| --- | --- | --- |
| Broad consumer electronics | ELI/VAL + RLI and UN3481 in legacy dispatch, VAL in the calibrated pool | Generated assortment of identified mains displays, wired accessories and peripherals without batteries, and portable devices requiring review. Aggregate family weighting stays fixed. |
| Smartphones, handsets, tablets, laptops and gaming devices | Broad electronics inheritance or GEN fallback | DGR review until the required chemistry, configuration and documentation are known. Charging cases, separate batteries and installed batteries are distinguished. |
| Desktops, servers, storage and wired telecommunications | ELI/VAL or VAL on servers, broad text fallback on wired products | Explicit simulated shipment with batteries removed or absent. Shock-isolated cartons/racks and standard security still apply. Backup batteries, wireless products and uncertain equipment require review. |
| Components, printed boards and chips | Some overlap with broad electronics or automatic VAL | Repackable bare components and boards without batteries can consolidate. Installed or uncertain batteries require review. Semiconductors retain recorded CRT requirements, and fab tools retain CRT and outsize protection. |
| Televisions, monitors, peripherals, chargers, adapters and consumer appliances | Broad or fallback classification | Catalogued mains-powered or wired variants without batteries, with existing carton, master carton, anti-static or pallet packaging. Portable, rechargeable or cordless products require review. |
| Cameras, optical and precision electronics | Blanket ELI and sometimes VAL in authored cargo | Review battery type and configuration. Retain verified geometry, protected cases, shock packing and any separate cargo requirements. |
| Replacement batteries, power banks or generic lithium descriptions | Could infer UN3480 or assign mixed ELI/RLI | DGR review, dedicated position, and a departure handling instruction. Power banks retain the PR #277 review and dedicated-position safeguards. The former inherited VAL mark is replaced by ordinary security unless a controlled service is explicitly specified. |
| Declared standalone batteries, actual DG and genuinely valuable cargo | Structured declarations, separate positions and security where recorded | Existing NOTOC and dedicated handling. An explicitly modeled UN3480 template uses RLI; generic wording and review states never authorize Section II. |
| Declared security service | Often inferred from merchandise value | Existing cargo declared or authored for controlled custody retains VAL. Generated electronics can specify an explicit security escort or security seal. The high-value commercial tariff and ordinary screening are independent of VAL. |

Electronics with DGR go in a dedicated position and show the review prompt. GEN eligibility still requires the existing packing evidence, repackability and common unloading rules. Warehouse pallets, cartons and protective cases are shipper packaging. Sealed ULDs, verified-piece geometry, indivisible cargo, specialist equipment, and controlled cargo retain their existing restrictions. There is no aircraft, ULD, deck or envelope recalibration in this change.

The applicable reference is ICAO Doc 9284, 2027–2028 edition, effective 1 January 2027. IATA's 68th-edition DGR takes effect the same day. Its public 2027 guidance describes UN3481 configurations with batteries packed with equipment under PI 966 and contained in equipment under PI 967, plus standalone UN3480 under PI 965. ELI corresponds to qualifying Section II lithium-ion battery consignments. Fully regulated lithium-ion consignments use RLI. Simplified treatment requires documented chemistry, testing, ratings, packaging, quantities, charge state and applicable carrier/state conditions. Equipment wired to external power and shipped with verified absence of batteries does not need battery handling based on its product category. PAC models known data and records review requirements for the simulator. Real-world DG acceptance requires the applicable carrier and regulatory checks. [ICAO Doc 9284 editions](https://www.icao.int/dangerous-goods/Technical-Instructions) · [IATA DGR effective dates](https://www.iata.org/dgr-updates) · [IATA battery guidance, PI 965–967 and question D.02](https://www.iata.org/contentassets/05e6d8742b0047259bf3a700bc9d42b9/lithium-battery-guidance-document.pdf?ld=ASXXSCTJPNDirect&pageName=JPN%3ASC%3ATrim-seller-forums%2Fdiscussions#page=10) · [49 CFR 173.185](https://www.ecfr.gov/current/title-49/subtitle-B/chapter-I/subchapter-C/part-173/subpart-E/section-173.185) · [Cathay Cargo operator variations](https://www.cathaycargo.com/en-us/help-and-support/special-cargo-handling-procedures/dangerous-goods/operator-variations.html) · [Lufthansa Cargo valuables security service](https://www.lufthansa-cargo.com/en/valuables)

## Matched physical comparisons

A uses the current upstream classification and packer. B uses the same candidate identities, starting quantities, density, packaging, piece dimensions, deadlines, onward opportunities, aircraft and packer. C is identical to B because no physical correction was needed or justified. The candidate pool is independent of the change. Wet acid batteries and bullion in both arms remain dedicated. The controlled payload caps are 279,000 lb for Hong Kong and 267,000 lb for Shanghai, which uses a representative B747-8F configuration also eligible on PAC7005.

Both stations offered 82 AWBs and 714,601 lb in each arm.

| Route / case | AWBs | Net lb | Tare lb | Gross lb | Payload / cube | Main / lower | Multi-AWB / dedicated positions | Unused payload lb | Compatible spare lb / m³ |
| --- | ---: | ---: | ---: | ---: | --- | --- | --- | ---: | --- |
| VHHH A | 20 | 110,070 | 12,592 | 122,662 | 43.96% / 34.47% | 34/34 · 14/14 | 0 / 46 | 156,338 | 2,583 / 0.325 |
| VHHH B/C | 34 | 246,313 | 11,660 | 257,973 | 92.46% / 77.14% | 34/34 · 10/14 | 19 / 6 | 21,027 | 21,027 / 119.689 |
| ZSPD A | 20 | 110,070 | 11,925 | 121,995 | 45.69% / 34.47% | 34/34 · 11/14 | 2 / 42 | 145,005 | 7,960 / 12.284 |
| ZSPD B/C | 33 | 236,547 | 11,660 | 248,207 | 92.96% / 74.08% | 34/34 · 10/14 | 19 / 8 | 18,793 | 18,793 / 111.807 |

Hong Kong upstream rejected 62 AWBs once positions ran out. The corrected fixture rejected 48 on position envelopes. Shanghai rejected 62 upstream versus 49 corrected on position envelopes. Remaining weight and volume are separate slack measures across shareable occupied ULDs. They are not a promise that the next whole piece fits. The audit confirmed identical reference planning densities for all 1,078 authored scheduled routes on the checked upstream and candidate trees.

[Upstream fixture results](evidence/packing-before.json) · [Corrected fixture results](evidence/packing-after.json) · [Hong Kong before](evidence/before/pac7001.png) · [Hong Kong after](evidence/after/pac7001.png) · [Shanghai before](evidence/before/pac7005.png) · [Shanghai after](evidence/after/pac7005.png)

The replay checks per-AWB weight, pieces, chargeable weight, cube, final destination and release parity. The phone load-plan screenshots sum rounded position weights for display. The JSON contains the authoritative payload. Existing full-fleet tests cover all 13 types. The Narita suite retains the automotive, e-commerce, wet-battery and power-bank controls. The controlled VHHH–PANC–KCVG and ZSPD–PANC–KCVG movements preserve eligible ULD identity through both hubs, retain cargo quantities and equipment tare, and only rebuild when the onward selection, unload point or aircraft requires it. Each source has one settlement per eligible movement and total recognized cents reconcile with frozen terms. The wider ULD lifecycle suite verifies a $0.00 Treasury bridge difference.

The existing Human and Otto paths both call the shared authoritative packer. Electronics tests cover identical manual selections, deselection, allocation with initial AWBs, preliminary and final output and reservation conflicts. DGR review appears separately from physically restricted and eligible selections through existing compact handling indicators. Scheduled ordinary, calibrated, individual and multi-group stock tests exercise the same generator policy. Existing DC-07C from upstream is outside this change. The only commercial basis for the fixtures is their frozen shipment terms. No economic or full-network flight replay was used.

## Read-only owner review and rollout

1. Download the owner-authorized Cargo Integrity v2 diagnostic from Staff before any inventory refresh. Keep it in a private workspace. Run `python tools/audit_station_uld.py /private/cargo.zip --station VHHH --destination PANC` and repeat for ZSPD. The report includes station and AWB, source groups, preserved declarations, package evidence, provenance, custody, compatibility reasons, and historical template candidates. A candidate is a review item even when a saved UN, packing instruction and section point to a particular handling code.
2. Separate ready native inventory from protected, reserved, committed, airborne and partner-controlled freight using the report and Staff stock view. Complete any station refresh only with existing owner-authorized inventory controls. Keep protected and in-transit freight in the original commercial and custody records.
3. Inspect newly generated eligible and review-required AWBs, and compare Human and Otto previews and released loadsheets for representative published sectors. Confirm the actual classification, package evidence, use of space, and both source and NOTOC integrity.
4. Observe automatic replenishment once the separate stocking-worker operations check is complete. Keep normal warehouse settings and targets in place. Wholesale inventory clearance is unnecessary.
5. Use the existing versioned release updater to deploy. Roll back to the previous healthy release with the existing rollback command, retaining shared data. Newly recorded evidence is additive. Older code can still honor the saved SHCs and protected shipment fields. Re-run the owner acceptance checks after rollback if any new freight was generated.

Historical AWBs and manifests are never rewritten by this PR. The read-only diagnostic reports missing evidence as unknown. The PR does not authorize staff inventory correction, a feature flag change, production deployment, or a merge.

### Proposed PAC Roadmap update

ULD-01B.2 — correct blanket electronics DG and VAL assignments, retain explicit declarations and special handling, and verify matched Hong Kong and Shanghai loads. Track live station acceptance and measured dispatch latency separately.

## Performance and technical disposition

The first matched PAC-PERF runs used 50, 100, 250 and 640 candidate AWBs in electronics-heavy and mixed pools. The runner overlaps Human preview and bookings, Otto planning and queued commits, ACARS live and checkpoint requests and normal stock windows against disposable databases. It records the response distributions, query and writer hold statistics, process CPU and peak RSS. Both arms recorded zero traced SQLite busy/locked failures. [First reference runs](evidence/performance/reference-electronics.json) · [Reference mixed](evidence/performance/reference-mixed.json) · [First candidate runs](evidence/performance/candidate-electronics.json) · [Candidate mixed](evidence/performance/candidate-mixed.json)

The historical PAC-PERF objective is no more than 10% p95 regression for the focused Human and ACARS traffic. On the first electronics-heavy run the Human preview changed from 629.4 to 689.7 ms and ACARS live update from 76.8 to 84.3 ms. Live-position read p95 rose from 81.9 to 107.1 ms. Mixed-run latency improved, but the difference between runs means the live-position result needs a repeat on less-loaded conditions. [Existing ULD verification thresholds](../uld-01b/verification.md)

The [initial PAC-PERF method](../uld-01b/verification.md) was repeated in reverse order with 20 rounds per window at 640 AWBs and the same prepared stock in each arm. The +10% p95 target is exceeded for the electronics-heavy Human preview and both live-position cases.

| Workload | Human preview p95 | ACARS live update p95 | ACARS checkpoint p95 | Live-position read p95 | Otto commit p95 |
| --- | --- | --- | --- | --- | --- |
| Electronics-heavy | 229.9 → 256.2 ms | 42.3 → 44.1 ms | 112.9 → 96.8 ms | 46.4 → 70.0 ms | 172.5 → 142.1 ms |
| Mixed | 286.1 → 250.2 ms | 78.9 → 44.3 ms | 106.9 → 106.8 ms | 38.4 → 45.4 ms | 197.5 → 88.5 ms |

The reverse electronics-heavy run recorded 2,834 → 2,720 traced SELECTs, maximum writer hold of 351.0 → 387.7 ms, peak RSS of 206,300 → 206,100 KiB, and process CPU of 143.1% → 147.6% of one core. The mixed run recorded 2,835 → 2,722 SELECTs, writer hold of 377.9 → 328.6 ms, peak RSS of 204,808 → 209,016 KiB and CPU of 146.3% → 141.2%. No repeat recorded a busy/locked database error or unexpected HTTP response. Both runs executed the same stock windows, Human booking operations, Otto commits and ACARS traffic.

Machine-readable repeats include query and writer hold counts, median and tail latencies, and separate classification, staff generation and background tender-batch samples. [Electronics-heavy reference](evidence/performance/repeat-reference-electronics.json) · [Electronics-heavy candidate](evidence/performance/repeat-candidate-electronics.json) · [Mixed reference](evidence/performance/repeat-reference-mixed.json) · [Mixed candidate](evidence/performance/repeat-candidate-mixed.json)

The direct authoritative release probe used the same 279,000 lb ceiling in both arms and measured classification, automatic allocation, three incremental selections, and preliminary and final builds separately.

| Candidates | Electronics-heavy automatic p95 | Mixed automatic p95 |
| --- | --- | --- |
| 50 | 0.25 → 0.53 s | 0.44 → 0.73 s |
| 100 | 0.46 → 1.76 s | 0.84 → 1.85 s |
| 250 | 1.18 → 5.64 s | 3.47 → 6.44 s |
| 640 | 3.14 → 16.27 s | 11.17 → 15.40 s |

The electronic 640-AWB arms each tried 640 full builds. A separate profiled candidate pass had 2,520 bounded layout attempts across those builds. Most of the additional work was in repeated piece placement and open-ULD fit checks. The profile includes instrumentation overhead. The probe files include per-phase CPU samples, SQLite statement counts, measured memory and attempts. [Electronics-heavy reference](evidence/performance/release-reference-electronics.json) · [Electronics-heavy candidate](evidence/performance/release-candidate-electronics.json) · [Mixed reference](evidence/performance/release-reference-mixed.json) · [Mixed candidate](evidence/performance/release-candidate-mixed.json) · [Profile](evidence/performance/automatic-profile.txt)

The isolated packaged-server check started upstream, upgraded to the candidate, and rolled back to upstream on a disposable shared data directory. Each version returned HTTP 200 at `/up`. The old shipment's handling and every declaration were byte-for-byte identical after upgrade and rollback. The new ordinary shipment, reservation, tracking, upload and sentinel fixtures were also intact after rollback.

### Packing performance addendum

The addendum preserves the corrected loadsheets and profiles the repeated layout work behind the original automatic allocation regression. The updated measurements, remaining performance gates, and deployment recommendations are in the [packing performance report](packing-performance.md).
