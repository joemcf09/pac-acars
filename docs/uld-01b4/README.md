# ULD-01B.4 classification and dispatch review

This draft uses upstream main at `9783a4ab9e6f60eab8bc725f793c4274159f4b5a`, including the visual load-planner update in PR #280. It also includes the merged ULD-01A, ULD-01B, ULD-01B.1 and daily stocking changes through DC-07C.

ULD-01B.2 is a separate draft. Its electronics classifications, accepted placement reuse and performance oracle must be integrated before the final comparison. ULD-01B.3 was absent from upstream main at this baseline. The existing future-partner separation rule therefore remains a known integration gap. Actual external custody, confirmed repacking authority and intact ULD transfer protections remain in effect. [ULD-01B.2 PR and performance evidence](https://github.com/joemcf09/pac-acars/pull/279)

## Changes available for review

- New warehouse orders correct ordinary luxury-carton security handling, modeled individual-piece HEA classification for generic machinery, and unsupported legacy dry-ice declarations. No demand or inventory backfill is involved.
- New versioned shelf-stable packaged foods and beverages may share a compatible occupied ULD with the same cohort for the same commercial unload. The retained evidence must authorize repacking. Perishable produce, unverified pharmaceuticals and genuine secured, active-container, DG, heavy and outsize cargo can still carry independent restrictions.
- Cargo Integrity can report potentially affected historical orders by station and distinguish stored declarations, packaging evidence, custody, independent reasons, AWB counts and pounds. The report is read-only and does not grant reclassification authority.
- Staff desktop breadcrumbs and content start at the top even when the sidebar is taller. The compact navigation opens above the workspace content.
- Otto starts with globally freight-descending opportunities and uses the existing scheduled aircraft policy. Scheduled types appear in a disclosure and eligible ready types appear next to the ready-tail count. A bounded browser snapshot reuses results for sorting and pagination. A refresh, filter change, switch of origin or successful release discards the relevant snapshot, and the next interaction after 30 seconds fetches fresh results. Larger sets use server-side paging. The board identifies the source snapshot time. Planning and release reread authoritative inputs.
- Scheduled Otto planning uses the shared sticky load summary. Supplementary fuel, source, deck and financial detail is expandable. Blocking warnings stay in the primary workflow. Human load planning uses the same sticky presentation and existing packing and release policy.

## Evidence

- [Commodity catalogue matrix](commodity-audit.csv) and [reproducible export](catalogue_audit.py)
- [Handling and equipment review](handling-and-equipment.md)
- [Versioned ULD equipment audit](equipment-audit.json)
- [Before-and-after compatibility decisions](compatibility-audit.json)
- [Verification results and raw evidence](verification.md)
- [Synthetic verification and benchmark runner](measure.py)
- [Owner acceptance, deployment and rollback](owner-acceptance.md)

The reported LIMC–KJFK and PHNL–KLAX cases are owner observations. Public references support the classified behavior of the modeled packages. Production shipment records and an authorized incident snapshot were unavailable. The synthetic comparisons preserve AWB identity, input order, quantities, and physical limits within each matched case, with the stated exceptions and gaps in the verification results.

## Decisions

| Gate | Draft recommendation |
| --- | --- |
| A. Catalogue audit | Review the corrections and explicit evidence gaps. Final acceptance depends on the electronics integration and unresolved specialist evidence. |
| B. Consolidation and packing | Hold acceptance until ULD-01B.3 and the full matched release evidence are available. |
| C. Historical inventory | Review prospective classifications and the read-only station report. Preserve existing declarations and commitments. |
| D. Staff workspace | Review the shared fix and recorded viewport results. Role-specific and page-specific evidence is tracked separately. |
| E. Otto opportunities | Review freight ordering, elapsed snapshot behavior, ready aircraft and stable Plan Flight actions. |
| F. Human and Otto loadsheets | Review the shared summary, primary warnings and release workflow on desktop and mobile. |
| G. Packing and route search performance | Hold acceptance pending the ULD-01B.2 oracle and matched performance gates. |
| H. Concurrent operations | Hold acceptance pending the approved multi-user, worker and ACARS performance gates. |
| I. Technical merge | Keep in draft pending dependency integration and successful exact-head checks. |
| J. Production deployment | Hold pending all applicable gates and owner approval. |

### Proposed PAC Roadmap update

**ULD-01B.4 · Draft verification.** Prospective cargo classification, Cargo Integrity diagnostics, Staff alignment, Otto opportunity ordering and a consolidated dispatch summary are in review. Await ULD-01B.2 and ULD-01B.3 integration, exact-head regression checks and targeted operational acceptance. No warehouse refresh requested.
