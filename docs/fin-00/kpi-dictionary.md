# FIN-00 — KPI dictionary

Status: A = AVAILABLE, D = DERIVABLE, P = PARTIAL, U = UNAVAILABLE, F = FUTURE DEPENDENCY. Availability means supported at the assessed source level, not verified production completeness. Each result returns unit, period, basis, coverage (eligible, covered, excluded), as_of, reason and status. Grouped metrics use same numerator/denominator scope. If denominator <=0 or unknown, return null with reason, not 0%. For known empty complete period report zero counts and sums. Signed USD simulation. Cost estimates: L = bounded indexed scalar aggregate/group; M = filtered JSON/ledger scan or stable joins; H = multi-period/complex cohort; N = no query until supported. Do not report a metric using guessed data.

Source shorthand (exact fields and timing in [inventory](financial-data-inventory.md)):
- **P** = priced operating scope PIREPs + completed system legs (filed_at / completed_at). **H** = accepted non-demo human PIREPs (filed_at). **S** = completed system legs (completed_at); report S separately.
- **J** = validated PIREP detail.economics.costs/operating_terms/fuel_settlement, or system detail.costs/inputs; no full track returned.
- **W** = signed wallet.time, amount, kind, pirep_id (only treasury trio for treasury).
- **L** = company_ledger.time, kind, amount, ref; all signed.
- **A** = airframes current status, asset_id, ownership, lease_rate, next_payment, lease_until, fuel_* fields; current snapshot only.
- **M** = maint.time/cleared_time/status, asset_id; aog_cases case history.
- **D** = SOC scheduled departure cohort, soc_sector/revision/cancellation/retention and PIREP mission_id = SOC:id plus detail.soc; exclude future/unmatured sectors, deduplicate stable IDs.
- **C** = cargo_shipments and cargo_movements; unique shipment/event identifiers and event/time, current status/station, weight, data; current inventory only absent reconstruction, do not sum AWB revenue.
- **K** = acmi_customers/contracts/terms/terms_models/tier_routes/history, valid effective contracts; award terms != actual operations.
Unless stated, apply period and attributable aircraft/type/route/category filters to P/H/S; W/L company-wide unless matched stable identity, not silently filtered. Current A/K/C are labeled as currently observed, not historical. Historic P/H/S/W/L coverage depends on retained data; all history is restatable. Cost bands are preliminary.

## Financial and statements

