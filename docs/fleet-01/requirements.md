# FLEET-01 — Fleet Management and Scheduling Usability Improvements

FLEET-01 covers Heritage override persistence, the Staff Fleet & Maintenance workspace, and Staff Scheduled Operations Center (SOC) usability. The combined changes are in PR #240.

## Fleet & Maintenance

- Load saved Heritage relationships for stock and Staff-created types at startup and on cross-worker reload. Keep replacement eligibility, intentional clearing, and restoration behavior.
- Keep the compact roster, existing commitments, maintenance and fuel details, and authorized management actions. Show ownership alongside aircraft type and support separate filters for owned aircraft, dry leases, and wet leases.
- Use the same contextual help and action menu controls in Fleet and SOC. Help is available on hover, keyboard focus, and touch across PAC light and dark themes.

## Scheduled Operations Center

- Use the available width for the schedule list and a collapsible inspection and editor panel. Make service names clickable, show the ICAO sequence alongside city names, retain the active page and filters, and keep cross-page selection.
- Put secondary actions in menus and Legacy Migration under Import and export. Preserve permission checks, confirmations, publication previews, and audit history.
- Group the editor into service details, numbers, operating pattern, equipment, validity, advanced settings, validation, and publication. Keep dated fields in Advanced mode. Retain unsaved inputs per scheduling model while the editor is open and confirm conversion of a saved draft.
- Generate names from the ordered ICAO sequence for new schedules in either model, directional pairs, copies, reversals, and imports without a custom name. Keep flight numbering independent. A manually entered name stays stable when the route changes, and Staff can reset it to automatic.
- Preserve contract-controlled names. When copying existing schedules, keep explicitly custom names and customer-specific legacy names. A reverse defaults to a new directional name for ordinary service. Older CSV files with a supplied name keep that name. CSV files can request automatic naming by leaving it blank or using the optional `name_mode` column.

## Bulk name normalization

The name workflow previews selected services across pages or every service in the current filtered result. It recognizes exact legacy catalogue titles linked to the same airports. Other historical names need individual approval or explicit approval for the remainder of that preview. Contract-linked services, unresolved revision drafts, future-effective releases, and withdrawn releases are skipped for individual review. Confirming writes name-only drafts under the existing edit grant.

Published names change through the existing validation, effective-date, and publication workflow. The operation preserves service IDs, occurrence IDs, equipment, flight numbers, legacy links, and operational associations. Deployment does not run name normalization.

## Storage and rollback

Naming intent is optional metadata in the existing service terms JSON. The database schema needs no migration. The CSV parser accepts the earlier column layouts. Reverting the application removes the new editor actions and leaves persisted names readable. Discard unpublished normalization drafts through SOC when appropriate. If a name revision has already been published, restore the earlier display name with another reviewed SOC revision. Keep the historical revision and dated operation records intact.

## Nominal range and simulated flight release

- Keep `range_nm` and the existing fleet reference values. Fleet and pilot views identify it as a nominal range. SOC validation, CSV dry runs, publication, and flight planning warn when a planned sector exceeds it.
- Keep equipment, runway, retirement, maintenance, aircraft position and ACMI assignment controls. Apply flight performance checks when planning an individual release. Use PAC's existing trip, taxi, alternate, contingency and reserve estimate or a validated SimBrief OFP. Verify tank capacity and the applicable structural payload, zero fuel, takeoff and landing weight limits.
- Limit manifested and transfer cargo to the payload available with the planned fuel. Continue using the existing packing, volume and offload workflows. Require a feasible plan to release a flight. Staff can record verified usable fuel capacity for a custom aircraft in its existing fleet record.
- Apply fuel and weight screening to routes generated as flyable offers and to automatic ferry legs. The technical-stop search keeps its bounded search, runway, fuel service, airspace and maintenance rules. Nominal range does not set its search distance.

See [nominal range verification](nominal-range.md) for the before-and-after CSV results and the remaining planning constraints.

## CSV flight-number conflict resolution

- Default ordinary imports to automatic conflict resolution. Reserve valid requested numbers across the file before allocating replacements. Keep the operating namespace and apply the configured blocks, customer and parity rules, date and time restrictions, and active-operation protections. Prefer a compatible adjacent number for recognizable outbound and return pairs.
- Show requested and proposed numbers, reasons and dispositions in the dry run. Save reviewed definitions as drafts, with an explicit confirmation to omit unresolved number conflicts. Keep malformed CSV rows blocking. Require a fresh preview if availability changes before confirmation.
- Keep the source key and associate the original CSV definition with the resolved draft in the existing audit history. Reimporting that source keeps the existing service and assignment. ACMI-managed allocation and publication continue through their existing workflows. The CSV format and service and sector limits stay the same.

See [CSV conflict resolution verification](csv-number-conflicts.md) for the 25-service ABX fixture and transaction coverage.

## Network Health

- Open the audit on demand from the SOC Schedules toolbar. Default to seven days of published Basic and Advanced services. Offer proposed drafts, an inclusive period of 1 to 31 days, aircraft type and fleet division filters.
- Summarize unique directed airport pairs and keep schedule and sector totals separate. Include all applicable sectors of a multi-sector service. Show missing inbound and outbound links, limited connectivity, isolated components, no-return paths and eligible aircraft types with no outbound option.
- Follow published effective revisions, seasonal validity, operating days, exceptions and cancellations. For proposed results, overlay a usable draft from its proposed effective date. Keep retirements effective and identify omitted incomplete drafts.
- Use the existing SOC View permission, fleet eligibility rules and contextual help. An airport action filters the existing schedule list. Findings remain advisory and the request uses a read-only snapshot of existing data.

[Network Health implementation, screenshots and full-catalogue evidence](network-health.md)
