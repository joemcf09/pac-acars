# PAC Shop Phase 2 • traceability update

Phase 2 extends the accepted Phase 1 commit fe8a431 on feature/shop-managed-catalogue.

| Requirements | Phase 2 coverage |
|---|---|
| ADM-01–05, ADM-07, ADM-11–12 | Settings → Shop Management. Search and filter by category, lifecycle and sale availability. Sort by order, name or price. Edit category-specific fields, manage drafts and preview existing generated artwork. The read-only shop preview uses the published version. An edit conflict preserves form input. |
| ADM-06, CAT-07, ECO-05 | Retired merchandise remains usable and displayable by its owners. Deletion requires an unreferenced, never-published draft. The deleted identity remains reserved. Published rows and history continue to reference immutable revisions. |
| ADM-08–10, NFR-04 | Full-admin session and signed mutation token. Service configurations retain fixed identities and settle through existing quote and naming handlers. Audit captures actor, UTC time and before/after revisions in the catalogue transaction. |
| CAT-09, ECO-01–03, ECO-07–13 | Typed and bounded fields. Purchases continue to check the published revision under the writer lock. Additional products can reuse the existing effects. Consumable variants share the original effect cap while each SKU also has its own limit. Retired stock can still be redeemed through the existing safeguards. |
| ART-06–12, PIL-01–06 | Existing SVG, icon and CSS renderers serve the shop and staff preview. Frame style is independent of product ID. Custom artwork storage, delivery and canvas changes are Phase 3 work. |

Staff can edit a draft while the published revision keeps selling. Publish replaces the live terms. Disabling or retiring from a draft discards unpublished edits after confirmation. The editor shows the latest 50 changes per product. The audit API includes before/after terms and position.

Targeted tests cover direct authorization, lifecycle, field validation, operation-specific aliases, ownership and audit. The isolated browser demonstration creates and publishes a desk model and patch, edits a price, buys and retires the model, and deletes an unused draft. Demonstration rows are created only in temporary installations.
