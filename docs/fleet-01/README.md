# FLEET-01 verification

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
