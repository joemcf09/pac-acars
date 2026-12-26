# UX-01C Staff notification badges

Staff can see outstanding work beside each relevant destination and beside its group when collapsed. The Staff navigation button also carries the workspace total. Zero stays hidden. Counts above 99 display as **99+** and retain the exact value in the control’s accessible description and tooltip.

## Destination inventory

Each count comes from an existing workflow state. One queue contributes to one navigation destination.

| Group | Destination | Counted work |
| --- | --- | --- |
| Company | Complaints | Persisted shipper complaints with status `open`. The existing complaint discovery workflows continue to file them. |
| Personnel | Applications | Applications with status `Pending`. |
| Personnel | PIREP Review | Non-demo PIREPs with review status `Pending`, including manual reports and flagged ACARS reports. |
| Personnel | Transfer Hours | Requests with status `Pending`. |
| Personnel | Activity | Pilots overdue under active activity policy, using the existing non-rejected flight and leave rules. |
| Flight Operations | Communications Center | Incoming Hoppie messages flagged for review and Native incoming messages that the reviewer may inspect and mark reviewed. Existing review records clear the count. Outbound delivery audits remain in the journal. The relay switch controls transport, while completed transport history remains available under the existing access rules. |
| Flight Operations | Exceptions | Held cargo diversions and actionable AOG cases awaiting their first OCC decision. A diversion with multiple held shipments contributes one case. Existing decisions remain in the desk for follow-through. |
| Cargo & Commercial | ACMI Contracts | Retained prepared plans for an open contract and current terms, tier and revision, within the applicable windows, awaiting approval. Visible only with the feature enabled and existing approval authority. The existing approval workflow still revalidates the plan. |
| Fleet & Maintenance | Maintenance | Open write-ups linked to the current aircraft asset. OCC recovery instructions count in Exceptions, while Maintenance counts the write-up that requires rectification. |
| Administration | Problem Reports | Reports marked `New` or `Investigating`. |

| Group | Other destinations | Existing state |
| --- | --- | --- |
| Company | CEO desk, Roles & Permissions, News & Announcements, Partner Photos, Media & Communications | Dashboards, permissions, publication, and media tools. Shipper response work is assigned to Complaints. |
| Personnel | Pilot Roster, Pilot Support View, Engagement, Academy Desk | Roster, individual support, recognition, and training tools. The existing engagement view has no shared outstanding-decision state. |
| Flight Operations | Flight Support, Network Dashboard, Scheduled Operations Center, Events, Relief Missions, Tours & Rotations, Otto Cargo Flights, Automated Operations, Ops Desk | Operational views, planning, publishing and dispatch. Active flights, drafts, schedules and publication states are ordinary workflow records. Ops Desk is another entry point to operational views. |
| Cargo & Commercial | Cargo Stock, Cargo Campaigns, Commercial Desk | Inventory, campaigns and a link to commercial tools. The complaint queue belongs to Complaints. |
| Fleet & Maintenance | Airframes, Fleet Types, Fleet Market, Aircraft Recommendations, Livery Library | Fleet status, configuration, offers, recommendation submission and assets. The recommendations destination is the submitter's view. Existing open maintenance work belongs to Maintenance. |
| Finance | Finance, Fuel Economy, Shop Management | Reporting, fuel purchasing and product management. |
| Administration | Site & Rules, Feature Management, ACMI Contract Administration, Operations Health, Usage | Configuration and diagnostic tools. Prepared plan decisions belong to ACMI Contracts. |

## Register another workflow

1. Use the destination ID from `static/app/09-workspace.js`. Define the stored state that requires action and the transition that resolves it. Use one destination for each queue.
2. Register a `Provider` in `staff_notifications.py` with that ID, plain-language count description, and an indexed read-only aggregate. Give the actual read route so the existing role catalogue and Staff Observer policy decide access. Include the underlying feature switch and any more specific authorization as required.
3. Reuse the resolver in shared code when the workflow already defines the queue. Refresh after the committed action with `refreshStaffNotifications(true)` or the page's existing Staff reload. Verify zero, authorization, feature state and the transition in the queue and navigation.

The browser requests a consolidated snapshot on workspace entry, tab focus and successful changes to counted work. Refocus picks up changes made by another Staff member while the operator was elsewhere. Changes on a continuously focused tab remain visible on that tab’s next refresh trigger. A periodic refresh was deferred because these badges are queue guidance and the existing operational alerts and journals serve time-sensitive work. The request runs alongside the selected page and renders counts only. Group totals use the entries rendered for the current member. The server evaluates the current website session, permissions and feature switches on each request.

## Verification

Run the isolated API and Chromium checks with:

```shell
python tools/run_tests.py staff_notifications ops_exception_desk acmi_operations staff_role_management
```

Set `PAC_UX01C_SCREENSHOTS` to an output directory to capture the screenshots. The Chromium fixture uses the real Staff shell and application decisions with synthetic staging data. It checks collapsed group and workspace totals, the exact accessible count above 99, zero-state hiding, refocus after another session's update, and layout at 390, 768, 1440 and 2560 pixels.

- [Desktop, light theme](staff-badges-desktop-light.jpg)
- [Collapsed Personnel group](staff-badges-group-collapsed.jpg)
- [Mobile, dark theme](staff-badges-mobile-dark.jpg)
- [Collapsed mobile navigation](staff-badges-mobile-dark-compact.jpg)

### Performance

An isolated Flask test-client run used 101 pilots, 10,000 PIREPs, and 800 applications, including 25 pending applications. Across 10 requests after warmup, the 590-byte response returned all 150 pending reviews in 66 ms median and 88 ms at the 95th percentile on a shared development host. SQLite used the existing covering `idx_pireps_feed` index for the PIREP aggregate. These timings cover server processing in the synthetic fixture.

Chromium held the count request open and verified Feature Management rendered with its own data before the count response arrived. Entry issued one count request and zero overview requests. Collapsing the group and toggling the workspace menu issued zero additional count requests.
