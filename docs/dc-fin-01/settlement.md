# Cargo revenue recognition and settlement

PAC prices commercial freight separately from custody, aircraft expenses and pilot compensation. An existing warehouse AWB can be a new sale, an onward consignment, prepaid recovery, or a partner movement. Selecting any of these through Cargo Transfer has no accounting meaning on its own.

## Commercial terms

| Freight or flight | Pricing and financial treatment |
| --- | --- |
| Generic scheduled, eligible for tariff | The existing booked tariff times chargeable kg establishes the obligation. The original booking's tariff is frozen, including when its paperwork names an onward destination. Freight removed from a release earns nothing on that flight. |
| Unpaid native warehouse order, eligible for tariff | Keep the original AWB. For a direct movement use the booking's existing frozen tariff. For a connecting movement use the same tariff formula over the commercial origin-to-final distance and keep the frozen booking service factor. The booking quotes the charge and the first filed movement preserves it for later operators. Retain a prior valid entitlement when one exists. |
| Flight-level cost-plus | Use the existing quote and delivery proration for the qualifying sector freight. Cost-plus is a flight-level service contract. PAC can still earn separate explicitly priced sectors. Cargo with a frozen shipment charge earns its supported allocation and its pounds are removed from the cost-plus basis. Documented prepaid and external exceptions are also excluded from that basis. A cost-plus effect does not establish an exact AWB allocation. |
| Charter minimum | The existing charter guarantee remains a separate component of eligible booking-origin service. It does not increase any shipment's commercial charge. |
| Exact offload on a new tariff release | The carried and left-behind units share the original entitlement, split by chargeable weight with a rounding residual. The warehouse fragment carries its original commercial root and its own physical identifier and entitlement. It earns when subsequently carried. |
| Prepaid recovery | The existing explicit marker suppresses another freight charge. Both estimate and settlement honor its weight deduction. Legacy notional cap recovery keeps its current terms, since the app cannot reconstruct exact original unmanifested units. |
| Partner freight | Bridge custody and document terms alone establish no PAC charge. Unknown partner freight is visible as an exception. Staff may record a supported PAC-only charge or verified remaining amount and its source reference. PAC does not issue a new Bridge invoice. |
| Empty positioning, training, crew placements and ACMI | Continue using their applicable existing terms. Positioning earns zero freight revenue. |

The amounts printed on an AWB are document values. Declared cargo value, insured value, or a printed prepaid label alone do not move the company treasury.

## Allocation through the network

Each eligible amount is frozen in cents with commercial endpoints and chargeable weight. For the issued fragment, origin is zero progress and its contract destination is 100%. An intermediate station's progress is the reduction in great-circle distance remaining, divided by the original distance. A qualifying flight earns only its forward interval. Already credited intervals are removed before calculating settlement. This uses the commercial endpoints whenever there is no complete booked itinerary and requires no route optimizer or background reconciliation. Reroutes use their actual arrivals. Backtracking and repeated sectors cannot enlarge the amount. A backward or sideways sector that adds no progress earns no shipment revenue under this policy. Sector profitability therefore reflects the performed commercial progress, including zero-revenue positioning or detours.

Accounting uses differences between rounded cumulative cent amounts. On a continuous itinerary this absorbs the rounding residual at delivery. All related fragments stay within the original obligation. The app continues to store whole-dollar flight amounts. The Finance transaction detail exposes the AWB cents for reconciliation to the rounded totals. A verified final road feeder arrival closes the interval as part of the air waybill service. The app has no separate ground-delivery financial event. On routes where the cargo remains at a station, the model recognizes only that station's progress. Existing flight diversion, priority and urgent credits apply to the attributable interval and leave the credited interval covered. There is no later recovery of a service credit through repeated loading. Actual offloaded units are handled explicitly. If the source supplies only a reduced aggregate carried payload and no better partition, the calculation credits the corresponding fraction of each otherwise eligible interval. It uses the physical manifest when available.

The company books the same dollar once in the accepted PIREP or completed automated operation. AWB effects support that figure and are not treasury entries. Company, route, fleet, quarterly and investor reporting continue reading accepted operating flight records. Published historical results retain their saved basis. Human hourly compensation is independent. Profit share continues to use positive settled flight profit. Automated settlement has no wallet side effects.

## Review and existing data

Bookings created before the accounting version change keep their frozen financial behavior. New bookings classify native orders at their first verified warehouse tender, existing recognized booking-origin freight, proven legacy tariff transfers, identified recovery, and external or uncertain records. A historical accepted cost-plus amount cannot tell staff which native order was already compensated. Verified old uncredited tariff movements have no retroactive earning effect. New sectors can earn forward progress under the new rule. Any unsupported prior share stays visible. A confirmed paid amount or partially recognized entitlement can be initialized through staff reconciliation without writing a historical PIREP.

