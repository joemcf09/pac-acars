# Staff Finance Center operator guide

Open **Staff → Company → Finance**. If your role has only Finance access, open **Staff → Finance**. The Center opens the first report you can see. A role with Executive Overview access opens the current UTC fiscal quarter. Tabs load when selected. **Apply / refresh** submits the period and filters. Open **Report filters** for the report's additional controls. The secondary **Export CSV** action is in the toolbar when your role can export the displayed selection. The Center does not poll.

## Reporting periods

PAC uses calendar quarters starting 1 January, 1 April, 1 July and 1 October at 00:00 UTC. Select a completed year, year to date, trailing twelve calendar months, a specific quarter or a custom interval up to twelve calendar months. The two dates in the custom form are inclusive. In the API and CSV, the end timestamp is exclusive. Reports ending today stop at the time of the request. A partial period is shown explicitly, including on charts.

Prior-year and previous-quarter comparisons normally use the same elapsed time for the current quarter, capped at the prior quarter's end. Completed periods use the full comparison period. Outside the quarter selection, the **Previous period** option uses an adjacent interval of equal elapsed length. A full-period comparison is available. Percentage growth requires a positive comparison value and a current value at or above zero. Margin changes are percentage points.

Historical reports reflect currently retained records. A later PIREP review, deleted report, backdated adjustment or starting capital change can alter an earlier quarter. N/A indicates unavailable or uncovered data. A recorded zero is displayed as zero. Compact amounts on cards show their full value on hover or through their accessible text. Review the coverage section before comparing sparse periods.

## Reports and reconciliation

| Report | How to use it |
|---|---|
| Executive overview | Review recognized revenue, operating expense and management profit. Compare with the prior period and review human and modeled flights separately. |
| Statements & position | Review management income and the simulated treasury bridge. Expand revenue activity or flight cost breakdowns as needed. Financial position shows current fleet ownership, status and observed fuel inventory, even when an earlier quarter is selected. |
| Fleet economics | Sort retained operations by contribution, flying time or cost. Inspect an aircraft or group for coverage and an on-demand prior-period comparison. Former aircraft retain their historical asset IDs. The current fleet table shows recorded status, lease terms and days since a recorded movement. |
| Network & cargo | Compare directional routes, dated services or operating activities. Use the recorded coverage columns alongside payload load factor and unit economics. Current unreserved stock shows recorded dwell and explicit overdue promises. The delivery count is retained shipment records. Dated completion uses the documented departure cohort. |
| ACMI & commercial | View awarded contracts that overlap the selected period and the currently recorded tier. Planned target value is recorded hours times rate. Customer share is relative to covered terms in the selection. Partner crew-placement fees appear separately. Managed settlement, fulfillment and earned revenue are future-dependent. |
| Cost analysis | Examine stored fuel, modeled crew, maintenance, ownership, fees, incidents and the unclassified residual. Signed company adjustments, including AOG and insurance offsets, appear separately. The variance bridges use matching observed hours or fuel pounds to isolate arithmetic activity and unit effects. |
| Historical trends | View eight financial quarters with the current partial point identified. Request fuel and maintenance or cargo productivity separately. Select one of four two-quarter windows within the same history to keep detailed reads short. |
| Management scenarios | Enter assumptions for fuel, flying hours, cargo load, acquisition or lease, ACMI, or cost categories. Read the operating and treasury sensitivity separately. The results are ephemeral. |
| Transaction ledger | Filter by source, kind or classification. Page through the matching rows, inspect a transaction, or export the full bounded selection. Totals always cover the whole matching set. |

The management statement uses accepted, priced, non-demo human PIREPs by filing time, plus completed system flights by completion time. Flight contribution uses stored revenue less scalar cost. Missing cost follows the legacy zero convention only in the accounting bridge and is counted in coverage. Weighted unit rates use only matching covered numerators and denominators. Operating income applies signed operating company postings and deducts profit share, base pay and staff stipends. Aircraft purchases, conversions and sales are investing. Hub opening, unclear and unknown postings stay unclassified. Fuel uplift or AWB value does not create a second expense or revenue entry.

The legacy treasury adds current starting capital, stored flight profit, and all signed company entries, then subtracts the three treasury payroll kinds. In an unfiltered report, **Current treasury on legacy basis** matches the legacy Finance and CEO totals after rounding. **Closing treasury** is reconstructed as of the selected period end. The bridge includes stored-profit variance and all company posting classes. Future-dated and undated records are disclosed separately if they are present. Existing monthly statements also deduct campaign rewards and per diem and include investing postings in their net result. Flight pay and other optional wallet memos do not enter the treasury calculation. The display provides no general ledger, cash receipt dates, true financial cash flow, financing account, depreciation, accrual income or balance sheet.

