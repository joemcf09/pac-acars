# Strategic export sources

A strategic export source uses the existing Unified Persistent Cargo worker. An airport inherits automatic demand until an authorized Site Administrator or CEO enables its strategy. Staff can prepare an inactive configuration. The existing revisioned save records the actor, justification and before-and-after settings.

## Staff workflow

1. Open Staff → Cargo & Commercial → Cargo Demand Management → Airport Overrides. Find the airport and expand Strategic Export Source.
2. Enter the gross-pound daily opportunity, commercial justification and seven regional percentages. Use the separate override reason for warehouse or participation changes. A preset fills only the percentages. Enter zeros explicitly for excluded regions. All shares must total exactly 100% before the draft can be saved.
3. Set optional gateway preferences and check the saved and draft values. Add the override to the draft, then compare it with the saved settings in Demand Explorer using any commercial destination for the source.
4. Review the regional shortfall, warehouse and queue adjustments and feasible gateways. Save and confirm through the existing workflow only after owner approval.

Turn off the source and save to stop prospective supplementation. Reset source to inherited clears the source settings from the draft while retaining the other airport controls. Switching cargo operation back to Legacy also pauses the feature. Current AWBs keep their routing and frozen commercial terms. A warehouse reduction goes through the existing inventory warning and confirmation.

## Demand calculation

The target is a common opportunity floor for the source in gross pounds per UTC day. Global, hub or station, and local origin participation below 100% limit it using the lowest applicable percentage. Higher values leave the floor at the configured weight. Regional trade, seasonal demand, final-destination participation and the Anchorage local-market adjustment shape the opportunity inside each region. Hard exclusions apply. Ordinary service opportunity retains its existing service-frequency, inactivity and reputation inputs. Seasonal or reputation adjustments do not increase the configured floor.

Within each region the worker credits eligible ordinary demand by OD and caps the overall supplement at the remaining regional shortfall. Existing stronger ordinary demand stays available. Annual or monthly quotas are unnecessary because the same worker offers whole tenders each cycle, with durable receipt weights for the current UTC day. Missing cycles and unused headroom create no credits. Warehouse admission, queue taper, transfer-shed pressure, eligibility and actual AWB dimensions can reduce accepted weight. A small remaining allocation can be unusable when every candidate AWB is heavier. No capacity, utilization or rotation result is guaranteed by a target.

By default regional shares apply only to the independent component. The optional standard-native setting also allocates new eligible pooled local demand by destination region. Dedicated customer choices retain their allocation. Existing AWBs, inbound, transfer, Interline, ACMI and contractual shipments keep their commercial terms. An unavailable region normally remains uncaptured. Optional redistribution apportions unavailable shares according to the configured weights among reachable regions with nonzero shares. Active queue or warehouse pressure can still prevent admission.

The worker finds public, feasible air paths and scores the true final commercial endpoint. A preferred gateway ranks a feasible connecting path, subject to the detour limit and published catalogue equipment feasibility. A preference can fall back to another path. Anchorage retains its existing local-market adjustment when it is itself the commercial final destination. Individual AWBs carry their true endpoints and routing, and the existing Otto, human, warehouse, technical-stop and settlement paths handle movement, unloading and recognition.

Demand Explorer compares saved and proposed profiles and shows effective opportunity, standard demand and eligible credits, the gross-weight shortfall and reduced intake after safeguards. Cargo Financial Performance follows new AWBs that used the strategic distribution. It separates supplemental gross weight and reports one generated, transported, delivered, outstanding or expired measure per AWB and commercial final region. The percentage comparison uses the current saved profile. Compare outbound and return sectors and receiving warehouses in the existing scheduled service and inventory sections. Complete rotations and feeder costs are measured in the isolated replay against its retained schedule and settlement records.

## Isolated previews

| Airport | Daily gross target | Temporary shed | North America | Europe | Middle East |
| --- | ---: | ---: | ---: | ---: | ---: |
| VHHH | 75,000 lb | 1,000,000 lb | 85% | 10% | 5% |
| ZSPD | 75,000 lb | 1,000,000 lb | 90% | 10% | 0% |
| ZGGG | 75,000 lb | 1,000,000 lb | 85% | 10% | 5% |
| RKSI | 60,000 lb | 1,000,000 lb | 90% | 10% | 0% |
| ZGSZ | Pending connectivity | 1,000,000 lb | 80% | 10% | 10% |
| ZHCC | Pending connectivity | 1,000,000 lb | 90% | 10% | 0% |

Other region shares are zero. These are PAC trial settings. Keep them disabled pending owner review of the integrated results. The isolated FLEET-01 catalogue has Shenzhen departures to OMDW (PAC6014) and ZSNJ (PAC1409), plus seven feasible North American commercial finals via OMDW and LIMC or EBLG. It has no direct Shenzhen–North America service and no Zhengzhou outbound service. Both sources need regularly usable SOC connectivity for the proposed operation before activation.

## Isolated replay and Staff captures

Run the existing integrated replay with a fresh output path from the desired integration snapshot.

```sh
python tools/cargo_sustainability.py --demand balanced --control D --roster representative \
  --strategic-export moderate --export-distribution diversified --export-frequency 2 \
  --export-stress reference --require-fin03 --seed 231 --measured-days 30 \
  --output /tmp/dc04f-moderate-231-30.json
```

Use `baseline`, `low`, `moderate` and `high` for matching opportunity cases. Repeat with seeds 231 and 946, 30 and 90 measured days, weekly or twice-weekly service and diversified or North America-only shares. The stress options cover empty returns, a 20% reduction in covered Asia-to-North America native tariff quotes, reduced human feeder participation, an Otto trunk interruption and extra feeder service. Baseline and treatment share the same roster at each frequency and the same temporary shed capacity. The replay separately counts network intake, North America discharge and final commercial delivery. It retains measured settlement and treasury evidence and identifies whether FIN-03 allocation was available. Only a combined FIN-03 snapshot can run with `--require-fin03`.

Download `PAC-strategic-export-staff-workflow` from the PR’s PAC tests workflow for the desktop editor, mobile editor and Demand Explorer comparison. To reproduce the captures locally, set `PAC_EXPORT_SCREENSHOTS` to a temporary output directory and run `python tools/run_tests.py test_strategic_export_browser`.

## PAC-INT-03 and owner acceptance

Include PR #238 with DC-03B #237, FLEET-01 #240 and FIN-03 #241 when testing a combined snapshot. Replay the previously documented Balanced case and match the seeds across low, moderate and higher export opportunities, weekly and twice-weekly service, concentrated and diversified destinations, and empty-return, yield, feeder and Otto interruption cases. Compare weight landed at a distribution gateway with final deliveries. Use accepted operations, recognized and deferred AWB effects, feeder and return expenses, actual lease obligations and treasury reconciliation before selecting an activation profile.

The [strategic export verification report](strategic-export-results.md) records the 30-day and 90-day comparisons, source connectivity, recommended staging profile, Staff screenshots and hosted evidence. The private project proposal is in the [PAC Roadmap update](roadmap.md).
