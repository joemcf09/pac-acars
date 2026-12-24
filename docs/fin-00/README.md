# FIN-00 — Executive assessment (23 December 2026)

**FIN-00 accepted. FIN-01 is implemented for review within draft PR #209.** The [operator guide](operator-guide.md) describes the implemented Staff Finance Center. The assessment below retains the original design baseline and its source limitations.

## Evidence and scope

Source baseline: [upstream main 01f025f](https://github.com/joemcf09/pac-acars/tree/01f025f5aa926960ba4d0ce148060039945f799c), including ACMI-02A #205, ADM-01 #206 and DC-00/DC-00A #207. DC-01 #208 landed after the assessment and is included in the implementation baseline. SOC-01/01A/02, ownership, ferry and fuel work are present. See [DC-00](../dc-00/README.md), [ACMI roadmap](../acmi-02a-commercial-model.md), [ADM-01](../adm-01/authorization-audit.md), [SOC-02](../soc-02/acceptance.md).

No production database or sanitized backup was supplied; all findings describe source behavior, not measured production balances, errors or coverage. FIN-01 implementation evidence is tracked in the private PAC-VA Roadmap. Staging operator acceptance remains outstanding.

## What PAC can report

PAC is already financially modeled. [company.py](../../company.py) calculates monthly statements; [app.py](../../app.py) has a legacy /api/finance used by the pilot-facing finance UI. [system_flights.py](../../system_flights.py) unifies human reports and automated crossings. These are a much better starting point than a parallel accounting application.

| Ready / limited | Management use |
|---|---|
| Ready from existing sources | Accepted priced operating revenue/cost/profit; accepted flights, block hours, carried payload, directional routes; system ferry movements and modeled costs; company ledger entries; treasury under existing formula; historical cost mix when recorded. |
| Derivable with defined coverage | Quarterly growth/margins, unit costs, route/tail contribution, weighted fuel efficiency and load factor on covered records, historical treasury restated using current settings, investing outflows/proceeds, current lease commitments, liquidity proxy. |
| Partial or unavailable | True cash receipts and payments versus simulated expense recognition; complete balance sheet, depreciation, historical asset days/availability, exact historical opening capital, claims/reversal history, realized customer-level cargo revenue, finalized historical on-time/deadline and unmet demand measures. |
| Future dependency | Managed ACMI actual settlements, obligation fulfillment, dedicated capacity, customer contribution; persistent cargo demand and conserved custody. Show contracted terms separately from results. |

## Accepted reporting decisions

1. Maintain **legacy simulated treasury** parity for unfiltered reports; separately disclose monthly statement people categories excluded by legacy cash (per diem and campaign). Independently distinguish simulated crew cost from actual wallet pay; don't double-count the latter.
2. Recognize PIREP economics as currently accepted, by filed time; system ferry by completion; ledger/wallet by entry time. Historical periods are **restated as of query**, not certified closes. Do not reprice with today's settings, infer book values or invent cash receipts.
3. Separate investing (purchase/conversion/sale) from operating activity; report a management result before capital movements and an explicit treasury bridge. Hub setup remains unclassified, lease up-front charges stay as posted, and insurance corrections keep their signed treatment.
4. Keep granular availability, cargo demand, settlement and commitment metrics gated until evidence supports them. No backfill by assumption.

## Architecture and performance

Use direct bounded read-only queries in a dedicated reporting module, a short consistent SQLite snapshot and optional bounded process-local TTL cache only if measured. Zero new tables, columns, indexes or recurring background queries at launch. No database changes simply to populate a dashboard. Do not invoke runtime migrations from reporting. Use accepted/report and system date indexes by querying the two branches directly; cost JSON only for selected detailed reports; ledger/wallet use grouped scans. The large fixture (100,000 reports, ~399 MiB) returned quarterly aggregate in 162 ms median and eight-quarter detailed query in 3.2 seconds median on local Windows hardware; not a single-vCPU production SLA. A long read in rollback journal mode blocked the synthetic writer, so release snapshots promptly and cap/interrupt work. Full details in [performance assessment](performance-assessment.md).

Optional completed-quarter summary storage is a later evidence-based decision only; a historical report correction can change totals without increasing a high-water mark. No operating code will depend on reports.

## Review package

- [Source inventory](financial-data-inventory.md) and [statement model](financial-reporting-model.md)
- [Metric dictionary](kpi-dictionary.md) and [management analytics](management-analytics.md)
- [Reporting architecture](reporting-architecture.md) and [performance assessment](performance-assessment.md)
- [Authorization](authorization.md) and [UI concept](ui-concept.md)
- [Consolidated FIN-01 requirement](implementation-plan.md)
- [Reproducible synthetic benchmark](benchmark.mjs)

**Implementation handoff:** verify the reporting basis, real retained coverage, delegated access and concurrent operational latency on staging using the operator guide. FIN-01 introduces no reporting tables, indexes, persistent report records or deployment changes.
