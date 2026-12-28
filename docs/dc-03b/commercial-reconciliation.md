# Interline and historical Otto reconciliation

## Production source evidence

The authorized representative production snapshot is unavailable. All cases below remain open. The source must include the original releases, actual movement events, terms, Bridge receipts, operation records and treasury entries. A new tariff or an estimate from today's routing supplies no historical entitlement.

| Case | What the retained evidence must establish |
| --- | --- |
| PAC1471, KDFW → PANC, N765PC | Match the UTC release and operation, aircraft, original dispatch, units, any documented offload, arrival and accounting. The earlier synthetic replay demonstrates a packing defect capable of losing 1 lb. It cannot establish the cause or financial effect of this production case. |
| AWB 901-29148254 | Check that the 41,299 lb and 381 reported pieces match the original receipt, reservation, and custody chain. Identify any deferred or recognized intervals and whether the movement qualified for settlement. |

## Interline

| Reported AWB | Station | Reported shipment | Reported estimate | Evidence disposition |
| --- | --- | --- | ---: | --- |
| 901-1009683 | KDFW | Florida Air Express & Air Cargo, tropical fruit, 55,116 lb | $0 | Unclassified pending source evidence |
| 901-1009705 | KDFW | Florida Air Express & Air Cargo, pharmaceutical supplies, 22,046 lb | $0 | Unclassified pending source evidence |

In release and warehouse estimates an unresolved charge is shown as unknown. An earlier `unpaid` review by itself supplies no Interline rate or agreement. A zero under frozen reciprocal terms and externally settled or previously covered carriage have separate dispositions. A documented zero for company ULD or equipment can be recorded through the existing commercial review of eligible warehouse AWBs. It freezes a zero obligation on commitment and carries the evidence reference in the review. Cargo descriptions alone do not authorize a charge or waiver.

Use the full audit to select Interline inbound and outbound AWBs across all statuses and dates. Reconcile Bridge identity and partner, claim/acceptance and locally confirmed custody, intake weight and original partner pieces, tariff or agreement in effect at acceptance, frozen chargeable weight, recognized intervals and voids, carriage, final delivery, acknowledgement and associated operation. An archived, immutable tariff or dated agreement tied to the acceptance is needed for an historical entitlement. Receipts added by this change capture input weight, original and normalized pieces, and intake-time policy for future audits. Previously backfilled terms lack that newly captured provenance and should be compared to the original agreement if questioned.

If retained records support an unreserved warehouse shipment's remaining charge or external settlement, the existing **Commercial accounting** review records the supported amount or disposition and an evidence reference. Prior effects and frozen terms require a separate owner review. Cases with missing terms, ambiguous partner status, or an untraceable recognition remain unresolved pending evidence.

## Historical Otto

| Flight | Sector | Reported revenue | Reported expense | Reported result | Disposition |
| --- | --- | ---: | ---: | ---: | --- |
| PAC3002 | KJFK → LIMC | $0 | $111,553 | −$111,553 | Unclassifiable |
| PAC1469 | KCVG → PANC | $0 | $155,829 | −$155,829 | Unclassifiable |
| PAC5001 | LIMC → OMDW | $0 | $89,901 | −$89,901 | Unclassifiable |
| PAC1035 | KLAX → KCVG | $0 | $44,265 | −$44,265 | Unclassifiable |
| PAC1088 | KMEM → KSEA | $0 | $76,625 | −$76,625 | Unclassifiable |
| PAC3047 | BIKF → KBOS | $81,097 | $110,425 | −$29,328 | Positive-revenue comparison, unclassifiable |

The five zero-revenue observations total $478,173 in expenses. Expense and payload alone supply no incremental entitlement evidence. Match each report against the exact operation ID, UTC release and flight date, aircraft registration, payload and flown sector before attributing any retained evidence. The local workspace supplied no historical source snapshot.

Run the existing `tools/otto_history_evidence.py` once for each flight/sector using the authorized database and bounded UTC dates. For example:

```sh
python tools/otto_history_evidence.py sanitized.sqlite PAC3002 KJFK LIMC \
  --from YYYY-MM-DD --until YYYY-MM-DD
```

Verify the original manifest and planned versus actual movements, terms in effect, duplicate and voided recognition, partner delivery evidence, and recorded company flight revenue and expense. Compare PAC3047 using the same assumptions. If entitlement was omitted, prepare one owner-reviewed proposal with the operation and AWB IDs, agreement reference, eligible interval, gross and already recorded cents, supported increment, company book entries, and independently verified reversal entry. Use a separately authorized additive adjustment and additive offset keyed to the approved proposal, retaining both original records and evidence. The current evidence supports no adjustment amount or executable batch.

## Estimates and recorded revenue

Human dispatch and Otto use the same per-AWB evidence and interval calculation. Direct delivery and a recorded road completion can reach the end of the frozen lane. Unloaded multi-sector and consolidation legs recognize forward progress within that lane. Partial quantities only cover their supported interval. A technical stop that leaves the freight aboard defers AWB recognition, including a stop at the commercial destination. At unloading, settlement checks the completed, contiguous Otto custody chain by itinerary, airframe and AWB. Previously recognized intervals are excluded. Empty positioning has zero freight revenue. A pending human PIREP shows provisional financials and deferred recognition until review. Accepted human pay and Otto's company accounting retain their approved treatment.

Otto estimates and Dispatch Priorities label incomplete commercial estimates and show contribution from known revenue. Otto Flight History and Staff Finance distinguish known or recorded postings from deferred and unresolved AWB coverage. Older settlements can have unavailable coverage. Audit findings expose overlapping or unsupported recognition separately from posted facts. Incomplete coverage creates no receivable or retroactive tariff.

The historical audit uses both shipment ID and AWB, including retained native provisional associations, and checks both release quantities and matching arrival evidence. Exact documented offloads can explain quantity differences. Unexplained differences, conflicting identities, duplicate intervals and recognition unsupported by movement or settlement records remain separate findings. No archive is rewritten during diagnosis.

## Proposed private PAC Roadmap update

- DC-03B draft contains shared per-AWB recognition and manifest checks, exact transfer repacking, Bridge v1 legacy aggregate handling, append-only commercial review approvals, model-specific census checks, and evidence-based deferral at technical stops.
- Keep the 50,000-AWB staging performance measurement and all production data gates open. Keep PAC1471, both Florida Air Express & Air Cargo AWBs, and all six historical Otto comparisons open until matched against retained source records.
- Record staging and exact-head hosted test evidence. Keep production release gated on the authorized snapshot census and owner sign-off.
- Projects access for the private PAC Roadmap returned a permission error. This update is proposed.
