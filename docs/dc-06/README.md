# DC-06 · Research-based cargo demand and commercial optimization

**Draft. Keep Departure-backed cargo generation disabled.** The [research replay report](research-verification.md) contains the completed matched network evidence and readiness recommendations. The [research and calibration assessment](research.md) documents the methodology, sources, model assumptions and missing-market treatment.

## Architecture and root cause

The starting revision is upstream `35b7c43`. DC-05 [#266](https://github.com/joemcf09/pac-acars/pull/266) and ULD-01B [#264](https://github.com/joemcf09/pac-acars/pull/264) were open drafts. DC-05's reports recommend against production activation. DC-06 uses the stock, routing, packing and settlement services from main and has no dependency on those drafts.

The worker converts endpoint market weight, route commodity, participation, trade and seasonal evidence into a baseline and an established-service estimate. Established frequency uses the stronger of published departures and recent completions, with the existing confidence, history and inactivity adjustments. An active Basic route could show daily availability with zero established-service uplift. Queue pressure then worked on that low estimate, and warehouse pressure and per-visit attempt limits reduced actual intake further. Warehouse totals count many commercial destinations, so even a large shed could have little eligible freight on one lane.

- **Organic.** With the feature enabled, an observed domestic FAF market replaces the airport proxy where the source reports a usable directional catchment row. Existing directional references cover missing and international markets. Basic and legacy access can support incidental stocking without credited completed lift. Dated and completed service strengthen capture. The pre-research checkpoint rejected an unconditional uplift to background stocking after it raised expiry.
- **Strategic exports.** The airport targets, regional allocations, preferred gateways, redistribution and ordinary-intake credit remain in use. The worker credits same-day departure-backed intake against the strategic shortfall even when the previous schedule-independent credit mode is off.
- **Departure-backed.** Preliminary planning checks route-compatible warehouse inventory and whole-AWB fit with the selected aircraft and fuel estimate. The difference between the configured net target and packed warehouse freight bounds prospective tenders. Relative market evidence, admission headroom, rolling station and final-market awards, and bounded compound arrival sampling further limit capture. Generated tenders pass the normal commodity, aircraft, paperwork, ULD, custody and tariff code.

In the owner-reported KCVG–KSFO case, the original projection was approximately 838 lb/day. The checked-in synthetic fixture reproduces daily availability with zero dated/completed service and little eligible freight. With the research model active, FAF's pooled Cincinnati–San Francisco observation is 482 lb/day for the catchment pair and approximately 120 lb/day allocated to the station pair. The Staff preview shows that reference separately from the planned departure's potential intake and physical freight.

The Staff advanced settings keep their saved values and their roles in the organic worker. The established tender multiplier scales the established component, and the baseline still sets the thin-market estimate. Timetable confidence, completion weighting and decay still determine service evidence. Connecting adjustments, queue and shed tapers and visit ceilings remain the worker's routing, pressure and work safeguards. The departure calculation uses physical admission and the actual packed shortage. The demand baseline and established-service coefficient remain legacy calibration inputs. The published/completed controls already act on one shared service signal and are candidates for consolidation after the owner has operating evidence. Commercial region, airport and strategic export proportions remain operational policy. The conditional feature adds no route-specific settings.

## Flight planning and safeguards

Human and Otto planning use existing freight before new tender capture. An explicit AWB list or empty positioning choice bypasses capture. The human path runs before OFP generation. Otto captures from a selected aircraft in the loadsheet or initial authorized rotation workflow. It can also capture when an authorized later commercial sector becomes due. Timetable, warehouse and dispatch-priority browsing remain read-only.

For a technical span, the first load uses the commercial unloading airport and the limiting payload of its remaining sectors. Technical continuations keep aboard cargo. New onward tenders require a compatible onward service and published departure after unloading. The planner considers up to four earliest distinct feasible end markets, uses their own directional budgets and credits prior awards to the commercial final destination. Existing native freight may use an eligible nearby mainland road feeder when it progresses toward the final airport, fits its promise, and an earlier dated direct alternative does not have schedule precedence. The feeder uses the current airport-distance and commercial settlement rules. The estimate allows 12 hours for the road leg. DC-05's discretionary cargo release, diversion and recovery policies are outside this change.

A dated opportunity is keyed by origin, commercial unload and published departure instant. Basic and legacy planning use one shared market key per UTC day. Neither key uses the aircraft selection, browser session, pilot, request key or manifest seed. Distinct dated departures share a rolling market ceiling. Browsing, repeating a plan, changing an aircraft, or cancelling and recreating a booking cannot create another batch for the same key. A short SQLite write transaction rechecks feature state, configuration, fleet and schedule eligibility, shared intake and shed limits before inserting the AWBs, intake events and opportunity record. Packing takes place before that writer transaction. Final booking still owns reservation and custody checks. Previously generated AWBs stay in the warehouse under the usual lifecycle.

Net freight, chargeable weight and gross payload remain separate. The preliminary and frozen releases include the equipment weight SimBrief needs. Tariffs, compensation calculations and financial settlement rules use the existing commercial terms. Intake records carry no flight revenue.

## Owner staging and rollback

The current staging recommendation covers the feature-off smoke test in step 1. Steps 2 and 3 describe a future isolated trial after the owner accepts the evidence and authorizes activation.

1. Deploy the reviewed revision to staging through the existing release process with the feature off. Verify startup health, existing commitments, the disabled Staff feature and an unmodified preliminary OFP workflow.
2. Use **Cargo Demand Management → General demand** to keep the target at **45%**. Use **Staff → Feature Management** to enable **Departure-backed cargo generation** for the isolated trial. Unified Persistent Cargo must already be enabled. Give the change an audit reason.
3. Compare an on-demand basic lane with a dated departure and a through rotation. Review load sheets and SimBrief's gross payload, wait and expiry rates, unique final deliveries, complete rotation contribution, and pilot and Otto planning latency. The Demand Explorer previews saved and draft settings without admitting AWBs.
4. To stop capture, disable **Departure-backed cargo generation** in Feature Management. The change takes effect for new planning requests without restarting the server. The feature also switches background capture back to the previous calculation. The additive opportunity and final-market ledgers, existing warehouse AWBs and booked manifests stay in place. If reverting application code, use the regular release rollback while keeping the shared database. Do not delete the ledger or withdraw live freight as part of rollback.

## Evidence

- [Research replay and verification report](research-verification.md)
- [Calibration evidence](calibration-evidence.json.gz)
- [Pre-revision departure-capture control and engineering verification](replay.md)
- [Pre-revision measurements](measurements.json)
- [Pilot preliminary loadsheet](screenshots/pilot-loadsheet.png)
- [Staff target control](screenshots/staff-target.png)
- [Staff Demand Explorer](screenshots/staff-explorer.png)
