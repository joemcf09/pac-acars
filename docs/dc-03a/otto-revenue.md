# Otto revenue recognition investigation

The six observations were supplied as historical UI figures. No matching source snapshot, operation IDs, dispatch dates or frozen AWB terms were available. All six therefore remain historically unclassified. The observed losses are arithmetic on the supplied figures.

| Flight | Sector | Payload | Reported revenue | Reported expense | Reported contribution |
| --- | --- | ---: | ---: | ---: | ---: |
| PAC3002 | KJFK → LIMC | 55,220 lb | $0 | $111,553 | −$111,553 |
| PAC1469 | KCVG → PANC | 15,430 lb | $0 | $155,829 | −$155,829 |
| PAC3047 | BIKF → KBOS | 94,900 lb | $81,097 | $110,425 | −$29,328 |
| PAC5001 | LIMC → OMDW | 52,620 lb | $0 | $89,901 | −$89,901 |
| PAC1035 | KLAX → KCVG | 49,465 lb | $0 | $44,265 | −$44,265 |
| PAC1088 | KMEM → KSEA | 72,400 lb | $0 | $76,625 | −$76,625 |

Reported totals are 340,035 lb of sector throughput, $81,097 revenue, $588,598 expenses and −$507,501 contribution. The five zero-revenue sectors account for $478,173 of the expenses. Unrecognized entitlement and the potential adjustment cannot be estimated from these amounts.

## Current settlement

The authorized release freezes a specific aircraft, departure and manifest. The departure and arrival worker uses that booking and its reserved AWBs. Arrival writes custody and onward or final movement before shared `cargo_revenue.settle_completion` computes actual eligibility and new sector coverage. Both human PIREPs and Otto settle against the frozen commercial terms and the recorded movement. The Otto arrival transaction persists revenue, operating cost, the settlement breakdown, operational state and audit data together. The commercial operation key is `OTTO:<flight-id>`. Fuel and crew costs remain in operating expenses. Operation and prior-coverage checks prevent recognition twice. The automatic process never credits a human pilot wallet for an Otto flight.

Zero can reflect previously recognized sector coverage, no incremental progress, prepaid recovery, reported external settlement, a zero-charge contract sector or genuine empty positioning. Missing terms, missing qualifying movements and unresolved partner disposition are separately distinguishable from a supported zero when retained evidence exists. A commercial load alone does not establish entitlement. The existing current-behavior tests cover first pickup, onward movement, covered sectors, frozen terms, internal Interline treatment, human parity, expedited processing and retry rollback. The new ledger reads persisted revenue and expenses, shows missing amounts explicitly and exports the recorded results. No current accounting defect requiring a settlement change was reproduced in those fixtures.

## Historical follow-up

Use the read-only evidence tool with a sanitized database and a bounded UTC commitment date range. Run it separately for each flight and route. Match the weight, date, tail and flight ID before attributing an operation. The report contains recorded custody, frozen rates and chargeable weights where retained, prior coverage, commercial disposition and operation state.

```text
python tools/otto_history_evidence.py sanitized.sqlite PAC3002 KJFK LIMC --from YYYY-MM-DD --until YYYY-MM-DD
```

If evidence establishes an omitted amount, produce an owner-reviewed per-AWB reconciliation of the valid shipment terms, movement, prior coverage, expense record and existing settlement. Scope the affected flights and UTC dates, quantify only supported incremental amounts, and reconcile each proposal to company books and any applicable wallet effect. Use a separately authorized, idempotent, reversible ledger adjustment with an operation ID and explicit reversal if needed. No historical adjustment is authorized or applied by DC-03A.
