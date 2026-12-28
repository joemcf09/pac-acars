# FLEET-01 — Fleet Management and Scheduling Usability Improvements

See the [updated requirements and rollback considerations](requirements.md).

## Original Fleet verification

The screenshots use the same isolated synthetic fleet and PAC dark theme before and after the change. The baseline is upstream commit `71f4e37`. The row counts include only complete rows above the test-site banner.

| Viewport | Complete roster rows before | Complete roster rows after | Screenshots |
| --- | ---: | ---: | --- |
| 1280 × 720 | 1 | 10 | [Before](before-airframes-1280.jpg) · [After](after-airframes-1280.jpg) |
| 1920 × 1080 | 6 | 19 | [Before](before-airframes-1920.jpg) · [After](after-airframes-1920.jpg) |
| 2560 × 1440 | 8 | 28 | [Before](before-airframes-2560.jpg) · [After](after-airframes-2560.jpg) |

The ordinary roster row with unknown fuel measures 42 px at all three sizes. The redesigned table fits the available width at all three sizes.

| Workspace at 1920 × 1080 | Before | After |
| --- | --- | --- |
| Fleet Types | [Before](before-types-1920.jpg) | [After](after-types-1920.jpg) |
| Maintenance Control | [Before](before-mx-control-1920.jpg) | [After](after-mx-control-1920.jpg) |

## Heritage regression

`python tests/test_heritage_persistence.py` starts separate application processes against one temporary data directory. It verifies the persisted JSON, a worker that was already running, fresh Staff API responses, and eligible pilot bookings on both replacement types. It repeats the checks for a stock aircraft and a Staff-created aircraft, then restarts after clearing their selections and after restoring the types. The test fails on the baseline when the worker reload omits `heritage_for`.

`python tests/test_staff_fleet_browser.py` covers the roster layout, filters, action menu, edit and registration workflows, availability signals, read-only access, and rejection feedback. It stops and restarts the server process against the same data and checks that the Heritage dialog still shows both saved selections.

## SOC and Fleet addendum

The following views use identical synthetic fixtures on the original FLEET-01 head `7878d6c` and the updated branch.

| Workspace | Before | After |
| --- | --- | --- |
| Fleet ownership | [Before](addendum/before-fleet.jpg) | [After](addendum/after-fleet.jpg) |
| SOC schedule list | [Before](addendum/before-soc-list.jpg) | [After](addendum/after-soc-list.jpg) |
| SOC schedule inspection | [Before](addendum/before-soc-inspect.jpg) | [After](addendum/after-soc-inspect.jpg) |
| SOC schedule editor | [Before](addendum/before-soc-edit.jpg) | [After](addendum/after-soc-edit.jpg) |

`python tests/test_soc_service_names.py` prepares an isolated copy of the tracked 1,078-route network. It previews and confirms name changes on all 1,078 migrated Basic drafts, checks service IDs and legacy mappings, then verifies an Advanced name revision against its dated timetable, booking and rotation association. It also checks role authorization, directional and multi-sector naming, CSV import, custom-name reset, and contract protection. This workspace has no authorized copy of the deployed SOC database, so live-network acceptance requires a separately provided staging snapshot.

`python tests/test_staff_fleet_soc_browser.py` checks ownership filters, hover, keyboard focus and touch help, custom and automatic names, model switching, inspection, cross-page selection and confirmed bulk normalization.

[Nominal range verification](nominal-range.md) records the EDDK–KCVG CSV comparison and the fuel, weight and cargo checks that apply at release.

## Network Health

Staff can open **Network Health** from the SOC Schedules toolbar to audit published or proposed schedules. [Run and interpret the audit](../scheduled-operations.md#network-health).

The [Network Health report](network-health.md) records the full 1,078-route PAC catalogue replay, its airport-by-airport exceptions, elapsed request times, desktop and phone screenshots, and isolated verification.
