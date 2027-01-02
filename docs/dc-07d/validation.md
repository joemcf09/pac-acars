# DC-07D stocking validation and acceptance

## Controlled stocking

The upstream baseline is `6cf2d2394c639dd006d243e9174c71f5c92d91b7`. Validation used isolated copies of one seed database, with 6,055,000 lb on hand and no production data. Each arm used 39 existing published routes across 15 sampled origins, their configured PAC capacities and hub definitions, and the same UTC stocking clock. The 144 normal half-hour windows per arm spanned 72 hours. Each arm used the same limited test booking and arrival movements at 12-hour intervals. The exercise advanced warehouse stock and custody only. It did not simulate the flight network, fleet economics or cash flows.

Opening occupancies spanned empty to 260%. They included the listed major hubs and gateways and four representative domestic and smaller stations. Existing stock included freight for unrelated destinations, explicit onward and strategic routing, and synthetic interline, contract and reserved freight. At VHHH and ZSPD the configured additional strategic targets were 150,000 and 125,000 lb/day, respectively, with identical 60% North America, 25% Europe and 15% Asia shares. This evidence uses the repository's modeled capacities and synthetic movements.

- **A** uses upstream legacy soft capacity. A candidate run with legacy settings produced the same airport and market results.
- **B** applies Balanced hub through the network default.
- **C** applies Controlled outstation through the network default.
- **D** uses Balanced hub for existing PAC hubs and Controlled outstation for other stations, with Balanced hub overrides for ZSPD and RJAA. At hour 24, EDDF received a synthetic 180% custom ceiling while still above 211% occupancy.

The summed market targets match in every arm at each daily checkpoint. The hourly ledger reset follows the existing UTC-day accounting. Cumulative admissions start at fixture opening.

| Arm | Hours | Physical lb | Ordinary admitted lb | Strategic admitted lb | Compatible AWBs | Compatible lb | Published sectors with zero |
|---|---:|---:|---:|---:|---:|---:|---:|
| A | 24 | 6,350,766 | 860,888 | 50,184 | 288 | 3,332,263 | 1 |
| B | 24 | 6,265,315 | 796,847 | 28,774 | 280 | 3,246,812 | 1 |
| C | 24 | 6,169,418 | 707,702 | 22,022 | 265 | 3,150,915 | 1 |
| D | 24 | 6,253,822 | 785,354 | 28,774 | 278 | 3,235,319 | 1 |
| A | 48 | 5,591,299 | 1,132,998 | 89,520 | 360 | 3,614,977 | 1 |
| B | 48 | 5,486,610 | 1,054,943 | 62,886 | 349 | 3,510,288 | 1 |
| C | 48 | 5,380,891 | 960,833 | 51,277 | 338 | 3,404,569 | 1 |
| D | 48 | 5,478,831 | 1,047,164 | 62,886 | 349 | 3,502,509 | 1 |
| A | 72 | 5,352,849 | 1,293,656 | 120,287 | 397 | 3,765,313 | 0 |
| B | 72 | 5,275,195 | 1,238,697 | 97,592 | 390 | 3,687,659 | 0 |
| C | 72 | 5,167,471 | 1,144,061 | 84,504 | 378 | 3,579,935 | 0 |
| D | 72 | 5,256,748 | 1,220,250 | 97,592 | 388 | 3,669,212 | 0 |

Aircraft type lists and direct, onward and transfer counts are in the [market CSV](evidence/markets.csv). Route-compatible freight is the output of PAC's existing route and custody selection. An AWB may qualify for more than one service, so the aggregate compatible totals are across routes. The [airport CSV](evidence/airports.csv) includes physical and admission occupancy, effective factor and ceiling, headroom, daily market target totals, pressure-withheld pounds reported by the last ledger visit, tender packing rejections, whole-AWB rounding counts, and expired and withdrawn AWBs. The [stocking-window evidence](evidence/stocking-windows.json.gz) records sequence, SQL statements, worker and writer timings, strategic shares and balances, the original batch on interruption, and occupancy distribution at every checkpoint.

### Overstock and route availability

