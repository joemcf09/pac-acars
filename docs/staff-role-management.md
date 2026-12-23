# Staff role management

Open **Staff → Company → Roles** with an active account that has both the CEO role and Site Administrator. Site Administrator is a separate account setting. A CEO role on its own does not open Staff or grant the ability to change roles.

## Manage roles and assignments

- **Manage Roles** lists positions, stipends, grants and retained assignments. Search by title or responsibilities, or filter by status.
- **Create role** starts with no grants. Fill in the title, description, responsibilities, playbook and weekly stipend. Select the capabilities the work needs. Locked entries describe existing protected or administrative authority. The pilot dashboard shows responsibilities and playbook guidance for the pilot’s active roles.
- **Edit** opens the same editor from the catalogue or a matrix column. Review the affected pilots, grants they gain or lose, grants they keep through other roles and the change in weekly stipend before saving. If the role or its assignments changed while the editor was open, reload and review the latest version.
- **Duplicate** copies an eligible role’s text, stipend and grants into a new role with no assignees. **Retire** suspends access and future payments while retaining assignments. **Reactivate** shows what will return from the retained assignments. **Delete** requires revoking all retained assignments first. A deleted role’s identifier is never reused. Payroll records and role history retain their original references.
- **Permissions Matrix** shows each role’s independent access alongside the separate Site Administrator reference. Conditional cells can reflect a partial grant, a required combination of authorities or a workflow restriction.
- **Assignments** accepts a pilot ID, a role and an optional note. Review the pilot’s current access and the proposed change before assigning or revoking. A pilot can hold several roles. Unknown role identifiers and missing pilot records appear as unresolved assignments for CEO review.
- **Audit history** shows the acting administrator, affected pilot where applicable, change time, and before and after values. Keep credentials and private contact details out of role text and assignment notes.

CEO and Staff Observer are protected. Their definitions and authority are fixed, and eligible administrators can assign and revoke them. Transfer CEO to another active Site Administrator account before removing the last administrator’s CEO assignment or deleting their pilot account. Staff Observer retains its read allowlist, restricted fields and response projections. Other assigned capabilities remain available independently. Assignment notes, individual access previews and audit entries require CEO and Site Administrator.

## Account Authority

Open **Staff → Company → Roles → Account Authority** with a website session for a CEO who is also a Site Administrator. Search by pilot name or ID and select an account. Review its sign-in status, CEO and Observer assignments, functional roles and effective access. Choose **Grant Site Administrator** or **Revoke Site Administrator**, enter an administrative reason and confirm. Use a functional role for a pilot who needs specific permissions.

Site Administrator grants broad access to routine website management. CEO assignment, protected executive controls and existing role stipends are separate. Only an eligible CEO who is also a Site Administrator can manage account authority or issue sign-in links for protected accounts. Full backup export and restore use the same combined authority. A restore must contain an eligible CEO administrator, and ordinary sign-in links issued before an account became protected must be reissued by an eligible CEO.

Grants require a pilot who can sign in. The site blocks revoking the last eligible CEO administrator. It also protects that account through CEO revocation, pilot deletion, roster changes and database restore. Activity statuses such as **On leave** and **Inactive** preserve sign-in eligibility. Each successful authority change records the actor, target, prior and new flag, time and reason in **Manage Roles → Audit history**.

The change takes effect on the next protected request. An open page refreshes the navigation when it regains focus. The pilot can also reload the page, and the existing sign-in remains valid. The underlying `pilots.staff` field and API representations retain their existing names. ADM-01 needs no schema migration.

## Access, compensation and backups

The server takes the union of reviewed capability grants from the pilot’s active roles. CEO, Site Administrator and Staff Observer authorities are checked separately. Eligibility, ownership, maintenance, account, spending and workflow checks still apply. The preview identifies which roles contribute each scoped grant and separately lists the account’s protected authority. Staff Observer reads of complaints and relief show stored data. Scoped managers and Site Administrators with the required permissions can still update that data through the management view.

Payroll uses the stipend in force at the end of the relevant completed UTC week, while the pilot holds an active role. Edits apply prospectively. A newly assigned or reactivated role contributes only to periods ending after that assignment or reactivation. Retired and revoked roles no longer produce stipend payments. Issued payroll and wallet entries retain their original amount and description.

