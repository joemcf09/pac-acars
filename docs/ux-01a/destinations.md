# Staff destination verification

Chromium on a synthetic local site. The registry was enumerated for a CEO and Site Administrator with ACMI enabled, and a Staff account holding the scoped desk grants. Each registered destination was opened with Staff navigation expanded and collapsed at 1440 × 900. For links to standalone desks, both modes refer to the navigation preference before entering the desk.

The eight priority pages were also measured at 1280 × 720, 1440 × 900, 1920 × 1080, 2560 × 1440, 3840 × 1080, 3840 × 2160, 768 × 1024 and 390 × 844 in both modes. Expanded on tablet and mobile opens the disclosure. Viewport geometry, intentional table scrolling and rendered data were checked with synthetic fixtures. Role-specific write and denial checks rely on the automated tests listed in the [verification notes](README.md).

| Registered destination | Layout | Expanded | Collapsed | Chromium widths | Account | Findings and treatment |
| --- | --- | --- | --- | --- | --- | --- |
| CEO desk (`ceo`) | Dashboard | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Roles & Permissions (`roles`) | Tabs, forms and tables | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Complaints (`complaints`) | Queue cards and form | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| News & Announcements (`news`) | Form and table | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Partner Photos (`pphotos`) | Image cards and form | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Pilot Roster (`roster`) | Filters and table | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Applications (`applications`) | Review queue | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| PIREP Review (`reviews`) | Review cards and actions | Rendered | Rendered | 1280, 1440, 1920, 2560, both 3840s, tablet and mobile | CEO / Site Administrator | Two-column review card reflows into details followed by decisions. Mobile card overflow fixed. |
| Pilot Support View (`support`) | Search and detail | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Transfer Hours (`transfers`) | Review queue | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Activity (`activity`) | Dashboard and tables | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Engagement (`engagement`) | Dashboard and cards | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Academy Desk (`academy`) | Scoped content desk | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Flight Support (`flightops`) | Dashboard and tables | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Network Dashboard (`networkdashboard`) | Dashboard | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Scheduled Operations Center (`schedules`) | Operational dashboard, tables and editors | Rendered | Rendered | 1280, 1440, 1920, 2560, both 3840s, tablet and mobile | CEO / Site Administrator | Specialized SOC workspace and policy controls retained. |
| Communications Center (`hoppie`) | Messaging desk | Rendered | Rendered | 1440 | CEO / Site Administrator | Specialized communications layout retained. No external message service exercised. |
| Exceptions (`exceptions`) | Queue and form | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Events (`events`) | Cards and editor | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Relief Missions (`relief`) | Cards and editors | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Tours & Rotations (`programmes`) | Filter bar, table and editors | Rendered | Rendered | 1280, 1440, 1920, 2560, both 3840s, tablet and mobile | CEO / Site Administrator | Full routes, separate metadata and number series, filter bar and bounded table with sticky headers. |
| Automated Operations (`autoferry`) | Dashboard, forms and tables | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Cargo Stock (`cargostock`) | Inventory tables and controls | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Cargo Campaigns (`campaigns`) | Cards and editors | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| ACMI Contracts (`acmi`) | Contract tables and details | Rendered | Rendered | 1440 | CEO / Site Administrator | Availability updated by the ACMI workflow. Existing contract page layout retained. |
| Airframes (`airframes`) | Form, filters and fleet table | Rendered | Rendered | 1280, 1440, 1920, 2560, both 3840s, tablet and mobile | CEO / Site Administrator | Existing scrollable fleet table, sortable headers and retirement workflows retained. |
| Fleet Types (`types`) | Forms and fleet table | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Maintenance (`mx`) | Maintenance cards and actions | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Fleet Market (`market`) | Fleet market and forms | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Livery Library (`liverylib`) | Scoped asset library | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Finance (`finance`) | Tabbed dashboards and tables | Rendered | Rendered | 1280, 1440, 1920, 2560, both 3840s, tablet and mobile | CEO / Site Administrator | Existing financial dashboard and its internal layouts retained. |
| Fuel Economy (`fuel`) | Specialized grids and forms | Rendered | Rendered | 1440 | CEO / Site Administrator | Specialized Fuel Economy panels retained. |
| Shop Management (`shopadmin`) | Catalogue table and editor | Rendered | Rendered | 1280, 1440, 1920, 2560, both 3840s, tablet and mobile | CEO / Site Administrator | Existing paged catalogue and sticky-header table retained. |
| Site & Rules (`site`) | Settings and paired form panels | Rendered | Rendered | 1280, 1440, 1920, 2560, both 3840s, tablet and mobile | CEO / Site Administrator | Panel width responds to content area. Reflow fixes clipping and narrow form fields. Baseline expanded content overflow was 92 px. |
| Feature Management (`features`) | Feature controls and confirmations | Rendered | Rendered | 1280, 1440, 1920, 2560, both 3840s, tablet and mobile | CEO / Site Administrator | Inline ACMI controls and history. Compatible legacy sign-in. Same-origin authority checks. |
| ACMI Contract Administration (`acmiSettings`) | ACMI confirmation workflow | Rendered | Rendered | 1440 | CEO / Site Administrator | Existing editor shares ACMI authorization and confirmation with Features. |
| Problem Reports (`reports`) | Report list and detail | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Operations Health (`health`) | Operational status dashboard | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Usage (`usage`) | Dashboard and tables | Rendered | Rendered | 1440 | CEO / Site Administrator | Shared shell update. Existing module layout retained. |
| Media & Communications (`creative`) | Scoped media desk | Rendered | Rendered | 1440 | Scoped Staff | Shared shell update. Existing module layout retained. |
| Academy Desk (`academy`) | Scoped content desk | Rendered | Rendered | 1440 | Scoped Staff | Shared shell update. Existing module layout retained. |
| Ops Desk (`operations`) | Scoped operations dashboard | Rendered | Rendered | 1440 | Scoped Staff | Shared shell update. Existing module layout retained. |
| Commercial Desk (`commercial`) | Scoped commercial dashboard | Rendered | Rendered | 1440 | Scoped Staff | Shared shell update. Existing module layout retained. |
| Aircraft Recommendations (`recs`) | Scoped recommendation queue | Rendered | Rendered | 1440 | Scoped Staff | Shared shell update. Existing module layout retained. |
| Livery Library (`liverylib`) | Scoped asset library | Rendered | Rendered | 1440 | Scoped Staff | Shared shell update. Existing module layout retained. |

The registry produced 45 account and destination combinations across 43 distinct destinations.
Academy Desk and Livery Library were exercised under both accounts. The matrix covers the landing views of standalone desks. External services, connected simulators and production data were outside this local browser exercise.

Baseline and corrected viewport values and the complete screenshot series are included in the exported evidence.
