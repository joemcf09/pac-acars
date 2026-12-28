# OTTO-LOAD-01 · Integrated Otto Cargo Loadsheet

Staff can open **Flight Operations → Otto Cargo Flights → Dispatch Flight** and use **Cargo Selection**, **Load & Limits** and **Cargo Manifest**. The deck diagram shows the aircraft’s modeled positions. Select any position to see its ULD type and weight limit. Occupied positions also show the assigned ULD, AWB, pieces, gross weight, handling codes and final destination. The volume at a position is estimated from the AWB volume and its share of the AWB’s weight. Removing an AWB removes the entire shipment and packs the remaining selection again.

## Packing and release

- The read-only loadsheet uses the same aircraft profile, planned fuel, cargo eligibility and shared PAC packing function as the exact release review. Manual previews are debounced and limited to the existing 100-AWB selection cap. The server validates the active aircraft and availability of the selected freight on each request.
- Automatic allocation checks selected freight with the same PAC manifest and cube rules. The form carries the allocator’s order into release review. Previously it restored warehouse display order, which could change the outcome of first-fit packing. SimBrief OFPs bind to the selected AWBs. Staff allocate before importing an OFP and regenerate it after selection changes.
- When the new selection or OFP fails packing, the current error and any affected AWBs appear above the previous loadsheet. The previous result is labeled stale. An OFP with a smaller filed payload is distinguished from an OFP whose fuel leaves less structural payload room.
- PAC models position weight, ULD assignment, whole-AWB fit and cargo cube. Individual piece dimensions and required door clearance are not modeled. Structural and balance advisories use the human loadsheet data, including the provisional designation when applicable.
- Release review and flight details show the exact assignments. Newly released flights retain the associated weights, position limits, AWB volume and balance figures in the existing dispatch detail. Older flight records use their saved assignments and recorded limits where available. No schema migration is required.

## Synthetic acceptance case

The fixture uses the normal VHHH–PANC release path with a synthetic Boeing 747-400F dry operating weight and twenty AWBs. The selected cargo uses **199,835 lb** of a **236,400 lb** allowance. **36,565 lb** remains by weight, while the cargo occupies **99%** of modeled usable volume. An additional AWB that fits by weight exceeds usable cube, and the interface identifies it while retaining the earlier valid preview.

The backend checks manual and automatic packing through the real endpoints, human and Otto assignment parity, read-only behavior, smaller and structurally overweight SimBrief OFPs, frozen flight data after settlement and the legacy fallback. Aircraft coverage includes B744F, B748F, B738F and B763F, including empty manifests, modeled position limits and an indivisible oversized unit. Chromium exercises desktop and mobile views, automatic allocation order, the position inspector, whole-AWB deselection, the stale preview, the OFP rejection and the review manifest.

```sh
python tools/run_tests.py --no-ui
python tools/run_tests.py --ui-only otto
```

[Desktop Chromium screenshot](loadsheet-desktop.png) · [Mobile Chromium screenshot](loadsheet-mobile.png)

## Owner staging

1. In an isolated PAC staging instance, enable the existing Otto policy and open **Flight Operations → Otto Cargo Flights → Dispatch Flight**. Use the synthetic B744F regression freight and the VHHH–PANC service.
2. Select the aircraft and use **Allocate automatically**. Verify the 199,835 lb load, 36,565 lb unused weight allowance and 99% cube. Inspect a position and deselect its AWB. Check that the manifest reflects the new selection.
3. Add the excess-cube AWB or import the smaller synthetic OFP. Check that the rejected load identifies the affected freight and retains a clearly marked stale preview. Review the feasible load and compare its position assignments with the staged flight detail.
4. For an unscheduled positioning itinerary with a technical stop, verify the empty or commercial loadsheet per sector. Check the second active sector after the first settles. The detail shows its current loadsheet alongside the full itinerary.

## PAC Roadmap entry

**OTTO-LOAD-01 · Integrated Otto Cargo Loadsheet** · Draft PR. Staff dispatch can use shared PAC cargo packing, aircraft deck diagrams, position inspection and release history snapshots. Synthetic 747-400F acceptance reproduces the available-weight versus usable-volume difference. Owner staging can use the existing Otto policy and the synthetic regression data. The private PAC Roadmap was unavailable with the connected GitHub credentials.
