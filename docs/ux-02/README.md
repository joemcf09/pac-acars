# UX-02 verification and owner handoff

## Baseline assessment

Baseline was upstream main at `71f4e3754c64ac3b5e35b89e852f06f690a64dfc` (DC-03A, #236). The Staff tab used `GET /api/staff/network-dashboard?days=30`, one permission-checked read-only SQLite snapshot and a 30-minute cache. Its 7-, 30- and 90-calendar-day windows included the partial UTC day. It rendered six KPIs, a human flight activity chart, a fleet and freight snapshot, ten lanes, twenty stations, and descriptive observations at the bottom.

The flight, station and lane SQL read only `pireps`. Completed counts, plotted activity, leg freight, movements and lanes therefore excluded Otto. Accepted incident minutes could enter block hours. The waiting and delivery figures came from `cargo_shipments`, so a final shipment delivery recorded by Otto could contribute. Neither historical fleet utilization nor financial reporting existed. Fleet availability was a stored status count with a separate AOG category. The baseline shared query was indexed by accepted PIREP filing time. Legacy cargo used one inventory query, including delivered history outside the selected period for its waiting calculation.

Current uses the existing destination and compact chart rendering. The [operator guide and metric matrix](../network-dashboard.md) define the new coverage, data authorities, permissions and reconciliation boundaries.

## Concurrent work

Reviewed the latest upstream PR state before implementation.

| Workstream | Baseline and expected interaction |
| --- | --- |
| Cargo stock and settlement | DC-FIN-01 [#218](https://github.com/joemcf09/pac-acars/pull/218), DC-03 [#231](https://github.com/joemcf09/pac-acars/pull/231) and DC-03A [#236](https://github.com/joemcf09/pac-acars/pull/236) were merged. Uses ledger and deadlines as retained. DC-03B [#237](https://github.com/joemcf09/pac-acars/pull/237) and DC-04 [#238](https://github.com/joemcf09/pac-acars/pull/238) were open. Reconcile any new classification and Interline corrections after those features merge. |
| Otto | Initial Staff operations [#219](https://github.com/joemcf09/pac-acars/pull/219), authorization [#220](https://github.com/joemcf09/pac-acars/pull/220), positioning and assignment [#225](https://github.com/joemcf09/pac-acars/pull/225), [#228](https://github.com/joemcf09/pac-acars/pull/228) and consolidation [#232](https://github.com/joemcf09/pac-acars/pull/232) were merged. Reporting uses the settlement row and modeled block time. Priorities remain in the existing Staff workflow. |
| SOC, fleet and maintenance | [#223](https://github.com/joemcf09/pac-acars/pull/223), [#224](https://github.com/joemcf09/pac-acars/pull/224), [#226](https://github.com/joemcf09/pac-acars/pull/226), and [#235](https://github.com/joemcf09/pac-acars/pull/235) were merged. FLEET-01 [#240](https://github.com/joemcf09/pac-acars/pull/240) was open. Retest eligibility against its final predicates. |
| ACMI and Finance | ACMI commitments and operational planning [#211](https://github.com/joemcf09/pac-acars/pull/211), [#212](https://github.com/joemcf09/pac-acars/pull/212) and FIN-00/01 [#209](https://github.com/joemcf09/pac-acars/pull/209) were merged. ACMI-04A [#239](https://github.com/joemcf09/pac-acars/pull/239) and FIN-03 [#241](https://github.com/joemcf09/pac-acars/pull/241) were open. No future contract accounting or repricing is inferred. |
| Staff shell, reviews and actionable badges | UX-01 [#215](https://github.com/joemcf09/pac-acars/pull/215), UX-01A [#216](https://github.com/joemcf09/pac-acars/pull/216), UX-01C [#229](https://github.com/joemcf09/pac-acars/pull/229), UX-01D [#234](https://github.com/joemcf09/pac-acars/pull/234) were merged. Existing routes, breadcrumbs and authority boundary remain in use. Exception and ACMI counts reuse the same providers as the badges. |

Git merge-tree checks were clean against the reviewed heads of #237, #238, #239, #240 and #241. These checks compared source changes without incorporating the branches into UX-02. Runtime coverage for the still-open features remains dependent on their final implementations.

## Verification

- Full local backend runner passed 217 of 217 test files with local loopback proxy bypass. The focused 11-test dashboard suite also passed after the final reporting changes.
- Focused real Chromium verified period and source changes, refresh, chart reconciliation, station sorting, stale and denied states, theme, and 390, 768, 1024, 1440 and 2560 pixel widths.
- Dashboard tests compare stored Finance totals and coverage to the Staff Finance provider, fingerprint the disposable logbook around collection, and verify the read-only connection and writer interruption. The restricted Finance test verifies the separate authority and cache scope.
- The broad local browser suite found an Otto home-board failure. The empty-arrivals caption assertion failed identically in isolated reruns at the upstream baseline and UX-02. The failure occurs on the home page before dashboard navigation.
- See [measured performance and limits](performance.md) and [benchmark results](performance.json). Long-window cold performance at the largest synthetic size remains an owner acceptance item.

## Screenshots

| View | Baseline | UX-02 |
| --- | --- | --- |
| Desktop with Staff navigation | [Before](screenshots/before-desktop.png) | [After](screenshots/after-desktop.png) |
| Mobile dark theme | [Before](screenshots/before-mobile-dark.png) | [After](screenshots/after-mobile-dark.png) |

Screenshots come from isolated Chromium fixtures. Baseline shows its original default. UX-02 shows the 7-day combined view and an Otto sample.

## Owner staging acceptance

- [ ] Compare one selected week with the human feed and Otto history, including an expedited arrival and a positioning leg.
- [ ] Verify a final multileg AWB, a late shipment with a known promise and an older AWB with no promise against Cargo Demand and shipment tracking.
- [ ] Compare readiness at a station with an assigned tail, maintenance restriction and ACMI commitment against the existing Fleet, Maintenance and ACMI views.
- [ ] Compare stored revenue, direct costs and coverage against Staff Finance using matching UTC boundaries. Verify an authorized Staff Observer and a restricted role with the intended production grants.
- [ ] Check that management links open the corresponding station search, Fleet, Maintenance, SOC, Exceptions and ACMI workspace when available.
- [ ] Check the mobile dark theme and expanded Staff navigation with a representative staging snapshot.
- [ ] Review final-head CI and approve through the usual owner workflow. Owner controls merging and deployment.

## Private PAC Roadmap

The GitHub integration denied access to the [private PAC Roadmap](https://github.com/users/thunder175/projects/2) for both available credential bindings. No private project mutation was possible. No additional PAC-PMO-02 instructions were present in the checked-out repository. The proposed UX-02 entry is **Draft ready for owner staging review**, with this PR, this verification handoff and the final-head checks as evidence. Use the existing UX-02 item and retain its owner-managed status.
