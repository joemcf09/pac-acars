# FIN-00 — Staff Finance Center concept

Assessment-only wireframes, illustrative simulated amounts and dates (not PAC financial data). Reuse PAC Staff styling and navigation semantics, not a new theme. Route Staff → Finance; do not replace the legacy pilot finance page. Finance loads nothing on Staff navigation or initial app bootstrap until its section opens. Accessible keyboard controls, responsive 2→1 column grid; table horizontal scroll only when necessary, sticky headers, sortable numeric columns, typeahead using already loaded approved filter catalogue; don't require another bootstrap data fetch.

## Executive overview

```text
Staff / Finance                         Simulated finances • UTC
[2026 Q4 ▾] [Quarter to date ▾] [Compare: prior-year elapsed ▾] [Refresh]
Oct 1 – Dec 23 UTC | Current quarter (partial) | As of 18:00Z (example)

 Overview  Statements  Fleet   Network & Cargo   ACMI   Costs   Trends
 Scenarios   Ledger     (only sections the assigned role may access)

 $12.8m             $9.2m             $3.6m             28.1%
 Revenue            Operating expense Management result Operating margin
 +8.3% YoY          +5.1% YoY         +17% YoY          +2.1 percentage pt

 $18.4m             +$2.1m            2,148             7,910
 Simulated treasury Treasury movement Accepted flights  Block hours
 restated           investing included (human)          human + modeled split

 [Quarterly revenue/cost bar chart]    [Restated treasury line]
 2025Q4 ... 2026Q3  Q4TD (hatched)     with cash/adjustment notes

 Performance to review                [Coverage / reconciliation]
 Route      Flights   Contribution     Priced reports: 98% (illustrative)
 AAA-BBB       42      -$43k            Unknown cost breakdown: $7k
 CCC-DDD       20      -$15k            Cash bridge residual: $0
 [View Network]                        [View Statements]
```

Company-wide treasury cards do not change into fictional allocated cash when aircraft or customer filters selected; either show full-company card explicitly or hide for filtered cohort and display attributable contribution instead. Use neutral variance when no favorable direction established (e.g. maintenance expenses). Coverage and "unavailable" link to metric metadata. Current QTD compare equivalent elapsed prior period default; completed quarter full comparison, date selector custom and TTM/YTD. Selected period retained across sections; filters apply where authoritative and reset explicitly if irrelevant.

## Financial Statements and position

```text
[Income | Treasury bridge | Financial position]    [Export CSV if permitted]
Management Income           Current QTD    Prior elapsed   Variance
Operating revenue              $12.8m          $11.8m        +$1.0m
  Scheduled / charter / other        ▸  (exclusive activity categories)
Flight costs                   ($8.6m)         ($8.0m)      ($0.6m)
  Fuel / Crew / Maintenance          ▸  (drill breakdown)
Company operating costs        ($0.6m)         (...)           ...
Management operating result      $3.6m         (...)           ...
Capital movements outside P&L  ($1.5m)         (...)           ...
Unclassified & basis adjustments      $0         (...)           ...
True net income: unavailable — no accrual ledger
Treasury: opening + operating proxy + investing + unclassified = ending
Financial position: current fleet/lease terms/fuel value coverage; no GAAP BS
```

Transactions expandable to source link when allowed, ledger list time/date, category, reference, signed amount, provenance and reconciliation class; stable sort and bounded pagination. Unknown category shown, no fabricated 0; CSV includes report basis/time/coverage and full bounded matching data, not only displayed page.

## Fleet / network / costs / commercial

```text
Fleet economics [Type ▾] [Registration / asset ▾] [Ownership ▾]
Tail(asset)   Type  BH     Revenue     Flight cost   Contribution   $/BH
N*** (abc…)   B763  420    $1.2m       $0.9m         $0.3m         $714
Former tail    ...   ...      ...          ...           ...         ...
[Unallocated overhead: ...] [Current state vs historical scope ▾]

Network & Cargo [Origin ▾] [Destination ▾] [Service ▾] [Division ▾]
Direction Flights Cargo lb Eligible cap LF Contribution $/BH SOC completion
AAA-BBB      42     ...     unknown     —  -$43k       ...  partial
[Demand / inventory coverage: current only until verified historical custody]

ACMI & Commercial [Customer ▾] [Contract ▾]
Agreement       Terms        Target     Actual credited    Revenue
Illustrative A  flexible     60 BH      unavailable        unavailable
[Actual results require future managed settlement; registered terms only]

Costs [Category ▾] [Group by type / route ▾] [Comparison ▾]
[Activity versus unit-cost variance bridge] [Fuel and maintenance trend]
```

Fleet and route drill: frozen operating data, qualifying counts, unknowns, period, current status only in clearly labeled block. Tabs for trend plots and sortable tables; no automatic detail fetch in other tabs. Charts use totals, weighted ratios, units, negative zero-line and incomplete QTD appearance. Scenario sliders/inputs with baseline and assumed changes, resulting delta for management result and treasury proxy; resetting discards, no saved scenarios. Heavy detailed aggregation only on explicit tab click.

## FIN-01 screens

The Staff Company group includes Finance for authorized users. Staff users who only have a reporting role see a scoped Finance entry. Tabs, period controls, weighted cards, charts with a partial-period treatment, keyboard-focusable tables, bounded CSV and drill dialogs follow existing Staff styles. The Overview compares the selected period and its prior interval; the full history opens under Historical trends. Statements fetch their optional cost and revenue breakdowns only when expanded. Historical fleet, current position and unallocated company postings are labeled separately. The [operator guide](operator-guide.md) documents the resulting controls and limits.

## FIN-01A presentation

The Finance tab opens a nine-item report strip inside Staff. The strip keeps one selected report visible, uses PAC red for the selection and scrolls horizontally on narrow screens. Arrow keys, Home and End move focus within the strip. Enter or Space opens the focused report. The shared toolbar keeps the period, comparison, explicit refresh and authorized CSV action together. Report-specific filters live in a disclosure. Report headings are followed by the applied UTC interval, reporting status and as-of time.

The Overview leads with four operating KPIs, a grouped financial comparison and a separate treasury and liquidity panel. The supporting scorecard and crewed/automated summary stay below the financial indicators. Statements aligns the comparative income statement with the simulated treasury bridge, permits explicit breakdown requests and keeps current Financial Position separate. Fleet and Network use compact sortable tables and signed contribution rankings derived from the rows already returned. Commercial separates awarded terms and customer exposure from crew placement. Costs groups recorded cost categories visually while preserving signed company postings and the activity/rate bridge. Trends uses separate scales and gaps in recorded series. Scenarios places assumptions beside recorded and modeled results. Ledger gives the full matching set its own summary and preserves newest-first paging.

Compact cards retain exact amounts in their text alternatives and tooltips. Detailed tables and exports retain their existing precision. Positive contribution, loss, neutral changes and caution have separate semantic treatments. The expense series uses amber, revenue uses blue, and comparisons use existing PAC theme surfaces. Total spending variance is neutral without evidence of a favorable or adverse result. Missing values use N/A. Partial periods have a visible status and a distinct chart treatment. All charts reuse existing responses with no new charting dependency. See the [before and after gallery](ui-verification.md).
