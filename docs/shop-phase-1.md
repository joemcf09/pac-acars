# PAC Shop Phase 1 • traceability update

Applies to PAC-SHOP-SRS-001 v1.0 and the Phase 0 matrix at upstream 65afd797.
This is an offline development checkpoint. Release acceptance remains in Phase 4.

| Requirements | Phase 1 status and evidence |
|---|---|
| CAT-01–05, CAT-07 | Schema 1 runs in prepare_database under its existing transaction, including staged restore. One-time seed of 38 products and two services. shop_product reserves IDs and kinds, shop_revision is append-only. shop_catalogue.resolve selects published definitions. test_shop_catalogue exercises interrupted migration, restart, order, retirement, tombstones and the UTC boundary. |
| CAT-06, CAT-08, PIL-01–05 | Existing grouped API, stock, preferences, closure behavior, generated art and campaign separation retained. New revision and availability metadata. test_shop, test_shop_catalogue and targeted Chromium checkout. |
| ECO-01–06, ECO-08–11 | One writer transaction covers terms, balance, purchase, stock and first-frame selection. shop_purchase stores immutable revision, actual charge, wallet ID and benefit interval. Renewal begins at the previous expiry or now, whichever is later. Gear pay resolves the current interval and retains the 10% cap. Opening holdings have unknown original price and no synthetic wallet debit. |
| ECO-07, ECO-12–14 | Existing canonical pass IDs retain fixed handlers and quantity accounting. Dashboard and booking use the same fleet resolver. New ferry tokens include shop subject, with price revision after initial terms. Naming uses a writer lock and revision check. Alias creation and staff controls await Phase 2. |
| CAT-09–10, ADM-10, NFR-04–07 | Internal publication supports bounded edits to existing products. No catalogue management HTTP endpoints yet. Full-admin authorization, complete editor validation, audit and two-install acceptance remain future gates. No new dependencies. |

The current shop sends revision and request_key per confirmed order. Reuse both on transport retry. A replay returns fresh inventory without a second debit. Changed terms return 409. Legacy item-only requests remain valid for original seed revision 1 and cannot distinguish deliberate repeat purchases from duplicate delivery. Clients should upgrade to keyed requests. Existing ferry receipts retain their separate replay path.

shop_subject assigns each enrolment a shop-only identifier. Removal archives stock under that identifier, records display preferences and named tails, and releases the callsign. Existing account removal policy for wallet rows still applies. Review shop_unresolved for unknown items, orphan callsigns, ownership predating enrolment and ambiguous naming. Original references remain recoverable. An earlier identity with no surviving evidence of reuse cannot be reconstructed.

Before upgrade, preserve a matched database and configuration backup and rehearse on a copy. After versioned purchases, avoid reverting to legacy writers. Pause affected operations and reconcile or forward-fix with the current database. No live migration or release authorization is implied.
