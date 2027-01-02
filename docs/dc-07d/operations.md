# Staff configuration and owner activation

## Review and preview

1. Deploy the reviewed standard PAC release under the existing release procedure. Confirm Cargo Demand Management still shows **Legacy soft capacity** as the effective profile wherever no choice was saved. No profile activation accompanies deployment.
2. Open **Staff → Cargo & Commercial → Cargo Demand Management → Overview**. Filter Warehouse stock by occupancy. Review physical stock, weight counted for native admission, projected occupancy, and currently usable native headroom. Distinguish airports with slow departures from gateways with routine depletion.
3. Open **Warehouse Pressure**. Choose **Balanced hub** in the curve selector and review its graph. To preview it for existing hubs, select it under **PAC hubs**. Select **Controlled outstation** under **Other stations** to preview the outstation assignment. Keep these as draft changes while reviewing.
4. Use **Inventory preview**. Filter by airport or use **Changed airports only**. Compare the current and proposed factor, ceiling, and remaining ordinary allowance. Inspect individual lanes in Demand Explorer, particularly stations whose warehouses mostly hold freight for other destinations.

## Configure and save

- **Network default** applies where there is no group or airport assignment. **Legacy fallback** uses the original curve. Hub group membership includes the founding and currently open PAC hubs.
- **Airport ICAO** applies the selected airport override independently of modeled warehouse capacity. **Inherit** removes the override. A saved airport capacity override in **Airport overrides** continues to apply separately.
- To create a custom curve, start from a built-in profile and choose **Create custom from profile**. Give it a distinct name. You can load any built-in curve into that custom draft. Built-in definitions remain available as saved presets.
- Enter three to twenty finite breakpoints, including the fixed first point at 0% occupancy and 100% generation and the final zero at the chosen ceiling. Occupancy must strictly increase. Generation factors may stay level or decrease, and the only zero is at the last point. The total ceiling must be above 100% and at or below 250%.
- A modeled 250,000 lb warehouse with a 250% native ceiling allows 625,000 lb total, including 375,000 lb of additional overflow. A lower ceiling applies to future native intake. The facility's modeled capacity is configured separately.
- Choose **Save changes** to apply the assignments through the existing audit. Choose **Discard draft** to return to the last saved configuration. An invalid draft is rejected without changing the saved profiles. Staff with view-only access can inspect the presets and assignments.

## Observe and roll back

After owner authorization, activate a small group or individual airport assignment first. Observe at least 72 hours of normal operations. Confirm successful stocking windows and inspect direct and onward route-compatible freight, daily ledger consumption, strategic export region receipts, and protected reservations. Check comparisons at normally occupied stations separately from airports already above 100%. Empty or depleted stock should recover through the existing worker cadence. Review any meaningful route loss before expanding assignments.

To roll back the taper, choose **Restore legacy assignments in draft**, or set only the affected group or airport to **Legacy soft capacity**. Preview and save. Unassigned custom curves remain available. Keep Unified Persistent Cargo and the demand mode in place. Existing excess stock can leave through normal operations or expire under existing rules.

Feature Management can separately disable soft admission, restoring hard limits and retaining saved profiles. If a software rollback is necessary, check the existing worker's durable batch journal and normal deployment rollback safeguards first. Confirm the current checkpoint after the change. Existing freight and daily allowances carry through the profile change.