| KPI | Purpose and exact numerator / denominator (units) | Source, status, coverage/cost |
|---|---|---|
| Total operating revenue | Revenue generation: sum stored revenue for P ($); gross PIREP recognized result, not receivable | P A/L; exclude unpriced; show count |
| Scheduled, charter, mission, cargo, crew-placement revenue | Activity mix: mutually exclusive sum P revenue by frozen mission category/identity; cargo-tagged subtotal not additive ($) | P/J P/M; unknown labels unallocated; legacy contract is crew fee |
| Managed ACMI revenue | Sum one authoritative contract settlement per stable settlement ID ($) | K future operational and settlement data F/N; never rate × planned hours as actual |
| Flight operating costs | Sum stored cost for P ($); separate missing/null from 0 | P A/L for recorded; coverage and legacy coalesce bridge |
| Fuel, crew, maintenance, ownership, airport/landing, navigation, handling, incidents, other flight cost | Cost drivers: sum each stored numeric component, other = scalar cost less known components ($); airport fees only recorded lines, no imaginary category | J/P P/M; incomplete JSON residual; fee/incident breakdown only covered |
| Lease expenses | Signed negative net ledger lease/wet_lease amounts by kind ($ expense = -sum signed) | L A/L; upfront bundled costs and future terms not recognized |
| Company/crew costs | -sum signed W profit_share/base_pay/role_stipend; separate modeled crew, other wallet credit memo ($) | W A/L; not all wallet expenses, reconcile per_diem/campaign difference |
| Corporate operating adjustments | Signed L classified corporate transactions net; positive reductions acknowledged ($) | L D/L; unknown/unallocated explicit |
| Total operating expenses | Sum flight cost + treasury wallet expense - signed operating ledger adjustments ($) | P/W/L D/L; incomplete history flagged; company-wide only |
| Flight contribution / margin | R-C ($); 100*(R-C)/R (%) | P D/L; stored profit residual separate; R>0 |
| Management operating result / margin | R minus total operating expenses; 100*result/R | P/W/L D/L; simulation policy, company-wide; no capital |
| Net income | Actual accrual net income requires depreciation, gains, financing, taxes, liabilities | U/N; expose management result and legacy statement net labeled separately |
| Non-operating income/expenses | Signed L investing/unknown movements as separately displayed, do not imply net gains ($) | L P/L; classification approval, no cost basis |
| Opening/ending cash | Current starting capital + cumulative T(before endpoint) ($); closing = opening+T(period) | P/W/L D/H; reconstructed/restated, no true historical setting; no filtered balance |
| Operating cash inflow/outflow | Modeled flight R, cost, wallet and operating L proxy, not actual settlement receipts ($) | P/W/L P/L; signed correction residual explicit; actual cash U |
| Investing cash flows | Signed aircraft purchases/conversions/sales L ($) | L A/L; bundled costs not broken out |
| Financing cash flows | Sum explicitly recorded financing flow | U/N; no authoritative financing ledger |
| Net cash movement | T=sum stored profit - treasury W + signed L ($) | P/W/L D/L; matches legacy basis, not bank flow |
| Cash and cash equivalents | Simulated treasury only; no cash-equivalent account ($) | P/W/L P/H; current formula, no independent actual account |
| Aircraft acquisition/disposal | -sum purchase/conversion, +sum sale by period ($) | L A/L; not book value or gains |
| Aircraft asset value / other assets / equity | Historical acquisition values less depreciation etc. not stored | U/N; current eligible observed fuel value P/M; no total assets or equity |
| Lease commitments / liabilities | Current known rate, period, next payment, end date and known prepaid expiry; if both valid estimate remaining scheduled payment amount ($) | A P/L only current; variable/endless term or liability U; no historical snapshot |
| Average monthly operating expenses | Op expenses / elapsed calendar-month fractions (USD/month) | P/W/L D/L; zero/unknown interval null; management only |
| Reserve months | Current/ending simulated treasury ÷ positive avg monthly operating expense | D/L from prior; negative balance shortfall; restated proxy, not cash runway guarantee |
| Revenue/expense growth | R or positive E current minus comparable prior ($); 100*delta/prior when positive denominator | D/L; matched elapsed interval or full-quarter explicitly |
| Revenue / cost / profit per block hour | sum R, C, or R-C / (sum positive valid block_min / 60) ($/BH); same covered P rows | P D/L; report separate system and human; no zero or unmatched denominator |
| Treasury/transaction ledger | P contribution, W included kinds and signed L, row-level date/type/amount/ref, provenance; other wallet kinds memo | P/W/L D/M; composite key and stable keyset, no write/export without appropriate grant |

## Operational, fleet and network

