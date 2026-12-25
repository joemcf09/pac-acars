# Verification and workload observations

Upstream baseline `cb71feb251aa710e25a46115c6040973d599e96d` passed all 191 non-browser test files in a clean isolated worktree. SOC-03 exercises the full packaged source plus isolated pilot, aircraft, cargo and Otto fixtures. Existing SOC, ACMI and Otto tests cover the dated and managed paths.

## Reconciliation with upstream

PR #223 merges upstream main at `d7cbc7e84164776f075fd222d5b20a685689d84e`, which includes the Otto homepage boards in #221 and advanced campaigns in #222. The two merge conflicts were the CI browser registrations and the public board in `app.py`. CI runs both browser suites. All Otto sources use the same privacy-filtered homepage projection. Advanced departures are deduplicated by their exact sector ID, and a retained dated sector stops advertising when its service becomes Basic.

The integrated fixtures exercise accepted cargo reports from Basic and Advanced human bookings, exclusion of both Otto sources from campaign progress, and a Basic Otto flight's public visibility across catalogue rollback. They also check that a legacy route already linked to an Advanced service is skipped by migration and that the existing sector records survive the migration. The catalogue findings and owner staging gates below still apply.

## Catalogue findings

The local preview read 1,078 routes and prepared 1,068 Basic drafts. An identical command replay returned the original result. The published and discarded draft cases retain their migration history. Ten routes had no eligible active listed type under the current range or runway settings.

| Routes requiring review |
| --- |
| PAC1215, PAC1216, PAC1306, PAC1377, PAC1474 |
| PAC3016, PAC3017, PAC5016, PAC6003, PAC7015 |

Confirm simulator aircraft suitability with the schedule owner before updating eligibility and publishing explicitly linked coverage. A clean staging cutover was exercised with an isolated source and published SOC coverage. Cutover of the full catalogue remains blocked by unresolved records and unpublished drafts.

## Request timings

Median of five warm Flask test-client requests using local SQLite and synthetic data. Baseline uses one Advanced through service. SOC-03 adds the full legacy migration inventory, including 100 published Basic services. Timing includes HTTP JSON processing inside the app. The workloads differ in catalogue size and the machine was also running tests, so these figures describe this run.

| Request | Upstream | SOC-03 |
| --- | ---: | ---: |
| Pilot Schedule Network, 25 results | 147 ms | 267 ms |
| Staff catalogue page | 71 ms | 84 ms |
| Advanced timetable, one-week range | 75 ms | 51 ms |
| Bulk validation, 25 Advanced services | 4.43 s | 4.43 s |
| Full legacy migration preview | New | 610 ms |
| Basic planner offer | New | 112 ms |

The isolated write prepared 1,068 drafts in approximately 0.57 s in the focused test. Basic timetable sector count stayed at zero. The tests use the real Flask and SQLite boundaries and local Chromium. Owner staging is needed for live simulator, dispatch and ACARS acceptance, SimBrief and Hoppie credentials, and a deployment-specific migration, backup and restore drill.
