# Strategic export sources

A strategic export source uses the existing Unified Persistent Cargo worker. An airport inherits automatic demand until an authorized Site Administrator or CEO enables its strategy. Staff can prepare an inactive configuration. The existing revisioned save records the actor, justification and before-and-after settings.

## Staff workflow

1. Open Staff → Cargo & Commercial → Cargo Demand Management → Airport Overrides. Find the airport and expand Strategic Export Source.
2. Enter the gross-pound daily opportunity and seven regional percentages. A preset fills only the percentages. Enter zeros explicitly for excluded regions. All shares must total exactly 100% before the draft can be saved.
3. Set optional gateway preferences and check the saved and draft values. Add the override to the draft, then compare it with the saved settings in Demand Explorer using any commercial destination for the source.
4. Review the regional shortfall, warehouse and queue adjustments and feasible gateways. Save and confirm through the existing workflow only after owner approval.

Turn off the source and save to stop prospective supplementation. Reset source to inherited clears the source settings from the draft while retaining the other airport controls. Switching cargo operation back to Legacy also pauses the feature. Current AWBs keep their routing and frozen commercial terms. A warehouse reduction goes through the existing inventory warning and confirmation.

## Demand calculation

The target is a common opportunity floor for the source in gross pounds per UTC day. Global, hub or station, and local origin participation below 100% limit it using the lowest applicable percentage. Higher values leave the floor at the configured weight. Regional trade, seasonal demand, final-destination participation and the Anchorage local-market adjustment shape the opportunity inside each region. Hard exclusions apply. Ordinary service opportunity retains its existing service-frequency, inactivity and reputation inputs. Seasonal or reputation adjustments do not increase the configured floor.

Within each region the worker credits eligible ordinary demand by OD and caps the overall supplement at the remaining regional shortfall. Existing stronger ordinary demand stays available. Annual or monthly quotas are unnecessary because the same worker offers whole tenders each cycle, with durable receipt weights for the current UTC day. Missing cycles and unused headroom create no credits. Warehouse admission, queue taper, transfer-shed pressure, eligibility and actual AWB dimensions can reduce accepted weight. A small remaining allocation can be unusable when every candidate AWB is heavier. No capacity, utilization or rotation result is guaranteed by a target.

By default regional shares apply only to the independent component. The optional standard-native setting also allocates new eligible pooled local demand by destination region. Dedicated customer choices retain their allocation. Existing AWBs, inbound, transfer, Interline, ACMI and contractual shipments keep their commercial terms. An unavailable region normally remains uncaptured. Optional redistribution apportions unavailable shares according to the configured weights among reachable regions with nonzero shares. Active queue or warehouse pressure can still prevent admission.

The worker finds public, feasible air paths and scores the true final commercial endpoint. A preferred gateway ranks a feasible connecting path, subject to the detour limit and published catalogue equipment feasibility. A preference can fall back to another path. Anchorage retains its existing local-market adjustment when it is itself the commercial final destination. Individual AWBs carry their true endpoints and routing, and the existing Otto, human, warehouse, technical-stop and settlement paths handle movement, unloading and recognition.

Demand Explorer compares saved and proposed profiles and shows effective opportunity, standard demand and eligible credits, the gross-weight shortfall and reduced intake after safeguards. Cargo Financial Performance follows the retained strategic AWB cohort by original source and commercial final region and reports generated, transported, delivered, outstanding and expired gross weight. The percentage comparison uses the current saved profile. Compare outbound and return sectors and receiving warehouses in the existing scheduled service and inventory sections.

## Isolated previews

| Airport | Daily gross target | Temporary shed | North America | Europe | Middle East |
| --- | ---: | ---: | ---: | ---: | ---: |
| VHHH | 75,000 lb | 1,000,000 lb | 85% | 10% | 5% |
| ZSPD | 75,000 lb | 1,000,000 lb | 90% | 10% | 0% |
| ZGGG | 75,000 lb | 1,000,000 lb | 85% | 10% | 5% |
| RKSI | 60,000 lb | 1,000,000 lb | 90% | 10% | 0% |
| ZGSZ | Pending connectivity | 1,000,000 lb | 80% | 10% | 10% |
| ZHCC | Pending connectivity | 1,000,000 lb | 90% | 10% | 0% |

Other region shares are zero. These are PAC trial settings. Keep them disabled pending a matched integrated replay and owner review. Inspect Shenzhen and Zhengzhou coverage in the current catalogue and release model before proposing an activation.

## PAC-INT-03 and owner acceptance

Include PR #238 with DC-03B #237, FLEET-01 #240 and FIN-03 #241 when testing a combined snapshot. Replay the previously documented Balanced case and match the seeds across low, moderate and higher export opportunities, weekly and twice-weekly service, concentrated and diversified destinations, and empty-return, yield, feeder and Otto interruption cases. Compare weight landed at a distribution gateway with final deliveries. Use accepted operations, recognized and deferred AWB effects, feeder and return expenses, actual lease obligations and treasury reconciliation before selecting an activation profile.

Proposed Roadmap entry: validate DC-04F against the combined manifest, release and aircraft economics snapshot. Record 30-day and 90-day comparisons across multiple seeds, source connectivity, the recommended profile, Staff screenshots and the exact PR workflow run. The profile remains an isolated trial until that evidence and owner approval are recorded.
