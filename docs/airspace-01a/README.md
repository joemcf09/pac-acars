# AIRSPACE-01A review evidence

The Staff workspace uses a paginated restriction table, a dedicated editor, and a separate impact review. The impact preview uses the existing revision-bound publication API. Audit History is a separate workspace view, and a restriction's own history is available in a disclosure.

## Before and after

The comparison uses the same MUFH workflow on isolated test sites. The test-site banner identifies the fixture environment.

| View | Desktop | Mobile |
| --- | --- | --- |
| Previous workflow | [Desktop](screenshots/before-desktop.png) | [Mobile](screenshots/before-mobile.png) |
| Impact review | [Desktop](screenshots/review-desktop.png) | [Mobile](screenshots/review-mobile.png) |
| Restrictions | [Desktop](screenshots/workspace-desktop.png) | [Mobile](screenshots/workspace-mobile.png) |
| Restriction editor | [Desktop](screenshots/editor-desktop.png) | |
| Impact review, dark theme | | [Mobile](screenshots/review-mobile-dark.png) |

## Isolated MUFH acceptance

The Chromium test selects MUFH from the local boundary library, renders its outline, and opens the exact saved draft through **Save and Review**. An Observer can review the draft and sees why publication is unavailable. A newer draft revision invalidates the first preview. The test reopens the latest revision from the review and confirms publication without visiting Audit History. It then verifies the resulting Scheduled row and the audit entry. A separate **Save Draft** check confirms that publication remains disabled until impact is reviewed.

The test uses PAC's isolated staging fixtures and a future effective period. No AIRAC database is installed. The location, policy results and site state belong to the temporary test database. See the [Staff workflow](../airspace-01/README.md) for operating instructions.
