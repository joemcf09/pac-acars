# UX-04 · Otto flight details and dispatch acceptance

[Draft follow-up #267](https://github.com/joemcf09/pac-acars/pull/267) builds on the merged [UX-04 release #265](https://github.com/joemcf09/pac-acars/pull/265). Owner staging acceptance is pending.

## Flight details

Active Operations, Flight History and rotation sectors use the same modal. The persistent header shows the flight identity, status, aircraft, classification, route distance and modeled block time. Each clock separates UTC from airport-local time. A local date suffix compares the airport date to the UTC date on the line above. The progress bar and elapsed and remaining times come from the retained model.

- Overview groups flight, cargo, fuel and utilization measures, includes the dispatching Staff link under existing permissions, and shows the estimated direct contribution when available to the viewer.
- Load & Fuel groups payload and fuel in separate sections. The fuel graphic uses the same planned block fuel and modeled consumption values as the numeric fields. The arrival fuel saved by Otto is labeled modeled. The release record supplies eligible retained fuel under Fuel onboard and has no independent station fuel-supply estimate.
- Routing displays the current flight record’s saved route. Copy Route uses that saved string, including original spaces and line breaks. The PAC5885 KCVG–RJAA capture uses a synthetic long route in an isolated record. A separate released VHHH–PANC fixture checks route copying, position-like waypoints and the original range advisory.
- Finance distinguishes estimates and retained settlement. Empty positioning shows zero freight revenue and applicable operating expenses, with cargo break-even values marked not applicable in the estimate. Commercial entitlement and settlement warnings still appear when applicable. The existing allocation disclosure includes the treatment of separately posted lease rent.
- History shows stages supported by the stored status and timestamps, alongside sorted audit events, reasons and available references. The modal retains operational actions, focus restoration and a single vertical content scroller.

## Dispatch workstation

Aircraft, timing and planning controls appear above the full-width release summary. Fuel and financial details remain expandable. The cargo workspace uses the width available beside Staff navigation. On narrow screens the cargo table can be scrolled horizontally within its own region. The page supplies vertical scrolling.

The cargo table combines destination and onward routing and preserves pieces, weight, handling, consolidation eligibility and deadlines. Structured codes appear as badges. Stored free-text instructions and temperature restrictions remain visible in the cargo table, manifest and applicable ULD details. Page counts describe the filtered cargo results. The release summary reports route-compatible station inventory separately.

At 1440 × 1000 with Staff navigation expanded, five ordinary rows occupied **467.2 px before** and **317.7 px after** in the isolated browser fixture. The fixture also contains a hatching-egg AWB carrying HEG and PER codes, a temperature range, handling, stacking and offload instructions, and a long reference. [Before measurements](screenshots/otto-acceptance/before/measurements.json) · [After measurements](screenshots/otto-acceptance/after/measurements.json)

## Before and after

The screenshots use equivalent fixtures on base `4c60b99` and the follow-up. They contain synthetic flight and shipment data.

| View | Before | After |
| --- | --- | --- |
| Modal Overview | [Before](screenshots/otto-acceptance/before/modal-overview.jpg) | [After](screenshots/otto-acceptance/after/modal-overview.jpg) |
| Modal Load & Fuel | [Before](screenshots/otto-acceptance/before/modal-load-and-fuel.jpg) | [After](screenshots/otto-acceptance/after/modal-load-and-fuel.jpg) |
| Modal Routing | [Before](screenshots/otto-acceptance/before/modal-routing.jpg) | [After](screenshots/otto-acceptance/after/modal-routing.jpg) |
| Modal Finance | [Before](screenshots/otto-acceptance/before/modal-finance.jpg) | [After](screenshots/otto-acceptance/after/modal-finance.jpg) |
| Modal History | [Before](screenshots/otto-acceptance/before/modal-history.jpg) | [After](screenshots/otto-acceptance/after/modal-history.jpg) |
| Flight configuration | [Before](screenshots/otto-acceptance/before/dispatch-configuration.jpg) | [After](screenshots/otto-acceptance/after/dispatch-configuration.jpg) |
| Cargo Selection | [Before](screenshots/otto-acceptance/before/dispatch-cargo.jpg) | [After](screenshots/otto-acceptance/after/dispatch-cargo.jpg) |
| Hatching-egg handling | [Before](screenshots/otto-acceptance/before/dispatch-handling.jpg) | [After](screenshots/otto-acceptance/after/dispatch-handling.jpg) |
| Load & Limits | [Before](screenshots/otto-acceptance/before/dispatch-load-and-limits.jpg) | [After](screenshots/otto-acceptance/after/dispatch-load-and-limits.jpg) |
| Cargo Manifest | [Before](screenshots/otto-acceptance/before/dispatch-manifest.jpg) | [After](screenshots/otto-acceptance/after/dispatch-manifest.jpg) |
| Release review | [Before](screenshots/otto-acceptance/before/dispatch-review.jpg) | [After](screenshots/otto-acceptance/after/dispatch-review.jpg) |

## Regression and integration coverage

- Chromium checks desktop, ultrawide, laptop, tablet and mobile layouts in both themes. It verifies route wrapping, date rollover, verbatim copying, keyboard focus, stable modal placement, persistent progress and no additional flight record requests on tab switches.
- The Otto suites cover scheduled and positioning releases, recorded settlement, recovery, pending settlement, distinct routes for two sectors, missing route information, cargo allocation, limits, packing, eligibility, reservations and Staff permissions.
- The presentation changes combine cleanly with [DC-05 #266](https://github.com/joemcf09/pac-acars/pull/266) at `6a4986f`. Its discretionary cargo backend and browser tests passed on an isolated combined checkout.
- The PAC Roadmap is unavailable to the connected GitHub integration. The PR and this checklist record the follow-up status.

## Owner staging checklist

- Open active, awaiting-departure, enroute, pending-settlement, completed and recovery examples. Switch across tabs, scroll the content, and close with Escape. Confirm the list or rotation retains focus and its position.
- Check the saved PAC5885 KCVG–RJAA route or an equivalent long filed route. Confirm the route wraps between waypoints and Copy Route pastes the complete stored value. Check a regional route, a flight without a saved route and two distinct technical or rotation sectors.
- Compare UTC and airport-local times across a date change. Confirm modeled progress remains visible and the Load & Fuel amounts distinguish planned fuel, modeled fuel and the recorded model settlement.
- As authorized and restricted Staff, compare visibility of Finance, Preferred Routing, expedite and recovery. Compare the three primary financial measures to the release or settlement. Review the empty-positioning explanation and check a commercial flight with unresolved entitlement.
- With Staff navigation both expanded and collapsed, open a scheduled departure before and after selecting an aircraft. Check the summary and full cargo table in light and dark. Select an AWB, page and filter the table, switch loading tabs, and confirm the same AWB is selected afterward.
- Confirm the hatching-egg handling details remain readable in the inventory and manifest. Check manual and automatic allocation, load and volume constraints, neutral route exclusions, and the existing review and confirm steps.
- In isolated staging, verify an empty positioning release, a rotation with different sector routings and, where DC-05 is available, discretionary authorization and recovery. Compare the exact-head GitHub Actions results before recording owner acceptance.
