# FIN-02 security and performance

## Access and data isolation

The CEO publication endpoints require an active website session tied to the same account that holds the protected CEO role and Site Administrator status. They recheck that authority before changing the store. Publication writes also require a session-bound CSRF token and the existing same-origin browser check. The delegated FIN-01 reporting grants stay read-only and independent of publication authority. The store is private. Public period identifiers are limited to closed fiscal edition keys in the manifest. Drafts, audit events, original calculation inputs and former artifact files have no public route. The public reader validates a field allowlist for each nested structure. Commentary and corrections are escaped as text.

Public requests return the same content for a signed-in pilot and an anonymous visitor. Successful responses use an ETag with `public, max-age=0, must-revalidate`. A revision or withdrawal takes effect on revalidation, and a withdrawn period returns 404. Errors and all private management responses use `no-store`. A conditional request still reads the small publication files and renders the template before returning 304. No database connection, financial aggregation or application hydration occurs on these paths.

Publication takes an exclusive local writer lock. A failure before replacing the manifest leaves the previous complete release visible. Tests covered conflicting publishes, a failure at manifest replacement, withdrawal, restoration, malformed records and failed input validation. Staging acceptance should confirm permissions and backup procedures on the actual persistent filesystem. The Windows locking fallback and abrupt host power loss were outside the Linux test environment.

## Measured results

The reproducible [benchmark](benchmark.py) used Flask’s actual in-process request stack with SQLite’s default delete journal. The runs used disposable synthetic data and a single pinned CPU per process on the development host. Browser network latency, a CDN and the hosting environment were outside this test. Wall-clock timing includes scheduler contention and CPU time is reported separately. Each warm public sample includes 24 requests. Pilot samples include 12. The cold sample is the first public request after app startup.

| Metric | 5,000 flights | 25,000 flights |
| --- | ---: | ---: |
| First public landing | 242 ms | 176 ms |
| Warm public landing p95 | 9.5 ms | 9.2 ms |
| Direct quarterly report p95 | 8.0 ms | 7.1 ms |
| Archived annual report p95 | 6.2 ms | 6.8 ms |
| Authenticated public landing p95 | 10.2 ms | 7.7 ms |
| Public conditional p95 | 7.4 ms | 3.6 ms |
| Four concurrent visitors, highest per-visitor p95 | 38.0 ms | 42.5 ms |
| Warm landing median process CPU | 3.3 ms | 3.3 ms |
| Operational SQLite connections and FIN calculations from public requests | 0 | 0 |
| Synthetic quarterly draft generation range | 54–95 ms | 261–265 ms |
| Synthetic annual draft generation range | 248–264 ms | 1.08–1.10 s |
| Pilot Finance FIN-01 p95 → FIN-02 p95 | 626 → 533 ms | 3,022 → 2,511 ms |
| Pilot Finance FIN-01 → FIN-02 median process CPU | 298 → 248 ms | 1,449 → 1,220 ms |
| Pilot Finance FIN-01 → FIN-02 SQL statements | 15 → 16 | 15 → 16 |
| Pilot bootstrap FIN-01 → FIN-02 SQL statements | 204 → 204 | 204 → 204 |

The largest of five stored artifacts was 1.3 KB. The public landing HTML was 9.7 KB and the measured Python allocation peak for a single landing request was 0.41 MB. Peak process RSS for the full benchmark, including setup, generation and pilot reporting, was approximately 100 and 143 MiB. Public traffic triggered no reporting code or SQLite activity. The concurrent synthetic writer recorded zero errors at both sizes. At 25,000 flights its p95 was 0.079 ms alone and 0.131 ms with four public readers sharing a CPU. At 5,000 flights the corresponding values were 0.125 and 0.129 ms. These short contention samples used local storage and a synthetic pilot-row update. FIN-01 already bounds staff report reads with a timeout. Draft generation may reach that limit on substantially larger or slower datasets. Public delivery stays independent of the calculation.

Pilot Finance adds one grouped query for signed wallet and company postings and skips the legacy per-flight cost JSON projection for summary-only pilot requests. The new history returns one monthly close per observed older month and one daily close per observed recent UTC day. At 25,000 flights the additive fields raised the response from approximately 625 KB to 627 KB. The retained per-flight compatibility timeline still dominates the payload and lifetime processing cost. No new Finance queries were observed during bootstrap. No reporting polling or automatic report loads were introduced.

Run from the repository root with `python docs/fin-02/benchmark.py --flights 25000`. For a comparable FIN-01 baseline, run the same benchmark and synthetic fixture from a disposable checkout at `9377c56` with `--pilot-only` and the same CPU allocation. Run on disposable data only.

## Verification coverage

- `test_fin02_publication.py` exercises FIN-01 metric projection, fiscal boundaries, private previews, approval, revision, withdrawal, concurrent requests, corruption and backup/restore. It also checks permission revocation, finance authority, database-free public browsing, exact treasury parity at equal snapshots, missing and future dates, privacy and read-only balances.
- `test_staff_finance_browser_fin02.py` verifies the public empty state, footer links, archive, annual and quarterly reports, revised and withdrawn releases, private CEO generation and preview, explicit approval, responsive themes and print layout. It verifies the original Pilot Finance route, exact profit share, treasury and its partial-coverage message, empty history, mobile layout and denied publication API.
- Existing Finance, staff controls, settlements, operational and ACARS tests remain part of the repository regression checks. The PR records the final exact-head results.