At 72 hours, Controlled had 185,378 lb less inventory than legacy across the 15 origins (3.5% less) and 4.9% less aggregate route-compatible weight. Mixed had 96,101 lb less stock (1.8% less) and 2.6% less aggregate compatible weight. These figures include matched depletion; the isolated profile effect varied by station. RJAA ended at 150.42% with legacy, 145.60% with Balanced or Mixed, and 132.56% with Controlled. EDDF's tighter ceiling preserved the opening excess and allowed intake again once existing stock moved and occupancy fell. KIAH began empty and all arms made the same first-day freight available on both KCVG and ELLX. Slowly depleted RCTP reached 90.10% under Legacy and 88.40% under Controlled or Mixed. MPTO–KMIA was identical at 72 hours.

![Physical occupancy at RJAA and ZSPD over three stocking days](stocking-occupancy.png)

The same two zero-inventory events occurred in every arm, RCTP–VHHH at 24 hours and MPTO–KMIA at 48 hours. Every sampled sector had compatible stock at 72 hours. Mixed still gave up meaningful weight on specific services. ZSPD–LIMC held 36,186 lb at 24 hours under Mixed versus 52,789 lb at baseline, about 31% less. At 72 hours Mixed held 89,901 versus 104,294 lb. RJAA–PANC at 72 hours held 137,711 lb under Mixed and 112,981 lb under Controlled versus 143,676 lb at baseline. For strategic or thinner routes with material decreases, preview Balanced or Legacy and verify live route-specific availability before any wider assignment.

| Hours | Arm | Below 60% | 60–<100% | 100–<150% | 150–<200% | 200–250% | Above effective ceiling |
|---:|---|---:|---:|---:|---:|---:|---:|
| 0 | All | 3 | 3 | 3 | 2 | 3 | 1 |
| 24 | A | 2 | 3 | 4 | 3 | 3 | 0 |
| 24 | B | 2 | 3 | 5 | 2 | 3 | 0 |
| 24 | C | 2 | 4 | 5 | 1 | 3 | 0 |
| 24 | D | 2 | 3 | 5 | 2 | 3 | 0 |
| 48 and 72 | A | 2 | 7 | 3 | 1 | 2 | 0 |
| 48 and 72 | B, C, D | 2 | 7 | 4 | 0 | 2 | 0 |

Above-ceiling airports appear only in that column. These occupancy bands summarize the fixture as observed at the checkpoints; an airport can cross a band between checkpoints.

### Strategic, custody and restart

VHHH admitted 70,722 lb of strategic stock over 72 hours in A, 61,104 lb in B or D and 51,414 lb in C. ZSPD admitted 49,565 lb in A, 36,488 lb in B or D and 33,090 lb in C. The reduction was at source admission. The region allocations and targets stayed saved as configured. Dedicated regression covers ordinary and strategic tenders competing for the same 2,300 lb of headroom and checks the existing proportional split and whole-AWB limits. A separate regression saves a lower ceiling after a batch interruption and verifies the original AWBs and reservation remain.

All five stocking arms completed 144 normal windows. Each arm resumed once after interruption following a durable two-AWB batch. Every checkpoint showed zero duplicate AWBs, recorded allowance overruns or missing intake receipts. Protected interline and contract rows and existing reservations matched their opening custody. Five AWBs expired through existing withdrawal rules in each arm. No administrative withdrawals occurred in the fixture. The timed operations checked live and persisted telemetry separately and reconciled completed Otto settlements to **$0.00** across the measured arms.

## Incremental performance

Three alternating upstream and mixed pairs used the existing PAC-PERF concurrent request harness, with 1,394 waiting AWBs and 15,787,657 lb per arm, loopback Waitress, an isolated two-CPU allocation, and 30 published services in the timed stock scope. The run combined warehouse summary, Demand Explorer, Human loadsheets and bookings, queued Otto releases, and ACARS live and checkpoint requests. Foreground endpoints have three observations per arm per pair and Otto releases have twelve. Worker measurements include time to revalidate; one first attempt in upstream and one in the candidate exhausted the existing revalidation budget under concurrent activity. No sampled request returned an unhandled SQLite busy failure. Stock SQL counts vary with tender count, so compare request-scoped SQL counts separately.

