# DC-06 · Departure-backed cargo generation

**Draft. Keep Departure-backed cargo generation disabled.** The final report covers the matched 90-day verification for the narrowed draft. The earlier studies retain the model comparisons and calibration sources. [Final validation](final-validation.md) · [Corrective ablation](corrective-ablation.md) · [Combined-candidate replay](research-verification.md) · [Calibration assessment](research.md)

## Architecture and root cause

The starting revision is upstream `35b7c43`. DC-05 [#266](https://github.com/joemcf09/pac-acars/pull/266) and ULD-01B [#264](https://github.com/joemcf09/pac-acars/pull/264) were open drafts. DC-05's reports recommend against production activation. DC-06 uses the stock, routing, packing and settlement services from main and has no dependency on those drafts.

The worker converts endpoint market weight, route commodity, participation, trade and seasonal evidence into a baseline and an established-service estimate. Established frequency uses the stronger of published departures and recent completions, with the existing confidence, history and inactivity adjustments. An active Basic route could show daily availability with zero established-service uplift. Queue pressure then worked on that low estimate, and warehouse pressure and per-visit attempt limits reduced actual intake further. Warehouse totals count many commercial destinations, so even a large shed could have little eligible freight on one lane.

- **Organic.** The feature uses upstream background stocking and its existing service, volume, warehouse and queue formulas.
- **Strategic exports.** Airport targets, regional allocations, preferred gateways, redistribution and the upstream ordinary-intake credit rules continue to apply.
- **Departure-backed.** Preliminary planning checks eligible warehouse inventory and whole-AWB fit with the selected aircraft and fuel estimate. The difference between the configured net target and packed warehouse freight bounds new tenders. The existing directional market index, admission headroom, rolling station and final-market awards, and bounded compound arrival sampling further limit capture. Tenders pass the normal commodity, aircraft, paperwork, ULD, custody and tariff code.

In the owner-reported KCVG–KSFO case, the original projection was approximately 838 lb/day. The checked-in synthetic fixture reproduces daily availability with zero dated or completed service evidence and little eligible freight. The offline FAF reference measures approximately 482 lb/day for the pooled Cincinnati–San Francisco catchments and assigns about 120 lb/day to the airport pair in the analytical model. The Staff preview reports eligible freight, modeled spot opportunity and persistent intake on a planned departure. It reads the same directional model as dispatch.

The Staff advanced settings keep their saved values and their roles in the organic worker. The established tender multiplier scales the established component, and the baseline still sets the thin-market estimate. Timetable confidence, completion weighting and decay still determine service evidence. Connecting adjustments, queue and shed tapers and visit ceilings remain the worker's routing, pressure and work safeguards. The departure calculation uses physical admission and the actual packed shortage. The demand baseline and established-service coefficient remain legacy calibration inputs. The published/completed controls already act on one shared service signal and are candidates for consolidation after the owner has operating evidence. Commercial region, airport and strategic export proportions remain operational policy. The conditional feature adds no route-specific settings.

## Flight planning and safeguards

Human and Otto planning use existing freight before new tender capture. An explicit AWB list or empty positioning choice bypasses capture. The human path runs before OFP generation. Otto captures from a selected aircraft in the loadsheet or initial authorized rotation workflow. It can also capture when an authorized later commercial sector becomes due. Timetable, warehouse and dispatch-priority browsing remain read-only.

For a technical span, the first load uses the commercial unloading airport and the limiting payload of its remaining sectors. Technical continuations keep aboard cargo. New onward tenders require a compatible onward service and published departure after unloading. The planner considers up to four earliest distinct feasible end markets, uses their directional budgets and credits prior awards to the commercial final destination. Warehouse freight uses the existing commercial routing and road commitments.

A dated opportunity is keyed by origin, commercial unload and published departure instant. Basic and legacy planning use one shared market key per UTC day. Neither key uses the aircraft selection, browser session, pilot, request key or manifest seed. Distinct dated departures share a rolling market ceiling. Browsing, repeating a plan, changing an aircraft, or cancelling and recreating a booking cannot create another batch for the same key. A short SQLite write transaction rechecks feature state, configuration, fleet and schedule eligibility, shared intake and shed limits before inserting the AWBs, intake events and opportunity record. Packing takes place before that writer transaction. Final booking still owns reservation and custody checks. Previously generated AWBs stay in the warehouse under the usual lifecycle.

Net freight, chargeable weight and gross payload remain separate. The preliminary and frozen releases include the equipment weight SimBrief needs. Tariffs, compensation calculations and financial settlement rules use the existing commercial terms. Intake records carry no flight revenue.

## Owner staging and rollback

The current staging recommendation covers the feature-off smoke test in step 1. Steps 2 and 3 describe a future isolated trial after the owner accepts the evidence and authorizes activation.

1. Deploy the reviewed revision to staging through the existing release process with the feature off. Verify startup health, existing commitments, the disabled Staff feature and an unmodified preliminary OFP workflow.
2. Use **Cargo Demand Management → General demand** to keep the target at **45%**. Use **Staff → Feature Management** to enable **Departure-backed cargo generation** for the isolated trial. Unified Persistent Cargo must already be enabled. Give the change an audit reason.
3. Compare an on-demand basic lane with a dated departure and a through rotation. Review load sheets and SimBrief's gross payload, wait and expiry rates, unique final deliveries, complete rotation contribution, and pilot and Otto planning latency. The Demand Explorer previews saved and draft settings without admitting AWBs.
4. To stop capture, disable **Departure-backed cargo generation** in Feature Management. The change takes effect for new planning requests without restarting the server. The additive opportunity and final-market ledgers, existing warehouse AWBs and booked manifests stay in place. If reverting application code, use the regular release rollback while keeping the shared database. Retain the ledger and live freight during rollback.

## Evidence

- [Final network and operational validation](final-validation.md)
- [Corrective ablation and readiness](corrective-ablation.md)
- [Historical combined-candidate replay and verification report](research-verification.md)
- [Calibration evidence](calibration-evidence.json.gz)
- [Pre-revision departure-capture control and engineering verification](replay.md)
- [Pre-revision measurements](measurements.json)
- [Pilot preliminary loadsheet](screenshots/pilot-loadsheet.png)
- [Staff target control](screenshots/staff-target.png)
- [Staff Demand Explorer](screenshots/staff-explorer.png)
