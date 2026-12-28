# DC-04G station inventory

The CEO and Site Administrator can open **Staff → Cargo & Commercial → Cargo Demand Management → Airport Overrides**, select an airport, choose **Edit selected airport**, then expand **Station Inventory Management**. These actions require Unified Persistent Cargo. The panel shows physical stock, reserved freight counted for admission, physical capacity, the native admission ceiling, clearing eligibility and the saved strategic export target.

## Stock a station

Choose **Stock Station** and select a target. The default is 50% physical warehouse occupancy. You can also enter a gross-pound total or fill to the current native admission ceiling. Each option sets the desired **total** inventory. Preview the proposed intake and its distribution by commercial final destination. Enter an administrative reason and confirm the reviewed action.

Stocking uses saved airport overrides. A saved strategic source uses its regional shares, gateway preferences and unused-allocation rule. When redistribution is enabled, a region with no eligible market can release its share to reachable regions with positive allocations. With redistribution disabled, that share remains unused. At other stations, the directional native market model selects destinations. Whole-AWB fit, trade eligibility, aircraft feasibility, queue pressure and warehouse admission can leave the station below target. Review the result and request another preview if further stocking makes sense.

## Clear a station

Choose **Clear Station Inventory**. The default scope covers eligible locally originating native AWBs. Select **Include eligible native transfer cargo** only when you intend to include supported transfers. The preview shows selected local and transfer weights, remaining occupancy and protected inventory by reason. Enter a reason and confirm. Each batch supports up to 250 AWBs. Request a fresh preview for another batch. Use the **Stock Station** button after clearing to open a separate preview if you intend to restock.

Reserved, claimed, partner, contract, recovery, campaign and unresolved custody remain protected. Transfer withdrawals require a verified accepted arrival and settled prior movement. Existing revenue coverage and unsupported financial records also protect a shipment. A withdrawal preserves the AWB and movement history and appears as an administrative withdrawal in Cargo Financial Performance.

## Save a Strategic Export distribution

Fill the desired shares and leave unused regions at the displayed zero. A configured distribution includes all seven regions, supports two decimal places and must total exactly 100%. Templates and **Reset source to inherited** update the draft; the existing save workflow applies changes. The warehouse actions continue to use saved values while you edit the draft.

## Confirmation and operating limits

Preview receipts are bound to the station, administrator and reviewed state. They expire after five minutes. A changed inventory, route selection or saved setting requires a new preview. Retrying a successful confirmation within that window returns the recorded result. If another operation holds the writer, retry the same confirmation or refresh the preview. The audit records the actor, reason, reviewed target or scope, beginning and ending inventories, and the actual operation.

Manual intake uses the existing tender and commercial pricing paths and is recorded separately from recurring organic intake. Inventory operations preserve the background stocking clock and recognize revenue only through normal settlement. Generation allows up to 256 attempts and 2.5 seconds of tender work per confirmation. The station inspection limit is 2,500 on-hand records. Repeat a preview after a bounded partial result. These controls require no warehouse data migration or new worker.

## Isolated verification

- A VHHH warehouse at 32,000 lb of 200,000 lb capacity reached 99,329 lb against its 100,000 lb target and 169,437 lb against its 170,000 lb ceiling in an isolated run. Whole-AWB weights vary. The test uses feasible published PAC routes, validates commercial provenance and tariff terms, and verifies that changing saved shares controls subsequent intake.
- Clearing tests exercise reserved and claimed AWBs, partner custody, contract, recovery and protected campaigns, and transfer cases with and without financial coverage. They verify durable withdrawal history, reporting, and separation from commercial expiry.
- Manually stocked KCVG–KCLT AWBs complete one normal human ACARS booking and flight and one Otto release and flight. Each settles once at its final destination with its original AWB identity, weight and pieces.
- Chromium covers the exact 70/20/0/10/0/0/0 allocation, decimal input and slider synchronization, inactive configurations, templates and reset. The browser job publishes desktop, mobile and stocking-preview captures in the **PAC-strategic-export-staff-workflow** artifact.
