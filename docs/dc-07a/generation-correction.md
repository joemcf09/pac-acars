# DC-07A generation correction

## What limited generation in the earlier draft

- Twenty-four markets per half-hour allowed only 1,152 visits in a UTC day. Six attempts per visit applied equally to a full 747 market and a short regional sector. The worker prioritized its oldest visit, which gave most markets very few opportunities to catch up. A generation visit could end with outstanding pounds and no quantified work remaining.
- Creating one tender built and balanced a synthetic aircraft manifest and extracted one candidate AWB. Many candidates exceeded the allowance or needed another packing trial. The corrective worker uses the same commodity and paperwork routines to create a single whole shipment. Dedicated freight is sized against the calibrated net weight and useful cube of a compatible ULD. The dispatch packer still verifies the actual package.
- The reference selected the smaller aircraft of an even feasibility set. It used endpoint and time keys that could collapse distinct operations through the same stop, and ignored confirmed equipment where the publication exposed it. The replacement uses an actual assigned type when present, then an explicitly published type. A flexible service uses the feasible type nearest the median net lift, using the higher type on an exact tie. An individual feasible type supplies the fallback. The least achievable physical segment controls a through route. Separate published or committed departures retain their own lift, while a shared physical rotation leg receives one capacity credit.
- Positive global, station and endpoint settings acted as switches in ordinary daily generation. They now enter the same calculation shown in Demand Explorer. The daily mode also dropped the achievable strategic queue reference. It now uses calculated commercial lift, avoids the legacy three-attempt fallback, tests onward carriage and records regional allocations, credits and shortfalls by export source.

The earlier 747 replay measured 15.30% outbound and 12.98% return weight utilization. These defects explain concrete mechanisms that limited stocking. The replay alone provides no percentage attribution to the individual defects.

## Calculation and controls

The target is reference net pounds multiplied by the UTC daily load-factor roll, the enabled direction and season adjustments, and the participation factors. The participation factors are global, one of hub or other-station, local origin, final destination and the geometric mean of the two regional percentages. The resulting factor is bounded from zero to one, then the target is rounded down to pounds. The 45% domestic, 50% international and ±20 point settings apply. Historic flight activity, the research calibration, legacy route profiles and reputation do not enter the ordinary target. Capacity, direction, each factor and physical sector details are available in Demand Explorer.

The initial allowance subtracts eligible on-hand freight and committed freight. Both credits are tracked separately. Successfully generated pounds consume the durable allowance. A schedule change recomputes the capacity and pins the already generated pounds to the same UTC ledger. Retries and previews cannot refresh the roll or the consumed pounds. The next day creates its own allowance and credits eligible carryover. The warehouse admits complete AWBs and the worker records the unfulfilled residual, including residuals smaller than the 100 lb minimum stock tender.

A stocking pass prepares as many required tenders as the 10 CPU-second and 20 wall-second planning budgets permit. Its order puts unvisited markets first, then least recently visited markets, with time to departure resolving a tie. The daily intake portion of the writer uses a 2.5-second time budget and records deferred work. Strategic minimum-target mode credits ordinary receipts in their final regions. Staff can choose additional strategic allowance, which accounts for existing eligible strategic inventory and uses common routing and warehouse controls. Both modes use durable receipt events for consumption. The reported configured target and admitted pounds are separate fields.

## Validation protocol and stop gate

Run `tools/validate_daily_generation.py` with a private output directory. Select A for the original draft, B for corrected ordinary demand, C for ordinary demand with airport overrides, D for minimum-target strategic exports and E for additional strategic exports. Replay the same seeds and fixture types with 48 real half-hour stocking opportunities and departure supplementation off. The legacy catalogue remains a synthetic fixture. The Basic and mixed cases use the pinned DC-06 calendar fixture to publish schedules in the private logbook. `--reuse-fixed-legacy-plan` reuses static inputs for the single-day legacy comparisons. Leave it off for timing claims. Export market and station tables with `tools/summarize_daily_generation.py`.

The cold fixture provides extra warehouse room only to isolate worker throughput. The configured, partial, pressure and reserved fixtures use isolated capacities and initial freight. Verify the actual stock and declared hold credits, then compare results to the 95% aggregate and 90% individual generation criteria. Freight usability is assessed through existing Human and Otto loadsheet paths. The stress fixture uses 100,000 active and 50,000 terminal AWBs. Track time preparing freight separately from time holding the SQLite writer.

## Measured generation checkpoints

Each of these completed cold-start cases evaluated 1,076 directed markets at 336 origins over 48 stocking windows. The corrected seed 1619 run exercised the corrected production algorithm with an unchanged, reused legacy publication plan. The later cache and rollover work improves the runtime path. Report full worker timing separately.

| Arm and seed | Target | Generated | Fulfillment | Markets below 90% with at least 100 lb unfulfilled |
| --- | ---: | ---: | ---: | ---: |
| Original 231 | 45,884,534 lb | 31,892,151 lb | 69.505% | 690 |
| Original 947 | 45,297,196 lb | 31,358,463 lb | 69.228% | 677 |
| Corrected 1619 | 51,491,160 lb | 51,490,229 lb | 99.998% | 0 |

The corrected seed 1619 left 931 lb across 21 markets after complete tenders. These were recorded as whole-AWB rounding. [Original 231](evidence/generation-A-legacy-231.json.gz) · [Original 947](evidence/generation-A-legacy-947.json.gz) · [Corrected 1619](evidence/generation-B-legacy-1619.json.gz)

The targeted restart check consumed part of the first day's fixture, retried on the same UTC day in a new process, and replenished the consumed lane on the next UTC day. Other eligible inventory continued to credit the new allowance. [Restart and rollover data](evidence/generation-rollover-restart.json)

A separate four-lane CPU probe made 100 attempts per pathway. The full-manifest approach used 3.72 CPU seconds and yielded no whole tender within that particular fixed trial's size constraints. Individual generation used 0.74 CPU seconds and admitted 94 tenders totaling 470,000 lb after the same feasibility checks. Treat this as evidence for the size-limited tender path. Whole-network generation and concurrency use separate workloads. [Tender computation samples](evidence/generation-tender-computation.json)

Full network flight replay requires a separate owner decision. Keep PR #271 in draft with ordinary, strategic and departure-backed switches independent. Apply the existing rollback through Feature Management on the owner-approved environment. Use the PR evidence to judge each generation and performance gate separately.

**Proposed PAC Roadmap entry** — DC-07A draft #271 is correcting daily capacity reference, queue throughput, strategic export allowance and stocking diagnostics. Record the isolated 24-hour findings and the outstanding validation gates before any approval for the matched network flight replay. Retain DC-06 departure-backed generation as a separately disabled option and preserve the DC-07 disablement NO-GO.