| Measurement | Change in candidate p95 across the three pairs |
|---|---:|
| Stocking wall time | −4.4% to −1.6% |
| Warehouse summary | −46.5% to +83.0% |
| Demand Explorer | −36.4% to +83.3% |
| Human loadsheet | −29.7% to +49.1% |
| Human booking | −2.7% to +19.8% |
| Otto enqueue | −58.7% to +67.8% |
| Otto authoritative commit | −49.3% to −29.5% |
| ACARS live | −54.6% to −4.9% |
| ACARS checkpoint | −2.0% to +194.9% |

The warehouse summary added one grouped membership read in the mixed profile. Demand Explorer added about four statements for membership and the physical and projected occupancy display. No profile database query runs inside the per-market evaluator. Authoritative stock writer hold remained below the existing absolute screen in both arms. A separate matched rerun again deferred one upstream window. Its normal retry committed that same cycle after competing writes had finished. The candidate completed all three first attempts in that rerun. The p95 objective was exceeded on several endpoints. These small concurrent samples support a conditional performance decision. Repeat on a representative host before acceptance and track inherited contention through PAC-PERF and Issue #288. [Response and SQL CSV](evidence/performance.csv) · [Per-window timings](evidence/performance-windows.csv) · [Aggregate reconciliation](evidence/performance-summary.json) · [Retry evidence](evidence/performance-retry.json) · [Issue #288](https://github.com/joemcf09/pac-acars/issues/288).

## Release checks and screenshots

Chromium coverage includes an authorized profile editor, preset cloning, invalid breakpoint rejection, draft discard, explicit save, group inheritance, individual airport override and removal, read-only preview, Demand Explorer visibility, observer permissions, and desktop, tablet and mobile widths. The screenshots use isolated PANC inventory. [Before desktop](screenshots/demand-before-desktop.png) · [After desktop](screenshots/demand-after-desktop.png) · [Before mobile](screenshots/demand-before-mobile.png) · [After mobile](screenshots/demand-after-mobile.png) · [Pressure desktop](screenshots/pressure-desktop.png) · [Pressure tablet](screenshots/pressure-tablet.png) · [Pressure mobile](screenshots/pressure-mobile.png).

The isolated server archive rehearsal uses the actual PAC archive builder and update and rollback scripts, a loopback service harness, and a shared installed test interpreter. It checks upgrade with the existing soft feature active, legacy fallback, save and persistence of a 150% custom ceiling, app and worker restart, actual native intake up to the lowered ceiling, hard-mode retention of the saved profile, legacy configuration restoration and binary rollback. The final candidate checks and artifacts are recorded on the [draft PR Checks tab](https://github.com/joemcf09/pac-acars/pull/293/checks).

## Acceptance decisions

| Area | Decision | Basis |
|---|---|---|
| Configurable warehouse pressure curves | GO | Validation, audit, editor, previews and scoped application exercised |
| Existing curve backward compatibility | GO | Legacy admission output matched upstream in the paired stocking exercise |
| Ordinary demand preservation | GO | Every saved fixture market target matched across arms |
| Strategic export preservation | GO | Configured commercial targets and region shares carried through; origin pressure reduced admissions as intended |
| Overstock control | CONDITIONAL GO | Fixture inventory fell under the proposed profiles; verify local turnover before wider use |
| Route-specific freight availability | CONDITIONAL GO | No additional zero-inventory checkpoints in the 39 sectors; several routes lost compatible weight |
| Inventory and custody integrity | GO | Protected records, daily allowances and traced reservations reconciled |
| Worker recovery | GO | All fixture interruptions resumed without duplicate intake or reset |
| Incremental performance | CONDITIONAL GO | Mixed p95 results require representative-host measurement |
| Technical merge readiness | CONDITIONAL GO | Review alongside the final hosted checks and explicitly disposition the latency findings |
| Owner production activation | NO-GO | Authorization and a representative acceptance window are still required |

Repeat the stocking comparison with the same Python dependencies PAC uses for its tests. Run `python docs/dc-07d/stocking_check.py BASELINE_CHECKOUT CANDIDATE_CHECKOUT OUTPUT_DIRECTORY`. The script copies the isolated starting database and exports separate arms and reconciliations. Execute the normal repository suites through `python tools/run_tests.py --no-ui` and `python tools/run_tests.py --ui-only`.
