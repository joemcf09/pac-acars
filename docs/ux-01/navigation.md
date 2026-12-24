# Staff navigation inventory and migration

The baseline is upstream `9377c56`. Its Staff shell consisted of `#staff`, `loadStaff()` and `renderStaff()`. The shell loaded `/api/staff/overview` and ACMI availability. Most page switches reused the overview. Staff Observer switches refreshed `/api/auth/me` and reapplied read-only controls. The horizontal group and page rows wrapped with screen width. The scoped Management routes used separate render hosts and granted access through `hasCap` and `hasRoleGrant`.

Each Staff page keeps its existing renderer, backend endpoints, inline selectors and dialogs. The new deep link is `#staff/<ID>`. `#staff` remains the entry point. Groups contain only available entries. Module selectors for SOC, Finance and role inspection stay inside their existing pages.

| Baseline group | Existing function and ID | Staff group | Read and write eligibility |
| --- | --- | --- | --- |
| Company | CEO desk `ceo` | Company | CEO desk authority, Observer inspection |
| Company | Fleet market `market` | Fleet & Maintenance | CEO spending authority, Observer inspection |
| Company | Complaints `complaints` | Company | Admin/Observer, scoped complaints grant on commercial route |
| Company | Roles and permissions `roles` | Company | CEO administration, Observer matrix and inspection |
| Company | ACMI Contracts `acmi` | Cargo & Commercial | ACMI enabled, existing read and contract action grants |
| Company | Finance `finance` | Finance | Existing report-section grants, CEO-only controls retained |
| Pilots | PIREP review `reviews`, Applications `applications` | Personnel | Admin write, Observer read |
| Pilots | Transfer hours `transfers`, Activity `activity`, Engagement `engagement` | Personnel | Admin write, Observer read |
| Pilots | Roster `roster`, Pilot support view `support` | Personnel | Admin write where offered, Observer read |
| Operations | Flight support `flightops`, Communications Center `hoppie`, Exceptions `exceptions` | Flight Operations | Admin/Observer, scoped Hoppie and exception actions use existing grants |
| Operations | Problem reports `reports`, Operations health `health` | Administration | Admin/Observer, existing data redaction and write rules |
| Operations | Network Dashboard `networkdashboard`, SOC `schedules` | Flight Operations | Admin/Observer, existing SOC grants on the Ops route |
| Operations | Usage `usage`, Events `events`, News `news` | Administration / Flight Operations / Company | Admin/Observer, existing scoped activities |
| Cargo | Cargo campaigns `campaigns`, Cargo stock and onward transfer `cargostock` | Cargo & Commercial | Admin/Observer, scoped campaign grant |
| Cargo | Relief missions `relief` | Flight Operations | Admin/Observer, scoped relief grant |
| Fleet | Airframes `airframes`, Maintenance `mx`, Fleet types `types` | Fleet & Maintenance | Admin/Observer, scoped fleet grants |
| Fleet | Automated Operations `autoferry`, Partner photos `pphotos` | Flight Operations / Company | Admin/Observer, existing media grant |
| Settings | Site, rules, backups and integrations `site` | Administration | Admin write, Observer read, narrower full backup authority |
| Settings | Fuel economy `fuel`, Shop Management `shopadmin`, Tours & Rotations `programmes` | Finance / Finance / Flight Operations | Admin write, Observer read |
| Management | Academy `#academy`, Commercial `#commercial`, Media `#creative`, Fleet `#fleetmgr`, Ops `#operations`, Communications `#hoppie`, Livery library `#liverylib` | Existing global Management menu and scoped Staff links | Existing route capabilities and per-action grants |
| Administration | Feature Management `features` | Administration | Site Administrator website session. Controlled workflow actions retain their original authority. |

Use the existing capability predicates when registering a new Staff destination. Inspect the route inventory in `observer_access.py`, the concrete capability-to-route rules in `staff_capabilities.py`, and the renderer's action guards before adding an entry. The server remains the authority for direct API access.
