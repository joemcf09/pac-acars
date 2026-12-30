# DC-06 · Cargo demand and departure planning

**Activation recommendation: NO-GO for production.** Keep Departure-backed cargo generation disabled until owner-approved staging and the full network verification are complete. Start staging at 45% if the owner authorizes activation.

## Architecture and root cause

The starting revision is upstream `35b7c43`. DC-05 [#266](https://github.com/joemcf09/pac-acars/pull/266) and ULD-01B [#264](https://github.com/joemcf09/pac-acars/pull/264) were open drafts. DC-05's reports recommend against production activation. DC-06 uses the stock, routing, packing and settlement services from main and has no dependency on those drafts.

The worker converts endpoint market weight, route commodity, participation, trade and seasonal evidence into a baseline and an established-service estimate. Established frequency uses the stronger of published departures and recent completions, with the existing confidence, history and inactivity adjustments. An active Basic route could show daily availability with zero established-service uplift. Queue pressure then worked on that low estimate, and warehouse pressure and per-visit attempt limits reduced actual intake further. Warehouse totals count many commercial destinations, so even a large shed could have little eligible freight on one lane.

- **Organic.** Background tenders retain the configured baseline, route profile and established-service evidence. A route with daily on-demand access now gets up to one equivalent baseline increment, reduced pound-for-pound by established uplift. This is a floor within the organic calculation. It grants no dated-departure count or aircraft capacity. Dated and completed service still strengthen demand through the existing established-service calculation, and strong established service absorbs the access allowance.
- **Strategic exports.** The airport targets, regional allocations, preferred gateways, redistribution and ordinary-intake credit remain in use. The worker credits same-day departure-backed intake against the strategic shortfall even when the previous schedule-independent credit mode is off.
- **Departure-backed.** Preliminary planning checks route-compatible warehouse inventory and whole-AWB fit with the selected aircraft and fuel estimate. The difference between the configured net target and the packed warehouse freight bounds prospective tenders. A market's existing participation and trade evidence, warehouse admission headroom, rolling 24-hour station and market intake, and a bounded number of ordinary tender draws further limit capture. Generated tenders pass the normal commodity, aircraft, paperwork, ULD, custody and tariff code.

For the owner-reported KCVG–KSFO case, if the entire 838 lb/day is the thin baseline after the reported adjustments and daily availability exists, the access floor raises the equivalent organic estimate to approximately 1,676 lb/day with those inputs held constant. This is a calculation using the reported baseline. The isolated catalogue preview has its own configuration and measured 624 lb/day after pressure in the browser fixture. Its B757F estimate was 75,512 lb net achievable lift and 33,980 lb target. An initially empty warehouse produced six real AWBs with 33,137 lb net freight and 3,810 lb of ULD tare. The preliminary loadsheet and SimBrief handoff used 36,947 lb gross.

The Staff advanced settings keep their saved values and their roles in the organic worker. The established tender multiplier scales the established component, and the baseline still sets the thin-market estimate. Timetable confidence, completion weighting and decay still determine service evidence. Connecting adjustments, queue and shed tapers and visit ceilings remain the worker's routing, pressure and work safeguards. The departure calculation uses physical admission and the actual packed shortage, without multiplying in those service and queue settings or interpreting them as departure targets. There are no deprecated stored controls or new route settings.

## Flight planning and safeguards

Human and Otto planning use existing freight before new tender capture. An explicit AWB list or empty positioning choice bypasses capture. The human path runs before OFP generation. Otto captures from a selected aircraft in the loadsheet or initial authorized rotation workflow. It can also capture when an authorized later commercial sector becomes due. Timetable, warehouse and dispatch-priority browsing remain read-only.

For a technical span, the first load uses the commercial unloading airport and the limiting payload of its remaining sectors. Technical continuations keep aboard cargo. New onward tenders require a compatible onward service and published departure after unloading. Existing native freight may use an eligible nearby mainland road feeder when it progresses toward the final airport, fits its promise, and an earlier dated direct alternative does not have schedule precedence. The feeder uses the current airport-distance and commercial settlement rules. The estimate allows 12 hours for the road leg. DC-05's discretionary cargo release, diversion and recovery policies are outside this change.

A dated opportunity is keyed by origin, commercial unload and published departure instant. Basic and legacy planning use one shared market key per UTC day. Neither key uses the aircraft selection, browser session, pilot, request key or manifest seed. Distinct dated departures share a rolling market ceiling. Browsing, repeating a plan, changing an aircraft, or cancelling and recreating a booking cannot create another batch for the same key. A short SQLite write transaction rechecks feature state, configuration, fleet and schedule eligibility, shared intake and shed limits before inserting the AWBs, intake events and opportunity record. Packing takes place before that writer transaction. Final booking still owns reservation and custody checks. Previously generated AWBs stay in the warehouse under the usual lifecycle.

Net freight, chargeable weight and gross payload remain separate. The preliminary and frozen releases include the equipment weight SimBrief needs. Tariffs, compensation calculations and financial settlement rules use the existing commercial terms. Intake records carry no flight revenue.

## Owner staging and rollback

1. Deploy the reviewed revision to staging through the existing release process with the feature off. Verify startup health, existing commitments, the disabled Staff feature and an unmodified preliminary OFP workflow.
2. Use **Cargo Demand Management → General demand** to keep the target at **45%**. Use **Staff → Feature Management** to enable **Departure-backed cargo generation** for the isolated trial. Unified Persistent Cargo must already be enabled. Give the change an audit reason.
3. Compare an on-demand basic lane with a dated departure and a through rotation. Review load sheets and SimBrief's gross payload, wait and expiry rates, unique final deliveries, complete rotation contribution, and pilot and Otto planning latency. The Demand Explorer previews saved and draft settings without admitting AWBs.
4. To stop capture, disable **Departure-backed cargo generation** in Feature Management. The change takes effect for new planning requests without restarting the server. The additive opportunity ledger, existing warehouse AWBs and booked manifests can remain in place. If reverting application code, use the regular release rollback while keeping the shared database. Do not delete the ledger or withdraw live freight as part of rollback.

## Evidence

- [Replay and verification report](replay.md)
- [Machine-readable measurements](measurements.json)
- [Pilot preliminary loadsheet](screenshots/pilot-loadsheet.png)
- [Staff target control](screenshots/staff-target.png)
- [Staff Demand Explorer](screenshots/staff-explorer.png)
