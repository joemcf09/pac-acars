# UX-01D Pilot Personnel Management and PIREP Audit

## Staff operator guide

Open **Staff → Personnel → Pilot Roster**. Search by name or PAC ID, combine filters, and select a pilot ID to open their record. The VATSIM warning filters to active pilots missing a CID. **Download Audit Roster (CSV)** stays in the directory toolbar and uses the complete compliance roster.

The Pilot Record overview shows the pilot’s identity, rank, location, network identifiers and recent activity according to the viewer’s access. **Qualifications** holds appointed rank, checkride, transfer corrections, PRA authorization and ratings. **Finance** shows the wallet and authorized transaction controls. **Account Administration** contains status, correspondence, sign-in links and the confirmed removal flow. Use **Pilot Support View** for booking, ACARS and projected website access state. Existing support paths remain available.

Open **Flight History** to filter and page through the retained human flight reports. Select a flight to inspect its recorded PIREP, route, track, cargo, settlement and review evidence where available. Empty fields indicate the historical record lacks that information. Use the separate **PIREP Review** queue for operational decisions. The audit pages read stored records and do not call scoring, settlement or review handlers.

Use the contextual return link or browser Back to return to the originating Staff page. The roster keeps search, filters, sort, page and scroll in memory. Communications and applicable report lists retain their filters and pagination. Pilot ID links also support opening in a new tab.

## Personnel migration matrix

| Existing roster field or action | Previous location | New location | Existing endpoint or authoritative source | Permission and behavior | Verification |
| --- | --- | --- | --- | --- | --- |
| PAC ID, name, rank, hub, hours, flights, average, account status and administrator badge | Roster cells joined through Staff overview | Compact directory and record summary | Pilot row, existing accepted flight/rank rules | Administrator, Observer, or delegated flight audit read | API career parity and directory browser |
| Assigned staff roles and rank appointment | Administrator badge and appointed rank tag | Directory Staff indicator and record | Existing active role assignments and rank override | Role titles for Administrator and Observer. Scoped auditors see directory indicators | API and role regression |
| Email, network IDs, location and base | Roster cells and pilot profile | Record Overview | Existing pilot/preferences and secondary base profile | Email for Administrator. Observer keeps the prior network and location read access | API projection checks |
| Missing VATSIM CID, IVAO lookup | Warning and network ID cell | Directory warning and filters, Overview identifiers | Existing pilot preferences | Read | Chromium combined filters |
| Home hub | Roster selector and Save | Overview edit | POST /api/staff/roster/&lt;pid&gt; | Administrator write with existing hub validation | API and Chromium |
| Checkride, transfer hours, appointed rank, PRA | Roster inputs and Save | Qualifications | POST /api/staff/roster/&lt;pid&gt; | Administrator write. Observer sees existing qualification summary | Chromium transfer correction and role regression |
| Grant and remove airframe type ratings | Roster Ratings dialog | Qualifications, same dialog | POST /api/staff/ratings/&lt;pid&gt; | Administrator write. Existing earned rating handling retained | Personnel and qualification regression |
| Wallet balance and adjustment | Roster cell and Adjust | Finance | POST /api/staff/wallet/&lt;pid&gt; | Administrator uses existing wallet accounting. Observer sees balance read-only. Transaction details are Administrator-only | Browser adjustment and API section checks |
| Account status | Roster selector and Save | Account Administration | POST /api/staff/roster/&lt;pid&gt; | Administrator write under existing validation | Admin and personnel tests |
| Password setup or recovery | Sign-in link button | Account Administration | POST /api/staff/pilots/&lt;pid&gt;/signin-link | Administrator, with existing additional protection for CEO and Administrator accounts | Protected account regression and stale identity check |
| Correspondence and sending | Letter button | Account Administration, existing letter dialog | GET /api/staff/letter/&lt;kind&gt;/&lt;pid&gt; and existing send handler | Existing Administrator and protected recovery checks | Application and account regression |
| Account removal and footprint | Roster Remove | Account Administration, same confirmation | GET /api/staff/pilots/&lt;pid&gt;/footprint and DELETE /api/staff/pilots/&lt;pid&gt; | Existing typed confirmation, retention choice, self-removal and protected administrator checks | Existing site administration suite |
| Pilot Support View | Roster button and Staff destination | Original destination plus contextual deep link | GET /api/staff/pilot-support/&lt;pid&gt; | Existing Administrator and Observer inspection | Chromium and support tests |
| Compliance roster | Roster CSV button | Directory toolbar | GET /api/staff/roster.csv | Administrator download with existing rules | [Exact fixture](audit-roster-baseline.csv), [headers](audit-roster-headers.json), browser download with active filters |

