# Verification and workload observations

Upstream baseline `cb71feb251aa710e25a46115c6040973d599e96d` passed all 191 non-browser test files in a clean isolated worktree. SOC-03 exercises the full packaged source plus isolated pilot, aircraft, cargo and Otto fixtures. Existing SOC, ACMI and Otto tests cover the dated and managed paths.

## Reconciliation with upstream

PR #223 merges upstream main at `d7cbc7e84164776f075fd222d5b20a685689d84e`, which includes the Otto homepage boards in #221 and advanced campaigns in #222. The two merge conflicts were the CI browser registrations and the public board in `app.py`. CI runs both browser suites. All Otto sources use the same privacy-filtered homepage projection. Advanced departures are deduplicated by their exact sector ID, and a retained dated sector stops advertising when its service becomes Basic.

The integrated fixtures exercise accepted cargo reports from Basic and Advanced human bookings, exclusion of both Otto sources from campaign progress, and a Basic Otto flight's public visibility across catalogue rollback. They also check that a legacy route already linked to an Advanced service is skipped by migration and that the existing sector records survive the migration. The catalogue findings and owner staging gates below still apply.

## SOC-03A staging policy reconciliation

The SOC-03A upstream baseline is `181233b5b959cfd67f7fb834725b7c10eb2897a3`, which includes merged PR #223. The scheduling configuration endpoint previously used the authority guard for changing Site Administrator grants. That guard required both the Site Administrator flag and the protected CEO role. The scheduling endpoint now uses the active Site Administrator flag or the protected CEO role, including when the account also has delegated or Observer positions.

The packaged catalogue has 1,078 records with numbers from PAC1001 through PAC7037. The staging configuration supplied by the owner allows PAC101–799 in four blocks, PAC801–899 for DOD, and reserves PAC900–999. SOC-03 treated a route outside those allowed blocks as a number conflict even after recognizing its own source identity. The supplied blocks reproduced the reported staging counts using the actual packaged routes and fleet references and one representative existing Advanced link. The full staging database and linked service record were not needed to reproduce the aggregate, and were not available for a production-state comparison.

| Result after verified bulk publication | Routes |
| --- | ---: |
| Total legacy source records | 1,078 |
| Existing Basic coverage in the reconstructed input | 0 |
| Existing Advanced coverage | 1 |
| Newly published Basic services | 1,067 |
| Original numbers retained by grandfathering | 1,067 |
| Genuine number conflicts remaining in this configuration | 0 |
| Invalid operational references remaining | 10 |
| Uncovered legacy routes | 10 |
| Duplicate services created on replay | 0 |
| Existing flight numbers changed automatically | 0 |

The isolated run prepared the 1,067 drafts in about 0.5 seconds and published them in about 1.1 seconds. A separate case with a distinct live booking using a differently formatted legacy number remained blocked. An ACMI allocation still blocks a matching number. The tests use SQLite and synthetic aircraft, pilot and cargo records and leave production data untouched.

The ten unresolved records have a genuine range failure against the packaged simulator fleet configuration. Each uses B77F, configured at 5,000 NM. The current fleet catalogue returned no eligible alternative for these endpoints.

| Source | Airports | Distance |
| --- | --- | ---: |
| PAC3016 / PAC1215 | LIMC–SBGR / SBGR–LIMC | 5,121 NM |
| PAC3017 / PAC1216 | SBKP–LIMC / LIMC–SBKP | 5,122 NM |
| PAC5016 / PAC1306 | FACT–EHAM / EHAM–FACT | 5,231 NM |
| PAC6003 / PAC1377 | VHHH–LIMC / LIMC–VHHH | 5,052 NM |
| PAC7015 / PAC1474 | KLAX–RKSI / RKSI–KLAX | 5,197 NM |

Review an approved simulator fleet performance reference or an eligible aircraft before correcting each linked service. If the current range limit is confirmed and the fleet has no alternative, the schedule owner must decide how to cover the lane. Migration leaves the source routes, endpoints and numbers intact.

The renumbering tests cover immediate Basic and future-effective Advanced revisions. They exercised old dispatch and flight numbers through ACARS and PIREP filing, old Otto commitments through settlement, conflicting reuse of a held number, and completed-operation reporting by stable service ID. Restore retained the original migration ledger, source numbers and existing Advanced sectors.

## SOC-03B retired aircraft

With B722F and B733F marked retired in an isolated copy of the fleet configuration, the complete catalogue of 1,078 routes produced 734 eligible routes with retirement notices, 1,068 published Basic services, and the same ten unresolved range failures above. All 734 exclusions appear in the route-level audit. New terms retain the eligible source preferences. OTTO-01F permits additional suitable aircraft in Flexible releases. With the representative PAC1022 Advanced link used in the SOC-03A fixture, 733 affected Basic routes are published and that route remains covered by Advanced.

The remediation regression exercises a previously migrated and renumbered service, an unrelated service, an open draft, and a route with no active eligible aircraft. It checks that confirmation and replay preserve prior revisions, route mappings, bookings, Otto flights, ACMI commitments, PIREPs, financial records, and the source catalogue. Separate tests distinguish an all-retired assignment from genuine runway, range, and missing-reference failures.

## SOC-03C combined scheduling

The consolidated SOC-03B/03C draft uses upstream main at `f2881fe42ff1dd1d06ddd6a094633ebcaaa65f3f`, including OTTO-01F. The number generator already accepted a block ID. The Basic editor was missing the shared block selector and omitted that ID from its request.

The tests run the 1,078-route source with the supplied number blocks and B722F/B733F retired. Staff bulk-edited all 1,068 valid drafts, selectively renumbered a route, published the group, and reran migration without duplicates. Ten range failures remained blocked. The original JSON stayed byte-identical. A typical isolated run took about 0.8 seconds for the 1,068-service preview and 0.9 seconds for confirmation. A separate 1,800-service synthetic batch took about 2.3 seconds for preview and confirmation combined. These times include Flask and SQLite in the local test client.

The backend tests check deterministic allocation, reciprocal pairing, priority and manual adjustments, fixed block parity, stale operational conflicts, transaction rollback, replay, established role grants, validity and aircraft edits, and explicit migration publication. A pilot booked a suitable Flexible substitute after bulk publication and retained that release through a future-effective renumber and switch to Restricted. The Advanced tests preserve operating days and prior published terms, and require individual review of multi-number patterns. Chromium exercises the Basic block and return generator, page and complete selections, paginated preview, complete CSV, and separate publication preview. The full suite covers existing ACARS, Otto and cargo settlement, ACMI, homepage and campaign paths.

Owner staging still needs to compare the actual fleet flags and links with the migration report, resolve uncovered range restrictions, and exercise live booking, dispatch, completion, backup and rollback before authorizing cutover.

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
