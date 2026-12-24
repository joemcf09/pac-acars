# FIN-02 · Public Investor Relations and Earnings Reporting

| Audience | Entry point | Reporting basis |
| --- | --- | --- |
| Public | Website footer → Pagani Aviation Group → Investor Relations | CEO-approved earnings editions for completed UTC quarters and years |
| Pilot | My career → Finance, or `/#finance` | Live legacy operating summary, simulated treasury and the signed-in pilot’s profit share |
| Staff | Staff → Company → Finance | Live FIN-01 management analytics with delegated reporting permissions |
| CEO | Staff → Company → Finance → Publications | Private review, approval and public release control |

Quarterly URLs use `/investor-relations/2025-Q1` and annual URLs use `/investor-relations/2025`. The landing page shows the latest active release by publication date and links the archive by year. Reports include aggregate financial and operating highlights, coverage notes, approved comparisons, management commentary, revision identification and a browser print layout. The public route uses a standalone PAC page, with local assets and no application bootstrap or SQLite access.

CEO generation runs the established FIN-01 read-only calculations for one closed period. It writes a narrow projection and captures the selected figures when approved. Annual results are calculated from the full-year source period. The annual edition also carries quarterly results computed at generation time. The different review dates for annual and quarterly editions can produce legitimate differences.

Published editions, drafts and administrative events are files under `$PAC_DATA_DIR/investor_relations/`. The active manifest switches atomically to the approved artifact and corresponding history event. Earlier editions and audit details are accessible to the CEO through the private workflow. Browsing the public page reads the manifest and one approved artifact for the selected period.

There are no new SQLite tables, columns, indexes, journals, background jobs, polling, external services or operational settlement changes. Pilot Finance retains its existing route and API fields. The added treasury series groups the same signed movements used for FIN-01 reconciliation.

- [Public data policy](public-data-policy.md)
- [Publication and recovery workflow](publication-workflow.md)
- [Operator acceptance guide](operator-guide.md)
- [Security and performance verification](security-and-performance.md)
- [Synthetic browser screenshots](screenshots.md)
