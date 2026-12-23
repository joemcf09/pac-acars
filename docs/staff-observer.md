# Staff Observer

Staff Observer (`staff_observer`) gives a trusted pilot an airline-wide, read-only view of the existing Staff panel. It is intended for audits, advice, and feature development. The role is opt-in and has a $0 weekly stipend. It does not set `pilots.staff`, grant CEO authority, affect flying or rank, or replace another role.

The CEO assigns and revokes it in **Staff → Company → Roles → Assignments** from a Site Administrator account. Assignments remain in the existing `roles` table. The catalogue protects the Observer definition from editing, retirement and deletion. Revocation takes effect on the next request. The bootstrap cache includes active role revisions, and deleting a pilot removes their assignments so a reused ID cannot inherit access. [Staff role management](staff-role-management.md)

| Account | Staff panel | Staff reads | Administrative actions |
| --- | --- | --- | --- |
| Pilot | Hidden | None | Personal pilot actions only |
| Staff Observer | All current Staff groups | Approved read routes, with sensitive fields removed | None from Observer |
| Dispatcher | Scoped Communications Center | Existing dispatcher reads | Existing send and review actions |
| Observer + Dispatcher | All current Staff groups | Approved reads plus dispatcher reads | Existing dispatcher actions only |
| Observer + Fleet Manager | All current Staff groups | Approved reads plus fleet reads | Existing fleet actions only; no purchases |
| Observer + other roles | All current Staff groups | Union of approved and role reads | Union of independently granted role actions |
| Site Administrator | All current Staff groups | Existing full responses | Existing full authority |

The observer view includes Company, Pilots, Operations, Cargo, Fleet, and Settings, including CEO Desk, Fleet Market, Roles, Shop Management, Hoppie Communications Center, and current configuration values. Unauthorized edit controls are disabled in the Staff panel. Filtering, tab navigation, record inspection, and refresh remain available where implemented. A functional role's authorized controls stay enabled.

The server checks the current role on each request. `observer_access.py` classifies each Staff route by method and exact Flask route rule. Only explicitly listed observer reads pass the gatekeeper; new routes default to denied. `tests/test_staff_observer.py` fails if a Staff route is unclassified. The route must be reviewed down to its downstream calls before it is added to the read list. A GET that changes airline state, provisions a credential, sends a message, reads a secret, or exports a backup must remain privileged or get a separate safe projection. Do not grant all GET requests or all `/api/staff/` routes.

Observer responses remove roster passwords and preferences, applicant contact and motivation, integration secrets, CSRF tokens, backup paths, and raw configuration details. The server performs those projections before sending the response. Invitation and password-reset letters, full backup downloads and restores, external diagnostics, and privileged monthly-report previews are unavailable. Operational finances, fleet state, cargo, PIREP summaries, and policies remain visible. The Roles page includes the catalogue, matrix and assignments. CEO and Site Administrator are required for assignment notes, individual access previews and audit history. The Observer views of relief drafts and complaints inspect saved data without triggering management updates. Add sensitive fields to an observer response only with an explicit projection and regression test.

For a new Staff action, update the route classification, then test ordinary-pilot denial, Observer read or denial, functional-role behavior, and Site Administrator behavior. For a new browser control, keep navigation and inspection separate from mutation. Backend permission checks remain required even when the control is disabled. Read and write routes must use the same current role state so revocation works without restarting the site.
