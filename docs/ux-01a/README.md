# UX-01A Staff Workspace Stabilization

[Staff operator guide](../ux-01/README.md) · [Destination matrix](destinations.md) · [Screenshots](screenshots/README.md) · [Performance](performance.md)

## Reproduction and correction

The comparison baseline is `3263f33391f98429138cb6a83b2d933f9025228a`, upstream main after #214 and #215. The baseline Feature Management registry reports ACMI as `server` even though #214 supplies a website settings endpoint. The old frontend only displayed a link to that endpoint's editor for Site Administrators who also held CEO authority. A non-CEO Site Administrator therefore saw **Server-managed** for an ordinary disabled setting.

Feature Management now hosts the existing ACMI confirmation control and reads the same persisted `acmi_enabled` flag. An explicit Boolean true enables administration. The setting defaults to false. The ACMI endpoint continues to validate current state, confirmation, origin and session-bound token, serialize writes, persist the setting and record one audit event. Current Site Administrator authority is sufficient for this endpoint. The general feature write handler still rejects ACMI, and the central history reads the existing ACMI audit events. Runtime navigation updates on successful writes. The existing direct editor address also uses the shared control.

On the baseline, a normally authenticated administrator session with only its confirmation scope removed gets HTTP 403 and **Use a Site Administrator website session**. The same account can sign in again and immediately gets HTTP 200. `/api/auth/me` and the Staff sidebar do not depend on the confirmation scope, while the old Feature Management API required it even on a read. A same-origin read now checks the signed session subject, active pilot and current Site Administrator authority before issuing a missing scope. A write still requires the current scope and a fresh server-side authorization check. An invalid session must sign in again. The exact cookie from the reported site incident was unavailable.

## Layout

The Load Sheet theme capped the entire Staff surface at 1,320 pixels, including the dedicated sidebar and interior padding. The old collapsed sidebar remained sticky in its own row above the breadcrumb and heading. The compact toggle and breadcrumb now share a solid toolbar. Desktop navigation retains its sticky sidebar. The narrow-screen disclosure and desktop preference update at the breakpoint while the active content remains mounted.

The workspace uses the width available beside global navigation. Shared panel, action, filter and scrollable table styles work from the available content width. Site & Rules gives its two panels usable minimum widths and stacks the form where needed. PIREP review groups details and decisions, with a stacked review card at narrow widths. Tours & Rotations preserves full routes and actions in a keyboard-focusable table, with separate metadata, creation controls, artwork actions, filters and result count. Scheduled Operations, Finance, Fuel, Fleet and Shop keep their specialized layouts and workflows.

## Authorization and regression evidence

- `test_staff_feature_management.py` checks normal sign-in, same-origin scope recovery, cross-origin denial, stale identity, separate-session tokens, ADM-01 grant and revocation, stale feature revisions, rejected ACMI writes through the generic endpoint, dependent-feature controls, audit, failure recovery and restart persistence.
- `test_acmi_settings.py` and `test_acmi_admin_browser_settings.py` exercise CEO and non-CEO Site Administrator controls, disabled defaults, confirmation, origin and token validation, scoped denial, concurrent state checks, audit, write and commit failure, restart persistence and live navigation. They exercise scoped ACMI roles, Scheduler, Observer, ordinary pilots, anonymous callers and native tokens. Related ADM-01 tests cover stricter authority and full backup operations.
- `test_acmi_operations.py` uses the settings endpoint around real synthetic awarded contracts, protected aircraft assignments, number reservations and approved plans. It compares ACMI tables and airframes, bookings, SOC, reports, cargo, wallet and company ledger tables before and after both changes. The settings test separately verifies booked and active flight state and private rate settings.
- `test_staff_workspace_browser.py` checks browser history, permissions, navigation persistence, keyboard dismissal, desktop-to-mobile transitions, Site & Rules unsaved edits and zero navigation-toggle API requests. The existing amendment, SOC, programme, Fleet, Shop and Finance suites exercise their preserved workflows.

## Owner acceptance

Use a test or staging site with the owner and a non-CEO Site Administrator. Confirm ACMI starts in the intended persisted mode, change it in Feature Management, check history and confirm the ACMI Contracts navigation follows the setting. Revisit Feature Management with an existing sign-in. Confirm the same account still has the intended permissions after an ADM-01 change. Review a long Staff page, a populated PIREP queue and Site & Rules at the widths the team uses. Owner acceptance and observed deployment evidence are separate from synthetic browser and CI verification.

## Reproduce the browser evidence

Run the audit from a PAC Python environment with Playwright Chromium installed. Use the same script for both worktrees.

```bash
python docs/ux-01a/audit.py /path/to/checkout /path/to/export
python docs/ux-01a/audit.py /path/to/checkout /path/to/metrics --performance-only --samples 5
```

The script creates its own database, blocks external browser requests and writes an audit JSON and viewport screenshots. The matrix records 43 distinct destinations and 128 priority-page and viewport combinations. None of the corrected combinations showed page-level horizontal overflow. The baseline form was 132 px wide at 1280 and 1440 in expanded navigation. The corrected form had 781 px of content width at 1280 after reflow and 456 px beside Airline Rules at 1440.
