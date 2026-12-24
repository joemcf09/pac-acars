# Staff performance comparison

Baseline `3263f33` and corrected implementation `568ff56`. Each run used a loopback Flask server, the same seeded data, a signed-in Chromium context and five measured samples after one warmup. The seed includes 252 PIREPs, 50 additional pilots and 60 additional airframes. The initial measurement reloads the Staff workspace. The PIREP transition uses the cached overview.

Latency measures time until the page-specific content or first visible result, before the network-idle check used to count requests. Browser DOM and JavaScript heap values were collected after idle and a garbage collection. SQLite statement totals cover the measured HTTP requests, including existing startup and usage paths. Local timing can vary with Chromium, filesystem cache and other tests.

| Scenario | Median ms before → after | API requests | SQLite statements | DOM nodes | JS heap MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Initial Staff and PIREP Review | 2494 → 2426 | 8 → 8 | 596 → 596 | 3211 → 3214 | 5 → 5.02 |
| Feature Management | 122 → 112 | 1 → 1 | 6 → 6 | 1698 → 1731 | 5.06 → 5.07 |
| Site & Rules | 172 → 163 | 10 → 9 | 15 → 14 | 3600 → 3416 | 5.18 → 5.23 |
| Tours & Rotations | 162 → 206 | 1 → 1 | 14 → 14 | 2122 → 2199 | 5.19 → 5.21 |
| Fleet Management | 641 → 601 | 2 → 2 | 184 → 184 | 20977 → 20980 | 5.39 → 5.41 |
| Financial Overview | 133 → 152 | 1 → 1 | 13 → 13 | 3170 → 3173 | 5.36 → 5.38 |
| PIREP Review transition | 103 → 91 | 0 → 0 | 0 → 0 | 3211 → 3214 | 5.36 → 5.38 |

Peak Python process RSS was 147.6 MiB before and 152.8 MiB after over the entire Chromium audit. This measures the local test server and harness, separate from Chromium.

The Staff workspace regression test verifies that toggling navigation and crossing its responsive breakpoint makes zero API requests and retains an unsaved Site & Rules edit. The ACMI control requests a current state and confirmation token when opened. The Feature Management initial read includes ACMI state and audit events in its existing request.
Tours & Rotations took 44 ms longer to render at the median in this run, with the same request and statement counts. The revised table rendered 77 additional DOM nodes for its metadata and action grouping. Financial Overview took 19 ms longer with the same request and statement counts. Initial Staff load and the other measured transitions were faster in this sample. These local medians cover the synthetic workload and shared development machine.