| KPI | Management purpose and formula / unit | Source, status, limitations/cost |
|---|---|---|
| Completed flights | count accepted non-demo human report IDs; completed automatic ferry legs separately; show accepted failed/diverted outcomes not necessarily delivered | H/S A/L; distinct source,id, no demo/pending/rejected |
| Total block hours / average duration | sum valid nonnegative block_min/60; average = summed hours / count same valid flights | H/S D/L; modeled S separately, null unknown; count excluded |
| Carried cargo | sum nonnegative recorded payload_lbs on H cargo legs (lb, short tons /2000); not unique delivered tons | H P/L; check training/crew-only provenance; no AWB addition |
| Available cargo capacity | sum historically frozen eligible max_payload_lbs for covered flown cargo legs (lb); static cap vs usable mission capability labeled | J P/M; missing frozen cap excluded; not today's catalogue, not empty system positioning |
| Cargo load factor / payload utilization | 100*sum actual payload / sum matched frozen available payload for covered legs | H/J P/M; effective capacity limitation, never average per-flight ratios |
| Cargo ton-nm / tonne-km | sum covered payload_lb/2000 * recorded leg distance_nm; metric tonne-km = lb*0.00045359237*nm*1.852 | H P/L; flown vs planned distance provenance explicit, no duplicate AWBs; missing distance excluded |
| Available ton-nm | sum matched frozen capacity_lb/2000*distance_nm | H/J P/M; no capacity snapshot null |
| Aircraft utilization | sum block_hours for asset_id (and type/family) for period; per day = hours / covered available asset days | H/S D/L hours; historical available-day denominator P/H or U if no intervals |
| Fleet availability | current eligible available count / current in-service count (exclude retired/on order; report grounded/booked separately); historical available days / fleet days | A A/L current; history U/N absent transitions |
| Idle aircraft days | count available asset-days without qualifying movement, not days since last flight | U/N historical; current time since latest operation by asset D/M, not downtime |
| Maintenance downtime | union verified grounded/repair intervals clipped to period per asset, never sum overlapping cases | M P/H when actual downtime known; open/clear record alone != grounded interval |
| Maintenance expenses | stored maintenance/incident components plus specifically linked signed net AOG/insurance adjustment, no case estimate duplication ($) | J/L P/M; ambiguous registration refs unallocated |
| Fuel burn / efficiency | sum recorded/modeled fuel_used_lbs; lb/BH = burn/covered hours; lb/ton-nm = burn/covered ton-nm | H/S D/L; observed humans separate modeled S, fuel inventory used for expense not extra burn |
| Fleet acquisition, lease, ferry cost | LEDGER investment/lease outlay, flight ferry cost separately by attributable stable asset or unallocated ($) | L/P/S P/M; ref reuse; never attribute using present tail blindly |
| Ferry and repositioning | count H category Ferry, S legs, distinct S COALESCE(operation_id,id) repositionings; respective expense and hours | P/S D/L; group operation completed attribution; human vs modeled distinct |
| Scheduled service completion | distinct accepted eligible SOC sector IDs / mature eligible published sector count, with cancellations, pending, withdrawal, grace and retained counts separate | D P/H; service/day retention may support totals but not historic route-specific denominator; legacy U |
| Mission completion | distinct eligible completed mission identities / durable offered or assigned mission identities (define booked cohort) | H/jobs/live_missions P/H; inventory is mutable, many offers not retained; no fabricated denominator |
| On-time performance | distinct eligible SOC accepted legs with valid observed OUT/IN on/within clearly configured tolerance vs scheduled dep/arr / matched valid matured legs | D/H/J P/M; missing OOOI excluded and counted; approved tolerance required; manual and legacy not assumed |
| Route/service economics | count, sums R,C,R-C, block hours, covered payload, revenue/cost per BH by directional dep-arr; number/service via stable historical SOC id | P/H/S D/M for directional route, P/M SOC and legacy labels; all unallocated corporate cost shown separately |
| Revenue per revenue ton-nm (yield) | eligible proven cargo revenue / matched cargo ton-nm ($/short ton-nm); no crew-placement or noncargo revenue | P/H/J P/M; revenue per kg analogous on covered payload; no AWB-only assumptions |
| Cost per available ton-nm | sum eligible matched cargo-leg costs / available ton-nm | P/J P/M; stable ceiling and cost required |
| Break-even cargo load factor | homogeneous scenario: attributable fixed flight cost ÷ ((yield per ton-nm - variable cost per ton-nm) * available ton-nm); requires positive marginal contribution | P/J P/H scenario only when explicit assumptions and cost classification, not audited historic actual |
| Cargo demand vs deployed capacity | unique measured ordered weight eligible for lane vs matched actual available capacity, period and custody cohort | C/H/J F/H for reliable demand; existing generated stock vs flown capacity only P/M labeled proxy |
| Unserved demand | distinct qualifying ordered fragments outstanding at cutoff, weighted by gross lb; not sum all shipment states or movements | C P/M current; historical F/H pending verified custody and conserved demand |
| Missed delivery commitments | distinct eligible promise-bearing shipment/fragment missed explicit promise by cutoff; total eligible promises denominator if rate | C P/H with validated promise and delivered event; legacy aging conflates dwell/deadline, #208 not merged |
| Regional/base/division/type/family breakdown | same grouped metrics with stored historical attributable key or explicit unknown; no reassignment | P/J/H P/M; directional airport pair stable; current taxonomy only if labeled as such |

## ACMI, costs and strategic trends