The application migrates the logbook within the existing startup transaction. Version 1 seeds the default definitions, playbooks, stipend rates and grants from the pre-change authorization. Existing assignments, timestamps, notes and pay history stay in place. Startup never reseeds over edits and preserves unknown assignments without granting access. The normal PAC logbook backup includes definitions, grants, assignments, pay history, deleted identifiers and audit history. Restoring an older backup runs the migration through the same startup code.

## Adding a capability

1. Identify the exact Flask route rules and HTTP methods, plus non-Staff response fields or internal checks the capability must control. Review the data sent to the caller, writes caused by reads, resource eligibility, feature flags, and protected or spending boundaries. Add the reviewed operations to `staff_capabilities.py`. A new route stays outside delegated access until it is explicitly listed.
2. Choose a permanent capability key, functional group, access classification and description. List any independent prerequisite grants. Include required reads in the operation set when the management workflow already includes them. Keep CEO, Site Administrator and Observer authority outside the delegable catalogue. A new capability starts ungranted. A change to seeded grants for existing installations requires an explicit migration and parity review.
3. Update handler checks and frontend tabs to consult the specific grant. The navigation section names in `staff_caps` are a compatibility projection. They are suitable for showing a desk, while `staff_grants` identifies its individual capabilities. Review the matrix’s conditional labels and classify every new Staff route independently in `observer_access.py`.
4. Test ordinary pilot, capability holder, combined roles, Site Administrator and protected-role access through the backend. Cover revocation, restricted fields, related side effects, workflow boundaries and navigation. Use an isolated logbook and stub external calls. The comparison fixture was revalidated against upstream main `99319b7` after PRs #187, #188 and #189 merged. It records the legacy scoped operations and Observer read classifications.

Chief Pilot PIREP approval and checkrides, hub-specific permissions, dispatch-release intervention, fleet spending, new financial management and partner administration require separate reviews. Start by defining which data each function needs and its approval boundaries.

## Scheduled Flight Editor handoff

Use the Scheduled Flight Editor as the first new administration feature to use this catalogue. These are proposed capability boundaries for that work.

| Capability key | Review before registering the exact routes |
| --- | --- |
| `schedules.flights.view` | List and inspect schedule records, including drafts only if the reviewed response is appropriate for the holder. Keep the published pilot schedule on its existing access path. |
| `schedules.flights.create` | Create a draft after validating the route, aircraft and other schedule fields. Requires schedule viewing. |
| `schedules.flights.edit` | Update an eligible schedule revision with state and concurrency checks. Requires schedule viewing. |
| `schedules.flights.publish` | Publish an eligible revision through a separate, audited action with the approval and effective-date checks defined by the editor. Requires schedule viewing. |
| `schedules.flights.retire` | Retire a published schedule through a separate, audited action. Account for active bookings and retain references used by historical flights. Requires schedule viewing. |

- In `staff_capabilities.py`, register each reviewed method and Flask rule in the Operations group. Map the desk’s navigation to a section, and use the individual grants to show and enable its controls. This also supplies entries to the role editor, matrix and effective access preview. Keep migration v1 grants fixed so new capabilities begin ungranted.
- Let `auth.py` enforce the operation grant at the Staff route. Enforce record-level eligibility, lifecycle transitions and revision checks inside the handler. Model any additional Site Administrator or CEO approval as a separate protected check.
- Classify each Staff route in `observer_access.py`. Review any proposed Observer inspection surface for sensitive draft data and side effects. Test the ordinary pilot, Observer, separately granted actions, combined roles, immediate revocation and the affected booking and history workflows before delegation.

## Screenshots

The screenshots use synthetic pilots and a sample Cargo Operations Manager role. [Role catalogue](staff-role-screenshots/01-role-catalogue.png) · [Role editor](staff-role-screenshots/02-role-editor.png) · [Permissions Matrix](staff-role-screenshots/03-permissions-matrix.png) · [Effective access preview](staff-role-screenshots/04-effective-access.png)

[Account Authority](adm-01/account-authority.png) · [Confirmation](adm-01/confirm-authority.png) · [Site Administrator without CEO](adm-01/site-administrator-without-ceo.png) · [Authorization audit](adm-01/authorization-audit.md)
