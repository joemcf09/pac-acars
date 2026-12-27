# Interline freight and PAC internal settlement

Interline Bridge exchanges shipment custody, status and delivery information. PAC accounts for its own simulated transportation in the existing company flight ledger. Partner systems receive movement information and never receive PAC tariffs, entitlement amounts, profit, or expense information.

## Accept and carry partner freight

Use the existing Bridge intake. A local AWB becomes selectable only after PAC has claimed the Bridge shipment and recorded custody. The PAC AWB, original Bridge reference, promised deadline when supplied, quantities and handling details stay with the shipment. Large handling pieces may be split for packing while their original count remains in the intake record.

Pilots may select eligible AWBs as Cargo Transfer on their release. In Staff Otto, use **Cargo source** to see all cargo, native PAC cargo or Interline cargo. The source filter works with both route-compatible and all-available cargo and retains selections outside the view. Existing reservations, security, payload and volume checks apply. At a technical stop, cargo that stays aboard remains reserved for the next sector. Use **Plan intermediate cargo unloading** to leave freight at a stop for another operation.

The Interline Freight page shows warehouse, reserved, in-transit, intermediate, pending handoff and delivered freight. A synchronization exception remains visible for retry. Flight history identifies Otto as **PAC OTTO** where the Bridge accepts an operator value.

## Hand off freight

A native PAC AWB unloaded at a published gateway can be handed to PRA or another member serving its final destination. A settled Otto arrival or an accepted human PIREP supplies the movement evidence. The existing Bridge sync publishes the same reference on every retry. When a partner accepts it, the local shipment moves out of PAC custody. Partner delivery updates the original local AWB. Legacy PIREP handoff references and historical records remain supported.

The legacy Bridge contract cannot transfer an existing inbound claim to another airline or mark just one portion of that claim fulfilled. PAC therefore acknowledges inbound delivery only at its recorded final destination, including existing PAC road-delivery rules. A transfer requiring a third carrier on the same inbound Bridge identity needs an independently authorized custody workflow. PAC keeps the AWB in custody and does not publish a second Bridge shipment, release the original claim for another carrier at the wrong station, or declare an intermediate stop delivered.

## Set the PAC tariff

An administrator opens **Staff → Administration → Site & Rules → Interline Bridge** and saves **Interline Commercial Settings**. The default uses the standard PAC tariff at 100%. Adjusted tariff applies the chosen percentage, including 0%. Reciprocal transportation records no freight revenue and still incurs operating expenses.

PAC freezes the entitlement when it records the Bridge claim into accepted custody. The calculation uses chargeable weight and distance from the PAC entry gateway to the destination assigned to PAC. It does not use the partner's earlier carriage. An external prepaid label does not settle an internal PAC charge. Changes to the policy apply to new intake.

The panel summarizes initialization of existing warehouse inventory. Only confirmed, uncommitted AWBs at their entry station with no prior carriage, settlement or review are initialized automatically. Staff can review an ambiguous AWB under **Cargo inventory → Commercial accounting**. Preserve frozen terms and documented recognition. The existing Finance views include the settled operating flight and show Internal Interline revenue alongside the AWB settlement where available.

## Owner staging checks

Use an isolated Bridge fixture or the authorized staging Bridge with dedicated test members. Disable or remove any copied live Bridge configuration before starting the application. Confirm standard, adjusted, zero-percent and reciprocal terms on new intake. Change the policy and verify the old AWBs retain their amounts. Compare PAC-estimated and SimBrief Otto releases and a human PIREP. Check expenses, pilot compensation on the PIREP, and custody through technical stops, delivery and partner handoff. Stop and restart the test Bridge during synchronization and confirm the original references, movements and financial effects remain unique. Review the initialization counts and any ambiguous warehouse inventory before enabling a real connection.