Route and aircraft results show contribution before unallocated company costs. A registration alone cannot reliably link a company posting to a historical aircraft. Utilization is recorded block hours. Current availability applies recorded status and grounding checks. Historical availability days, downtime and utilization per available tail-day lack a durable denominator. Cargo weight is carried pounds across legs. It can count one shipment on multiple legs. Load factor uses matched filing-time payload ceilings. Cost and yield divide matching covered revenue or costs by the appropriate ton-distance. DC-01 evidence improves current inventory reporting. Whole-network historical demand, unique consignments across splits, and complete on-time performance remain unavailable.

## Permissions and exports

An eligible CEO with Site Administrator authority creates or edits a role in **Staff → Company → Roles**, selects the applicable **Finance** capabilities, then assigns the role. The assignee does not need Site Administrator access. Grant each report separately. Trends needs Overview or Statements and, for optional datasets, the corresponding Costs or Network grant. Management scenarios need the scenario grant and an authorized baseline. A scenario using recorded costs also needs Costs. **Export Finance reports** requires access to the selected report. Staff Observer gets the scoped aggregate areas by default, with separate grants required for the transaction ledger, commercial terms, exports or scenarios. Existing legacy screens retain their existing permissions.

All report and download requests recheck the active website session and current grants. CSV contains approved report columns, UTC bounds, reporting basis and calculation version. An over-limit export requires a narrower filter or date range. It includes the selected analytical table or statement and omits underlying raw track, customer contact, pilot identity and free-text transaction descriptions.

## Performance and operator acceptance

Reports use one read-only SQLite snapshot per request. Finance does not write a cache, start background jobs or schedule recurring reads. Complex reports may ask for a shorter range when a snapshot times out or the database is busy. SQLite rollback mode can make an operating writer wait while a report finishes. Use an approved representative staging copy for concurrent acceptance. See the [performance assessment](performance-assessment.md).

1. On staging, compare current legacy treasury in Statements with the pilot Finance and CEO totals. Verify an earlier quarter's opening plus simulated movement equals closing, and inspect the stored-profit variance, unclassified ledger and legacy monthly payroll memo.
2. Check an earlier period and the QTD comparison. Verify two tails and a directional route against retained reports, including one modeled ferry and a covered cargo flight. Check available stock and the dated-service denominator when configured.
3. Give a test Finance Manager Overview and Costs. Check authorized tabs and direct routes, then add an export or ledger grant and revoke it again. Confirm the user still lacks account, backup, ACARS publication, PIREP and ACMI award authority.
4. Run a scenario and confirm historical balances, bookings and statements remain intact. Exercise routine booking, tracking and filing while another authorized session opens reports, checking the host's actual operational write latency. Repeat with optional operational features disabled if staging supports those modes.
5. Record any missing coverage and the accepted reporting basis in the private acceptance record. Production deployment follows the existing operator workflow after review and merge.

## FIN-01A presentation acceptance

Check the report strip, toolbar, and current/closed comparison labels in both PAC themes. At mobile width, swipe the report strip and scroll inside wide tables. The first column stays in view in the main fleet, route and ledger tables. Use a sort heading in Fleet or Network to apply the existing server order. Other sortable detail tables sort only the rows already on screen. Use Inspect for secondary fields and comparable aircraft or route results. The Ledger keeps its server-defined date order and full-result totals.

Review a positive and a negative result, a valid zero, an unavailable period, and an incomplete quarter. Check exact amounts in the table, accessible card value or CSV alongside the compact card. Confirm that opening Overview or Trends makes one report request, changing an unapplied filter makes none, and opening a statement breakdown or optional trend requests only that section. On the test site, scroll to the last report control and check that it clears the fixed safety notice. The [visual evidence](ui-verification.md) records the isolated browser walkthrough.

## Public earnings and Pilot Finance

When FIN-02 is available, CEO publication lives in **Staff → Company → Finance → Publications**. The public earnings archive uses explicitly approved completed-period editions. Pilot Finance shows live legacy flight profit, personal profit sharing and reconstructed treasury history. The [FIN-02 operator guide](../fin-02/operator-guide.md) explains the publication workflow, common treasury basis and separate operator acceptance.
