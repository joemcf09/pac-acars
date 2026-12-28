# ACMI-04A verification

## Browser captures on synthetic fixtures

| View | Upstream main | ACMI-04A |
| --- | --- | --- |
| Customer branding | [Customer editor](screenshots/before-customer-editor.png) | [Customer inspection](screenshots/after-customer-branding.png) |
| Livery selection | [Single selector](screenshots/before-livery-selector.png) | [Search and aircraft grouping](screenshots/after-livery-selector.png) |
| Contract inspection | [Awarded contract](screenshots/before-inspection.png) | [Coverage](screenshots/after-coverage.png), [readiness](screenshots/after-readiness.png) |
| Operational planning | [Approved preparation](screenshots/before-planning.png) | [Approved preparation](screenshots/after-planning.png) |
| Narrow display |  | [Delegated contract editor](screenshots/after-mobile-editor.png) |

## Synthetic performance comparison

Each checkout used a fresh SQLite fixture with an awarded Shared Fleet Fixed Timetable contract, one approved sector, and 10,000 synthetic historical PIREPs. Each sample performed a warm authenticated Staff inspection with the approved plan selected, using the Flask test client.

| Revision | Samples | Median | 95th percentile |
| --- | ---: | ---: | ---: |
| Upstream `71f4e37` | 100 | 9.22 ms | 13.69 ms |
| ACMI-04A implementation | 100 | 10.15 ms | 13.28 ms |

The median increased by 0.93 ms in this fixture. It includes coverage and readiness projection, without historical PIREP aggregation. The test did not measure high-cardinality contracts, concurrent writers or production latency.

## Automated checks

The synthetic ACMI regression exercises logo revisions and permissions, legacy retirement against populated data, injected rollback, repeat initialization and backup restore, protected cancellation and ACARS filing, three-digit SOC policy, explicit lifecycle approvals, and all 12 service, aircraft and scheduling-default combinations. Existing integration suites cover cargo, Interline, Otto, maintenance, finance, Staff and the ordinary scheduling cutover. Consult the draft PR for the final suite and hosted check results.

The local Otto browser comparison reproduced the Arrivals and active flights assertion on upstream `71f4e37`. Owner staging should still confirm the route using the actual site's policy and data.