| KPI | Calculation / purpose | Source / feasibility |
|---|---|---|
| Contract/customer counts, active terms, expiration/renewal dates | count distinct awarded valid contracts per customer; compare end date against as_of, tiers and term effective bounds | K A/L commercial only; future activation status distinct |
| Contracted hours / guaranteed minimum | sum explicit frozen enforceable period targets or guarantees only when terms define exact minimum; planned target and rate × target projection labeled assumption | K P/M; not guaranteed revenue if target not guarantee; flexible frequency/order quantities distinct |
| Actual block hours / contracted fulfillment | sum accepted credited mins/60, ratio vs eligible target; one approved sector/obligation once | K future PR3–7 F/N; no route heuristic |
| Contract revenue, costs, margin, per-BH | actual eligible settlement ID sum, cost responsibilities and attributable cost; (R-C)/R when R>0 | PR8 F/N; avoid treating inbound wet lease as customer ACMI or ordinary crew placement |
| Guaranteed minimum realized, penalties/incentives/credits | signed actual settlement adjustments once, separate projection and actual | F/N; K terms only P |
| Committed fleet capacity and utilization | eligible actual committed asset-days and credited hours by contract; capacity booked/delivered vs shared | PR3/7 F/N; K authorized dedicated quantity/eligible types as terms only A |
| Service service-level performance | matured obligations fulfilled / matured count, weighted accepted minutes; cancellation/pending separate; different model units | PR4–7 F/N; future contract-specific denominator |
| Customer concentration | settled revenue by stable customer / total settled ACMI revenue; top-N, optional sum squared shares | F/N actual; K planned exposure by explicit commitments P/M (no conflation) |
| Own-account vs ACMI contribution | separate stable recognized commercial scope, R-C per BH and hours | F/N actual comparison; existing partner crew placements distinct A/P |
| Fuel price and quantity cost drivers | recorded fuel cost / covered burn, then matched price-volume bridge ΔC=(q1-q0)p0 + q1(p1-p0) for like units; weighted average basis not current pump quote | J/H P/M; fuel method mix, coverage and unexplained residual visible |
| Activity and unit cost drivers | C1-C0 = (BH1-BH0)*(C0/BH0) + BH1*(C1/BH1-C0/BH0) when >0; within type/route mix, residual for new/disappeared groups | P D/M; modeled vs human split. Stage mix at common baseline, do not imply causality |
| Maintenance events / acquisitions / leasing / reposition | period net categorized expense & separately investing cash movement; per BH & per flight same covered rows | J/L/P P/M; no case quote duplicate, unknown attribution unallocated |
| Trends | each quarter repeat same metric/version and coverage, up to eight+ quarters; compare matched QoQ/YoY, positive baseline growth; no averaging ratios across quarters | inherits respective status/cost H; omit unavailable quarterly series points |
| Scenarios | baseline valid metric plus explicit hypothetical delta (fuel %, hours, payload, rate, cost, frequency, acquisition/lease, retirement, loss/new customer) in memory; show sensitivity and assumptions | D/M for supported input assumptions; estimate only, no settlement or guaranteed outcome; future dependencies cannot be actuals |

Every source and formula is deliberately linked to the reporting model. Filters are capabilities, not permission bypass; unknown bucket is part of reconciled totals. Engine should expose metric metadata programmatically and use dictionary as acceptance contract.

## FIN-01 implementation coverage

Overview, Statements, Fleet, Network, Commercial, Costs, Trends and Ledger implement the available scalar and covered weighted families above. The report exposes relevant basis notes, comparison bounds, source/date coverage and coverage counts. Historical aircraft and route contributions do not allocate corporate postings. Current lease payments and expiry are shown when present. Direct duration, yield, capacity and cost division only use matching numeric evidence. Detailed cargo and cost trends cover the same eight-quarter horizon through explicitly selected two-quarter windows.

DC-01 supports observed unreserved station stock, new station dwell evidence, original/missing promises and accepted retained shipment delivery records. It does not supply historical station inventory, distinct shipper obligation fulfillment, or conserved original volumes across all legacy recoveries. Mission identities have an observed completed count only. Published dated service completion uses exact sector IDs, retained service/day totals and current maturity policy. On-time service, available-aircraft-day rates, historical downtime and ACMI actuals remain unavailable.
