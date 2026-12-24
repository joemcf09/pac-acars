# UX-01 verification and compatibility

## Authorization and configuration

The workspace reuses the signed-in pilot's current capabilities and Observer status. Preference values are per-account page IDs, group IDs and compact layout state. They are checked against the current registry after sign-in. The registries are presentation and configuration metadata. Existing Staff route gates and each module's action guard continue to enforce access.

`GET /api/staff/features` and `POST /api/staff/features` are classified as privileged Staff routes. They require an active Site Administrator website session. POST adds same-origin checking and session-bound confirmation, and rechecks the account under SQLite's writer transaction. No feature path accepts a filename, command, credential, arbitrary JSON setting or free-form configuration source. A response carries only the registered feature metadata, allowed states and bounded recent feature audit entries. Responses are private and use no-store.

Direct changes use the private settings file and existing atomic replacement. The existing Staff Roles audit records changes from the new workflow and the legacy settings API. Confirmation checks the setting and prerequisites against the corresponding audit revisions. A stale transition cannot overwrite a recent change from either UI. A repeated no-op with a current revision records no duplicate transition. A server edit can change effective state outside website audit and revision coordination. The deployment and backup operator should coordinate those edits separately.

The existing SOC transition, approval and rollback checks stay in the existing scheduler API. Site Administrators without the protected CEO authorization can inspect mode and policy. Interline service configuration and fuel policy remain in their existing workflows. The ACMI feature status uses the baseline resolver. The optional ACMI editor link requires the installed #214 renderer and its existing CEO-plus-Site-Administrator gate.

## Pull request compatibility

| Workstream | Exact tested or reviewed head | Integration result and remaining work |
| --- | --- | --- |
| Staff Roles #189 and #190, ADM-01 #206, FIN reporting #209, SOC #196 and #198, OCC #200/#201/#204, DC-01 #208, Dynamic Fuel and Automated Ferry | Included in upstream `9377c56` | Covered as baseline components. The focused audit compares the unchanged Staff routes and asserts the new privileged operations explicitly. |
| Airline Identity #177 | `2b0dd5641d56cfca722b5e0697e2aa2d226bee54` | Dry merge reported conflicts in shared application and CI/runner files. Resolve both applications' registrations and retain both test lists before a combined browser pass. |
| Investor Relations #210 | `679452329c0bdae6f20cf009c0200187e681c56b` | Dry merge reported overlap in the observer and test route inventories, app shell, shared CSS and test runner. Preserve CEO-only publication within the existing Finance report selection. |
| Aircraft commitments #211 | `c5419154382e137d76bf04b0e34631b7a52c6d87` | The initial stacked #212 integration passed its targeted tests. The amended Airframes renderer overlaps the commitment column. Keep assignment actions under the current contract's Inspect workspace. |
| ACMI/SOC operational planning #212 | `493ea004d23a3141508cf7bf26ec02eb59c78f9e` | Includes #211. The initial integration passed ACMI administration, aircraft and operational planning tests. The final dry merge reports the amended Airframes renderer overlap. Keep preparation, approval and publication distinct. |
| Cargo Demand Explorer #213 | `800ecc4d0846325026e89c63d5ed5d5a7ef43084` | Dry merge flagged `09-staff.js`, route inventory and the test runner/CI lists. Register the existing Explorer renderer under Cargo & Commercial with its existing view and participation capabilities. The direct legacy directional-demand setting does not activate its generator. |
| ACMI administration #214 | `70c5ea31ead84b5a55be782d642737f590b9363a` | Requires reconciliation in app registration, observer inventory and legacy tab wiring. Reuse its endpoint, editor and audit. The UX-01 link recognizes the editor when installed. A detached integration passed server tests and Chromium enable/disable with updated menu availability. |
| Otto Staff Dispatch and Deployment Manager | No corresponding implementation in the upstream baseline or open upstream PRs | Their navigation entries are conditional on future implemented routes. |
| Interline Bridge | Existing PAC integration at `9377c56` | PAC's current authorized Bridge configuration remains at Site & Rules. The linked service is independent of this patch. |

Settle #211 before #212 as the stacked PR requires. Reconcile shared navigation and route inventories after merging any overlapping draft. For a single staging acceptance branch with centrally reachable ACMI administration, integrate #214's handler and dedicated authorization first. Re-run exact combined heads for each merge sequence actually chosen. Production activation is an owner operation after acceptance.

## Owner acceptance

On isolated staging, sign in as the CEO, a delegated Site Administrator, an Observer and a Scheduler or Dispatcher. Open a long operations page and the Shop on desktop and mobile, verify the backlinks and history, and confirm the Observer remains read-only. Use one reversible feature change with a reason, reload from a second session, confirm a previously active booking still appears, and reverse the change. Review SOC readiness and rehearse legacy rollback under the existing authorized cutover procedure. Test the #214 switch and reserved ACMI operations on the integrated branch once its functional PR is included.

## Synthetic performance comparison

Chromium 1259 ran against local Flask with separate temporary SQLite databases, the same reporting fixtures, 50 additional synthetic pilots, and 60 synthetic airframes. The first iteration was excluded and the table reports the median of three subsequent iterations. Requests include local API traffic during the interaction. SQL includes all SQLite statements observed during that interaction. The test ran alongside other local verification, so use the measurements as a workload sample. Reproduce with `docs/ux-01/benchmark.py`.

| Interaction | Baseline time / API requests / SQL statements | UX-01 time / API requests / SQL statements |
| --- | ---: | ---: |
| Staff and PIREP queue | 6,092 ms / 8 / 785 | 4,810 ms / 8 / 785 |
| Shop Management | 1,382 ms / 12 / 217 | 532 ms / 1 / 5 |
| Fleet airframes after overview loaded | 2,654 ms / 0 / 0 | 956 ms / 0 / 0 |
| Scheduled Operations Center | 410 ms / 3 / 14 | 377 ms / 2 / 7 |
| Financial Overview | 789 ms / 2 / 119 | 605 ms / 1 / 23 |
| Feature Management | Unavailable | 437 ms / 1 / 6 |
| Disable new Shop purchases | 697 ms / 2 / 38 | 851 ms / 2 / 13 |

Shop and Finance no longer open another page as a side effect of expanding a group. The feature change includes a confirmation with a reason, revision validation and a read-back of history and current state. That interaction took 154 ms longer in this sample while issuing fewer SQL statements. No measured navigation route added polling.

## Screenshots

- Staff workspace [before](screenshots/staff-before.jpg) and [after](screenshots/staff-desktop.jpg).
- Shop Management [before](screenshots/shop-before.jpg), [after](screenshots/shop-desktop.jpg), and [collapsed navigation](screenshots/shop-collapsed.jpg).
- Feature Management [desktop](screenshots/features-desktop.jpg), [ultrawide](screenshots/features-2560.jpg), [tablet](screenshots/features-768.jpg), and [mobile](screenshots/features-390.jpg).
- [Feature confirmation](screenshots/feature-confirmation.jpg) and [recent history](screenshots/feature-history.jpg).
