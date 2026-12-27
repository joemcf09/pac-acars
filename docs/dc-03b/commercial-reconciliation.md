# Interline and historical Otto reconciliation

## Interline

| Reported AWB | Station | Reported shipment | Reported estimate | Evidence disposition |
| --- | --- | --- | ---: | --- |
| 901-1009683 | KDFW | Florida Air Express & Air Cargo, tropical fruit, 55,116 lb | $0 | Unclassified pending source evidence |
| 901-1009705 | KDFW | Florida Air Express & Air Cargo, pharmaceutical supplies, 22,046 lb | $0 | Unclassified pending source evidence |

In release and warehouse estimates an unresolved charge is now unknown. A zero under frozen reciprocal or adjusted terms, no forward progress, prior coverage, or a reviewed external settlement remains distinguishable. The shared DC-FIN-01 projection and settlement still use frozen terms, actual movements, previously recognized intervals, and the same operating-ledger path for human and Otto flights. Partner handoff and delivery acknowledgements retain their existing transactions. Otto revenue goes through company operations without a human wallet payment.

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

When some AWBs have unknown entitlement, Otto labels its estimates incomplete and shows the known revenue, unresolved count and weight, expenses, and contribution from known revenue. Financial sorts place incomplete estimates after complete estimates. Recovery remains available under the incomplete, all, and operational sort options. Existing settlement arithmetic and postings are preserved. Flight History marks commercial coverage where retained and reports older operations with unavailable coverage. It does not turn the difference into a receivable.

The historical audit uses both shipment ID and AWB, including retained native provisional associations, and checks both release quantities and matching arrival evidence. Exact documented offloads can explain quantity differences. Unexplained differences, conflicting identities, duplicate intervals and recognition unsupported by movement or settlement records remain separate findings. No archive is rewritten during diagnosis.

## Proposed private PAC Roadmap update

- DC-03B draft contains shared per-AWB manifest checks, exact transfer repacking, a read-only census and controlled metadata remediation, Staff visibility, and explicit unknown Interline estimates.
- Keep the 50,000-AWB staging performance measurement and all production data gates open. Keep PAC1471, both Florida Air Express & Air Cargo AWBs, and all six historical Otto comparisons open until matched against retained source records.
- Record staging and exact-head hosted test evidence. Keep production release gated on the authorized snapshot census and owner sign-off.
- Projects access for the private PAC Roadmap returned a permission error. This update is proposed.