Staff can select **Commercial accounting** from the expanded AWB history in Cargo Inventory. The protected shipment reconciliation endpoint is `GET /api/staff/cargo-commercial/<shipment_id>`. It shows classification, frozen terms, active and voided effects, and recognized and remaining cents. For an eligible unreserved warehouse shipment, post a decision to the same endpoint from a signed-in staff session. Set `disposition` to `unpaid`, `recognized_legacy`, `partially_recognized`, `prepaid_recovery`, `externally_settled`, `approved_charge` or `unresolved`. Include an evidence `reference`. A partial recognition or a confirmed PAC charge also requires `eligible_cents` for the amount remaining. Record the source of authority and prior settlement evidence before submitting. The decision is auditable and freezes when used. A further change to already verified terms requires an authorized financial correction and review. Untracked manual reports retain their intentionally unpriced workflow because they provide no actual payload or fuel settlement. Their custody records enter the same evidence review when moved onward.

Pending PIREPs display a provisional estimate. Acceptance verifies retained custody events and posts the effect in the flight transaction. Rejecting a credited PIREP voids its effects and reconciles posted profit share; hourly pay follows established rules. Reinstatement checks current covered intervals before paying again. Flight deletion voids the supporting records and reverses profit share on managed flights. Repeat requests reuse the original operation result. Filing and finance are transactional. Existing wallet retry logic pays an accepted PIREP once if interrupted before first payment. Review changes to already paid profit share are atomic with the PIREP change.

## Read-only historical impact

Run the analyzer against an authorized, consistent SQLite backup with private file permissions.

```console
python tools/cargo_revenue_impact.py /path/to/logbook-copy.db --from 2026-12-06 --until 2027-01-01 > cargo-impact.json
```

The end date is exclusive UTC. Use a backup made through SQLite's backup API or the supported PAC backup procedure to include committed WAL data. The analyzer opens the destination with SQLite read-only and query-only flags and does not import the Flask app. It reports first pickup and intermediate history, retained manifested and potentially displaced weights, confirmed transfer exclusions, and the potential company and pilot difference for measurable direct deliveries. Quantification needs the saved tariff, chargeable cube and qualifying movement evidence. It omits unsupported through-charge assumptions, unknown rates and charter minimum cases. Cost-plus recovery rows flag potential estimate exposure where historical previews were not retained. Review the unresolved counts with the quantified subset. The output is a counterfactual for owner review, with no effect on cash, wallets, archived PIREPs or published statements.

## Upgrade, recovery and Otto integration

Take a consistent database backup before deployment. Normal PAC startup adds empty commercial tables and indexes. Repeat startup is safe and performs no historical updates. After upgrading, verify a managed first-pickup booking, a generic release, an intermediate movement and Finance transaction detail using a copy of operational data. Check pending and rejected PIREPs against accepted flight totals.

After interruption, retry the same human filing or automated operation ID. A failed transaction rolls back both the movement and the financial effect. Leave the commercial tables in place during a code rollback. To preserve the new settlement semantics, drain or hold active commercial flights and pending reviews before returning to an older application. For a full database restore, use the verified pre-upgrade backup and reconcile all post-backup operations before re-opening dispatch. Dropping the commercial tables while retaining later PIREPs would lose the duplicate-recognition evidence.

Otto uses `cargo_revenue.prepare` during preview and commit with the same distance and road-delivery service. Persist the plan with its release. At arrival, run the existing custody transition, then call `cargo_revenue.settle_completion` with a stable `OTTO:<id>` operation reference and the exact arrival event key prefix inside the completion transaction. The returned economics replace the estimate in the existing completed-flight record after any inventory fuel settlement. Normal and expedited completion use the same function. Empty positioning has no commercial plan. Older committed Otto operations retain their existing saved terms. Upstream PAC's migration and human settlement do not require the Otto feature branch.

## Matched-flight evidence

B738F PAC1022, KCVG–KCLT, 30,000 lb, identical simulated block time and fuel. Operating cost remained $7,899 and hourly pay $256.20. The native sample has a different documented chargeable cube from the synthetic generic manifest.

| Tariff manifest | Before revenue | After revenue | Before profit share | After profit share |
| --- | ---: | ---: | ---: | ---: |
| All generic | $27,781 | $27,781 | $994.10 | $994.10 |
| 15,000 lb generic and 15,000 lb native | $13,891 | $27,226 | $299.60 | $966.35 |
| All native first pickup | $0 | $26,670 | $0 | $938.55 |

The verification fixtures cover first pickup, ordinary transfer, overlapping and reversed progress, split weights, retries, pending and rejected reports, a partner fee supported by synthetic staff evidence, prepaid cost-plus and read-only historical assessment. Live operator acceptance and historical remediation are separate owner decisions.

## Internal Interline transportation

Confirmed Bridge intake can freeze a PAC tariff for the gateway-to-destination obligation. The existing DC-FIN-01 terms hold the chargeable weight, route basis, effective rate, maximum and tariff model with multiplier. Recognition uses the same movement intervals, service credits, operation keys and overlap protection as PAC freight. This applies to accepted PIREPs and settled Otto releases. A reciprocal or adjusted 0% entitlement has a zero ceiling. Its carried weight remains excluded from the flight-level cost-plus charge. Native PAC freight retains its existing terms when handed to another carrier.

The migration initializes unreserved, never-carried warehouse AWBs with a confirmed inbound receipt and no existing terms, review or financial effects. Established evidence is preserved. Ambiguous carriage is sent for review through Cargo Inventory. Historical financial records and committed releases retain their existing treatment. These amounts are internal simulation revenue. The Bridge does not receive or settle them. See [Interline operations](../interline/operations.md).