## Pilot ID link inventory

| Staff group | Reviewed destinations and link treatment |
| --- | --- |
| Company | CEO desk links current seniority IDs. Roles & Permissions links account previews, role holders and dated audit actors and subjects. Complaints, News & Announcements, Partner Photos, and Media & Communications primarily show shippers, author names or content. |
| Personnel | Pilot Roster links directly. Applications link associated accounts. PIREP Review links filed pilot IDs and recent aborts. Pilot Support View links the selected pilot beside the account summary. Transfer Hours links applicants and reviewers. Activity and Engagement link roster IDs. Academy Desk’s existing authoring list displays courses, lessons and uploads. It has no pilot IDs in its current rows. |
| Flight Operations | Flight Support links booking and incident identities. Communications Center links pilot, sender and reviewer references and retains journal filters. Exceptions links the affected pilot, decision author and target. Scheduled Operations Center links audit actors. Otto links human staff actors only. Network Dashboard, Events, Relief Missions, Tours & Rotations and Automated Operations show routes, aircraft, programme definitions or aggregate values. Ops Desk shares its module renderers. |
| Cargo & Commercial | Cargo Campaign contributor reports link attributable human pilots and retain contributor sort and page. ACMI links logged human actors. Cargo Stock and Commercial Desk show locations, shipments and accounts. |
| Fleet & Maintenance | Aircraft Recommendations links identifiable authors. Airframes, Fleet Types, Maintenance, Fleet Market and Livery Library are aircraft, evidence or library views. Pilot display names are not treated as a PAC ID. |
| Finance | Finance publication, report and transaction renderers link existing structured PAC IDs and actor values. The retained transaction ledger shows source and record IDs, amounts and settlement fields. This work does not add pilot identities to anonymized or aggregate reporting. Fuel Economy shows fuel data. Shop Management links identifiable audit actors. |
| Administration | Feature Management and Problem Reports link the recorded actor or reporting pilot. ACMI Contract Administration links human audit actors where present in shared reporting. Site & Rules, Operations Health and Usage use configuration or aggregate data. |

Staff views use `staffPilotLink`. Live directory records can supply the immutable account subject. Historical references supply their event time when available and are resolved in a batched authorized read. A recycled ID without evidence tying the reference to the active account stays readable as text. Deleted, unavailable and automated identities also stay as text. The resolver returns only the subject. Pickers, editable fields, CSVs and noninteractive historic snapshots keep their existing semantics.

A new capability, **Pilot flight audit**, grants the compact directory and read-only operational flight evidence. No role receives the grant by default. Existing Site Administrators and Staff Observers use their established inspection authority. An audit grant does not add contact details, protected notes, wallet access or review authority. Read routes validate the website session and current grants. Record-originated writes send the immutable account subject with the existing request so an account recycled after the record opened cannot receive the change.

## Compliance comparison

The unmodified upstream `f2881fe` and the final branch produced identical 250-byte exports for the same four-pilot synthetic fixture. The fixture includes commas in names, quotes, non-ASCII characters, both network identifiers, missing values and several account statuses.

