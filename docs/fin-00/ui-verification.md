# FIN-01A visual verification

Each pair uses a 1440 × 1080 Chromium viewport and the same synthetic PAC fixture. The left column shows the FIN-01 implementation at `22a2086`. The right column shows FIN-01A. Select an image to view its full size.

| Reporting area | FIN-01 | FIN-01A |
| --- | --- | --- |
| Executive overview | [![Overview before](screenshots/fin-01a/before/overview.jpg)](screenshots/fin-01a/before/overview.jpg) | [![Overview after](screenshots/fin-01a/after/overview.jpg)](screenshots/fin-01a/after/overview.jpg) |
| Statements and financial position | [![Statements before](screenshots/fin-01a/before/statements.jpg)](screenshots/fin-01a/before/statements.jpg) | [![Statements after](screenshots/fin-01a/after/statements.jpg)](screenshots/fin-01a/after/statements.jpg) |
| Fleet economics | [![Fleet before](screenshots/fin-01a/before/fleet.jpg)](screenshots/fin-01a/before/fleet.jpg) | [![Fleet after](screenshots/fin-01a/after/fleet.jpg)](screenshots/fin-01a/after/fleet.jpg) |
| Network and cargo | [![Network before](screenshots/fin-01a/before/network.jpg)](screenshots/fin-01a/before/network.jpg) | [![Network after](screenshots/fin-01a/after/network.jpg)](screenshots/fin-01a/after/network.jpg) |
| ACMI and commercial | [![ACMI before](screenshots/fin-01a/before/commercial.jpg)](screenshots/fin-01a/before/commercial.jpg) | [![ACMI after](screenshots/fin-01a/after/commercial.jpg)](screenshots/fin-01a/after/commercial.jpg) |
| Cost analysis | [![Costs before](screenshots/fin-01a/before/costs.jpg)](screenshots/fin-01a/before/costs.jpg) | [![Costs after](screenshots/fin-01a/after/costs.jpg)](screenshots/fin-01a/after/costs.jpg) |
| Historical trends | [![Trends before](screenshots/fin-01a/before/trends.jpg)](screenshots/fin-01a/before/trends.jpg) | [![Trends after](screenshots/fin-01a/after/trends.jpg)](screenshots/fin-01a/after/trends.jpg) |
| Management scenarios | [![Scenarios before](screenshots/fin-01a/before/scenario.jpg)](screenshots/fin-01a/before/scenario.jpg) | [![Scenarios after](screenshots/fin-01a/after/scenario.jpg)](screenshots/fin-01a/after/scenario.jpg) |
| Transaction ledger | [![Ledger before](screenshots/fin-01a/before/ledger.jpg)](screenshots/fin-01a/before/ledger.jpg) | [![Ledger after](screenshots/fin-01a/after/ledger.jpg)](screenshots/fin-01a/after/ledger.jpg) |

## Dark theme and narrow mobile

[Dark mobile Overview](screenshots/fin-01a/dark-mobile/overview.jpg) and [Dark mobile Ledger](screenshots/fin-01a/dark-mobile/ledger.jpg) show the 390-pixel layout with PAC's fixed test-site banner. The newest-first ledger remains horizontally scrollable within its own table. Finance provides bottom clearance so the last control can scroll above the banner.

The capture walkthrough checked all nine reports at 390, 820, 1100, 1440 and 2560 pixels in both themes. It checked that report reflow and theming create no horizontal page overflow or clipped scorecard values. The Finance Chromium regression also exercises keyboard navigation, retained precision, signed loss and zero chart marks, unavailable comparison/cargo states, enabled and disabled ACMI, narrow layout, report errors and pagination/export authorization.

## Reproduce

```sh
python docs/fin-00/capture_ui.py --output /tmp/pac-finance-desktop --verify-layout
python docs/fin-00/capture_ui.py --output /tmp/pac-finance-mobile --width 390 --height 1170 --theme dark --staging-banner
python tools/run_tests.py finance_reporting staff_finance_browser
```

The capture tool creates a temporary logbook, blocks requests to external hosts and signs in with a synthetic fixture. It uses real Flask reports and Chromium. The browser measures report formatting and detached HTML parsing without layout or network time. For a before run, use the same capture script with a detached checkout of `22a2086`. It accepts an image output directory only and does not accept a database path.

## Request and rendering comparison

Each walkthrough made **nine Finance requests**, one for each selected report, including the explicit scenario submission. The combined JSON responses were 61,131 bytes before and 61,127 bytes after. Small differences reflect independently timed fixture runs. The backend, session authorization, report queries, response projections, CSV endpoints and schema are unchanged. The Finance browser regression confirms that inactive reports and unapplied control changes make no report requests. The same backend isolation tests still exercise bootstrap and ordinary pilot activity without opening a Finance snapshot.

The shared bundled assets grew by about 10 kB combined when gzip-compressed using the same local settings. This adds neither a dependency nor a separate script or stylesheet fetch. The following sampled client times are p95 in milliseconds across 30 format-and-parse operations per report, using the captured response. They exclude layout and network time and are descriptive for this synthetic fixture.

| Report | FIN-01 p95 ms | FIN-01A p95 ms |
| --- | ---: | ---: |
| Overview | 2.0 | 9.8 |
| Statements | 4.4 | 5.7 |
| Fleet | 7.4 | 11.1 |
| Network | 3.4 | 7.5 |
| ACMI | 1.2 | 5.0 |
| Costs | 4.0 | 3.3 |
| Trends | 11.1 | 9.6 |
| Ledger | 7.6 | 5.3 |

## Regression and acceptance

The FIN-01 backend and Finance Chromium tests passed before the refinement. The full local backend regression passed all 178 test files after implementation, and the expanded Finance browser regression passed. The hosted checks and operator disposition are recorded on [draft PR #209](https://github.com/joemcf09/pac-acars/pull/209). Follow the [operator guide](operator-guide.md#fin-01a-presentation-acceptance) on the authorized staging site.
