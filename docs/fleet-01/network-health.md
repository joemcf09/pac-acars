# SOC Network Health

The Staff Schedules toolbar opens a read-only audit of the effective Basic and Advanced timetable. Staff can compare published and proposed networks and filter by service period, aircraft type and fleet division. Selecting an airport ICAO opens the existing schedule list with that airport filter. [Staff operating guide](../scheduled-operations.md#network-health)

| Desktop | Phone |
| --- | --- |
| [1600 px Chromium viewport](addendum/network-health-desktop.jpg) | [390 px Chromium viewport](addendum/network-health-mobile.jpg) |

The screenshots show an isolated fixture with missing directions, isolated links and a B744F arrival at KORD without an eligible departure.

## Full PAC catalogue replay

The replay migrated and published all **1,078 routes** from the repository’s `data/routes.json` as Basic services in a temporary SQLite database using SOC Legacy Migration. It used the tracked airport and fleet catalogues with no fleet overrides. The default report covered **28 December 2026 through 3 January 2027**. It found 336 airports in one mutually reachable component. Each airport had an inbound and outbound link. The 176 airports shown as limited all had exactly one inbound and one outbound airport connection. Examples include AGGH, BGGH and BGTL.

| Scope | Airports | Directed connections | Both directions at airport | No inbound | No outbound | Limited | Aircraft-type exceptions | Isolated components | No return path |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| All active types | 336 | 1,078 | 336 | 0 | 0 | 176 | 0 | 0 | 0 |
| B738F | 315 | 1,032 | 315 | 0 | 0 | 165 | 0 | 0 | 0 |
| B744F | 200 | 724 | 200 | 0 | 0 | 94 | 0 | 0 | 0 |
| PAC Heritage | 336 | 1,078 | 336 | 0 | 0 | 176 | 0 | 0 | 0 |

The [complete airport exception list](network-health-exceptions.csv) includes all 176 all-fleet findings and the filtered findings for owner review. These are results for the full tracked PAC route catalogue under the SOC migration rules. Current deployed revisions, company fleet overrides, cancellations and private commercial plans were unavailable to the replay. An authorized SOC staging snapshot is needed to verify those conditions.

## Performance

Measurements are wall-clock time for 12 serial authenticated Flask requests per filter, including the SQLite read snapshot, graph construction and JSON response. The Cloud workspace used an AMD EPYC 9V74 host with a four-vCPU quota, Python 3.12.14 and SQLite 3.53.1. The 31-day proposed run used the same 1,078 published services and an empty draft set. The mixed-model fixtures verify logic for dated sectors, and the elapsed measurements describe the full Basic catalogue.

| Request | Median | Slowest |
| --- | ---: | ---: |
| Published, 7 days | 221 ms | 318 ms |
| Published, 31 days | 201 ms | 268 ms |
| Proposed, 31 days | 225 ms | 314 ms |

Run the isolated replay from the repository root.

```sh
python tests/test_soc_network_health.py --catalogue /tmp/pac-network-health.json
```

The replay writes the report and individual request times to the requested path. It also compares the schedule, booking and operational tables before and after the audit.

## Implementation and verification

- SOC reads the applicable schedule revisions, draft documents, legacy links and dated cancellations in bulk. The existing operating calendar supplies each applicable Advanced sector. The audit builds unique directed edges and traverses the graph iteratively. The largest weak component is the reference network, and its largest strongly connected group is the reference for no-return paths. Airport code order breaks size ties.
- Aircraft eligibility follows the existing schedule equipment rules, including the current fleet’s retirement flags, runway and gravel restrictions, restricted or flexible assignment, and divisions. The analysis aggregates eligible types across connections. It treats nominal range as an advisory. A ferry option outside the timetable contributes no edge.
- A proposed draft overlays its applicable service from today or its requested start, whichever is later. Incomplete or ineligible drafts preserve their applicable released definition. A retained draft cannot revive a retired service. The audit compares topology over the whole selected period. It does not validate connections by layover time, aircraft rotations, tail availability, flight-number conflicts or release feasibility. Managed ACMI preparations remain in the commercial workflow. Legacy contract-linked SOC services require the existing ACMI inspection grant.
- The backend regression covers normal and one-way connections, a one-way link into a mutually connected group, duplicate frequencies, overnight multi-sector service, isolated components and a 1,500-edge chain. It tests aircraft-specific exceptions, fleet division filters, retirement, cancellation, seasonal validity, schedule model, draft overlays and SOC permissions. Chromium verifies the toolbar, filtering, airport drill-down, paging, hover or keyboard and touch help, and mobile layout.
- Earlier FLEET-01 acceptance remains documented, including the [25-service ABX import](csv-number-conflicts.md) and [nominal range verification](nominal-range.md).

The private PAC Roadmap is inaccessible with the available GitHub permissions. The proposed FLEET-01 entry is **SOC Network Health implemented in PR #240. Tracked catalogue audit and local performance verified. Owner review of a deployed SOC staging snapshot remains open.**