- SHA-256 in both runs was `cd738ef3a7502ac771f1007a7ae77706e19d7250e45c23152364da37443037a7`.
- HTTP status was 200, with filename `pac-roster.csv`, `text/csv; charset=utf-8`, and identical applicable response headers. Session values and expiration timestamps vary per authenticated run. The comparison retains the cookie attributes.
- Chromium tested the existing download with directory search, hub filter, and sort active after navigating paginated results. The browser download matched the independent, complete endpoint response. Staff Observer export remained forbidden.

## Performance

Local Flask test client, 101 pilots and 20,000 synthetic PIREPs, five warmed requests per path. SQL counts include SELECT and CTE statements. The host also ran development tests. Baseline Support and logbook are neighboring workflows with different payloads. The exact roster and CSV comparisons use matching fixtures.

| Interaction | Upstream median / response / reads | UX-01D median / response / reads |
| --- | --- | --- |
| Directory initialization | 3,362 ms / 98,094 B / 764 | 347 ms / 36,577 B / 4 |
| Individual pilot | Support lookup 33 ms / 347 B / 5 | Pilot Record 19 ms / 572 B / 4 |
| Flight history | Pilot-facing logbook 60 ms / 133,265 B / 8 | 25 reports 19 ms / 7,442 B / 4 |
| Filtered flight history | No equivalent Staff page | 17 ms / 7,442 B / 4 |
| Individual report | Legacy logbook detail 31 ms / 2,650 B / 3 | Authorized audit 14 ms / 2,486 B / 5 |
| Audit CSV | 23 ms / 4,490 B / 2 | 19 ms / 4,490 B / 2 |

Roster search, status, hub, rank, Staff assignment and identifier filters operate on the compact directory already in the tab and issue no additional request. Detailed records, wallet, ratings and individual PIREPs are loaded on demand. Where older data never stored a reviewer, economic transaction or track, the audit shows the recorded fields that exist. Operational behavior remains governed by the existing endpoints.

Reproduce the samples with `python docs/ux-01d/benchmark.py /path/to/checkout baseline` or `python docs/ux-01d/benchmark.py /path/to/checkout final`.

## Browser evidence

- [Upstream pilot roster](screenshots/baseline-roster.jpg)
- [Compact roster and CSV toolbar](screenshots/roster-desktop.jpg)
- [Pilot Record overview](screenshots/record-overview.jpg)
- [Flight History](screenshots/flight-history.jpg)
- [Individual PIREP audit](screenshots/pirep-audit.jpg)
- [Qualifications](screenshots/qualifications.jpg)
- [Finance](screenshots/finance.jpg)
- [Account Administration](screenshots/account.jpg)
- [Collapsed Staff menu](screenshots/record-collapsed.jpg)
- [Staff Observer at 390 px in dark theme](screenshots/observer-mobile-dark.jpg)

Run focused checks with `python tools/run_tests.py staff_personnel staff_role_management staff_flight_ops`. Set `PAC_UX01D_SCREENSHOTS` to capture the Chromium evidence. The CI browser stage also retains the existing Staff shell, artwork, notifications and campaign regressions.

## Owner staging acceptance

1. Open the directory with Staff navigation expanded and find a known pilot using combined filters. Open the Pilot Record, return, then compare the audit CSV with the established compliance download.
2. Read an older accepted PIREP, a rejected PIREP and a manual report. Compare available recorded cargo, ACARS, review and compensation evidence with the established records. Verify pending review remains in PIREP Review.
3. Follow current pilot links from an application, transfer, communications or problem report. Verify known former or automated references appear as text.
4. Repeat with a Staff Observer and with a scoped role. Check read-only sections, the absence of account administration and restrictions on export and individual financial transactions.
5. On synthetic staging accounts, verify authorized qualification and wallet changes and the sign-in, correspondence and removal confirmation flow. Deployment and owner acceptance are recorded separately.
