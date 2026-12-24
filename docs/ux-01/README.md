# Staff workspace and Feature Management

Open **Management → Staff**. Use the sidebar to expand a business area and choose a page. On a narrow screen, **Staff navigation** opens or closes the menu. On desktop the same control frees space for a wide table. The workspace remembers the last authorized page, the expanded groups and the desktop preference for this browser and account. Bookmark a page using its `#staff/<page>` address. Use browser Back and Forward to return to a page, and the Staff breadcrumb to return to the workspace.

Scoped management desks retain their legacy addresses and global menu entries and link back to Staff. An Observer can inspect authorized pages and uses write controls only where their assigned capabilities permit. A Site Administrator without protected CEO authority can manage eligible features and continues to see the same CEO restrictions in specialized workflows.

## Manage a feature

1. Open **Administration → Feature Management**. Read the effective state, default, dependencies and operational effect.
2. Choose **Enable** or **Disable**. Review the confirmation and enter a short reason.
3. Look for the success message after the saved state is read back. Open **Recent feature changes** to check the actor, UTC time, previous state and reason.
4. If another administrator changed the configuration, close the dialog, reload the page and review the new value before trying again.

For **ACMI contract administration**, a Site Administrator can choose **Enable administration** or **Disable administration** directly on this page. Review the current state and confirm. The ACMI Contracts workspace appears when available to your account. Disabling administration leaves existing contracts, commitments and number reservations in place. Recent feature changes shows ACMI changes recorded by the ACMI settings workflow.

If the page asks you to sign in again, sign in on the PAC website and reopen Feature Management. Staff Observer and scoped operational roles need an authorized Site Administrator to make feature changes.

Use the expandable **Scheduled flight booking and policy** section for the existing SOC readiness checks, dated booking activation and legacy rollback. Use the adjacent links to open the existing specialized workspaces for Fuel Economy and Interline Bridge. Use the site workflow for service configuration. Use server access for startup configuration and service deployment.

Manage catalogue products in **Finance → Shop Management**. Use the search and selectors to narrow the list and choose a page size. The headers remain visible while scrolling in the product table. Open a product by its name to inspect or edit it, and use **Shop preview** to inspect published products. Shop availability and catalogue editing are separate controls.

On narrow layouts, the Site & Rules content form moves below the settings panel and PIREP decisions move beneath the report details. Use the scrollable table in Tours & Rotations to see full routes and row actions. Toggling Staff navigation keeps edits on the active page.

## Register an extension

Add one entry to `staffWorkspaceEntries()` in `static/app/09-workspace.js`. Use a stable ID, page title, group and existing renderer or route. Reuse the actual existing capability or feature readiness check. Declare the overview dependency only if the renderer needs it. Add a contextual link when a workflow spans domains. Run the browser scenario for a full administrator, an eligible scoped user and an account that lacks the required grant.

For an implemented operational setting, extend `FEATURES` in `staff_features.py` with its key, category, default and existing effective-state resolver. Register prerequisites before a dependent feature. The registry rejects duplicate identifiers, forward references and dependency cycles. Use `direct` only for an existing Boolean persisted in PAC settings with the same Site Administrator authority, a safe runtime transition and no hidden operational transaction. Route cutovers, stronger authorities and multi-setting workflows through their own existing handlers. Add an explicit route-inventory classification and authorization, persistence and workflow tests for any new handler.

## Rollback and reconciliation

- Reverse a direct change through Feature Management after reviewing its history and any enabled dependent features. Use the existing SOC rollback action for scheduling mode. Restore any separately changed provider policy through its own workflow.
- For a code rollback, retain the current private settings file and database together. Earlier PAC versions use the same setting keys. If they predate the new Staff page, use their existing settings UI or the documented server workflow. No schema conversion is required for UX-01.
- The settings file and role audit database have separate durability boundaries. On interruption after file publication, re-read the feature state, compare the audit with the expected change, and use staging or a known-good backup to establish the intended state before recording or reversing it. A normal rejected or stale request does not write an audit success. An atomic settings publication failure rolls back the pending audit row. An external file edit does not create a website audit record.
- Keep current state, audit history and production activation as separate evidence. Review in staging before any owner-authorized deployment.

[Navigation inventory](navigation.md) · [Feature inventory and precedence](features.md) · [Verification and compatibility](verification.md) · [Fleet and artwork amendments](amendments.md)
